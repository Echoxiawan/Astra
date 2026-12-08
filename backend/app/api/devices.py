from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session
from typing import Optional, List

from app.database import get_db
from app.models.device import Device, DeviceGroup, DeviceTag, PlatformEnum, DeviceStatusEnum
from app.schemas.device import (
    DeviceCreate, DeviceUpdate, DeviceResponse, DeviceListResponse,
    DeviceGroupCreate, DeviceGroupUpdate, DeviceGroupResponse, DeviceGroupListResponse,
    DeviceTagCreate, DeviceTagUpdate, DeviceTagResponse, DeviceTagListResponse,
    BatchSetGroupRequest, BatchSetTagsRequest
)
from app.services.device_discovery_service import DeviceDiscoveryService
from app.core.decorators import require_auth, log_operation

router = APIRouter()
group_router = APIRouter()
tag_router = APIRouter()


# ========== 设备发现与同步 ==========

@router.get("/discover")
@require_auth
def discover_devices(
    request: Request,
    sync_all_servers: bool = Query(True, description="Discover from all configured Appium servers"),
    auto_add: bool = Query(False, description="Auto add discovered devices to database"),
    appium_server_id: Optional[int] = Query(None, description="仅发现指定 Appium 服务器设备"),
    db: Session = Depends(get_db)
):
    """发现设备（只扫描 DB 中配置的 Appium 服务节点）"""
    discovery_service = DeviceDiscoveryService()

    discovered = []
    server_urls = set()

    # 指定 Appium 服务器时，仅发现该服务器设备
    if appium_server_id is not None:
        from app.models.appium_server import AppiumServer
        server = db.query(AppiumServer).filter(AppiumServer.id == appium_server_id).first()
        if not server:
            raise HTTPException(status_code=404, detail="Appium 服务器不存在")
        server_urls.add(server.url)
    else:
        # 只使用 DB 配置的 Appium 节点，跳过本地 adb 和 localhost
        from app.models.appium_server import AppiumServer
        servers = db.query(AppiumServer).all()
        for server in servers:
            server_urls.add(server.url)

    if server_urls:
        remote_devices, _ = discovery_service.discover_from_multiple_servers(list(server_urls))
        for r_dev in remote_devices:
            discovered.append(r_dev)
    
    result = {
        "discovered": [],
        "added": [],
        "existing": [],
        "appium_ports": discovery_service.find_available_appium_ports(),
        "scanned_servers": list(server_urls)
    }
    
    for device in discovered:
        device_info = {
            "udid": device.udid,
            "platform": device.platform,
            "name": device.name,
            "os_version": device.os_version,
            "status": device.status,
            "appium_server_url": device.appium_server_url
        }
        result["discovered"].append(device_info)
        
        if auto_add:
            existing = db.query(Device).filter(Device.udid == device.udid).first()
            if existing:
                existing.name = device.name
                existing.os_version = device.os_version
                existing.status = device.status
                if device.appium_server_url:
                    existing.appium_server_url = device.appium_server_url
                db.commit()
                result["existing"].append(device.udid)
            else:
                new_device = Device(
                    name=device.name,
                    platform=device.platform,
                    udid=device.udid,
                    os_version=device.os_version,
                    appium_server_url=device.appium_server_url or default_url,
                    status=device.status
                )
                db.add(new_device)
                db.commit()
                result["added"].append(device.udid)
    
    return result


