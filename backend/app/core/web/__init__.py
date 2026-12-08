"""独立 WebUI 与 App+H5 WebView 共享的无状态 DOM 能力包。"""

from app.core.web.dom_snapshot import (
    APPIUM_DOM_SNAPSHOT_JS,
    PLAYWRIGHT_DOM_SNAPSHOT_JS,
    is_web_snapshot_xml,
    parse_web_snapshot_meta,
)
from app.core.web.dom_validator import (
    WEB_ACTION_SET,
    WEB_ELEMENT_ACTIONS,
    WEB_LOCATOR_STRATEGIES,
    WEBVIEW_ACTION_SET,
    build_web_action_system_prompt,
    is_web_context_mode,
    validate_web_actions,
)
from app.core.web.dom_wait import (
    build_web_page_signature,
    has_web_loading_indicators,
    is_web_page_ready,
    wait_for_web_page_ready,
)

__all__ = [
    "APPIUM_DOM_SNAPSHOT_JS",
    "PLAYWRIGHT_DOM_SNAPSHOT_JS",
    "WEB_ACTION_SET",
    "WEB_ELEMENT_ACTIONS",
    "WEB_LOCATOR_STRATEGIES",
    "WEBVIEW_ACTION_SET",
    "build_web_action_system_prompt",
    "build_web_page_signature",
    "has_web_loading_indicators",
    "is_web_context_mode",
    "is_web_snapshot_xml",
    "is_web_page_ready",
    "parse_web_snapshot_meta",
    "validate_web_actions",
    "wait_for_web_page_ready",
]
