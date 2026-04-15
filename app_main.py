from __future__ import annotations

import argparse
import socket
import sys

import autowifi


def _send_show_to_existing(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.3) as s:
            s.sendall(b"show\n")
        return True
    except Exception:
        return False


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="AutoWifi (GUI + worker) entrypoint.")
    parser.add_argument("--config", default="config.json", help="Path to config file (default: config.json).")
    parser.add_argument("--gui", action="store_true", help="Launch GUI (default if no mode is specified).")
    parser.add_argument("--run", action="store_true", help="Run monitoring loop (worker mode).")
    parser.add_argument("--once", action="store_true", help="Worker: single check/login attempt then exit.")
    parser.add_argument("--smoke-test", action="store_true", help="Run one immediate login attempt.")
    parser.add_argument("--init-profile", action="store_true", help="Open Chrome for one-time profile setup.")
    args = parser.parse_args(argv)

    # Default behavior: GUI
    if not (args.gui or args.run or args.smoke_test or args.init_profile):
        args.gui = True

    if args.gui:
        # If another instance is already running (hidden to tray), ask it to show and exit.
        # Port is fixed to keep things simple; advanced users can still run python mode concurrently.
        if _send_show_to_existing(18790):
            return 0
        import gui_app

        return gui_app.main()

    base_dir = autowifi.get_app_dir()
    cfg = autowifi.load_config(base_dir / args.config)
    log = autowifi.setup_logging(base_dir, cfg)

    if args.init_profile:
        return autowifi.init_profile(cfg, base_dir=base_dir)
    if args.smoke_test:
        ok = autowifi.login_portal(cfg, base_dir=base_dir, log=log)
        return 0 if ok else 1

    return autowifi.run_loop(cfg, base_dir=base_dir, log=log, once=bool(args.once))


if __name__ == "__main__":
    raise SystemExit(main())
