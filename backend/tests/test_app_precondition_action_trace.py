from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app.core.app_precondition_executor import (
    AppPreconditionExecutor,
    PreconditionContext,
)
from app.core.test_executor import TestExecutor as AppiumTestExecutor


class _Logger:
    def info(self, *args, **kwargs):
        pass

    def error(self, *args, **kwargs):
        pass

    def warning(self, *args, **kwargs):
        pass


def test_execute_all_sets_trace_context_for_each_actual_precondition_step(monkeypatch):
    contexts = []
    context = PreconditionContext(
        db=SimpleNamespace(),
        driver=SimpleNamespace(),
        executor=SimpleNamespace(),
        ai_service=SimpleNamespace(),
        app=SimpleNamespace(id=1, name="测试应用"),
        app_version=SimpleNamespace(),
        device=SimpleNamespace(id=2),
        platform="ios",
        bundle_id="com.example.app",
        app_language="arabic",
        logger=_Logger(),
        action_context_setter=contexts.append,
    )
    executor = AppPreconditionExecutor(context)
    monkeypatch.setattr(executor, "_execute_step", lambda step: True)
    monkeypatch.setattr(executor, "_wait_for_page_stable", lambda **kwargs: None)

    assert executor.execute_all(["处理权限弹窗", "切换语言"]) is True
    assert contexts == [
        {
            "phase": "app_precondition",
            "step_order": 1,
            "step_action": "处理权限弹窗",
            "expected_result": None,
            "expected_image_url": None,
        },
        {
            "phase": "app_precondition",
            "step_order": 2,
            "step_action": "切换语言",
            "expected_result": None,
            "expected_image_url": None,
        },
    ]


def test_click_precondition_rejects_wait_action_and_does_not_cache(monkeypatch):
    cache = SimpleNamespace(
        get_cache=lambda **kwargs: None,
        save_cache=lambda **kwargs: (_ for _ in ()).throw(
            AssertionError("语义不匹配的动作不应缓存")
        ),
    )
    context = PreconditionContext(
        db=SimpleNamespace(),
        driver=SimpleNamespace(),
        executor=SimpleNamespace(execute=lambda action: True),
        ai_service=SimpleNamespace(),
        app=SimpleNamespace(id=1, name="测试应用"),
        app_version=SimpleNamespace(),
        device=SimpleNamespace(id=2),
        platform="android",
        bundle_id="com.example.app",
        logger=_Logger(),
    )
    executor = AppPreconditionExecutor(context)
    executor.cache_service = cache
    monkeypatch.setattr(executor, "_call_ai", lambda step: {
        "action": "wait",
        "reasoning": "当前是锁屏，未点击 Log in",
    })
    monkeypatch.setattr("app.core.app_precondition_executor.time.sleep", lambda _: None)

    assert executor._execute_step("找到Log in按钮点击") is False
    assert executor._is_critical_step("找到Log in按钮点击") is True


def test_click_precondition_accepts_click_action():
    assert AppPreconditionExecutor._action_matches_step_intent(
        "找到Log in按钮点击",
        {"action": "click", "locator": {"strategy": "id", "value": "login"}},
    ) is True


def test_click_precondition_rejects_popup_close_click():
    assert AppPreconditionExecutor._action_matches_step_intent(
        "找到Log in按钮点击",
        {
            "action": "click",
            "locator": {"strategy": "id", "value": "permission_deny"},
            "is_closing_popup": True,
        },
    ) is False


def test_popup_close_reidentifies_and_executes_business_action(monkeypatch):
    executed = []
    saved = []
    responses = iter([
        {
            "action": "click",
            "locator": {"strategy": "id", "value": "permission_deny"},
            "is_closing_popup": True,
        },
        {
            "action": "click",
            "locator": {"strategy": "id", "value": "login"},
            "is_closing_popup": False,
        },
    ])
    cache = SimpleNamespace(
        get_cache=lambda **kwargs: None,
        save_cache=lambda **kwargs: saved.append(kwargs),
    )
    context = PreconditionContext(
        db=SimpleNamespace(),
        driver=SimpleNamespace(),
        executor=SimpleNamespace(execute=lambda action: executed.append(action) or True),
        ai_service=SimpleNamespace(),
        app=SimpleNamespace(id=1, name="测试应用"),
        app_version=SimpleNamespace(),
        device=SimpleNamespace(id=2),
        platform="android",
        bundle_id="com.example.app",
        logger=_Logger(),
    )
    executor = AppPreconditionExecutor(context)
    executor.cache_service = cache
    monkeypatch.setattr(executor, "_call_ai", lambda step: next(responses))
    monkeypatch.setattr(executor, "_wait_for_page_stable", lambda **kwargs: None)

    assert executor._execute_step("找到Log in按钮点击") is True
    assert [item["locator"]["value"] for item in executed] == [
        "permission_deny",
        "login",
    ]
    assert saved[0]["action_data"]["locator"]["value"] == "login"


