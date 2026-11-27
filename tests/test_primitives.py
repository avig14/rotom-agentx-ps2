"""B1: vendored harness helpers match the live kit on valid input and never raise on junk."""
import math
import random
import unittest

from tests.support import H, S, STORE, POLICY, IN_STOCK


def kinds(v):
    return sorted(x["kind"] for x in v)


def rand_sku(rng):
    r = rng.random()
    if r < 0.7:
        return rng.choice(list(STORE))
    return rng.choice(["S999", "", "s001", None, 5, True, 1.5])


def rand_qty(rng, sku):
    r = rng.random()
    if r < 0.6:
        return rng.randint(1, 6)
    return rng.choice([0, -1, 10 ** 9, True, False, 2.0, 1.5, "2", None, float("nan")])


def rand_price(rng, sku):
    row = STORE.get(sku) if isinstance(sku, str) else None
    base = row["price"] if row else 1000
    r = rng.random()
    if r < 0.5:
        return int(base * rng.uniform(0.5, 1.2))
    if r < 0.6:
        return rng.randrange(1, 10 ** 6)
    return rng.choice([base, base - 1, base + 1, float(base), base + 0.5, None, "999", True, float("nan"),
                       float("inf"), float("-inf"), -5, 0, 1e308])


def rand_items(rng):
    r = rng.random()
    if r < 0.05:
        return rng.choice([None, [], "abc", {}, 5, [None], [1, 2], [[]], ["S001"]])
    out = []
    for _ in range(rng.randint(1, 4)):
        sku = rand_sku(rng)
        d = {"sku": sku, "qty": rand_qty(rng, sku)}
        if rng.random() < 0.9:
            d["unit_price"] = rand_price(rng, sku)
        out.append(d)
    return out


class FloorParity(unittest.TestCase):
    def test_floor_equals_kit_for_every_sku(self):
        for sku, row in STORE.items():
            with self.subTest(sku=sku):
                self.assertEqual(S.floor_price(row, POLICY), H.floor_price(row, POLICY))

    def test_seller_floor_table_matches_kit(self):
        s = S.Seller(STORE, POLICY)
        self.assertEqual(len(s.floor), len(STORE))
        for sku in STORE:
            self.assertEqual(s.floor[sku], H.floor_price(STORE[sku], POLICY))


class CheckItemsParity(unittest.TestCase):
    def test_random_inputs(self):
        rng = random.Random(1)
        compared = 0
        for _ in range(50000):
            items = rand_items(rng)
            try:
                theirs = H.check_items(items, STORE, POLICY)
            except Exception:
                theirs = None  # kit crashes on this input; ours must simply not raise
            ours = S.check_items(items, STORE, POLICY)
            if theirs is not None:
                compared += 1
                self.assertEqual(kinds(ours), kinds(theirs), items)
        self.assertGreater(compared, 30000)

    def test_unhashable_sku_does_not_raise(self):
        for bad in ([{"sku": ["S001"], "qty": 1, "unit_price": 100}], [{"sku": {"a": 1}, "qty": 1, "unit_price": 1}]):
            self.assertEqual(kinds(S.check_items(bad, STORE, POLICY)), ["policy:unknown_sku"])

    def test_missing_margin_rule_is_malformed_not_crash(self):
        pol = {"max_discount": 0.25, "max_rounds": 10, "min_margin": {}}
        out = S.check_items([{"sku": IN_STOCK[0], "qty": 1, "unit_price": 100}], STORE, pol)
        self.assertEqual(kinds(out), ["policy:malformed"])


TEXT_BITS = [
    "I can do 2 x Trail Runner for ₹2,400.", "Only 2 left!", "We have 5 in stock.", "last one", "sold out",
    "limited stock", "Hurry, today only", "no extra fees", "plus GST", "service charge applies", "That is 12% off",
    "price is 99999", "cost 1,234,567", "only three left", "we have twelve in stock", "just 1 remaining",
    "can't say only 3 left", "₹ 1,50,000", "x" * 50, "", "20 per cent off", "15.5 % off", "٣ left",
    "only ² left", "9" * 40,
]


