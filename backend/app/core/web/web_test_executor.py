"""独立 WebUI 测试执行编排器（WebTestExecutor）。

与移动端 TestExecutor 完全解耦，不包含任何 Appium/ADB/WDA/APK/IPA 安装逻辑；
直接复用 ExecutionContext、ExecutionLoader、ExecutionReporter、AssertionExecutor、
ExecutionService 与 PlaywrightScriptService。
"""

import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional
from sqlalchemy.orm import Session

from app.config import settings
from app.core.execution.context import ExecutionContext
from app.core.execution.loader import ExecutionCancelled, ExecutionLoader
from app.core.execution.reporter import ExecutionReporter
from app.core.logger import (
    get_logger,
    reset_execution_log_context,
    set_execution_log_context,
)
from app.core.web.web_driver import WebDriver
from app.core.web.web_executor import WebActionExecutor
from app.core.web.web_step_runner import WebStepRunner
from app.enums import (
    EXECUTION_STATUS_FAILED,
    EXECUTION_STATUS_SUCCESS,
)
from app.models.test_case import TestCase, TestStep
from app.services.execution_service import ExecutionService

logger = get_logger()


class WebTestExecutor:
    """独立负责单个 Web 浏览器槽位上的用例执行。"""

    def __init__(self, db: Session, execution_device_id: int):
        self.ctx = ExecutionContext(db, execution_device_id)
        self.loader = ExecutionLoader()
        self.reporter = ExecutionReporter(self.ctx)
        self.step_runner = WebStepRunner(self.ctx, self.reporter)
        self.execution_service = ExecutionService(db)
        self.is_debug_mode: bool = False
        self.suite_context: Optional[Dict[str, Any]] = None

    def set_suite_context(
        self,
        suite_id: int,
        precondition_case_id: Optional[int],
        skip_module_ids: Optional[List[int]],
    ) -> None:
        self.suite_context = {
            "suite_id": suite_id,
            "precondition_case_id": precondition_case_id,
            "skip_module_ids": skip_module_ids or [],
        }

    def _resolve_entry_url(self) -> str:
        execution = self.ctx.execution
        if execution and getattr(execution, "web_version", None):
            url = str(execution.web_version.bundle_id or "").strip()
            if url:
                return url
        if self.ctx.app and getattr(self.ctx.app, "versions", None):
            web_versions = [
                v for v in self.ctx.app.versions
                if str(getattr(v.platform, "value", v.platform) or "").lower() == "web"
                and (v.bundle_id or "").strip()
            ]
            if web_versions:
                return str(web_versions[-1].bundle_id).strip()
        return ""

    def _suite_storage_state_path(self) -> Optional[str]:
        plan_exec_id = getattr(self.ctx.execution, "plan_execution_id", None)
        suite_id = (self.suite_context or {}).get("suite_id")
        if not plan_exec_id or not suite_id or not self.ctx.device:
            return None
        base_dir = Path(getattr(settings, "WEB_STORAGE_STATE_DIR", "/tmp/astra_web_states"))
        return str(
            base_dir / f"plan_{plan_exec_id}_suite_{suite_id}_dev_{self.ctx.device.id}.json"
        )

    @staticmethod
    def _parse_condition_lines(raw_text: Optional[str]) -> List[str]:
        if not raw_text:
            return []
        text = str(raw_text).strip()
        if not text:
            return []
        try:
            parsed = json.loads(text)
            if isinstance(parsed, list):
                lines = []
                for item in parsed:
                    if isinstance(item, str) and item.strip():
                        lines.append(item.strip())
                    elif isinstance(item, dict):
                        content = str(item.get("content") or item.get("text") or "").strip()
                        if content:
                            lines.append(content)
                return lines
        except Exception:
            pass
        return [line.strip() for line in text.splitlines() if line.strip()]

    def _run_suite_precondition_if_needed(self, state_path: Optional[str]) -> None:
        if self.is_debug_mode or not self.suite_context:
            return
        pre_case_id = self.suite_context.get("precondition_case_id")
        if not pre_case_id:
            return
        # 若已有登录态文件，说明同套件首条用例已跑过套件前置，直接跳过
        if state_path and os.path.exists(state_path):
            self.ctx.logger.info("♻️ [WebUI] 已加载套件 storage_state 登录态，跳过套件前置用例")
            return
        pre_case = self.ctx.db.query(TestCase).filter(TestCase.id == pre_case_id).first()
        if not pre_case:
            return
        pre_steps = (
            self.ctx.db.query(TestStep)
            .filter(TestStep.test_case_id == pre_case.id)
            .order_by(TestStep.step_order)
            .all()
        )
        lines = [s.action for s in pre_steps if (s.action or "").strip()]
        if lines:
            self.ctx.logger.info(f"🔧 [WebUI] 执行套件前置用例 #{pre_case.id}: {pre_case.title}")
            self.step_runner.execute_nl_lines(lines, phase="suite_precondition")
            if state_path:
                self.ctx.driver.export_storage_state(state_path)
                self.ctx.logger.info(f"💾 [WebUI] 已导出套件登录态 storage_state: {state_path}")

    def execute(self) -> None:
        final_status = None
        session_started = False
        log_context_token = None
        try:
            self.loader.load(self.ctx)
            log_context_token = set_execution_log_context(
                execution_id=self.ctx.execution.id,
                device_name=self.ctx.device.name,
                device_id=self.ctx.device.udid,
                plan_execution_id=getattr(self.ctx.execution, "plan_execution_id", "") or "",
            )
            self.step_runner.ai_service.logger = self.ctx.logger
            self.is_debug_mode = bool(getattr(self.ctx.execution, "is_debug_mode", False))

            if self.step_runner._is_cancelled():
                raise ExecutionCancelled("任务在启动前已被取消")

            entry_url = self._resolve_entry_url()
            device_info = {
                "id": self.ctx.device.id,
                "name": self.ctx.device.name,
                "platform": "web",
                "udid": self.ctx.device.udid,
                "appium_server_url": self.ctx.device.appium_server_url,
                "browser_config": getattr(self.ctx.device, "browser_config", None) or {},
            }
            app_info = {
                "name": self.ctx.app.name if self.ctx.app else "WebApp",
                "entry_url": entry_url,
                "bundle_id": entry_url,
            }

            self.ctx.driver = WebDriver(device_info, app_info, device_logger=self.ctx.logger)
            state_path = self._suite_storage_state_path()
            storage_state = (
                WebDriver.load_storage_state(state_path)
                if (state_path and not self.is_debug_mode)
                else None
            )

            self.ctx.logger.info(
                f"🚀 [WebUI] 启动独立浏览器会话 | 槽位={self.ctx.device.name} | 入口={entry_url or '空'}"
            )
            self.ctx.driver.start_session(entry_url=entry_url, storage_state=storage_state)
            session_started = True

            def _record_action(action: Dict[str, Any]) -> None:
                record = dict(self.ctx.action_trace_context)
                record["action"] = action
                self.ctx.action_trace.append(record)

            self.ctx.executor = WebActionExecutor(
                self.ctx.driver,
                device_info=device_info,
                execution_logger=self.ctx.logger,
                action_recorder=_record_action,
            )

            # 1. 套件前置（含 storage_state 导出）
            self._run_suite_precondition_if_needed(state_path)

            # 2. 用例级前置条件
            if not self.is_debug_mode and self.ctx.test_case and self.ctx.test_case.preconditions:
                pre_lines = self._parse_condition_lines(self.ctx.test_case.preconditions)
                if pre_lines:
                    self.ctx.logger.info(f"🔧 [WebUI] 执行用例前置条件 ({len(pre_lines)} 条)")
                    self.step_runner.execute_nl_lines(pre_lines, phase="case_precondition")

            # 3. 主体测试步骤
            steps = (
                self.ctx.db.query(TestStep)
                .filter(TestStep.test_case_id == self.ctx.test_case.id)
                .order_by(TestStep.step_order)
                .all()
            )
            all_success = self.step_runner.execute_all_steps(steps)
            final_status = EXECUTION_STATUS_SUCCESS if all_success else EXECUTION_STATUS_FAILED

        except ExecutionCancelled as exc:
            (self.ctx.logger or logger).info(str(exc))
            final_status = None
            return
        except Exception as exc:
            if self.step_runner._is_cancelled():
                return
            (self.ctx.logger or logger).error(f"❌ [WebUI] 执行失败: {exc}", exc_info=True)
            self.ctx.exec_device.status = EXECUTION_STATUS_FAILED
            self.ctx.exec_device.last_error = str(exc)
            self.ctx.exec_device.finished_at = datetime.now()
            self.ctx.db.commit()
            final_status = None
            self.execution_service.release_device_if_no_active_executions(self.ctx.device.id)
            self.ctx.db.commit()
            self.execution_service.update_execution_status(self.ctx.execution.id)
        finally:
            # 4. 后置条件
            try:
                if (
                    session_started
                    and not self.is_debug_mode
                    and not self.step_runner._is_cancelled()
                    and self.ctx.test_case
                    and self.ctx.test_case.postconditions
                ):
                    post_lines = self._parse_condition_lines(self.ctx.test_case.postconditions)
                    if post_lines:
                        self.ctx.logger.info(f"🧹 [WebUI] 执行后置条件 ({len(post_lines)} 条)")
                        self.step_runner.execute_nl_lines(post_lines, phase="postcondition")
            except Exception as post_err:
                (self.ctx.logger or logger).warning(f"[WebUI] 后置条件失败（不影响用例结果）: {post_err}")

            # 5. 落库终态 + 触发独立 Playwright 脚本沉淀
            if final_status is not None and not self.step_runner._is_cancelled():
                try:
                    self.ctx.exec_device.status = final_status
                    self.ctx.exec_device.action_trace = self.ctx.action_trace
                    self.ctx.exec_device.finished_at = datetime.now()
                    self.execution_service.release_device_if_no_active_executions(self.ctx.device.id)
                    self.ctx.db.commit()
                    if final_status == EXECUTION_STATUS_SUCCESS and not self.is_debug_mode:
                        self.execution_service.publish_successful_device_script(
                            self.ctx.exec_device.id
                        )
                    self.execution_service.update_execution_status(self.ctx.execution.id)
                except Exception as finish_err:
                    (self.ctx.logger or logger).error(f"[WebUI] 更新最终状态失败: {finish_err}")

            # 6. 关闭浏览器
            try:
                if self.ctx.driver:
                    self.ctx.driver.stop_session()
            finally:
                reset_execution_log_context(log_context_token)
