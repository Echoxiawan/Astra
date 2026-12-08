from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session
from typing import Optional
from datetime import datetime

from app.database import get_db
from app.models.test_plan import TestPlan
from app.schemas.test_plan import (
    TestPlanCreate,
    TestPlanUpdate,
    TestPlanResponse,
    TestPlanDetailResponse,
    TestPlanExecutionResponse,
    TestPlanExecuteRequest,
    TestPlanScriptExecuteRequest,
    TestPlanRetryRequest,
    TestPlanRetryResponse,
    TestPlanListResponse,
    TestPlanStatusEnum
)
from app.services.test_plan_service import TestPlanService
from app.services.execution_cancellation_service import ExecutionCancellationService
from app.core.decorators import require_auth, log_operation
from app.core.logger import get_logger
from app.tasks.execution_tasks import execute_test_on_device, prepare_plan_packages
from app.enums import (
    EXECUTION_ACTIVE_STATUSES,
    EXECUTION_STATUS_CANCELLED,
    EXECUTION_STATUS_FAILED,
    EXECUTION_STATUS_PENDING,
    STEP_STATUS_FAILED,
    STEP_STATUS_RUNNING,
    STEP_STATUS_SKIPPED,
    STEP_STATUS_SUCCESS,
    USER_CANCEL_MESSAGE,
    USER_CANCEL_RETRY_MESSAGE,
)

logger = get_logger()

router = APIRouter(prefix="/test-plans", tags=["测试计划"])


def _select_retry_cancel_targets(execution_devices) -> tuple[list, bool]:
    """挑出仍在执行的设备记录，并判断本次取消针对的是重试还是首次执行。

    重试要求计划执行先为 completed，而取消只允许 running，两者不会重叠：
    因此活跃设备全部 rerun_count > 0 时，取消的一定是重试。
    """
    active_devices = [
        exec_device for exec_device in execution_devices
        if exec_device.status in EXECUTION_ACTIVE_STATUSES
    ]
    is_retry_cancel = bool(active_devices) and all(
        int(getattr(exec_device, "rerun_count", 0) or 0) > 0
        for exec_device in active_devices
    )
    return active_devices, is_retry_cancel


def _find_case_suite(plan, test_case_id: Optional[int]):
    """按任务执行时的匹配规则找到用例所属套件。"""
    if not plan or not test_case_id:
        return None

    for suite in plan.test_suites:
        if any(test_case.id == test_case_id for test_case in suite.test_cases):
            return suite

    return None


def _resolve_suite_precondition_state(exec_device, suite, step_results_by_device: dict) -> Optional[dict]:
    """汇总当前用例设备维度的套件前置状态。"""
    if not suite or not suite.precondition_case_id:
        return None

    records = step_results_by_device.get(exec_device.id, [])
    base_state = {
        "case_id": suite.precondition_case_id,
        "case_title": suite.precondition_case.title if suite.precondition_case else f"用例#{suite.precondition_case_id}",
        "state": "pending",
        "result_status": None,
        "error_message": None,
    }

    if not records:
        return base_state

    if all(record.status == STEP_STATUS_SKIPPED for record in records):
        return {
            **base_state,
            "state": "skipped",
            "result_status": STEP_STATUS_SKIPPED.value,
            "error_message": next((record.error_message for record in records if record.error_message), None),
        }

    statuses = [record.status for record in records if record.status != STEP_STATUS_SKIPPED]
    result_status = STEP_STATUS_SUCCESS
    if any(status == STEP_STATUS_FAILED for status in statuses):
        result_status = STEP_STATUS_FAILED
    elif any(status == STEP_STATUS_RUNNING for status in statuses):
        result_status = STEP_STATUS_RUNNING

    return {
        **base_state,
        "state": "executed",
        "result_status": result_status.value,
        "error_message": next((record.error_message for record in records if record.error_message), None),
    }


@router.post("", response_model=TestPlanResponse)
@require_auth
@log_operation("test_plan", "create")
def create_test_plan(
    request: Request,
    data: TestPlanCreate,
    db: Session = Depends(get_db)
):
    """创建测试计划"""
    service = TestPlanService(db)
    username = getattr(request.state, 'username', None)
    plan = service.create(data, username)
    return _to_response(plan)


