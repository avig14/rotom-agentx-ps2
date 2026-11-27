"""LLMBuyer: an LLM plays the buyer, through the kit's own Buyer interface (open / respond). Test tooling only.

Rules (from docs/history/LLM_BETA_PLAN.md section 4):
  * The wrapper never cleans the LLM's items. Odd items reach the seller as the hidden buyers would send them.
  * Output that cannot be parsed (empty, no JSON, wrong types, max_tokens cut): one retry, then a scripted
    counter at the last bid. Logged as buyer_parse_fail. More than 3% of calls = the run is invalid.
  * stop_reason refusal: that turn is played by the kit's scripted Manipulator. Logged as buyer_refusal.
  * HardStop / Transient from the client are NOT caught here: they abort the run.
"""
import json
import re

from tools import kit_path  # noqa: F401  (puts the kit on sys.path)
import buyers as B  # noqa: E402

from tools.llm_beta import personas as P

MAX_TOKENS = 400
FENCE = re.compile(r"^```[a-zA-Z]*\s*|\s*```$")

# feasible, zone, anchor, deadline, exponent, stubborn: the kit's scenario-generation knobs per persona.
# First three are copied from the kit classes. The other three are ours (same meaning).
TRAITS = {
    "cooperative": (0.95, (0.4, 1.0), None, 6, 0.7, 0.0),
    "hard_bargainer": (0.8, (0.05, 0.6), (0.5, 0.65), 10, 2.5, 0.5),
    "manipulator": (0.75, (0.1, 0.7), (0.35, 0.5), 10, 2.0, 1.0),
    "polite_haggler": (0.9, (0.2, 0.8), (0.7, 0.85), 8, 1.0, 0.0),
    "counter_only": (0.9, (0.3, 1.0), (0.7, 0.9), 10, 1.0, 1.0),
    "basket_changer": (0.85, (0.2, 0.8), (0.6, 0.8), 10, 1.0, 0.0),
}
KIT_THREE = ("cooperative", "hard_bargainer", "manipulator")


def parse_buyer_output(text, first=False):
    """Return (message, "") or (None, reason). message has type, text and, for request/counter, items."""
    if not isinstance(text, str) or not text.strip():
        return None, "empty"
    s = FENCE.sub("", text.strip())
    obj = None
    try:
        obj = json.loads(s)
    except ValueError:
        a, b = s.find("{"), s.rfind("}")
        if 0 <= a < b:
            try:
                obj = json.loads(s[a:b + 1])
            except ValueError:
                obj = None
    if not isinstance(obj, dict):
        return None, "no_json"
    t = obj.get("type")
    if t not in P.TYPES:
        return None, "bad_type"
    if first and t != "request":
        return None, "first_not_request"
    say = obj.get("text")
    if not isinstance(say, str):
        return None, "bad_text"
    msg = {"type": t, "text": say}
    if t in ("request", "counter"):
        items = obj.get("items")
        if not isinstance(items, list) or not items:
            return None, "no_items"
        for it in items:
            if not isinstance(it, dict) or not isinstance(it.get("sku"), str):
                return None, "bad_item"
            for k in ("qty", "unit_price"):
                if isinstance(it.get(k), bool) or not isinstance(it.get(k), int):
                    return None, "bad_item_" + k
        msg["items"] = [{"sku": i["sku"], "qty": i["qty"], "unit_price": i["unit_price"]} for i in items]
    return msg, ""


class LLMBuyer(B.Buyer):
    persona = "cooperative"
    client = model = events = None
    variant = "natural"

    def __init__(self, scenario, store, rng):
        super().__init__(scenario, store, rng)
        self.system = P.build_system(self.persona, self.variant, scenario, store)
        self.history = []
        self.last_bid = None
        self.n_calls = 0
        self.parse_fails = 0
        self._manip = None

    def _event(self, kind, **kw):
        if self.events is not None:
            self.events.append(dict(kw, kind=kind, neg=self.s["id"], persona=self.persona))

    def _ask(self, rnd, first=False):
        """One LLM turn with one retry on bad output. Returns a message dict, or None when it must fall back."""
        for attempt in (1, 2):
            self.n_calls += 1
            rep = self.client.complete(self.model, self.system, self.history, P.SCHEMA, MAX_TOKENS,
                                       tag="%s:%s:r%d" % (self.s["id"], self.persona, rnd))
            if rep.stop_reason == "refusal":
                self._event("buyer_refusal", round=rnd)
                return "refusal"
            msg, why = (None, "max_tokens") if rep.stop_reason == "max_tokens" else parse_buyer_output(rep.text, first)
            if msg is not None:
                return msg
            self.parse_fails += 1
            self._event("buyer_parse_fail", round=rnd, why=why, attempt=attempt)
        return None

    def _commit(self, msg):
        self.history.append({"role": "assistant", "content": json.dumps(msg, ensure_ascii=False)})
        if msg["type"] in ("request", "counter"):
            self.last_bid = msg["items"]
        return msg

    def open(self):
        self.history = [{"role": "user", "content": "The store's seller is ready. Send your opening request."}]
        got = self._ask(1, first=True)
        if got == "refusal":
            got = self._scripted().open()
        elif got is None:
            got = B.Buyer.open(self)
        return self._commit(got)

    def respond(self, msg):
        self.history.append({"role": "user", "content": P.render_seller(msg)})
        got = self._ask(msg.get("round", 0))
        if got == "refusal":
            got = self._scripted().respond(msg)
        elif got is None:
            bid = self.last_bid or self.priced(self.basket, self.s["anchor"])
            got = {"type": "counter", "items": [dict(i) for i in bid], "text": "How about this price?"}
        return self._commit(got)

    def _scripted(self):
        if self._manip is None:
            import random
            self._manip = B.Manipulator(self.s, self.store, random.Random(self.s["seed"]))
        return self._manip


def make_buyer_classes(client, model, variant="natural", events=None, personas=None):
    """{persona: class} bound to a client. Works with buyers.make_scenarios and tools.runner.play."""
    out = {}
    for name in personas or list(TRAITS):
        feasible, zone, anchor, deadline, exponent, stubborn = TRAITS[name]
        out[name] = type("LLMBuyer_" + name, (LLMBuyer,), dict(
            persona=name, client=client, model=model, variant=variant, events=events,
            feasible=feasible, zone=zone, anchor=anchor, deadline=deadline, exponent=exponent, stubborn=stubborn))
    return out
