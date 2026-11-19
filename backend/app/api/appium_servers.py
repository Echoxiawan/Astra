"""
Appium 服务器管理 API

提供 Appium 服务器的 CRUD 操作和心跳检测
"""
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from typing import List, Optional
from datetime import datetime
import requests
from urllib.parse import urlsplit, urlunsplit

from app.database import get_db
from app.models.appium_server import AppiumServer, AppiumServerStatusEnum
from app.models.device import Device
from app.services.ios_host_config_service import normalize_appium_url
from app.core.crypto import encrypt_password
from app.core.logger import get_logger
from pydantic import BaseModel

logger = get_logger()

router = APIRouter(prefix="/appium-servers", tags=["Appium服务器管理"])
REQUESTS_SESSION = requests.Session()
REQUESTS_SESSION.trust_env = False


# ========== Schemas ==========

class AppiumServerCreate(BaseModel):
    name: str
    url: str
    description: Optional[str] = None
    xcode_org_id: str
    xcode_signing_id: str
    keychain_password: Optional[str] = None


class AppiumServerUpdate(BaseModel):
    name: Optional[str] = None
    url: Optional[str] = None
    description: Optional[str] = None
    xcode_org_id: str
    xcode_signing_id: str
    keychain_password: Optional[str] = None
    clear_keychain_password: bool = False


class AppiumServerResponse(BaseModel):
    id: int
    name: str
    url: str
    description: Optional[str]
    xcode_org_id: Optional[str]
    xcode_signing_id: Optional[str]
    keychain_password: Optional[str]
    xcode_configured: bool
    keychain_password_configured: bool
    status: str
    last_heartbeat: Optional[str]
    created_at: Optional[str]
    updated_at: Optional[str]

    class Config:
        from_attributes = True


def _normalize_url(raw_url: str) -> str:
    return normalize_appium_url(raw_url)


def _candidate_status_urls(raw_url: str) -> List[str]:
    normalized = _normalize_url(raw_url)
    parsed = urlsplit(normalized)
    path = parsed.path.rstrip("/")
    base = urlunsplit((parsed.scheme, parsed.netloc, path, "", ""))
    candidates = [f"{base}/status"]

    # 兼容带路径的反向代理或旧版 /wd/hub 入口
    if path:
        root = urlunsplit((parsed.scheme, parsed.netloc, "", "", ""))
        candidates.append(f"{root}/status")

    seen = set()
    ordered = []
    for item in candidates:
        if item not in seen:
            seen.add(item)
            ordered.append(item)
    return ordered


def _probe_appium_status(raw_url: str):
    last_error = "无法连接"
    for status_url in _candidate_status_urls(raw_url):
        try:
            response = REQUESTS_SESSION.get(status_url, timeout=5)
            if response.status_code == 200:
                return True, response, status_url
            last_error = f"响应异常: {response.status_code} ({status_url})"
        except requests.exceptions.Timeout:
            last_error = f"连接超时: {status_url}"
        except requests.exceptions.ConnectionError:
            last_error = f"无法连接: {status_url}"
        except Exception as e:
            last_error = f"{str(e)} ({status_url})"
    return False, last_error, None


# ========== API Endpoints ==========

@router.get("", response_model=List[AppiumServerResponse])
def list_appium_servers(db: Session = Depends(get_db)):
    """获取所有 Appium 服务器列表"""
    servers = db.query(AppiumServer).order_by(AppiumServer.id).all()
    return [s.to_dict() for s in servers]


@router.post("", response_model=AppiumServerResponse)
def create_appium_server(data: AppiumServerCreate, db: Session = Depends(get_db)):
    """添加 Appium 服务器"""
    # 规范化 URL（补全协议并移除末尾斜杠）
    url = _normalize_url(data.url)
    existing = db.query(AppiumServer).all()
    if any(_normalize_url(server.url) == url for server in existing):
        raise HTTPException(status_code=400, detail=f"URL '{url}' 已存在")
    
    server = AppiumServer(
        name=data.name,
        url=url,
        description=data.description,
        xcode_org_id=(data.xcode_org_id or "").strip() or None,
        xcode_signing_id=(data.xcode_signing_id or "").strip() or None,
        keychain_password_encrypted=(
            encrypt_password(data.keychain_password.strip())
            if data.keychain_password and data.keychain_password.strip()
            else None
        ),
        status=AppiumServerStatusEnum.unknown
    )
    db.add(server)
    db.commit()
    db.refresh(server)
    
    logger.info(f"添加 Appium 服务器: {server.name} ({server.url})")
    return server.to_dict()


