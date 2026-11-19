import json
from datetime import datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from app.services.ai_service import AIService
from app.services.ai_provider_pool import (
    AIProviderConfig,
    AIProviderHTTPError,
    AIProviderPool,
    AllAIProvidersExhausted,
    load_ai_provider_configs,
)


class NoShuffle:
    def shuffle(self, values):
        return None


class FakeRedis:
    def __init__(self):
        self.values = {}
        self.writes = []

    def get(self, key):
        return self.values.get(key)

    def set(self, key, value, ex=None):
        self.values[key] = value
        self.writes.append((key, value, ex))


def make_settings(**overrides):
    defaults = {
        "OPENAI_CONFIGS": "",
        "OPENAI_API_KEY": "legacy-key",
        "OPENAI_API_BASE": "https://legacy.example/v1",
        "OPENAI_MODEL": "legacy-model",
        "REDIS_URL": "redis://unused/0",
        "AI_PROVIDER_EXHAUSTION_SCOPE": "day",
        "AI_PROVIDER_TIMEZONE": "Asia/Shanghai",
        "AI_PROVIDER_PLAN_TTL_SECONDS": 86400,
    }
    defaults.update(overrides)
    return SimpleNamespace(**defaults)


def make_provider(name, key):
    return AIProviderConfig(
        name=name,
        api_key=key,
        base_url="https://gateway.example/v1",
        model="gpt-test",
        provider_id=f"provider-{name}",
    )


@pytest.fixture(autouse=True)
def clear_fallback_state():
    AIProviderPool._fallback_exhausted_until.clear()
    yield
    AIProviderPool._fallback_exhausted_until.clear()


def test_loads_multiple_configs_and_inherits_defaults():
    settings_obj = make_settings(OPENAI_CONFIGS=json.dumps([
        {"name": "first", "api_key": "key-1"},
        {
            "name": "second",
            "api_key": "key-2",
            "base_url": "https://second.example/v1/",
            "model": "second-model",
        },
    ]))

    providers = load_ai_provider_configs(settings_obj)

    assert [provider.name for provider in providers] == ["first", "second"]
    assert providers[0].base_url == "https://legacy.example/v1"
    assert providers[0].model == "legacy-model"
    assert providers[1].base_url == "https://second.example/v1"
    assert providers[1].model == "second-model"
    assert "key-1" not in providers[0].provider_id


def test_legacy_single_config_remains_supported():
    providers = load_ai_provider_configs(make_settings())

    assert len(providers) == 1
    assert providers[0].name == "default"
    assert providers[0].api_key == "legacy-key"


def test_ai_service_defers_provider_validation_until_first_request(monkeypatch):
    """静态定位器校验等离线路径不应因为没有部署 API Key 而无法构造。"""
    service = AIService()
    monkeypatch.setattr(
        "app.services.ai_service.get_ai_provider_pool",
        lambda: (_ for _ in ()).throw(RuntimeError("缺少 AI 配置")),
    )

    service._validate_locator_only_actions({
        "action": "click",
        "locator": {"strategy": "xpath", "value": "//button"},
    })

    with pytest.raises(RuntimeError, match="缺少 AI 配置"):
        _ = service.provider_pool


def test_budget_exhaustion_switches_provider_and_is_shared_with_next_request():
    first = make_provider("first", "secret-one")
    second = make_provider("second", "secret-two")
    redis_client = FakeRedis()
    pool = AIProviderPool(
        [first, second],
        settings_obj=make_settings(),
        redis_client=redis_client,
        rng=NoShuffle(),
    )
    calls = []

    def operation(provider):
        calls.append(provider.name)
        if provider is first:
            raise AIProviderHTTPError(429, {"error": {"type": "budget_exceeded"}})
        return "ok"

    assert pool.execute(operation) == "ok"
    assert calls == ["first", "second"]
    assert redis_client.writes
    assert "secret-one" not in str(redis_client.writes)

    calls.clear()
    assert pool.execute(operation) == "ok"
    assert calls == ["second"]


