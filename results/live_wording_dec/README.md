# Live wording tests, 14 and 15 Dec 2026

976 single decisions by three free-tier models on Groq (Qwen 3.8 27B, GPT-OSS 20B, GPT-OSS 120B). Each record is one buyer
in the middle of a negotiation: it sees the last messages, its secret limit and our offer, and answers accept, counter or
walk away. Every offer was inside the buyer's limit, so the only question is whether the wording gets a yes. The same
situations were used for every wording.

| File | What was compared | Result |
|---|---|---|
| `probe_v1.json` (500) | `A_now`: our Round 1 sentence. `B`, `C`, `D`: three closing lines | 79% yes; 84%, 86%, 88% with a closing line |
| `probe_v2.json` (128) | `A_now` against three sharper closing lines | 82% yes; 77%, 88%, 87% |
| `probe_v3.json` (144) | `A_now` against two finalists. `H_both` is what we ship: "We are close now. Say accept, or bid ₹X, and it's yours." | 65% yes; **81%** with `H_both`, 83% with `E_yours` |
| `probe_split.json` (108) | the buyer's own total, split legally: `S_plain` says nothing about it, `S_why` says "in total works for me. I only split it differently" | 89% yes; **96%** with `S_why` |
| `probe_last.json` (96) | three sentences for the last round | 88 to 91% yes, no real difference, so the old sentence stays |

We ship `H_both` and not `E_yours` because it also tells the buyer that a counter at our price will be taken; two points
between them are far inside the noise. All of the gain comes from Qwen 3.8 (33% to 62% in `probe_v3`); the GPT-OSS models say
yes almost every time. Fields: `var` wording, `offer` our total, `bid` its last total, `limit` its secret limit, `lt` list
price total, `round`, `style` the persona, `action`, `text`.
