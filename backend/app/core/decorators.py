"""
认证和操作日志装饰器

使用方式:
    from app.core.decorators import require_auth, log_operation
    
    @router.post("")
    @require_auth  # 登录态校验
    @log_operation("app", "create")  # 操作日志
    def create_app(...):
        ...
"""
import functools
import json
from typing import Optional, Callable, Set, Any
from fastapi import Request, HTTPException, status, Depends
from sqlalchemy.orm import Session

from app.database import get_db, SessionLocal
from app.models.user import User, OperationLog, OperationTypeEnum
from app.core.security import verify_token
from app.core.logger import get_logger

logger = get_logger()

# 敏感字段列表
SENSITIVE_KEYS = {'password', 'token', 'secret', 'api_key', 'apikey', 'access_token'}

# operation_type 落库列是 Enum，只接受 OperationTypeEnum 的取值。调用方却需要
# 更细的语义（execute_script / batch_delete / retry ...），直接传会在写日志时抛
# ValueError，而写日志被 try 包住，结果是整条操作日志静默丢失。这里把细粒度动作
# 归一到合法枚举，原始值仍完整保留在 description 中，因此不需要改表结构。
OPERATION_TYPE_ALIASES = {
    'execute_script': OperationTypeEnum.execute,
    'retry': OperationTypeEnum.execute,
    'notify_feishu': OperationTypeEnum.execute,
    'cancel': OperationTypeEnum.update,
    'batch_update': OperationTypeEnum.update,
    'batch_delete': OperationTypeEnum.delete,
}


def resolve_operation_type(operation_type: str) -> OperationTypeEnum:
    """把调用方声明的动作名归一为可落库的 OperationTypeEnum。

    未登记的新动作按动词兜底，实在认不出的落 update 并告警——宁可粒度粗一点，
    也不能让整条审计日志消失。
    """
    try:
        return OperationTypeEnum(operation_type)
    except ValueError:
        pass

    alias = OPERATION_TYPE_ALIASES.get(operation_type)
    if alias:
        return alias

    for candidate in OperationTypeEnum:
        # 覆盖 batch_create / execute_xxx 这类以合法动词为词根的新动作
        if candidate.value in str(operation_type).split('_'):
            return candidate

    logger.warning(
        "log_operation: 未识别的操作类型 %r，已按 update 落库；"
        "如需独立统计请补充 OPERATION_TYPE_ALIASES 或扩展 OperationTypeEnum",
        operation_type,
    )
    return OperationTypeEnum.update


def sanitize_body(body: Any) -> Any:
    """脱敏请求体中的敏感信息"""
    if isinstance(body, dict):
        sanitized = {}
        for key, value in body.items():
            if key.lower() in SENSITIVE_KEYS:
                sanitized[key] = '***'
            elif isinstance(value, dict):
                sanitized[key] = sanitize_body(value)
            elif isinstance(value, list):
                if len(value) > 50:
                    sanitized[key] = f"[{len(value)} items]"
                else:
                    sanitized[key] = [sanitize_body(item) if isinstance(item, dict) else item for item in value]
            else:
                sanitized[key] = value
        return sanitized
    return body


def get_client_ip(request: Request) -> str:
    """获取客户端IP"""
    forwarded = request.headers.get("X-Forwarded-For")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def get_user_from_token(request: Request) -> Optional[User]:
    """从请求中获取当前用户"""
    auth_header = request.headers.get("Authorization")
    if not auth_header or not auth_header.startswith("Bearer "):
        return None
    
    token = auth_header.replace("Bearer ", "")
    payload = verify_token(token)
    if not payload:
        return None
    
    username = payload.get("sub")
    if not username:
        return None
    
    # 创建一个简单的 User 对象用于记录
    user = User(username=username)
    return user


def require_auth(func: Callable) -> Callable:
    """
    登录态校验装饰器
    
    验证请求头中的 JWT Token，未登录或 Token 无效时返回 401 错误
    
    使用方式:
        @router.get("/protected")
        @require_auth
        def protected_endpoint(request: Request, db: Session = Depends(get_db)):
            ...
    """
    import asyncio
    
    @functools.wraps(func)
    async def async_wrapper(*args, **kwargs):
        request = kwargs.get('request')
        if not request:
            # 尝试从位置参数获取
            for arg in args:
                if isinstance(arg, Request):
                    request = arg
                    break
        
        if not request:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="请在函数参数中添加 request: Request"
            )
        
        # 验证 Token
        auth_header = request.headers.get("Authorization")
        if not auth_header:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="未登录，请先登录"
            )
        
        if not auth_header.startswith("Bearer "):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="无效的认证格式"
            )
        
        token = auth_header.replace("Bearer ", "")
        payload = verify_token(token)
        
        if not payload:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Token 已过期或无效，请重新登录"
            )
        
        # 将用户名存储到 request.state
        request.state.username = payload.get("sub")
        
        return await func(*args, **kwargs)
    
    @functools.wraps(func)
    def sync_wrapper(*args, **kwargs):
        request = kwargs.get('request')
        if not request:
            for arg in args:
                if isinstance(arg, Request):
                    request = arg
                    break
        
        if not request:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="请在函数参数中添加 request: Request"
            )
        
        auth_header = request.headers.get("Authorization")
        if not auth_header:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="未登录，请先登录"
            )
        
        if not auth_header.startswith("Bearer "):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="无效的认证格式"
            )
        
        token = auth_header.replace("Bearer ", "")
        payload = verify_token(token)
        
        if not payload:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Token 已过期或无效，请重新登录"
            )
        
        request.state.username = payload.get("sub")
        
        return func(*args, **kwargs)
    
    # 根据原函数是否为async选择对应的wrapper
    if asyncio.iscoroutinefunction(func):
        return async_wrapper
    return sync_wrapper


