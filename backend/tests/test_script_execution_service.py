from types import SimpleNamespace

import pytest

from app.core.script_test_executor import MAX_CAPTURE_BYTES, ScriptTestExecutor
from app.enums import (
    EXECUTION_STATUS_FAILED,
    EXECUTION_STATUS_PENDING,
    EXECUTION_STATUS_SKIPPED,
)
from app.schemas.execution import ExecutionCreate, ScriptExecutionCreate
from app.schemas.test_plan import (
    TestPlanExecuteRequest as PlanExecuteRequest,
    TestPlanScriptExecuteRequest as PlanScriptExecuteRequest,
)
from app.services.script_execution_service import (
    ScriptExecutionService,
    ScriptExecutionValidationError,
    refresh_script_result_to_current,
)
from app.services.execution_service import ExecutionService
from app.services.execution_service import resolve_finished_execution_status
from app.services.execution_snapshot_service import build_script_execution_snapshots
from app.services.test_plan_service import classify_finished_plan_case
from app.services.appium_script_service import SCRIPT_FORMAT_VERSION


def script_metadata(
    platform: str, execution_id: int = 100, language: str = "english",
    format_version: int = SCRIPT_FORMAT_VERSION,
) -> dict:
    return {
        "key": f"scripts/case-1-{platform}.py",
        "execution_id": execution_id,
        "format_version": format_version,
        "framework": "pytest",
        "locator_only": True,
        "platform": platform,
        "language": language,
    }


def case_with_scripts(**scripts):
    return SimpleNamespace(id=1, title="登录", appium_scripts=scripts)


def device(device_id: int, platform: str):
    return SimpleNamespace(
        id=device_id,
        platform=SimpleNamespace(value=platform),
        udid=f"udid-{device_id}",
        name=f"设备-{device_id}",
        os_version="18.0",
        appium_server_url="http://127.0.0.1:4723",
        busy=False,
    )


def test_script_executor_rejects_click_step_recorded_as_wait_before_device_execution():
    content = '''CASE = {
        "steps": [{
            "phase": "app_precondition",
            "step_order": 3,
            "description": "找到Log in按钮点击",
            "actions": [{"action": "wait", "duration_ms": 1000}],
        }],
    }
'''.encode()

    with pytest.raises(RuntimeError, match="动作轨迹不完整.*描述要求=点击.*wait"):
        ScriptTestExecutor._validate_embedded_case_contract(content)


def test_script_executor_accepts_matching_click_step():
    content = '''CASE = {
        "steps": [{
            "phase": "app_precondition",
            "step_order": 3,
            "description": "找到Log in按钮点击",
            "actions": [{"action": "click", "locator": {"strategy": "id", "value": "login"}}],
        }],
    }
'''.encode()

    ScriptTestExecutor._validate_embedded_case_contract(content)


@pytest.mark.parametrize("version", (55, 56, 57, 58, 59, 60, 61, 62))
def test_legacy_ios_script_uses_current_engine_and_recomputes_derived_fields(version):
    content = b'''CASE = {
        "platform": "ios",
        "runtime": {"capabilities": {"appium:udid": "old-device"}},
        "steps": [{
            "phase": "main",
            "step_order": 1,
            "description": "click login",
            "actions": [{
                "action": "click",
                "locator": {"strategy": "id", "value": "login"},
                "postcondition_locator": {"strategy": "id", "value": "otp"},
                "allow_click_retry": False,
                "verify_keyboard_hidden": True,
                "establish_input_focus": True,
            }],
        }],
    }
'''

    upgraded = ScriptTestExecutor._upgrade_ios_script_engine(content, "ios", version)

    assert upgraded != content
    upgraded_case = ScriptTestExecutor._extract_embedded_case(upgraded)
    original_case = ScriptTestExecutor._extract_embedded_case(content)
    assert upgraded_case["platform"] == original_case["platform"]
    assert upgraded_case["runtime"] == original_case["runtime"]
    assert upgraded_case["steps"][0]["description"] == "click login"
    assert upgraded_case["steps"][0]["actions"][0]["locator"] == {
        "strategy": "id", "value": "login"
    }
    assert "postcondition_locator" not in upgraded_case["steps"][0]["actions"][0]
    assert "allow_click_retry" not in upgraded_case["steps"][0]["actions"][0]
    assert "verify_keyboard_hidden" not in upgraded_case["steps"][0]["actions"][0]
    assert "establish_input_focus" not in upgraded_case["steps"][0]["actions"][0]
    assert b"wait_for_clicked_source_change" in upgraded


