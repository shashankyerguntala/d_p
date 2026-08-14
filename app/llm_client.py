"""
app/llm_client.py

Thin wrapper around an OpenAI-compatible chat completions API.

Kept intentionally simple: one function to call the LLM with a system
prompt + user prompt, and one helper to parse a JSON response. No
provider abstraction layers, no plugin system - just a small client.

Configured entirely through environment variables (see app/config.py):
    LLM_API_KEY
    LLM_MODEL
    LLM_BASE_URL
"""

import json
import logging

from openai import OpenAI, APIError, APITimeoutError, APIConnectionError

from app.config import settings

logger = logging.getLogger("data_profiler.llm_client")


class LLMError(Exception):
    """Raised when the LLM call fails or returns something unusable."""


def _get_client() -> OpenAI:
    if not settings.LLM_API_KEY:
        raise LLMError(
            "LLM_API_KEY is not configured. Set it in your .env file."
        )
    return OpenAI(
        api_key=settings.LLM_API_KEY,
        base_url=settings.LLM_BASE_URL,
        timeout=settings.LLM_TIMEOUT_SECONDS,
    )


def call_llm_json(system_prompt: str, user_prompt: str) -> dict:
    """
    Calls the configured LLM with a system + user message and parses the
    response as JSON. Never logs the API key or raw request headers.

    Raises LLMError on any failure (network, timeout, invalid JSON, etc.)
    so callers can handle it uniformly.
    """
    client = _get_client()

    try:
        response = client.chat.completions.create(
            model=settings.LLM_MODEL,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            temperature=0,
            timeout=settings.LLM_TIMEOUT_SECONDS,
        )
    except APITimeoutError as exc:
        logger.error("LLM call timed out")
        raise LLMError("The LLM request timed out. Please try again.") from exc
    except APIConnectionError as exc:
        logger.error("LLM connection error: %s", type(exc).__name__)
        raise LLMError("Could not connect to the configured LLM endpoint.") from exc
    except APIError as exc:
        logger.error("LLM API error: %s", type(exc).__name__)
        raise LLMError("The LLM API returned an error.") from exc
    except Exception as exc:  # noqa: BLE001 - demo-level catch-all
        logger.error("Unexpected LLM client error: %s", type(exc).__name__)
        raise LLMError("Unexpected error while calling the LLM.") from exc

    if not response.choices:
        raise LLMError("The LLM returned no choices.")

    raw_text = response.choices[0].message.content or ""
    return _parse_json_response(raw_text)


def _parse_json_response(raw_text: str) -> dict:
    """
    LLMs sometimes wrap JSON in markdown fences despite instructions.
    Strip those defensively before parsing.
    """
    text = raw_text.strip()

    if text.startswith("```"):
        # Strip a leading ```json or ``` and a trailing ```
        text = text.strip("`")
        if text.lower().startswith("json"):
            text = text[4:]
        text = text.strip()

    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        logger.error("Failed to parse LLM response as JSON")
        raise LLMError(
            "The LLM response was not valid JSON."
        ) from exc
