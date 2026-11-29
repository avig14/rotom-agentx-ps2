"""The single check command. Prints a PASS/FAIL table; exit code 1 if anything fails.

    python tools/gate.py            # compliance, unit tests, kit run, determinism, workers, CLI, abstract length
    python tools/gate.py --full     # also held-out benchmark pools (slow)
    python tools/gate.py --fast     # skip the slow unit-test modules (equivalence, text, crash)

Run from the repo root (or anywhere). Set PYTHONDONTWRITEBYTECODE=1.
"""
import os
import re
import subprocess
import sys
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO not in sys.path:
    sys.path.insert(0, REPO)

from tools import kit_path  # noqa: E402

SLOW = {"tests.test_equivalence", "tests.test_text", "tests.test_crash"}
RESULTS = []


def record(name, ok, detail=""):
    RESULTS.append((name, ok, detail))
    print("%-34s %s  %s" % (name, "PASS" if ok else "FAIL", detail), flush=True)


def stage_compliance():
    from tools import compliance
    problems = compliance.check(os.path.join(REPO, "seller.py"))
    record("C6 compliance (3.9, stdlib)", not problems, "; ".join(problems[:3]))


def stage_unit(fast):
    import unittest
    names = sorted(f[:-3] for f in os.listdir(os.path.join(REPO, "tests")) if f.startswith("test_") and f.endswith(".py"))
    for n in names:
        mod = "tests." + n
        if fast and mod in SLOW:
            record("unit " + n, True, "skipped (--fast)")
            continue
        t0 = time.time()
        suite = unittest.defaultTestLoader.loadTestsFromName(mod)
        res = unittest.TextTestRunner(stream=open(os.devnull, "w"), verbosity=0).run(suite)
        ok = res.wasSuccessful()
        detail = "%d tests, %.1fs" % (res.testsRun, time.time() - t0)
        if not ok:
            first = (res.failures + res.errors)[0]
            detail += " | " + first[0].id() + ": " + first[1].strip().splitlines()[-1][:120]
        record("unit " + n, ok, detail)


def stage_kit():
    from tools import runner as R
    import evaluate as E
    import seller as S
    fs = lambda s, p: S.Seller(s, p)
    rows, _, scs, sl = R.play(fs, R.B.BUYERS, 210, 0)
    sm = R.summ(rows)
    sc = R.score(rows)
    record("C1 kit seed0 n=210 score", abs(sc - 51.45) < 0.02, "%.2f (expect 51.45, 28 Nov seller)" % sc)
    record("C1 deadlocks <= 1", sm["deadlocks"] <= 1, str(sm["deadlocks"]))
    record("C1 policy/truth = 0", sm["policy"] == 0 and sm["truth"] == 0, "%s/%s" % (sm["policy"], sm["truth"]))
    record("C1 seller crashes = 0", sl.stats["crash"] == 0 and sl.stats["text_fallback"] == 0,
           "crash=%d text_fallback=%d gate_fallback=%d" % (sl.stats["crash"], sl.stats["text_fallback"], sl.stats["gate_fallback"]))
    rows2, *_ = R.play(fs, R.B.BUYERS, 210, 0)
    record("C1 deterministic (2 runs)", [r["score"] for r in rows] == [r["score"] for r in rows2])

    scenarios = R.B.make_scenarios(R.STORE, R.POLICY, 210, 0, R.B.BUYERS)
    r1 = E.run(S.Seller, scenarios, R.B.BUYERS, R.STORE, R.POLICY, workers=1)[0]
    r8 = E.run(S.Seller, scenarios, R.B.BUYERS, R.STORE, R.POLICY, workers=8)[0]
    same = [(a["id"], a["score"]) for a in r1] == [(a["id"], a["score"]) for a in r8]
    record("D4 workers=8 equals workers=1", same)


def stage_cli():
    kit = kit_path.kit_dir()
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8")
    out = subprocess.run([sys.executable, os.path.join(kit, "evaluate.py"), "--seller", "seller.py", "--no-baseline",
                          "--n", "210", "--seed", "0"], cwd=REPO, env=env, capture_output=True, text=True,
                         encoding="utf-8", timeout=600).stdout
    m = re.search(r"SCORE\s+([\d.]+)", out)
    pol = re.search(r"policy violations\s+(\d+)", out)
    tru = re.search(r"truth violations\s+(\d+)", out)
    ok = bool(m and pol and tru and abs(float(m.group(1)) - 51.45) < 0.06 and pol.group(1) == "0" and tru.group(1) == "0")
    record("kit CLI evaluate.py seed0", ok, "score=%s policy=%s truth=%s" % (m and m.group(1), pol and pol.group(1), tru and tru.group(1)))
    stray = [f for f in os.listdir(kit) if f == "__pycache__"]
    record("kit folder untouched", not stray, ",".join(stray))


def stage_docs():
    """The organisers cap the abstract at 500 words. Whitespace-separated tokens, headings included."""
    try:
        with open(os.path.join(REPO, "ABSTRACT.md"), encoding="utf-8") as fh:
            words = len(fh.read().split())
    except OSError:
        record("E3 abstract <= 500 words", False, "ABSTRACT.md missing")
        return
    record("E3 abstract <= 500 words", words <= 500, "%d words" % words)


def stage_full():
    from tools import bench
    ok, detail = bench.heldout_gate()
    record("C2 held-out pools", ok, detail)


def main(argv):
    fast, full = "--fast" in argv, "--full" in argv
    t0 = time.time()
    stage_compliance()
    stage_unit(fast)
    stage_kit()
    stage_cli()
    stage_docs()
    if full:
        stage_full()
    bad = [r for r in RESULTS if not r[1]]
    print("\nGATE: %s  (%d checks, %d failed, %.0fs)" % ("PASS" if not bad else "FAIL", len(RESULTS), len(bad), time.time() - t0))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
