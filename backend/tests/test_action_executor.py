from types import SimpleNamespace
from unittest.mock import Mock, PropertyMock, call

import pytest
from selenium.common.exceptions import NoSuchElementException, WebDriverException

from app.core.executor import ActionExecutor


@pytest.mark.parametrize(
    "action",
    [
        {"action": "click", "coordinate": {"x": 0.5, "y": 0.5}},
        {"action": "input", "coordinate": {"x": 0.5, "y": 0.5}, "text": "111"},
        {"action": "swipe", "coordinate": {"x": 0.5, "y": 0.8, "end_x": 0.5, "end_y": 0.2}},
        {"action": "long_press", "coordinate": {"x": 0.5, "y": 0.5}},
        {
            "action": "click",
            "locator": {"strategy": "id", "value": "login"},
            "coordinate": {"x": 0.5, "y": 0.5},
        },
    ],
)
def test_executor_rejects_coordinate_actions_even_with_locator(action):
    executor = ActionExecutor(Mock(), {"platform": "android"})

    with pytest.raises(ValueError, match="禁止使用坐标"):
        executor.execute(action)


@pytest.mark.parametrize("kind", ["click", "input", "swipe", "long_press"])
def test_executor_requires_locator_for_every_interaction(kind):
    executor = ActionExecutor(Mock(), {"platform": "android"})

    with pytest.raises(ValueError, match="缺少有效元素定位器"):
        executor.execute({"action": kind})


@pytest.mark.parametrize(
    "platform, command",
    [("android", "mobile: scrollGesture"), ("ios", "mobile: swipe")],
)
def test_swipe_is_scoped_to_located_container(platform, command):
    app_driver = Mock()
    target = SimpleNamespace(id="scroll-container-element")
    app_driver.find_element.return_value = target
    executor = ActionExecutor(app_driver, {"platform": platform})
    locator = {"strategy": "id", "value": "scroll-container"}

    assert executor.execute({
        "action": "swipe",
        "locator": locator,
        "swipe_direction": "up",
    }) is True

    app_driver.find_element.assert_called_once_with(
        "id", "scroll-container", timeout=10, condition="visible"
    )
    args = app_driver.driver.execute_script.call_args.args
    assert args[0] == command
    assert args[1]["elementId"] == "scroll-container-element"
    assert args[1]["direction"] == "up"


@pytest.mark.parametrize(
    "value",
    [
        "//*[@focused='true' and self::android.widget.EditText]",
        '//android.widget.EditText[@focused = "TRUE"]',
    ],
)
def test_focused_xpath_inputs_into_active_control_without_refinding(value):
    driver = Mock()
    driver.driver = SimpleNamespace()
    executor = ActionExecutor(driver, {"platform": "android"})
    executor._send_keys_to_focused = Mock()

    assert executor.execute({
        "action": "input",
        "locator": {"strategy": "xpath", "value": value},
        "text": "111",
    }) is True

    executor._send_keys_to_focused.assert_called_once_with("111", locator={
        "strategy": "xpath", "value": value,
    })
    driver.input_text.assert_not_called()
    driver.find_element.assert_not_called()


def test_regular_android_input_uses_verified_platform_channel():
    driver = Mock()
    driver.driver = SimpleNamespace()
    executor = ActionExecutor(driver, {"platform": "android"})
    executor._send_keys_android = Mock()
    target = Mock()
    driver.find_element.return_value = target
    locator = {"strategy": "id", "value": "com.example:id/search"}

    assert executor.execute({
        "action": "input",
        "locator": locator,
        "text": "AAPL",
    }) is True

    target.clear.assert_called_once_with()
    target.click.assert_called_once_with()
    executor._send_keys_android.assert_called_once_with("AAPL", locator=locator)
    driver.input_text.assert_not_called()


def test_previously_focused_stable_locator_prefers_element_input():
    driver = Mock()
    driver.driver = SimpleNamespace()
    executor = ActionExecutor(driver, {"platform": "android"})
    executor._send_keys_android = Mock()
    executor._android_input_observed = Mock(return_value=True)
    executor._clear_android_input_and_confirm = Mock(return_value=True)
    locator = {"strategy": "id", "value": "com.example:id/otp"}
    target = Mock()
    target.get_attribute.side_effect = lambda name: (
        "android.widget.EditText" if name in {"className", "class"} else ""
    )
    driver.find_element.return_value = target

    assert executor.execute({
        "action": "input",
        "locator": locator,
        "text": "111111",
        "focus_already_established": True,
    }) is True

    executor._clear_android_input_and_confirm.assert_called_once_with(locator, target)
    executor._send_keys_android.assert_called_once_with("111111", locator=locator)


