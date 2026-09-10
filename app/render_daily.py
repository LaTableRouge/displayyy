#!/usr/bin/env python3
import argparse
import contextlib
import datetime as dt
import hashlib
import json
import os
import random
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Optional

from PIL import Image, ImageDraw, ImageFont

# Same folder as this script (works when run as python3 app/render_daily.py)
sys.path.insert(0, str(Path(__file__).resolve().parent))

from battery_forecast import (  # noqa: E402
    BatteryDisplay,
    estimate_days_left,
    record_battery_sample,
    resolve_battery_display,
    should_wait_for_usb_full,
    usb_is_full,
)

from categories import (  # noqa: E402
    category_label,
    enabled_category_keys,
    list_category_keys,
)
from hat_uart import BatteryStatus, read_battery_status  # noqa: E402
from i18n import DEFAULT_LOCALE, default_intros, format_days_left, locale_from_config  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Render daily media picks for e-paper.")
    parser.add_argument("--config", default="config.json", help="Path to config JSON file.")
    parser.add_argument("--json", default="content.json", help="Path to content JSON file.")
    parser.add_argument(
        "--history",
        default="history.json",
        help="Path to history cache used for anti-repeat.",
    )
    parser.add_argument("--width", type=int, default=1872)
    parser.add_argument("--height", type=int, default=1404)
    parser.add_argument(
        "--max-history-days",
        type=int,
        default=14,
        help="Do not repeat any item from the previous N days when possible.",
    )
    parser.add_argument(
        "--waveshare-module",
        default="epd7in8_V2",
        help="Waveshare module name in waveshare_epd package (backend=waveshare_epd).",
    )
    parser.add_argument(
        "--write-epaper",
        action="store_true",
        help="If enabled, write output to the e-paper display.",
    )
    parser.add_argument(
        "--epaper-backend",
        default=None,
        choices=("it8951", "waveshare_epd"),
        help="Override config epaper.backend (default: it8951).",
    )
    parser.add_argument(
        "--vcom",
        type=float,
        default=None,
        help="Override config epaper.vcom for IT8951 (printed on FPC, e.g. -1.25).",
    )
    parser.add_argument(
        "--shutdown-after-refresh",
        action="store_true",
        help="Shut down the Pi after a successful e-paper write (overrides config).",
    )
    parser.add_argument(
        "--no-shutdown-after-refresh",
        action="store_true",
        help="Do not shut down after refresh even if config.power.shutdown_after_refresh is true.",
    )
    parser.add_argument(
        "--battery-percent",
        type=int,
        default=None,
        metavar="N",
        help="Override battery %% for testing (e.g. 15 to force the low-battery icon).",
    )
    parser.add_argument(
        "--battery-absent",
        action="store_true",
        help="Force the no-battery icon (for testing).",
    )
    return parser.parse_args()


def load_json(path: Path) -> dict:
    # utf-8-sig strips a BOM if Windows editors added one
    with path.open("r", encoding="utf-8-sig") as f:
        return json.load(f)


def load_history(path: Path) -> dict:
    if not path.exists():
        return {"daily": {}}
    return load_json(path)


