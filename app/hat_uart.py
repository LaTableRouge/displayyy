"""Battery voltage from Waveshare Power Management HAT (B) RP2040 UART telemetry.

Button_Ctr / Period_Time firmware prints every ~1.5 s, e.g.:
  Vin_Voltage(V) : 3.85

``displayyy-setup-button.service`` often holds ``/dev/serial0``; readers pause it
briefly so Vin / Vout lines can be parsed.
"""

from __future__ import annotations

import contextlib
import re
import subprocess
import time
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from typing import Optional

VIN_RE = re.compile(r"Vin_Voltage\(V\)\s*:\s*(-?[\d.]+)", re.IGNORECASE)
VOUT_CURRENT_RE = re.compile(r"Vout_Current\(MA\)\s*:\s*(-?[\d.]+)", re.IGNORECASE)

DEFAULT_DEVICES: Sequence[str] = ("/dev/serial0", "/dev/ttyAMA0", "/dev/ttyS0")
BUTTON_LISTENER_UNIT = "displayyy-setup-button.service"


@dataclass(frozen=True)
class HatTelemetry:
    vin_voltage_v: Optional[float] = None
    vout_current_ma: Optional[float] = None


@dataclass(frozen=True)
class BatteryStatus:
    """absent = no cell / Vin too low; usb = external power; low/ok = on battery."""

    state: str
    percent: Optional[int] = None
    voltage_v: Optional[float] = None
    current_ma: Optional[float] = None


def pause_button_listener() -> None:
    subprocess.run(
        ["systemctl", "stop", BUTTON_LISTENER_UNIT],
        check=False,
        capture_output=True,
    )


def resume_button_listener() -> None:
    subprocess.run(
        ["systemctl", "start", BUTTON_LISTENER_UNIT],
        check=False,
        capture_output=True,
    )


@contextlib.contextmanager
def hat_uart_exclusive() -> Iterator[None]:
    """Stop the setup-button UART poller for exclusive serial access."""
    pause_button_listener()
    try:
        yield
    finally:
        resume_button_listener()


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
    current_ma: Optional[float] = None,
) -> BatteryStatus:
    if voltage_v is None:
        return BatteryStatus("unknown")
    if voltage_v >= usb_voltage_threshold:
        return BatteryStatus("usb", percent=100, voltage_v=voltage_v, current_ma=current_ma)
    if voltage_v < voltage_absent_max:
        return BatteryStatus("absent", voltage_v=voltage_v, current_ma=current_ma)
    pct = voltage_to_percent(voltage_v, voltage_min, voltage_max)
    if pct <= low_threshold_percent:
        return BatteryStatus("low", percent=pct, voltage_v=voltage_v, current_ma=current_ma)
    return BatteryStatus("ok", percent=pct, voltage_v=voltage_v, current_ma=current_ma)


def _read_hat_telemetry_unlocked(
    device: Optional[str] = None,
    baud: int = 115200,
    timeout_seconds: float = 4.0,
) -> HatTelemetry:
    try:
        import serial
    except ImportError:
        return HatTelemetry()

    devices = (device,) if device else DEFAULT_DEVICES
    deadline = time.monotonic() + timeout_seconds
    vin: Optional[float] = None
    current_ma: Optional[float] = None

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
                vin_match = VIN_RE.search(line)
                if vin_match:
                    vin = float(vin_match.group(1))
                current_match = VOUT_CURRENT_RE.search(line)
                if current_match:
                    current_ma = float(current_match.group(1))
                if vin is not None and current_ma is not None:
                    return HatTelemetry(vin_voltage_v=vin, vout_current_ma=current_ma)
        finally:
            with contextlib.suppress(Exception):
                ser.close()
        if vin is not None:
            return HatTelemetry(vin_voltage_v=vin, vout_current_ma=current_ma)

    return HatTelemetry(vin_voltage_v=vin, vout_current_ma=current_ma)


def read_hat_telemetry(
    device: Optional[str] = None,
    baud: int = 115200,
    timeout_seconds: float = 4.0,
    *,
    claim_serial: bool = True,
) -> HatTelemetry:
    """Read Vin / Vout from HAT UART.

    ``claim_serial`` (default True) stops ``displayyy-setup-button`` for the
    duration of the read so the port is free.
    """
    if claim_serial:
        with hat_uart_exclusive():
            return _read_hat_telemetry_unlocked(
                device=device,
                baud=baud,
                timeout_seconds=timeout_seconds,
            )
    return _read_hat_telemetry_unlocked(
        device=device,
        baud=baud,
        timeout_seconds=timeout_seconds,
    )


def read_battery_status(
    device: Optional[str] = None,
    baud: int = 115200,
    timeout_seconds: float = 4.0,
    voltage_min: float = 3.3,
    voltage_max: float = 4.2,
    usb_voltage_threshold: float = 4.5,
    voltage_absent_max: float = 3.0,
    low_threshold_percent: int = 20,
    *,
    claim_serial: bool = True,
) -> BatteryStatus:
    telemetry = read_hat_telemetry(
        device=device,
        baud=baud,
        timeout_seconds=timeout_seconds,
        claim_serial=claim_serial,
    )
    return classify_voltage(
        telemetry.vin_voltage_v,
        voltage_min=voltage_min,
        voltage_max=voltage_max,
        usb_voltage_threshold=usb_voltage_threshold,
        voltage_absent_max=voltage_absent_max,
        low_threshold_percent=low_threshold_percent,
        current_ma=telemetry.vout_current_ma,
    )
