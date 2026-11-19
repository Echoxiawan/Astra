import logging
import sys
import os
import contextvars
from pathlib import Path
from logging.handlers import TimedRotatingFileHandler

_current_execution_id = contextvars.ContextVar("astra_execution_id", default="")
_current_device_name = contextvars.ContextVar("astra_device_name", default="")
_current_device_id = contextvars.ContextVar("astra_device_id", default="")
_current_plan_execution_id = contextvars.ContextVar("astra_plan_execution_id", default="")
_default_record_factory = logging.getLogRecordFactory()


def _is_celery_process() -> bool:
    """判断当前进程是否由 Celery 启动。"""
    argv = " ".join(sys.argv).lower()
    executable = os.path.basename(sys.argv[0]).lower() if sys.argv else ""
    return "celery" in executable or " celery " in f" {argv} "


def _build_log_prefix(
    execution_id: str = "",
    device_name: str = "",
    device_id: str = "",
    plan_execution_id: str = "",
    current_msg: str = "",
) -> str:
    """根据当前消息已有内容补齐执行日志上下文，避免重复注入。"""
    parts = []
    if device_name and "[device=" not in current_msg:
        parts.append(f"[device={device_name}]")
    if device_id and "[device_id=" not in current_msg:
        parts.append(f"[device_id={device_id}]")
    if execution_id and "[exec_id=" not in current_msg:
        parts.append(f"[exec_id={execution_id}]")
    if plan_execution_id and "[plan_exec_id=" not in current_msg:
        parts.append(f"[plan_exec_id={plan_execution_id}]")
    return "".join(parts)


def _inject_log_context(record):
    current_msg = str(record.msg)
    prefix = _build_log_prefix(
        execution_id=_current_execution_id.get(),
        device_name=_current_device_name.get(),
        device_id=_current_device_id.get(),
        plan_execution_id=_current_plan_execution_id.get(),
        current_msg=current_msg,
    )
    if prefix:
        record.msg = f"{prefix} {record.msg}"
    return record


def _execution_record_factory(*args, **kwargs):
    record = _default_record_factory(*args, **kwargs)
    return _inject_log_context(record)


logging.setLogRecordFactory(_execution_record_factory)


class ExecutionContextFilter(logging.Filter):
    """把当前执行上下文注入同一执行链路内的普通日志。"""

    def filter(self, record):
        _inject_log_context(record)
        return True

def setup_logger(name="astra"):
    logger = logging.getLogger(name)
    is_celery_process = _is_celery_process()

    if is_celery_process:
        # Celery worker/beat：移除已有 handler，加自己的控制台 + 文件 handler
        # 不依赖 propagate（celery root logger 默认没有 file handler，
        # 否则日志只能通过 docker logs 看到，容器重建即丢失）
        for handler in list(logger.handlers):
            logger.removeHandler(handler)
        logger.setLevel(logging.DEBUG)
        # propagate=True 让 celery 的 root handler 也能拿到，保持 [ForkPoolWorker-*] 进程标识
        logger.propagate = True

        formatter = logging.Formatter(
            "%(asctime)s - %(name)s - %(levelname)s - %(message)s"
        )

        # 文件 Handler：worker.log，按天轮转，保留 10 天
        log_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "logs")
        try:
            os.makedirs(log_dir, exist_ok=True)
            log_file_path = os.path.join(log_dir, "worker.log")
            file_handler = TimedRotatingFileHandler(
                log_file_path,
                when="midnight",
                interval=1,
                backupCount=10,
                encoding="utf-8",
            )
            file_handler.suffix = "%Y-%m-%d"
            file_handler.setFormatter(formatter)
            file_handler.setLevel(logging.DEBUG)
            file_handler.addFilter(ExecutionContextFilter())
            logger.addHandler(file_handler)
        except Exception:
            # 文件 handler 加载失败也不影响 worker 正常运行
            pass

        return logger

    # 非 Celery 进程如果已经配置过 handler，直接返回避免重复添加
    if logger.handlers:
        logger.propagate = False
        return logger
        
    logger.setLevel(logging.DEBUG)
    # Web/API 进程使用 Astra 自己的 handler，禁止向上传播避免重复打印。
    logger.propagate = False

    # 格式化
    formatter = logging.Formatter(
        "%(asctime)s - %(name)s - %(levelname)s - %(message)s"
    )

    # 控制台 Handler
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setFormatter(formatter)
    console_handler.setLevel(logging.INFO)
    console_handler.addFilter(ExecutionContextFilter())
    logger.addHandler(console_handler)
    
    # 文件 Handler - 确保日志目录存在
    log_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "logs")
    os.makedirs(log_dir, exist_ok=True)

    celery_log_file = os.getenv("CELERY_LOG_FILE")
    if celery_log_file:
        log_path = Path(celery_log_file)
        if not log_path.is_absolute():
            # 获取 backend 根目录，避免在 logs/ 下继续叠加 logs/
            backend_root = os.path.dirname(log_dir)
            log_path = Path(backend_root) / log_path
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_file_path = str(log_path)
    else:
        log_file_path = os.path.join(log_dir, "backend.log")
    
    # 按日期轮转日志，保留10天
    file_handler = TimedRotatingFileHandler(
        log_file_path,
        when="midnight",  # 每天午夜轮转
        interval=1,       # 每1天
        backupCount=10,   # 保留10天
        encoding="utf-8"
    )
    file_handler.suffix = "%Y-%m-%d"  # 日志文件后缀格式
    file_handler.setFormatter(formatter)
    file_handler.setLevel(logging.DEBUG)
    file_handler.addFilter(ExecutionContextFilter())
    logger.addHandler(file_handler)

    return logger