@router.get("", response_model=TestPlanListResponse)
@require_auth
def list_test_plans(
    request: Request,
    app_id: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db)
):
    """获取测试计划列表"""
    service = TestPlanService(db)

    app_id_int = int(app_id) if app_id and app_id.strip() else None
    status_enum = TestPlanStatusEnum(status) if status and status.strip() else None
    search_str = search.strip() if search else None

    plans, total = service.list(app_id_int, status_enum, skip, limit, search_str)

    # 批量查询正在运行中的执行记录 ID（用于前端取消按鈕）
    from app.models.test_plan import TestPlanExecution, TestPlanStatusEnum as PlanExecStatusEnum
    plan_ids = [p.id for p in plans]
    running_execs = (
        db.query(TestPlanExecution.test_plan_id, TestPlanExecution.id)
        .filter(
            TestPlanExecution.test_plan_id.in_(plan_ids),
            TestPlanExecution.status == PlanExecStatusEnum.running
        )
        .all()
    )
    # 一个计划可能有多条执行记录，取最新的那一条（id 最大）
    running_map = {}
    for plan_id, exec_id in running_execs:
        if plan_id not in running_map or exec_id > running_map[plan_id]:
            running_map[plan_id] = exec_id

    return TestPlanListResponse(
        total=total,
        items=[_to_response(p, running_map.get(p.id)) for p in plans]
    )


# ========== 注意：以下静态路由必须在 /{plan_id} 之前定义 ==========

@router.get("/executions", response_model=dict)
@require_auth
def list_all_plan_executions(
    request: Request,
    test_plan_id: Optional[int] = None,
    status: Optional[str] = None,
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db)
):
    """获取所有测试计划执行记录列表"""
    from app.models.test_plan import TestPlanExecution

    query = db.query(TestPlanExecution)

    if test_plan_id:
        query = query.filter(TestPlanExecution.test_plan_id == test_plan_id)

    if status:
        query = query.filter(TestPlanExecution.status == status)

    total = query.count()
    executions = query.order_by(TestPlanExecution.created_at.desc()).offset(skip).limit(limit).all()

    items = []
    for exec in executions:
        plan = exec.test_plan
        items.append({
            "id": exec.id,
            "test_plan_id": exec.test_plan_id,
            "test_plan_name": plan.name if plan else None,
            "status": exec.status.value if exec.status else None,
            "trigger_type": exec.trigger_type.value if exec.trigger_type else None,
            "execution_mode": exec.execution_mode,
            "total_cases": exec.total_cases,
            "passed_cases": exec.passed_cases,
            "failed_cases": exec.failed_cases,
            "skipped_cases": exec.skipped_cases,
            "total_devices": exec.total_devices,
            "started_at": exec.started_at.isoformat() if exec.started_at else None,
            "finished_at": exec.finished_at.isoformat() if exec.finished_at else None,
            "created_by": exec.created_by,
            "created_at": exec.created_at.isoformat() if exec.created_at else None
        })

    return {"total": total, "items": items}


