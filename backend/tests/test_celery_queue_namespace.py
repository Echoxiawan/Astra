import pytest

from app.config import Settings, settings
from app.tasks import celery_app
from app.tasks.execution_tasks import (
    execute_script_on_device,
    execute_test_on_device,
    prepare_plan_packages,
)


def test_empty_namespace_preserves_legacy_queue_names():
    config = Settings(CELERY_QUEUE_NAMESPACE="")

    assert config.celery_worker_queues == ["celery", "execution", "download"]


def test_namespace_is_applied_to_every_worker_queue():
    config = Settings(CELERY_QUEUE_NAMESPACE="local.dev")

    assert config.celery_worker_queues == [
        "local.dev.celery",
        "local.dev.execution",
        "local.dev.download",
    ]


def test_invalid_namespace_is_rejected():
    with pytest.raises(ValueError, match="CELERY_QUEUE_NAMESPACE"):
        Settings(CELERY_QUEUE_NAMESPACE="local dev")


def test_registered_tasks_and_default_queue_use_current_namespace():
    assert celery_app.conf.task_default_queue == settings.celery_default_queue
    assert execute_test_on_device.queue == settings.celery_execution_queue
    assert execute_script_on_device.queue == settings.celery_execution_queue
    assert prepare_plan_packages.queue == settings.celery_download_queue
