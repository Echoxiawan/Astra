"""
断言相关枚举

注意：传统断言模型（TestStepAssertion、ExecutionAssertionResult）已移除。
现在只使用 AI 断言，通过 test_steps 表的 expected_result 和 expected_image_url 字段。
"""
import enum


class AssertionTypeEnum(str, enum.Enum):
    """断言类型枚举（仅用于结果标记）"""
    ai_verify = "ai_verify"  # AI 文本验证
    image_match = "image_match"  # AI 图片匹配


class AssertionStatusEnum(str, enum.Enum):
    """断言状态枚举"""
    pending = "pending"
    passed = "passed"
    failed = "failed"
    skipped = "skipped"
    error = "error"
    not_applicable = "not_applicable"  # 无需断言
