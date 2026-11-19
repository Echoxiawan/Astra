"""
测试套件管理 API
"""
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from sqlalchemy import func
from typing import List, Optional, Any
from pydantic import BaseModel, field_validator
from datetime import datetime

from app.database import get_db
from app.models import TestSuite, TestSuiteTypeEnum, TestCase, test_suite_case_relation
from app.models.test_plan import TestPlan, test_plan_suites
from app.services.appium_script_service import list_script_variants, merge_appium_scripts
from app.services.test_plan_service import TestPlanService

router = APIRouter(prefix="/test-suites", tags=["测试套件"])


def _case_ids_matching_script_status(
    script_rows: List[tuple],
    has_script: bool,
) -> List[int]:
    """按统一的可执行脚本规则筛选用例 ID，并保持原查询顺序。

    兼容只传 (id, appium_scripts) 的调用方：导入脚本为后加的第三个字段。
    """
    matched = []
    for row in script_rows:
        if len(row) >= 3:
            case_id, appium_scripts, imported_scripts = row[0], row[1], row[2]
        else:
            case_id, appium_scripts = row[0], row[1]
            imported_scripts = None
        if bool(list_script_variants(
            merge_appium_scripts(appium_scripts, imported_scripts)
        )) is has_script:
            matched.append(case_id)
    return matched


# ========== Schemas ==========

class TestSuiteBase(BaseModel):
    app_id: int
    name: str
    type: TestSuiteTypeEnum = TestSuiteTypeEnum.regression
    description: Optional[str] = None
    precondition_case_id: Optional[int] = None
    skip_precondition_module_ids: Optional[List[int]] = None

    @field_validator('precondition_case_id', mode='before')
    @classmethod
    def empty_str_to_none(cls, v: Any) -> Any:
        """Element UI el-select clearable 清空时传空字符串，转换为 None"""
        if v == '' or v == 0:
            return None
        return v


class TestSuiteCreate(TestSuiteBase):
    pass


class TestSuiteUpdate(TestSuiteBase):
    pass


class ModuleSimple(BaseModel):
    """模块简化信息"""
    id: int
    name: str
    
    class Config:
        from_attributes = True


class TestCaseSimple(BaseModel):
    """用于套件关联展示的用例信息"""
    id: int
    title: str
    module: Optional[ModuleSimple] = None
    priority: Optional[str] = None
    tags: List[str] = []
    status: Optional[str] = None
    has_script: bool = False
    
    class Config:
        from_attributes = True


class SuiteCasesResponse(BaseModel):
    """套件关联用例分页响应"""
    items: List[TestCaseSimple]
    total: int


class TestSuiteResponse(BaseModel):
    id: int
    app_id: int
    name: str
    type: TestSuiteTypeEnum
    description: Optional[str]
    precondition_case_id: Optional[int] = None
    skip_precondition_module_ids: Optional[List[int]] = None
    case_count: int = 0
    created_at: Optional[datetime]
    updated_at: Optional[datetime]
    
    class Config:
        from_attributes = True


class TestSuiteListResponse(BaseModel):
    items: List[TestSuiteResponse]
    total: int


# ========== API 端点 ==========

@router.get("", response_model=TestSuiteListResponse)
def list_test_suites(
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    keyword: Optional[str] = None,
    type: Optional[TestSuiteTypeEnum] = None,
    app_id: Optional[int] = None,
    db: Session = Depends(get_db)
):
    """获取测试套件列表"""
    query = db.query(TestSuite)
    
    if keyword:
        query = query.filter(
            (TestSuite.name.contains(keyword)) | 
            (TestSuite.description.contains(keyword))
        )
    
    if type:
        query = query.filter(TestSuite.type == type)
    if app_id:
        query = query.filter(TestSuite.app_id == app_id)
    
    total = query.count()
    suites = query.order_by(TestSuite.updated_at.desc()).offset(skip).limit(limit).all()
    
    # 计算每个套件的用例数
    items = []
    for suite in suites:
        case_count = len(suite.test_cases) if suite.test_cases else 0
        items.append(TestSuiteResponse(
            id=suite.id,
            app_id=suite.app_id,
            name=suite.name,
            type=suite.type,
            description=suite.description,
            precondition_case_id=suite.precondition_case_id,
            skip_precondition_module_ids=suite.skip_precondition_module_ids,
            case_count=case_count,
            created_at=suite.created_at,
            updated_at=suite.updated_at
        ))
    
    return TestSuiteListResponse(items=items, total=total)