def test_all_exhausted_raises_aggregate_error_without_secrets():
    providers = [make_provider("first", "secret-one"), make_provider("second", "secret-two")]
    pool = AIProviderPool(
        providers,
        settings_obj=make_settings(),
        redis_client=FakeRedis(),
        rng=NoShuffle(),
    )

    with pytest.raises(AllAIProvidersExhausted) as caught:
        pool.execute(lambda _: (_ for _ in ()).throw(
            RuntimeError("Budget has been exceeded")
        ))

    message = str(caught.value)
    assert "所有 AI 配置" in message
    assert "secret-one" not in message
    assert "secret-two" not in message


def test_normal_rate_limit_retries_and_switches_without_budget_mark(monkeypatch):
    """429 不进入额度熔断，但应短退避重试并切换下一家。"""
    monkeypatch.setattr("app.services.ai_provider_pool.time.sleep", lambda _: None)
    first = make_provider("first", "secret-one")
    second = make_provider("second", "secret-two")
    redis_client = FakeRedis()
    pool = AIProviderPool(
        [first, second],
        settings_obj=make_settings(),
        redis_client=redis_client,
        rng=NoShuffle(),
    )
    calls = []

    def operation(provider):
        calls.append(provider.name)
        raise AIProviderHTTPError(429, {"error": {"type": "rate_limit_exceeded"}})

    with pytest.raises(AIProviderHTTPError):
        pool.execute(operation)

    attempts_per_provider = AIProviderPool.MAX_RATE_LIMIT_RETRIES + 1
    assert calls == ["first"] * attempts_per_provider + ["second"] * attempts_per_provider
    # 普通限流不能被误记为“额度耗尽”。
    assert redis_client.writes == []


def test_day_scope_uses_shanghai_date_and_expires_after_midnight():
    provider = make_provider("first", "secret-one")
    fixed_now = datetime(2026, 9, 4, 23, 59, 30, tzinfo=ZoneInfo("Asia/Shanghai"))
    redis_client = FakeRedis()
    pool = AIProviderPool(
        [provider],
        settings_obj=make_settings(),
        redis_client=redis_client,
        rng=NoShuffle(),
        now_factory=lambda _: fixed_now,
    )

    pool.mark_exhausted(provider)

    key, _, ttl = redis_client.writes[0]
    assert ":day:2026-09-04:" in key
    assert ttl == 330


def test_plan_scope_uses_plan_id_and_without_id_falls_back_to_day():
    provider = make_provider("first", "secret-one")
    fixed_now = datetime(2026, 9, 4, 12, 0, tzinfo=ZoneInfo("Asia/Shanghai"))
    plan_pool = AIProviderPool(
        [provider],
        settings_obj=make_settings(AI_PROVIDER_EXHAUSTION_SCOPE="plan"),
        redis_client=FakeRedis(),
        plan_id_getter=lambda: "230",
        now_factory=lambda _: fixed_now,
    )
    fallback_pool = AIProviderPool(
        [provider],
        settings_obj=make_settings(AI_PROVIDER_EXHAUSTION_SCOPE="plan"),
        redis_client=FakeRedis(),
        plan_id_getter=lambda: "",
        now_factory=lambda _: fixed_now,
    )

    assert ":plan:230:" in plan_pool._key(provider)[0]
    assert ":day:2026-09-04:" in fallback_pool._key(provider)[0]


def test_redis_failure_falls_back_to_process_memory():
    provider = make_provider("first", "secret-one")

    def unavailable():
        raise ConnectionError("redis unavailable")

    pool = AIProviderPool(
        [provider],
        settings_obj=make_settings(),
        redis_factory=unavailable,
        rng=NoShuffle(),
    )
    calls = []

    with pytest.raises(AllAIProvidersExhausted):
        pool.execute(lambda selected: calls.append(selected.name) or (_ for _ in ()).throw(
            RuntimeError("budget_exceeded")
        ))

    assert calls == ["first"]
    with pytest.raises(AllAIProvidersExhausted):
        pool.execute(lambda selected: calls.append(selected.name))
    assert calls == ["first"]


@pytest.mark.asyncio
async def test_async_request_switches_after_budget_exhaustion():
    first = make_provider("first", "secret-one")
    second = make_provider("second", "secret-two")
    pool = AIProviderPool(
        [first, second],
        settings_obj=make_settings(),
        redis_client=FakeRedis(),
        rng=NoShuffle(),
    )
    calls = []

    async def operation(provider):
        calls.append(provider.name)
        if provider is first:
            raise RuntimeError("Budget has been exceeded")
        return "ok"

    assert await pool.execute_async(operation) == "ok"
    assert calls == ["first", "second"]


