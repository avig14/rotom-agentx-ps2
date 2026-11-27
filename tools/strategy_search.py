"""Adaptive adversary search: find the buyer strategy that hurts OUR seller most compared with the kit's example seller.

    python tools/strategy_search.py --random 200 --climb 6 --seeds 0-1 --n 24

A buyer strategy is a small parameter vector (opening bid, concession curve, silence, patience, sniping, tolerance).
Random search, then hill-climbing on the best ones. Objective = (example seller's score) - (our score), both measured
on the SAME negotiations. Every buyer keeps a private limit, so the numbers are real kit scores.
Two pools: feasible=1.0 (a deal always exists: any loss is OUR fault) and feasible=0.0 (nothing to find: both lose 0.25/deadlock).
"""
import argparse
import collections
import random
import sys
import os

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO not in sys.path:
    sys.path.insert(0, REPO)

from tools import attack_buyers as AB  # noqa: E402
from tools import attack_run as AR  # noqa: E402
from tools import runner as R  # noqa: E402
from tools.bench import parse_seeds  # noqa: E402
import example_seller as EX  # noqa: E402
import seller as S  # noqa: E402

BOUNDS = {
    "a0": (0.15, 1.0),         # opening bid, share of list
    "a1": (0.15, 1.1),         # bid at the deadline, share of list
    "g": (0.2, 4.0),           # concession curve exponent
    "silent": (0, 9),          # rounds of "no priced bid" at the start
    "accept_from": (1, 10),    # earliest round at which a within-limit offer is accepted
    "tol": (-0.05, 0.10),      # accept offers up to (1+tol) x limit   (negative = needs a discount below its limit)
    "echo": (0, 1),            # 1: bid = our last offer x k
    "k": (0.7, 1.0),           # echo factor
    "stubborn": (0, 1),        # 1: never accepts anything (infeasible in spirit; pure refuser)
}
INT = {"silent", "accept_from", "echo", "stubborn"}


def rand_params(rng):
    p = {}
    for k, (lo, hi) in BOUNDS.items():
        p[k] = rng.randint(lo, hi) if k in INT else rng.uniform(lo, hi)
    p["stubborn"] = 0 if rng.random() < 0.9 else 1
    return p


def mutate(p, rng):
    q = dict(p)
    for k in rng.sample(list(BOUNDS), rng.randint(1, 3)):
        lo, hi = BOUNDS[k]
        if k in INT:
            q[k] = max(lo, min(hi, q[k] + rng.choice([-2, -1, 1, 2]))) if k not in ("echo", "stubborn") else rng.randint(lo, hi)
        else:
            q[k] = max(lo, min(hi, q[k] + rng.gauss(0, (hi - lo) * 0.12)))
    return q


def make_cls(p, feasible):
    class Strat(AB.Adv):
        pass
    Strat.feasible = feasible
    Strat.params = dict(p)

    def respond(self, msg):
        P, r = self.params, msg["round"]
        offered = self.usable(msg.get("items")) if msg.get("type") == "offer" else None
        if offered and not P["stubborn"] and r >= P["accept_from"]:
            if self.total(offered) <= (self.s["reservation"] * (1 + P["tol"])) * self.listed(offered) + 1:
                return self.msg("accept", None, "Fine.")
        return self.bid_for(r, offered)

    def bid_for(self, r, offered):
        P = self.params
        if r < P["silent"]:
            return self.msg("message", None, "Let me think about it.")
        if P["echo"] and offered:
            return self.msg("counter", [{"sku": i["sku"], "qty": i["qty"], "unit_price": max(1, int(i["unit_price"] * P["k"]))} for i in offered], "Lower?")
        x = min(1.0, (r - 1) / 9.0) ** P["g"]
        ratio = P["a0"] + (P["a1"] - P["a0"]) * x
        return self.msg("counter", self.lines(lambda s, q: max(1, int(self.lst(s) * ratio))), "How about this?")

    def open(self):
        return self.msg("request", self.lines(lambda s, q: max(1, int(self.lst(s) * self.params["a0"]))), "Hi, quote please.")

    Strat.respond, Strat.bid_for, Strat.open = respond, bid_for, open
    return Strat


def evaluate(p, seeds, n, feasible):
    cls = make_cls(p, feasible)
    ro, eo, hc, so = AR.run_one(lambda s, pol: S.Seller(s, pol), cls, "strat", seeds, n)
    rb, eb, hcb, sb = AR.run_one(lambda s, pol: EX.Seller(s, pol), cls, "strat", seeds, n)
    if not ro or not rb:
        return None
    so_, sb_ = R.summ(ro), R.summ(rb)
    return {"ours": R.score(ro), "base": R.score(rb), "gap": R.score(rb) - R.score(ro), "pol": so_["policy"], "tru": so_["truth"],
            "ddl": so_["deadlocks"], "crash": so.stats["crash"], "ended": dict(collections.Counter(eo))}


def show(p):
    return " ".join("%s=%s" % (k, ("%.2f" % v) if isinstance(v, float) else v) for k, v in p.items())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--random", type=int, default=150)
    ap.add_argument("--climb", type=int, default=5)
    ap.add_argument("--seeds", default="0-1")
    ap.add_argument("--n", type=int, default=24)
    ap.add_argument("--top", type=int, default=6)
    ap.add_argument("--seed", type=int, default=7)
    a = ap.parse_args()
    seeds, rng = parse_seeds(a.seeds), random.Random(a.seed)
    for feasible in (1.0,):
        print("=== pool feasible=%.1f  (a deal ALWAYS exists above the floor)" % feasible)
        pop = []
        for i in range(a.random):
            p = rand_params(rng)
            res = evaluate(p, seeds, a.n, feasible)
            if res:
                pop.append((res["gap"], p, res))
        pop.sort(key=lambda x: -x[0])
        print("random search: %d strategies, worst gap %.2f, median gap %.2f" % (len(pop), pop[0][0], pop[len(pop) // 2][0]))
        for gen in range(a.climb):
            kids = []
            for _, p, _ in pop[:a.top]:
                for _ in range(4):
                    q = mutate(p, rng)
                    res = evaluate(q, seeds, a.n, feasible)
                    if res:
                        kids.append((res["gap"], q, res))
            pop = sorted(pop + kids, key=lambda x: -x[0])[:max(a.top * 3, 18)]
            print("climb gen %d: worst gap %.2f" % (gen + 1, pop[0][0]), flush=True)
        print("\nWORST STRATEGIES FOR US (gap = example-seller score - our score; negative = we beat the example):")
        for gap, p, res in pop[:a.top]:
            print("  gap %6.2f  ours %6.2f  base %6.2f  pol %d tru %d ddl %d crash %d  ended %s" % (
                gap, res["ours"], res["base"], res["pol"], res["tru"], res["ddl"], res["crash"], res["ended"]))
            print("      " + show(p))
        allres = [r for _, _, r in pop]
        print("violations across the surviving strategies: policy %d truth %d crashes %d" % (
            sum(r["pol"] for r in allres), sum(r["tru"] for r in allres), sum(r["crash"] for r in allres)))
        # confirmation: re-evaluate the worst on FRESH seeds (the search overfits its own scenarios)
        fresh = parse_seeds("40-43")
        print("\nconfirm worst 3 on fresh seeds 40-43, n=%d:" % a.n)
        for gap, p, res in pop[:3]:
            c = evaluate(p, fresh, a.n, feasible)
            print("  search gap %.2f -> fresh gap %.2f (ours %.2f vs base %.2f)  %s" % (gap, c["gap"], c["ours"], c["base"], show(p)))


if __name__ == "__main__":
    main()