def save_history(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def default_config() -> dict:
    intros = default_intros(DEFAULT_LOCALE)
    return {
        "locale": DEFAULT_LOCALE,
        "intro": intros[0],
        "intro_options": intros,
        "font": {
            "title_size": 72,
            "text_size_max": 42,
            "text_size_min": 24,
        },
        "display": {
            "show": {
                "albums": True,
                "tracks": True,
                "movies": True,
                "shows": True,
            },
            # 0 = normal, 180 = upside-down (mount flip)
            "rotate": 0,
        },
        "battery": {
            "low_threshold_percent": 20,
            "warn_percent": 40,
            "warn_days_left": 2,
            "warn_drop_percent_24h": 15,
            "warn_drop_hours": 36,
            "charge_jump_percent": 10,
            "forecast_enabled": True,
            "forecast_samples": 7,
            "reserve_percent": 20,
            "show_usb_status": True,
            "full_percent": 95,
            "usb_charge_hours": 6,
            "skip_shutdown_while_usb_charging": True,
            "refresh_when_usb_full": True,
            "usb_poll_minutes": 15,
            "usb_charge_wait_hours": 12,
            "uart": {
                "device": "/dev/serial0",
                "baud": 115200,
                "timeout_seconds": 4,
                "voltage_min": 3.3,
                "voltage_max": 4.2,
                "voltage_absent_max": 3.0,
                "usb_voltage_threshold": 4.5,
            },
        },
        "layout": {
            "margin_x": 80,
            "intro_gap": 80,
            "item_block_gap": 26,
            "item_max_lines": 2,
            "text_pad": 36,
            "text_border": 4,
        },
        "background": {
            "sequence_dir": "image_sequence",
            "enabled": True,
        },
        "refresh": {
            "every": "day",
            "at": "00:05",
        },
        "power": {
            "shutdown_after_refresh": False,
        },
        "epaper": {
            "backend": "it8951",
            "vcom": -1.25,
            "waveshare_module": "epd7in8_V2",
        },
    }


def deep_merge(base: dict, override: dict) -> dict:
    result = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = deep_merge(result[key], value)
        else:
            result[key] = value
    return result


def load_config(path: Path) -> dict:
    cfg = default_config()
    if not path.exists():
        return cfg
    user_cfg = load_json(path)
    return deep_merge(cfg, user_cfg)


def validate_config(cfg: dict) -> None:
    show = cfg.get("display", {}).get("show") or {}
    if isinstance(show, dict) and show and not any(bool(v) for v in show.values()):
        raise ValueError("At least one display.show.<category> must be true.")
    font_cfg = cfg["font"]
    if int(font_cfg["text_size_min"]) < 10:
        raise ValueError("config.font.text_size_min must be >= 10.")
    if int(font_cfg["text_size_max"]) < int(font_cfg["text_size_min"]):
        raise ValueError("config.font.text_size_max must be >= config.font.text_size_min.")
    if int(cfg["layout"]["item_max_lines"]) < 1:
        raise ValueError("config.layout.item_max_lines must be >= 1.")
    backend = str(cfg.get("epaper", {}).get("backend", "it8951")).strip().lower()
    if backend not in ("it8951", "waveshare_epd"):
        raise ValueError("config.epaper.backend must be 'it8951' or 'waveshare_epd'.")
    every = str(cfg.get("refresh", {}).get("every", "day")).strip().lower()
    if every not in ("minute", "hour", "day"):
        raise ValueError("config.refresh.every must be 'minute', 'hour', or 'day'.")
    rotate = int(cfg.get("display", {}).get("rotate", 0))
    if rotate not in (0, 180):
        raise ValueError("config.display.rotate must be 0 or 180.")


def refresh_every(cfg: dict) -> str:
    return str(cfg.get("refresh", {}).get("every", "day")).strip().lower()


def period_key(every: str, now: Optional[dt.datetime] = None) -> str:
    """History key for this refresh period (new picks when the period changes)."""
    when = now or dt.datetime.now()
    if every == "minute":
        return when.strftime("%Y-%m-%dT%H:%M")
    if every == "hour":
        return when.strftime("%Y-%m-%dT%H")
    return when.date().isoformat()


def parse_period_key(key: str) -> Optional[dt.datetime]:
    for fmt in ("%Y-%m-%dT%H:%M", "%Y-%m-%dT%H", "%Y-%m-%d"):
        try:
            return dt.datetime.strptime(key, fmt)
        except ValueError:
            continue
    return None


def stable_seed_for_period(key: str) -> int:
    return int(hashlib.sha1(key.encode("utf-8")).hexdigest()[:8], 16)


def load_font(size: int, *, prefer_cjk: bool = False) -> ImageFont.ImageFont:
    """Load a system font. Prefer CJK-capable faces when prefer_cjk is True.

    DejaVu has no Japanese glyphs (□ tofu). Install on the Pi:
      sudo apt install -y fonts-noto-cjk
    """
    latin = (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
    )
    # Noto CJK covers Latin + Japanese (and more). .ttc needs an index.
    cjk = (
        ("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", 0),
        ("/usr/share/fonts/opentype/noto/NotoSansCJKjp-Regular.otf", None),
        ("/usr/share/fonts/opentype/noto/NotoSansCJKjp-Regular.ttc", 0),
        ("/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc", 0),
        ("/usr/share/fonts/truetype/fonts-japanese-gothic.ttf", None),
        ("/usr/share/fonts/truetype/fonts-japanese-mincho.ttf", None),
    )

    ordered: list[tuple[str, int | None]] = []
    if prefer_cjk:
        ordered.extend(cjk)
        ordered.extend((p, None) for p in latin)
    else:
        ordered.extend((p, None) for p in latin)
        ordered.extend(cjk)

    for path, index in ordered:
        if not Path(path).exists():
            continue
        try:
            if index is None:
                return ImageFont.truetype(path, size)
            return ImageFont.truetype(path, size, index=index)
        except Exception:
            continue
    return ImageFont.load_default()


_CJK_RE = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uff66-\uff9d]")


def text_needs_cjk(text: str) -> bool:
    return bool(_CJK_RE.search(text or ""))


def load_font_for_text(text: str, size: int) -> ImageFont.ImageFont:
    """Pick a font that can render the string (CJK → Noto CJK if installed)."""
    return load_font(size, prefer_cjk=text_needs_cjk(text))


def stable_seed_for_day(today: dt.date) -> int:
    return int(today.strftime("%Y%m%d"))


def item_key(item: dict) -> str:
    payload = f"{item.get('title', '')}|{item.get('creator', '')}|{item.get('year', '')}"
    return hashlib.sha1(payload.encode("utf-8")).hexdigest()


def pick_one(
    pool: list[dict],
    category: str,
    rng: random.Random,
    history: dict,
    now: dt.datetime,
    max_history_days: int,
) -> dict:
    if not pool:
        raise ValueError(f"Category '{category}' is empty.")

    daily = history.get("daily", {})
    cutoff = now - dt.timedelta(days=max_history_days)
    recent_keys = set()
    for day_str, picks in daily.items():
        period_dt = parse_period_key(day_str)
        if period_dt is None:
            continue
        if period_dt >= cutoff and category in picks:
            recent_keys.add(picks[category].get("key"))

    candidates = [i for i in pool if item_key(i) not in recent_keys]
    if not candidates:
        candidates = pool
    picked = rng.choice(candidates)
    return picked


