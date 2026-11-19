"""批量以 AI 模式执行所有用例，并生成独立 Appium 脚本。

调度规则：不同设备并行，同一设备上的用例严格串行；单个用例失败不会阻断
该设备后续用例。脚本复用生产环境的 AI 执行和脚本发布链路。已有相同
平台和语言的可执行脚本时，不再下发对应平台的任务。

操作指令示例
============

以下命令均在 ``backend`` 目录执行。

1. 查看全部参数：

   ``python scripts/generate_all_case_scripts.py --help``

2. 预演默认调度，不写数据库、不下发任务：

   ``python scripts/generate_all_case_scripts.py --dry-run``

3. 使用默认配置正式运行：所有状态的有效用例、所有在线空闲设备、各平台
   最新上传安装包、英语模式：

   ``python scripts/generate_all_case_scripts.py``

4. 只运行一个或多个指定用例：

   ``python scripts/generate_all_case_scripts.py --case-id 101``

   ``python scripts/generate_all_case_scripts.py --case-id 101 --case-id 102``

5. 只使用一个或多个指定设备：

   ``python scripts/generate_all_case_scripts.py --device-id 11``

   ``python scripts/generate_all_case_scripts.py --device-id 11 --device-id 12``

6. 只运行 Android、只运行 iOS，或同时显式指定两个平台：

   ``python scripts/generate_all_case_scripts.py --platform android``

   ``python scripts/generate_all_case_scripts.py --platform ios``

   ``python scripts/generate_all_case_scripts.py --platform android --platform ios``

7. 只运行一个或多个指定状态的用例：

   ``python scripts/generate_all_case_scripts.py --status active``

   ``python scripts/generate_all_case_scripts.py --status active --status draft``

   可选状态：``active``、``draft``、``skipped``、``deprecated``、``archived``。

8. 指定目标语言，或同时声明应用安装后的默认语言：

   ``python scripts/generate_all_case_scripts.py --language english``

   ``python scripts/generate_all_case_scripts.py --language arabic --app-default-language english``

9. 组合筛选并预演：

   ``python scripts/generate_all_case_scripts.py --case-id 101 --device-id 11 --platform android --status active --language english --dry-run``

10. 使用自定义批次标识运行，便于只取消这一批任务：

    ``python scripts/generate_all_case_scripts.py --created-by nightly-batch``

11. 一键取消默认批次标识下所有尚未结束的任务：

    ``python scripts/generate_all_case_scripts.py --cancel-all``

12. 一键取消指定批次标识下所有尚未结束的任务：

    ``python scripts/generate_all_case_scripts.py --cancel-all --created-by nightly-batch``

注意：``--cancel-all`` 是独立操作，不会创建新任务；取消范围只包含相同
``--created-by`` 标识下由本批处理脚本创建的非测试计划 AI 任务。
"""
from __future__ import annotations

import argparse
import sys
import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Iterable, Sequence


BACKEND_DIR = Path(__file__).resolve().parents[1]
BATCH_CREATED_BY = "bulk-script-generator"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


@dataclass(frozen=True)
class CaseTarget:
    """一个用例在一个平台上的执行目标。"""

    case_id: int
    platform: str
    version_id: int
    device_id: int


def assign_targets(
    case_versions: Sequence[tuple[int, dict[str, int]]],
    device_ids_by_platform: dict[str, Sequence[int]],
) -> tuple[list[CaseTarget], list[tuple[int, str]]]:
    """把每条用例分配到所有兼容设备，返回执行目标及不可执行原因。"""
    targets: list[CaseTarget] = []
    skipped: list[tuple[int, str]] = []

    for case_id, versions in case_versions:
        assigned = False
        for platform in ("android", "ios"):
            version_id = versions.get(platform)
            devices = list(device_ids_by_platform.get(platform) or [])
            if not version_id:
                continue
            if not devices:
                skipped.append((case_id, f"{platform} 没有在线空闲设备"))
                continue
            for device_id in devices:
                targets.append(CaseTarget(case_id, platform, version_id, device_id))
            assigned = True
        if not versions:
            skipped.append((case_id, "所属应用没有可用版本"))
        elif not assigned and not any(item[0] == case_id for item in skipped):
            skipped.append((case_id, "没有可执行的平台"))

    return targets, skipped


