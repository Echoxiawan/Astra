"""滑动状态恢复的回归测试。

iOS 列表 cell 的 swipe actions 是瞬时状态。用例把“滑动”和“点击 Alert”
拆成两步时，第二步开始时 Alert 往往已自动收起。这里验证：
- 紧邻的下一步骤在 not_found/blocked 时会重新执行上一步的横向滑动一次；
- 只恢复一次，不无限循环；
- 非紧邻步骤、没有滑动历史时不触发。
"""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest

import app.core.execution.step_runner as step_runner_module
from app.core.execution.step_runner import StepRunner

SWIPE_ACTION = {
    "action": "swipe",
    "swipe_direction": "right",
    "locator": {
        "strategy": "xpath",
        "value": "//XCUIElementTypeStaticText[@value='SAUDI ARAMCO']"
        "/ancestor::XCUIElementTypeCell[1]",
    },
}
CLICK_ACTION = {
    "status": "ready",
    "action": "click",
    "locator": {"strategy": "accessibility_id", "value": "Alert"},
    "reasoning": "重新滑动后 Alert 已出现",
}
COMPLETED = {"status": "completed", "action": "none", "reasoning": "done"}
NOT_FOUND = {
    "status": "not_found",
    "action": "none",
    "reasoning": "当前 XML 未出现 Alert",
}


