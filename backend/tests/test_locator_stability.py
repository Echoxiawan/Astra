import pytest

from app.utils.locator_stability import (
    assert_reusable_locator,
    completed_declared_ios_keyboard_input,
    completed_declared_numeric_input_transaction,
    declared_ios_keyboard_input_progress,
    declared_input_key_repeat_limit,
)


def ios_watchlist_locator(price: str) -> dict:
    return {
        "strategy": "xpath",
        "value": (
            "//XCUIElementTypeCell[.//XCUIElementTypeStaticText"
            "[@name='HSARWatchlist.HSARWatchlistContentController:8040']]"
            "//XCUIElementTypeStaticText"
            f"[@name='HSARWatchlist.HSARWatchlistContentController:{price}']"
        ),
    }


@pytest.mark.parametrize("price", ["13.44", "13.48", "1,234.56"])
def test_rejects_runtime_price_not_declared_by_step(price):
    with pytest.raises(ValueError, match="动态显示值") as exc:
        assert_reusable_locator(
            ios_watchlist_locator(price),
            "点击股票8040的Ask卖一档价格 进入Trade下单页",
        )

    assert price in str(exc.value)
    assert "8040" not in str(exc.value).split("动态显示值", 1)[-1].split("（", 1)[0]


@pytest.mark.parametrize(
    ("value", "context"),
    [
        ("HSARWatchlist.HSARWatchlistContentController:8040", "点击股票8040"),
        ("Country/Region:+86", "点击+86区号"),
        ("18451688828", "输入手机号18451688828"),
        ("Total:1,234.56", "验证总金额1,234.56"),
    ],
)
def test_allows_numeric_business_value_declared_by_step(value, context):
    assert_reusable_locator(
        {"strategy": "accessibility_id", "value": value},
        context,
    )


@pytest.mark.parametrize(
    "value",
    ["Balance:$123.45", "Change:2.17%", "Updated:2026-09-01", "Time:14:30"],
)
def test_rejects_other_runtime_display_values(value):
    with pytest.raises(ValueError, match="动态显示值"):
        assert_reusable_locator(
            {"strategy": "accessibility_id", "value": value},
            "打开账户详情",
        )


def test_skips_stability_check_without_semantic_context():
    assert_reusable_locator(ios_watchlist_locator("13.48"))


def test_structural_locator_without_runtime_value_is_allowed():
    assert_reusable_locator(
        {
            "strategy": "xpath",
            "value": (
                "(//XCUIElementTypeCell[.//XCUIElementTypeStaticText"
                "[@name='HSARWatchlist.HSARWatchlistContentController:8040']]"
                "//XCUIElementTypeStaticText[starts-with(@name, "
                "'HSARWatchlist.HSARWatchlistContentController:')])[last()]"
            ),
        },
        "点击股票8040的Ask卖一档价格",
    )


@pytest.mark.parametrize(
    "xpath",
    [
        "//XCUIElementTypeStaticText[contains(@name, 'Price:13.48')]",
        "//XCUIElementTypeStaticText[starts-with(@label, '13.48')]",
        "//XCUIElementTypeStaticText[text()='13.48']",
    ],
)
def test_rejects_runtime_value_hidden_in_xpath_string_function(xpath):
    with pytest.raises(ValueError, match="动态显示值"):
        assert_reusable_locator(
            {"strategy": "xpath", "value": xpath},
            "点击Ask卖一档价格",
        )


def test_short_number_is_not_declared_by_longer_number():
    with pytest.raises(ValueError, match="动态显示值"):
        assert_reusable_locator(
            {"strategy": "accessibility_id", "value": "Balance:1"},
            "输入验证码111111",
        )


def test_allows_repeated_ios_keyboard_key_for_declared_input_sequence():
    assert_reusable_locator(
        {
            "strategy": "xpath",
            "value": (
                "//XCUIElementTypeKeyboard//XCUIElementTypeKey"
                "[@name='7' and @visible='true']"
            ),
        },
        "输入验证码7777",
    )


