
import time
import json
import logging
import re
from typing import List, Optional, Dict, Any, Union
from datetime import datetime
from sqlalchemy.orm import Session

# Models
from app.models.device import Device
from app.models.app import App, AppVersion
from app.models.test_case import TestCase, TestStep
from app.models.module import BusinessModule
from app.models.execution import Execution, ExecutionDevice, ExecutionStepResult, AssertionStatusEnum
from app.models.assertion import AssertionTypeEnum

# Core & Utils
from app.core.app_driver import AppDriver
from app.core.executor import ActionExecutor
from app.core.logger import get_logger, get_device_logger, reset_execution_log_context, set_execution_log_context
from app.core.precondition_handler import get_precondition_handler

# Services
from app.services.ai_service import AIService
from app.services.screenshot_service import ScreenshotService, get_screenshot_service
from app.services.execution_service import ExecutionService
from app.services.app_installer import get_app_installer
from app.services.step_cache_service import get_step_cache_service

# New Components
from app.core.execution.context import ExecutionContext
from app.core.execution.loader import ExecutionCancelled, ExecutionLoader
from app.core.execution.session_manager import SessionManager
from app.core.execution.reporter import ExecutionReporter
from app.core.execution.step_runner import StepRunner
from app.utils.page_wait_utils import wait_for_page_ready
from app.enums import (
    EXECUTION_STATUS_FAILED,
    EXECUTION_STATUS_SUCCESS,
    STEP_STATUS_FAILED,
    STEP_STATUS_RUNNING,
    STEP_STATUS_SKIPPED,
    STEP_STATUS_SUCCESS,
    USER_CANCEL_MESSAGE,
)

# Constants
from app.constants import LANGUAGE_DISPLAY_NAMES


logger = get_logger()
RESTART_APP_PATTERN = re.compile(r"重启|restart.*app|relaunch|re.*launch|重新启动|关闭并重开", re.IGNORECASE)
RESTART_APP_READY_WAIT = {
    "max_wait": 15,
    "poll_interval": 1.0,
    "require_clickable": True,
    "require_loading_clear": True,
    "min_wait": 6.0,
}
# 后置操作只有一次 AI 规划机会时，弹框等异步界面可能晚于 XML 采集出现。
# 规划失败但尚未执行任何动作时，允许带最新页面重新规划；动作一旦下发则不重试，
# 避免 Confirm/Delete 这类不可回滚操作被执行两次。
POSTCONDITION_ACTION_MAX_ATTEMPTS = 3
POSTCONDITION_ACTION_RETRY_DELAY = 2.0
POSTCONDITION_ACTION_READY_WAIT = {
    "max_wait": 6,
    "poll_interval": 0.5,
    "require_clickable": True,
    "require_loading_clear": True,
    "min_wait": 0.8,
}
POSTCONDITION_TRANSIENT_STATUSES = frozenset({"not_found", "ambiguous", "blocked"})


