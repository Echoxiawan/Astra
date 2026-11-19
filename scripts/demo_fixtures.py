"""用户手册截图使用的纯演示数据。

所有设备、应用、账号、地址和时间均为虚构值。禁止把公司环境数据加入本文件。
"""
from __future__ import annotations

import re
from typing import Any, Optional

ISO = "2026-11-18T10:00:00"
DEMO_IP = "192.0.2.10"

DEVICES = [
    {
        "id": 1,
        "name": "Pixel 8 Demo",
        "platform": "android",
        "udid": "demo-android-001",
        "appium_server_url": f"http://{DEMO_IP}:4723",
        "os_version": "14",
        "group_id": 1,
        "status": "online",
        "busy": False,
        "created_at": ISO,
        "updated_at": ISO,
        "group": {"id": 1, "name": "演示设备组", "description": "用于用户手册截图"},
        "tags": [
            {"id": 1, "name": "冒烟", "color": "#409EFF", "device_count": 2},
            {"id": 2, "name": "Android", "color": "#67C23A", "device_count": 1},
        ],
    },
    {
        "id": 2,
        "name": "iPhone 15 Demo",
        "platform": "ios",
        "udid": "demo-ios-001",
        "appium_server_url": f"http://{DEMO_IP}:4723",
        "os_version": "17.5",
        "group_id": 1,
        "status": "online",
        "busy": True,
        "created_at": ISO,
        "updated_at": ISO,
        "group": {"id": 1, "name": "演示设备组", "description": "用于用户手册截图"},
        "tags": [
            {"id": 1, "name": "冒烟", "color": "#409EFF", "device_count": 2},
            {"id": 3, "name": "iOS", "color": "#909399", "device_count": 1},
        ],
    },
    {
        "id": 3,
        "name": "Android 备用机",
        "platform": "android",
        "udid": "demo-android-002",
        "appium_server_url": f"http://{DEMO_IP}:4723",
        "os_version": "13",
        "group_id": 2,
        "status": "offline",
        "busy": False,
        "created_at": ISO,
        "updated_at": ISO,
        "group": {"id": 2, "name": "备用设备", "description": ""},
        "tags": [],
    },
]

GROUPS = {
    "items": [
        {"id": 1, "name": "演示设备组", "description": "用户手册截图专用", "created_at": ISO, "updated_at": ISO},
        {"id": 2, "name": "备用设备", "description": "离线设备示例", "created_at": ISO, "updated_at": ISO},
    ],
    "total": 2,
}

TAGS = {
    "items": [
        {"id": 1, "name": "冒烟", "color": "#409EFF", "description": "冒烟测试设备", "device_count": 2, "created_at": ISO, "updated_at": ISO},
        {"id": 2, "name": "Android", "color": "#67C23A", "description": "", "device_count": 1, "created_at": ISO, "updated_at": ISO},
        {"id": 3, "name": "iOS", "color": "#909399", "description": "", "device_count": 1, "created_at": ISO, "updated_at": ISO},
    ],
    "total": 3,
}

SERVERS = [
    {
        "id": 1,
        "name": "demo-mac-01",
        "url": f"http://{DEMO_IP}:4723",
        "description": "演示设备宿主机",
        "status": "online",
        "last_heartbeat": ISO,
        "xcode_org_id": None,
        "xcode_signing_id": "Apple Development",
        "keychain_password": None,
        "xcode_configured": False,
        "keychain_password_configured": False,
        "created_at": ISO,
        "updated_at": ISO,
    },
    {
        "id": 2,
        "name": "demo-mac-02",
        "url": f"http://{DEMO_IP}:4724",
        "description": "备用设备宿主机",
        "status": "offline",
        "last_heartbeat": "2026-11-17T18:00:00",
        "xcode_org_id": "ABCDE12345",
        "xcode_signing_id": "Apple Development",
        "keychain_password": None,
        "xcode_configured": True,
        "keychain_password_configured": True,
        "created_at": ISO,
        "updated_at": ISO,
    },
]

