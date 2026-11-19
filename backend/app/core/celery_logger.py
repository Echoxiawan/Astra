"""
Celery 日志配置
按天轮转，保留10天
"""
import logging
import os
import sys
from logging.handlers import TimedRotatingFileHandler
from pathlib import Path

from celery.signals import after_setup_logger, after_setup_task_logger

# 日志目录
LOG_DIR = Path("logs")
LOG_DIR.mkdir(exist_ok=True)

_configured = False


def _add_rotating_file_handler(logger: logging.Logger, log_file: Path, level: int):
    # 避免重复添加
    for handler in logger.handlers:
        if isinstance(handler, TimedRotatingFileHandler) and handler.baseFilename == str(log_file):
            return

    # 移除已有的文件处理器，避免重复写入
    for handler in list(logger.handlers):
        if isinstance(handler, logging.FileHandler):
            logger.removeHandler(handler)

    formatter = logging.Formatter(
        "%(asctime)s - %(name)s - %(levelname)s - %(message)s"
    )
    file_handler = TimedRotatingFileHandler(
        filename=str(log_file),
        when="midnight",
        interval=1,
        backupCount=10,
        encoding="utf-8"
    )
    file_handler.setFormatter(formatter)
    file_handler.setLevel(level)
    file_handler.suffix = "%Y-%m-%d"
    logger.addHandler(file_handler)

    # 保留控制台输出
    if not any(isinstance(h, logging.StreamHandler) for h in logger.handlers):
        console_handler = logging.StreamHandler(sys.stdout)
        console_handler.setFormatter(formatter)
        console_handler.setLevel(level)
        logger.addHandler(console_handler)


def configure_celery_logging():
    """
    为 Celery Worker/Beat 挂载按天轮转的日志文件处理器。
    通过环境变量 CELERY_LOG_FILE 指定日志文件路径。
    """
    global _configured
    if _configured:
        return
    _configured = True

    log_file = os.getenv("CELERY_LOG_FILE")
    if not log_file:
        log_file = str(LOG_DIR / "worker.log")
    log_path = Path(log_file)
    log_path.parent.mkdir(parents=True, exist_ok=True)

    @after_setup_logger.connect
    def _setup_logger(logger, *args, **kwargs):
        loglevel = kwargs.get("loglevel", logger.level or logging.INFO)
        logger.setLevel(loglevel)
        _add_rotating_file_handler(logger, log_path, loglevel)

    @after_setup_task_logger.connect
    def _setup_task_logger(logger, *args, **kwargs):
        loglevel = kwargs.get("loglevel", logger.level or logging.INFO)
        logger.setLevel(loglevel)
        _add_rotating_file_handler(logger, log_path, loglevel)
