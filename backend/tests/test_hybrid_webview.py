"""App+H5 混合自动化（惰性 WebView 切换、WebView 动作执行与 V73 脚本沉淀）单元测试。"""

from types import SimpleNamespace
from unittest.mock import MagicMock

from app.core.app_driver import AppDriver
from app.core.executor import ActionExecutor
from app.services.appium_script_service import (
    SCRIPT_FORMAT_VERSION,
    AppiumScriptService,
)


ANDROID_NATIVE_WITH_WEBVIEW = """
<hierarchy rotation="0">
  <android.widget.FrameLayout displayed="true">
    <android.webkit.WebView displayed="true" bounds="[0,200][1080,2200]"/>
  </android.widget.FrameLayout>
</hierarchy>
""".strip()

IOS_NATIVE_WITH_WEBVIEW = """
<AppiumAUT>
  <XCUIElementTypeApplication visible="true">
    <XCUIElementTypeWebView visible="true"/>
  </XCUIElementTypeApplication>
</AppiumAUT>
""".strip()

ANDROID_NATIVE_HIDDEN_WEBVIEW = """
<hierarchy rotation="0">
  <android.webkit.WebView displayed="false"/>
</hierarchy>
""".strip()


def test_has_visible_webview_detection():
    assert AppDriver.has_visible_webview_in_native_xml(ANDROID_NATIVE_WITH_WEBVIEW) is True
    assert AppDriver.has_visible_webview_in_native_xml(IOS_NATIVE_WITH_WEBVIEW) is True
    assert AppDriver.has_visible_webview_in_native_xml(ANDROID_NATIVE_HIDDEN_WEBVIEW) is False
    assert AppDriver.has_visible_webview_in_native_xml("<web_page url='https://a.com'/>") is False


def test_app_driver_lazy_webview_switch_and_fallback():
    driver = AppDriver(
        device={"id": 1, "name": "Pixel", "platform": "android", "udid": "emu-1"},
        app_info={"name": "Demo", "bundle_id": "com.example.shop"},
    )
    raw = MagicMock()
    raw.contexts = ["NATIVE_APP", "WEBVIEW_com.other", "WEBVIEW_com.example.shop"]
    raw.window_handles = ["win-blank", "win-h5"]

    def fake_exec_script(script, *args):
        if "visibilityState" in script:
            if raw.switch_to.window.call_args[0][0] == "win-blank":
                return {"url": "about:blank", "title": "", "visible": "hidden"}
            return {"url": "https://h5.example.com/checkout", "title": "收银台", "visible": "visible"}
        return '<web_page url="https://h5.example.com/checkout" title="收银台" ready_state="complete" loading="false" interactive_count="2" node_count="2"/>'

    raw.execute_script.side_effect = fake_exec_script
    raw.page_source = ANDROID_NATIVE_WITH_WEBVIEW
    driver.driver = raw

    meta = driver.switch_to_webview(url_hint="/checkout")
    assert meta is not None
    assert meta["context_name"] == "WEBVIEW_com.example.shop"
    assert meta["url"] == "https://h5.example.com/checkout"
    assert driver.current_context_type == "webview"

    # WebView 模式下 get_page_source 返回精简 DOM XML，且跳过 Android 浮层清理
    snap = driver.get_page_source()
    assert snap.startswith("<web_page")
    assert driver.dismiss_android_autofill_overlay(snap) == snap

    # WebView 崩溃/关闭时自动切回 NATIVE_APP
    raw.execute_script.side_effect = RuntimeError("no such window")
    fallback_xml = driver.get_page_source()
    assert driver.current_context_type == "native"
    assert "android.webkit.WebView" in fallback_xml


def test_action_executor_webview_branch_records_context():
    app_driver = AppDriver(
        device={"id": 1, "name": "Pixel", "platform": "android", "udid": "emu-1"},
        app_info={"name": "Demo", "bundle_id": "com.example.shop"},
    )
    app_driver.current_context_type = "webview"
    app_driver.current_webview_url = "https://h5.example.com/checkout"

    raw = MagicMock()
    elem = MagicMock()
    elem.is_displayed.return_value = True
    elem.get_attribute.return_value = "13800138000"
    raw.find_elements.return_value = [elem]
    app_driver.driver = raw

    recorded = []
    executor = ActionExecutor(
        app_driver,
        device_info={"platform": "android"},
        action_recorder=recorded.append,
    )

    ok = executor.execute(
        {
            "status": "ready",
            "action": "input",
            "locator": {"strategy": "css", "value": 'input[name="phone"]'},
            "text": "13800138000",
        }
    )
    assert ok is True
    elem.send_keys.assert_called_once_with("13800138000")
    assert len(recorded) == 1
    assert recorded[0]["context_type"] == "webview"
    assert recorded[0]["webview_url_hint"] == "https://h5.example.com/checkout"


def test_appium_script_service_preserves_webview_context_in_v73():
    assert SCRIPT_FORMAT_VERSION >= 73
    record = {
        "phase": "main",
        "step_order": 2,
        "step_action": "在 H5 页面点击确认支付",
        "expected_result": "",
        "context_type": "webview",
    }
    action = {
        "action": "click",
        "context_type": "webview",
        "webview_url_hint": "https://h5.example.com/pay",
        "frame_selector": "iframe#pay-frame",
        "locator": {"strategy": "xpath", "value": '//button[normalize-space()="确认支付"]'},
    }
    normalized = AppiumScriptService._normalize_action(action, record)
    assert normalized["context_type"] == "webview"
    assert normalized["webview_url_hint"] == "https://h5.example.com/pay"
    assert normalized["frame_selector"] == "iframe#pay-frame"
    # 不得被错误改写为 Android UiSelector
    assert normalized["locator"]["strategy"] == "xpath"
