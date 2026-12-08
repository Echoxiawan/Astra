from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session, joinedload
from typing import Optional, List
from datetime import datetime
import json
import logging

from app.database import get_db
from app.models.device import Device
from app.models.test_case import TestCase, TestStep
from app.models.execution import Execution, ExecutionDevice, ExecutionStepResult
from app.schemas.execution import (
    ExecutionCreate, ExecutionResponse, ExecutionListResponse,
    ExecutionDeviceResponse, ExecutionStepResultResponse
)
from app.services.execution_service import ExecutionService
from app.services.execution_cancellation_service import ExecutionCancellationService
from app.services.appium_script_service import list_script_variants, merge_appium_scripts
from app.core.decorators import require_auth, log_operation
from app.enums import EXECUTION_ACTIVE_STATUSES

router = APIRouter()
logger = logging.getLogger(__name__)


def _planned_steps_from_case(db: Session, case_id: Optional[int], phase: str) -> List[dict]:
    """根据引用用例生成执行详情的预展示步骤骨架。"""
    if not case_id:
        return []

    case = db.query(TestCase).filter(TestCase.id == case_id).first()
    if not case:
        return []

    steps = (
        db.query(TestStep)
        .filter(TestStep.test_case_id == case_id)
        .order_by(TestStep.step_order)
        .all()
    )

    return [
        {
            "id": None,
            "execution_device_id": None,
            "test_step_id": step.id,
            "step_order": step.step_order,
            "status": "pending",
            "error_message": None,
            "from_cache": False,
            "duration_ms": None,
            "main_screenshot_path": None,
            "step_action": step.action,
            "step_expected": step.expected_result,
            "expected_image_url": step.expected_image_url,
            "phase": phase,
            "ref_case_id": case.id,
            "ref_case_title": case.title,
        }
        for step in steps
    ]


def _load_structured_conditions(conditions_text: Optional[str]) -> List[dict]:
    """读取结构化条件配置。"""
    if not conditions_text:
        return []

    try:
        conditions = json.loads(conditions_text)
    except (json.JSONDecodeError, TypeError):
        return []

    if not isinstance(conditions, list):
        return []

    return [condition for condition in conditions if isinstance(condition, dict)]


def _planned_condition_steps(db: Session, conditions_text: Optional[str], phase: str) -> List[dict]:
    """生成用例级前置/后置条件预展示步骤，包含引用用例和直接操作指令。"""
    planned_steps = []
    conditions = _load_structured_conditions(conditions_text)
    if not conditions and conditions_text and conditions_text.strip():
        conditions = [{"type": "action", "action": conditions_text.strip()}]

    for condition_order, condition in enumerate(conditions, start=1):
        condition_type = condition.get("type", "action")

        if condition_type == "ref_case":
            case_id = condition.get("case_id")
            try:
                case_id = int(case_id)
            except (TypeError, ValueError):
                continue
            planned_steps.extend(_planned_steps_from_case(db, case_id, phase))
            continue

        if condition_type == "action":
            action_text = condition.get("action") or condition.get("content") or ""
            if not action_text:
                continue
            planned_steps.append({
                "id": None,
                "execution_device_id": None,
                "test_step_id": None,
                "step_order": condition_order,
                "status": "pending",
                "error_message": None,
                "from_cache": False,
                "duration_ms": None,
                "main_screenshot_path": None,
                "step_action": action_text,
                "step_expected": None,
                "expected_image_url": None,
                "phase": phase,
                "ref_case_id": None,
                "ref_case_title": None,
            })

    return planned_steps


def _find_execution_suite(execution: Execution):
    """按执行任务分发时的规则找到当前用例所属的测试套件。"""
    if not execution.plan_execution or not execution.plan_execution.test_plan:
        return None

    for suite in execution.plan_execution.test_plan.test_suites:
        if any(test_case.id == execution.test_case_id for test_case in suite.test_cases):
            return suite

    return None


def _build_planned_step_groups(db: Session, execution: Execution) -> dict:
    """读取执行时保存的步骤快照；历史详情不再依赖当前测试用例步骤。"""
    if execution.planned_step_groups_snapshot:
        return execution.planned_step_groups_snapshot

    return {
        "suite_precondition": [],
        "case_precondition": [],
        "main": [],
        "postcondition": [],
    }


