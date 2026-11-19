-- =========================================
-- 测试套件前置条件功能数据库迁移
-- =========================================

-- 1. 添加前置条件用例ID字段
ALTER TABLE test_suite 
ADD COLUMN precondition_case_id BIGINT NULL COMMENT '套件前置条件用例ID';

-- 2. 添加跳过模块ID列表字段
ALTER TABLE test_suite 
ADD COLUMN skip_precondition_module_ids JSON NULL COMMENT '跳过这些模块下的用例前置条件（JSON数组）';

-- 3. 添加外键约束
ALTER TABLE test_suite
ADD CONSTRAINT fk_suite_precondition_case 
FOREIGN KEY (precondition_case_id) REFERENCES test_case(id) ON DELETE SET NULL;

-- =========================================
-- 验证
-- =========================================
-- 查看表结构
-- DESC test_suite;
