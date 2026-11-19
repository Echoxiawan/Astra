from typing import List, Optional
from sqlalchemy.orm import Session
from sqlalchemy import and_

from app.models.module import BusinessModule
from app.schemas.module import BusinessModuleCreate, BusinessModuleUpdate, BusinessModuleTreeNode


class ModuleService:
    """业务模块服务"""
    
    def __init__(self, db: Session):
        self.db = db
    
    def create(self, data: BusinessModuleCreate) -> BusinessModule:
        """创建业务模块"""
        module = BusinessModule(
            name=data.name,
            code=data.code,
            description=data.description,
            parent_id=data.parent_id,
            sort_order=data.sort_order or 0,
            app_id=data.app_id
        )
        self.db.add(module)
        self.db.commit()
        self.db.refresh(module)
        return module
    
    def get(self, module_id: int) -> Optional[BusinessModule]:
        """获取单个模块"""
        return self.db.query(BusinessModule).filter(BusinessModule.id == module_id).first()
    
    def get_by_code(self, code: str, app_id: int) -> Optional[BusinessModule]:
        """根据编码获取模块"""
        return self.db.query(BusinessModule).filter(
            and_(BusinessModule.code == code, BusinessModule.app_id == app_id)
        ).first()
    
    def list(self, app_id: Optional[int] = None, parent_id: Optional[int] = None) -> List[BusinessModule]:
        """获取模块列表"""
        query = self.db.query(BusinessModule)
        if app_id is not None:
            query = query.filter(BusinessModule.app_id == app_id)
        if parent_id is not None:
            query = query.filter(BusinessModule.parent_id == parent_id)
        return query.order_by(BusinessModule.sort_order, BusinessModule.id).all()
    
    def get_tree(self, app_id: int) -> List[BusinessModuleTreeNode]:
        """获取模块树结构"""
        all_modules = self.db.query(BusinessModule).filter(
            BusinessModule.app_id == app_id
        ).order_by(BusinessModule.sort_order, BusinessModule.id).all()
        
        return self._build_tree(all_modules)
    
    def _build_tree(self, modules: List[BusinessModule], parent_id: Optional[int] = None) -> List[BusinessModuleTreeNode]:
        """递归构建树结构"""
        tree = []
        for module in modules:
            if module.parent_id == parent_id:
                node = BusinessModuleTreeNode.model_validate(module)
                node.children = self._build_tree(modules, module.id)
                tree.append(node)
        return tree
    
    def update(self, module_id: int, data: BusinessModuleUpdate) -> Optional[BusinessModule]:
        """更新模块"""
        module = self.get(module_id)
        if not module:
            return None
        
        update_data = data.model_dump(exclude_unset=True)
        for key, value in update_data.items():
            setattr(module, key, value)
        
        self.db.commit()
        self.db.refresh(module)
        return module
    
    def delete(self, module_id: int) -> bool:
        """删除模块（级联删除子模块）"""
        module = self.get(module_id)
        if not module:
            return False
        
        self.db.delete(module)
        self.db.commit()
        return True
    
    def get_all_children_ids(self, module_id: int) -> List[int]:
        """获取所有子模块ID（包括自身）"""
        ids = [module_id]
        children = self.db.query(BusinessModule).filter(
            BusinessModule.parent_id == module_id
        ).all()
        
        for child in children:
            ids.extend(self.get_all_children_ids(child.id))
        
        return ids
