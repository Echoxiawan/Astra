from typing import Optional, Dict, Any, Tuple, List
from appium import webdriver
from appium.webdriver.client_config import AppiumClientConfig
from appium.options.android import UiAutomator2Options
from appium.options.ios import XCUITestOptions
from appium.webdriver.common.appiumby import AppiumBy
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import (
    NoSuchElementException,
    StaleElementReferenceException,
    TimeoutException,
)
import time
import re
import contextlib
import xml.etree.ElementTree as ET
from app.core.web.dom_snapshot import APPIUM_DOM_SNAPSHOT_JS, is_web_snapshot_xml
from app.utils.ios_wda_capabilities import (
    ios_device_agent_url,
    ios_wda_capabilities,
    ios_wda_derived_data_path,
    ios_wda_local_port,
)

from app.core.logger import get_logger
from app.config import settings

logger = get_logger()


class IOSSessionCreateTimeoutError(RuntimeError):
    """创建 iOS Appium 会话时等待服务端响应超时。"""


@contextlib.contextmanager
def _xcodebuild_lock(appium_url: str, timeout: int = 420):
    """
    基于 Redis 的分布式锁，限制同一 Appium 服务器同时只跑一个 xcodebuild。

    多台设备并发触发 WDA 重建时，xcodebuild 会同时占用大量内存（每个约 200MB+），
    极易触发 macOS jetsam OOM kill 掉 Appium 进程。
    通过此锁让 xcodebuild 串行执行，避免内存暴涨。

    lock_key 按 Appium 服务器 URL 区分，不同服务器之间互不影响。

    正确释放保证：
    - 无论 yield 块抛出任何异常，finally 都会执行 delete
    - Redis 不可用时降级为无锁模式，不影响正常流程
    - acquired/r 在 finally 前一定有初始值，不会 NameError
    """
    import redis as _redis
    import hashlib as _hashlib

    url_hash = _hashlib.md5(appium_url.encode()).hexdigest()[:12]
    lock_key = f"xcodebuild_lock:{url_hash}"
    lock_ttl = timeout + 60  # 防止进程崩溃后锁永久占用

    # 先初始化，保证 finally 里一定能访问
    r = None
    acquired = False

    try:
        r = _redis.Redis.from_url(settings.REDIS_URL, socket_connect_timeout=3)
        waited = 0
        wait_interval = 5
        while waited < timeout:
            if r.set(lock_key, "1", nx=True, ex=lock_ttl):
                acquired = True
                break
            if waited == 0:
                logger.info(f"[xcodebuild锁] 等待其他设备 xcodebuild 完成（server={appium_url}）...")
            time.sleep(wait_interval)
            waited += wait_interval
        if not acquired:
            logger.warning(f"[xcodebuild锁] 等待超时（{timeout}s），强制继续执行（server={appium_url}）")
    except Exception as e:
        # Redis 连接/操作失败：降级为无锁模式，不阻塞正常执行流程
        logger.warning(f"[xcodebuild锁] Redis 不可用，跳过锁保护: {e}")
        r = None
        acquired = False

    try:
        yield
    finally:
        # 无论 yield 块成功还是抛异常，都尝试释放锁
        if acquired and r is not None:
            try:
                r.delete(lock_key)
                logger.debug(f"[xcodebuild锁] 已释放（server={appium_url}）")
            except Exception as e:
                logger.warning(f"[xcodebuild锁] 释放失败（TTL 到期后会自动释放）: {e}")


