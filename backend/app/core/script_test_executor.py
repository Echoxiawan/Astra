"""独立 pytest + Appium 脚本执行器。"""
import ast
import hashlib
import json
import os
import pprint
import re
import signal
import subprocess
import sys
import tempfile
import time
from datetime import datetime

from sqlalchemy.orm import joinedload

from app.enums import (
    EXECUTION_STATUS_CANCELLED,
    EXECUTION_STATUS_FAILED,
    EXECUTION_STATUS_RUNNING,
    EXECUTION_STATUS_SUCCESS,
    ExecutionModeEnum,
)
from app.models.execution import Execution, ExecutionDevice, ScriptExecutionResult
from app.services.appium_script_service import (
    SCRIPT_FORMAT_VERSION,
    SCRIPT_TEMPLATE,
    STEP_ACTION_CONTRACTS,
    enrich_step_action_postconditions,
)
from app.services.oss_service import get_oss_service
from app.services.script_execution_service import refresh_script_result_to_current
from app.config import settings
from app.services.ios_host_config_service import resolve_ios_xcode_config
from app.utils.ios_wda_capabilities import (
    ios_device_agent_url,
    ios_wda_capabilities,
)


MAX_CAPTURE_BYTES = 1024 * 1024
SCRIPT_TIMEOUT_SECONDS = 3 * 60 * 60
INSTALL_RETRY_TEMPLATE_VERSION = 41
IOS_WDA_RECOVERY_TEMPLATE_VERSION = 55
# 当前执行引擎必须与脚本模板使用同一个版本源。若在此单独写死，模板升级后
# 存量 iOS 脚本会被误判为最新版，运行前升级链实际不会执行。
IOS_CURRENT_ENGINE_TEMPLATE_VERSION = SCRIPT_FORMAT_VERSION
INSTALL_NETWORK_RETRY_MARKERS = (
    "etimedout",
    "econnreset",
    "eai_again",
    "socket hang up",
    "read timeout",
    "connect timeout",
    "connection timed out",
    "temporary failure in name resolution",
    "http 502",
    "http 503",
    "http 504",
    "status code 502",
    "status code 503",
    "status code 504",
)
IOS_WDA_RECOVERABLE_MARKERS = (
    "unable to launch webdriveragent",
    "unable to start webdriveragent",
    "retrieve the /status response",
    "xcodebuild failed",
    "wda cannot be started",
    "connection was refused",
    "socket hang up",
    "read timed out",
)
IOS_WDA_SIGNATURE_MARKERS = (
    "mismatchedapplicationidentifierentitlement",
    "failed to install wdarunner",
    "applicationverificationfailed",
    "provisioning profile",
    "codesign",
    "signature",
)
STEP_EXECUTION_MARKERS = (
    "执行 main 步骤",
    "执行 case_precondition 步骤",
    "执行 app_precondition 步骤",
    "执行 suite_precondition 步骤",
    "执行 postcondition 步骤",
)


