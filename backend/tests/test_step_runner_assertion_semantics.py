from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app.core.execution.step_runner import StepRunner
from app.core.execution import step_runner as step_runner_module


@pytest.mark.parametrize(
    ("assertion_condition", "find_condition"),
    [
        ("present", "presence"),
        ("visible", "visible"),
        ("clickable", "clickable"),
        ("selected", "presence"),
        ("text_contains", "presence"),
        ("attribute_equals", "presence"),
        ("attribute_contains", "presence"),
        ("value_non_empty", "presence"),
    ],
)
def test_assertion_collection_uses_only_the_required_visibility_threshold(
    assertion_condition, find_condition
):
    element = Mock()
    element.text = "Watchlist"
    element.is_selected.return_value = True
    element.get_attribute.return_value = "true"
    driver = Mock()
    driver.find_element.return_value = element
    logger = Mock()
    runner = StepRunner.__new__(StepRunner)
    runner.ctx = SimpleNamespace(driver=driver, logger=logger)
    assertion = {
        "element_assertion": {
            "locator": {"strategy": "id", "value": "target"},
            "condition": assertion_condition,
            "expected_value": (
                "Watch" if assertion_condition == "text_contains" else "true"
            ),
            "attribute": "enabled",
            "description": "目标状态符合预期",
        }
    }

    result = runner._validate_element_assertion(assertion)

    assert result is not None
    driver.find_element.assert_called_once_with(
        strategy="id",
        value="target",
        timeout=5,
        condition=find_condition,
    )


@pytest.mark.parametrize(
    ("actual", "expected", "matched"),
    [
        (False, "false", True),
        (True, "true", True),
        ("FALSE", "false", True),
        ("true", "false", False),
        ("Watchlist", "Watchlist", True),
        ("watchlist", "Watchlist", False),
    ],
)
def test_assertion_collection_compares_boolean_attributes_consistently(
    actual, expected, matched
):
    assert StepRunner._attribute_equals(actual, expected) is matched


class _InputElement:
    def __init__(self, text="", **attributes):
        self.text = text
        self.attributes = attributes

    def get_attribute(self, name):
        return self.attributes.get(name)


def _closed_loop_runner(monkeypatch, ai_responses, captured_states):
    runner = StepRunner.__new__(StepRunner)
    ai_service = Mock()
    ai_service.get_action_sync.side_effect = ai_responses
    executor = Mock()
    executor.execute.return_value = True
    ctx = SimpleNamespace(
        execution=SimpleNamespace(app_language="english"),
        device=SimpleNamespace(id=7, platform=SimpleNamespace(value="ios")),
        app=SimpleNamespace(name="DemoApp"),
        driver=SimpleNamespace(screen_size=(390, 844)),
        execution_device_id=99,
        logger=Mock(),
        executor=executor,
        db=Mock(),
    )
    cache = Mock()
    cache.get_cache.return_value = None
    monkeypatch.setattr(step_runner_module, "get_step_cache_service", lambda: cache)
    runner.ctx = ctx
    runner.ai_service = ai_service
    runner._is_cancelled = Mock(return_value=False)
    runner._wait_after_action = Mock()
    runner._capture_action_state = Mock(side_effect=captured_states)
    return runner, ai_service, executor, cache


