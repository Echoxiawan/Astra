import importlib.util
import json
import sys
from pathlib import Path


SCRIPT_PATH = Path(__file__).resolve().parents[1] / "scripts" / "add_restart_app_postcondition.py"
SPEC = importlib.util.spec_from_file_location("add_restart_app_postcondition", SCRIPT_PATH)
MODULE = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)


def decoded(result):
    return json.loads(result.serialized) if result.serialized is not None else None


def test_empty_postconditions_adds_restart_action():
    result = MODULE.build_postcondition_update(None)

    assert result.status == "added"
    assert decoded(result) == [{"type": "action", "action": "重启APP"}]


def test_existing_restart_action_is_not_modified():
    raw = '[{"type":"action","action":"重启app"}]'
    result = MODULE.build_postcondition_update(raw)

    assert result.status == "existing"
    assert result.serialized is None


def test_existing_english_restart_action_is_not_duplicated():
    raw = '[{"type":"action","action":"Restart the app"}]'
    result = MODULE.build_postcondition_update(raw)

    assert result.status == "existing"
    assert result.serialized is None


def test_existing_conditions_are_preserved_before_restart_action():
    raw = json.dumps([
        {"type": "ref_case", "case_id": 8, "title": "退出登录"},
        {"type": "action", "action": "关闭弹窗"},
    ], ensure_ascii=False)
    result = MODULE.build_postcondition_update(raw)

    assert result.status == "added"
    assert decoded(result) == [
        {"type": "ref_case", "case_id": 8, "title": "退出登录"},
        {"type": "action", "action": "关闭弹窗"},
        {"type": "action", "action": "重启APP"},
    ]


def test_legacy_plain_text_is_preserved_and_normalized():
    result = MODULE.build_postcondition_update("退出当前账号")

    assert result.status == "added"
    assert decoded(result) == [
        {"type": "action", "action": "退出当前账号"},
        {"type": "action", "action": "重启APP"},
    ]


def test_legacy_plain_restart_text_is_normalized_without_duplicate():
    result = MODULE.build_postcondition_update("重启应用")

    assert result.status == "normalized"
    assert decoded(result) == [{"type": "action", "action": "重启应用"}]


def test_single_json_object_is_preserved_and_restart_is_appended():
    result = MODULE.build_postcondition_update(
        '{"type":"action","action":"返回首页"}'
    )

    assert result.status == "added"
    assert decoded(result) == [
        {"type": "action", "action": "返回首页"},
        {"type": "action", "action": "重启APP"},
    ]


def test_unsafe_json_array_is_reported_without_replacement():
    result = MODULE.build_postcondition_update('[{"type":"action"}, 123]')

    assert result.status == "invalid"
    assert result.serialized is None


def test_json_scalar_is_reported_without_replacement():
    result = MODULE.build_postcondition_update("42")

    assert result.status == "invalid"
    assert result.serialized is None


def test_parse_args_defaults_to_dry_run_for_all_cases():
    args = MODULE.parse_args([])

    assert args.apply is False
    assert args.case_id is None
    assert args.status is None
    assert args.limit is None
