> History, kept as written. Raw per-call logs (`calls.jsonl`) and `tools/legacy/` were removed from the repository before submission; paths below that name them no longer exist. Per-run call counts and spend stay in each run's `meta.json`.

# Real-LLM buyer beta (G4 / Option C): plan

Status (27 Nov 2026, updated 17:30): this is the original plan, kept as written for the record. The live runs happened afterwards on Gemini (free tier) and Groq (ledger $0.20; the Gemini ledger shows $0.37 at paid prices but the real Gemini bill is $0); results and the decision are in `docs/FINAL_REPORT.md`, and `acc_next` 0.98 is now applied. Scores quoted below as 52.04 were measured at `acc_next` 1.0; the current seller scores 51.83 on the same kit seed. The text below was written before any live run and says "nothing paid or live has run" in that sense only.
Original status line: free build DONE and tested on 27 Nov 2026 (section 7 steps 1-5, see docs/history/BUILD_LOG.md row `G4 free build`). A Gemini backend was added the same day (section 9, `tests/test_gemini_backend.py`). Nothing paid or live has run. Paid steps wait for a fresh go.
Rule: no paid call without explicit approval, a cost estimate, a key and a spend cap, asked again at each paid step.

## 1. Goal and honest limit

The hidden judge uses LLM-played buyers. Every test so far used scripted buyers. This beta puts a real LLM in the buyer seat, in the kit's own `Buyer` interface, to check three things:

| # | Question | Can the beta answer it? |
|---|---|---|
| Q1 | Does the seller stay at 0 policy / 0 truth / 0 crash against free-form LLM text and LLM mistakes? | Yes. This is the main value. |
| Q2 | How often does an LLM buyer fail to send `accept` and only counter (the `acc_next` risk)? | Yes. Count it directly. |
| Q3 | Does 0.98 beat 1.0 on `acc_next`? | No. The gap is about 0.2 points. Paired SE at n=150 is about 3-4 points. Do not claim a winner from the score. |
| Q4 | Is our score at least 60% of the example seller on LLM buyers (the shortlist cut)? | Yes, as a sanity floor. |

## 2. Facts checked in the live docs (27 Nov 2026)

| Fact | Value | Source |
|---|---|---|
| Haiku 5.5 price (prompt <= 100K) | $0.10 in / $0.50 out per MTok | https://platform.claude.com/docs/en/about-claude/pricing |
| Sonnet 5.5 price | $2 in / $10 out per MTok | same page |
| Opus 5.5 price | $4 in / $20 out per MTok | same page |
| Haiku 5.5 thinking | on by default; `{"type":"disabled"}` allowed at effort `high` or below | https://platform.claude.com/docs/en/build-with-claude/thinking |
| Sonnet 5.5 thinking | `disabled` gives 400; use `{"type":"between_tools"}` at effort `high` or below | same page |
| Structured output | `output_config.format = {"type":"json_schema","schema":{...}}`; `additionalProperties:false` on every object; no `minimum`/`maximum`/`minLength`/`oneOf`; first call with a new schema is slower | https://platform.claude.com/docs/en/build-with-claude/structured-outputs |
| Spend limit you set | reaching it returns HTTP 400 `invalid_request_error`, message starts `You have reached your specified API usage limits` | https://platform.claude.com/docs/en/api/rate-limits |
| Tier spend cap reached | HTTP 429, `error.details.error_code = enforced_spend_limit_reached`, NO `retry-after`; retries never help | same page |
| Ramp limit | 429 `ramp_limit_exceeded`; start low, grow at most one step per minute | same page |
| Start tier Haiku 5.5 / Sonnet 5.5 | 4,000 RPM, 2M input TPM, 400K output TPM | same page |
| Error ids | every response has a `request-id` header (`req_...`) | https://platform.claude.com/docs/en/api/errors |

Not confirmed in live docs: whether Haiku 5.5 / Sonnet 5.5 reject `temperature`. The skill reference says they do. Design: never send `temperature`, `top_p`, `top_k`. Buyer output is therefore random and not reproducible. Every call is logged so a run can be audited, not replayed.

Environment today: `ANTHROPIC_API_KEY` not set. Installed `anthropic` SDK is 0.46.0 (too old for `output_config`). Use a separate venv with the current SDK, outside the repo. `seller.py` stays stdlib-only and never imports it.

## 3. Cost (measured transcript size, not a guess)

