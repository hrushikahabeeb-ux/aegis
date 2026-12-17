"""LLM provider layer: Gemini (google-genai) by default, OpenAI as an optional fallback.

Both providers return validated Pydantic objects through structured JSON
output. Calls are bounded by a timeout and retried with exponential backoff
and jitter; when the primary provider is exhausted the fallback is tried.
"""

from __future__ import annotations

import asyncio
import logging
import random
from typing import Protocol, TypeVar

from pydantic import BaseModel, ValidationError

from app.config import Settings

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)


class LLMError(RuntimeError):
    """Raised when no configured provider could produce a valid structured response."""


class LLMProvider(Protocol):
    name: str
    model: str

    async def generate(self, system: str, prompt: str, schema: type[T]) -> T: ...


class GeminiProvider:
    name = "gemini"

    def __init__(self, api_key: str, model: str, temperature: float | None) -> None:
        from google import genai

        self._client = genai.Client(api_key=api_key)
        self.model = model
        self.temperature = temperature

    async def generate(self, system: str, prompt: str, schema: type[T]) -> T:
        from google.genai import types

        response = await self._client.aio.models.generate_content(
            model=self.model,
            contents=prompt,
            config=types.GenerateContentConfig(
                system_instruction=system,
                response_mime_type="application/json",
                response_schema=schema,
                **({"temperature": self.temperature} if self.temperature is not None else {}),
            ),
        )
        parsed = getattr(response, "parsed", None)
        if isinstance(parsed, schema):
            return parsed
        text = response.text or ""
        if not text.strip():
            raise LLMError("Gemini returned an empty response")
        return schema.model_validate_json(_strip_fences(text))


class OpenAIProvider:
    name = "openai"

    def __init__(self, api_key: str, model: str) -> None:
        from openai import AsyncOpenAI

        self._client = AsyncOpenAI(api_key=api_key)
        self.model = model

    async def generate(self, system: str, prompt: str, schema: type[T]) -> T:
        completion = await self._client.chat.completions.parse(
            model=self.model,
            messages=[{"role": "system", "content": system}, {"role": "user", "content": prompt}],
            response_format=schema,
        )
        message = completion.choices[0].message
        if getattr(message, "refusal", None):
            raise LLMError(f"OpenAI refused: {message.refusal}")
        if message.parsed is None:
            raise LLMError("OpenAI returned no parsed content")
        return message.parsed


def _strip_fences(text: str) -> str:
    stripped = text.strip()
    if stripped.startswith("```"):
        stripped = stripped.split("\n", 1)[1] if "\n" in stripped else ""
        if stripped.rstrip().endswith("```"):
            stripped = stripped.rstrip()[:-3]
    return stripped.strip()


class LLMService:
    """Ordered list of providers with retries, timeouts and fallback."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.providers: list[LLMProvider] = []
        gemini = (
            GeminiProvider(settings.gemini_api_key, settings.gemini_model, settings.llm_temperature)
            if settings.gemini_api_key
            else None
        )
        openai = OpenAIProvider(settings.openai_api_key, settings.openai_model) if settings.openai_api_key else None
        ordered = [gemini, openai] if settings.llm_provider == "gemini" else [openai, gemini]
        self.providers = [p for p in ordered if p is not None]

    @property
    def enabled(self) -> bool:
        return bool(self.providers)

    @property
    def describe(self) -> str:
        return ", ".join(f"{p.name}:{p.model}" for p in self.providers) or "none"

    async def generate(self, system: str, prompt: str, schema: type[T]) -> tuple[T, str]:
        """Return ``(parsed_object, "provider:model")`` or raise :class:`LLMError`."""
        if not self.providers:
            raise LLMError("no LLM provider configured (set GEMINI_API_KEY or OPENAI_API_KEY)")
        errors: list[str] = []
        for provider in self.providers:
            for attempt in range(1, self.settings.llm_max_retries + 1):
                try:
                    result = await asyncio.wait_for(
                        provider.generate(system, prompt, schema), timeout=self.settings.llm_timeout_s
                    )
                    return result, f"{provider.name}:{provider.model}"
                except (ValidationError, ValueError) as exc:
                    errors.append(f"{provider.name}#{attempt}: invalid structured output: {exc}"[:400])
                except asyncio.TimeoutError:
                    errors.append(f"{provider.name}#{attempt}: timeout after {self.settings.llm_timeout_s}s")
                except Exception as exc:  # provider SDK errors (rate limit, 5xx, auth)
                    errors.append(f"{provider.name}#{attempt}: {type(exc).__name__}: {exc}"[:400])
                    if _is_permanent(exc):
                        break
                if attempt < self.settings.llm_max_retries:
                    delay = min(20.0, (2 ** (attempt - 1)) * 1.5) + random.uniform(0, 0.75)
                    logger.warning("LLM call failed (%s), retrying in %.1fs", errors[-1], delay)
                    await asyncio.sleep(delay)
            logger.error("LLM provider %s exhausted; trying fallback if configured", provider.name)
        raise LLMError("; ".join(errors[-4:]))


def _is_permanent(exc: Exception) -> bool:
    """Authentication, permission and bad-request errors will not succeed on retry."""
    status = getattr(exc, "status_code", None) or getattr(exc, "code", None)
    if isinstance(status, int) and status in (400, 401, 403, 404):
        return True
    text = str(exc).lower()
    return any(token in text for token in ("api key not valid", "permission denied", "invalid api key", "not found for api version"))
