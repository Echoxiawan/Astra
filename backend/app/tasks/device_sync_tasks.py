from app.tasks import celery_app
from app.database import SessionLocal
from app.models.device import Device
from app.services.device_discovery_service import DeviceDiscoveryService
from app.config import settings


@celery_app.task
def sync_devices_task(appium_url: str = None, sync_all_servers: bool = True, include_local: bool = True):
    """后台设备同步任务
    
    默认同步所有活跃的 Appium 服务器
    """
    if appium_url is None:
        appium_url = getattr(settings, 'DEFAULT_APPIUM_URL', 'http://localhost:4723')
    
    db = SessionLocal()
    try:
        discovery_service = DeviceDiscoveryService(appium_url)
        
        # 只从 DB 配置的 Appium 节点发现（跳过 localhost，容器内无效）
        if sync_all_servers:
            from app.models.appium_server import AppiumServer
            servers = db.query(AppiumServer).all()
            for server in servers:
                server_urls.add(server.url)

        if server_urls:
            discovered, reachable_urls = discovery_service.discover_from_multiple_servers(list(server_urls))
        
        discovered_udids = {d.udid for d in discovered}
        
        added = 0
        updated = 0
        offline = 0
        
        for device in discovered:
            existing = db.query(Device).filter(Device.udid == device.udid).first()
            if existing:
                existing.name = device.name
                existing.os_version = device.os_version
                existing.status = device.status
                if device.appium_server_url:
                    existing.appium_server_url = device.appium_server_url
                updated += 1
            else:
                new_device = Device(
                    name=device.name,
                    platform=device.platform,
                    udid=device.udid,
                    os_version=device.os_version,
                    appium_server_url=device.appium_server_url or appium_url,
                    status=device.status
                )
                db.add(new_device)
                added += 1
        
        all_devices = db.query(Device).all()
        for db_device in all_devices:
            # Web 浏览器执行槽位不依赖 Appium 发现，豁免 Appium 离线标记
            platform_val = getattr(db_device.platform, "value", db_device.platform)
            if str(platform_val or "").lower() == "web":
                continue
            if db_device.udid not in discovered_udids:
                device_server = (db_device.appium_server_url or "").rstrip("/")
                # Appium 服务器不可达时，该服务器上的所有设备均标为离线
                # Appium 可达但设备不在列表时，同样标为离线
                if db_device.status != "offline":
                    db_device.status = "offline"
                    offline += 1
        
        db.commit()
        
        result = {
            "added": added,
            "updated": updated,
            "offline": offline,
            "total_discovered": len(discovered),
            "synced_servers": list(server_urls)
        }
        return result
    finally:
        db.close()


