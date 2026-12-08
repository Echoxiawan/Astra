from sqlalchemy.orm import Session
from typing import List, Optional
from datetime import datetime

from app.models.device import Device, DeviceStatusEnum
from app.models.app import AppVersion
from app.models.test_case import TestCase, TestStep
from app.models.execution import Execution, ExecutionDevice, ExecutionStepResult
from app.schemas.execution import ExecutionCreate
from app.enums import (
    EXECUTION_ACTIVE_STATUSES,
    EXECUTION_FINISHED_STATUSES,
    EXECUTION_STATUS_CANCELLED,
    EXECUTION_STATUS_FAILED,
    EXECUTION_STATUS_PARTIAL_SUCCESS,
    EXECUTION_STATUS_PENDING,
    EXECUTION_STATUS_SKIPPED,
    EXECUTION_STATUS_SUCCESS,
    ExecutionModeEnum,
)

from app.services.device_service import DeviceService
from app.services.execution_snapshot_service import build_execution_snapshots
from app.constants import normalize_target_language
from app.core.logger import get_logger

logger = get_logger()


def resolve_finished_execution_status(device_statuses):
    """汇总已全部终止的设备结果。"""
    total_count = len(device_statuses)
    if total_count == 0:
        return EXECUTION_STATUS_SKIPPED
    success_count = sum(status == EXECUTION_STATUS_SUCCESS for status in device_statuses)
    failed_count = sum(status == EXECUTION_STATUS_FAILED for status in device_statuses)
    skipped_count = sum(status == EXECUTION_STATUS_SKIPPED for status in device_statuses)
    cancelled_count = sum(status == EXECUTION_STATUS_CANCELLED for status in device_statuses)

    if success_count == total_count:
        return EXECUTION_STATUS_SUCCESS
    if skipped_count == total_count:
        return EXECUTION_STATUS_SKIPPED
    if cancelled_count == total_count:
        return EXECUTION_STATUS_CANCELLED
    if failed_count > 0 and success_count == 0:
        return EXECUTION_STATUS_FAILED
    if success_count > 0 and failed_count == 0 and cancelled_count == 0:
        return EXECUTION_STATUS_SUCCESS
    return EXECUTION_STATUS_PARTIAL_SUCCESS


