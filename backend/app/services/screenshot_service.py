"""
截图服务 - 仅使用阿里云 OSS 存储
"""
import uuid
from datetime import datetime
from typing import Optional, List

from app.database import SessionLocal
from app.models.execution import ExecutionDevice
from app.config import settings
from app.services.oss_service import get_oss_service, OSSService
from app.core.logger import get_logger

logger = get_logger()


class ScreenshotService:
    """截图服务，仅支持阿里云 OSS 存储"""
    
    def __init__(self):
        self._oss_service: Optional[OSSService] = None
    
    @property
    def oss_service(self) -> OSSService:
        if self._oss_service is None:
            self._oss_service = get_oss_service()
        return self._oss_service
    
    def _ensure_oss_enabled(self):
        """确保 OSS 已配置"""
        if not self.oss_service.is_enabled():
            raise RuntimeError("OSS 服务未配置，无法保存截图")
    
    def save_screenshot(
        self,
        data: bytes,
        execution_device_id: int,
        step_id: int,
        suffix: str = ""
    ) -> str:
        """
        保存截图到 OSS
        
        Args:
            data: 截图二进制数据
            execution_device_id: 执行设备ID
            step_id: 步骤ID
            suffix: 文件名后缀
            
        Returns:
            截图 URL
        """
        self._ensure_oss_enabled()
        
        db = SessionLocal()
        try:
            exec_device = db.query(ExecutionDevice).filter(
                ExecutionDevice.id == execution_device_id
            ).first()
            
            if exec_device:
                url = self.oss_service.upload_screenshot(
                    data,
                    plan_id=0,
                    execution_id=exec_device.execution_id,
                    device_id=exec_device.device_id,
                    step_id=step_id,
                    suffix=suffix
                )
                return url
            else:
                raise RuntimeError(f"ExecutionDevice {execution_device_id} 不存在")
        finally:
            db.close()
    
    def save_screenshot_from_driver(
        self,
        driver,
        execution_device_id: int,
        step_id: int,
        suffix: str = ""
    ) -> str:
        """
        从 Appium driver 保存截图
        
        Args:
            driver: AppDriver 实例
            execution_device_id: 执行设备ID
            step_id: 步骤ID
            suffix: 文件名后缀
            
        Returns:
            截图 URL
        """
        screenshot_data = driver.get_screenshot_as_bytes()
        return self.save_screenshot(screenshot_data, execution_device_id, step_id, suffix)
    
    def get_screenshot_url(self, url: str) -> str:
        """
        获取截图访问 URL
        
        Args:
            url: OSS URL
            
        Returns:
            可访问的 URL
        """
        if not url:
            return ""
        if url.startswith("https://"):
            return url.replace("https://", "http://", 1)
        return url
    
    def save_file(self, data: bytes, object_key: str) -> str:
        """
        保存通用文件到 OSS
        
        Args:
            data: 文件二进制数据
            object_key: 对象键（文件路径）
            
        Returns:
            文件 URL
        """
        self._ensure_oss_enabled()
        return self.oss_service.upload_file(data, object_key)
    
    def delete_screenshot(self, url: str) -> bool:
        """
        删除截图
        
        Args:
            url: OSS URL
            
        Returns:
            是否删除成功
        """
        if not url or not url.startswith(('http://', 'https://')):
            return False
        
        object_key = self.oss_service.get_object_key_from_url(url)
        if object_key:
            return self.oss_service.delete_file(object_key)
        return False
    
    def delete_screenshots(self, urls: List[str]) -> int:
        """
        批量删除截图
        
        Args:
            urls: URL 列表
            
        Returns:
            成功删除的数量
        """
        if not self.oss_service.is_enabled():
            return 0
        
        oss_keys = []
        for url in urls:
            if url and url.startswith(('http://', 'https://')):
                key = self.oss_service.get_object_key_from_url(url)
                if key:
                    oss_keys.append(key)
        
        if oss_keys:
            return self.oss_service.delete_files(oss_keys)
        return 0
    
    def delete_execution_screenshots(self, execution_device_id: int) -> int:
        """
        删除某次执行的所有截图
        
        Args:
            execution_device_id: 执行设备ID
            
        Returns:
            删除的文件数量
        """
        if not self.oss_service.is_enabled():
            return 0
        
        base_path = settings.OSS_BASE_PATH.strip('/')
        prefix = f"{base_path}/{settings.OSS_SCREENSHOT_PREFIX}/" if base_path else f"{settings.OSS_SCREENSHOT_PREFIX}/"
        
        # 删除该执行设备相关的所有截图
        return self.oss_service.delete_by_prefix(prefix)
    
    def get_screenshot(self, url: str) -> Optional[bytes]:
        """
        获取截图数据
        
        Args:
            url: OSS URL
            
        Returns:
            截图二进制数据
        """
        if not url or not url.startswith(('http://', 'https://')):
            return None
        
        if self.oss_service.is_enabled():
            object_key = self.oss_service.get_object_key_from_url(url)
            if object_key:
                return self.oss_service.get_file(object_key)
        return None
    
    def copy_screenshot(self, source: str, execution_device_id: int, step_id: int, suffix: str = "") -> Optional[str]:
        """
        复制截图
        
        Args:
            source: 源文件 URL
            execution_device_id: 目标执行设备ID
            step_id: 目标步骤ID
            suffix: 文件名后缀
            
        Returns:
            新截图的 URL
        """
        data = self.get_screenshot(source)
        if data:
            return self.save_screenshot(data, execution_device_id, step_id, suffix)
        return None


_screenshot_service: Optional[ScreenshotService] = None


def get_screenshot_service() -> ScreenshotService:
    """获取截图服务单例"""
    global _screenshot_service
    if _screenshot_service is None:
        _screenshot_service = ScreenshotService()
    return _screenshot_service
