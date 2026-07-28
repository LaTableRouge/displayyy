#!/usr/bin/env python3
"""Patch Period_Time.c wake times from config.json (or --test-in-minutes)."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from pathlib import Path


DEFAULT_PERIOD_TIME_C = Path.home() / "Power-Management-HAT-B" / "examples" / "Period_Time.c"

SET_TIME_RE = re.compile(
    r"static\s+datetime_t\s+Set_Time\s*=\s*\{[^}]*\}\s*;",
    re.MULTILINE | re.DOTALL,
)
POWER_ON_RE = re.compile(
    r"static\s+datetime_t\s+Power_On_Time\s*=\s*\{[^}]*\}\s*;",
    re.MULTILINE | re.DOTALL,
)
POWER_OFF_RE = re.compile(
    r"static\s+datetime_t\s+Power_Off_Time\s*=\s*\{[^}]*\}\s*;",
    re.MULTILINE | re.DOTALL,
)


def parse_at(at: str) -> tuple[int, int, int]:
    parts = at.strip().split(":")
    hour = int(parts[0]) if parts else 0
    minute = int(parts[1]) if len(parts) > 1 else 0
    second = int(parts[2]) if len(parts) > 2 else 0
    return hour, minute, second


def waveshare_dotw(day: dt.date) -> int:
    # Waveshare demo: 0=Sunday … 6=Saturday
    return (day.weekday() + 1) % 7


def format_set_time(now: dt.datetime) -> str:
    return (
        "static datetime_t Set_Time = {\n"
        f"    .year = {now.year},\n"
        f"    .month = {now.month},\n"
        f"    .day = {now.day},\n"
        f"    .dotw = {waveshare_dotw(now.date())},\n"
        f"    .hour = {now.hour},\n"
        f"    .min = {now.minute},\n"
        f"    .sec = {now.second}}};"
    )


def format_power_time(name: str, when: dt.datetime) -> str:
    return (
        f"static datetime_t {name} = {{\n"
        f"    .hour = {when.hour},\n"
        f"    .min = {when.minute},\n"
        f"    .sec = {when.second}}};"
    )


def compute_times(
    at: str,
    now: dt.datetime,
    *,
    test_in_minutes: int | None,
    off_minutes_after: int,
    wake_early_seconds: int,
) -> tuple[dt.datetime, dt.datetime, str]:
    if test_in_minutes is not None:
        wake = now + dt.timedelta(minutes=test_in_minutes)
        mode = f"TEST: wake in {test_in_minutes} min"
    else:
        on_h, on_m, on_s = parse_at(at)
        wake = (
            dt.datetime.combine(dt.date.today(), dt.time(on_h, on_m, on_s))
            - dt.timedelta(seconds=wake_early_seconds)
        )
        mode = f"production refresh.at = {at}"
    off = wake + dt.timedelta(minutes=off_minutes_after)
    return wake, off, mode


def patch_period_time_c(source: str, now: dt.datetime, wake: dt.datetime, off: dt.datetime) -> str:
    replacements = (
        (SET_TIME_RE, format_set_time(now), "Set_Time"),
        (POWER_ON_RE, format_power_time("Power_On_Time", wake), "Power_On_Time"),
        (POWER_OFF_RE, format_power_time("Power_Off_Time", off), "Power_Off_Time"),
    )
    out = source
    for pattern, block, name in replacements:
        if not pattern.search(out):
            raise ValueError(f"Could not find `{name}` block in Period_Time.c")
        out = pattern.sub(block, out, count=1)
    return out


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Patch Period_Time.c from config.json (Power Management HAT B)."
    )
    parser.add_argument("--config", default="config.json", help="displayyy config path")
    parser.add_argument(
        "--period-time-c",
        default=str(DEFAULT_PERIOD_TIME_C),
        help=f"Path to Period_Time.c (default: {DEFAULT_PERIOD_TIME_C})",
    )
    parser.add_argument(
        "--print-only",
        action="store_true",
        help="Print the C blocks only; do not write Period_Time.c",
    )
    parser.add_argument(
        "--off-minutes-after",
        type=int,
        default=15,
        help="Power_Off_Time = Power_On + this many minutes (safety cut if Pi hangs)",
    )
    parser.add_argument(
        "--wake-early-seconds",
        type=int,
        default=0,
        help="Wake the Pi this many seconds before refresh.at (0 = exact time)",
    )
    parser.add_argument(
        "--test-in-minutes",
        type=int,
        default=None,
        metavar="N",
        help="Test mode: wake in N minutes from now (ignores refresh.at for Power_On_Time)",
    )
    args = parser.parse_args()

    config_path = Path(args.config)
    if not config_path.is_file():
        print(f"Config not found: {config_path}", file=sys.stderr)
        return 1

    cfg = json.loads(config_path.read_text(encoding="utf-8-sig"))
    at = str(cfg.get("refresh", {}).get("at", "00:05"))
    now = dt.datetime.now()
    wake, off, mode = compute_times(
        at,
        now,
        test_in_minutes=args.test_in_minutes,
        off_minutes_after=args.off_minutes_after,
        wake_early_seconds=args.wake_early_seconds,
    )

    set_block = format_set_time(now)
    on_block = format_power_time("Power_On_Time", wake)
    off_block = format_power_time("Power_Off_Time", off)

    print(f"# {mode}")
    print(f"# Set_Time = {now.strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"# Power_On  = {wake.strftime('%H:%M:%S')}")
    print(f"# Power_Off = {off.strftime('%H:%M:%S')} (safety cut)")
    print()

    if args.print_only:
        print(set_block)
        print()
        print(on_block)
        print()
        print(off_block)
        return 0

    path = Path(args.period_time_c).expanduser()
    if not path.is_file():
        print(f"Period_Time.c not found: {path}", file=sys.stderr)
        print("Pass --period-time-c PATH or clone Power-Management-HAT-B under ~/", file=sys.stderr)
        return 1

    original = path.read_text(encoding="utf-8")
    try:
        patched = patch_period_time_c(original, now, wake, off)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    if patched == original:
        print(f"No change written ({path}) — already up to date?")
    else:
        path.write_text(patched, encoding="utf-8")
        print(f"Updated {path}")

    print()
    print("Next:")
    print("  cd ~/Power-Management-HAT-B/build && make -j1")
    print(
        "  openocd -f interface/raspberrypi-swd.cfg -f target/rp2040.cfg "
        '-c "program ./Power_Management_HAT.elf verify reset exit"'
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
