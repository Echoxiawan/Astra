"""把当前 Appium 脚本的元素化 CASE 无损封装到最新独立脚本引擎。

默认仅预演。传入 ``--apply`` 后，为每份变化脚本创建新 OSS 对象，回读并
校验后在单个数据库事务中切换当前脚本元数据；旧 OSS 对象始终保留。
"""
from __future__ import annotations

import argparse
import ast
import copy
import hashlib
import importlib.util
import pprint
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Sequence


BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

ELEMENT_ACTIONS = {"click", "tap", "input", "type", "swipe", "scroll", "long_press"}
SHELL_ACTIONS = {"clear_app_data", "grant_permissions", "reset_app"}
INDEPENDENT_ACTIONS = {
    "wait", "open_url", "deeplink", "scheme", "restart_app",
    "uninstall_app",
}
COORDINATE_KEYS = {"coordinate", "x", "y", "start_x", "start_y", "end_x", "end_y", "bounds"}
COORDINATE_STRATEGIES = {"coordinate", "coordinates", "point", "bounds"}


def assigned_literal(source: str, name: str, filename: str) -> Any:
    module = ast.parse(source, filename=filename)
    for node in module.body:
        if not isinstance(node, ast.Assign):
            continue
        if any(isinstance(target, ast.Name) and target.id == name for target in node.targets):
            return ast.literal_eval(node.value)
    raise RuntimeError(f"{filename} 缺少常量 {name}")


def template_bundle(path: Path) -> tuple[int, str, tuple, Any]:
    filename = str(path)
    source = path.read_text(encoding="utf-8")
    spec = importlib.util.spec_from_file_location("appium_script_service_migration_target", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"无法加载模板源码: {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return (
        int(assigned_literal(source, "SCRIPT_FORMAT_VERSION", filename)),
        str(assigned_literal(source, "SCRIPT_TEMPLATE", filename)),
        tuple(assigned_literal(source, "STEP_ACTION_CONTRACTS", filename)),
        module.enrich_step_action_postconditions,
    )


def extract_case(content: bytes, filename: str = "appium_script.py") -> dict:
    text = content.decode("utf-8-sig")
    value = assigned_literal(text, "CASE", filename)
    if not isinstance(value, dict):
        raise RuntimeError("CASE 必须是字典")
    return value


def validate_element_case(case: dict, platform: str | None = None) -> None:
    actual_platform = str(case.get("platform") or "").lower()
    if actual_platform not in {"android", "ios"}:
        raise RuntimeError(f"CASE 平台无效: {actual_platform or '未指定'}")
    if platform and actual_platform != platform:
        raise RuntimeError(
            f"CASE 平台与迁移目标不一致: {actual_platform} != {platform}"
        )
    for step in case.get("steps") or []:
        context = f"{step.get('phase')} 步骤 {step.get('step_order')}"
        for index, action in enumerate(step.get("actions") or [], start=1):
            if not isinstance(action, dict):
                raise RuntimeError(f"{context} 动作 {index} 结构无效")
            kind = str(action.get("action") or "").lower()
            if kind in SHELL_ACTIONS:
                raise RuntimeError(f"{context} 动作 {index} 依赖 adb_shell: {kind}")
            if COORDINATE_KEYS.intersection(action):
                raise RuntimeError(f"{context} 动作 {index} 含坐标字段")
            if str(action.get("target_type") or "").lower() == "coordinate":
                raise RuntimeError(f"{context} 动作 {index} 使用坐标目标")
            if kind not in ELEMENT_ACTIONS | INDEPENDENT_ACTIONS:
                raise RuntimeError(f"{context} 动作 {index} 类型无效: {kind}")
            if kind in {"input", "type"} and not str(action.get("text") or ""):
                raise RuntimeError(f"{context} 动作 {index} 缺少非空 text")
            if kind in {"swipe", "scroll"} and str(
                action.get("swipe_direction") or ""
            ).lower() not in {"up", "down", "left", "right"}:
                raise RuntimeError(f"{context} 动作 {index} 滑动方向无效")
            if kind in {"open_url", "deeplink", "scheme"} and not str(
                action.get("url") or ""
            ).strip():
                raise RuntimeError(f"{context} 动作 {index} 缺少 url")
            if action.get("postcondition_locator") and action.get("postcondition_assertion"):
                raise RuntimeError(f"{context} 动作 {index} 同时包含两种转场证据")
            if kind not in ELEMENT_ACTIONS:
                continue
            locator = action.get("locator")
            if not isinstance(locator, dict):
                raise RuntimeError(f"{context} 动作 {index} 缺少元素定位器")
            strategy = str(locator.get("strategy") or "").strip().lower()
            value = str(locator.get("value") or "").strip()
            if not strategy or not value:
                raise RuntimeError(f"{context} 动作 {index} 的元素定位器不完整")
            if strategy in COORDINATE_STRATEGIES:
                raise RuntimeError(f"{context} 动作 {index} 使用坐标定位器")
        assertion = step.get("assertion")
        if assertion:
            locator = assertion.get("locator") if isinstance(assertion, dict) else None
            if not isinstance(locator, dict) or not str(locator.get("strategy") or "").strip() or not str(locator.get("value") or "").strip():
                raise RuntimeError(f"{context} 的断言定位器不完整")
            if str(locator["strategy"]).lower() in COORDINATE_STRATEGIES:
                raise RuntimeError(f"{context} 使用坐标断言定位器")