class ExecutionService:
    def __init__(self, db: Session):
        self.db = db
        self.device_service = DeviceService(db)

    def publish_successful_device_script(self, execution_device_id: int) -> bool:
        """AI 设备执行成功后立即发布该设备所属平台的脚本。

        发布失败不能影响设备结果落库或父执行状态聚合；发布服务内部负责校验
        设备终态、动作轨迹、运行模式以及同平台并发发布。
        """
        try:
            exec_device = (
                self.db.query(ExecutionDevice)
                .filter(ExecutionDevice.id == execution_device_id)
                .first()
            )
            platform_val = (
                str(getattr(exec_device.device.platform, "value", exec_device.device.platform)).lower()
                if exec_device and exec_device.device
                else ""
            )
            if platform_val == "web":
                from app.services.playwright_script_service import PlaywrightScriptService

                return PlaywrightScriptService(self.db).publish_device(execution_device_id)

            from app.services.appium_script_service import AppiumScriptService

            return AppiumScriptService(self.db).publish_device(execution_device_id)
        except Exception:
            logger.exception(
                "设备执行 %s 成功，但脚本即时发布发生异常",
                execution_device_id,
            )
            return False

    def _latest_installable_version_id(self, app_id: int, platform: str) -> Optional[int]:
        """返回指定 App 平台最新的可用版本 ID（Web 平台只需有入口 URL，不要求安装包）。"""
        query = self.db.query(AppVersion.id).filter(
            AppVersion.app_id == app_id,
            AppVersion.platform == platform,
            AppVersion.bundle_id.isnot(None),
            AppVersion.bundle_id != "",
        )
        if str(platform or "").lower() != "web":
            query = query.filter(
                AppVersion.install_url.isnot(None),
                AppVersion.install_url != "",
            )
        version = (
            query.order_by(
                AppVersion.updated_at.desc(),
                AppVersion.created_at.desc(),
                AppVersion.id.desc(),
            )
            .first()
        )
        return int(version[0]) if version else None

    def create_execution(self, execution_in: ExecutionCreate) -> Execution:
        test_case = self.db.query(TestCase).filter(
            TestCase.id == execution_in.test_case_id
        ).first()
        if not test_case:
            raise ValueError("Test case not found")

        selected_devices = self.device_service.get_available_devices(
            device_ids=execution_in.device_ids,
            group_ids=execution_in.group_ids,
            tag_ids=execution_in.tag_ids,
            select_all=execution_in.select_all,
            platform_filter=execution_in.platform_filter
        )

        if not selected_devices:
            all_devices = []
            if execution_in.select_all:
                all_devices = self.device_service.get_all_devices(execution_in.platform_filter)
            else:
                if execution_in.device_ids:
                    all_devices.extend(self.device_service.get_devices_by_ids(execution_in.device_ids))
                if execution_in.group_ids:
                    all_devices.extend(self.device_service.get_devices_by_group_ids(execution_in.group_ids))
                if execution_in.tag_ids:
                    all_devices.extend(self.device_service.get_devices_by_tag_ids(execution_in.tag_ids))
            selected_devices = all_devices if all_devices else []

        if not selected_devices:
            raise ValueError("No devices available for execution")

        devices = self.lock_available_devices(selected_devices)

        if not devices:
            raise ValueError("No devices available for execution")

        effective_android_version_id = execution_in.android_version_id
        effective_ios_version_id = execution_in.ios_version_id
        effective_web_version_id = getattr(execution_in, "web_version_id", None)
        test_case_app_id = getattr(test_case, "app_id", None)
        if test_case_app_id is not None:
            if any(device.platform.value.lower() == "android" for device in devices) and not effective_android_version_id:
                effective_android_version_id = self._latest_installable_version_id(test_case_app_id, "android")
            if any(device.platform.value.lower() == "ios" for device in devices) and not effective_ios_version_id:
                effective_ios_version_id = self._latest_installable_version_id(test_case_app_id, "ios")
            if any(device.platform.value.lower() == "web" for device in devices) and not effective_web_version_id:
                effective_web_version_id = self._latest_installable_version_id(test_case_app_id, "web")

            missing_platform_versions = []
            if any(device.platform.value.lower() == "android" for device in devices) and not effective_android_version_id:
                missing_platform_versions.append("Android")
            if any(device.platform.value.lower() == "ios" for device in devices) and not effective_ios_version_id:
                missing_platform_versions.append("iOS")
            if any(device.platform.value.lower() == "web" for device in devices) and not effective_web_version_id:
                missing_platform_versions.append("Web")
            if missing_platform_versions:
                raise ValueError(
                    "未找到可用的最新应用/站点版本: " + ", ".join(missing_platform_versions)
                )

        execution = Execution(
            test_case_id=execution_in.test_case_id,
            **build_execution_snapshots(self.db, test_case),
            android_version_id=effective_android_version_id,
            ios_version_id=effective_ios_version_id,
            web_version_id=effective_web_version_id,
            app_language=normalize_target_language(execution_in.app_language),
            trigger_type=execution_in.trigger_type,
            status=EXECUTION_STATUS_PENDING,
            created_by=execution_in.created_by,
            app_default_language=execution_in.app_default_language,
            is_debug_mode=execution_in.is_debug_mode,
            execution_mode=ExecutionModeEnum.ai.value,
        )
        self.db.add(execution)
        self.db.flush()

        logger.info(f"正在创建执行任务 {execution.id}，关联测试用例 {test_case.id}，设备数量: {len(devices)}")

        for device in devices:
            exec_device = ExecutionDevice(
                execution_id=execution.id,
                device_id=device.id
            )
            self.db.add(exec_device)
            # 立即标记设备为繁忙，防止竞态条件
            device.busy = True
            self.db.add(device)

        self.db.commit()
        self.db.refresh(execution)

        # 如果是单次执行的调试模式，将标记存入 Redis缓存 (有效期1小时)
        if hasattr(execution_in, 'is_debug_mode') and execution_in.is_debug_mode:
            try:
                import redis
                from app.config import settings
                redis_client = redis.from_url(settings.REDIS_URL, decode_responses=True)
                redis_client.setex(f"exec_debug_{execution.id}", 3600, "1")
                logger.info(f"🔨 开启调试模式执行，已将临时标识下发至Redis (key: exec_debug_{execution.id})")
            except Exception as e:
                logger.warning(f"无法将 debug_mode 写入 Redis: {e}")

        self._trigger_execution_tasks(execution.id)

        return execution

    def _trigger_execution_tasks(self, execution_id: int):
        try:
            from app.tasks.execution_tasks import execute_test_on_device

            execution = self.db.query(Execution).filter(Execution.id == execution_id).first()
            for exec_device in execution.execution_devices:
                task = execute_test_on_device.delay(exec_device.id)
                exec_device.celery_task_id = task.id
            self.db.commit()
        except ImportError:
            pass

    def lock_available_devices(self, devices: List[Device]) -> List[Device]:
        """锁定候选设备行，并返回当前仍在线且空闲的设备。

        所有执行入口都应通过这里完成最终设备占用判断，避免多个请求同时
        读取到 busy=False 后重复分配同一台设备。
        """
        device_ids = sorted({device.id for device in devices})
        if not device_ids:
            return []

        locked_devices = (
            self.db.query(Device)
            .filter(Device.id.in_(device_ids))
            .order_by(Device.id)
            .with_for_update()
            .all()
        )
        return [
            device for device in locked_devices
            if device.status == DeviceStatusEnum.online and not device.busy
        ]

    def release_device_if_no_active_executions(self, device_id: int) -> bool:
        """同一设备没有待执行/执行中的记录时才释放设备。

        测试计划会为同一设备创建多条链式 ExecutionDevice。某个用例结束时，
        后续用例可能仍是 pending，不能把物理设备提前标记为空闲。
        """
        self.db.flush()
        active_execution = self.db.query(ExecutionDevice).filter(
            ExecutionDevice.device_id == device_id,
            ExecutionDevice.status.in_(EXECUTION_ACTIVE_STATUSES)
        ).first()
        if active_execution:
            logger.info(
                "设备 %s 仍有未完成执行记录 #%s，保持 busy=True",
                device_id,
                active_execution.id,
            )
            return False

        device = self.db.query(Device).filter(Device.id == device_id).first()
        if device and device.busy:
            device.busy = False
            logger.info("设备 %s 已无未完成执行记录，释放 busy 状态", device_id)
            return True
        return False


    def update_execution_status(self, execution_id: int):
        """更新执行记录的总体状态（公共方法）"""
        execution = self.db.query(Execution).filter(Execution.id == execution_id).first()
        if not execution:
            return

        # 强制刷新以获取最新状态
        self.db.expire(execution)
        self.db.refresh(execution)

        # 显式查询设备状态
        execution_devices = self.db.query(ExecutionDevice).filter(
            ExecutionDevice.execution_id == execution_id
        ).all()

        all_finished = all(
            ed.status in EXECUTION_FINISHED_STATUSES
            for ed in execution_devices
        )

        if all_finished:
            success_count = sum(1 for ed in execution_devices if ed.status == EXECUTION_STATUS_SUCCESS)
            failed_count = sum(1 for ed in execution_devices if ed.status == EXECUTION_STATUS_FAILED)
            skipped_count = sum(1 for ed in execution_devices if ed.status == EXECUTION_STATUS_SKIPPED)
            cancelled_count = sum(1 for ed in execution_devices if ed.status == EXECUTION_STATUS_CANCELLED)
            total_count = len(execution_devices)

            execution.status = resolve_finished_execution_status(
                [ed.status for ed in execution_devices]
            )
            execution.finished_at = datetime.now()

            # 提交状态更新到数据库
            self.db.commit()

            logger.info(
                f"执行任务 {execution.id} 已完成，状态: {execution.status} "
                f"(成功: {success_count}/{total_count}，失败: {failed_count}，"
                f"跳过: {skipped_count}，取消: {cancelled_count})"
            )

            # 通过 Redis Pub/Sub 发送执行完成消息
            try:
                from app.services.redis_pubsub import get_redis_pubsub
                redis_pubsub = get_redis_pubsub()
                redis_pubsub.publish_execution_update(
                    execution_id=execution.id,
                    data={
                        "status": execution.status,
                        "finished_at": execution.finished_at.isoformat() if execution.finished_at else None,
                        "success_count": success_count,
                        "total_count": total_count
                    }
                )
            except Exception as e:
                logger.warning(f"Failed to publish execution update via Redis: {e}")

            # 如果属于测试计划执行，更新测试计划执行的统计
            if execution.plan_execution_id:
                try:
                    logger.info(f"执行 {execution.id} 属于测试计划 {execution.plan_execution_id}，准备更新统计...")
                    from app.services.test_plan_service import TestPlanService
                    plan_service = TestPlanService(self.db)
                    plan_service.update_execution_stats(execution.plan_execution_id)
                    logger.info(f"已从执行 {execution.id} 成功调用测试计划 {execution.plan_execution_id} 的统计更新")
                except Exception as e:
                    logger.warning(f"更新测试计划执行统计失败: {e}", exc_info=True)