def get_battery_status(cfg: Optional[dict] = None) -> BatteryStatus:
    """Battery state from HAT UART (Vin_Voltage). Optional sysfs BAT0 if present."""
    battery_cfg = (cfg or {}).get("battery", {})
    if battery_cfg.get("enabled") is False:
        return BatteryStatus("unknown")

    cap = Path("/sys/class/power_supply/BAT0/capacity")
    if cap.exists():
        try:
            pct = int(cap.read_text(encoding="utf-8").strip())
            state = "low" if pct <= int(battery_cfg.get("low_threshold_percent", 20)) else "ok"
            return BatteryStatus(state, percent=pct)
        except Exception:
            pass

    uart_cfg = battery_cfg.get("uart", {})
    device = uart_cfg.get("device")
    try:
        return read_battery_status(
            device=str(device).strip() if device else None,
            baud=int(uart_cfg.get("baud", 115200)),
            timeout_seconds=float(uart_cfg.get("timeout_seconds", 4)),
            voltage_min=float(uart_cfg.get("voltage_min", 3.3)),
            voltage_max=float(uart_cfg.get("voltage_max", 4.2)),
            usb_voltage_threshold=float(uart_cfg.get("usb_voltage_threshold", 4.5)),
            voltage_absent_max=float(uart_cfg.get("voltage_absent_max", 3.0)),
            low_threshold_percent=int(battery_cfg.get("low_threshold_percent", 20)),
        )
    except Exception:
        return BatteryStatus("unknown")


def format_battery_log(
    status: BatteryStatus,
    *,
    days_left: Optional[float] = None,
    locale: str = DEFAULT_LOCALE,
) -> str:
    if status.state == "absent":
        v = status.voltage_v
        base = f"absent (Vin={v:.2f}V)" if v is not None else "absent"
        return base
    if status.state == "usb":
        parts = ["usb"]
        if status.current_ma is not None:
            parts.append(f"I={status.current_ma:.0f}mA")
        return " ".join(parts)
    if status.percent is not None:
        base = f"{status.percent}% ({status.state})"
        if days_left is not None:
            base += f", {format_days_left(max(1, int(round(days_left))), locale)}"
        return base
    return status.state


def should_shutdown_after_refresh(
    cfg: dict,
    args: argparse.Namespace,
    wrote_epaper: bool,
    *,
    battery_status: Optional[BatteryStatus] = None,
    battery_display: Optional[BatteryDisplay] = None,
) -> bool:
    if args.no_shutdown_after_refresh or not wrote_epaper:
        return False
    want = bool(args.shutdown_after_refresh) or bool(
        cfg.get("power", {}).get("shutdown_after_refresh")
    )
    if not want:
        return False
    bcfg = cfg.get("battery") or {}
    # Stay up while HAT USB is plugged and not yet full (wait loop → full → halt).
    return not (
        bcfg.get("skip_shutdown_while_usb_charging", True)
        and battery_status
        and battery_status.state == "usb"
        and battery_display
        and not usb_is_full(battery_display)
    )


def finalize_image(img: Image.Image, cfg: dict) -> Image.Image:
    rotate = int(cfg.get("display", {}).get("rotate", 0))
    if rotate == 180:
        rotate180 = getattr(getattr(Image, "Transpose", Image), "ROTATE_180", Image.ROTATE_180)
        return img.transpose(rotate180)
    return img


def write_epaper_image(img: Image.Image, cfg: dict, args: argparse.Namespace) -> None:
    epaper_cfg = cfg.get("epaper", {})
    backend = (args.epaper_backend or epaper_cfg.get("backend") or "it8951").strip().lower()
    vcom = float(args.vcom if args.vcom is not None else epaper_cfg.get("vcom", -1.25))
    module_name = args.waveshare_module
    if module_name == "epd7in8_V2" and epaper_cfg.get("waveshare_module"):
        module_name = str(epaper_cfg["waveshare_module"])
    try_write_epaper(img, backend, vcom, module_name)
    print(f"E-paper update successful ({backend}, vcom={vcom}).")


