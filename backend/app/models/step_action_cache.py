"""
步骤操作缓存模型

存储 AI 返回的操作指令，用于跳过 AI 调用，节省 Token。
缓存粒度：设备 + 步骤 + 语言
"""
from sqlalchemy import Column, BigInteger, DateTime, JSON, UniqueConstraint, ForeignKey, Index, String
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from app.database import Base


class StepActionCache(Base):
    """步骤操作缓存表"""
    __tablename__ = "step_action_cache"
    
    id = Column(BigInteger, primary_key=True, autoincrement=True)
    device_id = Column(BigInteger, nullable=False, index=True, comment="设备ID")
    test_step_id = Column(BigInteger, ForeignKey("test_step.id", ondelete="CASCADE"), nullable=False, index=True, comment="测试步骤ID")
    # APP语言设置（可选）: "english" | "arabic" | None(默认)
    language = Column(String(20), nullable=True, default=None, comment="APP语言")
    
    # AI 返回的完整操作指令 (JSON)
    # 包含: action, target_type, locator, coordinate, text, reasoning 等
    action_data = Column(JSON, nullable=False, comment="AI返回的操作指令JSON")
    
    # 时间戳
    created_at = Column(DateTime, server_default=func.now(), comment="创建时间")
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now(), comment="更新时间")
    
    # 关联关系
    test_step = relationship("TestStep", back_populates="action_caches")
    
    __table_args__ = (
        # 唯一约束：同设备同步骤同语言只能有一条缓存
        UniqueConstraint('device_id', 'test_step_id', 'language', name='uq_step_action_cache_device_step_lang'),
        # 复合索引用于快速查询
        Index('ix_step_action_cache_device_step_lang', 'device_id', 'test_step_id', 'language'),
    )
    
    def __repr__(self):
        return f"<StepActionCache(device_id={self.device_id}, step_id={self.test_step_id}, lang={self.language})>"
