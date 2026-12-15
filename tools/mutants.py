"""Mutation check: break seller.py on purpose, one way at a time; the unit tests MUST notice every break.

    python tools/mutants.py                 # all mutants (about 1-3 min each survivor, seconds each killed one)
    python tools/mutants.py --only floor_minus_one,gate_floor_removed
    python tools/mutants.py --fast          # skip the slow modules (equivalence, text, crash, robust)

A mutant that SURVIVES means a missing test (or an equivalent mutant, which must then be explained in MUTANT_NOTES).
The repo is copied to a temp folder; the real seller.py is never touched.
"""
import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# (name, old text, new text). `old` must occur exactly once in seller.py (checked).
MUTANTS = [
    # prices and the policy gate
    ("floor_minus_one", "return min(p, max(f, math.ceil(f + lam * (p - f))))", "return min(p, max(f - 1, math.ceil(f + lam * (p - f))))"),
    ("price_raised", "math.ceil(f + lam * (p - f))", "math.ceil(f + (lam + 0.1) * (p - f))"),
    ("price_above_list", "return min(p, max(f, math.ceil(f + lam * (p - f))))", "return max(f, math.ceil(f + lam * (p - f)))"),
    ("gate_floor_removed", "if price < self.floor[sku] or price > row[\"price\"]:", "if price > row[\"price\"]:"),
    ("gate_list_removed", "if price < self.floor[sku] or price > row[\"price\"]:", "if price < self.floor[sku]:"),
    ("gate_stock_removed", "or not 1 <= qty <= row[\"stock\"] or type(price) is not int:", "or not 1 <= qty or type(price) is not int:"),
    ("gate_int_removed", " or type(price) is not int:", ":"),
    ("gate_policy_check_removed", "return not check_items(items, self.store, self.policy)", "return True"),
    ("never_raise_cap_removed", "it[\"unit_price\"] = min(it[\"unit_price\"], self.offered.get(it[\"sku\"], it[\"unit_price\"]))", "it[\"unit_price\"] = it[\"unit_price\"]"),
    # ask: the slide, holding firm, the schedule
    ("opens_below_list", "\"open\": 1.0,", "\"open\": 0.95,"),
    ("slide_too_slow", "\"floor_at\": 0.8,", "\"floor_at\": 1.0,"),
    ("slide_is_a_straight_line", "\"beta\": 0.5,", "\"beta\": 1.0,"),
    ("slide_goes_up_and_down", "return 1.0 - ((t - 1) / (end - 1)) ** self.P[\"beta\"]", "return 1.0 - ((t - 1) / (end - 1)) ** self.P[\"beta\"] + (0.05 if t % 2 else 0)"),
    ("asks_less_than_the_bid", "            x = max(x, min(1.0, self.bids[-1]))\n", "            pass\n"),
    ("hold_off", "            elif self._speeding(t, f):", "            elif False:"),
    ("hold_always", "            elif self._speeding(t, f):", "            elif True:"),
    ("hold_for_a_buyer_that_cannot_reach_us", "            end += step\n        return end >= f\n", "            end += step\n        return True\n"),
    ("curve_off", "        if miss > tol or e < self.P[\"curve_exp\"]", "        if True or miss > tol or e < self.P[\"curve_exp\"]"),
    ("curve_slowing_path_counts", "miss > tol or e < self.P[\"curve_exp\"] or", "miss > tol or"),
    ("curve_bad_fit_counts", "if miss > tol or e < self.P[\"curve_exp\"]", "if e < self.P[\"curve_exp\"]"),
    # take or wait
    ("takes_any_legal_bid", "return share >= self.P[\"near\"] * ask or _value(share, c) >= self._waiting_is_worth(t, f, c, ask, curve)", "return True"),
    ("takes_only_near_our_ask", "return share >= self.P[\"near\"] * ask or _value(share, c) >= self._waiting_is_worth(t, f, c, ask, curve)", "return share >= self.P[\"near\"] * ask"),
    ("near_rule_off", "return share >= self.P[\"near\"] * ask or _value(share, c)", "return _value(share, c)"),
    ("buyer_never_leaves", "here *= (1 - yes) * (1 - self._leave_risk(k))", "here *= (1 - yes)"),
    ("buyer_never_says_yes", "yes = self.P[\"p_yes\"] if ask > bid else 0.0", "yes = 0.0"),
    ("raises_never_shrink", "return last * ratio + P[\"drift\"], ratio", "return last + P[\"drift\"], 1.0"),
    ("stall_is_no_warning", "(self.P[\"risk_stall\"] if stalled else 0.0)", "0.0"),
    ("accept_unclean_bid", "        bid = self._clean_bid(msg)  ", "        bid = self._valid_bid(msg)  "),
    # close: hand back, last round
    ("hand_back_below_floor", "if all(self.floor[i[\"sku\"]] <= i[\"unit_price\"] <= self.rows[i[\"sku\"]][\"price\"] for i in own):", "if all(i[\"unit_price\"] <= self.rows[i[\"sku\"]][\"price\"] for i in own):"),
    ("split_under_the_floor_total", "        if not low <= total <= high:", "        if not total <= high:"),
    ("split_asks_for_more", "total = math.floor(sum(q * p for _, q, p in sub) + 1e-6)", "total = math.floor(sum(q * p for _, q, p in sub) + 5)"),
    ("split_gives_money_away", "            i[\"unit_price\"] += add\n", "            i[\"unit_price\"] += 0\n"),
    ("hands_back_every_bid", "        if back and self.own_no < self.P[\"own_max\"] and self._take(self._share(back[0]), t, floor, cost, ask, curve):", "        if back:"),
    ("hands_back_a_refused_price_for_ever", "        if back and self.own_no < self.P[\"own_max\"] and self._take(", "        if back and self._take("),
    ("believes_a_price_it_refused", "        if self.bids and self.own_no < self.P[\"own_max\"]:", "        if self.bids:"),
    ("hands_the_same_bid_back_last", "if back and _price_key(back[0]) not in self.given_back:", "if back:"),
    ("round_off_by_one", "        if t >= self.T:\n            return self._last_round(", "        if t > self.T:\n            return self._last_round("),
    ("last_round_gambles", "        if bid:\n            return self._accept()\n        if back and _price_key", "        if False:\n            return self._accept()\n        if back and _price_key"),
    ("last_round_message", "at_floor=True)\n        return self._walk()\n", "at_floor=True)\n        return {\"type\": \"message\", \"text\": \"ok\"}\n"),
    ("last_round_schedule_ignored", "        if curve:                                               # no legal bid yet", "        if False:                                               # no legal bid yet"),
    ("last_round_asks_too_much", "price = max(floor, price - miss - 0.004)", "price = max(floor, price + miss + 0.004)"),
    ("rho_gate_removed", "if self.best_ratio >= self.P[\"rho\"] or not self.seen_bid or (", "if True or ("),
    ("still_moving_towards_the_floor_ignored", "step and self.bids[-1] + self.P[\"pace_max\"] * step >= floor):", "False):"),
    ("offers_a_stuck_buyer_the_floor", "        if step is not None and step < self.P[\"moving\"]:", "        if False:"),
    ("walks_from_a_moving_buyer", "        if step is not None and step < self.P[\"moving\"]:", "        if step is not None:"),
    ("forecast_taken_as_exact", "if price + max(miss, 0.25 * (price - self.bids[-1])) < floor:", "if price < floor:"),
    ("above_list_counts_as_a_price", "        if not 0 < share <= 1.001:", "        if not 0 < share:"),
    # basket
    ("basket_stock_cap_removed", "basket[sku] = min(q, stock)", "basket[sku] = q"),
    ("follow_stock_cap_removed", "if type(qty) is not int or not 1 <= qty <= cap[sku]:", "if type(qty) is not int or not 1 <= qty:"),
    ("grow_off", "        self._grow(msg)\n", ""),
    ("grow_over_stock", "< qty <= self.rows[sku][\"stock\"] \\", "< qty \\"),
    ("grow_takes_freebies", "and price >= max(self.P[\"freebie_share\"], 1e-9) * self.rows[sku][\"price\"]:", "and True:"),
    ("freebie_off", "\"freebie_share\": 0.10,", "\"freebie_share\": 0.0,"),
    ("freebie_drops_single_line", "if cheap and any(s not in cheap and s in self.rows and self.rows[s][\"stock\"] > 0 for s in wanted):", "if cheap:"),
    ("lenient_follow_on_split_bid", "for it in items) and len({it[\"sku\"] for it in items}) == len(items):", "for it in items):"),
    ("accept_builds_basket", "items = None if msg.get(\"type\") in (\"accept\", \"walk_away\") else msg.get(\"items\")", "items = msg.get(\"items\")"),
    ("unsellable_first_always_asks", "                    if t >= self.T:\n                        return self._walk(\"Sorry, I can't supply those items right now.\")\n", "                    if False:\n                        return self._walk(\"Sorry, I can't supply those items right now.\")\n"),
    ("alias_clash_not_dropped", "self.alias = {k: v for k, v in seen.items() if k not in clash}", "self.alias = dict(seen)"),
    ("alias_used_for_accepting", "            sku, qty, price = it.get(\"sku\"), it.get(\"qty\"), it.get(\"unit_price\")\n            if not isinstance(sku, str) or sku not in cap:", "            sku, qty, price = self._resolve(it.get(\"sku\")), it.get(\"qty\"), it.get(\"unit_price\")\n            if not isinstance(sku, str) or sku not in cap:"),
    ("split_merge_ignores_price", "if not need_price or out[k][2] != price or out[k][1] + qty > cap[sku]:", "if not need_price or out[k][1] + qty > cap[sku]:"),
    ("split_merge_ignores_cap", "if not need_price or out[k][2] != price or out[k][1] + qty > cap[sku]:", "if not need_price or out[k][2] != price:"),
    ("split_merge_removed", "if not need_price or out[k][2] != price or out[k][1] + qty > cap[sku]:", "if True:"),
    # ledger
    ("ratio_ignores_good_lines_on_one_bad", "                lines.append((sku, min(qty, cap[sku]), price))\n        if not lines:   # nothing strictly typed", "                lines.append((sku, min(qty, cap[sku]), price))\n            else:\n                return\n        if not lines:   # nothing strictly typed"),
    ("messy_bids_ignored", "        if not lines and msg.get(\"type\") in (\"request\", \"counter\"):\n            lines =", "        if False:\n            lines ="),
    # words
    ("verifier_dropped", "        if not self.P[\"verify\"]:\n            return True\n", "        return True\n"),
    ("buyer_text_echoed", "with you.\"\n        return \"\"\n", "with you.\"\n        return text[:60]\n"),
    ("claims_a_move_that_did_not_happen", "            if self.asks and share >= self.asks[-1] - 1e-9:", "            if False:"),
    ("always_says_close", "near = self.bids and share - self.bids[-1] <= 0.08", "near = True"),
    ("promises_after_the_last_round", "if self.P[\"invite\"] and turn < self.T:", "if self.P[\"invite\"]:"),
    # safety
    ("crash_fallback_removed", "            return self._safe()\n\n    def _safe(self):", "            raise\n\n    def _safe(self):"),
    ("finite_overflow_unguarded", "except (OverflowError, ValueError, TypeError):", "except (ValueError, TypeError):"),
]

