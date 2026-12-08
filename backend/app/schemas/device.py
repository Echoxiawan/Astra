from pydantic import BaseModel
from typing import Optional, List, Dict, Any
from datetime import datetime
from enum import Enum


class PlatformEnum(str, Enum):
    ios = "ios"
    android = "android"
    web = "web"


class DeviceStatusEnum(str, Enum):
    online = "online"
    offline = "offline"


# ========== 标签 Schemas ==========
class DeviceTagBase(BaseModel):
    name: str
    color: Optional[str] = "#409EFF"
    description: Optional[str] = None


class DeviceTagCreate(DeviceTagBase):
    pass


class DeviceTagUpdate(BaseModel):
    name: Optional[str] = None
    color: Optional[str] = None
    description: Optional[str] = None


class DeviceTagResponse(DeviceTagBase):
    id: int
    device_count: int = 0
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    
    class Config:
        from_attributes = True


class DeviceTagListResponse(BaseModel):
    items: List[DeviceTagResponse]
    total: int


# ========== 分组 Schemas ==========
class DeviceGroupBase(BaseModel):
    name: str
    description: Optional[str] = None


class DeviceGroupCreate(DeviceGroupBase):
    pass


class DeviceGroupUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None


class DeviceGroupResponse(DeviceGroupBase):
    id: int
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    
    class Config:
        from_attributes = True


class DeviceGroupListResponse(BaseModel):
    items: List[DeviceGroupResponse]
    total: int


# ========== 设备 Schemas ==========
class DeviceBase(BaseModel):
    name: str
    platform: PlatformEnum
    udid: Optional[str] = None
    appium_server_url: str = ""
    os_version: Optional[str] = None
    browser_config: Optional[Dict[str, Any]] = None
    group_id: Optional[int] = None


class DeviceCreate(DeviceBase):
    tag_ids: Optional[List[int]] = None


class DeviceUpdate(BaseModel):
    name: Optional[str] = None
    platform: Optional[PlatformEnum] = None
    udid: Optional[str] = None
    appium_server_url: Optional[str] = None
    os_version: Optional[str] = None
    browser_config: Optional[Dict[str, Any]] = None
    group_id: Optional[int] = None
    status: Optional[DeviceStatusEnum] = None
    tag_ids: Optional[List[int]] = None


class DeviceResponse(DeviceBase):
    id: int
    status: DeviceStatusEnum
    busy: bool
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    group: Optional[DeviceGroupResponse] = None
    tags: List[DeviceTagResponse] = []
    
    class Config:
        from_attributes = True


class DeviceListResponse(BaseModel):
    items: List[DeviceResponse]
    total: int


# ========== 批量操作 Schemas ==========
class BatchSetGroupRequest(BaseModel):
    device_ids: List[int]
    group_id: Optional[int] = None


class BatchSetTagsRequest(BaseModel):
    device_ids: List[int]
    tag_ids: List[int]
    mode: str = "replace"  # replace: 替换, add: 追加, remove: 移除
