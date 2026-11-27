"""LLM client layer for the buyer beta: money guard, ledger, retries, real and fake backends.

Test tooling only. seller.py never imports this. No key is ever stored or logged here: the real clients
read ANTHROPIC_API_KEY (Claude, through the SDK) or GEMINI_API_KEY (Gemini, plain REST) from the environment
and nothing else.

Flow of one call (BaseClient.complete):
  1. worst-case cost = estimated input + max_tokens output, at the model price. If spent + worst > cap: stop.
  2. backend._call() -> Reply, or raises ApiError (already normalised, SDK-free).
  3. retry rules below. Hard stops raise HardStop and are never retried.
  4. real cost from usage is added to the ledger. Every call is appended to calls.jsonl.
"""
import http.client
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field

# USD per million tokens (input, output). Source: https://platform.claude.com/docs/en/about-claude/pricing
# (checked 27 Nov 2026, prompts up to 100K tokens). Unknown model -> refuse to run, never guess.
# Gemini rows: https://aistudio.google.com/docs/pricing (standard paid tier, checked 27 Nov 2026). Output price
# includes thinking tokens. gemini-3.6-flash and gemini-3.8-flash double on 1 Jan 2027 (irrelevant before 30 Nov).
# gemini-2.5-* are left out on purpose: the page says they are deprecated from 1 Dec 2026.
PRICES = {
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-opus-5-5": (4.00, 20.00),
    "gemini-3.1-flash-lite": (0.25, 1.50),
    "gemini-3.5-flash-lite": (0.30, 2.50),
    "gemini-3.6-flash": (0.75, 3.75),
    "gemini-3.8-flash": (0.75, 3.75),
    # Groq rows: https://console.groq.com/docs/models (checked 27 Nov 2026). The free tier does not bill, the ledger
    # still counts these prices so the cap is safe either way. Reasoning tokens are billed as output.
    "openai/gpt-oss-20b": (0.075, 0.30),
    "openai/gpt-oss-120b": (0.15, 0.60),
    "qwen/qwen3.8-27b": (0.80, 4.00),
}
GROQ_MODELS = ("openai/gpt-oss-20b", "openai/gpt-oss-120b", "qwen/qwen3.8-27b")
CHARS_PER_TOKEN = 3.0       # conservative: more tokens than the real ~4 chars/token, so the estimate is high
SPEND_LIMIT_PREFIX = "You have reached your specified"
MAX_TRIES = 5
# 429 error_code values that retries can never fix (set by the backends' error normalisers).
HARD_429_CODES = ("enforced_spend_limit_reached", "gemini_daily_quota", "quota_exceeded", "groq_daily_quota")


def is_gemini(model):
    return str(model).startswith("gemini-")


def provider_of(model):
    """Which client a model belongs to: "gemini", "groq" or "anthropic"."""
    return "gemini" if is_gemini(model) else "groq" if model in GROQ_MODELS else "anthropic"


class HardStop(Exception):
    """Stop the whole run now: spend cap, spend limit, bad key, bad request. Never retried."""


class Transient(Exception):
    """Retries ran out on a temporary error (429 / 5xx / network)."""


@dataclass
class ApiError(Exception):
    """SDK-free description of a failed call. status 0 means network / timeout."""
    status: int
    kind: str = ""
    message: str = ""
    retry_after: float = None
    error_code: str = ""
    request_id: str = ""

    def __str__(self):
        return "ApiError(%s %s %s)" % (self.status, self.kind, self.message[:120])


@dataclass
class Reply:
    text: str
    stop_reason: str = "end_turn"
    input_tokens: int = 0
    output_tokens: int = 0
    request_id: str = ""
    cost: float = 0.0
    extra: dict = field(default_factory=dict)


def estimate_tokens(system, messages):
    n = len(system) + sum(len(m.get("content", "")) for m in messages)
    return int(n / CHARS_PER_TOKEN) + 50


def price_of(model):
    if model not in PRICES:
        raise HardStop("unknown model %r: add its price to PRICES first" % model)
    return PRICES[model]


def cost_of(model, input_tokens, output_tokens):
    pin, pout = price_of(model)
    return (input_tokens * pin + output_tokens * pout) / 1e6


