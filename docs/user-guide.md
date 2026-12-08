# Astra User Guide

<p align="center">
  English · <a href="./user-guide.zh-CN.md">简体中文</a> ·
  <a href="../README.md">Project README</a> ·
  <a href="https://astra.aistores.top">Live Demo</a>
</p>

This guide covers the main Astra workflows across **Android / iOS real devices (including App+H5 hybrid WebView)** and **WebUI (independent Playwright engine)**: sign-in, devices / Web browser slots and Appium nodes, apps / Web environments and modules, test cases, suites, plans, executions, reports, system settings, and worker monitoring.

> All screenshots use local demo data. Devices, apps, accounts, addresses, and timestamps are fictional. The demo app is `Demo Shop`; the devices are `Pixel 8 Demo` and `iPhone 15 Demo`.

## 1. Sign in

Open the Astra frontend and sign in with an LDAP account. For local development, use a username listed in `TEST_USERS`.

To preview the UI without deploying locally, visit the public demo site at https://astra.aistores.top (account `demo` / password `demo123`; UI preview only, AI models and devices are not configured).

![Sign-in page](user-guide-assets/00-login.png)

After sign-in, Astra opens the device list. The header provides the GitHub repository link, language switching, the current user, and logout.

## 2. Device Center

### 2.1 Device list (Real Devices & Web Browser Slots)

The device list manages both real **Android / iOS** devices (platform, UDID, OS version, Appium node, online status, busy status, iOS WDA status) and **Web** browser slots (browser type such as Chromium, Desktop or Mobile H5 viewport/touch preset, headless flag, and Playwright Server URL).

![Device list](user-guide-assets/01-device-list.png)

Common actions:

- **Manual Sync**: rediscover Android/iOS real devices from configured Appium nodes (Web browser slots are managed independently and are not marked offline by Appium sync).
- **Manual Add**: register an Android/iOS device manually, or create a **Web browser slot** (choose platform `Web`, configure browser type, viewport width/height, `is_mobile` / `has_touch` for Mobile H5 emulation, and optional custom `ws://` Playwright Server URL).
- **Filters**: filter by platform (`Android` / `iOS` / `Web`), status, group, tag, or Appium server.
- **Batch actions**: select devices or Web slots and set groups or tags.

An online Android/iOS device only means Astra can reach the Appium node. If the real-device list is empty, also check the device agent on port `5070`, ADB authorization, and iOS WDA status.

### 2.2 Device groups

Groups organize devices by project, lab, or usage.

![Device groups](user-guide-assets/02-device-groups.png)

Groups affect organization and filtering only. They do not change how devices connect. A plan can target an entire group.

### 2.3 Device tags

Tags mark capabilities across groups, such as `smoke`, `Android`, or `iOS`.

![Device tags](user-guide-assets/03-device-tags.png)

A device can have multiple tags. Plans can select devices by tag.

### 2.4 Appium servers

Each Appium node belongs to a mobile device host (required for Android/iOS and App+H5 hybrid devices; not needed for pure WebUI deployments). Astra stores only the Appium URL and derives the device agent at port `5070` on the same host.

![Appium servers](user-guide-assets/04-appium-servers.png)

Fields:

- **Name**: a recognizable host name.
- **URL**: an Appium URL reachable by both the Astra API and Worker, such as `http://192.0.2.10:4723`.
- **Xcode Org ID / signing identity / Mac password**: used for iOS WDA builds. Each Mac can have its own values; global environment variables are fallbacks.

**Test Connection** checks only Appium `/status`, not the device agent. After it succeeds, run **Manual Sync** to confirm that the agent and ADB/Xcode toolchain also work. For Android App+H5 hybrid WebView pages, set `ANDROID_CHROMEDRIVER_AUTODOWNLOAD=true` in `backend/.env` before starting `runtime/appium.sh` so Appium can automatically match the device WebView Chromedriver version.

## 3. App Center

### 3.1 App management

Apps own mobile versions, Web environments, cases, suites, and plans.

![App management](user-guide-assets/05-app-list.png)

Use **Version Management** to maintain **Android APK**, **iOS IPA**, and **Web environments**:

- **Platform**: `Android`, `iOS`, or `Web`.
- **Version name / code**: identifies the release or Web environment (for example `Staging`, `Prod`).
- **Android / iOS**: configure package name / bundle ID and upload the APK/IPA package (stored in OSS, or local `/uploads` when `LOCAL_STORAGE_FALLBACK=true`).
- **Web environment**: configure the target **Entry URL** (`base_url`, e.g. `https://example.com`), optional default viewport, and optional `storage_state` key to reuse authenticated browser sessions across runs.