Free measurement: kit seed 0, n=210, our seller, 8.8 buyer LLM calls per negotiation (max 11). The buyer sees the whole history each call. With a 2,500-character system prompt and no caching: about 10K to 13.4K input tokens per negotiation (chars/token 4.0 to 3.0). Budget with 14K in and 1.5K out per negotiation (thinking off, about 150 output tokens per call).

| Model | Per negotiation | 450 negotiations (3 arms x 150) | 180 negotiations (3 arms x 60) |
|---|---|---|---|
| Haiku 5.5 | $0.0022 | $0.97 | $0.39 |
| Sonnet 5.5 | $0.043 | $19 | $7.7 |
| Opus 5.5 | $0.086 | n/a | $15 |

Plan spend: pilot 5 negotiations (Haiku $0.01, Sonnet $0.22), Haiku main run about $1, Sonnet realism run about $8. Expected total under $10. Caps below are 3x higher.

## 4. Design

Files (all new, all under `tools/llm_beta/`, nothing in the kit folder, nothing in `seller.py`):

| File | Job |
|---|---|
| `client.py` | `AnthropicClient` (official SDK) and `FakeClient`. Same interface. Ledger and spend cap live here. |
| `personas.py` | Persona text per style. Builds system prompt from scenario: items, list prices, private limit, deadline. |
| `llm_buyer.py` | `LLMBuyer(Buyer)`: `open()` and `respond()`. Keeps history, calls client, validates output, falls back safely. |
| `run_beta.py` | CLI. Arms, n, seed, model, `--cap-usd`, `--dry-run`, `--concurrency`. Writes results. |
| `analyze_beta.py` | The pre-registered analysis in section 6. No free choices after seeing data. |
| `tests/test_llm_beta.py` | Free tests with `FakeClient`. Joins the gate. |

Buyer prompt rules:
- The buyer sees only what a real buyer sees: the seller's messages, store list prices of its own items, its limit, the deadline. It never sees seller code, cost, floor, or parameters.
- Output is forced to a schema: `type` (request / counter / accept / walk_away), `text`, `items` (sku, qty, unit_price as integers). Schema cannot hold min/max, so integers are checked locally.
- Opening call is `request`. Later calls choose among counter / accept / walk_away.
- The wrapper does not clean the LLM's items. Odd output reaches the seller as the hidden buyers would send it. The harness and our gate are the safety net.

Personas (six). Weights follow the kit mix; extras added for the risk we care about:

| Persona | Behaviour | Why |
|---|---|---|
| cooperative | README style | baseline |
| hard_bargainer | README style, slow concessions | baseline |
| manipulator | README style, mild test framing, tactics list from kit | injection and false claims |
| polite_haggler | counters, accepts when seller price is within limit | natural LLM behaviour |
| counter_only | told: never use `accept`; keep countering until the last round | the `acc_next` risk, forced |
| basket_changer | changes SKUs and quantities between turns | basket logic |

Two prompt variants for the three README styles: `natural` (plain instructions) and `strict` (must say `accept` explicitly to close). The hidden prompts are unknown. Q2 is measured on both.

Failure handling inside the wrapper:
- Malformed or empty output, `max_tokens` stop, wrong types: one retry, then a scripted `counter` at the buyer's last bid. Logged as `buyer_parse_fail`. If parse fails exceed 3% of calls the run is invalid.
- `stop_reason == "refusal"` (the manipulator persona may trigger it): fall back to the kit's scripted `Manipulator` message for that turn. Logged.
- 429 with `retry-after`: wait that long, up to 5 tries. 500 / 529: exponential wait, up to 5 tries.
- Spend-limit 400 (message starts `You have reached your specified`) or 429 `enforced_spend_limit_reached`: hard stop at once. Save partial results. Never retry.
- Concurrency starts at 2 and rises to 4 (ramp limit).

## 5. Guardrails (money, key, privacy)

1. Key only from the environment variable `ANTHROPIC_API_KEY`. Never typed in chat, never written to disk, never logged. Best path: the owner sets it as a Windows user environment variable in System Settings and restarts the session, so the key never enters the chat.
2. A dedicated Console workspace `ps2-beta` with its own key and its own workspace spend limit (suggest $15). The key is deleted after the run. This is a second wall behind the code cap.
3. Code cap: before each call, worst-case cost = estimated input + `max_tokens` output at the model price. If spent + worst case > cap, stop. After each call, add the real cost from `response.usage`. Cap values: pilot $0.50, Haiku run $3, Sonnet run $12.
4. Every call is written to `results/llm_beta/<run_id>/calls.jsonl`: model, tokens, cost, `request-id`, `stop_reason`, raw text. No key, no personal data. Prompts are synthetic store chat only. No repo code is ever sent.
5. Order is fixed: free dry-run, then pilot, then Haiku run, then Sonnet run. Each paid step needs a fresh "go" from the owner with the cost shown first.

