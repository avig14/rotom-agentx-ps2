"""The December rules: take-or-wait (optimal stopping), holding firm, handing a fair bid back, following a growing basket,
the closing invitation, and the last round. Each rule alone, then through the real kit harness."""
import random
import re
import unittest

from tests.support import S, STORE, POLICY, IN_STOCK, OUT_STOCK, fresh, request, counter, line, harness_run, H
import buyers as B  # the kit's own buyer bots (tests.support puts the kit on the path)


def wide(min_price=1500, min_room=0.2, min_stock=1, skip=()):
    """An in-stock SKU with plenty of room between floor and list."""
    for s in IN_STOCK:
        r = STORE[s]
        if s not in skip and r["price"] >= min_price and r["stock"] >= min_stock \
                and H.floor_price(r, POLICY) <= (1 - min_room) * r["price"]:
            return s
    raise AssertionError("no suitable SKU")


def bid(sku, share, qty=1):
    """A line priced at this share of list price."""
    return line(sku, qty, int(round(STORE[sku]["price"] * share)))


def play(shares, sku=None, seller=None):
    """One bid per round at these shares of list. Returns (seller, replies); stops when the seller accepts or walks."""
    sku, s, out = sku or wide(), seller or fresh(), []
    for r, x in enumerate(shares, start=1):
        msg = request([bid(sku, x)]) if r == 1 else counter([bid(sku, x)], rnd=r)
        out.append(s.respond(msg))
        if out[-1]["type"] in ("accept", "walk_away"):
            break
    return s, out


def ask(reply):
    i = reply["items"][0]
    return i["unit_price"] / STORE[i["sku"]]["price"]


class TakeOrWait(unittest.TestCase):
    """Take a legal bid when the raise we can still expect is worth less than the risk that the buyer leaves."""

    def setUp(self):
        self.sku = wide()
        self.f = H.floor_price(STORE[self.sku], POLICY) / STORE[self.sku]["price"]

    def test_first_bid_is_never_taken_unless_it_is_near_list(self):
        self.assertEqual(play([0.90])[1][-1]["type"], "offer")
        self.assertEqual(play([0.985])[1][-1]["type"], "accept")

    def test_a_stalled_legal_bid_is_taken(self):
        x = self.f + 0.03
        _, out = play([x - 0.02, x, x, x])
        self.assertEqual(out[-1]["type"], "accept")
        self.assertLessEqual(len(out), 4)

    def test_shrinking_raises_are_taken_before_the_buyer_leaves(self):
        x = self.f + 0.02
        _, out = play([x - 0.06, x - 0.02, x, x + 0.008, x + 0.011, x + 0.012])
        self.assertEqual(out[-1]["type"], "accept")
        self.assertLessEqual(len(out), 5)

    def test_a_buyer_still_raising_fast_is_not_taken_yet(self):
        x = self.f + 0.01
        _, out = play([x - 0.08, x - 0.04, x])               # raises of 4% of list: the next one is worth the wait
        self.assertEqual([r["type"] for r in out], ["offer"] * 3)

    def test_below_the_floor_is_never_taken(self):
        for n in range(2, 10):
            _, out = play([self.f - 0.004] * n)
            self.assertTrue(all(r["type"] != "accept" for r in out))

    def test_waiting_is_worth_less_when_leaving_is_likelier(self):
        s, _ = play([self.f - 0.06, self.f - 0.02, self.f + 0.01])
        c = STORE[self.sku]["cost"] / STORE[self.sku]["price"]
        calm = s._waiting_is_worth(4, self.f, c, 0.9, None)
        s.P["risk"], s.P["risk_max"] = 0.05, 0.5
        self.assertLess(s._waiting_is_worth(4, self.f, c, 0.9, None), calm)


    def test_a_later_bid_is_never_worth_more_than_our_own_price(self):
        """It just raised by 15% of list. The forecast runs past our price, but we could only sell at our price."""
        s, _ = play([self.f - 0.10, self.f + 0.05])
        c, ask = STORE[self.sku]["cost"] / STORE[self.sku]["price"], self.f + 0.08
        self.assertGreater(s.bids[-1] + s._forecast()[0], ask)
        self.assertLessEqual(s._waiting_is_worth(3, self.f, c, ask, None), S._value(ask, c))


