"""取消重试只影响被重试用例，且取消后仍可再次重试。"""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from app.api.test_plans import _select_retry_cancel_targets
from app.enums import (
    EXECUTION_STATUS_CANCELLED,
    EXECUTION_STATUS_FAILED,
    EXECUTION_STATUS_PENDING,
    EXECUTION_STATUS_RUNNING,
    EXECUTION_STATUS_SUCCESS,
    USER_CANCEL_MESSAGE,
    USER_CANCEL_RETRY_MESSAGE,
)
from app.models.test_plan import TestPlanStatusEnum
from app.services.execution_cancellation_service import ExecutionCancellationService
from app.services.test_plan_service import TestPlanService


def exec_device(status, rerun_count, *, item_id=1, execution_id=1, device_id=1):
    return SimpleNamespace(
        id=item_id,
        execution_id=execution_id,
        device_id=device_id,
        status=status,
        rerun_count=rerun_count,
        celery_task_id=None,
        last_error=None,
        finished_at=None,
        script_result=None,
    )


# ========== 取消对象判定 ==========

def test_active_retry_devices_are_detected_as_retry_cancel():
    """重试中只有被重试的设备是活跃的，其余保留上轮终态。"""
    devices = [
        exec_device(EXECUTION_STATUS_PENDING, 1, item_id=1),
        exec_device(EXECUTION_STATUS_FAILED, 0, item_id=2),
        exec_device(EXECUTION_STATUS_SUCCESS, 0, item_id=3),
    ]

    active, is_retry_cancel = _select_retry_cancel_targets(devices)

    assert [item.id for item in active] == [1]
    assert is_retry_cancel is True


def test_first_execution_is_not_retry_cancel():
    devices = [
        exec_device(EXECUTION_STATUS_PENDING, 0),
        exec_device(EXECUTION_STATUS_RUNNING, 0, item_id=2),
    ]

    _, is_retry_cancel = _select_retry_cancel_targets(devices)

    assert is_retry_cancel is False


def test_mixed_active_devices_fall_back_to_plain_cancel():
    """混合活跃时保守按首次执行处理，避免误把首次执行判成重试。"""
    devices = [
        exec_device(EXECUTION_STATUS_PENDING, 1),
        exec_device(EXECUTION_STATUS_PENDING, 0, item_id=2),
    ]

    _, is_retry_cancel = _select_retry_cancel_targets(devices)

    assert is_retry_cancel is False


def test_no_active_device_is_not_retry_cancel():
    devices = [exec_device(EXECUTION_STATUS_FAILED, 1)]

    active, is_retry_cancel = _select_retry_cancel_targets(devices)

    assert active == []
    assert is_retry_cancel is False


def test_missing_rerun_count_is_not_retry_cancel():
    """历史数据 rerun_count 可能为 NULL，不能据此当成重试。"""
    devices = [exec_device(EXECUTION_STATUS_PENDING, None)]

    _, is_retry_cancel = _select_retry_cancel_targets(devices)

    assert is_retry_cancel is False


# ========== 终态改写 ==========

def _cancel(devices, **kwargs):
    service = ExecutionCancellationService(MagicMock())
    with patch.object(ExecutionCancellationService, "_skip_active_steps"), \
            patch("app.services.execution_cancellation_service.ExecutionService"):
        service.cancel_execution_devices(devices, **kwargs)


def test_retry_cancel_falls_back_to_failed_so_it_stays_retryable():
    """落回 failed 才能继续满足"失败才可重试"，从而可以再次重试。"""
    target = exec_device(EXECUTION_STATUS_PENDING, 1)

    _cancel(
        [target],
        final_status=EXECUTION_STATUS_FAILED,
        message=USER_CANCEL_RETRY_MESSAGE,
    )

    assert target.status == EXECUTION_STATUS_FAILED
    assert target.last_error == USER_CANCEL_RETRY_MESSAGE


def test_plain_cancel_keeps_cancelled_status_by_default():
    target = exec_device(EXECUTION_STATUS_PENDING, 0)

    _cancel([target])

    assert target.status == EXECUTION_STATUS_CANCELLED
    assert target.last_error == USER_CANCEL_MESSAGE


def test_finished_devices_are_untouched_by_cancel():
    """未参与重试的设备结果不得被取消动作污染。"""
    passed = exec_device(EXECUTION_STATUS_SUCCESS, 0, item_id=2)

    _cancel(
        [passed],
        final_status=EXECUTION_STATUS_FAILED,
        message=USER_CANCEL_RETRY_MESSAGE,
    )

    assert passed.status == EXECUTION_STATUS_SUCCESS
    assert passed.last_error is None


# ========== 计划执行状态不被回绕 ==========

def _stats_service(plan_execution, case_executions, devices_by_execution):
    service = TestPlanService.__new__(TestPlanService)
    service.db = MagicMock()

    def query(model):
        result = MagicMock()
        if model.__name__ == "Execution":
            result.filter.return_value.all.return_value = case_executions
        else:
            def filter_devices(condition):
                inner = MagicMock()
                inner.all.return_value = devices_by_execution
                return inner
            result.filter.side_effect = filter_devices
        return result

    service.db.query.side_effect = query
    service.get_execution = MagicMock(return_value=plan_execution)
    service.get = MagicMock(return_value=SimpleNamespace(status=None))
    return service


def test_retry_cancel_does_not_flip_plan_execution_to_cancelled():
    """取消重试后设备是 failed，all_cancelled 不成立，计划执行保持 completed。"""
    original_finished_at = object()
    plan_execution = SimpleNamespace(
        id=5,
        test_plan_id=9,
        status=TestPlanStatusEnum.completed,
        finished_at=original_finished_at,
        total_cases=0,
        passed_cases=0,
        failed_cases=0,
        skipped_cases=0,
    )
    case_executions = [SimpleNamespace(id=11)]
    devices = [exec_device(EXECUTION_STATUS_FAILED, 1)]

    service = _stats_service(plan_execution, case_executions, devices)
    with patch.object(TestPlanService, "_send_feishu_notification") as notify:
        service.update_execution_stats(5)

    assert plan_execution.status == TestPlanStatusEnum.completed
    assert plan_execution.failed_cases == 1
    # 起止时间只反映首次正式执行，重试收尾不得覆盖
    assert plan_execution.finished_at is original_finished_at
    # 取消不是"执行完成"，不应再次推送飞书
    notify.assert_not_called()


def test_all_cancelled_first_execution_still_marks_cancelled():
    """首次执行全部取消时仍应收敛为 cancelled，不能被本次改动破坏。"""
    plan_execution = SimpleNamespace(
        id=6,
        test_plan_id=9,
        status=TestPlanStatusEnum.running,
        finished_at=None,
        total_cases=0,
        passed_cases=0,
        failed_cases=0,
        skipped_cases=0,
    )
    case_executions = [SimpleNamespace(id=12)]
    devices = [exec_device(EXECUTION_STATUS_CANCELLED, 0)]

    service = _stats_service(plan_execution, case_executions, devices)
    with patch.object(TestPlanService, "_send_feishu_notification") as notify:
        service.update_execution_stats(6)

    assert plan_execution.status == TestPlanStatusEnum.cancelled
    notify.assert_not_called()
