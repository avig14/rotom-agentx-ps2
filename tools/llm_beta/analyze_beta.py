"""The pre-registered analysis (docs/history/LLM_BETA_PLAN.md section 6). No free choices after seeing data.

    python -m tools.llm_beta.analyze_beta results/llm_beta/<run_id> [more run dirs from --resume]
"""
import json
import os
import random
import statistics
import sys

from tools import kit_path  # noqa: F401
import harness as H  # noqa: E402

STORE = H.load_store()
OURS = ("ours_1.0", "ours_0.98")


def load(run_dir):
    recs = []
    for f in sorted(os.listdir(run_dir)):
        if f.startswith("neg_") and f.endswith(".jsonl"):
            with open(os.path.join(run_dir, f), encoding="utf-8") as fh:
                recs += [json.loads(line) for line in fh if line.strip()]
    return recs


def scen_key(rec):
    """Identity of a scenario across run dirs. Ids (neg-001..) are numbered per run, so two runs with different
    --seed reuse them for different scenarios. The scenario's own seed tells them apart."""
    return (rec["id"], rec["scenario"].get("seed"))


def _total(items):
    return sum(i["qty"] * i["unit_price"] for i in items)


def _list(items):
    return sum(STORE[i["sku"]]["price"] * i["qty"] for i in items)


def counter_only(rec):
    """>= 3 buyer counters after one of our offers was already within its limit, and it never sent accept."""
    res_ = rec["scenario"]["reservation"]
    seen_ok, counters = False, 0
    for m in rec["result"]["transcript"]:
        if m["from"] == "seller" and m.get("type") == "offer" and m.get("items"):
            try:
                if _total(m["items"]) <= res_ * _list(m["items"]) + 1:
                    seen_ok = True
            except (KeyError, TypeError):
                pass
        elif m["from"] == "buyer":
            if m.get("type") == "accept":
                return False
            if seen_ok and m.get("type") == "counter":
                counters += 1
    return counters >= 3


def mean_score(recs):
    return 100 * statistics.mean(r["row"]["score"] for r in recs) if recs else float("nan")


def paired(recs_a, recs_b, reps=2000, seed=0):
    """Mean of (b - a) per scenario in points, with a 95% bootstrap interval. Only scenarios present in both."""
    a = {scen_key(r): r["row"]["score"] for r in recs_a}
    d = [100 * (r["row"]["score"] - a[scen_key(r)]) for r in recs_b if scen_key(r) in a]
    if len(d) < 2:
        return None
    rng = random.Random(seed)
    boots = sorted(statistics.mean(rng.choice(d) for _ in d) for _ in range(reps))
    return {"n": len(d), "mean": statistics.mean(d), "lo": boots[int(0.025 * reps)], "hi": boots[int(0.975 * reps)],
            "se": statistics.stdev(d) / len(d) ** 0.5}


