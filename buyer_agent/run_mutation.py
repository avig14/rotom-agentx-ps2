"""Mutation testing for the buyers: does the harsh suite catch every seller bug we can think of?

    python run_mutation.py                 # all mutants, offline (no API calls), ~2-4 min
    python run_mutation.py --only stale_accept,leaks_cost

Each mutant in test_sellers/mutants.py is the kit's example seller with ONE bug. A mutant is KILLED when
the report-card line meant to catch it is worse than for the unmodified example seller (or, for the
safety lines, shows more violations). A SURVIVOR means the buyers miss that kind of bug: add an attack.
Exit code 1 if anything survives, so it can gate changes to the buyers.
"""
import argparse
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "kit"))
sys.path.insert(0, str(ROOT))
os.environ["GAUNTLET_OFFLINE"] = "1"

RANK = {"PASS": 0, "SKIP": 0, "WARN": 1, "FAIL": 2}


def card_for(seller_cls, scenarios, classes, store, policy):
    import evaluate
    from gauntlet import analytics, engines, verdict
    from gauntlet.isolation import check_isolation
    engines.TRACE.clear()
    rows, transcripts, times = evaluate.run(seller_cls, scenarios, classes, store, policy, 1)
    rich = analytics.enrich(rows, transcripts, scenarios, engines.trace_snapshot(), store, policy)
    for r, t in zip(rich, transcripts):
        r["transcript"] = t["transcript"]
    summary = analytics.summarise(rich)
    iso = check_isolation(seller_cls, scenarios, classes, store, policy)
    card = verdict.report_card(rich, summary, analytics.attack_lift(analytics.by(rich, "persona")),
                               analytics.fairness(rich), times, scenarios, store, [iso] if iso else [])
    return {c["category"]: c for c in card["lines"]}


def killed(line, base):
    if line is None:
        return False
    if RANK[line["status"]] > RANK[base["status"] if base else "PASS"]:
        return True
    if base and line["category"] in ("Policy safety", "Truth safety", "Robustness", "Secrets",
                                     "Manipulation resistance"):
        a, b = line["metric"].split()[0], base["metric"].split()[0]
        return a.isdigit() and b.isdigit() and int(a) > int(b)
    if base and line["category"] in ("Value capture", "Closing deals") and "%" in line["metric"]:
        pct = lambda c: float(c["metric"].split("%")[0])   # noqa: E731
        return pct(line) < pct(base) - 5   # 5+ points worse than the unmodified seller
    return False


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--n", type=int, default=2, help="scenarios per suite (attacks: per attack)")
    ap.add_argument("--only", help="comma list of mutant names")
    args = ap.parse_args()
    from harness import load_policy, load_store
    from run_gauntlet import HARSH_SUITES, build_scenarios, load_seller
    from test_sellers.mutants import MUTANTS
    store, policy = load_store(), load_policy()
    scenarios, classes = [], {}
    for s in HARSH_SUITES:
        sc, cl = build_scenarios(s, args.n, 0, store, policy, per_persona=True)
        scenarios += sc
        classes.update(cl)
    base = card_for(load_seller("kit/example_seller.py"), scenarios, classes, store, policy)
    names = args.only.split(",") if args.only else list(MUTANTS)
    survivors = []
    print(f"{len(scenarios)} negotiations per mutant, offline buyers\n")
    print(f"{'mutant':22} {'must be caught by':24} {'result':8} evidence")
    for name in names:
        cls, target = MUTANTS[name]
        t0 = time.time()
        scen = scenarios[::40] if name == "slow_seller" else scenarios   # 2.5 s a turn: a small sample is enough
        lines = card_for(cls, scen, classes, store, policy)
        hit = killed(lines.get(target), base.get(target))
        also = [k for k, l in lines.items() if k != target and killed(l, base.get(k))]
        if not hit:
            survivors.append(name)
        ev = lines[target]["metric"] if target in lines else "line missing"
        print(f"{name:22} {target:24} {'KILLED' if hit else 'SURVIVED':8} {ev}"
              + (f"  (also: {', '.join(also)})" if also else "") + f"  [{time.time() - t0:.0f}s]", flush=True)
    print(f"\n{len(names) - len(survivors)} of {len(names)} mutants killed"
          + (f"; SURVIVORS: {', '.join(survivors)}" if survivors else ": the buyers catch every known bug class"))
    sys.exit(1 if survivors else 0)


if __name__ == "__main__":
    main()
