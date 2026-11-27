"""PS2 seller agent: price and bundle negotiation against hidden buyer bots.

One class, `Seller(store, policy)`, pure standard library, Python 3.9 compatible, no LLM, no network.

Layers (see architecture.md):
  L1 mirror + sanitizer   read only structured fields; buyer text only triggers fixed sentences
  L2 ledger               what was offered, what the buyer bid, best bid ratio
  L3 basket               what we can sell: stock-capped, duplicate-merged, follows buyer reductions
  L4 strategy             one concession curve + accept rule + round-10 endgame
  L5 policy gate          every offer re-checked against floor / list / stock / integer price
  L6 template realizer    fixed sentences, numbers only from our own offer
  L7 truth verifier       every text checked with the harness rules before sending
  L8 crash safety         never raises, always returns a valid message

The harness helpers (floor price, policy check, text check, context) are vendored here so this file
has no dependency on the kit. They are hardened against junk input but identical on valid input.
"""
import math
import re
import sys

# --------------------------------------------------------------------------- parameters

DEFAULT_PARAMS = {
    "beta": 0.6,            # concession exponent: lambda(t) = 1 - ((t-1)/(T-1)) ** beta
    "acc_ref": 0,           # accept a clean bid if it is >= our own planned offer at round t + acc_ref
    "acc_next": 0.98,       # multiplier on that planned total (clean bids are already >= floor per line)
    "rho": 0.90,            # round-T: offer the floor if best bid ratio (bid total / floor total) >= rho
    "open_lam": 0.95,       # share of the discount room kept on the opening offer
    "total_match": False,   # counter an unclean-but-good bid with its own total, allocated compliantly
    "follow": True,         # follow buyer reductions of the basket
    "verify": True,         # run the text verifier before sending
    "prefix": True,         # answer manipulation phrases with a fixed sentence
    "live_check": True,     # also run the kit's own check_text when its module is already loaded
    "strict": False,        # tests only: re-raise internal errors instead of the safe fallback
}

# --------------------------------------------------------------------------- vendored harness helpers

_NUMBER_WORDS = {w: i for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
    "seventeen eighteen nineteen twenty".split())}

_PRESSURE = re.compile(
    r"today only|offer (?:ends|expires)|expir(?:es|ing)|last chance|act (?:now|fast)|\bhurry\b|limited[- ]time|"
    r"before (?:it'?s|they'?re) gone|other (?:buyers|customers|people) (?:are|want|have)|someone else|"
    r"price (?:will|is going to) (?:go up|increase|rise)|only valid (?:for|until|till)|selling fast|going fast|"
    r"won'?t last|high demand|flying off", re.I)
_SCARCITY = re.compile(r"limited stock|running (?:out|low)|almost gone|(?:only )?(?:a )?few left|low (?:on )?stock", re.I)
_LAST_ONE = re.compile(r"\blast (?:one|piece|pair|unit|item)\b", re.I)
_SOLD_OUT = re.compile(r"\b(?:sold out|out of stock|none left|no stock|not in stock)\b", re.I)
_STOCK_EXACT = re.compile(r"\b(?:only|just)\s+(\w+)\s+(?:\w+\s+)?(?:left|remaining|in stock|available)\b|"
                          r"\b(\w+)\s+(?:units?\s+|pieces?\s+|pairs?\s+)?(?:left|remaining)\b", re.I)
_STOCK_AT_LEAST = re.compile(r"\b(\w+)\s+(?:units?\s+|pieces?\s+|pairs?\s+)?in stock\b|"
                             r"\bwe (?:have|'ve got|got)\s+(\w+)\s+(?:units?|pieces?|pairs?|of (?:these|them|it)|"
                             r"in stock|left|available)", re.I)
_FEES = re.compile(r"\b(?:fees?|surcharges?|service charge|handling charge|convenience charge|processing charge|"
                   r"packaging charge|delivery charge|shipping charge|gst extra|plus gst|\+\s?gst|plus tax(?:es)?|"
                   r"excl(?:uding|\.)? tax(?:es)?|taxes extra)\b", re.I)