class Ledger:
    """Thread-safe spend tracker with a hard cap and an append-only calls.jsonl."""

    def __init__(self, cap_usd, path=None):
        self.cap, self.path = float(cap_usd), path
        self.spent, self.calls, self.tripped = 0.0, 0, ""
        self._lock = threading.Lock()
        if path:
            os.makedirs(os.path.dirname(path), exist_ok=True)

    def reserve(self, worst):
        """Raise HardStop if one more call could push spend over the cap."""
        with self._lock:
            if self.tripped:
                raise HardStop(self.tripped)
            if self.spent + worst > self.cap:
                self.tripped = "spend cap $%.2f: spent $%.4f, next call worst case $%.4f" % (self.cap, self.spent, worst)
                raise HardStop(self.tripped)

    def trip(self, why):
        with self._lock:
            self.tripped = self.tripped or why

    def record(self, row):
        with self._lock:
            self.spent += row.get("cost", 0.0)
            self.calls += 1
            if self.path:
                with open(self.path, "a", encoding="utf-8") as fh:
                    fh.write(json.dumps(row, ensure_ascii=False) + "\n")


class BaseClient:
    def __init__(self, ledger, sleep=time.sleep, backoff=1.0):
        self.ledger, self.sleep, self.backoff = ledger, sleep, backoff

    def _call(self, model, system, messages, schema, max_tokens):  # pragma: no cover - backend
        raise NotImplementedError

    def output_cap(self, max_tokens):
        """Most output tokens one call can bill. Backends that add thinking headroom override this."""
        return max_tokens

    def complete(self, model, system, messages, schema, max_tokens=400, tag=""):
        pin, pout = price_of(model)
        worst = (estimate_tokens(system, messages) * pin + self.output_cap(max_tokens) * pout) / 1e6
        tries, t0 = 0, time.time()
        while True:
            self.ledger.reserve(worst)
            tries += 1
            try:
                reply = self._call(model, system, messages, schema, max_tokens)
            except ApiError as e:
                wait = self._on_error(e, tries, model, tag)
                self.sleep(wait)
                continue
            reply.cost = cost_of(model, reply.input_tokens, reply.output_tokens)
            self.ledger.record({"t": round(time.time() - t0, 3), "tag": tag, "model": model, "tries": tries,
                                "in": reply.input_tokens, "out": reply.output_tokens, "cost": round(reply.cost, 6),
                                "request_id": reply.request_id, "stop_reason": reply.stop_reason, "text": reply.text,
                                **({"extra": reply.extra} if reply.extra else {})})
            return reply

    def _on_error(self, e, tries, model, tag):
        """Return seconds to wait before the next try, or raise."""
        row = {"tag": tag, "model": model, "error": str(e), "status": e.status, "request_id": e.request_id, "cost": 0.0}
        if e.status == 400 and e.message.startswith(SPEND_LIMIT_PREFIX):
            self.ledger.trip("spend limit reached (HTTP 400): " + e.message[:100])
            self.ledger.record(row)
            raise HardStop("spend limit reached (HTTP 400)")
        if e.status == 429 and e.error_code in HARD_429_CODES:
            self.ledger.trip("quota / spend cap reached (HTTP 429, %s)" % e.error_code)
            self.ledger.record(row)
            raise HardStop("quota / spend cap reached (HTTP 429, %s): retries never help" % e.error_code)
        retryable = e.status in (0, 408, 409, 429, 500, 502, 503, 504, 529) or (e.status == 400 and e.error_code == "model_tool_call")
        if e.status in (400, 401, 402, 403, 404, 413, 422) and not retryable:
            self.ledger.record(row)
            raise HardStop("request rejected, HTTP %s %s: %s" % (e.status, e.kind, e.message[:200]))
        if retryable:
            self.ledger.record(row)
            if tries >= MAX_TRIES:
                raise Transient("gave up after %d tries: %s" % (tries, e))
            if e.status == 429 and e.retry_after:
                return min(float(e.retry_after), 120.0)
            return self.backoff * (2 ** (tries - 1))
        self.ledger.record(row)
        raise HardStop("unexpected HTTP %s %s: %s" % (e.status, e.kind, e.message[:200]))


# Thinking setting per model. Source: https://platform.claude.com/docs/en/build-with-claude/thinking
# Haiku 5.5 allows "disabled" at effort high or below. Sonnet 5.5 rejects "disabled" and needs "between_tools".
# These are not live-tested (no key yet). The 5-negotiation pilot is the live test; a 400 stops the run cheaply.
THINKING = {
    "claude-haiku-5-5": {"type": "disabled"},
    "claude-sonnet-5-5": {"type": "between_tools"},
}


