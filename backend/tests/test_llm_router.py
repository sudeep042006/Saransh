import asyncio
import json
import httpx
from pydantic import BaseModel

from backend.services.providers.llm_router import (
    LLMAuthError,
    LLMMalformedResponseError,
    LLMRouter,
    get_llm_router,
)


class _FactSample(BaseModel):
    entity: str
    metric: str
    value: float
    unit: str


def test_unit_success_retry_fallback_and_errors():
    # 1. Primary (Gemini) rate-limits twice (1 retry), then falls back to OpenRouter structured JSON
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        if "generativelanguage.googleapis.com" in str(request.url):
            return httpx.Response(429, json={"error": "rate limited"})
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": '```json\n{"entity": "Acme", "metric": "Revenue", "value": 1250.0, "unit": "INR crore"}\n```'
                        }
                    }
                ]
            },
        )

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            router = LLMRouter(
                gemini_api_key="fake-gem-key",
                openrouter_api_key="fake-or-key",
                max_retries_per_provider=1,
                http_client=client,
            )
            res = await router.generate_structured("Extract revenue", _FactSample)
            assert res.provider == "openrouter"
            assert res.fallback_used is True
            assert res.attempts == 3  # 2 Gemini attempts + 1 OpenRouter attempt
            assert res.parsed.entity == "Acme" and res.parsed.value == 1250.0

    asyncio.run(run())

    # 2. Auth failure is never silently suppressed and never leaks API key
    def auth_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, text="bad key secret-gem-xyz")

    async def run_auth():
        async with httpx.AsyncClient(transport=httpx.MockTransport(auth_handler)) as client:
            router = LLMRouter(gemini_api_key="secret-gem-xyz", openrouter_api_key="", http_client=client)
            try:
                await router.generate_text("hello", provider="gemini")
                raise AssertionError("Expected LLMAuthError")
            except LLMAuthError as exc:
                assert "secret-gem-xyz" not in str(exc)

    asyncio.run(run_auth())

    # 3. Malformed JSON fails schema validation cleanly
    def bad_json_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"candidates": [{"content": {"parts": [{"text": '{"entity": "Acme"}'}]}}]},
        )

    async def run_bad_json():
        async with httpx.AsyncClient(transport=httpx.MockTransport(bad_json_handler)) as client:
            router = LLMRouter(
                gemini_api_key="k",
                openrouter_api_key="",
                fallback_provider=None,
                max_retries_per_provider=0,
                http_client=client,
            )
            try:
                await router.generate_structured("Extract", _FactSample, provider="gemini")
                raise AssertionError("Expected LLMMalformedResponseError")
            except LLMMalformedResponseError:
                pass

    asyncio.run(run_bad_json())


def run_live_api_tests():
    router = get_llm_router()

    async def run():
        # 1. Gemini text & structured
        gem_text = await router.generate_text(
            "Reply with exactly two words: Saransh ready.",
            provider="gemini",
            max_tokens=32,
        )
        gem_struct = await router.generate_structured(
            "Extract from text: 'Acme revenue was 1250 INR crore in FY2024.'",
            _FactSample,
            provider="gemini",
            max_tokens=256,
        )
        assert gem_struct.parsed.value == 1250.0

        # 2. OpenRouter free-tier text & structured
        or_text = await router.generate_text(
            "Reply with exactly two words: Saransh ready.",
            provider="openrouter",
            max_tokens=256,
        )
        await asyncio.sleep(1.5)
        or_struct = await router.generate_structured(
            "Extract from text: 'Acme revenue was 1250 INR crore in FY2024.'",
            _FactSample,
            provider="openrouter",
            max_tokens=1536,
        )
        assert or_struct.parsed.value == 1250.0

        return {
            "gemini_text": {"model": gem_text.model, "latency_ms": gem_text.latency_ms, "text": gem_text.text},
            "gemini_structured": {"model": gem_struct.model, "latency_ms": gem_struct.latency_ms, "parsed": gem_struct.parsed.model_dump()},
            "openrouter_text": {"model": or_text.model, "latency_ms": or_text.latency_ms, "text": or_text.text},
            "openrouter_structured": {"model": or_struct.model, "latency_ms": or_struct.latency_ms, "parsed": or_struct.parsed.model_dump()},
        }

    return json.dumps(asyncio.run(run()), indent=2)


if __name__ == "__main__":
    test_unit_success_retry_fallback_and_errors()
    print("ALL LLM ROUTER UNIT TESTS PASSED")
    live = run_live_api_tests()
    print("ALL LIVE LLM API TESTS PASSED")
    print(live)
