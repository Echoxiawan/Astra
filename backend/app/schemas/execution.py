from pydantic import BaseModel, Field, field_validator
from typing import Optional, List, Any, Dict
from datetime import datetime
from app.enums import ExecutionModeEnum, TriggerTypeEnum, ExecutionStatusEnum, StepStatusEnum
from app.constants import normalize_target_language


class ExecutionRequestBase(BaseModel):
    test_case_id: int
    device_ids: List[int] = []
    group_ids: List[int] = []
    tag_ids: List[int] = []
    select_all: bool = False
    platform_filter: Optional[str] = None  # ios / android / web
    # APP/站点版本选择（可选）
    android_version_id: Optional[int] = None
    ios_version_id: Optional[int] = None
    web_version_id: Optional[int] = None
    # APP语言设置（可选）: "english" | "arabic"
    app_language: str = "english"
    # APP默认语言（安装后默认语言）: "chinese" | "english" | "arabic"
    app_default_language: Optional[str] = None
    trigger_type: TriggerTypeEnum = TriggerTypeEnum.manual
    created_by: Optional[int] = None

    @field_validator("app_language", mode="before")
    @classmethod
    def normalize_app_language(cls, value):
        return normalize_target_language(value)


class ExecutionCreate(ExecutionRequestBase):
    # 临时执行状态，不落库
    is_debug_mode: bool = False


class ScriptExecutionCreate(ExecutionRequestBase):
    """脚本执行复用普通执行参数，但不支持 AI 调试模式。"""


class ScriptExecutionResultResponse(BaseModel):
    platform: str
    script_key: str
    script_source_execution_id: int
    script_format_version: int
    script_sha256: Optional[str] = None
    runtime_overrides: Optional[Dict[str, Any]] = None
    pytest_exit_code: Optional[int] = None
    stdout: Optional[str] = None
    stderr: Optional[str] = None
    output_truncated: bool = False
    started_at: Optional[datetime] = None
    finished_at: Optional[datetime] = None

    class Config:
        from_attributes = True


class ExecutionDeviceResponse(BaseModel):
    id: int
    execution_id: int
    device_id: int
    device_name: Optional[str] = None
    device_platform: Optional[str] = None
    status: ExecutionStatusEnum
    last_error: Optional[str] = None
    started_at: Optional[datetime] = None
    finished_at: Optional[datetime] = None
    script_result: Optional[ScriptExecutionResultResponse] = None
    
    class Config:
        from_attributes = True


class ExecutionStepResultResponse(BaseModel):
    id: int
    execution_device_id: int
    # 步骤更新后 test_step_id 会被置 NULL，必须为 Optional
    test_step_id: Optional[int] = None
    step_order: int
    status: StepStatusEnum
    error_message: Optional[str] = None
    from_cache: bool
    ai_instruction: Optional[str] = None
    ai_confidence: Optional[int] = None
    ai_reasoning: Optional[str] = None
    duration_ms: Optional[int] = None
    main_screenshot_path: Optional[str] = None
    extra_screenshots: Optional[List[str]] = None
    created_at: Optional[datetime] = None
    # 步骤内容快照：步骤被更新后 test_step 关联为 NULL，
    # 通过快照字段保证历史报告中的步骤描述始终可读
    step_action: Optional[str] = None
    step_expected: Optional[str] = None
    expected_image_url: Optional[str] = None
    # 步骤阶段——区分前置条件/主体步骤/后置条件（Optional，旧数据默认 main）
    phase: Optional[str] = "main"
    # 前置/后置引用用例信息（Optional，旧数据为 None）
    ref_case_id: Optional[int] = None
    ref_case_title: Optional[str] = None

    @classmethod
    def from_orm_with_snapshot(cls, obj: Any) -> "ExecutionStepResultResponse":
        """将 ORM 对象序列化，优先从快照字段读取步骤内容，降级读关联 TestStep。
        使用 getattr 安全读取新字段，兼容 DB 列尚未刷新的场景。"""
        data = {
            "id": obj.id,
            "execution_device_id": obj.execution_device_id,
            "test_step_id": obj.test_step_id,
            "step_order": obj.step_order,
            "status": obj.status,
            "error_message": obj.error_message,
            "from_cache": obj.from_cache,
            "ai_instruction": obj.ai_instruction,
            "ai_confidence": obj.ai_confidence,
            "ai_reasoning": obj.ai_reasoning,
            "duration_ms": obj.duration_ms,
            "main_screenshot_path": obj.main_screenshot_path,
            "extra_screenshots": obj.extra_screenshots,
            "created_at": obj.created_at,
            # 优先快照，降级读关联 TestStep（兼容迁移前的旧数据）
            "step_action": obj.step_action_snapshot or (obj.test_step.action if obj.test_step else None),
            "step_expected": obj.step_expected_snapshot or (obj.test_step.expected_result if obj.test_step else None),
            "expected_image_url": obj.test_step.expected_image_url if obj.test_step else None,
            # 安全读取新字段，字段不存在时使用默认值（兼容旧数据）
            "phase": getattr(obj, 'phase', 'main') or 'main',
            "ref_case_id": getattr(obj, 'ref_case_id', None),
            "ref_case_title": getattr(obj, 'ref_case_title', None),
        }
        return cls(**data)

    class Config:
        from_attributes = True


