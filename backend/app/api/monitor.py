"""
Worker 监控大盘 API

聚合：
  - Celery Worker 活跃/预取任务（含业务上下文）
  - Redis 各队列积压数
  - 数据库执行设备状态分布
  - 设备占用情况
  - 一键终止指定任务
"""
import time
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import get_db
from app.core.logger import get_logger

router = APIRouter()
logger = get_logger()


# ─────────────────────────────────────────────
# 辅助函数
# ─────────────────────────────────────────────

def _enrich_task_with_business_context(task: dict, db: Session) -> dict:
    """
    根据任务名和参数，从 DB 查询业务上下文。
    目前支持：
      - execute_test_on_device(exec_device_id) → 设备名、用例名、执行 ID
    """
    task_name = task.get("name", "")
    args = task.get("args", [])
    context = {}

    if "execute_test_on_device" in task_name and args:
        exec_device_id = args[0]
        try:
            from app.models.execution import ExecutionDevice, Execution
            from app.models.device import Device
            from app.models.test_case import TestCase

            ed = db.query(ExecutionDevice).filter(ExecutionDevice.id == exec_device_id).first()
            if ed:
                context["exec_device_id"] = ed.id
                context["execution_id"] = ed.execution_id

                device = db.query(Device).filter(Device.id == ed.device_id).first()
                if device:
                    context["device_name"] = device.name
                    context["device_udid"] = getattr(device, "udid", "")

                exec_obj = db.query(Execution).filter(Execution.id == ed.execution_id).first()
                if exec_obj and exec_obj.test_case_id:
                    tc = db.query(TestCase).filter(TestCase.id == exec_obj.test_case_id).first()
                    if tc:
                        context["test_case_name"] = tc.name
                        context["test_case_id"] = tc.id
        except Exception as e:
            logger.debug(f"查询业务上下文失败（不影响监控）: {e}")

    elif "prepare_plan_packages" in task_name and args:
        context["plan_id"] = args[0]

    return context


def _get_celery_stats(db: Session) -> dict:
    """查询 Celery Worker 状态（active / reserved / stats），附带业务上下文"""
    try:
        from app.tasks import celery_app
        inspect = celery_app.control.inspect(timeout=4)  # 多 Worker 环境适当放宽超时

        active_raw = inspect.active() or {}
        reserved_raw = inspect.reserved() or {}
        stats_raw = inspect.stats() or {}

        now = time.time()
        workers = {}

        all_worker_names = set(active_raw) | set(reserved_raw) | set(stats_raw)

        for worker_name in all_worker_names:
            active_tasks = active_raw.get(worker_name, [])
            reserved_tasks = reserved_raw.get(worker_name, [])
            stat = stats_raw.get(worker_name, {})

            pool = stat.get("pool", {})
            max_concurrency = pool.get("max-concurrency", pool.get("processes", 0))
            if isinstance(max_concurrency, list):
                max_concurrency = len(max_concurrency)

            # 活跃任务列表（不做卡死判断，只记录运行时长 + 业务上下文）
            active_summary = []
            for task in active_tasks:
                time_start = task.get("time_start")
                running_seconds = int(now - time_start) if time_start else 0
                business_ctx = _enrich_task_with_business_context(task, db)

                active_summary.append({
                    "task_id": task.get("id", ""),
                    "task_id_short": (task.get("id", "") or "")[:8] + "...",
                    "task_name": task.get("name", "").split(".")[-1],
                    "args": task.get("args", []),
                    "worker_pid": task.get("worker_pid"),
                    "running_seconds": running_seconds,
                    "running_minutes": round(running_seconds / 60, 1),
                    **business_ctx,
                })

            # 预取任务简要信息（不含运行时长）
            reserved_summary = []
            for task in reserved_tasks:
                reserved_summary.append({
                    "task_id": task.get("id", ""),
                    "task_name": task.get("name", "").split(".")[-1],
                    "args": task.get("args", []),
                })

            workers[worker_name] = {
                "active_count": len(active_tasks),
                "reserved_count": len(reserved_tasks),
                "max_concurrency": max_concurrency,
                "active_tasks": active_summary,
                "reserved_tasks": reserved_summary,
            }

        return {"ok": True, "workers": workers}
    except Exception as e:
        logger.warning(f"Celery inspect 失败: {e}")
        return {"ok": False, "workers": {}, "error": str(e)}


