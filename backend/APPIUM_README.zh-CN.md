# Appium 管理脚本使用说明

<p align="center">
  <a href="./APPIUM_README.md">English</a> · 简体中文 ·
  <a href="../README.zh-CN.md">项目 README</a>
</p>

## 概述

`runtime/appium.sh` 是独立的 Appium 管理入口，提供自动安装、启动、停止、状态查看和故障诊断。它不启动 Astra API、Celery 或设备代理，也不要求注册为系统服务。

## 功能特性

- ✅ **自动安装检测** - 启动前自动检查并安装 Appium
- ✅ **驱动管理** - 自动安装 UiAutomator2 (Android) 和 XCUITest (iOS) 驱动
- ✅ **后台运行** - 使用 nohup 在后台运行，不占用终端
- ✅ **日志记录** - 所有日志保存到 `logs/appium.log`
- ✅ **状态监控** - 实时查看安装和运行状态
- ✅ **智能停止** - 正确清理进程和 PID 文件

## 快速开始

```bash
cd /path/to/Astra

# 一键启动（自动安装+启动）
./runtime/appium.sh start
```

脚本会自动：
1. 检查 Appium 是否已安装
2. 如果未安装则自动安装
3. 安装 Android 和 iOS 驱动
4. 启动服务器并验证连接

## 命令详解

### 查看状态

```bash
./runtime/appium.sh status
```

显示内容：
- Appium 安装状态和版本
- 服务器运行状态（PID）
- 端口监听状态
- API 响应状态
- 已安装的驱动列表

**输出示例**：
```
===================================
Appium 状态
===================================
✓ Appium 已安装 (版本: 2.x.x)
✓ 服务器: 运行中 (PID: 12345)
✓ 端口 4723: 已监听
✓ API: 响应正常
===================================

已安装的驱动:
  uiautomator2@2.x.x [installed]
  xcuitest@4.x.x [installed]
```

### 安装 Appium

```bash
./runtime/appium.sh install
```

执行操作：
1. 检查 npm 是否已安装
2. 全局安装 Appium
3. 安装 UiAutomator2 驱动（Android）
4. 安装 XCUITest 驱动（iOS，仅 macOS）

**注意**：需要先安装 Node.js 和 npm。

### 启动服务器

```bash
./runtime/appium.sh start
```

启动参数：
- **地址**: 0.0.0.0
- **端口**: 4723
- **日志**: logs/appium.log
- **PID 文件**: pids/appium.pid

服务器启动后会自动验证连接。

#### Android App+H5 混合 WebView 支持

若需要测试 Android App 内嵌的 H5 WebView 页面，可在 `backend/.env` 中开启 Chromedriver 自动下载：

```dotenv
ANDROID_CHROMEDRIVER_AUTODOWNLOAD=true
```

开启后，`runtime/appium.sh` 启动时会自动附加 `--allow-insecure chromedriver_autodownload`，以匹配真机 WebView 内核版本。请确保仅在受信内网环境中开启该选项。

### 停止服务器

```bash
./runtime/appium.sh stop
```

停止流程：
1. 发送 TERM 信号优雅关闭
2. 等待最多 10 秒
3. 如果仍在运行则强制杀死
4. 清理 PID 文件和残留进程

### 重启服务器

```bash
./runtime/appium.sh restart
```

等同于：
```bash
./runtime/appium.sh stop
./runtime/appium.sh start
```

### 查看日志

```bash
./runtime/appium.sh logs
```

实时输出 `logs/appium.log` 的内容（tail -f）。

## 文件结构

```
Astra/
├── runtime/
│   ├── appium.sh       # Appium 独立管理入口
│   └── device_agent.py # 设备代理独立入口
└── backend/
    ├── logs/            # 日志目录
    │   └── appium.log   # Appium 日志
    └── pids/            # PID 文件目录
        └── appium.pid   # Appium 进程 PID
```

## 配置说明

脚本内置配置（可根据需要修改脚本）：

```bash
APPIUM_PORT=4723        # Appium 端口
APPIUM_HOST="0.0.0.0" # 监听地址
LOG_FILE="logs/appium.log"  # 日志文件路径
PID_FILE="pids/appium.pid"  # PID 文件路径
```

## 系统要求

### 必需

- **Node.js** (v14+) 和 **npm**
- **macOS** 或 **Linux**

### Android 测试

- Android SDK
- adb 命令可用

### iOS 测试（仅 macOS）

- Xcode
- Xcode Command Line Tools
- 开发者证书（真机测试）

## 故障排查

### Appium 安装失败

**问题**: `npm install -g appium` 失败

**解决方案**:
```bash
# 检查 npm 版本
npm --version

# 更新 npm
npm install -g npm@latest

# 使用 sudo（不推荐，可能导致权限问题）
sudo npm install -g appium
```

### 启动失败

**问题**: 启动后进程立即退出

**解决方案**:
1. 查看日志：
   ```bash
   tail -f logs/appium.log
   ```

2. 检查端口占用：
   ```bash
   lsof -i:4723
   ```

3. 手动启动测试：
   ```bash
   appium --address 127.0.0.1 --port 4723
   ```

### 驱动安装失败

**问题**: UiAutomator2 或 XCUITest 驱动安装失败

**解决方案**:
```bash
# 手动安装驱动
appium driver install uiautomator2
appium driver install xcuitest

# 查看已安装驱动
appium driver list

# 更新驱动
appium driver update uiautomator2
```

### 无法连接到 Appium

**问题**: 测试执行时报 Connection refused

**解决方案**:
1. 确认 Appium 正在运行：
   ```bash
   ./runtime/appium.sh status
   ```

2. 测试连接：
   ```bash
   curl http://127.0.0.1:4723/status
   ```

3. 检查防火墙设置

## 与项目集成

### 数据库配置

确保设备记录的 `appium_server_url` 正确：

```sql
UPDATE devices SET appium_server_url = 'http://127.0.0.1:4723';
```

### 环境变量

`.env` 文件配置：
```bash
DEFAULT_APPIUM_URL=http://localhost:4723
```

### 与其他入口的边界

- Appium 可以独立安装、启动、停止和排障。
- Docker Compose 不包含 Appium，需要时在设备宿主机单独运行。
- `device_agent.py` 和 `celery.sh` 不由本脚本启动或停止。
- 每台设备宿主机还必须另开终端运行 `runtime/device_agent.py`。
- 两个进程启动后，必须在 Astra 前端 **设备中心 → Appium 服务器** 登记 Appium URL。系统会从该 URL 自动推导同主机 `5070` 的设备代理地址。
- 前端“测试连接”只检查 Appium，不检查设备代理；必须另外验证 `http://设备宿主机:5070/health`。

四种独立入口的适用场景见[独立运行入口说明](../runtime/README.zh-CN.md)。

## 相关链接

- [Appium 官方文档](https://appium.io/docs/en/latest/)
- [UiAutomator2 驱动文档](https://github.com/appium/appium-uiautomator2-driver)
- [XCUITest 驱动文档](https://github.com/appium/appium-xcuitest-driver)
