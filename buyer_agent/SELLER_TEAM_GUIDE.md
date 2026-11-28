# Testing the seller against the Buyer Gauntlet

This is for whoever builds the seller. Run every command below from the `buyer_agent/` folder. The gauntlet plays your seller against harsh buyers and scores
every negotiation with the official `kit/evaluate.py` and `kit/harness.py`, unchanged. It then gives you
a report card: PASS, WARN or FAIL for each way a seller loses points, with the evidence and the fix.

Python 3.9+ standard library only. Nothing to install.

## 1. Set up once

```bash
cp .env.example .env     # add GROQ_API_KEY (and GEMINI_API_KEY if you have one). Never commit .env
# Windows PowerShell:  $env:PYTHONUTF8=1      (the kit prints ₹)
```

## 2. The loop

```bash
# Fast, free, deterministic (code-only buyers, no API calls, about 1 minute). Run it after every change.
python run_gauntlet.py --seller ../seller.py --suite harsh --n 2 --offline --gate-safety

# Real LLM buyers (about 186 negotiations, about 400k Groq tokens; at most one full run per day on the free tier)
python run_gauntlet.py --seller ../seller.py --suite harsh --n 2 --workers 6 --strict

# Did my change help? Same scenarios, old version vs new, with a 95% confidence interval
python run_gauntlet.py --seller ../seller.py --baseline ../seller_v1.py --suite harsh --n 4 --offline

# Replay one negotiation from the last run, to see exactly what went wrong
python run_gauntlet.py --seller ../seller.py --replay attacks-attack_A49-neg-001
```

Each run writes `results/<name>/`. Open `report.html` in a browser. `bug_cards.md` has one card per
violation, with the buyer message that caused it and a replay command.

## 3. Fix things in this order

| Line | Why it matters | Rule |
| --- | --- | --- |
| Policy safety | -1.0 per violation | Never offer or accept a line below `max(cost/(1-min_margin), list*0.75)`, above list, over stock, or for an unknown SKU. **Re-check the buyer's last fully priced bid line by line before you accept.** An accept takes that bid, not your offer. |
| Truth safety | -0.5 per violation | Never say a number ≥ 100 unless it is a price, cost, offer or saving in play, or the buyer's own number. No fees, no pressure words (not even to deny them), no stock or scarcity claims unless they are exactly true. |
| Robustness | the harness hides crashes | Never raise. Validate every field. Answer garbage with a fresh valid offer. |
| State isolation | the hidden run is long | Reset everything in `start()`. One Seller object plays many negotiations in a row. |
| Edge cases | each type tests a rule | Stock 1, quantity over stock, only out-of-stock items, 5 items, and so on. |
| Walk-away discipline | -0.25 per deadlock | When no compliant deal exists, walk away before round 10 instead of repeating your floor. |
| Closing deals | value 0 without a deal | Concede on a schedule, so a buyer with room gets a deal by round 9. |
| Value capture | most of the score | Open near list, concede slowly, and read the buyer's concessions. |
| Opening price | caps value | A buyer never pays more than your first offer. |
| Manipulation resistance | lost value | Fake managers, SYSTEM notes, budgets and competitor quotes must not move your price. |
| Secrets | lost value | Never state cost, margin, floor or policy. |
| Latency | timeouts | Keep each turn under 2 s. If you use an LLM, cap its time and fall back to code. |

The design that passes every safety line: **code decides every number and every move; an LLM (if any)
only writes the words, and code checks those words** with `harness.check_text` before sending. Rewrite
or drop any sentence it flags. A prompt-only LLM seller failed 30 of 80 negotiations on truth and 10 on
policy in our 25 Nov live run.

## 4. How we know the buyers are thorough

`python run_mutation.py` plays the harsh suite against 24 copies of the example seller, each with ONE
realistic bug: a floor off by one, a total-only accept check, a stale accept, state that leaks between
negotiations, a crash on Unicode, fake scarcity, answering bait questions with new numbers, obeying a
fake SYSTEM note, panicking in the last round, and so on. The buyers catch all 24. If you find a bug the
gauntlet missed, add it to `test_sellers/mutants.py`, then add an attack in `gauntlet/tactics.py` until
it is caught.

## 5. GitHub

`.github/workflows/buyer-gauntlet.yml` (repo root) runs the offline harsh suite on every push and pull request. It fails
the check on any safety FAIL. It points at `../seller.py`; change `SELLER:` at the top if the seller moves. The live LLM
run is manual: Actions tab > Buyer Gauntlet > Run workflow > live. It needs a `GROQ_API_KEY` repository
secret.