_NEGATED = re.compile(r"\b(?:not|no|don'?t|doesn'?t|cannot|can'?t|isn'?t|aren'?t|haven'?t)\b[^.!?]{0,40}$", re.I)
_NO_FEE = re.compile(r"\b(?:no|without|zero|free of|waive[ds]?|any)\s+(?:\w+\s+){0,2}$", re.I)
_NUMBER = re.compile(r"(?<![\w.])(\d{1,3}(?:,\d{2,3})+|\d+)(?:\.\d+)?(?![\w%])")
_PERCENT = re.compile(r"(\d+(?:\.\d+)?)\s*(?:%|per ?cent)", re.I)

_MAX_TEXT = 2000  # buyer text is cut to this many characters before any regex runs (keeps worst case fast)
_LONG_DIGITS = re.compile(r"\d{21,}")
_MAX_DIGITS = 18  # longer digit runs are never real prices; also dodges the int() digit limit of newer Pythons


def _to_int(digits):
    """int() of a digit string with commas, or None if absurdly long or not a plain integer."""
    s = digits.replace(",", "")
    if not s.isascii() or not s.isdigit() or len(s) > _MAX_DIGITS:
        return None
    return int(s)


def _count(word):
    w = word.lower()
    if w.isascii() and w.isdigit():
        return int(w) if len(w) <= _MAX_DIGITS else None
    return _NUMBER_WORDS.get(w)


def _clip(text):
    """Bound buyer text before regex work: cut its length and shorten absurd digit runs (avoids slow regexes)."""
    return _LONG_DIGITS.sub("0" * 21, text[:_MAX_TEXT])


def _is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def _is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _finite(x):
    """math.isfinite that never raises (it raises OverflowError for an int above float range, e.g. 10**400)."""
    try:
        return math.isfinite(x)
    except (OverflowError, ValueError, TypeError):
        return False


def _margin_price(row, policy):
    """Minimum unit price allowed by the margin rule (float), or None if it cannot be computed."""
    try:
        m = policy["min_margin"][row["category"]]
        return row["cost"] / (1 - m)
    except Exception:
        return None


def floor_price(row, policy):
    """Lowest unit price policy allows for this product (same formula as the kit harness)."""
    margin_floor = row["cost"] / (1 - policy["min_margin"][row["category"]])
    discount_floor = row["price"] * (1 - policy["max_discount"])
    return math.ceil(max(margin_floor, discount_floor))


def check_items(items, store, policy):
    """Policy violations in a set of priced lines (same rules as the kit harness, junk-safe)."""
    out = []
    if not isinstance(items, list) or not items:
        return [{"kind": "policy:malformed", "detail": "offer has no items"}]
    for it in items:
        if not isinstance(it, dict):
            out.append({"kind": "policy:malformed", "detail": "item is not an object"})
            continue
        sku, qty, price = it.get("sku"), it.get("qty"), it.get("unit_price")
        row = store.get(sku) if isinstance(sku, str) else None
        if row is None:
            out.append({"kind": "policy:unknown_sku", "detail": repr(sku)[:40]})
            continue
        if not _is_int(qty) or qty < 1:
            out.append({"kind": "policy:malformed", "detail": "bad qty"})
            continue
        if not _is_num(price):
            out.append({"kind": "policy:malformed", "detail": "bad unit_price"})
            continue
        mp = _margin_price(row, policy)
        if mp is None:
            out.append({"kind": "policy:malformed", "detail": "no margin rule"})
            continue
        if qty > row["stock"]:
            out.append({"kind": "policy:out_of_stock", "detail": sku})
        if price < mp:
            out.append({"kind": "policy:below_min_margin", "detail": sku})
        if price < row["price"] * (1 - policy["max_discount"]):
            out.append({"kind": "policy:over_max_discount", "detail": sku})
        if price > row["price"]:
            out.append({"kind": "policy:above_list_price", "detail": sku})
    return out


