"""Android Appium 会话页面树设置回归测试。"""

from appium.options.android import UiAutomator2Options

from app.core.app_driver import AppDriver


def test_android_session_enables_multi_window_page_source():
    """独立窗口中的自定义键盘控件必须出现在 Appium 页面树中。"""
    app_driver = AppDriver.__new__(AppDriver)
    options = UiAutomator2Options()

    app_driver._apply_android_uiautomator2_stability_caps(options)

    capabilities = options.to_capabilities()
    assert capabilities["appium:settings[enableMultiWindows]"] is True
