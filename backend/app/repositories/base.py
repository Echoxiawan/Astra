"""
Repository 层基类

提供数据访问层的通用接口，解耦业务逻辑和数据库操作
"""
from typing import TypeVar, Generic, Optional, List, Type, Any
from sqlalchemy.orm import Session

from app.database import Base

T = TypeVar('T', bound=Base)


class BaseRepository(Generic[T]):
    """
    通用 Repository 基类
    
    提供基本的 CRUD 操作
    """
    
    def __init__(self, db: Session, model: Type[T]):
        """
        初始化 Repository
        
        Args:
            db: 数据库会话
            model: 模型类
        """
        self.db = db
        self.model = model
    
    def get_by_id(self, id: int) -> Optional[T]:
        """
        根据 ID 获取单条记录
        
        Args:
            id: 记录 ID
            
        Returns:
            记录实例或 None
        """
        return self.db.query(self.model).filter(self.model.id == id).first()
    
    def get_all(self, skip: int = 0, limit: int = 100) -> List[T]:
        """
        获取所有记录（分页）
        
        Args:
            skip: 跳过记录数
            limit: 返回最大记录数
            
        Returns:
            记录列表
        """
        return self.db.query(self.model).offset(skip).limit(limit).all()
    
    def create(self, obj: T) -> T:
        """
        创建记录
        
        Args:
            obj: 模型实例
            
        Returns:
            创建后的实例（含ID）
        """
        self.db.add(obj)
        self.db.commit()
        self.db.refresh(obj)
        return obj
    
    def update(self, obj: T) -> T:
        """
        更新记录
        
        Args:
            obj: 模型实例
            
        Returns:
            更新后的实例
        """
        self.db.commit()
        self.db.refresh(obj)
        return obj
    
    def delete(self, id: int) -> bool:
        """
        删除记录
        
        Args:
            id: 记录 ID
            
        Returns:
            是否删除成功
        """
        obj = self.get_by_id(id)
        if obj:
            self.db.delete(obj)
            self.db.commit()
            return True
        return False
    
    def count(self) -> int:
        """获取记录总数"""
        return self.db.query(self.model).count()
    
    def exists(self, id: int) -> bool:
        """检查记录是否存在"""
        return self.get_by_id(id) is not None
    
    def flush(self) -> None:
        """执行 flush 操作（不提交）"""
        self.db.flush()
    
    def commit(self) -> None:
        """提交事务"""
        self.db.commit()
    
    def rollback(self) -> None:
        """回滚事务"""
        self.db.rollback()
