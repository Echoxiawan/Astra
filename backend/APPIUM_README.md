# Appium Manager Guide

<p align="center">
  English · <a href="./APPIUM_README.zh-CN.md">简体中文</a> ·
  <a href="../README.md">Project README</a>
</p>

`runtime/appium.sh` independently installs, starts, stops, inspects, and diagnoses Appium. It does not start Astra API, Celery, or the device agent.

## Features

- Detects and installs Appium when needed.
- Installs UiAutomator2 and, on macOS, XCUITest.
- Runs in the background and records Appium, process, and supervisor logs.
- Reports installation, processes, port, API, and installed drivers.
- Cleans Appium, WDA, and `iproxy` residual processes on stop.

## Quick start and commands

```bash
cd /path/to/Astra
./runtime/appium.sh install
./runtime/appium.sh start
./runtime/appium.sh status
./runtime/appium.sh logs
./runtime/appium.sh diagnose
./runtime/appium.sh restart
./runtime/appium.sh stop
```

Appium listens on `0.0.0.0:4723`. Logs are under `backend/logs/`, PIDs under `backend/pids/`, and settings such as `ANDROID_HOME` come from `backend/.env`.

### Android App+H5 Hybrid WebView

To support automatic Chromedriver matching when switching into Android `WEBVIEW_*` contexts, set the following in `backend/.env` before starting Appium:

```dotenv
ANDROID_CHROMEDRIVER_AUTODOWNLOAD=true
```

When enabled, `runtime/appium.sh` launches Appium with `--allow-insecure chromedriver_autodownload`. Keep Appium strictly on a trusted network when enabling `--allow-insecure` flags.

## Requirements

- Node.js and npm on macOS or Linux.
- Android: Android SDK, `adb`, USB debugging, and authorized devices.
- iOS: macOS, Xcode command-line tools, a development certificate, trusted devices, and XCUITest.

## Troubleshooting

### Installation or driver failure

```bash
npm --version
npm install -g appium
appium driver install uiautomator2
appium driver install xcuitest  # macOS/iOS only
appium driver list
```

Avoid `sudo npm install -g` unless your Node installation explicitly requires it; mixed ownership commonly breaks later driver operations.

### Startup failure

```bash
./runtime/appium.sh diagnose
tail -f logs/appium.log
lsof -i:4723
appium --address 127.0.0.1 --port 4723
```

### Astra cannot connect

```bash
./runtime/appium.sh status
curl http://127.0.0.1:4723/status
```

Also test `http://device-host:4723/status` from the Astra API/Worker network and check firewall rules.

## Astra integration

Every device host must separately run `runtime/device_agent.py` on port 5070. Register only the Appium URL under **Device Center → Appium Servers**; Astra derives the agent address from the same hostname.

```text
Appium: http://192.0.2.10:4723
Agent:  http://192.0.2.10:5070
```

**Test Connection** checks only Appium. Verify the agent separately and manually synchronize devices:

```bash
curl http://192.0.2.10:5070/health
curl http://192.0.2.10:5070/devices
```

Compose does not start Appium or the agent, and neither starts the other. See [Independent Runtime Entries](../runtime/README.md).

## Security

This Appium setup has no authentication. Restrict port 4723 to trusted networks and never expose it directly to the public internet.

## References

- [Appium documentation](https://appium.io/docs/en/latest/)
- [UiAutomator2 driver](https://github.com/appium/appium-uiautomator2-driver)
- [XCUITest driver](https://github.com/appium/appium-xcuitest-driver)
