"""
语言切换处理器

负责处理APP内的语言切换逻辑，支持多语言界面
"""
import time
from typing import Optional, TYPE_CHECKING

from app.core.logger import get_logger

if TYPE_CHECKING:
    from app.core.app_driver import AppDriver
    from app.core.executor import ActionExecutor
    from app.services.ai_service import AIService
    from app.services.screenshot_service import ScreenshotService

logger = get_logger()


class LanguageHandler:
    """APP语言切换处理器"""
    
    def __init__(
        self,
        driver: "AppDriver",
        executor: "ActionExecutor",
        ai_service: "AIService",
        screenshot_service: "ScreenshotService",
        platform: str,
        app_name: str,
        execution_device_id: int
    ):
        """
        初始化语言处理器
        
        Args:
            driver: Appium驱动
            executor: 动作执行器
            ai_service: AI服务
            screenshot_service: 截图服务
            platform: 平台类型 (android/ios)
            app_name: 应用名称
            execution_device_id: 执行设备ID
        """
        self.driver = driver
        self.executor = executor
        self.ai_service = ai_service
        self.screenshot_service = screenshot_service
        self.platform = platform.lower()
        self.app_name = app_name
        self.execution_device_id = execution_device_id
        self.logger = logger
    
    def switch_to_arabic(self) -> bool:
        """
        在登录页切换到阿拉伯语
        
        Returns:
            是否切换成功
        """
        self.logger.info("📱 在登录页切换到阿拉伯语...")
        
        # 查找并点击 "العربية" 按钮
        switch_clicked = False
        target_texts = ["العربية", "Arabic", "عربي"]
        
        for target_text in target_texts:
            try:
                if self.platform == "android":
                    xpath = f"//*[@text='{target_text}' or contains(@text, '{target_text}') or contains(@content-desc, '{target_text}')]"
                else:  # iOS
                    xpath = f"//*[@label='{target_text}' or @name='{target_text}' or contains(@label, '{target_text}')]"
                
                element = self.driver.find_element("xpath", xpath, timeout=5)
                if element:
                    element.click()
                    switch_clicked = True
                    self.logger.info(f"✓ 点击了 '{target_text}' 切换语言")
                    break
            except Exception:
                continue
        
        if not switch_clicked:
            switch_clicked = self._switch_with_ai()
        
        if switch_clicked:
            self.logger.info("✓ 语言已切换为阿拉伯语")
            time.sleep(2)  # 等待页面刷新
            return True
        else:
            self.logger.warning("⚠️ 未能切换语言")
            return False
    
    def _switch_with_ai(self) -> bool:
        """使用AI辅助切换语言"""
        self.logger.warning("未能找到语言切换按钮，尝试使用 AI...")
        try:
            page_source = self.driver.get_page_source()
            screenshot_data = self.driver.get_screenshot_as_bytes()
            screenshot_path = self.screenshot_service.save_screenshot(
                screenshot_data, self.execution_device_id, 0, suffix="_lang_switch"
            )
            
            # 第一次传完整 XML，空响应重试时由 AI 服务内部按需压缩
            ai_response = self.ai_service.get_action_sync(
                nl_instruction="点击页面顶部右侧的 العربية 阿拉伯语按钮切换语言",
                page_source=page_source,
                platform=self.platform,
                app_name=self.app_name,
                screenshot_path=screenshot_path
            )
            
            if ai_response:
                self.executor.execute(ai_response)
                return True
                
        except Exception as e:
            self.logger.error(f"AI 切换语言失败: {e}")
        
        return False
    
    def ensure_on_login_input_page(self) -> None:
        """
        确保已进入真正的登录输入页面（有手机号/邮箱输入框）
        
        如果 scheme 跳转后仍在欢迎页，则点击登录按钮进入真正的登录页
        """
        self.logger.info("🔍 检查是否在登录输入页...")
        
        try:
            page_source = self.driver.get_page_source()
            
            # 登录输入页的特征
            input_page_indicators = [
                "Phone", "Email", "الهاتف", "البريد",
                "+966", "966", "+971",
                "OTP", "SMS", "WhatsApp",
                "手机号", "邮箱"
            ]
            
            # 欢迎页的特征
            welcome_page_indicators = [
                "Log in to ", "تسجيل الدخول إلى",
                "Log in or Sign up", "تسجيل الدخول أو تسجيل"
            ]
            
            is_on_input_page = any(
                indicator in page_source for indicator in input_page_indicators
            )
            is_on_welcome_page = any(
                indicator in page_source for indicator in welcome_page_indicators
            )
            
            if is_on_input_page:
                self.logger.info("✓ 已在登录输入页，无需额外操作")
                return
            
            if is_on_welcome_page:
                self.logger.info("📱 检测到欢迎页，尝试点击登录按钮进入登录页...")
                self._click_login_button_on_welcome_page()
                time.sleep(2)
                return
            
            # 如果都不匹配，尝试点击登录按钮
            self.logger.warning("⚠️ 未检测到登录页特征，尝试点击登录按钮...")
            self._click_login_button_on_welcome_page()
            time.sleep(2)
            
        except Exception as e:
            self.logger.warning(f"检查登录页状态失败: {e}")
    
    def _click_login_button_on_welcome_page(self) -> bool:
        """在欢迎页点击登录按钮"""
        login_keywords = [
            "登录", "登陆", "Log in", "Login",
            "Sign in", "تسجيل الدخول", "دخول"
        ]
        
        for keyword in login_keywords:
            try:
                if self.platform == "android":
                    xpath = f"//*[contains(@text, '{keyword}') or contains(@content-desc, '{keyword}')]"
                else:
                    xpath = f"//*[contains(@label, '{keyword}') or contains(@name, '{keyword}')]"
                
                element = self.driver.find_element("xpath", xpath, timeout=3)
                if element:
                    location = element.location
                    size = element.size
                    window_size = self.driver.driver.get_window_size()
                    
                    center_x = location['x'] + size['width'] / 2
                    center_y = location['y'] + size['height'] / 2
                    is_left = center_x < window_size['width'] * 0.6
                    is_bottom = center_y > window_size['height'] * 0.4
                    
                    if is_left and is_bottom:
                        element.click()
                        self.logger.info(f"✓ 点击了登录按钮: '{keyword}'")
                        return True
            except Exception:
                continue
        
        self.logger.warning("未能找到欢迎页登录按钮")
        return False