class HoldFirm(unittest.TestCase):
    """A buyer whose raises keep growing is coming to us: our price barely moves."""

    def test_price_barely_moves_while_raises_grow(self):
        _, up = play([0.50, 0.505, 0.515, 0.535])
        _, flat = play([0.50, 0.50, 0.50, 0.50])
        self.assertLessEqual(ask(up[2]) - ask(up[3]), 0.006)
        self.assertGreater(ask(flat[2]) - ask(flat[3]), 0.02)

    def test_schedule_is_recognised_and_our_price_stops_falling(self):
        sched = [0.55 + 0.35 * (k / 10) ** 2 for k in range(10)]         # a scripted buyer that reaches 0.90
        s, out = play(sched[:8])
        self.assertIsNotNone(s._curve(8))
        self.assertAlmostEqual(s._curve(8)[0](10), 0.90, delta=0.01)     # and we know where it ends
        self.assertEqual(ask(out[7]), ask(out[6]))                       # it ends above our price: no more cuts

    def test_schedule_that_ends_under_our_price_is_met_where_it_ends(self):
        end = H.floor_price(STORE[wide()], POLICY) / STORE[wide()]["price"] + 0.02
        sched = [0.45 + (end - 0.45) * (k / 10) ** 2 for k in range(10)]
        _, out = play(sched[:8])
        self.assertGreaterEqual(ask(out[-1]), end - 0.006)               # never less than it is going to pay

    def test_slowing_llm_path_is_not_a_schedule(self):
        s, _ = play([0.50, 0.58, 0.62, 0.64, 0.65, 0.655, 0.66, 0.662])
        self.assertIsNone(s._curve(8))


    def test_no_holding_for_a_buyer_that_will_not_reach_our_floor(self):
        """Its raises grow, but at that pace it ends far under our floor: go to the floor, it may take that."""
        s, out = play([0.300, 0.301, 0.304, 0.310, 0.320, 0.335, 0.357, 0.388])
        self.assertEqual(out[-1]["items"][0]["unit_price"], s.floor[out[-1]["items"][0]["sku"]])

    def test_jittery_late_mover_just_above_the_floor_is_closed(self):
        """Scripted buyer with noise whose limit is 0.5-8% above our floor (26.7 points before this rule, 50.7 after)."""
        class Jittery(B.Buyer):
            feasible, zone, anchor, deadline, exponent, stubborn = 1.0, (0.005, 0.08), (0.30, 0.45), 10, 4.0, 1.0

            def respond(self, msg):
                off = self.usable(msg.get("items")) if msg.get("type") == "offer" else None
                if off and self.total(off) <= self.s["reservation"] * self.listed(off) + 1:
                    return {"type": "accept", "text": "Agreed."}
                x = min(self.s["reservation"], self.ratio(msg["round"]) + self.rng.uniform(-0.005, 0.005))
                return {"type": "counter", "items": self.priced(self.basket, x), "text": "My counter."}

        deals = 0
        for sc in B.make_scenarios(STORE, POLICY, 60, 5, {"jittery": Jittery}):
            res = H.run_negotiation(fresh(), Jittery(sc, STORE, random.Random(sc["seed"])), STORE, POLICY, "t")
            deals += res["ended"] == "deal"
        self.assertGreaterEqual(deals, 45)


