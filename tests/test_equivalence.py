"""B5: golden-trace equivalence. The shipped seller must act exactly like the measured reference seller.

Both sellers get the same scripted buyer messages. Any difference must be an intentional hardening;
on inputs that do not hit a hardening, actions, prices and texts must be identical.
"""
import json
import random
import unittest

from tests.scenarios import make_scenario, with_rounds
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

def intended_hardening(ref_out, new_out):
    """S3 (red-team): when nothing in a basket-less request is sellable the reference walks at once.
    The shipped seller asks again instead (and walks at the last round). Only that one difference is allowed:
    all replies equal up to a reference walk_away that is the reference's last reply, where the shipped one sends a
    'message' starting with the same sentence."""
    k = 0
    while k < len(ref_out) and k < len(new_out) and ref_out[k] == new_out[k]:
        k += 1
    if k != len(ref_out) - 1 or k >= len(new_out):
        return False
    r, n = ref_out[k], new_out[k]
    return (r.get("type") == "walk_away" and n.get("type") == "message"
            and n.get("text", "").startswith(r.get("text") or "<none>"))


class GoldenEquivalence(unittest.TestCase):
    N = 12000

    def test_identical_on_kit_safe_inputs(self):
        ref, new = Ref(STORE, POLICY, {"raise": True}), S.Seller(STORE, POLICY, {"strict": True})
        diffs, compared, hardened = [], 0, 0
        for i in range(self.N):
            rng = random.Random(i)
            msgs = with_rounds(make_scenario(rng, junk=False))
            try:
                a = run(ref, msgs)
            except Exception:
                continue  # the reference crashed on this input (kit-side weakness): covered by the hardening tests
            b = run(new, msgs)
            compared += 1
            if a != b and not intended_hardening(a, b):
                diffs.append((i, a, b))
            elif a != b:
                hardened += 1
        self.assertEqual(diffs[:3], [])
        self.assertGreaterEqual(compared, 10000)
        self.assertLess(hardened, compared // 10)          # the intended difference stays a small minority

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
