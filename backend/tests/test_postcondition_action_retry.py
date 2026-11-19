"""后置操作执行的时序与重试边界测试。

后置操作只有一次 AI 规划机会时，弹框等异步界面可能晚于 XML 采集出现，
导致 not_found；但动作一旦下发就不能重试，避免 Confirm/Delete 重复执行。
"""

from types import SimpleNamespace

import pytest

import app.core.test_executor as test_executor_module
from app.core.test_executor import TestExecutor as ExecutorUnderTest


class _Logger:
    def info(self, *args, **kwargs):
        pass

    def debug(self, *args, **kwargs):
        pass

    def warning(self, *args, **kwargs):
        pass

    def error(self, *args, **kwargs):
        pass


class _DB:
    def __init__(self):
        self.commits = 0

    def commit(self):
        self.commits += 1

    def refresh(self, value):
        pass


def _step_record():
    return SimpleNamespace(
        status="running",
        error_message=None,
        main_screenshot_path=None,
    )


def _executor(ai_responses, execute_impl=None):
    executor = ExecutorUnderTest.__new__(ExecutorUnderTest)
    executor.ctx = SimpleNamespace(
        db=_DB(),
        logger=_Logger(),
        execution_device_id=1,
        device=SimpleNamespace(platform=SimpleNamespace(value="android")),
        execution=SimpleNamespace(app_language="english"),
        app=SimpleNamespace(name="App"),
        driver=SimpleNamespace(get_screenshot_as_bytes=lambda: b"png"),
    )
    calls = {"ai": [], "execute": [], "wait": [], "capture": 0}

    def fake_ai(**kwargs):
        calls["ai"].append(kwargs)
        return ai_responses[len(calls["ai"]) - 1]

    def default_execute(action):
        calls["execute"].append(action)
        return True

    executor.ai_service = SimpleNamespace(get_action_sync=fake_ai)
    executor.screenshot_service = SimpleNamespace(
        save_screenshot=lambda *args, **kwargs: "shot.png"
    )
    executor.ctx.executor = SimpleNamespace(
        execute=execute_impl or default_execute
    )

    def fake_capture():
        calls["capture"] += 1
        return "<xml/>"

    executor._capture_page_source = fake_capture
    executor._wait_for_page_stable = lambda **kwargs: calls["wait"].append(kwargs)
    executor._is_cancelled = lambda: False
    executor.calls = calls
    return executor


@pytest.fixture(autouse=True)
def _no_retry_delay(monkeypatch):
    monkeypatch.setattr(
        test_executor_module, "POSTCONDITION_ACTION_RETRY_DELAY", 0
    )


def test_retries_not_found_with_fresh_page_and_then_executes():
    executor = _executor(
        [
            {
                "status": "not_found",
                "action": "none",
                "reasoning": "当前XML未暴露Confirm或弹框控件",
            },
            {
                "status": "ready",
                "action": "click",
                "locator": {"strategy": "id", "value": "tv_confirm"},
            },
        ]
    )
    record = _step_record()

    assert executor._execute_postcondition_action("点击Confirm", record) is True

    assert len(executor.calls["ai"]) == 2
    assert executor.calls["capture"] == 2
    assert executor.calls["ai"][0]["previous_failure_feedback"] is None
    assert "not_found" in executor.calls["ai"][1]["previous_failure_feedback"]
    assert executor.calls["execute"] == [
        {
            "status": "ready",
            "action": "click",
            "locator": {"strategy": "id", "value": "tv_confirm"},
        }
    ]
    assert len(executor.calls["wait"]) == 1
    assert record.status == "success"
    assert record.main_screenshot_path == "shot.png"


def test_does_not_retry_after_action_was_sent():
    def execute_raises(action):
        raise RuntimeError("tap command failed")

    executor = _executor(
        [{
            "status": "ready",
            "action": "click",
            "locator": {"strategy": "id", "value": "tv_confirm"},
        }],
        execute_impl=execute_raises,
    )
    record = _step_record()

    assert executor._execute_postcondition_action("点击Confirm", record) is False

    assert len(executor.calls["ai"]) == 1
    assert record.status == "failed"
    assert "tap command failed" in record.error_message


def test_completed_without_action_skips_page_wait():
    executor = _executor(
        [{"status": "completed", "action": "none", "reasoning": "弹框已显示"}]
    )
    record = _step_record()

    assert executor._execute_postcondition_action("观察弹框", record) is True

    assert len(executor.calls["ai"]) == 1
    assert executor.calls["execute"] == [
        {"status": "completed", "action": "none", "reasoning": "弹框已显示"}
    ]
    assert executor.calls["wait"] == []
    assert record.status == "success"


def test_marks_failed_after_retry_exhausted():
    not_found = {
        "status": "not_found",
        "action": "none",
        "reasoning": "当前XML未暴露Confirm或弹框控件",
    }
    executor = _executor([not_found, not_found, not_found])
    record = _step_record()

    assert executor._execute_postcondition_action("点击Confirm", record) is False

    assert len(executor.calls["ai"]) == test_executor_module.POSTCONDITION_ACTION_MAX_ATTEMPTS
    assert executor.calls["execute"] == []
    assert record.status == "failed"
    assert "not_found" in record.error_message


def test_retries_empty_ai_response_without_executing():
    executor = _executor(
        [
            None,
            {
                "status": "ready",
                "action": "click",
                "locator": {"strategy": "id", "value": "tv_confirm"},
            },
        ]
    )
    record = _step_record()

    assert executor._execute_postcondition_action("点击Confirm", record) is True

    assert len(executor.calls["ai"]) == 2
    assert len(executor.calls["execute"]) == 1
    assert record.status == "success"
