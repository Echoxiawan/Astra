#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Android UiAutomator2 /source 探测脚本（复用项目 AppDriver）

设备信息已硬编码：
    UDID         = your-device-udid
    Appium URL   = http://your-appium-host:4723
    Package      = com.example.app

用法：
    python scripts/probe_android_source.py
"""
from __future__ import annotations

import os
import socket
import sys
import time
from typing import Optional

# ─── 可调参数 ───
TIMEOUT_SECONDS: int = 60
LOOP: int = 1
SAVE_XML_PATH: Optional[str] = "./page_android.xml"
ACTIVATE_APP: bool = True
# ────────────────

UDID = "your-device-udid"
APPIUM_URL = "http://your-appium-host:4723"
PACKAGE = "com.example.app"
DEVICE_NAME = "Android Device"
PLATFORM = "android"


def _analyze_xml(xml: str) -> Optional[dict]:
    if not xml:
        return None
    try:
        import xml.etree.ElementTree as ET
        root = ET.fromstring(xml)
    except Exception:
        return None

    max_depth = 0
    max_children = 0
    total_nodes = 0
    stack = [(root, 1)]
    depth_counts: dict = {}
    children_counts: dict = {}

    while stack:
        node, depth = stack.pop()
        total_nodes += 1
        n_children = len(list(node))
        if depth > max_depth:
            max_depth = depth
        if n_children > max_children:
            max_children = n_children
        depth_counts[depth] = depth_counts.get(depth, 0) + 1
        children_counts[n_children] = children_counts.get(n_children, 0) + 1
        for child in node:
            stack.append((child, depth + 1))

    return {
        "max_depth": max_depth,
        "max_children": max_children,
        "total_nodes": total_nodes,
        "nodes_at_max_depth": depth_counts.get(max_depth, 0),
        "nodes_at_max_children": children_counts.get(max_children, 0),
    }


def _bootstrap_path():
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    backend_path = os.path.join(repo_root, "backend")
    sys.path.insert(0, backend_path)
    os.chdir(backend_path)
    env_file = os.path.join(backend_path, ".env")
    if os.path.exists(env_file):
        try:
            from dotenv import load_dotenv  # type: ignore
            load_dotenv(env_file, override=False)
            print(f"[*] 已加载 {env_file}")
        except ImportError:
            pass


def main():
    _bootstrap_path()

    from app.core.app_driver import AppDriver

    device_info = {
        "udid": UDID,
        "name": DEVICE_NAME,
        "platform": PLATFORM,
        "appium_server_url": APPIUM_URL,
        "bundle_id": PACKAGE,
    }
    app_info = {"bundle_id": PACKAGE}

    driver_wrapper = AppDriver(device=device_info, app_info=app_info)

    print(f"\n[*] 启动空白会话...")
    t0 = time.monotonic()
    try:
        driver_wrapper.start_blank_session()
        print(f"[+] 会话已建立，耗时 {time.monotonic() - t0:.2f}s")
    except Exception as e:
        print(f"[!] 会话建立失败: {e}")
        return 1

    raw_driver = driver_wrapper.driver
    try:
        if ACTIVATE_APP:
            print(f"\n[*] 激活 App: {PACKAGE}")
            try:
                raw_driver.execute_script("mobile: activateApp", {"appId": PACKAGE})
                time.sleep(2.0)
                print(f"[+] App 已激活")
            except Exception as e:
                print(f"[!] activateApp 失败（尝试 activate_app 回退）: {e}")
                try:
                    raw_driver.activate_app(PACKAGE)
                    time.sleep(2.0)
                    print(f"[+] App 已激活(回退)")
                except Exception as e2:
                    print(f"[!] 回退也失败（忽略）: {e2}")

        ok = 0
        elapsed_list = []
        last_xml = None

        for i in range(1, LOOP + 1):
            print(f"\n========= 第 {i}/{LOOP} 次 =========")
            print(f"[*] 调用 driver.page_source（timeout={TIMEOUT_SECONDS}s）...")
            old_to = socket.getdefaulttimeout()
            socket.setdefaulttimeout(TIMEOUT_SECONDS)
            t0 = time.monotonic()
            try:
                xml = raw_driver.page_source
                elapsed = time.monotonic() - t0
                size = len(xml or "")
                last_xml = xml
                print(f"[+] 成功，耗时 {elapsed:.2f}s，XML {size:,} 字节 ({size/1024:.1f} KB)")
                stats = _analyze_xml(xml or "")
                if stats:
                    print(f"    └─ 实际 depth(最大嵌套层数)         = {stats['max_depth']}")
                    print(f"    └─ 实际 children(任一节点最多子节点) = {stats['max_children']}")
                    print(f"    └─ 总节点数                          = {stats['total_nodes']}")
                ok += 1
                elapsed_list.append(elapsed)
            except Exception as e:
                elapsed = time.monotonic() - t0
                print(f"[!] 失败，耗时 {elapsed:.2f}s，错误: {e}")
            finally:
                socket.setdefaulttimeout(old_to)

        print("\n========= 汇总 =========")
        print(f"成功 {ok}/{LOOP}")
        if elapsed_list:
            print(f"耗时 avg={sum(elapsed_list)/len(elapsed_list):.2f}s")

        if SAVE_XML_PATH and last_xml:
            with open(SAVE_XML_PATH, "w", encoding="utf-8") as f:
                f.write(last_xml)
            print(f"[+] XML 已保存到 {SAVE_XML_PATH}")

        return 0 if ok > 0 else 1
    finally:
        try:
            driver_wrapper.stop_session()
            print("\n[*] Session 已退出")
        except Exception as e:
            print(f"[!] stop_session 异常: {e}")


if __name__ == "__main__":
    sys.exit(main())
