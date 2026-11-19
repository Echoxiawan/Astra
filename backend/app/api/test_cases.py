from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile, File, Request
from sqlalchemy.orm import Session, joinedload
from typing import Optional, List

from app.database import get_db
from app.models.test_case import TestCase, TestStep
from app.models.execution import Execution
from app.enums import EXECUTION_STATUS_RUNNING, EXECUTION_ACTIVE_STATUSES
from app.enums import ExecutionModeEnum
from app.schemas.test_case import (
    TestCaseCreate, TestCaseUpdate, TestCaseResponse, TestCaseListResponse,
    AppiumScriptImportRequest,
)
from app.schemas.execution import ScriptExecutionCreate, ExecutionResponse
from app.services.import_service import TestCaseImportService
from app.services.appium_script_service import (
    DEFAULT_SCRIPT_LANGUAGE,
    SUPPORTED_SCRIPT_LANGUAGES,
    get_script_variant,
    list_script_variants,
    merge_appium_scripts,
)
from app.core.decorators import require_auth, log_operation
from app.core.logger import get_logger

logger = get_logger()

router = APIRouter()


@router.post("/{test_case_id}/execute-script", response_model=ExecutionResponse)
@require_auth
@log_operation("test_case", "execute_script")
def execute_test_case_script(
    request: Request,
    test_case_id: int,
    execution_in: ScriptExecutionCreate,
    db: Session = Depends(get_db),
):
    """在选定设备上直接执行该用例已生成的平台脚本。"""
    from app.services.script_execution_service import (
        ScriptExecutionService, ScriptExecutionValidationError,
    )
    from app.models.app import AppVersion
    case = db.query(TestCase).filter(TestCase.id == test_case_id).first()
    if not case:
        raise HTTPException(status_code=404, detail="测试用例不存在")
    if execution_in.test_case_id != test_case_id:
        raise HTTPException(status_code=400, detail="请求中的测试用例ID与URL不一致")
    if execution_in.android_version_id and not db.query(AppVersion.id).filter(
        AppVersion.id == execution_in.android_version_id,
        AppVersion.platform == "android",
    ).first():
        raise HTTPException(status_code=400, detail="Invalid Android version")
    if execution_in.ios_version_id and not db.query(AppVersion.id).filter(
        AppVersion.id == execution_in.ios_version_id,
        AppVersion.platform == "ios",
    ).first():
        raise HTTPException(status_code=400, detail="Invalid iOS version")
    service = ScriptExecutionService(db)
    try:
        devices = service.resolve_and_lock_devices(
            device_ids=execution_in.device_ids, group_ids=execution_in.group_ids,
            tag_ids=execution_in.tag_ids, select_all=execution_in.select_all,
            platform_filter=execution_in.platform_filter,
        )
        execution = service.create_case_execution(
            case, devices, getattr(request.state, "username", None), execution_in
        )
    except ScriptExecutionValidationError as exc:
        db.rollback()
        raise HTTPException(
            status_code=400,
            detail={"message": str(exc), "missing_scripts": exc.missing_scripts},
        )
    try:
        service.dispatch([execution])
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    return execution


@router.get("", response_model=TestCaseListResponse)
@require_auth
def list_test_cases(
    request: Request,
    app_id: Optional[int] = None,
    module_id: Optional[int] = None,
    priority: Optional[str] = None,
    status: Optional[str] = None,
    search: Optional[str] = None,
    tag: Optional[str] = None,
    sort_by: Optional[str] = Query(None, description="排序字段: created_at/updated_at/title/priority"),
    sort_order: str = Query("desc", description="排序方向: asc/desc"),
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db)
):
    """获取测试用例列表"""
    query = db.query(TestCase).options(joinedload(TestCase.module))
    if app_id:
        query = query.filter(TestCase.app_id == app_id)
    if module_id:
        # 筛选所选模块及其所有子模块的用例
        from app.models.module import BusinessModule
        module_ids = _get_module_and_descendants(db, module_id)
        query = query.filter(TestCase.module_id.in_(module_ids))
    if priority:
        query = query.filter(TestCase.priority == priority)
    if status:
        query = query.filter(TestCase.status == status)
    if search:
        query = query.filter(TestCase.title.ilike(f"%{search}%"))
    if tag:
        # JSON 数组包含标签搜索
        query = query.filter(TestCase.tags.contains([tag]))

    sort_columns = {
        "created_at": TestCase.created_at,
        "updated_at": TestCase.updated_at,
        "title": TestCase.title,
        # MySQL Enum 按声明顺序排序，asc 即 P0 -> P4
        "priority": TestCase.priority,
    }
    sort_column = sort_columns.get(sort_by or "")
    if sort_column is not None:
        order_func = sort_column.asc if sort_order.lower() == "asc" else sort_column.desc
        # 排序列相同值较多（如优先级），拼上 id 保证分页稳定
        query = query.order_by(order_func(), TestCase.id.desc())
    
    total = query.count()
    items = query.offset(skip).limit(limit).all()
    return TestCaseListResponse(items=items, total=total)


def _get_module_and_descendants(db: Session, module_id: int) -> List[int]:
    """递归获取模块及其所有子模块的ID列表"""
    from app.models.module import BusinessModule
    result = [module_id]
    children = db.query(BusinessModule.id).filter(BusinessModule.parent_id == module_id).all()
    for (child_id,) in children:
        result.extend(_get_module_and_descendants(db, child_id))
    return result


# ========== 导出功能 ==========

