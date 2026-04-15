from __future__ import annotations

import json
import threading
import sys
import socketserver
from dataclasses import dataclass
from pathlib import Path
from tkinter import BooleanVar, StringVar, Tk, ttk, messagebox

import autowifi


@dataclass
class Field:
    key: str
    label_cn: str
    kind: str  # "str" | "int" | "float" | "bool" | "choice"
    default: object
    choices: list[tuple[str, str]] | None = None  # [(value, label_cn)]
    is_password: bool = False


FIELDS: list[Field] = [
    Field("portal_url", "认证网址", "str", "http://172.19.0.5/"),
    Field("username", "学号/账号", "str", ""),
    Field("password", "密码", "str", "", is_password=True),
    Field(
        "isp_provider",
        "服务商",
        "choice",
        "中国联通",
        choices=[("中国电信", "中国电信"), ("中国联通", "中国联通"), ("校园网", "校园网")],
    ),
    Field(
        "trigger_mode",
        "触发条件",
        "choice",
        "internet_down",
        choices=[("internet_down", "外网不可用就认证"), ("portal_only", "仅检测到门户劫持才认证")],
    ),
    Field("portal_reachable_required", "认证页可达才弹窗", "bool", True),
    Field("check_interval_seconds", "检测间隔(秒)", "int", 20),
    Field("login_cooldown_seconds", "登录冷却(秒)", "int", 60),
    Field("max_login_attempts", "最大连接次数(0=无限)", "int", 0),
    Field("internet_timeout_seconds", "外网探测超时(秒)", "float", 4),
    Field("navigation_timeout_ms", "页面超时(毫秒)", "int", 15000),
    Field("goto_retries", "打开网页重试次数", "int", 3),
    Field("autofill_wait_seconds", "自动填充等待(秒)", "float", 8),
    Field("max_backoff_seconds", "最大退避(秒)", "int", 300),
    Field("show_browser", "显示浏览器窗口", "bool", True),
]


SELECTOR_FIELDS: list[Field] = [
    Field("selectors.username_selector", "账号输入框选择器", "str", ""),
    Field("selectors.password_selector", "密码输入框选择器", "str", ""),
    Field("selectors.submit_selector", "登录按钮选择器", "str", ""),
    Field("selectors.agree_checkbox_selector", "同意勾选框选择器", "str", ""),
]


