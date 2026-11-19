"""iOS Appium 会话启动失败后的 WDA 自愈回归测试。"""
from unittest.mock import Mock

import pytest

from app.core.app_driver import AppDriver, IOSSessionCreateTimeoutError


def _ios_driver() -> AppDriver:
    app_driver = AppDriver.__new__(AppDriver)
    app_driver.device = {"platform": "ios"}
    app_driver.logger = Mock()
    return app_driver


def test_ios_session_read_timeout_uses_recoverable_exception_type(monkeypatch):
    """中文错误包装后仍应保留可供 WDA 自愈判断的明确异常类型。"""
    app_driver = _ios_driver()
    options = Mock()
    options.to_capabilities.return_value = {"appium:usePrebuiltWDA": True}
    read_timeout = TimeoutError("Read timed out")

    monkeypatch.setattr(
        "app.core.app_driver.webdriver.Remote",
        Mock(side_effect=read_timeout),
    )

    with pytest.raises(IOSSessionCreateTimeoutError) as raised:
        app_driver._create_remote_session(
            "http://appium.example:4723", options, "ios", "空白"
        )

    assert raised.value.__cause__ is read_timeout
    assert app_driver._is_wda_recoverable_error(raised.value) is True


def test_wda_recovery_inspects_wrapped_exception_chain():
    """上层再次包装异常时，也不能丢失底层 WDA 可恢复信号。"""
    app_driver = _ios_driver()
    try:
        try:
            raise TimeoutError("WDA status read timed out")
        except TimeoutError as cause:
            raise RuntimeError("创建会话失败") from cause
    except RuntimeError as wrapped:
        assert app_driver._is_wda_recoverable_error(wrapped) is True


def test_blank_ios_session_timeout_rebuilds_wda():
    """空白会话超时后必须进入 WDA 重建，而不是直接结束设备任务。"""
    app_driver = AppDriver(
        device={
            "id": 71,
            "name": "iPhone",
            "udid": "ios-device",
            "platform": "ios",
            "appium_server_url": "http://appium.example:4723",
        },
        app_info={},
        device_logger=Mock(),
    )
    timeout = IOSSessionCreateTimeoutError("iOS 空白会话超时")
    rebuilt_driver = Mock()
    rebuilt_driver.get_window_size.return_value = {"width": 390, "height": 844}
    app_driver._unlock_keychain = Mock()
    app_driver._kill_wda_local_port = Mock()
    app_driver._should_use_prebuilt_wda = Mock(return_value=True)
    app_driver._create_remote_session = Mock(side_effect=timeout)
    app_driver._rebuild_wda_and_start_session = Mock(return_value=rebuilt_driver)

    result = app_driver.start_blank_session()

    assert result is rebuilt_driver
    assert app_driver.screen_size == (390, 844)
    app_driver._rebuild_wda_and_start_session.assert_called_once()
    rebuild_args = app_driver._rebuild_wda_and_start_session.call_args.args
    assert rebuild_args[0] == "http://appium.example:4723"
    assert rebuild_args[2] is timeout


def test_non_wda_error_is_not_marked_recoverable():
    app_driver = _ios_driver()

    assert app_driver._is_wda_recoverable_error(
        RuntimeError("应用安装包不存在")
    ) is False
