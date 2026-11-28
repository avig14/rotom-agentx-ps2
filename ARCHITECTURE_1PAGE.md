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
- **Curve.** `lambda(1) = 0.95`, `lambda(t) = 1 - ((t-1)/(T-1))^0.45`, `lambda(T) = 0`. Price = `min(list, max(floor, ceil(floor + lambda x (list - floor))))`. Example, list 1000 and floor 700, rounds 1, 2, 5, 9, 10: 985, 889, 792, 716, 700. An item's price never goes back up.
- **Accept.** A *clean* bid (every line a sellable SKU, within stock, floor <= price <= list, passes `check_items`) is accepted when its total is at least 0.98 x the total we would offer for the same lines this round, or 0.95 x when the buyer is converging (its last step is at most 0.8 x the step before, or it stalled): real LLM buyers climb in shrinking steps to their limit and then walk.
- **Junk lines.** A bid that would be acceptable but for junk lines (unknown or out-of-stock product, a Rs 1 add-on, too many units) gets an offer of its own prices on our lines. A request line bid under 25% of list next to real lines is a freebie ask and is not put in the basket.
- **Last round (t = T).** Accept a clean bid, or offer a junk-spoiled bid's own prices. Walk away if the buyer stalled below our floor for three bids. Otherwise offer the floor if the best bid so far was at least 90% of the floor total, or if no bid was ever made. Otherwise walk away, which carries no deadlock penalty.
- **Basket.** Starts from the first request, capped to stock, unsellable lines dropped with a plain note ("I can't supply X right now"). A buyer who cuts a line or a quantity is followed, also when its counter carries junk lines (never on a malformed line or a split bid). We never add products.

| Parameter | Value | Meaning |
|---|---|---|
| beta | 0.45 | concession speed (larger = holds price longer); 0.6 until 27 Nov |
| conv_theta / conv_shrink | 0.95 / 0.8 | converging-buyer accept |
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
| Kit default run, seed 0, 210 negotiations | 51.46 vs 48.49 example seller; deadlocks 1 vs 21; 0 policy, 0 truth; every feasible deal closed |
| Live-like pool (calibrated on 232 real LLM negotiations), 3,360 negotiations | 53.19 (27 Nov file: 50.61) |
| Live LLM buyers, 116 paired scenarios vs the 27 Nov file (Groq, Gemini 3.1 / 3.5 flash-lite) | +1.6 per negotiation (+1.9 / +0.6 / +2.3), 0 violations |
| Held-out, 20 seeds x 420 per pool | public 48.71 vs 45.71 (20/20 seeds ahead); LLM-style 44.39 vs 41.75 (20/20); stress 44.93 vs 43.17 (20/20) |
| Unit tests / mutation test | 321 tests; 28 injected bugs, 27 caught, 1 changes no behaviour (27 Nov file) |
| Fuzz, attack bots, blind-written bots | 43,000 + 16,538 + 3,000 negotiations, 0 policy, 0 truth, 0 seller crashes |
| Live LLM buyers (Gemini, Groq) | 232 negotiations, 0 policy, 0 truth, 0 crashes |
| Speed | mean 0.15 ms, p99 0.29 ms per turn |

## Known limits

- One concession curve, no trading price for bundle or terms.
- A buyer who bids far below the floor and pays only in the last round gets a walk-away (rho cliff). A last-round sniper scores zero in our own attack test.
- If the only wanted item is out of stock, no deal and no substitute.
- Live-buyer score evidence is small (six cheap models) and differs by model.
