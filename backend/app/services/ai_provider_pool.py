"""AI 提供方配置池与额度耗尽熔断。"""

from __future__ import annotations

import asyncio
import hashlib
import json
import math
import random
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import lru_cache
from typing import Any, Awaitable, Callable, Iterable, Optional, TypeVar
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.config import settings
from app.core.logger import get_current_plan_execution_id, get_logger

logger = get_logger()
T = TypeVar("T")


class AIProviderConfigurationError(ValueError):
    """AI 提供方配置不合法。"""


class AllAIProvidersExhausted(RuntimeError):
    """当前周期内所有 AI 配置均已达到额度上限。"""


class AIProviderHTTPError(RuntimeError):
    """保存 HTTP 错误结构，但不在异常文本中暴露响应正文。"""

    def __init__(self, status_code: int, response_body: Any):
        super().__init__(f"AI API 请求失败，HTTP 状态码 {status_code}")
        self.status_code = status_code
        self.response_body = response_body


@dataclass(frozen=True)
class AIProviderConfig:
    name: str
    api_key: str
    base_url: str
    model: str
    provider_id: str


def _provider_id(api_key: str, base_url: str) -> str:
    # 同一网关的同一密钥通常共享额度，不同模型也应共用熔断状态。
    source = f"{base_url.rstrip('/').lower()}\0{api_key}".encode("utf-8")
    return hashlib.sha256(source).hexdigest()[:24]


def load_ai_provider_configs(settings_obj=settings) -> tuple[AIProviderConfig, ...]:
    """解析多组配置，未配置时兼容原有单组 OPENAI_* 环境变量。"""
    raw_configs = (getattr(settings_obj, "OPENAI_CONFIGS", "") or "").strip()
    if raw_configs:
        try:
            items = json.loads(raw_configs)
        except json.JSONDecodeError as exc:
            raise AIProviderConfigurationError(
                f"OPENAI_CONFIGS 不是有效 JSON：第 {exc.lineno} 行第 {exc.colno} 列"
            ) from exc
        if not isinstance(items, list) or not items:
            raise AIProviderConfigurationError("OPENAI_CONFIGS 必须是非空 JSON 数组")
    else:
        items = [{
            "name": "default",
            "api_key": getattr(settings_obj, "OPENAI_API_KEY", ""),
            "base_url": getattr(settings_obj, "OPENAI_API_BASE", ""),
            "model": getattr(settings_obj, "OPENAI_MODEL", ""),
        }]

    default_base = (
        getattr(settings_obj, "OPENAI_API_BASE", "") or "https://api.openai.com/v1"
    ).rstrip("/")
    default_model = getattr(settings_obj, "OPENAI_MODEL", "") or "gpt-5.1"
    providers: list[AIProviderConfig] = []
    names: set[str] = set()

    for index, item in enumerate(items, start=1):
        if not isinstance(item, dict):
            raise AIProviderConfigurationError(f"OPENAI_CONFIGS 第 {index} 项必须是对象")
        name = str(item.get("name") or f"provider-{index}").strip()
        api_key = str(item.get("api_key") or item.get("key") or "").strip()
        base_url = str(
            item.get("base_url") or item.get("api_base") or default_base
        ).strip().rstrip("/")
        model = str(item.get("model") or default_model).strip()
        if not api_key:
            raise AIProviderConfigurationError(f"AI 配置 {name!r} 缺少 api_key")
        if not base_url:
            raise AIProviderConfigurationError(f"AI 配置 {name!r} 缺少 base_url")
        if not model:
            raise AIProviderConfigurationError(f"AI 配置 {name!r} 缺少 model")
        if name in names:
            raise AIProviderConfigurationError(f"AI 配置名称重复：{name}")
        names.add(name)
        providers.append(AIProviderConfig(
            name=name,
            api_key=api_key,
            base_url=base_url,
            model=model,
            provider_id=_provider_id(api_key, base_url),
        ))
    return tuple(providers)


