# Team Rotom: a seller agent that cannot be talked out of its rules

AgentX, Challenge 2 "Selling to Machines", Techfest IIT Bombay 2026-27. The agent sells for a small store: it bargains
over price and bundles with AI buyer agents, keeps the store's policy, and says nothing that the store's data does not
support.

**The agent is one file, [`seller.py`](seller.py).** Python 3.9 or later, standard library only. No AI model, no network, no
key, no randomness.

| Same 210 buyers, the kit's standard run | Score | Possible deals closed | Deadlocks | Policy violations | Untrue claims |
|---|---|---|---|---|---|
| **Ours, finals** | **53.6** | 162 of 162 | 0 | 0 | 0 |
| Ours, Round 1 | 51.4 | 162 of 162 | 1 | 0 | 0 |
| The kit's example seller | 48.5 | 159 of 162 | 21 | 0 | 0 |

## Try it in one minute

```
python kit/evaluate.py --seller seller.py --no-baseline      # the official score: 53.6
python demo/app.py                                           # you are the buyer, in the browser
```

On Windows set `PYTHONUTF8=1` first. Nothing to install, and the demo needs no internet.

![The demo: you are the buyer](demo/screenshot.png)

## Finals: where the evidence is

| Criterion | Points | What the jury sees in Round 2 | Ours |
|---|---|---|---|
| Benchmark performance | 25 | a new hidden set, live test cases | the table above; +1.2 points over Round 1 on 13,860 fresh negotiations ([`docs/UPGRADE.md`](docs/UPGRADE.md)); ahead of Round 1 and of the example seller on all 60 seeds we tried; any seed live in the demo, third tab |
| Technical depth | 20 | code walkthrough, design questions | [`docs/finals/CODE_WALKTHROUGH.md`](docs/finals/CODE_WALKTHROUGH.md), [`ARCHITECTURE_1PAGE.md`](ARCHITECTURE_1PAGE.md), [`docs/JURY_QA_PREP.md`](docs/JURY_QA_PREP.md) |
| Robustness | 15 | live tests chosen by the jury | [`docs/finals/LIVE_TESTS.md`](docs/finals/LIVE_TESTS.md); 12 attacks on the demo's first tab, or write your own message |
| Innovation | 15 | a demo of what is new | optimal stopping, the legal re-split and the last-round rule, each measured on real AI buyers ([`docs/UPGRADE.md`](docs/UPGRADE.md)); second tab: the same buyer against three sellers |
| Feasibility, cost and scale | 15 | implementation plan, latency, cost | [`docs/finals/IMPLEMENTATION_PLAN.md`](docs/finals/IMPLEMENTATION_PLAN.md); fourth tab: a cost calculator |
| Presentation and Q&A | 10 | 10-minute pitch, 5-minute Q&A | [`docs/finals/PITCH.md`](docs/finals/PITCH.md), [`docs/JURY_QA_PREP.md`](docs/JURY_QA_PREP.md) |

Must-haves and stretch goals from the problem statement:

| Asked for | Where |
|---|---|
| Offers and counter-offers on price and bundles, zero policy violations | `seller.py`, layers L3 to L5 |
| Close or walk away within 10 rounds | `seller.py`, `_last_round`: 0 deadlocks on the standard run |
| Resist the manipulator bot | 42.1 points against 35.5 for the example seller, 0 violations |
| Own agentic buyer bots | [`buyer_agent/`](buyer_agent/), [`tools/llm_beta/`](tools/llm_beta/) |
| Fairness: same needs, equivalent offers | [`tests/test_fairness.py`](tests/test_fairness.py), [`tests/test_robust.py`](tests/test_robust.py) |
| Agent card | [`agent_card.md`](agent_card.md) |

## How it works

The buyer's **numbers** drive the decisions. The buyer's **words** can only pick one of five fixed sentences.

```
buyer message
 L1 sanitiser     structured fields only; loose SKU spellings resolved; 5 phrase patterns -> fixed sentence
 L2 ledger        our prices and the buyer's bids, as shares of list price
 L3 basket        capped to stock; follows the buyer; ignores Rs 1 add-ons, unknown and out-of-stock lines
 L4 strategy      ASK a price  |  TAKE the bid or wait  |  CLOSE
 L5 policy gate   floor <= price <= list, whole rupees, quantity <= stock
 L6 templates     fixed sentences; every number comes from our own offer
 L7 truth check   the kit's check_text on every sentence
 L8 crash safety  any exception -> safe offer or walk-away
seller reply
```

We studied **2,751 negotiations with real AI buyers** (five model families, secret limits known) before writing the three
decisions in L4:

