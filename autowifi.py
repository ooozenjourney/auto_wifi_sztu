from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any, Optional


DEFAULT_CONFIG: dict[str, Any] = {
    "portal_url": "http://172.19.0.5/",
    "username": None,
    "password": None,
    # Provider selection on portal page (if applicable): "中国电信" | "中国联通" | "校园网" | None
    "isp_provider": "中国联通",
    # Max number of portal login attempts before stopping (0 = unlimited)
    "max_login_attempts": 0,
    # Trigger behavior:
    # - "internet_down": attempt portal login whenever internet probes fail.
    # - "portal_only": attempt portal login only when captive-portal redirection is detected.
    "trigger_mode": "internet_down",
    # If true, only open the browser when the portal URL itself is reachable.
    # Set false to always open the portal page when internet is down (more aggressive).
    "portal_reachable_required": False,
    "check_interval_seconds": 20,
    "login_cooldown_seconds": 60,
    "autofill_wait_seconds": 8,
    "navigation_timeout_ms": 15000,
    "goto_retries": 3,
    "internet_timeout_seconds": 4,
    "max_backoff_seconds": 300,
    "show_browser": True,
    "user_data_dir": "chrome-profile",
    "artifacts_dir": "artifacts",
    "log_file": "logs/autowifi.log",
    "log_level": "INFO",
    "selectors": {
        "username_selector": None,
        "password_selector": None,
        "submit_selector": None,
        "agree_checkbox_selector": None,
        "provider_selector": None,
    },
    "success_keywords": [],
}


@dataclass(frozen=True)
class Connectivity:
    ok: bool
    needs_portal: bool
    detail: str


def get_app_dir() -> Path:
    # When packaged by PyInstaller (or similar), __file__ points into a temp dir.
    # Use the executable directory so config/logs/profile live next to the .exe.
    if getattr(sys, "frozen", False) and getattr(sys, "executable", None):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def _get_secret(cfg: dict[str, Any], key: str, env_key: str) -> Optional[str]:
    val = os.environ.get(env_key)
    if val is not None and str(val).strip() != "":
        return str(val)

    dpapi_key = f"{key}_dpapi"
    dpapi_val = cfg.get(dpapi_key)
    if dpapi_val is not None and str(dpapi_val).strip() != "":
        try:
            from dpapi_secrets import decrypt_text

            return decrypt_text(str(dpapi_val))
        except Exception:
            # Fall back to plaintext fields if present.
            pass

    v2 = cfg.get(key)
    if v2 is None:
        return None
    s = str(v2)
    return s if s.strip() != "" else None


def _now_ts() -> str:
    return time.strftime("%Y%m%d-%H%M%S")


def _ensure_parent(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)


def load_config(config_path: Path) -> dict[str, Any]:
    cfg = dict(DEFAULT_CONFIG)
    if config_path.exists():
        try:
            data = json.loads(config_path.read_text(encoding="utf-8"))
        except Exception as e:
            raise RuntimeError(f"Failed to parse config: {config_path}: {e}") from e
        cfg = _deep_merge(cfg, data)
    return cfg


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)  # type: ignore[arg-type]
        else:
            out[k] = v
    return out


def setup_logging(base_dir: Path, cfg: dict[str, Any]) -> logging.Logger:
    log = logging.getLogger("autowifi")
    if log.handlers:
        return log

    level = getattr(logging, str(cfg.get("log_level", "INFO")).upper(), logging.INFO)
    log.setLevel(level)

    log_path = base_dir / str(cfg.get("log_file", "logs/autowifi.log"))
    _ensure_parent(log_path)

    fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
    fh = RotatingFileHandler(log_path, maxBytes=2_000_000, backupCount=5, encoding="utf-8")
    fh.setFormatter(fmt)
    fh.setLevel(level)
    log.addHandler(fh)

    sh = logging.StreamHandler(sys.stdout)
    sh.setFormatter(fmt)
    sh.setLevel(level)
    log.addHandler(sh)

    return log


def _http_get(url: str, timeout_s: float) -> tuple[int, str, bytes]:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AutoWifi/1.0",
            "Accept": "*/*",
        },
        method="GET",
    )
    with urllib.request.urlopen(req, timeout=timeout_s) as resp:
        status = getattr(resp, "status", 200)
        final_url = resp.geturl()
        body = resp.read(512)
        return int(status), final_url, body