def test_multi_action_step_replans_against_fresh_page_until_completed(monkeypatch):
    first = {
        "status": "ready",
        "action": "click",
        "locator": {"strategy": "accessibility_id", "value": "menu"},
        "reasoning": "先打开菜单",
    }
    second = {
        "status": "ready",
        "action": "click",
        "locator": {"strategy": "accessibility_id", "value": "trading"},
        "reasoning": "菜单已打开，进入交易页",
    }
    completed = {
        "status": "completed",
        "action": "none",
        "locator": None,
        "reasoning": "交易页已显示",
    }
    runner, ai_service, executor, _ = _closed_loop_runner(
        monkeypatch,
        [first, second, completed],
        [("<page>menu-open</page>", "shot-2"), ("<page>trading</page>", "shot-3")],
    )
    step = SimpleNamespace(
        id=10,
        action="打开菜单，然后进入交易页",
        expected_result="显示交易页",
    )
    result = SimpleNamespace(
        error_message=None,
        status=None,
        main_screenshot_path=None,
        assertion_status=None,
        from_cache=False,
        ai_instruction=None,
        ai_confidence=None,
        ai_reasoning=None,
    )

    success, actions = runner._execute_action(
        step, "<page>home</page>", "shot-1", result
    )

    assert success is True
    assert actions == [first, second]
    assert executor.execute.call_count == 2
    calls = ai_service.get_action_sync.call_args_list
    assert [call.kwargs["page_source"] for call in calls] == [
        "<page>home</page>",
        "<page>menu-open</page>",
        "<page>trading</page>",
    ]
    assert calls[0].kwargs["action_history"] == []
    assert len(calls[1].kwargs["action_history"]) == 1
    assert len(calls[2].kwargs["action_history"]) == 2
    assert all(call.kwargs["single_action_mode"] is True for call in calls)


def test_closed_loop_stops_same_action_repeated_on_same_page(monkeypatch):
    repeated = {
        "status": "ready",
        "action": "click",
        "locator": {"strategy": "id", "value": "stuck"},
    }
    runner, _, executor, _ = _closed_loop_runner(
        monkeypatch,
        [repeated, repeated],
        [("<page>same</page>", "shot-2")],
    )
    step = SimpleNamespace(id=11, action="点击并继续", expected_result="完成")
    result = SimpleNamespace(
        error_message=None, status=None, main_screenshot_path=None,
        assertion_status=None, from_cache=False, ai_instruction=None,
        ai_confidence=None, ai_reasoning=None,
    )

    success, actions = runner._execute_action(
        step, "<page>same</page>", "shot-1", result
    )

    assert success is False
    assert actions is None
    assert executor.execute.call_count == 1
    assert "重复返回相同动作" in result.error_message
    assert result.error_message != "动作执行失败"


def test_closed_loop_completes_declared_keyboard_sequence_before_new_page_blocks(
    monkeypatch,
):
    key = {
        "status": "ready",
        "action": "tap",
        "locator": {
            "strategy": "xpath",
            "value": "//XCUIElementTypeKeyboard//XCUIElementTypeKey[@name='7']",
        },
    }
    blocked = {
        "status": "blocked",
        "action": "none",
        "reasoning": "新页面已没有旧密码控件",
    }
    runner, ai_service, executor, _ = _closed_loop_runner(
        monkeypatch,
        [key, key, key, blocked],
        [
            ("<page>secure-field</page>", "shot-2"),
            ("<page>secure-field</page>", "shot-3"),
            ("<page>next-state</page>", "shot-4"),
        ],
    )
    step = SimpleNamespace(id=12, action="输入 PIN 777", expected_result="输入完成")
    result = SimpleNamespace(
        error_message=None, status=None, main_screenshot_path=None,
        assertion_status=None, from_cache=False, ai_instruction=None,
        ai_confidence=None, ai_reasoning=None,
    )

    success, actions = runner._execute_action(
        step, "<page>secure-field</page>", "shot-1", result
    )

    assert success is True
    assert actions == [key, key, key]
    assert executor.execute.call_count == 3
    assert ai_service.get_action_sync.call_count == 3
    assert result.error_message is None
    assert "完整执行" in result.ai_reasoning


