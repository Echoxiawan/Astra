from sqlalchemy import Column, BigInteger, String, DateTime, Text, Integer, ForeignKey, Enum, Table, JSON
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from app.database import Base
import enum


class TestPlanStatusEnum(str, enum.Enum):
    draft = "draft"
    ready = "ready"
    running = "running"
    completed = "completed"
    cancelled = "cancelled"


class TestPlanTriggerEnum(str, enum.Enum):
    manual = "manual"
    schedule = "schedule"
    api = "api"


test_plan_cases = Table(
    "test_plan_case",
    Base.metadata,
    Column("test_plan_id", BigInteger, ForeignKey("test_plan.id", ondelete="CASCADE"), primary_key=True),
    Column("test_case_id", BigInteger, ForeignKey("test_case.id", ondelete="CASCADE"), primary_key=True),
    Column("sort_order", Integer, default=0),
    Column("created_at", DateTime, server_default=func.now())
)


test_plan_devices = Table(
    "test_plan_device",
    Base.metadata,
    Column("test_plan_id", BigInteger, ForeignKey("test_plan.id", ondelete="CASCADE"), primary_key=True),
    Column("device_id", BigInteger, ForeignKey("device.id", ondelete="CASCADE"), primary_key=True),
    Column("created_at", DateTime, server_default=func.now())
)


test_plan_suites = Table(
    "test_plan_suite",
    Base.metadata,
    Column("test_plan_id", BigInteger, ForeignKey("test_plan.id", ondelete="CASCADE"), primary_key=True),
    Column("test_suite_id", BigInteger, ForeignKey("test_suite.id", ondelete="CASCADE"), primary_key=True),
    Column("created_at", DateTime, server_default=func.now())
)


class TestPlan(Base):
    """测试计划表"""
    __tablename__ = "test_plan"
    
    id = Column(BigInteger, primary_key=True, autoincrement=True)
    name = Column(String(200), nullable=False)
    description = Column(Text)
    app_id = Column(BigInteger, ForeignKey("app.id"))
    
    # 版本关联（可选，执行时使用）
    android_version_id = Column(BigInteger, ForeignKey("app_version.id"), comment="Android版本")
    ios_version_id = Column(BigInteger, ForeignKey("app_version.id"), comment="iOS版本")
    web_version_id = Column(BigInteger, ForeignKey("app_version.id"), nullable=True, comment="Web站点环境版本")
    
    status = Column(Enum(TestPlanStatusEnum), default=TestPlanStatusEnum.draft)
    trigger_type = Column(Enum(TestPlanTriggerEnum), default=TestPlanTriggerEnum.manual)
    
    # 筛选条件（JSON存储，支持按模块、标签、等级等筛选）
    filter_criteria = Column(JSON)
    
    # 执行配置
    retry_count = Column(Integer, default=0)
    timeout_minutes = Column(Integer, default=60)
    
    # 定时执行配置
    schedule_cron = Column(String(100))
    schedule_enabled = Column(Integer, default=0, index=True, comment="定时任务开关：0=关闭，1=开启")
    last_executed_at = Column(DateTime, comment="上次定时执行时间，用于防止重复执行")
    
    # 飞书Webhook通知
    feishu_webhook = Column(String(500), comment="飞书Webhook地址")
    
    created_by = Column(String(100))
    updated_by = Column(String(100), comment="更新人")
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())
    
    app = relationship("App", back_populates="test_plans")
    android_version = relationship("AppVersion", foreign_keys=[android_version_id])
    ios_version = relationship("AppVersion", foreign_keys=[ios_version_id])
    web_version = relationship("AppVersion", foreign_keys=[web_version_id])
    test_cases = relationship("TestCase", secondary=test_plan_cases, back_populates="test_plans")
    test_suites = relationship("TestSuite", secondary=test_plan_suites, back_populates="test_plans")
    devices = relationship("Device", secondary=test_plan_devices, backref="test_plans")
    executions = relationship("TestPlanExecution", back_populates="test_plan", cascade="all, delete-orphan")


class TestPlanExecution(Base):
    """测试计划执行记录表"""
    __tablename__ = "test_plan_execution"
    
    id = Column(BigInteger, primary_key=True, autoincrement=True)
    test_plan_id = Column(BigInteger, ForeignKey("test_plan.id"), nullable=False)
    
    status = Column(Enum(TestPlanStatusEnum), default=TestPlanStatusEnum.running)
    trigger_type = Column(Enum(TestPlanTriggerEnum), default=TestPlanTriggerEnum.manual)
    execution_mode = Column(String(20), default="ai", server_default="ai", nullable=False, comment="执行方式：ai/script")
    
    # 统计信息
    total_cases = Column(Integer, default=0)
    passed_cases = Column(Integer, default=0)
    failed_cases = Column(Integer, default=0)
    skipped_cases = Column(Integer, default=0)
    
    total_devices = Column(Integer, default=0)
    
    # 未执行的设备（离线/繁忙等原因）
    # 格式: [{"device_id": 1, "device_name": "xxx", "reason": "offline/busy"}]
    skipped_devices = Column(JSON, comment="未执行的设备列表及原因")
    
    started_at = Column(DateTime)
    finished_at = Column(DateTime)
    created_by = Column(String(100))
    created_at = Column(DateTime, server_default=func.now())
    
    test_plan = relationship("TestPlan", back_populates="executions")
    case_executions = relationship("Execution", back_populates="plan_execution")