APPS = {
    "items": [
        {
            "id": 1,
            "name": "Demo Shop",
            "description": "演示电商应用",
            "icon_url": None,
            "precondition_config": {"android": {"steps": []}, "ios": {"steps": []}},
            "created_at": ISO,
            "updated_at": ISO,
        },
        {
            "id": 2,
            "name": "Demo Wallet",
            "description": "演示钱包应用",
            "icon_url": None,
            "precondition_config": {"android": {"steps": []}, "ios": {"steps": []}},
            "created_at": ISO,
            "updated_at": ISO,
        },
    ],
    "total": 2,
}

VERSIONS = {
    1: {
        "items": [
            {"id": 1, "app_id": 1, "platform": "android", "version_name": "1.0.0", "version_code": "100", "bundle_id": "com.example.demoshop", "install_url": "https://example.invalid/demo-shop.apk", "created_at": ISO, "updated_at": ISO},
            {"id": 2, "app_id": 1, "platform": "ios", "version_name": "1.0.0", "version_code": "100", "bundle_id": "com.example.demoshop", "install_url": "https://example.invalid/demo-shop.ipa", "created_at": ISO, "updated_at": ISO},
        ],
        "total": 2,
    },
    2: {
        "items": [
            {"id": 3, "app_id": 2, "platform": "android", "version_name": "2.1.0", "version_code": "210", "bundle_id": "com.example.demowallet", "install_url": "https://example.invalid/demo-wallet.apk", "created_at": ISO, "updated_at": ISO},
        ],
        "total": 1,
    },
}

MODULE_TREE = [
    {
        "id": 1,
        "app_id": 1,
        "name": "登录",
        "code": "auth",
        "description": "登录与账号",
        "parent_id": None,
        "sort_order": 1,
        "children": [],
        "created_at": ISO,
        "updated_at": ISO,
    },
    {
        "id": 2,
        "app_id": 1,
        "name": "商品",
        "code": "catalog",
        "description": "商品浏览与搜索",
        "parent_id": None,
        "sort_order": 2,
        "children": [
            {"id": 3, "app_id": 1, "name": "搜索", "code": "catalog.search", "description": "", "parent_id": 2, "sort_order": 1, "children": [], "created_at": ISO, "updated_at": ISO},
            {"id": 4, "app_id": 1, "name": "商品详情", "code": "catalog.detail", "description": "", "parent_id": 2, "sort_order": 2, "children": [], "created_at": ISO, "updated_at": ISO},
        ],
        "created_at": ISO,
        "updated_at": ISO,
    },
    {
        "id": 5,
        "app_id": 1,
        "name": "订单",
        "code": "orders",
        "description": "购物车与订单",
        "parent_id": None,
        "sort_order": 3,
        "children": [],
        "created_at": ISO,
        "updated_at": ISO,
    },
]

MODULES = {
    "items": [
        {"id": 1, "app_id": 1, "name": "登录", "code": "auth", "description": "登录与账号", "parent_id": None, "sort_order": 1, "created_at": ISO, "updated_at": ISO},
        {"id": 2, "app_id": 1, "name": "商品", "code": "catalog", "description": "商品浏览与搜索", "parent_id": None, "sort_order": 2, "created_at": ISO, "updated_at": ISO},
        {"id": 3, "app_id": 1, "name": "搜索", "code": "catalog.search", "description": "", "parent_id": 2, "sort_order": 1, "created_at": ISO, "updated_at": ISO},
        {"id": 4, "app_id": 1, "name": "商品详情", "code": "catalog.detail", "description": "", "parent_id": 2, "sort_order": 2, "created_at": ISO, "updated_at": ISO},
        {"id": 5, "app_id": 1, "name": "订单", "code": "orders", "description": "购物车与订单", "parent_id": None, "sort_order": 3, "created_at": ISO, "updated_at": ISO},
    ],
    "total": 5,
}

SCRIPT_META = {
    "android:english": {
        "url": "https://example.invalid/scripts/case_1_android_english.py",
        "key": "demo/appium_scripts/case_1/android/english/demo.py",
        "platform": "android",
        "language": "english",
        "execution_id": 1,
        "generated_at": ISO,
        "format_version": 72,
        "template_version": 72,
        "framework": "pytest",
        "locator_only": True,
        "source": "generated",
        "system_preconditions": {},
    }
}

