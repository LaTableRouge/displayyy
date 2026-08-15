#!/usr/bin/env python3
"""Start captive-portal setup mode (hotspot + web wizard + e-paper instructions)."""

from __future__ import annotations

import argparse
import atexit
import os
import signal
import subprocess
import sys
from pathlib import Path

SETUP_DIR = Path(__file__).resolve().parent
REPO_ROOT = SETUP_DIR.parent
LOCK_FILE = Path("/run/displayyy-setup.lock")
FINISHING_PATH = Path("/run/displayyy-setup-finishing")

sys.path.insert(0, str(SETUP_DIR))
os.chdir(SETUP_DIR)

from network import set_wifi_radio, start_hotspot, stop_hotspot  # noqa: E402
from portal import run_server  # noqa: E402


def acquire_lock() -> bool:
    if LOCK_FILE.exists():
        return False
    LOCK_FILE.write_text(str(os.getpid()), encoding="utf-8")
    return True


def release_lock() -> None:
    if LOCK_FILE.exists():
        LOCK_FILE.unlink(missing_ok=True)


def stop_refresh_timer() -> None:
    subprocess.run(["systemctl", "stop", "displayyy.timer"], check=False)


def start_refresh_timer(*, run_now: bool = False) -> None:
    subprocess.run(["systemctl", "enable", "--now", "displayyy.timer"], check=False)
    subprocess.run(["systemctl", "restart", "displayyy.timer"], check=False)
    # OnBootSec only fires once per boot. If setup ran after the 2‑minute mark,
    # restarting the timer alone will not refresh until OnCalendar / next boot.
    if run_now:
        subprocess.run(["systemctl", "start", "displayyy.service"], check=False)


def show_epaper(ssid: str, portal_url: str, password: str = "displayyy1") -> None:
    """Write setup instructions on the panel.

    Prefer user `admin` (spi/gpio groups), same as displayyy.service.
    """
    script = SETUP_DIR / "render_setup_screen.py"
    config = REPO_ROOT / "config.json"
    cmd = [
        "python3",
        str(script),
        "--ssid",
        ssid,
        "--url",
        portal_url,
        "--password",
        password,
        "--config",
        str(config),
    ]
    # Drop root for SPI if possible — matches a working daily refresh.
    if os.geteuid() == 0:
        cmd = ["sudo", "-u", "admin", *cmd]

    print("E-paper setup screen…", flush=True)
    result = subprocess.run(cmd, cwd=str(REPO_ROOT), capture_output=True, text=True)
    if result.stdout:
        print(result.stdout, end="" if result.stdout.endswith("\n") else "\n", flush=True)
    if result.stderr:
        print(
            result.stderr,
            end="" if result.stderr.endswith("\n") else "\n",
            file=sys.stderr,
            flush=True,
        )
    if result.returncode != 0:
        print(
            f"WARNING: e-paper setup screen failed (exit {result.returncode}). "
            f"Use portal URL printed above.",
            file=sys.stderr,
            flush=True,
        )
        # Retry once as root (some installs only allow root SPI).
        if os.geteuid() == 0:
            print("Retrying e-paper write as root…", flush=True)
            result2 = subprocess.run(
                [
                    "python3",
                    str(script),
                    "--ssid",
                    ssid,
                    "--url",
                    portal_url,
                    "--password",
                    password,
                    "--config",
                    str(config),
                ],
                cwd=str(REPO_ROOT),
                capture_output=True,
                text=True,
            )
            if result2.stdout:
                print(result2.stdout, flush=True)
            if result2.stderr:
                print(result2.stderr, file=sys.stderr, flush=True)
            if result2.returncode != 0:
                print(
                    "E-paper still failed — continue with hotspot only.",
                    file=sys.stderr,
                    flush=True,
                )


def cleanup() -> None:
    stop_hotspot()
    release_lock()


def _restart_daily_unless_finishing() -> None:
    # Finish thread already refreshed the panel + armed poweroff — don't race it.
    if FINISHING_PATH.exists():
        print("Setup finishing — skip restart of displayyy.timer here.", flush=True)
        return
    start_refresh_timer(run_now=True)


def on_signal(signum, frame) -> None:  # noqa: ARG001
    cleanup()
    _restart_daily_unless_finishing()
    sys.exit(0)


def main() -> int:
    parser = argparse.ArgumentParser(description="Displayyy setup mode (captive portal).")
    parser.add_argument(
        "--manual",
        action="store_true",
        help="Skip lock check (for testing).",
    )
    parser.add_argument("--port", type=int, default=80, help="HTTP port (default 80).")
    args = parser.parse_args()

    if os.geteuid() != 0:
        print("Setup mode must run as root (port 80 + nmcli hotspot).", file=sys.stderr)
        print("  sudo python3 setup/setup_mode.py", file=sys.stderr)
        return 1

    if not args.manual and not acquire_lock():
        print("Setup mode already running.", file=sys.stderr)
        return 1

    atexit.register(cleanup)
    signal.signal(signal.SIGTERM, on_signal)
    signal.signal(signal.SIGINT, on_signal)

    stop_refresh_timer()

    try:
        # Wizard needs the radio even if config has wifi_enabled=false.
        set_wifi_radio(True)
        ssid, password, portal_url = start_hotspot()
        print(f"Hotspot: {ssid}  password: {password}")
        print(f"Portal:  {portal_url}")
        show_epaper(ssid, portal_url, password=password)
        run_server(host="0.0.0.0", port=args.port)
    finally:
        cleanup()
        _restart_daily_unless_finishing()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
