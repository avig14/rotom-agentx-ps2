# What changed between Round 1 and the finals

Branch `upgrade`, 16 Dec 2026. The Round 1 file is kept unchanged as [`tools/round1_seller.py`](../tools/round1_seller.py)
(sha256 `8e937e78...f19f218`), so the comparisons on the kit's bots and on our own bots can be run again. The seven pools that replay recorded AI buyers
belong to an analysis tool outside this repository.

## In one table

| Same buyers, same seeds | Kit example | Ours, Round 1 | Ours, now | Source |
|---|---|---|---|---|
| Kit default run, 210 negotiations | 48.5 | 51.4 | **53.6** | `results/default_run_stdout.txt`, `results/round1/`, `results/baseline_run_stdout.txt` |
| Deals closed where a legal deal existed | 159 of 162 | 162 of 162 | 162 of 162 | same |
| Deadlocks | 21 | 1 | **0** | same |
| Manipulator bot | 35.5 | 38.6 | **42.1** | same |
| Profit on those 210 buyers | ₹2,06,739 | ₹2,08,703 | **₹2,16,759** | same runs |
| 11 buyer pools, 6 fresh seeds, 13,860 negotiations each | | 48.2 | **49.4** (+1.2, 95% interval 0.9 to 1.5) | section 3 |
| Live AI buyers, 73 clean pairs, three models | | 48.2 | **51.4** (+3.2, interval −2.0 to 8.4) | `results/live_16dec/` |
| Held-out: kit bots, 20 seeds x 420 | 45.7 | 48.7 | **51.2** | `results/proof_16dec/gate_full.txt`, `results/proof_28nov/gate_full.txt` |
| Held-out: hostile bots, 20 seeds x 420 | 43.2 | 45.1 | **47.5** | same |
| Held-out: AI-style scripted bots, 20 seeds x 420 | 41.8 | **44.4** | 43.5 | same |
| 28 attack bots, 3,330 negotiations | 44.1 | 47.4 | **52.9** | `results/proof_16dec/attack_run*.txt` |
| Policy violations, untrue claims | 0, 0 | 0, 0 | 0, 0 | all runs |

Two rows were measured with the version just before the last fix (section 3a): the 11 buyer pools and the live AI buyers.

## 1. We measured real AI buyers first

The hidden buyers are language models, so we studied how language models haggle: **2,751 negotiations**, with the buyer's
secret limit known for every one of them.

| Negotiations | Buyer model | Where the logs come from |
|---|---|---|
| 459 | Gemini 3.x flash-lite, GPT-OSS 20B and 120B, Qwen 3.8 27B | our own live runs (`results/llm_beta*/`, `results/live_ab_28nov/`) |
| 330 | Claude Sonnet 5.5 | public logs |
| 1,482 | Qwen 2.5 7B, Coder 7B, 1.5B | public logs |
| 432 | Qwen3 14B and 4B | public logs |
| 48 | Claude Haiku 5.5 | public logs |

459 of the negotiations are our own. The other 2,292 come from publicly available logs, used only as measurements of how AI
buyers behave. No code, text or rule was taken from anywhere: every line of `seller.py` is ours.

What the data says:

| Finding | Number | What we do about it |
|---|---|---|
| AI buyers rarely say yes | they accept 15% of the offers they can afford (355 of 2,331) | most deals close because **we** take **their** bid, so deciding when to take it matters most |
| Their raises shrink | the next raise is about half of the last one: 5% of list after the first bid, then 1 to 3%, then 0.5% | forecast the next bids from their own path |
| They leave when nothing moves | 8.7% leave after a stalled bid, 2.6 to 5% otherwise; 9% leave when our price barely moved, 3% when it moved by 1% or more | come down in visible steps, and early |
| Fair bids are often illegal to accept | 851 of 1,664 multi-item bids with a fair total had one line under its own floor (51%) | hand the same total back, split legally |
| A last offer rarely works on a stuck buyer | under our floor in the last round: accepted 15 of 28 times if its last raise was 2% of list or more, 6 of 222 if it was smaller | make a last offer only to a buyer that is still moving |
| They almost never shrink the basket | 8 of about 1,290 multi-unit negotiations | follow it when it happens, no special rule |

## 2. The new strategy: three decisions

**Ask.** Open at list price, then slide to the floor by round 8 of 10, biggest steps first
(`1 - ((t-1)/7)^0.5` of the room between floor and list). Round 1 reached the floor only in round 10, and by then many
buyers had left. Two exceptions, both from the numbers only: if a buyer's raises keep growing and will pass our floor,
our price barely moves; if its bids lie on one smooth curve (a scripted buyer), we know where it ends and stop there.

**Take.** Optimal stopping. For each coming round the seller predicts the buyer's next bid, the chance that it has left by
then, and the chance that it says yes to our price first. If waiting is worth less than the bid on the table, it takes the
bid. Round 1 took a bid only when it came within 2 to 5% of our own price.

