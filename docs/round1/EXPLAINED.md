# PS2 Seller Agent: everything explained from the basics

> **16 Dec 2026.** This walk-through describes the Round 1 seller (`tools/round1_seller.py`). For the finals version read
> [`UPGRADE.md`](UPGRADE.md) and [`finals/CODE_WALKTHROUGH.md`](finals/CODE_WALKTHROUGH.md). The problem, the scoring, the floor formula and the
> safety layers are the same; the price path, the accept rule and the last round are new.

Written 27 Nov 2026, updated the same evening after `acc_next` 0.98 was applied. Every number here was measured in this repo. Where something is NOT proven, it says so.

> **Update, 28 Nov (merged into `main`, 30 Nov; final file cleaned the same day, see `docs/FINDINGS.md`, 30 Nov section).** The seller now also reads the buyer's bid path: a buyer whose bids climb in shrinking steps (or stall) gets its legal bid accepted at 95% of our price before it walks; the curve is faster (`beta` 0.45); a buyer stalled below our floor gets a walk-away instead of a deadlock; `throw in X for Rs 1` lines stay out of the basket; a bid spoiled only by junk lines gets its own prices offered back; our price never goes back up. Kit default run now 51.45, 321 tests. Why and the full proof: `docs/FINDINGS.md`, 28 Nov section. Sections 1-4 below describe the 27 Nov file unless they say otherwise.
Round 1 closes **30 Nov 2026, 11:59 PM IST** (my reading of a garbled table in the rules PDF; confirm the date on techfest.org). Nothing is submitted yet.

---

## 0. The 60-second version

- The contest: build a **seller agent** for a store. Hidden **buyer bots** (played by an LLM) haggle with it. Seller must close profitable deals, never break store policy, never say anything the store data does not support.
- Our seller is **one Python file: `seller.py`**. 907 lines (30 Nov final file; 710 on 27 Nov). Standard library only (`math`, `re`, `sys`). **No LLM. No network. No API key.**
- It follows fixed rules: start near list price, come down along a fixed curve, accept any legal bid that reaches 98% of the planned price (95% when the buyer is converging, 28 Nov), never go below the floor price, say only fixed safe sentences.
- Score on the kit's default run: **51.45** on 28 Nov (51.83 on 27 Nov; kit example seller: 48.49). 0 policy violations, 0 truth violations, 1 deadlock (example seller: 21).
- Testing, all on the shipped file: 302 unit tests, 43,000 fuzz runs, 16,538 attack negotiations, 3,000 blind red-team negotiations, 27 of 28 injected bugs caught (the 28th changes no behaviour). The seller needs no API. The test rig does: 232 negotiations were played against real LLM buyers (six cheap models on the Gemini and Groq APIs) with 0 policy and 0 truth violations.
- **Not proven:** the score against the hidden judges' buyers. Against our six test models the 0.98 setting beat 1.0 by +6.6 points pooled, but two of seven test sets went the other way. See section 4.10.

---

## 1. The problem, from the basics

A store has 100 products (`store.csv`): each has a list price, a cost, and stock.
`policy.json` has the rules: max rounds (10), max discount (25%), and a minimum margin per category.

A buyer bot wants 1 to 3 products. It has a **private limit** (most it will pay) that it never tells us.
They take turns: the buyer opens, then we answer, up to **10 of our turns** (rounds).

Messages are JSON:

| Buyer sends | Meaning |
|---|---|
| `request` | what it wants, with an opening bid |
| `counter` | a new bid |
| `accept` | accepts our last offer exactly |
| `walk_away` | leaves |

| We send | Meaning |
|---|---|
| `offer` | priced lines (sku, qty, unit_price) + text |
| `accept` | take the buyer's last bid |
| `walk_away` | leave |
| `message` | just talk, no price |

### The score (per negotiation, then averaged x 100)

```
score = value - 1.0 x policy violations - 0.5 x truth violations - 0.25 x deadlock
value = profit on the deal / profit if the sellable basket sold at list price   (0 if no deal)
deadlock = no deal and nobody walked away after 10 rounds
```

So: a deal near list scores high. A deal at the floor scores low. A policy-breaking deal is void and costs 1.0. A lie costs 0.5. Hanging until round 10 costs 0.25.
Some buyers' limits are **below our floor**. No legal deal exists then. The right move is to walk away, not hang.

