"""
JWT Token 生成与验证工具
"""
from datetime import datetime, timedelta
from typing import Optional, Dict, Any
from jose import jwt, JWTError
from app.config import settings
from app.core.logger import get_logger

logger = get_logger()


def create_access_token(
    data: Dict[str, Any],
    expires_delta: Optional[timedelta] = None
) -> str:
    """
    创建 JWT Access Token
    
    Args:
        data: 要编码的数据（通常包含 username）
        expires_delta: 过期时间增量
    
    Returns:
        编码后的 JWT Token
    """
    to_encode = data.copy()
    
    if expires_delta:
        expire = datetime.now() + expires_delta
    else:
        expire = datetime.now() + timedelta(minutes=settings.JWT_EXPIRE_MINUTES)
    
    to_encode.update({"exp": expire})
    
    encoded_jwt = jwt.encode(
        to_encode,
        settings.JWT_SECRET_KEY,
        algorithm=settings.JWT_ALGORITHM
    )
    
    return encoded_jwt


def verify_token(token: str) -> Optional[Dict[str, Any]]:
    """
    验证 JWT Token
    
    Args:
        token: JWT Token 字符串
    
    Returns:
        解码后的数据，验证失败返回 None
    """
    try:
        payload = jwt.decode(
            token,
            settings.JWT_SECRET_KEY,
            algorithms=[settings.JWT_ALGORITHM]
        )
        return payload
    except JWTError as e:
        logger.warning(f"Token 验证失败: {e}")
        return None


def get_username_from_token(token: str) -> Optional[str]:
    """
    从 Token 中提取用户名
    
    Args:
        token: JWT Token 字符串
    
    Returns:
        用户名，验证失败返回 None
    """
    payload = verify_token(token)
    if payload:
        return payload.get("sub")
    return None
