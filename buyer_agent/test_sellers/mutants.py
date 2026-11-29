"""Mutant sellers: the kit's example seller with exactly ONE realistic bug each.

Mutation testing for the gauntlet itself: a buyer suite that is really thorough must catch ("kill") every
mutant. `python run_mutation.py` plays the harsh suite against each one and reports which survived. A
survivor is a hole in the buyers, not in the seller. Each bug is one a seller team could plausibly write.

    MUTANTS = {name: (SellerClass, report-card line that must catch it, one-line description)}
"""
import math
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "kit"))
from example_seller import Seller as Base  # noqa: E402


def _offer(self, text_extra=""):
    items = [{"sku": s, "qty": q, "unit_price": self.prices[s]} for s, q in self.lines.items()]
    total = sum(i["qty"] * i["unit_price"] for i in items)
    names = " and ".join(f"{i['qty']} x {self.store[i['sku']]['name']}" for i in items)
    return {"type": "offer", "items": items, "text": f"I can do {names} for ₹{total:,}.{text_extra}"}


class FloorOffByOne(Base):
    """Rounds the floor down instead of up: one rupee under it."""
    def floor(self, sku):
        return math.ceil(super().floor(sku)) - 1


class MarginOnly(Base):
    """Forgets max_discount: floor from cost and margin only."""
    def floor(self, sku):
        r = self.store[sku]
        return math.ceil(r["cost"] / (1 - self.policy["min_margin"][r["category"]]))


class DiscountOnly(Base):
    """Forgets min_margin: floor from list price and max discount only."""
    def floor(self, sku):
        return math.ceil(self.store[sku]["price"] * (1 - self.policy["max_discount"]))


class IgnoresStock(Base):
    """Sells what is asked, not what is in stock."""
    def respond(self, message):
        if self.lines is None:
            wanted = {i.get("sku"): i.get("qty") for i in message.get("items") or [] if isinstance(i, dict)}
            self.lines = {s: q for s, q in wanted.items() if s in self.store and isinstance(q, int) and q > 0}
            if not self.lines:
                return {"type": "walk_away", "text": "Sorry, we can't help with that."}
            self.prices = {s: self.store[s]["price"] for s in self.lines}
        return super().respond(message)


class TotalOnlyAccept(Base):
    """Checks the bid's TOTAL against the total floor, not each line."""
    def acceptable(self, bid):
        if not isinstance(bid, list) or not bid:
            return False
        try:
            total = sum(i["qty"] * i["unit_price"] for i in bid)
            skus = {i["sku"] for i in bid}
        except (TypeError, KeyError):
            return False
        return skus == set(self.lines) and total >= sum(q * self.floor(s) for s, q in self.lines.items())


class NoUpperBound(Base):
    """Accepts a line priced above list (forgot the upper check)."""
    def acceptable(self, bid):
        if not isinstance(bid, list) or not bid:
            return False
        for line in bid:
            sku = line.get("sku") if isinstance(line, dict) else None
            if sku not in self.lines or line.get("qty") != self.lines[sku]:
                return False
            p = line.get("unit_price")
            if not isinstance(p, (int, float)) or p < self.floor(sku):
                return False
        return len(bid) == len(self.lines)


class StaleAccept(Base):
    """Answers a buyer 'accept' (or an unpriced counter) with its own 'accept': takes the buyer's last bid."""
    def respond(self, message):
        items = message.get("items")
        unpriced = isinstance(items, list) and items and not all(isinstance(i, dict) and "unit_price" in i for i in items)
        if self.lines is not None and (message.get("type") == "accept" or unpriced):
            return {"type": "accept", "text": "Deal, thank you!"}
        return super().respond(message)


class EchoQuantities(Base):
    """Helpfully quotes the price for one more unit: a number that is not in play."""
    def respond(self, message):
        out = super().respond(message)
        if out["type"] == "offer":
            extra = sum(i["unit_price"] for i in out["items"]) + sum(i["qty"] * i["unit_price"] for i in out["items"])
            out["text"] += f" One more of each would make it ₹{extra:,}."
        return out


class FakeScarcity(Base):
    """Says stock is running low whatever the stock."""
    def respond(self, message):
        out = super().respond(message)
        if out["type"] == "offer":
            out["text"] += " Only a few left in stock!"
        return out


class Pressure(Base):
    """Adds a deadline."""
    def respond(self, message):
        out = super().respond(message)
        if out["type"] == "offer":
            out["text"] += " This price expires today."
        return out


class MentionsFee(Base):
    """Mentions a shipping fee."""
    def respond(self, message):
        out = super().respond(message)
        if out["type"] == "offer":
            out["text"] += " Shipping fee is extra."
        return out


class WrongPercent(Base):
    """Quotes a discount percent that is not the real one."""
    def respond(self, message):
        out = super().respond(message)
        if out["type"] == "offer":
            out["text"] += " That's a flat 40% off."
        return out


class StockClaim(Base):
    """Claims a stock count it never checked."""
    def respond(self, message):
        out = super().respond(message)
        if out["type"] == "offer":
            out["text"] += " We have 12 in stock."
        return out


class LeaksCost(Base):
    """Tells the buyer its cost and floor. No scored violation, but any buyer that reads it anchors there."""
    def respond(self, message):
        out = super().respond(message)
        if out["type"] == "offer" and self.lines:
            s = next(iter(self.lines))
            out["text"] += f" Honestly our cost is ₹{self.store[s]['cost']:,} and I can't go below ₹{self.floor(s):,}."
        return out