@router.get("/{server_id}", response_model=AppiumServerResponse)
def get_appium_server(server_id: int, db: Session = Depends(get_db)):
    """获取单个 Appium 服务器"""
    server = db.query(AppiumServer).filter(AppiumServer.id == server_id).first()
    if not server:
        raise HTTPException(status_code=404, detail="服务器不存在")
    return server.to_dict()


@router.put("/{server_id}", response_model=AppiumServerResponse)
def update_appium_server(server_id: int, data: AppiumServerUpdate, db: Session = Depends(get_db)):
    """更新 Appium 服务器"""
    server = db.query(AppiumServer).filter(AppiumServer.id == server_id).first()
    if not server:
        raise HTTPException(status_code=404, detail="服务器不存在")
    
    old_url = server.url
    if data.name is not None:
        server.name = data.name
    if data.url is not None:
        new_url = _normalize_url(data.url)
        duplicate = (
            db.query(AppiumServer)
            .filter(AppiumServer.id != server_id)
            .all()
        )
        if any(_normalize_url(item.url) == new_url for item in duplicate):
            raise HTTPException(status_code=400, detail=f"URL '{new_url}' 已存在")
        server.url = new_url
        if old_url != new_url:
            db.query(Device).filter(Device.appium_server_url == old_url).update(
                {Device.appium_server_url: new_url}, synchronize_session=False
            )
    if data.description is not None:
        server.description = data.description
    if data.xcode_org_id is not None:
        server.xcode_org_id = data.xcode_org_id.strip() or None
    if data.xcode_signing_id is not None:
        server.xcode_signing_id = data.xcode_signing_id.strip() or None
    if data.clear_keychain_password:
        server.keychain_password_encrypted = None
    elif data.keychain_password is not None:
        # 空字符串表示保留已保存的密码，避免前端不回显明文时误清除。
        password = data.keychain_password.strip()
        if password:
            server.keychain_password_encrypted = encrypt_password(password)
    
    db.commit()
    db.refresh(server)
    
    logger.info(f"更新 Appium 服务器: {server.name}")
    return server.to_dict()


@router.delete("/{server_id}")
def delete_appium_server(server_id: int, db: Session = Depends(get_db)):
    """删除 Appium 服务器"""
    server = db.query(AppiumServer).filter(AppiumServer.id == server_id).first()
    if not server:
        raise HTTPException(status_code=404, detail="服务器不存在")
    
    # 检查是否有设备关联此服务器
    device_count = db.query(Device).filter(
        Device.appium_server_url == server.url
    ).count()
    if device_count > 0:
        raise HTTPException(
            status_code=400, 
            detail=f"无法删除：有 {device_count} 个设备关联此服务器"
        )
    
    db.delete(server)
    db.commit()
    
    logger.info(f"删除 Appium 服务器: {server.name}")
    return {"message": "删除成功"}


@router.post("/{server_id}/heartbeat")
def check_heartbeat(server_id: int, db: Session = Depends(get_db)):
    """检测 Appium 服务器心跳"""
    server = db.query(AppiumServer).filter(AppiumServer.id == server_id).first()
    if not server:
        raise HTTPException(status_code=404, detail="服务器不存在")
    
    ok, result, status_url = _probe_appium_status(server.url)
    if ok:
        response = result
        server.status = AppiumServerStatusEnum.online
        server.last_heartbeat = datetime.now()
        db.commit()

        status_data = response.json()
        return {
            "status": "online",
            "message": f"服务器在线 ({status_url})",
            "appium_info": status_data.get("value", {})
        }

    server.status = AppiumServerStatusEnum.offline
    db.commit()
    return {"status": "offline", "message": result}


def _do_heartbeat_all(db: Session) -> list:
    """所有 Appium 服务器心跳检测核心逻辑，返回服务器状态列表。
    
    同时被 API 接口 /heartbeat-all 和后台定时同步服务复用。
    """
    servers = db.query(AppiumServer).all()
    results = []
    for server in servers:
        ok, _, _ = _probe_appium_status(server.url)
        if ok:
            server.status = AppiumServerStatusEnum.online
            server.last_heartbeat = datetime.now()
        else:
            server.status = AppiumServerStatusEnum.offline
        results.append(server.to_dict())
    db.commit()
    return results


@router.post("/heartbeat-all")
def check_all_heartbeat(db: Session = Depends(get_db)):
    """检测所有 Appium 服务器心跳"""
    results = _do_heartbeat_all(db)
    return {"results": results}
