"""
草稿用例 API - 提供草稿用例的 CRUD 和批量操作
"""
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session, joinedload
from sqlalchemy import and_
from typing import Optional, List
from datetime import datetime
import uuid

from app.database import get_db
from app.models.draft_case import DraftTestCase, DraftTestStep
from app.models.test_case import TestCase, TestStep
from app.core.decorators import require_auth, log_operation
from app.core.logger import get_logger

logger = get_logger()

router = APIRouter()


# ===== 草稿列表和详情 =====

@router.get("")
@require_auth
def list_draft_cases(
    request: Request,
    session_id: Optional[str] = None,
    app_id: Optional[int] = None,
    is_valid: Optional[bool] = None,
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db)
):
    """获取草稿用例列表"""
    query = db.query(DraftTestCase).options(
        joinedload(DraftTestCase.app),
        joinedload(DraftTestCase.module),
        joinedload(DraftTestCase.steps)
    )
    
    # 过滤未过期的草稿
    query = query.filter(DraftTestCase.expires_at > datetime.now())
    
    if session_id:
        query = query.filter(DraftTestCase.session_id == session_id)
    if app_id:
        query = query.filter(DraftTestCase.app_id == app_id)
    if is_valid is not None:
        query = query.filter(DraftTestCase.is_valid == is_valid)
    
    total = query.count()
    items = query.order_by(DraftTestCase.source_row.asc()).offset(skip).limit(limit).all()
    
    return {
        "items": [_draft_to_dict(item) for item in items],
        "total": total
    }


@router.get("/{draft_id}")
@require_auth
def get_draft_case(
    request: Request,
    draft_id: int,
    db: Session = Depends(get_db)
):
    """获取单个草稿详情"""
    draft = db.query(DraftTestCase).options(
        joinedload(DraftTestCase.app),
        joinedload(DraftTestCase.module),
        joinedload(DraftTestCase.steps)
    ).filter(DraftTestCase.id == draft_id).first()
    
    if not draft:
        raise HTTPException(status_code=404, detail="草稿不存在")
    
    if draft.expires_at and draft.expires_at < datetime.now():
        raise HTTPException(status_code=410, detail="草稿已过期")
    
    return _draft_to_dict(draft)


# ===== 更新和删除 =====

@router.put("/{draft_id}")
@require_auth
def update_draft_case(
    request: Request,
    draft_id: int,
    data: dict,
    db: Session = Depends(get_db)
):
    """更新草稿用例"""
    draft = db.query(DraftTestCase).filter(DraftTestCase.id == draft_id).first()
    if not draft:
        raise HTTPException(status_code=404, detail="草稿不存在")
    
    # 更新基本字段
    updatable_fields = ['title', 'description', 'app_id', 'module_id', 'priority', 'preconditions', 'postconditions', 'tags']
    for field in updatable_fields:
        if field in data:
            setattr(draft, field, data[field])
    
    # 更新步骤
    if 'steps' in data:
        # 删除旧步骤
        db.query(DraftTestStep).filter(DraftTestStep.draft_case_id == draft_id).delete()
        
        # 创建新步骤
        for idx, step_data in enumerate(data['steps']):
            step = DraftTestStep(
                draft_case_id=draft_id,
                step_order=idx + 1,
                action=step_data.get('action', ''),
                expected_result=step_data.get('expected_result'),
                expected_image_url=step_data.get('expected_image_url'),
                test_data=step_data.get('test_data')
            )
            db.add(step)
    
    # 重新校验
    _validate_draft(draft)
    
    db.commit()
    db.refresh(draft)
    
    return _draft_to_dict(draft)


@router.delete("/{draft_id}")
@require_auth
def delete_draft_case(
    request: Request,
    draft_id: int,
    db: Session = Depends(get_db)
):
    """删除草稿用例"""
    draft = db.query(DraftTestCase).filter(DraftTestCase.id == draft_id).first()
    if not draft:
        raise HTTPException(status_code=404, detail="草稿不存在")
    
    db.delete(draft)
    db.commit()
    
    return {"message": "草稿已删除"}


# ===== 批量操作 =====

@router.post("/batch-delete")
@require_auth
def batch_delete_drafts(
    request: Request,
    data: dict,
    db: Session = Depends(get_db)
):
    """批量删除草稿"""
    ids = data.get("ids", [])
    if not ids:
        raise HTTPException(status_code=400, detail="请选择要删除的草稿")

    # 必须走 ORM 删除，依靠 steps 的 delete-orphan 级联清理草稿步骤；
    # 直接 bulk delete 会触发 draft_test_step 外键约束报错。
    drafts = db.query(DraftTestCase).filter(DraftTestCase.id.in_(ids)).all()
    for draft in drafts:
        db.delete(draft)
    db.commit()
    
    return {"message": f"成功删除 {len(drafts)} 个草稿"}


