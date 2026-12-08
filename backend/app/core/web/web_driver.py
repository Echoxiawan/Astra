"""独立 WebUI 驱动（基于 Playwright Sync API）。

完全独立于移动端 AppDriver，不继承或耦合任何 Appium / ADB / WDA 逻辑。
支持：
1. 远程 Playwright Server 模式（``ws://...`` 连接独立容器）；
2. 本地浏览器直启模式（开发调试或裸机部署）；
3. Desktop 与 Mobile H5 视口模拟（viewport / UA / has_touch / is_mobile）；
4. 套件级登录态复用（``storage_state`` 读写）；
5. 多 Tab 自动追踪与浏览器原生 dialog 处理；
6. 鸭子类型提供 ``get_screenshot_as_bytes()``，零改造复用 ``AssertionExecutor``。
"""

import os
import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.config import settings
from app.core.logger import get_logger
from app.core.web.dom_snapshot import PLAYWRIGHT_DOM_SNAPSHOT_JS
from app.core.web.dom_wait import wait_for_web_page_ready

logger = get_logger()


DEFAULT_WEB_VIEWPORT = {"width": 1440, "height": 900}


class WebDriver:
    """独立 Playwright Sync 浏览器会话管理器。"""

    def __init__(
        self,
        device: Dict[str, Any],
        app_info: Dict[str, Any],
        device_logger=None,
    ):
        self.device = device or {}
        self.app_info = app_info or {}
        self.logger = device_logger if device_logger is not None else logger

        self._playwright = None
        self._browser = None
        self._context = None
        self._pages: List[Any] = []
        self._active_page = None
        self.active_frame_selector: Optional[str] = None
        self.last_dialog_message: Optional[str] = None

    @property
    def page(self):
        """当前活跃的 Playwright Page 对象。"""
        if self._active_page is None:
            raise RuntimeError("WebDriver 会话尚未启动")
        return self._active_page

    @property
    def pages(self) -> List[Any]:
        return [p for p in self._pages if not p.is_closed()]

    @property
    def browser_config(self) -> Dict[str, Any]:
        raw = self.device.get("browser_config")
        return dict(raw) if isinstance(raw, dict) else {}

    def _resolve_ws_endpoint(self) -> str:
        cfg = self.browser_config
        ws = str(cfg.get("ws_endpoint") or "").strip()
        if not ws:
            server_url = str(self.device.get("appium_server_url") or "").strip()
            if server_url.startswith(("ws://", "wss://")):
                ws = server_url
        if not ws:
            ws = str(getattr(settings, "PLAYWRIGHT_SERVER_URL", "") or "").strip()
        return ws

    def _build_context_options(
        self, storage_state: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        cfg = self.browser_config
        viewport = cfg.get("viewport") or DEFAULT_WEB_VIEWPORT
        opts: Dict[str, Any] = {
            "viewport": {
                "width": int(viewport.get("width") or 1440),
                "height": int(viewport.get("height") or 900),
            },
            "ignore_https_errors": bool(cfg.get("ignore_https_errors", True)),
        }
        if cfg.get("device_scale_factor"):
            opts["device_scale_factor"] = float(cfg["device_scale_factor"])
        if cfg.get("user_agent"):
            opts["user_agent"] = str(cfg["user_agent"])
        if cfg.get("is_mobile"):
            opts["is_mobile"] = True
            opts["has_touch"] = bool(cfg.get("has_touch", True))
        elif cfg.get("has_touch"):
            opts["has_touch"] = True
        if cfg.get("locale"):
            opts["locale"] = str(cfg["locale"])
        if storage_state:
            opts["storage_state"] = storage_state
        return opts

    def _attach_page_listeners(self, page) -> None:
        if page not in self._pages:
            self._pages.append(page)

        def _on_dialog(dialog):
            self.last_dialog_message = dialog.message
            self.logger.info(
                f"🔔 捕获浏览器原生弹窗 ({dialog.type}): {dialog.message}，自动接受"
            )
            try:
                dialog.accept()
            except Exception:
                pass

        def _on_close(_closed_page):
            self._pages = [p for p in self._pages if not p.is_closed()]
            if self._active_page is _closed_page:
                self._active_page = self._pages[-1] if self._pages else None
                self.active_frame_selector = None

        page.on("dialog", _on_dialog)
        page.on("close", _on_close)

    def start_session(
        self,
        entry_url: Optional[str] = None,
        storage_state: Optional[Dict[str, Any]] = None,
    ):
        """启动 Playwright 浏览器会话，并可选导航到入口 URL。"""
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as exc:
            raise RuntimeError(
                "未安装 playwright 依赖，请先执行 `pip install playwright`"
            ) from exc

        cfg = self.browser_config
        browser_name = str(cfg.get("browser") or "chromium").strip().lower()
        if browser_name not in {"chromium", "firefox", "webkit"}:
            browser_name = "chromium"
        headless = bool(cfg.get("headless", True))
        ws_endpoint = self._resolve_ws_endpoint()

        self._playwright = sync_playwright().start()
        browser_type = getattr(self._playwright, browser_name)

        try:
            if ws_endpoint:
                self.logger.info(
                    f"🌐 连接远程 Playwright Server ({browser_name}): {ws_endpoint}"
                )
                self._browser = browser_type.connect(ws_endpoint, timeout=30000)
            else:
                self.logger.info(
                    f"🌐 本地启动浏览器 ({browser_name}, headless={headless})"
                )
                launch_args = ["--no-sandbox", "--disable-dev-shm-usage"] if browser_name == "chromium" else []
                launch_kwargs: Dict[str, Any] = {"headless": headless, "args": launch_args}
                if cfg.get("channel"):
                    launch_kwargs["channel"] = str(cfg["channel"])
                if cfg.get("executable_path"):
                    launch_kwargs["executable_path"] = str(cfg["executable_path"])
                self._browser = browser_type.launch(**launch_kwargs)

            ctx_opts = self._build_context_options(storage_state=storage_state)
            self._context = self._browser.new_context(**ctx_opts)

            def _on_new_page(new_page):
                # Playwright 同步回调中不要阻塞调用 wait_for_load_state，仅切换指针与注册监听
                self._attach_page_listeners(new_page)
                self._active_page = new_page
                self.active_frame_selector = None
                self.logger.info(f"📑 检测到新标签页打开，自动切换焦点: {new_page.url}")

            self._context.on("page", _on_new_page)

            page = self._context.new_page()
            self._attach_page_listeners(page)
            self._active_page = page
            self.active_frame_selector = None

            target_url = str(entry_url or self.app_info.get("entry_url") or self.app_info.get("bundle_id") or "").strip()
            if target_url:
                self.open_url(target_url)

            return self._active_page
        except Exception:
            self.stop_session()
            raise

    def stop_session(self) -> None:
        """安全释放浏览器上下文与 Playwright 进程，绝不抛出清理异常。"""
        for obj in (self._context, self._browser, self._playwright):
            if obj is None:
                continue
            try:
                if obj is self._playwright:
                    obj.stop()
                else:
                    obj.close()
            except Exception as exc:
                self.logger.debug(f"关闭 WebDriver 资源时忽略异常: {exc}")
        self._pages = []
        self._active_page = None
        self._context = None
        self._browser = None
        self._playwright = None
        self.active_frame_selector = None

    def is_session_valid(self) -> bool:
        return bool(
            self._browser is not None
            and self._context is not None
            and self._active_page is not None
            and not self._active_page.is_closed()
        )

    def open_url(self, url: str, timeout: int = 30000) -> None:
        self.logger.info(f"🔗 导航到 URL: {url}")
        self.active_frame_selector = None
        self.page.goto(url, wait_until="domcontentloaded", timeout=timeout)

    def get_page_source(self) -> str:
        """采集当前活跃页的精简规范 XML DOM 快照。"""
        snapshot = self.page.evaluate(PLAYWRIGHT_DOM_SNAPSHOT_JS, {})
        return str(snapshot or "")

    def get_screenshot_as_bytes(self) -> bytes:
        """返回当前可视区域 PNG 截图字节，与 AssertionExecutor 完全兼容。"""
        return self.page.screenshot(type="png")

    def wait_for_page_ready(
        self,
        *,
        purpose: str = "Web 页面稳定等待",
        max_wait: float = 8.0,
        poll_interval: float = 0.4,
        min_wait: float = 0.3,
        require_interactive: bool = True,
        require_loading_clear: bool = True,
    ) -> str:
        return wait_for_web_page_ready(
            self.get_page_source,
            self.logger,
            purpose=purpose,
            max_wait=max_wait,
            poll_interval=poll_interval,
            min_wait=min_wait,
            require_interactive=require_interactive,
            require_loading_clear=require_loading_clear,
        )

    def switch_tab(
        self,
        *,
        tab_index: Optional[int] = None,
        tab_title: Optional[str] = None,
    ) -> None:
        live_pages = self.pages
        if not live_pages:
            raise RuntimeError("当前没有可切换的浏览器标签页")
        if tab_title:
            keyword = str(tab_title).strip().lower()
            for p in live_pages:
                if keyword in (p.title() or "").lower() or keyword in (p.url or "").lower():
                    self._active_page = p
                    self.active_frame_selector = None
                    p.bring_to_front()
                    return
            raise ValueError(f"未找到标题或 URL 包含 {tab_title!r} 的标签页")
        idx = int(tab_index) if tab_index is not None else -1
        if idx < -len(live_pages) or idx >= len(live_pages):
            raise ValueError(f"标签页索引越界: {idx} (总数={len(live_pages)})")
        self._active_page = live_pages[idx]
        self.active_frame_selector = None
        self._active_page.bring_to_front()

    def export_storage_state(self, state_path: str) -> str:
        """导出当前 BrowserContext 的 Cookie/LocalStorage，用于套件级前置登录态复用。"""
        if self._context is None:
            raise RuntimeError("BrowserContext 未初始化，无法导出 storage_state")
        path = Path(state_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self._context.storage_state(path=str(path))
        return str(path)

    @staticmethod
    def load_storage_state(state_path: Optional[str]) -> Optional[Dict[str, Any]]:
        if not state_path or not os.path.exists(state_path):
            return None
        try:
            with open(state_path, "r", encoding="utf-8") as fh:
                return json.load(fh)
        except Exception:
            return None
