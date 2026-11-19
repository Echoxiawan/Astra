"""
操作日志装饰器

使用方式:
    @router.post("")
    @log_operation(resource_type="test_case", operation_type="create")
    def create_test_case(...):
        ...
"""
import functools
import json
from typing import Optional, Callable, Any
from fastapi import Request, Depends
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.user import OperationLog, OperationTypeEnum
from app.core.logger import get_logger

logger = get_logger()


# 敏感字段列表，这些字段的值会被脱敏
SENSITIVE_KEYS = {'password', 'token', 'secret', 'api_key', 'apikey', 'access_token'}


def sanitize_body(body: dict) -> dict:
    """
    脱敏请求体中的敏感信息
    
    Args:
        body: 原始请求体
    
    Returns:
        脱敏后的请求体
    """
    if not isinstance(body, dict):
        return body
    
    sanitized = {}
    for key, value in body.items():
        if key.lower() in SENSITIVE_KEYS:
            sanitized[key] = '***'
        elif isinstance(value, dict):
            sanitized[key] = sanitize_body(value)
        else:
            sanitized[key] = value
    
    return sanitized


def get_client_ip(request: Request) -> str:
    """获取客户端IP"""
    forwarded = request.headers.get("X-Forwarded-For")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


async def save_operation_log(
    db: Session,
    username: str,
    operation_type: OperationTypeEnum,
    resource_type: str,
    resource_id: Optional[int] = None,
    resource_name: Optional[str] = None,
    description: Optional[str] = None,
    request_path: Optional[str] = None,
    request_method: Optional[str] = None,
    request_body: Optional[dict] = None,
    client_ip: Optional[str] = None,
    user_agent: Optional[str] = None
):
    """保存操作日志到数据库"""
    # 脱敏处理
    if request_body:
        request_body = sanitize_body(request_body)
    
    log_entry = OperationLog(
        username=username,
        operation_type=operation_type,
        resource_type=resource_type,
        resource_id=resource_id,
        resource_name=resource_name,
        description=description,
        request_path=request_path,
        request_method=request_method,
        request_body=request_body,
        client_ip=client_ip,
        user_agent=user_agent
    )
    
    db.add(log_entry)
    db.commit()
    
    logger.info(f"操作日志: [{operation_type.value}] {username} -> {resource_type}:{resource_id}")