def test_previously_focused_platform_input_failure_is_not_replayed():
    driver = Mock()
    driver.driver = SimpleNamespace()
    executor = ActionExecutor(driver, {"platform": "android"})
    executor._send_keys_android = Mock(side_effect=RuntimeError("所有输入通道失败"))
    executor._android_input_observed = Mock(return_value=False)
    executor._prepare_android_input_retry = Mock()
    executor._clear_android_input_and_confirm = Mock(return_value=True)
    locator = {"strategy": "id", "value": "com.example:id/otp"}
    target = Mock()
    target.get_attribute.side_effect = lambda name: (
        "android.widget.EditText" if name in {"className", "class"} else ""
    )
    driver.find_element.return_value = target

    with pytest.raises(RuntimeError, match="无法向已定位输入控件写入"):
        executor.execute({
            "action": "input",
            "locator": locator,
            "text": "111111",
            "focus_already_established": True,
        })

    executor._send_keys_android.assert_called_once_with("111111", locator=locator)
    executor._prepare_android_input_retry.assert_not_called()


def test_android_overwrite_uses_select_all_delete_when_clear_does_not_clear_formatted_value():
    """格式化的已有值无法 clear 时，通用全选删除后才能开始新输入。"""
    app_driver = Mock()
    raw_driver = Mock()
    app_driver.driver = raw_driver
    executor = ActionExecutor(app_driver, {"platform": "android"})
    locator = {"strategy": "id", "value": "com.example:id/quantity"}
    target = Mock()
    target.text = "100,010"

    def get_attribute(name):
        if name in {"className", "class"}:
            return "android.widget.EditText"
        return ""

    target.get_attribute.side_effect = get_attribute
    app_driver.find_element.return_value = target

    def press_keycode(keycode, *args):
        if keycode == 67:
            target.text = ""

    raw_driver.press_keycode.side_effect = press_keycode

    assert executor._clear_android_input_and_confirm(locator, target) is True

    target.clear.assert_called_once_with()
    assert raw_driver.press_keycode.call_args_list == [call(29, 4096), call(67)]
    assert target.click.call_count == 2


def test_android_overwrite_stops_before_send_when_existing_value_cannot_be_cleared():
    """无法证明输入框清空时，绝不能把新文本追加到已有内容。"""
    app_driver = Mock()
    app_driver.driver = Mock()
    executor = ActionExecutor(app_driver, {"platform": "android"})
    executor._send_keys_android = Mock()
    locator = {"strategy": "id", "value": "com.example:id/quantity"}
    target = Mock()
    target.text = "100,010"
    target.get_attribute.side_effect = lambda name: (
        "android.widget.EditText" if name in {"className", "class"} else ""
    )
    app_driver.find_element.return_value = target

    with pytest.raises(RuntimeError, match="无法确认目标输入框已清空"):
        executor.execute({"action": "input", "locator": locator, "text": "1000"})

    executor._send_keys_android.assert_not_called()


def test_android_mobile_type_error_does_not_append_when_password_was_written():
    """驱动报错不代表 mobile:type 未提交，必须先回读避免重复密码。"""
    app_driver = Mock()
    raw_driver = Mock()
    raw_driver.execute_script.side_effect = RuntimeError("driver returned late error")
    app_driver.driver = raw_driver
    executor = ActionExecutor(app_driver, {"platform": "android"})
    executor._android_input_observed = Mock(return_value=True)
    locator = {"strategy": "id", "value": "com.example:id/password"}

    executor._send_keys_android("Aa123456@", locator=locator)

    raw_driver.switch_to.active_element.send_keys.assert_not_called()
    executor._android_input_observed.assert_called_once_with(locator, "Aa123456@")


def test_android_input_fallback_requires_confirmed_clear_before_resend():
    """无法确认 clear 生效时，不允许把敏感文本交给下一输入通道。"""
    app_driver = Mock()
    raw_driver = Mock()
    raw_driver.execute_script.return_value = None
    app_driver.driver = raw_driver
    target = Mock()
    target.get_attribute.side_effect = lambda name: (
        "android.widget.EditText" if name in {"className", "class"} else ""
    )
    app_driver.find_element.return_value = target
    executor = ActionExecutor(app_driver, {"platform": "android"})
    executor._android_input_observed = Mock(return_value=False)
    executor._android_input_is_empty = Mock(return_value=False)
    locator = {"strategy": "id", "value": "com.example:id/password"}

    with pytest.raises(RuntimeError, match="无法确认目标已清空"):
        executor._send_keys_android("Aa123456@", locator=locator)

    target.clear.assert_called_once_with()
    raw_driver.switch_to.active_element.send_keys.assert_not_called()


