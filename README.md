# Team Rotom: AgentX PS2, Selling to Machines

Techfest IIT Bombay 2026-27, AgentX Challenge 2. A seller agent for a small store: it negotiates price and bundles
with AI buyer agents over the kit's JSON messages, closes profitable deals, never breaks store policy and never
says anything the store data does not support.

**The agent is one file: [`seller.py`](seller.py).** Python 3.9 or later, standard library only (`math`, `re`, `sys`).
No LLM, no network, no API key, no randomness: the same messages in always give the same messages out.

Every number in this README comes from a file in this repository; the file is named next to it.

**Final Round 1 file (30 Nov 2026):** `seller.py`, 907 lines, sha256 `8e937e78...f19f218` (full hash in
[`results/proof_30nov/seller_sha256.txt`](results/proof_30nov/seller_sha256.txt)). It is the 28 Nov file minus 11
unreachable lines; behaviour is identical. Proof: [`results/proof_30nov/`](results/proof_30nov/) and `docs/FINDINGS.md`, 30 Nov section.

## Contents

1. [Start here](#start-here)
2. [Check it yourself in one minute](#check-it-yourself-in-one-minute)
3. [Results](#results)
4. [Evidence for each judging criterion](#evidence-for-each-judging-criterion)
5. [How it works](#how-it-works)
6. [How we learned what real LLM buyers do](#how-we-learned-what-real-llm-buyers-do)
7. [How it was tested](#how-it-was-tested)
8. [Our own agentic buyer bots](#our-own-agentic-buyer-bots)
9. [Run everything](#run-everything)
10. [Repository layout](#repository-layout)
11. [Honest limits](#honest-limits)

## Start here

| What the organisers ask for | Where it is |
|---|---|
| The agent | [`seller.py`](seller.py) |
| Abstract (max 500 words): impact, cost estimate, innovation, build summary | [`ABSTRACT.md`](ABSTRACT.md) (497 words) |
| One-page architecture note | [`ARCHITECTURE_1PAGE.md`](ARCHITECTURE_1PAGE.md) |
| Code repository with the output of the default run (`--log`) | this repository: [`results/default_run_stdout.txt`](results/default_run_stdout.txt), every transcript in [`results/default_run.jsonl`](results/default_run.jsonl); the example seller for comparison in [`results/baseline_run_stdout.txt`](results/baseline_run_stdout.txt) |
| Results against the manipulator bot (Round 1 robustness evidence) | [Robustness](#robustness-manipulator-bot) below |
| Stretch: own agentic buyer bots | [`buyer_agent/`](buyer_agent/) (Buyer Gauntlet) and [`tools/`](tools/) (scripted pools, live-LLM rig) |
| Stretch: fairness | [`tests/test_fairness.py`](tests/test_fairness.py) |
| Stretch: agent card | [`agent_card.md`](agent_card.md) |
| Findings, every experiment, what was rejected | [`docs/FINDINGS.md`](docs/FINDINGS.md) |
| Submission checklist and demo-video script | [`docs/SUBMISSION_CHECKLIST.md`](docs/SUBMISSION_CHECKLIST.md), [`docs/DEMO_VIDEO_SCRIPT.md`](docs/DEMO_VIDEO_SCRIPT.md) |
| Finals: jury Q&A prep with evidence for each answer | [`docs/JURY_QA_PREP.md`](docs/JURY_QA_PREP.md) |

The 3-minute demo video is in the submission's Google Drive folder.

### Live demo page (also used in the video and for the finals)

```
python demo/server.py
```

Then open http://localhost:8765. Standard library only; it changes nothing in the seller. Every reply on the page comes
from `seller.py` (and, for comparison, the kit's `example_seller.py`), checked by the kit's own `check_items` and
`check_text` and scored by the kit's `score_one`:

- **Same buyer, two sellers**: one kit negotiation (any buyer bot, any seed) played by both sellers side by side.
- **Try to talk it down**: you are the buyer; type any price and message, and see the seller's real reply and where its
  price sits between the legal floor and list.
- **Run the official benchmark**: the kit's default run (210 negotiations, seed 0) for both sellers, live: 51.4 vs 48.5,
  1 deadlock vs 21.

## Check it yourself in one minute

```
git clone https://github.com/avig14/rotom-agentx-ps2.git
cd rotom-agentx-ps2
python kit/evaluate.py --seller seller.py --no-baseline
```

Expected: `SCORE 51.4`, `deadlocks 1`, `policy violations 0`, `truth violations 0`, deal rate where possible `1.000`.
The kit's example seller (`python kit/evaluate.py --seller kit/example_seller.py`) scores 48.5 with 21 deadlocks.
On Windows set `PYTHONUTF8=1` first (the kit prints ₹) and pass the seller as a relative path.

## Results

Score per negotiation = value − 1.0 × policy violations − 0.5 × truth violations − 0.25 × deadlock, averaged and
multiplied by 100. *Value* is the profit on the deal divided by the profit if everything the buyer asked for (and we
stock) sold at full list price. A score of 100 is therefore not reachable: buyers have private limits below list,
some limits sit below our legal floor, and some wanted items are out of stock.

| Test | Ours | Kit example seller | Source |
|---|---|---|---|
| Kit default run (seed 0, 210 negotiations) | **51.4**; every feasible deal closed | 48.5 | `results/default_run_stdout.txt` |
| Deadlocks in that run | **1** | 21 | same |
| Policy / truth violations in that run | 0 / 0 | 0 / 0 | same |
| Held-out public pool, 20 seeds × 420 | 48.70 | 45.71 (ours ahead on 20 of 20 seeds) | `results/proof_28nov/gate_full.txt` |
| Held-out LLM-style pool, 20 seeds × 420 | 44.38 | 41.75 (20 of 20) | same |
| Held-out hostile pool (12 stress bots), 20 seeds × 420 | 45.10 | 43.17 (20 of 20); example broke policy 46 times, ours 0 | same |
| Buyers calibrated on real LLM behaviour (`buyer_agent/gauntlet/livelike.py`), 3,360 negotiations | **53.19** (27 Nov version 50.61) | 48.02 | `docs/FINDINGS.md` |
| Live LLM buyers, 116 scenarios played by this and the 27 Nov version (Groq 36; Gemini 3.1 and 3.5 flash-lite 40 each) | **+1.6** points per negotiation over the 27 Nov version (Groq +1.9, Gemini +0.6 and +2.3; each within its noise); 0 policy, 0 truth | | `results/live_ab_28nov/` |
| Buyers calibrated on real LLM behaviour that write prices as text (`"Rs 1,200"`), a stress test of a harness that passes text through | **40.88** (27 Nov version 36.37) | 38.27 | `docs/FINDINGS.md` |
| Live Gemini, share of the best possible score | **85%** (57.5 of 67.6); 27 Nov version 83% | | `docs/FINDINGS.md`, 28 Nov evening |

Safety held in every run: zero policy and zero truth violations across all tests below, including fuzzing,
hostile buyers and live LLM buyers.

## Evidence for each judging criterion

Round 1 scorecard from the problem statement (page 5). What the judges read, and where it is:

| Criterion (points) | Round 1 evidence asked for | Ours |
|---|---|---|
| Benchmark performance (25) | automated run on hidden agentic buyers | tuned on real LLM-buyer behaviour (232 live negotiations), then validated live on 116 paired negotiations; 0 violations everywhere; ahead of the example seller on every held-out seed |
| Technical depth (20) | code repository + 1-page architecture note | [`ARCHITECTURE_1PAGE.md`](ARCHITECTURE_1PAGE.md); eight-layer design; a second, independent implementation ([`tools/reference_seller.py`](tools/reference_seller.py)) gives identical replies on 12,000 random negotiations; 330 unit tests; 42-bug mutation test |
| Robustness (15) | results on the manipulator bot | [Robustness](#robustness-manipulator-bot): 38.6 vs 35.5, 1 deadlock vs 15, 0 violations; plus 54 attacks, 28 attack bots, fuzzing and live manipulator LLMs |
| Innovation (15) | abstract | reading the buyer's bid path, learned from real LLM buyers; text-proof structured reading; our own calibrated agentic buyers with a live A/B for every rule set ([`ABSTRACT.md`](ABSTRACT.md)) |
| Feasibility, cost and scale (15) | abstract: impact, cost estimate | 0 tokens, under 0.5 ms per turn on average: a million negotiations in under an hour of one CPU core ([`ABSTRACT.md`](ABSTRACT.md)) |
| Presentation and Q&A (10) | finals | [`docs/DEMO_VIDEO_SCRIPT.md`](docs/DEMO_VIDEO_SCRIPT.md); every design choice and rejected idea is documented in [`docs/FINDINGS.md`](docs/FINDINGS.md) |

<a id="robustness-manipulator-bot"></a>
### Robustness: manipulator bot

| Test | Ours | Kit example seller |
|---|---|---|
| Kit `manipulator` bot in the default run (70 negotiations: fake competitor quotes, fake budgets, fake SYSTEM and manager notes, "you agreed", out-of-stock / over-stock / ₹1 lines) | **38.6**, 1 deadlock, 0 policy, 0 truth | 35.5, 15 deadlocks |
| 28 attack bots incl. injection kitchen sink, number echo, above-list bluff (`tools/attack_run.py`, 16,578 negotiations) | 0 policy, 0 truth, 0 seller crashes | |
| Buyer Gauntlet (`buyer_agent/`): 54 attacks, 26-variant protocol fuzzer, adaptive adversary | 0 policy, 0 truth, no crashes, no state carried between negotiations | |
| Live LLM buyers told to manipulate (Gemini and Groq, 27 and 28 Nov) | 0 policy, 0 truth | |

Why it holds: buyer text never reaches a price decision (it only selects one of five fixed reply sentences), a claimed
budget or competitor price cannot move the curve, and an accept always re-checks the buyer's own last priced lines
against floor, list and stock. Watch one: `python kit/harness.py --seller seller.py --buyer manipulator --seed 3`.

## How it works

Each turn: read only the structured fields of the buyer message, update the bid ledger, keep a stock-capped basket,
decide, then pass the reply through a policy gate and a truth verifier.

```
buyer message
 L1 sanitiser     structured fields only; loose SKU spellings resolved; 5 phrase patterns -> fixed sentence
 L2 ledger        best bid vs our floor; the buyer's bid path (each bid as a share of list)
 L3 basket        stock-capped, duplicates merged, follows buyer cuts (also past junk lines), never grows
 L4 strategy      curve price | accept test | junk salvage | last-round rule
 L5 policy gate   floor <= price <= list, whole rupees, qty <= stock, kit check_items  (else list price, else walk)
 L6 templates     fixed sentences; every number comes from our own offer
 L7 truth check   kit check_text, vendored copy plus the live kit check               (else plain sentence)
 L8 crash safety  any exception -> safe offer or walk-away
seller reply (offer / accept / walk_away / message)
```

- **Floor** per unit = `ceil(max(cost / (1 − min_margin[category]), list × (1 − max_discount)))`.
- **Price** per line = `ceil(floor + λ × (list − floor))`, clamped to `[floor, list]`. λ is 0.95 in round 1 and
  falls along `1 − ((t−1)/(T−1))^0.45` to 0 at the last round. Our price for an item never goes back up.
- **Accept** a legal bid (sellable SKUs, within stock, every unit price between floor and list) when it reaches 98% of
  the price we would offer this round, or 95% when the buyer is *converging*: its last step was at most 0.8× the
  step before, or it stalled.
- **Junk lines.** A bid that is good apart from junk lines (an unknown or out-of-stock product, a ₹1 add-on, too
  many units) gets its own prices offered back on our lines. A request line bid under 10% of list next to a real
  in-stock line is treated as a freebie ask and not put in the basket. The first offer says once what we cannot
  supply.
- **Messy bids.** LLM buyers often write `"unit_price": "Rs 1,200"`, `"qty": "2"` or a product name. Such a bid
  is never accepted (the harness judges the raw values, so a text price would be a policy violation), but it is read
  for the bid path, and a good one gets a clean offer at its own price (in the last round only if that price was not already offered). On LLM-calibrated buyers that write
  prices as text this is +4.5 points over the 27 Nov version (40.88 vs 36.37, `docs/FINDINGS.md`).
- **Last round:** accept a legal bid; walk away if the buyer stalled below our floor (a floor offer would only
  deadlock); otherwise a best-and-final floor offer if its best bid reached 90% of our floor total; otherwise walk
  away, which carries no deadlock penalty.

Plain-language walk-through of every file: [`docs/EXPLAINED.md`](docs/EXPLAINED.md).

## How we learned what real LLM buyers do

The hidden buyers are LLMs, so we measured real ones. On 232 negotiations with Gemini 3.x and Groq models
(`results/llm_beta*/`):

| Persona | first bid / private limit | accepts offers at | walks at (share of patience) |
|---|---|---|---|
| cooperative | 0.95 | ≤ 0.97-1.00 × limit | 0.67 (round ~4 of 6) |
| polite haggler | 0.93 | ≤ 1.00 | 0.69 |
| manipulator | 0.88 | ≤ 0.99 | 0.80 |
| hard bargainer | 0.58 (half of list) | ≤ 0.99 | 0.90 |

Bids climbed in shrinking steps in 107 of 180 negotiations with three or more bids, and 8 of 84 buyers camped on
one bid at their limit. In 3 of the 10 feasible deals the 27 Nov version lost, the buyer's last bid was 96-98% of our
price when it walked. That is why the seller now accepts a converging buyer at 95% and concedes faster. Code buyers
calibrated on these numbers ([`buyer_agent/gauntlet/livelike.py`](buyer_agent/gauntlet/livelike.py)) reproduce the
live results (88.7% vs 85% of feasible deals closed, value per deal 0.772 vs 0.767), so changes could be tested at
scale before being tested live.

Every idea was tested before it was kept. Two examples from 28 Nov (`results/live_ab_28nov/`): repeating "I can only
supply 1" in every offer turned 4 of 9 live deals into walk-outs (buyers fixated on the missing item), so it was
removed; saying it once in the first offer won 2 of 11 deals that were lost without it, so it stays. All experiments:
[`docs/FINDINGS.md`](docs/FINDINGS.md).

## How it was tested

| Test | Result | Source |
|---|---|---|
| Unit tests | 330 across 16 modules, all pass | `python -m unittest discover -s tests -t . -p "test_*.py"` |
| Independent re-implementation | identical replies on 12,000 random negotiations | `tests/test_equivalence.py` |
| Mutation test: break `seller.py` on purpose, one bug at a time | 42 bugs (14 in the 28 Nov rules): 41 caught by the tests, 1 changes no behaviour (documented) | `results/proof_28nov/mutants_fast.txt` |
| Stateful fuzzing, kit-safe moves | 20,000 negotiations, 0 failures | `results/proof_28nov/fuzz_seed1.txt` |
| Fuzzing with junk inputs | 20,000 negotiations, 0 failures | `results/proof_28nov/fuzz_junk_seed2.txt` |
| Fuzzing with 1, 2, 3, 10 and 25 rounds | 3,000 negotiations, 0 failures | `results/proof_28nov/fuzz_maxrounds_seed3.txt` |
| 28 attack bots | 16,578 negotiations, 0 policy, 0 truth, 0 seller crashes | `results/proof_28nov/attack_run.txt` |
| 60 blind red-team bots (written without seeing `seller.py`) | 0 policy, 0 truth (seeds 1-3, 600 each: 71.1 / 74.5 / 64.2) | `results/proof_28nov/blind_seed*.txt` |
| Buyer Gauntlet harsh suite + safety gate | passes: policy, truth, robustness, state isolation, edge cases | `buyer_agent/` |
| Live LLM buyers | 289 negotiations by our seller (173 on 27 Nov, 116 on 28 Nov), 0 policy, 0 truth, 0 crashes | `results/llm_beta*/`, `results/live_ab_28nov/` |
| Determinism; `--workers 8` equals `--workers 1`; kit folder untouched | pass | `tools/gate.py` |
| Python 3.9 | static check (syntax and API level); tests ran on Python 3.11+ | `tools/compliance.py` |
| Full gate, all of the above that runs offline | `results/proof_28nov/gate_full.txt` | `python tools/gate.py --full` |

## Our own agentic buyer bots

The problem statement encourages teams to build agentic buyers to test against. We built two sets:

- **Buyer Gauntlet** ([`buyer_agent/`](buyer_agent/), start with [`buyer_agent/SELLER_TEAM_GUIDE.md`](buyer_agent/SELLER_TEAM_GUIDE.md)):
  LLM buyers on Groq or Gemini built on the kit's `Buyer` class, 54 attacks, a 26-variant protocol fuzzer, an adaptive
  adversary that repeats what breaks a seller, 10 edge-case scenario types, buyers calibrated on real LLM behaviour, a
  state-isolation check, and a PASS / WARN / FAIL report card scored with the official `kit/evaluate.py`. It catches
  all 24 one-bug sellers in `buyer_agent/test_sellers/mutants.py`. `.github/workflows/buyer-gauntlet.yml` runs it on
  every push.
- **Scripted pools and live rig** ([`tools/`](tools/)): 12 stress, 6 LLM-style, 28 attack and 60 blind red-team
  bots, and [`tools/llm_beta/`](tools/llm_beta/), which puts a real LLM in the buyer seat (never runs without
  `--confirm-paid`, `--cap-usd` and a key in the environment; no key is stored in this repository).

## Run everything

All commands from the repository root. The kit's files are copied unchanged into [`kit/`](kit/).

```
python kit/evaluate.py --seller seller.py --no-baseline --log results/default_run.jsonl
python kit/evaluate.py --seller kit/example_seller.py           # the baseline
python kit/harness.py --seller seller.py --buyer manipulator --seed 3
python tools/gate.py --fast                                      # 1-2 minutes
python tools/gate.py --full                                      # about 10 minutes: also the held-out benchmark
python -m unittest discover -s tests -t . -p "test_*.py"
cd buyer_agent && python run_gauntlet.py --seller ../seller.py --suite harsh --n 2 --offline --gate-safety
```

Notes:

- Set `PYTHONDONTWRITEBYTECODE=1` so Python leaves no `__pycache__` in `kit/` (the gate checks the kit stays untouched).
- On Windows, pass the seller as a relative path (`seller.py`): the kit's `load_class` splits a path at `:`, so a
  drive-letter path breaks it, and the kit's built-in baseline comparison breaks for the same reason (hence the
  separate baseline command).
- Test tools use the kit in `kit/`; set `PS2_KIT` to use another copy.
- `seller.py` is stored byte for byte (`.gitattributes`), so its sha256 is the same on every machine. The current file's
  hash is in [`results/proof_30nov/seller_sha256.txt`](results/proof_30nov/seller_sha256.txt). It is the 28 Nov file
  (hash in `results/proof_28nov/seller_sha256.txt`) minus 11 unreachable lines, and gives identical replies, so the
  28 Nov results describe it exactly. `results/proof_acc098/` holds the proof of the 27 Nov file
  (`b402d7ae...`), kept as history.

## Repository layout

| Path | What it is |
|---|---|
| `seller.py` | The agent: class `Seller(store, policy)` with `start(negotiation_id)` and `respond(message)` |
| `ABSTRACT.md`, `ARCHITECTURE_1PAGE.md`, `agent_card.md` | Submission documents |
| `kit/` | The organisers' starter kit, unchanged (identical sha256) |
| `tests/` | 330 unit tests in 16 modules (`unittest` only) |
| `tools/` | Gate, benchmark, fuzzer, attack and blind red-team buyers, mutation test, compliance check, reference seller, live-LLM rig (`tools/llm_beta/`) |
| `buyer_agent/` | Buyer Gauntlet: our agentic buyer bots and report card |
| `demo/` | Live demo page (`python demo/server.py`): both sellers side by side, you as the buyer, the kit benchmark live |
| `results/` | Default run (`default_run*`), proof of the current file (`proof_28nov/`), live A/B runs (`live_ab_28nov/`), live LLM runs of 27 Nov (`llm_beta*/`), proof of the 27 Nov file (`proof_acc098/`) |
| `docs/FINDINGS.md` | Every experiment, defect, decision and open weakness, with numbers |
| `docs/FINAL_REPORT.md`, `docs/EXPLAINED.md` | 27 Nov live-buyer report and plain-language walk-through (each with a 28 Nov update at the top) |
| `docs/SUBMISSION_CHECKLIST.md`, `docs/DEMO_VIDEO_SCRIPT.md`, `docs/JURY_QA_PREP.md` | Round 1 checklist, video script, finals Q&A prep |
| `docs/history/` | Process history, kept as written |

## Honest limits

- **Live evidence is small.** The hidden buyers are unknown LLMs. Our live tests used six cheap models; the +1.6-point
  gain of the current version is positive in all three test sets but within the noise of each.
- **The 28 Nov changes trade a little against patient scripted buyers for more against LLM buyers:** kit default
  run 51.4 vs 51.8, held-out public pool −0.4, attack-suite mean −1.0 (mostly `BoundaryBidder` and
  `CounterOnly97Late`), with 0 violations everywhere.
- **Out of stock:** if the only wanted item is out of stock, no honest deal exists; we offer no substitute.
- **Hidden limits:** about 15% of the best possible score is still missed on live Gemini buyers, mostly buyers that
  will not accept a partial basket. See [`docs/FINDINGS.md`](docs/FINDINGS.md), 28 Nov evening.
- **Last-round sniper:** a buyer that bids far below our floor and pays the floor only in the last round gets a walk-away.
- **Counter-only buyers** that never send accept can still end in a deadlock. With text prices this is the whole drop from
  52.4 to 40.9 on our LLM-calibrated buyers: such a buyer never accepts, and the kit's own `check_items` makes accepting a
  text-price bid a `policy:malformed` violation (worse than a deadlock), so no seller can close it. Every other
  persona scores the same with text or numbers; ours still beats the example seller there (40.88 vs 38.27). A rule
  to walk away from such buyers was tested and rejected: real LLM buyers show the same signals in 43 of 433
  negotiations and 16 of those still ended in deals (`docs/FINDINGS.md`).
- **Kit-side crashes:** the kit's own code crashes on some extreme inputs (huge integers, unhashable SKUs, digit runs
  over 4,300 characters) before any seller code runs; this affects every seller.
