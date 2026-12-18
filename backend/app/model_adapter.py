"""Model execution orchestrator: HTTP transport, schema validation, usage tracking, and audit logs.

Provider configuration lives in `backend.app.agents.providers`; redaction & prompt-injection
fencing live in `backend.app.agents.redaction`. Public symbols are re-exported here so
callers keep one stable import surface.

Owner: Member 1 (Artificial Intelligence, Agents & Validators Lead)
"""

import asyncio
import json
import logging
import os
import threading
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import TypeVar
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from pydantic import BaseModel, ValidationError

from backend.app.agents.providers import (
    ALLOWED_CLOUD_HOSTS,
    AgentRole,
    DEFAULT_CODER_MODEL,
    DEFAULT_CODER_NUM_PREDICT,
    DEFAULT_NUM_CTX,
    DEFAULT_OLLAMA_CHAT_URL,
    DEFAULT_PLANNER_MODEL,
    DEFAULT_PLANNER_NUM_PREDICT,
    FREE_CLOUD_PRESETS,
    ModelProviderError,
    OllamaError,
    PreparedModelCall,
    build_chat_messages,
    parse_provider_response,
    prepare_model_call,
    resolve_model_for_role,
    resolve_ollama_chat_url,
    resolve_ollama_options,
    resolve_openai_compatible_config,
    resolve_provider_name,
)
from backend.app.agents.redaction import (
    SENSITIVE_KEY,
    UNTRUSTED_DATA_NOTICE,
    audit_json,
    fence_untrusted_observations,
    format_audit_response,
    redact_log,
)
from backend.app.schemas.model_usage import ModelUsage


logger = logging.getLogger("uvicorn.error")
ResponseModel = TypeVar("ResponseModel", bound=BaseModel)
DEFAULT_WATCH_LOG_PATH = Path(__file__).resolve().parents[2] / "storage" / "ai_activity.log"
_WATCH_LOG_LOCK = threading.Lock()
_WATCH_CALL_COUNTER = 0


class ModelOutputError(Exception):
    pass


def _send(url: str, payload: dict, headers: dict[str, str] | None = None) -> tuple[int, str]:
    # Explicit User-Agent: Cloudflare-fronted providers (e.g. Groq) reject urllib's default
    # "Python-urllib/3.x" agent with HTTP 403 (error code 1010) before auth is even checked.
    request_headers = {
        "Content-Type": "application/json",
        "User-Agent": "web-testing-assistant/1.0",
        **(headers or {}),
    }
    request = Request(
        url,
        data=json.dumps(payload).encode(),
        method="POST",
        headers=request_headers,
    )
    try:
        with urlopen(request, timeout=180) as response:
            return response.status, response.read().decode("utf-8", errors="replace")
    except HTTPError as error:
        return error.code, error.read().decode("utf-8", errors="replace")
    except (URLError, TimeoutError) as error:
        raise ModelProviderError(
            "Model server could not respond. Check your local Ollama server or free-tier API connectivity."
        ) from error


def _resolve_watch_log_path() -> Path | None:
    configured = (os.getenv("AI_WATCH_LOG_PATH") or "").strip()
    if configured.lower() in ("off", "none", "false", "0"):
        return None
    if configured:
        return Path(configured)
    if os.getenv("PYTEST_CURRENT_TEST"):
        return None
    return DEFAULT_WATCH_LOG_PATH


def _pretty_text_or_json(text: str) -> str:
    stripped = text.strip()
    if stripped.startswith(("{", "[")):
        try:
            return audit_json(json.loads(stripped))
        except ValueError:
            pass
    return redact_log(text)


def _extract_response_sections(raw_response: str | None) -> tuple[str | None, str, int | None]:
    """Split a raw provider JSON body into `(reasoning_text, output_text, reasoning_tokens)`."""
    if not raw_response:
        return None, "(no response received)", None
    try:
        envelope = json.loads(raw_response)
    except ValueError:
        return None, redact_log(raw_response), None
    if not isinstance(envelope, dict):
        return None, format_audit_response(raw_response), None

    reasoning: str | None = None
    content: str = ""
    reasoning_tokens: int | None = None

    usage_block = envelope.get("usage")
    if isinstance(usage_block, dict):
        details = usage_block.get("completion_tokens_details")
        if isinstance(details, dict) and isinstance(details.get("reasoning_tokens"), int):
            reasoning_tokens = details["reasoning_tokens"]

    choices = envelope.get("choices")
    if isinstance(choices, list) and choices and isinstance(choices[0], dict):
        msg = choices[0].get("message")
        if isinstance(msg, dict):
            if isinstance(msg.get("reasoning_content"), str) and msg["reasoning_content"].strip():
                reasoning = redact_log(msg["reasoning_content"].strip())
            if isinstance(msg.get("content"), str):
                content = msg["content"]
    else:
        msg = envelope.get("message")
        if isinstance(msg, dict):
            if isinstance(msg.get("thinking"), str) and msg["thinking"].strip():
                reasoning = redact_log(msg["thinking"].strip())
            if isinstance(msg.get("content"), str):
                content = msg["content"]
        elif isinstance(envelope.get("response"), str):
            content = envelope["response"]

    formatted_output = _pretty_text_or_json(content) if content.strip() else "(empty output)"
    return reasoning, formatted_output, reasoning_tokens


