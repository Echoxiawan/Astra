"""执行链路错误分类。

失败原因必须可区分：模型/网络故障、定位失败、设备交互失败、动作失败和
循环熔断的处理策略完全不同。此前所有这些异常都被写成“AI 调用失败”，
导致步骤重试反馈、执行报告和运维统计同时失真。
"""

from __future__ import annotations

from typing import Final


class StepExecutionError(RuntimeError):
    """步骤执行错误基类，error_type 用于日志、重试反馈与报告。"""

    error_type: Final[str] = "action"


class AIResponseError(StepExecutionError):
    """模型请求失败、返回空响应/非 JSON，或违反动作协议。"""

    error_type = "ai_service"


class LocatorResolutionError(StepExecutionError):
    """定位器不存在、命中多个目标或目标不可交互。"""

    error_type = "locator"


class StepBlockedError(LocatorResolutionError):
    """缺少继续执行的必要条件（如依赖的弹窗/前置状态未出现）。"""

    error_type = "blocked"


class DeviceInteractionError(StepExecutionError):
    """截图、页面源码、Appium 会话等设备侧交互失败。"""

    error_type = "device"


class ActionExecutionError(StepExecutionError):
    """动作已被证明可执行，但执行命令返回失败。"""

    error_type = "action"


class LoopGuardError(StepExecutionError):
    """重复动作或弹窗数量超过安全上限，主动终止闭环。"""

    error_type = "loop_guard"


class CommitGuardError(StepExecutionError):
    """提交类动作已执行，禁止通过自动重试重复提交。"""

    error_type = "commit_guard"


def classify_execution_error(error: BaseException) -> str:
    """返回稳定的错误类别标识。

    自定义异常优先；其余按 Selenium/驱动异常类型与消息特征归类。分类只用于
    可观测性和重试反馈，不改变异常本身的传播语义。
    """
    if isinstance(error, StepExecutionError):
        return error.error_type

    try:
        from selenium.common.exceptions import (
            ElementNotInteractableException,
            NoSuchElementException,
            StaleElementReferenceException,
            TimeoutException,
            WebDriverException,
        )
    except Exception:  # pragma: no cover - selenium 永远随 Appium 安装
        WebDriverException = ()  # type: ignore[assignment]
        NoSuchElementException = ()  # type: ignore[assignment]
        StaleElementReferenceException = ()  # type: ignore[assignment]
        TimeoutException = ()  # type: ignore[assignment]
        ElementNotInteractableException = ()  # type: ignore[assignment]

    if isinstance(
        error,
        (
            NoSuchElementException,
            StaleElementReferenceException,
            TimeoutException,
            ElementNotInteractableException,
        ),
    ):
        return "locator"
    if isinstance(error, WebDriverException):
        return "device"

    message = str(error or "").lower()
    # 循环熔断的纯文本兜底（实际路径使用 LoopGuardError）。
    if any(
        marker in message
        for marker in (
            "重复返回相同动作",
            "重复相同动作",
            "超过安全关闭上限",
            "临时弹窗超过安全关闭上限",
        )
    ):
        return "loop_guard"
    # 模型侧的强特征优先于“定位器”字样：像“AI 定位器不合规且修正重试返回
    # 空响应”这类错误，根因是模型输出，不是页面元素不存在。
    if any(
        marker in message
        for marker in (
            "ai 调用",
            "ai调用",
            "ai 服务",
            "ai 定位器",
            "ai 修正后",
            "ai 返回",
            "模型",
            "openai",
            "chat/completions",
            "empty response",
            "空响应",
            "failed to parse ai response",
            "未返回可执行动作",
            "返回了不支持的动作",
            "不支持的动作状态",
            "必须返回 action=none",
            "额度",
            "quota",
            "budget_exceeded",
        )
    ):
        return "ai_service"
    if any(
        marker in message
        for marker in (
            "定位器",
            "元素目标",
            "元素不存在",
            "不可交互",
            "命中多个",
            "no such element",
            "element not found",
            "not clickable",
            "not displayed",
        )
    ):
        return "locator"
    if any(
        marker in message
        for marker in (
            "截图",
            "页面xml",
            "page source",
            "pagesource",
            "driver session",
            "会话",
            "uiautomator",
            "wda",
            "socket hang up",
            "device offline",
        )
    ):
        return "device"
    return "action"


def format_step_error(error: BaseException) -> str:
    """把错误渲染为带类别前缀的可读消息，供重试反馈与报告复用。"""
    message = str(error or "").strip() or error.__class__.__name__
    return f"[{classify_execution_error(error)}] {message}"
