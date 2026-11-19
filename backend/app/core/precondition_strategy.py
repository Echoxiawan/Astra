"""
前置条件策略模块

使用策略模式处理不同类型的前置条件
"""
from abc import ABC, abstractmethod
from typing import List, Dict, Any, Optional, Callable, TYPE_CHECKING

from app.core.logger import get_logger

if TYPE_CHECKING:
    from app.core.app_driver import AppDriver
    from app.services.ai_service import AIService

logger = get_logger()


class PreconditionStrategy(ABC):
    """前置条件策略基类"""
    
    @abstractmethod
    def execute(self, context: Dict[str, Any]) -> bool:
        """执行前置条件"""
        pass
    
    @property
    @abstractmethod
    def name(self) -> str:
        """策略名称"""
        pass


class UninstallAppStrategy(PreconditionStrategy):
    """卸载应用策略"""
    
    @property
    def name(self) -> str:
        return "uninstall_app"
    
    def execute(self, context: Dict[str, Any]) -> bool:
        driver: "AppDriver" = context["driver"]
        bundle_id: str = context.get("bundle_id", "")
        
        if not bundle_id:
            logger.warning("未指定 bundle_id，跳过卸载")
            return True
        
        try:
            if driver.is_app_installed(bundle_id):
                logger.info(f"检测到应用已安装，开始卸载: {bundle_id}")
                driver.uninstall_app(bundle_id)
                logger.info("✓ 应用卸载成功")
            else:
                logger.info(f"应用未安装，跳过卸载: {bundle_id}")
            return True
        except Exception as e:
            logger.warning(f"卸载应用失败（继续执行）: {e}")
            return True  # 卸载失败不阻止后续流程


class InstallAppStrategy(PreconditionStrategy):
    """安装应用策略"""
    
    @property
    def name(self) -> str:
        return "install_app"
    
    def execute(self, context: Dict[str, Any]) -> bool:
        driver: "AppDriver" = context["driver"]
        install_path: str = context.get("install_path", "")
        version_name: str = context.get("version_name", "")
        
        if not install_path:
            logger.warning("未指定安装路径，跳过安装")
            return True
        
        try:
            logger.info(f"开始安装应用: {version_name}")
            driver.install_app(install_path)
            logger.info("✓ 应用安装成功")
            return True
        except Exception as e:
            logger.error(f"安装应用失败: {e}")
            raise


class ClearAppDataStrategy(PreconditionStrategy):
    """清除应用数据策略"""
    
    @property
    def name(self) -> str:
        return "clear_app_data"
    
    def execute(self, context: Dict[str, Any]) -> bool:
        # 实现清除应用数据逻辑
        bundle_id: str = context.get("bundle_id", "")
        platform: str = context.get("platform", "android")
        
        if platform.lower() == "android":
            return self._clear_android_data(context, bundle_id)
        else:
            logger.info("iOS 不支持清除应用数据，跳过")
            return True
    
    def _clear_android_data(self, context: Dict[str, Any], bundle_id: str) -> bool:
        if not bundle_id:
            return True
        
        try:
            driver: "AppDriver" = context["driver"]
            output = driver.adb_shell(f"pm clear {bundle_id}", timeout=30)
            if "success" in output.lower() or output.strip() == "":
                logger.info(f"✓ 应用数据已清除: {bundle_id}")
                return True
            logger.warning(f"清除应用数据返回异常: {output}")
            return False
        except Exception as e:
            logger.warning(f"清除应用数据失败: {e}")
            return False


class GrantPermissionsStrategy(PreconditionStrategy):
    """授予权限策略"""
    
    @property
    def name(self) -> str:
        return "grant_permissions"
    
    def execute(self, context: Dict[str, Any]) -> bool:
        bundle_id: str = context.get("bundle_id", "")
        permissions: str = context.get("permissions", "")
        platform: str = context.get("platform", "android")
        
        if platform.lower() != "android":
            logger.info("iOS 使用 Appium 自动授权，跳过")
            return True
        
        if not permissions:
            return True
        
        try:
            driver: "AppDriver" = context["driver"]

            for perm in permissions.split(","):
                perm = perm.strip()
                if perm:
                    full_perm = f"android.permission.{perm}" if "." not in perm else perm
                    driver.adb_shell(f"pm grant {bundle_id} {full_perm}", timeout=10)
                    logger.info(f"✓ 已授予权限: {perm}")
            
            return True
        except Exception as e:
            logger.warning(f"授予权限失败: {e}")
            return False


class ReferenceCaseStrategy(PreconditionStrategy):
    """引用用例策略"""
    
    @property
    def name(self) -> str:
        return "reference_case"
    
    def execute(self, context: Dict[str, Any]) -> bool:
        step_executor: Callable = context.get("step_executor")
        referenced_steps: List = context.get("referenced_steps", [])
        
        if not step_executor or not referenced_steps:
            logger.warning("引用用例配置不完整")
            return False
        
        for step in referenced_steps:
            if not step_executor(step):
                logger.error(f"引用用例步骤执行失败: {step.action}")
                return False
        
        return True


class PreconditionExecutor:
    """前置条件执行器"""
    
    def __init__(self):
        self.strategies: Dict[str, PreconditionStrategy] = {}
        self._register_default_strategies()
    
    def _register_default_strategies(self) -> None:
        """注册默认策略"""
        strategies = [
            UninstallAppStrategy(),
            InstallAppStrategy(),
            ClearAppDataStrategy(),
            GrantPermissionsStrategy(),
            ReferenceCaseStrategy(),
        ]
        for strategy in strategies:
            self.register_strategy(strategy)
    
    def register_strategy(self, strategy: PreconditionStrategy) -> None:
        """注册策略"""
        self.strategies[strategy.name] = strategy
    
    def execute(
        self,
        actions: List[Dict[str, Any]],
        context: Dict[str, Any]
    ) -> bool:
        """
        执行前置条件列表
        
        Args:
            actions: 前置条件动作列表，格式 [{"action": "xxx", "param": "yyy"}, ...]
            context: 执行上下文
            
        Returns:
            是否全部成功
        """
        for action_config in actions:
            action_name = action_config.get("action", "")
            param = action_config.get("param", "")
            
            strategy = self.strategies.get(action_name)
            if not strategy:
                logger.warning(f"未知的前置条件动作: {action_name}")
                continue
            
            # 将参数合并到上下文中
            action_context = {**context}
            if param:
                action_context["param"] = param
            
            logger.info(f"执行前置条件: {action_name}")
            if not strategy.execute(action_context):
                logger.error(f"前置条件执行失败: {action_name}")
                return False
        
        return True


def get_precondition_executor() -> PreconditionExecutor:
    """获取前置条件执行器实例"""
    return PreconditionExecutor()
