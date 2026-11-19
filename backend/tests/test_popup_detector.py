from types import SimpleNamespace

from app.core.popup_detector import PopupDetector


def test_dedicated_popup_detector_forces_recorded_action_to_be_optional(monkeypatch):
    executed = []
    detector = PopupDetector(
        driver=SimpleNamespace(
            get_page_source=lambda: "<App/>",
            get_screenshot_as_bytes=lambda: b"image",
        ),
        executor=SimpleNamespace(execute=lambda action: executed.append(action) or True),
        ai_service=SimpleNamespace(get_action_sync=lambda **kwargs: {
            "action": "click",
            "locator": {"strategy": "accessibility_id", "value": "以后"},
        }),
        screenshot_service=SimpleNamespace(save_screenshot=lambda *args, **kwargs: "popup.png"),
        platform="ios",
        app_name="测试应用",
        execution_device_id=1,
    )
    monkeypatch.setattr("app.core.popup_detector.time.sleep", lambda _: None)

    assert detector.detect_and_close_popups() == 3
    assert len(executed) == 3
    assert all(action["is_closing_popup"] is True for action in executed)
