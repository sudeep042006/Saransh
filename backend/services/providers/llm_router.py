from __future__ import annotations

import asyncio
import json
import re
import time
from typing import Generic, Literal, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from backend.config import settings

ProviderName = Literal["gemini", "openrouter"]
T = TypeVar("T", bound=BaseModel)

_GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/models"
_OPENROUTER_CHAT_URL = "https://openrouter.ai/api/v1/chat/completions"
_JSON_FENCE_RE = re.compile(r"^\s*```(?:json)?\s*|\s*```\s*$", re.IGNORECASE)


class LLMError(RuntimeError):
    """Base error for LLM provider failures."""


class LLMAuthError(LLMError):
    """Raised on missing or invalid provider API credentials (401/403)."""


class LLMRateLimitError(LLMError):
    """Raised when a provider returns HTTP 429 rate-limit."""


class LLMTimeoutError(LLMError):
    """Raised when a provider request exceeds its bounded timeout."""


class LLMProviderUnavailableError(LLMError):
    """Raised on provider 5xx or network connectivity failures."""


class LLMMalformedResponseError(LLMError):
    """Raised when provider output is empty, invalid JSON, or fails schema validation."""


class LLMTextResponse(BaseModel):
    text: str
    provider: ProviderName
    model: str
    fallback_used: bool = False
    attempts: int = 1
    latency_ms: float


class LLMStructuredResponse(BaseModel, Generic[T]):
    parsed: T
    raw_text: str
    provider: ProviderName
    model: str
    fallback_used: bool = False
    attempts: int = 1
    latency_ms: float


def _sanitize_text(text: str, secrets: tuple[str, ...]) -> str:
    cleaned = text
    for sec in secrets:
        if sec and sec in cleaned:
            cleaned = cleaned.replace(sec, "[REDACTED]")
    return cleaned


def _extract_json_text(raw: str) -> str:
    stripped = _JSON_FENCE_RE.sub("", raw.strip()).strip()
    if stripped.startswith("{") or stripped.startswith("["):
        return stripped
    start = stripped.find("{")
    end = stripped.rfind("}")
    if start != -1 and end > start:
        return stripped[start : end + 1]
    return stripped


