# AutoWifi 开发指南（开源版）

作者：Journey Zen

本项目用于在 Windows 宿舍电脑无人值守时，自动检测外网不可用并打开校园网认证页完成登录认证（支持 GUI 配置、托盘、服务商选择、最大连接次数、打包 EXE）。

## 1. 目录结构与模块说明
- `app_main.py`：统一入口（GUI/后台监控/快速测试/初始化 Profile）
- `gui_app.py`：Tkinter GUI（中文参数名、本地保存、托盘、启动/停止监控）
- `autowifi.py`：核心逻辑（连通性检测、打开认证页、选择服务商、自动输入账号密码、重试/退避/日志）
- `dpapi_secrets.py`：Windows DPAPI 加密/解密（用于本地安全保存密码）
- `smoke_test.py`：快速测试（立即尝试登录一次）
- `config.example.json`：配置模板（不要提交真实 `config.json`）
- `requirements.txt`：运行依赖
- `AutoWifi.spec`：PyInstaller 单文件打包配置
- `install_task.ps1` / `uninstall_task.ps1`：计划任务安装/卸载

## 2. 开发环境要求
- Windows 10/11
- Python 3.12+（推荐用 venv）
- Chrome 已安装

## 3. 本地运行（开发模式）
1) 创建虚拟环境并安装依赖
```powershell
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
```

2) 安装 Playwright 对 Chrome 的支持
```powershell
.\.venv\Scripts\python -m playwright install chrome
```

3) 创建本地配置（不要提交到仓库）
```powershell
Copy-Item config.example.json config.json
```

4) 启动 GUI
```powershell
.\.venv\Scripts\python app_main.py --gui
```

## 4. 配置字段（开发者需要知道的触发/行为）
配置文件为 `config.json`（运行时与 EXE 同目录）。关键字段：

- `认证网址` → `portal_url`
- `学号/账号` → `username`
- `密码` → `password` 或 `password_dpapi`
- `服务商` → `isp_provider`（中国电信/中国联通/校园网；若页面无“校园网”会自动回退中国联通）
- `触发条件` → `trigger_mode`
  - `internet_down`：外网不可用就尝试认证（默认）
  - `portal_only`：只有检测到门户劫持才认证（更保守）
- `认证页可达才弹窗` → `portal_reachable_required`
  - `false`：外网不通就直接尝试打开认证页（更符合“断网就要认证”）
- `打开网页重试次数` → `goto_retries`
- `最大连接次数(0=无限)` → `max_login_attempts`（到达后会自动停止后台监控）

可选“选择器覆盖”（当登录页结构变化时用于稳定定位）：
- `selectors.username_selector`
- `selectors.password_selector`
- `selectors.submit_selector`
- `selectors.provider_selector`（服务商下拉）

## 5. 托盘与单实例机制
- GUI 支持“最小化到托盘”，托盘菜单可快速操作。
- 为避免重复启动多个实例，GUI 会在本地 `127.0.0.1:18790` 启动一个轻量 IPC 服务；再次启动 EXE 会向该端口发送 `show` 并直接退出。

如果你要改端口：修改 `app_main.py` 和 `gui_app.py` 中的端口常量（`18790`）。

## 6. 打包单文件 EXE
推荐用 venv 中的 Python 来打包：
```powershell
.\.venv\Scripts\python -m pip install pyinstaller
.\.venv\Scripts\python -m PyInstaller --noconfirm --clean AutoWifi.spec
```

产物：`dist\AutoWifi.exe`

## 7. 计划任务（开机/登录后自启）
```powershell
.\install_task.ps1
```
卸载：
```powershell
.\uninstall_task.ps1
```

说明：安装脚本会优先使用 `dist\AutoWifi.exe --run`（如果存在），否则使用 Python 方式运行。

## 8. 安全注意事项（必须）
- 不要把 `config.json` 提交到公开仓库（里面可能包含账号密码）。
- 推荐勾选“加密保存密码(Windows DPAPI)”，只在当前 Windows 用户下可解密。
- 排障时请优先分享 `logs/autowifi.log` 和 `artifacts/` 的截图，不要分享真实账号密码。

## 9. 贡献与二次开发建议
- 认证页经常变化：优先通过 `selectors.*` 做可配置适配，而不是写死 DOM。
- 任何新增的“自动点击/输入”动作，都应做到：
  - 失败可截图（`artifacts/`）
  - 有重试（`goto_retries`）
  - 有冷却/退避（避免频繁弹窗）

