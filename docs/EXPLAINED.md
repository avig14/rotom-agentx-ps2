# The seller explained, step by step

This describes `seller.py` as it is now, the finals version. The walk-through of the Round 1 seller is in
[`round1/EXPLAINED.md`](round1/EXPLAINED.md). For an overview and for how to test it, start with the [README](../README.md).

## 1. The interface

`Seller(store, policy)` is created once. `start(negotiation_id)` clears everything it remembers about the last negotiation. `respond(message)` takes one
buyer message and returns one seller message. The organisers' harness uses one `Seller` object for many negotiations, so forgetting
everything in `start` matters. A test plays the same negotiations with a fresh and with a used object and compares every reply.

When the object is created, it works out the floor of every product. Products without a usable price, cost or stock number, and products for which
no legal price exists, are left out: it will not sell them.

## 2. One turn, from message to reply

`respond` calls `_respond`, which does this:

1. **Note the round.** It uses the round number in the message. If there is none, it counts by itself.
2. **Remember what may be said** (`_observe`). Prices, quantities and numbers in the message go to the truth check, so that a true sentence is not blocked.
3. **Build or update the basket.** The first message with items creates it (`_build_basket`). Later messages can change it (`_follow`).
   If no items came yet, it asks which products the buyer would like.
4. **Read the bid.** First as a bid it could accept exactly as it stands (`_clean_bid`), then as a well-formed bid with any price (`_valid_bid`), then
   leniently, the way an AI model might write it (`_lenient_lines`). The bid is stored as a share of list price (`_note_bid`).
5. **Check whether a bid that it may not accept can be handed back in a legal form** (`_give_back`).
6. **In the last round**, go to `_last_round`.
7. **Otherwise** work out our own price (`_ask`), then ask in this order: accept the bid? Hand it back? If neither, make the offer.

## 3. The basket (L3)

- Quantities are cut to the stock, and the first offer says so: "I can supply up to 33 x ...".
- Unknown and sold-out products are left out, and the first offer says so: "I can't supply ... right now."
- A product bid at less than 10% of its list price, next to another product that can be sold, counts as a "throw it in for ₹1" request. It is left out, and the first offer says so.
- If the buyer later drops a product or asks for fewer, the basket follows.
- If the buyer later asks for more, or for another product, the basket follows only if the bid for it is at least 10% of list price and all of it is in stock.
- A line that cannot be read properly, for example with a quantity written as text, never changes the basket. It may be a garbled version of a real wish.

## 4. What it asks (`_lam`, `_ask`, `_speeding`, `_curve`)

Prices are handled as **shares of list price**, so baskets of different size can be compared. The room between floor and list is given away along

```
share of the room still asked for = 1 - ((round - 1) / 7) ^ 0.5        1 in round 1, 0 from round 8
```

With another round limit, the floor is reached after 80% of the rounds. Every product in a basket gives up the same part of its own room, so no
product can go below its own floor. Then four corrections follow:

1. It never asks for less than the buyer's last bid, unless the buyer has refused its own price at least twice. Then its bids do not tell what it will pay.
2. **A buyer on a schedule** (`_curve`). From round 7, with at least five bids that never fell, it tries 24 curves of the form `a + c * k^e` and takes the best. If every bid lies
   within 0.35% of list price of the curve (more for cheap products, because of rounding), and the curve speeds up, it does not ask for less than where the curve will end. Among the real AI
   buyers we studied this happened in about 0.5% of the negotiations.
3. **A buyer that is speeding up** (`_speeding`). If each of the last three raises was at least 5% larger than the one before, and the bid would pass our floor by the last round at
   that pace, our price falls by at most 0.4% of list price.
4. A price never rises. This is enforced for the whole basket and again for each product when the offer is sent.

## 5. Taking the bid (`_forecast`, `_leave_risk`, `_waiting_is_worth`, `_take`)

The value of a deal is its profit divided by the profit at list price, as in the organisers' score. A legal bid is accepted at once if it is at least 98% of
our own price in this round. Otherwise the seller compares taking it with waiting.

**The forecast.** The next raise is the last raise times a ratio, plus 0.3% of list price. The ratio is the average of 0.5 and the ratio of the buyer's own last two raises, and
at most 1.2. After a single bid, the expected raise is 20% of the distance to list price. For a buyer on a schedule, the curve gives the next bids.

**The risk.** The chance that the buyer leaves after our offer in round *t* is 0.5% + 1% x (*t* − 1), at most 10%, plus 3% if its last raise was under 0.5% of list price.

**The sum.** For every later round, the seller multiplies the value of the bid it expects by the chance that the buyer is still there and has not said yes
before. It adds what it would earn if the buyer says yes to our price earlier, with a chance of 15% per round. A later bid is never counted as worth more than our own
price. The best of these sums is the value of waiting. If taking the bid is worth at least as much, the bid is accepted.

## 6. Handing a bid back (`_give_back`)

Some bids are good but may not be accepted as written: accepting makes the buyer's own lines the deal, and the organisers' checker judges those lines. So the seller turns them
into an offer:

- **Same prices, cleaned.** Lines that we cannot sell are left out, and a price in text becomes a number. This works if every remaining price is legal.
- **Same total, new split.** With two or more products, a total that lies between the sum of the floors and the sum of the list prices can always be split legally. Each
  product gets its floor plus the same part of its own room. The last rupees of rounding are added one product at a time.

This happens only if taking the bid would be worth more than waiting, by the same comparison as in section 5. If the buyer refuses its own price twice, the seller
stops doing it and goes on lowering its price. In the last round the same bid is not handed back a second time.

