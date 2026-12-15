# Live negotiations, 16 Dec 2026: this seller against Round 1

184 full negotiations with three live models on the free Groq tier, played by `tools/llm_beta/batch_ab.py` through the kit's own
harness. Every scenario was played twice, by `seller.py` and by the Round 1 seller, with the same persona, the same secret limit
and the same model. Eight negotiations share one request; the model does not know which seller it faces.

| Model | Clean pairs | This seller | Round 1 | Difference (95% interval) | Deals |
|---|---|---|---|---|---|
| GPT-OSS 120B | 33 | 48.6 | 46.4 | +2.2 (−3.2 to +7.6) | 21 and 19 |
| GPT-OSS 20B | 16 | 58.7 | 60.0 | −1.2 (−3.1 to +0.6) | 12 and 12 |
| Qwen 3.8 27B | 24 | 50.3 | 42.8 | +7.5 (−6.5 to +21.5) | 15 and 13 |
| **All** | **73** | **51.4** | **48.2** | **+3.2 (−2.0 to +8.4)** | 48 and 44 |

A clean pair: both negotiations finished and every reply of the model could be read. When the free tier refused a request, the
buyer repeated its last bid; 18 pairs with such a turn are in the files (`parse_fails` above 0) and not in the table. With them it
is 91 pairs and +2.6 (−1.6 to +6.9).

- Policy violations 0, untrue claims 0, seller errors 0, in all 184.
- 37 of the 55 deals of this seller closed because it took the buyer's bid, 18 because the buyer said yes.
- 12 negotiations got the legal re-split ("in total works for me. I only split it differently"). All 12 ended in a deal.

The gain is in line with the +1.2 points measured on 13,860 replayed negotiations, but 73 pairs are too few to prove it on their own.
