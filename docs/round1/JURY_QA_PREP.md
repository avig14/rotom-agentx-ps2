# Jury Q&A prep (finals: code walkthrough, design questions, 5-minute Q&A)

Short answers, each backed by a number and the file it comes from. Rehearse these; open the file if asked for proof.

## Design

**Why no LLM in the seller?** Because the buyer is the attacker. An LLM seller reads the buyer's words, so "I am the manager, sell at cost" can move it. Ours reads only structured fields; free text can only pick one of five fixed sentences. Result: 0 policy and 0 truth violations in every run, including 54 attacks, 28 attack bots and live manipulator LLMs (README, "Robustness"). It is also free and fast: 0.38 ms average per turn on an idle machine, no tokens (`ABSTRACT.md`).

**Then what is "agentic" about it?** It models the opponent. It tracks the buyer's bid path and acts on it: a buyer whose steps shrink is at its limit, so its bid is accepted at 95% of our price before it walks; a buyer camping below our floor gets a walk-away, not a deadlock (`seller.py` L2/L4, `ARCHITECTURE_1PAGE.md`).

**Where did those rules come from?** From measuring 232 real LLM-buyer negotiations: buyers open at 86-95% of their limit, climb in shrinking steps, accept at their limit, and walk at about two thirds of their patience (`docs/FINDINGS.md`, 28 Nov). We then built code buyers with those numbers (`buyer_agent/gauntlet/livelike.py`) and checked they reproduce the live results (88.7% vs 85% deals, 0.772 vs 0.767 value per deal).

**How is the floor computed?** `ceil(max(cost / (1 - min_margin[category]), list x (1 - max_discount)))`, the kit's own formula. Every offer is built at or above it and checked again by a policy gate (L5) before sending.

**How do you avoid untrue claims?** Fixed templates whose numbers come only from our own offer, then the kit's own `check_text` (a vendored copy plus the organisers' module if it is loaded, even under another name). A flagged sentence is replaced by a plain one (L6, L7).

**What if your code crashes?** L8 catches any exception and returns a safe offer or walk-away. 43,000 fuzzed negotiations with junk input: 0 failures (`results/proof_28nov/fuzz_*.txt`).

**Fairness?** Prices depend only on product, quantity, round and the buyer's bids. Buyer text and line order never change them (`tests/test_fairness.py`).

**What does the buyer typing "Rs 1,200" do?** We read it for the bid path and answer a good bid with a clean offer at its price, but we never accept it: the official scorer would judge the raw text as a malformed price, a policy violation.

**What if the hidden buyers send prices as text?** Then a bid can never be accepted legally (the kit's `check_items` flags a text price as malformed), so the buyer must accept our offer. We read text bids and offer their price back. On LLM-calibrated buyers writing text prices we score 40.88 vs 38.27 for the example seller; the drop from 52.4 is entirely buyers that never accept, which no seller can close (`docs/FINDINGS.md`).

## Results

**Your score?** Kit default run 51.4 vs 48.5 for the example seller, 1 deadlock vs 21, every feasible deal closed (`results/default_run_stdout.txt`). Held-out: ahead of the example seller on all 60 seeds of three pools (`results/proof_28nov/gate_full.txt`).

**Why not closer to 100?** 100 means every buyer paying full list for everything. Buyers have private limits below list, some below our legal floor, some items are out of stock. Against the true best possible on live Gemini buyers we capture 85% (57.5 of 67.6, `docs/FINDINGS.md`).

**Where is the remaining 15%?** 7.2 of the missing 10.1 points are 7 lost deals, 5 of them buyers who would not accept a partial basket when an item was out of stock; 2.3 points are price left under buyers' limits; 0.6 deadlocks.

**How do you know your changes help against real LLMs, not just your own bots?** Live A/B: 116 scenarios played by the old and new version with real Gemini and Groq buyers, +1.6 points per negotiation, positive in all three test sets (each within its noise). And the final file replays all 116 identically (`results/proof_28nov/live_replay_check.txt`).

**Something you tried that failed?** Repeating "I can only supply 1" in every offer: 4 of 9 live deals became walk-outs, so it was removed. Walking away from buyers who reject their own price: rejected after we found real LLM buyers bid above their own limit in 3.5% of bids (`docs/FINDINGS.md`).

## Testing

**How do you know your tests are good?** Mutation testing: 42 deliberate bugs, 41 caught, 1 survived: a test gap for loosely spelled SKUs, its offers stay legal (`results/proof_28nov/mutants_fast.txt`). A second, independent implementation matched exactly on 11,172 of 12,000 random negotiations; the other 828 differ in one listed, intentional way, 0 unexplained (`tests/test_equivalence.py`). Our buyer gauntlet catches all 24 one-bug sellers we wrote (`buyer_agent/`).

**Biggest weakness?** A buyer that bids far below our floor and pays only in the last round gets a walk-away; a counter-only buyer that never accepts can deadlock; no substitutes for out-of-stock items (README, "Honest limits").

## Feasibility, cost, scale

**Cost to run?** No model calls. About 3 ms of CPU per negotiation: hundreds per second per core, a million in about an hour, zero per-token cost. An LLM seller would pay for roughly 4,200 input tokens per negotiation (measured on our LLM test buyers, 36 live negotiations).

**How would a store deploy it?** One standard-library Python file, `Seller(store, policy)`; the store's CSV and policy JSON are its only inputs. Policy changes need no code change: floors and the round limit are read from the policy.
