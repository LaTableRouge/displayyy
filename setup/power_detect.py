"""Detect whether the Pi is powered via Pi PWR IN (safe for HAT SWD flash).

Sensors available from the HAT UART:
  - ``Vin_Voltage`` → battery / HAT-USB *input* present (not Pi PWR IN)
  - ``Vout_Current`` → current the HAT still pushes on its 5 V out

There is **no** dedicated “Pi PWR IN plugged” signal. We infer it when the HAT
stops supplying the Pi (current near 0 or negative — INA219 is bidirectional).

Battery + Pi PWR IN together often keeps ``Vout_Current`` high → auto-detect
fails; the wizard then offers a confirmation checkbox.
"""

from __future__ import annotations

import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "app"))

from hat_uart import read_hat_telemetry  # noqa: E402

# |Vout| below this → HAT is not powering the Pi → treat as Pi PWR IN.
HAT_SUPPLY_CURRENT_MAX_MA = 100.0
USB_VIN_MIN_V = 4.5
BATTERY_VIN_MIN_V = 3.0


@dataclass(frozen=True)
class PowerSource:
    pi_pwr_in: bool
    detail: str
    vout_current_ma: float | None = None
    vin_voltage_v: float | None = None
    battery_present: bool = False


def _pause_button_listener() -> None:
    subprocess.run(
        ["systemctl", "stop", "displayyy-setup-button.service"],
        check=False,
        capture_output=True,
    )


def _resume_button_listener() -> None:
    subprocess.run(
        ["systemctl", "start", "displayyy-setup-button.service"],
        check=False,
        capture_output=True,
    )


def _battery_present(vin: float | None) -> bool:
    if vin is None:
        return False
    return BATTERY_VIN_MIN_V <= vin < USB_VIN_MIN_V


def detect_power_source(*, timeout_seconds: float = 6.0) -> PowerSource:
    """Infer Pi PWR IN from HAT output current; note battery via Vin."""
    _pause_button_listener()
    samples: list[float] = []
    vin: float | None = None
    try:
        # Several UART frames — use the lowest |current| (brief dips with PWR IN).
        deadline_slices = max(2, int(timeout_seconds // 2))
        per = max(1.5, timeout_seconds / deadline_slices)
        for _ in range(deadline_slices):
            telem = read_hat_telemetry(timeout_seconds=per)
            if telem.vin_voltage_v is not None:
                vin = telem.vin_voltage_v
            if telem.vout_current_ma is not None:
                samples.append(float(telem.vout_current_ma))
    finally:
        _resume_button_listener()

    bat = _battery_present(vin)
    if not samples:
        return PowerSource(
            pi_pwr_in=False,
            detail="Courant illisible — confirmation manuelle possible.",
            vout_current_ma=None,
            vin_voltage_v=vin,
            battery_present=bat,
        )

    # Prefer the sample closest to zero (HAT not sourcing the Pi).
    ma = min(samples, key=lambda x: abs(x))
    # Negative = reverse / not supplying Pi from HAT → PWR IN side is feeding.
    pwr_in = abs(ma) < HAT_SUPPLY_CURRENT_MAX_MA or ma < 0.0

    if pwr_in:
        extra = " (batterie aussi présente)" if bat else ""
        detail = f"Pi PWR IN détecté{extra} (courant sortie {ma:.0f} mA)."
    elif bat:
        detail = (
            f"Batterie détectée, courant sortie encore élevé ({ma:.0f} mA) — "
            "Pi PWR IN non certain."
        )
    else:
        detail = f"Alimentation via le module d’alimentation ({ma:.0f} mA)."

    return PowerSource(
        pi_pwr_in=pwr_in,
        detail=detail,
        vout_current_ma=ma,
        vin_voltage_v=vin,
        battery_present=bat,
    )
