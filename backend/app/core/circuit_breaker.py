"""
熔断器模块 - 用于防止 AI 连续失败导致成本失控
支持 Redis 持久化和分布式计数
"""
import redis
from typing import Optional
from app.config import settings
from app.core.logger import get_logger

logger = get_logger()

class CircuitBreaker:
    """熔断器 - 监控 AI 调用失败次数并在达到阈值时熔断"""
    
    def __init__(self, scope_id: str = "global", max_consecutive: int = 3, max_total: int = 10, expire_seconds: int = 3600):
        """
        初始化熔断器
        
        Args:
            scope_id: 作用域 ID (例如 'app:1', 'execution:123')
            max_consecutive: 最大连续失败次数
            max_total: 最大总失败次数
            expire_seconds: Redis 键过期时间
        """
        self.scope_id = scope_id
        self.max_consecutive = max_consecutive
        self.max_total = max_total
        self.expire_seconds = expire_seconds
        
        # Redis 连接
        self.redis = redis.from_url(settings.REDIS_URL, decode_responses=True)
        
        # Keys
        self.key_consecutive = f"cb:{scope_id}:consecutive"
        self.key_total = f"cb:{scope_id}:total"
        self.key_total_calls = f"cb:{scope_id}:calls"

    def record_success(self):
        """记录一次成功调用"""
        # 成功只清除连续失败计数
        self.redis.set(self.key_consecutive, 0, ex=self.expire_seconds)
        self.redis.incr(self.key_total_calls)
        # 刷新过期时间
        self.redis.expire(self.key_total, self.expire_seconds)
        self.redis.expire(self.key_total_calls, self.expire_seconds)

    def record_failure(self) -> bool:
        """
        记录一次失败调用
        
        Returns:
            是否应该熔断（True 表示应该终止）
        """
        pipe = self.redis.pipeline()
        pipe.incr(self.key_consecutive)
        pipe.incr(self.key_total)
        pipe.incr(self.key_total_calls)
        
        # 设置过期时间
        pipe.expire(self.key_consecutive, self.expire_seconds)
        pipe.expire(self.key_total, self.expire_seconds)
        pipe.expire(self.key_total_calls, self.expire_seconds)
        
        results = pipe.execute()
        # results = [consecutive_val, total_val, calls_val, ...]
        
        consecutive = results[0]
        total = results[1]
        
        return self._check_thresholds(consecutive, total)

    def should_break(self) -> bool:
        """判断是否应该熔断"""
        consecutive = int(self.redis.get(self.key_consecutive) or 0)
        total = int(self.redis.get(self.key_total) or 0)
        
        return self._check_thresholds(consecutive, total)

    def _check_thresholds(self, consecutive: int, total: int) -> bool:
        is_breaking = (
            consecutive >= self.max_consecutive or
            total >= self.max_total
        )
        
        if is_breaking:
            reason = ""
            if consecutive >= self.max_consecutive:
                reason = f"consecutive failures ({consecutive})"
            elif total >= self.max_total:
                reason = f"total failures ({total})"
                
            logger.warning(f"熔断器触发: {reason}，作用域: {self.scope_id}")
            
        return is_breaking

    def get_status(self) -> dict:
        """获取熔断器状态"""
        consecutive = int(self.redis.get(self.key_consecutive) or 0)
        total = int(self.redis.get(self.key_total) or 0)
        calls = int(self.redis.get(self.key_total_calls) or 0)
        
        return {
            "scope_id": self.scope_id,
            "consecutive_failures": consecutive,
            "total_failures": total,
            "total_calls": calls,
            "max_consecutive": self.max_consecutive,
            "max_total": self.max_total,
            "is_broken": self._check_thresholds(consecutive, total)
        }

    def get_break_reason(self) -> str:
        """获取熔断原因"""
        consecutive = int(self.redis.get(self.key_consecutive) or 0)
        total = int(self.redis.get(self.key_total) or 0)
        
        if consecutive >= self.max_consecutive:
            return f"Consecutive failures threshold reached for {self.scope_id}: {consecutive}/{self.max_consecutive}"
        if total >= self.max_total:
            return f"Total failures threshold reached for {self.scope_id}: {total}/{self.max_total}"
        return "Circuit breaker not triggered"