class LLMRouter:
    """Async LLM router with Gemini primary, OpenRouter free-tier fallback, retries, and schema validation."""

    def __init__(
        self,
        *,
        gemini_api_key: str | None = None,
        openrouter_api_key: str | None = None,
        gemini_model: str | None = None,
        openrouter_model: str | None = None,
        primary_provider: ProviderName = "gemini",
        fallback_provider: ProviderName | None = "openrouter",
        timeout_seconds: float | None = None,
        max_retries_per_provider: int = 1,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self.gemini_api_key = settings.gemini_api_key if gemini_api_key is None else gemini_api_key
        self.openrouter_api_key = (
            settings.openrouter_api_key if openrouter_api_key is None else openrouter_api_key
        )
        self.gemini_model = gemini_model or settings.gemini_model
        self.openrouter_model = openrouter_model or settings.openrouter_model
        self.primary_provider = primary_provider
        self.fallback_provider = fallback_provider
        self.timeout_seconds = (
            timeout_seconds if timeout_seconds is not None else settings.llm_timeout_seconds
        )
        self.max_retries_per_provider = max(0, max_retries_per_provider)
        self._external_client = http_client

    def _provider_chain(self, provider: ProviderName | None) -> list[ProviderName]:
        if provider is not None:
            return [provider]
        chain = [self.primary_provider]
        if self.fallback_provider and self.fallback_provider != self.primary_provider:
            chain.append(self.fallback_provider)
        return chain

    def _secrets(self) -> tuple[str, ...]:
        return (self.gemini_api_key, self.openrouter_api_key)

    def _raise_for_http_status(self, provider: ProviderName, resp: httpx.Response) -> None:
        code = resp.status_code
        snippet = _sanitize_text(resp.text[:300], self._secrets())
        if code in (401, 403):
            raise LLMAuthError(f"{provider} authentication failed (HTTP {code}).")
        if code == 429:
            raise LLMRateLimitError(f"{provider} rate limit exceeded (HTTP 429).")
        if code >= 500:
            raise LLMProviderUnavailableError(f"{provider} server error (HTTP {code}): {snippet}")
        if code >= 400:
            raise LLMError(f"{provider} request rejected (HTTP {code}): {snippet}")

    async def _call_gemini(
        self,
        client: httpx.AsyncClient,
        *,
        model: str,
        prompt: str,
        system_prompt: str | None,
        temperature: float,
        max_tokens: int,
        json_schema: dict | None,
        timeout: float,
    ) -> str:
        if not self.gemini_api_key:
            raise LLMAuthError("GEMINI_API_KEY is not configured.")

        url = f"{_GEMINI_BASE_URL}/{model}:generateContent"
        gen_config: dict = {
            "temperature": temperature,
            "maxOutputTokens": max_tokens,
        }
        if json_schema is not None:
            gen_config["responseMimeType"] = "application/json"

        payload: dict = {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": gen_config,
        }
        if system_prompt:
            payload["systemInstruction"] = {"parts": [{"text": system_prompt}]}

        try:
            resp = await client.post(
                url,
                headers={"x-goog-api-key": self.gemini_api_key, "Content-Type": "application/json"},
                json=payload,
                timeout=timeout,
            )
        except httpx.TimeoutException as exc:
            raise LLMTimeoutError(f"gemini timed out after {timeout}s.") from exc
        except httpx.HTTPError as exc:
            raise LLMProviderUnavailableError(
                f"gemini network error: {_sanitize_text(str(exc), self._secrets())}"
            ) from exc

        self._raise_for_http_status("gemini", resp)

        try:
            body = resp.json()
            candidates = body.get("candidates") or []
            parts = candidates[0]["content"]["parts"]
            text = "".join(p.get("text", "") for p in parts).strip()
        except Exception as exc:
            raise LLMMalformedResponseError("gemini returned an unexpected response structure.") from exc

        if not text:
            raise LLMMalformedResponseError("gemini returned empty text.")
        return text

    async def _call_openrouter(
        self,
        client: httpx.AsyncClient,
        *,
        model: str,
        prompt: str,
        system_prompt: str | None,
        temperature: float,
        max_tokens: int,
        json_schema: dict | None,
        timeout: float,
    ) -> str:
        if not self.openrouter_api_key:
            raise LLMAuthError("OPENROUTER_API key is not configured.")

        messages: list[dict[str, str]] = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})

        payload: dict = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if json_schema is not None:
            payload["response_format"] = {"type": "json_object"}

        try:
            resp = await client.post(
                _OPENROUTER_CHAT_URL,
                headers={
                    "Authorization": f"Bearer {self.openrouter_api_key}",
                    "Content-Type": "application/json",
                },
                json=payload,
                timeout=timeout,
            )
        except httpx.TimeoutException as exc:
            raise LLMTimeoutError(f"openrouter timed out after {timeout}s.") from exc
        except httpx.HTTPError as exc:
            raise LLMProviderUnavailableError(
                f"openrouter network error: {_sanitize_text(str(exc), self._secrets())}"
            ) from exc

        self._raise_for_http_status("openrouter", resp)

        try:
            body = resp.json()
            content = body["choices"][0]["message"]["content"]
            text = (content or "").strip()
        except Exception as exc:
            raise LLMMalformedResponseError("openrouter returned an unexpected response structure.") from exc

        if not text:
            raise LLMMalformedResponseError("openrouter returned empty text.")
        return text

    async def _execute_with_retry_and_fallback(
        self,
        *,
        prompt: str,
        system_prompt: str | None,
        provider: ProviderName | None,
        model: str | None,
        temperature: float,
        max_tokens: int,
        json_schema: dict | None,
        timeout_seconds: float | None,
        validator_fn=None,
    ) -> tuple[str, object, ProviderName, str, bool, int, float]:
        timeout = timeout_seconds if timeout_seconds is not None else self.timeout_seconds
        chain = self._provider_chain(provider)
        total_start = time.perf_counter()
        attempts = 0
        last_error: Exception | None = None

        async def _run(client: httpx.AsyncClient):
            nonlocal attempts, last_error
            for idx, prov in enumerate(chain):
                prov_model = model if (model and prov == (provider or self.primary_provider)) else (
                    self.gemini_model if prov == "gemini" else self.openrouter_model
                )
                for retry in range(self.max_retries_per_provider + 1):
                    attempts += 1
                    try:
                        if prov == "gemini":
                            raw = await self._call_gemini(
                                client,
                                model=prov_model,
                                prompt=prompt,
                                system_prompt=system_prompt,
                                temperature=temperature,
                                max_tokens=max_tokens,
                                json_schema=json_schema,
                                timeout=timeout,
                            )
                        else:
                            raw = await self._call_openrouter(
                                client,
                                model=prov_model,
                                prompt=prompt,
                                system_prompt=system_prompt,
                                temperature=temperature,
                                max_tokens=max_tokens,
                                json_schema=json_schema,
                                timeout=timeout,
                            )
                        parsed = validator_fn(raw) if validator_fn is not None else None
                        return raw, parsed, prov, prov_model, idx > 0
                    except LLMAuthError:
                        raise
                    except (
                        LLMRateLimitError,
                        LLMTimeoutError,
                        LLMProviderUnavailableError,
                        LLMMalformedResponseError,
                    ) as exc:
                        last_error = exc
                        if retry < self.max_retries_per_provider:
                            await asyncio.sleep(0.4 * (retry + 1))
                        continue
            assert last_error is not None
            raise last_error

        if self._external_client is not None:
            raw, parsed, used_prov, used_model, fb = await _run(self._external_client)
        else:
            async with httpx.AsyncClient() as owned_client:
                raw, parsed, used_prov, used_model, fb = await _run(owned_client)

        latency_ms = round((time.perf_counter() - total_start) * 1000, 2)
        return raw, parsed, used_prov, used_model, fb, attempts, latency_ms

    async def generate_text(
        self,
        prompt: str,
        *,
        system_prompt: str | None = None,
        provider: ProviderName | None = None,
        model: str | None = None,
        temperature: float = 0.1,
        max_tokens: int = 1024,
        timeout_seconds: float | None = None,
    ) -> LLMTextResponse:
        """Generate plain text asynchronously with bounded retries and provider fallback."""
        if not prompt or not prompt.strip():
            raise ValueError("Prompt must not be empty.")
        raw, _, used_prov, used_model, fb, attempts, latency_ms = await self._execute_with_retry_and_fallback(
            prompt=prompt,
            system_prompt=system_prompt,
            provider=provider,
            model=model,
            temperature=temperature,
            max_tokens=max_tokens,
            json_schema=None,
            timeout_seconds=timeout_seconds,
        )
        return LLMTextResponse(
            text=raw,
            provider=used_prov,
            model=used_model,
            fallback_used=fb,
            attempts=attempts,
            latency_ms=latency_ms,
        )

    async def generate_structured(
        self,
        prompt: str,
        response_schema: type[T],
        *,
        system_prompt: str | None = None,
        provider: ProviderName | None = None,
        model: str | None = None,
        temperature: float = 0.0,
        max_tokens: int = 1024,
        timeout_seconds: float | None = None,
    ) -> LLMStructuredResponse[T]:
        """Generate and validate a Pydantic-structured JSON response."""
        if not prompt or not prompt.strip():
            raise ValueError("Prompt must not be empty.")

        schema_dict = response_schema.model_json_schema()
        schema_instruction = (
            "Respond ONLY with valid JSON matching this JSON Schema:\n"
            f"{json.dumps(schema_dict)}"
        )
        combined_system = (
            f"{system_prompt}\n\n{schema_instruction}" if system_prompt else schema_instruction
        )

        def _validate(raw_text: str) -> T:
            json_str = _extract_json_text(raw_text)
            try:
                return response_schema.model_validate_json(json_str)
            except ValidationError as exc:
                raise LLMMalformedResponseError(
                    f"Response failed schema validation for {response_schema.__name__}."
                ) from exc

        raw, parsed, used_prov, used_model, fb, attempts, latency_ms = (
            await self._execute_with_retry_and_fallback(
                prompt=prompt,
                system_prompt=combined_system,
                provider=provider,
                model=model,
                temperature=temperature,
                max_tokens=max_tokens,
                json_schema=schema_dict,
                timeout_seconds=timeout_seconds,
                validator_fn=_validate,
            )
        )
        return LLMStructuredResponse[T](
            parsed=parsed,  # type: ignore[arg-type]
            raw_text=raw,
            provider=used_prov,
            model=used_model,
            fallback_used=fb,
            attempts=attempts,
            latency_ms=latency_ms,
        )


def get_llm_router() -> LLMRouter:
    """Return an LLMRouter configured from backend settings."""
    return LLMRouter()

