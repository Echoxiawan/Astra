import os
import json
import tempfile
from typing import List, Dict, Any, Optional
from dataclasses import dataclass, field
import re

from fastapi import UploadFile


@dataclass
class ParsedStep:
    action: str
    expected_result: Optional[str] = None
    test_data: Optional[Dict[str, Any]] = None


@dataclass
class ParsedTestCase:
    title: str
    description: Optional[str] = None
    module_code: Optional[str] = None
    priority: str = "P2"
    preconditions: Optional[str] = None
    tags: List[str] = field(default_factory=list)
    steps: List[ParsedStep] = field(default_factory=list)
    
    def to_dict(self):
        return {
            "title": self.title,
            "description": self.description,
            "module_code": self.module_code,
            "priority": self.priority,
            "preconditions": self.preconditions,
            "tags": self.tags,
            "steps": [
                {
                    "action": s.action,
                    "expected_result": s.expected_result,
                    "test_data": s.test_data
                }
                for s in (self.steps or [])
            ]
        }


# Excel严格格式列定义
EXCEL_COLUMNS = {
    "用例标题": "title",
    "所属模块": "module_code",
    "优先级": "priority",
    "前置条件": "preconditions",
    "标签": "tags",
    "步骤序号": "step_order",
    "操作步骤": "action",
    "期望结果": "expected_result",
    "测试数据": "test_data"
}

REQUIRED_COLUMNS = ["用例标题", "操作步骤"]

# CSV 录制格式列别名（应用操作录制导出：用例标题/序号/操作步骤/断言）
CSV_COLUMN_ALIASES = {
    "title": ("用例标题", "用例名称", "标题"),
    "step_order": ("序号", "步骤序号", "步骤编号"),
    "action": ("操作步骤", "操作指令", "步骤"),
    "expected_result": ("断言", "期望结果", "预期结果"),
}


