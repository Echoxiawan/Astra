from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session
from typing import List, Optional

from app.database import get_db
from app.schemas.report import ExecutionMatrixResponse, ExecutionSummary
from app.services.report_service import ReportService
from app.core.decorators import require_auth

router = APIRouter()


@router.get("/execution/{execution_id}/matrix", response_model=ExecutionMatrixResponse)
@require_auth
def get_execution_matrix(
    request: Request,
    execution_id: int,
    device_ids: Optional[str] = Query(None, description="逗号分隔的设备ID列表，用于过滤"),
    db: Session = Depends(get_db)
):
    """获取执行矩阵报告"""
    device_id_list = None
    if device_ids and device_ids.strip():
        try:
            device_id_list = [int(id.strip()) for id in device_ids.split(',') if id.strip()]
        except ValueError:
            pass
    
    service = ReportService(db)
    try:
        matrix = service.get_execution_matrix(execution_id, device_id_list)
        return matrix
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.get("/execution/{execution_id}/summary", response_model=ExecutionSummary)
@require_auth
def get_execution_summary(
    request: Request,
    execution_id: int,
    device_ids: Optional[str] = Query(None, description="逗号分隔的设备ID列表，用于过滤"),
    db: Session = Depends(get_db)
):
    """获取执行摘要报告"""
    device_id_list = None
    if device_ids and device_ids.strip():
        try:
            device_id_list = [int(id.strip()) for id in device_ids.split(',') if id.strip()]
        except ValueError:
            pass
    
    service = ReportService(db)
    try:
        summary = service.get_execution_summary(execution_id, device_id_list)
        return summary
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