def test_ios_container_input_does_not_click_unrelated_text_field_when_active_missing():
    """容器型密码框没有 active element 时，只能保持已点击目标继续键盘输入。"""
    app_driver = Mock()
    raw_driver = Mock()
    switch_to = Mock()
    type(switch_to).active_element = PropertyMock(
        side_effect=RuntimeError("active element not found")
    )
    raw_driver.switch_to = switch_to
    raw_driver.find_element.side_effect = RuntimeError("键盘按键未暴露为元素")
    raw_driver.is_keyboard_shown.return_value = True
    app_driver.find_element.return_value = Mock(
        id="container",
        get_attribute=Mock(return_value="XCUIElementTypeCollectionView"),
    )
    app_driver.driver = raw_driver
    executor = ActionExecutor(app_driver, {"platform": "ios"})

    executor._send_keys_ios(
        "111111",
        locator={
            "strategy": "class_name",
            "value": "XCUIElementTypeCollectionView",
        },
    )

    assert raw_driver.execute_script.call_count == 6
    assert all(
        call.args[0] == "mobile: keys"
        for call in raw_driver.execute_script.call_args_list
    )
    assert all(
        call.args[0] != "-ios class chain"
        for call in raw_driver.find_element.call_args_list
    )


def test_ios_input_without_locator_or_keyboard_fails_safely():
    app_driver = Mock()
    raw_driver = Mock()
    switch_to = Mock()
    type(switch_to).active_element = PropertyMock(
        side_effect=RuntimeError("active element not found")
    )
    raw_driver.switch_to = switch_to
    raw_driver.is_keyboard_shown.return_value = False
    app_driver.driver = raw_driver
    executor = ActionExecutor(app_driver, {"platform": "ios"})

    with pytest.raises(RuntimeError, match="键盘未出现.*停止输入"):
        executor._send_keys_ios("111111")

    raw_driver.find_element.assert_not_called()
    raw_driver.execute_script.assert_not_called()


def test_ios_focused_input_revalidates_unique_target_before_sending():
    app_driver = Mock()
    raw_driver = Mock()
    first = Mock()
    second = Mock()
    first.is_displayed.return_value = True
    second.is_displayed.return_value = True
    raw_driver.find_elements.return_value = [first, second]
    app_driver._resolve_by.return_value = "xpath"
    app_driver.driver = raw_driver
    executor = ActionExecutor(app_driver, {"platform": "ios"})
    executor._send_keys_to_focused = Mock()

    with pytest.raises(ValueError, match="命中 2 个可见元素"):
        executor.execute({
            "action": "input",
            "locator": {"strategy": "xpath", "value": "//shared-input"},
            "text": "111111",
            "focus_already_established": True,
            "require_unique_target": True,
        })

    executor._send_keys_to_focused.assert_not_called()


def test_ios_unique_option_row_clicks_only_the_resolved_row():
    app_driver = Mock()
    raw_driver = Mock()
    disabled_help_button = Mock()
    disabled_help_button.is_displayed.return_value = True
    disabled_help_button.is_enabled.return_value = False
    market_row = Mock()
    market_row.is_displayed.return_value = True
    market_row.is_enabled.return_value = True
    raw_driver.find_elements.return_value = [disabled_help_button, market_row]
    app_driver._resolve_by.return_value = "xpath"
    app_driver._resolve_ios_click_target.return_value = market_row
    app_driver.driver = raw_driver
    executor = ActionExecutor(app_driver, {"platform": "ios"})

    executor.execute({
        "action": "click",
        "locator": {
            "strategy": "xpath",
            "value": (
                "//XCUIElementTypeStaticText[@name='Type:Market']"
                "/ancestor::XCUIElementTypeOther["
                ".//XCUIElementTypeStaticText"
                "[@name='Type:Trade at the current market price.']"
                " and @visible='true'][1]"
            ),
        },
        "require_unique_target": True,
    })

    market_row.click.assert_called_once_with()
    disabled_help_button.click.assert_not_called()


def test_ios_unique_leaf_click_still_resolves_interactive_owner():
    app_driver = Mock()
    raw_driver = Mock()
    leaf = Mock()
    leaf.is_displayed.return_value = True
    leaf.is_enabled.return_value = True
    owner = Mock()
    raw_driver.find_elements.return_value = [leaf]
    app_driver._resolve_by.return_value = "xpath"
    app_driver._resolve_ios_click_target.return_value = owner
    app_driver.driver = raw_driver
    executor = ActionExecutor(app_driver, {"platform": "ios"})
    locator = {
        "strategy": "xpath",
        "value": "//XCUIElementTypeStaticText[@name='Cash Transaction']",
    }

    assert executor.execute({
        "action": "click",
        "locator": locator,
        "require_unique_target": True,
    }) is True

    app_driver._resolve_ios_click_target.assert_called_once_with(
        locator["strategy"], locator["value"], leaf
    )
    owner.click.assert_called_once_with()
    leaf.click.assert_not_called()


