from types import SimpleNamespace
from unittest.mock import Mock

from selenium.common.exceptions import NoSuchElementException

from app.core.app_driver import AppDriver


def test_android_autofill_overlay_is_dismissed_before_reading_app_xml(monkeypatch):
    app_driver = AppDriver.__new__(AppDriver)
    app_driver.device = {"platform": "android"}
    app_driver.driver = Mock()
    app_driver.logger = Mock()
    app_driver.get_page_source = Mock(return_value=(
        '<hierarchy><android.widget.EditText '
        'resource-id="com.example:id/otp" focused="false" /></hierarchy>'
    ))
    monkeypatch.setattr("app.core.app_driver.time.sleep", lambda _: None)

    result = app_driver.dismiss_android_autofill_overlay(
        '<hierarchy><node resource-id="android:id/autofill_dataset_picker" /></hierarchy>'
    )

    app_driver.driver.back.assert_called_once_with()
    assert "com.example:id/otp" in result


def test_non_autofill_page_is_not_modified():
    app_driver = AppDriver.__new__(AppDriver)
    app_driver.device = {"platform": "android"}
    app_driver.driver = Mock()
    app_driver.logger = Mock()
    source = '<hierarchy><android.widget.EditText resource-id="otp" /></hierarchy>'

    assert app_driver.dismiss_android_autofill_overlay(source) == source
    app_driver.driver.back.assert_not_called()


def test_vendor_autofill_resource_variant_is_recognized():
    app_driver = AppDriver.__new__(AppDriver)
    app_driver.device = {"platform": "android"}
    app_driver.app_info = {"bundle_id": "com.example"}

    source = (
        '<hierarchy><node package="android" '
        'resource-id="android:id/autofill_save" /></hierarchy>'
    )

    assert app_driver._android_overlay_kind(source) == "自动填充候选浮层"


def test_gms_sms_overlay_requires_sms_semantics():
    app_driver = AppDriver.__new__(AppDriver)
    app_driver.device = {"platform": "android"}
    app_driver.app_info = {"bundle_id": "com.example/.MainActivity"}

    sms_source = (
        '<hierarchy><node package="com.google.android.gms" '
        'text="Waiting for a verification code" /></hierarchy>'
    )
    account_picker_source = (
        '<hierarchy><node package="com.google.android.gms" '
        'text="Choose an account" /></hierarchy>'
    )

    assert app_driver._android_overlay_kind(sms_source) == "短信验证码读取浮层"
    assert app_driver._android_overlay_kind(account_picker_source) == ""


def test_find_element_recovers_overlay_before_retrying(monkeypatch):
    app_driver = AppDriver.__new__(AppDriver)
    app_driver.device = {"platform": "android"}
    app_driver.app_info = {"bundle_id": "com.example"}
    app_driver.logger = Mock()
    app_driver._last_android_overlay_check = 0.0
    app_driver._recover_uiautomator2_session = Mock(return_value=False)
    target = Mock()
    target.is_displayed.return_value = True
    target.is_enabled.return_value = True
    driver = Mock()
    driver.find_element.side_effect = [NoSuchElementException(), target]
    app_driver.driver = driver
    app_driver._recover_android_system_overlay = Mock(return_value=True)

    monkeypatch.setattr("app.core.app_driver.time.sleep", lambda _: None)
    result = app_driver.find_element("id", "com.example:id/otp", timeout=1)

    assert result is target
    app_driver._recover_android_system_overlay.assert_called_once_with(
        force=True, extended=False
    )
    assert driver.find_element.call_count == 2


def test_unknown_system_page_is_never_dismissed():
    app_driver = AppDriver.__new__(AppDriver)
    app_driver.device = {"platform": "android"}
    app_driver.app_info = {"bundle_id": "com.example"}
    app_driver.driver = Mock()
    app_driver.logger = Mock()
    app_driver._last_android_overlay_check = 0.0
    app_driver.get_page_source = Mock(return_value=(
        '<hierarchy><node package="com.android.permissioncontroller" '
        'text="Allow notifications?" /></hierarchy>'
    ))

    assert app_driver._recover_android_system_overlay(force=True) is False
    app_driver.driver.back.assert_not_called()


def test_vendor_autofill_overlay_requires_system_only_element_tree():
    app_driver = AppDriver.__new__(AppDriver)
    app_driver.device = {"platform": "android"}
    app_driver.app_info = {"bundle_id": "com.example"}
    vendor_overlay = (
        '<hierarchy><node package="com.oplus.autofill" '
        'resource-id="com.oplus.autofill:id/autofill_panel" /></hierarchy>'
    )
    app_business_page = (
        '<hierarchy><node package="com.example" '
        'resource-id="com.example:id/autofill_setting" /></hierarchy>'
    )

    assert app_driver._android_overlay_kind(vendor_overlay) == "自动填充候选浮层"
    assert app_driver._android_overlay_kind(app_business_page) == ""


def test_find_elements_empty_result_does_not_probe_overlay():
    """列表查询的空结果很常见，不能为每次空结果增加系统浮层探测。"""
    app_driver = AppDriver.__new__(AppDriver)
    app_driver.device = {"platform": "android"}
    app_driver.driver = Mock()
    app_driver.logger = Mock()
    app_driver._recover_uiautomator2_session = Mock(return_value=False)
    app_driver._recover_android_system_overlay = Mock(return_value=True)
    app_driver.driver.find_elements.return_value = []

    assert app_driver.find_elements("id", "com.example:id/item") == []
    app_driver._recover_android_system_overlay.assert_not_called()
    app_driver.driver.find_elements.assert_called_once_with(
        "id", "com.example:id/item"
    )


def test_find_element_fast_path_does_not_probe_overlay():
    """目标首次命中时保持原始一次查询，不附加任何浮层检查。"""
    app_driver = AppDriver.__new__(AppDriver)
    app_driver.device = {"platform": "android"}
    app_driver.logger = Mock()
    app_driver._recover_uiautomator2_session = Mock(return_value=False)
    app_driver._recover_android_system_overlay = Mock(return_value=False)
    target = Mock()
    target.is_displayed.return_value = True
    target.is_enabled.return_value = True
    app_driver.driver = Mock()
    app_driver.driver.find_element.return_value = target

    assert app_driver.find_element("id", "com.example:id/item") is target
    app_driver.driver.find_element.assert_called_once()
    app_driver._recover_android_system_overlay.assert_not_called()


def test_light_overlay_probe_does_not_read_page_source():
    """无标准浮层时，首次失败探测只发一次 ID 查询且不抓取 XML。"""
    app_driver = AppDriver.__new__(AppDriver)
    app_driver.device = {"platform": "android"}
    app_driver.driver = Mock()
    app_driver.driver.find_elements.return_value = []
    app_driver.get_page_source = Mock(side_effect=AssertionError("不应读取页面 XML"))

    assert app_driver._probe_android_overlay_kind(extended=False) == ""
    app_driver.driver.find_elements.assert_called_once_with(
        "id", "android:id/autofill_dataset_picker"
    )
    app_driver.get_page_source.assert_not_called()
