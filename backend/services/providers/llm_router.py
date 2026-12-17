from __future__ import annotations

import asyncio
import json
import logging
import re
import time
import weakref
from collections import deque
from typing import Generic, Literal, TypeVar
from urllib.parse import urlparse

import httpx
from pydantic import BaseModel, ValidationError

from backend.config import settings

ProviderName = Literal["azure_openai", "gemini", "openrouter"]
T = TypeVar("T", bound=BaseModel)

_LOGGER = logging.getLogger("saransh.llm")
_GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/models"
_OPENROUTER_CHAT_URL = "https://openrouter.ai/api/v1/chat/completions"
_JSON_FENCE_RE = re.compile(r"^\s*```(?:json)?\s*|\s*```\s*$", re.IGNORECASE)

_EXHAUSTED_UNTIL: dict[str, float] = {}
_TPM_EVENTS: deque[tuple[float, int]] = deque()
_RPM_EVENTS: dict[str, deque[float]] = {}
_QUOTA_LOCKS: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Lock] = weakref.WeakKeyDictionary()


def clear_provider_cooldowns() -> None:
    """Clear provider exhaustion cooldowns and TPM/RPM windows (for testing)."""
    _EXHAUSTED_UNTIL.clear()
    _TPM_EVENTS.clear()
    _RPM_EVENTS.clear()


def _get_quota_lock() -> asyncio.Lock:
    loop = asyncio.get_running_loop()
    lock = _QUOTA_LOCKS.get(loop)
    if lock is None:
        lock = asyncio.Lock()
        _QUOTA_LOCKS[loop] = lock
    return lock


def _resolve_azure_v1_url(endpoint: str) -> str:
    raw = endpoint.strip().rstrip("/")
    if not raw:
        return ""
    if raw.endswith("/chat/completions"):
        return raw
    if raw.endswith("/openai/v1"):
        return f"{raw}/chat/completions"
    parsed = urlparse(raw)
    if "/api/projects/" in parsed.path:
        return f"{parsed.scheme}://{parsed.netloc}/openai/v1/chat/completions"
    return f"{raw}/openai/v1/chat/completions"


def _parse_retry_after(resp: httpx.Response) -> float | None:
    val = resp.headers.get("retry-after") or resp.headers.get("Retry-After")
    if not val:
        return None
    try:
        return max(0.0, float(val.strip()))
    except ValueError:
        return None


class LLMError(RuntimeError):
    """Base error for LLM provider failures."""


class LLMAuthError(LLMError):
    """Raised on missing or invalid provider API credentials (401/403)."""


