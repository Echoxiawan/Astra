from pydantic import BaseModel, Field
from typing import Optional, List
from datetime import datetime


class BusinessModuleBase(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    code: Optional[str] = Field(None, max_length=50)
    description: Optional[str] = None
    parent_id: Optional[int] = None
    sort_order: Optional[int] = 0


class BusinessModuleCreate(BusinessModuleBase):
    app_id: int


class BusinessModuleUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=100)
    code: Optional[str] = Field(None, max_length=50)
    description: Optional[str] = None
    parent_id: Optional[int] = None
    sort_order: Optional[int] = None


class BusinessModuleResponse(BusinessModuleBase):
    id: int
    app_id: int
    created_at: datetime
    updated_at: datetime
    
    class Config:
        from_attributes = True


class BusinessModuleTreeNode(BusinessModuleResponse):
    children: List["BusinessModuleTreeNode"] = []


class BusinessModuleListResponse(BaseModel):
    total: int
    items: List[BusinessModuleResponse]
