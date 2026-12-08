import time
import json
import logging
from datetime import datetime
from typing import Optional, List

from app.tasks import celery_app
from app.config import settings
from app.database import SessionLocal
from app.enums import (
    EXECUTION_ACTIVE_STATUSES,
    EXECUTION_STATUS_CANCELLED,
    EXECUTION_STATUS_FAILED,
    EXECUTION_STATUS_PENDING,
    EXECUTION_STATUS_RUNNING,
)
from app.core.logger import reset_execution_log_context, set_execution_log_context

logger = logging.getLogger(__name__)


def _set_task_log_context(exec_device):
    """根据 ExecutionDevice 设置 Celery 任务日志上下文。"""
    if not exec_device:
        return None

    execution_id = getattr(exec_device, "execution_id", "")
    device = getattr(exec_device, "device", None)
    device_name = getattr(device, "name", "") if device else ""
    device_id = getattr(device, "udid", "") if device else getattr(exec_device, "device_id", "")
    return set_execution_log_context(
        execution_id=execution_id,
        device_name=device_name,
        device_id=device_id,
    )


def _release_execution_device_resources(db, exec_device) -> None:
    """根据当前执行记录终态释放设备，并刷新父执行状态。"""
    from app.services.execution_service import ExecutionService

    execution_service = ExecutionService(db)
    execution_service.release_device_if_no_active_executions(exec_device.device_id)
    db.commit()
    execution_service.update_execution_status(exec_device.execution_id)


def _mark_execution_device_failed(db, execution_device_id: int, error_message: str) -> None:
    """Celery 外层异常兜底：标记设备执行失败并释放资源。"""
    from app.models.execution import ExecutionDevice

    exec_device = db.query(ExecutionDevice).filter(
        ExecutionDevice.id == execution_device_id
    ).first()
    if not exec_device or exec_device.status == EXECUTION_STATUS_CANCELLED:
        return

    exec_device.status = EXECUTION_STATUS_FAILED
    exec_device.last_error = error_message
    exec_device.finished_at = datetime.now()
    if exec_device.script_result:
        exec_device.script_result.finished_at = exec_device.finished_at
        exec_device.script_result.process_pid = None
        exec_device.script_result.process_group_id = None
    db.commit()
    _release_execution_device_resources(db, exec_device)


def _claim_execution_device(db, execution_device_id: int, celery_task_id: str):
    """使用行锁原子领取 pending 任务，阻止重复消息并发执行同一设备结果。"""
    from app.models.execution import ExecutionDevice

    item = (
        db.query(ExecutionDevice)
        .filter(ExecutionDevice.id == execution_device_id)
        .with_for_update()
        .one_or_none()
    )
    if not item or item.status != EXECUTION_STATUS_PENDING:
        db.rollback()
        return None
    item.status = EXECUTION_STATUS_RUNNING
    item.celery_task_id = celery_task_id
    item.started_at = datetime.now()
    db.commit()
    return item


