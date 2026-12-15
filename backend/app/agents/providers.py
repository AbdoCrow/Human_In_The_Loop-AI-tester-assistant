"""Pure provider resolution, request building, and response parsing for local & free-tier models.

Supports:
- Local Ollama (`/api/chat`) — default, offline, zero rate limits
- Free-tier OpenAI-compatible APIs (`groq`, `openrouter`, `gemini`, or local OpenAI-compatible)

Owner: Member 1 (Artificial Intelligence, Agents & Validators Lead)
"""

import json
import os
from dataclasses import dataclass
from typing import Literal
from urllib.parse import urlsplit, urlunsplit

from backend.app.agents.redaction import strip_json_code_fence


AgentRole = Literal["planner", "coder"]

DEFAULT_OLLAMA_CHAT_URL = "http://127.0.0.1:11434/api/chat"
DEFAULT_PLANNER_MODEL = "deepseek-r1:8b"
DEFAULT_CODER_MODEL = "qwen3:8b"
DEFAULT_NUM_CTX = 16384
DEFAULT_PLANNER_NUM_PREDICT = 8192
DEFAULT_CODER_NUM_PREDICT = 8192
MIN_NUM_CTX = 2048

LOCAL_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})

FREE_CLOUD_PRESETS: dict[str, dict[str, str]] = {
    "groq": {
        "provider": "Groq",
        "base_url": "https://api.groq.com/openai/v1/chat/completions",
        "env_key": "GROQ_API_KEY",
        "default_planner": "openai/gpt-oss-120b",
        "default_coder": "openai/gpt-oss-120b",
    },
    "openrouter": {
        "provider": "OpenRouter",
        "base_url": "https://openrouter.ai/api/v1/chat/completions",
        "env_key": "OPENROUTER_API_KEY",
        "default_planner": "openrouter/free",
        "default_coder": "openrouter/free",
    },
    "gemini": {
        "provider": "Google AI Studio",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
        "env_key": "GEMINI_API_KEY",
        "default_planner": "gemini-2.5-flash",
        "default_coder": "gemini-2.5-flash",
    },
    "qwen": {
        "provider": "Qwen Cloud (Model Studio)",
        "base_url": "https://dashscope-intl.aliyuncs.com/compatible-mode/v1/chat/completions",
        "env_key": "DASHSCOPE_API_KEY",
        "default_planner": "qwen-plus",
        "default_coder": "qwen3-coder-plus",
    },
}

ALLOWED_CLOUD_HOSTS: dict[str, str] = {
    "api.groq.com": "Groq",
    "openrouter.ai": "OpenRouter",
    "generativelanguage.googleapis.com": "Google AI Studio",
    "dashscope-intl.aliyuncs.com": "Qwen Cloud (Model Studio)",
    "dashscope-us.aliyuncs.com": "Qwen Cloud (Model Studio)",
    "dashscope.aliyuncs.com": "Qwen Cloud (Model Studio)",
}


def _resolve_allowed_cloud_provider(host: str) -> str | None:
    if host in ALLOWED_CLOUD_HOSTS:
        return ALLOWED_CLOUD_HOSTS[host]
    # Support Alibaba Cloud Model Studio workspace URLs like `{workspace}.{region}.maas.aliyuncs.com`.
    if host.endswith(".maas.aliyuncs.com") and len(host.split(".")) >= 5:
        return "Qwen Cloud (Model Studio)"
    return None


class OllamaError(Exception):
    pass


class ModelProviderError(OllamaError):
    """Raised when a configured local or free-tier cloud model provider fails."""


@dataclass(frozen=True)
class PreparedModelCall:
    """Everything needed to execute and audit one model HTTP request."""

    url: str
    model: str
    provider_label: str
    setup_label: str
    is_openai_compatible: bool
    chat_messages: list[dict[str, str]]
    payload: dict[str, object]
    headers: dict[str, str]


@dataclass(frozen=True)
class ParsedModelResponse:
    """Normalized model output text + token counts extracted from any supported provider."""

    model: str
    content_text: str
    prompt_tokens: int | None
    completion_tokens: int | None
    total_tokens: int | None
    truncated: bool = False