def test_closed_loop_stops_after_complete_direct_numeric_input(monkeypatch):
    input_action = {
        "status": "ready",
        "action": "input",
        "locator": {"strategy": "xpath", "value": "//otp-container"},
        "text": "111111",
    }
    unexpected_extra_key = {
        "status": "ready",
        "action": "tap",
        "locator": {
            "strategy": "xpath",
            "value": "//XCUIElementTypeKey[@name='1']",
        },
    }
    runner, ai_service, executor, _ = _closed_loop_runner(
        monkeypatch,
        [input_action, unexpected_extra_key],
        [("<page>submitting</page>", "shot-2")],
    )
    step = SimpleNamespace(
        id=16, action="验证码输入111111", expected_result="登录成功"
    )
    result = SimpleNamespace(
        error_message=None, status=None, main_screenshot_path=None,
        assertion_status=None, from_cache=False, ai_instruction=None,
        ai_confidence=None, ai_reasoning=None,
    )

    success, actions = runner._execute_action(
        step, "<page>otp</page>", "shot-1", result
    )

    assert success is True
    assert actions == input_action
    executor.execute.assert_called_once_with(input_action)
    ai_service.get_action_sync.assert_called_once()
    assert "禁止追加或重放" in result.ai_reasoning


def test_closed_loop_treats_same_target_focus_then_input_as_one_transaction(
    monkeypatch,
):
    locator = {
        "strategy": "xpath",
        "value": "//XCUIElementTypeOther[@name='otp']",
    }
    focus_action = {
        "status": "ready",
        "action": "tap",
        "locator": locator.copy(),
    }
    input_action = {
        "status": "ready",
        "action": "input",
        "locator": locator.copy(),
        "text": "111111",
        "focus_already_established": True,
    }
    unexpected_extra_action = {
        "status": "ready",
        "action": "tap",
        "locator": {
            "strategy": "xpath",
            "value": "//XCUIElementTypeKeyboard//XCUIElementTypeKey[@name='1']",
        },
    }
    runner, ai_service, executor, _ = _closed_loop_runner(
        monkeypatch,
        [focus_action, input_action, unexpected_extra_action],
        [
            ("<page>focused-otp</page>", "shot-2"),
            ("<page>submitting</page>", "shot-3"),
        ],
    )
    step = SimpleNamespace(
        id=17, action="验证码输入111111", expected_result="登录成功"
    )
    result = SimpleNamespace(
        error_message=None, status=None, main_screenshot_path=None,
        assertion_status=None, from_cache=False, ai_instruction=None,
        ai_confidence=None, ai_reasoning=None,
    )

    success, actions = runner._execute_action(
        step, "<page>otp</page>", "shot-1", result
    )

    assert success is True
    assert actions == [focus_action, input_action]
    assert executor.execute.call_count == 2
    assert ai_service.get_action_sync.call_count == 2
    assert "禁止追加或重放" in result.ai_reasoning


def test_closed_loop_recovers_from_blocked_during_partial_keyboard_sequence(
    monkeypatch,
):
    key = {
        "status": "ready",
        "action": "tap",
        "locator": {
            "strategy": "xpath",
            "value": "//XCUIElementTypeKeyboard//XCUIElementTypeKey[@name='7']",
        },
    }
    blocked = {"status": "blocked", "action": "none", "reasoning": "无法继续"}
    runner, ai_service, executor, _ = _closed_loop_runner(
        monkeypatch,
        [key, blocked, key, key],
        [
            ("<page>secure-field</page>", "shot-2"),
            ("<page>secure-field-refreshed</page>", "shot-recovery"),
            ("<page>secure-field</page>", "shot-3"),
            ("<page>next-state</page>", "shot-4"),
        ],
    )
    runner._wait_for_page_stable = Mock()
    step = SimpleNamespace(id=13, action="输入 PIN 777", expected_result="输入完成")
    result = SimpleNamespace(
        error_message=None, status=None, main_screenshot_path=None,
        assertion_status=None, from_cache=False, ai_instruction=None,
        ai_confidence=None, ai_reasoning=None,
    )

    success, actions = runner._execute_action(
        step, "<page>secure-field</page>", "shot-1", result
    )

    assert success is True
    assert actions == [key, key, key]
    assert executor.execute.call_count == 3
    assert ai_service.get_action_sync.call_count == 4
    assert result.error_message is None
    recovery_call = ai_service.get_action_sync.call_args_list[2]
    assert "严格前缀" in recovery_call.kwargs["previous_failure_feedback"]