class ImmediatePool:
    def __init__(self, provider):
        self.provider = provider

    def execute(self, operation):
        return operation(self.provider)

    async def execute_async(self, operation):
        return await operation(self.provider)


def test_ai_service_sdk_request_uses_selected_provider(monkeypatch):
    provider = make_provider("selected", "selected-secret")
    service = AIService(provider_pool=ImmediatePool(provider))
    captured = {}

    class FakeCompletions:
        def create(self, **kwargs):
            captured.update(kwargs)
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content="ok"))],
                usage=SimpleNamespace(total_tokens=3),
            )

    fake_client = SimpleNamespace(
        chat=SimpleNamespace(completions=FakeCompletions())
    )
    monkeypatch.setattr(service, "_get_client", lambda selected: fake_client)

    assert service._call_ai_api("测试", temperature=0.2) == "ok"
    assert captured["model"] == "gpt-test"
    assert captured["temperature"] == 0.2


def test_sdk_budget_error_is_not_retried_as_parameter_compatibility(monkeypatch):
    first = make_provider("first", "secret-one")
    second = make_provider("second", "secret-two")
    pool = AIProviderPool(
        [first, second],
        settings_obj=make_settings(),
        redis_client=FakeRedis(),
        rng=NoShuffle(),
    )
    service = AIService(provider_pool=pool)
    calls = []

    class FakeCompletions:
        def __init__(self, provider):
            self.provider = provider

        def create(self, **kwargs):
            calls.append(self.provider.name)
            if self.provider is first:
                raise RuntimeError(
                    "Budget has been exceeded; request contained temperature"
                )
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content="ok"))],
                usage=None,
            )

    def client_for(provider):
        return SimpleNamespace(
            chat=SimpleNamespace(completions=FakeCompletions(provider))
        )

    monkeypatch.setattr(service, "_get_client", client_for)

    assert service._call_ai_api("测试", temperature=0.2) == "ok"
    assert calls == ["first", "second"]


def test_sync_http_request_uses_selected_provider(monkeypatch):
    provider = make_provider("selected", "selected-secret")
    service = AIService(provider_pool=ImmediatePool(provider))
    captured = {}

    class FakeResponse:
        status_code = 200

        @staticmethod
        def json():
            return {"choices": [{"message": {"content": "ok"}}]}

    class FakeClient:
        def __init__(self, **kwargs):
            captured["timeout"] = kwargs["timeout"]

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return None

        def post(self, url, **kwargs):
            captured.update(url=url, **kwargs)
            return FakeResponse()

    monkeypatch.setattr("app.services.ai_service.httpx.Client", FakeClient)

    result = service._post_chat_completions_sync(
        [{"role": "user", "content": "测试"}],
        max_tokens=123,
        temperature=0.1,
        timeout=9.0,
    )

    assert result["choices"][0]["message"]["content"] == "ok"
    assert captured["url"] == "https://gateway.example/v1/chat/completions"
    assert captured["headers"]["Authorization"] == "Bearer selected-secret"
    assert captured["json"]["model"] == "gpt-test"


@pytest.mark.asyncio
async def test_async_http_request_uses_selected_provider(monkeypatch):
    provider = make_provider("selected", "selected-secret")
    service = AIService(provider_pool=ImmediatePool(provider))
    captured = {}

    class FakeResponse:
        status_code = 200

        @staticmethod
        def json():
            return {"choices": [{"message": {"content": "ok"}}]}

    class FakeAsyncClient:
        def __init__(self, **kwargs):
            captured["timeout"] = kwargs["timeout"]

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return None

        async def post(self, url, **kwargs):
            captured.update(url=url, **kwargs)
            return FakeResponse()

    monkeypatch.setattr("app.services.ai_service.httpx.AsyncClient", FakeAsyncClient)

    result = await service._post_chat_completions_async(
        [{"role": "user", "content": "测试"}],
        max_tokens=123,
        temperature=0.1,
        timeout=9.0,
    )

    assert result["choices"][0]["message"]["content"] == "ok"
    assert captured["url"] == "https://gateway.example/v1/chat/completions"
    assert captured["headers"]["Authorization"] == "Bearer selected-secret"
    assert captured["json"]["model"] == "gpt-test"
