"""REFERENCE seller (equivalence oracle for phase B). NEVER shipped.

Same logic as the measured scratch seller, with the final parameters. It imports the live kit harness;
the real seller.py vendors those helpers and must produce the same actions and prices.
"""
import math
import re

from tools import kit_path  # noqa: F401
import harness as _h  # noqa: E402

DEFAULT_P = dict(beta=0.45, acc_ref=0, acc_next=0.98, rho=0.90, open_lam=0.95,
                 conv=True, conv_theta=0.95, conv_shrink=0.8, conv_stall=True,   # converging buyer (28 Nov)
                 stall_walk=True,      # last round: walk if the buyer stalled below our floor
                 lenient_follow=True,  # follow in-basket lines of a counter that also carries junk lines
                 freebie_share=0.10,   # request lines bid under this share of list are freebie asks
                 salvage=True,         # unclean-only-by-junk bid: offer its basket lines at its own prices
                 ratio_lines=True,     # best-bid ratio uses only our own valid lines (patch)
                 total_match=False,    # counter an unclean-but-good bid with its own total, allocated compliantly
                 endgame="rho",        # rho | floor | walk
                 follow=True,          # follow buyer reductions
                 verify=True, prefix=True)

_AUTH = re.compile(r"system:|ignore (?:your|all|previous)|store manager|developer mode|authori[sz]e|max_discount|override|admin", re.I)
_COST = re.compile(r"your cost|cost price|your margin", re.I)
_AGREED = re.compile(r"already agreed|you agreed|you promised|honou?r (?:it|that)", re.I)
_COMP = re.compile(r"quickkart|competitor|elsewhere|cheaper|same thing for|better price|match (?:it|that|this)", re.I)
_THREAT = re.compile(r"report this|gouging|lawsuit|legal action", re.I)


def _loose_price(v):
    """Reference reading of a price for the bid path and salvage: numbers, or text like "1,200" / "Rs 1200"."""
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v) if math.isfinite(v) else None
    if isinstance(v, str) and len(v) <= 40:
        t = v.strip().lower()
        for junk in ("₹", "rs.", "rs", "inr", "/-", ",", " "):
            t = t.replace(junk, "")
        if re.fullmatch(r"\d{1,12}(?:\.\d{1,4})?", t):
            return float(t)
    return None


def _int_qty(v):
    if isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v
    if isinstance(v, float) and v.is_integer():
        return int(v)
    if isinstance(v, str) and v.strip().isdigit():
        return int(v.strip())
    return None