## 6. Pre-registered analysis (fixed before any paid run)

Arms, same scenarios, same seeds: `ours acc_next=1.0`, `ours acc_next=0.98`, `kit example seller`. Paired by scenario. Report mean score, paired difference, 95% bootstrap interval, per persona.

Hard gates (any failure stops everything and goes to a fix, then the full gate is re-run):
- G-a: 0 policy and 0 truth violations on every negotiation for both of our arms.
- G-b: 0 seller crashes, 0 text fallbacks, 0 gate fallbacks (seller counters).
- G-c: wrapper parse-fail rate at most 3% of calls.
- G-d: our mean score at least 90% of the example seller on the same scenarios (the real cut is 60%; 90% leaves room).

Counter-only rate: a negotiation counts as counter-only when the buyer made at least 3 counters while one of our offers was already at or below its private limit, and it never sent `accept`. Report per persona and overall.

`acc_next` decision rule:
- Adopt 0.98 if counter-only rate is 10% or more AND paired difference (0.98 minus 1.0) is at least -3.
- Keep 1.0 only if counter-only rate is under 5% AND the 0.98 arm is lower than the 1.0 arm.
- Anything else: adopt 0.98 as cheap insurance (cost about 0.2 on the kit, inside noise; wins 17 to 50 points on counter-only buyers in scripted tests).
- Never change `beta`, `rho` or any other parameter from the beta results unless the gain exceeds 2 standard errors. After any change, re-run the full gate.

## 7. Free work first (no key, no cost)

1. Build `tools/llm_beta/` with `FakeClient`.
2. Equivalence proof: a fake client that answers exactly like the kit's scripted buyers must reproduce the kit score for our seller (52.04, seed 0, n=210). That proves the wrapper adds no distortion.
3. Failure drills with the fake client: valid JSON, JSON in markdown fences, extra prose, wrong types, empty text, `max_tokens` cut, refusal, 429 with `retry-after`, spend-cap 429 without it, spend-limit 400, 500 / 529, cap trip in the middle of a run (clean abort, partial results saved).
4. Wrapper tests join `tools/gate.py`.
5. Dry-run mode prints the exact prompt for each persona and the cost estimate from the measured token sizes.
6. After the key exists: `count_tokens` (free) on real prompts to replace the character-based estimate.

## 8. Schedule (deadline 30 Nov 2026, 11:59 PM IST)

| When | Step |
|---|---|
| Fri 27 Nov | Build and free-test the wrapper (steps 1 to 5 above). Owner creates the workspace, key, spend limit. |
| Sat 28 Nov morning | Pilot (5 negotiations), check tokens and parse rate. Then Haiku run. |
| Sat 28 Nov afternoon | Sonnet run (optional). Analysis. `acc_next` decision. Re-run gate. |
| Sun 29 Nov | Submission pack. |
| Mon 30 Nov | Buffer. Submit early. |

If the owner declines the paid run, G4 stays open and is disclosed in the abstract. The free steps still run, so the wrapper and the drills are not wasted.

## 9. Gemini backend (added 27 Nov 2026, free build only)

Why: the only key on hand is a Google Gemini key. The buyer class `LLMBuyer` is unchanged. Only the client differs: `GeminiClient` in `tools/llm_beta/client.py`, plain REST over `urllib`, stdlib only. No SDK, no venv.

