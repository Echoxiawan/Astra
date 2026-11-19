"""
草稿用例模型 - 用于存储 AI 解析后待确认的用例
"""
from sqlalchemy import Column, BigInteger, String, Enum, DateTime, Text, Integer, ForeignKey, JSON, Boolean
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from datetime import datetime, timedelta
from app.database import Base


class DraftTestCase(Base):
    """草稿用例表 - 与正式用例结构一致"""
    __tablename__ = "draft_test_case"
    
    id = Column(BigInteger, primary_key=True, autoincrement=True)
    
    # ===== 与正式用例一致的字段 =====
    # 用例基本信息
    title = Column(String(200), nullable=True, comment="用例标题")
    description = Column(Text, comment="用例描述")
    
    # 分类关联
    app_id = Column(BigInteger, ForeignKey("app.id"), comment="所属APP")
    module_id = Column(BigInteger, ForeignKey("business_module.id"), comment="所属业务模块")
    
    # 用例属性
    priority = Column(String(10), default="P2", comment="用例等级")
    
    # 前置条件
    preconditions = Column(Text, comment="前置条件")
    postconditions = Column(Text, comment="后置条件")
    
    # 标签（JSON数组存储）
    tags = Column(JSON, comment="用例标签")
    
    # ===== 草稿管理专用字段 =====
    # 导入会话管理
    session_id = Column(String(64), nullable=False, index=True, comment="导入会话ID")
    source_row = Column(Integer, comment="Excel原始行号")
    
    # 校验状态
    validation_errors = Column(JSON, comment="校验错误详情")
    is_valid = Column(Boolean, default=False, comment="是否通过校验")
    
    # 过期管理（24小时过期）
    expires_at = Column(DateTime, comment="过期时间")
    
    # 创建信息
    created_by = Column(String(100), comment="创建人")
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())
    
    # 关联关系
    app = relationship("App")
    module = relationship("BusinessModule")
    steps = relationship("DraftTestStep", back_populates="draft_case", order_by="DraftTestStep.step_order", cascade="all, delete-orphan")
    
    @staticmethod
    def generate_expiry_time():
        """生成24小时后的过期时间"""
        return datetime.now() + timedelta(hours=24)


class DraftTestStep(Base):
    """草稿测试步骤表"""
    __tablename__ = "draft_test_step"
    
    id = Column(BigInteger, primary_key=True, autoincrement=True)
    draft_case_id = Column(BigInteger, ForeignKey("draft_test_case.id"), nullable=False)
    step_order = Column(Integer, nullable=False, comment="步骤序号")
    
    # 操作指令
    action = Column(Text, nullable=True, comment="操作步骤（自然语言描述）")
    
    # 期望结果
    expected_result = Column(Text, comment="期望结果（文字描述）")
    expected_image_url = Column(String(500), comment="期望结果截图URL（OSS）")
    
    # 输入数据
    test_data = Column(JSON, comment="测试数据")
    
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())
    
    # 关联关系
    draft_case = relationship("DraftTestCase", back_populates="steps")
