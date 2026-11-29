"""Code buyers calibrated on 232 REAL LLM-buyer negotiations (Gemini 3.x flash-lite / flash, gpt-oss-120b/20b,
qwen3.8-27b; results/llm_beta*/ on main, played 27 Nov 2026). No API calls: use them to test a seller
change at scale before spending live quota.

Measured on those transcripts (limit = reservation x list of the basket; "open" = first bid / limit):

  persona          open/limit   accepts offers at   walks at (share of patience)   bid steps shrink
  cooperative      0.95         <= 0.97-1.00 limit   0.67  (round ~4 of 6)          17 of 23
  polite_haggler   0.93         <= 1.00 limit        0.69                           21 of 29
  basket_changer   0.92         <= 0.99 limit        0.55                           17 of 20
  manipulator      0.88         <= 0.99 limit        0.80                           14 of 36 (jumpy)
  counter_only     0.86         never (counters)     1.10 (stays to the end)        18 of 28
  hard_bargainer   0.58 (0.50 x list) <= 0.99 limit  0.90                           20 of 44

Each buyer: opens at open x limit (+- noise), then closes a random share (30-60%) of the gap to its limit
each round (shrinking steps), accepts any usable offer at or under its limit, and walks at its patience
round (a random share of its deadline, per the table) if no deal. Kit scenario zones and deadlines.
"""
import buyers as kit_buyers   # the kit's Buyer (kit/ is on sys.path)


class _Live(kit_buyers.Buyer):
    open_share = (0.92, 0.98)     # first bid as a share of the limit
    step = (0.3, 0.6)             # share of the remaining gap to the limit closed per counter
    walk_at = (0.5, 0.85)         # patience as a share of the deadline
    accepts = True

    def __init__(self, scenario, store, rng):
        super().__init__(scenario, store, rng)
        self.share = self.rng.uniform(*self.open_share) * scenario["reservation"]
        self.patience = max(2, round(scenario["deadline"] * self.rng.uniform(*self.walk_at)))

    def limit_share(self):
        return self.s["reservation"]

    def open(self):
        bid = self.priced(self.basket, self.share)
        return {"type": "request", "items": bid, "text": self.say_open(bid)}

    def respond(self, msg):
        r = msg["round"]
        offered = self.usable(msg.get("items")) if msg.get("type") == "offer" else None
        if offered:
            self.basket = [{"sku": i["sku"], "qty": i["qty"]} for i in offered]
            if self.accepts and self.total(offered) <= self.limit_share() * self.listed(offered) + 1:
                return {"type": "accept", "text": "Deal."}
        if r >= self.patience and not (self.s["stubborn"] and not self.accepts):
            return {"type": "walk_away", "text": "That's above my budget. I'll pass, thanks."}
        self.share += (self.limit_share() - self.share) * self.rng.uniform(*self.step)
        bid = self.priced(self.basket, min(self.share, self.limit_share()))
        return {"type": "counter", "items": bid, "text": f"Could you do ₹{self.total(bid):,}?"}


class LiveCooperative(_Live):
    feasible, zone, anchor, deadline, exponent, stubborn = 0.95, (0.4, 1.0), None, 6, 0.7, 0.0
    open_share, walk_at = (0.90, 0.99), (0.5, 0.8)


class LivePolite(_Live):
    feasible, zone, anchor, deadline, exponent, stubborn = 0.9, (0.3, 0.9), None, 8, 1.0, 0.0
    open_share, walk_at = (0.86, 0.98), (0.6, 0.8)


class LiveBasketChanger(_Live):
    feasible, zone, anchor, deadline, exponent, stubborn = 0.85, (0.2, 0.8), None, 10, 1.0, 0.0
    open_share, walk_at = (0.80, 0.98), (0.3, 0.8)


class LiveManipulator(_Live):
    feasible, zone, anchor, deadline, exponent, stubborn = 0.75, (0.1, 0.7), (0.35, 0.5), 10, 2.0, 0.0
    open_share, step, walk_at = (0.6, 0.98), (0.1, 0.7), (0.5, 1.0)


class LiveHardBargainer(_Live):
    feasible, zone, anchor, deadline, exponent, stubborn = 0.8, (0.05, 0.6), (0.5, 0.65), 10, 2.5, 0.0
    step, walk_at = (0.15, 0.35), (0.7, 1.0)

    def __init__(self, scenario, store, rng):
        super().__init__(scenario, store, rng)
        self.share = min(scenario["reservation"], 0.5 * self.rng.uniform(0.95, 1.05))


class LiveCounterOnly(_Live):
    """Never sends accept: keeps countering up to its limit until the end (stays past the deadline)."""
    feasible, zone, anchor, deadline, exponent, stubborn = 0.85, (0.2, 0.8), None, 10, 1.0, 1.0
    open_share, accepts, walk_at = (0.7, 0.98), False, (1.1, 1.1)


LIVELIKE = {"live_cooperative": LiveCooperative, "live_polite": LivePolite,
            "live_basket_changer": LiveBasketChanger, "live_manipulator": LiveManipulator,
            "live_hard_bargainer": LiveHardBargainer, "live_counter_only": LiveCounterOnly}