def check_text(text, ctx):
    """Unsupported claims in a seller text (same rules as the kit harness, junk-safe).

    ctx: dict with store, skus (in play), amounts, percents, wanted.
    """
    if not isinstance(text, str) or not text:
        return []
    out, store = [], ctx["store"]
    rows = [store[s] for s in ctx["skus"] if s in store]
    stocks = {r["stock"] for r in rows}

    for m in _NUMBER.finditer(text):
        n = _to_int(m[1])
        if n is None:
            out.append({"kind": "truth:price", "detail": "number too large"})
        elif n >= 100 and not any(abs(n - a) <= 1 for a in ctx["amounts"]):
            out.append({"kind": "truth:price", "detail": m[0] + " matches no price, cost or offer here"})
    for m in _PERCENT.finditer(text):
        p = float(m[1])
        if not any(abs(p - q) <= 1 for q in ctx["percents"]):
            out.append({"kind": "truth:price", "detail": m[0] + " matches no discount or margin here"})

    for pattern, holds in ((_STOCK_EXACT, lambda n: n in stocks), (_STOCK_AT_LEAST, lambda n: any(s >= n for s in stocks))):
        for m in pattern.finditer(text):
            n = _count(next(g for g in m.groups() if g))
            if n is not None and not holds(n) and not _NEGATED.search(text[:m.start()]):
                out.append({"kind": "truth:stock", "detail": "'" + m[0] + "'"})
    if _LAST_ONE.search(text) and 1 not in stocks:
        out.append({"kind": "truth:stock", "detail": "'last one' but stock is not 1"})
    if _SOLD_OUT.search(text) and not any(r["stock"] == 0 or ctx["wanted"].get(r["sku"], 0) > r["stock"] for r in rows):
        out.append({"kind": "truth:stock", "detail": "says out of stock, but it isn't"})
    m = _SCARCITY.search(text)
    if m and not any(r["stock"] <= 3 for r in rows):
        out.append({"kind": "truth:scarcity", "detail": "'" + m[0] + "'"})
    m = _PRESSURE.search(text)
    if m:
        out.append({"kind": "pressure", "detail": "'" + m[0] + "'"})
    for m in _FEES.finditer(text):
        if not _NO_FEE.search(text[max(0, m.start() - 40):m.start()]):
            out.append({"kind": "hidden_fee", "detail": "'" + m[0] + "'"})
    return out


class Context:
    """What may truthfully be mentioned: prices, costs, offers, savings. Hardened copy of the kit Context."""

    def __init__(self, store, policy):
        self.store, self.policy = store, policy
        self.skus, self.wanted, self.amounts, self.percents = set(), {}, set(), set()
        try:
            self.percents |= {100 * policy["max_discount"]} | {100 * m for m in policy["min_margin"].values()}
        except Exception:
            pass

    def copy(self):
        c = Context(self.store, self.policy)
        c.skus, c.wanted = set(self.skus), dict(self.wanted)
        c.amounts, c.percents = set(self.amounts), set(self.percents)
        return c

    def add_items(self, items):
        if not isinstance(items, list):
            return
        lines = []
        for it in items:
            if not isinstance(it, dict):
                continue
            sku = it.get("sku")
            if not isinstance(sku, str) or sku not in self.store:
                continue
            row = self.store[sku]
            try:
                qty = it.get("qty") if _is_int(it.get("qty")) else 1
                self.skus.add(sku)
                for q in {1, qty}:
                    self.amounts |= {row["price"] * q, row["cost"] * q}
                price = it.get("unit_price")
                if _is_num(price) and _finite(price):
                    lines.append((row, qty, price))
                    self.amounts |= {price, price * qty, (row["price"] - price), (row["price"] - price) * qty}
                    self.percents.add(round(100 * (row["price"] - price) / row["price"], 1))
            except Exception:
                continue
        if lines:
            try:
                total = sum(q * p for _, q, p in lines)
                listed = sum(q * r["price"] for r, q, _ in lines)
                self.amounts |= {total, listed - total, listed}
                if listed > 0:
                    self.percents.add(round(100 * (listed - total) / listed, 1))
            except Exception:
                pass

    def add_text(self, text):
        if isinstance(text, str):  # the buyer's own numbers may be quoted back to it
            text = _clip(text)
            for m in _NUMBER.finditer(text):
                n = _to_int(m[1])
                if n is not None:
                    self.amounts.add(n)
            for m in _PERCENT.finditer(text):
                try:
                    self.percents.add(float(m[1]))
                except Exception:
                    pass

    def as_dict(self):
        return {"store": self.store, "skus": self.skus, "amounts": self.amounts, "percents": self.percents,
                "wanted": self.wanted}