# 初始化全局 Logger
logger = setup_logger()

def get_logger():
    return logger


def get_current_plan_execution_id() -> str:
    """获取当前执行链路所属测试计划 ID，供共享资源按计划隔离。"""
    return _current_plan_execution_id.get()


def set_execution_log_context(
    execution_id: str = "",
    device_name: str = "",
    device_id: str = "",
    plan_execution_id: str = "",
):
    """设置当前执行日志上下文，返回 token 字典供 finally 恢复。"""
    return {
        "execution_id": _current_execution_id.set(str(execution_id) if execution_id else ""),
        "device_name": _current_device_name.set(str(device_name) if device_name else ""),
        "device_id": _current_device_id.set(str(device_id) if device_id else ""),
        "plan_execution_id": _current_plan_execution_id.set(str(plan_execution_id) if plan_execution_id else ""),
    }


def reset_execution_log_context(token):
    """恢复当前执行日志上下文。"""
    if token is not None:
        if isinstance(token, dict):
            for key, context_var in (
                ("device_id", _current_device_id),
                ("device_name", _current_device_name),
                ("execution_id", _current_execution_id),
                ("plan_execution_id", _current_plan_execution_id),
            ):
                context_token = token.get(key)
                if context_token is not None:
                    context_var.reset(context_token)
        else:
            # 兼容旧调用方只传 execution_id token 的情况。
            _current_execution_id.reset(token)


class DeviceLoggerAdapter(logging.LoggerAdapter):
    """带设备标识的日志适配器"""
    
    def process(self, msg, kwargs):
        device_name = self.extra.get('device_name', '未知设备')
        device_id = self.extra.get('device_id')
        execution_id = self.extra.get('execution_id')
        plan_execution_id = self.extra.get('plan_execution_id')
        prefix = _build_log_prefix(
            execution_id=str(execution_id) if execution_id else "",
            device_name=str(device_name) if device_name else "",
            device_id=str(device_id) if device_id else "",
            plan_execution_id=str(plan_execution_id) if plan_execution_id else "",
            current_msg=str(msg),
        )
        if execution_id and not prefix:
            prefix = f"[exec_id={execution_id}]"
        return f"{prefix} {msg}" if prefix else msg, kwargs


def get_device_logger(device_name: str, device_id: str = "", execution_id: str = "", plan_execution_id: str = ""):
    """获取带设备标识的 logger"""
    return DeviceLoggerAdapter(logger, {
        'device_name': device_name,
        'device_id': device_id,
        'execution_id': execution_id,
        'plan_execution_id': plan_execution_id,
    })