def test_ios_duplicate_accessibility_nodes_with_same_owner_click_once():
    app_driver = Mock()
    raw_driver = Mock()
    first_leaf = Mock()
    second_leaf = Mock()
    owner = Mock()
    owner.id = "login-owner"
    owner.rect = {"x": 20, "y": 500, "width": 300, "height": 48}
    for leaf in (first_leaf, second_leaf):
        leaf.is_displayed.return_value = True
        leaf.is_enabled.return_value = True
    raw_driver.find_elements.return_value = [first_leaf, second_leaf]
    app_driver._resolve_by.return_value = "accessibility id"
    app_driver._resolve_ios_click_target.side_effect = [owner, owner, owner]
    app_driver.driver = raw_driver
    executor = ActionExecutor(app_driver, {"platform": "ios"})

    assert executor.execute({
        "action": "click",
        "locator": {
            "strategy": "accessibility_id",
            "value": "Login:Log in or Sign up",
        },
        "require_unique_target": True,
    }) is True

    owner.click.assert_called_once_with()


def test_ios_duplicate_accessibility_nodes_with_same_rect_click_once():
    app_driver = Mock()
    raw_driver = Mock()
    first = Mock()
    first.id = "wda-first"
    first.rect = {"x": 20, "y": 500, "width": 300, "height": 48}
    second = Mock()
    second.id = "wda-second"
    second.rect = dict(first.rect)
    for target in (first, second):
        target.is_displayed.return_value = True
        target.is_enabled.return_value = True
    raw_driver.find_elements.return_value = [first, second]
    app_driver._resolve_by.return_value = "accessibility id"
    app_driver._resolve_ios_click_target.side_effect = [first, second, first]
    app_driver.driver = raw_driver
    executor = ActionExecutor(app_driver, {"platform": "ios"})

    assert executor.execute({
        "action": "click",
        "locator": {"strategy": "accessibility_id", "value": "Login"},
        "require_unique_target": True,
    }) is True

    first.click.assert_called_once_with()
    second.click.assert_not_called()


def test_ios_button_and_contained_static_text_are_one_click_target():
    app_driver = Mock()
    raw_driver = Mock()
    button = Mock(id="button")
    button.rect = {"x": 30, "y": 420, "width": 310, "height": 52}
    label = Mock(id="label")
    label.rect = {"x": 120, "y": 435, "width": 130, "height": 22}
    for target in (button, label):
        target.is_displayed.return_value = True
        target.is_enabled.return_value = True
    button.get_attribute.side_effect = lambda name: (
        "XCUIElementTypeButton" if name == "type" else ""
    )
    label.get_attribute.side_effect = lambda name: (
        "XCUIElementTypeStaticText" if name == "type" else ""
    )
    raw_driver.find_elements.return_value = [button, label]
    app_driver._resolve_by.return_value = "accessibility id"
    app_driver._resolve_ios_click_target.side_effect = [button, label, button]
    app_driver.driver = raw_driver
    executor = ActionExecutor(app_driver, {"platform": "ios"})

    assert executor.execute({
        "action": "click",
        "locator": {"strategy": "accessibility_id", "value": "shared-label"},
        "require_unique_target": True,
    }) is True

    button.click.assert_called_once_with()
    label.click.assert_not_called()


def test_ios_contained_leaf_stays_ambiguous_with_two_possible_owners():
    executor = ActionExecutor(Mock(), {"platform": "ios"})
    first = Mock()
    second = Mock()
    leaf = Mock()
    first.rect = {"x": 0, "y": 0, "width": 200, "height": 80}
    second.rect = {"x": 20, "y": 10, "width": 160, "height": 60}
    leaf.rect = {"x": 50, "y": 25, "width": 100, "height": 20}
    first.get_attribute.return_value = "XCUIElementTypeButton"
    second.get_attribute.return_value = "XCUIElementTypeCell"
    leaf.get_attribute.return_value = "XCUIElementTypeStaticText"

    assert executor._collapse_ios_contained_display_leaves(
        [first, second, leaf]
    ) == [first, second, leaf]


def test_android_input_does_not_accept_ime_composing_text_as_target_value():
    app_driver = Mock()
    raw_driver = Mock()
    target = Mock()
    target.text = "Symbol or company name"
    target.get_attribute.side_effect = lambda name: (
        "android.widget.EditText" if name in {"className", "class"} else "false"
    )
    app_driver.find_element.return_value = target
    app_driver.driver = raw_driver
    executor = ActionExecutor(app_driver, {"platform": "android"})

    assert executor._android_input_observed(
        {"strategy": "id", "value": "search"}, "AAPL", timeout=0.01
    ) is False

    # 即使系统输入法窗口/整页 XML 中出现 AAPL，也只能以目标 EditText 回读为准。
    raw_driver.page_source = "<android.inputmethod text='AAPL'/>"
    assert executor._android_input_observed(
        {"strategy": "id", "value": "search"}, "AAPL", timeout=0.01
    ) is False