def exclude_generated_variants(
    case_versions: Sequence[tuple[int, dict[str, int]]],
    scripts_by_case: dict[int, dict],
    language: str,
    *,
    variant_getter=None,
) -> tuple[list[tuple[int, dict[str, int]]], list[tuple[int, str]]]:
    """排除已有可执行脚本的平台语言组合。

    只影响本批处理入口。没有任何应用版本的用例仍保留给后续逻辑报告；
    所有可用平台均已有脚本的用例则不再参与设备选择与任务创建。
    """
    if variant_getter is None:
        from app.services.appium_script_service import get_script_variant

        variant_getter = get_script_variant

    pending: list[tuple[int, dict[str, int]]] = []
    skipped: list[tuple[int, str]] = []
    for case_id, versions in case_versions:
        remaining = {}
        for platform, version_id in versions.items():
            metadata = variant_getter(
                scripts_by_case.get(case_id) or {}, platform, language
            )
            if metadata:
                skipped.append((case_id, f"{platform} 已有 {language} 脚本"))
            else:
                remaining[platform] = version_id
        if remaining or not versions:
            pending.append((case_id, remaining))

    return pending, skipped


def build_device_canvases(
    execution_device_ids: Iterable[tuple[int, int, str]],
    *,
    signature_factory=None,
    chain_factory=None,
):
    """构造每台设备一条串行链，并预生成任务 ID。

    返回 ``(canvases, task_ids)``。使用不可变签名，确保前一任务的返回值不会
    被传给下一任务。生产执行任务会捕获用例失败和异常并正常返回，因此链继续。
    """
    if signature_factory is None or chain_factory is None:
        from celery import chain
        from app.tasks.execution_tasks import execute_test_on_device

        signature_factory = signature_factory or execute_test_on_device.si
        chain_factory = chain_factory or chain

    grouped: dict[int, list[tuple[int, str]]] = defaultdict(list)
    for execution_device_id, device_id, task_id in execution_device_ids:
        grouped[device_id].append((execution_device_id, task_id))

    canvases = []
    task_ids: dict[int, str] = {}
    for device_id in sorted(grouped):
        signatures = []
        for execution_device_id, task_id in grouped[device_id]:
            task_ids[execution_device_id] = task_id
            signatures.append(signature_factory(execution_device_id).set(task_id=task_id))
        canvas = chain_factory(*signatures) if len(signatures) > 1 else signatures[0]
        canvases.append((device_id, [item[0] for item in grouped[device_id]], canvas))
    return canvases, task_ids


def _latest_versions(db, app_ids: set[int], platforms: set[str]):
    from app.models.app import AppVersion

    rows = (
        db.query(AppVersion)
        .filter(
            AppVersion.app_id.in_(app_ids),
            AppVersion.platform.in_(platforms),
            AppVersion.install_url.isnot(None),
            AppVersion.install_url != "",
        )
        .order_by(AppVersion.app_id, AppVersion.platform, AppVersion.created_at.desc(), AppVersion.id.desc())
        .all()
    )
    result: dict[int, dict[str, int]] = defaultdict(dict)
    for version in rows:
        platform = getattr(version.platform, "value", version.platform)
        result[version.app_id].setdefault(str(platform), version.id)
    return result


