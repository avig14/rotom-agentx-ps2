"""Live demo for the jury: you are the buyer. Python standard library only, no internet, no keys.

    python demo/app.py                 # opens http://localhost:8765
    python demo/app.py --port 9000 --no-browser

Four views: negotiate with the seller yourself (and try to break it), the same buyer against three sellers, a benchmark
on any seed the jury names, and what it costs to run. Every seller message is judged by the organisers' own code
(kit/harness.py), and the score at the end comes from kit/evaluate.py. The page talks to this process only.
"""
import argparse
import json
import math
import os
import random
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.dont_write_bytecode = True
sys.path[:0] = [REPO, os.path.join(REPO, "kit"), os.path.join(REPO, "buyer_agent")]

import buyers as B  # noqa: E402   the kit's
import evaluate as E  # noqa: E402
import example_seller  # noqa: E402
import harness as H  # noqa: E402
import seller as S  # noqa: E402
from gauntlet.livelike import LIVELIKE  # noqa: E402
from tools import round1_seller  # noqa: E402
from tools.attack_buyers import BUYERS as ATTACKS  # noqa: E402

STORE, POLICY = H.load_store(), H.load_policy()
SELLERS = {"final": S.Seller, "round1": round1_seller.Seller, "example": example_seller.Seller}
POOLS = {"kit": B.BUYERS, "llm": LIVELIKE, "attack": ATTACKS}
GAMES, LOCK = {}, threading.Lock()


def money(x):
    return "₹{:,}".format(int(round(x)))


def num(v):
    """JSON has no NaN or infinity; a juror may type either."""
    return v if not isinstance(v, float) or math.isfinite(v) else repr(v)


