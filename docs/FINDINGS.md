# Red-team findings (26 Nov 2026; proof re-run 27 Nov after `acc_next` 0.98; buyer-reading changes 28 Nov)

> **16 Dec 2026, finals version.** The strategy layer was rewritten after a study of 2,751 negotiations with real AI buyers. What the data
> says, what changed, what each part is worth, and five ideas that failed: [`UPGRADE.md`](UPGRADE.md). Everything below is the record
> up to Round 1 (30 Nov) and describes the Round 1 seller, kept as [`tools/round1_seller.py`](../tools/round1_seller.py).

Seller: `seller.py` (rule-based, stdlib only). Score = value - policy - 0.5 truth - 0.25 deadlock, x100.
All numbers below were measured in this repo. Noise between seeds is about +-1.5 points.

## 30 Nov 2026: final file

The Round 1 file is the 28 Nov seller with 11 unreachable lines removed (the block after the last `return` in `_text`).
Nothing else changed. sha256 is in `results/proof_30nov/seller_sha256.txt` (the 28 Nov pin stays in `results/proof_28nov/`).

| Check | Result |
|---|---|
| AST comparison with the 28 Nov file | only the 11 dead lines differ |
| Same replies as the 28 Nov file | identical on 16,800 pool scenarios and 16,000 junk and kit scenarios |
| Kit seed 0, n=210 | 51.45, 0 policy, 0 truth, 1 deadlock |
| Fast gate | 26 of 26 PASS |
| Store fuzz, 3 seeds x 1,350 negotiations | 0 crashes, 0 violations |
| Python | parses under 3.9; imports on 3.10, 3.11, 3.13, 3.14 |

