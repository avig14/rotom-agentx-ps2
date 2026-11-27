"""B7/B8: crash safety (L8), broken data, optional total_match."""
import copy
import random
import unittest

from tests.scenarios import make_scenario, with_rounds
from tests.support import S, STORE, POLICY, IN_STOCK, request, counter, line, harness_run, H

VALID = ("offer", "accept", "walk_away", "message")


def mk(store=None, policy=None, **params):
    return S.Seller(copy.deepcopy(store if store is not None else STORE),
                    copy.deepcopy(policy if policy is not None else POLICY), params or None)


def assert_valid_reply(tc, r):
    tc.assertIsInstance(r, dict)
    tc.assertIn(r["type"], VALID)
    tc.assertIsInstance(r["text"], str)
    if r["type"] == "offer":
        tc.assertEqual(H.check_items(r["items"], STORE, POLICY), [])


class InjectedFaults(unittest.TestCase):
    METHODS = ["_observe", "_build_basket", "_follow", "_track_bid", "_clean_bid", "_valid_bid", "_lines", "_price",
               "_lam", "_gate", "_text", "_prefix", "_verified", "_emit", "_names"]

    def test_fault_in_any_layer_gives_valid_reply(self):
        sku = IN_STOCK[0]
        for name in self.METHODS:
            s = mk()
            s.start("n")

            def boom(*a, **k):
                raise RuntimeError("injected " + name)
            setattr(s, name, boom)
            for msg in (request([line(sku, 1)]), counter([line(sku, 1, 1)], rnd=2), counter([line(sku, 1, 1)], rnd=10)):
                assert_valid_reply(self, s.respond(msg))
            self.assertGreaterEqual(s.stats["crash"], 1, name)

    def test_fault_in_matched_offer_when_total_match_on(self):
        s = mk(total_match=True)
        sku = IN_STOCK[0]
        s.respond(request([line(sku, 1)]))
        s._matched_offer = lambda *a, **k: 1 / 0
        # unclean (below floor) but high-enough-total bid at the last round triggers the matched path
        r = s.respond(counter([line(sku, 1, s.floor[sku] + 0.5)], rnd=10))
        assert_valid_reply(self, r)

    def test_fault_after_basket_built_returns_safe_offer_not_violation(self):
        s = mk()
        sku = IN_STOCK[0]
        s.respond(request([line(sku, 1)]))
        s._text = lambda *a, **k: 1 / 0
        r = s.respond(counter([line(sku, 1, 1)], rnd=3))
        self.assertEqual(r["type"], "offer")
        self.assertEqual(r["items"][0]["unit_price"], STORE[sku]["price"])  # safe fallback is at list price
        self.assertEqual(H.check_items(r["items"], STORE, POLICY), [])

    def test_strict_mode_reraises(self):
        s = mk(strict=True)
        s._lines = lambda lam: 1 / 0
        with self.assertRaises(ZeroDivisionError):
            s.respond(request([line(IN_STOCK[0], 1)]))

    def test_garbage_messages_never_raise(self):
        s = mk()
        for m in (None, 5, "x", [], [1], {}, {"type": 5}, {"type": None, "items": 3}, {"items": [[]]},
                  {"type": "request", "items": [{"sku": 5, "qty": {}}]}, {"round": "x"}):
            assert_valid_reply(self, s.respond(m))

    def test_random_junk_scenarios_never_crash_counter(self):
        s = mk()
        for i in range(2000):
            msgs = with_rounds(make_scenario(random.Random(900000 + i), junk=True))
            s.start("n")
            for m in msgs:
                assert_valid_reply(self, s.respond(m))
        self.assertEqual(s.stats["crash"], 0)


