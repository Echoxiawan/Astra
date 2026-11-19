from pydantic import BaseModel, Field, field_validator, model_validator
from typing import Optional, List, Dict, Any
from datetime import datetime
from enum import Enum




class TestCaseStatusEnum(str, Enum):
    draft = "draft"
    active = "active"
    skipped = "skipped"
    deprecated = "deprecated"
    archived = "archived"


class TestCasePriorityEnum(str, Enum):
    P0 = "P0"
    P1 = "P1"
    P2 = "P2"
    P3 = "P3"
    P4 = "P4"


class TestStepBase(BaseModel):
    step_order: int
    action: str = Field(..., description="操作步骤（自然语言描述）")
    expected_result: Optional[str] = None
    expected_image_url: Optional[str] = Field(None, description="期望结果截图URL（OSS）")
    test_data: Optional[Dict[str, Any]] = None


class TestStepCreate(TestStepBase):
    pass


class TestStepUpdate(BaseModel):
    step_order: Optional[int] = None
    action: Optional[str] = None
    expected_result: Optional[str] = None
    expected_image_url: Optional[str] = None
    test_data: Optional[Dict[str, Any]] = None


class TestStepResponse(TestStepBase):
    id: int
    test_case_id: int
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    
    class Config:
        from_attributes = True


class ModuleSimple(BaseModel):
    id: int
    name: str
    code: Optional[str] = None
    
    class Config:
        from_attributes = True


class TestCaseBase(BaseModel):
    title: str = Field(..., description="用例标题")
    description: Optional[str] = None
    app_id: Optional[int] = None
    module_id: Optional[int] = Field(None, description="所属业务模块ID")
    priority: TestCasePriorityEnum = TestCasePriorityEnum.P2
    status: TestCaseStatusEnum = TestCaseStatusEnum.active
    preconditions: Optional[str] = Field(None, description="前置条件")
    postconditions: Optional[str] = Field(None, description="后置条件")
    tags: Optional[List[str]] = Field(default_factory=list, description="标签")


class TestCaseCreate(TestCaseBase):
    steps: List[TestStepCreate] = []
    created_by: Optional[str] = None


class TestCaseUpdate(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    app_id: Optional[int] = None
    module_id: Optional[int] = None
    priority: Optional[TestCasePriorityEnum] = None
    status: Optional[TestCaseStatusEnum] = None
    preconditions: Optional[str] = None
    postconditions: Optional[str] = None
    tags: Optional[List[str]] = None
    steps: Optional[List[TestStepCreate]] = None
    updated_by: Optional[str] = None


class TestCaseResponse(TestCaseBase):
    id: int
    module: Optional[ModuleSimple] = None
    created_by: Optional[str] = None
    updated_by: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    system_preconditions: Optional[Dict[str, Any]] = None
    appium_scripts: Optional[Dict[str, Dict[str, Any]]] = None
    # 导入脚本单独存储；只用于合并出对外可见的脚本视图，不对外暴露原始字段
    imported_appium_scripts: Optional[Dict[str, Dict[str, Any]]] = Field(
        default=None, exclude=True
    )
    steps: List[TestStepResponse] = []

    @field_validator("appium_scripts", mode="before")
    @classmethod
    def filter_executable_appium_scripts(cls, value):
        # 延迟导入以保持 schema 与服务初始化顺序解耦。脚本版本兼容规则只在
        # 后端服务中维护，所有测试用例响应在序列化前统一过滤。
        from app.services.appium_script_service import executable_script_variants_map

        return executable_script_variants_map(value)

    @model_validator(mode="after")
    def merge_imported_appium_scripts(self):
        """对外统一呈现“导入优先 + 生成共存”的有效脚本视图。"""
        from app.services.appium_script_service import (
            executable_script_variants_map,
            merge_appium_scripts,
        )

        if self.imported_appium_scripts:
            merged = merge_appium_scripts(
                self.appium_scripts,
                executable_script_variants_map(self.imported_appium_scripts),
            )
            self.appium_scripts = executable_script_variants_map(merged)
        return self
    
    class Config:
        from_attributes = True


class AppiumScriptImportRequest(BaseModel):
    """导入外部脚本：前端已完成 PLAN → CASE 转换，这里只接收 CASE。"""
    platform: str = Field(..., description="android / ios")
    language: str = Field(..., description="测试目标语言，必填")
    case: Dict[str, Any] = Field(..., description="平台 CASE（steps/actions）")
    filename: Optional[str] = None


class TestCaseListResponse(BaseModel):
    items: List[TestCaseResponse]
    total: int
