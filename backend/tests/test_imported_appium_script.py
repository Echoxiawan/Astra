"""导入外部脚本（PLAN → CASE）的校验、渲染与优先级回归测试。"""

import pytest

from app.core.script_test_executor import ScriptTestExecutor
from app.services.appium_script_service import (
    IMPORTED_SCRIPT_SOURCE,
    ScriptImportError,
    is_executable_script_metadata,
    merge_appium_scripts,
    normalize_imported_case_script,
    render_imported_case_script,
)


def _metadata(**overrides):
    base = {
        "key": "scripts/case_1/android/english/x.py",
        "platform": "android",
        "language": "english",
        "format_version": 72,
        "framework": "pytest",
        "locator_only": True,
    }
    base.update(overrides)
    return base


VALID_CASE = {
    "platform": "android",
    "steps": [
        {
            "phase": "main",
            "step_order": 1,
            "description": "点击「DemoApp」",
            "actions": [
                {"action": "click", "locator": {"strategy": "id", "value": "com.example.app:id/demo_option"}}
            ],
            "assertion": None,
        },
        {
            "phase": "main",
            "step_order": 2,
            "description": "输入「2222」",
            "actions": [
                {
                    "action": "input",
                    "text": "2222",
                    "locator": {"strategy": "xpath", "value": "//*[@text='Symbol']"},
                }
            ],
            "assertion": {
                "locator": {"strategy": "id", "value": "com.demo:id/search"},
                "condition": "text_contains",
                "expected_value": "2222",
            },
        },
    ],
}


def test_imported_metadata_does_not_require_execution_id():
    assert is_executable_script_metadata(
        _metadata(source=IMPORTED_SCRIPT_SOURCE, execution_id=0)
    )
    # 自动生成脚本仍要求来源执行，避免脏数据被当成可执行脚本
    assert not is_executable_script_metadata(_metadata(execution_id=0))


def test_merge_prefers_imported_script_on_same_variant():
    generated = {"android:english": _metadata(execution_id=7)}
    imported = {
        "android:english": _metadata(source=IMPORTED_SCRIPT_SOURCE, execution_id=0)
    }
    merged = merge_appium_scripts(generated, imported)
    assert merged["android:english"]["source"] == IMPORTED_SCRIPT_SOURCE


def test_merge_keeps_other_generated_variants():
    generated = {"ios:english": _metadata(platform="ios", execution_id=9)}
    imported = {"android:english": _metadata(source=IMPORTED_SCRIPT_SOURCE)}
    merged = merge_appium_scripts(generated, imported)
    assert set(merged) == {"ios:english", "android:english"}


def test_normalize_fills_runtime_and_keeps_steps():
    normalized = normalize_imported_case_script(
        VALID_CASE, platform="android", case_id=12, title="示例用例"
    )
    assert normalized["case_id"] == 12
    assert normalized["platform"] == "android"
    assert normalized["runtime"]["capabilities"]["platformName"] == "Android"
    assert normalized["runtime"]["capabilities"]["appium:automationName"] == "UiAutomator2"
    assert normalized["runtime"]["reinstall_app"] is False
    assert normalized["steps"][1]["actions"][0]["text"] == "2222"
    assert normalized["steps"][1]["assertion"]["condition"] == "text_contains"


def test_normalize_rejects_coordinate_locator():
    case = {
        "platform": "android",
        "steps": [{
            "description": "点击坐标",
            "actions": [{
                "action": "click",
                "locator": {"strategy": "coordinate", "value": "100,200"},
            }],
            "assertion": None,
        }],
    }
    with pytest.raises(ScriptImportError, match="坐标定位器"):
        normalize_imported_case_script(case, platform="android")


def test_normalize_rejects_unsupported_action():
    case = {
        "platform": "android",
        "steps": [{
            "description": "返回上一页",
            "actions": [{"action": "back"}],
            "assertion": None,
        }],
    }
    with pytest.raises(ScriptImportError, match="不支持的动作"):
        normalize_imported_case_script(case, platform="android")


def test_normalize_requires_swipe_direction():
    case = {
        "platform": "android",
        "steps": [{
            "description": "向左滑动列表",
            "actions": [{
                "action": "swipe",
                "locator": {"strategy": "id", "value": "com.demo:id/list"},
            }],
            "assertion": None,
        }],
    }
    with pytest.raises(ScriptImportError, match="swipe_direction"):
        normalize_imported_case_script(case, platform="android")


def test_render_uses_current_template_and_passes_executor_contract():
    normalized = normalize_imported_case_script(
        VALID_CASE, platform="android", case_id=3, title="示例"
    )
    content = render_imported_case_script(normalized)
    text = content.decode("utf-8")

    assert "SCRIPT_TEMPLATE" not in text
    assert "__CASE_DATA__" not in text
    assert "__STEP_ACTION_CONTRACTS__" not in text
    assert "CASE = " in text
    assert "def test_case(driver):" in text

    # 执行器的同源契约校验必须通过，否则导入后仍会被拒跑
    ScriptTestExecutor._validate_embedded_case_contract(content)


def test_case_response_prefers_imported_scripts():
    from types import SimpleNamespace

    from app.schemas.test_case import TestCaseResponse

    generated = {
        "android:english": _metadata(execution_id=7, key="generated.py")
    }
    imported = {
        "android:english": _metadata(
            source=IMPORTED_SCRIPT_SOURCE, execution_id=0, key="imported.py"
        )
    }
    obj = SimpleNamespace(
        id=1, title="t", description=None, app_id=None, module_id=None,
        priority="P2", status="active", preconditions=None, postconditions=None,
        tags=[], appium_scripts=generated, imported_appium_scripts=imported,
        module=None, created_by=None, updated_by=None, created_at=None,
        updated_at=None, system_preconditions=None, steps=[],
    )

    response = TestCaseResponse.model_validate(obj)

    assert response.appium_scripts["android:english"]["key"] == "imported.py"
    # 内部字段不对外暴露，避免前端误用
    assert "imported_appium_scripts" not in response.model_dump()


def test_render_rejects_description_action_mismatch():
    case = {
        "platform": "android",
        "steps": [{
            "description": "输入「2222」",
            "actions": [{
                "action": "click",
                "locator": {"strategy": "id", "value": "com.demo:id/search"},
            }],
            "assertion": None,
        }],
    }
    normalized = normalize_imported_case_script(case, platform="android")
    content = render_imported_case_script(normalized)
    with pytest.raises(RuntimeError, match="动作轨迹不完整"):
        ScriptTestExecutor._validate_embedded_case_contract(content)
