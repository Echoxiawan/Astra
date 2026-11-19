"""
测试计划定时执行任务
"""
from celery import shared_task, chain
from collections import defaultdict
from datetime import datetime

from app.database import SessionLocal
from app.core.logger import get_logger
from app.models.test_plan import TestPlan, TestPlanStatusEnum, TestPlanTriggerEnum
from app.services.test_plan_service import TestPlanService
from app.tasks.execution_tasks import execute_test_on_device
from app.models.execution import Execution, ExecutionDevice

logger = get_logger()


def _dispatch_plan_celery_tasks(db, plan_execution):
    """按设备分组将计划执行任务分发给 Celery worker"""
    device_tasks = defaultdict(list)

    case_executions = db.query(Execution).filter(
        Execution.plan_execution_id == plan_execution.id
    ).order_by(Execution.id).all()
    for case_exec in case_executions:
        for exec_device in case_exec.execution_devices:
            device_tasks[exec_device.device_id].append(exec_device.id)

    for device_id, task_ids in device_tasks.items():
        if len(task_ids) == 1:
            task = execute_test_on_device.delay(task_ids[0])
            ed = db.query(ExecutionDevice).filter(ExecutionDevice.id == task_ids[0]).first()
            if ed:
                ed.celery_task_id = task.id
        else:
            task_chain = chain(
                execute_test_on_device.si(task_id) for task_id in task_ids
            )
            result = task_chain.apply_async()
            ed = db.query(ExecutionDevice).filter(ExecutionDevice.id == task_ids[0]).first()
            if ed:
                ed.celery_task_id = result.id

    db.commit()


@shared_task(bind=True, name='app.tasks.scheduled_tasks.execute_scheduled_plans')
def execute_scheduled_plans(self):
    """
    检查并执行到期的定时测试计划
    此任务由 Celery Beat 每分钟调用一次

    重复执行保护：通过 last_executed_at 字段防止同一分钟内重复触发
    """
    db = SessionLocal()
    try:
        # 获取所有配置了定时执行且开启了开关的测试计划
        # TestPlan 实际只使用 draft, ready, running 三个状态
        # completed 和 cancelled 只用于 TestPlanExecution，不会出现在 TestPlan 上
        # 排除：draft（草稿）、running（执行中）
        plans = db.query(TestPlan).filter(
            TestPlan.schedule_cron.isnot(None),
            TestPlan.schedule_cron != '',
            TestPlan.schedule_enabled == 1,
            TestPlan.status.notin_([
                TestPlanStatusEnum.draft,      # 草稿不执行
                TestPlanStatusEnum.running     # 执行中不重复
            ])
        ).all()

        current_time = datetime.now()
        executed_count = 0
        skipped_count = 0

        for plan in plans:
            try:
                # 检查是否到执行时间
                if not should_execute(plan.schedule_cron, current_time):
                    continue

                # 防止重复执行：检查是否在同一分钟内已执行
                if plan.last_executed_at:
                    time_diff = (current_time - plan.last_executed_at).total_seconds()
                    if time_diff < 60:  # 60秒内不重复执行
                        logger.debug(
                            f"跳过测试计划 {plan.id} ({plan.name})：{time_diff:.0f}秒前已执行"
                        )
                        skipped_count += 1
                        continue

                logger.info(f"定时执行测试计划: {plan.id} - {plan.name}")

                # 先更新执行时间，防止并发重复执行
                plan.last_executed_at = current_time
                db.commit()

                # 执行测试计划
                service = TestPlanService(db)
                execution = service.execute(
                    plan_id=plan.id,
                    trigger_type=TestPlanTriggerEnum.schedule,
                    created_by="system_scheduler"
                )

                if execution:
                    # 分发 Celery 任务（按设备分组串行执行）
                    _dispatch_plan_celery_tasks(db, execution)
                    executed_count += 1
                    logger.info(f"测试计划 {plan.id} 定时执行已启动，执行记录ID: {execution.id}")

            except Exception as e:
                logger.error(f"定时执行测试计划 {plan.id} 失败: {e}")
                db.rollback()

        return {
            "executed_count": executed_count,
            "skipped_count": skipped_count,
            "checked_count": len(plans)
        }

    finally:
        db.close()


def should_execute(cron_expression: str, current_time: datetime) -> bool:
    """
    检查当前时间是否匹配 cron 表达式
    支持简化版 cron: 分 时 日 月 周
    """
    try:
        from croniter import croniter
        # 使用 croniter 检查
        cron = croniter(cron_expression, current_time)
        prev_time = cron.get_prev(datetime)

        # 如果上一个触发时间在最近1分钟内，则执行
        diff = (current_time - prev_time).total_seconds()
        return diff < 60

    except ImportError:
        # 如果没有 croniter，使用简单匹配
        return simple_cron_match(cron_expression, current_time)
    except Exception as e:
        logger.error(f"解析 cron 表达式失败: {cron_expression}, 错误: {e}")
        return False


def simple_cron_match(cron_expression: str, current_time: datetime) -> bool:
    """
    简单的 cron 匹配（不依赖 croniter）
    格式: 分 时 日 月 周
    支持: * 表示任意, 数字表示精确匹配
    """
    parts = cron_expression.strip().split()
    if len(parts) != 5:
        return False

    minute, hour, day, month, weekday = parts

    # 检查分钟
    if minute != '*' and int(minute) != current_time.minute:
        return False

    # 检查小时
    if hour != '*' and int(hour) != current_time.hour:
        return False

    # 检查日期
    if day != '*' and int(day) != current_time.day:
        return False

    # 检查月份
    if month != '*' and int(month) != current_time.month:
        return False

    # 检查星期 (0=周日, 1-6=周一到周六)
    if weekday != '*':
        current_weekday = (current_time.weekday() + 1) % 7  # 转换为 0=周日
        if int(weekday) != current_weekday:
            return False

    return True


@shared_task(bind=True, name='app.tasks.scheduled_tasks.execute_single_plan')
def execute_single_plan(self, plan_id: int, trigger_type: str = "schedule"):
    """
    执行单个测试计划
    可用于直接调度或测试
    """
    db = SessionLocal()
    try:
        service = TestPlanService(db)
        execution = service.execute(
            plan_id=plan_id,
            trigger_type=TestPlanTriggerEnum(trigger_type),
            created_by="celery_task"
        )

        if execution:
            # 分发 Celery 任务
            _dispatch_plan_celery_tasks(db, execution)
            logger.info(f"测试计划 {plan_id} 执行已启动，执行记录ID: {execution.id}")
            return {"execution_id": execution.id}
        else:
            return {"error": "测试计划不存在或执行失败"}

    except Exception as e:
        logger.error(f"执行测试计划 {plan_id} 失败: {e}")
        return {"error": str(e)}
    finally:
        db.close()