@router.post("/sync")
@require_auth
@log_operation("device", "update")
def sync_devices(
    request: Request,
    sync_all_servers: bool = Query(True, description="Sync from all configured Appium servers"),
    async_mode: bool = Query(False, description="Run sync in background"),
    appium_server_id: Optional[int] = Query(None, description="仅同步指定 Appium 服务器设备"),
    db: Session = Depends(get_db)
):
    """强制同步设备状态（与 WS 实时同步使用相同逻辑）"""
    if async_mode:
        from app.tasks.device_sync_tasks import sync_devices_task
        task = sync_devices_task.delay()
        return {"message": "Sync task started", "task_id": task.id}

    # 同步模式：直接调用与 WS 实时同步相同的逻辑
    from app.services.device_sync_background import get_device_sync_bg
    sync_bg = get_device_sync_bg()
    result = sync_bg._sync_devices_blocking()

    return {
        "added": result.get("added", 0),
        "updated": result.get("updated", 0),
        "offline": result.get("offline", 0),
        "total_scanned": result.get("total_scanned", 0),
        "synced_servers": result.get("synced_servers", []),
        "all_devices": result.get("all_devices", [])
    }






@router.get("/sync/status")
@require_auth
def get_sync_status(request: Request):
    """获取同步状态"""
    from app.config import settings
    from app.services.device_sync_background import get_device_sync_bg
    
    sync_bg = get_device_sync_bg()
    status = sync_bg.get_status()
    
    return {
        "sync_interval": settings.DEVICE_SYNC_INTERVAL,
        "default_appium_url": settings.DEFAULT_APPIUM_URL,
        "running": status["running"],
        "last_sync": status["last_sync"],
        "last_result": status["last_result"]
    }


# ========== 设备 CRUD ==========

@router.get("", response_model=DeviceListResponse)
@require_auth
def list_devices(
    request: Request,
    platform: Optional[str] = None,
    status: Optional[str] = None,
    group_id: Optional[int] = None,
    tag_id: Optional[int] = None,
    tag_ids: Optional[str] = None,
    appium_server_id: Optional[int] = Query(None, description="按 Appium 服务器 ID 筛选"),
    available_only: bool = Query(False, description="只返回在线且空闲的设备"),
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db)
):
    """获取设备列表"""
    query = db.query(Device)
    if platform:
        query = query.filter(Device.platform == platform)
    if status:
        query = query.filter(Device.status == status)
    if group_id:
        query = query.filter(Device.group_id == group_id)
    if tag_id:
        query = query.filter(Device.tags.any(DeviceTag.id == tag_id))
    if tag_ids:
        tag_id_list = [int(x) for x in tag_ids.split(",") if x.strip()]
        if tag_id_list:
            query = query.filter(Device.tags.any(DeviceTag.id.in_(tag_id_list)))
    
    # 按 Appium 服务器 ID 筛选
    if appium_server_id:
        from app.models.appium_server import AppiumServer
        server = db.query(AppiumServer).filter(AppiumServer.id == appium_server_id).first()
        if server:
            # 处理 URL 尾部斜杠可能不一致的问题
            from sqlalchemy import or_
            base_url = server.url.rstrip('/')
            query = query.filter(or_(
                Device.appium_server_url == base_url,
                Device.appium_server_url == base_url + '/'
            ))
    
    if available_only:
        query = query.filter(Device.status == DeviceStatusEnum.online)
        query = query.filter(Device.busy == False)
    
    total = query.count()
    items = query.offset(skip).limit(limit).all()
    return DeviceListResponse(items=items, total=total)


@router.get("/{device_id}", response_model=DeviceResponse)
@require_auth
def get_device(request: Request, device_id: int, db: Session = Depends(get_db)):
    """获取设备详情"""
    device = db.query(Device).filter(Device.id == device_id).first()
    if not device:
        raise HTTPException(status_code=404, detail="设备不存在")
    return device


def _ios_wda_endpoints(device):
    """为 iOS 设备算出 device_agent 地址与 WDA 产物路径（复用 AppDriver，无副作用）。"""
    from app.core.app_driver import AppDriver
    device_dict = {
        "id": device.id,
        "udid": device.udid,
        "name": device.name,
        "appium_server_url": device.appium_server_url,
    }
    driver = AppDriver(device_dict, {})
    return driver._get_agent_base_url(), driver._ios_wda_derived_data_path(), driver._ios_wda_local_port()


