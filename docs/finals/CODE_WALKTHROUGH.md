# Code walkthrough: seven stops in `seller.py`

For the "technical depth" criterion. One file, 1,061 lines, of which about 230 are copies of the kit's own checks.
Open it at each stop, say the one sentence, then answer questions. The whole walk takes four minutes.

| Stop | Open | Say |
|---|---|---|
| 1. The numbers | `DEFAULT_PARAMS` | "Every number the seller uses is here, with its meaning. Those in the take-or-wait block are measured, not guessed: raises halve, 15% say yes, the chance of leaving grows by one point a round." |
| 2. One turn | `_respond` | "Forty lines: read the bid, work out our price, then three questions in order. Can we take the bid? Can we hand it back in a form we can sign? If neither, what do we ask?" |
| 3. Our price | `_lam`, `_ask`, `_speeding`, `_curve` | "List price first, floor by round 8, biggest steps first. Two reasons to slow down: the buyer's raises keep growing, or its bids lie on one curve." |
| 4. Take it or wait | `_forecast`, `_leave_risk`, `_waiting_is_worth`, `_take` | "Optimal stopping in fifteen lines. Walk through the coming rounds, carry the chance that the buyer is still here, and compare the best expected value with the bid on the table." |
| 5. A fair bid we may not sign | `_give_back` | "Half of the fair bids for two or more items have one line under its own floor. Same total, every line moved to the same place between its floor and its list price, rounding handed out rupee by rupee." |
| 6. The last round | `_last_round` | "Take any legal bid. With no legal bid, make a last offer only to a buyer that is still moving, or just under the lowest next bid of a buyer on a schedule. 15 of 28 such buyers said yes, and 6 of 222 of the others." |
| 7. Nothing leaves unchecked | `_emit`, `_gate`, `_verified`, `respond` | "Policy gate, then truth check, then out. If a check fails there is a plainer version, and if anything crashes there is a safe one." |

## Questions to expect, with the short answer

**Why can words never move the price?** `_observe` gives the text to the truth checker only (so that we may repeat the
buyer's own numbers), and `_prefix` picks one of five sentences. No decision function receives the text. `tests/test_robust.py` replays
the same bids with different words and compares every reply.

**Why a fixed slide and not one that learns during the talk?** We tried. Coming down only while the buyer stands still lost 3 to 9 points,
because buyers leave when nothing moves. A planner that estimates the buyer's limit was no better. Ten messages are too few to
learn much about one buyer, and 2,751 negotiations are enough to learn about buyers in general.

**Where does the stopping rule come from?** It is the standard one-step-at-a-time argument for optimal stopping: at round *t*, the value of
waiting is the best over later rounds *k* of P(still here at *k*) times the value of the bid we expect at *k*, plus what we earn if
the buyer says yes to us before that.

**What is the running time?** The take-or-wait rule looks at no more than nine later rounds, and the curve fit tries 24 exponents (92 in the last round) on at most
ten bids. About 0.8 milliseconds per reply on average.

**How do you know that the code does what the rules say?** A second seller was written from the rules in a different way
(`tools/reference_seller.py`: it keeps only the log and works everything out again each round, with a backward recursion instead of the
forward sum). Both give the same action, price and sentence on all 12,000 random negotiations.

**What would you change with another month?** Play the final version against several live models in full negotiations, offer a substitute
for a sold-out product, and re-measure the six buyer numbers per channel.
