import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.services.appium_script_service import SCRIPT_TEMPLATE, STEP_ACTION_CONTRACTS


SCRIPT_PATH = Path(__file__).resolve().parents[1] / "scripts" / "migrate_android_script_engine.py"
SPEC = importlib.util.spec_from_file_location("migrate_android_script_engine", SCRIPT_PATH)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def sample_case():
    return {
        "case_id": 1, "title": "示例", "platform": "android",
        "source_execution_id": 100,
        "runtime": {
            "server_url": "http://127.0.0.1:4723", "bundle_id": "com.example",
            "app_activity": "", "install_url": "http://example/app.apk",
            "reinstall_app": False, "launch_arguments": [], "handle_permissions": False,
            "capabilities": {}, "wait_seconds": 20.0,
        },
        "case_preconditions": [],
        "steps": [{
            "phase": "main", "ref_case_id": None, "step_order": 1,
            "description": "点击按钮",
            "actions": [{"action": "click", "locator": {"strategy": "id", "value": "com.example:id/login"}, "optional": False}],
            "assertion": {"locator": {"strategy": "accessibility id", "value": "Home"}, "condition": "visible", "description": "进入主页"},
        }],
        "postconditions": [],
    }


def test_render_case_preserves_case_exactly():
    case = sample_case()
    content = MODULE.render_case(case, SCRIPT_TEMPLATE, STEP_ACTION_CONTRACTS)
    assert MODULE.extract_case(content) == case
    assert b"def restart_app_safely" in content


@pytest.mark.parametrize("action", [
    {"action": "click", "coordinate": {"x": 1, "y": 2}},
    {"action": "tap", "locator": {"strategy": "coordinate", "value": "1,2"}},
    {"action": "swipe"},
    {"action": "clear_app_data"},
    {"action": "input", "locator": {"strategy": "id", "value": "phone"}, "text": ""},
    {"action": "scroll", "locator": {"strategy": "id", "value": "list"}},
    {
        "action": "click",
        "locator": {"strategy": "id", "value": "login"},
        "postcondition_locator": {"strategy": "id", "value": "home"},
        "postcondition_assertion": {
            "locator": {"strategy": "id", "value": "home"},
            "condition": "selected",
        },
    },
])
def test_validate_element_case_rejects_unsafe_actions(action):
    case = sample_case()
    case["steps"][0]["actions"] = [action]
    with pytest.raises(RuntimeError):
        MODULE.validate_element_case(case)


def test_validate_element_case_accepts_ios_and_checks_requested_platform():
    case = sample_case()
    case["platform"] = "ios"

    MODULE.validate_element_case(case, "ios")

    with pytest.raises(RuntimeError, match="平台与迁移目标不一致"):
        MODULE.validate_element_case(case, "android")


def test_migrated_key_is_versioned():
    assert MODULE.migrated_key("a/test.py", "stamp", 47) == "a/test.migrated_engine_v47_stamp.py"


def test_validate_enriched_case_allows_only_transition_fields():
    original = sample_case()
    enriched = MODULE.copy.deepcopy(original)
    enriched["steps"][0]["actions"][0].update({
        "postcondition_locator": {"strategy": "id", "value": "home"},
        "postcondition_assertion": {
            "locator": {"strategy": "id", "value": "home"},
            "condition": "selected",
        },
        "allow_click_retry": False,
    })

    MODULE.validate_enriched_case(original, enriched)

    enriched["steps"][0]["actions"][0]["locator"]["value"] = "changed"
    with pytest.raises(RuntimeError, match="CASE 业务数据"):
        MODULE.validate_enriched_case(original, enriched)


def test_exclude_active_candidates_only_skips_referenced_script():
    candidates = [
        {"case_id": 1, "old_key": "active.py"},
        {"case_id": 2, "old_key": "safe.py"},
    ]
    active_rows = [(
        SimpleNamespace(script_key="active.py"),
        SimpleNamespace(id=20),
        SimpleNamespace(id=10),
    )]

    safe, skipped = MODULE.exclude_active_candidates(candidates, active_rows)

    assert safe == [candidates[1]]
    assert skipped == [(candidates[0], ["execution=10/device=20"])]
