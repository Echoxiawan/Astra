"""为所有测试用例补充“重启APP”后置条件。

脚本只在用例尚未配置等价重启动作时追加：
``{"type": "action", "action": "重启APP"}``。已有后置条件保持原顺序；
历史纯文本会转换为标准结构化操作后再追加。无法安全识别的异常 JSON 结构不会
被覆盖。默认仅预演，必须显式传入 ``--apply`` 才会写数据库。

操作指令示例
============

以下命令均在 ``backend`` 目录执行。

1. 查看全部参数：

   ``python scripts/add_restart_app_postcondition.py --help``

2. 预演所有用例，不修改数据库：

   ``python scripts/add_restart_app_postcondition.py``

3. 为所有用例正式补充后置条件：

   ``python scripts/add_restart_app_postcondition.py --apply``

4. 只预演一个或多个指定用例：

   ``python scripts/add_restart_app_postcondition.py --case-id 101``

   ``python scripts/add_restart_app_postcondition.py --case-id 101 --case-id 102``

5. 只处理一个或多个指定状态：

   ``python scripts/add_restart_app_postcondition.py --status active``

   ``python scripts/add_restart_app_postcondition.py --status active --status draft``

   可选状态：``active``、``draft``、``skipped``、``deprecated``、``archived``。

6. 限制本次最多检查的用例数量：

   ``python scripts/add_restart_app_postcondition.py --limit 100``

7. 组合筛选并正式执行：

   ``python scripts/add_restart_app_postcondition.py --status active --limit 100 --apply``
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence


BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

RESTART_POSTCONDITION = {"type": "action", "action": "重启APP"}
# 与 TestExecutor.RESTART_APP_PATTERN 保持相同语义，确保“判定为已有”的指令
# 确实会被生产执行器当作 APP 重启动作处理。
RESTART_APP_PATTERN = re.compile(
    r"重启|restart.*app|relaunch|re.*launch|重新启动|关闭并重开",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class PostconditionUpdate:
    """单条用例的后置条件处理结果。"""

    status: str
    serialized: str | None
    reason: str


def _action_text(condition: dict[str, Any]) -> str:
    """读取结构化后置条件中的操作文本。"""
    if condition.get("type", "action") != "action":
        return ""
    value = condition.get("action")
    if value is None:
        value = condition.get("content")
    return str(value or "").strip()


def has_restart_app_condition(conditions: Sequence[dict[str, Any]]) -> bool:
    """判断条件列表是否已有生产执行器可识别的 APP 重启动作。"""
    return any(
        RESTART_APP_PATTERN.search(_action_text(condition))
        for condition in conditions
        if isinstance(condition, dict)
    )


def _parse_postconditions(raw_value: str | None) -> tuple[list[dict[str, Any]] | None, bool, str]:
    """解析并规范化后置条件。

    返回 ``(条件列表, 是否发生格式规范化, 错误原因)``。条件为 ``None`` 表示
    原数据结构不安全，调用方必须跳过，不能覆盖。
    """
    raw_text = str(raw_value or "").strip()
    if not raw_text:
        return [], False, ""

    try:
        parsed = json.loads(raw_text)
    except (json.JSONDecodeError, TypeError):
        return [{"type": "action", "action": raw_text}], True, ""

    if isinstance(parsed, dict):
        return [parsed], True, ""
    if isinstance(parsed, str) and parsed.strip():
        return [{"type": "action", "action": parsed.strip()}], True, ""
    if not isinstance(parsed, list):
        return None, False, f"不支持的 JSON 根类型: {type(parsed).__name__}"
    if not all(isinstance(item, dict) for item in parsed):
        return None, False, "JSON 数组包含非对象元素"
    return [dict(item) for item in parsed], False, ""


def build_postcondition_update(raw_value: str | None) -> PostconditionUpdate:
    """计算一条用例的安全更新结果，不访问数据库。"""
    conditions, normalized, error = _parse_postconditions(raw_value)
    if conditions is None:
        return PostconditionUpdate("invalid", None, error)

    if has_restart_app_condition(conditions):
        if not normalized:
            return PostconditionUpdate("existing", None, "已有重启 APP 后置条件")
        serialized = json.dumps(conditions, ensure_ascii=False, separators=(",", ":"))
        return PostconditionUpdate("normalized", serialized, "已有重启动作，仅规范化历史格式")

    conditions.append(dict(RESTART_POSTCONDITION))
    serialized = json.dumps(conditions, ensure_ascii=False, separators=(",", ":"))
    return PostconditionUpdate("added", serialized, "已追加重启 APP 后置条件")


def parse_args(argv: Sequence[str] | None = None):
    parser = argparse.ArgumentParser(
        description="为所有测试用例补充重启 APP 后置条件，已有则跳过"
    )
    parser.add_argument("--apply", action="store_true", help="正式写入数据库；默认仅预演")
    parser.add_argument("--case-id", type=int, action="append", help="只处理指定用例，可重复")
    parser.add_argument(
        "--status",
        choices=("active", "draft", "skipped", "deprecated", "archived"),
        action="append",
        help="只处理指定状态，可重复；默认处理全部状态",
    )
    parser.add_argument("--limit", type=int, default=None, help="最多检查多少条用例")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    if args.limit is not None and args.limit <= 0:
        print("--limit 必须大于 0", file=sys.stderr)
        return 2

    from app.database import SessionLocal
    from app.models.test_case import TestCase, TestCaseStatusEnum

    db = SessionLocal()
    try:
        query = db.query(TestCase).order_by(TestCase.id)
        if args.case_id:
            query = query.filter(TestCase.id.in_(set(args.case_id)))
        if args.status:
            query = query.filter(
                TestCase.status.in_({TestCaseStatusEnum(value) for value in args.status})
            )
        if args.apply:
            query = query.with_for_update()
        if args.limit is not None:
            query = query.limit(args.limit)
        cases = query.all()

        counts = {"added": 0, "normalized": 0, "existing": 0, "invalid": 0}
        for test_case in cases:
            result = build_postcondition_update(test_case.postconditions)
            counts[result.status] += 1
            print(
                f"- case={test_case.id}, title={test_case.title!r}, "
                f"status={result.status}: {result.reason}"
            )
            if args.apply and result.serialized is not None:
                test_case.postconditions = result.serialized

        if args.apply:
            db.commit()
            mode = "正式执行完成"
        else:
            db.rollback()
            mode = "dry-run 完成，未修改数据库"

        print(
            f"{mode}：检查 {len(cases)} 条，追加 {counts['added']} 条，"
            f"规范化 {counts['normalized']} 条，已有 {counts['existing']} 条，"
            f"异常跳过 {counts['invalid']} 条"
        )
        return 0 if counts["invalid"] == 0 else 1
    except Exception as exc:
        db.rollback()
        print(f"批量补充后置条件失败：{exc}", file=sys.stderr)
        return 1
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
