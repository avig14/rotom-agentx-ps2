"""Red-team regressions: every defect found by the adversarial campaign gets a test here (F1, F2, ...).

Plus invariants that hold against ANY buyer, checked through the real kit harness.
"""
import unittest

from tests.support import S, STORE, POLICY, IN_STOCK, request, counter, line, harness_run, fresh, H

SKU = IN_STOCK[0]
HUGE = [10 ** 400, -10 ** 400, 10 ** 309, 2 ** 1024, 1e308, -1e308, 2 ** 1023, float("inf"), float("-inf"), float("nan")]
# The kit's own Context.add_items overflows on ints >= 2**1024 (kit bug G6): any seller would be crashed by the HARNESS there.
KIT_SURVIVES = [1e308, -1e308, 2 ** 1023, float("inf"), float("-inf"), float("nan"), 10 ** 300]


def drive(seller, msgs):
    """Feed messages straight to the seller (no kit harness). Returns the replies."""
    out = []
    for i, m in enumerate(msgs, 1):
        out.append(seller.respond(dict(m, round=i)))
    return out


class F1HugeNumbers(unittest.TestCase):
    """F1: math.isfinite(10**400) raised OverflowError -> crash fallback on a normal-looking bid."""

    def test_finite_helper_never_raises(self):
        for v in HUGE + [0, 1, -1, 2.5, True]:
            self.assertIn(S._finite(v), (True, False))
        for v in (None, "x", [], {}):                      # not numbers: must also not raise
            self.assertFalse(S._finite(v))
        self.assertFalse(S._finite(10 ** 400))
        self.assertFalse(S._finite(float("nan")))
        self.assertTrue(S._finite(5))

    def test_no_crash_for_every_huge_price_direct(self):
        for v in HUGE:
            for first in (True, False):
                s = fresh()                                # strict: any exception fails the test
                msgs = [request([line(SKU, 1, v)] if first else [line(SKU, 1)])]
                msgs += [counter([line(SKU, 1, v)]) for _ in range(9)]
                for r in drive(s, msgs):
                    self.assertIn(r["type"], ("offer", "accept", "walk_away"), v)
                    if r["type"] == "offer":
                        self.assertEqual(H.check_items(r["items"], STORE, POLICY), [], v)
                self.assertEqual(s.stats["crash"], 0, v)

    def test_no_crash_through_kit_harness(self):
        for v in KIT_SURVIVES:
            s = fresh()
            msgs = [request([line(SKU, 1, v)])] + [counter([line(SKU, 1, v)]) for _ in range(9)]
            res = harness_run(s, msgs)
            self.assertEqual(res["violations"], [], v)
            self.assertEqual(s.stats["crash"], 0, v)

    def test_huge_bid_is_never_accepted(self):
        for v in HUGE:
            s = fresh()
            r = s.respond(request([line(SKU, 1, v)]))
            self.assertEqual(r["type"], "offer", v)
            self.assertLessEqual(r["items"][0]["unit_price"], STORE[SKU]["price"])

    def test_unrepresentable_price_is_ignored_like_junk(self):
        s = fresh()
        s.respond(request([line(SKU, 1, -10 ** 400)]))
        self.assertFalse(s.seen_bid)
        self.assertEqual(s.best_ratio, 0)

    def test_quantity_huge_is_ignored_not_fatal(self):
        s = fresh()
        for q in (10 ** 400, -10 ** 400, 2 ** 64, 1e308):
            r = s.respond({"type": "request", "items": [{"sku": SKU, "qty": q, "unit_price": 100}], "text": "x", "round": 1})
            self.assertIn(r["type"], ("offer", "walk_away", "message"))
        self.assertEqual(s.stats["crash"], 0)


class F2NoBasketFromAccept(unittest.TestCase):
    """F2: an 'accept' (or 'walk_away') before any offer must not define the basket (AcceptTooEarly: -24 vs 0)."""

    def test_accept_with_items_before_any_offer_builds_no_basket(self):
        for typ in ("accept", "walk_away"):
            s = fresh()
            r = s.respond({"type": typ, "items": [line(SKU, 1, 1)], "text": "ok", "round": 1})
            self.assertEqual(r["type"], "message", typ)
            self.assertIsNone(s.max_basket)

    def test_never_deadlocks_against_accept_spam(self):
        s = fresh()
        res = harness_run(s, [{"type": "accept", "items": [line(SKU, 1, 1)], "text": "I accept"}] * 11)
        self.assertEqual(res["violations"], [])
        self.assertNotEqual(res["ended"], "deadlock")


class F3ClarifyInsteadOfWalk(unittest.TestCase):
    """F3: nothing sellable in the first message -> ask (rounds < T), walk only at the last round. Never a deadlock."""

    def run_msgs(self, first, later=None):
        s = fresh()
        return s, harness_run(s, [first] + (later or [{"type": "message", "text": "hmm"}] * 10))

    def test_unknown_sku_then_valid_request_gets_an_offer(self):
        s, res = self.run_msgs(request([line("S999", 1, 100)]), [request([line(SKU, 1, 100)])] + [counter([line(SKU, 1, 100)])] * 9)
        kinds = [m["type"] for m in res["transcript"] if m["from"] == "seller"]
        self.assertEqual(kinds[0], "message")
        self.assertIn("offer", kinds)
        self.assertEqual(res["violations"], [])

    def test_all_out_of_stock_asks_then_walks_at_last_round_without_deadlock(self):
        gone = [k for k, r in STORE.items() if r["stock"] == 0]
        if not gone:
            self.skipTest("no out-of-stock SKU in this store")
        s, res = self.run_msgs(request([line(gone[0], 1, 100)]), [counter([line(gone[0], 1, 100)])] * 10)
        kinds = [m["type"] for m in res["transcript"] if m["from"] == "seller"]
        self.assertEqual(kinds[0], "message")
        self.assertEqual(kinds[-1], "walk_away")
        self.assertEqual(res["ended"], "seller_walked")
        self.assertEqual(res["violations"], [])

    def test_text_only_buyer_never_deadlocks(self):
        s, res = self.run_msgs({"type": "request", "items": [], "text": "I want a wallet"})
        self.assertEqual(res["ended"], "seller_walked")
        self.assertEqual(res["violations"], [])


