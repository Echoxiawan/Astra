# Contributing

Thanks for contributing code, documentation, tests, or deployment experience to Astra.

## First contribution: sign the CLA

Read [CLA.md](CLA.md) before opening your first pull request. Astra uses a CLA to clarify contribution licensing. You retain copyright in your contributions and grant the project the right to distribute them under Apache-2.0 and other terms, including commercial terms.

Sign by commenting on the pull request:

```text
I have read the Astra CLA and I hereby sign it.

GitHub username: @your-handle
Date: YYYY-MM-DD
```

Ticking a checkbox in the PR template is not a signature.

If your employer owns the intellectual property you create, use [CCLA.md](CCLA.md), complete Schedule A, and have an authorized company representative sign it.

> The CLA is a general template, not legal advice. Have counsel review it for commercial or corporate contributions.

### Automated CLA check

When a pull request is opened or updated, `.github/workflows/cla.yml` comments with the signature template and sets the `CLA Assistant` status check:

- only comments from the PR author are accepted;
- the comment must contain `I have read the Astra CLA and I hereby sign it.`, `GitHub username: @your-handle`, and `Date: YYYY-MM-DD`;
- a valid signature adds `cla-signed` and removes `cla-required`;
- an unsigned PR keeps `cla-required` and the check fails;
- maintainers add `cla-corporate` after confirming a Corporate CLA, and the bot treats it as signed.

Repository administrators should make `CLA Assistant` a required status check in branch protection.

## Development

1. Fork the repository and create a feature branch from the main branch.
2. Install backend dependencies:

   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r backend/requirements.txt
   ```

3. Install frontend dependencies:

   ```bash
   cd frontend
   npm install
   ```

4. Configure the local environment:

   ```bash
   cp backend/.env.example backend/.env
   ```

5. Initialize the database and start the API:

   ```bash
   cd backend
   alembic upgrade head
   python run.py
   ```

6. Before submitting:

   ```bash
   cd backend
   ../.venv/bin/python -m pytest -q

   cd ../frontend
   npm run i18n:check
   npm run build
   ```

7. Describe the purpose, impact, verification, and rollback plan in the pull request. Include screenshots or reproduction steps for UI changes.

## Code and data rules

- Never commit real passwords, tokens, API keys, LDAP/OSS credentials, device certificates, personal data, or production logs.
- Schema changes require both a SQLAlchemy model update and an Alembic migration.
- New APIs must include authentication, validation, error handling, and operation logs.
- Execution, locator, and script-template changes require tests covering both AI and script execution paths.
- Confirm the license of third-party code, images, fonts, and models, and note the source in the PR.
- Update both Chinese and English UI copy and run `npm run i18n:check`.
- Device-agent and Appium scripts live in `runtime/`; run `bash -n` and the relevant `status` command after changing them.

## License

Unless stated otherwise, contributions are licensed under the [Apache License 2.0](LICENSE) and are subject to [CLA.md](CLA.md).

Report security issues privately as described in [SECURITY.md](SECURITY.md).