def render_case(
    case: dict, template: str, contracts: tuple, platform: str | None = None
) -> bytes:
    validate_element_case(case, platform)
    payload = pprint.pformat(case, width=120, sort_dicts=False)
    contracts_literal = pprint.pformat(contracts, width=100)
    rendered = (
        template.replace("__CASE_DATA__", payload)
        .replace("__STEP_ACTION_CONTRACTS__", contracts_literal)
    )
    if "__CASE_DATA__" in rendered or "__STEP_ACTION_CONTRACTS__" in rendered:
        raise RuntimeError("模板占位符未完整替换")
    content = rendered.encode("utf-8")
    filename = f"migrated_{platform or case.get('platform')}_script.py"
    ast.parse(rendered, filename=filename)
    compile(rendered, filename, "exec")
    if extract_case(content, filename) != case:
        raise RuntimeError("迁移前后 CASE 数据不一致")
    return content


def validate_enriched_case(original: dict, enriched: dict) -> None:
    """只允许为动作新增/更新转场断言与安全重试标记。"""
    original_copy = copy.deepcopy(original)
    enriched_copy = copy.deepcopy(enriched)
    original_steps = original_copy.get("steps") or []
    enriched_steps = enriched_copy.get("steps") or []
    if len(original_steps) != len(enriched_steps):
        raise RuntimeError("迁移改变了步骤数量")
    for original_step, enriched_step in zip(original_steps, enriched_steps):
        original_actions = original_step.get("actions") or []
        enriched_actions = enriched_step.get("actions") or []
        if len(original_actions) != len(enriched_actions):
            raise RuntimeError("迁移改变了动作数量")
        for original_action, enriched_action in zip(original_actions, enriched_actions):
            original_action.pop("postcondition_locator", None)
            original_action.pop("postcondition_assertion", None)
            original_action.pop("allow_click_retry", None)
            original_action.pop("verify_keyboard_hidden", None)
            enriched_action.pop("postcondition_locator", None)
            enriched_action.pop("postcondition_assertion", None)
            enriched_action.pop("allow_click_retry", None)
            enriched_action.pop("verify_keyboard_hidden", None)
    if original_copy != enriched_copy:
        raise RuntimeError("迁移修改了转场校验以外的 CASE 业务数据")