class PlannedExecutionStepResponse(BaseModel):
    id: Optional[int] = None
    execution_device_id: Optional[int] = None
    test_step_id: Optional[int] = None
    step_order: int
    status: StepStatusEnum = StepStatusEnum.pending
    error_message: Optional[str] = None
    from_cache: bool = False
    duration_ms: Optional[int] = None
    main_screenshot_path: Optional[str] = None
    step_action: Optional[str] = None
    step_expected: Optional[str] = None
    expected_image_url: Optional[str] = None
    phase: str
    ref_case_id: Optional[int] = None
    ref_case_title: Optional[str] = None


class PlannedExecutionStepGroupsResponse(BaseModel):
    suite_precondition: List[PlannedExecutionStepResponse] = Field(default_factory=list)
    case_precondition: List[PlannedExecutionStepResponse] = Field(default_factory=list)
    main: List[PlannedExecutionStepResponse] = Field(default_factory=list)
    postcondition: List[PlannedExecutionStepResponse] = Field(default_factory=list)



class ExecutionResponse(BaseModel):
    id: int
    test_case_id: int
    plan_execution_id: Optional[int] = None
    execution_mode: ExecutionModeEnum = ExecutionModeEnum.ai
    test_case_name: Optional[str] = None
    test_case_module: Optional[str] = None
    test_case_title_snapshot: Optional[str] = None
    test_case_description_snapshot: Optional[str] = None
    test_case_preconditions: Optional[str] = None
    test_case_postconditions: Optional[str] = None
    test_case_module_snapshot: Optional[str] = None
    test_case_priority_snapshot: Optional[str] = None
    trigger_type: TriggerTypeEnum
    status: ExecutionStatusEnum
    created_at: Optional[datetime] = None
    started_at: Optional[datetime] = None
    finished_at: Optional[datetime] = None
    log_path: Optional[str] = None
    created_by: Optional[str] = None
    execution_devices: List[ExecutionDeviceResponse] = []
    # APP详情字段（分平台）
    app_name: Optional[str] = None
    android_version_name: Optional[str] = None
    android_bundle_id: Optional[str] = None
    ios_version_name: Optional[str] = None
    ios_bundle_id: Optional[str] = None
    web_version_name: Optional[str] = None
    web_bundle_id: Optional[str] = None
    app_language: Optional[str] = None
    app_default_language: Optional[str] = None
    # 当前测试用例按平台保存的最新可下载 Appium 脚本元数据
    appium_scripts: Optional[Dict[str, Dict[str, Any]]] = None
    
    # 临时执行状态
    is_debug_mode: bool = False
    planned_step_groups: PlannedExecutionStepGroupsResponse = Field(default_factory=PlannedExecutionStepGroupsResponse)
    
    class Config:
        from_attributes = True


class ExecutionListResponse(BaseModel):
    items: List[ExecutionResponse]
    total: int


class ExecutionDetailResponse(ExecutionResponse):
    pass
