"""
TestSuite 测试套件模型
用于组织测试用例的逻辑分组
"""
from sqlalchemy import Column, BigInteger, String, DateTime, Text, Enum, Table, ForeignKey, JSON
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from app.database import Base
import enum


class TestSuiteTypeEnum(str, enum.Enum):
    """测试套件类型枚举"""
    regression = "regression"  # 功能回归
    smoke = "smoke"  # 冒烟测试
    special = "special"  # 专项测试


# 测试套件与测试用例的多对多关联表
test_suite_case_relation = Table(
    "test_suite_case_relation",
    Base.metadata,
    Column("suite_id", BigInteger, ForeignKey("test_suite.id", ondelete="CASCADE"), primary_key=True),
    Column("case_id", BigInteger, ForeignKey("test_case.id", ondelete="CASCADE"), primary_key=True),
    Column("order", BigInteger, default=0, comment="用例在套件中的排序"),
    Column("created_at", DateTime, server_default=func.now())
)


class TestSuite(Base):
    """测试套件表"""
    __tablename__ = "test_suite"
    
    id = Column(BigInteger, primary_key=True, autoincrement=True)
    app_id = Column(BigInteger, ForeignKey("app.id", ondelete="CASCADE"), nullable=True, comment="关联APP")
    name = Column(String(200), nullable=False, comment="套件名称")
    type = Column(Enum(TestSuiteTypeEnum), default=TestSuiteTypeEnum.regression, comment="套件类型")
    description = Column(Text, comment="套件描述")
    
    # 前置条件配置
    precondition_case_id = Column(BigInteger, ForeignKey("test_case.id", ondelete="SET NULL"), nullable=True, comment="套件前置条件用例ID")
    skip_precondition_module_ids = Column(JSON, nullable=True, comment="跳过这些模块下的用例前置条件（JSON数组）")
    
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())
    
    # 关联的测试用例
    test_cases = relationship(
        "TestCase",
        secondary=test_suite_case_relation,
        backref="test_suites"
    )
    app = relationship("App", back_populates="test_suites")
    test_plans = relationship(
        "TestPlan",
        secondary="test_plan_suite",
        back_populates="test_suites"
    )
    # 前置条件用例关系
    precondition_case = relationship("TestCase", foreign_keys=[precondition_case_id])

