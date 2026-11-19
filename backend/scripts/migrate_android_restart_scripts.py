"""迁移当前 Android 独立脚本中的旧 APP 重启实现。

默认仅预演。传入 ``--apply`` 后，为每份受影响脚本创建新的 OSS 对象，完整
回读并校验后，以单个数据库事务切换脚本元数据。旧 OSS 对象始终保留。
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import sys
from datetime import datetime
from pathlib import Path
from typing import Sequence


BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

MIGRATION_NAME = "android-restart-v47"
OLD_RESTART_BLOCK = (
    '        elif kind == "restart_app":\n'
    '            driver.terminate_app(RUNTIME["bundle_id"])\n'
    '            driver.activate_app(RUNTIME["bundle_id"])\n'
)
NEW_RESTART_BLOCK = (
    '        elif kind == "restart_app":\n'
    '            restart_app_safely(driver)\n'
)
HELPER_NAMES = ("app_state", "wait_for_app_state", "restart_app_safely")
INSERT_BEFORE = "def is_android_xpath_engine_error"


def _line_offsets(content: bytes) -> list[int]:
    offsets = [0]
    for line in content.splitlines(keepends=True):
        offsets.append(offsets[-1] + len(line))
    return offsets


def _node_bytes(content: bytes, node: ast.AST) -> bytes:
    offsets = _line_offsets(content)
    start = offsets[node.lineno - 1] + node.col_offset
    end = offsets[node.end_lineno - 1] + node.end_col_offset
    return content[start:end]


def _node_span(content: bytes, node: ast.AST) -> tuple[int, int]:
    offsets = _line_offsets(content)
    return (
        offsets[node.lineno - 1] + node.col_offset,
        offsets[node.end_lineno - 1] + node.end_col_offset,
    )


def restart_helper_source(template: str) -> bytes:
    """从当前模板提取重启辅助函数，迁移与新脚本共用唯一实现。"""
    content = template.encode("utf-8")
    module = ast.parse(template, filename="appium_script_template.py")
    functions = {
        node.name: node
        for node in module.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    missing = [name for name in HELPER_NAMES if name not in functions]
    if missing:
        raise RuntimeError("当前模板缺少重启辅助函数: " + "、".join(missing))
    return b"\n\n".join(_node_bytes(content, functions[name]) for name in HELPER_NAMES) + b"\n\n"


def _replace_existing_helpers(content: bytes, helpers: bytes) -> tuple[bytes, bool]:
    """把已迁移脚本中的重启 helper 原位升级为当前模板实现。"""
    module = ast.parse(content.decode("utf-8"), filename="appium_script.py")
    helper_module = ast.parse(helpers.decode("utf-8"), filename="restart_helpers.py")
    existing = {
        node.name: node for node in module.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name in HELPER_NAMES
    }
    replacements = {
        node.name: _node_bytes(helpers, node) for node in helper_module.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name in HELPER_NAMES
    }
    if set(existing) != set(HELPER_NAMES):
        missing = sorted(set(HELPER_NAMES) - set(existing))
        raise RuntimeError("已有重启实现缺少辅助函数: " + "、".join(missing))
    updated = content
    changed = False
    for name, node in sorted(
        existing.items(), key=lambda item: _node_span(content, item[1])[0], reverse=True
    ):
        start, end = _node_span(content, node)
        replacement = replacements[name]
        if content[start:end] != replacement:
            updated = updated[:start] + replacement + updated[end:]
            changed = True
    return updated, changed


def has_restart_action(content: bytes) -> bool:
    module = ast.parse(content.decode("utf-8-sig"), filename="appium_script.py")
    assignment = next(
        (
            node for node in module.body
            if isinstance(node, ast.Assign)
            and any(isinstance(target, ast.Name) and target.id == "CASE" for target in node.targets)
        ),
        None,
    )
    if assignment is None:
        raise RuntimeError("脚本缺少 CASE 数据")
    case = ast.literal_eval(assignment.value)
    for step in case.get("steps") or []:
        for action in step.get("actions") or []:
            if isinstance(action, dict) and action.get("action") == "restart_app":
                return True
    return False


def patch_restart_script(content: bytes, helpers: bytes) -> tuple[bytes, bool]:
    """精确迁移旧重启块；返回（新内容，是否发生修改）。"""
    raw = content[3:] if content.startswith(b"\xef\xbb\xbf") else content
    text = raw.decode("utf-8")
    ast.parse(text, filename="appium_script.py")
    if not has_restart_action(raw):
        return raw, False
    if "def restart_app_safely" in text:
        migrated, changed = _replace_existing_helpers(raw, helpers)
        if changed:
            ast.parse(migrated.decode("utf-8"), filename="migrated_appium_script.py")
            compile(migrated.decode("utf-8"), "migrated_appium_script.py", "exec")
        return migrated, changed
    count = text.count(OLD_RESTART_BLOCK)
    if count != 1:
        raise RuntimeError(f"旧重启实现应唯一命中，实际命中 {count} 次")
    anchor_count = text.count(INSERT_BEFORE)
    if anchor_count != 1:
        raise RuntimeError(f"辅助函数插入锚点应唯一命中，实际命中 {anchor_count} 次")
    migrated = text.replace(OLD_RESTART_BLOCK, NEW_RESTART_BLOCK, 1)
    migrated = migrated.replace(INSERT_BEFORE, helpers.decode("utf-8") + INSERT_BEFORE, 1)
    ast.parse(migrated, filename="migrated_appium_script.py")
    compile(migrated, "migrated_appium_script.py", "exec")
    return migrated.encode("utf-8"), True


def migrated_key(old_key: str, stamp: str) -> str:
    path = Path(old_key)
    return str(path.with_name(f"{path.stem}.migrated_restart_v47_{stamp}{path.suffix}"))


def template_from_source(path: Path) -> tuple[int, str]:
    """从待发布服务源码中读取版本和模板，支持不重启服务的独立脚本迁移。"""
    source = path.read_text(encoding="utf-8")
    module = ast.parse(source, filename=str(path))
    values = {}
    for node in module.body:
        if not isinstance(node, ast.Assign):
            continue
        for target in node.targets:
            if isinstance(target, ast.Name) and target.id in {
                "SCRIPT_FORMAT_VERSION", "SCRIPT_TEMPLATE",
            }:
                values[target.id] = ast.literal_eval(node.value)
    missing = {"SCRIPT_FORMAT_VERSION", "SCRIPT_TEMPLATE"} - set(values)
    if missing:
        raise RuntimeError("模板源码缺少常量: " + "、".join(sorted(missing)))
    return int(values["SCRIPT_FORMAT_VERSION"]), str(values["SCRIPT_TEMPLATE"])


def parse_args(argv: Sequence[str] | None = None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="正式上传并切换脚本元数据")
    parser.add_argument("--case-id", type=int, action="append", help="只处理指定用例，可重复")
    parser.add_argument("--language", default="english")
    parser.add_argument(
        "--template-source", type=Path,
        help="从指定的 appium_script_service.py 读取待发布模板，不依赖运行中服务版本",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    from app.database import SessionLocal
    from app.models.execution import Execution, ExecutionDevice, ScriptExecutionResult
    from app.models.test_case import TestCase
    from app.services.appium_script_service import (
        SCRIPT_FORMAT_VERSION, SCRIPT_TEMPLATE, get_script_variant, script_variant_key,
    )
    from app.services.oss_service import get_oss_service
    from app.core.script_test_executor import ScriptTestExecutor

    target_version, template = (
        template_from_source(args.template_source)
        if args.template_source else (SCRIPT_FORMAT_VERSION, SCRIPT_TEMPLATE)
    )
    if target_version < 47:
        raise RuntimeError(f"目标模板版本 {target_version} 尚未包含 Android 重启修复")
    db = SessionLocal()
    oss = get_oss_service()
    helpers = restart_helper_source(template)
    stamp = datetime.now().strftime("%Y%m%dT%H%M%S%f")
    candidates = []
    created_keys: list[str] = []
    try:
        query = db.query(TestCase).filter(TestCase.appium_scripts.isnot(None)).order_by(TestCase.id)
        if args.case_id:
            query = query.filter(TestCase.id.in_(set(args.case_id)))
        for test_case in query.all():
            metadata = get_script_variant(test_case.appium_scripts, "android", args.language)
            if not metadata or not metadata.get("key"):
                continue
            content = oss.get_file(metadata["key"])
            if content is None:
                raise RuntimeError(f"case={test_case.id} 的 OSS 脚本不存在: {metadata['key']}")
            migrated, changed = patch_restart_script(content, helpers)
            if not changed:
                continue
            ScriptTestExecutor._validate_embedded_case_contract(migrated)
            candidates.append({
                "case_id": test_case.id,
                "old_metadata": dict(metadata),
                "old_key": metadata["key"],
                "new_key": migrated_key(metadata["key"], stamp),
                "content": migrated,
                "sha256": hashlib.sha256(migrated).hexdigest(),
            })
            print(f"- case={test_case.id}: {metadata['key']} -> {candidates[-1]['new_key']}")

        old_keys = {item["old_key"] for item in candidates}
        active = (
            db.query(ScriptExecutionResult, ExecutionDevice, Execution)
            .join(ExecutionDevice, ScriptExecutionResult.execution_device_id == ExecutionDevice.id)
            .join(Execution, ExecutionDevice.execution_id == Execution.id)
            .filter(
                ScriptExecutionResult.script_key.in_(old_keys),
                ExecutionDevice.status.in_(["pending", "running"]),
            )
            .all()
        ) if old_keys else []
        if active:
            ids = [f"execution={execution.id}/device={device.id}" for _, device, execution in active]
            raise RuntimeError("存在待执行或运行中的旧脚本引用，拒绝迁移: " + "、".join(ids))

        if not args.apply:
            db.rollback()
            print(f"dry-run 完成：可安全迁移 {len(candidates)} 份 Android 脚本")
            return 0

        if not oss.is_enabled():
            raise RuntimeError("OSS 未启用")
        for item in candidates:
            if oss.file_exists(item["new_key"]):
                raise RuntimeError(f"目标 OSS 对象已存在: {item['new_key']}")
            item["new_url"] = oss.upload_file(
                item["content"], item["new_key"], "text/x-python; charset=utf-8"
            )
            created_keys.append(item["new_key"])
            downloaded = oss.get_file(item["new_key"])
            if downloaded is None or hashlib.sha256(downloaded).hexdigest() != item["sha256"]:
                raise RuntimeError(f"case={item['case_id']} 新 OSS 对象回读校验失败")

        variant_key = script_variant_key("android", args.language)
        migrated_at = datetime.now().isoformat()
        for item in candidates:
            locked = (
                db.query(TestCase).filter(TestCase.id == item["case_id"])
                .populate_existing().with_for_update().one()
            )
            scripts = dict(locked.appium_scripts or {})
            current = dict(scripts.get(variant_key) or {})
            if current.get("key") != item["old_key"]:
                raise RuntimeError(f"case={item['case_id']} 脚本已被并发更新，终止迁移")
            scripts[variant_key] = {
                **current,
                "key": item["new_key"],
                "url": item["new_url"],
                "format_version": target_version,
                "migration": MIGRATION_NAME,
                "migrated_at": migrated_at,
                "migrated_from_key": item["old_key"],
                "sha256": item["sha256"],
            }
            locked.appium_scripts = scripts
        db.commit()
        print(f"正式迁移完成：更新 {len(candidates)} 份 Android 脚本；旧 OSS 对象均保留")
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