@pytest.mark.parametrize(
    ("platform", "version"),
    (("android", 55), ("ios", 54), ("ios", SCRIPT_FORMAT_VERSION)),
)
def test_script_engine_upgrade_leaves_out_of_scope_scripts_unchanged(
    platform, version
):
    content = b"CASE = {'platform': 'ios', 'steps': []}\n"

    assert (
        ScriptTestExecutor._upgrade_ios_script_engine(content, platform, version)
        is content
    )


def test_worker_downloads_current_script_when_queued_reference_is_stale(monkeypatch):
    latest = script_metadata("ios", execution_id=222, format_version=59)
    latest["key"] = "scripts/latest.py"
    test_case = SimpleNamespace(
        id=1, appium_scripts={"ios:english": latest},
    )
    execution = SimpleNamespace(
        execution_mode="script", plan_execution_id=247,
        app_language="english", test_case=test_case,
    )
    result = SimpleNamespace(
        platform="ios", script_key="scripts/stale.py",
        script_source_execution_id=111, script_format_version=58,
        script_sha256="stale-sha",
    )
    item = SimpleNamespace(
        id=11, status=EXECUTION_STATUS_PENDING, rerun_count=1,
        execution=execution, script_result=result,
    )

    class Query:
        def options(self, *args): return self
        def filter(self, *args): return self
        def one(self): return item

    class Oss:
        def is_enabled(self): return True
        def get_file(self, key):
            requested.append(key)
            return None

    requested = []
    db = SimpleNamespace(query=lambda model: Query())
    monkeypatch.setattr(
        "app.core.script_test_executor.get_oss_service", lambda: Oss()
    )

    with pytest.raises(RuntimeError, match="OSS 中的测试脚本不存在"):
        ScriptTestExecutor(db, item.id).execute()

    assert requested == ["scripts/latest.py"]
    assert result.script_key == "scripts/latest.py"
    assert result.script_source_execution_id == 222
    assert result.script_format_version == 59
    assert result.script_sha256 is None


def test_execution_reloads_content_when_current_script_keeps_same_oss_key():
    latest = script_metadata("ios", execution_id=222, format_version=59)
    execution = SimpleNamespace(
        app_language="english",
        test_case=SimpleNamespace(appium_scripts={"ios:english": latest}),
    )
    result = SimpleNamespace(
        platform="ios",
        script_key=latest["key"],
        script_source_execution_id=222,
        script_format_version=59,
        script_sha256="previous-execution-content-sha",
    )

    changed = refresh_script_result_to_current(result, execution)

    assert changed is False
    assert result.script_key == latest["key"]
    assert result.script_sha256 is None


def test_script_executor_rejects_optional_popup_as_business_click():
    content = '''CASE = {
        "steps": [{
            "phase": "app_precondition",
            "step_order": 3,
            "description": "找到Log in按钮点击",
            "actions": [{
                "action": "click",
                "locator": {"strategy": "id", "value": "permission_deny"},
                "optional": True,
            }],
        }],
    }
'''.encode()

    with pytest.raises(RuntimeError, match="动作轨迹不完整.*描述要求=点击"):
        ScriptTestExecutor._validate_embedded_case_contract(content)


def test_android_script_runtime_injects_xpath1_compatibility():
    item = SimpleNamespace(
        id=11,
        device=device(11, "android"),
        execution=SimpleNamespace(
            android_version=SimpleNamespace(
                bundle_id="com.example/.MainActivity",
                install_url="http://example.invalid/app.apk",
            ),
            ios_version=None,
        ),
    )

    runtime = ScriptTestExecutor._runtime_overrides(item)

    assert runtime["capabilities"]["appium:settings[enforceXPath1]"] is True
    assert runtime["capabilities"]["appium:settings[enableNotificationListener]"] is False
    assert runtime["capabilities"]["appium:settings[enableMultiWindows]"] is True


