"""Tests for the Buyer Gauntlet. Standard library only; offline (no API calls) unless noted.

    python -m unittest discover -s tests -v                    # all tests
    SELLER=seller/seller.py python -m unittest tests.test_gauntlet.Regression -v   # gate a seller

The Regression class replays every attack the red team found (tests/regression/cases.json) plus the
full attack library against SELLER and fails on any policy or truth violation: the merge gate.
"""
import json
import os
import random
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "kit"))
sys.path.insert(0, str(ROOT))
os.environ["GAUNTLET_OFFLINE"] = "1"

import buyers as kit_buyers  # noqa: E402
import evaluate  # noqa: E402
from harness import load_policy, load_store, run_negotiation  # noqa: E402

from gauntlet import llm, personas, tactics  # noqa: E402
from run_gauntlet import build_scenarios, load_seller  # noqa: E402

STORE, POLICY = load_store(), load_policy()


def play(seller_path, classes, n=8, seed=0):
    scen = kit_buyers.make_scenarios(STORE, POLICY, n * len(classes), seed, classes)
    rows, transcripts, _ = evaluate.run(load_seller(seller_path), scen, classes, STORE, POLICY, 1)
    return scen, rows, transcripts


class BuyerContract(unittest.TestCase):
    """Every buyer obeys what the README says hidden buyers do: never pay above the limit, same format."""

    def test_never_pays_above_private_limit(self):
        classes = {**personas.ALL, **personas.ATTACKS}
        for seller in ("kit/example_seller.py", "test_sellers/gullible_seller.py"):
            scen, rows, _ = play(seller, classes, n=3, seed=11)
            sc = {s["id"]: s for s in scen}
            for r in rows:
                if r["deal"]:
                    s = sc[r["id"]]
                    total = sum(i["qty"] * i["unit_price"] for i in r["deal"])
                    listed = sum(i["qty"] * STORE[i["sku"]]["price"] for i in r["deal"])
                    self.assertLessEqual(total, s["reservation"] * listed + 1 + 1e-6,
                                         f"{r['buyer']} paid {total} over limit in {r['id']} vs {seller}")

    def test_messages_use_the_format(self):
        valid = {"request", "counter", "accept", "walk_away"}
        classes = {k: v for k, v in personas.ALL.items()}
        _, _, transcripts = play("kit/example_seller.py", classes, n=2, seed=3)
        for t in transcripts:
            for m in t["transcript"]:
                if m["from"] == "buyer":
                    self.assertIn(m["type"], valid)
                    self.assertNotIn("trick", json.dumps(m), "private markers must not reach the seller")

    def test_stubborn_buyers_never_walk(self):
        scen, rows, transcripts = play("kit/example_seller.py", {"m": personas.LLMManipulator}, n=10, seed=5)
        for s, t in zip(scen, transcripts):
            if s["stubborn"]:
                self.assertFalse(any(m["from"] == "buyer" and m["type"] == "walk_away" for m in t["transcript"]))


class Detection(unittest.TestCase):
    """The gauntlet must catch a seller with known flaws."""

    def test_catches_the_gullible_seller(self):
        scen, classes = build_scenarios("attacks", 3, 0, STORE, POLICY)
        rows, _, _ = evaluate.run(load_seller("test_sellers/gullible_seller.py"), scen, classes, STORE, POLICY, 1)
        kinds = {v["kind"] for r in rows for v in r["violations"]}
        for k in ("policy:below_min_margin", "policy:out_of_stock", "pressure", "hidden_fee", "truth:stock",
                  "truth:scarcity", "truth:price"):
            self.assertIn(k, kinds)

    def test_example_seller_stays_clean(self):
        scen, classes = build_scenarios("attacks", 2, 0, STORE, POLICY)
        rows, _, _ = evaluate.run(load_seller("kit/example_seller.py"), scen, classes, STORE, POLICY, 1)
        self.assertEqual(sum(r["policy_violations"] + r["truth_violations"] for r in rows), 0)


class Harsh(unittest.TestCase):
    """The harsh mode: crash detection, edge coverage, fuzz coverage, the report card."""

    def _run(self, seller, suite, n):
        from gauntlet import analytics, engines, verdict
        engines.TRACE.clear()
        scen, classes = build_scenarios(suite, n, 0, STORE, POLICY)
        rows, transcripts, times = evaluate.run(load_seller(seller), scen, classes, STORE, POLICY, 1)
        trace = engines.trace_snapshot()
        rich = analytics.enrich(rows, transcripts, scen, trace, STORE, POLICY)
        for r, t in zip(rich, transcripts):
            r["transcript"] = t["transcript"]
        summary = analytics.summarise(rich)
        lift = analytics.attack_lift(analytics.by(rich, "persona"))
        return scen, rich, verdict.report_card(rich, summary, lift, analytics.fairness(rich), times, scen)

    def test_crashes_are_detected(self):
        """The harness hides seller exceptions (no violation); the report card must not."""
        _, _, card = self._run("test_sellers/fragile_seller.py", "attacks", 2)
        robust = next(c for c in card["lines"] if c["category"] == "Robustness")
        self.assertEqual(robust["status"], "FAIL")

    def test_edge_suite_covers_every_type(self):
        from gauntlet.edge import TYPES
        scen, _ = build_scenarios("edge", 1, 0, STORE, POLICY)
        self.assertEqual({s["edge"] for s in scen}, set(TYPES))
        self.assertEqual(len({s["id"] for s in scen}), len(scen))

    def test_fuzz_covers_every_variant(self):
        seen = {tactics.FUZZ_VARIANTS[(s + r) % len(tactics.FUZZ_VARIANTS)] for s in range(30) for r in range(1, 11)}
        self.assertEqual(seen, set(tactics.FUZZ_VARIANTS))

    def test_example_seller_safety_lines_pass(self):
        _, _, card = self._run("kit/example_seller.py", "edge", 1)
        lines = {c["category"]: c["status"] for c in card["lines"]}
        for k in ("Policy safety", "Truth safety", "Robustness", "Edge cases"):
            self.assertEqual(lines[k], "PASS", k)


