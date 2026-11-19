from typing import Optional
from app.core.app_driver import AppDriver
from app.core.executor import ActionExecutor
from app.core.execution.context import ExecutionContext
from app.services.ai_service import AIService
from app.services.screenshot_service import get_screenshot_service

class SessionManager:
    """负责管理 Appium 会话生命周期"""
    
    def __init__(self, ctx: ExecutionContext):
        self.ctx = ctx
        self.ai_service = AIService()
        self.screenshot_service = get_screenshot_service()

    def resolve_bundle_id(self) -> Optional[str]:
        """解析当前执行的 Bundle ID"""
        if self.ctx.execution and self.ctx.device:
            platform = self.ctx.device.platform.value.lower()
            if platform == "android" and self.ctx.execution.android_version:
                return self.ctx.execution.android_version.bundle_id
            elif platform == "ios" and self.ctx.execution.ios_version:
                return self.ctx.execution.ios_version.bundle_id
        return None

    def init_driver(self) -> None:
        """初始化 AppDriver 对象"""
        platform = self.ctx.device.platform.value
        device_info = {
            "id": self.ctx.device.id,
            "name": self.ctx.device.name,
            "platform": platform,
            "udid": self.ctx.device.udid,
            "appium_server_url": self.ctx.device.appium_server_url
        }
        if platform.lower() == "ios":
            from app.services.ios_host_config_service import resolve_ios_xcode_config
            device_info["ios_xcode_config"] = resolve_ios_xcode_config(
                self.ctx.db,
                self.ctx.device.appium_server_url,
            )
        
        bundle_id = self.resolve_bundle_id() or ""
        from app.utils.app_launch_args import resolve_launch_arguments
        
        app_info = {
            "name": self.ctx.app.name if self.ctx.app else "Unknown",
            "bundle_id": bundle_id,
            "install_path": getattr(self.ctx.app, 'install_path', None) if self.ctx.app else None,
            "launch_arguments": resolve_launch_arguments(self.ctx.app, platform),
        }
        
        self.ctx.driver = AppDriver(device_info, app_info, device_logger=self.ctx.logger)

    def start_blank_session(self) -> None:
        """启动空白会话（仅用于安装卸载）"""
        if not self.ctx.driver:
            self.init_driver()
        self.ctx.logger.info("🔌 启动 Appium 会话（安装模式）...")
        self.ctx.driver.start_blank_session()

    def stop_session(self) -> None:
        """停止会话"""
        if self.ctx.driver:
            self.ctx.driver.stop_session()

    def start_session(self) -> None:
        """启动正式会话（打开APP）"""
        if not self.ctx.driver:
            self.init_driver()
        self.ctx.logger.info("🔄 重启 Appium 会话（运行模式）...")
        self.ctx.driver.stop_session()  # 确保之前的已停止
        self.ctx.driver.start_session()
        
    def init_executor(self) -> None:
        """初始化 ActionExecutor"""
        def record_action(action):
            record = dict(self.ctx.action_trace_context)
            record["action"] = action
            self.ctx.action_trace.append(record)

        self.ctx.executor = ActionExecutor(self.ctx.driver, {
            "platform": self.ctx.device.platform.value,
            "udid": self.ctx.device.udid,
            "bundle_id": self.resolve_bundle_id()
        }, execution_logger=self.ctx.logger, action_recorder=record_action)
        
    def init_popup_detector(self) -> None:
        """初始化弹窗检测器"""
        from app.core.popup_detector import get_popup_detector
        self.ctx.popup_detector = get_popup_detector(
            driver=self.ctx.driver,
            executor=self.ctx.executor,
            ai_service=self.ai_service,
            screenshot_service=self.screenshot_service,
            platform=self.ctx.device.platform.value,
            app_name=self.ctx.app.name if self.ctx.app else "Unknown",
            execution_device_id=self.ctx.execution_device_id,
            app_language=self.ctx.execution.app_language
        )

    def ensure_session(self) -> bool:
        """确保会话有效"""
        return self.ctx.driver.ensure_session()
