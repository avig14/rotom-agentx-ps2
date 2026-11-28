"""Paired analysis of live A/B runs (arms 'main' and 'new'). python ab_analyze.py <run_dir> [<run_dir> ...]"""
import collections
import json
import os
import random
import statistics
import sys


def load(d):
    out = {}
    for arm in ("main", "new"):
        p = os.path.join(d, "neg_%s.jsonl" % arm)
        if os.path.exists(p):
            for line in open(p, encoding="utf-8"):
                r = json.loads(line)
                out[(arm, r["id"])] = r
    return out


def boot(v, n=4000, seed=0):
    rng = random.Random(seed)
    m = sorted(statistics.mean(rng.choices(v, k=len(v))) for _ in range(n))
    return m[int(0.025 * n)], m[int(0.975 * n) - 1]


allp = []
for d in sys.argv[1:]:
    recs = load(d)
    ids = sorted({i for a, i in recs if ("main", i) in recs and ("new", i) in recs})
    pairs = [(recs[("main", i)], recs[("new", i)]) for i in ids]
    allp += [(os.path.basename(d), a, b) for a, b in pairs]
    if not pairs:
        print(d, "no pairs yet")
        continue
    diffs = [100 * (b["row"]["score"] - a["row"]["score"]) for a, b in pairs]
    lo, hi = boot(diffs)
    sm = 100 * statistics.mean(a["row"]["score"] for a, _ in pairs)
    sn = 100 * statistics.mean(b["row"]["score"] for _, b in pairs)
    viol = sum(b["row"]["policy_violations"] + b["row"]["truth_violations"] for _, b in pairs)
    print("%s: %d pairs  main %.2f  new %.2f  diff %+.2f [95%% CI %+.2f, %+.2f]  better %d worse %d same %d  new violations %d"
          % (os.path.basename(d), len(pairs), sm, sn, statistics.mean(diffs), lo, hi,
             sum(x > 1e-9 for x in diffs), sum(x < -1e-9 for x in diffs), sum(abs(x) <= 1e-9 for x in diffs), viol))
    by = collections.defaultdict(list)
    for a, b in pairs:
        by[a["buyer"]].append(100 * (b["row"]["score"] - a["row"]["score"]))
    print("   by persona: " + ", ".join("%s %+.1f (n=%d)" % (k, statistics.mean(v), len(v)) for k, v in sorted(by.items())))
    ended = collections.Counter((a["row"]["ended"], b["row"]["ended"]) for a, b in pairs if a["row"]["ended"] != b["row"]["ended"])
    print("   outcome changes main->new: " + ", ".join("%s->%s %d" % (k[0], k[1], n) for k, n in ended.most_common()))
if len(sys.argv) > 2 and allp:
    diffs = [100 * (b["row"]["score"] - a["row"]["score"]) for _, a, b in allp]
    lo, hi = boot(diffs)
    print("POOLED: %d pairs  diff %+.2f [95%% CI %+.2f, %+.2f]" % (len(diffs), statistics.mean(diffs), lo, hi))