CASES = [
    {
        "id": 1,
        "title": "登录后浏览商品并加入购物车",
        "description": "演示完整业务链路",
        "app_id": 1,
        "module_id": 1,
        "priority": "P1",
        "status": "active",
        "preconditions": '[{"type":"action","content":"应用已完成安装并打开"}]',
        "postconditions": "",
        "tags": ["冒烟", "登录"],
        "created_by": "demo-user",
        "updated_by": "demo-user",
        "created_at": ISO,
        "updated_at": ISO,
        "module": {"id": 1, "name": "登录", "code": "auth"},
        "system_preconditions": {},
        "appium_scripts": SCRIPT_META,
        "steps": [
            {"id": 1, "test_case_id": 1, "step_order": 1, "action": "在用户名输入框输入「demo@example.com」", "expected_result": "输入框显示 demo@example.com", "expected_image_url": None, "test_data": None, "created_at": ISO, "updated_at": ISO},
            {"id": 2, "test_case_id": 1, "step_order": 2, "action": "在密码输入框输入「******」并点击登录", "expected_result": "进入首页", "expected_image_url": None, "test_data": None, "created_at": ISO, "updated_at": ISO},
            {"id": 3, "test_case_id": 1, "step_order": 3, "action": "点击「商品」标签", "expected_result": "显示商品列表", "expected_image_url": None, "test_data": None, "created_at": ISO, "updated_at": ISO},
            {"id": 4, "test_case_id": 1, "step_order": 4, "action": "点击第一个商品的「加入购物车」", "expected_result": "购物车数量变为 1", "expected_image_url": None, "test_data": None, "created_at": ISO, "updated_at": ISO},
        ],
    },
    {
        "id": 2,
        "title": "搜索商品并查看详情",
        "description": "搜索与详情页",
        "app_id": 1,
        "module_id": 3,
        "priority": "P2",
        "status": "active",
        "preconditions": "",
        "postconditions": "",
        "tags": ["搜索"],
        "created_by": "demo-user",
        "updated_by": "demo-user",
        "created_at": ISO,
        "updated_at": ISO,
        "module": {"id": 3, "name": "搜索", "code": "catalog.search"},
        "system_preconditions": {},
        "appium_scripts": {},
        "steps": [
            {"id": 5, "test_case_id": 2, "step_order": 1, "action": "点击搜索框并输入「无线耳机」", "expected_result": "显示搜索建议", "expected_image_url": None, "test_data": None, "created_at": ISO, "updated_at": ISO},
            {"id": 6, "test_case_id": 2, "step_order": 2, "action": "点击第一个搜索结果", "expected_result": "进入商品详情页", "expected_image_url": None, "test_data": None, "created_at": ISO, "updated_at": ISO},
        ],
    },
    {
        "id": 3,
        "title": "未登录用户点击结算",
        "description": "异常路径示例",
        "app_id": 1,
        "module_id": 5,
        "priority": "P2",
        "status": "draft",
        "preconditions": "",
        "postconditions": "",
        "tags": ["订单"],
        "created_by": "demo-user",
        "updated_by": "demo-user",
        "created_at": ISO,
        "updated_at": ISO,
        "module": {"id": 5, "name": "订单", "code": "orders"},
        "system_preconditions": {},
        "appium_scripts": {},
        "steps": [
            {"id": 7, "test_case_id": 3, "step_order": 1, "action": "点击「结算」", "expected_result": "提示请先登录", "expected_image_url": None, "test_data": None, "created_at": ISO, "updated_at": ISO},
        ],
    },
]

CASE_DETAIL = CASES[0]

SUITES = {
    "items": [
        {"id": 1, "app_id": 1, "name": "Demo 冒烟套件", "type": "smoke", "description": "覆盖登录、商品和订单主链路", "precondition_case_id": None, "skip_precondition_module_ids": [], "case_count": 3, "created_at": ISO, "updated_at": ISO},
        {"id": 2, "app_id": 1, "name": "Demo 回归套件", "type": "regression", "description": "每日回归用例集合", "precondition_case_id": 1, "skip_precondition_module_ids": [], "case_count": 2, "created_at": ISO, "updated_at": ISO},
    ],
    "total": 2,
}

