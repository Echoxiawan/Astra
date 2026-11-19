from sqlalchemy.orm import Session
from typing import Dict, List, Any

from app.models.device import Device
from app.models.test_case import TestCase, TestStep
from app.models.execution import Execution, ExecutionDevice, ExecutionStepResult
from app.schemas.report import (
    ExecutionMatrixResponse, DeviceInfo, TestCaseMatrix, StepRow, StepDeviceResult,
    ExecutionSummary
)
from app.services.screenshot_service import ScreenshotService


class ReportService:
    def __init__(self, db: Session):
        self.db = db
        self.screenshot_service = ScreenshotService()
    
    def get_execution_matrix(self, execution_id: int, device_ids: List[int] = None) -> ExecutionMatrixResponse:
        """获取执行矩阵报告，支持按设备过滤"""
        execution = self.db.query(Execution).filter(Execution.id == execution_id).first()
        if not execution:
            raise ValueError("Execution not found")
        
        test_case = self.db.query(TestCase).filter(
            TestCase.id == execution.test_case_id
        ).first()
        if not test_case:
            raise ValueError("Test case not found")
        
        devices_info = []
        device_exec_map = {}
        
        for exec_device in execution.execution_devices:
            # 如果指定了设备ID列表，则过滤
            if device_ids and exec_device.device_id not in device_ids:
                continue
                
            device = self.db.query(Device).filter(Device.id == exec_device.device_id).first()
            if device:
                devices_info.append(DeviceInfo(
                    id=device.id,
                    name=device.name,
                    platform=device.platform.value
                ))
                device_exec_map[device.id] = exec_device.id
        
        steps = self.db.query(TestStep).filter(
            TestStep.test_case_id == test_case.id
        ).order_by(TestStep.step_order).all()
        
        rows = []
        for step in steps:
            results = []
            for device_info in devices_info:
                exec_device_id = device_exec_map.get(device_info.id)
                step_result = None
                if exec_device_id:
                    step_result = self.db.query(ExecutionStepResult).filter(
                        ExecutionStepResult.execution_device_id == exec_device_id,
                        ExecutionStepResult.test_step_id == step.id
                    ).first()
                
                screenshot_urls = []
                if step_result:
                    if step_result.main_screenshot_path:
                        screenshot_urls.append(
                            self.screenshot_service.get_screenshot_url(step_result.main_screenshot_path)
                        )
                    if step_result.extra_screenshots:
                        for path in step_result.extra_screenshots:
                            screenshot_urls.append(
                                self.screenshot_service.get_screenshot_url(path)
                            )
                
                results.append(StepDeviceResult(
                    device_id=device_info.id,
                    status=step_result.status.value if step_result else "pending",
                    error_message=step_result.error_message if step_result else None,
                    screenshot_urls=screenshot_urls
                ))
            
            rows.append(StepRow(
                step_id=step.id,
                step_order=step.step_order,
                step_text=step.action,
                results=results
            ))
        
        test_case_matrix = TestCaseMatrix(
            id=test_case.id,
            name=test_case.title,
            rows=rows
        )
        
        return ExecutionMatrixResponse(
            execution_id=execution_id,
            devices=devices_info,
            test_cases=[test_case_matrix]
        )
    
    def get_execution_summary(self, execution_id: int, device_ids: List[int] = None) -> ExecutionSummary:
        """获取执行摘要报告，支持按设备过滤"""
        execution = self.db.query(Execution).filter(Execution.id == execution_id).first()
        if not execution:
            raise ValueError("Execution not found")
        
        total_steps = 0
        passed_steps = 0
        failed_steps = 0
        skipped_steps = 0
        device_stats = []
        
        for exec_device in execution.execution_devices:
            # 如果指定了设备ID列表，则过滤
            if device_ids and exec_device.device_id not in device_ids:
                continue
                
            device = self.db.query(Device).filter(Device.id == exec_device.device_id).first()
            
            results = self.db.query(ExecutionStepResult).filter(
                ExecutionStepResult.execution_device_id == exec_device.id
            ).all()
            
            device_passed = 0
            device_failed = 0
            device_skipped = 0
            
            for result in results:
                total_steps += 1
                if result.status.value == "success":
                    passed_steps += 1
                    device_passed += 1
                elif result.status.value == "failed":
                    failed_steps += 1
                    device_failed += 1
                elif result.status.value == "skipped":
                    skipped_steps += 1
                    device_skipped += 1
            
            device_total = device_passed + device_failed + device_skipped
            device_stats.append({
                "device_id": exec_device.device_id,
                "device_name": device.name if device else "Unknown",
                "platform": device.platform.value if device else "unknown",
                "status": exec_device.status.value,
                "total": device_total,
                "passed": device_passed,
                "failed": device_failed,
                "skipped": device_skipped,
                "pass_rate": round(device_passed / device_total * 100, 2) if device_total > 0 else 0
            })
        
        pass_rate = round(passed_steps / total_steps * 100, 2) if total_steps > 0 else 0
        
        return ExecutionSummary(
            execution_id=execution_id,
            total_steps=total_steps,
            passed_steps=passed_steps,
            failed_steps=failed_steps,
            skipped_steps=skipped_steps,
            pass_rate=pass_rate,
            device_stats=device_stats,
            created_by=execution.created_by,
        )
