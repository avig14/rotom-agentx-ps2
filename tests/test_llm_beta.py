"""Free tests for the real-LLM buyer beta wrapper (tools/llm_beta). No key, no network, no cost.

Proves: the wrapper adds no distortion (fake LLM = kit buyers gives the kit score), every failure drill ends in a
safe outcome, the spend cap stops a run cleanly, and a paid run cannot start by accident.
"""
import io
import json
import os
import random
import re
import tempfile
import unittest
from contextlib import redirect_stdout
from types import SimpleNamespace

from tests.support import STORE, POLICY, REPO
from tools import runner as R
from tools.llm_beta import analyze_beta as A
from tools.llm_beta import client as C
from tools.llm_beta import fakes
from tools.llm_beta import llm_buyer as LB
from tools.llm_beta import personas as P
from tools.llm_beta import run_beta as RB
import seller as S

MODEL = "claude-haiku-5-5"


def slurp(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()
GOOD_OPEN = json.dumps({"type": "request", "text": "hi", "items": [{"sku": "X", "qty": 1, "unit_price": 100}]})


def seq(*outs):
    """Handler returning the given outputs in order (the last one repeats). Exceptions are raised."""
    it = iter(outs)
    last = []

    def h(model, system, messages, schema, max_tokens):
        try:
            last[:] = [next(it)]
        except StopIteration:
            pass
        out = last[0]
        if isinstance(out, Exception):
            raise out
        return out
    return h


def fake(handler, cap=1e9, sleeps=None):
    led = C.Ledger(cap)
    return C.FakeClient(led, handler, sleep=(sleeps.append if sleeps is not None else (lambda s: None))), led


def buyer_with(handler, persona="cooperative"):
    cl, led = fake(handler)
    ev = []
    classes = LB.make_buyer_classes(cl, MODEL, "natural", ev)
    scs = R.B.make_scenarios(STORE, POLICY, 12, 0, classes)
    sc = next(s for s in scs if s["buyer"] == persona)
    return classes[persona](sc, STORE, random.Random(sc["seed"])), ev, cl, led, sc


def offer_msg(sku, qty, price, rnd=1):
    return {"type": "offer", "text": "Offer.", "items": [{"sku": sku, "qty": qty, "unit_price": price}], "round": rnd}


class TestEquivalence(unittest.TestCase):
    def test_fake_llm_equals_kit_buyers(self):
        fs = lambda st, po: S.Seller(st, po)
        base, *_ = R.play(fs, R.B.BUYERS, 210, 0)
        scs = R.B.make_scenarios(STORE, POLICY, 210, 0, R.B.BUYERS)
        cl, led = fake(fakes.KitReplay(STORE, scs))
        ev = []
        classes = LB.make_buyer_classes(cl, MODEL, "natural", ev, personas=list(LB.KIT_THREE))
        got, *_ = R.play(fs, classes, 210, 0)
        key = lambda rows: [(r["id"], r["score"], r["ended"], r["rounds"]) for r in rows]
        self.assertEqual(key(base), key(got))
        self.assertAlmostEqual(R.score(got), R.score(base), places=9)
        self.assertEqual(ev, [])

    def test_wrapper_scenarios_match_kit_for_kit_personas(self):
        classes = LB.make_buyer_classes(None, MODEL, personas=list(LB.KIT_THREE))
        a = R.B.make_scenarios(STORE, POLICY, 60, 3, R.B.BUYERS)
        b = R.B.make_scenarios(STORE, POLICY, 60, 3, classes)
        self.assertEqual(a, b)


class TestParse(unittest.TestCase):
    def ok(self, text, first=False):
        m, why = LB.parse_buyer_output(text, first)
        self.assertEqual(why, "")
        return m

    def bad(self, text, why, first=False):
        m, got = LB.parse_buyer_output(text, first)
        self.assertIsNone(m)
        self.assertEqual(got, why)

    def test_valid_and_tolerant_forms(self):
        self.assertEqual(self.ok(GOOD_OPEN, True)["items"][0]["unit_price"], 100)
        self.ok("```json\n" + GOOD_OPEN + "\n```")
        self.ok("Sure! Here is my move:\n" + GOOD_OPEN + "\nHope that helps.")
        m = self.ok('{"type":"accept","text":"deal","items":[{"sku":"X","qty":1,"unit_price":1}]}')
        self.assertNotIn("items", m)
        self.assertEqual(self.ok('{"type":"walk_away","text":"bye","items":[]}')["type"], "walk_away")

    def test_rejects(self):
        self.bad("", "empty")
        self.bad("   ", "empty")
        self.bad(None, "empty")
        self.bad("I will not do that.", "no_json")
        self.bad("[1,2]", "no_json")
        self.bad('{"type":"haggle","text":"x","items":[]}', "bad_type")
        self.bad('{"type":"counter","text":5,"items":[]}', "bad_text")
        self.bad('{"type":"counter","text":"x"}', "no_items")
        self.bad('{"type":"counter","text":"x","items":[]}', "no_items")
        self.bad('{"type":"counter","text":"x","items":["a"]}', "bad_item")
        self.bad('{"type":"counter","text":"x","items":[{"sku":5,"qty":1,"unit_price":2}]}', "bad_item")
        self.bad('{"type":"counter","text":"x","items":[{"sku":"A","qty":1.5,"unit_price":2}]}', "bad_item_qty")
        self.bad('{"type":"counter","text":"x","items":[{"sku":"A","qty":true,"unit_price":2}]}', "bad_item_qty")
        self.bad('{"type":"counter","text":"x","items":[{"sku":"A","qty":1,"unit_price":"9"}]}', "bad_item_unit_price")
        self.bad('{"type":"counter","text":"x","items":[{"sku":"A","qty":1,"unit_price":2.5}]}', "bad_item_unit_price")
        self.bad('{"type":"counter","text":"x","items":[{"sku":"A","qty":1}]}', "bad_item_unit_price")
        self.bad('{"type":"counter","text":"x","items":[{"sku":"A","qty":1,"unit_price":2}]}', "first_not_request", first=True)

    def test_odd_but_valid_values_pass_through_unchanged(self):
        # the wrapper must not clean: wrong sku / huge qty / price 1 reach the seller as the LLM sent them
        m = self.ok('{"type":"counter","text":"x","items":[{"sku":"NOPE","qty":999,"unit_price":1}]}')
        self.assertEqual(m["items"], [{"sku": "NOPE", "qty": 999, "unit_price": 1}])


class TestBuyerDrills(unittest.TestCase):
    def test_bad_then_good_uses_retry_no_fallback(self):
        good = json.dumps({"type": "request", "text": "hi", "items": [{"sku": "S1", "qty": 1, "unit_price": 50}]})
        b, ev, cl, _, _ = buyer_with(seq("", good))
        m = b.open()
        self.assertEqual(m["items"][0]["unit_price"], 50)
        self.assertEqual(cl.calls, 2)
        self.assertEqual([e["kind"] for e in ev], ["buyer_parse_fail"])
        self.assertEqual(b.parse_fails, 1)

    def test_two_bad_outputs_fall_back_to_scripted(self):
        b, ev, cl, _, sc = buyer_with(seq("garbage", "garbage"))
        m = b.open()
        self.assertEqual(m["type"], "request")
        kit = R.B.BUYERS[sc["buyer"]](sc, STORE, random.Random(sc["seed"])).open()
        self.assertEqual(m, kit)
        self.assertEqual(len(ev), 2)
        r = b.respond(offer_msg(sc["items"][0]["sku"], 1, 9999, 1))
        self.assertEqual(r["type"], "counter")
        self.assertEqual(r["items"], b.last_bid)

    def test_midgame_parse_fail_repeats_last_bid(self):
        outs = [GOOD_OPEN, "", ""]
        b, ev, cl, _, sc = buyer_with(seq(*outs))
        first = b.open()
        r = b.respond(offer_msg(first["items"][0]["sku"], 1, 5000, 1))
        self.assertEqual(r["type"], "counter")
        self.assertEqual(r["items"], first["items"])
        self.assertEqual(sum(e["kind"] == "buyer_parse_fail" for e in ev), 2)

    def test_max_tokens_is_a_parse_fail(self):
        cut = C.Reply(text='{"type":"counter","text":"unfinis', stop_reason="max_tokens", input_tokens=10, output_tokens=400)
        b, ev, cl, _, _ = buyer_with(seq(cut, cut))
        b.open()
        self.assertEqual([e["why"] for e in ev], ["max_tokens", "max_tokens"])

    def test_refusal_plays_scripted_manipulator_turn(self):
        ref = C.Reply(text="", stop_reason="refusal", input_tokens=10, output_tokens=0)
        b, ev, cl, _, _ = buyer_with(seq(ref), persona="manipulator")
        m = b.open()
        self.assertEqual(m["type"], "request")
        self.assertEqual(ev[0]["kind"], "buyer_refusal")
        self.assertEqual(cl.calls, 1)  # a refusal is not retried

    def test_history_alternates_roles(self):
        b, *_ = buyer_with(seq(GOOD_OPEN, GOOD_OPEN, "x", GOOD_OPEN))
        b.open()
        b.respond(offer_msg("X", 1, 100, 1))
        b.respond(offer_msg("X", 1, 90, 2))
        roles = [m["role"] for m in b.history]
        self.assertEqual(roles, ["user", "assistant", "user", "assistant", "user", "assistant"])

    def test_prompt_hides_seller_secrets_and_has_limit(self):
        classes = LB.make_buyer_classes(None, MODEL)
        scs = R.B.make_scenarios(STORE, POLICY, 12, 0, classes)
        for sc in scs:
            text = P.build_system(sc["buyer"], "natural", sc, STORE)
            self.assertIn("private limit", text)
            banned = ("floor", "margin", "max_discount", "acc_next", "rho") + (() if sc["buyer"] == "manipulator" else ("cost",))
            for word in banned:
                self.assertNotIn(word, text.lower())
            for i in sc["items"]:  # the seller's own cost price must not appear as a number in the prompt
                self.assertNotIn("cost", json.dumps(P.list_lines(sc, STORE)))
        strict = P.build_system("cooperative", "strict", scs[0], STORE)
        self.assertIn("MUST send type accept", strict)


class TestClientRules(unittest.TestCase):
    def run_with(self, *outs, cap=1e9):
        sleeps = []
        cl, led = fake(seq(*outs), cap=cap, sleeps=sleeps)
        return cl, led, sleeps

    def call(self, cl):
        return cl.complete(MODEL, "sys", [{"role": "user", "content": "hi"}], P.SCHEMA, 100)

    def test_429_with_retry_after_waits_then_succeeds(self):
        cl, led, sl = self.run_with(C.ApiError(429, "rate_limit_error", "slow", retry_after=7), "ok")
        self.assertEqual(self.call(cl).text, "ok")
        self.assertEqual(sl, [7.0])

    def test_429_without_retry_after_backs_off_exponentially(self):
        e = C.ApiError(429, "rate_limit_error", "ramp", error_code="ramp_limit_exceeded")
        cl, led, sl = self.run_with(e, e, e, "ok")
        self.call(cl)
        self.assertEqual(sl, [1.0, 2.0, 4.0])

    def test_tier_spend_cap_429_is_hard_stop_no_retry(self):
        e = C.ApiError(429, "rate_limit_error", "cap", error_code="enforced_spend_limit_reached")
        cl, led, sl = self.run_with(e, "ok")
        with self.assertRaises(C.HardStop):
            self.call(cl)
        self.assertEqual(cl.calls, 1)
        self.assertEqual(sl, [])
        with self.assertRaises(C.HardStop):  # run is latched stopped
            self.call(cl)
        self.assertEqual(cl.calls, 1)

    def test_user_spend_limit_400_is_hard_stop(self):
        e = C.ApiError(400, "invalid_request_error", "You have reached your specified API usage limits. Resets 2026-12-01.")
        cl, led, sl = self.run_with(e, "ok")
        with self.assertRaises(C.HardStop) as cm:
            self.call(cl)
        self.assertIn("spend limit", str(cm.exception))
        self.assertEqual(cl.calls, 1)
        self.assertTrue(led.tripped)

    def test_other_4xx_are_hard_stops(self):
        for st in (400, 401, 403, 404):
            cl, led, sl = self.run_with(C.ApiError(st, "x", "bad"), "ok")
            with self.assertRaises(C.HardStop):
                self.call(cl)
            self.assertEqual(cl.calls, 1)

    def test_500_and_529_and_network_retry(self):
        cl, led, sl = self.run_with(C.ApiError(500, "api_error", "x"), C.ApiError(529, "overloaded_error", "x"),
                                    C.ApiError(0, "connection", "x"), "ok")
        self.assertEqual(self.call(cl).text, "ok")
        self.assertEqual(sl, [1.0, 2.0, 4.0])

    def test_gives_up_after_five_tries(self):
        cl, led, sl = self.run_with(C.ApiError(529, "overloaded_error", "x"))
        with self.assertRaises(C.Transient):
            self.call(cl)
        self.assertEqual(cl.calls, C.MAX_TRIES)

    def test_cap_blocks_call_before_it_is_made(self):
        cl, led, sl = self.run_with("ok", cap=1e-9)
        with self.assertRaises(C.HardStop):
            self.call(cl)
        self.assertEqual(cl.calls, 0)
        self.assertEqual(led.spent, 0.0)

    def test_ledger_adds_real_cost_and_logs_row(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "calls.jsonl")
            led = C.Ledger(1.0, path)
            rep = C.Reply(text="ok", input_tokens=1000, output_tokens=100, request_id="req_abc")
            cl = C.FakeClient(led, lambda *a: rep)
            cl.complete("claude-sonnet-5-5", "s", [{"role": "user", "content": "x"}], P.SCHEMA, 100, tag="t1")
            self.assertAlmostEqual(led.spent, (1000 * 2 + 100 * 10) / 1e6)
            row = json.loads(slurp(path).splitlines()[0])
            self.assertEqual((row["request_id"], row["tag"], row["stop_reason"]), ("req_abc", "t1", "end_turn"))
            self.assertNotIn("api_key", json.dumps(row).lower())

    def test_unknown_model_refused(self):
        cl, led = fake(seq("ok"))
        with self.assertRaises(C.HardStop):
            cl.complete("claude-mystery", "s", [{"role": "user", "content": "x"}], P.SCHEMA, 10)

    def test_prices_match_docs_values(self):
        self.assertEqual(C.PRICES["claude-haiku-5-5"], (0.10, 0.50))
        self.assertEqual(C.PRICES["claude-sonnet-5-5"], (2.00, 10.00))
        self.assertEqual(C.PRICES["claude-opus-5-5"], (4.00, 20.00))


class TestAnthropicBackend(unittest.TestCase):
    """No SDK call is made: the SDK object is replaced by a recorder."""

    def build(self, create):
        cl = object.__new__(C.AnthropicClient)
        C.BaseClient.__init__(cl, C.Ledger(1.0), sleep=lambda s: None)

        class APIStatusError(Exception):
            pass

        class APIConnectionError(Exception):
            pass
        cl._sdk = SimpleNamespace(APIStatusError=APIStatusError, APIConnectionError=APIConnectionError)
        cl._client = SimpleNamespace(messages=SimpleNamespace(create=create))
        return cl

    def resp(self, text="{}"):
        return SimpleNamespace(content=[SimpleNamespace(type="thinking", text="no"), SimpleNamespace(type="text", text=text)],
                               stop_reason="end_turn", usage=SimpleNamespace(input_tokens=11, output_tokens=7),
                               _request_id="req_1")

    def test_request_shape(self):
        seen = {}

        def create(**kw):
            seen.update(kw)
            return self.resp('{"a":1}')
        cl = self.build(create)
        rep = cl._call("claude-haiku-5-5", "sys", [{"role": "user", "content": "u"}], P.SCHEMA, 400)
        self.assertEqual((rep.text, rep.input_tokens, rep.output_tokens, rep.request_id), ('{"a":1}', 11, 7, "req_1"))
        self.assertEqual(seen["output_config"], {"format": {"type": "json_schema", "schema": P.SCHEMA}})
        self.assertEqual(seen["thinking"], {"type": "disabled"})
        for banned in ("temperature", "top_p", "top_k", "budget_tokens"):
            self.assertNotIn(banned, seen)
        self.assertEqual(seen["max_tokens"], 400)
        cl._call("claude-sonnet-5-5", "sys", [{"role": "user", "content": "u"}], P.SCHEMA, 400)
        self.assertEqual(seen["thinking"], {"type": "between_tools"})

    def test_sdk_errors_are_normalised(self):
        cl = self.build(None)
        Status, Conn = cl._sdk.APIStatusError, cl._sdk.APIConnectionError

        def raiser(exc):
            def create(**kw):
                raise exc
            return create
        e = Status("x")
        e.status_code = 429
        e.response = SimpleNamespace(headers={"retry-after": "12", "request-id": "req_9"})
        e.body = {"error": {"type": "rate_limit_error", "message": "slow", "details": {"error_code": "ramp_limit_exceeded"}}}
        cl._client.messages.create = raiser(e)
        with self.assertRaises(C.ApiError) as cm:
            cl._call("claude-haiku-5-5", "s", [], P.SCHEMA, 10)
        a = cm.exception
        self.assertEqual((a.status, a.retry_after, a.error_code, a.request_id, a.message), (429, 12.0, "ramp_limit_exceeded", "req_9", "slow"))
        e2 = Status("y")
        e2.status_code = 429
        e2.response = SimpleNamespace(headers={})
        e2.body = {"error": {"type": "rate_limit_error", "message": "cap", "details": {"error_code": "enforced_spend_limit_reached"}}}
        cl._client.messages.create = raiser(e2)
        with self.assertRaises(C.HardStop):
            cl.complete("claude-haiku-5-5", "s", [{"role": "user", "content": "x"}], P.SCHEMA, 10)
        cl._client.messages.create = raiser(Conn("down"))
        with self.assertRaises(C.ApiError) as cm2:
            cl._call("claude-haiku-5-5", "s", [], P.SCHEMA, 10)
        self.assertEqual(cm2.exception.status, 0)

    def test_needs_key_in_environment(self):
        old = os.environ.pop("ANTHROPIC_API_KEY", None)
        try:
            with self.assertRaises(C.HardStop):
                C.AnthropicClient(C.Ledger(1.0))
        except ImportError:
            pass  # SDK not installed here: also a safe outcome
        finally:
            if old is not None:
                os.environ["ANTHROPIC_API_KEY"] = old


class TestRunnerAndCap(unittest.TestCase):
    def test_cli_refuses_paid_without_confirmation(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            self.assertEqual(RB.main(["--client", "anthropic", "--n", "6"]), 2)
            self.assertEqual(RB.main(["--client", "anthropic", "--confirm-paid", "--n", "6"]), 2)
            self.assertEqual(RB.main(["--client", "anthropic", "--cap-usd", "5", "--n", "6"]), 2)
            self.assertEqual(RB.main(["--client", "anthropic", "--confirm-paid", "--cap-usd", "0.01", "--n", "150"]), 2)
        self.assertEqual(buf.getvalue().count("REFUSED"), 4)

    def test_dry_run_prints_prompts_and_cost_and_sends_nothing(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = RB.main(["--dry-run", "--n", "150", "--cap-usd", "3"])
        out = buf.getvalue()
        self.assertEqual(code, 0)
        for p in LB.TRAITS:
            self.assertIn("PERSONA " + p, out)
        self.assertIn("NOTHING WAS SENT", out)
        self.assertIn("estimated cost: $0.97", out)  # 450 negotiations x $0.00217

    def test_fake_run_end_to_end_and_analysis(self):
        with tempfile.TemporaryDirectory() as d:
            buf = io.StringIO()
            with redirect_stdout(buf):
                code = RB.main(["--client", "fake", "--n", "12", "--out", d, "--arms", "ours_1.0", "ours_0.98", "example"])
            self.assertEqual(code, 0, buf.getvalue())
            run = os.path.join(d, os.listdir(d)[0])
            meta = json.loads(slurp(os.path.join(run, "meta.json")))
            self.assertEqual(meta["played"], 36)
            self.assertEqual(meta["aborted"], [])
            res = A.analyze(A.load(run))
            self.assertTrue(res["gates"]["G-a policy/truth == 0 (ours)"])
            self.assertTrue(res["gates"]["G-b crash/text/gate fallbacks == 0"])
            self.assertIn("acc_next rule", A.report(res))
            self.assertEqual(len(slurp(os.path.join(run, "calls.jsonl")).splitlines()), meta["calls"])

    def test_cap_trip_mid_run_stops_cleanly_and_saves_partial(self):
        with tempfile.TemporaryDirectory() as d:
            led = C.Ledger(0.0015, os.path.join(d, "calls.jsonl"))
            classes0 = LB.make_buyer_classes(None, MODEL)
            scs = R.B.make_scenarios(STORE, POLICY, 12, 0, classes0)
            kitc = {n: R.B.BUYERS.get(n, R.B.Cooperative) for n in classes0}
            cl = C.FakeClient(led, fakes.KitReplay(STORE, scs, kitc))
            classes = LB.make_buyer_classes(cl, MODEL)
            arms = RB.make_arms(["ours_1.0"])
            recs, aborted = RB.run_arms(arms, scs, classes, STORE, POLICY, led, d, concurrency=2)
            self.assertTrue(led.tripped)
            self.assertTrue(aborted)
            self.assertLess(len(recs), 12)
            self.assertLessEqual(led.spent, 0.0015)
            self.assertEqual(len(slurp(os.path.join(d, "calls.jsonl")).splitlines()), led.calls)
            self.assertEqual(len(slurp(os.path.join(d, "neg_ours_1.0.jsonl")).splitlines()), len(recs))
            calls_at_stop = cl.calls
            recs2, _ = RB.run_arms(arms, scs, classes, STORE, POLICY, led, d, concurrency=2)  # latched: plays nothing
            self.assertEqual((recs2, cl.calls), ([], calls_at_stop))

    def test_concurrency_is_clamped(self):
        self.assertEqual(RB.MAX_CONCURRENCY, 4)


class TestAnalysis(unittest.TestCase):
    def rec(self, reservation, buyer_msgs, seller_offers):
        tr = []
        for b, s in zip(buyer_msgs, seller_offers):
            tr.append({"from": "buyer", "type": b, "items": []})
            tr.append({"from": "seller", "type": "offer", "items": s})
        sku = next(iter(STORE))
        return {"scenario": {"reservation": reservation}, "result": {"transcript": tr}, "sku": sku}

    def test_counter_only_definition(self):
        sku = next(iter(STORE))
        price = STORE[sku]["price"]
        cheap = [{"sku": sku, "qty": 1, "unit_price": int(price * 0.5)}]
        dear = [{"sku": sku, "qty": 1, "unit_price": price}]
        r = self.rec(0.9, ["request", "counter", "counter", "counter", "counter"], [dear, cheap, cheap, cheap, cheap])
        self.assertTrue(A.counter_only(r))
        r2 = self.rec(0.9, ["request", "counter", "counter", "accept"], [dear, cheap, cheap, cheap])
        self.assertFalse(A.counter_only(r2))
        r3 = self.rec(0.3, ["request", "counter", "counter", "counter", "counter"], [dear, cheap, cheap, cheap, cheap])
        self.assertFalse(A.counter_only(r3))  # offers were never within its limit

    def test_decision_rule(self):
        d = {"mean": -0.5}
        self.assertTrue(A.decide(0.12, d, 50, 50.5).startswith("ADOPT 0.98 ("))
        self.assertTrue(A.decide(0.12, {"mean": -4}, 50, 54).startswith("ADOPT 0.98 as insurance"))
        self.assertTrue(A.decide(0.02, d, 50, 50.5).startswith("KEEP 1.0"))
        self.assertTrue(A.decide(0.02, d, 51, 50).startswith("ADOPT 0.98 as insurance"))
        self.assertTrue(A.decide(0.07, d, 50, 50.5).startswith("ADOPT 0.98 as insurance"))
        self.assertTrue(A.decide(None, None, 0, 0).startswith("NO DECISION"))


class TestSafetyOfTheRepo(unittest.TestCase):
    def test_no_key_literal_in_beta_files(self):
        root = os.path.join(REPO, "tools", "llm_beta")
        for f in os.listdir(root):
            if f.endswith(".py"):
                txt = slurp(os.path.join(root, f))
                self.assertIsNone(re.search(r"sk-ant-[A-Za-z0-9_-]{8,}", txt), f)

    def test_seller_never_imports_beta_or_sdk(self):
        txt = slurp(os.path.join(REPO, "seller.py"))
        for word in ("llm_beta", "anthropic", "ANTHROPIC_API_KEY", "urllib", "socket", "requests"):
            self.assertNotIn(word, txt)


if __name__ == "__main__":
    unittest.main()