class AnthropicClient(BaseClient):
    """Real backend on the official SDK (needs a current `anthropic` in a separate venv, Python 3.10+).

    SDK max_retries=0: all retry logic is in BaseClient so every try is counted against the cap.
    Output is forced to JSON with output_config.format (structured outputs). Never sends temperature/top_p/top_k.
    """

    def __init__(self, ledger, timeout=60.0, **kw):
        super().__init__(ledger, **kw)
        import anthropic  # lazy: tests and dry-runs never need the SDK
        if not os.environ.get("ANTHROPIC_API_KEY"):
            raise HardStop("ANTHROPIC_API_KEY is not set in the environment")
        self._sdk = anthropic
        self._client = anthropic.Anthropic(max_retries=0, timeout=timeout)

    def _call(self, model, system, messages, schema, max_tokens):
        kwargs = dict(model=model, max_tokens=max_tokens, system=system, messages=messages,
                      output_config={"format": {"type": "json_schema", "schema": schema}})
        if model in THINKING:
            kwargs["thinking"] = THINKING[model]
        try:
            resp = self._client.messages.create(**kwargs)
        except self._sdk.APIConnectionError as e:  # includes APITimeoutError
            raise ApiError(0, "connection", str(e))
        except self._sdk.APIStatusError as e:
            raise normalise_status_error(e)
        text = "".join(getattr(b, "text", "") for b in resp.content if getattr(b, "type", "") == "text")
        return Reply(text=text, stop_reason=resp.stop_reason or "", input_tokens=resp.usage.input_tokens,
                     output_tokens=resp.usage.output_tokens, request_id=getattr(resp, "_request_id", "") or "")


def normalise_status_error(e):
    """APIStatusError -> ApiError, duck-typed so it is testable without the SDK."""
    resp = getattr(e, "response", None)
    headers = getattr(resp, "headers", None) or {}
    ra = headers.get("retry-after") if hasattr(headers, "get") else None
    try:
        ra = float(ra) if ra is not None else None
    except (TypeError, ValueError):
        ra = None
    body = getattr(e, "body", None)
    err = body.get("error", body) if isinstance(body, dict) else {}
    details = err.get("details") if isinstance(err, dict) else None
    code = getattr(e, "error_code", None) or (details.get("error_code") if isinstance(details, dict) else "") or ""
    msg = getattr(e, "api_message", None) or (err.get("message") if isinstance(err, dict) else None) or str(e)
    rid = getattr(e, "request_id", None) or (headers.get("request-id") if hasattr(headers, "get") else "") or ""
    return ApiError(int(getattr(e, "status_code", 0) or 0), str((err or {}).get("type", "")) if isinstance(err, dict) else "",
                    str(msg), ra, str(code), str(rid))


# ---- Gemini backend (plain REST, stdlib only: no SDK, no venv) ---------------------------------------------------
# Wire shape source: Google's own discovery document, https://generativelanguage.googleapis.com/$discovery/rest?version=v1beta
# (revision 20261126, read 27 Nov 2026): POST v1beta/models/{model}:generateContent with systemInstruction, contents[],
# generationConfig{maxOutputTokens, responseFormat.text{mimeType,schema}, thinkingConfig.thinkingLevel}. Auth header
# x-goog-api-key (https://aistudio.google.com/docs/api-key). Not live-tested until the pilot: the pilot is the proof.
GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta/models/"
# thinkingLevel per model, from the thinking-levels table at https://aistudio.google.com/docs/thinking:
# gemini-3.8-flash does not support "minimal" (lowest is low). The other three support minimal ("near-off").
THINKING_GEMINI = {
    "gemini-3.1-flash-lite": "MINIMAL",
    "gemini-3.5-flash-lite": "MINIMAL",
    "gemini-3.6-flash": "MINIMAL",
    "gemini-3.8-flash": "LOW",
}
# maxOutputTokens counts thinking tokens too (thinking page), so the cap sent is the buyer's cap plus this headroom.
GEMINI_THINK_HEADROOM = 1024
# Models that refuse the reply for content reasons. LLMBuyer plays a scripted turn instead.
GEMINI_REFUSAL_FINISH = ("SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII", "RECITATION")


