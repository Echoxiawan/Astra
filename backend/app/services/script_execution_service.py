"""已生成 pytest + Appium 脚本的校验、调度与失效服务。"""
from collections import defaultdict
from datetime import datetime
from typing import Iterable, List

from sqlalchemy import inspect
from sqlalchemy.orm import Session

from app.enums import (
    EXECUTION_STATUS_PENDING,
    EXECUTION_STATUS_FAILED,
    EXECUTION_STATUS_SKIPPED,
    ExecutionModeEnum,
    TriggerTypeEnum,
)
from app.models.device import Device
from app.models.execution import Execution, ExecutionDevice, ScriptExecutionResult
from app.models.test_case import TestCase
from app.services.appium_script_service import (
    SUPPORTED_SCRIPT_LANGUAGES,
    get_script_variant,
    list_script_variants,
    merge_appium_scripts,
    normalize_script_language,
)


def refresh_script_result_to_current(result, execution) -> bool:
    """把待执行结果切换到用例当前平台、语言的最新脚本。

    返回是否切换了 OSS 对象。调用方必须在真正下载脚本前执行，保证首次执行、
    失败重试和排队期间发生脚本发布时都使用同一条最新指针规则。
    """
    platform = str(result.platform or "").strip().lower()
    case = execution.test_case
    metadata = get_script_variant(
        merge_appium_scripts(
            case.appium_scripts,
            getattr(case, "imported_appium_scripts", None),
        ),
        platform,
        execution.app_language,
    )
    if not metadata:
        raise ScriptExecutionValidationError(
            f"用例当前缺少可执行的 {platform} {execution.app_language or 'english'} 脚本"
        )
    old_key = result.script_key
    changed = old_key != metadata["key"]
    result.script_key = metadata["key"]
    result.script_source_execution_id = int(metadata["execution_id"])
    result.script_format_version = int(metadata["format_version"])
    # SHA 只记录本次实际执行的内容，不是后续执行的锁。即使当前指针仍使用
    # 同一个 OSS key，对象内容也可能已被重新发布；执行前必须重新下载并计算。
    result.script_sha256 = None
    return changed
from app.services.execution_service import ExecutionService
from app.services.execution_snapshot_service import build_script_execution_snapshots
from app.constants import normalize_target_language
from app.services.oss_service import get_oss_service


class ScriptExecutionValidationError(ValueError):
    def __init__(self, message: str, missing_scripts=None):
        super().__init__(message)
        self.missing_scripts = missing_scripts or []