class AppDriver:
    # 原生上下文名称
    NATIVE_CONTEXT = "NATIVE_APP"
    # 类级默认上下文状态，兼容单测通过 AppDriver.__new__(AppDriver) 绕过 __init__ 的场景
    current_context_type: str = "native"
    current_webview_name: Optional[str] = None
    current_webview_url: Optional[str] = None
    current_frame_selector: Optional[str] = None
    
    def __init__(self, device: Dict[str, Any], app_info: Dict[str, Any], device_logger=None):
        self.device = device
        self.app_info = app_info
        self.driver: Optional[webdriver.Remote] = None
        self.screen_size: Optional[Tuple[int, int]] = None
        # 优先使用调用方传入的 device logger（带 [设备名] 前缀），否则退回模块级 logger
        self.logger = device_logger if device_logger is not None else logger
        self._last_android_overlay_check = 0.0
        # App+H5 混合上下文状态（默认保持 NATIVE_APP，按需惰性切换，避免高频 contexts 探测开销）
        self.current_context_type: str = "native"
        self.current_webview_name: Optional[str] = None
        self.current_webview_url: Optional[str] = None
        self.current_frame_selector: Optional[str] = None
    
    # Android UIAutomator2 签名冲突关键词
    _SIGNATURE_CONFLICT_KEYWORDS = (
        "INSTALL_FAILED_UPDATE_INCOMPATIBLE",
        "signatures do not match",
    )

    # UiAutomator2 创建会话时的瞬时/竞态错误：instrumentation 进程刚拉起、
    # UiAutomation 服务尚未与系统连上就开始 resetForNewSession，导致
    # "UiAutomation not connected"。清理 server 残留后重试通常即可恢复。
    _UIA2_TRANSIENT_SESSION_KEYWORDS = (
        "UiAutomation not connected",
        "UiAutomatorBridge",
        "throwIfNotConnectedLocked",
    )

    # UiAutomator2 instrumentation 进程崩溃/被系统回收后，Appium 代理层常见错误关键词。
    _UIA2_PROCESS_DEAD_KEYWORDS = (
        "instrumentation process is not running",
        "cannot be proxied to uiautomator2 server",
        "uiautomator2 server cannot proxy",
        "socket hang up",
        "connection refused",
        "ECONNREFUSED",
    )

    # iOS WDA 签名冲突关键词
    _WDA_SIGNATURE_KEYWORDS = (
        "MismatchedApplicationIdentifierEntitlement",
        "Failed to install WDARunner",
        "ApplicationVerificationFailed",
        "A valid provisioning profile",
        "failed to install",
        "signature",
        "provisioning profile",
        "codesign",
        "CodeSign",
    )

    # iOS WDA 可通过清理/重建恢复的启动类错误。
    # 这些错误不一定是签名冲突，尤其是 /status 超时，不能误导日志和判断。
    _WDA_RECOVERABLE_KEYWORDS = (
        "Unable to launch WebDriverAgent",
        "Unable to start WebDriverAgent",
        "retrieve the /status response",
        "xcodebuild failed with code 65",
        "xcodebuild failed",
        "WDA cannot be started",
        "XCTestOutputBarrier",
        "Connection was refused",
        "socket hang up",
        "read timed out",
        "timed out",
    )

    _APPIUM_SESSION_CREATE_TIMEOUT = 360

    def _is_signature_conflict(self, error: Exception) -> bool:
        """判断异常是否为 UIAutomator2 签名冲突"""
        msg = str(error)
        return any(k in msg for k in self._SIGNATURE_CONFLICT_KEYWORDS)

    def _is_uiautomator2_process_dead(self, error: Exception) -> bool:
        """判断异常是否为 Android UiAutomator2 instrumentation 已崩溃或失联。"""
        if self.device.get("platform", "android").lower() != "android":
            return False
        msg = str(error).lower()
        return any(k.lower() in msg for k in self._UIA2_PROCESS_DEAD_KEYWORDS)

    def _is_uiautomator2_transient_error(self, error: Exception) -> bool:
        """判断异常是否为 UiAutomator2 创建会话时的瞬时/竞态错误（如 UiAutomation not connected）。

        这类错误并非签名冲突，通常是 instrumentation 进程刚启动、UiAutomation
        服务尚未与系统连接就开始处理 newSession 请求所致，清理后重试即可恢复。
        """
        if self.device.get("platform", "android").lower() != "android":
            return False
        msg = str(error).lower()
        return any(k.lower() in msg for k in self._UIA2_TRANSIENT_SESSION_KEYWORDS)

    # UiAutomation 未连接类瞬时错误的重试次数与递增退避间隔（秒）。
    # 慢设备/被系统回收 instrumentation 时，单次重试可能不够，递增等待给连接留时间。
    _UIA2_TRANSIENT_RETRY_BACKOFFS = (3, 5, 8)

    def _create_session_with_transient_retry(self, appium_url: str, options, platform: str, purpose: str):
        """创建 Android 会话，遇到 UiAutomation 未连接等瞬时错误时清理并多次退避重试。

        每次重试前先清理 UIA2 server 残留，再按递增退避等待，给 instrumentation
        的 UiAutomation 服务留出连接时间。所有重试耗尽后抛出最后一次异常。
        """
        import time

        attempts = len(self._UIA2_TRANSIENT_RETRY_BACKOFFS)
        for index, backoff in enumerate(self._UIA2_TRANSIENT_RETRY_BACKOFFS, start=1):
            self.logger.warning(
                f"⚠️ 检测到 UiAutomation 未连接（瞬时错误），清理 UIA2 残留后重试 "
                f"({index}/{attempts})，等待 {backoff}s..."
            )
            self._cleanup_uiautomator2()
            time.sleep(backoff)
            try:
                return self._create_remote_session(appium_url, options, platform, f"{purpose}重试{index}")
            except Exception as retry_error:
                if self._is_uiautomator2_transient_error(retry_error) and index < attempts:
                    continue
                raise

    def _apply_android_uiautomator2_stability_caps(self, options: UiAutomator2Options) -> None:
        """设置 Android UiAutomator2 稳定性参数，降低截图/XML 阶段代理失联概率。"""
        options.set_capability("appium:newCommandTimeout", 600)
        # 慢速设备安装 settings_apk / UIA2 server 可能超过默认 60s，扩大等待窗口。
        options.set_capability("appium:androidInstallTimeout", 300000)
        options.set_capability("appium:uiautomator2ServerInstallTimeout", 300000)
        options.set_capability("appium:uiautomator2ServerLaunchTimeout", 300000)
        # 部分截图/XML 命令在低端机或系统弹窗期间会超过默认代理读超时。
        options.set_capability("appium:uiautomator2ServerReadTimeout", 300000)
        # 部分小米/Redmi等设备限制 WRITE_SECURE_SETTINGS，忽略该错误继续启动。
        options.set_capability("appium:ignoreHiddenApiPolicyError", True)
        # 自定义键盘、PopupWindow 等组件可能位于独立 Android 窗口。默认仅导出
        # 主窗口会导致截图可见、页面树却缺少真实控件，必须启用多窗口快照。
        options.set_capability("appium:settings[enableMultiWindows]", True)
        # 减少系统动画导致的页面稳定等待和截图波动。
        options.set_capability("appium:disableWindowAnimation", True)
        # App+H5 Hybrid WebView 稳定性配置：保证截图始终是整机真实视觉截图并隔离旧 ChromeDriver 会话
        options.set_capability("appium:ensureWebviewsHavePages", True)
        options.set_capability("appium:nativeWebScreenshot", True)
        options.set_capability("appium:recreateChromeDriverSessions", True)
        if getattr(settings, "ANDROID_CHROMEDRIVER_AUTODOWNLOAD", False):
            options.set_capability("appium:chromedriverAutodownload", True)
        if getattr(settings, "ANDROID_CHROMEDRIVER_DIR", ""):
            options.set_capability(
                "appium:chromedriverExecutableDir", settings.ANDROID_CHROMEDRIVER_DIR
            )
        if getattr(settings, "ANDROID_CHROMEDRIVER_MAPPING_FILE", ""):
            options.set_capability(
                "appium:chromedriverChromeMappingFile",
                settings.ANDROID_CHROMEDRIVER_MAPPING_FILE,
            )

    def _ios_wda_local_port(self) -> int:
        """按设备稳定分配 WDA 本地端口，避免多台 iOS 并发抢 8100。"""
        return ios_wda_local_port(
            self.device.get("id"), self.device.get("udid"), self.device.get("name")
        )

    def _ios_wda_derived_data_path(self) -> str:
        """按设备隔离 WDA DerivedData，避免多设备并发 xcodebuild 互相污染。"""
        return ios_wda_derived_data_path(
            self.device.get("udid"), self.device.get("name")
        )

    def _apply_ios_wda_caps(self, options: XCUITestOptions, *, use_prebuilt_wda: bool) -> None:
        """统一设置 iOS WDA 相关能力，保证空白会话和正式会话行为一致。"""
        capabilities = ios_wda_capabilities(
            device_id=self.device.get("id"),
            udid=self.device.get("udid"),
            device_name=self.device.get("name"),
            use_prebuilt_wda=use_prebuilt_wda,
        )
        for name, value in capabilities.items():
            options.set_capability(name, value)

        # Xcode 签名配置按设备所属 Appium/Mac 宿主机注入。
        xcode_config = self.device.get("ios_xcode_config") or {}
        org_id = str(xcode_config.get("org_id") or "").strip()
        signing_id = str(xcode_config.get("signing_id") or "Apple Development").strip()
        if org_id:
            options.set_capability("appium:xcodeOrgId", org_id)
            options.set_capability("appium:xcodeSigningId", signing_id)

        self.logger.debug(
            f"[WDA] capability: usePrebuiltWDA={use_prebuilt_wda}, "
            f"wdaLocalPort={capabilities['appium:wdaLocalPort']}, "
            f"derivedDataPath={capabilities['appium:derivedDataPath']}"
        )

    def _get_capability(self, options, name: str, default=None):
        """读取 Appium capability，兼容 appium: 前缀和裸字段。"""
        try:
            caps = options.to_capabilities()
        except Exception:
            return default
        return caps.get(f"appium:{name}", caps.get(name, default))

    def _create_remote_session(self, appium_url: str, options, platform: str, purpose: str):
        """创建 Appium 会话，并为 newSession 请求设置本地读超时。"""
        client_config = AppiumClientConfig(
            remote_server_addr=appium_url,
            timeout=self._APPIUM_SESSION_CREATE_TIMEOUT,
        )

        if platform == "ios":
            self.logger.info(
                f"🚀 [WDA] 正在创建{purpose}会话("
                f"usePrebuiltWDA={self._get_capability(options, 'usePrebuiltWDA')}, "
                f"wdaLocalPort={self._get_capability(options, 'wdaLocalPort')}, "
                f"timeout={self._APPIUM_SESSION_CREATE_TIMEOUT}s)..."
            )
        else:
            self.logger.info(f"🚀 [UIA2] 正在创建 Android {purpose}会话...")

        try:
            if platform == "ios" and self._get_capability(options, "usePrebuiltWDA") is False:
                # usePrebuiltWDA=False 时 Appium 会触发 xcodebuild 重新编译 WDA
                # xcodebuild 内存消耗巨大（~200MB/次），多设备并发会触发 macOS OOM kill Appium
                # 用 Redis 分布式锁串行化同一 Appium 服务器上的 xcodebuild，避免内存暴涨
                # 锁在 webdriver.Remote 返回（session 建立完成）或抛异常时自动释放
                with _xcodebuild_lock(appium_url, timeout=self._APPIUM_SESSION_CREATE_TIMEOUT):
                    return webdriver.Remote(
                        command_executor=appium_url,
                        options=options,
                        client_config=client_config,
                    )
            else:
                return webdriver.Remote(
                    command_executor=appium_url,
                    options=options,
                    client_config=client_config,
                )
        except Exception as e:
            if platform == "ios" and "read timed out" in str(e).lower():
                raise IOSSessionCreateTimeoutError(
                    f"Appium 创建 iOS {purpose}会话超过 {self._APPIUM_SESSION_CREATE_TIMEOUT}s，"
                    "已主动中断等待，请检查 Appium/Xcode/WDA 日志"
                ) from e
            raise

    def _is_wda_recoverable_error(self, error: Exception) -> bool:
        """判断异常是否可通过清理 WDA 并重新构建恢复。"""
        if self.device.get("platform", "android").lower() != "ios":
            return False

        # 会话超时会被转换为中文错误，不能继续依赖底层 urllib3 的英文文案。
        # 沿异常链识别明确类型，既保留面向用户的中文错误，也确保 WDA 自愈分支
        # 不受第三方库错误文本变化影响。
        current: Optional[BaseException] = error
        visited = set()
        messages = []
        while current is not None and id(current) not in visited:
            visited.add(id(current))
            if isinstance(current, IOSSessionCreateTimeoutError):
                return True
            messages.append(str(current).lower())
            current = current.__cause__ or current.__context__

        msg = "\n".join(messages)
        keywords_lower = [k.lower() for k in self._WDA_RECOVERABLE_KEYWORDS]
        return self._is_wda_signature_conflict(error) or any(k in msg for k in keywords_lower)

    def _is_wda_signature_conflict(self, error: Exception) -> bool:
        """判断异常是否为 WDA 签名冲突"""
        msg = str(error).lower()
        keywords_lower = [k.lower() for k in self._WDA_SIGNATURE_KEYWORDS]
        return any(k in msg for k in keywords_lower)

    def _cleanup_wda(self):
        """清理 iOS 设备上的 WDA（WebDriverAgent）残留，解决签名冲突。

        使用官方默认 bundle_id，通过 device_agent /ios/uninstall 在 Mac 本地卸载，
        Appium 随后会自动重新编译安装新签名的 WDA。
        """
        import requests as _requests

        udid = self.device.get("udid")
        if not udid:
            return

        # Appium XCUITest Driver 官方默认 WDA bundle_id
        wda_bundle_ids = {
            "com.facebook.WebDriverAgentRunner.xctrunner",
            "com.facebook.WebDriverAgentRunner",
        }

        self.logger.info(f"🔧 [WDA] 开始卸载旧 WDA（设备: {udid}）")
        agent_url = self._get_agent_base_url()
        session = _requests.Session()
        session.trust_env = False

        try:
            resp = session.get(
                f"{agent_url}/ios/find-wda",
                params={"udid": udid},
                timeout=25,
            )
            if resp.status_code == 200:
                found_bundle_ids = resp.json().get("bundle_ids") or []
                for bundle_id in found_bundle_ids:
                    if bundle_id:
                        wda_bundle_ids.add(bundle_id)
                if found_bundle_ids:
                    self.logger.info(f"[WDA] 发现设备现有 WDA bundle: {found_bundle_ids}")
        except Exception as e:
            self.logger.debug(f"[WDA] 查询已安装 WDA 失败（继续清理默认 bundle）: {e}")

        cleaned = 0
        for bundle_id in sorted(wda_bundle_ids):
            try:
                self.logger.debug(f"[WDA] 正在卸载: {bundle_id}")
                resp = session.post(
                    f"{agent_url}/ios/uninstall",
                    json={"udid": udid, "bundle_id": bundle_id},
                    timeout=35
                )
                if resp.status_code == 200:
                    result = resp.json()
                    if result.get("success"):
                        self.logger.info(f"✓ [WDA] 已卸载: {bundle_id}")
                        cleaned += 1
                    else:
                        self.logger.debug(f"[WDA] {bundle_id} 未安装或已清理")
                else:
                    self.logger.warning(f"[WDA] device_agent 返回 {resp.status_code}，忽略: {bundle_id}")
            except Exception as e:
                self.logger.debug(f"[WDA] 卸载请求失败（忽略）: {bundle_id} - {e}")

        self.logger.info(f"🔧 [WDA] 卸载完成，共清理 {cleaned} 个 WDA bundle")

    def _find_installed_wda_bundle_ids(self) -> List[str]:
        """查询设备上已安装的 WDA bundle，查询失败时返回空列表。"""
        import requests as _requests

        udid = self.device.get("udid")
        if not udid:
            return []

        try:
            session = _requests.Session()
            session.trust_env = False
            resp = session.get(
                f"{self._get_agent_base_url()}/ios/find-wda",
                params={"udid": udid},
                timeout=25,
            )
            if resp.status_code != 200:
                self.logger.debug(f"[WDA] 查询已安装 WDA 返回 {resp.status_code}")
                return []
            bundle_ids = resp.json().get("bundle_ids") or []
            return [bundle_id for bundle_id in bundle_ids if bundle_id]
        except Exception as e:
            self.logger.debug(f"[WDA] 查询已安装 WDA 失败: {e}")
            return []

    def _should_use_prebuilt_wda(self) -> bool:
        """只有设备上存在 WDA 时才优先复用，避免空等 usePrebuiltWDA 超时。"""
        bundle_ids = self._find_installed_wda_bundle_ids()
        if bundle_ids:
            self.logger.info(f"[WDA] 检测到可复用 WDA: {bundle_ids}")
            return True

        self.logger.info("[WDA] 设备上未发现可复用 WDA，直接走 xcodebuild 构建安装")
        return False

    def _kill_wda_local_port(self) -> None:
        """通知 device_agent 杀掉宿主机上占用 WDA 本地端口的进程。

        socket hang up 后 xcodebuild/iproxy 的残留进程可能继续占用端口，
        导致下次 xcodebuild 成功但 Appium 连不上 WDA。
        """
        import requests as _requests

        port = self._ios_wda_local_port()
        agent_url = self._get_agent_base_url()
        try:
            resp = _requests.post(
                f"{agent_url}/ios/kill-port",
                json={"port": port},
                timeout=10,
            )
            if resp.status_code == 200 and resp.json().get("success"):
                self.logger.info(f"🔧 [WDA] 已释放宿主机端口 {port}")
            else:
                self.logger.debug(f"[WDA] 端口 {port} 无占用进程或 device_agent 不支持 kill-port，忽略")
        except Exception as e:
            self.logger.debug(f"[WDA] kill-port 请求失败（忽略）: {e}")

    def _rebuild_wda_and_start_session(self, appium_url: str, options: XCUITestOptions, error: Exception):
        """清理 WDA 后关闭预构建模式，重新建立 iOS 会话。"""
        if self._is_wda_signature_conflict(error):
            self.logger.warning(f"⚠️ [WDA] 检测到签名/安装冲突，错误类型: {type(error).__name__}")
        else:
            self.logger.warning(f"⚠️ [WDA] 检测到启动/构建异常，错误类型: {type(error).__name__}")
        self.logger.warning(f"⚠️ [WDA] 原始错误（前300字符）: {str(error)[:300]}")

        self._unlock_keychain()

        is_signature_conflict = self._is_wda_signature_conflict(error)
        if is_signature_conflict:
            # 签名冲突：必须卸载旧 WDA 才能重装（否则 xcodebuild 还是会失败）
            self.logger.info("🔧 [WDA] 签名冲突，卸载旧 WDA → 释放端口 → 重新 xcodebuild")
            self._cleanup_wda()
        else:
            # socket hang up / 启动超时等：WDA 安装本身没问题，只需 kill 端口重试
            # 不卸载 WDA，避免重装触发 iOS 设备弹出"输入密码允许 XCTest 运行"弹窗
            self.logger.info("🔧 [WDA] 启动异常（非签名冲突），仅释放端口后重试，保留已安装 WDA")
            self._kill_wda_local_port()

        time.sleep(3)
        self._apply_ios_wda_caps(options, use_prebuilt_wda=False)
        self.logger.info("⏳ [WDA] 正在等待 Appium xcodebuild 完成（首次可能需要 2-5 分钟）...")
        driver = self._create_remote_session(appium_url, options, "ios", "WDA重建")
        self.logger.info("✅ [WDA] 重新安装成功，会话已建立")
        return driver

    def _unlock_keychain(self):
        """
        通过 device_agent HTTP 接口解锁目标 Mac Keychain。

        Keychain 密码按设备所属 Appium/Mac 宿主机配置解析，
        未配置时由 device-agent 的本地环境变量兜底。
        """
        agent_url = self._get_agent_base_url()
        xcode_config = self.device.get("ios_xcode_config") or {}
        password = str(xcode_config.get("keychain_password") or "").strip()

        import requests as _requests
        try:
            resp = _requests.post(
                f"{agent_url}/ios/unlock-keychain",
                json={"password": password} if password else {},
                timeout=20
            )
            if resp.status_code == 200:
                result = resp.json()
                if result.get("success"):
                    self.logger.info("🔑 [Keychain] device_agent 已解锁 Keychain，codesign 授权完成")
                else:
                    self.logger.warning(f"⚠️ [Keychain] device_agent 解锁失败: {result.get('message')}")
            else:
                self.logger.warning(f"⚠️ [Keychain] device_agent 返回 {resp.status_code}，跳过解锁")
        except Exception as e:
            self.logger.warning(f"⚠️ [Keychain] 调用 device_agent 解锁接口失败（忽略）: {e}")

    def start_blank_session(self):
        """
        启动空白 Appium 会话（不启动任何 APP）
        
        用于执行安装/卸载等操作，不需要打开 APP
        """
        platform = self.device.get("platform", "android").lower()
        
        if platform == "android":
            self._cleanup_uiautomator2()
        
        if platform == "ios":
            # 后台进程自动解锁 Keychain（解决 errSecInternalComponent）
            self._unlock_keychain()
            # 清理上次失败遗留的 WDA 端口监听进程，防止新会话建立时 socket hang up
            self._kill_wda_local_port()
            options = XCUITestOptions()
            options.platform_name = "iOS"
            options.device_name = self.device.get("name", "iPhone")
            options.udid = self.device.get("udid")
            options.automation_name = "XCUITest"
            options.no_reset = True
            options.set_capability("appium:autoLaunch", False)
            self._apply_ios_wda_caps(options, use_prebuilt_wda=self._should_use_prebuilt_wda())
        else:
            options = UiAutomator2Options()
            options.platform_name = "Android"
            options.device_name = self.device.get("name", "Android Device")
            options.udid = self.device.get("udid")
            options.automation_name = "UiAutomator2"
            options.no_reset = True
            options.set_capability("appium:autoLaunch", False)
            self._apply_android_uiautomator2_stability_caps(options)

        appium_url = self.device.get("appium_server_url", "http://localhost:4723")

        try:
            self.driver = self._create_remote_session(appium_url, options, platform, "空白")
        except Exception as e:
            if platform == "android" and self._is_signature_conflict(e):
                self.logger.warning("⚠️ 检测到 UIAutomator2 签名冲突，强制清理后重试...")
                self._cleanup_uiautomator2()
                import time; time.sleep(1)
                self.driver = self._create_remote_session(appium_url, options, platform, "空白重试")
            elif platform == "android" and self._is_uiautomator2_transient_error(e):
                self.driver = self._create_session_with_transient_retry(appium_url, options, platform, "空白")
            elif platform == "ios" and self._is_wda_recoverable_error(e):
                # usePrebuiltWDA=False 时同样需要重建，socket hang up 等启动类错误不能跳过
                self.driver = self._rebuild_wda_and_start_session(appium_url, options, e)
            else:
                raise
        
        size = self.driver.get_window_size()
        self.screen_size = (size["width"], size["height"])

        self.logger.info(f"空白 Appium 会话已启动 ({platform})")
        return self.driver

    
    def start_session(self):
        platform = self.device.get("platform", "android").lower()
        
        # Android 设备预清理：避免 UIAutomator2 签名冲突
        if platform == "android":
            self._cleanup_uiautomator2()
        
        if platform == "ios":
            # 后台进程自动解锁 Keychain（解决 errSecInternalComponent）
            self._unlock_keychain()
            # 清理上次失败遗留的 WDA 端口监听进程，防止新会话建立时 socket hang up
            self._kill_wda_local_port()
            options = XCUITestOptions()
            options.platform_name = "iOS"
            options.device_name = self.device.get("name", "iPhone")
            options.udid = self.device.get("udid")
            options.automation_name = "XCUITest"
            options.set_capability("appium:autoLaunch", False)
            if self.app_info.get("install_path"):
                options.app = self.app_info["install_path"]
            options.no_reset = True
            options.set_capability("appium:autoWebview", False)
            options.set_capability("appium:includeSafariInWebviews", True)
            options.set_capability(
                "appium:webviewConnectTimeout",
                int(getattr(settings, "IOS_WEBVIEW_CONNECT_TIMEOUT", 10000) or 10000),
            )
            self._apply_ios_wda_caps(options, use_prebuilt_wda=self._should_use_prebuilt_wda())
        else:
            options = UiAutomator2Options()
            options.platform_name = "Android"
            options.device_name = self.device.get("name", "Android Device")
            options.udid = self.device.get("udid")
            options.automation_name = "UiAutomator2"
            if self.app_info.get("bundle_id"):
                options.app_package = self.app_info["bundle_id"].split("/")[0] if "/" in self.app_info["bundle_id"] else self.app_info["bundle_id"]
                if "/" in self.app_info.get("bundle_id", ""):
                    options.app_activity = self.app_info["bundle_id"].split("/")[1]
            if self.app_info.get("install_path"):
                options.app = self.app_info["install_path"]
            options.no_reset = True
            options.set_capability("appium:autoLaunch", False)
            self._apply_android_uiautomator2_stability_caps(options)
            # 自动授予 Android 运行时权限（定位/相机/通知等），省去手动处理权限弹窗
            options.set_capability("appium:autoGrantPermissions", True)
        
        appium_url = self.device.get("appium_server_url", "http://localhost:4723")
        
        try:
            self.driver = self._create_remote_session(appium_url, options, platform, "测试")
        except Exception as e:
            if platform == "android" and self._is_signature_conflict(e):
                self.logger.warning("⚠️ 检测到 UIAutomator2 签名冲突，强制清理后重试...")
                self._cleanup_uiautomator2()
                import time; time.sleep(1)
                self.driver = self._create_remote_session(appium_url, options, platform, "测试重试")
            elif platform == "android" and self._is_uiautomator2_transient_error(e):
                self.driver = self._create_session_with_transient_retry(appium_url, options, platform, "测试")
            elif platform == "ios" and self._is_wda_recoverable_error(e):
                # usePrebuiltWDA=False 时同样需要重建，socket hang up 等启动类错误不能跳过
                self.driver = self._rebuild_wda_and_start_session(appium_url, options, e)
            else:
                raise
        
        size = self.driver.get_window_size()
        self.screen_size = (size["width"], size["height"])

        # iOS: 使用 app_start 启动 app，启动参数按应用配置传入，默认不注入任何业务参数。
        if platform == "ios" and self.app_info.get("bundle_id"):
            self._start_ios_app(
                self.app_info["bundle_id"],
                args=self.app_info.get("launch_arguments") or [],
            )
        elif platform == "android":
            # Android 设备：执行防内存回收配置，防止 vivo 等品牌 NRMS 机制
            # 在测试期间回收 UIAutomator2 Server 内存导致 instrumentation 失联
            self._configure_android_keep_alive()
            if self.app_info.get("bundle_id"):
                self._start_android_app(self.app_info["bundle_id"])
                # 启动后部分 Android 版本/厂商仍会异步显示运行时权限页，
                # autoGrantPermissions 失败时由统一 XML 入口兜底处理。
                self.dismiss_android_permission_dialogs(max_wait=4.0)
        
        return self.driver

    def _configure_android_keep_alive(self):
        """配置 Android 设备防止系统内存管理器在测试期间回收 UIAutomator2 进程。
        
        针对 vivo 等品牌的 NRMS（Native Resource Memory System）：
        当设备空闲时会激进回收后台进程内存，导致 UIAutomator2 Server 失联。
        通过 ADB 指令提前锁定设备唤醒状态来规避此问题。
        """
        import requests as _requests

        udid = self.device.get("udid")
        if not udid:
            return

        commands = [
            # 保持插电时屏幕常亮（AC/USB/无线充电均常亮），防止系统进入深度省电模式
            "settings put global stay_on_while_plugged_in 3",
            # 关闭 adaptive battery 省电限制（Android 9+）
            "settings put global app_standby_enabled 0",
            # 禁用 ADB 安装时的包验证器弹窗（Android 8+）
            # 解决 vivo/OPPO 等品牌出现 USB安装提示常需手动点击继续安装的问题
            "settings put global verifier_verify_adb_installs 0",
            # 关闭 Google Play 包验证（也会触发安装弹窗）
            "settings put global package_verifier_enable 0",
        ]

        agent_url = self._get_agent_base_url()
        session = _requests.Session()
        session.trust_env = False

        for cmd in commands:
            try:
                resp = session.post(
                    f"{agent_url}/adb/shell",
                    json={"udid": udid, "command": cmd},
                    timeout=8
                )
                if resp.status_code == 200 and resp.json().get("success"):
                    self.logger.debug(f"✓ ADB 防回收配置: {cmd}")
                else:
                    self.logger.debug(f"ADB 防回收配置跳过: {cmd}")
            except Exception as e:
                self.logger.debug(f"ADB 防回收配置失败（忽略）: {e}")

    def _dismiss_usb_install_dialog(
        self,
        udid: str,
        agent_url: str,
        max_wait: int = 120,
        poll_interval: float = 1.5,
    ):
        """监控并自动点击 Android USB 安装确认弹窗中的“继续安装”按鈕。

        部分 vivo/OPPO/荣耀手机即使已禁用验证器仍会弹出 USB安装提示弹窗。
        本方法在安装期间在后台线程轮询 UI 层，检测到弹窗后自动点击“继续安装”。

        Args:
            udid:          设备序列号
            agent_url:     device_agent 地址
            max_wait:      最长监控时间（秒）
            poll_interval: 轮询间隔（秒）
        
        Returns:
            (stop_event, thread): 返回停止事件和线程对象，以便调用方能主动结束监控
        """
        import threading
        import requests as _requests
        import time

        # 弹窗匹配关键词（多品牌 / 多语言）
        DIALOG_KEYWORDS = [
            "USB安装",
            "usb install",
            "com.android.packageinstaller",
            "com.miui.packageinstaller",
        ]
        # “继续安装”按鈕的多种匹配方式
        CONFIRM_TEXTS = ["继续安装", "continue", "install", "安装"]
        
        stop_event = threading.Event()

        def _monitor():
            session = _requests.Session()
            session.trust_env = False
            deadline = time.time() + max_wait

            while not stop_event.is_set() and time.time() < deadline:
                try:
                    # 通过 adb shell dumpsys window 快速判断前台包名
                    resp = session.post(
                        f"{agent_url}/adb/shell",
                        json={"udid": udid, "command": "dumpsys window | grep mCurrentFocus"},
                        timeout=6,
                    )
                    if resp.status_code != 200:
                        continue
                    focus_info = resp.json().get("output", "").lower()

                    # 判断是否出现安装弹窗
                    if any(kw.lower() in focus_info for kw in DIALOG_KEYWORDS):
                        self.logger.warning(f"📦 检测到 USB安装确认弹窗，尝试自动点击“继续安装”")
                        # 发送 Enter 键，大部分弹窗默认焦点在确认按鈕
                        session.post(
                            f"{agent_url}/adb/shell",
                            json={"udid": udid, "command": "input keyevent 66"},
                            timeout=5,
                        )
                        self.logger.info("✅ 已发送 Enter 键尝试自动确认安装")
                        stop_event.wait(1)  # 操作后稍等

                except Exception as ex:
                    self.logger.debug(f"USB安装弹窗监控异常（忽略）: {ex}")
                
                # 替代 time.sleep，让 stop_event.set() 能立即打断等待
                stop_event.wait(poll_interval)

        t = threading.Thread(target=_monitor, daemon=True, name=f"usb-install-monitor-{udid[-6:]}")
        t.start()
        self.logger.debug(f"📦 USB安装弹窗监控线程已启动（最长 {max_wait}s）")
        return stop_event, t


    def _start_ios_app(self, bundle_id: str, args: list = None, environment: dict = None):
        """启动 iOS app，支持传递启动参数"""
        args = args or []
        environment = environment or {}
        try:
            # 使用 mobile: launchApp 命令启动 app（XCUITest 驱动）
            self.driver.execute_script("mobile: launchApp", {
                "bundleId": bundle_id,
                "arguments": args,
                "environment": environment
            })
            self.logger.info(f"iOS app 已启动: {bundle_id}, args: {args}")
        except Exception as e:
            self.logger.warning(f"使用 mobile: launchApp 失败，尝试 activate_app: {e}")
            # 回退到 activate_app（不支持参数）
            self.driver.activate_app(bundle_id)

    def _start_android_app(self, bundle_id: str) -> None:
        """通过 device_agent 启动 Android 应用，避免依赖部分 ROM 不提供的 monkey。"""
        package_name, activity = self._split_android_bundle(bundle_id)
        if not package_name:
            raise RuntimeError("Android 启动失败：bundle_id 为空")

        try:
            component = f"{package_name}/{activity}" if activity else self._resolve_android_launcher_component(package_name)
            if component:
                self.logger.info(f"🚀 [Android] 通过 device_agent 启动 Activity: {component}")
                output = self.adb_shell(f"am start -W -n {component}", timeout=20)
            else:
                self.logger.warning(
                    f"未解析到 {package_name} 的 launcher Activity，使用标准 MAIN/LAUNCHER Intent"
                )
                output = self.adb_shell(
                    "am start -W -a android.intent.action.MAIN "
                    f"-c android.intent.category.LAUNCHER {package_name}",
                    timeout=20,
                )
        except Exception as e:
            raise RuntimeError(
                f"Android 应用启动失败，请检查包名/Activity/安装状态: {bundle_id}，错误: {e}"
            ) from e

        lowered_output = (output or "").lower()
        failure_markers = (
            "no activities found",
            "unable to resolve",
            "error: activity class",
            "error type 3",
            "exception occurred while executing",
        )
        if any(marker in lowered_output for marker in failure_markers):
            raise RuntimeError(
                f"Android 应用启动失败，未找到可启动 Activity: {bundle_id}，输出: {output[:300]}"
            )
        self.logger.info(f"✅ Android app 已启动: {bundle_id}")

    def _resolve_android_launcher_component(self, package_name: str) -> str:
        """解析 Android 包的 launcher 组件，兼容 resolve-activity 附带诊断行的输出。"""
        import re

        commands = (
            "cmd package resolve-activity --brief -a android.intent.action.MAIN "
            f"-c android.intent.category.LAUNCHER {package_name}",
            f"cmd package resolve-activity --brief {package_name}",
        )
        component_pattern = re.compile(
            rf"(?m)^({re.escape(package_name)}/[A-Za-z0-9_.$]+)\s*$"
        )
        for command in commands:
            try:
                output = self.adb_shell(command, timeout=10)
            except Exception as e:
                self.logger.debug(f"launcher Activity 解析命令失败（尝试下一种）: {e}")
                continue
            match = component_pattern.search(output or "")
            if match:
                return match.group(1)
        return ""

    def _split_android_bundle(self, bundle_id: str) -> Tuple[str, str]:
        """解析 Android bundle_id，支持 package 或 package/activity。"""
        if not bundle_id:
            return "", ""
        if "/" not in bundle_id:
            return bundle_id, ""
        package_name, activity = bundle_id.split("/", 1)
        return package_name, activity
    
    def _get_agent_base_url(self) -> str:
        """从 appium_server_url 推导 device_agent 的 base URL（固定端口 5070）"""
        return ios_device_agent_url(self.device.get("appium_server_url", ""))

    def adb_shell(self, command: str, timeout: int = 30) -> str:
        """通过 device_agent 在 Appium 宿主机执行 adb shell 命令。"""
        import requests as _requests

        udid = self.device.get("udid")
        if not udid:
            raise RuntimeError("缺少 Android 设备 udid，无法执行 adb shell")

        agent_url = self._get_agent_base_url()
        session = _requests.Session()
        session.trust_env = False
        resp = session.post(
            f"{agent_url}/adb/shell",
            json={"udid": udid, "command": command},
            timeout=timeout,
        )
        if resp.status_code != 200:
            raise RuntimeError(f"device_agent adb shell 返回 {resp.status_code}: {resp.text[:300]}")

        result = resp.json()
        if not result.get("success"):
            raise RuntimeError(result.get("message") or result.get("output") or "adb shell 执行失败")
        return result.get("output") or result.get("message") or ""

    def adb_shell_ios(self, udid: str, scheme_url: str, timeout: int = 15) -> str:
        """通过 device_agent 在 Appium 宿主机执行 idb open，触发 iOS scheme 跳转。

        idb 是 Facebook 开源的 iOS 设备控制工具，`idb open` 在系统层面触发 URL scheme，
        不依赖 XCTest 版本，适用于 iOS 16.4 以下设备。
        """
        import requests as _requests

        agent_url = self._get_agent_base_url()
        session = _requests.Session()
        session.trust_env = False
        resp = session.post(
            f"{agent_url}/ios/open-url",
            json={"udid": udid, "url": scheme_url},
            timeout=timeout,
        )
        if resp.status_code != 200:
            raise RuntimeError(f"device_agent ios/open-url 返回 {resp.status_code}: {resp.text[:300]}")

        result = resp.json()
        if not result.get("success"):
            raise RuntimeError(result.get("message") or "idb open 执行失败")
        return result.get("output") or result.get("message") or ""

    def _cleanup_uiautomator2(self):
        """清理设备上的 UIAutomator2 Server 残留包，避免签名冲突安装失败。

        优先通过 device_agent HTTP 接口（/adb/uninstall）执行远程卸载。
        device_agent 运行在 Appium 所在的 Mac 本地，直接调用 adb，100% 可靠。
        需要卸载的包（固定两个，UIAutomator2 Server 全部组件）：
          - io.appium.uiautomator2.server
          - io.appium.uiautomator2.server.test
        """
        import requests as _requests

        udid = self.device.get("udid")
        if not udid:
            return

        packages = [
            "io.appium.uiautomator2.server",
            "io.appium.uiautomator2.server.test",
        ]

        agent_url = self._get_agent_base_url()
        session = _requests.Session()
        session.trust_env = False

        for pkg in packages:
            try:
                resp = session.post(
                    f"{agent_url}/adb/uninstall",
                    json={"udid": udid, "package": pkg},
                    timeout=20
                )
                if resp.status_code == 200:
                    result = resp.json()
                    if result.get("success"):
                        self.logger.info(f"✓ [device_agent] 卸载 {pkg}")
                    else:
                        self.logger.debug(f"[device_agent] {pkg} 未安装或已清理: {result.get('message', '')}")
            except Exception as e:
                self.logger.debug(f"device_agent 卸载失败（忽略）: {pkg} - {e}")

    
    def stop_session(self, timeout: int = 15):
        """
        关闭 Appium 会话。

        driver.quit() 是 DELETE /session/{id} 网络请求，若设备掉线或
        Appium 卡死会永久阻塞，导致 Celery slot 无法释放。

        注意：不能用 `with ThreadPoolExecutor` —— __exit__ 会调用 shutdown(wait=True)
        仍然等线程结束，超时保护完全失效。
        改用 daemon 线程 + join(timeout)：超时后主线程直接继续，
        daemon 线程在进程退出时自动销毁，不会泄漏。

        quit 超时时额外通过 Appium REST API 强制删除 session，
        防止 Appium 端 session 积累导致内存泄漏。
        """
        if not self.driver:
            return

        import threading
        import requests as _requests

        driver_ref = self.driver
        session_id = self.driver.session_id
        appium_url = self.device.get("appium_server_url", "http://localhost:4723")
        self.driver = None  # 先置 None，后续代码不再引用

        def _quit():
            try:
                driver_ref.quit()
            except Exception:
                pass

        t = threading.Thread(target=_quit, daemon=True)
        t.start()
        t.join(timeout=timeout)
        if t.is_alive():
            self.logger.warning(
                f"driver.quit() 超时（>{timeout}s），强制通过 REST API 删除 session，防止 Appium 内存泄漏"
            )
            # quit 超时说明 Appium 端 session 还活着，主动发 DELETE 请求清理
            if session_id:
                try:
                    _requests.delete(
                        f"{appium_url.rstrip('/')}/session/{session_id}",
                        timeout=5,
                    )
                    self.logger.info(f"✓ 已强制删除 Appium session: {session_id}")
                except Exception as e:
                    self.logger.debug(f"强制删除 session 失败（Appium 可能已重启）: {e}")

    
    def is_session_valid(self, timeout: int = 20) -> bool:
        """检查当前会话是否有效（含 Python 层超时，防止 UIA2Proxy 240s 阻塞）"""
        if not self.driver:
            return False
        import concurrent.futures
        def _check():
            _ = self.driver.session_id
            _ = self.driver.get_window_size()
            return True
        try:
            ex = concurrent.futures.ThreadPoolExecutor(max_workers=1)
            future = ex.submit(_check)
            return future.result(timeout=timeout)
        except concurrent.futures.TimeoutError:
            self.logger.warning(f"会话有效性检查超时（>{timeout}s），视为会话已失效")
            return False
        except Exception as e:
            self.logger.warning(f"会话无效: {e}")
            return False
        finally:
            if 'ex' in locals():
                ex.shutdown(wait=False)
    
    def ensure_session(self) -> bool:
        """确保会话有效，如果无效则尝试重连"""
        if self.is_session_valid():
            return True
        
        self.logger.warning("检测到会话已失效，尝试重新建立会话...")
        try:
            # 先清理旧会话
            self.stop_session()
            # 重新启动会话
            self.start_session()
            self.logger.info("✓ 会话重连成功")
            return True
        except Exception as e:
            self.logger.error(f"会话重连失败: {e}")
            return False

    def _recover_uiautomator2_session(self, reason: Exception) -> bool:
        """UiAutomator2 instrumentation 失联后清理残留并重建会话。"""
        if not self._is_uiautomator2_process_dead(reason):
            return False

        self.logger.warning(f"⚠️ 检测到 UIAutomator2 instrumentation 已失联，准备重建会话: {reason}")
        try:
            self.stop_session(timeout=5)
            self._cleanup_uiautomator2()
            time.sleep(1)
            self.start_session()
            self.logger.info("✅ UIAutomator2 会话已重建")
            return True
        except Exception as recover_error:
            self.logger.error(f"UIAutomator2 会话重建失败: {recover_error}")
            return False
    
    # ========== App+H5 混合上下文管理（惰性切换） ==========

    _WEBVIEW_NATIVE_MARKERS = (
        "android.webkit.webview",
        "com.tencent.smtt.webkit.webview",
        "xcuielementtypewebview",
    )

    @classmethod
    def has_visible_webview_in_native_xml(cls, page_source: str) -> bool:
        """在内存中快速检测 Native XML 是否包含可见的 WebView 容器，零 Appium 网络开销。"""
        if not page_source or is_web_snapshot_xml(page_source):
            return False
        lowered = page_source.lower()
        if not any(marker in lowered for marker in cls._WEBVIEW_NATIVE_MARKERS):
            return False
        try:
            root = ET.fromstring(page_source)
        except Exception:
            try:
                root = ET.fromstring(page_source.encode("utf-8"))
            except Exception:
                return True
        for el in root.iter():
            tag = str(el.tag or "").lower()
            cls_name = str(el.attrib.get("class") or el.attrib.get("type") or "").lower()
            if any(m in tag or m in cls_name for m in cls._WEBVIEW_NATIVE_MARKERS):
                visible = str(
                    el.attrib.get("visible")
                    or el.attrib.get("displayed")
                    or el.attrib.get("visible-to-user")
                    or "true"
                ).lower()
                if visible not in {"false", "0"}:
                    return True
        return False

    def switch_to_native(self) -> None:
        """安全切回 NATIVE_APP 上下文并重置 iframe 指针。"""
        if not self.driver:
            self.current_context_type = "native"
            self.current_webview_name = None
            self.current_webview_url = None
            self.current_frame_selector = None
            return
        try:
            if self.current_context_type != "native":
                try:
                    self.driver.switch_to.default_content()
                except Exception:
                    pass
                self.driver.switch_to.context(self.NATIVE_CONTEXT)
                self.logger.info("🔄 已切回原生上下文: NATIVE_APP")
        except Exception as exc:
            self.logger.warning(f"切回 NATIVE_APP 上下文异常（已重置本地状态）: {exc}")
        finally:
            self.current_context_type = "native"
            self.current_webview_name = None
            self.current_webview_url = None
            self.current_frame_selector = None

    def switch_to_webview(
        self,
        url_hint: Optional[str] = None,
        timeout: float = 8.0,
    ) -> Optional[Dict[str, Any]]:
        """按需探测并切换到活跃的 WEBVIEW 上下文；失败时安全回退 NATIVE_APP 并返回 None。"""
        if not self.driver:
            raise RuntimeError("Driver session not started")

        bundle_id = str(self.app_info.get("bundle_id") or "").split("/")[0].strip().lower()
        deadline = time.monotonic() + max(timeout, 1.0)
        selected_ctx: Optional[str] = None

        while time.monotonic() < deadline:
            try:
                contexts = list(self.driver.contexts or [])
            except Exception as exc:
                self.logger.warning(f"探测 WebView 上下文失败: {exc}")
                return None

            webviews = [
                ctx for ctx in contexts
                if str(ctx).upper().startswith("WEBVIEW")
            ]
            if webviews:
                if bundle_id:
                    matched = [ctx for ctx in webviews if bundle_id in str(ctx).lower()]
                    selected_ctx = matched[-1] if matched else webviews[-1]
                else:
                    selected_ctx = webviews[-1]
                break
            time.sleep(0.5)

        if not selected_ctx:
            self.logger.info("未发现可用 WEBVIEW 上下文，保持 NATIVE_APP")
            return None

        try:
            self.driver.switch_to.context(selected_ctx)
            active_url = ""
            active_title = ""
            # 多 WebView 窗口场景下，优先定位可见且匹配 url_hint 的 handle
            try:
                handles = list(self.driver.window_handles or [])
                best_handle = None
                fallback_handle = None
                for handle in handles:
                    self.driver.switch_to.window(handle)
                    try:
                        state = self.driver.execute_script(
                            "return {url: window.location.href || '', title: document.title || '', visible: document.visibilityState || 'visible'};"
                        ) or {}
                    except Exception:
                        state = {}
                    url = str(state.get("url") or "")
                    title = str(state.get("title") or "")
                    vis = str(state.get("visible") or "visible").lower()
                    if url_hint and url_hint.lower() in url.lower():
                        best_handle = (handle, url, title)
                        break
                    if vis == "visible" and url and url != "about:blank":
                        best_handle = (handle, url, title)
                    if fallback_handle is None and url != "about:blank":
                        fallback_handle = (handle, url, title)
                chosen = best_handle or fallback_handle
                if chosen:
                    self.driver.switch_to.window(chosen[0])
                    active_url, active_title = chosen[1], chosen[2]
            except Exception as handle_err:
                self.logger.debug(f"遍历 WebView window_handles 异常，沿用默认窗口: {handle_err}")

            self.current_context_type = "webview"
            self.current_webview_name = selected_ctx
            self.current_webview_url = active_url
            self.current_frame_selector = None
            self.logger.info(
                f"🌐 已切入 WebView 上下文: {selected_ctx} (url={active_url or 'unknown'})"
            )
            return {
                "context_name": selected_ctx,
                "url": active_url,
                "title": active_title,
            }
        except Exception as exc:
            self.logger.warning(f"切换 WebView 上下文 {selected_ctx} 失败，回退 NATIVE_APP: {exc}")
            self.switch_to_native()
            return None

    def switch_to_frame(self, frame_selector: Optional[str]) -> None:
        """在 WebView 上下文中切入同源 iframe；传入空值时还原顶层文档。"""
        if not self.driver or self.current_context_type != "webview":
            return
        self.driver.switch_to.default_content()
        self.current_frame_selector = None
        if not frame_selector:
            return
        chain = [seg.strip() for seg in str(frame_selector).split(">>") if seg.strip()]
        for selector in chain:
            frame_el = self.driver.find_element(AppiumBy.CSS_SELECTOR, selector)
            self.driver.switch_to.frame(frame_el)
        self.current_frame_selector = frame_selector

    def get_webview_dom_snapshot(self) -> str:
        """在当前 WebView 中采集精简规范 XML 快照；若 WebView 已关闭则自动回退 NATIVE_APP。"""
        if not self.driver:
            raise RuntimeError("Driver session not started")
        try:
            self.driver.switch_to.default_content()
            snapshot = self.driver.execute_script(APPIUM_DOM_SNAPSHOT_JS, {})
            if isinstance(snapshot, str) and snapshot.lstrip().startswith("<web_page"):
                return snapshot
            raise RuntimeError("WebView DOM 快照返回为空或格式异常")
        except Exception as exc:
            self.logger.warning(f"WebView DOM 快照采集失败，自动切回 NATIVE_APP: {exc}")
            self.switch_to_native()
            return self.get_page_source()

    def get_page_source(self, timeout: int = 60, allow_reconnect: bool = True) -> str:
        """获取页面源码（原生 APP 返回 XML；WebView 上下文返回精简 DOM XML）。

        Android 14+ 兼容性说明：
          UiAutomator2 旧版在捕获 Toast 时会通过反射设置 AccessibilityNodeInfo.mSealed，
          而该字段在 Android 14（API 34）+ 已被移除，导致 page_source 瞬态报错：
            NoSuchFieldException: No field mSealed in class ...AccessibilityNodeInfo
          Toast 消失后（通常 1~3 秒）即可正常获取，无需触发步骤级重试。
          此处捕获该特定错误并自动重试最多 3 次，每次间隔 1.5 秒。
        """
        if not self.driver:
            raise RuntimeError("Driver session not started")
        if getattr(self, "current_context_type", "native") == "webview":
            return self.get_webview_dom_snapshot()
        import concurrent.futures

        # mSealed 是 Android 14+ UIA2 的已知瞬态错误，自动重试
        _MSEALED_KEYWORD = "mSealed"
        _MAX_RETRY = 3
        _RETRY_INTERVAL = 1.5

        def _get_source():
            return self.driver.page_source

        last_exc = None
        for attempt in range(1, _MAX_RETRY + 1):
            ex = None
            try:
                ex = concurrent.futures.ThreadPoolExecutor(max_workers=1)
                future = ex.submit(_get_source)
                source = future.result(timeout=timeout)
                size = len(source) if source else 0
                preview = source[:80].replace("\n", " ").replace("\r", "").strip() if source else ""
                self.logger.debug(f"📄 页面XML获取成功: {size} 字符 | 摘要: {preview}...")
                return source
            except concurrent.futures.TimeoutError:
                msg = f"📄 页面XML获取超时（>{timeout}s），UIA2Proxy 未响应，设备可能已断连"
                self.logger.error(msg)
                raise RuntimeError(msg)
            except Exception as e:
                last_exc = e
                err_str = str(e)
                if _MSEALED_KEYWORD in err_str:
                    # Android 14+ Toast 兼容性瞬态错误，等待 Toast 消失后重试
                    if attempt < _MAX_RETRY:
                        self.logger.debug(
                            f"📄 页面XML获取遇到 mSealed 兼容性错误（第{attempt}次），"
                            f"{_RETRY_INTERVAL}s 后重试..."
                        )
                        time.sleep(_RETRY_INTERVAL)
                        continue
                    else:
                        self.logger.warning(
                            f"📄 页面XML获取 mSealed 错误已重试 {_MAX_RETRY} 次仍失败，"
                            "继续执行（返回 None 由调用方降级处理）"
                        )
                        return None   # 降级返回 None，让调用方按纯视觉模式继续
                if allow_reconnect and self._recover_uiautomator2_session(e):
                    self.logger.info("📄 UIAutomator2 会话恢复后重新获取页面XML...")
                    return self.get_page_source(timeout=timeout, allow_reconnect=False)

                # 非 mSealed / 非 UIA2 失联错误，直接抛出
                self.logger.error(f"📄 页面XML获取失败: {e}")
                raise
            finally:
                if ex is not None:
                    ex.shutdown(wait=False)

        # 理论上不会到达此处
        self.logger.error(f"📄 页面XML获取失败（已重试 {_MAX_RETRY} 次）: {last_exc}")
        raise last_exc

    def get_screenshot(self, save_path: str) -> str:
        if not self.driver:
            raise RuntimeError("Driver session not started")
        try:
            self.driver.get_screenshot_as_file(save_path)
            return save_path
        except Exception as e:
            err_msg = str(e).lower()
            if "secure' flag set" in err_msg or "secure flag" in err_msg:
                self.logger.warning(f"⚠️ 截图失败：当前页面包含安全属性(FLAG_SECURE)，系统拒绝截图。返回占位图: {save_path}")
                # 写入一张 1x1 的空白 PNG 占位图
                placeholder_png = b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\x0bIDAT\x08\x99c\xfa\xcf\x00\x00\x03\x01\x01\x00\x18\xdd\x8d\xb0\x00\x00\x00\x00IEND\xaeB`\x82'
                with open(save_path, "wb") as f:
                    f.write(placeholder_png)
                return save_path
            raise
    
    def get_screenshot_as_bytes(self, timeout: int = 30, allow_reconnect: bool = True) -> bytes:
        """获取截图字节流（含 Python 层超时，防止 UIA2Proxy 240s 阻塞）"""
        if not self.driver:
            raise RuntimeError("Driver session not started")
        import concurrent.futures
        def _get_screenshot():
            return self.driver.get_screenshot_as_png()
        try:
            ex = concurrent.futures.ThreadPoolExecutor(max_workers=1)
            future = ex.submit(_get_screenshot)
            return future.result(timeout=timeout)
        except concurrent.futures.TimeoutError:
            msg = f"截图获取超时（>{timeout}s），UIA2Proxy 未响应，设备可能已断连"
            self.logger.error(msg)
            raise RuntimeError(msg)
        except Exception as e:
            err_msg = str(e).lower()
            if "secure' flag set" in err_msg or "secure flag" in err_msg:
                self.logger.warning("⚠️ 截图失败：当前页面包含安全属性(FLAG_SECURE)，系统拒绝截图。返回空白占位图。")
                # 返回一张 1x1 的空白 PNG 占位图
                return b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\x0bIDAT\x08\x99c\xfa\xcf\x00\x00\x03\x01\x01\x00\x18\xdd\x8d\xb0\x00\x00\x00\x00IEND\xaeB`\x82'
            if allow_reconnect and self._recover_uiautomator2_session(e):
                self.logger.info("📸 UIAutomator2 会话恢复后重新获取截图...")
                return self.get_screenshot_as_bytes(timeout=timeout, allow_reconnect=False)
            self.logger.error(f"截图获取失败: {e}")
            raise
        finally:
            if 'ex' in locals():
                ex.shutdown(wait=False)
    
    # 定位策略到 AppiumBy 的唯一映射。此前 find_element 和 wait_for_element
    # 各自维护一份，已经漂移：后者缺少 iOS 原生策略，而未识别的策略会静默
    # 回落成 XPATH，把 predicate 表达式当 XPath 下发。任何新增策略只改这里。
    _BY_MAP = {
        "xpath": AppiumBy.XPATH,
        "id": AppiumBy.ID,
        "resource-id": AppiumBy.ID,  # 兼容 AI 返回的 resource-id
        "accessibility_id": AppiumBy.ACCESSIBILITY_ID,
        "accessibility id": AppiumBy.ACCESSIBILITY_ID,  # Appium 原生写法
        "content-desc": AppiumBy.ACCESSIBILITY_ID,  # 兼容 AI 返回的 content-desc
        "class_name": AppiumBy.CLASS_NAME,
        "class name": AppiumBy.CLASS_NAME,  # Appium 原生写法
        "name": AppiumBy.NAME,
        "css": AppiumBy.CSS_SELECTOR,
        "-ios predicate string": AppiumBy.IOS_PREDICATE,
        "ios predicate": AppiumBy.IOS_PREDICATE,
        "-ios class chain": AppiumBy.IOS_CLASS_CHAIN,
        "ios class chain": AppiumBy.IOS_CLASS_CHAIN,
        "-android uiautomator": AppiumBy.ANDROID_UIAUTOMATOR,
        "android_uiautomator": AppiumBy.ANDROID_UIAUTOMATOR,
    }

    def _resolve_by(self, strategy: str):
        """把定位策略解析为 AppiumBy，未识别时告警后按 XPATH 兜底。

        保留 XPATH 兜底是为了不改变既有行为，但必须留下日志：静默回落会把
        非 XPath 表达式（如 iOS predicate）交给 XPath 引擎，报错信息与真实
        原因无关，极难排查。
        """
        key = str(strategy or "").lower().strip()
        by = self._BY_MAP.get(key)
        if by is None:
            self.logger.warning(
                f"⚠️ 未识别的定位策略 {strategy!r}，按 XPATH 兜底执行；"
                f"若该值不是 XPath 表达式请在 _BY_MAP 中补充映射"
            )
            return AppiumBy.XPATH
        return by

    def find_element(
        self,
        strategy: str,
        value: str,
        timeout: int = 10,
        condition: str = "clickable",
        allow_reconnect: bool = True,
    ):
        if not self.driver:
            raise RuntimeError("Driver session not started")

        by = self._resolve_by(strategy)
        overlay_check = {"performed": False, "recovered": False}

        def matches(current):
            try:
                target = current.find_element(by, value)
                if condition == "visible":
                    return target if target.is_displayed() else False
                if condition == "clickable":
                    return target if target.is_displayed() and target.is_enabled() else False
                return target
            except (NoSuchElementException, StaleElementReferenceException):
                if not overlay_check["performed"]:
                    overlay_check["performed"] = True
                    overlay_check["recovered"] = (
                        self._recover_android_system_overlay(
                            force=True, extended=False
                        )
                    )
                if overlay_check["recovered"]:
                    try:
                        target = current.find_element(by, value)
                        if condition == "visible":
                            return target if target.is_displayed() else False
                        if condition == "clickable":
                            return target if target.is_displayed() and target.is_enabled() else False
                        return target
                    except (NoSuchElementException, StaleElementReferenceException):
                        pass
                return False

        try:
            return WebDriverWait(self.driver, timeout).until(matches)
        except TimeoutException:
            # 遮挡可能在首次检查后异步出现，完整超时后只再确认一次。
            if not overlay_check["recovered"]:
                if self._recover_android_system_overlay(
                    force=True, extended=True
                ):
                    try:
                        return WebDriverWait(self.driver, min(timeout, 3)).until(matches)
                    except TimeoutException:
                        pass
            raise NoSuchElementException(f"Element not found or not {condition}: {strategy}={value}")
        except Exception as e:
            if allow_reconnect and self._recover_uiautomator2_session(e):
                self.logger.info(f"🔎 UIAutomator2 会话恢复后重新查找元素: {strategy}={value}")
                return self.find_element(
                    strategy,
                    value,
                    timeout,
                    condition=condition,
                    allow_reconnect=False,
                )
            raise
    
    def click_element(self, strategy: str, value: str, timeout: int = 10, allow_reconnect: bool = True):
        try:
            element = self._find_android_precise_text_container(strategy, value) or self.find_element(strategy, value, timeout, condition="clickable")
            if self._is_android_platform():
                self._tap_element_center(element)
            else:
                self._resolve_ios_click_target(strategy, value, element).click()
        except Exception as e:
            if allow_reconnect and self._is_uiautomator2_process_dead(e):
                return self._retry_after_uia2_recovery(
                    e,
                    "元素点击",
                    lambda: self.click_element(strategy, value, timeout=timeout, allow_reconnect=False),
                )
            # 点击失败时先尝试收起软键盘（软键盘遮挡是 not clickable 的常见原因）
            self.logger.warning(f"点击失败，尝试使用 presence 条件重试: {e}")
            try:
                self._dismiss_keyboard_if_shown()
            except Exception as kb_err:
                self.logger.debug(f"收起键盘失败（忽略）: {kb_err}")
            try:
                element = self._find_android_precise_text_container(strategy, value) or self.find_element(strategy, value, 3, condition="presence")
                if self._is_android_platform():
                    self._tap_element_center(element)
                else:
                    self._resolve_ios_click_target(strategy, value, element).click()
            except Exception as retry_error:
                if allow_reconnect and self._is_uiautomator2_process_dead(retry_error):
                    return self._retry_after_uia2_recovery(
                        retry_error,
                        "元素点击",
                        lambda: self.click_element(strategy, value, timeout=timeout, allow_reconnect=False),
                    )
                raise

    def _resolve_ios_click_target(self, strategy: str, value: str, source):
        """将 iOS 展示叶子节点提升为最近的可信交互祖先。

        XCUITest 经常把箭头和文字暴露为 Image/StaticText，但手势处理器绑定在
        Button/Cell/具名 Other 上。element.click() 对叶子节点可能返回成功却不触发
        业务事件，因此必须在点击前解析控件所有者。
        """
        if self._is_android_platform() or source is None:
            return source
        try:
            source_type = str(source.get_attribute("type") or "").lower()
        except Exception:
            return source
        if source_type not in {
            "xcuielementtypeimage",
            "xcuielementtypestatictext",
        }:
            return source

        by = self._resolve_by(strategy)
        if by not in {AppiumBy.ACCESSIBILITY_ID, AppiumBy.NAME, AppiumBy.XPATH}:
            return source

        try:
            window = self.driver.get_window_size()
            screen_area = max(float(window.get("width", 0)) * float(window.get("height", 0)), 1.0)
        except Exception:
            screen_area = 1.0

        owner_xpath = (
            "./ancestor::*["
            "self::XCUIElementTypeButton or self::XCUIElementTypeCell or "
            "self::XCUIElementTypeOther][@name or @label]"
        )
        try:
            # 必须从当前命中的叶子节点向上查找，不能从整页同名节点统一查祖先。
            # 后者在页面同时存在两个同名业务控件时，会把不同叶子错误提升到同一
            # 个祖先，从而掩盖真正的定位歧义。
            owners = source.find_elements(AppiumBy.XPATH, owner_xpath)
            if not isinstance(owners, (list, tuple)):
                # 部分代理不支持从元素上下文查询，退回同一 session 的查询。
                owners = self.driver.find_elements(AppiumBy.XPATH, owner_xpath)
                if not isinstance(owners, (list, tuple)):
                    self.logger.debug("iOS 交互祖先查询返回非序列结果，继续点击原元素")
                    return source
        except Exception as error:
            self.logger.debug(f"iOS 交互祖先查询失败，继续点击原元素: {error}")
            return source

        # ancestor 轴由外到内返回，最近祖先在末尾。排除页面级大容器，避免把
        # 小图标提升成整页点击。
        for owner in reversed(owners):
            try:
                rect = owner.rect
                area = float(rect.get("width", 0)) * float(rect.get("height", 0))
                if area <= 0 or area > screen_area * 0.35:
                    continue
                if not owner.is_displayed() or not owner.is_enabled():
                    continue
                owner_type = str(owner.get_attribute("type") or "")
                owner_name = str(
                    owner.get_attribute("name")
                    or owner.get_attribute("label")
                    or ""
                )
                self.logger.info(
                    f"iOS 展示节点提升到交互祖先: {source_type} -> "
                    f"{owner_type}, name={owner_name}, bounds={rect}"
                )
                return owner
            except (StaleElementReferenceException, AttributeError, TypeError, ValueError):
                continue
        return source

    def click_ios_input_proxy(self, target, timeout: float = 3.0) -> bool:
        """按元素点击 iOS 输入代理，并用焦点或键盘证明点击生效。

        某些自定义输入组件把实际可输入区域暴露为 visible=true、enabled=false
        的 TextField。这里不猜测页面层级或父容器，只对调用方已经唯一确认的输入
        元素执行 W3C 元素指针点击；没有建立焦点也没有弹出键盘就判定失败。
        """
        if self._is_android_platform() or target is None:
            return False
        from selenium.webdriver.common.action_chains import ActionChains

        if self.ios_input_ready(target):
            return True
        ActionChains(self.driver).move_to_element(target).click().perform()
        return self.wait_ios_input_ready(target, timeout=timeout)

    def ios_input_ready(self, target) -> bool:
        """目标已获焦或软件键盘可见时，输入前置状态成立。"""
        target_id = str(getattr(target, "id", "") or "")
        try:
            active = self.driver.switch_to.active_element
            if target_id and str(getattr(active, "id", "") or "") == target_id:
                return True
        except Exception:
            pass
        try:
            return bool(self.driver.is_keyboard_shown())
        except Exception:
            return False

    def wait_ios_input_ready(self, target, timeout: float = 3.0) -> bool:
        """有界等待元素点击产生可证明的输入状态。"""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.ios_input_ready(target):
                return True
            time.sleep(0.1)
        return False


    def _find_android_precise_text_container(self, strategy: str, value: str):
        """修正文本相关 XPath，点击文本所在的最小可用容器，避免点到外层列表。"""
        if not self.driver or str(self.device.get("platform", "")).lower() != "android":
            return None
        if (strategy or "").lower() != "xpath" or "android.widget.TextView" not in value:
            return None

        text_match = re.search(r"android\.widget\.TextView\[@text=(['\"])(.*?)\1\]", value)
        if not text_match:
            return None

        text = text_match.group(2)

        def is_usable(element) -> bool:
            try:
                return element.is_displayed() and element.is_enabled()
            except Exception:
                return False

        def is_clickable(element) -> bool:
            try:
                return str(element.get_attribute("clickable")).lower() == "true"
            except Exception:
                return False

        def element_area(element) -> int:
            try:
                rect = element.rect
                return int(rect.get("width", 0)) * int(rect.get("height", 0))
            except Exception:
                return 0

        def rect_contains_point(element, point: tuple[float, float]) -> bool:
            try:
                rect = element.rect
                x = float(rect.get("x", 0))
                y = float(rect.get("y", 0))
                width = float(rect.get("width", 0))
                height = float(rect.get("height", 0))
                return x <= point[0] <= x + width and y <= point[1] <= y + height
            except Exception:
                return False

        text_xpath = f"//android.widget.TextView[@text={self._xpath_literal(text)}]"
        try:
            text_elements = [
                element for element in self.find_elements(AppiumBy.XPATH, text_xpath, timeout=3)
                if is_usable(element)
            ]
        except Exception as e:
            self.logger.debug(f"精确文本点击候选查询失败: {e}")
            text_elements = []

        text_points = []
        for text_element in text_elements:
            try:
                rect = text_element.rect
                text_points.append((
                    float(rect.get("x", 0)) + float(rect.get("width", 0)) / 2,
                    float(rect.get("y", 0)) + float(rect.get("height", 0)) / 2,
                ))
            except Exception:
                continue

        def dedupe_elements(elements):
            deduped = []
            seen = set()
            for element in elements:
                try:
                    rect = element.rect
                    key = (
                        int(rect.get("x", 0)),
                        int(rect.get("y", 0)),
                        int(rect.get("width", 0)),
                        int(rect.get("height", 0)),
                        element.get_attribute("resource-id") or "",
                        element.get_attribute("class") or "",
                    )
                except Exception:
                    key = id(element)
                if key in seen:
                    continue
                seen.add(key)
                deduped.append(element)
            return deduped

        text_ancestor_candidates = []
        for text_element in text_elements:
            try:
                text_ancestor_candidates.extend(text_element.find_elements(AppiumBy.XPATH, "./ancestor-or-self::*[@clickable='true']"))
            except Exception:
                continue

        text_ancestor_candidates = [element for element in text_ancestor_candidates if is_usable(element)]

        # 先尊重 AI 给出的原始 XPath 作用域，同时加入文本自身最小可点击祖先兜底。
        # ancestor:: 写法在部分页面会命中过宽容器，最终统一选择包含目标文本中心点的最小可用容器。
        try:
            original_candidates = [
                element for element in self.find_elements(AppiumBy.XPATH, value, timeout=2)
                if is_usable(element)
            ]
        except Exception as e:
            self.logger.debug(f"原始 XPath 候选查询失败，降级按文本查找: {e}")
            original_candidates = []

        if original_candidates and text_points:
            scoped_text_points = [
                point for point in text_points
                if any(rect_contains_point(candidate, point) for candidate in original_candidates)
            ]
            if scoped_text_points:
                scoped_ancestor_candidates = [
                    element for element in text_ancestor_candidates
                    if any(rect_contains_point(element, point) for point in scoped_text_points)
                ]
                text_ancestor_candidates = scoped_ancestor_candidates or text_ancestor_candidates

        merged_candidates = dedupe_elements([*original_candidates, *text_ancestor_candidates])
        if merged_candidates:
            anchored_candidates = merged_candidates
            if text_points:
                anchored_candidates = [
                    element for element in merged_candidates
                    if any(rect_contains_point(element, point) for point in text_points)
                ] or merged_candidates

            clickable_candidates = [element for element in anchored_candidates if is_clickable(element)]
            candidates_for_click = clickable_candidates or anchored_candidates

            target = min(candidates_for_click, key=element_area)
            self.logger.info(
                f"使用文本锚点最小可用容器点击: text={text}, "
                f"candidates={len(candidates_for_click)}, "
                f"clickable={is_clickable(target)}, bounds={target.rect}"
            )
            return target
        return None

    def _xpath_literal(self, value: str) -> str:
        """生成安全 XPath 字符串字面量。"""
        if "'" not in value:
            return f"'{value}'"
        if '"' not in value:
            return f'"{value}"'
        parts = value.split("'")
        return "concat(" + ', "\'", '.join(f"'{part}'" for part in parts) + ")"

    # 选中态的实际承载者：iOS 的 accessibility id 常挂在 Tab 内部的文本节点
    # 上，而选中态只在外层按钮/单元格上。顺序即回溯优先级。
    _IOS_SELECTION_OWNER_TYPES = (
        "XCUIElementTypeButton",
        "XCUIElementTypeCell",
        "XCUIElementTypeOther",
    )
    _SELECTION_CANDIDATE_LIMIT = 8

    def is_selection_active(self, strategy: str, value: str, element: Any = None) -> bool:
        """判定「该定位器代表的控件处于选中态」，允许回溯同名元素与祖先。

        对 Tab 内部的 StaticText 读 selected 永远是 false，直接断言会把已经
        切换成功的页面判成失败（实测 accessibility_id='Tabbar:المحفظة' 命中
        StaticText，选中态在外层 Button 上）。采集端与生成脚本必须同规则，
        否则采集时通过的断言回放必然失败。
        """
        if element is not None:
            try:
                if element.is_selected():
                    return True
            except Exception:
                return False

        for index, candidate in enumerate(self._selection_candidates(strategy, value)):
            if index >= self._SELECTION_CANDIDATE_LIMIT:
                break
            try:
                if candidate.is_selected():
                    return True
            except Exception:
                continue
        return False

    def _selection_candidates(self, strategy: str, value: str):
        """惰性产出同名元素与祖先控件；命中即停，不多发无用查询。"""
        by = self._resolve_by(strategy)
        try:
            for same_name in self.driver.find_elements(by, value):
                yield same_name
        except Exception:
            pass

        if self._is_android_platform():
            return
        if by in {AppiumBy.ACCESSIBILITY_ID, AppiumBy.NAME}:
            node_xpath = f"//*[@name={self._xpath_literal(str(value))}]"
        elif by == AppiumBy.XPATH:
            node_xpath = str(value)
        else:
            return
        for owner_type in self._IOS_SELECTION_OWNER_TYPES:
            try:
                ancestors = self.driver.find_elements(
                    AppiumBy.XPATH, f"{node_xpath}/ancestor::{owner_type}"
                )
            except Exception:
                continue
            # ancestor 轴按文档序返回（最外层在前），回溯从最近祖先开始。
            for ancestor in reversed(ancestors):
                yield ancestor

    def find_elements(
        self,
        by,
        value: str,
        timeout: int = 3,
        allow_reconnect: bool = True,
    ):
        """查找元素列表，遇到 UIA2 instrumentation 失联时重建会话后重试一次。"""
        if not self.driver:
            raise RuntimeError("Driver session not started")

        end_time = time.time() + max(timeout, 0)
        last_error = None
        while True:
            try:
                return self.driver.find_elements(by, value)
            except Exception as e:
                last_error = e
                if allow_reconnect and self._recover_uiautomator2_session(e):
                    self.logger.info(f"🔎 UIAutomator2 会话恢复后重新查找元素列表: {by}={value}")
                    return self.find_elements(by, value, timeout=timeout, allow_reconnect=False)
                if time.time() >= end_time:
                    raise
                time.sleep(0.2)

    def _retry_after_uia2_recovery(self, error: Exception, operation_name: str, retry_func):
        """UIA2 代理命令执行阶段失联时，重建会话并重试一次操作。"""
        if not self._recover_uiautomator2_session(error):
            raise error
        self.logger.info(f"🔁 UIAutomator2 会话恢复后重试操作: {operation_name}")
        return retry_func()

    def _dismiss_keyboard_if_shown(self) -> bool:
        """检测软键盘是否可见，仅在可见时才收起，不影响无键盘的正常场景。

        Android：通过 Appium mobile: isKeyboardShown 检测，再用 hideKeyboard 收起。
        iOS：直接调用 hideKeyboard（Appium 内部已做检测，无键盘时无副作用）。

        返回 True 表示执行了收起操作，False 表示键盘未显示无需处理。
        """
        if not self.driver:
            return False

        platform = str(self.device.get("platform", "")).lower()

        try:
            # isKeyboardShown 是 Appium 标准命令，两个平台都可用（iOS 实测正常
            # 返回布尔值），且不会改变任何页面状态。
            if not self.driver.execute_script("mobile: isKeyboardShown"):
                return False
            self.logger.info("⌨️ 检测到软键盘遮挡，尝试收起...")
            self.driver.hide_keyboard()
            self.logger.info("✓ 软键盘已收起")
            return True
        except Exception as e:
            self.logger.debug(f"键盘检测/收起失败（忽略）: {e}")
            return False

    def _is_android_platform(self) -> bool:
        return str(self.device.get("platform", "")).lower() == "android"

    def _tap_absolute(self, target_x: int, target_y: int):
        """按绝对坐标点击；Android 优先使用 Appium clickGesture，失败再降级 W3C Actions。"""
        if not self.driver:
            raise Exception("Driver not initialized")

        if self._is_android_platform():
            try:
                self.driver.execute_script("mobile: clickGesture", {
                    "x": target_x,
                    "y": target_y,
                })
                return
            except Exception as e:
                self.logger.warning(f"Android clickGesture 点击失败，降级 W3C Actions: {e}")

        from selenium.webdriver.common.action_chains import ActionChains
        from selenium.webdriver.common.actions import interaction
        from selenium.webdriver.common.actions.action_builder import ActionBuilder
        from selenium.webdriver.common.actions.pointer_input import PointerInput

        actions = ActionChains(self.driver)
        actions.w3c_actions = ActionBuilder(self.driver, mouse=PointerInput(interaction.POINTER_TOUCH, "touch"))
        actions.w3c_actions.pointer_action.move_to_location(target_x, target_y)
        actions.w3c_actions.pointer_action.pointer_down()
        actions.w3c_actions.pointer_action.pause(0.08)
        actions.w3c_actions.pointer_action.pointer_up()
        actions.perform()

    def _tap_element_center(self, element):
        """点击元素中心点，规避部分 Android 控件 element.click 不生效的问题。"""
        rect = element.rect
        target_x = int(float(rect.get("x", 0)) + float(rect.get("width", 0)) / 2)
        target_y = int(float(rect.get("y", 0)) + float(rect.get("height", 0)) / 2)
        self.logger.info(f"元素中心点击: center=({target_x},{target_y}), bounds={rect}")
        self._tap_absolute(target_x, target_y)
    
    def click_at(self, x: float, y: float, allow_reconnect: bool = True):
        """点击指定坐标（百分比）"""
        if not self.driver:
            raise Exception("Driver not initialized")

        try:
            window_size = self.driver.get_window_size()
            width = window_size['width']
            height = window_size['height']
            
            target_x = min(max(int(width * x), 1), max(width - 1, 1))
            target_y = min(max(int(height * y), 1), max(height - 1, 1))
            self._tap_absolute(target_x, target_y)
        except Exception as e:
            if allow_reconnect:
                return self._retry_after_uia2_recovery(
                    e,
                    "坐标点击",
                    lambda: self.click_at(x, y, allow_reconnect=False),
                )
            raise
        
        # 或者更简单的写法（如果 Appium Client 版本支持）：
        # actions = ActionChains(self.driver)
        # actions.move_to_location(target_x, target_y).click().perform()
        
    def input_text(
        self,
        strategy: str,
        value: str,
        text: str,
        timeout: int = 10,
        clear: bool = True,
        allow_reconnect: bool = True,
    ):
        try:
            try:
                element = self.find_element(strategy, value, timeout, condition="clickable")
            except Exception:
                element = self.find_element(strategy, value, 3, condition="presence")
            if clear:
                element.clear()
            element.send_keys(text)
        except Exception as e:
            if allow_reconnect:
                return self._retry_after_uia2_recovery(
                    e,
                    "输入文本",
                    lambda: self.input_text(
                        strategy,
                        value,
                        text,
                        timeout=timeout,
                        clear=clear,
                        allow_reconnect=False,
                    ),
                )
            raise

    _ANDROID_AUTOFILL_MARKER = "android:id/autofill_dataset_picker"
    _ANDROID_AUTOFILL_RESOURCE_PREFIX = "android:id/autofill_"
    # 短信验证码场景的 GMS 浮层（“正在等待接收短信”/Waiting for SMS）。它和自动
    # 填充候选一样会独占窗口，此时 page source 里只剩浮层，应用自身的验证码
    # 输入框整棵子树都看不到，AI 只能退化成 android:id/content 之类的容器。
    _ANDROID_SMS_OVERLAY_PACKAGE = "com.google.android.gms"
    _ANDROID_OVERLAY_CANCEL_TEXTS = ("取消", "cancel", "关闭", "dismiss")
    _ANDROID_OVERLAY_CHECK_INTERVAL_SECONDS = 2.0
    _ANDROID_SMS_OVERLAY_TEXT_MARKERS = (
        "waiting for sms",
        "waiting for a verification code",
        "正在等待接收短信",
        "正在等待验证码",
        "انتظار رسالة",
        "بانتظار رسالة",
    )
    _ANDROID_SYSTEM_PACKAGE_PREFIXES = (
        "android",
        "com.android.",
        "com.google.android.gms",
        "com.samsung.android.",
        "com.oplus.",
        "com.coloros.",
        "com.miui.",
        "com.huawei.",
        "com.hihonor.",
        "com.vivo.",
    )
    # Android 原生运行时权限弹窗在不同版本和 ROM 上由不同包承载。
    # 这里只维护“权限控制器”这一类系统包，不把所有系统页面泛化为可关闭弹窗。
    _ANDROID_PERMISSION_CONTROLLER_PACKAGES = (
        "com.android.permissioncontroller",
        "com.google.android.permissioncontroller",
        "com.android.packageinstaller",
        "com.google.android.packageinstaller",
        "com.samsung.android.permissioncontroller",
        "com.oplus.permissioncontroller",
        "com.coloros.securitypermission",
        "com.miui.securitycenter",
        "com.miui.packageinstaller",
        "com.vivo.permissionmanager",
        "com.huawei.systemmanager",
        "com.hihonor.systemmanager",
    )
    _ANDROID_PERMISSION_MARKERS = (
        "permission",
        "permissions",
        "notification",
        "notifications",
        "location",
        "camera",
        "microphone",
        "contacts",
        "phone",
        "photos",
        "videos",
        "nearby devices",
        "precise location",
        "权限",
        "通知",
        "位置",
        "相机",
        "麦克风",
        "通讯录",
        "电话",
        "照片",
        "视频",
        "附近设备",
    )
    # 按“语义明确的允许”优先级匹配，不使用坐标，也不点击泛化的第一个按钮。
    _ANDROID_PERMISSION_ALLOW_TEXTS = (
        "allow while using the app",
        "while using the app",
        "allow all the time",
        "only this time",
        "allow",
        "始终允许",
        "使用期间允许",
        "仅此一次",
        "仅允许一次",
        "允许",
    )
    _ANDROID_PERMISSION_RESOURCE_MARKERS = (
        "permission_allow_foreground_only_button",
        "permission_allow_one_time_button",
        "permission_allow_all_the_time_button",
        "permission_allow_button",
    )
    _ANDROID_PERMISSION_DENY_MARKERS = (
        "don't allow",
        "do not allow",
        "deny",
        "不允许",
        "拒绝",
    )

    def _android_app_package(self) -> str:
        app_info = getattr(self, "app_info", None) or {}
        return str(app_info.get("bundle_id") or "").split("/")[0].strip()

    def _android_foreground_package(self) -> str:
        """轻量读取当前前台包；失败时返回空串，由页面源识别兜底。"""
        try:
            package_name = self.driver.current_package
            return (
                package_name.strip().lower()
                if isinstance(package_name, str)
                else ""
            )
        except Exception:
            return ""

    def _is_android_system_package(self, package_name: str) -> bool:
        package_name = str(package_name or "").strip().lower()
        return bool(package_name) and any(
            package_name == prefix or package_name.startswith(prefix)
            for prefix in self._ANDROID_SYSTEM_PACKAGE_PREFIXES
        )

    def _is_android_permission_controller_package(self, package_name: str) -> bool:
        package_name = str(package_name or "").strip().lower()
        return bool(package_name) and any(
            package_name == prefix or package_name.startswith(prefix)
            for prefix in self._ANDROID_PERMISSION_CONTROLLER_PACKAGES
        )

    def _android_permission_dialog_kind(self, page_source: str) -> str:
        """只识别有系统权限控制器证据的 Android 授权弹窗。

        Android 原生权限页通常同时包含系统权限控制器包、权限语义和允许/拒绝
        操作。三类证据缺一不可，避免把相册选择器、业务确认框或未知系统页误
        当成授权页后自动点击。
        """
        source = str(page_source or "")
        if not source:
            return ""
        lowered = source.lower()
        source_packages = re.findall(
            r"\bpackage=['\"]([^'\"]+)['\"]", source, flags=re.IGNORECASE
        )
        foreground_package = self._android_foreground_package()
        has_controller_package = any(
            self._is_android_permission_controller_package(package)
            for package in source_packages
        ) or self._is_android_permission_controller_package(foreground_package)
        # 权限弹窗的 XML 可能不暴露系统包名；后面的权限语义和按钮证据仍会继续校验。

        has_permission_marker = any(
            marker in lowered for marker in self._ANDROID_PERMISSION_MARKERS
        )
        has_allow_action = any(
            label.lower() in lowered
            for label in self._ANDROID_PERMISSION_ALLOW_TEXTS
        )
        has_deny_action = any(
            marker.lower() in lowered
            for marker in self._ANDROID_PERMISSION_DENY_MARKERS
        )
        if has_controller_package and has_allow_action and (
            has_permission_marker or has_deny_action
        ):
            return "运行时权限授权弹窗"
        if has_permission_marker and has_allow_action and has_deny_action:
            return "运行时权限授权弹窗"
        return ""

    def _find_android_permission_allow_button(self):
        """按系统权限按钮 resource-id 或明确文本查找允许按钮。"""
        resource_predicate = " or ".join(
            f"contains(@resource-id, {self._xpath_literal(marker)})"
            for marker in self._ANDROID_PERMISSION_RESOURCE_MARKERS
        )
        selectors = [(AppiumBy.XPATH, f"//*[{resource_predicate}]")]
        lower_translate = (
            "translate(normalize-space(@text), "
            "'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz')"
        )
        lower_content_desc = (
            "translate(normalize-space(@content-desc), "
            "'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz')"
        )
        for label in self._ANDROID_PERMISSION_ALLOW_TEXTS:
            literal = self._xpath_literal(label.lower())
            selectors.append(
                (
                    AppiumBy.XPATH,
                    f"//*[{lower_translate}={literal} or "
                    f"{lower_content_desc}={literal}]",
                )
            )

        for by, value in selectors:
            try:
                candidates = self.driver.find_elements(by, value)
            except Exception:
                continue
            if not isinstance(candidates, (list, tuple)):
                continue
            for candidate in candidates:
                try:
                    if candidate.is_displayed() and candidate.is_enabled():
                        return candidate
                except Exception:
                    continue
        return None

    def dismiss_android_permission_dialogs(
        self, page_source: str = "", max_wait: float = 4.0, max_dialogs: int = 8
    ) -> str:
        """在有限窗口内处理 Android 原生运行时权限弹窗。

        只点击已被系统权限控制器、权限语义和明确允许入口共同证明的弹窗；
        对未知系统页不发送返回键、不按坐标，也不把业务弹窗交给该方法处理。
        返回最新页面 XML，便于调用方继续做元素识别。
        """
        if not self.driver or not self._is_android_platform():
            return page_source

        try:
            current_source = page_source or self.driver.page_source or ""
        except Exception as exc:
            self.logger.debug(f"读取 Android 授权弹窗页面失败（忽略）: {exc}")
            return page_source

        deadline = time.monotonic() + max(float(max_wait), 0.0)
        quiet_window = 0.0 if page_source else min(max(float(max_wait), 0.0), 1.0)
        quiet_deadline = time.monotonic() + quiet_window
        handled = 0
        while time.monotonic() < deadline:
            kind = self._android_permission_dialog_kind(current_source)
            if not kind:
                if time.monotonic() >= quiet_deadline:
                    break
                time.sleep(0.2)
                try:
                    current_source = self.driver.page_source or ""
                except Exception:
                    break
                continue

            if handled >= max_dialogs:
                self.logger.warning(
                    f"Android {kind}超过安全处理上限 {max_dialogs}，保留当前页面"
                )
                break

            button = self._find_android_permission_allow_button()
            if button is None:
                self.logger.warning(
                    f"检测到 Android {kind}，但未找到明确允许按钮，保留当前页面"
                )
                break
            try:
                button.click()
                handled += 1
                self.logger.info(f"✅ 已处理 Android {kind}（第 {handled} 个）")
                quiet_deadline = time.monotonic() + 1.0
                time.sleep(0.35)
                current_source = self.driver.page_source or ""
            except Exception as exc:
                self.logger.warning(f"点击 Android {kind} 的允许按钮失败（保留页面）: {exc}")
                break

        if handled:
            self.logger.info(f"Android 启动授权弹窗处理完成，共处理 {handled} 个")
        return current_source

    @staticmethod
    def _non_empty_element_list(value) -> bool:
        """只接受 WebDriver 真实返回的非空元素序列。

        Mock、代理对象或驱动异常返回值不能被当成命中，否则会误按返回键退出
        正常业务页面。
        """
        return isinstance(value, (list, tuple)) and bool(value)

    def _probe_android_overlay_kind(self, extended: bool = False) -> str:
        """分级探测系统遮挡。

        默认只查 Android 标准 Autofill resource-id，一次服务端查询即可结束；
        仅在元素完整等待超时后启用扩展探测，覆盖厂商 Autofill 与 GMS 短信
        浮层。普通无浮层设备不会读取完整页面 XML。
        """
        try:
            standard = self.driver.find_elements(
                AppiumBy.ID, self._ANDROID_AUTOFILL_MARKER
            )
            if self._non_empty_element_list(standard):
                return "自动填充候选浮层"
        except Exception:
            pass
        if not extended:
            return ""

        app_package = self._android_app_package().lower()
        try:
            candidates = self.driver.find_elements(
                AppiumBy.XPATH, "//*[contains(@resource-id, 'autofill')]"
            )
        except Exception:
            candidates = []
        if not isinstance(candidates, (list, tuple)):
            candidates = []
        for candidate in candidates:
            try:
                package_name = str(
                    candidate.get_attribute("package") or ""
                ).lower()
            except Exception:
                continue
            if (
                package_name != app_package
                and self._is_android_system_package(package_name)
            ):
                return "自动填充候选浮层"

        try:
            gms_candidates = self.driver.find_elements(
                AppiumBy.XPATH, "//*[@package='com.google.android.gms']"
            )
        except Exception:
            gms_candidates = []
        if not self._non_empty_element_list(gms_candidates):
            return ""
        try:
            return self._android_overlay_kind(self.get_page_source())
        except Exception:
            return ""

    def _android_overlay_kind(self, page_source: str) -> str:
        """识别遮挡应用输入区的系统浮层类型；无遮挡返回空串。

        只认两类确定会吞掉应用窗口的浮层，不做“应用包名不在 XML 里就算被
        遮挡”的泛化判断：授权弹窗、相册选择器、分享面板同样不含应用包名，
        但它们往往是用例要交互的目标，误关会直接破坏用例。
        """
        source = str(page_source or "")
        lowered = source.lower()
        if self._ANDROID_AUTOFILL_RESOURCE_PREFIX in lowered:
            return "自动填充候选浮层"
        app_package = self._android_app_package()
        autofill_resources = re.findall(
            r'resource-id=["\']([^"\']*autofill[^"\']*)["\']',
            lowered,
        )
        source_packages = re.findall(
            r'package=["\']([^"\']+)["\']', lowered
        )
        vendor_system_only = bool(source_packages) and all(
            any(
                package == prefix or package.startswith(prefix)
                for prefix in self._ANDROID_SYSTEM_PACKAGE_PREFIXES
            )
            for package in source_packages
        )
        if (
            autofill_resources
            and app_package
            and app_package.lower() not in lowered
            and vendor_system_only
        ):
            return "自动填充候选浮层"
        if (
            self._ANDROID_SMS_OVERLAY_PACKAGE in lowered
            and app_package
            and app_package.lower() not in lowered
            and any(
                marker in lowered
                for marker in self._ANDROID_SMS_OVERLAY_TEXT_MARKERS
            )
        ):
            return "短信验证码读取浮层"
        return ""

    def _dismiss_android_overlay_once(self, page_source: str) -> None:
        """先点浮层自带的取消按钮，再退回返回键。"""
        for text in self._ANDROID_OVERLAY_CANCEL_TEXTS:
            if text not in page_source.lower() and text not in page_source:
                continue
            try:
                button = self.driver.find_element(
                    AppiumBy.XPATH,
                    f"//*[@clickable='true'][translate(@text,"
                    f"'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz')"
                    f"={self._xpath_literal(text.lower())}]",
                )
            except Exception:
                continue
            try:
                button.click()
                return
            except Exception:
                break
        try:
            self.driver.back()
        except Exception as exc:
            self.logger.warning(f"关闭 Android 系统浮层的返回键操作失败: {exc}")

    def dismiss_android_autofill_overlay(self, page_source: str = "") -> str:
        """关闭遮挡应用输入区的 Android 系统浮层，返回恢复后的应用页面 XML。

        覆盖两类浮层：系统自动填充候选（``android:id/autofill_dataset_picker``）
        与短信验证码读取提示（GMS 浮层，实测 page source 只剩“正在等待接收短信”
        和取消按钮）。两者都会让应用自身的输入框从 XML 里消失，不清理就把 AI
        逼到容器定位器上，输入结果也无法校验。
        """
        if (
            not self.driver
            or self.device.get("platform", "android").lower() != "android"
            or getattr(self, "current_context_type", "native") == "webview"
            or is_web_snapshot_xml(page_source)
        ):
            return page_source
        current_source = page_source or self.get_page_source()
        # 权限页和自动填充浮层都可能在应用启动后异步出现；先处理权限页，
        # 再继续既有的自动填充/短信浮层识别。
        current_source = self.dismiss_android_permission_dialogs(current_source)
        overlay_kind = self._android_overlay_kind(current_source)
        if not overlay_kind:
            return current_source

        self.logger.info(f"检测到 Android {overlay_kind}，关闭后重新获取应用页面")
        deadline = time.monotonic() + 6.0
        while time.monotonic() < deadline:
            self._dismiss_android_overlay_once(current_source)
            time.sleep(0.4)
            current_source = self.get_page_source()
            if not self._android_overlay_kind(current_source):
                self.logger.info(f"Android {overlay_kind}已关闭")
                return current_source
        # 关不掉时不再抛错：短信浮层会在等待短信期间反复出现，抛错只会把一个
        # 还能靠焦点输入完成的步骤直接判死。留下告警，把最新 XML 交给上层。
        self.logger.warning(f"Android {overlay_kind}未能关闭，应用页面可能仍被遮挡")
        return current_source

    def _recover_android_system_overlay(
        self, force: bool = False, extended: bool = False
    ) -> bool:
        """供元素等待调用的轻量恢复入口。

        只在 Android 元素查找失败后触发，并按实例节流，避免正常页面加载期间
        每次轮询都获取完整 XML。返回 True 表示确实识别到系统遮挡并执行过恢复。
        """
        if not self.driver or not self._is_android_platform():
            return False
        now = time.monotonic()
        last_check = float(getattr(self, "_last_android_overlay_check", 0.0) or 0.0)
        if (
            not force
            and now - last_check < self._ANDROID_OVERLAY_CHECK_INTERVAL_SECONDS
        ):
            return False
        self._last_android_overlay_check = now
        overlay_kind = self._probe_android_overlay_kind(extended=extended)
        if not overlay_kind:
            return False
        foreground_package = self._android_foreground_package()
        app_package = self._android_app_package().lower()
        if foreground_package:
            # Autofill UI 取得窗口焦点时 current_package 仍可能是底层 APP，
            # 因此这里只排除明确跳到其他第三方应用的情况。
            if (
                foreground_package != app_package
                and not self._is_android_system_package(foreground_package)
            ):
                # 第三方应用/选择器可能是用例目标，不能当成遮挡自动返回。
                return False
        self.logger.info(f"检测到 Android {overlay_kind}，关闭后恢复应用元素树")
        deadline = time.monotonic() + 6.0
        while time.monotonic() < deadline:
            current_kind = self._probe_android_overlay_kind(extended=extended)
            if not current_kind:
                self.logger.info(f"Android {overlay_kind}已关闭")
                return True
            try:
                self.driver.back()
            except Exception as exc:
                self.logger.debug(f"关闭 Android 系统遮挡失败（继续重试）: {exc}")
            time.sleep(0.4)
        self.logger.warning(f"Android {overlay_kind}未能关闭，应用页面可能仍被遮挡")
        return True
    
    def swipe(
        self,
        start_x: float,
        start_y: float,
        end_x: float,
        end_y: float,
        duration_ms: int = 500,
        allow_reconnect: bool = True,
    ):
        if not self.driver or not self.screen_size:
            raise RuntimeError("Driver session not started")

        try:
            try:
                window_size = self.driver.get_window_size()
                width = int(window_size["width"])
                height = int(window_size["height"])
                self.screen_size = (width, height)
            except Exception:
                width, height = self.screen_size

            # 先计算原始位移（不夹紧），保留真实的滑动距离
            raw_start_x = int(start_x * width)
            raw_start_y = int(start_y * height)
            raw_end_x   = int(end_x * width)
            raw_end_y   = int(end_y * height)
            delta_x = raw_end_x - raw_start_x
            delta_y = raw_end_y - raw_start_y

            # 安全边距：距屏幕边缘至少 4%，避免触发系统手势（下拉通知栏/返回等）
            margin_x = max(int(width * 0.04), 20)
            margin_y = max(int(height * 0.04), 20)
            max_delta_x = max(width - 2 * margin_x, 1)
            max_delta_y = max(height - 2 * margin_y, 1)
            if abs(delta_x) > max_delta_x or abs(delta_y) > max_delta_y:
                self.logger.warning(
                    "滑动距离超过单次安全区，建议由执行层拆分: "
                    f"delta=({delta_x},{delta_y}), max=({max_delta_x},{max_delta_y})"
                )

            # 根据位移方向，确定起点和终点各自的安全范围，然后反推起点
            # 目标：保持 delta 不变，同时让起点和终点都落在安全区内
            if delta_y < 0:  # 向上滑：起点在下方，终点在上方
                safe_start_y = min(raw_start_y, height - margin_y)
                safe_end_y   = safe_start_y + delta_y          # 保持距离
                if safe_end_y < margin_y:                       # 终点超出上边界
                    safe_end_y   = margin_y
                    safe_start_y = safe_end_y - delta_y         # 反推起点
            elif delta_y > 0:  # 向下滑：起点在上方，终点在下方
                safe_start_y = max(raw_start_y, margin_y)
                safe_end_y   = safe_start_y + delta_y
                if safe_end_y > height - margin_y:
                    safe_end_y   = height - margin_y
                    safe_start_y = safe_end_y - delta_y
            else:
                safe_start_y = min(max(raw_start_y, margin_y), height - margin_y)
                safe_end_y   = safe_start_y  # 无垂直位移

            if delta_x < 0:  # 向左滑
                safe_start_x = min(raw_start_x, width - margin_x)
                safe_end_x   = safe_start_x + delta_x
                if safe_end_x < margin_x:
                    safe_end_x   = margin_x
                    safe_start_x = safe_end_x - delta_x
            elif delta_x > 0:  # 向右滑
                safe_start_x = max(raw_start_x, margin_x)
                safe_end_x   = safe_start_x + delta_x
                if safe_end_x > width - margin_x:
                    safe_end_x   = width - margin_x
                    safe_start_x = safe_end_x - delta_x
            else:
                safe_start_x = min(max(raw_start_x, margin_x), width - margin_x)
                safe_end_x   = safe_start_x

            abs_start_x = int(safe_start_x)
            abs_start_y = int(safe_start_y)
            abs_end_x   = int(safe_end_x)
            abs_end_y   = int(safe_end_y)
            self.logger.info(
                "滑动坐标: "
                f"ratio=({start_x:.3f},{start_y:.3f})->({end_x:.3f},{end_y:.3f}), "
                f"px=({abs_start_x},{abs_start_y})->({abs_end_x},{abs_end_y}), "
                f"delta=({abs_end_x - abs_start_x},{abs_end_y - abs_start_y}), "
                f"screen=({width}x{height})"
            )

            if self._is_android_platform():
                # Android 使用 dragGesture：无惯性，手指抬起即停，位置精确可控
                try:
                    gesture_distance = (
                        (abs_end_x - abs_start_x) ** 2 + (abs_end_y - abs_start_y) ** 2
                    ) ** 0.5
                    self.driver.execute_script("mobile: dragGesture", {
                        "startX": abs_start_x,
                        "startY": abs_start_y,
                        "endX": abs_end_x,
                        "endY": abs_end_y,
                        "speed": max(int(gesture_distance / (duration_ms / 1000.0)), 100) if duration_ms > 0 else 3000,
                    })
                    return
                except Exception as drag_error:
                    self.logger.warning(f"Android dragGesture 滑动失败，降级 driver.swipe: {drag_error}")

            self.driver.swipe(abs_start_x, abs_start_y, abs_end_x, abs_end_y, duration_ms)
        except Exception as e:
            if allow_reconnect:
                return self._retry_after_uia2_recovery(
                    e,
                    "滑动",
                    lambda: self.swipe(
                        start_x,
                        start_y,
                        end_x,
                        end_y,
                        duration_ms=duration_ms,
                        allow_reconnect=False,
                    ),
                )
            raise
    
    def swipe_direction(self, direction: str, duration_ms: int = 500):
        directions = {
            "up": (0.5, 0.8, 0.5, 0.2),
            "down": (0.5, 0.2, 0.5, 0.8),
            "left": (0.8, 0.5, 0.2, 0.5),
            "right": (0.2, 0.5, 0.8, 0.5)
        }
        
        coords = directions.get(direction.lower())
        if not coords:
            raise ValueError(f"Invalid swipe direction: {direction}")
        
        self.swipe(*coords, duration_ms)
    
    def long_press(
        self,
        strategy: str,
        value: str,
        duration_ms: int = 1000,
        timeout: int = 10,
        allow_reconnect: bool = True,
    ):
        try:
            try:
                element = self.find_element(strategy, value, timeout, condition="clickable")
            except Exception:
                element = self.find_element(strategy, value, 3, condition="presence")
            
            from appium.webdriver.common.touch_action import TouchAction
            action = TouchAction(self.driver)
            action.long_press(element, duration=duration_ms).release().perform()
        except Exception as e:
            if allow_reconnect:
                return self._retry_after_uia2_recovery(
                    e,
                    "长按元素",
                    lambda: self.long_press(
                        strategy,
                        value,
                        duration_ms=duration_ms,
                        timeout=timeout,
                        allow_reconnect=False,
                    ),
                )
            raise
    
    def long_press_at(self, x: float, y: float, duration_ms: int = 1000, allow_reconnect: bool = True):
        if not self.driver or not self.screen_size:
            raise RuntimeError("Driver session not started")

        try:
            abs_x = int(x * self.screen_size[0])
            abs_y = int(y * self.screen_size[1])
            
            from appium.webdriver.common.touch_action import TouchAction
            action = TouchAction(self.driver)
            action.long_press(x=abs_x, y=abs_y, duration=duration_ms).release().perform()
        except Exception as e:
            if allow_reconnect:
                return self._retry_after_uia2_recovery(
                    e,
                    "坐标长按",
                    lambda: self.long_press_at(
                        x,
                        y,
                        duration_ms=duration_ms,
                        allow_reconnect=False,
                    ),
                )
            raise
    
    def wait(self, seconds: float):
        time.sleep(seconds)
    
    def is_element_present(self, strategy: str, value: str, timeout: int = 3) -> bool:
        try:
            self.find_element(strategy, value, timeout, condition="presence")
            return True
        except NoSuchElementException:
            return False
    
    def get_element_text(self, strategy: str, value: str, timeout: int = 10) -> str:
        element = self.find_element(strategy, value, timeout, condition="presence")
        return element.text
    
    def get_element_attribute(self, strategy: str, value: str, attribute: str, timeout: int = 10) -> str:
        element = self.find_element(strategy, value, timeout, condition="presence")
        return element.get_attribute(attribute)
    
    def is_element_visible(self, strategy: str, value: str, timeout: int = 10) -> bool:
        try:
            element = self.find_element(strategy, value, timeout)
            return element.is_displayed()
        except NoSuchElementException:
            return False
        except Exception:
            return False
    
    def is_element_enabled(self, strategy: str, value: str, timeout: int = 10) -> bool:
        try:
            element = self.find_element(strategy, value, timeout)
            return element.is_enabled()
        except NoSuchElementException:
            return False
        except Exception:
            return False
    
    def wait_for_toast(self, text: str, timeout: int = 5) -> bool:
        if not self.driver:
            raise RuntimeError("Driver session not started")
        
        platform = self.device.get("platform", "android").lower()
        
        if platform == "android":
            try:
                toast_xpath = f"//*[contains(@text, '{text}')]"
                wait = WebDriverWait(self.driver, timeout)
                wait.until(EC.presence_of_element_located((AppiumBy.XPATH, toast_xpath)))
                return True
            except TimeoutException:
                return False
        else:
            end_time = time.time() + timeout
            while time.time() < end_time:
                page_source = self.get_page_source()
                if text in page_source:
                    return True
                time.sleep(0.5)
            return False
    
    def wait_for_element(self, strategy: str, value: str, timeout: int = 10, condition: str = "presence") -> bool:
        if not self.driver:
            raise RuntimeError("Driver session not started")
        
        by = self._resolve_by(strategy)

        try:
            wait = WebDriverWait(self.driver, timeout)
            if condition == "visible":
                wait.until(EC.visibility_of_element_located((by, value)))
            elif condition == "clickable":
                wait.until(EC.element_to_be_clickable((by, value)))
            else:
                wait.until(EC.presence_of_element_located((by, value)))
            return True
        except TimeoutException:
            return False
    
    def wait_for_page_contains_text(self, text: str, timeout: int = 5) -> bool:
        """
        等待页面包含指定文本（使用Appium的WebDriverWait）
        
        Args:
            text: 期望的文本内容
            timeout: 超时时间（秒）
            
        Returns:
            是否找到文本
        """
        if not self.driver:
            raise RuntimeError("Driver session not started")
        
        def page_contains_text(driver):
            page_source = driver.page_source
            return text in page_source
        
        try:
            wait = WebDriverWait(self.driver, timeout, poll_frequency=0.5)
            wait.until(page_contains_text)
            return True
        except TimeoutException:
            return False
    
    def wait_for_any_text(self, texts: list, timeout: int = 5) -> str:
        """
        等待页面包含任意一个指定文本（使用Appium的WebDriverWait）
        
        Args:
            texts: 期望的文本列表
            timeout: 超时时间（秒）
            
        Returns:
            找到的文本，如果超时返回空字符串
        """
        if not self.driver:
            raise RuntimeError("Driver session not started")
        
        found_text = ""
        
        def page_contains_any_text(driver):
            nonlocal found_text
            page_source = driver.page_source
            for t in texts:
                if t and t in page_source:
                    found_text = t
                    return True
            return False
        
        try:
            wait = WebDriverWait(self.driver, timeout, poll_frequency=0.5)
            wait.until(page_contains_any_text)
            return found_text
        except TimeoutException:
            return ""
    
    def is_app_installed(self, package_name: str) -> bool:
        """
        检查应用是否已安装
        
        Args:
            package_name: 包名（Android）或 Bundle ID（iOS）
            
        Returns:
            是否已安装
        """
        platform = self.device.get("platform", "android").lower()
        
        try:
            if platform == "android":
                return self._is_app_installed_android(package_name)
            else:
                return self._is_app_installed_ios(package_name)
        except Exception:
            return False
    
    def install_app(self, app_path: str) -> bool:
        """
        安装应用
        
        Args:
            app_path: 安装包本地路径
            
        Returns:
            是否安装成功
        """
        platform = self.device.get("platform", "android").lower()
        
        try:
            if platform == "android":
                return self._install_android(app_path)
            else:
                return self._install_ios(app_path)
        except Exception as e:
            raise Exception(f"安装应用失败: {e}")
    
    def uninstall_app(self, package_name: str) -> bool:
        """
        卸载应用

        Args:
            package_name: 包名（Android）或 Bundle ID（iOS）

        Returns:
            是否卸载成功
        """
        platform = self.device.get("platform", "android").lower()

        try:
            if platform == "android":
                return self._uninstall_android(package_name)
            else:
                return self._uninstall_ios(package_name)
        except Exception as e:
            raise Exception(f"卸载应用失败: {e}")

    def recover_ios_foreground_app(self, bundle_id: str) -> bool:
        """iOS launchApp 后仍停在 SpringBoard 时重建会话并只重试一次启动。

        这是不同于 session 创建失败的恢复分支：WDA session 可以正常建立，但
        其 launchApp 命令未真正切换前台。释放端口、重建运行会话后再启动，
        既清除失效 WDA 代理，又避免业务步骤阶段无界重试。
        """
        if self.device.get("platform", "").lower() != "ios":
            return False
        try:
            self.logger.warning(
                "⚠️ iOS launchApp 后未进入前台，重建 WDA 运行会话并重试一次"
            )
            self.stop_session()
            self.start_session()
            return self.launch_app(bundle_id)
        except Exception as exc:
            self.logger.error(f"iOS 前台恢复失败: {exc}")
            return False

    def _ios_system_alert_buttons(self) -> list:
        """读取 SpringBoard 级 iOS alert 的按钮；没有系统 alert 返回空列表。"""
        try:
            buttons = self.driver.execute_script("mobile: alert", {"action": "getButtons"})
        except Exception:
            return []
        return [str(button) for button in (buttons or []) if str(button).strip()]

    def launch_app(self, bundle_id: str) -> bool:
        """显式启动应用并确认已进入前台，适用于 autoLaunch=False 会话。"""
        if not self.driver or not bundle_id:
            self.logger.warning("启动应用失败：Driver 会话或 bundle_id 不存在")
            return False
        platform = self.device.get("platform", "android").lower()
        try:
            if platform == "android":
                package_name = bundle_id.split("/", 1)[0]
                self.driver.activate_app(package_name)
                self.dismiss_android_permission_dialogs(max_wait=3.0)
                deadline = time.monotonic() + 8
                while time.monotonic() < deadline:
                    try:
                        if str(self.driver.current_package or "").lower() == package_name.lower():
                            return True
                    except Exception:
                        pass
                    time.sleep(0.3)
                return False
            self._activate_ios_app(bundle_id)
            deadline = time.monotonic() + 8
            last_active = None
            while time.monotonic() < deadline:
                try:
                    active_info = self.driver.execute_script("mobile: activeAppInfo") or {}
                    last_active = str(
                        active_info.get("bundleId")
                        or active_info.get("bundleID")
                        or active_info.get("bundle_id")
                        or ""
                    ).strip().lower()
                    if last_active == bundle_id.lower():
                        return True
                    # 新装应用首次启动时，ATT/通知/蜂窝网络等系统授权由
                    # SpringBoard 承载，activeAppInfo 因此是 SpringBoard。这不是
                    # launchApp 失败；让配置中的“处理权限弹窗”步骤接手，而不是
                    # 重建 WDA 后重复启动、最终误报前台失败。
                    if last_active == "com.apple.springboard":
                        buttons = self._ios_system_alert_buttons()
                        if buttons:
                            self.logger.info(
                                "iOS 启动后检测到系统授权弹窗，交由后续权限前置处理: %s",
                                buttons,
                            )
                            return True
                    # activeAppInfo 明确显示非目标 App，且没有系统 alert 时，
                    # 再尝试激活目标 App。
                except Exception:
                    # 老版本 WDA 不支持 activeAppInfo 时，再退回 queryAppState；
                    # 但只有 queryAppState=4 才允许继续，不把查询异常当成功。
                    try:
                        state = int(self.driver.query_app_state(bundle_id))
                        if state == 4:
                            return True
                    except Exception:
                        pass
                time.sleep(0.3)
            self.logger.error(
                f"iOS 应用未确认进入前台: expected={bundle_id}, active={last_active}"
            )
            return False
        except Exception as exc:
            self.logger.error(f"启动应用失败: {bundle_id}: {exc}")
            return False

    def restart_app(self, bundle_id: str) -> bool:
        """
        重启应用（终止后重新启动）

        Args:
            bundle_id: 包名（Android）或 Bundle ID（iOS）

        Returns:
            是否重启成功
        """
        platform = self.device.get("platform", "android").lower()

        if not self.driver:
            self.logger.warning("重启应用失败：Appium 会话未启动或已被清理")
            return False

        try:
            if platform == "android":
                package_name = bundle_id.split("/", 1)[0]
                self.logger.info(f"🔄 重启 Android 应用: {package_name}")
                self._terminate_android_app(package_name)
                import time; time.sleep(1)
                self.driver.activate_app(package_name)
                self.dismiss_android_permission_dialogs(max_wait=3.0)
                self.logger.info(f"✅ Android 应用已重启: {package_name}")
            else:
                self.logger.info(f"🔄 重启 iOS 应用: {bundle_id}")
                self._terminate_ios_app(bundle_id)
                import time; time.sleep(1)
                self._activate_ios_app(bundle_id)
                self.logger.info(f"✅ iOS 应用已重启: {bundle_id}")
            return True
        except Exception as e:
            self.logger.error(f"重启应用失败: {e}")
            return False

    def _terminate_android_app(self, package_name: str) -> None:
        """终止 Android 应用，Appium 超时时通过 device_agent force-stop 兜底。"""
        try:
            self.driver.execute_script(
                "mobile: terminateApp",
                {"appId": package_name, "timeout": 5000}
            )
            return
        except Exception as e:
            error_text = str(e)
            self.logger.warning(f"Appium terminateApp 失败，改用 device_agent force-stop: {error_text}")
            self.adb_shell(f"am force-stop {package_name}", timeout=10)

    def _terminate_ios_app(self, bundle_id: str) -> None:
        """终止 iOS 应用，terminate 抖动时不中断后续启动。"""
        try:
            self.driver.execute_script(
                "mobile: terminateApp",
                {"bundleId": bundle_id, "timeout": 5000}
            )
        except Exception as e:
            self.logger.warning(f"iOS terminateApp 失败，继续尝试重新启动: {e}")

    def _activate_ios_app(self, bundle_id: str) -> None:
        """启动 iOS 应用，优先 mobile: launchApp，失败后回退 activate_app。"""
        try:
            self.driver.execute_script(
                "mobile: launchApp",
                {"bundleId": bundle_id}
            )
        except Exception as e:
            self.logger.warning(f"iOS launchApp 失败，回退 activate_app: {e}")
            self.driver.activate_app(bundle_id)

    def _is_app_installed_android(self, package_name: str) -> bool:
        """Android 检查应用安装 - 通过 Appium 远程 API"""
        if not self.driver:
            self.logger.warning("Appium 会话未启动，无法检查应用安装状态")
            return False
        
        try:
            return self.driver.is_app_installed(package_name)
        except Exception as e:
            self.logger.warning(f"检查应用安装状态失败: {e}")
            return False

    def _is_app_installed_ios(self, bundle_id: str) -> bool:
        """iOS 检查应用安装 - 通过 Appium 远程 API"""
        if not self.driver:
            self.logger.warning("Appium 会话未启动，无法检查应用安装状态")
            return False
        
        try:
            return self.driver.is_app_installed(bundle_id)
        except Exception as e:
            self.logger.warning(f"检查应用安装状态失败: {e}")
            return False
    
    def _install_android(self, apk_path: str) -> bool:
        """Android 安装 - 通过 Appium 远程 API
        
        支持本地路径和远程 URL：
        - 本地路径：Appium 服务器会从指定路径读取
        - 远程 URL：Appium 服务器会自动下载安装
        """
        if not self.driver:
            raise ValueError("Appium 会话未启动，无法安装应用")
        
        udid = self.device.get("udid", "")
        agent_url = self._get_agent_base_url()
        
        # 安装前启动后台监控线程，自动处理 USB安装确认弹窗
        # 部分 vivo/OPPO 品牌即使预配置了 verifier_verify_adb_installs=0 仍会弹出
        stop_event, monitor_thread = self._dismiss_usb_install_dialog(
            udid=udid,
            agent_url=agent_url,
            max_wait=120,      # APK 安装最长 2 分钟
            poll_interval=1.5,
        )
        
        try:
            self.logger.info(f"通过 Appium 安装 APK: {apk_path}")
            self.driver.install_app(apk_path)
            self.logger.info("APK 安装成功")
            # 安装完成后通过 ADB pm grant 批量授予危险权限
            package_name = self.app_info.get("bundle_id", "").split("/")[0]
            if package_name:
                self._grant_android_permissions(package_name)
            return True
        except Exception as e:
            raise Exception(f"Appium 安装 APK 失败: {e}")
        finally:
            # 立即停止监控线程，不再空跑
            if stop_event:
                stop_event.set()
            self.logger.debug("📦 APK 安装流程结束，已通知监控线程退出")

    
    def _uninstall_android(self, package_name: str) -> bool:
        """Android 卸载 - 通过 Appium 远程 API"""
        if not self.driver:
            raise ValueError("Appium 会话未启动，无法卸载应用")
        
        try:
            self.logger.info(f"通过 Appium 卸载应用: {package_name}")
            self.driver.remove_app(package_name)
            self.logger.info("应用卸载成功")
            return True
        except Exception as e:
            # 应用可能不存在，也视为成功
            error_msg = str(e).lower()
            if "not installed" in error_msg or "unknown package" in error_msg:
                self.logger.info(f"应用不存在，跳过卸载: {package_name}")
                return True
            raise Exception(f"Appium 卸载应用失败: {e}")
    
    def _install_ios(self, ipa_path: str) -> bool:
        """iOS 安装 - 通过 Appium 远程 API
        
        支持本地路径和远程 URL：
        - 本地路径：Appium 服务器会从指定路径读取
        - 远程 URL：Appium 服务器会自动下载安装
        
        注意：远程 Appium 服务器需要有 ideviceinstaller 或使用 XCUITest 的 mobile:installApp
        """
        if not self.driver:
            raise ValueError("Appium 会话未启动，无法安装应用")
        
        try:
            self.logger.info(f"通过 Appium 安装 IPA: {ipa_path}")
            self.driver.install_app(ipa_path)
            self.logger.info("IPA 安装成功")
            return True
        except Exception as e:
            raise Exception(f"Appium 安装 IPA 失败: {e}")
    
    def _uninstall_ios(self, bundle_id: str) -> bool:
        """iOS 卸载 - 通过 Appium 远程 API"""
        if not self.driver:
            raise ValueError("Appium 会话未启动，无法卸载应用")
        
        try:
            self.logger.info(f"通过 Appium 卸载应用: {bundle_id}")
            self.driver.remove_app(bundle_id)
            self.logger.info("应用卸载成功")
            return True
        except Exception as e:
            # 应用可能不存在，也视为成功
            error_msg = str(e).lower()
            if "not installed" in error_msg or "unknown" in error_msg:
                self.logger.info(f"应用不存在，跳过卸载: {bundle_id}")
                return True
            raise Exception(f"Appium 卸载应用失败: {e}")

    def _grant_android_permissions(self, package_name: str):
        """通过 ADB pm grant 批量授予 Android 应用危险权限。

        autoGrantPermissions=true 处理会话启动时的弹窗，
        本方法补充授予 Android 13+ 新增的通知权限等在启动前无法弹出的权限。

        Args:
            package_name: 应用包名，如 com.example.app
        """
        import requests as _requests

        udid = self.device.get("udid", "")
        if not udid or not package_name:
            return

        # 常见危险权限清单（Android 6+ runtime permissions）
        PERMISSIONS = [
            # 通知（Android 13+，低版本 pm grant 会静默失败，不影响）
            "android.permission.POST_NOTIFICATIONS",
            # 定位
            "android.permission.ACCESS_FINE_LOCATION",
            "android.permission.ACCESS_COARSE_LOCATION",
            # 相机 / 麦克风
            "android.permission.CAMERA",
            "android.permission.RECORD_AUDIO",
            # 通讯录
            "android.permission.READ_CONTACTS",
            "android.permission.WRITE_CONTACTS",
            # 电话状态
            "android.permission.READ_PHONE_STATE",
            # 存储（Android 12 及以下）
            "android.permission.READ_EXTERNAL_STORAGE",
            "android.permission.WRITE_EXTERNAL_STORAGE",
            # 存储（Android 13+ 分类权限）
            "android.permission.READ_MEDIA_IMAGES",
            "android.permission.READ_MEDIA_VIDEO",
            "android.permission.READ_MEDIA_AUDIO",
        ]

        agent_url = self._get_agent_base_url()
        session = _requests.Session()
        session.trust_env = False

        self.logger.info(f"🔑 [Android] 开始为 {package_name} 批量授予系统权限...")
        granted, skipped = 0, 0
        for perm in PERMISSIONS:
            cmd = f"pm grant {package_name} {perm}"
            try:
                resp = session.post(
                    f"{agent_url}/adb/shell",
                    json={"udid": udid, "command": cmd},
                    timeout=8,
                )
                if resp.status_code == 200:
                    output = resp.json().get("output", "").strip()
                    if not output:  # pm grant 成功时无输出
                        self.logger.debug(f"  ✓ 已授权: {perm.split('.')[-1]}")
                        granted += 1
                    else:
                        self.logger.debug(f"  - 跳过: {perm.split('.')[-1]} ({output[:60]})")
                        skipped += 1
            except Exception as e:
                self.logger.debug(f"  授权请求失败（忽略）: {perm} - {e}")
                skipped += 1

        self.logger.info(f"🔑 [Android] 权限授予完成: 成功 {granted} 个，跳过 {skipped} 个")

    def _grant_ios_permissions(self, bundle_id: str):
        """通过 mobile:setPermissions 为 iOS 应用预授权。

        - Simulator：完全生效，无需手动点击弹窗
        - 真机：部分生效（依赖 Appium 版本和 iOS 版本）；
          其余权限由 autoAcceptAlerts=true 在运行时自动处理

        Args:
            bundle_id: 应用 Bundle ID，如 com.example.app
        """
        if not self.driver:
            return

        # 预授权权限表（值为 'yes'=允许 / 'no'=拒绝 / 'unset'=重置）
        PERMISSIONS = {
            "notifications": "yes",
            "location": "always",       # 'always' / 'inuse' / 'never'
            "camera": "yes",
            "microphone": "yes",
            "contacts": "yes",
            "photos": "yes",
            "medialibrary": "yes",
            "motion": "yes",
        }

        self.logger.info(f"🔑 [iOS] 开始为 {bundle_id} 预授权系统权限（mobile:setPermissions）...")
        try:
            self.driver.execute_script(
                "mobile: setPermissions",
                {"bundleId": bundle_id, "permissions": PERMISSIONS}
            )
            self.logger.info(f"🔑 [iOS] 权限预授权完成: {list(PERMISSIONS.keys())}")
        except Exception as e:
            # 真机上此命令可能不支持，降级为 autoAcceptAlerts 运行时处理，不影响流程
            self.logger.debug(
                f"🔑 [iOS] mobile:setPermissions 不可用（真机限制，将由 autoAcceptAlerts 运行时处理）: {e}"
            )