class TestExecutor:
    """测试执行器 - 负责单个设备上的测试用例执行 (Facade)"""

    def __init__(self, db: Session, execution_device_id: int):
        # 初始化组件
        self.ctx = ExecutionContext(db, execution_device_id)
        self.loader = ExecutionLoader()
        self.session_manager = SessionManager(self.ctx)
        self.reporter = ExecutionReporter(self.ctx)
        self.step_runner = StepRunner(self.ctx, self.reporter)

        # 保留服务引用供 Legacy 方法使用
        self.ai_service = AIService()
        self.screenshot_service = get_screenshot_service()
        self.execution_service = ExecutionService(db)

        # 显式声明动态属性（避免 hasattr 检查）
        self._post_session_precondition_steps: Optional[List[str]] = None
        self._precondition_executor = None

        # 套件上下文（用于套件前置条件）
        self.suite_context: Optional[dict] = None
        self.suite_precondition_executed: bool = False

    def _wait_for_page_stable(
        self,
        max_wait: float = 5,
        poll_interval: float = 0.5,
        purpose: str = "页面稳定等待",
        require_clickable: bool = True,
        require_loading_clear: bool = True,
        min_wait: float = 0.6,
    ):
        """等待页面进入可继续执行的状态"""
        wait_for_page_ready(
            self.driver,
            self.logger,
            purpose=purpose,
            max_wait=max_wait,
            poll_interval=poll_interval,
            min_wait=min_wait,
            require_clickable=require_clickable,
            require_loading_clear=require_loading_clear,
        )

    def _capture_page_source(self) -> str:
        """获取页面 XML，并先清理遮挡应用窗口的 Android 系统浮层。

        必须走这个统一入口：Android 系统自动填充/短信读取浮层会独占窗口，
        page source 里只剩浮层，应用自身的输入框整棵子树都看不到。实测
        execution 4141 的验证码步骤就因此让 AI 退化成点击 android:id/content
        （浮层容器），把页面点离了验证码页。主体步骤早有清理，条件用例这条
        路径没有，才让同一个 bug 只在前置条件里复现。
        """
        page_source = self.driver.get_page_source()
        try:
            return self.driver.dismiss_android_autofill_overlay(page_source)
        except Exception as exc:
            self.logger.warning(f"Android 系统浮层清理失败，沿用原始页面 XML: {exc}")
            return page_source

    def _get_action_wait_profile(self, action_data: Dict[str, Any]) -> Dict[str, Any]:
        """根据动作类型返回等待配置"""
        action = (action_data or {}).get("action", "").lower()
        if (action_data or {}).get("is_closing_popup", False):
            action = "close_popup"

        if action == "close_popup":
            return {
                "max_wait": 3,
                "poll_interval": 0.3,
                "require_clickable": False,
                "require_loading_clear": False,
                "min_wait": 0.3,
            }

        if action in {"open_url", "deeplink", "scheme"}:
            return {
                "max_wait": 10,
                "poll_interval": 0.5,
                "require_clickable": True,
                "require_loading_clear": True,
                "min_wait": 1.0,
            }

        if action in {"input", "type", "swipe", "scroll"}:
            return {
                "max_wait": 4,
                "poll_interval": 0.4,
                "require_clickable": True,
                "require_loading_clear": False,
                "min_wait": 0.4,
            }

        return {
            "max_wait": 8,
            "poll_interval": 0.5,
            "require_clickable": True,
            "require_loading_clear": True,
            "min_wait": 0.8,
        }


    # ========== Properties Proxy (Backward Compatibility) ==========
    @property
    def db(self): return self.ctx.db
    @property
    def execution_device_id(self): return self.ctx.execution_device_id
    @property
    def execution(self): return self.ctx.execution
    @property
    def exec_device(self): return self.ctx.exec_device
    @property
    def device(self): return self.ctx.device
    @property
    def test_case(self): return self.ctx.test_case
    @property
    def app(self): return self.ctx.app
    @property
    def logger(self): return self.ctx.logger
    @logger.setter
    def logger(self, value): self.ctx.logger = value
    @property
    def driver(self): return self.ctx.driver
    @property
    def executor(self): return self.ctx.executor

    # ========== 静态辅助方法 ==========

    @staticmethod
    def _get_root_module_id(db: Session, module_id: Optional[int]) -> Optional[int]:
        """沿 parent_id 向上追溯，返回一级模块（根模块）的 ID。

        套件的 skip_precondition_module_ids 存放的是一级模块 ID，
        因此必须将前置用例所属模块追溯到根节点后再做比较。
        防御：parent_id 构成环路时最多追溯 20 层后停止。
        """
        if module_id is None:
            return None
        current_id = module_id
        for _ in range(20):  # 防止无限循环
            mod = db.query(BusinessModule).filter(BusinessModule.id == current_id).first()
            if mod is None:
                return current_id  # 找不到则原样返回
            if mod.parent_id is None:
                return mod.id   # 已是根节点
            current_id = mod.parent_id
        return current_id  # 超过 20 层兜底

    # ========== Suite Precondition Methods ==========

    def set_suite_context(self, suite_id: int, precondition_case_id: Optional[int], skip_module_ids: Optional[List[int]]):
        """设置套件上下文。

        注意：此方法在 execute() 之前被 execution_tasks.py 调用，
        彼时 ctx.logger 尚未由 ExecutionLoader.load() 初始化（值为 None），
        因此必须使用模块级 logger 而不是 self.logger。
        """
        self.suite_context = {
            "suite_id": suite_id,
            "precondition_case_id": precondition_case_id,
            "skip_module_ids": skip_module_ids or []
        }
        self.suite_precondition_executed = False
        # 使用模块级 logger，避免 ctx.logger 为 None 时报 AttributeError
        logger.info(f"设置套件上下文: 套件ID={suite_id}, 前置用例={precondition_case_id}, 跳过模块={skip_module_ids}")

    def _ensure_suite_context_loaded(self) -> None:
        """从数据库兜底加载当前用例所属测试套上下文。

        Celery 链式任务每个用例都会新建 TestExecutor 实例，任务分发阶段设置的
        suite_context 不能作为唯一事实来源。这里在上下文加载完成后，按本次测试计划、
        当前用例重新解析测试套，确保应用级前置条件和套件前置条件的“一次性”判断稳定。
        """
        if self.suite_context and self.suite_context.get("suite_id"):
            return

        plan_exec_id = getattr(self.execution, "plan_execution_id", None)
        if not plan_exec_id or not self.test_case:
            return

        try:
            from app.models.test_plan import TestPlanExecution, test_plan_suites
            from app.models.test_suite import TestSuite, test_suite_case_relation

            row = (
                self.db.query(TestSuite)
                .join(
                    test_suite_case_relation,
                    test_suite_case_relation.c.suite_id == TestSuite.id,
                )
                .join(
                    test_plan_suites,
                    test_plan_suites.c.test_suite_id == TestSuite.id,
                )
                .join(
                    TestPlanExecution,
                    TestPlanExecution.test_plan_id == test_plan_suites.c.test_plan_id,
                )
                .filter(
                    TestPlanExecution.id == plan_exec_id,
                    test_suite_case_relation.c.case_id == self.test_case.id,
                )
                .order_by(test_plan_suites.c.created_at, test_suite_case_relation.c.order, TestSuite.id)
                .first()
            )
            if not row:
                return

            self.suite_context = {
                "suite_id": row.id,
                "precondition_case_id": row.precondition_case_id,
                "skip_module_ids": row.skip_precondition_module_ids or [],
            }
            self.suite_precondition_executed = False
            self.logger.info(
                f"已从数据库加载套件上下文: 套件ID={row.id}, "
                f"前置用例={row.precondition_case_id}, 跳过模块={row.skip_precondition_module_ids}"
            )
        except Exception as e:
            self.logger.warning(f"从数据库加载套件上下文失败，按非套件执行处理: {e}")

    def _execute_suite_precondition_if_needed(self):
        """执行套件前置条件

        测试计划执行模式：通过 Redis 标记确保每台设备每个套件只执行一次，
        修复 chain 模式下实例变量被重置导致重复执行的 bug。
        单用例执行模式：保持原有实例变量逻辑。
        """
        if not self.suite_context:
            return

        case_id = self.suite_context.get("precondition_case_id")
        if not case_id:
            self.suite_precondition_executed = True
            return

        suite_id = self.suite_context.get("suite_id")
        plan_exec_id = self.execution.plan_execution_id

        if plan_exec_id:
            # 测试计划执行：通过 Redis 标记跨实例控制
            # 注意：Redis 操作包 try，但前置条件执行异常必须原样抛出不被误判

            # 步骤 1：查询 Redis 标记（允许失败，降级为实例标志）
            redis_client = None
            redis_key = None
            try:
                import redis as redis_lib
                from app.config import settings
                redis_client = redis_lib.from_url(settings.REDIS_URL, decode_responses=True)
                redis_key = f"suite_precond:{self._plan_run_scope(plan_exec_id)}:{self.device.id}:{suite_id}"
                already_done = redis_client.get(redis_key)
            except Exception as redis_get_err:
                self.logger.warning(f"Redis get 失败，降级为实例标志: {redis_get_err}")
                redis_client = None
                redis_key = None
                already_done = None

            if already_done:
                self.logger.info(
                    f"套件前置条件已在当前设备执行过，跳过 "
                    f"(plan_exec={plan_exec_id}, device={self.device.id}, suite={suite_id})"
                )
                self._record_skipped_precondition(case_id, "suite_precondition", "套件前置条件已在当前设备本次执行中完成")
                return

            # 步骤 2：执行前置条件（失败时必须原样抛出，不能被 Redis 异常覆盖）
            self.logger.info(f"====== 执行套件前置条件：用例ID={case_id} ======")
            self._execute_case_as_precondition(case_id, phase="suite_precondition")

            # 步骤 3：写入 Redis 标记（执行成功后，允许失败）
            if redis_client and redis_key:
                try:
                    timeout = getattr(self.execution, 'timeout', None) or 86400
                    redis_client.setex(redis_key, timeout, "1")
                except Exception as redis_set_err:
                    self.logger.warning(f"Redis setex 失败（不影响执行）: {redis_set_err}")
            else:
                # Redis 不可用，降级为实例标志
                self.suite_precondition_executed = True
        else:
            # 单用例执行：保持原有实例标志逻辑
            if self.suite_precondition_executed:
                return
            self.logger.info(f"====== 执行套件前置条件：用例ID={case_id} ======")
            self._execute_case_as_precondition(case_id, phase="suite_precondition")
            self.suite_precondition_executed = True

    def _record_skipped_precondition(self, case_id: int, phase: str, reason: str):
        """为已跳过的前置条件创建 skipped 步骤记录，供执行详情展示"""
        try:
            case = self.db.query(TestCase).filter(TestCase.id == case_id).first()
            case_title = case.title if case else f"用例#{case_id}"
            steps = self.db.query(TestStep).filter(
                TestStep.test_case_id == case_id
            ).order_by(TestStep.step_order).all()

            for step in steps:
                skip_record = ExecutionStepResult(
                    execution_device_id=self.execution_device_id,
                    test_step_id=step.id,
                    step_order=step.step_order,
                    status=STEP_STATUS_SKIPPED,
                    phase=phase,
                    ref_case_id=case_id,
                    ref_case_title=case_title,
                    step_action_snapshot=step.action,
                    step_expected_snapshot=step.expected_result,
                    error_message=reason,
                )
                self.db.add(skip_record)
            self.db.commit()
        except Exception as e:
            self.logger.warning(f"创建跳过记录失败（不影响执行）: {e}")

    def _execute_case_as_precondition(self, case_id: int, phase: str = "suite_precondition"):
        """执行前置/后置条件用例的所有步骤，并将每步结果落库"""
        case = self.db.query(TestCase).filter(TestCase.id == case_id).first()
        if not case:
            self.logger.error(f"条件用例不存在: ID={case_id}")
            raise Exception(f"条件用例不存在: ID={case_id}")

        self.logger.info(f"执行条件用例 [{phase}]: {case.title}")

        steps = self.db.query(TestStep).filter(
            TestStep.test_case_id == case_id
        ).order_by(TestStep.step_order).all()

        if not steps:
            self.logger.warning(f"条件用例无步骤: {case.title}")
            return

        for step in steps:
            if self._is_cancelled():
                self.logger.info(f"任务已取消，停止执行条件用例 [{phase}]")
                return

            self.ctx.action_trace_context = {
                "phase": phase,
                "step_order": step.step_order,
                "step_action": step.action,
                "expected_result": step.expected_result,
                "expected_image_url": step.expected_image_url,
                "ref_case_id": case.id,
                "ref_case_title": case.title,
            }

            # 创建步骤执行记录
            step_result = ExecutionStepResult(
                execution_device_id=self.execution_device_id,
                test_step_id=step.id,
                step_order=step.step_order,
                status=STEP_STATUS_RUNNING,
                phase=phase,
                ref_case_id=case_id,
                ref_case_title=case.title,
                step_action_snapshot=step.action,
                step_expected_snapshot=step.expected_result,
            )
            self.db.add(step_result)
            self.db.commit()
            self.db.refresh(step_result)

            max_attempts = 3
            step_success = False
            step_start_time = time.time()  # 记录步骤开始时间
            last_screenshot_path = None
            previous_failure_feedback = None

            for attempt in range(1, max_attempts + 1):
                attempt_trace_start = len(self.ctx.action_trace)
                completed_input_transaction = False
                try:
                    if self._cancel_step_if_needed(step_result):
                        return

                    if attempt > 1:
                        self.logger.warning(f"🔄 条件步骤重试 第{attempt}次/{max_attempts}")
                        time.sleep(2)
                        if self._cancel_step_if_needed(step_result):
                            return

                    if not self.driver.is_session_valid():
                        self.logger.warning("检测到会话已失效，尝试重连...")
                        if not self.driver.ensure_session():
                            if attempt == max_attempts:
                                raise Exception("会话重连失败")
                            continue

                    system_step_result = self._execute_condition_system_step(step, step_result, phase)
                    if system_step_result is not None:
                        if system_step_result:
                            step_success = True
                            break
                        if attempt == max_attempts:
                            raise Exception(f"条件系统步骤执行失败: {step.action}")
                        continue

                    page_source = self._capture_page_source()
                    screenshot_data = self.driver.get_screenshot_as_bytes()
                    screenshot_path = self.screenshot_service.save_screenshot(
                        screenshot_data, self.execution_device_id, step.id, suffix=f"_{phase}"
                    )
                    last_screenshot_path = screenshot_path

                    success, action_result = self.step_runner._execute_action(
                        step,
                        page_source,
                        screenshot_path,
                        step_result,
                        previous_failure_feedback=previous_failure_feedback,
                    )

                    if self._cancel_step_if_needed(step_result):
                        return

                    if success:
                        completed_input_transaction = bool(
                            self.step_runner.completed_declared_input_transaction(
                                action_result, step
                            )
                        )
                        # ===== 断言（仅在有预期结果时执行，与主体步骤逻辑一致）=====
                        if step.expected_result:
                            self.logger.info(f"🔍 [{phase}] 开始断言: '{step.expected_result}'")
                            try:
                                # 截一张断言用截图
                                assertion_screenshot_data = self.driver.get_screenshot_as_bytes()
                                assertion_screenshot_path = self.screenshot_service.save_screenshot(
                                    assertion_screenshot_data,
                                    self.execution_device_id,
                                    step.id,
                                    suffix=f"_{phase}_assert"
                                )
                                last_screenshot_path = assertion_screenshot_path
                                assertion_page_source = None
                                try:
                                    assertion_page_source = self._capture_page_source()
                                except Exception:
                                    pass

                                # 判断截图是否为占位图（FLAG_SECURE 场景）
                                is_placeholder = (not assertion_screenshot_data
                                                  or len(assertion_screenshot_data) < 500)
                                ai_assert_result = None
                                assertion_attempts = 3 if completed_input_transaction else 1
                                for assertion_attempt in range(1, assertion_attempts + 1):
                                    if assertion_attempt > 1:
                                        self._wait_for_page_stable(
                                            purpose=f"{phase} 输入提交后断言等待",
                                            max_wait=5,
                                            poll_interval=0.5,
                                            require_clickable=True,
                                            require_loading_clear=False,
                                            min_wait=1.0,
                                        )
                                        assertion_screenshot_data = self.driver.get_screenshot_as_bytes()
                                        assertion_screenshot_path = self.screenshot_service.save_screenshot(
                                            assertion_screenshot_data,
                                            self.execution_device_id,
                                            step.id,
                                            suffix=f"_{phase}_assert_{assertion_attempt}",
                                        )
                                        last_screenshot_path = assertion_screenshot_path
                                        assertion_page_source = self._capture_page_source()
                                        is_placeholder = (
                                            not assertion_screenshot_data
                                            or len(assertion_screenshot_data) < 500
                                        )
                                    ai_assert_result = self.ai_service.verify_result_sync(
                                        expected_result=step.expected_result,
                                        page_source=assertion_page_source,
                                        platform=self.device.platform.value,
                                        app_name=self.app.name if self.app else "Unknown",
                                        screenshot_path=None if is_placeholder else assertion_screenshot_path
                                    )
                                    if ai_assert_result.get("passed", False):
                                        break
                                if ai_assert_result.get("passed", False):
                                    self.logger.info(f"✅ [{phase}] 断言通过: '{step.expected_result}'")
                                    step_result.main_screenshot_path = assertion_screenshot_path
                                    step_result.status = STEP_STATUS_SUCCESS
                                    step_result.error_message = None
                                    step_result.from_cache = False
                                    step_result.duration_ms = int((time.time() - step_start_time) * 1000)
                                    step_result.finished_at = datetime.now()
                                    self.db.commit()
                                    step_success = True
                                    break
                                else:
                                    reason = ai_assert_result.get("reason", "AI判断未达预期")
                                    raise Exception(f"断言失败: {reason}")
                            except Exception as assert_err:
                                if "断言失败" in str(assert_err):
                                    raise
                                # 断言调用异常说明“无法证明步骤成立”，不能静默判成功：
                                # AI 超时/JSON 解析失败/截图异常都会走到这里，旧实现
                                # 把它们当成通过，会让后续主体步骤在错误页面上执行。
                                raise Exception(
                                    f"断言调用异常，无法确认步骤结果: {assert_err}"
                                ) from assert_err
                        else:
                            # 无预期结果：直接成功
                            step_result.status = STEP_STATUS_SUCCESS
                            step_result.error_message = None
                            step_result.from_cache = False
                            step_result.duration_ms = int((time.time() - step_start_time) * 1000)
                            step_result.finished_at = datetime.now()
                            step_result.main_screenshot_path = screenshot_path
                            self.db.commit()
                            self.logger.info(f"✓ 条件步骤完成: {step.action}")
                            step_success = True
                            break
                    else:
                        del self.ctx.action_trace[attempt_trace_start:]
                        if attempt == max_attempts:
                            raise Exception(f"条件步骤执行失败: {step.action}")
                        previous_failure_feedback = (
                            step_result.error_message or "条件步骤尚未完整完成"
                        )
                        continue

                except Exception as e:
                    del self.ctx.action_trace[attempt_trace_start:]
                    if self._cancel_step_if_needed(step_result):
                        return
                    self.logger.error(f"条件步骤异常 (第{attempt}次): {e}")
                    previous_failure_feedback = str(e)
                    try:
                        get_step_cache_service().delete_cache(
                            self.device.id,
                            step.id,
                            language=self.execution.app_language,
                        )
                    except Exception as cache_error:
                        self.logger.warning(f"条件步骤失败后清理缓存失败: {cache_error}")
                    if completed_input_transaction or attempt == max_attempts:
                        step_result.status = STEP_STATUS_FAILED
                        step_result.from_cache = False
                        step_result.duration_ms = int((time.time() - step_start_time) * 1000)
                        step_result.finished_at = datetime.now()
                        step_result.error_message = str(e)
                        if last_screenshot_path:
                            step_result.main_screenshot_path = last_screenshot_path
                        self.db.commit()
                        raise

            if not step_success:
                if self._cancel_step_if_needed(step_result):
                    return
                step_result.status = STEP_STATUS_FAILED
                step_result.from_cache = False
                step_result.duration_ms = int((time.time() - step_start_time) * 1000)
                step_result.finished_at = datetime.now()
                step_result.error_message = f"步骤未成功: {step.action}"
                if last_screenshot_path:
                    step_result.main_screenshot_path = last_screenshot_path
                self.db.commit()
                raise Exception(f"条件步骤未成功: {step.action}")

        self.logger.info(f"✓ 条件用例执行完成 [{phase}]: {case.title}")

    def _capture_condition_step_screenshot(
        self,
        step_result: ExecutionStepResult,
        phase: str,
        screenshot_step_id: int = 0,
    ) -> Optional[str]:
        """为前置/后置的直接操作步骤保存当前屏幕，失败时不影响原执行结果。"""
        try:
            screenshot_data = self.driver.get_screenshot_as_bytes()
            screenshot_path = self.screenshot_service.save_screenshot(
                screenshot_data,
                self.execution_device_id,
                screenshot_step_id,
                suffix=f"_{phase}"
            )
            step_result.main_screenshot_path = screenshot_path
            return screenshot_path
        except Exception as e:
            self.logger.warning(f"{phase} 步骤截图失败（不影响步骤状态）: {e}")
            return None

    def _execute_condition_system_step(self, step: TestStep, step_result: ExecutionStepResult, phase: str) -> Optional[bool]:
        """执行条件用例中的系统级步骤，返回 None 表示不是系统步骤。"""
        action_text = (step.action or "").strip()
        return self._execute_condition_system_action(
            action_text=action_text,
            step_result=step_result,
            phase=phase,
            screenshot_step_id=step.id,
        )

    def _execute_condition_system_action(
        self,
        action_text: str,
        step_result: ExecutionStepResult,
        phase: str,
        screenshot_step_id: int = 0,
    ) -> Optional[bool]:
        """执行前置/后置中的系统级直接操作，返回 None 表示不是系统操作。"""
        if not RESTART_APP_PATTERN.search(action_text):
            return None

        self.logger.info(f"🔄 检测到条件系统操作，直接重启 APP（phase={phase}，不走 AI、不走 deeplink）")
        bundle_id = self._resolve_bundle_id()
        if not bundle_id:
            step_result.status = STEP_STATUS_FAILED
            step_result.error_message = "APP 重启失败：bundle_id 为空"
            self.db.commit()
            self.logger.error("APP 重启失败：bundle_id 为空")
            return False

        success = self.driver.restart_app(bundle_id)
        if not success:
            step_result.status = STEP_STATUS_FAILED
            step_result.error_message = "APP 重启失败"
            self.db.commit()
            return False

        self._wait_for_page_stable(
            purpose=f"{phase}重启后页面稳定等待",
            **RESTART_APP_READY_WAIT,
        )
        self.ctx.action_trace.append({
            **self.ctx.action_trace_context,
            "action": {"action": "restart_app", "bundle_id": bundle_id},
        })
        try:
            self._capture_condition_step_screenshot(step_result, phase, screenshot_step_id)
        except Exception:
            pass

        step_result.status = STEP_STATUS_SUCCESS
        self.db.commit()
        self.logger.info(f"✓ 条件系统操作完成: {action_text}")
        return True


    # ========== Main Execute Flow ==========

    def execute(self) -> None:
        """主执行流程"""
        final_status = None
        should_run_postconditions = False
        app_session_started = False
        log_context_token = None
        try:
            # 1. 加载上下文
            self.loader.load(self.ctx)
            log_context_token = set_execution_log_context(
                execution_id=self.execution.id,
                device_name=self.device.name,
                device_id=self.device.udid,
                plan_execution_id=getattr(self.execution, "plan_execution_id", "") or "",
            )
            self.ai_service.logger = self.ctx.logger
            self.step_runner.ai_service.logger = self.ctx.logger
            self.session_manager.ai_service.logger = self.ctx.logger
            self._ensure_suite_context_loaded()

            # --- 读取调试模式标志 ---
            self.is_debug_mode = bool(getattr(self.execution, "is_debug_mode", False))
            try:
                import redis
                from app.config import settings
                redis_client = redis.from_url(settings.REDIS_URL, decode_responses=True)
                if self.is_debug_mode or redis_client.get(f"exec_debug_{self.execution.id}"):
                    self.is_debug_mode = True
                    self.logger.info("🛠️ [调试模式] 已开启：跳过所有前置环境准备工作，直接从当前设备状态开始执行！")
            except Exception as e:
                self.logger.warning(f"读取调试模式标识异常: {e}")

            # 执行前检查是否已取消
            if self._abort_if_cancelled("load"):
                return

            self.logger.info(f"开始执行任务 {self.execution.id}")

            # 2. 初始化会话
            self.session_manager.init_driver()
            has_suite_precondition = False
            should_run_app_preconditions = True

            # 3. 如果不是调试模式，按"是否配置了套件前置条件"决定是否跳过应用前置
            if not self.is_debug_mode:
                # 判断是否配置了套件前置条件（有 precondition_case_id 才算配置）
                has_suite_precondition = bool(
                    self.suite_context and self.suite_context.get("precondition_case_id")
                )

                should_run_app_preconditions = (
                    not has_suite_precondition or self._is_first_case_in_suite()
                )

                if not should_run_app_preconditions:
                    # 配置了套件前置 且不是该设备在该套件下的第一条用例：
                    # 应用级前置条件已经在首条用例完整执行过，后续用例保留设备现场。
                    self.logger.info("♻️ 套件应用级前置条件已在当前设备执行过，后续用例跳过全部 APP 前置条件")
                else:
                    # 两种情况都走完整应用前置：
                    # 1. 没有配置套件前置条件 → 每条用例都完整执行（含卸载安装）
                    # 2. 配置了套件前置条件 且 是第一条用例 → 正常重装，建立干净环境
                    if has_suite_precondition:
                        self.logger.info("🔧 套件第一条用例，执行应用前置条件（含重装），建立干净环境")
                    else:
                        self.logger.info("🔧 套件未配置前置条件，每条用例独立执行完整应用前置条件（含重装）")

                    self.session_manager.start_blank_session()

                    # 4. 执行内置前置条件（卸载/安装/清除数据），同时准备 post_session 步骤
                    self._execute_built_in_preconditions()
                    if self._abort_if_cancelled("built_in_preconditions"):
                        return

                    # 停止空白会话
                    self.session_manager.stop_session()
            else:
                self.logger.info("🛠️ [调试模式] 跳过启动空白会话和基础App环境清理(安装/卸载/清缓存)")

            # 5. 启动正式会话
            self.session_manager.start_session()
            app_session_started = True
            self.session_manager.init_executor()
            self.session_manager.init_popup_detector()
            if self._abort_if_cancelled("session_ready"):
                return

            # 6. 执行会话后前置条件（Scheme跳转/语言切换）- 调试模式下也跳过
            need_switch_language = True

            # 如果有自定义前置条件，检查是否已包含语言切换
            if should_run_app_preconditions and self._post_session_precondition_steps:
                for step in self._post_session_precondition_steps:
                    step_lower = step.lower()
                    if "language" in step_lower or "语言" in step_lower or "لغة" in step_lower:
                        need_switch_language = False
                        break

            # 执行自定义会话后前置条件
            if should_run_app_preconditions and hasattr(self, '_post_session_precondition_steps') and self._post_session_precondition_steps:
                if not self.is_debug_mode:
                    if hasattr(self, '_precondition_executor'):
                        self._precondition_executor.ctx.executor = self.executor
                        if not self._precondition_executor.execute_all(self._post_session_precondition_steps):
                            raise Exception("APP 会话后前置条件执行失败")
                        if self._abort_if_cancelled("post_session_preconditions"):
                            return
                else:
                    self.logger.info("🛠️ [调试模式] 跳过应用(APP)配置的自定义前置条件")

            if should_run_app_preconditions and need_switch_language and not self.is_debug_mode:
                self._execute_language_switch_if_needed()
            elif self.is_debug_mode:
                self.logger.info("🛠️ [调试模式] 跳过语言切换")
            elif not should_run_app_preconditions:
                self.logger.info("♻️ 应用级前置条件已执行过，跳过语言切换")

            if self._abort_if_cancelled("language_switch"):
                return

            if should_run_app_preconditions and has_suite_precondition and not self.is_debug_mode:
                self._mark_app_preconditions_completed()

            # 7. 判断并执行套件级前置条件
            if not self.is_debug_mode:
                self._execute_suite_precondition_if_needed()
            else:
                self.logger.info("🛠️ [调试模式] 跳过套件前置条件")

            if self._abort_if_cancelled("suite_precondition_check"):
                return

            # 8. 执行测试用例级前置条件
            if self.test_case.preconditions:
                if not self.is_debug_mode:
                    # skip_module_ids 的语义：跳过前置条件中引用用例所属模块在列表内的那些引用用例。
                    # 该判断在 _execute_preconditions() 内部逐条处理（通过 _execute_case_as_precondition
                    # → precondition_handler 的 ref_case.module_id in skip_module_ids 路径），
                    # 无需在此处做整体跳过——整体跳过反而会漏掉同一用例里属于不同模块的其他前置条件。
                    self._execute_preconditions()
                else:
                    self.logger.info("🛠️ [调试模式] 跳过当前用例自身的前置条件")

            if self._abort_if_cancelled("preconditions"):
                return

            # 9. 执行主体测试步骤
            steps = self.db.query(TestStep).filter(
                TestStep.test_case_id == self.test_case.id
            ).order_by(TestStep.step_order).all()

            all_success = self.step_runner.execute_all_steps(steps)
            self.logger.info(f"主体步骤执行完成 ({'成功' if all_success else '失败'})")

            # 记录最终状态（后置条件不影响此状态）
            final_status = EXECUTION_STATUS_SUCCESS if all_success else EXECUTION_STATUS_FAILED
            should_run_postconditions = True

        except ExecutionCancelled as e:
            if self.logger:
                self.logger.info(str(e))
            else:
                logger.info(str(e))
            final_status = None
            should_run_postconditions = False
            return
        except Exception as e:
            if self._is_cancelled():
                if self.logger:
                    self.logger.info(f"执行已被取消，跳过失败处理: {e}")
                else:
                    logger.info(f"执行已被取消，跳过失败处理: {e}")
                final_status = None
                should_run_postconditions = False
                return
            if self.logger:
                self.logger.error(f"执行失败: {e}", exc_info=True)
            self._handle_execution_failure(e)
            final_status = None  # 已在 _handle_execution_failure 中处理
            should_run_postconditions = app_session_started
            if not app_session_started and self.logger:
                self.logger.warning("正式 Appium 会话未启动成功，跳过后置条件，避免对空 driver 执行操作")
        finally:
            # 10. 执行后置条件（无论主体步骤成功/失败都执行；取消时跳过）
            # 先刷新确认当前状态
            try:
                self.db.refresh(self.exec_device)
            except Exception:
                pass
            is_cancelled_now = self._is_cancelled()

            if (not is_cancelled_now
                    and should_run_postconditions
                    and app_session_started
                    and getattr(self, 'test_case', None)
                    and getattr(self.test_case, 'postconditions', None)):
                try:
                    if not getattr(self, 'is_debug_mode', False):
                        self.logger.info("====== 执行后置条件 ======")
                        self._execute_postconditions()
                    else:
                        self.logger.info("🛠️ [调试模式] 跳过后置条件")
                except Exception as post_err:
                    self.logger.warning(f"后置条件执行失败（不影响用例结果）: {post_err}")

            # 11. 更新最终状态
            if final_status is not None and not is_cancelled_now:
                # 正常完成：executor 自己写状态
                try:
                    self.exec_device.status = final_status
                    self.exec_device.action_trace = self.ctx.action_trace
                    self.exec_device.finished_at = datetime.now()
                    self.execution_service.release_device_if_no_active_executions(self.device.id)
                    self.db.commit()
                    if (
                        final_status == EXECUTION_STATUS_SUCCESS
                        and not self.is_debug_mode
                    ):
                        self.execution_service.publish_successful_device_script(
                            self.exec_device.id
                        )
                    self.execution_service.update_execution_status(self.execution.id)
                except Exception as finish_err:
                    self.logger.error(f"更新最终状态失败: {finish_err}")
            elif is_cancelled_now:
                # 取消状态：cancel API 已写状态；这里兜底释放设备并触发 Execution 级聚合。
                try:
                    self.execution_service.release_device_if_no_active_executions(self.device.id)
                    self.db.commit()
                    self.execution_service.update_execution_status(self.execution.id)
                except Exception as cancel_finish_err:
                    self.logger.warning(f"取消后状态聚合失败（不影响结果）: {cancel_finish_err}")

            # 12. 清理资源（关闭 Appium session）
            try:
                self._cleanup()
            finally:
                reset_execution_log_context(log_context_token)

    def _cleanup(self):
        """清理资源"""
        self.session_manager.stop_session()
        # 注意：不在这里关闭 db 会话
        # 遵循"谁创建谁关闭"原则，db 由调用者（Celery 任务或 API 层）管理

    def _resolve_bundle_id(self):
        return self.session_manager.resolve_bundle_id()

    def _is_cancelled(self) -> bool:
        return self.step_runner._is_cancelled()

    def _abort_if_cancelled(self, phase: str) -> bool:
        if self._is_cancelled():
            self.logger.info(f"任务已被取消，跳过执行阶段: {phase}")
            return True
        return False

    def _mark_step_cancelled(self, step_result: ExecutionStepResult) -> None:
        """将条件/后置步骤标记为用户取消。"""
        step_result.status = STEP_STATUS_SKIPPED
        step_result.error_message = USER_CANCEL_MESSAGE
        self.db.commit()

    def _cancel_step_if_needed(self, step_result: Optional[ExecutionStepResult] = None) -> bool:
        """如果执行已取消，按需标记步骤并返回 True。"""
        if not self._is_cancelled():
            return False
        if step_result is not None:
            self._mark_step_cancelled(step_result)
        return True

    def _handle_execution_failure(self, error: Exception):
        """处理执行失败"""
        exec_device = self.db.query(ExecutionDevice).filter(
            ExecutionDevice.id == self.execution_device_id
        ).first()
        if exec_device:
            exec_device.status = EXECUTION_STATUS_FAILED
            exec_device.last_error = str(error)
            exec_device.finished_at = datetime.now()

            self.execution_service.release_device_if_no_active_executions(exec_device.device_id)

            self.db.commit()
            self.execution_service.update_execution_status(exec_device.execution_id)

    # ========== Legacy Methods (Preserved for 100% Validation) ==========

    def _execute_preconditions(self):
        """执行测试用例前置条件

        - ref_case 类型：走 _execute_case_as_precondition，步骤落库（phase=case_precondition）
        - action 类型：记录用例级前置步骤结果，再走 precondition_handler 执行
        """
        if not self.test_case.preconditions:
            self.logger.info("无前置条件需要执行")
            return

        self.logger.info("开始执行用例级前置条件")

        try:
            import json as _json
            try:
                conditions = _json.loads(self.test_case.preconditions)
                is_json_list = isinstance(conditions, list)
            except (_json.JSONDecodeError, TypeError):
                conditions = None
                is_json_list = False

            if is_json_list:
                # 结构化 JSON 格式（新数据）
                for condition_order, cond in enumerate(conditions, start=1):
                    if self._is_cancelled():
                        self.logger.info("任务已取消，停止执行用例级前置条件")
                        return

                    cond_type = cond.get("type", "action")

                    if cond_type == "ref_case":
                        # 引用用例：走落库路径，步骤记录含 phase=case_precondition
                        ref_case_id = cond.get("case_id")
                        if ref_case_id:
                            # 检查引用用例所属「一级模块」是否在 skip_module_ids 中
                            skip_module_ids = self.suite_context.get("skip_module_ids", []) if self.suite_context else []
                            if skip_module_ids:
                                ref_case = self.db.query(TestCase).filter(TestCase.id == ref_case_id).first()
                                if ref_case:
                                    root_mod_id = TestExecutor._get_root_module_id(self.db, ref_case.module_id)
                                    if root_mod_id in skip_module_ids:
                                        root_mod = self.db.query(BusinessModule).filter(BusinessModule.id == root_mod_id).first()
                                        module_name = root_mod.name if root_mod else f"模块#{root_mod_id}"
                                        self.logger.info(
                                            f"⏭️ 套件跳过模块配置：跳过前置用例 {ref_case.title} "
                                            f"(一级模块: {module_name}, case_id={ref_case_id})"
                                        )
                                        self._record_skipped_precondition(
                                            ref_case_id, "case_precondition",
                                            f"套件配置跳过该模块的前置条件 (一级模块: {module_name})"
                                        )
                                        continue
                            self.logger.info(f"执行用例级前置引用用例: case_id={ref_case_id}")
                            self._execute_case_as_precondition(ref_case_id, phase="case_precondition")

                    elif cond_type == "action":
                        # 操作指令：记录步骤结果后走 handler 路径（语言切换、卸载等系统操作）
                        action_text = cond.get("action") or cond.get("content") or ""
                        if action_text:
                            if self._is_cancelled():
                                self.logger.info("任务已取消，跳过用例级前置操作")
                                return

                            self.ctx.action_trace_context = {
                                "phase": "case_precondition",
                                "step_order": condition_order,
                                "step_action": action_text,
                            }

                            condition_start_time = time.time()
                            step_record = ExecutionStepResult(
                                execution_device_id=self.execution_device_id,
                                step_order=condition_order,
                                status=STEP_STATUS_RUNNING,
                                phase="case_precondition",
                                step_action_snapshot=action_text,
                            )
                            self.db.add(step_record)
                            self.db.commit()
                            self.db.refresh(step_record)

                            system_action_result = self._execute_condition_system_action(
                                action_text=action_text,
                                step_result=step_record,
                                phase="case_precondition",
                            )
                            if system_action_result is not None:
                                if not system_action_result:
                                    raise Exception(f"用例级前置系统操作失败: {action_text}")
                                continue

                            app_bundle_id = self._resolve_bundle_id()
                            skip_module_ids = []
                            if self.suite_context:
                                skip_module_ids = self.suite_context.get("skip_module_ids", [])
                            handler = get_precondition_handler(
                                self.driver,
                                self.device.platform.value,
                                app_bundle_id=app_bundle_id,
                                ai_service=self.ai_service,
                                skip_module_ids=skip_module_ids,
                                action_recorder=lambda action: self.ctx.action_trace.append({
                                    **self.ctx.action_trace_context, "action": action
                                }),
                            )
                            import json as _j
                            condition_trace_start = len(self.ctx.action_trace)
                            try:
                                handler.execute_preconditions(_j.dumps([cond]))
                                if self._cancel_step_if_needed(step_record):
                                    return
                                self._capture_condition_step_screenshot(
                                    step_record,
                                    "case_precondition",
                                    condition_order,
                                )
                                step_record.status = STEP_STATUS_SUCCESS
                                step_record.duration_ms = int((time.time() - condition_start_time) * 1000)
                                step_record.finished_at = datetime.now()
                                self.db.commit()
                            except Exception as e:
                                del self.ctx.action_trace[condition_trace_start:]
                                if self._cancel_step_if_needed(step_record):
                                    return
                                self._capture_condition_step_screenshot(
                                    step_record,
                                    "case_precondition",
                                    condition_order,
                                )
                                step_record.status = STEP_STATUS_FAILED
                                step_record.error_message = str(e)[:500]
                                step_record.duration_ms = int((time.time() - condition_start_time) * 1000)
                                step_record.finished_at = datetime.now()
                                self.db.commit()
                                raise

                            if self._is_cancelled():
                                self.logger.info("任务已取消，用例级前置操作完成后停止")
                                return
            else:
                # 旧格式（纯文本/非列表JSON）：走原有 handler 路径（兼容旧数据）
                self.ctx.action_trace_context = {
                    "phase": "case_precondition",
                    "step_order": 1,
                    "step_action": self.test_case.preconditions,
                }
                app_bundle_id = self._resolve_bundle_id()
                skip_module_ids = []
                if self.suite_context:
                    skip_module_ids = self.suite_context.get("skip_module_ids", [])
                handler = get_precondition_handler(
                    self.driver,
                    self.device.platform.value,
                    app_bundle_id=app_bundle_id,
                    ai_service=self.ai_service,
                    skip_module_ids=skip_module_ids,
                    action_recorder=lambda action: self.ctx.action_trace.append({
                        **self.ctx.action_trace_context, "action": action
                    }),
                )

                def step_executor(step):
                    """执行引用用例的单个步骤"""
                    self.ctx.action_trace_context = {
                        "phase": "case_precondition",
                        "step_order": step.step_order,
                        "step_action": step.action,
                        "expected_result": step.expected_result,
                        "expected_image_url": step.expected_image_url,
                    }
                    max_attempts = 3
                    for attempt in range(1, max_attempts + 1):
                        attempt_trace_start = len(self.ctx.action_trace)
                        try:
                            if self._is_cancelled():
                                return False
                            if attempt > 1:
                                self.logger.warning(f"🔄 前置条件步骤重试 第{attempt}次/{max_attempts}")
                                time.sleep(3)
                                if self._is_cancelled():
                                    return False
                            if not self.driver.is_session_valid():
                                if not self.driver.ensure_session():
                                    if attempt == max_attempts:
                                        return False
                                    continue
                            page_source = self._capture_page_source()
                            screenshot_data = self.driver.get_screenshot_as_bytes()
                            screenshot_path = self.screenshot_service.save_screenshot(
                                screenshot_data, self.execution_device_id, step.id, suffix="_precond"
                            )
                            ai_response = self.ai_service.get_action_sync(
                                nl_instruction=step.action,
                                page_source=page_source,
                                platform=self.device.platform.value,
                                app_name=self.app.name if self.app else "Unknown",
                                screenshot_path=screenshot_path,
                                current_language=self.execution.app_language,
                                expected_result=step.expected_result or "",
                            )
                            if self._is_cancelled():
                                return False
                            if not ai_response:
                                if attempt == max_attempts:
                                    return False
                                continue
                            success = True
                            if isinstance(ai_response, list):
                                for action in ai_response:
                                    if self._is_cancelled():
                                        return False
                                    success = self.executor.execute(action)
                                    if not success:
                                        break
                                    self._wait_for_page_stable(purpose="旧格式前置动作后等待", **self._get_action_wait_profile(action))
                            else:
                                if self._is_cancelled():
                                    return False
                                success = self.executor.execute(ai_response)
                                if success:
                                    self._wait_for_page_stable(purpose="旧格式前置动作后等待", **self._get_action_wait_profile(ai_response))
                            if self._is_cancelled():
                                return False
                            if success:
                                return True
                            if attempt == max_attempts:
                                return False
                        except Exception as e:
                            del self.ctx.action_trace[attempt_trace_start:]
                            self.logger.error(f"前置步骤异常 (第{attempt}次): {e}")
                            if attempt == max_attempts:
                                return False
                    return False

                if self._is_cancelled():
                    self.logger.info("任务已取消，跳过旧格式前置条件")
                    return
                success = handler.execute_preconditions(self.test_case.preconditions, step_executor)
                if self._is_cancelled():
                    self.logger.info("任务已取消，旧格式前置条件完成后停止")
                    return
                if not success:
                    raise Exception("旧格式前置条件执行失败")

            self.logger.info("用例级前置条件执行完成")

        except Exception as e:
            self.logger.error(f"用例级前置条件执行出错: {e}")
            raise


    def _is_first_case_in_suite(self) -> bool:
        """判断当前测试套在当前设备上是否还需要执行一次性 App 环境准备。

        只读取“应用前置已成功完成”标记，不在这里提前写标记。
        这样首条用例如果在 WDA、安装、语言切换等阶段失败，后续用例会继续尝试，
        不会因为已有更早执行记录而误跳过应用级前置条件。
        """
        plan_exec_id = getattr(self.execution, "plan_execution_id", None)

        # 非计划执行 → 始终全量执行（单用例执行走这里）
        if not plan_exec_id:
            return True

        suite_id = self._resolve_current_suite_id(plan_exec_id)
        if not suite_id and self._plan_has_suites(plan_exec_id):
            self.logger.warning(
                f"本次测试计划包含测试套，但当前用例未解析到所属套件，保守执行全量 App 重装 "
                f"(plan_exec={plan_exec_id}, device={self.device.id}, execution={self.execution.id})"
            )
            return True

        try:
            import redis as redis_lib
            from app.config import settings
            redis_client = redis_lib.from_url(settings.REDIS_URL, decode_responses=True)
            run_scope = self._plan_run_scope(plan_exec_id)
            if suite_id:
                redis_key = f"suite_app_precond_done:{run_scope}:{self.device.id}:{suite_id}"
                scope_label = f"套件 {suite_id}"
            else:
                redis_key = f"plan_app_precond_done:{run_scope}:{self.device.id}"
                scope_label = "测试计划"

            already_done = redis_client.get(redis_key)
            if already_done:
                self.logger.info(
                    f"♻️ 检测到{scope_label}应用级前置条件已完成，跳过 APP 前置 "
                    f"(plan_exec={plan_exec_id}, device={self.device.id})"
                )
                return False

            self.logger.info(
                f"🏁 {scope_label}当前设备尚未完成应用级前置条件，执行全量 APP 前置 "
                f"(plan_exec={plan_exec_id}, device={self.device.id})"
            )
            return True

        except Exception as e:
            self.logger.warning(f"计划启动标记 Redis 操作失败，降级为全量执行（保守策略）: {e}")
            return True  # Redis 不可用时保守处理：始终重装，保证环境正确性

    def _mark_app_preconditions_completed(self) -> None:
        """应用级前置条件全部成功后，标记当前计划/设备/测试套已完成。"""
        plan_exec_id = getattr(self.execution, "plan_execution_id", None)
        if not plan_exec_id:
            return

        suite_id = self._resolve_current_suite_id(plan_exec_id)
        if not suite_id and self._plan_has_suites(plan_exec_id):
            self.logger.warning(
                f"应用级前置条件已完成，但当前用例未解析到所属套件，不写完成标记 "
                f"(plan_exec={plan_exec_id}, device={self.device.id}, execution={self.execution.id})"
            )
            return

        try:
            import redis as redis_lib
            from app.config import settings
            redis_client = redis_lib.from_url(settings.REDIS_URL, decode_responses=True)
            run_scope = self._plan_run_scope(plan_exec_id)
            if suite_id:
                redis_key = f"suite_app_precond_done:{run_scope}:{self.device.id}:{suite_id}"
                scope_label = f"套件 {suite_id}"
            else:
                redis_key = f"plan_app_precond_done:{run_scope}:{self.device.id}"
                scope_label = "测试计划"

            redis_client.setex(redis_key, 86400, "1")
            self.logger.info(
                f"✅ {scope_label}应用级前置条件已完成并写入标记 "
                f"(plan_exec={plan_exec_id}, device={self.device.id})"
            )
        except Exception as e:
            self.logger.warning(f"写入应用级前置条件完成标记失败（后续用例将保守重新执行）: {e}")

    def _plan_run_scope(self, plan_exec_id: int) -> str:
        """隔离原计划与每一轮失败重试的一次性前置条件状态。"""
        rerun_batch_id = getattr(self.execution, "rerun_batch_id", None)
        return f"{plan_exec_id}:rerun:{rerun_batch_id}" if rerun_batch_id else str(plan_exec_id)

    def _resolve_current_suite_id(self, plan_exec_id: int) -> Optional[int]:
        """解析当前执行用例在本次计划中的套件 ID。"""
        suite_id = self.suite_context.get("suite_id") if self.suite_context else None
        if suite_id:
            return suite_id

        try:
            from app.models.test_plan import TestPlanExecution, test_plan_suites
            from app.models.test_suite import test_suite_case_relation

            row = (
                self.db.query(test_suite_case_relation.c.suite_id)
                .join(
                    test_plan_suites,
                    test_plan_suites.c.test_suite_id == test_suite_case_relation.c.suite_id,
                )
                .join(
                    TestPlanExecution,
                    TestPlanExecution.test_plan_id == test_plan_suites.c.test_plan_id,
                )
                .filter(
                    TestPlanExecution.id == plan_exec_id,
                    test_suite_case_relation.c.case_id == self.test_case.id,
                )
                .order_by(test_suite_case_relation.c.suite_id)
                .first()
            )
            if row:
                return row[0]
        except Exception as e:
            self.logger.warning(f"解析当前用例所属套件失败，降级为计划作用域: {e}")

        return None

    def _plan_has_suites(self, plan_exec_id: int) -> bool:
        """判断本次计划执行是否来自测试套配置。"""
        try:
            from app.models.test_plan import TestPlanExecution, test_plan_suites

            return (
                self.db.query(test_plan_suites.c.test_suite_id)
                .join(
                    TestPlanExecution,
                    TestPlanExecution.test_plan_id == test_plan_suites.c.test_plan_id,
                )
                .filter(TestPlanExecution.id == plan_exec_id)
                .first()
                is not None
            )
        except Exception as e:
            self.logger.warning(f"判断测试计划套件配置失败，保守按有测试套处理: {e}")
            return True

    def _resolve_latest_version(self, platform: str):
        """未指定执行版本时选择该 App 最新的可安装版本并写回 execution。"""
        platform = str(platform or "").lower()
        version_attr = "android_version_id" if platform == "android" else "ios_version_id"
        current_id = getattr(self.execution, version_attr, None)
        if current_id:
            return getattr(self.execution, "android_version" if platform == "android" else "ios_version")

        if not self.app or platform not in {"android", "ios"}:
            return None
        version = (
            self.db.query(AppVersion)
            .filter(
                AppVersion.app_id == self.app.id,
                AppVersion.platform == platform,
                AppVersion.bundle_id.isnot(None),
                AppVersion.install_url.isnot(None),
                AppVersion.install_url != "",
            )
            .order_by(
                AppVersion.updated_at.desc(),
                AppVersion.created_at.desc(),
                AppVersion.id.desc(),
            )
            .first()
        )
        if not version:
            return None

        setattr(self.execution, version_attr, version.id)
        self.db.commit()
        self.db.refresh(self.execution)
        self.logger.info(
            "未指定 %s App 版本，自动选择最新可安装版本: id=%s, version=%s",
            platform,
            version.id,
            version.version_name,
        )
        return version

    def _execute_built_in_preconditions(self):
        """
        执行内置前置条件流程

        优先使用APP配置的前置条件步骤，无配置时使用默认流程
        """
        platform = self.device.platform.value.lower()
        version = None

        if platform == "android" and self.execution.android_version_id:
            version = self.execution.android_version
        elif platform == "ios" and self.execution.ios_version_id:
            version = self.execution.ios_version
        else:
            version = self._resolve_latest_version(platform)

        if not version:
            raise RuntimeError(
                f"未找到 {platform} 可安装的 App 版本，无法执行卸载、安装和启动前置条件"
            )

        bundle_id = version.bundle_id

        # 检查APP是否配置了前置条件
        app_config = self.app.precondition_config if self.app else None
        platform_steps = None

        if app_config and isinstance(app_config, dict):
            platform_config = app_config.get(platform, {})
            platform_steps = platform_config.get("steps", [])

        if platform_steps:
            # 使用APP配置的前置条件执行器
            self.logger.info(f"====== 执行APP配置的前置条件 ({len(platform_steps)}步) ======")
            self._execute_app_precondition_steps(platform_steps, version, bundle_id)
        else:
            # 使用默认前置条件流程
            self.logger.info("====== 执行默认前置条件 ======")
            self._execute_default_preconditions(version, bundle_id)

    def _execute_app_precondition_steps(self, steps: list, version, bundle_id: str):
        """使用APP配置的前置条件执行器（第一条用例：执行重装步骤 + 准备 post_session 步骤）"""
        from app.core.app_precondition_executor import AppPreconditionExecutor, PreconditionContext

        ctx = PreconditionContext(
            db=self.db,
            driver=self.driver,
            executor=self.executor if self.executor else None,
            ai_service=self.ai_service,
            app=self.app,
            app_version=version,
            device=self.device,
            platform=self.device.platform.value.lower(),
            bundle_id=bundle_id,
            app_language=self.execution.app_language,
            app_default_language=self.execution.app_default_language,
            logger=self.logger,
            action_context_setter=self._set_action_trace_context,
        )

        executor = AppPreconditionExecutor(ctx)

        # 过滤出需要在会话启动前执行的步骤（系统级：卸载、安装）
        # 和会话启动后执行的步骤（UI交互）
        pre_session_steps = []
        post_session_steps = []

        for step in steps:
            step_lower = step.lower()
            if any(kw in step_lower for kw in ["卸载", "uninstall", "安装", "install"]):
                pre_session_steps.append(step)
            else:
                post_session_steps.append(step)

        # 执行会话前步骤（重装）
        if pre_session_steps:
            if not executor.execute_all(pre_session_steps):
                raise Exception("APP 会话前前置条件执行失败")

        # 保存后续步骤供会话启动后执行
        self._post_session_precondition_steps = post_session_steps
        self._precondition_executor = executor

    def _prepare_post_session_preconditions(self):
        """后续用例专用：仅准备 post_session UI 前置步骤，不执行重装。

        保留该方法用于兼容旧调用路径。当前测试套配置前置条件时，应用级前置条件
        按“每个设备每个测试套只执行一次”处理，后续用例不会再调用本方法。
        """
        from app.core.app_precondition_executor import AppPreconditionExecutor, PreconditionContext

        platform = self.device.platform.value.lower()
        version = None
        if platform == "android" and self.execution.android_version_id:
            version = self.execution.android_version
        elif platform == "ios" and self.execution.ios_version_id:
            version = self.execution.ios_version

        if not version:
            self.logger.info("未指定APP版本，跳过后续用例 post_session 前置条件准备")
            return

        bundle_id = version.bundle_id
        app_config = self.app.precondition_config if self.app else None

        if not app_config or not isinstance(app_config, dict):
            self.logger.info("APP未配置前置条件，跳过 post_session 准备")
            return

        platform_steps = app_config.get(platform, {}).get("steps", [])
        if not platform_steps:
            self.logger.info("APP前置条件步骤为空，跳过 post_session 准备")
            return

        # 仅保留 UI 级步骤（非重装步骤）
        post_session_steps = [
            s for s in platform_steps
            if not any(kw in s.lower() for kw in ["卸载", "uninstall", "安装", "install"])
        ]

        if not post_session_steps:
            self.logger.info("APP前置条件中无 UI 级步骤，跳过 post_session 准备")
            return

        ctx = PreconditionContext(
            db=self.db,
            driver=self.driver,
            executor=None,  # 此时 Appium 会话尚未启动，executor 稍后在步骤 6 中注入
            ai_service=self.ai_service,
            app=self.app,
            app_version=version,
            device=self.device,
            platform=platform,
            bundle_id=bundle_id,
            app_language=self.execution.app_language,
            app_default_language=self.execution.app_default_language,
            logger=self.logger,
            action_context_setter=self._set_action_trace_context,
        )
        executor = AppPreconditionExecutor(ctx)
        self._post_session_precondition_steps = post_session_steps
        self._precondition_executor = executor
        self.logger.info(f"✓ 后续用例 post_session 前置步骤已准备 ({len(post_session_steps)}步): {post_session_steps}")

    def _execute_default_preconditions(self, version, bundle_id: str):
        """执行默认前置条件流程：卸载 -> 安装"""
        self.logger.info(f"📱 APP: {self.app.name if self.app else 'Unknown'}")
        self.logger.info(f"📦 Bundle ID: {bundle_id}")
        self.logger.info(f"📌 版本: {version.version_name}")

        # Step 1: 卸载应用
        self.logger.info("🗑️  [1/3] 卸载应用...")
        try:
            if self.driver.is_app_installed(bundle_id):
                self.driver.uninstall_app(bundle_id)
                self.logger.info("✓ 应用卸载成功")
            else:
                self.logger.info("应用未安装，跳过卸载")
        except Exception as e:
            self.logger.warning(f"卸载失败（继续执行）: {e}")

        # Step 2: 安装应用
        self.logger.info("📥 [2/3] 安装应用...")
        try:
            install_url = version.install_url
            if not install_url:
                raise Exception("安装包URL为空")

            # 确保 URL 有协议前缀（使用 HTTP 避免 SSL 证书问题）
            if not install_url.startswith("http://") and not install_url.startswith("https://"):
                install_url = "http://" + install_url
            elif install_url.startswith("https://"):
                install_url = install_url.replace("https://", "http://", 1)

            self.logger.info(f"📦 安装包: {install_url}")

            try:
                # 尝试直接使用远程 URL
                self.driver.install_app(install_url)
                self.logger.info("✓ 应用安装成功")
            except Exception as e:
                error_msg = str(e)
                # SSL 证书问题或下载失败，回退到本地下载
                if "certificate" in error_msg.lower() or "download" in error_msg.lower() or "not accessible" in error_msg.lower():
                    self.logger.warning(f"远程安装失败，尝试本地下载: {e}")
                    from app.services.app_installer import get_app_installer
                    installer = get_app_installer()
                    local_path = installer.download_from_oss(
                        install_url,
                        f"{self.app.name}_{version.version_name}",
                        force_download=False
                    )
                    if not local_path:
                        raise Exception("安装包下载失败")
                    self.driver.install_app(local_path)
                    self.logger.info("✓ 应用安装成功（本地下载）")
                else:
                    raise
        except Exception as e:
            self.logger.error(f"安装失败: {e}")
            raise

        self.logger.info("🚀 [3/3] 打开应用...")
        self.logger.info("====== 默认前置条件执行完成 ======")

    def _set_action_trace_context(self, context: Dict[str, Any]) -> None:
        """更新动作轨迹上下文，ActionExecutor 仅在动作成功后读取并记录。"""
        self.ctx.action_trace_context = dict(context)

    def _execute_language_switch_if_needed(self):
        """
        检查是否需要执行语言切换
        只有当 目标语言 != 默认语言 时才执行切换
        """
        target_lang = self.execution.app_language
        default_lang = self.execution.app_default_language

        # 不需要切换的情况
        if not target_lang:
            self.logger.info("未设置目标语言，跳过语言切换")
            return
        if target_lang == default_lang:
            self.logger.info(f"目标语言({target_lang}) = 默认语言，跳过语言切换")
            return

        # 需要切换语言
        self.logger.info(f"需要切换语言: {default_lang or '未知'} -> {target_lang}")
        previous_action_context = dict(self.ctx.action_trace_context)
        language_step_order = len(self._post_session_precondition_steps or []) + 1
        self._set_action_trace_context({
            "phase": "app_precondition",
            "step_order": language_step_order,
            "step_action": f"切换应用语言为{LANGUAGE_DISPLAY_NAMES.get(target_lang.lower(), target_lang)}",
            "expected_result": None,
            "expected_image_url": None,
        })

        # 使用AI执行语言切换
        target_name = LANGUAGE_DISPLAY_NAMES.get(target_lang.lower(), target_lang)
        instruction = f"请检查当前页面【主要内容】的语言（如登录按钮、输入框提示语等）。如果内容已经是{target_name}则返回{{'action':'none','reasoning':'当前页面内容已是目标语言'}}；如果内容不是{target_name}，则点击语言切换按钮将语言切换为{target_name}。⚠️重要警告：不要只看右上角语言按钮的文字！那个按钮通常显示的是【切换到XX语言】，而不是当前语言。如果按钮上写着{target_name}，通常意味着当前不是{target_name}，需要点击它。"

        try:
            # 尝试最多3次
            max_retries = 3
            for attempt in range(1, max_retries + 1):
                page_source = self._capture_page_source()

                # 截图
                screenshot_data = self.driver.get_screenshot_as_bytes()
                screenshot_path = self.screenshot_service.save_screenshot(
                    screenshot_data, self.execution_device_id, 0, suffix=f"_lang_switch_{attempt}"
                )

                self.logger.info(f"🤖 AI识别语言切换... (尝试 {attempt}/{max_retries})")
                ai_result = self.ai_service.get_action_sync(
                    nl_instruction=instruction,
                    page_source=page_source,
                    platform=self.device.platform.value,
                    app_name=self.app.name if self.app else "Unknown",
                    screenshot_path=screenshot_path
                )

                if ai_result:
                    action = ai_result.get("action", "").lower()
                    if action == "none":
                        self.logger.info(f"✓ AI判断当前已是{target_lang}，无需切换")
                        return

                    success = self.executor.execute(ai_result)
                    if success:
                        self.logger.info(f"✓ 语言切换操作执行成功: {target_lang}")
                        time.sleep(2) # 等待刷新
                        return

                if attempt < max_retries:
                    time.sleep(3)

            self.logger.warning(f"❌ 语言切换失败 (已重试{max_retries}次)")

        except Exception as e:
            self.logger.warning(f"语言切换异常: {e}")
        finally:
            self.ctx.action_trace_context = previous_action_context

    def _execute_postconditions(self):
        """执行用例后置条件

        - 无论主体步骤成功/失败都执行（由 execute() 的 finally 块调用）
        - 后置条件失败不影响用例最终状态（调用方已 try-except 处理）
        - 后置条件步骤落库时 phase=postcondition
        """
        if not self.test_case.postconditions:
            return

        import json
        try:
            conditions = json.loads(self.test_case.postconditions)
        except (json.JSONDecodeError, TypeError):
            self.logger.warning("后置条件 JSON 解析失败，跳过后置条件执行")
            return

        if not conditions:
            return

        self.logger.info(f"执行后置条件，共 {len(conditions)} 项")

        for condition_order, cond in enumerate(conditions, start=1):
            if self._is_cancelled():
                self.logger.info("任务已取消，停止执行后置条件")
                return

            cond_type = cond.get("type", "action")

            if cond_type == "ref_case":
                # 引用用例类型：执行引用用例的所有步骤
                ref_case_id = cond.get("case_id")
                if not ref_case_id:
                    continue
                try:
                    self.logger.info(f"执行后置引用用例: case_id={ref_case_id}")
                    self._execute_case_as_precondition(ref_case_id, phase="postcondition")
                except Exception as e:
                    self.logger.warning(f"后置引用用例执行失败（继续下一项）: {e}")
                    # 后置条件单项失败不阻断后续后置条件
                    continue

            elif cond_type == "action":
                # 操作类型：直接执行 AI 操作步骤
                action_text = cond.get("action", "")
                if not action_text:
                    continue

                self.ctx.action_trace_context = {
                    "phase": "postcondition",
                    "step_order": condition_order,
                    "step_action": action_text,
                }

                if self._is_cancelled():
                    self.logger.info("任务已取消，跳过后置操作")
                    return

                # 先建立 step 记录，无论后续是否异常都能落库
                step_record = ExecutionStepResult(
                    execution_device_id=self.execution_device_id,
                    step_order=condition_order,
                    status=STEP_STATUS_RUNNING,
                    phase="postcondition",
                    step_action_snapshot=action_text,
                )
                self.db.add(step_record)
                self.db.commit()
                self.db.refresh(step_record)

                try:
                    system_action_result = self._execute_condition_system_action(
                        action_text=action_text,
                        step_result=step_record,
                        phase="postcondition",
                    )
                    if system_action_result is not None:
                        if not system_action_result:
                            raise Exception(f"后置系统操作失败: {action_text}")
                        continue

                    self._execute_postcondition_action(action_text, step_record)

                except Exception as e:
                    if self._cancel_step_if_needed(step_record):
                        return
                    # 异常时更新记录为 failed 再继续
                    self.logger.warning(f"后置操作执行失败（继续下一项）: {e}")
                    try:
                        step_record.status = STEP_STATUS_FAILED
                        step_record.error_message = str(e)[:500]
                        self.db.commit()
                    except Exception:
                        pass
                    continue

    def _execute_postcondition_action(
        self,
        action_text: str,
        step_record: ExecutionStepResult,
    ) -> bool:
        """执行单条后置操作指令。

        - 动作执行后等待页面稳定，避免下一条指令读到转场中的旧 XML；
        - AI 规划失败（not_found/ambiguous/blocked）且未执行任何动作时，
          带最新页面与失败原因重新规划，最多 ``POSTCONDITION_ACTION_MAX_ATTEMPTS`` 次；
        - 已经下发过动作后不再重试，避免不可回滚操作被重复执行。
        """
        feedback = None
        last_error = "后置操作执行失败"

        for attempt in range(1, POSTCONDITION_ACTION_MAX_ATTEMPTS + 1):
            if self._cancel_step_if_needed(step_record):
                return False
            if attempt > 1:
                self.logger.warning(
                    f"🔄 后置操作第 {attempt}/{POSTCONDITION_ACTION_MAX_ATTEMPTS} "
                    f"次尝试: {action_text}"
                )
                time.sleep(POSTCONDITION_ACTION_RETRY_DELAY)
                if self._cancel_step_if_needed(step_record):
                    return False

            page_source = self._capture_page_source()
            screenshot_data = self.driver.get_screenshot_as_bytes()
            screenshot_path = self.screenshot_service.save_screenshot(
                screenshot_data, self.execution_device_id, 0, suffix="_postcond"
            )

            ai_response = self.ai_service.get_action_sync(
                nl_instruction=action_text,
                page_source=page_source,
                platform=self.device.platform.value,
                app_name=self.app.name if self.app else "Unknown",
                screenshot_path=screenshot_path,
                current_language=self.execution.app_language,
                previous_failure_feedback=feedback,
            )

            if self._cancel_step_if_needed(step_record):
                return False

            if not ai_response:
                last_error = "AI 返回空结果"
                feedback = last_error
                continue

            actions = ai_response if isinstance(ai_response, list) else [ai_response]

            terminal = next(
                (
                    action for action in actions
                    if isinstance(action, dict)
                    and str(action.get("status") or "ready").lower()
                    in POSTCONDITION_TRANSIENT_STATUSES
                ),
                None,
            )
            if terminal is not None:
                status = str(terminal.get("status") or "").lower()
                reason = str(terminal.get("reasoning") or "未说明原因")
                last_error = f"AI 无法安全执行动作，状态={status}: {reason}"
                feedback = last_error
                self.logger.warning(
                    f"后置操作规划失败（第{attempt}次，未执行动作）: {last_error}"
                )
                continue

            executed_mutation = False
            try:
                for action in actions:
                    if self._cancel_step_if_needed(step_record):
                        return False
                    if not self.executor.execute(action):
                        raise ValueError("后置动作执行返回失败")
                    if isinstance(action, dict) and str(
                        action.get("action") or ""
                    ).lower() not in {"", "none", "wait"}:
                        executed_mutation = True
            except Exception as exc:
                # 动作是否已经下发无法确定，禁止重试以防重复副作用
                last_error = str(exc)
                self.logger.warning(f"后置操作执行失败（不重试）: {last_error}")
                break

            if executed_mutation:
                self._wait_for_page_stable(
                    purpose="后置动作后页面稳定等待",
                    **POSTCONDITION_ACTION_READY_WAIT,
                )

            step_record.status = STEP_STATUS_SUCCESS
            step_record.main_screenshot_path = screenshot_path
            self.db.commit()
            return True

        step_record.status = STEP_STATUS_FAILED
        step_record.error_message = (last_error or "后置操作执行失败")[:500]
        self.db.commit()
        return False

    def _record_skipped_precondition_from_json(self, preconditions_json: str, phase: str, reason: str):
        """解析 JSON 格式的前置条件，为引用用例创建 skipped 步骤记录"""
        if not preconditions_json:
            return

        import json
        try:
            conditions = json.loads(preconditions_json)
        except (json.JSONDecodeError, TypeError):
            return

        for cond in conditions:
            if cond.get("type") == "ref_case":
                ref_case_id = cond.get("case_id")
                if ref_case_id:
                    self._record_skipped_precondition(ref_case_id, phase, reason)
