# Round 1 submission checklist (deadline 30 Nov 2026, 11:59 PM IST)

Every line is quoted or derived from the problem statement PDF, the techfest.org page and the kit README.

## Must do (or the entry does not count)

| # | Item | Source | Status |
|---|---|---|---|
| 1 | Every member registered on techfest.org; the team has a Team ID | Rules 1 | team |
| 2 | **Only the Team Leader** submits | Rules 5, PDF p4 | team |
| 3 | One Google Drive folder, link pasted in the "Submission Link" field, shared so anyone with the link can view | Rules 4, PDF p4 | team |
| 4 | In that folder: the abstract, the 3-minute demo video, the code repository link (and the architecture note) | PDF p4 | team |
| 5 | Abstract, max 500 words, covering impact, cost estimate, innovation, build summary | PDF p4 | `ABSTRACT.md`, 481 words, all four sections |
| 6 | 3-minute demo video | PDF p4 | to record: `docs/DEMO_VIDEO_SCRIPT.md` |
| 7 | Code repository with its outputs on the default run (`--log`) | PDF p4, kit README | `results/default_run.jsonl`, `results/default_run_stdout.txt` |
| 8 | The repository link points at the final code: on GitHub the visitor sees the **default branch (main)** first. The final seller and the buyer agent are merged into `main` (tag `round1-final-docs`) | | main, tag `round1-final-docs` |
| 9 | Repository public (or the judges can open it) | | public (checked 28 Nov) |
| 10 | Submit before the deadline; late or lost entries are not accepted | Rules 9, PDF p6 | team |

## Scored in Round 1 (scorecard, PDF p5; Round 1 total rescaled from 90 to 100)

| Criterion | Pts | Evidence the judges read | Where |
|---|---|---|---|
| Benchmark performance | 25 | hidden agentic-buyer run of `seller.py` | `seller.py`; entries under 60% of the example seller are not shortlisted |
| Technical depth | 20 | code repository + **1-page architecture note** | `ARCHITECTURE_1PAGE.md` (one page), `seller.py`, tests |
| Robustness | 15 | results on the manipulator bot | README section "Robustness against the manipulator bot" |
| Innovation | 15 | abstract | `ABSTRACT.md` |
| Feasibility, cost and scale | 15 | abstract: impact, cost estimate | `ABSTRACT.md` cost section |

Stretch goals (all present): own agentic buyer bots (`buyer_agent/`, `tools/llm_beta/`), fairness (`tests/test_fairness.py`),
agent card (`agent_card.md`).

## Round 2 (finals, 16-18 Dec, 70% of the final score)

Re-run on a fresh hidden set, live jury test cases, code walkthrough and design questions, a demo of what is new,
implementation plan with latency and cost numbers, a 10-minute pitch and 5 minutes of Q&A. Everyone presenting
should be able to explain each layer of `seller.py`, the floor formula, why buyer text never sets a price, and the
evidence in `docs/FINDINGS.md`.

## Questions to the organisers

Only through the Doubt section of the Techfest Competition Portal (Rules 11). Emails are not answered.
