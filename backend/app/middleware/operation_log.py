"""
操作日志中间件

自动记录所有 POST/PUT/DELETE 请求的操作日志（除登录接口外）
"""
import json
from typing import Callable
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response
from sqlalchemy.orm import Session

from app.database import SessionLocal
from app.models.user import OperationLog, OperationTypeEnum
from app.core.security import decode_access_token
from app.core.logger import get_logger

logger = get_logger()

# 敏感字段列表
SENSITIVE_KEYS = {'password', 'token', 'secret', 'api_key', 'apikey', 'access_token'}

# 排除的路径（不记录日志）
EXCLUDED_PATHS = {
    '/api/auth/login',
    '/api/auth/logout',
    '/api/docs',
    '/api/openapi.json',
    '/health',
}

# GET 请求不记录（只读操作）
LOGGED_METHODS = {'POST', 'PUT', 'DELETE', 'PATCH'}


def sanitize_body(body: dict) -> dict:
    """脱敏请求体中的敏感信息"""
    if not isinstance(body, dict):
        return body
    
    sanitized = {}
    for key, value in body.items():
        if key.lower() in SENSITIVE_KEYS:
            sanitized[key] = '***'
        elif isinstance(value, dict):
            sanitized[key] = sanitize_body(value)
        elif isinstance(value, list) and len(value) > 10:
            # 对于过长的列表，只保留前几个元素
            sanitized[key] = value[:5] + [f"... ({len(value) - 5} more items)"]
        else:
            sanitized[key] = value
    
    return sanitized


def get_client_ip(request: Request) -> str:
    """获取客户端IP"""
    forwarded = request.headers.get("X-Forwarded-For")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def extract_resource_info(path: str, method: str) -> tuple:
    """
    从路径提取资源类型和资源ID
    
    Returns:
        (resource_type, resource_id)
    """
    parts = path.strip('/').split('/')
    
    # 跳过 api 前缀
    if parts and parts[0] == 'api':
        parts = parts[1:]
    
    if not parts:
        return None, None
    
    resource_type = parts[0].replace('-', '_')
    resource_id = None
    
    # 尝试找到资源ID（数字）
    for i, part in enumerate(parts[1:], 1):
        if part.isdigit():
            resource_id = int(part)
            break
    
    return resource_type, resource_id


def get_operation_type(method: str) -> OperationTypeEnum:
    """根据 HTTP 方法获取操作类型"""
    mapping = {
        'POST': OperationTypeEnum.create,
        'PUT': OperationTypeEnum.update,
        'PATCH': OperationTypeEnum.update,
        'DELETE': OperationTypeEnum.delete,
    }
    return mapping.get(method, OperationTypeEnum.update)


class OperationLogMiddleware(BaseHTTPMiddleware):
    """操作日志中间件"""
    
    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        # 只记录写操作
        if request.method not in LOGGED_METHODS:
            return await call_next(request)
        
        # 排除的路径
        if request.url.path in EXCLUDED_PATHS:
            return await call_next(request)
        
        # 获取请求体
        request_body = None
        if request.method in {'POST', 'PUT', 'PATCH'}:
            try:
                body_bytes = await request.body()
                if body_bytes:
                    request_body = json.loads(body_bytes.decode('utf-8'))
                    request_body = sanitize_body(request_body)
            except Exception:
                pass
        
        # 执行请求
        response = await call_next(request)
        
        # 只记录成功的请求
        if response.status_code >= 400:
            return response
        
        # 获取用户信息
        username = None
        auth_header = request.headers.get("Authorization")
        if auth_header and auth_header.startswith("Bearer "):
            token = auth_header.replace("Bearer ", "")
            try:
                payload = decode_access_token(token)
                if payload:
                    username = payload.get("sub")
            except Exception:
                pass
        
        if not username:
            return response
        
        # 记录操作日志
        try:
            resource_type, resource_id = extract_resource_info(request.url.path, request.method)
            operation_type = get_operation_type(request.method)
            
            db = SessionLocal()
            try:
                log_entry = OperationLog(
                    username=username,
                    operation_type=operation_type,
                    resource_type=resource_type or 'unknown',
                    resource_id=resource_id,
                    description=f"{operation_type.value} {resource_type or 'resource'}",
                    request_path=str(request.url.path),
                    request_method=request.method,
                    request_body=request_body,
                    client_ip=get_client_ip(request),
                    user_agent=request.headers.get("User-Agent")
                )
                
                db.add(log_entry)
                db.commit()
                
                logger.debug(f"操作日志: [{operation_type.value}] {username} -> {resource_type}:{resource_id}")
            finally:
                db.close()
        except Exception as e:
            logger.error(f"记录操作日志失败: {e}")
        
        return response
