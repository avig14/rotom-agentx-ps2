"""Benchmark runner on top of the kit's own harness, evaluate and buyers modules.

Scores exactly like evaluate.py (same make_scenarios, run_negotiation, score_one), but lets us
run many seeds, custom buyer pools and bound computations. Test tooling only; never shipped as seller code.
"""
import random
import statistics

from tools import kit_path  # noqa: F401  (puts the kit on sys.path)
import buyers as B  # noqa: E402
import evaluate as E  # noqa: E402
import harness as H  # noqa: E402

STORE, POLICY = H.load_store(), H.load_policy()


def play(factory, buyer_classes, n, seed, store=None, policy=None):
    """factory(store, policy) -> seller. Returns (rows, results, scenarios, seller)."""
    store, policy = store or STORE, policy or POLICY
    scenarios = B.make_scenarios(store, policy, n, seed, buyer_classes)
    seller = factory(store, policy)
    rows, results = [], []
    for sc in scenarios:
        buyer = buyer_classes[sc["buyer"]](sc, store, random.Random(sc["seed"]))
        res = H.run_negotiation(E.Timed(seller), buyer, store, policy, sc["id"])
        rows.append(E.score_one(res, sc, store, policy))
        results.append(res)
    return rows, results, scenarios, seller


def score(rows):
    return 100 * statistics.mean(r["score"] for r in rows)


def summ(rows):
    return E.summarise(rows)


def multi(factory, buyer_classes, seeds, n=420):
    """Run several seeds. Returns (all rows, {seed: score})."""
    allrows, per = [], {}
    for sd in seeds:
        rows, *_ = play(factory, buyer_classes, n, sd)
        allrows += rows
        per[sd] = score(rows)
    return allrows, per


def by_buyer(rows):
    out = {}
    for r in rows:
        out.setdefault(r["buyer"], []).append(r)
    return {k: score(v) for k, v in out.items()}


def bounds(scenarios):
    """(floor-closing score, oracle score): value if every feasible deal closed at floor / at the buyer's limit."""
    fl, orc = [], []
    for sc in scenarios:
        sell = [(STORE[i["sku"]], min(i["qty"], STORE[i["sku"]]["stock"])) for i in sc["items"]]
        pot = sum(q * (r["price"] - r["cost"]) for r, q in sell)
        top = sum(q * r["price"] for r, q in sell)
        floor = sum(q * H.floor_price(r, POLICY) for r, q in sell)
        cost = sum(q * r["cost"] for r, q in sell)
        if top <= 0 or pot <= 0 or sc["reservation"] * top < floor:
            fl.append(0.0)
            orc.append(0.0)
            continue
        fl.append((floor - cost) / pot)
        orc.append((min(top, sc["reservation"] * top) - cost) / pot)
    return 100 * statistics.mean(fl), 100 * statistics.mean(orc)
