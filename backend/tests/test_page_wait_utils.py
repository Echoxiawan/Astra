"""页面就绪判定与页面签名的回归测试。

覆盖此前导致“开屏页检测失效 / 每页都在加载 / 动态页面永不稳定”的根因：
1. 可交互元素必须同时可见且可交互，不能把任意 resource-id/text 计入；
2. 加载态只认可见节点，隐藏的 ProgressBar 不应命中；
3. 页面签名不能包含动态文案，否则行情页永远无法连续稳定。
"""

from app.utils.page_wait_utils import (
    analyze_page_state,
    build_page_signature,
    count_clickable_elements,
    has_clickable_elements,
    has_loading_indicators,
    should_wait_for_clickable,
)

ANDROID_PAGE = """<hierarchy rotation="0">
  <android.widget.FrameLayout displayed="true" package="com.demo">
    <android.widget.TextView text="Welcome to the app" resource-id="com.demo:id/title" displayed="true" />
  </android.widget.FrameLayout>
</hierarchy>"""

ANDROID_PAGE_WITH_BUTTON = """<hierarchy rotation="0">
  <android.widget.FrameLayout displayed="true" package="com.demo">
    <android.widget.TextView text="Welcome" resource-id="com.demo:id/title" displayed="true" />
    <android.widget.Button text="Login" resource-id="com.demo:id/login" clickable="true" displayed="true" enabled="true" />
  </android.widget.FrameLayout>
</hierarchy>"""

ANDROID_PAGE_WITH_HIDDEN_BUTTON = """<hierarchy rotation="0">
  <android.widget.FrameLayout displayed="true" package="com.demo">
    <android.widget.Button text="Login" resource-id="com.demo:id/login" clickable="true" displayed="false" enabled="true" />
  </android.widget.FrameLayout>
</hierarchy>"""

ANDROID_PAGE_WITH_HIDDEN_PARENT = """<hierarchy rotation="0">
  <android.widget.FrameLayout displayed="false" package="com.demo">
    <android.widget.Button text="Login" resource-id="com.demo:id/login" clickable="true" enabled="true" />
  </android.widget.FrameLayout>
</hierarchy>"""

ANDROID_PAGE_WITH_HIDDEN_PROGRESS = """<hierarchy rotation="0">
  <android.widget.FrameLayout displayed="true" package="com.demo">
    <android.widget.ProgressBar class="android.widget.ProgressBar" resource-id="com.demo:id/progress_bar" displayed="false" />
    <android.widget.Button text="Login" resource-id="com.demo:id/login" clickable="true" displayed="true" enabled="true" />
  </android.widget.FrameLayout>
</hierarchy>"""

ANDROID_PAGE_WITH_VISIBLE_LOADING = """<hierarchy rotation="0">
  <android.widget.FrameLayout displayed="true" package="com.demo">
    <android.widget.TextView text="正在加载..." resource-id="com.demo:id/loading_text" displayed="true" />
  </android.widget.FrameLayout>
</hierarchy>"""

ANDROID_SPLASH_PAGE = """<hierarchy rotation="0">
  <android.widget.FrameLayout displayed="true" package="com.demo" class="com.demo.SplashActivity" />
</hierarchy>"""

IOS_PAGE_WITH_BUTTON = """<AppiumAUT>
  <XCUIElementTypeApplication type="XCUIElementTypeApplication" visible="true">
    <XCUIElementTypeButton type="XCUIElementTypeButton" name="login" visible="true" enabled="true" />
  </XCUIElementTypeApplication>
</AppiumAUT>"""

IOS_PAGE_WITH_HIDDEN_BUTTON = """<AppiumAUT>
  <XCUIElementTypeApplication type="XCUIElementTypeApplication" visible="true">
    <XCUIElementTypeButton type="XCUIElementTypeButton" name="login" visible="false" enabled="true" />
  </XCUIElementTypeApplication>
</AppiumAUT>"""

IOS_PAGE_WITH_STATIC_TEXT_ONLY = """<AppiumAUT>
  <XCUIElementTypeApplication type="XCUIElementTypeApplication" visible="true">
    <XCUIElementTypeStaticText type="XCUIElementTypeStaticText" name="welcome" visible="true" />
  </XCUIElementTypeApplication>
</AppiumAUT>"""


