from pydantic import BaseModel
from typing import Optional, List
from datetime import datetime


class DeviceInfo(BaseModel):
    id: int
    name: str
    platform: str


class StepDeviceResult(BaseModel):
    device_id: int
    status: str
    error_message: Optional[str] = None
    screenshot_urls: List[str] = []


class StepRow(BaseModel):
    step_id: int
    step_order: int
    step_text: str
    results: List[StepDeviceResult]


class TestCaseMatrix(BaseModel):
    id: int
    name: str
    rows: List[StepRow]


class ExecutionMatrixResponse(BaseModel):
    execution_id: int
    devices: List[DeviceInfo]
    test_cases: List[TestCaseMatrix]


class ExecutionSummary(BaseModel):
    execution_id: int
    total_steps: int
    passed_steps: int
    failed_steps: int
    skipped_steps: int
    pass_rate: float
    device_stats: List[dict]
    created_by: Optional[str] = None
