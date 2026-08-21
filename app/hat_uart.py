"""Battery voltage from Waveshare Power Management HAT (B) RP2040 UART telemetry.

Button_Ctr / Period_Time firmware prints every ~1.5 s, e.g.:
  Vin_Voltage(V) : 3.85

``displayyy-setup-button.service`` polls the same UART. Readers set a pause flag
so the listener releases the port (no root / systemctl required).
"""

from __future__ import annotations

import contextlib
import re
import time
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path

VIN_RE = re.compile(r"Vin_Voltage\(V\)\s*:\s*(-?[\d.]+)", re.IGNORECASE)
VOUT_CURRENT_RE = re.compile(r"Vout_Current\(MA\)\s*:\s*(-?[\d.]+)", re.IGNORECASE)

DEFAULT_DEVICES: Sequence[str] = ("/dev/serial0", "/dev/ttyAMA0", "/dev/ttyS0")
# Shared with setup/button_listener.py — writable by user admin, no sudo.
UART_PAUSE_FLAG = Path("/tmp/displayyy-uart-pause")


@dataclass(frozen=True)
class HatTelemetry:
    vin_voltage_v: float | None = None
    vout_current_ma: float | None = None


@dataclass(frozen=True)
class BatteryStatus:
    """absent = no cell / Vin too low; usb = external power; low/ok = on battery."""

    state: str
    percent: int | None = None
    voltage_v: float | None = None
    current_ma: float | None = None


def uart_pause_requested() -> bool:
    return UART_PAUSE_FLAG.exists()


@contextlib.contextmanager
def hat_uart_exclusive() -> Iterator[None]:
    """Ask the setup-button poller to release the serial port."""
    try:
        UART_PAUSE_FLAG.write_text("1", encoding="utf-8")
    except OSError:
        pass
    # Listener poll window ≤ ~2.5 s — wait for it to see the flag and close.
    time.sleep(0.8)
    try:
        yield
    finally:
        with contextlib.suppress(OSError):
            UART_PAUSE_FLAG.unlink(missing_ok=True)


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
    voltage_v: float | None,
    voltage_min: float = 3.3,
    voltage_max: float = 4.2,
    usb_voltage_threshold: float = 4.5,
    voltage_absent_max: float = 3.0,
    low_threshold_percent: int = 20,
    current_ma: float | None = None,
) -> BatteryStatus:
    if voltage_v is None:
        return BatteryStatus("unknown")
    if voltage_v >= usb_voltage_threshold:
        # USB rail ~5 V — not a cell %. Leave percent unset.
        return BatteryStatus("usb", percent=None, voltage_v=voltage_v, current_ma=current_ma)
    if voltage_v < voltage_absent_max:
        return BatteryStatus("absent", voltage_v=voltage_v, current_ma=current_ma)
    pct = voltage_to_percent(voltage_v, voltage_min, voltage_max)
    if pct <= low_threshold_percent:
        return BatteryStatus("low", percent=pct, voltage_v=voltage_v, current_ma=current_ma)
    return BatteryStatus("ok", percent=pct, voltage_v=voltage_v, current_ma=current_ma)


def _read_hat_telemetry_unlocked(
    device: str | None = None,
    baud: int = 115200,
    timeout_seconds: float = 4.0,
) -> HatTelemetry:
    try:
        import serial
    except ImportError:
        return HatTelemetry()

    devices = (device,) if device else DEFAULT_DEVICES
    deadline = time.monotonic() + timeout_seconds
    vin: float | None = None
    current_ma: float | None = None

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
    device: str | None = None,
    baud: int = 115200,
    timeout_seconds: float = 4.0,
    *,
    claim_serial: bool = True,
) -> HatTelemetry:
    """Read Vin / Vout from HAT UART.

    ``claim_serial`` (default True) pauses ``displayyy-setup-button`` via a
    flag file so the port is free (works as user ``admin``, no sudo).
    """
    if claim_serial:
        with hat_uart_exclusive():
            last = HatTelemetry()
            for _ in range(4):
                last = _read_hat_telemetry_unlocked(
                    device=device,
                    baud=baud,
                    timeout_seconds=min(timeout_seconds, 2.0),
                )
                if last.vin_voltage_v is not None:
                    return last
                time.sleep(0.4)
            return last
    return _read_hat_telemetry_unlocked(
        device=device,
        baud=baud,
        timeout_seconds=timeout_seconds,
    )


def read_battery_status(
    device: str | None = None,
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