**Close.**
- A fair total with one illegal line gets the same total back, split so that every line is legal: "₹6,281 in total works
  for me. I only split it differently". Live test: language models said yes 96% of the time (108 decisions), 89% without
  the explanation. In the full live negotiations it was used 12 times, and all 12 ended in a deal.
- Offers end with an invitation: "Say accept, or bid ₹2,299, and it's yours." That promise is tested: a bid at our price
  is always taken. Live test, the same prices with and without the sentence: 81% yes against 65% (96 decisions, two
  models). The gain is all in Qwen 3.8 buyers, 33% to 62%; GPT-OSS 20B said yes almost every time anyway.
- Last round: take any legal bid, never gamble on more. With no legal bid, offer the floor only to a buyer that is still
  moving towards it; otherwise leave, because leaving costs nothing and a deadlock costs a quarter of a deal.

Also new: a buyer may ask for more units or another product (at a real price and within stock); a bid above list price is
treated as a mistake, not a price; a buyer that refuses its own price twice is no longer believed.

**Unchanged:** the policy gate, the truth check, the fixed sentences, the crash net. And the rule we care about most: a
buyer's words never change a price or a decision. Same bids, same replies, whatever it says
(`tests/test_robust.py`, `tests/test_fairness.py`, `tests/test_closing.py`).

## 3. What each part is worth

Each row removes one part from the final seller. 11 pools, seeds 901 to 906, 210 negotiations each, same buyers for
every row. The pools are the kit's bots, three scripted pools, and seven pools that replay the recorded AI buyers.

| Version | Mean score | Against the final seller | Deadlocks |
|---|---|---|---|
| **Final seller** | **49.4** | | 74 |
| Round 1 seller | 48.2 | −1.2 (±0.3) | 255 |
| with Round 1's price slide | 49.0 | −0.4 (±0.3) | 78 |
| without the take-or-wait rule | 49.0 | −0.4 (±0.1) | 70 |
| without patience for rising or scripted buyers | 49.1 | −0.3 (±0.1) | 88 |
| always making a last offer | 47.8 | −1.6 (±0.3) | 1,074 |
| never making a last offer | 48.9 | −0.5 (±0.1) | 43 |
| without the legal re-split | 49.4 | 0.0 | 37 |

The re-split shows no gain here because the replayed buyers do not know that we are offering their own total. We keep it
for the live result (96% yes) and because without it a fair bid could not be closed at all.

How much is left? If every buyer paid exactly its secret limit, the mean score would be about 58. But buyers also leave: a
seller that was told every limit scored 51.0 in the same simulator, on seeds where our rules scored 50.2 and Round 1 49.4. So
the range still open to any seller is small, and we did not add a heavier planner for it.

This table was measured just before the last fix, which follows.

## 3a. The last fix: deadlocks from asking a few rupees too much

On ten seeds of the kit's bots (2,100 negotiations) the seller had two deadlocks. In both, the buyer followed a schedule, and our last offer was 4 and 9 rupees above what
it would pay. Bids are rounded, so several curves fit them equally well, and we had trusted a single one. Now the last offer lies just under the lowest next bid of all the
curves that fit, and the seller leaves only if even the highest stays under the floor.

| 100 fresh seeds of the kit's bots, 21,000 negotiations | Before | After |
|---|---|---|
| Deadlocks | 15 | 11 |
| Average score | 51.66 | 51.70 (+0.04, 95% interval 0.01 to 0.06) |

On the ten seeds where the problem was found there is no deadlock any more. Some deadlocks remain possible, because some buyers never say yes and never leave.

## 4. Tried and left out

| Idea | Result | Decision |
|---|---|---|
| Read "final offer" and "I'm done" as a warning | real: 11.6% of buyers leave after such words, 3.0% otherwise (9,121 messages). Gain in simulation: about 0.1 points | left out. It would let words change the outcome, and the guarantee is worth more than 0.1 points |
| Come down only while the buyer stands still | −3 to −9 points | left out |
| Ask for more than a legal bid in the last round | +1 on the kit's bots, −1.2 to −1.5 on realistic buyers | left out: a legal bid is always taken |
| A planner that estimates each buyer's limit (Bayesian) | no better than the simple rule, much harder to explain | left out |
| Other wordings for the last offer | no gain (96 live decisions) | left out |

## 5. What we cannot claim

- The seven replay pools are simulations built from recorded negotiations. They are our best stand-in for the hidden
  buyers, not the hidden buyers.
- Live, the gain points the same way (+3.2 on 73 pairs), but the interval includes zero. The free tier allows no more in a day.
- We are behind Round 1 on one of our three held-out pools, the AI-style scripted bots (43.5 against 44.4). Those bots, written in
  November before we had the recorded data, say yes to every offer within 95% of their limit. Real AI buyers say yes to 15% of the
  offers they can afford.
- The public logs were recorded against different sellers, so the buyers were reacting to different prices.