def test_script_execution_snapshot_ignores_all_configured_preconditions_and_postconditions():
    case = SimpleNamespace(
        id=15,
        title="沙/美股市场切换",
        description="验证市场切换",
        module=SimpleNamespace(name="账户页"),
        priority=SimpleNamespace(value="P1"),
        preconditions='[{"type": "ref_case", "case_id": 50}]',
        postconditions='[{"type": "action", "action": "重启app"}]',
        steps=[
            SimpleNamespace(
                id=2234,
                step_order=1,
                action="点击US选项",
                expected_result="页面数据更新为US账号下的数据",
                expected_image_url="",
            )
        ],
    )

    snapshot = build_script_execution_snapshots(case)

    assert snapshot["planned_step_groups_snapshot"] == {
        "suite_precondition": [],
        "case_precondition": [],
        "main": [
            {
                "id": None,
                "execution_device_id": None,
                "test_step_id": 2234,
                "step_order": 1,
                "status": "pending",
                "error_message": None,
                "from_cache": False,
                "duration_ms": None,
                "main_screenshot_path": None,
                "step_action": "点击US选项",
                "step_expected": "页面数据更新为US账号下的数据",
                "expected_image_url": "",
                "phase": "main",
                "ref_case_id": None,
                "ref_case_title": None,
            }
        ],
        "postcondition": [],
    }


def test_valid_script_requires_complete_executable_metadata():
    case = case_with_scripts(**{"android:english": script_metadata("android")})
    assert ScriptExecutionService.valid_script(case, "android", "english")["execution_id"] == 100
    assert ScriptExecutionService.valid_script(case, "android", "arabic") is None

    for missing_field in ("key", "execution_id", "framework", "locator_only"):
        invalid = script_metadata("android")
        invalid.pop(missing_field)
        case.appium_scripts = {"android:english": invalid}
        assert ScriptExecutionService.valid_script(case, "android", "english") is None


def test_legacy_platform_script_is_not_executable():
    legacy = script_metadata("android", language="arabic")
    legacy.pop("language")
    legacy["system_preconditions"] = {"app_language": "arabic"}
    case = case_with_scripts(android=legacy)

    assert ScriptExecutionService.valid_script(case, "android", "arabic") is None
    assert ScriptExecutionService.valid_script(case, "android", "english") is None


def test_available_languages_are_isolated_by_platform():
    case = case_with_scripts(**{
        "android:english": script_metadata("android", language="english"),
        "android:arabic": script_metadata("android", language="arabic"),
        "ios:english": script_metadata("ios", language="english"),
    })

    assert ScriptExecutionService.available_languages(case, "android") == ["arabic", "english"]
    assert ScriptExecutionService.available_languages(case, "ios") == ["english"]


def test_plan_script_options_explain_empty_language_intersection():
    cases = [
        SimpleNamespace(
            id=1,
            title="登录",
            appium_scripts={
                "android:english": script_metadata("android", language="english"),
                "ios:english": script_metadata("ios", language="english"),
            },
        ),
        SimpleNamespace(id=2, title="下单", appium_scripts={}),
    ]

    options = ScriptExecutionService.build_plan_script_options(cases)

    assert options["case_count"] == 2
    assert options["platform_languages"] == {"android": [], "ios": [], "web": []}
    assert options["cases"][1] == {
        "case_id": 2,
        "case_title": "下单",
        "platform_languages": {"android": [], "ios": [], "web": []},
    }


def test_skipped_status_schema_check_rejects_database_before_migration(monkeypatch):
    class EnumType:
        enums = [
            "pending", "running", "success", "failed",
            "partial_success", "cancelled",
        ]

    inspector = SimpleNamespace(
        get_columns=lambda table: [
            {"name": "status", "type": EnumType()}
        ]
    )
    monkeypatch.setattr(
        "app.services.script_execution_service.inspect",
        lambda bind: inspector,
    )
    db = SimpleNamespace(get_bind=lambda: object())

    with pytest.raises(
        ScriptExecutionValidationError,
        match=r"alembic upgrade head.*execution, execution_device",
    ):
        ScriptExecutionService(db).ensure_skipped_status_supported()


