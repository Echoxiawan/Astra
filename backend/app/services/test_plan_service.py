from typing import List, Optional, Dict, Any
from datetime import datetime
from sqlalchemy.orm import Session
from sqlalchemy import and_, or_

from app.models.test_plan import TestPlan, TestPlanExecution, TestPlanStatusEnum, TestPlanTriggerEnum
from app.models.test_case import TestCase, TestCaseStatusEnum
from app.models.test_suite import TestSuite, test_suite_case_relation
from app.models.device import Device
from app.models.execution import Execution, ExecutionDevice, TriggerTypeEnum
from app.schemas.test_plan import TestPlanCreate, TestPlanUpdate
from app.services.execution_service import ExecutionService
from app.services.execution_snapshot_service import build_execution_snapshots
from app.constants import normalize_target_language
from app.enums import (
    EXECUTION_ACTIVE_STATUSES,
    EXECUTION_STATUS_CANCELLED,
    EXECUTION_STATUS_FAILED,
    EXECUTION_STATUS_SKIPPED,
    EXECUTION_STATUS_SUCCESS,
    ExecutionModeEnum,
)


class FeishuNotifyError(RuntimeError):
    """飞书通知未开启、未配置或投递失败。

    自动通知捕获后仅记日志；手动补发把消息回显给用户。
    """


def classify_finished_plan_case(device_statuses):
    """把一个用例的设备终态归类为 passed/failed/skipped。"""
    if any(status == EXECUTION_STATUS_FAILED for status in device_statuses):
        return "failed"
    if (
        any(status == EXECUTION_STATUS_SUCCESS for status in device_statuses)
        and all(
            status in {EXECUTION_STATUS_SUCCESS, EXECUTION_STATUS_SKIPPED}
            for status in device_statuses
        )
    ):
        return "passed"
    return "skipped"


