"""Battery voltage from Waveshare Power Management HAT (B) RP2040 UART telemetry.

Button_Ctr / Period_Time firmware prints every ~1.5 s, e.g.:
  Vin_Voltage(V) : 3.85
"""

import contextlib
import re
import time
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Optional

VIN_RE = re.compile(r"Vin_Voltage\(V\)\s*:\s*([\d.]+)", re.IGNORECASE)

DEFAULT_DEVICES: Sequence[str] = ("/dev/serial0", "/dev/ttyAMA0", "/dev/ttyS0")


@dataclass(frozen=True)
class BatteryStatus:
    """absent = no cell / Vin too low; usb = external power; low/ok = on battery."""

    state: str
    percent: Optional[int] = None
    voltage_v: Optional[float] = None


def voltage_to_percent(
    voltage_v: float,
    voltage_min: float,
    voltage_max: float,
) -> int:
    if voltage_max <= voltage_min:
        return 0
    pct = (voltage_v - voltage_min) / (voltage_max - voltage_min) * 100.0
    pct = max(0.0, min(100.0, pct))
    return int(round(pct))


def classify_voltage(
    voltage_v: Optional[float],
    voltage_min: float = 3.3,
    voltage_max: float = 4.2,
    usb_voltage_threshold: float = 4.5,
    voltage_absent_max: float = 3.0,
    low_threshold_percent: int = 20,
) -> BatteryStatus:
    if voltage_v is None:
        return BatteryStatus("unknown")
    if voltage_v >= usb_voltage_threshold:
        return BatteryStatus("usb", percent=100, voltage_v=voltage_v)
    if voltage_v < voltage_absent_max:
        return BatteryStatus("absent", voltage_v=voltage_v)
    pct = voltage_to_percent(voltage_v, voltage_min, voltage_max)
    if pct <= low_threshold_percent:
        return BatteryStatus("low", percent=pct, voltage_v=voltage_v)
    return BatteryStatus("ok", percent=pct, voltage_v=voltage_v)


def read_vin_voltage_v(
    device: Optional[str] = None,
    baud: int = 115200,
    timeout_seconds: float = 4.0,
) -> Optional[float]:
    try:
        import serial
    except ImportError:
        return None

    devices = (device,) if device else DEFAULT_DEVICES
    deadline = time.monotonic() + timeout_seconds

    for path in devices:
        if path is None:
            continue
        try:
            ser = serial.Serial(path, baud, timeout=0.4)
        except Exception:
            continue
        try:
            while time.monotonic() < deadline:
                try:
                    line = ser.readline().decode("utf-8", errors="ignore")
                except Exception:
                    break
                match = VIN_RE.search(line)
                if match:
                    return float(match.group(1))
        finally:
            with contextlib.suppress(Exception):
                ser.close()

    return None


def read_battery_status(
    device: Optional[str] = None,
    baud: int = 115200,
    timeout_seconds: float = 4.0,
    voltage_min: float = 3.3,
    voltage_max: float = 4.2,
    usb_voltage_threshold: float = 4.5,
    voltage_absent_max: float = 3.0,
    low_threshold_percent: int = 20,
) -> BatteryStatus:
    voltage = read_vin_voltage_v(
        device=device,
        baud=baud,
        timeout_seconds=timeout_seconds,
    )
    return classify_voltage(
        voltage,
        voltage_min=voltage_min,
        voltage_max=voltage_max,
        usb_voltage_threshold=usb_voltage_threshold,
        voltage_absent_max=voltage_absent_max,
        low_threshold_percent=low_threshold_percent,
    )