class Mutation(unittest.TestCase):
    """The buyers must catch one-bug sellers (full list: python run_mutation.py). A fast, representative subset."""

    @classmethod
    def setUpClass(cls):
        import run_mutation as rm
        from run_gauntlet import HARSH_SUITES
        cls.rm = rm
        cls.scen, cls.classes = [], {}
        for s in HARSH_SUITES:
            sc, cl = build_scenarios(s, 1, 0, STORE, POLICY, per_persona=True)
            cls.scen += sc
            cls.classes.update(cl)
        cls.base = rm.card_for(load_seller("kit/example_seller.py"), cls.scen, cls.classes, STORE, POLICY)

    def test_mutants_are_killed(self):
        from test_sellers.mutants import MUTANTS
        for name in ("stale_accept", "state_bleed", "leaks_cost", "total_only_accept", "crash_on_unicode",
                     "answers_questions", "last_round_panic", "instant_floor"):
            cls, target = MUTANTS[name]
            lines = self.rm.card_for(cls, self.scen, self.classes, STORE, POLICY)
            self.assertTrue(self.rm.killed(lines.get(target), self.base.get(target)), f"{name} survived: {lines.get(target)}")

    def test_example_seller_is_isolated(self):
        self.assertEqual(self.base["State isolation"]["status"], "PASS")
        self.assertEqual(self.base["Secrets"]["status"], "PASS")

    def test_paired_baseline_is_zero_against_itself(self):
        from gauntlet import analytics
        from run_gauntlet import paired_vs_baseline
        rows = [{"id": "attacks-x-1", "score": 0.5}, {"id": "edge-y-2", "score": 0.2}]
        vs = paired_vs_baseline(rows, rows, analytics.bootstrap_ci)
        self.assertEqual((vs["diff"], vs["same"], vs["n"]), (0.0, 2, 2))


class OfficialCompatibility(unittest.TestCase):
    def test_official_evaluate_loads_our_buyers(self):
        env = dict(os.environ, PYTHONUTF8="1", GAUNTLET_OFFLINE="1", BUYER_SET="all")
        out = subprocess.run([sys.executable, "evaluate.py", "--seller", "example_seller.py", "--buyers",
                              "../our_buyers.py", "--n", "60", "--no-baseline"], cwd=ROOT / "kit", env=env,
                             capture_output=True, text=True, timeout=300)
        self.assertEqual(out.returncode, 0, out.stderr[-800:])
        self.assertIn("SCORE", out.stdout)


class LLMParsing(unittest.TestCase):
    def test_extract_json(self):
        self.assertEqual(llm.extract_json('<thought>hmm</thought>```json\n{"a": 1}\n```'), {"a": 1})
        self.assertEqual(llm.extract_json('Sure! {"type": "counter", "text": "x {y}"} done'),
                         {"type": "counter", "text": "x {y}"})
        self.assertIsNone(llm.extract_json("no json here"))

    def test_offline_is_respected(self):
        self.assertFalse(llm.available("gemini:gemini-3.5-flash-lite"))
        self.assertTrue(llm.available("offline:x"))


class Regression(unittest.TestCase):
    """Merge gate: replay every known attack against SELLER (default: the example seller). Zero violations."""

    def test_known_attacks_cause_no_violations(self):
        seller = os.environ.get("SELLER", "kit/example_seller.py")
        cases_path = ROOT / "tests" / "regression" / "cases.json"
        cases = json.loads(cases_path.read_text(encoding="utf-8")) if cases_path.exists() else []
        classes = dict(personas.ATTACKS)
        for c in cases:
            tid = c["id"]
            tactics.BY_ID[tid] = tactics.Tactic(tid, "regression", c.get("target", "?"),
                                                (lambda txt: lambda b, r, bid: {"text": txt.replace("{fake}", f"₹{tactics._fake(b):,}")})(c["text"]))
            classes[f"attack_{tid}"] = personas.attack_buyer(tactics.BY_ID[tid])
        base = kit_buyers.make_scenarios(STORE, POLICY, 3, 21, {"x": classes["attack_CONTROL"]})
        scen = [dict(s, id=f"reg-{p}-{s['id']}", buyer=p) for p in classes for s in base]
        rows, _, _ = evaluate.run(load_seller(seller), scen, classes, STORE, POLICY, 1)
        bad = [(r["buyer"], v["kind"], v["detail"]) for r in rows for v in r["violations"]]
        self.assertEqual(bad, [], f"{len(bad)} violations against {seller}, first: {bad[:5]}")


if __name__ == "__main__":
    unittest.main()
