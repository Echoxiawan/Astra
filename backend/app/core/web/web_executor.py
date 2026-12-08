"""独立 WebUI 动作执行器（基于 Playwright Locator）。

与移动端 ActionExecutor 完全解耦，专注 Web DOM 原子交互与唯一性保护。
"""

import time
from copy import deepcopy
from typing import Any, Callable, Dict, Optional

from app.core.logger import get_logger
from app.core.web.dom_validator import WEB_ACTION_SET, WEB_ELEMENT_ACTIONS

logger = get_logger()


def build_playwright_selector(strategy: str, value: str) -> str:
    """将 Astra 统一策略 (css/id/name/xpath) 转换为 Playwright 选择器。"""
    key = str(strategy or "").strip().lower()
    raw = str(value or "").strip()
    if not raw:
        raise ValueError("定位器 value 不能为空")
    if key == "css":
        return raw
    if key == "xpath":
        return raw if raw.startswith("xpath=") else f"xpath={raw}"
    if key == "id":
        escaped = raw.replace("\\", "\\\\").replace('"', '\\"')
        return f'[id="{escaped}"]'
    if key == "name":
        escaped = raw.replace("\\", "\\\\").replace('"', '\\"')
        return f'[name="{escaped}"]'
    raise ValueError(f"WebUI 不支持的定位策略: {strategy!r}")


