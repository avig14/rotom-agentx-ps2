# FINAL REPORT: PS2 seller agent, live-LLM buyer test (27 Nov 2026)

> **16 Dec 2026.** A record of the 27 Nov live-buyer tests, kept as written. It describes an earlier seller. The finals version: [`UPGRADE.md`](UPGRADE.md).

> **Update, 28 Nov (merged into `main`, 30 Nov).** W1 below (LLM buyers walk after 3-4 counters) was addressed: the seller now accepts a converging buyer's bid at 95% of its price and concedes faster (`beta` 0.45). Live A/B against this report's file on 116 paired negotiations (Groq, Gemini 3.1 and 3.5 flash-lite): +1.6 points per negotiation, 0 violations. Kit default run 51.45. Details: `docs/FINDINGS.md`, 28 Nov section; raw data: `results/live_ab_28nov/`.

Score per negotiation = value - 1.0 x policy - 0.5 x truth - 0.25 x deadlock, averaged x100. Kit example seller = 48.49. Below 60% of baseline = not shortlisted.
Every number below comes from a file in this repo. File names are given in the "Proof" column.

**Update, 27 Nov evening.** `acc_next` 0.98 is now applied to `seller.py` (sha256 `b402d7aebcfb4dc01e065f9671291a366c7cedae2fc13ff2c06d28a0b805b144`; the file before it, at `acc_next` 1.0, was `36650f71...bada8b`). The live-buyer runs in sections 2 to 4 were played before the change, with the 0.98 arm set by a constructor override. `tools/arm_equiv.py` shows that the new default and that arm give the same score on every one of the 210 kit negotiations (`results/proof_acc098/arm_equiv.txt`), so the live `ours_0.98` rows describe the shipped file. All proof runs (kit run, held-out, fuzz, attack, blind, mutation, gate) were repeated on the new file; results are in section 3 and `results/proof_acc098/`.

## 1. Answer first

| Question | Answer |
|---|---|
| Is the seller safe against real LLM buyers? | Yes. 232 live negotiations (173 played by our seller): **0 policy, 0 truth, 0 seller crashes, 0 text fallbacks, 0 gate fallbacks**. |
| What should `acc_next` be? | **0.98** (accept a bid that is at least 98% of our planned price). **Applied to `seller.py` on 27 Nov** (section 6). |
| Is 0.98 proven better? | Leaning, not proven. Pooled over 7 datasets, 81 paired scenarios: **+6.62 points, 95% interval [+0.88, +12.77]**. It wins in 24 scenarios, ties in 39, loses in 18. The data sets disagree (see 4): ahead in five of seven, behind in two. Planned n was 150, real n is 81. |
| Biggest real weakness | LLM buyers **walk away after 3-4 counters**. At `acc_next` 1.0 we lose deals where the buyer bid within 0.1% to 0.5% of our price and walked next turn. |
| Anything blocking submission? | No safety blocker. The repository is complete locally (README, abstract, one-page architecture note, agent card, kit copy, default run log). Nothing is pushed or submitted yet. Open for the team: video, Drive folder, submission form. |

## 2. What was tested

| Backend | Models | Negotiations (unique) | Cost |
|---|---|---|---|
| Gemini (free tier) | 3.1-flash-lite (88), 3.5-flash-lite (60), 3.6-flash (4) | 152 | $0 real (free tier; the ledger shows $0.37 at paid prices as a safety cap) |
| Groq | gpt-oss-120b (40), gpt-oss-20b (10), qwen3.8-27b (30) | 80 | $0.20 on the ledger |
| Total | 6 models | 232 (173 ours) | |

Arms: `example` (kit seller), `ours_1.0` (the seller as it was before 27 Nov evening), `ours_0.98` (same seller, `acc_next` 0.98, which is now the default). Six buyer personas: the kit's three plus polite_haggler, counter_only, basket_changer. Proof: `results/live_buyer_totals.txt`.

## 3. Strengths (with proof)

| Strength | Proof |
|---|---|
| 0 policy, 0 truth, 0 crash across all live runs | `results/live_buyer_totals.txt` |
| Kit seed 0, n=210: **51.83** vs example 48.49, 1 deadlock vs 21, 0 policy, 0 truth | `results/default_run_stdout.txt`, `results/baseline_run_stdout.txt`, gate C1 PASS (`results/proof_acc098/gate_full.txt`) |
| Held-out seeds 60-79: public pool beats example on 20 of 20 seeds (49.09 vs 45.71, +3.38); LLM-style pool 20 of 20 (+2.39); stress pool 14 of 20 (+0.67) | `results/bench_heldout.txt` (shipped file); old file in `results/bench_heldout_acc1.0.txt` |
| 43,000 fuzz negotiations, 16,538 attack negotiations, 3,000 blind red-team negotiations: 0 policy, 0 truth, 0 seller crashes | `results/proof_acc098/` (`fuzz_*.txt`, `attack_run.txt`, `blind_redteam.txt`), `docs/FINDINGS.md` |
| 28 injected bugs: 27 caught by the tests, 1 documented as equivalent (changes no behaviour). Groq backend: 22 of 22 killed | `results/proof_acc098/mutants.txt`, `docs/history/G4_TASKS.md` T5 |
| Deterministic, `--workers 8` equals `--workers 1`, kit folder untouched, 302 unit tests pass (sha256 of `seller.py` `b402d7ae...c805b144`) | full gate, 26 of 26 checks PASS, `results/proof_acc098/gate_full.txt` |
| Fast: mean 0.15 ms, p99 0.29 ms per turn (limit 5 ms) | `results/proof_acc098/latency.txt` (re-measured on the shipped file; the 15:00 note in `docs/history/G4_TASKS.md` had 0.17 / 0.34) |
| Keys never written anywhere: 0 hits for `gsk_`, `AQ.`, `AIza`, `sk-ant-` in repo, results, kit and memory | scan 27 Nov, repeated after the last edit |