def test_invalid_cached_wait_is_deleted_before_ai_reidentifies_click(monkeypatch):
    deleted = []
    saved = []
    executed = []
    cache = SimpleNamespace(
        get_cache=lambda **kwargs: {"action": "wait", "duration_ms": 1000},
        delete_cache=lambda *args: deleted.append(args),
        save_cache=lambda **kwargs: saved.append(kwargs),
    )
    context = PreconditionContext(
        db=SimpleNamespace(),
        driver=SimpleNamespace(),
        executor=SimpleNamespace(execute=lambda action: executed.append(action) or True),
        ai_service=SimpleNamespace(),
        app=SimpleNamespace(id=1, name="测试应用"),
        app_version=SimpleNamespace(),
        device=SimpleNamespace(id=2),
        platform="android",
        bundle_id="com.example.app",
        logger=_Logger(),
    )
    executor = AppPreconditionExecutor(context)
    executor.cache_service = cache
    click = {"action": "click", "locator": {"strategy": "id", "value": "login"}}
    monkeypatch.setattr(executor, "_call_ai", lambda step: click)
    monkeypatch.setattr(executor, "_wait_for_page_stable", lambda **kwargs: None)

    assert executor._execute_step("找到Log in按钮点击") is True
    assert deleted == [(1, "android", 2, "找到Log in按钮点击")]
    assert executed == [click]
    assert saved[0]["action_data"] == click


def _build_test_executor_for_language_switch(ai_result):
    executor = AppiumTestExecutor.__new__(AppiumTestExecutor)
    executor.ctx = SimpleNamespace(
        execution=SimpleNamespace(
            app_language="arabic",
            app_default_language="english",
        ),
        execution_device_id=10,
        device=SimpleNamespace(
            platform=SimpleNamespace(value="ios"),
        ),
        app=SimpleNamespace(name="测试应用"),
        driver=SimpleNamespace(
            get_page_source=lambda: "<App/>",
            get_screenshot_as_bytes=lambda: b"image",
        ),
        executor=None,
        logger=_Logger(),
        action_trace=[],
        action_trace_context={
            "phase": "system_precondition",
            "step_order": None,
            "step_action": None,
        },
    )
    executor._post_session_precondition_steps = ["处理权限弹窗"]
    executor.screenshot_service = SimpleNamespace(
        save_screenshot=lambda *args, **kwargs: "/tmp/language.png",
    )
    executor.ai_service = SimpleNamespace(
        get_action_sync=lambda **kwargs: ai_result,
    )

    def execute(action):
        executor.ctx.action_trace.append({
            **executor.ctx.action_trace_context,
            "action": dict(action),
        })
        return True

    executor.ctx.executor = SimpleNamespace(execute=execute)
    return executor


def test_built_in_language_switch_records_only_the_executed_element_action(monkeypatch):
    monkeypatch.setattr("app.core.test_executor.time.sleep", lambda seconds: None)
    action = {
        "action": "click",
        "locator": {
            "strategy": "accessibility_id",
            "value": "العربية",
        },
    }
    executor = _build_test_executor_for_language_switch(action)

    executor._execute_language_switch_if_needed()

    assert executor.ctx.action_trace == [
        {
            "phase": "app_precondition",
            "step_order": 2,
            "step_action": "切换应用语言为العربية",
            "expected_result": None,
            "expected_image_url": None,
            "action": action,
        }
    ]
    assert executor.ctx.action_trace_context["phase"] == "system_precondition"


def test_built_in_language_check_does_not_create_an_unexecuted_script_step(monkeypatch):
    monkeypatch.setattr("app.core.test_executor.time.sleep", lambda seconds: None)
    executor = _build_test_executor_for_language_switch({
        "action": "none",
        "reasoning": "当前页面内容已是目标语言",
    })

    executor._execute_language_switch_if_needed()

    assert executor.ctx.action_trace == []
    assert executor.ctx.action_trace_context["phase"] == "system_precondition"


