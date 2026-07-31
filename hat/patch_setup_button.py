#!/usr/bin/env python3
"""Patch HAT firmware: short PWR press sends DISPLAYYY_SETUP on UART."""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

DEFAULT_LIB = (
    Path.home()
    / "Power-Management-HAT-B"
    / "lib"
    / "Power_Management_Lib"
    / "Power_Management_Lib.c"
)

MARKER = "/* displayyy: setup on short PWR press */"
OLD_BLOCK = """            else
            {
                // User Program
                power_all_state.Change_State = true;
            }"""

NEW_BLOCK = """            else
            {
                // User Program
                power_all_state.Change_State = true;
#if 1 /* displayyy: setup on short PWR press */
                printf("DISPLAYYY_SETUP\\r\\n");
#endif
            }"""


def patch(lib_path: Path) -> bool:
    text = lib_path.read_text(encoding="utf-8")
    if MARKER in text or "DISPLAYYY_SETUP" in text:
        print(f"Already patched: {lib_path}")
        return False
    if OLD_BLOCK not in text:
        # Fallback: looser match inside Power_Ctrl_By_Button
        pattern = re.compile(
            r"(// User Program\s+power_all_state\.Change_State = true;)",
            re.MULTILINE,
        )
        if not pattern.search(text):
            raise ValueError(f"Could not find short-press block in {lib_path}")
        new_text = pattern.sub(
            r"\1\n#if 1 /* displayyy: setup on short PWR press */\n"
            r'                printf("DISPLAYYY_SETUP\\r\\n");\n#endif',
            text,
            count=1,
        )
    else:
        new_text = text.replace(OLD_BLOCK, NEW_BLOCK, 1)
    lib_path.write_text(new_text, encoding="utf-8")
    print(f"Patched {lib_path}")
    return True


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Short HAT PWR press → UART DISPLAYYY_SETUP (Pi starts captive portal)."
    )
    parser.add_argument(
        "--lib-c",
        default=str(DEFAULT_LIB),
        help=f"Path to Power_Management_Lib.c (default: {DEFAULT_LIB})",
    )
    args = parser.parse_args()
    path = Path(args.lib_c).expanduser()
    if not path.is_file():
        print(f"Not found: {path}", file=sys.stderr)
        return 1
    try:
        patch(path)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print()
    print("Rebuild + flash HAT firmware, then enable displayyy-setup-button.service")
    print("  cd ~/Power-Management-HAT-B/build && make -j1")
    print(
        "  openocd -f interface/raspberrypi-swd.cfg -f target/rp2040.cfg "
        '-c "program ./Power_Management_HAT.elf verify reset exit"'
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
