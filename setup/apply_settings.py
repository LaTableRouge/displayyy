"""Apply wizard settings to config.json, systemd, and Wi-Fi."""

from __future__ import annotations

import datetime as dt
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

from network import connect_wifi, set_system_datetime, set_timezone

_APP = Path(__file__).resolve().parents[1] / "app"
if str(_APP) not in sys.path:
    sys.path.insert(0, str(_APP))

from i18n import (  # noqa: E402
    apply_locale_to_display,
    default_intros,
    format_clock,
    locale_from_config,
    maybe_replace_builtin_intros,
    normalize_locale,
    t,
)


FONT_PRESETS: dict[str, dict[str, int]] = {
    "small": {"title_size": 56, "text_size_max": 42, "text_size_min": 28},
    "normal": {"title_size": 70, "text_size_max": 55, "text_size_min": 35},
    "large": {"title_size": 84, "text_size_max": 66, "text_size_min": 42},
}
FONT_PRESET_IDS = tuple(FONT_PRESETS.keys())
WARN_PERCENT_CHOICES = (30, 40, 50)


def load_config(path: Path) -> dict[str, Any]:
    if path.is_file():
        with path.open("r", encoding="utf-8-sig") as f:
            return json.load(f)
    return {}


def save_config(path: Path, cfg: dict[str, Any]) -> None:
    path.write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def detect_font_preset(cfg: dict[str, Any]) -> str:
    """Match config font sizes to a preset; default normal if custom."""
    font = cfg.get("font") or {}
    try:
        current = {
            "title_size": int(font.get("title_size", 70)),
            "text_size_max": int(font.get("text_size_max", 55)),
            "text_size_min": int(font.get("text_size_min", 35)),
        }
    except (TypeError, ValueError):
        return "normal"
    for name, sizes in FONT_PRESETS.items():
        if current == sizes:
            return name
    return "normal"


def apply_font_preset(cfg: dict[str, Any], preset: str) -> None:
    name = preset if preset in FONT_PRESETS else "normal"
    cfg.setdefault("font", {}).update(FONT_PRESETS[name])


def merge_wizard_into_config(
    cfg: dict[str, Any],
    *,
    timezone: str,
    refresh_every: str,
    refresh_at: str,
    show: dict[str, bool] | None = None,
    rotate: int = 0,
    background_enabled: bool | None = None,
    wifi_enabled: bool = True,
    bluetooth_enabled: bool = True,
    intro_options: list | None = None,
    locale: str | None = None,
    font_preset: str | None = None,
    shutdown_after_refresh: bool | None = None,
    warn_percent: int | None = None,
) -> dict[str, Any]:
    cfg.setdefault("refresh", {})
    cfg["refresh"]["every"] = refresh_every
    cfg["refresh"]["at"] = refresh_at
    cfg.setdefault("display", {}).setdefault("show", {})
    if show is not None:
        # Replace toggles for known keys; keep unrelated show keys if any.
        for key, enabled in show.items():
            cfg["display"]["show"][str(key)] = bool(enabled)
    rotate = int(rotate)
    cfg["display"]["rotate"] = rotate if rotate in (0, 180) else 0
    if background_enabled is not None:
        cfg.setdefault("background", {})
        cfg["background"]["enabled"] = bool(background_enabled)
    cfg.setdefault("setup", {})
    cfg["setup"]["timezone"] = timezone
    cfg["setup"]["wifi_enabled"] = wifi_enabled
    cfg["setup"]["bluetooth_enabled"] = bluetooth_enabled
    if locale is not None:
        loc = normalize_locale(locale)
        cfg["locale"] = loc
        apply_locale_to_display(cfg, loc)
    if intro_options is not None:
        loc = normalize_locale(locale or locale_from_config(cfg))
        cleaned = maybe_replace_builtin_intros(
            [str(x).strip() for x in intro_options if str(x).strip()],
            loc,
        )
        cfg["intro_options"] = cleaned
        cfg["intro"] = cleaned[0]
    if font_preset is not None:
        apply_font_preset(cfg, font_preset)
    if shutdown_after_refresh is not None:
        cfg.setdefault("power", {})
        cfg["power"]["shutdown_after_refresh"] = bool(shutdown_after_refresh)
    if warn_percent is not None:
        try:
            pct = int(warn_percent)
        except (TypeError, ValueError):
            pct = 40
        if pct not in WARN_PERCENT_CHOICES:
            pct = 40
        cfg.setdefault("battery", {})
        cfg["battery"]["warn_percent"] = pct
    return cfg


