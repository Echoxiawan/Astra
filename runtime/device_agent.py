"""运行在 Appium 宿主机上的设备代理服务。

该服务向 Astra API 和 Celery Worker 暴露宿主机设备能力，包括设备发现、
ADB/iOS 操作、WDA 状态管理与签名辅助。它必须与 Appium 部署在同一台主机。
"""

import subprocess
import shlex
from typing import List, Dict, Any

from fastapi import FastAPI

app = FastAPI(title="device-agent")


def _run(cmd: List[str], timeout: int = 8) -> str:
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if result.returncode != 0:
        stderr = (result.stderr or "").strip()
        raise RuntimeError(stderr or "命令执行失败")
    return (result.stdout or "").strip()


def _parse_adb_devices(output: str) -> List[Dict[str, Any]]:
    devices = []
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    for line in lines:
        if line.startswith("List of devices"):
            continue
        parts = line.split()
        if len(parts) < 2:
            continue
        udid = parts[0]
        state = parts[1]
        status = "online" if state == "device" else "offline"
        name = None
        os_version = ""
        platform = "android"
        for part in parts[2:]:
            if part.startswith("model:"):
                name = part.split("model:", 1)[1]
        devices.append({
            "udid": udid,
            "platform": platform,
            "name": name or f"Android-{udid[:8]}",
            "os_version": os_version,
            "status": status
        })
    return devices


def _get_android_prop(udid: str, prop: str) -> str:
    try:
        return _run(["adb", "-s", udid, "shell", "getprop", prop], timeout=6)
    except Exception:
        return ""


def _discover_android() -> List[Dict[str, Any]]:
    try:
        output = _run(["adb", "devices", "-l"])
        devices = _parse_adb_devices(output)
        for device in devices:
            if device["status"] != "online":
                continue
            udid = device["udid"]
            if not device.get("name") or device["name"].startswith("Android-"):
                model = _get_android_prop(udid, "ro.product.model")
                device["name"] = model or device["name"]
            if not device.get("os_version"):
                os_version = _get_android_prop(udid, "ro.build.version.release")
                device["os_version"] = os_version or device["os_version"]
        return devices
    except Exception:
        return []


def _discover_ios() -> List[Dict[str, Any]]:
    devices = []
    try:
        udids = _run(["idevice_id", "-l"]).splitlines()
    except Exception:
        return devices
    for udid in [u.strip() for u in udids if u.strip()]:
        name = "iOS"
        os_version = ""
        try:
            name = _run(["ideviceinfo", "-u", udid, "-k", "DeviceName"])
        except Exception:
            pass
        try:
            os_version = _run(["ideviceinfo", "-u", udid, "-k", "ProductVersion"])
        except Exception:
            pass
        devices.append({
            "udid": udid,
            "platform": "ios",
            "name": name or f"iOS-{udid[:8]}",
            "os_version": os_version,
            "status": "online"
        })
    return devices


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/devices")
def devices():
    android = _discover_android()
    ios = _discover_ios()
    return {
        "devices": android + ios
    }


@app.post("/adb/uninstall")
def adb_uninstall(body: dict):
    """卸载设备上的指定包，用于清理签名冲突的 Appium Server 残留。
    
    请求体: {"udid": "设备UDID", "package": "包名"}
    """
    udid = (body.get("udid") or "").strip()
    package = (body.get("package") or "").strip()
    if not udid or not package:
        return {"success": False, "message": "udid 和 package 不能为空"}
    try:
        output = _run(["adb", "-s", udid, "uninstall", package], timeout=15)
        success = "Success" in output
        return {"success": success, "message": output}
    except Exception as e:
        return {"success": False, "message": str(e)}


@app.post("/adb/shell")
def adb_shell(body: dict):
    """在设备上执行 adb shell 命令。

    请求体: {"udid": "设备UDID", "command": "shell命令字符串"}
    例如：{"udid": "xxx", "command": "settings put global stay_on_while_plugged_in 3"}
    """
    udid = (body.get("udid") or "").strip()
    command = (body.get("command") or "").strip()
    if not udid or not command:
        return {"success": False, "message": "udid 和 command 不能为空"}
    try:
        output = _run(["adb", "-s", udid, "shell"] + shlex.split(command), timeout=10)
        return {"success": True, "message": output, "output": output}
    except Exception as e:
        return {"success": False, "message": str(e)}



