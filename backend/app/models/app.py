from sqlalchemy import Column, BigInteger, String, Enum, DateTime, ForeignKey, Text, JSON
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from app.database import Base
from app.models.device import PlatformEnum


class App(Base):
    """应用产品表 - 代表一个产品（如"微信"），跨平台通用"""
    __tablename__ = "app"
    
    id = Column(BigInteger, primary_key=True, autoincrement=True)
    name = Column(String(100), nullable=False, comment="产品名称")
    description = Column(Text, comment="产品描述")
    icon_url = Column(String(500), comment="产品图标URL（OSS存储）")
    # 新增：APP级前置条件配置（JSON格式）
    precondition_config = Column(JSON, nullable=True, comment="APP级前置条件配置")
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())
    
    # 关联关系
    versions = relationship("AppVersion", back_populates="app", cascade="all, delete-orphan")
    test_cases = relationship("TestCase", back_populates="app")
    modules = relationship("BusinessModule", back_populates="app", cascade="all, delete-orphan")
    test_plans = relationship("TestPlan", back_populates="app", cascade="all, delete-orphan")
    test_suites = relationship("TestSuite", back_populates="app")
    precondition_caches = relationship("AppPreconditionCache", back_populates="app", cascade="all, delete-orphan")


class AppVersion(Base):
    """应用版本表 - 代表某个平台的具体版本（如"微信 Android v8.0.0"）"""
    __tablename__ = "app_version"
    
    id = Column(BigInteger, primary_key=True, autoincrement=True)
    app_id = Column(BigInteger, ForeignKey("app.id", ondelete="CASCADE"), nullable=False)
    platform = Column(Enum(PlatformEnum), nullable=False, comment="平台")
    version_name = Column(String(50), nullable=False, comment="版本名称，如 1.0.0")
    version_code = Column(String(50), comment="版本号，如 100")
    bundle_id = Column(String(255), nullable=False, comment="Bundle ID / Package Name")
    install_url = Column(String(500), comment="安装包URL（OSS存储）")
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())
    
    # 关联关系
    app = relationship("App", back_populates="versions")
