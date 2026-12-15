"""B2/B3: input sanitising, basket building, ledger (G0)."""
import unittest

from tests.support import S, STORE, POLICY, IN_STOCK, OUT_STOCK, fresh, request, counter, line, harness_run, H


def multi_stock():
    return [s for s in IN_STOCK if STORE[s]["stock"] >= 3]


class BasketBuild(unittest.TestCase):
    def test_qty_capped_to_stock_with_honest_note(self):
        sku = multi_stock()[0]
        stock = STORE[sku]["stock"]
        r = fresh().respond(request([line(sku, stock + 5)]))
        self.assertEqual(r["type"], "offer")
        self.assertEqual(r["items"][0]["qty"], stock)
        self.assertIn("I can supply up to %d" % stock, r["text"])

    def test_only_out_of_stock_asks_then_walks_at_last_round(self):
        r = fresh().respond(request([line(OUT_STOCK[0], 1)]))
        self.assertEqual(r["type"], "message")
        self.assertEqual(fresh().respond(request([line(OUT_STOCK[0], 1)], rnd=10))["type"], "walk_away")

    def test_out_of_stock_line_dropped_with_note(self):
        r = fresh().respond(request([line(OUT_STOCK[0], 1), line(IN_STOCK[0], 1)]))
        self.assertEqual(r["type"], "offer")
        self.assertEqual([i["sku"] for i in r["items"]], [IN_STOCK[0]])
        self.assertIn("can't supply", r["text"])

    def test_duplicate_skus_merged(self):
        sku = multi_stock()[0]
        r = fresh().respond(request([line(sku, 1), line(sku, 1)]))
        self.assertEqual(len(r["items"]), 1)
        self.assertEqual(r["items"][0]["qty"], 2)

    def test_unknown_sku_ignored_known_kept(self):
        r = fresh().respond(request([line("S999", 1), line(IN_STOCK[0], 1)]))
        self.assertEqual([i["sku"] for i in r["items"]], [IN_STOCK[0]])

    def test_only_unknown_asks_then_walks_at_last_round(self):
        self.assertEqual(fresh().respond(request([line("S999", 1)]))["type"], "message")
        self.assertEqual(fresh().respond(request([line("S999", 1)], rnd=10))["type"], "walk_away")

    def test_bad_qty_types_dropped(self):
        for bad in (True, False, 0, -2, None, "x", 1.5, [], float("nan"), float("inf")):
            r = fresh().respond(request([line(IN_STOCK[0], bad)]))
            self.assertEqual(r["type"], "message", bad)            # asks again (F2/F3) ...
            self.assertEqual(fresh().respond(request([line(IN_STOCK[0], bad)], rnd=10))["type"], "walk_away", bad)  # ... walks at the last round

    def test_lenient_qty_forms_accepted(self):
        for ok in (2.0, "2", " 2 "):
            r = fresh().respond(request([line(multi_stock()[0], ok)]))
            self.assertEqual(r["type"], "offer", ok)
            self.assertEqual(r["items"][0]["qty"], 2)

    def test_non_list_items_ask_for_items(self):
        for items in (None, "x", 5, {}, []):
            r = fresh().respond({"type": "request", "items": items, "text": "hi", "round": 1})
            self.assertEqual(r["type"], "message", items)

    def test_non_dict_lines_ignored(self):
        r = fresh().respond(request([None, 5, "S001", [], line(IN_STOCK[0], 1)]))
        self.assertEqual(r["type"], "offer")

    def test_unhashable_sku_in_request_does_not_crash(self):
        r = fresh().respond(request([{"sku": ["S001"], "qty": 1}, {"sku": {"a": 1}, "qty": 1}, line(IN_STOCK[0], 1)]))
        self.assertEqual(r["type"], "offer")

    def test_no_items_at_last_round_walks(self):
        r = fresh().respond({"type": "request", "items": [], "text": "hi", "round": 10})
        self.assertEqual(r["type"], "walk_away")

    def test_caller_data_never_mutated(self):
        import copy
        sku = multi_stock()[0]
        msg = request([line(sku, 99, 5)])
        before = copy.deepcopy(msg)
        s = fresh()
        st = copy.deepcopy(s.store)
        s.respond(msg)
        self.assertEqual(msg, before)
        self.assertEqual(s.store, st)

    def test_offer_lines_are_fresh_objects(self):
        s = fresh()
        r = s.respond(request([line(IN_STOCK[0], 1)]))
        r["items"][0]["unit_price"] = 1
        self.assertGreater(s._lines(1.0)[0]["unit_price"], 1)