class ScriptTestExecutor:
    def __init__(self, db, execution_device_id: int):
        self.db = db
        self.execution_device_id = execution_device_id
        self.process_group_id = None

    def execute(self) -> None:
        item = (
            self.db.query(ExecutionDevice)
            .options(
                joinedload(ExecutionDevice.execution).joinedload(Execution.test_case),
                joinedload(ExecutionDevice.device),
                joinedload(ExecutionDevice.script_result),
            )
            .filter(ExecutionDevice.id == self.execution_device_id)
            .one()
        )
        execution = item.execution
        result = item.script_result
        if execution.execution_mode != ExecutionModeEnum.script.value or not result:
            raise RuntimeError("当前任务不是脚本执行任务")
        if item.status == EXECUTION_STATUS_CANCELLED:
            return

        # 真正启动 pytest 前再次解析当前脚本指针。不能只在创建任务或点击重试
        # 时固化：任务排队期间仍可能发布修复脚本，任何执行都必须使用最新版本。
        old_key = result.script_key
        if refresh_script_result_to_current(result, execution):
            print(f"执行前已切换到最新脚本: {old_key} -> {result.script_key}")

        oss = get_oss_service()
        if not oss.is_enabled():
            raise RuntimeError("OSS 服务未配置，无法读取测试脚本")
        content = oss.get_file(result.script_key)
        if content is None:
            raise RuntimeError("OSS 中的测试脚本不存在")
        content_sha256 = hashlib.sha256(content).hexdigest()
        is_web_script = str(result.platform or "").strip().lower() == "web"
        if is_web_script:
            executable_content = content
        else:
            self._validate_embedded_case_contract(content)
            executable_content = self._upgrade_script_engine(
                content, result.platform, result.script_format_version
            )

        runtime = self._runtime_overrides(item, db=self.db)
        result.runtime_overrides = runtime
        result.script_sha256 = content_sha256
        result.started_at = datetime.now()
        item.status = EXECUTION_STATUS_RUNNING
        item.started_at = result.started_at
        if execution.status != EXECUTION_STATUS_RUNNING:
            execution.status = EXECUTION_STATUS_RUNNING
            execution.started_at = execution.started_at or result.started_at
        self.db.commit()

        with tempfile.TemporaryDirectory(prefix=f"astra-script-{item.id}-") as temp_dir:
            script_path = os.path.join(temp_dir, f"test_case_{execution.test_case_id}_{result.platform}.py")
            stdout_path = os.path.join(temp_dir, "stdout.log")
            stderr_path = os.path.join(temp_dir, "stderr.log")
            with open(script_path, "wb") as script_file:
                script_file.write(executable_content)

            env = os.environ.copy()
            if is_web_script:
                env["WEB_RUNTIME_JSON"] = json.dumps(runtime, ensure_ascii=False)
            else:
                env["APPIUM_RUNTIME_JSON"] = json.dumps(runtime, ensure_ascii=False)
            command = [sys.executable, "-m", "pytest", script_path, "-q", "-s", "--tb=short"]
            previous_sigterm_handler = signal.getsignal(signal.SIGTERM)

            def handle_sigterm(signum, frame):
                self._terminate_process_group(self.process_group_id)
                raise SystemExit(128 + signum)

            signal.signal(signal.SIGTERM, handle_sigterm)
            try:
                stdout_parts = []
                stderr_parts = []
                capture_cut = False
                # V41 之前的 OSS 历史脚本没有安装下载重试。执行器只在 pytest
                # setup 尚未进入测试步骤且明确为瞬时下载错误时重启一次进程。
                # V41+ 已在脚本内部重试，不能在外层叠加。
                legacy_install_retry = (
                    not is_web_script
                    and result.script_format_version < INSTALL_RETRY_TEMPLATE_VERSION
                )
                legacy_ios_wda_retry = (
                    not is_web_script
                    and result.platform == "ios"
                    and result.script_format_version < IOS_WDA_RECOVERY_TEMPLATE_VERSION
                )
                max_process_attempts = (
                    2 if legacy_install_retry or legacy_ios_wda_retry else 1
                )
                for process_attempt in range(1, max_process_attempts + 1):
                    with open(stdout_path, "wb") as stdout_file, open(stderr_path, "wb") as stderr_file:
                        process = subprocess.Popen(
                            command, cwd=temp_dir, env=env, stdout=stdout_file, stderr=stderr_file,
                            start_new_session=True,
                        )
                        result.process_pid = process.pid
                        result.process_group_id = os.getpgid(process.pid)
                        self.process_group_id = result.process_group_id
                        self.db.commit()
                        try:
                            exit_code = process.wait(timeout=SCRIPT_TIMEOUT_SECONDS)
                        except subprocess.TimeoutExpired:
                            self._terminate_process_group(result.process_group_id)
                            raise RuntimeError("测试脚本执行超时")

                    attempt_stdout, stdout_cut = self._read_capture(stdout_path)
                    attempt_stderr, stderr_cut = self._read_capture(stderr_path)
                    stdout_parts.append(attempt_stdout)
                    stderr_parts.append(attempt_stderr)
                    capture_cut = capture_cut or stdout_cut or stderr_cut
                    result.process_pid = None
                    result.process_group_id = None
                    self.process_group_id = None
                    self.db.commit()

                    self.db.refresh(item)
                    if item.status == EXECUTION_STATUS_CANCELLED:
                        return
                    retry_reason = None
                    if process_attempt < max_process_attempts:
                        if (
                            legacy_install_retry
                            and self._is_retryable_legacy_install_failure(
                                exit_code, attempt_stdout, attempt_stderr
                            )
                        ):
                            retry_reason = "install_download"
                        elif (
                            legacy_ios_wda_retry
                            and self._is_retryable_legacy_ios_wda_failure(
                                exit_code, attempt_stdout, attempt_stderr
                            )
                        ):
                            retry_reason = "ios_wda"
                    retryable = retry_reason is not None
                    if not retryable:
                        break
                    if retry_reason == "ios_wda":
                        output = f"{attempt_stdout}\n{attempt_stderr}"
                        self._recover_legacy_ios_wda(item.device, runtime, output)
                        result.runtime_overrides = runtime
                        env["APPIUM_RUNTIME_JSON"] = json.dumps(
                            runtime, ensure_ascii=False
                        )
                        stdout_parts.append(
                            "旧版 iOS 脚本在业务步骤开始前发生 WDA 启动异常；"
                            "执行器已按 AI 链路恢复并切换到构建分支，3 秒后重试一次。\n"
                        )
                        time.sleep(3.0)
                    else:
                        stdout_parts.append(
                            "安装包下载发生瞬时网络错误，测试步骤尚未开始；"
                            "执行器将在 1 秒后重新启动 pytest 一次。\n"
                        )
                        time.sleep(1.0)

                stdout, stdout_merge_cut = self._merge_captures(stdout_parts)
                stderr, stderr_merge_cut = self._merge_captures(stderr_parts)
                self.db.refresh(item)
                if item.status == EXECUTION_STATUS_CANCELLED:
                    return
                result.pytest_exit_code = exit_code
                result.stdout = stdout
                result.stderr = stderr
                result.output_truncated = (
                    capture_cut or stdout_merge_cut or stderr_merge_cut
                )
                result.finished_at = datetime.now()
                result.process_pid = None
                result.process_group_id = None
                item.finished_at = result.finished_at
                if exit_code == 0:
                    item.status = EXECUTION_STATUS_SUCCESS
                    item.last_error = None
                else:
                    item.status = EXECUTION_STATUS_FAILED
                    item.last_error = self._failure_summary(exit_code, stderr, stdout)
                self.db.commit()
            finally:
                if result.process_group_id:
                    self._terminate_process_group(result.process_group_id)
                    result.process_pid = None
                    result.process_group_id = None
                    self.db.commit()
                self.process_group_id = None
                signal.signal(signal.SIGTERM, previous_sigterm_handler)

    @staticmethod
    def _extract_embedded_case(content: bytes) -> dict:
        try:
            module = ast.parse(content.decode("utf-8-sig"), filename="appium_script.py")
            case_node = next(
                node.value
                for node in module.body
                if isinstance(node, ast.Assign)
                and any(
                    isinstance(target, ast.Name) and target.id == "CASE"
                    for target in node.targets
                )
            )
            case = ast.literal_eval(case_node)
        except (UnicodeDecodeError, SyntaxError, StopIteration, ValueError, TypeError) as exc:
            raise RuntimeError(f"测试脚本结构无效，无法读取 CASE: {exc}") from exc
        if not isinstance(case, dict):
            raise RuntimeError("测试脚本结构无效，CASE 必须是字典")
        return case

    @classmethod
    def _upgrade_script_engine(
        cls, content: bytes, platform: str, format_version: int
    ) -> bytes:
        """把需要兼容启动授权弹窗的存量脚本升级到当前模板。"""
        normalized_platform = str(platform or "").lower()
        if normalized_platform == "ios":
            return cls._upgrade_ios_script_engine(content, platform, format_version)
        if (
            normalized_platform != "android"
            or int(format_version or 0) >= SCRIPT_FORMAT_VERSION
        ):
            return content

        case = cls._extract_embedded_case(content)
        if str(case.get("platform") or "").lower() != "android":
            raise RuntimeError("Android 脚本元数据与 CASE 平台不一致")
        payload = pprint.pformat(case, width=120, sort_dicts=False)
        contracts = pprint.pformat(STEP_ACTION_CONTRACTS, width=100)
        rendered = (
            SCRIPT_TEMPLATE.replace("__CASE_DATA__", payload)
            .replace("__STEP_ACTION_CONTRACTS__", contracts)
        )
        if "__CASE_DATA__" in rendered or "__STEP_ACTION_CONTRACTS__" in rendered:
            raise RuntimeError("Android 脚本引擎升级失败：模板占位符未完整替换")
        upgraded = rendered.encode("utf-8")
        if cls._extract_embedded_case(upgraded) != case:
            raise RuntimeError("Android 脚本引擎升级改变了 CASE 业务数据")
        ast.parse(rendered, filename="upgraded_android_appium_script.py")
        return upgraded

    @classmethod
    def _upgrade_ios_script_engine(
        cls, content: bytes, platform: str, format_version: int
    ) -> bytes:
        """在临时目录用当前引擎运行 v55/v56 iOS CASE，不改 OSS 原文。"""
        if (
            str(platform or "").lower() != "ios"
            or int(format_version or 0) >= IOS_CURRENT_ENGINE_TEMPLATE_VERSION
            or int(format_version or 0) < IOS_WDA_RECOVERY_TEMPLATE_VERSION
        ):
            return content
        case = cls._extract_embedded_case(content)
        if str(case.get("platform") or "").lower() != "ios":
            raise RuntimeError("iOS 脚本元数据与 CASE 平台不一致")
        case["steps"] = enrich_step_action_postconditions(
            case.get("steps") or []
        )
        payload = pprint.pformat(case, width=120, sort_dicts=False)
        contracts = pprint.pformat(STEP_ACTION_CONTRACTS, width=100)
        rendered = (
            SCRIPT_TEMPLATE.replace("__CASE_DATA__", payload)
            .replace("__STEP_ACTION_CONTRACTS__", contracts)
        )
        if "__CASE_DATA__" in rendered or "__STEP_ACTION_CONTRACTS__" in rendered:
            raise RuntimeError("iOS 脚本引擎升级失败：模板占位符未完整替换")
        upgraded = rendered.encode("utf-8")
        if cls._extract_embedded_case(upgraded) != case:
            raise RuntimeError("iOS 脚本引擎升级改变了 CASE 业务数据")
        ast.parse(rendered, filename="upgraded_ios_appium_script.py")
        return upgraded

    @staticmethod
    def _validate_embedded_case_contract(content: bytes) -> None:
        """在连接设备前拒绝步骤描述与实际动作不一致的历史脚本。"""
        case = ScriptTestExecutor._extract_embedded_case(content)

        # 与生成端同源，避免三处拷贝各自漂移
        from app.services.appium_script_service import STEP_ACTION_CONTRACTS

        contracts = STEP_ACTION_CONTRACTS
        for step in case.get("steps") or []:
            description = str(step.get("description") or "").lower()
            kinds = {
                str(action.get("action") or "").lower().strip()
                for action in step.get("actions") or []
                if isinstance(action, dict) and not action.get("optional")
            }
            for pattern, expected, intent_name in contracts:
                if re.search(pattern, description) and not kinds.intersection(expected):
                    raise RuntimeError(
                        "测试脚本动作轨迹不完整，拒绝连接设备执行 | "
                        f"阶段={step.get('phase')} | 步骤={step.get('step_order')} "
                        f"{step.get('description')} | 描述要求={intent_name} | "
                        f"实际动作={sorted(kinds) or ['空动作']}"
                    )

    @staticmethod
    def _ios_runtime_capabilities(device, db=None) -> dict:
        """按设备所属宿主机探测 WDA，并注入同一套会话能力。"""
        import requests

        agent_url = ios_device_agent_url(device.appium_server_url)
        session = requests.Session()
        session.trust_env = False
        if db is not None:
            xcode_config = resolve_ios_xcode_config(db, device.appium_server_url)
        else:
            xcode_config = {
                "org_id": str(settings.IOS_XCODE_ORG_ID or "").strip(),
                "signing_id": str(settings.IOS_XCODE_SIGNING_ID or "Apple Development").strip(),
                "keychain_password": str(settings.IOS_KEYCHAIN_PASSWORD or "").strip(),
            }
        try:
            password = str(xcode_config.get("keychain_password") or "").strip()
            session.post(
                f"{agent_url}/ios/unlock-keychain",
                json={"password": password} if password else {},
                timeout=20,
            )
        except Exception:
            pass
        capabilities = ios_wda_capabilities(
            device_id=device.id,
            udid=device.udid,
            device_name=device.name,
            use_prebuilt_wda=False,
        )
        try:
            session.post(
                f"{agent_url}/ios/kill-port",
                json={"port": capabilities["appium:wdaLocalPort"]},
                timeout=10,
            )
        except Exception:
            pass
        use_prebuilt = False
        try:
            response = session.get(
                f"{agent_url}/ios/find-wda",
                params={"udid": device.udid},
                timeout=25,
            )
            if response.status_code == 200:
                use_prebuilt = bool(response.json().get("bundle_ids"))
        except Exception:
            pass
        capabilities["appium:usePrebuiltWDA"] = use_prebuilt
        if xcode_config["org_id"]:
            capabilities["appium:xcodeOrgId"] = xcode_config["org_id"]
            capabilities["appium:xcodeSigningId"] = xcode_config["signing_id"]
        return capabilities

    @staticmethod
    def _runtime_overrides(item: ExecutionDevice, db=None) -> dict:
        device = item.device
        platform = device.platform.value.lower()
        execution = item.execution
        if platform == "web":
            browser_cfg = dict(getattr(device, "browser_config", None) or {})
            ws_endpoint = (
                str(browser_cfg.get("ws_endpoint") or "").strip()
                or (
                    str(device.appium_server_url or "").strip()
                    if str(device.appium_server_url or "").startswith(("ws://", "wss://"))
                    else ""
                )
                or str(getattr(settings, "PLAYWRIGHT_SERVER_URL", "") or "").strip()
            )
            entry_url = (
                str(execution.web_version.bundle_id).strip()
                if getattr(execution, "web_version", None) and execution.web_version.bundle_id
                else ""
            )
            return {
                "entry_url": entry_url,
                "ws_endpoint": ws_endpoint,
                "browser_config": browser_cfg,
            }
        version = execution.android_version if platform == "android" else execution.ios_version
        capabilities = {
            "appium:udid": device.udid,
            "appium:deviceName": device.name,
        }
        if device.os_version:
            capabilities["appium:platformVersion"] = device.os_version
        if platform == "android":
            capabilities["appium:systemPort"] = 8200 + (int(device.id) % 1000)
            # 兼容禁止 shell 写入 hidden_api_policy 的 Android 定制系统。该错误不影响
            # UiAutomator2 的实际运行，且必须在安装会话创建前通过 runtime 注入。
            capabilities["appium:ignoreHiddenApiPolicyError"] = True
            capabilities["appium:settings[enforceXPath1]"] = True
            capabilities["appium:settings[enableNotificationListener]"] = False
            capabilities["appium:settings[enableMultiWindows]"] = True
        else:
            capabilities.update(
                ScriptTestExecutor._ios_runtime_capabilities(device, db=db)
            )
        runtime = {
            "server_url": device.appium_server_url,
            "capabilities": capabilities,
        }
        if version:
            raw_bundle_id = str(version.bundle_id or "").strip()
            bundle_id = raw_bundle_id
            app_activity = ""
            if platform == "android" and "/" in raw_bundle_id:
                bundle_id, app_activity = (part.strip() for part in raw_bundle_id.split("/", 1))
            runtime["bundle_id"] = bundle_id
            runtime["install_url"] = version.install_url or ""
            if platform == "android":
                runtime["app_activity"] = app_activity
        return runtime

    @staticmethod
    def _read_capture(path: str) -> tuple[str, bool]:
        size = os.path.getsize(path) if os.path.exists(path) else 0
        with open(path, "rb") as file:
            data = file.read(MAX_CAPTURE_BYTES)
        return data.decode("utf-8", errors="replace"), size > MAX_CAPTURE_BYTES

    @staticmethod
    def _merge_captures(parts: list[str]) -> tuple[str, bool]:
        """合并多次 pytest 输出，并保留首尾证据且不突破存储上限。"""
        text = "\n".join(part for part in parts if part)
        data = text.encode("utf-8", errors="replace")
        if len(data) <= MAX_CAPTURE_BYTES:
            return text, False
        marker = b"\n... merged pytest output truncated ...\n"
        remaining = MAX_CAPTURE_BYTES - len(marker)
        head_size = remaining // 2
        tail_size = remaining - head_size
        merged = data[:head_size] + marker + data[-tail_size:]
        return merged.decode("utf-8", errors="replace"), True

    @staticmethod
    def _is_retryable_legacy_install_failure(
        exit_code: int, stdout: str, stderr: str
    ) -> bool:
        """仅允许在 fixture 安装阶段的瞬时网络失败后重启历史脚本。"""
        if exit_code == 0:
            return False
        output = f"{stdout}\n{stderr}".lower()
        setup_failure = (
            ("error at setup of test_case" in output or "test setup failed" in output)
            and ("reinstall_app" in output or "应用重装失败" in output)
        )
        if not setup_failure:
            return False
        if any(marker.lower() in output for marker in STEP_EXECUTION_MARKERS):
            return False
        return any(marker in output for marker in INSTALL_NETWORK_RETRY_MARKERS)

    @staticmethod
    def _is_retryable_legacy_ios_wda_failure(
        exit_code: int, stdout: str, stderr: str
    ) -> bool:
        """只识别尚未进入业务步骤的 iOS WDA 会话创建失败。"""
        if exit_code == 0:
            return False
        output = f"{stdout}\n{stderr}".lower()
        setup_failure = (
            "error at setup of test_case" in output
            or "test setup failed" in output
        )
        if not setup_failure:
            return False
        if any(marker.lower() in output for marker in STEP_EXECUTION_MARKERS):
            return False
        return any(marker in output for marker in IOS_WDA_RECOVERABLE_MARKERS)

    @staticmethod
    def _recover_legacy_ios_wda(device, runtime: dict, output: str) -> None:
        """按 AI 链路处理旧脚本的 WDA 错误，并将重试切换为构建分支。"""
        import requests

        agent_url = ios_device_agent_url(device.appium_server_url)
        session = requests.Session()
        session.trust_env = False
        lowered = output.lower()
        if any(marker in lowered for marker in IOS_WDA_SIGNATURE_MARKERS):
            bundle_ids = {
                "com.facebook.WebDriverAgentRunner.xctrunner",
                "com.facebook.WebDriverAgentRunner",
            }
            try:
                response = session.get(
                    f"{agent_url}/ios/find-wda",
                    params={"udid": device.udid},
                    timeout=25,
                )
                if response.status_code == 200:
                    bundle_ids.update(response.json().get("bundle_ids") or [])
            except Exception:
                pass
            for bundle_id in sorted(bundle_ids):
                try:
                    session.post(
                        f"{agent_url}/ios/uninstall",
                        json={"udid": device.udid, "bundle_id": bundle_id},
                        timeout=35,
                    )
                except Exception:
                    pass
        else:
            try:
                session.post(
                    f"{agent_url}/ios/kill-port",
                    json={
                        "port": runtime["capabilities"].get(
                            "appium:wdaLocalPort", 8100
                        )
                    },
                    timeout=10,
                )
            except Exception:
                pass
        runtime["capabilities"]["appium:usePrebuiltWDA"] = False

    @staticmethod
    def _failure_summary(exit_code: int, stderr: str, stdout: str) -> str:
        output = (stderr.strip() or stdout.strip())[-4000:]
        return f"pytest 执行失败，退出码 {exit_code}\n{output}"

    @staticmethod
    def _terminate_process_group(process_group_id: int | None) -> None:
        if not process_group_id:
            return
        try:
            os.killpg(process_group_id, signal.SIGTERM)
        except ProcessLookupError:
            return
        except OSError:
            return
