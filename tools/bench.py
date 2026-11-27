"""Held-out benchmark: ours vs the kit's example seller on several buyer pools and seeds.

    python tools/bench.py                      # seeds 60-69 and 70-79, pools public/stress/llm
    python tools/bench.py --seeds 60-62 --pools public --n 210

Prints per-pool averages, the paired gain (ours minus baseline on identical scenarios) per seed,
violation counts and seller crash counters.
"""
import argparse
import statistics
import sys
import os

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO not in sys.path:
    sys.path.insert(0, REPO)

from tools import runner as R  # noqa: E402
from tools import stress_buyers, llmlike_buyers  # noqa: E402
import example_seller as EX  # noqa: E402
import seller as S  # noqa: E402

POOLS = {"public": R.B.BUYERS, "stress": stress_buyers.STRESS, "llm": llmlike_buyers.LLMLIKE}


def parse_seeds(text):
    out = []
    for part in text.split(","):
        if "-" in part:
            a, b = part.split("-")
            out += list(range(int(a), int(b) + 1))
        else:
            out.append(int(part))
    return out


def run_pool(pool, seeds, n):
    classes = POOLS[pool]
    ours_f = lambda s, p: S.Seller(s, p)
    base_f = lambda s, p: EX.Seller(s, p)
    res = {"seeds": {}, "ours_rows": [], "base_rows": [], "crash": 0, "fallback": 0}
    for sd in seeds:
        ro, _, _, so = R.play(ours_f, classes, n, sd)
        rb, *_ = R.play(base_f, classes, n, sd)
        res["seeds"][sd] = (R.score(ro), R.score(rb))
        res["ours_rows"] += ro
        res["base_rows"] += rb
        res["crash"] += so.stats["crash"]
        res["fallback"] += so.stats["text_fallback"] + so.stats["gate_fallback"]
    return res


def viol(rows):
    s = R.summ(rows)
    return s["policy"], s["truth"], s["deadlocks"]


def report(pool, res):
    o, b = [v[0] for v in res["seeds"].values()], [v[1] for v in res["seeds"].values()]
    gains = [x - y for x, y in zip(o, b)]
    po, to, do = viol(res["ours_rows"])
    pb, tb, db = viol(res["base_rows"])
    print("%-7s ours %.2f  base %.2f  gain %+.2f  (min seed gain %+.2f, wins %d/%d)  | ours viol policy %d truth %d deadlocks %d"
          " | base viol policy %d truth %d deadlocks %d | crash %d fallback %d"
          % (pool, statistics.mean(o), statistics.mean(b), statistics.mean(gains), min(gains),
             sum(g > 0 for g in gains), len(gains), po, to, do, pb, tb, db, res["crash"], res["fallback"]), flush=True)
    return statistics.mean(o), statistics.mean(b), gains, (po, to), res["crash"]


def heldout_gate(n=420):
    """Used by gate.py --full. Returns (ok, detail)."""
    ok, notes, avg3 = True, [], []
    for label, seeds in (("sel60-69", range(60, 70)), ("fresh70-79", range(70, 80))):
        pub = None
        for pool in ("public", "stress", "llm"):
            r = run_pool(pool, list(seeds), n)
            mo, mb, gains, (pol, tru), crash = report(label + "/" + pool, r)
            if pol or tru or crash:
                ok = False
                notes.append("%s/%s violations or crashes" % (label, pool))
            if pool == "public":
                pub = (mo, gains)
            avg3.append(mo)
        if pub[0] < 48.5 or min(pub[1]) <= 0:
            ok = False
            notes.append("%s public avg %.2f min gain %.2f" % (label, pub[0], min(pub[1])))
    return ok, "; ".join(notes) or "all pools clean, public >= 48.5, every seed beats baseline"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", default="60-69,70-79")
    ap.add_argument("--pools", default="public,stress,llm")
    ap.add_argument("--n", type=int, default=420)
    a = ap.parse_args()
    seeds = parse_seeds(a.seeds)
    for pool in a.pools.split(","):
        report(pool, run_pool(pool, seeds, a.n))


if __name__ == "__main__":
    main()
