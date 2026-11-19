"""测试计划失败设备结果的原地覆盖重试服务。"""

from collections import defaultdict
from datetime import datetime
import logging
from typing import Iterable
from uuid import uuid4

from sqlalchemy.orm import Session, selectinload

from app.enums import (
    EXECUTION_ACTIVE_STATUSES,
    EXECUTION_STATUS_FAILED,
    EXECUTION_STATUS_PENDING,
    ExecutionModeEnum,
)
from app.models.device import Device, DeviceStatusEnum
from app.models.execution import Execution, ExecutionDevice, ExecutionStepResult
from app.models.test_plan import TestPlanExecution, TestPlanStatusEnum
from app.services.execution_service import ExecutionService
from app.services.script_execution_service import refresh_script_result_to_current
from app.services.screenshot_service import ScreenshotService
from app.services.test_plan_service import TestPlanService

logger = logging.getLogger(__name__)


class PlanRetryValidationError(ValueError):
    """重试请求不满足计划、结果或设备约束。"""


class TestPlanRetryService:
    def __init__(self, db: Session):
        self.db = db

    def retry(
        self,
        plan_execution_id: int,
        *,
        execution_device_ids: Iterable[int] | None = None,
        retry_all_failed: bool = False,
    ) -> dict:
        """锁定并重置失败结果，再按原设备构造串行任务链。"""
        requested_ids = sorted(set(execution_device_ids or []))
        if retry_all_failed and requested_ids:
            raise PlanRetryValidationError("一键全部重试不能同时指定单个重试目标")
        if not retry_all_failed and len(requested_ids) != 1:
            raise PlanRetryValidationError("单个重试必须且只能指定一个失败设备结果")

        try:
            plan_execution = (
                self.db.query(TestPlanExecution)
                .filter(TestPlanExecution.id == plan_execution_id)
                .with_for_update()
                .one_or_none()
            )
            if not plan_execution:
                raise PlanRetryValidationError("测试计划执行记录不存在")
            if plan_execution.status != TestPlanStatusEnum.completed:
                raise PlanRetryValidationError("只有已完成的测试计划执行才能重试失败结果")

            targets = self._load_targets(
                plan_execution_id,
                requested_ids=requested_ids,
                retry_all_failed=retry_all_failed,
            )
            if not targets:
                raise PlanRetryValidationError("当前测试计划执行没有可重试的失败结果")
            if not retry_all_failed and {item.id for item in targets} != set(requested_ids):
                raise PlanRetryValidationError("指定的设备结果不属于当前测试计划执行")
            invalid = [item.id for item in targets if item.status != EXECUTION_STATUS_FAILED]
            if invalid:
                raise PlanRetryValidationError(
                    "只有执行失败的设备和用例可以重试，当前不可重试: "
                    + ", ".join(str(item_id) for item_id in invalid)
                )

            self._validate_execution_payloads(plan_execution, targets)
            devices = self._lock_and_validate_devices(targets)
            screenshot_urls = self._collect_screenshot_urls(targets)
            execution_ids = {item.execution_id for item in targets}
            rerun_batch_id = str(uuid4())

            for item in targets:
                self._refresh_script_reference_for_retry(item)
                self._reset_device_result(item)
            for execution_id in execution_ids:
                execution = self.db.get(Execution, execution_id)
                execution.status = EXECUTION_STATUS_PENDING
                execution.started_at = None
                execution.finished_at = None
                execution.rerun_batch_id = rerun_batch_id

            plan_execution.status = TestPlanStatusEnum.running
            # 报告的执行起止时间只反映首次正式执行，因此保留 finished_at 不清空。
            # "正在运行"由 status 表达，不靠抹掉结束时间来表示。
            if plan_execution.test_plan:
                plan_execution.test_plan.status = TestPlanStatusEnum.running
            for device in devices:
                device.busy = True

            target_ids = [item.id for item in targets]
            device_task_ids = self._build_device_task_ids(targets)
            mode = plan_execution.execution_mode
            android_version_id = next(
                (item.execution.android_version_id for item in targets if item.execution.android_version_id),
                None,
            )
            ios_version_id = next(
                (item.execution.ios_version_id for item in targets if item.execution.ios_version_id),
                None,
            )
            plan_id = plan_execution.test_plan_id
            self.db.commit()

            # 统计先反映 pending 状态；截图只删除被覆盖结果实际引用的对象。
            try:
                TestPlanService(self.db).update_execution_stats(plan_execution_id)
            except Exception:
                # 统计会在每个设备任务结束时再次刷新；这里失败不能阻止已落库任务投递。
                logger.exception("重试任务投递前刷新计划统计失败: plan_execution_id=%s", plan_execution_id)
                self.db.rollback()
            self._delete_screenshots(screenshot_urls)

            try:
                self._dispatch(
                    device_task_ids,
                    mode,
                    plan_id=plan_id,
                    android_version_id=android_version_id,
                    ios_version_id=ios_version_id,
                )
            except Exception as exc:
                self._mark_dispatch_failed(target_ids, str(exc))
                raise RuntimeError("重试任务投递失败，请检查 Celery 服务") from exc

            return {
                "plan_execution_id": plan_execution_id,
                "accepted_count": len(target_ids),
                "device_count": len(devices),
                "execution_device_ids": target_ids,
                "status": TestPlanStatusEnum.running.value,
            }
        except Exception:
            self.db.rollback()
            raise

    def _load_targets(self, plan_execution_id, *, requested_ids, retry_all_failed):
        query = (
            self.db.query(ExecutionDevice)
            .join(Execution, Execution.id == ExecutionDevice.execution_id)
            .options(
                selectinload(ExecutionDevice.execution).selectinload(Execution.test_case),
                selectinload(ExecutionDevice.device),
                selectinload(ExecutionDevice.script_result),
                selectinload(ExecutionDevice.step_results),
            )
            .filter(Execution.plan_execution_id == plan_execution_id)
        )
        if retry_all_failed:
            query = query.filter(ExecutionDevice.status == EXECUTION_STATUS_FAILED)
        else:
            query = query.filter(ExecutionDevice.id.in_(requested_ids))
        return query.order_by(Execution.id, ExecutionDevice.id).with_for_update().all()

    @staticmethod
    def _validate_execution_payloads(plan_execution, targets) -> None:
        mode = plan_execution.execution_mode
        if mode not in {ExecutionModeEnum.ai.value, ExecutionModeEnum.script.value}:
            raise PlanRetryValidationError(f"不支持重试的执行方式: {mode}")
        if mode == ExecutionModeEnum.script.value:
            missing = [item.id for item in targets if not item.script_result]
            if missing:
                raise PlanRetryValidationError(
                    "脚本执行结果缺少原脚本引用，无法重试: "
                    + ", ".join(str(item_id) for item_id in missing)
                )

    def _lock_and_validate_devices(self, targets) -> list[Device]:
        device_ids = sorted({item.device_id for item in targets})
        devices = (
            self.db.query(Device)
            .filter(Device.id.in_(device_ids))
            .order_by(Device.id)
            .with_for_update()
            .all()
        )
        by_id = {device.id: device for device in devices}
        problems = []
        for device_id in device_ids:
            device = by_id.get(device_id)
            if not device:
                problems.append(f"设备 #{device_id} 不存在")
            elif device.status != DeviceStatusEnum.online:
                problems.append(f"{device.name} 已离线")
            elif device.busy:
                problems.append(f"{device.name} 正在被占用")

        active_device_ids = {
            row[0]
            for row in self.db.query(ExecutionDevice.device_id).filter(
                ExecutionDevice.device_id.in_(device_ids),
                ExecutionDevice.status.in_(EXECUTION_ACTIVE_STATUSES),
            ).distinct().all()
        }
        for device_id in sorted(active_device_ids):
            device = by_id.get(device_id)
            name = device.name if device else f"设备 #{device_id}"
            problems.append(f"{name} 存在未完成任务")
        if problems:
            raise PlanRetryValidationError("原执行设备当前不可用：" + "；".join(dict.fromkeys(problems)))
        return devices

    def _reset_device_result(self, item: ExecutionDevice) -> None:
        self.db.query(ExecutionStepResult).filter(
            ExecutionStepResult.execution_device_id == item.id
        ).delete(synchronize_session=False)
        item.status = EXECUTION_STATUS_PENDING
        item.celery_task_id = None
        item.last_error = None
        item.action_trace = None
        item.started_at = None
        item.finished_at = None
        item.rerun_count = int(item.rerun_count or 0) + 1
        if item.script_result:
            result = item.script_result
            result.pytest_exit_code = None
            result.stdout = None
            result.stderr = None
            result.output_truncated = False
            result.process_pid = None
            result.process_group_id = None
            result.started_at = None
            result.finished_at = None

    @staticmethod
    def _refresh_script_reference_for_retry(item: ExecutionDevice) -> None:
        """重试脚本任务时，将固化引用切换为当前平台和语言的最新脚本。

        重试的语义是验证当前修复是否生效，而不是复现首次失败时的历史脚本。
        仅在失败结果已被锁定、任务重新投递之前调用，因此不会影响已运行任务。
        """
        result = item.script_result
        if not result:
            return
        execution = item.execution
        old_key = getattr(result, "script_key", None)
        try:
            refresh_script_result_to_current(result, execution)
        except Exception as exc:
            raise PlanRetryValidationError(
                f"{exc}，无法使用最新脚本重试"
            ) from exc
        logger.info(
            "计划脚本重试已刷新脚本引用: execution_device_id=%s, %s -> %s, "
            "format_version=%s",
            item.id, old_key, result.script_key, result.script_format_version,
        )

    @staticmethod
    def _collect_screenshot_urls(targets) -> list[str]:
        urls = []
        for item in targets:
            for step in item.step_results:
                if step.main_screenshot_path:
                    urls.append(step.main_screenshot_path)
                extra = step.extra_screenshots or []
                if isinstance(extra, dict):
                    extra = extra.values()
                for value in extra:
                    if isinstance(value, str):
                        urls.append(value)
                    elif isinstance(value, dict):
                        url = value.get("url") or value.get("path")
                        if url:
                            urls.append(url)
        return list(dict.fromkeys(urls))

    @staticmethod
    def _delete_screenshots(urls: list[str]) -> None:
        if not urls:
            return
        try:
            ScreenshotService().delete_screenshots(urls)
        except Exception:
            # 数据库结果已经覆盖，OSS 清理失败不能恢复旧结果或阻塞重试。
            pass

    @staticmethod
    def _build_device_task_ids(targets) -> dict[int, list[int]]:
        grouped = defaultdict(list)
        for item in sorted(targets, key=lambda row: (row.execution_id, row.id)):
            grouped[item.device_id].append(item.id)
        return dict(grouped)

    @staticmethod
    def _dispatch(
        device_task_ids: dict[int, list[int]],
        mode: str,
        *,
        plan_id: int,
        android_version_id: int | None,
        ios_version_id: int | None,
    ) -> None:
        from celery import chain, group
        from app.tasks.execution_tasks import (
            execute_script_on_device,
            execute_test_on_device,
            prepare_plan_packages,
        )

        task = execute_script_on_device if mode == ExecutionModeEnum.script.value else execute_test_on_device
        signatures = []
        for task_ids in device_task_ids.values():
            signatures.append(
                task.si(task_ids[0]) if len(task_ids) == 1
                else chain(task.si(item_id) for item_id in task_ids)
            )
        parallel_execution = group(*signatures) if len(signatures) > 1 else signatures[0]
        if (
            mode == ExecutionModeEnum.ai.value
            and (android_version_id or ios_version_id)
        ):
            workflow = chain(
                prepare_plan_packages.si(
                    plan_id,
                    android_version_id,
                    ios_version_id,
                ),
                parallel_execution,
            )
        else:
            workflow = parallel_execution
        workflow.apply_async()

    def _mark_dispatch_failed(self, target_ids: list[int], error: str) -> None:
        now = datetime.now()
        targets = self.db.query(ExecutionDevice).filter(
            ExecutionDevice.id.in_(target_ids),
            ExecutionDevice.status == EXECUTION_STATUS_PENDING,
        ).all()
        affected_execution_ids = set()
        for item in targets:
            item.status = EXECUTION_STATUS_FAILED
            item.last_error = f"重试任务投递失败: {error}"
            item.finished_at = now
            affected_execution_ids.add(item.execution_id)
        self.db.flush()
        execution_service = ExecutionService(self.db)
        for item in targets:
            execution_service.release_device_if_no_active_executions(item.device_id)
        self.db.commit()
        for execution_id in affected_execution_ids:
            execution_service.update_execution_status(execution_id)
