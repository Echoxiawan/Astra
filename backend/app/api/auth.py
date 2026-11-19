"""
认证相关 API
"""
from datetime import datetime, timedelta
from fastapi import APIRouter, Depends, HTTPException, status, Request, Query
from sqlalchemy.orm import Session

from app.database import get_db
from app.services.auth_service import get_auth_service
from app.services.operation_log_service import get_operation_log_service
from app.core.security import create_access_token
from app.core.crypto import get_public_key_pem, decrypt_password
from app.core.deps import get_current_user
from app.config import settings
from app.models.user import User, OperationLog, OperationTypeEnum
from app.schemas.auth import (
    LoginRequest, LoginResponse, UserResponse,
    OperationLogResponse, OperationLogListResponse
)
from app.core.logger import get_logger

logger = get_logger()
router = APIRouter()


def get_client_ip(request: Request) -> str:
    """获取客户端IP"""
    forwarded = request.headers.get("X-Forwarded-For")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


@router.get("/public-key")
def get_public_key():
    """
    获取 RSA 公钥
    
    前端使用此公钥加密密码后再发送登录请求
    """
    return {
        "public_key": get_public_key_pem(),
        "algorithm": "RSA-OAEP",
        "hash": "SHA-256"
    }


@router.post("/login", response_model=LoginResponse)
def login(
    login_req: LoginRequest,
    request: Request,
    db: Session = Depends(get_db)
):
    """
    用户登录
    
    密码必须使用 RSA 加密传输，流程：
    1. 先调用 GET /api/auth/public-key 获取公钥
    2. 使用公钥加密密码（RSA-OAEP, SHA-256）
    3. 发送登录请求
    """
    auth_service = get_auth_service()
    
    # 解密密码
    password = decrypt_password(login_req.password)
    if password is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="密码解密失败，请确保密码已正确加密"
        )
    
    # 验证凭证
    if not auth_service.authenticate(login_req.username, password):
        logger.warning(f"登录失败: {login_req.username}")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="用户名或密码错误"
        )
    
    # 查找或创建用户
    user = db.query(User).filter(User.username == login_req.username).first()
    if user is None:
        user = User(username=login_req.username)
        db.add(user)
    
    # 更新登录信息
    user.last_login_at = datetime.now()
    user.last_login_ip = get_client_ip(request)
    db.commit()
    
    # 生成 Token
    expires_delta = timedelta(minutes=settings.JWT_EXPIRE_MINUTES)
    access_token = create_access_token(
        data={"sub": login_req.username},
        expires_delta=expires_delta
    )
    
    # 记录登录日志
    log_service = get_operation_log_service(db)
    log_service.log(
        username=login_req.username,
        operation_type=OperationTypeEnum.login,
        resource_type="auth",
        description="用户登录",
        request_path="/api/auth/login",
        request_method="POST",
        client_ip=get_client_ip(request),
        user_agent=request.headers.get("User-Agent")
    )
    
    logger.info(f"登录成功: {login_req.username}")
    
    return LoginResponse(
        access_token=access_token,
        token_type="bearer",
        username=login_req.username,
        expires_in=settings.JWT_EXPIRE_MINUTES * 60
    )


@router.post("/logout")
def logout(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    用户登出
    
    记录登出日志（Token 由前端清除）
    """
    # 记录登出日志
    log_service = get_operation_log_service(db)
    log_service.log(
        username=current_user.username,
        operation_type=OperationTypeEnum.logout,
        resource_type="auth",
        description="用户登出",
        request_path="/api/auth/logout",
        request_method="POST",
        client_ip=get_client_ip(request),
        user_agent=request.headers.get("User-Agent")
    )
    
    logger.info(f"登出: {current_user.username}")
    
    return {"message": "登出成功"}


@router.get("/me", response_model=UserResponse)
def get_me(current_user: User = Depends(get_current_user)):
    """获取当前登录用户信息"""
    return current_user


@router.get("/logs", response_model=OperationLogListResponse)
def get_operation_logs(
    username: str = Query(None, description="按用户名筛选"),
    resource_type: str = Query(None, description="按资源类型筛选"),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=500),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """获取操作日志列表"""
    query = db.query(OperationLog).order_by(OperationLog.created_at.desc())
    
    if username:
        query = query.filter(OperationLog.username == username)
    if resource_type:
        query = query.filter(OperationLog.resource_type == resource_type)
    
    total = query.count()
    items = query.offset(skip).limit(limit).all()
    
    return OperationLogListResponse(items=items, total=total)