@router.get("", response_model=ExecutionListResponse)
@require_auth
def list_executions(
    request: Request,
    test_case_id: Optional[int] = None,
    status: Optional[str] = None,
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db)
):
    """获取执行记录列表"""
    # 使用 joinedload 预加载关联数据，避免 N+1 查询
    query = db.query(Execution).options(
        joinedload(Execution.test_case).joinedload(TestCase.module),
        joinedload(Execution.execution_devices).joinedload(ExecutionDevice.device),
        joinedload(Execution.execution_devices).joinedload(ExecutionDevice.script_result),
    )
    if test_case_id:
        query = query.filter(Execution.test_case_id == test_case_id)
    if status:
        query = query.filter(Execution.status == status)
    
    query = query.order_by(Execution.created_at.desc())
    total = db.query(Execution).filter(
        (Execution.test_case_id == test_case_id) if test_case_id else True,
        (Execution.status == status) if status else True
    ).count()
    executions = query.offset(skip).limit(limit).all()
    
    items = []
    for exc in executions:
        # 使用预加载的关系，无需额外查询
        test_case = exc.test_case
        exc_dict = {
            "id": exc.id,
            "test_case_id": exc.test_case_id,
            "plan_execution_id": exc.plan_execution_id,
            "execution_mode": exc.execution_mode,
            "test_case_name": exc.test_case_title_snapshot or (test_case.title if test_case else None),
            "test_case_title_snapshot": exc.test_case_title_snapshot,
            "test_case_module": exc.test_case_module_snapshot or (test_case.module.name if test_case and test_case.module else None),
            "test_case_module_snapshot": exc.test_case_module_snapshot,
            "test_case_priority_snapshot": exc.test_case_priority_snapshot,
            "trigger_type": exc.trigger_type,
            "status": exc.status,
            "created_at": exc.created_at,
            "started_at": exc.started_at,
            "finished_at": exc.finished_at,
            "log_path": exc.log_path,
            "created_by": exc.created_by,
            "execution_devices": []
        }
        
        for ed in exc.execution_devices:
            # 使用预加载的关系，无需额外查询
            device = ed.device
            exc_dict["execution_devices"].append({
                "id": ed.id,
                "execution_id": ed.execution_id,
                "device_id": ed.device_id,
                "device_name": device.name if device else None,
                "device_platform": device.platform.value if device else None,
                "status": ed.status,
                "last_error": ed.last_error,
                "started_at": ed.started_at,
                "finished_at": ed.finished_at,
                "script_result": ed.script_result,
            })
        
        items.append(exc_dict)
    
    return ExecutionListResponse(items=items, total=total)