@router.get("/executions/{execution_id}", response_model=dict)
@require_auth
def get_test_plan_execution(
    request: Request,
    execution_id: int,
    db: Session = Depends(get_db)
):
    """获取测试计划执行记录详情"""
    from app.models.test_plan import TestPlanExecution
    from app.models.execution import Execution, ExecutionDevice, ExecutionStepResult
    from app.models.test_case import TestCase
    from app.models.device import Device

    plan_exec = db.query(TestPlanExecution).filter(
        TestPlanExecution.id == execution_id
    ).first()

    if not plan_exec:
        raise HTTPException(status_code=404, detail="执行记录不存在")

    plan = plan_exec.test_plan

    devices_dict = {}
    cases_data = []
    execution_device_ids = [
        exec_device.id
        for case_exec in plan_exec.case_executions
        for exec_device in case_exec.execution_devices
    ]
    is_script_execution = plan_exec.execution_mode == "script"
    suite_precondition_results = []
    if execution_device_ids and not is_script_execution:
        suite_precondition_results = db.query(ExecutionStepResult).filter(
            ExecutionStepResult.execution_device_id.in_(execution_device_ids),
            ExecutionStepResult.phase == "suite_precondition",
        ).order_by(ExecutionStepResult.step_order).all()

    step_results_by_device = {}
    for step_result in suite_precondition_results:
        step_results_by_device.setdefault(step_result.execution_device_id, []).append(step_result)

    # 构建排序索引：套件在计划中的顺序（sort_order）、用例在套件中的顺序（order）
    # 用于报告页按"套件顺序 → 套件内用例顺序"展示
    from app.models.test_plan import TestPlanExecution as _TPE
    from sqlalchemy import text as _text

    suite_order_map: dict[int, int] = {}   # suite_id -> 在计划中的位置（按 suite_id 自然顺序）

    if plan:
        from app.models.test_plan import test_plan_suites as _tps_table
        suite_order_rows = (
            db.execute(
                _tps_table.select().where(_tps_table.c.test_plan_id == plan.id)
            ).fetchall()
        )
        # 没有 sort_order 列，按 suite_id 自然顺序作为套件排序依据
        sorted_suite_ids = sorted(row.test_suite_id for row in suite_order_rows)
        suite_order_map = {sid: idx for idx, sid in enumerate(sorted_suite_ids)}

    def _sort_key(ce):
        s = _find_case_suite(plan, ce.test_case_id)
        suite_id = s.id if s else None
        s_order = suite_order_map.get(suite_id, 999999) if suite_id else 999999
        return (s_order, suite_id or 999999, ce.id)

    sorted_case_executions = sorted(plan_exec.case_executions, key=_sort_key)

    for case_exec in sorted_case_executions:
        test_case = case_exec.test_case
        suite = _find_case_suite(plan, case_exec.test_case_id)
        case_item = {
            "id": case_exec.id,
            "test_case_id": case_exec.test_case_id,
            "test_case_title": (
                case_exec.test_case_title_snapshot
                or (test_case.title if test_case else f"用例#{case_exec.test_case_id}")
            ),
            "priority": (
                case_exec.test_case_priority_snapshot
                or (test_case.priority.value if test_case and test_case.priority else None)
            ),
            "status": case_exec.status.value if case_exec.status else EXECUTION_STATUS_PENDING,
            "suite_id": suite.id if suite else None,
            "suite_name": suite.name if suite else None,
            "devices": {}
        }

        for exec_device in case_exec.execution_devices:
            device = exec_device.device
            if device:
                device_id = device.id
                if device_id not in devices_dict:
                    devices_dict[device_id] = {
                        "id": device.id,
                        "name": device.name,
                        "platform": device.platform.value if device else None
                    }

                case_item["devices"][device_id] = {
                    "execution_device_id": exec_device.id,
                    "status": exec_device.status.value if exec_device.status else EXECUTION_STATUS_PENDING,
                    "last_error": exec_device.last_error,
                    "started_at": exec_device.started_at.isoformat() if exec_device.started_at else None,
                    "finished_at": exec_device.finished_at.isoformat() if exec_device.finished_at else None,
                    "rerun_count": int(exec_device.rerun_count or 0),
                    "can_retry": (
                        plan_exec.status
                        and plan_exec.status.value == "completed"
                        and exec_device.status
                        and exec_device.status.value == "failed"
                    ),
                    "script_result": {
                        "platform": exec_device.script_result.platform,
                        "script_source_execution_id": exec_device.script_result.script_source_execution_id,
                        "script_format_version": exec_device.script_result.script_format_version,
                        "pytest_exit_code": exec_device.script_result.pytest_exit_code,
                        "output_truncated": exec_device.script_result.output_truncated,
                    } if exec_device.script_result else None,
                    "suite_precondition": None if is_script_execution else (
                        _resolve_suite_precondition_state(
                            exec_device,
                            suite,
                            step_results_by_device,
                        )
                    ),
                }

        case_item["module_name"] = (
            case_exec.test_case_module_snapshot
            or (test_case.module.name if test_case and test_case.module else "Unknown")
        )

        cases_data.append(case_item)

    # 获取APP信息
    from app.models.app import App, AppVersion

    app_name = None
    android_version_name = None
    android_bundle_id = None
    ios_version_name = None
    ios_bundle_id = None
    app_language = None
    app_default_language = None

    # 从第一个用例执行中获取APP信息
    if plan_exec.case_executions and len(plan_exec.case_executions) > 0:
        first_exec = plan_exec.case_executions[0]
        app_language = first_exec.app_language
        app_default_language = first_exec.app_default_language

        # Android版本信息
        if first_exec.android_version_id:
            android_version = db.query(AppVersion).filter(AppVersion.id == first_exec.android_version_id).first()
            if android_version:
                android_version_name = android_version.version_name
                android_bundle_id = android_version.bundle_id
                if not app_name:
                    app = db.query(App).filter(App.id == android_version.app_id).first()
                    if app:
                        app_name = app.name

        # iOS版本信息
        if first_exec.ios_version_id:
            ios_version = db.query(AppVersion).filter(AppVersion.id == first_exec.ios_version_id).first()
            if ios_version:
                ios_version_name = ios_version.version_name
                ios_bundle_id = ios_version.bundle_id
                if not app_name:
                    app = db.query(App).filter(App.id == ios_version.app_id).first()
                    if app:
                        app_name = app.name

    retryable_failed_count = sum(
        1
        for case_item in cases_data
        for device_item in case_item["devices"].values()
        if device_item["status"] == "failed"
    )

    return {
        "id": plan_exec.id,
        "test_plan_id": plan_exec.test_plan_id,
        "test_plan_name": plan.name if plan else None,
        "status": plan_exec.status.value if plan_exec.status else None,
        "trigger_type": plan_exec.trigger_type.value if plan_exec.trigger_type else None,
        "execution_mode": plan_exec.execution_mode,
        "total_cases": plan_exec.total_cases,
        "passed_cases": plan_exec.passed_cases,
        "failed_cases": plan_exec.failed_cases,
        "skipped_cases": plan_exec.skipped_cases,
        "total_devices": plan_exec.total_devices,
        "skipped_devices": plan_exec.skipped_devices,
        "started_at": plan_exec.started_at.isoformat() if plan_exec.started_at else None,
        "finished_at": plan_exec.finished_at.isoformat() if plan_exec.finished_at else None,
        "created_by": plan_exec.created_by,
        "created_at": plan_exec.created_at.isoformat() if plan_exec.created_at else None,
        # APP详情字段（分平台）
        "app_name": app_name,
        "android_version_name": android_version_name,
        "android_bundle_id": android_bundle_id,
        "ios_version_name": ios_version_name,
        "ios_bundle_id": ios_bundle_id,
        "app_language": app_language,
        "app_default_language": app_default_language,
        "retryable_failed_count": retryable_failed_count,
        "can_retry_all": (
            plan_exec.status
            and plan_exec.status.value == "completed"
            and retryable_failed_count > 0
        ),
        "devices": list(devices_dict.values()),
        "cases": cases_data
    }