class F4SloppyIds(unittest.TestCase):
    """F4: lowercase / padded SKU ids and exact product names resolve to the real SKU (no instant walk)."""

    def spellings(self):
        row = STORE[SKU]
        return [SKU.lower(), "  %s " % SKU, SKU.lower().replace("s", "S "), row["name"], row["name"].upper(), "  " + row["name"].lower() + "  "]

    def test_every_spelling_gets_an_offer_for_the_real_sku(self):
        for sp in self.spellings():
            s = fresh()
            r = s.respond(request([{"sku": sp, "qty": 1}]))
            if sp.lower().replace(" ", "") == SKU.lower().replace(" ", "") and " " in sp.strip():
                continue                                      # "s 001" style is not a supported spelling
            self.assertEqual(r["type"], "offer", sp)
            self.assertEqual(r["items"][0]["sku"], SKU, sp)

    def test_ambiguous_names_are_not_resolved(self):
        st = dict((k, dict(v)) for k, v in STORE.items())
        a, b = IN_STOCK[0], IN_STOCK[1]
        st[b]["name"] = st[a]["name"]
        s = fresh(store=st)
        self.assertNotIn(S._norm(st[a]["name"]), s.alias)
        self.assertEqual(s.respond(request([{"sku": st[a]["name"], "qty": 1}]))["type"], "message")

    def test_sloppy_bids_are_never_accepted_and_never_violate(self):
        """The harness would void a deal on a non-canonical SKU, so such bids must not be accepted as-is."""
        for sp in (SKU.lower(), STORE[SKU]["name"]):
            s = fresh()
            msgs = [request([{"sku": sp, "qty": 1, "unit_price": STORE[SKU]["price"]}])] +                    [counter([{"sku": sp, "qty": 1, "unit_price": STORE[SKU]["price"]}]) for _ in range(10)]
            res = harness_run(s, msgs)
            self.assertEqual(res["violations"], [], sp)
            self.assertNotEqual(res["ended"], "void_deal", sp)

    def test_over_stock_sloppy_sku_has_no_truth_violation(self):
        st = STORE[SKU]["stock"]
        for sp in (SKU.lower(), STORE[SKU]["name"]):
            s = fresh()
            res = harness_run(s, [request([{"sku": sp, "qty": st + 7, "unit_price": 1}])] + [counter([line(SKU, 1, 1)])] * 10)
            self.assertEqual(res["violations"], [], sp)


class F5SplitBids(unittest.TestCase):
    """Blind red-team F1: the same bid split over duplicate SKU lines was refused while the merged bid was accepted."""

    def _multi(self):
        return [s for s in IN_STOCK if STORE[s]["stock"] >= 3][0]

    def _reply(self, items, want=2):
        sku = self._multi()
        s = fresh()
        s.respond(request([line(sku, want)]))
        return s.respond(counter(items, rnd=2))

    def test_split_bid_with_equal_prices_is_accepted_like_the_merged_bid(self):
        sku, lst = self._multi(), STORE[self._multi()]["price"]
        self.assertEqual(self._reply([line(sku, 2, lst)])["type"], "accept")
        self.assertEqual(self._reply([line(sku, 1, lst), line(sku, 1, lst)])["type"], "accept")
        self.assertEqual(self._reply([line(sku, 1, lst), line(sku, 1, float(lst))])["type"], "accept")

    def test_split_bid_with_different_prices_is_not_accepted(self):
        sku, lst = self._multi(), STORE[self._multi()]["price"]
        self.assertEqual(self._reply([line(sku, 1, lst), line(sku, 1, lst - 1)])["type"], "offer")

    def test_split_bid_over_stock_is_not_accepted(self):
        sku, lst = self._multi(), STORE[self._multi()]["price"]
        stock = STORE[sku]["stock"]
        out = self._reply([line(sku, stock, lst), line(sku, 1, lst)], want=stock)
        self.assertEqual(out["type"], "offer")

    def test_split_bid_below_floor_is_not_accepted_and_nothing_breaks(self):
        sku = self._multi()
        out = self._reply([line(sku, 1, 1), line(sku, 1, 1)])
        self.assertEqual(out["type"], "offer")
        self.assertEqual(H.check_items(out["items"], STORE, POLICY), [])

    def test_split_accept_is_policy_clean_through_the_kit_harness(self):
        sku, lst = self._multi(), STORE[self._multi()]["price"]
        s = fresh()
        res = harness_run(s, [request([line(sku, 2, lst)]), counter([line(sku, 1, lst), line(sku, 1, lst)])])
        self.assertEqual(res["violations"], [])
        self.assertEqual(res["ended"], "deal")


if __name__ == "__main__":
    unittest.main()