def _error_fragments(error: BaseException) -> Iterable[str]:
    """提取 SDK/HTTP 错误字段，仅用于分类，调用方不得记录返回内容。"""
    yield str(error)
    for attribute in ("code", "type", "body", "response_body"):
        value = getattr(error, attribute, None)
        if value is not None:
            try:
                yield json.dumps(value, ensure_ascii=False, default=str)
            except (TypeError, ValueError):
                yield str(value)
    response = getattr(error, "response", None)
    if response is not None:
        for attribute in ("text", "content"):
            value = getattr(response, attribute, None)
            if value:
                yield str(value)


def is_budget_exhausted_error(error: BaseException) -> bool:
    """严格识别额度耗尽；普通 rate_limit_exceeded 不进入周期熔断。"""
    message = " ".join(_error_fragments(error)).lower()
    return any(marker in message for marker in (
        "budget_exceeded",
        "budget has been exceeded",
        "budget limit has been exceeded",
        "insufficient_quota",
        "exceeded your current quota",
        "quota has been exceeded",
        "quota exceeded",
    ))


def _status_code(error: BaseException) -> Optional[int]:
    """从 SDK/httpx 异常中提取 HTTP 状态码。"""
    for attribute in ("status_code", "code"):
        value = getattr(error, attribute, None)
        if isinstance(value, int):
            return value
        if isinstance(value, str) and value.isdigit():
            return int(value)
    response = getattr(error, "response", None)
    if response is not None:
        value = getattr(response, "status_code", None)
        if isinstance(value, int):
            return value
    return None


def is_rate_limit_error(error: BaseException) -> bool:
    """识别 429 限流；这类错误值得短退避重试或切换到下一家。"""
    if _status_code(error) == 429:
        return True
    message = " ".join(_error_fragments(error)).lower()
    return any(marker in message for marker in (
        "rate limit",
        "rate_limit",
        "too many requests",
        "requests per minute",
        "http 429",
        "status code 429",
    ))


def is_transient_error(error: BaseException) -> bool:
    """识别可直接切换 provider 的瞬时网关/网络错误。"""
    if _status_code(error) in {500, 502, 503, 504}:
        return True
    message = " ".join(_error_fragments(error)).lower()
    return any(marker in message for marker in (
        "timeout",
        "timed out",
        "connection reset",
        "connection refused",
        "connection aborted",
        "econnreset",
        "socket hang up",
        "temporarily unavailable",
        "overloaded",
        "bad gateway",
        "service unavailable",
        "gateway timeout",
        "http 502",
        "http 503",
        "http 504",
        "status code 502",
        "status code 503",
        "status code 504",
    ))


