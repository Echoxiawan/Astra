"""
设备发现服务

通过 Appium 节点旁路的 device_agent 发现设备，后端不直接依赖本机 adb。
"""
import re
import requests
from urllib.parse import urlsplit
from typing import List, Dict, Any, Optional
from dataclasses import dataclass
import logging

logger = logging.getLogger(__name__)


@dataclass
class DiscoveredDevice:
    udid: str
    platform: str
    name: str
    os_version: str
    status: str
    appium_server_url: Optional[str] = None  # 设备所属的 Appium 服务器


class DeviceDiscoveryService:
    """设备发现服务（支持远程 Appium 服务器）"""
    
    def __init__(self, appium_base_url: str = "http://localhost:4723"):
        self.appium_base_url = appium_base_url.rstrip("/")
        self._session = requests.Session()
        self._session.trust_env = False
    
    # ========== 远程模式（推荐）==========
    
    def discover_devices_via_appium(self, appium_url: str = None) -> List[DiscoveredDevice]:
        """
        通过 Appium 服务器发现设备（纯远程模式）
        
        这个方法不依赖本地 ADB/idevice 工具，
        而是通过调用 Appium 服务器的 API 获取连接的设备信息。
        
        注意：Appium 本身没有直接的 "list devices" API，
        所以这里我们通过检查 /sessions 和服务器状态来判断。
        对于更完整的设备列表，建议在 Appium 服务器端部署设备列表接口。
        """
        url = (appium_url or self.appium_base_url).rstrip("/")
        devices = []
        
        try:
            # 检查 Appium 服务器是否在线（兼容 /wd/hub）
            if not self._probe_status(url):
                return devices

            # 优先尝试本机 device-agent（更准确）
            agent_devices = self._fetch_agent_devices(url)
            existing_udids = {d.udid for d in devices}
            for item in agent_devices:
                udid = item.get("udid") or item.get("deviceId") or item.get("id")
                if not udid or udid in existing_udids:
                    continue
                platform = (item.get("platform") or item.get("platformName") or "").lower()
                device_name = item.get("name") or item.get("deviceName") or item.get("model") or "Unknown"
                os_version = item.get("os_version") or item.get("platformVersion") or item.get("osVersion") or ""
                status = item.get("status") or "online"
                devices.append(DiscoveredDevice(
                    udid=udid,
                    platform=platform,
                    name=device_name,
                    os_version=os_version,
                    status=status,
                    appium_server_url=url
                ))

            existing_udids = {d.udid for d in devices}

            # 获取当前活跃的 sessions（兼容 /wd/hub 与不同返回格式）
            sessions = self._fetch_sessions(url)
            for session in sessions:
                caps = session.get("capabilities", {}) or session.get("desiredCapabilities", {})
                udid = caps.get("udid") or caps.get("deviceUDID") or caps.get("appium:udid")
                platform = (caps.get("platformName") or caps.get("platform") or "").lower()
                device_name = caps.get("deviceName") or caps.get("appium:deviceName") or "Unknown"
                os_version = caps.get("platformVersion") or caps.get("appium:platformVersion") or ""
                
                if udid:
                    devices.append(DiscoveredDevice(
                        udid=udid,
                        platform=platform,
                        name=device_name,
                        os_version=os_version,
                        status="online",
                        appium_server_url=url
                    ))

            # 兼容部分 Appium 扩展：无会话也能返回设备列表
            listed_devices = self._fetch_device_list(url)
            for item in listed_devices:
                udid = item.get("udid") or item.get("deviceId") or item.get("id")
                if not udid or udid in existing_udids:
                    continue
                platform = (item.get("platformName") or item.get("platform") or "").lower()
                device_name = item.get("name") or item.get("deviceName") or item.get("model") or "Unknown"
                os_version = item.get("platformVersion") or item.get("osVersion") or ""
                state = (item.get("state") or item.get("status") or "").lower()
                status = "online" if state in ("device", "online", "available") else "offline" if state else "online"
                devices.append(DiscoveredDevice(
                    udid=udid,
                    platform=platform,
                    name=device_name,
                    os_version=os_version,
                    status=status,
                    appium_server_url=url
                ))
            
        except requests.exceptions.RequestException as e:
            print(f"连接 Appium 服务器失败 ({url}): {e}")
        except Exception as e:
            print(f"发现设备异常: {e}")
        
        return devices

    def _candidate_base_urls(self, base_url: str) -> List[str]:
        base = base_url.rstrip("/")
        candidates = [base]
        if not base.endswith("/wd/hub"):
            candidates.append(f"{base}/wd/hub")
        # 去重保持顺序
        seen = set()
        ordered = []
        for item in candidates:
            if item not in seen:
                seen.add(item)
                ordered.append(item)
        return ordered

    def _probe_status(self, base_url: str) -> bool:
        for base in self._candidate_base_urls(base_url):
            try:
                resp = self._session.get(f"{base}/status", timeout=2)
                if resp.status_code == 200:
                    return True
            except requests.exceptions.RequestException:
                continue
        return False

    def _fetch_sessions(self, base_url: str) -> List[Dict[str, Any]]:
        for base in self._candidate_base_urls(base_url):
            try:
                resp = self._session.get(f"{base}/sessions", timeout=2)
                if resp.status_code != 200:
                    continue
                payload = resp.json()
                sessions = payload.get("value")
                if isinstance(sessions, dict):
                    sessions = sessions.get("value") or sessions.get("sessions") or []
                if isinstance(sessions, list):
                    return sessions
            except requests.exceptions.RequestException:
                continue
            except Exception:
                continue
        return []

    def _fetch_device_list(self, base_url: str) -> List[Dict[str, Any]]:
        endpoints = [
            "/appium/device/list",
            "/appium/devices",
            "/device/list"
        ]
        for base in self._candidate_base_urls(base_url):
            for endpoint in endpoints:
                try:
                    resp = self._session.get(f"{base}{endpoint}", timeout=2)
                    if resp.status_code != 200:
                        continue
                    payload = resp.json()
                    items = payload.get("value", payload)
                    if isinstance(items, dict):
                        items = items.get("devices") or items.get("value") or []
                    if isinstance(items, list):
                        return items
                except requests.exceptions.RequestException:
                    continue
                except Exception:
                    continue
        return []

    def _fetch_agent_devices(self, base_url: str) -> List[Dict[str, Any]]:
        """从 device_agent（端口 5070）拉取设备列表。

        device_agent 运行在 Appium 宿主 Mac 上，通过 adb/idevice 扫描本地连接的真实设备。
        超时设置为 8 秒：device_agent 首次扫描 USB 设备可能需要 3-5 秒。
        """
        try:
            parsed = urlsplit(base_url)
            host = parsed.hostname
            if not host:
                logger.debug(f"[DeviceAgent] 无法解析 host：{base_url}")
                return []
            scheme = parsed.scheme or "http"
            agent_url = f"{scheme}://{host}:5070/devices"
            logger.debug(f"[DeviceAgent] 正在请求设备列表：{agent_url}")
            resp = self._session.get(agent_url, timeout=8)
            if resp.status_code != 200:
                logger.warning(f"[DeviceAgent] 请求失败，HTTP {resp.status_code}：{agent_url}")
                return []
            payload = resp.json()
            items = payload.get("devices", payload)
            if isinstance(items, list):
                logger.info(f"[DeviceAgent] 从 {agent_url} 获取到 {len(items)} 台设备")
                return items
            logger.warning(f"[DeviceAgent] 返回格式异常（非列表）：{type(items)}")
        except requests.exceptions.Timeout:
            logger.warning(f"[DeviceAgent] 请求超时（>8s）：http://{host}:5070/devices，device_agent 可能未启动")
        except requests.exceptions.ConnectionError:
            logger.debug(f"[DeviceAgent] 连接失败（device_agent 未运行）：http://{host}:5070")
        except Exception as e:
            logger.warning(f"[DeviceAgent] 请求异常：{e}")
        return []
    
    def discover_from_multiple_servers(self, server_urls: List[str]):
        """从多个 Appium 服务器发现设备，同时返回实际可达的 URL 集合"""
        all_devices = []
        seen_udids = set()
        reachable_urls = set()

        for url in server_urls:
            # 先探测服务器是否在线
            if self._probe_status(url):
                reachable_urls.add(url.rstrip("/"))
            devices = self.discover_devices_via_appium(url)
            for device in devices:
                if device.udid not in seen_udids:
                    seen_udids.add(device.udid)
                    all_devices.append(device)

        return all_devices, reachable_urls

    
    def check_appium_server_status(self, appium_url: str = None) -> Dict[str, Any]:
        """检查 Appium 服务器状态"""
        url = (appium_url or self.appium_base_url).rstrip("/")
        
        try:
            last_status = None
            for base in self._candidate_base_urls(url):
                response = self._session.get(f"{base}/status", timeout=5)
                last_status = response.status_code
                if response.status_code == 200:
                    data = response.json()
                    return {
                        "online": True,
                        "url": base,
                        "info": data.get("value", {})
                    }
            return {"online": False, "url": url, "error": f"HTTP {last_status}"}
        except requests.exceptions.Timeout:
            return {"online": False, "url": url, "error": "连接超时"}
        except requests.exceptions.ConnectionError:
            return {"online": False, "url": url, "error": "无法连接"}
        except Exception as e:
            return {"online": False, "url": url, "error": str(e)}
    
    # ========== 本地兼容入口：不直接调用本机 adb，委托当前 Appium 节点的 device_agent ==========
    
    def discover_all_devices(self) -> List[DiscoveredDevice]:
        """发现所有设备。"""
        return self.discover_devices_via_appium(self.appium_base_url)
    
    def discover_android_devices(self) -> List[DiscoveredDevice]:
        """发现 Android 设备。"""
        return [
            device for device in self.discover_devices_via_appium(self.appium_base_url)
            if (device.platform or "").lower() == "android"
        ]
    
    def _get_android_device_info(self, udid: str) -> Dict[str, str]:
        return {}
    
    def discover_ios_devices(self) -> List[DiscoveredDevice]:
        """发现 iOS 设备（本地模式）"""
        devices = []
        
        devices.extend(self._discover_ios_via_idevice())
        
        xcrun_devices = self._discover_ios_via_xcrun()
        existing_udids = {d.udid for d in devices}
        for device in xcrun_devices:
            if device.udid not in existing_udids:
                devices.append(device)
        
        return devices
    
    def _discover_ios_via_idevice(self) -> List[DiscoveredDevice]:
        devices = []
        try:
            result = subprocess.run(
                ["idevice_id", "-l"],
                capture_output=True,
                text=True,
                timeout=10
            )
            
            if result.returncode != 0:
                return devices
            
            udids = result.stdout.strip().split("\n")
            
            for udid in udids:
                udid = udid.strip()
                if not udid:
                    continue
                
                device_info = self._get_ios_device_info_via_idevice(udid)
                
                devices.append(DiscoveredDevice(
                    udid=udid,
                    platform="ios",
                    name=device_info.get("name", f"iOS-{udid[:8]}"),
                    os_version=device_info.get("os_version", ""),
                    status="online",
                    appium_server_url=self.appium_base_url
                ))
        
        except FileNotFoundError:
            pass
        except subprocess.TimeoutExpired:
            pass
        except Exception:
            pass
        
        return devices
    
    def _get_ios_device_info_via_idevice(self, udid: str) -> Dict[str, str]:
        info = {}
        
        try:
            result = subprocess.run(
                ["ideviceinfo", "-u", udid, "-k", "DeviceName"],
                capture_output=True,
                text=True,
                timeout=5
            )
            if result.returncode == 0 and result.stdout.strip():
                info["name"] = result.stdout.strip()
        except Exception:
            pass
        
        try:
            result = subprocess.run(
                ["ideviceinfo", "-u", udid, "-k", "ProductVersion"],
                capture_output=True,
                text=True,
                timeout=5
            )
            if result.returncode == 0 and result.stdout.strip():
                info["os_version"] = result.stdout.strip()
        except Exception:
            pass
        
        return info
    
    def _discover_ios_via_xcrun(self) -> List[DiscoveredDevice]:
        devices = []
        try:
            result = subprocess.run(
                ["xcrun", "xctrace", "list", "devices"],
                capture_output=True,
                text=True,
                timeout=10
            )
            
            if result.returncode != 0:
                return devices
            
            lines = result.stdout.strip().split("\n")
            current_section = None
            
            for line in lines:
                line = line.strip()
                
                if line == "== Devices ==":
                    current_section = "online"
                    continue
                elif line == "== Devices Offline ==":
                    current_section = "offline"
                    continue
                elif line == "== Simulators ==":
                    current_section = "simulator"
                    continue
                elif line.startswith("=="):
                    current_section = None
                    continue
                
                if current_section == "simulator":
                    continue
                
                if current_section is None:
                    continue
                
                match = re.search(r"(.+?)\s+\((\d+\.\d+(?:\.\d+)?)\)\s+\(([A-Fa-f0-9-]+)\)", line)
                if match:
                    name = match.group(1).strip()
                    os_version = match.group(2)
                    udid = match.group(3)
                    
                    if "Simulator" in name:
                        continue
                    
                    if "MacBook" in name or "iMac" in name or "Mac" in name:
                        continue
                    
                    devices.append(DiscoveredDevice(
                        udid=udid,
                        platform="ios",
                        name=name,
                        os_version=os_version,
                        status=current_section,
                        appium_server_url=self.appium_base_url
                    ))
        
        except FileNotFoundError:
            pass
        except subprocess.TimeoutExpired:
            pass
        except Exception:
            pass
        
        return devices
    
    # ========== 辅助方法 ==========
    
    def check_appium_running(self, port: int = 4723) -> bool:
        import socket
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(2)
            result = sock.connect_ex(('localhost', port))
            sock.close()
            return result == 0
        except Exception:
            return False
    
    def find_available_appium_ports(self, start_port: int = 4723, count: int = 10) -> List[int]:
        available = []
        for port in range(start_port, start_port + count):
            if self.check_appium_running(port):
                available.append(port)
        return available
    
    def _ensure_adb_healthy(self):
        """后端不直接管理 adb daemon，保留空实现兼容旧调用。"""
        return
    
    def _restart_adb(self):
        """后端不直接管理 adb daemon，保留空实现兼容旧调用。"""
        return
