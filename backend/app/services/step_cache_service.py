"""
步骤操作缓存服务

提供 AI 操作指令的缓存管理，支持 DB 持久化 + Redis 加速读取。
"""
import json
from typing import Optional, Dict, Any
from sqlalchemy.orm import Session

from app.database import SessionLocal
from app.models.step_action_cache import StepActionCache
from app.core.logger import get_logger
from app.config import settings

logger = get_logger()


class StepCacheService:
    """步骤操作缓存服务"""
    
    REDIS_KEY_PREFIX = "step_cache:"
    REDIS_EXPIRE_SECONDS = 86400 * 30  # Redis 缓存30天（只是热缓存，DB 是永久的）
    
    def __init__(self, redis_client=None):
        """
        初始化缓存服务
        
        Args:
            redis_client: Redis 客户端实例（可选）
        """
        self._redis = redis_client
    
    @property
    def redis(self):
        """懒加载 Redis 客户端"""
        if self._redis is None:
            try:
                import redis
                self._redis = redis.Redis.from_url(
                    settings.REDIS_URL,
                    decode_responses=True
                )
            except Exception as e:
                logger.warning(f"Redis 连接失败，缓存服务将仅使用 DB: {e}")
                self._redis = None
        return self._redis
    
    def _get_redis_key(self, device_id: int, step_id: int, language: str = None) -> str:
        """生成 Redis 缓存键（包含语言维度）"""
        lang_suffix = f":{language}" if language else ""
        return f"{self.REDIS_KEY_PREFIX}{device_id}:{step_id}{lang_suffix}"
    
    def get_cache(self, device_id: int, step_id: int, language: str = None) -> Optional[Dict[str, Any]]:
        """
        获取缓存：先查 Redis，未命中则查 DB 并回填 Redis
        
        Args:
            device_id: 设备 ID
            step_id: 测试步骤 ID
            language: APP 语言设置（可选）
            
        Returns:
            缓存的操作指令 (Dict)，未命中返回 None
        """
        redis_key = self._get_redis_key(device_id, step_id, language)
        
        # 1. 尝试从 Redis 获取
        if self.redis:
            try:
                cached = self.redis.get(redis_key)
                if cached:
                    logger.debug(f"缓存命中 (Redis): device={device_id}, step={step_id}, lang={language}")
                    return json.loads(cached)
            except Exception as e:
                logger.warning(f"Redis 读取失败: {e}")
        
        # 2. Redis 未命中，查询 DB
        db = SessionLocal()
        try:
            cache_record = db.query(StepActionCache).filter(
                StepActionCache.device_id == device_id,
                StepActionCache.test_step_id == step_id,
                StepActionCache.language == language
            ).first()
            
            if cache_record:
                action_data = cache_record.action_data
                
                # 回填 Redis
                if self.redis:
                    try:
                        self.redis.setex(
                            redis_key,
                            self.REDIS_EXPIRE_SECONDS,
                            json.dumps(action_data, ensure_ascii=False)
                        )
                    except Exception as e:
                        logger.warning(f"Redis 写入失败: {e}")
                
                logger.info(f"缓存命中 (DB): device={device_id}, step={step_id}, lang={language}")
                return action_data
            
            logger.debug(f"缓存未命中: device={device_id}, step={step_id}, lang={language}")
            return None
            
        finally:
            db.close()
    
    def set_cache(self, device_id: int, step_id: int, action_data: Dict[str, Any], language: str = None) -> bool:
        """
        写入缓存：同时写 DB 和 Redis
        
        Args:
            device_id: 设备 ID
            step_id: 测试步骤 ID
            action_data: AI 返回的操作指令
            language: APP 语言设置（可选）
            
        Returns:
            是否写入成功
        """
        redis_key = self._get_redis_key(device_id, step_id, language)
        
        db = SessionLocal()
        try:
            # 使用 upsert 逻辑：先查询是否存在
            existing = db.query(StepActionCache).filter(
                StepActionCache.device_id == device_id,
                StepActionCache.test_step_id == step_id,
                StepActionCache.language == language
            ).first()
            
            if existing:
                # 更新已有记录
                existing.action_data = action_data
                # updated_at 会由 SQLAlchemy 自动更新
            else:
                # 插入新记录
                new_cache = StepActionCache(
                    device_id=device_id,
                    test_step_id=step_id,
                    language=language,
                    action_data=action_data
                )
                db.add(new_cache)
            
            db.commit()
            logger.info(f"缓存写入 (DB): device={device_id}, step={step_id}, lang={language}")
            
            # 写入 Redis
            if self.redis:
                try:
                    self.redis.setex(
                        redis_key,
                        self.REDIS_EXPIRE_SECONDS,
                        json.dumps(action_data, ensure_ascii=False)
                    )
                    logger.debug(f"缓存写入 (Redis): device={device_id}, step={step_id}, lang={language}")
                except Exception as e:
                    logger.warning(f"Redis 写入失败: {e}")
            
            return True
            
        except Exception as e:
            db.rollback()
            logger.error(f"缓存写入失败: {e}")
            return False
        finally:
            db.close()
    
    def delete_cache(self, device_id: int, step_id: int, language: str = None) -> bool:
        """
        删除单条缓存：同时删除 DB 和 Redis
        
        Args:
            device_id: 设备 ID
            step_id: 测试步骤 ID
            language: APP 语言设置（可选）
            
        Returns:
            是否删除成功
        """
        redis_key = self._get_redis_key(device_id, step_id, language)
        
        db = SessionLocal()
        try:
            # 删除 DB 记录
            deleted = db.query(StepActionCache).filter(
                StepActionCache.device_id == device_id,
                StepActionCache.test_step_id == step_id,
                StepActionCache.language == language
            ).delete()
            db.commit()
            
            # 删除 Redis 缓存
            if self.redis:
                try:
                    self.redis.delete(redis_key)
                except Exception as e:
                    logger.warning(f"Redis 删除失败: {e}")
            
            if deleted:
                logger.info(f"缓存删除: device={device_id}, step={step_id}, lang={language}")
            return True
            
        except Exception as e:
            db.rollback()
            logger.error(f"缓存删除失败: {e}")
            return False
        finally:
            db.close()
    
    def delete_step_cache_all_devices(self, step_id: int) -> int:
        """
        删除某步骤在所有设备上的缓存
        
        Args:
            step_id: 测试步骤 ID
            
        Returns:
            删除的记录数
        """
        db = SessionLocal()
        try:
            # 先查询所有相关的 device_id，用于清理 Redis
            caches = db.query(StepActionCache).filter(
                StepActionCache.test_step_id == step_id
            ).all()
            
            # 删除 Redis 缓存
            if self.redis and caches:
                try:
                    keys = [
                        self._get_redis_key(c.device_id, c.test_step_id, c.language)
                        for c in caches
                    ]
                    self.redis.delete(*keys)
                except Exception as e:
                    logger.warning(f"Redis 批量删除失败: {e}")
            
            # 删除 DB 记录
            deleted = db.query(StepActionCache).filter(
                StepActionCache.test_step_id == step_id
            ).delete()
            db.commit()
            
            if deleted:
                logger.info(f"缓存批量删除 (步骤): step={step_id}, 删除数量={deleted}")
            return deleted
            
        except Exception as e:
            db.rollback()
            logger.error(f"缓存批量删除失败: {e}")
            return 0
        finally:
            db.close()
    
    def delete_case_cache(self, case_id: int) -> int:
        """
        删除某用例所有步骤的缓存（用于用例编辑时）
        
        Args:
            case_id: 测试用例 ID
            
        Returns:
            删除的记录数
        """
        from app.models.test_case import TestStep
        
        db = SessionLocal()
        try:
            # 获取该用例的所有步骤 ID
            step_ids = db.query(TestStep.id).filter(
                TestStep.test_case_id == case_id
            ).all()
            step_ids = [s[0] for s in step_ids]
            
            if not step_ids:
                return 0
            
            # 查询所有相关缓存，用于清理 Redis
            caches = db.query(StepActionCache).filter(
                StepActionCache.test_step_id.in_(step_ids)
            ).all()
            
            # 删除 Redis 缓存
            if self.redis and caches:
                try:
                    keys = [
                        self._get_redis_key(c.device_id, c.test_step_id, c.language)
                        for c in caches
                    ]
                    if keys:
                        self.redis.delete(*keys)
                except Exception as e:
                    logger.warning(f"Redis 批量删除失败: {e}")
            
            # 删除 DB 记录
            deleted = db.query(StepActionCache).filter(
                StepActionCache.test_step_id.in_(step_ids)
            ).delete(synchronize_session=False)
            db.commit()
            
            if deleted:
                logger.info(f"缓存批量删除 (用例): case={case_id}, 步骤数={len(step_ids)}, 缓存数={deleted}")
            return deleted
            
        except Exception as e:
            db.rollback()
            logger.error(f"用例缓存删除失败: {e}")
            return 0
        finally:
            db.close()

    def delete_case_cache_for_device_language(self, case_id: int, device_id: int, language: str = None) -> int:
        """
        删除某用例在指定设备、指定语言下的所有步骤缓存（用于执行失败时）。

        Args:
            case_id: 测试用例 ID
            device_id: 设备 ID
            language: APP 语言设置

        Returns:
            删除的记录数
        """
        from app.models.test_case import TestStep

        db = SessionLocal()
        try:
            step_ids = db.query(TestStep.id).filter(
                TestStep.test_case_id == case_id
            ).all()
            step_ids = [s[0] for s in step_ids]

            if not step_ids:
                return 0

            caches = db.query(StepActionCache).filter(
                StepActionCache.device_id == device_id,
                StepActionCache.test_step_id.in_(step_ids),
                StepActionCache.language == language,
            ).all()

            if self.redis and caches:
                try:
                    keys = [
                        self._get_redis_key(c.device_id, c.test_step_id, c.language)
                        for c in caches
                    ]
                    if keys:
                        self.redis.delete(*keys)
                except Exception as e:
                    logger.warning(f"Redis 批量删除失败: {e}")

            deleted = db.query(StepActionCache).filter(
                StepActionCache.device_id == device_id,
                StepActionCache.test_step_id.in_(step_ids),
                StepActionCache.language == language,
            ).delete(synchronize_session=False)
            db.commit()

            if deleted:
                logger.info(
                    f"缓存批量删除 (用例/设备/语言): case={case_id}, "
                    f"device={device_id}, lang={language}, 缓存数={deleted}"
                )
            return deleted

        except Exception as e:
            db.rollback()
            logger.error(f"用例设备语言缓存删除失败: {e}")
            return 0
        finally:
            db.close()


# 全局单例
_step_cache_service: Optional[StepCacheService] = None


def get_step_cache_service() -> StepCacheService:
    """获取步骤缓存服务单例"""
    global _step_cache_service
    if _step_cache_service is None:
        _step_cache_service = StepCacheService()
    return _step_cache_service