@celery_app.task(bind=True, queue=settings.celery_execution_queue)
def execute_test_on_device(self, execution_device_id: int, *args, **kwargs):
    """
    执行单个设备上的测试用例 - 使用 TestExecutor 类

    注意：
    1. *args 和 **kwargs 用于忽略 Celery chain 传递的额外参数
    2. 执行器内部处理所有异常，任务总是正常完成
    3. 这样 chain 中的后续任务可以继续执行
    """
    from celery.exceptions import SoftTimeLimitExceeded
    from app.core.test_executor import TestExecutor
    from app.models.execution import Execution, ExecutionDevice
    from app.models.test_suite import TestSuite
    from sqlalchemy.orm import joinedload

    db = SessionLocal()
    log_context_token = None
    try:
        # ── 前置检查：若已被外部取消，直接退出（链式任务竞态保护）──────────
        # 场景：同一设备多用例串行执行时，取消操作将所有 exec_device 标记为
        # cancelled，但链式任务可能已在队列中等待。进入任务时发现 cancelled
        # 则跳过执行，防止覆盖已取消的状态。
        _pre_check = _claim_execution_device(db, execution_device_id, self.request.id)
        log_context_token = _set_task_log_context(_pre_check)
        if not _pre_check:
            logger.info(
                f"[exec_device_id={execution_device_id}] 任务不存在、已被领取或已结束，跳过失效消息"
            )
            return {"skipped": True, "reason": "stale_or_claimed"}

        # 按平台分发独立执行器：WebUI 走完全独立的 WebTestExecutor，移动端走原 TestExecutor
        device_platform = (
            str(getattr(_pre_check.device.platform, "value", _pre_check.device.platform) or "").lower()
            if _pre_check.device
            else ""
        )
        if device_platform == "web":
            from app.core.web.web_test_executor import WebTestExecutor

            executor = WebTestExecutor(db, execution_device_id)
        else:
            executor = TestExecutor(db, execution_device_id)

        # 查询套件上下文（如果用例属于测试计划中的套件）
        exec_device = db.query(ExecutionDevice).filter(
            ExecutionDevice.id == execution_device_id
        ).options(joinedload(ExecutionDevice.execution)).first()

        if exec_device and exec_device.execution and exec_device.execution.plan_execution_id:
            try:
                test_case_id = exec_device.execution.test_case_id
                plan_execution = exec_device.execution.plan_execution

                if plan_execution and plan_execution.test_plan:
                    for suite in plan_execution.test_plan.test_suites:
                        if any(tc.id == test_case_id for tc in suite.test_cases):
                            precondition_case_id = getattr(suite, 'precondition_case_id', None)
                            skip_module_ids = getattr(suite, 'skip_precondition_module_ids', None)
                            executor.set_suite_context(
                                suite_id=suite.id,
                                precondition_case_id=precondition_case_id,
                                skip_module_ids=skip_module_ids
                            )
                            break
            except Exception as e:
                import logging
                logging.getLogger(__name__).warning(
                    f"加载套件前置条件上下文失败（不影响用例执行）: {e}"
                )

        executor.execute()

    except SoftTimeLimitExceeded:
        # 软超时：任务运行超过 task_soft_time_limit，在 SIGKILL 前有机会做 cleanup
        logger.error(f"[exec_device_id={execution_device_id}] 任务执行超时（soft time limit），强制标记为失败")
        try:
            from app.models.execution import ExecutionDevice
            exec_device = db.query(ExecutionDevice).filter(
                ExecutionDevice.id == execution_device_id
            ).first()
            if exec_device and exec_device.status in EXECUTION_ACTIVE_STATUSES:
                exec_device.status = EXECUTION_STATUS_FAILED
                exec_device.last_error = "任务执行超时（超过最大执行时间限制），用例被强制终止"
                exec_device.finished_at = datetime.now()
                db.commit()
                _release_execution_device_resources(db, exec_device)
        except Exception as cleanup_err:
            logger.error(f"超时 cleanup 失败: {cleanup_err}")
    except Exception as e:
        logger.error(f"[exec_device_id={execution_device_id}] Celery 任务异常退出，强制标记失败并释放设备: {e}", exc_info=True)
        try:
            _mark_execution_device_failed(db, execution_device_id, str(e))
        except Exception as cleanup_err:
            logger.error(f"[exec_device_id={execution_device_id}] 异常 cleanup 失败: {cleanup_err}", exc_info=True)
    finally:
        reset_execution_log_context(log_context_token)
        db.close()


@celery_app.task(bind=True, queue=settings.celery_execution_queue)
def execute_script_on_device(self, execution_device_id: int, *args, **kwargs):
    """执行单台设备上的已生成 pytest 脚本。"""
    from app.core.script_test_executor import ScriptTestExecutor
    from app.models.execution import ExecutionDevice

    db = SessionLocal()
    log_context_token = None
    try:
        item = _claim_execution_device(db, execution_device_id, self.request.id)
        log_context_token = _set_task_log_context(item)
        if not item:
            return {"skipped": True, "reason": "stale_or_claimed"}
        ScriptTestExecutor(db, execution_device_id).execute()
        db.refresh(item)
        _release_execution_device_resources(db, item)
    except Exception as exc:
        logger.error("脚本执行任务失败: exec_device_id=%s, error=%s", execution_device_id, exc, exc_info=True)
        _mark_execution_device_failed(db, execution_device_id, str(exc))
    finally:
        reset_execution_log_context(log_context_token)
        db.close()


@celery_app.task(
    bind=True,
    queue=settings.celery_download_queue,
    time_limit=1200,
    soft_time_limit=1080,
)
def prepare_plan_packages(
    self,
    plan_id: int,
    android_version_id: Optional[int] = None,
    ios_version_id: Optional[int] = None,
    *args,
    **kwargs
):
    """后台预下载安装包，避免执行接口阻塞"""
    from app.models.test_plan import TestPlan
    from app.services.test_plan_service import TestPlanService

    db = SessionLocal()
    try:
        plan = db.query(TestPlan).filter(TestPlan.id == plan_id).first()
        if not plan:
            return
        service = TestPlanService(db)
        service._prepare_app_packages(
            plan,
            android_version_id=android_version_id,
            ios_version_id=ios_version_id,
        )
    finally:
        db.close()
