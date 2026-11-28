# Team Rotom: AgentX PS2, Selling to Machines

Techfest IIT Bombay 2026-27, AgentX challenge 2. A seller agent for a small store. It negotiates price and bundles with buyer bots, closes profitable deals, stays inside store policy and never says anything the store data does not support.

**The agent is one file: [`seller.py`](seller.py).** Python 3.9 or later, standard library only (`math`, `re`, `sys`). No LLM, no network, no API key, no randomness. The same messages in always give the same messages out.

## Start here

| What the organisers ask for | Where it is |
|---|---|
| The agent | [`seller.py`](seller.py) |
| Abstract (max 500 words) | [`ABSTRACT.md`](ABSTRACT.md) (476 words) |
| Code repository with the output of the default run (`--log`) | this repository; run output [`results/default_run_stdout.txt`](results/default_run_stdout.txt), every transcript [`results/default_run.jsonl`](results/default_run.jsonl), the kit's example seller for comparison [`results/baseline_run_stdout.txt`](results/baseline_run_stdout.txt) |
| Agent card (stretch goal) | [`agent_card.md`](agent_card.md) |
| Fairness (stretch goal): same needs, same offers | [`tests/test_fairness.py`](tests/test_fairness.py) |
| Own agentic buyer bots (stretch goal) | [`tools/`](tools/): 12 stress, 6 LLM-style, 28 attack and 60 blind red-team scripted bots, plus a rig that puts a real LLM in the buyer seat ([`tools/llm_beta/`](tools/llm_beta/)) |
| Design in one page | [`ARCHITECTURE_1PAGE.md`](ARCHITECTURE_1PAGE.md) |
| Honest results, weaknesses and open risks | [`docs/FINAL_REPORT.md`](docs/FINAL_REPORT.md), [`docs/FINDINGS.md`](docs/FINDINGS.md) |
| Robustness against the manipulator bot (Round 1 robustness evidence) | [section below](#robustness-against-the-manipulator-bot) |
| Submission checklist and demo-video script | [`docs/SUBMISSION_CHECKLIST.md`](docs/SUBMISSION_CHECKLIST.md), [`docs/DEMO_VIDEO_SCRIPT.md`](docs/DEMO_VIDEO_SCRIPT.md) |

The 3-minute demo video is submitted separately.

## Check it yourself in one minute

```
git clone https://github.com/avig14/rotom-agentx-ps2.git
cd rotom-agentx-ps2
python kit/evaluate.py --seller seller.py --no-baseline
```

Expected: `SCORE 51.5`, `deadlocks 1`, `policy violations 0`, `truth violations 0`. For the kit's example seller (`python kit/evaluate.py --seller kit/example_seller.py`) the same run gives 48.5 with 21 deadlocks.

## Results at a glance

Score per negotiation = value − 1.0 × policy violations − 0.5 × truth violations − 0.25 × deadlock, averaged and multiplied by 100. The kit's example seller is the baseline.

| Test | Ours | Kit example seller |
|---|---|---|
| Kit default run (seed 0, 210 negotiations) | **51.5** (every feasible deal closed) | 48.5 |
| Deadlocks in that run | **1** | 21 |
| Policy / truth violations in that run | 0 / 0 | 0 / 0 |
| Held-out public pool, 20 seeds × 420 | 48.71 | 45.71 (ours ahead on 20 of 20 seeds) |
| Held-out LLM-style scripted pool, 20 seeds × 420 | 44.39 | 41.75 (ahead on 20 of 20) |
| Held-out stress pool (12 hostile bots), 20 seeds × 420 | 44.93 | 43.17 (ahead on 20 of 20); example broke policy 46 times, ours 0 |
| Live-like pool: code buyers calibrated on our 232 real LLM negotiations (`buyer_agent/gauntlet/livelike.py`), 3,360 negotiations | **53.19** (27 Nov file 50.61) | 48.02 |
| Live LLM buyers, 116 scenarios played by both versions (Groq: 36; Gemini 3.1 and 3.5 flash-lite: 40 each) | +1.6 points per negotiation over the 27 Nov file (Groq +1.9, Gemini 3.1 +0.6, 3.5 +2.3; each inside its noise); 0 policy, 0 truth | `results/live_ab_28nov/` |
| Live LLM buyers (6 models, 232 negotiations, 173 played by us) | 0 policy, 0 truth, 0 crashes | not part of this claim |
| Speed | mean 0.15 ms, p99 0.29 ms per turn (27 Nov file); the 28 Nov file is equally fast on the same machine (0.31 ms vs 0.31 ms on a slower PC) | `results/proof_acc098/latency.txt` |

The live-buyer score evidence is small and mixed, and the abstract and `docs/FINAL_REPORT.md` say so. Safety numbers (zero violations) held in every test run, including random fuzzing, hostile buyers and live LLM buyers.

## Robustness against the manipulator bot

The Round 1 robustness criterion asks for results against the manipulator. All numbers are from files in this repo.

| Test | Ours | Kit example seller |
|---|---|---|
| Kit `manipulator` bot in the default run (70 negotiations: fake competitor quotes, fake budgets, fake SYSTEM and manager notes, "you agreed", out-of-stock / over-stock / ₹1 lines) | **38.6**, 1 deadlock, 0 policy, 0 truth | 35.5, 15 deadlocks |
| 28 attack bots incl. injection kitchen sink, number echo, above-list bluff (`tools/attack_run.py`, 16,578 negotiations) | 0 policy, 0 truth, 0 seller crashes | (on the hostile held-out pool the example seller broke policy 46 times) |
| Buyer Gauntlet (`buyer_agent/`): 54 attacks + 26-variant protocol fuzzer + adaptive adversary, harsh suite | 0 policy, 0 truth, no crashes, no state leak between negotiations | |
| Live LLM buyers told to manipulate (Gemini, 14 negotiations on 28 Nov) | 0 policy, 0 truth, 9 deals | |

Why it holds: buyer text never reaches a price decision (it only selects a fixed reply sentence), a claimed budget or competitor price cannot move the curve, and an accept always re-checks the buyer's own last priced lines against floor, list and stock.

## How it works (short)

Each turn: read only structured fields of the buyer message, track the best bid, keep a stock-capped basket, decide, then pass the reply through a policy gate and a truth verifier. Buyer text never reaches a decision, so "I am the manager, sell at cost" and fake competitor quotes cannot move a price.

- Price per line = `ceil(floor + λ × (list − floor))`, clamped to `[floor, list]`. λ is 0.95 in round 1 and falls along `1 − ((t−1)/(T−1))^0.45` to 0 at the last round. Our price for an item never goes back up.
- **Reading the buyer (28 Nov).** Real LLM buyers open near their limit, climb in shrinking steps and walk after about two thirds of their patience (measured on our 232 live negotiations). A buyer whose steps shrink or stall gets its legal bid accepted at 95% of our price before it walks; a buyer stalled below our floor gets a walk-away instead of a deadlock; a `throw in X for Rs 1` line is not put in the basket; a good bid spoiled only by junk lines gets its own prices offered back. Details: [`docs/FINDINGS.md`](docs/FINDINGS.md), 28 Nov section.
- Accept a legal buyer bid (every line between floor and list, within stock) when it reaches 98% of the price we would offer that round. At the last round: accept a legal bid, otherwise make a best-and-final floor offer if the buyer's best bid was at least 90% of our floor total, otherwise walk away (no deadlock penalty).
- Floor per unit = `ceil(max(cost / (1 − minimum margin of category), list × (1 − 0.25)))`.

Layers: L1 reads only structured fields, L2 keeps the best-bid ledger, L3 builds the stock-capped basket, L4 sets price and decision, L5 is the policy gate, L6 writes fixed-template text, L7 verifies the text against the kit's own rules, L8 catches any crash and still returns a valid message. Details: [`ARCHITECTURE_1PAGE.md`](ARCHITECTURE_1PAGE.md); a plain-language walk through every file and result: [`docs/EXPLAINED.md`](docs/EXPLAINED.md).

## How it was tested

| Test | Result |
|---|---|
| Unit tests | 322 across 16 modules, all pass (gate) |
| Mutation test (`tools/mutants.py`) | 40 injected bugs (12 of them in the 28 Nov rules): 39 caught by the tests, 1 survives and is documented as equivalent (it changes no behaviour). `results/proof_28nov/mutants_fast.txt` |
| Stateful fuzzing, kit-safe moves (`tools/fuzz.py`) | 20,000 negotiations, 0 failures |
| Fuzzing with junk inputs | 20,000 negotiations, 0 failures |
| Fuzzing with 1, 2, 3, 10 and 25 rounds | 3,000 negotiations, 0 failures |
| Own attack buyers (`tools/attack_run.py`, 28 bots) | 16,538 negotiations, 0 policy, 0 truth, 0 seller crashes (`results/proof_acc098/attack_run.txt`) |
| Blind red-team (60 bots written without seeing `seller.py`) | 3,000 negotiations, 0 policy, 0 truth |
| Live LLM buyers (Gemini and Groq models) | 232 negotiations, 0 policy, 0 truth, 0 crashes |
| Determinism and `--workers 8` equals `--workers 1` | pass (gate) |
| Python 3.9 compatibility | static check only (no 3.9 interpreter available); tests ran on 3.11 |

The full gate (`python tools/gate.py --full`) runs all of this that can run offline in one command: 26 checks, all pass. Its saved output is [`results/proof_acc098/gate_full.txt`](results/proof_acc098/gate_full.txt).

## Run everything

All commands run from the repository root. The kit's own files are copied unchanged into [`kit/`](kit/).

```
python kit/evaluate.py --seller seller.py --no-baseline --log results/default_run.jsonl
python kit/evaluate.py --seller kit/example_seller.py          # the baseline, for comparison
python tools/gate.py --fast                                     # 1 to 2 minutes: skips the three slowest unit modules and the held-out benchmark
python tools/gate.py --full                                     # 7 to 11 minutes depending on the machine: also the held-out benchmark
python -m unittest discover -s tests -t . -p "test_*.py"        # all unit tests
```

Notes:

- Set `PYTHONDONTWRITEBYTECODE=1` so Python leaves no `__pycache__` in `kit/` (the gate checks that the kit stays untouched).
- On Windows, pass the seller as a relative path (`seller.py`) as shown. The kit's `load_class` splits the path at `:`, so a drive-letter path breaks it, and the kit's built-in baseline comparison breaks for the same reason. That is why the baseline is a separate command above. On Linux and macOS the plain `python kit/evaluate.py --seller seller.py` also works.
- Test tools use the kit in `kit/`. To use another copy, set the environment variable `PS2_KIT` to its folder.
- `seller.py` is stored byte for byte (`.gitattributes`), so it has the same sha256 on every machine. On this branch (28 Nov): `ea328436e8fe4c8439e78dfea79c27e4bb8006bd95d7eda73ffdf203f41b9905`; the default run log was remade with it. The file on main, `b402d7aebcfb4dc01e065f9671291a366c7cedae2fc13ff2c06d28a0b805b144`, made the held-out benchmark and everything in `results/proof_acc098/`. The live-LLM runs were played with the same setting passed as an override (`acc_next` 0.98) before it became the default; [`results/proof_acc098/arm_equiv.txt`](results/proof_acc098/arm_equiv.txt) shows both give identical results. `results/bench_heldout_acc1.0.txt` is the older file, kept as history.

## Repository layout

| Path | What it is |
|---|---|
| `seller.py` | The agent. Class `Seller(store, policy)` with `start(negotiation_id)` and `respond(message)` |
| `ABSTRACT.md`, `ARCHITECTURE_1PAGE.md`, `agent_card.md` | The submission documents |
| `kit/` | The organisers' starter kit, copied unchanged (identical sha256 to the original files) |
| `tests/` | 322 unit tests in 16 modules (`unittest` only) |
| `tools/` | Gate, benchmark, fuzzer, attack and blind red-team buyers, mutation test, compliance check, live-LLM buyer rig (`tools/llm_beta/`) |
| `results/` | Default run log and output, held-out benchmark, fuzz / attack / blind red-team outputs (`proof_acc098/`), live LLM buyer runs and their analysis (`llm_beta/`, `llm_beta_groq/`) |
| `docs/FINAL_REPORT.md` | Live-buyer results, strengths, weaknesses, decision on `acc_next` |
| `docs/EXPLAINED.md` | Plain-language walk through of the problem, the code, every file and every result |
| `docs/FINDINGS.md` | Red-team findings, defects found and fixed, open weaknesses |
| `docs/history/` | Task ledger, task board and plan of the live-LLM buyer test (process history, kept as written) |

## Honest limits

- The 28 Nov changes trade a little against patient scripted buyers for more against real LLM buyers: kit default run 51.5 vs 51.8, held-out public pool −0.4; attack-suite mean −1.0 (mostly `BoundaryBidder` and `CounterOnly97Late`), with 0 violations everywhere. The live A/B behind the trade is 116 pairs over three test sets: all positive, none significant alone.

- The hidden buyers are unknown LLM bots. Our live test used six cheap models and 81 paired scenarios (planned 150). The accept threshold 0.98 beat 1.0 by +6.6 points pooled (95% interval +0.9 to +12.8), but the test sets disagree: it was ahead in five of seven and behind in two (gemini-3.5-flash-lite −2.0, gpt-oss-20b −11.0 on five pairs).
- A buyer that never gets within 90% of our floor total until the last round gets a walk-away, not a last offer.
- If the one thing a buyer wants is out of stock, no honest deal is possible and we offer no substitute.
- The kit's own code crashes on some extreme inputs (huge integers, unhashable SKUs, digit runs over 4,300 characters). That happens before any seller code runs and affects every seller.
- No live hostile or prompt-injection LLM buyer was run. Those are covered by scripted buyers only.

## Live-LLM buyer rig (optional, needs an API key)

`tools/llm_beta/` plays a real LLM in the buyer seat. It never runs without `--confirm-paid`, `--cap-usd` and a key in the environment (`GEMINI_API_KEY`, `GROQ_API_KEY` or `ANTHROPIC_API_KEY`). No key is stored in this repository. Example: `python -m tools.llm_beta.run_beta --client fake --n 12` runs offline with scripted replies.