def log_operation(
    resource_type: str,
    operation_type: str,
    exclude_fields: Optional[Set[str]] = None
) -> Callable:
    """
    操作日志装饰器
    
    自动记录操作日志，保存原始请求体（敏感字段自动脱敏）
    
    Args:
        resource_type: 资源类型，如 "app", "test_case", "test_plan"
        operation_type: 操作类型，如 "create", "update", "delete"
        exclude_fields: 从请求体中排除的字段（如 steps）
    
    使用方式:
        @router.post("")
        @require_auth
        @log_operation("app", "create")
        def create_app(request: Request, app_in: AppCreate, db: Session = Depends(get_db)):
            ...
    """
    if exclude_fields is None:
        exclude_fields = set()
    
    def decorator(func: Callable) -> Callable:
        import asyncio
        
        def _log_operation_impl(request, result, kwargs):
            """记录操作日志的实际实现"""
            if not request:
                logger.warning("log_operation: 无法获取 request 对象")
                return
            
            # 获取用户名
            username = getattr(request.state, 'username', None)
            if not username:
                user = get_user_from_token(request)
                username = user.username if user else 'anonymous'
            
            # 获取原始请求体（从 Starlette 内部缓存读取）
            request_body = None
            
            raw_body = getattr(request, '_body', None)
            if raw_body:
                try:
                    request_body = json.loads(raw_body)
                except:
                    pass
            
            # 回退：从 Pydantic 模型获取
            if request_body is None:
                for key, value in kwargs.items():
                    if hasattr(value, 'model_dump'):
                        request_body = value.model_dump(mode='json')
                        break
            
            # 排除指定字段并脱敏
            if request_body and isinstance(request_body, dict):
                if exclude_fields:
                    request_body = {k: v for k, v in request_body.items() if k not in exclude_fields}
                request_body = sanitize_body(request_body)
            
            # 获取资源 ID
            resource_id = None
            resource_name = None
            
            if result and hasattr(result, 'id'):
                resource_id = result.id
            if result and hasattr(result, 'name'):
                resource_name = result.name
            elif result and hasattr(result, 'title'):
                resource_name = result.title
            
            if resource_id is None:
                for key in ['app_id', 'test_case_id', 'plan_id', 'version_id', 'id', 'device_id', 'execution_id', 'module_id', 'group_id', 'tag_id']:
                    if key in kwargs:
                        resource_id = kwargs[key]
                        break
            
            # 记录操作日志
            try:
                db = SessionLocal()
                try:
                    op_type = resolve_operation_type(operation_type)

                    log_entry = OperationLog(
                        username=username,
                        operation_type=op_type,
                        resource_type=resource_type,
                        resource_id=resource_id,
                        resource_name=resource_name,
                        description=f"{operation_type} {resource_type}",
                        request_path=str(request.url.path),
                        request_method=request.method,
                        request_body=request_body,
                        client_ip=get_client_ip(request),
                        user_agent=request.headers.get("User-Agent")
                    )
                    
                    db.add(log_entry)
                    db.commit()
                    
                    logger.debug(f"操作日志: [{operation_type}] {username} -> {resource_type}:{resource_id}")
                finally:
                    db.close()
            except Exception as e:
                logger.error(f"记录操作日志失败: {e}")
        
        @functools.wraps(func)
        async def async_wrapper(*args, **kwargs):
            request = kwargs.get('request')
            if not request:
                for arg in args:
                    if isinstance(arg, Request):
                        request = arg
                        break
            
            result = await func(*args, **kwargs)
            _log_operation_impl(request, result, kwargs)
            return result
        
        @functools.wraps(func)
        def sync_wrapper(*args, **kwargs):
            request = kwargs.get('request')
            if not request:
                for arg in args:
                    if isinstance(arg, Request):
                        request = arg
                        break
            
            result = func(*args, **kwargs)
            _log_operation_impl(request, result, kwargs)
            return result
        
        if asyncio.iscoroutinefunction(func):
            return async_wrapper
        return sync_wrapper
    
    return decorator
