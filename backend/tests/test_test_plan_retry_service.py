from types import SimpleNamespace

import pytest

from app.enums import (
    EXECUTION_STATUS_FAILED,
    EXECUTION_STATUS_PENDING,
    EXECUTION_STATUS_SUCCESS,
    EXECUTION_STATUS_RUNNING,
    ExecutionModeEnum,
)
from app.tasks.execution_tasks import _claim_execution_device
from app.core.test_executor import TestExecutor as AppTestExecutor
from app.services.test_plan_retry_service import (
    PlanRetryValidationError,
    TestPlanRetryService as PlanRetryService,
)
from app.services import test_plan_retry_service
from app.services import script_execution_service


class DeleteQuery:
    def __init__(self):
        self.deleted = False

    def filter(self, *args):
        return self

    def delete(self, synchronize_session=False):
        self.deleted = True


def execution_device(item_id, device_id, execution_id, status=EXECUTION_STATUS_FAILED):
    return SimpleNamespace(
        id=item_id,
        device_id=device_id,
        execution_id=execution_id,
        status=status,
        celery_task_id="old-task",
        last_error="旧失败",
        action_trace=[{"action": "click"}],
        started_at=object(),
        finished_at=object(),
        rerun_count=1,
        step_results=[],
        script_result=None,
    )


def test_device_task_ids_keep_original_case_order_and_isolate_devices():
    targets = [
        execution_device(31, 2, 103),
        execution_device(12, 1, 102),
        execution_device(11, 1, 101),
        execution_device(21, 2, 101),
    ]

    grouped = PlanRetryService._build_device_task_ids(targets)

    assert grouped == {1: [11, 12], 2: [21, 31]}


def test_reset_ai_result_overwrites_old_device_artifacts():
    delete_query = DeleteQuery()
    service = PlanRetryService(
        SimpleNamespace(query=lambda model: delete_query)
    )
    item = execution_device(11, 1, 101)

    service._reset_device_result(item)

    assert delete_query.deleted is True
    assert item.status == EXECUTION_STATUS_PENDING
    assert item.celery_task_id is None
    assert item.last_error is None
    assert item.action_trace is None
    assert item.started_at is None
    assert item.finished_at is None
    assert item.rerun_count == 2


def test_reset_script_result_clears_output_after_latest_reference_refresh():
    delete_query = DeleteQuery()
    service = PlanRetryService(
        SimpleNamespace(query=lambda model: delete_query)
    )
    item = execution_device(11, 1, 101)
    item.script_result = SimpleNamespace(
        script_key="scripts/original.py",
        script_source_execution_id=88,
        script_format_version=41,
        script_sha256="sha",
        runtime_overrides={"capabilities": {"appium:udid": "old"}},
        pytest_exit_code=1,
        stdout="旧输出",
        stderr="旧错误",
        output_truncated=True,
        process_pid=123,
        process_group_id=456,
        started_at=object(),
        finished_at=object(),
    )

    service._reset_device_result(item)

    result = item.script_result
    assert result.script_key == "scripts/original.py"
    assert result.script_source_execution_id == 88
    assert result.script_format_version == 41
    assert result.pytest_exit_code is None
    assert result.stdout is None
    assert result.stderr is None
    assert result.output_truncated is False
    assert result.process_pid is None
    assert result.process_group_id is None


def test_script_retry_refreshes_to_current_variant_and_clears_old_sha(monkeypatch):
    item = execution_device(11, 1, 101)
    item.execution = SimpleNamespace(
        app_language="english",
        test_case=SimpleNamespace(appium_scripts={"android:english": object()}),
    )
    item.script_result = SimpleNamespace(
        platform="android",
        script_key="scripts/old.py",
        script_source_execution_id=10,
        script_format_version=47,
        script_sha256="old-sha",
    )
    monkeypatch.setattr(
        script_execution_service, "get_script_variant",
        lambda scripts, platform, language: {
            "key": "scripts/current.py",
            "execution_id": 20,
            "format_version": 49,
        },
    )

    PlanRetryService._refresh_script_reference_for_retry(item)

    result = item.script_result
    assert result.script_key == "scripts/current.py"
    assert result.script_source_execution_id == 20
    assert result.script_format_version == 49
    assert result.script_sha256 is None