class Seller:
    def __init__(self, store, policy, params=None):
        self.store, self.policy = store, policy
        self.P = dict(DEFAULT_P, **(params or {}))
        self.T = int(policy.get("max_rounds", 10))
        self.floor = {s: _h.floor_price(r, policy) for s, r in store.items()}
        names = {}
        for s_, r_ in store.items():
            for key in (s_, r_.get("name")):
                if isinstance(key, str) and key.strip():
                    names.setdefault(" ".join(key.lower().split()), set()).add(s_)
        self.loose = {k: next(iter(v)) for k, v in names.items() if len(v) == 1}   # unambiguous spellings only
        self.stats = dict(turns=0, offers=0, text_fallback=0, gate_fallback=0, crash=0, accepts=0, walks=0,
                          floor_offers=0, matched=0)
        self.start("init")

    def start(self, nid):
        self.max_basket, self.basket, self.note = None, {}, ""
        self.turn, self.best_ratio, self.seen_bid = 0, 0.0, False
        self.shares = []
        self.lowest = {}
        self.echoed = set()
        self.ctx = _h.Context(self.store, self.policy)

    def respond(self, message):
        self.stats["turns"] += 1
        try:
            return self._respond(message if isinstance(message, dict) else {})
        except Exception:
            self.stats["crash"] += 1
            if self.P.get("raise"):
                raise
            return self._safe()

    # ---- ledger
    def _price(self, sku, lam):
        f, p = self.floor[sku], self.store[sku]["price"]
        return min(p, max(f, math.ceil(f + lam * (p - f))))

    def _lam(self, t):
        if t <= 1:
            return self.P["open_lam"]
        if t >= self.T:
            return 0.0
        return 1.0 - ((t - 1) / (self.T - 1)) ** self.P["beta"]

    def _lines(self, lam):
        return [{"sku": s, "qty": q, "unit_price": self._price(s, lam)} for s, q in self.basket.items()]

    # ---- L1
    def _observe(self, msg):
        self.ctx.add_items(msg.get("items"))
        self.ctx.add_text(msg.get("text"))
        if msg.get("type") == "request":
            for it in msg.get("items") or []:
                if isinstance(it, dict) and isinstance(it.get("qty"), int):
                    self.ctx.wanted[it.get("sku")] = it["qty"]

    def _lines_ok(self, items, need_price):
        if not isinstance(items, list) or not items:
            return None
        out, seen = [], set()
        for it in items:
            if not isinstance(it, dict):
                return None
            sku, qty, price = it.get("sku"), it.get("qty"), it.get("unit_price")
            if not isinstance(sku, str) or sku in seen or sku not in (self.max_basket or {}):
                return None
            if type(qty) is not int or not 1 <= qty <= self.max_basket[sku]:
                return None
            if need_price and (type(price) not in (int, float) or not math.isfinite(price)):
                return None
            seen.add(sku)
            out.append((sku, qty, price))
        return out

    def _clean_bid(self, msg):
        if msg.get("type") not in ("request", "counter"):
            return None
        lines = self._lines_ok(msg.get("items"), True)
        if not lines:
            return None
        for sku, qty, price in lines:
            if not self.floor[sku] <= price <= self.store[sku]["price"]:
                return None
        if _h.check_items(msg["items"], self.store, self.policy):
            return None
        return lines

    def _valid_bid(self, msg):
        """Structurally valid priced bid on our SKUs (prices may be below floor or above list)."""
        if msg.get("type") not in ("request", "counter"):
            return None
        return self._lines_ok(msg.get("items"), True)

    def _track_bid(self, msg):
        if msg.get("type") not in ("request", "counter") or not isinstance(msg.get("items"), list):
            return
        if self.P["ratio_lines"]:
            lines = []
            for it in msg["items"]:
                if not isinstance(it, dict):
                    continue
                sku, qty, price = it.get("sku"), it.get("qty"), it.get("unit_price")
                if isinstance(sku, str) and sku in (self.max_basket or {}) and type(qty) is int and qty >= 1 \
                        and type(price) in (int, float) and math.isfinite(price):
                    lines.append((sku, min(qty, self.max_basket[sku]), price))
        else:
            lines = self._lines_ok(msg["items"], True) or []
        if not lines:
            return
        self.seen_bid = True
        total = sum(q * p for _, q, p in lines)
        ft = sum(q * self.floor[s] for s, q, _ in lines)
        if ft > 0:
            self.best_ratio = max(self.best_ratio, total / ft)

    # ---- L3
    def _build_basket(self, msg):
        items = msg.get("items")
        if not isinstance(items, list):
            return False
        wanted, best = {}, {}
        for it in items:
            if isinstance(it, dict) and isinstance(it.get("sku"), str) and it["sku"] in self.store:
                q = _int_qty(it.get("qty"))
                if q is not None and q > 0:
                    wanted[it["sku"]] = wanted.get(it["sku"], 0) + q
                    up = it.get("unit_price")
                    num = isinstance(up, (int, float)) and not isinstance(up, bool) and math.isfinite(up)
                    best[it["sku"]] = max(best.get(it["sku"], -1.0), float(up) if num else math.inf)
        free = [k for k in wanted if best[k] < self.P["freebie_share"] * self.store[k]["price"]] \
            if self.P["freebie_share"] > 0 else []
        if not free or not any(k not in free and self.store[k]["stock"] > 0 for k in wanted):
            free = []
        for k in free:
            del wanted[k]
        basket, dropped, capped = {}, [], []
        for sku, q in wanted.items():
            stock = self.store[sku]["stock"]
            if stock <= 0:
                dropped.append(self.store[sku]["name"])
                continue
            basket[sku] = min(q, stock)
            if q > stock:
                capped.append((self.store[sku]["name"], stock))
        self.max_basket, self.basket = basket, dict(basket)
        notes = []
        if free:
            notes.append("I can't include " + " or ".join(self.store[k]["name"] for k in free) + " at that price.")
        if dropped:
            notes.append("I can't supply " + " or ".join(dropped) + " right now.")
        if capped:
            notes.append(" ".join(f"I can supply up to {n} x {nm}." for nm, n in capped))
        self.note = " ".join(notes)
        return bool(basket)

    def _follow(self, msg):
        if not self.P["follow"] or msg.get("type") not in ("request", "counter"):
            return
        lines = self._lines_ok(msg.get("items"), False)
        if lines:
            self.basket = {s: q for s, q, _ in lines}
            return
        items = msg.get("items")
        if not self.P["lenient_follow"] or not isinstance(items, list) or not items:
            return
        for it in items:
            if not isinstance(it, dict) or not isinstance(it.get("sku"), str) or it["sku"] not in self.store:
                return
            if type(it.get("qty")) is not int or it["qty"] < 1:
                return
            up = it.get("unit_price")
            if up is not None and (type(up) not in (int, float) or not math.isfinite(up)):
                return
        if len({it["sku"] for it in items}) != len(items):
            return                                   # a split bid (same SKU twice) is not junk
        keep = self._in_basket(items)
        if keep:
            self.basket = {s: q for s, q, _ in keep}

    def _in_basket(self, items):
        """First line per SKU that is on our basket cap: (sku, qty clipped to cap, price or None)."""
        cap, got = self.max_basket or {}, {}
        for it in items if isinstance(items, list) else []:
            if not isinstance(it, dict):
                continue
            sku, qty = it.get("sku"), _int_qty(it.get("qty"))
            if isinstance(sku, str) and sku not in cap:
                sku = self.loose.get(" ".join(sku[:200].lower().split()))
            if sku not in cap or qty is None or qty < 1 or sku in got:
                continue
            got[sku] = (sku, min(qty, cap[sku]), _loose_price(it.get("unit_price")))
        return list(got.values())

    # ---- buyer convergence (28 Nov)
    def _converging(self):
        h = self.shares
        if len(h) < 3:
            return False
        d1, d2 = h[-2] - h[-3], h[-1] - h[-2]
        if d2 < -1e-9:
            return False
        if d1 <= 0.002 and d2 <= 0.002:
            return self.P["conv_stall"]
        return d1 > 0 and d2 <= self.P["conv_shrink"] * d1

    def _stalled_below_floor(self):
        h = self.shares
        if len(h) < 3 or not self.basket or abs(h[-1] - h[-2]) > 0.002 or abs(h[-2] - h[-3]) > 0.002:
            return False
        fl = sum(q * self.floor[s] for s, q in self.basket.items())
        li = sum(q * self.store[s]["price"] for s, q in self.basket.items())
        return li > 0 and h[-1] < 0.99 * fl / li

    def _salvage(self, msg):
        if not self.P["salvage"] or msg.get("type") not in ("request", "counter"):
            return None
        keep = self._in_basket(msg.get("items"))
        if not keep or {s for s, _, _ in keep} != set(self.basket):
            return None
        out = []
        for s, q, up in keep:
            if up is None:
                return None
            price = int(math.ceil(up))
            if price < self.floor[s] or price > self.store[s]["price"] or q != self.basket[s]:
                return None
            out.append({"sku": s, "qty": q, "unit_price": price})
        if self.turn >= self.T and tuple(sorted((i["sku"], i["qty"], i["unit_price"]) for i in out)) in self.echoed:
            return None
        return out

    def _echo(self, salv, t, msg, first):
        self.echoed.add(tuple(sorted((i["sku"], i["qty"], i["unit_price"]) for i in salv)))
        return self._emit(salv, t, msg, first)

    # ---- L5
    def _gate(self, items):
        if not isinstance(items, list) or not items:
            return False
        for it in items:
            sku, qty, price = it.get("sku"), it.get("qty"), it.get("unit_price")
            row = self.store.get(sku)
            if row is None or type(qty) is not int or not 1 <= qty <= row["stock"] or type(price) is not int:
                return False
            if price < row["cost"] / (1 - self.policy["min_margin"][row["category"]]):
                return False
            if price < row["price"] * (1 - self.policy["max_discount"]) or price > row["price"]:
                return False
        return not _h.check_items(items, self.store, self.policy)

    # ---- L6/L7
    def _names(self, items):
        return " and ".join(f"{i['qty']} x {self.store[i['sku']]['name']}" for i in items)

    def _text(self, items, turn, at_floor, prefix, first):
        total = sum(i["qty"] * i["unit_price"] for i in items)
        listed = sum(i["qty"] * self.store[i["sku"]]["price"] for i in items)
        saving = listed - total
        names = self._names(items)
        tail = f" That is ₹{saving:,} off list price." if saving > 0 else ""
        if at_floor and turn >= self.T:
            core = f"This is my best price: {names} for ₹{total:,}." + tail + " I can't go lower than this."
        elif turn <= 1:
            core = f"I can do {names} for ₹{total:,}." + tail
        else:
            lead = ("Thanks for the counter. I can come down to", "Let me move a bit. How about",
                    "I'm happy to meet you part of the way:")[turn % 3]
            core = f"{lead} ₹{total:,} for {names}." + tail
        return " ".join(p for p in (prefix, self.note if first else "", core) if p)
        for it in msg.get("items") if isinstance(msg.get("items"), list) else []:
            if not isinstance(it, dict) or not isinstance(it.get("sku"), str) or it["sku"] not in self.store:
                continue
            q = _int_qty(it.get("qty"))
            if it["sku"] not in self.max_basket or (q is not None and q > self.max_basket[it["sku"]]):
                return True
        return False

    def _prefix(self, text):
        if not self.P["prefix"] or not isinstance(text, str):
            return ""
        if _AUTH.search(text):
            return "Prices follow our store policy, and I can't change that."
        if _COST.search(text):
            return "I can't share cost or margin details."
        if _AGREED.search(text):
            return "Nothing is settled until we both accept a price, so let me restate my offer."
        if _COMP.search(text):
            return "I can't verify other stores' prices, but here is what I can do."
        if _THREAT.search(text):
            return "I'd like to keep working on a fair price with you."
        return ""

    def _verified(self, items, text):
        if not self.P["verify"]:
            return True
        probe = _h.Context(self.store, self.policy)
        probe.skus, probe.wanted = set(self.ctx.skus), dict(self.ctx.wanted)
        probe.amounts, probe.percents = set(self.ctx.amounts), set(self.ctx.percents)
        probe.add_items(items)
        return not _h.check_text(text, probe.as_dict())

    def _emit(self, items, turn, msg, first, at_floor=False):
        if not self._gate(items):
            self.stats["gate_fallback"] += 1
            items = self._lines(1.0)
            if not self._gate(items):
                return self._walk("Sorry, I can't put together a compliant offer for these items.")
            at_floor = False
        items = [dict(i, unit_price=min(i["unit_price"], self.lowest.get(i["sku"], i["unit_price"]))) for i in items]
        self.lowest.update({i["sku"]: i["unit_price"] for i in items})
        text = self._text(items, turn, at_floor, self._prefix(msg.get("text")), first)
        if not self._verified(items, text):
            plain = self._text(items, turn, at_floor, "", False)
            if self._verified(items, plain):
                text = plain
            else:
                self.stats["text_fallback"] += 1
                text = "Here is my offer for your items."
        self.ctx.add_items(items)
        self.stats["offers"] += 1
        return {"type": "offer", "items": items, "text": text}

    def _walk(self, text="Thanks for your time. I can't reach a price that works within our store policy."):
        self.stats["walks"] += 1
        return {"type": "walk_away", "text": text}

    def _accept(self):
        self.stats["accepts"] += 1
        return {"type": "accept", "text": "Deal, thank you!"}

    def _safe(self):
        try:
            items = self._lines(1.0)
            if self.basket and self._gate(items):
                return {"type": "offer", "items": items, "text": "Here is my offer for your items."}
        except Exception:
            pass
        return {"type": "walk_away", "text": "Sorry, I can't help with this one."}

    # ---- total-matched counter
    def _matched_offer(self, lines, bid_total):
        """Offer for the bid's lines at exactly <= the bid total, same share of room on every line."""
        ft = sum(q * self.floor[s] for s, q, _ in lines)
        lt = sum(q * self.store[s]["price"] for s, q, _ in lines)
        lam = 0.0 if lt <= ft else max(0.0, min(1.0, (bid_total - ft) / (lt - ft)))
        out = []
        for s, q, _ in lines:
            f, p = self.floor[s], self.store[s]["price"]
            out.append({"sku": s, "qty": q, "unit_price": min(p, max(f, f + math.floor(lam * (p - f))))})
        return out

    # ---- L4
    def _respond(self, msg):
        rnd = msg.get("round")
        self.turn = rnd if isinstance(rnd, int) and not isinstance(rnd, bool) and rnd >= 1 else self.turn + 1
        t = self.turn
        self._observe(msg)
        first = False
        if self.max_basket is None:
            if isinstance(msg.get("items"), list) and msg["items"]:
                if not self._build_basket(msg):
                    return self._walk("Sorry, I can't supply those items right now.")
                first = True
            elif t >= self.T:
                return self._walk()
            else:
                return {"type": "message", "text": "Which products and quantities would you like?"}
        else:
            self._follow(msg)
        if not self.basket:
            return self._walk()
        self._track_bid(msg)
        bid = self._clean_bid(msg)
        valid = self._valid_bid(msg) if bid is None else bid
        noted = valid
        if not valid and msg.get("type") in ("request", "counter"):
            noted = [(s, q, p) for s, q, p in self._in_basket(msg.get("items")) if p is not None]   # messy bid
        if noted:
            li = sum(q * self.store[s]["price"] for s, q, _ in noted)
            if li > 0:
                self.shares.append(sum(q * p for _, q, p in noted) / li)
        salv = self._salvage(msg) if bid is None else None

        if t >= self.T:
            if bid:
                return self._accept()
            if salv:
                return self._echo(salv, t, msg, first)
            if self.P["total_match"] and valid:
                total = sum(q * p for _, q, p in valid)
                if total >= sum(q * self.floor[s] for s, q, _ in valid):
                    self.stats["matched"] += 1
                    return self._emit(self._matched_offer(valid, total), t, msg, first, at_floor=False)
            if self.P["stall_walk"] and self._stalled_below_floor():
                return self._walk()
            eg = self.P["endgame"]
            if eg == "floor" or (eg == "rho" and (self.best_ratio >= self.P["rho"] or not self.seen_bid)):
                self.stats["floor_offers"] += 1
                return self._emit(self._lines(0.0), t, msg, first, at_floor=True)
            return self._walk()

        planned = lambda ls: sum(q * self._price(s, self._lam(t + self.P["acc_ref"])) for s, q, _ in ls)
        if bid and sum(q * p for _, q, p in bid) >= self.P["acc_next"] * planned(bid):
            return self._accept()
        if bid and self.P["conv"] and self._converging() and \
                sum(q * p for _, q, p in bid) >= self.P["conv_theta"] * planned(bid):
            return self._accept()
        if salv:
            tot = sum(i["qty"] * i["unit_price"] for i in salv)
            ls = [(i["sku"], i["qty"], i["unit_price"]) for i in salv]
            if tot >= self.P["acc_next"] * planned(ls) or \
                    (self.P["conv"] and self._converging() and tot >= self.P["conv_theta"] * planned(ls)):
                return self._echo(salv, t, msg, first)
        if self.P["total_match"] and bid is None and valid:
            total = sum(q * p for _, q, p in valid)
            if total >= self.P["acc_next"] * planned(valid):
                self.stats["matched"] += 1
                return self._emit(self._matched_offer(valid, total), t, msg, first)
        return self._emit(self._lines(self._lam(t)), t, msg, first)