class App:
    def __init__(self) -> None:
        self.root = Tk()
        self.root.title("AutoWifi 配置与启动")

        self.base_dir = autowifi.get_app_dir()
        self.config_path = self.base_dir / "config.json"

        self._worker_thread: threading.Thread | None = None
        self._worker_stop: threading.Event | None = None

        self.encrypt_pw = BooleanVar(value=True)
        self.show_pw = BooleanVar(value=False)
        self.minimize_to_tray = BooleanVar(value=True)

        self.vars: dict[str, StringVar] = {}
        self.bool_vars: dict[str, BooleanVar] = {}
        self.choice_vars: dict[str, StringVar] = {}
        self._choice_combos: dict[str, tuple[ttk.Combobox, list[tuple[str, str]]]] = {}
        self._password_entries: list[ttk.Entry] = []

        self._tray_icon = None
        self._tray_thread: threading.Thread | None = None
        self._ipc_server: socketserver.TCPServer | None = None
        self._ipc_thread: threading.Thread | None = None

        self._build_ui()
        self._load_config_into_ui()
        self._start_ipc_server()

        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.bind("<Unmap>", self._on_unmap)

    def _build_ui(self) -> None:
        pad = {"padx": 8, "pady": 6}

        frm = ttk.Frame(self.root)
        frm.grid(row=0, column=0, sticky="nsew")
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(0, weight=1)

        nb = ttk.Notebook(frm)
        nb.grid(row=0, column=0, sticky="nsew", **pad)
        frm.rowconfigure(0, weight=1)
        frm.columnconfigure(0, weight=1)

        tab_basic = ttk.Frame(nb)
        tab_adv = ttk.Frame(nb)
        nb.add(tab_basic, text="基础参数")
        nb.add(tab_adv, text="高级/选择器")

        # Basic fields
        r = 0
        for f in FIELDS:
            if f.kind == "bool":
                var = BooleanVar(value=bool(f.default))
                self.bool_vars[f.key] = var
                cb = ttk.Checkbutton(tab_basic, text=f.label_cn, variable=var)
                cb.grid(row=r, column=0, columnspan=2, sticky="w", **pad)
            elif f.kind == "choice":
                var = StringVar(value=str(f.default))
                self.choice_vars[f.key] = var
                ttk.Label(tab_basic, text=f.label_cn).grid(row=r, column=0, sticky="e", **pad)
                values = [lbl for _, lbl in (f.choices or [])]
                combo = ttk.Combobox(tab_basic, values=values, state="readonly")
                combo.grid(row=r, column=1, sticky="ew", **pad)
                tab_basic.columnconfigure(1, weight=1)
                self._choice_combos[f.key] = (combo, list(f.choices or []))

                def _on_select(event, key=f.key, choices=f.choices, c=combo) -> None:
                    label = c.get()
                    for val, lbl in (choices or []):
                        if lbl == label:
                            self.choice_vars[key].set(val)
                            return

                def _sync_combo() -> None:
                    cur = self.choice_vars[f.key].get()
                    for val, lbl in (f.choices or []):
                        if val == cur:
                            combo.set(lbl)
                            return

                combo.bind("<<ComboboxSelected>>", _on_select)
                _sync_combo()
            else:
                var = StringVar(value=str(f.default))
                self.vars[f.key] = var
                ttk.Label(tab_basic, text=f.label_cn).grid(row=r, column=0, sticky="e", **pad)
                ent = ttk.Entry(tab_basic, textvariable=var, width=40)
                if f.is_password:
                    ent.configure(show="*")
                    self._password_entries.append(ent)
                ent.grid(row=r, column=1, sticky="ew", **pad)
                tab_basic.columnconfigure(1, weight=1)
            r += 1

        # Password options
        pw_row = r
        ttk.Separator(tab_basic).grid(row=pw_row, column=0, columnspan=2, sticky="ew", **pad)
        pw_row += 1
        ttk.Checkbutton(tab_basic, text="加密保存密码(推荐，Windows DPAPI)", variable=self.encrypt_pw).grid(
            row=pw_row, column=0, columnspan=2, sticky="w", **pad
        )
        pw_row += 1
        ttk.Checkbutton(tab_basic, text="显示密码", variable=self.show_pw, command=self._toggle_show_password).grid(
            row=pw_row, column=0, columnspan=2, sticky="w", **pad
        )
        pw_row += 1
        ttk.Checkbutton(tab_basic, text="最小化到托盘(菜单栏)", variable=self.minimize_to_tray).grid(
            row=pw_row, column=0, columnspan=2, sticky="w", **pad
        )

        # Advanced selectors
        r2 = 0
        for f in SELECTOR_FIELDS:
            var = StringVar(value=str(f.default))
            self.vars[f.key] = var
            ttk.Label(tab_adv, text=f.label_cn).grid(row=r2, column=0, sticky="e", **pad)
            ent = ttk.Entry(tab_adv, textvariable=var, width=60)
            ent.grid(row=r2, column=1, sticky="ew", **pad)
            tab_adv.columnconfigure(1, weight=1)
            r2 += 1

        # Buttons
        btns = ttk.Frame(frm)
        btns.grid(row=1, column=0, sticky="ew", **pad)
        for i in range(6):
            btns.columnconfigure(i, weight=1)

        ttk.Button(btns, text="保存参数", command=self.save).grid(row=0, column=0, sticky="ew", padx=4)
        ttk.Button(btns, text="重新加载", command=self.reload).grid(row=0, column=1, sticky="ew", padx=4)
        ttk.Button(btns, text="快速测试(立即登录一次)", command=self.smoke_test).grid(row=0, column=2, sticky="ew", padx=4)
        ttk.Button(btns, text="初始化Profile(可选)", command=self.init_profile).grid(row=0, column=3, sticky="ew", padx=4)
        ttk.Button(btns, text="启动后台监控", command=self.start).grid(row=0, column=4, sticky="ew", padx=4)
        ttk.Button(btns, text="停止后台监控", command=self.stop).grid(row=0, column=5, sticky="ew", padx=4)

    def _toggle_show_password(self) -> None:
        show = "" if self.show_pw.get() else "*"
        for ent in self._password_entries:
            try:
                ent.configure(show=show)
            except Exception:
                pass

    def _load_config_into_ui(self) -> None:
        cfg = autowifi.load_config(self.config_path)

        # Basic
        for f in FIELDS:
            if f.kind == "bool":
                if f.key in self.bool_vars:
                    self.bool_vars[f.key].set(bool(cfg.get(f.key, f.default)))
            elif f.kind == "choice":
                if f.key in self.choice_vars:
                    self.choice_vars[f.key].set(str(cfg.get(f.key, f.default)))
            else:
                if f.key in self.vars:
                    self.vars[f.key].set("" if cfg.get(f.key) is None else str(cfg.get(f.key)))

        # Sync choice combos to current values
        for key, (combo, choices) in self._choice_combos.items():
            cur = self.choice_vars[key].get()
            for val, lbl in choices:
                if val == cur:
                    try:
                        combo.set(lbl)
                    except Exception:
                        pass
                    break

        # If dpapi password exists, try decrypt into password field and set encrypt option.
        dpapi_val = cfg.get("password_dpapi")
        if dpapi_val:
            try:
                from dpapi_secrets import decrypt_text

                self.vars["password"].set(decrypt_text(str(dpapi_val)))
                self.encrypt_pw.set(True)
            except Exception:
                # Can't decrypt: keep empty but keep encryption checked as hint.
                self.encrypt_pw.set(True)

        # If plaintext password exists, respect it and mark encryption off.
        if cfg.get("password"):
            self.encrypt_pw.set(False)

        # Selectors (nested)
        selectors = cfg.get("selectors") or {}
        for f in SELECTOR_FIELDS:
            key = f.key
            if not key.startswith("selectors."):
                continue
            sub = key.split(".", 1)[1]
            self.vars[key].set("" if selectors.get(sub) is None else str(selectors.get(sub)))

    def _cfg_from_ui(self, persist_password: bool) -> dict:
        cfg = autowifi.load_config(self.config_path) if self.config_path.exists() else dict(autowifi.DEFAULT_CONFIG)

        # Basic fields
        for f in FIELDS:
            if f.key in ("password_dpapi",):
                continue
            if f.kind == "bool":
                cfg[f.key] = bool(self.bool_vars[f.key].get())
            elif f.kind == "choice":
                cfg[f.key] = str(self.choice_vars[f.key].get())
            else:
                raw = str(self.vars[f.key].get()).strip()
                if f.kind == "int":
                    cfg[f.key] = int(raw) if raw != "" else int(f.default)
                elif f.kind == "float":
                    cfg[f.key] = float(raw) if raw != "" else float(f.default)
                else:
                    cfg[f.key] = raw if raw != "" else None

        # Selectors
        selectors: dict[str, str | None] = {}
        for f in SELECTOR_FIELDS:
            sub = f.key.split(".", 1)[1]
            v = str(self.vars[f.key].get()).strip()
            selectors[sub] = v if v != "" else None
        cfg["selectors"] = selectors

        # Password storage policy
        pw = str(self.vars["password"].get())
        if pw.strip() == "":
            cfg["password"] = None
            cfg["password_dpapi"] = None
        elif not persist_password:
            # Runtime: always keep password in-memory only.
            cfg["password"] = pw
            cfg["password_dpapi"] = None
        else:
            if self.encrypt_pw.get():
                try:
                    from dpapi_secrets import encrypt_text

                    cfg["password_dpapi"] = encrypt_text(pw)
                    cfg["password"] = None
                except Exception as e:
                    messagebox.showerror("加密失败", f"无法使用 DPAPI 加密密码：{e}\n将改为明文保存。")
                    cfg["password"] = pw
                    cfg["password_dpapi"] = None
            else:
                cfg["password"] = pw
                cfg["password_dpapi"] = None

        return cfg

    def _runtime_cfg_from_ui(self) -> dict:
        # Runtime actions should reflect current UI values but must not persist anything to disk.
        return self._cfg_from_ui(persist_password=False)

    def save(self) -> None:
        try:
            cfg = self._cfg_from_ui(persist_password=True)
            self.config_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
            messagebox.showinfo("已保存", f"参数已保存到：\n{self.config_path}")
        except Exception as e:
            messagebox.showerror("保存失败", str(e))

    def reload(self) -> None:
        self._load_config_into_ui()
        messagebox.showinfo("已加载", "已重新加载本地配置。")

    def smoke_test(self) -> None:
        cfg = self._runtime_cfg_from_ui()
        log = autowifi.setup_logging(self.base_dir, cfg)

        def _run() -> None:
            ok = autowifi.login_portal(cfg, base_dir=self.base_dir, log=log)
            self.root.after(
                0,
                lambda: messagebox.showinfo("测试结果", "快速测试成功（已尝试认证）。" if ok else "快速测试失败，请查看 logs/ 与 artifacts/。"),
            )

        threading.Thread(target=_run, daemon=True).start()

    def init_profile(self) -> None:
        cfg = self._runtime_cfg_from_ui()

        def _run() -> None:
            autowifi.init_profile(cfg, base_dir=self.base_dir)
            self.root.after(0, lambda: messagebox.showinfo("完成", "初始化窗口已结束。"))

        threading.Thread(target=_run, daemon=True).start()

    def start(self) -> None:
        if self._worker_thread and self._worker_thread.is_alive():
            messagebox.showwarning("已在运行", "后台监控已在运行。")
            return
        cfg = self._runtime_cfg_from_ui()
        log = autowifi.setup_logging(self.base_dir, cfg)
        stop_event = threading.Event()
        self._worker_stop = stop_event

        def _loop() -> None:
            code = autowifi.run_loop(cfg, base_dir=self.base_dir, log=log, once=False, stop_event=stop_event)
            def _done() -> None:
                # Clear references when worker ends naturally.
                self._worker_thread = None
                self._worker_stop = None
                if code == 2:
                    messagebox.showwarning("已停止", "达到最大连接次数，已自动停止后台监控。")
            self.root.after(0, _done)

        self._worker_thread = threading.Thread(target=_loop, daemon=True)
        self._worker_thread.start()
        messagebox.showinfo("已启动", "后台监控已启动（本次启动不会自动保存参数）。")

    def stop(self) -> None:
        if not self._worker_thread or not self._worker_thread.is_alive():
            messagebox.showinfo("未运行", "后台监控没有在运行。")
            return
        try:
            if self._worker_stop:
                self._worker_stop.set()
        finally:
            self._worker_thread = None
            self._worker_stop = None
        messagebox.showinfo("已停止", "后台监控已停止。")

    def _on_close(self) -> None:
        try:
            if self._worker_thread and self._worker_thread.is_alive():
                if self.minimize_to_tray.get():
                    self._hide_to_tray()
                    return
                if messagebox.askyesno("退出", "后台监控仍在运行，是否停止并退出？"):
                    self.stop()
                else:
                    return
        except Exception:
            pass
        if self.minimize_to_tray.get():
            self._hide_to_tray()
        else:
            self._shutdown_ipc()
            self._shutdown_tray()
            self.root.destroy()

    def _on_unmap(self, event) -> None:
        # Trigger when window is minimized.
        try:
            if self.minimize_to_tray.get() and self.root.state() == "iconic":
                self._hide_to_tray()
        except Exception:
            pass

    def _hide_to_tray(self) -> None:
        self.root.withdraw()
        self._ensure_tray()

    def _show_from_tray(self) -> None:
        try:
            self.root.deiconify()
            self.root.lift()
            self.root.focus_force()
        except Exception:
            pass

    def _ensure_tray(self) -> None:
        if self._tray_thread and self._tray_thread.is_alive():
            return
        try:
            import pystray
            from PIL import Image, ImageDraw
        except Exception:
            # If tray deps are missing, just show a message and keep window visible.
            try:
                self.root.deiconify()
            except Exception:
                pass
            messagebox.showwarning("托盘不可用", "缺少托盘依赖：pystray/Pillow。请先安装依赖后再试。")
            return

        def _make_image() -> "Image.Image":
            img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
            d = ImageDraw.Draw(img)
            d.rounded_rectangle((6, 6, 58, 58), radius=10, fill=(30, 144, 255, 255))
            d.text((18, 18), "Wi", fill=(255, 255, 255, 255))
            return img

        def _run_tray() -> None:
            image = _make_image()
            menu = pystray.Menu(
                pystray.MenuItem("显示窗口", lambda: self.root.after(0, self._show_from_tray)),
                pystray.MenuItem("快速测试", lambda: self.root.after(0, self.smoke_test)),
                pystray.MenuItem("启动监控", lambda: self.root.after(0, self.start)),
                pystray.MenuItem("停止监控", lambda: self.root.after(0, self.stop)),
                pystray.MenuItem("退出", lambda: self.root.after(0, self._quit_app)),
            )
            icon = pystray.Icon("AutoWifi", image, "AutoWifi", menu)
            self._tray_icon = icon
            icon.run()

        self._tray_thread = threading.Thread(target=_run_tray, daemon=True)
        self._tray_thread.start()

    def _shutdown_tray(self) -> None:
        try:
            if self._tray_icon:
                self._tray_icon.stop()
        except Exception:
            pass
        self._tray_icon = None
        self._tray_thread = None

    def _start_ipc_server(self) -> None:
        # Accept "show" command from a second instance to bring the window to front.
        class Handler(socketserver.StreamRequestHandler):
            def handle(self) -> None:
                try:
                    line = self.rfile.readline(64).decode("utf-8", errors="ignore").strip().lower()
                except Exception:
                    line = ""
                if line == "show":
                    self.server.app.root.after(0, self.server.app._show_from_tray)  # type: ignore[attr-defined]
                    try:
                        self.wfile.write(b"ok\n")
                    except Exception:
                        pass

        try:
            server = socketserver.ThreadingTCPServer(("127.0.0.1", 18790), Handler)
            server.daemon_threads = True
            server.allow_reuse_address = True
            server.app = self  # type: ignore[attr-defined]
        except OSError:
            # Another instance likely owns it; no need to warn (app_main handles show).
            return

        self._ipc_server = server

        def _serve() -> None:
            try:
                server.serve_forever(poll_interval=0.5)
            except Exception:
                pass

        self._ipc_thread = threading.Thread(target=_serve, daemon=True)
        self._ipc_thread.start()

    def _shutdown_ipc(self) -> None:
        try:
            if self._ipc_server:
                self._ipc_server.shutdown()
        except Exception:
            pass
        try:
            if self._ipc_server:
                self._ipc_server.server_close()
        except Exception:
            pass
        self._ipc_server = None
        self._ipc_thread = None

    def _quit_app(self) -> None:
        try:
            self.stop()
        except Exception:
            pass
        self._shutdown_ipc()
        self._shutdown_tray()
        try:
            self.root.destroy()
        except Exception:
            pass

    def run(self) -> None:
        self.root.mainloop()


def main() -> int:
    app = App()
    app.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
