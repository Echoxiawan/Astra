import ast
from types import SimpleNamespace
from unittest.mock import ANY, Mock, call

import pytest

from app.services.appium_script_service import (
    AppiumScriptService,
    SCRIPT_TEMPLATE,
    ScriptGenerationError,
    executable_script_variants_map,
    get_script_variant,
    list_script_variants,
    script_variant_key,
    SCRIPT_FORMAT_VERSION,
    stabilize_ios_application_records,
)
from app.schemas.test_case import TestCaseResponse as CaseResponseSchema
from app.enums import (
    EXECUTION_STATUS_FAILED,
    EXECUTION_STATUS_SUCCESS,
    ExecutionModeEnum,
)


def test_older_template_version_stays_executable():
    """模板升版不得屏蔽存量脚本：改一个平台的模板不该作废另一个平台的脚本。"""
    current = {
        "key": "current.py", "execution_id": 100, "format_version": SCRIPT_FORMAT_VERSION,
        "framework": "pytest", "locator_only": True,
        "platform": "android", "language": "english",
    }
    previous = {**current, "format_version": SCRIPT_FORMAT_VERSION - 1}

    assert get_script_variant({"android:english": current}, "android", "english") == current
    assert get_script_variant({"android:english": previous}, "android", "english") == previous
    # 版本号缺失/为 0 仍属无效元数据
    assert get_script_variant(
        {"android:english": {**current, "format_version": 0}}, "android", "english"
    ) is None


def test_backend_response_exposes_script_and_template_versions():
    current = {
        "key": "current.py", "execution_id": 100,
        "format_version": SCRIPT_FORMAT_VERSION, "framework": "pytest",
        "locator_only": True, "platform": "ios", "language": "english",
    }
    previous = {**current, "key": "previous.py", "format_version": SCRIPT_FORMAT_VERSION - 1,
                "platform": "android"}
    scripts = {"ios:english": current, "android:english": previous}

    exposed = executable_script_variants_map(scripts)
    assert set(exposed) == {"ios:english", "android:english"}
    # 两个变体都带后端模板版本，前端据此提示“可重跑刷新”，但不影响可用性
    assert exposed["ios:english"]["template_version"] == SCRIPT_FORMAT_VERSION
    assert exposed["android:english"]["template_version"] == SCRIPT_FORMAT_VERSION
    assert exposed["android:english"]["format_version"] == SCRIPT_FORMAT_VERSION - 1

    response = CaseResponseSchema.model_validate({
        "id": 1,
        "title": "脚本版本展示",
        "appium_scripts": scripts,
        "steps": [],
    })
    assert response.appium_scripts == exposed


def test_script_variant_key_contains_platform_and_normalized_language():
    assert script_variant_key("Android", "English") == "android:english"
    assert script_variant_key("ios", None) == "ios:english"
    assert script_variant_key("android", "english") != script_variant_key("android", "arabic")
    assert script_variant_key("android", "english") != script_variant_key("ios", "english")


def test_ios_dynamic_sidebar_profile_locator_uses_stable_component_structure():
    records = [
        {
            "step_action": "点击顶部侧边栏图标",
            "action": {
                "action": "click",
                "locator": {
                    "strategy": "accessibility_id",
                    "value": "watchlist:icon_nav_sidebar",
                },
            },
        },
        {
            "step_action": "点击顶部头像",
            "action": {
                "action": "click",
                "locator": {
                    "strategy": "xpath",
                    "value": (
                        "//XCUIElementTypeStaticText"
                        "[@name='HSARSideMenu.SideMenuVC:运行时昵称']"
                    ),
                },
            },
        },
    ]

    stabilized = stabilize_ios_application_records(records)

    assert stabilized[0]["element_assertion"]["locator"]["value"] == (
        "HSARSideMenu.SideMenuVC:icon_btn_scan"
    )
    profile_value = stabilized[1]["action"]["locator"]["value"]
    assert "运行时昵称" not in profile_value
    assert "icon_btn_scan" in profile_value
    assert records[1]["action"]["locator"]["value"].endswith(
        "运行时昵称']"
    )


def test_publish_uses_english_when_target_language_is_missing(monkeypatch):
    execution = SimpleNamespace(
        id=201,
        status=EXECUTION_STATUS_SUCCESS,
        execution_mode=ExecutionModeEnum.ai.value,
        is_debug_mode=False,
        app_language=None,
        execution_devices=[],
        test_case=SimpleNamespace(appium_scripts={}),
    )
    execution.execution_devices = [
        SimpleNamespace(
            status=EXECUTION_STATUS_SUCCESS,
            action_trace=[{"action": "click"}],
            execution=execution,
        )
    ]

    class QueryStub:
        def options(self, *args, **kwargs):
            return self

        def filter(self, *args, **kwargs):
            return self

        def first(self):
            return execution

    db = SimpleNamespace(query=lambda *args, **kwargs: QueryStub())

    service = AppiumScriptService(db)
    monkeypatch.setattr(service, "_successful_sources_by_platform", lambda value: {})

    assert service.publish(execution.id) is False
    assert script_variant_key("android", execution.app_language) == "android:english"


def test_legacy_platform_key_is_never_listed_or_executed():
    legacy = {
        "key": "legacy.py", "execution_id": 100, "format_version": SCRIPT_FORMAT_VERSION,
        "framework": "pytest", "locator_only": True,
        "platform": "android", "language": "english",
    }
    current = {
        "key": "current.py", "execution_id": 101, "format_version": SCRIPT_FORMAT_VERSION,
        "framework": "pytest", "locator_only": True,
        "platform": "android", "language": "english",
    }
    scripts = {"android": legacy, "android:english": current}

    assert get_script_variant(scripts, "android", "english")["key"] == "current.py"
    assert [item["key"] for item in list_script_variants(scripts)] == ["current.py"]


@pytest.mark.parametrize(
    "key, metadata_updates",
    [
        ("android", {}),
        ("android:english", {"platform": "ios"}),
        ("android:english", {"language": "arabic"}),
        ("android:english", {"format_version": 0}),
        ("android:english", {"framework": "unittest"}),
        ("android:english", {"locator_only": False}),
    ],
)
def test_script_metadata_key_platform_language_and_version_must_all_match(
    key, metadata_updates
):
    metadata = {
        "key": "current.py",
        "execution_id": 101,
        "format_version": SCRIPT_FORMAT_VERSION,
        "framework": "pytest",
        "locator_only": True,
        "platform": "android",
        "language": "english",
        **metadata_updates,
    }
    scripts = {key: metadata}

    assert get_script_variant(scripts, "android", "english") is None
    assert list_script_variants(scripts) == []


def make_publishable_device(
    *,
    execution_mode=ExecutionModeEnum.ai.value,
    is_debug_mode=False,
):
    execution = SimpleNamespace(
        id=200,
        status="running",
        plan_execution_id=9001,
        is_debug_mode=is_debug_mode,
        execution_mode=execution_mode,
        app_language="english",
        test_case=SimpleNamespace(appium_scripts={}),
    )
    source = SimpleNamespace(
        id=300,
        status=EXECUTION_STATUS_SUCCESS,
        action_trace=[{"action": "click"}],
        execution=execution,
        device=SimpleNamespace(platform=SimpleNamespace(value="android")),
    )
    execution.execution_devices = [
        source,
        SimpleNamespace(status="running", action_trace=None),
    ]
    return execution, source


def test_ai_device_can_publish_before_parent_execution_finishes():
    execution, source = make_publishable_device()
    service = AppiumScriptService.__new__(AppiumScriptService)

    assert service._can_publish(execution) is True
    assert service._can_publish_device(source) is True


def test_script_mode_device_never_generates_ai_script():
    execution, source = make_publishable_device(
        execution_mode=ExecutionModeEnum.script.value
    )
    service = AppiumScriptService.__new__(AppiumScriptService)

    assert service._can_publish(execution) is False
    assert service._can_publish_device(source) is False


def test_debug_mode_device_never_generates_script():
    execution, source = make_publishable_device(is_debug_mode=True)
    service = AppiumScriptService.__new__(AppiumScriptService)

    assert service._can_publish(execution) is False
    assert service._can_publish_device(source) is False


@pytest.mark.parametrize(
    "status, action_trace",
    [
        (EXECUTION_STATUS_FAILED, [{"action": "click"}]),
        (EXECUTION_STATUS_SUCCESS, []),
    ],
)
def test_device_publish_requires_success_and_action_trace(status, action_trace):
    _, source = make_publishable_device()
    source.status = status
    source.action_trace = action_trace

    assert AppiumScriptService._can_publish_device(source) is False


def test_publish_device_routes_successful_platform_without_waiting_for_parent(
    monkeypatch,
):
    execution, source = make_publishable_device()

    class QueryStub:
        def options(self, *args, **kwargs):
            return self

        def filter(self, *args, **kwargs):
            return self

        def first(self):
            return source

    db = SimpleNamespace(query=lambda *args, **kwargs: QueryStub())
    service = AppiumScriptService(db)
    monkeypatch.setattr(
        "app.services.appium_script_service.get_oss_service",
        lambda: SimpleNamespace(is_enabled=lambda: True),
    )
    publish_platform = Mock(return_value=True)
    monkeypatch.setattr(service, "_publish_platform", publish_platform)

    assert service.publish_device(source.id) is True
    publish_platform.assert_called_once_with(
        execution, execution.test_case, "android", source, ANY,
        force_refresh=False,
    )


def test_publish_device_passes_force_refresh_to_platform_publisher(monkeypatch):
    execution, source = make_publishable_device()

    class QueryStub:
        def options(self, *args, **kwargs):
            return self

        def filter(self, *args, **kwargs):
            return self

        def first(self):
            return source

    db = SimpleNamespace(query=lambda *args, **kwargs: QueryStub())
    service = AppiumScriptService(db)
    monkeypatch.setattr(
        "app.services.appium_script_service.get_oss_service",
        lambda: SimpleNamespace(is_enabled=lambda: True),
    )
    publish_platform = Mock(return_value=True)
    monkeypatch.setattr(service, "_publish_platform", publish_platform)

    assert service.publish_device(source.id, force_refresh=True) is True
    publish_platform.assert_called_once_with(
        execution, execution.test_case, "android", source, ANY,
        force_refresh=True,
    )


def compliant_records():
    return [
        {
            "phase": "main",
            "step_order": 1,
            "step_action": "点击登录按钮",
            "expected_result": "显示手机号输入框",
            "expected_image_url": "https://example.invalid/legacy-image.png",
            "action": {
                "action": "click",
                "locator": {"strategy": "id", "value": "com.example:id/login"},
            },
            "element_assertion": {
                "locator": {"strategy": "id", "value": "com.example:id/phone"},
                "condition": "visible",
                "description": "手机号输入框可见",
            },
        },
        {
            "phase": "main",
            "step_order": 2,
            "step_action": "输入手机号",
            "expected_result": "手机号输入成功",
            "action": {
                "action": "input",
                "locator": {"strategy": "id", "value": "com.example:id/phone"},
                "text": "13800138000",
            },
            "element_assertion": {
                "locator": {"strategy": "id", "value": "com.example:id/phone"},
                "condition": "attribute_equals",
                "attribute": "text",
                "expected_value": "13800138000",
                "description": "输入框内容正确",
            },
        },
    ]


def test_build_steps_rejects_coordinate_action():
    records = compliant_records()
    records[0]["action"] = {
        "action": "click",
        "coordinate": {"x": 0.5, "y": 0.5},
    }

    with pytest.raises(ScriptGenerationError, match="坐标"):
        AppiumScriptService._build_steps(records)


@pytest.mark.parametrize(
    "coordinate_payload",
    [
        {"coordinate": {}},
        {"target_type": "coordinate"},
    ],
)
def test_build_steps_rejects_coordinate_payload_or_target_type(coordinate_payload):
    records = compliant_records()
    records[0]["action"].update(coordinate_payload)

    with pytest.raises(ScriptGenerationError, match="坐标"):
        AppiumScriptService._build_steps(records)


def test_build_steps_allows_null_coordinate_with_element_locator():
    records = compliant_records()
    records[0]["action"].update({
        "coordinate": None,
        "target_type": "element",
    })

    steps = AppiumScriptService._build_steps(records)

    assert steps[0]["actions"][0]["locator"] == {
        "strategy": "id",
        "value": "com.example:id/login",
    }


def test_build_steps_requires_element_assertion():
    records = compliant_records()
    records[0].pop("element_assertion")

    with pytest.raises(ScriptGenerationError, match="缺少执行成功时的元素断言定位器"):
        AppiumScriptService._build_steps(records)


@pytest.mark.parametrize(
    "phase",
    ["app_precondition", "suite_precondition", "case_precondition", "postcondition"],
)
def test_non_main_success_action_does_not_require_element_assertion(phase):
    records = [
        {
            "phase": phase,
            "ref_case_id": 50 if phase in {"suite_precondition", "case_precondition"} else None,
            "step_order": 1,
            "step_action": "点击语言或环境准备按钮",
            "expected_result": "环境准备完成",
            "action": {
                "action": "click",
                "locator": {
                    "strategy": "accessibility_id",
                    "value": "prepare",
                },
            },
        },
        *compliant_records(),
    ]

    steps = AppiumScriptService._build_steps(records)

    assert steps[0]["phase"] == phase
    assert steps[0]["actions"][0]["locator"] == {
        "strategy": "accessibility_id",
        "value": "prepare",
    }
    assert steps[0]["assertion"] is None


def test_build_steps_keeps_executed_app_precondition_action_in_order():
    records = [
        {
            "phase": "app_precondition",
            "step_order": 1,
            "step_action": "切换应用语言为阿拉伯语",
            "action": {
                "action": "click",
                "locator": {
                    "strategy": "accessibility_id",
                    "value": "العربية",
                },
            },
        },
        *compliant_records(),
    ]

    steps = AppiumScriptService._build_steps(records)

    assert steps[0] == {
        "phase": "app_precondition",
        "ref_case_id": None,
        "step_order": 1,
        "description": "切换应用语言为阿拉伯语",
        "actions": [
            {
                "action": "click",
                "locator": {
                    "strategy": "accessibility_id",
                    "value": "العربية",
                },
                "optional": False,
                "allow_click_retry": False,
            }
        ],
        "assertion": None,
    }
    assert steps[1]["phase"] == "main"


def test_build_steps_rejects_precondition_that_claims_click_but_only_waited():
    records = [
        {
            "phase": "app_precondition",
            "step_order": 3,
            "step_action": "找到Log in按钮点击",
            "action": {"action": "wait", "duration_ms": 1000},
        },
        *compliant_records(),
    ]

    with pytest.raises(ScriptGenerationError, match="描述要求点击.*成功轨迹只有.*wait"):
        AppiumScriptService._build_steps(records)


def test_generated_script_replays_language_click_without_language_branching():
    records = [
        {
            "phase": "app_precondition",
            "step_order": 1,
            "step_action": "切换应用语言为العربية",
            "action": {
                "action": "click",
                "locator": {
                    "strategy": "accessibility_id",
                    "value": "العربية",
                },
            },
        },
        *compliant_records(),
    ]
    case = SimpleNamespace(
        id=101,
        title="阿拉伯语登录用例",
        preconditions="[]",
        postconditions="[]",
    )
    execution = SimpleNamespace(id=202, test_case=case)
    source = SimpleNamespace(action_trace=records)

    script = AppiumScriptService.render(
        AppiumScriptService.__new__(AppiumScriptService),
        execution,
        source,
        {
            "platform": "ios",
            "appium_server_url": "http://127.0.0.1:4723",
            "device_udid": "ios-device-1",
            "device_name": "测试 iPhone",
            "os_version": "18.0",
            "bundle_id": "com.example.ios",
            "install_url": "http://example.invalid/app.ipa",
        },
    )

    assert "切换应用语言为العربية" in script
    assert "'value': 'العربية'" in script
    assert "ensure_target_language" not in script
    assert "language_precondition" not in script


def test_generated_script_is_standalone_pytest_and_locator_only():
    case = SimpleNamespace(
        id=101,
        title="登录用例",
        preconditions="[]",
        postconditions="[]",
    )
    execution = SimpleNamespace(id=202, test_case=case)
    source = SimpleNamespace(action_trace=compliant_records())
    script = AppiumScriptService.render(
        AppiumScriptService.__new__(AppiumScriptService),
        execution,
        source,
        {
            "platform": "android",
            "appium_server_url": "http://127.0.0.1:4723",
            "device_udid": "test-device-001",
            "device_name": "测试设备",
            "os_version": "15",
            "bundle_id": "com.example/.MainActivity",
            "install_url": "http://example.invalid/app.apk",
        },
    )

    ast.parse(script)
    assert "import pytest" in script
    assert "def test_case(" in script
    assert "APPIUM_CONFIG_FILE" not in script
    assert 'os.getenv(RUNTIME_OVERRIDE_ENV)' in script
    assert "load_runtime_config" not in script
    assert "dataclass" not in script
    assert "CAPABILITIES" in script
    assert "appium:appPackage" in script
    assert "appium:appActivity" in script
    assert "appium:app':" not in script
    assert "'appium:fullReset':" not in script
    assert '"appium:fullReset":' not in script
    assert "from app." not in script
    assert "import requests" not in script
    assert "from app." not in script
    assert "PIL" not in script
    assert "get_screenshot" not in script
    assert "expected_image_url" not in script
    assert "测试脚本动作包含坐标" in script
    assert "http://127.0.0.1:4723" in script
    assert "test-device-001" in script
    assert "com.example" in script
    assert ".MainActivity" in script
    assert "Path(" not in script
    assert "read_text" not in script
    assert 'session.activate_app(RUNTIME["bundle_id"])' in script
    assert "install_session.install_app" in script
    assert script.count("webdriver.Remote(") == 2


def test_script_generation_rejects_runtime_price_locator():
    record = {
        "phase": "main",
        "step_order": 1,
        "step_action": "点击股票8040的Ask卖一档价格",
        "expected_result": "进入Trade下单页",
        "action": {
            "action": "click",
            "locator": {
                "strategy": "xpath",
                "value": (
                    "//XCUIElementTypeCell[.//XCUIElementTypeStaticText"
                    "[@name='HSARWatchlist.HSARWatchlistContentController:8040']]"
                    "//XCUIElementTypeStaticText"
                    "[@name='HSARWatchlist.HSARWatchlistContentController:13.48']"
                ),
            },
        },
        "element_assertion": {
            "locator": {"strategy": "accessibility_id", "value": "Trade:Trade"},
            "condition": "visible",
            "description": "进入交易页",
        },
    }

    with pytest.raises(Exception, match=r"动态显示值.*13\.48"):
        AppiumScriptService._build_steps([record])


