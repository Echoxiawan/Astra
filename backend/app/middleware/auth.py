"""
全局认证中间件

自动为所有 API 接口添加登录态校验（除白名单外）
"""
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response, JSONResponse
from typing import Callable

from app.core.security import decode_access_token
from app.core.logger import get_logger

logger = get_logger()

# 白名单路径（无需认证）
WHITELIST_PATHS = {
    '/api/auth/login',
    '/api/health',
    '/api/docs',
    '/api/redoc',
    '/api/openapi.json',
    '/favicon.ico',
}

# 白名单路径前缀（无需认证）
WHITELIST_PREFIXES = [
    '/screenshots/',
    '/ws/',  # WebSocket
]


class AuthMiddleware(BaseHTTPMiddleware):
    """全局认证中间件"""
    
    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        path = request.url.path
        
        # 检查白名单
        if path in WHITELIST_PATHS:
            return await call_next(request)
        
        # 检查白名单前缀
        for prefix in WHITELIST_PREFIXES:
            if path.startswith(prefix):
                return await call_next(request)
        
        # 非 API 请求不需要认证
        if not path.startswith('/api/'):
            return await call_next(request)
        
        # 获取并验证 Token
        auth_header = request.headers.get("Authorization")
        
        if not auth_header:
            return JSONResponse(
                status_code=401,
                content={"detail": "未登录，请先登录"}
            )
        
        if not auth_header.startswith("Bearer "):
            return JSONResponse(
                status_code=401,
                content={"detail": "无效的认证格式"}
            )
        
        token = auth_header.replace("Bearer ", "")
        
        try:
            payload = decode_access_token(token)
            if payload is None:
                return JSONResponse(
                    status_code=401,
                    content={"detail": "Token 已过期或无效，请重新登录"}
                )
            
            # 将用户信息存储到 request.state 供后续使用
            request.state.username = payload.get("sub")
            
        except Exception as e:
            logger.warning(f"Token 验证失败: {e}")
            return JSONResponse(
                status_code=401,
                content={"detail": "Token 验证失败，请重新登录"}
            )
        
        return await call_next(request)
