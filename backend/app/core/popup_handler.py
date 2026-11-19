"""
弹窗处理器

负责处理各种系统弹窗和应用内弹窗
"""
import time
from typing import Optional, TYPE_CHECKING

from app.core.logger import get_logger

if TYPE_CHECKING:
    from app.core.app_driver import AppDriver

logger = get_logger()


class PopupHandler:
    """弹窗处理器"""
    
    # 允许按钮的多语言关键词
    ALLOW_KEYWORDS = [
        # 英文
        "Allow", "OK", "Continue", "Accept",
        # 中文
        "允许", "好", "继续", "接受",
        # 阿拉伯语
        "السماح", "موافق",
    ]
    
    # 关闭按钮的多语言关键词
    CLOSE_KEYWORDS = [
        "×", "关闭", "Close", "跳过", "Skip",
        "我知道了", "Got it", "不再显示", "稍后", "取消"
    ]
    
    def __init__(self, driver: "AppDriver", platform: str):
        """
        初始化弹窗处理器
        
        Args:
            driver: Appium驱动
            platform: 平台类型
        """
        self.driver = driver
        self.platform = platform.lower()
        self.logger = logger
    
    def handle_ios_permission_alerts(self, max_attempts: int = 5) -> int:
        """
        处理 iOS 系统授权弹窗
        
        Args:
            max_attempts: 最大尝试次数
            
        Returns:
            处理的弹窗数量
        """
        self.logger.info("📱 [iOS] 处理系统授权弹窗...")
        alerts_handled = 0
        
        for attempt in range(max_attempts):
            try:
                time.sleep(1.5)
                
                # 方法1: 使用 Appium 的 alert 处理
                if self._try_accept_alert():
                    alerts_handled += 1
                    continue
                
                # 方法2: 通过 xpath 查找允许按钮
                if self._try_click_allow_button():
                    alerts_handled += 1
                else:
                    # 没有找到任何允许按钮
                    if alerts_handled > 0:
                        self.logger.info(
                            f"✓ iOS 授权弹窗处理完成，共处理 {alerts_handled} 个弹窗"
                        )
                    else:
                        self.logger.info("未检测到 iOS 授权弹窗")
                    break
                    
            except Exception as e:
                self.logger.debug(f"处理授权弹窗时出错: {e}")
                break
        
        if alerts_handled > 0:
            self.logger.info(f"📱 [iOS] 共处理了 {alerts_handled} 个授权弹窗")
        else:
            self.logger.info("📱 [iOS] 未检测到需要处理的授权弹窗")
        
        return alerts_handled
    
    def _try_accept_alert(self) -> bool:
        """尝试使用Appium的alert接受"""
        try:
            alert_text = self.driver.driver.switch_to.alert.text
            self.logger.info(f"检测到系统弹窗: {alert_text[:50]}...")
            self.driver.driver.switch_to.alert.accept()
            self.logger.info("✓ 已点击允许（通过 alert.accept）")
            return True
        except Exception:
            return False
    
    def _try_click_allow_button(self) -> bool:
        """尝试点击允许按钮"""
        for keyword in self.ALLOW_KEYWORDS:
            try:
                xpath = f"//*[@name='{keyword}' or @label='{keyword}' or contains(@name, '{keyword}')]"
                element = self.driver.find_element("xpath", xpath, timeout=2)
                if element:
                    element.click()
                    self.logger.info(f"✓ 已点击允许按钮: '{keyword}'")
                    return True
            except Exception:
                continue
        return False
    
    def try_close_popup(self) -> bool:
        """
        尝试关闭当前页面上的弹窗
        
        Returns:
            是否成功关闭弹窗
        """
        for keyword in self.CLOSE_KEYWORDS:
            try:
                if self.platform == "android":
                    xpath = f"//*[@text='{keyword}' or @content-desc='{keyword}' or contains(@text, '{keyword}')]"
                else:
                    xpath = f"//*[@label='{keyword}' or @name='{keyword}' or contains(@label, '{keyword}')]"
                
                element = self.driver.find_element("xpath", xpath, timeout=2)
                if element:
                    element.click()
                    self.logger.info(f"✓ 关闭弹窗: '{keyword}'")
                    return True
            except Exception:
                continue
        
        return False
