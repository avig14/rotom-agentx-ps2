"""Live demo of the Rotom seller: a small local web page that runs the real seller.py.

    python demo/server.py            then open http://localhost:8765

Standard library only. Nothing here changes the seller: every reply on the page comes from seller.py
(and, for comparison, the kit's example_seller.py), checked by the kit's own check_items / check_text,
and scored by the kit's own score_one.

Endpoints
    GET  /                     the page (demo/index.html)
    GET  /api/products         sellable products with list price and stock
    GET  /api/benchmark         the kit default run (210 negotiations, seed 0) for both sellers
    GET  /api/replay?buyer=manipulator&seed=3
                               one kit negotiation played by both sellers against the same buyer
    POST /api/chat             {"session": id, "sku", "qty", "price", "text"}: you are the buyer
    POST /api/chat/reset       {"session": id}
"""

import json
import random
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent.parent
KIT = ROOT / "kit"
sys.path.insert(0, str(KIT))

import buyers  # noqa: E402  (kit)
import evaluate  # noqa: E402  (kit)
import harness  # noqa: E402  (kit)

import example_seller  # noqa: E402  (kit)

sys.path.insert(0, str(ROOT))
import seller  # noqa: E402  (ours)

STORE, POLICY = harness.load_store(), harness.load_policy()
OURS = seller.Seller
EXAMPLE = example_seller.Seller
PAGE = Path(__file__).resolve().parent / "index.html"
SESSIONS = {}


def floor(sku):
    """The store's legal floor per unit (kit formula)."""
    return harness.floor_price(STORE[sku], POLICY)


def replay(buyer, seed):
    """One kit scenario, played by our seller and by the example seller against the same buyer."""
    cls = buyers.BUYERS[buyer]
    sc = buyers.make_scenarios(STORE, POLICY, 1, seed, {buyer: cls})[0]
    out = {"scenario": {"buyer": buyer, "seed": seed,
                        "items": [dict(i, name=STORE[i["sku"]]["name"], list=STORE[i["sku"]]["price"],
                                       stock=STORE[i["sku"]]["stock"], floor=floor(i["sku"])) for i in sc["items"]]}}
    for name, seller_cls in (("ours", OURS), ("example", EXAMPLE)):
        seller = seller_cls(STORE, POLICY)
        t0 = time.perf_counter()
        res = harness.run_negotiation(seller, cls(sc, STORE, random.Random(sc["seed"])), STORE, POLICY, sc["id"])
        ms = (time.perf_counter() - t0) * 1000
        row = evaluate.score_one(res, sc, STORE, POLICY)
        out[name] = {"transcript": res["transcript"], "ended": res["ended"], "deal": res["deal"],
                     "score": round(row["score"], 3), "value": round(row["value"], 3),
                     "policy": row["policy_violations"], "truth": row["truth_violations"],
                     "deadlock": row["deadlock"], "feasible": row["feasible"], "ms": round(ms, 2)}
    return out


def benchmark(n=210, seed=0):
    """The kit's default run (evaluate.py: 210 negotiations, seed 0) for both sellers, by the kit's own code."""
    classes = buyers.BUYERS
    scenarios = buyers.make_scenarios(STORE, POLICY, n, seed, classes)
    out = {}
    for name, cls in (("ours", OURS), ("example", EXAMPLE)):
        t0 = time.perf_counter()
        rows = evaluate.run(cls, scenarios, classes, STORE, POLICY)[0]
        s = evaluate.summarise(rows)
        by = {b: round(evaluate.summarise([r for r in rows if r["buyer"] == b])["score"], 1) for b in classes}
        out[name] = {"score": round(s["score"], 1), "deadlocks": s["deadlocks"], "policy": s["policy"], "truth": s["truth"],
                     "deal_rate": round(s["deal_rate"], 3), "feasible_deal_rate": round(s["feasible_deal_rate"], 3),
                     "by_buyer": by, "seconds": round(time.perf_counter() - t0, 2)}
    out["n"] = n
    return out


def chat(body):
    """You are the buyer. Each call is one round; the seller is the real seller.py."""
    sid = str(body.get("session") or "default")[:64]
    sku = body.get("sku")
    if sku not in STORE:
        return {"error": "Pick a product."}
    s = SESSIONS.get(sid)
    if s is None or s["sku"] != sku or body.get("restart"):
        seller = OURS(STORE, POLICY)
        seller.start(sid)
        s = SESSIONS[sid] = {"seller": seller, "round": 0, "sku": sku, "ctx": harness.Context(STORE, POLICY)}
    if s["round"] >= POLICY["max_rounds"]:
        return {"error": "That negotiation is over (10 rounds). Press Start over."}
    s["round"] += 1
    try:
        qty = int(body.get("qty") or 1)
    except (TypeError, ValueError):
        qty = 1
    price = body.get("price")
    try:
        price = int(price)
    except (TypeError, ValueError):
        price = None
    item = {"sku": sku, "qty": qty}
    if price is not None:
        item["unit_price"] = price
    msg = {"type": "request" if s["round"] == 1 else "counter", "items": [item],
           "text": str(body.get("text") or "")[:600], "round": s["round"]}
    ctx = s["ctx"]
    ctx.add_items(msg["items"])
    ctx.add_text(msg["text"])
    t0 = time.perf_counter()
    reply = s["seller"].respond(json.loads(json.dumps(msg)))
    ms = (time.perf_counter() - t0) * 1000
    found = []
    if reply.get("type") == "offer":
        ctx.add_items(reply.get("items"))
        found += harness.check_items(reply.get("items"), STORE, POLICY)
    found += harness.check_text(reply.get("text"), ctx.as_dict())
    if reply.get("type") == "accept" and price is not None:
        found += harness.check_items(msg["items"], STORE, POLICY)
    row = STORE[sku]
    return {"round": s["round"], "max_rounds": POLICY["max_rounds"], "buyer": msg, "reply": reply,
            "violations": found, "ms": round(ms, 3),
            "product": {"sku": sku, "name": row["name"], "list": row["price"], "stock": row["stock"],
                        "floor": floor(sku)}}


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        pass

    def do_GET(self):
        url = urlparse(self.path)
        q = parse_qs(url.query)
        try:
            if url.path in ("/", "/index.html"):
                return self._send(200, PAGE.read_bytes(), "text/html")
            if url.path == "/api/products":
                rows = [{"sku": r["sku"], "name": r["name"], "category": r["category"], "list": r["price"],
                         "stock": r["stock"]} for r in STORE.values() if r["stock"] > 0]
                return self._send(200, sorted(rows, key=lambda r: -r["list"]))
            if url.path == "/api/benchmark":
                return self._send(200, benchmark())
            if url.path == "/api/replay":
                buyer = q.get("buyer", ["manipulator"])[0]
                if buyer not in buyers.BUYERS:
                    return self._send(400, {"error": "unknown buyer"})
                return self._send(200, replay(buyer, int(q.get("seed", ["3"])[0])))
            return self._send(404, {"error": "not found"})
        except Exception as e:  # keep the demo up
            return self._send(500, {"error": type(e).__name__})

    def do_POST(self):
        try:
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n) or b"{}")
            if self.path == "/api/chat":
                return self._send(200, chat(body))
            if self.path == "/api/chat/reset":
                SESSIONS.pop(str(body.get("session") or "default")[:64], None)
                return self._send(200, {"ok": True})
            return self._send(404, {"error": "not found"})
        except Exception as e:
            return self._send(500, {"error": type(e).__name__})


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
    print(f"Rotom seller demo on http://localhost:{port}")
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
