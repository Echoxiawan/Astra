import importlib.util
import sys
from pathlib import Path


SCRIPT_PATH = Path(__file__).resolve().parents[1] / "scripts" / "generate_all_case_scripts.py"
SPEC = importlib.util.spec_from_file_location("generate_all_case_scripts", SCRIPT_PATH)
MODULE = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)


def test_assign_targets_covers_all_compatible_devices():
    targets, skipped = MODULE.assign_targets(
        [
            (1, {"android": 101, "ios": 201}),
            (2, {"android": 102, "ios": 202}),
            (3, {"android": 103}),
        ],
        {"android": [10, 11], "ios": [20]},
    )

    assert [(item.case_id, item.platform, item.device_id) for item in targets] == [
        (1, "android", 10),
        (1, "android", 11),
        (1, "ios", 20),
        (2, "android", 10),
        (2, "android", 11),
        (2, "ios", 20),
        (3, "android", 10),
        (3, "android", 11),
    ]
    assert skipped == []


def test_assign_targets_reports_missing_devices_and_versions():
    targets, skipped = MODULE.assign_targets(
        [(1, {"ios": 201}), (2, {})],
        {"android": [10]},
    )

    assert targets == []
    assert skipped == [(1, "ios 没有在线空闲设备"), (2, "所属应用没有可用版本")]


def test_exclude_generated_variants_skips_only_matching_platform_and_language():
    pending, skipped = MODULE.exclude_generated_variants(
        [
            (1, {"android": 101, "ios": 201}),
            (2, {"android": 102}),
            (3, {}),
        ],
        {
            1: {"android:english": {"key": "android-script"}},
            2: {"android:arabic": {"key": "arabic-script"}},
        },
        "english",
        variant_getter=lambda scripts, platform, language: scripts.get(
            f"{platform}:{language}"
        ),
    )

    assert pending == [
        (1, {"ios": 201}),
        (2, {"android": 102}),
        (3, {}),
    ]
    assert skipped == [(1, "android 已有 english 脚本")]


def test_exclude_generated_variants_removes_fully_generated_case():
    pending, skipped = MODULE.exclude_generated_variants(
        [(1, {"android": 101, "ios": 201})],
        {1: {"android:english": True, "ios:english": True}},
        "english",
        variant_getter=lambda scripts, platform, language: scripts.get(
            f"{platform}:{language}"
        ),
    )

    assert pending == []
    assert skipped == [
        (1, "android 已有 english 脚本"),
        (1, "ios 已有 english 脚本"),
    ]


def test_build_device_canvases_serializes_same_device():
    class Signature:
        def __init__(self, value):
            self.value = value

        def set(self, **kwargs):
            return Signature((self.value, kwargs))

    canvases, task_ids = MODULE.build_device_canvases(
        [(101, 1, "a"), (102, 1, "b"), (201, 2, "c")],
        signature_factory=lambda item_id: Signature(("task", item_id)),
        chain_factory=lambda *items: Signature(("chain", [item.value for item in items])),
    )

    assert [(device_id, item_ids, canvas.value) for device_id, item_ids, canvas in canvases] == [
        (1, [101, 102], ("chain", [(("task", 101), {"task_id": "a"}), (("task", 102), {"task_id": "b"})])),
        (2, [201], (("task", 201), {"task_id": "c"})),
    ]
    assert task_ids == {101: "a", 102: "b", 201: "c"}


def test_parse_args_defaults_to_real_all_status_english_run():
    args = MODULE.parse_args([])

    assert args.status is None
    assert args.language == "english"
    assert args.dry_run is False
    assert args.cancel_all is False
    assert args.created_by == MODULE.BATCH_CREATED_BY


def test_parse_args_accepts_multiple_status_filters():
    args = MODULE.parse_args(["--status", "active", "--status", "draft"])

    assert args.status == ["active", "draft"]


def test_main_does_not_build_or_dispatch_tasks_when_all_variants_exist(
    monkeypatch, capsys
):
    monkeypatch.setattr(
        MODULE,
        "_create_batch",
        lambda args: (
            [],
            [(1, "android 已有 english 脚本"), (1, "ios 已有 english 脚本")],
            [],
            {},
        ),
    )
    monkeypatch.setattr(
        MODULE,
        "build_device_canvases",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            AssertionError("零任务时不应构造 Celery 画布")
        ),
    )

    assert MODULE.main([]) == 0
    output = capsys.readouterr().out
    assert "android 已有 english 脚本" in output
    assert "所有目标平台和语言均已有可执行脚本，无需下发任务" in output


def test_main_cancel_all_cancels_without_creating_new_batch(monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(
        MODULE,
        "cancel_unfinished_batch",
        lambda created_by: calls.append(created_by)
        or {
            "cancelled_devices": 5,
            "revoked_tasks": ["a", "b", "c"],
            "execution_ids": [10, 11],
        },
    )
    monkeypatch.setattr(
        MODULE,
        "_create_batch",
        lambda args: (_ for _ in ()).throw(
            AssertionError("取消模式不应创建新批次")
        ),
    )

    assert MODULE.main(["--cancel-all"]) == 0
    assert calls == [MODULE.BATCH_CREATED_BY]
    output = capsys.readouterr().out
    assert "已取消 5 个未结束的设备任务" in output
    assert "涉及 2 条执行记录" in output
    assert "已请求撤销 3 个 Celery 任务" in output


def test_main_cancel_all_honors_custom_batch_identifier(monkeypatch):
    calls = []
    monkeypatch.setattr(
        MODULE,
        "cancel_unfinished_batch",
        lambda created_by: calls.append(created_by)
        or {
            "cancelled_devices": 0,
            "revoked_tasks": [],
            "execution_ids": [],
        },
    )

    assert MODULE.main(["--cancel-all", "--created-by", "nightly-batch"]) == 0
    assert calls == ["nightly-batch"]