def test_script_generation_allows_declared_business_number_anchor():
    record = {
        "phase": "main",
        "step_order": 1,
        "step_action": "点击股票8040",
        "expected_result": "进入详情页",
        "action": {
            "action": "click",
            "locator": {
                "strategy": "xpath",
                "value": (
                    "//XCUIElementTypeCell[.//XCUIElementTypeStaticText"
                    "[@name='HSARWatchlist.HSARWatchlistContentController:8040']]"
                ),
            },
        },
        "element_assertion": {
            "locator": {"strategy": "accessibility_id", "value": "Detail:Title"},
            "condition": "visible",
            "description": "进入详情页",
        },
    }

    steps = AppiumScriptService._build_steps([record])

    assert "8040" in steps[0]["actions"][0]["locator"]["value"]


def test_script_generation_rejects_runtime_assertion_expected_value():
    record = {
        "phase": "main",
        "step_order": 1,
        "step_action": "查看股票8040",
        "expected_result": "当前行情已显示",
        "action": {
            "action": "click",
            "locator": {"strategy": "accessibility_id", "value": "Stock8040"},
        },
        "element_assertion": {
            "locator": {"strategy": "accessibility_id", "value": "LastPrice"},
            "condition": "text_contains",
            "expected_value": "13.48",
            "description": "当前行情已显示",
        },
    }

    with pytest.raises(Exception, match=r"动态显示值.*13\.48"):
        AppiumScriptService._build_steps([record])


def test_script_generation_allows_declared_assertion_expected_value():
    record = {
        "phase": "main",
        "step_order": 1,
        "step_action": "切换 US 账户",
        "expected_result": "显示账号 500009287",
        "action": {
            "action": "click",
            "locator": {"strategy": "accessibility_id", "value": "US"},
        },
        "element_assertion": {
            "locator": {"strategy": "accessibility_id", "value": "Account"},
            "condition": "text_contains",
            "expected_value": "500009287",
            "description": "US 账号已显示",
        },
    }

    steps = AppiumScriptService._build_steps([record])

    assert steps[0]["assertion"]["expected_value"] == "500009287"


def test_template_has_no_project_or_image_dependencies():
    assert "from app." not in SCRIPT_TEMPLATE
    assert "requests" not in SCRIPT_TEMPLATE
    assert "PIL" not in SCRIPT_TEMPLATE
    assert "screenshot" not in SCRIPT_TEMPLATE.lower()
    assert "测试脚本动作包含坐标" in SCRIPT_TEMPLATE
    assert "APPIUM_CONFIG_FILE" not in SCRIPT_TEMPLATE
    assert "from pathlib" not in SCRIPT_TEMPLATE
    assert 'os.getenv(RUNTIME_OVERRIDE_ENV)' in SCRIPT_TEMPLATE
    assert "load_runtime_config" not in SCRIPT_TEMPLATE
    assert "dataclass" not in SCRIPT_TEMPLATE
    assert "CAPABILITIES" in SCRIPT_TEMPLATE
    assert "def prepare_ios_wda():" in SCRIPT_TEMPLATE
    assert "driver.press_keycode" in SCRIPT_TEMPLATE
    assert "def android_input_observed" in SCRIPT_TEMPLATE
    assert "def prepare_android_input_retry" in SCRIPT_TEMPLATE
    assert "postcondition_locator=postcondition_locator" in SCRIPT_TEMPLATE
    assert 'ANDROID_AUTOFILL_MARKER = "android:id/autofill_dataset_picker"' in SCRIPT_TEMPLATE
    assert "def dismiss_android_autofill_overlay" in SCRIPT_TEMPLATE
    assert 'target.get_attribute("value")' not in SCRIPT_TEMPLATE
    assert "dismiss_android_autofill_overlay(driver)" in SCRIPT_TEMPLATE
    assert "def click_element" in SCRIPT_TEMPLATE
    assert "def validate_case_contract" in SCRIPT_TEMPLATE
    assert "validate_case_contract()" in SCRIPT_TEMPLATE
    assert "def dismiss_keyboard_if_shown" in SCRIPT_TEMPLATE
    assert "def present_element" in SCRIPT_TEMPLATE
    assert "find_element_with_xpath_compat" in SCRIPT_TEMPLATE
    assert "def ios_input_observed" in SCRIPT_TEMPLATE
    assert "def prepare_ios_input_retry" in SCRIPT_TEMPLATE
    assert 'target.get_attribute("className")' not in SCRIPT_TEMPLATE
    assert 'target.get_attribute("type")' in SCRIPT_TEMPLATE
    assert 'driver.execute_script("mobile: keys", {"keys": [{"key": char}]})' in SCRIPT_TEMPLATE


def test_runtime_defaults_require_success_device_parameters():
    with pytest.raises(ScriptGenerationError, match="Appium 服务地址.*设备 UDID.*应用标识"):
        AppiumScriptService._runtime_defaults({"platform": "ios"})


def test_android_runtime_defaults_split_package_and_activity():
    defaults = AppiumScriptService._runtime_defaults({
        "platform": "android",
        "appium_server_url": "http://127.0.0.1:4723",
        "device_udid": "device-1",
        "bundle_id": "com.example/.MainActivity",
        "install_url": "http://example.invalid/app.apk",
    })

    assert defaults["bundle_id"] == "com.example"
    assert defaults["app_activity"] == ".MainActivity"
    assert defaults["capabilities"]["platformName"] == "Android"
    assert defaults["capabilities"]["appium:automationName"] == "UiAutomator2"
    assert defaults["capabilities"]["appium:udid"] == "device-1"
    assert defaults["capabilities"]["appium:ignoreHiddenApiPolicyError"] is True
    assert defaults["capabilities"]["appium:settings[enforceXPath1]"] is True
    assert defaults["capabilities"]["appium:settings[enableNotificationListener]"] is False
    assert defaults["capabilities"]["appium:settings[enableMultiWindows]"] is True
    assert defaults["capabilities"]["appium:appPackage"] == "com.example"
    assert defaults["capabilities"]["appium:appActivity"] == ".MainActivity"
    assert defaults["capabilities"]["appium:noReset"] is True
    assert defaults["capabilities"]["appium:autoLaunch"] is False
    assert "appium:fullReset" not in defaults["capabilities"]
    assert "appium:app" not in defaults["capabilities"]
    assert defaults["install_url"] == "http://example.invalid/app.apk"
    assert defaults["reinstall_app"] is True


@pytest.mark.parametrize(
    "locator_value",
    [
        # 曾被改写成「容器 + 逐后代原生查询」的复合 XPath
        "//XCUIElementTypeTable["
        ".//XCUIElementTypeStaticText[@name='Country/Region:Saudi Arabia'] and "
        ".//XCUIElementTypeStaticText[@name='Country/Region:China']]",
        # 历来都不满足改写条件的语法
        "//XCUIElementTypeTable[.//XCUIElementTypeStaticText[contains(@name, 'China')]]",
        "//XCUIElementTypeTable[.//XCUIElementTypeStaticText[@label='China']]",
        "//XCUIElementTypeTable[.//XCUIElementTypeStaticText[@name='China'] or .//XCUIElementTypeStaticText[@name='Saudi']]",
        "//XCUIElementTypeTable[1]",
    ],
)
def test_ios_assertion_keeps_original_xpath_without_compound_rewrite(locator_value):
    """iOS 复合断言保持原始 XPath，由 WDA 一次求值。

    改写成「一次 find_elements 容器 + 每个容器逐后代 find_element」后，
    往返数变成 1+N*M，且失败分支要求 WDA 遍历完整子树才能判定不存在，
    实际比单条 XPath 更慢，因此不再做任何复合改写。
    """
    assertion = AppiumScriptService._normalize_assertion(
        {
            "locator": {"strategy": "xpath", "value": locator_value},
            "condition": "visible",
            "description": "展示多个国家区号",
        },
        {"phase": "main", "step_order": 1},
    )

    assert assertion["locator"] == {"strategy": "xpath", "value": locator_value}
    assert "compound_query" not in assertion


def test_generated_android_xpath_engine_error_reapplies_xpath1_and_retries_once():
    case = SimpleNamespace(id=101, title="Android XPath 用例", preconditions="[]", postconditions="[]")
    execution = SimpleNamespace(id=202, test_case=case)
    source = SimpleNamespace(action_trace=compliant_records())
    script = AppiumScriptService.render(
        AppiumScriptService.__new__(AppiumScriptService), execution, source,
        {
            "platform": "android",
            "appium_server_url": "http://127.0.0.1:4723",
            "device_udid": "android-device",
            "bundle_id": "com.example/.MainActivity",
            "install_url": "http://example.invalid/app.apk",
        },
    )
    namespace = {"__name__": "generated_android_case", "__file__": "generated_android_case.py"}
    exec(compile(script, "generated_android_case.py", "exec"), namespace)
    settings = []
    attempts = []
    expected = object()

    class Driver:
        def update_settings(self, value):
            settings.append(value)

        def find_element(self, strategy, value):
            attempts.append((strategy, value))
            if len(attempts) == 1:
                raise namespace["WebDriverException"](
                    "Cannot set AccessibilityNodeInfo's field 'mSealed'; enforceXPath1"
                )
            return expected

    result = namespace["find_element_with_xpath_compat"](Driver(), "xpath", "//node")

    assert result is expected
    assert settings == [{
        "enforceXPath1": True,
        "enableNotificationListener": False,
        "enableMultiWindows": True,
    }]
    assert attempts == [("xpath", "//node"), ("xpath", "//node")]


def test_generated_android_element_recovers_autofill_overlay(monkeypatch):
    namespace = _generated_android_namespace()
    target = Mock()
    target.is_displayed.return_value = True
    target.is_enabled.return_value = True
    state = {"source": (
        '<hierarchy><node package="android" '
        'resource-id="android:id/autofill_dataset_picker" /></hierarchy>'
    )}

    class Driver:
        def __init__(self):
            self.back_calls = 0

        @property
        def page_source(self):
            return state["source"]

        def find_element(self, strategy, value):
            if "autofill_" in state["source"]:
                raise namespace["NoSuchElementException"]()
            return target

        def find_elements(self, strategy, value):
            if (
                strategy == "id"
                and value == "android:id/autofill_dataset_picker"
                and "autofill_" in state["source"]
            ):
                return [object()]
            return []

        def back(self):
            self.back_calls += 1
            state["source"] = (
                '<hierarchy><node package="com.example" '
                'resource-id="com.example:id/otp" /></hierarchy>'
            )

    driver = Driver()
    namespace["_ANDROID_OVERLAY_STATE"] = {"last_check": 0.0, "last_kind": ""}
    monkeypatch.setitem(namespace, "time", SimpleNamespace(
        monotonic=__import__("time").monotonic, sleep=lambda _: None
    ))

    result = namespace["element"](
        driver, {"strategy": "id", "value": "com.example:id/otp"}, 1
    )

    assert result is target
    assert driver.back_calls == 1


def test_generated_android_element_fast_path_has_no_overlay_probe():
    """元素首次命中时，生成脚本不得附加 Autofill 查询或 XML 获取。"""
    namespace = _generated_android_namespace()
    target = Mock()
    target.is_displayed.return_value = True
    target.is_enabled.return_value = True

    class Driver:
        def find_element(self, strategy, value):
            return target

        def find_elements(self, strategy, value):
            raise AssertionError("快速路径不应探测系统浮层")

        @property
        def page_source(self):
            raise AssertionError("快速路径不应读取页面 XML")

    assert namespace["element"](
        Driver(), {"strategy": "id", "value": "com.example:id/otp"}, 1
    ) is target


def test_generated_android_light_probe_does_not_read_page_source():
    """无标准浮层机型的轻量探测只查询一次 resource-id。"""
    namespace = _generated_android_namespace()

    class Driver:
        def __init__(self):
            self.calls = []

        def find_elements(self, strategy, value):
            self.calls.append((strategy, value))
            return []

        @property
        def page_source(self):
            raise AssertionError("轻量探测不应读取页面 XML")

    driver = Driver()
    assert namespace["probe_android_overlay_kind"](
        driver, extended=False
    ) == ""
    assert driver.calls == [("id", "android:id/autofill_dataset_picker")]


def test_generated_android_gms_overlay_uses_runtime_overridden_package():
    namespace = _generated_android_namespace()
    namespace["configure_runtime"]({"bundle_id": "com.external.app"})
    sms_source = (
        '<hierarchy><node package="com.google.android.gms" '
        'text="Waiting for a verification code" /></hierarchy>'
    )
    unrelated_gms_source = (
        '<hierarchy><node package="com.google.android.gms" '
        'text="Choose an account" /></hierarchy>'
    )

    assert namespace["android_app_package"]() == "com.external.app"
    assert namespace["android_overlay_kind"](sms_source) == "短信验证码读取浮层"
    assert namespace["android_overlay_kind"](unrelated_gms_source) == ""


def test_ios_runtime_defaults_contain_required_app_capabilities(monkeypatch):
    monkeypatch.setattr("app.services.appium_script_service.settings.IOS_XCODE_ORG_ID", "TEAM123")
    monkeypatch.setattr("app.services.appium_script_service.settings.IOS_XCODE_SIGNING_ID", "Apple Development")
    defaults = AppiumScriptService._runtime_defaults({
        "platform": "ios",
        "appium_server_url": "http://127.0.0.1:4723",
        "device_udid": "ios-device-1",
        "device_id": 71,
        "device_name": "测试 iPhone",
        "os_version": "18.0",
        "bundle_id": "com.example.ios",
        "install_url": "http://example.invalid/app.ipa",
        "app_precondition_config": {
            "ios": {"steps": ["卸载APP", "安装APP", "处理权限弹窗"]},
        },
    })

    assert defaults["capabilities"] == {
        "platformName": "iOS",
        "appium:automationName": "XCUITest",
        "appium:udid": "ios-device-1",
        "appium:noReset": True,
        "appium:autoLaunch": False,
        "appium:deviceName": "测试 iPhone",
        "appium:platformVersion": "18.0",
        "appium:bundleId": "com.example.ios",
        "appium:usePrebuiltWDA": True,
        "appium:shouldUseSingletonTestManager": True,
        "appium:wdaLocalPort": 8171,
        "appium:derivedDataPath": "/tmp/appium-wda-ios-device-1",
        "appium:wdaLaunchTimeout": 300000,
        "appium:wdaConnectionTimeout": 120000,
        "appium:wdaStartupRetries": 2,
        "appium:wdaStartupRetryInterval": 20000,
        "appium:newCommandTimeout": 600,
        "appium:showXcodeLog": True,
        "appium:xcodeOrgId": "TEAM123",
        "appium:xcodeSigningId": "Apple Development",
    }
    assert defaults["install_url"] == "http://example.invalid/app.ipa"
    assert defaults["reinstall_app"] is True
    assert defaults["launch_arguments"] == []
    assert defaults["handle_permissions"] is True


def test_ios_template_launches_app_with_source_arguments():
    assert 'session.execute_script("mobile: launchApp"' in SCRIPT_TEMPLATE
    assert '"arguments": RUNTIME["launch_arguments"]' in SCRIPT_TEMPLATE
    assert "def prepare_ios_wda():" in SCRIPT_TEMPLATE
    assert "def recover_ios_wda(error):" in SCRIPT_TEMPLATE
    assert "def create_remote_session(for_install=False):" in SCRIPT_TEMPLATE
    assert "urllib.request.build_opener(urllib.request.ProxyHandler({}))" in SCRIPT_TEMPLATE


def test_template_reinstalls_in_blank_session_before_runtime_session():
    assert "def create_options(for_install=False):" in SCRIPT_TEMPLATE
    assert "def reinstall_app(keep_session=False):" in SCRIPT_TEMPLATE
    assert "install_session.is_app_installed" in SCRIPT_TEMPLATE
    assert "install_session.remove_app" in SCRIPT_TEMPLATE
    assert "install_session.install_app" in SCRIPT_TEMPLATE
    assert "install_session.quit()" in SCRIPT_TEMPLATE
    assert 'session = reinstall_app(keep_session=PLATFORM == "ios")' in SCRIPT_TEMPLATE
    assert "if session is None:" in SCRIPT_TEMPLATE
    assert 'if RUNTIME["reinstall_app"]:' in SCRIPT_TEMPLATE
    assert "except Exception:\n        session.quit()\n        raise" in SCRIPT_TEMPLATE
    assert SCRIPT_TEMPLATE.index("reinstall_app(keep_session=PLATFORM") < SCRIPT_TEMPLATE.index(
        "session = create_remote_session()"
    )


def test_generated_ios_wda_probe_reuses_installed_wda(monkeypatch):
    namespace = _generated_ios_namespace()
    calls = []

    def request(path, **kwargs):
        calls.append((path, kwargs))
        if path == "/ios/find-wda":
            return {"bundle_ids": ["com.facebook.WebDriverAgentRunner.xctrunner"]}
        return {"success": True}

    monkeypatch.setitem(namespace, "device_agent_request", request)
    namespace["CAPABILITIES"]["appium:usePreinstalledWDA"] = False
    namespace["CAPABILITIES"]["appium:useNewWDA"] = True

    namespace["prepare_ios_wda"]()

    assert namespace["CAPABILITIES"]["appium:usePrebuiltWDA"] is True
    assert "appium:usePreinstalledWDA" not in namespace["CAPABILITIES"]
    assert "appium:useNewWDA" not in namespace["CAPABILITIES"]
    assert any(path == "/ios/find-wda" for path, _ in calls)


def test_generated_ios_wda_session_recovers_once(monkeypatch):
    namespace = _generated_ios_namespace()
    calls = []
    sleeps = []

    class Session:
        pass

    def remote(*args, **kwargs):
        calls.append(kwargs["options"].to_capabilities())
        if len(calls) == 1:
            raise namespace["WebDriverException"]("Unable to launch WebDriverAgent: socket hang up")
        return Session()

    monkeypatch.setattr(namespace["webdriver"], "Remote", remote)
    monkeypatch.setitem(namespace, "device_agent_request", lambda *args, **kwargs: {"success": True})
    monkeypatch.setattr(namespace["time"], "sleep", sleeps.append)
    namespace["CAPABILITIES"]["appium:usePrebuiltWDA"] = True

    session = namespace["create_remote_session"]()

    assert isinstance(session, Session)
    assert len(calls) == 2
    assert calls[0]["appium:usePrebuiltWDA"] is True
    assert calls[1]["appium:usePrebuiltWDA"] is False
    assert sleeps == [3]