# ========== 动态路由 /{plan_id} 相关 ==========

@router.get("/{plan_id}", response_model=TestPlanDetailResponse)
@require_auth
def get_test_plan(
    request: Request,
    plan_id: int,
    db: Session = Depends(get_db)
):
    """获取测试计划详情"""
    service = TestPlanService(db)
    plan = service.get(plan_id)
    if not plan:
        raise HTTPException(status_code=404, detail="测试计划不存在")

    return _to_detail_response(plan)


@router.put("/{plan_id}", response_model=TestPlanResponse)
@require_auth
@log_operation("test_plan", "update")
def update_test_plan(
    request: Request,
    plan_id: int,
    data: TestPlanUpdate,
    db: Session = Depends(get_db)
):
    """更新测试计划"""
    service = TestPlanService(db)
    username = getattr(request.state, 'username', None)
    plan = service.update(plan_id, data, updated_by=username)
    if not plan:
        raise HTTPException(status_code=404, detail="测试计划不存在")

    return _to_response(plan)


@router.delete("/{plan_id}")
@require_auth
@log_operation("test_plan", "delete")
def delete_test_plan(
    request: Request,
    plan_id: int,
    db: Session = Depends(get_db)
):
    """删除测试计划"""
    service = TestPlanService(db)

    if not service.delete(plan_id):
        raise HTTPException(status_code=404, detail="测试计划不存在")

    return {"message": "删除成功"}


@router.post("/{plan_id}/refresh-cases", response_model=TestPlanResponse)
@require_auth
@log_operation("test_plan", "update")
def refresh_test_plan_cases(
    request: Request,
    plan_id: int,
    db: Session = Depends(get_db)
):
    """根据筛选条件刷新用例列表"""
    service = TestPlanService(db)
    plan = service.refresh_cases(plan_id)
    if not plan:
        raise HTTPException(status_code=404, detail="测试计划不存在")

    return _to_response(plan)


@router.get("/{plan_id}/script-options")
@require_auth
def get_test_plan_script_options(
    request: Request,
    plan_id: int,
    db: Session = Depends(get_db),
):
    """返回计划全部用例在各平台共同具备的脚本语言。"""
    from app.services.script_execution_service import ScriptExecutionService

    plan_service = TestPlanService(db)
    plan = plan_service.get(plan_id)
    if not plan:
        raise HTTPException(status_code=404, detail="测试计划不存在")
    suite_ids = [suite.id for suite in plan.test_suites or []]
    cases = plan_service._resolve_plan_cases(plan.app_id, suite_ids=suite_ids)
    if not cases and plan.test_cases:
        cases = list(plan.test_cases)

    return ScriptExecutionService.build_plan_script_options(cases)


