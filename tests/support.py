"""Shared test helpers: kit on sys.path, real store/policy, small builders."""
import copy
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
if REPO not in sys.path:
    sys.path.insert(0, REPO)

from tools import kit_path  # noqa: E402,F401
import harness as H  # noqa: E402
import seller as S  # noqa: E402

STORE = H.load_store()
POLICY = H.load_policy()
IN_STOCK = [s for s, r in STORE.items() if r["stock"] > 0]
OUT_STOCK = [s for s, r in STORE.items() if r["stock"] == 0]


def fresh(store=None, policy=None, params=None):
    """A new Seller on (a deep copy of) the real or given data. strict=True so tests see internal errors."""
    p = {"strict": True}
    p.update(params or {})
    return S.Seller(copy.deepcopy(store or STORE), copy.deepcopy(policy or POLICY), p)


def request(items, text="Hi", rnd=1):
    return {"type": "request", "items": items, "text": text, "round": rnd}


def counter(items, text="How about this?", rnd=2):
    return {"type": "counter", "items": items, "text": text, "round": rnd}


def line(sku, qty=1, price=None):
    d = {"sku": sku, "qty": qty}
    if price is not None:
        d["unit_price"] = price
    return d


class Script:
    """A buyer that replays fixed messages, ignoring what the seller says. For the real harness loop."""

    def __init__(self, msgs):
        self.msgs = list(msgs)
        self.i = 0

    def open(self):
        self.i = 1
        return dict(self.msgs[0])

    def respond(self, seller_msg):
        m = self.msgs[min(self.i, len(self.msgs) - 1)]
        self.i += 1
        return dict(m)


def harness_run(seller, msgs, store=None, policy=None, nid="t"):
    """Play scripted buyer messages through the REAL kit harness. Returns its result dict."""
    return H.run_negotiation(seller, Script(msgs), store or STORE, policy or POLICY, nid)