class AIProviderPool:
    """随机调度可用配置，并跨进程共享额度耗尽状态。"""

    # 429 限流时同一 provider 的短退避重试次数与间隔。
    MAX_RATE_LIMIT_RETRIES = 2
    RATE_LIMIT_BACKOFF_SECONDS = (1.0, 2.0)

    _fallback_lock = threading.RLock()
    _fallback_exhausted_until: dict[str, float] = {}

    def __init__(
        self,
        providers: Optional[Iterable[AIProviderConfig]] = None,
        *,
        settings_obj=settings,
        redis_client: Any = None,
        redis_factory: Optional[Callable[[], Any]] = None,
        rng: Optional[random.Random] = None,
        now_factory: Optional[Callable[[ZoneInfo], datetime]] = None,
        plan_id_getter: Callable[[], str] = get_current_plan_execution_id,
    ):
        self.settings = settings_obj
        self.providers = tuple(providers or load_ai_provider_configs(settings_obj))
        if not self.providers:
            raise AIProviderConfigurationError("至少需要一组 AI 配置")
        self._rng = rng or random.SystemRandom()
        self._now_factory = now_factory or (lambda timezone: datetime.now(timezone))
        self._plan_id_getter = plan_id_getter
        self._redis = redis_client
        self._redis_factory = redis_factory or self._default_redis_factory
        self._redis_retry_after = 0.0
        self._redis_warning_emitted = False
        try:
            self._timezone = ZoneInfo(
                getattr(settings_obj, "AI_PROVIDER_TIMEZONE", "Asia/Shanghai")
            )
        except ZoneInfoNotFoundError as exc:
            raise AIProviderConfigurationError(
                f"无效的 AI_PROVIDER_TIMEZONE：{getattr(settings_obj, 'AI_PROVIDER_TIMEZONE', '')}"
            ) from exc

    def _default_redis_factory(self):
        import redis

        return redis.from_url(
            self.settings.REDIS_URL,
            decode_responses=True,
            socket_connect_timeout=2,
            socket_timeout=2,
        )

    def _redis_client(self):
        if self._redis is not None:
            return self._redis
        if time.monotonic() < self._redis_retry_after:
            return None
        try:
            self._redis = self._redis_factory()
            self._redis_warning_emitted = False
            return self._redis
        except Exception as exc:
            self._handle_redis_error("连接", exc)
            return None

    def _handle_redis_error(self, operation: str, error: Exception) -> None:
        self._redis = None
        self._redis_retry_after = time.monotonic() + 30
        if not self._redis_warning_emitted:
            logger.warning(
                "AI 额度状态 Redis %s失败，暂时降级为进程内状态：%s",
                operation,
                type(error).__name__,
            )
            self._redis_warning_emitted = True

    def _scope_and_ttl(self) -> tuple[str, int]:
        now = self._now_factory(self._timezone)
        scope = str(
            getattr(self.settings, "AI_PROVIDER_EXHAUSTION_SCOPE", "day")
        ).strip().lower()
        if scope == "plan":
            plan_id = str(self._plan_id_getter() or "").strip()
            if plan_id:
                ttl = max(
                    60,
                    int(getattr(self.settings, "AI_PROVIDER_PLAN_TTL_SECONDS", 86400)),
                )
                return f"plan:{plan_id}", ttl
        next_midnight = (now + timedelta(days=1)).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        ttl = max(60, math.ceil((next_midnight - now).total_seconds()) + 300)
        return f"day:{now.date().isoformat()}", ttl

    def _key(self, provider: AIProviderConfig) -> tuple[str, int]:
        scope, ttl = self._scope_and_ttl()
        return f"ai:provider:budget_exhausted:{scope}:{provider.provider_id}", ttl

    @classmethod
    def _fallback_get(cls, key: str) -> bool:
        now = time.time()
        with cls._fallback_lock:
            expires_at = cls._fallback_exhausted_until.get(key, 0)
            if expires_at <= now:
                cls._fallback_exhausted_until.pop(key, None)
                return False
            return True

    @classmethod
    def _fallback_set(cls, key: str, ttl: int) -> None:
        with cls._fallback_lock:
            cls._fallback_exhausted_until[key] = time.time() + ttl

    def is_exhausted(self, provider: AIProviderConfig) -> bool:
        key, _ = self._key(provider)
        # Redis 写入失败后，本进程的标记仍必须完整存活到周期结束；不能因
        # Redis 提前恢复且没有该键，就重新选择已经确认耗尽的配置。
        if self._fallback_get(key):
            return True
        client = self._redis_client()
        if client is not None:
            try:
                return bool(client.get(key))
            except Exception as exc:
                self._handle_redis_error("读取", exc)
        return self._fallback_get(key)

    def mark_exhausted(self, provider: AIProviderConfig) -> None:
        key, ttl = self._key(provider)
        self._fallback_set(key, ttl)
        client = self._redis_client()
        if client is not None:
            try:
                client.set(key, "1", ex=ttl)
            except Exception as exc:
                self._handle_redis_error("写入", exc)
        logger.warning(
            "AI 配置 %s 已达到额度上限，本周期内停止选择该配置", provider.name
        )

    def _shuffled_providers(self) -> list[AIProviderConfig]:
        candidates = list(self.providers)
        self._rng.shuffle(candidates)
        return candidates

    def execute(self, operation: Callable[[AIProviderConfig], T]) -> T:
        attempted = 0
        budget_failures = 0
        last_error: Optional[BaseException] = None
        for provider in self._shuffled_providers():
            if self.is_exhausted(provider):
                continue
            attempted += 1
            for retry_index in range(self.MAX_RATE_LIMIT_RETRIES + 1):
                try:
                    return operation(provider)
                except Exception as exc:
                    last_error = exc
                    if is_budget_exhausted_error(exc):
                        self.mark_exhausted(provider)
                        budget_failures += 1
                        break
                    if is_rate_limit_error(exc):
                        if retry_index < self.MAX_RATE_LIMIT_RETRIES:
                            delay = self.RATE_LIMIT_BACKOFF_SECONDS[
                                min(retry_index, len(self.RATE_LIMIT_BACKOFF_SECONDS) - 1)
                            ]
                            logger.warning(
                                "AI 配置 %s 触发限流，%.1fs 后重试（%s/%s）",
                                provider.name, delay,
                                retry_index + 1, self.MAX_RATE_LIMIT_RETRIES,
                            )
                            time.sleep(delay)
                            continue
                        # 重试耗尽后切换到下一家，而不是直接把步骤判死。
                        break
                    if is_transient_error(exc):
                        logger.warning(
                            "AI 配置 %s 不可用（%s），切换下一家",
                            provider.name, type(exc).__name__,
                        )
                        break
                    raise

        if attempted == 0 or budget_failures == attempted:
            raise AllAIProvidersExhausted(
                "所有 AI 配置均已达到额度上限（均已被共享状态标记），请等待额度周期重置"
            )
        if last_error is not None:
            raise last_error
        raise AllAIProvidersExhausted("没有可用的 AI 配置")

    async def execute_async(
        self, operation: Callable[[AIProviderConfig], Awaitable[T]]
    ) -> T:
        attempted = 0
        budget_failures = 0
        last_error: Optional[BaseException] = None
        for provider in self._shuffled_providers():
            if await asyncio.to_thread(self.is_exhausted, provider):
                continue
            attempted += 1
            for retry_index in range(self.MAX_RATE_LIMIT_RETRIES + 1):
                try:
                    return await operation(provider)
                except Exception as exc:
                    last_error = exc
                    if is_budget_exhausted_error(exc):
                        await asyncio.to_thread(self.mark_exhausted, provider)
                        budget_failures += 1
                        break
                    if is_rate_limit_error(exc):
                        if retry_index < self.MAX_RATE_LIMIT_RETRIES:
                            delay = self.RATE_LIMIT_BACKOFF_SECONDS[
                                min(retry_index, len(self.RATE_LIMIT_BACKOFF_SECONDS) - 1)
                            ]
                            logger.warning(
                                "AI 配置 %s 触发限流，%.1fs 后重试（%s/%s）",
                                provider.name, delay,
                                retry_index + 1, self.MAX_RATE_LIMIT_RETRIES,
                            )
                            await asyncio.sleep(delay)
                            continue
                        break
                    if is_transient_error(exc):
                        logger.warning(
                            "AI 配置 %s 不可用（%s），切换下一家",
                            provider.name, type(exc).__name__,
                        )
                        break
                    raise

        if attempted == 0 or budget_failures == attempted:
            raise AllAIProvidersExhausted(
                "所有 AI 配置均已达到额度上限（均已被共享状态标记），请等待额度周期重置"
            )
        if last_error is not None:
            raise last_error
        raise AllAIProvidersExhausted("没有可用的 AI 配置")


@lru_cache(maxsize=1)
def get_ai_provider_pool() -> AIProviderPool:
    return AIProviderPool()
