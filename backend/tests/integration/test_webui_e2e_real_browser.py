"""真实浏览器端到端集成测试（Live Chromium + 本地 HTTP 服务 + 真实编译脚本子进程回放）。

验证范围：
1. 真实 WebDriver 启动 Chromium（Desktop & Mobile H5 Emulation）；
2. 真实在页面内执行 PLAYWRIGHT_DOM_SNAPSHOT_JS 与 APPIUM_DOM_SNAPSHOT_JS（含隐藏元素过滤、Shadow DOM 穿透、同源 iframe 穿透）；
3. 真实 dom_validator 校验 AI 动作与真实 DOM XML 证据链；
4. 真实 WebActionExecutor 执行 input / select / click / iframe 操作 / 多 Tab 自动切换 / screenshot；
5. 真实 storage_state 导出与跨 BrowserContext 免登录复用；
6. 真实 PlaywrightScriptService 将录制轨迹编译为独立 pytest 脚本，并在子进程执行 pytest 零 AI 回归通过。
"""

import http.server
import json
import os
import socketserver
import subprocess
import sys
import tempfile
import threading
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from app.core.web.dom_snapshot import (
    APPIUM_DOM_SNAPSHOT_JS,
    is_web_snapshot_xml,
    parse_web_snapshot_meta,
)
from app.core.web.dom_validator import validate_web_actions
from app.core.web.web_driver import WebDriver
from app.core.web.web_executor import WebActionExecutor
from app.services.playwright_script_service import PlaywrightScriptService


LOGIN_HTML = """<!DOCTYPE html>
<html lang="zh-CN">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1.0"><title>Astra Demo 登录</title></head>
<body>
  <h1>Astra Demo Portal</h1>
  <div id="secret-hidden" style="display:none"><button id="hidden-btn">不可见按钮</button></div>
  <form id="login-form" onsubmit="event.preventDefault(); doLogin();">
    <input id="username" data-testid="input-user" name="user" placeholder="请输入账号" />
    <input id="password" data-testid="input-pwd" type="password" placeholder="请输入密码" />
    <select id="role-select" data-testid="select-role">
      <option value="qa">测试工程师</option>
      <option value="dev">开发工程师</option>
    </select>
    <button id="btn-login" data-testid="btn-login" type="submit">立即登录</button>
  </form>
  <div id="shadow-host"></div>
  <script>
    const host = document.getElementById('shadow-host');
    const root = host.attachShadow({ mode: 'open' });
    root.innerHTML = '<button data-testid="shadow-help">帮助中心</button>';

    function doLogin() {
      const user = document.getElementById('username').value;
      const role = document.getElementById('role-select').value;
      document.cookie = 'astra_session=' + encodeURIComponent(user + ':' + role) + '; path=/';
      localStorage.setItem('astra_user', user);
      window.location.href = '/dashboard';
    }
  </script>
</body>
</html>
"""

DASHBOARD_HTML = """<!DOCTYPE html>
<html lang="zh-CN">
<head><meta charset="utf-8"><title>Astra 控制台</title></head>
<body>
  <h2 id="welcome-banner"></h2>
  <a id="open-detail" data-testid="open-detail" href="/detail" target="_blank">查看详情</a>
  <iframe id="order-frame" src="/iframe-panel" width="400" height="220"></iframe>
  <script>
    const m = document.cookie.match(/astra_session=([^;]+)/);
    if (!m) {
      window.location.href = '/login';
    } else {
      document.getElementById('welcome-banner').textContent = '欢迎, ' + decodeURIComponent(m[1]);
    }
  </script>
</body>
</html>
"""

IFRAME_HTML = """<!DOCTYPE html>
<html lang="zh-CN">
<head><meta charset="utf-8"><title>订单子面板</title></head>
<body>
  <input id="order-note" data-testid="order-note" placeholder="输入备注" />
  <button id="btn-save-order" data-testid="btn-save-order" onclick="saveNote()">保存备注</button>
  <div id="order-status">待保存</div>
  <script>
    function saveNote() {
      const v = document.getElementById('order-note').value;
      document.getElementById('order-status').textContent = '已保存:' + v;
    }
  </script>
</body>
</html>
"""

DETAIL_HTML = """<!DOCTYPE html>
<html lang="zh-CN">
<head><meta charset="utf-8"><title>订单详情页</title></head>
<body>
  <h3 id="detail-heading">订单详情已打开</h3>
</body>
</html>
"""