def _get_queue_lengths() -> dict:
    """查询 Redis 各队列积压任务数"""
    queues = {}
    try:
        import redis as redis_lib
        from app.config import settings
        client = redis_lib.from_url(settings.CELERY_BROKER_URL, decode_responses=True, socket_connect_timeout=2)
        for queue_name in ["celery", "execution", "download"]:
            try:
                queues[queue_name] = client.llen(queue_name)
            except Exception:
                queues[queue_name] = -1
        return {"ok": True, "queues": queues}
    except Exception as e:
        logger.warning(f"Redis 队列查询失败: {e}")
        return {"ok": False, "queues": {q: -1 for q in ["celery", "execution", "download"]}, "error": str(e)}


def _get_execution_stats(db: Session) -> dict:
    """查询数据库执行设备状态分布（不做卡死判断，只统计 pending/running）"""
    try:
        from sqlalchemy import func
        from app.models.execution import ExecutionDevice

        rows = (
            db.query(ExecutionDevice.status, func.count(ExecutionDevice.id))
            .filter(ExecutionDevice.finished_at.is_(None))
            .group_by(ExecutionDevice.status)
            .all()
        )
        status_map = {row[0]: row[1] for row in rows}

        return {
            "ok": True,
            "pending": status_map.get("pending", 0),
            "running": status_map.get("running", 0),
        }
    except Exception as e:
        logger.warning(f"执行状态查询失败: {e}")
        return {"ok": False, "pending": 0, "running": 0, "error": str(e)}


def _get_device_stats(db: Session) -> dict:
    """查询设备占用状态"""
    try:
        from sqlalchemy import func
        from app.models.device import Device, DeviceStatusEnum

        rows = db.query(
            Device.status,
            Device.busy,
            func.count(Device.id)
        ).group_by(Device.status, Device.busy).all()

        total = 0
        online_idle = 0
        online_busy = 0
        offline = 0

        for status, busy, count in rows:
            total += count
            if status == DeviceStatusEnum.online:
                if busy:
                    online_busy += count
                else:
                    online_idle += count
            else:
                offline += count

        return {
            "ok": True,
            "total": total,
            "online_idle": online_idle,
            "online_busy": online_busy,
            "offline": offline,
        }
    except Exception as e:
        logger.warning(f"设备状态查询失败: {e}")
        return {"ok": False, "total": 0, "online_idle": 0, "online_busy": 0, "offline": 0, "error": str(e)}


# ─────────────────────────────────────────────
# 路由
# ─────────────────────────────────────────────

@router.get("/monitor/worker-status")
def get_worker_status(db: Session = Depends(get_db)):
    """
    Worker 监控大盘接口

    返回：
      - workers: 各 Worker 活跃任务（含业务上下文）、预取任务
      - queues: Redis 各队列积压数
      - executions: 数据库执行设备 pending/running 统计
      - devices: 设备在线/繁忙/离线统计
      - generated_at: 数据生成时间
    """
    celery_data = _get_celery_stats(db)
    queue_data = _get_queue_lengths()
    exec_data = _get_execution_stats(db)
    device_data = _get_device_stats(db)

    total_active = sum(w.get("active_count", 0) for w in celery_data.get("workers", {}).values())

    return {
        "workers": celery_data.get("workers", {}),
        "workers_ok": celery_data.get("ok", False),
        "queues": queue_data.get("queues", {}),
        "queues_ok": queue_data.get("ok", False),
        "executions": exec_data,
        "devices": device_data,
        "summary": {
            "total_active_tasks": total_active,
            "total_queued": sum(v for v in queue_data.get("queues", {}).values() if v >= 0),
            "total_running_exec_devices": exec_data.get("running", 0),
            "total_pending_exec_devices": exec_data.get("pending", 0),
        },
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }


class TerminateTaskRequest(BaseModel):
    task_id: str
    worker_pid: int = None        # 可选，有 PID 时直接 kill 子进程（更可靠）
    exec_device_id: int = None    # 关联的 ExecutionDevice ID，用于清理 DB 状态


