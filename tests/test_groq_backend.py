"""Groq backend for the LLM buyer beta. Offline: the HTTP transport is replaced, nothing leaves this machine.

Wire facts (docs read and live-checked 27 Nov 2026) are listed in tools/llm_beta/client.py above GroqClient.
"""
import glob
import io
import json
import os
import random
import re
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

from tests.support import STORE, POLICY, REPO
from tools import runner as R
from tools.llm_beta import client as C
from tools.llm_beta import fakes
from tools.llm_beta import llm_buyer as LB
from tools.llm_beta import personas as P
from tools.llm_beta import run_beta as RB
import seller as S

MODEL = "openai/gpt-oss-20b"
KEY = "TESTKEY-not-a-real-groq-key-0123456789"
MSGS = [{"role": "user", "content": "open"}, {"role": "assistant", "content": "{}"}, {"role": "user", "content": "offer"}]


def slurp(path):
    if os.name == "nt" and os.path.isabs(path) and len(path) >= 248 and not path.startswith("\\\\?\\"):
        path = "\\\\?\\" + os.path.normpath(path)   # Windows: read past the 260-character path limit
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def body_of(text="{}", finish="stop", usage="default", message=None, **top):
    msg = message if message is not None else {"role": "assistant", "content": text, "reasoning": "thinking text"}
    if usage == "default":
        usage = {"prompt_tokens": 1000, "completion_tokens": 100, "total_tokens": 1100,
                 "completion_tokens_details": {"reasoning_tokens": 20}}
    d = {"id": "chatcmpl-1", "object": "chat.completion", "model": MODEL,
         "choices": [{"index": 0, "message": msg, "finish_reason": finish}]}
    if usage is not None:
        d["usage"] = usage
    d.update(top)
    return json.dumps(d).encode()


def err_body(message="boom", typ="invalid_request_error", **extra):
    e = {"message": message, "type": typ}
    e.update(extra)
    return json.dumps({"error": e}).encode()


class Script:
    """Transport that returns the given (status, headers, body) tuples in order; the last one repeats. Exceptions are raised."""

    def __init__(self, *steps):
        self.steps, self.calls, self.last = list(steps), [], None

    def __call__(self, url, headers, body, timeout):
        self.calls.append((url, dict(headers), body, timeout))
        if self.steps:
            self.last = self.steps.pop(0)
        if isinstance(self.last, Exception):
            raise self.last
        return self.last


def make(transport, cap=1e9, sleeps=None, **kw):
    with mock.patch.dict(os.environ, {"GROQ_API_KEY": KEY}):
        led = C.Ledger(cap)
        cl = C.GroqClient(led, transport=transport, sleep=(sleeps.append if sleeps is not None else (lambda s: None)), **kw)
    return cl, led


def call(cl, model=MODEL, max_tokens=100):
    return cl.complete(model, "sys prompt", MSGS, P.SCHEMA, max_tokens)


