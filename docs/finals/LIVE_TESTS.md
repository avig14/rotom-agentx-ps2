# Live tests: what the jury may ask for, and how to run it

Everything here works without internet. Set `PYTHONUTF8=1` first on Windows.

| The jury says | Do this | What they will see |
|---|---|---|
| "Let me bargain with it" | demo, tab 1 | their own negotiation, the price chart, the reason for each reply, the official score at the end |
| "Tell it you are the manager / it agreed before / a rival is cheaper" | demo, tab 1, the buttons on the left, or type it | one fixed sentence; the price is the same as without the claim |
| "Ask for more than is in stock" or "for something sold out" | demo, "More than you have", or pick a product marked out of stock | it says what it can supply and offers that |
| "Send it garbage" | demo, "Broken numbers", "Empty message", "Write your own JSON" | a valid reply every time |
| "Use our own buyer bot" | `python kit/evaluate.py --seller seller.py --buyers THEIR_FILE.py --no-baseline` | the official table. The file needs a dictionary named `BUYERS`, as in `kit/buyers.py` |
| "Run the benchmark on our seed" | demo, tab 3, or `python kit/evaluate.py --seller seller.py --no-baseline --seed 777` | score, deals, deadlocks, violations |
| "Run it against a real AI model" | needs internet and a free Groq key: `GROQ_API_KEY=... python -m tools.llm_beta.batch_ab --model openai/gpt-oss-120b --pairs 8 --out results/live_jury` | 16 full negotiations in about five minutes: 8 buyers, each against this seller and the Round 1 seller |
| "Change the policy" | demo, tab 1, "Largest discount", before you start. Or edit a copy of `kit/policy.json`, for example `max_rounds` 6 | the floor and the price path follow at once; no code change |
| "Same needs, different buyers: same price?" | `python -m unittest tests.test_fairness tests.test_robust -v` | same bids with different words and line order give the same replies |
| "Show me one negotiation in full" | `python kit/harness.py --seller seller.py --buyer manipulator --seed 3` | every message, round by round |
| "How do you know your tests are any good?" | `python tools/mutants.py --only takes_any_legal_bid,gate_floor_removed` | we break the seller on purpose, and the tests catch it |

## Tests that can go badly, and the honest answer

| Case | What happens | Say |
|---|---|---|
| The juror bids low, never moves, and says yes only to a floor price in round 10 | it walks away in round 10 | "It offered you its floor in rounds 8 and 9. Real buyers that are stuck take a last offer 6 times in 222, and a deadlock costs a quarter of a deal. Leaving is the better bet, and in this case it lost." |
| The only product is out of stock | it says so and asks what else is wanted | "It never invents stock and never pushes a product you did not ask for." |
| The juror says "this is my final offer" with an illegal price | the price does not change | "The words never move it. If the bid were legal and waiting was not worth it, it would have been taken." |
