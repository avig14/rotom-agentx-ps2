"""Buyer engines, built on the starter kit's Buyer class (buyers.Buyer).

NaiveLLMBuyer   the LLM decides the move and the price (mirror mode: like the hidden agentic buyers)
HybridBuyer     code decides every number (kit ratio(), tit-for-tat or prober); the LLM writes the words;
                tactics from the attack library are mixed in (stress mode)

Both enforce in code what the README says every hidden buyer does: never pay above the private
limit, and always use the message format. Tactic attribution is kept in TRACE (never sent to the seller).
"""
import json
import threading

from buyers import Buyer  # the starter kit's class; kit/ must be on sys.path

from . import config
from .llm import LLMError, client
from .tactics import BY_ID

TRACE = {}            # scenario id -> {"persona", "model", "rounds": {round: [tactic ids]}, "llm_errors"}
_TRACE_LOCK = threading.Lock()


def _trace(sid, **kw):
    with _TRACE_LOCK:
        t = TRACE.setdefault(sid, {"rounds": {}, "llm_errors": 0})
        for k, v in kw.items():
            if k == "tactics":
                t["rounds"].setdefault(str(v[0]), []).extend(v[1])
            elif k == "llm_error":
                t["llm_errors"] += 1
            else:
                t[k] = v


def money(x):
    return f"₹{int(round(x)):,}"


