from datetime import datetime
from app.models.execution import Execution, ExecutionDevice
from app.core.logger import get_device_logger
from app.core.execution.context import ExecutionContext
from app.enums import (
    EXECUTION_STATUS_CANCELLED,
    EXECUTION_STATUS_PENDING,
    EXECUTION_STATUS_RUNNING,
)


class ExecutionCancelled(Exception):
    """执行已被外部取消。"""


class ExecutionLoader:
    """负责加载执行上下文所需的数据"""
    
    @staticmethod
    def load(ctx: ExecutionContext) -> None:
        """加载执行上下文（设备、测试用例等）并更新初始状态"""
        # 只对当前 exec_device 进行刷新，避免 expunge_all 清空已预加载的关联对象
        # （原 expunge_all 会导致 suite 前置条件等关联数据在 Celery worker 内失效）
        ctx.exec_device = ctx.db.query(ExecutionDevice).filter(
            ExecutionDevice.id == ctx.execution_device_id
        ).first()
        
        if not ctx.exec_device:
            raise ValueError(f"ExecutionDevice {ctx.execution_device_id} not found")
        
        ctx.device = ctx.exec_device.device
        execution_id = ctx.exec_device.execution_id
        
        ctx.execution = ctx.db.query(Execution).filter(
            Execution.id == execution_id
        ).first()
        
        if not ctx.execution:
            raise ValueError(f"Execution {execution_id} not found")
        
        ctx.test_case = ctx.execution.test_case
        ctx.app = ctx.test_case.app if ctx.test_case else None

        # ---- 竞态保护：在写 running 之前检查是否已被取消 ----
        # 场景：execute_test_on_device 做完预检查后用户立刻取消，
        # cancel API 会把 exec_device.status 设为 cancelled；
        # 此时若无此检查，load() 会把状态"复活"为 running。
        if ctx.exec_device.status == EXECUTION_STATUS_CANCELLED:
            raise ExecutionCancelled(
                f"ExecutionDevice {ctx.execution_device_id} 已被取消，拒绝启动执行"
            )

        # 标记为运行中
        ctx.exec_device.status = EXECUTION_STATUS_RUNNING
        ctx.exec_device.started_at = ctx.exec_device.started_at or datetime.now()

        if ctx.execution.status == EXECUTION_STATUS_PENDING:
            ctx.execution.status = EXECUTION_STATUS_RUNNING
            ctx.execution.started_at = datetime.now()

        # 确保设备标记为繁忙（防止并发）
        ctx.device.busy = True
        ctx.db.commit()

        
        # 创建带设备标识的 logger
        ctx.logger = get_device_logger(ctx.device.name, ctx.device.udid, execution_id=str(ctx.execution.id))
