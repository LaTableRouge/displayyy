"""Battery history, drain forecast, and e-paper display hints."""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Any, Optional

from hat_uart import BatteryStatus


@dataclass(frozen=True)
class BatteryDisplay:
    """What to draw in the top-right battery area."""

    show: bool
    icon: str  # absent | low | charging | full
    label: Optional[str] = None  # e.g. "~2 j", "Charge", "Plein"
    days_left: Optional[float] = None


def _battery_cfg(cfg: dict) -> dict:
    return cfg.get("battery") or {}


def _parse_sample_at(raw: str) -> Optional[dt.datetime]:
    for fmt in ("%Y-%m-%dT%H:%M", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d"):
        try:
            return dt.datetime.strptime(raw, fmt)
        except ValueError:
            continue
    return None


def record_battery_sample(
    history: dict,
    *,
    when: dt.datetime,
    status: BatteryStatus,
    power: str,
) -> None:
    """Append a refresh sample and update last known cell level."""
    block = history.setdefault("battery", {})
    samples: list = block.setdefault("samples", [])

    sample = {
        "at": when.strftime("%Y-%m-%dT%H:%M"),
        "state": status.state,
        "percent": status.percent,
        "voltage_v": status.voltage_v,
        "current_ma": status.current_ma,
        "power": power,
    }
    samples.append(sample)

    max_samples = 30
    if len(samples) > max_samples:
        block["samples"] = samples[-max_samples:]

    if power == "battery" and status.percent is not None and status.state not in ("absent", "unknown"):
        block["last_cell_percent"] = int(status.percent)
        if status.voltage_v is not None:
            block["last_cell_voltage"] = round(float(status.voltage_v), 3)

    if power == "usb":
        if not block.get("usb_since"):
            block["usb_since"] = when.strftime("%Y-%m-%dT%H:%M")
    else:
        block.pop("usb_since", None)


def estimate_days_left(
    history: dict,
    cfg: dict,
    *,
    now: Optional[dt.datetime] = None,
) -> Optional[float]:
    """
    Rough days until reserve_percent from recent on-battery samples.
    Needs at least 2 battery-powered points with decreasing %.
    """
    bcfg = _battery_cfg(cfg)
    if not bcfg.get("forecast_enabled", True):
        return None

    reserve = int(bcfg.get("reserve_percent", bcfg.get("low_threshold_percent", 20)))
    max_samples = int(bcfg.get("forecast_samples", 7))
    block = history.get("battery") or {}
    samples = block.get("samples") or []

    points: list[tuple[dt.datetime, int]] = []
    for row in samples[-max_samples:]:
        if row.get("power") != "battery":
            continue
        pct = row.get("percent")
        at = _parse_sample_at(str(row.get("at", "")))
        if pct is None or at is None:
            continue
        points.append((at, int(pct)))

    if len(points) < 2:
        return None

    first_at, first_pct = points[0]
    last_at, last_pct = points[-1]
    elapsed_days = max((last_at - first_at).total_seconds() / 86400.0, 1 / 24)
    drop = first_pct - last_pct
    if drop <= 0:
        return None

    rate = drop / elapsed_days
    if rate <= 0:
        return None

    remaining = last_pct - reserve
    if remaining <= 0:
        return 0.0
    return remaining / rate


def _usb_display(
    history: dict,
    cfg: dict,
    *,
    now: dt.datetime,
) -> BatteryDisplay:
    bcfg = _battery_cfg(cfg)
    block = history.get("battery") or {}
    last_pct = block.get("last_cell_percent")
    full_pct = int(bcfg.get("full_percent", 95))
    charge_hours = float(bcfg.get("usb_charge_hours", 6))

    if last_pct is not None and int(last_pct) >= full_pct:
        return BatteryDisplay(show=True, icon="full", label="Plein")

    usb_since_raw = block.get("usb_since")
    usb_since = _parse_sample_at(str(usb_since_raw)) if usb_since_raw else None
    if usb_since is not None:
        hours = (now - usb_since).total_seconds() / 3600.0
        if hours >= charge_hours:
            block["last_cell_percent"] = 100
            return BatteryDisplay(show=True, icon="full", label="Plein")

    usb_samples = [s for s in (block.get("samples") or []) if s.get("power") == "usb"]
    if len(usb_samples) >= 2:
        block["last_cell_percent"] = 100
        return BatteryDisplay(show=True, icon="full", label="Plein")

    return BatteryDisplay(show=True, icon="charging", label="Charge")


def resolve_battery_display(
    cfg: dict,
    status: BatteryStatus,
    history: dict,
    *,
    now: Optional[dt.datetime] = None,
) -> BatteryDisplay:
    """Decide icon + short label for this refresh."""
    when = now or dt.datetime.now()
    bcfg = _battery_cfg(cfg)
    power = "usb" if status.state == "usb" else "battery"

    if status.state == "absent":
        if bcfg.get("show_absent_icon", True):
            return BatteryDisplay(show=True, icon="absent", label=None)
        return BatteryDisplay(show=False, icon="absent")

    if power == "usb" and bcfg.get("show_usb_status", True):
        return _usb_display(history, cfg, now=when)

    if power != "battery" or status.percent is None:
        return BatteryDisplay(show=False, icon="low")

    warn_pct = int(bcfg.get("warn_percent", 30))
    warn_days = float(bcfg.get("warn_days_left", 2))
    low_pct = int(bcfg.get("low_threshold_percent", 20))
    days_left = estimate_days_left(history, cfg, now=when)

    show = False
    label: Optional[str] = None

    if status.state == "low" or status.percent <= low_pct:
        show = True
    elif status.percent <= warn_pct:
        show = True
    elif days_left is not None and days_left <= warn_days:
        show = True
        days_rounded = max(1, int(round(days_left)))
        label = f"~{days_rounded} j"

    if show and label is None and days_left is not None and days_left <= warn_days:
        days_rounded = max(1, int(round(days_left)))
        label = f"~{days_rounded} j"

    return BatteryDisplay(show=show, icon="low", label=label, days_left=days_left)


def usb_is_charging(display: BatteryDisplay) -> bool:
    return display.icon == "charging"


def usb_is_full(display: BatteryDisplay) -> bool:
    return display.icon == "full"


def should_wait_for_usb_full(cfg: dict, status: BatteryStatus, display: BatteryDisplay) -> bool:
    """Stay up and poll until Plein when plugged in and still charging."""
    bcfg = _battery_cfg(cfg)
    if not bcfg.get("refresh_when_usb_full", True):
        return False
    if not bcfg.get("skip_shutdown_while_usb_charging", True):
        return False
    if status.state != "usb":
        return False
    return usb_is_charging(display)