def _log_audit(
    *,
    purpose: str,
    agent_role: AgentRole,
    system: str,
    prepared: PreparedModelCall,
    raw_response: str | None,
    usage: ModelUsage | None,
    elapsed_ms: float,
    errors: list[str],
) -> None:
    global _WATCH_CALL_COUNTER
    target = urlsplit(prepared.url)
    logged_messages = [entry for entry in prepared.chat_messages if entry["role"] != "system"]
    reasoning, formatted_output, reasoning_tokens = _extract_response_sections(raw_response)
    status_label = "ERROR" if errors else "OK"
    watch_path = _resolve_watch_log_path()

    # Keep the uvicorn terminal concise (1 summary line) instead of flooding it with raw JSON.
    logger.info(
        "[AI] %s (%s) | %s / %s | %s | tokens=%s (in=%s, out=%s%s) | %.1fs%s",
        purpose,
        agent_role,
        prepared.provider_label,
        prepared.model,
        status_label,
        usage.total_tokens if usage else "n/a",
        usage.prompt_tokens if usage else "n/a",
        usage.completion_tokens if usage else "n/a",
        f", reasoning={reasoning_tokens}" if reasoning_tokens is not None else "",
        elapsed_ms / 1000.0,
        f" | log: {watch_path}" if watch_path else "",
    )

    if watch_path is None:
        return

    config_dump = audit_json({
        **{key: val for key, val in prepared.payload.items() if key != "messages"},
        "endpoint": target.path,
        "timeout_seconds": 180,
    })
    turns = []
    for idx, entry in enumerate(logged_messages, start=1):
        role_title = str(entry.get("role", "user")).upper()
        turns.append(f"--- Turn {idx} ({role_title}) ---\n{_pretty_text_or_json(str(entry.get('content', '')))}")

    with _WATCH_LOG_LOCK:
        _WATCH_CALL_COUNTER += 1
        call_no = _WATCH_CALL_COUNTER
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        sections = [
            "",
            "=" * 88,
            f"[{timestamp}]  CALL #{call_no} | {purpose} (role={agent_role}) | STATUS: {status_label}",
            f"Provider: {prepared.provider_label}  |  Model: {prepared.model}  |  Time: {elapsed_ms / 1000.0:.2f}s",
            (
                f"Tokens:   prompt={usage.prompt_tokens if usage else 'n/a'}  |  "
                f"completion={usage.completion_tokens if usage else 'n/a'}"
                f"{f' (reasoning={reasoning_tokens})' if reasoning_tokens is not None else ''}  |  "
                f"total={usage.total_tokens if usage else 'n/a'}"
            ),
            "=" * 88,
            "",
            "[1. REQUEST CONFIGURATION]",
            config_dump,
            "",
            "[2. SYSTEM PROMPT (INSTRUCTIONS GIVEN TO THE LLM)]",
            redact_log(system),
            "",
            "[3. INPUT SENT TO THE LLM (WHAT WE GAVE IT)]",
            "\n\n".join(turns) if turns else "(none)",
        ]
        if reasoning:
            sections.extend([
                "",
                "[4. LLM INTERNAL REASONING / THINKING]",
                reasoning,
            ])
        sections.extend([
            "",
            "[5. OUTPUT RETURNED BY THE LLM (WHAT IT GAVE US BACK)]",
            formatted_output,
            "",
            "[6. VALIDATION & RESULT]",
            "\n".join(f"  - {redact_log(err)}" for err in errors) if errors else "  PASSED (valid schema & rules)",
            "-" * 88,
            "",
        ])
        try:
            watch_path.parent.mkdir(parents=True, exist_ok=True)
            with watch_path.open("a", encoding="utf-8") as handle:
                handle.write("\n".join(sections))
        except OSError:
            logger.warning("Could not write AI watch log to %s", watch_path)