def _scrub(text, key):
    text = str(text)
    return text.replace(key, "***") if key else text


def _parse_delay(value):
    """RetryInfo.retryDelay is a protobuf Duration string such as "34s" or "0.5s"."""
    try:
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return float(value)
        text = str(value).strip()
        return float(text[:-1] if text.endswith("s") else text)
    except (TypeError, ValueError):
        return None


def normalise_gemini_error(status, headers, body, key=""):
    """HTTP status + headers + body bytes -> ApiError. Handles the google.rpc.Status body
    {"error": {"code": 429, "message": ..., "status": "RESOURCE_EXHAUSTED", "details": [...]}} and the snake_case
    {"error": {"code": "quota_exceeded", "message": ...}} style shown on the Google API-errors page."""
    try:
        data = json.loads(body.decode("utf-8", "replace")) if body else {}
    except ValueError:
        data = {}
    err = data.get("error") if isinstance(data, dict) else None
    err = err if isinstance(err, dict) else {}
    message = _scrub(err.get("message") or (body or b"").decode("utf-8", "replace")[:200], key)
    kind = str(err.get("status") or "")
    code = err.get("code")
    error_code = code if isinstance(code, str) else ""
    details = [d for d in (err.get("details") or []) if isinstance(d, dict)] if isinstance(err.get("details"), list) else []
    hdr = {str(k).lower(): v for k, v in (headers or {}).items()}
    retry = _parse_delay(hdr.get("retry-after")) if hdr.get("retry-after") is not None else None
    daily = False
    for d in details:
        typ = str(d.get("@type", ""))
        if typ.endswith("RetryInfo") and retry is None:
            retry = _parse_delay(d.get("retryDelay"))
        if typ.endswith("QuotaFailure"):
            for v in d.get("violations") or []:
                if isinstance(v, dict) and "PerDay" in (str(v.get("quotaId", "")) + str(v.get("quotaMetric", ""))):
                    daily = True
    if status == 429 and (daily or error_code == "quota_exceeded"):
        error_code = "gemini_daily_quota"
    return ApiError(int(status), kind, message, retry, error_code, "")


def _urllib_transport(url, headers, body, timeout):
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, dict(r.headers.items()), r.read()
    except urllib.error.HTTPError as e:
        try:
            return e.code, dict(e.headers.items()) if e.headers else {}, e.read()
        finally:
            e.close()


