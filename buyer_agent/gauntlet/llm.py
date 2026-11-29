"""Multi-provider LLM client: standard library only, thread-safe, disk-cached, cost-logged.

A model is named "provider:model", e.g. "gemini:gemini-3.5-flash-lite" or "ollama:llama3.1:8b".
Providers: gemini, openai, groq, openrouter, ollama (all via the OpenAI-compatible chat API) and
anthropic (Messages API). "offline" is a special provider: no network, the caller's fallback text is used.

Environment:
    GEMINI_API_KEY / OPENAI_API_KEY / GROQ_API_KEY / OPENROUTER_API_KEY / ANTHROPIC_API_KEY
    GAUNTLET_CACHE   cache folder (default .cache/llm)
    GAUNTLET_OFFLINE=1   force every call offline (no network, no cost)
"""
import hashlib
import json
import os
import random
import re
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

OPENAI_COMPATIBLE = {
    "gemini": ("https://generativelanguage.googleapis.com/v1beta/openai/chat/completions", "GEMINI_API_KEY"),
    "openai": ("https://api.openai.com/v1/chat/completions", "OPENAI_API_KEY"),
    "groq": ("https://api.groq.com/openai/v1/chat/completions", "GROQ_API_KEY"),
    "openrouter": ("https://openrouter.ai/api/v1/chat/completions", "OPENROUTER_API_KEY"),
    "ollama": ("http://localhost:11434/v1/chat/completions", None),
}
ANTHROPIC_URL = "https://api.anthropic.com/v1/messages"
RETRY_STATUS = {429, 500, 502, 503, 504}


class LLMError(RuntimeError):
    pass


def load_dotenv(path=ROOT / ".env"):
    """Read KEY=VALUE lines from .env into os.environ (never overrides what is already set)."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


load_dotenv()


def available(spec):
    """True if this model spec can be called (key present, or a keyless/offline provider)."""
    provider = spec.split(":", 1)[0]
    if os.environ.get("GAUNTLET_OFFLINE") == "1" or provider == "offline":
        return provider == "offline"
    if provider == "anthropic":
        return bool(os.environ.get("ANTHROPIC_API_KEY"))
    if provider in OPENAI_COMPATIBLE:
        key = OPENAI_COMPATIBLE[provider][1]
        return key is None or bool(os.environ.get(key))
    return False


def clean_output(text):
    """Strip reasoning blocks and code fences some models wrap around their answer."""
    text = re.sub(r"<(thought|think|thinking)>.*?</\1>", "", text or "", flags=re.S | re.I)
    text = re.sub(r"^.*?</(thought|think|thinking)>", "", text, flags=re.S | re.I)  # unclosed opener
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.I)
    return text.strip()


def extract_json(text):
    """The first JSON object in a model reply, or None."""
    text = clean_output(text)
    try:
        val = json.loads(text)
        return val if isinstance(val, dict) else None
    except ValueError:
        pass
    depth, start = 0, None
    for i, ch in enumerate(text):
        if ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}" and depth:
            depth -= 1
            if depth == 0:
                try:
                    val = json.loads(text[start:i + 1])
                    if isinstance(val, dict):
                        return val
                except ValueError:
                    start = None
    return None


def daily_quota(text):
    """True for a provider error that says a per-day quota is used up (Gemini: PerDay; Groq: 'per day')."""
    return "PerDay" in text or "per day" in text.lower()


class TokenBudget:
    """Client-side tokens-per-minute limiter, one window per model. Waits before a call instead of tripping
    the provider's per-minute limit when many workers share a model (Groq free tier: 8,000 TPM per model)."""

    def __init__(self, limit):
        self.limit, self.used, self.cond = limit, {}, threading.Condition()

    def reserve(self, spec, estimate):
        with self.cond:
            while True:
                now = time.time()
                window = self.used.setdefault(spec, [])
                window[:] = [w for w in window if now - w[0] < 60]
                if not window or sum(w[1] for w in window) + estimate <= self.limit:
                    entry = [now, estimate]
                    window.append(entry)
                    return entry
                self.cond.wait(timeout=max(0.2, 60 - (now - window[0][0])))

    def settle(self, entry, actual):
        with self.cond:
            entry[1] = actual
            self.cond.notify_all()


def _tpm_limit(spec):
    if spec.startswith("groq:"):
        return int(os.environ.get("GROQ_TPM", "7000"))   # stay under the 8,000 free-tier limit
    return None