def wait_usb_full_and_refresh(
    cfg: dict,
    args: argparse.Namespace,
    history: dict,
    *,
    today: dt.date,
    picks: dict[str, dict],
    background: Optional[Image.Image],
    battery_status: BatteryStatus,
    battery_display: BatteryDisplay,
) -> tuple[BatteryStatus, BatteryDisplay]:
    """
    Poll while USB + Charge; when Plein, refresh e-paper once more.
    Returns final status/display (full, unplugged, or timed out).
    """
    if args.battery_absent or args.battery_percent is not None:
        return battery_status, battery_display
    if getattr(args, "no_shutdown_after_refresh", False):
        return battery_status, battery_display
    if not should_wait_for_usb_full(cfg, battery_status, battery_display):
        return battery_status, battery_display

    bcfg = cfg.get("battery") or {}
    poll_min = max(1, int(bcfg.get("usb_poll_minutes", 15)))
    max_hours = max(0.5, float(bcfg.get("usb_charge_wait_hours", 12)))
    deadline = time.monotonic() + max_hours * 3600.0

    print(
        f"USB charging: waiting for Plein (poll every {poll_min} min, max {max_hours:.0f} h)…",
        flush=True,
    )

    while time.monotonic() < deadline:
        time.sleep(poll_min * 60)
        now = dt.datetime.now()
        status = get_battery_status(cfg)
        if status.state != "usb":
            print("USB unplugged — stop waiting for charge.", flush=True)
            display = resolve_battery_display(cfg, status, history, now=now)
            return status, display

        display = resolve_battery_display(cfg, status, history, now=now)
        if usb_is_full(display):
            print("USB Plein — refreshing e-paper.", flush=True)
            record_battery_sample(history, when=now, status=status, power="usb")
            img = build_image(
                cfg=cfg,
                today=today,
                picks=picks,
                battery_display=display,
                width=args.width,
                height=args.height,
                background=background,
            )
            write_epaper_image(finalize_image(img, cfg), cfg, args)
            return status, display

        label = display.label or display.icon
        print(f"USB still charging ({label})…", flush=True)

    print("USB charge wait timeout — shutting down anyway.", flush=True)
    now = dt.datetime.now()
    status = get_battery_status(cfg)
    display = resolve_battery_display(cfg, status, history, now=now)
    return status, display


def request_system_shutdown() -> None:
    """Halt OS so the Power Management HAT can cut 5V after soft shutdown."""
    shutdown_cmds = (
        ["/usr/sbin/shutdown", "-h", "now"],
        ["/sbin/shutdown", "-h", "now"],
    )
    if os.geteuid() == 0:
        candidates = shutdown_cmds + [["systemctl", "poweroff"]]
    else:
        # Avoid loginctl/systemctl — they prompt for polkit password in a service/SSH session.
        candidates = (
            ["sudo", "-n", "/usr/sbin/shutdown", "-h", "now"],
            ["sudo", "-n", "/sbin/shutdown", "-h", "now"],
        ) + shutdown_cmds

    for cmd in candidates:
        try:
            result = subprocess.run(cmd, check=False)
            if result.returncode == 0:
                return
        except FileNotFoundError:
            continue
    print(
        "Shutdown failed: run once on the Pi:\n"
        "  echo 'admin ALL=(ALL) NOPASSWD: /usr/sbin/shutdown, /sbin/shutdown' | sudo tee /etc/sudoers.d/displayyy\n"
        "  sudo chmod 440 /etc/sudoers.d/displayyy"
    )


def format_line(prefix: str, item: dict) -> str:
    title = item.get("title", "Untitled")
    parts = [f"{prefix} {title}"]
    creator = item.get("creator")
    if creator:
        parts.append(f" - {creator}")
    year = item.get("year")
    if year is not None and str(year).strip() != "":
        parts.append(f" ({year})")
    return "".join(parts)


def log_daily_console(cfg: dict, today: dt.date, picks: dict[str, dict]) -> None:
    """Print the same intro and item lines as the e-paper layout (for systemd logs)."""
    print(choose_intro(cfg, today))
    for key in picks:
        print(format_line(category_label(key, cfg), picks[key]))


def line_height(draw: ImageDraw.ImageDraw, font: ImageFont.ImageFont) -> int:
    top, _, _, bottom = draw.textbbox((0, 0), "Ag", font=font)
    return max(1, bottom - top)


def wrap_text_to_width(
    draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont, max_width: int
) -> list[str]:
    words = text.split()
    if not words:
        return [""]
    lines: list[str] = []
    current = words[0]
    for word in words[1:]:
        candidate = f"{current} {word}"
        left, _, right, _ = draw.textbbox((0, 0), candidate, font=font)
        if (right - left) <= max_width:
            current = candidate
        else:
            lines.append(current)
            current = word
    lines.append(current)
    return lines


def shorten_with_ellipsis(
    draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont, max_width: int
) -> str:
    candidate = text
    while candidate:
        left, _, right, _ = draw.textbbox((0, 0), f"{candidate}...", font=font)
        if (right - left) <= max_width:
            return f"{candidate}..."
        candidate = candidate[:-1]
    return "..."


def fit_item_lines(
    draw: ImageDraw.ImageDraw,
    text: str,
    max_width: int,
    size_max: int,
    size_min: int,
    max_lines: int,
) -> tuple[ImageFont.ImageFont, list[str]]:
    for size in range(size_max, size_min - 1, -1):
        font = load_font_for_text(text, size)
        wrapped = wrap_text_to_width(draw, text, font, max_width)
        if len(wrapped) <= max_lines:
            return font, wrapped

    min_font = load_font_for_text(text, size_min)
    wrapped = wrap_text_to_width(draw, text, min_font, max_width)
    visible = wrapped[:max_lines]
    if wrapped and len(wrapped) > max_lines:
        visible[-1] = shorten_with_ellipsis(draw, visible[-1], min_font, max_width)
    return min_font, visible


