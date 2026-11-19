from pydantic import BaseModel
from typing import Optional, List
from datetime import datetime
from enum import Enum


class AssertionTypeEnum(str, Enum):
    """断言类型枚举"""
    element_exists = "element_exists"
    element_not_exists = "element_not_exists"
    element_text_equals = "element_text_equals"
    element_text_contains = "element_text_contains"
    element_visible = "element_visible"
    element_enabled = "element_enabled"
    element_attribute_equals = "element_attribute_equals"
    element_attribute_contains = "element_attribute_contains"
    page_contains_text = "page_contains_text"
    page_not_contains_text = "page_not_contains_text"
    toast_message = "toast_message"
    ai_verify = "ai_verify"
    image_match = "image_match"  # 图片匹配断言


class AssertionStatusEnum(str, Enum):
    pending = "pending"
    passed = "passed"
    failed = "failed"
    skipped = "skipped"
    error = "error"


class AssertionBase(BaseModel):
    assertion_type: AssertionTypeEnum
    assertion_order: int = 1
    locator_strategy: Optional[str] = None
    locator_value: Optional[str] = None
    expected_value: Optional[str] = None
    attribute_name: Optional[str] = None
    timeout_seconds: int = 10
    description: Optional[str] = None


class AssertionCreate(AssertionBase):
    pass


class AssertionUpdate(BaseModel):
    assertion_type: Optional[AssertionTypeEnum] = None
    assertion_order: Optional[int] = None
    locator_strategy: Optional[str] = None
    locator_value: Optional[str] = None
    expected_value: Optional[str] = None
    attribute_name: Optional[str] = None
    timeout_seconds: Optional[int] = None
    description: Optional[str] = None


class AssertionResponse(AssertionBase):
    id: int
    test_step_id: int
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    
    class Config:
        from_attributes = True


class AssertionResultResponse(BaseModel):
    id: int
    assertion_id: int
    assertion_order: int
    assertion_type: AssertionTypeEnum
    status: AssertionStatusEnum
    expected_value: Optional[str] = None
    actual_value: Optional[str] = None
    error_message: Optional[str] = None
    duration_ms: Optional[int] = None
    screenshot_path: Optional[str] = None
    description: Optional[str] = None
    
    class Config:
        from_attributes = True


class AssertionExecutionResult(BaseModel):
    assertion_id: Optional[int] = None
    assertion_type: AssertionTypeEnum
    passed: bool
    expected_value: Optional[str] = None
    actual_value: Optional[str] = None
    error_message: Optional[str] = None
    duration_ms: int = 0
