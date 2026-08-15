"""Content category discovery — keys from content.json drive display + wizard."""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from i18n import is_builtin_string, locale_from_config, t


def load_content(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    with path.open("r", encoding="utf-8-sig") as f:
        data = json.load(f)
    return data if isinstance(data, dict) else {}


def list_category_keys(data: Mapping[str, Any]) -> list[str]:
    """Top-level keys whose value is a list (media pools)."""
    return [k for k, v in data.items() if isinstance(v, list)]


def category_label(key: str, cfg: Mapping[str, Any] | None = None) -> str:
    """Prefix shown on the e-paper (e.g. 'Album:')."""
    loc = locale_from_config(cfg)
    labels = {}
    if cfg:
        labels = (cfg.get("display") or {}).get("labels") or {}
    if key in labels:
        current = str(labels[key])
        if not is_builtin_string(f"label.{key}", current):
            return current
    catalog = t(f"label.{key}", loc)
    if catalog != f"label.{key}":
        return catalog
    colon = " :" if loc == "fr" else ":"
    return _humanize_key(key) + colon


def wizard_title(key: str, cfg: Mapping[str, Any] | None = None) -> str:
    """Short title for wizard checkboxes / recap."""
    loc = locale_from_config(cfg)
    titles = {}
    if cfg:
        titles = (cfg.get("display") or {}).get("titles") or {}
    if key in titles:
        current = str(titles[key])
        if not is_builtin_string(f"title.{key}", current):
            return current
    catalog = t(f"title.{key}", loc)
    if catalog != f"title.{key}":
        return catalog
    return _humanize_key(key)


def _humanize_key(key: str) -> str:
    words = key.replace("-", "_").replace("_", " ").strip()
    if not words:
        return key
    return words[:1].upper() + words[1:]


def category_rows(
    data: Mapping[str, Any],
    cfg: Mapping[str, Any] | None = None,
) -> list[dict[str, str]]:
    """[{key, label, title}, ...] in content.json order."""
    rows = []
    for key in list_category_keys(data):
        rows.append(
            {
                "key": key,
                "label": category_label(key, cfg),
                "title": wizard_title(key, cfg),
            }
        )
    return rows


def enabled_category_keys(
    data: Mapping[str, Any],
    cfg: Mapping[str, Any],
) -> list[str]:
    """Categories present in content and enabled in display.show (default True)."""
    show = (cfg.get("display") or {}).get("show") or {}
    return [k for k in list_category_keys(data) if bool(show.get(k, True))]
