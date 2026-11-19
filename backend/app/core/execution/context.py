from typing import Optional, Any, Dict, List
from sqlalchemy.orm import Session
from app.models.device import Device
from app.models.app import App
from app.models.test_case import TestCase
from app.models.execution import Execution, ExecutionDevice
from logging import Logger

class ExecutionContext:
    """包含了测试执行过程中的所有上下文信息"""
    def __init__(self, db: Session, execution_device_id: int):
        self.db = db
        self.execution_device_id = execution_device_id
        
        # 数据库模型对象
        self.exec_device: Optional[ExecutionDevice] = None
        self.device: Optional[Device] = None
        self.execution: Optional[Execution] = None
        self.test_case: Optional[TestCase] = None
        self.app: Optional[App] = None
        
        # 运行时对象
        self.logger: Optional[Logger] = None
        
        # Appium 相关（由 SessionManager 管理，但此处持有引用方便访问）
        self.driver = None  # AppDriver
        self.executor = None  # ActionExecutor
        self.action_trace: List[Dict[str, Any]] = []
        self.action_trace_context: Dict[str, Any] = {
            "phase": "system_precondition",
            "step_order": None,
            "step_action": None,
        }
        
        # 辅助服务
        self.popup_detector = None
