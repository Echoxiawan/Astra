"""
请求体捕获中间件

利用 Starlette 的内部缓存机制，不额外存储数据
"""
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response
from typing import Callable

from app.core.logger import get_logger

logger = get_logger()


class RequestBodyCaptureMiddleware(BaseHTTPMiddleware):
    """
    请求体捕获中间件
    
    在请求处理前读取一次请求体，触发 Starlette 的内部缓存机制
    后续通过 request._body 可直接访问缓存的数据，无需额外存储
    
    内存分析：
    - Starlette 本身会在首次调用 request.body() 后缓存到 request._body
    - 本中间件只是提前触发这个缓存，不会造成额外内存占用
    - 请求结束后，request 对象被销毁，缓存自动释放
    """
    
    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        # 只对写操作触发缓存
        if request.method in {'POST', 'PUT', 'PATCH', 'DELETE'}:
            content_type = request.headers.get("Content-Type", "")
            
            # 只处理 JSON 请求
            if "application/json" in content_type:
                try:
                    # 读取一次触发 Starlette 的内部缓存（request._body）
                    # 这不会造成额外内存占用，因为 Starlette 本身就会缓存
                    await request.body()
                except Exception as e:
                    logger.debug(f"读取请求体失败: {e}")
        
        return await call_next(request)