def test_script_retry_rejects_when_current_variant_is_missing(monkeypatch):
    item = execution_device(11, 1, 101)
    item.execution = SimpleNamespace(
        app_language="english", test_case=SimpleNamespace(appium_scripts={}),
    )
    item.script_result = SimpleNamespace(platform="ios")
    monkeypatch.setattr(
        script_execution_service, "get_script_variant",
        lambda *args: None,
    )

    with pytest.raises(PlanRetryValidationError, match="缺少可执行.*无法使用最新脚本重试"):
        PlanRetryService._refresh_script_reference_for_retry(item)


def test_script_retry_requires_original_script_result():
    item = execution_device(11, 1, 101)
    plan_execution = SimpleNamespace(execution_mode=ExecutionModeEnum.script.value)

    with pytest.raises(PlanRetryValidationError, match="缺少原脚本引用"):
        PlanRetryService._validate_execution_payloads(plan_execution, [item])


def test_retry_rejects_non_failed_target_before_reset(monkeypatch):
    plan_execution = SimpleNamespace(
        status=SimpleNamespace(value="completed"),
        execution_mode=ExecutionModeEnum.ai.value,
    )
    target = execution_device(11, 1, 101, status=EXECUTION_STATUS_SUCCESS)
    service = PlanRetryService(SimpleNamespace(rollback=lambda: None))
    monkeypatch.setattr(service, "_load_targets", lambda *args, **kwargs: [target])

    class PlanQuery:
        def filter(self, *args):
            return self

        def with_for_update(self):
            return self

        def one_or_none(self):
            from app.models.test_plan import TestPlanStatusEnum

            plan_execution.status = TestPlanStatusEnum.completed
            return plan_execution

    service.db.query = lambda model: PlanQuery()

    with pytest.raises(PlanRetryValidationError, match="只有执行失败"):
        service.retry(9, execution_device_ids=[11])


def test_screenshot_collection_only_uses_target_result_references():
    item = execution_device(11, 1, 101)
    item.step_results = [
        SimpleNamespace(
            main_screenshot_path="https://oss/main.png",
            extra_screenshots=[
                "https://oss/extra.png",
                {"url": "https://oss/detail.png"},
            ],
        ),
        SimpleNamespace(
            main_screenshot_path=None,
            extra_screenshots={"same": "https://oss/main.png"},
        ),
    ]

    assert PlanRetryService._collect_screenshot_urls([item]) == [
        "https://oss/main.png",
        "https://oss/extra.png",
        "https://oss/detail.png",
    ]


def test_execution_device_can_only_be_claimed_once():
    item = execution_device(11, 1, 101, status=EXECUTION_STATUS_PENDING)

    class ClaimQuery:
        def filter(self, *args):
            return self

        def with_for_update(self):
            return self

        def one_or_none(self):
            return item

    db = SimpleNamespace(
        query=lambda model: ClaimQuery(),
        commit=lambda: None,
        rollback=lambda: None,
    )

    claimed = _claim_execution_device(db, item.id, "task-1")
    duplicate = _claim_execution_device(db, item.id, "task-2")

    assert claimed is item
    assert item.status == EXECUTION_STATUS_RUNNING
    assert item.celery_task_id == "task-1"
    assert duplicate is None


def test_rerun_batch_uses_independent_precondition_scope():
    original = SimpleNamespace(execution=SimpleNamespace(rerun_batch_id=None))
    rerun = SimpleNamespace(execution=SimpleNamespace(rerun_batch_id="batch-1"))

    assert AppTestExecutor._plan_run_scope(original, 230) == "230"
    assert AppTestExecutor._plan_run_scope(rerun, 230) == "230:rerun:batch-1"