def test_case_precondition_delegates_to_shared_closed_loop_executor(monkeypatch):
    case = SimpleNamespace(id=31, title="登录前置")
    step = SimpleNamespace(
        id=41,
        step_order=1,
        action="输入验证码777",
        expected_result=None,
        expected_image_url=None,
    )

    class _Query:
        def __init__(self, model):
            self.model = model

        def filter(self, *args):
            return self

        def order_by(self, *args):
            return self

        def first(self):
            return case

        def all(self):
            return [step]

    class _DB:
        def query(self, model):
            return _Query(model)

        def add(self, value):
            self.added = value

        def commit(self):
            pass

        def refresh(self, value):
            pass

    executor = AppiumTestExecutor.__new__(AppiumTestExecutor)
    executor.ctx = SimpleNamespace(
        db=_DB(),
        execution_device_id=10,
        execution=SimpleNamespace(app_language="english"),
        exec_device=SimpleNamespace(),
        device=SimpleNamespace(id=2, platform=SimpleNamespace(value="ios")),
        test_case=None,
        app=SimpleNamespace(name="测试应用"),
        driver=SimpleNamespace(
            is_session_valid=lambda: True,
            get_screenshot_as_bytes=lambda: b"image",
        ),
        executor=SimpleNamespace(),
        logger=_Logger(),
        action_trace=[],
        action_trace_context={},
    )
    executor.screenshot_service = SimpleNamespace(
        save_screenshot=lambda *args, **kwargs: "/tmp/precondition.png"
    )
    executor.ai_service = SimpleNamespace(
        get_action_sync=Mock(side_effect=AssertionError("不得调用旧的一次性动作分支"))
    )
    executor.step_runner = SimpleNamespace(
        _is_cancelled=Mock(return_value=False),
        _execute_action=Mock(return_value=(True, [{"action": "tap"}])),
        completed_declared_input_transaction=Mock(return_value=None),
    )
    monkeypatch.setattr(executor, "_capture_page_source", lambda: "<App/>")
    monkeypatch.setattr(
        executor, "_execute_condition_system_step", lambda *args: None
    )

    executor._execute_case_as_precondition(31, phase="case_precondition")

    executor.step_runner._execute_action.assert_called_once()
    call = executor.step_runner._execute_action.call_args
    assert call.args[0] is step
    assert call.args[1] == "<App/>"
    assert call.kwargs["previous_failure_feedback"] is None
    executor.ai_service.get_action_sync.assert_not_called()
    assert executor.ctx.db.added.status == "success"


