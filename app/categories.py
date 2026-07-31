"""Content category discovery — keys from content.json drive display + wizard."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

# Screen line prefix (e-paper). Override via config.display.labels.
DEFAULT_LABELS: Dict[str, str] = {
    "albums": "Album :",
    "tracks": "Musique :",
    "movies": "Film :",
    "shows": "Série :",
}

# Wizard checkbox titles. Fallback: humanize the JSON key.
DEFAULT_WIZARD_TITLES: Dict[str, str] = {
    "albums": "Albums",
    "tracks": "Musiques",
    "movies": "Films",
    "shows": "Séries",
}


def load_content(path: Path) -> Dict[str, Any]:
    if not path.is_file():
        return {}
    with path.open("r", encoding="utf-8-sig") as f:
        data = json.load(f)
    return data if isinstance(data, dict) else {}


def list_category_keys(data: Mapping[str, Any]) -> List[str]:
    """Top-level keys whose value is a list (media pools)."""
    return [k for k, v in data.items() if isinstance(v, list)]


def category_label(key: str, cfg: Optional[Mapping[str, Any]] = None) -> str:
    """Prefix shown on the e-paper (e.g. 'Album :')."""
    labels = {}
    if cfg:
        labels = (cfg.get("display") or {}).get("labels") or {}
    if key in labels:
        return str(labels[key])
    if key in DEFAULT_LABELS:
        return DEFAULT_LABELS[key]
    return _humanize_key(key) + " :"


def wizard_title(key: str, cfg: Optional[Mapping[str, Any]] = None) -> str:
    """Short title for wizard checkboxes / recap."""
    titles = {}
    if cfg:
        titles = (cfg.get("display") or {}).get("titles") or {}
    if key in titles:
        return str(titles[key])
    if key in DEFAULT_WIZARD_TITLES:
        return DEFAULT_WIZARD_TITLES[key]
    return _humanize_key(key)


def _humanize_key(key: str) -> str:
    words = key.replace("-", "_").replace("_", " ").strip()
    if not words:
        return key
    # Rough singular for French-ish UI: "podcasts" → "Podcast"
    if words.endswith("s") and len(words) > 1 and not words.endswith("ss"):
        words = words[:-1]
    return words[:1].upper() + words[1:]


def category_rows(
    data: Mapping[str, Any],
    cfg: Optional[Mapping[str, Any]] = None,
) -> List[Dict[str, str]]:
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
) -> List[str]:
    """Categories present in content and enabled in display.show (default True)."""
    show = (cfg.get("display") or {}).get("show") or {}
    return [k for k in list_category_keys(data) if bool(show.get(k, True))]