### 3.2 Business modules

Modules organize cases in a tree.

![Business modules](user-guide-assets/06-module-list.png)

Use real product pages or domains, such as sign-in, catalog/search, product detail, and orders. Module codes are optional but should stay stable for imports and reports.

## 4. Test cases

### 4.1 Case list

The case list shows title, module, priority, step count, platform script coverage, status, creator, and update time.

![Test case list](user-guide-assets/07-test-case-list.png)

Common actions:

- **AI Run**: execute natural-language steps with a multimodal model (Appium for Android/iOS/Hybrid, independent Playwright engine for WebUI).
- **Script Run**: run an imported or generated standalone `pytest + Appium` (Android/iOS/Hybrid) or `pytest + Playwright` (WebUI) script without AI.
- **Edit / Copy / Delete**: maintain the case.
- **Import / Export**: Excel, recorded CSV, and Echobench artifacts.

The script matrix shows coverage by platform (`Android` / `iOS` / `Web`) and language. Missing variants show `-`; available variants can be downloaded or executed.

### 4.2 Create and edit a case

Select **New Case** to open the editor.

![New test case](user-guide-assets/08-test-case-editor.png)

Recommended order:

1. Choose the app and module.
2. Write a clear title and description.
3. Set priority and status.
4. Add preconditions and postconditions.
5. Add steps with a clear action and expected result.

Use executable, observable wording, such as “Tap the Login button” or “Enter the username and tap Next”. Do not merge multiple actions into one step.

- **App + H5 Hybrid cases**: write steps naturally as a user sees them. When an element is inside an embedded WebView, Astra lazily switches between `NATIVE_APP` and `WEBVIEW_*`, inspects Shadow DOM / same-origin iframes, and records the context switch in the generated Appium script.
- **WebUI cases**: steps run in the independent Playwright engine with DOM snapshot extraction (including Shadow DOM and same-origin iframes), automatic multi-tab tracking, and `pytest + Playwright` script generation.

Preconditions can reference another case or contain natural-language actions. Postconditions run after success or failure and are useful for cleanup, logout, or restoring the app language.

### 4.3 Import Echobench artifacts

