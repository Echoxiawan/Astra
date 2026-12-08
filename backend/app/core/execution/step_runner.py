import time
import json
import re
import xml.etree.ElementTree as ET
from typing import List, Optional, Tuple, Any
from datetime import datetime
import httpx

from app.models.test_case import TestStep
from app.models.execution import ExecutionStepResult, AssertionStatusEnum
from app.core.execution.context import ExecutionContext
from app.core.execution.reporter import ExecutionReporter
from app.core.execution.errors import (
    AIResponseError,
    ActionExecutionError,
    CommitGuardError,
    DeviceInteractionError,
    LocatorResolutionError,
    LoopGuardError,
    StepBlockedError,
    format_step_error,
)
from app.services.ai_service import AIService
from app.services.screenshot_service import get_screenshot_service
from app.services.step_cache_service import get_step_cache_service
from app.config import settings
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
from app.utils.page_wait_utils import (
    build_page_signature,
    should_wait_for_clickable,
    has_clickable_elements,
    wait_for_page_ready,
)
from app.services.oss_service import get_oss_service
from app.utils.locator_stability import (
    assert_reusable_display_value,
    assert_reusable_locator,
    completed_declared_ios_keyboard_input,
    completed_declared_numeric_input_transaction,
    declared_ios_keyboard_input_progress,
    declared_input_key_repeat_limit,
)

RESTART_APP_READY_WAIT = {
    "max_wait": 15,
    "poll_interval": 1.0,
    "require_clickable": True,
    "require_loading_clear": True,
    "min_wait": 6.0,
}

