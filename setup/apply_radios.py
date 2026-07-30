#!/usr/bin/env python3
"""Apply Wi-Fi / Bluetooth on/off from config.json (boot or manual)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

SETUP_DIR = Path(__file__).resolve().parent
REPO_ROOT = SETUP_DIR.parent
sys.path.insert(0, str(SETUP_DIR))

from network import apply_radios_from_config  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Apply radio settings from config.json")
    parser.add_argument("--config", default=str(REPO_ROOT / "config.json"))
    args = parser.parse_args()
    path = Path(args.config)
    if not path.is_file():
        print(f"No config: {path}", file=sys.stderr)
        return 1
    cfg = json.loads(path.read_text(encoding="utf-8-sig"))
    for line in apply_radios_from_config(cfg):
        print(line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
