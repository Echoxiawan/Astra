"""iOS 精确滑动参数的回归测试。

旧实现只传 elementId + direction，WDA 默认高速轻扫，cell 的 swipe
actions 只到触发阈值边缘，松手后自动回弹。这里验证改为按元素矩形
dragFromToForDuration，并保留低版本 WDA 的回退路径。
"""

from unittest.mock import Mock

import pytest

from app.core.executor import ActionExecutor


def _build(platform: str = "ios", rect=None):
    target = Mock()
    target.id = "elem-1"
    target.rect = rect if rect is not None else {
        "x": 0,
        "y": 100,
        "width": 390,
        "height": 80,
    }
    app_driver = Mock()
    app_driver.find_element.return_value = target
    raw = Mock()
    app_driver.driver = raw
    executor = ActionExecutor(
        app_driver,
        {"platform": platform},
        execution_logger=Mock(),
    )
    return executor, raw


def _drag_payload(raw):
    for call in raw.execute_script.call_args_list:
        if call.args and call.args[0] == "mobile: dragFromToForDuration":
            return call.args[1]
    return None


class TestIosPreciseSwipe:
    def test_right_swipe_drags_from_left_to_right(self):
        executor, raw = _build()
        executor._execute_swipe(
            {
                "locator": {"strategy": "xpath", "value": "//Cell"},
                "swipe_direction": "right",
            }
        )

        payload = _drag_payload(raw)
        assert payload is not None
        assert payload["duration"] == 1.0
        assert payload["fromX"] < payload["toX"]
        assert payload["fromY"] == payload["toY"] == 140.0

    def test_left_swipe_drags_from_right_to_left(self):
        executor, raw = _build()
        executor._execute_swipe(
            {
                "locator": {"strategy": "xpath", "value": "//Cell"},
                "swipe_direction": "left",
            }
        )

        payload = _drag_payload(raw)
        assert payload["fromX"] > payload["toX"]

    def test_vertical_swipe_keeps_mobile_swipe_semantics(self):
        executor, raw = _build()
        executor._execute_swipe(
            {
                "locator": {"strategy": "xpath", "value": "//List"},
                "swipe_direction": "up",
            }
        )

        raw.execute_script.assert_called_once_with(
            "mobile: swipe",
            {"elementId": "elem-1", "direction": "up"},
        )

    def test_unique_target_mode_uses_visible_unique_element(self):
        executor, raw = _build()
        unique_target = Mock()
        unique_target.id = "unique-elem"
        unique_target.rect = {"x": 0, "y": 100, "width": 390, "height": 80}
        executor._find_unique_target = Mock(return_value=unique_target)

        executor._execute_swipe(
            {
                "locator": {"strategy": "xpath", "value": "//Cell"},
                "swipe_direction": "right",
                "require_unique_target": True,
            }
        )

        executor._find_unique_target.assert_called_once()
        payload = _drag_payload(raw)
        assert payload is not None
        assert payload["fromX"] < payload["toX"]

    def test_invalid_rect_falls_back_to_slow_swipe(self):
        executor, raw = _build(rect={})
        executor._execute_swipe(
            {
                "locator": {"strategy": "xpath", "value": "//Cell"},
                "swipe_direction": "right",
            }
        )

        assert _drag_payload(raw) is None
        raw.execute_script.assert_called_once_with(
            "mobile: swipe",
            {"elementId": "elem-1", "direction": "right", "velocity": 600},
        )

    def test_drag_failure_falls_back_to_slow_swipe(self):
        executor, raw = _build()

        def execute_script(name, payload):
            if name == "mobile: dragFromToForDuration":
                raise RuntimeError("unsupported command")
            return None

        raw.execute_script.side_effect = execute_script
        executor._execute_swipe(
            {
                "locator": {"strategy": "xpath", "value": "//Cell"},
                "swipe_direction": "right",
            }
        )

        assert raw.execute_script.call_args_list[-1].args == (
            "mobile: swipe",
            {"elementId": "elem-1", "direction": "right", "velocity": 600},
        )

    def test_invalid_direction_is_rejected(self):
        executor, _ = _build()
        with pytest.raises(ValueError, match="滑动方向无效"):
            executor._execute_swipe(
                {
                    "locator": {"strategy": "xpath", "value": "//Cell"},
                    "swipe_direction": "diagonal",
                }
            )


class TestAndroidSwipeUnchanged:
    def test_android_still_uses_scroll_gesture(self):
        executor, raw = _build(platform="android")
        executor._execute_swipe(
            {
                "locator": {"strategy": "xpath", "value": "//Cell"},
                "swipe_direction": "up",
            }
        )

        raw.execute_script.assert_called_once_with(
            "mobile: scrollGesture",
            {"elementId": "elem-1", "direction": "up", "percent": 0.75},
        )


class TestAndroidHorizontalFingerDirection:
    """横向 swipe_direction 统一为手指物理方向，scrollGesture 需取反。"""

    def test_right_means_finger_left_to_right(self):
        executor, raw = _build(platform="android")
        executor._execute_swipe(
            {
                "locator": {"strategy": "xpath", "value": "//Cell"},
                "swipe_direction": "right",
            }
        )
        raw.execute_script.assert_called_once_with(
            "mobile: scrollGesture",
            {"elementId": "elem-1", "direction": "left", "percent": 0.75},
        )

    def test_left_means_finger_right_to_left(self):
        executor, raw = _build(platform="android")
        executor._execute_swipe(
            {
                "locator": {"strategy": "xpath", "value": "//Cell"},
                "swipe_direction": "left",
            }
        )
        raw.execute_script.assert_called_once_with(
            "mobile: scrollGesture",
            {"elementId": "elem-1", "direction": "right", "percent": 0.75},
        )

    def test_vertical_direction_not_inverted(self):
        assert ActionExecutor._android_scroll_direction("up") == "up"
        assert ActionExecutor._android_scroll_direction("down") == "down"
