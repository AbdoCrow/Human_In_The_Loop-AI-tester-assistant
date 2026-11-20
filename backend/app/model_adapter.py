
import asyncio
import json
import os
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


OLLAMA_URL = os.getenv(
    "OLLAMA_URL",
    "http://127.0.0.1:11434/api/generate",
)
MODEL_NAME = os.getenv("OLLAMA_MODEL", "qwen2.5-coder:3b")
OLLAMA_TIMEOUT = 180


class OllamaError(Exception):
    """Raised when the local AI model cannot return a valid response."""


def _call_ollama(prompt: str) -> dict:
    payload = {
        "model": MODEL_NAME,
        "prompt": prompt,
        "stream": False,
        "options": {
            "temperature": 0,
        },
    }

    request = Request(
        OLLAMA_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    try:
        with urlopen(request, timeout=OLLAMA_TIMEOUT) as response:
            result = json.load(response)

    except HTTPError as exc:
        raise OllamaError(
            f"Ollama returned HTTP {exc.code}."
        ) from exc

    except URLError as exc:
        raise OllamaError(
            "Cannot connect to Ollama. Check that Ollama is running."
        ) from exc

    except TimeoutError as exc:
        raise OllamaError(
            "Ollama request timed out."
        ) from exc

    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise OllamaError(
            "Ollama returned an invalid JSON response."
        ) from exc

    if not isinstance(result, dict):
        raise OllamaError("Unexpected Ollama response format.")

    if result.get("error"):
        raise OllamaError(str(result["error"]))

    if result.get("done") is not True:
        raise OllamaError("Ollama did not complete the generation.")

    generated_text = result.get("response")

    if not isinstance(generated_text, str) or not generated_text.strip():
        raise OllamaError("Ollama returned an empty response.")

    return result


async def generate_with_ollama(prompt: str) -> dict:
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError("Prompt must not be empty.")

    start_time = time.perf_counter()

    result = await asyncio.to_thread(_call_ollama, prompt)

    response_time = time.perf_counter() - start_time

    input_tokens = result.get("prompt_eval_count")
    output_tokens = result.get("eval_count")

    total_tokens = (
        input_tokens + output_tokens
        if isinstance(input_tokens, int)
        and isinstance(output_tokens, int)
        else None
    )

    return {
        "model": result.get("model", MODEL_NAME),
        "response": result["response"].strip(),
        "response_time_seconds": round(response_time, 3),
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "total_tokens": total_tokens,
    }
