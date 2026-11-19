"""点击兜底路径与键盘检测的回归测试。

实机诊断记录（用例 1，iOS 真机）：步骤 2/3 的点击目标 found=True、rect 正常、
enabled=true，但 XCUITest 持续误报 visible=false，且该状态在整个 20s 窗口内
不变（同一元素三次探测完全一致）；两处全程 kbd_shown=False，hide_keyboard()
前后状态一字不差。据此保留的是键盘检测修复；缩短可见性等待预算的做法已被
证伪并撤销，原因见 tests 中的说明与 click_element 的实现。
"""
from unittest.mock import Mock

from selenium.common.exceptions import TimeoutException

from app.core.app_driver import AppDriver


def _driver_stub(platform: str, keyboard_shown: bool = False):
    app_driver = AppDriver.__new__(AppDriver)
    app_driver.device = {"platform": platform}
    app_driver.driver = Mock()
    app_driver.logger = Mock()
    app_driver.driver.execute_script.return_value = keyboard_shown
    app_driver._find_android_precise_text_container = Mock(return_value=None)
    app_driver._is_uiautomator2_process_dead = Mock(return_value=False)
    return app_driver


def test_clickable_wait_keeps_full_timeout():
    """可见性等待必须拿满 timeout。

    曾把 iOS 的该预算砍到 3s 以绕开 visible 误报，导致登录页按钮在冷启动下
    尚未变可见就退到 presence 点击，点击落空且不报错，直到后续断言才失败。
    两种慢（尚未可见 / 永久误报）在可观测状态上同形，单一预算无法区分。
    """
    app_driver = _driver_stub("ios")
    calls = []

    def fake_find_element(strategy, value, timeout=10, condition="clickable", **kwargs):
        calls.append({"timeout": timeout, "condition": condition})
        return Mock()

    app_driver.find_element = fake_find_element

    app_driver.click_element("xpath", "//XCUIElementTypeButton[@name='Login']", timeout=20)

    assert calls[0] == {"timeout": 20, "condition": "clickable"}


def test_presence_retry_clicks_element_reported_invisible():
    """可见性等待超时后，presence 兜底路径仍然点击成功。"""
    app_driver = _driver_stub("ios")
    clicked = Mock()

    def fake_find_element(strategy, value, timeout=10, condition="clickable", **kwargs):
        if condition == "clickable":
            raise TimeoutException("visible 误报")
        return clicked

    app_driver.find_element = fake_find_element

    app_driver.click_element("xpath", "//XCUIElementTypeStaticText[@name='+966']", timeout=20)

    clicked.click.assert_called_once_with()


def test_keyboard_is_not_hidden_when_not_shown():
    """无键盘时不得调用 hide_keyboard，避免留下误导性的“已收起”日志。

    实机诊断中两处点击超时全程 kbd_shown=False，而旧实现的 iOS 分支不做检测
    就无条件收起并打印“软键盘已收起”，把排查引向了错误方向。
    """
    app_driver = _driver_stub("ios", keyboard_shown=False)

    assert app_driver._dismiss_keyboard_if_shown() is False
    app_driver.driver.hide_keyboard.assert_not_called()
    app_driver.driver.execute_script.assert_called_once_with("mobile: isKeyboardShown")


def test_keyboard_is_hidden_when_shown():
    app_driver = _driver_stub("ios", keyboard_shown=True)

    assert app_driver._dismiss_keyboard_if_shown() is True
    app_driver.driver.hide_keyboard.assert_called_once_with()


def test_ios_image_click_uses_nearest_named_control_owner():
    app_driver = _driver_stub("ios")
    source = Mock()
    source.get_attribute.side_effect = lambda name: (
        "XCUIElementTypeImage" if name == "type" else "Trade:icon_btn_moredown"
    )
    source.is_displayed.return_value = True
    source.is_enabled.return_value = True
    source.rect = {"x": 340, "y": 420, "width": 16, "height": 16}

    owner = Mock()
    owner.rect = {"x": 180, "y": 400, "width": 180, "height": 44}
    owner.is_displayed.return_value = True
    owner.is_enabled.return_value = True
    owner.get_attribute.side_effect = lambda name: {
        "type": "XCUIElementTypeOther",
        "name": "trade-select-entrustType",
    }.get(name, "")

    app_driver.find_element = Mock(return_value=source)
    app_driver.driver.get_window_size.return_value = {"width": 390, "height": 844}
    app_driver.driver.find_elements.return_value = [owner]

    app_driver.click_element(
        "xpath",
        "//XCUIElementTypeOther[@name='trade-select-entrustType']"
        "//XCUIElementTypeImage[@name='Trade:icon_btn_moredown']",
    )

    owner.click.assert_called_once_with()
    source.click.assert_not_called()


def test_ios_image_click_ignores_page_sized_owner():
    app_driver = _driver_stub("ios")
    source = Mock()
    source.get_attribute.return_value = "XCUIElementTypeImage"
    page_owner = Mock()
    page_owner.rect = {"x": 0, "y": 0, "width": 390, "height": 844}
    page_owner.is_displayed.return_value = True
    page_owner.is_enabled.return_value = True

    app_driver.find_element = Mock(return_value=source)
    app_driver.driver.get_window_size.return_value = {"width": 390, "height": 844}
    app_driver.driver.find_elements.return_value = [page_owner]

    app_driver.click_element(
        "accessibility_id", "Trade:icon_btn_moredown"
    )

    source.click.assert_called_once_with()
    page_owner.click.assert_not_called()