@router.get("/{suite_id}", response_model=TestSuiteResponse)
def get_test_suite(suite_id: int, db: Session = Depends(get_db)):
    """获取单个测试套件详情"""
    suite = db.query(TestSuite).filter(TestSuite.id == suite_id).first()
    if not suite:
        raise HTTPException(status_code=404, detail="测试套件不存在")
    
    case_count = len(suite.test_cases) if suite.test_cases else 0
    return TestSuiteResponse(
        id=suite.id,
        app_id=suite.app_id,
        name=suite.name,
        type=suite.type,
        description=suite.description,
        precondition_case_id=suite.precondition_case_id,
        skip_precondition_module_ids=suite.skip_precondition_module_ids,
        case_count=case_count,
        created_at=suite.created_at,
        updated_at=suite.updated_at
    )


@router.post("", response_model=TestSuiteResponse)
def create_test_suite(data: TestSuiteCreate, db: Session = Depends(get_db)):
    """创建测试套件"""
    suite = TestSuite(
        app_id=data.app_id,
        name=data.name,
        type=data.type,
        description=data.description,
        precondition_case_id=data.precondition_case_id,
        skip_precondition_module_ids=data.skip_precondition_module_ids
    )
    db.add(suite)
    db.commit()
    db.refresh(suite)
    
    return TestSuiteResponse(
        id=suite.id,
        app_id=suite.app_id,
        name=suite.name,
        type=suite.type,
        description=suite.description,
        precondition_case_id=suite.precondition_case_id,
        skip_precondition_module_ids=suite.skip_precondition_module_ids,
        case_count=0,
        created_at=suite.created_at,
        updated_at=suite.updated_at
    )


@router.put("/{suite_id}", response_model=TestSuiteResponse)
def update_test_suite(suite_id: int, data: TestSuiteUpdate, db: Session = Depends(get_db)):
    """更新测试套件"""
    suite = db.query(TestSuite).filter(TestSuite.id == suite_id).first()
    if not suite:
        raise HTTPException(status_code=404, detail="测试套件不存在")
    
    suite.name = data.name
    suite.type = data.type
    suite.description = data.description
    suite.precondition_case_id = data.precondition_case_id
    suite.skip_precondition_module_ids = data.skip_precondition_module_ids
    if data.app_id != suite.app_id:
        suite.app_id = data.app_id
        suite.test_cases = []
    
    db.commit()
    db.refresh(suite)
    
    case_count = len(suite.test_cases) if suite.test_cases else 0
    return TestSuiteResponse(
        id=suite.id,
        app_id=suite.app_id,
        name=suite.name,
        type=suite.type,
        description=suite.description,
        precondition_case_id=suite.precondition_case_id,
        skip_precondition_module_ids=suite.skip_precondition_module_ids,
        case_count=case_count,
        created_at=suite.created_at,
        updated_at=suite.updated_at
    )


@router.delete("/{suite_id}")
def delete_test_suite(suite_id: int, db: Session = Depends(get_db)):
    """删除测试套件"""
    suite = db.query(TestSuite).filter(TestSuite.id == suite_id).first()
    if not suite:
        raise HTTPException(status_code=404, detail="测试套件不存在")
    
    db.delete(suite)
    db.commit()
    
    return {"message": "删除成功"}


# ========== 套件用例管理 ==========

@router.get("/{suite_id}/cases", response_model=SuiteCasesResponse)
def get_suite_cases(
    suite_id: int,
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    search: Optional[str] = None,
    module_id: Optional[int] = None,
    priority: Optional[str] = None,
    status: Optional[str] = None,
    has_script: Optional[bool] = None,
    db: Session = Depends(get_db)
):
    """
    获取套件关联的测试用例（支持分页和过滤）
    
    - search: 按用例标题模糊搜索
    - module_id: 按模块ID过滤
    - priority: 按优先级过滤 (P0/P1/P2/P3/P4)
    - status: 按状态过滤 (active/draft)
    - has_script: 按是否存在至少一个可执行脚本变体过滤
    """
    suite = db.query(TestSuite).filter(TestSuite.id == suite_id).first()
    if not suite:
        raise HTTPException(status_code=404, detail="测试套件不存在")
    
    # 获取关联的用例ID列表
    case_ids = [c.id for c in suite.test_cases]
    if not case_ids:
        return SuiteCasesResponse(items=[], total=0)
    
    # 构建查询
    query = db.query(TestCase).filter(TestCase.id.in_(case_ids))
    
    # 应用过滤条件
    if search:
        query = query.filter(TestCase.title.contains(search))
    if module_id:
        query = query.filter(TestCase.module_id == module_id)
    if priority:
        query = query.filter(TestCase.priority == priority)
    if status:
        query = query.filter(TestCase.status == status)
    
    ordered_query = query.order_by(TestCase.id.desc())
    if has_script is None:
        total = query.count()
        cases = ordered_query.offset(skip).limit(limit).all()
    else:
        # 脚本是否可用不能只按 JSON 非空判断：脚本服务还会校验平台、语言、
        # 框架、定位器模式及来源执行等元数据。先按统一规则筛选 ID，再分页，
        # 避免总数与当前页结果不一致。
        script_rows = ordered_query.with_entities(
            TestCase.id, TestCase.appium_scripts, TestCase.imported_appium_scripts
        ).all()
        matched_ids = _case_ids_matching_script_status(script_rows, has_script)
        total = len(matched_ids)
        page_ids = matched_ids[skip:skip + limit]
        if page_ids:
            cases_by_id = {
                case.id: case
                for case in query.filter(TestCase.id.in_(page_ids)).all()
            }
            cases = [cases_by_id[case_id] for case_id in page_ids]
        else:
            cases = []
    
    # 构建响应
    result = []
    for c in cases:
        module_info = None
        if c.module:
            module_info = ModuleSimple(id=c.module.id, name=c.module.name)
        
        tags = c.tags if c.tags and isinstance(c.tags, list) else []
        
        result.append(TestCaseSimple(
            id=c.id,
            title=c.title,
            module=module_info,
            priority=c.priority,
            tags=tags,
            status=c.status,
            has_script=bool(list_script_variants(
                merge_appium_scripts(
                    c.appium_scripts,
                    getattr(c, "imported_appium_scripts", None),
                )
            ))
        ))
    
    return SuiteCasesResponse(items=result, total=total)