def test_ios_same_name_buttons_at_different_rects_remain_ambiguous():
    app_driver = Mock()
    raw_driver = Mock()
    first = Mock()
    first.id = "first-login"
    first.rect = {"x": 20, "y": 400, "width": 300, "height": 48}
    second = Mock()
    second.id = "second-login"
    second.rect = {"x": 20, "y": 500, "width": 300, "height": 48}
    for target in (first, second):
        target.is_displayed.return_value = True
        target.is_enabled.return_value = True
    raw_driver.find_elements.return_value = [first, second]
    app_driver._resolve_by.return_value = "accessibility id"
    app_driver._resolve_ios_click_target.side_effect = [first, second]
    app_driver.driver = raw_driver
    executor = ActionExecutor(app_driver, {"platform": "ios"})

    with pytest.raises(ValueError, match="命中 2 个可见元素"):
        executor.execute({
            "action": "click",
            "locator": {"strategy": "accessibility_id", "value": "Login"},
            "require_unique_target": True,
        })

    first.click.assert_not_called()
    second.click.assert_not_called()


def test_ios_broad_xpath_same_rect_targets_remain_ambiguous():
    app_driver = Mock()
    raw_driver = Mock()
    first = Mock()
    first.id = "first-overlay"
    first.rect = {"x": 20, "y": 500, "width": 300, "height": 48}
    second = Mock()
    second.id = "second-overlay"
    second.rect = dict(first.rect)
    for target in (first, second):
        target.is_displayed.return_value = True
        target.is_enabled.return_value = True
    raw_driver.find_elements.return_value = [first, second]
    app_driver._resolve_by.return_value = "xpath"
    app_driver._resolve_ios_click_target.side_effect = [first, second]
    app_driver.driver = raw_driver
    executor = ActionExecutor(app_driver, {"platform": "ios"})

    with pytest.raises(ValueError, match="命中 2 个可见元素"):
        executor.execute({
            "action": "click",
            "locator": {"strategy": "xpath", "value": "//shared-control"},
            "require_unique_target": True,
        })


def test_ios_disabled_text_field_click_uses_verified_element_pointer():
    app_driver = Mock()
    raw_driver = Mock()
    target = Mock(id="input-proxy")
    target.is_displayed.return_value = True
    target.is_enabled.return_value = False
    target.get_attribute.side_effect = lambda name: (
        "XCUIElementTypeTextField" if name == "type" else ""
    )
    raw_driver.find_elements.return_value = [target]
    app_driver._resolve_by.return_value = "xpath"
    app_driver._resolve_ios_click_target.return_value = target
    app_driver.click_ios_input_proxy.return_value = True
    app_driver.driver = raw_driver
    executor = ActionExecutor(app_driver, {"platform": "ios"})

    assert executor.execute({
        "action": "click",
        "locator": {"strategy": "xpath", "value": "//input"},
        "require_unique_target": True,
    }) is True

    app_driver.click_ios_input_proxy.assert_called_once_with(target)
    target.click.assert_not_called()


def test_ios_disabled_input_proxy_uses_locator_type_when_wda_type_is_unavailable():
    app_driver = Mock()
    raw_driver = Mock()
    target = Mock(id="input-proxy")
    target.is_displayed.return_value = True
    target.is_enabled.return_value = False
    target.get_attribute.side_effect = WebDriverException("WDA type unavailable")
    raw_driver.find_elements.return_value = [target]
    app_driver._resolve_by.return_value = "xpath"
    app_driver._resolve_ios_click_target.return_value = target
    app_driver.click_ios_input_proxy.return_value = True
    app_driver.driver = raw_driver
    executor = ActionExecutor(app_driver, {"platform": "ios"})

    assert executor.execute({
        "action": "click",
        "locator": {
            "strategy": "xpath",
            "value": "//XCUIElementTypeTextField[@name='search']",
        },
        "require_unique_target": True,
    }) is True

    app_driver.click_ios_input_proxy.assert_called_once_with(target)
    target.click.assert_not_called()


def test_ios_disabled_non_input_is_not_allowed_by_generic_xpath():
    app_driver = Mock()
    raw_driver = Mock()
    target = Mock(id="disabled-control")
    target.is_displayed.return_value = True
    target.is_enabled.return_value = False
    target.get_attribute.side_effect = WebDriverException("WDA type unavailable")
    raw_driver.find_elements.return_value = [target]
    app_driver._resolve_by.return_value = "xpath"
    app_driver.driver = raw_driver
    executor = ActionExecutor(app_driver, {"platform": "ios"})

    with pytest.raises(NoSuchElementException, match="不存在或不可交互"):
        executor.execute({
            "action": "click",
            "locator": {"strategy": "xpath", "value": "//*[@name='search']"},
            "require_unique_target": True,
        })

    app_driver.click_ios_input_proxy.assert_not_called()


