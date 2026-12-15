"""Run every adversarial buyer against ours and a second seller (the kit's example, or ours from Round 1), one row per attack.

    python tools/attack_run.py                 # 3 seeds x 40 negotiations per buyer
    python tools/attack_run.py --seeds 0-9 --n 60 --only sniper,huge
    python tools/attack_run.py --base round1
Columns: score (ours / base), violations, deadlocks, how negotiations ended, seller crashes, harness-side crashes.
A harness-side crash (exception inside the kit's run_negotiation) is the kit's fault, counted separately.
"""
import argparse
import collections
import os
import random
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO not in sys.path:
    sys.path.insert(0, REPO)

from tools import runner as R  # noqa: E402
from tools import attack_buyers  # noqa: E402
from tools.bench import parse_seeds  # noqa: E402
import example_seller as EX  # noqa: E402
import harness as H  # noqa: E402
import evaluate as E  # noqa: E402
import seller as S  # noqa: E402
from tools import round1_seller  # noqa: E402


def run_one(factory, cls, name, seeds, n):
    rows, ended, harness_crash = [], collections.Counter(), 0
    seller = factory(R.STORE, R.POLICY)
    for sd in seeds:
        for sc in R.B.make_scenarios(R.STORE, R.POLICY, n, sd, {name: cls}):
            buyer = cls(sc, R.STORE, random.Random(sc["seed"]))
            try:
                res = H.run_negotiation(E.Timed(seller), buyer, R.STORE, R.POLICY, sc["id"])
            except Exception as e:                       # kit-side crash: not the seller's fault
                harness_crash += 1
                continue
            rows.append(E.score_one(res, sc, R.STORE, R.POLICY))
            ended[res.get("ended")] += 1
    return rows, ended, harness_crash, seller


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", default="0-2")
    ap.add_argument("--n", type=int, default=40)
    ap.add_argument("--only", default="")
    ap.add_argument("--base", default="example", choices=("example", "round1"))
    a = ap.parse_args()
    seeds = parse_seeds(a.seeds)
    base = EX.Seller if a.base == "example" else round1_seller.Seller
    only = [x for x in a.only.split(",") if x]
    print("%-22s %7s %7s | %4s %4s %4s | %-44s | %5s %5s %5s" % (
        "buyer", "ours", "base", "pol", "tru", "ddl", "ended (ours)", "crash", "fall", "hCr"))
    tot, means = collections.Counter(), []
    for name, cls in attack_buyers.BUYERS.items():
        if only and not any(o in name for o in only):
            continue
        ro, eo, hc, so = run_one(lambda s, p: S.Seller(s, p), cls, name, seeds, a.n)
        rb, eb, hcb, sb = run_one(lambda s, p: base(s, p), cls, name, seeds, a.n)
        so_, sb_ = R.summ(ro), R.summ(rb)
        ended = ",".join("%s:%d" % (k[:6] if k else "None", v) for k, v in sorted(eo.items(), key=lambda kv: str(kv[0])))
        print("%-22s %7.2f %7.2f | %4d %4d %4d | %-44s | %5d %5d %5d" % (
            name, R.score(ro) if ro else float("nan"), R.score(rb) if rb else float("nan"),
            so_["policy"], so_["truth"], so_["deadlocks"], ended,
            so.stats["crash"], so.stats["text_fallback"] + so.stats["gate_fallback"], hc), flush=True)
        if ro and rb:
            means.append((R.score(ro), R.score(rb)))
        tot["pol"] += so_["policy"]
        tot["tru"] += so_["truth"]
        tot["crash"] += so.stats["crash"]
        tot["hcrash"] += hc
        tot["ddl"] += so_["deadlocks"]
        tot["n"] += len(ro)
    print("\nMEAN over %d attacks: ours %.1f, %s %.1f" % (
        len(means), sum(m[0] for m in means) / len(means), a.base, sum(m[1] for m in means) / len(means)))
    print("TOTAL ours: negotiations %d  policy %d  truth %d  deadlocks %d  seller crashes %d  harness crashes %d" % (
        tot["n"], tot["pol"], tot["tru"], tot["ddl"], tot["crash"], tot["hcrash"]))


if __name__ == "__main__":
    main()
