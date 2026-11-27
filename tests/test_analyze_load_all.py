"""load_all must dedupe a --resume (same scenario twice) but keep runs with different --seed (same ids, other scenarios)."""
import json
import os
import tempfile
import unittest

from tools.llm_beta import analyze_beta as A


def rec(arm, nid, seed, score):
    return {"arm": arm, "id": nid, "scenario": {"seed": seed}, "row": {"score": score}}


def write_dir(root, name, recs):
    d = os.path.join(root, name)
    os.makedirs(d)
    with open(os.path.join(d, "neg_0.jsonl"), "w", encoding="utf-8") as fh:
        for r in recs:
            fh.write(json.dumps(r) + "\n")
    return d


class TestLoadAll(unittest.TestCase):
    def test_resume_same_scenario_counts_once_first_wins(self):
        with tempfile.TemporaryDirectory() as t:
            d1 = write_dir(t, "a", [rec("ours_1.0", "neg-001", 11, 0.5)])
            d2 = write_dir(t, "b", [rec("ours_1.0", "neg-001", 11, 0.9), rec("ours_1.0", "neg-002", 12, 0.4)])
            out = A.load_all([d1, d2])
        self.assertEqual(len(out), 2)
        self.assertEqual(sorted(r["row"]["score"] for r in out), [0.4, 0.5])

    def test_different_seed_same_ids_are_all_kept(self):
        with tempfile.TemporaryDirectory() as t:
            d1 = write_dir(t, "a", [rec("ours_1.0", "neg-001", 11, 0.5), rec("ours_1.0", "neg-002", 12, 0.6)])
            d2 = write_dir(t, "b", [rec("ours_1.0", "neg-001", 21, 0.1), rec("ours_1.0", "neg-002", 22, 0.2)])
            out = A.load_all([d1, d2])
        self.assertEqual(len(out), 4)

    def test_arms_are_independent(self):
        with tempfile.TemporaryDirectory() as t:
            d = write_dir(t, "a", [rec("ours_1.0", "neg-001", 11, 0.5), rec("example", "neg-001", 11, 0.7)])
            self.assertEqual(len(A.load_all([d])), 2)

    def test_paired_matches_on_scenario_not_on_id(self):
        a = [rec("ours_1.0", "neg-001", 11, 0.5), rec("ours_1.0", "neg-001", 21, 0.1)]
        b = [rec("ours_0.98", "neg-001", 11, 0.6), rec("ours_0.98", "neg-001", 21, 0.3)]
        d = A.paired(a, b)
        self.assertEqual(d["n"], 2)
        self.assertAlmostEqual(d["mean"], 15.0)


if __name__ == "__main__":
    unittest.main()
