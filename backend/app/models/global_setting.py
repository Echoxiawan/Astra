from sqlalchemy import Column, Integer, String, Text, DateTime, func
from app.database import Base


class GlobalSetting(Base):
    """全局配置项（key-value 结构）"""
    __tablename__ = "global_settings"

    id = Column(Integer, primary_key=True, autoincrement=True)
    key = Column(String(100), unique=True, nullable=False, comment="配置项 key")
    value = Column(Text, nullable=True, comment="配置项 value（字符串存储）")
    description = Column(String(255), nullable=True, comment="配置说明")
    created_at = Column(DateTime, default=func.now(), comment="创建时间")
    updated_at = Column(DateTime, default=func.now(), onupdate=func.now(), comment="更新时间")

    def __repr__(self):
        return f"<GlobalSetting key={self.key} value={self.value}>"