SUITE_CASES = {
    "items": [
        {"id": 1, "title": "登录后浏览商品并加入购物车", "module": {"id": 1, "name": "登录"}, "priority": "P1", "tags": ["冒烟", "登录"], "status": "active", "has_script": True},
        {"id": 2, "title": "搜索商品并查看详情", "module": {"id": 3, "name": "搜索"}, "priority": "P2", "tags": ["搜索"], "status": "active", "has_script": False},
        {"id": 3, "title": "未登录用户点击结算", "module": {"id": 5, "name": "订单"}, "priority": "P2", "tags": ["订单"], "status": "draft", "has_script": False},
    ],
    "total": 3,
}

PLANS = {
    "items": [
        {"id": 1, "name": "Demo 每日回归", "description": "工作日 09:30 自动执行", "app_id": 1, "status": "ready", "trigger_type": "manual", "retry_count": 1, "timeout_minutes": 1440, "schedule_enabled": True, "schedule_cron": "30 9 * * 1-5", "created_by": "demo-user", "created_at": ISO, "updated_at": ISO, "android_version_name": "1.0.0", "ios_version_name": "1.0.0", "suite_count": 2, "case_count": 3, "device_count": 2, "current_execution_id": None},
        {"id": 2, "name": "Demo 发布前冒烟", "description": "发布前手动执行", "app_id": 1, "status": "completed", "trigger_type": "manual", "retry_count": 0, "timeout_minutes": 1440, "schedule_enabled": False, "schedule_cron": None, "created_by": "demo-user", "created_at": ISO, "updated_at": ISO, "android_version_name": "1.0.0", "ios_version_name": None, "suite_count": 1, "case_count": 2, "device_count": 1, "current_execution_id": None},
    ],
    "total": 2,
}

PLAN_EXECUTIONS = {
    "items": [
        {"id": 101, "test_plan_id": 1, "test_plan_name": "Demo 每日回归", "status": "completed", "trigger_type": "schedule", "execution_mode": "script", "total_cases": 3, "passed_cases": 3, "failed_cases": 0, "skipped_cases": 0, "total_devices": 2, "started_at": ISO, "finished_at": "2026-11-18T10:12:00", "created_by": "demo-user", "created_at": ISO},
        {"id": 100, "test_plan_id": 2, "test_plan_name": "Demo 发布前冒烟", "status": "failed", "trigger_type": "manual", "execution_mode": "ai", "total_cases": 3, "passed_cases": 2, "failed_cases": 1, "skipped_cases": 0, "total_devices": 1, "started_at": "2026-11-17T18:00:00", "finished_at": "2026-11-17T18:08:00", "created_by": "demo-user", "created_at": "2026-11-17T17:59:00"},
    ],
    "total": 2,
}

EXECUTIONS = {
    "items": [
        {"id": 201, "test_case_id": 1, "test_case_name": "登录后浏览商品并加入购物车", "execution_mode": "script", "trigger_type": "manual", "status": "success", "created_at": ISO, "started_at": ISO, "finished_at": "2026-11-18T10:04:00", "app_name": "Demo Shop", "app_language": "english", "execution_devices": [{"id": 301, "execution_id": 201, "device_id": 1, "device_name": "Pixel 8 Demo", "device_platform": "android", "status": "success"}, {"id": 302, "execution_id": 201, "device_id": 2, "device_name": "iPhone 15 Demo", "device_platform": "ios", "status": "success"}]},
        {"id": 200, "test_case_id": 2, "test_case_name": "搜索商品并查看详情", "execution_mode": "ai", "trigger_type": "manual", "status": "failed", "created_at": "2026-11-17T18:00:00", "started_at": "2026-11-17T18:00:00", "finished_at": "2026-11-17T18:03:00", "app_name": "Demo Shop", "app_language": "english", "execution_devices": [{"id": 303, "execution_id": 200, "device_id": 1, "device_name": "Pixel 8 Demo", "device_platform": "android", "status": "failed"}]},
        {"id": 199, "test_case_id": 3, "test_case_name": "未登录用户点击结算", "execution_mode": "ai", "trigger_type": "api", "status": "success", "created_at": "2026-11-17T16:00:00", "started_at": "2026-11-17T16:00:00", "finished_at": "2026-11-17T16:01:00", "app_name": "Demo Shop", "app_language": "english", "execution_devices": [{"id": 304, "execution_id": 199, "device_id": 2, "device_name": "iPhone 15 Demo", "device_platform": "ios", "status": "success"}]},
    ],
    "total": 3,
}

