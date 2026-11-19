#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
全链路定位验证（Android）：
  连真机 → 抓原始页面 XML → AI 定位 → Appium find_elements 实测命中

用法: python scripts/verify_locator_android.py
"""
from __future__ import annotations
import os, sys, time, json

UDID = "your-device-udid"
APPIUM_URL = "http://your-appium-host:4723"
PACKAGE = "com.example.app"
INSTRUCTION = "找到edit按钮"
PLATFORM = "android"


def _bootstrap():
    repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    sys.path.insert(0, os.path.join(repo, "backend"))
    os.chdir(os.path.join(repo, "backend"))
    env = os.path.join(repo, "backend", ".env")
    if os.path.exists(env):
        try:
            from dotenv import load_dotenv
            load_dotenv(env, override=False)
        except ImportError:
            pass


def _by(strategy):
    from appium.webdriver.common.appiumby import AppiumBy
    return {
        "xpath": AppiumBy.XPATH, "id": AppiumBy.ID, "resource-id": AppiumBy.ID,
        "accessibility_id": AppiumBy.ACCESSIBILITY_ID, "content-desc": AppiumBy.ACCESSIBILITY_ID,
        "class_name": AppiumBy.CLASS_NAME, "name": AppiumBy.NAME, "css": AppiumBy.CSS_SELECTOR,
    }.get((strategy or "").lower(), AppiumBy.XPATH)


def _elem_info(el):
    try:
        loc = el.location; size = el.size
        return {
            "displayed": el.is_displayed(), "enabled": el.is_enabled(),
            "location": loc, "size": size,
            "center": {"x": loc["x"] + size["width"] // 2, "y": loc["y"] + size["height"] // 2},
        }
    except Exception as e:
        return {"error": str(e)}


def main():
    _bootstrap()
    from app.core.app_driver import AppDriver
    from app.services.ai_service import AIService

    dev = {"udid": UDID, "name": "Android Device", "platform": PLATFORM,
           "appium_server_url": APPIUM_URL, "bundle_id": PACKAGE}
    dw = AppDriver(device=dev, app_info={"bundle_id": PACKAGE})

    print("[*] 启动会话...")
    dw.start_blank_session()
    raw_driver = dw.driver
    try:
        try:
            raw_driver.execute_script("mobile: activateApp", {"appId": PACKAGE})
        except Exception:
            raw_driver.activate_app(PACKAGE)
        time.sleep(2.0)
        raw = raw_driver.page_source
        print(f"[+] 实时页面: {len(raw):,} 字符")

        svc = AIService()
        prompt = svc.build_prompt(
            INSTRUCTION, PLATFORM, "TestApp", raw,
            has_screenshot=False, current_language="english"
        )
        result = svc._parse_json_result(svc._call_ai_api(prompt, None, temperature=0.0))
        actions = result if isinstance(result, list) else [result]

        print("\n" + "=" * 64)
        print(f"指令: {INSTRUCTION}")
        print("AI 返回的定位:")
        print(json.dumps(actions, ensure_ascii=False, indent=2))

        print("\n" + "=" * 64)
        print("Appium find_elements 实测:")
        for i, act in enumerate(actions, 1):
            loc = act.get("locator")
            if act.get("target_type") == "coordinate" or not loc:
                print(f"  [{i}] 坐标定位: {act.get('coordinate')} （非 element，跳过命中校验）")
                continue
            strat, val = loc.get("strategy"), loc.get("value")
            els = raw_driver.find_elements(_by(strat), val)
            print(f"  [{i}] {strat}={val}")
            print(f"      → Appium 命中 {len(els)} 个元素")
            for j, el in enumerate(els):
                print(f"         #{j}: {_elem_info(el)}")
            if len(els) >= 1:
                verdict = "✅ 精准（唯一）" if len(els) == 1 else "✅ 可点击（多命中但取首个，坐标一致即精准）"
            else:
                verdict = "❌ 未命中"
            print(f"      判定: {verdict}")
        return 0
    finally:
        dw.stop_session()
        print("\n[*] 会话已退出")


if __name__ == "__main__":
    sys.exit(main())
