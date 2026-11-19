from pydantic import BaseModel
from typing import Optional, Dict


class GlobalSettingItem(BaseModel):
    """单条全局配置项"""
    key: str
    value: Optional[str] = None
    description: Optional[str] = None

    class Config:
        from_attributes = True


class GlobalSettingBatchUpdate(BaseModel):
    """批量更新全局配置（传入 key-value dict）"""
    settings: Dict[str, Optional[str]]
