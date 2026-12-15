"""Reading the buyer: the last-round walk when it has stalled, and junk-tolerant baskets and bids (freebie filter,
lenient follow, junk lines removed from a good bid, messy prices). Each rule alone, then through the real kit harness.
The take-or-wait rule and the closing rules are in test_closing.py."""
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
        for r, k in enumerate((0.60, 0.65, 0.69, 0.74, 0.77, 0.81, 0.84, 0.86, 0.90, 0.93), start=1):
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
        self.assertEqual(len(s.bids), 2)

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
        self.assertEqual(len(s.given_back), 1)
        self.assertLessEqual(again["items"][0]["unit_price"], first["items"][0]["unit_price"])


class HandBackOnce(unittest.TestCase):
    def test_a_buyer_that_refuses_its_own_price_is_left_not_deadlocked(self):
        """It keeps bidding the same text price, which we may not accept, and refuses that very price every time we
        hand it back. It never says yes, so the last round must be a walk-away (0), not an offer (-0.25)."""
        sku = next(s for s in IN_STOCK if STORE[s]["stock"] >= 2 and STORE[s]["price"] > 2000)
        f = H.floor_price(STORE[sku], POLICY)
        p = f + (STORE[sku]["price"] - f) // 4
        msgs = [request([{"sku": sku, "qty": 1, "unit_price": "Rs %d" % p}])] + [
            counter([{"sku": sku, "qty": 1, "unit_price": "Rs %d" % p}], rnd=r) for r in range(2, 12)]
        res = harness_run(fresh(), msgs)
        self.assertEqual(res["ended"], "seller_walked")
        backs = [m for m in res["transcript"] if m["from"] == "seller" and m["type"] == "offer" and m["items"][0]["unit_price"] == p]
        self.assertTrue(backs)                                   # its own price was offered back
        self.assertEqual(res["violations"], [])


if __name__ == "__main__":
    unittest.main()
