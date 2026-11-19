# 安全策略 / Security Policy

## 支持范围

Astra 只为最新主分支提供安全修复。旧版本、fork 和自行修改的构建不在支持范围内。

## 报告漏洞

请不要在公开 Issue 中披露安全问题。优先使用 GitHub 仓库的 **Private vulnerability reporting / Security Advisory**；如果仓库尚未启用该功能，请通过维护者的 GitHub 主页私信联系，并说明：

- 受影响的版本或提交；
- 操作系统、Python、Node.js、Appium 和设备类型；
- 复现步骤和影响范围；
- 必要的日志或截图（请先脱敏 Token、设备 UDID、LDAP / OSS / AI 凭据、页面内容和应用标识）。

维护者会在确认后尽快回复，并在修复可用时协调披露时间。这是个人维护项目，不承诺固定 SLA。

## 安全边界

- Astra API 默认监听 `8000`，设备代理固定监听 `5070`。两者都不要直接暴露公网。
- 设备代理没有独立认证层，包含 ADB、WDA、进程清理和 macOS Keychain 操作，只允许 Astra API / Worker 通过受信内网访问。
- Appium 默认没有认证；掌握 Appium URL 和会话 ID 等同于掌握设备控制权。
- `IOS_KEYCHAIN_PASSWORD`、Appium 宿主机密码、LDAP 密码、JWT 密钥、OSS 和 AI Key 都属于高敏感凭据，必须通过受控环境变量或密钥管理注入。
- 不要用 Astra 录制或保存真实密码、支付信息、证件号、设备 UDID 等敏感数据。
- 运行日志和截图可能包含页面内容与设备信息，提交到 Issue 前必须脱敏。
- 生产环境必须更换 `JWT_SECRET_KEY`、数据库密码、Redis 密码和所有示例凭据，并禁用 `TEST_USERS`。

## 安全研究

欢迎出于防御目的进行安全研究。请只在你拥有或获得明确授权的设备和账号上测试，不要访问他人数据、破坏服务或进行拒绝服务测试。

---

# English

## Supported versions

Astra provides security fixes only for the latest main branch. Older versions, forks, and modified builds are not supported.

## Reporting a vulnerability

Do not disclose security issues in a public Issue. Prefer GitHub's **Private vulnerability reporting / Security Advisory**. If that feature is not enabled, contact the maintainers privately through their GitHub profiles and include:

- affected version or commit;
- operating system, Python, Node.js, Appium, and device type;
- reproduction steps and impact;
- relevant logs or screenshots with tokens, device UDIDs, LDAP/OSS/AI credentials, page content, and app identifiers redacted.

Maintainers will respond as soon as practical after confirming the report and will coordinate disclosure when a fix is available. This is a personal project without a guaranteed SLA.

## Security boundaries

- The Astra API listens on `8000`; the device agent listens on `5070`. Do not expose either directly to the public internet.
- The device agent has no separate authentication layer and exposes ADB, WDA, process cleanup, and macOS Keychain operations. Allow access only from Astra API and Worker hosts over a trusted network.
- Appium has no authentication by default; an Appium URL plus session ID is equivalent to device control.
- `IOS_KEYCHAIN_PASSWORD`, Appium host passwords, LDAP passwords, JWT keys, and OSS/AI keys are high-sensitivity credentials. Inject them through controlled environment variables or a secret manager.
- Do not record or store real passwords, payment information, identity documents, or device UDIDs in Astra.
- Runtime logs and screenshots may contain page content and device details. Redact them before sharing.
- In production, replace `JWT_SECRET_KEY`, database passwords, Redis passwords, and all sample credentials, and disable `TEST_USERS`.

## Security research

Security research for defensive purposes is welcome. Test only devices and accounts you own or are explicitly authorized to use. Do not access other people's data, disrupt services, or run denial-of-service tests.
