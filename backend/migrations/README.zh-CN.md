# 数据库迁移

<p align="center">
  <a href="./README.md">English</a> · 简体中文 ·
  <a href="../../README.zh-CN.md">项目 README</a>
</p>

本目录包含 Astra 的 Alembic 迁移环境和版本脚本。数据库结构变更必须同时修改 SQLAlchemy Model 并增加迁移。

## 执行迁移

先备份数据库，再在 `backend` 目录使用项目虚拟环境执行：

```bash
../.venv/bin/alembic heads
../.venv/bin/alembic current
../.venv/bin/alembic upgrade head
```

迁移使用目标环境的 `backend/.env`，Alembic 通过 `app.config` 读取 `DATABASE_URL`。禁止对来源不明或未备份的数据库直接执行迁移。

## 创建迁移

```bash
cd backend
../.venv/bin/alembic revision --autogenerate -m "描述结构变更"
```

必须人工检查自动生成的操作。在旧版本数据库的可丢弃副本上验证 upgrade 和 downgrade，再运行受影响的后端测试。自动生成无法可靠判断数据迁移、字段重命名、业务约束或生产数据回填策略。

## 约束

- 除非确实需要合并迁移，否则保持单一迁移 Head。
- 已在共享环境执行的迁移不得直接修改，应新增迁移。
- 删除性变更必须显式说明并提前备份相关数据。
- 数据回填必须有边界、可重试，并适合预期数据规模。
- 不要依赖 `Base.metadata.create_all()` 升级已有表。
