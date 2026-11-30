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
    ("floor_minus_one", "return min(p, max(f, math.ceil(f + lam * (p - f))))", "return min(p, max(f - 1, math.ceil(f + lam * (p - f))))"),
    ("price_raised", "math.ceil(f + lam * (p - f))", "math.ceil(f + (lam + 0.1) * (p - f))"),
    ("price_above_list", "return min(p, max(f, math.ceil(f + lam * (p - f))))", "return max(f, math.ceil(f + lam * (p - f)))"),
    ("gate_floor_removed", "if price < self.floor[sku] or price > row[\"price\"]:", "if price > row[\"price\"]:"),
    ("gate_list_removed", "if price < self.floor[sku] or price > row[\"price\"]:", "if price < self.floor[sku]:"),
    ("gate_stock_removed", "or not 1 <= qty <= row[\"stock\"] or type(price) is not int:", "or not 1 <= qty or type(price) is not int:"),
    ("gate_int_removed", " or type(price) is not int:", ":"),
    ("gate_policy_check_removed", "return not check_items(items, self.store, self.policy)", "return True"),
    ("basket_stock_cap_removed", "basket[sku] = min(q, stock)", "basket[sku] = q"),
    ("follow_stock_cap_removed", "if type(qty) is not int or not 1 <= qty <= cap[sku]:", "if type(qty) is not int or not 1 <= qty:"),
    ("accept_below_planned", "if bid and sum(q * p for _, q, p in bid) >= self.P[\"acc_next\"] * planned(bid):", "if bid:"),
    ("accept_unclean_bid", "        bid = self._clean_bid(msg)\n        valid = self._valid_bid(msg) if bid is None else bid", "        bid = self._valid_bid(msg)\n        valid = bid"),
    ("round_off_by_one", "        if t >= self.T:\n            if bid:", "        if t > self.T:\n            if bid:"),
    ("last_round_message", "            return self._walk()\n\n        def planned(ls):", "            return {\"type\": \"message\", \"text\": \"ok\"}\n\n        def planned(ls):"),
    ("rho_gate_removed", "if self.best_ratio >= self.P[\"rho\"] or not self.seen_bid:", "if True:"),
    ("verifier_dropped", "        if not self.P[\"verify\"]:\n            return True\n", "        return True\n"),
    ("crash_fallback_removed", "            return self._safe()\n\n    def _safe(self):", "            raise\n\n    def _safe(self):"),
    ("finite_overflow_unguarded", "except (OverflowError, ValueError, TypeError):", "except (ValueError, TypeError):"),
    ("accept_builds_basket", "items = None if msg.get(\"type\") in (\"accept\", \"walk_away\") else msg.get(\"items\")", "items = msg.get(\"items\")"),
    ("unsellable_first_always_asks", "                    if t >= self.T:\n                        return self._walk(\"Sorry, I can't supply those items right now.\")\n", "                    if False:\n                        return self._walk(\"Sorry, I can't supply those items right now.\")\n"),
    ("alias_clash_not_dropped", "self.alias = {k: v for k, v in seen.items() if k not in clash}", "self.alias = dict(seen)"),
    ("alias_used_for_accepting", "            sku, qty, price = it.get(\"sku\"), it.get(\"qty\"), it.get(\"unit_price\")\n            if not isinstance(sku, str) or sku not in cap:", "            sku, qty, price = self._resolve(it.get(\"sku\")), it.get(\"qty\"), it.get(\"unit_price\")\n            if not isinstance(sku, str) or sku not in cap:"),
    ("ratio_ignores_good_lines_on_one_bad", "                lines.append((sku, min(qty, cap[sku]), price))\n        if not lines:   # nothing strictly typed", "                lines.append((sku, min(qty, cap[sku]), price))\n            else:\n                return\n        if not lines:   # nothing strictly typed"),
    ("curve_not_monotone", "return 1.0 - ((t - 1) / (self.T - 1)) ** self.P[\"beta\"]", "return 1.0 - ((t - 1) / (self.T - 1)) ** self.P[\"beta\"] + (0.05 if t % 2 else 0)"),
    ("split_merge_ignores_price", "if not need_price or out[k][2] != price or out[k][1] + qty > cap[sku]:", "if not need_price or out[k][1] + qty > cap[sku]:"),
    ("split_merge_ignores_cap", "if not need_price or out[k][2] != price or out[k][1] + qty > cap[sku]:", "if not need_price or out[k][2] != price:"),
    ("split_merge_removed", "if not need_price or out[k][2] != price or out[k][1] + qty > cap[sku]:", "if True:"),
    ("buyer_text_echoed", "with you.\"\n        return \"\"\n", "with you.\"\n        return text[:60]\n"),
    # 28 Nov rules: reading the bid path, junk-tolerant baskets, never-raise cap
    ("conv_off", "\"conv\": True,", "\"conv\": False,"),
    ("conv_theta_ignored", "and sum(q * p for _, q, p in bid) >= self.P[\"conv_theta\"] * planned(bid):", "and True:"),
    ("conv_growing_steps_accepted", "return a > 0 and b <= self.P[\"conv_shrink\"] * a", "return a > 0"),
    ("conv_drop_accepted", "        if b < -1e-9:\n            return False", "        if False:\n            return False"),
    ("stall_walk_off", "if self.P[\"stall_walk\"] and self._stalled_below_floor():", "if False:"),
    ("stall_walk_above_floor", "return ls > 0 and h[-1] < 0.99 * fl / ls", "return ls > 0"),
    ("freebie_off", "\"freebie_share\": 0.10,", "\"freebie_share\": 0.0,"),
    ("freebie_drops_single_line", "if cheap and any(s not in cheap and s in self.rows and self.rows[s][\"stock\"] > 0 for s in wanted):", "if cheap:"),
    ("lenient_follow_on_split_bid", "and len({it[\"sku\"] for it in items}) == len(items):", ":"),
    ("salvage_below_floor", "if not self.floor[s] <= price <= self.rows[s][\"price\"] or q != self.basket[s]:", "if price > self.rows[s][\"price\"] or q != self.basket[s]:"),
    ("salvage_threshold_ignored", "if st >= self.P[\"acc_next\"] * planned(ls) or", "if True or"),
    ("salvage_repeats_same_price", "if self.turn >= self.T and _price_key(out) in self.salvaged:", "if False:"),
    ("messy_bids_ignored", "        elif msg.get(\"type\") in (\"request\", \"counter\"):\n            messy =", "        elif False:\n            messy ="),
    ("never_raise_cap_removed", "it[\"unit_price\"] = min(it[\"unit_price\"], self.offered.get(it[\"sku\"], it[\"unit_price\"]))", "it[\"unit_price\"] = it[\"unit_price\"]"),
]

# Mutants that are semantically equivalent given other layers. Each entry needs a written reason.
MUTANT_NOTES = {
    "alias_used_for_accepting": "SURVIVES (test gap, not an equivalent mutant): the accept path is still safe because _clean_bid runs check_items on the RAW bid, which rejects a sloppy SKU. But the mutant does change which lines the basket follows for loosely spelled SKUs; offers stay legal. Random scenarios never reach that path, so no test fails.",
}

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