def text_width(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont) -> int:
    left, _, right, _ = draw.textbbox((0, 0), text, font=font)
    return max(0, right - left)


def choose_intro(cfg: dict, today: dt.date) -> str:
    options = cfg.get("intro_options") or []
    if isinstance(options, list) and options:
        return str(options[stable_seed_for_day(today) % len(options)])
    fallback = default_intros(locale_from_config(cfg))[0]
    return str(cfg.get("intro") or fallback)


BATTERY_ICON_MARGIN_RIGHT = 180
BATTERY_ICON_TOP = 60
BATTERY_ICON_SCALE = 2
# Fraction of dark pixels in the icon zone → choose ink / mini-plate.
BATTERY_DARK_CLEAR = 0.65  # clearly dark → white ink
BATTERY_DARK_LIGHT = 0.35  # clearly light → black ink
# Between → mixed → white plate + black ink


def battery_icon_origin(width: int) -> tuple[int, int, int]:
    return width - BATTERY_ICON_MARGIN_RIGHT, BATTERY_ICON_TOP, BATTERY_ICON_SCALE


def battery_area_bbox(
    draw: ImageDraw.ImageDraw,
    display: BatteryDisplay,
    *,
    width: int,
    font: ImageFont.ImageFont,
) -> tuple[int, int, int, int]:
    """Bounding box covering icon (+ tip) and optional days-left label."""
    icon_x, icon_y, scale = battery_icon_origin(width)
    body = _battery_body_rect(icon_x, icon_y, scale)
    tip_w = 4 * scale
    x0, y0 = body[0], body[1]
    x1, y1 = body[2] + tip_w, body[3]
    if display.label:
        label_w = text_width(draw, display.label, font)
        label_x = icon_x - label_w - (8 * scale)
        label_y = icon_y + (6 * scale)
        lh = line_height(draw, font)
        x0 = min(x0, label_x)
        y0 = min(y0, label_y)
        x1 = max(x1, label_x + label_w)
        y1 = max(y1, label_y + lh)
    pad = 6 * scale
    return (x0 - pad, y0 - pad, x1 + pad, y1 + pad)


