<div align="center">

<img src="frontend/public/logo.svg" width="300" alt="Astra">

# Astra

_面向 Android / iOS（含 App+H5 混合应用）与 Web 的 AI 驱动 UI 自动化测试平台_

[![License](https://img.shields.io/badge/license-Apache--2.0-blue?style=flat-square)](./LICENSE)
[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115%2B-009688?style=flat-square&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![Vue](https://img.shields.io/badge/Vue-2.7-4FC08D?style=flat-square&logo=vue.js&logoColor=white)](https://vuejs.org/)
[![Appium](https://img.shields.io/badge/Appium-2-662D91?style=flat-square)](https://appium.io/)
[![Playwright](https://img.shields.io/badge/Playwright-1.49-2EAD33?style=flat-square)](https://playwright.dev/)
[![Platform](https://img.shields.io/badge/platform-Android%20%7C%20iOS%20%7C%20Web-lightgrey?style=flat-square)]()
[![Docker](https://img.shields.io/badge/deploy-Docker%20Compose-2496ED?style=flat-square&logo=docker&logoColor=white)](./docker-compose.yml)
[![Demo](https://img.shields.io/badge/演示站点-astra.aistores.top-1f8a70?style=flat-square)](https://astra.aistores.top)

[English](./README.md) · 简体中文 · [在线演示](https://astra.aistores.top) · [用户手册](./docs/user-guide.zh-CN.md) · [贡献指南](./CONTRIBUTING.md) · [安全策略](./SECURITY.md)

</div>

Astra 是面向 **Android / iOS 真机（含 App+H5 混合应用）** 与 **WebUI** 的开源 UI 自动化测试平台。测试人员用自然语言描述前置条件、操作步骤和断言，平台结合多模态 AI 与 **Appium 2**（移动端与 WebView 混合页面）及独立的 **Playwright** 引擎（桌面 Web 与移动 H5 模拟）理解页面、定位元素并执行操作；稳定用例可以生成独立的 `pytest + Appium` 或 `pytest + Playwright` 脚本，后续回归不再调用 AI。

Astra 负责真机设备与 Web 浏览器槽位、应用版本与 Web 环境、用例、套件、测试计划、执行记录和报告的统一管理，并把每次 AI 执行沉淀为可下载、可审计的脚本。它不依赖云真机农场，设备、浏览器、模型接口、对象/本地存储和运行数据都由部署方自行控制。

完整界面和操作流程见 [用户手册](./docs/user-guide.zh-CN.md)。

## 在线演示

- **演示地址**：https://astra.aistores.top
- **演示账号**：`demo` / `demo123`

> [!NOTE]
> 演示站点仅供界面展示与流程体验，未配置 AI 模型密钥及真机环境，测试执行等相关功能不可用。

## 工作流

```mermaid
flowchart LR
    C["自然语言用例"] --> A["AI 页面 / DOM 理解"]
    A --> E["Appium (Android/iOS/H5) 或 Playwright (WebUI)"]
    E --> R["步骤日志 / 截图 / 断言"]
    E -->|成功执行| S["独立 pytest + Appium / Playwright 脚本"]
    S --> P["脚本回归"]
    R --> P
    P --> D["执行记录与报告"]
```

平台提供两种执行模式：

| 模式 | 调用 AI | 适用场景 | 脚本行为 |
| --- | --- | --- | --- |
| AI 执行 | 是 | 新用例调试、探索、首次生成脚本 | 手动发起的非调试单用例成功后生成脚本 |
| 脚本执行 | 否 | 稳定用例的日常回归和批量执行 | 不生成，也不覆盖已有脚本 |

## 核心能力

- **AI 执行与脚本沉淀** — 多模态模型读取页面树 / DOM 快照和截图，执行自然语言步骤；成功轨迹生成可独立运行的 `pytest + Appium` 或 `pytest + Playwright` 脚本。
- **App + H5 混合自动化** — 支持 `NATIVE_APP ↔ WEBVIEW_*` 惰性上下文切换、Shadow DOM 与同源 iframe DOM 快照、React/Vue 受控输入同步，以及混合上下文 Appium 脚本生成。
- **独立 WebUI 引擎（Playwright）** — 与移动端驱动完全解耦的 Playwright 执行引擎，支持桌面端与移动 H5 视口/触控模拟、多标签页切换、`storage_state` 登录态复用，以及独立 `pytest + Playwright` 脚本回放。
- **多设备与多槽位调度** — 同设备/同槽位串行、跨设备与 Web 浏览器槽位并行，支持按平台（`android` / `ios` / `web`）、分组、标签或指定目标执行。
- **完整测试管理** — 应用与 Web 环境、版本、业务模块、用例、套件、计划、定时任务、执行记录和报告。
- **平台与语言维度** — Android / iOS / Web 脚本分开保存，按目标语言维护不同版本。
- **iOS 宿主机级签名** — 每台 Appium 宿主机单独配置 Xcode Org ID、签名身份和 Keychain 密码，多台 Mac 可独立构建 WDA。
- **Echobench 产物导入** — 直接导入 `app-steps.py` 和 AI 用例 CSV，把已有录制结果转成 Astra 用例与平台脚本。
- **可观测性** — 步骤日志、截图、断言、失败原因、Worker 监控、操作日志和飞书通知。
- **开源可部署** — Docker Compose 编排 Web、API、Worker、Beat 和 `playwright-server`；设备侧 Appium 与设备代理独立运行，并支持无 OSS 时的本地存储兜底（`LOCAL_STORAGE_FALLBACK=true`）。

## 快速开始

### 前置依赖

- MySQL 8.x，数据库字符集建议 `utf8mb4`。
- Redis 6.x，API 与 Celery Worker 都必须能访问。
- Appium 2，以及 Android 的 UiAutomator2 或 iOS 的 XCUITest 驱动（仅运行真机自动化时需要；纯 WebUI 场景可省略）。
- Playwright Server（已集成在 `docker-compose.yml` 中，用于 WebUI 执行）。
- 兼容 OpenAI API 的多模态模型服务。
- 阿里云 OSS Bucket（或设置 `LOCAL_STORAGE_FALLBACK=true` 在开发/演示环境改用本地磁盘存储）。
- LDAP 服务；仅本地开发可通过 `TEST_USERS` 绕过 LDAP。
- Docker 部署需要 Docker Engine 和 Docker Compose v2。

### Docker 启动

```bash
git clone https://github.com/Echoxiawan/Astra.git
cd Astra
cp backend/.env.example backend/.env
# 编辑 backend/.env，填写数据库、Redis、AI 和 OSS（或开启 LOCAL_STORAGE_FALLBACK=true）
docker compose up -d --build

# 已有数据库升级时执行迁移
docker compose exec backend alembic upgrade head
```

验证 API：

```bash
curl http://localhost:8000/api/health
# 输出：{"status":"ok","service":"Astra"}
```

浏览器打开 `http://localhost:3011`。

### 配置本地测试账号

本地开发没有内置账号，需要先在 `backend/.env` 中配置 `TEST_USERS`，再使用其中的用户名登录：

1. 编辑 `backend/.env`，设置本地测试用户名（多个账号用英文逗号分隔）：

   ```bash
   TEST_USERS=test123
   # 或配置多个：TEST_USERS=alice,bob
   ```

2. 重启后端使配置生效：

   ```bash
   docker compose restart backend celery-worker
   ```

3. 打开 `http://localhost:3011`，用户名填写 `TEST_USERS` 中配置的任意一个（如 `test123`），密码任意填写（如 `123456`）即可登录。

> [!NOTE]
> `TEST_USERS` 中的用户名会跳过 LDAP 校验，仅用于本地开发与调试。生产环境必须将 `TEST_USERS` 留空，并通过 LDAP 账号密码登录。

Docker Compose 启动 `frontend`、`backend`、`celery-worker`、`celery-beat` 和 `playwright-server`；MySQL、Redis、Appium、OSS（可选）和 AI 服务为外部依赖。

### 设备宿主机

每台直接连接真机的主机都必须运行 Appium 和设备代理。两个进程都在仓库根目录的 `runtime/` 中：

| 入口 | 作用 | 默认端口 |
| --- | --- | --- |
| `runtime/appium.sh` | 安装、启动、停止和诊断 Appium 2 | 4723 |
| `runtime/device_agent.py` | 设备发现、ADB / iOS 操作、WDA 和 Keychain | 5070 |
| `runtime/celery.sh` | 非 Docker 场景管理 Worker 与 Beat | 无 |
| `runtime/kill_celery.sh` | 强制停止 Celery Worker / Beat | 无 |

首次启动 Appium：

```bash
./runtime/appium.sh install
./runtime/appium.sh start
```

另开终端启动设备代理：

```bash
source .venv/bin/activate
python runtime/device_agent.py
```

验证：

```bash
curl http://127.0.0.1:4723/status
curl http://127.0.0.1:5070/health
```

然后在前端进入 **设备中心 → Appium 服务器 → 添加服务器**，填写 Astra 后端和 Worker 都能访问的 Appium 地址，例如 `http://192.0.2.10:4723`。系统会用同一主机名自动访问 `5070` 端口的设备代理，不需要单独填写代理地址。

> “测试连接”只检查 Appium `/status`。即使显示成功，设备代理也可能未启动；必须继续到设备列表执行手动同步，确认真机被发现。完整说明见 [独立运行入口](./runtime/README.zh-CN.md)。

## 本地开发

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt
cp backend/.env.example backend/.env
```

初始化数据库并启动 API：

```bash
cd backend
alembic upgrade head
python run.py
```

另开终端启动前端：

```bash
cd frontend
npm install
npm run serve
```

非 Docker 场景需要 Worker 和 Beat：

```bash
./runtime/celery.sh start all
./runtime/celery.sh status
```

## 导入 Echobench 导出

Astra 支持导入 [Echoxiawan/echobench](https://github.com/Echoxiawan/echobench) 的两类导出文件：

| 文件 | Echobench 导出入口 | 用途 |
| --- | --- | --- |
| `*-测试用例.csv` | 「AI 用例」导出 | 创建并绑定目标用例 |
| `app-steps.py` | 「导出脚本 → Python (Appium)」 | 导入平台可执行脚本 |

CSV 列固定为 `用例标题,序号,操作步骤,断言`，每行一个步骤，断言可以为空。PY 文件包含 `PLAN = json.loads("...")`，Astra 只提取该常量，不执行文件里的代码。

导入入口：**测试用例 → 导入脚本**。

- 只导入脚本：选择 `app-steps.py`，关联已有用例。
- 同时有 CSV 和 PY：先上传 `app-steps.py`，在“关联用例”中选择“随 CSV 新建用例并绑定”，再上传 CSV，补全应用、模块和前后置条件。提交后先创建用例，再绑定脚本。
- 只有 CSV 时，也可以直接通过“测试用例 → 导入”创建用例。

导入前会预览每一步的定位器和断言；坐标定位器、缺少元素定位或不支持的动作会明确提示。同一用例同一“平台 + 语言”重复导入会覆盖旧导入脚本，AI 自动生成的脚本不受影响。

## 配置

完整注释见 [`backend/.env.example`](./backend/.env.example)。常用变量如下：

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `DATABASE_URL` | `mysql+pymysql://astra:change-me@localhost:3306/astra` | MySQL 连接串 |
| `REDIS_URL` | `redis://localhost:6379/2` | 缓存和进程间通知 |
| `CELERY_BROKER_URL` | `redis://localhost:6379/3` | Celery Broker |
| `CELERY_RESULT_BACKEND` | `redis://localhost:6379/4` | Celery 结果后端 |
| `CELERY_QUEUE_NAMESPACE` | 空 | 多环境共用 Redis 时的队列命名空间 |
| `OPENAI_CONFIGS` | 空 | 多组 OpenAI 兼容服务配置（单行 JSON） |
| `OPENAI_API_KEY` | 空 | 单组模型配置的 API Key |
| `OPENAI_API_BASE` | 空 | 模型服务 Base URL |
| `OPENAI_MODEL` | `gpt-4o` | 视觉模型名称 |
| `OSS_ACCESS_KEY_ID` | 空 | 阿里云 OSS Access Key ID |
| `OSS_ACCESS_KEY_SECRET` | 空 | 阿里云 OSS Access Key Secret |
| `OSS_REGION` | `cn-shenzhen` | OSS Region |
| `OSS_BUCKET_NAME` | 空 | OSS Bucket |
| `LOCAL_STORAGE_FALLBACK` | `false` | 未配置 OSS 时是否回退到本地 `/uploads` 存储 |
| `LOCAL_STORAGE_DIR` | `/app/uploads` | 本地存储回退目录 |
| `PLAYWRIGHT_SERVER_URL` | `ws://playwright-server:3000/` | WebUI 独立 Playwright Server WebSocket 地址 |
| `WEB_STORAGE_STATE_DIR` | `/app/temp/web_storage_state` | WebUI 登录态 `storage_state` 持久化目录 |
| `LDAP_SERVER` | `ldap://localhost:389` | LDAP 地址 |
| `JWT_SECRET_KEY` | `change-me-in-production` | JWT 签名密钥，生产必须更换 |
| `TEST_USERS` | 空 | 跳过 LDAP 的本地测试用户，生产禁用 |
| `BASE_URL` | `http://localhost:8000` | 报告和安装包下载使用的外部地址 |
| `DEFAULT_APPIUM_URL` | `http://localhost:4723` | 默认 Appium 节点 |
| `ANDROID_CHROMEDRIVER_AUTODOWNLOAD` | `false` | 启动 `runtime/appium.sh` 时是否启用 `--allow-insecure chromedriver_autodownload`（Android H5 WebView 用） |
| `IOS_XCODE_ORG_ID` | 空 | iOS 全局兜底 Team ID |
| `IOS_XCODE_SIGNING_ID` | `Apple Development` | iOS 全局兜底签名身份 |
| `IOS_KEYCHAIN_PASSWORD` | 空 | 旧版全局 Keychain 密码兼容配置 |

生产环境不要提交 `backend/.env`，也不要把 OSS、LDAP、AI 密钥或设备凭据写入镜像、日志或 Issue。

## 项目结构

```text
Astra/
├── runtime/                 # Appium、设备代理、Celery 独立运行入口
│   ├── appium.sh
│   ├── device_agent.py
│   ├── celery.sh
│   └── kill_celery.sh
├── backend/
│   ├── app/api/             # HTTP API 与 WebSocket
│   ├── app/core/            # 执行引擎、断言、会话、AI 与日志
│   │   └── web/             # 独立 Playwright WebUI 引擎与 DOM 快照/校验
│   ├── app/services/        # 设备、AI、OSS/本地存储、脚本生成与报告服务
│   ├── app/tasks/           # Celery Worker 与 Beat 任务
│   ├── migrations/          # Alembic 数据库迁移
│   └── tests/               # pytest 单元测试与真实浏览器集成测试
├── frontend/                # Vue 2 管理界面与 Nginx 配置
├── docker-compose.yml       # Web、API、Worker、Beat 与 Playwright Server 编排
└── docs/                    # 用户手册、截图与联系方式
```

## 常见问题

**Appium 显示在线，但设备列表为空？**

先确认设备代理已启动，并从 Astra 后端和 Worker 所在网络访问 `http://设备宿主机:5070/health` 与 `/devices`。然后在设备列表执行手动同步。Android 还需要 ADB 授权，iOS 还需要 WDA 就绪。

**Docker 容器无法连接 MySQL、Redis 或 Appium？**

容器内的 `localhost` 指向容器自身。macOS / Windows 可使用 `host.docker.internal`；Linux 请填写 Docker 网络可达的宿主机地址，并开放端口。

**AI 执行成功但没有生成脚本？**

脚本保存依赖阿里云 OSS（`OSS_ACCESS_KEY_ID`、`OSS_ACCESS_KEY_SECRET`、`OSS_REGION`、`OSS_BUCKET_NAME`）或本地存储兜底（`LOCAL_STORAGE_FALLBACK=true`）；另外只有手动发起的非调试单用例成功执行才会生成脚本。

**iOS 首次构建设备失败？**

检查 Xcode、开发者证书、设备信任和 WebDriverAgent 签名。每台 Mac 的签名配置在 **Appium 服务器** 页面单独填写；全局 `IOS_XCODE_ORG_ID` 只作为兜底。

**Echobench 的 CSV 和 PY 分别怎么用？**

CSV 是 AI 用例导出，用于创建并绑定目标用例；PY 是 `app-steps.py` 脚本导出，用于导入平台可执行脚本。两者可以一起使用，也可以只导入其中一个。

## 安全

安全边界、漏洞报告方式和支持范围见 [SECURITY.md](./SECURITY.md)。重点：

- Appium 和设备代理默认没有认证，只允许受信内网访问，禁止暴露公网。
- 设备代理包含高权限 ADB、WDA 和 Keychain 操作，必须与 Appium 部署在同一台受控主机。
- 生产环境必须更换 `JWT_SECRET_KEY`、数据库密码、Redis 密码和所有示例凭据。
- 不要在用例、日志、截图或 Issue 中保存真实密码、令牌、设备 UDID 和业务数据。

## 贡献

欢迎提交 Issue、Pull Request 和文档改进。首次贡献前请阅读 [CONTRIBUTING.md](./CONTRIBUTING.md) 并签署 [CLA.md](./CLA.md)；企业贡献使用 [CCLA.md](./CCLA.md)。

PR 打开或更新后，CLA 机器人会自动评论签名模板，并设置 `CLA Assistant` 状态检查。请在 PR 评论中按模板回复；机器人会校验评论作者、声明文本、GitHub 用户名和日期。企业 CCLA 由维护者确认后添加 `cla-corporate` 标签。

社区行为规范见 [CODE_OF_CONDUCT.md](./CODE_OF_CONDUCT.md)。

## 联系与交流

<table>
<tr>
<td align="center" width="33%">
<img src="docs/contact/wechat-personal.png" alt="作者微信二维码" width="260"><br>
<b>作者微信</b><br>
<sub>添加时请备注 Astra</sub>
</td>
<td align="center" width="33%">
<img src="docs/contact/wechat-official.png" alt="公众号二维码" width="260"><br>
<b>公众号</b><br>
<sub>关注获取项目更新与使用文章</sub>
</td>
<td align="center" width="33%">
<a href="https://x.com/AiYouyisi"><img src="https://img.shields.io/badge/X-%40AiYouyisi-black?style=flat-square&logo=x&logoColor=white" alt="X (Twitter) @AiYouyisi"></a><br>
<b>X (Twitter)</b><br>
<sub>关注获取项目动态</sub>
</td>
</tr>
</table>

<sub>二维码仅用于项目交流；提交问题前请先阅读常见问题。</sub>

## 许可证

本项目基于 [Apache License 2.0](./LICENSE) 开源。

分发时需保留版权声明、[LICENSE](./LICENSE) 和 [NOTICE](./NOTICE)，并标注修改。

## 致谢

Astra 构建在 Appium、Playwright、FastAPI、SQLAlchemy、Celery、Vue、Element UI 和阿里云 OSS 之上。Echobench 提供了移动端录制与导出工作流，Astra 支持直接导入它的 AI 用例 CSV 与 Python 脚本产物。