def test_ios_disabled_text_field_click_fails_without_focus_or_keyboard():
    app_driver = Mock()
    raw_driver = Mock()
    target = Mock(id="input-proxy")
    target.is_displayed.return_value = True
    target.is_enabled.return_value = False
    target.get_attribute.side_effect = lambda name: (
        "XCUIElementTypeTextField" if name == "type" else ""
    )
    raw_driver.find_elements.return_value = [target]
    app_driver._resolve_by.return_value = "xpath"
    app_driver._resolve_ios_click_target.return_value = target
    app_driver.click_ios_input_proxy.return_value = False
    app_driver.driver = raw_driver
    executor = ActionExecutor(app_driver, {"platform": "ios"})

    with pytest.raises(RuntimeError, match="未获得焦点且键盘未出现"):
        executor.execute({
            "action": "click",
            "locator": {"strategy": "xpath", "value": "//input"},
            "require_unique_target": True,
        })

    target.click.assert_not_called()


def test_ios_disabled_proxy_inputs_into_new_standard_active_control():
    app_driver = Mock()
    raw_driver = Mock()
    proxy = Mock(id="input-proxy")
    proxy.is_displayed.return_value = True
    proxy.is_enabled.return_value = False
    proxy.get_attribute.side_effect = lambda name: (
        "XCUIElementTypeTextField" if name == "type" else ""
    )
    active = Mock(id="real-input")
    active.is_displayed.return_value = True
    active.get_attribute.side_effect = lambda name: (
        "XCUIElementTypeTextField" if name == "type" else ""
    )
    raw_driver.find_elements.return_value = [proxy]
    switch_to = Mock()
    type(switch_to).active_element = PropertyMock(return_value=active)
    raw_driver.switch_to = switch_to
    app_driver._resolve_by.return_value = "xpath"
    app_driver.click_ios_input_proxy.return_value = True
    app_driver.driver = raw_driver
    executor = ActionExecutor(app_driver, {"platform": "ios"})
    executor._ios_standard_input_observed = Mock(return_value=True)

    assert executor.execute({
        "action": "input",
        "locator": {"strategy": "xpath", "value": "//input"},
        "text": "value",
        "require_unique_target": True,
    }) is True

    app_driver.click_ios_input_proxy.assert_called_once_with(proxy)
    active.send_keys.assert_called_once_with("value")
    proxy.send_keys.assert_not_called()
    executor._ios_standard_input_observed.assert_called_once_with(
        {"strategy": "xpath", "value": "//input"}, "value", active
    )


def test_completed_terminal_state_is_a_safe_noop():
    app_driver = Mock()
    recorder = Mock()
    executor = ActionExecutor(
        app_driver, {"platform": "ios"}, action_recorder=recorder
    )

    assert executor.execute({
        "status": "completed",
        "action": "none",
        "locator": None,
        "reasoning": "目标页面已经显示",
    }) is True

    recorder.assert_not_called()
    app_driver.assert_not_called()


@pytest.mark.parametrize("status", ["not_found", "ambiguous", "blocked"])
def test_non_success_terminal_state_never_executes(status):
    app_driver = Mock()
    executor = ActionExecutor(app_driver, {"platform": "android"})

    with pytest.raises(ValueError, match=f"状态={status}"):
        executor.execute({
            "status": status,
            "action": "none",
            "locator": None,
            "reasoning": "当前页面没有可靠目标",
        })

    app_driver.assert_not_called()


def test_ios_container_input_fails_when_target_click_did_not_open_keyboard():
    app_driver = Mock()
    raw_driver = Mock()
    switch_to = Mock()
    type(switch_to).active_element = PropertyMock(
        side_effect=RuntimeError("active element not found")
    )
    raw_driver.switch_to = switch_to
    raw_driver.is_keyboard_shown.return_value = False
    app_driver.find_element.return_value = Mock(
        id="container",
        get_attribute=Mock(return_value="XCUIElementTypeCollectionView"),
    )
    app_driver.driver = raw_driver
    executor = ActionExecutor(app_driver, {"platform": "ios"})

    with pytest.raises(RuntimeError, match="键盘未出现.*停止输入"):
        executor._send_keys_ios(
            "111111",
            locator={
                "strategy": "class_name",
                "value": "XCUIElementTypeCollectionView",
            },
        )

    raw_driver.find_element.assert_not_called()
    raw_driver.execute_script.assert_not_called()


