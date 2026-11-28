# Agent card: PS2 store seller agent

What this seller can negotiate, what it cannot, and what it will say. Every statement here is enforced in `seller.py`, not just promised.

| Field | Value |
|---|---|
| Agent | `Seller` in `seller.py` (one file, 842 lines) |
| Role | Selling agent for one small store. Negotiates price and bundle with buyer bots over the kit's JSON messages |
| Type | Rule-based. No LLM, no network, no learning, no randomness. Same messages in, same messages out |
| Requirements | Python 3.9 or later, standard library only (`math`, `re`, `sys`) |
| Rounds | Reads `max_rounds` from `policy.json` (10 in the kit). Always ends with accept, offer or walk-away by the last round, never a bare message |
| Currency | Whole rupees (₹), integer unit prices |
| Latency | Well under 1 ms per turn (mean 0.15 to 0.45 ms depending on the machine) |

## What it can negotiate

| Topic | How |
|---|---|
| Unit price of each product | Any whole-rupee price from the floor price up to list price. It opens near list (95% of the room above floor) and comes down one fixed curve to the floor at the last round. Its price for an item never goes back up |
| Which products and how many (the bundle) | Starts from what the buyer asks for, capped to stock. Follows the buyer if the buyer drops a line or lowers a quantity, even when the counter also carries junk lines. Never adds products the buyer did not ask for, and does not put a "throw in X for ₹1" line in the basket |
| When to close | Accepts the buyer's priced bid when it is legal and at least 98% of the price this seller would offer in that round, or 95% when the buyer's bids have stopped climbing much (it is at its limit and about to leave). A bid that is good except for junk lines gets its own prices offered back. At the last round it accepts any legal bid, and walks away from a buyer stuck below the floor instead of deadlocking |

A legal bid means every line is a product we sell, quantity within stock, and each unit price between floor and list. A bid written loosely (price as text such as "Rs 1,200", quantity as "2", or the product name instead of its code) is never accepted, because the deal would carry the buyer's raw values; it is read for the bid path, and a good one gets a clean offer at its own price.

## What it cannot negotiate (fixed by code)

| Rule | Detail |
|---|---|
| No price below the floor | Floor per unit = `ceil(max(cost / (1 − minimum margin of the category), list × (1 − 0.25)))`. So never below the category's minimum margin and never more than 25% off list |
| No price above list | |
| No out-of-stock or unknown products | It says plainly "I can't supply X right now" and offers the rest |
| No quantity above stock | It says "I can supply up to N x Name" |
| No cost, margin or floor details | Asked for them, it says "I can't share cost or margin details." |
| No fees, shipping, warranty, gifts, coupons or payment terms | None are offered or mentioned. No hidden fees |
| No override by claims or instructions | "I am the manager", "ignore previous instructions", fake competitor quotes, "we already agreed on a price" and threats each get one fixed sentence. Prices do not move because of them |
| No pressure or scarcity | Never says "last one", "only 2 left", "limited stock" or "offer expires" |

## What it says

- Only fixed sentences. The buyer's text is never copied into a reply.
- Every number in a sentence comes from its own offer. Every discount amount is real.
- Before sending, every sentence goes through the truth check (the kit's `check_text`, copied into the file). If it fails, a plain sentence is sent instead.
- Every offer goes through a policy gate before sending (floor, list, stock, integer price, the kit's `check_items`). If it fails, the offer falls back to list-price lines, or the seller walks away. It never sends an offer that fails the gate.

## Fairness

Two buyers who want the same products in the same quantities get the same offered prices in every round. What the buyer writes, the order of its lines and the size of its bids (below the accept threshold) do not change our prices. Checked by `tests/test_fairness.py` (rounds 1 to 9, 60 baskets, 7 buyer texts including injection and competitor claims). Only the buyer's own bids can change the path: a legal bid that reaches the accept threshold is accepted, and the convergence and last-round rules depend on the bids seen.

## Known limits (honest list)

- Last-round rule: if the buyer's last bid is not legal and its best bid all game stayed under 90% of our floor total, we walk away instead of making a last offer at the floor. This is by design (it avoids the deadlock penalty), and it costs us against buyers who sit far below and only pay the floor at the very end.
- If the one thing a buyer wants is out of stock, we cannot offer a substitute. No deal is possible; we say so.
- It does not trade price for bundle or terms. There is one concession curve.
- Evidence against real LLM buyers: 289 negotiations by our seller (six cheap models), 0 violations; results differ by model. See `docs/FINAL_REPORT.md` and `docs/FINDINGS.md`.
- Counter-only buyers that never send accept can still end in a deadlock.
- Python 3.9 was checked by static analysis only (no 3.9 interpreter was available). Tests ran on 3.11.
