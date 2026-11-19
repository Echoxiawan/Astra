"""
APP前置条件缓存模型

存储 AI 返回的操作指令，用于跳过 AI 调用，节省 Token。
缓存粒度：APP + 平台 + 设备 + 步骤文本
"""
from sqlalchemy import Column, BigInteger, DateTime, JSON, UniqueConstraint, ForeignKey, Index, String
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from app.database import Base


class AppPreconditionCache(Base):
    """APP前置条件缓存表"""
    __tablename__ = "app_precondition_cache"
    
    id = Column(BigInteger, primary_key=True, autoincrement=True)
    app_id = Column(BigInteger, ForeignKey("app.id", ondelete="CASCADE"), nullable=False, index=True, comment="APP ID")
    platform = Column(String(20), nullable=False, comment="平台: android/ios")
    device_id = Column(BigInteger, ForeignKey("device.id", ondelete="CASCADE"), nullable=False, index=True, comment="设备ID")
    step_text = Column(String(500), nullable=False, comment="步骤自然语言描述")
    
    # AI 返回的完整操作指令 (JSON)
    # 包含: action, target_type, locator, coordinate, text, reasoning 等
    action_data = Column(JSON, nullable=False, comment="AI返回的操作指令JSON")
    
    # 时间戳
    created_at = Column(DateTime, server_default=func.now(), comment="创建时间")
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now(), comment="更新时间")
    
    # 关联关系
    app = relationship("App", back_populates="precondition_caches")
    device = relationship("Device")
    
    __table_args__ = (
        # 唯一约束：同APP同平台同设备同步骤只能有一条缓存
        UniqueConstraint('app_id', 'platform', 'device_id', 'step_text', name='uq_app_precondition_cache'),
        # 复合索引用于快速查询
        Index('ix_app_precondition_cache_lookup', 'app_id', 'platform', 'device_id'),
    )
    
    def __repr__(self):
        return f"<AppPreconditionCache(app_id={self.app_id}, platform={self.platform}, device_id={self.device_id})>"
