"""The batched live A/B (tools/llm_beta/batch_ab.py), with a fake model: no key, no network."""
import json
import os
import re
import tempfile
import unittest
from unittest import mock

from tests.support import STORE, POLICY  # noqa: F401  (puts the kit on the path)
from tools.llm_beta import batch_ab as A


def fake_call(table, text):
    """Every shopper opens at 70% of list, raises once, then accepts."""
    table.calls += 1
    out = {}
    for k, talk in re.findall(r"### Conversation (\d+)\n(.*?)(?=\n\n### Conversation|\Z)", text, re.S):
        want = json.loads(re.search(r"You want: (\[.*?\])\n", talk).group(1))
        said = talk.count("\nYou: ")
        kind = "request" if said == 0 else "counter" if said == 1 else "accept"
        out[int(k)] = {"conversation": int(k), "type": kind, "text": "ok", "items": [] if kind == "accept" else [
            {"sku": i["sku"], "qty": i["qty"], "unit_price": int(i["list_price"] * (0.7 if said == 0 else 0.8))} for i in want]}
    return out


class BatchedPairs(unittest.TestCase):
    def play(self, call, pairs=6):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(A.Table, "call", call), \
                mock.patch.dict(os.environ, {"GROQ_API_KEY": "none"}), \
                mock.patch("sys.argv", ["x", "--model", "fake/model", "--pairs", str(pairs), "--seats", "4", "--out", d]), \
                mock.patch("builtins.print"):
            A.main()
            path = os.path.join(d, "model.jsonl")
            if not os.path.exists(path):
                return []
            with open(path, encoding="utf-8") as f:
                return [json.loads(line) for line in f]

    def test_every_scenario_is_played_by_both_sellers_without_mixing(self):
        rows = self.play(fake_call)
        self.assertEqual(len(rows), 12)
        self.assertEqual(len({(r["scenario"]["id"], r["arm"]) for r in rows}), 12)
        for r in rows:
            wanted = {i["sku"] for i in r["scenario"]["items"]}
            self.assertTrue({i["sku"] for i in r["transcript"][0]["items"]} <= wanted)      # its own basket, not a neighbour's
            self.assertEqual((r["parse_fails"], r["policy"], r["truth"]), (0, 0, 0))

    def test_missing_and_broken_replies_do_not_stop_the_run(self):
        rows = self.play(lambda table, text: {k: v for k, v in fake_call(table, text).items() if k % 2} | {2: {"type": "nonsense"}})
        self.assertEqual(len(rows), 12)

    def test_a_used_up_quota_ends_cleanly(self):
        def empty(table, text):
            table.quota_used = True
            return {}
        self.assertEqual(self.play(empty), [])


if __name__ == "__main__":
    unittest.main()
