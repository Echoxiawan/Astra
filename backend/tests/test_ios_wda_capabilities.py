from app.utils.ios_wda_capabilities import (
    ios_device_agent_url,
    ios_wda_capabilities,
    ios_wda_derived_data_path,
    ios_wda_local_port,
)


def test_ios_wda_capabilities_are_stable_for_device():
    capabilities = ios_wda_capabilities(
        device_id=71,
        udid="00008101-001445382E20001E",
        device_name="iPhone",
        use_prebuilt_wda=True,
    )

    assert capabilities["appium:usePrebuiltWDA"] is True
    assert capabilities["appium:wdaLocalPort"] == 8171
    assert capabilities["appium:derivedDataPath"] == (
        "/tmp/appium-wda-00008101-001445382E20001E"
    )
    assert capabilities["appium:wdaLaunchTimeout"] == 300000
    assert capabilities["appium:wdaConnectionTimeout"] == 120000
    assert capabilities["appium:showXcodeLog"] is True


def test_ios_wda_fallback_identity_is_deterministic():
    assert ios_wda_local_port(None, "device-a") == ios_wda_local_port(
        None, "device-a"
    )
    assert ios_wda_derived_data_path("device/a") == "/tmp/appium-wda-device_a"


def test_device_agent_url_uses_appium_host():
    assert ios_device_agent_url("http://192.0.2.10:4723/wd/hub") == (
        "http://192.0.2.10:5070"
    )
