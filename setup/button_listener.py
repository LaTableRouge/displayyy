#!/usr/bin/env python3
"""Listen on HAT UART for short PWR press → start setup mode."""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

SETUP_TRIGGER = "DISPLAYYY_SETUP"
DEFAULT_DEVICE = "/dev/serial0"
DEBOUNCE_SECONDS = 8
# Must match app/hat_uart.py UART_PAUSE_FLAG
UART_PAUSE_FLAG = Path("/tmp/displayyy-uart-pause")


def uart_paused() -> bool:
    return UART_PAUSE_FLAG.exists()


def poll_serial(device: str, baud: int, window_seconds: float = 2.5) -> bool:
    import serial

    with serial.Serial(device, baud, timeout=0.5) as ser:
        deadline = time.time() + window_seconds
        while time.time() < deadline:
            if uart_paused():
                return False
            raw = ser.readline()
            if not raw:
                continue
            line = raw.decode("utf-8", errors="ignore").strip()
            if line:
                print(line, flush=True)
            if SETUP_TRIGGER in line:
                return True
    return False


def start_setup() -> None:
    subprocess.run(["systemctl", "start", "displayyy-setup.service"], check=False)


def main() -> int:
    import argparse

    parser = argparse.ArgumentParser(
        description="HAT button → setup mode (needs hat/patch_setup_button.py)."
    )
    parser.add_argument("--device", default=DEFAULT_DEVICE)
    parser.add_argument("--baud", type=int, default=115200)
    args = parser.parse_args()

    print(f"Polling {args.device} for {SETUP_TRIGGER!r} (short PWR press)…", flush=True)
    last_trigger = 0.0

    while True:
        try:
            if uart_paused():
                time.sleep(0.3)
                continue
            if poll_serial(args.device, args.baud):
                now = time.time()
                if now - last_trigger >= DEBOUNCE_SECONDS:
                    last_trigger = now
                    print("Setup trigger — starting displayyy-setup.service", flush=True)
                    start_setup()
        except Exception as exc:
            print(f"Serial error: {exc}; retry in 5s", file=sys.stderr, flush=True)
            time.sleep(5)
        time.sleep(0.3)


if __name__ == "__main__":
    raise SystemExit(main())