@router.get("/{device_id}/wda-status")
@require_auth
def get_device_wda_status(
    request: Request,
    device_id: int,
    refresh: bool = Query(False, description="强制重新检测（否则读 device_agent 内存缓存）"),
    db: Session = Depends(get_db)
):
    """查询 iOS 设备的 WDA 就绪状态（只读，不安装、不编译）。

    区分两件独立的事：设备是否已装 WDA、Mac 上预编译产物是否完整。
    产物损坏（缺 Info.plist/CFBundleIdentifier/可执行文件）时 ready=False，
    前端据此在设备列表标红并给出"安装 WDA"入口。仅 iOS 有意义。

    状态由 device_agent 内存缓存（不落库）：refresh=False 读缓存（刷新页面秒显），
    refresh=True 强制重算。设备离线时 device_agent 会释放缓存并返回 online=False。
    """
    import requests as _requests

    device = db.query(Device).filter(Device.id == device_id).first()
    if not device:
        raise HTTPException(status_code=404, detail="设备不存在")

    if device.platform != PlatformEnum.ios:
        return {"platform": device.platform.value, "applicable": False,
                "ready": None, "message": "仅 iOS 设备需要 WDA"}

    agent_url, derived_data_path, _ = _ios_wda_endpoints(device)

    try:
        session = _requests.Session()
        session.trust_env = False
        resp = session.post(
            f"{agent_url}/ios/wda-status",
            json={"udid": device.udid, "derived_data_path": derived_data_path, "refresh": refresh},
            timeout=30,
        )
        if resp.status_code != 200:
            return {"applicable": True, "ready": None, "reachable": False,
                    "message": f"device_agent 返回 {resp.status_code}"}
        data = resp.json()
        data["applicable"] = True
        data["reachable"] = True
        return data
    except Exception as e:
        # device_agent 连不上（Mac 离线/未启动 agent）时，状态未知而非报错
        return {"applicable": True, "ready": None, "reachable": False,
                "message": f"无法连接 device_agent: {e}"}


@router.post("/{device_id}/build-wda")
@require_auth
@log_operation("device", "update")
def build_device_wda(request: Request, device_id: int, db: Session = Depends(get_db)):
    """为 iOS 设备编译并安装 WDA（人工触发的前置维护动作，不跑用例）。

    安全约束：
      - 仅 iOS 设备；
      - 设备 busy（正在执行用例）时拒绝，避免杀掉正在用的 WDA 导致用例失败；
      - device_agent 内部串行编译（防 OOM）、装完释放 WDA 连接（防执行冲突）。

    首次安装通常需在设备上人工输入密码授权，前端应提示用户留意设备弹窗。
    编译耗时较长（2-5 分钟），前端应带 loading 同步等待。
    """
    import requests as _requests
    from app.services.ios_host_config_service import resolve_ios_xcode_config

    device = db.query(Device).filter(Device.id == device_id).first()
    if not device:
        raise HTTPException(status_code=404, detail="设备不存在")

    if device.platform != PlatformEnum.ios:
        raise HTTPException(status_code=400, detail="仅 iOS 设备需要安装 WDA")

    # busy 拦截（只读判断，不写 busy 字段，避免与 WS 同步/调度器竞争）
    if device.busy:
        raise HTTPException(status_code=409, detail="设备正在执行用例，请等待执行完成后再安装 WDA")

    if device.status != DeviceStatusEnum.online:
        raise HTTPException(status_code=409, detail="设备离线，无法安装 WDA")

    agent_url, derived_data_path, wda_port = _ios_wda_endpoints(device)
    xcode_config = resolve_ios_xcode_config(db, device.appium_server_url)

    try:
        session = _requests.Session()
        session.trust_env = False
        resp = session.post(
            f"{agent_url}/ios/build-wda",
            json={
                "udid": device.udid,
                "derived_data_path": derived_data_path,
                "org_id": xcode_config["org_id"],
                "signing_id": xcode_config["signing_id"],
                "keychain_password": xcode_config["keychain_password"],
                "wda_local_port": wda_port,
                "deployment_target": device.os_version or "",
                "timeout": 420,
            },
            timeout=480,  # 略大于 device_agent 侧 420s 编译超时
        )
        if resp.status_code != 200:
            raise HTTPException(status_code=502, detail=f"device_agent 返回 {resp.status_code}: {resp.text[:200]}")
        return resp.json()
    except HTTPException:
        raise
    except _requests.Timeout:
        raise HTTPException(status_code=504, detail="WDA 编译超时，请稍后在设备列表点『检测』查看结果")
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"无法连接 device_agent: {e}")