def _is_private_host(host: str) -> bool:
    if not host:
        return False
    host = host.strip().lower()
    if host == "localhost":
        return True
    try:
        parts = host.split(".")
        if len(parts) != 4:
            return False
        octets = [int(p) for p in parts]
        if any(o < 0 or o > 255 for o in octets):
            return False
    except Exception:
        return False

    a, b, _, _ = octets
    if a == 10:
        return True
    if a == 172 and 16 <= b <= 31:
        return True
    if a == 192 and b == 168:
        return True
    return False


def check_connectivity(cfg: dict[str, Any]) -> Connectivity:
    timeout_s = float(cfg.get("internet_timeout_seconds", 4))
    portal_url = str(cfg.get("portal_url", DEFAULT_CONFIG["portal_url"]))
    portal_host = urllib.parse.urlparse(portal_url).hostname or ""
    probes: list[tuple[str, str]] = [
        ("gstatic_204", "http://connectivitycheck.gstatic.com/generate_204"),
        ("msft_txt", "http://www.msftconnecttest.com/connecttest.txt"),
    ]

    saw_portal = False
    last_err = ""
    for name, url in probes:
        try:
            status, final_url, body = _http_get(url, timeout_s=timeout_s)
            final_host = urllib.parse.urlparse(final_url).hostname or ""
            redirected = urllib.parse.urlparse(final_url).netloc != urllib.parse.urlparse(url).netloc

            if final_host and (final_host == portal_host or final_host == "172.19.0.5"):
                saw_portal = True
                continue
            if redirected and final_host and _is_private_host(final_host):
                saw_portal = True
                continue

            if name == "gstatic_204" and status == 204:
                return Connectivity(ok=True, needs_portal=False, detail="internet_ok:gstatic_204")
            if name == "msft_txt" and status == 200 and body.startswith(b"Microsoft Connect Test"):
                return Connectivity(ok=True, needs_portal=False, detail="internet_ok:msft_txt")

            text = body.decode("utf-8", errors="ignore")
            if portal_host and portal_host in text:
                saw_portal = True
                continue
        except Exception as e:
            last_err = f"{name}:{type(e).__name__}:{e}"
            continue

    if saw_portal:
        return Connectivity(ok=False, needs_portal=True, detail="captive_portal_detected")
    if last_err:
        return Connectivity(ok=False, needs_portal=False, detail=f"network_unreachable:{last_err}")
    return Connectivity(ok=False, needs_portal=False, detail="network_unreachable:unknown")


def is_portal_reachable(cfg: dict[str, Any]) -> bool:
    timeout_s = float(cfg.get("internet_timeout_seconds", 4))
    portal_url = str(cfg.get("portal_url", DEFAULT_CONFIG["portal_url"]))
    try:
        _http_get(portal_url, timeout_s=timeout_s)
        return True
    except Exception:
        return False


def _first_visible(locator) -> Optional[Any]:
    try:
        count = locator.count()
    except Exception:
        return None
    for i in range(min(count, 20)):
        item = locator.nth(i)
        try:
            if item.is_visible():
                return item
        except Exception:
            continue
    return None


def _try_input_value(locator) -> str:
    try:
        return locator.input_value(timeout=500)
    except Exception:
        return ""


def _find_fields(page, selectors: dict[str, Any]) -> tuple[Optional[Any], Optional[Any]]:
    user_sel = selectors.get("username_selector")
    pass_sel = selectors.get("password_selector")

    user_loc = None
    pass_loc = None
    if pass_sel:
        pass_loc = page.locator(str(pass_sel))
        pass_loc = _first_visible(pass_loc)
    if user_sel:
        user_loc = page.locator(str(user_sel))
        user_loc = _first_visible(user_loc)

    if pass_loc and user_loc:
        return user_loc, pass_loc

    if not pass_loc:
        pass_candidates = [
            "input[type='password']",
            "input[autocomplete='current-password']",
            "input[autocomplete='new-password']",
            "input[name*='pass' i]",
            "input[id*='pass' i]",
            "input[name*='pwd' i]",
            "input[id*='pwd' i]",
            "input[placeholder*='密码']",
        ]
        for sel in pass_candidates:
            pass_loc = _first_visible(page.locator(sel))
            if pass_loc:
                break

    if not user_loc:
        candidates = [
            "input[type='text']",
            "input[type='email']",
            "input[type='tel']",
            "input:not([type='password']):not([type='hidden'])",
        ]
        for sel in candidates:
            user_loc = _first_visible(page.locator(sel))
            if user_loc:
                break

    return user_loc, pass_loc


