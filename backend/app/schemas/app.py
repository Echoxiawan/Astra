from pydantic import BaseModel
from typing import Optional, List, Dict, Any
from datetime import datetime


class AppBase(BaseModel):
    name: str
    description: Optional[str] = None
    icon_url: Optional[str] = None
    precondition_config: Optional[Dict[str, Any]] = None


class AppCreate(AppBase):
    pass


class AppUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    icon_url: Optional[str] = None
    precondition_config: Optional[Dict[str, Any]] = None


class AppResponse(AppBase):
    id: int
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    
    class Config:
        from_attributes = True


class AppListResponse(BaseModel):
    items: List[AppResponse]
    total: int


# ========== AppVersion Schemas ==========

class AppVersionBase(BaseModel):
    app_id: int
    platform: str  # "android" or "ios"
    version_name: str
    version_code: Optional[str] = None
    bundle_id: str
    install_url: Optional[str] = None


class AppVersionCreate(AppVersionBase):
    pass


class AppVersionUpdate(BaseModel):
    platform: Optional[str] = None
    version_name: Optional[str] = None
    version_code: Optional[str] = None
    bundle_id: Optional[str] = None
    install_url: Optional[str] = None


class AppVersionResponse(AppVersionBase):
    id: int
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    
    class Config:
        from_attributes = True


class AppVersionListResponse(BaseModel):
    items: List[AppVersionResponse]
    total: int
