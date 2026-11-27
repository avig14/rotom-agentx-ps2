# Red-team findings (26 Nov 2026, proof table re-run 27 Nov 2026 after `acc_next` 0.98)

Seller: `seller.py` (rule-based, stdlib only). Score = value - policy - 0.5 truth - 0.25 deadlock, x100.
All numbers below were measured in this repo. Noise between seeds is about +-1.5 points.

## Final proof table (shipped file, `acc_next` 0.98, sha256 `b402d7ae...c805b144`)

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
