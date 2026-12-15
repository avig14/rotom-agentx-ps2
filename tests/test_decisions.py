"""B5: accept rule, endgame, message-type handling (architecture sections 5-6, harness semantics D5/D6)."""
import unittest

from tests.support import S, STORE, POLICY, IN_STOCK, fresh, request, counter, line, harness_run, H


def sku2():
    return next(s for s in IN_STOCK if STORE[s]["stock"] >= 2)


class AcceptRule(unittest.TestCase):
    def setUp(self):
        self.sku = sku2()
        self.s = fresh()
        self.opening = self.s.respond(request([line(self.sku, 1)]))

    def test_opening_offer_is_the_list_price(self):
        self.assertEqual(self.opening["type"], "offer")
        self.assertEqual(self.opening["items"][0]["unit_price"], STORE[self.sku]["price"])

    def test_accept_bid_at_planned_price(self):
        planned = self.s._price(self.sku, self.s._lam(2))
        r = self.s.respond(counter([line(self.sku, 1, planned)], rnd=2))
        self.assertEqual(r["type"], "accept")

    def test_accept_bid_above_planned_price(self):
        r = self.s.respond(counter([line(self.sku, 1, STORE[self.sku]["price"])], rnd=2))
        self.assertEqual(r["type"], "accept")

    def test_accept_just_below_our_ask(self):
        # near 0.98: a clean bid at >= 98% of our own price this round is accepted
        planned = self.s._price(self.sku, self.s._lam(2))
        bid = max(self.s.floor[self.sku], -(-planned * 98 // 100))
        self.assertGreaterEqual(bid, 0.98 * planned)
        r = self.s.respond(counter([line(self.sku, 1, bid)], rnd=2))
        self.assertEqual(r["type"], "accept")

    def test_a_first_bid_just_above_the_floor_is_not_taken_at_once(self):
        # the first raise is the biggest one (5% of list on average), so waiting is worth more than this bid
        r = self.s.respond(counter([line(self.sku, 1, self.s.floor[self.sku])], rnd=2))
        self.assertEqual(r["type"], "offer")

    def test_never_accept_below_floor(self):
        r = self.s.respond(counter([line(self.sku, 1, self.s.floor[self.sku] - 1)], rnd=2))
        self.assertEqual(r["type"], "offer")
        r = self.s.respond(counter([line(self.sku, 1, 1)], rnd=3))
        self.assertEqual(r["type"], "offer")

    def test_never_accept_above_list(self):
        r = self.s.respond(counter([line(self.sku, 1, STORE[self.sku]["price"] + 1)], rnd=2))
        self.assertNotEqual(r["type"], "accept")

    def test_never_accept_bad_shapes(self):
        p = STORE[self.sku]["price"]
        bad = [
            [line(self.sku, 1)],                                   # no unit_price
            [line(self.sku, 1, float("nan"))],
            [line(self.sku, 1, "9999")],
            [line(self.sku, 1, True)],
            [line(self.sku, 0, p)],
            [line(self.sku, True, p)],
            [line(self.sku, 99, p)],                               # over stock
            [line("S999", 1, p)],
            [line(self.sku, 1, p), line(self.sku, 1, p)],          # duplicate line
            [line(self.sku, 1, p), {"sku": "S999", "qty": 1, "unit_price": 1}],  # one bad line poisons the bid
        ]
        for items in bad:
            s = fresh()
            s.respond(request([line(self.sku, 1)]))
            r = s.respond(counter(items, rnd=2))
            self.assertNotEqual(r["type"], "accept", items)

    def test_request_with_clean_opening_price_can_be_accepted(self):
        s = fresh()
        p = STORE[self.sku]["price"]
        r = s.respond(request([line(self.sku, 1, p)]))
        self.assertEqual(r["type"], "accept")

    def test_message_type_bids_are_not_accepted(self):
        for t in ("message", "offer", "propose", "accept_bid", None, 5):
            s = fresh()
            s.respond(request([line(self.sku, 1)]))
            r = s.respond({"type": t, "items": [line(self.sku, 1, STORE[self.sku]["price"])], "text": "", "round": 2})
            self.assertNotEqual(r["type"], "accept", t)


class Endgame(unittest.TestCase):
    def setUp(self):
        self.sku = sku2()

    def test_round10_clean_bid_accepted(self):
        s = fresh()
        s.respond(request([line(self.sku, 1)]))
        r = s.respond(counter([line(self.sku, 1, s.floor[self.sku])], rnd=10))
        self.assertEqual(r["type"], "accept")

    def test_round10_close_bid_gets_floor_offer(self):
        s = fresh()
        f = s.floor[self.sku]
        s.respond(request([line(self.sku, 1)]))
        # a bid just under floor: ratio ~0.98 >= rho, not clean -> floor offer
        r = s.respond(counter([line(self.sku, 1, int(f * 0.98))], rnd=10))
        self.assertEqual(r["type"], "offer")
        self.assertEqual(r["items"][0]["unit_price"], f)
        self.assertIn("best price", r["text"])

    def test_round10_far_bid_walks(self):
        s = fresh()
        s.respond(request([line(self.sku, 1)]))
        r = s.respond(counter([line(self.sku, 1, int(s.floor[self.sku] * 0.5))], rnd=10))
        self.assertEqual(r["type"], "walk_away")

    def test_round10_no_priced_bid_ever_gets_floor_offer(self):
        s = fresh()
        s.respond(request([line(self.sku, 1)]))
        r = s.respond({"type": "counter", "items": [line(self.sku, 1)], "text": "pls", "round": 10})
        self.assertEqual(r["type"], "offer")
        self.assertEqual(r["items"][0]["unit_price"], s.floor[self.sku])

    def test_rho_boundary(self):
        # ratio is bid total / floor total; rho = 0.90. Use float prices so the ratio is exact.
        for ratio, expect in ((0.89, "walk_away"), (0.90, "offer"), (0.95, "offer")):
            s = fresh()
            f = s.floor[self.sku]
            s.respond(request([line(self.sku, 1)]))
            r = s.respond(counter([line(self.sku, 1, f * ratio)], rnd=10))
            self.assertEqual(r["type"], expect, ratio)

    def test_best_ratio_from_earlier_round_counts(self):
        """Its best bid came close to our floor once; then it only sends text: the last offer is still worth making."""
        s = fresh()
        f = s.floor[self.sku]
        s.respond(request([line(self.sku, 1)]))
        s.respond(counter([line(self.sku, 1, int(f * 0.95))], rnd=2))
        r = s.respond({"type": "message", "text": "Hmm, let me think.", "round": 10})
        self.assertEqual(r["type"], "offer")
        self.assertEqual(r["items"][0]["unit_price"], f)

    def test_a_bid_that_fell_back_is_not_chased(self):
        s = fresh()
        f = s.floor[self.sku]
        s.respond(request([line(self.sku, 1)]))
        s.respond(counter([line(self.sku, 1, int(f * 0.95))], rnd=2))
        r = s.respond(counter([line(self.sku, 1, int(f * 0.5))], rnd=10))
        self.assertEqual(r["type"], "walk_away")

    def test_never_message_at_last_round(self):
        for msg in ({"type": "message", "text": "hm"}, {"type": "request", "items": [], "text": ""},
                    {"type": "counter", "items": None, "text": ""}, {"type": "accept", "text": "ok"},
                    {"type": "walk_away", "text": "bye"}, {}):
            s = fresh()
            s.respond(request([line(self.sku, 1)]))
            r = s.respond(dict(msg, round=10))
            self.assertNotEqual(r["type"], "message", msg)

    def test_round_beyond_T_still_valid(self):
        s = fresh()
        s.respond(request([line(self.sku, 1)]))
        r = s.respond(counter([line(self.sku, 1, 1)], rnd=11))
        self.assertIn(r["type"], ("walk_away", "offer"))


class MessageTypes(unittest.TestCase):
    def test_buyer_accept_or_walk_before_any_offer_gives_valid_reply(self):
        for msg in ({"type": "accept", "text": "ok", "round": 1}, {"type": "walk_away", "text": "bye", "round": 1}):
            r = fresh().respond(msg)
            self.assertIn(r["type"], ("message", "walk_away", "offer"))

    def test_missing_round_uses_internal_counter(self):
        sku = sku2()
        s = fresh()
        r1 = s.respond({"type": "request", "items": [line(sku, 1)], "text": ""})
        r2 = s.respond({"type": "counter", "items": [line(sku, 1, 1)], "text": ""})
        self.assertEqual(r1["type"], "offer")
        self.assertEqual(r2["type"], "offer")
        self.assertLessEqual(r2["items"][0]["unit_price"], r1["items"][0]["unit_price"])

    def test_bad_round_values_do_not_break(self):
        sku = sku2()
        for rnd in (None, "3", 0, -4, 2.5, True, 10 ** 9, float("nan")):
            s = fresh()
            r = s.respond({"type": "request", "items": [line(sku, 1)], "text": "", "round": rnd})
            self.assertIn(r["type"], ("offer", "walk_away", "accept"))

    def test_non_dict_message(self):
        for m in (None, 5, "x", [], [1], True):
            r = fresh().respond(m)
            self.assertIn(r["type"], ("message", "walk_away"))

    def test_offers_are_monotone_down_when_buyer_stays_low(self):
        sku = sku2()
        s = fresh()
        prev = s.respond(request([line(sku, 1)]))["items"][0]["unit_price"]
        for rnd in range(2, 10):
            r = s.respond(counter([line(sku, 1, 1)], rnd=rnd))
            self.assertEqual(r["type"], "offer")
            cur = r["items"][0]["unit_price"]
            self.assertLessEqual(cur, prev)
            prev = cur
        self.assertGreaterEqual(prev, s.floor[sku])


class FullHarness(unittest.TestCase):
    def test_deal_closes_in_harness_and_is_policy_clean(self):
        sku = sku2()
        s = fresh()
        planned = s._price(sku, s._lam(2))
        res = harness_run(s, [request([line(sku, 1)]), counter([line(sku, 1, planned)])])
        self.assertEqual(res["ended"], "deal")
        self.assertEqual(res["violations"], [])

    def test_buyer_accepts_our_offer(self):
        sku = sku2()
        res = harness_run(fresh(), [request([line(sku, 1)]), {"type": "accept", "text": "ok"}])
        self.assertEqual(res["ended"], "deal")
        self.assertEqual(res["violations"], [])

    def test_seller_walks_at_last_turn_when_buyer_keeps_lowballing(self):
        sku = sku2()
        res = harness_run(fresh(), [request([line(sku, 1)])] + [counter([line(sku, 1, 1)])] * 12)
        self.assertEqual(res["ended"], "seller_walked")
        self.assertEqual(res["violations"], [])


if __name__ == "__main__":
    unittest.main()
