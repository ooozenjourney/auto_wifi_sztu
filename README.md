# AutoWifi（断网自动认证）

作者：Journey Zen

目标：当宿舍电脑因校园网认证掉线导致无法远程时，自动打开 `http://172.19.0.5/` 完成认证恢复联网。

默认方案：脚本会尝试用 Chrome 自动填充（如果可用），也支持**自动输入账号密码**（更稳，推荐用于无人值守）。

启用自动输入（二选一，优先环境变量，避免落盘）：
- 环境变量：`AUTOWIFI_USERNAME` / `AUTOWIFI_PASSWORD`（推荐）
- 配置文件：`config.json` 里的 `username` / `password`（明文，不推荐）

## 依赖
- Windows 10/11
- Python 3.12+（已安装 `pip`）
- Chrome 已安装

## 安装
在本目录执行：

1)（可选但推荐）创建虚拟环境
```powershell
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
```

2) 安装 Playwright 的浏览器支持（使用本机 Chrome）
```powershell
python -m playwright install chrome
```

3) 创建配置文件
```powershell
Copy-Item config.example.json config.json
```
一般不需要改；如果你的登录页元素特殊，可在 `selectors` 里填 CSS 选择器覆盖。

启用脚本自动输入账号密码（二选一）：
- 环境变量（推荐）：
```powershell
setx AUTOWIFI_USERNAME "你的学号"
setx AUTOWIFI_PASSWORD "你的密码"
```
- 配置文件（明文）：编辑 `config.json` 里的 `username`/`password`

## 一次性初始化（可选：让 Chrome 记住密码）
如果你使用环境变量/配置文件提供了 `username/password`，可以**不做**这一步。

运行：
```powershell
python autowifi.py --init-profile
```
脚本会打开 Chrome 到认证页，请你**手动登录一次**，并确保勾选“记住密码/自动登录”（若有），然后**关闭 Chrome 窗口**。

完成后会在 `chrome-profile/.ready` 写入标记。

## 运行
前台运行（会持续检测）：
```powershell
python autowifi.py
```

## 图形界面（中文参数名）
运行：
```powershell
python app_main.py --gui
```

界面里可以填写“认证网址/账号/密码/触发条件/间隔”等参数，并保存到本地 `config.json`。
注意：除非你点“保存参数”，其它按钮（快速测试/启动后台监控/初始化Profile）不会主动写入 `config.json`。

新增功能：
- 可最小化到托盘（菜单栏），从托盘菜单可“显示窗口/快速测试/启动监控/停止监控/退出”
- 支持认证页服务商选择（中国电信/中国联通/校园网）
- 支持“最大连接次数”，超过后自动停止后台监控
提示：如果程序已在托盘运行，再次双击 EXE 会唤起已有窗口，不会开多个进程。

密码本地保存方式：
- 勾选“加密保存密码(推荐，Windows DPAPI)”：保存到 `password_dpapi`（仅当前 Windows 用户可解密）
- 不勾选：保存到 `password`（明文，不推荐）

只执行一次检测（必要时尝试登录一次）：
```powershell
python autowifi.py --once
```

无需等待断网的快速测试（直接打开认证页并尝试登录一次）：
```powershell
python smoke_test.py
```

日志默认写到 `logs/autowifi.log`；失败截图在 `artifacts/`。

## 触发条件相关配置
默认触发逻辑是：**只要外网不可用，就尝试打开认证页并登录**（更符合“断网就要认证”的场景）。

你可以通过下面两个选项修改触发条件：
- `trigger_mode`：
  - `"internet_down"`（默认）：外网不可用就尝试登录
  - `"portal_only"`：只有检测到被门户劫持时才尝试登录（更保守）
- `portal_reachable_required`（默认 true）：只有当 `portal_url` 本身能访问时才会打开浏览器；如果你希望“外网不通就总是弹出认证页”，可改为 false（更激进）。

## 开机自启（计划任务）
因为你希望“显示 Chrome 窗口”，计划任务使用“用户登录后运行”最稳。

安装：
```powershell
.\install_task.ps1
```

卸载：
```powershell
.\uninstall_task.ps1
```

## 打包成 EXE（可选）
在本目录运行：
```powershell
.\build_exe.ps1
```

输出在：`dist\AutoWifi.exe`

提示：`install_task.ps1` 会优先使用 `dist\AutoWifi.exe --run`（如果存在）；否则使用 Python 方式运行。

说明：
- EXE 仍然需要电脑已安装 Chrome（脚本使用系统 Chrome）。
- 运行时会在 EXE 同目录读取/创建 `config.json`，并在同目录创建 `logs/`、`artifacts/`、`chrome-profile/`。

## 常见问题
1) **脚本没自动填充账号密码**
- 确认你是在 `--init-profile` 打开的那个 Chrome 里登录并保存了密码（它用的是独立 `chrome-profile/`）。
- 有些门户需要点击输入框/页面后才触发自动填充：脚本已做了聚焦等待，但如果仍不行，请提供登录页截图，我可以加更针对性的触发策略或补充选择器。

2) **点击不到“登录/认证”按钮**
- 在 `config.json` 的 `selectors.submit_selector` 填入按钮的 CSS 选择器（例如 `button#login`）。