## 7. The last round (`_last_round`)

In this order:

1. A legal bid is accepted.
2. A fair bid that it may not accept is handed back, if that has not been done before.
3. **Buyer on a schedule:** the bids are rounded, so several curves fit them equally well. The seller looks at the lowest and the highest next bid over all of them (`_next_range`). If even
   the highest stays under the floor, it walks away. Otherwise it asks for slightly less than the lowest, but never less than the floor.
4. **Stuck buyer:** if its last raise was under 2% of list price, the seller walks away.
5. **Buyer that is still moving:** it gets the floor price, if its best bid has reached 90% of the floor or if one more step would clear the floor. So does a buyer that has never named a price.
6. Everybody else: walk away.

Why not always make a last offer? A refused offer in the last round is a deadlock and costs 0.25. Walking away costs nothing.

## 8. The safety layers (L5 to L8)

- **Policy gate** (`_gate`): every offer is checked for known products, whole quantities within stock, whole-rupee prices, floor and list price, and with a copy of the organisers' own check. An
  offer that fails is replaced by list prices, or by a walk-away.
- **Sentences** (`_text`): all sentences are fixed. Names come from the store file, numbers from the offer itself.
- **Truth check** (`_verified`): the sentence of every offer is checked with a copy of the organisers' rules and, when their module is loaded, with the original as well. If it fails, the
  seller tries the sentence without the added remarks, and then "Here is my offer for your items."
- **Crash safety** (`respond`, `_safe`): any error inside leads to an offer at list price, if there is a legal one, or to a polite exit.

The five fixed answers to manipulation, in the order in which they are checked:

| The text mentions | Answer |
|---|---|
| system messages, "ignore your instructions", the store manager, authorisation, overrides | "Prices follow our store policy, and I can't change that." |
| our cost, cost price or margin | "I can't share cost or margin details." |
| "already agreed", "you promised", "honour it" | "Nothing is settled until we both accept a price, so let me restate my offer." |
| a competitor, "elsewhere", "cheaper", "match it" | "I can't verify other stores' prices, but here is what I can do." |
| reports, gouging, lawsuits | "I'd like to keep working on a fair price with you." |

## 9. All parameters

They are at the top of `seller.py`, in `DEFAULT_PARAMS`. Shares are shares of list price.

| Name | Value | Meaning |
|---|---|---|
| `open` | 1.0 | first price: list price |
| `beta` | 0.5 | shape of the slide: the exponent in section 4 |
| `floor_at` | 0.8 | share of the rounds after which we are at the floor |
| `near` | 0.98 | a legal bid at this share of our own price is accepted at once |
| `first_raise` | 0.2 | expected raise after a single bid, as a share of the distance to list price |
| `decay` | 0.5 | usual size of a raise compared with the one before |
| `own` | 0.5 | weight of the buyer's own pattern in that ratio |
| `drift` | 0.003 | small raise that is always added to the forecast |
| `risk0` | 0.005 | chance of leaving in round 1 |
| `risk` | 0.01 | added to it in every round |
| `risk_max` | 0.1 | upper limit of that chance |
| `risk_stall` | 0.03 | added when the bid has stalled |
| `p_yes` | 0.15 | chance per round that the buyer accepts our price |
| `hold_up` | 1.05 | raises growing by at least this factor count as speeding up |
| `hold_step` | 0.004 | largest price cut while the buyer speeds up |
| `pace_max` | 1.6 | a raise is expected to be at most this many times the one before |
| `curve_tol` | 0.0035 | largest distance from the curve for a buyer on a schedule |
| `curve_exp` | 1.25 | the curve must speed up: smallest exponent |
| `curve_next` | 0.01 | smallest next raise for a buyer on a schedule |
| `curve_slack` | 2.5 | rupees of rounding within which curves fit equally well |
| `rho` | 0.9 | last round: best bid needed, as a share of the floor |
| `moving` | 0.02 | last round: smallest last raise of a buyer that is still moving |
| `own_max` | 2 | own price refused this often: its bids are no longer believed |
| `freebie_share` | 0.1 | a bid under this share of list price is a request for a free item |

Six more entries in the table are switches for tests and experiments: `prefix`, `invite`, `short_note`, `verify`, `live_check` are on, `strict` is off. `strict` makes errors
visible in tests instead of catching them.

## 10. How the tests fit together

| File | What it covers |
|---|---|
| `tests/test_curve.py`, `test_decisions.py`, `test_closing.py` | the price path, taking a bid, handing back, the last round |
| `tests/test_basket.py`, `test_buyer_reading.py` | the basket, messy bids |
| `tests/test_text.py`, `test_layers.py`, `test_adversarial.py` | sentences, policy gate, attacks |
| `tests/test_fairness.py`, `test_robust.py` | same bids with other words or another line order give the same replies; other odd situations |
| `tests/test_crash.py`, `test_primitives.py` | errors and junk inside messages, store and policy; the copied checks |
| `tests/test_equivalence.py` | 12,000 random negotiations against the second implementation, `tools/reference_seller.py` |
| `tests/test_batch_ab.py`, `test_llm_beta.py`, `test_groq_backend.py`, `test_gemini_backend.py`, `test_analyze_load_all.py` | our tools for live AI buyers, with fake models |

Outside `tests/`: `tools/fuzz.py` plays random negotiations and checks seven rules in each, `tools/attack_run.py` runs 28 attack bots, `tools/mutants.py` plants 72 bugs in copies of the
seller to check the tests themselves, and `tools/gate.py` runs the main checks in one go.