def _click_submit(page, selectors: dict[str, Any], pass_loc: Optional[Any]) -> bool:
    submit_sel = selectors.get("submit_selector")
    if submit_sel:
        btn = _first_visible(page.locator(str(submit_sel)))
        if btn:
            btn.click(timeout=2000)
            return True

    candidates = [
        "button[type='submit']",
        "input[type='submit']",
        "button:has-text('登录')",
        "button:has-text('认证')",
        "button:has-text('上网')",
        "button:has-text('连接')",
        "button:has-text('Login')",
        "a:has-text('登录')",
        "a:has-text('认证')",
    ]
    for sel in candidates:
        btn = _first_visible(page.locator(sel))
        if btn:
            try:
                btn.click(timeout=2000)
                return True
            except Exception:
                continue

    if pass_loc:
        try:
            pass_loc.press("Enter", timeout=1000)
            return True
        except Exception:
            return False
    return False


def _portal_url_candidates(portal_url: str) -> list[str]:
    # Some portals require a specific path instead of /.
    # Keep the configured URL first, then try common SZTU portal endpoints.
    urls: list[str] = []
    if portal_url and portal_url not in urls:
        urls.append(portal_url)
    try:
        u = urllib.parse.urlparse(portal_url)
        host = u.hostname or ""
        scheme = u.scheme or "http"
        if host == "172.19.0.5":
            base = f"{scheme}://{host}"
            fallbacks = [
                f"{base}/srun_portal_pc?ac_id=1&theme=pro",
                f"{base}/srun_portal_pc?ac_id=1",
                f"{base}/srun_portal_pc",
                f"{base}/",
            ]
            for x in fallbacks:
                if x not in urls:
                    urls.append(x)
    except Exception:
        pass
    return urls


def _select_provider(
    page, selectors: dict[str, Any], provider: Optional[str], log: logging.Logger, allow_fallback: bool = True
) -> None:
    if not provider or str(provider).strip() == "":
        return
    provider = str(provider).strip()

    # If user provided selector, try it first.
    sel = selectors.get("provider_selector")
    if sel:
        loc = _first_visible(page.locator(str(sel)))
        if loc:
            # Try <select> first
            try:
                loc.select_option(label=provider, timeout=2000)
                log.info("Selected provider via provider_selector(select): %s", provider)
                return
            except Exception:
                pass
            # Try click-to-open then click option text.
            try:
                loc.click(timeout=1500)
                opt = _first_visible(page.locator(f"text={provider}"))
                if opt:
                    opt.click(timeout=1500)
                    log.info("Selected provider via provider_selector(click): %s", provider)
                    return
            except Exception:
                pass

    # Auto-detect common portal patterns:
    # 1) Native <select> containing the provider label.
    try:
        selects = page.locator("select")
        count = min(selects.count(), 10)
        for i in range(count):
            s = selects.nth(i)
            if not s.is_visible():
                continue
            try:
                options_text = s.locator("option").all_inner_texts()
            except Exception:
                options_text = []
            if any(provider in (t or "") for t in options_text):
                try:
                    s.select_option(label=provider, timeout=2000)
                    log.info("Selected provider via <select>: %s", provider)
                    return
                except Exception:
                    # Some portals use value instead of exact label; try partial match.
                    for t in options_text:
                        if provider in (t or ""):
                            try:
                                s.select_option(label=t, timeout=2000)
                                log.info("Selected provider via <select>(partial): %s", t)
                                return
                            except Exception:
                                pass
    except Exception:
        pass

    # 2) Radio buttons / labels
    try:
        lbl = _first_visible(page.locator(f"label:has-text('{provider}')"))
        if lbl:
            lbl.click(timeout=1500)
            log.info("Selected provider via <label>: %s", provider)
            return
    except Exception:
        pass

    # 3) Any clickable text (fallback)
    try:
        opt = _first_visible(page.locator(f"text={provider}"))
        if opt:
            opt.click(timeout=1500)
            log.info("Selected provider via text click: %s", provider)
            return
    except Exception:
        pass

    log.warning("Provider selection requested but no matching control found: %s", provider)
    if allow_fallback and provider == "校园网":
        log.warning("Provider '%s' not found; falling back to 中国联通", provider)
        _select_provider(page, selectors, "中国联通", log=log, allow_fallback=False)