@app.post("/ios/open-url")
def ios_open_url(body: dict):
    """通过 idb open 在 iOS 设备上触发 URL scheme 跳转。

    idb 是 Facebook 开源工具，系统层面触发 URL，不依赖 XCTest 版本，
    适用于 iOS 16.4 以下设备（mobile: deepLink 不可用时的降级方案）。

    请求体: {"udid": "设备UDID", "url": "demoapp:///app/login"}
    """
    udid = (body.get("udid") or "").strip()
    url = (body.get("url") or "").strip()
    if not udid or not url:
        return {"success": False, "message": "udid 和 url 不能为空"}

    # 优先使用 PATH 中的 idb，也可通过远程 Mac 的环境变量指定绝对路径。
    import os
    import shutil
    idb_path = os.getenv("IDB_PATH") or shutil.which("idb")
    if not idb_path:
        return {"success": False, "message": "未找到 idb，请安装 idb 或配置 IDB_PATH"}

    try:
        output = _run([idb_path, "open", "--udid", udid, url], timeout=10)
        return {"success": True, "message": output or "idb open 执行成功", "output": output}
    except Exception as e:
        return {"success": False, "message": str(e)}


@app.post("/ios/uninstall")
def ios_uninstall(body: dict):
    """卸载 iOS 设备上的指定应用，用于清理 WDA 签名冲突残留。

    使用 Xcode 自带工具，无需安装任何额外依赖：
      1. xcrun devicectl（Xcode 15+，推荐）
      2. ideviceinstaller（libimobiledevice 扩展包，brew install ideviceinstaller）

    请求体: {"udid": "设备UDID", "bundle_id": "应用包名"}
    """
    udid = (body.get("udid") or "").strip()
    bundle_id = (body.get("bundle_id") or "").strip()
    if not udid or not bundle_id:
        return {"success": False, "message": "udid 和 bundle_id 不能为空"}

    # 方式1：xcrun devicectl（Xcode 15+ 自带，无需额外安装）
    try:
        output = _run(
            ["xcrun", "devicectl", "device", "uninstall", "app",
             "--device", udid, bundle_id],
            timeout=30
        )
        return {"success": True, "message": output or "uninstalled via devicectl"}
    except Exception as e1:
        err1 = str(e1)

    # 方式2：ideviceinstaller（brew install ideviceinstaller）
    try:
        output = _run(
            ["ideviceinstaller", "-u", udid, "-U", bundle_id],
            timeout=30
        )
        return {"success": True, "message": output or "uninstalled via ideviceinstaller"}
    except Exception as e2:
        err2 = str(e2)

    return {
        "success": False,
        "message": (
            f"卸载失败。"
            f"方式1(xcrun devicectl): {err1}；"
            f"方式2(ideviceinstaller): {err2}。"
            f"请确认 Xcode 版本 >= 15，或执行 brew install ideviceinstaller 安装工具。"
        )
    }


@app.post("/ios/unlock-keychain")
def ios_unlock_keychain(body: dict):
    """解锁 Mac Keychain，让 xcodebuild/codesign 能访问签名证书。

    Docker 容器中的 Celery Worker 无法直接调用 security 命令，
    通过此接口委托宿主机 device-agent 执行解锁，解决 errSecInternalComponent 报错。
    每次调用均执行解锁，防止 macOS 自动锁定 Keychain 后失效。

    请求体可为空；优先使用请求传入的宿主机密码，
    未传入时再读取远程 Mac 环境变量 DEVICE_AGENT_KEYCHAIN_PASSWORD。
    返回:   {"success": true/false, "message": "..."}
    """

    import platform
    if platform.system() != "Darwin":
        return {"success": False, "message": "当前环境非 macOS，无法解锁 Keychain"}

    import os
    password = (
        body.get("password")
        or os.getenv("DEVICE_AGENT_KEYCHAIN_PASSWORD")
        or ""
    ).strip()
    if not password:
        return {
            "success": False,
            "message": "未配置宿主机 Keychain 密码，请在 Appium Server 配置或 DEVICE_AGENT_KEYCHAIN_PASSWORD 中设置",
        }

    keychain_path = os.path.expanduser("~/Library/Keychains/login.keychain-db")

    try:
        # 第一步：解锁 Keychain
        _run(
            ["security", "unlock-keychain", "-p", password, keychain_path],
            timeout=10
        )
    except Exception as e:
        return {"success": False, "message": f"unlock-keychain 失败（密码可能不正确）: {e}"}

    try:
        # 第二步：授权 codesign 访问证书（避免弹窗，关键步骤）
        _run(
            ["security", "set-key-partition-list", "-S",
             "apple-tool:,apple:,codesign:", "-s", "-k", password, keychain_path],
            timeout=15
        )
    except Exception as e:
        return {"success": False, "message": f"set-key-partition-list 失败: {e}"}

    return {"success": True, "message": "Keychain 解锁成功，codesign 已授权"}


