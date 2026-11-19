from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session
from typing import List, Optional

from app.database import get_db
from app.schemas.module import (
    BusinessModuleCreate,
    BusinessModuleUpdate,
    BusinessModuleResponse,
    BusinessModuleTreeNode,
    BusinessModuleListResponse
)
from app.services.module_service import ModuleService
from app.core.decorators import require_auth, log_operation

router = APIRouter(prefix="/modules", tags=["业务模块"])


@router.post("", response_model=BusinessModuleResponse)
@require_auth
@log_operation("module", "create")
def create_module(
    request: Request,
    data: BusinessModuleCreate,
    db: Session = Depends(get_db)
):
    """创建业务模块"""
    service = ModuleService(db)
    
    if data.code:
        existing = service.get_by_code(data.code, data.app_id)
        if existing:
            raise HTTPException(status_code=400, detail=f"模块编码 {data.code} 已存在")
    
    return service.create(data)


@router.get("/tree", response_model=List[BusinessModuleTreeNode])
@require_auth
def get_module_tree(
    request: Request,
    app_id: int,
    db: Session = Depends(get_db)
):
    """获取模块树结构"""
    service = ModuleService(db)
    return service.get_tree(app_id)


@router.get("", response_model=BusinessModuleListResponse)
@require_auth
def list_modules(
    request: Request,
    app_id: Optional[int] = None,
    parent_id: Optional[int] = None,
    db: Session = Depends(get_db)
):
    """获取模块列表"""
    service = ModuleService(db)
    modules = service.list(app_id, parent_id)
    return BusinessModuleListResponse(total=len(modules), items=modules)


@router.get("/{module_id}", response_model=BusinessModuleResponse)
@require_auth
def get_module(
    request: Request,
    module_id: int,
    db: Session = Depends(get_db)
):
    """获取单个模块"""
    service = ModuleService(db)
    module = service.get(module_id)
    if not module:
        raise HTTPException(status_code=404, detail="模块不存在")
    return module


@router.put("/{module_id}", response_model=BusinessModuleResponse)
@require_auth
@log_operation("module", "update")
def update_module(
    request: Request,
    module_id: int,
    data: BusinessModuleUpdate,
    db: Session = Depends(get_db)
):
    """更新模块"""
    service = ModuleService(db)
    module = service.update(module_id, data)
    if not module:
        raise HTTPException(status_code=404, detail="模块不存在")
    return module


@router.delete("/{module_id}")
@require_auth
@log_operation("module", "delete")
def delete_module(
    request: Request,
    module_id: int,
    db: Session = Depends(get_db)
):
    """删除模块（级联删除子模块）"""
    service = ModuleService(db)
    if not service.delete(module_id):
        raise HTTPException(status_code=404, detail="模块不存在")
    return {"message": "删除成功"}
