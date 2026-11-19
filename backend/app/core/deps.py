"""
认证相关依赖项
"""
from typing import Optional
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy.orm import Session

from app.database import get_db
from app.core.security import verify_token, get_username_from_token
from app.models.user import User
from app.core.logger import get_logger

logger = get_logger()

# HTTP Bearer Token 认证方案
security = HTTPBearer(auto_error=False)


async def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security),
    db: Session = Depends(get_db)
) -> User:
    """
    获取当前登录用户（必须认证）
    
    从请求头获取 Bearer Token，验证后返回用户对象
    
    Raises:
        HTTPException 401: Token 无效或过期
    """
    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="未提供认证凭证",
            headers={"WWW-Authenticate": "Bearer"}
        )
    
    token = credentials.credentials
    username = get_username_from_token(token)
    
    if username is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token 无效或已过期",
            headers={"WWW-Authenticate": "Bearer"}
        )
    
    # 查找或创建用户
    user = db.query(User).filter(User.username == username).first()
    
    if user is None:
        # 首次登录，创建用户记录
        user = User(username=username)
        db.add(user)
        db.commit()
        db.refresh(user)
        logger.info(f"创建新用户: {username}")
    
    return user


async def get_current_user_optional(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security),
    db: Session = Depends(get_db)
) -> Optional[User]:
    """
    获取当前登录用户（可选认证）
    
    如果提供了有效 Token 则返回用户，否则返回 None
    """
    if credentials is None:
        return None
    
    token = credentials.credentials
    username = get_username_from_token(token)
    
    if username is None:
        return None
    
    user = db.query(User).filter(User.username == username).first()
    return user


def get_current_username(
    user: User = Depends(get_current_user)
) -> str:
    """获取当前用户名（用于简化注入）"""
    return user.username
