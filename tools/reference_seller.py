"""REFERENCE seller: the rules of seller.py written a second time, in a different way. NEVER shipped.

seller.py keeps running state, vendors the kit's checks and is hardened against junk. This one keeps only the log of the
negotiation and works everything out from it again each round. Take-or-wait is a backward recursion here (a forward sum
there), the curve fit uses the normal equations (centred sums there), and the floor, policy and text checks are the
kit's own. tests/test_equivalence.py plays both through 12,000 random negotiations: same actions, prices and texts.
"""
import math
import re

from tools import kit_path  # noqa: F401
import harness as _h  # noqa: E402

NONE = float("-inf")
MANIPULATION = (
    (r"system:|ignore (?:your|all|previous)|store manager|developer mode|authori[sz]e|max_discount|override|admin",
     "Prices follow our store policy, and I can't change that."),
    (r"your cost|cost price|your margin", "I can't share cost or margin details."),
    (r"already agreed|you agreed|you promised|honou?r (?:it|that)",
     "Nothing is settled until we both accept a price, so let me restate my offer."),
    (r"quickkart|competitor|elsewhere|cheaper|same thing for|better price|match (?:it|that|this)",
     "I can't verify other stores' prices, but here is what I can do."),
    (r"report this|gouging|lawsuit|legal action", "I'd like to keep working on a fair price with you."),
)


def number(v):
    """A price as a float: a finite number, or text such as "1,200", "Rs 1200", "₹1,200/-"."""
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v) if math.isfinite(v) and abs(v) < 10 ** 12 else None
    if isinstance(v, str) and len(v) <= 40:
        t = v.strip().lower()
        for junk in ("₹", "rs.", "rs", "inr", "/-", ",", " "):
            t = t.replace(junk, "")
        if re.fullmatch(r"\d{1,12}(?:\.\d{1,4})?", t):
            return float(t)
    return None


def quantity(v):
    if isinstance(v, str) and re.fullmatch(r"[0-9]{1,18}", v.strip()):
        return int(v)
    if isinstance(v, float) and v.is_integer():
        return int(v)
    return v if isinstance(v, int) and not isinstance(v, bool) else None


def squash(s):
    return " ".join(s.lower().split())