class ScriptExecutionService:
    def __init__(self, db: Session):
        self.db = db

    def ensure_skipped_status_supported(self) -> None:
        """在创建计划执行记录前确认数据库已支持 skipped 终态。"""
        try:
            inspector = inspect(self.db.get_bind())
            unsupported = []
            for table_name in ("execution", "execution_device"):
                status_column = next(
                    (
                        column
                        for column in inspector.get_columns(table_name)
                        if column["name"] == "status"
                    ),
                    None,
                )
                enum_values = set(
                    getattr((status_column or {}).get("type"), "enums", ()) or ()
                )
                if "skipped" not in enum_values:
                    unsupported.append(table_name)
        except Exception as exc:
            raise ScriptExecutionValidationError(
                f"无法校验脚本执行所需的数据库结构: {exc}"
            ) from exc

        if unsupported:
            raise ScriptExecutionValidationError(
                "数据库尚未升级到脚本跳过状态版本，请先在 backend 目录执行 "
                "../.venv/bin/alembic upgrade head；缺少 skipped 状态的表: "
                + ", ".join(unsupported)
            )

    @staticmethod
    def valid_script(case: TestCase, platform: str, language: str):
        return get_script_variant(
            merge_appium_scripts(
                case.appium_scripts,
                getattr(case, "imported_appium_scripts", None),
            ),
            platform,
            language,
        )

    @staticmethod
    def available_languages(case: TestCase, platform: str) -> list[str]:
        scripts = merge_appium_scripts(
            case.appium_scripts, getattr(case, "imported_appium_scripts", None)
        )
        return sorted({
            item["language"]
            for item in list_script_variants(scripts, platform)
            if item["language"] in SUPPORTED_SCRIPT_LANGUAGES
        })

    @classmethod
    def build_plan_script_options(cls, cases: Iterable[TestCase]) -> dict:
        """汇总计划脚本能力，同时保留逐用例明细用于解释交集为空的原因。"""
        case_list = list(cases)
        case_options = []
        for case in case_list:
            case_options.append({
                "case_id": case.id,
                "case_title": case.title,
                "platform_languages": {
                    platform: cls.available_languages(case, platform)
                    for platform in ("android", "ios", "web")
                },
            })

        platform_languages = {}
        for platform in ("android", "ios", "web"):
            common = None
            for item in case_options:
                available = set(item["platform_languages"][platform])
                common = available if common is None else common & available
            platform_languages[platform] = sorted(common or set())

        return {
            "case_count": len(case_options),
            "platform_languages": platform_languages,
            "cases": case_options,
        }

    def validate_matrix(
        self, cases: Iterable[TestCase], devices: Iterable[Device], language: str
    ) -> None:
        language = normalize_script_language(language)
        if language not in SUPPORTED_SCRIPT_LANGUAGES:
            raise ScriptExecutionValidationError("请选择已有脚本的目标语言")
        platforms = sorted({device.platform.value.lower() for device in devices})
        missing = []
        for case in cases:
            absent = [
                platform for platform in platforms
                if not self.valid_script(case, platform, language)
            ]
            if absent:
                missing.append({
                    "case_id": case.id,
                    "case_title": case.title,
                    "platforms": absent,
                    "language": language,
                })
        if missing:
            raise ScriptExecutionValidationError("存在未生成对应平台脚本的测试用例", missing)

    def resolve_and_lock_devices(self, *, device_ids, group_ids, tag_ids, select_all, platform_filter):
        device_service = ExecutionService(self.db).device_service
        candidates = []
        if select_all:
            candidates = device_service.get_available_devices(
                select_all=True, platform_filter=platform_filter
            )
        else:
            candidates.extend(device_service.get_devices_by_ids(device_ids or []))
            candidates.extend(device_service.get_devices_by_group_ids(group_ids or []))
            candidates.extend(device_service.get_devices_by_tag_ids(tag_ids or []))
            if platform_filter:
                candidates = [
                    device for device in candidates
                    if device.platform.value.lower() == platform_filter.lower()
                ]
        candidates = list({device.id: device for device in candidates}.values())
        if not candidates:
            raise ScriptExecutionValidationError("根据所选条件未找到任何设备")
        devices = ExecutionService(self.db).lock_available_devices(candidates)
        if len(devices) != len({device.id for device in candidates}):
            raise ScriptExecutionValidationError("部分设备离线或繁忙，请刷新后重试")
        return devices

    def create_case_execution(
        self, case: TestCase, devices: List[Device], created_by: str | None,
        execution_in,
    ):
        target_language = normalize_target_language(execution_in.app_language)
        self.validate_matrix([case], devices, target_language)
        execution = Execution(
            test_case_id=case.id,
            **build_script_execution_snapshots(case),
            trigger_type=execution_in.trigger_type,
            execution_mode=ExecutionModeEnum.script.value,
            status=EXECUTION_STATUS_PENDING,
            created_by=created_by,
            android_version_id=execution_in.android_version_id,
            ios_version_id=execution_in.ios_version_id,
            web_version_id=getattr(execution_in, "web_version_id", None),
            app_language=target_language,
            app_default_language=execution_in.app_default_language,
            is_debug_mode=False,
        )
        self.db.add(execution)
        self.db.flush()
        self._create_device_records(execution, case, devices)
        self.db.commit()
        self.db.refresh(execution)
        return execution

    def _create_device_records(self, execution, case, devices, *, skip_missing=False):
        for device in devices:
            platform = device.platform.value.lower()
            metadata = self.valid_script(case, platform, execution.app_language)
            if not metadata and not skip_missing:
                raise ScriptExecutionValidationError(
                    f"用例 #{case.id} 缺少 {platform} {execution.app_language} 脚本"
                )
            now = datetime.now() if not metadata else None
            execution_device = ExecutionDevice(
                execution_id=execution.id,
                device_id=device.id,
                status=EXECUTION_STATUS_PENDING if metadata else EXECUTION_STATUS_SKIPPED,
                last_error=None if metadata else (
                    f"未执行：用例未生成 {platform} 平台 {execution.app_language} 语言脚本"
                ),
                finished_at=now,
            )
            self.db.add(execution_device)
            self.db.flush()
            if not metadata:
                continue
            self.db.add(ScriptExecutionResult(
                execution_device_id=execution_device.id,
                platform=platform,
                script_key=metadata["key"],
                script_source_execution_id=int(metadata["execution_id"]),
                script_format_version=int(metadata["format_version"]),
            ))
            device.busy = True

    def dispatch(self, executions):
        from celery import chain, group
        from app.tasks.execution_tasks import execute_script_on_device
        device_tasks = defaultdict(list)
        for execution in executions:
            for item in execution.execution_devices:
                if item.status == EXECUTION_STATUS_PENDING and item.script_result:
                    device_tasks[item.device_id].append(item.id)
        signatures = []
        for task_ids in device_tasks.values():
            signatures.append(
                execute_script_on_device.si(task_ids[0]) if len(task_ids) == 1
                else chain(execute_script_on_device.si(task_id) for task_id in task_ids)
            )
        if not signatures:
            return
        try:
            (group(*signatures) if len(signatures) > 1 else signatures[0]).apply_async()
        except Exception as exc:
            self._fail_undispatched(executions, exc)
            raise RuntimeError("脚本执行任务投递失败，请检查 Celery 服务") from exc

    def _fail_undispatched(self, executions, error: Exception) -> None:
        """任务投递失败时终止待执行记录并释放设备。

        即使 Celery 在异常前已投递了部分消息，任务入口也只允许 pending/running
        记录继续执行，因此这些已改为 failed 的记录不会再次占用设备。
        """
        message = f"脚本执行任务投递失败: {error}"
        now = datetime.now()
        execution_ids = []
        device_ids = set()
        for execution in executions:
            execution_ids.append(execution.id)
            for item in execution.execution_devices:
                if item.status != EXECUTION_STATUS_PENDING:
                    continue
                item.status = EXECUTION_STATUS_FAILED
                item.last_error = message
                item.finished_at = now
                if item.script_result:
                    item.script_result.finished_at = now
                device_ids.add(item.device_id)
        self.db.flush()
        execution_service = ExecutionService(self.db)
        for device_id in device_ids:
            execution_service.release_device_if_no_active_executions(device_id)
        self.db.commit()
        for execution_id in execution_ids:
            execution_service.update_execution_status(execution_id)


def invalidate_case_scripts(db: Session, case: TestCase) -> list[str]:
    """清空数据库指针并返回应在事务提交后删除的 OSS key。"""
    keys = [item.get("key") for item in (case.appium_scripts or {}).values() if item.get("key")]
    case.appium_scripts = None
    case.system_preconditions = None
    return keys


def delete_invalidated_script_files(keys: list[str]) -> None:
    if not keys:
        return
    oss = get_oss_service()
    if not oss.is_enabled():
        return
    for key in keys:
        try:
            oss.delete_file(key)
        except Exception:
            # 数据库指针已失效；物理清理失败不得恢复旧脚本可执行性。
            pass