class StepRunner:
    """负责执行测试步骤（包含 AI 动作执行、断言、重试逻辑）"""
    
    def __init__(self, ctx: ExecutionContext, reporter: ExecutionReporter):
        self.ctx = ctx
        self.reporter = reporter
        self.ai_service = AIService()
        self.screenshot_service = get_screenshot_service()
        # 当前尝试中已成功执行的非弹窗动作。提交类步骤重试前用它判断
        # 是否已经产生不可回滚的副作用。
        self._last_executed_actions: List[dict] = []
        # 最近一次成功的横向滑动（左/右）及其步骤序号。iOS 列表 cell 的
        # swipe actions 是瞬时状态，下一步骤开始时可能已自动回弹；保留该动作
        # 用于目标找不到时的一次性状态恢复。
        self._last_successful_swipe_action: Optional[dict] = None
        self._last_successful_swipe_step_order: Optional[int] = None

    def execute_all_steps(self, steps: List[TestStep]) -> bool:
        """执行所有测试步骤。

        执行前先一次性把所有步骤预创建为 pending，
        UI 打开即可看到完整步骤列表，随后逐步更新状态。
        """
        # ── 预创建所有步骤记录（pending）──────────────────────────────────
        step_results: dict[int, ExecutionStepResult] = {}  # step.id -> record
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
        # 刷新所有记录以获取数据库生成的 id
        for record in step_results.values():
            self.ctx.db.refresh(record)

        # ── 逐步执行 ──────────────────────────────────────────────────────
        all_success = True

        for step in steps:
            if self._is_cancelled():
                self._skip_remaining_steps(steps, step, step_results)
                break

            step_success = self._execute_step(step, step_results[step.id])

            if not step_success:
                all_success = False
                self._invalidate_case_cache_on_failure()
                self._skip_remaining_steps(steps, step, step_results)
                break

            time.sleep(1)

        return all_success

    def _invalidate_case_cache_on_failure(self) -> None:
        """主体用例失败时清理当前设备、当前语言下的整个用例步骤操作缓存。"""
        if self._is_cancelled():
            return

        case_id = self.ctx.test_case.id if self.ctx.test_case else None
        device_id = self.ctx.device.id if self.ctx.device else None
        language = self.ctx.execution.app_language if self.ctx.execution else None
        if not case_id or not device_id:
            return

        try:
            deleted = get_step_cache_service().delete_case_cache_for_device_language(
                case_id,
                device_id,
                language=language,
            )
            self.ctx.logger.info(
                f"🧹 用例执行失败，已清理当前设备/语言下的整个用例步骤缓存: "
                f"case={case_id}, device={device_id}, lang={language}, count={deleted}"
            )
        except Exception as e:
            self.ctx.logger.warning(
                f"用例失败后清理步骤缓存失败: "
                f"case={case_id}, device={device_id}, lang={language}, error={e}"
            )

    def _is_cancelled(self) -> bool:
        """检查是否已被取消
        
        取消来源：
        1. 计划取消 API 将 exec_device.status 设为 'cancelled'
        2. 单用例取消 API 将 exec_device.status 设为 'failed' 并写入取消原因
        """
        try:
            self.ctx.db.refresh(self.ctx.exec_device)
        except Exception:
            return False

        # 主路径：计划取消 API 直接设置 cancelled 状态
        if self.ctx.exec_device.status == EXECUTION_STATUS_CANCELLED:
            return True

        # 兼容路径：单用例取消（failed + 取消关键词）
        if self.ctx.exec_device.status == EXECUTION_STATUS_FAILED:
            error = self.ctx.exec_device.last_error or ""
            if "Cancelled" in error or "取消" in error:
                return True

        return False

    def _mark_step_cancelled(self, step_result: ExecutionStepResult) -> None:
        """将主体步骤标记为用户取消。"""
        step_result.status = STEP_STATUS_SKIPPED
        step_result.error_message = USER_CANCEL_MESSAGE
        self.ctx.db.commit()

    def _cancel_step_if_needed(self, step_result: ExecutionStepResult) -> bool:
        """如果执行已取消，标记步骤并返回 True。"""
        if not self._is_cancelled():
            return False
        self._mark_step_cancelled(step_result)
        return True

    def _skip_remaining_steps(
        self,
        all_steps: List[TestStep],
        current_step: TestStep,
        step_results: dict,
    ) -> None:
        """把剩余步骤（不含当前步）的已有记录更新为 skipped。"""
        try:
            current_index = all_steps.index(current_step)
            for remaining_step in all_steps[current_index + 1:]:
                record = step_results.get(remaining_step.id)
                if record:
                    record.status = STEP_STATUS_SKIPPED
                else:
                    # 防御：预创建记录缺失时回退到写新记录
                    skip_result = ExecutionStepResult(
                        execution_device_id=self.ctx.execution_device_id,
                        test_step_id=remaining_step.id,
                        step_order=remaining_step.step_order,
                        status=STEP_STATUS_SKIPPED,
                        step_action_snapshot=remaining_step.action,
                        step_expected_snapshot=remaining_step.expected_result,
                    )
                    self.ctx.db.add(skip_result)
            self.ctx.db.commit()
        except ValueError:
            pass

    def _execute_step(self, step: TestStep, step_result: ExecutionStepResult) -> bool:
        """执行单个测试步骤（支持最多3次重试）。

        step_result 由 execute_all_steps 预创建并传入，
        此处只负责更新状态，不再新建记录。
        """
        self.ctx.logger.debug(f"步骤结果记录 ID={step_result.id}")

        # 检查是否已被取消
        if self._cancel_step_if_needed(step_result):
            return False

        # 在任何 db.commit() 之前缓存步骤属性，防止 commit 后 ORM 对象过期导致 ObjectDeletedError
        step_order = step.step_order
        step_action = step.action
        step_expected = step.expected_result
        step_image_url = step.expected_image_url

        # 打印步骤详细信息
        self.ctx.logger.info(f"====== 开始执行步骤 {step_order}: {step_action} ======")
        self.ctx.logger.info(f"📋 步骤详情:")
        self.ctx.logger.info(f"  - 动作: {step_action}")
        if step_expected:
            self.ctx.logger.info(f"  - 期望结果: {step_expected}")
        if step_image_url:
            self.ctx.logger.info(f"  - 期望图片: {step_image_url}")
        self.ctx.logger.info(f"  - 步骤顺序: {step_order}")

        max_attempts = 3  # 最多尝试3次
        previous_failure_feedback = None
        commit_step = self._is_commit_step(step_action)
        step_started_at = time.time()

        for attempt in range(1, max_attempts + 1):
            if attempt > 1:
                if commit_step and self._has_commit_side_effect(
                    self._last_executed_actions
                ):
                    # 提交/支付/删除等动作一旦执行就无法回滚。重试会在新页面上
                    # 重新理解并再次提交，可能造成重复下单或重复扣款。
                    guard_error = CommitGuardError(
                        "提交类动作已执行但步骤未通过；为避免重复提交，"
                        "已停止自动重试，需人工确认执行结果"
                    )
                    self.ctx.logger.error(format_step_error(guard_error))
                    step_result.status = STEP_STATUS_FAILED
                    step_result.error_message = format_step_error(guard_error)
                    step_result.finished_at = datetime.now()
                    step_result.duration_ms = int(
                        (time.time() - step_started_at) * 1000
                    )
                    self.ctx.db.commit()
                    return False
                self.ctx.logger.warning(f"🔄 第 {attempt} 次尝试（共{max_attempts}次）...")
                self.ctx.logger.info("⏳ 等待5秒后重新理解页面...")
                time.sleep(5)
                # 每次重试前检查是否取消
                if self._cancel_step_if_needed(step_result):
                    return False
                # 重新加载 step 对象：db.commit() 会使 session 内所有对象过期，
                # 重试前必须 refresh，否则 _execute_step_once 内的 step.xxx 访问会触发 lazy load 失败
                try:
                    self.ctx.db.refresh(step)
                except Exception as refresh_err:
                    self.ctx.logger.error(f"❌ 步骤对象已失效（可能已被删除），终止重试: {refresh_err}")
                    step_result.status = STEP_STATUS_FAILED
                    step_result.error_message = "步骤在执行中被删除或会话失效"
                    step_result.finished_at = datetime.now()
                    step_result.duration_ms = 0
                    self.ctx.db.commit()
                    return False
                # 每次重试都打印原始用例
                self.ctx.logger.info(f"📋 重试步骤 {step_order}: {step_action}")

            attempt_trace_start = len(self.ctx.action_trace)
            success = self._execute_step_once(
                step, step_result, attempt,
                previous_failure_feedback=previous_failure_feedback,
            )

            if success:
                self.ctx.logger.info(f"✅ 步骤执行成功（第{attempt}次尝试）")
                return True
            else:
                # 失败尝试中已执行的动作不能进入最终成功脚本。
                del self.ctx.action_trace[attempt_trace_start:]
                if attempt < max_attempts:
                    self.ctx.logger.warning(f"❌ 第{attempt}次尝试失败: {step_result.error_message}")
                    self.ctx.logger.info(f"将进行第{attempt + 1}次尝试...")
                    # 把本次失败原因带进下一次尝试，避免 AI 在温度=0 下重复
                    # 同样的误判或错误定位器，陷入无记忆重试的死循环。
                    previous_failure_feedback = step_result.error_message
                else:
                    self.ctx.logger.error(f"❌ 步骤执行失败，已尝试{max_attempts}次")
                    return False

        return False

    _COMMIT_INTENT_RE = re.compile(
        r"提交|确认|确定|支付|付款|买入|卖出|下单|购买|转账|提现|充值|"
        r"发送|删除|解绑|注销|退出登录|清空|重置|取消订单|确认订单|"
        r"\bsubmit\b|\bconfirm\b|\bpay\b|\bpurchase\b|\bbuy\b|\bsell\b|"
        r"\border\b|\btransfer\b|\bwithdraw\b|\bsend\b|\bdelete\b|"
        r"\bremove\b|\blogout\b|\breset\b",
        re.IGNORECASE,
    )

    @classmethod
    def _is_commit_step(cls, action_text: str) -> bool:
        """判断步骤是否包含不可重复执行的提交类意图。

        只按通用语义动词判断，不依赖具体业务文案或资源 id。
        """
        return bool(cls._COMMIT_INTENT_RE.search(str(action_text or "")))

    @staticmethod
    def _has_commit_side_effect(actions: List[dict]) -> bool:
        """已执行动作中是否已经产生不可回滚的副作用。

        输入/等待/滑动/跳转可以安全重试（输入会先清空，滑动无业务后果）；
        点击/长按在提交类步骤中保守视为可能已提交。若动作显式带
        mutation_class=commit，则无论类型都视为已提交。
        """
        for action in actions or ():
            if not isinstance(action, dict):
                continue
            if str(action.get("mutation_class") or "").lower() == "commit":
                return True
            kind = str(action.get("action") or "").lower()
            if kind in {
                "input", "type", "wait", "swipe", "scroll",
                "open_url", "deeplink", "scheme",
            }:
                continue
            if kind in {"click", "tap", "long_press"}:
                return True
        return False

    def _execute_step_once(
        self, step: TestStep, step_result: ExecutionStepResult, attempt: int,
        previous_failure_feedback: Optional[str] = None,
    ) -> bool:
        """执行单次步骤尝试"""
        start_time = time.time()
        # 每次尝试都以空的已执行动作集合开始；上一次尝试的结果由
        # `_execute_step` 在重试前读取，用于提交类动作的幂等保护。
        self._last_executed_actions = []
        # 局部变量，用于异常捕获时使用
        pre_action_screenshot = None
        trace_start = len(self.ctx.action_trace)
        
        try:
            self.ctx.action_trace_context = {
                "phase": "main",
                "step_order": step.step_order,
                "step_action": step.action,
                "expected_result": step.expected_result,
                "expected_image_url": step.expected_image_url,
            }
            step_result.status = STEP_STATUS_RUNNING
            # 重试前先清空上一轮的错误，避免脏值导致本轮错误信息不落库、
            # previous_failure_feedback 继续沿用旧的失败原因。
            step_result.error_message = None
            self.ctx.db.commit()
            
            # ========== 会话有效性检查 ==========
            if not self.ctx.driver.is_session_valid():
                self.ctx.logger.warning("检测到 Appium 会话已失效，尝试重连...")
                if self.ctx.driver.ensure_session():
                    self.ctx.logger.info("✓ 会话重连成功")
                else:
                    self.ctx.logger.error("❌ 会话重连失败")
                    step_result.status = STEP_STATUS_FAILED
                    step_result.error_message = "Appium 会话断开且重连失败"
                    step_result.finished_at = datetime.now()
                    self.ctx.db.commit()
                    return False
            
            # 上一步横向滑动的瞬时展开态会被 get_page_source 重置。
            # 紧邻的下一步跳过所有 XML 拉取/页面稳定等待，改用轻量元素查找。
            if self._is_post_swipe_step(getattr(step, "step_order", None)):
                self.ctx.logger.info("📄 [1/5] 上一步为横向滑动，跳过 XML 拉取以保留瞬时展开态")
                page_source = ""
                compressed_source = ""
            else:
                self.ctx.logger.info("📄 [1/5] 获取页面源码...")
                page_source = self.ctx.driver.get_page_source()
                page_source = self.ctx.driver.dismiss_android_autofill_overlay(page_source)

                # 智能等待
                self.ctx.logger.info("⏳ [2/5] 检查是否需要等待开屏页/加载页...")

                if should_wait_for_clickable(page_source, None):
                    self.ctx.logger.warning("⚠️  检测到启动页/加载页，等待可点击元素出现...")
                    wait_start = time.time()
                    max_wait_secs = 60

                    while True:
                        if self._is_cancelled():
                            self.ctx.logger.info("任务已取消，停止等待")
                            self._mark_step_cancelled(step_result)
                            return False

                        elapsed = time.time() - wait_start
                        if elapsed > max_wait_secs:
                            error_msg = f"❌ 等待可点击元素超时({max_wait_secs}秒)，页面可能一直为加载状态"
                            self.ctx.logger.error(error_msg)
                            step_result.error_message = error_msg
                            step_result.status = STEP_STATUS_FAILED
                            self.ctx.db.commit()
                            return False

                        time.sleep(2)
                        page_source = self.ctx.driver.get_page_source()
                        page_source = self.ctx.driver.dismiss_android_autofill_overlay(page_source)

                        if has_clickable_elements(page_source):
                            self.ctx.logger.info(f"✓ 检测到可点击元素出现，等待了 {elapsed:.1f} 秒")
                            break
                else:
                    self.ctx.logger.info("✓ 页面已有可点击元素，无需等待")

                self._wait_for_page_stable(
                    purpose="步骤执行前页面稳定确认",
                    max_wait=8,
                    poll_interval=0.8,
                    require_clickable=True,
                    require_loading_clear=True,
                    min_wait=1.0,
                )
                page_source = self.ctx.driver.get_page_source()
                # 页面稳定等待期间系统自动填充浮层可能再次出现。最终交给 AI 的 XML
                # 必须再次清理，不能复用步骤开始时的一次性检查结果。
                page_source = self.ctx.driver.dismiss_android_autofill_overlay(page_source)

                self.ctx.logger.info(f"✓ 最终页面源码长度: {len(page_source)} 字符")

                # 第一次传给 AI 使用完整源码（压缩由 AI 服务内部在重试时按需处理）
                self.ctx.logger.info("🗜️  [3/5] 处理页面源码...")
                compressed_source = page_source
                self.ctx.logger.info(f"✓ 使用完整源码传给 AI: {len(page_source)} 字符")
            
            self.ctx.logger.info("📸 [4/5] 捕获执行前截图...")
            try:
                screenshot_data = self.ctx.driver.get_screenshot_as_bytes()
            except Exception as screenshot_error:
                raise DeviceInteractionError(
                    f"执行前截图失败: {screenshot_error}"
                ) from screenshot_error
            pre_action_screenshot = self.screenshot_service.save_screenshot(
                screenshot_data, self.ctx.execution_device_id, step.id, suffix="pre_action"
            )
            self.ctx.logger.info(f"✓ 截图已保存: {pre_action_screenshot}")
            
            # 执行动作
            self.ctx.logger.info(f"🎯 [5/5] 执行动作: {step.action}")

            # ---- 系统级关键词拦截（不走 AI，直接执行）----
            action_text = (step.action or "").strip()
            _RESTART_PATTERN = re.compile(r"重启|restart.*app|relaunch|re.*launch|重新启动|关闭并重开", re.IGNORECASE)
            if _RESTART_PATTERN.search(action_text):
                self.ctx.logger.info("🔄 检测到重启关键词，直接重启 APP（不走 AI）")
                # 从 execution 关联的对应平台 app_version 取 bundle_id
                try:
                    execution = self.ctx.exec_device.execution
                    platform = (self.ctx.device.platform or "android").lower()
                    app_version = execution.android_version if platform == "android" else execution.ios_version
                    bundle_id = app_version.bundle_id if app_version else ""
                except Exception as e:
                    self.ctx.logger.warning(f"获取 bundle_id 失败: {e}")
                    bundle_id = ""
                if not bundle_id:
                    self.ctx.logger.error("❌ APP 重启失败：无法获取 bundle_id")
                    step_result.status = STEP_STATUS_FAILED
                    step_result.error_message = "APP 重启失败：bundle_id 为空"
                    step_result.finished_at = datetime.now()
                    step_result.duration_ms = int((time.time() - start_time) * 1000)
                    self.ctx.db.commit()
                    return False
                ok = self.ctx.driver.restart_app(bundle_id)
                if ok:
                    self.ctx.logger.info("✅ APP 已重启")
                    self._wait_for_page_stable(
                        purpose="主体步骤重启后页面稳定等待",
                        **RESTART_APP_READY_WAIT,
                    )
                    self.ctx.action_trace.append({
                        **self.ctx.action_trace_context,
                        "action": {"action": "restart_app", "bundle_id": bundle_id},
                    })
                    step_result.status = STEP_STATUS_SUCCESS
                    step_result.finished_at = datetime.now()
                    step_result.duration_ms = int((time.time() - start_time) * 1000)
                    self.ctx.db.commit()
                    return True
                else:
                    self.ctx.logger.error("❌ APP 重启失败")
                    step_result.status = STEP_STATUS_FAILED
                    step_result.error_message = "APP 重启失败（bundle_id 为空或 Appium 报错）"
                    step_result.finished_at = datetime.now()
                    step_result.duration_ms = int((time.time() - start_time) * 1000)
                    self.ctx.db.commit()
                    return False
            # ---- 系统级关键词拦截结束 ----

            success, ai_result = self._execute_action(
                step, compressed_source, pre_action_screenshot, step_result,
                previous_failure_feedback=previous_failure_feedback,
            )

            
            if not success:
                if self._is_cancelled():
                    self.ctx.logger.info("任务已取消（动作执行返回后检测到），不覆盖步骤状态")
                    return False
                self.ctx.logger.error(f"❌ 步骤执行失败: {step_result.error_message}")
                step_result.status = STEP_STATUS_FAILED
                step_result.main_screenshot_path = pre_action_screenshot
                duration_ms = int((time.time() - start_time) * 1000)
                step_result.duration_ms = duration_ms
                step_result.finished_at = datetime.now()
                self.ctx.db.commit()
                self.reporter.publish_step_update(step_result)
                return False
            
            # 等待页面稳定并完成转场动画（智能等待替代固定时间）
            self.ctx.logger.info("⏳ 等待页面转场稳定...")
            self._wait_after_action(ai_result, purpose="动作后等待")
            
            # 执行断言
            self.ctx.logger.info("🔍 开始执行断言...")
            transient_swipe = self._result_ends_with_transient_swipe(ai_result)
            assertion_success, assertion_screenshot = self._execute_assertions(
                step, step_result, transient_swipe=transient_swipe
            )
            
            if assertion_screenshot:
                step_result.main_screenshot_path = assertion_screenshot
                self.ctx.db.commit()
                self.ctx.logger.info(f"📸 主截图已保存: {assertion_screenshot}")
            
            # 执行断言后、准备写入最终状态前，再次检查取消状态
            # 防止 cancel API 已把该 step 设为 skipped，此处再覆盖为 success/failed
            if self._is_cancelled():
                self.ctx.logger.info("任务已取消（断言完成后检测到），不覆盖步骤状态")
                return False

            # 设置最终状态
            if assertion_success:
                step_result.status = STEP_STATUS_SUCCESS
                step_result.error_message = None
                self.ctx.logger.info("✅ 步骤断言通过")

                # AI 动作已由生成校验层和执行层双重保证为纯元素定位，可安全复用。
                if ai_result:
                    step_cache_service = get_step_cache_service()
                    app_lang = self.ctx.execution.app_language
                    step_cache_service.set_cache(self.ctx.device.id, step.id, ai_result, language=app_lang)
                    self.ctx.logger.info(f"💾 成功写入设备级缓存: device={self.ctx.device.id}, step={step.id}")
            else:
                step_result.status = STEP_STATUS_FAILED
                self.ctx.logger.error("❌ 步骤断言失败")
                # 清除缓存
                step_cache_service = get_step_cache_service()
                step_cache_service.delete_cache(self.ctx.device.id, step.id, language=self.ctx.execution.app_language)

            duration_ms = int((time.time() - start_time) * 1000)
            step_result.duration_ms = duration_ms
            step_result.finished_at = datetime.now()
            self.ctx.db.commit()

            # 推送更新
            self.reporter.publish_step_update(step_result)

            return assertion_success
            
        except Exception as e:
            del self.ctx.action_trace[trace_start:]
            # 如果已取消，就不覆盖 cancel API 已写的 skipped 状态
            if self._is_cancelled():
                self.ctx.logger.info("任务已取消（异常路径检测到）")
                return False
            duration_ms = int((time.time() - start_time) * 1000)
            step_result.status = STEP_STATUS_FAILED
            step_result.duration_ms = duration_ms
            step_result.error_message = format_step_error(e)
            step_result.main_screenshot_path = pre_action_screenshot
            self.ctx.db.commit()
            return False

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
            self.ctx.driver,
            self.ctx.logger,
            purpose=purpose,
            max_wait=max_wait,
            poll_interval=poll_interval,
            min_wait=min_wait,
            require_clickable=require_clickable,
            require_loading_clear=require_loading_clear,
        )

    def _get_action_wait_profile(self, action_data: Any) -> dict:
        """根据动作类型返回等待配置"""
        if isinstance(action_data, list):
            action = ""
        else:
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

        if action in {"input", "type"}:
            return {
                "max_wait": 4,
                "poll_interval": 0.4,
                "require_clickable": True,
                "require_loading_clear": False,
                "min_wait": 0.4,
            }

        if action in {"open_url", "deeplink", "scheme"}:
            return {
                "max_wait": 10,
                "poll_interval": 0.5,
                "require_clickable": True,
                "require_loading_clear": True,
                "min_wait": 1.0,
            }

        if action in {"swipe", "scroll"}:
            return {
                # 滑动后的快捷操作/展开状态是瞬时的。旧配置等待 4 秒页面稳定，
                # 很容易跨过 iOS swipe actions 的自动收起窗口。
                "max_wait": 1.5,
                "poll_interval": 0.25,
                "require_clickable": True,
                "require_loading_clear": False,
                "min_wait": 0.2,
            }

        return {
            "max_wait": 8,
            "poll_interval": 0.5,
            "require_clickable": True,
            "require_loading_clear": True,
            "min_wait": 0.8,
        }

    def _wait_after_action(self, action_data: Any, purpose: str) -> None:
        """动作执行后按动作类型等待页面恢复可交互。

        iOS 的 get_page_source 会重建 accessibility hierarchy，把
        UITableViewCell swipe actions 等瞬时状态重置收回。因此滑动后
        只做短暂固定等待，不进入会反复拉取 XML 的页面稳定等待。
        """
        profile = self._get_action_wait_profile(action_data)
        action = str((action_data or {}).get("action") or "").lower()
        if action in {"swipe", "scroll"}:
            time.sleep(profile["min_wait"])
            return
        self._wait_for_page_stable(purpose=purpose, **profile)

    @staticmethod
    def _action_history_entry(action: dict) -> dict:
        """构造不回传敏感输入值的成功动作摘要。"""
        locator = action.get("locator")
        return {
            "action": action.get("action"),
            "locator": locator if isinstance(locator, dict) else None,
            "direction": action.get("swipe_direction"),
            "is_closing_popup": bool(action.get("is_closing_popup")),
            "result": "success",
        }

    @staticmethod
    def _action_loop_key(page_source: str, action: dict) -> str:
        """识别同一页面重复相同动作，防止多步骤闭环失控。"""
        locator = action.get("locator") or {}
        identity = json.dumps({
            "action": action.get("action"),
            "strategy": locator.get("strategy"),
            "value": locator.get("value"),
            "direction": action.get("swipe_direction"),
            "url": action.get("url"),
        }, ensure_ascii=False, sort_keys=True)
        return f"{build_page_signature(page_source)}:{identity}"

    @staticmethod
    def _completed_declared_keyboard_input(
        actions: List[dict], step: TestStep
    ) -> Optional[str]:
        """判断成功动作是否已完整提交步骤声明的 iOS 数字输入序列。"""
        return completed_declared_ios_keyboard_input(
            actions, f"{step.action or ''} {step.expected_result or ''}"
        )

    @staticmethod
    def completed_declared_input_transaction(
        actions: Any, step: TestStep
    ) -> Optional[str]:
        """判断动作结果是否已完整执行步骤声明的不可重复数字输入。"""
        normalized = actions if isinstance(actions, list) else (
            [actions] if isinstance(actions, dict) else []
        )
        return completed_declared_numeric_input_transaction(
            normalized, step.action or ""
        )

    def _capture_action_state(
        self, step: TestStep, suffix: str, skip_page_source: bool = False
    ) -> Tuple[str, str]:
        """动作后重新采集完整 XML 和截图，供下一原子动作重新理解。

        skip_page_source=True 时只截图不拉 XML，用于 iOS 滑动后的瞬时
        状态（get_page_source 会重置 swipe actions）。
        """
        try:
            if skip_page_source:
                page_source = ""
            else:
                page_source = self.ctx.driver.get_page_source()
                page_source = self.ctx.driver.dismiss_android_autofill_overlay(page_source)
            screenshot_data = self.ctx.driver.get_screenshot_as_bytes()
            screenshot_path = self.screenshot_service.save_screenshot(
                screenshot_data,
                self.ctx.execution_device_id,
                step.id,
                suffix=suffix,
            )
        except Exception as capture_error:
            raise DeviceInteractionError(
                f"动作后采集页面/截图失败: {capture_error}"
            ) from capture_error
        return page_source, screenshot_path

    def _is_post_swipe_step(self, step_order: Optional[int]) -> bool:
        """当前步骤是否紧邻上一次成功的横向滑动。"""
        last = getattr(self, "_last_successful_swipe_step_order", None)
        return (
            last is not None
            and step_order is not None
            and step_order == last + 1
        )

    @staticmethod
    def _extract_target_keyword(text: str) -> Optional[str]:
        """从步骤描述提取可用于轻量查找的目标词（优先英文专名）。"""
        words = re.findall(r"[A-Za-z]{3,}", text or "")
        if words:
            return words[0]
        return None

    @staticmethod
    def _keyword_contains_xpath(keyword: str) -> str:
        escaped = keyword.replace("'", "\\'")
        return (
            f"//*[contains(@name,'{escaped}') or contains(@label,'{escaped}') "
            f"or contains(@text,'{escaped}') or contains(@content-desc,'{escaped}')]"
        )

    def _find_visible_by_keyword(self, keyword: str, timeout: float = 1.5):
        """不拉取完整 XML，用单次元素查询查找可见目标（不会重置瞬时态）。"""
        try:
            elements = self.ctx.driver.find_elements(
                "xpath", self._keyword_contains_xpath(keyword),
                timeout=timeout, condition="visible",
            )
            return elements[0] if elements else None
        except Exception:
            return None

    def _is_transient_swipe_action(self, action: Any) -> bool:
        """iOS 横向滑动会展开松手即回弹的瞬时 swipe actions。"""
        if not isinstance(action, dict):
            return False
        platform = str(
            getattr(self.ctx.device.platform, "value", self.ctx.device.platform)
            or "android"
        ).lower()
        if platform != "ios":
            return False
        kind = str(action.get("action") or "").lower()
        if kind not in {"swipe", "scroll"}:
            return False
        return str(action.get("swipe_direction") or "").lower() in {"left", "right"}

    def _result_ends_with_transient_swipe(self, ai_result: Any) -> bool:
        """步骤动作是否以 iOS 横向滑动收尾（展开态需截图断言，不能拉 XML）。"""
        actions = ai_result if isinstance(ai_result, list) else [ai_result]
        for action in reversed(actions):
            if not isinstance(action, dict) or action.get("is_closing_popup"):
                continue
            return self._is_transient_swipe_action(action)
        return False

    @staticmethod
    def _extract_assertion_keywords(text: str) -> List[str]:
        """从预期结果提取可在展开态轻量查找的目标词（英文专名 + 中文核心词）。"""
        text = text or ""
        candidates: List[str] = []
        for word in re.findall(r"[A-Za-z]{2,}", text):
            if word not in candidates:
                candidates.append(word)
        core = re.sub(r"^(显示|出现|展示|弹出|看到|可见)", "", text.strip())
        core = re.sub(
            r"(快捷操作按钮|快捷按钮|操作按钮|按钮|图标|标识|面板|页面|选项)$", "", core
        ).strip()
        if core and re.search(r"[\u4e00-\u9fff]", core) and core not in candidates:
            candidates.append(core)
        return candidates

    def _verify_transient_swipe_element(self, step: TestStep) -> Optional[dict]:
        """瞬时展开态无法拉 XML，用轻量元素查询验证目标并产出可复现定位器。

        既证明预期结果成立，又为脚本回放保留元素断言，避免“成功但不可回放”。
        """
        for keyword in self._extract_assertion_keywords(step.expected_result or ""):
            if self._find_visible_by_keyword(keyword) is None:
                continue
            return {
                "locator": {
                    "strategy": "xpath",
                    "value": self._keyword_contains_xpath(keyword),
                },
                "condition": "visible",
                "expected_value": None,
                "attribute": None,
                "description": f"滑动展开态中可见目标“{keyword}”",
            }
        return None

    def _try_post_swipe_direct_click(
        self, step: TestStep, step_result: ExecutionStepResult, screenshot_path: str
    ) -> Optional[dict]:
        """滑动后的点击步骤直接轻量定位目标，避免 get_page_source 重置展开态。"""
        action_text = str(step.action or "")
        if not any(k in action_text.lower() for k in ("点击", "click", "tap")):
            return None
        keyword = self._extract_target_keyword(action_text)
        if not keyword:
            return None
        target = self._find_visible_by_keyword(keyword)
        if target is None:
            return None
        try:
            target.click()
        except Exception as exc:
            self.ctx.logger.warning(f"滑动后直点目标失败: {exc}")
            return None
        self.ctx.action_trace.append({
            **self.ctx.action_trace_context,
            "action": {
                "action": "click",
                "locator": {"strategy": "keyword", "value": keyword},
            },
        })
        step_result.ai_instruction = "click"
        step_result.ai_reasoning = f"滑动后直接定位并点击目标: {keyword}"
        self.ctx.db.commit()
        return {
            "success": True,
            "screenshot_path": screenshot_path,
            "ai_reasoning": step_result.ai_reasoning,
            "ai_instruction": "click",
            "locator_strategy": "keyword",
            "locator_value": keyword,
        }

    def _execute_action(
        self, step: TestStep, page_source: str, screenshot_path: str, step_result: ExecutionStepResult,
        previous_failure_feedback: Optional[str] = None,
    ) -> Tuple[bool, Any]:
        """以单动作闭环执行用户步骤，完整支持包含多个动作的自然语言。"""
        # 兼容通过 __new__ 构造的执行器（测试/复用场景），同时保证每次
        # 进入动作执行时都从空的已执行动作集合开始。
        self._last_executed_actions = []
        step_order = getattr(step, "step_order", None)
        platform = str(
            getattr(self.ctx.device.platform, "value", self.ctx.device.platform)
            or "android"
        ).lower()
        swipe_recovery_attempted = False
        # 上一步横向滑动的瞬时展开态会被 get_page_source 重置；
        # 紧邻的点击步骤直接轻量定位目标，不拉 XML、不走 AI 闭环。
        if self._is_post_swipe_step(step_order):
            direct = self._try_post_swipe_direct_click(step, step_result, screenshot_path)
            if direct is not None:
                return True, direct
        success = False
        from_cache = False
        ai_result = None
        max_atomic_actions = 20
        max_popup_close_attempts = 3
        current_page_source = page_source
        current_screenshot_path = screenshot_path
        all_actions = []
        action_history = []
        seen_action_counts = {}
        partial_input_recovery_count = 0
        max_partial_input_recoveries = 2
        current_failure_feedback = previous_failure_feedback

        step_cache_service = get_step_cache_service()
        app_lang = self.ctx.execution.app_language
        cached_action = step_cache_service.get_cache(self.ctx.device.id, step.id, language=app_lang)

        if cached_action:
            try:
                self.ai_service._normalize_action_protocol(cached_action)
                self.ai_service._normalize_sequential_input_actions(
                    cached_action,
                    page_source=page_source,
                    platform=self.ctx.device.platform.value,
                )
            except ValueError as exc:
                self.ctx.logger.info("缓存动作不符合纯元素定位要求，删除后重新生成: %s", exc)
                step_cache_service.delete_cache(
                    self.ctx.device.id,
                    step.id,
                    language=app_lang,
                )
                cached_action = None

        if cached_action:
            self.ctx.logger.info(f"🎯 命中设备级缓存: device={self.ctx.device.id}, step={step.id}")
            self.ctx.logger.info("⏳ 缓存回放前等待页面加载完成...")
            self._wait_for_page_stable(
                max_wait=6,
                poll_interval=0.5,
                purpose="缓存回放前等待",
                require_clickable=True,
                require_loading_clear=True,
                min_wait=0.8,
            )
            current_page_source, current_screenshot_path = self._capture_action_state(
                step, "_cache_ready"
            )
            try:
                cached_actions = cached_action if isinstance(cached_action, list) else [cached_action]
                self.ctx.logger.info(f"📋 缓存包含 {len(cached_actions)} 个原子动作")
                for index, action in enumerate(cached_actions, 1):
                    status = str(action.get("status") or "ready").lower()
                    if status != "ready":
                        continue
                    try:
                        self.ai_service.validate_actions_against_current_page(
                            action,
                            page_source=current_page_source,
                            platform=self.ctx.device.platform.value,
                            semantic_context=f"{step.action or ''} {step.expected_result or ''}",
                        )
                    except ValueError:
                        if action.get("is_closing_popup"):
                            self.ctx.logger.info("可选弹窗缓存动作当前不存在，跳过")
                            continue
                        raise
                    self.ctx.logger.info(
                        f"  [{index}/{len(cached_actions)}] 执行缓存原子动作: "
                        f"{action.get('action', 'unknown')}"
                    )
                    repeat_limit = declared_input_key_repeat_limit(
                        action.get("locator") or {},
                        f"{step.action or ''} {step.expected_result or ''}",
                    )
                    loop_key = self._action_loop_key(
                        "" if repeat_limit > 0 else current_page_source, action
                    )
                    if not self.ctx.executor.execute(action):
                        raise ActionExecutionError("缓存原子动作执行失败")
                    if not action.get("is_closing_popup"):
                        self._last_executed_actions.append(action)
                    seen_action_counts[loop_key] = (
                        seen_action_counts.get(loop_key, 0) + 1
                    )
                    all_actions.append(action)
                    action_history.append(self._action_history_entry(action))
                    self._wait_after_action(action, purpose=f"缓存动作[{index}]后等待")
                    current_page_source, current_screenshot_path = self._capture_action_state(
                        step, f"_after_cache_{index}",
                        skip_page_source=self._is_transient_swipe_action(action),
                    )
                    completed_input = self.completed_declared_input_transaction(
                        all_actions, step
                    )
                    if completed_input is not None:
                        success = True
                        ai_result = (
                            all_actions if len(all_actions) > 1 else all_actions[0]
                        )
                        step_result.ai_reasoning = (
                            "步骤声明的数字输入事务已由缓存动作完整执行"
                        )
                        self.ctx.logger.info(
                            "✅ 缓存已完整执行声明的数字输入事务，共 %d 位",
                            len(completed_input),
                        )
                        break
                # 普通缓存只保存动作，不保存“步骤完成”的页面证据，仍须由 AI
                # 基于最新页面确认。唯一例外是上面已严格覆盖步骤唯一声明值的
                # 数字输入事务；成功输入动作本身就是不可重放的完成证据。
                replayed_business_action = any(
                    not action.get("is_closing_popup") for action in all_actions
                )
                from_cache = replayed_business_action
                ai_result = all_actions if len(all_actions) > 1 else (
                    all_actions[0] if all_actions else None
                )
                if success:
                    self.ctx.logger.info(
                        "✅ 缓存中的数字输入事务已完整执行，无需再次推断旧输入控件状态"
                    )
                elif replayed_business_action:
                    self.ctx.logger.info(
                        "✅ 缓存逐动作回放成功，基于最新页面确认步骤是否完整完成"
                    )
                else:
                    self.ctx.logger.info(
                        "缓存未执行任何业务动作，基于最新页面进入 AI 闭环"
                    )
            except Exception as e:
                self.ctx.logger.warning(f"缓存执行异常: {e}，清除缓存")
                step_cache_service.delete_cache(self.ctx.device.id, step.id, language=app_lang)
                success = False

        if not success:
            if self._is_cancelled():
                return False, None

            popup_close_count = sum(
                1 for action in all_actions if action.get("is_closing_popup")
            )
            context_switch_attempted_this_round = False
            for atomic_index in range(len(all_actions) + 1, max_atomic_actions + 1):
                try:
                    driver_ctx_type = getattr(
                        self.ctx.driver, "current_context_type", "native"
                    )
                    self.ctx.logger.info(
                        f"🤖 AI 闭环规划第 {atomic_index} 个原子动作"
                        f"（上下文={driver_ctx_type}）: {step.action}"
                    )
                    ai_response = self.ai_service.get_action_sync(
                        nl_instruction=step.action,
                        page_source=current_page_source,
                        platform=self.ctx.device.platform.value,
                        app_name=self.ctx.app.name if self.ctx.app else "Unknown",
                        screenshot_path=current_screenshot_path,
                        current_language=self.ctx.execution.app_language,
                        expected_result=step.expected_result or "",
                        # 每轮传递不可变快照，避免后续 append 污染调用记录，
                        # 也避免异步/Mock 客户端观察到不属于本轮的未来动作。
                        action_history=list(action_history),
                        single_action_mode=True,
                        previous_failure_feedback=current_failure_feedback,
                        context_mode=("webview" if driver_ctx_type == "webview" else None),
                    )
                    if self._is_cancelled():
                        self.ctx.logger.info("任务已被取消（AI调用期间），丢弃结果")
                        return False, None
                    if not isinstance(ai_response, dict):
                        raise AIResponseError("闭环执行模式要求 AI 返回单个动作对象")

                    status = str(ai_response.get("status") or "ready").lower()
                    if status == "completed":
                        # 关闭弹窗只是清障，不能证明用户步骤本身被执行过。
                        # 若一个业务动作都没执行就宣称完成，这条“成功”没有任何
                        # 可回查证据：只有存在断言时才允许放行，交给断言去证明；
                        # 无断言的步骤必须失败，否则就是静默假通过。
                        executed_business_action = any(
                            not action.get("is_closing_popup") for action in all_actions
                        )
                        if not executed_business_action and not step.expected_result:
                            raise AIResponseError(
                                "AI 未执行任何业务动作即声称步骤完成，且该步骤没有"
                                "期望结果可供断言核验，已拒绝判定成功："
                                f"{ai_response.get('reasoning') or '未说明原因'}"
                            )
                        if not executed_business_action:
                            self.ctx.logger.warning(
                                "⚠️ AI 未执行业务动作即判定步骤完成，将完全依赖断言核验："
                                f"{ai_response.get('reasoning') or '未说明原因'}"
                            )
                        success = True
                        ai_result = all_actions if len(all_actions) > 1 else (
                            all_actions[0] if all_actions else None
                        )
                        step_result.ai_reasoning = ai_response.get("reasoning", "")
                        self.ctx.logger.info(
                            f"✅ AI 确认完整步骤已完成，共执行 {len(all_actions)} 个原子动作"
                        )
                        break
                    if status in {"not_found", "ambiguous", "blocked"}:
                        reason = str(ai_response.get("reasoning") or "未说明原因")
                        input_progress = declared_ios_keyboard_input_progress(
                            all_actions,
                            f"{step.action or ''} {step.expected_result or ''}",
                        )
                        if (
                            status == "blocked"
                            and input_progress is not None
                            and len(input_progress[1]) < len(input_progress[0])
                            and partial_input_recovery_count
                            < max_partial_input_recoveries
                        ):
                            partial_input_recovery_count += 1
                            current_failure_feedback = (
                                "已成功提交的 iOS 数字键仍是步骤声明输入值的严格"
                                "前缀，但上一轮返回 blocked。请基于刷新后的页面和"
                                "已成功动作重新判断尚未输入的后缀；不得重放已完成按键。"
                                f"上一轮原因：{reason}"
                            )
                            self.ctx.logger.warning(
                                "⚠️ iOS 数字输入完成 %d/%d 位后状态暂不可判，"
                                "刷新页面继续闭环（%d/%d）",
                                len(input_progress[1]),
                                len(input_progress[0]),
                                partial_input_recovery_count,
                                max_partial_input_recoveries,
                            )
                            self._wait_for_page_stable(
                                purpose="iOS 部分数字输入状态恢复",
                                max_wait=5,
                                poll_interval=0.5,
                                require_clickable=True,
                                require_loading_clear=False,
                                min_wait=1.0,
                            )
                            current_page_source, current_screenshot_path = (
                                self._capture_action_state(
                                    step,
                                    f"_partial_input_recovery_{partial_input_recovery_count}",
                                )
                            )
                            continue
                        if status in {"not_found", "blocked"}:
                            # iOS 列表 cell 的快捷操作会在松手后自动回弹。
                            # “滑动→点击 Alert”跨步骤时，点击步骤开始时目标已消失；
                            # 此时重新执行上一步的横向滑动一次，再让 AI 继续识别。
                            last_swipe = getattr(
                                self, "_last_successful_swipe_action", None
                            )
                            last_swipe_order = getattr(
                                self, "_last_successful_swipe_step_order", None
                            )
                            if (
                                not swipe_recovery_attempted
                                and last_swipe is not None
                                and last_swipe_order is not None
                                and step_order is not None
                                and step_order == last_swipe_order + 1
                                and not all_actions
                            ):
                                swipe_recovery_attempted = True
                                recovery_action = dict(last_swipe)
                                self.ctx.logger.warning(
                                    "检测到上一步横向滑动的快捷操作可能已回弹，"
                                    "重新执行滑动后继续识别目标"
                                )
                                try:
                                    recovered = self.ctx.executor.execute(
                                        recovery_action
                                    )
                                except Exception as recovery_error:
                                    self.ctx.logger.warning(
                                        "状态恢复滑动失败，继续按原错误处理: %s",
                                        recovery_error,
                                    )
                                    recovered = False
                                if recovered:
                                    self._wait_after_action(
                                        recovery_action,
                                        purpose="状态恢复滑动后等待",
                                    )
                                    current_page_source, current_screenshot_path = (
                                        self._capture_action_state(
                                            step, "_swipe_state_recovery"
                                        )
                                    )
                                    action_history.append(
                                        {
                                            **self._action_history_entry(
                                                recovery_action
                                            ),
                                            "result": "state_recovery",
                                        }
                                    )
                                    current_failure_feedback = (
                                        "已重新执行上一步的横向滑动，快捷操作应重新"
                                        "出现；请基于刷新后的页面继续识别并点击目标，"
                                        "不要重复滑动。"
                                    )
                                    continue
                        # App+H5 混合上下文自动回退与按需切入：
                        # 1) 在 Native 下找不到目标且页面存在可见 WebView -> 切入 WebView 重新规划
                        # 2) 在 WebView 下找不到目标 -> 切回 NATIVE_APP 重新规划（如顶部原生返回/底部 Tab）
                        if status == "not_found" and not context_switch_attempted_this_round:
                            driver_ctx_type = getattr(
                                self.ctx.driver, "current_context_type", "native"
                            )
                            if (
                                driver_ctx_type == "native"
                                and hasattr(self.ctx.driver, "has_visible_webview_in_native_xml")
                                and hasattr(self.ctx.driver, "switch_to_webview")
                                and self.ctx.driver.has_visible_webview_in_native_xml(
                                    current_page_source
                                )
                            ):
                                context_switch_attempted_this_round = True
                                self.ctx.logger.info(
                                    "🌐 Native 未定位到目标且检测到可见 WebView，尝试切入 WebView 重新识别..."
                                )
                                wv_meta = self.ctx.driver.switch_to_webview()
                                if wv_meta:
                                    current_page_source, current_screenshot_path = (
                                        self._capture_action_state(step, "_switch_webview")
                                    )
                                    current_failure_feedback = None
                                    continue
                            elif (
                                driver_ctx_type == "webview"
                                and hasattr(self.ctx.driver, "switch_to_native")
                            ):
                                context_switch_attempted_this_round = True
                                self.ctx.logger.info(
                                    "🔄 WebView 未定位到目标，尝试切回 NATIVE_APP 重新识别..."
                                )
                                self.ctx.driver.switch_to_native()
                                current_page_source, current_screenshot_path = (
                                    self._capture_action_state(step, "_switch_native")
                                )
                                current_failure_feedback = None
                                continue
                        if status == "blocked":
                            raise StepBlockedError(
                                f"AI 无法继续步骤，状态={status}: {reason}"
                            )
                        raise LocatorResolutionError(
                            f"AI 无法继续步骤，状态={status}: {reason}"
                        )
                    if status != "ready":
                        raise AIResponseError(f"AI 返回未知闭环状态: {status}")

                    if ai_response.get("is_closing_popup"):
                        popup_close_count += 1
                        if not settings.AI_AUTO_DISMISS_POPUP:
                            raise LoopGuardError("检测到临时弹窗，但自动关闭弹窗已禁用")
                        if popup_close_count > max_popup_close_attempts:
                            raise LoopGuardError("连续临时弹窗超过安全关闭上限")

                    repeat_limit = declared_input_key_repeat_limit(
                        ai_response.get("locator") or {},
                        f"{step.action or ''} {step.expected_result or ''}",
                    )
                    loop_key = self._action_loop_key(
                        "" if repeat_limit > 0 else current_page_source,
                        ai_response,
                    )
                    repeat_limit = max(1, repeat_limit)
                    repeated_count = seen_action_counts.get(loop_key, 0)
                    if repeated_count >= repeat_limit:
                        raise LoopGuardError("AI 在同一页面重复返回相同动作，已停止循环")
                    seen_action_counts[loop_key] = repeated_count + 1

                    if not self.ctx.executor.execute(ai_response):
                        raise ActionExecutionError("原子动作执行失败")
                    if not ai_response.get("is_closing_popup"):
                        self._last_executed_actions.append(ai_response)
                    all_actions.append(ai_response)
                    action_history.append(self._action_history_entry(ai_response))
                    step_result.ai_instruction = ai_response.get("action", step.action)
                    step_result.ai_reasoning = ai_response.get("reasoning", "")
                    self._wait_after_action(
                        ai_response, purpose=f"原子动作[{atomic_index}]后等待"
                    )
                    action_kind = str(ai_response.get("action") or "").lower()
                    # iOS 滑动后的展开态是瞬时的，get_page_source 会将其重置。
                    # 滑动后只截图不拉 XML，并直接交由纯截图断言验证，
                    # 不再继续需要 XML 的 AI 闭环。
                    transient_swipe = (
                        action_kind in {"swipe", "scroll"} and platform == "ios"
                    )
                    current_page_source, current_screenshot_path = self._capture_action_state(
                        step, f"_after_atomic_{atomic_index}",
                        skip_page_source=transient_swipe,
                    )
                    from_cache = False
                    self.ctx.db.commit()
                    if transient_swipe:
                        direction = str(
                            ai_response.get("swipe_direction") or ""
                        ).lower()
                        if direction in {"left", "right"}:
                            self._last_successful_swipe_action = dict(ai_response)
                            self._last_successful_swipe_step_order = step_order
                        success = True
                        ai_result = (
                            all_actions if len(all_actions) > 1 else all_actions[0]
                        )
                        step_result.ai_reasoning = (
                            "滑动已执行；iOS 瞬时展开态不拉取 XML，交由截图断言验证"
                        )
                        self.ctx.logger.info(
                            "✅ iOS 滑动完成，跳过 XML 重采以保留瞬时展开态"
                        )
                        break
                    completed_transaction = self.completed_declared_input_transaction(
                        all_actions, step
                    )
                    if completed_transaction is not None:
                        success = True
                        ai_result = (
                            all_actions if len(all_actions) > 1 else all_actions[0]
                        )
                        step_result.ai_reasoning = (
                            "步骤声明的数字输入事务已完整执行，禁止追加或重放字符"
                        )
                        self.ctx.logger.info(
                            "✅ 已完整执行声明的数字输入事务，共 %d 位",
                            len(completed_transaction),
                        )
                        break
                    completed_input = self._completed_declared_keyboard_input(
                        all_actions, step
                    )
                    if completed_input is not None:
                        success = True
                        ai_result = (
                            all_actions if len(all_actions) > 1 else all_actions[0]
                        )
                        step_result.ai_reasoning = (
                            "步骤声明的数字输入序列已由成功键盘动作按顺序完整提交"
                        )
                        self.ctx.logger.info(
                            "✅ 已按步骤声明完整提交 iOS 数字输入序列，共 %d 个按键",
                            len(completed_input),
                        )
                        break
                except Exception as execution_error:
                    # 不能再把定位、截图、循环熔断统一写成“AI 调用失败”：
                    # 分类信息会进入步骤报告，并作为下一轮重试的失败反馈。
                    formatted_error = format_step_error(execution_error)
                    if self._last_executed_actions:
                        executed_summary = ", ".join(
                            f"{item.get('action')}:"
                            f"{(item.get('locator') or {}).get('value', '-')}"
                            for item in self._last_executed_actions[-5:]
                            if isinstance(item, dict)
                        )
                        if executed_summary:
                            formatted_error = (
                                f"{formatted_error} | 已执行动作: {executed_summary}"
                            )
                    self.ctx.logger.error(f"步骤执行失败: {formatted_error}")
                    step_result.error_message = formatted_error
                    step_result.status = STEP_STATUS_FAILED
                    self.ctx.db.commit()
                    return False, None

            if not success and not step_result.error_message:
                step_result.error_message = (
                    f"步骤超过最大原子动作数 {max_atomic_actions}，未确认完成"
                )

        step_result.from_cache = from_cache

        # 记录最近一次成功的横向滑动，供紧邻的下一个步骤在目标消失时
        # 恢复瞬时展开状态（典型场景：滑动 cell → 点击 Alert）。
        if success:
            for executed_action in reversed(all_actions):
                if not isinstance(executed_action, dict):
                    continue
                kind = str(executed_action.get("action") or "").lower()
                if kind not in {"swipe", "scroll"}:
                    continue
                direction = str(
                    executed_action.get("swipe_direction") or ""
                ).lower()
                if direction in {"left", "right"}:
                    self._last_successful_swipe_action = dict(executed_action)
                    self._last_successful_swipe_step_order = step_order
                break
        
        if not success:
            step_result.status = STEP_STATUS_FAILED
            step_result.main_screenshot_path = screenshot_path
            if not step_result.error_message:
                step_result.error_message = "动作执行失败"
            step_result.assertion_status = AssertionStatusEnum.skipped
            self.ctx.db.commit()
            step_cache_service.delete_cache(self.ctx.device.id, step.id, language=self.ctx.execution.app_language)
        
        return success, ai_result

    def _execute_assertions(
        self, step: TestStep, step_result: ExecutionStepResult,
        transient_swipe: bool = False,
    ) -> Tuple[bool, str]:
        """执行 AI 断言。

        transient_swipe=True 表示上一步以 iOS 横向滑动收尾，展开态是瞬时的：
        断言全程只用截图，不拉 XML、不做弹窗检测、不进入 XML 稳定等待，
        以免 get_page_source 重置 swipe actions 导致“滑开了却断言看不到”。
        """
        self._last_assertion_rejection_reason = None
        has_expected_result = bool(step.expected_result)
        has_expected_image = bool(step.expected_image_url)

        if not has_expected_result and not has_expected_image:
            self.ctx.logger.info("📸 捕获步骤最终截图（无断言）...")
            screenshot_data = self.ctx.driver.get_screenshot_as_bytes()
            screenshot_path = self.screenshot_service.save_screenshot(
                screenshot_data, self.ctx.execution_device_id, step.id, suffix="_final"
            )
            step_result.assertion_status = AssertionStatusEnum.not_applicable
            return True, screenshot_path
        
        max_retries = 3
        
        for attempt in range(max_retries):
            if attempt > 0:
                if transient_swipe:
                    # 瞬时展开态不能进入会反复拉 XML 的稳定等待，仅短暂等待。
                    time.sleep(0.6)
                else:
                    self.ctx.logger.info("⏳ 断言重试，等待页面稳定...")
                    self._wait_for_page_stable(
                        max_wait=5,
                        poll_interval=0.5,
                        purpose="断言重试前等待",
                        require_clickable=True,
                        require_loading_clear=False,
                        min_wait=0.6,
                    )
            
            # ========== 先截图，然后检查是否有弹窗 ==========
            self.ctx.logger.info(f"📸 捕获断言截图（第 {attempt + 1} 次）...")
            screenshot_data = self.ctx.driver.get_screenshot_as_bytes()
            screenshot_path = self.screenshot_service.save_screenshot(
                screenshot_data, self.ctx.execution_device_id, step.id, suffix=f"_attempt{attempt + 1}"
            )
            # 瞬时滑动展开态会被 get_page_source 重置，断言只用截图，不拉 XML。
            assertion_page_source = (
                None if transient_swipe else self._get_assertion_page_source()
            )
            
            # 检查并关闭弹窗（如果有的话）。弹窗检测会拉 XML 并可能点击，
            # 同样会重置瞬时展开态，因此滑动展开态下跳过。
            popup_closed = False
            if not transient_swipe:
                popup_closed = self._check_and_close_popup_before_assertion(step, attempt, screenshot_path)
            if popup_closed:
                self.ctx.logger.info("🔔 已关闭广告弹窗，重新截图后断言...")
                time.sleep(1)
                # 有弹窗被关闭，需要重新截图
                screenshot_data = self.ctx.driver.get_screenshot_as_bytes()
                screenshot_path = self.screenshot_service.save_screenshot(
                    screenshot_data, self.ctx.execution_device_id, step.id, suffix=f"_attempt{attempt + 1}_after_popup"
                )
                assertion_page_source = self._get_assertion_page_source()
            
            # 使用当前截图进行断言
            all_passed, passed, failed, total, failure_reason, assertion_summary = self._do_assertion_check(
                step, screenshot_path, screenshot_data, assertion_page_source
            )
            
            if all_passed:
                semantic_context = self._assertion_semantic_context(step)
                element_assertion = self._validate_element_assertion(
                    assertion_summary, semantic_context
                )
                if not element_assertion and assertion_page_source:
                    deterministic_assertion = self._build_deterministic_element_assertion(
                        step, assertion_page_source
                    )
                    if deterministic_assertion:
                        element_assertion = self._validate_element_assertion(
                            {"element_assertion": deterministic_assertion},
                            semantic_context,
                        )
                if not element_assertion and assertion_page_source:
                    element_assertion = self._extract_and_validate_element_assertion(
                        step,
                        assertion_summary,
                        assertion_page_source,
                    )
                if not element_assertion and transient_swipe:
                    element_assertion = self._verify_transient_swipe_element(step)
                if element_assertion:
                    self._attach_element_assertion_to_current_step(element_assertion)
                    self.ctx.logger.info("✅ 断言通过，元素定位器已在当前页面验证")
                    step_result.assertion_status = AssertionStatusEnum.passed
                    step_result.assertion_total = total
                    step_result.assertion_passed = passed
                    step_result.assertion_failed = 0
                    step_result.assertion_summary = assertion_summary
                    return True, screenshot_path

                # 视觉判断不能替代可复现的元素断言。常见原因是更新提示、广告或引导层
                # 遮住目标页面；此时尝试清除阻塞弹窗，并进入下一轮完整断言。
                all_passed = False
                passed = 0
                failed = max(failed, 1)
                failure_reason = "断言缺少在当前页面实机验证通过的元素定位器"
                self.ctx.logger.warning("%s", failure_reason)
                if not transient_swipe:
                    popup_closed = self._check_and_close_popup_before_assertion(
                        step,
                        attempt,
                        screenshot_path,
                    )
                    if popup_closed:
                        self.ctx.logger.info("🔔 已关闭阻塞断言的弹窗，下一轮将重新验证目标页面")

            if attempt < max_retries - 1:
                self.ctx.logger.warning(f"⚠️ 断言未通过，将检查弹窗后重试...")
        
        self.ctx.logger.error(f"❌ 断言失败")
        step_result.assertion_status = AssertionStatusEnum.failed
        step_result.assertion_total = total
        step_result.assertion_passed = passed
        step_result.assertion_failed = failed
        step_result.assertion_summary = assertion_summary
        # 拼接断言失败原因：基础计数 + AI 返回的 reason
        error_parts = [f"断言失败: {failed}/{total}"]
        if failure_reason:
            error_parts.append(failure_reason)
        step_result.error_message = "\n".join(error_parts)
        return False, screenshot_path

    def _extract_and_validate_element_assertion(
        self,
        step: TestStep,
        assertion_summary: Any,
        page_source: str,
    ) -> Optional[dict]:
        """图片断言或旧响应缺少定位器时，基于当前 XML 补提取元素断言。"""
        summary = assertion_summary if isinstance(assertion_summary, dict) else {}
        evidence = step.expected_result or summary.get("actual_state") or summary.get("reason")
        if not evidence:
            self.ctx.logger.warning("断言缺少可用于提取元素定位器的页面状态描述")
            return None
        previous_failure_feedback = getattr(
            self, "_last_assertion_rejection_reason", None
        )
        try:
            result = self.ai_service.verify_result_sync(
                expected_result=str(evidence),
                page_source=page_source,
                platform=self.ctx.device.platform.value,
                app_name=self.ctx.app.name if self.ctx.app else "Unknown",
                screenshot_path=None,
                previous_failure_feedback=previous_failure_feedback,
            )
        except Exception as exc:
            self.ctx.logger.warning("补提取元素断言失败: %s", exc)
            return None
        if not result.get("passed"):
            self.ctx.logger.warning("补提取的元素断言未通过当前 XML 验证")
            return None
        semantic_context = self._assertion_semantic_context(step)
        return self._validate_element_assertion(result, semantic_context)

    def _build_deterministic_element_assertion(
        self, step: TestStep, page_source: str
    ) -> Optional[dict]:
        """为键盘和输入结果构造确定性断言，避免模型选择动态数字作为证据。"""
        try:
            root = ET.fromstring(page_source)
        except (ET.ParseError, TypeError):
            return None

        action_text = str(step.action or "")
        expected_text = str(step.expected_result or "")
        semantic_text = f"{action_text} {expected_text}".lower()
        platform = str(self.ctx.device.platform.value or "").lower()

        keyboard_expected = (
            any(token in semantic_text for token in ("键盘", "keyboard"))
            and any(token in semantic_text for token in ("调起", "弹出", "显示", "open", "show"))
        )
        if keyboard_expected:
            if platform == "android":
                for element in root.iter():
                    resource_id = str(element.attrib.get("resource-id") or "")
                    if (
                        resource_id.endswith(":id/keyboardRoot")
                        and element.attrib.get("displayed") != "false"
                    ):
                        return {
                            "locator": {"strategy": "id", "value": resource_id},
                            "condition": "visible",
                            "description": "稳定键盘根容器可见，证明键盘已调起",
                        }
            if platform == "ios":
                for element in root.iter():
                    name = str(element.attrib.get("name") or "")
                    if (
                        name == "HSARCommonUI.HSNumberKeyboardVC:delete.left"
                        and element.attrib.get("visible") == "true"
                    ):
                        return {
                            "locator": {
                                "strategy": "accessibility_id",
                                "value": name,
                            },
                            "condition": "visible",
                            "description": "数字键盘稳定退格键可见，证明键盘已调起",
                        }

        quantity_filled = (
            any(token in semantic_text for token in ("数量", "quantity"))
            and any(token in semantic_text for token in ("填充", "输入", "fill", "filled"))
        )
        percentage_action = any(token in action_text.lower() for token in ("%", "percent"))
        if quantity_filled and percentage_action:
            if platform == "android":
                for element in root.iter():
                    resource_id = str(element.attrib.get("resource-id") or "")
                    hint = str(element.attrib.get("hint") or "")
                    if (
                        element.tag == "android.widget.EditText"
                        and resource_id
                        and hint.lower() == "enter a quantity"
                    ):
                        locator_value = (
                            f"//android.widget.EditText[@resource-id='{resource_id}' "
                            "and @hint='Enter a quantity']"
                        )
                        return {
                            "locator": {"strategy": "xpath", "value": locator_value},
                            "condition": "value_non_empty",
                            "description": "委托数量输入框已从占位状态变为实际值",
                        }
            if platform == "ios":
                for element in root.iter():
                    name = str(element.attrib.get("name") or "")
                    if name == "trade-quantity-textField":
                        return {
                            "locator": {"strategy": "accessibility_id", "value": name},
                            "condition": "value_non_empty",
                            "description": "委托数量输入框已从占位状态变为实际值",
                        }
        return None

    def _assertion_semantic_context(self, step: TestStep) -> str:
        """组合用例语义与本步骤实际输入值，区分固定测试数据和页面瞬态值。

        输入动作的文本可能来自账号等运行时数据，不一定重复写在步骤描述里；
        只纳入当前步骤已经成功执行的 input/type 文本，绝不纳入定位器或页面文本，
        避免把行情等快照数据误放进白名单。
        """
        context = self.ctx.action_trace_context
        input_values = []
        for record in self.ctx.action_trace:
            if (
                record.get("phase") != context.get("phase")
                or record.get("step_order") != context.get("step_order")
                or record.get("ref_case_id") != context.get("ref_case_id")
            ):
                continue
            action = record.get("action")
            if not isinstance(action, dict):
                continue
            if str(action.get("action") or "").lower() not in {"input", "type"}:
                continue
            text = action.get("text")
            if text is not None and str(text):
                input_values.append(str(text))
        return " ".join(
            str(part) for part in (step.action, step.expected_result, *input_values) if part
        )

    def _validate_element_assertion(
        self, assertion_summary: Any, semantic_context: str = ""
    ) -> Optional[dict]:
        """验证 AI 返回的元素断言确实能在当前成功页面定位到元素。"""
        if not isinstance(assertion_summary, dict):
            return None
        assertion = assertion_summary.get("element_assertion")
        if not isinstance(assertion, dict):
            return None
        locator = assertion.get("locator")
        if not isinstance(locator, dict):
            return None
        strategy = str(locator.get("strategy") or "").strip()
        value = str(locator.get("value") or "").strip()
        if not strategy or not value:
            return None
        condition = str(assertion.get("condition") or "visible").lower()
        supported_conditions = {
            "present", "visible", "clickable", "selected",
            "text_contains", "attribute_equals", "attribute_contains",
            "value_non_empty",
        }
        if condition not in supported_conditions:
            self.ctx.logger.warning("元素断言条件不受支持: %s", condition)
            return None
        try:
            assert_reusable_locator(
                {"strategy": strategy, "value": value},
                semantic_context,
                action_name="元素断言",
            )
            if condition in {
                "text_contains", "attribute_equals", "attribute_contains"
            }:
                assert_reusable_display_value(
                    assertion.get("expected_value"),
                    semantic_context,
                    value_name="元素断言期望值",
                )
        except ValueError as exc:
            self.ctx.logger.warning("元素断言不可复用，将重新提取稳定断言: %s", exc)
            self._last_assertion_rejection_reason = str(exc)
            return None
        # 定位阶段只承担断言本身要求的最低门槛，不能把所有条件都增强成
        # visible。present、selected、文本和属性断言允许元素存在于页面树但
        # 暂时不在视口中；只有 visible/clickable 明确要求可见性。
        find_condition = {
            "visible": "visible",
            "clickable": "clickable",
        }.get(condition, "presence")
        try:
            element = self.ctx.driver.find_element(
                strategy=strategy,
                value=value,
                timeout=5,
                condition=find_condition,
            )
            if not self._element_assertion_matches(
                element, assertion, condition, strategy=strategy, value=value
            ):
                self.ctx.logger.warning("元素断言定位成功，但属性条件未满足: %s", assertion)
                return None
        except Exception as exc:
            self.ctx.logger.warning("元素断言定位器实际验证失败: %s", exc)
            return None
        return {
            "locator": {"strategy": strategy, "value": value},
            "condition": condition,
            "expected_value": assertion.get("expected_value"),
            "attribute": assertion.get("attribute"),
            "description": str(assertion.get("description") or ""),
        }

    def _element_assertion_matches(
        self,
        element: Any,
        assertion: dict,
        condition: str,
        strategy: str = "",
        value: str = "",
    ) -> bool:
        """在采集阶段按脚本回放时的相同规则验证元素断言。"""
        expected = assertion.get("expected_value")
        if condition == "text_contains":
            return expected is not None and str(expected) in str(element.text or "")
        if condition in {"attribute_equals", "attribute_contains"}:
            attribute = str(assertion.get("attribute") or "").strip()
            if not attribute or expected is None:
                return False
            actual = element.get_attribute(attribute)
            if condition == "attribute_equals":
                return StepRunner._attribute_equals(actual, expected)
            return str(expected) in str(actual or "")
        if condition == "value_non_empty":
            return StepRunner._element_value_is_non_empty(element)
        if condition == "selected":
            # 与生成脚本同规则：目标元素不选中时回溯同名元素与祖先控件。
            return bool(
                self.ctx.driver.is_selection_active(strategy, value, element)
            )
        return True

    @staticmethod
    def _element_value_is_non_empty(element: Any) -> bool:
        """判断输入元素已有实际值，排除空串及 hint/placeholder 回显。"""
        def safe_attribute(name: str) -> str:
            try:
                return str(element.get_attribute(name) or "").strip()
            except Exception:
                # 不同 Appium 驱动支持的属性集合不同：Android 不支持
                # placeholderValue，iOS 不一定支持 hint。未知属性不能让断言失败。
                return ""

        placeholders = {
            safe_attribute(name)
            for name in ("hint", "placeholderValue", "placeholder")
        }
        placeholders.discard("")
        candidates = [
            str(element.text or "").strip(),
            safe_attribute("value"),
            safe_attribute("text"),
        ]
        return any(value and value not in placeholders for value in candidates)

    @staticmethod
    def _attribute_equals(actual: Any, expected: Any) -> bool:
        """兼容 Appium 对布尔属性返回 bool 或字符串的差异。"""
        boolean_values = {"true": True, "false": False}
        expected_text = str(expected).strip()
        expected_boolean = boolean_values.get(expected_text.lower())
        if expected_boolean is not None:
            if isinstance(actual, bool):
                return actual is expected_boolean
            actual_text = str(actual).strip().lower()
            if actual_text in boolean_values:
                return boolean_values[actual_text] is expected_boolean
        return str(actual) == expected_text

    def _attach_element_assertion_to_current_step(self, assertion: dict) -> None:
        """将验证过的定位器附加到当前步骤最后一条成功动作轨迹。"""
        context = self.ctx.action_trace_context
        for record in reversed(self.ctx.action_trace):
            if (
                record.get("phase") == context.get("phase")
                and record.get("step_order") == context.get("step_order")
                and record.get("ref_case_id") == context.get("ref_case_id")
            ):
                record["element_assertion"] = assertion
                return
        self.ctx.logger.warning("当前步骤没有可附加元素断言的成功动作轨迹")

    def _is_placeholder_screenshot(self, screenshot_data: Optional[bytes]) -> bool:
        """判断截图是否为 FLAG_SECURE 等场景产生的无效占位图。"""
        return not screenshot_data or len(screenshot_data) < 500

    def _get_assertion_page_source(self) -> Optional[str]:
        """获取断言兜底用 XML；截图不可用时仍可用 XML 做文本断言。"""
        try:
            page_source = self.ctx.driver.get_page_source()
            return page_source
        except Exception as e:
            self.ctx.logger.warning(f"断言兜底 XML 获取失败: {e}")
            return None

    def _check_and_close_popup_before_assertion(self, step: TestStep, attempt: int, screenshot_path: str) -> bool:
        """断言前检查并关闭广告弹窗，返回是否关闭了弹窗"""
        # 检查全局开关：AI_AUTO_DISMISS_POPUP=False 时跳过弹窗检查
        if not settings.AI_AUTO_DISMISS_POPUP:
            return False
        
        try:
            # 使用专门的弹窗检测器
            if self.ctx.popup_detector:
                closed_count = self.ctx.popup_detector.detect_and_close_popups()
                return closed_count > 0
            return False
        except Exception as e:
            self.ctx.logger.warning(f"弹窗检查异常: {e}")
            return False

    def _do_assertion_check(
        self,
        step: TestStep,
        screenshot_path: str,
        screenshot_data: bytes,
        page_source: Optional[str] = None,
    ) -> tuple:
        """执行断言检查，返回 (all_passed, passed, failed, total, failure_reason, assertion_summary)"""
        has_expected_result = bool(step.expected_result)
        has_expected_image = bool(step.expected_image_url)
        
        all_passed = True
        total = 0
        passed = 0
        failed = 0
        failure_reason = ""
        assertion_summary = None  # 存 AI 断言返回的完整 JSON
        
        # 情况1：同时有预期结果和预期截图 → 合并为一个断言
        if has_expected_result and has_expected_image:
            total = 1
            self.ctx.logger.info(f"🤖 AI 合并验证: 预期结果='{step.expected_result}' + 预期截图")
            try:
                oss_service = get_oss_service()
                expected_image_data = None
                
                if step.expected_image_url.startswith(('http://', 'https://')):
                    if oss_service.is_enabled():
                        key = oss_service.get_object_key_from_url(step.expected_image_url)
                        if key: expected_image_data = oss_service.get_file(key)
                    
                    if not expected_image_data:
                        with httpx.Client(timeout=30.0, verify=False) as client:
                            resp = client.get(step.expected_image_url)
                            if resp.status_code == 200:
                                expected_image_data = resp.content
                
                is_placeholder_screenshot = self._is_placeholder_screenshot(screenshot_data)
                if is_placeholder_screenshot:
                    self.ctx.logger.warning("断言截图为安全占位图，前端保留占位图展示，AI 改用 XML 进行验证")

                ai_result = self.ai_service.verify_with_image_sync(
                    expected_result=step.expected_result,
                    expected_image_url=step.expected_image_url,
                    expected_image_data=expected_image_data,
                    actual_screenshot_path=None if is_placeholder_screenshot else screenshot_path,
                    actual_screenshot_data=None if is_placeholder_screenshot else screenshot_data,
                    platform=self.ctx.device.platform.value,
                    app_name=self.ctx.app.name if self.ctx.app else "Unknown",
                    page_source=page_source,
                )
                assertion_summary = ai_result
                
                if ai_result.get('passed', ai_result.get('matched', False)):
                    passed = 1
                else:
                    failed = 1
                    all_passed = False
                    failure_reason = ai_result.get('reason', '')
            except Exception as e:
                self.ctx.logger.error(f"❌ AI 合并验证失败: {e}")
                failed = 1
                all_passed = False
                failure_reason = str(e)
                assertion_summary = {"error": str(e)}
            
            return (all_passed, passed, failed, total, failure_reason, assertion_summary)
        
        # 情况2：只有预期结果
        if has_expected_result:
            total += 1
            self.ctx.logger.info(f"🤖 AI 验证文本: '{step.expected_result}'")
            try:
                actual_screenshot_path = screenshot_path
                if self._is_placeholder_screenshot(screenshot_data):
                    self.ctx.logger.warning("断言截图为安全占位图，改用 XML 进行文本验证")
                    actual_screenshot_path = None
                ai_result = self.ai_service.verify_result_sync(
                    expected_result=step.expected_result,
                    page_source=page_source,
                    platform=self.ctx.device.platform.value,
                    app_name=self.ctx.app.name if self.ctx.app else "Unknown",
                    screenshot_path=actual_screenshot_path
                )
                assertion_summary = ai_result
                if ai_result.get('passed', False):
                    passed += 1
                else:
                    failed += 1
                    all_passed = False
                    failure_reason = ai_result.get('reason', '')
            except Exception as e:
                self.ctx.logger.error(f"❌ AI 验证失败: {e}")
                failed += 1
                all_passed = False
                failure_reason = str(e)
                assertion_summary = {"error": str(e)}
        
        # 情况3：只有预期截图
        if has_expected_image and not has_expected_result:
            total += 1
            self.ctx.logger.info(f"🖼️ AI 验证图片: '{step.expected_image_url}'")
            try:
                oss_service = get_oss_service()
                expected_image_data = None
                
                if step.expected_image_url.startswith(('http://', 'https://')):
                    if oss_service.is_enabled():
                        key = oss_service.get_object_key_from_url(step.expected_image_url)
                        if key: expected_image_data = oss_service.get_file(key)
                    
                    if not expected_image_data:
                        with httpx.Client(timeout=30.0, verify=False) as client:
                            resp = client.get(step.expected_image_url)
                            if resp.status_code == 200:
                                expected_image_data = resp.content
                
                is_placeholder_screenshot = self._is_placeholder_screenshot(screenshot_data)
                if is_placeholder_screenshot:
                    self.ctx.logger.warning("预期截图断言遇到安全占位图，前端保留占位图展示，AI 不使用该占位图")

                ai_result = self.ai_service.compare_images_sync(
                    expected_image_url=step.expected_image_url,
                    expected_image_data=expected_image_data,
                    actual_screenshot_path=None if is_placeholder_screenshot else screenshot_path,
                    actual_screenshot_data=None if is_placeholder_screenshot else screenshot_data,
                    platform=self.ctx.device.platform.value,
                    app_name=self.ctx.app.name if self.ctx.app else "Unknown"
                )
                assertion_summary = ai_result
                
                matched = ai_result.get('matched', False)
                similarity = ai_result.get('similarity', 0)
                if matched or similarity >= 0.8:
                    passed += 1
                else:
                    failed += 1
                    all_passed = False
                    failure_reason = ai_result.get('reason', '')
            except Exception as e:
                self.ctx.logger.error(f"❌ AI 图片验证失败: {e}")
                failed += 1
                all_passed = False
                failure_reason = str(e)
                assertion_summary = {"error": str(e)}
        
        return (all_passed, passed, failed, total, failure_reason, assertion_summary)