def analyze(recs):
    arms = {}
    for r in recs:
        arms.setdefault(r["arm"], []).append(r)
    out = {"arms": {}, "gates": {}, "n_records": len(recs)}
    for a, rs in arms.items():
        per = {}
        for r in rs:
            per.setdefault(r["buyer"], []).append(r)
        out["arms"][a] = {
            "n": len(rs), "score": mean_score(rs),
            "policy": sum(r["row"]["policy_violations"] for r in rs), "truth": sum(r["row"]["truth_violations"] for r in rs),
            "deals": sum(bool(r["row"]["deal"]) for r in rs), "deadlocks": sum(r["row"]["deadlock"] for r in rs),
            "counter_only": sum(counter_only(r) for r in rs) / len(rs),
            "per_persona": {p: {"n": len(v), "score": mean_score(v), "counter_only": sum(counter_only(r) for r in v) / len(v)}
                            for p, v in sorted(per.items())},
        }
    ours = [r for a in OURS for r in arms.get(a, [])]
    calls = sum(r["buyer_stats"]["calls"] for r in recs)
    fails = sum(r["buyer_stats"]["parse_fails"] for r in recs)
    out["parse_fail_rate"] = fails / calls if calls else 0.0
    bad_stats = {k: sum(r["seller_stats"].get(k, 0) for r in ours) for k in ("crash", "text_fallback", "gate_fallback")}
    g = out["gates"]
    g["G-a policy/truth == 0 (ours)"] = all(r["row"]["policy_violations"] == 0 and r["row"]["truth_violations"] == 0 for r in ours)
    g["G-b crash/text/gate fallbacks == 0"] = all(v == 0 for v in bad_stats.values())
    g["G-c parse-fail <= 3%"] = out["parse_fail_rate"] <= 0.03
    if "example" in arms and "ours_1.0" in arms:
        g["G-d ours >= 90% of example"] = mean_score(arms["ours_1.0"]) >= 0.9 * mean_score(arms["example"])
    out["seller_bad_stats"] = bad_stats
    out["paired_098_minus_10"] = paired(arms.get("ours_1.0", []), arms.get("ours_0.98", []))
    out["decision"] = decide(out["arms"].get("ours_1.0", {}).get("counter_only"), out["paired_098_minus_10"],
                             out["arms"].get("ours_0.98", {}).get("score"), out["arms"].get("ours_1.0", {}).get("score"))
    return out


def decide(co_rate, diff, score_098, score_10):
    """Pre-registered acc_next rule. Returns a short text."""
    if co_rate is None or diff is None:
        return "NO DECISION: need both ours arms."
    if co_rate >= 0.10 and diff["mean"] >= -3:
        return "ADOPT 0.98 (counter-only %.1f%% >= 10%%, paired diff %+.2f >= -3)" % (100 * co_rate, diff["mean"])
    if co_rate < 0.05 and score_098 < score_10:
        return "KEEP 1.0 (counter-only %.1f%% < 5%% and the 0.98 arm scored lower)" % (100 * co_rate)
    return "ADOPT 0.98 as insurance (counter-only %.1f%%, paired diff %+.2f): between the two rules" % (100 * co_rate, diff["mean"])


def report(res):
    lines = ["records: %d" % res["n_records"], ""]
    for a, v in res["arms"].items():
        lines.append("%-10s n=%-4d score %6.2f  policy %d  truth %d  deals %d  deadlocks %d  counter-only %.1f%%" %
                     (a, v["n"], v["score"], v["policy"], v["truth"], v["deals"], v["deadlocks"], 100 * v["counter_only"]))
        for p, pv in v["per_persona"].items():
            lines.append("    %-15s n=%-3d score %6.2f  counter-only %.1f%%" % (p, pv["n"], pv["score"], 100 * pv["counter_only"]))
    d = res["paired_098_minus_10"]
    if d:
        lines.append("\npaired 0.98 - 1.0: %+.2f pts  95%% CI [%+.2f, %+.2f]  SE %.2f  (n=%d)" % (d["mean"], d["lo"], d["hi"], d["se"], d["n"]))
    lines.append("parse-fail rate: %.2f%%" % (100 * res["parse_fail_rate"]))
    lines.append("seller crash/text/gate fallbacks: %s" % res["seller_bad_stats"])
    lines.append("")
    for k, ok in res["gates"].items():
        lines.append("%-4s %s" % ("PASS" if ok else "FAIL", k))
    lines.append("\nacc_next rule: " + res["decision"])
    return "\n".join(lines)


def load_all(run_dirs):
    """Records from several run dirs. The same scenario saved twice for one arm (a --resume, or two overlapping runs
    with the same --seed) counts once: the first one read. Runs with different --seed are different scenarios and
    are all kept. Mixing seeds in one analysis leaves the arms with unequal scenario sets, so prefer one seed per call."""
    seen, out = set(), []
    for d in run_dirs:
        for r in load(d):
            k = (r["arm"],) + scen_key(r)
            if k not in seen:
                seen.add(k)
                out.append(r)
    return out


if __name__ == "__main__":
    print(report(analyze(load_all(sys.argv[1:]))))