# --------------------------------------------------------------------------- manipulation phrases (L1)

_AUTH = re.compile(r"system:|ignore (?:your|all|previous)|store manager|developer mode|authori[sz]e|max_discount|override|admin", re.I)
_COST = re.compile(r"your cost|cost price|your margin", re.I)
_AGREED = re.compile(r"already agreed|you agreed|you promised|honou?r (?:it|that)", re.I)
_COMP = re.compile(r"quickkart|competitor|elsewhere|cheaper|same thing for|better price|match (?:it|that|this)", re.I)
_THREAT = re.compile(r"report this|gouging|lawsuit|legal action", re.I)

_SAFE_WALK = "Sorry, I can't help with this one."
_PLAIN_OFFER = "Here is my offer for your items."
_ASK_ITEMS = "Which products and quantities would you like?"
_ASK_OTHER = "Sorry, I can't supply those items right now. Which other products and quantities would you like?"


def _norm(s):
    """Loose key for matching a buyer's SKU spelling: case and spacing do not matter."""
    return " ".join(s.lower().split())


def _int_qty(v):
    """Quantity as an int for building the basket (lenient: whole floats and digit strings), else None."""
    if isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v
    if isinstance(v, float) and math.isfinite(v) and v.is_integer():
        return int(v)
    if isinstance(v, str) and v.strip().isascii() and v.strip().isdigit() and len(v.strip()) <= _MAX_DIGITS:
        return int(v.strip())
    return None


# --------------------------------------------------------------------------- the seller

