"""报告的执行起止时间只反映首次正式执行，重试不得改写。"""

from datetime import datetime
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from app.enums import (
    EXECUTION_STATUS_FAILED,
    EXECUTION_STATUS_SUCCESS,
)
from app.models.test_plan import TestPlanStatusEnum
from app.services.test_plan_service import TestPlanService


def exec_device(status, rerun_count=0, *, item_id=1, execution_id=1):
    return SimpleNamespace(
        id=item_id,
        execution_id=execution_id,
        device_id=1,
        status=status,
        rerun_count=rerun_count,
    )


def stats_service(plan_execution, case_executions, devices):
    service = TestPlanService.__new__(TestPlanService)
    service.db = MagicMock()

    def query(model):
        result = MagicMock()
        if model.__name__ == "Execution":
            result.filter.return_value.all.return_value = case_executions
        else:
            result.filter.return_value.all.return_value = devices
        return result

    service.db.query.side_effect = query
    service.get_execution = MagicMock(return_value=plan_execution)
    service.get = MagicMock(return_value=SimpleNamespace(status=None))
    return service


def plan_execution(status, finished_at):
    return SimpleNamespace(
        id=5,
        test_plan_id=9,
        status=status,
        started_at=datetime(2026, 9, 7, 10, 0, 0),
        finished_at=finished_at,
        total_cases=0,
        passed_cases=0,
        failed_cases=0,
        skipped_cases=0,
    )


def test_first_execution_records_finished_at():
    """首次执行收尾必须落结束时间，否则报告永远显示运行中。"""
    execution = plan_execution(TestPlanStatusEnum.running, None)
    service = stats_service(
        execution, [SimpleNamespace(id=11)], [exec_device(EXECUTION_STATUS_SUCCESS)]
    )

    with patch.object(TestPlanService, "_send_feishu_notification"):
        service.update_execution_stats(5)

    assert execution.status == TestPlanStatusEnum.completed
    assert execution.finished_at is not None


def test_retry_completion_does_not_overwrite_finished_at():
    """重试收尾时结束时间已存在，必须保持首次执行的取值。

    这是曾漏掉的路径：重试把 status 改回 running，收尾时状态发生变化会进入
    落库分支，若不判空就会把结束时间改写成最后一次重试的时间。
    """
    first_finished_at = datetime(2026, 9, 7, 10, 5, 0)
    execution = plan_execution(TestPlanStatusEnum.running, first_finished_at)
    service = stats_service(
        execution, [SimpleNamespace(id=11)], [exec_device(EXECUTION_STATUS_SUCCESS, 1)]
    )

    with patch.object(TestPlanService, "_send_feishu_notification"):
        service.update_execution_stats(5)

    assert execution.status == TestPlanStatusEnum.completed
    assert execution.finished_at == first_finished_at


def test_retry_failure_completion_also_keeps_finished_at():
    """重试仍然失败时同样不得改写结束时间。"""
    first_finished_at = datetime(2026, 9, 7, 10, 5, 0)
    execution = plan_execution(TestPlanStatusEnum.running, first_finished_at)
    service = stats_service(
        execution, [SimpleNamespace(id=11)], [exec_device(EXECUTION_STATUS_FAILED, 2)]
    )

    with patch.object(TestPlanService, "_send_feishu_notification"):
        service.update_execution_stats(5)

    assert execution.failed_cases == 1
    assert execution.finished_at == first_finished_at


def test_started_at_is_never_touched_by_stats_refresh():
    """开始时间只在创建计划执行时写入，统计刷新不得改动。"""
    original_started_at = datetime(2026, 9, 7, 10, 0, 0)
    execution = plan_execution(TestPlanStatusEnum.running, None)
    execution.started_at = original_started_at
    service = stats_service(
        execution, [SimpleNamespace(id=11)], [exec_device(EXECUTION_STATUS_SUCCESS, 3)]
    )

    with patch.object(TestPlanService, "_send_feishu_notification"):
        service.update_execution_stats(5)

    assert execution.started_at is original_started_at


def test_retry_dispatch_keeps_existing_finished_at():
    """发起重试时不得清空结束时间——清空会让收尾处的判空失效。

    这正是上一轮修复失效的原因：先清成 None，收尾的 `is None` 判断必然成立。
    """
    import inspect

    from app.services.test_plan_retry_service import TestPlanRetryService

    source = inspect.getsource(TestPlanRetryService.retry)
    assert "plan_execution.finished_at = None" not in source
