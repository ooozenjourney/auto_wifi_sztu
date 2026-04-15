from __future__ import annotations

import argparse
import sys
from pathlib import Path

import autowifi


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="One-shot smoke test: open portal and try login immediately (no connectivity waiting)."
    )
    parser.add_argument("--config", default="config.json", help="Path to config file (default: config.json).")
    parser.add_argument("--portal-url", default=None, help="Override portal_url for this run.")
    parser.add_argument(
        "--headless",
        action="store_true",
        help="Run without showing the browser window (overrides config show_browser).",
    )
    parser.add_argument(
        "--timeout-ms",
        type=int,
        default=None,
        help="Override navigation_timeout_ms for this run.",
    )
    args = parser.parse_args(argv)

    base_dir = autowifi.get_app_dir()
    cfg = autowifi.load_config(base_dir / args.config)
    if args.portal_url:
        cfg["portal_url"] = args.portal_url
    if args.headless:
        cfg["show_browser"] = False
    if args.timeout_ms is not None:
        cfg["navigation_timeout_ms"] = int(args.timeout_ms)

    log = autowifi.setup_logging(base_dir, cfg)
    log.info("Smoke test: forcing immediate login attempt (no waiting for captive portal).")
    log.info("Portal URL=%s ProfileDir=%s", cfg.get("portal_url"), cfg.get("user_data_dir"))

    ok = autowifi.login_portal(cfg, base_dir=base_dir, log=log)
    if ok:
        log.info("Smoke test OK.")
        return 0
    log.error("Smoke test FAILED. Check logs/ and artifacts/ for details.")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