@router.post("", response_model=DeviceResponse)
@require_auth
@log_operation("device", "create")
def create_device(request: Request, device_in: DeviceCreate, db: Session = Depends(get_db)):
    """创建设备（支持 Android / iOS 真机以及 Web 浏览器执行槽位）"""
    import uuid
    from app.config import settings

    device_data = device_in.model_dump(exclude={"tag_ids"})
    platform_val = str(
        getattr(device_in.platform, "value", device_in.platform) or ""
    ).lower()

    if platform_val == "web":
        if not (device_data.get("udid") or "").strip():
            browser_cfg = device_data.get("browser_config") or {}
            browser_name = str(browser_cfg.get("browser") or "chromium").lower()
            device_data["udid"] = f"web-{browser_name}-{uuid.uuid4().hex[:8]}"
        if not (device_data.get("appium_server_url") or "").strip():
            browser_cfg = device_data.get("browser_config") or {}
            device_data["appium_server_url"] = (
                str(browser_cfg.get("ws_endpoint") or "").strip()
                or settings.PLAYWRIGHT_SERVER_URL
                or "local"
            )
        device_data["status"] = DeviceStatusEnum.online
    else:
        if not (device_data.get("udid") or "").strip():
            raise HTTPException(status_code=400, detail="移动端设备必须填写 UDID")
        if not (device_data.get("appium_server_url") or "").strip():
            raise HTTPException(status_code=400, detail="移动端设备必须填写 Appium 服务器地址")

    existing = db.query(Device).filter(Device.udid == device_data["udid"]).first()
    if existing:
        raise HTTPException(status_code=400, detail="该 UDID 的设备已存在")

    device = Device(**device_data)
    
    if device_in.tag_ids:
        tags = db.query(DeviceTag).filter(DeviceTag.id.in_(device_in.tag_ids)).all()
        device.tags = tags
    
    db.add(device)
    db.commit()
    db.refresh(device)
    return device


@router.put("/{device_id}", response_model=DeviceResponse)
@require_auth
@log_operation("device", "update")
def update_device(request: Request, device_id: int, device_in: DeviceUpdate, db: Session = Depends(get_db)):
    """更新设备"""
    device = db.query(Device).filter(Device.id == device_id).first()
    if not device:
        raise HTTPException(status_code=404, detail="设备不存在")
    
    update_data = device_in.model_dump(exclude_unset=True, exclude={"tag_ids"})
    for field, value in update_data.items():
        setattr(device, field, value)
    
    if device_in.tag_ids is not None:
        tags = db.query(DeviceTag).filter(DeviceTag.id.in_(device_in.tag_ids)).all()
        device.tags = tags
    
    db.commit()
    db.refresh(device)
    return device


@router.put("/{device_id}/tags")
@require_auth
@log_operation("device", "update")
def set_device_tags(request: Request, device_id: int, tag_ids: List[int], db: Session = Depends(get_db)):
    """设置设备标签"""
    device = db.query(Device).filter(Device.id == device_id).first()
    if not device:
        raise HTTPException(status_code=404, detail="设备不存在")
    
    tags = db.query(DeviceTag).filter(DeviceTag.id.in_(tag_ids)).all()
    device.tags = tags
    db.commit()
    db.refresh(device)
    return {"message": "标签已更新", "tags": [{"id": t.id, "name": t.name} for t in device.tags]}


