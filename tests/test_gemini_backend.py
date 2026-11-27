"""Gemini backend for the LLM buyer beta. Offline: the HTTP transport is replaced, nothing leaves this machine.

Wire shape source: Google's discovery document for v1beta (revision 20261126), see tools/llm_beta/client.py.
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

MODEL = "gemini-3.1-flash-lite"
KEY = "TESTKEY-not-a-real-key-0123456789"
MSGS = [{"role": "user", "content": "open"}, {"role": "assistant", "content": "{}"}, {"role": "user", "content": "offer"}]


def slurp(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def body_of(text="{}", finish="STOP", usage=None, parts=None, **top):
    d = {"candidates": [{"content": {"role": "model", "parts": parts if parts is not None else [{"text": text}]},
                         "finishReason": finish}],
         "usageMetadata": usage if usage is not None else {"promptTokenCount": 1000, "candidatesTokenCount": 80,
                                                           "thoughtsTokenCount": 20, "totalTokenCount": 1100},
         "modelVersion": "x", "responseId": "resp_1"}
    d.update(top)
    return json.dumps(d).encode()


def err_body(code, status, message="boom", details=None):
    e = {"code": code, "message": message, "status": status}
    if details is not None:
        e["details"] = details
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
    with mock.patch.dict(os.environ, {"GEMINI_API_KEY": KEY}):
        led = C.Ledger(cap)
        cl = C.GeminiClient(led, transport=transport, sleep=(sleeps.append if sleeps is not None else (lambda s: None)), **kw)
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
        self.assertEqual(self.url, "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.1-flash-lite:generateContent")
        self.assertEqual(self.hdr["x-goog-api-key"], KEY)
        self.assertEqual(self.hdr["Content-Type"], "application/json")
        self.assertNotIn(KEY, self.url)
        self.assertNotIn(KEY, self.raw.decode())
        self.assertEqual(self.timeout, 120.0)  # valid replies were seen at 79 s; 60 s cut good calls off

    def test_system_and_roles(self):
        self.assertEqual(self.req["systemInstruction"], {"parts": [{"text": "sys prompt"}]})
        self.assertEqual([c["role"] for c in self.req["contents"]], ["user", "model", "user"])
        self.assertEqual([c["parts"][0]["text"] for c in self.req["contents"]], ["open", "{}", "offer"])

    def test_generation_config(self):
        cfg = self.req["generationConfig"]
        self.assertEqual(cfg["maxOutputTokens"], 100 + C.GEMINI_THINK_HEADROOM)
        self.assertEqual(cfg["responseFormat"], {"text": {"mimeType": "APPLICATION_JSON", "schema": P.SCHEMA}})
        self.assertEqual(cfg["thinkingConfig"], {"thinkingLevel": "MINIMAL"})
        for banned in ("temperature", "topP", "topK", "responseSchema", "responseJsonSchema", "responseMimeType"):
            self.assertNotIn(banned, cfg)
        self.assertEqual(set(self.req), {"systemInstruction", "contents", "generationConfig"})

    def test_legacy_schema_mode_is_one_flag_away(self):
        tr = Script((200, {}, body_of("{}")))
        cl, _ = make(tr, schema_mode="response_json_schema")
        call(cl)
        cfg = json.loads(tr.calls[0][2])["generationConfig"]
        self.assertEqual((cfg["responseMimeType"], cfg["responseJsonSchema"]), ("application/json", P.SCHEMA))
        self.assertNotIn("responseFormat", cfg)
        with mock.patch.dict(os.environ, {"GEMINI_API_KEY": KEY}), self.assertRaises(C.HardStop):
            C.GeminiClient(C.Ledger(1.0), schema_mode="nope")

    def test_thinking_level_per_model(self):
        for model, level in (("gemini-3.5-flash-lite", "MINIMAL"), ("gemini-3.6-flash", "MINIMAL"), ("gemini-3.8-flash", "LOW")):
            tr = Script((200, {}, body_of("{}")))
            cl, _ = make(tr)
            call(cl, model)
            self.assertEqual(json.loads(tr.calls[0][2])["generationConfig"]["thinkingConfig"], {"thinkingLevel": level})

    def test_schema_uses_only_keys_google_lists_as_supported(self):
        supported = {"$id", "$defs", "$ref", "$anchor", "type", "format", "title", "description", "enum", "items",
                     "prefixItems", "minItems", "maxItems", "minimum", "maximum", "anyOf", "oneOf", "properties",
                     "additionalProperties", "required", "propertyOrdering"}

        def keys(node):
            for k, v in node.items():
                yield k
                if k == "properties":
                    for sub in v.values():
                        yield from keys(sub)
                elif k == "items" and isinstance(v, dict):
                    yield from keys(v)
        self.assertLessEqual(set(keys(P.SCHEMA)), supported)

    def test_needs_key_in_environment(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("GEMINI_API_KEY", None)
            with self.assertRaises(C.HardStop) as cm:
                C.GeminiClient(C.Ledger(1.0))
        self.assertIn("GEMINI_API_KEY", str(cm.exception))


class TestResponseMapping(unittest.TestCase):
    def reply(self, body, **kw):
        cl, led = make(Script((200, {}, body)), **kw)
        return call(cl), led

    def test_text_cost_and_request_id(self):
        r, led = self.reply(body_of('{"type":"accept"}'))
        self.assertEqual((r.text, r.stop_reason, r.request_id), ('{"type":"accept"}', "end_turn", "resp_1"))
        self.assertEqual((r.input_tokens, r.output_tokens), (1000, 100))  # candidates 80 + thoughts 20
        self.assertAlmostEqual(led.spent, (1000 * 0.25 + 100 * 1.50) / 1e6)

    def test_thought_parts_are_not_text_and_parts_are_joined(self):
        r, _ = self.reply(body_of(parts=[{"text": "secret reasoning", "thought": True}, {"text": '{"a":'}, {"text": '1}'}]))
        self.assertEqual(r.text, '{"a":1}')

    def test_output_never_undercounted_when_total_is_bigger(self):
        r, _ = self.reply(body_of(usage={"promptTokenCount": 1000, "candidatesTokenCount": 10, "totalTokenCount": 1500}))
        self.assertEqual(r.output_tokens, 500)

    def test_missing_usage_bills_worst_case(self):
        r, led = self.reply(body_of(usage={}))
        self.assertTrue(r.extra["usage_missing"])
        self.assertEqual(r.output_tokens, 100 + C.GEMINI_THINK_HEADROOM)
        self.assertGreater(led.spent, 0)

    def test_bad_usage_values_do_not_crash(self):
        r, _ = self.reply(body_of(usage={"promptTokenCount": "x", "candidatesTokenCount": True}))
        self.assertTrue(r.extra["usage_missing"])

    def test_finish_reasons(self):
        for finish, stop in (("STOP", "end_turn"), ("MAX_TOKENS", "max_tokens"), ("SAFETY", "refusal"),
                             ("PROHIBITED_CONTENT", "refusal"), ("BLOCKLIST", "refusal"), ("SPII", "refusal"),
                             ("RECITATION", "refusal"), ("MALFORMED_RESPONSE", "other"), ("LANGUAGE", "other"), ("", "other")):
            r, _ = self.reply(body_of("x", finish=finish))
            self.assertEqual(r.stop_reason, stop, finish)

    def test_prompt_blocked_without_candidates_is_refusal(self):
        r, _ = self.reply(json.dumps({"promptFeedback": {"blockReason": "SAFETY"},
                                      "usageMetadata": {"promptTokenCount": 50, "totalTokenCount": 50}}).encode())
        self.assertEqual((r.text, r.stop_reason), ("", "refusal"))

    def test_empty_200_is_not_a_refusal_and_has_no_text(self):
        for raw in (b"{}", json.dumps({"candidates": []}).encode(), json.dumps({"candidates": [{}]}).encode(),
                    json.dumps({"candidates": [None, 3], "promptFeedback": {"blockReason": "BLOCK_REASON_UNSPECIFIED"}}).encode()):
            r, _ = self.reply(raw)
            self.assertEqual((r.text, r.stop_reason), ("", "other"))

    def test_non_json_or_non_object_200_is_a_retryable_network_style_error(self):
        for raw in (b"<html>oops</html>", b"[1,2]", b"null", b""):
            sleeps = []
            cl, _ = make(Script((200, {}, raw)), sleeps=sleeps)
            with self.assertRaises(C.Transient):
                call(cl)
            self.assertEqual(len(sleeps), C.MAX_TRIES - 1)  # the last failure raises before it would sleep


class TestErrorRules(unittest.TestCase):
    def go(self, *steps, cap=1e9):
        sleeps = []
        tr = Script(*steps)
        cl, led = make(tr, cap=cap, sleeps=sleeps)
        return cl, led, tr, sleeps

    def test_429_retry_delay_from_details_then_success(self):
        d = [{"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "34s"}]
        cl, led, tr, sl = self.go((429, {}, err_body(429, "RESOURCE_EXHAUSTED", "slow", d)), (200, {}, body_of("{}")))
        self.assertEqual(call(cl).text, "{}")
        self.assertEqual(sl, [34.0])
        self.assertEqual(len(tr.calls), 2)

    def test_retry_after_header_wins_and_is_capped(self):
        cl, led, tr, sl = self.go((429, {"Retry-After": "7"}, err_body(429, "RESOURCE_EXHAUSTED")), (200, {}, body_of("{}")))
        call(cl)
        self.assertEqual(sl, [7.0])
        d = [{"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "100000s"}]
        cl, led, tr, sl = self.go((429, {}, err_body(429, "RESOURCE_EXHAUSTED", "x", d)), (200, {}, body_of("{}")))
        call(cl)
        self.assertEqual(sl, [120.0])

    def test_429_without_hint_backs_off_exponentially(self):
        e = (429, {}, err_body(429, "RESOURCE_EXHAUSTED"))
        cl, led, tr, sl = self.go(e, e, e, (200, {}, body_of("{}")))
        call(cl)
        self.assertEqual(sl, [1.0, 2.0, 4.0])

    def test_daily_quota_is_hard_stop_and_latches(self):
        d = [{"@type": "type.googleapis.com/google.rpc.QuotaFailure",
              "violations": [{"quotaMetric": "x/generate_content_free_tier_requests",
                              "quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}]}]
        cl, led, tr, sl = self.go((429, {}, err_body(429, "RESOURCE_EXHAUSTED", "quota", d)), (200, {}, body_of("{}")))
        with self.assertRaises(C.HardStop):
            call(cl)
        self.assertEqual((len(tr.calls), sl), (1, []))
        self.assertTrue(led.tripped)
        with self.assertRaises(C.HardStop):
            call(cl)
        self.assertEqual(len(tr.calls), 1)

    def test_snake_case_quota_and_payment_codes_are_hard_stops(self):
        for status, code in ((429, "quota_exceeded"), (402, "payment_required")):
            cl, led, tr, sl = self.go((status, {}, err_body(code, "", "no more")), (200, {}, body_of("{}")))
            with self.assertRaises(C.HardStop):
                call(cl)
            self.assertEqual(len(tr.calls), 1)

    def test_snake_case_rate_limit_is_retried(self):
        cl, led, tr, sl = self.go((429, {}, err_body("rate_limit_exceeded", "")), (200, {}, body_of("{}")))
        self.assertEqual(call(cl).text, "{}")
        self.assertEqual(sl, [1.0])

    def test_client_errors_are_hard_stops_without_retry(self):
        for st in (400, 401, 402, 403, 404, 413, 422):
            cl, led, tr, sl = self.go((st, {}, err_body(st, "X", "bad")), (200, {}, body_of("{}")))
            with self.assertRaises(C.HardStop):
                call(cl)
            self.assertEqual(len(tr.calls), 1, st)

    def test_server_errors_and_network_retry(self):
        cl, led, tr, sl = self.go((500, {}, err_body(500, "INTERNAL")), (503, {}, err_body(503, "UNAVAILABLE")),
                                  (504, {}, err_body(504, "DEADLINE_EXCEEDED")), OSError("reset"), TimeoutError("slow"),
                                  (200, {}, body_of("{}")))
        with self.assertRaises(C.Transient):  # 5 tries used up before the sixth step
            call(cl)
        self.assertEqual(len(tr.calls), C.MAX_TRIES)
        cl, led, tr, sl = self.go((503, {}, err_body(503, "UNAVAILABLE")), OSError("reset"), (200, {}, body_of("{}")))
        self.assertEqual(call(cl).text, "{}")
        self.assertEqual(sl, [1.0, 2.0])

    def test_http_exception_is_a_network_error(self):
        import http.client
        cl, led, tr, sl = self.go(http.client.RemoteDisconnected("gone"), (200, {}, body_of("{}")))
        self.assertEqual(call(cl).text, "{}")

    def test_non_json_error_body_is_still_classified(self):
        cl, led, tr, sl = self.go((503, {}, b"<html>bad gateway</html>"), (200, {}, body_of("{}")))
        self.assertEqual(call(cl).text, "{}")
        e = C.normalise_gemini_error(502, {}, b"<html>bad gateway</html>")
        self.assertEqual((e.status, e.error_code), (502, ""))
        self.assertIn("bad gateway", e.message)
        e = C.normalise_gemini_error(500, None, b"")
        self.assertEqual(e.status, 500)

    def test_unexpected_status_is_hard_stop(self):
        cl, led, tr, sl = self.go((302, {}, b""), (200, {}, body_of("{}")))
        with self.assertRaises(C.HardStop):
            call(cl)

    def test_key_is_scrubbed_from_errors_and_logs(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "calls.jsonl")
            with mock.patch.dict(os.environ, {"GEMINI_API_KEY": KEY}):
                led = C.Ledger(1.0, path)
                cl = C.GeminiClient(led, transport=Script((400, {}, err_body(400, "INVALID_ARGUMENT", "bad key " + KEY))))
            with self.assertRaises(C.HardStop) as cm:
                call(cl)
            self.assertNotIn(KEY, str(cm.exception))
            self.assertNotIn(KEY, slurp(path))
            cl2, _ = make(Script(OSError("conn to host failed, key=" + KEY)), sleeps=[])
            with self.assertRaises(C.Transient) as cm2:
                call(cl2)
            self.assertNotIn(KEY, str(cm2.exception))

    def test_cap_blocks_before_any_request_and_counts_thinking_headroom(self):
        tr = Script((200, {}, body_of("{}")))
        # 1124 output tokens at $1.50/M is about $0.0017 worst case; without the headroom it would be $0.00015.
        cl, led = make(tr, cap=0.0015)
        with self.assertRaises(C.HardStop):
            call(cl)
        self.assertEqual((tr.calls, led.spent), ([], 0.0))

    def test_error_rows_cost_nothing_and_carry_no_key(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "calls.jsonl")
            with mock.patch.dict(os.environ, {"GEMINI_API_KEY": KEY}):
                led = C.Ledger(1.0, path)
                cl = C.GeminiClient(led, transport=Script((503, {}, err_body(503, "UNAVAILABLE")), (200, {}, body_of("{}"))),
                                    sleep=lambda s: None)
            call(cl)
            rows = [json.loads(x) for x in slurp(path).splitlines()]
            self.assertEqual([r["cost"] > 0 for r in rows], [False, True])
            self.assertEqual(rows[0]["status"], 503)
            self.assertNotIn(KEY, slurp(path))

    def test_gemini_prices_match_docs_values(self):
        self.assertEqual(C.PRICES["gemini-3.1-flash-lite"], (0.25, 1.50))
        self.assertEqual(C.PRICES["gemini-3.5-flash-lite"], (0.30, 2.50))
        self.assertEqual(C.PRICES["gemini-3.6-flash"], (0.75, 3.75))
        self.assertEqual(C.PRICES["gemini-3.8-flash"], (0.75, 3.75))
        self.assertTrue(all(C.is_gemini(m) for m in C.PRICES if m.startswith("gemini-")))
        self.assertFalse(C.is_gemini("claude-haiku-5-5"))
        self.assertEqual(set(C.THINKING_GEMINI), {m for m in C.PRICES if C.is_gemini(m)})

    def test_anthropic_cap_logic_unchanged_by_output_hook(self):
        led = C.Ledger(1.0)
        self.assertEqual(C.FakeClient(led, lambda *a: "x").output_cap(400), 400)


def replay_transport(replay, model_seen=None):
    """A fake Gemini server: decodes the request, answers like the kit's scripted buyers, encodes a Gemini response."""
    def transport(url, headers, body, timeout):
        req = json.loads(body)
        model = url.rsplit("/", 1)[1].split(":")[0]
        if model_seen is not None:
            model_seen.add(model)
        system = req["systemInstruction"]["parts"][0]["text"]
        msgs = [{"role": "assistant" if c["role"] == "model" else "user", "content": c["parts"][0]["text"]} for c in req["contents"]]
        out = replay(model, system, msgs, None, 0)
        tin = int((len(system) + sum(len(m["content"]) for m in msgs)) / 4)
        return 200, {}, body_of(out, usage={"promptTokenCount": tin, "candidatesTokenCount": len(out) // 4,
                                            "thoughtsTokenCount": 7, "totalTokenCount": tin + len(out) // 4 + 7})
    return transport


class TestThroughTheWholeBuyerPath(unittest.TestCase):
    def test_gemini_wire_path_is_lossless_vs_kit_buyers(self):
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
        self.assertGreater(led.spent, 0)

    def test_refusal_and_junk_through_gemini_use_the_buyer_fallbacks(self):
        cl, led = make(Script((200, {}, body_of("", finish="SAFETY")), (200, {}, body_of("not json")), (200, {}, body_of("not json"))))
        ev = []
        classes = LB.make_buyer_classes(cl, MODEL, "natural", ev)
        scs = R.B.make_scenarios(STORE, POLICY, 12, 0, classes)
        sc = next(s for s in scs if s["buyer"] == "cooperative")
        b =classes["cooperative"](sc, STORE, random.Random(sc["seed"]))
        first = b.open()
        self.assertEqual(first["type"], "request")  # refusal -> scripted Manipulator opening, still a valid message
        self.assertTrue(any("refusal" in str(e) for e in ev), ev)


class TestRunnerWithGemini(unittest.TestCase):
    def run_main(self, *argv):
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = RB.main(list(argv))
        return code, buf.getvalue()

    def test_refusals(self):
        with mock.patch.dict(os.environ, {"GEMINI_API_KEY": KEY}):
            for argv in (["--client", "gemini", "--n", "6"],
                         ["--client", "gemini", "--confirm-paid", "--n", "6"],
                         ["--client", "gemini", "--cap-usd", "5", "--n", "6"],
                         ["--client", "gemini", "--confirm-paid", "--cap-usd", "0.01", "--n", "150"],
                         ["--client", "gemini", "--confirm-paid", "--cap-usd", "5", "--model", "claude-haiku-5-5"],
                         ["--client", "anthropic", "--confirm-paid", "--cap-usd", "5", "--model", "gemini-3.1-flash-lite"],
                         ["--client", "gemini", "--confirm-paid", "--cap-usd", "5", "--model", "gemini-2.5-flash"]):
                code, out = self.run_main(*argv)
                self.assertEqual(code, 2, argv)
                self.assertIn("REFUSED", out, argv)

    def test_missing_key_refuses_and_leaves_nothing_behind(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("GEMINI_API_KEY", None)
            code, out = self.run_main("--client", "gemini", "--confirm-paid", "--cap-usd", "5", "--n", "6", "--out", d)
            self.assertEqual(code, 2)
            self.assertIn("GEMINI_API_KEY", out)
            self.assertEqual(os.listdir(d), [])

    def test_dry_run_gemini_estimate_and_nothing_sent(self):
        with mock.patch("urllib.request.urlopen", side_effect=AssertionError("network used")):
            code, out = self.run_main("--dry-run", "--client", "gemini", "--n", "150", "--cap-usd", "5")
        self.assertEqual(code, 0)
        self.assertIn("model gemini-3.1-flash-lite", out)
        self.assertIn("estimated cost: $3.60", out)  # 450 negs x (14K in x $0.25 + 3K out x $1.50) per M
        self.assertIn("output includes thinking tokens", out)
        self.assertIn("OK under cap", out)
        self.assertIn("NOTHING WAS SENT", out)

    def test_default_dry_run_numbers_for_claude_are_unchanged(self):
        code, out = self.run_main("--dry-run", "--n", "150", "--cap-usd", "3")
        self.assertIn("estimated cost: $0.97", out)

    def test_paid_gemini_run_end_to_end_with_fake_server(self):
        """Full CLI path: key from env, cap, ledger, buyers on Gemini wire format, analysis. Network replaced."""
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"GEMINI_API_KEY": KEY}):
            store, policy = RB.H.load_store(), RB.H.load_policy()
            classes0 = LB.make_buyer_classes(None, MODEL)
            scs = RB.B.make_scenarios(store, policy, 6, 0, classes0)
            kitc = {n: RB.B.BUYERS.get(n, RB.B.Cooperative) for n in classes0}
            tr = replay_transport(fakes.KitReplay(store, scs, kitc))
            with mock.patch.object(C, "_urllib_transport", tr):
                code, out = self.run_main("--client", "gemini", "--confirm-paid", "--cap-usd", "5", "--n", "6",
                                          "--arms", "ours_1.0", "ours_0.98", "--out", d)
            self.assertEqual(code, 0, out)
            run = os.path.join(d, os.listdir(d)[0])
            meta = json.loads(slurp(os.path.join(run, "meta.json")))
            self.assertEqual((meta["client"], meta["model"], meta["played"], meta["aborted"]), ("gemini", MODEL, 12, []))
            self.assertGreater(meta["spent_usd"], 0)
            self.assertLess(meta["spent_usd"], 5)
            self.assertNotIn(KEY, slurp(os.path.join(run, "calls.jsonl")) + slurp(os.path.join(run, "meta.json")))


class TestRunSurvivesFlakyCalls(unittest.TestCase):
    """Found live on 27 Nov 2026: one call with 5 timeouts used to trip the ledger and end the whole run."""

    def setup(self, d, fail):
        led = C.Ledger(1e9, os.path.join(d, "calls.jsonl"))
        classes0 = LB.make_buyer_classes(None, MODEL)
        scs = R.B.make_scenarios(STORE, POLICY, 8, 0, classes0)
        kitc = {n: R.B.BUYERS.get(n, R.B.Cooperative) for n in classes0}
        replay, n = fakes.KitReplay(STORE, scs, kitc), [0]

        def fn(*a):
            n[0] += 1
            exc = fail(n[0])
            if exc:
                raise exc
            return replay(*a)
        cl = C.FakeClient(led, fn)
        return led, scs, LB.make_buyer_classes(cl, MODEL), RB.make_arms(["ours_1.0"])

    def test_one_transient_skips_one_negotiation_and_run_continues(self):
        with tempfile.TemporaryDirectory() as d:
            led, scs, classes, arms = self.setup(d, lambda n: C.Transient("gave up after 5 tries") if n == 3 else None)
            recs, aborted = RB.run_arms(arms, scs, classes, STORE, POLICY, led, d, concurrency=1)
            self.assertEqual(led.tripped, "")
            self.assertEqual((len(recs), len(aborted)), (7, 1))
            self.assertTrue(aborted[0]["skipped"])
            self.assertEqual(len(slurp(os.path.join(d, "neg_ours_1.0.jsonl")).splitlines()), 7)

    def test_outage_breaker_stops_after_six_skips_in_a_row(self):
        with tempfile.TemporaryDirectory() as d:
            led, scs, classes, arms = self.setup(d, lambda n: C.Transient("timeout"))
            recs, aborted = RB.run_arms(arms, scs, classes, STORE, POLICY, led, d, concurrency=1)
            self.assertEqual(recs, [])
            self.assertEqual(len(aborted), RB.MAX_CONSECUTIVE_SKIPS)
            self.assertIn("outage", led.tripped)

    def test_success_resets_the_skip_streak(self):
        with tempfile.TemporaryDirectory() as d:
            bad = {1, 2, 3, 4, 5}  # 5 in a row is under the limit of 6, then a success
            led, scs, classes, arms = self.setup(d, lambda n: C.Transient("t") if n in bad else None)
            recs, aborted = RB.run_arms(arms, scs, classes, STORE, POLICY, led, d, concurrency=1)
            self.assertEqual(led.tripped, "")
            self.assertGreater(len(recs), 0)

    def test_hard_stop_still_ends_the_run(self):
        with tempfile.TemporaryDirectory() as d:
            led, scs, classes, arms = self.setup(d, lambda n: C.HardStop("auth") if n == 2 else None)
            recs, aborted = RB.run_arms(arms, scs, classes, STORE, POLICY, led, d, concurrency=1)
            self.assertIn("auth", led.tripped)
            self.assertLess(len(recs), 8)

    def test_skip_set_replays_nothing_already_saved(self):
        with tempfile.TemporaryDirectory() as d:
            led, scs, classes, arms = self.setup(d, lambda n: None)
            recs, _ = RB.run_arms(arms, scs, classes, STORE, POLICY, led, d, concurrency=1)
            done = {(r["arm"], r["id"]) for r in recs}
            calls = led.calls
            recs2, ab2 = RB.run_arms(arms, scs, classes, STORE, POLICY, led, d, concurrency=1, skip=done)
            self.assertEqual((recs2, ab2, led.calls), ([], [], calls))

    def test_resume_cli_skips_saved_negotiations_and_analysis_reads_both_dirs(self):
        from tools.llm_beta import analyze_beta as A
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as d2:
            led, scs, classes, arms = self.setup(d, lambda n: C.Transient("t") if n == 3 else None)
            RB.run_arms(arms, scs, classes, STORE, POLICY, led, d, concurrency=1)
            first = A.load(d)
            self.assertEqual(len(first), 7)
            code = RB.main(["--client", "fake", "--n", "8", "--arms", "ours_1.0", "--resume", d, "--out", d2])
            self.assertEqual(code, 0)
            run = os.path.join(d2, os.listdir(d2)[0])
            meta = json.loads(slurp(os.path.join(run, "meta.json")))
            self.assertEqual((meta["played"], meta["skipped_already_done"]), (1, 7))
            both = A.load(d) + A.load(run)
            self.assertEqual(sorted(r["id"] for r in both), sorted({r["id"] for r in both}))
            self.assertEqual(len(both), 8)


class TestNoKeyLiteralsInRepo(unittest.TestCase):
    def test_no_google_key_literal_anywhere_in_beta_code_or_tests(self):
        pat = re.compile(r"AQ\.[A-Za-z0-9_\-]{20,}|AIza[0-9A-Za-z_\-]{30,}")
        files = glob.glob(os.path.join(REPO, "tools", "llm_beta", "*.py")) + glob.glob(os.path.join(REPO, "tests", "*.py"))
        for f in files:
            self.assertIsNone(pat.search(slurp(f)), f)

    def test_seller_has_no_gemini_or_network_words(self):
        src = slurp(os.path.join(REPO, "seller.py")).lower()
        for word in ("gemini", "generativelanguage", "urllib", "x-goog"):
            self.assertNotIn(word, src)


if __name__ == "__main__":
    unittest.main()
