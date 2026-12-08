# 独立运行入口

<p align="center">
  <a href="./README.md">English</a> · 简体中文 ·
  <a href="../README.zh-CN.md">项目 README</a>
</p>

本目录只是归纳四个彼此独立的运行入口，不代表它们属于同一套服务。`appium.sh` 和 `device_agent.py` 是每台 Android / iOS 真机宿主机必须手动运行的基础进程（纯 WebUI 场景使用 `docker-compose.yml` 中的独立 `playwright-server`，无需运行这两项）；`celery.sh` 和 `kill_celery.sh` 仅用于非 Docker 场景下的 Astra 后端主机。四个入口不提供统一启停，不互相拉起，也不要求绑定为操作系统服务。

| 入口 | 运行位置 | Docker 部署 | 非 Docker 部署 | 默认端口 |
| --- | --- | --- | --- | --- |
| `appium.sh` | 直接连接 Android/iOS 真机的设备宿主机 | Compose 不包含，必须手动运行 | 必须手动运行 | 4723 |
| `device_agent.py` | 与 Appium 相同的设备宿主机 | Compose 不包含，必须手动运行 | 必须手动运行 | 5070 |
| `celery.sh` | Astra 后端主机 | 不运行，Compose 已启动 Worker 和 Beat | 本地开发或独立进程部署时运行 | 无 HTTP 端口 |
| `kill_celery.sh` | Astra 后端主机 | 不运行 | 需要强制停止 Celery 时运行 | 无 HTTP 端口 |

## Appium 管理入口

`appium.sh` 负责安装、启动、停止和诊断 Appium 2，同时管理 UiAutomator2、XCUITest、WDA 和相关残留进程。它不启动 Astra API、Celery 或设备代理。

从项目根目录执行：

```bash
./runtime/appium.sh install
./runtime/appium.sh start
./runtime/appium.sh status
```

常用维护命令：

```bash
./runtime/appium.sh logs
./runtime/appium.sh diagnose
./runtime/appium.sh restart
./runtime/appium.sh stop
```

脚本读取 `backend/.env` 中的 `ANDROID_HOME` 等配置，日志写入 `backend/logs/`，PID 写入 `backend/pids/`。默认监听 `0.0.0.0:4723`，仅应在受信网络开放该端口。若用于 Android App+H5 混合 WebView 自动化，可在 `backend/.env` 中设置 `ANDROID_CHROMEDRIVER_AUTODOWNLOAD=true`，脚本会自动追加 `--allow-insecure chromedriver_autodownload`。完整说明见 [Appium 管理文档](../backend/APPIUM_README.zh-CN.md)。

## 设备代理

`device_agent.py` 是运行在设备宿主机上的独立 FastAPI 服务。Astra 后端或 Celery Worker 通过它使用宿主机能力，主要包括：

- 发现本机连接的 Android 与 iOS 真机；
- 执行受支持的 ADB shell、启动、停止与卸载操作；
- 执行 iOS URL Scheme 和应用卸载；
- 检测、编译、安装 WDA，并清理占用端口的残留进程；
- 在 macOS 上解锁 Keychain，为 WDA codesign 提供签名权限。

每台设备宿主机都必须在 Appium 之外，另开终端独立运行设备代理：

```bash
source .venv/bin/activate
python runtime/device_agent.py
```

设备宿主机需要 Python 环境并安装 `runtime/device_agent.py` 所需依赖，可直接使用 `backend/requirements.txt`。如果只复制 `runtime/` 到设备宿主机，请另外安装 FastAPI、Uvicorn 和 Requests：

```bash
python -m pip install -r backend/requirements.txt
python runtime/device_agent.py
```

验证服务：

```bash
curl http://127.0.0.1:5070/health
curl http://127.0.0.1:5070/devices
```

Astra 根据前端配置的 Appium 地址自动访问同主机 `5070` 端口。例如前端配置 `http://192.0.2.10:4723`，系统会调用 `http://192.0.2.10:5070`；前端没有单独的设备代理地址输入框。设备代理必须与 Appium 部署在同一台设备宿主机。该服务包含 ADB、WDA、进程清理和 Keychain 操作接口，目前没有独立认证层，只允许 Astra 后端或 Worker 通过受信内网访问，禁止暴露到公网。