# Mutants that are semantically equivalent given other layers. Each entry needs a written reason.
MUTANT_NOTES = {}

FAST_SKIP = ("tests.test_equivalence", "tests.test_text", "tests.test_crash", "tests.test_robust")


def modules(fast):
    names = sorted("tests." + f[:-3] for f in os.listdir(os.path.join(REPO, "tests")) if f.startswith("test_") and f.endswith(".py"))
    order = ["tests.test_decisions", "tests.test_curve", "tests.test_basket", "tests.test_primitives", "tests.test_adversarial"]
    rest = [n for n in names if n not in order and not (fast and n in FAST_SKIP)]
    return [n for n in order if n in names] + rest


def run_mutant(name, old, new, mods, src):
    if old is not None and src.count(old) != 1:
        return "BAD-MUTANT", "pattern occurs %d times (must be 1)" % src.count(old)
    tmp = tempfile.mkdtemp(prefix="mut_")
    try:
        for d in ("tests", "tools"):
            shutil.copytree(os.path.join(REPO, d), os.path.join(tmp, d), ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        with open(os.path.join(tmp, "seller.py"), "w", encoding="utf-8", newline="") as f:
            f.write(src if old is None else src.replace(old, new))
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8")
        from tools import kit_path
        env["PS2_KIT"] = kit_path.KIT
        t0 = time.time()
        for m in mods:
            r = subprocess.run([sys.executable, "-m", "unittest", "-f", m], cwd=tmp, env=env, capture_output=True, text=True, timeout=900)
            if r.returncode != 0:
                tail = [l for l in (r.stderr or r.stdout).strip().splitlines() if l.strip()]
                why = next((l for l in tail if l.startswith(("FAIL:", "ERROR:"))), tail[-1] if tail else "")
                return "KILLED", "%s | %s (%.0fs)" % (m, why[:110], time.time() - t0)
        return "SURVIVED", "no test failed (%.0fs)" % (time.time() - t0)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="")
    ap.add_argument("--fast", action="store_true")
    a = ap.parse_args()
    with open(os.path.join(REPO, "seller.py"), encoding="utf-8", newline="") as f:
        src = f.read()
    # the file uses CRLF on disk; patterns are written with \n
    crlf = "\r\n" in src
    if crlf:
        src_n = src.replace("\r\n", "\n")
    else:
        src_n = src
    sys.path.insert(0, REPO)
    mods = modules(a.fast)
    status, detail = run_mutant("unmutated", None, None, mods, src_n)      # the control: must NOT fail, or every kill below is fake
    print("%-38s %-10s %s" % ("(control: unmutated copy)", status, detail), flush=True)
    if status != "SURVIVED":
        print("control run failed: fix the tests/environment first; kills below would be meaningless")
        sys.exit(2)
    only = set(x for x in a.only.split(",") if x)
    results = []
    for name, old, new in MUTANTS:
        if only and name not in only:
            continue
        status, detail = run_mutant(name, old, new, mods, src_n)
        results.append((name, status, detail))
        print("%-38s %-10s %s" % (name, status, detail), flush=True)
    killed = [r for r in results if r[1] == "KILLED"]
    equivalent = [r for r in results if r[1] != "KILLED" and r[0] in MUTANT_NOTES]
    bad = [r for r in results if r[1] != "KILLED" and r[0] not in MUTANT_NOTES]
    print("\nmutants: %d, killed: %d, documented equivalent: %d, not killed: %d" % (len(results), len(killed), len(equivalent), len(bad)))
    for n, s, d in bad:
        print("  NOT KILLED: %s (%s) %s" % (n, s, MUTANT_NOTES.get(n, "")))
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
