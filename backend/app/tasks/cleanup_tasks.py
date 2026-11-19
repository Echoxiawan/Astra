import httpx
from datetime import datetime
from sqlalchemy.orm import Session

from app.tasks import celery_app
from app.database import SessionLocal
from app.models.device import Device
from app.models.execution import ExecutionDevice
from app.core.logger import get_logger

logger = get_logger()


@celery_app.task
def cleanup_stuck_busy_devices():
    """
    清理被卡在 busy 状态的设备
    
    检测规则：
    1. 设备状态为 busy=True
    2. 设备更新时间超过 5 分钟（避免刚设置 busy 就被清理）
    3. 没有正在运行的任务 (ExecutionDevice running/pending)
    
    处理方式：重置设备为 busy=False
    """
    from datetime import datetime, timedelta
    
    db = SessionLocal()
    try:
        # 添加时间阈值，只处理超过5分钟仍然busy的设备
        stale_threshold = datetime.now() - timedelta(minutes=5)
        
        devices = db.query(Device).filter(
            Device.busy == True,
            Device.updated_at < stale_threshold  # 只处理超过5分钟的
        ).all()
        
        cleaned_count = 0
        
        for device in devices:
            # 双重检查：确认没有正在运行的任务
            running_execution = db.query(ExecutionDevice).filter(
                ExecutionDevice.device_id == device.id,
                ExecutionDevice.status.in_(["running", "pending"])
            ).first()
            
            if not running_execution:
                logger.info(f"设备 {device.id} ({device.udid}) 处于忙碌状态超过5分钟但无运行中任务，正在重置")
                device.busy = False
                cleaned_count += 1
        
        if cleaned_count > 0:
            db.commit()
            logger.info(f"清理完成：重置了 {cleaned_count} 个卡住的设备")
        
        return {"cleaned_count": cleaned_count, "checked_count": len(devices)}
        
    finally:
        db.close()

@celery_app.task
def cleanup_orphaned_sessions():
    """
    清理孤儿 Appium 会话
    
    检测规则：
    1. 设备状态为 online
    2. 设备 busy=False（空闲状态）
    3. 双重验证：确认没有 running/pending 的任务
    4. Appium Server 上存在该设备的活跃 Session
    
    处理方式：删除 Appium Server 上的孤儿 Session
    """
    db = SessionLocal()
    try:
        devices = db.query(Device).filter(Device.status == "online").all()
        cleaned_count = 0
        
        for device in devices:
            if not device.busy:
                # 双重检查：再次确认设备确实没有运行中的任务
                running_execution = db.query(ExecutionDevice).filter(
                    ExecutionDevice.device_id == device.id,
                    ExecutionDevice.status.in_(["running", "pending"])
                ).first()
                
                if running_execution:
                    logger.warning(f"设备 {device.id} ({device.udid}) busy=False 但有运行中任务，跳过清理")
                    continue
                
                # 设备确实空闲，清理孤儿 session
                try:
                    killed = _check_and_kill_sessions(device, db)
                    cleaned_count += killed
                except Exception as e:
                    logger.error(f"清理设备 {device.id} 会话时出错: {e}")
        
        if cleaned_count > 0:
            logger.info(f"清理完成：删除了 {cleaned_count} 个孤儿 Appium 会话")
        
        return {"cleaned_count": cleaned_count, "checked_count": len(devices)}
                
    finally:
        db.close()

def _check_and_kill_sessions(device: Device, db: Session) -> int:
    """
    检查并终止设备的孤儿 Appium 会话
    
    Args:
        device: 设备对象
        db: 数据库会话（用于双重验证）
    
    Returns:
        删除的会话数量
    """
    if not device.appium_server_url:
        return 0
        
    base_url = device.appium_server_url.rstrip('/')
    killed_count = 0
    
    try:
        # 获取所有 Sessions
        resp = httpx.get(f"{base_url}/sessions", timeout=5.0)
        if resp.status_code != 200:
            return 0
            
        data = resp.json()
        # Appium /sessions 返回结构: { value: [ { id: "xxx", capabilities: {...} } ] }
        sessions = data.get("value", [])
        
        for session in sessions:
            session_id = session.get("id")
            # 检查该 session 是否属于该设备 (通过 UDID 匹配)
            caps = session.get("capabilities", {})
            
            # 兼容不同 Appium 版本 capabilities 位置
            if not caps and "desiredCapabilities" in session:
                caps = session["desiredCapabilities"]
                
            session_udid = caps.get("udid")
            
            if session_udid == device.udid and session_id:
                logger.info(f"发现设备 {device.udid} 的孤儿会话 {session_id}，正在终止...")
                try:
                    delete_resp = httpx.delete(f"{base_url}/session/{session_id}", timeout=5.0)
                    if delete_resp.status_code == 200:
                        killed_count += 1
                        logger.info(f"成功删除孤儿会话 {session_id}")
                except Exception as e:
                    logger.error(f"删除会话 {session_id} 失败: {e}")
        
        return killed_count
                    
    except Exception as e:
        # Appium Server 可能不可达
        logger.warning(f"检查 {device.appium_server_url} 的会话时出错: {e}")
        return 0