def _select_provider_near_username(user_loc, provider: Optional[str], log: logging.Logger) -> bool:
    if not user_loc or not provider:
        return False
    provider = str(provider).strip()
    if provider == "":
        return False

    # Walk up the DOM to find a nearby <select> (common for "账号输入框 + 服务商下拉" layout).
    try:
        cur = user_loc
        for _ in range(6):
            cur = cur.locator("xpath=..")
            sel = _first_visible(cur.locator("select"))
            if sel:
                try:
                    sel.select_option(label=provider, timeout=2000)
                    log.info("Selected provider via username-near <select>: %s", provider)
                    return True
                except Exception:
                    pass
                try:
                    sel.click(timeout=1500)
                    opt = _first_visible(cur.locator(f"text={provider}"))
                    if opt:
                        opt.click(timeout=1500)
                        log.info("Selected provider via username-near click: %s", provider)
                        return True
                except Exception:
                    pass
    except Exception:
        return False
    return False


def login_portal(cfg: dict[str, Any], base_dir: Path, log: logging.Logger) -> bool:
    try:
        from playwright.sync_api import sync_playwright
    except Exception as e:
        log.error("Playwright not installed. Run: pip install -r requirements.txt")
        log.error("Then run: python -m playwright install chrome")
        log.error("Import error: %s", e)
        return False

    portal_url = str(cfg.get("portal_url", DEFAULT_CONFIG["portal_url"]))
    selectors = dict(cfg.get("selectors") or {})
    show_browser = bool(cfg.get("show_browser", True))
    nav_timeout = int(cfg.get("navigation_timeout_ms", 15000))
    autofill_wait = float(cfg.get("autofill_wait_seconds", 8))
    goto_retries = int(cfg.get("goto_retries", 3) or 1)
    username = _get_secret(cfg, "username", "AUTOWIFI_USERNAME")
    password = _get_secret(cfg, "password", "AUTOWIFI_PASSWORD")
    provider = cfg.get("isp_provider")

    user_data_dir = base_dir / str(cfg.get("user_data_dir", "chrome-profile"))
    user_data_dir.mkdir(parents=True, exist_ok=True)

    artifacts_dir = base_dir / str(cfg.get("artifacts_dir", "artifacts"))
    artifacts_dir.mkdir(parents=True, exist_ok=True)

    ok = False
    with sync_playwright() as p:
        context = p.chromium.launch_persistent_context(
            user_data_dir=str(user_data_dir),
            channel="chrome",
            headless=not show_browser,
            args=[
                "--no-first-run",
                "--disable-popup-blocking",
            ],
        )
        try:
            page = context.pages[0] if context.pages else context.new_page()
            page.set_default_timeout(nav_timeout)
            last_goto_err: Exception | None = None
            candidates = _portal_url_candidates(portal_url)
            for cand in candidates:
                for attempt in range(1, max(1, goto_retries) + 1):
                    try:
                        page.goto(cand, wait_until="domcontentloaded", timeout=nav_timeout)
                        last_goto_err = None
                        portal_url = cand
                        break
                    except Exception as e:
                        last_goto_err = e
                        log.warning(
                            "Failed to open portal url=%s (attempt %s/%s): %s",
                            cand,
                            attempt,
                            goto_retries,
                            e,
                        )
                        try:
                            page.wait_for_timeout(500)
                        except Exception:
                            pass
                if last_goto_err is None:
                    break
            if last_goto_err is not None:
                try:
                    page.screenshot(path=str(artifacts_dir / f"goto-failed-{_now_ts()}.png"))
                except Exception:
                    pass
                return False

            agree_sel = selectors.get("agree_checkbox_selector")
            if agree_sel:
                cb = _first_visible(page.locator(str(agree_sel)))
                if cb:
                    try:
                        cb.check(timeout=1000)
                    except Exception:
                        try:
                            cb.click(timeout=1000)
                        except Exception:
                            pass

            user_loc, pass_loc = _find_fields(page, selectors)
            if user_loc:
                try:
                    user_loc.click(timeout=2000)
                except Exception:
                    pass
            if pass_loc:
                try:
                    pass_loc.click(timeout=2000)
                except Exception:
                    pass

            # Try selecting provider near the username field first (portal layout often places it on the right).
            if not _select_provider_near_username(user_loc, provider, log=log):
                _select_provider(page, selectors, provider, log=log)

            # Prefer explicit credentials if provided (fallback when Chrome autofill can't be read).
            if username or password:
                if not user_loc and username:
                    log.error("Username provided but username field not found.")
                if not pass_loc and password:
                    log.error("Password provided but password field not found.")
                if user_loc and username:
                    try:
                        user_loc.fill(username, timeout=2000)
                    except Exception:
                        try:
                            user_loc.click(timeout=1000)
                            user_loc.type(username, delay=20)
                        except Exception:
                            pass
                if pass_loc and password:
                    try:
                        pass_loc.fill(password, timeout=2000)
                    except Exception:
                        try:
                            pass_loc.click(timeout=1000)
                            pass_loc.type(password, delay=20)
                        except Exception:
                            pass
            else:
                # Wait for Chrome autofill to populate at least one field.
                deadline = time.time() + autofill_wait
                filled = False
                while time.time() < deadline:
                    uval = _try_input_value(user_loc) if user_loc else ""
                    pval = _try_input_value(pass_loc) if pass_loc else ""
                    if (uval or "").strip() or (pval or "").strip():
                        filled = True
                        break
                    page.wait_for_timeout(250)

                if not filled:
                    log.warning("Autofill not detected within %.1fs; will still try submit.", autofill_wait)

            submitted = _click_submit(page, selectors, pass_loc)
            if not submitted:
                log.error("Could not find/click submit button.")
                try:
                    page.screenshot(path=str(artifacts_dir / f"submit-not-found-{_now_ts()}.png"))
                except Exception:
                    pass
                return False

            # Give portal time to complete. We rely on final connectivity check as truth.
            try:
                page.wait_for_load_state("networkidle", timeout=nav_timeout)
            except Exception:
                pass
            page.wait_for_timeout(1500)

            # Optional: if page shows a success keyword, treat as success even before connectivity probe.
            keywords = list(cfg.get("success_keywords") or [])
            if keywords:
                try:
                    body_text = page.inner_text("body")
                except Exception:
                    body_text = ""
                for kw in keywords:
                    if kw and str(kw) in body_text:
                        ok = True
                        break

        except Exception as e:
            log.error("Login flow failed: %s", e)
            log.debug("Trace:\n%s", traceback.format_exc())
            try:
                page = context.pages[0] if context.pages else None
                if page:
                    page.screenshot(path=str(artifacts_dir / f"exception-{_now_ts()}.png"))
            except Exception:
                pass
        finally:
            try:
                context.close()
            except Exception:
                pass

    if ok:
        return True
    # Always validate by a real connectivity check after the attempt.
    post = check_connectivity(cfg)
    return bool(post.ok)


