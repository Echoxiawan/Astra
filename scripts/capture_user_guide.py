"""用演示数据自动生成 Astra 用户手册截图。

依赖：
    python3 -m pip install playwright
    python3 -m playwright install chromium

使用：
    cd frontend && npm run build
    ../.venv/bin/python ../scripts/capture_user_guide.py

脚本不会连接 Astra 后端，所有 /api/** 请求都由 demo_fixtures.py 返回。
截图前会扫描页面可见文本，发现公司标识、私网地址、手机号或密钥模式时直接失败。
"""
from __future__ import annotations

import json
import os
import re
import sys
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from demo_fixtures import (
    APPS,
    CASES,
    DEVICES,
    EXECUTIONS,
    LOGS,
    PLAN_EXECUTIONS,
    PLANS,
    SERVERS,
    SETTINGS,
    SUITES,
    WORKER_STATUS,
    response_for,
)

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DIST_DIR = PROJECT_ROOT / "frontend" / "dist"
OUTPUT_DIR = PROJECT_ROOT / "docs" / "user-guide-assets"
VIEWPORT = {"width": 1920, "height": 1080}

# 这些模式一旦出现在页面可见文本中，宁可失败也不生成可能泄密的截图。
FORBIDDEN_TEXT = [
    re.compile(r"aiappuim", re.I),
    re.compile(r"aicai", re.I),
    re.compile(r"alsahm", re.I),
    re.compile(r"vcfc", re.I),
    re.compile(r"\bsahm\b", re.I),
    re.compile(r"刘云"),
    re.compile(r"Yun Liu", re.I),
    re.compile(r"\b(?:10|192\.168|172\.(?:1[6-9]|2\d|3[01]))\.\d{1,3}\.\d{1,3}\b"),
    re.compile(r"\bsk-[A-Za-z0-9]{16,}\b"),
    re.compile(r"\bLTAI[0-9A-Za-z]{12,}\b"),
    re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
    re.compile(r"\b1[3-9]\d{9}\b"),
    re.compile(r"\b[0-9a-f]{40}\b", re.I),
]

ALLOWED_EMAIL_DOMAINS = ("example.com", "example.invalid", "localhost")


SHOTS = [
    ("00-login", "/login", ".modern-login", "login"),
    ("01-device-list", "/devices", ".el-table__row", "app"),
    ("02-device-groups", "/device-groups", ".el-table__row", "app"),
    ("03-device-tags", "/device-tags", ".el-table__row", "app"),
    ("04-appium-servers", "/appium-servers", ".el-table__row", "app"),
    ("05-app-list", "/apps", ".el-table__row", "app"),
    ("06-module-list", "/modules", ".el-table__row", "app"),
    ("07-test-case-list", "/test-cases", ".el-table__row", "app"),
    ("08-test-case-editor", "/test-cases/new?app_id=1", ".test-case-editor", "app"),
    ("09-test-suites", "/test-suites", ".el-table__row", "app"),
    ("10-test-plans", "/test-plans", ".el-table__row", "app"),
    ("11-plan-executions", "/plan-executions", ".el-table__row", "app"),
    ("12-executions", "/executions", ".el-table__row", "app"),
    ("13-reports", "/reports", ".report-matrix", "app"),
    ("14-settings", "/settings", ".settings-section", "app"),
    ("15-worker-monitor", "/monitor", ".summary-cards", "app"),
    ("16-operation-logs", "/operation-logs", ".el-table__row", "app"),
]


class SPAHandler(SimpleHTTPRequestHandler):
    """静态托管 frontend/dist，未知路径回退到 index.html。"""

    def do_GET(self):  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path.startswith("/api/"):
            self.send_error(404)
            return
        target = self.translate_path(self.path)
        if not os.path.isfile(target):
            self.path = "/index.html"
        return super().do_GET()

    def log_message(self, format, *args):  # noqa: A003
        return


def start_static_server():
    if not (DIST_DIR / "index.html").exists():
        raise SystemExit(
            "未找到 frontend/dist/index.html。请先执行：cd frontend && npm run build"
        )
    handler = partial(SPAHandler, directory=str(DIST_DIR))
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, f"http://127.0.0.1:{server.server_port}"