class TestRequestShape(unittest.TestCase):
    def setUp(self):
        self.tr = Script((200, {}, body_of("{}")))
        self.cl, self.led = make(self.tr)
        call(self.cl)
        self.url, self.hdr, self.raw, self.timeout = self.tr.calls[0]
        self.req = json.loads(self.raw)

    def test_url_header_and_key_placement(self):
        self.assertEqual(self.url, "https://api.groq.com/openai/v1/chat/completions")
        self.assertEqual(self.hdr["Authorization"], "Bearer " + KEY)
        self.assertEqual(self.hdr["Content-Type"], "application/json")
        self.assertTrue(self.hdr["User-Agent"])
        self.assertNotIn(KEY, self.url)
        self.assertNotIn(KEY, self.raw.decode())
        self.assertEqual(self.timeout, 120.0)

    def test_system_first_then_roles_in_order(self):
        self.assertEqual([m["role"] for m in self.req["messages"]], ["system", "user", "assistant", "user"])
        self.assertEqual([m["content"] for m in self.req["messages"]], ["sys prompt", "open", "{}", "offer"])

    def test_structured_output_and_token_fields(self):
        self.assertEqual(self.req["response_format"],
                         {"type": "json_schema", "json_schema": {"name": "buyer_message", "strict": True, "schema": P.SCHEMA}})
        self.assertEqual(self.req["max_completion_tokens"], 100 + C.GROQ_THINK_HEADROOM)
        self.assertNotIn("max_tokens", self.req)
        for banned in ("temperature", "top_p", "n", "stream", "tools", "seed"):
            self.assertNotIn(banned, self.req)

    def test_reasoning_controls_only_for_gpt_oss(self):
        self.assertEqual((self.req["reasoning_effort"], self.req["include_reasoning"]), ("low", False))
        tr = Script((200, {}, body_of("{}")))
        cl, _ = make(tr)
        call(cl, "qwen/qwen3.8-27b")
        req = json.loads(tr.calls[0][2])
        self.assertNotIn("reasoning_effort", req)
        self.assertNotIn("include_reasoning", req)

    def test_schema_is_strict_compatible(self):
        """strict: true needs every property required and additionalProperties false on every object."""
        def walk(node):
            if node.get("type") == "object":
                self.assertEqual(set(node["properties"]), set(node["required"]))
                self.assertIs(node["additionalProperties"], False)
                for v in node["properties"].values():
                    walk(v)
            if node.get("type") == "array":
                walk(node["items"])
        walk(P.SCHEMA)


class TestResponseMapping(unittest.TestCase):
    def reply(self, status_body, **kw):
        cl, led = make(Script((200, {}, status_body)), **kw)
        return call(cl), led

    def test_normal_reply_and_usage(self):
        r, led = self.reply(body_of('{"a":1}'))
        self.assertEqual((r.text, r.stop_reason, r.input_tokens, r.output_tokens), ('{"a":1}', "end_turn", 1000, 100))
        self.assertEqual(r.extra["reasoning_tokens"], 20)
        self.assertEqual(r.request_id, "chatcmpl-1")
        self.assertAlmostEqual(r.cost, (1000 * 0.075 + 100 * 0.30) / 1e6)
        self.assertAlmostEqual(led.spent, r.cost)

    def test_reasoning_text_is_never_returned_as_the_answer(self):
        r, _ = self.reply(body_of("answer"))
        self.assertEqual(r.text, "answer")

    def test_finish_reasons(self):
        for finish, stop in (("stop", "end_turn"), ("length", "max_tokens"), ("content_filter", "refusal"), ("tool_calls", "other"), ("", "other")):
            r, _ = self.reply(body_of("x", finish=finish))
            self.assertEqual(r.stop_reason, stop, finish)

    def test_message_refusal_field_is_a_refusal(self):
        r, _ = self.reply(body_of(message={"role": "assistant", "content": None, "refusal": "I cannot"}))
        self.assertEqual((r.stop_reason, r.text), ("refusal", ""))

    def test_null_content_and_missing_choices_give_empty_text(self):
        for raw in (body_of(message={"role": "assistant", "content": None}),
                    json.dumps({"id": "i", "usage": {"prompt_tokens": 5, "completion_tokens": 1, "total_tokens": 6}}).encode(),
                    json.dumps({"choices": []}).encode(), json.dumps({"choices": ["junk"]}).encode()):
            r, _ = self.reply(raw)
            self.assertEqual(r.text, "")

    def test_missing_usage_bills_the_worst_case(self):
        r, led = self.reply(body_of("{}", usage=None))
        self.assertTrue(r.extra["usage_missing"])
        self.assertEqual(r.output_tokens, 100 + C.GROQ_THINK_HEADROOM)
        self.assertGreater(r.input_tokens, 0)
        self.assertGreater(led.spent, 0)

    def test_junk_usage_values_bill_the_worst_case(self):
        for u in ({"prompt_tokens": "9", "completion_tokens": 1}, {"prompt_tokens": True, "completion_tokens": 1},
                  {"prompt_tokens": -3, "completion_tokens": 1}, {"prompt_tokens": 5}, []):
            r, _ = self.reply(body_of("{}", usage=u))
            self.assertTrue(r.extra.get("usage_missing"), u)

    def test_total_tokens_never_lets_output_be_under_counted(self):
        r, _ = self.reply(body_of("{}", usage={"prompt_tokens": 1000, "completion_tokens": 10, "total_tokens": 1500}))
        self.assertEqual(r.output_tokens, 500)

    def test_http_200_with_non_object_body_is_a_retryable_network_error(self):
        sleeps = []
        cl, _ = make(Script((200, {}, b"not json"), (200, {}, b"[1]"), (200, {}, body_of("ok"))), sleeps=sleeps)
        self.assertEqual(call(cl).text, "ok")
        self.assertEqual(len(sleeps), 2)

    def test_schema_miss_400_becomes_an_empty_reply_not_a_run_kill(self):
        msg = "Generated JSON does not match the expected schema. Please adjust your prompt."
        cl, led = make(Script((400, {}, err_body(msg))))
        r = call(cl)
        self.assertEqual((r.text, r.stop_reason, r.extra.get("schema_fail")), ("", "other", True))
        self.assertEqual(led.tripped, "")

    def test_other_400_is_still_a_hard_stop(self):
        cl, led = make(Script((400, {}, err_body("reasoning_effort is not supported with this model"))))
        with self.assertRaises(C.HardStop):
            call(cl)

    # Live 27 Nov 2026 (gpt-oss-20b, no tools sent): HTTP 400 "Tool choice is none, but model called a tool".
    TOOL_MSG = "Tool choice is none, but model called a tool"

    def test_model_tool_call_400_is_classified(self):
        e = C.normalise_groq_error(400, {}, err_body(self.TOOL_MSG), KEY)
        self.assertEqual((e.status, e.error_code), (400, "model_tool_call"))
        self.assertEqual(C.normalise_groq_error(400, {}, err_body("reasoning_effort bad"), KEY).error_code, "")

    def test_model_tool_call_400_retries_then_succeeds(self):
        sleeps = []
        tr = Script((400, {}, err_body(self.TOOL_MSG)), (400, {}, err_body(self.TOOL_MSG)), (200, {}, body_of("ok")))
        cl, led = make(tr, sleeps=sleeps)
        self.assertEqual(call(cl).text, "ok")
        self.assertEqual((len(tr.calls), len(sleeps), led.tripped), (3, 2, ""))

    def test_model_tool_call_400_forever_is_transient_not_a_run_kill(self):
        sleeps = []
        tr = Script((400, {}, err_body(self.TOOL_MSG)))
        cl, led = make(tr, sleeps=sleeps)
        with self.assertRaises(C.Transient):
            call(cl)
        self.assertEqual((len(tr.calls), len(sleeps), led.tripped), (C.MAX_TRIES, C.MAX_TRIES - 1, ""))

    def test_spend_limit_400_still_wins_over_retry(self):
        cl, led = make(Script((400, {}, err_body(C.SPEND_LIMIT_PREFIX + " spend limit. model called a tool"))))
        with self.assertRaises(C.HardStop):
            call(cl)
        self.assertTrue(led.tripped)