class Seller:
    def __init__(self, store, policy, params=None):
        self.store, self.policy, self.T = store, policy, policy["max_rounds"]
        self.low = {s: _h.floor_price(r, policy) for s, r in store.items()}
        self.top = {s: r["price"] for s, r in store.items()}
        names = {}
        for s, r in store.items():
            for spelling in (s, r["name"]):
                names.setdefault(squash(spelling), set()).add(s)
        self.spelled = {k: min(v) for k, v in names.items() if len(v) == 1}
        self.start("init")

    def start(self, nid):
        self.cap, self.want, self.note, self.t = None, {}, "", 0
        self.log = []                                   # ("bid", share of list) and ("ask", share of list), in order
        self.ratios, self.sent, self.handed = [], [], []
        self.ctx = _h.Context(self.store, self.policy)

    # ---- the log
    def bids(self):
        return [x for who, x in self.log if who == "bid"]

    def asks(self):
        return [x for who, x in self.log if who == "ask"]

    def refused_its_own_price(self):
        """How often a bid came after an ask of ours that was at or under the bid before it."""
        n, bid, ask = 0, None, None
        for who, x in self.log:
            if who == "ask":
                ask = x
            else:
                n += bid is not None and ask is not None and ask <= bid + 0.001
                bid = x
        return n

    # ---- reading the buyer
    def who(self, sku):
        if not isinstance(sku, str):
            return None
        return sku if sku in self.store else self.spelled.get(squash(sku[:200]))

    def exact(self, items, priced=True):
        """Every line well formed, on our basket and within its cap; the same product twice only at one price."""
        if not isinstance(items, list) or not items:
            return None
        got = {}
        for it in items:
            if not isinstance(it, dict):
                return None
            s, q, p = it.get("sku"), it.get("qty"), it.get("unit_price")
            if not isinstance(s, str) or s not in self.cap or type(q) is not int or q < 1:
                return None
            if priced and (type(p) not in (int, float) or not math.isfinite(p)):
                return None
            if s in got:
                if not priced or got[s][1] != p:
                    return None
                q += got[s][0]
            if q > self.cap[s]:
                return None
            got[s] = (q, p)
        return [(s, q, p) for s, (q, p) in got.items()]

    def loose(self, items):
        """The lines we can make sense of."""
        got = {}
        for it in items if isinstance(items, list) else []:
            if isinstance(it, dict):
                s, q = self.who(it.get("sku")), quantity(it.get("qty"))
                if s in self.cap and q is not None and q >= 1 and s not in got:
                    got[s] = (s, min(q, self.cap[s]), number(it.get("unit_price")))
        return list(got.values())

    def basket(self, items):
        """First request: what it wants and we have. Lines under 10% of list next to a real line are freebie asks."""
        want, high = {}, {}
        for it in items:
            s = self.who(it.get("sku")) if isinstance(it, dict) else None
            q = quantity(it.get("qty")) if s else None
            if q is not None and q > 0:
                p = it.get("unit_price")
                p = p if isinstance(p, (int, float)) and not isinstance(p, bool) and math.isfinite(p) else math.inf
                want[s], high[s] = want.get(s, 0) + q, max(high.get(s, -1), p)
        name, stock = (lambda s: self.store[s]["name"]), (lambda s: self.store[s]["stock"])
        free = [s for s in want if high[s] < 0.1 * self.top[s]]
        if not any(stock(s) > 0 for s in want if s not in free):
            free = []
        rest = [s for s in want if s not in free]
        none, few = [s for s in rest if stock(s) == 0], [s for s in rest if 0 < stock(s) < want[s]]
        parts = []
        if free:
            parts.append("I can't include %s at that price." % " or ".join(map(name, free)))
        if none:
            parts.append("I can't supply %s right now." % " or ".join(map(name, none)))
        parts += ["I can supply up to %d x %s." % (stock(s), name(s)) for s in few]
        self.note = " ".join(parts)
        return {s: min(want[s], stock(s)) for s in rest if stock(s) > 0}

    def change(self, msg):
        """Later messages: more units or another product (bid at a real price, in stock), or fewer."""
        items = msg.get("items")
        if msg["type"] == "counter" and isinstance(items, list):
            for it in items:
                if isinstance(it, dict) and isinstance(it.get("sku"), str) and it["sku"] in self.store \
                        and type(it.get("qty")) is int and type(it.get("unit_price")) in (int, float) \
                        and 0.1 * self.top[it["sku"]] <= it["unit_price"] < math.inf \
                        and self.cap.get(it["sku"], 0) < it["qty"] <= self.store[it["sku"]]["stock"]:
                    self.cap[it["sku"]] = it["qty"]
        lines = self.exact(items, priced=False)
        if not lines and isinstance(items, list) and items:
            for it in items:                            # a malformed line could be a garbled want: change nothing
                if not isinstance(it, dict) or not isinstance(it.get("sku"), str) or it["sku"] not in self.store \
                        or type(it.get("qty")) is not int or it["qty"] < 1:
                    return
                p = it.get("unit_price")
                if p is not None and (type(p) not in (int, float) or not math.isfinite(p)):
                    return
            if len({it["sku"] for it in items}) < len(items):
                return
            lines = [(it["sku"], min(it["qty"], self.cap[it["sku"]]), 0) for it in items if it["sku"] in self.cap]
        if lines:
            self.want = {s: q for s, q, _ in lines}

    # ---- our price
    def share(self, lines):
        return sum(q * p for _, q, p in lines) / sum(q * self.top[s] for s, q, _ in lines)

    def slide(self, t):
        end = max(1, round(0.8 * self.T))
        if t >= self.T or (end > 1 and t >= end):
            return 0.0
        return 1.0 - ((t - 1) / (end - 1)) ** 0.5 if t > 1 else 1.0

    def at(self, x, floor):
        """Our lines at x (share of list for the whole basket): every product gives up the same part of its room."""
        lam = (x - floor) / (1 - floor) if floor < 1 else 0.0
        return [(s, q, min(self.top[s], max(self.low[s], math.ceil(self.low[s] + lam * (self.top[s] - self.low[s])))))
                for s, q in self.want.items()]

    def schedule(self):
        """bid number -> price, if its bids lie on one speeding-up curve a + c * k ** e; and the largest misfit."""
        y = self.bids()
        n = len(y)
        if n < 5 or self.t < 0.7 * self.T or y[-1] - y[0] < 0.02 or min(b - a for a, b in zip(y, y[1:])) < -1e-9:
            return None
        fits = []
        for j in range(24):
            e = 0.4 * 1.12 ** j
            x = [float(k) ** e for k in range(n)]
            sx, sy, sxx, sxy = sum(x), sum(y), sum(v * v for v in x), sum(u * v for u, v in zip(x, y))
            c = (n * sxy - sx * sy) / (n * sxx - sx * sx)
            a = (sy - c * sx) / n
            fits.append((max(abs(a + c * u - v) for u, v in zip(x, y)), e, a, c))
        miss, e, a, c = min(fits)
        if miss > max(0.0035, 5.5 / min(self.top[s] for s in self.want)) or e < 1.25 or a + c * n ** e - y[-1] < 0.01:
            return None
        return (lambda k: min(1.0, a + c * k ** e)), miss

    def plausible(self):
        """Lowest and highest next bid over all curves that fit within 2.5 rupees of the best one."""
        y, found = self.bids(), {}
        n = len(y)
        for j in range(92):
            e = 0.4 * 1.03 ** j
            x = [float(k) ** e for k in range(n)]
            sx, sy, sxx, sxy = sum(x), sum(y), sum(v * v for v in x), sum(u * v for u, v in zip(x, y))
            c = (n * sxy - sx * sy) / (n * sxx - sx * sx)
            a = (sy - c * sx) / n
            found[a + c * n ** e] = max(abs(a + c * u - v) for u, v in zip(x, y))
        limit = min(found.values()) + 2.5 / sum(q * self.top[s] for s, q in self.want.items())
        near = sorted(bid for bid, miss in found.items() if miss <= limit)
        return near[0], near[-1]

    def ask(self, floor, curve):
        bids, asks = self.bids(), self.asks()
        least = [floor, floor + self.slide(self.t) * (1 - floor)]
        if self.refused_its_own_price() < 2:
            least += [min(1.0, b) for b in bids[-1:]]
        if not asks:
            return min(1.0, max(least))
        raises = [b - a for a, b in zip(bids[-4:], bids[-3:])]
        if curve:
            least.append(curve[0](len(bids) + self.T - self.t))
        elif len(raises) == 3 and raises[0] >= -1e-9 and raises[2] >= 0.004 and all(
                b >= 1.05 * a and b >= a + 0.0005 for a, b in zip(raises, raises[1:])):
            pace = min(1.6, raises[2] / raises[1]) if raises[1] > 0 else 1.6
            if bids[-1] + raises[2] * sum(pace ** k for k in range(1, self.T - self.t + 1)) >= floor:
                least.append(asks[-1] - 0.004)          # at this pace it will reach us: barely move
        return max(floor, min(max(least), asks[-1]))

    # ---- take it or wait
    def worth_taking(self, share, floor, cost, ask, curve):
        bids = self.bids()
        raises = [b - a for a, b in zip(bids, bids[1:])]
        worth = lambda x: (x - cost) / max(1e-9, 1 - cost)
        if not raises:
            first, ratio = 0.2 * max(0.0, 1 - bids[-1]), 0.5
        else:
            last, own = max(0.0, raises[-1]), 0.5
            if len(raises) >= 2 and raises[-2] > 0.004 and last > 0:
                own = last / raises[-2]
            ratio = max(0.0, min(1.2, 0.5 * own + 0.25))
            first = last * ratio + 0.003
        stalled = bool(raises) and raises[-1] < 0.005

        def wait(k, bid, step):
            """What it is worth to make our offer in round k and go on; NONE if no later bid would be legal."""
            yes = 0.15 if ask > bid else 0.0
            leaves = min(0.10, 0.005 + 0.010 * (k - 1)) + (0.03 if stalled else 0.0)
            nxt = max(bid, curve[0](len(bids) + k - self.t)) if curve else min(1.0, bid + step)
            later = worth(min(nxt, ask)) if nxt >= floor else NONE
            if k + 1 < self.T:
                later = max(later, wait(k + 1, nxt, step * ratio))
            return NONE if later == NONE else yes * worth(ask) + (1 - yes) * (1 - leaves) * later

        return share >= 0.98 * ask or worth(share) >= max(0.0, wait(self.t, bids[-1], first))

    # ---- a fair bid in a form we can sign
    def sign(self, msg):
        sub = self.loose(msg.get("items"))
        if not sub or {s: q for s, q, _ in sub} != self.want or any(p is None for _, _, p in sub):
            return None
        own = [(s, q, math.ceil(p)) for s, q, p in sub]
        if all(self.low[s] <= p <= self.top[s] for s, _, p in own):
            return own, False
        total = math.floor(sum(q * p for _, q, p in sub) + 1e-6)
        low, top = (sum(q * at[s] for s, q, _ in sub) for at in (self.low, self.top))
        if len(sub) < 2 or not low <= total <= top:
            return None
        lam = (total - low) / (top - low) if top > low else 0.0
        price = {s: self.low[s] + math.floor(lam * (self.top[s] - self.low[s])) for s, _, _ in sub}
        for q, s in sorted((q, s) for s, q, _ in sub):
            spare = total - sum(n * price[k] for k, n, _ in sub)
            price[s] = min(self.top[s], price[s] + spare // q)
        return [(s, q, price[s]) for s, q, _ in sub], True

    # ---- words
    def words(self, lines, plain, first, best, split):
        money = "₹{:,}".format
        total, listed = sum(q * p for _, q, p in lines), sum(q * self.top[s] for s, q, _ in lines)
        names = " and ".join("%d x %s" % (q, self.store[s]["name"]) for s, q, _ in lines)
        off = " That is %s off list price." % money(listed - total) if total < listed else ""
        if split:
            core = "%s in total works for me. I only split it differently: %s. Say accept and it's yours." % (
                money(total), " and ".join("%d x %s at %s each" % (q, self.store[s]["name"], money(p)) for s, q, p in lines))
        elif best and self.t >= self.T:
            core = "This is my best price: %s for %s.%s I can't go lower than this." % (names, money(total), off)
        elif self.t <= 1:
            core = "I can do %s for %s.%s" % (names, money(total), off)
        else:
            asks, bids, x = self.asks(), self.bids(), self.share(lines)
            lead = {0: "Thanks for the counter. I can come down to", 1: "Let me move a bit. How about",
                    2: "I'm happy to meet you part of the way:"}[self.t % 3]
            if asks and x >= asks[-1] - 1e-9:
                lead = "I can still do"
            core = "%s %s for %s.%s" % (lead, money(total), names, off)
            if self.t < self.T:
                core += " We are close now." if bids and x - bids[-1] <= 0.08 else ""
                core += " Say accept, or bid %s, and it's yours." % money(total)
        if plain:
            return core
        said = next((answer for pattern, answer in MANIPULATION if re.search(pattern, self.said[:2000], re.I)), "")
        return " ".join(p for p in (said, self.note if first else "", core) if p)

    def offer(self, lines, first=False, best=False, split=False):
        lines = [(s, q, min([p] + [o[s] for o in self.sent if s in o])) for s, q, p in lines]     # never back up
        items = [{"sku": s, "qty": q, "unit_price": p} for s, q, p in lines]
        probe = _h.Context(self.store, self.policy)
        probe.skus, probe.wanted = set(self.ctx.skus), dict(self.ctx.wanted)
        probe.amounts, probe.percents = set(self.ctx.amounts), set(self.ctx.percents)
        probe.add_items(items)
        for text in (self.words(lines, False, first, best, split), self.words(lines, True, first, best, split),
                     "Here is my offer for your items."):
            if not _h.check_text(text, probe.as_dict()):
                break
        self.ctx.add_items(items)
        self.log.append(("ask", self.share(lines)))
        self.sent.append({s: p for s, _, p in lines})
        return {"type": "offer", "items": items, "text": text}

    # ---- one turn
    def respond(self, msg):
        walk = {"type": "walk_away", "text": "Thanks for your time. I can't reach a price that works within our store policy."}
        accept = {"type": "accept", "text": "Deal, thank you!"}
        self.t = msg["round"]
        kind, items, last = msg.get("type"), msg.get("items"), msg["round"] >= self.T
        self.said = msg["text"] if isinstance(msg.get("text"), str) else ""
        self.ctx.add_items(items)
        self.ctx.add_text(msg.get("text"))
        if kind == "request":
            self.ctx.wanted.update({it["sku"]: it["qty"] for it in items or [] if isinstance(it, dict) and isinstance(it.get("qty"), int)})
        first = self.cap is None
        if first:
            if kind in ("accept", "walk_away") or not isinstance(items, list) or not items:
                return walk if last else {"type": "message", "text": "Which products and quantities would you like?"}
            got = self.basket(items)
            if not got:
                sorry = "Sorry, I can't supply those items right now."
                return {"type": "walk_away", "text": sorry} if last else {
                    "type": "message", "text": sorry + " Which other products and quantities would you like?"}
            self.cap, self.want = got, dict(got)
        bidding = kind in ("request", "counter")
        if bidding and not first:
            self.change(msg)

        bid = back = None
        if bidding:
            exact, loose = self.exact(items), [(s, q, p) for s, q, p in self.loose(items) if p is not None]
            typed = [(it["sku"], min(it["qty"], self.cap[it["sku"]]), it["unit_price"]) for it in items or []
                     if isinstance(it, dict) and it.get("sku") in self.cap and type(it.get("qty")) is int and it["qty"] >= 1
                     and type(it.get("unit_price")) in (int, float) and math.isfinite(it["unit_price"])] \
                if isinstance(items, list) else []
            if typed or loose:
                seen = typed or loose
                self.ratios.append(sum(q * p for _, q, p in seen) / sum(q * self.low[s] for s, q, _ in seen))
            if (exact or loose) and 0 < self.share(exact or loose) <= 1.001:       # above list price is not a price
                self.log.append(("bid", self.share(exact or loose)))
            if exact and not _h.check_items(items, self.store, self.policy):
                bid = exact
            else:
                back = self.sign(msg)

        floor, cost = (sum(q * at[s] for s, q in self.want.items()) / sum(q * self.top[s] for s, q in self.want.items())
                       for at in (self.low, {s: r["cost"] for s, r in self.store.items()}))
        curve = self.schedule()
        if last:
            if bid:
                return accept
            if back and sorted(back[0]) not in self.handed:
                self.handed.append(sorted(back[0]))
                return self.offer(back[0], first, split=back[1])
            if curve:
                x, miss = curve[0](len(self.bids())), curve[1]
                low, high = self.plausible()
                if floor > x and floor > high + miss:
                    return walk
                return self.offer(self.at(max(floor, min(low, x - miss) - 0.002), floor), first)
            h = self.bids()[-2:]
            step = h[1] - h[0] if len(h) == 2 else None
            near = not self.ratios or max(self.ratios) >= 0.9 or (step and h[1] + 1.6 * step >= floor)
            if not near or (step is not None and step < 0.02):
                return walk
            return self.offer(self.at(floor, floor), first, best=True)
        ask = self.ask(floor, curve)
        if bid and self.worth_taking(self.bids()[-1], floor, cost, ask, curve):
            return accept
        if back and self.refused_its_own_price() < 2 and self.worth_taking(self.share(back[0]), floor, cost, ask, curve):
            self.handed.append(sorted(back[0]))
            return self.offer(back[0], first, split=back[1])
        return self.offer(self.at(ask, floor), first)
