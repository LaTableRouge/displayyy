#!/usr/bin/env python3
"""Patch Waveshare Period_Time so HAT cuts 5V soon after the Pi shuts down.

Without this, Period_Time only cuts at Power_Off_Time (e.g. 00:20). A daytime
`shutdown` leaves the display HAT powered for hours.

Requires waveshare-shutdown / StatusDetection.py (BCM 21 HIGH while Linux runs).
See root README Step A.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

DEFAULT_EXAMPLES_H = Path.home() / "Power-Management-HAT-B" / "examples" / "examples.h"
DEFAULT_PERIOD_TIME_C = Path.home() / "Power-Management-HAT-B" / "examples" / "Period_Time.c"

# Inserted into Period_Time.c Timer_Callback after Power_State_Get_All telemetry.
AUTO_CUT_MARKER = "/* displayyy: auto-cut when Pi offline */"
AUTO_CUT_BLOCK = """
#if 1 /* displayyy: auto-cut when Pi offline */
    {
        static uint8_t offline_ticks = 0;
        /* Running pin low = Pi halted; wait ~6s (4 x 1.5s) so boot can raise the pin. */
        if (Read_State.Power_State && (!Read_State.Running_State) && (!Read_State.Change_State))
        {
            offline_ticks++;
            if (offline_ticks >= 4)
            {
                Debug("Pi offline - cutting 5V.\\r\\n");
                Power_off();
                offline_ticks = 0;
            }
        }
        else
        {
            offline_ticks = 0;
        }
    }
#endif
"""


def enable_current_check(examples_h: Path, shutdown_current_ma: int) -> bool:
    text = examples_h.read_text(encoding="utf-8")
    new = re.sub(
        r"#define\s+USE_CURRENT_TO_CHECK_PI_STATUS\s+0",
        "#define USE_CURRENT_TO_CHECK_PI_STATUS 1",
        text,
        count=1,
    )
    changed = new != text
    if not changed:
        if "USE_CURRENT_TO_CHECK_PI_STATUS 1" not in text:
            raise ValueError(f"Could not find USE_CURRENT_TO_CHECK_PI_STATUS in {examples_h}")
        new = text
        print(f"Already enabled: {examples_h}")
    else:
        print(f"Enabled USE_CURRENT_TO_CHECK_PI_STATUS in {examples_h}")

    # Keep / set Shutdown_Current_Ma (Waveshare default 320).
    if re.search(r"#define\s+Shutdown_Current_Ma\s+\d+", new):
        updated = re.sub(
            r"#define\s+Shutdown_Current_Ma\s+\d+",
            f"#define Shutdown_Current_Ma {shutdown_current_ma}",
            new,
            count=1,
        )
        if updated != new:
            print(f"Set Shutdown_Current_Ma = {shutdown_current_ma}")
            new = updated
            changed = True
    elif "USE_CURRENT_TO_CHECK_PI_STATUS 1" in new and "Shutdown_Current_Ma" not in new:
        new = new.replace(
            "#define USE_CURRENT_TO_CHECK_PI_STATUS 1",
            "#define USE_CURRENT_TO_CHECK_PI_STATUS 1\n"
            f"#define Shutdown_Current_Ma {shutdown_current_ma}",
            1,
        )
        print(f"Added Shutdown_Current_Ma = {shutdown_current_ma}")
        changed = True

    if changed:
        examples_h.write_text(new, encoding="utf-8")
    return changed


def patch_period_time_auto_cut(period_c: Path) -> bool:
    text = period_c.read_text(encoding="utf-8")
    if AUTO_CUT_MARKER in text or "Pi offline - cutting 5V" in text:
        print(f"Auto-cut already present: {period_c}")
        return False

    # Insert after the Vin/Vout printf block, before the Waveshare #if USE_CURRENT block.
    anchor = re.search(
        r'printf\("Vout_Current\(MA\)\s*:\s*%\.2f\\r\\n",\s*Read_State\.Vout_Current\);\s*',
        text,
    )
    if not anchor:
        anchor = re.search(r"#if\s+USE_CURRENT_TO_CHECK_PI_STATUS", text)
        if not anchor:
            raise ValueError(f"Could not find insert point in {period_c}")
        insert_at = anchor.start()
    else:
        insert_at = anchor.end()

    patched = text[:insert_at] + "\n" + AUTO_CUT_BLOCK + "\n" + text[insert_at:]
    period_c.write_text(patched, encoding="utf-8")
    print(f"Patched auto-cut into {period_c}")
    return True


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Cut HAT 5V when Pi is offline (not only at Power_Off_Time)."
    )
    parser.add_argument(
        "--examples-h",
        default=str(DEFAULT_EXAMPLES_H),
        help="Path to examples.h",
    )
    parser.add_argument(
        "--period-time-c",
        default=str(DEFAULT_PERIOD_TIME_C),
        help="Path to Period_Time.c",
    )
    parser.add_argument(
        "--skip-current-check",
        action="store_true",
        help="Do not enable USE_CURRENT_TO_CHECK_PI_STATUS (GPIO Running pin only)",
    )
    parser.add_argument(
        "--shutdown-current-ma",
        type=int,
        default=320,
        help="INA219 threshold below which Pi is considered halted (default 320)",
    )
    args = parser.parse_args()

    examples_h = Path(args.examples_h).expanduser()
    period_c = Path(args.period_time_c).expanduser()
    if not period_c.is_file():
        print(f"Not found: {period_c}", file=sys.stderr)
        return 1

    try:
        if not args.skip_current_check:
            if not examples_h.is_file():
                print(f"Not found (skip current check): {examples_h}", file=sys.stderr)
            else:
                enable_current_check(examples_h, args.shutdown_current_ma)
        patch_period_time_auto_cut(period_c)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    print()
    print("Prerequisite: waveshare-shutdown.service (StatusDetection.py keeps BCM 21 HIGH).")
    print("  systemctl is-active waveshare-shutdown.service")
    print()
    print("Next (Pi PWR IN plugged in):")
    print("  cd ~/displayyy && python3 hat/hat_period_time_config.py --config config.json")
    print("  cd ~/Power-Management-HAT-B/build && make -j1")
    print(
        "  openocd -f interface/raspberrypi-swd.cfg -f target/rp2040.cfg "
        '-c "program ./Power_Management_HAT.elf verify reset exit"'
    )
    print("Then: unplug Pi PWR IN, sudo shutdown -h now — Power + screen LEDs dark ~6s after halt.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