@app.get("/ios/find-wda")
def ios_find_wda(udid: str):
    """查询设备上所有已安装的 WDA 相关应用 bundle_id。

    优先用 ideviceinstaller（usbmux 通道）：对所有 USB 在线设备都可靠。
    不用 devicectl 作主通道——它依赖 CoreDevice 注册，农场 Mac 上多数设备
    未注册（devicectl 报"设备找不到"→ 误报未安装）。devicectl 仅作兜底。

    返回: {"bundle_ids": ["com.facebook.WebDriverAgentRunner.xctrunner", ...]}
    """
    if not udid:
        return {"bundle_ids": [], "message": "udid 不能为空"}

    # 只认 webdriveragentrunner：xctrunner 是所有 XCTest runner 的通用后缀
    # （Fastbot 等也有），裸匹配 xctrunner 会把非 WDA 的 runner 误报成已装 WDA。
    # appium 默认启动的就是 com.facebook.WebDriverAgentRunner，以此为准确信号。
    wda_keywords = [
        "webdriveragentrunner",
    ]

    import os, tempfile, json as _json

    # 主通道：ideviceinstaller list（usbmux，覆盖所有 USB 在线设备）
    # 输出为 CSV，首行是表头，每行首列为 bundleId：
    #   com.facebook.WebDriverAgentRunner.xctrunner, "1.0", "WebDriverAgentRunner-Runner"
    try:
        output = _run(["ideviceinstaller", "-u", udid, "list"], timeout=25)
        matched = []
        for line in output.splitlines():
            line = line.strip()
            if not line or line.startswith("CFBundleIdentifier"):
                continue
            bid = line.split(",", 1)[0].strip().strip('"')
            if bid and any(kw in bid.lower() for kw in wda_keywords):
                matched.append(bid)
        if matched:
            return {"bundle_ids": matched}
        # 无匹配也直接返回（设备确实没装），不必再走 devicectl
        return {"bundle_ids": []}
    except Exception:
        pass

    # 兜底通道：devicectl（仅当 ideviceinstaller 不可用时）
    tmp_json = os.path.join(tempfile.gettempdir(), f"devicectl_apps_{udid}.json")
    try:
        _run(
            ["xcrun", "devicectl", "device", "info", "apps",
             "--device", udid, "--json-output", tmp_json],
            timeout=20
        )
        with open(tmp_json, "r", errors="ignore") as f:
            data = _json.load(f)
        apps = data.get("result", {}).get("apps", []) or data.get("result", {}).get("installedApplications", [])
        matched = []
        for app in apps:
            bid = app.get("bundleIdentifier") or app.get("bundleID") or app.get("bundleId") or ""
            if bid and any(kw in bid.lower() for kw in wda_keywords):
                matched.append(bid)
        return {"bundle_ids": matched}
    except Exception as e:
        return {"bundle_ids": [], "message": f"查询失败: {e}"}
    finally:
        try:
            os.remove(tmp_json)
        except Exception:
            pass


import threading as _threading

# WDA 状态内存缓存：{udid: {结果字段..., "checked_at": ISO字符串}}
# 只在"主动检测/编译安装"时写入；设备离线时释放。不落库，进程重启即清空（下次查询自愈）。
_wda_status_cache = {}
_wda_cache_lock = _threading.Lock()

# 同一 Mac 上串行化 WDA 编译：并发 xcodebuild 会同时吃大量内存触发 macOS OOM。
_wda_build_lock = _threading.Lock()