def test_generated_ios_runtime_recomputes_wda_path_for_overridden_device():
    namespace = _generated_ios_namespace()
    original = namespace["DEFAULT_RUNTIME"]["capabilities"]
    original["appium:derivedDataPath"] = "/tmp/appium-wda-old-device"
    original["appium:wdaLocalPort"] = 8171

    runtime = namespace["build_runtime"]({
        "capabilities": {"appium:udid": "new/device"}
    })

    assert runtime["capabilities"]["appium:derivedDataPath"] == (
        "/tmp/appium-wda-new_device"
    )
    assert runtime["capabilities"]["appium:wdaLocalPort"] != 8171


def test_generated_ios_runtime_preserves_explicit_runtime_wda_port():
    namespace = _generated_ios_namespace()

    runtime = namespace["build_runtime"]({
        "capabilities": {
            "appium:udid": "new-device",
            "appium:wdaLocalPort": 8999,
        }
    })

    assert runtime["capabilities"]["appium:wdaLocalPort"] == 8999


def test_generated_android_script_ignores_restricted_hidden_api_policy_write():
    case = SimpleNamespace(
        id=101,
        title="Android 权限受限设备用例",
        preconditions="[]",
        postconditions="[]",
    )
    execution = SimpleNamespace(id=202, test_case=case)
    source = SimpleNamespace(action_trace=compliant_records())

    script = AppiumScriptService.render(
        AppiumScriptService.__new__(AppiumScriptService),
        execution,
        source,
        {
            "platform": "android",
            "appium_server_url": "http://127.0.0.1:4723",
            "device_udid": "restricted-device",
            "bundle_id": "com.example/.MainActivity",
            "install_url": "http://example.invalid/app.apk",
        },
    )

    assert "'appium:ignoreHiddenApiPolicyError': True" in script


def test_template_reports_assertion_and_operation_failures_for_pytest():
    assert "raise AssertionError(" in SCRIPT_TEMPLATE
    assert "断言失败 | 阶段=" in SCRIPT_TEMPLATE
    assert "期望={expected!r} | 实际={actual!r}" in SCRIPT_TEMPLATE
    assert "断言通过 | 阶段=" in SCRIPT_TEMPLATE
    assert "raise RuntimeError(" in SCRIPT_TEMPLATE
    assert "操作失败 | 阶段=" in SCRIPT_TEMPLATE


def test_template_handles_ios_permission_alert_types_explicitly():
    assert "appium:autoAcceptAlerts" not in SCRIPT_TEMPLATE
    assert "def handle_ios_permission_alerts" in SCRIPT_TEMPLATE
    assert '"mobile: alert"' in SCRIPT_TEMPLATE
    assert "始终允许" in SCRIPT_TEMPLATE
    assert "允许访问所有照片" in SCRIPT_TEMPLATE
    assert "ask app not to track" in SCRIPT_TEMPLATE
    assert 'if RUNTIME["handle_permissions"]' in SCRIPT_TEMPLATE


def test_generated_script_contains_embedded_runtime_only():
    case = SimpleNamespace(id=101, title="登录用例", preconditions="[]", postconditions="[]")
    execution = SimpleNamespace(id=202, test_case=case)
    source = SimpleNamespace(action_trace=compliant_records())
    script = AppiumScriptService.render(
        AppiumScriptService.__new__(AppiumScriptService),
        execution,
        source,
        {
            "platform": "android",
            "appium_server_url": "http://127.0.0.1:4723",
            "device_udid": "embedded-device",
            "device_name": "内置设备",
            "os_version": "15",
            "bundle_id": "com.example/.MainActivity",
            "install_url": "http://example.invalid/app.apk",
        },
    )
    tree = ast.parse(script)
    runtime_assignment = next(
        node for node in tree.body
        if isinstance(node, ast.Assign)
        and any(isinstance(target, ast.Name) and target.id == "RUNTIME" for target in node.targets)
    )

    assert isinstance(runtime_assignment.value, ast.Call)
    assert isinstance(runtime_assignment.value.func, ast.Attribute)
    assert runtime_assignment.value.func.attr == "deepcopy"
    assert "http://127.0.0.1:4723" in script
    assert "embedded-device" in script
    assert "com.example" in script
    assert ".MainActivity" in script
    assert 'os.getenv(RUNTIME_OVERRIDE_ENV)' in script


def test_template_supports_partial_external_runtime_overrides():
    assert 'RUNTIME_OVERRIDE_ENV = "APPIUM_RUNTIME_JSON"' in SCRIPT_TEMPLATE
    assert "def parse_runtime_overrides(raw_value):" in SCRIPT_TEMPLATE
    assert "def build_runtime(overrides=None):" in SCRIPT_TEMPLATE
    assert 'runtime["capabilities"].update(capability_overrides)' in SCRIPT_TEMPLATE
    assert 'capabilities.pop("appium:app", None)' in SCRIPT_TEMPLATE
    assert 'capabilities.pop("appium:fullReset", None)' in SCRIPT_TEMPLATE
    assert "def configure_runtime(overrides=None):" in SCRIPT_TEMPLATE
    assert '"--runtime-json"' in SCRIPT_TEMPLATE
    assert "pytest.main([__file__, *pytest_args])" in SCRIPT_TEMPLATE


def test_generated_script_merges_runtime_and_capability_overrides():
    case = SimpleNamespace(id=101, title="登录用例", preconditions="[]", postconditions="[]")
    execution = SimpleNamespace(id=202, test_case=case)
    source = SimpleNamespace(action_trace=compliant_records())
    script = AppiumScriptService.render(
        AppiumScriptService.__new__(AppiumScriptService),
        execution,
        source,
        {
            "platform": "ios",
            "appium_server_url": "http://127.0.0.1:4723",
            "device_udid": "embedded-device",
            "device_name": "内置设备",
            "os_version": "18.0",
            "bundle_id": "com.example.default",
            "install_url": "http://example.invalid/default.ipa",
        },
    )
    namespace = {"__name__": "generated_appium_case", "__file__": "generated_case.py"}
    exec(compile(script, "generated_case.py", "exec"), namespace)

    runtime = namespace["build_runtime"]({
        "server_url": "http://appium.example:4723",
        "bundle_id": "com.example.external",
        "install_url": "http://example.invalid/external.ipa",
        "wait_seconds": 35,
        "capabilities": {
            "appium:udid": "external-device",
            "appium:deviceName": "外部设备",
            "appium:app": "禁止进入正式会话的安装包",
            "appium:fullReset": True,
        },
    })

    assert runtime["server_url"] == "http://appium.example:4723"
    assert runtime["bundle_id"] == "com.example.external"
    assert runtime["install_url"] == "http://example.invalid/external.ipa"
    assert runtime["wait_seconds"] == 35.0
    assert runtime["capabilities"]["appium:udid"] == "external-device"
    assert runtime["capabilities"]["appium:deviceName"] == "外部设备"
    assert runtime["capabilities"]["appium:bundleId"] == "com.example.external"
    assert runtime["capabilities"]["appium:noReset"] is True
    assert runtime["capabilities"]["appium:autoLaunch"] is False
    assert "appium:app" not in runtime["capabilities"]
    assert "appium:fullReset" not in runtime["capabilities"]


def test_generated_android_script_cannot_disable_multi_window_page_source():
    case = SimpleNamespace(id=101, title="下单用例", preconditions="[]", postconditions="[]")
    execution = SimpleNamespace(id=202, test_case=case)
    source = SimpleNamespace(action_trace=compliant_records())
    script = AppiumScriptService.render(
        AppiumScriptService.__new__(AppiumScriptService),
        execution,
        source,
        {
            "platform": "android",
            "appium_server_url": "http://127.0.0.1:4723",
            "device_udid": "android-device",
            "bundle_id": "com.example/.MainActivity",
            "install_url": "http://example.invalid/app.apk",
        },
    )
    namespace = {"__name__": "generated_appium_case", "__file__": "generated_case.py"}
    exec(compile(script, "generated_case.py", "exec"), namespace)

    runtime = namespace["build_runtime"]({
        "capabilities": {"appium:settings[enableMultiWindows]": False},
    })

    assert runtime["capabilities"]["appium:settings[enableMultiWindows]"] is True


def test_generated_script_rejects_invalid_runtime_overrides():
    case = SimpleNamespace(id=101, title="登录用例", preconditions="[]", postconditions="[]")
    execution = SimpleNamespace(id=202, test_case=case)
    source = SimpleNamespace(action_trace=compliant_records())
    script = AppiumScriptService.render(
        AppiumScriptService.__new__(AppiumScriptService),
        execution,
        source,
        {
            "platform": "android",
            "appium_server_url": "http://127.0.0.1:4723",
            "device_udid": "embedded-device",
            "bundle_id": "com.example/.MainActivity",
            "install_url": "http://example.invalid/default.apk",
        },
    )
    namespace = {"__name__": "generated_appium_case", "__file__": "generated_case.py"}
    exec(compile(script, "generated_case.py", "exec"), namespace)

    with pytest.raises(ValueError, match="不支持的字段"):
        namespace["build_runtime"]({"unknown": "value"})
    with pytest.raises(ValueError, match="install_url"):
        namespace["build_runtime"]({"reinstall_app": True, "install_url": ""})
    with pytest.raises(ValueError, match="platformName 必须为 Android"):
        namespace["build_runtime"]({"capabilities": {"platformName": "iOS"}})


def test_popup_close_action_is_optional_in_generated_script():
    records = compliant_records()
    records.insert(0, {
        "phase": "main",
        "step_order": 1,
        "step_action": "点击登录按钮",
        "expected_result": "显示手机号输入框",
        "action": {
            "action": "click",
            "locator": {"strategy": "accessibility_id", "value": "Skip"},
            "is_closing_popup": True,
        },
    })

    steps = AppiumScriptService._build_steps(records)

    assert steps[0]["actions"][0]["optional"] is True


def test_script_generation_rejects_popup_close_as_business_click():
    records = [{
        "phase": "app_precondition",
        "step_order": 3,
        "step_action": "找到Log in按钮点击",
        "action": {
            "action": "click",
            "locator": {"strategy": "id", "value": "permission_deny"},
            "is_closing_popup": True,
        },
    }]

    with pytest.raises(ScriptGenerationError, match="描述要求点击"):
        AppiumScriptService._build_steps(records)


def test_optional_popup_click_failure_does_not_fail_generated_script(monkeypatch):
    namespace = _generated_ios_namespace()
    driver = SimpleNamespace(session_id="ios-session")
    monkeypatch.setitem(
        namespace,
        "click_element",
        lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("弹窗已不存在")),
    )

    namespace["execute"](driver, {
        "action": "click",
        "locator": {"strategy": "accessibility_id", "value": "以后"},
        "optional": True,
    })


def test_generated_script_does_not_hide_keyboard_when_not_shown():
    """无键盘时不得收起，避免留下误导性的“软键盘已收起”日志。

    实机诊断中两处点击超时全程 kbd_shown=False，而旧实现的 iOS 分支不做检测
    就无条件收起并打印该日志，把排查引向了错误方向。
    """
    namespace = _generated_ios_namespace()
    driver = Mock()
    driver.execute_script.return_value = False

    assert namespace["dismiss_keyboard_if_shown"](driver) is False
    driver.hide_keyboard.assert_not_called()
    driver.execute_script.assert_called_once_with("mobile: isKeyboardShown")


def test_build_steps_uses_current_step_assertion_as_click_postcondition():
    steps = AppiumScriptService._build_steps(compliant_records())

    assert steps[0]["actions"][-1]["postcondition_assertion"] == (
        steps[0]["assertion"]
    )
    assert "postcondition_locator" not in steps[0]["actions"][-1]
    assert "postcondition_locator" not in steps[1]["actions"][-1]


def test_build_steps_binds_selected_assertion_and_disables_confirm_retry():
    records = [{
        "phase": "main",
        "step_order": 11,
        "step_action": "点击Confirm按钮",
        "expected_result": "进入Orders列表",
        "action": {
            "action": "click",
            "locator": {"strategy": "id", "value": "btnEnd"},
        },
        "element_assertion": {
            "locator": {"strategy": "id", "value": "orders"},
            "condition": "selected",
            "description": "Orders已选中",
        },
    }]

    steps = AppiumScriptService._build_steps(records)

    action = steps[0]["actions"][0]
    assert action["postcondition_assertion"] == {
        "locator": {"strategy": "id", "value": "orders"},
        "condition": "selected",
        "description": "Orders已选中",
    }
    assert "postcondition_locator" not in action
    assert action["allow_click_retry"] is False


def test_build_steps_regression_4601_uses_current_trade_assertion():
    records = [
        {
            "phase": "main",
            "step_order": 1,
            "step_action": "点击 Trade Tab",
            "expected_result": "显示交易中心",
            "action": {
                "action": "click",
                "locator": {"strategy": "id", "value": "com.example.app:id/tabTrade"},
            },
            "element_assertion": {
                "locator": {"strategy": "id", "value": "com.example.app:id/flTradeCenter"},
                "condition": "visible",
                "description": "交易中心容器可见",
            },
        },
        {
            "phase": "main",
            "step_order": 2,
            "step_action": "点击股票搜索框并输入 AAPL",
            "action": {
                "action": "tap",
                "locator": {"strategy": "id", "value": "com.example.app:id/etInfo"},
            },
        },
        {
            "phase": "main",
            "step_order": 2,
            "step_action": "点击股票搜索框并输入 AAPL",
            "expected_result": "显示搜索结果",
            "action": {
                "action": "input",
                "locator": {"strategy": "id", "value": "com.example.app:id/etInfo"},
                "text": "AAPL",
                "focus_already_established": True,
            },
            "element_assertion": {
                "locator": {"strategy": "id", "value": "com.example.app:id/searchResult"},
                "condition": "visible",
                "description": "搜索结果可见",
            },
        },
    ]

    steps = AppiumScriptService._build_steps(records)

    first_action = steps[0]["actions"][0]
    assert first_action["postcondition_assertion"] == steps[0]["assertion"]
    assert "postcondition_locator" not in first_action


def test_build_steps_regression_4604_treats_quantity_label_as_keyboard_dismissal():
    records = [
        {
            "phase": "main",
            "step_order": 4,
            "step_action": "在委托数量Quantity输入框内输入1",
            "expected_result": "委托数量输入成功",
            "action": {
                "action": "input",
                "locator": {"strategy": "id", "value": "quantity-input"},
                "text": "1",
            },
            "element_assertion": {
                "locator": {"strategy": "id", "value": "quantity-input"},
                "condition": "text_contains",
                "expected_value": "1",
            },
        },
        {
            "phase": "main",
            "step_order": 5,
            "step_action": "点击Quantity文案",
            "expected_result": "回到Trade下单页",
            "action": {
                "action": "click",
                "locator": {"strategy": "id", "value": "tvQtyLabel"},
            },
            "element_assertion": {
                "locator": {"strategy": "id", "value": "tvSideLabel"},
                "condition": "visible",
            },
        },
        {
            "phase": "main",
            "step_order": 6,
            "step_action": "点击底部Unlock按钮",
            "action": {
                "action": "click",
                "locator": {"strategy": "id", "value": "llUnlock"},
            },
        },
    ]

    steps = AppiumScriptService._build_steps(records)
    action = steps[1]["actions"][0]

    assert action["verify_keyboard_hidden"] is True
    assert "postcondition_locator" not in action
    assert "postcondition_assertion" not in action
    assert steps[1]["assertion"]["locator"] == {
        "strategy": "id", "value": "tvSideLabel",
    }


def test_enrich_historical_quantity_step_without_expected_result_hides_keyboard():
    from app.services.appium_script_service import enrich_step_action_postconditions

    steps = [
        {
            "description": "输入委托数量1",
            "actions": [{
                "action": "input",
                "locator": {"strategy": "id", "value": "quantity"},
                "text": "1",
            }],
        },
        {
            "description": "点击Quantity文案",
            "actions": [{
                "action": "click",
                "locator": {"strategy": "id", "value": "quantity-label"},
                "postcondition_locator": {"strategy": "id", "value": "stale"},
            }],
            "assertion": {
                "locator": {"strategy": "id", "value": "unlock"},
                "condition": "visible",
            },
        },
    ]

    enrich_step_action_postconditions(steps)

    action = steps[1]["actions"][0]
    assert action["verify_keyboard_hidden"] is True
    assert "postcondition_locator" not in action
    assert "postcondition_assertion" not in action


def test_enrich_repeated_same_target_gesture_uses_only_step_assertion():
    from app.services.appium_script_service import enrich_step_action_postconditions

    posts = {"strategy": "id", "value": "posts"}
    steps = [{
        "description": "双击Posts",
        "actions": [
            {"action": "tap", "locator": posts},
            {
                "action": "tap", "locator": posts,
                "postcondition_locator": {"strategy": "id", "value": "stale"},
            },
        ],
        "assertion": {
            "locator": {"strategy": "id", "value": "following"},
            "condition": "visible",
        },
    }]

    enrich_step_action_postconditions(steps)

    assert "postcondition_locator" not in steps[0]["actions"][1]
    assert "postcondition_assertion" not in steps[0]["actions"][1]


def test_enrich_repeated_gesture_does_not_invent_transition_to_next_element():
    from app.services.appium_script_service import enrich_step_action_postconditions

    posts = {"strategy": "id", "value": "posts"}
    more = {"strategy": "id", "value": "post-more"}
    steps = [
        {
            "phase": "main",
            "description": "双击Posts",
            "actions": [
                {"action": "tap", "locator": posts},
                {"action": "tap", "locator": posts},
            ],
            "assertion": {
                "locator": {"strategy": "id", "value": "following"},
                "condition": "visible",
            },
        },
        {
            "phase": "main",
            "description": "点击单条数据的更多按钮",
            "actions": [{"action": "click", "locator": more}],
        },
    ]

    enrich_step_action_postconditions(steps)

    assert "postcondition_locator" not in steps[0]["actions"][1]
    assert "postcondition_assertion" not in steps[0]["actions"][1]


