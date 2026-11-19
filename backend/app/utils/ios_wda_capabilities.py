"""iOS WebDriverAgent 会话能力的统一计算。"""

import hashlib
import os
import re
from typing import Any, Dict, Optional
from urllib.parse import urlparse


def ios_device_agent_url(appium_server_url: str) -> str:
    """由 Appium 地址推导同宿主机 device_agent 地址。"""
    parsed = urlparse(str(appium_server_url or ""))
    host = parsed.hostname or "localhost"
    return f"http://{host}:5070"


def safe_ios_device_token(udid: str, device_name: str = "") -> str:
    raw = str(udid or device_name or "ios-device")
    token = re.sub(r"[^A-Za-z0-9_-]", "_", raw)
    return token[:80] or "ios-device"


def ios_wda_local_port(
    device_id: Optional[Any], udid: str, device_name: str = ""
) -> int:
    """按设备稳定分配 WDA 端口，避免同一宿主上的设备互相抢占。"""
    if device_id is not None:
        try:
            return 8100 + (int(device_id) % 1000)
        except (TypeError, ValueError):
            pass
    identity = str(udid or device_name or "ios-device")
    digest = hashlib.sha1(identity.encode("utf-8")).hexdigest()
    return 8100 + (int(digest[:8], 16) % 1000)


def ios_wda_derived_data_path(udid: str, device_name: str = "") -> str:
    return os.path.join(
        "/tmp", f"appium-wda-{safe_ios_device_token(udid, device_name)}"
    )


def ios_wda_capabilities(
    *,
    device_id: Optional[Any],
    udid: str,
    device_name: str = "",
    use_prebuilt_wda: bool,
) -> Dict[str, Any]:
    """返回 AI 实时执行和脚本执行共用的 WDA 能力。"""
    return {
        "appium:usePrebuiltWDA": bool(use_prebuilt_wda),
        "appium:shouldUseSingletonTestManager": True,
        "appium:wdaLocalPort": ios_wda_local_port(device_id, udid, device_name),
        "appium:derivedDataPath": ios_wda_derived_data_path(udid, device_name),
        "appium:wdaLaunchTimeout": 300000,
        "appium:wdaConnectionTimeout": 120000,
        "appium:wdaStartupRetries": 2,
        "appium:wdaStartupRetryInterval": 20000,
        "appium:newCommandTimeout": 600,
        "appium:showXcodeLog": True,
    }