def _online_ios_udids():
    """当前通过 USB 在线的 iOS 设备 udid 集合。"""
    try:
        return {u.strip() for u in _run(["idevice_id", "-l"]).splitlines() if u.strip()}
    except Exception:
        return set()


def _compute_wda_status(udid: str, derived_data_path: str) -> dict:
    """实际检测 WDA 状态（会跑 devicectl + stat /tmp，较慢，仅主动检测时调用）。"""
    import os

    # 1. 设备是否已安装 WDA —— 复用 find-wda 的 devicectl 查询逻辑
    installed_result = ios_find_wda(udid)
    bundle_ids = installed_result.get("bundle_ids", []) if isinstance(installed_result, dict) else []
    installed = len(bundle_ids) > 0

    # 2. /tmp 预编译产物是否完整
    missing = []
    product_path = ""
    if not derived_data_path:
        missing.append("derived_data_path_not_provided")
    else:
        app_dir = os.path.join(
            derived_data_path, "Build", "Products",
            "Debug-iphoneos", "WebDriverAgentRunner-Runner.app"
        )
        product_path = app_dir
        if not os.path.isdir(app_dir):
            missing.append("app_bundle")
        else:
            info_plist = os.path.join(app_dir, "Info.plist")
            exe_name = "WebDriverAgentRunner-Runner"
            if not os.path.isfile(info_plist):
                missing.append("Info.plist")
            else:
                # .app 内 Info.plist 通常是二进制 plist，plistlib 兼容二进制/XML
                import plistlib
                try:
                    with open(info_plist, "rb") as f:
                        plist = plistlib.load(f)
                    if not plist.get("CFBundleIdentifier"):
                        missing.append("CFBundleIdentifier")
                    exe_name = plist.get("CFBundleExecutable") or exe_name
                except Exception as e:
                    missing.append(f"Info.plist_parse_error:{e}")
            exe_path = os.path.join(app_dir, exe_name)
            if not os.path.isfile(exe_path):
                missing.append("executable")

    product_complete = bool(derived_data_path) and len(missing) == 0
    from datetime import datetime
    return {
        "success": True,
        "online": True,
        "installed": installed,
        "bundle_ids": bundle_ids,
        "product_complete": product_complete,
        "product_path": product_path,
        "missing": missing,
        "ready": installed and product_complete,
        "checked_at": datetime.now().isoformat(timespec="seconds"),
        "cached": False,
    }


@app.post("/ios/wda-status")
def ios_wda_status(body: dict):
    """查询 iOS 设备的 WDA 就绪状态（内存缓存，不落库）。

    区分两件独立的事：设备是否已装 WDA、Mac 上预编译产物是否完整。
    plan_execution_id=204 的根因正是 product_complete=False——产物是空壳
    （缺 Info.plist / CFBundleIdentifier / 可执行文件），usePrebuiltWDA 复用它
    必然 "not a valid bundle" 失败，且不会自愈。

    缓存策略（满足"WS 不冲刷、刷新页面秒显、离线释放、不落库"）：
      - 设备离线 → 释放该 udid 缓存，返回 online=False（状态未知）
      - refresh=True（点"检测"按钮/编译安装后）→ 强制重算并写缓存
      - 否则有缓存直接回显（cached=True，零重算）；无缓存则懒算一次并缓存

    请求体: {"udid": "...", "derived_data_path": "...", "refresh": bool}
    """
    import platform as _platform
    if _platform.system() != "Darwin":
        return {"success": False, "message": "当前环境非 macOS，无法检测 WDA 状态"}

    udid = (body.get("udid") or "").strip()
    derived_data_path = (body.get("derived_data_path") or "").strip()
    refresh = bool(body.get("refresh"))
    if not udid:
        return {"success": False, "message": "udid 不能为空"}

    # 离线：释放缓存，返回未知状态
    if udid not in _online_ios_udids():
        with _wda_cache_lock:
            _wda_status_cache.pop(udid, None)
        return {"success": True, "online": False, "ready": None,
                "installed": None, "product_complete": None, "cached": False,
                "message": "设备离线，WDA 状态未知"}

    # 有缓存且非强制刷新 → 直接回显
    if not refresh:
        with _wda_cache_lock:
            cached = _wda_status_cache.get(udid)
        if cached is not None:
            return {**cached, "cached": True}

    # 主动检测（首次懒算 or refresh）→ 重算并写缓存
    result = _compute_wda_status(udid, derived_data_path)
    with _wda_cache_lock:
        _wda_status_cache[udid] = result
    return result