@router.get("/export")
@require_auth
def export_test_cases(
    request: Request,
    app_id: Optional[int] = None,
    module_id: Optional[int] = None,
    priority: Optional[str] = None,
    status: Optional[str] = None,
    db: Session = Depends(get_db)
):
    """导出测试用例为 Excel 文件（流式响应避免超时）"""
    from fastapi.responses import StreamingResponse
    from openpyxl import Workbook
    from openpyxl.styles import Font, Alignment, PatternFill, Border, Side
    import io
    import json
    
    # 优先级翻译映射
    priority_map = {
        "P0": "P0 - 冒烟测试",
        "P1": "P1 - 核心功能",
        "P2": "P2 - 重要功能",
        "P3": "P3 - 边缘场景",
        "P4": "P4 - 可选测试"
    }
    
    # 状态翻译映射
    status_map = {
        "draft": "草稿",
        "active": "激活",
        "skipped": "跳过",
        "deprecated": "废弃",
        "archived": "已归档"
    }
    
    # 构建查询
    query = db.query(TestCase).options(
        joinedload(TestCase.module),
        joinedload(TestCase.steps)
    )
    
    if app_id:
        query = query.filter(TestCase.app_id == app_id)
    if module_id:
        module_ids = _get_module_and_descendants(db, module_id)
        query = query.filter(TestCase.module_id.in_(module_ids))
    if priority:
        query = query.filter(TestCase.priority == priority)
    if status:
        query = query.filter(TestCase.status == status)
    
    test_cases = query.order_by(TestCase.id).all()

    def _load_json_conditions(conditions_text: Optional[str]):
        if not conditions_text:
            return None
        text = conditions_text.strip()
        if not text or not (text.startswith("[") or text.startswith("{")):
            return None
        try:
            return json.loads(text)
        except (json.JSONDecodeError, TypeError):
            return None

    def _to_int(value) -> Optional[int]:
        try:
            return int(value)
        except (TypeError, ValueError):
            return None

    def _collect_ref_case_ids(conditions_text: Optional[str]) -> set:
        conditions = _load_json_conditions(conditions_text)
        if not isinstance(conditions, list):
            return set()
        ref_case_ids = set()
        for item in conditions:
            if not isinstance(item, dict) or item.get("type") != "ref_case":
                continue
            case_id = _to_int(item.get("case_id"))
            if case_id:
                ref_case_ids.add(case_id)
        return ref_case_ids

    pending_ref_case_ids = set()
    for tc in test_cases:
        pending_ref_case_ids.update(_collect_ref_case_ids(tc.preconditions))

    ref_cases = {}
    while pending_ref_case_ids:
        query_ids = pending_ref_case_ids - set(ref_cases.keys())
        pending_ref_case_ids = set()
        if not query_ids:
            break
        ref_case_rows = db.query(TestCase).options(
            joinedload(TestCase.steps)
        ).filter(TestCase.id.in_(query_ids)).all()
        for case in ref_case_rows:
            ref_cases[case.id] = case
            pending_ref_case_ids.update(
                _collect_ref_case_ids(case.preconditions) - set(ref_cases.keys())
            )

    def _format_step_line(line_no: int, action: str, expected_result: Optional[str] = None) -> str:
        line = f"{line_no}. {action or ''}"
        if expected_result:
            line = f"{line}\n   期望结果: {expected_result}"
        return line

    def _append_condition_lines(conditions_text: Optional[str], lines: list, line_no: int, visited_case_ids: set) -> int:
        conditions = _load_json_conditions(conditions_text)
        if not isinstance(conditions, list):
            if conditions_text:
                lines.append(_format_step_line(line_no, conditions_text))
                line_no += 1
            return line_no

        for item in conditions:
            if isinstance(item, dict) and item.get("type") == "ref_case":
                case_id = _to_int(item.get("case_id"))
                if not case_id:
                    lines.append(_format_step_line(line_no, "引用用例无可导出的步骤"))
                    line_no += 1
                    continue

                if case_id in visited_case_ids:
                    lines.append(_format_step_line(line_no, f"引用用例 #{case_id} 存在循环引用，已跳过"))
                    line_no += 1
                    continue

                ref_case = ref_cases.get(case_id)
                if not ref_case:
                    lines.append(_format_step_line(line_no, f"引用用例 #{case_id} 不存在或不可导出"))
                    line_no += 1
                    continue

                next_visited = visited_case_ids | {case_id}
                line_no = _append_condition_lines(ref_case.preconditions, lines, line_no, next_visited)

                ref_steps = sorted(ref_case.steps, key=lambda s: s.step_order) if ref_case.steps else []
                if ref_steps:
                    for step in ref_steps:
                        lines.append(_format_step_line(line_no, step.action or "", step.expected_result))
                        line_no += 1
                elif not ref_case.preconditions:
                    lines.append(_format_step_line(line_no, f"引用用例 #{case_id} 无可导出的步骤"))
                    line_no += 1
                continue

            if isinstance(item, dict):
                action_text = item.get("action") or item.get("content") or item.get("description") or ""
                if action_text:
                    lines.append(_format_step_line(line_no, action_text))
                    line_no += 1
                continue

            if item:
                lines.append(_format_step_line(line_no, str(item)))
                line_no += 1

        return line_no

    def _format_preconditions_for_export(conditions_text: Optional[str]) -> str:
        if not conditions_text:
            return ""

        lines = []
        _append_condition_lines(conditions_text, lines, 1, set())
        return "\n".join(lines)
    
    # 创建 Excel 工作簿
    wb = Workbook()
    ws = wb.active
    ws.title = "测试用例"
    
    # 定义样式
    header_font = Font(bold=True, color="FFFFFF")
    header_fill = PatternFill(start_color="4472C4", end_color="4472C4", fill_type="solid")
    header_alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    cell_alignment = Alignment(vertical="top", wrap_text=True)
    thin_border = Border(
        left=Side(style='thin'),
        right=Side(style='thin'),
        top=Side(style='thin'),
        bottom=Side(style='thin')
    )
    
    # 写入表头（移除步骤序号列，合并操作步骤和期望结果）
    headers = ["ID", "用例标题", "所属模块", "优先级", "状态", "前置条件", "标签", "操作步骤", "期望结果", "创建人", "创建时间"]
    for col, header in enumerate(headers, 1):
        cell = ws.cell(row=1, column=col, value=header)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = header_alignment
        cell.border = thin_border
    
    # 设置列宽
    col_widths = [8, 40, 15, 15, 10, 30, 15, 60, 40, 12, 18]
    for col, width in enumerate(col_widths, 1):
        ws.column_dimensions[ws.cell(row=1, column=col).column_letter].width = width
    
    # 写入数据（一行一个用例）
    row_num = 2
    for tc in test_cases:
        steps = sorted(tc.steps, key=lambda s: s.step_order) if tc.steps else []
        module_name = tc.module.name if tc.module else ""
        tags_str = ", ".join(tc.tags) if tc.tags else ""
        created_at_str = tc.created_at.strftime("%Y-%m-%d %H:%M") if tc.created_at else ""
        
        # 翻译优先级和状态
        priority_str = priority_map.get(tc.priority, tc.priority) if tc.priority else ""
        status_str = status_map.get(tc.status, tc.status) if tc.status else ""
        
        # 解析前置条件：引用用例导出为被引用用例的步骤，而不是用例名
        preconditions_str = _format_preconditions_for_export(tc.preconditions)
        
        # 合并步骤到一个单元格（用 1. 2. 3. 换行显示）
        steps_str = ""
        expected_str = ""
        if steps:
            step_lines = []
            expected_lines = []
            for idx, step in enumerate(steps, 1):
                action = step.action or ""
                expected = step.expected_result or ""
                step_lines.append(f"{idx}. {action}")
                if expected:
                    expected_lines.append(f"{idx}. {expected}")
            steps_str = "\n".join(step_lines)
            expected_str = "\n".join(expected_lines)
        
        # 写入单行数据
        ws.cell(row=row_num, column=1, value=tc.id).alignment = cell_alignment
        ws.cell(row=row_num, column=2, value=tc.title).alignment = cell_alignment
        ws.cell(row=row_num, column=3, value=module_name).alignment = cell_alignment
        ws.cell(row=row_num, column=4, value=priority_str).alignment = cell_alignment
        ws.cell(row=row_num, column=5, value=status_str).alignment = cell_alignment
        ws.cell(row=row_num, column=6, value=preconditions_str).alignment = cell_alignment
        ws.cell(row=row_num, column=7, value=tags_str).alignment = cell_alignment
        ws.cell(row=row_num, column=8, value=steps_str).alignment = cell_alignment
        ws.cell(row=row_num, column=9, value=expected_str).alignment = cell_alignment
        ws.cell(row=row_num, column=10, value=tc.created_by or "").alignment = cell_alignment
        ws.cell(row=row_num, column=11, value=created_at_str).alignment = cell_alignment
        
        row_num += 1
    
    # 将工作簿保存到内存
    output = io.BytesIO()
    wb.save(output)
    output.seek(0)
    
    # 返回流式响应
    filename = f"test_cases_{len(test_cases)}.xlsx"
    return StreamingResponse(
        output,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename={filename}"}
    )


