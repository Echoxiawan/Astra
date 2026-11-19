"""
认证相关 Schema
"""
from pydantic import BaseModel, Field
from typing import Optional, List
from datetime import datetime


class LoginRequest(BaseModel):
    """登录请求"""
    username: str = Field(..., description="用户名")
    password: str = Field(..., description="RSA 加密后的密码（Base64 编码）")


class LoginResponse(BaseModel):
    """登录响应"""
    access_token: str = Field(..., description="JWT Access Token")
    token_type: str = Field(default="bearer", description="Token 类型")
    username: str = Field(..., description="用户名")
    expires_in: int = Field(..., description="过期时间（秒）")


class UserResponse(BaseModel):
    """用户信息响应"""
    id: int
    username: str
    display_name: Optional[str] = None
    email: Optional[str] = None
    last_login_at: Optional[datetime] = None
    created_at: Optional[datetime] = None
    
    class Config:
        from_attributes = True


class OperationLogResponse(BaseModel):
    """操作日志响应"""
    id: int
    username: str
    operation_type: str
    resource_type: str
    resource_id: Optional[int] = None
    resource_name: Optional[str] = None
    description: Optional[str] = None
    request_path: Optional[str] = None
    request_method: Optional[str] = None
    request_body: Optional[dict] = None
    client_ip: Optional[str] = None
    created_at: Optional[datetime] = None
    
    class Config:
        from_attributes = True


class OperationLogListResponse(BaseModel):
    """操作日志列表响应"""
    items: List[OperationLogResponse]
    total: int