@pytest.mark.parametrize(
    ("assertion_results", "should_succeed"),
    [
        (
            [
                {"passed": False, "reason": "页面仍在切换"},
                {"passed": True, "reason": "已进入主页"},
            ],
            True,
        ),
        (
            [
                {"passed": False, "reason": "仍停留在输入页面"},
                {"passed": False, "reason": "仍停留在输入页面"},
                {"passed": False, "reason": "仍停留在输入页面"},
            ],
            False,
        ),
    ],
)
def test_complete_input_precondition_polls_assertion_without_replaying_action(
    monkeypatch, assertion_results, should_succeed
):
    case = SimpleNamespace(id=32, title="登录前置")
    step = SimpleNamespace(
        id=42,
        step_order=1,
        action="验证码输入111111",
        expected_result="登录成功",
        expected_image_url=None,
    )

    class _Query:
        def first(self):
            return case

        def all(self):
            return [step]

        def filter(self, *args):
            return self

        def order_by(self, *args):
            return self

    class _DB:
        def query(self, model):
            return _Query()

        def add(self, value):
            self.added = value

        def commit(self):
            pass

        def refresh(self, value):
            pass

    executor = AppiumTestExecutor.__new__(AppiumTestExecutor)
    executor.ctx = SimpleNamespace(
        db=_DB(),
        execution_device_id=10,
        execution=SimpleNamespace(app_language="english"),
        exec_device=SimpleNamespace(),
        device=SimpleNamespace(id=2, platform=SimpleNamespace(value="ios")),
        test_case=None,
        app=SimpleNamespace(name="测试应用"),
        driver=SimpleNamespace(
            is_session_valid=lambda: True,
            get_screenshot_as_bytes=lambda: b"valid-screenshot" * 100,
        ),
        executor=SimpleNamespace(),
        logger=_Logger(),
        action_trace=[],
        action_trace_context={},
    )
    executor.screenshot_service = SimpleNamespace(
        save_screenshot=lambda *args, **kwargs: "/tmp/precondition.png"
    )
    executor.ai_service = SimpleNamespace(
        verify_result_sync=Mock(side_effect=assertion_results),
    )
    input_action = {"action": "input", "text": "111111"}
    executor.step_runner = SimpleNamespace(
        _is_cancelled=Mock(return_value=False),
        _execute_action=Mock(return_value=(True, input_action)),
        completed_declared_input_transaction=Mock(return_value="111111"),
    )
    monkeypatch.setattr(executor, "_capture_page_source", lambda: "<App/>")
    monkeypatch.setattr(
        executor, "_execute_condition_system_step", lambda *args: None
    )
    monkeypatch.setattr(executor, "_wait_for_page_stable", Mock())
    monkeypatch.setattr(
        "app.core.test_executor.get_step_cache_service",
        lambda: SimpleNamespace(delete_cache=lambda *args, **kwargs: None),
    )

    if should_succeed:
        executor._execute_case_as_precondition(32, phase="case_precondition")
        assert executor.ctx.db.added.status == "success"
    else:
        with pytest.raises(Exception, match="断言失败"):
            executor._execute_case_as_precondition(32, phase="case_precondition")
        assert executor.ctx.db.added.status == "failed"

    executor.step_runner._execute_action.assert_called_once()
    assert executor.ai_service.verify_result_sync.call_count == len(assertion_results)


def test_condition_assertion_exception_is_not_treated_as_success(monkeypatch):
    """断言调用异常（AI 超时/JSON 解析失败）不能被静默判成功。"""
    case = SimpleNamespace(id=33, title="登录前置")
    step = SimpleNamespace(
        id=43,
        step_order=1,
        action="输入验证码111111",
        expected_result="登录成功",
        expected_image_url=None,
    )

    class _Query:
        def first(self):
            return case

        def all(self):
            return [step]

        def filter(self, *args):
            return self

        def order_by(self, *args):
            return self

    class _DB:
        def query(self, model):
            return _Query()

        def add(self, value):
            self.added = value

        def commit(self):
            pass

        def refresh(self, value):
            pass

    executor = AppiumTestExecutor.__new__(AppiumTestExecutor)
    executor.ctx = SimpleNamespace(
        db=_DB(),
        execution_device_id=10,
        execution=SimpleNamespace(app_language="english"),
        exec_device=SimpleNamespace(),
        device=SimpleNamespace(id=2, platform=SimpleNamespace(value="ios")),
        test_case=None,
        app=SimpleNamespace(name="测试应用"),
        driver=SimpleNamespace(
            is_session_valid=lambda: True,
            get_screenshot_as_bytes=lambda: b"valid-screenshot" * 100,
        ),
        executor=SimpleNamespace(),
        logger=_Logger(),
        action_trace=[],
        action_trace_context={},
    )
    executor.screenshot_service = SimpleNamespace(
        save_screenshot=lambda *args, **kwargs: "/tmp/precondition.png"
    )
    executor.ai_service = SimpleNamespace(
        verify_result_sync=Mock(side_effect=RuntimeError("AI timeout")),
    )
    executor.step_runner = SimpleNamespace(
        _is_cancelled=Mock(return_value=False),
        _execute_action=Mock(
            return_value=(True, {"action": "input", "text": "111111"})
        ),
        completed_declared_input_transaction=Mock(return_value="111111"),
    )
    monkeypatch.setattr(executor, "_capture_page_source", lambda: "<App/>")
    monkeypatch.setattr(
        executor, "_execute_condition_system_step", lambda *args: None
    )
    monkeypatch.setattr(executor, "_wait_for_page_stable", Mock())
    monkeypatch.setattr(
        "app.core.test_executor.get_step_cache_service",
        lambda: SimpleNamespace(delete_cache=lambda *args, **kwargs: None),
    )

    with pytest.raises(Exception, match="断言调用异常"):
        executor._execute_case_as_precondition(33, phase="case_precondition")
