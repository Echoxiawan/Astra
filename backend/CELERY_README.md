# Celery Manager Guide

<p align="center">
  English · <a href="./CELERY_README.zh-CN.md">简体中文</a> ·
  <a href="../README.md">Project README</a>
</p>

`runtime/celery.sh` manages Celery Worker and Beat for non-Docker development or standalone process deployments. It does not start Appium, the device agent, or Astra API. Docker deployments use the services already defined in Compose.

## Quick start and commands

```bash
cd /path/to/Astra
./runtime/celery.sh start worker
./runtime/celery.sh start beat
./runtime/celery.sh start all
./runtime/celery.sh stop worker
./runtime/celery.sh stop beat
./runtime/celery.sh stop all
./runtime/celery.sh restart worker
./runtime/celery.sh restart all
./runtime/celery.sh status
./runtime/celery.sh logs worker
./runtime/celery.sh logs beat
```

Worker executes test and download jobs. Beat publishes scheduled plans and cleanup tasks. Starting only Astra API leaves asynchronous work unprocessed.

## Configuration

Required in `backend/.env`:

```dotenv
CELERY_BROKER_URL=redis://localhost:6379/3
CELERY_RESULT_BACKEND=redis://localhost:6379/4
```

When environments share one broker, isolate their queues:

```dotenv
CELERY_QUEUE_NAMESPACE=local-yourname
```

The script computes queue names from application settings. Its current concurrency is 16, maximum tasks per child is 100, and log level is `info`; these are script settings rather than `.env` variables. Docker uses separate Compose settings.

## Runtime files

```text
Astra/
├── runtime/
│   ├── celery.sh
│   └── kill_celery.sh
└── backend/
    ├── logs/
    │   ├── worker.log
    │   └── beat.log
    └── pids/
        ├── worker.pid
        └── beat.pid
```

Paths resolve correctly regardless of the caller's working directory.

## Deployment boundary

- Use this script only for non-Docker environments.
- Never run it alongside Compose Celery services; duplicate Workers can consume tasks twice and duplicate Beat instances can publish schedules twice.
- It does not start Astra API, Appium, or the device agent.
- It does not require systemd or Supervisor registration.

See [Independent Runtime Entries](../runtime/README.md).

## Troubleshooting

```bash
redis-cli ping
tail -f logs/worker.log
tail -f logs/beat.log
./runtime/celery.sh status
```

If jobs remain pending, verify the broker URL, credentials, queue namespace, Worker queues, device availability, and Appium/device-agent connectivity. API and Worker must use the same broker and namespace. Keep only one Beat instance per environment.
