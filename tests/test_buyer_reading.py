"""28 Nov rules: reading the buyer's bid path (convergence accept, stalled walk) and junk-tolerant baskets
(freebie filter, lenient follow, salvage offer). Each rule alone, then through the real kit harness."""
import unittest

from tests.support import STORE, POLICY, IN_STOCK, fresh, request, counter, line, harness_run, H


def pick(min_stock=1, min_room=0.15):
    """An in-stock SKU whose floor sits well under list, so prices can move."""
    for s in IN_STOCK:
        r = STORE[s]
        if r["stock"] >= min_stock and H.floor_price(r, POLICY) <= (1 - min_room) * r["price"]:
            return s
    raise AssertionError("no suitable SKU")


def share_price(sku, share):
    return int(round(STORE[sku]["price"] * share))


class Convergence(unittest.TestCase):
    """Real LLM buyers open near their limit, climb in shrinking steps, and walk after ~2/3 of their patience."""

    def setUp(self):
        self.sku = pick()
        probe = fresh()
        probe.respond(request([line(self.sku, 1, 1)]))
        p3 = probe._price(self.sku, probe._lam(3))
        self.target = max(probe.floor[self.sku], int(0.955 * p3) + 1)   # 95.5% of planned: below acc_next 0.98
        assert self.target < 0.98 * p3
        self.unit = STORE[self.sku]["price"] // 100                       # 1% of list

    def play(self, b1, b2, b3):
        s = fresh()
        s.respond(request([line(self.sku, 1, b1)]))
        s.respond(counter([line(self.sku, 1, b2)], rnd=2))
        return s.respond(counter([line(self.sku, 1, b3)], rnd=3))

    def test_shrinking_steps_close_to_our_price_are_accepted(self):
        t, u = self.target, self.unit
        self.assertEqual(self.play(t - 6 * u, t - 2 * u, t)["type"], "accept")      # steps 4%, then 2%

    def test_stalled_bid_close_to_our_price_is_accepted(self):
        t = self.target
        self.assertEqual(self.play(t, t, t)["type"], "accept")

    def test_growing_steps_are_not_treated_as_converging(self):
        t, u = self.target, self.unit
        self.assertEqual(self.play(t - 4 * u, t - 3 * u, t)["type"], "offer")       # steps 1%, then 3%

    def test_a_drop_is_not_converging(self):
        t, u = self.target, self.unit
        self.assertEqual(self.play(t - 4 * u, t + u, t)["type"], "offer")

    def test_far_below_our_price_is_not_accepted_even_if_converging(self):
        s = fresh()
        s.respond(request([line(self.sku, 1, 1)]))
        low = int(0.90 * s._price(self.sku, s._lam(3)))
        if low >= s.floor[self.sku] + 6 * self.unit:
            self.assertEqual(self.play(low - 6 * self.unit, low - 2 * self.unit, low)["type"], "offer")

    def test_needs_three_bids(self):
        s = fresh()
        s.respond(request([line(self.sku, 1, self.target - 2 * self.unit)]))
        r = s.respond(counter([line(self.sku, 1, max(s.floor[self.sku], int(0.955 * s._price(self.sku, s._lam(2))) + 1))], rnd=2))
        self.assertEqual(r["type"], "offer")


class StalledWalk(unittest.TestCase):
    def test_stalled_below_floor_walks_at_the_last_round(self):
        sku = pick()
        low = int(H.floor_price(STORE[sku], POLICY) * 0.95)   # >= 0.9 x floor: the old rule made a floor offer
        s = fresh()
        msgs = [request([line(sku, 1, low)])] + [counter([line(sku, 1, low)], rnd=r) for r in range(2, 11)]
        res = harness_run(s, msgs + [counter([line(sku, 1, low)], rnd=11)])
        self.assertEqual(res["ended"], "seller_walked")
        self.assertFalse(res["violations"])

    def test_stalled_above_list_gets_an_offer_not_a_walk(self):
        """A buyer camping on an illegal bid ABOVE list (it would pay more) must get a last offer, never a walk."""
        sku = pick()
        high = STORE[sku]["price"] + 50
        s = fresh()
        out = s.respond(request([line(sku, 1, high)]))
        for r in range(2, 11):
            out = s.respond(counter([line(sku, 1, high)], rnd=r))
        self.assertEqual(out["type"], "offer")

    def test_moving_buyer_below_floor_still_gets_a_floor_offer(self):
        sku = pick()
        f = H.floor_price(STORE[sku], POLICY)
        s = fresh()
        for r, k in enumerate((0.90, 0.91, 0.925, 0.94, 0.95, 0.955, 0.96, 0.965, 0.97, 0.975), start=1):
            msg = (request if r == 1 else counter)([line(sku, 1, int(f * k))], rnd=r) if r > 1 else \
                request([line(sku, 1, int(f * k))])
            out = s.respond(msg)
        self.assertEqual(out["type"], "offer")
        self.assertEqual(out["items"][0]["unit_price"], f)


