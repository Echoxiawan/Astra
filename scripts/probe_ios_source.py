#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
iOS WDA /source 探测脚本（复用项目 AppDriver，自动带签名/WDA 配置）

修改下方 DEPTH / CHILDREN 后运行：
    python scripts/probe_ios_source.py

设备信息已硬编码：
    UDID         = your-device-udid
    Appium URL   = http://your-appium-host:4723
    Bundle ID    = com.example.app

依赖：
    - 必须能加载 backend/.env（脚本会自动加载）
    - .env 里的 IOS_XCODE_ORG_ID / IOS_XCODE_SIGNING_ID 必须配置正确
"""
from __future__ import annotations

import os
import socket
import sys
import time
from typing import Optional

# ─────────────────────────────────────────────────────────────────────────────
# 你只需要改这里：
# ─────────────────────────────────────────────────────────────────────────────
DEPTH: Optional[int] = 50          # 改成 None / 5 / 10 / 15 / 20 / 50 等
CHILDREN: Optional[int] = 100      # 改成 None / 5 / 10 / 25 / 50 / 100 等
TIMEOUT_SECONDS: int = 60          # 单次 page_source 超时
LOOP: int = 1                      # 重复次数
SAVE_XML_PATH: Optional[str] = "./page.xml"  # 例如 "/tmp/page.xml"
ACTIVATE_APP: bool = True          # 拉 source 前 activateApp
# ─────────────────────────────────────────────────────────────────────────────

# 写死的设备配置
UDID = "your-device-udid"
APPIUM_URL = "http://your-appium-host:4723"
BUNDLE_ID = "com.example.app"
DEVICE_NAME = "iPhone"
PLATFORM = "ios"


def _analyze_xml(xml: str) -> Optional[dict]:
    """统计 XML 中的实际最大嵌套深度和单节点最大子节点数。

    返回 None 表示解析失败（不影响主流程，只是没法显示统计）。
    """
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
    nodes_at_max_depth = 0
    nodes_at_max_children = 0

    # BFS 计算每个节点的深度和子节点数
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

    nodes_at_max_depth = depth_counts.get(max_depth, 0)
    nodes_at_max_children = children_counts.get(max_children, 0)

    return {
        "max_depth": max_depth,
        "max_children": max_children,
        "total_nodes": total_nodes,
        "nodes_at_max_depth": nodes_at_max_depth,
        "nodes_at_max_children": nodes_at_max_children,
    }


def _bootstrap_path():
    """让脚本能 import backend 模块，并加载 .env。"""
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    backend_path = os.path.join(repo_root, "backend")
    sys.path.insert(0, backend_path)

    # 切换到 backend 目录，让 settings 能正确读取相对路径的 .env
    os.chdir(backend_path)

    # 显式加载 .env（如果有 python-dotenv）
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

    # 在 path 设置好之后再 import
    from app.core.app_driver import AppDriver
    from app.config import settings

    print(f"[*] IOS_XCODE_ORG_ID={settings.IOS_XCODE_ORG_ID or '(未配置)'}")
    print(f"[*] IOS_XCODE_SIGNING_ID={settings.IOS_XCODE_SIGNING_ID or '(未配置)'}")

    if not settings.IOS_XCODE_ORG_ID:
        print("[!] 警告：IOS_XCODE_ORG_ID 未配置，真机 WDA 必定签名失败！")
        print("    请在 backend/.env 中设置 IOS_XCODE_ORG_ID=<你的 Apple Developer Team ID>")

    device_info = {
        "udid": UDID,
        "name": DEVICE_NAME,
        "platform": PLATFORM,
        "appium_server_url": APPIUM_URL,
        "bundle_id": BUNDLE_ID,
    }
    app_info = {"bundle_id": BUNDLE_ID}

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
            print(f"\n[*] 激活 App: {BUNDLE_ID}")
            try:
                raw_driver.execute_script("mobile: activateApp", {"bundleId": BUNDLE_ID})
                time.sleep(1.5)
                print(f"[+] App 已激活")
            except Exception as e:
                print(f"[!] activateApp 失败（忽略）: {e}")

        # 应用 settings
        settings_to_set = {}
        if DEPTH is not None:
            settings_to_set["snapshotMaxDepth"] = DEPTH
        if CHILDREN is not None:
            settings_to_set["snapshotMaxChildren"] = CHILDREN

        if settings_to_set:
            print(f"\n[*] 应用 settings: {settings_to_set}")
            try:
                raw_driver.execute_script("mobile: updateSettings", {"settings": settings_to_set})
            except Exception:
                raw_driver.update_settings(settings_to_set)
        else:
            print(f"\n[*] 不设置 snapshot settings（保持 WDA 默认）")

        try:
            print(f"[*] 当前 Appium settings: {raw_driver.get_settings()}")
        except Exception as e:
            print(f"[!] 获取 settings 失败: {e}")

        # 探测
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

                # 分析实际的 depth 和 max children per parent
                stats = _analyze_xml(xml or "")
                if stats:
                    print(f"    └─ 实际 depth(最大嵌套层数)         = {stats['max_depth']}")
                    print(f"    └─ 实际 children(任一节点最多子节点) = {stats['max_children']}")
                    print(f"    └─ 总节点数                          = {stats['total_nodes']}")
                    print(f"    └─ 触达 depth 上限节点数             = {stats['nodes_at_max_depth']}")
                    print(f"    └─ 触达 children 上限节点数          = {stats['nodes_at_max_children']}")

                ok += 1
                elapsed_list.append(elapsed)
            except Exception as e:
                elapsed = time.monotonic() - t0
                print(f"[!] 失败，耗时 {elapsed:.2f}s，错误: {e}")
            finally:
                socket.setdefaulttimeout(old_to)

        print("\n========= 汇总 =========")
        print(f"配置: DEPTH={DEPTH}, CHILDREN={CHILDREN}")
        print(f"成功 {ok}/{LOOP}")
        if elapsed_list:
            print(f"耗时 min={min(elapsed_list):.2f}s, max={max(elapsed_list):.2f}s, "
                  f"avg={sum(elapsed_list)/len(elapsed_list):.2f}s")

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
