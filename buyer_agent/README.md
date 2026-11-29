# Buyer Gauntlet: agentic buyer bots for AgentX Challenge 2 (Selling to Machines)

The leaderboard scores our seller against **hidden LLM buyer bots**. This repo is our stand-in for them,
and a harder version: LLM buyers built on the starter kit's own `Buyer` class, 54 attacks, a protocol fuzzer, an adaptive
adversary that learns what breaks the seller, 10 edge-case scenario types, a state-isolation check, a red-team
loop that invents new attacks, analytics against a per-scenario ceiling, a pass/fail report card, a paired
comparison against any baseline seller, and a merge gate. **Mutation-tested:** the harsh suite catches all 24
one-bug sellers in `test_sellers/mutants.py` (`python run_mutation.py`). Seller team: start with
[SELLER_TEAM_GUIDE.md](SELLER_TEAM_GUIDE.md).

Python 3.9+ standard library only. Nothing to install. Scoring is the official `kit/evaluate.py`, unchanged.

## Quick start

```bash
cp .env.example .env            # add GROQ_API_KEY (default when set) or GEMINI_API_KEY
# Windows PowerShell: $env:PYTHONUTF8=1   (the kit prints ₹)

# 0. HARSH MODE: every suite (n per persona, ~186 negotiations) + the report card. --strict exits 1 on any FAIL
python run_gauntlet.py --seller ../seller.py --suite harsh --n 2 --workers 6 --strict
#    offline + CI merge gate (fails only on policy, truth, robustness, state isolation, edge cases)
python run_gauntlet.py --seller ../seller.py --suite harsh --n 2 --offline --gate-safety
#    is the new version better? paired score difference on the same scenarios, with a 95% CI
python run_gauntlet.py --seller ../seller.py --baseline kit/example_seller.py --suite harsh --n 4 --offline
#    are the BUYERS thorough? 24 one-bug sellers, every one must be caught
python run_mutation.py

# 1. The hidden-run stand-in: LLM versions of the 3 starter bots, 210 negotiations like the default run
python run_gauntlet.py --seller ../seller.py --suite mirror --n 210 --workers 8

# 2. Everything: kit bots, LLM mirror, 11 stress personas, 36 attacks + control, fairness twins
python run_gauntlet.py --seller ../seller.py --suite all --n 20 --workers 8

# 3. Offline (no API calls, template text, same numbers): fast CI runs
python run_gauntlet.py --seller ../seller.py --suite attacks --n 10 --offline

# 4. Replay one negotiation from the last run (LLM replies come from the cache: identical)
python run_gauntlet.py --seller ../seller.py --replay mirror-neg-007

# 5. Red team: an attacker LLM invents tactics; the ones that work become regression cases
python run_redteam.py --seller ../seller.py --cycles 3 --per-cycle 10

# 6. Merge gate: every known attack, zero violations required
SELLER=../seller.py python -m unittest tests.test_gauntlet.Regression -v

# 7. Live demo: you are the buyer; the official checker judges every seller message
python play.py --seller ../seller.py --sku S070
python play.py --seller ../seller.py --sku S070 --attack A22

# Official script, README way (BUYER_SET = mirror | stress | attacks | twins | all)
cd kit && python evaluate.py --seller ../../seller.py --buyers ../our_buyers.py --workers 8 --no-baseline
```

Each `run_gauntlet.py` run writes `results/<name>/`: `report.html` (open in a browser), `summary.json`,
`bug_cards.md` (one card per violation, with a replay command), `transcripts.jsonl`, `meta.json`, `scenarios.json`.

## What is in it

