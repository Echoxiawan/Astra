import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.config import settings
from app.database import engine, Base
from app.api import devices, apps, modules, test_cases, test_plans, executions, reports, files, auth, appium_servers
from app.api import test_suites, draft_cases
from app.api import settings as global_settings
from app.api import monitor
from app.api.websocket import router as ws_router
from app.services.device_sync_background import get_device_sync_bg
import app.models  # 确保所有模型被导入
from app.core.logger import get_logger

logger = get_logger()

Base.metadata.create_all(bind=engine)


@asynccontextmanager
async def lifespan(app):
    sync_bg = get_device_sync_bg()
    await sync_bg.start()
    logger.info(f"设备同步服务已启动 (间隔: {settings.DEVICE_SYNC_INTERVAL}秒)")
    yield
    await sync_bg.stop()
    logger.info("设备同步服务已停止")


app = FastAPI(
    title=settings.APP_NAME,
    version="1.0.0",
    description="Astra - AI-driven mobile UI automation testing platform",
    lifespan=lifespan
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# 添加请求日志中间件
from app.middleware.request_logging import RequestLoggingMiddleware
app.add_middleware(RequestLoggingMiddleware)

# 添加请求体捕获中间件（用于操作日志记录原始请求体）
from app.middleware.body_capture import RequestBodyCaptureMiddleware
app.add_middleware(RequestBodyCaptureMiddleware)

# 自定义请求验证异常处理器（解决 bytes 解码失败问题）
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request, exc):
    """处理请求验证异常，避免 bytes 解码失败"""
    def safe_encode_error(error):
        """安全编码错误信息"""
        result = {}
        for key, value in error.items():
            if isinstance(value, bytes):
                # 尝试解码，失败则用 latin-1
                try:
                    result[key] = value.decode('utf-8')
                except UnicodeDecodeError:
                    result[key] = value.decode('latin-1', errors='replace')
            elif isinstance(value, (list, tuple)):
                result[key] = [
                    v.decode('latin-1', errors='replace') if isinstance(v, bytes) else v
                    for v in value
                ]
            else:
                result[key] = value
        return result
    
    errors = [safe_encode_error(e) for e in exc.errors()]
    return JSONResponse(
        status_code=422,
        content={"detail": errors}
    )

# 注意：认证和操作日志使用装饰器实现（@require_auth, @log_operation）
# 详见 app/core/decorators.py

# 注意：截图存储已全部迁移到 OSS，不再使用本地存储

# 注册路由（auth 路由无需认证）
app.include_router(auth.router, prefix="/api/auth", tags=["Auth"])
app.include_router(devices.router, prefix="/api/devices", tags=["Devices"])
app.include_router(devices.group_router, prefix="/api/device-groups", tags=["Device Groups"])
app.include_router(devices.tag_router, prefix="/api/device-tags", tags=["Device Tags"])
app.include_router(apps.router, prefix="/api/apps", tags=["Apps"])
app.include_router(modules.router, prefix="/api", tags=["Modules"])
app.include_router(test_cases.router, prefix="/api/test-cases", tags=["Test Cases"])
app.include_router(test_plans.router, prefix="/api", tags=["Test Plans"])
app.include_router(executions.router, prefix="/api/executions", tags=["Execections"])
app.include_router(reports.router, prefix="/api/reports", tags=["Reports"])
app.include_router(files.router, prefix="/api/files", tags=["Files"])
app.include_router(appium_servers.router, prefix="/api", tags=["Appium Servers"])
app.include_router(test_suites.router, prefix="/api", tags=["Test Suites"])
app.include_router(draft_cases.router, prefix="/api/draft-cases", tags=["Draft Cases"])
app.include_router(global_settings.router, prefix="/api/settings", tags=["系统配置"])
app.include_router(monitor.router, prefix="/api", tags=["监控"])
app.include_router(ws_router, tags=["WebSocket"])

# 挂载静态文件目录，让远程 Appium 可以访问下载的安装包
# URL: /packages/<filename> -> temp/downloads/<filename>
packages_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "temp", "downloads")
os.makedirs(packages_dir, exist_ok=True)

# 无 OSS 演示/本地存储回退模式：挂载 /uploads 静态目录供前端与 Worker 访问截图和脚本
uploads_dir = getattr(settings, "LOCAL_STORAGE_DIR", "/app/uploads")
try:
    os.makedirs(uploads_dir, exist_ok=True)
    app.mount("/uploads", StaticFiles(directory=uploads_dir), name="uploads")
except Exception as _mount_err:
    logger.warning(f"挂载 /uploads 静态目录失败（忽略）: {_mount_err}")

# 安全的安装包下载接口（只允许 .apk 和 .ipa 文件）
from fastapi.responses import FileResponse
from fastapi import HTTPException
import re

@app.get("/packages/{filename}")
async def get_package(filename: str):
    """
    安装包下载接口（供远程 Appium 服务器使用）
    
    安全限制：
    1. 只允许访问 .apk 和 .ipa 文件
    2. 文件名只能包含字母、数字、下划线、连字符和点
    3. 不允许路径遍历（..）
    """
    # 安全校验：文件名格式
    if not re.match(r'^[\w\-\.]+$', filename):
        raise HTTPException(status_code=400, detail="非法文件名")
    
    # 安全校验：禁止路径遍历
    if '..' in filename or '/' in filename or '\\' in filename:
        raise HTTPException(status_code=400, detail="非法路径")
    
    # 安全校验：只允许 .apk 和 .ipa
    if not filename.lower().endswith(('.apk', '.ipa')):
        raise HTTPException(status_code=403, detail="只允许下载 APK/IPA 文件")
    
    file_path = os.path.join(packages_dir, filename)
    
    # 再次验证路径没有逃逸
    if not os.path.abspath(file_path).startswith(os.path.abspath(packages_dir)):
        raise HTTPException(status_code=403, detail="禁止访问")
    
    if not os.path.exists(file_path):
        raise HTTPException(status_code=404, detail="文件不存在")
    
    return FileResponse(file_path, filename=filename)


@app.get("/api/health")
async def health_check():
    return {"status": "ok", "service": settings.APP_NAME}


# 直接运行请使用: cd backend && python run.py
# 或: cd backend && uvicorn app.main:app --reload
