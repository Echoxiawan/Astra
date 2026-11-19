"""AI Provider 池的瞬时错误重试与切换测试。

旧实现只对“额度耗尽”切换 provider，429/5xx/timeout 会直接把步骤判死。
"""

from types import SimpleNamespace

import pytest

from app.services.ai_provider_pool import (
    AIProviderConfig,
    AIProviderHTTPError,
    AIProviderPool,
)


class NoShuffle:
    def shuffle(self, values):
        return None


class FakeRedis:
    def __init__(self):
        self.values = {}

    def get(self, key):
        return self.values.get(key)

    def set(self, key, value, ex=None):
        self.values[key] = value


def make_settings():
    return SimpleNamespace(
        OPENAI_CONFIGS="",
        OPENAI_API_KEY="legacy-key",
        OPENAI_API_BASE="https://legacy.example/v1",
        OPENAI_MODEL="legacy-model",
        REDIS_URL="redis://unused/0",
        AI_PROVIDER_EXHAUSTION_SCOPE="day",
        AI_PROVIDER_TIMEZONE="Asia/Shanghai",
        AI_PROVIDER_PLAN_TTL_SECONDS=86400,
    )


def make_provider(name):
    return AIProviderConfig(
        name=name,
        api_key=f"secret-{name}",
        base_url="https://gateway.example/v1",
        model="gpt-test",
        provider_id=f"provider-{name}",
    )


def make_pool(providers):
    return AIProviderPool(
        providers,
        settings_obj=make_settings(),
        redis_client=FakeRedis(),
        rng=NoShuffle(),
    )


@pytest.fixture(autouse=True)
def clear_fallback_state():
    AIProviderPool._fallback_exhausted_until.clear()
    yield
    AIProviderPool._fallback_exhausted_until.clear()


def test_rate_limit_retries_same_provider_then_succeeds(monkeypatch):
    monkeypatch.setattr("app.services.ai_provider_pool.time.sleep", lambda _: None)
    pool = make_pool([make_provider("first")])
    calls = []

    def operation(provider):
        calls.append(provider.name)
        if len(calls) == 1:
            raise AIProviderHTTPError(429, {"error": "rate limit exceeded"})
        return "ok"

    assert pool.execute(operation) == "ok"
    assert calls == ["first", "first"]


def test_transient_error_switches_to_next_provider():
    pool = make_pool([make_provider("first"), make_provider("second")])
    calls = []

    def operation(provider):
        calls.append(provider.name)
        if provider.name == "first":
            raise AIProviderHTTPError(503, {"error": "service unavailable"})
        return "ok"

    assert pool.execute(operation) == "ok"
    assert calls == ["first", "second"]


def test_non_transient_error_is_raised_without_switching():
    pool = make_pool([make_provider("first"), make_provider("second")])
    calls = []

    def operation(provider):
        calls.append(provider.name)
        raise ValueError("invalid request payload")

    with pytest.raises(ValueError, match="invalid request payload"):
        pool.execute(operation)
    assert calls == ["first"]


def test_all_transient_failures_raise_last_error():
    pool = make_pool([make_provider("first"), make_provider("second")])

    def operation(provider):
        raise AIProviderHTTPError(502, {"error": "bad gateway"})

    with pytest.raises(AIProviderHTTPError):
        pool.execute(operation)


def test_budget_exhaustion_still_switches_provider():
    pool = make_pool([make_provider("first"), make_provider("second")])

    def operation(provider):
        if provider.name == "first":
            raise RuntimeError("insufficient_quota: exceeded your current quota")
        return "ok"

    assert pool.execute(operation) == "ok"