class _DemoHandler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        routes = {
            "/login": LOGIN_HTML,
            "/dashboard": DASHBOARD_HTML,
            "/iframe-panel": IFRAME_HTML,
            "/detail": DETAIL_HTML,
        }
        body = routes.get(self.path.split("?")[0])
        if body is None:
            self.send_response(404)
            self.end_headers()
            return
        data = body.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, format, *args):
        pass


@pytest.fixture(scope="module")
def demo_server_url():
    class ReusableTCPServer(socketserver.TCPServer):
        allow_reuse_address = True

    server = ReusableTCPServer(("127.0.0.1", 0), _DemoHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.shutdown()
        server.server_close()


def _resolve_browser_config(*, is_mobile: bool = False) -> dict:
    cfg = {
        "browser": "chromium",
        "headless": True,
        "viewport": {"width": 390, "height": 844} if is_mobile else {"width": 1280, "height": 800},
        "is_mobile": is_mobile,
        "has_touch": is_mobile,
    }
    chrome_mac = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
    if os.path.exists(chrome_mac):
        cfg["executable_path"] = chrome_mac
    return cfg


def test_webui_full_e2e_live_browser_and_compiled_script_playback(demo_server_url, tmp_path):
    """端到端跑通：真实浏览器 -> 真实 DOM XML 快照 -> 防幻觉校验 -> 真实交互 -> storage_state 复用 -> 编译独立 pytest 脚本并子进程真跑通过。"""
    browser_cfg = _resolve_browser_config(is_mobile=False)
    driver = WebDriver(
        device={"id": 1, "name": "Live-Chrome", "browser_config": browser_cfg},
        app_info={"name": "DemoPortal", "entry_url": f"{demo_server_url}/login"},
    )
    recorded_trace = []

    try:
        driver.start_session(entry_url=f"{demo_server_url}/login")
        snap = driver.wait_for_page_ready(purpose="登录页就绪")

        # 1. 验证真实 Chromium 产出的精简 XML 快照
        assert is_web_snapshot_xml(snap)
        meta = parse_web_snapshot_meta(snap)
        assert meta["ready_state"] == "complete"
        assert meta["loading"] is False
        assert meta["interactive_count"] >= 4
        # 隐藏节点被过滤，开放 Shadow DOM 节点被穿透采集
        assert "hidden-btn" not in snap
        assert "shadow-help" in snap
        ET.fromstring(snap)  # 确认严格良构 XML

        # 2. 顺便验证 App+H5 使用的 APPIUM_DOM_SNAPSHOT_JS 包装函数在真实内核中无语法/运行错误
        appium_snap = driver.page.evaluate(
            "(fnBody) => (new Function(fnBody))()",
            APPIUM_DOM_SNAPSHOT_JS,
        )
        assert is_web_snapshot_xml(appium_snap)
        assert "btn-login" in appium_snap

        # 3. 真实执行器 + 真实防幻觉校验驱动登录流程
        step_ctx = {"phase": "main", "step_order": 1, "step_action": "输入账号选择角色并登录"}

        def record_action(act):
            recorded_trace.append({**step_ctx, "action": act})

        executor = WebActionExecutor(driver, action_recorder=record_action)

        login_actions = [
            {
                "status": "ready",
                "action": "input",
                "anchor": "input-user",
                "locator": {"strategy": "css", "value": '[data-testid="input-user"]'},
                "text": "alice",
            },
            {
                "status": "ready",
                "action": "input",
                "anchor": "input-pwd",
                "locator": {"strategy": "css", "value": '[data-testid="input-pwd"]'},
                "text": "secret123",
            },
            {
                "status": "ready",
                "action": "select",
                "anchor": "select-role",
                "locator": {"strategy": "css", "value": '[data-testid="select-role"]'},
                "select_value": "测试工程师",
            },
            {
                "status": "ready",
                "action": "click",
                "anchor": "btn-login",
                "locator": {"strategy": "css", "value": '[data-testid="btn-login"]'},
            },
        ]
        for act in login_actions:
            validate_web_actions(act, page_source=snap, is_webview=False)
            assert executor.execute(act) is True

        # 4. 验证成功跳转控制台，并验证同源 iframe 穿透采样 + 执行
        driver.page.wait_for_url(f"{demo_server_url}/dashboard", timeout=10000)
        dash_snap = driver.wait_for_page_ready(purpose="控制台就绪")
        assert "欢迎, alice:qa" in dash_snap
        assert 'frame-selector="iframe#order-frame"' in dash_snap
        assert "order-note" in dash_snap

        step_ctx = {"phase": "main", "step_order": 2, "step_action": "在订单子面板填写备注并保存"}
        iframe_actions = [
            {
                "status": "ready",
                "action": "input",
                "anchor": "order-note",
                "frame_selector": "iframe#order-frame",
                "locator": {"strategy": "css", "value": '[data-testid="order-note"]'},
                "text": "加急发货",
            },
            {
                "status": "ready",
                "action": "click",
                "anchor": "btn-save-order",
                "frame_selector": "iframe#order-frame",
                "locator": {"strategy": "css", "value": '[data-testid="btn-save-order"]'},
            },
        ]
        for act in iframe_actions:
            validate_web_actions(act, page_source=dash_snap, is_webview=False)
            assert executor.execute(act) is True

        after_iframe_snap = driver.get_page_source()
        assert "已保存:加急发货" in after_iframe_snap

        # 5. 验证真实截图字节输出（供 AssertionExecutor 复用）
        png_bytes = driver.get_screenshot_as_bytes()
        assert png_bytes.startswith(b"\x89PNG")
        assert len(png_bytes) > 2000

        # 6. 验证新开 Tab 自动切换与切回
        step_ctx = {"phase": "main", "step_order": 3, "step_action": "打开详情新标签页再切回"}
        open_tab_act = {
            "status": "ready",
            "action": "click",
            "anchor": "open-detail",
            "locator": {"strategy": "css", "value": '[data-testid="open-detail"]'},
        }
        validate_web_actions(open_tab_act, page_source=after_iframe_snap, is_webview=False)
        executor.execute(open_tab_act)
        assert "/detail" in driver.page.url
        assert "订单详情已打开" in driver.wait_for_page_ready(purpose="详情页就绪")

        executor.execute({"status": "ready", "action": "switch_tab", "tab_index": 0})
        assert "/dashboard" in driver.page.url

        # 7. 验证套件级登录态 storage_state 导出
        state_file = tmp_path / "suite_state.json"
        driver.export_storage_state(str(state_file))
        assert state_file.exists()
    finally:
        driver.stop_session()

    # 8. 全新 BrowserContext 加载 storage_state，免登录直达 /dashboard
    driver2 = WebDriver(
        device={"id": 2, "name": "Live-Chrome-Reuse", "browser_config": browser_cfg},
        app_info={"name": "DemoPortal"},
    )
    try:
        loaded_state = WebDriver.load_storage_state(str(state_file))
        assert loaded_state is not None
        driver2.start_session(
            entry_url=f"{demo_server_url}/dashboard",
            storage_state=loaded_state,
        )
        reused_snap = driver2.wait_for_page_ready(purpose="免登录控制台")
        assert "/dashboard" in driver2.page.url
        assert "欢迎, alice:qa" in reused_snap
    finally:
        driver2.stop_session()

    # 9. 编译真实录制轨迹 -> 写入独立 pytest 文件 -> 真实子进程 pytest 零 AI 回归通过！
    script_text = PlaywrightScriptService.render_script(
        case_id=999,
        case_title="Live E2E 回归用例",
        entry_url=f"{demo_server_url}/login",
        browser_config=browser_cfg,
        ws_endpoint="",
        action_trace=recorded_trace,
    )
    script_path = tmp_path / "test_case_999_web.py"
    script_path.write_text(script_text, encoding="utf-8")

    env = os.environ.copy()
    env["WEB_RUNTIME_JSON"] = json.dumps(
        {
            "entry_url": f"{demo_server_url}/login",
            "ws_endpoint": "",
            "browser_config": browser_cfg,
        },
        ensure_ascii=False,
    )
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", str(script_path), "-q", "-s"],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode == 0, f"独立脚本子进程回放失败:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    assert "1 passed" in proc.stdout


def test_webui_mobile_h5_emulation_real_browser(demo_server_url):
    """验证 Mobile H5 视口模拟在真实 Chromium 中生效（视口宽度 390 + Touch 支持）。"""
    driver = WebDriver(
        device={
            "id": 3,
            "name": "Mobile-H5-Slot",
            "browser_config": _resolve_browser_config(is_mobile=True),
        },
        app_info={"name": "MobileH5", "entry_url": f"{demo_server_url}/login"},
    )
    try:
        driver.start_session(entry_url=f"{demo_server_url}/login")
        metrics = driver.page.evaluate(
            "() => ({ width: window.innerWidth, height: window.innerHeight, touch: 'ontouchstart' in window })"
        )
        assert metrics["width"] == 390
        assert metrics["height"] == 844
        assert metrics["touch"] is True
    finally:
        driver.stop_session()