def _create_batch(args):
    from app.constants import normalize_target_language
    from app.database import SessionLocal
    from app.enums import EXECUTION_STATUS_PENDING, ExecutionModeEnum, TriggerTypeEnum
    from app.models.device import Device, DeviceStatusEnum
    from app.models.execution import Execution, ExecutionDevice
    from app.models.test_case import TestCase, TestCaseStatusEnum, TestStep
    from app.services.execution_snapshot_service import build_execution_snapshots

    db = SessionLocal()
    try:
        case_query = (
            db.query(TestCase)
            .filter(TestCase.app_id.isnot(None))
            .filter(db.query(TestStep.id).filter(TestStep.test_case_id == TestCase.id).exists())
            .order_by(TestCase.id)
        )
        if args.status:
            case_query = case_query.filter(
                TestCase.status.in_({TestCaseStatusEnum(value) for value in args.status})
            )
        if args.case_id:
            case_query = case_query.filter(TestCase.id.in_(set(args.case_id)))
        cases = case_query.all()
        if not cases:
            raise RuntimeError("没有找到符合条件且包含步骤的测试用例")

        platforms = set(args.platform or ("android", "ios"))
        language = normalize_target_language(args.language)
        versions_by_app = _latest_versions(db, {case.app_id for case in cases}, platforms)
        case_versions = [
            (case.id, {k: v for k, v in versions_by_app.get(case.app_id, {}).items() if k in platforms})
            for case in cases
        ]
        case_versions, generated_skips = exclude_generated_variants(
            case_versions,
            {case.id: case.appium_scripts or {} for case in cases},
            language,
        )
        no_version_skips = [
            (case_id, "所属应用没有可用版本")
            for case_id, versions in case_versions
            if not versions
        ]
        case_versions = [
            (case_id, versions)
            for case_id, versions in case_versions
            if versions
        ]
        if not case_versions:
            db.rollback()
            return [], generated_skips + no_version_skips, [], {}

        device_query = (
            db.query(Device)
            .filter(Device.platform.in_(platforms))
            .order_by(Device.id)
            .with_for_update()
        )
        if args.device_id:
            device_query = device_query.filter(Device.id.in_(set(args.device_id)))
        devices = [
            device for device in device_query.all()
            if device.status == DeviceStatusEnum.online and not device.busy
        ]
        if not devices:
            raise RuntimeError("没有在线且空闲的目标设备")

        devices_by_platform: dict[str, list[int]] = defaultdict(list)
        for device in devices:
            devices_by_platform[device.platform.value].append(device.id)
        targets, target_skips = assign_targets(case_versions, devices_by_platform)
        skipped = generated_skips + no_version_skips + target_skips
        if not targets:
            raise RuntimeError("用例、应用版本与在线设备之间没有可执行的平台组合")

        if args.dry_run:
            db.rollback()
            return targets, skipped, [], {}

        target_by_case: dict[int, list[CaseTarget]] = defaultdict(list)
        for target in targets:
            target_by_case[target.case_id].append(target)

        case_by_id = {case.id: case for case in cases}
        execution_devices: list[tuple[int, int, str]] = []
        for case_id in sorted(target_by_case):
            case = case_by_id[case_id]
            case_targets = target_by_case[case_id]
            version_ids = {target.platform: target.version_id for target in case_targets}
            execution = Execution(
                test_case_id=case.id,
                **build_execution_snapshots(db, case),
                android_version_id=version_ids.get("android"),
                ios_version_id=version_ids.get("ios"),
                app_language=language,
                app_default_language=args.app_default_language,
                trigger_type=TriggerTypeEnum.manual,
                status=EXECUTION_STATUS_PENDING,
                created_by=args.created_by,
                is_debug_mode=False,
                execution_mode=ExecutionModeEnum.ai.value,
            )
            db.add(execution)
            db.flush()
            for target in case_targets:
                item = ExecutionDevice(
                    execution_id=execution.id,
                    device_id=target.device_id,
                    status=EXECUTION_STATUS_PENDING,
                )
                db.add(item)
                db.flush()
                task_id = str(uuid.uuid4())
                item.celery_task_id = task_id
                execution_devices.append((item.id, target.device_id, task_id))

        used_device_ids = {item[1] for item in execution_devices}
        for device in devices:
            if device.id in used_device_ids:
                device.busy = True
        db.commit()
        return targets, skipped, execution_devices, {item.id: item.name for item in devices}
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def _fail_undispatched(execution_device_ids: Sequence[int], message: str) -> None:
    """队列投递失败时终止本批记录并安全释放设备。"""
    from app.database import SessionLocal
    from app.enums import EXECUTION_STATUS_FAILED, EXECUTION_STATUS_PENDING
    from app.models.execution import ExecutionDevice
    from app.services.execution_service import ExecutionService

    db = SessionLocal()
    try:
        items = db.query(ExecutionDevice).filter(ExecutionDevice.id.in_(execution_device_ids)).all()
        execution_ids = set()
        device_ids = set()
        for item in items:
            if item.status == EXECUTION_STATUS_PENDING:
                item.status = EXECUTION_STATUS_FAILED
                item.last_error = message
                item.finished_at = datetime.now()
            execution_ids.add(item.execution_id)
            device_ids.add(item.device_id)
        db.commit()
        service = ExecutionService(db)
        for execution_id in execution_ids:
            service.update_execution_status(execution_id)
        for device_id in device_ids:
            service.release_device_if_no_active_executions(device_id)
        db.commit()
    finally:
        db.close()


