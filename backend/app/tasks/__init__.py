from celery import Celery
from app.config import settings

celery_app = Celery(
    "astra",
    broker=settings.CELERY_BROKER_URL,
    backend=settings.CELERY_RESULT_BACKEND,
    include=[
        "app.tasks.execution_tasks",
        "app.tasks.device_sync_tasks",
        "app.tasks.cleanup_tasks",
        "app.tasks.scheduled_tasks"
    ]
)

# 配置Celery日志（按天轮转，保留30天）
from app.core.celery_logger import configure_celery_logging
configure_celery_logging()

# 导入 beat schedule
from app.tasks.celerybeat_schedule import CELERY_BEAT_SCHEDULE

celery_app.conf.update(
    task_default_queue=settings.celery_default_queue,
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="Asia/Shanghai",
    enable_utc=False,
    task_track_started=True,
    task_time_limit=10800,        # 硬限制 3 小时（SIGKILL）
    task_soft_time_limit=10200,   # 软限制 2 小时 50 分（SoftTimeLimitExceeded），留 10 分钟做 cleanup
    worker_prefetch_multiplier=1,
    # task_acks_late=False（默认）：任务开始时立即 ACK，
    # 避免 worker 异常退出时消息重回队列导致重复执行。
    task_acks_late=False,
    # 禁止 worker 意外 lost 后重新投递任务（双重保险）
    task_reject_on_worker_lost=False,
    beat_schedule={
        # 从 celerybeat_schedule 导入的清理任务
        **CELERY_BEAT_SCHEDULE
    },
)