@router.post("/batch-update")
@require_auth
def batch_update_drafts(
    request: Request,
    data: dict,
    db: Session = Depends(get_db)
):
    """批量更新草稿（支持优先级、关联应用、关联模块）"""
    ids = data.get("ids", [])
    if not ids:
        raise HTTPException(status_code=400, detail="请选择要修改的草稿")
    
    update_data = {}
    if data.get("priority"):
        update_data["priority"] = data["priority"]
    if "app_id" in data:
        update_data["app_id"] = data["app_id"]
    if "module_id" in data:
        update_data["module_id"] = data["module_id"]
    
    if not update_data:
        raise HTTPException(status_code=400, detail="请选择要修改的字段")
    
    db.query(DraftTestCase).filter(DraftTestCase.id.in_(ids)).update(update_data, synchronize_session=False)
    db.commit()
    
    return {"message": f"成功修改 {len(ids)} 个草稿"}


# ===== 校验并提交 =====

@router.post("/submit")
@require_auth
@log_operation("test_case", "create")
def submit_drafts(
    request: Request,
    data: dict,
    db: Session = Depends(get_db)
):
    """校验并提交草稿，真正入库为正式用例"""
    session_id = data.get("session_id")
    ids = data.get("ids")
    app_id = data.get("app_id")
    module_id = data.get("module_id")
    
    # 获取要提交的草稿
    query = db.query(DraftTestCase).options(joinedload(DraftTestCase.steps))
    
    if session_id:
        query = query.filter(DraftTestCase.session_id == session_id)
    elif ids:
        query = query.filter(DraftTestCase.id.in_(ids))
    else:
        raise HTTPException(status_code=400, detail="请指定 session_id 或 ids")
    
    drafts = query.all()
    if not drafts:
        raise HTTPException(status_code=400, detail="没有找到要提交的草稿")
    
    # 校验所有草稿
    errors = []
    for draft in drafts:
        _validate_draft(draft)
        if not draft.is_valid:
            errors.append({
                "id": draft.id,
                "title": draft.title or f"第{draft.source_row}行",
                "errors": draft.validation_errors
            })
    
    if errors:
        return {
            "success": False,
            "message": f"有 {len(errors)} 个草稿校验失败",
            "errors": errors
        }
    
    # 获取用户名
    username = getattr(request.state, 'username', None)
    
    # 创建正式用例
    created = []
    for draft in drafts:
        test_case = TestCase(
            title=draft.title,
            description=draft.description,
            app_id=draft.app_id or app_id,
            module_id=draft.module_id or module_id,
            priority=draft.priority or "P2",
            preconditions=draft.preconditions,
            postconditions=draft.postconditions,
            tags=draft.tags or [],
            status="active",  # 默认为激活状态
            created_by=username
        )
        db.add(test_case)
        db.flush()
        
        # 创建步骤
        for step in draft.steps:
            test_step = TestStep(
                test_case_id=test_case.id,
                step_order=step.step_order,
                action=step.action,
                expected_result=step.expected_result,
                expected_image_url=step.expected_image_url,
                test_data=step.test_data
            )
            db.add(test_step)
        
        created.append({"id": test_case.id, "title": test_case.title})
        
        # 删除草稿
        db.delete(draft)
    
    db.commit()
    
    return {
        "success": True,
        "message": f"成功导入 {len(created)} 个测试用例",
        "created": created
    }


# ===== 辅助函数 =====

def _validate_draft(draft: DraftTestCase):
    """校验草稿用例"""
    errors = []
    
    # 必填字段校验
    if not draft.title or not draft.title.strip():
        errors.append("缺少用例标题")
    
    if not draft.steps or len(draft.steps) == 0:
        errors.append("缺少测试步骤")
    else:
        # 校验步骤
        for i, step in enumerate(draft.steps):
            if not step.action or not step.action.strip():
                errors.append(f"步骤 {i+1} 缺少操作描述")
    
    draft.validation_errors = errors if errors else None
    draft.is_valid = len(errors) == 0


def _draft_to_dict(draft: DraftTestCase) -> dict:
    """将草稿模型转换为字典"""
    return {
        "id": draft.id,
        "title": draft.title,
        "description": draft.description,
        "app_id": draft.app_id,
        "app": {"id": draft.app.id, "name": draft.app.name} if draft.app else None,
        "module_id": draft.module_id,
        "module": {"id": draft.module.id, "name": draft.module.name} if draft.module else None,
        "priority": draft.priority,
        "preconditions": draft.preconditions,
        "postconditions": draft.postconditions,
        "tags": draft.tags,
        "session_id": draft.session_id,
        "source_row": draft.source_row,
        "validation_errors": draft.validation_errors,
        "is_valid": draft.is_valid,
        "expires_at": draft.expires_at.isoformat() if draft.expires_at else None,
        "created_at": draft.created_at.isoformat() if draft.created_at else None,
        "updated_at": draft.updated_at.isoformat() if draft.updated_at else None,
        "steps": [
            {
                "id": step.id,
                "step_order": step.step_order,
                "action": step.action,
                "expected_result": step.expected_result,
                "expected_image_url": step.expected_image_url,
                "test_data": step.test_data
            }
            for step in sorted(draft.steps, key=lambda s: s.step_order)
        ]
    }


def create_session_id() -> str:
    """生成导入会话ID"""
    return uuid.uuid4().hex
