"""
清理历史失败用例对应的步骤操作缓存。

清理粒度：
- 失败的用例
- 对应设备
- 对应执行语言

默认 dry-run，仅打印将要清理的范围；加 --apply 才会真正删除 DB + Redis 缓存。
"""
import argparse
import sys
from pathlib import Path


BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.database import SessionLocal
from app.enums import EXECUTION_STATUS_FAILED
from app.models.execution import Execution, ExecutionDevice
from app.services.step_cache_service import get_step_cache_service


def _collect_failed_case_scopes(db, limit: int | None = None):
    """收集失败执行对应的 case/device/language 组合，并去重。"""
    query = (
        db.query(
            Execution.test_case_id,
            ExecutionDevice.device_id,
            Execution.app_language,
        )
        .join(ExecutionDevice, ExecutionDevice.execution_id == Execution.id)
        .filter(ExecutionDevice.status == EXECUTION_STATUS_FAILED)
        .filter(Execution.test_case_id.isnot(None))
        .filter(ExecutionDevice.device_id.isnot(None))
        .distinct()
        .order_by(Execution.test_case_id, ExecutionDevice.device_id, Execution.app_language)
    )
    if limit:
        query = query.limit(limit)
    return query.all()


def main() -> int:
    parser = argparse.ArgumentParser(description="清理失败用例对应设备语言的步骤操作缓存")
    parser.add_argument(
        "--apply",
        action="store_true",
        help="真正执行删除；不加时仅 dry-run 打印范围",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="最多处理多少个 case/device/language 组合，便于分批清理",
    )
    args = parser.parse_args()

    db = SessionLocal()
    try:
        scopes = _collect_failed_case_scopes(db, limit=args.limit)
    finally:
        db.close()

    if not scopes:
        print("未找到失败用例对应的缓存清理范围")
        return 0

    print(f"发现 {len(scopes)} 个失败用例缓存清理范围")
    for case_id, device_id, language in scopes:
        print(f"- case={case_id}, device={device_id}, lang={language}")

    if not args.apply:
        print("当前为 dry-run，未删除任何缓存。确认范围后执行：")
        print("  cd backend && python scripts/clear_failed_case_step_cache.py --apply")
        return 0

    cache_service = get_step_cache_service()
    total_deleted = 0
    for case_id, device_id, language in scopes:
        deleted = cache_service.delete_case_cache_for_device_language(
            case_id,
            device_id,
            language=language,
        )
        total_deleted += deleted
        print(f"已清理: case={case_id}, device={device_id}, lang={language}, count={deleted}")

    print(f"清理完成，共删除 {total_deleted} 条步骤操作缓存")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