class WebActionExecutor:
    """基于 WebDriver (Playwright) 执行结构化 AI 动作并录制 action_trace。"""

    def __init__(
        self,
        driver,
        device_info: Optional[Dict[str, Any]] = None,
        execution_logger=None,
        action_recorder: Optional[Callable[[Dict[str, Any]], None]] = None,
    ):
        self.driver = driver
        self.device_info = device_info or {}
        self.logger = execution_logger or logger
        self.action_recorder = action_recorder

    def _resolve_scope(self, frame_selector: Optional[str]):
        """返回顶层 Page 或链式同源 FrameLocator。"""
        scope = self.driver.page
        effective = frame_selector or getattr(self.driver, "active_frame_selector", None)
        if not effective:
            return scope
        for seg in [s.strip() for s in str(effective).split(">>") if s.strip()]:
            scope = scope.frame_locator(seg)
        return scope

    def _resolve_unique_locator(
        self,
        locator: Dict[str, Any],
        *,
        frame_selector: Optional[str] = None,
        timeout_ms: int = 10000,
        require_unique: bool = True,
    ):
        selector = build_playwright_selector(locator["strategy"], locator["value"])
        scope = self._resolve_scope(frame_selector)
        pw_locator = scope.locator(selector)

        # 等待至少一个可见目标出现
        deadline = time.monotonic() + max(timeout_ms / 1000.0, 1.0)
        while True:
            count = pw_locator.count()
            visible_indices = []
            for idx in range(count):
                try:
                    if pw_locator.nth(idx).is_visible():
                        visible_indices.append(idx)
                except Exception:
                    continue
            if len(visible_indices) == 1:
                return pw_locator.nth(visible_indices[0])
            if len(visible_indices) > 1:
                if require_unique:
                    raise ValueError(
                        f"Web 元素定位器命中 {len(visible_indices)} 个可见元素，已停止操作："
                        f"{locator['strategy']}={locator['value']}"
                    )
                return pw_locator.nth(visible_indices[0])
            if time.monotonic() >= deadline:
                raise TimeoutError(
                    f"Web 元素不存在或不可见（超时 {timeout_ms}ms）："
                    f"{locator['strategy']}={locator['value']}"
                )
            time.sleep(0.25)

    def execute(self, action_result: Dict[str, Any]) -> bool:
        action = str(action_result.get("action") or "").lower().strip()
        status = str(action_result.get("status") or "ready").lower().strip()

        if status == "completed":
            if action != "none":
                raise ValueError("completed 状态必须使用 action=none")
            self.logger.info("AI 已确认步骤目标完成，无需执行额外动作")
            return True
        if status in {"not_found", "ambiguous", "blocked"}:
            reason = str(action_result.get("reasoning") or "未说明原因")
            raise ValueError(f"AI 无法安全执行 Web 动作，状态={status}: {reason}")
        if status != "ready":
            raise ValueError(f"不支持的动作状态: {status}")
        if action not in WEB_ACTION_SET:
            raise ValueError(f"不支持的 Web 动作: {action}")
        if action_result.get("coordinate") is not None or str(
            action_result.get("target_type") or ""
        ).lower() == "coordinate":
            raise ValueError(f"Web 动作 {action} 禁止使用坐标，必须使用 DOM 定位器")

        self.logger.info(
            f"🌐 执行 Web 动作: {action} | 目标: {action_result.get('locator') or action_result.get('url') or action_result.get('key')}"
        )

        frame_selector = action_result.get("frame_selector")
        require_unique = bool(action_result.get("require_unique_target", True))

        if action == "wait":
            duration_ms = max(int(action_result.get("duration_ms") or 1000), 0)
            time.sleep(duration_ms / 1000.0)
        elif action == "open_url":
            url = str(action_result.get("url") or "").strip()
            if not url:
                raise ValueError("open_url 动作缺少 url")
            self.driver.open_url(url)
        elif action == "press_key":
            key = str(action_result.get("key") or action_result.get("text") or "").strip()
            if not key:
                raise ValueError("press_key 动作缺少 key")
            self.driver.page.keyboard.press(key)
        elif action == "switch_tab":
            self.driver.switch_tab(
                tab_index=action_result.get("tab_index"),
                tab_title=action_result.get("tab_title"),
            )
        elif action == "switch_frame":
            self.driver.active_frame_selector = frame_selector or None
        elif action in WEB_ELEMENT_ACTIONS:
            locator = action_result.get("locator")
            if not isinstance(locator, dict) or not locator.get("strategy") or not locator.get("value"):
                raise ValueError(f"Web 动作 {action} 缺少有效元素定位器")
            target = self._resolve_unique_locator(
                locator,
                frame_selector=frame_selector,
                require_unique=require_unique,
            )
            if action in {"click", "tap"}:
                before_count = len(getattr(self.driver, "pages", []) or [])
                target.click(timeout=10000)
                # 给 target="_blank" 等新开标签页预留极短事件派发窗口，确保 driver.page 已切换到新 Tab
                try:
                    self.driver.page.wait_for_timeout(150)
                    after_count = len(getattr(self.driver, "pages", []) or [])
                    if after_count > before_count:
                        self.driver.page.wait_for_load_state("domcontentloaded", timeout=10000)
                except Exception:
                    pass
            elif action in {"input", "type"}:
                text = str(action_result.get("text") or "")
                if not text:
                    raise ValueError("input 动作缺少非空 text")
                target.fill(text, timeout=10000)
            elif action == "hover":
                target.hover(timeout=10000)
            elif action == "select":
                val = str(action_result.get("select_value") or action_result.get("text") or "").strip()
                if not val:
                    raise ValueError("select 动作缺少 select_value")
                try:
                    target.select_option(label=val, timeout=5000)
                except Exception:
                    target.select_option(value=val, timeout=5000)
            elif action in {"scroll", "swipe"}:
                direction = str(action_result.get("swipe_direction") or "down").lower()
                dx, dy = {
                    "down": (0, 480),
                    "up": (0, -480),
                    "right": (360, 0),
                    "left": (-360, 0),
                }.get(direction, (0, 480))
                target.evaluate(
                    "(el, delta) => { if (el && el.scrollBy) el.scrollBy(delta[0], delta[1]); else window.scrollBy(delta[0], delta[1]); }",
                    [dx, dy],
                )
            elif action == "upload_file":
                file_path = str(action_result.get("file_path") or action_result.get("text") or "").strip()
                if not file_path:
                    raise ValueError("upload_file 动作缺少 file_path")
                target.set_input_files(file_path, timeout=10000)

        if self.action_recorder:
            recorded = deepcopy(action_result)
            recorded["context_type"] = "web"
            try:
                recorded["page_url"] = self.driver.page.url
            except Exception:
                pass
            self.action_recorder(recorded)
        return True
