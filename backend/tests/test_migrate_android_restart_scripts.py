import importlib.util
from pathlib import Path

import pytest

from app.services.appium_script_service import SCRIPT_TEMPLATE


SCRIPT_PATH = Path(__file__).resolve().parents[1] / "scripts" / "migrate_android_restart_scripts.py"
SPEC = importlib.util.spec_from_file_location("migrate_android_restart_scripts", SCRIPT_PATH)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def sample_script(action="restart_app") -> bytes:
    return f'''import time
CASE = {{"steps": [{{"actions": [{{"action": "{action}"}}]}}]}}
PLATFORM = "android"
RUNTIME = {{"bundle_id": "com.example"}}

def configure_android_xpath_engine(driver):
    return None

def is_android_xpath_engine_error(exc):
    return False

def execute(driver, action):
    kind = action["action"]
    try:
        if kind == "wait":
            pass
        elif kind == "restart_app":
            driver.terminate_app(RUNTIME["bundle_id"])
            driver.activate_app(RUNTIME["bundle_id"])
    except Exception:
        raise
'''.encode()


def test_patch_restart_script_injects_template_helpers_and_replaces_old_block():
    helpers = MODULE.restart_helper_source(SCRIPT_TEMPLATE)
    migrated, changed = MODULE.patch_restart_script(sample_script(), helpers)
    text = migrated.decode()

    assert changed is True
    assert "def restart_app_safely" in text
    assert "def wait_for_app_state" in text
    assert "restart_app_safely(driver)" in text
    assert "driver.terminate_app" not in text
    compile(text, "migrated.py", "exec")


def test_patch_restart_script_is_idempotent():
    helpers = MODULE.restart_helper_source(SCRIPT_TEMPLATE)
    migrated, changed = MODULE.patch_restart_script(sample_script(), helpers)
    second, second_changed = MODULE.patch_restart_script(migrated, helpers)

    assert changed is True
    assert second_changed is False
    assert second == migrated


def test_patch_restart_script_upgrades_existing_v46_helpers():
    helpers = MODULE.restart_helper_source(SCRIPT_TEMPLATE)
    migrated, changed = MODULE.patch_restart_script(sample_script(), helpers)
    legacy_restart = b'''def restart_app_safely(driver):
    bundle_id = RUNTIME["bundle_id"]
    driver.execute_script(
        "mobile: shell",
        {"command": "am", "args": ["force-stop", bundle_id]},
    )
    driver.activate_app(bundle_id)'''
    module = MODULE.ast.parse(migrated.decode())
    restart_node = next(
        node for node in module.body
        if isinstance(node, MODULE.ast.FunctionDef)
        and node.name == "restart_app_safely"
    )
    start, end = MODULE._node_span(migrated, restart_node)
    legacy = migrated[:start] + legacy_restart + migrated[end:]

    upgraded, upgraded_changed = MODULE.patch_restart_script(legacy, helpers)

    assert changed is True
    assert upgraded_changed is True
    assert upgraded == migrated
    assert b'"mobile: shell"' not in upgraded


def test_template_from_source_reads_version_and_template(tmp_path):
    source = tmp_path / "appium_script_service.py"
    source.write_text(
        'SCRIPT_FORMAT_VERSION = 47\nSCRIPT_TEMPLATE = r"""template-body"""\n',
        encoding="utf-8",
    )

    version, template = MODULE.template_from_source(source)

    assert version == 47
    assert template == "template-body"


def test_patch_restart_script_skips_case_without_restart_action():
    helpers = MODULE.restart_helper_source(SCRIPT_TEMPLATE)
    content = sample_script(action="wait")

    migrated, changed = MODULE.patch_restart_script(content, helpers)

    assert changed is False
    assert migrated == content


def test_patch_restart_script_rejects_unknown_restart_implementation():
    helpers = MODULE.restart_helper_source(SCRIPT_TEMPLATE)
    content = sample_script().replace(
        b'driver.terminate_app(RUNTIME["bundle_id"])',
        b'driver.execute_script("custom restart")',
    )

    with pytest.raises(RuntimeError, match="实际命中 0 次"):
        MODULE.patch_restart_script(content, helpers)
