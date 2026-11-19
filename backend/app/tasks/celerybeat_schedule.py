"""
Celery Beat 定时任务配置
"""
from celery.schedules import crontab


# Celery Beat 定时任务调度配置
CELERY_BEAT_SCHEDULE = {
    # 每 5 分钟清理一次异常的设备状态
    'cleanup-stale-devices': {
        'task': 'app.tasks.cleanup_tasks.cleanup_stuck_busy_devices',
        'schedule': crontab(minute='*/5'),
    },
    # 注意: cleanup-orphaned-sessions 已禁用
    # Appium 3.x 不再支持 /sessions API，无法列出所有会话
    # 每分钟检查定时测试计划
    'execute-scheduled-plans': {
        'task': 'app.tasks.scheduled_tasks.execute_scheduled_plans',
        'schedule': crontab(minute='*'),  # 每分钟执行一次
    },
    # 每 5 分钟检查一次卡住的测试计划执行
    'cleanup-stuck-plan-executions': {
        'task': 'app.tasks.cleanup_tasks.cleanup_stuck_plan_executions',
        'schedule': crontab(minute='*/5'),
    },
    # 每天凌晨2点清理旧日志
    'cleanup-old-logs': {
        'task': 'app.tasks.cleanup_tasks.cleanup_old_logs',
        'schedule': crontab(hour=2, minute=0),  # 每天凌晨2点
    },
}