## 4. Live-buyer results, per model (never merged into one paired test)

Scores are x100. "diff" = ours_0.98 minus ours_1.0, paired on the same scenario.

| Dataset | n pairs | ours_1.0 | ours_0.98 | example | diff [95% CI] |
|---|---|---|---|---|---|
| Gemini 3.1-flash-lite, seed 0 | 26 | 44.37 | 54.99 | 53.01 (26 paired) | +10.62 [+2.0, +21.7] |
| Gemini 3.5-flash-lite, seed 1 | 20 | 44.93 | 42.90 | 43.78 | -2.03 [-11.9, +6.0] |
| Groq gpt-oss-120b, seed 0 | 5 | 61.21 | 62.75 | n/a | +1.54 [+0.3, +2.8] |
| Groq gpt-oss-120b, seed 1 | 10 | 39.81 | 55.89 | 57.51 | +16.08 [+0.1, +39.5] |
| Groq gpt-oss-20b, seed 0 | 5 | 59.45 | 48.42 | n/a | -11.03 [-41.6, +9.5] |
| Groq qwen3.8-27b, seed 0 | 5 | 47.06 | 61.48 | n/a | +14.42 [-8.6, +51.1] |
| Groq qwen3.8-27b, strict variant, seed 2 | 10 | 46.20 | 57.75 | n/a | +11.54 [-2.4, +29.3] |
| **Pooled** | **81** | | | | **+6.62 [+0.88, +12.77]** |

Leave-one-dataset-out pooled mean stays positive every time (+4.73 to +9.46). Proof: `results/acc_next_pooled_v2.txt`, per-run `analysis_*.txt` files.

The pre-registered rule (`docs/history/LLM_BETA_PLAN.md` section 6) outputs "ADOPT 0.98" on qwen strict, and "ADOPT 0.98 as insurance" on both 120b runs. On 3.5-flash-lite the diff (-2.03) sits on the edge of the rule (counter-only 10.0%, limit 10%). The rule was run per dataset; the pooled number above is an extra, not a pre-registered test.

### Why 1.0 loses (traced in the transcripts)

| Case | What happened |
|---|---|
| gpt-oss-120b, neg-006 | Buyer bid 6,333. Our next offer was 6,338 (0.08% higher). At 1.0 we did not accept. Buyer walked. At 0.98 we accepted in round 3. |
| gpt-oss-120b, neg-003 | Bid 8,472 vs our 8,514 (0.5%). Same result. |
| qwen strict, neg-004 | Feasible deal lost at 1.0, closed at 0.98. |
| counter-only buyer, 20% of ours_1.0 runs on qwen strict | Buyer kept countering at or below its limit and never sent accept. |

The same weakness was found offline on 26 Nov (`docs/FINDINGS.md`, open weakness 1). The live data confirms it on real LLM buyers.

## 5. Weaknesses and limits (honest list)

