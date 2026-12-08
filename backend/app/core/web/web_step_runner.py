"""独立 WebUI 步骤执行器（复用 ExecutionContext / ExecutionReporter / AssertionExecutor / AIService）。"""

import json
import time
from typing import Any, Dict, List, Optional, Tuple

from app.config import settings
from app.core.assertion_executor import AssertionExecutor
from app.core.execution.context import ExecutionContext
from app.core.execution.errors import (
    AIResponseError,
    LocatorResolutionError,
    LoopGuardError,
    StepBlockedError,
    format_step_error,
)
from app.core.execution.reporter import ExecutionReporter
from app.core.web.dom_wait import build_web_page_signature
from app.enums import (
    EXECUTION_STATUS_CANCELLED,
    EXECUTION_STATUS_FAILED,
    STEP_STATUS_FAILED,
    STEP_STATUS_PENDING,
    STEP_STATUS_RUNNING,
    STEP_STATUS_SKIPPED,
    STEP_STATUS_SUCCESS,
    USER_CANCEL_MESSAGE,
)
from app.models.execution import ExecutionStepResult
from app.models.test_case import TestStep
from app.services.ai_service import AIService
from app.services.screenshot_service import get_screenshot_service


class WebStepRunner:
    """负责在独立 Playwright 会话中执行自然语言 WebUI 步骤、重试与纯截图断言。"""

    MAX_STEP_ATTEMPTS = 3
    MAX_ATOMIC_ACTIONS = 8

    def __init__(self, ctx: ExecutionContext, reporter: ExecutionReporter):
        self.ctx = ctx
        self.reporter = reporter
        self.ai_service = AIService(execution_logger=ctx.logger)
        self.screenshot_service = get_screenshot_service()

    def _is_cancelled(self) -> bool:
        try:
            self.ctx.db.refresh(self.ctx.exec_device)
        except Exception:
            return False
        if self.ctx.exec_device.status == EXECUTION_STATUS_CANCELLED:
            return True
        if self.ctx.exec_device.status == EXECUTION_STATUS_FAILED:
            error = self.ctx.exec_device.last_error or ""
            if "Cancelled" in error or "取消" in error:
                return True
        return False

    def _capture_state(self, step_id: int, suffix: str) -> Tuple[str, str]:
        page_source = self.ctx.driver.get_page_source()
        screenshot_bytes = self.ctx.driver.get_screenshot_as_bytes()
        screenshot_path = self.screenshot_service.save_screenshot(
            screenshot_bytes,
            self.ctx.execution_device_id,
            step_id,
            suffix=suffix,
        )
        return page_source, screenshot_path

    @staticmethod
    def _loop_key(page_source: str, action: Dict[str, Any]) -> str:
        locator = action.get("locator") or {}
        identity = json.dumps(
            {
                "action": action.get("action"),
                "strategy": locator.get("strategy"),
                "value": locator.get("value"),
                "url": action.get("url"),
                "key": action.get("key"),
            },
            ensure_ascii=False,
            sort_keys=True,
        )
        return f"{build_web_page_signature(page_source)}:{identity}"

    @staticmethod
    def _history_entry(action: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "action": action.get("action"),
            "locator": action.get("locator"),
            "url": action.get("url"),
            "key": action.get("key"),
            "is_closing_popup": bool(action.get("is_closing_popup")),
            "result": "success",
        }

    def execute_all_steps(self, steps: List[TestStep]) -> bool:
        step_results: Dict[int, ExecutionStepResult] = {}
        for step in steps:
            record = ExecutionStepResult(
                execution_device_id=self.ctx.execution_device_id,
                test_step_id=step.id,
                step_order=step.step_order,
                status=STEP_STATUS_PENDING,
                step_action_snapshot=step.action,
                step_expected_snapshot=step.expected_result,
            )
            self.ctx.db.add(record)
            step_results[step.id] = record
        self.ctx.db.commit()
        for record in step_results.values():
            self.ctx.db.refresh(record)

        all_success = True
        for idx, step in enumerate(steps):
            if self._is_cancelled():
                self._mark_remaining_skipped(steps[idx:], step_results, USER_CANCEL_MESSAGE)
                return False

            step_ok = self._execute_single_step(step, step_results[step.id])
            if not step_ok:
                all_success = False
                self._mark_remaining_skipped(steps[idx + 1:], step_results)
                break
            time.sleep(0.4)
        return all_success

    def _mark_remaining_skipped(
        self,
        remaining_steps: List[TestStep],
        step_results: Dict[int, ExecutionStepResult],
        reason: Optional[str] = None,
    ) -> None:
        for st in remaining_steps:
            rec = step_results.get(st.id)
            if rec:
                rec.status = STEP_STATUS_SKIPPED
                if reason:
                    rec.error_message = reason
        self.ctx.db.commit()

    def _execute_single_step(
        self, step: TestStep, step_result: ExecutionStepResult
    ) -> bool:
        step_id = step.id
        step_order = step.step_order
        step_action = step.action
        step_expected = step.expected_result or ""

        self.ctx.logger.info(f"====== [WebUI] 开始执行步骤 {step_order}: {step_action} ======")
        started_at = time.time()
        previous_feedback: Optional[str] = None

        step_result.status = STEP_STATUS_RUNNING
        self.ctx.db.commit()
        self.reporter.publish_step_update(step_result)

        for attempt in range(1, self.MAX_STEP_ATTEMPTS + 1):
            if self._is_cancelled():
                step_result.status = STEP_STATUS_SKIPPED
                step_result.error_message = USER_CANCEL_MESSAGE
                self.ctx.db.commit()
                return False

            attempt_trace_start = len(self.ctx.action_trace)
            self.ctx.action_trace_context = {
                "phase": "main",
                "step_order": step_order,
                "step_action": step_action,
                "expected_result": step_expected,
            }

            try:
                self.ctx.driver.wait_for_page_ready(purpose=f"Web 步骤 {step_order} 执行前等待")
                page_source, screenshot_path = self._capture_state(
                    step_id, f"_attempt{attempt}_init"
                )
                step_result.main_screenshot_path = screenshot_path
                self.ctx.db.commit()

                executed_actions: List[Dict[str, Any]] = []
                action_history: List[Dict[str, Any]] = []
                seen_loops: Dict[str, int] = {}

                for atomic_idx in range(1, self.MAX_ATOMIC_ACTIONS + 1):
                    if self._is_cancelled():
                        return False

                    ai_resp = self.ai_service.get_action_sync(
                        nl_instruction=step_action,
                        page_source=page_source,
                        platform="web",
                        app_name=self.ctx.app.name if self.ctx.app else "WebApp",
                        screenshot_path=screenshot_path,
                        current_language=self.ctx.execution.app_language,
                        expected_result=step_expected,
                        action_history=list(action_history),
                        single_action_mode=True,
                        previous_failure_feedback=previous_feedback,
                        context_mode="web",
                    )
                    if not isinstance(ai_resp, dict):
                        raise AIResponseError("Web 闭环模式要求 AI 返回单个动作对象")

                    status = str(ai_resp.get("status") or "ready").lower()
                    if status == "completed":
                        has_business_action = any(
                            not a.get("is_closing_popup") for a in executed_actions
                        )
                        if not has_business_action and not step_expected:
                            raise AIResponseError(
                                "AI 未执行任何业务动作且步骤无期望断言，拒绝直接判定完成"
                            )
                        step_result.ai_reasoning = ai_resp.get("reasoning", "")
                        break

                    if status == "blocked":
                        raise StepBlockedError(
                            f"AI 判定步骤阻塞: {ai_resp.get('reasoning') or '未说明原因'}"
                        )
                    if status in {"not_found", "ambiguous"}:
                        raise LocatorResolutionError(
                            f"AI 无法定位 Web 目标 ({status}): {ai_resp.get('reasoning') or '未说明原因'}"
                        )
                    if status != "ready":
                        raise AIResponseError(f"AI 返回未知闭环状态: {status}")

                    if ai_resp.get("is_closing_popup") and not settings.AI_AUTO_DISMISS_POPUP:
                        raise StepBlockedError("页面存在遮挡弹窗，但系统已禁用自动关闭弹窗")

                    lkey = self._loop_key(page_source, ai_resp)
                    seen_loops[lkey] = seen_loops.get(lkey, 0) + 1
                    if seen_loops[lkey] > 2:
                        raise LoopGuardError("Web 页面连续重复同一动作，触发防死循环熔断")

                    self.ctx.executor.execute(ai_resp)
                    executed_actions.append(ai_resp)
                    action_history.append(self._history_entry(ai_resp))
                    step_result.ai_instruction = json.dumps(
                        executed_actions, ensure_ascii=False
                    )
                    step_result.ai_reasoning = ai_resp.get("reasoning", "")

                    self.ctx.driver.wait_for_page_ready(
                        purpose=f"Web 步骤 {step_order} 动作 {atomic_idx} 后等待",
                        max_wait=6.0,
                    )
                    page_source, screenshot_path = self._capture_state(
                        step_id, f"_attempt{attempt}_a{atomic_idx}"
                    )
                else:
                    raise LoopGuardError(
                        f"单步骤原子动作超过上限 ({self.MAX_ATOMIC_ACTIONS}) 仍未完成"
                    )

                # 执行纯截图 AI 断言（100% 复用 AssertionExecutor）
                assertion_executor = AssertionExecutor(
                    driver=self.ctx.driver,
                    ai_service=self.ai_service,
                    screenshot_service=self.screenshot_service,
                    platform="web",
                    app_name=self.ctx.app.name if self.ctx.app else "WebApp",
                    execution_device_id=self.ctx.execution_device_id,
                )
                assertion_ok, final_screenshot = assertion_executor.execute_assertions(
                    step, step_result
                )
                if final_screenshot:
                    step_result.main_screenshot_path = final_screenshot

                if assertion_ok:
                    step_result.status = STEP_STATUS_SUCCESS
                    step_result.error_message = None
                    step_result.duration_ms = int((time.time() - started_at) * 1000)
                    self.ctx.db.commit()
                    self.reporter.publish_step_update(step_result)
                    self.ctx.logger.info(f"✅ [WebUI] 步骤 {step_order} 执行成功")
                    return True

                raise AssertionError(step_result.error_message or "步骤断言未通过")

            except Exception as exc:
                del self.ctx.action_trace[attempt_trace_start:]
                previous_feedback = str(exc)
                self.ctx.logger.warning(
                    f"⚠️ [WebUI] 步骤 {step_order} 第 {attempt}/{self.MAX_STEP_ATTEMPTS} 次尝试失败: {exc}"
                )
                if attempt < self.MAX_STEP_ATTEMPTS:
                    time.sleep(1.0)
                    continue
                step_result.status = STEP_STATUS_FAILED
                step_result.error_message = format_step_error(exc)
                step_result.duration_ms = int((time.time() - started_at) * 1000)
                self.ctx.db.commit()
                self.reporter.publish_step_update(step_result)
                return False

        return False

    def execute_nl_lines(self, lines: List[str], *, phase: str) -> bool:
        """执行自然语言条件步骤列表（前置/后置条件用，不写入主步骤表）。"""
        for idx, line in enumerate(lines, start=1):
            text = str(line or "").strip()
            if not text:
                continue
            self.ctx.action_trace_context = {
                "phase": phase,
                "step_order": idx,
                "step_action": text,
                "expected_result": "",
            }
            self.ctx.driver.wait_for_page_ready(purpose=f"Web {phase} #{idx} 等待")
            page_source, screenshot_path = self._capture_state(0, f"_{phase}_{idx}")
            action_history: List[Dict[str, Any]] = []
            for atomic_idx in range(1, 6):
                ai_resp = self.ai_service.get_action_sync(
                    nl_instruction=text,
                    page_source=page_source,
                    platform="web",
                    app_name=self.ctx.app.name if self.ctx.app else "WebApp",
                    screenshot_path=screenshot_path,
                    current_language=self.ctx.execution.app_language,
                    expected_result="",
                    action_history=list(action_history),
                    single_action_mode=True,
                    context_mode="web",
                )
                status = str((ai_resp or {}).get("status") or "ready").lower()
                if status == "completed":
                    break
                if status != "ready":
                    raise LocatorResolutionError(
                        f"Web {phase} #{idx} 执行失败 ({status}): {(ai_resp or {}).get('reasoning')}"
                    )
                self.ctx.executor.execute(ai_resp)
                action_history.append(self._history_entry(ai_resp))
                self.ctx.driver.wait_for_page_ready(max_wait=5.0)
                page_source, screenshot_path = self._capture_state(
                    0, f"_{phase}_{idx}_a{atomic_idx}"
                )
        return True