def init_profile(cfg: dict[str, Any], base_dir: Path) -> int:
    try:
        from playwright.sync_api import sync_playwright
    except Exception:
        print("Playwright not installed. Run: pip install -r requirements.txt")
        print("Then run: python -m playwright install chrome")
        return 2

    portal_url = str(cfg.get("portal_url", DEFAULT_CONFIG["portal_url"]))
    user_data_dir = base_dir / str(cfg.get("user_data_dir", "chrome-profile"))
    user_data_dir.mkdir(parents=True, exist_ok=True)
    ready_marker = user_data_dir / ".ready"
    completed = False

    print("Opening Chrome for one-time setup using a dedicated profile.")
    print(f"Portal URL: {portal_url}")
    print(f"Profile dir: {user_data_dir}")
    print("Please login manually and ensure Chrome saves the password, then close the Chrome window.")

    with sync_playwright() as p:
        context = p.chromium.launch_persistent_context(
            user_data_dir=str(user_data_dir),
            channel="chrome",
            headless=False,
            args=["--no-first-run"],
        )
        try:
            page = context.pages[0] if context.pages else context.new_page()
            page.goto(portal_url, wait_until="domcontentloaded")
            # Wait until user closes all windows.
            while True:
                try:
                    if len(context.pages) == 0:
                        break
                except Exception:
                    break
                time.sleep(1)
            completed = True
        except KeyboardInterrupt:
            print("Interrupted. If you already logged in, you can run init again later.")
        finally:
            try:
                context.close()
            except Exception:
                pass

    if completed:
        ready_marker.write_text(f"ready at {time.strftime('%Y-%m-%d %H:%M:%S')}\n", encoding="utf-8")
        print(f"Profile marked as ready: {ready_marker}")
    else:
        print("Profile NOT marked as ready (setup not confirmed).")
    return 0