def test_closed_loop_still_fails_when_partial_input_remains_blocked(monkeypatch):
    key = {
        "status": "ready",
        "action": "tap",
        "locator": {
            "strategy": "xpath",
            "value": "//XCUIElementTypeKeyboard//XCUIElementTypeKey[@name='7']",
        },
    }
    blocked = {"status": "blocked", "action": "none", "reasoning": "无法继续"}
    runner, ai_service, executor, _ = _closed_loop_runner(
        monkeypatch,
        [key, blocked, blocked, blocked],
        [
            ("<page>secure-field</page>", "shot-2"),
            ("<page>retry-1</page>", "shot-recovery-1"),
            ("<page>retry-2</page>", "shot-recovery-2"),
        ],
    )
    runner._wait_for_page_stable = Mock()
    step = SimpleNamespace(id=14, action="输入 PIN 777", expected_result="输入完成")
    result = SimpleNamespace(
        error_message=None, status=None, main_screenshot_path=None,
        assertion_status=None, from_cache=False, ai_instruction=None,
        ai_confidence=None, ai_reasoning=None,
    )

    success, actions = runner._execute_action(
        step, "<page>secure-field</page>", "shot-1", result
    )

    assert success is False
    assert actions is None
    assert executor.execute.call_count == 1
    assert ai_service.get_action_sync.call_count == 4
    assert "状态=blocked" in result.error_message


def test_stale_cached_tail_continues_from_latest_page_without_replaying_prefix(
    monkeypatch,
):
    cached_prefix = {
        "status": "ready",
        "action": "click",
        "locator": {"strategy": "accessibility_id", "value": "menu"},
    }
    stale_tail = {
        "status": "ready",
        "action": "click",
        "locator": {"strategy": "accessibility_id", "value": "old-entry"},
    }
    fresh_tail = {
        "status": "ready",
        "action": "click",
        "locator": {"strategy": "accessibility_id", "value": "new-entry"},
    }
    completed = {
        "status": "completed",
        "action": "none",
        "locator": None,
    }
    runner, ai_service, executor, cache = _closed_loop_runner(
        monkeypatch,
        [fresh_tail, completed],
        [
            ("<page>home-ready</page>", "shot-cache-ready"),
            ("<page>menu-open</page>", "shot-after-prefix"),
            ("<page>destination</page>", "shot-after-tail"),
        ],
    )
    cache.get_cache.return_value = [cached_prefix, stale_tail]
    ai_service.validate_actions_against_current_page.side_effect = [
        None,
        ValueError("旧入口已不存在"),
    ]
    step = SimpleNamespace(
        id=12, action="打开菜单后进入目标页", expected_result="显示目标页"
    )
    result = SimpleNamespace(
        error_message=None, status=None, main_screenshot_path=None,
        assertion_status=None, from_cache=False, ai_instruction=None,
        ai_confidence=None, ai_reasoning=None,
    )

    success, actions = runner._execute_action(
        step, "<page>home</page>", "shot-1", result
    )

    assert success is True
    assert actions == [cached_prefix, fresh_tail]
    assert [call.args[0] for call in executor.execute.call_args_list] == [
        cached_prefix,
        fresh_tail,
    ]
    first_ai_call = ai_service.get_action_sync.call_args_list[0]
    assert first_ai_call.kwargs["page_source"] == "<page>menu-open</page>"
    assert first_ai_call.kwargs["action_history"] == [
        runner._action_history_entry(cached_prefix)
    ]
    cache.delete_cache.assert_called_once()