@celery_app.task
def cleanup_stuck_plan_executions():
    """
    清理卡住的测试计划执行
    
    检测规则：
    1. TestPlanExecution 状态为 running
    2. 计划级别超时：开始时间超过 timeout_minutes（从测试计划配置读取）
    3. 设备级别超时：ExecutionDevice 运行时间超过计划的 timeout_minutes（不再使用硬编码的30分钟）
    4. 或者其关联的所有 ExecutionDevice 都已完成但状态未更新
    
    处理方式：
    1. 只标记真正超时的 ExecutionDevice 为 failed（不是一刀切所有任务）
    2. 释放对应的设备
    3. 更新 Execution 和 TestPlanExecution 的统计和状态
    """
    from datetime import datetime, timedelta
    from app.models.test_plan import TestPlan, TestPlanExecution, TestPlanStatusEnum
    from app.models.execution import Execution, ExecutionDevice
    from app.services.test_plan_service import TestPlanService
    
    db = SessionLocal()
    try:
        # 查询所有运行中的测试计划执行
        running_plan_execs = db.query(TestPlanExecution).filter(
            TestPlanExecution.status == TestPlanStatusEnum.running
        ).all()
        
        cleaned_count = 0
        total_failed_tasks = 0
        
        for plan_exec in running_plan_execs:
            try:
                # 获取测试计划的超时配置
                plan = db.query(TestPlan).filter(TestPlan.id == plan_exec.test_plan_id).first()
                timeout_minutes = plan.timeout_minutes if plan and plan.timeout_minutes else 60
                
                # 检查计划级别是否超时
                plan_is_timeout = False
                plan_elapsed_minutes = 0
                
                if plan_exec.started_at:
                    elapsed = datetime.now() - plan_exec.started_at
                    plan_elapsed_minutes = elapsed.total_seconds() / 60
                    
                    if elapsed > timedelta(minutes=timeout_minutes):
                        plan_is_timeout = True
                        logger.warning(
                            f"测试计划执行 {plan_exec.id} (计划: {plan.name if plan else 'unknown'}) "
                            f"已超时 (已运行 {plan_elapsed_minutes:.1f} 分钟，超时设置 {timeout_minutes} 分钟)"
                        )
                
                # 查询所有关联的 ExecutionDevice
                exec_devices = db.query(ExecutionDevice).join(Execution).filter(
                    Execution.plan_execution_id == plan_exec.id
                ).all()
                
                # 检查是否所有设备任务都已完成（含手动取消）
                FINISHED_STATUSES = ["success", "failed", "cancelled"]
                all_devices_done = all(
                    ed.status in FINISHED_STATUSES
                    for ed in exec_devices
                )
                
                # 检查每个设备任务是否超时（使用计划的 timeout_minutes，不再硬编码）
                stuck_devices = []
                for ed in exec_devices:
                    if ed.status in ["running", "pending"]:
                        task_elapsed = None
                        start_time = ed.started_at or ed.created_at
                        
                        if start_time:
                            task_elapsed = datetime.now() - start_time
                            task_elapsed_minutes = task_elapsed.total_seconds() / 60
                            
                            # 使用计划的 timeout_minutes 而不是硬编码的30分钟
                            if task_elapsed > timedelta(minutes=timeout_minutes):
                                stuck_devices.append({
                                    'device': ed,
                                    'elapsed_minutes': task_elapsed_minutes
                                })
                
                # 处理超时的情况
                if plan_is_timeout or stuck_devices:
                    failed_count = 0
                    
                    # 只标记真正超时的设备任务，不是所有任务
                    if plan_is_timeout:
                        # 如果整个计划超时，标记所有 running/pending 的任务
                        for ed in exec_devices:
                            if ed.status in ["running", "pending"]:
                                _mark_device_execution_failed(
                                    ed, db, 
                                    f"测试计划超时（已运行{plan_elapsed_minutes:.0f}分钟），被系统自动标记为失败"
                                )
                                failed_count += 1
                    else:
                        # 只标记真正卡住的设备任务
                        for stuck_info in stuck_devices:
                            ed = stuck_info['device']
                            elapsed_min = stuck_info['elapsed_minutes']
                            _mark_device_execution_failed(
                                ed, db,
                                f"设备任务超时（已运行{elapsed_min:.0f}分钟，超时设置{timeout_minutes}分钟），被系统自动标记为失败"
                            )
                            failed_count += 1
                    
                    if failed_count > 0:
                        db.commit()
                        total_failed_tasks += failed_count
                        logger.info(f"测试计划执行 {plan_exec.id}: 已标记 {failed_count} 个超时任务为失败")
                        cleaned_count += 1
                
                # 无论是否超时，都尝试更新统计
                plan_service = TestPlanService(db)
                plan_service.update_execution_stats(plan_exec.id)
                
                # 如果所有设备都完成但状态仍为 running，强制刷新
                db.refresh(plan_exec)
                if all_devices_done and plan_exec.status == TestPlanStatusEnum.running:
                    logger.info(f"测试计划执行 {plan_exec.id}: 所有设备已完成但状态未更新，强制更新")
                    cleaned_count += 1
                    
            except Exception as e:
                logger.error(f"处理测试计划执行 {plan_exec.id} 时出错: {e}")
                db.rollback()
                continue
        
        if cleaned_count > 0:
            logger.info(
                f"清理任务完成：修复了 {cleaned_count} 个卡住的测试计划执行，"
                f"标记了 {total_failed_tasks} 个超时任务为失败"
            )
        
        return {
            "cleaned_count": cleaned_count, 
            "failed_tasks_count": total_failed_tasks,
            "checked_count": len(running_plan_execs)
        }
        
    finally:
        db.close()