def assert_fixtures_safe() -> None:
    payload = json.dumps(
        {
            "devices": DEVICES,
            "apps": APPS,
            "cases": CASES,
            "servers": SERVERS,
            "plans": PLANS,
            "plan_executions": PLAN_EXECUTIONS,
            "executions": EXECUTIONS,
            "settings": SETTINGS,
            "logs": LOGS,
            "worker_status": WORKER_STATUS,
            "suites": SUITES,
        },
        ensure_ascii=False,
    )
    for pattern in FORBIDDEN_TEXT:
        match = pattern.search(payload)
        if match:
            raise SystemExit(f"演示数据包含禁止内容：{match.group(0)!r}")


def assert_page_safe(page) -> None:
    text = page.locator("body").inner_text()
    raw_key = re.search(
        r"\b(?:testCase|testPlan|testSuite|execution|executionRecord|executionDetail|"
        r"common|device|app|module|report|settings|workerMonitor|operationLog|login|nav)\.[A-Za-z][A-Za-z0-9_]*\b",
        text,
    )
    if raw_key:
        raise RuntimeError(f"页面存在未翻译的 i18n key：{raw_key.group(0)!r} ({page.url})")
    for pattern in FORBIDDEN_TEXT:
        match = pattern.search(text)
        if match:
            raise RuntimeError(f"页面包含禁止内容：{match.group(0)!r} ({page.url})")
    for email in re.findall(r"[A-Za-z0-9._%+-]+@([A-Za-z0-9.-]+\.[A-Za-z]{2,})", text):
        if email.lower() not in ALLOWED_EMAIL_DOMAINS:
            raise RuntimeError(f"页面包含非演示邮箱域名：{email!r} ({page.url})")


def fulfill(route, path: str) -> None:
    data = response_for(path, route.request.method)
    if data is None:
        print(f"  [mock] 未覆盖接口：{route.request.method} {path}")
        data = {}
    route.fulfill(
        status=200,
        content_type="application/json; charset=utf-8",
        body=json.dumps(data, ensure_ascii=False),
    )


def install_demo_context(context, base_url: str) -> None:
    context.add_init_script(
        """
        localStorage.setItem('token', 'demo-token');
        localStorage.setItem('username', 'demo-user');
        localStorage.setItem('tokenExpires', String(Date.now() + 8 * 60 * 60 * 1000));

        class DemoWebSocket {
          static CONNECTING = 0;
          static OPEN = 1;
          static CLOSING = 2;
          static CLOSED = 3;
          constructor(url) {
            this.url = url;
            this.readyState = DemoWebSocket.OPEN;
            this.onopen = null;
            this.onmessage = null;
            this.onerror = null;
            this.onclose = null;
            setTimeout(() => {
              if (this.onopen) this.onopen({ type: 'open' });
            }, 0);
          }
          send() {}
          addEventListener(type, callback) {
            this['on' + type] = callback;
          }
          removeEventListener() {}
          close() {
            this.readyState = DemoWebSocket.CLOSED;
            if (this.onclose) this.onclose({ type: 'close' });
          }
        }
        window.WebSocket = DemoWebSocket;
        """
    )


def capture() -> None:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise SystemExit(
            "未安装 Playwright。请执行：python3 -m pip install playwright && "
            "python3 -m playwright install chromium"
        ) from exc

    assert_fixtures_safe()
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    server, base_url = start_static_server()
    print(f"演示站点：{base_url}")

    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            login_context = browser.new_context(viewport=VIEWPORT, device_scale_factor=1)
            app_context = browser.new_context(viewport=VIEWPORT, device_scale_factor=1)
            install_demo_context(app_context, base_url)

            for name, path, selector, mode in SHOTS:
                context = login_context if mode == "login" else app_context
                page = context.new_page()
                if mode == "app":
                    page.route("**/api/**", lambda route: fulfill(route, urlparse(route.request.url).path))
                try:
                    page.goto(f"{base_url}{path}", wait_until="domcontentloaded", timeout=30000)
                    try:
                        page.wait_for_selector(selector, timeout=12000)
                    except Exception:
                        print(f"  [warn] {name}: 未等到 {selector}，继续截图")
                    page.wait_for_timeout(800)
                    assert_page_safe(page)
                    target = OUTPUT_DIR / f"{name}.png"
                    page.screenshot(path=str(target), full_page=(name == "13-reports"))
                    print(f"  [ok] {target.relative_to(PROJECT_ROOT)}")
                finally:
                    page.close()

            browser.close()
    finally:
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    try:
        capture()
    except Exception as exc:
        print(f"截图失败：{exc}", file=sys.stderr)
        raise