SETTINGS = {"feishu_notify_enabled": "0", "feishu_webhook": ""}

WORKER_STATUS = {
    "workers": {
        "celery@demo-worker-01": {
            "active_count": 1,
            "reserved_count": 2,
            "max_concurrency": 16,
            "active_tasks": [
                {"task_id": "demo-task-0001", "task_id_short": "demo-tas...", "task_name": "execute_test_on_device", "args": [301], "worker_pid": 41001, "running_seconds": 42, "running_minutes": 0.7, "execution_id": 201, "exec_device_id": 301, "device_name": "Pixel 8 Demo", "test_case_name": "登录后浏览商品并加入购物车"}
            ],
            "reserved_tasks": [
                {"task_id": "demo-task-0002", "task_name": "execute_test_on_device", "args": [302]},
                {"task_id": "demo-task-0003", "task_name": "download_package", "args": [2]},
            ],
        }
    },
    "workers_ok": True,
    "queues": {"celery": 0, "execution": 2, "download": 1},
    "queues_ok": True,
    "executions": {"ok": True, "pending": 2, "running": 1},
    "devices": {"ok": True, "total": 3, "online_idle": 1, "online_busy": 1, "offline": 1},
    "summary": {"total_active_tasks": 1, "total_queued": 3, "total_running_exec_devices": 1, "total_pending_exec_devices": 2},
    "generated_at": "2026-11-18 10:05:00",
}

LOGS = {
    "items": [
        {"id": 1, "username": "demo-user", "operation_type": "execute", "resource_type": "execution", "resource_id": 201, "description": "执行测试用例", "request_method": "POST", "request_path": "/api/executions", "request_body": {"test_case_id": 1, "device_ids": [1, 2]}, "client_ip": "192.0.2.20", "created_at": ISO},
        {"id": 2, "username": "demo-user", "operation_type": "update", "resource_type": "test_case", "resource_id": 1, "description": "更新测试用例", "request_method": "PUT", "request_path": "/api/test-cases/1", "request_body": {"title": "登录后浏览商品并加入购物车"}, "client_ip": "192.0.2.20", "created_at": "2026-11-17T17:00:00"},
        {"id": 3, "username": "demo-user", "operation_type": "login", "resource_type": "auth", "resource_id": None, "description": "用户登录", "request_method": "POST", "request_path": "/api/auth/login", "request_body": None, "client_ip": "192.0.2.20", "created_at": "2026-11-17T09:00:00"},
    ],
    "total": 3,
}

PLAN_EXEC_DETAIL = {
    **PLAN_EXECUTIONS["items"][0],
    "devices": [
        {"id": 1, "name": "Pixel 8 Demo", "platform": "android"},
        {"id": 2, "name": "iPhone 15 Demo", "platform": "ios"},
    ],
    "cases": [
        {"id": 1, "test_case_id": 1, "test_case_title": "登录后浏览商品并加入购物车", "module_name": "登录", "priority": "P1", "devices": {"1": {"status": "success"}, "2": {"status": "success"}}},
        {"id": 2, "test_case_id": 2, "test_case_title": "搜索商品并查看详情", "module_name": "搜索", "priority": "P2", "devices": {"1": {"status": "success"}, "2": {"status": "success"}}},
        {"id": 3, "test_case_id": 3, "test_case_title": "未登录用户点击结算", "module_name": "订单", "priority": "P2", "devices": {"1": {"status": "success"}, "2": {"status": "success"}}},
    ],
    "app_name": "Demo Shop",
    "app_language": "english",
    "android_version_name": "1.0.0",
    "ios_version_name": "1.0.0",
    "can_retry_all": False,
    "retryable_failed_count": 0,
}