def _mark_device_execution_failed(exec_device: ExecutionDevice, db: Session, error_msg: str):
    """
    标记设备执行任务为失败并释放设备
    
    Args:
        exec_device: ExecutionDevice 对象
        db: 数据库会话
        error_msg: 错误信息
    """
    exec_device.status = "failed"
    exec_device.last_error = error_msg
    exec_device.finished_at = datetime.now()

    from app.services.execution_service import ExecutionService
    ExecutionService(db).release_device_if_no_active_executions(exec_device.device_id)


@celery_app.task
def cleanup_old_logs():
    """
    清理旧日志文件（保留10天）
    
    说明：
    - worker.log 和 backend.log 由 TimedRotatingFileHandler 自动轮转和清理
    - beat.log 是 WARNING 级别，几乎无输出，无需轮转
    - appium.log 每天轮转一次
    """
    import time
    import shutil
    from datetime import datetime
    from pathlib import Path
    
    log_dir = Path("logs")
    if not log_dir.exists():
        return {"error": "logs directory not found"}
    
    retention_days = 10
    current_time = time.time()
    retention_seconds = retention_days * 24 * 3600
    
    rotated_files = []
    removed_files = []
    
    # 1. 轮转 appium.log
    appium_log = log_dir / "appium.log"
    if appium_log.exists() and appium_log.stat().st_size > 0:
        today = datetime.now().strftime("%Y-%m-%d")
        rotated_name = f"appium.log.{today}"
        rotated_path = log_dir / rotated_name
        
        # 如果今天已经轮转过了，先删除
        if rotated_path.exists():
            rotated_path.unlink()
        
        # 重命名文件
        appium_log.rename(rotated_path)
        rotated_files.append(rotated_name)
        logger.info(f"已轮转 Appium 日志: {rotated_name}")
    
    # 2. 清理旧的 appium 日志
    for log_file in log_dir.glob("appium*.log.*"):
        try:
            file_age = current_time - log_file.stat().st_mtime
            if file_age > retention_seconds:
                log_file.unlink()
                removed_files.append(str(log_file.name))
                logger.info(f"已删除旧日志: {log_file.name}")
        except Exception as e:
            logger.error(f"删除日志文件失败 {log_file.name}: {e}")
    
    return {
        "rotated_count": len(rotated_files),
        "rotated_files": rotated_files,
        "removed_count": len(removed_files),
        "removed_files": removed_files
    }