def test_successful_cache_replay_still_requires_completed_confirmation(monkeypatch):
    cached = {
        "status": "ready",
        "action": "click",
        "locator": {"strategy": "accessibility_id", "value": "menu"},
    }
    completed = {"status": "completed", "action": "none"}
    runner, ai_service, executor, cache = _closed_loop_runner(
        monkeypatch,
        [completed],
        [
            ("<page>home-ready</page>", "shot-cache-ready"),
            ("<page>menu-open</page>", "shot-after-cache"),
        ],
    )
    cache.get_cache.return_value = cached
    step = SimpleNamespace(id=14, action="打开菜单", expected_result="菜单已打开")
    result = SimpleNamespace(
        error_message=None, status=None, main_screenshot_path=None,
        assertion_status=None, from_cache=False, ai_instruction=None,
        ai_confidence=None, ai_reasoning=None,
    )

    success, actions = runner._execute_action(
        step, "<page>home</page>", "shot-1", result
    )

    assert success is True
    assert actions == cached
    executor.execute.assert_called_once_with(cached)
    ai_service.get_action_sync.assert_called_once()
    assert ai_service.get_action_sync.call_args.kwargs["page_source"] == (
        "<page>menu-open</page>"
    )


def test_complete_declared_keyboard_sequence_from_cache_skips_ai_confirmation(
    monkeypatch,
):
    key = {
        "status": "ready",
        "action": "tap",
        "locator": {
            "strategy": "xpath",
            "value": "//XCUIElementTypeKeyboard//XCUIElementTypeKey[@name='1']",
        },
    }
    runner, ai_service, executor, cache = _closed_loop_runner(
        monkeypatch,
        [],
        [
            ("<page>pin-ready</page>", "shot-cache-ready"),
            ("<page>pin-1</page>", "shot-1"),
            ("<page>pin-2</page>", "shot-2"),
            ("<page>next-state</page>", "shot-3"),
        ],
    )
    cache.get_cache.return_value = [key, key, key]
    runner.ai_service.validate_actions_against_current_page = Mock()
    step = SimpleNamespace(id=15, action="输入交易密码111", expected_result="")
    result = SimpleNamespace(
        error_message=None, status=None, main_screenshot_path=None,
        assertion_status=None, from_cache=False, ai_instruction=None,
        ai_confidence=None, ai_reasoning=None,
    )

    success, actions = runner._execute_action(
        step, "<page>pin</page>", "shot-0", result
    )

    assert success is True
    assert actions == [key, key, key]
    assert executor.execute.call_count == 3
    ai_service.get_action_sync.assert_not_called()
    assert result.from_cache is True
    assert "完整执行" in result.ai_reasoning


def test_focus_then_input_transaction_from_cache_skips_ai_confirmation(monkeypatch):
    locator = {
        "strategy": "xpath",
        "value": "//XCUIElementTypeOther[@name='otp']",
    }
    focus_action = {
        "status": "ready",
        "action": "tap",
        "locator": locator.copy(),
    }
    input_action = {
        "status": "ready",
        "action": "input",
        "locator": locator.copy(),
        "text": "111111",
        "focus_already_established": True,
    }
    runner, ai_service, executor, cache = _closed_loop_runner(
        monkeypatch,
        [],
        [
            ("<page>otp-ready</page>", "shot-cache-ready"),
            ("<page>otp-focused</page>", "shot-after-focus"),
            ("<page>submitting</page>", "shot-after-input"),
        ],
    )
    cache.get_cache.return_value = [focus_action, input_action]
    step = SimpleNamespace(
        id=18, action="验证码输入111111", expected_result="登录成功"
    )
    result = SimpleNamespace(
        error_message=None, status=None, main_screenshot_path=None,
        assertion_status=None, from_cache=False, ai_instruction=None,
        ai_confidence=None, ai_reasoning=None,
    )

    success, actions = runner._execute_action(
        step, "<page>otp</page>", "shot-1", result
    )

    assert success is True
    assert actions == [focus_action, input_action]
    assert executor.execute.call_count == 2
    ai_service.get_action_sync.assert_not_called()
    assert result.from_cache is True
    assert "完整执行" in result.ai_reasoning


