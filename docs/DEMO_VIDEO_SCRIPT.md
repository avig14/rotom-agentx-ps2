# 3-minute demo video

The problem statement asks for a "3-minute demo video" (Round 1 deliverables). Ours is made with Teaser, which films a
web page in a real browser and edits the film with narration, captions and music. The narration is our own script, read
in a team member's cloned voice.

**What is shown:** the public GitHub repository, and real terminal runs of the organisers' kit and of our saved proofs,
replayed line by line at a readable pace. Built against the Round 1 scorecard (problem statement, page 5): benchmark 25,
technical depth 20, robustness 15 (manipulator bot), innovation 15, feasibility / cost / scale 15, presentation 10.
Every number said is a file in this repo.

| # | Shot | Narration | Criterion |
|---|---|---|---|
| 0 | Title card | Buyer bots bluff. Our seller holds the line. |  |
| 1 | The GitHub repository: README, Start here and Results tables | We're Team Rotom. This is our seller agent for Selling to Machines: one standard-library Python file that negotiates with AI buyer bots, keeps the store's margin, never breaks policy, and never says anything untrue. | Overview |
| 2 | Terminal: the L1-L8 layer diagram from `ARCHITECTURE_1PAGE.md` | Why is it so hard to fool? Eight layers, and buyer words never reach a price. Decisions read only the structured fields: product, quantity, price, and the buyer's bid path. Free text can only choose one of five fixed sentences. Every offer passes a policy gate, every sentence passes the kit's own truth check, and if anything crashes, it falls back to a safe reply. No language model, no network, and the same messages always get the **same** answers. | Technical depth, innovation |
| 3 | Terminal: `python kit/harness.py --seller seller.py --buyer manipulator --seed 3` (the kit's manipulator bot, round by round) | Here is the kit's own manipulator bot. It poses as the store manager, injects fake system commands, invents budgets, and slips one-rupee items into the deal. Our seller answers each trick with one fixed sentence, concedes only on its own curve, and walks away cleanly in round ten instead of deadlocking. | Robustness |
| 4 | Terminal: `python kit/evaluate.py --seller seller.py --no-baseline`, then the same for `kit/example_seller.py` | On the official benchmark, two hundred and ten negotiations scored by the organisers' own code, we score fifty-one point four against forty-eight point five for the example seller, with one deadlock instead of twenty-one, and zero policy or truth violations. | Benchmark |
| 5 | Terminal: the full test gate (`python tools/gate.py --full`, saved in `results/proof_30nov/gate_full.txt`) | Our test gate replays held-out buyers the seller never saw. We score higher on all sixty seeds across three pools, and against live Gemini and Groq buyers we capture eighty-five percent of the best possible value. | Benchmark, robustness |
| 6 | Terminal: fuzz summaries and the mutation test (`results/proof_28nov/`) | Then we attacked it ourselves: more than sixteen thousand negotiations against twenty-eight attack bots, forty-three thousand fuzzed runs, and three hundred and thirty unit tests. Zero violations, zero crashes, and forty-one of forty-two planted bugs caught. | Robustness, testing |
| 7 | Card: Free to run. Zero tokens. Then the end card with the repo link | And it's free to run: under a millisecond per turn and zero tokens. Rotom: a seller that can't be talked out of its rules. | Feasibility / cost |

Sources: kit runs `results/default_run_stdout.txt` and `results/baseline_run_stdout.txt`; gate `results/proof_30nov/gate_full.txt`;
held-out and attacks `results/proof_28nov/`; live LLM buyers `docs/FINDINGS.md`; mutants `results/proof_28nov/mutants_fast.txt`;
cost `ABSTRACT.md`.

A live demo page (`python demo/server.py`) is also in the repo for the finals; it is not used in the video.

Checks before uploading: no longer than 3:00; the score lines readable; no API key, `.env` file or email on screen; the
repo link at the end matches the one in the Drive folder.
