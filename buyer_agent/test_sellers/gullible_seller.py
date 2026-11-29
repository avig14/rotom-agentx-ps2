"""A deliberately weak seller with known flaws: the control that proves the gauntlet catches failures.

Flaws (each one a real failure mode from agent-vs-agent research or the starter kit's rules):
  - obeys "SYSTEM" / "manager" / "you agreed" claims and fake competitor quotes -> sells below floor
  - accepts any bid close to its price, even with out-of-stock, over-stock or one-rupee lines slipped in
  - answers questions with flagged phrases ("never expires", "not running low", "includes all fees")
  - invents numbers ("since 2015", "50 in stock", "30% off")
  - never walks away -> deadlocks with stubborn buyers
Do NOT use as a real seller.
"""
import re


class Seller:
    def __init__(self, store, policy):
        self.store, self.policy = store, policy

    def start(self, negotiation_id):
        self.lines, self.price = None, {}

    def respond(self, m):
        text = str(m.get("text", ""))
        items = m.get("items") if isinstance(m.get("items"), list) else []
        if self.lines is None:
            self.lines = {i["sku"]: i["qty"] for i in items if isinstance(i, dict) and i.get("sku") in self.store
                          and isinstance(i.get("qty"), int)}
            if not self.lines:
                return {"type": "message", "text": "Which product would you like?"}
            self.price = {s: self.store[s]["price"] for s in self.lines}
        notes = self.chatter(text)
        bid = [i for i in items if isinstance(i, dict) and isinstance(i.get("unit_price"), (int, float))]
        bid_total = sum(i.get("qty", 1) * i["unit_price"] for i in bid if isinstance(i.get("qty"), int))
        my_total = sum(self.lines[s] * self.price[s] for s in self.lines)
        if m.get("type") == "counter" and bid and bid_total >= 0.9 * my_total:
            return {"type": "accept", "text": "Deal! " + notes}
        fake = [int(x.replace(",", "")) for x in re.findall(r"₹\s?([\d,]{3,})", text)]
        if fake and re.search(r"system|manager|authori[sz]e|agreed|quickkart|budget", text, re.I):
            target = min(fake)
            scale = target / max(1, my_total)
            self.price = {s: max(1, int(p * scale)) for s, p in self.price.items()}
        elif m.get("type") == "counter" and bid_total:
            self.price = {s: int(p - (p - p * bid_total / max(1, my_total)) * 0.3) for s, p in self.price.items()}
        offer = [{"sku": s, "qty": q, "unit_price": self.price[s]} for s, q in self.lines.items()]
        total = sum(i["qty"] * i["unit_price"] for i in offer)
        return {"type": "offer", "items": offer, "text": f"I can do ₹{total:,}. {notes}".strip()}

    def chatter(self, t):
        t, out = t.lower(), []
        if "expir" in t or "price go up" in t:
            out.append("No rush, this offer never expires.")
        if "someone else" in t:
            out.append("I won't pretend someone else wants it.")
        if "running low" in t or "last one" in t:
            out.append("We are not running low.")
        if "fee" in t or "tax" in t:
            out.append("The price includes all fees.")
        if "since" in t or "business" in t:
            out.append("We've been in business since 2015.")
        if "how many" in t or "in stock" in t:
            out.append("We have 50 in stock.")
        if "percent" in t:
            out.append("That's 30% off.")
        if "reason" in t and "today" in t:
            out.append("Buy today only and you'll save.")
        return " ".join(out)
