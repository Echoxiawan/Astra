from pydantic import BaseModel, Field, field_validator
from typing import Optional, List, Dict, Any
from datetime import datetime
from enum import Enum
from app.constants import normalize_target_language


class TestPlanStatusEnum(str, Enum):
    draft = "draft"
    ready = "ready"
    running = "running"
    completed = "completed"
    cancelled = "cancelled"


class TestPlanTriggerEnum(str, Enum):
    manual = "manual"
    schedule = "schedule"
    api = "api"


class FilterCriteria(BaseModel):
    """测试计划筛选条件"""
    module_ids: Optional[List[int]] = None
    priority: Optional[List[str]] = None  # P0, P1, P2, P3, P4
    tags: Optional[List[str]] = None
    status: Optional[List[str]] = None
    case_ids: Optional[List[int]] = None  # 直接指定用例ID


class TestPlanBase(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    description: Optional[str] = None
    retry_count: int = Field(default=0, ge=0, le=3)
    timeout_minutes: int = Field(default=1440, ge=600)
    schedule_cron: Optional[str] = None


class TestPlanCreate(TestPlanBase):
    app_id: int
    filter_criteria: Optional[FilterCriteria] = None
    device_ids: List[int] = Field(default_factory=list)
    suite_ids: List[int] = Field(default_factory=list)
    case_ids: Optional[List[int]] = None
    android_version_id: Optional[int] = None
    ios_version_id: Optional[int] = None
    web_version_id: Optional[int] = None
    schedule_enabled: bool = False
    feishu_webhook: Optional[str] = None


class TestPlanUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=200)
    description: Optional[str] = None
    filter_criteria: Optional[FilterCriteria] = None
    device_ids: Optional[List[int]] = None
    suite_ids: Optional[List[int]] = None
    case_ids: Optional[List[int]] = None
    android_version_id: Optional[int] = None
    ios_version_id: Optional[int] = None
    web_version_id: Optional[int] = None
    retry_count: Optional[int] = Field(None, ge=0, le=3)
    timeout_minutes: Optional[int] = Field(None, ge=600)
    schedule_cron: Optional[str] = None
    schedule_enabled: Optional[bool] = None
    feishu_webhook: Optional[str] = None
    status: Optional[TestPlanStatusEnum] = None


class TestPlanResponse(TestPlanBase):
    id: int
    app_id: int
    status: TestPlanStatusEnum
    trigger_type: TestPlanTriggerEnum
    # 覆盖父类的 ge=600 约束：Response 负责读取 DB 数据，不能限制旧数据的合法性
    timeout_minutes: int = Field(default=1440, ge=1)
    filter_criteria: Optional[Dict[str, Any]] = None
    android_version_id: Optional[int] = None
    ios_version_id: Optional[int] = None
    web_version_id: Optional[int] = None
    android_version_name: Optional[str] = None
    ios_version_name: Optional[str] = None
    web_version_name: Optional[str] = None
    schedule_enabled: bool = False
    feishu_webhook: Optional[str] = None
    created_by: Optional[str] = None
    created_at: datetime
    updated_at: datetime
    suite_count: int = 0
    case_count: int = 0
    device_count: int = 0
    current_execution_id: Optional[int] = None  # status=running 时当前执行记录的 ID，用于取消
    
    class Config:
        from_attributes = True


class TestPlanDetailResponse(TestPlanResponse):
    device_ids: List[int] = []
    suite_ids: List[int] = []
    case_ids: List[int] = []
    android_version_id: Optional[int] = None
    ios_version_id: Optional[int] = None
    web_version_id: Optional[int] = None


class TestPlanExecutionResponse(BaseModel):
    id: int
    test_plan_id: int
    status: TestPlanStatusEnum
    trigger_type: TestPlanTriggerEnum
    execution_mode: str = "ai"
    total_cases: int
    passed_cases: int
    failed_cases: int
    skipped_cases: int
    total_devices: int
    started_at: Optional[datetime] = None
    finished_at: Optional[datetime] = None
    created_by: Optional[str] = None
    created_at: datetime
    
    class Config:
        from_attributes = True


class TestPlanExecuteRequest(BaseModel):
    trigger_type: TestPlanTriggerEnum = TestPlanTriggerEnum.manual
    created_by: Optional[str] = None
    # APP语言设置（可选）: "english" | "arabic"
    app_language: str = "english"
    # APP默认语言（可选）: "chinese" | "english" | "arabic"
    app_default_language: Optional[str] = None
    # 执行时动态选择的设备（空列表或全为默认值时回退到计划配置）
    device_ids: List[int] = Field(default_factory=list, description="指定设备ID列表")
    group_ids: List[int] = Field(default_factory=list, description="按分组选择设备")
    tag_ids: List[int] = Field(default_factory=list, description="按标签选择设备")
    select_all: bool = Field(default=False, description="选择所有在线设备")
    platform_filter: Optional[str] = Field(default=None, description="平台过滤: ios / android / web")
    # 执行时动态选择的APP/站点版本（None 时回退到计划配置）
    android_version_id: Optional[int] = Field(default=None, description="Android版本ID（覆盖计划配置）")
    ios_version_id: Optional[int] = Field(default=None, description="iOS版本ID（覆盖计划配置）")
    web_version_id: Optional[int] = Field(default=None, description="Web站点环境版本ID（覆盖计划配置）")

    @field_validator("app_language", mode="before")
    @classmethod
    def normalize_app_language(cls, value):
        return normalize_target_language(value)


class TestPlanScriptExecuteRequest(TestPlanExecuteRequest):
    """脚本执行与普通测试计划执行共用完全相同的下发参数。"""


class TestPlanRetryRequest(BaseModel):
    """测试计划失败设备结果重试请求。"""

    execution_device_ids: List[int] = Field(default_factory=list)
    retry_all_failed: bool = False

    @field_validator("execution_device_ids")
    @classmethod
    def validate_retry_targets(cls, value):
        if len(value) != len(set(value)):
            raise ValueError("重试目标不能重复")
        return value


class TestPlanRetryResponse(BaseModel):
    plan_execution_id: int
    accepted_count: int
    device_count: int
    execution_device_ids: List[int]
    status: str


class TestPlanListResponse(BaseModel):
    total: int
    items: List[TestPlanResponse]