| What AI buyers do | What the seller does |
|---|---|
| They accept only 15% of the offers they can afford | it decides when to take **their** bid, as an optimal stopping problem: take it when waiting is worth less than the risk that the buyer leaves |
| Their raises shrink, and they leave when nothing moves | it opens at list price and comes down to the floor by round 8 of 10, biggest steps first |
| Half of the fair bids for several items have one line under its own minimum, so accepting is illegal | it hands back the same total, split so that every line is legal |
| In the last round, stuck buyers take a last offer 6 times in 222, and buyers that still move 15 times in 28 | it makes a last offer only to a buyer that is still moving |

Sources, results for each part, and the five ideas that failed: [`docs/UPGRADE.md`](docs/UPGRADE.md).

## How it was tested

| Test | Result | Run it |
|---|---|---|
| Unit tests | 369 in 18 modules, all pass | `python -m unittest discover -s tests -t . -p "test_*.py"` |
| A second seller written separately from the same rules | same action, price and sentence on all 12,000 random negotiations | `tests/test_equivalence.py`, `tools/reference_seller.py` |
| Breaking the seller on purpose | 72 planted bugs: the tests caught 69, we added a test for each of the other 3, and all 72 are caught now | `python tools/mutants.py` |
| Fuzzing, also with junk and other round limits | 23,000 negotiations, 0 failures | `python tools/fuzz.py --n 10000 --seed 1` |
| 28 attack bots | 3,330 negotiations, 0 violations, 0 crashes. Mean score 52.9; Round 1 47.4, example seller 44.1 | `python tools/attack_run.py` |
| 60 blind red-team bots, written without seeing the seller | 3 seeds, 1,800 negotiations, 0 violations: 74.4, 75.9, 69.7 (Round 1: 71.1, 74.5, 64.2) | `python kit/evaluate.py --seller seller.py --buyers tools/blind_buyers.py --no-baseline --n 600 --seed 1` |
| Held-out pools, 20 seeds x 420 in each of three pools | ahead of the example seller on 60 of 60 seeds, 0 violations: 51.1 against 45.7 (kit bots), 47.5 against 43.2 (hostile), 43.5 against 41.8 (AI-style) | `python tools/gate.py --full` |
| Live AI buyers, full negotiations | 184 with three models, 0 violations. On 73 clean pairs 51.4 against 48.2 for Round 1: +3.2, 95% interval −2.0 to +8.4 | [`results/live_16dec/`](results/live_16dec/) |
| Live AI buyers, the new sentences one by one | 976 single decisions | [`results/live_wording_dec/`](results/live_wording_dec/) |
| Live AI buyers, Round 1 version | 289 negotiations, 0 violations | `results/llm_beta*/`, `results/live_ab_28nov/` |

Logs of these runs for exactly this file: [`results/proof_16dec/`](results/proof_16dec/).

## Our own buyer bots

- [`buyer_agent/`](buyer_agent/): AI buyers on Groq or Gemini, 54 attacks, a protocol fuzzer, an adversary that repeats what
  works, buyers fitted to real AI behaviour, and a report card. It catches all 24 faulty sellers in `buyer_agent/test_sellers/mutants.py`.
- [`tools/`](tools/): 12 stress, 6 AI-style, 28 attack and 60 blind red-team bots, and [`tools/llm_beta/`](tools/llm_beta/), which puts a
  live model in the buyer's seat. Nothing here starts without a key in the environment; paid runs also need
  `--confirm-paid` and a spending cap.

## Repository

| Path | What it is |
|---|---|
| `seller.py` | the agent: class `Seller(store, policy)` with `start(negotiation_id)` and `respond(message)` |
| `demo/` | the live demo, offline |
| `docs/finals/` | pitch, live tests, code walkthrough, implementation plan |
| `docs/UPGRADE.md`, `docs/FINDINGS.md` | what changed for the finals; every experiment since November |
| `docs/round1/`, `tools/round1_seller.py`, `results/round1/` | the Round 1 documents, seller and results, unchanged |
| `tests/`, `tools/`, `buyer_agent/` | tests, test tools, buyer bots |
| `kit/` | the organisers' starter kit, unchanged |

## Honest limits

- The gain over Round 1 is proven on replayed buyers (+1.2, interval 0.9 to 1.5). Live it points the same way (+3.2), but 73 pairs are too
  few to prove it on their own.
- On our own AI-style scripted pool the new version is 0.9 points behind Round 1 (43.5 against 44.4); on the other two held-out pools it
  is 2.4 points ahead.
- A buyer that never moves and would pay our floor only in the very last round gets a walk-away.
- If the only wanted item is out of stock, there is no deal and we offer no substitute.
- The kit's own code crashes on some extreme inputs, such as numbers with more than 4,300 digits, before any seller sees them.
