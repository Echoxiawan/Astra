"""
执行相关 Repository

提供执行记录的数据访问层
"""
from typing import Optional, List
from datetime import datetime
from sqlalchemy.orm import Session

from app.repositories.base import BaseRepository
from app.models.execution import (
    Execution, ExecutionDevice, ExecutionStepResult,
    ExecutionStatusEnum
)
from app.models.device import Device


class ExecutionRepository(BaseRepository[Execution]):
    """执行记录 Repository"""
    
    def __init__(self, db: Session):
        super().__init__(db, Execution)
    
    def get_by_test_case(
        self,
        test_case_id: int,
        skip: int = 0,
        limit: int = 20
    ) -> List[Execution]:
        """根据测试用例获取执行记录"""
        return (
            self.db.query(Execution)
            .filter(Execution.test_case_id == test_case_id)
            .order_by(Execution.created_at.desc())
            .offset(skip)
            .limit(limit)
            .all()
        )
    
    def get_by_plan_execution(self, plan_execution_id: int) -> List[Execution]:
        """根据测试计划执行获取用例执行记录"""
        return (
            self.db.query(Execution)
            .filter(Execution.plan_execution_id == plan_execution_id)
            .order_by(Execution.id)
            .all()
        )
    
    def update_status(
        self,
        execution_id: int,
        status: ExecutionStatusEnum,
        finished_at: Optional[datetime] = None
    ) -> Optional[Execution]:
        """更新执行状态"""
        execution = self.get_by_id(execution_id)
        if execution:
            execution.status = status
            if finished_at:
                execution.finished_at = finished_at
            self.db.commit()
        return execution


class ExecutionDeviceRepository(BaseRepository[ExecutionDevice]):
    """执行设备 Repository"""
    
    def __init__(self, db: Session):
        super().__init__(db, ExecutionDevice)
    
    def get_by_execution(self, execution_id: int) -> List[ExecutionDevice]:
        """获取执行的所有设备记录"""
        return (
            self.db.query(ExecutionDevice)
            .filter(ExecutionDevice.execution_id == execution_id)
            .all()
        )
    
    def get_with_device(self, execution_device_id: int) -> Optional[ExecutionDevice]:
        """获取执行设备记录并加载设备信息"""
        return (
            self.db.query(ExecutionDevice)
            .filter(ExecutionDevice.id == execution_device_id)
            .first()
        )
    
    def update_status(
        self,
        execution_device_id: int,
        status: str,
        error: Optional[str] = None,
        finished_at: Optional[datetime] = None
    ) -> Optional[ExecutionDevice]:
        """更新执行设备状态"""
        exec_device = self.get_by_id(execution_device_id)
        if exec_device:
            exec_device.status = status
            if error is not None:
                exec_device.last_error = error
            if finished_at:
                exec_device.finished_at = finished_at
            self.db.commit()
        return exec_device
    
    def release_device(self, execution_device_id: int) -> None:
        """释放设备（将 busy 设为 False）"""
        exec_device = self.get_by_id(execution_device_id)
        if exec_device and exec_device.device:
            exec_device.device.busy = False
            self.db.commit()


class ExecutionStepResultRepository(BaseRepository[ExecutionStepResult]):
    """步骤执行结果 Repository"""
    
    def __init__(self, db: Session):
        super().__init__(db, ExecutionStepResult)
    
    def get_by_execution_device(
        self,
        execution_device_id: int
    ) -> List[ExecutionStepResult]:
        """获取设备执行的所有步骤结果"""
        return (
            self.db.query(ExecutionStepResult)
            .filter(ExecutionStepResult.execution_device_id == execution_device_id)
            .order_by(ExecutionStepResult.step_order)
            .all()
        )
    
    def create_pending(
        self,
        execution_device_id: int,
        test_step_id: int,
        step_order: int
    ) -> ExecutionStepResult:
        """创建待执行的步骤结果"""
        step_result = ExecutionStepResult(
            execution_device_id=execution_device_id,
            test_step_id=test_step_id,
            step_order=step_order,
            status="pending"
        )
        self.db.add(step_result)
        self.db.commit()
        self.db.refresh(step_result)
        return step_result
    
    def create_skipped(
        self,
        execution_device_id: int,
        test_step_id: int,
        step_order: int
    ) -> ExecutionStepResult:
        """创建跳过的步骤结果"""
        step_result = ExecutionStepResult(
            execution_device_id=execution_device_id,
            test_step_id=test_step_id,
            step_order=step_order,
            status="skipped"
        )
        self.db.add(step_result)
        return step_result
