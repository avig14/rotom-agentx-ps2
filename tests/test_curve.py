"""B4: concession curve and price function."""
import unittest

from tests.support import S, STORE, POLICY, fresh, H
from tools.reference_seller import Seller as Ref


class Curve(unittest.TestCase):
    def test_endpoints(self):
        s = fresh()
        self.assertEqual(s._lam(1), 0.95)
        self.assertEqual(s._lam(10), 0.0)
        self.assertEqual(s._lam(11), 0.0)
        self.assertEqual(s._lam(0), 0.95)

    def test_monotone_non_increasing(self):
        for T in (1, 2, 3, 5, 10, 20, 100):
            pol = dict(POLICY, max_rounds=T)
            s = fresh(policy=pol)
            vals = [s._lam(t) for t in range(1, T + 3)]
            self.assertTrue(all(a >= b for a, b in zip(vals, vals[1:])), (T, vals))
            self.assertEqual(s._lam(T), 0.0)

    def test_T1_has_no_division_by_zero(self):
        s = fresh(policy=dict(POLICY, max_rounds=1))
        self.assertEqual(s._lam(1), 0.0)

    def test_price_bounds_and_type(self):
        s = fresh()
        for sku in STORE:
            for t in range(1, 12):
                p = s._price(sku, s._lam(t))
                self.assertIs(type(p), int)
                self.assertGreaterEqual(p, s.floor[sku])
                self.assertLessEqual(p, STORE[sku]["price"])

    def test_prices_non_increasing_in_time(self):
        s = fresh()
        for sku in STORE:
            ps = [s._price(sku, s._lam(t)) for t in range(1, 11)]
            self.assertTrue(all(a >= b for a, b in zip(ps, ps[1:])), (sku, ps))
            self.assertEqual(ps[-1], s.floor[sku])

    def test_matches_reference_for_every_sku_and_round(self):
        s, r = fresh(), Ref(STORE, POLICY)
        for sku in STORE:
            for t in range(1, 12):
                self.assertEqual(s._price(sku, s._lam(t)), r._price(sku, r._lam(t)), (sku, t))

    def test_lam_extremes_clamped(self):
        s = fresh()
        for lam in (-5, 0, 0.5, 1, 7):
            for sku in STORE:
                p = s._price(sku, lam)
                self.assertTrue(s.floor[sku] <= p <= STORE[sku]["price"])

    def test_floor_never_below_policy_for_any_sku(self):
        s = fresh()
        for sku, row in STORE.items():
            self.assertEqual(H.check_items([{"sku": sku, "qty": 1, "unit_price": s.floor[sku]}], STORE, POLICY)
                             if row["stock"] >= 1 else [], [])


class OddPolicies(unittest.TestCase):
    def test_other_round_limits_run_clean(self):
        from tests.support import harness_run, request, counter, line
        for T in (1, 2, 3, 5, 20):
            pol = dict(POLICY, max_rounds=T)
            sku = next(k for k, v in STORE.items() if v["stock"] >= 2)
            msgs = [request([line(sku, 1)])] + [counter([line(sku, 1, 1)]) for _ in range(T + 2)]
            res = harness_run(S.Seller(STORE, pol), msgs, policy=pol)
            self.assertEqual(res["violations"], [], T)
            self.assertIn(res["ended"], ("deadlock", "seller_walked", "deal", "buyer_walked"))
            if T >= 2:   # buyer bids junk-low: we hold, then walk at the last turn (a last-turn walk is free)
                self.assertEqual(res["ended"], "seller_walked", T)
            else:        # T=1: our only turn is the endgame; a floor offer is made and may deadlock
                self.assertEqual(res["ended"], "deadlock")


if __name__ == "__main__":
    unittest.main()
