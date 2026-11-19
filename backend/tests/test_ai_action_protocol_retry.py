"""闭环单动作协议的纠错重试测试。

旧实现遇到模型返回数组时直接抛错，外层步骤重试仍使用同一 prompt 与
temperature=0，几乎必然复现同一违规。这里验证“改写 prompt 再试一次”。
"""

import pytest

from app.services.ai_service import AIService


def _service(monkeypatch, responses):
    service = AIService()
    iterator = iter(responses)
    monkeypatch.setattr(
        service,
        "_call_ai_api",
        lambda *args, **kwargs: next(iterator),
    )
    return service


def test_array_response_is_retried_with_protocol_feedback(monkeypatch):
    service = _service(
        monkeypatch,
        [
            '[{"status":"ready","action":"click","locator":{"strategy":"id","value":"login"}}]',
            '{"status":"completed","action":"none","reasoning":"done"}',
        ],
    )

    result = service.get_action_sync(
        "点击登录",
        "<hierarchy/>",
        "android",
        single_action_mode=True,
    )

    assert result["status"] == "completed"
    assert result["action"] == "none"


def test_array_response_after_retry_is_rejected(monkeypatch):
    service = _service(
        monkeypatch,
        [
            '[{"status":"ready","action":"click","locator":{"strategy":"id","value":"login"}}]',
            '[{"status":"ready","action":"click","locator":{"strategy":"id","value":"login"}}]',
        ],
    )

    with pytest.raises(ValueError, match="仍返回动作数组"):
        service.get_action_sync(
            "点击登录",
            "<hierarchy/>",
            "android",
            single_action_mode=True,
        )


def test_empty_protocol_retry_is_rejected(monkeypatch):
    service = _service(
        monkeypatch,
        [
            '[{"status":"ready","action":"click","locator":{"strategy":"id","value":"login"}}]',
            "",
        ],
    )

    with pytest.raises(ValueError, match="空响应"):
        service.get_action_sync(
            "点击登录",
            "<hierarchy/>",
            "android",
            single_action_mode=True,
        )
