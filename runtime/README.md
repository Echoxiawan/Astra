# Independent Runtime Entries

<p align="center">
  English · <a href="./README.zh-CN.md">简体中文</a> ·
  <a href="../README.md">Project README</a>
</p>

This directory groups four independent runtime entries; it does not make them one service. `appium.sh` and `device_agent.py` are required on every real-device host (not needed for WebUI-only deployments, which use the independent `playwright-server` service in `docker-compose.yml`). `celery.sh` and `kill_celery.sh` are only for the Astra backend host in non-Docker deployments. They do not start or stop one another and do not require system-service registration.

| Entry | Run location | Docker deployment | Non-Docker deployment | Port |
| --- | --- | --- | --- | --- |
| `appium.sh` | Host physically connected to devices | Start manually | Start manually | 4723 |
| `device_agent.py` | Same host as Appium | Start manually | Start manually | 5070 |
| `celery.sh` | Astra backend host | Do not run; Compose manages it | Local or standalone use | None |
| `kill_celery.sh` | Astra backend host | Do not run | Forced Celery shutdown only | None |

## Appium manager

`appium.sh` installs, starts, stops, and diagnoses Appium 2, its UiAutomator2/XCUITest drivers, WDA, and related residual processes. It does not start Astra, Celery, or the device agent.

```bash
./runtime/appium.sh install
./runtime/appium.sh start
./runtime/appium.sh status
./runtime/appium.sh logs
./runtime/appium.sh diagnose
./runtime/appium.sh stop
```

It reads `backend/.env`, writes logs to `backend/logs/`, and PIDs to `backend/pids/`. The default listener is `0.0.0.0:4723`; expose it only on a trusted network. For Android App+H5 hybrid WebView testing, set `ANDROID_CHROMEDRIVER_AUTODOWNLOAD=true` in `backend/.env` so `appium.sh` passes `--allow-insecure chromedriver_autodownload`. See the [Appium guide](../backend/APPIUM_README.md).

## Device agent

`device_agent.py` is an independent FastAPI service on the device host. Astra uses it to discover devices; run supported ADB and iOS operations; inspect, build, and install WDA; clean residual port processes; and unlock the macOS Keychain for code signing.

Every device host must run it in a separate terminal from Appium:

```bash
source .venv/bin/activate
python runtime/device_agent.py
```

The device host needs Python and the dependencies used by `runtime/device_agent.py`; `backend/requirements.txt` can be reused. If only `runtime/` is copied, install FastAPI, Uvicorn, and Requests separately. Verify it with:

```bash
curl http://127.0.0.1:5070/health
curl http://127.0.0.1:5070/devices
```

Astra derives the agent address from the Appium URL configured in the UI. For `http://192.0.2.10:4723`, it calls `http://192.0.2.10:5070`; there is no separate agent URL field. The agent must run on the same host as Appium. It exposes privileged operations without a separate authentication layer, so allow access only from Astra API and Worker hosts over a trusted network.

Appium **Test Connection** checks only `/status`. It may succeed while the agent is down, in which case discovery, synchronization, ADB fallbacks, WDA management, and Keychain operations fail. Always verify both ports.

## Register a device host

After both processes are running, open **Device Center → Appium Servers → Add Server**:

1. Enter a recognizable name.
2. Enter an Appium URL reachable by Astra API and Worker, such as `http://192.0.2.10:4723`; do not use the remote host's `localhost`.
3. Save and click **Test Connection**.
4. Open **Device Center → Devices**, run **Manual Sync**, and confirm that real devices appear.

```text
UI setting:   http://192.0.2.10:4723
Appium probe: http://192.0.2.10:4723/status
Agent probe:  http://192.0.2.10:5070/devices
```

```bash
curl http://192.0.2.10:4723/status
curl http://192.0.2.10:5070/health
curl http://192.0.2.10:5070/devices
```

## Celery manager

`celery.sh` independently manages Worker and Beat only in non-Docker environments. Compose already defines both services; never run the script alongside Compose, or tasks and schedules may execute more than once.

```bash
./runtime/celery.sh start all
./runtime/celery.sh status
./runtime/celery.sh logs worker
./runtime/celery.sh logs beat
./runtime/celery.sh stop all
```

It uses the root `.venv`, reads `backend/.env`, and stores runtime files in `backend/logs/` and `backend/pids/`. See the [Celery guide](../backend/CELERY_README.md).

## Forced Celery shutdown

`kill_celery.sh` targets actual Celery Worker/Beat processes and clears PID files under `backend/pids/`:

```bash
./runtime/kill_celery.sh
```

Use it only when Celery does not respond and `celery.sh stop` cannot finish. For Docker deployments, operate the Compose services instead.

## Deployment combinations

### Astra in Docker, devices on another host

- Compose manages Astra API, frontend, Worker, Beat, and `playwright-server` (for WebUI).
- Manually run Appium and the device agent on every Android/iOS real-device host.
- Register each Appium URL in Astra.
- Do not run `celery.sh`.

### WebUI-only deployment in Docker

- Compose manages Astra API, frontend, Worker, Beat, and `playwright-server` (`ws://playwright-server:3000/`).
- No Appium host or `device_agent.py` is required.
- Create Web browser slots directly under **Device Center → Devices → Manual Add**.

### Local development

- Run API and frontend locally.
- Use `celery.sh` for Worker and Beat.
- Run Appium and the device agent independently, then register the Appium URL.

### Device-only node

- Run Appium and the device agent.
- Register its Appium URL in an Astra deployment.
- Do not run Astra API, frontend, or `celery.sh` on the node.