def apply_all(
    repo_root: Path,
    wizard: dict[str, Any],
    *,
    connect_wifi_now: bool = True,
    flash_firmware: bool = True,
) -> list[str]:
    """Apply settings. Returns log lines.

    ``flash_firmware``: build+OpenOCD when wake/time was editable. Callers that
    must refresh the e-paper first (wizard finish) pass False and flash later.
    """
    log: list[str] = []
    config_path = repo_root / "config.json"

    show_map = wizard.get("show")
    if not isinstance(show_map, dict):
        # Legacy wizard fields
        show_map = {
            "albums": bool(wizard.get("show_albums", True)),
            "tracks": bool(wizard.get("show_tracks", True)),
            "movies": bool(wizard.get("show_movies", True)),
            "shows": bool(wizard.get("show_shows", True)),
        }

    try:
        warn_pct = int(wizard.get("warn_percent", 40))
    except (TypeError, ValueError):
        warn_pct = 40
    if warn_pct not in WARN_PERCENT_CHOICES:
        warn_pct = 40
    font_preset = str(wizard.get("font_preset") or "normal")
    if font_preset not in FONT_PRESETS:
        font_preset = "normal"

    cfg = load_config(config_path)
    cfg = merge_wizard_into_config(
        cfg,
        timezone=wizard["timezone"],
        refresh_every=wizard["refresh_every"],
        refresh_at=wizard["refresh_at"],
        show={str(k): bool(v) for k, v in show_map.items()},
        rotate=int(wizard.get("rotate", cfg.get("display", {}).get("rotate", 0)) or 0),
        background_enabled=(
            bool(wizard["background_enabled"]) if "background_enabled" in wizard else None
        ),
        wifi_enabled=bool(wizard.get("wifi_enabled", True)),
        bluetooth_enabled=bool(wizard.get("bluetooth_enabled", True)),
        intro_options=wizard.get("intro_options"),
        locale=wizard.get("locale"),
        font_preset=font_preset,
        shutdown_after_refresh=bool(wizard.get("shutdown_after_refresh", False)),
        warn_percent=warn_pct,
    )
    loc = locale_from_config(cfg)


    def tr(key: str, **kwargs: object) -> str:
        return t(key, loc, **kwargs)

    # Safety: never persist an empty content selection (breaks daily refresh).
    show = cfg["display"]["show"]
    if show and not any(show.values()):
        for k in show:
            show[k] = True
        log.append(tr("apply.content_reset"))
    if not cfg.get("intro_options"):
        cfg["intro_options"] = default_intros(loc)
        cfg["intro"] = cfg["intro_options"][0]
        log.append(tr("apply.intros_reset"))
    save_config(config_path, cfg)
    log.append(tr("apply.saved"))
    log.append(tr("apply.orientation", deg=cfg["display"]["rotate"]))
    bg = cfg.get("background") or {}
    if "enabled" in bg:
        log.append(tr("apply.decor", state="on" if bg.get("enabled") else "off"))
    enabled = [k for k, v in show.items() if v]
    log.append(tr("apply.content", keys=", ".join(enabled) if enabled else "—"))
    log.append(tr("apply.font", preset=font_preset))
    shut = bool((cfg.get("power") or {}).get("shutdown_after_refresh"))
    log.append(tr("apply.shutdown", state="on" if shut else "off"))
    log.append(tr("apply.warn_percent", pct=int((cfg.get("battery") or {}).get("warn_percent", 40))))
    log.append(
        tr(
            "apply.radios",
            wifi="on" if cfg["setup"]["wifi_enabled"] else "off",
            bluetooth="on" if cfg["setup"]["bluetooth_enabled"] else "off",
        )
    )
    n = len(cfg.get("intro_options") or [])
    log.append(tr("apply.intros", n=n))
    if bool(wizard.get("hat_wake_editable")):
        try:
            set_timezone(wizard["timezone"])
            log.append(tr("apply.timezone", tz=wizard["timezone"]))
        except subprocess.CalledProcessError as exc:
            log.append(tr("apply.timezone_fail", error=exc))

        manual_date = str(wizard.get("manual_date") or "").strip()
        manual_time = str(wizard.get("manual_time") or "").strip()
        keep_auto = bool(wizard.get("keep_auto_sync", True))
        if manual_date and manual_time:
            try:
                # Accept HH:MM or HH:MM:SS
                if len(manual_time) == 5:
                    manual_time = manual_time + ":00"
                when = dt.datetime.strptime(f"{manual_date} {manual_time}", "%Y-%m-%d %H:%M:%S")
                set_system_datetime(when, enable_ntp_after=keep_auto)
                log.append(tr("apply.clock", when=format_clock(when, loc)))
                if keep_auto:
                    log.append(tr("apply.ntp"))
            except (ValueError, subprocess.CalledProcessError) as exc:
                log.append(tr("apply.clock_fail", error=exc))

    wifi_ssid = wizard.get("wifi_ssid", "").strip()
    wifi_password = wizard.get("wifi_password", "")
    if connect_wifi_now and wifi_ssid:
        ok, msg = connect_wifi(wifi_ssid, wifi_password)
        log.append(tr("apply.wifi", msg=msg) if ok else tr("apply.wifi_fail", msg=msg))

    schedule_script = repo_root / "systemd" / "apply_schedule.py"
    if schedule_script.is_file():
        subprocess.run(
            ["python3", str(schedule_script), "--config", str(config_path), "--restart"],
            check=False,
        )
        log.append(tr("apply.schedule"))

    hat_script = repo_root / "hat" / "hat_period_time_config.py"
    if not bool(wizard.get("hat_wake_editable")):
        return log
    if not hat_script.is_file():
        return log

    result = subprocess.run(
        ["python3", str(hat_script), "--config", str(config_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        print(f"hat_period_time_config: {result.stderr or result.stdout}", flush=True)
        log.append(tr("apply.hat_patch_fail"))
        return log

    log.append(tr("apply.hat_patched"))
    if flash_firmware:
        log.extend(flash_hat_firmware(repo_root, locale=loc))
    else:
        log.append(tr("apply.flash_deferred"))
    return log


def flash_hat_firmware(repo_root: Path, *, locale: str | None = None) -> list[str]:
    """Build + OpenOCD program HAT (requires Pi PWR IN)."""
    loc = normalize_locale(locale)
    log: list[str] = []
    build_dir = Path.home() / "Power-Management-HAT-B" / "build"
    elf = build_dir / "Power_Management_HAT.elf"
    if not build_dir.is_dir():
        log.append(t("apply.flash_missing", loc, path=build_dir))
        return log

    log.append(t("apply.compiling", loc))
    try:
        make = subprocess.run(
            ["make", "-j1"],
            cwd=str(build_dir),
            capture_output=True,
            text=True,
            check=False,
            timeout=900,
        )
    except subprocess.TimeoutExpired:
        log.append(t("apply.make_timeout", loc))
        return log
    if make.returncode != 0:
        log.append(t("apply.make_fail", loc, code=make.returncode))
        print(make.stderr or make.stdout, flush=True)
        return log
    if not elf.is_file():
        log.append(t("apply.elf_missing", loc, path=elf))
        return log

    log.append(t("apply.flashing", loc))
    try:
        flash = subprocess.run(
            [
                "openocd",
                "-f",
                "interface/raspberrypi-swd.cfg",
                "-f",
                "target/rp2040.cfg",
                "-c",
                f"program {elf} verify reset exit",
            ],
            cwd=str(build_dir),
            capture_output=True,
            text=True,
            check=False,
            timeout=180,
        )
    except subprocess.TimeoutExpired:
        log.append(t("apply.openocd_timeout", loc))
        return log
    out = (flash.stdout or "") + (flash.stderr or "")
    print(out, flush=True)
    if flash.returncode == 0 and "Verified OK" in out:
        log.append(t("apply.flashed", loc))
    else:
        log.append(t("apply.flash_fail", loc, code=flash.returncode))
    return log