def cancel_unfinished_batch(created_by: str = BATCH_CREATED_BY) -> dict:
    """取消指定批处理标识下所有尚未结束的设备任务。

    只匹配本独立脚本创建的非测试计划 AI 执行，不触碰页面单用例、测试计划和
    脚本回放任务。取消服务负责撤销 Celery、终止运行任务、跳过活动步骤并释放
    已无活动任务的设备。
    """
    from app.database import SessionLocal
    from app.enums import EXECUTION_ACTIVE_STATUSES, ExecutionModeEnum
    from app.models.execution import Execution, ExecutionDevice
    from app.services.execution_cancellation_service import (
        ExecutionCancellationService,
    )
    from app.services.execution_service import ExecutionService

    db = SessionLocal()
    try:
        items = (
            db.query(ExecutionDevice)
            .join(Execution, Execution.id == ExecutionDevice.execution_id)
            .filter(
                Execution.created_by == created_by,
                Execution.plan_execution_id.is_(None),
                Execution.execution_mode == ExecutionModeEnum.ai.value,
                ExecutionDevice.status.in_(EXECUTION_ACTIVE_STATUSES),
            )
            .order_by(ExecutionDevice.id)
            .with_for_update()
            .all()
        )
        if not items:
            db.rollback()
            return {
                "cancelled_devices": 0,
                "revoked_tasks": [],
                "execution_ids": [],
            }

        execution_ids = sorted({item.execution_id for item in items})
        result = ExecutionCancellationService(db).cancel_execution_devices(items)
        db.commit()

        execution_service = ExecutionService(db)
        for execution_id in execution_ids:
            execution_service.update_execution_status(execution_id)

        return {
            "cancelled_devices": result["cancelled_devices"],
            "revoked_tasks": result["revoked_tasks"],
            "execution_ids": execution_ids,
        }
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def parse_args(argv: Sequence[str] | None = None):
    parser = argparse.ArgumentParser(
        description="用 AI 模式批量执行所有用例并生成 Appium 脚本"
    )
    parser.add_argument("--case-id", type=int, action="append", help="只执行指定用例，可重复")
    parser.add_argument("--device-id", type=int, action="append", help="只使用指定设备，可重复")
    parser.add_argument("--platform", choices=("android", "ios"), action="append", help="限制平台，可重复")
    parser.add_argument(
        "--status",
        choices=("active", "draft", "skipped", "deprecated", "archived"),
        action="append",
        help="限制用例状态，可重复；默认执行全部状态",
    )
    parser.add_argument("--language", default="english", help="目标语言，默认 english")
    parser.add_argument("--app-default-language", default=None, help="应用安装后的默认语言")
    parser.add_argument(
        "--created-by",
        default=BATCH_CREATED_BY,
        help=f"批处理任务标识，默认 {BATCH_CREATED_BY}",
    )
    parser.add_argument(
        "--cancel-all",
        action="store_true",
        help="取消该批处理任务标识下所有尚未结束的任务，不创建新任务",
    )
    parser.add_argument("--dry-run", action="store_true", help="仅展示调度结果，不写数据库、不投递任务")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    if args.cancel_all:
        try:
            result = cancel_unfinished_batch(args.created_by)
        except Exception as exc:
            print(f"批量任务取消失败：{exc}", file=sys.stderr)
            return 1
        print(
            f"已取消 {result['cancelled_devices']} 个未结束的设备任务，"
            f"涉及 {len(result['execution_ids'])} 条执行记录，"
            f"已请求撤销 {len(result['revoked_tasks'])} 个 Celery 任务"
        )
        return 0

    try:
        targets, skipped, execution_devices, device_names = _create_batch(args)
    except Exception as exc:
        print(f"批量脚本生成任务创建失败：{exc}", file=sys.stderr)
        return 1

    print(f"计划执行 {len(targets)} 个用例设备组合")
    for target in targets:
        print(
            f"- case={target.case_id}, platform={target.platform}, "
            f"version={target.version_id}, device={target.device_id}"
        )
    for case_id, reason in skipped:
        print(f"- 跳过 case={case_id}: {reason}")
    if args.dry_run:
        print("dry-run 完成，未创建执行记录")
        return 0
    if not execution_devices:
        print("所有目标平台和语言均已有可执行脚本，无需下发任务")
        return 0

    canvases, _ = build_device_canvases(execution_devices)
    dispatch_failures = []
    for device_id, item_ids, canvas in canvases:
        try:
            canvas.apply_async()
        except Exception as exc:
            message = f"设备 {device_id} 的批量任务投递失败：{exc}"
            _fail_undispatched(item_ids, message)
            dispatch_failures.append(message)
            print(message, file=sys.stderr)

    per_device: dict[int, int] = defaultdict(int)
    for _, device_id, _ in execution_devices:
        per_device[device_id] += 1
    successful_device_count = len(per_device) - len(dispatch_failures)
    print(
        f"已为 {successful_device_count}/{len(per_device)} 台设备投递 AI 执行链，"
        f"共创建 {len(execution_devices)} 个执行任务"
    )
    for device_id in sorted(per_device):
        print(f"- 设备 {device_names.get(device_id, device_id)}({device_id})：串行 {per_device[device_id]} 个用例")
    print("不同设备将并行执行；成功用例会由现有发布链路自动生成脚本。")
    return 1 if dispatch_failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