MATRIX = {
    "execution_id": 101,
    "devices": [
        {"id": 1, "name": "Pixel 8 Demo", "platform": "android"},
        {"id": 2, "name": "iPhone 15 Demo", "platform": "ios"},
    ],
    "test_cases": [
        {
            "id": 1,
            "name": "登录后浏览商品并加入购物车",
            "rows": [
                {"step_id": 1, "step_order": 1, "step_text": "输入用户名", "results": [{"device_id": 1, "status": "passed", "screenshot_urls": []}, {"device_id": 2, "status": "passed", "screenshot_urls": []}]},
                {"step_id": 2, "step_order": 2, "step_text": "输入密码并登录", "results": [{"device_id": 1, "status": "passed", "screenshot_urls": []}, {"device_id": 2, "status": "passed", "screenshot_urls": []}]},
            ],
        }
    ],
}

SUMMARY = {
    "execution_id": 101,
    "total_steps": 2,
    "passed_steps": 2,
    "failed_steps": 0,
    "skipped_steps": 0,
    "pass_rate": 100.0,
    "device_stats": [
        {"device_id": 1, "device_name": "Pixel 8 Demo", "passed": 2, "failed": 0, "skipped": 0},
        {"device_id": 2, "device_name": "iPhone 15 Demo", "passed": 2, "failed": 0, "skipped": 0},
    ],
    "created_by": "demo-user",
}


def _case_detail(case_id: int) -> Optional[dict]:
    return next((case for case in CASES if case["id"] == case_id), None)


def response_for(path: str, method: str) -> Any:
    """按路径返回演示响应；未覆盖的接口返回 None。"""
    if path == "/api/auth/public-key":
        return {"public_key": "-----BEGIN PUBLIC KEY-----\nDEMO\n-----END PUBLIC KEY-----"}
    if path == "/api/auth/login" and method == "POST":
        return {"access_token": "demo-token", "token_type": "bearer", "username": "demo-user", "expires_in": 28800}
    if path == "/api/auth/logs":
        return LOGS
    if path == "/api/devices":
        return {"items": DEVICES, "total": len(DEVICES)}
    if re.fullmatch(r"/api/devices/\d+/wda-status", path):
        return {"applicable": True, "reachable": True, "online": True, "ready": True, "message": "WDA 已就绪"}
    if path == "/api/device-groups":
        return GROUPS
    if path == "/api/device-tags":
        return TAGS
    if path == "/api/appium-servers":
        return SERVERS
    if path == "/api/apps":
        return APPS
    match = re.fullmatch(r"/api/apps/(\d+)/versions", path)
    if match:
        return VERSIONS.get(int(match.group(1)), {"items": [], "total": 0})
    match = re.fullmatch(r"/api/apps/(\d+)/precondition-config", path)
    if match:
        return {"precondition_config": {"android": {"steps": []}, "ios": {"steps": []}}}
    if path == "/api/modules/tree":
        return MODULE_TREE
    if path == "/api/modules":
        return MODULES
    if path == "/api/test-cases":
        return {"items": CASES, "total": len(CASES)}
    match = re.fullmatch(r"/api/test-cases/(\d+)", path)
    if match and method == "GET":
        return _case_detail(int(match.group(1)))
    if path == "/api/test-suites":
        return SUITES
    match = re.fullmatch(r"/api/test-suites/(\d+)/cases", path)
    if match:
        return SUITE_CASES
    if path == "/api/test-plans":
        return PLANS
    if path == "/api/test-plans/executions":
        return PLAN_EXECUTIONS
    if re.fullmatch(r"/api/test-plans/executions/\d+", path):
        return PLAN_EXEC_DETAIL
    if path == "/api/executions":
        return EXECUTIONS
    if re.fullmatch(r"/api/executions/\d+", path):
        return EXECUTIONS["items"][0]
    if path == "/api/settings":
        return SETTINGS
    if path == "/api/monitor/worker-status":
        return WORKER_STATUS
    if path == "/api/reports/execution/101/matrix":
        return MATRIX
    if path == "/api/reports/execution/101/summary":
        return SUMMARY
    return None
