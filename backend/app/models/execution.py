from sqlalchemy import Column, BigInteger, String, Enum, DateTime, Text, Integer, ForeignKey, Boolean, JSON
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from app.database import Base
from app.enums import (
    AssertionStatusEnum,
    ExecutionModeEnum,
    ExecutionStatusEnum,
    StepPhaseEnum,
    StepStatusEnum,
    TriggerTypeEnum,
)


class Execution(Base):
    __tablename__ = "execution"
    
    id = Column(BigInteger, primary_key=True, autoincrement=True)
    test_case_id = Column(BigInteger, ForeignKey("test_case.id"), nullable=False, comment="测试用例ID")
    plan_execution_id = Column(BigInteger, ForeignKey("test_plan_execution.id"), comment="所属测试计划执行")
    # 执行时用例快照：历史报告不能依赖当前测试用例内容，否则用例更新后旧报告会漂移或丢失展示
    test_case_title_snapshot = Column(String(200), comment="执行时测试用例标题快照")
    test_case_description_snapshot = Column(Text, comment="执行时测试用例描述快照")
    test_case_module_snapshot = Column(String(100), comment="执行时测试用例模块名称快照")
    test_case_priority_snapshot = Column(String(20), comment="执行时测试用例优先级快照")
    planned_step_groups_snapshot = Column(JSON, comment="执行时计划步骤分组快照")
    # APP版本选择（执行时指定，可选）
    android_version_id = Column(BigInteger, ForeignKey("app_version.id"), nullable=True, comment="Android版本ID")
    ios_version_id = Column(BigInteger, ForeignKey("app_version.id"), nullable=True, comment="iOS版本ID")
    web_version_id = Column(BigInteger, ForeignKey("app_version.id"), nullable=True, comment="Web站点环境版本ID")
    # APP语言设置（执行时指定，可选）: "english" | "arabic"
    app_language = Column(String(20), nullable=True, comment="APP语言设置")
    # APP默认语言（安装后默认语言）: "chinese" | "english" | "arabic"
    app_default_language = Column(String(20), nullable=True, comment="APP安装后默认语言")
    is_debug_mode = Column(Boolean, default=False, server_default="0", nullable=False, comment="是否为调试执行")
    execution_mode = Column(String(20), default=ExecutionModeEnum.ai.value, server_default=ExecutionModeEnum.ai.value, nullable=False, comment="执行方式：ai/script")
    rerun_batch_id = Column(String(36), nullable=True, index=True, comment="当前失败重试批次ID")
    trigger_type = Column(Enum(TriggerTypeEnum), default=TriggerTypeEnum.manual)
    status = Column(Enum(ExecutionStatusEnum), default=ExecutionStatusEnum.pending)
    created_at = Column(DateTime, server_default=func.now())
    started_at = Column(DateTime)
    finished_at = Column(DateTime)
    log_path = Column(String(255))
    created_by = Column(String(100), comment="创建人用户名")
    
    test_case = relationship("TestCase", back_populates="executions")
    android_version = relationship("AppVersion", foreign_keys=[android_version_id])
    ios_version = relationship("AppVersion", foreign_keys=[ios_version_id])
    web_version = relationship("AppVersion", foreign_keys=[web_version_id])
    plan_execution = relationship("TestPlanExecution", back_populates="case_executions")
    execution_devices = relationship("ExecutionDevice", back_populates="execution", cascade="all, delete-orphan")


class ExecutionDevice(Base):
    __tablename__ = "execution_device"
    
    id = Column(BigInteger, primary_key=True, autoincrement=True)
    execution_id = Column(BigInteger, ForeignKey("execution.id"), nullable=False)
    device_id = Column(BigInteger, ForeignKey("device.id"), nullable=False)
    status = Column(Enum(ExecutionStatusEnum), default=ExecutionStatusEnum.pending)
    celery_task_id = Column(String(255), comment="Celery任务ID，用于取消任务")
    last_error = Column(Text)
    action_trace = Column(JSON, nullable=True, comment="本次执行实际调用的结构化 Appium 动作")
    rerun_count = Column(Integer, default=0, server_default="0", nullable=True, comment="重跑次数，0表示原始执行")
    created_at = Column(DateTime, server_default=func.now())
    started_at = Column(DateTime)
    finished_at = Column(DateTime)
    
    execution = relationship("Execution", back_populates="execution_devices")
    device = relationship("Device", back_populates="execution_devices")
    step_results = relationship("ExecutionStepResult", back_populates="execution_device", cascade="all, delete-orphan")
    script_result = relationship("ScriptExecutionResult", back_populates="execution_device", uselist=False, cascade="all, delete-orphan")