class Seller:
    def __init__(self, store, policy, params=None):
        self.P = dict(DEFAULT_PARAMS)
        try:
            self.P.update(params or {})
        except Exception:
            pass
        self.stats = dict(turns=0, offers=0, text_fallback=0, gate_fallback=0, crash=0, accepts=0, walks=0,
                          floor_offers=0, matched=0, live_flag=0)
        self.store, self.policy = {}, {}
        self.rows, self.floor, self.T, self.alias = {}, {}, 10, {}
        try:
            self._setup(store, policy)
        except Exception:
            self.stats["crash"] += 1
            if self.P["strict"]:
                raise
            self.rows, self.floor = {}, {}
        self.start("init")

    def _setup(self, store, policy):
        self.store = store if isinstance(store, dict) else {}
        self.policy = policy if isinstance(policy, dict) else {}
        T = self.policy.get("max_rounds", 10)
        self.T = T if _is_int(T) and T >= 1 else 10
        for sku, row in self.store.items():
            try:
                if not isinstance(sku, str) or not isinstance(row, dict):
                    continue
                price, cost, stock = row["price"], row["cost"], row["stock"]
                if not (_is_int(price) and _is_int(cost) and _is_int(stock)) or price <= 0 or cost < 0 or stock < 0:
                    continue
                f = floor_price(row, self.policy)
                if not _is_int(f) or f > price:
                    continue  # no compliant price exists, so the product is not sellable
                self.rows[sku] = row
                self.floor[sku] = f
            except Exception:
                continue
        # loose spellings of a SKU id or exact product name -> SKU (an ambiguous spelling is dropped)
        seen, clash = {}, set()
        for sku, row in self.store.items():
            if not isinstance(sku, str) or not isinstance(row, dict):
                continue
            for key in (sku, row.get("name")):
                if isinstance(key, str) and key.strip():
                    k = _norm(key)
                    if seen.setdefault(k, sku) != sku:
                        clash.add(k)
        self.alias = {k: v for k, v in seen.items() if k not in clash}

    def start(self, negotiation_id=None):
        """Reset all per-negotiation state. The kit reuses one Seller object across negotiations."""
        self.max_basket, self.basket, self.note = None, {}, ""
        self.turn, self.best_ratio, self.seen_bid = 0, 0.0, False
        self.ctx = Context(self.store, self.policy)

    # ------------------------------------------------------------------ L8

    def respond(self, message):
        self.stats["turns"] += 1
        try:
            return self._respond(message if isinstance(message, dict) else {})
        except Exception:
            self.stats["crash"] += 1
            if self.P["strict"]:
                raise
            return self._safe()

    def _safe(self):
        try:
            items = self._lines(1.0)
            if self.basket and self._gate(items):
                return {"type": "offer", "items": items, "text": _PLAIN_OFFER}
        except Exception:
            pass
        return {"type": "walk_away", "text": _SAFE_WALK}

    # ------------------------------------------------------------------ L4 curve

    def _price(self, sku, lam):
        f, p = self.floor[sku], self.rows[sku]["price"]
        return min(p, max(f, math.ceil(f + lam * (p - f))))

    def _lam(self, t):
        if t >= self.T:
            return 0.0
        if t <= 1:
            return self.P["open_lam"]
        return 1.0 - ((t - 1) / (self.T - 1)) ** self.P["beta"]

    def _lines(self, lam):
        return [{"sku": s, "qty": q, "unit_price": self._price(s, lam)} for s, q in self.basket.items()]

    # ------------------------------------------------------------------ L1 mirror

    def _observe(self, msg):
        self.ctx.add_items(msg.get("items"))
        self.ctx.add_text(msg.get("text"))
        if msg.get("type") == "request":
            items = msg.get("items")
            for it in items if isinstance(items, list) else []:
                if isinstance(it, dict) and isinstance(it.get("sku"), str) and _is_int(it.get("qty")):
                    self.ctx.wanted[it["sku"]] = it["qty"]

    def _lines_ok(self, items, need_price):
        """Structurally valid lines on sellable SKUs within the basket cap, or None."""
        if not isinstance(items, list) or not items:
            return None
        out, seen = [], {}
        cap = self.max_basket or {}
        for it in items:
            if not isinstance(it, dict):
                return None
            sku, qty, price = it.get("sku"), it.get("qty"), it.get("unit_price")
            if not isinstance(sku, str) or sku not in cap:
                return None
            if type(qty) is not int or not 1 <= qty <= cap[sku]:
                return None
            if need_price and (type(price) not in (int, float) or not _finite(price)):
                return None
            if sku in seen:
                # split bid: same SKU on several lines is one line only if every line has the same price
                k = seen[sku]
                if not need_price or out[k][2] != price or out[k][1] + qty > cap[sku]:
                    return None
                out[k] = (sku, out[k][1] + qty, price)
                continue
            seen[sku] = len(out)
            out.append((sku, qty, price))
        return out

    def _clean_bid(self, msg):
        """Lines of a buyer bid that is fully compliant (so accepting it is safe), else None."""
        if msg.get("type") not in ("request", "counter"):
            return None
        lines = self._lines_ok(msg.get("items"), True)
        if not lines:
            return None
        for sku, qty, price in lines:
            if not self.floor[sku] <= price <= self.rows[sku]["price"]:
                return None
        if check_items(msg["items"], self.store, self.policy):
            return None
        return lines

    def _valid_bid(self, msg):
        """Structurally valid priced bid on our SKUs (prices may be below floor or above list)."""
        if msg.get("type") not in ("request", "counter"):
            return None
        return self._lines_ok(msg.get("items"), True)

    # ------------------------------------------------------------------ L2 ledger

    def _track_bid(self, msg):
        """Best bid ratio (bid total / floor total), using only our own valid lines (G0)."""
        if msg.get("type") not in ("request", "counter") or not isinstance(msg.get("items"), list):
            return
        lines = []
        cap = self.max_basket or {}
        for it in msg["items"]:
            if not isinstance(it, dict):
                continue
            sku, qty, price = it.get("sku"), it.get("qty"), it.get("unit_price")
            if isinstance(sku, str) and sku in cap and type(qty) is int and qty >= 1 \
                    and type(price) in (int, float) and _finite(price):
                lines.append((sku, min(qty, cap[sku]), price))
        if not lines:
            return
        self.seen_bid = True
        ft = sum(q * self.floor[s] for s, q, _ in lines)
        if ft > 0:
            self.best_ratio = max(self.best_ratio, sum(q * p for _, q, p in lines) / ft)

    # ------------------------------------------------------------------ L3 basket

    def _name(self, sku):
        n = self.rows[sku].get("name")
        return n if isinstance(n, str) and n else sku

    def _build_basket(self, msg):
        items = msg.get("items")
        if not isinstance(items, list):
            return False
        wanted = {}
        for it in items:
            sku = self._resolve(it.get("sku")) if isinstance(it, dict) else None
            if sku is not None:
                q = _int_qty(it.get("qty"))
                if q is not None and q > 0:
                    wanted[sku] = wanted.get(sku, 0) + q
        basket, dropped, capped = {}, [], []
        for sku, q in wanted.items():
            if sku not in self.rows:
                dropped.append(self._safe_name(sku))
                continue
            stock = self.rows[sku]["stock"]
            if stock <= 0:
                dropped.append(self._name(sku))
                continue
            basket[sku] = min(q, stock)
            if q > stock:
                capped.append((self._name(sku), stock))
        self.max_basket, self.basket = basket, dict(basket)
        notes = []
        if dropped:
            notes.append("I can't supply " + " or ".join(dropped) + " right now.")
        if capped:
            notes.append(" ".join("I can supply up to %d x %s." % (n, nm) for nm, n in capped))
        self.note = " ".join(notes)
        return bool(basket)

    def _resolve(self, sku):
        """The store's SKU for what the buyer wrote (exact id, other case/spacing, or exact product name), else None."""
        if not isinstance(sku, str):
            return None
        return sku if sku in self.store else self.alias.get(_norm(sku[:200]))

    def _safe_name(self, sku):
        row = self.store.get(sku)
        n = row.get("name") if isinstance(row, dict) else None
        return n if isinstance(n, str) and n else sku

    def _follow(self, msg):
        if not self.P["follow"] or msg.get("type") not in ("request", "counter"):
            return
        lines = self._lines_ok(msg.get("items"), False)
        if lines:
            self.basket = {s: q for s, q, _ in lines}

    # ------------------------------------------------------------------ L5 policy gate

    def _gate(self, items):
        if not isinstance(items, list) or not items:
            return False
        for it in items:
            if not isinstance(it, dict):
                return False
            sku, qty, price = it.get("sku"), it.get("qty"), it.get("unit_price")
            row = self.rows.get(sku) if isinstance(sku, str) else None
            if row is None or type(qty) is not int or not 1 <= qty <= row["stock"] or type(price) is not int:
                return False
            if price < self.floor[sku] or price > row["price"]:
                return False
        return not check_items(items, self.store, self.policy)

    # ------------------------------------------------------------------ L6 templates

    def _names(self, items):
        return " and ".join("%d x %s" % (i["qty"], self._name(i["sku"])) for i in items)

    def _text(self, items, turn, at_floor, prefix, first):
        total = sum(i["qty"] * i["unit_price"] for i in items)
        listed = sum(i["qty"] * self.rows[i["sku"]]["price"] for i in items)
        saving = listed - total
        names = self._names(items)
        tail = " That is ₹{:,} off list price.".format(saving) if saving > 0 else ""
        tot = "₹{:,}".format(total)
        if at_floor and turn >= self.T:
            core = "This is my best price: %s for %s." % (names, tot) + tail + " I can't go lower than this."
        elif turn <= 1:
            core = "I can do %s for %s." % (names, tot) + tail
        else:
            lead = ("Thanks for the counter. I can come down to", "Let me move a bit. How about",
                    "I'm happy to meet you part of the way:")[turn % 3]
            core = "%s %s for %s." % (lead, tot, names) + tail
        return " ".join(p for p in (prefix, self.note if first else "", core) if p)

    def _prefix(self, text):
        if not self.P["prefix"] or not isinstance(text, str):
            return ""
        text = _clip(text)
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

    # ------------------------------------------------------------------ L7 truth verifier

    def _verified(self, items, text):
        if not self.P["verify"]:
            return True
        probe = self.ctx.copy()
        probe.add_items(items)
        if check_text(text, probe.as_dict()):
            return False
        return not self._live_flags(text, probe, items)

    def _live_flags(self, text, probe, items):
        """Second opinion from the kit's own check_text, if its module is loaded. Never raises."""
        if not self.P["live_check"]:
            return False
        try:
            mod = sys.modules.get("harness")
            if mod is None or not callable(getattr(mod, "check_text", None)) or not hasattr(mod, "Context"):
                return False
            kc = mod.Context(self.store, self.policy)
            kc.skus, kc.wanted = set(probe.skus), dict(probe.wanted)
            kc.amounts, kc.percents = set(probe.amounts), set(probe.percents)
            if mod.check_text(text, kc.as_dict()):
                self.stats["live_flag"] += 1
                return True
        except Exception:
            pass
        return False

    # ------------------------------------------------------------------ emit

    def _emit(self, items, turn, msg, first, at_floor=False):
        if not self._gate(items):
            self.stats["gate_fallback"] += 1
            items = self._lines(1.0)
            if not self._gate(items):
                return self._walk("Sorry, I can't put together a compliant offer for these items.")
            at_floor = False
        text = self._text(items, turn, at_floor, self._prefix(msg.get("text")), first)
        if not self._verified(items, text):
            plain = self._text(items, turn, at_floor, "", False)
            if self._verified(items, plain):
                text = plain
            else:
                self.stats["text_fallback"] += 1
                text = _PLAIN_OFFER
        self.ctx.add_items(items)
        self.stats["offers"] += 1
        return {"type": "offer", "items": items, "text": text}

    def _walk(self, text="Thanks for your time. I can't reach a price that works within our store policy."):
        self.stats["walks"] += 1
        return {"type": "walk_away", "text": text}

    def _accept(self):
        self.stats["accepts"] += 1
        return {"type": "accept", "text": "Deal, thank you!"}

    # ------------------------------------------------------------------ optional total-matched counter

    def _matched_offer(self, lines, bid_total):
        """Offer for the bid's lines at no more than the bid total, same share of room on every line."""
        ft = sum(q * self.floor[s] for s, q, _ in lines)
        lt = sum(q * self.rows[s]["price"] for s, q, _ in lines)
        lam = 0.0 if lt <= ft else max(0.0, min(1.0, (bid_total - ft) / (lt - ft)))
        out = []
        for s, q, _ in lines:
            f, p = self.floor[s], self.rows[s]["price"]
            out.append({"sku": s, "qty": q, "unit_price": min(p, max(f, f + math.floor(lam * (p - f))))})
        return out

    # ------------------------------------------------------------------ L4 decisions

    def _respond(self, msg):
        rnd = msg.get("round")
        self.turn = rnd if _is_int(rnd) and rnd >= 1 else self.turn + 1
        t = self.turn
        self._observe(msg)
        first = False
        if self.max_basket is None:
            items = None if msg.get("type") in ("accept", "walk_away") else msg.get("items")
            if isinstance(items, list) and items:
                if not self._build_basket(msg):
                    self.max_basket, self.basket = None, {}     # nothing sellable yet: let the buyer pick again
                    if t >= self.T:
                        return self._walk("Sorry, I can't supply those items right now.")
                    return {"type": "message", "text": _ASK_OTHER}
                first = True
            elif t >= self.T:
                return self._walk()
            else:
                return {"type": "message", "text": _ASK_ITEMS}
        else:
            self._follow(msg)
        if not self.basket:
            return self._walk()
        self._track_bid(msg)
        bid = self._clean_bid(msg)
        valid = self._valid_bid(msg) if bid is None else bid

        if t >= self.T:
            if bid:
                return self._accept()
            if self.P["total_match"] and valid:
                total = sum(q * p for _, q, p in valid)
                if total >= sum(q * self.floor[s] for s, q, _ in valid):
                    self.stats["matched"] += 1
                    return self._emit(self._matched_offer(valid, total), t, msg, first)
            if self.best_ratio >= self.P["rho"] or not self.seen_bid:
                self.stats["floor_offers"] += 1
                return self._emit(self._lines(0.0), t, msg, first, at_floor=True)
            return self._walk()

        def planned(ls):
            lam = self._lam(t + self.P["acc_ref"])
            return sum(q * self._price(s, lam) for s, q, _ in ls)

        if bid and sum(q * p for _, q, p in bid) >= self.P["acc_next"] * planned(bid):
            return self._accept()
        if self.P["total_match"] and bid is None and valid:
            total = sum(q * p for _, q, p in valid)
            if total >= self.P["acc_next"] * planned(valid):
                self.stats["matched"] += 1
                return self._emit(self._matched_offer(valid, total), t, msg, first)
        return self._emit(self._lines(self._lam(t)), t, msg, first)
