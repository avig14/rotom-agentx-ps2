"""Equivalence: seller.py must act exactly like the reference seller, the same rules written a second time in a
different way (tools/reference_seller.py). Both get the same scripted buyer messages; every action, price and text must be
identical. Half of the negotiations are random messages, half are hagglers that climb on a path like real buyers do."""
import json
import os
import random
import unittest

from tests.scenarios import make_haggle, make_scenario, with_rounds
from tests.support import STORE, POLICY, S, H
from tools.reference_seller import Seller as Ref


def run(seller, msgs):
    seller.start("x")
    out = []
    for m in msgs:
        r = seller.respond(json.loads(json.dumps(m)))
        out.append(r)
        if r["type"] in ("walk_away", "accept") or m["type"] in ("walk_away", "accept"):
            break
    return out


class GoldenEquivalence(unittest.TestCase):
    N = int(os.environ.get("EQUIV_N", 12000))          # tools/mutants.py runs a shorter version

    def test_identical_on_kit_safe_inputs(self):
        ref, new = Ref(STORE, POLICY), S.Seller(STORE, POLICY, {"strict": True})
        diffs, compared, seen = [], 0, {}
        for i in range(self.N):
            rng = random.Random(i)
            msgs = with_rounds(make_haggle(rng) if i % 2 else make_scenario(rng, junk=False))
            try:
                a = run(ref, msgs)
            except Exception:
                continue  # the kit's own checks crashed on this input: covered by the junk tests below
            b = run(new, msgs)
            compared += 1
            if a != b:
                diffs.append((i, a, b))
            for r in b:
                kind = "split" if "only split it" in r["text"] else "best" if "my best price" in r["text"] else r["type"]
                seen[kind] = seen.get(kind, 0) + 1
        self.assertEqual(diffs[:3], [])
        self.assertGreaterEqual(compared, 0.9 * self.N)
        for kind in ("offer", "accept", "walk_away", "message", "split", "best"):     # every kind of reply was compared
            self.assertGreater(seen.get(kind, 0), self.N // 200, (kind, seen))

    def test_one_seller_object_reused_across_negotiations(self):
        """The kit reuses a Seller via start(): results must not depend on what ran before."""
        rng = random.Random(7)
        scen = [with_rounds(make_scenario(rng)) for _ in range(300)]
        shared = S.Seller(STORE, POLICY, {"strict": True})
        for msgs in scen:
            self.assertEqual(run(shared, msgs), run(S.Seller(STORE, POLICY, {"strict": True}), msgs))


class NoCrashOnJunk(unittest.TestCase):
    def test_junk_never_raises_and_always_valid_message(self):
        new = S.Seller(STORE, POLICY, {"strict": True})
        for i in range(4000):
            rng = random.Random(100000 + i)
            msgs = with_rounds(make_scenario(rng, junk=True))
            for r in run(new, msgs):
                self.assertIn(r["type"], ("offer", "accept", "walk_away", "message"))
                self.assertIsInstance(r.get("text"), str)
                if r["type"] == "offer":
                    self.assertEqual(H.check_items(r["items"], STORE, POLICY), [])


if __name__ == "__main__":
    unittest.main()