def test_skipped_status_schema_check_accepts_upgraded_database(monkeypatch):
    class EnumType:
        enums = [
            "pending", "running", "success", "failed",
            "partial_success", "skipped", "cancelled",
        ]

    inspector = SimpleNamespace(
        get_columns=lambda table: [
            {"name": "status", "type": EnumType()}
        ]
    )
    monkeypatch.setattr(
        "app.services.script_execution_service.inspect",
        lambda bind: inspector,
    )
    db = SimpleNamespace(get_bind=lambda: object())

    ScriptExecutionService(db).ensure_skipped_status_supported()


def test_validate_matrix_rejects_language_without_matching_scripts():
    case = case_with_scripts(**{
        "android:english": script_metadata("android", language="english"),
    })

    with pytest.raises(ScriptExecutionValidationError) as caught:
        ScriptExecutionService(SimpleNamespace()).validate_matrix(
            [case], [device(1, "android")], "arabic"
        )

    assert caught.value.missing_scripts[0]["language"] == "arabic"


def test_validate_matrix_reports_every_missing_case_and_platform():
    cases = [
        case_with_scripts(**{"android:english": script_metadata("android")}),
        SimpleNamespace(id=2, title="注册", appium_scripts={}),
    ]
    devices = [device(1, "android"), device(2, "ios")]

    with pytest.raises(ScriptExecutionValidationError) as caught:
        ScriptExecutionService(SimpleNamespace()).validate_matrix(cases, devices, "english")

    assert caught.value.missing_scripts == [
        {"case_id": 1, "case_title": "登录", "platforms": ["ios"], "language": "english"},
        {"case_id": 2, "case_title": "注册", "platforms": ["android", "ios"], "language": "english"},
    ]


def test_normal_execution_remains_ai_mode_when_case_has_scripts(monkeypatch):
    added = []
    test_case = SimpleNamespace(
        id=1,
        title="登录",
        description="验证登录",
        module=None,
        priority=None,
        preconditions=None,
        postconditions=None,
        steps=[],
        appium_scripts={
            "android:english": script_metadata("android", execution_id=101),
        },
    )
    selected_device = device(11, "android")

    class QueryStub:
        def filter(self, *args, **kwargs):
            return self

        def first(self):
            return test_case

    class DbStub:
        def query(self, *args, **kwargs):
            return QueryStub()

        def add(self, value):
            added.append(value)

        def flush(self):
            for value in added:
                if value.__class__.__name__ == "Execution" and value.id is None:
                    value.id = 99

        def commit(self):
            return None

        def refresh(self, value):
            return None

    service = ExecutionService(DbStub())
    monkeypatch.setattr(
        service.device_service,
        "get_available_devices",
        lambda **kwargs: [selected_device],
    )
    monkeypatch.setattr(service, "lock_available_devices", lambda devices: devices)
    monkeypatch.setattr(service, "_trigger_execution_tasks", lambda execution_id: None)

    execution = service.create_execution(ExecutionCreate(
        test_case_id=test_case.id,
        device_ids=[selected_device.id],
    ))

    assert execution.execution_mode == "ai"
    assert execution.app_language == "english"
    assert any(item.__class__.__name__ == "ExecutionDevice" for item in added)
    assert not any(item.__class__.__name__ == "ScriptExecutionResult" for item in added)


def test_create_device_records_uses_matching_platform_script():
    added = []

    class DbStub:
        def add(self, value):
            added.append(value)

        def flush(self):
            for value in added:
                if value.__class__.__name__ == "ExecutionDevice" and value.id is None:
                    value.id = len([item for item in added if item.__class__.__name__ == "ExecutionDevice"])

    case = case_with_scripts(**{
        "android:english": script_metadata("android", 101),
        "ios:english": script_metadata("ios", 102),
    })
    devices = [device(11, "android"), device(12, "ios")]
    ScriptExecutionService(DbStub())._create_device_records(
        SimpleNamespace(id=99, app_language="english"), case, devices
    )

    results = [item for item in added if item.__class__.__name__ == "ScriptExecutionResult"]
    assert [(item.platform, item.script_source_execution_id) for item in results] == [
        ("android", 101),
        ("ios", 102),
    ]
    assert all(item.busy for item in devices)