class TestCaseImportService:
    """测试用例导入服务，支持多种文件格式"""
    
    SUPPORTED_EXTENSIONS = {'.xlsx', '.xls', '.csv'}
    
    def __init__(self, ai_service=None):
        self.ai_service = ai_service
    
    async def parse_file(self, file: UploadFile) -> Dict[str, Any]:
        """解析上传的测试用例文件"""
        filename = file.filename or "unknown"
        ext = os.path.splitext(filename)[1].lower()
        
        if ext not in self.SUPPORTED_EXTENSIONS:
            raise ValueError(f"不支持的文件格式: {ext}。支持的格式: {', '.join(sorted(self.SUPPORTED_EXTENSIONS))}")
        
        content = await file.read()
        
        with tempfile.NamedTemporaryFile(delete=False, suffix=ext) as tmp:
            tmp.write(content)
            tmp_path = tmp.name
        
        try:
            raw_content = self._extract_content(tmp_path, ext)
            
            if ext == '.csv':
                # 录制导出的 CSV 步骤已包含精确的元素名称，必须按原样解析，
                # 交给 AI 改写会丢失或篡改录制指令。
                parsed_cases = self.parse_csv_strict(tmp_path)
            elif self.ai_service:
                parsed_cases = await self._ai_parse(raw_content)
            else:
                parsed_cases = self._simple_parse(raw_content, ext)
            
            return {
                "filename": filename,
                "format": ext,
                "raw_content": raw_content[:2000] if len(raw_content) > 2000 else raw_content,
                "test_cases": [tc.to_dict() for tc in parsed_cases]
            }
        finally:
            os.unlink(tmp_path)
    
    def _extract_content(self, file_path: str, ext: str) -> str:
        """根据文件类型提取内容"""
        if ext in ('.xlsx', '.xls'):
            return self._extract_excel(file_path)
        elif ext == '.csv':
            return self._extract_csv(file_path)
        elif ext == '.json':
            return self._extract_json(file_path)
        elif ext == '.md':
            return self._extract_markdown(file_path)
        elif ext == '.txt':
            return self._extract_text(file_path)
        elif ext == '.docx':
            return self._extract_docx(file_path)
        else:
            raise ValueError(f"不支持的格式: {ext}")
    
    def _extract_excel(self, file_path: str) -> str:
        """提取 Excel 文件内容（返回JSON格式的结构化数据）"""
        try:
            import openpyxl
            wb = openpyxl.load_workbook(file_path, read_only=True)
            
            result = {"sheets": []}
            for sheet in wb.worksheets:
                sheet_data = {"name": sheet.title, "rows": []}
                for row in sheet.iter_rows(values_only=True):
                    row_data = [str(cell) if cell is not None else "" for cell in row]
                    if any(cell.strip() for cell in row_data):
                        sheet_data["rows"].append(row_data)
                result["sheets"].append(sheet_data)
            
            return json.dumps(result, ensure_ascii=False)
        except ImportError:
            raise ValueError("未安装 openpyxl，请执行: pip install openpyxl")
    
    def parse_excel_strict(self, file_path: str) -> List[ParsedTestCase]:
        """严格格式解析Excel用例文件
        
        Excel格式要求：
        - 第一行必须是表头
        - 必需列：用例标题、操作步骤
        - 可选列：所属模块、优先级、前置条件、标签、步骤序号、期望结果、期望截图URL、测试数据
        - 一个用例可以有多个步骤，通过用例标题合并
        """
        try:
            import openpyxl
            wb = openpyxl.load_workbook(file_path, read_only=True)
        except ImportError:
            raise ValueError("未安装 openpyxl，请执行: pip install openpyxl")
        
        cases = []
        
        for sheet in wb.worksheets:
            rows = list(sheet.iter_rows(values_only=True))
            if not rows:
                continue
            
            header = [str(cell).strip() if cell else "" for cell in rows[0]]
            
            missing_cols = [col for col in REQUIRED_COLUMNS if col not in header]
            if missing_cols:
                raise ValueError(f"工作表 '{sheet.title}' 缺少必需列: {', '.join(missing_cols)}")
            
            col_map = {}
            for i, col_name in enumerate(header):
                if col_name in EXCEL_COLUMNS:
                    col_map[EXCEL_COLUMNS[col_name]] = i
            
            current_case = None
            
            for row_idx, row in enumerate(rows[1:], start=2):
                row_data = {key: self._get_cell_value(row, idx) for key, idx in col_map.items()}
                
                title = row_data.get("title", "").strip()
                action = row_data.get("action", "").strip()
                
                if not action:
                    continue
                
                if title:
                    if current_case:
                        cases.append(current_case)
                    
                    tags = []
                    if row_data.get("tags"):
                        tags = [t.strip() for t in row_data["tags"].split(",") if t.strip()]
                    
                    priority = row_data.get("priority", "P2")
                    if priority not in ["P0", "P1", "P2", "P3", "P4"]:
                        priority = "P2"
                    
                    current_case = ParsedTestCase(
                        title=title,
                        module_code=row_data.get("module_code"),
                        priority=priority,
                        preconditions=row_data.get("preconditions"),
                        tags=tags
                    )
                
                if current_case:
                    test_data = None
                    if row_data.get("test_data"):
                        try:
                            test_data = json.loads(row_data["test_data"])
                        except json.JSONDecodeError:
                            test_data = {"raw": row_data["test_data"]}
                    
                    step = ParsedStep(
                        action=action,
                        expected_result=row_data.get("expected_result"),
                        test_data=test_data
                    )
                    current_case.steps.append(step)
            
            if current_case:
                cases.append(current_case)
        
        return cases
    
    def parse_csv_strict(self, file_path: str) -> List[ParsedTestCase]:
        """严格解析 CSV 用例文件，兼容「应用操作录制」导出的逐行步骤格式。

        格式要求：
        - 第一行必须是表头，必需列：用例标题、操作步骤
        - 可选列：序号（用于识别用例边界）、断言（映射为步骤期望结果）
        - 同一用例的多行步骤共用同一个用例标题；序号重新从 1 开始视为新用例
        """
        import csv

        with open(file_path, 'r', encoding='utf-8-sig', newline='') as f:
            rows = [row for row in csv.reader(f) if any(cell.strip() for cell in row)]

        if not rows:
            return []

        header = [cell.strip() for cell in rows[0]]

        col_map = {}
        for key, aliases in CSV_COLUMN_ALIASES.items():
            for alias in aliases:
                if alias in header:
                    col_map[key] = header.index(alias)
                    break

        required_keys = (("title", "用例标题"), ("action", "操作步骤"))
        missing_cols = [label for key, label in required_keys if key not in col_map]
        if missing_cols:
            raise ValueError(f"CSV 文件缺少必需列: {', '.join(missing_cols)}")

        def cell(row: List[str], key: str) -> str:
            idx = col_map.get(key)
            if idx is None or idx >= len(row):
                return ''
            return row[idx].strip()

        cases: List[ParsedTestCase] = []
        current_case: Optional[ParsedTestCase] = None

        for row in rows[1:]:
            action = cell(row, 'action')
            if not action:
                continue

            title = cell(row, 'title')
            step_order = cell(row, 'step_order')
            starts_new_case = (
                current_case is None
                or (title and title != current_case.title)
                or (step_order == '1' and bool(current_case.steps))
            )

            if starts_new_case:
                if current_case:
                    cases.append(current_case)
                current_case = ParsedTestCase(title=title or '导入的测试用例')
            elif title and not current_case.title:
                current_case.title = title

            current_case.steps.append(ParsedStep(
                action=action,
                expected_result=cell(row, 'expected_result') or None
            ))

        if current_case:
            cases.append(current_case)

        return cases

    def _get_cell_value(self, row: tuple, idx: int) -> Optional[str]:
        """安全获取单元格值"""
        if idx is None or idx >= len(row):
            return None
        value = row[idx]
        return str(value).strip() if value is not None else None
    
    def _extract_csv(self, file_path: str) -> str:
        """提取 CSV 文件内容"""
        import csv
        content = []
        with open(file_path, 'r', encoding='utf-8-sig') as f:
            reader = csv.reader(f)
            for row in reader:
                content.append(" | ".join(row))
        return "\n".join(content)
    
    def _extract_json(self, file_path: str) -> str:
        """提取 JSON 文件内容"""
        with open(file_path, 'r', encoding='utf-8') as f:
            data = json.load(f)
        return json.dumps(data, ensure_ascii=False, indent=2)
    
    def _extract_markdown(self, file_path: str) -> str:
        """提取 Markdown 文件内容"""
        with open(file_path, 'r', encoding='utf-8') as f:
            return f.read()
    
    def _extract_text(self, file_path: str) -> str:
        """提取纯文本文件内容"""
        with open(file_path, 'r', encoding='utf-8') as f:
            return f.read()
    
    def _extract_docx(self, file_path: str) -> str:
        """提取 Word 文档内容"""
        try:
            from docx import Document
            doc = Document(file_path)
            content = []
            for para in doc.paragraphs:
                if para.text.strip():
                    content.append(para.text)
            for table in doc.tables:
                for row in table.rows:
                    row_text = " | ".join([cell.text for cell in row.cells])
                    if row_text.strip():
                        content.append(row_text)
            return "\n".join(content)
        except ImportError:
            raise ValueError("未安装 python-docx，请执行: pip install python-docx")
    
    def _simple_parse(self, raw_content: str, ext: str) -> List[ParsedTestCase]:
        """简单解析（不使用 AI）"""
        if ext == '.json':
            return self._parse_json_content(raw_content)
        else:
            return self._parse_text_content(raw_content)
    
    def _parse_json_content(self, content: str) -> List[ParsedTestCase]:
        """解析 JSON 格式的测试用例"""
        try:
            data = json.loads(content)
        except json.JSONDecodeError:
            return [ParsedTestCase(title="导入的测试用例", steps=[
                ParsedStep(action=content[:500])
            ])]
        
        if isinstance(data, list):
            cases = []
            for item in data:
                if isinstance(item, dict):
                    cases.append(self._dict_to_test_case(item))
            return cases if cases else [ParsedTestCase(title="导入的测试用例", steps=[])]
        elif isinstance(data, dict):
            return [self._dict_to_test_case(data)]
        else:
            return [ParsedTestCase(title="导入的测试用例", steps=[])]
    
    def _dict_to_test_case(self, d: dict) -> ParsedTestCase:
        """将字典转换为测试用例对象"""
        title = d.get('title') or d.get('name') or d.get('用例名称') or d.get('测试用例') or "未命名用例"
        desc = d.get('description') or d.get('描述') or d.get('desc')
        
        steps = []
        raw_steps = d.get('steps') or d.get('操作步骤') or d.get('测试步骤') or []
        
        if isinstance(raw_steps, list):
            for s in raw_steps:
                if isinstance(s, str):
                    steps.append(ParsedStep(action=s))
                elif isinstance(s, dict):
                    action = s.get('action') or s.get('instruction') or s.get('操作') or s.get('步骤') or str(s)
                    expected = s.get('expected') or s.get('expected_result') or s.get('预期结果') or s.get('预期')
                    steps.append(ParsedStep(action=action, expected_result=expected))
        elif isinstance(raw_steps, str):
            for line in raw_steps.split('\n'):
                line = line.strip()
                if line:
                    steps.append(ParsedStep(action=line))
        
        return ParsedTestCase(title=title, description=desc, steps=steps)
    
    def _parse_text_content(self, content: str) -> List[ParsedTestCase]:
        """解析文本格式的测试用例"""
        lines = content.strip().split('\n')
        cases = []
        current_case = None
        current_steps = []
        
        # 匹配步骤编号模式：1. 2. 1、2、1) 2) - * 等
        step_pattern = re.compile(r'^(\d+[\.、\)\]:]?\s*|[-*]\s+)')
        
        for line in lines:
            line = line.strip()
            if not line:
                continue
            
            if line.startswith('#') or line.startswith('用例') or line.startswith('测试用例'):
                if current_case and current_steps:
                    current_case.steps = current_steps
                    cases.append(current_case)
                
                title = re.sub(r'^#+\s*', '', line)
                title = re.sub(r'^(用例|测试用例)[：:]\s*', '', title)
                current_case = ParsedTestCase(title=title or "导入的测试用例")
                current_steps = []
            elif step_pattern.match(line):
                step_text = step_pattern.sub('', line).strip()
                if step_text:
                    current_steps.append(ParsedStep(action=step_text))
            elif current_case is None:
                current_case = ParsedTestCase(title="导入的测试用例")
                current_steps.append(ParsedStep(action=line))
            else:
                if current_steps:
                    current_steps[-1].expected_result = line
                else:
                    current_steps.append(ParsedStep(action=line))
        
        if current_case:
            current_case.steps = current_steps
            cases.append(current_case)
        
        if not cases:
            steps = [ParsedStep(action=line.strip()) 
                     for line in lines if line.strip()]
            cases = [ParsedTestCase(title="导入的测试用例", steps=steps)]
        
        return cases
    
    async def _ai_parse(self, raw_content: str) -> List[ParsedTestCase]:
        """使用 AI 解析 Excel 内容，生成符合系统的可执行步骤"""
        prompt = f"""你是一个APP自动化测试专家。请将以下Excel测试用例解析为可执行的自动化测试步骤。

## 原始Excel内容（JSON格式）
{raw_content[:6000]}

## 输出要求
请输出 JSON 格式（直接输出 JSON，不要添加 markdown 代码块）：
[
  {{
    "title": "用例标题",
    "description": "用例描述（可选）",
    "priority": "P0/P1/P2/P3/P4",
    "module_code": "模块名称（可选）",
    "preconditions": "前置条件（可选）",
    "tags": ["标签1", "标签2"],
    "steps": [
      {{"action": "自然语言操作指令", "expected_result": "预期结果"}}
    ]
  }}
]

## 操作步骤转换规则
将用例中的操作步骤转换为清晰的自然语言指令，适合APP自动化测试：

1. 点击操作："点击登录按钮"、"点击底部导航的首页图标"
2. 输入操作："在用户名输入框输入 admin"、"输入验证码 1234"
3. 滑动操作："向上滑动页面"、"向左滑动轮播图"
4. 等待操作："等待页面加载完成"、"等待3秒"
5. 验证操作："检查是否显示登录成功提示"

## 注意事项
1. 每个步骤应该是一个独立的UI操作
2. 将多个操作合并在一行的内容拆分成多个独立步骤
3. 去除重复或冗余的步骤
4. 如果原始用例缺少优先级，默认使用 P2
5. 如果内容包含多个用例，请分别解析
"""
        try:
            response = self.ai_service._call_ai_api(prompt, max_tokens=4000)
            if not response:
                return self._simple_parse(raw_content, '.xlsx')
            response = response.strip()
            if response.startswith('```'):
                response = re.sub(r'^```\w*\n?', '', response)
                response = re.sub(r'\n?```$', '', response)
            
            data = json.loads(response)
            
            if isinstance(data, dict):
                data = [data]
            
            cases = []
            for item in data:
                steps = []
                for s in item.get('steps', []):
                    steps.append(ParsedStep(
                        action=s.get('action') or s.get('instruction', ''),
                        expected_result=s.get('expected_result') or s.get('expected')
                    ))
                
                # 解析优先级
                priority = item.get('priority', 'P2')
                if priority not in ['P0', 'P1', 'P2', 'P3', 'P4']:
                    priority = 'P2'
                
                # 解析标签
                tags = item.get('tags', [])
                if isinstance(tags, str):
                    tags = [t.strip() for t in tags.split(',') if t.strip()]
                
                cases.append(ParsedTestCase(
                    title=item.get('title') or item.get('name', '导入的测试用例'),
                    description=item.get('description'),
                    module_code=item.get('module_code'),
                    priority=priority,
                    preconditions=item.get('preconditions'),
                    tags=tags,
                    steps=steps
                ))
            return cases
            
        except Exception as e:
            print(f"AI parse error: {e}")
            return self._simple_parse(raw_content, '.xlsx')