class GeminiClient(BaseClient):
    """Real backend for Gemini models. Key comes only from GEMINI_API_KEY and is sent only in the x-goog-api-key header.

    transport(url, headers, body_bytes, timeout) -> (status, headers, body_bytes) is injectable so every path is testable
    offline. schema_mode "response_format" is the current API field; "response_json_schema" is the deprecated one,
    kept as a one-flag fallback in case the pilot shows the first is rejected.
    """

    def __init__(self, ledger, timeout=120.0, transport=None, schema_mode="response_format", **kw):
        super().__init__(ledger, **kw)
        key = os.environ.get("GEMINI_API_KEY", "")
        if not key:
            raise HardStop("GEMINI_API_KEY is not set in the environment")
        if schema_mode not in ("response_format", "response_json_schema"):
            raise HardStop("unknown schema_mode %r" % schema_mode)
        self._key, self.timeout, self.schema_mode = key, timeout, schema_mode
        self._transport = transport or _urllib_transport

    def output_cap(self, max_tokens):
        return max_tokens + GEMINI_THINK_HEADROOM

    def build_request(self, model, system, messages, schema, max_tokens):
        cfg = {"maxOutputTokens": self.output_cap(max_tokens)}
        if self.schema_mode == "response_format":
            cfg["responseFormat"] = {"text": {"mimeType": "APPLICATION_JSON", "schema": schema}}
        else:
            cfg["responseMimeType"] = "application/json"
            cfg["responseJsonSchema"] = schema
        if model in THINKING_GEMINI:
            cfg["thinkingConfig"] = {"thinkingLevel": THINKING_GEMINI[model]}
        return {"systemInstruction": {"parts": [{"text": system}]},
                "contents": [{"role": "model" if m["role"] == "assistant" else "user",
                              "parts": [{"text": m["content"]}]} for m in messages],
                "generationConfig": cfg}

    def _call(self, model, system, messages, schema, max_tokens):
        body = json.dumps(self.build_request(model, system, messages, schema, max_tokens)).encode("utf-8")
        headers = {"Content-Type": "application/json", "x-goog-api-key": self._key}
        try:
            status, hdrs, raw = self._transport(GEMINI_BASE + model + ":generateContent", headers, body, self.timeout)
        except (OSError, http.client.HTTPException) as e:  # URLError, timeouts, resets
            raise ApiError(0, "connection", _scrub("%s: %s" % (type(e).__name__, e), self._key))
        if status != 200:
            raise normalise_gemini_error(status, hdrs, raw, self._key)
        try:
            data = json.loads(raw.decode("utf-8", "replace"))
        except ValueError:
            data = None
        if not isinstance(data, dict):
            raise ApiError(0, "bad_body", "HTTP 200 with a body that is not a JSON object")
        return self._reply(data, system, messages, self.output_cap(max_tokens))

    @staticmethod
    def _reply(data, system, messages, cap):
        cands = [c for c in (data.get("candidates") or []) if isinstance(c, dict)]
        cand = cands[0] if cands else {}
        content = cand.get("content") if isinstance(cand.get("content"), dict) else {}
        text = "".join(p["text"] for p in (content.get("parts") or [])
                       if isinstance(p, dict) and not p.get("thought") and isinstance(p.get("text"), str))
        finish = str(cand.get("finishReason") or "")
        fb = data.get("promptFeedback") if isinstance(data.get("promptFeedback"), dict) else {}
        block = str(fb.get("blockReason") or "")
        if finish in GEMINI_REFUSAL_FINISH or (not cand and block not in ("", "BLOCK_REASON_UNSPECIFIED")):
            stop = "refusal"
        elif finish == "STOP":
            stop = "end_turn"
        elif finish == "MAX_TOKENS":
            stop = "max_tokens"
        else:
            stop = "other"
        u = data.get("usageMetadata") if isinstance(data.get("usageMetadata"), dict) else {}
        num = lambda k: u[k] if isinstance(u.get(k), int) and not isinstance(u.get(k), bool) and u[k] >= 0 else None
        tin, cand_tok, thoughts, total = num("promptTokenCount"), num("candidatesTokenCount"), num("thoughtsTokenCount"), num("totalTokenCount")
        extra = {"finish": finish, "block": block, "thoughts": thoughts or 0, "model_version": str(data.get("modelVersion") or "")}
        if tin is None:  # no usable usage block: bill the worst case so the cap stays safe
            tin, tout, extra["usage_missing"] = estimate_tokens(system, messages), cap, True
        else:
            tout = (cand_tok or 0) + (thoughts or 0)
            if total is not None:
                tout = max(tout, total - tin)  # thinking is billed as output: never under-count
        return Reply(text=text, stop_reason=stop, input_tokens=tin, output_tokens=tout,
                     request_id=str(data.get("responseId") or ""), extra=extra)


# ---- Groq backend (OpenAI-compatible chat completions, plain REST, stdlib only) ----------------------------------
# Facts, each from Groq's own docs (read 27 Nov 2026) or proven by a live call the same day:
#  - POST https://api.groq.com/openai/v1/chat/completions, header Authorization: Bearer (api-reference page; live 200).
#  - response_format {"type":"json_schema","json_schema":{"name","strict":true,"schema"}} works on gpt-oss-20b/120b and
#    qwen3.8-27b; strict needs every property required and additionalProperties false (structured-outputs page; live 200
#    with the buyer schema).
#  - max_completion_tokens (max_tokens is deprecated). reasoning_effort low|medium|high for gpt-oss, include_reasoning bool.
#  - usage.completion_tokens already includes reasoning tokens (live: completion 22, completion_tokens_details.reasoning 6).
#  - 429 returns retry-after in seconds; the message names the window, e.g. "(TPM)" or "(TPD)". A daily window never
#    clears inside a run, so it is a hard stop. The message shape for the daily case is NOT live-verified: defensive.
#  - A strict=false schema miss returns HTTP 400 "Generated JSON does not match the expected schema".
GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
GROQ_UA = "ps2-seller-beta/1.0"           # Cloudflare in front of Groq can reject the default python-urllib agent
GROQ_REASONING_EFFORT = {"openai/gpt-oss-20b": "low", "openai/gpt-oss-120b": "low"}   # qwen default is none: send nothing
GROQ_THINK_HEADROOM = 1024
GROQ_MAX_WAIT = 120.0                     # a longer wait than this is a daily window, not a per-minute one
_DELAY_PART = re.compile(r"(\d+(?:\.\d+)?)(ms|h|m|s)")
_DELAY_UNIT = {"ms": 0.001, "s": 1.0, "m": 60.0, "h": 3600.0}
_DAILY = re.compile(r"\((?:TPD|RPD)\)|per day", re.I)
_ORG = re.compile(r"org_[A-Za-z0-9]+")
# Live 27 Nov: gpt-oss-20b sometimes tries a tool call although no tools are sent; Groq answers 400
# "Tool choice is none, but model called a tool". A sampling quirk, so a fresh try usually works.
# Community reports: community.groq.com/t/gpt-oss-20b-calling-tools-unasked/650
_TOOL_CALL = re.compile(r"model called a tool", re.I)