def test_does_not_treat_page_number_as_keyboard_input_key():
    with pytest.raises(ValueError, match="动态显示值"):
        assert_reusable_locator(
            {"strategy": "accessibility_id", "value": "Balance:7"},
            "输入验证码7777",
        )


def test_keyboard_key_exception_does_not_allow_other_dynamic_xpath_values():
    with pytest.raises(ValueError, match="13.48"):
        assert_reusable_locator(
            {
                "strategy": "xpath",
                "value": (
                    "//XCUIElementTypeKeyboard[@value='13.48']"
                    "//XCUIElementTypeKey[@name='7']"
                ),
            },
            "输入验证码7777",
        )


@pytest.mark.parametrize(
    "context",
    [
        "点击 center 777 区域",
        "输入验证码777，结果显示3位验证码",
    ],
)
def test_keyboard_repeat_limit_only_uses_explicitly_declared_input_value(context):
    locator = {
        "strategy": "xpath",
        "value": (
            "//XCUIElementTypeKeyboard//XCUIElementTypeKey"
            "[@name='3']"
        ),
    }

    assert declared_input_key_repeat_limit(locator, context) == 0


def test_completed_keyboard_input_requires_exact_declared_order():
    def key(value):
        return {
            "action": "tap",
            "locator": {
                "strategy": "xpath",
                "value": (
                    "//XCUIElementTypeKeyboard//XCUIElementTypeKey"
                    f"[@name='{value}']"
                ),
            },
        }

    assert completed_declared_ios_keyboard_input(
        [key("1"), key("2"), key("1")], "输入 PIN 121"
    ) == "121"
    assert completed_declared_ios_keyboard_input(
        [key("1"), key("2")], "输入 PIN 121"
    ) is None
    assert completed_declared_ios_keyboard_input(
        [key("1"), key("1"), key("2")], "输入 PIN 121"
    ) is None
    assert completed_declared_ios_keyboard_input(
        [key("1"), key("2"), key("1")], "点击区域 121"
    ) is None
    assert declared_ios_keyboard_input_progress(
        [key("1"), key("2")], "输入 PIN 121"
    ) == ("121", "12")
    assert declared_ios_keyboard_input_progress(
        [key("2")], "输入 PIN 121"
    ) is None


def test_completed_direct_input_transaction_rejects_compound_instruction():
    locator = {"strategy": "xpath", "value": "//XCUIElementTypeOther[@name='otp']"}
    action = {"action": "input", "locator": locator, "text": "111111"}

    assert completed_declared_numeric_input_transaction(
        [action], "验证码输入111111"
    ) == "111111"
    assert completed_declared_numeric_input_transaction(
        [
            {"action": "tap", "locator": locator.copy()},
            {
                **action,
                "focus_already_established": True,
            },
        ],
        "验证码输入111111",
    ) == "111111"
    assert completed_declared_numeric_input_transaction(
        [action], "输入111111后点击确认"
    ) is None
    assert completed_declared_numeric_input_transaction(
        [{"action": "input", "text": "11111"}], "输入111111"
    ) is None
    assert completed_declared_numeric_input_transaction(
        [
            {
                "action": "tap",
                "locator": {"strategy": "accessibility_id", "value": "other"},
            },
            action,
        ],
        "验证码输入111111",
    ) is None
    assert completed_declared_numeric_input_transaction(
        [action, {"action": "click", "locator": locator.copy()}],
        "验证码输入111111",
    ) is None


@pytest.mark.parametrize(
    "xpath",
    [
        "//XCUIElementTypeOther[@x='0' and @y='246']",
        "//XCUIElementTypeOther[@width='390' and @height='598']",
        "//android.view.View[@bounds='[0,246][390,844]']",
    ],
)
def test_rejects_coordinate_or_size_based_xpath_even_without_semantic_context(xpath):
    with pytest.raises(ValueError, match="坐标或尺寸属性"):
        assert_reusable_locator({"strategy": "xpath", "value": xpath})