def test_popup_only_cache_cannot_mark_business_step_success(monkeypatch):
    popup = {
        "status": "ready",
        "action": "click",
        "locator": {"strategy": "accessibility_id", "value": "close-ad"},
        "is_closing_popup": True,
    }
    completed = {
        "status": "completed",
        "action": "none",
        "locator": None,
        "reasoning": "当前页面已经满足步骤目标",
    }
    runner, ai_service, executor, cache = _closed_loop_runner(
        monkeypatch,
        [completed],
        [("<page>without-popup</page>", "shot-cache-ready")],
    )
    cache.get_cache.return_value = [popup]
    ai_service.validate_actions_against_current_page.side_effect = ValueError(
        "弹窗已消失"
    )
    step = SimpleNamespace(id=13, action="进入交易页", expected_result="显示交易页")
    result = SimpleNamespace(
        error_message=None, status=None, main_screenshot_path=None,
        assertion_status=None, from_cache=False, ai_instruction=None,
        ai_confidence=None, ai_reasoning=None,
    )

    success, actions = runner._execute_action(
        step, "<page>loading</page>", "shot-1", result
    )

    assert success is True
    assert actions is None
    executor.execute.assert_not_called()
    ai_service.get_action_sync.assert_called_once()
    assert ai_service.get_action_sync.call_args.kwargs["page_source"] == (
        "<page>without-popup</page>"
    )
    assert result.from_cache is False


@pytest.mark.parametrize(
    ("element", "matched"),
    [
        (_InputElement(text="0", hint="Enter a quantity"), True),
        (_InputElement(text="125", hint="Enter a quantity"), True),
        (
            _InputElement(
                text="Enter a quantity",
                value="Enter a quantity",
                hint="Enter a quantity",
            ),
            False,
        ),
        (
            _InputElement(
                value="Enter a quantity",
                placeholderValue="Enter a quantity",
            ),
            False,
        ),
        (_InputElement(), False),
    ],
)
def test_value_non_empty_distinguishes_real_values_from_placeholders(
    element, matched
):
    assert StepRunner._element_value_is_non_empty(element) is matched


def test_value_non_empty_ignores_driver_unsupported_placeholder_attributes():
    class AndroidQuantityElement:
        text = "0"

        def get_attribute(self, name):
            if name in {"placeholderValue", "placeholder"}:
                raise RuntimeError(f"{name} attribute is unknown for the element")
            return {"hint": "Enter a quantity", "text": "0"}.get(name)

    assert StepRunner._element_value_is_non_empty(AndroidQuantityElement()) is True


def _deterministic_runner(platform):
    runner = StepRunner.__new__(StepRunner)
    runner.ctx = SimpleNamespace(
        device=SimpleNamespace(platform=SimpleNamespace(value=platform))
    )
    return runner


def test_android_keyboard_assertion_uses_stable_keyboard_root():
    runner = _deterministic_runner("android")
    step = SimpleNamespace(action="点击数量输入框", expected_result="调起数字键盘")
    source = """
        <hierarchy>
          <android.widget.LinearLayout
              resource-id="com.example.app:id/keyboardRoot" displayed="true" />
          <android.widget.TextView text="1" displayed="true" />
        </hierarchy>
    """

    assertion = runner._build_deterministic_element_assertion(step, source)

    assert assertion == {
        "locator": {
            "strategy": "id",
            "value": "com.example.app:id/keyboardRoot",
        },
        "condition": "visible",
        "description": "稳定键盘根容器可见，证明键盘已调起",
    }


def test_ios_keyboard_assertion_uses_stable_delete_key_instead_of_number():
    runner = _deterministic_runner("ios")
    step = SimpleNamespace(action="点击数量输入框", expected_result="显示自定义键盘")
    source = """
        <AppiumAUT>
          <XCUIElementTypeButton name="HSARCommonUI.HSNumberKeyboardVC:1" visible="true" />
          <XCUIElementTypeButton
              name="HSARCommonUI.HSNumberKeyboardVC:delete.left" visible="true" />
        </AppiumAUT>
    """

    assertion = runner._build_deterministic_element_assertion(step, source)

    assert assertion["locator"] == {
        "strategy": "accessibility_id",
        "value": "HSARCommonUI.HSNumberKeyboardVC:delete.left",
    }
    assert assertion["condition"] == "visible"


