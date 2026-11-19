import json
from typing import Optional

from sqlalchemy.orm import Session

from app.models.test_case import TestCase, TestStep
from app.models.test_suite import TestSuite


def _planned_steps_from_case(case: Optional[TestCase], phase: str) -> list[dict]:
    """把用例当前步骤固化为执行时快照。"""
    if not case:
        return []

    steps = sorted(case.steps or [], key=lambda step: step.step_order or 0)
    return [
        {
            "id": None,
            "execution_device_id": None,
            "test_step_id": step.id,
            "step_order": step.step_order,
            "status": "pending",
            "error_message": None,
            "from_cache": False,
            "duration_ms": None,
            "main_screenshot_path": None,
            "step_action": step.action,
            "step_expected": step.expected_result,
            "expected_image_url": step.expected_image_url,
            "phase": phase,
            "ref_case_id": case.id if phase != "main" else None,
            "ref_case_title": case.title if phase != "main" else None,
        }
        for step in steps
    ]


def _load_structured_conditions(conditions_text: Optional[str]) -> list[dict]:
    if not conditions_text:
        return []

    try:
        conditions = json.loads(conditions_text)
    except (json.JSONDecodeError, TypeError):
        return [{"type": "action", "action": conditions_text.strip()}] if conditions_text.strip() else []

    if not isinstance(conditions, list):
        return []

    return [condition for condition in conditions if isinstance(condition, dict)]


def _planned_condition_steps(db: Session, conditions_text: Optional[str], phase: str) -> list[dict]:
    planned_steps: list[dict] = []

    for condition_order, condition in enumerate(_load_structured_conditions(conditions_text), start=1):
        condition_type = condition.get("type", "action")

        if condition_type == "ref_case":
            try:
                case_id = int(condition.get("case_id"))
            except (TypeError, ValueError):
                continue

            ref_case = db.query(TestCase).filter(TestCase.id == case_id).first()
            planned_steps.extend(_planned_steps_from_case(ref_case, phase))
            continue

        if condition_type == "action":
            action_text = condition.get("action") or condition.get("content") or ""
            if not action_text:
                continue
            planned_steps.append({
                "id": None,
                "execution_device_id": None,
                "test_step_id": None,
                "step_order": condition_order,
                "status": "pending",
                "error_message": None,
                "from_cache": False,
                "duration_ms": None,
                "main_screenshot_path": None,
                "step_action": action_text,
                "step_expected": None,
                "expected_image_url": None,
                "phase": phase,
                "ref_case_id": None,
                "ref_case_title": None,
            })

    return planned_steps


def build_execution_snapshots(
    db: Session,
    test_case: TestCase,
    suite: Optional[TestSuite] = None,
) -> dict:
    """生成执行记录自己的展示快照，避免历史报告被用例更新影响。"""
    suite_precondition = []
    if suite and suite.precondition_case_id:
        ref_case = db.query(TestCase).filter(TestCase.id == suite.precondition_case_id).first()
        suite_precondition = _planned_steps_from_case(ref_case, "suite_precondition")

    module_name = test_case.module.name if test_case.module else None
    priority = test_case.priority.value if test_case.priority else None

    return {
        "test_case_title_snapshot": test_case.title,
        "test_case_description_snapshot": test_case.description,
        "test_case_module_snapshot": module_name,
        "test_case_priority_snapshot": priority,
        "planned_step_groups_snapshot": {
            "suite_precondition": suite_precondition,
            "case_precondition": _planned_condition_steps(db, test_case.preconditions, "case_precondition"),
            "main": _planned_steps_from_case(test_case, "main"),
            "postcondition": _planned_condition_steps(db, test_case.postconditions, "postcondition"),
        },
    }


def build_script_execution_snapshots(test_case: TestCase) -> dict:
    """生成脚本执行专用展示快照。

    脚本执行以 OSS 中已生成的 pytest 文件为唯一执行内容，不读取测试套前置、
    跳过前置、当前用例前置或后置配置。这里只保存用例基本信息和主体步骤，
    用于执行详情说明该脚本对应的测试目标，不参与 pytest 执行。
    """
    module_name = test_case.module.name if test_case.module else None
    priority = test_case.priority.value if test_case.priority else None
    return {
        "test_case_title_snapshot": test_case.title,
        "test_case_description_snapshot": test_case.description,
        "test_case_module_snapshot": module_name,
        "test_case_priority_snapshot": priority,
        "planned_step_groups_snapshot": {
            "suite_precondition": [],
            "case_precondition": [],
            "main": _planned_steps_from_case(test_case, "main"),
            "postcondition": [],
        },
    }
