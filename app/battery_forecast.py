"""Battery history, drain forecast, and e-paper display hints."""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

from hat_uart import BatteryStatus
from i18n import format_days_left, locale_from_config


@dataclass(frozen=True)
class BatteryDisplay:
    """What to draw in the top-right battery area."""

    show: bool
    icon: str  # absent | low | charging | full
    label: str | None = None  # e.g. "~2d" (USB states: icon only)
    days_left: float | None = None


def _battery_cfg(cfg: dict) -> dict:
    return cfg.get("battery") or {}


def _parse_sample_at(raw: str) -> dt.datetime | None:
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

    if (
        power == "battery"
        and status.percent is not None
        and status.state not in ("absent", "unknown")
    ):
        block["last_cell_percent"] = int(status.percent)
        if status.voltage_v is not None:
            block["last_cell_voltage"] = round(float(status.voltage_v), 3)

    if power == "usb":
        if not block.get("usb_since"):
            block["usb_since"] = when.strftime("%Y-%m-%dT%H:%M")
    else:
        block.pop("usb_since", None)


def _battery_points(history: dict, max_samples: int) -> list[tuple[dt.datetime, int]]:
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
    return points


def _split_drain_streaks(
    points: list[tuple[dt.datetime, int]],
    *,
    charge_jump_percent: int,
) -> list[list[tuple[dt.datetime, int]]]:
    """Split history at USB-charge jumps (sudden % rise)."""
    if not points:
        return []
    streaks: list[list[tuple[dt.datetime, int]]] = [[points[0]]]
    for i in range(1, len(points)):
        prev_pct = points[i - 1][1]
        cur_point = points[i]
        if cur_point[1] > prev_pct + charge_jump_percent:
            streaks.append([cur_point])
        else:
            streaks[-1].append(cur_point)
    return streaks


def _days_left_from_streak(
    streak: list[tuple[dt.datetime, int]],
    *,
    reserve: int,
) -> float | None:
    if len(streak) < 2:
        return None
    first_at, first_pct = streak[0]
    last_at, last_pct = streak[-1]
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


def _days_left_from_rapid_drop(
    points: list[tuple[dt.datetime, int]],
    *,
    reserve: int,
    drop_percent: int,
    max_hours: float,
) -> float | None:
    """Warn when the last two samples fell sharply (e.g. 53 → 36 in one day)."""
    if len(points) < 2:
        return None
    prev_at, prev_pct = points[-2]
    last_at, last_pct = points[-1]
    hours = (last_at - prev_at).total_seconds() / 3600.0
    if hours <= 0 or hours > max_hours:
        return None
    drop = prev_pct - last_pct
    if drop < drop_percent:
        return None
    rate_per_day = drop / (hours / 24.0)
    if rate_per_day <= 0:
        return None
    remaining = last_pct - reserve
    if remaining <= 0:
        return 0.0
    return remaining / rate_per_day


def estimate_days_left(
    history: dict,
    cfg: dict,
    *,
    now: dt.datetime | None = None,
) -> float | None:
    """
    Days until reserve_percent from recent on-battery drain.

    Uses the latest post-charge streak only (ignores pre-charge samples that
    dilute the slope). Also considers a sharp drop between the last two samples.
    Returns the shorter (more pessimistic) estimate.
    """
    del now  # reserved for future time-aware logic
    bcfg = _battery_cfg(cfg)
    if not bcfg.get("forecast_enabled", True):
        return None

    reserve = int(bcfg.get("reserve_percent", bcfg.get("low_threshold_percent", 20)))
    max_samples = int(bcfg.get("forecast_samples", 7))
    charge_jump = int(bcfg.get("charge_jump_percent", 10))
    drop_pct = int(bcfg.get("warn_drop_percent_24h", 15))
    drop_hours = float(bcfg.get("warn_drop_hours", 36))

    points = _battery_points(history, max_samples)
    if len(points) < 2:
        return None

    streaks = _split_drain_streaks(points, charge_jump_percent=charge_jump)
    streak_estimate = _days_left_from_streak(streaks[-1], reserve=reserve)
    rapid_estimate = _days_left_from_rapid_drop(
        points,
        reserve=reserve,
        drop_percent=drop_pct,
        max_hours=drop_hours,
    )

    estimates = [e for e in (streak_estimate, rapid_estimate) if e is not None]
    if not estimates:
        return None
    return min(estimates)


def _usb_display(
    history: dict,
    cfg: dict,
    *,
    now: dt.datetime,
) -> BatteryDisplay:
    """USB icon: charging until usb_charge_hours, then full.

    HAT Vin on USB is ~5 V — not a cell %. Never infer full from percent,
    sample count, or last_cell_percent (those were poisoned by USB Vin).
    """
    bcfg = _battery_cfg(cfg)
    block = history.get("battery") or {}
    charge_hours = float(bcfg.get("usb_charge_hours", 6))

    usb_since_raw = block.get("usb_since")
    usb_since = _parse_sample_at(str(usb_since_raw)) if usb_since_raw else None
    if usb_since is not None:
        hours = (now - usb_since).total_seconds() / 3600.0
        if hours >= charge_hours:
            return BatteryDisplay(show=True, icon="full")

    return BatteryDisplay(show=True, icon="charging")


def resolve_battery_display(
    cfg: dict,
    status: BatteryStatus,
    history: dict,
    *,
    now: dt.datetime | None = None,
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

    warn_pct = int(bcfg.get("warn_percent", 40))
    warn_days = float(bcfg.get("warn_days_left", 2))
    low_pct = int(bcfg.get("low_threshold_percent", 20))
    days_left = estimate_days_left(history, cfg, now=when)

    show = (
        status.state == "low"
        or status.percent <= low_pct
        or status.percent <= warn_pct
        or (days_left is not None and days_left <= warn_days)
    )
    label: str | None = None
    if show and days_left is not None and days_left <= warn_days:
        label = format_days_left(max(1, int(round(days_left))), locale_from_config(cfg))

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