@router.post("/{suite_id}/cases/{case_id}")
def add_case_to_suite(suite_id: int, case_id: int, db: Session = Depends(get_db)):
    """将用例添加到套件"""
    suite = db.query(TestSuite).filter(TestSuite.id == suite_id).first()
    if not suite:
        raise HTTPException(status_code=404, detail="测试套件不存在")
    if not suite.app_id:
        raise HTTPException(status_code=400, detail="测试套件未关联APP")
    
    case = db.query(TestCase).filter(TestCase.id == case_id).first()
    if not case:
        raise HTTPException(status_code=404, detail="测试用例不存在")
    if case.app_id != suite.app_id:
        raise HTTPException(status_code=400, detail="只能关联同一APP的测试用例")
    
    if case not in suite.test_cases:
        suite.test_cases.append(case)
        _refresh_related_plan_cases(db, suite.id)
        db.commit()
    
    return {"message": "添加成功"}


@router.delete("/{suite_id}/cases/{case_id}")
def remove_case_from_suite(suite_id: int, case_id: int, db: Session = Depends(get_db)):
    """从套件移除单个用例"""
    suite = db.query(TestSuite).filter(TestSuite.id == suite_id).first()
    if not suite:
        raise HTTPException(status_code=404, detail="测试套件不存在")
    
    case = db.query(TestCase).filter(TestCase.id == case_id).first()
    if not case:
        raise HTTPException(status_code=404, detail="测试用例不存在")
    
    if case in suite.test_cases:
        suite.test_cases.remove(case)
        _refresh_related_plan_cases(db, suite.id)
        db.commit()
    
    return {"message": "移除成功"}


class BatchRemoveCasesRequest(BaseModel):
    """批量移除用例请求"""
    case_ids: List[int]


@router.delete("/{suite_id}/cases")
def batch_remove_cases_from_suite(
    suite_id: int,
    request: BatchRemoveCasesRequest,
    db: Session = Depends(get_db)
):
    """从套件批量移除用例"""
    suite = db.query(TestSuite).filter(TestSuite.id == suite_id).first()
    if not suite:
        raise HTTPException(status_code=404, detail="测试套件不存在")
    
    removed_count = 0
    for case_id in request.case_ids:
        case = db.query(TestCase).filter(TestCase.id == case_id).first()
        if case and case in suite.test_cases:
            suite.test_cases.remove(case)
            removed_count += 1
    
    if removed_count > 0:
        _refresh_related_plan_cases(db, suite.id)
        db.commit()
    
    return {"message": f"成功移除 {removed_count} 个用例", "removed_count": removed_count}


def _refresh_related_plan_cases(db: Session, suite_id: int) -> None:
    """刷新关联测试计划的用例缓存"""
    plan_ids = db.query(test_plan_suites.c.test_plan_id).filter(
        test_plan_suites.c.test_suite_id == suite_id
    ).all()
    if not plan_ids:
        return

    plan_service = TestPlanService(db)
    for (plan_id,) in plan_ids:
        plan = db.query(TestPlan).filter(TestPlan.id == plan_id).first()
        if not plan:
            continue
        suite_ids = [s.id for s in plan.test_suites] if plan.test_suites else []
        cases = plan_service._resolve_plan_cases(plan.app_id, suite_ids=suite_ids)
        plan.test_cases = cases
