"""
APP前置条件缓存服务

提供APP前置条件执行结果的缓存管理
"""
from typing import Optional, Dict, Any
from sqlalchemy.orm import Session

from app.models.app_precondition_cache import AppPreconditionCache
from app.core.logger import get_logger

logger = get_logger()


class AppPreconditionCacheService:
    """APP前置条件缓存服务"""
    
    def __init__(self, db: Session):
        self.db = db
    
    def get_cache(
        self,
        app_id: int,
        platform: str,
        device_id: int,
        step_text: str
    ) -> Optional[Dict[str, Any]]:
        """
        获取缓存的操作指令
        
        Args:
            app_id: APP ID
            platform: 平台 (android/ios)
            device_id: 设备ID
            step_text: 步骤文本
            
        Returns:
            缓存的 action_data，未命中返回 None
        """
        cache = self.db.query(AppPreconditionCache).filter(
            AppPreconditionCache.app_id == app_id,
            AppPreconditionCache.platform == platform,
            AppPreconditionCache.device_id == device_id,
            AppPreconditionCache.step_text == step_text
        ).first()
        
        if cache:
            logger.debug(f"前置条件缓存命中: app={app_id}, device={device_id}, step={step_text[:30]}...")
            return cache.action_data
        return None
    
    def save_cache(
        self,
        app_id: int,
        platform: str,
        device_id: int,
        step_text: str,
        action_data: Dict[str, Any]
    ) -> None:
        """
        保存操作指令到缓存
        
        如果已存在则更新，否则创建新记录
        """
        cache = self.db.query(AppPreconditionCache).filter(
            AppPreconditionCache.app_id == app_id,
            AppPreconditionCache.platform == platform,
            AppPreconditionCache.device_id == device_id,
            AppPreconditionCache.step_text == step_text
        ).first()
        
        if cache:
            cache.action_data = action_data
        else:
            cache = AppPreconditionCache(
                app_id=app_id,
                platform=platform,
                device_id=device_id,
                step_text=step_text,
                action_data=action_data
            )
            self.db.add(cache)
        
        self.db.commit()
        logger.debug(f"前置条件缓存已保存: app={app_id}, device={device_id}")
    
    def delete_cache(
        self,
        app_id: int,
        platform: str,
        device_id: int,
        step_text: str
    ) -> None:
        """删除缓存"""
        self.db.query(AppPreconditionCache).filter(
            AppPreconditionCache.app_id == app_id,
            AppPreconditionCache.platform == platform,
            AppPreconditionCache.device_id == device_id,
            AppPreconditionCache.step_text == step_text
        ).delete()
        self.db.commit()
    
    def clear_app_cache(self, app_id: int, platform: Optional[str] = None) -> int:
        """
        清除APP的所有前置条件缓存
        
        Args:
            app_id: APP ID
            platform: 可选，指定平台
            
        Returns:
            删除的记录数
        """
        query = self.db.query(AppPreconditionCache).filter(
            AppPreconditionCache.app_id == app_id
        )
        if platform:
            query = query.filter(AppPreconditionCache.platform == platform)
        
        count = query.delete()
        self.db.commit()
        logger.info(f"清除APP前置条件缓存: app={app_id}, platform={platform}, count={count}")
        return count


def get_app_precondition_cache_service(db: Session) -> AppPreconditionCacheService:
    """获取APP前置条件缓存服务实例"""
    return AppPreconditionCacheService(db)