def test_enrich_prefers_current_assertion_over_next_step_locator():
    from app.services.appium_script_service import enrich_step_action_postconditions

    assertion = {
        "locator": {"strategy": "id", "value": "shortcuts"},
        "condition": "visible",
    }
    steps = [
        {
            "description": "点击底部交易按钮",
            "actions": [{
                "action": "click",
                "locator": {"strategy": "id", "value": "trade"},
            }],
            "assertion": assertion,
        },
        {
            "description": "点击搜索框",
            "actions": [{
                "action": "tap",
                "locator": {"strategy": "id", "value": "search"},
            }],
        },
    ]

    enrich_step_action_postconditions(steps)

    action = steps[0]["actions"][0]
    assert action["postcondition_assertion"] == assertion
    assert "postcondition_locator" not in action


def test_enrich_uses_next_required_element_across_phase_boundary():
    """前置登录完成后的首页元素必须成为 OTP 输入的转场证据。"""
    from app.services.appium_script_service import enrich_step_action_postconditions

    otp = {"strategy": "xpath", "value": "//otp"}
    home_action = {"strategy": "id", "value": "trade"}
    steps = [
        {
            "phase": "case_precondition",
            "description": "输入验证码",
            "actions": [{
                "action": "input",
                "locator": otp,
                "text": "111111",
            }],
        },
        {
            "phase": "main",
            "description": "点击首页交易入口",
            "actions": [{
                "action": "click",
                "locator": home_action,
            }],
        },
    ]

    enrich_step_action_postconditions(steps)

    assert steps[0]["actions"][0]["postcondition_locator"] == home_action


def test_generated_same_page_keyboard_dismissal_fails_when_keyboard_remains(
    monkeypatch,
):
    namespace = _generated_android_namespace()
    monkeypatch.setitem(namespace, "click_element", lambda *args, **kwargs: False)
    monkeypatch.setitem(namespace, "keyboard_is_shown", lambda driver: True)

    with pytest.raises(RuntimeError, match="软键盘仍然显示"):
        namespace["execute"](SimpleNamespace(), {
            "action": "click",
            "locator": {"strategy": "id", "value": "tvQtyLabel"},
            "verify_keyboard_hidden": True,
        })


def test_build_steps_skips_optional_popup_when_choosing_next_transition():
    records = compliant_records()
    records[1:2] = [
        {
            "phase": "main", "step_order": 2, "step_action": "输入手机号",
            "action": {
                "action": "click",
                "locator": {"strategy": "id", "value": "android:id/button1"},
                "is_closing_popup": True,
            },
        },
        {
            "phase": "main", "step_order": 2, "step_action": "输入手机号",
            "expected_result": "手机号输入成功",
            "action": {
                "action": "input",
                "locator": {"strategy": "id", "value": "com.example:id/phone"},
                "text": "13800138000",
            },
            "element_assertion": {
                "locator": {"strategy": "id", "value": "com.example:id/phone"},
                "condition": "value_non_empty",
            },
        },
    ]

    steps = AppiumScriptService._build_steps(records)

    assert steps[0]["actions"][-1]["postcondition_assertion"] == (
        steps[0]["assertion"]
    )


def test_build_steps_recomputes_and_removes_stale_transition_evidence():
    steps = AppiumScriptService._build_steps(compliant_records())
    action = steps[0]["actions"][-1]
    action["postcondition_assertion"] = {
        "locator": {"strategy": "id", "value": "stale"},
        "condition": "selected",
    }
    action["postcondition_locator"] = {"strategy": "id", "value": "stale"}

    from app.services.appium_script_service import enrich_step_action_postconditions

    enrich_step_action_postconditions(steps)

    assert action["postcondition_assertion"] == steps[0]["assertion"]
    assert "postcondition_locator" not in action


def test_build_steps_binds_each_navigation_in_multi_action_step():
    records = [
        {
            "phase": "main",
            "step_order": 1,
            "step_action": "打开菜单、进入搜索并输入 AAPL",
            "action": {
                "action": "click",
                "locator": {"strategy": "id", "value": "menu"},
            },
        },
        {
            "phase": "main",
            "step_order": 1,
            "step_action": "打开菜单、进入搜索并输入 AAPL",
            "action": {
                "action": "click",
                "locator": {"strategy": "id", "value": "search-entry"},
            },
        },
        {
            "phase": "main",
            "step_order": 1,
            "step_action": "打开菜单、进入搜索并输入 AAPL",
            "expected_result": "显示 Apple 搜索结果",
            "action": {
                "action": "input",
                "locator": {"strategy": "id", "value": "search-field"},
                "text": "AAPL",
            },
            "element_assertion": {
                "locator": {"strategy": "id", "value": "apple-result"},
                "condition": "visible",
                "description": "Apple 搜索结果可见",
            },
        },
    ]

    actions = AppiumScriptService._build_steps(records)[0]["actions"]

    assert actions[0]["postcondition_locator"] == {
        "strategy": "id", "value": "search-entry",
    }
    assert actions[1]["postcondition_locator"] == {
        "strategy": "id", "value": "search-field",
    }
    assert actions[2]["postcondition_assertion"] == {
        "locator": {"strategy": "id", "value": "apple-result"},
        "condition": "visible",
        "description": "Apple 搜索结果可见",
    }
    assert all(
        not ("postcondition_locator" in action and "postcondition_assertion" in action)
        for action in actions
    )


def test_build_steps_uses_current_trade_assertion_over_next_element():
    records = [
        {
            "phase": "main",
            "step_order": 1,
            "step_action": "点击Trade按钮",
            "expected_result": "调起半弹窗",
            "action": {
                "action": "click",
                "locator": {"strategy": "accessibility_id", "value": "Trade"},
            },
            "element_assertion": {
                "locator": {
                    "strategy": "accessibility_id",
                    "value": "HSARTradeCenter.TradeCenterVC:Shortcuts",
                },
                "condition": "visible",
                "description": "Trade半弹窗可见",
            },
        },
        {
            "phase": "main",
            "step_order": 2,
            "step_action": "在股票搜索框输入AAPL",
            "expected_result": "显示搜索结果",
            "action": {
                "action": "input",
                "locator": {"strategy": "accessibility_id", "value": "search-field"},
                "text": "AAPL",
            },
            "element_assertion": {
                "locator": {"strategy": "accessibility_id", "value": "Apple"},
                "condition": "visible",
                "description": "Apple搜索结果可见",
            },
        },
    ]

    steps = AppiumScriptService._build_steps(records)

    assert steps[0]["actions"][-1]["postcondition_assertion"] == (
        steps[0]["assertion"]
    )
    assert "postcondition_locator" not in steps[0]["actions"][-1]
    assert steps[1]["actions"][-1]["postcondition_assertion"] == {
        "locator": {"strategy": "accessibility_id", "value": "Apple"},
        "condition": "visible",
        "description": "Apple搜索结果可见",
    }
    assert "postcondition_locator" not in steps[1]["actions"][-1]


def test_build_steps_uses_main_element_for_precondition_otp_transition():
    records = [
        {
            "phase": "case_precondition",
            "ref_case_id": 8,
            "step_order": 5,
            "step_action": "验证码输入111111",
            "expected_result": "登录成功进入主页",
            "action": {
                "action": "input",
                "locator": {"strategy": "xpath", "value": "//XCUIElementTypeCollectionView"},
                "text": "111111",
            },
        },
        *compliant_records(),
    ]

    steps = AppiumScriptService._build_steps(records)

    assert steps[0]["actions"][-1]["postcondition_locator"] == {
        "strategy": "id",
        "value": "com.example:id/login",
    }


def test_build_steps_keeps_adjacent_tap_and_input_on_standard_execution_path():
    records = [
        {
            "phase": "main", "step_order": 1,
            "step_action": "输入验证码111111",
            "action": {
                "action": "tap",
                "locator": {"strategy": "xpath", "value": "//otp"},
                "require_unique_target": True,
            },
        },
        {
            "phase": "main", "step_order": 1,
            "step_action": "输入验证码111111",
            "action": {
                "action": "input",
                "locator": {"strategy": "xpath", "value": "//otp"},
                "text": "111111",
                "focus_already_established": True,
            },
        },
    ]

    steps = AppiumScriptService._build_steps(records)

    assert "establish_input_focus" not in steps[0]["actions"][0]
    assert "postcondition_locator" not in steps[0]["actions"][0]


def test_generated_ios_tap_ignores_legacy_focus_transaction_marker(monkeypatch):
    namespace = _generated_ios_namespace()
    clicked = Mock(return_value=False)
    driver = SimpleNamespace(session_id="ios-session")
    locator = {"strategy": "xpath", "value": "//otp"}
    monkeypatch.setitem(namespace, "click_element", clicked)

    namespace["execute"](driver, {
        "action": "tap",
        "locator": locator,
        "establish_input_focus": True,
        "require_unique_target": True,
    })

    clicked.assert_called_once_with(
        driver, locator,
        namespace["WAIT_SECONDS"],
        postcondition_locator=None,
        postcondition_assertion=None,
        allow_retry=True,
        require_unique=True,
    )


def test_generated_ios_input_xpath_semantic_fallback_requires_unique_visible_target():
    namespace = _generated_ios_namespace()
    target = Mock()
    target.is_displayed.return_value = True

    class Driver:
        def find_elements(self, strategy, value):
            if strategy == "xpath":
                return []
            assert strategy == "-ios predicate string"
            assert "XCUIElementTypeTextField" in value
            assert "Symbol or company name" in value
            return [target]

    found = namespace["unique_element"](
        Driver(),
        {
            "strategy": "xpath",
            "value": (
                "//XCUIElementTypeTextField"
                "[@name='OldController:Symbol or company name']"
            ),
        },
        0.1,
    )

    assert found is target


def test_generated_ios_button_semantic_fallback_prefers_exact_unprefixed_name():
    namespace = _generated_ios_namespace()
    post_menu = Mock()
    post_menu.is_displayed.return_value = True
    calls = []

    class Driver:
        def find_elements(self, strategy, value):
            calls.append((strategy, value))
            if strategy == "xpath":
                return []
            if 'name == "icon_nav_more"' in value:
                return [post_menu]
            raise AssertionError("精确语义名命中后不应扩大到前缀后缀")

    found = namespace["unique_element"](
        Driver(),
        {
            "strategy": "xpath",
            "value": (
                "//XCUIElementTypeButton"
                "[@name='HSARPersonalHome.PostListVC:icon_nav_more']"
            ),
        },
        0.1,
    )

    assert found is post_menu
    assert len(calls) == 2


def test_generated_ios_click_recovery_reuses_first_unique_element(
    monkeypatch,
):
    namespace = _generated_ios_namespace()
    source = Mock()
    source.get_attribute.return_value = "XCUIElementTypeButton"
    unique_calls = []
    transition_results = iter((False, True))
    pointer_targets = []

    def unique(*args, **kwargs):
        unique_calls.append((args, kwargs))
        if len(unique_calls) > 1:
            raise AssertionError("iOS 恢复不应在转场期间二次定位源元素")
        return source

    monkeypatch.setitem(namespace, "unique_element", unique)
    monkeypatch.setitem(namespace, "locator_is_visible", lambda *args: False)
    monkeypatch.setitem(
        namespace, "wait_for_transition_target",
        lambda *args, **kwargs: next(transition_results),
    )
    monkeypatch.setitem(
        namespace, "click_ios_element_with_w3c_pointer",
        lambda driver, target: pointer_targets.append(target) or True,
    )

    result = namespace["click_element"](
        SimpleNamespace(),
        {"strategy": "xpath", "value": "//XCUIElementTypeButton"},
        20,
        postcondition_locator={"strategy": "id", "value": "next"},
        require_unique=True,
    )

    assert result is True
    assert len(unique_calls) == 1
    assert pointer_targets == [source]


def test_generated_ios_input_xpath_semantic_fallback_rejects_ambiguity():
    namespace = _generated_ios_namespace()
    candidates = [Mock(), Mock()]
    for candidate in candidates:
        candidate.is_displayed.return_value = True

    class Driver:
        def find_elements(self, strategy, value):
            return [] if strategy == "xpath" else candidates

    with pytest.raises(namespace["AmbiguousElementError"], match="命中 2 个"):
        namespace["unique_element"](
            Driver(),
            {
                "strategy": "xpath",
                "value": "//XCUIElementTypeTextField[@name='Old:Please enter']",
            },
            0.1,
        )


def test_build_steps_selection_with_weak_assertion_is_not_retried():
    records = [{
        "phase": "main", "step_order": 1,
        "step_action": "点击并选中3 Months",
        "expected_result": "选中3 Months",
        "action": {
            "action": "click",
            "locator": {"strategy": "xpath", "value": "//cell"},
        },
        "element_assertion": {
            "locator": {"strategy": "xpath", "value": "//label"},
            "condition": "visible",
            "description": "选项文字可见",
        },
    }]

    step = AppiumScriptService._build_steps(records)[0]

    assert step["actions"][0]["allow_click_retry"] is False
    assert "postcondition_assertion" not in step["actions"][0]
    assert step["assertion"]["condition"] == "visible"


def test_enrich_legacy_selection_uses_assertion_description_without_expected_result():
    from app.services.appium_script_service import enrich_step_action_postconditions

    steps = [{
        "phase": "main", "step_order": 16,
        "description": "点击3 Months",
        "actions": [{
            "action": "click",
            "locator": {"strategy": "xpath", "value": "//cell"},
            "postcondition_assertion": {
                "locator": {"strategy": "xpath", "value": "//label"},
                "condition": "visible",
            },
        }],
        "assertion": {
            "locator": {"strategy": "xpath", "value": "//label"},
            "condition": "visible",
            "description": "该选项为绿色高亮选中状态",
        },
    }]

    enrich_step_action_postconditions(steps)

    assert steps[0]["actions"][0]["allow_click_retry"] is False
    assert "postcondition_assertion" not in steps[0]["actions"][0]
    assert "postcondition_locator" not in steps[0]["actions"][0]


def test_generated_input_waits_for_postcondition_and_fails_at_input_step(monkeypatch):
    namespace = _generated_ios_namespace()
    monkeypatch.setitem(namespace, "send_keys_to_focused", lambda *args, **kwargs: None)
    monkeypatch.setitem(namespace, "wait_for_transition_target", lambda *args, **kwargs: False)

    with pytest.raises(RuntimeError, match="输入命令已完成，但期望页面状态未出现"):
        namespace["execute"](SimpleNamespace(), {
            "action": "input",
            "locator": {"strategy": "xpath", "value": "//XCUIElementTypeCollectionView"},
            "text": "111111",
            "focus_already_established": True,
            "postcondition_locator": {
                "strategy": "accessibility_id",
                "value": "Watchlist",
            },
        })


def test_generated_input_returns_verified_transition_when_postcondition_appears(monkeypatch):
    namespace = _generated_ios_namespace()
    monkeypatch.setitem(namespace, "send_keys_to_focused", lambda *args, **kwargs: None)
    monkeypatch.setitem(namespace, "wait_for_transition_target", lambda *args, **kwargs: True)

    assert namespace["execute"](SimpleNamespace(session_id="ios-session"), {
        "action": "input",
        "locator": {"strategy": "xpath", "value": "//XCUIElementTypeCollectionView"},
        "text": "111111",
        "focus_already_established": True,
        "postcondition_locator": {
            "strategy": "accessibility_id",
            "value": "Watchlist",
        },
    }) is True


def test_android_restart_accepts_terminate_timeout_when_device_is_already_stopped(monkeypatch):
    namespace = _generated_android_namespace()
    monkeypatch.setitem(namespace, "time", SimpleNamespace(
        monotonic=iter([0.0, 0.1, 0.2, 0.3]).__next__,
        sleep=lambda _seconds: None,
    ))
    calls = []

    class Driver:
        def execute_script(self, command, payload):
            calls.append((command, payload))
            if command == "mobile: terminateApp":
                raise namespace["WebDriverException"](
                    "应用仍在运行 after 500ms timeout"
                )

        def query_app_state(self, _bundle_id):
            return 1

        def activate_app(self, bundle_id):
            calls.append(("activate_app", bundle_id))

    monkeypatch.setitem(namespace, "wait_for_app_state", lambda *args: (True, 1))
    namespace["restart_app_safely"](Driver())

    assert calls[0] == (
        "mobile: terminateApp",
        {"appId": "com.example", "timeout": 5000},
    )
    assert ("activate_app", "com.example") in calls
    assert all(command != "mobile: shell" for command, _ in calls)


def test_android_restart_accepts_background_state_when_package_process_remains(monkeypatch):
    namespace = _generated_android_namespace()
    monkeypatch.setitem(namespace, "time", SimpleNamespace(sleep=lambda _seconds: None))
    calls = []
    waits = iter([(True, 3), (True, 4)])
    monkeypatch.setitem(namespace, "wait_for_app_state", lambda *args: next(waits))

    class Driver:
        def execute_script(self, command, payload):
            calls.append((command, payload))
            if command == "mobile: terminateApp":
                raise namespace["WebDriverException"]("终止超时")

        def query_app_state(self, _bundle_id):
            return 4

        def activate_app(self, bundle_id):
            calls.append(("activate_app", bundle_id))

    namespace["restart_app_safely"](Driver())

    assert ("activate_app", "com.example") in calls
    assert all(command != "mobile: shell" for command, _ in calls)


def test_android_restart_fails_if_app_remains_in_foreground_without_adb_shell(monkeypatch):
    namespace = _generated_android_namespace()
    monkeypatch.setitem(namespace, "time", SimpleNamespace(sleep=lambda _seconds: None))
    calls = []
    waits = iter([(False, 4), (False, 4)])
    monkeypatch.setitem(namespace, "wait_for_app_state", lambda *args: next(waits))

    class Driver:
        def execute_script(self, command, payload):
            calls.append((command, payload))
            raise namespace["WebDriverException"]("终止超时")

        def activate_app(self, bundle_id):
            calls.append(("activate_app", bundle_id))

    with pytest.raises(RuntimeError, match="未能离开前台，当前状态=4"):
        namespace["restart_app_safely"](Driver())

    assert all(command != "mobile: shell" for command, _ in calls)
    assert ("activate_app", "com.example") not in calls


def _generated_ios_namespace():
    case = SimpleNamespace(id=101, title="iOS 输入用例", preconditions="[]", postconditions="[]")
    execution = SimpleNamespace(id=202, test_case=case)
    source = SimpleNamespace(action_trace=compliant_records())
    script = AppiumScriptService.render(
        AppiumScriptService.__new__(AppiumScriptService), execution, source,
        {
            "platform": "ios",
            "appium_server_url": "http://127.0.0.1:4723",
            "device_udid": "ios-device",
            "bundle_id": "com.example.ios",
            "install_url": "http://example.invalid/app.ipa",
        },
    )
    namespace = {"__name__": "generated_ios_case", "__file__": "generated_ios_case.py"}
    exec(compile(script, "generated_ios_case.py", "exec"), namespace)
    return namespace


