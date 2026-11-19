"""
依赖注入容器

提供服务的统一管理和注入
"""
from typing import Optional, Callable, Dict, Any, Type, TypeVar
from functools import lru_cache
from sqlalchemy.orm import Session

from app.core.logger import get_logger

logger = get_logger()

T = TypeVar('T')


class Container:
    """
    简易依赖注入容器
    
    支持单例和工厂模式的依赖注册和解析
    """
    
    _instance: Optional["Container"] = None
    
    def __init__(self):
        self._singletons: Dict[str, Any] = {}
        self._factories: Dict[str, Callable] = {}
        self._scoped_factories: Dict[str, Callable] = {}
    
    @classmethod
    def get_instance(cls) -> "Container":
        """获取容器单例"""
        if cls._instance is None:
            cls._instance = cls()
            cls._instance._register_defaults()
        return cls._instance
    
    def _register_defaults(self) -> None:
        """注册默认服务"""
        # AI 服务（单例）
        from app.services.ai_service import AIService
        self.register_singleton("ai_service", AIService())
        
        # 截图服务（单例）
        from app.services.screenshot_service import get_screenshot_service
        self.register_singleton("screenshot_service", get_screenshot_service())
        
        # OSS 服务（单例）
        from app.services.oss_service import get_oss_service
        self.register_singleton("oss_service", get_oss_service())
        
        # 步骤缓存服务（单例）
        from app.services.step_cache_service import get_step_cache_service
        self.register_singleton("step_cache_service", get_step_cache_service())
        
        logger.info("依赖注入容器已初始化")
    
    def register_singleton(self, name: str, instance: Any) -> None:
        """
        注册单例服务
        
        Args:
            name: 服务名称
            instance: 服务实例
        """
        self._singletons[name] = instance
    
    def register_factory(
        self,
        name: str,
        factory: Callable[[], T]
    ) -> None:
        """
        注册工厂函数（每次解析都创建新实例）
        
        Args:
            name: 服务名称
            factory: 工厂函数
        """
        self._factories[name] = factory
    
    def register_scoped(
        self,
        name: str,
        factory: Callable[[Session], T]
    ) -> None:
        """
        注册作用域服务（每个数据库会话创建新实例）
        
        Args:
            name: 服务名称
            factory: 接收 Session 的工厂函数
        """
        self._scoped_factories[name] = factory
    
    def resolve(self, name: str) -> Any:
        """
        解析服务
        
        Args:
            name: 服务名称
            
        Returns:
            服务实例
        """
        # 优先查找单例
        if name in self._singletons:
            return self._singletons[name]
        
        # 其次查找工厂
        if name in self._factories:
            return self._factories[name]()
        
        raise KeyError(f"未注册的服务: {name}")
    
    def resolve_scoped(self, name: str, db: Session) -> Any:
        """
        解析作用域服务
        
        Args:
            name: 服务名称
            db: 数据库会话
            
        Returns:
            服务实例
        """
        if name in self._scoped_factories:
            return self._scoped_factories[name](db)
        
        raise KeyError(f"未注册的作用域服务: {name}")
    
    @property
    def ai_service(self):
        """获取AI服务"""
        return self.resolve("ai_service")
    
    @property
    def screenshot_service(self):
        """获取截图服务"""
        return self.resolve("screenshot_service")
    
    @property
    def oss_service(self):
        """获取OSS服务"""
        return self.resolve("oss_service")
    
    @property
    def step_cache_service(self):
        """获取步骤缓存服务"""
        return self.resolve("step_cache_service")


def get_container() -> Container:
    """获取依赖注入容器"""
    return Container.get_instance()


# 便捷访问函数
def get_ai_service():
    """获取 AI 服务"""
    return get_container().ai_service


def get_screenshot_service():
    """获取截图服务"""
    return get_container().screenshot_service
