from types import SimpleNamespace

from app.utils.app_launch_args import resolve_launch_arguments


def test_launch_arguments_default_to_empty():
    assert resolve_launch_arguments(SimpleNamespace(precondition_config=None), "ios") == []
    assert resolve_launch_arguments(SimpleNamespace(precondition_config={}), "ios") == []


def test_launch_arguments_read_platform_config_first():
    app = SimpleNamespace(
        precondition_config={
            "launch_arguments": ["--global"],
            "ios": {"steps": [], "launch_arguments": ["--ios", " --debug "]},
        }
    )

    assert resolve_launch_arguments(app, "ios") == ["--ios", "--debug"]
    assert resolve_launch_arguments(app, "android") == ["--global"]


def test_launch_arguments_ignore_invalid_values():
    app = SimpleNamespace(
        precondition_config={
            "ios": {"steps": [], "launch_arguments": "not-a-list"},
            "launch_arguments": [None, "", "  ", "--valid"],
        }
    )

    assert resolve_launch_arguments(app, "ios") == ["--valid"]
