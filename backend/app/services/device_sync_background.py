import asyncio
from typing import Optional, Any
from datetime import datetime

from sqlalchemy import or_
from sqlalchemy.orm import joinedload
from app.database import SessionLocal
from app.models.device import Device
from app.services.device_discovery_service import DeviceDiscoveryService
from app.config import settings
from app.core.logger import get_logger

logger = get_logger()


def get_enum_value(val: Any) -> str:
    """安全获取枚举值，兼容枚举和字符串"""
    if hasattr(val, 'value'):
        return val.value
    return str(val) if val is not None else ""


def normalize_device_status(status: Any) -> str:
    """将 adb/device_agent/Appium 的状态归一化为系统设备状态枚举。"""
    value = get_enum_value(status).lower().strip()
    if value in ("device", "online", "available", "connected"):
        return "online"
    if value in ("offline", "unauthorized", "disconnected", "unknown"):
        return "offline"
    return "offline" if value else "online"


class DeviceSyncBackground:
    def __init__(self):
        self.running = False
        self.task: Optional[asyncio.Task] = None
        self.last_sync: Optional[datetime] = None
        self.sync_result: dict = {}

    async def start(self):
        if self.running:
            return
        self.running = True
        self.task = asyncio.create_task(self._sync_loop())

    async def stop(self):
        self.running = False
        if self.task:
            self.task.cancel()
            try:
                await self.task
            except asyncio.CancelledError:
                pass

    async def _sync_loop(self):
        while self.running:
            try:
                await self._do_sync()
            except Exception as e:
                logger.error(f"设备同步错误: {e}")
            await asyncio.sleep(settings.DEVICE_SYNC_INTERVAL)

    async def _do_sync(self):
        loop = asyncio.get_event_loop()
        result = await loop.run_in_executor(None, self._sync_devices_blocking)
        self.last_sync = datetime.now()
        self.sync_result = result
        await self._broadcast_update(result)
        # 顺带检测 Appium 服务器心跳，在 async 上下文中直接 await 广播，避免线程调度问题
        appium_results = await loop.run_in_executor(None, self._check_appium_servers_blocking)
        if appium_results:
            await self._broadcast_appium_servers(appium_results)

    def _sync_devices_blocking(self) -> dict:
        db = SessionLocal()
        try:
            discovery_service = DeviceDiscoveryService()

            from app.models.appium_server import AppiumServer
            servers = db.query(AppiumServer).all()

            total_added = 0
            total_updated = 0
            total_offline = 0
            total_scanned = 0
            synced_servers = []
            all_changed_devices = []

            # === 逐 Appium 服务器独立同步，互不干扰 ===
            for server in servers:
                server_url = server.url.rstrip("/")
                logger.info(f"同步 Appium 节点：{server_url}")

                # discover_devices_via_appium 内部已有 _probe_status 检查，无需重复探测
                discovered = discovery_service.discover_devices_via_appium(server_url)
                if not discovered:
                    if not discovery_service._probe_status(server_url):
                        logger.info(f"  节点 {server_url}：不可达，将该节点下所有设备标为离线")
                    else:
                        logger.info(f"  节点 {server_url}：可达但无设备，将该节点下所有设备标为离线")

                    server_db_devices = db.query(Device).filter(
                        or_(
                            Device.appium_server_url == server_url,
                            Device.appium_server_url == server_url + "/"
                        )
                    ).all()
                    for db_device in server_db_devices:
                        if get_enum_value(db_device.platform) == "web":
                            continue
                        if get_enum_value(db_device.status) != "offline":
                            db_device.status = "offline"
                            total_offline += 1
                            all_changed_devices.append({
                                "id": db_device.id,
                                "udid": db_device.udid,
                                "name": db_device.name,
                                "platform": get_enum_value(db_device.platform),
                                "status": "offline",
                                "os_version": db_device.os_version,
                            })
                    db.commit()
                    continue

                discovered_udids = {d.udid for d in discovered}
                total_scanned += len(discovered)
                synced_servers.append(server_url)
                logger.info(f"  节点 {server_url}：发现 {len(discovered)} 台设备")


                # 更新/新增发现到的设备
                for device in discovered:
                    normalized_status = normalize_device_status(device.status)
                    existing = db.query(Device).filter(Device.udid == device.udid).first()
                    if existing:
                        old_status = get_enum_value(existing.status)
                        new_status = normalized_status
                        old_server_url = (existing.appium_server_url or "").rstrip("/")
                        current_server_url = server_url.rstrip("/")

                        # 检测哪些字段需要更新
                        needs_update = (
                            old_status != new_status
                            or existing.name != device.name
                            or old_server_url != current_server_url  # 修复：UDID 已录入其他服务器时，必须同步更新归属
                        )
                        if needs_update:
                            if old_server_url != current_server_url:
                                logger.info(
                                    f"  设备 {device.udid} 归属服务器变更: "
                                    f"{old_server_url} → {current_server_url}"
                                )
                            existing.name = device.name
                            existing.os_version = device.os_version
                            existing.status = normalized_status
                            existing.appium_server_url = server_url
                            total_updated += 1
                            all_changed_devices.append({
                                "id": existing.id,
                                "udid": existing.udid,
                                "name": existing.name,
                                "platform": get_enum_value(existing.platform),
                                "status": new_status,
                                "os_version": existing.os_version,
                            })
                    else:
                        # 确保 platform 合法，避免 DB enum 报错
                        platform = (device.platform or "").lower().strip()
                        if platform not in ("ios", "android"):
                            name_lower = (device.name or "").lower()
                            platform = "ios" if any(x in name_lower for x in ["iphone", "ipad", "ios"]) else "android"
                        new_device = Device(
                            name=device.name or device.udid,
                            platform=platform,
                            udid=device.udid,
                            os_version=device.os_version or "",
                            appium_server_url=server_url,
                            status=normalized_status
                        )
                        try:
                            db.add(new_device)
                            db.flush()
                            total_added += 1
                            all_changed_devices.append({
                                "id": new_device.id,
                                "udid": new_device.udid,
                                "name": new_device.name,
                                "platform": platform,
                                "status": normalized_status,
                                "os_version": new_device.os_version,
                            })
                        except Exception as e:
                            logger.error(f"  添加设备 {device.udid} 失败: {e}")
                            db.rollback()  # 必须 rollback，但本次 server 循环后续设备可继续

                # 只在本服务器范围内标记未发现的设备为离线
                # 兼容 URL 带/不带尾斜杠
                server_db_devices = db.query(Device).filter(
                    or_(
                        Device.appium_server_url == server_url,
                        Device.appium_server_url == server_url + "/"
                    )
                ).all()
                for db_device in server_db_devices:
                    if get_enum_value(db_device.platform) == "web":
                        continue
                    if db_device.udid not in discovered_udids:
                        old_status = get_enum_value(db_device.status)
                        if old_status != "offline":
                            db_device.status = "offline"
                            total_offline += 1
                            all_changed_devices.append({
                                "id": db_device.id,
                                "udid": db_device.udid,
                                "name": db_device.name,
                                "platform": get_enum_value(db_device.platform),
                                "status": "offline",
                                "os_version": db_device.os_version,
                            })

                db.commit()

            # 汇总所有设备当前状态（用于 WebSocket 广播）
            # 使用 joinedload 一次性预加载标签和分组，解决 N+1 问题
            all_devices_list = []
            all_db_devices = db.query(Device).options(
                joinedload(Device.tags),
                joinedload(Device.group)
            ).all()
            
            for d in all_db_devices:
                device_dict = {
                    "id": d.id,
                    "udid": d.udid,
                    "name": d.name,
                    "platform": get_enum_value(d.platform),
                    "status": get_enum_value(d.status),
                    "os_version": d.os_version,
                    "busy": d.busy,
                    "appium_server_url": d.appium_server_url,
                    "group_id": d.group_id,
                    "created_at": d.created_at.isoformat() if d.created_at else None,
                    "updated_at": d.updated_at.isoformat() if d.updated_at else None
                }
                if d.group:
                    device_dict["group"] = {"id": d.group.id, "name": d.group.name}
                device_dict["tags"] = [
                    {"id": tag.id, "name": tag.name, "color": tag.color}
                    for tag in d.tags
                ] if d.tags else []
                all_devices_list.append(device_dict)

            return {
                "added": total_added,
                "updated": total_updated,
                "offline": total_offline,
                "total": total_added + total_updated,
                "total_scanned": total_scanned,
                "synced_servers": synced_servers,
                "changed_devices": all_changed_devices,
                "all_devices": all_devices_list
            }
        finally:
            db.close()

    async def _broadcast_update(self, result: dict):
        try:
            from app.api.websocket import get_manager
            manager = get_manager()
            await manager.broadcast({
                "type": "device_sync",
                "timestamp": datetime.now().isoformat(),
                "data": result
            }, channel="devices")
        except Exception as e:
            logger.error(f"广播错误: {e}")

    def _check_appium_servers_blocking(self) -> list:
        """检测所有 Appium 服务器连通性，与 /api/appium-servers/heartbeat-all 逻辑完全一致。
        
        返回结果列表，由调用方（_do_sync）在 async 上下文中负责广播，
        避免在线程池中错误调度协程。
        """
        from app.api.appium_servers import _do_heartbeat_all

        db = SessionLocal()
        try:
            results = _do_heartbeat_all(db)
            return results
        except Exception as e:
            logger.error(f"Appium 服务器心跳检测失败: {e}")
            return []
        finally:
            db.close()


    async def _broadcast_appium_servers(self, results: list):
        """将 Appium 服务器状态广播到 appium_servers WS 频道"""
        try:
            from app.api.websocket import get_manager
            manager = get_manager()
            await manager.broadcast({
                "type": "appium_server_sync",
                "timestamp": datetime.now().isoformat(),
                "data": results
            }, channel="appium_servers")
        except Exception as e:
            logger.error(f"Appium 服务器广播错误: {e}")

    def get_status(self) -> dict:
        return {
            "running": self.running,
            "last_sync": self.last_sync.isoformat() if self.last_sync else None,
            "sync_interval": settings.DEVICE_SYNC_INTERVAL,
            "last_result": self.sync_result
        }


device_sync_bg = DeviceSyncBackground()


def get_device_sync_bg() -> DeviceSyncBackground:
    return device_sync_bg