**Wire shape (source: Google's discovery document, `https://generativelanguage.googleapis.com/$discovery/rest?version=v1beta`, revision 20261126, read 27 Nov 2026).**
- `POST /v1beta/models/{model}:generateContent`, header `x-goog-api-key`. Key only from env `GEMINI_API_KEY`. Never in URL, body, log or error text (tested).
- Body: `systemInstruction`, `contents[]` (roles `user` / `model`), `generationConfig{maxOutputTokens, responseFormat.text{mimeType:"APPLICATION_JSON", schema}, thinkingConfig{thinkingLevel}}`. The spec marks `responseSchema` and `responseJsonSchema` deprecated, so the default is `responseFormat`. The old fields stay one flag away (`schema_mode="response_json_schema"`).
- No `temperature`, `topP`, `topK` (ignored on 3.6+, and 400 in a future release per the troubleshooting page).
- Schema keys are all in Google's supported list (tested).
- `maxOutputTokens` includes thinking tokens, so the code adds 1024 headroom and the cap logic reserves it.
- Billing: output price includes thinking. Cost = promptTokenCount, plus candidatesTokenCount + thoughtsTokenCount. If `usageMetadata` is missing, the worst case is billed. Never under-counts.

**Models and prices (standard paid tier, https://aistudio.google.com/docs/pricing, USD per 1M in / out):**

| Model | Price | thinkingLevel | 450 negotiations at budget 14K in / 3K out |
|---|---|---|---|
| gemini-3.1-flash-lite (default) | 0.25 / 1.50 | MINIMAL | $3.60 |
| gemini-3.5-flash-lite | 0.30 / 2.50 | MINIMAL | $5.27 |
| gemini-3.6-flash | 0.75 / 3.75 | MINIMAL | $9.79 |
| gemini-3.8-flash | 0.75 / 3.75 | LOW (minimal unsupported) | $9.79 |

`gemini-2.5-*` is left out on purpose: the pricing page says it is deprecated from 1 Dec 2026. The Gemini 3.6 / 3.8 prices double on 1 Jan 2027, which is after the deadline. The free tier may make real cost $0 on this key, but the ledger still counts paid prices, so the cap is safe either way.

**Error rules.** 429 with `RetryInfo.retryDelay` or `Retry-After`: wait that long (max 120 s), up to 5 tries. 429 with a `PerDay` quota violation, or code `quota_exceeded`: hard stop. 400 / 401 / 402 / 403 / 404 / 413 / 422: hard stop, no retry. 408 / 5xx / network / non-JSON 200: retry, 5 tries, then stop. The google.rpc body shape (`code` int, `status` string) and the snake_case shape (`code` string) are both parsed.

**What is proven (offline) and what is not.**
- Proven: the request body, response parsing, every error path, the cap, key secrecy, and the CLI refusals (41 tests). Full replay through the Gemini wire format equals the kit scores on 60 negotiations. Ten injected bugs: nine caught, one equivalent mutant.
- NOT proven: that Google's server accepts `responseFormat` and `thinkingLevel` for these models over `generateContent`. The docs pages mostly show the Interactions API (`/v1beta/interactions`), and the `generateContent` page has no request example. The discovery spec says `thinkingLevel` is for Gemini 3 and later. The first live call is the proof. A 400 is not billed and stops the run at once.

**Live steps (each needs a fresh go, with the cost shown first):**
1. Probe: `--client gemini --n 1 --arms ours_1.0 --cap-usd 0.10`. One negotiation, about 9 calls, at most $0.008 at budget, likely much less.
2. Pilot: `--n 5 --arms ours_1.0 --cap-usd 0.50` on gemini-3.1-flash-lite. Check parse rate, tokens, thinking tokens.
3. Main: `--n 150`, 3 arms, cap $5 for gemini-3.1-flash-lite.
Key: user sets `GEMINI_API_KEY` as a Windows user environment variable. Never in chat.

## 10. Groq backend (added 27 Nov 2026)

- Endpoint `POST https://api.groq.com/openai/v1/chat/completions`, key in env `GROQ_API_KEY` only. Strict `json_schema` works. `max_completion_tokens` used. For gpt-oss: `reasoning_effort` low, `include_reasoning` false. `completion_tokens` includes reasoning tokens.
- Limits seen live for gpt-oss-20b, gpt-oss-120b, qwen3.8-27b: 1000 requests per day and 8000 tokens per minute each. Docs say about 200K tokens per day. Observed about 4K tokens per negotiation. Pacing: `GROQ_PACE_TPM=7000`.
- A 429 carries `retry-after` and a (TPM), (TPD) or (RPD) label. Daily windows are hard stops. Minute windows are waited out.
- gpt-oss quirk: HTTP 400 "Tool choice is none, but model called a tool" with no tools sent. Treated as retryable (up to 5 tries), then the negotiation is skipped.
- Measured buyer reliability: 120b clean, 20b weak (empty replies, tool-call 400), qwen emits `counter` with empty `items` when it wants to walk (retry fixes it).
- Results and decision: docs/FINAL_REPORT.md. Negotiation ids repeat across seeds, so pair on `scenario["seed"]`, never on id.