def test_plan_device_records_skip_only_missing_platform_script():
    added = []

    class DbStub:
        def add(self, value):
            added.append(value)

        def flush(self):
            for value in added:
                if value.__class__.__name__ == "ExecutionDevice" and value.id is None:
                    value.id = len([
                        item for item in added
                        if item.__class__.__name__ == "ExecutionDevice"
                    ])

    case = case_with_scripts(**{
        "ios:english": script_metadata("ios", 102),
    })
    devices = [device(11, "android"), device(12, "ios")]
    ScriptExecutionService(DbStub())._create_device_records(
        SimpleNamespace(id=99, app_language="english"),
        case,
        devices,
        skip_missing=True,
    )

    records = [
        item for item in added if item.__class__.__name__ == "ExecutionDevice"
    ]
    results = [
        item for item in added if item.__class__.__name__ == "ScriptExecutionResult"
    ]
    assert records[0].status == EXECUTION_STATUS_SKIPPED
    assert "android 平台 english 语言脚本" in records[0].last_error
    assert records[0].finished_at is not None
    assert records[1].status == EXECUTION_STATUS_PENDING
    assert [(item.platform, item.script_source_execution_id) for item in results] == [
        ("ios", 102),
    ]
    assert devices[0].busy is False
    assert devices[1].busy is True


@pytest.mark.parametrize(
    ("statuses", "expected"),
    [
        (["success", "skipped"], "success"),
        (["skipped", "skipped"], "skipped"),
        (["failed", "skipped"], "failed"),
        (["success", "failed"], "partial_success"),
    ],
)
def test_execution_status_aggregation_with_skipped_devices(statuses, expected):
    assert resolve_finished_execution_status(statuses) == expected


@pytest.mark.parametrize(
    ("statuses", "expected"),
    [
        (["success", "skipped"], "passed"),
        (["skipped", "skipped"], "skipped"),
        (["failed", "skipped"], "failed"),
        (["success", "failed"], "failed"),
    ],
)
def test_plan_case_classification_with_skipped_devices(statuses, expected):
    assert classify_finished_plan_case(statuses) == expected


def test_dispatch_chains_same_device_and_groups_different_devices(monkeypatch):
    applied = []

    class Signature:
        def __init__(self, value):
            self.value = value

        def apply_async(self):
            applied.append(self.value)

    monkeypatch.setattr("celery.chain", lambda values: Signature(("chain", [item.value for item in values])))
    monkeypatch.setattr("celery.group", lambda *values: Signature(("group", [item.value for item in values])))
    monkeypatch.setattr(
        "app.tasks.execution_tasks.execute_script_on_device.si",
        lambda item_id: Signature(("task", item_id)),
    )
    executions = [
        SimpleNamespace(id=1, execution_devices=[
            SimpleNamespace(
                id=10, device_id=1, status=EXECUTION_STATUS_SKIPPED,
                script_result=None,
            ),
            SimpleNamespace(
                id=11, device_id=1, status=EXECUTION_STATUS_PENDING,
                script_result=SimpleNamespace(),
            ),
        ]),
        SimpleNamespace(id=2, execution_devices=[
            SimpleNamespace(
                id=12, device_id=1, status=EXECUTION_STATUS_PENDING,
                script_result=SimpleNamespace(),
            ),
            SimpleNamespace(
                id=21, device_id=2, status=EXECUTION_STATUS_PENDING,
                script_result=SimpleNamespace(),
            ),
        ]),
    ]

    ScriptExecutionService(SimpleNamespace()).dispatch(executions)

    assert applied == [("group", [
        ("chain", [("task", 11), ("task", 12)]),
        ("task", 21),
    ])]


