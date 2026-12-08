"""独立 WebUI Playwright pytest 脚本生成与 OSS 发布服务。

与 AppiumScriptService 完全独立，不污染移动端 5200 行脚本模板；
复用 TestCase.appium_scripts 中的 ``web:{language}`` 槽位元数据，与 OSS、
ScriptExecutionService 和 ScriptTestExecutor 无缝对接。
"""

import json
import logging
import pprint
from datetime import datetime
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session, joinedload

from app.enums import EXECUTION_STATUS_SUCCESS, ExecutionModeEnum
from app.models.execution import Execution, ExecutionDevice
from app.models.test_case import TestCase
from app.services.appium_script_service import (
    normalize_script_language,
    script_variant_key,
)
from app.services.oss_service import get_oss_service
from app.core.web.dom_validator import WEB_ACTION_SET, WEB_ELEMENT_ACTIONS, WEB_LOCATOR_STRATEGIES

logger = logging.getLogger(__name__)

PLAYWRIGHT_SCRIPT_FORMAT_VERSION = 1


PLAYWRIGHT_SCRIPT_TEMPLATE = '''"""自动生成的独立 pytest + Playwright WebUI 测试脚本。

由 Astra 平台根据成功 AI 执行轨迹编译生成；支持直接通过 pytest 回归，无需调用 AI。
可通过环境变量 WEB_RUNTIME_JSON 或命令行 --runtime-json 覆盖入口地址、远程 Playwright Server 等参数。
"""
import argparse
import json
import os
import time
import pytest
from playwright.sync_api import sync_playwright

RUNTIME_OVERRIDE_ENV = "WEB_RUNTIME_JSON"
WAIT_TIMEOUT_MS = 10000

DEFAULT_RUNTIME = __DEFAULT_RUNTIME__
CASE = __CASE_DATA__
RUNTIME = dict(DEFAULT_RUNTIME)


def configure_runtime(raw_override=None):
    global RUNTIME
    RUNTIME = dict(DEFAULT_RUNTIME)
    if not raw_override:
        return RUNTIME
    parsed = json.loads(raw_override) if isinstance(raw_override, str) else dict(raw_override)
    for k, v in parsed.items():
        if k == "browser_config" and isinstance(v, dict):
            merged = dict(RUNTIME.get("browser_config") or {})
            merged.update(v)
            RUNTIME["browser_config"] = merged
        elif v is not None:
            RUNTIME[k] = v
    return RUNTIME


def to_playwright_selector(locator):
    strategy = str(locator.get("strategy") or "").strip().lower()
    value = str(locator.get("value") or "").strip()
    if strategy == "css":
        return value
    if strategy == "xpath":
        return value if value.startswith("xpath=") else f"xpath={value}"
    if strategy == "id":
        escaped = value.replace("\\\\", "\\\\\\\\").replace('"', '\\\\"')
        return f'[id="{escaped}"]'
    if strategy == "name":
        escaped = value.replace("\\\\", "\\\\\\\\").replace('"', '\\\\"')
        return f'[name="{escaped}"]'
    raise ValueError(f"不支持的 Web 定位策略: {strategy}")


def resolve_scope(page, frame_selector):
    scope = page
    if not frame_selector:
        return scope
    for seg in [s.strip() for s in str(frame_selector).split(">>") if s.strip()]:
        scope = scope.frame_locator(seg)
    return scope


def locate_unique(page, locator, frame_selector=None, require_unique=True):
    selector = to_playwright_selector(locator)
    scope = resolve_scope(page, frame_selector)
    pw_loc = scope.locator(selector)
    deadline = time.monotonic() + WAIT_TIMEOUT_MS / 1000.0
    while True:
        count = pw_loc.count()
        visible = [i for i in range(count) if pw_loc.nth(i).is_visible()]
        if len(visible) == 1:
            return pw_loc.nth(visible[0])
        if len(visible) > 1:
            if require_unique:
                raise AssertionError(f"定位器命中 {len(visible)} 个可见元素: {locator}")
            return pw_loc.nth(visible[0])
        if time.monotonic() >= deadline:
            raise AssertionError(f"等待元素超时: {locator}")
        time.sleep(0.25)


def execute_action(state, action):
    page = state["active_page"]
    kind = str(action.get("action") or "").lower()
    frame_sel = action.get("frame_selector") or state.get("active_frame")

    if kind == "wait":
        time.sleep(max(int(action.get("duration_ms") or 1000), 0) / 1000.0)
        return
    if kind == "open_url":
        page.goto(action["url"], wait_until="domcontentloaded", timeout=30000)
        state["active_frame"] = None
        return
    if kind == "press_key":
        page.keyboard.press(action["key"])
        return
    if kind == "switch_frame":
        state["active_frame"] = action.get("frame_selector") or None
        return
    if kind == "switch_tab":
        pages = [p for p in state["context"].pages if not p.is_closed()]
        title = action.get("tab_title")
        if title:
            for p in pages:
                if title.lower() in (p.title() or "").lower() or title.lower() in (p.url or "").lower():
                    state["active_page"] = p
                    p.bring_to_front()
                    return
        idx = int(action.get("tab_index") if action.get("tab_index") is not None else -1)
        state["active_page"] = pages[idx]
        state["active_page"].bring_to_front()
        return

    target = locate_unique(
        page,
        action["locator"],
        frame_selector=frame_sel,
        require_unique=bool(action.get("require_unique_target", True)),
    )
    if kind in ("click", "tap"):
        before_count = len(state["context"].pages)
        target.click(timeout=WAIT_TIMEOUT_MS)
        try:
            state["active_page"].wait_for_timeout(150)
            if len(state["context"].pages) > before_count:
                state["active_page"].wait_for_load_state("domcontentloaded", timeout=10000)
        except Exception:
            pass
    elif kind in ("input", "type"):
        target.fill(str(action.get("text") or ""), timeout=WAIT_TIMEOUT_MS)
    elif kind == "hover":
        target.hover(timeout=WAIT_TIMEOUT_MS)
    elif kind == "select":
        val = str(action.get("select_value") or "")
        try:
            target.select_option(label=val, timeout=5000)
        except Exception:
            target.select_option(value=val, timeout=5000)
    elif kind in ("scroll", "swipe"):
        direction = str(action.get("swipe_direction") or "down").lower()
        dx, dy = {"down": (0, 480), "up": (0, -480), "right": (360, 0), "left": (-360, 0)}.get(direction, (0, 480))
        target.evaluate(
            "(el, d) => { if (el && el.scrollBy) el.scrollBy(d[0], d[1]); else window.scrollBy(d[0], d[1]); }",
            [dx, dy],
        )
    elif kind == "upload_file":
        target.set_input_files(str(action.get("file_path") or ""), timeout=WAIT_TIMEOUT_MS)
    else:
        raise RuntimeError(f"不支持的 Web 脚本动作: {kind}")


@pytest.fixture
def web_session():
    configure_runtime(os.getenv(RUNTIME_OVERRIDE_ENV))
    cfg = dict(RUNTIME.get("browser_config") or {})
    browser_name = str(cfg.get("browser") or "chromium").lower()
    ws_endpoint = str(RUNTIME.get("ws_endpoint") or cfg.get("ws_endpoint") or "").strip()
    headless = bool(cfg.get("headless", True))
    viewport = cfg.get("viewport") or {"width": 1440, "height": 900}

    with sync_playwright() as pw:
        btype = getattr(pw, browser_name, pw.chromium)
        if ws_endpoint:
            browser = btype.connect(ws_endpoint, timeout=30000)
        else:
            launch_args = ["--no-sandbox", "--disable-dev-shm-usage"] if browser_name == "chromium" else []
            launch_kwargs = {"headless": headless, "args": launch_args}
            if cfg.get("channel"):
                launch_kwargs["channel"] = str(cfg["channel"])
            if cfg.get("executable_path"):
                launch_kwargs["executable_path"] = str(cfg["executable_path"])
            browser = btype.launch(**launch_kwargs)
        ctx_opts = {
            "viewport": viewport,
            "ignore_https_errors": bool(cfg.get("ignore_https_errors", True)),
        }
        if cfg.get("is_mobile"):
            ctx_opts["is_mobile"] = True
            ctx_opts["has_touch"] = bool(cfg.get("has_touch", True))
        if cfg.get("user_agent"):
            ctx_opts["user_agent"] = cfg["user_agent"]
        context = browser.new_context(**ctx_opts)
        state = {"context": context, "active_page": None, "active_frame": None}

        def _on_new_page(new_page):
            state["active_page"] = new_page
            state["active_frame"] = None

        context.on("page", _on_new_page)
        page = context.new_page()
        page.on("dialog", lambda d: d.accept())
        state["active_page"] = page

        entry_url = str(RUNTIME.get("entry_url") or "").strip()
        if entry_url:
            page.goto(entry_url, wait_until="domcontentloaded", timeout=30000)
        try:
            yield state
        finally:
            context.close()
            browser.close()


def test_case(web_session):
    for step in CASE["steps"]:
        print(f"执行 {step['phase']} 步骤 {step['step_order']}: {step['description']}")
        for idx, action in enumerate(step["actions"], start=1):
            execute_action(web_session, action)
        time.sleep(0.3)


def main():
    parser = argparse.ArgumentParser(description="运行独立 pytest + Playwright WebUI 用例")
    parser.add_argument("--runtime-json", default=None)
    args, pytest_args = parser.parse_known_args()
    if args.runtime_json is not None:
        os.environ[RUNTIME_OVERRIDE_ENV] = args.runtime_json
    raise SystemExit(pytest.main([__file__, *pytest_args]))


if __name__ == "__main__":
    main()
'''