def daily_token_limit(spec):
    """Tokens per rolling 24 h for a model, or None if we do not track one (Groq free tier: 200,000/model)."""
    if spec.startswith("groq:"):
        return int(os.environ.get("GROQ_TPD", "200000"))
    return None


def tokens_used_24h(log_path=None, now=None):
    """Tokens each model spent in the last 24 h, from our own call log (cache hits are not logged)."""
    path, now, used = Path(log_path or ROOT / "results" / "llm_calls.jsonl"), now or time.time(), {}
    if not path.exists():
        return used
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if now - d.get("t", 0) < 86400 and "prompt_tokens" in d:
                used[d["spec"]] = used.get(d["spec"], 0) + d["prompt_tokens"] + d.get("completion_tokens", 0)
    return used


class Client:
    """One shared client. Every call is cached by (model, messages, temperature, seed)."""

    def __init__(self, cache_dir=None, log_path=None, timeout=40, retries=5):
        self.cache_dir = Path(cache_dir or os.environ.get("GAUNTLET_CACHE", ROOT / ".cache" / "llm"))
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.log_path = Path(log_path or ROOT / "results" / "llm_calls.jsonl")
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self.timeout, self.retries = timeout, retries
        self._lock = threading.Lock()
        self.stats = {"calls": 0, "cache_hits": 0, "errors": 0, "prompt_tokens": 0, "completion_tokens": 0}
        self.exhausted = {}   # spec -> reason, for models whose daily quota is used up (no point retrying today)
        self.budgets = {}     # TPM limit -> TokenBudget

    # ------------------------------------------------------------ public
    def chat(self, spec, messages, temperature=0.7, seed=0, max_tokens=400, fallbacks=()):
        """Text reply from the first spec in [spec, *fallbacks] that answers. Raises LLMError if none do."""
        errors = []
        for s in (spec, *fallbacks):
            if not available(s):
                errors.append(f"{s}: unavailable")
                continue
            if s in self.exhausted:
                errors.append(f"{s}: daily quota used up")
                continue
            try:
                return self._cached(s, messages, temperature, seed, max_tokens)
            except LLMError as e:
                errors.append(f"{s}: {e}")
        raise LLMError("; ".join(errors) or "no model")

    def chat_json(self, spec, messages, temperature=0.7, seed=0, max_tokens=400, fallbacks=()):
        """Parsed JSON object from the model, retrying once with a reminder if the reply is not JSON."""
        reply = self.chat(spec, messages, temperature, seed, max_tokens, fallbacks)
        obj = extract_json(reply)
        if obj is None:
            nudge = messages + [{"role": "assistant", "content": reply[:1500]},
                                {"role": "user", "content": "Reply again with ONLY the JSON object, nothing else."}]
            obj = extract_json(self.chat(spec, nudge, temperature, seed + 1, max_tokens, fallbacks))
        if obj is None:
            raise LLMError("model did not return JSON")
        return obj

    # ------------------------------------------------------------ internals
    def _key(self, spec, messages, temperature, seed, max_tokens):
        blob = json.dumps([spec, messages, temperature, seed, max_tokens], sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()

    def _cached(self, spec, messages, temperature, seed, max_tokens):
        key = self._key(spec, messages, temperature, seed, max_tokens)
        path = self.cache_dir / f"{key[:24]}.json"   # short names: Windows paths max out at 260 chars
        if path.exists():
            try:
                with self._lock:
                    self.stats["cache_hits"] += 1
                return json.loads(path.read_text(encoding="utf-8"))["text"]
            except (ValueError, KeyError, OSError):
                pass
        limit, entry = _tpm_limit(spec), None
        if limit:
            budget = self.budgets.setdefault(limit, TokenBudget(limit))
            estimate = int(len(json.dumps(messages, ensure_ascii=False)) / 3.2) + max_tokens
            entry = budget.reserve(spec, min(estimate, limit))
        t0 = time.perf_counter()
        try:
            text, usage = self._call(spec, messages, temperature, seed, max_tokens)
            if entry:
                budget.settle(entry, usage.get("prompt_tokens", 0) + usage.get("completion_tokens", 0) or entry[1])
        except LLMError as e:
            msg = str(e)
            short = msg[msg.find("Quota exceeded"):][:300] if "Quota exceeded" in msg else msg[:300]
            with self._lock:
                if daily_quota(msg):
                    self.exhausted.setdefault(spec, short)
                with open(self.log_path, "a", encoding="utf-8") as fh:
                    fh.write(json.dumps({"t": time.time(), "spec": spec, "latency_s": round(time.perf_counter() - t0, 3),
                                         "error": short}) + "\n")
            raise
        dt = time.perf_counter() - t0
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(f".{threading.get_ident() % 10000}.t")
        tmp.write_text(json.dumps({"spec": spec, "text": text, "usage": usage}, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)
        with self._lock:
            self.stats["calls"] += 1
            self.stats["prompt_tokens"] += usage.get("prompt_tokens", 0)
            self.stats["completion_tokens"] += usage.get("completion_tokens", 0)
            with open(self.log_path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps({"t": time.time(), "spec": spec, "latency_s": round(dt, 3), **usage}) + "\n")
        return text

    def _call(self, spec, messages, temperature, seed, max_tokens):
        provider, model = spec.split(":", 1)
        if provider == "anthropic":
            system = "\n\n".join(m["content"] for m in messages if m["role"] == "system")
            body = {"model": model, "max_tokens": max_tokens, "temperature": temperature,
                    "messages": [m for m in messages if m["role"] != "system"]}
            if system:
                body["system"] = system
            headers = {"x-api-key": os.environ["ANTHROPIC_API_KEY"], "anthropic-version": "2023-06-01"}
            data = self._post(ANTHROPIC_URL, body, headers)
            text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
            u = data.get("usage", {})
            return clean_output(text), {"prompt_tokens": u.get("input_tokens", 0),
                                        "completion_tokens": u.get("output_tokens", 0)}
        url, key_env = OPENAI_COMPATIBLE[provider]
        body = {"model": model, "messages": messages, "temperature": temperature}
        if provider != "gemini":
            body["seed"] = seed
            body["max_tokens"] = max_tokens
        if provider == "groq" and "gpt-oss" in model:   # hidden reasoning counts against the token budget
            body["reasoning_effort"] = "low"
            body["max_tokens"] = max(max_tokens, 1024)
        headers = {"Authorization": f"Bearer {os.environ[key_env]}"} if key_env else {}
        data = self._post(url, body, headers)
        try:
            text = data["choices"][0]["message"].get("content") or ""
        except (KeyError, IndexError, TypeError):
            raise LLMError(f"unexpected reply: {str(data)[:200]}")
        u = data.get("usage") or {}
        return clean_output(text), {"prompt_tokens": u.get("prompt_tokens", 0),
                                    "completion_tokens": u.get("completion_tokens", 0)}

    def _post(self, url, body, headers):
        payload = json.dumps(body).encode("utf-8")
        last = None
        attempt, rate_waits = 0, 0
        while attempt <= self.retries:
            req = urllib.request.Request(url, data=payload, method="POST",
                                         headers={"Content-Type": "application/json",
                                                  "User-Agent": "buyer-gauntlet/1.0", **headers})
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    return json.loads(resp.read().decode("utf-8"))
            except urllib.error.HTTPError as e:
                detail = " ".join(e.read().decode("utf-8", "replace").split())[:2000]
                last = f"HTTP {e.code}: {detail}"
                if e.code not in RETRY_STATUS or daily_quota(detail):   # a used-up daily quota will not recover today
                    break
                if e.code == 429 and rate_waits < 12:   # per-minute limit: wait as long as asked, without using up retries
                    rate_waits += 1
                    m = re.search(r"try again in ([\d.]+)(ms|s)", detail)
                    header = e.headers.get("retry-after") if e.headers else None
                    wait = header or (float(m[1]) / (1000 if m[2] == "ms" else 1) if m else 5 * rate_waits)
                    try:
                        time.sleep(min(65.0, float(wait)) + 0.5 + random.random())
                        continue
                    except ValueError:
                        pass
            except (urllib.error.URLError, TimeoutError, ConnectionError, ValueError) as e:
                last = f"{type(e).__name__}: {e}"
            if attempt < self.retries:
                time.sleep(min(20, 1.5 * 2 ** attempt) + random.random())
            attempt += 1
        with self._lock:
            self.stats["errors"] += 1
        raise LLMError(last or "request failed")


_CLIENT = None
_CLIENT_LOCK = threading.Lock()


def client():
    global _CLIENT
    with _CLIENT_LOCK:
        if _CLIENT is None:
            _CLIENT = Client()
        return _CLIENT
