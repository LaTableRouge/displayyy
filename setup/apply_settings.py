"""Apply wizard settings to config.json, systemd, and Wi-Fi."""

from __future__ import annotations

import datetime as dt
import json
import subprocess
from pathlib import Path
from typing import Any

from network import connect_wifi, set_system_datetime, set_timezone


def load_config(path: Path) -> dict[str, Any]:
    if path.is_file():
        with path.open("r", encoding="utf-8-sig") as f:
            return json.load(f)
    return {}


def save_config(path: Path, cfg: dict[str, Any]) -> None:
    path.write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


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
    if intro_options is not None:
        cleaned = [str(x).strip() for x in intro_options if str(x).strip()]
        if cleaned:
            cfg["intro_options"] = cleaned
            cfg["intro"] = cleaned[0]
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

    cfg = load_config(config_path)
    cfg = merge_wizard_into_config(
        cfg,
        timezone=wizard["timezone"],
        refresh_every=wizard["refresh_every"],
        refresh_at=wizard["refresh_at"],
        show={str(k): bool(v) for k, v in show_map.items()},
        rotate=int(wizard.get("rotate", cfg.get("display", {}).get("rotate", 0)) or 0),
        background_enabled=(
            bool(wizard["background_enabled"])
            if "background_enabled" in wizard
            else None
        ),
        wifi_enabled=bool(wizard.get("wifi_enabled", True)),
        bluetooth_enabled=bool(wizard.get("bluetooth_enabled", True)),
        intro_options=wizard.get("intro_options"),
    )
    # Safety: never persist an empty content selection (breaks daily refresh).
    show = cfg["display"]["show"]
    if show and not any(show.values()):
        for k in show:
            show[k] = True
        log.append("Contenu : aucune case cochée → tout réactivé.")
    if not cfg.get("intro_options"):
        cfg["intro_options"] = [str(cfg.get("intro", "Pour aujourd'hui :"))]
        log.append("Phrases d'intro : valeur par défaut restaurée.")
    save_config(config_path, cfg)
    log.append("Réglages enregistrés.")
    log.append(f"Orientation : {cfg['display']['rotate']}°")
    bg = cfg.get("background") or {}
    if "enabled" in bg:
        log.append(
            f"Décor (séquence d’images) : {'on' if bg.get('enabled') else 'off'}"
        )
    enabled = [k for k, v in show.items() if v]
    log.append(f"Contenu : {', '.join(enabled) if enabled else '—'}")
    log.append(
        f"Préférence connexions : Wi‑Fi "
        f"{'on' if cfg['setup']['wifi_enabled'] else 'off'}, "
        f"Bluetooth {'on' if cfg['setup']['bluetooth_enabled'] else 'off'}"
    )
    n = len(cfg.get("intro_options") or [])
    log.append(f"Phrases d'intro : {n}")
    if bool(wizard.get("hat_wake_editable")):
        try:
            set_timezone(wizard["timezone"])
            log.append(f"Fuseau horaire : {wizard['timezone']}")
        except subprocess.CalledProcessError as exc:
            log.append(f"Fuseau horaire : échec ({exc})")

        manual_date = str(wizard.get("manual_date") or "").strip()
        manual_time = str(wizard.get("manual_time") or "").strip()
        keep_auto = bool(wizard.get("keep_auto_sync", True))
        if manual_date and manual_time:
            try:
                # Accept HH:MM or HH:MM:SS
                if len(manual_time) == 5:
                    manual_time = manual_time + ":00"
                when = dt.datetime.strptime(
                    f"{manual_date} {manual_time}", "%Y-%m-%d %H:%M:%S"
                )
                set_system_datetime(when, enable_ntp_after=keep_auto)
                log.append(f"Horloge réglée : {when.strftime('%d/%m/%Y %H:%M')}")
                if keep_auto:
                    log.append("Sync Internet activée (quand le réseau sera dispo).")
            except (ValueError, subprocess.CalledProcessError) as exc:
                log.append(f"Horloge : échec ({exc})")

    wifi_ssid = wizard.get("wifi_ssid", "").strip()
    wifi_password = wizard.get("wifi_password", "")
    if connect_wifi_now and wifi_ssid:
        ok, msg = connect_wifi(wifi_ssid, wifi_password)
        log.append(f"Wi‑Fi : {msg}" if ok else f"Wi‑Fi : échec ({msg})")

    schedule_script = repo_root / "systemd" / "apply_schedule.py"
    if schedule_script.is_file():
        subprocess.run(
            ["python3", str(schedule_script), "--config", str(config_path), "--restart"],
            check=False,
        )
        log.append("Planning de mise à jour mis à jour.")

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
        log.append("Échec patch Period_Time.c — réveil HAT non mis à jour.")
        return log

    log.append("Period_Time.c mis à jour.")
    if flash_firmware:
        log.extend(flash_hat_firmware(repo_root))
    else:
        log.append("Flash HAT différé (après rafraîchissement écran).")
    return log


def flash_hat_firmware(repo_root: Path) -> list[str]:
    """Build + OpenOCD program HAT (requires Pi PWR IN)."""
    log: list[str] = []
    build_dir = Path.home() / "Power-Management-HAT-B" / "build"
    elf = build_dir / "Power_Management_HAT.elf"
    if not build_dir.is_dir():
        log.append(
            f"Flash HAT impossible : dossier absent ({build_dir}). "
            "Clonez Power-Management-HAT-B sous ~/"
        )
        return log

    log.append("Compilation firmware HAT…")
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
        log.append("make : timeout.")
        return log
    if make.returncode != 0:
        log.append(f"make échoué ({make.returncode}).")
        print(make.stderr or make.stdout, flush=True)
        return log
    if not elf.is_file():
        log.append(f"ELF introuvable : {elf}")
        return log

    log.append("Flash OpenOCD du HAT…")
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
        log.append("openocd : timeout.")
        return log
    out = (flash.stdout or "") + (flash.stderr or "")
    print(out, flush=True)
    if flash.returncode == 0 and "Verified OK" in out:
        log.append("HAT flashé — réveil matériel aligné sur refresh.at.")
    else:
        log.append(f"Flash HAT échoué (code {flash.returncode}).")
    return log
