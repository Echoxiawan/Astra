from datetime import datetime
from typing import List, Sequence

from sqlalchemy.orm import Session

from app.core.logger import get_logger
from app.enums import (
    EXECUTION_ACTIVE_STATUSES,
    EXECUTION_STATUS_CANCELLED,
    STEP_ACTIVE_STATUSES,
    STEP_STATUS_SKIPPED,
    USER_CANCEL_MESSAGE,
)
from app.models.execution import ExecutionDevice, ExecutionStepResult
from app.services.execution_service import ExecutionService
from app.tasks import celery_app


logger = get_logger()


class ExecutionCancellationService:
    """统一处理执行取消时的任务撤销、步骤清理和设备释放。"""

    def __init__(self, db: Session):
        self.db = db

    def cancel_execution_devices(
        self,
        execution_devices: Sequence[ExecutionDevice],
        *,
        final_status=EXECUTION_STATUS_CANCELLED,
        message: str = USER_CANCEL_MESSAGE,
    ) -> dict:
        """取消一组设备执行记录，不在内部提交事务。

        final_status/message 允许调用方改写终态：取消重试时要落回 failed，
        使该结果仍满足"失败才可重试"的前置条件，可以再次重试。
        """
        revoked_tasks: List[str] = []
        cancelled_devices = 0
        affected_device_ids: set[int] = set()

        for exec_device in execution_devices:
            if exec_device.status not in EXECUTION_ACTIVE_STATUSES:
                continue

            task_id = self._revoke_task(exec_device)
            if task_id:
                revoked_tasks.append(task_id)

            self._skip_active_steps(exec_device.id)
            self._mark_device_execution_cancelled(
                exec_device, final_status=final_status, message=message
            )
            affected_device_ids.add(exec_device.device_id)
            cancelled_devices += 1

        # 所有执行记录状态写完后再释放设备，避免链式用例中前一条取消时
        # 后一条仍是 pending，导致设备被误判为仍在占用。
        execution_service = ExecutionService(self.db)
        for device_id in affected_device_ids:
            execution_service.release_device_if_no_active_executions(device_id)

        return {
            "revoked_tasks": revoked_tasks,
            "cancelled_devices": cancelled_devices,
        }
    def _revoke_task(self, exec_device: ExecutionDevice) -> str | None:
        if not exec_device.celery_task_id:
            return None

        try:
            # SIGTERM 让 executor finally 块有机会关闭 Appium session。
            celery_app.control.revoke(
                exec_device.celery_task_id,
                terminate=True,
                signal="SIGTERM",
            )
            return exec_device.celery_task_id
        except Exception as e:
            logger.warning(f"撤销 Celery 任务失败 (task_id={exec_device.celery_task_id}): {e}")
            return None

    def _skip_active_steps(self, execution_device_id: int) -> None:
        self.db.query(ExecutionStepResult).filter(
            ExecutionStepResult.execution_device_id == execution_device_id,
            ExecutionStepResult.status.in_(STEP_ACTIVE_STATUSES),
        ).update(
            {"status": STEP_STATUS_SKIPPED, "error_message": USER_CANCEL_MESSAGE},
            synchronize_session=False,
        )

    def _mark_device_execution_cancelled(
        self,
        exec_device: ExecutionDevice,
        *,
        final_status=EXECUTION_STATUS_CANCELLED,
        message: str = USER_CANCEL_MESSAGE,
    ) -> None:
        exec_device.status = final_status
        exec_device.last_error = message
        exec_device.finished_at = datetime.now()
        if exec_device.script_result:
            exec_device.script_result.finished_at = exec_device.finished_at