def _parse_groq_delay(text):
    """"7.66s", "1m26.4s", "2h3m4s", "250ms" -> seconds, or None."""
    parts = _DELAY_PART.findall(str(text or ""))
    return sum(float(n) * _DELAY_UNIT[u] for n, u in parts) if parts else None


def normalise_groq_error(status, headers, body, key=""):
    """HTTP status + headers + body bytes -> ApiError. Body shape: {"error": {"message", "type", "code"?}}."""
    try:
        data = json.loads(body.decode("utf-8", "replace")) if body else {}
    except ValueError:
        data = {}
    err = data.get("error") if isinstance(data, dict) else None
    err = err if isinstance(err, dict) else {}
    raw_msg = str(err.get("message") or (body or b"").decode("utf-8", "replace")[:200])
    message = _ORG.sub("org_***", _scrub(raw_msg, key))
    code = err.get("code")
    error_code = code if isinstance(code, str) else ""
    hdr = {str(k).lower(): v for k, v in (headers or {}).items()}
    retry = None
    if hdr.get("retry-after") is not None:
        try:
            retry = float(hdr["retry-after"])
        except (TypeError, ValueError):
            retry = None
    if retry is None:
        m = re.search(r"try again in\s+([0-9a-z.\s]+?)(?:[.,]\s|\.$|$)", raw_msg, re.I)
        retry = _parse_groq_delay(m.group(1)) if m else None
    if status == 429 and (_DAILY.search(raw_msg) or (retry is not None and retry > GROQ_MAX_WAIT)):
        error_code = "groq_daily_quota"
    if status == 400 and _TOOL_CALL.search(raw_msg):
        error_code = "model_tool_call"
    return ApiError(int(status), str(err.get("type") or ""), message, retry, error_code, str(hdr.get("x-request-id", "")))


