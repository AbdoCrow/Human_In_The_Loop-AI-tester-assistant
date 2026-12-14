# Model and hardware limits

This page lists the models the assistant supports, the limits built into the code,
the hardware it was tested on, and measured costs. Every limit below comes from
the source file named next to it. To change one, change the code or the
environment variable, then update this page.

## 1. Model providers

The planner and coder each pick a model separately (`backend/app/agents/providers.py`).

| `MODEL_PROVIDER` | Where the model runs | Default planner / coder | Key variable |
|---|---|---|---|
| `ollama` (default) | Local Ollama at `OLLAMA_URL` (default `http://127.0.0.1:11434/api/chat`) | `deepseek-r1:8b` / `qwen3:8b` | — |
| `openai_compatible` | Any local OpenAI-compatible server, or an allowlisted free-tier host, at `MODEL_BASE_URL` | `MODEL_NAME` | `MODEL_API_KEY` (not needed locally) |
| `groq` | Groq free tier | `openai/gpt-oss-120b` | `GROQ_API_KEY` |
| `openrouter` | OpenRouter, free models only (`openrouter/free` or `:free` slugs are enforced) | `openrouter/free` | `OPENROUTER_API_KEY` |
| `gemini` | Google AI Studio free tier | `gemini-2.5-flash` | `GEMINI_API_KEY` |
| `qwen` | Qwen Cloud (Model Studio) | `qwen-plus` / `qwen3-coder-plus` | `DASHSCOPE_API_KEY` |

**Choosing the model.** The first of these that is set wins:
1. `PLANNER_MODEL` or `CODER_MODEL` (per role);
2. `MODEL_NAME`;
3. `TEST_CASE_MODEL` (the Phase 1 variable, still accepted);
4. the provider default from the table.

**Safety rules:**
- A remote URL must use HTTPS on an allowlisted host. URLs with embedded
  credentials are refused.
- Keys are read only from the environment and never stored. They are redacted
  from logs (`agents/redaction.py`). Member 2's planned execution sandbox also
  strips them from the worker's environment.

## 2. Limits built into the code

| Limit | Value | Where |
|---|---|---|
| Model context window (Ollama `num_ctx`) | 16,384 tokens by default; `OLLAMA_NUM_CTX` can set it, minimum 2,048 | `providers.py` |
| Output budget (`num_predict` / `max_tokens`) | Planner 6,144, coder 4,096; `OLLAMA_NUM_PREDICT` overrides both, minimum 256 | `providers.py` |
| Truncated output | `done_reason`/`finish_reason == "length"` is detected and reported as an error (502), never parsed as partial JSON | `model_adapter.py` |
| Model HTTP timeout | 180 s per call | `model_adapter.py` |
| Coder attempts per request | 3 (1 + `MAX_CODER_RETRIES = 2` repair turns), each recorded in `/usage` | `agents/code_graph.py` |
| Agent tool calls per turn | 3 (`MAX_TOOL_HOPS`), from a read-only allowlist per role | `agents/tools.py` |
| Test cases per plan | 1–8 cases, each with up to 12 steps and 20 elements | `schemas/workflow.py` |
| Evidence summary | 12 observed facts, 12 confirmed rules, 8 assumptions | `schemas/workflow.py` |
| Testing goal | 2,000 characters; up to 200 selected elements | `schemas/goals.py` |
| Revision feedback | 4,000 characters | `schemas/artifacts.py` |
| Failure context sent back to the coder | Last 4,000 characters of each traceback and 2,000 of stderr; no screenshots | `routes/code.py` |
| Isolated execution timeout | 90 s per run (planned default; Member 2's worker) | `runner/executor.py` |
| Diff context | 0–500 lines (`?context=`), or the whole file (`?full=true`) | `routes/versions.py` |

## 3. Hardware

**Tested development machine (Member 3):**

| Part | Spec |
|---|---|
| CPU | AMD Ryzen 9 9955HX, 16 cores / 32 threads |
| RAM | 32 GB |
| GPU | NVIDIA GeForce RTX 5070 Ti Laptop, 12 GB VRAM |
| OS | Windows 11 |
| Runtimes | Python 3.14 (project `.venv`), Node.js 22, Ollama 0.30 |

**Rough requirements for local models.** These are Ollama's usual 4-bit
quantizations at the default 16k context:

| Model size | Weights on disk | Comfortable setup | Notes |
|---|---|---|---|
| 3B (e.g. `qwen2.5-coder:3b`) | ~2 GB | 8 GB RAM, CPU only works | Fast, but output quality is weaker; good for clarification questions |
| 8B (`deepseek-r1:8b`, `qwen3:8b`) | ~5 GB | 8 GB VRAM, or 16 GB RAM on CPU | The defaults. `deepseek-r1` spends tokens "thinking", hence the 6,144 planner budget |
| 14B (`qwen3:14b`) | ~9 GB | 12 GB VRAM | Fits fully on the RTX 5070 Ti above |

- **Context costs memory.** A larger `OLLAMA_NUM_CTX` raises memory use (the KV
  cache) beyond the weights. If a model spills from the GPU to the CPU, responses
  slow down by several times.
- **Only one model is loaded at a time by default.** When the planner and coder use
  different models, Ollama swaps them, and the first call after a swap includes
  load time. Using one model for both roles (`MODEL_NAME`) avoids this on smaller
  GPUs.
- **Playwright** needs about 1 GB extra for the visible Chromium used to inspect
  pages, plus one headless Chromium per isolated run.

## 4. Measured costs

These measurements come from Member 1's live end-to-end audit on the demo site
([final_phase2_audit_report.md](../final_phase2_audit_report.md)). The models
there were `qwen4-35b-a3b` through `MODEL_PROVIDER=qwen`, and `qwen2.5-coder:3b`
on local Ollama.

| Step | Total tokens | Model time | Browser time |
|---|---|---|---|
| Planner: clarification question | 3,200 | 6.7 s | — |
| Planner: approved cases with evidence summary | 4,192 | 11.3 s | — |
| Coder: generate (attempt 1 rejected by the validator, attempt 2 passed) | 5,345 + 5,983 | 13.6 s + 8.6 s | 4.5 s for 2 tests |
| Coder: revise | 4,250 | 9.5 s | 4.2 s |
| Rescan clarification (cloud / local 3B) | 1,353 / 809 | 4.6 s / 7.1 s | ~1.0 s |
| Coder: repair v1 → v2 | 5,182 | 11.9 s | 5.1 s |

**What this means in practice:**
- One full generate → approve → run cycle takes about **20–30 s of model time** and
  **about 5 s of browser time**.
- A validator rejection costs one more full coder call. This is why the attempt cap
  exists.
- Each coder call is roughly 3–4.5k prompt tokens, comfortably inside the default
  16k context.

To record your own numbers, use `GET /sessions/{id}/usage`. `summary_by_agent_role`
gives model latency and tokens per role. `execution` gives browser timing; the two
are kept apart.

## 5. Free-tier rate limits

Free tiers limit requests per minute and per day, and the providers change these
limits often. Check each provider's dashboard before a demo. Things to know:

- Each assistant action makes **1 planner call**, or **1–3 coder calls**.
  A demo session uses roughly 10–20 calls in total.
- A rate-limit response surfaces as a model error, **503**. The tester can retry,
  and nothing is saved half-done.
- Free tiers may log prompts. Inspected page content is sent to the provider, so use
  local Ollama for sites that must not leave the machine.
