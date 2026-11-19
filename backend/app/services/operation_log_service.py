"""
操作日志服务
"""
from typing import Optional, Dict, Any
from sqlalchemy.orm import Session

from app.models.user import OperationLog, OperationTypeEnum
from app.core.logger import get_logger

logger = get_logger()


class OperationLogService:
    """操作日志服务"""
    
    def __init__(self, db: Session):
        self.db = db
    
    def log(
        self,
        username: str,
        operation_type: OperationTypeEnum,
        resource_type: str,
        resource_id: Optional[int] = None,
        resource_name: Optional[str] = None,
        description: Optional[str] = None,
        request_path: Optional[str] = None,
        request_method: Optional[str] = None,
        request_body: Optional[Dict[str, Any]] = None,
        client_ip: Optional[str] = None,
        user_agent: Optional[str] = None
    ) -> OperationLog:
        """
        记录操作日志
        
        Args:
            username: 操作者用户名
            operation_type: 操作类型
            resource_type: 资源类型
            resource_id: 资源ID
            resource_name: 资源名称
            description: 操作描述
            request_path: 请求路径
            request_method: 请求方法
            request_body: 请求体（会自动脱敏）
            client_ip: 客户端IP
            user_agent: User-Agent
        
        Returns:
            创建的操作日志记录
        """
        # 脱敏处理
        if request_body:
            request_body = self._sanitize_body(request_body)
        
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
        
        self.db.add(log_entry)
        self.db.commit()
        
        logger.info(f"操作日志: [{operation_type.value}] {username} -> {resource_type}:{resource_id}")
        
        return log_entry
    
    def _sanitize_body(self, body: Dict[str, Any]) -> Dict[str, Any]:
        """
        脱敏请求体中的敏感信息
        
        Args:
            body: 原始请求体
        
        Returns:
            脱敏后的请求体
        """
        sensitive_keys = {'password', 'token', 'secret', 'api_key', 'apikey'}
        sanitized = {}
        
        for key, value in body.items():
            if key.lower() in sensitive_keys:
                sanitized[key] = '***'
            elif isinstance(value, dict):
                sanitized[key] = self._sanitize_body(value)
            else:
                sanitized[key] = value
        
        return sanitized


def get_operation_log_service(db: Session) -> OperationLogService:
    """获取操作日志服务"""
    return OperationLogService(db)
