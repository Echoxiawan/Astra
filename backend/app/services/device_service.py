from sqlalchemy.orm import Session
from typing import List, Optional

from app.models.device import Device, DeviceGroup, DeviceTag
from app.core.logger import get_logger

logger = get_logger()


class DeviceService:
    def __init__(self, db: Session):
        self.db = db
    
    def get_devices_by_ids(self, device_ids: List[int]) -> List[Device]:
        return self.db.query(Device).filter(Device.id.in_(device_ids)).all()
    
    def get_devices_by_group_ids(self, group_ids: List[int]) -> List[Device]:
        return self.db.query(Device).filter(Device.group_id.in_(group_ids)).all()
    
    def get_devices_by_tag_ids(self, tag_ids: List[int]) -> List[Device]:
        return self.db.query(Device).filter(
            Device.tags.any(DeviceTag.id.in_(tag_ids))
        ).all()
    
    def get_all_devices(self, platform_filter: Optional[str] = None) -> List[Device]:
        query = self.db.query(Device)
        if platform_filter:
            query = query.filter(Device.platform == platform_filter)
        return query.all()
    
    def get_available_devices(
        self, 
        device_ids: List[int] = None, 
        group_ids: List[int] = None,
        tag_ids: List[int] = None,
        select_all: bool = False,
        platform_filter: Optional[str] = None
    ) -> List[Device]:
        devices = []
        existing_ids = set()
        
        if select_all:
            devices = self.get_all_devices(platform_filter)
        else:
            if device_ids:
                for d in self.get_devices_by_ids(device_ids):
                    if d.id not in existing_ids:
                        devices.append(d)
                        existing_ids.add(d.id)
            
            if group_ids:
                for d in self.get_devices_by_group_ids(group_ids):
                    if d.id not in existing_ids:
                        devices.append(d)
                        existing_ids.add(d.id)
            
            if tag_ids:
                for d in self.get_devices_by_tag_ids(tag_ids):
                    if d.id not in existing_ids:
                        devices.append(d)
                        existing_ids.add(d.id)
            
            if platform_filter:
                devices = [d for d in devices if d.platform.value == platform_filter]
        
        return [d for d in devices if d.status.value == "online" and not d.busy]
    
    def set_device_busy(self, device_id: int, busy: bool):
        device = self.db.query(Device).filter(Device.id == device_id).first()
        if device:
            device.busy = busy
            self.db.commit()
            logger.info(f"设置设备 {device.udid} 忙碌状态为 {busy}")
    
    def update_device_status(self, device_id: int, status: str):
        device = self.db.query(Device).filter(Device.id == device_id).first()
        if device:
            device.status = status
            self.db.commit()
            logger.info(f"更新设备 {device.udid} 状态为 {status}")