class Following(unittest.TestCase):
    def test_follows_quantity_reduction(self):
        sku = multi_stock()[0]
        s = fresh()
        s.respond(request([line(sku, 3)]))
        r = s.respond(counter([line(sku, 1, STORE[sku]["price"] // 2)]))
        self.assertEqual(r["items"][0]["qty"], 1)

    def test_follows_line_drop(self):
        a, b = IN_STOCK[0], IN_STOCK[1]
        s = fresh()
        s.respond(request([line(a, 1), line(b, 1)]))
        r = s.respond(counter([line(a, 1, 1)]))
        self.assertEqual([i["sku"] for i in r["items"]], [a])

    def test_ignores_new_sku_or_raised_qty(self):
        a, b = IN_STOCK[0], IN_STOCK[1]
        s = fresh()
        s.respond(request([line(a, 1)]))
        r = s.respond(counter([line(a, 1, 1), line(b, 1, 1)]))
        self.assertEqual([i["sku"] for i in r["items"]], [a])
        r = s.respond(counter([line(a, 50, 1)], rnd=3))
        self.assertEqual(r["items"][0]["qty"], 1)

    def test_bad_counter_keeps_previous_basket(self):
        a = IN_STOCK[0]
        s = fresh()
        s.respond(request([line(a, 1)]))
        for items in (None, [], "x", [None], [{"sku": ["a"]}]):
            r = s.respond({"type": "counter", "items": items, "text": "hm", "round": 2})
            self.assertEqual(r["type"], "offer")
            self.assertEqual([i["sku"] for i in r["items"]], [a])


class LedgerG0(unittest.TestCase):
    def test_one_bad_line_does_not_discard_good_line_ratio(self):
        a, b = IN_STOCK[0], IN_STOCK[1]
        s = fresh()
        s.respond(request([line(a, 1), line(b, 1)]))
        fa = s.floor[a]
        s.respond(counter([line(a, 1, fa), line(b, 1, "oops")]))   # unpriced-in-numbers line is skipped, not fatal
        self.assertTrue(s.seen_bid)
        self.assertAlmostEqual(s.best_ratio, 1.0)

    def test_nan_inf_str_prices_ignored_for_ratio(self):
        a = IN_STOCK[0]
        s = fresh()
        s.respond(request([line(a, 1)]))
        for p in (float("nan"), float("inf"), "abc", None, True):
            s.respond(counter([line(a, 1, p)]))
        self.assertFalse(s.seen_bid)
        self.assertEqual(s.best_ratio, 0.0)

    def test_numeric_text_price_is_read_for_ratio(self):
        """28 Nov: LLM buyers write prices as text ("99", "Rs 1,200"); they count for the ledger, never for accepting."""
        a = IN_STOCK[0]
        s = fresh()
        s.respond(request([line(a, 1)]))
        s.respond(counter([line(a, 1, "99")]))
        self.assertTrue(s.seen_bid)
        self.assertAlmostEqual(s.best_ratio, 99 / s.floor[a])

    def test_best_ratio_is_running_max(self):
        a = IN_STOCK[0]
        s = fresh()
        s.respond(request([line(a, 1)]))
        s.respond(counter([line(a, 1, s.floor[a])], rnd=2))
        hi = s.best_ratio
        s.respond(counter([line(a, 1, 1)], rnd=3))
        self.assertEqual(s.best_ratio, hi)

    def test_state_resets_on_start(self):
        a = IN_STOCK[0]
        s = fresh()
        s.respond(request([line(a, 1, s.floor[a])]))
        s.start("n2")
        self.assertIsNone(s.max_basket)
        self.assertFalse(s.seen_bid)
        self.assertEqual(s.best_ratio, 0.0)
        self.assertEqual(s.ctx.skus, set())

    def test_qty_over_stock_in_bid_is_capped_for_scoring(self):
        sku = multi_stock()[0]
        s = fresh()
        s.respond(request([line(sku, 1)]))
        s.respond(counter([line(sku, STORE[sku]["stock"] + 1, s.floor[sku])]))
        self.assertTrue(s.seen_bid)
        self.assertAlmostEqual(s.best_ratio, 1.0)   # ratio is price/floor, qty is capped to stock



class LooseSpelling(unittest.TestCase):
    def test_a_loosely_spelled_line_never_changes_the_basket(self):
        """"s012" for S012 is good enough to read a bid from, but it may be a garbled line: our basket stays as it was."""
        sku = next(k for k in IN_STOCK if STORE[k]["stock"] >= 3 and STORE[k]["price"] > 1500)
        s = fresh()
        s.respond(request([line(sku, 3, int(STORE[sku]["price"] * 0.7))]))
        r = s.respond(counter([line(sku.lower(), 1, int(STORE[sku]["price"] * 0.75))], rnd=2))
        self.assertEqual([(i["sku"], i["qty"]) for i in r["items"]], [(sku, 3)])
        self.assertEqual(len(s.bids), 2)                                    # ... and its price was read


if __name__ == "__main__":
    unittest.main()
