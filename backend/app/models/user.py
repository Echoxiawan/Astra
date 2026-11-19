"""
User 用户模型 和 OperationLog 操作日志模型
"""
from sqlalchemy import Column, BigInteger, String, DateTime, Text, Enum, JSON
from sqlalchemy.sql import func
from app.database import Base
import enum


class UserStatusEnum(str, enum.Enum):
    """用户状态枚举"""
    active = "active"
    disabled = "disabled"


class User(Base):
    """用户表 - 存储登录用户信息（LDAP同步）"""
    __tablename__ = "user"
    
    id = Column(BigInteger, primary_key=True, autoincrement=True)
    username = Column(String(100), nullable=False, unique=True, comment="用户名（LDAP uid）")
    display_name = Column(String(100), comment="显示名称")
    email = Column(String(255), comment="邮箱")
    status = Column(Enum(UserStatusEnum), default=UserStatusEnum.active, comment="用户状态")
    
    # 登录信息
    last_login_at = Column(DateTime, comment="最后登录时间")
    last_login_ip = Column(String(50), comment="最后登录IP")
    
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())


class OperationTypeEnum(str, enum.Enum):
    """操作类型枚举"""
    create = "create"
    update = "update"
    delete = "delete"
    execute = "execute"
    login = "login"
    logout = "logout"


class OperationLog(Base):
    """操作日志表 - 记录敏感操作"""
    __tablename__ = "operation_log"
    
    id = Column(BigInteger, primary_key=True, autoincrement=True)
    
    # 操作者信息
    username = Column(String(100), nullable=False, index=True, comment="操作者用户名")
    
    # 操作信息
    operation_type = Column(Enum(OperationTypeEnum), nullable=False, comment="操作类型")
    resource_type = Column(String(100), nullable=False, comment="资源类型（如 test_case, test_plan）")
    resource_id = Column(BigInteger, comment="资源ID")
    resource_name = Column(String(255), comment="资源名称")
    
    # 操作详情
    description = Column(Text, comment="操作描述")
    request_path = Column(String(500), comment="请求路径")
    request_method = Column(String(10), comment="请求方法")
    request_body = Column(JSON, comment="请求体（敏感信息脱敏）")
    
    # 客户端信息
    client_ip = Column(String(50), comment="客户端IP")
    user_agent = Column(String(500), comment="User-Agent")
    
    created_at = Column(DateTime, server_default=func.now(), index=True)
