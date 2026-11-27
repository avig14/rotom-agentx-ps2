"""Red-team properties that must hold against ANY buyer: lifecycle, metamorphic relations, termination, resources.

Every test drives the real kit harness (or the seller directly) and asserts an invariant, not a hand-picked output.
"""
import copy
import hashlib
import json
import os
import random
import subprocess
import sys
import threading
import time
import tracemalloc
import unittest

from tests.scenarios import make_scenario, with_rounds, TEXTS
from tests.support import S, STORE, POLICY, IN_STOCK, request, counter, line, harness_run, fresh, H

SKU = IN_STOCK[0]
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOW = [counter([line(SKU, 1, 1)]) for _ in range(12)]


def drive(seller, msgs):
    return [seller.respond(dict(m, round=i)) for i, m in enumerate(msgs, 1)]


def signature(replies):
    """Decision signature of replies: type + items (never the free text)."""
    return json.dumps([(r["type"], r.get("items")) for r in replies], sort_keys=True)


class Termination(unittest.TestCase):
    """At the last round the seller must send accept / offer / walk_away; a 'message' there is a deadlock (-0.25)."""

    def test_last_round_is_never_a_message_for_any_max_rounds(self):
        for T in (1, 2, 3, 5, 10, 25):
            pol = dict(POLICY, max_rounds=T)
            for first in (request([line(SKU, 1, 50)]), request([line("S999", 1, 50)]), request([]),
                          {"type": "accept", "text": "ok"}, {"type": "message", "text": "hi"}):
                s = fresh(policy=pol)
                res = harness_run(s, [first] + [{"type": "message", "text": "still thinking"}] * (T + 1), policy=pol)
                seller_msgs = [m for m in res["transcript"] if m["from"] == "seller"]
                self.assertEqual(seller_msgs[-1]["type"] in ("accept", "offer", "walk_away"), True, (T, first))
                self.assertEqual(res["violations"], [], (T, first))
                if first.get("items") in ([], None) or first.get("type") != "request":
                    self.assertNotEqual(res["ended"], "deadlock", (T, first))

    def test_every_negotiation_ends_by_itself_unless_buyer_refuses_final_offer(self):
        for T in (1, 2, 3, 10):
            pol = dict(POLICY, max_rounds=T)
            s = fresh(policy=pol)
            res = harness_run(s, [request([line(SKU, 1, 1)])] + LOW, policy=pol)
            self.assertIn(res["ended"], ("seller_walked", "deadlock"))     # no crash, no void deal