def enrich_ios_runtime(case: dict, metadata: dict) -> None:
    """为旧 iOS CASE 补齐独立运行所需的 WDA 能力。

    设备 ID 优先取发布时固化的 system_preconditions；历史元数据缺失时按
    UDID 稳定散列端口。Team ID 和签名身份来自当前部署配置，不包含密码。
    """
    from app.config import settings
    from app.utils.ios_wda_capabilities import ios_wda_capabilities

    runtime = case.get("runtime")
    if not isinstance(runtime, dict):
        raise RuntimeError("iOS CASE 缺少 runtime")
    capabilities = runtime.get("capabilities")
    if not isinstance(capabilities, dict):
        raise RuntimeError("iOS CASE 缺少 runtime.capabilities")
    system = metadata.get("system_preconditions") or {}
    udid = str(capabilities.get("appium:udid") or "").strip()
    device_name = str(capabilities.get("appium:deviceName") or "").strip()
    capabilities.pop("appium:usePreinstalledWDA", None)
    capabilities.pop("appium:useNewWDA", None)
    capabilities.update(
        ios_wda_capabilities(
            device_id=system.get("device_id"),
            udid=udid,
            device_name=device_name,
            use_prebuilt_wda=True,
        )
    )
    if settings.IOS_XCODE_ORG_ID:
        capabilities["appium:xcodeOrgId"] = settings.IOS_XCODE_ORG_ID
        capabilities["appium:xcodeSigningId"] = settings.IOS_XCODE_SIGNING_ID


def migrated_key(old_key: str, stamp: str, version: int) -> str:
    path = Path(old_key)
    return str(path.with_name(f"{path.stem}.migrated_engine_v{version}_{stamp}{path.suffix}"))


def exclude_active_candidates(
    candidates: list[dict], active_rows: Sequence[tuple[Any, Any, Any]]
) -> tuple[list[dict], list[tuple[dict, list[str]]]]:
    """逐脚本排除仍被待执行或运行任务引用的候选。"""
    active_refs: dict[str, list[str]] = {}
    for result, device, execution in active_rows:
        active_refs.setdefault(result.script_key, []).append(
            f"execution={execution.id}/device={device.id}"
        )
    safe = []
    skipped = []
    for item in candidates:
        refs = active_refs.get(item["old_key"])
        if refs:
            skipped.append((item, refs))
        else:
            safe.append(item)
    return safe, skipped