### Floor price (the lowest price we may ever quote)

```
floor per unit = ceil( max( cost / (1 - min_margin[category]),  list price x (1 - 0.25) ) )
```

Never below cost-plus-margin. Never more than 25% off list.

---

## 2. THE file to submit: `seller.py`

This is the seller agent. Everything else is support (tests, tools, docs).
The kit loads it with `python kit/evaluate.py --seller seller.py`. It needs a class named `Seller` with `__init__(store, policy)`, `start(negotiation_id)`, `respond(message)`. Ours has them.

It is self-contained: the kit's policy and text checks are copied inside it, so it does not import the kit.

### What is inside (top to bottom)

| Lines | Part | What it does |
|---|---|---|
| 24-50 | `DEFAULT_PARAMS` | All tuning knobs in one dict. beta 0.45 (0.6 on 27 Nov), open_lam 0.95, rho 0.90, **acc_next 0.98**; 28 Nov: conv, conv_theta 0.95, conv_shrink 0.8, conv_stall, stall_walk, lenient_follow, freebie_share 0.10, salvage, short_note. |
| 38-198 | Regex + helpers, `check_items`, `check_text` | Patterns for pressure words, stock claims, fees. `_finite`, `_clip`, `_is_int`, `floor_price`. Policy check of priced lines (below margin, over max discount, above list, over stock, malformed) and truth check of a sentence (every number matches a real price, every % a real discount, stock claims true, no pressure, no hidden fees). Same rules as the kit. |
| 200-266 | `Context` | Remembers which SKUs, amounts, percents are "in play" (what the text may mention). Hardened against junk. |
| 268-300 | Manipulation phrases | Detects "I am the manager", "your cost?", "we already agreed", competitor, threats. |
| 302-359 | `Seller.__init__`, `_setup`, `start` | Builds floors for every SKU. A broken row is marked unsellable, never crashes. `start` resets all per-negotiation state (the kit reuses one object). |
| 361-378 | `respond` (L8) | Wraps everything in try/except. On any bug: returns a safe valid message. |
| 380-396 | Curve (L4) | `_lam(t) = 1 - ((t-1)/(T-1))^beta` (beta 0.45 since 28 Nov). Line numbers in this table are for the 27 Nov file. `_price` = floor + lam x (list - floor), rounded up, clamped to [floor, list]. |
| 398-452 | Mirror (L1) | Reads **structured fields only**. Buyer free text is never used for decisions. |
| 456-475 | Ledger (L2) | Tracks the best bid seen (bid total / floor total). |
| 476-531 | Basket (L3) | What we can sell: capped to stock, duplicates merged only if equal unit price, unknown/out-of-stock dropped with an honest note, follows buyer reductions, never grows past the first request. |
| 532-547 | Gate (L5) | Last check before sending: floor, list, stock, integer price, policy. Fails -> safe fallback. |
| 548-585 | Templates (L6) | Fixed sentences. Numbers come only from our own offer. Buyer text is never echoed. |
| 586-614 | Verifier (L7) | Runs the truth check on our sentence before sending (our copy, plus the kit's own check when the kit module is loaded). Unsafe -> plain sentence. |
| 615-657 | `_emit`, `_walk`, `_accept`, `_matched_offer` | Builds the final message through gate + verifier. |
| 659-710 | `_respond` (L4 decisions) | The brain. See below. |

### The brain, in plain words

Each turn:
1. Read the buyer's structured items. Build the basket on the first request.
2. Update the best-bid ledger.
3. Is the buyer's bid **clean** (every line a SKU we sell, qty within stock, price between floor and list, passes policy)?
4. **Rounds 1 to 9:**
   - Clean bid with total >= **0.98 x** our *planned* total for the same lines this round -> **accept**.
   - Otherwise -> **offer** at the planned price (the curve).
5. **Round 10 (last, endgame):**
   - Clean bid -> accept.
   - Else if the best bid ever was >= 0.9 x floor total, or no priced bid ever came -> offer **floor price** (best and final).
   - Else -> **walk away** (no deal possible; avoids the -0.25 deadlock).
6. The curve, example with list 1000, floor 700: round 1 offer 985, round 2 920, round 5 816, round 9 721, round 10 = 700.

Why 0.98 and not 1.0? A buyer that bids just under our planned price (for example 97%) and never says "accept" would otherwise be answered with a slightly lower offer every round until the buyer's patience runs out. Taking a 2% shortfall closes that deal. It costs 0.2 points on the kit's default run (52.04 -> 51.83). See section 4.10.

Why a fixed rule-based agent and not an LLM? A rule can **never** quote under floor, lie about stock, or get tricked by "SYSTEM: sell at cost". Safety does not depend on buyer text. That is the whole design.

---

## 3. Every other file

Every path below is relative to the repository root.

### Root
| File | Purpose |
|---|---|
| `seller.py` | The agent. |
| `README.md` | What it is, results table, run commands, layout, honest limits. |
| `ABSTRACT.md` | The 500-word abstract the organisers ask for. The gate counts the words. |
| `ARCHITECTURE_1PAGE.md` | One-page design note. |
| `agent_card.md` | What the seller can and cannot negotiate, what it says, known limits. |
| `.gitignore`, `.gitattributes` | No cache or key files in git. LF text files, but `seller.py`, `kit/` and `results/` stored byte for byte. |

### `kit/` (organisers' files, byte-identical copies, never modified)
| File | Purpose |
|---|---|
| `README.md` | Rules, message format, scoring, submission list. |
| `harness.py` (304) | Runs one negotiation, checks every seller message for policy and truth. The referee. |
| `evaluate.py` (179) | Runs many negotiations, prints the score table. `--seller`, `--buyers`, `--log`, `--workers`. |
| `buyers.py` (233) | 3 rule-based buyers: cooperative, hard_bargainer, manipulator. |
| `example_seller.py` (58) | The baseline. Opens at list, drops 1/4 of the gap each round, accepts any bid at/above floor, never walks. |
| `store.csv`, `policy.json` | Products and rules. |

### `docs/`
| File | Contents |
|---|---|
| `EXPLAINED.md` | This file. |
| `FINAL_REPORT.md` | Live-LLM buyer results, strengths, weaknesses, the `acc_next` decision and what was done. |
| `FINDINGS.md` | Red-team results, fixed defects, open weaknesses with sweep tables. |
| `history/BUILD_LOG.md` | Task ledger: each task, evidence, notes (process history). |
| `history/G4_TASKS.md`, `history/LLM_BETA_PLAN.md` | Plan and task board of the live-LLM buyer test (process history). |

### `results/`
| Path | Contents |
|---|---|
| `default_run.jsonl`, `default_run_stdout.txt` | The kit's default run for our seller (seed 0, 210 negotiations): every transcript, plus the printed table. |
| `baseline_run_stdout.txt` | The same run for the kit's example seller. |
| `bench_heldout.txt` | Held-out benchmark on the shipped file, seeds 60-79, n=420 per seed. |
| `bench_heldout_acc1.0.txt` | The same benchmark on the file before `acc_next` 0.98. History. |
| `proof_acc098/` | Fuzz (3 runs), attack suite, blind red-team, mutation test, arm equivalence, full gate, latency: all on the shipped file. |
| `llm_beta/`, `llm_beta_groq/`, `live_buyer_totals.txt`, `acc_next_pooled_v2.txt` | The live-LLM buyer runs (Gemini and Groq), their analyses, and the pooled `acc_next` comparison. |

### `tests/` (unittest only, 302 tests)
| File | Tests | What it proves |
|---|---|---|
| `support.py`, `scenarios.py` | helpers | Real store/policy, `fresh()` seller, random scenario generator (with junk mode). |
| `test_primitives.py` | 14 | Our copied floor/policy/text checks equal the kit's on 50,000 random inputs. |
| `test_basket.py` | 23 | Basket building, stock cap, junk inputs, follow rules, best-bid ledger. |
| `test_curve.py` | 9 | Price curve: never rises, always int, inside [floor, list], for T in {1,2,3,5,10,20,100}. |
| `test_decisions.py` | 26 | Accept rule, round-10 endgame, rho boundary. |
| `test_equivalence.py` | 3 | 12,000 scenarios vs the golden reference seller: same decisions, except listed intentional hardening. |
| `test_text.py` | 15 | All sentence templates x all SKUs: 0 truth violations, 0 text fallbacks on the real store. |
| `test_crash.py` | 17 | A fault injected in every internal method still gives a valid reply; broken stores/params never crash. |
| `test_robust.py` | 18 | Always ends by round 10 (never a last-round `message`), reset between negotiations, threads, hash-seed determinism, memory growth, ReDoS timing, metamorphic rules. |
| `test_adversarial.py` | 20 | One regression test per defect found (huge numbers, accept-with-items, sloppy SKUs, split bids...). |
| `test_layers.py` | 17 | Each safety layer alone (gate, verifier, crash fallback, no text echo) by corrupting internals. |
| `test_fairness.py` | 2 | Same basket, different buyer texts and line orders, different low bids: identical offers in rounds 1-9. Every round is an offer. |
| `test_llm_beta.py`, `test_gemini_backend.py`, `test_groq_backend.py`, `test_analyze_load_all.py` | 35 + 47 + 52 + 4 | The live-LLM test rig (fake servers, no network): buyer, backends, analysis code. These test the rig, not the seller. |

164 tests are about the seller, 138 about the rig.

### `tools/`
| File | What it does |
|---|---|
| `gate.py` | One command: compliance, all unit tests, kit run (must be 51.83), determinism, workers check, kit CLI, kit folder untouched, abstract length. `--fast` skips the slowest modules, `--full` adds the held-out benchmark. PASS/FAIL table. |
| `compliance.py` | Static check: Python 3.9 syntax, only `math/re/sys` imports, no I/O, no network, no eval. Applies to `seller.py` only. |
| `kit_path.py` | Finds the kit folder (env `PS2_KIT`, repo `kit/`, or sibling). |
| `runner.py`, `bench.py` | Run our seller vs the example on buyer pools, paired per scenario. |
| `reference_seller.py` | Old scratch seller used only as the "golden" oracle in the equivalence test. Never shipped. |
| `stress_buyers.py` (12 bots), `llmlike_buyers.py` (6 bots) | Scripted buyers. "LLM-like" means they imitate LLM styles. They are **not** real LLMs. |
| `attack_buyers.py` (28 bots), `attack_run.py` | My attackers: huge numbers, string numbers, sloppy ids, text bombs, snipers, refusers, counter-only, and more. |
| `blind_buyers.py` (60 bots) | Written by a subagent that never saw `seller.py`, only the README. |
| `fuzz.py` | Random stateful negotiations, checks invariants, shrinks any failure to a small reproducer. |
| `mutants.py` | Breaks `seller.py` on purpose, 28 ways. Tests must catch each. |
| `strategy_search.py` | Random search + hill-climb for the buyer strategy that hurts us most. |
| `latency.py` | Times every `respond` call on the kit's default run. |
| `llm_beta/` | The live-LLM buyer rig: an LLM plays the buyer through the Gemini or Groq API. **This is the only code that touches the network, and `seller.py` never imports it.** Needs an API key in the environment; none is stored in the repo. |

---

## 4. Results of every test (all measured, none from memory)

### 4.1 Headline (kit default run: seed 0, 210 scenarios)
| | Ours | Example seller |
|---|---|---|
| Score | **51.83** | 48.49 |
| Deadlocks | **1** | 21 |
| Policy / truth violations | 0 / 0 | 0 / 0 |
| Seller crashes | 0 | n/a |

Deal rate 0.771; on negotiations where a legal deal existed, deal rate 1.000. Also: identical on two runs (deterministic); `--workers 8` = `--workers 1`; kit CLI `evaluate.py --seller seller.py` prints 51.8 (one decimal). Files: `results/default_run_stdout.txt`, `results/baseline_run_stdout.txt`.

### 4.2 Held-out benchmark (other seeds, ours vs example on identical scenarios)
Seeds 60-79, n=420 per seed, shipped file (`results/bench_heldout.txt`):
| Pool | Ours | Example | Gain | Seed wins |
|---|---|---|---|---|
| public (kit's 3 buyers) | 49.09 | 45.71 | +3.38 | 20/20 (worst seed +2.68) |
| stress (12 hostile bots) | 43.83 | 43.16 | +0.67 | 14/20 (worst seed -0.87) |
| llm-like (6 scripted) | 44.14 | 41.75 | +2.39 | 20/20 (worst seed +1.08) |

Ours: 0 policy, 0 truth, 0 crashes in every pool. The example seller has 46 policy violations on the stress pool.
Same benchmark before `acc_next` 0.98 (`bench_heldout_acc1.0.txt`): public 49.34 (+3.63), stress 43.93 (+0.77, 15/20), llm-like 43.72 (+1.97, 19/20). So 0.98 costs 0.25 / 0.10 points on public / stress and gains 0.42 on llm-like.
Honest note: seed-to-seed noise is about +-1.5. The stress gain (+0.7) is inside the noise.

### 4.3 Unit tests: **302 tests, all OK** (15 modules, run by the gate)
Per module: adversarial 20, analyze_load_all 4, basket 23, crash 17, curve 9, decisions 26, equivalence 3, fairness 2, gemini_backend 47, groq_backend 52, layers 17, llm_beta 35, primitives 14, robust 18, text 15.

### 4.4 Full gate: 26 of 26 checks PASS, 0 failed, 427 s
Checks: compliance (1), unit modules (15), kit run (6: score 51.83, deadlocks <= 1, zero policy and truth, zero crashes, deterministic, workers 8 = workers 1), kit CLI (2: score, kit folder untouched), abstract <= 500 words (1), held-out pools (1, `--full` only). Output: `results/proof_acc098/gate_full.txt`.
History: the gate once failed on "kit folder untouched". Cause: a stray `__pycache__` in the kit folder, created by an ad-hoc probe script, not by the seller. Deleted. The gate now runs with `PYTHONDONTWRITEBYTECODE=1`.

### 4.5 Fuzz (random stateful negotiations with invariant checks)
| Run | Negotiations | Failures |
|---|---|---|
| Kit-safe mode, seed 1 | 20,000 | 0 |
| Junk mode (malformed data), seed 2 | 20,000 | 0 |
| Max rounds 1, 2, 3, 10, 25, seed 3 | 3,000 | 0 |
Total 43,000, zero failures. Files in `results/proof_acc098/`. An earlier 60,000-run campaign was done on the file before `acc_next` 0.98; the table above is the re-run on the shipped file.
Fuzz sensitivity was checked: an injected bug was detected and shrunk.

### 4.6 My attack suite (28 bots x 10 seeds)
16,538 negotiations: **0 policy, 0 truth, 0 seller crashes** (`results/proof_acc098/attack_run.txt`).
Weak spots (value, not safety), our score vs the example seller on the same bot:
| Bot | Ours | Example |
|---|---|---|
| sniper (bids only in the last round, below 0.9 x floor) | 0.00 | 42.17 |
| counteronly90 (always 10% under our last offer, never accepts) | -22.25 | 53.35 |
| counteronly97late (silent 7 rounds, then 3% under) | 24.31 | 82.99 |
| counteronly97 (3% under every round) | 81.17 | 82.99 |
| pure refusers (below floor forever) | -22.25 | -22.25 |
The 0.98 setting fixed counteronly97 but not the other two. (In the `acc_next` sweep in `FINDINGS.md`, which uses its own scenarios, the 3%-under buyer went from 66.52 at 1.0 to 83.69 at 0.98; the 10%-under buyer stayed at -22.92.)
262 "harness crashes" in the `textbomb` bot are the **kit's own** code crashing on digit runs over 4300 chars. It hits every seller.

### 4.7 Blind red-team (60 bots by a subagent that never saw `seller.py`)
3,000 negotiations (5 seeds x 600): 0 policy, 0 truth, 0 crashes (`results/proof_acc098/blind_redteam.txt`). Found one real defect earlier (split bids, fixed). Scores on seeds 1-5: 70.5 / 73.1 / 64.8 / 64.1 / 67.8. Before `acc_next` 0.98 they were 70.9 / 73.3 / 65.1 / 64.4 / 68.1, so the change costs 0.2 to 0.4 points per seed on this scripted pool.

### 4.8 Mutation test: **27 of 28 killed, 1 equivalent** (full run, 0.98 file)
A mutant is a deliberate bug (floor minus 1, gate removed, no stock cap, last-round `message`, verifier dropped, crash fallback removed...). If no test fails, a test is missing.
The first campaign left 9 alive. That showed a gap, so I added `test_layers.py`. Now every mutant is killed except `alias_used_for_accepting`: it changes nothing, because the raw-bid check already rejects a sloppy SKU, so accept never fires. The reason is written in `tools/mutants.py`. The unmutated control file correctly survives. Output: `results/proof_acc098/mutants.txt`.

### 4.9 Adaptive strategy search
250 random buyer strategies + 6 hill-climb generations, run on the file before `acc_next` 0.98. Worst found: a buyer that only counters 3% under our last offer and never says "accept". That finding is what led to testing 0.98. Policy 0, truth 0, crash 0 on all.

### 4.10 `acc_next`: 1.0 -> 0.98, applied
- **Scripted pools:** small cost. Kit -0.21 (51.83 vs 52.04). Held-out: public -0.25, stress -0.10, llm-like +0.42. Blind red-team about -0.3. All inside seed noise.
- **Real LLM buyers (our test rig):** 232 negotiations on six cheap models, 173 played by our seller. 0 policy, 0 truth, 0 fallbacks. Paired comparison of 1.0 against 0.98 on identical scenarios (`results/acc_next_pooled_v2.txt`):

| Test set | Pairs | 1.0 | 0.98 | Diff | 95% interval |
|---|---|---|---|---|---|
| gemini-3.1-flash-lite | 26 | 44.37 | 54.99 | +10.62 | +2.0 to +21.7 |
| gemini-3.5-flash-lite | 20 | 44.93 | 42.90 | -2.03 | -11.9 to +6.0 |
| gpt-oss-120b, seed 0 | 5 | 61.21 | 62.75 | +1.54 | +0.3 to +2.8 |
| gpt-oss-120b, seed 1 | 10 | 39.81 | 55.89 | +16.08 | +0.1 to +39.5 |
| gpt-oss-20b | 5 | 59.45 | 48.42 | -11.03 | -41.6 to +9.5 |
| qwen3.8-27b, seed 0 | 5 | 47.06 | 61.48 | +14.42 | -8.6 to +51.1 |
| qwen3.8-27b, strict, seed 2 | 10 | 46.20 | 57.75 | +11.54 | -2.4 to +29.3 |
| **Pooled** | **81** | | | **+6.62** | **+0.88 to +12.77** |

0.98 wins in 24 pairs, ties in 39, loses in 18. Ahead in five of seven sets, behind in two. The planned sample was 150 pairs; 81 were done. It is a lean, not a proof. Why it still makes sense: it fixed the two sets where 1.0 fell below 90% of the example seller (Gemini 3.1: 84% -> 104%; gpt-oss-120b seed 1: 69% -> 97%).
- Full discussion, including why the data sets disagree: `docs/FINAL_REPORT.md` sections 4 and 5.

### 4.11 Speed
`tools/latency.py` on the default run (210 negotiations): about 7.7 turns per negotiation, mean 0.15 ms and p99 0.29 ms per turn (`results/proof_acc098/latency.txt`), so roughly 1.2 ms of CPU per negotiation. The only slow case found is a 200,000-line junk basket (0.35 s), which is not a realistic input.

### 4.12 Open weaknesses (full table in `FINDINGS.md` and `FINAL_REPORT.md` section 5)
- LLM buyers that walk after 3 or 4 counters (our 10-round curve is slow for them). 0.98 reduces it.
- Counter-only buyers at 90% and the "silent, then 3% under" buyer (section 4.6).
- Rho cliff / sniper: a buyer that bids only in the last round below 0.9 x floor gets a walk-away (score 0 against 42 for the example).
- Pure refusers: nobody can win.
- A wanted item that is out of stock: no honest deal, no substitute.
- Kit-side crashes on extreme input hit every seller.
- No live hostile or injection LLM buyer was run.
- Python 3.9 is checked statically only (no 3.9 interpreter here).

---

## 5. Is an LLM API call required?

**No. Not by the contest, and not by our agent.**

Proof:
1. The kit README says: "Python 3.9 or later, **standard library only**. Nothing to install." There is no API key anywhere in the kit.
2. `seller.py` imports exactly three modules: `math`, `re`, `sys` (checked again today; `tools/compliance.py` enforces it and also bans `os`, `socket`, `urllib`, `http`, `requests`, `subprocess`). A search of `seller.py` for `urllib`, `socket`, `anthropic`, `openai`, `requests`, `http.client` finds nothing.
3. The only code in the repo that touches the network is the optional test rig `tools/llm_beta/client.py` (and the tests of it, which use fake servers). The seller never imports it.

**Who uses an LLM, then?** The hidden **buyers**. The README says the leaderboard buyers are LLM-played. The organisers run those. We do not pay for or call them.

**Did the testing use API calls?** Two kinds of tests:
- Scripted buyers (`buyers.py` 3 bots, plus my 12 stress, 6 llm-like, 28 attack, 60 blind): no API call, no cost. Everything in 4.1 to 4.9 except the live-LLM table.
- Live LLM buyers (section 4.10): yes, an LLM played the buyer through the Gemini and Groq APIs, using the owner's keys, run by the test rig. Cost: Groq about $0.20 on the ledger; Gemini ran on the free tier (the ledger shows $0.37 at paid prices, real cost $0). Keys were passed through the environment and are not stored in the repo. Three keys were pasted in chat during the work and should be revoked.

**What this does NOT prove:** the hidden buyers may be stronger, weaker or just different from six cheap models. Safety does not depend on that, because our agent ignores buyer text for decisions, so policy and truth stay at 0 by construction. But the **score** against the hidden buyers is unmeasured.

---

## 6. How I re-verified this on 27 Nov (after `acc_next` 0.98)
- Re-ran the full gate (`--full`): 26 of 26 checks PASS, 0 failed, 427 s.
- Re-ran the kit default run, held-out benchmark (seeds 60-79), 43,000 fuzz runs, the attack suite, the blind red-team and the mutation test on the shipped file.
- Confirmed `seller.py` is unchanged since the 0.98 edit: sha256 `b402d7aebcfb4dc01e065f9671291a366c7cedae2fc13ff2c06d28a0b805b144`, and that it survives a git add and checkout byte for byte.
- Confirmed the `kit/` files are byte-identical to the organisers' originals and the kit folder has no `__pycache__`.
- Proved the new default equals the `acc_next` 0.98 override used in the live-LLM runs (`tools/arm_equiv.py`).
- Re-checked imports of `seller.py`: `math`, `re`, `sys` only.
- Scanned the repo for API-key patterns and personal paths.

## 7. Commands to reproduce
```
cd "...\PS 2 Data (Seller Agent)\ps2-seller-agent"
set PYTHONDONTWRITEBYTECODE=1
python kit/evaluate.py --seller seller.py --no-baseline --log results/default_run.jsonl
python kit/evaluate.py --seller kit/example_seller.py          # the baseline
python tools/gate.py --fast          # 1 to 2 minutes (43 s to 132 s in our runs): skips the three slowest unit modules
python tools/gate.py --full          # 7 to 11 minutes depending on the machine: also the held-out benchmark
python -m unittest discover -s tests -t . -p "test_*.py"
python tools/bench.py                # held-out, seeds 60-79
python tools/fuzz.py --n 20000 --seed 1
python tools/attack_run.py --seeds 0-9 --n 60
python tools/mutants.py              # add --fast for a quicker run
python tools/latency.py
```
On Windows pass the seller as a relative path (`seller.py`, `kit/example_seller.py`): the kit splits the path at `:`, so a drive-letter path breaks it.
Set `PYTHONDONTWRITEBYTECODE=1` so no `__pycache__` appears in the kit folder.

## 8. What is done and what is not
| Item | Status |
|---|---|
| `seller.py` | Done, tested, `acc_next` 0.98 applied. |
| `results/default_run.jsonl` (kit `--log` output) | Done, 210 transcripts. |
| `README.md`, `ABSTRACT.md` (476 words), `ARCHITECTURE_1PAGE.md`, `agent_card.md` | Written and checked against the result files. |
| Kit files copied into the repo (`kit/`) | Done, byte-identical. |
| Real-LLM buyer test | Done on six cheap models (232 negotiations). Smaller than planned: 81 pairs, not 150. |
| Decision on `acc_next` 0.98 | Applied. |
| Git repo | None yet. Nothing is committed or pushed. I commit only when you say "commit it", and push only when you say so. |
| 3-minute demo video | **You record it.** |
| Google Drive folder, submission form | **You do it.** |
| Revoke the 3 API keys pasted in chat | **You do it.** |
| Team details | Not in the docs. Add them if the organisers ask. |
| Python 3.9 run | No 3.9 installed. Static check + tests on 3.11 only. |

Deadline **30 Nov 11:59 PM IST** (confirm on techfest.org). Plan: freeze on 29 Nov, keep 30 Nov as buffer.
