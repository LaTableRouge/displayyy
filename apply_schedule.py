#!/usr/bin/env python3
import argparse
import subprocess
from pathlib import Path


# Daily at 00:05 local time + once shortly after boot.
# Content picks use calendar date in render_daily.py; this only controls when the screen refreshes.
TIMER_TEMPLATE = """[Unit]
Description=Run Displayyy refresh daily at 00:05

[Timer]
OnBootSec=2min
OnCalendar=*-*-* 00:05:00
Persistent=true
Unit=displayyy.service

[Install]
WantedBy=timers.target
"""


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Write displayyy.timer (daily at 00:05 + shortly after boot)."
    )
    parser.add_argument(
        "--timer-path",
        default="/etc/systemd/system/displayyy.timer",
        help="Destination path for displayyy.timer",
    )
    parser.add_argument(
        "--restart",
        action="store_true",
        help="Run systemctl daemon-reload and restart displayyy.timer after writing.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    timer_path = Path(args.timer_path)
    timer_path.write_text(TIMER_TEMPLATE, encoding="utf-8")
    print(f"Wrote timer: {timer_path} (OnCalendar=*-*-* 00:05:00, OnBootSec=2min)")

    if args.restart:
        subprocess.run(["systemctl", "daemon-reload"], check=True)
        subprocess.run(["systemctl", "enable", "--now", "displayyy.timer"], check=True)
        subprocess.run(["systemctl", "restart", "displayyy.timer"], check=True)
        print("systemd timer reloaded and restarted.")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