class ScriptExecutionResult(Base):
    """单台设备执行已生成 pytest 脚本的结果。"""
    __tablename__ = "script_execution_result"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    execution_device_id = Column(BigInteger, ForeignKey("execution_device.id", ondelete="CASCADE"), nullable=False, unique=True, index=True)
    platform = Column(String(20), nullable=False)
    script_key = Column(String(500), nullable=False)
    script_source_execution_id = Column(BigInteger, nullable=False)
    script_format_version = Column(Integer, nullable=False)
    script_sha256 = Column(String(64), nullable=True)
    runtime_overrides = Column(JSON, nullable=True)
    pytest_exit_code = Column(Integer, nullable=True)
    stdout = Column(Text, nullable=True)
    stderr = Column(Text, nullable=True)
    output_truncated = Column(Boolean, default=False, server_default="0", nullable=False)
    process_pid = Column(Integer, nullable=True)
    process_group_id = Column(Integer, nullable=True)
    started_at = Column(DateTime, nullable=True)
    finished_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, server_default=func.now())

    execution_device = relationship("ExecutionDevice", back_populates="script_result")



class ExecutionStepResult(Base):
    __tablename__ = "execution_step_result"
    
    id = Column(BigInteger, primary_key=True, autoincrement=True)
    execution_device_id = Column(BigInteger, ForeignKey("execution_device.id"), nullable=False)
    # nullable=True: 步骤被更新删除后，设为 NULL，但历史执行结果不会被清除
    test_step_id = Column(BigInteger, ForeignKey("test_step.id", ondelete="SET NULL"), nullable=True)
    step_order = Column(Integer, nullable=False)
    status = Column(Enum(StepStatusEnum), default=StepStatusEnum.pending)
    error_message = Column(Text)
    from_cache = Column(Boolean, default=False)
    duration_ms = Column(Integer)
    
    # 步骤内容快照（执行时将步骤内容存入快照，防止步骤被修改/删除后历史记录丢失）
    step_action_snapshot = Column(Text, comment="执行时步骤操作内容快照")
    step_expected_snapshot = Column(Text, comment="执行时期望结果快照")
    
    # AI指令信息
    ai_instruction = Column(Text, comment="AI生成的指令描述")
    ai_confidence = Column(Integer, comment="AI置信度（0-100）")
    ai_reasoning = Column(Text, comment="AI推理过程")
    
    main_screenshot_path = Column(String(255))
    extra_screenshots = Column(JSON)
    
    assertion_status = Column(Enum(AssertionStatusEnum), default=AssertionStatusEnum.not_applicable)
    assertion_total = Column(Integer, default=0)
    assertion_passed = Column(Integer, default=0)
    assertion_failed = Column(Integer, default=0)
    assertion_summary = Column(JSON)
    
    # 步骤阶段：区分前置条件/主体步骤/后置条件
    # DEFAULT 'main' 保证旧数据自动填充为 main
    phase = Column(String(30), default=StepPhaseEnum.main, server_default="main", comment="步骤阶段")
    # 前置/后置引用用例来源（nullable，旧数据为 NULL）
    ref_case_id = Column(BigInteger, nullable=True, comment="引用用例来源ID")
    ref_case_title = Column(String(200), nullable=True, comment="引用用例标题快照")
    
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())
    
    execution_device = relationship("ExecutionDevice", back_populates="step_results")
    test_step = relationship("TestStep", back_populates="step_results")
