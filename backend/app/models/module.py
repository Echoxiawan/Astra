from sqlalchemy import Column, BigInteger, String, DateTime, Text, Integer, ForeignKey
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from app.database import Base


class BusinessModule(Base):
    """业务模块表 - 用于对测试用例进行业务分类"""
    __tablename__ = "business_module"
    
    id = Column(BigInteger, primary_key=True, autoincrement=True)
    name = Column(String(100), nullable=False)
    code = Column(String(50), unique=True)
    description = Column(Text)
    parent_id = Column(BigInteger, ForeignKey("business_module.id"))
    sort_order = Column(Integer, default=0)
    app_id = Column(BigInteger, ForeignKey("app.id"))
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())
    
    parent = relationship("BusinessModule", remote_side=[id], back_populates="children")
    children = relationship("BusinessModule", back_populates="parent", cascade="all, delete-orphan")
    app = relationship("App", back_populates="modules")
    test_cases = relationship("TestCase", back_populates="module")