设备代理未运行时，前端的 Appium“测试连接”仍可能显示成功，因为该按钮只检测 Appium `/status`；但设备发现、同步、ADB 兜底、WDA 管理和宿主机 Keychain 操作会失败。因此部署验收必须分别检查 4723 和 5070。

## 前端登记设备宿主机

两个进程启动后，在 Astra 前端进入 **设备中心 → Appium 服务器 → 添加服务器**：

1. **名称**：填写便于识别的设备宿主机名称，例如 `mac-mini-01`。
2. **URL**：填写 Astra 后端和 Celery Worker 实际可访问的 Appium 地址，例如 `http://192.0.2.10:4723`，不要填写设备宿主机自身才能访问的 `localhost`。
3. **描述**：可填写设备平台、机房或用途。
4. 保存后点击 **测试连接**，确认 Appium 状态为在线。
5. 进入 **设备中心 → 设备列表** 执行手动同步，确认 `device_agent:5070` 返回的真机被发现。

系统只保存 Appium URL，并使用该 URL 的主机名固定推导设备代理地址：

```text
前端配置：http://192.0.2.10:4723
Appium：   http://192.0.2.10:4723/status
设备代理： http://192.0.2.10:5070/devices
```

前端“测试连接”不验证 5070。部署前应从 Astra 后端和 Celery Worker 所在网络分别验证：

```bash
curl http://192.0.2.10:4723/status
curl http://192.0.2.10:5070/health
curl http://192.0.2.10:5070/devices
```

## Celery 管理入口

`celery.sh` 只用于非 Docker 场景，独立管理 Celery Worker 和 Celery Beat：

- Worker 消费 `celery`、`execution`、`download` 队列，执行测试与下载任务；
- Beat 投递定时计划与周期清理任务；
- 队列名由 `backend/.env` 中的 `CELERY_QUEUE_NAMESPACE` 计算，避免跨环境消费。

Docker 部署已经在 `docker-compose.yml` 中定义 `celery-worker` 和 `celery-beat`，不要再运行此脚本，否则可能出现重复 Worker 或重复调度。

本地开发或独立进程部署时，从项目根目录执行：

```bash
./runtime/celery.sh start all
./runtime/celery.sh status
```

常用维护命令：

```bash
./runtime/celery.sh logs worker
./runtime/celery.sh logs beat
./runtime/celery.sh restart worker
./runtime/celery.sh stop all
```

脚本使用项目根目录 `.venv`，读取 `backend/.env`，日志写入 `backend/logs/`，PID 写入 `backend/pids/`。完整说明见 [Celery 管理文档](../backend/CELERY_README.zh-CN.md)。

## 强制停止 Celery

`kill_celery.sh` 只匹配实际的 Celery Worker/Beat 进程，并清理 `backend/pids/` 下的 PID 文件：

```bash
./runtime/kill_celery.sh
```

仅在 Celery 进程失去响应、`celery.sh stop` 无法完成时使用。Docker 部署请直接操作 Compose 服务，不要运行此脚本。

## 典型部署组合

### Docker 部署 Astra，设备在另一台主机

- Astra 主机运行 `docker compose up -d`，Celery 与 WebUI 所需的 `playwright-server` 均由 Compose 管理；
- 每台 Android / iOS 真机宿主机手动运行 `appium.sh`；
- 每台真机宿主机另开终端手动运行 `device_agent.py`；
- 在 Astra 前端登记该宿主机的 Appium URL，系统据此推导设备代理地址；
- 不运行 `celery.sh`。

### Docker 纯 WebUI 部署

- Astra 主机运行 `docker compose up -d`，Compose 自动启动 API、前端、Worker、Beat 与 `playwright-server`（`ws://playwright-server:3000/`）；
- 无需运行 Appium 与 `device_agent.py`；
- 直接在前端 **设备中心 → 设备列表 → 手动添加** 中创建 Web 浏览器槽位即可执行。

### 全部在本机开发

- 本地运行 Astra API 和前端；
- 使用 `celery.sh` 启动 Worker 与 Beat；
- 使用 `appium.sh` 启动 Appium；
- 另开终端运行 `device_agent.py`；
- 在前端登记本机可达的 Appium URL。

### 只部署设备节点

- 运行 `appium.sh` 提供 Appium 服务；
- 另开终端运行 `device_agent.py` 提供设备发现和宿主机操作能力；
- 在 Astra 前端登记此节点的 Appium URL；
- 不运行 Astra API、前端和 `celery.sh`。
