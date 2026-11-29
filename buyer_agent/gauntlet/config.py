"""Which models play which role. Override any of these in .env or the environment.

Defaults follow the keys you have. With GROQ_API_KEY: openai/gpt-oss-120b, openai/gpt-oss-20b and
qwen/qwen3.8-27b (checked 25 Nov 2026: each answers in under 1 s; free tier per model 1,000 requests/day,
8,000 tokens/minute and 200,000 tokens/day, the cap that binds first: ~250-400 calls per model per day). Otherwise Gemini (GEMINI_API_KEY): gemini-3.5-flash-lite,
gemini-3.1-flash-lite, gemini-flash-lite-latest, gemini-3.5-flash (free tier 500, 500, shared, 20
requests/day). Add other providers as "provider:model" (openai, anthropic, groq, openrouter, ollama).
"""
import os

from . import llm  # noqa: F401  (loads .env)

PROFILES = {
    "groq": {"BUYER_MODELS": "groq:qwen/qwen3.8-27b,groq:openai/gpt-oss-120b,groq:openai/gpt-oss-20b",
             "WRITER_MODEL": "rotate",   # each buyer writes with its own pool model: spreads the daily caps
             "ATTACKER_MODEL": "groq:openai/gpt-oss-120b"},
    "gemini": {"BUYER_MODELS": "gemini:gemini-3.5-flash-lite,gemini:gemini-3.1-flash-lite,"
                               "gemini:gemini-flash-lite-latest,gemini:gemini-3.5-flash",
               "WRITER_MODEL": "gemini:gemini-3.5-flash-lite",
               "ATTACKER_MODEL": "gemini:gemini-3.5-flash"},
}
PROFILE = os.environ.get("GAUNTLET_PROFILE") or ("groq" if os.environ.get("GROQ_API_KEY") else "gemini")
_DEFAULTS = PROFILES[PROFILE]


def _list(name):
    return [s.strip() for s in os.environ.get(name, _DEFAULTS[name]).split(",") if s.strip()]


# Naive buyers rotate through this pool by scenario seed, so one run covers several model families.
BUYER_MODELS = _list("BUYER_MODELS")
# Hybrid buyers only need words: one model, or "rotate" to use each buyer's own pool model.
WRITER_MODEL = os.environ.get("WRITER_MODEL", _DEFAULTS["WRITER_MODEL"])
# The red-team attacker and the adaptive adversary choose attacks; a stronger model.
ATTACKER_MODEL = os.environ.get("ATTACKER_MODEL", _DEFAULTS["ATTACKER_MODEL"])
BUYER_TEMPERATURE = float(os.environ.get("BUYER_TEMPERATURE", "0.7"))


def offline():
    return os.environ.get("GAUNTLET_OFFLINE") == "1" or not any(llm.available(m) for m in BUYER_MODELS)
