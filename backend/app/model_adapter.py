import asyncio
import json
import logging
import os
import re
import time
from collections.abc import Callable
from typing import TypeVar
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from pydantic import BaseModel, ValidationError

from backend.app.schemas.model_usage import ModelUsage


logger = logging.getLogger("uvicorn.error")
ResponseModel = TypeVar("ResponseModel", bound=BaseModel)
SENSITIVE_KEY = r"password|passwd|secret|api[_ -]?key|access[_ -]?token|refresh[_ -]?token|authorization|cookie|credential"


class OllamaError(Exception):
    pass


class ModelOutputError(Exception):
    pass


def redact_log(text: str) -> str:
    # Redact configured secrets and common credential and personal-data formats.
    for key, value in os.environ.items():
        if len(value) >= 4 and re.search(r"PASSWORD|SECRET|API_KEY|TOKEN|CREDENTIAL", key, re.I):
            text = text.replace(value, "[REDACTED]")
    text = re.sub(r"(?i)(https?://)[^/\s\"'@]+@", r"\1[REDACTED]@", text)
    text = re.sub(r"(https?://[^\s\"'\\?#]+)[?#][^\s\"'\\]*", r"\1?[REDACTED]", text)
    text = re.sub(r"(?i)\bBearer\s+[\w.\-]+", "Bearer [REDACTED]", text)
    text = re.sub(r"\beyJ[\w-]+\.[\w-]+\.[\w-]+\b", "[REDACTED]", text)
    text = re.sub(r"(?i)\b(?:sk|ghp|gho|github_pat)[_-][A-Za-z0-9_-]{12,}\b", "[REDACTED]", text)
    text = re.sub(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}", "[REDACTED EMAIL]", text)
    text = re.sub(r"\b(?:\d[ -]?){13,19}\b", "[REDACTED NUMBER]", text)
    text = re.sub(r"(?i)(\b(?:enter|type|fill)\s+)[\"'][^\"']+[\"'](?=[^\n.]*\b(?:password|secret|token)\b)",
                  r"\1[REDACTED]", text)
    pairs = rf"(?im)(\b(?:{SENSITIVE_KEY})\b[\"']?\s*(?::|=|\bis\b)\s*)(?:\"[^\"]*\"|'[^']*'|[^,;\n]+)"
    text = re.sub(pairs, r"\1[REDACTED]", text)
    return re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", "", text)


def audit_json(value: object) -> str:
    def mask(item):
        if isinstance(item, dict):
            return {
                key: "[REDACTED]" if (
                    re.fullmatch(SENSITIVE_KEY, key, re.I)
                    or key == "test_data"
                ) and val is not None else mask(val)
                for key, val in item.items()
            }
        if isinstance(item, list):
            return [mask(entry) for entry in item]
        return redact_log(item) if isinstance(item, str) else item

    return json.dumps(mask(value), ensure_ascii=False, indent=2)


def _send(url: str, payload: dict) -> tuple[int, str]:
    request = Request(url, data=json.dumps(payload).encode(), method="POST",
                      headers={"Content-Type": "application/json"})
    try:
        with urlopen(request, timeout=180) as response:
            return response.status, response.read().decode("utf-8", errors="replace")
    except HTTPError as error:
        return error.code, error.read().decode("utf-8", errors="replace")
    except (URLError, TimeoutError) as error:
        raise OllamaError("Ollama could not respond. Check the local server and selected model.") from error


async def call_model(
    system: str,
    prompt: dict,
    schema: type[ResponseModel],
    validate: Callable[[ResponseModel], None],
    save_usage: Callable[[ModelUsage], None],
) -> tuple[ResponseModel, ModelUsage]:
    # TODO(Member 1): Upgrade for Phase 2 multi-agent support:
    # 1. Switch to Ollama `/api/chat` with explicit `num_ctx` (`OLLAMA_NUM_CTX`, e.g. 16384).
    # 2. Accept `agent_role` ("planner" | "coder") and `purpose` to select `PLANNER_MODEL`
    #    vs. `CODER_MODEL` (falling back to `TEST_CASE_MODEL` when unset).
    # 3. Fence scraped webpage fields inside `untrusted_page_observations` for prompt-injection defense.
    url = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434/api/generate")
    target = urlsplit(url)
    if target.scheme not in ("http", "https") or target.hostname not in ("127.0.0.1", "localhost", "::1"):
        raise OllamaError("Configure OLLAMA_URL to point to a local Ollama server.")

    model = os.getenv("TEST_CASE_MODEL") or "deepseek-r1:8b"
    payload = {
        "model": model,
        "system": system,
        "prompt": json.dumps(prompt, ensure_ascii=False, indent=2),
        "format": schema.model_json_schema(),
        "stream": False,
        "think": False,
        "options": {"temperature": 0, "num_predict": 3000},
    }
    started = time.perf_counter()
    raw_response = None
    usage = None
    errors = []
    try:
        status, raw_response = await asyncio.to_thread(_send, url, payload)
        if status != 200:
            raise OllamaError(f"Ollama returned HTTP {status}. Check that {model} is installed.")
        try:
            envelope = json.loads(raw_response)
            if not isinstance(envelope, dict) or not isinstance(envelope.get("response"), str):
                raise ValueError
        except ValueError as error:
            raise OllamaError("Ollama returned an invalid response.") from error

        prompt_tokens = envelope.get("prompt_eval_count")
        output_tokens = envelope.get("eval_count")
        usage = ModelUsage(
            model=envelope.get("model") or model, provider="Ollama", setup="Local Ollama",
            prompt_tokens=prompt_tokens, completion_tokens=output_tokens,
            total_tokens=prompt_tokens + output_tokens if prompt_tokens is not None and output_tokens is not None else None,
            response_time_ms=round((time.perf_counter() - started) * 1000, 1),
        )
        save_usage(usage)
        try:
            result = schema.model_validate_json(envelope["response"])
            validate(result)
        except ValidationError as error:
            errors = [
                f"{'.'.join(map(str, issue['loc']))}: {issue['msg']}"
                for issue in error.errors(include_input=False, include_url=False)
            ]
            raise ModelOutputError("The model response failed validation. Please try again.") from error
        except ValueError as error:
            raise ModelOutputError(str(error)) from error

        return result, usage
    except (OllamaError, ModelOutputError) as error:
        if not errors:
            errors = [str(error)]
        raise
    finally:
        audit_response = redact_log(raw_response) if raw_response is not None else "(no response)"
        if raw_response is not None:
            try:
                logged = json.loads(raw_response)
                if isinstance(logged, dict) and isinstance(logged.get("response"), str):
                    # Token IDs can reconstruct the unredacted prompt.
                    logged.pop("context", None)
                    try:
                        logged["response"] = json.loads(logged["response"])
                    except ValueError:
                        pass
                    audit_response = audit_json(logged)
            except ValueError:
                pass
        logger.info(
            "\nAI call: test_cases\nConfiguration:\n%s\nSystem prompt:\n%s\nUser prompt:\n%s\n"
            "Raw model response (redacted):\n%s\nUsage:\n%s\nValidation errors:\n%s",
            audit_json({**{key: val for key, val in payload.items() if key not in ("system", "prompt")},
                        "endpoint": target.path, "timeout_seconds": 180}),
            redact_log(system), audit_json(prompt), audit_response,
            audit_json(usage.model_dump() if usage else {
                "prompt_tokens": None, "completion_tokens": None, "total_tokens": None,
                "response_time_ms": round((time.perf_counter() - started) * 1000, 1),
            }),
            audit_json(errors),
        )
