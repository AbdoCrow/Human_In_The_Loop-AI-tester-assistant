"""Model execution orchestrator: HTTP transport, schema validation, usage tracking, and audit logs.

Provider configuration lives in `backend.app.agents.providers`; redaction & prompt-injection
fencing live in `backend.app.agents.redaction`. Public symbols are re-exported here so
callers keep one stable import surface.

Owner: Member 1 (Artificial Intelligence, Agents & Validators Lead)
"""

import asyncio
import json
import logging
import time
from collections.abc import Callable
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


class ModelOutputError(Exception):
    pass


def _send(url: str, payload: dict, headers: dict[str, str] | None = None) -> tuple[int, str]:
    request_headers = {"Content-Type": "application/json", **(headers or {})}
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
    target = urlsplit(prepared.url)
    logged_messages = [entry for entry in prepared.chat_messages if entry["role"] != "system"]
    usage_dump = (
        usage.model_dump()
        if usage
        else {
            "prompt_tokens": None,
            "completion_tokens": None,
            "total_tokens": None,
            "response_time_ms": elapsed_ms,
        }
    )
    logger.info(
        "\nAI call: %s (role=%s, provider=%s)\nConfiguration:\n%s\nSystem prompt:\n%s\nMessages:\n%s\n"
        "Raw model response (redacted):\n%s\nUsage:\n%s\nValidation errors:\n%s",
        purpose,
        agent_role,
        prepared.provider_label,
        audit_json({
            **{key: val for key, val in prepared.payload.items() if key != "messages"},
            "endpoint": target.path,
            "timeout_seconds": 180,
        }),
        redact_log(system),
        audit_json(logged_messages),
        format_audit_response(raw_response),
        audit_json(usage_dump),
        audit_json(errors),
    )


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
                raise ModelOutputError(
                    f"Model output was truncated at token limit ({prepared.model}, "
                    f"completion_tokens={parsed.completion_tokens}). "
                    "Increase OLLAMA_NUM_PREDICT or select a more concise model."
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