def _generated_android_namespace():
    case = SimpleNamespace(
        id=101, title="Android 输入用例", preconditions="[]", postconditions="[]"
    )
    execution = SimpleNamespace(id=202, test_case=case)
    source = SimpleNamespace(action_trace=compliant_records())
    script = AppiumScriptService.render(
        AppiumScriptService.__new__(AppiumScriptService), execution, source,
        {
            "platform": "android",
            "appium_server_url": "http://127.0.0.1:4723",
            "device_udid": "android-device",
            "bundle_id": "com.example/.MainActivity",
            "install_url": "http://example.invalid/app.apk",
        },
    )
    namespace = {
        "__name__": "generated_android_case",
        "__file__": "generated_android_case.py",
    }
    exec(compile(script, "generated_android_case.py", "exec"), namespace)
    return namespace


@pytest.mark.parametrize(
    ("action", "message"),
    [
        (
            {
                "action": "click",
                "locator": {"strategy": "id", "value": "login"},
                "x": 100,
                "y": 200,
            },
            "动作包含坐标",
        ),
        (
            {
                "action": "input",
                "locator": {"strategy": "id", "value": "phone"},
                "text": "",
            },
            "输入动作缺少非空 text",
        ),
        (
            {
                "action": "swipe",
                "locator": {"strategy": "id", "value": "list"},
            },
            "滑动动作方向无效",
        ),
        (
            {
                "action": "click",
                "locator": {"strategy": "id", "value": "login"},
                "postcondition_locator": {"strategy": "id", "value": "home"},
                "postcondition_assertion": {
                    "locator": {"strategy": "id", "value": "home"},
                    "condition": "selected",
                },
            },
            "转场证据冲突",
        ),
        (
            {
                "action": "click",
                "locator": {"strategy": "id", "value": "login"},
                "postcondition_assertion": {
                    "locator": {"strategy": "id", "value": "welcome"},
                    "condition": "attribute_equals",
                    "attribute": "selected",
                },
            },
            "转场 postcondition_assertion.*缺少 expected_value",
        ),
    ],
)
def test_generated_template_rejects_invalid_case_before_driver_creation(
    monkeypatch, action, message,
):
    namespace = _generated_android_namespace()
    target_step = namespace["CASE"]["steps"][0]
    target_step["description"] = "执行契约校验动作"
    target_step["actions"] = [action]
    created = []
    monkeypatch.setitem(
        namespace, "create_driver", lambda: created.append(True) or object()
    )

    fixture_generator = namespace["driver"].__wrapped__()
    with pytest.raises(RuntimeError, match=message):
        next(fixture_generator)

    assert created == []


def test_generated_click_uses_source_change_when_weak_transition_already_visible(
    monkeypatch,
):
    namespace = _generated_android_namespace()
    source = Mock()
    target_locator = {"strategy": "id", "value": "search"}
    monkeypatch.setitem(namespace, "locator_is_visible", lambda *args: True)
    monkeypatch.setitem(namespace, "element", lambda *args, **kwargs: source)
    monkeypatch.setitem(
        namespace, "wait_for_clicked_source_change", lambda *args: True
    )

    result = namespace["click_element"](
        SimpleNamespace(),
        {"strategy": "id", "value": "trade"},
        20,
        postcondition_locator=target_locator,
    )

    assert result is True
    source.click.assert_called_once_with()


def test_generated_click_rejects_preexisting_weak_transition_without_source_change(
    monkeypatch,
):
    namespace = _generated_android_namespace()
    source = Mock()
    target_locator = {"strategy": "id", "value": "search"}
    monkeypatch.setitem(namespace, "locator_is_visible", lambda *args: True)
    monkeypatch.setitem(namespace, "element", lambda *args, **kwargs: source)
    monkeypatch.setitem(
        namespace, "wait_for_clicked_source_change", lambda *args: False
    )

    with pytest.raises(RuntimeError, match="源元素仍可见"):
        namespace["click_element"](
            SimpleNamespace(),
            {"strategy": "id", "value": "trade"},
            20,
            postcondition_locator=target_locator,
        )

    source.click.assert_called_once_with()


def test_generated_ios_input_focus_does_not_require_source_disappearance(
    monkeypatch,
):
    namespace = _generated_ios_namespace()
    source = Mock()
    source.id = "field-element"
    source.get_attribute.side_effect = lambda name: (
        "XCUIElementTypeTextField" if name == "type" else "true"
    )
    expected = Mock()
    expected.id = "field-element"
    monkeypatch.setitem(namespace, "locator_is_visible", lambda *args: True)
    monkeypatch.setitem(namespace, "element", lambda *args, **kwargs: source)
    monkeypatch.setitem(namespace, "present_element", lambda *args: expected)
    monkeypatch.setitem(
        namespace, "wait_for_clicked_source_change",
        Mock(side_effect=AssertionError("聚焦动作不应等待源元素消失")),
    )
    monkeypatch.setitem(
        namespace, "wait_for_ios_input_focus", lambda *args: True
    )

    result = namespace["click_element"](
        SimpleNamespace(),
        {"strategy": "accessibility_id", "value": "phone"},
        20,
        postcondition_locator={
            "strategy": "xpath",
            "value": "//XCUIElementTypeTextField[@name='phone']",
        },
    )

    assert result is True
    source.click.assert_called_once_with()


def test_generated_ios_input_focus_retry_still_checks_focus(monkeypatch):
    namespace = _generated_ios_namespace()
    source = Mock()
    source.id = "field-element"
    source.get_attribute.side_effect = lambda name: (
        "XCUIElementTypeTextField" if name == "type" else "false"
    )
    source.click.side_effect = namespace["StaleElementReferenceException"]()
    expected = Mock()
    expected.id = "field-element"
    refreshed = Mock()
    monkeypatch.setitem(namespace, "locator_is_visible", lambda *args: True)
    monkeypatch.setitem(namespace, "element", lambda *args, **kwargs: source)
    monkeypatch.setitem(namespace, "present_element", lambda *args: expected)
    monkeypatch.setitem(
        namespace, "wait_for_clicked_source_change",
        Mock(side_effect=AssertionError("聚焦重试不应等待源元素消失")),
    )
    monkeypatch.setitem(
        namespace, "wait_for_ios_input_focus", lambda *args: True
    )

    class ImmediateWait:
        def __init__(self, driver, timeout):
            pass

        def until(self, predicate):
            return refreshed

    monkeypatch.setitem(namespace, "WebDriverWait", ImmediateWait)

    result = namespace["click_element"](
        SimpleNamespace(),
        {"strategy": "accessibility_id", "value": "phone"},
        20,
        postcondition_locator={
            "strategy": "xpath",
            "value": "//XCUIElementTypeTextField[@name='phone']",
        },
    )

    assert result is True
    refreshed.click.assert_called_once_with()


def test_generated_click_treats_preexisting_strong_state_as_idempotent(monkeypatch):
    namespace = _generated_android_namespace()
    source = Mock()
    monkeypatch.setitem(
        namespace, "assertion_condition_matches", lambda *args, **kwargs: True
    )
    monkeypatch.setitem(namespace, "element", lambda *args, **kwargs: source)

    result = namespace["click_element"](
        SimpleNamespace(),
        {"strategy": "id", "value": "orders"},
        20,
        postcondition_assertion={
            "locator": {"strategy": "id", "value": "orders"},
            "condition": "selected",
        },
    )

    assert result is True
    source.click.assert_not_called()


def test_generated_click_does_not_skip_preexisting_strong_state_on_other_control(
    monkeypatch,
):
    namespace = _generated_android_namespace()
    source = Mock()
    monkeypatch.setitem(
        namespace, "assertion_condition_matches", lambda *args, **kwargs: True
    )
    monkeypatch.setitem(namespace, "element", lambda *args, **kwargs: source)
    monkeypatch.setitem(
        namespace, "wait_for_clicked_source_change", lambda *args: True
    )

    result = namespace["click_element"](
        SimpleNamespace(),
        {"strategy": "id", "value": "country-row"},
        20,
        postcondition_assertion={
            "locator": {"strategy": "id", "value": "country-code"},
            "condition": "text_contains",
            "expected_value": "86",
        },
    )

    assert result is True
    source.click.assert_called_once_with()


def test_ios_single_image_click_is_normalized_to_interactive_owner(monkeypatch):
    namespace = _generated_ios_namespace()
    image = Mock()
    owner = Mock()
    image.is_displayed.return_value = True
    owner.is_displayed.return_value = True
    driver = Mock()
    driver.find_elements.return_value = [image]
    monkeypatch.setitem(
        namespace, "resolve_ios_click_owner",
        lambda current, locator, candidate: owner,
    )

    target = namespace["unique_element"](
        driver,
        {"strategy": "accessibility_id", "value": "more"},
        1,
        normalize_ios_click=True,
    )

    assert target is owner


def test_ios_display_leaf_uses_anonymous_button_owner():
    namespace = _generated_ios_namespace()
    owner = Mock()
    owner.rect = {"x": 20, "y": 700, "width": 60, "height": 50}
    owner.is_displayed.return_value = True
    owner.is_enabled.return_value = True
    source = Mock()
    source.get_attribute.return_value = "XCUIElementTypeStaticText"
    source.find_elements.return_value = [owner]
    driver = Mock()
    driver.get_window_size.return_value = {"width": 390, "height": 844}
    driver.find_elements.return_value = []

    resolved = namespace["resolve_ios_click_owner"](
        driver, {"strategy": "accessibility_id", "value": "Trade"}, source
    )

    assert resolved is owner
    owner_xpath = source.find_elements.call_args.args[1]
    assert "self::XCUIElementTypeButton or self::XCUIElementTypeCell" in owner_xpath
    assert "XCUIElementTypeOther and (@name or @label)" in owner_xpath


def test_ios_custom_input_clicks_target_without_hiding_existing_keyboard(
    monkeypatch,
):
    namespace = _generated_ios_namespace()
    target = Mock()
    driver = Mock()
    monkeypatch.setitem(
        namespace, "wait_ios_keyboard_ready", lambda *args, **kwargs: True
    )

    locator = {"strategy": "xpath", "value": "//OTP"}
    namespace["establish_ios_custom_input_focus"](driver, target, locator)

    driver.hide_keyboard.assert_not_called()
    target.click.assert_called_once_with()


def test_generated_execute_click_requires_unique_element_by_default(monkeypatch):
    namespace = _generated_android_namespace()
    received = []
    monkeypatch.setitem(
        namespace,
        "click_element",
        lambda *args, **kwargs: received.append(kwargs) or False,
    )

    namespace["execute"](
        SimpleNamespace(session_id="session"),
        {
            "action": "click",
            "locator": {"strategy": "id", "value": "login"},
        },
    )

    assert received[0]["require_unique"] is True


def test_generated_scroll_verifies_postcondition_locator(monkeypatch):
    namespace = _generated_android_namespace()
    container = SimpleNamespace(id="list-id")
    waits = []
    driver = Mock()
    monkeypatch.setitem(
        namespace, "unique_element", lambda *args, **kwargs: container
    )
    monkeypatch.setitem(namespace, "locator_is_visible", lambda *args: False)
    monkeypatch.setitem(
        namespace,
        "wait_for_transition_target",
        lambda driver, locator, seconds: waits.append((locator, seconds)) or True,
    )
    target = {"strategy": "id", "value": "result"}

    result = namespace["scroll_element_until_postcondition"](
        driver,
        {"strategy": "id", "value": "list"},
        "up",
        None,
        target,
        20,
    )

    assert result is True
    assert waits[0][0] == target
    driver.execute_script.assert_called_once_with(
        "mobile: scrollGesture",
        {"elementId": "list-id", "direction": "up", "percent": 0.4},
    )


@pytest.mark.parametrize("transitioned", [True, False])
def test_generated_long_press_verifies_transition(monkeypatch, transitioned):
    namespace = _generated_android_namespace()
    target = SimpleNamespace(id="row-id")
    driver = Mock(session_id="session")
    monkeypatch.setitem(namespace, "unique_element", lambda *args, **kwargs: target)
    monkeypatch.setitem(
        namespace, "wait_for_transition_target", lambda *args: transitioned
    )
    action = {
        "action": "long_press",
        "locator": {"strategy": "id", "value": "row"},
        "postcondition_locator": {"strategy": "id", "value": "menu"},
    }

    if transitioned:
        assert namespace["execute"](driver, action) is True
    else:
        with pytest.raises(RuntimeError, match="长按命令已完成，但期望页面状态未出现"):
            namespace["execute"](driver, action)

    driver.execute_script.assert_called_once_with(
        "mobile: longClickGesture",
        {"elementId": "row-id", "duration": 1000},
    )


def test_android_click_recovers_once_when_keyboard_consumes_transition(monkeypatch):
    namespace = _generated_android_namespace()
    source = Mock()
    transition_results = iter((False, True))
    source_locator = {"strategy": "id", "value": "login"}
    target_locator = {"strategy": "id", "value": "otp"}

    monkeypatch.setitem(
        namespace, "locator_is_visible",
        lambda driver, locator: locator == source_locator,
    )
    monkeypatch.setitem(namespace, "keyboard_is_shown", lambda driver: True)
    monkeypatch.setitem(namespace, "dismiss_keyboard_if_shown", lambda driver: True)
    monkeypatch.setitem(namespace, "element", lambda *args, **kwargs: source)
    monkeypatch.setitem(
        namespace, "wait_for_transition_target",
        lambda *args, **kwargs: next(transition_results),
    )

    namespace["click_element"](
        SimpleNamespace(), source_locator, 20, postcondition_locator=target_locator
    )

    assert source.click.call_count == 2


def test_android_click_closes_standard_overlay_before_locating_target(monkeypatch):
    namespace = _generated_android_namespace()
    calls = []
    source = Mock()
    source_locator = {"strategy": "id", "value": "confirm"}

    monkeypatch.setitem(namespace, "keyboard_is_shown", lambda driver: False)
    monkeypatch.setitem(
        namespace, "recover_android_system_overlay",
        lambda *args, **kwargs: calls.append(("recover", kwargs)) or True,
    )
    monkeypatch.setitem(
        namespace, "element",
        lambda *args, **kwargs: calls.append(("element", {})) or source,
    )

    namespace["click_element"](SimpleNamespace(), source_locator, 20)

    assert calls == [("recover", {"force": True, "extended": False}), ("element", {})]
    source.click.assert_called_once_with()


def test_non_repeatable_click_does_not_retry_after_click_error(monkeypatch):
    namespace = _generated_android_namespace()
    source = Mock()
    source.click.side_effect = namespace["WebDriverException"]("点击失败")
    source_locator = {"strategy": "id", "value": "confirm"}
    retry_calls = []

    monkeypatch.setitem(namespace, "keyboard_is_shown", lambda driver: False)
    monkeypatch.setitem(namespace, "recover_android_system_overlay", lambda *args, **kwargs: False)
    monkeypatch.setitem(namespace, "element", lambda *args, **kwargs: source)
    monkeypatch.setitem(
        namespace, "dismiss_keyboard_if_shown",
        lambda *args: retry_calls.append("dismiss"),
    )

    with pytest.raises(RuntimeError, match="为避免重复提交已停止"):
        namespace["click_element"](
            SimpleNamespace(), source_locator, 20, allow_retry=False
        )

    source.click.assert_called_once_with()
    assert retry_calls == []


def test_ios_image_click_recovers_with_parent_when_transition_is_missing(monkeypatch):
    namespace = _generated_ios_namespace()
    source = Mock()
    source.get_attribute.return_value = "XCUIElementTypeImage"
    transition_results = iter((False, True))
    source_locator = {
        "strategy": "xpath",
        "value": "//XCUIElementTypeImage[@name='more']",
    }
    target_locator = {"strategy": "accessibility_id", "value": "GTC"}
    recovered = []

    monkeypatch.setitem(
        namespace, "locator_is_visible",
        lambda driver, locator: locator == source_locator,
    )
    monkeypatch.setitem(namespace, "element", lambda *args, **kwargs: source)
    monkeypatch.setitem(
        namespace, "wait_for_transition_target",
        lambda *args, **kwargs: next(transition_results),
    )
    monkeypatch.setitem(
        namespace, "click_ios_control_parent",
        lambda *args, **kwargs: (recovered.append((args, kwargs)) or True, True),
    )

    namespace["click_element"](
        SimpleNamespace(), source_locator, 20, postcondition_locator=target_locator
    )

    source.click.assert_called_once_with()
    assert len(recovered) == 1


def test_ios_image_pointer_click_stops_when_transition_is_reached(monkeypatch):
    namespace = _generated_ios_namespace()
    source = Mock()
    source.get_attribute.return_value = "XCUIElementTypeImage"
    source_locator = {"strategy": "xpath", "value": "//XCUIElementTypeImage[@name='more']"}
    target_locator = {"strategy": "accessibility_id", "value": "GTC"}
    parent_calls = []
    transition_results = iter((False, True))

    monkeypatch.setitem(
        namespace, "locator_is_visible",
        lambda driver, locator: locator == source_locator,
    )
    monkeypatch.setitem(namespace, "element", lambda *args, **kwargs: source)
    monkeypatch.setitem(
        namespace, "click_ios_element_with_w3c_pointer", lambda *args: True
    )
    monkeypatch.setitem(
        namespace, "wait_for_transition_target",
        lambda *args, **kwargs: next(transition_results),
    )
    monkeypatch.setitem(
        namespace, "click_ios_control_parent",
        lambda *args, **kwargs: (parent_calls.append((args, kwargs)) or True, True),
    )

    namespace["click_element"](
        SimpleNamespace(), source_locator, 20, postcondition_locator=target_locator
    )

    source.click.assert_called_once_with()
    assert parent_calls == []


