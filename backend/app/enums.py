"""
统一枚举定义

所有枚举集中在此定义，models 和 schemas 统一从这里导入，
避免重复定义导致的维护问题。
"""
import enum


class TriggerTypeEnum(str, enum.Enum):
    """触发类型"""
    manual = "manual"
    schedule = "schedule"
    api = "api"


class ExecutionModeEnum(str, enum.Enum):
    """执行方式。"""
    ai = "ai"
    script = "script"


class ExecutionStatusEnum(str, enum.Enum):
    """执行状态"""
    pending = "pending"
    running = "running"
    success = "success"
    failed = "failed"
    partial_success = "partial_success"
    skipped = "skipped"       # 无匹配脚本等原因未执行
    cancelled = "cancelled"   # 手动取消


class StepStatusEnum(str, enum.Enum):
    """步骤状态"""
    pending = "pending"
    running = "running"
    success = "success"
    failed = "failed"
    skipped = "skipped"


# 执行链路常用状态常量。
# 直接使用枚举成员（不用 .value），以便赋值给 SQLAlchemy Enum 列时通过类型检查。
# 由于 ExecutionStatusEnum / StepStatusEnum 均继承 str，与字符串的 == 比较依然成立。
EXECUTION_STATUS_PENDING = ExecutionStatusEnum.pending
EXECUTION_STATUS_RUNNING = ExecutionStatusEnum.running
EXECUTION_STATUS_SUCCESS = ExecutionStatusEnum.success
EXECUTION_STATUS_FAILED = ExecutionStatusEnum.failed
EXECUTION_STATUS_PARTIAL_SUCCESS = ExecutionStatusEnum.partial_success
EXECUTION_STATUS_SKIPPED = ExecutionStatusEnum.skipped
EXECUTION_STATUS_CANCELLED = ExecutionStatusEnum.cancelled

STEP_STATUS_PENDING = StepStatusEnum.pending
STEP_STATUS_RUNNING = StepStatusEnum.running
STEP_STATUS_SUCCESS = StepStatusEnum.success
STEP_STATUS_FAILED = StepStatusEnum.failed
STEP_STATUS_SKIPPED = StepStatusEnum.skipped

EXECUTION_ACTIVE_STATUSES = (EXECUTION_STATUS_PENDING, EXECUTION_STATUS_RUNNING)
EXECUTION_FINISHED_STATUSES = (
    EXECUTION_STATUS_SUCCESS,
    EXECUTION_STATUS_FAILED,
    EXECUTION_STATUS_SKIPPED,
    EXECUTION_STATUS_CANCELLED,
)
STEP_ACTIVE_STATUSES = (STEP_STATUS_PENDING, STEP_STATUS_RUNNING)
USER_CANCEL_MESSAGE = "用户取消执行"
# 取消重试不产出新结果，沿用上次失败结论，以便该结果仍可再次重试。
USER_CANCEL_RETRY_MESSAGE = "用户取消重试，保留上次失败结果"



class StepPhaseEnum(str, enum.Enum):
    """步骤阶段——区分前置/主体/后置条件"""
    suite_precondition = "suite_precondition"   # 套件级前置条件
    case_precondition = "case_precondition"     # 用例级前置条件
    main = "main"                               # 主体测试步骤
    postcondition = "postcondition"             # 后置条件


class AssertionStatusEnum(str, enum.Enum):
    """断言状态"""
    pending = "pending"
    passed = "passed"
    failed = "failed"
    skipped = "skipped"
    not_applicable = "not_applicable"