class PlaywrightScriptService:
    """将成功 WebUI 执行轨迹编译为独立 pytest + Playwright 脚本并发布到 OSS。"""

    def __init__(self, db: Session):
        self.db = db

    @staticmethod
    def _normalize_action(action: Dict[str, Any]) -> Dict[str, Any]:
        kind = str(action.get("action") or "").lower().strip()
        if kind not in WEB_ACTION_SET:
            raise ValueError(f"Playwright 脚本不支持动作: {kind}")
        out: Dict[str, Any] = {"action": kind}
        if action.get("frame_selector"):
            out["frame_selector"] = str(action["frame_selector"])
        if kind in WEB_ELEMENT_ACTIONS:
            loc = action.get("locator") or {}
            strategy = str(loc.get("strategy") or "").lower().strip()
            value = str(loc.get("value") or "").strip()
            if strategy not in WEB_LOCATOR_STRATEGIES or not value:
                raise ValueError(f"Web 脚本动作 {kind} 定位器无效: {loc}")
            out["locator"] = {"strategy": strategy, "value": value}
            out["require_unique_target"] = bool(action.get("require_unique_target", True))
        if kind in {"input", "type"}:
            out["text"] = str(action.get("text") or "")
        elif kind == "select":
            out["select_value"] = str(action.get("select_value") or action.get("text") or "")
        elif kind == "press_key":
            out["key"] = str(action.get("key") or action.get("text") or "")
        elif kind == "open_url":
            out["url"] = str(action.get("url") or "")
        elif kind in {"scroll", "swipe"}:
            out["swipe_direction"] = str(action.get("swipe_direction") or "down").lower()
        elif kind == "upload_file":
            out["file_path"] = str(action.get("file_path") or action.get("text") or "")
        elif kind == "switch_tab":
            if action.get("tab_index") is not None:
                out["tab_index"] = int(action["tab_index"])
            if action.get("tab_title"):
                out["tab_title"] = str(action["tab_title"])
        elif kind == "wait":
            out["duration_ms"] = int(action.get("duration_ms") or 1000)
        return out

    @classmethod
    def build_steps(cls, records: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        steps: List[Dict[str, Any]] = []
        current_key = None
        current_step: Optional[Dict[str, Any]] = None
        for rec in records or []:
            action = rec.get("action")
            if not isinstance(action, dict):
                continue
            normalized = cls._normalize_action(action)
            key = (rec.get("phase") or "main", rec.get("step_order") or 0)
            if key != current_key or current_step is None:
                current_key = key
                current_step = {
                    "phase": key[0],
                    "step_order": key[1],
                    "description": str(rec.get("step_action") or ""),
                    "expected_result": str(rec.get("expected_result") or ""),
                    "actions": [],
                }
                steps.append(current_step)
            current_step["actions"].append(normalized)
        return steps

    @classmethod
    def render_script(
        cls,
        *,
        case_id: int,
        case_title: str,
        entry_url: str,
        browser_config: Optional[Dict[str, Any]],
        ws_endpoint: str,
        action_trace: List[Dict[str, Any]],
    ) -> str:
        steps = cls.build_steps(action_trace)
        if not steps:
            raise ValueError("WebUI 动作轨迹为空，无法生成 Playwright 脚本")
        default_runtime = {
            "entry_url": entry_url,
            "ws_endpoint": ws_endpoint,
            "browser_config": browser_config or {"browser": "chromium", "viewport": {"width": 1440, "height": 900}, "headless": True},
        }
        case_data = {
            "case_id": case_id,
            "title": case_title,
            "platform": "web",
            "engine": "playwright",
            "steps": steps,
        }
        return (
            PLAYWRIGHT_SCRIPT_TEMPLATE
            .replace("__DEFAULT_RUNTIME__", pprint.pformat(default_runtime, sort_dicts=False))
            .replace("__CASE_DATA__", pprint.pformat(case_data, sort_dicts=False))
        )

    def publish_device(self, execution_device_id: int) -> bool:
        oss = get_oss_service()
        if not oss.is_enabled():
            logger.info("OSS 未配置，跳过 WebUI Playwright 脚本生成")
            return False

        source = (
            self.db.query(ExecutionDevice)
            .options(
                joinedload(ExecutionDevice.device),
                joinedload(ExecutionDevice.execution).joinedload(Execution.test_case),
                joinedload(ExecutionDevice.execution).joinedload(Execution.web_version),
            )
            .filter(ExecutionDevice.id == execution_device_id)
            .first()
        )
        if not source or not source.execution or not source.device:
            return False
        execution = source.execution
        if (
            execution.execution_mode != ExecutionModeEnum.ai.value
            or execution.is_debug_mode
            or source.status != EXECUTION_STATUS_SUCCESS
            or not source.action_trace
        ):
            return False

        case = (
            self.db.query(TestCase)
            .filter(TestCase.id == execution.test_case_id)
            .with_for_update()
            .first()
        )
        if not case:
            return False

        entry_url = (
            str(execution.web_version.bundle_id).strip()
            if getattr(execution, "web_version", None) and execution.web_version.bundle_id
            else ""
        )
        browser_cfg = getattr(source.device, "browser_config", None) or {}
        ws_endpoint = (
            str(browser_cfg.get("ws_endpoint") or "").strip()
            or (
                str(source.device.appium_server_url or "").strip()
                if str(source.device.appium_server_url or "").startswith(("ws://", "wss://"))
                else ""
            )
        )

        script_text = self.render_script(
            case_id=case.id,
            case_title=case.title,
            entry_url=entry_url,
            browser_config=browser_cfg,
            ws_endpoint=ws_endpoint,
            action_trace=list(source.action_trace),
        )
        language = normalize_script_language(execution.app_language)
        variant = script_variant_key("web", language)
        filename = f"test_case_{case.id}_web_{language}.py"
        oss_key = f"playwright_scripts/case_{case.id}/{variant.replace(':', '_')}/{filename}"
        url = oss.upload_file(script_text.encode("utf-8"), oss_key, content_type="text/x-python")

        existing = dict(case.appium_scripts or {})
        existing[variant] = {
            "key": oss_key,
            "url": url,
            "filename": filename,
            "platform": "web",
            "engine": "playwright",
            "language": language,
            "variant_key": variant,
            "framework": "pytest",
            "locator_only": True,
            "format_version": PLAYWRIGHT_SCRIPT_FORMAT_VERSION,
            "execution_id": execution.id,
            "execution_device_id": source.id,
            "generated_at": datetime.now().isoformat(),
        }
        case.appium_scripts = existing
        self.db.commit()
        logger.info(f"✅ 已发布 WebUI Playwright 脚本: case={case.id}, variant={variant}, key={oss_key}")
        return True