def _find_wda_project() -> str:
    """定位 appium-webdriveragent 的 xcodeproj，避免硬编码路径。"""
    import os, glob
    # 常见快速路径优先
    fast = os.path.expanduser(
        "~/.appium/node_modules/appium-xcuitest-driver/node_modules/"
        "appium-webdriveragent/WebDriverAgent.xcodeproj"
    )
    if os.path.isdir(fast):
        return fast
    hits = glob.glob(
        os.path.expanduser("~/.appium/**/appium-webdriveragent/WebDriverAgent.xcodeproj"),
        recursive=True,
    )
    return hits[0] if hits else ""


@app.post("/ios/build-wda")
def ios_build_wda(body: dict):
    """编译并安装 WDA 到 iOS 设备（独立 provisioning 动作，不跑用例）。

    步骤：解锁钥匙串授权 codesign → 清掉可能损坏的旧产物 → xcodebuild test 全量
    编译+安装+拉起 WDA → 检测到 WDA 就绪即视为成功 → **kill xcodebuild 进程并释放
    端口**（产物和已装 app 保留，但不留 WDA 连接，避免后续执行用例时冲突）。

    首次安装通常需要在设备上人工输入密码授权，调用方应提前提示。
    同一 Mac 上通过内存锁串行执行，防止并发编译触发 OOM。

    请求体: {
      "udid": "...", "derived_data_path": "/tmp/appium-wda-<token>",
      "org_id": "ABCDE12345", "signing_id": "Apple Development",
      "wda_local_port": 8186,
      "deployment_target": "26.5"(可选), "timeout": 420(可选)
    }
    返回: {"success": bool, "message": "...", "product_complete": bool}
    """
    import os
    import platform as _platform
    if _platform.system() != "Darwin":
        return {"success": False, "message": "当前环境非 macOS，无法编译 WDA"}

    udid = (body.get("udid") or "").strip()
    derived_data_path = (body.get("derived_data_path") or "").strip()
    org_id = (body.get("org_id") or "").strip()
    signing_id = (body.get("signing_id") or "Apple Development").strip()
    keychain_password = (
        body.get("keychain_password")
        or os.getenv("DEVICE_AGENT_KEYCHAIN_PASSWORD")
        or ""
    ).strip()
    wda_local_port = body.get("wda_local_port")
    deployment_target = (body.get("deployment_target") or "").strip()
    timeout = int(body.get("timeout") or 420)

    if not udid or not derived_data_path:
        return {"success": False, "message": "udid 和 derived_data_path 不能为空"}

    wda_project = _find_wda_project()
    if not wda_project:
        return {"success": False, "message": "未找到 WebDriverAgent.xcodeproj，请确认 appium-xcuitest-driver 已安装"}

    if not _wda_build_lock.acquire(blocking=False):
        return {"success": False, "message": "另一台设备正在编译 WDA，请稍后再试（避免并发 OOM）"}

    import time, signal, subprocess as _sp
    proc = None
    log_path = f"/tmp/wda_build_{udid}.log"
    try:
        # 1. 解锁钥匙串 + 授权 codesign（避免 errSecInternalComponent）
        if keychain_password:
            keychain = os.path.expanduser("~/Library/Keychains/login.keychain-db")
            try:
                _run(["security", "unlock-keychain", "-p", keychain_password, keychain], timeout=10)
                _run(["security", "set-key-partition-list", "-S",
                      "apple-tool:,apple:,codesign:", "-s", "-k", keychain_password, keychain], timeout=15)
            except Exception as e:
                return {"success": False, "message": f"钥匙串授权失败: {e}"}

        # 2. 清掉可能损坏的旧产物（204 根因：空壳产物被复用），确保干净重编
        _sp.run(["rm", "-rf", derived_data_path], capture_output=True, timeout=30)

        # 3. 组装 xcodebuild test 命令
        cmd = [
            "xcodebuild", "test",
            "-project", wda_project,
            "-scheme", "WebDriverAgentRunner",
            "-derivedDataPath", derived_data_path,
            "-destination", f"id={udid}",
        ]
        if deployment_target:
            cmd.append(f"IPHONEOS_DEPLOYMENT_TARGET={deployment_target}")
        if org_id:
            cmd.append(f"DEVELOPMENT_TEAM={org_id}")
        cmd += [f"CODE_SIGN_IDENTITY={signing_id}",
                "GCC_TREAT_WARNINGS_AS_ERRORS=0", "COMPILER_INDEX_STORE_ENABLE=NO"]

        # 4. 后台启动（独立进程组，便于整组 kill 释放 WDA），输出写日志
        logf = open(log_path, "w")
        proc = _sp.Popen(cmd, cwd=os.path.dirname(wda_project),
                         stdout=logf, stderr=_sp.STDOUT, start_new_session=True)

        # 5. 轮询：WDA 就绪(ServerURLHere) 视为成功；命中失败标记则失败
        success = False
        fail_reason = ""
        deadline = time.time() + timeout
        while time.time() < deadline:
            time.sleep(3)
            try:
                with open(log_path, "r", errors="ignore") as f:
                    content = f.read()
            except Exception:
                content = ""
            if "ServerURLHere" in content:
                success = True
                break
            low = content.lower()
            for marker in ("not a valid bundle", "build failed", "testing failed",
                           "code signing error", "errsecinternalcomponent",
                           "bookmark", "codesign failed"):
                if marker in low:
                    fail_reason = marker
                    break
            if fail_reason:
                break
            if proc.poll() is not None:  # xcodebuild 意外退出
                fail_reason = f"xcodebuild 提前退出(code={proc.returncode})"
                break

        if not success and not fail_reason:
            fail_reason = f"WDA 启动超时({timeout}s)"

        # 6. 释放连接：无论成败，kill xcodebuild 进程组 + 释放 WDA 端口
        #    （成功时产物已落地，杀掉常驻 WDA 才不会和后续用例执行冲突）
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
            time.sleep(2)
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except Exception:
            pass
        if wda_local_port and str(wda_local_port).isdigit():
            try:
                r = _sp.run(["lsof", "-ti", f"tcp:{wda_local_port}", "-sTCP:LISTEN"],
                            capture_output=True, text=True, timeout=8)
                for pid in [p.strip() for p in r.stdout.splitlines() if p.strip().isdigit()]:
                    _sp.run(["kill", "-9", pid], capture_output=True, timeout=5)
            except Exception:
                pass

        # 7. 复核产物完整性（refresh=True 强制重算并刷新缓存，避免命中编译前的旧缓存）
        status = ios_wda_status({"udid": udid, "derived_data_path": derived_data_path, "refresh": True})
        product_complete = bool(status.get("product_complete"))

        if success:
            return {"success": True,
                    "message": "WDA 编译安装成功，已释放连接",
                    "product_complete": product_complete}
        return {"success": False,
                "message": f"WDA 编译安装失败: {fail_reason}（详见 Mac 上 {log_path}）",
                "product_complete": product_complete}
    finally:
        _wda_build_lock.release()