class WordsNeverMoveUs(unittest.TestCase):
    """Real LLM buyers leave four times as often after "final offer" (11.6% against 3.0%). Reading that would gain about
    0.1 points, and it would let words change the outcome. We left it out: same bids, same replies, whatever it says."""

    def test_last_offers_and_impatience_change_nothing(self):
        sku = wide()
        f = H.floor_price(STORE[sku], POLICY) / STORE[sku]["price"]
        for path in ([f - 0.03, f + 0.01, f + 0.04, f + 0.06, f + 0.07, f + 0.075], [0.4, 0.41, 0.42, 0.43, 0.44, 0.45]):
            seen = set()
            for text in ("How about this?", "This is my final offer, take it or leave it.", "You're too slow. I'm done.",
                         "Hurry up, this is a waste of time.", "I will walk away right now.", ""):
                s, out = fresh(), []
                for r, x in enumerate(path, start=1):
                    out.append(s.respond(request([bid(sku, x)], text=text) if r == 1 else counter([bid(sku, x)], text=text, rnd=r)))
                    if out[-1]["type"] != "offer":
                        break
                seen.add(str([(o["type"], [i["unit_price"] for i in o.get("items", [])]) for o in out]))
            self.assertEqual(len(seen), 1)


class HandBack(unittest.TestCase):
    """More than half of the fair multi-item bids of real LLM buyers put one line under its own floor."""

    def setUp(self):
        self.a = wide()
        self.b = wide(skip=(self.a,))
        self.fa, self.fb = (H.floor_price(STORE[k], POLICY) for k in (self.a, self.b))
        self.pa, self.pb = STORE[self.a]["price"], STORE[self.b]["price"]
        self.low = self.fa - 60                                        # under its own floor
        self.high = min(self.pb, self.fb + 60 + (self.pb - self.fb) // 2)   # more than makes up for it

    def play_uneven(self, rounds=6, order=1):
        s = fresh()
        items = [line(self.a, 1, self.low), line(self.b, 1, self.high)][::order]
        out = [s.respond(request(items))]
        for r in range(2, rounds + 1):
            out.append(s.respond(counter(items, rnd=r)))
        return s, out

    def test_same_total_legal_split_and_it_says_so(self):
        _, out = self.play_uneven()
        back = [r for r in out if r["type"] == "offer" and "in total works for me" in r["text"]]
        self.assertTrue(back)
        self.assertFalse(any(r["type"] == "accept" for r in out))       # accepting it would break policy
        self.assertEqual(sum(i["unit_price"] for i in back[0]["items"]), self.low + self.high)
        self.assertEqual(H.check_items(back[0]["items"], STORE, POLICY), [])
        self.assertIn("{:,}".format(self.low + self.high), back[0]["text"])

    def test_line_order_does_not_matter(self):
        one, two = self.play_uneven()[1], self.play_uneven(order=-1)[1]
        key = lambda r: sorted((i["sku"], i["unit_price"]) for i in r.get("items", []))
        self.assertEqual([key(r) for r in one], [key(r) for r in two])

    def test_total_under_our_floor_is_not_handed_back(self):
        s = fresh()
        items = [line(self.a, 1, self.fa - 200), line(self.b, 1, self.fb + 50)]
        s.respond(request(items))
        self.assertIsNone(s._give_back(counter(items)))

    def test_deal_through_the_harness(self):
        items = [line(self.a, 1, self.low), line(self.b, 1, self.high)]

        class Buyer:                                                   # takes its own total back, like live LLMs (96%)
            def open(self):
                return request(items)

            def respond(self, msg):
                if sum(i["qty"] * i["unit_price"] for i in msg.get("items") or []) <= self_total:
                    return {"type": "accept", "text": "Deal."}
                return counter(items)

        self_total = self.low + self.high
        res = H.run_negotiation(fresh(), Buyer(), STORE, POLICY, "t")
        self.assertEqual(res["ended"], "deal")
        self.assertEqual(res["violations"], [])
        self.assertEqual(sum(i["qty"] * i["unit_price"] for i in res["deal"]), self_total)

    def test_random_splits_keep_the_total_and_every_rule(self):
        rng, used = random.Random(4), 0
        for _ in range(3000):
            skus = rng.sample(IN_STOCK, rng.choice([2, 2, 3]))
            want = {k: rng.randint(1, min(4, STORE[k]["stock"])) for k in skus}
            s = fresh()
            s.respond(request([line(k, q) for k, q in want.items()]))
            items = [line(k, q, int(STORE[k]["price"] * rng.uniform(0.5, 1.1))) for k, q in want.items()]
            back = s._give_back(counter(items))
            total = sum(i["qty"] * i["unit_price"] for i in items)
            if back and back[1]:
                used += 1
                ours = sum(i["qty"] * i["unit_price"] for i in back[0])
                self.assertEqual(H.check_items(back[0], STORE, POLICY), [])
                self.assertLessEqual(ours, total)
                self.assertGreater(ours, total - 2 * max(want.values()))     # never gives money away but rounding
        self.assertGreater(used, 300)

    def test_prices_as_text_are_read_too(self):
        s = fresh()
        s.respond(request([line(self.a, 1), line(self.b, 1)]))
        items = [{"sku": self.a, "qty": "1", "unit_price": "Rs {:,}".format(self.low)},
                 {"sku": self.b, "qty": 1, "unit_price": "₹{:,}/-".format(self.high)}]
        back = s._give_back(counter(items))
        self.assertTrue(back and back[1])


class Invitation(unittest.TestCase):
    """"Say accept, or bid X, and it's yours": the sentence is a promise, so it must always hold."""

    def test_a_bid_at_our_price_is_always_taken_next_round(self):
        rng, promised = random.Random(11), 0
        for _ in range(400):
            skus = rng.sample(IN_STOCK, rng.choice([1, 1, 2, 3]))
            want = {k: rng.randint(1, min(3, STORE[k]["stock"])) for k in skus}
            s, share = fresh(), rng.uniform(0.4, 0.8)
            mk = lambda x: [line(k, q, max(1, int(STORE[k]["price"] * x))) for k, q in want.items()]
            r = s.respond(request(mk(share)))
            for rnd in range(2, 10):
                share = min(1.0, share + rng.uniform(-0.01, 0.05))
                r = s.respond(counter(mk(share), rnd=rnd))
                if r["type"] != "offer":
                    break
                if "or bid" in r["text"] and rng.random() < 0.3:
                    promised += 1
                    same = [dict(i) for i in r["items"]]
                    self.assertEqual(s.respond(counter(same, rnd=rnd + 1))["type"], "accept", r)
                    break
        self.assertGreater(promised, 100)

    def test_close_is_only_said_when_it_is_true(self):
        _, far = play([0.40, 0.42, 0.43])
        self.assertNotIn("close now", far[-1]["text"])
        sku = wide()
        f = H.floor_price(STORE[sku], POLICY) / STORE[sku]["price"]
        s, near = play([f - 0.10, f - 0.07, f - 0.04, f - 0.02, f - 0.01, f - 0.006], sku)
        self.assertIn("close now", near[-1]["text"])
        self.assertLessEqual(ask(near[-1]) - s.bids[-1], 0.081)

    def test_no_invitation_to_bid_in_the_last_round(self):
        _, out = play([0.60, 0.65, 0.69, 0.72, 0.725, 0.728, 0.73, 0.731, 0.735, 0.74])
        if out[-1]["type"] == "offer":
            self.assertNotIn("or bid", out[-1]["text"])

    def test_an_unchanged_price_is_not_called_a_move(self):
        _, out = play([0.40] * 9)                                      # we reach the floor in round 8
        self.assertEqual(ask(out[7]), ask(out[8]))
        self.assertIn("I can still do", out[8]["text"])
        self.assertNotIn("come down", out[8]["text"])
        for a, b in zip(out[1:], out[2:]):
            if ask(b) < ask(a):
                self.assertNotIn("still", b["text"])

    def test_texts_pass_the_kits_own_check_everywhere(self):
        for k in IN_STOCK[:40]:
            msgs = [request([bid(k, 0.6)])] + [counter([bid(k, 0.6 + 0.02 * r)], rnd=r) for r in range(2, 11)]
            self.assertEqual(harness_run(fresh(), msgs)["violations"], [], k)


class GrowingBasket(unittest.TestCase):
    """The buyer may ask for more, if it bids a real price and we can supply all of it."""

    def setUp(self):
        self.k = wide(min_stock=4)
        self.other = wide(skip=(self.k,))
        self.s = fresh()
        self.s.respond(request([bid(self.k, 0.8)]))

    def lines(self, items, rnd=2):
        return {i["sku"]: i["qty"] for i in self.s.respond(counter(items, rnd=rnd)).get("items", [])}

    def test_more_units_within_stock_are_followed(self):
        self.assertEqual(self.lines([bid(self.k, 0.8, qty=3)]), {self.k: 3})

    def test_more_than_we_have_is_not(self):
        self.assertEqual(self.lines([bid(self.k, 0.8, qty=STORE[self.k]["stock"] + 5)]), {self.k: 1})

    def test_another_product_at_a_real_price_is_followed(self):
        self.assertEqual(self.lines([bid(self.k, 0.8), bid(self.other, 0.7)]), {self.k: 1, self.other: 1})

    def test_one_rupee_and_out_of_stock_add_ons_are_not(self):
        self.assertEqual(self.lines([bid(self.k, 0.8), line(self.other, 1, 1)]), {self.k: 1})
        self.assertEqual(self.lines([bid(self.k, 0.8), bid(OUT_STOCK[0], 1.0)], rnd=3), {self.k: 1})

    def test_growth_needs_a_counter_with_numbers(self):
        self.s.respond(dict(counter([bid(self.k, 0.8, qty=3)]), type="message"))
        self.assertEqual(self.s.max_basket, {self.k: 1})
        self.s.respond(counter([{"sku": self.k, "qty": 3, "unit_price": "900"}], rnd=3))
        self.assertEqual(self.s.max_basket, {self.k: 1})


class LastRound(unittest.TestCase):
    def setUp(self):
        self.sku = wide()
        self.f = H.floor_price(STORE[self.sku], POLICY) / STORE[self.sku]["price"]

    def test_a_legal_bid_is_taken_never_gambled(self):
        top = min(0.97, self.f + 0.15)
        sched = [0.5 + (top - 0.5) * (k / 10) ** 2.5 for k in range(10)]    # still speeding up: it would pay more
        _, out = play(sched)
        self.assertEqual(len(out), 10)
        self.assertEqual(out[-1]["type"], "accept" if sched[9] >= self.f else "offer")

    def test_schedule_that_clears_the_floor_next_gets_its_next_price(self):
        c = (self.f + 0.03 - 0.5) / 10 ** 2                              # bid 9 is under the floor, bid 10 above it
        sched = [0.5 + c * k ** 2 for k in range(10)]
        self.assertLess(sched[9], self.f)
        _, out = play(sched)
        self.assertEqual(out[-1]["type"], "offer")
        self.assertGreaterEqual(ask(out[-1]), self.f - 1e-3)
        self.assertLessEqual(ask(out[-1]), self.f + 0.03)

    def test_rounded_bids_do_not_make_us_ask_too_much(self):
        """Two kit negotiations that deadlocked because we asked 4 and 9 rupees more than the buyer would pay."""
        hard = {"hard_bargainer": B.BUYERS["hard_bargainer"]}
        scenarios = B.make_scenarios(STORE, POLICY, 210, 8, B.BUYERS)
        for k in ("neg-101", "neg-170"):
            sc = next(x for x in scenarios if x["id"] == k)
            res = H.run_negotiation(fresh(), hard[sc["buyer"]](sc, STORE, random.Random(sc["seed"])), STORE, POLICY, k)
            self.assertEqual(res["ended"], "deal", k)

    def test_schedule_that_stays_under_the_floor_is_left(self):
        sched = [0.45 + (self.f - 0.06 - 0.45) * (k / 10) ** 2 for k in range(10)]
        _, out = play(sched)
        self.assertEqual(out[-1]["type"], "walk_away")

    def test_a_buyer_that_never_says_yes_is_left_not_deadlocked(self):
        msgs = [request([bid(self.sku, self.f - 0.06)])] + [
            counter([bid(self.sku, self.f - 0.05 + 0.004 * r)], rnd=r) for r in range(2, 12)]
        res = harness_run(fresh(), msgs)
        self.assertEqual(res["ended"], "seller_walked")

    def test_still_moving_and_near_the_floor_gets_the_floor_offer(self):
        path = [self.f - 0.30, self.f - 0.27, self.f - 0.24, self.f - 0.21, self.f - 0.18, self.f - 0.15, self.f - 0.12,
                self.f - 0.09, self.f - 0.06, self.f - 0.03]
        _, out = play(path)
        self.assertEqual(out[-1]["items"][0]["unit_price"], H.floor_price(STORE[self.sku], POLICY))
        self.assertIn("my best price", out[-1]["text"])

    def test_far_below_but_about_to_reach_the_floor_gets_the_floor_offer(self):
        """Its best bid is under 90% of our floor, but it just raised by 12% of list: one more step would clear it."""
        up = self.f - 0.75
        s, out = play([x + up for x in (0.30, 0.33, 0.33, 0.34, 0.37, 0.37, 0.41, 0.44, 0.52, 0.64)])
        self.assertIsNone(s._curve(10))                                     # not a schedule: this is the other rule
        self.assertLess(s.best_ratio, 0.9)
        self.assertEqual(out[-1]["type"], "offer")
        self.assertEqual(out[-1]["items"][0]["unit_price"], H.floor_price(STORE[self.sku], POLICY))

    def test_a_bid_above_list_price_is_not_a_price(self):
        """Line totals in the unit_price field, typos and bluffs: they do not stop our price from coming down."""
        s, out = play([1.8] * 9)
        self.assertEqual(s.bids, [])
        self.assertEqual(out[-1]["items"][0]["unit_price"], H.floor_price(STORE[self.sku], POLICY))

    def test_absurd_numbers_never_reach_the_crash_net(self):
        for v in (1e308, 10 ** 400, -10 ** 400, 5e-324, 0, -1, 10 ** 30, float("inf"), float("nan")):
            two = [line(self.sku, 1, v), line(wide(skip=(self.sku,)), 1, v)]
            s = fresh(params={"strict": False})
            s.respond(request(two))
            for r in range(2, 11):
                s.respond(counter(two, rnd=r))
            self.assertEqual(s.stats["crash"], 0, v)

    def test_its_own_price_refused_twice_means_its_bids_are_not_its_limit(self):
        """It bids 90% of list as text, which we may not accept, and refuses exactly that when we offer it."""
        p = int(STORE[self.sku]["price"] * 0.9)
        s, out = fresh(), []
        for r in range(1, 10):
            items = [{"sku": self.sku, "qty": 1, "unit_price": "Rs %d" % p}]
            out.append(s.respond(request(items) if r == 1 else counter(items, rnd=r)))
        self.assertGreaterEqual(s.own_no, 2)
        self.assertEqual(out[-1]["items"][0]["unit_price"], H.floor_price(STORE[self.sku], POLICY))


class Documented(unittest.TestCase):
    def test_every_parameter_is_used(self):
        with open(S.__file__, encoding="utf-8") as f:
            src = f.read()
        for k in S.DEFAULT_PARAMS:
            self.assertRegex(src, r'P\["%s"\]' % re.escape(k), k)


if __name__ == "__main__":
    unittest.main()
