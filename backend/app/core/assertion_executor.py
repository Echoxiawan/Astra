"""
断言执行器

负责执行测试步骤的断言验证
"""
import time
from typing import Tuple, Optional, TYPE_CHECKING

from app.core.logger import get_logger
from app.models.execution import ExecutionStepResult, AssertionStatusEnum

if TYPE_CHECKING:
    from app.core.app_driver import AppDriver
    from app.services.ai_service import AIService
    from app.services.screenshot_service import ScreenshotService
    from app.models.test_case import TestStep

logger = get_logger()


class AssertionExecutor:
    """断言执行器"""
    
    # 断言重试配置
    MAX_RETRIES = 3
    RETRY_INTERVAL = 3  # 秒
    
    def __init__(
        self,
        driver: "AppDriver",
        ai_service: "AIService",
        screenshot_service: "ScreenshotService",
        platform: str,
        app_name: str,
        execution_device_id: int
    ):
        """
        初始化断言执行器
        
        Args:
            driver: Appium驱动
            ai_service: AI服务
            screenshot_service: 截图服务
            platform: 平台类型
            app_name: 应用名称
            execution_device_id: 执行设备ID
        """
        self.driver = driver
        self.ai_service = ai_service
        self.screenshot_service = screenshot_service
        self.platform = platform
        self.app_name = app_name
        self.execution_device_id = execution_device_id
        self.logger = logger
    
    def execute_assertions(
        self,
        step: "TestStep",
        step_result: ExecutionStepResult
    ) -> Tuple[bool, Optional[str]]:
        """
        执行 AI 断言（纯截图模式，不传 XML 节省 token）
        支持重试机制：失败时重试3次，每次间隔3秒，每次重新截图
        
        Args:
            step: 测试步骤
            step_result: 步骤结果记录
            
        Returns:
            (断言结果, 截图路径)
        """
        has_expected_result = bool(step.expected_result)
        has_expected_image = bool(step.expected_image_url)
        
        # 无断言条件时，仍需截图作为最终状态
        if not has_expected_result and not has_expected_image:
            screenshot_path = self._capture_final_screenshot(step)
            step_result.assertion_status = AssertionStatusEnum.not_applicable
            return True, screenshot_path
        
        for attempt in range(self.MAX_RETRIES):
            if attempt > 0:
                self.logger.info(
                    f"⏳ 断言重试 ({attempt}/{self.MAX_RETRIES-1})，"
                    f"等待 {self.RETRY_INTERVAL} 秒..."
                )
                time.sleep(self.RETRY_INTERVAL)
            
            # 每次重试都重新截图
            self.logger.info(f"📸 捕获断言截图（第 {attempt + 1} 次）...")
            screenshot_data = self.driver.get_screenshot_as_bytes()
            screenshot_path = self.screenshot_service.save_screenshot(
                screenshot_data,
                self.execution_device_id,
                step.id,
                suffix=f"_attempt{attempt + 1}"
            )
            self.logger.info(f"✓ 断言截图已保存: {screenshot_path}")
            
            # 执行断言验证
            all_passed, passed, failed, total = self._do_assertion_check(
                step, screenshot_path, screenshot_data
            )
            
            if all_passed:
                self.logger.info(
                    f"✅ 断言通过（第 {attempt + 1} 次尝试）: {passed}/{total}"
                )
                step_result.assertion_status = AssertionStatusEnum.passed
                step_result.assertion_total = total
                step_result.assertion_passed = passed
                step_result.assertion_failed = 0
                return True, screenshot_path
            
            if attempt < self.MAX_RETRIES - 1:
                self.logger.warning("⚠️ 断言未通过，将重试...")
        
        # 所有重试都失败
        self.logger.error(
            f"❌ 断言失败（已重试 {self.MAX_RETRIES} 次）: {failed}/{total}"
        )
        step_result.assertion_status = AssertionStatusEnum.failed
        step_result.assertion_total = total
        step_result.assertion_passed = passed
        step_result.assertion_failed = failed
        step_result.error_message = (
            f"断言失败（重试 {self.MAX_RETRIES} 次）: {failed}/{total}"
        )
        return False, screenshot_path
    
    def _capture_final_screenshot(self, step: "TestStep") -> str:
        """捕获最终截图（无断言时使用）"""
        self.logger.info("📸 捕获步骤最终截图（无断言）...")
        screenshot_data = self.driver.get_screenshot_as_bytes()
        screenshot_path = self.screenshot_service.save_screenshot(
            screenshot_data,
            self.execution_device_id,
            step.id,
            suffix="_final"
        )
        self.logger.info(f"✓ 最终截图已保存: {screenshot_path}")
        return screenshot_path
    
    def _do_assertion_check(
        self,
        step: "TestStep",
        screenshot_path: str,
        screenshot_data: bytes
    ) -> Tuple[bool, int, int, int]:
        """
        执行实际的断言检查
        
        Returns:
            (all_passed, passed, failed, total)
        """
        has_expected_result = bool(step.expected_result)
        has_expected_image = bool(step.expected_image_url)
        
        all_passed = True
        total = 0
        passed = 0
        failed = 0
        
        # 1. AI 文本断言
        if has_expected_result:
            total += 1
            text_passed = self._verify_text_assertion(step, screenshot_path)
            if text_passed:
                passed += 1
            else:
                failed += 1
                all_passed = False
        
        # 2. AI 图片断言
        if has_expected_image:
            total += 1
            image_passed = self._verify_image_assertion(
                step, screenshot_path, screenshot_data
            )
            if image_passed:
                passed += 1
            else:
                failed += 1
                all_passed = False
        
        self.logger.info(
            f"断言检查结果: all_passed={all_passed}, "
            f"passed={passed}, failed={failed}, total={total}"
        )
        
        return (all_passed, passed, failed, total)
    
    def _verify_text_assertion(
        self,
        step: "TestStep",
        screenshot_path: str
    ) -> bool:
        """验证文本断言"""
        self.logger.info(
            f"🤖 AI 验证期望结果（纯截图模式）: '{step.expected_result}'"
        )
        try:
            ai_result = self.ai_service.verify_result_sync(
                expected_result=step.expected_result,
                page_source=None,  # 不传 XML 节省 token
                platform=self.platform,
                app_name=self.app_name,
                screenshot_path=screenshot_path
            )
            
            ai_passed = ai_result.get('passed', False)
            confidence = ai_result.get('confidence', 0)
            reason = ai_result.get('reason', '')
            
            self.logger.info(
                f"🤖 AI 验证结果: passed={ai_passed}, "
                f"confidence={confidence}, reason={reason}"
            )
            
            return ai_passed
            
        except Exception as e:
            self.logger.error(f"❌ AI 验证失败: {e}")
            return False
    
    def _verify_image_assertion(
        self,
        step: "TestStep",
        screenshot_path: str,
        screenshot_data: bytes
    ) -> bool:
        """验证图片断言"""
        self.logger.info(
            f"🖼️ AI 验证期望截图: '{step.expected_image_url}'"
        )
        try:
            expected_image_data = self._fetch_expected_image(
                step.expected_image_url
            )
            
            ai_result = self.ai_service.compare_images_sync(
                expected_image_url=step.expected_image_url,
                expected_image_data=expected_image_data,
                actual_screenshot_path=screenshot_path,
                actual_screenshot_data=screenshot_data,
                platform=self.platform,
                app_name=self.app_name
            )
            
            matched = ai_result.get('matched', False)
            similarity = ai_result.get('similarity', 0)
            ai_passed = matched or similarity >= 0.8
            
            self.logger.info(
                f"🖼️ AI 图片比较: matched={matched}, similarity={similarity:.2%}"
            )
            
            return ai_passed
            
        except Exception as e:
            self.logger.error(f"❌ AI 图片验证失败: {e}")
            return False
    
    def _fetch_expected_image(self, image_url: str) -> Optional[bytes]:
        """获取期望图片数据"""
        if not image_url.startswith(('http://', 'https://')):
            return None
        
        expected_image_data = None
        
        # 方法1：从 OSS 获取
        try:
            from app.services.oss_service import get_oss_service
            oss_service = get_oss_service()
            
            if oss_service.is_enabled():
                object_key = oss_service.get_object_key_from_url(image_url)
                if object_key:
                    expected_image_data = oss_service.get_file(object_key)
                    if expected_image_data:
                        self.logger.info("✓ 从 OSS 获取期望图片成功")
                        return expected_image_data
        except Exception as e:
            self.logger.debug(f"OSS 获取图片失败: {e}")
        
        # 方法2：HTTP 下载
        try:
            import httpx
            with httpx.Client(timeout=30.0, verify=False) as client:
                resp = client.get(image_url)
                if resp.status_code == 200:
                    expected_image_data = resp.content
                    self.logger.info("✓ 从 HTTP 下载期望图片成功")
                else:
                    self.logger.warning(
                        f"HTTP 下载期望图片失败: {resp.status_code}"
                    )
        except Exception as e:
            self.logger.warning(f"HTTP 下载期望图片异常: {e}")
        
        return expected_image_data
