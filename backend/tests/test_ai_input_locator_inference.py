"""输入定位器推断的跨平台回归测试。

闭环执行每轮只返回一个动作，AI 在“先点击、再输入”的第二轮经常省略
locator。旧实现只支持 Android EditText，iOS 合法的已聚焦输入会被直接拒绝。
"""

from app.services.ai_service import AIService

IOS_SINGLE_FOCUSED = """<AppiumAUT>
  <XCUIElementTypeApplication type="XCUIElementTypeApplication" visible="true">
    <XCUIElementTypeTextField type="XCUIElementTypeTextField" name="username"
      focused="true" visible="true" enabled="true" />
  </XCUIElementTypeApplication>
</AppiumAUT>"""

IOS_SINGLE_FOCUSED_WITHOUT_NAME = """<AppiumAUT>
  <XCUIElementTypeApplication type="XCUIElementTypeApplication" visible="true">
    <XCUIElementTypeTextField type="XCUIElementTypeTextField"
      focused="true" visible="true" enabled="true" />
  </XCUIElementTypeApplication>
</AppiumAUT>"""

IOS_SINGLE_UNFOCUSED = """<AppiumAUT>
  <XCUIElementTypeApplication type="XCUIElementTypeApplication" visible="true">
    <XCUIElementTypeSecureTextField type="XCUIElementTypeSecureTextField"
      name="password" visible="true" enabled="true" />
  </XCUIElementTypeApplication>
</AppiumAUT>"""

IOS_TWO_UNFOCUSED = """<AppiumAUT>
  <XCUIElementTypeApplication type="XCUIElementTypeApplication" visible="true">
    <XCUIElementTypeTextField type="XCUIElementTypeTextField" name="username"
      visible="true" enabled="true" />
    <XCUIElementTypeSecureTextField type="XCUIElementTypeSecureTextField"
      name="password" visible="true" enabled="true" />
  </XCUIElementTypeApplication>
</AppiumAUT>"""

IOS_TWO_WITH_ONE_FOCUSED = """<AppiumAUT>
  <XCUIElementTypeApplication type="XCUIElementTypeApplication" visible="true">
    <XCUIElementTypeTextField type="XCUIElementTypeTextField" name="username"
      visible="true" enabled="true" />
    <XCUIElementTypeSecureTextField type="XCUIElementTypeSecureTextField"
      name="password" focused="true" visible="true" enabled="true" />
  </XCUIElementTypeApplication>
</AppiumAUT>"""

ANDROID_SINGLE_EDIT_TEXT = """<hierarchy>
  <android.widget.EditText class="android.widget.EditText"
    resource-id="com.demo:id/phone" focused="true" enabled="true" />
</hierarchy>"""

ANDROID_TWO_UNFOCUSED = """<hierarchy>
  <android.widget.EditText class="android.widget.EditText"
    resource-id="com.demo:id/username" enabled="true" />
  <android.widget.EditText class="android.widget.EditText"
    resource-id="com.demo:id/password" enabled="true" />
</hierarchy>"""


class TestIosInputInference:
    def test_focused_field_uses_accessibility_id(self):
        result = AIService._infer_input_locator(IOS_SINGLE_FOCUSED, "ios")
        assert result == {
            "locator": {"strategy": "accessibility_id", "value": "username"},
            "focused": True,
        }

    def test_focused_field_without_name_uses_focused_xpath(self):
        result = AIService._infer_input_locator(
            IOS_SINGLE_FOCUSED_WITHOUT_NAME, "ios"
        )
        assert result == {
            "locator": {
                "strategy": "xpath",
                "value": "//XCUIElementTypeTextField[@focused='true']",
            },
            "focused": True,
        }

    def test_single_unfocused_field_is_accepted(self):
        result = AIService._infer_input_locator(IOS_SINGLE_UNFOCUSED, "ios")
        assert result == {
            "locator": {
                "strategy": "accessibility_id",
                "value": "password",
            },
            "focused": False,
        }

    def test_two_unfocused_fields_are_ambiguous(self):
        assert AIService._infer_input_locator(IOS_TWO_UNFOCUSED, "ios") is None

    def test_two_fields_with_one_focused_uses_focused(self):
        result = AIService._infer_input_locator(IOS_TWO_WITH_ONE_FOCUSED, "ios")
        assert result["locator"] == {
            "strategy": "accessibility_id",
            "value": "password",
        }
        assert result["focused"] is True


class TestAndroidInputInference:
    def test_single_edit_text_uses_resource_id(self):
        result = AIService._infer_input_locator(ANDROID_SINGLE_EDIT_TEXT, "android")
        assert result == {
            "locator": {"strategy": "id", "value": "com.demo:id/phone"},
            "focused": True,
        }

    def test_two_unfocused_edit_texts_are_ambiguous(self):
        assert (
            AIService._infer_input_locator(ANDROID_TWO_UNFOCUSED, "android") is None
        )

    def test_unknown_platform_is_not_inferred(self):
        assert AIService._infer_input_locator(IOS_SINGLE_FOCUSED, "windows") is None