def test_ios_parent_recovery_continues_until_transition_is_reached(monkeypatch):
    namespace = _generated_ios_namespace()
    clicked = []
    target_checks = iter((False, True))

    class Candidate:
        def __init__(self, element_id, name):
            self.id = element_id
            self.name = name

        def get_attribute(self, attribute):
            return self.name if attribute in {"name", "label"} else ""

        def click(self):
            clicked.append(self.id)

    scoped = Candidate("scoped", "trade-select-validity")
    named_parent = Candidate("named-parent", "Validity")
    candidates = {
        "//XCUIElementTypeOther[@name='trade-select-validity']": scoped,
        "(//XCUIElementTypeOther[@name='trade-select-validity']//XCUIElementTypeImage[@name='more'])/ancestor::*[1]": named_parent,
    }
    monkeypatch.setitem(
        namespace, "present_element",
        lambda driver, strategy, value: candidates.get(value, False),
    )
    monkeypatch.setitem(
        namespace, "wait_for_transition_target",
        lambda *args, **kwargs: next(target_checks),
    )

    attempted, reached = namespace["click_ios_control_parent"](
        SimpleNamespace(),
        {
            "strategy": "xpath",
            "value": "//XCUIElementTypeOther[@name='trade-select-validity']//XCUIElementTypeImage[@name='more']",
        },
        {"strategy": "accessibility_id", "value": "GTC"},
        20,
    )

    assert (attempted, reached) == (True, True)
    assert clicked == ["named-parent", "scoped"]


def test_ios_parent_recovery_skips_anonymous_ancestors(monkeypatch):
    namespace = _generated_ios_namespace()
    anonymous = Mock(id="anonymous")
    anonymous.get_attribute.return_value = ""
    monkeypatch.setitem(
        namespace, "present_element", lambda *args, **kwargs: anonymous
    )

    attempted, reached = namespace["click_ios_control_parent"](
        SimpleNamespace(),
        {"strategy": "xpath", "value": "//XCUIElementTypeImage[@name='more']"},
        {"strategy": "accessibility_id", "value": "GTC"},
        20,
    )

    assert (attempted, reached) == (False, False)
    anonymous.click.assert_not_called()


def test_ios_parent_recovery_allows_anonymous_wrapper_inside_trusted_scope(
    monkeypatch,
):
    namespace = _generated_ios_namespace()
    anonymous_wrapper = Mock(id="anonymous-wrapper")
    anonymous_wrapper.get_attribute.return_value = ""
    source_xpath = (
        "//XCUIElementTypeOther[@name='trade-select-validity']"
        "//XCUIElementTypeImage[@name='more']"
    )
    wrapper_xpath = f"({source_xpath})/ancestor::*[1]"
    monkeypatch.setitem(
        namespace, "present_element",
        lambda driver, strategy, value: (
            anonymous_wrapper if value == wrapper_xpath else False
        ),
    )
    monkeypatch.setitem(
        namespace, "wait_for_transition_target", lambda *args, **kwargs: True
    )

    attempted, reached = namespace["click_ios_control_parent"](
        SimpleNamespace(),
        {"strategy": "xpath", "value": source_xpath},
        {"strategy": "accessibility_id", "value": "GTC"},
        20,
    )

    assert (attempted, reached) == (True, True)
    anonymous_wrapper.click.assert_called_once_with()


def test_ios_regular_button_is_not_reclicked_when_transition_is_missing(monkeypatch):
    namespace = _generated_ios_namespace()
    source = Mock()
    source.get_attribute.return_value = "XCUIElementTypeButton"
    source_locator = {
        "strategy": "xpath",
        "value": "//XCUIElementTypeButton[@name='Submit']",
    }
    target_locator = {"strategy": "accessibility_id", "value": "result"}

    monkeypatch.setitem(
        namespace, "locator_is_visible",
        lambda driver, locator: locator == source_locator,
    )
    monkeypatch.setitem(namespace, "element", lambda *args, **kwargs: source)
    monkeypatch.setitem(
        namespace, "wait_for_transition_target", lambda *args, **kwargs: False
    )

    with pytest.raises(RuntimeError, match="期望页面状态未出现.*未满足安全恢复条件"):
        namespace["click_element"](
            SimpleNamespace(), source_locator, 20, postcondition_locator=target_locator
        )

    source.click.assert_called_once_with()


def test_ios_regular_navigation_uses_one_element_pointer_recovery(monkeypatch):
    namespace = _generated_ios_namespace()
    source = Mock()
    source.get_attribute.return_value = "XCUIElementTypeButton"
    source_locator = {"strategy": "accessibility_id", "value": "Log in"}
    target_assertion = {
        "locator": {"strategy": "accessibility_id", "value": "OTP"},
        "condition": "visible",
    }
    transition_results = iter((False, True))
    pointer_targets = []

    monkeypatch.setitem(namespace, "element", lambda *args, **kwargs: source)
    monkeypatch.setitem(
        namespace, "assertion_condition_matches", lambda *args, **kwargs: False
    )
    monkeypatch.setitem(
        namespace, "locator_is_visible",
        lambda driver, locator: locator == source_locator,
    )
    monkeypatch.setitem(
        namespace, "wait_for_transition_assertion",
        lambda *args, **kwargs: next(transition_results),
    )
    monkeypatch.setitem(
        namespace, "click_ios_element_with_w3c_pointer",
        lambda driver, target: pointer_targets.append(target) or True,
    )

    namespace["click_element"](
        SimpleNamespace(), source_locator, 20,
        postcondition_assertion=target_assertion,
    )

    source.click.assert_called_once_with()
    assert pointer_targets == [source]


def test_ios_non_repeatable_image_never_enters_recovery(monkeypatch):
    namespace = _generated_ios_namespace()
    source = Mock()
    source.get_attribute.return_value = "XCUIElementTypeImage"
    source_locator = {"strategy": "accessibility_id", "value": "Confirm"}
    target_locator = {"strategy": "accessibility_id", "value": "Orders"}
    pointer_calls = []
    parent_calls = []

    monkeypatch.setitem(namespace, "element", lambda *args, **kwargs: source)
    monkeypatch.setitem(
        namespace, "locator_is_visible",
        lambda driver, locator: locator == source_locator,
    )
    monkeypatch.setitem(namespace, "wait_for_transition_target", lambda *args: False)
    monkeypatch.setitem(
        namespace, "click_ios_element_with_w3c_pointer",
        lambda *args: pointer_calls.append(args) or True,
    )
    monkeypatch.setitem(
        namespace, "click_ios_control_parent",
        lambda *args, **kwargs: parent_calls.append((args, kwargs)) or (True, True),
    )

    with pytest.raises(RuntimeError, match="未满足安全恢复条件"):
        namespace["click_element"](
            SimpleNamespace(), source_locator, 20,
            postcondition_locator=target_locator, allow_retry=False,
        )

    source.click.assert_called_once_with()
    assert pointer_calls == []
    assert parent_calls == []


def test_weak_assertion_can_use_verified_transition_evidence(monkeypatch, capsys):
    namespace = _generated_ios_namespace()

    class ImmediateTimeoutWait:
        def __init__(self, driver, timeout):
            assert timeout == 2.0

        def until(self, predicate):
            raise namespace["TimeoutException"]()

    monkeypatch.setitem(namespace, "WebDriverWait", ImmediateTimeoutWait)

    namespace["assert_element"](
        SimpleNamespace(),
        {
            "locator": {"strategy": "accessibility_id", "value": "Validity"},
            "condition": "visible",
            "description": "Validity 选项已显示",
        },
        {"phase": "main", "step_order": 6, "description": "展开 Validity"},
        transition_verified=True,
    )

    assert "断言由已验证页面转场替代" in capsys.readouterr().out


@pytest.mark.parametrize(
    "condition",
    [
        "clickable",
        "selected",
        "text_contains",
        "attribute_equals",
        "value_non_empty",
    ],
)
def test_strong_assertion_cannot_use_transition_evidence(monkeypatch, condition):
    namespace = _generated_ios_namespace()

    class ImmediateTimeoutWait:
        def __init__(self, driver, timeout):
            assert timeout == namespace["WAIT_SECONDS"]

        def until(self, predicate):
            raise namespace["TimeoutException"]()

    monkeypatch.setitem(namespace, "WebDriverWait", ImmediateTimeoutWait)
    assertion = {
        "locator": {"strategy": "accessibility_id", "value": "target"},
        "condition": condition,
        "description": "业务状态必须满足",
    }
    if condition == "text_contains":
        assertion["expected_value"] = "GTC"
    if condition == "attribute_equals":
        assertion.update({"attribute": "value", "expected_value": "1"})

    with pytest.raises(AssertionError, match="断言失败"):
        namespace["assert_element"](
            SimpleNamespace(),
            assertion,
            {"phase": "main", "step_order": 1, "description": "操作"},
            transition_verified=True,
        )


def test_weak_assertion_without_verified_transition_still_fails(monkeypatch):
    namespace = _generated_ios_namespace()

    class ImmediateTimeoutWait:
        def __init__(self, driver, timeout):
            assert timeout == namespace["WAIT_SECONDS"]

        def until(self, predicate):
            raise namespace["TimeoutException"]()

    monkeypatch.setitem(namespace, "WebDriverWait", ImmediateTimeoutWait)

    with pytest.raises(AssertionError, match="断言失败"):
        namespace["assert_element"](
            SimpleNamespace(),
            {
                "locator": {"strategy": "accessibility_id", "value": "target"},
                "condition": "visible",
                "description": "目标可见",
            },
            {"phase": "main", "step_order": 1, "description": "操作"},
            transition_verified=False,
        )


def test_ios_unobservable_otp_partial_mobile_keys_stops_without_unsafe_fallback():
    namespace = _generated_ios_namespace()
    sent_mobile = []
    sent_active = []
    collection = Mock()
    collection.get_attribute.side_effect = lambda name: "XCUIElementTypeCollectionView" if name == "type" else ""

    class Driver:
        def __init__(self):
            self.switch_to = SimpleNamespace(
                active_element=SimpleNamespace(send_keys=lambda value: sent_active.append(value))
            )

        def is_keyboard_shown(self):
            return True

        def find_element(self, strategy, value):
            if strategy == "accessibility id":
                raise namespace["NoSuchElementException"]()
            return collection

        def execute_script(self, command, payload):
            char = payload["keys"][0]["key"]
            if char == "2":
                raise RuntimeError("临时键盘错误")
            sent_mobile.append(char)

    with pytest.raises(RuntimeError, match="仅下发 1/3 位.*避免重复输入已停止"):
        namespace["send_keys_to_focused"](
            Driver(), "123",
            locator={"strategy": "xpath", "value": "//XCUIElementTypeCollectionView"},
        )

    assert sent_mobile == ["1"]
    assert sent_active == []
    assert collection.get_attribute.call_count >= 1
    assert all(
        recorded == call("type")
        for recorded in collection.get_attribute.call_args_list
    )


def test_generated_ios_partial_keyboard_click_only_sends_remaining_suffix():
    namespace = _generated_ios_namespace()
    clicked = []
    mobile = []

    class Key:
        def get_attribute(self, name):
            return "XCUIElementTypeKey" if name == "type" else ""

        def click(self):
            clicked.append("1")

    class Collection:
        def is_displayed(self):
            return True

        def get_attribute(self, name):
            return "XCUIElementTypeCollectionView" if name == "type" else ""

    class Driver:
        def __init__(self):
            self.switch_to = SimpleNamespace(
                active_element=SimpleNamespace(send_keys=lambda value: None)
            )

        def is_keyboard_shown(self):
            return True

        def find_element(self, strategy, value):
            if strategy == "accessibility id":
                if value == "1":
                    return Key()
                raise namespace["NoSuchElementException"]()
            return Collection()

        def execute_script(self, command, payload):
            mobile.append(payload["keys"][0]["key"])

    namespace["send_keys_to_focused"](
        Driver(),
        "123",
        locator={"strategy": "class_name", "value": "XCUIElementTypeCollectionView"},
    )

    assert clicked == ["1"]
    assert mobile == ["2", "3"]


def test_ios_otp_type_attribute_error_does_not_abort_keyboard_input():
    namespace = _generated_ios_namespace()
    sent_mobile = []

    class Target:
        def is_displayed(self):
            return True

        def get_attribute(self, name):
            raise namespace["WebDriverException"]("WDA 属性读取瞬时失败")

    class Driver:
        def is_keyboard_shown(self):
            return True

        def find_element(self, strategy, value):
            if strategy == "accessibility id":
                raise namespace["NoSuchElementException"]()
            return Target()

        def execute_script(self, command, payload):
            sent_mobile.append(payload["keys"][0]["key"])

    namespace["send_keys_to_focused"](
        Driver(),
        "111111",
        locator={"strategy": "xpath", "value": "//XCUIElementTypeCollectionView"},
    )

    assert sent_mobile == list("111111")


def test_ios_unobservable_otp_prefers_real_keyboard_keys():
    namespace = _generated_ios_namespace()
    clicked = []
    key_lookups = []
    mobile_calls = []

    class Key:
        def __init__(self, value):
            self.value = value

        def get_attribute(self, name):
            return "XCUIElementTypeKey" if name == "type" else ""

        def click(self):
            clicked.append(self.value)

    class Collection:
        def is_displayed(self):
            return True

        def get_attribute(self, name):
            return "XCUIElementTypeCollectionView" if name == "type" else ""

    class Driver:
        def is_keyboard_shown(self):
            return True

        def find_element(self, strategy, value):
            if strategy == "accessibility id":
                key_lookups.append(value)
                return Key(value)
            return Collection()

        def execute_script(self, command, payload):
            mobile_calls.append((command, payload))

    namespace["send_keys_to_focused"](
        Driver(),
        "111111",
        locator={"strategy": "xpath", "value": "//XCUIElementTypeCollectionView"},
    )

    assert clicked == list("111111")
    assert key_lookups == ["1"]
    assert mobile_calls == []


def test_generated_ios_container_input_requires_keyboard_before_sending_keys():
    namespace = _generated_ios_namespace()

    class Collection:
        def is_displayed(self):
            return True

        def get_attribute(self, name):
            return "XCUIElementTypeCollectionView" if name == "type" else ""

    class Driver:
        def find_element(self, strategy, value):
            return Collection()

        def is_keyboard_shown(self):
            return False

        def execute_script(self, command, payload):
            raise AssertionError("键盘未出现时不应下发 mobile: keys")

    with pytest.raises(RuntimeError, match="软件键盘未出现.*停止输入"):
        namespace["send_keys_to_focused"](
            Driver(),
            "111111",
            locator={
                "strategy": "xpath",
                "value": "//XCUIElementTypeCollectionView",
            },
        )


def test_generated_script_unique_element_rejects_multiple_visible_targets():
    namespace = _generated_ios_namespace()

    class Candidate:
        def is_displayed(self):
            return True

        def is_enabled(self):
            return True

    class Driver:
        def find_elements(self, strategy, value):
            return [Candidate(), Candidate()]

    with pytest.raises(RuntimeError, match="命中 2 个可见元素"):
        namespace["unique_element"](
            Driver(),
            {"strategy": "xpath", "value": "//XCUIElementTypeTextField"},
            wait_seconds=0.1,
            clickable=True,
        )


def test_generated_ios_click_merges_duplicate_nodes_with_same_owner():
    namespace = _generated_ios_namespace()

    class Candidate:
        def __init__(self, element_id):
            self.id = element_id

        def is_displayed(self):
            return True

        def is_enabled(self):
            return True

        def get_attribute(self, name):
            return "XCUIElementTypeButton" if name == "type" else ""

    owner = Candidate("login-owner")
    owner.rect = {"x": 20, "y": 500, "width": 300, "height": 48}
    clicked = []
    owner.click = lambda: clicked.append(owner.id)
    first = Candidate("first-leaf")
    second = Candidate("second-leaf")

    class Driver:
        session_id = "test-session"

        def find_elements(self, strategy, value):
            return [first, second]

    namespace["resolve_ios_click_owner"] = lambda driver, locator, source: owner

    namespace["execute"](Driver(), {
        "action": "click",
        "locator": {
            "strategy": "accessibility_id",
            "value": "Login:Log in or Sign up",
        },
        "require_unique_target": True,
    })

    assert clicked == ["login-owner"]


def test_generated_ios_click_keeps_different_rects_ambiguous():
    namespace = _generated_ios_namespace()

    class Candidate:
        def __init__(self, element_id, y):
            self.id = element_id
            self.rect = {"x": 20, "y": y, "width": 300, "height": 48}

        def is_displayed(self):
            return True

        def is_enabled(self):
            return True

    first = Candidate("first-login", 400)
    second = Candidate("second-login", 500)

    class Driver:
        def find_elements(self, strategy, value):
            return [first, second]

    namespace["resolve_ios_click_owner"] = (
        lambda driver, locator, source: source
    )

    with pytest.raises(RuntimeError, match="命中 2 个可见元素"):
        namespace["unique_element"](
            Driver(),
            {"strategy": "accessibility_id", "value": "Login"},
            wait_seconds=0.1,
            clickable=True,
            normalize_ios_click=True,
        )


def test_generated_ios_button_contains_leaf_is_one_target():
    namespace = _generated_ios_namespace()

    class Candidate:
        def __init__(self, element_id, element_type, rect):
            self.id = element_id
            self.element_type = element_type
            self.rect = rect

        def is_displayed(self):
            return True

        def is_enabled(self):
            return True

        def get_attribute(self, name):
            return self.element_type if name == "type" else ""

    button = Candidate(
        "button", "XCUIElementTypeButton",
        {"x": 30, "y": 420, "width": 310, "height": 52},
    )
    label = Candidate(
        "label", "XCUIElementTypeStaticText",
        {"x": 120, "y": 435, "width": 130, "height": 22},
    )
    button.click = Mock()

    class Driver:
        session_id = "test-session"

        def find_elements(self, strategy, value):
            return [button, label]

    namespace["resolve_ios_click_owner"] = lambda driver, locator, source: source
    namespace["execute"](Driver(), {
        "action": "click",
        "locator": {"strategy": "accessibility_id", "value": "shared-label"},
        "require_unique_target": True,
    })

    button.click.assert_called_once_with()


def test_generated_android_ascii_input_prefers_adb_and_verifies_target():
    namespace = _generated_android_namespace()
    calls = []
    namespace["dismiss_android_autofill_overlay"] = lambda driver: None
    namespace["android_input_dispatched"] = (
        lambda driver, locator, text, method: calls.append(method) or True
    )

    class Driver:
        def execute_script(self, command, payload):
            calls.append((command, payload))

    namespace["send_keys_to_focused"](
        Driver(), "AAPL", locator={"strategy": "id", "value": "search"}
    )

    assert calls == [
        ("mobile: shell", {"command": "input", "args": ["text", "AAPL"]}),
        "adb input text",
    ]


