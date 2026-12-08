"""独立 WebUI Playwright 驱动、执行器、脚本编译与 ScriptTestExecutor 路由单元测试。"""

from types import SimpleNamespace
from unittest.mock import MagicMock
import pytest

from app.core.script_test_executor import ScriptTestExecutor
from app.core.web.web_driver import WebDriver
from app.core.web.web_executor import WebActionExecutor, build_playwright_selector
from app.services.appium_script_service import is_executable_script_metadata
from app.services.playwright_script_service import (
    PLAYWRIGHT_SCRIPT_FORMAT_VERSION,
    PlaywrightScriptService,
)


def test_playwright_selector_conversion():
    assert build_playwright_selector("css", '[data-testid="login"]') == '[data-testid="login"]'
    assert build_playwright_selector("xpath", '//button[text()="登录"]') == 'xpath=//button[text()="登录"]'
    assert build_playwright_selector("id", "user-name") == '[id="user-name"]'
    assert build_playwright_selector("name", "email") == '[name="email"]'
    with pytest.raises(ValueError):
        build_playwright_selector("accessibility_id", "login_btn")


def test_web_driver_context_options_desktop_and_mobile_h5():
    desktop_drv = WebDriver(
        device={
            "id": 10,
            "name": "Chrome-Desktop",
            "appium_server_url": "ws://playwright-server:3000/",
            "browser_config": {"browser": "chromium", "viewport": {"width": 1440, "height": 900}},
        },
        app_info={"entry_url": "https://staging.example.com"},
    )
    assert desktop_drv._resolve_ws_endpoint() == "ws://playwright-server:3000/"
    desktop_opts = desktop_drv._build_context_options()
    assert desktop_opts["viewport"] == {"width": 1440, "height": 900}
    assert "is_mobile" not in desktop_opts

    h5_drv = WebDriver(
        device={
            "id": 11,
            "name": "Chrome-H5",
            "appium_server_url": "local",
            "browser_config": {
                "browser": "chromium",
                "is_mobile": True,
                "viewport": {"width": 390, "height": 844},
                "user_agent": "MobileSafari",
            },
        },
        app_info={"entry_url": "https://m.example.com"},
    )
    h5_opts = h5_drv._build_context_options()
    assert h5_opts["is_mobile"] is True
    assert h5_opts["has_touch"] is True
    assert h5_opts["viewport"] == {"width": 390, "height": 844}
    assert h5_opts["user_agent"] == "MobileSafari"


def test_web_action_executor_actions_and_uniqueness_guard():
    fake_page = MagicMock()
    fake_page.url = "https://staging.example.com/login"

    # 单一可见元素
    single_target = MagicMock()
    single_target.is_visible.return_value = True
    single_locator = MagicMock()
    single_locator.count.return_value = 1
    single_locator.nth.return_value = single_target
    fake_page.locator.return_value = single_locator

    fake_driver = MagicMock()
    fake_driver.page = fake_page
    fake_driver.active_frame_selector = None

    recorded = []
    executor = WebActionExecutor(fake_driver, action_recorder=recorded.append)

    assert executor.execute(
        {
            "status": "ready",
            "action": "input",
            "locator": {"strategy": "id", "value": "username"},
            "text": "tester",
        }
    ) is True
    single_target.fill.assert_called_once_with("tester", timeout=10000)

    assert executor.execute(
        {
            "status": "ready",
            "action": "press_key",
            "key": "Enter",
        }
    ) is True
    fake_page.keyboard.press.assert_called_once_with("Enter")
    assert len(recorded) == 2
    assert recorded[0]["context_type"] == "web"

    # 多个可见元素时拒绝执行
    dup_locator = MagicMock()
    dup_locator.count.return_value = 2
    dup_locator.nth.return_value = single_target
    fake_page.locator.return_value = dup_locator
    with pytest.raises(ValueError, match="命中 2 个可见元素"):
        executor.execute(
            {
                "status": "ready",
                "action": "click",
                "locator": {"strategy": "css", "value": "button"},
            }
        )


def test_playwright_script_service_renders_valid_python_and_metadata():
    trace = [
        {
            "phase": "main",
            "step_order": 1,
            "step_action": "输入账号并登录",
            "expected_result": "进入首页",
            "action": {
                "action": "input",
                "locator": {"strategy": "css", "value": '[data-testid="user"]'},
                "text": "alice",
            },
        },
        {
            "phase": "main",
            "step_order": 1,
            "step_action": "输入账号并登录",
            "expected_result": "进入首页",
            "action": {
                "action": "click",
                "locator": {"strategy": "css", "value": '[data-testid="submit"]'},
            },
        },
    ]
    script_code = PlaywrightScriptService.render_script(
        case_id=42,
        case_title="Web 登录冒烟",
        entry_url="https://staging.example.com/login",
        browser_config={"browser": "chromium", "viewport": {"width": 1440, "height": 900}},
        ws_endpoint="ws://playwright-server:3000/",
        action_trace=trace,
    )
    # 确认渲染出的独立 pytest 脚本语法完全合法
    compile(script_code, "test_case_42_web.py", "exec")
    assert "WEB_RUNTIME_JSON" in script_code
    assert "sync_playwright" in script_code
    assert "https://staging.example.com/login" in script_code

    # 确认元数据通过通用可执行脚本白名单
    meta = {
        "key": "playwright_scripts/case_42/web_english/test_case_42_web_english.py",
        "execution_id": 1001,
        "format_version": PLAYWRIGHT_SCRIPT_FORMAT_VERSION,
        "framework": "pytest",
        "locator_only": True,
        "platform": "web",
        "engine": "playwright",
        "language": "english",
    }
    assert is_executable_script_metadata(meta) is True


def test_script_test_executor_runtime_overrides_for_web():
    item = SimpleNamespace(
        device=SimpleNamespace(
            id=99,
            name="Web-Chrome-1",
            udid="web-chromium-abc",
            platform=SimpleNamespace(value="web"),
            os_version="chromium",
            appium_server_url="ws://playwright-server:3000/",
            browser_config={"browser": "chromium", "headless": True},
        ),
        execution=SimpleNamespace(
            android_version=None,
            ios_version=None,
            web_version=SimpleNamespace(bundle_id="https://staging.example.com"),
        ),
    )
    overrides = ScriptTestExecutor._runtime_overrides(item)
    assert overrides["entry_url"] == "https://staging.example.com"
    assert overrides["ws_endpoint"] == "ws://playwright-server:3000/"
    assert overrides["browser_config"]["browser"] == "chromium"