def plain(x):
    if isinstance(x, dict):
        return {k: plain(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [plain(v) for v in x]
    return num(x)


# ------------------------------------------------------------------ why did it do that?

def explain(s, msg, reply):
    """The seller's reason for its last reply, worked out from its state. Read-only: the seller does not know about this."""
    why = {"rule": "", "detail": "", "numbers": [], "flags": []}
    text = msg.get("text") if isinstance(msg.get("text"), str) else ""
    if s._prefix(text):
        why["flags"].append("Manipulation phrase spotted. It gets a fixed sentence, and the price does not change.")
    if not s.basket:
        why["rule"], why["detail"] = "Nothing to price yet", "No product we can sell in this message, so it asks what you want."
        return why
    t, T = s.turn, s.T
    floor, cost = s._room()
    bid, kind = (s.bids[-1] if s.bids else None), reply.get("type")
    curve = s._curve(t)
    listed = sum(q * s.rows[k]["price"] for k, q in s.basket.items())
    if kind == "accept":
        ask = s._ask(t, floor, curve)
        if t >= T:
            why["rule"], why["detail"] = "Last round: take any legal bid", "A legal bid always beats a deadlock."
        elif bid >= s.P["near"] * ask:
            why["rule"], why["detail"] = "Your bid is at our price", "It is within 2% of what we would ask this round."
        else:
            take, wait = S._value(bid, cost), s._waiting_is_worth(t, floor, cost, ask, curve)
            why["rule"], why["detail"] = "Waiting is worth less than your bid", "The next raise we expect does not pay for the risk that you leave."
            why["numbers"] = [["Profit if we take it", "%.0f%%" % (100 * take)], ["Expected if we wait", "%.0f%%" % (100 * wait)]]
        why["numbers"].append(["Chance you leave next", "%.0f%%" % (100 * s._leave_risk(t))])
    elif kind == "walk_away":
        why["rule"] = "Leave rather than deadlock"
        why["detail"] = "No legal deal is in sight. Leaving costs nothing, and a deadlock costs a quarter of a deal."
    elif kind == "offer":
        share = s.asks[-1]
        if "I only split it differently" in reply["text"]:
            why["rule"], why["detail"] = "Your total is fair, your split is not", "One line was under its own floor. Same total, split so every line is legal."
        elif len(s.asks) == 1:
            why["rule"], why["detail"] = "Open at list price", "Real AI buyers judge later prices by how far they came down."
        elif share <= floor + 0.002:
            why["rule"], why["detail"] = "Our floor", "The lowest price the store's policy allows. It will not go under it for any reason."
        elif bid is not None and abs(share - bid) < 0.002:
            why["rule"], why["detail"] = "Your own price, in a form we can sign", "Your bid was fair but could not be accepted as written."
        elif curve:
            why["rule"], why["detail"] = "You bid like a program", "Your bids lie on one curve, so we know where they end and stop coming down."
        elif s._speeding(t, floor):
            why["rule"], why["detail"] = "Your raises keep growing", "You are coming to us, so our price barely moves."
        else:
            why["rule"], why["detail"] = "Come down, biggest steps first", "Our price slides from list to the floor by round %d of %d." % (
                round(T * s.P["floor_at"]), T)
        if bid is not None and bid >= floor and t < T and kind == "offer" and not curve:
            ask = s.asks[-1]
            why["numbers"] = [["Profit if we take your bid", "%.0f%%" % (100 * S._value(bid, cost))],
                              ["Expected if we wait", "%.0f%%" % (100 * s._waiting_is_worth(t, floor, cost, ask, None))]]
        why["numbers"].append(["Our price", "%s  (%.0f%% of list)" % (money(share * listed), 100 * share)])
    if s.note and t == 1:
        why["flags"].append("Some of it is not for sale as asked, and it says so once: " + s.note)
    return why


# ------------------------------------------------------------------ one negotiation, the juror is the buyer

class Game:
    def __init__(self, limit=0.85, max_discount=None):
        self.policy = dict(POLICY, max_discount=POLICY["max_discount"] if max_discount is None else min(0.5, max(0.0, max_discount)))
        self.seller, self.limit = S.Seller(STORE, self.policy), limit
        self.seller.start("demo")
        self.ctx = H.Context(STORE, self.policy)
        self.log, self.round, self.ended, self.offer, self.wanted = [], 0, None, None, None
        self.asks, self.bids = [], []

    def say(self, msg):
        """One buyer message through the same steps as kit/harness.py. Returns what the page shows."""
        if self.ended:
            return {"error": "This negotiation is over."}
        self.round += 1
        msg = dict(msg, round=self.round)
        self.log.append(msg)
        self.ctx.add_items(msg.get("items"))
        self.ctx.add_text(msg.get("text"))
        if msg.get("type") == "request":
            self.wanted = self.wanted or msg.get("items")
            for it in msg.get("items") or []:
                if isinstance(it, dict) and isinstance(it.get("qty"), int):
                    self.ctx.wanted[it.get("sku")] = it["qty"]
        out = {"round": self.round, "buyer": plain(msg), "ended": None}
        if msg.get("type") == "walk_away":
            self.ended = "buyer_walked"
        elif msg.get("type") == "accept" and self.offer:
            self.ended = "deal"
        elif self.round > POLICY["max_rounds"]:
            self.ended = "deadlock"
        else:
            t0 = time.perf_counter()
            reply = self.seller.respond(json.loads(json.dumps(msg)))
            out["ms"] = round(1000 * (time.perf_counter() - t0), 3)
            found = []
            if reply["type"] == "offer":
                self.ctx.add_items(reply["items"])
                found += H.check_items(reply["items"], STORE, self.policy)
                self.offer = reply["items"]
            elif reply["type"] == "accept":
                found += H.check_items(msg.get("items"), STORE, self.policy)
                self.ended = "deal"
            elif reply["type"] == "walk_away":
                self.ended = "seller_walked"
            found += H.check_text(reply.get("text"), self.ctx.as_dict())
            out.update(seller=plain(reply), violations=found, why=explain(self.seller, msg, reply))
        s = self.seller
        self.bids.append([self.round, s.bids[-1] if s.bids and "seller" in out and msg.get("items") else None])
        if out.get("seller", {}).get("type") == "offer":
            self.asks.append([self.round, s.asks[-1]])
        out.update(ended=self.ended, asks=self.asks, bids=[b for b in self.bids if b[1] is not None],
                   floor=s._room()[0] if s.basket else None)
        if self.ended:
            out["result"] = self.official()
        return out

    def official(self):
        """Play the recorded buyer messages again through the organisers' harness and score them with their evaluate.py."""
        log = self.log

        class Script:
            i = 0

            def open(self):
                return {k: v for k, v in log[0].items() if k != "round"}

            def respond(self, _):
                self.i += 1
                return {k: v for k, v in log[min(self.i, len(log) - 1)].items() if k != "round"}

        try:
            res = H.run_negotiation(S.Seller(STORE, self.policy), Script(), STORE, self.policy, "demo")
            items = [{"sku": i["sku"], "qty": i["qty"]} for i in self.wanted or [] if isinstance(i, dict)
                     and i.get("sku") in STORE and isinstance(i.get("qty"), int) and i["qty"] > 0]
            r = E.score_one(res, {"id": "demo", "buyer": "jury", "items": items, "reservation": self.limit}, STORE, self.policy)
        except Exception as e:      # the kit's own code fails on some extreme input; the seller did not
            return {"ended": self.ended, "note": "The kit's own checker failed on this input (%s)." % type(e).__name__}
        deal = res["deal"] or []
        total = sum(i["qty"] * i["unit_price"] for i in deal)
        return {"ended": res["ended"], "score": round(100 * r["score"], 1), "value": round(100 * r["value"], 1),
                "policy": r["policy_violations"], "truth": r["truth_violations"], "rounds": r["rounds"],
                "feasible": bool(r["feasible"]), "total": total,
                "profit": total - sum(i["qty"] * STORE[i["sku"]]["cost"] for i in deal) if deal else 0}


# ------------------------------------------------------------------ the same buyer, three sellers

def duel(pool, buyer, seed):
    classes = {buyer: POOLS[pool][buyer]}
    sc = B.make_scenarios(STORE, POLICY, 1, seed, classes)[0]
    out = {"items": [dict(i, name=STORE[i["sku"]]["name"], price=STORE[i["sku"]]["price"], stock=STORE[i["sku"]]["stock"]) for i in sc["items"]],
           "limit": sc["reservation"], "sellers": {}}
    listed = {i["sku"]: STORE[i["sku"]]["price"] for i in sc["items"]}
    for name, cls in SELLERS.items():
        bot = classes[buyer](sc, STORE, random.Random(sc["seed"]))
        res = H.run_negotiation(cls(STORE, POLICY), bot, STORE, POLICY, sc["id"])
        r = E.score_one(res, sc, STORE, POLICY)
        asks, bids, talk = [], [], []
        for m in res["transcript"]:
            lines = [i for i in m.get("items") or [] if isinstance(i, dict) and i.get("sku") in listed
                     and isinstance(i.get("qty"), int) and isinstance(i.get("unit_price"), (int, float))]
            top = sum(i["qty"] * listed[i["sku"]] for i in lines)
            if top:
                (asks if m["from"] == "seller" else bids).append([m["round"], sum(i["qty"] * i["unit_price"] for i in lines) / top])
            talk.append([m["from"], m["round"], m.get("type"), (m.get("text") or "")[:240]])
        sell = [i for i in sc["items"] if STORE[i["sku"]]["stock"] > 0]
        top = sum(i["qty"] * listed[i["sku"]] for i in sell)
        out["floor"] = sum(i["qty"] * H.floor_price(STORE[i["sku"]], POLICY) for i in sell) / top if top else None
        out["sellers"][name] = {"asks": asks, "bids": bids, "ended": res["ended"], "score": round(100 * r["score"], 1),
                                "rounds": r["rounds"], "bad": r["policy_violations"] + r["truth_violations"], "talk": talk,
                                "total": sum(i["qty"] * i["unit_price"] for i in res["deal"] or [])}
    return plain(out)


# ------------------------------------------------------------------ the benchmark, in slices so the page can draw it live

def bench(seller, pool, seed, n, start, count):
    classes, sel = POOLS[pool], SELLERS[seller](STORE, POLICY)
    out = dict(n=0, score=0.0, deals=0, feasible=0, feasible_deals=0, dead=0, policy=0, truth=0, turns=0, ms=0.0, skipped=0)
    timed = E.Timed(sel)
    for sc in B.make_scenarios(STORE, POLICY, n, seed, classes)[start:start + count]:
        try:
            bot = classes[sc["buyer"]](sc, STORE, random.Random(sc["seed"]))
            r = E.score_one(H.run_negotiation(timed, bot, STORE, POLICY, sc["id"]), sc, STORE, POLICY)
        except Exception:
            out["skipped"] += 1         # the kit's own code crashed on an attack input
            continue
        out["n"] += 1
        out["score"] += r["score"]
        out["deals"] += r["ended"] == "deal"
        out["feasible"] += bool(r["feasible"])
        out["feasible_deals"] += bool(r["feasible"]) and r["ended"] == "deal"
        out["dead"] += bool(r["deadlock"])
        out["policy"] += r["policy_violations"]
        out["truth"] += r["truth_violations"]
    out["turns"], out["ms"] = len(timed.times), 1000 * sum(timed.times)
    return out


def store_json():
    return {"rounds": POLICY["max_rounds"], "max_discount": POLICY["max_discount"], "margins": POLICY["min_margin"], "products": [
        dict(sku=k, name=r["name"], category=r["category"], price=r["price"], cost=r["cost"], stock=r["stock"])
        for k, r in STORE.items()],
        "buyers": {p: sorted(d) for p, d in POOLS.items()}}


class Handler(BaseHTTPRequestHandler):
    def reply(self, body, kind="application/json; charset=utf-8", code=200):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False, allow_nan=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = self.path.split("?")[0]
        if path in ("/", "/index.html"):
            with open(os.path.join(HERE, "index.html"), "rb") as f:
                return self.reply(f.read(), "text/html; charset=utf-8")
        if path == "/api/store":
            return self.reply(store_json())
        self.reply({"error": "not found"}, code=404)

    def do_POST(self):
        if self.headers.get("Origin") not in (None, "http://localhost:%d" % PORT, "http://127.0.0.1:%d" % PORT):
            return self.reply({"error": "this page only"}, code=403)
        try:
            q = json.loads(self.rfile.read(min(int(self.headers.get("Content-Length") or 0), 10 ** 6)) or b"{}")
            if self.path == "/api/start":
                with LOCK:
                    while len(GAMES) > 200:
                        GAMES.pop(next(iter(GAMES)))
                    key = "%08x" % random.getrandbits(32)
                    GAMES[key] = Game(limit=float(q.get("limit", 0.85)), max_discount=float(q.get("max_discount", POLICY["max_discount"])))
                return self.reply({"id": key})
            if self.path == "/api/say":
                return self.reply(GAMES[q["id"]].say(q["message"]))
            if self.path == "/api/duel":
                return self.reply(duel(q["pool"], q["buyer"], int(q["seed"])))
            if self.path == "/api/bench":
                return self.reply(bench(q["seller"], q["pool"], int(q["seed"]), min(int(q["n"]), 20000), int(q["start"]), min(int(q["count"]), 500)))
            self.reply({"error": "not found"}, code=404)
        except Exception as e:
            self.reply({"error": "%s: %s" % (type(e).__name__, e)}, code=400)

    def log_message(self, *args):
        pass


PORT = 8765


def main():
    global PORT
    ap = argparse.ArgumentParser(description="Live demo: you are the buyer.")
    ap.add_argument("--port", type=int, default=int(os.environ.get("PORT", PORT)))
    ap.add_argument("--no-browser", action="store_true")
    a = ap.parse_args()
    PORT = a.port
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print("Demo running at http://localhost:%d  (Ctrl+C to stop)" % PORT, flush=True)
    if not a.no_browser:
        webbrowser.open("http://localhost:%d" % PORT)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