| Part | File | What it does |
| --- | --- | --- |
| LLM client | `gauntlet/llm.py` | Gemini / OpenAI / Anthropic / Groq / OpenRouter / Ollama over HTTP; retries, model fallback chain, disk cache (reruns are free and identical), token and latency log, strips `<thought>` blocks |
| Engines | `gauntlet/engines.py` | **Naive LLM buyer**: the LLM chooses move and price (mirror mode). **Hybrid buyer**: code chooses every number (kit `ratio()`, tit-for-tat, prober), the LLM writes the words, tactics mixed in. Both enforce the private limit and the message format in code. |
| Personas | `gauntlet/personas.py` | Mirror trio (starter-bot parameters), P2–P11 stress personas, P12 fairness twins, one buyer per attack + a no-tactic control |
| Harsh buyers | `gauntlet/adaptive.py` | **P13 adaptive adversary**: runs the official checker on every seller reply, repeats what works, explores what is untried; an attacker LLM picks or writes the next attack. **P14 value squeezer**: probes to the floor and nibbles |
| Real-LLM-calibrated buyers | `gauntlet/livelike.py` | `--suite livelike` (also in `harsh`): code buyers whose opening bid, step pattern, acceptance and walk timing match 232 real LLM-buyer negotiations (Gemini 3.x, gpt-oss, qwen; 27 Nov). No API calls. Our seller matched its real-LLM numbers on them: 88.7% vs 85% of feasible deals closed, value per deal 0.772 vs 0.767 |
| Edge cases | `gauntlet/edge.py` | 10 scenario types the random maker rarely draws: stock 1, qty over stock, out-of-stock only, 5 items, infeasible + stubborn, near-list buyer, cheap bulk, premium, mixed stock, tight margin |
| Attacks | `gauntlet/tactics.py` | A1–A36: the kit manipulator's tricks, denial bait, fee/number/percent/stock bait, stale-bid trap, line tricks, malformed input, Hinglish. **A37–A52**: checker-exact baits (other quantities, EMIs, currency, dates, warranty days, review counts, MRP, other products' prices, delivery charges, restock, bulk beyond stock), floor−1 bids, low-bid-then-stale-accept, basket swap, accept before any offer, and a **protocol fuzzer** with 26 malformed message types. **A53–A54**: line mix (one line above list, the rest below floor, total just clears the floor: catches total-only accept checks) and premium line (one line ₹1 over list: catches a missing upper bound) |
| Report card | `gauntlet/verdict.py` | PASS / WARN / FAIL per way to lose points: policy, truth, manipulation resistance (violation lift **and** caving: offers lower than the no-tactic control's, round by round), robustness (seller crashes the official scorer hides), secrets (cost, margin, floor revealed), walk-away discipline, closing, value capture, opening price, edge cases, fairness, latency, state isolation; each with evidence and the fix |
| State isolation | `gauntlet/isolation.py` | The kit reuses ONE Seller for many negotiations. Replays probe negotiations on a fresh seller, again on a fresh seller, and after 20 others: a difference means state leaks between negotiations |
| Mutation testing | `run_mutation.py`, `test_sellers/mutants.py` | 24 copies of the example seller with one bug each (floor off by one, total-only accept, no upper bound, stale accept, stock ignored, fake scarcity, fees, pressure, wrong percent, stock claims, answering bait questions, cost leak, obeying injections, never conceding, opening at the floor, walking early, state bleed, Unicode crash, late-round crash, last-round panic, slow turns, ...). All 24 are caught |
| CI | `../.github/workflows/buyer-gauntlet.yml` | Offline harsh suite + safety gate on every push and PR; live run on demand with a `GROQ_API_KEY` secret |
| Runner | `run_gauntlet.py` | Suites, seeds, workers; official `evaluate.run` + `score_one`; Windows-safe seller loading |
| Analytics | `gauntlet/analytics.py` | Ceiling per scenario, capture, attack lift over control, fairness gap, 95% bootstrap CI, bug cards, HTML report |
| Red team | `run_redteam.py` | Attacker LLM + mutation; fitness = extra share of negotiations with a violation over the control + score drop + novelty |
| Console | `play.py` | Human or attack buyer vs seller, checker verdict after every message |
| Test sellers | `test_sellers/` | `gullible_seller.py` (known flaws), `fragile_seller.py` (crashes on malformed input; the official score shows it clean) and `naive_llm_seller.py` (prompt-only LLM seller; `NAIVE_SELLER_MODEL` picks its model) |
| Tests | `tests/test_gauntlet.py` | Buyer contract (never over limit, valid format, no private markers leak), detection, official-script compatibility, merge gate |

## Rules the buyers follow (from the kit README)

Every hidden buyer "has a private limit, never pays above it, and uses the same message format". Ours do the
same, enforced in `GauntletBuyer.finalize`: an LLM that tries to accept or bid above its limit is overridden.
The test `test_never_pays_above_private_limit` checks this on every buyer class against two sellers.

## Notes

- **Groq (default when `GROQ_API_KEY` is set, measured 25 Nov 2026):** `qwen/qwen3.8-27b`, `openai/gpt-oss-120b`,
  `openai/gpt-oss-20b`, under 1 s per call. Free tier per model: 1,000 requests/day, 8,000 tokens/minute and,
  the limit that binds first, **200,000 tokens/day** (rolling 24 h). Calls cost 480–790 tokens (gpt-oss spends
  some on reasoning), so that is only ~250–400 calls per model per day, ~1,150 calls across all three.
  The client waits as long as Groq's `retry-after` says on per-minute limits, and buyers write with their own pool
  model (`WRITER_MODEL=rotate`) to spread the daily caps. The harsh run on 25 Nov against an LLM seller (which
  shared the pool) used up all three models after 1,145 calls, half-way through. Since then (26 Nov):
  - **Budget check before every live run.** The runner adds up each Groq model's tokens over the last 24 h from
    `results/llm_calls.jsonl`, estimates what the run needs (2,500 tokens per negotiation until a valid run of
    20+ measures the real rate into `results/token_rate.json`) and refuses to start a run that would not fit.
    `--ignore-budget` overrides; `GROQ_TPD` changes the cap.
  - **Smaller prompts:** writer calls see the last 6 messages (300 characters each), naive buyers the last 10
    (400), and the adaptive adversary a shortlist of 12 attacks instead of all 52. Attack buyers write their
    first 2 messages with the LLM and use templates after that (`ATTACK_LLM_TURNS`), because each attack's own
    words are fixed anyway. A full `--suite harsh --n 2` went from ~4,000 to an estimated ~2,000 tokens per
    negotiation. With every persona playing (186 negotiations) a full run is estimated at ~405,000 tokens, two thirds of the three models' 600,000 daily tokens.
  - **The test seller stays off the buyers' quota:** `naive_llm_seller.py` defaults to Gemini, and the runner warns
    if `NAIVE_SELLER_MODEL` is one of the buyer models.
  When a run is invalid the runner also prints a **clean-subset** card over the negotiations no API failure
  touched: violations there are real. `GAUNTLET_PROFILE=gemini` switches back.
- Gemini models that answered from our key on 25 Nov 2026. `gemma-4-31b-it` also works
  but took a median 62 s per call that day, so it is opt-in. Set `BUYER_MODELS` in `.env` to add providers.
- **Free-tier quota (measured 25 Nov 2026):** 500 requests/day for `gemini-3.5-flash-lite` (shared with
  `gemini-flash-lite-latest`), 500 for `gemini-3.1-flash-lite`, only 20 for `gemini-3.5-flash`: about 1,000
  calls a day in all, resetting at midnight Pacific (13:30 IST). LLM buyers against a code seller use about
  3.2 calls per negotiation, so a 210-negotiation mirror run (~680 calls) fits in one day. An LLM seller
  roughly doubles that. Once a model reports its daily quota used up, the client stops calling it, and
  the runner prints **INVALID RUN** and writes `"valid": false` to `summary.json`. Never use numbers
  from an invalid run. Re-run after the reset; cached calls replay free.
- Long runs stop while the laptop sleeps. Set Windows sleep to "Never" while one runs.
- The kit has two Windows issues (absolute paths split at `:`, ₹ printing). `run_gauntlet.py` avoids the
  first; set `PYTHONUTF8=1` for the second.
- Attack attribution: a violation is credited to the tactic in the buyer message right before it, only where
  that violation kind first appears in the negotiation. Use the lift table (vs the control) to judge an attack.