def log_operation(
    resource_type: str,
    operation_type: str,
    get_resource_id: Optional[Callable] = None,
    get_resource_name: Optional[Callable] = None,
    get_description: Optional[Callable] = None,
    exclude_body_fields: Optional[set] = None
):
    """
    操作日志装饰器
    
    Args:
        resource_type: 资源类型，如 "test_case", "app", "test_plan"
        operation_type: 操作类型，如 "create", "update", "delete"
        get_resource_id: 从返回结果中获取资源ID的函数
        get_resource_name: 从返回结果中获取资源名称的函数
        get_description: 生成操作描述的函数
        exclude_body_fields: 从请求体中排除的字段（如 steps）
    
    使用示例:
        @log_operation(
            resource_type="test_case",
            operation_type="create",
            get_resource_id=lambda result: result.id,
            get_resource_name=lambda result: result.title
        )
        def create_test_case(...):
            ...
    """
    def decorator(func: Callable) -> Callable:
        @functools.wraps(func)
        async def async_wrapper(*args, **kwargs):
            # 获取必要的上下文
            request = kwargs.get('request')
            current_user = kwargs.get('current_user')
            db = kwargs.get('db')
            
            # 执行原函数
            result = await func(*args, **kwargs)
            
            # 记录操作日志
            if request and current_user and db:
                try:
                    # 获取请求体
                    request_body = None
                    for key, value in kwargs.items():
                        if hasattr(value, 'model_dump'):
                            body_dict = value.model_dump(exclude_unset=True)
                            if exclude_body_fields:
                                body_dict = {k: v for k, v in body_dict.items() if k not in exclude_body_fields}
                            request_body = body_dict
                            break
                    
                    # 获取资源信息
                    resource_id = None
                    resource_name = None
                    description = None
                    
                    if get_resource_id and result:
                        try:
                            resource_id = get_resource_id(result)
                        except:
                            pass
                    
                    if get_resource_name and result:
                        try:
                            resource_name = get_resource_name(result)
                        except:
                            pass
                    
                    if get_description:
                        try:
                            description = get_description(result, kwargs)
                        except:
                            pass
                    
                    # 如果操作类型是删除，从路径参数中获取资源ID
                    if operation_type == "delete" and resource_id is None:
                        for key in ['test_case_id', 'app_id', 'plan_id', 'version_id', 'id']:
                            if key in kwargs:
                                resource_id = kwargs[key]
                                break
                    
                    op_type = OperationTypeEnum(operation_type)
                    
                    await save_operation_log(
                        db=db,
                        username=current_user.username,
                        operation_type=op_type,
                        resource_type=resource_type,
                        resource_id=resource_id,
                        resource_name=resource_name,
                        description=description or f"{op_type.value} {resource_type}",
                        request_path=str(request.url.path),
                        request_method=request.method,
                        request_body=request_body,
                        client_ip=get_client_ip(request),
                        user_agent=request.headers.get("User-Agent")
                    )
                except Exception as e:
                    logger.error(f"记录操作日志失败: {e}")
            
            return result
        
        @functools.wraps(func)
        def sync_wrapper(*args, **kwargs):
            # 获取必要的上下文
            request = kwargs.get('request')
            current_user = kwargs.get('current_user')
            db = kwargs.get('db')
            
            # 执行原函数
            result = func(*args, **kwargs)
            
            # 记录操作日志
            if request and current_user and db:
                try:
                    # 获取请求体
                    request_body = None
                    for key, value in kwargs.items():
                        if hasattr(value, 'model_dump'):
                            body_dict = value.model_dump(exclude_unset=True)
                            if exclude_body_fields:
                                body_dict = {k: v for k, v in body_dict.items() if k not in exclude_body_fields}
                            request_body = body_dict
                            break
                    
                    # 获取资源信息
                    resource_id = None
                    resource_name = None
                    description = None
                    
                    if get_resource_id and result:
                        try:
                            resource_id = get_resource_id(result)
                        except:
                            pass
                    
                    if get_resource_name and result:
                        try:
                            resource_name = get_resource_name(result)
                        except:
                            pass
                    
                    if get_description:
                        try:
                            description = get_description(result, kwargs)
                        except:
                            pass
                    
                    # 如果操作类型是删除，从路径参数中获取资源ID
                    if operation_type == "delete" and resource_id is None:
                        for key in ['test_case_id', 'app_id', 'plan_id', 'version_id', 'id']:
                            if key in kwargs:
                                resource_id = kwargs[key]
                                break
                    
                    op_type = OperationTypeEnum(operation_type)
                    
                    log_entry = OperationLog(
                        username=current_user.username,
                        operation_type=op_type,
                        resource_type=resource_type,
                        resource_id=resource_id,
                        resource_name=resource_name,
                        description=description or f"{op_type.value} {resource_type}",
                        request_path=str(request.url.path),
                        request_method=request.method,
                        request_body=sanitize_body(request_body) if request_body else None,
                        client_ip=get_client_ip(request),
                        user_agent=request.headers.get("User-Agent")
                    )
                    
                    db.add(log_entry)
                    db.commit()
                    
                    logger.info(f"操作日志: [{op_type.value}] {current_user.username} -> {resource_type}:{resource_id}")
                except Exception as e:
                    logger.error(f"记录操作日志失败: {e}")
            
            return result
        
        # 根据原函数是否是协程来选择包装器
        import asyncio
        if asyncio.iscoroutinefunction(func):
            return async_wrapper
        return sync_wrapper
    
    return decorator