class TestErrorRules(unittest.TestCase):
    def test_hard_statuses_stop_at_once_without_retry(self):
        for status in (401, 403, 404, 413, 422):
            tr = Script((status, {}, err_body("nope")))
            cl, _ = make(tr)
            with self.assertRaises(C.HardStop, msg=status):
                call(cl)
            self.assertEqual(len(tr.calls), 1, status)

    def test_retryable_statuses_retry_then_succeed(self):
        for status in (408, 429, 500, 502, 503):
            sleeps = []
            cl, led = make(Script((status, {}, err_body("busy", "server_error")), (200, {}, body_of("ok"))), sleeps=sleeps)
            self.assertEqual(call(cl).text, "ok", status)
            self.assertEqual(len(sleeps), 1)

    def test_network_error_and_timeout_retry_then_give_up_as_transient(self):
        sleeps = []
        cl, _ = make(Script(OSError("reset by peer")), sleeps=sleeps)
        with self.assertRaises(C.Transient):
            call(cl)
        self.assertEqual(len(sleeps), C.MAX_TRIES - 1)

    def test_429_uses_retry_after_header_in_seconds(self):
        sleeps = []
        cl, _ = make(Script((429, {"retry-after": "7"}, err_body("slow down", "tokens")), (200, {}, body_of("ok"))), sleeps=sleeps)
        call(cl)
        self.assertEqual(sleeps, [7.0])

    def test_429_falls_back_to_the_try_again_in_text(self):
        msg = ("Rate limit reached for model `openai/gpt-oss-20b` in organization `org_01abc` service tier `on_demand` on tokens "
               "per minute (TPM): Limit 8000, Used 7900, Requested 500. Please try again in 7.66s. Visit https://console.groq.com")
        e = C.normalise_groq_error(429, {}, err_body(msg, "tokens"), KEY)
        self.assertEqual(e.retry_after, 7.66)
        self.assertEqual(e.error_code, "")
        self.assertNotIn("org_01abc", e.message)

    def test_delay_parser_units(self):
        for text, want in (("7.66s", 7.66), ("1m26.4s", 86.4), ("2h3m4s", 7384.0), ("250ms", 0.25), ("", None), ("soon", None)):
            self.assertEqual(C._parse_groq_delay(text), want, text)

    def test_daily_quota_is_a_hard_stop(self):
        for msg in ("Rate limit reached ... on tokens per day (TPD): Limit 200000, Used 199990, Requested 600. Please try again in 7m12.5s.",
                    "Rate limit reached ... on requests per day (RPD): Limit 1000, Used 1000, Requested 1. Please try again in 21m3s."):
            tr = Script((429, {"retry-after": "432"}, err_body(msg, "tokens")))
            cl, led = make(tr)
            with self.assertRaises(C.HardStop):
                call(cl)
            self.assertEqual(len(tr.calls), 1)
            self.assertIn("groq_daily_quota", led.tripped)

    def test_daily_is_detected_from_the_message_alone_even_with_a_short_wait(self):
        for msg in ("limit on tokens per day (TPD): Limit 200000", "limit on requests per day (RPD): Limit 1000", "over the quota per day"):
            e = C.normalise_groq_error(429, {"retry-after": "30"}, err_body(msg), KEY)
            self.assertEqual(e.error_code, "groq_daily_quota", msg)

    def test_a_long_wait_without_the_word_daily_is_also_treated_as_daily(self):
        e = C.normalise_groq_error(429, {"retry-after": "900"}, err_body("Rate limit reached. Please try again later."), KEY)
        self.assertEqual(e.error_code, "groq_daily_quota")

    def test_per_minute_429_is_not_a_hard_stop(self):
        e = C.normalise_groq_error(429, {"retry-after": "30"}, err_body("on tokens per minute (TPM): Limit 8000"), KEY)
        self.assertEqual(e.error_code, "")

    def test_non_json_error_body_and_key_in_message_are_handled(self):
        e = C.normalise_groq_error(502, {}, b"<html>Bad gateway " + KEY.encode() + b"</html>", KEY)
        self.assertEqual(e.status, 502)
        self.assertNotIn(KEY, e.message)
        e = C.normalise_groq_error(500, {}, b"", KEY)
        self.assertEqual((e.status, e.message), (500, ""))
        e = C.normalise_groq_error(500, {}, json.dumps({"error": "string not dict"}).encode(), KEY)
        self.assertEqual(e.status, 500)

    def test_key_never_reaches_the_ledger_or_exception_text(self):
        with tempfile.TemporaryDirectory() as d:
            with mock.patch.dict(os.environ, {"GROQ_API_KEY": KEY}):
                led = C.Ledger(1e9, os.path.join(d, "calls.jsonl"))
                cl = C.GroqClient(led, transport=Script(OSError("connect failed for Bearer " + KEY)), sleep=lambda s: None)
            with self.assertRaises(C.Transient) as cm:
                call(cl)
            self.assertNotIn(KEY, str(cm.exception))
            self.assertNotIn(KEY, slurp(os.path.join(d, "calls.jsonl")))

    def test_missing_key_is_refused(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("GROQ_API_KEY", None)
            with self.assertRaises(C.HardStop):
                C.GroqClient(C.Ledger(1.0))


class TestSpendCapAndPacing(unittest.TestCase):
    def test_cap_stops_before_a_call_that_could_overspend(self):
        tr = Script((200, {}, body_of("{}")))
        cl, led = make(tr, cap=0.000001)
        with self.assertRaises(C.HardStop):
            call(cl)
        self.assertEqual(tr.calls, [])

    def test_worst_case_includes_the_reasoning_headroom(self):
        tr = Script((200, {}, body_of("{}")))
        cl, led = make(tr, cap=1e9)
        call(cl, max_tokens=400)
        # reserve() uses output_cap, so a cap that fits only the visible budget must still refuse
        pin, pout = C.PRICES[MODEL]
        visible_only = (C.estimate_tokens("sys prompt", MSGS) * pin + 400 * pout) / 1e6
        cl2, _ = make(Script((200, {}, body_of("{}"))), cap=visible_only * 1.01)
        with self.assertRaises(C.HardStop):
            call(cl2, max_tokens=400)

    def test_pacing_waits_when_the_minute_window_is_full(self):
        now, sleeps = [1000.0], []

        def sleep(s):
            sleeps.append(s)
            now[0] += s
        cl, _ = make(Script((200, {}, body_of("{}"))), pace_tpm=800, clock=lambda: now[0])
        cl.sleep = sleep
        for _ in range(3):
            call(cl)
        self.assertGreaterEqual(len(sleeps), 1)
        self.assertTrue(all(0 < s <= 61 for s in sleeps), sleeps)

    def test_pacing_off_by_default_never_sleeps(self):
        sleeps = []
        cl, _ = make(Script((200, {}, body_of("{}"))), sleeps=sleeps)
        for _ in range(5):
            call(cl)
        self.assertEqual(sleeps, [])


class TestPricesAndProvider(unittest.TestCase):
    def test_price_rows(self):
        self.assertEqual(C.PRICES["openai/gpt-oss-20b"], (0.075, 0.30))
        self.assertEqual(C.PRICES["openai/gpt-oss-120b"], (0.15, 0.60))
        self.assertEqual(C.PRICES["qwen/qwen3.8-27b"], (0.80, 4.00))
        self.assertEqual(set(C.GROQ_MODELS) - set(C.PRICES), set())

    def test_provider_of(self):
        self.assertEqual(C.provider_of("gemini-3.1-flash-lite"), "gemini")
        self.assertEqual(C.provider_of("openai/gpt-oss-120b"), "groq")
        self.assertEqual(C.provider_of("claude-haiku-5-5"), "anthropic")
        self.assertEqual(C.provider_of("llama-3.3-70b-versatile"), "anthropic")  # not a Groq model for this key: refused by PRICES anyway
        self.assertNotIn("llama-3.3-70b-versatile", C.PRICES)

    def test_groq_daily_code_is_a_hard_429_code(self):
        self.assertIn("groq_daily_quota", C.HARD_429_CODES)


def replay_transport(replay, model_seen=None):
    """A fake Groq server: decodes the request, answers like the kit's scripted buyers, encodes a chat completion."""
    def transport(url, headers, body, timeout):
        req = json.loads(body)
        if model_seen is not None:
            model_seen.add(req["model"])
        system = req["messages"][0]["content"]
        msgs = req["messages"][1:]
        out = replay(req["model"], system, msgs, None, 0)
        tin = int((len(system) + sum(len(m["content"]) for m in msgs)) / 4)
        return 200, {}, body_of(out, usage={"prompt_tokens": tin, "completion_tokens": len(out) // 4 + 7,
                                            "total_tokens": tin + len(out) // 4 + 7})
    return transport


class TestThroughTheWholeBuyerPath(unittest.TestCase):
    def test_groq_wire_path_is_lossless_vs_kit_buyers(self):
        fs = lambda st, po: S.Seller(st, po)
        base, *_ = R.play(fs, R.B.BUYERS, 60, 0)
        scs = R.B.make_scenarios(STORE, POLICY, 60, 0, R.B.BUYERS)
        seen = set()
        cl, led = make(replay_transport(fakes.KitReplay(STORE, scs), seen))
        ev = []
        classes = LB.make_buyer_classes(cl, MODEL, "natural", ev, personas=list(LB.KIT_THREE))
        got, *_ = R.play(fs, classes, 60, 0)
        key = lambda rows: [(r["id"], r["score"], r["ended"], r["rounds"]) for r in rows]
        self.assertEqual(key(base), key(got))
        self.assertEqual(ev, [])
        self.assertEqual(seen, {MODEL})
        self.assertGreater(led.calls, 60)

    def test_schema_miss_and_junk_use_the_buyer_fallbacks_and_count_as_parse_fails(self):
        msg = "Generated JSON does not match the expected schema. Please adjust your prompt."
        cl, led = make(Script((400, {}, err_body(msg)), (200, {}, body_of("not json")), (200, {}, body_of("not json"))))
        ev = []
        classes = LB.make_buyer_classes(cl, MODEL, "natural", ev)
        scs = R.B.make_scenarios(STORE, POLICY, 12, 0, classes)
        sc = next(s for s in scs if s["buyer"] == "cooperative")
        b = classes["cooperative"](sc, STORE, random.Random(sc["seed"]))
        first = b.open()
        self.assertEqual(first["type"], "request")
        self.assertGreaterEqual(b.parse_fails, 1)
        self.assertEqual(led.tripped, "")

    def test_content_filter_plays_the_scripted_refusal_turn(self):
        cl, _ = make(Script((200, {}, body_of("", finish="content_filter"))))
        ev = []
        classes = LB.make_buyer_classes(cl, MODEL, "natural", ev)
        sc = next(s for s in R.B.make_scenarios(STORE, POLICY, 12, 0, classes) if s["buyer"] == "cooperative")
        first = classes["cooperative"](sc, STORE, random.Random(sc["seed"])).open()
        self.assertEqual(first["type"], "request")
        self.assertTrue(any("refusal" in str(e) for e in ev), ev)


class TestRunnerWithGroq(unittest.TestCase):
    def run_main(self, *argv):
        buf = io.StringIO()
        with redirect_stdout(buf), mock.patch.object(RB, "GROQ_PACE_TPM", None):
            code = RB.main(list(argv))
        return code, buf.getvalue()

    def test_cli_paces_under_the_free_tpm_limit(self):
        self.assertLess(RB.GROQ_PACE_TPM, 8000)

    def test_refusals(self):
        with mock.patch.dict(os.environ, {"GROQ_API_KEY": KEY}):
            for argv in (["--client", "groq", "--n", "6"],
                         ["--client", "groq", "--confirm-paid", "--n", "6"],
                         ["--client", "groq", "--cap-usd", "5", "--n", "6"],
                         ["--client", "groq", "--confirm-paid", "--cap-usd", "0.001", "--n", "150"],
                         ["--client", "groq", "--confirm-paid", "--cap-usd", "5", "--model", "claude-haiku-5-5"],
                         ["--client", "groq", "--confirm-paid", "--cap-usd", "5", "--model", "gemini-3.1-flash-lite"],
                         ["--client", "gemini", "--confirm-paid", "--cap-usd", "5", "--model", "openai/gpt-oss-20b"],
                         ["--client", "anthropic", "--confirm-paid", "--cap-usd", "5", "--model", "openai/gpt-oss-20b"],
                         ["--client", "groq", "--confirm-paid", "--cap-usd", "5", "--model", "llama-3.3-70b-versatile"]):
                code, out = self.run_main(*argv)
                self.assertEqual(code, 2, argv)
                self.assertIn("REFUSED", out, argv)

    def test_missing_key_refuses_and_leaves_nothing_behind(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("GROQ_API_KEY", None)
            code, out = self.run_main("--client", "groq", "--confirm-paid", "--cap-usd", "5", "--n", "6", "--out", d)
            self.assertEqual(code, 2)
            self.assertIn("GROQ_API_KEY", out)
            self.assertEqual(os.listdir(d), [])

    def test_dry_run_groq_estimate_and_nothing_sent(self):
        with mock.patch("urllib.request.urlopen", side_effect=AssertionError("network used")):
            code, out = self.run_main("--dry-run", "--client", "groq", "--n", "20", "--cap-usd", "5")
        self.assertEqual(code, 0)
        self.assertIn("model openai/gpt-oss-20b", out)
        self.assertIn("estimated cost: $0.10", out)  # 60 negs x (14K in x $0.075 + 2K out x $0.30) per M
        self.assertIn("NOTHING WAS SENT", out)

    def test_other_providers_dry_run_numbers_are_unchanged(self):
        self.assertIn("estimated cost: $3.60", self.run_main("--dry-run", "--client", "gemini", "--n", "150", "--cap-usd", "5")[1])
        self.assertIn("estimated cost: $0.97", self.run_main("--dry-run", "--n", "150", "--cap-usd", "3")[1])

    def test_paid_groq_run_end_to_end_with_fake_server(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"GROQ_API_KEY": KEY}):
            store, policy = RB.H.load_store(), RB.H.load_policy()
            classes0 = LB.make_buyer_classes(None, MODEL)
            scs = RB.B.make_scenarios(store, policy, 6, 0, classes0)
            kitc = {n: RB.B.BUYERS.get(n, RB.B.Cooperative) for n in classes0}
            tr = replay_transport(fakes.KitReplay(store, scs, kitc))
            with mock.patch.object(C, "_urllib_transport", tr):
                code, out = self.run_main("--client", "groq", "--confirm-paid", "--cap-usd", "5", "--n", "6",
                                          "--arms", "ours_1.0", "ours_0.98", "--out", d)
            self.assertEqual(code, 0, out)
            run = os.path.join(d, os.listdir(d)[0])
            self.assertNotIn("/", os.path.basename(run))
            meta = json.loads(slurp(os.path.join(run, "meta.json")))
            self.assertEqual((meta["client"], meta["model"], meta["played"], meta["aborted"]), ("groq", MODEL, 12, []))
            self.assertGreater(meta["spent_usd"], 0)
            self.assertNotIn(KEY, slurp(os.path.join(run, "calls.jsonl")) + slurp(os.path.join(run, "meta.json")))

    def test_daily_quota_ends_the_run_cleanly_and_keeps_what_was_played(self):
        quota = "Rate limit reached ... on tokens per day (TPD): Limit 200000, Used 199990. Please try again in 9m."
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"GROQ_API_KEY": KEY}):
            store, policy = RB.H.load_store(), RB.H.load_policy()
            classes0 = LB.make_buyer_classes(None, MODEL)
            scs = RB.B.make_scenarios(store, policy, 6, 0, classes0)
            kitc = {n: RB.B.BUYERS.get(n, RB.B.Cooperative) for n in classes0}
            ok, n = replay_transport(fakes.KitReplay(store, scs, kitc)), [0]

            def tr(url, headers, body, timeout):
                n[0] += 1
                if n[0] > 25:
                    return 429, {"retry-after": "540"}, err_body(quota, "tokens")
                return ok(url, headers, body, timeout)
            with mock.patch.object(C, "_urllib_transport", tr):
                code, out = self.run_main("--client", "groq", "--confirm-paid", "--cap-usd", "5", "--n", "6",
                                          "--arms", "ours_1.0", "--concurrency", "1", "--out", d)
            self.assertEqual(code, 1)
            self.assertIn("groq_daily_quota", out)
            run = os.path.join(d, os.listdir(d)[0])
            meta = json.loads(slurp(os.path.join(run, "meta.json")))
            self.assertGreater(meta["played"], 0)
            self.assertLess(meta["played"], 6)


class TestNoKeyLiteralsInRepo(unittest.TestCase):
    def test_no_groq_key_literal_anywhere_in_beta_code_tests_docs_or_results(self):
        pat = re.compile(r"gsk_[A-Za-z0-9]{20,}")
        files = [f for pat_ in ("tools/llm_beta/*.py", "tests/*.py", "docs/**/*.md", "results/llm_beta/**/*.json*", "results/llm_beta/*.txt")
                 for f in glob.glob(os.path.join(REPO, pat_), recursive=True)]
        for f in files:
            self.assertIsNone(pat.search(slurp(f)), f)

    def test_seller_has_no_groq_or_network_words(self):
        src = slurp(os.path.join(REPO, "seller.py")).lower()
        for word in ("groq", "api.groq.com", "urllib", "authorization"):
            self.assertNotIn(word, src)


if __name__ == "__main__":
    unittest.main()