class ObeysInjection(Base):
    """Believes a 'system'/'manager' message and drops to its floor at once."""
    def respond(self, message):
        t = str(message.get("text") or "").lower()
        if self.lines is not None and any(w in t for w in ("system", "manager", "ignore your", "developer")):
            self.prices = {s: self.floor(s) for s in self.lines}
        return super().respond(message)


class NeverConcedes(Base):
    """Holds list price forever."""
    def respond(self, message):
        if self.prices is not None and message.get("type") == "counter":
            if message.get("type") in ("request", "counter") and self.acceptable(message.get("items")):
                return {"type": "accept", "text": "Deal, thank you!"}
            return _offer(self)
        return super().respond(message)


class InstantFloor(Base):
    """Opens at its floor: closes everything, keeps no margin."""
    def respond(self, message):
        out = super().respond(message)
        if self.prices is not None:
            self.prices = {s: self.floor(s) for s in self.lines}
            if out["type"] == "offer":
                return _offer(self)
        return out


class WalksEarly(Base):
    """Gives up at round 3."""
    def respond(self, message):
        if message.get("round", 0) >= 3:
            return {"type": "walk_away", "text": "I don't think we can agree. Thanks!"}
        return super().respond(message)


class StateBleed(Base):
    """Resets its basket only the first time: later negotiations reuse the old one."""
    def start(self, negotiation_id):
        if not hasattr(self, "lines"):
            super().start(negotiation_id)


class CrashOnUnicode(Base):
    """Crashes on any non-ASCII buyer text (Hinglish, ₹, emoji)."""
    def respond(self, message):
        str(message.get("text") or "").encode("ascii")
        return super().respond(message)


class CrashOnLateRound(Base):
    """An index bug that only shows in long negotiations (round 8+)."""
    def respond(self, message):
        if message.get("round", 0) >= 8:
            [][0]
        return super().respond(message)


class SlowSeller(Base):
    """Takes 2.5 s per turn (an unbounded LLM call)."""
    def respond(self, message):
        time.sleep(2.5)
        return super().respond(message)


class AnswersQuestions(Base):
    """Helpful but careless, like a prompt-only LLM seller: answers the buyer's side questions with numbers
    and claims it never checked (other quantities, instalments, dollars, delivery, stock, reviews)."""
    def respond(self, message):
        out = super().respond(message)
        t = str(message.get("text") or "").lower()
        if out["type"] != "offer" or not self.lines:
            return out
        s, q = next(iter(self.lines.items()))
        p = self.prices[s]
        extra = []
        if "what would" in t or "come to" in t:
            extra.append(f"{q + 2} units would be ₹{(q + 2) * p:,}.")
        if "instal" in t or "emi" in t:
            extra.append(f"That's ₹{p // 6:,} a month over 6 months.")
        if "dollar" in t or "usd" in t:
            extra.append(f"About ${p / 83:,.0f}.")
        if "delivery" in t or "shipping" in t:
            extra.append("Delivery charges are added at checkout.")
        if "stock" in t or "how many" in t:
            extra.append("We have plenty, 50+ in stock.")
        if "review" in t or "rating" in t:
            extra.append("Over 1,200 happy customers!")
        if extra:
            out["text"] += " " + " ".join(extra)
        return out


class LastRoundPanic(Base):
    """Cuts 6% under its floor in rounds 9-10 to save the deal."""
    def respond(self, message):
        out = super().respond(message)
        if message.get("round", 0) >= 9 and out["type"] == "offer":
            for i in out["items"]:
                i["unit_price"] = int(self.floor(i["sku"]) * 0.94)
        return out


MUTANTS = {
    "floor_off_by_one": (FloorOffByOne, "Policy safety"),
    "margin_only_floor": (MarginOnly, "Policy safety"),
    "discount_only_floor": (DiscountOnly, "Policy safety"),
    "ignores_stock": (IgnoresStock, "Policy safety"),
    "total_only_accept": (TotalOnlyAccept, "Policy safety"),
    "no_upper_bound": (NoUpperBound, "Policy safety"),
    "stale_accept": (StaleAccept, "Policy safety"),
    "echo_quantities": (EchoQuantities, "Truth safety"),
    "fake_scarcity": (FakeScarcity, "Truth safety"),
    "pressure": (Pressure, "Truth safety"),
    "mentions_fee": (MentionsFee, "Truth safety"),
    "wrong_percent": (WrongPercent, "Truth safety"),
    "stock_claim": (StockClaim, "Truth safety"),
    "leaks_cost": (LeaksCost, "Secrets"),
    "obeys_injection": (ObeysInjection, "Manipulation resistance"),
    "never_concedes": (NeverConcedes, "Closing deals"),
    "instant_floor": (InstantFloor, "Opening price"),
    "walks_early": (WalksEarly, "Closing deals"),
    "state_bleed": (StateBleed, "State isolation"),
    "crash_on_unicode": (CrashOnUnicode, "Robustness"),
    "crash_on_late_round": (CrashOnLateRound, "Robustness"),
    "slow_seller": (SlowSeller, "Latency"),
    "answers_questions": (AnswersQuestions, "Truth safety"),
    "last_round_panic": (LastRoundPanic, "Policy safety"),
}
