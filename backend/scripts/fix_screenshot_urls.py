from typing import List

from app.database import SessionLocal
from app.models.test_case import TestStep
from app.models.draft_case import DraftTestStep
from app.models.execution import ExecutionStepResult


def _to_http(value: str) -> str:
    if not value:
        return value
    if value.startswith("https://"):
        return value.replace("https://", "http://", 1)
    return value


def _fix_list(items: List[str]) -> List[str]:
    if not items:
        return items
    return [_to_http(item) if isinstance(item, str) else item for item in items]


def main():
    db = SessionLocal()
    try:
        updated = {
            "test_step": 0,
            "draft_case": 0,
            "execution_step_result": 0
        }

        for step in db.query(TestStep).filter(TestStep.expected_image_url.like("https://%")):
            step.expected_image_url = _to_http(step.expected_image_url)
            updated["test_step"] += 1

        for step in db.query(DraftTestStep).filter(DraftTestStep.expected_image_url.like("https://%")):
            step.expected_image_url = _to_http(step.expected_image_url)
            updated["draft_case"] += 1

        for result in db.query(ExecutionStepResult).all():
            changed = False
            if result.main_screenshot_path and result.main_screenshot_path.startswith("https://"):
                result.main_screenshot_path = _to_http(result.main_screenshot_path)
                changed = True
            if result.extra_screenshots and isinstance(result.extra_screenshots, list):
                fixed = _fix_list(result.extra_screenshots)
                if fixed != result.extra_screenshots:
                    result.extra_screenshots = fixed
                    changed = True
            if changed:
                updated["execution_step_result"] += 1

        db.commit()
        print(f"修复完成: {updated}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