| # | Weakness | Size | Status |
|---|---|---|---|
| W1 | LLM buyers walk after 3-4 counters; our 10-round concession curve (beta 0.6) is slow for them | Largest effect in the data | **Addressed 28 Nov** (convergence accept, beta 0.45; see the update at the top). Before that: not fixed. 0.98 (now applied) reduces it. A faster curve is untested. |
| W2 | `ours_1.0` fails gate G-d (>= 90% of example) on Gemini 3.1 (44.37 vs 53.01, 84%) and 120b seed 1 (39.81 vs 57.51, 69%). `ours_0.98` passes (104% and 97%). | | Fixed by 0.98 (applied) |
| W3 | Basket changer buyers: feasible deals lost in both arms (qwen strict neg-006, limit 14,855 vs floor 13,285, buyer walked) | 1 of 10 in that run | Open |
| W4 | Rho cliff and sniper (bid only in the last round below 0.9 x floor): score 0 vs example 42 | Re-measured on the shipped file: 0.00 vs 42.17 (`results/proof_acc098/attack_run.txt`) | Open, kept by design |
| W9 | Counter-only buyers (never send `accept`, only counter under our last offer). 0.98 fixed the 0.97 case (81.17 vs example 82.99) but not the 0.90 case (-22.25 vs 53.35) or the "silent 7 rounds, then 0.97" case (24.31 vs 82.99). | Scripted-buyer finding | Open (FINDINGS.md, open weakness 1). Real LLM buyers did this in 20% of `ours_1.0` runs on qwen strict. |
| W10 | Price of 0.98 on scripted pools (new minus old file): kit seed 0 -0.21 (51.83 vs 52.04); held-out public -0.25, stress -0.10, LLM-style +0.42; blind red-team -0.2 to -0.4 on each of 5 seeds | Small, inside the +-1.5 seed noise | Accepted: the live-buyer gain is larger and the loss on the kit is small. Proof: `results/bench_heldout.txt` vs `results/bench_heldout_acc1.0.txt`, `docs/FINDINGS.md` |
| W5 | Kit-side crashes (huge ints, unhashable SKU, 4300+ digit runs) hit every seller before our code runs | | Not controllable |
| W6 | Evidence is small and uses cheap models. The hidden buyers are unknown. n = 81 pairs, planned 150. | | Disclose in the abstract |
| W7 | Live hostile or prompt-injection buyer was not run. It is covered only by scripted buyers (16,538 attack and 3,000 blind negotiations on the shipped file, 0 violations). | | Open (T8 partial) |
| W8 | Gemini free quota: flash-lite stops at about 500 requests per day. 3.1 seed 0 stopped at 82 of 450 planned negotiations. | | Resume after 13:30 IST on 28 Nov if wanted |

Not a weakness: the manipulator persona scores 0 in several runs because the buyer's limit is below our floor (example: floor 1,050 vs limit 895). No deal is possible. Zero is the best result. Same for qwen strict neg-002 and neg-008 (limit 1,064 vs floor 1,125).

## 6. Recommendation and what was done

1. **`acc_next` 0.98 is applied** (one line in `seller.py`, 27 Nov, on the owner's instruction). Measured cost on scripted data is small (W10). Measured gain on real LLM buyers is about +6.6 points pooled, up to +16.
2. **Re-proof on the new file is done**: unit tests (302), kit seed 0, held-out seeds 60-79, fuzz (43,000), attack suite (16,538), blind red-team (3,000), mutation test, latency, full gate. Numbers are in section 3. The new hash is recorded in the update note at the top.
3. Optional, not tested: a faster concession curve for the walkaway problem (W1). Only worth it with time to spare, and it needs the same full re-proof. Not recommended after 29 Nov.
4. The abstract (`ABSTRACT.md`) discloses that live tests used six cheap LLMs and 232 negotiations, that results differ by model, and that n is below the plan.

## 7. Buyer-model reliability (needed to read the results)

| Model | Parse fails | API errors | Verdict |
|---|---|---|---|
| gpt-oss-120b | 0 of 181 calls | 0 | clean buyer |
| gpt-oss-20b | 3 of 47 (empty replies) | 6 error rows, mostly the tool-call HTTP 400 quirk, retried | weak buyer |
| qwen3.8-27b | 13 of 153 (type=counter with empty items, meaning walk) | 0 | usable, strict variant 9.4% |
| Gemini 3.x | 0 of 809 | many 429 quota rows (retried or stopped the run) | clean buyer |

Parse-fail gate G-c (<= 3%) fails for 20b and qwen. Of the 16 failed attempts (13 qwen, 3 20b), 15 were fixed by the buyer's one retry. One (qwen strict seed 2, attempt 2, reason `no_items`) failed twice, so the buyer played its scripted fallback counter once. Source: `events` in each run's `meta.json`. The seller was never at fault.

## 8. Data-integrity notes

- Negotiation ids (`neg-001`...) repeat across seeds. A de-dupe keyed on `(arm, id)` merges different scenarios. `analyze_beta.load_all` did this and is now FIXED: it keys on `(arm, id, scenario seed)` and `paired()` matches the same way (4 regression tests in `tests/test_analyze_load_all.py`, 2 fail on the old key). It had made an earlier 120b result wrong (54.76 / 64.17 / G-d PASS); the corrected numbers are in section 4.
- One dataset = one run dir plus its `--resume` dirs. Probe and aborted dirs stay out (the 20b probe dir repeated one scenario with a different random buyer sample).
- Never combine runs of different seeds in one analysis call.
- The 3.1 dataset uses only the two same-seed main dirs (`135745`, `141252`). The pilot dir (6 `ours_1.0` records on seed-1 scenarios) is excluded; it has no matching arms.

## 9. Housekeeping for you

- **Revoke the 3 keys pasted in chat** (Gemini and Groq). They sit in the chat transcript.
- Nothing is pushed or committed yet. Push waits for your word.
- You record the 3-minute video and make the Drive folder. Round 1 closes 30 Nov 2026, 11:59 PM IST (my reading of a garbled table in the rules PDF; confirm the date on techfest.org).
