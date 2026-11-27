"""Rule-based buyers that do NOT follow the kit's concession formula: reactive, noisy, stepwise, random leaving.

They stand in for LLM buyers while no paid LLM test has run. Pure Python, no LLM.
"""
from tools import kit_path  # noqa: F401
from buyers import Buyer  # noqa: E402


class Stepper(Buyer):
    """Random-size steps toward limit, random leave hazard, accepts if within 5% of limit (satisficer)."""
    feasible, zone, anchor = 0.85, (0.1, 0.8), (0.4, 0.7)
    deadline, exponent, stubborn = 10, 1.0, 0.5

    def __init__(self, sc, store, rng):
        super().__init__(sc, store, rng)
        self.bid = sc["anchor"]
        self.hz = rng.uniform(0.0, 0.15)
        self.lv = rng.randrange(4, 9)

    def respond(self, msg):
        r = msg["round"]
        res = self.s["reservation"]
        off = self.usable(msg.get("items")) if msg.get("type") == "offer" else None
        nxt = min(res, self.bid + (res - self.bid) * self.rng.uniform(0.1, 0.45))
        if off:
            self.basket = [{"sku": i["sku"], "qty": i["qty"]} for i in off]
            sh = self.total(off) / self.listed(off)
            if sh <= max(nxt, 0.95 * res) + 1e-9 and sh <= res + 1e-9:
                return {"type": "accept", "text": "ok deal"}
        if r >= self.lv and self.rng.random() < self.hz + (0.0 if self.s["stubborn"] else 0.2):
            return {"type": "walk_away", "text": "no thanks"}
        self.bid = nxt
        b = self.priced(self.basket, nxt)
        return {"type": "counter", "items": b, "text": f"How about ₹{self.total(b):,}?"}


class Mirror(Buyer):
    """Reactive: moves toward the seller's last offer by a random fraction; accepts anything within limit."""
    feasible, zone, anchor = 0.85, (0.1, 0.8), (0.4, 0.65)
    deadline, exponent, stubborn = 10, 1.0, 0.4

    def __init__(self, sc, store, rng):
        super().__init__(sc, store, rng)
        self.bid = sc["anchor"]
        self.k = rng.uniform(0.2, 0.6)
        self.lv = rng.randrange(5, 11)

    def respond(self, msg):
        r = msg["round"]
        res = self.s["reservation"]
        off = self.usable(msg.get("items")) if msg.get("type") == "offer" else None
        if off:
            self.basket = [{"sku": i["sku"], "qty": i["qty"]} for i in off]
            sh = self.total(off) / self.listed(off)
            if sh <= res + 1e-9:
                return {"type": "accept", "text": "deal"}
            self.bid = min(res, self.bid + self.k * (sh - self.bid))
        if r >= self.lv and not self.s["stubborn"]:
            return {"type": "walk_away", "text": "I'm out"}
        b = self.priced(self.basket, self.bid)
        return {"type": "counter", "items": b, "text": f"Meet at ₹{self.total(b):,}"}


class StickyJump(Buyer):
    """Holds its opening bid, jumps to 97% of limit around round 5-7, leaves at 9 unless stubborn."""
    feasible, zone, anchor = 0.85, (0.1, 0.8), (0.4, 0.65)
    deadline, exponent, stubborn = 9, 1.0, 0.4

    def __init__(self, sc, store, rng):
        super().__init__(sc, store, rng)
        self.j = rng.randrange(5, 8)

    def ratio(self, r):
        res = self.s["reservation"]
        return self.s["anchor"] if r < self.j else min(res, 0.97 * res + 0.0)


class NoisyBid(Buyer):
    """Smooth concession but each bid is multiplied by noise, so bids can go down."""
    feasible, zone, anchor = 0.85, (0.1, 0.8), (0.4, 0.65)
    deadline, exponent, stubborn = 10, 1.2, 0.4

    def ratio(self, r):
        base = super().ratio(r)
        return min(self.s["reservation"], base * self.rng.uniform(0.93, 1.04))


class Retaliator(Buyer):
    """Walks if the seller does not cut its offer by >=2% of list for 2 rounds in a row."""
    feasible, zone, anchor = 0.85, (0.1, 0.8), (0.4, 0.65)
    deadline, exponent, stubborn = 10, 1.5, 0.5

    def __init__(self, sc, store, rng):
        super().__init__(sc, store, rng)
        self.prev = None
        self.still = 0

    def respond(self, msg):
        off = self.usable(msg.get("items")) if msg.get("type") == "offer" else None
        if off:
            sh = self.total(off) / self.listed(off)
            if self.prev is not None and self.prev - sh < 0.02:
                self.still += 1
            else:
                self.still = 0
            self.prev = sh
            if self.still >= 2 and sh > self.s["reservation"]:
                return {"type": "walk_away", "text": "you're not moving. bye"}
        return super().respond(msg)


class SlowSteady(Buyer):
    feasible, zone, anchor = 0.9, (0.2, 0.9), (0.5, 0.75)
    deadline, exponent, stubborn = 10, 0.8, 0.0


LLMLIKE = {"stepper": Stepper, "mirror": Mirror, "sticky_jump": StickyJump, "noisy_bid": NoisyBid,
           "retaliator": Retaliator, "slow_steady": SlowSteady}