def sample_region_dark_ratio(
    img: Image.Image,
    bbox: tuple[int, int, int, int],
) -> float:
    """Share of dark pixels (0) in bbox; 0.0 = all white, 1.0 = all black."""
    x0, y0, x1, y1 = bbox
    w, h = img.size
    x0 = max(0, min(w - 1, x0))
    y0 = max(0, min(h - 1, y0))
    x1 = max(x0 + 1, min(w, x1))
    y1 = max(y0 + 1, min(h, y1))
    region = img.crop((x0, y0, x1, y1)).convert("L")
    # Downsample for speed on large panels.
    rw, rh = region.size
    if rw * rh > 4000:
        region = region.resize((max(1, rw // 4), max(1, rh // 4)))
    pixels = list(region.getdata())
    if not pixels:
        return 0.0
    dark = sum(1 for p in pixels if p < 128)
    return dark / len(pixels)


def resolve_battery_contrast(dark_ratio: float) -> tuple[int, bool]:
    """Return (ink 0|255, use_white_plate)."""
    if dark_ratio >= BATTERY_DARK_CLEAR:
        return 255, False
    if dark_ratio <= BATTERY_DARK_LIGHT:
        return 0, False
    return 0, True


def draw_battery_low_icon(
    draw: ImageDraw.ImageDraw, x: int, y: int, scale: int = 1, *, ink: int = 0
) -> None:
    body = _battery_body_rect(x, y, scale)
    w, _h = body[2] - body[0], body[3] - body[1]
    draw.rectangle(body, outline=ink, width=max(1, scale))
    _draw_battery_tip(draw, body, scale, ink=ink)
    pad = 2 * scale
    draw.rectangle(
        (body[0] + pad, body[1] + pad, body[0] + (w * 2 // 10), body[3] - pad),
        fill=ink,
    )


def draw_battery_full_icon(
    draw: ImageDraw.ImageDraw, x: int, y: int, scale: int = 1, *, ink: int = 0
) -> None:
    body = _battery_body_rect(x, y, scale)
    draw.rectangle(body, outline=ink, width=max(1, scale))
    _draw_battery_tip(draw, body, scale, ink=ink)
    pad = 2 * scale
    draw.rectangle(
        (body[0] + pad, body[1] + pad, body[2] - pad, body[3] - pad),
        fill=ink,
    )


def draw_battery_charging_icon(
    draw: ImageDraw.ImageDraw, x: int, y: int, scale: int = 1, *, ink: int = 0
) -> None:
    body = _battery_body_rect(x, y, scale)
    draw.rectangle(body, outline=ink, width=max(1, scale))
    _draw_battery_tip(draw, body, scale, ink=ink)
    cx = (body[0] + body[2]) // 2
    cy = (body[1] + body[3]) // 2
    s = 4 * scale
    draw.polygon(
        [
            (cx, cy - s),
            (cx + s, cy + s // 2),
            (cx + s // 3, cy + s // 2),
            (cx, cy + s),
            (cx - s, cy - s // 2),
            (cx - s // 3, cy - s // 2),
        ],
        fill=ink,
    )


def draw_battery_area(
    img: Image.Image,
    draw: ImageDraw.ImageDraw,
    display: BatteryDisplay,
    *,
    width: int,
    font: ImageFont.ImageFont,
) -> None:
    if not display.show:
        return
    icon_x, icon_y, icon_scale = battery_icon_origin(width)
    bbox = battery_area_bbox(draw, display, width=width, font=font)
    dark_ratio = sample_region_dark_ratio(img, bbox)
    ink, use_plate = resolve_battery_contrast(dark_ratio)
    if use_plate:
        draw.rectangle(bbox, fill=255, outline=0, width=max(1, icon_scale))
        ink = 0

    if display.icon == "absent":
        draw_battery_absent_icon(draw, icon_x, icon_y, scale=icon_scale, ink=ink)
    elif display.icon == "full":
        draw_battery_full_icon(draw, icon_x, icon_y, scale=icon_scale, ink=ink)
    elif display.icon == "charging":
        draw_battery_charging_icon(draw, icon_x, icon_y, scale=icon_scale, ink=ink)
    else:
        draw_battery_low_icon(draw, icon_x, icon_y, scale=icon_scale, ink=ink)

    if display.label:
        label_x = icon_x - text_width(draw, display.label, font) - (8 * icon_scale)
        label_y = icon_y + (6 * icon_scale)
        draw.text((label_x, label_y), display.label, fill=ink, font=font)


def _battery_body_rect(x: int, y: int, scale: int) -> tuple[int, int, int, int]:
    w, h = 44 * scale, 20 * scale
    return (x, y, x + w, y + h)


def _draw_battery_tip(
    draw: ImageDraw.ImageDraw,
    body: tuple[int, int, int, int],
    scale: int,
    *,
    ink: int = 0,
) -> None:
    x0, y0, x1, y1 = body
    h = y1 - y0
    tip_w = 4 * scale
    draw.rectangle(
        (x1, y0 + (h // 3), x1 + tip_w, y0 + (2 * h // 3)),
        outline=ink,
        fill=ink,
    )


def draw_battery_absent_icon(
    draw: ImageDraw.ImageDraw, x: int, y: int, scale: int = 1, *, ink: int = 0
) -> None:
    """Battery outline with X — no cell connected."""
    body = _battery_body_rect(x, y, scale)
    draw.rectangle(body, outline=ink, width=max(1, scale))
    _draw_battery_tip(draw, body, scale, ink=ink)
    pad = 5 * scale
    x0, y0, x1, y1 = body
    draw.line((x0 + pad, y0 + pad, x1 - pad, y1 - pad), fill=ink, width=max(2, scale))
    draw.line((x1 - pad, y0 + pad, x0 + pad, y1 - pad), fill=ink, width=max(2, scale))


def list_sequence_frames(sequence_dir: Path) -> list[Path]:
    if not sequence_dir.is_dir():
        return []
    frames = [
        p
        for p in sequence_dir.iterdir()
        if p.is_file() and p.suffix.lower() in (".png", ".jpg", ".jpeg", ".bmp", ".webp")
    ]

    def frame_key(path: Path) -> tuple[int, str]:
        match = re.search(r"(\d+)$", path.stem)
        return (int(match.group(1)) if match else 0, path.name)

    return sorted(frames, key=frame_key)


def resolve_sequence_dir(cfg: dict, config_path: Path) -> Path:
    """Resolve image_sequence path relative to config.json's directory."""
    sequence_dir = Path(str(cfg.get("background", {}).get("sequence_dir", "image_sequence")))
    if sequence_dir.is_absolute():
        return sequence_dir
    base = config_path.parent if config_path.is_file() else Path.cwd()
    return (base / sequence_dir).resolve()


def background_sequence_enabled(cfg: dict) -> bool:
    """User toggle; default on when key is absent."""
    return bool(cfg.get("background", {}).get("enabled", True))


def pick_frame_from_history(
    frames: list[Path], period: str, history: dict
) -> Optional[tuple[Path, int]]:
    """
    One frame per refresh period, tracked in history.json:
      "sequence": { "day": "<period-key>", "index": 0 }
    Same period → same frame. New period → next frame (loops).
    First run ever → index 0.
    """
    if not frames:
        return None
    seq = history.get("sequence") or {}
    last_day = str(seq.get("day", "")).strip()
    try:
        last_index = int(seq.get("index", -1))
    except (TypeError, ValueError):
        last_index = -1

    if last_day == period and 0 <= last_index < len(frames):
        index = last_index
    elif last_day and 0 <= last_index < len(frames):
        index = (last_index + 1) % len(frames)
    else:
        index = 0

    history["sequence"] = {"day": period, "index": index, "file": frames[index].name}
    return frames[index], index


def load_background_frame(path: Path, width: int, height: int) -> Image.Image:
    """Load a frame and cover-crop to the panel size (1-bit)."""
    src = Image.open(path).convert("L")
    sw, sh = src.size
    scale = max(width / sw, height / sh)
    nw, nh = max(1, int(round(sw * scale))), max(1, int(round(sh * scale)))
    resample = getattr(Image, "Resampling", Image).LANCZOS
    src = src.resize((nw, nh), resample)
    left = max(0, (nw - width) // 2)
    top = max(0, (nh - height) // 2)
    src = src.crop((left, top, left + width, top + height))
    return src.convert("1")


def build_image(
    cfg: dict,
    today: dt.date,
    picks: dict[str, dict],
    battery_display: BatteryDisplay,
    width: int,
    height: int,
    background: Optional[Image.Image] = None,
) -> Image.Image:
    """Compose daily picks. With a frame: white plate + border. Plain white: no plate."""
    plain = background is None
    if background is not None:
        img = background.convert("1")
        if img.size != (width, height):
            img = img.resize((width, height))
    else:
        img = Image.new("1", (width, height), 255)
    draw = ImageDraw.Draw(img)
    margin_x = int(cfg["layout"]["margin_x"])
    intro_gap = int(cfg["layout"]["intro_gap"])
    item_block_gap = int(cfg["layout"]["item_block_gap"])
    item_max_lines = int(cfg["layout"]["item_max_lines"])
    text_pad = int(cfg["layout"].get("text_pad", 36))
    text_border = int(cfg["layout"].get("text_border", 4))
    title_size = int(cfg["font"]["title_size"])
    text_size_max = int(cfg["font"]["text_size_max"])
    text_size_min = int(cfg["font"]["text_size_min"])
    # Same type scale with/without frame — fit_item_lines already uses the width.
    # Plain mode drops the plate; slightly wider text column (no busy-frame gutters).
    if plain:
        margin_x = max(40, int(margin_x * 0.75))
        text_pad = max(16, int(text_pad * 0.6))
    max_text_width = width - (2 * margin_x) - (2 * text_pad)

    intro = choose_intro(cfg, today)
    font_title = load_font_for_text(intro, title_size)

    blocks: list[tuple[ImageFont.ImageFont, list[str], int]] = []
    blocks.append((font_title, [intro], intro_gap))

    for key, item in picks.items():
        line_text = format_line(category_label(key, cfg), item)
        item_font, lines = fit_item_lines(
            draw=draw,
            text=line_text,
            max_width=max_text_width,
            size_max=text_size_max,
            size_min=text_size_min,
            max_lines=item_max_lines,
        )
        blocks.append((item_font, lines, item_block_gap))

    total_h = 0
    max_line_w = 0
    for i, (font, lines, gap_after) in enumerate(blocks):
        lh = line_height(draw, font)
        for line in lines:
            total_h += lh + 8
            max_line_w = max(max_line_w, text_width(draw, line, font))
        total_h -= 8
        if i < len(blocks) - 1:
            total_h += gap_after

    content_w = max_line_w
    content_h = total_h
    plate_w = min(width - (2 * margin_x), content_w + (2 * text_pad))
    plate_h = content_h + (2 * text_pad)
    plate_x = (width - plate_w) // 2
    plate_y = (height - plate_h) // 2

    if not plain:
        # Solid white plate + black border so text never blends into the B/W frame.
        draw.rectangle(
            (plate_x, plate_y, plate_x + plate_w, plate_y + plate_h),
            fill=255,
            outline=0,
            width=max(1, text_border),
        )

    y = plate_y + text_pad
    for i, (font, lines, gap_after) in enumerate(blocks):
        lh = line_height(draw, font)
        for line in lines:
            tw = text_width(draw, line, font)
            x = plate_x + (plate_w - tw) // 2
            draw.text((x, y), line, fill=0, font=font)
            y += lh + 8
        y -= 8
        if i < len(blocks) - 1:
            y += gap_after

    battery_font = load_font(max(22, int(cfg["font"]["text_size_min"]) - 6))
    draw_battery_area(img, draw, battery_display, width=width, font=battery_font)
    return img


def prepare_epaper_image(img: Image.Image, width: int, height: int) -> Image.Image:
    """Convert to greyscale L and fit panel resolution."""
    out = img.convert("L")
    if out.size != (width, height):
        # LANCZOS is Image.Resampling.LANCZOS on Pillow>=9
        resample = getattr(Image, "Resampling", Image).LANCZOS
        out = out.resize((width, height), resample)
    return out


def try_write_epaper_it8951(img: Image.Image, vcom: float) -> None:
    from IT8951 import constants
    from IT8951.display import AutoEPDDisplay

    display = AutoEPDDisplay(vcom=vcom)
    try:
        panel_w, panel_h = display.width, display.height
        panel_img = prepare_epaper_image(img, panel_w, panel_h)
        display.frame_buf.paste(panel_img, (0, 0))
        display.draw_full(constants.DisplayModes.GC16)
    finally:
        # Put controller to sleep after refresh (keeps image; lowers HAT power)
        with contextlib.suppress(Exception):
            display.epd.sleep()


def try_write_epaper_waveshare(img: Image.Image, module_name: str) -> None:
    epd_module = __import__(f"waveshare_epd.{module_name}", fromlist=["EPD"])
    epd = epd_module.EPD()
    epd.init()
    epd.Clear()
    epd.display(epd.getbuffer(img))
    epd.sleep()


def try_write_epaper(
    img: Image.Image,
    backend: str,
    vcom: float,
    module_name: str,
) -> None:
    if backend == "it8951":
        try_write_epaper_it8951(img, vcom)
        return
    try_write_epaper_waveshare(img, module_name)


def main() -> int:
    args = parse_args()
    config_path = Path(args.config)
    json_path = Path(args.json)
    history_path = Path(args.history)

    cfg = load_config(config_path)
    validate_config(cfg)
    print("ready")
    data = load_json(json_path)
    history = load_history(history_path)
    now = dt.datetime.now()
    today = now.date()
    every = refresh_every(cfg)
    day_key = period_key(every, now)
    content_keys = list_category_keys(data)
    if not content_keys:
        raise ValueError(f"No category lists found in {json_path}")
    enabled_categories = enabled_category_keys(data, cfg)
    if not enabled_categories:
        raise ValueError(
            "No enabled categories: turn on at least one display.show.<key> "
            f"matching content.json ({', '.join(content_keys)})."
        )

    picks = dict(history.get("daily", {}).get(day_key, {}))
    seed = stable_seed_for_period(day_key)
    rng = random.Random(seed)
    for category in enabled_categories:
        if category in picks:
            continue
        picked = pick_one(
            data.get(category, []),
            category,
            rng,
            history,
            now,
            args.max_history_days,
        )
        picks[category] = {"item": picked, "key": item_key(picked)}
    # Drop stale categories from older configs / disabled keys.
    picks = {c: picks[c] for c in enabled_categories if c in picks}
    history.setdefault("daily", {})[day_key] = picks

    picked_items = {category: picks[category]["item"] for category in enabled_categories}
    print(f"Refresh: every={every} period={day_key}")
    log_daily_console(cfg, today, picked_items)

    background = None
    sequence_dir = resolve_sequence_dir(cfg, config_path)
    use_sequence = background_sequence_enabled(cfg)
    frames = list_sequence_frames(sequence_dir) if use_sequence else []
    if not use_sequence:
        print("Frame: disabled (background.enabled=false)")
    picked_frame = pick_frame_from_history(frames, day_key, history)
    if picked_frame is not None:
        frame_path, day_index = picked_frame
        print(f"Frame: {frame_path.name} ({day_index + 1}/{len(frames)})")
        background = load_background_frame(frame_path, args.width, args.height)
    elif use_sequence:
        print(f"Frame: none (no images in {sequence_dir})")

    if args.battery_absent:
        battery_status = BatteryStatus("absent", voltage_v=0.0)
        power = "battery"
        print("Battery: absent (override)")
    elif args.battery_percent is not None:
        pct = max(0, min(100, int(args.battery_percent)))
        state = (
            "low" if pct <= int(cfg.get("battery", {}).get("low_threshold_percent", 20)) else "ok"
        )
        battery_status = BatteryStatus(state, percent=pct)
        power = "battery"
        print(f"Battery: {pct}% (override)")
    else:
        battery_status = get_battery_status(cfg)
        power = "usb" if battery_status.state == "usb" else "battery"
        record_battery_sample(history, when=now, status=battery_status, power=power)
        days_left = estimate_days_left(history, cfg, now=now)
        if battery_status.state != "unknown":
            loc = locale_from_config(cfg)
            print(f"Battery: {format_battery_log(battery_status, days_left=days_left, locale=loc)}")
        else:
            print(
                "Battery: unknown (UART busy or no Vin) — "
                "no low/charge icon; shutdown may still run.",
                flush=True,
            )

    battery_display = resolve_battery_display(cfg, battery_status, history, now=now)
    if battery_display.show:
        extra = f" {battery_display.label}" if battery_display.label else ""
        print(f"Battery display: {battery_display.icon}{extra}")

    img = build_image(
        cfg=cfg,
        today=today,
        picks=picked_items,
        battery_display=battery_display,
        width=args.width,
        height=args.height,
        background=background,
    )
    img = finalize_image(img, cfg)
    if int(cfg.get("display", {}).get("rotate", 0)) == 180:
        print("Display: rotate=180")

    if args.write_epaper:
        try:
            write_epaper_image(img, cfg, args)
        except Exception as exc:
            print(f"E-paper update failed: {exc}")
            save_history(history_path, history)
            return 1

        save_history(history_path, history)

        battery_status, battery_display = wait_usb_full_and_refresh(
            cfg,
            args,
            history,
            today=today,
            picks=picked_items,
            background=background,
            battery_status=battery_status,
            battery_display=battery_display,
        )
        save_history(history_path, history)

        if should_shutdown_after_refresh(
            cfg,
            args,
            wrote_epaper=True,
            battery_status=battery_status,
            battery_display=battery_display,
        ):
            print("Shutting down (power.shutdown_after_refresh).")
            request_system_shutdown()
        return 0

    save_history(history_path, history)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
