"""iOS predicate / class chain / Android UIAutomator 定位器校验测试。

此前这三类策略完全绕过静态校验，模型可以引用不存在的属性或动态行情值，
直到执行阶段才失败。测试覆盖：属性/值存在性、平台交叉、几何属性与动态值。
"""

import pytest

from app.services.ai_service import AIService
from app.utils.locator_stability import assert_reusable_locator

IOS_PAGE = """<AppiumAUT>
  <XCUIElementTypeApplication type="XCUIElementTypeApplication" visible="true">
    <XCUIElementTypeButton type="XCUIElementTypeButton" name="Login" label="登录"
      value="" visible="true" enabled="true" />
    <XCUIElementTypeStaticText type="XCUIElementTypeStaticText" name="balance"
      label="余额 9,999" visible="true" />
  </XCUIElementTypeApplication>
</AppiumAUT>"""

ANDROID_PAGE = """<hierarchy rotation="0">
  <android.widget.FrameLayout displayed="true" package="com.demo">
    <android.widget.Button text="Login" resource-id="com.demo:id/login"
      class="android.widget.Button" content-desc="login_button"
      clickable="true" displayed="true" enabled="true" />
    <android.widget.TextView text="余额 9,999" resource-id="com.demo:id/balance"
      class="android.widget.TextView" displayed="true" />
  </android.widget.FrameLayout>
</hierarchy>"""


def _action(strategy: str, value: str) -> dict:
    return {
        "status": "ready",
        "action": "click",
        "locator": {"strategy": strategy, "value": value},
    }


def _validate(action: dict, page: str, platform: str, semantic: str = "") -> None:
    AIService.validate_actions_against_current_page(
        action,
        page_source=page,
        platform=platform,
        semantic_context=semantic,
    )


class TestSimpleStrategies:
    def test_resource_id_alias_is_validated(self):
        _validate(
            _action("resource-id", "com.demo:id/login"),
            ANDROID_PAGE,
            "android",
        )

    def test_missing_resource_id_alias_is_rejected(self):
        with pytest.raises(ValueError):
            _validate(
                _action("resource-id", "com.demo:id/missing"),
                ANDROID_PAGE,
                "android",
            )

    def test_android_content_desc_is_validated(self):
        _validate(_action("content-desc", "login_button"), ANDROID_PAGE, "android")

    def test_missing_content_desc_is_rejected(self):
        with pytest.raises(ValueError):
            _validate(_action("content-desc", "missing"), ANDROID_PAGE, "android")


class TestIosPredicate:
    def test_existing_name_passes(self):
        _validate(_action("-ios predicate string", 'name == "Login"'), IOS_PAGE, "ios")

    def test_existing_label_with_beginswith_passes(self):
        _validate(
            _action("-ios predicate string", 'label BEGINSWITH "登录"'),
            IOS_PAGE,
            "ios",
        )

    def test_missing_name_reports_label_confusion(self):
        with pytest.raises(ValueError) as exc:
            _validate(_action("-ios predicate string", 'name == "登录"'), IOS_PAGE, "ios")
        assert "label" in str(exc.value)

    def test_ios_strategy_on_android_is_rejected(self):
        with pytest.raises(ValueError) as exc:
            _validate(_action("-ios predicate string", 'name == "Login"'), ANDROID_PAGE, "android")
        assert "只能用于 ios" in str(exc.value)

    def test_geometry_attribute_is_rejected(self):
        with pytest.raises(ValueError) as exc:
            _validate(
                _action("-ios predicate string", "width > 100"),
                IOS_PAGE,
                "ios",
            )
        assert "几何" in str(exc.value) or "坐标" in str(exc.value)


class TestIosClassChain:
    def test_existing_name_passes(self):
        _validate(
            _action(
                "-ios class chain",
                '**/XCUIElementTypeButton[`name == "Login"`]',
            ),
            IOS_PAGE,
            "ios",
        )

    def test_missing_value_is_rejected(self):
        with pytest.raises(ValueError):
            _validate(
                _action(
                    "-ios class chain",
                    '**/XCUIElementTypeButton[`name == "Missing"`]',
                ),
                IOS_PAGE,
                "ios",
            )


class TestAndroidUiAutomator:
    def test_existing_resource_id_passes(self):
        _validate(
            _action(
                "-android uiautomator",
                'new UiSelector().resourceId("com.demo:id/login")',
            ),
            ANDROID_PAGE,
            "android",
        )

    def test_existing_text_passes(self):
        _validate(
            _action("-android uiautomator", 'new UiSelector().text("Login")'),
            ANDROID_PAGE,
            "android",
        )

    def test_missing_description_reports_confusion(self):
        with pytest.raises(ValueError) as exc:
            _validate(
                _action(
                    "-android uiautomator",
                    'new UiSelector().description("Login")',
                ),
                ANDROID_PAGE,
                "android",
            )
        assert "text" in str(exc.value)

    def test_android_strategy_on_ios_is_rejected(self):
        with pytest.raises(ValueError) as exc:
            _validate(
                _action("-android uiautomator", 'new UiSelector().text("Login")'),
                IOS_PAGE,
                "ios",
            )
        assert "只能用于 android" in str(exc.value)


class TestUnsupportedStrategy:
    def test_unknown_strategy_is_rejected_before_execution(self):
        with pytest.raises(ValueError) as exc:
            _validate(
                _action("-ios predicate", 'name == "Login"'),
                IOS_PAGE,
                "ios",
            )
        assert "不支持的定位策略" in str(exc.value)


class TestDynamicValues:
    def test_predicate_dynamic_value_is_rejected(self):
        with pytest.raises(ValueError):
            assert_reusable_locator(
                {"strategy": "-ios predicate string", "value": 'label == "9,999"'},
                "查看余额",
                action_name="动作",
            )

    def test_predicate_declared_value_is_allowed(self):
        assert_reusable_locator(
            {"strategy": "-ios predicate string", "value": 'label == "9999"'},
            "查看余额 9999",
            action_name="动作",
        )

    def test_uiautomator_dynamic_value_is_rejected(self):
        with pytest.raises(ValueError):
            assert_reusable_locator(
                {"strategy": "-android uiautomator", "value": 'new UiSelector().text("9,999")'},
                "查看余额",
                action_name="动作",
            )

    def test_class_chain_dynamic_value_is_rejected(self):
        with pytest.raises(ValueError):
            assert_reusable_locator(
                {
                    "strategy": "-ios class chain",
                    "value": '**/XCUIElementTypeStaticText[`label == "9,999"`]',
                },
                "查看余额",
                action_name="动作",
            )