@router.get("/{execution_id}", response_model=ExecutionResponse)
@require_auth
def get_execution(request: Request, execution_id: int, db: Session = Depends(get_db)):
    """获取执行记录详情"""
    from app.models.app import App, AppVersion
    
    execution = (
        db.query(Execution)
        .options(
            joinedload(Execution.execution_devices).joinedload(ExecutionDevice.device),
            joinedload(Execution.execution_devices).joinedload(ExecutionDevice.script_result),
        )
        .filter(Execution.id == execution_id)
        .first()
    )
    if not execution:
        raise HTTPException(status_code=404, detail="Execution not found")
    
    test_case = db.query(TestCase).filter(TestCase.id == execution.test_case_id).first()
    
    # 获取APP信息（分平台）
    app_name = None
    android_version_name = None
    android_bundle_id = None
    ios_version_name = None
    ios_bundle_id = None
    web_version_name = None
    web_bundle_id = None
    
    # Android版本信息
    if execution.android_version_id:
        android_version = db.query(AppVersion).filter(AppVersion.id == execution.android_version_id).first()
        if android_version:
            android_version_name = android_version.version_name
            android_bundle_id = android_version.bundle_id
            if not app_name:
                app = db.query(App).filter(App.id == android_version.app_id).first()
                if app:
                    app_name = app.name
    
    # iOS版本信息
    if execution.ios_version_id:
        ios_version = db.query(AppVersion).filter(AppVersion.id == execution.ios_version_id).first()
        if ios_version:
            ios_version_name = ios_version.version_name
            ios_bundle_id = ios_version.bundle_id
            if not app_name:
                app = db.query(App).filter(App.id == ios_version.app_id).first()
                if app:
                    app_name = app.name

    # Web站点环境版本信息
    if getattr(execution, "web_version_id", None):
        web_version = db.query(AppVersion).filter(AppVersion.id == execution.web_version_id).first()
        if web_version:
            web_version_name = web_version.version_name
            web_bundle_id = web_version.bundle_id
            if not app_name:
                app = db.query(App).filter(App.id == web_version.app_id).first()
                if app:
                    app_name = app.name
    
    result = {
        "id": execution.id,
        "test_case_id": execution.test_case_id,
        "plan_execution_id": execution.plan_execution_id,
        "execution_mode": execution.execution_mode,
        "test_case_name": execution.test_case_title_snapshot or (test_case.title if test_case else None),
        "test_case_title_snapshot": execution.test_case_title_snapshot,
        "test_case_description_snapshot": (
            execution.test_case_description_snapshot
            if execution.test_case_description_snapshot is not None
            else (test_case.description if test_case else None)
        ),
        "test_case_preconditions": test_case.preconditions if test_case else None,
        "test_case_postconditions": test_case.postconditions if test_case else None,
        "test_case_module": execution.test_case_module_snapshot or (test_case.module.name if test_case and test_case.module else None),
        "test_case_module_snapshot": execution.test_case_module_snapshot,
        "test_case_priority_snapshot": execution.test_case_priority_snapshot,
        "trigger_type": execution.trigger_type,
        "status": execution.status,
        "created_at": execution.created_at,
        "started_at": execution.started_at,
        "finished_at": execution.finished_at,
        "log_path": execution.log_path,
        "created_by": execution.created_by,
        # APP详情字段（分平台）
        "app_name": app_name,
        "android_version_name": android_version_name,
        "android_bundle_id": android_bundle_id,
        "ios_version_name": ios_version_name,
        "ios_bundle_id": ios_bundle_id,
        "web_version_name": web_version_name,
        "web_bundle_id": web_bundle_id,
        "app_language": execution.app_language,
        "app_default_language": execution.app_default_language,
        "appium_scripts": {
            item["variant_key"]: item
            for item in list_script_variants(
                merge_appium_scripts(
                    test_case.appium_scripts,
                    getattr(test_case, "imported_appium_scripts", None),
                )
            )
        } if test_case else None,
        "planned_step_groups": _build_planned_step_groups(db, execution),
        "execution_devices": []
    }
    
    for ed in execution.execution_devices:
        device = db.query(Device).filter(Device.id == ed.device_id).first()
        result["execution_devices"].append({
            "id": ed.id,
            "execution_id": ed.execution_id,
            "device_id": ed.device_id,
            "device_name": device.name if device else None,
            "device_platform": device.platform.value if device else None,
            "status": ed.status,
            "last_error": ed.last_error,
            "started_at": ed.started_at,
            "finished_at": ed.finished_at,
            "script_result": ed.script_result,
        })
    
    return result


@router.post("", response_model=ExecutionResponse)
@require_auth
@log_operation("execution", "create")
def create_execution(
    request: Request,
    execution_in: ExecutionCreate,
    db: Session = Depends(get_db)
):
    """创建执行任务"""
    from app.services.execution_service import ExecutionService
    from app.models.app import AppVersion
    
    if execution_in.android_version_id:
        android_version = db.query(AppVersion).filter(
            AppVersion.id == execution_in.android_version_id,
            AppVersion.platform == "android"
        ).first()
        if not android_version:
            raise HTTPException(status_code=400, detail="Invalid Android version")
    
    if execution_in.ios_version_id:
        ios_version = db.query(AppVersion).filter(
            AppVersion.id == execution_in.ios_version_id,
            AppVersion.platform == "ios"
        ).first()
        if not ios_version:
            raise HTTPException(status_code=400, detail="Invalid iOS version")

    if getattr(execution_in, "web_version_id", None):
        web_version = db.query(AppVersion).filter(
            AppVersion.id == execution_in.web_version_id,
            AppVersion.platform == "web"
        ).first()
        if not web_version:
            raise HTTPException(status_code=400, detail="Invalid Web version")
    
    execution_service = ExecutionService(db)
    execution = execution_service.create_execution(execution_in)
    
    return execution