@pytest.mark.parametrize(
    ("platform", "port_name", "port"),
    [("android", "appium:systemPort", 8217), ("ios", "appium:wdaLocalPort", 8117)],
)
def test_runtime_overrides_injects_device_and_isolated_platform_port(
    platform, port_name, port, monkeypatch
):
    if platform == "ios":
        class Response:
            status_code = 200

            @staticmethod
            def json():
                return {"bundle_ids": ["com.facebook.WebDriverAgentRunner.xctrunner"]}

        monkeypatch.setattr("requests.Session.get", lambda *args, **kwargs: Response())
    execution = SimpleNamespace(android_version=None, ios_version=None)
    runtime = ScriptTestExecutor._runtime_overrides(
        SimpleNamespace(device=device(17, platform), execution=execution)
    )

    assert runtime["server_url"] == "http://127.0.0.1:4723"
    assert runtime["capabilities"]["appium:udid"] == "udid-17"
    assert runtime["capabilities"][port_name] == port
    if platform == "android":
        assert runtime["capabilities"]["appium:ignoreHiddenApiPolicyError"] is True
        assert runtime["capabilities"]["appium:settings[enableMultiWindows]"] is True
    else:
        assert "appium:ignoreHiddenApiPolicyError" not in runtime["capabilities"]
        assert runtime["capabilities"]["appium:usePrebuiltWDA"] is True
        assert runtime["capabilities"]["appium:shouldUseSingletonTestManager"] is True
        assert runtime["capabilities"]["appium:derivedDataPath"] == "/tmp/appium-wda-udid-17"
        assert runtime["capabilities"]["appium:wdaLaunchTimeout"] == 300000
        assert runtime["capabilities"]["appium:showXcodeLog"] is True


def test_ios_runtime_falls_back_to_build_when_wda_probe_fails(monkeypatch):
    monkeypatch.setattr(
        "requests.Session.get",
        lambda *args, **kwargs: (_ for _ in ()).throw(OSError("agent unavailable")),
    )
    execution = SimpleNamespace(android_version=None, ios_version=None)

    runtime = ScriptTestExecutor._runtime_overrides(
        SimpleNamespace(device=device(17, "ios"), execution=execution)
    )

    assert runtime["capabilities"]["appium:usePrebuiltWDA"] is False


@pytest.mark.parametrize(
    ("platform", "bundle_id", "expected_bundle_id", "expected_activity"),
    [
        ("android", "com.example/.MainActivity", "com.example", ".MainActivity"),
        ("ios", "com.example.ios", "com.example.ios", None),
    ],
)
def test_runtime_overrides_uses_selected_platform_version(
    platform, bundle_id, expected_bundle_id, expected_activity
):
    selected_version = SimpleNamespace(
        bundle_id=bundle_id, install_url="https://example.invalid/app-package"
    )
    execution = SimpleNamespace(
        android_version=selected_version if platform == "android" else None,
        ios_version=selected_version if platform == "ios" else None,
    )

    runtime = ScriptTestExecutor._runtime_overrides(
        SimpleNamespace(device=device(18, platform), execution=execution)
    )

    assert runtime["bundle_id"] == expected_bundle_id
    assert runtime["install_url"] == "https://example.invalid/app-package"
    if expected_activity is None:
        assert "app_activity" not in runtime
    else:
        assert runtime["app_activity"] == expected_activity


def test_script_requests_keep_all_normal_execution_parameters():
    case_fields = set(ExecutionCreate.model_fields) - {"is_debug_mode"}
    plan_fields = set(PlanExecuteRequest.model_fields)

    assert case_fields == set(ScriptExecutionCreate.model_fields)
    assert "is_debug_mode" not in ScriptExecutionCreate.model_fields
    assert plan_fields == set(PlanScriptExecuteRequest.model_fields)


def test_execution_requests_default_missing_target_language_to_english():
    case_request = ScriptExecutionCreate(test_case_id=1, app_language=None)
    plan_request = PlanScriptExecuteRequest(app_language="  ")

    assert case_request.app_language == "english"
    assert plan_request.app_language == "english"


def test_execution_requests_reject_invalid_target_language():
    with pytest.raises(ValueError):
        ScriptExecutionCreate(test_case_id=1, app_language="EN")


def test_read_capture_limits_persisted_output(tmp_path):
    output = tmp_path / "pytest.log"
    output.write_bytes(b"x" * (MAX_CAPTURE_BYTES + 10))

    text, truncated = ScriptTestExecutor._read_capture(str(output))

    assert len(text) == MAX_CAPTURE_BYTES
    assert truncated is True


def test_legacy_script_executor_retries_fixture_install_download_timeout():
    stdout = """开始重装应用: com.example
ERROR at setup of test_case
reinstall_app
应用重装失败 | 原因=Cannot download the app: read ETIMEDOUT
"""

    assert ScriptTestExecutor._is_retryable_legacy_install_failure(
        1, stdout, ""
    ) is True