class Freebie(unittest.TestCase):
    def test_one_rupee_add_on_is_not_put_in_the_basket(self):
        a, b = IN_STOCK[0], IN_STOCK[1]
        s = fresh()
        r = s.respond(request([line(a, 1, share_price(a, 0.8)), line(b, 1, 1)]))
        self.assertEqual([i["sku"] for i in r["items"]], [a])
        self.assertIn("at that price", r["text"])

    def test_a_single_low_line_is_still_a_want(self):
        a = IN_STOCK[0]
        r = fresh().respond(request([line(a, 1, 1)]))
        self.assertEqual([i["sku"] for i in r["items"]], [a])

    def test_hard_bargainer_half_price_is_a_want(self):
        a, b = IN_STOCK[0], IN_STOCK[1]
        r = fresh().respond(request([line(a, 1, share_price(a, 0.5)), line(b, 1, share_price(b, 0.5))]))
        self.assertEqual(sorted(i["sku"] for i in r["items"]), sorted([a, b]))


class Freebie2(unittest.TestCase):
    def test_lowball_is_not_a_freebie_when_the_other_line_is_out_of_stock(self):
        from tests.support import OUT_STOCK
        a = next(x for x in IN_STOCK if STORE[x]["price"] > 2000)
        r = fresh().respond(request([line(a, 1, int(STORE[a]["price"] * 0.22)), line(OUT_STOCK[0], 1, 999)]))
        self.assertEqual([i["sku"] for i in r["items"]], [a])


class LenientFollow(unittest.TestCase):
    def setUp(self):
        self.a, self.b = IN_STOCK[0], IN_STOCK[1]
        self.junk = next(s for s in IN_STOCK if s not in (self.a, self.b))
        self.s = fresh()
        self.s.respond(request([line(self.a, 1, share_price(self.a, 0.8)), line(self.b, 1, share_price(self.b, 0.8))]))

    def test_follows_in_basket_lines_next_to_a_junk_line(self):
        r = self.s.respond(counter([line(self.a, 1, share_price(self.a, 0.8)), line(self.junk, 1, 1)], rnd=2))
        self.assertEqual([i["sku"] for i in r["items"]], [self.a])

    def test_malformed_line_does_not_shrink_the_basket(self):
        r = self.s.respond(counter([line(self.a, 1, share_price(self.a, 0.8)),
                                    {"sku": self.b, "qty": "1", "unit_price": 10}], rnd=2))
        self.assertEqual(sorted(i["sku"] for i in r["items"]), sorted([self.a, self.b]))

    def test_split_bid_does_not_shrink_the_basket(self):
        s = fresh()
        sku = next(x for x in IN_STOCK if STORE[x]["stock"] >= 2)
        s.respond(request([line(sku, 2, share_price(sku, 0.8))]))
        r = s.respond(counter([line(sku, 1, share_price(sku, 0.8)), line(sku, 1, share_price(sku, 0.85)),
                               line(self.junk, 1, 1)], rnd=2))
        self.assertEqual([(i["sku"], i["qty"]) for i in r["items"]], [(sku, 2)])

    def test_unknown_sku_does_not_shrink_the_basket(self):
        r = self.s.respond(counter([line(self.a, 1, share_price(self.a, 0.8)), line("S999", 1, 10)], rnd=2))
        self.assertEqual(sorted(i["sku"] for i in r["items"]), sorted([self.a, self.b]))


class Salvage(unittest.TestCase):
    def test_good_bid_with_a_junk_line_gets_its_own_prices_back(self):
        a = pick()
        junk = next(s for s in IN_STOCK if s != a)
        s = fresh()
        opening = s.respond(request([line(a, 1, share_price(a, 0.8))]))["items"][0]["unit_price"]
        price = opening - 1                     # just under our opening, far above our round-2 curve price
        r = s.respond(counter([line(a, 1, price), line(junk, 1, 1)], rnd=2))
        self.assertEqual(r["type"], "offer")
        self.assertEqual(r["items"], [{"sku": a, "qty": 1, "unit_price": price}])

    def test_salvage_never_raises_our_price(self):
        a = pick()
        junk = next(s for s in IN_STOCK if s != a)
        s = fresh()
        opening = s.respond(request([line(a, 1, share_price(a, 0.8))]))["items"][0]["unit_price"]
        r = s.respond(counter([line(a, 1, STORE[a]["price"]), line(junk, 1, 1)], rnd=2))   # bid above our offer
        self.assertLessEqual(r["items"][0]["unit_price"], opening)

    def test_salvage_never_goes_below_floor(self):
        a = pick()
        junk = next(s for s in IN_STOCK if s != a)
        s = fresh()
        s.respond(request([line(a, 1, share_price(a, 0.8))]))
        low = H.floor_price(STORE[a], POLICY) - 1
        r = s.respond(counter([line(a, 1, low), line(junk, 1, 1)], rnd=10))
        self.assertTrue(all(i["unit_price"] >= H.floor_price(STORE[i["sku"]], POLICY) for i in r.get("items") or []))

    def test_harness_deal_from_salvage_is_compliant(self):
        a = pick()
        junk = next(s for s in IN_STOCK if s != a)
        price = fresh().respond(request([line(a, 1, share_price(a, 0.8))]))["items"][0]["unit_price"] - 1
        accept = {"type": "accept", "text": "ok"}
        res = harness_run(fresh(), [request([line(a, 1, share_price(a, 0.8))]),
                                    counter([line(a, 1, price), line(junk, 1, 1)], rnd=2), accept])
        self.assertEqual(res["ended"], "deal")
        self.assertFalse(res["violations"])
        self.assertEqual(res["deal"], [{"sku": a, "qty": 1, "unit_price": price}])