def test_ios_active_standard_input_uses_element_and_supports_hardware_keyboard():
    app_driver = Mock()
    raw_driver = Mock()
    target = Mock(id="field-1")
    def attribute(name):
        if name == "type":
            return "XCUIElementTypeTextField"
        if name == "value":
            return "abc"
        return ""

    target.get_attribute.side_effect = attribute
    target.text = "abc"
    app_driver.find_element.return_value = target
    switch_to = Mock()
    type(switch_to).active_element = PropertyMock(return_value=target)
    raw_driver.switch_to = switch_to
    raw_driver.is_keyboard_shown.return_value = False
    raw_driver.find_elements.return_value = [target]
    app_driver._resolve_by.return_value = "id"
    app_driver.driver = raw_driver
    executor = ActionExecutor(app_driver, {"platform": "ios"})

    assert executor.execute({
        "action": "input",
        "locator": {"strategy": "id", "value": "username"},
        "text": "abc",
        "focus_already_established": True,
        "require_unique_target": True,
    }) is True

    target.clear.assert_called_once_with()
    target.click.assert_called_once_with()
    target.send_keys.assert_called_once_with("abc")
    raw_driver.execute_script.assert_not_called()
    raw_driver.is_keyboard_shown.assert_not_called()


def test_ios_standard_input_retries_when_wda_200_does_not_change_value():
    app_driver = Mock()
    raw_driver = Mock()
    target = Mock(id="quantity-field")
    target.get_attribute.side_effect = lambda name: (
        "XCUIElementTypeTextField" if name == "type" else "Enter a quantity"
    )
    target.is_displayed.return_value = True
    raw_driver.find_elements.return_value = [target]
    app_driver._resolve_by.return_value = "accessibility id"
    app_driver.find_element.return_value = target
    app_driver.driver = raw_driver
    executor = ActionExecutor(app_driver, {"platform": "ios"})
    executor._ios_standard_input_observed = Mock(side_effect=[False, True])

    assert executor.execute({
        "action": "input",
        "locator": {
            "strategy": "accessibility_id",
            "value": "trade-quantity-textField",
        },
        "text": "1",
        "focus_already_established": True,
        "require_unique_target": True,
    }) is True

    assert target.clear.call_count == 2
    assert target.send_keys.call_args_list == [call("1"), call("1")]
    assert executor._ios_standard_input_observed.call_count == 2
    raw_driver.execute_script.assert_not_called()


def test_ios_standard_input_observation_reads_text_field_value():
    app_driver = Mock()
    target = Mock(id="quantity-field")
    target.get_attribute.side_effect = lambda name: {
        "type": "XCUIElementTypeTextField",
        "value": "1",
    }.get(name, "")
    type(target).text = PropertyMock(return_value="")
    app_driver.find_element.return_value = target
    app_driver.driver = Mock()
    executor = ActionExecutor(app_driver, {"platform": "ios"})

    assert executor._ios_standard_input_observed(
        {"strategy": "accessibility_id", "value": "trade-quantity-textField"},
        "1",
        target,
    ) is True


@pytest.mark.parametrize(
    ("expected", "actual", "matched"),
    [
        ("1", "1", True),
        ("1", "91", False),
        ("1", "01", False),
        ("hello", "xhello", False),
        ("hello world", "helloworld", False),
        ("15382780975", "153 8278 0975", True),
        ("15382780975", "153 8278 0976", False),
        ("1234", "1,234", True),
        ("1", "1.00", True),
        ("1234.5", "١٬٢٣٤٫٥٠", True),
    ],
)
def test_ios_standard_input_value_requires_complete_semantic_match(
    expected, actual, matched
):
    assert ActionExecutor._ios_input_value_matches(expected, actual) is matched


@pytest.mark.parametrize(
    ("actual", "matched"),
    [
        ("••••••", True),
        ("******", True),
        ("123456", True),
        ("******x", False),
        ("Secret", False),
    ],
)
def test_ios_secure_input_accepts_only_exact_value_or_real_mask(actual, matched):
    assert ActionExecutor._ios_secure_value_matches("123456", actual) is matched


def test_ios_locator_driver_error_is_unknown_not_auto_submit():
    app_driver = Mock()
    app_driver._resolve_by.return_value = "accessibility id"
    raw_driver = Mock()
    raw_driver.find_elements.side_effect = WebDriverException("瞬时读取失败")
    app_driver.driver = raw_driver
    executor = ActionExecutor(app_driver, {"platform": "ios"})

    assert executor._locate_ios_standard_input({
        "strategy": "accessibility_id",
        "value": "quantity",
    }) == (None, "unknown")


def test_ios_partial_real_keyboard_input_only_sends_remaining_suffix():
    app_driver = Mock()
    raw_driver = Mock()
    switch_to = Mock()
    type(switch_to).active_element = PropertyMock(
        side_effect=RuntimeError("active element not found")
    )
    raw_driver.switch_to = switch_to
    raw_driver.is_keyboard_shown.return_value = True
    clicked = []

    def find_key(strategy, value):
        if "'1'" in value:
            return SimpleNamespace(click=lambda: clicked.append("1"))
        raise RuntimeError("其余按键元素不可用")

    raw_driver.find_element.side_effect = find_key
    app_driver.find_element.return_value = Mock(
        id="container",
        get_attribute=Mock(return_value="XCUIElementTypeCollectionView"),
    )
    app_driver.driver = raw_driver
    executor = ActionExecutor(app_driver, {"platform": "ios"})

    executor._send_keys_ios(
        "123",
        locator={"strategy": "xpath", "value": "//password-container"},
    )

    assert clicked == ["1"]
    assert [call.args[1]["keys"][0]["key"] for call in raw_driver.execute_script.call_args_list] == [
        "2",
        "3",
    ]