class BrokenData(unittest.TestCase):
    def _works(self, s):
        for m in (request([line(IN_STOCK[0], 1)]), counter([line(IN_STOCK[0], 1, 5)], rnd=2),
                  {"type": "request", "items": [line("S001", 1)], "round": 10}):
            r = s.respond(m)
            self.assertIn(r["type"], VALID)
            self.assertIsInstance(r["text"], str)

    def test_none_empty_and_wrong_types(self):
        for store, policy in ((None, None), ({}, {}), ([], []), ("x", "y"), (STORE, None), (STORE, {}), (None, POLICY)):
            self._works(S.Seller(store, policy))

    def test_row_missing_fields_is_unsellable_not_fatal(self):
        st = copy.deepcopy(STORE)
        del st[IN_STOCK[0]]["cost"]
        st[IN_STOCK[1]]["price"] = "100"
        st[IN_STOCK[2]]["stock"] = None
        st[IN_STOCK[3]]["category"] = "no-such-category"
        st[IN_STOCK[4]] = None
        s = S.Seller(st, POLICY)
        for k in IN_STOCK[:5]:
            self.assertNotIn(k, s.floor)
        self.assertIn(IN_STOCK[10], s.floor)
        self._works(s)
        r = s.respond(request([line(IN_STOCK[0], 1)]))
        self.assertEqual(r["type"], "message")                                    # unsellable -> ask (S3) ...
        self.assertEqual(s.respond(request([line(IN_STOCK[0], 1)], rnd=10))["type"], "walk_away")   # ... walk at the last round

    def test_row_where_margin_floor_exceeds_list_price_is_unsellable(self):
        st = copy.deepcopy(STORE)
        k = IN_STOCK[0]
        st[k]["cost"] = st[k]["price"]          # margin rule impossible
        s = S.Seller(st, POLICY)
        self.assertNotIn(k, s.floor)
        self.assertEqual(s.respond(request([line(k, 1)]))["type"], "message")
        self.assertEqual(s.respond(request([line(k, 1)], rnd=10))["type"], "walk_away")

    def test_bad_max_rounds_falls_back_to_10(self):
        for v in (None, 0, -3, "10", 2.5, True):
            s = S.Seller(STORE, dict(POLICY, max_rounds=v))
            self.assertEqual(s.T, 10, v)

    def test_bad_params_ignored(self):
        for p in (None, 5, "x", [1], {"beta": 0.6}):
            self._works(S.Seller(STORE, POLICY, p))

    def test_init_never_raises_even_in_default_mode(self):
        class Evil(dict):
            def items(self):
                raise RuntimeError("no")
        S.Seller(Evil(), POLICY)

    def test_no_shared_state_between_instances(self):
        a, b = mk(), mk()
        a.respond(request([line(IN_STOCK[0], 1)]))
        self.assertIsNone(b.max_basket)
        self.assertEqual(b.stats["turns"], 0)


class TotalMatch(unittest.TestCase):
    def test_default_is_off(self):
        self.assertFalse(S.DEFAULT_PARAMS["total_match"])

    def test_off_never_matches(self):
        s = mk()
        sku = IN_STOCK[0]
        s.respond(request([line(sku, 1)]))
        s.respond(counter([line(sku, 1, STORE[sku]["price"] // 2)], rnd=2))
        self.assertEqual(s.stats["matched"], 0)

    def test_on_fuzz_is_policy_and_truth_clean(self):
        s = mk(total_match=True, strict=True)
        used = 0
        for i in range(1500):
            rng = random.Random(500000 + i)
            msgs = [dict(m) for m in make_scenario(rng, junk=False)]
            res = harness_run(s, msgs)
            self.assertEqual(res["violations"], [], i)
            used = s.stats["matched"]
        self.assertGreater(used, 0)  # the path was exercised

    def test_matched_offer_is_compliant_and_not_above_bid_total(self):
        s = mk(total_match=True)
        a, b = IN_STOCK[0], IN_STOCK[1]
        s.respond(request([line(a, 1), line(b, 1)]))
        lines = [(a, 1, 0), (b, 1, 0)]
        ft = s.floor[a] + s.floor[b]
        lt = STORE[a]["price"] + STORE[b]["price"]
        for total in (ft, ft + 1, (ft + lt) // 2, lt):
            out = s._matched_offer(lines, total)
            self.assertTrue(s._gate(out))
            self.assertLessEqual(sum(i["unit_price"] for i in out), max(total, ft))


if __name__ == "__main__":
    unittest.main()
