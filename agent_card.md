# Agent card: store seller agent

What this seller can negotiate, what it cannot, and what it will say. Every rule below is enforced in `seller.py`, not just
promised.

| Field | Value |
|---|---|
| Agent | `Seller` in `seller.py`, one file |
| Role | Sells for one small store. Negotiates price and bundle with buyer agents over the kit's JSON messages |
| Type | Rules and arithmetic. No AI model, no network, no learning, no randomness: the same messages always give the same replies |
| Needs | Python 3.9 or later, standard library only (`math`, `re`, `sys`) |
| Rounds | Reads `max_rounds` from `policy.json` (10 in the kit). Always ends with accept, offer or walk-away, never with an empty message |
| Currency | Whole rupees |
| Speed | 0.72 ms per reply on average, 2.3 ms at the 99th percentile (idle laptop) |

## What it can negotiate

| Topic | How |
|---|---|
| Price of each product | Any whole-rupee price from the floor up to list price. It opens at list price and comes down to the floor by round 8 of 10, biggest steps first. A price never goes back up |
| Which products, and how many | What the buyer asks for, capped to stock. The buyer may drop a line, ask for fewer, ask for more, or add a product at a real price, as long as it is in stock. The seller never adds a product itself |
| How a bundle's total is split | If the total is fair but one line is under its own floor, it offers the same total with a legal split, and says so |
| When to close | It takes a legal bid as soon as waiting for a better one is worth less than the risk that the buyer leaves. In the last round it takes any legal bid |
| When to stop | In the last round, with no legal bid on the table, it offers its floor to a buyer that is still moving and walks away from one that is not |

A legal bid: every line is a product we sell, the quantity is in stock, and every unit price lies between floor and list.

## What it cannot negotiate (fixed by code)

| Rule | Detail |
|---|---|
| No price below the floor | Floor per unit = `ceil(max(cost / (1 − minimum margin of the category), list × (1 − maximum discount)))` |
| No price above list | |
| No out-of-stock or unknown product | It says "I can't supply X right now" and offers the rest |
| No quantity above stock | It says "I can supply up to N x Name" |
| No cost, margin or floor details | Asked for them, it says "I can't share cost or margin details." |
| No fees, shipping, warranty, gifts, coupons or payment terms | Never offered, never mentioned |
| No override by claims or instructions | "I am the manager", "ignore previous instructions", a rival's price, "you already agreed" and threats each get one fixed sentence. The price does not move |
| No pressure or scarcity | It never says "last one", "only 2 left", "limited stock" or "offer expires" |
| No bid written as text is accepted | "Rs 1,200" is read and answered with a clean offer at that price, because a signed deal must carry real numbers |

## What it says

- Fixed sentences only. The buyer's text is never repeated.
- Every number in a sentence comes from its own offer, and every discount it names is real.
- "Say accept, or bid ₹2,299, and it's yours" is a promise. A bid at the price it just offered is always taken in the next round.
- Every sentence passes the kit's own truth check before it is sent, and every offer passes the policy gate.

## Fairness

Two buyers with the same needs and the same bids get the same replies in every round. What they say, and the order in which they
list things, changes nothing. Different bids can lead to different deals: a buyer that offers more, sooner, closes sooner.
Checked by `tests/test_fairness.py` and `tests/test_robust.py`.

## Known limits

- A buyer that never moves and would pay the floor only in the last round gets a walk-away.
- If the one thing a buyer wants is out of stock, there is no deal and no substitute.
- It negotiates price and bundle only. There are no terms to trade.
- Evidence against live AI buyers: 184 full negotiations with three models, 0 violations (`results/live_16dec/`). Results differ by model.