@router.get("/{test_case_id}", response_model=TestCaseResponse)
@require_auth
def get_test_case(
    request: Request,
    test_case_id: int,
    db: Session = Depends(get_db)
):
    """获取测试用例详情"""
    test_case = db.query(TestCase).filter(TestCase.id == test_case_id).first()
    if not test_case:
        raise HTTPException(status_code=404, detail="Test case not found")
    return test_case


@router.get("/{test_case_id}/appium-script/{platform}/download")
@require_auth
def get_appium_script_download(
    request: Request,
    test_case_id: int,
    platform: str,
    language: Optional[str] = Query(None),
    db: Session = Depends(get_db),
):
    """从 OSS 读取指定平台、指定语言的最新脚本，并作为附件返回。"""
    platform = platform.lower()
    if platform not in {"android", "ios"}:
        raise HTTPException(status_code=400, detail="平台仅支持 android 或 ios")
    test_case = db.query(TestCase).filter(TestCase.id == test_case_id).first()
    if not test_case:
        raise HTTPException(status_code=404, detail="测试用例不存在")
    scripts = merge_appium_scripts(
        test_case.appium_scripts,
        getattr(test_case, "imported_appium_scripts", None),
    )
    if language:
        language = language.strip().lower()
        if language not in {*SUPPORTED_SCRIPT_LANGUAGES, DEFAULT_SCRIPT_LANGUAGE}:
            raise HTTPException(status_code=400, detail="不支持的脚本语言")
        script = get_script_variant(scripts, platform, language)
    else:
        variants = list_script_variants(scripts, platform)
        if len(variants) > 1:
            raise HTTPException(status_code=400, detail="该平台存在多个语言脚本，请指定 language")
        script = variants[0] if variants else None
    if not script:
        suffix = f"/{language}" if language else ""
        raise HTTPException(status_code=404, detail=f"当前用例尚无可下载的 {platform}{suffix} Appium 脚本")

    from app.services.oss_service import get_oss_service
    oss = get_oss_service()
    if not oss.is_enabled():
        raise HTTPException(status_code=503, detail="OSS 服务未配置")

    content = oss.get_file(script["key"])
    if content is None:
        logger.error(
            "读取 Appium 脚本失败: test_case_id=%s, platform=%s, key=%s",
            test_case.id,
            platform,
            script["key"],
        )
        raise HTTPException(status_code=502, detail="从 OSS 读取 Appium 脚本失败")

    from fastapi.responses import StreamingResponse
    from io import BytesIO

    script_language = script.get("language") or language or "default"
    filename = f"test_case_{test_case.id}_{platform}_{script_language}_appium.py"
    return StreamingResponse(
        BytesIO(content),
        media_type="text/x-python; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Content-Length": str(len(content)),
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.post("", response_model=TestCaseResponse)
@require_auth
@log_operation("test_case", "create", exclude_fields={"steps"})
def create_test_case(
    request: Request,
    test_case_in: TestCaseCreate,
    db: Session = Depends(get_db)
):
    """创建测试用例"""
    steps_data = test_case_in.steps
    test_case_data = test_case_in.model_dump(exclude={"steps", "created_by"})
    
    # 从请求中获取用户名
    username = getattr(request.state, 'username', None)
    if username:
        test_case_data["created_by"] = username
    
    test_case = TestCase(**test_case_data)
    db.add(test_case)
    db.flush()
    
    for step_data in steps_data:
        step = TestStep(test_case_id=test_case.id, **step_data.model_dump())
        db.add(step)
    
    db.commit()
    db.refresh(test_case)
    return test_case


@router.put("/{test_case_id}", response_model=TestCaseResponse)
@require_auth
@log_operation("test_case", "update", exclude_fields={"steps"})
def update_test_case(
    request: Request,
    test_case_id: int,
    test_case_in: TestCaseUpdate,
    db: Session = Depends(get_db)
):
    """更新测试用例"""
    test_case = db.query(TestCase).filter(TestCase.id == test_case_id).first()
    if not test_case:
        raise HTTPException(status_code=404, detail="Test case not found")
    
    update_data = test_case_in.model_dump(exclude_unset=True, exclude={"steps", "updated_by"})
    fields_changed = any(getattr(test_case, field) != value for field, value in update_data.items())
    steps_changed = False
    if test_case_in.steps is not None:
        current_steps = [
            {
                "step_order": step.step_order,
                "action": step.action,
                "expected_result": step.expected_result,
                "expected_image_url": step.expected_image_url,
                "test_data": step.test_data,
            }
            for step in sorted(test_case.steps, key=lambda item: item.step_order)
        ]
        incoming_steps = [step.model_dump() for step in test_case_in.steps]
        steps_changed = current_steps != incoming_steps
    case_changed = fields_changed or steps_changed

    if case_changed:
        active_script_execution = (
            db.query(Execution.id)
            .filter(
                Execution.test_case_id == test_case_id,
                Execution.execution_mode == ExecutionModeEnum.script.value,
                Execution.status.in_(EXECUTION_ACTIVE_STATUSES),
            )
            .first()
        )
        if active_script_execution:
            raise HTTPException(
                status_code=409,
                detail="该用例存在待执行或运行中的脚本任务，请先取消或等待执行完成",
            )
    
    # 从请求中获取用户名
    username = getattr(request.state, 'username', None)
    if username:
        update_data["updated_by"] = username
    
    for field, value in update_data.items():
        setattr(test_case, field, value)
    
    if test_case_in.steps is not None and steps_changed:
        # 修改步骤前检查是否有运行中的执行：删除步骤行会使 Celery Worker 持有的 ORM 引用失效，
        # 导致正在执行的任务抛出 ObjectDeletedError。
        # pending 状态无需拦截——Worker 尚未加载步骤，修改后它会加载最新版本。
        running_execution = (
            db.query(Execution.id)
            .filter(
                Execution.test_case_id == test_case_id,
                Execution.status == EXECUTION_STATUS_RUNNING,
            )
            .first()
        )
        if running_execution:
            raise HTTPException(
                status_code=409,
                detail="该用例当前有正在运行的执行任务，请等待执行完成后再修改步骤"
            )

        # 获取旧的步骤ID列表
        old_step_ids = [s.id for s in test_case.steps]

        if old_step_ids:
            # 清除步骤操作缓存（DB + Redis）
            from app.services.step_cache_service import get_step_cache_service
            step_cache_service = get_step_cache_service()
            step_cache_service.delete_case_cache(test_case_id)

            # ⚠️ 注意：不再物理删除 ExecutionStepResult。
            # test_step 被删除时，DB 的 ON DELETE SET NULL 会自动将
            # ExecutionStepResult.test_step_id 置为 NULL，历史执行结果通过
            # step_action_snapshot / step_expected_snapshot 快照字段永久保留。

        # 删除旧步骤（DB 的 ON DELETE SET NULL 会自动将相关 ExecutionStepResult.test_step_id 置 NULL）
        db.query(TestStep).filter(TestStep.test_case_id == test_case_id).delete(synchronize_session=False)

        
        # 创建新步骤
        for step_data in test_case_in.steps:
            step = TestStep(test_case_id=test_case.id, **step_data.model_dump())
            db.add(step)

    
    invalidated_script_keys = []
    if case_changed:
        from app.services.script_execution_service import invalidate_case_scripts
        invalidated_script_keys = invalidate_case_scripts(db, test_case)

    db.commit()
    db.refresh(test_case)
    if invalidated_script_keys:
        from app.services.script_execution_service import delete_invalidated_script_files
        delete_invalidated_script_files(invalidated_script_keys)
    return test_case


@router.delete("/{test_case_id}")
@require_auth
@log_operation("test_case", "delete")
def delete_test_case(
    request: Request,
    test_case_id: int,
    db: Session = Depends(get_db)
):
    """删除测试用例"""
    test_case = db.query(TestCase).filter(TestCase.id == test_case_id).first()
    if not test_case:
        raise HTTPException(status_code=404, detail="Test case not found")

    active_execution = (
        db.query(Execution.id)
        .filter(
            Execution.test_case_id == test_case_id,
            Execution.status.in_(EXECUTION_ACTIVE_STATUSES),
        )
        .first()
    )
    if active_execution:
        raise HTTPException(
            status_code=409,
            detail="该用例当前有正在运行的执行任务，请等待执行完成后再删除"
        )

    # 清除对应的步骤操作缓存（DB + Redis）
    from app.services.step_cache_service import get_step_cache_service
    step_cache_service = get_step_cache_service()
    step_cache_service.delete_case_cache(test_case_id)

    db.delete(test_case)
    db.commit()
    return {"message": "Test case deleted"}


@router.post("/batch-update")
@require_auth
@log_operation("test_case", "batch_update")
def batch_update_test_cases(
    request: Request,
    data: dict,
    db: Session = Depends(get_db)
):
    """批量更新测试用例"""
    ids = data.get("ids", [])
    if not ids:
        raise HTTPException(status_code=400, detail="请选择要修改的用例")
    
    update_data = {}
    if data.get("priority"):
        update_data["priority"] = data["priority"]
    if data.get("status"):
        update_data["status"] = data["status"]
    if data.get("module_id"):
        update_data["module_id"] = data["module_id"]
    if data.get("app_id"):
        update_data["app_id"] = data["app_id"]
    
    if not update_data:
        raise HTTPException(status_code=400, detail="请选择要修改的字段")
    
    # 获取用户名
    username = getattr(request.state, 'username', None)
    if username:
        update_data["updated_by"] = username
    
    cases = db.query(TestCase).filter(TestCase.id.in_(ids)).all()
    changed_cases = [
        case for case in cases
        if any(getattr(case, field) != value for field, value in update_data.items() if field != "updated_by")
    ]
    changed_ids = [case.id for case in changed_cases]
    if changed_ids:
        active_script_case = (
            db.query(Execution.test_case_id)
            .filter(
                Execution.test_case_id.in_(changed_ids),
                Execution.execution_mode == ExecutionModeEnum.script.value,
                Execution.status.in_(EXECUTION_ACTIVE_STATUSES),
            )
            .first()
        )
        if active_script_case:
            raise HTTPException(status_code=409, detail=f"用例 {active_script_case[0]} 存在待执行或运行中的脚本任务")

    invalidated_script_keys = []
    if changed_cases:
        from app.services.script_execution_service import invalidate_case_scripts
        for case in changed_cases:
            invalidated_script_keys.extend(invalidate_case_scripts(db, case))
            for field, value in update_data.items():
                setattr(case, field, value)
    db.commit()
    if invalidated_script_keys:
        from app.services.script_execution_service import delete_invalidated_script_files
        delete_invalidated_script_files(invalidated_script_keys)
    
    return {"message": f"成功修改 {len(ids)} 个用例"}


@router.post("/batch-delete")
@require_auth
@log_operation("test_case", "batch_delete")
def batch_delete_test_cases(
    request: Request,
    data: dict,
    db: Session = Depends(get_db)
):
    """批量删除测试用例"""
    ids = data.get("ids", [])
    if not ids:
        raise HTTPException(status_code=400, detail="请选择要删除的用例")

    active_ids = (
        db.query(Execution.test_case_id)
        .filter(
            Execution.test_case_id.in_(ids),
            Execution.status.in_(EXECUTION_ACTIVE_STATUSES),
        )
        .distinct()
        .all()
    )
    if active_ids:
        running_ids = [r[0] for r in active_ids]
        raise HTTPException(
            status_code=409,
            detail=f"以下用例有正在运行的执行任务，请等待完成后再删除: {running_ids}"
        )

    # 清除步骤缓存
    from app.services.step_cache_service import get_step_cache_service
    step_cache_service = get_step_cache_service()
    for case_id in ids:
        step_cache_service.delete_case_cache(case_id)

    db.query(TestCase).filter(TestCase.id.in_(ids)).delete(synchronize_session=False)
    db.commit()
    
    return {"message": f"成功删除 {len(ids)} 个用例"}


# ========== 导入功能 ==========

@router.post("/import/preview")
@require_auth
async def import_preview(
    request: Request,
    file: UploadFile = File(...),
    use_ai: bool = Query(True, description="是否使用 AI 解析测试用例（默认开启）"),
    app_id: Optional[int] = Query(None, description="预设的应用ID"),
    module_id: Optional[int] = Query(None, description="预设的模块ID"),
    db: Session = Depends(get_db)
):
    """上传并解析测试用例文件，自动创建草稿用例
    
    解析结果会自动保存到草稿表，返回 session_id 用于访问草稿管理页面
    """
    import uuid
    from app.models.draft_case import DraftTestCase, DraftTestStep

    # 录制 CSV 走「导入录制用例」入口：只解析不落库，草稿在前端编辑，提交时一次性入库
    if (file.filename or "").lower().endswith(".csv"):
        raise HTTPException(
            status_code=400,
            detail="录制 CSV 请使用「导入录制用例」入口（解析后在前端草稿页编辑，提交才入库）",
        )
    
    ai_service = None
    if use_ai:
        try:
            from app.services.ai_service import AIService
            ai_service = AIService()
        except Exception as e:
            # AI 服务初始化失败不阻塞导入，记录日志后继续
            logger.warning(f"AI 服务初始化失败，将使用普通导入: {e}")
    
    import_service = TestCaseImportService(ai_service=ai_service)
    
    try:
        result = await import_service.parse_file(file)
        parsed_cases = result.get("test_cases", [])
        
        if not parsed_cases:
            raise HTTPException(status_code=400, detail="解析结果为空，未找到有效的测试用例")
        
        # 生成导入会话 ID
        session_id = uuid.uuid4().hex
        
        # 获取用户名
        username = getattr(request.state, 'username', None)
        
        # 创建草稿用例
        created_drafts = []
        for idx, tc_data in enumerate(parsed_cases, start=1):
            # 创建草稿用例
            draft = DraftTestCase(
                title=tc_data.get("title") or tc_data.get("name"),
                description=tc_data.get("description"),
                app_id=app_id,
                module_id=module_id,
                priority=tc_data.get("priority", "P2"),
                preconditions=tc_data.get("preconditions"),
                postconditions=tc_data.get("postconditions"),
                tags=tc_data.get("tags", []),
                session_id=session_id,
                source_row=idx,
                expires_at=DraftTestCase.generate_expiry_time(),
                created_by=username
            )
            
            # 校验草稿
            validation_errors = []
            if not draft.title or not draft.title.strip():
                validation_errors.append("缺少用例标题")
            
            steps = tc_data.get("steps", [])
            if not steps:
                validation_errors.append("缺少测试步骤")
            
            draft.validation_errors = validation_errors if validation_errors else None
            draft.is_valid = len(validation_errors) == 0
            
            db.add(draft)
            db.flush()
            
            # 创建草稿步骤
            for step_idx, step_data in enumerate(steps):
                action = step_data.get("action") or step_data.get("nl_instruction", "")
                if not action or not action.strip():
                    # 步骤没有操作描述，标记为无效
                    if draft.is_valid:
                        draft.is_valid = False
                        if draft.validation_errors is None:
                            draft.validation_errors = []
                        draft.validation_errors.append(f"步骤 {step_idx + 1} 缺少操作描述")
                
                step = DraftTestStep(
                    draft_case_id=draft.id,
                    step_order=step_idx + 1,
                    action=action,
                    expected_result=step_data.get("expected_result"),
                    expected_image_url=step_data.get("expected_image_url"),
                    test_data=step_data.get("test_data")
                )
                db.add(step)
            
            created_drafts.append({
                "id": draft.id,
                "title": draft.title,
                "is_valid": draft.is_valid,
                "validation_errors": draft.validation_errors
            })
        
        db.commit()
        
        return {
            "success": True,
            "session_id": session_id,
            "filename": result.get("filename"),
            "total": len(created_drafts),
            "valid_count": sum(1 for d in created_drafts if d["is_valid"]),
            "invalid_count": sum(1 for d in created_drafts if not d["is_valid"]),
            "drafts": created_drafts
        }
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error(f"导入失败: {e}")
        raise HTTPException(status_code=500, detail=f"导入失败: {str(e)}")


@router.post("/import/parse")
@require_auth
async def parse_recorded_cases(
    request: Request,
    file: UploadFile = File(...),
):
    """解析「应用操作录制」导出的 CSV，仅为前端提供草稿数据，不写入数据库。"""
    if not (file.filename or "").lower().endswith(".csv"):
        raise HTTPException(status_code=400, detail="录制用例仅支持 .csv 文件")

    # 录制指令已包含精确元素名，固定不走 AI 改写
    import_service = TestCaseImportService(ai_service=None)
    try:
        result = await import_service.parse_file(file)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    parsed_cases = result.get("test_cases") or []
    if not parsed_cases:
        raise HTTPException(status_code=400, detail="解析结果为空，未找到有效的测试用例")

    return {
        "filename": result.get("filename"),
        "total": len(parsed_cases),
        "test_cases": parsed_cases,
    }


@router.post("/import/submit")
@require_auth
@log_operation("test_case", "create", exclude_fields={"test_cases"})
def submit_recorded_cases(
    request: Request,
    test_cases: List[dict],
    db: Session = Depends(get_db)
):
    """提交前端编辑完成的录制用例草稿，校验通过后一次性入库为正式用例。"""
    if not test_cases:
        raise HTTPException(status_code=400, detail="没有可提交的测试用例")

    # 必填规则与手工编写用例一致：标题、至少一个步骤、每个步骤有操作描述
    errors = []
    for idx, tc_data in enumerate(test_cases, start=1):
        title = (tc_data.get("title") or "").strip()
        label = title or f"第{idx}条"
        steps = tc_data.get("steps") or []
        if not title:
            errors.append(f"{label}：缺少用例标题")
        if not steps:
            errors.append(f"{label}：缺少测试步骤")
            continue
        for step_idx, step_data in enumerate(steps, start=1):
            if not (step_data.get("action") or "").strip():
                errors.append(f"{label}：步骤 {step_idx} 缺少操作描述")

    if errors:
        raise HTTPException(
            status_code=400,
            detail={"message": f"有 {len(errors)} 处校验未通过", "errors": errors[:20]},
        )

    username = getattr(request.state, 'username', None)
    created = []

    for tc_data in test_cases:
        priority = tc_data.get("priority") or "P2"
        if priority not in ("P0", "P1", "P2", "P3", "P4"):
            priority = "P2"

        test_case = TestCase(
            title=tc_data["title"].strip(),
            description=tc_data.get("description"),
            app_id=tc_data.get("app_id"),
            module_id=tc_data.get("module_id"),
            priority=priority,
            preconditions=tc_data.get("preconditions"),
            postconditions=tc_data.get("postconditions"),
            tags=tc_data.get("tags") or [],
            status="active",
            created_by=username,
        )
        db.add(test_case)
        db.flush()

        for step_order, step_data in enumerate(tc_data.get("steps") or [], start=1):
            db.add(TestStep(
                test_case_id=test_case.id,
                step_order=step_order,
                action=(step_data.get("action") or "").strip(),
                expected_result=step_data.get("expected_result"),
                expected_image_url=step_data.get("expected_image_url"),
                test_data=step_data.get("test_data"),
            ))

        created.append({"id": test_case.id, "title": test_case.title})

    db.commit()

    return {
        "success": True,
        "message": f"成功导入 {len(created)} 个测试用例",
        "created": created,
    }


@router.post("/import/confirm")
@require_auth
@log_operation("test_case", "create")
def import_confirm(
    request: Request,
    test_cases: List[dict],
    app_id: Optional[int] = None,
    module_id: Optional[int] = None,
    db: Session = Depends(get_db)
):
    """确认导入解析后的测试用例"""
    created = []
    username = getattr(request.state, 'username', None)
    
    for tc_data in test_cases:
        test_case = TestCase(
            title=tc_data.get("title") or tc_data.get("name", "导入的测试用例"),
            code=tc_data.get("code"),
            description=tc_data.get("description"),
            app_id=app_id,
            module_id=module_id,
            priority=tc_data.get("priority", "P2"),
            preconditions=tc_data.get("preconditions"),
            postconditions=tc_data.get("postconditions"),
            tags=tc_data.get("tags", []),
            status="active",
            created_by=username
        )
        db.add(test_case)
        db.flush()
        
        steps = tc_data.get("steps", [])
        for idx, step_data in enumerate(steps):
            step = TestStep(
                test_case_id=test_case.id,
                step_order=idx + 1,
                action=step_data.get("action") or step_data.get("nl_instruction", ""),
                expected_result=step_data.get("expected_result"),
                test_data=step_data.get("test_data")
            )
            db.add(step)
        
        created.append({"id": test_case.id, "title": test_case.title})
    
    db.commit()
    
    return {
        "message": f"成功导入 {len(created)} 个测试用例",
        "created": created
    }


@router.post("/{test_case_id}/appium-script/import")
@require_auth
@log_operation("test_case", "update")
def import_test_case_script(
    request: Request,
    test_case_id: int,
    payload: AppiumScriptImportRequest,
    db: Session = Depends(get_db),
):
    """导入已完成 PLAN→CASE 转换的外部脚本，同一 platform:language 覆盖旧导入。"""
    from app.services.appium_script_service import (
        AppiumScriptService, ScriptImportError,
    )

    test_case = db.query(TestCase).filter(TestCase.id == test_case_id).first()
    if not test_case:
        raise HTTPException(status_code=404, detail="测试用例不存在")

    service = AppiumScriptService(db)
    try:
        script = service.import_case_script(
            test_case,
            platform=payload.platform,
            language=payload.language,
            case_data=payload.case,
            filename=payload.filename,
            username=getattr(request.state, "username", None),
        )
    except ScriptImportError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    return {
        "success": True,
        "message": "脚本导入成功",
        "script": script,
    }


@router.post("/upload-image")
@require_auth
async def upload_expected_image(
    request: Request,
    file: UploadFile = File(...)
):
    """上传期望结果图片到OSS"""
    from app.services.oss_service import get_oss_service
    
    oss_service = get_oss_service()
    if not oss_service.is_enabled():
        raise HTTPException(status_code=503, detail="OSS服务未配置，无法上传图片")
    
    if not file.content_type or not file.content_type.startswith("image/"):
        raise HTTPException(status_code=400, detail="只支持上传图片文件")
    
    content = await file.read()
    if len(content) > 5 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="图片大小不能超过5MB")
    
    import uuid
    from datetime import datetime
    
    ext = file.filename.split('.')[-1] if '.' in file.filename else 'png'
    base_path = oss_service.base_path.strip('/')
    parts = [base_path, "expected", datetime.now().strftime('%Y%m%d'), f"{uuid.uuid4().hex[:8]}.{ext}"]
    object_key = "/".join([p for p in parts if p])
    
    url = oss_service.upload_file(content, object_key, file.content_type)
    
    return {"url": url, "filename": file.filename}


