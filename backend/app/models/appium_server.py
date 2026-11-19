"""
Appium 服务器管理模型

支持配置多个远程 Appium 服务器
"""
from sqlalchemy import Column, BigInteger, String, DateTime, Enum, Text
from sqlalchemy.sql import func
from app.database import Base
import enum


class AppiumServerStatusEnum(str, enum.Enum):
    online = "online"
    offline = "offline"
    unknown = "unknown"


class AppiumServer(Base):
    """Appium 服务器配置"""
    __tablename__ = "appium_server"
    
    id = Column(BigInteger, primary_key=True, autoincrement=True)
    name = Column(String(100), nullable=False, comment="服务器名称")
    url = Column(String(255), nullable=False, unique=True, comment="服务器地址，如 http://192.0.2.10:4723")
    description = Column(Text, comment="描述")
    xcode_org_id = Column(
        String(100),
        nullable=True,
        comment="Apple Developer Team ID；为空时回退全局配置",
    )
    xcode_signing_id = Column(
        String(255),
        nullable=True,
        comment="Xcode 签名身份；为空时回退全局配置",
    )
    keychain_password_encrypted = Column(
        Text,
        nullable=True,
        comment="Mac Keychain 密码密文；不通过 API 返回明文",
    )
    status = Column(Enum(AppiumServerStatusEnum), default=AppiumServerStatusEnum.unknown, comment="状态")
    last_heartbeat = Column(DateTime, comment="最后心跳时间")
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())
    
    def to_dict(self):
        return {
            "id": self.id,
            "name": self.name,
            "url": self.url,
            "description": self.description,
            "xcode_org_id": self.xcode_org_id,
            "xcode_signing_id": self.xcode_signing_id,
            # 凭据只在后端解密使用，任何 API 响应都不回传明文。
            "keychain_password": None,
            "xcode_configured": bool(self.xcode_org_id),
            "keychain_password_configured": bool(self.keychain_password_encrypted),
            "status": self.status.value if self.status else "unknown",
            "last_heartbeat": self.last_heartbeat.isoformat() if self.last_heartbeat else None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None
        }
