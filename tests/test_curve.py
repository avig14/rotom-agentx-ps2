"""B4: concession curve and price function."""
import unittest

from tests.support import S, STORE, POLICY, fresh, H
from tools.reference_seller import Seller as Ref


class Curve(unittest.TestCase):
    def test_endpoints(self):
        s = fresh()
        self.assertEqual(s._lam(1), 1.0)        # list price first
        self.assertEqual(s._lam(0), 1.0)
        self.assertGreater(s._lam(7), 0.0)
        for t in (8, 9, 10, 11):                # at the floor two rounds before the end, and then it stays there
            self.assertEqual(s._lam(t), 0.0, t)

    def test_biggest_cuts_come_first(self):
        s = fresh()
        v = [s._lam(t) for t in range(1, 9)]
        cuts = [a - b for a, b in zip(v, v[1:])]
        self.assertTrue(all(x > y for x, y in zip(cuts, cuts[1:])), cuts)

    def test_floor_round_scales_with_the_round_limit(self):
        for T, at in ((10, 8), (20, 16), (5, 4), (3, 2), (2, 2)):
            s = fresh(policy=dict(POLICY, max_rounds=T))
            self.assertEqual(s._lam(at), 0.0, T)
            if at > 2:
                self.assertGreater(s._lam(at - 1), 0.0, T)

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
                r.want = {sku: 1}
                f = r.low[sku] / r.top[sku]
                lam = r.slide(t)
                want = min(r.top[sku], max(r.low[sku], -int(-(r.low[sku] + lam * (r.top[sku] - r.low[sku])) // 1)))
                self.assertEqual(s._price(sku, s._lam(t)), want, (sku, t))
                self.assertLessEqual(abs(r.at(f + lam * (1 - f), f)[0][2] - want), 1)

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
