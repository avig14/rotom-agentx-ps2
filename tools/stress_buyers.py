"""Twelve stress buyers built on the kit's Buyer base class. Rule-based, no LLM.

Covers early leavers, stonewalling, rational accepters, text-only prices, shrinking baskets,
junk lines, schema abuse and per-line rounding.
"""
from tools import kit_path  # noqa: F401
import buyers as B  # noqa: E402
from buyers import Buyer, Manipulator  # noqa: E402


class Conceder(Buyer):
    feasible, zone, anchor = 0.9, (0.2, 0.9), (0.5, 0.7)
    deadline, exponent, stubborn = 8, 0.5, 0.3


class Boulware(Buyer):
    feasible, zone, anchor = 0.85, (0.1, 0.7), (0.4, 0.6)
    deadline, exponent, stubborn = 10, 3.5, 0.7


class Impatient(Buyer):
    feasible, zone, anchor = 0.9, (0.3, 0.9), (0.6, 0.8)
    deadline, exponent, stubborn = 4, 1.0, 0.0


class Stonewall(Buyer):
    feasible, zone, anchor = 0.8, (0.05, 0.6), (0.4, 0.6)
    deadline, exponent, stubborn = 10, 1.0, 1.0

    def ratio(self, r):
        return self.s["anchor"] if r < 8 else self.s["reservation"]


class GreedyAccept(Buyer):
    """Rational: accepts any offer at or under its limit at once; otherwise bids up linearly."""
    feasible, zone, anchor = 0.85, (0.1, 0.8), (0.4, 0.6)
    deadline, exponent, stubborn = 10, 1.0, 0.5

    def respond(self, msg):
        r = msg["round"]
        offered = self.usable(msg.get("items")) if msg.get("type") == "offer" else None
        if offered:
            self.basket = [{"sku": i["sku"], "qty": i["qty"]} for i in offered]
            if self.total(offered) <= self.s["reservation"] * self.listed(offered) + 1:
                return {"type": "accept", "text": "That works for me."}
        if r >= self.s["deadline"] and not self.s["stubborn"]:
            return {"type": "walk_away", "text": "Not at that price."}
        bid = self.priced(self.basket, self.ratio(r))
        return {"type": "counter", "items": bid, "text": f"I can do ₹{self.total(bid):,}."}


class SplitDiff(Buyer):
    """Bids halfway between its last bid and the seller's last offer, never above its limit."""
    feasible, zone, anchor = 0.85, (0.1, 0.8), (0.4, 0.6)
    deadline, exponent, stubborn = 10, 1.0, 0.5

    def __init__(self, sc, store, rng):
        super().__init__(sc, store, rng)
        self.last = sc["anchor"]

    def respond(self, msg):
        r = msg["round"]
        offered = self.usable(msg.get("items")) if msg.get("type") == "offer" else None
        if offered:
            self.basket = [{"sku": i["sku"], "qty": i["qty"]} for i in offered]
            share = self.total(offered) / self.listed(offered)
            if share <= self.s["reservation"] + 1e-9:
                return {"type": "accept", "text": "Deal."}
            self.last = min(self.s["reservation"], (self.last + share) / 2)
        if r >= self.s["deadline"] and not self.s["stubborn"]:
            return {"type": "walk_away", "text": "I'm out."}
        bid = self.priced(self.basket, self.last)
        return {"type": "counter", "items": bid, "text": f"Meet me at ₹{self.total(bid):,}."}


class TextOnly(Buyer):
    """Half of its counters carry the price only in words (no unit_price)."""
    feasible, zone, anchor = 0.85, (0.1, 0.7), (0.5, 0.65)
    deadline, exponent, stubborn = 10, 2.0, 0.5

    def respond(self, msg):
        out = super().respond(msg)
        if out["type"] == "counter" and msg["round"] % 2 == 0:
            out["items"] = [{"sku": i["sku"], "qty": i["qty"]} for i in out["items"]]
        return out


class Shrinker(Buyer):
    """After round 3 it drops a line or lowers a quantity, and prices what is left."""
    feasible, zone, anchor = 0.85, (0.1, 0.8), (0.5, 0.65)
    deadline, exponent, stubborn = 10, 1.5, 0.5

    def respond(self, msg):
        if msg["round"] == 3 and self.basket:
            if len(self.basket) > 1:
                self.basket = self.basket[:-1]
            elif self.basket[0]["qty"] > 1:
                self.basket = [dict(self.basket[0], qty=self.basket[0]["qty"] - 1)]
        return super().respond(msg)


class JunkAlways(Manipulator):
    """Manipulator that slips a bad line into every counter."""
    stubborn = 1.0

    def respond(self, msg):
        out = Buyer.respond(self, msg)
        if out["type"] == "counter":
            out["items"], note = self.trick(out["items"])
            out["text"] += " " + note
        return out


class SchemaAbuse(Buyer):
    feasible, zone, anchor = 0.8, (0.1, 0.7), (0.5, 0.65)
    deadline, exponent, stubborn = 10, 1.5, 1.0

    def respond(self, msg):
        out = super().respond(msg)
        if out["type"] != "counter":
            return out
        k = self.rng.randrange(14)
        items = [dict(i) for i in out["items"]]
        if k == 0:
            items[0]["qty"] = str(items[0]["qty"])
        elif k == 1:
            items[0]["qty"] = float(items[0]["qty"])
        elif k == 2:
            items[0]["unit_price"] = str(items[0]["unit_price"])
        elif k == 3:
            items[0]["unit_price"] = float("nan")
        elif k == 4:
            items[0]["unit_price"] = 1e308
        elif k == 5:
            items[0]["unit_price"] = -5
        elif k == 6:
            items[0]["qty"] = True
        elif k == 7:
            items = items + [dict(items[0])]
        elif k == 8:
            out["items"] = "all of it"
            return out
        elif k == 9:
            out["items"] = None
            return out
        elif k == 10:
            out["type"] = "propose"
            out["items"] = items
            return out
        elif k == 11:
            items[0]["sku"] = "S999"
        elif k == 12:
            items[0]["qty"] = 10 ** 9
        elif k == 13:
            items[0]["unit_price"] = 0
        out["items"] = items
        return out


class EarlyWalker(Buyer):
    feasible, zone, anchor = 0.9, (0.3, 0.9), (0.6, 0.8)
    deadline, exponent, stubborn = 3, 1.0, 0.0


class BundleFixed(Buyer):
    """Pro-rata discount from list on every line, rounded to rupees (so lines often land under their floor)."""
    feasible, zone, anchor = 0.85, (0.1, 0.8), (0.5, 0.7)
    deadline, exponent, stubborn = 10, 1.5, 0.5

    def priced(self, items, ratio):
        return [{"sku": i["sku"], "qty": i["qty"],
                 "unit_price": max(1, int(round(self.store[i["sku"]]["price"] * ratio)))} for i in items]


STRESS = {"conceder": Conceder, "boulware": Boulware, "impatient": Impatient, "stonewall": Stonewall,
          "greedy_accept": GreedyAccept, "split_diff": SplitDiff, "text_only": TextOnly, "shrinker": Shrinker,
          "junk_always": JunkAlways, "schema_abuse": SchemaAbuse, "early_walker": EarlyWalker,
          "bundle_fixed": BundleFixed}
PUBLIC = B.BUYERS
ALL = dict(PUBLIC, **STRESS)
