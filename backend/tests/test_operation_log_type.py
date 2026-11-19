"""操作类型归一：细粒度动作名不得导致审计日志静默丢失。"""

import pytest

from app.core.decorators import OPERATION_TYPE_ALIASES, resolve_operation_type
from app.models.user import OperationTypeEnum


@pytest.mark.parametrize("value", [e.value for e in OperationTypeEnum])
def test_legal_values_pass_through(value):
    assert resolve_operation_type(value) is OperationTypeEnum(value)


@pytest.mark.parametrize(
    "value,expected",
    [
        ("execute_script", OperationTypeEnum.execute),
        ("retry", OperationTypeEnum.execute),
        ("notify_feishu", OperationTypeEnum.execute),
        ("cancel", OperationTypeEnum.update),
        ("batch_update", OperationTypeEnum.update),
        ("batch_delete", OperationTypeEnum.delete),
    ],
)
def test_registered_aliases_map_to_expected_enum(value, expected):
    assert resolve_operation_type(value) is expected


def test_unregistered_verb_root_is_inferred():
    """未登记但以合法动词为词根的新动作应被推断出来，而不是落兜底值。"""
    assert resolve_operation_type("batch_create") is OperationTypeEnum.create


def test_unrecognized_value_falls_back_instead_of_raising():
    """认不出也必须落库——粒度粗一点胜过整条日志消失。"""
    assert resolve_operation_type("publish_something") is OperationTypeEnum.update
    assert resolve_operation_type("") is OperationTypeEnum.update
    assert resolve_operation_type(None) is OperationTypeEnum.update


@pytest.mark.parametrize("value", sorted(OPERATION_TYPE_ALIASES))
def test_every_result_is_actually_persistable(value):
    """归一结果必须能通过 Enum 列校验，否则等于没修。"""
    resolved = resolve_operation_type(value)
    assert OperationTypeEnum(resolved.value) is resolved


def test_all_log_operation_call_sites_are_persistable():
    """扫描全部 @log_operation 调用点，杜绝再次出现写不进去的取值。"""
    import glob
    import re

    unpersistable = []
    for path in sorted(glob.glob("app/**/*.py", recursive=True)):
        with open(path, encoding="utf-8") as handle:
            for lineno, line in enumerate(handle, 1):
                match = re.search(
                    r"log_operation\(\s*['\"]([^'\"]+)['\"]\s*,\s*['\"]([^'\"]+)['\"]",
                    line,
                )
                if not match:
                    continue
                resolved = resolve_operation_type(match.group(2))
                try:
                    OperationTypeEnum(resolved.value)
                except ValueError:
                    unpersistable.append(f"{path}:{lineno} {match.group(2)}")

    assert unpersistable == []
