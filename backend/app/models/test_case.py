from sqlalchemy import Column, BigInteger, String, Enum, DateTime, Text, Integer, ForeignKey, JSON
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from app.database import Base
import enum


class TestCaseStatusEnum(str, enum.Enum):
    draft = "draft"
    active = "active"
    skipped = "skipped"
    deprecated = "deprecated"
    archived = "archived"


class TestCasePriorityEnum(str, enum.Enum):
    P0 = "P0"  # 最高优先级/冒烟测试
    P1 = "P1"  # 高优先级/核心功能
    P2 = "P2"  # 中优先级/重要功能
    P3 = "P3"  # 低优先级/边缘场景
    P4 = "P4"  # 最低优先级/可选测试


class TestCase(Base):
    """测试用例表 - 标准用例格式"""
    __tablename__ = "test_case"
    
    id = Column(BigInteger, primary_key=True, autoincrement=True)
    
    # 用例基本信息
    title = Column(String(200), nullable=False, comment="用例标题")
    description = Column(Text, comment="用例描述")
    
    # 分类关联
    app_id = Column(BigInteger, ForeignKey("app.id"), comment="所属APP")
    module_id = Column(BigInteger, ForeignKey("business_module.id"), comment="所属业务模块")
    
    # 用例属性
    priority = Column(Enum(TestCasePriorityEnum), default=TestCasePriorityEnum.P2, comment="用例等级")
    status = Column(Enum(TestCaseStatusEnum), default=TestCaseStatusEnum.active, comment="用例状态")
    
    # 前置条件
    preconditions = Column(Text, comment="前置条件")
    postconditions = Column(Text, nullable=True, comment="后置条件")
    system_preconditions = Column(JSON, nullable=True, comment="最近一次成功执行时按平台记录的实际系统前置条件")

    # 按平台保存最近一次成功执行生成的脚本元数据：android / ios 各一份。
    appium_scripts = Column(JSON, nullable=True, comment="按平台保存的 Appium 脚本 OSS 元数据")
    # 用户导入的外部脚本元数据：与自动生成脚本分开存储，同一 platform:language 下导入优先。
    imported_appium_scripts = Column(JSON, nullable=True, comment="按平台保存的导入脚本 OSS 元数据")
    
    # 标签（JSON数组存储）
    tags = Column(JSON, comment="用例标签")
    
    # 创建信息
    created_by = Column(String(100), comment="创建人")
    updated_by = Column(String(100), comment="更新人")
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())
    
    # 关联关系
    app = relationship("App", back_populates="test_cases")
    module = relationship("BusinessModule", back_populates="test_cases")
    steps = relationship("TestStep", back_populates="test_case", order_by="TestStep.step_order", cascade="all, delete-orphan")
    executions = relationship("Execution", back_populates="test_case", cascade="all, delete-orphan")
    test_plans = relationship("TestPlan", secondary="test_plan_case", back_populates="test_cases")


class TestStep(Base):
    """测试步骤表"""
    __tablename__ = "test_step"
    
    id = Column(BigInteger, primary_key=True, autoincrement=True)
    test_case_id = Column(BigInteger, ForeignKey("test_case.id"), nullable=False)
    step_order = Column(Integer, nullable=False, comment="步骤序号")
    
    # 操作指令
    action = Column(Text, nullable=False, comment="操作步骤（自然语言描述）")
    
    # 期望结果
    expected_result = Column(Text, comment="期望结果（文字描述）")
    expected_image_url = Column(String(500), comment="期望结果截图URL（OSS）")
    
    # 输入数据
    test_data = Column(JSON, comment="测试数据")
    
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())
    
    # 关联关系
    test_case = relationship("TestCase", back_populates="steps")
    # passive_deletes=True: 依赖 DB 的 ON DELETE SET NULL 处理 FK，
    # 而不是 ORM 级联删除（防止 ExecutionStepResult 历史执行结果被意外删除）
    step_results = relationship(
        "ExecutionStepResult",
        back_populates="test_step",
        cascade="save-update, merge",
        passive_deletes=True,
    )
    action_caches = relationship("StepActionCache", back_populates="test_step", cascade="all, delete-orphan")
