# 贡献指南

感谢你愿意为 Astra 贡献代码、文档、测试或部署经验。

## 首次贡献：签署 CLA

提交第一个 Pull Request 之前，请先阅读 [CLA.md](CLA.md)。Astra 使用 CLA 明确贡献授权，贡献者保留自己的版权，同时授予项目按 Apache-2.0 及后续其他许可（包括商业许可）分发贡献的权利。

在 PR 评论中粘贴以下内容完成签署：

```text
I have read the Astra CLA and I hereby sign it.

GitHub username: @your-handle
Date: YYYY-MM-DD
```

只勾选 PR 模板里的 CLA 复选框不算完成签署，必须以 PR 评论中的声明为准。

如果贡献属于你的雇主，或你的雇主对你在工作中创造的知识产权享有权利，请使用 [CCLA.md](CCLA.md)，填写 Schedule A 并由公司授权代表签署。

> CLA 文本是通用模板，不构成法律意见；涉及商业授权或企业贡献时，建议由律师审阅。

### CLA 自动检查

PR 打开或更新后，`.github/workflows/cla.yml` 会自动评论签名模板，并设置 `CLA Assistant` 状态检查：

- 只有 PR 作者本人的评论会被识别；
- 评论必须包含 `I have read the Astra CLA and I hereby sign it.`、`GitHub username: @你的用户名` 和 `Date: YYYY-MM-DD`；
- 识别成功后添加 `cla-signed` 标签并移除 `cla-required`；
- 未识别时保留 `cla-required`，PR 检查为失败；
- 企业 CCLA 由维护者确认后添加 `cla-corporate` 标签，机器人同样视为已签署。

仓库管理员应在分支保护中把 `CLA Assistant` 设为 required status check，防止未签署 PR 被合并。

## 开发流程

1. Fork 仓库并从主分支创建功能分支。
2. 安装后端依赖：

   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r backend/requirements.txt
   ```

3. 安装前端依赖：

   ```bash
   cd frontend
   npm install
   ```

4. 配置本地环境：

   ```bash
   cp backend/.env.example backend/.env
   ```

5. 初始化数据库并启动服务：

   ```bash
   cd backend
   alembic upgrade head
   python run.py
   ```

6. 提交前执行：

   ```bash
   cd backend
   ../.venv/bin/python -m pytest -q

   cd ../frontend
   npm run i18n:check
   npm run build
   ```

7. 在 PR 中说明变更目的、影响范围、验证方式和回滚方式。UI 改动请附截图或操作说明。

## 代码与数据约定

- 不要提交真实密码、Token、API Key、LDAP / OSS 凭据、设备证书、个人数据或生产日志。
- 数据库结构变更必须同时修改 SQLAlchemy Model 并增加 Alembic 迁移，不能只依赖 `create_all`。
- 新增 API 必须包含认证、参数校验、异常处理和操作日志；不要绕过现有 `require_auth` / `log_operation` 体系。
- 执行引擎、定位器和脚本模板改动必须补充对应测试，并验证 AI 执行与脚本执行两条链路。
- 第三方代码、图片、字体和模型必须确认许可证兼容，并在 PR 中注明来源。
- 中英文界面文案必须同时更新，并通过 `npm run i18n:check`。
- 设备代理和 Appium 管理脚本位于 `runtime/`，改动后至少执行 `bash -n` 和对应 `status` 命令。

## 许可证

除非另有明确说明，你提交的贡献按 [Apache License 2.0](LICENSE) 授权，并同时受 [CLA.md](CLA.md) 约束。

安全问题请按 [SECURITY.md](SECURITY.md) 私下报告，不要公开提交漏洞细节。
