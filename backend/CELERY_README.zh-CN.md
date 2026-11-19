# Celery 管理脚本使用说明

<p align="center">
  <a href="./CELERY_README.md">English</a> · 简体中文 ·
  <a href="../README.zh-CN.md">项目 README</a>
</p>

## 功能特性

✅ 通过后端配置读取 Redis、队列命名空间等运行参数  
✅ 支持启动、停止、重启、查看状态  
✅ 支持同时管理 Worker 和 Beat  
✅ 后台运行，支持日志查看  
✅ 仅用于非 Docker 的本地开发或独立进程部署  
✅ 不启动 Appium、设备代理或 Astra API  

## 快速开始

```bash
cd /path/to/Astra

# 启动所有组件（Worker + Beat）
./runtime/celery.sh start all

# 查看状态
./runtime/celery.sh status

# 查看Worker日志
./runtime/celery.sh logs worker
```

## 命令详解

### 启动服务

```bash
# 启动 Worker
./runtime/celery.sh start worker

# 启动 Beat（定时任务）
./runtime/celery.sh start beat

# 启动所有
./runtime/celery.sh start all
```

### 停止服务

```bash
# 停止 Worker
./runtime/celery.sh stop worker

# 停止 Beat
./runtime/celery.sh stop beat

# 停止所有
./runtime/celery.sh stop all
```

### 重启服务

```bash
# 重启 Worker
./runtime/celery.sh restart worker

# 重启所有
./runtime/celery.sh restart all
```

### 查看状态

```bash
./runtime/celery.sh status
```

输出示例：
```
===================================
Celery 状态
===================================
✓ Worker: 运行中 (PID: 12345)
✓ Beat: 运行中 (PID: 12346)
===================================
✓ Redis: 正常
```

### 查看日志

```bash
# Worker 日志（实时tail）
./runtime/celery.sh logs worker

# Beat 日志
./runtime/celery.sh logs beat
```

## 配置说明

### 必需配置（.env）

```bash
CELERY_BROKER_URL=redis://localhost:6379/1
CELERY_RESULT_BACKEND=redis://localhost:6379/2
```

### 队列隔离配置（.env）

```bash
# 多环境共用 Redis Broker 时必须分别设置不同值
CELERY_QUEUE_NAMESPACE=local-yourname
```

当前脚本的 Worker 并发数为 16、单个子进程最大任务数为 100、日志级别为 `info`，对应 `runtime/celery.sh` 中的 `WORKER_CONCURRENCY`、`MAX_TASKS_PER_CHILD` 和启动参数；它们不是 `.env` 配置项。Docker 场景使用 `docker-compose.yml` 中的独立 Celery 配置。

## 文件结构

脚本运行后会创建以下目录：

```
Astra/
├── runtime/
│   ├── celery.sh       # 非 Docker Celery 独立管理入口
│   └── kill_celery.sh  # 强制停止 Celery
└── backend/
    ├── logs/            # 日志目录
    │   ├── worker.log   # Worker 日志
    │   └── beat.log     # Beat 日志
    └── pids/            # PID 文件目录
        ├── worker.pid   # Worker PID
        └── beat.pid     # Beat PID
```

## 使用边界

- Docker 部署不运行此脚本，`docker-compose.yml` 已经独立定义 Worker 和 Beat。
- 非 Docker 的本地开发或独立进程部署才使用此脚本。
- 本脚本只管理 Celery Worker 与 Beat，不启动 Appium、设备代理或 Astra API。
- 本脚本不要求注册为 systemd、Supervisor 等系统服务。
- 避免同时运行 Compose Celery 和本脚本，否则可能重复消费任务或重复投递定时任务。

四种独立入口的适用场景见[独立运行入口说明](../runtime/README.zh-CN.md)。

## 故障排查

### Worker 无法启动

1. **检查 Redis**:
   ```bash
   redis-cli ping
   ```

2. **查看日志**:
   ```bash
   tail -f logs/worker.log
   ```

3. **检查端口占用**:
   ```bash
   lsof -i:6379
   ```

### 任务不执行

1. **查看 Worker 状态**:
   ```bash
   ./runtime/celery.sh status
   ```

2. **查看任务队列**（Redis）:
   ```bash
   redis-cli
   > LLEN celery
   ```

3. **检查任务注册**:
   查看 Worker 日志中的 `[tasks]` 部分

## 最佳实践

1. **本地开发**：使用脚本启动，方便调试
2. **Docker 环境**：使用 Compose 中已有的 Worker 和 Beat，不运行本脚本
3. **定期清理**：定时清理旧日志文件
4. **监控**：配置日志监控告警

## 相关命令

```bash
# 清理PID文件（如果进程异常退出）
rm -f pids/*.pid

# 清理日志
rm -f logs/*.log

# 查看Redis任务队列
redis-cli LLEN celery
```