@router.post("/{plan_id}/execute", response_model=TestPlanExecutionResponse)
@require_auth
@log_operation("test_plan", "execute")
def execute_test_plan(
    request: Request,
    plan_id: int,
    exec_request: TestPlanExecuteRequest,
    db: Session = Depends(get_db)
):
    """执行测试计划"""
    service = TestPlanService(db)
    username = getattr(request.state, 'username', None)

    try:
        plan_execution = service.execute(
            plan_id,
            trigger_type=exec_request.trigger_type,
            created_by=username,
            app_language=exec_request.app_language,
            app_default_language=exec_request.app_default_language,
            # 执行时动态选择的设备
            device_ids=exec_request.device_ids,
            group_ids=exec_request.group_ids,
            tag_ids=exec_request.tag_ids,
            select_all=exec_request.select_all,
            platform_filter=exec_request.platform_filter,
            # 执行时动态选择的APP版本
            android_version_id=exec_request.android_version_id,
            ios_version_id=exec_request.ios_version_id,
            web_version_id=getattr(exec_request, "web_version_id", None),
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    if not plan_execution:
        raise HTTPException(status_code=404, detail="测试计划不存在")

    # 按设备分组任务，实现同设备用例串行执行
    from celery import chain, group
    from collections import defaultdict
    from app.models.execution import Execution, ExecutionDevice
    from app.models.test_plan import TestPlan

    device_tasks = defaultdict(list)
    case_executions = db.query(Execution).filter(
        Execution.plan_execution_id == plan_execution.id
    ).order_by(Execution.id).all()
    for case_exec in case_executions:
        for exec_device in case_exec.execution_devices:
            device_tasks[exec_device.device_id].append(exec_device.id)

    # 为每台设备构建任务签名（同设备多用例串行，设备间并发）
    device_sigs = []
    for device_id, task_ids in device_tasks.items():
        if len(task_ids) == 1:
            device_sigs.append(execute_test_on_device.si(task_ids[0]))
        else:
            device_sigs.append(
                chain(execute_test_on_device.si(tid) for tid in task_ids)
            )

    if device_sigs:
        # 并发执行所有设备
        parallel_exec = group(*device_sigs) if len(device_sigs) > 1 else device_sigs[0]

        # 检查是否配置了安装包版本（执行时版本优先）
        effective_android_version_id = exec_request.android_version_id
        effective_ios_version_id = exec_request.ios_version_id

        if effective_android_version_id is None or effective_ios_version_id is None:
            # 没有全部覆盖，检查计划默认配置
            plan_obj = db.query(TestPlan).filter(TestPlan.id == plan_id).first()
            if plan_obj:
                if effective_android_version_id is None:
                    effective_android_version_id = plan_obj.android_version_id
                if effective_ios_version_id is None:
                    effective_ios_version_id = plan_obj.ios_version_id

        needs_download = effective_android_version_id or effective_ios_version_id

        if needs_download:
            # chain：下载完成 → 并发执行各设备
            workflow = chain(
                prepare_plan_packages.si(plan_id, effective_android_version_id, effective_ios_version_id),
                parallel_exec
            )
        else:
            workflow = parallel_exec

        workflow.apply_async()

    db.commit()
    return plan_execution


@router.post("/{plan_id}/execute-script", response_model=TestPlanExecutionResponse)
@require_auth
@log_operation("test_plan", "execute_script")
def execute_test_plan_script(
    request: Request,
    plan_id: int,
    exec_request: TestPlanScriptExecuteRequest,
    db: Session = Depends(get_db),
):
    """直接执行测试计划中各用例已生成的平台脚本。"""
    from app.enums import ExecutionModeEnum, TriggerTypeEnum
    from app.models.execution import Execution
    from app.models.test_plan import TestPlanExecution, TestPlanStatusEnum, TestPlanTriggerEnum
    from app.services.execution_snapshot_service import build_script_execution_snapshots
    from app.services.script_execution_service import (
        ScriptExecutionService, ScriptExecutionValidationError,
    )

    from app.services.execution_service import ExecutionService

    plan = TestPlanService(db).get(plan_id)
    if not plan:
        raise HTTPException(status_code=404, detail="测试计划不存在")
    suite_ids = [suite.id for suite in plan.test_suites or []]
    plan_service = TestPlanService(db)
    cases = plan_service._resolve_plan_cases(plan.app_id, suite_ids=suite_ids)
    if not cases and plan.test_cases:
        cases = list(plan.test_cases)
    if not cases:
        raise HTTPException(status_code=400, detail="测试计划中没有用例")

    effective_android_version_id = (
        exec_request.android_version_id
        if exec_request.android_version_id is not None
        else plan.android_version_id
    )
    effective_ios_version_id = (
        exec_request.ios_version_id
        if exec_request.ios_version_id is not None
        else plan.ios_version_id
    )
    effective_web_version_id = (
        exec_request.web_version_id
        if getattr(exec_request, "web_version_id", None) is not None
        else getattr(plan, "web_version_id", None)
    )

    script_service = ScriptExecutionService(db)
    try:
        # 必须在锁设备、创建计划执行和用例执行记录之前完成结构校验，
        # 避免迁移遗漏时写入半成品数据后才因 MySQL ENUM 拒绝 skipped。
        script_service.ensure_skipped_status_supported()
        has_runtime_selection = any((
            exec_request.device_ids, exec_request.group_ids, exec_request.tag_ids,
            exec_request.select_all,
        ))
        if has_runtime_selection:
            devices = script_service.resolve_and_lock_devices(
                device_ids=exec_request.device_ids, group_ids=exec_request.group_ids,
                tag_ids=exec_request.tag_ids, select_all=exec_request.select_all,
                platform_filter=exec_request.platform_filter,
            )
        else:
            runtime_devices = plan_service._resolve_runtime_devices(plan=plan)
            devices = ExecutionService(db).lock_available_devices(runtime_devices)
            if len(devices) != len({device.id for device in runtime_devices}):
                raise ScriptExecutionValidationError("部分计划设备离线或繁忙，请刷新后重试")
    except (ValueError, ScriptExecutionValidationError) as exc:
        db.rollback()
        raise HTTPException(
            status_code=400,
            detail={
                "message": str(exc),
                "missing_scripts": getattr(exc, "missing_scripts", []),
            },
        )

    plan_execution = TestPlanExecution(
        test_plan_id=plan.id, status=TestPlanStatusEnum.running,
        trigger_type=TestPlanTriggerEnum(exec_request.trigger_type.value),
        execution_mode=ExecutionModeEnum.script.value,
        total_cases=len(cases), total_devices=len(devices), started_at=datetime.now(),
        created_by=getattr(request.state, "username", None),
    )
    db.add(plan_execution)
    db.flush()
    executions = []
    for case in cases:
        execution = Execution(
            test_case_id=case.id, plan_execution_id=plan_execution.id,
            **build_script_execution_snapshots(case),
            trigger_type=TriggerTypeEnum(exec_request.trigger_type.value),
            execution_mode=ExecutionModeEnum.script.value,
            status=EXECUTION_STATUS_PENDING, created_by=getattr(request.state, "username", None),
            android_version_id=effective_android_version_id,
            ios_version_id=effective_ios_version_id,
            web_version_id=effective_web_version_id,
            app_language=exec_request.app_language,
            app_default_language=exec_request.app_default_language,
        )
        db.add(execution)
        db.flush()
        script_service._create_device_records(
            execution, case, devices, skip_missing=True
        )
        executions.append(execution)
    plan.status = TestPlanStatusEnum.running
    db.commit()
    db.refresh(plan_execution)
    execution_service = ExecutionService(db)
    for execution in executions:
        execution_service.update_execution_status(execution.id)
    db.refresh(plan_execution)
    try:
        script_service.dispatch(executions)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    return plan_execution


@router.post(
    "/executions/{execution_id}/retry",
    response_model=TestPlanRetryResponse,
)
@require_auth
@log_operation("test_plan_execution", "retry")
def retry_plan_execution_failures(
    request: Request,
    execution_id: int,
    retry_request: TestPlanRetryRequest,
    db: Session = Depends(get_db),
):
    """在原设备上覆盖重试测试计划中的失败设备结果。"""
    from app.services.test_plan_retry_service import (
        PlanRetryValidationError,
        TestPlanRetryService,
    )

    try:
        return TestPlanRetryService(db).retry(
            execution_id,
            execution_device_ids=retry_request.execution_device_ids,
            retry_all_failed=retry_request.retry_all_failed,
        )
    except PlanRetryValidationError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc



@router.post("/executions/{execution_id}/cancel")
@require_auth
@log_operation("test_plan_execution", "cancel")
def cancel_plan_execution(
    request: Request,
    execution_id: int,
    db: Session = Depends(get_db)
):
    """取消测试计划执行"""
    from datetime import datetime
    from app.models.test_plan import TestPlanExecution, TestPlanStatusEnum
    from app.models.execution import Execution

    plan_exec = db.query(TestPlanExecution).filter(
        TestPlanExecution.id == execution_id
    ).first()

    if not plan_exec:
        raise HTTPException(status_code=404, detail="执行记录不存在")

    if plan_exec.status != TestPlanStatusEnum.running:
        raise HTTPException(status_code=400, detail="只能取消运行中的执行")

    revoked_tasks = []
    cancellation_service = ExecutionCancellationService(db)

    case_executions = db.query(Execution).filter(
        Execution.plan_execution_id == execution_id
    ).all()

    all_execution_devices = [
        exec_device
        for case_exec in case_executions
        for exec_device in case_exec.execution_devices
    ]

    active_devices, is_retry_cancel = _select_retry_cancel_targets(all_execution_devices)
    affected_execution_ids = {exec_device.execution_id for exec_device in active_devices}

    cancel_result = cancellation_service.cancel_execution_devices(
        all_execution_devices,
        # 取消重试不产出新结果，落回 failed 以沿用上次失败结论：既不污染未参与
        # 重试的设备，也让该结果继续满足"失败才可重试"，可以再次重试。
        final_status=EXECUTION_STATUS_FAILED if is_retry_cancel else EXECUTION_STATUS_CANCELLED,
        message=USER_CANCEL_RETRY_MESSAGE if is_retry_cancel else USER_CANCEL_MESSAGE,
    )
    revoked_tasks.extend(cancel_result["revoked_tasks"])
    cancelled_devices = cancel_result["cancelled_devices"]

    if is_retry_cancel:
        # 取消重试只影响被重试的用例，计划执行回到重试前的 completed，
        # 不得整体标记为已取消。用例状态稍后按设备结果重算。
        plan_exec.status = TestPlanStatusEnum.completed
        # 报告起止时间只反映首次正式执行，取消重试不得改写。正常情况下这里
        # 必有值（重试要求先 completed）；仅为兼容旧版本清空过 finished_at
        # 的在途重试记录才补回。
        if plan_exec.finished_at is None:
            plan_exec.finished_at = datetime.now()
    else:
        for case_exec in case_executions:
            if case_exec.status in (*EXECUTION_ACTIVE_STATUSES, EXECUTION_STATUS_CANCELLED):
                case_exec.status = EXECUTION_STATUS_CANCELLED
                case_exec.finished_at = datetime.now()

        plan_exec.status = TestPlanStatusEnum.cancelled
        plan_exec.finished_at = datetime.now()

    plan = db.query(TestPlan).filter(TestPlan.id == plan_exec.test_plan_id).first()
    if plan:
        plan.status = TestPlanStatusEnum.ready

    db.commit()

    if is_retry_cancel:
        # 按设备结果重算，保留同一用例下未参与重试设备的既有结论。
        from app.services.execution_service import ExecutionService
        execution_service = ExecutionService(db)
        for case_execution_id in sorted(affected_execution_ids):
            try:
                execution_service.update_execution_status(case_execution_id)
            except Exception as e:
                logger.warning(
                    f"取消重试后刷新用例执行状态失败 (execution_id={case_execution_id}): {e}"
                )

    try:
        TestPlanService(db).update_execution_stats(execution_id)
    except Exception as e:
        logger.warning(f"取消后刷新测试计划统计失败 (execution_id={execution_id}): {e}")

    return {
        "message": "重试已取消，保留上次失败结果" if is_retry_cancel else "执行已取消",
        "execution_id": execution_id,
        "revoked_tasks": len(revoked_tasks),
        "cancelled_devices": cancelled_devices,
        "retry_cancelled": is_retry_cancel,
    }


@router.post("/executions/{execution_id}/notify-feishu")
@require_auth
@log_operation("test_plan_execution", "notify_feishu")
def notify_plan_execution_feishu(
    request: Request,
    execution_id: int,
    db: Session = Depends(get_db)
):
    """手动补发测试计划执行结果的飞书通知。

    复用执行结束时自动通知的同一套消息构建逻辑；与自动通知不同，
    这里的失败原因要回显给调用方，而不是只写日志。
    """
    from app.models.test_plan import TestPlanExecution, TestPlanStatusEnum
    from app.services.test_plan_service import FeishuNotifyError

    plan_exec = db.query(TestPlanExecution).filter(
        TestPlanExecution.id == execution_id
    ).first()

    if not plan_exec:
        raise HTTPException(status_code=404, detail="执行记录不存在")

    if plan_exec.status == TestPlanStatusEnum.running:
        raise HTTPException(status_code=400, detail="执行尚未结束，请等待执行完成后再发送")

    try:
        TestPlanService(db).send_feishu_report(plan_exec.test_plan, plan_exec, skip_enabled_check=True)
    except FeishuNotifyError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error(f"手动发送飞书通知失败 (execution_id={execution_id}): {e}", exc_info=True)
        raise HTTPException(status_code=502, detail=f"飞书通知发送失败: {e}")

    return {"message": "飞书通知已发送", "execution_id": execution_id}


@router.delete("/executions/{execution_id}")
@require_auth
@log_operation("test_plan_execution", "delete")
def delete_plan_execution(
    request: Request,
    execution_id: int,
    db: Session = Depends(get_db)
):
    """删除测试计划执行记录（包括所有关联的用例执行记录）"""
    from datetime import datetime
    from app.models.test_plan import TestPlanExecution, TestPlanStatusEnum
    from app.models.execution import Execution, ExecutionDevice, ExecutionStepResult

    plan_exec = db.query(TestPlanExecution).filter(
        TestPlanExecution.id == execution_id
    ).first()

    if not plan_exec:
        raise HTTPException(status_code=404, detail="执行记录不存在")

    # 不允许删除正在运行的执行
    if plan_exec.status == TestPlanStatusEnum.running:
        raise HTTPException(status_code=400, detail="不能删除正在执行的记录，请先取消执行")

    # 统计删除数量
    case_count = 0
    device_count = 0
    step_count = 0

    # 获取所有关联的用例执行
    case_executions = db.query(Execution).filter(
        Execution.plan_execution_id == execution_id
    ).all()

    for case_exec in case_executions:
        # 删除每个设备执行的步骤结果
        for exec_device in case_exec.execution_devices:
            deleted_steps = db.query(ExecutionStepResult).filter(
                ExecutionStepResult.execution_device_id == exec_device.id
            ).delete()
            step_count += deleted_steps
            device_count += 1

        # 删除设备执行记录
        db.query(ExecutionDevice).filter(
            ExecutionDevice.execution_id == case_exec.id
        ).delete()

        case_count += 1

    # 删除用例执行记录
    db.query(Execution).filter(
        Execution.plan_execution_id == execution_id
    ).delete()

    # 删除测试计划执行记录
    db.delete(plan_exec)
    db.commit()

    return {
        "message": "删除成功",
        "deleted": {
            "execution_id": execution_id,
            "case_count": case_count,
            "device_count": device_count,
            "step_count": step_count
        }
    }



def _to_response(plan, current_execution_id: int = None) -> TestPlanResponse:
    """转换为响应模型"""
    return TestPlanResponse(
        id=plan.id,
        name=plan.name,
        description=plan.description,
        app_id=plan.app_id,
        status=plan.status,
        trigger_type=plan.trigger_type,
        filter_criteria=plan.filter_criteria,
        android_version_id=plan.android_version_id,
        ios_version_id=plan.ios_version_id,
        web_version_id=getattr(plan, "web_version_id", None),
        android_version_name=plan.android_version.version_name if plan.android_version else None,
        ios_version_name=plan.ios_version.version_name if plan.ios_version else None,
        web_version_name=plan.web_version.version_name if getattr(plan, "web_version", None) else None,
        schedule_enabled=bool(plan.schedule_enabled),
        feishu_webhook=plan.feishu_webhook,
        retry_count=plan.retry_count,
        timeout_minutes=plan.timeout_minutes,
        schedule_cron=plan.schedule_cron,
        created_by=plan.created_by,
        created_at=plan.created_at,
        updated_at=plan.updated_at,
        suite_count=len(plan.test_suites) if plan.test_suites else 0,
        case_count=len(plan.test_cases) if plan.test_cases else 0,
        device_count=len(plan.devices) if plan.devices else 0,
        current_execution_id=current_execution_id
    )


def _to_detail_response(plan) -> TestPlanDetailResponse:
    """转换为详情响应模型"""
    return TestPlanDetailResponse(
        id=plan.id,
        name=plan.name,
        description=plan.description,
        app_id=plan.app_id,
        status=plan.status,
        trigger_type=plan.trigger_type,
        filter_criteria=plan.filter_criteria,
        android_version_id=plan.android_version_id,
        ios_version_id=plan.ios_version_id,
        web_version_id=getattr(plan, "web_version_id", None),
        schedule_enabled=bool(plan.schedule_enabled),
        feishu_webhook=plan.feishu_webhook,
        retry_count=plan.retry_count,
        timeout_minutes=plan.timeout_minutes,
        schedule_cron=plan.schedule_cron,
        created_by=plan.created_by,
        created_at=plan.created_at,
        updated_at=plan.updated_at,
        suite_count=len(plan.test_suites) if plan.test_suites else 0,
        case_count=len(plan.test_cases) if plan.test_cases else 0,
        device_count=len(plan.devices) if plan.devices else 0,
        device_ids=[d.id for d in plan.devices] if plan.devices else [],
        suite_ids=[s.id for s in plan.test_suites] if plan.test_suites else [],
        case_ids=[c.id for c in plan.test_cases] if plan.test_cases else []
    )
