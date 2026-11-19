"""按 Appium 宿主机解析 iOS WDA/Xcode 运行配置。"""
from __future__ import annotations

from typing import Any, Optional
from urllib.parse import urlsplit, urlunsplit

from sqlalchemy.orm import Session

from app.config import settings
from app.core.crypto import decrypt_password
from app.models.appium_server import AppiumServer


def normalize_appium_url(raw_url: str) -> str:
    """规范化 Appium URL，用于宿主机配置匹配。"""
    value = str(raw_url or "").strip()
    if not value:
        return ""
    if not value.startswith(("http://", "https://")):
        value = f"http://{value}"
    parsed = urlsplit(value)
    return urlunsplit(
        (
            (parsed.scheme or "http").lower(),
            parsed.netloc.lower(),
            parsed.path.rstrip("/"),
            "",
            "",
        )
    )


def _origin(raw_url: str) -> tuple[str, str]:
    parsed = urlsplit(normalize_appium_url(raw_url))
    return (parsed.scheme, parsed.netloc)


def find_appium_server(db: Session, appium_server_url: str) -> Optional[AppiumServer]:
    """按设备保存的 Appium URL 找到宿主机配置。"""
    target = normalize_appium_url(appium_server_url)
    if not target:
        return None

    servers = db.query(AppiumServer).all()
    exact = [server for server in servers if normalize_appium_url(server.url) == target]
    if exact:
        return exact[0]

    # 兼容设备 URL 与管理页面 URL 只差 /wd/hub 路径的历史数据。
    target_origin = _origin(target)
    same_origin = [
        server for server in servers if _origin(server.url) == target_origin
    ]
    return same_origin[0] if len(same_origin) == 1 else None


def resolve_ios_xcode_config(db: Session, appium_server_url: str) -> dict[str, Any]:
    """解析设备所属 Mac 的 Xcode 和 Keychain 配置，未配置时回退全局配置。"""
    server = find_appium_server(db, appium_server_url)
    org_id = str(getattr(server, "xcode_org_id", "") or "").strip()
    signing_id = str(getattr(server, "xcode_signing_id", "") or "").strip()
    keychain_password = ""

    encrypted_password = str(
        getattr(server, "keychain_password_encrypted", "") or ""
    ).strip()
    if encrypted_password:
        keychain_password = decrypt_password(encrypted_password) or ""

    if not org_id:
        org_id = str(settings.IOS_XCODE_ORG_ID or "").strip()
    if not signing_id:
        signing_id = str(settings.IOS_XCODE_SIGNING_ID or "Apple Development").strip()
    if not keychain_password:
        # 兼容尚未迁移宿主机密码的旧部署；新配置优先使用 AppiumServer 密文。
        keychain_password = str(settings.IOS_KEYCHAIN_PASSWORD or "").strip()

    server_configured = bool(
        server
        and (server.xcode_org_id or server.xcode_signing_id or encrypted_password)
    )
    return {
        "server_id": server.id if server else None,
        "server_url": server.url if server else normalize_appium_url(appium_server_url),
        "org_id": org_id,
        "signing_id": signing_id or "Apple Development",
        "keychain_password": keychain_password,
        "source": "appium_server" if server_configured else "global",
    }