@router.post("/batch-group")
@require_auth
@log_operation("device", "update")
def batch_set_group(request: Request, req: BatchSetGroupRequest, db: Session = Depends(get_db)):
    """批量设置设备分组"""
    devices = db.query(Device).filter(Device.id.in_(req.device_ids)).all()
    if not devices:
        raise HTTPException(status_code=404, detail="未找到设备")
    
    for device in devices:
        device.group_id = req.group_id
    
    db.commit()
    return {"message": f"已更新 {len(devices)} 个设备", "count": len(devices)}


@router.post("/batch-tags")
@require_auth
@log_operation("device", "update")
def batch_set_tags(request: Request, req: BatchSetTagsRequest, db: Session = Depends(get_db)):
    """批量设置设备标签"""
    devices = db.query(Device).filter(Device.id.in_(req.device_ids)).all()
    if not devices:
        raise HTTPException(status_code=404, detail="未找到设备")
    
    tags = db.query(DeviceTag).filter(DeviceTag.id.in_(req.tag_ids)).all()
    
    for device in devices:
        if req.mode == "replace":
            device.tags = tags
        elif req.mode == "add":
            existing_tag_ids = {t.id for t in device.tags}
            for tag in tags:
                if tag.id not in existing_tag_ids:
                    device.tags.append(tag)
        elif req.mode == "remove":
            device.tags = [t for t in device.tags if t.id not in req.tag_ids]
    
    db.commit()
    return {"message": f"已更新 {len(devices)} 个设备", "count": len(devices), "mode": req.mode}


@router.delete("/{device_id}")
@require_auth
@log_operation("device", "delete")
def delete_device(request: Request, device_id: int, db: Session = Depends(get_db)):
    """删除设备"""
    device = db.query(Device).filter(Device.id == device_id).first()
    if not device:
        raise HTTPException(status_code=404, detail="设备不存在")
    
    db.delete(device)
    db.commit()
    return {"message": "设备已删除"}


# ========== 设备分组 API ==========

@group_router.get("", response_model=DeviceGroupListResponse)
@require_auth
def list_device_groups(
    request: Request,
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db)
):
    """获取设备分组列表"""
    query = db.query(DeviceGroup)
    total = query.count()
    items = query.offset(skip).limit(limit).all()
    return DeviceGroupListResponse(items=items, total=total)


@group_router.get("/{group_id}", response_model=DeviceGroupResponse)
@require_auth
def get_device_group(request: Request, group_id: int, db: Session = Depends(get_db)):
    """获取设备分组详情"""
    group = db.query(DeviceGroup).filter(DeviceGroup.id == group_id).first()
    if not group:
        raise HTTPException(status_code=404, detail="设备分组不存在")
    return group


@group_router.post("", response_model=DeviceGroupResponse)
@require_auth
@log_operation("device_group", "create")
def create_device_group(request: Request, group_in: DeviceGroupCreate, db: Session = Depends(get_db)):
    """创建设备分组"""
    group = DeviceGroup(**group_in.model_dump())
    db.add(group)
    db.commit()
    db.refresh(group)
    return group


@group_router.put("/{group_id}", response_model=DeviceGroupResponse)
@require_auth
@log_operation("device_group", "update")
def update_device_group(request: Request, group_id: int, group_in: DeviceGroupUpdate, db: Session = Depends(get_db)):
    """更新设备分组"""
    group = db.query(DeviceGroup).filter(DeviceGroup.id == group_id).first()
    if not group:
        raise HTTPException(status_code=404, detail="设备分组不存在")
    
    update_data = group_in.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(group, field, value)
    
    db.commit()
    db.refresh(group)
    return group