def test_generated_ios_disabled_text_field_click_requires_verified_focus():
    namespace = _generated_ios_namespace()

    class Target:
        id = "input-proxy"

        def is_displayed(self):
            return True

        def is_enabled(self):
            return False

        def get_attribute(self, name):
            return "XCUIElementTypeTextField" if name == "type" else ""

        def click(self):
            raise AssertionError("代理输入元素不应调用 element.click")

    target = Target()

    class Driver:
        session_id = "test-session"

        def find_elements(self, strategy, value):
            return [target]

    namespace["click_ios_input_proxy"] = lambda driver, element: False

    with pytest.raises(
        namespace["InputProxyFocusError"], match="未获得焦点且键盘未出现"
    ):
        namespace["execute"](Driver(), {
            "action": "click",
            "locator": {"strategy": "xpath", "value": "//input"},
            "require_unique_target": True,
        })


def test_generated_ios_disabled_text_field_input_uses_active_target_and_reads_back():
    namespace = _generated_ios_namespace()
    sent = []

    class Target:
        id = "input-proxy"

        def is_displayed(self):
            return True

        def is_enabled(self):
            return False

        def get_attribute(self, name):
            return "XCUIElementTypeTextField" if name == "type" else ""

        def send_keys(self, text):
            sent.append(text)

    target = Target()
    class Driver:
        def __init__(self):
            self.session_id = "test-session"
            self.switch_to = SimpleNamespace(active_element=target)

        def find_elements(self, strategy, value):
            return [target]

    namespace["click_ios_input_proxy"] = lambda driver, element: True
    namespace["ios_input_observed"] = lambda *args, **kwargs: True

    namespace["execute"](Driver(), {
        "action": "input",
        "locator": {"strategy": "xpath", "value": "//input"},
        "text": "value",
        "require_unique_target": True,
    })

    assert sent == ["value"]


def test_generated_script_unique_element_ignores_reused_hidden_target():
    namespace = _generated_ios_namespace()

    class Candidate:
        def __init__(self, displayed):
            self.displayed = displayed

        def is_displayed(self):
            return self.displayed

        def is_enabled(self):
            return True

    hidden = Candidate(False)
    visible = Candidate(True)

    class Driver:
        def find_elements(self, strategy, value):
            return [hidden, visible]

    result = namespace["unique_element"](
        Driver(),
        {"strategy": "xpath", "value": "//XCUIElementTypeTextField"},
        wait_seconds=0.1,
        clickable=True,
    )

    assert result is visible


def test_generated_ios_focused_input_revalidates_unique_target_before_sending():
    namespace = _generated_ios_namespace()
    sent = []

    class Candidate:
        def is_displayed(self):
            return True

    class Driver:
        def find_elements(self, strategy, value):
            return [Candidate(), Candidate()]

    namespace["send_keys_to_focused"] = lambda *args, **kwargs: sent.append(args)

    with pytest.raises(RuntimeError, match="命中 2 个可见元素"):
        namespace["execute"](
            Driver(),
            {
                "action": "input",
                "locator": {
                    "strategy": "xpath",
                    "value": "//XCUIElementTypeCollectionView",
                },
                "text": "111111",
                "focus_already_established": True,
                "require_unique_target": True,
            },
        )

    assert sent == []


def test_generated_ios_focused_custom_input_does_not_rebuild_focus(monkeypatch):
    namespace = _generated_ios_namespace()
    sent = []
    target = Mock()
    target.is_displayed.return_value = True
    driver = Mock()
    driver.find_elements.return_value = [target]
    monkeypatch.setitem(
        namespace,
        "establish_ios_custom_input_focus",
        Mock(side_effect=AssertionError("已聚焦输入不得再次建立焦点")),
    )
    monkeypatch.setitem(
        namespace,
        "send_keys_to_focused",
        lambda current, text, **kwargs: sent.append((text, kwargs)),
    )

    namespace["execute"](
        driver,
        {
            "action": "input",
            "locator": {
                "strategy": "xpath",
                "value": "//XCUIElementTypeCollectionView",
            },
            "text": "111111",
            "focus_already_established": True,
            "require_unique_target": True,
        },
    )

    assert sent == [(
        "111111",
        {
            "locator": {
                "strategy": "xpath",
                "value": "//XCUIElementTypeCollectionView",
            },
            "postcondition_assertion": None,
            "postcondition_locator": None,
        },
    )]
    driver.hide_keyboard.assert_not_called()


def test_ios_otp_transition_after_ambiguous_dispatch_succeeds_without_resending(monkeypatch):
    """复现 5342：按键全量下发后树未更新，只以业务跳转确认成功。"""
    namespace = _generated_ios_namespace()
    sent = []
    transition_checks = iter([False, True])
    monkeypatch.setitem(namespace, "wait_ios_keyboard_ready", lambda *args, **kwargs: True)
    monkeypatch.setitem(namespace, "ios_otp_cell_state", lambda *args, **kwargs: (0, "found"))
    monkeypatch.setitem(
        namespace, "press_ios_keyboard_chars",
        lambda driver, text: sent.append(text) or len(text),
    )
    monkeypatch.setitem(
        namespace, "wait_for_transition_target",
        lambda *args, **kwargs: next(transition_checks),
    )
    monkeypatch.setitem(namespace, "unique_element", Mock(
        side_effect=AssertionError("已有字符下发时禁止重新聚焦")
    ))

    entered = namespace["input_ios_keyboard_keys"](
        SimpleNamespace(), "111111",
        locator={"strategy": "xpath", "value": "//otp"},
        postcondition_locator={"strategy": "accessibility_id", "value": "home"},
    )

    assert entered == 6
    assert sent == ["111111"]


def test_ios_otp_ambiguous_dispatch_without_transition_fails_without_resending(monkeypatch):
    namespace = _generated_ios_namespace()
    sent = []
    monkeypatch.setitem(namespace, "wait_ios_keyboard_ready", lambda *args, **kwargs: True)
    monkeypatch.setitem(namespace, "ios_otp_cell_state", lambda *args, **kwargs: (0, "found"))
    monkeypatch.setitem(
        namespace, "press_ios_keyboard_chars",
        lambda driver, text: sent.append(text) or len(text),
    )
    monkeypatch.setitem(namespace, "wait_for_transition_target", lambda *args, **kwargs: False)
    monkeypatch.setitem(namespace, "unique_element", Mock(
        side_effect=AssertionError("已有字符下发时禁止重新聚焦")
    ))

    with pytest.raises(RuntimeError, match="期望页面状态未出现.*避免重复输入"):
        namespace["input_ios_keyboard_keys"](
            SimpleNamespace(), "111111",
            locator={"strategy": "xpath", "value": "//otp"},
            postcondition_locator={"strategy": "accessibility_id", "value": "home"},
        )

    assert sent == ["111111"]


def test_ios_otp_ambiguous_dispatch_without_postcondition_defers_to_next_step(
    monkeypatch,
):
    """存量脚本没有后置证据时，不得把 XML 滞后误报为输入失败。"""
    namespace = _generated_ios_namespace()
    sent = []
    monkeypatch.setitem(namespace, "wait_ios_keyboard_ready", lambda *args, **kwargs: True)
    monkeypatch.setitem(namespace, "ios_otp_cell_state", lambda *args, **kwargs: (0, "found"))
    monkeypatch.setitem(
        namespace, "press_ios_keyboard_chars",
        lambda driver, text: sent.append(text) or len(text),
    )
    monkeypatch.setitem(namespace, "unique_element", Mock(
        side_effect=AssertionError("已有字符下发时禁止重新聚焦")
    ))

    entered = namespace["input_ios_keyboard_keys"](
        SimpleNamespace(), "111111",
        locator={"strategy": "xpath", "value": "//otp"},
    )

    assert entered == 6
    assert sent == ["111111"]


def test_ios_otp_refocus_is_allowed_only_when_no_key_was_dispatched(monkeypatch):
    namespace = _generated_ios_namespace()
    dispatched_calls = []
    states = iter([
        (0, "found"),  # 输入前基线
        (0, "found"),  # 首次按键通道 0 位下发
        (0, "found"),  # 重新聚焦后的基线
        (6, "found"),  # 重新聚焦后六位全部入格
    ])
    results = iter([0, 6])
    target = Mock()
    monkeypatch.setitem(namespace, "wait_ios_keyboard_ready", lambda *args, **kwargs: True)
    monkeypatch.setitem(namespace, "ios_otp_cell_state", lambda *args, **kwargs: next(states))
    monkeypatch.setitem(
        namespace, "press_ios_keyboard_chars",
        lambda driver, text: dispatched_calls.append(text) or next(results),
    )
    monkeypatch.setitem(namespace, "ios_input_postcondition_satisfied", lambda *args, **kwargs: False)
    monkeypatch.setitem(namespace, "unique_element", lambda *args, **kwargs: target)

    entered = namespace["input_ios_keyboard_keys"](
        SimpleNamespace(), "111111",
        locator={"strategy": "xpath", "value": "//otp"},
        postcondition_locator={"strategy": "accessibility_id", "value": "home"},
    )

    assert entered == 6
    assert dispatched_calls == ["111111", "111111"]
    target.click.assert_called_once_with()


def test_ios_reinstall_reuses_install_session_for_execution(monkeypatch):
    namespace = _generated_ios_namespace()
    sessions = []

    class Session:
        def __init__(self):
            self.installed_checks = 0
            self.removed = []
            self.installed = []
            self.scripts = []
            self.quit_calls = 0

        def is_app_installed(self, bundle_id):
            self.installed_checks += 1
            return True

        def remove_app(self, bundle_id):
            self.removed.append(bundle_id)

        def install_app(self, install_url):
            self.installed.append(install_url)

        def execute_script(self, command, payload):
            self.scripts.append((command, payload))

        def quit(self):
            self.quit_calls += 1

    def remote(*args, **kwargs):
        session = Session()
        sessions.append(session)
        return session

    monkeypatch.setattr(namespace["webdriver"], "Remote", remote)
    namespace["RUNTIME"]["handle_permissions"] = False

    session = namespace["create_driver"]()

    assert session is sessions[0]
    assert len(sessions) == 1
    assert session.removed == ["com.example.ios"]
    assert session.installed == ["http://example.invalid/app.ipa"]
    assert session.scripts == [(
        "mobile: launchApp",
        {
            "bundleId": "com.example.ios",
            "arguments": [],
            "environment": {},
        },
    )]
    assert session.quit_calls == 0


def test_install_retries_transient_download_timeout_then_succeeds(monkeypatch):
    namespace = _generated_android_namespace()
    attempts = []
    sleeps = []

    class Session:
        def install_app(self, install_url):
            attempts.append(install_url)
            if len(attempts) < 3:
                raise namespace["WebDriverException"](
                    "Cannot download the app: read ETIMEDOUT"
                )

        def is_app_installed(self, bundle_id):
            return False

    monkeypatch.setattr(namespace["time"], "sleep", sleeps.append)

    namespace["install_app_with_network_retry"](Session())

    assert attempts == [namespace["RUNTIME"]["install_url"]] * 3
    assert sleeps == [1.0, 2.0]


def test_install_does_not_retry_deterministic_package_error(monkeypatch):
    namespace = _generated_android_namespace()
    attempts = []
    sleeps = []

    class Session:
        def install_app(self, install_url):
            attempts.append(install_url)
            raise namespace["WebDriverException"](
                "INSTALL_PARSE_FAILED_NO_CERTIFICATES"
            )

        def is_app_installed(self, bundle_id):
            return False

    monkeypatch.setattr(namespace["time"], "sleep", sleeps.append)

    with pytest.raises(namespace["WebDriverException"], match="NO_CERTIFICATES"):
        namespace["install_app_with_network_retry"](Session())

    assert attempts == [namespace["RUNTIME"]["install_url"]]
    assert sleeps == []


def test_install_timeout_accepts_device_confirmed_install(monkeypatch, capsys):
    namespace = _generated_android_namespace()
    attempts = []

    class Session:
        def install_app(self, install_url):
            attempts.append(install_url)
            raise namespace["WebDriverException"](
                "Cannot download the app: read ETIMEDOUT"
            )

        def is_app_installed(self, bundle_id):
            return True

    monkeypatch.setattr(
        namespace["time"], "sleep",
        lambda seconds: pytest.fail("设备已安装时不应等待重试"),
    )

    namespace["install_app_with_network_retry"](Session())

    assert attempts == [namespace["RUNTIME"]["install_url"]]
    assert "设备已检测到应用" in capsys.readouterr().out


def test_ios_permission_polling_exits_after_short_no_alert_window(monkeypatch):
    namespace = _generated_ios_namespace()
    clock = {"value": 0.0}
    sleeps = []

    class SwitchTo:
        @property
        def alert(self):
            raise namespace["NoSuchElementException"]()

    class Driver:
        switch_to = SwitchTo()

        def execute_script(self, command, payload):
            raise namespace["WebDriverException"]("当前没有授权弹窗")

    def sleep(seconds):
        sleeps.append(seconds)
        clock["value"] += seconds

    monkeypatch.setattr(namespace["time"], "monotonic", lambda: clock["value"])
    monkeypatch.setattr(namespace["time"], "sleep", sleep)

    namespace["handle_ios_permission_alerts"](Driver())

    assert clock["value"] <= 2.2
    assert sleeps
    assert set(sleeps) == {0.2}


def test_strict_android_xpaths_are_normalized_without_losing_constraints():
    assert AppiumScriptService._native_locator_from_xpath({
        "strategy": "xpath",
        "value": "//*[@resource-id='com.example:id/title' and @text='Watchlist']",
    }) == {
        "strategy": "-android uiautomator",
        "value": 'new UiSelector().resourceId("com.example:id/title").text("Watchlist")',
    }
    assert AppiumScriptService._native_locator_from_xpath({
        "strategy": "xpath",
        "value": "//android.widget.EditText[@focused='true']",
    }) == {
        "strategy": "-android uiautomator",
        "value": 'new UiSelector().className("android.widget.EditText").focused(true)',
    }


@pytest.mark.parametrize(
    "xpath",
    [
        "//XCUIElementTypeButton[@name='Orders']",
        "//XCUIElementTypeButton[@name='Orders' and @label='Orders']",
        "//XCUIElementTypeStaticText[@value='+966' and @visible='true']",
        "//android.widget.TextView[@text='Watchlist']/ancestor::android.widget.RelativeLayout[1]",
        "//android.view.ViewGroup[@clickable='true' and .//android.widget.TextView[@text='Saudi Arabia']]",
        "(//android.widget.TextView[@resource-id='com.example:id/title'])[1]",
        "//*[@resource-id='com.example:id/title' and contains(@text, 'Watch')]",
        "//*[@resource-id='com.example:id/title' and @unknown='value']",
    ],
)
def test_xpath_conversion_preserves_unsupported_or_complex_expressions(xpath):
    locator = {"strategy": "xpath", "value": xpath}

    assert AppiumScriptService._native_locator_from_xpath(locator) == locator


def test_android_xpath_conversion_preserves_all_supported_constraints():
    locator = {
        "strategy": "xpath",
        "value": (
            "//android.widget.TextView["
            "@resource-id='com.example:id/title' and @text='Watchlist' and "
            "@content-desc='main tab' and @selected='true' and "
            "@clickable='true' and @enabled='true']"
        ),
    }

    assert AppiumScriptService._native_locator_from_xpath(locator) == {
        "strategy": "-android uiautomator",
        "value": (
            'new UiSelector().className("android.widget.TextView")'
            '.resourceId("com.example:id/title").text("Watchlist")'
            '.description("main tab").selected(true).clickable(true).enabled(true)'
        ),
    }


def test_android_xpath_with_invalid_boolean_is_not_weakened():
    locator = {
        "strategy": "xpath",
        "value": "//*[@resource-id='com.example:id/title' and @selected='yes']",
    }

    assert AppiumScriptService._native_locator_from_xpath(locator) == locator


@pytest.mark.parametrize(
    "xpath",
    [
        "//android.widget.LinearLayout[@resource-id='root']//android.widget.ImageView[@resource-id='icon']",
        "//*[@resource-id='group']//*[@text='Price Alerts']",
        "//android.widget.TextView[@text='Others']/ancestor::android.widget.LinearLayout[1]//android.widget.TextView[@text='Price Alerts']",
    ],
)
def test_android_multinode_xpath_cannot_be_consumed_as_attribute_value(xpath):
    locator = {"strategy": "xpath", "value": xpath}

    assert AppiumScriptService._native_locator_from_xpath(locator) == locator


def test_ios_xpath_keeps_element_type_instead_of_broadening_to_accessibility_id():
    locator = {
        "strategy": "xpath",
        "value": "//XCUIElementTypeButton[@name='Login:Log in or Sign up']",
    }

    assert AppiumScriptService._native_locator_from_xpath(locator) == locator


@pytest.mark.parametrize(
    ("actual", "expected", "matched"),
    [
        (False, "false", True),
        (True, "true", True),
        ("FALSE", "false", True),
        ("true", "false", False),
        ("Watchlist", "Watchlist", True),
        ("watchlist", "Watchlist", False),
    ],
)
def test_generated_attribute_equals_handles_boolean_driver_values(
    actual, expected, matched
):
    namespace = _generated_ios_namespace()

    assert namespace["attribute_equals"](actual, expected) is matched


@pytest.mark.parametrize(
    ("text_value", "attributes", "matched"),
    [
        ("0", {"hint": "Enter a quantity"}, True),
        ("86", {"hint": "Enter a quantity"}, True),
        (
            "Enter a quantity",
            {"value": "Enter a quantity", "hint": "Enter a quantity"},
            False,
        ),
        (
            "",
            {
                "value": "Enter a quantity",
                "placeholderValue": "Enter a quantity",
            },
            False,
        ),
    ],
)
def test_generated_value_non_empty_distinguishes_values_from_placeholders(
    text_value, attributes, matched
):
    namespace = _generated_ios_namespace()
    element = Mock()
    element.text = text_value
    element.get_attribute.side_effect = attributes.get

    assert namespace["element_value_is_non_empty"](element) is matched


def test_generated_value_non_empty_ignores_unsupported_driver_attributes():
    namespace = _generated_android_namespace()
    element = Mock()
    element.text = "0"

    def get_attribute(name):
        if name in {"placeholderValue", "placeholder"}:
            raise RuntimeError(f"{name} attribute is unknown for the element")
        return {"hint": "Enter a quantity", "text": "0"}.get(name)

    element.get_attribute.side_effect = get_attribute

    assert namespace["element_value_is_non_empty"](element) is True


def test_normalize_assertion_supports_value_non_empty_without_expected_value():
    assertion = AppiumScriptService._normalize_assertion(
        {
            "locator": {
                "strategy": "accessibility_id",
                "value": "trade-quantity-textField",
            },
            "condition": "value_non_empty",
            "description": "数量输入框已有实际值",
        },
        {"phase": "main", "step_order": 8},
    )

    assert assertion["condition"] == "value_non_empty"
    assert "expected_value" not in assertion


