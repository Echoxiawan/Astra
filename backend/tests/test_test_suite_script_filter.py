from app.api.test_suites import _case_ids_matching_script_status


def _script_metadata(platform="android", language="english"):
    return {
        "key": f"scripts/{platform}.py",
        "execution_id": 100,
        "format_version": 53,
        "framework": "pytest",
        "locator_only": True,
        "platform": platform,
        "language": language,
    }


def test_case_ids_matching_script_status_uses_executable_variants():
    valid = _script_metadata()
    invalid = {**valid, "execution_id": None}
    rows = [
        (9, {"android:english": valid}),
        (8, {"android:english": invalid}),
        (7, {}),
        (6, None),
    ]

    assert _case_ids_matching_script_status(rows, True) == [9]
    assert _case_ids_matching_script_status(rows, False) == [8, 7, 6]


def test_case_ids_matching_script_status_rejects_legacy_platform_only_key():
    legacy = _script_metadata()

    assert _case_ids_matching_script_status([(3, {"android": legacy})], True) == []
    assert _case_ids_matching_script_status([(3, {"android": legacy})], False) == [3]
