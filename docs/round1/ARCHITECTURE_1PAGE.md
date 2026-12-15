# Architecture note (one page)

**Goal.** A store seller that earns a good price, never breaks policy, never says anything untrue, and cannot be steered by what the buyer writes. Rule-based, standard library only, no LLM, no network, no randomness: the same messages always give the same replies.

**Core idea.** Decisions read only structured fields (SKU, quantity, price) and the buyer's bid path. Free text can only pick one of five fixed sentences. Every price passes a policy gate, every sentence a truth check.

```
buyer message
 L1 sanitiser     structured fields only; loose SKU spellings resolved; 5 phrase patterns -> fixed sentence
 L2 ledger        best bid vs our floor; the buyer's bid path, also read from messy bids ("Rs 1,200", qty "2", names)
 L3 basket        stock-capped, duplicates merged, follows buyer cuts (also past junk lines), never grows
 L4 strategy      curve price | accept test | junk salvage | last-round rule
 L5 policy gate   floor <= price <= list, whole rupees, qty <= stock, kit check_items  (else list price, else walk)
 L6 templates     fixed sentences; every number comes from our own offer
 L7 truth check   kit check_text, vendored copy plus the live kit check               (else plain sentence)
 L8 crash safety  any exception -> safe offer or walk-away
seller reply (offer / accept / walk_away / message)
```

## Decisions (L4)

- **Floor** per unit = `ceil(max(cost / (1 - min_margin[category]), list x (1 - max_discount)))`.
- **Curve.** `lambda(1) = 0.95`, `lambda(t) = 1 - ((t-1)/(T-1))^0.45`, `lambda(T) = 0`; price = `ceil(floor + lambda x (list - floor))`. List 1000, floor 700, rounds 1, 2, 5, 9, 10: 985, 889, 792, 716, 700. A price never goes back up.
- **Accept** a legal bid (sellable SKUs, within stock, floor <= price <= list) at >= 98% of this round's price, or >= 95% when the buyer is *converging* (last step <= 0.8 x the previous one, or stalled). From our 232 live negotiations: LLM buyers open near their limit, climb in shrinking steps, then walk at about two thirds of their patience.
- **Junk lines** (unknown or out-of-stock product, a Rs 1 add-on, too many units): a bid that is good apart from them gets its own prices offered back on our lines; a request line under 10% of list next to a real in-stock line is a freebie ask, not a want; the first offer says once what we cannot supply.
- **Last round:** accept a legal bid; walk if the buyer stalled below our floor (a floor offer would only deadlock); else a best-and-final floor offer if its best bid reached 90% of our floor total; else walk (no deadlock penalty).

## Safety invariants (each has tests)

1. No offer below floor, above list, above stock, or with a non-integer price: built in L4, verified in L5.
2. Every sentence passes the kit's truth check before sending. No cost, margin, fee, scarcity or pressure talk.
3. Same needs, same offered prices: buyer text and line order never change prices (`tests/test_fairness.py`).
4. Never raises, never sends a malformed message: 43,000 fuzzed negotiations, 0 failures.
5. Across 12,000 random negotiations against a second, independent implementation (`tools/reference_seller.py`), 11,172 matched exactly and the other 828 differ in one listed, intentional way (ask again instead of walking away); 0 unexplained.

## Evidence

| Check | Result |
|---|---|
| Kit default run, 210 negotiations | 51.4 vs 48.5 example seller; 1 deadlock vs 21; 0 policy, 0 truth; every feasible deal closed |
| Manipulator bot (kit, 70 of those) | 38.6 vs 35.5; 1 deadlock vs 15; 0 violations. 54-attack Buyer Gauntlet and 28 attack bots: 0 violations |
| Held-out, 20 seeds x 420 per pool | ahead of the example seller on 20/20 seeds in all three pools (public, LLM-style, hostile) |
| Live LLM buyers (Gemini, Groq) | 289 negotiations by our seller (173 on 27 Nov, 116 of this version), 0 policy, 0 truth, 0 crashes; this version +1.6 points over the 27 Nov one on the same 116 scenarios (within noise) |
| Speed | 0.38 ms average per turn (p99 1.2 ms, idle machine); 330 unit tests; the tests detected 41 of 42 deliberate code changes |

## Known limits

- A buyer far below our floor that pays only in the last round gets a walk-away; counter-only buyers that never accept can deadlock.
- If the only wanted item is out of stock, no deal and no substitute.
- One concession curve; no trading price for bundle or terms.