@pytest.mark.parametrize(
    ("platform", "source", "expected_locator"),
    [
        (
            "android",
            """<hierarchy><android.widget.EditText
                resource-id="com.example.app:id/editText"
                hint="Enter a quantity" text="0" /></hierarchy>""",
            {
                "strategy": "xpath",
                "value": "//android.widget.EditText[@resource-id='com.example.app:id/editText' and @hint='Enter a quantity']",
            },
        ),
        (
            "ios",
            """<AppiumAUT><XCUIElementTypeTextField
                name="trade-quantity-textField" value="0" /></AppiumAUT>""",
            {
                "strategy": "accessibility_id",
                "value": "trade-quantity-textField",
            },
        ),
    ],
)
def test_percentage_action_asserts_quantity_has_a_real_value(
    platform, source, expected_locator
):
    runner = _deterministic_runner(platform)
    step = SimpleNamespace(action="点击 25%", expected_result="数量输入框自动填充")

    assertion = runner._build_deterministic_element_assertion(step, source)

    assert assertion["locator"] == expected_locator
    assert assertion["condition"] == "value_non_empty"


def test_present_assertion_accepts_an_offscreen_element():
    element = Mock()
    element.is_displayed.return_value = False
    driver = Mock()
    driver.find_element.return_value = element
    runner = StepRunner.__new__(StepRunner)
    runner.ctx = SimpleNamespace(driver=driver, logger=Mock())

    result = runner._validate_element_assertion({
        "element_assertion": {
            "locator": {"strategy": "xpath", "value": "//offscreen-item"},
            "condition": "present",
            "description": "滚动列表中存在目标元素",
        }
    })

    assert result is not None
    element.is_displayed.assert_not_called()


def test_assertion_collection_rejects_runtime_price_locator():
    runner = StepRunner.__new__(StepRunner)
    runner.ctx = SimpleNamespace(driver=Mock(), logger=Mock())

    result = runner._validate_element_assertion(
        {
            "element_assertion": {
                "locator": {
                    "strategy": "xpath",
                    "value": "//XCUIElementTypeStaticText[@name='Quote:13.48']",
                },
                "condition": "visible",
            }
        },
        "点击股票8040的卖一价 进入交易页",
    )

    assert result is None
    runner.ctx.driver.find_element.assert_not_called()
    assert runner.ctx.logger.warning.call_args.args[0].startswith(
        "元素断言不可复用"
    )


def test_assertion_collection_allows_declared_business_number():
    element = Mock()
    element.text = "账号 500009287"
    driver = Mock()
    driver.find_element.return_value = element
    runner = StepRunner.__new__(StepRunner)
    runner.ctx = SimpleNamespace(driver=driver, logger=Mock())

    result = runner._validate_element_assertion(
        {
            "element_assertion": {
                "locator": {"strategy": "accessibility_id", "value": "Account"},
                "condition": "text_contains",
                "expected_value": "500009287",
            }
        },
        "切换 US 账户 显示账号 500009287",
    )

    assert result is not None


def test_assertion_collection_rejects_runtime_expected_value():
    runner = StepRunner.__new__(StepRunner)
    runner.ctx = SimpleNamespace(driver=Mock(), logger=Mock())

    result = runner._validate_element_assertion(
        {
            "element_assertion": {
                "locator": {"strategy": "accessibility_id", "value": "LastPrice"},
                "condition": "text_contains",
                "expected_value": "13.48",
            }
        },
        "查看股票8040 当前行情已显示",
    )

    assert result is None
    runner.ctx.driver.find_element.assert_not_called()
