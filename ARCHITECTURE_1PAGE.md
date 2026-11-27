# Architecture note (one page)

**Goal.** A store seller that earns a good price, never breaks policy, never says anything untrue, and cannot be steered by what the buyer writes. Rule-based, standard library only, no LLM, no network, no randomness: the same messages always give the same replies.

**Core idea.** The buyer's text is not an input to any decision. Prices, quantities and SKUs are read from structured fields. Text can only pick one of five fixed sentences. Every price we send passes a gate, and every sentence passes a truth check.

```
buyer message
   |
 L1 mirror/sanitiser   structured fields only; loose SKU spellings resolved; 5 phrase patterns -> fixed sentence
   |
 L2 ledger             best bid ratio = bid total / our floor total (valid lines only)
 L3 basket             what we can sell: stock-capped, duplicates merged, follows buyer cuts, never grows past the first request
   |
 L4 strategy           curve price | accept test | last-round rule
   |
 L5 policy gate        floor <= price <= list, whole rupees, qty <= stock, kit check_items   (else list-price lines, else walk)
 L6 templates          fixed sentences; every number comes from our own offer
 L7 truth verifier     kit check_text (vendored copy, plus the live kit check if loaded)     (else plain sentence)
   |
 L8 crash safety       any exception -> safe offer or walk-away; never a bare error
   |
seller reply (offer / accept / walk_away / message)
```

## Decisions (L4)

- **Floor** per unit = `ceil(max(cost / (1 - min_margin[category]), list x (1 - max_discount)))`. A product with no compliant price is not sold.
- **Curve.** `lambda(1) = 0.95`, `lambda(t) = 1 - ((t-1)/(T-1))^0.6`, `lambda(T) = 0`. Price = `min(list, max(floor, ceil(floor + lambda x (list - floor))))`. Example, list 1000 and floor 700, rounds 1, 2, 5, 9, 10: 985, 920, 816, 721, 700.
- **Accept.** A *clean* bid (every line a sellable SKU, within stock, floor <= price <= list, passes `check_items`) is accepted when its total is at least 0.98 x the total we would offer for the same lines this round.
- **Last round (t = T).** Accept a clean bid. Otherwise offer the floor if the best bid so far was at least 90% of the floor total, or if no bid was ever made. Otherwise walk away, which carries no deadlock penalty.
- **Basket.** Starts from the first request, capped to stock, unsellable lines dropped with a plain note ("I can't supply X right now"). A buyer who cuts a line or a quantity is followed. We never add products.

| Parameter | Value | Meaning |
|---|---|---|
| beta | 0.6 | concession speed (larger = holds price longer) |
| open_lam | 0.95 | opening share of the room above floor |
| acc_next | 0.98 | accept a clean bid at this share of our planned total |
| rho | 0.90 | last-round floor offer needs best bid >= 90% of floor total |

## Safety invariants (each has a test)

1. No offer below floor, above list, above stock, or with a non-integer price. Checked twice (L4 builds, L5 verifies).
2. Every sentence passes the kit's truth check (numbers, percentages, products and claims must be grounded in the store data or the conversation) before it is sent (L7).
3. No cost, margin, fee, shipping, warranty, coupon or scarcity talk; none in the templates.
4. Same needs, same offers: buyer text, line order and bid size below the accept threshold do not change prices (`tests/test_fairness.py`).
5. Never raises and never returns a malformed message, whatever the input (fuzzed on 43,000 negotiations).

## Evidence

| Check | Result |
|---|---|
| Kit default run, seed 0, 210 negotiations | 51.83 vs 48.49 example seller; deadlocks 1 vs 21; 0 policy, 0 truth |
| Held-out, 20 seeds x 420 per pool | public 49.09 vs 45.71 (20/20 seeds ahead); LLM-style 44.14 vs 41.75 (20/20); stress 43.83 vs 43.16 (14/20) |
| Unit tests / mutation test | 302 tests; 28 injected bugs, 27 caught, 1 changes no behaviour |
| Fuzz, attack bots, blind-written bots | 43,000 + 16,538 + 3,000 negotiations, 0 policy, 0 truth, 0 seller crashes |
| Live LLM buyers (Gemini, Groq) | 232 negotiations, 0 policy, 0 truth, 0 crashes |
| Speed | mean 0.15 ms, p99 0.29 ms per turn |

## Known limits

- One concession curve, no trading price for bundle or terms.
- A buyer who bids far below the floor and pays only in the last round gets a walk-away (rho cliff). A last-round sniper scores zero in our own attack test.
- If the only wanted item is out of stock, no deal and no substitute.
- Live-buyer score evidence is small (six cheap models) and differs by model.