def _quote_change_only(text: str) -> str:
    return (
        '<hierarchy rotation="0">\n'
        '  <android.widget.FrameLayout displayed="true" package="com.demo">\n'
        f'    <android.widget.TextView text="{text}" '
        'resource-id="com.demo:id/price" displayed="true" />\n'
        '  </android.widget.FrameLayout>\n'
        '</hierarchy>'
    )


class TestClickableDetection:
    def test_text_and_resource_id_are_not_clickable(self):
        assert count_clickable_elements(ANDROID_PAGE) == 0
        assert has_clickable_elements(ANDROID_PAGE) is False

    def test_visible_android_button_is_clickable(self):
        assert count_clickable_elements(ANDROID_PAGE_WITH_BUTTON) == 1

    def test_hidden_android_button_is_excluded(self):
        assert count_clickable_elements(ANDROID_PAGE_WITH_HIDDEN_BUTTON) == 0

    def test_children_of_hidden_parent_are_excluded(self):
        assert count_clickable_elements(ANDROID_PAGE_WITH_HIDDEN_PARENT) == 0

    def test_visible_ios_button_is_clickable(self):
        assert count_clickable_elements(IOS_PAGE_WITH_BUTTON) == 1

    def test_hidden_ios_button_is_excluded(self):
        assert count_clickable_elements(IOS_PAGE_WITH_HIDDEN_BUTTON) == 0

    def test_ios_static_text_is_not_clickable(self):
        assert count_clickable_elements(IOS_PAGE_WITH_STATIC_TEXT_ONLY) == 0

    def test_empty_or_none_page_source_is_safe(self):
        assert count_clickable_elements("") == 0
        assert count_clickable_elements(None) == 0
        assert has_clickable_elements(None) is False

    def test_malformed_xml_does_not_raise(self):
        assert count_clickable_elements("<hierarchy><broken") == 0
        assert has_loading_indicators("<hierarchy><broken") is False


class TestLoadingDetection:
    def test_hidden_progress_bar_is_not_loading(self):
        assert has_loading_indicators(ANDROID_PAGE_WITH_HIDDEN_PROGRESS) is False

    def test_visible_loading_text_is_loading(self):
        assert has_loading_indicators(ANDROID_PAGE_WITH_VISIBLE_LOADING) is True

    def test_normal_page_is_not_loading(self):
        assert has_loading_indicators(ANDROID_PAGE_WITH_BUTTON) is False

    def test_launcher_wording_is_not_loading(self):
        page = """<hierarchy>
  <android.widget.FrameLayout package="com.demo.Launcher" displayed="true" />
</hierarchy>"""
        assert has_loading_indicators(page) is False


class TestPageSignature:
    def test_dynamic_text_does_not_change_signature(self):
        first = build_page_signature(_quote_change_only("Price 100"))
        second = build_page_signature(_quote_change_only("Price 200"))
        assert first == second

    def test_different_structure_changes_signature(self):
        assert build_page_signature(ANDROID_PAGE_WITH_BUTTON) != build_page_signature(
            ANDROID_PAGE
        )

    def test_analyze_page_state_has_expected_keys(self):
        state = analyze_page_state(ANDROID_PAGE_WITH_BUTTON)
        assert state["clickable_count"] == 1
        assert state["has_clickable"] is True
        assert state["loading_detected"] is False
        assert state["node_count"] > 0


class TestShouldWaitForClickable:
    def test_splash_activity_needs_waiting(self):
        assert should_wait_for_clickable(ANDROID_SPLASH_PAGE) is True

    def test_page_with_interactive_element_does_not_wait(self):
        assert should_wait_for_clickable(ANDROID_PAGE_WITH_BUTTON) is False

    def test_none_page_source_is_treated_as_not_ready(self):
        assert should_wait_for_clickable(None) is True

    def test_waiting_page_is_not_ready(self):
        page = """<hierarchy>
  <android.widget.FrameLayout displayed="true" package="com.demo">
    <android.widget.TextView text="欢迎使用" displayed="true" />
  </android.widget.FrameLayout>
</hierarchy>"""
        assert should_wait_for_clickable(page) is True