def _cleanup_exec_device(exec_device_id: int, db: Session) -> dict:
    """
    手动取消任务：清理 ExecutionDevice、Execution、PlanExecution 状态，释放设备。

    SIGTERM/kill 只杀进程，不走任何 Python finally 逻辑，必须在这里手动处理：
      - ExecutionDevice.status → cancelled
      - Device.busy → False
      - Execution.status → 向上传递（通过 update_execution_status）
      - PlanExecution 统计 → 同步更新
    """
    result = {}
    try:
        from app.models.execution import ExecutionDevice, Execution
        from app.models.device import Device
        from app.services.execution_service import ExecutionService
        from app.enums import ExecutionStatusEnum

        ed = db.query(ExecutionDevice).filter(ExecutionDevice.id == exec_device_id).first()
        if not ed:
            return {"error": f"ExecutionDevice #{exec_device_id} 不存在"}

        # 只处理未完成的记录
        if ed.status in (ExecutionStatusEnum.running, ExecutionStatusEnum.pending):
            ed.status = ExecutionStatusEnum.cancelled
            ed.finished_at = datetime.now()
            ed.last_error = "用户取消执行（监控大盘终止）"
            result["exec_device"] = f"#{exec_device_id} → cancelled"
        else:
            result["exec_device"] = f"#{exec_device_id} 已是 {ed.status}，跳过"

        from app.services.execution_service import ExecutionService
        device = db.query(Device).filter(Device.id == ed.device_id).first()
        released = ExecutionService(db).release_device_if_no_active_executions(ed.device_id)
        if device and released:
            result["device"] = f"#{device.id} ({device.name}) busy → False"
        elif device:
            result["device"] = f"#{device.id} 已是 idle，跳过"

        db.commit()

        # 更新上层 Execution 状态（含 PlanExecution 统计）
        try:
            ExecutionService(db).update_execution_status(ed.execution_id)
            result["execution_status"] = "已更新"
        except Exception as e:
            result["execution_status"] = f"更新失败（不影响设备释放）: {e}"
            logger.warning(f"更新 Execution #{ed.execution_id} 状态失败: {e}")

    except Exception as e:
        db.rollback()
        result["error"] = str(e)
        logger.error(f"取消 ExecutionDevice #{exec_device_id} 失败: {e}")

    return result


@router.post("/monitor/terminate-task")
def terminate_task(body: TerminateTaskRequest, db: Session = Depends(get_db)):
    """
    终止指定的 Celery 任务，并清理 DB 状态以释放设备。

    执行顺序：
      1. 清理 DB（exec_device → failed, device.busy → False）
      2. Celery control revoke + terminate=True
      3. 直接 kill worker_pid（补充手段）

    注意：DB 清理放在最前面，即使后续 kill 失败，设备也能正常释放。
    """
    task_id = body.task_id
    results = {}

    # ── 1. 优先清理 DB 状态，确保设备释放 ──────────────────
    if body.exec_device_id:
        results["db_cleanup"] = _cleanup_exec_device(body.exec_device_id, db)
    else:
        results["db_cleanup"] = "未提供 exec_device_id，跳过 DB 清理"

    # ── 2. Celery control revoke ────────────────────────────
    try:
        from app.tasks import celery_app
        celery_app.control.revoke(task_id, terminate=True, signal="SIGTERM")
        results["celery_revoke"] = "ok"
        logger.info(f"已通过 Celery control revoke 终止任务: {task_id}")
    except Exception as e:
        results["celery_revoke"] = f"失败: {e}"
        logger.warning(f"Celery revoke 失败: {e}")

    # ── 3. 直接 kill worker 子进程（补充手段）──────────────
    if body.worker_pid:
        try:
            import os
            import signal as os_signal
            os.kill(body.worker_pid, os_signal.SIGTERM)
            results["pid_kill"] = f"SIGTERM → PID {body.worker_pid}"
            logger.info(f"已向 PID {body.worker_pid} 发送 SIGTERM")
        except ProcessLookupError:
            results["pid_kill"] = f"PID {body.worker_pid} 不存在（可能已退出）"
        except PermissionError:
            results["pid_kill"] = f"无权限终止 PID {body.worker_pid}（Docker 环境需在容器内操作）"
        except Exception as e:
            results["pid_kill"] = f"失败: {e}"

    return {"task_id": task_id, "results": results}
