"""执行错误分类的回归测试。

失败归因必须区分模型、定位、设备、动作与循环熔断，否则重试反馈和报告
都会把环境问题显示成“AI 调用失败”。
"""

from selenium.common.exceptions import NoSuchElementException, WebDriverException

from app.core.execution.errors import (
    AIResponseError,
    ActionExecutionError,
    DeviceInteractionError,
    LocatorResolutionError,
    LoopGuardError,
    StepBlockedError,
    classify_execution_error,
    format_step_error,
)


class TestCustomErrors:
    def test_ai_response_error(self):
        assert classify_execution_error(AIResponseError("x")) == "ai_service"

    def test_locator_error(self):
        assert classify_execution_error(LocatorResolutionError("x")) == "locator"

    def test_blocked_error(self):
        assert classify_execution_error(StepBlockedError("x")) == "blocked"

    def test_device_error(self):
        assert classify_execution_error(DeviceInteractionError("x")) == "device"

    def test_action_error(self):
        assert classify_execution_error(ActionExecutionError("x")) == "action"

    def test_loop_guard_error(self):
        assert classify_execution_error(LoopGuardError("x")) == "loop_guard"


class TestSeleniumErrors:
    def test_no_such_element_is_locator(self):
        assert classify_execution_error(NoSuchElementException("missing")) == "locator"

    def test_webdriver_error_is_device(self):
        assert classify_execution_error(WebDriverException("uiautomator crashed")) == "device"


class TestMessageClassification:
    def test_ai_locator_retry_empty_response_is_ai_service(self):
        error = ValueError("AI 定位器不合规且修正重试返回空响应，已拒绝执行")
        assert classify_execution_error(error) == "ai_service"

    def test_ai_unsupported_action_is_ai_service(self):
        assert (
            classify_execution_error(ValueError("AI 返回了不支持的动作: hover"))
            == "ai_service"
        )

    def test_screenshot_timeout_is_device(self):
        assert classify_execution_error(RuntimeError("截图获取超时（>30s）")) == "device"

    def test_page_source_failure_is_device(self):
        assert classify_execution_error(RuntimeError("页面XML获取失败: mSealed")) == "device"

    def test_locator_missing_is_locator(self):
        assert (
            classify_execution_error(ValueError("动作 click 缺少有效元素定位器"))
            == "locator"
        )

    def test_plain_text_loop_message_is_classified_as_loop_guard(self):
        # 实际循环熔断路径使用 LoopGuardError；纯文本兜底也应归到循环熔断，
        # 避免把“重复动作”误报成页面元素问题。
        assert (
            classify_execution_error(RuntimeError("AI 在同一页面重复返回相同动作"))
            == "loop_guard"
        )

    def test_unknown_error_defaults_to_action(self):
        assert classify_execution_error(RuntimeError("something odd")) == "action"

    def test_format_step_error_adds_prefix(self):
        assert format_step_error(RuntimeError("截图失败")) == "[device] 截图失败"

    def test_format_step_error_uses_class_name_for_empty_message(self):
        assert format_step_error(ValueError()) == "[action] ValueError"
