"""「应用操作录制」CSV 导入解析回归测试。

录制导出的 CSV 每行一个步骤，通过重复的用例标题归并，断言映射为期望结果。
这类文件必须走确定性解析，不能交给 AI 改写。
"""

import asyncio
import io

import pytest
from starlette.datastructures import UploadFile

from app.services.import_service import TestCaseImportService as ImportService


RECORDED_CSV = """"用例标题","序号","操作步骤","断言"
"应用操作录制",1,"点击「icon tab account nor」标签按钮","页面显示「市场」"
"应用操作录制",2,"点击「市场」入口","页面显示搜索图标「icon nav search」"
"应用操作录制",3,"在「Symbol or company name」输入框输入「2222」","「Symbol or company name」输入框显示「2222」"
"应用操作录制",4,"点击「DemoApp」选项","「DemoApp」选项显示为已选中状态"
"""


def _write_csv(tmp_path, content: str, name: str = "recorded.csv") -> str:
    path = tmp_path / name
    path.write_text(content, encoding="utf-8-sig")
    return str(path)


def test_parse_recorded_csv_merges_rows_into_one_case(tmp_path):
    path = _write_csv(tmp_path, RECORDED_CSV)

    cases = ImportService().parse_csv_strict(path)

    assert len(cases) == 1
    case = cases[0]
    assert case.title == "应用操作录制"
    assert [step.action for step in case.steps] == [
        "点击「icon tab account nor」标签按钮",
        "点击「市场」入口",
        "在「Symbol or company name」输入框输入「2222」",
        "点击「DemoApp」选项",
    ]
    assert case.steps[0].expected_result == "页面显示「市场」"
    assert case.steps[-1].expected_result == "「DemoApp」选项显示为已选中状态"


def test_parse_recorded_csv_starts_new_case_when_step_order_resets(tmp_path):
    content = """"用例标题","序号","操作步骤","断言"
"同名用例",1,"点击A","显示A"
"同名用例",2,"点击B","显示B"
"同名用例",1,"点击C","显示C"
"""
    path = _write_csv(tmp_path, content)

    cases = ImportService().parse_csv_strict(path)

    assert len(cases) == 2
    assert [step.action for step in cases[0].steps] == ["点击A", "点击B"]
    assert [step.action for step in cases[1].steps] == ["点击C"]


def test_parse_csv_requires_title_and_action_columns(tmp_path):
    path = _write_csv(tmp_path, "\"标题\",\"序号\"\n\"用例A\",1\n")

    with pytest.raises(ValueError, match="缺少必需列"):
        ImportService().parse_csv_strict(path)


def test_parse_file_keeps_recorded_csv_away_from_ai():
    class ExplodingAI:
        def _call_ai_api(self, *args, **kwargs):  # pragma: no cover - 不应被调用
            raise AssertionError("录制 CSV 不应走 AI 解析")

    upload = UploadFile(
        filename="recorded.csv",
        file=io.BytesIO(RECORDED_CSV.encode("utf-8")),
    )

    result = asyncio.run(ImportService(ai_service=ExplodingAI()).parse_file(upload))

    assert result["test_cases"][0]["title"] == "应用操作录制"
    assert len(result["test_cases"][0]["steps"]) == 4
