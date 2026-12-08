from sqlalchemy import Column, BigInteger, String, Enum, DateTime, Boolean, ForeignKey, Text, Table, JSON
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from app.database import Base
import enum


class PlatformEnum(str, enum.Enum):
    ios = "ios"
    android = "android"
    web = "web"


class DeviceStatusEnum(str, enum.Enum):
    online = "online"
    offline = "offline"


# 设备-标签多对多关联表
device_tag_relation = Table(
    "device_tag_relation",
    Base.metadata,
    Column("device_id", BigInteger, ForeignKey("device.id", ondelete="CASCADE"), primary_key=True),
    Column("tag_id", BigInteger, ForeignKey("device_tag.id", ondelete="CASCADE"), primary_key=True)
)


class DeviceTag(Base):
    __tablename__ = "device_tag"
    
    id = Column(BigInteger, primary_key=True, autoincrement=True)
    name = Column(String(50), nullable=False, unique=True)
    color = Column(String(50), default="#409EFF")
    description = Column(String(255))
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())
    
    devices = relationship("Device", secondary=device_tag_relation, back_populates="tags")


class DeviceGroup(Base):
    __tablename__ = "device_group"
    
    id = Column(BigInteger, primary_key=True, autoincrement=True)
    name = Column(String(100), nullable=False)
    description = Column(String(255))
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())
    
    devices = relationship("Device", back_populates="group")


class Device(Base):
    __tablename__ = "device"
    
    id = Column(BigInteger, primary_key=True, autoincrement=True)
    name = Column(String(100), nullable=False)
    platform = Column(Enum(PlatformEnum), nullable=False)
    udid = Column(String(255), nullable=False, unique=True)
    appium_server_url = Column(String(255), nullable=False)
    os_version = Column(String(50))
    browser_config = Column(JSON, nullable=True, comment="WebUI 浏览器槽位配置")
    group_id = Column(BigInteger, ForeignKey("device_group.id"))
    status = Column(Enum(DeviceStatusEnum), default=DeviceStatusEnum.offline)
    busy = Column(Boolean, default=False)
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())
    
    group = relationship("DeviceGroup", back_populates="devices")
    tags = relationship("DeviceTag", secondary=device_tag_relation, back_populates="devices")
    execution_devices = relationship("ExecutionDevice", back_populates="device", cascade="all, delete-orphan")