def test_unique_input_rejects_multiple_visible_targets_before_typing():
    app_driver = Mock()
    app_driver._resolve_by.return_value = "id"
    raw_driver = Mock()
    first = Mock()
    second = Mock()
    first.is_displayed.return_value = True
    first.is_enabled.return_value = True
    second.is_displayed.return_value = True
    second.is_enabled.return_value = True
    raw_driver.find_elements.return_value = [first, second]
    app_driver.driver = raw_driver
    executor = ActionExecutor(app_driver, {"platform": "ios"})

    with pytest.raises(ValueError, match="命中 2 个可见元素"):
        executor.execute({
            "action": "input",
            "locator": {"strategy": "id", "value": "shared-field"},
            "text": "secret",
            "require_unique_target": True,
        })

    first.send_keys.assert_not_called()
    second.send_keys.assert_not_called()


def test_unique_standard_input_types_into_only_visible_target():
    app_driver = Mock()
    app_driver._resolve_by.return_value = "id"
    raw_driver = Mock()
    hidden = Mock()
    visible = Mock()
    hidden.is_displayed.return_value = False
    visible.is_displayed.return_value = True
    visible.is_enabled.return_value = True
    visible.get_attribute.side_effect = lambda name: {
        "type": "XCUIElementTypeTextField",
        "value": "123456",
    }.get(name, "")
    type(visible).text = PropertyMock(return_value="123456")
    raw_driver.find_elements.return_value = [hidden, visible]
    app_driver.driver = raw_driver
    executor = ActionExecutor(app_driver, {"platform": "ios"})

    assert executor.execute({
        "action": "input",
        "locator": {"strategy": "id", "value": "reused-field"},
        "text": "123456",
        "require_unique_target": True,
    }) is True

    visible.clear.assert_called_once_with()
    visible.send_keys.assert_called_once_with("123456")
    hidden.send_keys.assert_not_called()


def test_android_phone_input_allows_unreadable_state_after_successful_clear():
    """普通手机号控件 clear 成功但 Android 暂时无法回读时，允许继续输入。"""
    app_driver = Mock()
    app_driver.driver = Mock()
    app_driver.dismiss_android_autofill_overlay = Mock()
    executor = ActionExecutor(app_driver, {"platform": "android"})
    locator = {"strategy": "id", "value": "com.example.app:id/et_edittext_user"}
    target = Mock()
    target.get_attribute.side_effect = lambda name: (
        "android.widget.EditText" if name in {"className", "class"} else ""
    )
    app_driver.find_element.return_value = target
    executor._android_input_empty_state = Mock(return_value=None)

    assert executor._clear_android_input_and_confirm(locator, target) is True
    target.clear.assert_called_once_with()
    target.click.assert_called_once()


def test_android_sensitive_input_rejects_unreadable_clear_state():
    """密码/验证码等敏感控件无法确认清空时，仍必须阻止写入。"""
    app_driver = Mock()
    app_driver.driver = Mock()
    app_driver.dismiss_android_autofill_overlay = Mock()
    executor = ActionExecutor(app_driver, {"platform": "android"})
    locator = {"strategy": "id", "value": "com.example:id/otp_code"}
    target = Mock()
    target.get_attribute.side_effect = lambda name: (
        "android.widget.EditText" if name in {"className", "class"} else ""
    )
    app_driver.find_element.return_value = target
    executor._android_input_empty_state = Mock(return_value=None)

    assert executor._clear_android_input_and_confirm(
        locator, target, strict=True
    ) is False
    target.clear.assert_called_once_with()
    target.click.assert_not_called()


def test_android_first_otp_input_allows_unknown_state_after_clear():
    """首次进入验证码页时，验证码 EditText 清空后暂时不可回读也允许首发。"""
    app_driver = Mock()
    app_driver.driver = Mock()
    app_driver.dismiss_android_autofill_overlay = Mock()
    executor = ActionExecutor(app_driver, {"platform": "android"})
    locator = {"strategy": "id", "value": "com.example.app:id/et_login_v_code"}
    target = Mock()
    target.get_attribute.side_effect = lambda name: (
        "android.widget.EditText" if name in {"className", "class"} else ""
    )
    app_driver.find_element.return_value = target
    executor._android_input_empty_state = Mock(return_value=None)

    assert executor._clear_android_input_and_confirm(locator, target) is True
    target.clear.assert_called_once_with()
    target.click.assert_called_once()