def _build(monkeypatch, responses, last_swipe_order=1, step_order=2):
    runner = StepRunner.__new__(StepRunner)
    ctx = SimpleNamespace(
        execution=SimpleNamespace(app_language="english"),
        device=SimpleNamespace(id=7, platform=SimpleNamespace(value="ios")),
        app=SimpleNamespace(name="DemoApp"),
        driver=SimpleNamespace(screen_size=(390, 844)),
        execution_device_id=99,
        logger=Mock(),
        executor=Mock(),
        db=Mock(),
    )
    ctx.executor.execute.return_value = True
    runner.ctx = ctx
    runner.ai_service = Mock()
    runner.ai_service.get_action_sync.side_effect = list(responses)
    runner._is_cancelled = Mock(return_value=False)
    runner._wait_after_action = Mock()
    runner._capture_action_state = Mock(
        return_value=("<page>after</page>", "shot-after")
    )
    runner._last_executed_actions = []
    runner._last_successful_swipe_action = dict(SWIPE_ACTION)
    runner._last_successful_swipe_step_order = last_swipe_order

    cache = Mock()
    cache.get_cache.return_value = None
    monkeypatch.setattr(
        step_runner_module, "get_step_cache_service", lambda: cache
    )

    step = SimpleNamespace(
        id=2,
        step_order=step_order,
        action="点击Alert按钮",
        expected_result="弹出该股票的预警快捷设置面板",
        expected_image_url=None,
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
    return runner, step, result


def test_next_step_recovers_expired_swipe_once(monkeypatch):
    runner, step, result = _build(
        monkeypatch, [NOT_FOUND, CLICK_ACTION, COMPLETED]
    )

    success, actions = runner._execute_action(
        step, "<page>home</page>", "shot-1", result
    )

    assert success is True
    assert actions == CLICK_ACTION
    executed_kinds = [
        call.args[0].get("action")
        for call in runner.ctx.executor.execute.call_args_list
    ]
    # 第一次是恢复滑动，第二次才是 AI 返回的点击。
    assert executed_kinds == ["swipe", "click"]
    assert runner.ai_service.get_action_sync.call_count == 3


def test_no_recovery_without_swipe_history(monkeypatch):
    runner, step, result = _build(monkeypatch, [NOT_FOUND])
    runner._last_successful_swipe_action = None

    success, actions = runner._execute_action(
        step, "<page>home</page>", "shot-1", result
    )

    assert success is False
    assert actions is None
    assert "not_found" in result.error_message
    runner.ctx.executor.execute.assert_not_called()


def test_recovery_is_attempted_only_once(monkeypatch):
    runner, step, result = _build(monkeypatch, [NOT_FOUND, NOT_FOUND])

    success, _ = runner._execute_action(
        step, "<page>home</page>", "shot-1", result
    )

    assert success is False
    # 只执行了一次恢复滑动，第二次 not_found 直接失败。
    assert runner.ctx.executor.execute.call_count == 1
    assert runner.ctx.executor.execute.call_args.args[0]["action"] == "swipe"
    assert "not_found" in result.error_message


def test_recovery_does_not_cross_non_adjacent_steps(monkeypatch):
    runner, step, result = _build(
        monkeypatch, [NOT_FOUND], last_swipe_order=1, step_order=3
    )

    success, _ = runner._execute_action(
        step, "<page>home</page>", "shot-1", result
    )

    assert success is False
    runner.ctx.executor.execute.assert_not_called()


def test_failure_message_contains_executed_actions(monkeypatch):
    runner, step, result = _build(
        monkeypatch, [NOT_FOUND, CLICK_ACTION, NOT_FOUND]
    )

    success, _ = runner._execute_action(
        step, "<page>home</page>", "shot-1", result
    )

    assert success is False
    assert "已执行动作" in result.error_message
    assert "accessibility_id" not in result.error_message


def test_post_swipe_step_skips_xml_and_directly_clicks_target(monkeypatch):
    """滑动后的点击步骤不拉 XML，直接轻量定位并点击，避免重置展开态。"""
    runner, step, result = _build(monkeypatch, [COMPLETED])
    target = Mock()
    runner.ctx.driver.find_elements = Mock(return_value=[target])
    runner.ctx.action_trace = []
    runner.ctx.action_trace_context = {"phase": "main", "step_order": 2}

    success, ai_result = runner._execute_action(
        step, "", "shot-1", result
    )

    assert success is True
    target.click.assert_called_once()
    # 不走 AI 闭环、不拉取完整 XML
    runner.ai_service.get_action_sync.assert_not_called()
    assert ai_result["locator_strategy"] == "keyword"
    assert ai_result["locator_value"] == "Alert"


def test_post_swipe_direct_click_falls_back_when_target_missing(monkeypatch):
    runner, step, result = _build(monkeypatch, [NOT_FOUND])
    runner.ctx.driver.find_elements = Mock(return_value=[])

    success, _ = runner._execute_action(step, "", "shot-1", result)

    # 轻量查找不到目标时回退 AI 闭环（此处 NOT_FOUND 最终失败）
    assert success is False
    runner.ai_service.get_action_sync.assert_called()


def test_wait_after_swipe_does_not_pull_page_source(monkeypatch):
    runner, _, _ = _build(monkeypatch, [COMPLETED])
    del runner._wait_after_action  # 恢复真实方法（_build 默认 mock）
    runner._wait_for_page_stable = Mock()
    sleeps = []
    monkeypatch.setattr(step_runner_module.time, "sleep", lambda s: sleeps.append(s))

    runner._wait_after_action({"action": "swipe"}, purpose="滑动后")

    runner._wait_for_page_stable.assert_not_called()
    assert sleeps  # 只做短暂固定等待


def test_capture_action_state_skip_page_source_returns_empty(monkeypatch):
    runner, step, _ = _build(monkeypatch, [COMPLETED])
    del runner._capture_action_state  # 恢复真实方法
    runner.ctx.driver.get_page_source = Mock(return_value="<xml/>")
    runner.ctx.driver.get_screenshot_as_bytes = Mock(return_value=b"png")
    runner.screenshot_service = Mock()
    runner.screenshot_service.save_screenshot.return_value = "shot"

    source, path = runner._capture_action_state(step, "_x", skip_page_source=True)

    assert source == ""
    runner.ctx.driver.get_page_source.assert_not_called()
    assert path == "shot"


def _build_step_once(monkeypatch, step_order, last_swipe_order):
    """构造可跑通 _execute_step_once 的最小 runner，用于覆盖 pre-step 分支。"""
    runner = StepRunner.__new__(StepRunner)
    ctx = SimpleNamespace(
        execution=SimpleNamespace(app_language="english"),
        device=SimpleNamespace(id=7, platform=SimpleNamespace(value="ios")),
        execution_device_id=99,
        logger=Mock(),
        db=Mock(),
        action_trace=[],
        driver=SimpleNamespace(
            is_session_valid=Mock(return_value=True),
            get_page_source=Mock(return_value='<App><XCUIElementTypeButton name="Alert" enabled="true" visible="true"/></App>'),
            dismiss_android_autofill_overlay=Mock(side_effect=lambda s: s),
            get_screenshot_as_bytes=Mock(return_value=b"png"),
        ),
    )
    runner.ctx = ctx
    runner.screenshot_service = Mock()
    runner.screenshot_service.save_screenshot.return_value = "shot"
    runner.reporter = Mock()
    runner._is_cancelled = Mock(return_value=False)
    runner._wait_for_page_stable = Mock()
    runner._wait_after_action = Mock()
    runner._execute_action = Mock(return_value=(True, {"action": "click"}))
    runner._execute_assertions = Mock(return_value=(True, "shot-assert"))
    runner._last_successful_swipe_step_order = last_swipe_order
    cache = Mock()
    monkeypatch.setattr(step_runner_module, "get_step_cache_service", lambda: cache)
    step = SimpleNamespace(
        id=2, step_order=step_order, action="点击Alert按钮",
        expected_result="x", expected_image_url=None,
    )
    result = SimpleNamespace(
        id=1, status=None, error_message=None, finished_at=None,
        duration_ms=None, main_screenshot_path=None,
    )
    return runner, step, result


def test_step_once_post_swipe_skips_xml_without_nameerror(monkeypatch):
    """回归：_execute_step_once 的 post-swipe 分支不得引用未定义变量。"""
    runner, step, result = _build_step_once(monkeypatch, step_order=2, last_swipe_order=1)

    ok = runner._execute_step_once(step, result, 1)

    assert ok is True
    runner.ctx.driver.get_page_source.assert_not_called()


def test_step_once_normal_step_pulls_xml(monkeypatch):
    runner, step, result = _build_step_once(monkeypatch, step_order=5, last_swipe_order=1)

    ok = runner._execute_step_once(step, result, 1)

    assert ok is True
    runner.ctx.driver.get_page_source.assert_called()


SWIPE_READY = {
    "status": "ready",
    "action": "swipe",
    "swipe_direction": "right",
    "locator": SWIPE_ACTION["locator"],
    "reasoning": "右滑第一只股票",
}


def test_ios_swipe_loop_skips_xml_and_records_swipe(monkeypatch):
    """回归：AI 闭环 iOS 滑动分支不得引用未定义变量，且记录滑动供下一步直点。"""
    runner, step, result = _build(
        monkeypatch, [SWIPE_READY], last_swipe_order=None, step_order=1
    )

    success, ai_result = runner._execute_action(step, "<page/>", "shot-1", result)

    assert success is True
    assert ai_result["action"] == "swipe"
    assert runner._last_successful_swipe_step_order == 1
    # 滑动后采集必须跳过 XML
    runner._capture_action_state.assert_called()
    assert runner._capture_action_state.call_args.kwargs.get("skip_page_source") is True


# ---------------------------------------------------------------------------
# 瞬时滑动展开态的断言路径：不得拉 XML / 弹窗检测，且须产出可复现元素断言。
# 回归 exec 6169：滑动已展开（截图有 Alert），但断言阶段 get_page_source
# 重置了展开态，导致“滑开了却断言看不到”而失败。
# ---------------------------------------------------------------------------


def _build_assertion_runner(monkeypatch, platform="ios"):
    runner = StepRunner.__new__(StepRunner)
    ctx = SimpleNamespace(
        execution=SimpleNamespace(app_language="english"),
        device=SimpleNamespace(id=7, platform=SimpleNamespace(value=platform)),
        app=SimpleNamespace(name="DemoApp"),
        execution_device_id=99,
        logger=Mock(),
        db=Mock(),
        driver=SimpleNamespace(
            get_screenshot_as_bytes=Mock(return_value=b"x" * 1000),
            get_page_source=Mock(return_value="<xml/>"),
            find_elements=Mock(return_value=[Mock()]),
        ),
        popup_detector=Mock(),
        action_trace=[
            {
                "phase": "main",
                "step_order": 1,
                "ref_case_id": None,
                "action": {"action": "swipe", "swipe_direction": "right"},
            }
        ],
        action_trace_context={"phase": "main", "step_order": 1, "ref_case_id": None},
    )
    ctx.popup_detector.detect_and_close_popups.return_value = 0
    runner.ctx = ctx
    runner.screenshot_service = Mock()
    runner.screenshot_service.save_screenshot.return_value = "shot"
    runner.ai_service = Mock()
    runner._wait_for_page_stable = Mock()
    runner._assertion_semantic_context = Mock(return_value="显示Alert快捷操作按钮")
    step = SimpleNamespace(
        id=1, step_order=1, action="对列表中第一只股票右滑",
        expected_result="显示Alert快捷操作按钮", expected_image_url=None,
    )
    result = SimpleNamespace(
        assertion_status=None, assertion_total=None, assertion_passed=None,
        assertion_failed=None, assertion_summary=None, error_message=None,
    )
    return runner, step, result


def test_transient_swipe_assertion_skips_xml_and_attaches_locator(monkeypatch):
    runner, step, result = _build_assertion_runner(monkeypatch)
    runner.ai_service.verify_result_sync.return_value = {
        "passed": True, "confidence": 0.9, "actual_state": "Alert 可见",
        "reason": "ok", "element_assertion": None,
    }

    ok, shot = runner._execute_assertions(step, result, transient_swipe=True)

    assert ok is True
    # 全程不拉 XML、不做弹窗检测、不进入 XML 稳定等待
    runner.ctx.driver.get_page_source.assert_not_called()
    runner.ctx.popup_detector.detect_and_close_popups.assert_not_called()
    runner._wait_for_page_stable.assert_not_called()
    # 断言只拿到截图，XML 为 None
    assert runner.ai_service.verify_result_sync.call_args.kwargs["page_source"] is None
    # 轻量元素查询验证目标，并把可复现定位器附加到滑动轨迹（保证可回放）
    runner.ctx.driver.find_elements.assert_called()
    attached = runner.ctx.action_trace[0].get("element_assertion")
    assert attached is not None
    assert attached["locator"]["strategy"] == "xpath"
    assert "Alert" in attached["locator"]["value"]


def test_normal_assertion_still_pulls_xml_and_checks_popup(monkeypatch):
    runner, step, result = _build_assertion_runner(monkeypatch)
    monkeypatch.setattr(step_runner_module.settings, "AI_AUTO_DISMISS_POPUP", True)
    runner.ai_service.verify_result_sync.return_value = {
        "passed": False, "confidence": 0.9, "actual_state": "",
        "reason": "no", "element_assertion": None,
    }

    ok, _ = runner._execute_assertions(step, result, transient_swipe=False)

    assert ok is False
    runner.ctx.driver.get_page_source.assert_called()
    runner.ctx.popup_detector.detect_and_close_popups.assert_called()


def test_transient_swipe_assertion_fails_without_reproducible_locator(monkeypatch):
    """轻量查找不到目标时不能静默假通过，避免“成功但不可回放”。"""
    runner, step, result = _build_assertion_runner(monkeypatch)
    runner.ctx.driver.find_elements.return_value = []
    runner.ai_service.verify_result_sync.return_value = {
        "passed": True, "confidence": 0.9, "actual_state": "",
        "reason": "ok", "element_assertion": None,
    }

    ok, _ = runner._execute_assertions(step, result, transient_swipe=True)

    assert ok is False
    assert result.assertion_status is not None


@pytest.mark.parametrize(
    "action,platform,expected",
    [
        ({"action": "swipe", "swipe_direction": "right"}, "ios", True),
        ({"action": "swipe", "swipe_direction": "left"}, "ios", True),
        ({"action": "scroll", "swipe_direction": "up"}, "ios", False),
        ({"action": "swipe", "swipe_direction": "right"}, "android", False),
        ({"action": "click"}, "ios", False),
    ],
)
def test_is_transient_swipe_action(monkeypatch, action, platform, expected):
    runner, _, _ = _build_assertion_runner(monkeypatch, platform=platform)
    assert runner._is_transient_swipe_action(action) is expected


def test_result_ends_with_transient_swipe_ignores_trailing_popup(monkeypatch):
    runner, _, _ = _build_assertion_runner(monkeypatch)
    swipe = {"action": "swipe", "swipe_direction": "right"}
    popup = {"action": "click", "is_closing_popup": True}
    assert runner._result_ends_with_transient_swipe([swipe, popup]) is True
    assert runner._result_ends_with_transient_swipe(swipe) is True
    assert runner._result_ends_with_transient_swipe({"action": "click"}) is False


def test_extract_assertion_keywords_english_and_chinese():
    assert StepRunner._extract_assertion_keywords("显示Alert快捷操作按钮") == ["Alert"]
    assert "删除" in StepRunner._extract_assertion_keywords("显示删除按钮")
    assert StepRunner._extract_assertion_keywords("") == []


def test_cache_replay_swipe_skips_xml(monkeypatch):
    """缓存回放 iOS 横向滑动后同样跳过 XML，避免重置展开态。"""
    runner, step, result = _build(
        monkeypatch, [COMPLETED], last_swipe_order=None, step_order=1
    )
    step.action = "对列表中第一只股票右滑"
    step.expected_result = "显示Alert快捷操作按钮"
    cache = Mock()
    cache.get_cache.return_value = dict(SWIPE_ACTION, status="ready")
    monkeypatch.setattr(step_runner_module, "get_step_cache_service", lambda: cache)

    success, _ = runner._execute_action(step, "<page/>", "shot-1", result)

    assert success is True
    after_cache_calls = [
        c for c in runner._capture_action_state.call_args_list
        if len(c.args) > 1 and c.args[1] == "_after_cache_1"
    ]
    assert after_cache_calls
    assert after_cache_calls[0].kwargs.get("skip_page_source") is True
