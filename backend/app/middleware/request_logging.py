"""
请求日志中间件
记录所有API请求的详细信息：请求头、请求体、响应体
"""
import time
import json
from typing import Callable
from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.types import Message

from app.core.logger import get_logger

logger = get_logger()


class RequestLoggingMiddleware(BaseHTTPMiddleware):
    """请求日志中间件"""
    
    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        # 跳过静态文件和健康检查
        if request.url.path.startswith("/screenshots") or request.url.path == "/api/health":
            return await call_next(request)
        
        # 跳过WebSocket
        if request.url.path.startswith("/ws"):
            return await call_next(request)
        
        start_time = time.time()
        
        # 获取请求信息
        method = request.method
        path = request.url.path
        query_params = str(request.query_params) if request.query_params else ""
        
        # 获取请求头（排除敏感信息）
        headers = dict(request.headers)
        # 移除可能的敏感信息
        sensitive_keys = ['authorization', 'cookie', 'x-api-key']
        for key in sensitive_keys:
            if key in headers:
                headers[key] = '***'
        
        # 获取请求体
        request_body = None
        if method in ["POST", "PUT", "PATCH"]:
            try:
                body_bytes = await request.body()
                if body_bytes:
                    try:
                        request_body = json.loads(body_bytes.decode('utf-8'))
                    except json.JSONDecodeError:
                        request_body = body_bytes.decode('utf-8')[:500]  # 非JSON内容截断
            except Exception:
                request_body = "<无法读取请求体>"
        
        # 记录请求开始
        logger.info(f">>> 请求开始: {method} {path}")
        logger.debug(f"    查询参数: {query_params}")
        logger.debug(f"    请求头: {json.dumps(headers, ensure_ascii=False, indent=2)}")
        if request_body:
            body_str = json.dumps(request_body, ensure_ascii=False, indent=2) if isinstance(request_body, dict) else str(request_body)
            # 限制日志长度
            if len(body_str) > 2000:
                body_str = body_str[:2000] + "... [截断]"
            logger.debug(f"    请求体: {body_str}")
        
        # 执行请求
        response = await call_next(request)
        
        # 计算耗时
        duration = time.time() - start_time
        
        # 获取响应体（需要特殊处理）
        response_body = None
        if response.status_code != 204:  # No Content
            # 读取响应体
            response_body_bytes = b""
            async for chunk in response.body_iterator:
                response_body_bytes += chunk
            
            # 尝试解析为JSON
            try:
                response_body = json.loads(response_body_bytes.decode('utf-8'))
            except (json.JSONDecodeError, UnicodeDecodeError):
                response_body = f"<二进制内容, 长度: {len(response_body_bytes)} bytes>"
            
            # 重新构建响应
            response = Response(
                content=response_body_bytes,
                status_code=response.status_code,
                headers=dict(response.headers),
                media_type=response.media_type
            )
        
        # 记录响应
        status_code = response.status_code
        log_level = "info" if status_code < 400 else "warning" if status_code < 500 else "error"
        
        log_func = getattr(logger, log_level)
        log_func(f"<<< 请求完成: {method} {path} - {status_code} ({duration:.3f}s)")
        
        if response_body and isinstance(response_body, dict):
            body_str = json.dumps(response_body, ensure_ascii=False, indent=2)
            # 限制日志长度
            if len(body_str) > 2000:
                body_str = body_str[:2000] + "... [截断]"
            logger.debug(f"    响应体: {body_str}")
        elif response_body:
            logger.debug(f"    响应体: {response_body}")
        
        return response