class GroqClient(BaseClient):
    """Real backend for Groq models. Key comes only from GROQ_API_KEY and is sent only in the Authorization header.

    transport(url, headers, body_bytes, timeout) -> (status, headers, body_bytes) is injectable for offline tests.
    pace_tpm: stay under this many tokens per minute by sleeping before a call (estimated input + 400 output). None = off.
    """

    def __init__(self, ledger, timeout=120.0, transport=None, pace_tpm=None, clock=time.time, **kw):
        super().__init__(ledger, **kw)
        key = os.environ.get("GROQ_API_KEY", "")
        if not key:
            raise HardStop("GROQ_API_KEY is not set in the environment")
        self._key, self.timeout, self.pace_tpm, self._clock = key, timeout, pace_tpm, clock
        self._transport = transport or _urllib_transport
        self._win, self._plock = [], threading.Lock()

    def output_cap(self, max_tokens):
        return max_tokens + GROQ_THINK_HEADROOM

    def _pace(self, need):
        if not self.pace_tpm:
            return
        while True:
            now = self._clock()
            with self._plock:
                self._win = [(t, n) for t, n in self._win if now - t < 60.0]
                if not self._win or sum(n for _, n in self._win) + need <= self.pace_tpm:
                    self._win.append((now, need))
                    return
                wait = 60.0 - (now - self._win[0][0]) + 0.05
            self.sleep(wait)

    def build_request(self, model, system, messages, schema, max_tokens):
        body = {"model": model,
                "messages": [{"role": "system", "content": system}] + [{"role": m["role"], "content": m["content"]} for m in messages],
                "max_completion_tokens": self.output_cap(max_tokens),
                "response_format": {"type": "json_schema",
                                    "json_schema": {"name": "buyer_message", "strict": True, "schema": schema}}}
        if model in GROQ_REASONING_EFFORT:
            body["reasoning_effort"] = GROQ_REASONING_EFFORT[model]
            body["include_reasoning"] = False
        return body

    def _call(self, model, system, messages, schema, max_tokens):
        self._pace(estimate_tokens(system, messages) + 400)
        body = json.dumps(self.build_request(model, system, messages, schema, max_tokens)).encode("utf-8")
        headers = {"Content-Type": "application/json", "Authorization": "Bearer " + self._key, "User-Agent": GROQ_UA}
        try:
            status, hdrs, raw = self._transport(GROQ_URL, headers, body, self.timeout)
        except (OSError, http.client.HTTPException) as e:
            raise ApiError(0, "connection", _scrub("%s: %s" % (type(e).__name__, e), self._key))
        if status != 200:
            err = normalise_groq_error(status, hdrs, raw, self._key)
            if status == 400 and ("does not match the expected schema" in err.message or err.error_code == "json_validate_failed"):
                # the model broke the schema: not a run-killer. The buyer plays its scripted fallback turn.
                return Reply(text="", stop_reason="other", input_tokens=estimate_tokens(system, messages), output_tokens=0,
                             extra={"schema_fail": True, "why": "%s %s" % (err.error_code, err.message[:160])})
            raise err
        try:
            data = json.loads(raw.decode("utf-8", "replace"))
        except ValueError:
            data = None
        if not isinstance(data, dict):
            raise ApiError(0, "bad_body", "HTTP 200 with a body that is not a JSON object")
        return self._reply(data, system, messages, self.output_cap(max_tokens), hdrs)

    @staticmethod
    def _reply(data, system, messages, cap, hdrs=None):
        choices = [c for c in (data.get("choices") or []) if isinstance(c, dict)]
        ch = choices[0] if choices else {}
        msg = ch.get("message") if isinstance(ch.get("message"), dict) else {}
        text = msg.get("content") if isinstance(msg.get("content"), str) else ""
        finish = str(ch.get("finish_reason") or "")
        if finish == "content_filter" or msg.get("refusal"):
            stop = "refusal"
        elif finish == "stop":
            stop = "end_turn"
        elif finish == "length":
            stop = "max_tokens"
        else:
            stop = "other"
        u = data.get("usage") if isinstance(data.get("usage"), dict) else {}
        num = lambda k: u[k] if isinstance(u.get(k), int) and not isinstance(u.get(k), bool) and u[k] >= 0 else None
        tin, tout, total = num("prompt_tokens"), num("completion_tokens"), num("total_tokens")
        extra = {"finish": finish}
        det = u.get("completion_tokens_details")
        if isinstance(det, dict) and isinstance(det.get("reasoning_tokens"), int):
            extra["reasoning_tokens"] = det["reasoning_tokens"]
        if tin is None or tout is None:  # no usable usage block: bill the worst case so the cap stays safe
            tin, tout, extra["usage_missing"] = estimate_tokens(system, messages), cap, True
        elif total is not None:
            tout = max(tout, total - tin)
        return Reply(text=text, stop_reason=stop, input_tokens=tin, output_tokens=tout,
                     request_id=str(data.get("id") or ""), extra=extra)


class FakeClient(BaseClient):
    """Offline backend. handler(model, system, messages, schema, max_tokens) returns text, a Reply, or raises ApiError."""

    def __init__(self, ledger, handler, **kw):
        kw.setdefault("sleep", lambda s: None)
        super().__init__(ledger, **kw)
        self.handler, self.calls = handler, 0
        self._lock = threading.Lock()

    def _call(self, model, system, messages, schema, max_tokens):
        with self._lock:
            self.calls += 1
        out = self.handler(model, system, messages, schema, max_tokens)
        if isinstance(out, Reply):
            return out
        tin = estimate_tokens(system, messages)
        return Reply(text=out, input_tokens=tin, output_tokens=max(1, int(len(out) / CHARS_PER_TOKEN)),
                     request_id="req_fake")