async def call_model(
    system: str,
    prompt: dict | None,
    schema: type[ResponseModel],
    validate: Callable[[ResponseModel], None],
    save_usage: Callable[[ModelUsage], None],
    *,
    agent_role: AgentRole = "planner",
    purpose: str = "test_cases",
    messages: list[dict[str, str]] | None = None,
    num_predict: int | None = None,
    num_ctx: int | None = None,
    think: bool = False,
) -> tuple[ResponseModel, ModelUsage]:
    prepared = prepare_model_call(
        system=system,
        prompt=prompt,
        schema_dict=schema.model_json_schema(),
        agent_role=agent_role,
        messages=messages,
        num_predict=num_predict,
        num_ctx=num_ctx,
        think=think,
    )
    started = time.perf_counter()
    raw_response: str | None = None
    usage: ModelUsage | None = None
    errors: list[str] = []

    try:
        if prepared.headers:
            status, raw_response = await asyncio.to_thread(_send, prepared.url, prepared.payload, prepared.headers)
        else:
            status, raw_response = await asyncio.to_thread(_send, prepared.url, prepared.payload)

        if status == 429:
            raise ModelProviderError(
                f"Rate limit reached (HTTP 429) on {prepared.provider_label}. "
                "Wait briefly or switch MODEL_PROVIDER=ollama."
            )
        if status != 200:
            raise ModelProviderError(
                f"{prepared.provider_label} returned HTTP {status}. "
                f"Check model {prepared.model!r} and your configuration."
            )

        try:
            parsed = parse_provider_response(raw_response, prepared)
        except ValueError as error:
            raise ModelProviderError(f"{prepared.provider_label} returned an invalid response.") from error

        usage = ModelUsage(
            model=parsed.model,
            provider=prepared.provider_label,
            setup=prepared.setup_label,
            prompt_tokens=parsed.prompt_tokens,
            completion_tokens=parsed.completion_tokens,
            total_tokens=parsed.total_tokens,
            response_time_ms=round((time.perf_counter() - started) * 1000, 1),
        )
        save_usage(usage)

        try:
            result = schema.model_validate_json(parsed.content_text)
            validate(result)
        except ValidationError as error:
            errors = [
                f"{'.'.join(map(str, issue['loc']))}: {issue['msg']}"
                for issue in error.errors(include_input=False, include_url=False)
            ]
            if parsed.truncated:
                env_hint = "MODEL_MAX_TOKENS" if prepared.is_openai_compatible else "OLLAMA_NUM_PREDICT"
                extra = (
                    " (model spent its token budget on internal reasoning before writing JSON)"
                    if not parsed.content_text.strip()
                    else ""
                )
                raise ModelOutputError(
                    f"Model output was truncated at token limit ({prepared.model}, "
                    f"completion_tokens={parsed.completion_tokens}){extra}. "
                    f"Increase {env_hint} or select a more concise model."
                ) from error
            raise ModelOutputError("The model response failed validation. Please try again.") from error
        except ValueError as error:
            raise ModelOutputError(str(error)) from error

        return result, usage
    except (OllamaError, ModelOutputError) as error:
        if not errors:
            errors = [str(error)]
        raise
    finally:
        _log_audit(
            purpose=purpose,
            agent_role=agent_role,
            system=system,
            prepared=prepared,
            raw_response=raw_response,
            usage=usage,
            elapsed_ms=round((time.perf_counter() - started) * 1000, 1),
            errors=errors,
        )


__all__ = [
    "ALLOWED_CLOUD_HOSTS",
    "AgentRole",
    "DEFAULT_CODER_MODEL",
    "DEFAULT_CODER_NUM_PREDICT",
    "DEFAULT_NUM_CTX",
    "DEFAULT_OLLAMA_CHAT_URL",
    "DEFAULT_PLANNER_MODEL",
    "DEFAULT_PLANNER_NUM_PREDICT",
    "FREE_CLOUD_PRESETS",
    "ModelOutputError",
    "ModelProviderError",
    "OllamaError",
    "SENSITIVE_KEY",
    "UNTRUSTED_DATA_NOTICE",
    "audit_json",
    "build_chat_messages",
    "call_model",
    "fence_untrusted_observations",
    "redact_log",
    "resolve_model_for_role",
    "resolve_ollama_chat_url",
    "resolve_ollama_options",
    "resolve_openai_compatible_config",
    "resolve_provider_name",
]
