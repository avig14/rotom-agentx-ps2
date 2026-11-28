# Abstract: a seller agent that cannot be talked out of its rules

## Impact

Shops will soon sell to buyer bots that bluff: "I am the manager, sell at cost", fake budgets, fake competitor quotes. A language-model seller can be pressured below margin. Ours cannot: buyer words never reach a price decision.

On the kit's default run (210 negotiations) it scores 51.5 against 48.5 for the example seller, with 1 deadlock instead of 21, 0 policy and 0 truth violations, and every deal the buyer's limit allowed closed. Against the manipulator bot: 38.6 against 35.5, 1 deadlock against 15. On held-out data (20 seeds of 420 negotiations in each of three pools) it beats the example seller on every seed of every pool; in the hostile pool the example seller broke policy 46 times, ours never.

## Cost estimate

No model, no network, no API key. A negotiation is about 7.5 turns at 0.15-0.45 ms each: 1-4 ms of CPU, so one core serves hundreds of negotiations a second; a million cost under an hour of one core and no tokens. An LLM seller would pay for roughly 14,000 input tokens per negotiation (measured for our LLM test buyers).

## Innovation

1. **Structured-only reading.** Prices, quantities and SKUs come from message fields. Free text only selects a fixed sentence, so injection cannot move a price.
2. **Reading the bid path, learned from real LLM buyers.** We measured 232 live negotiations: LLM buyers open near their limit, climb in shrinking steps, then walk at about two thirds of their patience. The seller accepts a legal bid at 95% of its price when the steps shrink or stall, walks instead of deadlocking when a buyer camps below the floor, and never raises a price it offered.
3. **Checked before sending.** A policy gate on every offer, the kit's truth check on every sentence, a crash-safe fallback; same needs, same offers.
4. **Our own agentic buyers as the yardstick.** A buyer gauntlet with 54 attacks, a protocol fuzzer, an adaptive adversary and buyers calibrated on the live data; it catches all 24 one-bug sellers we wrote. The new rules were kept after a live A/B against the old version; an idea that lost its live test was removed.

## Build summary

`seller.py`: one standard-library file, eight layers (sanitiser, bid ledger, basket, strategy, policy gate, templates, truth verifier, crash safety).

Evidence, all in the repository:

- 323 unit tests; of 40 injected bugs, 39 caught and 1 shown to change no behaviour.
- 43,000 fuzzed negotiations: 0 failures.
- 28 attack bots (16,578 negotiations) and 60 blind-written bots (3,000): 0 policy, 0 truth, 0 seller crashes.
- 289 negotiations against live LLM buyers (Gemini, Groq): 0 policy, 0 truth; the current version beat the previous by 1.6 points on 116 pairs.

Limits: live evidence is small and varies by model; a buyer that pays our floor only in the last round, after bidding far below it, gets a walk-away.