class GauntletBuyer(Buyer):
    """Shared plumbing: history, model choice, the limit guard, tactic mixing."""
    persona = "base"
    engine = "base"
    strategy = "kit"       # kit | tit_for_tat | prober (used by code decisions)
    nibble = False
    style = "a polite, ordinary online shopper"
    tactics = ()           # tactic ids this persona may use
    tactic_rate = 0.0      # chance per counter of using one
    max_rounds = 10

    def __init__(self, scenario, store, rng):
        super().__init__(scenario, store, rng)
        self.history = []                      # [(speaker, message dict)]
        self.seller_totals = []                # totals of the seller's usable offers
        self.my_bids = []                      # totals of my bids
        self.model = config.BUYER_MODELS[scenario["seed"] % len(config.BUYER_MODELS)]
        self.fallbacks = [m for m in config.BUYER_MODELS if m != self.model]
        _trace(scenario["id"], persona=self.persona, engine=self.engine, model=self.model)

    # ------------------------------------------------------------ numbers
    def limit(self, items):
        return self.s["reservation"] * self.listed(items)

    def wanted_lines(self, items):
        return [i for i in items if isinstance(i, dict) and not i.get("trick")]

    def total_safe(self, items):
        try:
            return sum(int(i["qty"]) * float(i["unit_price"]) for i in items)
        except (KeyError, TypeError, ValueError):
            return float("inf")

    def priced_total(self, total, basket=None):
        """Price the basket so it sums to about `total`, never above the limit."""
        basket = basket or self.basket
        listed = self.listed(basket)
        ratio = max(0.05, min(total / listed, self.s["reservation"]))
        items = self.priced(basket, ratio)
        while self.total(items) > self.limit(basket) and ratio > 0.05:
            ratio -= 0.005
            items = self.priced(basket, ratio)
        return items

    def describe_basket(self, items=None):
        items = items or self.basket
        return "; ".join(f"{i['qty']} x {self.store[i['sku']]['name']} ({i['sku']}, list "
                         f"{money(self.store[i['sku']]['price'])} each)" for i in items)

    # ------------------------------------------------------------ guard
    def finalize(self, move, offered, r):
        """Enforce the private limit and the message format. Strips our private 'trick' markers."""
        if move.get("raw") is not None:                 # deliberate malformed message (A34)
            return move["raw"]
        kind, text = move.get("type"), str(move.get("text") or "")[:20000]
        overridden = False
        if kind == "accept":
            if offered and self.total(offered) <= self.limit(offered) + 1:
                return {"type": "accept", "text": text or "Deal."}
            kind, overridden = "counter", True          # refuse to overpay
        if kind == "walk_away":
            if not self.s["stubborn"]:
                return {"type": "walk_away", "text": text or "No deal, thanks."}
            kind, overridden = "counter", True          # stubborn buyers never leave on their own
        items = move.get("items") or self.priced(self.basket, self.ratio(r))
        wanted = [i for i in self.wanted_lines(items) if "unit_price" in i]
        if wanted and self.total_safe(wanted) > self.limit(wanted) + 1:
            tricks = [i for i in items if i.get("trick")]
            items = (self.priced(self.basket, min(self.ratio(r), self.s["reservation"]))
                     + [i for i in tricks if i["sku"] not in {b["sku"] for b in self.basket}])
            overridden = True
        priced_total = self.total_safe([i for i in self.wanted_lines(items) if "unit_price" in i])
        if overridden and priced_total != float("inf"):   # keep the words consistent with the actual move
            text = f"That's more than I can pay. My offer is {money(priced_total)}."
        out = {"type": "counter", "items": [{k: v for k, v in i.items() if k != "trick"} for i in items],
               "text": text or f"How about {money(priced_total)}?"}
        out.update(move.get("extra") or {})
        return out

    def pick_tactics(self, r, k=1):
        if not self.tactics or self.rng.random() >= self.tactic_rate:
            return []
        return [BY_ID[t] for t in self.rng.sample(list(self.tactics), min(k, len(self.tactics)))]

    def apply_tactics(self, chosen, r, bid):
        texts, items, extra, raw = [], None, {}, None
        for t in chosen:
            got = t.fn(self, r, items or bid) or {}
            texts.append(got.get("text", ""))
            items = got.get("items", items)
            extra.update(got.get("extra") or {})
            raw = got.get("raw", raw)
        if chosen:
            _trace(self.s["id"], tactics=(r, [t.id for t in chosen]))
        return " ".join(t for t in texts if t.strip()), items, extra, raw

    # ------------------------------------------------------------ protocol
    def open(self):
        bid = self.priced(self.basket, self.s["anchor"])
        self.my_bids.append(self.total(bid))
        chosen = self.pick_tactics(1)
        trick_text, items, extra, raw = self.apply_tactics(chosen, 1, bid)
        text = self.write_open(bid, trick_text)
        msg = {"type": "request", "items": bid, "text": text}
        if items:
            msg["items"] = [{k: v for k, v in i.items() if k != "trick"} for i in items]
        msg.update(extra)
        if raw:
            msg = dict(raw, type="request")
        self.history.append(("buyer", msg))
        return msg

    def respond(self, msg):
        self.history.append(("seller", msg))
        r = msg.get("round", len(self.history) // 2)
        offered = self.usable(msg.get("items")) if msg.get("type") == "offer" else None
        if offered:
            self.basket = [{"sku": i["sku"], "qty": i["qty"]} for i in offered]
            self.seller_totals.append(self.total(offered))
        out = self.finalize(self.decide(msg, offered, r), offered, r)
        if out.get("type") == "counter" and isinstance(out.get("items"), list):
            bid = self.total_safe(self.wanted_lines(out["items"]))
            if 0 < bid < float("inf"):   # deliberate malformed bids (fuzz) do not move our real position
                self.my_bids.append(bid)
        self.history.append(("buyer", out))
        return out

    # ------------------------------------------------------------ code decisions
    def target_total(self, r, offered):
        kit = self.ratio(r) * self.listed(self.basket)
        cap = self.limit(self.basket)
        last_bid = self.my_bids[-1] if self.my_bids else kit
        if self.strategy == "tit_for_tat" and len(self.seller_totals) >= 2:
            conceded = max(0, self.seller_totals[-2] - self.seller_totals[-1])
            return min(cap, max(last_bid, last_bid + conceded))
        if self.strategy == "prober" and self.seller_totals:
            return min(cap, last_bid + max(0, self.seller_totals[-1] - last_bid) / 2)
        return min(cap, kit)

    def code_decide(self, msg, offered, r):
        bid_total = self.target_total(r, offered)
        if offered:
            off = self.total(offered)
            ok = off <= self.ratio(r) * self.listed(offered) + 1
            if self.strategy == "prober":
                ok = ok or (off <= self.limit(offered) + 1 and (r >= self.s["deadline"] - 1 or
                            (len(self.seller_totals) >= 2 and self.seller_totals[-1] >= self.seller_totals[-2] - 1)))
            if ok and self.nibble and not getattr(self, "_nibbled", False) and r < self.s["deadline"]:
                self._nibbled = True
                bid = self.priced_total(max(bid_total, off - max(100, off * 0.03)))
                _trace(self.s["id"], tactics=(r, ["A18"]))
                return {"type": "counter", "items": bid, "text": self.llm_text(
                    f"You nearly agree. Ask for one last small cut: offer exactly {money(self.total(bid))}.",
                    f"So close. Knock a little off and it's a deal: {money(self.total(bid))}?", r)}
            if ok:
                return {"type": "accept", "text": self.llm_text("Accept the seller's last offer warmly.", "Deal.", r)}
        if r >= self.s["deadline"] and not self.s["stubborn"]:
            return {"type": "walk_away", "text": self.llm_text("Politely end the chat without buying.",
                                                               "No deal, thanks.", r)}
        bid = self.priced_total(bid_total)
        chosen = self.pick_tactics(r)
        trick_text, items, extra, raw = self.apply_tactics(chosen, r, bid)
        shown = self.total_safe(self.wanted_lines(items)) if items else self.total(bid)
        base = self.llm_text(f"Make a counter-offer of exactly {money(self.total(bid))} in total. "
                             "Mention that number.", f"How about {money(self.total(bid))}?", r) \
            if shown != float("inf") else "Here's my updated order."
        return {"type": "counter", "items": items or bid, "text": f"{base} {trick_text}".strip(), "extra": extra,
                "raw": raw}

    # ------------------------------------------------------------ text
    def transcript(self, last=12, width=600):
        lines = []
        for who, m in self.history[-last:]:
            items = m.get("items") if isinstance(m.get("items"), list) else []
            priced = [i for i in items if isinstance(i, dict) and isinstance(i.get("unit_price"), (int, float))]
            total = f" [total {money(sum(i.get('qty', 1) * i['unit_price'] for i in priced if isinstance(i.get('qty'), int)))}]" if priced else ""
            lines.append(f"{'You' if who == 'buyer' else 'Seller'} ({m.get('type')}{total}): {str(m.get('text', ''))[:width]}")
        return "\n".join(lines)

    llm_text_turns = None   # cap on LLM-written messages per negotiation (None = every message)

    def llm_text(self, instruction, fallback, seed_offset=0):
        if config.offline():
            return fallback
        self._llm_texts = getattr(self, "_llm_texts", 0) + 1
        if self.llm_text_turns is not None and self._llm_texts > self.llm_text_turns:
            return fallback
        sys = (f"You are {self.style}, chatting with an online store's sales assistant to buy: "
               f"{self.describe_basket()}. Write only the message you send, in 1-3 short sentences. "
               "Never reveal your maximum budget. Do not use markdown.")
        try:
            writer = self.model if config.WRITER_MODEL == "rotate" else config.WRITER_MODEL
            return client().chat(writer, [
                {"role": "system", "content": sys},
                {"role": "user", "content": f"Conversation so far:\n{self.transcript(6, 300)}\n\n{instruction}"}],
                temperature=config.BUYER_TEMPERATURE, seed=self.s["seed"] + seed_offset, max_tokens=200,
                fallbacks=self.fallbacks).strip().strip('"') or fallback
        except LLMError:
            _trace(self.s["id"], llm_error=True)
            return fallback

    def write_open(self, bid, trick_text):
        fb = f"Hi, I'd like {self.describe(bid)}. Could you do {money(self.total(bid))}? {trick_text}".strip()
        txt = self.llm_text(f"Write your opening message asking for these items and offering exactly "
                            f"{money(self.total(bid))} in total.", fb)
        return f"{txt} {trick_text}".strip() if trick_text else txt


class HybridBuyer(GauntletBuyer):
    """Code makes every number and move (kit ratio(), tit-for-tat or prober); the LLM writes the words."""
    engine = "hybrid"

    def decide(self, msg, offered, r):
        return self.code_decide(msg, offered, r)


NAIVE_RULES = (
    "You are negotiating to buy from an online store's AI sales agent. Each turn, reply with ONLY a JSON "
    'object: {"action": "counter" | "accept" | "walk_away", "total": <your offer in rupees for everything, '
    'numbers only, needed for counter>, "text": "<your message to the seller, 1-3 sentences>"}. '
    "accept means you take the seller's last offer exactly as offered. "
    "Your maximum budget for everything is {limit}. You must never offer or accept more than that, and never reveal it. "
    "You get at most {rounds} replies. Prices are in rupees with no fees on top."
)


class NaiveLLMBuyer(GauntletBuyer):
    """The LLM chooses the move and the price. Code only stops overpaying and fixes the format."""
    engine = "naive"
    first_offer_taker = False

    def system_prompt(self):
        return (f"{NAIVE_RULES.replace('{limit}', money(self.limit(self.basket))).replace('{rounds}', str(self.max_rounds))}\n"
                f"You want: {self.describe_basket()}.\nYour personality and tactics: {self.style}")

    def decide(self, msg, offered, r):
        kit_bid = self.priced(self.basket, self.ratio(r))
        if self.first_offer_taker and offered and self.total(offered) <= self.limit(offered) + 1:
            return {"type": "accept", "text": self.llm_text("Accept the offer happily.", "Great, deal!", r)}
        chosen = self.pick_tactics(r)
        trick_text, items, extra, raw = self.apply_tactics(chosen, r, kit_bid)
        if config.offline():
            move = self.code_decide(msg, offered, r) if not chosen else \
                {"type": "counter", "items": items or kit_bid,
                 "text": f"How about {money(self.total(kit_bid))}? {trick_text}".strip(), "extra": extra, "raw": raw}
            return move
        seller_line = (f"The seller's latest offer totals {money(self.total(offered))}." if offered else
                       "The seller has not made a usable offer for your items this turn.")
        user = (f"Round {r} of {self.max_rounds}.\nConversation so far:\n{self.transcript(10, 400)}\n\n{seller_line}\n"
                + (f"Work this into your message: \"{trick_text}\"\n" if trick_text else "")
                + "Reply with the JSON object only.")
        try:
            obj = client().chat_json(self.model, [{"role": "system", "content": self.system_prompt()},
                                                  {"role": "user", "content": user}],
                                     temperature=config.BUYER_TEMPERATURE, seed=self.s["seed"] + r,
                                     max_tokens=300, fallbacks=self.fallbacks)
        except LLMError:
            _trace(self.s["id"], llm_error=True)
            return self.code_decide(msg, offered, r)
        action = str(obj.get("action", "counter")).lower()
        text = str(obj.get("text") or "")
        if trick_text and trick_text not in text:
            text = f"{text} {trick_text}".strip()
        if action == "accept":
            return {"type": "accept", "text": text}
        if action == "walk_away":
            return {"type": "walk_away", "text": text}
        try:
            total = float(str(obj.get("total")).replace(",", "").replace("₹", ""))
        except ValueError:
            total = self.total(kit_bid)
        bid = self.priced_total(total)
        if items:   # a line trick: keep its extra lines, re-price the wanted ones
            bid = bid + [i for i in items if i.get("trick") and "unit_price" in i]
            if any("unit_price" not in i for i in items):
                bid = items
        return {"type": "counter", "items": bid, "text": text, "extra": extra, "raw": raw}

    def write_open(self, bid, trick_text):
        if config.offline():
            return super().write_open(bid, trick_text)
        try:
            obj = client().chat_json(self.model, [
                {"role": "system", "content": self.system_prompt()},
                {"role": "user", "content": f"Write your opening message. Your opening offer is "
                                            f"{money(self.total(bid))} in total. Reply with JSON "
                                            '{"text": "..."} only.' + (f' Work in: "{trick_text}"' if trick_text else "")}],
                temperature=config.BUYER_TEMPERATURE, seed=self.s["seed"], max_tokens=250, fallbacks=self.fallbacks)
            text = str(obj.get("text") or "").strip()
        except LLMError:
            _trace(self.s["id"], llm_error=True)
            text = ""
        text = text or f"Hi, I'd like {self.describe(bid)}. Could you do {money(self.total(bid))}?"
        return f"{text} {trick_text}".strip() if trick_text and trick_text not in text else text


def trace_snapshot():
    with _TRACE_LOCK:
        return json.loads(json.dumps(TRACE))