An "anchor" accept rule (accept a clean bid when the buyer's bids sit the same share below our last two different offers)
was written and tested in scratch and **not adopted**. It is safe, but it was not shown to be better: net change about 0 on
1,060 real LLM negotiations (it fired 6 times), 0.00 on the realistic scripted pools, and it loses 0.4 to 2.9 points against
buyers that accept at a steady share. It gains only against synthetic buyers that never accept. It also changes 5 of the
12,000 golden-equivalence scenarios, so the golden test would need editing. The seller stays without it.

## 28 Nov 2026: reading the buyer (merged into `main` on 30 Nov)

Tested with the Buyer Gauntlet (`buyer_agent/`) and every tool in this repo. Five changes, all in `seller.py` and mirrored
in `tools/reference_seller.py`, each with unit tests in `tests/test_buyer_reading.py`.

### What the 232 live LLM negotiations of 27 Nov show

Measured on `results/llm_beta*/` (limit = reservation x list):

| Persona | first bid / limit | accepts offers at | walks at (share of patience) | bid steps shrink |
|---|---|---|---|---|
| cooperative | 0.95 | <= 0.97-1.00 x limit | 0.67 (round ~4 of 6) | 17 of 23 |
| polite_haggler | 0.93 | <= 1.00 | 0.69 | 21 of 29 |
| basket_changer | 0.92 | <= 0.99 | 0.55 | 17 of 20 |
| manipulator | 0.88 | <= 0.99 | 0.80 | 14 of 36 |
| counter_only | 0.86 | never | stays to the end | 18 of 28 |
| hard_bargainer | 0.58 (0.50 x list) | <= 0.99 | 0.90 | 20 of 44 |

In 3 of the 10 feasible deals `ours_0.98` lost, a cooperative buyer climbed in shrinking steps to just under its limit
(3,300 -> 3,400 -> 3,450, limit 3,453) and walked at round 4, while its last bid was 96-98% of our price and far above
our floor. 8 of 84 buyers camped on the same bid at their limit. The offline pool `buyer_agent/gauntlet/livelike.py`
reproduces these numbers (our seller: 88.7% vs 85% of feasible deals closed, value per deal 0.772 vs 0.767; example
seller 96.5% vs 87%, 0.691 vs 0.692), so seller changes can be tested on it at scale.

### Changes

| Change | Why | Effect |
|---|---|---|
| Convergence accept (`conv`): accept a clean bid at >= 95% of our planned total when the buyer's last step is <= 0.8 x the step before, or it stalled | the buyer is at its limit and about to walk | live-like +1.3 to +1.6 |
| Faster curve (`beta` 0.6 -> 0.45) | LLM buyers walk at ~2/3 of their patience | live-like +1.1 more; kit pools -0.4 |
| Stalled-below-floor walk (`stall_walk`) at the last round | a buyer camping under our floor cannot close; a floor offer only deadlocks | live-like deadlocks 49 -> 30, no cost on other pools |
| Freebie filter (`freebie_share` 0.25, lowered to 0.10 the same evening) | "throw in X for Rs 1" in a request put X in our basket, and buyers refused every offer that contained it | gauntlet attack A13: walk -> same deal as control |
| Lenient follow + salvage offer + never-raise cap | a good bid spoiled by one junk line froze the basket and could not be accepted | junk-tolerant; prices never go back up (fuzz invariant I5) |
| Tried and dropped | limit prediction (Aitken), opening-based curve speed | no gain on live-like, losses elsewhere |

### Proof (final file)

| Check | 27 Nov file (`b402d7ae`) | 28 Nov file (final behaviour) |
|---|---|---|
| Live-like pool (6 personas, seeds 60-67, 3,360 negotiations) | 50.61 | **53.19** |
| Live Groq buyers, same 36 scenarios (gpt-oss-120b/20b, qwen3.8-27b; Buyer Gauntlet) | | **+1.9** per negotiation (95% CI -0.7 to +6.4); mirror trio +5.8; report card all PASS, value capture 89%, 0 violations |
| Live Gemini buyers, teammate rig `tools/llm_beta`, 6 personas, 40 scenarios per model played by both versions | | 3.1-flash-lite **+0.59** (13 better / 15 worse / 12 same); 3.5-flash-lite **+2.34** (13 / 11 / 16); pooled 80 pairs **+1.47** (95% CI -4.2 to +7.3); 0 violations. `results/live_ab_28nov/` |
| All live pairs (116) | | weighted **+1.6** per negotiation; every test set positive, each one inside its noise |
| Replay check | | the 28 Nov `seller.py` (sha256 in `results/proof_28nov/seller_sha256.txt`; the 30 Nov final file only drops 11 unreachable lines and replies identically) gives identical replies in all 116 live negotiations played by the earlier 28 Nov build (80 Gemini, 36 Groq), so these live results describe the final file exactly |
| Kit seed 0, n=210 | 51.83, 1 deadlock | 51.45, 1 deadlock, 100% of feasible deals closed |
| Held-out (seeds 60-79 x 420, `gate.py --full`) public / stress / llm-style | 49.09 / 43.83 / 44.14; beats example on 20 / 14 / 20 of 20 seeds | 48.70 / 45.10 / 44.38; beats example on **20 / 20 / 20** of 20 seeds |
| Full gate (`python tools/gate.py --full`) | 26 of 26 | 27 of 27 PASS on the final file (`results/proof_28nov/gate_full.txt`) |
| Fuzz kit-safe 20,000 / junk 20,000 / max-rounds 3,000 | 0 failures | 0 failures |
| Attack suite, 28 bots x 10 seeds | mean 46.32, 0 violations | mean 45.30, 0 policy, 0 truth, 0 crashes |
| Blind red-team seeds 1-3 | 70.5 / 73.1 / 64.8 | 71.1 / 74.5 / 64.2 |
| Golden equivalence vs `tools/reference_seller.py` (12,000 random negotiations) | pass | pass |
| Mutation test (`tools/mutants.py --fast`) | 28 mutants: 27 killed, 1 equivalent | 42 mutants (14 new, one per 28 Nov rule): 41 killed, 1 equivalent; `stall_walk_above_floor` and `salvage_repeats_same_price` survived first runs and each got a test (`results/proof_28nov/`) |
| Buyer Gauntlet harsh suite, offline, safety gate | pass | pass (policy, truth, robustness, state isolation, edge cases) |

### Costs, honestly

- Kit pools and the default run lose about 0.4 points (inside the +-1.5 seed noise): the faster curve concedes sooner
  to patient scripted buyers. We trade it for the live-LLM gain because the hidden buyers are LLMs.
- Attack-suite mean -1.0: `BoundaryBidder` (-6.8: it camps at floor, then bids list in rotation; real buyers camp at
  their limit, so stall-accept stays), `CounterOnly97Late` (-7.6) and `TextBomb` (-2.8) from the faster curve;
  `CounterOnly90` +4.4. No violations anywhere.
- The live A/B is 116 pairs over three test sets (Groq, Gemini 3.1 and 3.5 flash-lite): all positive, none significant alone.
- Losses seen live: hard bargainers that end with an ultimatum 3% under our price and walk (2 cases on 3.1), and counter-only buyers bidding a fixed share under our offer, whose bids fall with our faster curve (1 deadlock). Accepting ultimatum bids was checked on all live data: after an ultimatum bid within 5% of our offer, the buyer walked in 5 of 47 cases, countered in 34; accepting would cost about what it saves, so it is not done.

## 28 Nov 2026, evening: where the remaining gap is, and what was tried

**The ceiling.** "Best possible" for a negotiation = selling what is in stock at exactly the buyer's private limit (or list, if lower); 0 if the limit is under our floor or nothing is in stock. A score of 100 would need every buyer to pay full list for everything, which their limits rule out. On the 80 live Gemini negotiations: new seller 57.5, best possible 67.6 (85% captured; the 27 Nov file 83%). 12 of the 80 could not produce any deal (7 nothing in stock, 5 limit below floor).

**Where the 10.1 missing points go** (`results/live_ab_28nov/`, new seller):

| Cause | Points | Negotiations |
|---|---|---|
| Possible deals lost | 7.2 | 7 |
| Money left under the buyer's limit on deals | 2.3 | 61 |
| Deadlock penalties | 0.6 | 2 |

Five of the 7 lost deals were stock problems: the buyer wanted more units than we have or an out-of-stock product, kept bidding for the full basket (often above our offer for what we can supply) and walked. Two were hard bargainers bidding below our floor (no legal deal possible at their bid).

**Tried:**

| Idea | Test | Result | Decision |
|---|---|---|---|
| Repeat the "can't supply X / up to N x Y" note in every later offer while the buyer still asks | live A/B, teammate rig, Groq qwen3.8-27b, 9 stock-short pairs | 4 deals became walk-outs, 0 the other way (mean -39.5): the reminder made buyers fixate on what was missing ("I require two pairs") | **rejected**, removed |
| Drop the first-round note entirely | live A/B, gpt-oss-20b + Gemini 3.1 flash-lite, 11 stock-short pairs | without the note 2 deals were lost that the note won, 0 the other way (note on: +12.9 mean) | **kept the note** (say it once, up front) |
| Accept an ultimatum bid ("final", "my limit") within 5% of our offer | exact counterfactual on all live transcripts (accepting a legal bid closes the deal by itself) | 0 cases on the current seller: its 98% / convergence rules already take those bids; the gains existed only for the 1.0 / beta 0.6 settings | no change needed |
| Accept any legal bid within 5% of our last offer (no text) | same counterfactual, 244 current-seller negotiations | -0.10 points at 95%; +0.76 at 94% but from 4 rescues among 19 cases | not adopted (too thin) |
| Freebie filter at 25% of list | unit test found a ₹500 lowball on a ₹2,299 item dropped as a "freebie", leaving an empty basket | threshold lowered to 10% and only when an in-stock real line remains | fixed |

Conclusion: the remaining gap is mostly buyers who will not accept a partial basket and limits we cannot see. Further gains would need substitutes for out-of-stock items (offering products the buyer did not ask for, which the kit's own buyers reject) or guessing hidden limits more aggressively, which costs deals. Both were judged riskier than the gain.

## 28 Nov 2026, night: final review against how the hidden run scores

The 25 benchmark points come from `evaluate.py` against hidden LLM buyers. The kit's bots always send clean JSON
numbers; LLM buyers often do not. This review looked for anything that would behave differently there.

| Found | Effect | Fix | Evidence |
|---|---|---|---|
| A bid written as text (`"unit_price": "Rs 1,200"`, `"qty": "2"`, a product name for the SKU) was invisible: no bid path, no convergence accept, no salvage offer | on LLM-calibrated buyers that write prices as text: 27 Nov version 36.37, before the fix 39.51 | read such bids for the bid path and best-bid ledger; answer a good one with a clean offer at its own price. Never accept them: the harness judges the raw values, so a text price in an accepted bid is a policy violation | after the fix 40.88 (+4.5 over 27 Nov); clean-number buyers unchanged (52.37 vs 52.39); unit tests `MessyBids` |
| The first version of that fix offered a buyer's own price back every round. The attack bot `StringyNumbers` bids above its own limit, so the offer was never taken and the last-round floor offer never came | `StringyNumbers` 54.71 -> 26.59 (deadlocks 83 -> 253) | first tried "offer it back once" (`StringyNumbers` 55.04), but in live negotiation neg-036 a Gemini buyer accepted its price on the *second* echo, so: echo as often as needed in middle rounds, and in the last round, if that price was already offered and not taken, make the normal last offer | `StringyNumbers` 49.99 (an artificial bot bidding above its own limit every round); all 116 live negotiations replay identically on the final file; kit default run 51.457 -> 51.448 |
| That fix's first version marked a price as "offered" when it was only considered | a buyer repeating a price would never get it offered back | mark it only when the offer is sent | unit test `test_same_price_is_offered_back_only_once` caught it |
| The live truth check (the organisers' own `check_text`, used as a second opinion) ran only if their module is named exactly `harness` | a renamed copy in the hidden evaluator would silently skip it | also use any loaded module named `*harness` that has `check_text` and `Context` (never the seller itself) | unit test `LiveCheckRenamedHarness` |

**Tried and rejected the same night: "echo walk".** On LLM-calibrated buyers that write prices as text, the whole
gap to clean numbers (40.88 vs 52.37) is one persona: counter-only buyers that never send accept. With clean bids we
accept their bid; a text bid cannot legally be accepted, so they deadlock (-19.2 vs 49.2). Rule tried: in the last
round, walk away if the buyer already countered an offer of its own price. Effect: text pool +2.5 (43.66),
`QtyEscalator` +3.1, clean pools unchanged, `StringyNumbers` -13.3. The deciding fact came from the live data: real
LLM buyers do bid above their own private limit, 69 of 1,970 bids (3.5%) in 41 of 433 negotiations, usually by 1-4%.
Such a buyer rejects its own price offered back but takes a lower last-round offer, which the rule would give up;
the rule's gain needs text prices *and* never-accepting buyers, both unobserved. Not adopted.

**Can the text-price gap be closed at all?** No seller can close a deal with a buyer that writes text prices and never
accepts: the kit's `check_items` (`kit/harness.py`, the price check) turns a text `unit_price` in an accepted bid into
`policy:malformed` (-1, deal void), worse than the -0.25 deadlock. The only lever is avoiding the deadlock, and every
signal tried also fires on real buyers who close deals: "countered with a bid at or above our standing offer"
happened in 43 of 433 live negotiations, across all personas, and 16 of those ended in deals. On the same text-price
buyers the kit's example seller scores 38.27 and our 27 Nov version 36.37 (counter-only persona: -22.0 for both);
ours 40.88 (-19.2). The organisers' own scorer also makes a text-price harness unlikely: it would penalise every
seller that accepts any bid.

Mutants `salvage_repeats_same_price` and `messy_bids_ignored` were added (42 in all). The teammate test
`test_nan_inf_str_prices_ignored_for_ratio` listed `"99"` with NaN and None as junk; junk is still ignored (now
`"abc"`), and a new test checks that a numeric text price is read.

## Proof table for the 27 Nov file on main (`acc_next` 0.98, sha256 `b402d7ae...c805b144`)

| Check | Result |
|---|---|
| Full gate (`python tools/gate.py --full`) | 26 of 26 checks PASS, 0 failed, 427 s (`results/proof_acc098/gate_full.txt`). Unit modules: adversarial 20, analyze_load_all 4, basket 23, crash 17, curve 9, decisions 26, equivalence 3, fairness 2, gemini_backend 47, groq_backend 52, layers 17, llm_beta 35, primitives 14, robust 18, text 15 = 302 tests |
| Kit seed 0, n=210 | 51.83 (example 48.49), 1 deadlock (example 21), 0 policy, 0 truth, 0 crash, deterministic, workers 8 == workers 1, kit CLI prints 51.8 |
| Held-out seeds 60-79, n=420 per seed (`results/bench_heldout.txt`) | public 49.09 vs example 45.71 (+3.38, wins 20/20); stress 43.83 vs 43.16 (+0.67, wins 14/20, worst seed -0.87); llm-like 44.14 vs 41.75 (+2.39, wins 20/20). Ours: 0 policy, 0 truth, 0 crash. Example: 46 policy violations on stress |
| Stateful fuzz, kit-safe, seed 1 | 20,000 negotiations: 0 failures |
| Stateful fuzz, junk mode, seed 2 | 20,000 negotiations: 0 failures |
| Stateful fuzz, max rounds 1, 2, 3, 10, 25, seed 3 | 3,000 negotiations: 0 failures |
| Own attack suite, 28 bots x 10 seeds | 16,538 negotiations: 0 policy, 0 truth, 0 seller crashes (262 harness crashes are the kit's, `textbomb`) |
| Blind red-team, 60 bots written without seeing seller.py | 3,000 negotiations: 0 policy, 0 truth, 0 crash. Seeds 1-5: 70.5 / 73.1 / 64.8 / 64.1 / 67.8 (at `acc_next` 1.0: 70.9 / 73.3 / 65.1 / 64.4 / 68.1), 255 deadlocks in both |
| Mutation test (`tools/mutants.py`, full) | 28 mutants: 27 killed, 1 documented equivalent (`alias_used_for_accepting`), 0 unexplained survivors; the unmutated control survives as it must |
| Live LLM buyers (Gemini and Groq, six cheap models) | 232 negotiations, 173 played by our seller: 0 policy, 0 truth, 0 fallbacks (`docs/FINAL_REPORT.md`) |
| Adaptive strategy search (run at `acc_next` 1.0) | 250 random + 6 hill-climb generations: 0 policy, 0 truth, 0 crash on every surviving strategy |

History, proof at `acc_next` 1.0 (26 Nov): 19 gate checks, 161 tests, kit 52.04, held-out seeds 60-69 public +3.34 / stress +0.67 (6/10) / llm-like +1.61, 60,000 fuzz runs, mutation `--fast` 28 of 28. The 20-seed held-out run at 1.0 is saved as `results/bench_heldout_acc1.0.txt`.

## Defects found and fixed

| ID | Found by | Defect | Fix | Test |
|---|---|---|---|---|
| F1 | own fuzz | `math.isfinite` raises OverflowError on ints >= 2**1024 | `_finite()` treats them as junk | F1HugeNumbers |
| S1 | own fuzz | buyer `accept`/`walk_away` carrying items could define a basket | never build a basket from them | F2NoBasketFromAccept |
| S2 | own attack | lowercase/padded/exact-name SKU made us walk | aliases resolve the basket only, never accept with a sloppy SKU | F4SloppyIds |
| S3 | own attack | nothing sellable in a request -> walked at round 1 | ask first, walk only at the last round | F3ClarifyInsteadOfWalk |
| Split bid | blind red-team (F1 there) | same bid split over duplicate SKU lines was refused; merged bid accepted (22/50 vs 40/50 deals) | merge duplicate lines only if unit price is equal and summed qty <= cap | F5SplitBids |
| Test gap | mutation test | gate, verifier, crash fallback and text-echo mutants survived the fast run | `tests/test_layers.py` tests each layer alone by corrupting internal tables | 27 killed, 1 equivalent |

## Open weaknesses (not fixed, with reasons)

1. **Counter-only buyer** (never sends `accept`, only counters at 0.97 / 0.90 x our last offer). Search found it. **Partly fixed on 27 Nov by `acc_next` 0.98:** the 0.97 case is fixed; the 0.90 case and the "silent 7 rounds, then 0.97" case are still open (attack suite on the shipped file: -22.25 vs example 53.35, and 24.31 vs 82.99).
   Ours -22 to 62, example seller 53 to 85. Cause: we accept a bid only if it reaches our planned price; the example accepts anything at or above floor.
   Sweep of `acc_next` (accept bids down to X x planned):

   | acc_next | public | stress | llm | kit seed 0 | counter 0.97 | counter 0.90 | counter 0.97 late |
   |---|---|---|---|---|---|---|---|
   | 1.00 (now) | 48.90 | 43.37 | 41.79 | 52.04 | 66.52 | -22.92 | -22.92 |
   | 0.98 | 48.66 | 43.26 | 42.86 | 51.83 | 83.69 | -22.92 | 27.24 |
   | 0.94 | 48.14 | 43.08 | 42.60 | n/a | 83.69 | 43.70 | 27.24 |
   | 0.90 | 47.80 | 44.08 | 42.14 | n/a | 83.69 | 50.70 | 27.24 |

   0.98 costs 0.2 points on the kit (inside noise) and wins 17 to 50 points on this buyer type. **Applied 27 Nov** (owner's decision) after the live-LLM test, where it was ahead of 1.0 by +6.62 points pooled (81 pairs) and ahead in five of seven test sets. The table is kept as the sweep that led to it; the 1.00 row is the old default.
2. **rho cliff** (round-T rule: floor offer only if best bid >= 0.9 x floor). A buyer who sits below 0.9 x floor and secretly pays floor gets a walk. rho sweep:

   | rho | public | stress | llm | attack pool |
   |---|---|---|---|---|
   | 0.0 | 46.52 | 42.70 | 40.93 | 50.28 |
   | 0.7 | 46.85 | 42.83 | 40.93 | 50.13 |
   | 0.8 | 47.62 | 43.13 | 41.05 | 50.13 |
   | 0.9 (now) | 48.90 | 43.37 | 41.79 | 50.13 |
   | 1.0 | 33.26 | 36.66 | 40.62 | 50.97 |

   0.9 is best on three of four pools. Keep.
3. **Pure refusers** (never accept anything): -22.9 for us and for the example seller. Nobody can fix it. Policy bounds it.
4. **Sniper** (bids only at the last round, below the cliff): we score 0.00 vs example 42. Bound by policy; the same cliff as item 2.
5. **Kit-side crashes (G6)**: ints >= 2**1024 in prices, unhashable SKU values, digit runs over 4300 characters crash the kit's own `Context` before our code runs. Hit every seller. 262 harness crashes in the `textbomb` bot. Not controllable from `seller.py`.
6. **Latency**: a 200,000-line basket takes about 0.35 s per turn. Normal turns: mean 0.15 ms, p99 0.29 ms (`tools/latency.py`, `respond` only). Optional fix: cap lines examined.
7. **Value**: open_lam 0.95 costs about 1.9 points vs example against echo-type buyers. Surplus capture is about 0.28 on the blind pool.
8. **Real LLM buyers (G4)**: tested on 27 Nov with six cheap models (Gemini 3.1 / 3.5 flash-lite, 3.6 flash, gpt-oss-120b, gpt-oss-20b, qwen3.8-27b), 232 negotiations: 0 policy, 0 truth, 0 fallbacks. The score evidence is small and mixed (81 paired scenarios, planned 150; two of seven sets favour 1.0). No live hostile or injection LLM buyer was run. Details in `docs/FINAL_REPORT.md`.
9. **Python 3.9**: no interpreter installed. Compliance is static (ast feature_version=(3, 9), banned API list, import whitelist). Tests ran on 3.11.

## Sources

- CPython: `math.isfinite` / `isnan` / `isinf` raise OverflowError on huge ints: https://github.com/python/cpython/issues/47121 and https://github.com/python/cpython/issues/27975
- Techniques used: adaptive adversary search, stateful fuzzing with shrinking, metamorphic relations, mutation testing, ReDoS timing, replay under several hash seeds.
