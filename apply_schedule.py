#!/usr/bin/env python3
import argparse
import json
import subprocess
from pathlib import Path


REFRESH_EVERY = ("minute", "hour", "day")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Write displayyy.timer from config.json refresh.every (minute|hour|day)."
    )
    parser.add_argument(
        "--config",
        default="config.json",
        help="Path to config JSON (default: ./config.json).",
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


def load_refresh_every(config_path: Path) -> str:
    every = "day"
    if config_path.is_file():
        with config_path.open("r", encoding="utf-8-sig") as f:
            cfg = json.load(f)
        every = str(cfg.get("refresh", {}).get("every", "day")).strip().lower()
    if every not in REFRESH_EVERY:
        raise ValueError(
            f"config.refresh.every must be one of {REFRESH_EVERY}, got {every!r}"
        )
    return every


def timer_calendar(every: str, at: str = "00:05") -> str:
    if every == "minute":
        return "minutely"
    if every == "hour":
        return "hourly"
    # day
    hour, minute = 0, 5
    parts = at.strip().split(":")
    if len(parts) >= 2:
        hour = int(parts[0])
        minute = int(parts[1])
    return f"*-*-* {hour:02d}:{minute:02d}:00"


def build_timer(every: str, at: str = "00:05") -> str:
    calendar = timer_calendar(every, at)
    labels = {"minute": "every minute", "hour": "every hour", "day": f"daily at {at}"}
    label = labels[every]
    return f"""[Unit]
Description=Run Displayyy refresh ({label})

[Timer]
OnBootSec=2min
OnCalendar={calendar}
Persistent=true
Unit=displayyy.service

[Install]
WantedBy=timers.target
"""


def main() -> int:
    args = parse_args()
    config_path = Path(args.config)
    if not config_path.is_absolute():
        config_path = Path.cwd() / config_path

    every = load_refresh_every(config_path)
    at = "00:05"
    if config_path.is_file():
        with config_path.open("r", encoding="utf-8-sig") as f:
            cfg = json.load(f)
        at = str(cfg.get("refresh", {}).get("at", "00:05")).strip() or "00:05"

    timer_text = build_timer(every, at)
    timer_path = Path(args.timer_path)
    timer_path.write_text(timer_text, encoding="utf-8")
    calendar = timer_calendar(every, at)
    print(f"Wrote timer: {timer_path} (refresh.every={every}, OnCalendar={calendar}, OnBootSec=2min)")

    if args.restart:
        subprocess.run(["systemctl", "daemon-reload"], check=True)
        subprocess.run(["systemctl", "enable", "--now", "displayyy.timer"], check=True)
        subprocess.run(["systemctl", "restart", "displayyy.timer"], check=True)
        print("systemd timer reloaded and restarted.")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
