# Astra 用户手册

本手册覆盖 Astra 的主要使用流程：登录、设备和 Appium 节点管理、应用与模块、测试用例、套件、测试计划、执行记录、报告、系统设置和 Worker 监控。

> 本文截图全部来自本地演示数据，设备、应用、账号、地址和时间均为虚构值。演示应用为 `Demo Shop`，设备为 `Pixel 8 Demo` 和 `iPhone 15 Demo`。

## 1. 登录

打开 Astra 前端，使用 LDAP 账号登录；本地开发可使用 `TEST_USERS` 中配置的用户名。

![登录页](user-guide-assets/00-login.png)

登录后进入设备列表。顶部可以切换中英文、查看当前用户并退出登录。

## 2. 设备中心

### 2.1 设备列表

设备列表展示 Astra 已纳管的 Android / iOS 真机，以及平台、UDID、系统版本、Appium 节点、在线状态、占用状态和 iOS WDA 状态。

![设备列表](user-guide-assets/01-device-list.png)

常用操作：

- **手动同步**：从已配置的 Appium 节点重新发现设备。
- **手动添加**：在设备未自动发现时手工登记。
- **筛选**：按平台、状态、分组、标签或 Appium 服务器过滤。
- **批量操作**：勾选设备后设置分组或标签。

设备显示“在线”只代表 Astra 能连接该 Appium 节点。若设备列表为空，请同时检查设备代理 `5070` 端口、ADB 授权和 iOS WDA 状态。

### 2.2 设备分组

设备分组用于按项目、机房或使用场景组织设备。

![设备分组](user-guide-assets/02-device-groups.png)

分组只影响组织和筛选，不会改变设备连接方式。执行测试时可以选择整个分组。

### 2.3 设备标签

标签用于跨分组标记设备能力，例如“冒烟”“Android”“iOS”。

![设备标签](user-guide-assets/03-device-tags.png)

一个设备可以有多个标签。测试计划支持按标签选择设备。

### 2.4 Appium 服务器

每个 Appium 节点对应一台设备宿主机。Astra 只保存 Appium URL，并通过同一主机名自动访问 `5070` 端口的设备代理。

![Appium 服务器](user-guide-assets/04-appium-servers.png)

添加服务器时需要填写：

- **名称**：便于识别的宿主机名称。
- **URL**：Astra 后端和 Worker 都能访问的 Appium 地址，例如 `http://192.0.2.10:4723`。
- **Xcode Org ID / 签名身份 / Mac 密码**：iOS WDA 构建使用。不同 Mac 可以单独配置，全局环境变量只作为兜底。

“测试连接”只检查 Appium `/status`，不会检查设备代理。保存后还必须执行手动同步，确认设备代理和 ADB / Xcode 工具链正常。

## 3. 应用中心

### 3.1 应用管理

应用是测试用例、版本、套件和计划的归属对象。

![应用管理](user-guide-assets/05-app-list.png)

点击“版本管理”可以维护 Android APK 和 iOS IPA：

- 平台：Android 或 iOS。
- 版本名称 / 版本编码：用于区分发布版本。
- 包名 / Bundle ID：执行时用于启动应用。
- 安装包：上传后保存到 OSS，供远程 Appium 节点下载。

### 3.2 业务模块

业务模块用于组织测试用例，支持多级树结构。

![业务模块](user-guide-assets/06-module-list.png)

建议按产品实际页面或业务域划分，例如“登录”“商品 / 搜索”“商品详情”“订单”。模块编码可选，但建议保持稳定，便于导入和报表统计。

## 4. 测试用例

### 4.1 用例列表

用例列表展示标题、所属模块、优先级、步骤数、平台脚本覆盖、状态、创建人和更新时间。

![测试用例列表](user-guide-assets/07-test-case-list.png)

常用操作：

