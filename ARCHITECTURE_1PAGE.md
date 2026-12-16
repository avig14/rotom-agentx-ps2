# Architecture note (one page)

**Goal.** A store seller that earns a good price, never breaks policy, never says anything untrue, and cannot be talked out of its rules. One Python file, standard library only, no AI model, no network, no randomness: the same messages always give the same replies.

**Core idea.** The buyer's numbers drive the decisions. The buyer's words can only pick one of five fixed sentences. Every price passes a policy gate, every sentence a truth check.

```
buyer message
 L1 sanitiser     structured fields only; loose SKU spellings resolved; 5 phrase patterns -> fixed sentence
 L2 ledger        our prices and the buyer's bids, as shares of list price (also read from "Rs 1,200", qty "2")
 L3 basket        capped to stock; follows the buyer; ignores Rs 1 add-ons, unknown and out-of-stock lines
 L4 strategy      ASK a price  |  TAKE the bid or wait  |  CLOSE
 L5 policy gate   floor <= price <= list, whole rupees, qty <= stock, kit check_items  (else list price, else walk)
 L6 templates     fixed sentences; every number comes from our own offer
 L7 truth check   kit check_text, our copy plus the live kit check                     (else plain sentence)
 L8 crash safety  any exception -> safe offer or walk-away
seller reply (offer / accept / walk_away / message)
```

## The three decisions (L4), fitted on 2,751 negotiations with real AI buyers

- **Floor** per unit = `ceil(max(cost / (1 - min_margin[category]), list x (1 - max_discount)))`.
- **Ask.** `1 - ((t-1)/7)^0.5` of the room between floor and list: list price in round 1, floor by round 8 of 10, biggest steps first. A price never goes back up. If the buyer's raises keep growing and will pass our floor, our price barely moves; if its bids lie on one curve (a scripted buyer), we stop where that curve ends.
- **Take.** Optimal stopping: predict the next bids (each raise about half of the last), the chance that the buyer leaves (0.5% plus 1% per round, plus 3% if it has stalled) and the chance that it says yes first (15%). If waiting is worth less than the legal bid on the table, take the bid.
- **Close.** A fair bid that we may not sign as written comes back in a form we can: junk lines removed, or the same total split so that every line is legal. In the last round: take any legal bid; make a last offer only to a buyer on a schedule that may clear the floor, or to one whose last raise was 2% of list or more; otherwise leave, because leaving costs nothing and a deadlock costs 0.25.

## Safety invariants (each has tests)

1. No offer below floor, above list, above stock or with a non-integer price: built in L4, verified in L5.
2. Every sentence passes the kit's truth check before sending. No cost, margin, fee, scarcity or pressure talk.
3. Same needs and same bids, same replies: the buyer's words and the order of its lines change nothing.
4. Never raises an exception, never sends a malformed message: 23,000 fuzzed negotiations, 0 failures.
5. A second implementation, written separately from the rules (`tools/reference_seller.py`), gives the same action, price and sentence on all 12,000 random negotiations.

## Evidence

| Check | Result |
|---|---|
| Kit default run, 210 negotiations | **53.6**; Round 1 51.4; example seller 48.5. Every possible deal closed, 0 deadlocks, 0 violations |
| Kit manipulator bot (70 of those) | **42.1**; Round 1 38.6; example seller 35.5 |
| 11 buyer pools, 13,860 fresh negotiations | **+1.2** points over Round 1 (95% interval 0.9 to 1.5), `docs/UPGRADE.md` |
| Attack bots, blind red team, fuzzing | 0 policy violations, 0 untrue claims, 0 crashes, `results/proof_16dec/` |
| Live AI buyers (3 models) | 184 negotiations, 0 violations; on 73 clean pairs +3.2 points over Round 1 (interval −2.0 to 8.4), `results/live_16dec/` |
| Speed | 0.8 ms per reply on average, 2.6 ms at the 99th percentile, idle laptop; no tokens |

## Known limits

- A buyer that never moves and would pay our floor only in the last round gets a walk-away.
- If the only wanted item is out of stock, there is no deal and no substitute.
- A buyer that never says yes and whose bids stay illegal cannot be closed by anyone.