Astra imports two artifact types exported by [Echoxiawan/echobench](https://github.com/Echoxiawan/echobench):

| File | Echobench export | Purpose |
| --- | --- | --- |
| `*-test-case.csv` | "AI Case" export | Create and bind the target case |
| `app-steps.py` | "Export Script → Python (Appium)" | Import an executable platform script |

The CSV columns are exactly `用例标题,序号,操作步骤,断言` (case title, step number, operation, assertion). The PY file contains `PLAN = json.loads("...")`; Astra only extracts that constant and never executes code from the file.

Open **Test Cases → Import Script**.

- Script only: select `app-steps.py` and link an existing case.
- CSV and PY together: upload `app-steps.py`, choose "Create case from CSV and bind", then upload the CSV and fill in the app, module, preconditions, and postconditions.
- CSV only: use **Test Cases → Import** to create cases.

The UI previews each step's locator and assertion. Coordinate locators, missing element locators, and unsupported actions are reported explicitly. Re-importing the same platform and language replaces the previous imported script.

## 5. Test suites

Suites group reusable cases into an execution collection.

![Test suites](user-guide-assets/09-test-suites.png)

Choose the app, suite type, and description. Use **Manage Cases** to add or remove cases.

Suites can define a precondition case and skip preconditions for selected modules. Suite preconditions normally run once per device, which suits login and initialization steps.

## 6. Test plans

A plan combines app versions, suites or direct cases, devices, and execution policy.

![Test plans](user-guide-assets/10-test-plans.png)

A plan can configure:

- App and default Android / iOS versions and Web environment.
- Suites or directly selected cases.
- Devices / Web browser slots, device groups, or tags.
- Retry count and timeout.
- Schedule (Cron) and Feishu webhook.
- AI execution or script execution.

When starting a plan, select target devices or Web slots, platform (`Android` / `iOS` / `Web`), app version or Web environment, and target language. Script execution requires a matching platform and language script for every selected target platform; missing combinations are rejected before submission.

## 7. Executions and reports

### 7.1 Plan executions

Plan execution records show trigger type, execution mode, passed cases, device count, start time, and actions.

![Plan executions](user-guide-assets/11-plan-executions.png)

You can view details, open the report, cancel a running execution, or retry failed cases. Retries preserve the original record instead of rewriting history.

### 7.2 Single-case executions

Single-case executions show covered devices, trigger type, status, and creation time.

![Single-case executions](user-guide-assets/12-executions.png)

Execution details show each step's AI instruction, assertion, screenshot, duration, and failure reason. Script execution also shows the pytest exit code and stdout/stderr.

### 7.3 Reports

Reports cover both plan executions and single-case executions.

![Reports](user-guide-assets/13-reports.png)

A plan report includes app and version, execution mode, start/end time, pass/fail/skip statistics, and per-device step results. You can resend the Feishu notification manually.

## 8. System settings

### 8.1 Global settings

Global settings currently manage the Feishu notification switch and webhook.

![Global settings](user-guide-assets/14-settings.png)

A plan-level webhook takes precedence over the global webhook. Webhooks are credentials; do not put them in cases, screenshots, logs, or public issues.

### 8.2 Worker monitor

Worker Monitor shows Celery workers, Redis queue depth, execution-device state, and device usage.

![Worker monitor](user-guide-assets/15-worker-monitor.png)

Common checks:

- **Queue keeps growing**: verify workers, concurrency, and Redis.
- **Online devices but queued work**: check device occupancy and whether all selected devices are offline.
- **Stuck task**: inspect the active task and runtime, terminate it if necessary, and review worker logs.

### 8.3 Operation logs

Operation logs record sign-in, create, update, delete, and execution actions.

![Operation logs](user-guide-assets/16-operation-logs.png)

Filter by username and resource type, then inspect the method, path, request body, and client IP. Sensitive request-body fields such as passwords and tokens are masked.

## 9. FAQ

**Appium is online but the device list is empty.**

Verify the device agent and access `http://device-host:5070/health` and `/devices` from the Astra API and Worker networks. For Android, check ADB authorization. For iOS, check WDA.

**Containers cannot reach MySQL, Redis, or Appium.**

`localhost` inside a container refers to the container itself. On macOS/Windows use `host.docker.internal`; on Linux use a host address reachable from the Docker network.

**AI execution succeeds but no script is generated.**

Script storage requires either Alibaba Cloud OSS (`OSS_ACCESS_KEY_ID`, `OSS_ACCESS_KEY_SECRET`, `OSS_REGION`, `OSS_BUCKET_NAME`) or `LOCAL_STORAGE_FALLBACK=true`. Only a manual, non-debug single-case success generates a script.

**Android App+H5 WebView switching fails with a Chromedriver version mismatch.**

Set `ANDROID_CHROMEDRIVER_AUTODOWNLOAD=true` in `backend/.env` and restart Appium via `./runtime/appium.sh restart` so Appium enables `--allow-insecure chromedriver_autodownload`. Ensure the Android app has `WebView.setWebContentsDebuggingEnabled(true)` enabled in debug/test builds.

**WebUI execution fails to connect to `playwright-server`.**

Confirm the `playwright-server` container is running and reachable at `PLAYWRIGHT_SERVER_URL` (default `ws://playwright-server:3000/`). Ensure the server Playwright version matches the Python `playwright` package version in `backend/requirements.txt` (`1.49.0`).

**The first iOS WDA build fails.**

Check Xcode, the developer certificate, device trust, and signing. Configure signing per Appium host; global environment variables are fallbacks only.

**What is the difference between the Echobench CSV and PY files?**

The CSV is the AI case export used to create and bind the target case. The PY file is `app-steps.py`, used to import the executable platform script. You can use both together or import only one.

## 10. Security and data

- Appium and the device agent have no built-in authentication. Keep them on a trusted network.
- The device agent exposes privileged ADB, WDA, and Keychain operations. Run it only on controlled device hosts.
- Replace `JWT_SECRET_KEY`, database passwords, Redis passwords, and all sample credentials in production, and disable `TEST_USERS`.
- Never store real passwords, tokens, device UDIDs, or business data in cases, screenshots, logs, or issues.

## 11. Regenerating screenshots

The screenshots in this guide are generated from demo data and do not connect to an Astra backend:

```bash
cd frontend
npm run build

cd ..
python3 -m pip install playwright
python3 -m playwright install chromium
python3 scripts/capture_user_guide.py
```

The script intercepts every `/api/**` request and scans visible page text before taking a screenshot. It fails instead of writing an image when it finds a company marker, private address, phone number, secret pattern, or untranslated i18n key.