@app.post("/ios/kill-port")
def ios_kill_port(body: dict):
    """杀掉宿主机上占用指定 TCP 端口的进程。

    WDA socket hang up 后，xcodebuild/iproxy 残留进程可能继续占用 wdaLocalPort，
    导致下次重建成功但 Appium 仍连不上 WDA。

    请求体: {"port": 8171}
    返回:   {"success": true, "message": "已终止 N 个进程"}
    """
    port = body.get("port")
    if not port or not str(port).isdigit():
        return {"success": False, "message": "port 参数无效"}

    port = int(port)
    try:
        # lsof -ti tcp:<port> 输出占用该端口的所有 PID（可能多个），逐一 kill
        result = subprocess.run(
            ["lsof", "-ti", f"tcp:{port}", "-sTCP:LISTEN"],
            capture_output=True, text=True, timeout=8
        )
        pids = [p.strip() for p in result.stdout.splitlines() if p.strip().isdigit()]
        if not pids:
            return {"success": True, "message": f"端口 {port} 无监听进程"}
        for pid in pids:
            subprocess.run(["kill", "-9", pid], capture_output=True, timeout=5)
        return {"success": True, "message": f"已终止 {len(pids)} 个监听端口 {port} 的进程: {pids}"}
    except Exception as e:
        return {"success": False, "message": str(e)}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=5070)
