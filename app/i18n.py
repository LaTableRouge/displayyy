"""Load English / French copy from ``lang/*.json``."""

from __future__ import annotations

import datetime as dt
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

LANG_DIR = Path(__file__).resolve().parents[1] / "lang"
DEFAULT_LOCALE = "en"
LABEL_KEYS = ("albums", "tracks", "movies", "shows")


def _load_catalogs() -> tuple[dict[str, dict[str, str]], dict[str, list[str]], list[list[str]]]:
    paths = sorted(LANG_DIR.glob("*.json"))
    if not paths:
        raise RuntimeError(f"No locale files in {LANG_DIR}")
    strings: dict[str, dict[str, str]] = {}
    intros: dict[str, list[str]] = {}
    legacy: list[list[str]] = []
    for path in paths:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(data, dict):
            raise RuntimeError(f"Invalid locale file: {path}")
        code = path.stem
        raw = data.get("strings") or {}
        if not isinstance(raw, dict):
            raise RuntimeError(f"Invalid strings in {path}")
        strings[code] = {str(k): str(v) for k, v in raw.items()}
        intros[code] = [str(x) for x in (data.get("intros") or [])]
        extra = data.get("legacy_intros")
        if isinstance(extra, list) and extra:
            legacy.append([str(x) for x in extra])
    if DEFAULT_LOCALE not in strings:
        raise RuntimeError(f"Missing {DEFAULT_LOCALE}.json in {LANG_DIR}")
    default_keys = set(strings[DEFAULT_LOCALE])
    for code, catalog in strings.items():
        if code == DEFAULT_LOCALE:
            continue
        missing = default_keys - set(catalog)
        extra_keys = set(catalog) - default_keys
        if missing or extra_keys:
            raise RuntimeError(
                f"i18n catalog mismatch in {code}.json missing={missing} extra={extra_keys}"
            )
    return strings, intros, legacy


STRINGS, INTROS, _LEGACY_INTRO_SETS = _load_catalogs()
LOCALES = tuple(STRINGS)


def normalize_locale(value: str | None) -> str:
    if not value:
        return DEFAULT_LOCALE
    code = str(value).strip().lower().replace("_", "-")
    if code in STRINGS:
        return code
    prefix = code.split("-", 1)[0]
    if prefix in STRINGS:
        return prefix
    return DEFAULT_LOCALE


def locale_from_config(cfg: Mapping[str, Any] | None) -> str:
    if not cfg:
        return DEFAULT_LOCALE
    setup = cfg.get("setup") if isinstance(cfg.get("setup"), dict) else {}
    return normalize_locale(cfg.get("locale") or (setup or {}).get("locale"))


def t(key: str, locale: str = DEFAULT_LOCALE, **kwargs: object) -> str:
    loc = normalize_locale(locale)
    catalog = STRINGS.get(loc) or STRINGS[DEFAULT_LOCALE]
    template = catalog.get(key) or STRINGS[DEFAULT_LOCALE].get(key) or key
    if not kwargs:
        return template
    try:
        return template.format(**kwargs)
    except (KeyError, IndexError, ValueError):
        return template


def default_intros(locale: str = DEFAULT_LOCALE) -> list[str]:
    loc = normalize_locale(locale)
    return list(INTROS.get(loc) or INTROS[DEFAULT_LOCALE])


def maybe_replace_builtin_intros(current: list[str] | None, locale: str) -> list[str]:
    """Swap intro pool when it still matches a built-in language pack."""
    cleaned = [str(x).strip() for x in (current or []) if str(x).strip()]
    builtins = [default_intros(loc) for loc in LOCALES]
    builtins.extend(_LEGACY_INTRO_SETS)
    if not cleaned or cleaned in builtins:
        return default_intros(locale)
    return cleaned


def is_builtin_string(key: str, value: str) -> bool:
    return any(STRINGS[loc].get(key) == value for loc in LOCALES)


def apply_locale_to_display(cfg: dict[str, Any], locale: str) -> dict[str, Any]:
    """Write labels/titles from the locale when missing or still a built-in string."""
    loc = normalize_locale(locale)
    display = cfg.setdefault("display", {})
    labels = display.setdefault("labels", {})
    titles = display.setdefault("titles", {})
    for key in LABEL_KEYS:
        current = labels.get(key)
        if current is None or is_builtin_string(f"label.{key}", str(current)):
            labels[key] = t(f"label.{key}", loc)
        current_title = titles.get(key)
        if current_title is None or is_builtin_string(f"title.{key}", str(current_title)):
            titles[key] = t(f"title.{key}", loc)
    return cfg


def format_long_date(when: dt.datetime, locale: str) -> str:
    loc = normalize_locale(locale)
    weekday = t(f"date.weekday.{when.weekday()}", loc)
    month = t(f"date.month.{when.month}", loc)
    if loc == "fr":
        return f"{weekday} {when.day} {month} {when.year}"
    return f"{weekday}, {month} {when.day}, {when.year}"


def format_clock(when: dt.datetime, locale: str) -> str:
    if normalize_locale(locale) == "fr":
        return when.strftime("%d/%m/%Y %H:%M")
    return when.strftime("%Y-%m-%d %H:%M")


def format_power_detail(
    *,
    locale: str,
    pi_pwr_in: bool,
    battery_present: bool,
    vout_current_ma: float | None,
) -> str:
    if vout_current_ma is None:
        return t("power.unreadable", locale)
    ma = f"{vout_current_ma:.0f}"
    if pi_pwr_in and battery_present:
        return t("power.pwr_in_battery", locale, ma=ma)
    if pi_pwr_in:
        return t("power.pwr_in", locale, ma=ma)
    if battery_present:
        return t("power.battery_uncertain", locale, ma=ma)
    return t("power.hat_supply", locale, ma=ma)


def format_days_left(n: int, locale: str) -> str:
    return t("battery.days_left", locale, n=max(1, int(n)))
