Generic single-database configuration.
# Database Migrations

<p align="center">
  English · <a href="./README.zh-CN.md">简体中文</a> ·
  <a href="../../README.md">Project README</a>
</p>

This directory contains Astra's Alembic migration environment and version scripts. Database schema changes must include both SQLAlchemy model updates and a migration.

## Apply migrations

Back up the database first, then run from `backend` with the project virtual environment:

```bash
../.venv/bin/alembic heads
../.venv/bin/alembic current
../.venv/bin/alembic upgrade head
```

Use the same `backend/.env` as the target deployment; Alembic reads `DATABASE_URL` through `app.config`. Do not run migrations against an unknown or unbacked-up database.

## Create a migration

```bash
cd backend
../.venv/bin/alembic revision --autogenerate -m "describe schema change"
```

Review generated operations manually. Verify upgrade and downgrade behavior on a disposable copy of the previous schema, then run the affected backend tests. Autogeneration cannot reliably infer data migrations, renames, application invariants, or safe production backfills.

## Rules

- Keep one linear migration head unless an intentional merge revision is required.
- Never edit a migration already applied to shared environments; add a new migration.
- Make destructive changes explicit and back up affected data.
- Keep data backfills bounded, restartable, and safe for the expected dataset size.
- Do not rely on `Base.metadata.create_all()` to upgrade existing tables.