@group_router.delete("/{group_id}")
@require_auth
@log_operation("device_group", "delete")
def delete_device_group(request: Request, group_id: int, db: Session = Depends(get_db)):
    """删除设备分组"""
    group = db.query(DeviceGroup).filter(DeviceGroup.id == group_id).first()
    if not group:
        raise HTTPException(status_code=404, detail="设备分组不存在")
    
    db.delete(group)
    db.commit()
    return {"message": "设备分组已删除"}


# ========== 设备标签 API ==========

@tag_router.get("", response_model=DeviceTagListResponse)
@require_auth
def list_device_tags(
    request: Request,
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db)
):
    """获取设备标签列表"""
    query = db.query(DeviceTag)
    total = query.count()
    tags = query.offset(skip).limit(limit).all()
    
    items = []
    for tag in tags:
        tag_dict = {
            "id": tag.id,
            "name": tag.name,
            "color": tag.color,
            "description": tag.description,
            "device_count": len(tag.devices) if tag.devices else 0,
            "created_at": tag.created_at,
            "updated_at": tag.updated_at
        }
        items.append(tag_dict)
    
    return DeviceTagListResponse(items=items, total=total)


@tag_router.get("/{tag_id}", response_model=DeviceTagResponse)
@require_auth
def get_device_tag(request: Request, tag_id: int, db: Session = Depends(get_db)):
    """获取设备标签详情"""
    tag = db.query(DeviceTag).filter(DeviceTag.id == tag_id).first()
    if not tag:
        raise HTTPException(status_code=404, detail="设备标签不存在")
    return tag


@tag_router.post("", response_model=DeviceTagResponse)
@require_auth
@log_operation("device_tag", "create")
def create_device_tag(request: Request, tag_in: DeviceTagCreate, db: Session = Depends(get_db)):
    """创建设备标签"""
    existing = db.query(DeviceTag).filter(DeviceTag.name == tag_in.name).first()
    if existing:
        raise HTTPException(status_code=400, detail="该名称的标签已存在")
    
    tag = DeviceTag(**tag_in.model_dump())
    db.add(tag)
    db.commit()
    db.refresh(tag)
    return tag


@tag_router.put("/{tag_id}", response_model=DeviceTagResponse)
@require_auth
@log_operation("device_tag", "update")
def update_device_tag(request: Request, tag_id: int, tag_in: DeviceTagUpdate, db: Session = Depends(get_db)):
    """更新设备标签"""
    tag = db.query(DeviceTag).filter(DeviceTag.id == tag_id).first()
    if not tag:
        raise HTTPException(status_code=404, detail="设备标签不存在")
    
    if tag_in.name:
        existing = db.query(DeviceTag).filter(
            DeviceTag.name == tag_in.name, 
            DeviceTag.id != tag_id
        ).first()
        if existing:
            raise HTTPException(status_code=400, detail="该名称的标签已存在")
    
    update_data = tag_in.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(tag, field, value)
    
    db.commit()
    db.refresh(tag)
    return tag


@tag_router.delete("/{tag_id}")
@require_auth
@log_operation("device_tag", "delete")
def delete_device_tag(request: Request, tag_id: int, db: Session = Depends(get_db)):
    """删除设备标签"""
    tag = db.query(DeviceTag).filter(DeviceTag.id == tag_id).first()
    if not tag:
        raise HTTPException(status_code=404, detail="设备标签不存在")
    
    db.delete(tag)
    db.commit()
    return {"message": "设备标签已删除"}


@tag_router.get("/{tag_id}/devices", response_model=DeviceListResponse)
@require_auth
def get_devices_by_tag(request: Request, tag_id: int, db: Session = Depends(get_db)):
    """获取标签关联的设备"""
    tag = db.query(DeviceTag).filter(DeviceTag.id == tag_id).first()
    if not tag:
        raise HTTPException(status_code=404, detail="设备标签不存在")
    
    devices = tag.devices
    return DeviceListResponse(items=devices, total=len(devices))