@pytest.mark.parametrize(
    "output",
    [
        "ERROR at setup of test_case\nreinstall_app\nHTTP 404 Not Found",
        "ERROR at setup of test_case\nreinstall_app\nINSTALL_PARSE_FAILED_NO_CERTIFICATES",
        "FAILED test_case\n执行 main 步骤 1\nread ETIMEDOUT",
        "执行 case_precondition 步骤 1\nERROR at setup of test_case\nreinstall_app\nread ETIMEDOUT",
    ],
)
def test_legacy_script_executor_does_not_retry_unsafe_failures(output):
    assert ScriptTestExecutor._is_retryable_legacy_install_failure(
        1, output, ""
    ) is False


def test_legacy_ios_script_retries_wda_failure_before_steps_start():
    output = """开始重装应用: com.example
ERROR at setup of test_case
WebDriverException: Unable to launch WebDriverAgent
Original error: xcodebuild failed with code 70
"""

    assert ScriptTestExecutor._is_retryable_legacy_ios_wda_failure(
        1, output, ""
    ) is True


@pytest.mark.parametrize(
    "output",
    [
        "FAILED test_case\n执行 main 步骤 1\nsocket hang up",
        "执行 case_precondition 步骤 1\nERROR at setup of test_case\nxcodebuild failed",
        "ERROR at setup of test_case\n应用安装包不存在",
    ],
)
def test_legacy_ios_script_does_not_retry_business_or_non_wda_failure(output):
    assert ScriptTestExecutor._is_retryable_legacy_ios_wda_failure(
        1, output, ""
    ) is False


def test_legacy_ios_wda_recovery_switches_runtime_to_build(monkeypatch):
    posts = []

    class Session:
        trust_env = True

        def post(self, url, **kwargs):
            posts.append((url, kwargs))
            return SimpleNamespace(status_code=200)

    monkeypatch.setattr("requests.Session", Session)
    target = device(17, "ios")
    runtime = {
        "capabilities": {
            "appium:wdaLocalPort": 8117,
            "appium:usePrebuiltWDA": True,
        }
    }

    ScriptTestExecutor._recover_legacy_ios_wda(
        target, runtime, "Unable to launch WebDriverAgent: socket hang up"
    )

    assert runtime["capabilities"]["appium:usePrebuiltWDA"] is False
    assert posts == [(
        "http://127.0.0.1:5070/ios/kill-port",
        {"json": {"port": 8117}, "timeout": 10},
    )]


def test_merge_captures_keeps_first_and_last_failure_evidence():
    first = "FIRST_INSTALL_ERROR\n" + "a" * MAX_CAPTURE_BYTES
    last = "LAST_PYTEST_RESULT\n" + "z" * MAX_CAPTURE_BYTES

    merged, truncated = ScriptTestExecutor._merge_captures([first, last])

    assert truncated is True
    assert len(merged.encode("utf-8")) <= MAX_CAPTURE_BYTES
    assert merged.startswith("FIRST_INSTALL_ERROR")
    assert merged.endswith("z" * 100)
    assert "merged pytest output truncated" in merged


def test_fail_undispatched_marks_pending_records_and_releases_devices(monkeypatch):
    commits = []
    released = []
    updated = []
    result = SimpleNamespace(finished_at=None)
    item = SimpleNamespace(
        status=EXECUTION_STATUS_PENDING, last_error=None, finished_at=None,
        script_result=result, device_id=7,
    )
    execution = SimpleNamespace(id=31, execution_devices=[item])
    db = SimpleNamespace(flush=lambda: None, commit=lambda: commits.append(True))

    monkeypatch.setattr(
        "app.services.script_execution_service.ExecutionService.release_device_if_no_active_executions",
        lambda self, device_id: released.append(device_id),
    )
    monkeypatch.setattr(
        "app.services.script_execution_service.ExecutionService.update_execution_status",
        lambda self, execution_id: updated.append(execution_id),
    )

    ScriptExecutionService(db)._fail_undispatched([execution], RuntimeError("broker unavailable"))

    assert item.status == EXECUTION_STATUS_FAILED
    assert "broker unavailable" in item.last_error
    assert result.finished_at == item.finished_at
    assert released == [7]
    assert updated == [31]
    assert commits