def parse_args(argv: Sequence[str] | None = None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--case-id", type=int, action="append")
    parser.add_argument(
        "--platform", choices=("android", "ios"), default="android"
    )
    parser.add_argument("--language", default="english")
    parser.add_argument(
        "--preserve-case", action="store_true",
        help="仅替换执行引擎，保证迁移前后 CASE 完全相同",
    )
    parser.add_argument("--template-source", type=Path, required=True)
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    from app.core.script_test_executor import ScriptTestExecutor
    from app.database import SessionLocal
    from app.models.execution import Execution, ExecutionDevice, ScriptExecutionResult
    from app.models.test_case import TestCase
    from app.services.appium_script_service import get_script_variant, script_variant_key
    from app.services.oss_service import get_oss_service

    version, template, contracts, enrich_steps = template_bundle(args.template_source)
    if version < 47:
        raise RuntimeError(f"目标模板版本 {version} 过旧")
    db = SessionLocal()
    oss = get_oss_service()
    stamp = datetime.now().strftime("%Y%m%dT%H%M%S%f")
    candidates = []
    created_keys: list[str] = []
    try:
        query = db.query(TestCase).filter(TestCase.appium_scripts.isnot(None)).order_by(TestCase.id)
        if args.case_id:
            query = query.filter(TestCase.id.in_(set(args.case_id)))
        for test_case in query.all():
            metadata = get_script_variant(
                test_case.appium_scripts, args.platform, args.language
            )
            if not metadata or not metadata.get("key"):
                continue
            old_content = oss.get_file(metadata["key"])
            if old_content is None:
                raise RuntimeError(f"case={test_case.id} 的 OSS 脚本不存在")
            original_case = extract_case(old_content, metadata["key"])
            case = copy.deepcopy(original_case)
            if not args.preserve_case:
                case["steps"] = enrich_steps(case.get("steps") or [])
                validate_enriched_case(original_case, case)
                if args.platform == "ios":
                    enrich_ios_runtime(case, metadata)
            new_content = render_case(case, template, contracts, args.platform)
            if args.preserve_case and extract_case(
                new_content, f"case_{test_case.id}_migrated.py"
            ) != original_case:
                raise RuntimeError(
                    f"case={test_case.id} 纯引擎迁移改变了 CASE 数据"
                )
            ScriptTestExecutor._validate_embedded_case_contract(new_content)
            new_sha = hashlib.sha256(new_content).hexdigest()
            old_sha = hashlib.sha256(old_content).hexdigest()
            if new_sha == old_sha and int(metadata.get("format_version") or 0) == version and metadata.get("sha256") == new_sha:
                continue
            item = {
                "case_id": test_case.id, "old_key": metadata["key"],
                "old_sha": old_sha, "new_content": new_content, "new_sha": new_sha,
                "new_key": migrated_key(metadata["key"], stamp, version),
            }
            candidates.append(item)
            print(f"- case={test_case.id}: {item['old_key']} -> {item['new_key']}")

        old_keys = {item["old_key"] for item in candidates}
        active = (
            db.query(ScriptExecutionResult, ExecutionDevice, Execution)
            .join(ExecutionDevice, ScriptExecutionResult.execution_device_id == ExecutionDevice.id)
            .join(Execution, ExecutionDevice.execution_id == Execution.id)
            .filter(ScriptExecutionResult.script_key.in_(old_keys), ExecutionDevice.status.in_(["pending", "running"]))
            .all()
        ) if old_keys else []
        candidates, skipped = exclude_active_candidates(candidates, active)
        for item, refs in skipped:
            print(
                f"- 跳过 case={item['case_id']}：旧脚本仍被在途任务引用："
                + "、".join(refs)
            )
        if not args.apply:
            db.rollback()
            print(
                f"dry-run 完成：可安全迁移 {len(candidates)} 份"
                f" {args.platform} 脚本，跳过 {len(skipped)} 份在途脚本"
            )
            return 0

        for item in candidates:
            if oss.file_exists(item["new_key"]):
                raise RuntimeError(f"目标 OSS 对象已存在: {item['new_key']}")
            item["new_url"] = oss.upload_file(item["new_content"], item["new_key"], "text/x-python; charset=utf-8")
            created_keys.append(item["new_key"])
            downloaded = oss.get_file(item["new_key"])
            if downloaded is None or hashlib.sha256(downloaded).hexdigest() != item["new_sha"]:
                raise RuntimeError(f"case={item['case_id']} 新 OSS 对象回读校验失败")

        variant_key = script_variant_key(args.platform, args.language)
        migrated_at = datetime.now().isoformat()
        for item in candidates:
            locked = db.query(TestCase).filter(TestCase.id == item["case_id"]).populate_existing().with_for_update().one()
            scripts = dict(locked.appium_scripts or {})
            current = dict(scripts.get(variant_key) or {})
            if current.get("key") != item["old_key"]:
                raise RuntimeError(f"case={item['case_id']} 脚本已被并发更新")
            scripts[variant_key] = {
                **current, "key": item["new_key"], "url": item["new_url"],
                "format_version": version, "sha256": item["new_sha"],
                "migration": f"{args.platform}-engine-v{version}",
                "migrated_at": migrated_at,
                "migrated_from_key": item["old_key"], "migrated_from_sha256": item["old_sha"],
            }
            locked.appium_scripts = scripts
        db.commit()
        print(
            f"正式迁移完成：更新 {len(candidates)} 份 {args.platform} 脚本；"
            f"跳过 {len(skipped)} 份在途脚本；旧 OSS 对象均保留"
        )
        return 0
    except Exception:
        db.rollback()
        for key in created_keys:
            try:
                oss.delete_file(key)
            except Exception:
                pass
        raise
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