def run_loop(
    cfg: dict[str, Any],
    base_dir: Path,
    log: logging.Logger,
    once: bool,
    stop_event: Any | None = None,
) -> int:
    check_interval = float(cfg.get("check_interval_seconds", 20))
    cooldown = float(cfg.get("login_cooldown_seconds", 60))
    max_backoff = float(cfg.get("max_backoff_seconds", 300))
    trigger_mode = str(cfg.get("trigger_mode", "internet_down")).strip().lower()
    portal_reachable_required = bool(cfg.get("portal_reachable_required", True))
    max_attempts = int(cfg.get("max_login_attempts", 0) or 0)

    last_attempt = 0.0
    backoff = 0.0
    attempts = 0

    while True:
        if stop_event is not None and getattr(stop_event, "is_set", lambda: False)():
            log.info("Stop requested; exiting.")
            return 0

        c = check_connectivity(cfg)
        log.info("Connectivity: ok=%s portal=%s detail=%s", c.ok, c.needs_portal, c.detail)

        if c.ok:
            backoff = 0.0
        elif trigger_mode == "portal_only" and not c.needs_portal:
            # In portal-only mode we only attempt login when we can confidently detect captive portal behavior.
            backoff = min(max_backoff, 60.0 if backoff <= 0 else backoff * 2)
            log.warning("Internet down but portal not detected (trigger_mode=portal_only); backoff=%.0fs", backoff)
        else:
            now = time.time()
            if now - last_attempt < max(cooldown, backoff):
                log.info("Cooldown/backoff active; skipping login attempt.")
            elif portal_reachable_required and not is_portal_reachable(cfg):
                log.warning("Portal not reachable; will retry later (portal_reachable_required=true).")
                backoff = min(max_backoff, 60.0 if backoff <= 0 else backoff * 2)
            else:
                if max_attempts > 0 and attempts >= max_attempts:
                    log.error("Max login attempts reached (%s). Stopping monitoring.", max_attempts)
                    return 2
                last_attempt = now
                attempts += 1
                log.info("Attempting portal login.")
                ok = login_portal(cfg, base_dir=base_dir, log=log)
                if ok:
                    log.info("Login attempt succeeded.")
                    backoff = 0.0
                else:
                    log.error("Login attempt failed.")
                    backoff = min(max_backoff, 60.0 if backoff <= 0 else backoff * 2)

        if once:
            return 0 if c.ok else 1

        sleep_s = max(1.0, min(check_interval, backoff if backoff > 0 else check_interval))
        if stop_event is None:
            time.sleep(sleep_s)
        else:
            # Sleep in short intervals so Stop can take effect quickly.
            end = time.time() + sleep_s
            while time.time() < end:
                if getattr(stop_event, "is_set", lambda: False)():
                    log.info("Stop requested; exiting.")
                    return 0
                time.sleep(0.2)


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Auto captive-portal login using Chrome saved password.")
    parser.add_argument(
        "--config",
        default="config.json",
        help="Path to config file (default: config.json).",
    )
    parser.add_argument(
        "--init-profile",
        action="store_true",
        help="Open Chrome once so you can login manually and save password in dedicated profile.",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Run a single connectivity check (and login attempt if needed), then exit.",
    )
    args = parser.parse_args(argv)

    base_dir = get_app_dir()
    cfg = load_config(base_dir / args.config)
    log = setup_logging(base_dir, cfg)

    log.info("AutoWifi starting. BaseDir=%s Config=%s", base_dir, args.config)
    log.info("Portal URL=%s ProfileDir=%s", cfg.get("portal_url"), cfg.get("user_data_dir"))
    if _get_secret(cfg, "password", "AUTOWIFI_PASSWORD"):
        log.info("Credential mode: using configured password (not logged).")
    else:
        log.info("Credential mode: using Chrome autofill only.")

    if args.init_profile:
        return init_profile(cfg, base_dir=base_dir)

    return run_loop(cfg, base_dir=base_dir, log=log, once=bool(args.once))


if __name__ == "__main__":
    raise SystemExit(main())