def test_regular_ios_input_uses_target_element_and_verifies_value():
    namespace = _generated_ios_namespace()
    state = {"value": "old"}
    mobile_calls = []

    class Target:
        text = ""

        def is_displayed(self):
            return True

        def is_enabled(self):
            return True

        def clear(self):
            state["value"] = ""

        def click(self):
            return None

        def send_keys(self, text):
            state["value"] += text

        def get_attribute(self, name):
            if name == "type":
                return "XCUIElementTypeTextField"
            if name == "value":
                return state["value"]
            return ""

    target = Target()

    class Driver:
        session_id = "mock-ios-session"

        def find_element(self, strategy, value):
            return target

        def find_elements(self, strategy, value):
            return [target]

        def execute_script(self, command, payload):
            mobile_calls.append((command, payload))

    namespace["execute"](Driver(), {
        "action": "input",
        "locator": {"strategy": "xpath", "value": "//XCUIElementTypeTextField"},
        "text": "123",
    })

    assert state["value"] == "123"
    assert mobile_calls == []


def test_ios_standard_input_retries_after_unverified_command_response():
    namespace = _generated_ios_namespace()
    observed = iter((False, True))
    namespace["ios_input_observed"] = lambda *args, **kwargs: next(observed)
    calls = {"clear": 0, "send_keys": 0}

    class Target:
        def is_displayed(self):
            return True

        def is_enabled(self):
            return True

        def clear(self):
            calls["clear"] += 1

        def click(self):
            return None

        def send_keys(self, text):
            calls["send_keys"] += 1

        def get_attribute(self, name):
            return "XCUIElementTypeTextField" if name == "type" else ""

    target = Target()

    class Driver:
        def find_element(self, strategy, value):
            return target

        def find_elements(self, strategy, value):
            return [target]

    namespace["input_ios_standard_element"](
        Driver(), target, {"strategy": "accessibility_id", "value": "quantity"}, "1"
    )

    assert calls == {"clear": 2, "send_keys": 2}


def test_ios_standard_input_fails_after_two_unverified_attempts():
    namespace = _generated_ios_namespace()
    namespace["ios_input_observed"] = lambda *args, **kwargs: False
    calls = {"clear": 0, "send_keys": 0}

    class Target:
        def is_displayed(self):
            return True

        def is_enabled(self):
            return True

        def clear(self):
            calls["clear"] += 1

        def click(self):
            return None

        def send_keys(self, text):
            calls["send_keys"] += 1

        def get_attribute(self, name):
            return "XCUIElementTypeTextField" if name == "type" else ""

    target = Target()

    class Driver:
        def find_element(self, strategy, value):
            return target

        def find_elements(self, strategy, value):
            return [target]

    with pytest.raises(RuntimeError, match="标准输入框未收到文本"):
        namespace["input_ios_standard_element"](
            Driver(), target, {"strategy": "accessibility_id", "value": "quantity"}, "1"
        )

    assert calls == {"clear": 2, "send_keys": 2}


def test_ios_secure_text_field_accepts_matching_mask_length():
    namespace = _generated_ios_namespace()
    state = {"value": ""}

    class Target:
        text = ""

        def clear(self):
            state["value"] = ""

        def click(self):
            return None

        def send_keys(self, text):
            state["value"] = "•" * len(text)

        def get_attribute(self, name):
            if name == "type":
                return "XCUIElementTypeSecureTextField"
            if name == "value":
                return state["value"]
            return ""

    target = Target()

    class Driver:
        def find_element(self, strategy, value):
            return target

    namespace["input_ios_standard_element"](
        Driver(), target, {"strategy": "accessibility_id", "value": "password"}, "123456"
    )

    assert state["value"] == "••••••"


@pytest.mark.parametrize(
    ("expected", "actual", "matched"),
    [
        ("1", "1", True),
        ("1", "91", False),
        ("1", "01", False),
        ("hello", "xhello", False),
        ("hello world", "helloworld", False),
        ("15382780975", "153 8278 0975", True),
        ("15382780975", "153 8278 0976", False),
        ("1234", "1,234", True),
        ("1", "1.00", True),
        ("1234.5", "١٬٢٣٤٫٥٠", True),
    ],
)
def test_generated_ios_value_match_contract(expected, actual, matched):
    namespace = _generated_ios_namespace()

    assert namespace["ios_input_value_matches"](expected, actual) is matched


@pytest.mark.parametrize(
    ("actual", "matched"),
    [
        ("••••••", True),
        ("******", True),
        ("123456", True),
        ("******x", False),
        ("Secret", False),
    ],
)
def test_generated_ios_secure_value_match_contract(actual, matched):
    namespace = _generated_ios_namespace()

    assert namespace["ios_secure_value_matches"]("123456", actual) is matched


def test_generated_ios_locator_driver_error_is_unknown_not_missing():
    namespace = _generated_ios_namespace()

    class Driver:
        def find_elements(self, strategy, value):
            raise namespace["WebDriverException"]("瞬时读取失败")

    assert namespace["locate_ios_standard_input"](
        Driver(), {"strategy": "accessibility_id", "value": "quantity"}
    ) == (None, "unknown")


def test_generated_ios_value_match_regexes_keep_escape_semantics():
    """模板中的正则转义必须原样进入最终独立脚本。"""
    namespace = _generated_ios_namespace()

    assert namespace["ios_input_value_matches"]("15382780975", "153 8278 0975")
    assert namespace["ios_input_value_matches"]("1234.5", "١٬٢٣٤٫٥٠")
    assert not namespace["ios_input_value_matches"]("1", "91")


def test_android_numeric_input_stops_after_press_keycode_is_observed():
    case = SimpleNamespace(id=101, title="Android 输入用例", preconditions="[]", postconditions="[]")
    execution = SimpleNamespace(id=202, test_case=case)
    source = SimpleNamespace(action_trace=compliant_records())
    script = AppiumScriptService.render(
        AppiumScriptService.__new__(AppiumScriptService), execution, source,
        {
            "platform": "android",
            "appium_server_url": "http://127.0.0.1:4723",
            "device_udid": "android-device",
            "bundle_id": "com.example/.MainActivity",
            "install_url": "http://example.invalid/app.apk",
        },
    )
    namespace = {"__name__": "generated_android_case", "__file__": "generated_android_case.py"}
    exec(compile(script, "generated_android_case.py", "exec"), namespace)
    state = {"text": ""}
    mobile_type_calls = []

    class Target:
        @property
        def text(self):
            return state["text"]

        def get_attribute(self, name):
            if name == "password":
                return "false"
            raise AssertionError(f"不应读取 Android 属性: {name}")

    class Driver:
        def execute_script(self, command, payload=None):
            if command == "mobile: isKeyboardShown":
                return False
            mobile_type_calls.append((command, payload))

        def press_keycode(self, code):
            state["text"] += str(code - 7)

        def find_element(self, strategy, value):
            return Target()

    namespace["send_keys_to_focused"](
        Driver(),
        "966666662",
        locator={"strategy": "id", "value": "phone"},
    )

    assert state["text"] == "966666662"
    assert all(command != "mobile: type" for command, _ in mobile_type_calls)


def test_template_ios_keyboard_input_is_paced_and_verified():
    """iOS 键盘输入不再依赖固定 sleep，而是按实际入位数补发（防漂移守卫）。

    验证码多格控件会吞掉落在键盘弹出动画或格间焦点迁移期的 tap：实测
    6 位验证码稳定只入 5 位，且因该步骤无断言而静默到后续步骤才报出误导
    性错误。修复为「敲完→数已填格子→按缺失位数补发」，缺几位补几位，
    绝不从头重发。此测试锚定这些机制不被移除。
    """
    # 新结构：键盘就绪轮询 + 逐键点击 + 已填格子计数 + 缺失后缀补发
    assert "def wait_ios_keyboard_ready" in SCRIPT_TEMPLATE
    assert "def ios_otp_cell_count" in SCRIPT_TEMPLATE
    assert "def press_ios_keyboard_chars" in SCRIPT_TEMPLATE
    assert "def input_ios_keyboard_keys" in SCRIPT_TEMPLATE

    # 逐键点击与就绪等待必须存在，缺失时补发的逻辑也要在
    start = SCRIPT_TEMPLATE.index("def wait_ios_keyboard_ready")
    end = SCRIPT_TEMPLATE.index("def send_keys_to_focused", start)
    body = SCRIPT_TEMPLATE[start:end]
    assert "time.sleep(0.2)" in body  # 每键间隔
    assert "time.sleep(0.4)" in body  # 键盘就绪后缓冲
    assert "补发" in body  # 缺失位数补发
    assert "entered" in body  # 实际入位数判断


class TestGeneratedScriptStepRetry:
    """脚本模式的步骤级自愈：只重试定位类错误，不重复不可回滚动作。"""

    def _namespace(self, monkeypatch):
        namespace = _generated_android_namespace()
        monkeypatch.setattr(namespace["time"], "sleep", lambda _: None)
        return namespace

    @staticmethod
    def _case(allow_click_retry=None, assertion=None):
        action = {
            "action": "click",
            "locator": {"strategy": "id", "value": "login"},
        }
        if allow_click_retry is not None:
            action["allow_click_retry"] = allow_click_retry
        return {
            "steps": [
                {
                    "phase": "main",
                    "step_order": 1,
                    "description": "点击登录",
                    "actions": [action],
                    "assertion": assertion,
                }
            ]
        }

    def test_retryable_error_retries_then_succeeds(self, monkeypatch):
        namespace = self._namespace(monkeypatch)
        namespace["CASE"] = self._case()
        calls = []

        def fake_execute(driver, action):
            calls.append(action)
            if len(calls) == 1:
                raise RuntimeError("元素目标不存在或不可交互")
            return False

        namespace["execute"] = fake_execute
        namespace["test_case"](SimpleNamespace())
        assert len(calls) == 2

    def test_non_repeatable_action_is_not_retried(self, monkeypatch):
        namespace = self._namespace(monkeypatch)
        namespace["CASE"] = self._case(allow_click_retry=False)
        calls = []

        def fake_execute(driver, action):
            calls.append(action)
            raise RuntimeError("元素目标不存在或不可交互")

        namespace["execute"] = fake_execute
        with pytest.raises(RuntimeError):
            namespace["test_case"](SimpleNamespace())
        assert len(calls) == 1

    def test_assertion_failure_is_not_retried(self, monkeypatch):
        namespace = self._namespace(monkeypatch)
        namespace["CASE"] = self._case(
            assertion={"condition": "visible", "locator": {"strategy": "id", "value": "home"}}
        )
        calls = []

        def fake_execute(driver, action):
            calls.append(action)
            return False

        def fake_assert(*args, **kwargs):
            raise AssertionError("页面不符合预期")

        namespace["execute"] = fake_execute
        namespace["assert_element"] = fake_assert
        with pytest.raises(AssertionError):
            namespace["test_case"](SimpleNamespace())
        assert len(calls) == 1

    def test_step_retry_resumes_from_failed_action(self, monkeypatch):
        """多操作步骤重试必须从失败动作继续，不能重放已完成动作。"""
        namespace = self._namespace(monkeypatch)
        actions = [
            {"action": "click", "locator": {"strategy": "id", "value": "open"}},
            {"action": "click", "locator": {"strategy": "id", "value": "confirm"}},
            {
                "action": "input",
                "text": "x",
                "locator": {"strategy": "id", "value": "amount"},
            },
        ]
        namespace["CASE"] = {
            "steps": [
                {
                    "phase": "main",
                    "step_order": 1,
                    "description": "打开→确认→输入",
                    "actions": actions,
                    "assertion": None,
                }
            ]
        }
        calls = []
        failed = {"done": False}

        def fake_execute(driver, action):
            value = action["locator"]["value"]
            calls.append(value)
            if value == "confirm" and not failed["done"]:
                failed["done"] = True
                raise RuntimeError("元素目标不存在或不可交互")
            return False

        namespace["execute"] = fake_execute
        namespace["test_case"](SimpleNamespace())

        assert calls == ["open", "confirm", "confirm", "amount"]

    def test_session_health_check_uses_real_command(self):
        namespace = _generated_android_namespace()

        def dead_probe():
            raise RuntimeError("session gone")

        assert namespace["session_is_alive"](
            SimpleNamespace(get_window_size=dead_probe)
        ) is False
        assert namespace["session_is_alive"](
            SimpleNamespace(get_window_size=lambda: {"width": 1, "height": 1})
        ) is True
        # 测试桩/旧驱动没有轻量探测能力时才回退到 session_id。
        assert namespace["session_is_alive"](
            SimpleNamespace(session_id="legacy-session")
        ) is True


class TestGeneratedIosPreciseSwipe:
    """脚本模式的 iOS 滑动同样要避免快速 swipe 后的自动回弹。"""

    def test_right_swipe_uses_drag_from_to_for_duration(self):
        namespace = _generated_ios_namespace()
        target = SimpleNamespace(
            id="elem-1",
            rect={"x": 0, "y": 100, "width": 390, "height": 80},
        )
        driver = Mock()

        namespace["ios_precise_swipe"](driver, target, "right")

        call = driver.execute_script.call_args_list[0]
        assert call.args[0] == "mobile: dragFromToForDuration"
        payload = call.args[1]
        assert payload["duration"] == 1.0
        assert payload["fromX"] < payload["toX"]

    def test_invalid_rect_falls_back_to_slow_swipe(self):
        namespace = _generated_ios_namespace()
        target = SimpleNamespace(id="elem-1", rect={})
        driver = Mock()

        namespace["ios_precise_swipe"](driver, target, "right")

        driver.execute_script.assert_called_once_with(
            "mobile: swipe",
            {"elementId": "elem-1", "direction": "right", "velocity": 600},
        )


class TestGeneratedAndroidHorizontalDirection:
    """脚本模式安卓横向滑动同样统一为手指物理方向。"""

    def test_android_scroll_direction_inverts_horizontal_only(self):
        namespace = _generated_android_namespace()
        fn = namespace["android_scroll_direction"]
        assert fn("right") == "left"
        assert fn("left") == "right"
        assert fn("up") == "up"
        assert fn("down") == "down"

    def test_scroll_gesture_uses_inverted_horizontal(self):
        namespace = _generated_android_namespace()
        target = SimpleNamespace(id="elem-1")
        driver = Mock()
        namespace["unique_element"] = Mock(return_value=target)
        namespace["element"] = Mock(return_value=target)

        namespace["scroll_element_until_postcondition"](
            driver, {"strategy": "xpath", "value": "//Cell"}, "right",
            None, None, 1,
        )

        driver.execute_script.assert_called_once_with(
            "mobile: scrollGesture",
            {"elementId": "elem-1", "direction": "left", "percent": 0.75},
        )


def _reference_refresh_service(candidates):
    service = AppiumScriptService.__new__(AppiumScriptService)
    db = Mock()
    chain = db.query.return_value
    chain.join.return_value = chain
    chain.filter.return_value = chain
    chain.order_by.return_value = chain
    chain.all.return_value = candidates
    service.db = db
    return service


def _reference_candidate(trace):
    return SimpleNamespace(
        action_trace=trace,
        execution=SimpleNamespace(app_language="english"),
    )


_PRICE_STEP_DESC = "面板中填写预警价格：Target输入100后收起键盘，点击Create"


def _shortcut_trace():
    """环境已存在目标值、AI 省略输入的捷径执行：断言能过但契约违约。"""
    return [
        {
            "phase": "main",
            "step_order": 2,
            "step_action": _PRICE_STEP_DESC,
            "action": {
                "action": "click",
                "locator": {"strategy": "id", "value": "com.example:id/btnSubmit"},
            },
        }
    ]


def _compliant_trace():
    return [
        {
            "phase": "main",
            "step_order": 2,
            "step_action": _PRICE_STEP_DESC,
            "action": {
                "action": "input",
                "text": "100",
                "locator": {"strategy": "id", "value": "com.example:id/etPrice"},
            },
        },
        {
            "phase": "main",
            "step_order": 2,
            "step_action": _PRICE_STEP_DESC,
            "action": {
                "action": "click",
                "locator": {"strategy": "id", "value": "com.example:id/btnSubmit"},
            },
        },
    ]


def _own_records():
    return [
        {
            "phase": "case_precondition",
            "ref_case_id": 90,
            "ref_case_title": "股价预警-快捷设置",
            "step_order": 2,
            "step_action": _PRICE_STEP_DESC,
            "action": {
                "action": "input",
                "text": "100",
                "locator": {"strategy": "id", "value": "com.example:id/etPrice"},
            },
        },
        {
            "phase": "case_precondition",
            "ref_case_id": 90,
            "ref_case_title": "股价预警-快捷设置",
            "step_order": 2,
            "step_action": _PRICE_STEP_DESC,
            "action": {
                "action": "click",
                "locator": {"strategy": "id", "value": "com.example:id/btnSubmit"},
            },
        },
        {
            "phase": "main",
            "step_order": 1,
            "step_action": "点击预警icon",
            "action": {
                "action": "click",
                "locator": {"strategy": "id", "value": "com.example:id/iv_remind"},
            },
        },
    ]


class TestReferenceRefreshContractFilter:
    """引用前置刷新不得引入违反脚本契约的轨迹（捷径执行污染）。"""

    def test_skips_shortcut_latest_and_uses_older_compliant(self):
        service = _reference_refresh_service(
            [
                _reference_candidate(_shortcut_trace()),
                _reference_candidate(_compliant_trace()),
            ]
        )

        resolved = service._resolve_reference_action_trace(
            _own_records(), platform="android", language="english"
        )

        pre = [r for r in resolved if r.get("phase") == "case_precondition"]
        assert pre and all(r["ref_case_id"] == 90 for r in pre)
        kinds = {r["action"]["action"] for r in pre}
        assert kinds == {"input", "click"}

    def test_keeps_own_records_when_all_candidates_violate(self):
        service = _reference_refresh_service(
            [_reference_candidate(_shortcut_trace())]
        )
        original = _own_records()

        resolved = service._resolve_reference_action_trace(
            original, platform="android", language="english"
        )

        assert resolved == original

    def test_keeps_own_records_when_no_candidates(self):
        service = _reference_refresh_service([])
        original = _own_records()

        resolved = service._resolve_reference_action_trace(
            original, platform="android", language="english"
        )

        assert resolved == original