@router.get("/import/formats")
def get_supported_formats():
    """获取支持的导入文件格式（无需登录）"""
    return {
        "formats": [
            {"ext": ".xlsx", "name": "Excel (xlsx)", "description": "Excel 2007+ 工作簿"},
            {"ext": ".xls", "name": "Excel (xls)", "description": "Excel 97-2003 工作簿"},
            {"ext": ".csv", "name": "CSV 录制用例", "description": "应用操作录制导出的 CSV（用例标题/序号/操作步骤/断言）"}
        ],
        "tips": [
            "Excel: 请按模板格式填写用例数据",
            "CSV: 支持「应用操作录制」导出的表格格式，按录制指令原样解析，不做 AI 改写",
            "必填列：用例标题、操作步骤",
            "可选列：所属模块、优先级、前置条件、标签、期望结果",
            "解析后请关联业务模块并补充前后置用例，必填规则与手工编写用例一致",
            "开启 AI 解析可将传统用例自动转换为可执行的自然语言步骤（CSV 录制用例除外）"
        ]
    }


@router.get("/import/template")
def download_import_template():
    """下载测试用例导入模板"""
    from fastapi.responses import StreamingResponse
    import io
    
    try:
        import openpyxl
        from openpyxl.styles import Font, Alignment, PatternFill, Border, Side
    except ImportError:
        raise HTTPException(status_code=500, detail="服务器未安装 openpyxl 库")
    
    # 创建工作簿
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "测试用例"
    
    # 表头样式
    header_font = Font(bold=True, color="FFFFFF")
    header_fill = PatternFill(start_color="4472C4", end_color="4472C4", fill_type="solid")
    header_alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    cell_alignment = Alignment(vertical="top", wrap_text=True)
    thin_border = Border(
        left=Side(style='thin'),
        right=Side(style='thin'),
        top=Side(style='thin'),
        bottom=Side(style='thin')
    )
    
    # 表头 - 与导出格式一致（一行一用例）
    headers = ["用例标题", "所属模块", "优先级", "前置条件", "标签", "操作步骤", "期望结果"]
    for col, header in enumerate(headers, 1):
        cell = ws.cell(row=1, column=col, value=header)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = header_alignment
        cell.border = thin_border
    
    # 列宽设置
    col_widths = [35, 15, 18, 30, 20, 60, 45]
    for col, width in enumerate(col_widths, 1):
        ws.column_dimensions[ws.cell(row=1, column=col).column_letter].width = width
    
    # 示例数据 - 一行一用例，步骤在单元格内换行
    sample_data = [
        # 用例1：登录功能
        [
            "登录功能-账号密码登录",
            "用户中心",
            "P1 - 核心功能",
            "1. APP已安装\n2. 用户已注册",
            "冒烟测试, 核心功能",
            "1. 打开APP，进入登录页面\n2. 在用户名输入框输入手机号\n3. 在密码输入框输入密码\n4. 点击登录按钮",
            "1. 显示登录页面\n2. 手机号正常显示\n3. 密码以掩码形式显示\n4. 登录成功，跳转到首页"
        ],
        # 用例2：搜索功能
        [
            "商品搜索-关键词搜索",
            "搜索模块",
            "P2 - 重要功能",
            "用户已登录",
            "功能测试",
            "1. 在首页点击搜索框\n2. 输入搜索关键词\"手机\"\n3. 点击搜索按钮",
            "1. 弹出搜索页面，显示搜索历史\n2. 输入框显示输入内容\n3. 显示包含\"手机\"的商品列表"
        ],
        # 用例3：购物车
        [
            "添加商品到购物车",
            "购物车模块",
            "P1 - 核心功能",
            "1. 用户已登录\n2. 购物车为空",
            "",
            "1. 在商品列表页选择一个商品\n2. 进入商品详情页\n3. 选择商品规格（颜色、尺寸）\n4. 点击\"加入购物车\"按钮\n5. 进入购物车页面",
            "1. 进入商品详情页\n2. 显示商品信息\n3. 规格选项被选中高亮显示\n4. 弹出添加成功提示，购物车角标+1\n5. 购物车中显示刚添加的商品"
        ],
    ]
    
    for row_idx, row_data in enumerate(sample_data, 2):
        for col_idx, value in enumerate(row_data, 1):
            cell = ws.cell(row=row_idx, column=col_idx, value=value)
            cell.border = thin_border
            cell.alignment = cell_alignment
    
    # 添加说明Sheet
    ws_help = wb.create_sheet("填写说明")
    help_content = [
        ["字段", "说明", "是否必填"],
        ["用例标题", "测试用例的名称，每行一个用例", "必填"],
        ["所属模块", "用例所属的业务模块名称", "可选"],
        ["优先级", "P0-冒烟测试 / P1-核心功能 / P2-重要功能 / P3-边缘场景 / P4-可选测试", "可选（默认P2）"],
        ["前置条件", "执行用例前需要满足的条件，多条用换行或1.2.3.格式", "可选"],
        ["标签", "用例标签，多个用英文逗号分隔", "可选"],
        ["操作步骤", "所有步骤写在同一个单元格，用1.2.3.换行格式", "必填"],
        ["期望结果", "每个步骤对应的期望结果，用1.2.3.换行格式", "可选"],
        ["", "", ""],
        ["【重要说明】", "", ""],
        ["1. 每行对应一个完整的测试用例，不再需要多行表示一个用例", "", ""],
        ["2. 操作步骤和期望结果在单元格内用 1. 2. 3. 换行格式书写", "", ""],
        ["3. 操作步骤用自然语言描述即可，系统通过AI智能解析转换为自动化指令", "", ""],
        ["4. 导入后会进入草稿页面，可以继续编辑和校验", "", ""],
        ["", "", ""],
        ["【CSV 录制格式】", "", ""],
        ["列：用例标题、序号、操作步骤、断言", "同一用例多行步骤重复填写相同用例标题", ""],
        ["序号", "同一用例内从 1 递增，重新从 1 开始视为新用例", "可选"],
        ["断言", "映射为步骤的期望结果", "可选"],
        ["5. CSV 录制用例按录制指令原样解析，不走 AI 改写", "", ""],
        ["6. 解析后进入草稿页面，关联业务模块并补充前后置用例后提交", "", ""],
    ]
    
    for row_idx, row_data in enumerate(help_content, 1):
        for col_idx, value in enumerate(row_data, 1):
            cell = ws_help.cell(row=row_idx, column=col_idx, value=value)
            if row_idx == 1:
                cell.font = header_font
                cell.fill = header_fill
            cell.border = thin_border
            cell.alignment = Alignment(vertical="center", wrap_text=True)
    
    ws_help.column_dimensions['A'].width = 15
    ws_help.column_dimensions['B'].width = 65
    ws_help.column_dimensions['C'].width = 18
    
    # 保存到内存
    output = io.BytesIO()
    wb.save(output)
    output.seek(0)
    
    return StreamingResponse(
        output,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": "attachment; filename=test_case_import_template.xlsx"
        }
    )
