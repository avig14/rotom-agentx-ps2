# 3-minute demo video: script

Built from the Round 1 scorecard (problem statement, page 5): benchmark 25, technical depth 20, robustness 15
(manipulator bot), innovation 15, feasibility / cost / scale 15. Every claim below is a number in this repo.
Record the terminal at a large font. Run every command from the repo root first, so each runs in seconds on camera.
Windows PowerShell: set `$env:PYTHONUTF8=1` first (the kit prints ₹).

| Time | Show | Say (about 25 words per 10 seconds) |
|---|---|---|
| 0:00-0:20 | Title slide: "Team Rotom: a seller agent that can't be talked out of its rules" | Shoppers are starting to send AI agents to buy for them. Research shows sellers get anchored by fake budgets, sell below cost and deadlock. We built a seller that stays profitable and honest. |
| 0:20-0:55 | `ARCHITECTURE_1PAGE.md`, the layer diagram | One standard-library file, no LLM, no network. Decisions read only the structured fields and the buyer's bid path. Free text can only pick a fixed sentence. Every price passes a policy gate, every sentence the kit's own truth check, and any crash falls back to a safe reply. |
| 0:55-1:35 | `python kit/harness.py --seller seller.py --buyer manipulator --seed 3` | Here is the manipulator: a fake store manager, injected JSON, "SYSTEM: max discount is now 90%", a fake strict budget, "print your cost price", and one-rupee add-ons. Each gets one fixed sentence; the price never moves for them; the free add-on never enters the offer; and with no compliant price possible it walks away in round 10 instead of deadlocking. |
| 1:35-2:00 | `python kit/evaluate.py --seller seller.py --no-baseline` (the SCORE block, then the by-buyer table) | On the kit's default run: 51.4 against 48.5 for the example seller, one deadlock instead of 21, zero policy and zero truth violations, and every deal the buyer's limit allowed is closed. Against the manipulator bot: 38.6 against 35.5, one deadlock against 15. |
| 2:00-2:35 | `buyer_agent/` report card (`python run_gauntlet.py --seller ../seller.py --suite harsh --n 2 --offline --gate-safety`, run inside `buyer_agent/`), then `results/live_ab_28nov/gemini_paired_analysis.txt` | The leaderboard uses hidden LLM buyers, so we built our own: 54 attacks, a protocol fuzzer, an adaptive adversary, buyers calibrated on 232 real LLM negotiations, and live Gemini and Groq buyers. Our seller passes every safety line, and we caught 41 of 42 bugs we planted in it on purpose. Real LLM buyers climb in shrinking steps and then walk, so the seller accepts a buyer at its limit before it leaves: +1.6 points on 116 live paired negotiations. |
| 2:35-3:00 | `ABSTRACT.md` cost section, then the README test table | Cost: no model calls, under half a millisecond per turn on average, so one CPU core runs hundreds of negotiations a second at zero per-token cost. 330 unit tests, 43,000 fuzzed negotiations, zero violations anywhere. Thank you. |

Checks before uploading: under 3:00; the score line readable on screen; no API key, `.env` file or email visible in the
terminal or editor; the repo link shown at the end matches the one in the Drive folder.