class TestPlanService:
    """测试计划服务"""

    def __init__(self, db: Session):
        self.db = db

    def create(self, data: TestPlanCreate, created_by: Optional[str] = None) -> TestPlan:
        """创建测试计划"""
        plan = TestPlan(
            name=data.name,
            description=data.description,
            app_id=data.app_id,
            filter_criteria=None,
            android_version_id=data.android_version_id,
            ios_version_id=data.ios_version_id,
            web_version_id=getattr(data, "web_version_id", None),
            retry_count=data.retry_count,
            timeout_minutes=data.timeout_minutes,
            schedule_cron=data.schedule_cron,
            schedule_enabled=1 if data.schedule_enabled else 0,
            feishu_webhook=data.feishu_webhook,
            created_by=created_by
        )
        self.db.add(plan)
        self.db.flush()

        if data.device_ids:
            devices = self.db.query(Device).filter(Device.id.in_(data.device_ids)).all()
            plan.devices = devices

        if data.suite_ids:
            suites = self.db.query(TestSuite).filter(TestSuite.id.in_(data.suite_ids)).all()
            plan.test_suites = suites

        cases = self._resolve_plan_cases(
            data.app_id,
            suite_ids=data.suite_ids,
            case_ids=data.case_ids
        )
        if cases:
            plan.test_cases = cases

        self.db.commit()
        self.db.refresh(plan)
        return plan

    def get(self, plan_id: int) -> Optional[TestPlan]:
        """获取测试计划"""
        return self.db.query(TestPlan).filter(TestPlan.id == plan_id).first()

    def list(
        self,
        app_id: Optional[int] = None,
        status: Optional[TestPlanStatusEnum] = None,
        skip: int = 0,
        limit: int = 20,
        search: Optional[str] = None
    ) -> tuple[List[TestPlan], int]:
        """获取测试计划列表"""
        query = self.db.query(TestPlan)

        if app_id:
            query = query.filter(TestPlan.app_id == app_id)
        if status:
            query = query.filter(TestPlan.status == status)
        if search:
            query = query.filter(TestPlan.name.ilike(f"%{search}%"))

        total = query.count()
        plans = query.order_by(TestPlan.created_at.desc()).offset(skip).limit(limit).all()

        return plans, total

    def update(self, plan_id: int, data: TestPlanUpdate, updated_by: Optional[str] = None) -> Optional[TestPlan]:
        """更新测试计划"""
        plan = self.get(plan_id)
        if not plan:
            return None

        update_data = data.model_dump(exclude_unset=True, exclude={'device_ids', 'suite_ids', 'case_ids', 'filter_criteria'})
        for key, value in update_data.items():
            setattr(plan, key, value)

        # 设置更新人
        if updated_by:
            plan.updated_by = updated_by

        if "filter_criteria" in data.model_fields_set:
            plan.filter_criteria = None

        if data.device_ids is not None:
            devices = self.db.query(Device).filter(Device.id.in_(data.device_ids)).all()
            plan.devices = devices

        if data.suite_ids is not None:
            suites = self.db.query(TestSuite).filter(TestSuite.id.in_(data.suite_ids)).all()
            plan.test_suites = suites

        if data.suite_ids is not None or data.case_ids is not None or "filter_criteria" in data.model_fields_set:
            suite_ids = data.suite_ids if data.suite_ids is not None else [s.id for s in plan.test_suites]
            case_ids = data.case_ids if data.case_ids is not None else None
            cases = self._resolve_plan_cases(plan.app_id, suite_ids=suite_ids, case_ids=case_ids)
            plan.test_cases = cases

        self.db.commit()
        self.db.refresh(plan)
        return plan

    def delete(self, plan_id: int) -> bool:
        """删除测试计划"""
        plan = self.get(plan_id)
        if not plan:
            return False

        self.db.delete(plan)
        self.db.commit()
        return True

    def _resolve_plan_cases(
        self,
        app_id: int,
        suite_ids: Optional[List[int]] = None,
        case_ids: Optional[List[int]] = None
    ) -> List[TestCase]:
        """根据套件/指定用例汇总计划用例"""
        selected: Dict[int, TestCase] = {}

        if suite_ids:
            suite_cases = (
                self.db.query(TestCase)
                .join(test_suite_case_relation, TestCase.id == test_suite_case_relation.c.case_id)
                .filter(
                    test_suite_case_relation.c.suite_id.in_(suite_ids),
                    TestCase.app_id == app_id,
                    TestCase.status == TestCaseStatusEnum.active
                )
                .order_by(
                    test_suite_case_relation.c.suite_id,
                    test_suite_case_relation.c.order,
                    TestCase.id,
                )
                .all()
            )
            for case in suite_cases:
                selected[case.id] = case

        if case_ids:
            cases = self.db.query(TestCase).filter(TestCase.id.in_(case_ids)).all()
            case_map = {case.id: case for case in cases}
            for case_id in case_ids:
                case = case_map.get(case_id)
                if case:
                    selected[case.id] = case

        return list(selected.values())

    def _build_suite_by_case_id(self, plan: TestPlan) -> Dict[int, TestSuite]:
        """按计划中的套件关系记录每个用例执行时所属套件。"""
        suite_by_case_id: Dict[int, TestSuite] = {}
        for suite in plan.test_suites or []:
            for test_case in suite.test_cases or []:
                suite_by_case_id.setdefault(test_case.id, suite)
        return suite_by_case_id

    def refresh_cases(self, plan_id: int) -> Optional[TestPlan]:
        """根据套件刷新用例列表"""
        plan = self.get(plan_id)
        if not plan:
            return plan
        suite_ids = [s.id for s in plan.test_suites] if plan.test_suites else []
        if not suite_ids:
            return plan

        cases = self._resolve_plan_cases(plan.app_id, suite_ids=suite_ids)
        plan.test_cases = cases

        self.db.commit()
        self.db.refresh(plan)
        return plan

    def execute(
        self,
        plan_id: int,
        trigger_type: TestPlanTriggerEnum = TestPlanTriggerEnum.manual,
        created_by: Optional[str] = None,
        app_language: Optional[str] = None,
        app_default_language: Optional[str] = None,
        # 执行时动态选择的设备（None/空列表时回退到计划默认配置）
        device_ids: Optional[List[int]] = None,
        group_ids: Optional[List[int]] = None,
        tag_ids: Optional[List[int]] = None,
        select_all: bool = False,
        platform_filter: Optional[str] = None,
        # 执行时动态选择的APP版本（None时回退到计划默认配置）
        android_version_id: Optional[int] = None,
        ios_version_id: Optional[int] = None,
        web_version_id: Optional[int] = None,
    ) -> Optional[TestPlanExecution]:
        """执行测试计划

        设备选择优先级：执行时传入参数 > 计划默认配置
        版本选择优先级：执行时传入参数 > 计划默认配置
        定时执行（scheduled_tasks.py）不传新参数，自动回退到计划配置
        """
        plan = self.get(plan_id)
        if not plan:
            return None

        suite_ids = [s.id for s in plan.test_suites] if plan.test_suites else []
        cases = self._resolve_plan_cases(plan.app_id, suite_ids=suite_ids)
        if not cases and plan.test_cases:
            cases = plan.test_cases

        if not cases:
            raise ValueError("测试计划中没有用例")

        effective_app_language = normalize_target_language(app_language)

        # === 设备选择逻辑 ===
        # 优先使用执行时传入的设备参数，回退到计划默认配置
        runtime_devices = self._resolve_runtime_devices(
            plan=plan,
            device_ids=device_ids,
            group_ids=group_ids,
            tag_ids=tag_ids,
            select_all=select_all,
            platform_filter=platform_filter,
        )

        # === 版本选择逻辑 ===
        # 优先使用执行时传入的版本，回退到计划默认配置
        effective_android_version_id = android_version_id if android_version_id is not None else plan.android_version_id
        effective_ios_version_id = ios_version_id if ios_version_id is not None else plan.ios_version_id
        effective_web_version_id = web_version_id if web_version_id is not None else getattr(plan, "web_version_id", None)

        # 过滤出实际在线且空闲的设备，并锁定设备行防止并发计划重复占用。
        available_devices = ExecutionService(self.db).lock_available_devices(runtime_devices)
        skipped_devices = self._build_skipped_device_records(runtime_devices, available_devices)

        if not available_devices:
            raise ValueError(f"没有可用设备执行测试（{len(skipped_devices)} 台设备离线或繁忙）")

        plan_execution = TestPlanExecution(
            test_plan_id=plan_id,
            status=TestPlanStatusEnum.running,
            trigger_type=trigger_type,
            total_cases=len(cases),
            total_devices=len(available_devices),
            skipped_devices=skipped_devices if skipped_devices else None,
            started_at=datetime.now(),
            created_by=created_by,
            execution_mode=ExecutionModeEnum.ai.value,
        )
        self.db.add(plan_execution)
        self.db.flush()

        plan.status = TestPlanStatusEnum.running

        # 只为可用设备创建执行任务
        plan.test_cases = cases
        suite_by_case_id = self._build_suite_by_case_id(plan)
        for test_case in cases:
            execution = Execution(
                test_case_id=test_case.id,
                plan_execution_id=plan_execution.id,
                **build_execution_snapshots(
                    self.db,
                    test_case,
                    suite=suite_by_case_id.get(test_case.id),
                ),
                trigger_type=TriggerTypeEnum(trigger_type.value),
                created_by=created_by,
                # 传递有效的APP版本（已应用执行时覆盖逻辑）
                android_version_id=effective_android_version_id,
                ios_version_id=effective_ios_version_id,
                web_version_id=effective_web_version_id,
                # 传递APP语言设置
                app_language=effective_app_language,
                app_default_language=app_default_language,
                execution_mode=ExecutionModeEnum.ai.value,
            )
            self.db.add(execution)
            self.db.flush()

            for device in available_devices:
                exec_device = ExecutionDevice(
                    execution_id=execution.id,
                    device_id=device.id
                )
                self.db.add(exec_device)
                # 标记设备繁忙
                device.busy = True

        self.db.commit()
        self.db.refresh(plan_execution)

        return plan_execution

    def _build_skipped_device_records(
        self,
        requested_devices: List[Device],
        available_devices: List[Device],
    ) -> List[Dict[str, Any]]:
        """根据锁定后的设备状态生成未执行设备原因。"""
        from app.models.device import DeviceStatusEnum

        available_ids = {device.id for device in available_devices}
        skipped = []

        for device in requested_devices:
            fresh_device = self.db.get(Device, device.id)
            if not fresh_device:
                skipped.append({
                    "device_id": device.id,
                    "device_name": device.name,
                    "reason": "not_found",
                })
                continue

            if fresh_device.id in available_ids:
                continue

            reason = "offline" if fresh_device.status != DeviceStatusEnum.online else "busy"
            skipped.append({
                "device_id": fresh_device.id,
                "device_name": fresh_device.name,
                "platform": fresh_device.platform.value if fresh_device.platform else None,
                "reason": reason,
            })

        return skipped

    def _resolve_runtime_devices(self, plan: TestPlan, device_ids=None, group_ids=None, tag_ids=None, select_all=False, platform_filter=None) -> List[Device]:
        """解析执行时的设备列表

        优先级：执行时传入的设备参数 > 计划默认配置
        """
        has_runtime_selection = (
            (device_ids and len(device_ids) > 0) or
            (group_ids and len(group_ids) > 0) or
            (tag_ids and len(tag_ids) > 0) or
            select_all
        )

        if not has_runtime_selection:
            # 未传入执行时设备参数，回退到计划默认配置
            if not plan.devices:
                raise ValueError("测试计划中没有设备")
            return list(plan.devices)

        # 根据执行时参数这惟设备列表
        devices = []
        seen_ids = set()

        if select_all:
            # 选择所有设备
            from app.models.device import Device as DeviceModel
            query = self.db.query(DeviceModel)
            if platform_filter:
                query = query.filter(DeviceModel.platform == platform_filter)
            all_devices = query.all()
            for d in all_devices:
                if d.id not in seen_ids:
                    devices.append(d)
                    seen_ids.add(d.id)
        else:
            # 按指定设备ID选择
            if device_ids:
                from app.models.device import Device as DeviceModel
                for did in device_ids:
                    if did not in seen_ids:
                        d = self.db.query(DeviceModel).filter(DeviceModel.id == did).first()
                        if d:
                            if not platform_filter or (d.platform and d.platform.value == platform_filter):
                                devices.append(d)
                                seen_ids.add(d.id)

            # 按分组选择
            if group_ids:
                from app.models.device import DeviceGroup
                for gid in group_ids:
                    group = self.db.query(DeviceGroup).filter(DeviceGroup.id == gid).first()
                    if group and group.devices:
                        for d in group.devices:
                            if d.id not in seen_ids:
                                if not platform_filter or (d.platform and d.platform.value == platform_filter):
                                    devices.append(d)
                                    seen_ids.add(d.id)

            # 按标签选择
            if tag_ids:
                from app.models.device import DeviceTag
                for tid in tag_ids:
                    tag = self.db.query(DeviceTag).filter(DeviceTag.id == tid).first()
                    if tag and tag.devices:
                        for d in tag.devices:
                            if d.id not in seen_ids:
                                if not platform_filter or (d.platform and d.platform.value == platform_filter):
                                    devices.append(d)
                                    seen_ids.add(d.id)

        if not devices:
            raise ValueError("根据所选条件未找到任何设备")

        return devices


    def _prepare_app_packages(
        self,
        plan: TestPlan,
        android_version_id: Optional[int] = None,
        ios_version_id: Optional[int] = None,
    ):
        """
        预下载安装包（删除旧缓存并重新下载）

        Android 和 iOS 分别处理，多设备共享使用缓存
        """
        from app.models.app import App, AppVersion
        from app.services.app_installer import get_app_installer
        from app.core.logger import get_logger

        logger = get_logger()
        installer = get_app_installer()

        app = self.db.query(App).filter(App.id == plan.app_id).first()
        if not app:
            logger.warning(f"未找到APP: {plan.app_id}，跳过预下载")
            return

        logger.info(f"====== 预下载安装包 ======")
        effective_android_version_id = android_version_id if android_version_id is not None else plan.android_version_id
        effective_ios_version_id = ios_version_id if ios_version_id is not None else plan.ios_version_id
        effective_web_version_id = web_version_id if web_version_id is not None else getattr(plan, "web_version_id", None)

        # Android 版本
        if effective_android_version_id:
            android_version = self.db.query(AppVersion).filter(
                AppVersion.id == effective_android_version_id
            ).first()
            if android_version and android_version.install_url:
                version_name = f"{app.name}_{android_version.version_name}"
                logger.info(f"[Android] 准备安装包: {version_name}")
                installer.prepare_package(android_version.install_url, version_name)

        # iOS 版本
        if effective_ios_version_id:
            ios_version = self.db.query(AppVersion).filter(
                AppVersion.id == effective_ios_version_id
            ).first()
            if ios_version and ios_version.install_url:
                version_name = f"{app.name}_{ios_version.version_name}"
                logger.info(f"[iOS] 准备安装包: {version_name}")
                installer.prepare_package(ios_version.install_url, version_name)

        logger.info(f"====== 预下载完成 ======")

    def get_execution(self, execution_id: int) -> Optional[TestPlanExecution]:
        """获取测试计划执行记录"""
        return self.db.query(TestPlanExecution).filter(
            TestPlanExecution.id == execution_id
        ).first()

    def list_executions(
        self,
        plan_id: int,
        skip: int = 0,
        limit: int = 20
    ) -> tuple[List[TestPlanExecution], int]:
        """获取测试计划执行记录列表"""
        query = self.db.query(TestPlanExecution).filter(
            TestPlanExecution.test_plan_id == plan_id
        )

        total = query.count()
        executions = query.order_by(TestPlanExecution.created_at.desc()).offset(skip).limit(limit).all()

        return executions, total

    def update_execution_stats(self, plan_execution_id: int) -> Optional[TestPlanExecution]:
        """
        更新测试计划执行统计
        统计规则：
        - 以用例为统计维度（total_cases = 用例数）
        - 只要有任意一个参与设备失败，该用例就算失败
        - 只有所有参与设备都成功，该用例才算通过
        - 只统计参与执行的设备（排除跳过的设备）
        """
        plan_execution = self.get_execution(plan_execution_id)
        if not plan_execution:
            return None

        # 强制刷新关联关系，确保获取最新状态
        self.db.expire(plan_execution)
        self.db.refresh(plan_execution)

        from app.models.execution import Execution, ExecutionDevice

        # 获取所有用例执行记录
        case_executions = self.db.query(Execution).filter(
            Execution.plan_execution_id == plan_execution_id
        ).all()

        passed_cases = 0  # 通过的用例数（所有参与设备都成功）
        failed_cases = 0  # 失败的用例数（有任意参与设备失败）
        skipped_cases = 0  # 跳过的用例数
        all_finished = True
        all_cancelled = bool(case_executions)

        from app.core.logger import get_logger
        logger = get_logger()
        logger.info(f"开始更新测试计划执行(ID={plan_execution_id})统计, case_executions count={len(case_executions)}")

        for case_exec in case_executions:
            # 获取该用例在各设备上的执行结果（只统计参与执行的设备）
            exec_devices = self.db.query(ExecutionDevice).filter(
                ExecutionDevice.execution_id == case_exec.id
            ).all()

            if not exec_devices:
                # 没有设备执行该用例，视为跳过
                skipped_cases += 1
                all_cancelled = False
                logger.info(f"  用例 {case_exec.id} 没有执行设备，视为跳过")
                continue

            # 检查该用例在各设备上的执行状态
            device_statuses = [ed.status for ed in exec_devices]
            if not all(status == EXECUTION_STATUS_CANCELLED for status in device_statuses):
                all_cancelled = False

            # 检查是否还有未完成的设备（chain串行执行时pending是正常状态）
            if any(status in EXECUTION_ACTIVE_STATUSES for status in device_statuses):
                all_finished = False
                continue  # 未完成不计入统计

            # 只要有任意设备失败，该用例就算失败
            outcome = classify_finished_plan_case(device_statuses)
            if outcome == "failed":
                failed_cases += 1
            elif outcome == "passed":
                passed_cases += 1
            else:
                skipped_cases += 1

        logger.info(f"测试计划(ID={plan_execution_id})状态汇总: all_finished={all_finished}, passed={passed_cases}, failed={failed_cases}, skipped={skipped_cases}, 当前状态={plan_execution.status}")

        # 更新统计 - 使用用例级别的统计
        plan_execution.total_cases = len(case_executions)
        plan_execution.passed_cases = passed_cases
        plan_execution.failed_cases = failed_cases
        plan_execution.skipped_cases = skipped_cases

        # 只有首次完成时才更新状态并发送通知
        should_notify = False
        plan = None
        if all_finished and plan_execution.status != TestPlanStatusEnum.cancelled:
            final_plan_status = TestPlanStatusEnum.cancelled if all_cancelled else TestPlanStatusEnum.completed
            if plan_execution.status != final_plan_status:
                logger.info(f"测试计划执行(ID={plan_execution_id}) 全都完成，标记为 {final_plan_status}")
                plan_execution.status = final_plan_status
                # 只有首次执行收尾时才落结束时间；重试收尾不得改写它。
                if plan_execution.finished_at is None:
                    plan_execution.finished_at = datetime.now()
                should_notify = final_plan_status == TestPlanStatusEnum.completed
            else:
                logger.info(f"测试计划执行(ID={plan_execution_id}) 已经标记为 {final_plan_status}")

            plan = self.get(plan_execution.test_plan_id)
            if plan:
                plan.status = TestPlanStatusEnum.ready
        else:
            if not all_finished:
                logger.debug(f"测试计划执行(ID={plan_execution_id}) all_finished为False，暂不标记为completed和通知")
            elif plan_execution.status == TestPlanStatusEnum.cancelled:
                logger.info(f"测试计划执行(ID={plan_execution_id}) status为cancelled，跳过通知")

        if should_notify:
            self._send_feishu_notification(plan, plan_execution)

        self.db.commit()
        self.db.refresh(plan_execution)
        return plan_execution

    def send_feishu_report(self, plan: TestPlan, execution: TestPlanExecution, skip_enabled_check: bool = False) -> bool:
        """构建并发送飞书测试报告，成功返回 True。

        配置缺失或投递失败时抛 FeishuNotifyError。自动通知走
        _send_feishu_notification 静默包裹；手动补发直接调用本方法，
        以便把失败原因回显给用户。

        skip_enabled_check=True 时跳过全局开关(feishu_notify_enabled)校验，
        仅用于手动补发场景：用户主动点击发送即视为明确意图，不应被全局开关拦截；
        webhook 地址是否配置的校验始终保留，因为没有地址物理上无法发送。
        """
        from app.models.global_setting import GlobalSetting
        from app.core.logger import get_logger
        logger = get_logger()

        logger.info("开始检查是否需要发送飞书通知...")

        # 查询全局配置
        webhook_row = self.db.query(GlobalSetting).filter(GlobalSetting.key == "feishu_webhook").first()
        feishu_webhook = (webhook_row.value if webhook_row else "") or ""
        feishu_webhook = feishu_webhook.strip()

        if skip_enabled_check:
            feishu_enabled = True
        else:
            enabled_row = self.db.query(GlobalSetting).filter(GlobalSetting.key == "feishu_notify_enabled").first()
            feishu_enabled = (enabled_row.value if enabled_row else "0") == "1"

        logger.info(f"飞书配置情况: enabled={feishu_enabled}, webhook={'已配置' if feishu_webhook else '未配置'}")

        if not feishu_enabled:
            raise FeishuNotifyError("飞书通知未开启，请先在系统设置中开启")
        if not feishu_webhook:
            raise FeishuNotifyError("飞书 Webhook 地址未配置，请先在系统设置中填写")

        from app.services.feishu_service import send_test_report_sync
        from app.config import settings

        # 构建报告链接
        base_url = getattr(settings, 'BASE_URL', 'http://localhost:8000')
        report_url = f"{base_url}/reports?plan_execution_id={execution.id}"

        # 格式化起止时间
        start_time_str = execution.started_at.strftime("%Y-%m-%d %H:%M:%S") if execution.started_at else "未知"
        end_time_str = execution.finished_at.strftime("%Y-%m-%d %H:%M:%S") if execution.finished_at else "未知"

        logger.info(f"正在向飞书发送执行结果(ID={execution.id})...")

        result = send_test_report_sync(
            webhook_url=feishu_webhook,
            plan_name=plan.name if plan else f"测试计划 #{execution.test_plan_id}",
            execution_id=execution.id,
            total_cases=execution.total_cases,
            passed_cases=execution.passed_cases,
            failed_cases=execution.failed_cases,
            skipped_cases=execution.skipped_cases,
            total_devices=execution.total_devices,
            skipped_devices=execution.skipped_devices,
            report_url=report_url,
            start_time=start_time_str,
            end_time=end_time_str,
            triggered_by=execution.created_by,
        )
        logger.info(f"飞书通知发送调用结束，结果: {result}")
        if not result:
            raise FeishuNotifyError("飞书接口返回发送失败，请检查 Webhook 地址是否有效")
        return True

    def _send_feishu_notification(self, plan: TestPlan, execution: TestPlanExecution):
        """执行结束时自动发送飞书通知。

        通知失败不得影响执行状态收敛，因此这里吞掉全部异常只记日志。
        """
        try:
            self.send_feishu_report(plan, execution)
        except FeishuNotifyError as e:
            from app.core.logger import get_logger
            get_logger().info(f"跳过飞书通知: {e}")
        except Exception as e:
            from app.core.logger import get_logger
            logger = get_logger()
            logger.error(f"发送飞书通知失败: {e}", exc_info=True)
