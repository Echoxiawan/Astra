"""
Redis Pub/Sub 服务

用于在 Celery worker 和 WebSocket 之间传递实时消息。

架构:
Celery Worker (同步) -> Redis Pub/Sub -> WebSocket (异步) -> Frontend

这解决了 Celery worker 中无法直接使用 asyncio 的问题。
"""

import json
import redis
import threading
import time
from typing import Callable, Optional, Dict, Any

from app.core.logger import get_logger
from app.config import settings

logger = get_logger()


class RedisPubSubService:
    """Redis 发布/订阅服务"""
    
    # 频道名称
    EXECUTION_UPDATES_CHANNEL = "execution_updates"
    
    def __init__(self):
        """初始化 Redis 连接"""
        # 从 CELERY_BROKER_URL 或单独配置获取 Redis 连接
        redis_url = settings.CELERY_BROKER_URL
        
        # 解析 Redis URL (格式: redis://host:port/db)
        try:
            self.redis_client = redis.from_url(
                redis_url,
                decode_responses=True,  # 自动解码为字符串
                socket_connect_timeout=5,
                socket_timeout=5
            )
            # 测试连接
            self.redis_client.ping()
            logger.info(f"Redis Pub/Sub 连接成功: {redis_url}")
        except Exception as e:
            logger.error(f"Redis Pub/Sub 连接失败: {e}")
            raise
    
    def publish_execution_update(
        self,
        execution_id: int,
        data: Dict[str, Any]
    ) -> int:
        """
        发布执行更新消息
        
        Args:
            execution_id: 执行ID
            data: 更新数据（status, progress, etc.）
            
        Returns:
            接收到消息的订阅者数量
        """
        message = {
            "type": "execution_update",
            "execution_id": execution_id,
            "data": data
        }
        
        try:
            # 发布到频道
            subscribers = self.redis_client.publish(
                self.EXECUTION_UPDATES_CHANNEL,
                json.dumps(message, ensure_ascii=False)
            )
            
            logger.debug(f"Published execution update to {subscribers} subscribers: {message}")
            return subscribers
            
        except Exception as e:
            logger.error(f"Failed to publish execution update: {e}")
            return 0
    
    def publish_step_update(
        self,
        execution_id: int,
        step_id: int,
        data: Dict[str, Any]
    ) -> int:
        """
        发布步骤更新消息
        
        Args:
            execution_id: 执行ID
            step_id: 步骤ID
            data: 更新数据
            
        Returns:
            接收到消息的订阅者数量
        """
        message = {
            "type": "step_update",
            "execution_id": execution_id,
            "step_id": step_id,
            "data": data
        }
        
        try:
            subscribers = self.redis_client.publish(
                self.EXECUTION_UPDATES_CHANNEL,
                json.dumps(message, ensure_ascii=False)
            )
            
            logger.debug(f"Published step update to {subscribers} subscribers")
            return subscribers
            
        except Exception as e:
            logger.error(f"Failed to publish step update: {e}")
            return 0
    
    def subscribe(self, callback: Callable[[Dict[str, Any]], None]):
        """
        订阅执行更新（阻塞式，用于独立线程）
        
        Args:
            callback: 接收消息的回调函数
        """
        pubsub = self.redis_client.pubsub()
        pubsub.subscribe(self.EXECUTION_UPDATES_CHANNEL)
        
        logger.info(f"Subscribed to {self.EXECUTION_UPDATES_CHANNEL}")
        
        try:
            for message in pubsub.listen():
                if message['type'] == 'message':
                    try:
                        data = json.loads(message['data'])
                        callback(data)
                    except Exception as e:
                        logger.error(f"Error processing message: {e}")
        except Exception as e:
            logger.error(f"Subscription error: {e}")
        finally:
            pubsub.unsubscribe()
            pubsub.close()
    
    def close(self):
        """关闭 Redis 连接"""
        try:
            self.redis_client.close()
        except Exception as e:
            logger.error(f"Error closing Redis connection: {e}")


# 全局单例
_redis_pubsub_service: Optional[RedisPubSubService] = None


def get_redis_pubsub() -> RedisPubSubService:
    """获取 Redis Pub/Sub 服务单例"""
    global _redis_pubsub_service
    
    if _redis_pubsub_service is None:
        _redis_pubsub_service = RedisPubSubService()
    
    return _redis_pubsub_service