- **AI 执行**：调用多模态模型理解页面并执行自然语言步骤。
- **脚本执行**：使用已导入或已生成的 pytest + Appium 脚本回归，不调用 AI。
- **编辑 / 复制 / 删除**：维护用例本身。
- **导入 / 导出**：支持 Excel、录制 CSV 和 Echobench 产物。

脚本矩阵按 `平台 × 语言` 展示脚本覆盖情况。缺少脚本的维度显示 `-`；已有脚本的维度可以直接下载或执行。

### 4.2 新建与编辑用例

点击“新建用例”进入编辑器。

![新建测试用例](user-guide-assets/08-test-case-editor.png)

填写顺序建议：

1. 选择关联应用和所属模块。
2. 填写清晰的用例标题和描述。
3. 设置优先级和状态。
4. 添加前置条件和后置条件。
5. 添加测试步骤，每一步写清“做什么”和“期望结果”。

步骤描述应使用可执行、可观察的语言，例如“点击「登录」按钮”“输入用户名后点击下一步”。不要在一个步骤里合并多个动作。

前置条件可以引用其他用例，也可以写自然语言动作。后置条件无论用例成功或失败都会执行，适合清理数据、退出登录或恢复语言。

### 4.3 导入 Echobench 产物

Astra 支持 [Echoxiawan/echobench](https://github.com/Echoxiawan/echobench) 的两类导出文件：

| 文件 | Echobench 导出入口 | 用途 |
| --- | --- | --- |
| `*-测试用例.csv` | 「AI 用例」导出 | 创建并绑定目标用例 |
| `app-steps.py` | 「导出脚本 → Python (Appium)」 | 导入平台可执行脚本 |

CSV 列固定为 `用例标题,序号,操作步骤,断言`。PY 文件包含 `PLAN = json.loads("...")`，Astra 只提取该常量，不执行文件里的代码。

入口：**测试用例 → 导入脚本**。

- 只导入脚本：选择 `app-steps.py`，关联已有用例。
- CSV 和 PY 一起导入：先上传 `app-steps.py`，选择“随 CSV 新建用例并绑定”，再上传 CSV，补全应用、模块和前后置条件。
- 只有 CSV：在“测试用例 → 导入”中创建用例。

导入前会预览每一步的定位器和断言。坐标定位器、缺少元素定位或不支持的动作会明确提示；同一用例同一平台和语言重复导入会覆盖旧导入脚本。

## 5. 测试套件

测试套件用于把一组用例组织成可复用的执行集合。

![测试套件](user-guide-assets/09-test-suites.png)

创建套件时需要选择关联应用、套件类型和描述。进入“用例管理”可以添加或移除用例。

套件支持配置前置条件用例和跳过前置条件的模块。套件前置默认只执行一次，适合登录、初始化等公共步骤。

## 6. 测试计划

测试计划把应用版本、套件或直接用例、设备和执行策略组合起来。

![测试计划](user-guide-assets/10-test-plans.png)

计划中可以配置：

- 关联应用和默认 Android / iOS 版本。
- 测试套件或直接指定用例。
- 执行设备、设备分组或标签。
- 失败重试次数和超时时间。
- 定时执行（Cron）和飞书 Webhook。
- AI 执行或脚本执行。

执行计划时可以选择设备范围、平台、应用版本和目标语言。脚本执行要求选中的设备平台存在对应语言脚本，缺少脚本的组合会在提交前被拒绝。

## 7. 执行记录与报告

### 7.1 测试计划执行记录

计划执行记录展示每次计划执行的触发方式、执行方式、用例通过情况、设备数量、开始时间和操作入口。

![计划执行记录](user-guide-assets/11-plan-executions.png)

可以查看详情、打开报告、取消运行中的执行，或在失败后重试失败用例。重试会保留原始记录，不会改写历史结果。

### 7.2 单用例执行记录

单用例执行记录展示每个用例覆盖的设备、触发方式、状态和创建时间。

![单用例执行记录](user-guide-assets/12-executions.png)

执行详情可以查看每个步骤的 AI 指令、断言、截图、耗时和失败原因。脚本执行还会显示 pytest 退出码和 stdout / stderr。

### 7.3 测试报告

测试报告支持计划执行报告和单用例执行报告。

![测试报告](user-guide-assets/13-reports.png)

计划报告包含应用与版本、执行方式、开始和结束时间、通过 / 失败 / 跳过统计，以及按设备展开的用例步骤结果。报告可以手动补发飞书通知。

## 8. 系统设置

### 8.1 全局配置

全局配置目前用于管理飞书通知开关和 Webhook。

![全局配置](user-guide-assets/14-settings.png)

计划级 Webhook 优先于全局 Webhook。Webhook 属于敏感凭据，不要写入用例、截图、日志或公开 Issue。

### 8.2 Worker 监控

Worker 监控展示 Celery Worker、Redis 队列积压、执行设备状态和设备占用情况。

![Worker 监控](user-guide-assets/15-worker-monitor.png)

常见判断：

- **队列积压持续增长**：检查 Worker 是否在线、并发是否足够、Redis 是否正常。
- **设备在线但执行排队**：检查设备是否被其他执行占用，或计划选择的设备是否全部离线。
- **任务卡住**：查看活跃任务和运行时长，必要时终止任务并检查 Worker 日志。

### 8.3 操作日志

操作日志记录登录、创建、更新、删除和执行等操作。

![操作日志](user-guide-assets/16-operation-logs.png)

可以按用户名和资源类型筛选，并查看请求方法、路径、请求体和客户端 IP。请求体中的密码、Token 等敏感字段会脱敏。

## 9. 常见问题

**Appium 显示在线，但设备列表为空。**

确认设备代理已启动，并从 Astra 后端和 Worker 所在网络访问 `http://设备宿主机:5070/health` 与 `/devices`。Android 检查 ADB 授权，iOS 检查 WDA 状态。

**Docker 容器无法连接 MySQL、Redis 或 Appium。**

容器内的 `localhost` 指向容器自身。macOS / Windows 使用 `host.docker.internal`；Linux 使用 Docker 网络可达的宿主机地址。

**AI 执行成功但没有生成脚本。**

脚本生成依赖 OSS。确认 `OSS_ACCESS_KEY_ID`、`OSS_ACCESS_KEY_SECRET`、`OSS_REGION` 和 `OSS_BUCKET_NAME` 已配置。只有手动发起的非调试单用例成功执行才会生成脚本。

**iOS 首次构建 WDA 失败。**

检查 Xcode、开发者证书、设备信任和签名配置。签名配置在 Appium 服务器页面按宿主机维护，全局环境变量只作为兜底。

**Echobench CSV 和 PY 有什么区别？**

CSV 是 AI 用例导出，用于创建并绑定目标用例；PY 是 `app-steps.py` 脚本导出，用于导入平台可执行脚本。两者可以一起使用，也可以只导入其中一个。

## 10. 安全与数据

- Appium 和设备代理默认没有认证，只允许受信内网访问。
- 设备代理包含高权限 ADB、WDA 和 Keychain 操作，必须运行在受控设备宿主机。
- 生产环境必须更换 `JWT_SECRET_KEY`、数据库密码、Redis 密码和所有示例凭据，并禁用 `TEST_USERS`。
- 不要在用例、截图、日志或 Issue 中保存真实密码、Token、设备 UDID 和业务数据。

## 11. 重新生成截图

本手册截图由演示数据自动生成，不连接 Astra 后端：

```bash
cd frontend
npm run build

cd ..
python3 -m pip install playwright
python3 -m playwright install chromium
python3 scripts/capture_user_guide.py
```

脚本会拦截所有 `/api/**` 请求，并在截图前扫描页面可见文本。发现公司标识、私网地址、手机号、密钥或未翻译的 i18n key 时会直接失败，不生成图片。