class LLMRateLimitError(LLMError):
    """Raised when a provider returns HTTP 429 rate-limit."""

    def __init__(self, message: str, *, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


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
    """Async LLM router: Azure OpenAI (v1) primary, Gemini & OpenRouter fallbacks, TPM & cooldown aware."""

    def __init__(
        self,
        *,
        azure_openai_endpoint: str | None = None,
        azure_openai_api_key: str | None = None,
        azure_openai_deployment: str | None = None,
        azure_openai_tpm: int | None = None,
        gemini_api_key: str | None = None,
        openrouter_api_key: str | None = None,
        gemini_model: str | None = None,
        openrouter_model: str | None = None,
        primary_provider: ProviderName = "azure_openai",
        fallback_provider: ProviderName | None = "gemini",
        timeout_seconds: float | None = None,
        max_retries_per_provider: int = 1,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self.azure_openai_endpoint = (
            settings.azure_openai_endpoint
            if azure_openai_endpoint is None
            else azure_openai_endpoint
        )
        self.azure_openai_api_key = (
            settings.azure_openai_api_key
            if azure_openai_api_key is None
            else azure_openai_api_key
        )
        self.azure_openai_deployment = (
            azure_openai_deployment or settings.azure_openai_deployment
        )
        self.azure_openai_tpm = (
            settings.azure_openai_tpm if azure_openai_tpm is None else azure_openai_tpm
        )
        self.azure_openai_rpm = settings.azure_openai_rpm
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

    def _is_configured(self, prov: ProviderName) -> bool:
        if prov == "azure_openai":
            return bool(self.azure_openai_endpoint and self.azure_openai_api_key)
        if prov == "gemini":
            return bool(self.gemini_api_key)
        return bool(self.openrouter_api_key)

    def _provider_chain(self, provider: ProviderName | None) -> list[ProviderName]:
        if provider is not None:
            return [provider]
        ordered: list[ProviderName] = [self.primary_provider]
        for cand in (self.fallback_provider, "azure_openai", "gemini", "openrouter"):
            if cand and cand not in ordered:
                ordered.append(cand)
        now = time.monotonic()
        configured = [p for p in ordered if self._is_configured(p)]
        if not configured:
            return ordered
        available = [p for p in configured if _EXHAUSTED_UNTIL.get(p, 0.0) <= now]
        return available if available else configured

    def _secrets(self) -> tuple[str, ...]:
        return (self.azure_openai_api_key, self.gemini_api_key, self.openrouter_api_key)

    def _raise_for_http_status(self, provider: ProviderName, resp: httpx.Response) -> None:
        code = resp.status_code
        snippet = _sanitize_text(resp.text[:300], self._secrets())
        if code in (401, 403):
            raise LLMAuthError(f"{provider} authentication failed (HTTP {code}).")
        if code == 429:
            raise LLMRateLimitError(
                f"{provider} rate limit exceeded (HTTP 429).",
                retry_after=_parse_retry_after(resp),
            )
        if code >= 500:
            raise LLMProviderUnavailableError(f"{provider} server error (HTTP {code}): {snippet}")
        if code == 400 and ("content_filter" in snippet.lower() or "content management policy" in snippet.lower()):
            raise LLMProviderUnavailableError(f"{provider} content filter triggered (HTTP 400); falling back.")
        if code >= 400:
            raise LLMError(f"{provider} request rejected (HTTP {code}): {snippet}")

    async def _acquire_quota(self, prov: str, est_tokens: int) -> tuple[float, int] | None:
        """Reserve TPM and RPM budget in a 60s sliding window, waiting smoothly if near quota."""
        rpm_limit = int(self.azure_openai_rpm * 0.9) if prov == "azure_openai" else (12 if prov == "gemini" else 18)
        tpm_limit = int(self.azure_openai_tpm * 0.9) if prov == "azure_openai" and self.azure_openai_tpm > 0 else 0
        lock = _get_quota_lock()

        while True:
            wait_s = 0.0
            async with lock:
                now = time.monotonic()
                rpm_q = _RPM_EVENTS.setdefault(prov, deque())
                while rpm_q and now - rpm_q[0] >= 60.0:
                    rpm_q.popleft()
                if prov == "azure_openai":
                    while _TPM_EVENTS and now - _TPM_EVENTS[0][0] >= 60.0:
                        _TPM_EVENTS.popleft()

                if rpm_limit > 0 and len(rpm_q) >= rpm_limit:
                    wait_s = max(wait_s, 60.0 - (now - rpm_q[0]) + 0.05)

                if tpm_limit > 0:
                    used_tok = sum(t for _, t in _TPM_EVENTS)
                    if used_tok + est_tokens > tpm_limit and _TPM_EVENTS:
                        # Wait until enough old token reservations expire
                        needed = (used_tok + est_tokens) - tpm_limit
                        acc = 0
                        for ts, tok in _TPM_EVENTS:
                            acc += tok
                            if acc >= needed:
                                wait_s = max(wait_s, 60.0 - (now - ts) + 0.05)
                                break

                if wait_s <= 0.0:
                    rpm_q.append(now)
                    if tpm_limit > 0:
                        entry = (now, est_tokens)
                        _TPM_EVENTS.append(entry)
                        return entry
                    return None

            await asyncio.sleep(min(wait_s, 15.0))

    async def _call_azure_openai(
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
    ) -> tuple[str, dict[str, int]]:
        if not self.azure_openai_api_key or not self.azure_openai_endpoint:
            raise LLMAuthError("AZURE_OPENAI_ENDPOINT or AZURE_OPENAI_API_KEY is not configured.")

        url = _resolve_azure_v1_url(self.azure_openai_endpoint)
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

        est_req = max(250, (len(prompt) + len(system_prompt or "")) // 3 + min(max_tokens, 2048))
        reserved = await self._acquire_quota("azure_openai", est_req)

        try:
            resp = await client.post(
                url,
                headers={
                    "api-key": self.azure_openai_api_key,
                    "Content-Type": "application/json",
                },
                json=payload,
                timeout=timeout,
            )
        except httpx.TimeoutException as exc:
            raise LLMTimeoutError(f"azure_openai timed out after {timeout}s.") from exc
        except httpx.HTTPError as exc:
            raise LLMProviderUnavailableError(
                f"azure_openai network error: {_sanitize_text(str(exc), self._secrets())}"
            ) from exc

        self._raise_for_http_status("azure_openai", resp)

        try:
            body = resp.json()
            text = (body["choices"][0]["message"]["content"] or "").strip()
            usage = body.get("usage") or {}
            token_stats = {
                "prompt_tokens": int(usage.get("prompt_tokens") or 0),
                "completion_tokens": int(usage.get("completion_tokens") or 0),
                "total_tokens": int(usage.get("total_tokens") or 0),
            }
            if token_stats["total_tokens"] > 0 and reserved is not None:
                # Reconcile pre-flight estimate with actual token usage
                async with _get_quota_lock():
                    try:
                        _TPM_EVENTS.remove(reserved)
                    except ValueError:
                        pass
                    _TPM_EVENTS.append((reserved[0], token_stats["total_tokens"]))
        except Exception as exc:
            raise LLMMalformedResponseError("azure_openai returned an unexpected response structure.") from exc

        if not text:
            raise LLMMalformedResponseError("azure_openai returned empty text.")
        return text, token_stats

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

        loop = asyncio.get_running_loop()
        if not hasattr(LLMRouter, "_loop_sems"):
            LLMRouter._loop_sems = weakref.WeakKeyDictionary()
        sem = LLMRouter._loop_sems.get(loop)
        if sem is None:
            sem = asyncio.Semaphore(max(1, settings.llm_max_concurrency))
            LLMRouter._loop_sems[loop] = sem

        async def _run(client: httpx.AsyncClient):
            nonlocal attempts, last_error
            async with sem:
                for idx, prov in enumerate(chain):
                    if prov == "azure_openai":
                        prov_model = model if (model and prov == (provider or self.primary_provider)) else self.azure_openai_deployment
                    elif prov == "gemini":
                        prov_model = model if (model and prov == (provider or self.primary_provider)) else self.gemini_model
                    else:
                        prov_model = model if (model and prov == (provider or self.primary_provider)) else self.openrouter_model

                    for retry in range(self.max_retries_per_provider + 1):
                        attempts += 1
                        req_t0 = time.perf_counter()
                        token_stats: dict[str, int] = {}
                        try:
                            if prov == "azure_openai":
                                raw, token_stats = await self._call_azure_openai(
                                    client,
                                    model=prov_model,
                                    prompt=prompt,
                                    system_prompt=system_prompt,
                                    temperature=temperature,
                                    max_tokens=max_tokens,
                                    json_schema=json_schema,
                                    timeout=timeout,
                                )
                            elif prov == "gemini":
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
                            req_ms = round((time.perf_counter() - req_t0) * 1000, 2)
                            _LOGGER.info(
                                "llm_call provider=%s model=%s latency_ms=%.2f tokens=%s",
                                prov,
                                prov_model,
                                req_ms,
                                token_stats.get("total_tokens", 0),
                            )
                            return raw, parsed, prov, prov_model, idx > 0
                        except LLMAuthError:
                            raise
                        except LLMRateLimitError as exc:
                            last_error = exc
                            ra = getattr(exc, "retry_after", None)
                            if retry < self.max_retries_per_provider and (ra is None or ra <= 65.0):
                                delay = min(ra + 0.25, 65.0) if ra is not None else 0.4 * (retry + 1)
                                await asyncio.sleep(delay)
                                continue
                            cooldown = max(ra or 0.0, 30.0)
                            _EXHAUSTED_UNTIL[prov] = time.monotonic() + cooldown
                            _LOGGER.warning(
                                "llm_provider_exhausted provider=%s cooldown_s=%.1f retry_after=%s",
                                prov,
                                cooldown,
                                ra,
                            )
                        except (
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

