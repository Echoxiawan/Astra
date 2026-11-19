from app.models.execution import ExecutionStepResult
from app.services.redis_pubsub import get_redis_pubsub
from app.core.execution.context import ExecutionContext

class ExecutionReporter:
    """负责执行状态的上报和推送"""
    
    def __init__(self, ctx: ExecutionContext):
        self.ctx = ctx
        self.redis_pubsub = get_redis_pubsub()

    def publish_step_update(self, step_result: ExecutionStepResult) -> None:
        """推送步骤状态更新到前端"""
        try:
            self.redis_pubsub.publish_execution_update(
                execution_id=self.ctx.execution.id,
                data={
                    "type": "step_update",
                    "execution_device_id": step_result.execution_device_id,
                    "step_id": step_result.id,
                    "test_step_id": step_result.test_step_id,
                    "step_order": step_result.step_order,
                    "status": step_result.status,
                    "error_message": step_result.error_message,
                    "duration_ms": step_result.duration_ms,
                    "main_screenshot_path": step_result.main_screenshot_path,
                    "from_cache": step_result.from_cache
                }
            )
        except Exception as e:
            if self.ctx.logger:
                self.ctx.logger.warning(f"推送步骤更新失败: {e}")
