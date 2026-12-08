"""共享无状态 Web DOM 快照、等待与防幻觉校验单元测试。"""

import pytest

from app.core.web.dom_snapshot import (
    APPIUM_DOM_SNAPSHOT_JS,
    PLAYWRIGHT_DOM_SNAPSHOT_JS,
    is_web_snapshot_xml,
    parse_web_snapshot_meta,
)
from app.core.web.dom_validator import (
    build_web_action_system_prompt,
    is_web_context_mode,
    validate_web_actions,
)
from app.core.web.dom_wait import (
    build_web_page_signature,
    has_web_loading_indicators,
    is_web_page_ready,
)
from app.services.ai_service import AIService
from app.utils.page_wait_utils import (
    analyze_page_state,
    count_clickable_elements,
    has_loading_indicators,
)


SAMPLE_WEB_XML = """
<web_page url="https://staging.example.com/login" title="登录" ready_state="complete" loading="false" interactive_count="3" node_count="5">
  <main visible="true" enabled="true">
    <input id="username" name="user" data-testid="input-user" placeholder="请输入账号" visible="true" enabled="true" interactive="true"/>
    <input id="password" name="pwd" type="password" placeholder="请输入密码" visible="true" enabled="true" interactive="true"/>
    <button data-testid="btn-submit" aria-label="立即登录" text="登录" visible="true" enabled="true" interactive="true"/>
  </main>
</web_page>
""".strip()


def test_web_snapshot_meta_and_page_wait_utils_integration():
    assert "return (" in APPIUM_DOM_SNAPSHOT_JS
    assert "(options) =>" in PLAYWRIGHT_DOM_SNAPSHOT_JS
    assert is_web_snapshot_xml(SAMPLE_WEB_XML) is True
    assert is_web_snapshot_xml("<hierarchy/>") is False

    meta = parse_web_snapshot_meta(SAMPLE_WEB_XML)
    assert meta["url"] == "https://staging.example.com/login"
    assert meta["ready_state"] == "complete"
    assert meta["loading"] is False
    assert meta["interactive_count"] == 3

    assert is_web_page_ready(SAMPLE_WEB_XML) is True
    assert has_web_loading_indicators(SAMPLE_WEB_XML) is False
    assert count_clickable_elements(SAMPLE_WEB_XML) == 3
    assert has_loading_indicators(SAMPLE_WEB_XML) is False

    state = analyze_page_state(SAMPLE_WEB_XML)
    assert state["clickable_count"] == 3
    assert state["has_clickable"] is True
    assert state["loading_detected"] is False
    assert len(build_web_page_signature(SAMPLE_WEB_XML)) == 16

    loading_xml = SAMPLE_WEB_XML.replace('loading="false"', 'loading="true"')
    assert has_loading_indicators(loading_xml) is True
    assert is_web_page_ready(loading_xml) is False


def test_web_validator_accepts_grounded_css_and_xpath():
    valid_css = {
        "status": "ready",
        "action": "click",
        "anchor": "btn-submit",
        "locator": {"strategy": "css", "value": '[data-testid="btn-submit"]'},
    }
    validate_web_actions(valid_css, page_source=SAMPLE_WEB_XML, is_webview=False)

    valid_xpath = {
        "status": "ready",
        "action": "click",
        "anchor": "登录",
        "locator": {"strategy": "xpath", "value": '//button[normalize-space()="登录"]'},
    }
    validate_web_actions(valid_xpath, page_source=SAMPLE_WEB_XML, is_webview=True)

    valid_open_url = {
        "status": "ready",
        "action": "open_url",
        "anchor": "",
        "locator": None,
        "url": "https://staging.example.com/orders",
    }
    validate_web_actions(valid_open_url, page_source=SAMPLE_WEB_XML, is_webview=False)


def test_web_validator_rejects_fabricated_locators_and_mobile_strategies():
    # 1. 编造 CSS #id
    with pytest.raises(ValueError, match="不存在的 #fake-btn"):
        validate_web_actions(
            {
                "status": "ready",
                "action": "click",
                "anchor": "登录",
                "locator": {"strategy": "css", "value": "#fake-btn"},
            },
            page_source=SAMPLE_WEB_XML,
        )

    # 2. 编造 anchor
    with pytest.raises(ValueError, match="anchor"):
        validate_web_actions(
            {
                "status": "ready",
                "action": "click",
                "anchor": "不存在的文本",
                "locator": {"strategy": "id", "value": "username"},
            },
            page_source=SAMPLE_WEB_XML,
        )

    # 3. Web 上下文禁止移动端策略
    with pytest.raises(ValueError, match="不允许使用策略"):
        validate_web_actions(
            {
                "status": "ready",
                "action": "click",
                "anchor": "btn-submit",
                "locator": {"strategy": "accessibility_id", "value": "btn-submit"},
            },
            page_source=SAMPLE_WEB_XML,
        )

    # 4. WebView 上下文禁止 open_url
    with pytest.raises(ValueError, match="不支持的动作"):
        validate_web_actions(
            {
                "status": "ready",
                "action": "open_url",
                "url": "https://example.com",
            },
            page_source=SAMPLE_WEB_XML,
            is_webview=True,
        )


def test_ai_service_routes_web_and_webview_context_modes():
    assert is_web_context_mode("web") is True
    assert is_web_context_mode("android", "webview") is True
    assert is_web_context_mode("android", "native") is False

    web_prompt = AIService.build_action_system_prompt("web", single_action_mode=True)
    assert "Playwright" in web_prompt
    assert "open_url" in web_prompt

    wv_prompt = AIService.build_action_system_prompt(
        "android", single_action_mode=True, context_mode="webview"
    )
    assert "WebView" in wv_prompt
    assert "not_found" in wv_prompt

    # AIService._validate_locator_only_actions 路由到 Web 校验
    AIService._validate_locator_only_actions(
        {
            "status": "ready",
            "action": "input",
            "anchor": "input-user",
            "locator": {"strategy": "css", "value": '[data-testid="input-user"]'},
            "text": "alice",
        },
        page_source=SAMPLE_WEB_XML,
        platform="android",
        context_mode="webview",
    )