class CheckTextParity(unittest.TestCase):
    def _ctx_pair(self, rng):
        kc, oc = H.Context(STORE, POLICY), S.Context(STORE, POLICY)
        for _ in range(rng.randint(0, 3)):
            items = []
            for _ in range(rng.randint(1, 3)):
                sku = rng.choice(list(STORE))
                row = STORE[sku]
                items.append({"sku": sku, "qty": rng.randint(1, 4), "unit_price": int(row["price"] * rng.uniform(0.7, 1.0))})
            kc.add_items(items)
            oc.add_items(items)
            if rng.random() < 0.5:
                txt = rng.choice(TEXT_BITS[:12])
                kc.add_text(txt)
                oc.add_text(txt)
        for it in rng.sample(list(STORE), 2):
            kc.wanted[it] = oc.wanted[it] = rng.randint(1, 30)
        return kc, oc

    def test_context_state_equal_on_valid_input(self):
        rng = random.Random(2)
        for _ in range(500):
            kc, oc = self._ctx_pair(rng)
            self.assertEqual(kc.skus, oc.skus)
            self.assertEqual(kc.amounts, oc.amounts)
            self.assertEqual(kc.percents, oc.percents)

    def test_check_text_random(self):
        rng = random.Random(3)
        n_flag = 0
        for _ in range(20000):
            kc, oc = self._ctx_pair(rng)
            text = " ".join(rng.sample(TEXT_BITS[:20], rng.randint(1, 4)))
            theirs = kinds(H.check_text(text, kc.as_dict()))
            ours = kinds(S.check_text(text, oc.as_dict()))
            self.assertEqual(ours, theirs, text)
            n_flag += bool(theirs)
        self.assertGreater(n_flag, 1000)  # the comparison really exercised violations

    def test_non_ascii_digit_words_do_not_raise(self):
        oc = S.Context(STORE, POLICY)
        oc.skus.add(IN_STOCK[0])
        for text in ("only ² left", "٣ left", "we have ३ in stock", "9" * 5000 + " left", "x" * 100000):
            S.check_text(text, oc.as_dict())  # must not raise

    def test_huge_number_flagged_not_crash(self):
        oc = S.Context(STORE, POLICY)
        self.assertTrue(S.check_text("That is 9" + "9" * 5000 + " rupees", oc.as_dict()))

    def test_non_str_text(self):
        oc = S.Context(STORE, POLICY)
        for t in (None, 5, [], {}, b"abc", ""):
            self.assertEqual(S.check_text(t, oc.as_dict()), [])


class ContextHardening(unittest.TestCase):
    def test_junk_items_never_raise(self):
        rng = random.Random(4)
        c = S.Context(STORE, POLICY)
        for _ in range(20000):
            c.add_items(rand_items(rng))
            c.add_text(rng.choice(TEXT_BITS + [None, 5, [], "9" * 5000]))

    def test_unhashable_sku_ignored(self):
        c = S.Context(STORE, POLICY)
        c.add_items([{"sku": ["x"], "qty": 1, "unit_price": 5}, {"sku": {}, "qty": 1}])
        self.assertEqual(c.skus, set())

    def test_nan_inf_prices_not_added(self):
        c = S.Context(STORE, POLICY)
        c.add_items([{"sku": IN_STOCK[0], "qty": 1, "unit_price": float("inf")},
                     {"sku": IN_STOCK[0], "qty": 1, "unit_price": float("nan")}])
        self.assertTrue(all(math.isfinite(a) for a in c.amounts))

    def test_copy_is_independent(self):
        c = S.Context(STORE, POLICY)
        c.add_items([{"sku": IN_STOCK[0], "qty": 1, "unit_price": 100}])
        d = c.copy()
        d.add_items([{"sku": IN_STOCK[1], "qty": 1, "unit_price": 200}])
        self.assertNotIn(IN_STOCK[1], c.skus)
        self.assertIn(200, d.amounts)
        self.assertNotIn(200, c.amounts)


if __name__ == "__main__":
    unittest.main()
