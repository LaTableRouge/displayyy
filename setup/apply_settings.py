"""Apply wizard settings to config.json, systemd, and Wi-Fi."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any, Dict

from network import connect_wifi, set_system_datetime, set_timezone
import datetime as dt


def load_config(path: Path) -> Dict[str, Any]:
    if path.is_file():
        with path.open("r", encoding="utf-8-sig") as f:
            return json.load(f)
    return {}


def save_config(path: Path, cfg: Dict[str, Any]) -> None:
    path.write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def merge_wizard_into_config(
    cfg: Dict[str, Any],
    *,
    timezone: str,
    refresh_every: str,
    refresh_at: str,
    show_albums: bool,
    show_tracks: bool,
    show_movies: bool,
    show_shows: bool,
    wifi_enabled: bool = True,
    bluetooth_enabled: bool = True,
    intro_options: list | None = None,
) -> Dict[str, Any]:
    cfg.setdefault("refresh", {})
    cfg["refresh"]["every"] = refresh_every
    cfg["refresh"]["at"] = refresh_at
    cfg.setdefault("display", {}).setdefault("show", {})
    cfg["display"]["show"]["albums"] = show_albums
    cfg["display"]["show"]["tracks"] = show_tracks
    cfg["display"]["show"]["movies"] = show_movies
    cfg["display"]["show"]["shows"] = show_shows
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
    wizard: Dict[str, Any],
    *,
    connect_wifi_now: bool = True,
) -> list[str]:
    """Apply settings. Returns log lines."""
    log: list[str] = []
    config_path = repo_root / "config.json"

    cfg = load_config(config_path)
    cfg = merge_wizard_into_config(
        cfg,
        timezone=wizard["timezone"],
        refresh_every=wizard["refresh_every"],
        refresh_at=wizard["refresh_at"],
        show_albums=wizard["show_albums"],
        show_tracks=wizard["show_tracks"],
        show_movies=wizard["show_movies"],
        show_shows=wizard["show_shows"],
        wifi_enabled=bool(wizard.get("wifi_enabled", True)),
        bluetooth_enabled=bool(wizard.get("bluetooth_enabled", True)),
        intro_options=wizard.get("intro_options"),
    )
    # Safety: never persist an empty content selection (breaks daily refresh).
    show = cfg["display"]["show"]
    if not any(show.get(k) for k in ("albums", "tracks", "movies", "shows")):
        for k in ("albums", "tracks", "movies", "shows"):
            show[k] = True
        log.append("Contenu : aucune case cochée → tout réactivé.")
    if not cfg.get("intro_options"):
        cfg["intro_options"] = [str(cfg.get("intro", "Pour aujourd'hui :"))]
        log.append("Phrases d'intro : valeur par défaut restaurée.")
    save_config(config_path, cfg)
    log.append("Réglages enregistrés.")
    log.append(
        f"Préférence connexions : Wi‑Fi "
        f"{'on' if cfg['setup']['wifi_enabled'] else 'off'}, "
        f"Bluetooth {'on' if cfg['setup']['bluetooth_enabled'] else 'off'}"
    )
    n = len(cfg.get("intro_options") or [])
    log.append(f"Phrases d'intro : {n}")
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
            when = dt.datetime.strptime(f"{manual_date} {manual_time}", "%Y-%m-%d %H:%M:%S")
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
    if hat_script.is_file():
        result = subprocess.run(
            ["python3", str(hat_script), "--config", str(config_path)],
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode == 0:
            log.append("Heure de réveil préparée (flash firmware HAT si besoin).")
        else:
            # Quiet for end users — wake times already on HAT from last flash.
            print(f"hat_period_time_config: {result.stderr or result.stdout}", flush=True)

    return log