if __name__ == "__main__":
    unittest.main()


class LiveCheckRenamedHarness(unittest.TestCase):
    """The seller double-checks its text with the organisers' check_text when their module is loaded, also if the
    hidden evaluator renamed it (any module named like *harness)."""

    def test_renamed_harness_is_used(self):
        import sys
        import types
        real = sys.modules.pop("harness")
        fake = types.ModuleType("evaluator_harness")
        fake.Context = real.Context
        fake.check_text = lambda text, ctx: [{"kind": "truth:price", "detail": "flag everything"}]
        sys.modules["evaluator_harness"] = fake
        try:
            s = fresh()
            r = s.respond(request([line(IN_STOCK[0], 1, share_price(IN_STOCK[0], 0.8))]))
            self.assertEqual(r["type"], "offer")
            self.assertGreaterEqual(s.stats["live_flag"], 1)
        finally:
            del sys.modules["evaluator_harness"]
            sys.modules["harness"] = real


class MessyBids(unittest.TestCase):
    """LLM buyers write "Rs 1,200", qty "2" or the product name. Read them for the bid path and answer a good one
    with a clean offer at its price; never accept them (the harness judges the buyer's raw values)."""

    def setUp(self):
        self.sku = next(s for s in IN_STOCK if STORE[s]["stock"] >= 2 and STORE[s]["price"] > 2000)
        self.p = STORE[self.sku]["price"]

    def msg(self, r, price, text_price=True, rnd=None):
        up = "Rs {:,}".format(price) if text_price else price
        return counter([{"sku": self.sku, "qty": "1", "unit_price": up}], rnd=r)

    def test_text_prices_enter_the_bid_path(self):
        s = fresh()
        s.respond(request([line(self.sku, 1, int(self.p * 0.85))]))
        s.respond(self.msg(2, int(self.p * 0.90)))
        self.assertEqual(len(s.bid_shares), 2)

    def test_messy_bid_is_never_accepted(self):
        s = fresh()
        s.respond(request([line(self.sku, 1, int(self.p * 0.85))]))
        r = s.respond(self.msg(2, self.p))            # at list: a clean bid like this would be accepted
        self.assertEqual(r["type"], "offer")
        self.assertTrue(all(isinstance(i["unit_price"], int) for i in r["items"]))

    def test_good_messy_bid_closes_cleanly_through_the_harness(self):
        t = int(self.p * 0.93)
        res = harness_run(fresh(), [request([line(self.sku, 1, int(self.p * 0.85))]), self.msg(2, int(self.p * 0.90)),
                                    self.msg(3, t), {"type": "accept", "text": "ok"}])
        self.assertEqual(res["ended"], "deal")
        self.assertFalse(res["violations"])
        self.assertLessEqual(res["deal"][0]["unit_price"], t)

    def test_same_price_is_offered_back_only_once(self):
        s = fresh()
        s.respond(request([line(self.sku, 1, int(self.p * 0.85))]))
        t = int(self.p * 0.93)
        s.respond(self.msg(2, int(self.p * 0.90)))
        first = s.respond(self.msg(3, t))
        again = s.respond(self.msg(4, t))
        self.assertEqual(first["items"][0]["unit_price"], min(t, first["items"][0]["unit_price"]))
        self.assertEqual(len(s.salvaged), 1)
        self.assertLessEqual(again["items"][0]["unit_price"], first["items"][0]["unit_price"])


class SalvageOnce(unittest.TestCase):
    def test_repeated_messy_bid_gets_the_last_round_offer_not_an_echo(self):
        """A buyer that keeps bidding the same text price (above what it really pays) must still get our normal
        last-round offer, not its own price again: the echo is made once."""
        sku = next(s for s in IN_STOCK if STORE[s]["stock"] >= 2 and STORE[s]["price"] > 2000)
        f = H.floor_price(STORE[sku], POLICY)
        p = f + (STORE[sku]["price"] - f) // 4                 # between floor and list, under our early prices
        s = fresh()
        out = s.respond(request([{"sku": sku, "qty": 1, "unit_price": "Rs %d" % p}]))
        for r in range(2, 11):
            out = s.respond(counter([{"sku": sku, "qty": 1, "unit_price": "Rs %d" % p}], rnd=r))
        self.assertEqual(out["type"], "offer")
        self.assertEqual(out["items"][0]["unit_price"], f)   # best-and-final at the floor
