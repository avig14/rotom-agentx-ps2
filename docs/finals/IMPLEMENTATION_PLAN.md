# From this repository to a real store

For the "feasibility, cost and scale" criterion: the plan, the latency and the cost, with the numbers we measured and the
ones we assume kept apart.

## What a store has to connect

The seller is one Python file with two inputs the store already has, and no service behind it.

| Piece | What it is | Who owns it |
|---|---|---|
| `Seller(store, policy)` | product list with price, cost and stock; policy file with minimum margins, maximum discount, round limit | the store. A policy change is a file change, not a code change |
| `start(id)`, `respond(message)` | one object per conversation, plain JSON in and out | ours |
| Adapter | turns the store's chat or agent protocol into these messages | to build, about a week per channel |
| Stock and price check at checkout | stock can change between the deal and the payment | the store's order system |

## Plan

| Phase | Time | What runs | Go on only if |
|---|---|---|---|
| 1. Shadow | weeks 1 to 2 | Reads real buyer-agent messages and logs what it would say. Nothing is sent | 0 policy violations, 0 crashes, replies under 50 ms at the 99th percentile |
| 2. Pilot | weeks 3 to 6 | One category, minimum margin set 3 points above the real one, half of the traffic against fixed prices | profit per conversation at least equal to fixed prices; complaints not higher |
| 3. Roll-out | weeks 7 to 10 | All categories, real margins | the same numbers hold for two weeks in each category |
| 4. Many stores | from week 11 | One service, one policy file per store | load test at 10 times the expected peak |

Switch-off: set `max_discount` to 0 in the policy file and reload it. From then on the seller offers list price only.

## Latency

| | Measured | How |
|---|---|---|
| Time per reply | 0.72 ms on average, 2.3 ms at the 99th percentile | `python tools/latency.py`, idle laptop, kit default run |
| Replies per negotiation | 7.6 on average | kit default run |
| Processor time per negotiation | about 5.5 ms | the product of the two |

In production the network round trip (tens of milliseconds) is the whole wait. A seller that calls a language model waits
for the model on every reply.

## Cost

| One million negotiations | Our seller | A seller that calls a language model |
|---|---|---|
| Work | about 1.5 hours of one processor core | 4.2 billion input tokens, plus output (4,200 input tokens per negotiation, measured on our own AI test buyers, 36 live runs) |
| Price | under $1 of compute at $0.05 per core hour (assumption) | $420 for input alone at $0.10 per million tokens (assumption; larger models cost 10 to 30 times that) |
| Depends on | nothing outside the store | a model provider: price, limits, outages |

The demo page has this as a calculator: type in your own volume and prices.

## What a store gains

On the kit's 210 test buyers, same buyers and same seed: profit of ₹2,16,759 against ₹2,06,739 for the example seller
(+4.8%) and ₹2,08,703 for our Round 1 seller, with no broken rule and no conversation left hanging.

## Watching it

Log one line per reply: the rule that decided, our price, the bid, the floor, the time. Look weekly at four numbers: share
of possible deals closed, profit kept, how often the buyer left and how often we left. Six numbers in the seller describe how
buyers behave (how fast raises shrink, how often they leave, how often they say yes). When the mix of buyer agents changes,
measure them again from the log: no training, no new model.

## Risks

| Risk | Answer |
|---|---|
| Buyers learn our price path and wait for the floor | the floor is the store's own minimum, so the loss is bounded by policy. Raise the minimum margin for products where it happens |
| Wrong cost or stock data | the seller is only as right as its file: check the feed every day, check stock again at checkout |
| Different prices for different people | same needs and same bids get the same replies, whatever the buyer says. That is tested, and can be shown to a regulator |
| A bug | every offer passes the policy gate after the decision, so a wrong decision can cost profit but not break policy |
