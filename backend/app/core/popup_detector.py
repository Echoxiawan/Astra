"""
弹窗检测与关闭服务

在执行步骤和断言前自动检测并关闭广告弹窗、浮层等干扰元素
"""
from copy import deepcopy
import time
from typing import Optional, Dict, Any, TYPE_CHECKING

from app.core.logger import get_logger

if TYPE_CHECKING:
    from app.core.app_driver import AppDriver
    from app.core.executor import ActionExecutor
    from app.services.ai_service import AIService
    from app.services.screenshot_service import ScreenshotService

logger = get_logger()


class PopupDetector:
    """弹窗检测与关闭服务"""
    
    # 最多尝试关闭的弹窗数量（防止无限循环）
    MAX_POPUP_CLOSE_ATTEMPTS = 3
    
    # 只处理明确可安全跳过、且会遮挡测试目标页面的临时弹窗。
    POPUP_DETECTION_PROMPT = """检查页面是否有会遮挡当前测试目标的【可安全跳过临时弹窗】。

**只关闭以下类型**（必须有明确的关闭/跳过入口）：
- 纯图片广告弹窗：整个弹窗就是一张图片，没有任何输入框或列表
- 全屏遮罩广告：覆盖整个屏幕的推广图片
- 可选更新提示：同时出现 Update/Upgrade/更新 与 Skip/Later/稍后/跳过，点击 Skip/Later
- 新手引导、活动推广：存在 Skip/Close/跳过/关闭/稍后，点击该按钮

**绝对禁止关闭**（返回 action: none）：
- 底部弹出的列表/选择器（如账号选择、日期选择）
- 任何包含业务文字列表的弹窗
- 任何包含输入框的弹窗
- 权限、登录、支付、交易确认、删除确认等业务或系统确认弹窗
- 没有明确 Skip/Later/Close/跳过/稍后/关闭按钮的多选项对话框
- 顶部或底部的提示条/横幅
- 任何有业务数据的弹窗

如果不是100%确定可以安全跳过，请返回：
{"action": "none", "reasoning": "不是可安全跳过的临时弹窗"}

返回关闭动作时必须使用 XML 中真实存在的元素定位器，禁止坐标操作。"""

    def __init__(
        self,
        driver: "AppDriver",
        executor: "ActionExecutor",
        ai_service: "AIService",
        screenshot_service: "ScreenshotService",
        platform: str,
        app_name: str,
        execution_device_id: int,
        app_language: Optional[str] = None
    ):
        self.driver = driver
        self.executor = executor
        self.ai_service = ai_service
        self.screenshot_service = screenshot_service
        self.platform = platform
        self.app_name = app_name
        self.execution_device_id = execution_device_id
        self.app_language = app_language
        self.logger = logger
    
    def detect_and_close_popups(self) -> int:
        """
        检测并关闭弹窗
        
        Returns:
            关闭的弹窗数量
        """
        closed_count = 0
        
        for attempt in range(self.MAX_POPUP_CLOSE_ATTEMPTS):
            try:
                # 获取当前页面状态
                page_source = self.driver.get_page_source()
                screenshot_data = self.driver.get_screenshot_as_bytes()
                screenshot_path = self.screenshot_service.save_screenshot(
                    screenshot_data, 
                    self.execution_device_id, 
                    0, 
                    suffix=f"_popup_check_{attempt}"
                )
                
                # 第一次传完整 XML，空响应重试时由 AI 服务内部按需压缩
                
                # 调用AI检测弹窗
                ai_response = self.ai_service.get_action_sync(
                    nl_instruction=self.POPUP_DETECTION_PROMPT,
                    page_source=page_source,
                    platform=self.platform,
                    app_name=self.app_name,
                    screenshot_path=screenshot_path,
                    current_language=self.app_language
                )
                
                if not ai_response:
                    self.logger.debug("AI未返回弹窗检测结果")
                    break
                
                # 检查是否需要关闭弹窗
                action = ai_response.get("action", "")
                
                if action == "none" or action == "":
                    self.logger.debug("未检测到弹窗")
                    break
                
                # 专用弹窗检测流程产生的动作必须由系统标记为临时关闭动作。不能
                # 依赖模型主动返回 is_closing_popup，否则该动作会作为主步骤的
                # 必执行动作写入脚本，重装后弹窗不再出现时就会错误阻塞用例。
                close_action = self._mark_closing_popup(ai_response)

                # 执行关闭操作
                self.logger.info(f"🔔 检测到弹窗，尝试关闭 (第{attempt + 1}次)")
                try:
                    if isinstance(close_action, list):
                        for action in close_action:
                            self.executor.execute(action)
                    else:
                        self.executor.execute(close_action)
                    closed_count += 1
                    self.logger.info(f"✓ 弹窗已关闭")
                    time.sleep(1)  # 等待弹窗关闭动画
                except Exception as e:
                    self.logger.warning(f"关闭弹窗失败: {e}")
                    break
                    
            except Exception as e:
                self.logger.warning(f"弹窗检测异常: {e}")
                break
        
        if closed_count > 0:
            self.logger.info(f"共关闭 {closed_count} 个弹窗")
        
        return closed_count

    @staticmethod
    def _mark_closing_popup(action_data):
        """复制并强制标记弹窗关闭动作，供轨迹生成可选脚本动作。"""
        marked = deepcopy(action_data)
        actions = marked if isinstance(marked, list) else [marked]
        for action in actions:
            if isinstance(action, dict):
                action["is_closing_popup"] = True
        return marked
    
    def quick_popup_check(self) -> bool:
        """
        快速检查是否有明显的弹窗（不调用AI，仅通过XML特征判断）
        
        Returns:
            是否可能存在弹窗
        """
        try:
            page_source = self.driver.get_page_source()
            
            # 检查常见弹窗特征
            popup_indicators = [
                'type="XCUIElementTypeAlert"',  # iOS系统弹窗
                'class="android.widget.PopupWindow"',  # Android弹窗
                'class="android.app.Dialog"',  # Android对话框
                'resource-id=".*close.*"',  # 关闭按钮
                'resource-id=".*dismiss.*"',  # 关闭按钮
                'content-desc="关闭"',
                'content-desc="Close"',
                'text="×"',
                'text="跳过"',
                'text="Skip"',
            ]
            
            for indicator in popup_indicators:
                if indicator in page_source:
                    return True
            
            return False
            
        except Exception:
            return False


def get_popup_detector(
    driver: "AppDriver",
    executor: "ActionExecutor",
    ai_service: "AIService",
    screenshot_service: "ScreenshotService",
    platform: str,
    app_name: str,
    execution_device_id: int,
    app_language: Optional[str] = None
) -> PopupDetector:
    """获取弹窗检测器实例"""
    return PopupDetector(
        driver=driver,
        executor=executor,
        ai_service=ai_service,
        screenshot_service=screenshot_service,
        platform=platform,
        app_name=app_name,
        execution_device_id=execution_device_id,
        app_language=app_language
    )