@router.get("/{execution_id}/devices/{execution_device_id}/steps", response_model=List[ExecutionStepResultResponse])
@require_auth
def get_execution_device_steps(
    request: Request,
    execution_id: int,
    execution_device_id: int,
    db: Session = Depends(get_db)
):
    """获取执行步骤结果"""
    execution_device = db.query(ExecutionDevice).filter(
        ExecutionDevice.id == execution_device_id,
        ExecutionDevice.execution_id == execution_id
    ).first()
    
    if not execution_device:
        raise HTTPException(status_code=404, detail="Execution device not found")
    
    # 按 phase 分组排序：套件前置 → 用例前置 → 主体步骤 → 后置条件
    # 旧数据 phase='main' DB 默认值，排在第3组，与升级前展示一致
    from sqlalchemy import case as sa_case
    phase_order = sa_case(
        {
            'suite_precondition': 1,
            'case_precondition': 2,
            'main': 3,
            'postcondition': 4,
        },
        value=ExecutionStepResult.phase,
        else_=3
    )

    results = (
        db.query(ExecutionStepResult)
        .options(joinedload(ExecutionStepResult.test_step))  # 兼容旧数据：快照为空时降级读关联步骤
        .filter(ExecutionStepResult.execution_device_id == execution_device_id)
        .order_by(phase_order, ExecutionStepResult.step_order)
        .all()
    )
    
    # 手动序列化：优先从快照字段读取步骤内容，包含 phase/ref_case 新字段
    return [ExecutionStepResultResponse.from_orm_with_snapshot(r) for r in results]



@router.post("/{execution_id}/cancel")
@require_auth
@log_operation("execution", "update")
def cancel_execution(request: Request, execution_id: int, db: Session = Depends(get_db)):
    """取消执行"""
    execution = db.query(Execution).filter(Execution.id == execution_id).first()
    if not execution:
        raise HTTPException(status_code=404, detail="Execution not found")
    
    if execution.status not in EXECUTION_ACTIVE_STATUSES:
        raise HTTPException(status_code=400, detail="Execution cannot be cancelled")
    
    cancel_result = ExecutionCancellationService(db).cancel_execution_devices(execution.execution_devices)
    db.commit()

    # 触发 Execution 级状态聚合（所有设备已 cancelled → execution.status = cancelled）
    try:
        from app.services.execution_service import ExecutionService
        ExecutionService(db).update_execution_status(execution_id)
    except Exception as e:
        logger.warning(f"更新执行状态失败: {e}")

    return {
        "message": "Execution cancelled",
        "revoked_tasks": cancel_result["revoked_tasks"]
    }


@router.delete("/{execution_id}")
@require_auth
@log_operation("execution", "delete")
def delete_execution(request: Request, execution_id: int, db: Session = Depends(get_db)):
    """删除执行记录（包括关联的设备执行记录和步骤结果）"""
    execution = db.query(Execution).filter(Execution.id == execution_id).first()
    if not execution:
        raise HTTPException(status_code=404, detail="执行记录不存在")
    
    # 不允许删除正在运行的执行
    if execution.status in EXECUTION_ACTIVE_STATUSES:
        raise HTTPException(status_code=400, detail="不能删除正在执行的记录，请先取消执行")
    
    # 统计删除数量
    step_count = 0
    device_count = 0
    
    # 级联删除：先删除步骤结果，再删除设备执行记录
    for ed in execution.execution_devices:
        # 删除该设备的所有步骤结果
        deleted_steps = db.query(ExecutionStepResult).filter(
            ExecutionStepResult.execution_device_id == ed.id
        ).delete()
        step_count += deleted_steps
        device_count += 1
    
    # 删除设备执行记录
    db.query(ExecutionDevice).filter(ExecutionDevice.execution_id == execution_id).delete()
    
    # 删除执行主记录
    db.delete(execution)
    db.commit()
    
    return {
        "message": "删除成功",
        "deleted": {
            "execution_id": execution_id,
            "device_count": device_count,
            "step_count": step_count
        }
    }
