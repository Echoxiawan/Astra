## 变更说明

<!-- 这个 PR 解决什么问题？关联 Issue 请写 Fixes #123。 -->

## 影响范围

- [ ] 后端 API / 执行引擎
- [ ] 前端界面 / 国际化
- [ ] 数据库模型 / Alembic 迁移
- [ ] `runtime/` 设备侧脚本
- [ ] 文档 / 部署配置

## 验证方式

<!-- 写清实际执行过的命令和结果，不要只写“已测试”。 -->

```bash
# 示例
cd backend && ../.venv/bin/python -m pytest -q
cd frontend && npm run i18n:check && npm run build
```

## 回滚方案

<!-- 数据库迁移、配置变更或设备脚本变更必须写明回滚步骤。 -->

## 安全检查

- [ ] 未提交真实密码、Token、API Key、设备证书、设备 UDID 或生产日志
- [ ] 新增 API 已包含认证、参数校验和异常处理
- [ ] 新增配置项已补充 `backend/.env.example`
- [ ] 涉及数据库结构时已提供 Alembic 迁移
- [ ] 涉及执行引擎或定位器时已补充测试

## CLA

- [ ] 我已阅读并签署 [CLA.md](../CLA.md)（企业贡献请使用 [CCLA.md](../CCLA.md)）

> 勾选此复选框不代表完成签署。首次贡献必须在 PR 评论中粘贴 CLA 固定声明，见 [CONTRIBUTING.md](../CONTRIBUTING.md)。