def _int_or_none(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _ollama_compatible_schema(node: object) -> object:
    """Strip string length bounds that crash Ollama's GBNF grammar compiler (Pydantic still enforces them)."""
    if isinstance(node, dict):
        return {
            key: _ollama_compatible_schema(val)
            for key, val in node.items()
            if key not in ("minLength", "maxLength")
        }
    if isinstance(node, list):
        return [_ollama_compatible_schema(item) for item in node]
    return node


def resolve_provider_name() -> str:
    """Resolve `MODEL_PROVIDER` (`ollama`, `groq`, `openrouter`, `gemini`, `qwen`, `openai_compatible`)."""
    raw = (os.getenv("MODEL_PROVIDER") or "ollama").strip().lower()
    if raw in ("ollama", "openai_compatible", *FREE_CLOUD_PRESETS):
        return raw
    raise ModelProviderError(
        f"Unsupported MODEL_PROVIDER {raw!r}. "
        "Use 'ollama', 'groq', 'openrouter', 'gemini', 'qwen', or 'openai_compatible'."
    )


def resolve_ollama_chat_url(raw_url: str | None = None) -> str:
    """Validate localhost-only Ollama URL and normalize `/api/generate` -> `/api/chat`."""
    configured = (raw_url if raw_url is not None else os.getenv("OLLAMA_URL")) or DEFAULT_OLLAMA_CHAT_URL
    configured = configured.strip()
    target = urlsplit(configured)
    if (
        target.scheme not in ("http", "https")
        or target.hostname not in LOCAL_HOSTS
        or target.username
        or target.password
    ):
        raise OllamaError("Configure OLLAMA_URL to point to a local Ollama server.")

    path = target.path.rstrip("/")
    if path in ("", "/api/generate", "/api/chat"):
        normalized_path = "/api/chat"
    else:
        raise OllamaError("Configure OLLAMA_URL to use the local Ollama /api/chat endpoint.")

    return urlunsplit((target.scheme, target.netloc, normalized_path, "", ""))


def resolve_model_for_role(
    agent_role: AgentRole,
    *,
    provider_name: str | None = None,
) -> str:
    """Select the configured model for the Planner or Coder agent."""
    provider_key = (provider_name or resolve_provider_name()).lower()
    preset = FREE_CLOUD_PRESETS.get(provider_key)
    role_env = "CODER_MODEL" if agent_role == "coder" else "PLANNER_MODEL"

    configured_role = (os.getenv(role_env) or "").strip()
    if configured_role:
        return configured_role

    shared_model = (os.getenv("MODEL_NAME") or "").strip() or (os.getenv("TEST_CASE_MODEL") or "").strip()
    if shared_model:
        return shared_model

    if preset:
        return preset["default_coder"] if agent_role == "coder" else preset["default_planner"]
    return DEFAULT_CODER_MODEL if agent_role == "coder" else DEFAULT_PLANNER_MODEL


def resolve_openai_compatible_config(
    agent_role: AgentRole,
    *,
    provider_name: str | None = None,
) -> tuple[str, str, str, str, str]:
    """Resolve `(url, api_key, model, provider_label, setup_label)` for free-tier OpenAI-compatible APIs."""
    provider_key = (provider_name or resolve_provider_name()).lower()
    preset = FREE_CLOUD_PRESETS.get(provider_key)

    raw_url = (os.getenv("MODEL_BASE_URL") or "").strip() or (preset["base_url"] if preset else "")
    if not raw_url:
        raise ModelProviderError(
            "Configure MODEL_BASE_URL for openai_compatible (or set MODEL_PROVIDER to groq, openrouter, or gemini)."
        )

    target = urlsplit(raw_url)
    if target.username or target.password:
        raise ModelProviderError("MODEL_BASE_URL must not contain embedded credentials or userinfo.")
    host = (target.hostname or "").lower()
    is_local = host in LOCAL_HOSTS
    cloud_provider = None if is_local else _resolve_allowed_cloud_provider(host)
    if not is_local:
        if target.scheme != "https" or cloud_provider is None:
            raise ModelProviderError(
                "Only local servers or allowlisted free-tier providers "
                "(Groq, OpenRouter, Google AI Studio, Qwen Cloud / DashScope) are permitted."
            )
    elif target.scheme not in ("http", "https"):
        raise ModelProviderError("MODEL_BASE_URL must use http or https.")

    path = target.path.rstrip("/")
    if not path.endswith("/chat/completions"):
        path = "/v1/chat/completions" if path == "" else f"{path}/chat/completions"
    url = urlunsplit((target.scheme, target.netloc, path, "", ""))

    provider_label = cloud_provider or (preset["provider"] if preset else "Local OpenAI-Compatible")
    api_key = (os.getenv("MODEL_API_KEY") or "").strip()
    if not api_key and preset:
        api_key = (os.getenv(preset["env_key"]) or "").strip()
    if not api_key and not is_local:
        hint_key = preset["env_key"] if preset else "MODEL_API_KEY"
        raise ModelProviderError(
            f"Set MODEL_API_KEY (or {hint_key}) in your environment to use {provider_label} free tier."
        )

    model = resolve_model_for_role(agent_role, provider_name=provider_key)
    if host == "openrouter.ai" and model != "openrouter/free" and not model.endswith(":free"):
        raise ModelProviderError(
            f"OpenRouter model {model!r} is not marked free. Use 'openrouter/free' or a ':free' model slug."
        )

    setup_label = (
        f"Local OpenAI-Compatible ({agent_role})"
        if is_local
        else f"Free-Tier API: {provider_label} ({agent_role})"
    )
    return url, api_key, model, provider_label, setup_label


def _read_positive_int_env(name: str, default: int, *, minimum: int = 1) -> int:
    raw = (os.getenv(name) or "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError as error:
        raise OllamaError(f"{name} must be an integer.") from error
    if value < minimum:
        raise OllamaError(f"{name} must be at least {minimum}.")
    return value


def _resolve_num_predict(agent_role: AgentRole, *, num_predict: int | None = None) -> int:
    default_predict = DEFAULT_CODER_NUM_PREDICT if agent_role == "coder" else DEFAULT_PLANNER_NUM_PREDICT
    if num_predict is not None:
        resolved_predict = num_predict
    elif (os.getenv("MODEL_MAX_TOKENS") or "").strip():
        resolved_predict = _read_positive_int_env("MODEL_MAX_TOKENS", default_predict, minimum=256)
    else:
        resolved_predict = _read_positive_int_env("OLLAMA_NUM_PREDICT", default_predict, minimum=256)
    if resolved_predict < 256:
        raise OllamaError("num_predict must be at least 256.")
    return resolved_predict


def resolve_ollama_options(
    agent_role: AgentRole,
    *,
    num_ctx: int | None = None,
    num_predict: int | None = None,
) -> dict[str, int]:
    """Build deterministic generation options with an explicit context window."""
    resolved_ctx = (
        num_ctx
        if num_ctx is not None
        else _read_positive_int_env("OLLAMA_NUM_CTX", DEFAULT_NUM_CTX, minimum=MIN_NUM_CTX)
    )
    if resolved_ctx < MIN_NUM_CTX:
        raise OllamaError(f"num_ctx must be at least {MIN_NUM_CTX}.")

    return {
        "temperature": 0,
        "num_ctx": resolved_ctx,
        "num_predict": _resolve_num_predict(agent_role, num_predict=num_predict),
    }


def build_chat_messages(
    system: str,
    prompt: dict | None = None,
    messages: list[dict[str, str]] | None = None,
) -> list[dict[str, str]]:
    """Build `/api/chat` message list supporting both single-turn dicts and multi-turn histories."""
    chat_messages: list[dict[str, str]] = [{"role": "system", "content": system}]
    if messages:
        for entry in messages:
            role = entry.get("role")
            content = entry.get("content")
            if role not in ("user", "assistant", "tool") or not isinstance(content, str):
                raise ValueError("Chat history entries must include a valid role and string content.")
            chat_messages.append({"role": role, "content": content})
    if prompt is not None:
        chat_messages.append({
            "role": "user",
            "content": json.dumps(prompt, ensure_ascii=False, indent=2),
        })
    if len(chat_messages) == 1:
        raise ValueError("Provide a prompt dictionary or at least one chat message.")
    return chat_messages


def prepare_model_call(
    *,
    system: str,
    prompt: dict | None,
    schema_dict: dict[str, object],
    agent_role: AgentRole,
    messages: list[dict[str, str]] | None = None,
    num_predict: int | None = None,
    num_ctx: int | None = None,
    think: bool = False,
) -> PreparedModelCall:
    """Resolve provider settings and construct the exact HTTP payload and headers."""
    provider_name = resolve_provider_name()

    if provider_name == "ollama":
        options = resolve_ollama_options(agent_role, num_ctx=num_ctx, num_predict=num_predict)
        url = resolve_ollama_chat_url()
        model = resolve_model_for_role(agent_role, provider_name="ollama")
        chat_messages = build_chat_messages(system, prompt=prompt, messages=messages)
        payload: dict[str, object] = {
            "model": model,
            "messages": chat_messages,
            "format": _ollama_compatible_schema(schema_dict),
            "stream": False,
            "think": think,
            "options": options,
        }
        return PreparedModelCall(
            url=url,
            model=model,
            provider_label="Ollama",
            setup_label=f"Local Ollama ({agent_role})",
            is_openai_compatible=False,
            chat_messages=chat_messages,
            payload=payload,
            headers={},
        )

    url, api_key, model, provider_label, setup_label = resolve_openai_compatible_config(
        agent_role,
        provider_name=provider_name,
    )
    max_tokens = _resolve_num_predict(agent_role, num_predict=num_predict)
    system_with_schema = (
        f"{system}\n\nReturn ONLY a valid JSON object matching this exact JSON Schema:\n"
        f"{json.dumps(schema_dict, ensure_ascii=False)}"
    )
    chat_messages = build_chat_messages(system_with_schema, prompt=prompt, messages=messages)
    payload = {
        "model": model,
        "messages": chat_messages,
        "temperature": 0,
        "max_tokens": max_tokens,
        "response_format": {"type": "json_object"},
    }
    headers: dict[str, str] = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    if urlsplit(url).hostname == "openrouter.ai":
        headers["X-Title"] = "Human-in-the-Loop Web Testing Assistant"

    return PreparedModelCall(
        url=url,
        model=model,
        provider_label=provider_label,
        setup_label=setup_label,
        is_openai_compatible=True,
        chat_messages=chat_messages,
        payload=payload,
        headers=headers,
    )


def parse_provider_response(raw_response: str, prepared: PreparedModelCall) -> ParsedModelResponse:
    """Parse an Ollama or OpenAI-compatible JSON body into normalized text + token counts."""
    envelope = json.loads(raw_response)
    if not isinstance(envelope, dict):
        raise ValueError("Response body must be a JSON object.")

    reported_model = envelope.get("model") if isinstance(envelope.get("model"), str) else prepared.model

    if prepared.is_openai_compatible:
        choices = envelope.get("choices")
        if not isinstance(choices, list) or not choices:
            raise ValueError("Missing choices in OpenAI-compatible response.")
        first = choices[0]
        finish_reason = first.get("finish_reason") if isinstance(first, dict) else None
        truncated = finish_reason == "length"
        message = first.get("message") if isinstance(first, dict) else None
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, str) or (not content.strip() and not truncated):
            raise ValueError("Missing assistant message content in OpenAI-compatible response.")

        usage_block = envelope.get("usage")
        prompt_tokens = _int_or_none(usage_block.get("prompt_tokens")) if isinstance(usage_block, dict) else None
        completion_tokens = _int_or_none(usage_block.get("completion_tokens")) if isinstance(usage_block, dict) else None
        total_tokens = _int_or_none(usage_block.get("total_tokens")) if isinstance(usage_block, dict) else None
        if total_tokens is None and prompt_tokens is not None and completion_tokens is not None:
            total_tokens = prompt_tokens + completion_tokens
        return ParsedModelResponse(
            model=reported_model,
            content_text=strip_json_code_fence(content),
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
            truncated=truncated,
        )

    truncated = envelope.get("done_reason") == "length"
    message = envelope.get("message")
    if isinstance(message, dict) and isinstance(message.get("content"), str):
        content_text = message["content"]
    elif isinstance(envelope.get("response"), str):
        content_text = envelope["response"]
    else:
        raise ValueError("Missing assistant message content.")

    prompt_tokens = _int_or_none(envelope.get("prompt_eval_count"))
    completion_tokens = _int_or_none(envelope.get("eval_count"))
    total_tokens = (
        prompt_tokens + completion_tokens
        if prompt_tokens is not None and completion_tokens is not None
        else None
    )
    return ParsedModelResponse(
        model=reported_model,
        content_text=content_text,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        total_tokens=total_tokens,
        truncated=truncated,
    )