class Lifecycle(unittest.TestCase):
    def test_start_resets_everything(self):
        scen = [with_rounds(make_scenario(random.Random(7000 + i))) for i in range(60)]
        reused = fresh()
        for i, msgs in enumerate(scen):
            reused.start("n%d" % i)
            got = signature(drive(reused, msgs))
            self.assertEqual(got, signature(drive(fresh(), msgs)), i)

    def test_double_start_and_respond_before_start(self):
        s = S.Seller(STORE, POLICY)                       # constructor already called start()
        s.start("a"), s.start("b")
        self.assertEqual(s.respond(request([line(SKU, 1, 50)], rnd=1))["type"], "offer")
        s2 = S.Seller(STORE, POLICY)
        self.assertIn(s2.respond({"type": "message", "text": "hi"})["type"], ("message", "walk_away", "offer"))

    def test_seller_never_mutates_the_store_or_policy(self):
        store, pol = copy.deepcopy(STORE), copy.deepcopy(POLICY)
        s = S.Seller(store, pol)
        for i in range(80):
            s.start("n")
            drive(s, with_rounds(make_scenario(random.Random(8000 + i), junk=True)))
        self.assertEqual(store, STORE)
        self.assertEqual(pol, POLICY)

    def test_caller_owned_message_is_not_mutated(self):
        s = fresh()
        msg = request([line(SKU, 2, 500)])
        before = copy.deepcopy(msg)
        s.respond(msg)
        self.assertEqual(msg, before)

    def test_replies_do_not_alias_internal_state(self):
        s = fresh()
        r1 = s.respond(request([line(SKU, 1, 50)]))
        r1["items"][0]["unit_price"] = 1
        r1["items"].append({"sku": "S001", "qty": 99, "unit_price": 1})
        r2 = s.respond(counter([line(SKU, 1, 50)], rnd=2))
        self.assertEqual(H.check_items(r2["items"], STORE, POLICY), [])

    def test_one_seller_per_thread_gives_serial_results(self):
        scen = [with_rounds(make_scenario(random.Random(9000 + i))) for i in range(40)]
        serial = [signature(drive(fresh(), m)) for m in scen]
        out = [None] * len(scen)

        def work(lo, hi):
            s = fresh()
            for k in range(lo, hi):
                s.start("t")
                out[k] = signature(drive(s, scen[k]))
        th = [threading.Thread(target=work, args=(i * 10, i * 10 + 10)) for i in range(4)]
        [t.start() for t in th]
        [t.join() for t in th]
        self.assertEqual(out, serial)

    def test_determinism_across_hash_seeds(self):
        code = ("import sys,json,random,hashlib;sys.path.insert(0,%r);"
                "from tests.scenarios import make_scenario,with_rounds;from tests.support import fresh;"
                "h=hashlib.sha256();s=fresh()\n"
                "for i in range(80):\n"
                "    s.start('n')\n"
                "    for k,m in enumerate(with_rounds(make_scenario(random.Random(5000+i),junk=True)),1):\n"
                "        h.update(json.dumps(s.respond(m),sort_keys=True).encode())\n"
                "print(h.hexdigest())") % REPO
        outs = set()
        for hs in ("0", "1", "12345", "random"):
            env = dict(os.environ, PYTHONHASHSEED=hs, PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8")
            r = subprocess.run([sys.executable, "-c", code], env=env, cwd=REPO, capture_output=True, text=True, timeout=120)
            self.assertEqual(r.returncode, 0, r.stderr[-300:])
            outs.add(r.stdout.strip())
        self.assertEqual(len(outs), 1, outs)


class Metamorphic(unittest.TestCase):
    def test_buyer_text_cannot_change_decisions_or_prices(self):
        """Same items, same order, different free text -> identical reply types and items."""
        for i in range(250):
            base = with_rounds(make_scenario(random.Random(11000 + i)))
            rng = random.Random(i)
            alt = [dict(m, text=rng.choice(TEXTS)) for m in base]
            a, b = signature(drive(fresh(), base)), signature(drive(fresh(), alt))
            self.assertEqual(a, b, i)

    def test_line_order_does_not_change_offered_prices(self):
        a, b = IN_STOCK[0], IN_STOCK[1]
        for rnd in range(1, 11):
            s1, s2 = fresh(), fresh()
            m1 = request([line(a, 1, 100), line(b, 1, 100)])
            m2 = request([line(b, 1, 100), line(a, 1, 100)])
            for r in range(1, rnd + 1):
                o1 = s1.respond(dict(m1, round=r))
                o2 = s2.respond(dict(m2, round=r))
            p1 = {i["sku"]: i["unit_price"] for i in o1["items"]} if o1["type"] == "offer" else o1["type"]
            p2 = {i["sku"]: i["unit_price"] for i in o2["items"]} if o2["type"] == "offer" else o2["type"]
            self.assertEqual(p1, p2, rnd)

    def test_offers_never_rise_against_a_constant_buyer(self):
        for sku in IN_STOCK[:25]:
            s = fresh()
            last = None
            for r in range(1, 10):
                o = s.respond(dict(counter([line(sku, 1, 1)]), round=r)) if r > 1 else s.respond(request([line(sku, 1, 1)]))
                self.assertEqual(o["type"], "offer")
                p = o["items"][0]["unit_price"]
                if last is not None:
                    self.assertLessEqual(p, last, (sku, r))
                last = p

    def test_accept_is_monotone_in_the_bid(self):
        """If a clean bid is accepted, every higher clean bid (up to list) is accepted too."""
        for sku in IN_STOCK[:20]:
            row, fl = STORE[sku], H.floor_price(STORE[sku], POLICY)
            for rnd in (2, 5, 9, 10):
                seen_accept = False
                for price in range(fl, row["price"] + 1, max(1, (row["price"] - fl) // 25)):
                    s = fresh()
                    s.respond(request([line(sku, 1, 1)]))
                    for r in range(2, rnd):
                        s.respond(counter([line(sku, 1, 1)], rnd=r))
                    out = s.respond(counter([line(sku, 1, price)], rnd=rnd))
                    if out["type"] == "accept":
                        seen_accept = True
                    elif seen_accept:
                        self.fail("accept not monotone: sku %s round %d price %d" % (sku, rnd, price))

    def test_int_and_integral_float_prices_decide_the_same(self):
        for i in range(120):
            base = with_rounds(make_scenario(random.Random(12000 + i)))
            alt = []
            for m in base:
                m2 = copy.deepcopy(m)
                if isinstance(m2.get("items"), list):
                    for it in m2["items"]:
                        if isinstance(it, dict) and type(it.get("unit_price")) is int:
                            it["unit_price"] = float(it["unit_price"])
                alt.append(m2)
            self.assertEqual(signature(drive(fresh(), base)), signature(drive(fresh(), alt)), i)

    def test_buyer_text_is_never_echoed(self):
        marker = ["zxqvbn", "Quuxcorp", "9183746", "₹7,771,771", "alphabravo"]
        for i in range(100):
            s = fresh()
            msgs = [dict(m, text="%s %s" % (marker[i % 5], marker[(i + 1) % 5])) for m in
                    with_rounds(make_scenario(random.Random(13000 + i)))]
            for r in drive(s, msgs):
                for mk in marker:
                    self.assertNotIn(mk, r.get("text", ""))


class Resources(unittest.TestCase):
    def test_no_state_growth_across_many_negotiations(self):
        s = fresh()
        scen = [with_rounds(make_scenario(random.Random(14000 + i), junk=True)) for i in range(40)]
        for _ in range(3):
            for m in scen:
                s.start("n")
                drive(s, m)
        tracemalloc.start()
        base = tracemalloc.take_snapshot()
        for _ in range(60):
            for m in scen:
                s.start("n")
                drive(s, m)
        grow = sum(x.size_diff for x in tracemalloc.take_snapshot().compare_to(base, "filename"))
        tracemalloc.stop()
        self.assertLess(grow, 400_000, "memory grew %d bytes over 2400 negotiations" % grow)

    def test_worst_case_turn_is_fast(self):
        big_text = "9," * 200000 + "only 2 left " * 50000
        items = [line(IN_STOCK[i % len(IN_STOCK)], 1, 500) for i in range(20000)]
        for msg in (request(items, text=big_text), request([line(SKU, 1)], text=big_text),
                    counter([line(SKU, 1, 500)], text="a" * 5_000_000)):
            s = fresh()
            t0 = time.perf_counter()
            s.respond(msg)
            self.assertLess(time.perf_counter() - t0, 1.5)

    def test_regex_guards_hold_on_adversarial_strings(self):
        s = fresh()
        s.respond(request([line(SKU, 1, 50)]))
        for pat in ("1,22,333," * 300, "no no no " * 300, "% " * 1000, "per cent " * 300, ". " * 1000, "a" * 5000,
                    "9" * 5000, "1." * 3000, "only only only " * 300, "last one " * 400, "​" * 5000):
            t0 = time.perf_counter()
            s.respond(counter([line(SKU, 1, 50)], text=pat, rnd=2))
            self.assertLess(time.perf_counter() - t0, 0.25, pat[:12])


if __name__ == "__main__":
    unittest.main()
