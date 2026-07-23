#!/usr/bin/env python3
import argparse
import datetime as dt
import hashlib
import json
import random
import re
import subprocess
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from PIL import Image, ImageDraw, ImageFont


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
    return parser.parse_args()


def load_json(path: Path) -> Dict:
    # utf-8-sig strips a BOM if Windows editors added one
    with path.open("r", encoding="utf-8-sig") as f:
        return json.load(f)


def load_history(path: Path) -> Dict:
    if not path.exists():
        return {"daily": {}}
    with path.open("r", encoding="utf-8-sig") as f:
        return json.load(f)


def save_history(path: Path, data: Dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def default_config() -> Dict:
    return {
        "intro": "Let's discover or rediscover:",
        "intro_options": [
            "Let's discover or rediscover:",
            "Three picks for today:",
            "Today, I suggest:",
            "To watch, to listen, to follow:",
            "Today's selection:",
            "For today:",
        ],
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
            }
        },
        "battery": {
            "show_only_when_low": True,
            "low_threshold_percent": 20,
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
        },
        "refresh": {
            "every": "day",
            "at": "00:05",
        },
        "epaper": {
            "backend": "it8951",
            "vcom": -1.25,
            "waveshare_module": "epd7in8_V2",
        },
    }


def deep_merge(base: Dict, override: Dict) -> Dict:
    result = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = deep_merge(result[key], value)
        else:
            result[key] = value
    return result


def load_config(path: Path) -> Dict:
    cfg = default_config()
    if not path.exists():
        return cfg
    user_cfg = load_json(path)
    return deep_merge(cfg, user_cfg)


def validate_config(cfg: Dict) -> None:
    show = cfg["display"]["show"]
    if not (
        show.get("albums")
        or show.get("tracks")
        or show.get("movies")
        or show.get("shows")
    ):
        raise ValueError(
            "At least one of display.show.albums/tracks/movies/shows must be true."
        )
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


def refresh_every(cfg: Dict) -> str:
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


def load_font(size: int) -> ImageFont.ImageFont:
    """System font only (no custom fonts/ folder)."""
    candidates = (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
    )
    for path in candidates:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size)
            except Exception:
                continue
    return ImageFont.load_default()


def stable_seed_for_day(today: dt.date) -> int:
    return int(today.strftime("%Y%m%d"))


def item_key(item: Dict) -> str:
    payload = f"{item.get('title', '')}|{item.get('creator', '')}|{item.get('year', '')}"
    return hashlib.sha1(payload.encode("utf-8")).hexdigest()


def pick_one(
    pool: List[Dict],
    category: str,
    rng: random.Random,
    history: Dict,
    now: dt.datetime,
    max_history_days: int,
) -> Dict:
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


def get_battery_percent() -> Optional[int]:
    try:
        out = subprocess.check_output(
            ["vcgencmd", "get_throttled"],
            stderr=subprocess.DEVNULL,
            text=True,
        ).strip()
        _ = out
    except Exception:
        pass

    cap = Path("/sys/class/power_supply/BAT0/capacity")
    if cap.exists():
        try:
            return int(cap.read_text(encoding="utf-8").strip())
        except Exception:
            return None
    return None


def format_line(prefix: str, item: Dict) -> str:
    title = item.get("title", "Untitled")
    parts = [f"{prefix} {title}"]
    creator = item.get("creator")
    if creator:
        parts.append(f" - {creator}")
    year = item.get("year")
    if year is not None and str(year).strip() != "":
        parts.append(f" ({year})")
    return "".join(parts)


def log_daily_console(cfg: Dict, today: dt.date, picks: Dict[str, Dict]) -> None:
    """Print the same intro and item lines as the e-paper layout (for systemd logs)."""
    print(choose_intro(cfg, today))
    show_cfg = cfg["display"]["show"]
    for prefix, key in (
        ("Album :", "albums"),
        ("Musique :", "tracks"),
        ("Film :", "movies"),
        ("Série :", "shows"),
    ):
        if not show_cfg.get(key):
            continue
        print(format_line(prefix, picks[key]))


def line_height(draw: ImageDraw.ImageDraw, font: ImageFont.ImageFont) -> int:
    top, _, _, bottom = draw.textbbox((0, 0), "Ag", font=font)
    return max(1, bottom - top)


def wrap_text_to_width(
    draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont, max_width: int
) -> List[str]:
    words = text.split()
    if not words:
        return [""]
    lines: List[str] = []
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
) -> Tuple[ImageFont.ImageFont, List[str]]:
    for size in range(size_max, size_min - 1, -1):
        font = load_font(size)
        wrapped = wrap_text_to_width(draw, text, font, max_width)
        if len(wrapped) <= max_lines:
            return font, wrapped

    min_font = load_font(size_min)
    wrapped = wrap_text_to_width(draw, text, min_font, max_width)
    visible = wrapped[:max_lines]
    if wrapped and len(wrapped) > max_lines:
        visible[-1] = shorten_with_ellipsis(draw, visible[-1], min_font, max_width)
    return min_font, visible


def text_width(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont) -> int:
    left, _, right, _ = draw.textbbox((0, 0), text, font=font)
    return max(0, right - left)


def choose_intro(cfg: Dict, today: dt.date) -> str:
    options = cfg.get("intro_options") or []
    if isinstance(options, list) and options:
        return str(options[stable_seed_for_day(today) % len(options)])
    return str(cfg.get("intro", "Let's discover or rediscover:"))


def draw_battery_low_icon(draw: ImageDraw.ImageDraw, x: int, y: int, scale: int = 1) -> None:
    w, h = 44 * scale, 20 * scale
    tip_w = 4 * scale
    draw.rectangle((x, y, x + w, y + h), outline=0, width=max(1, scale))
    draw.rectangle(
        (x + w, y + (h // 3), x + w + tip_w, y + (2 * h // 3)),
        outline=0,
        fill=0,
    )
    pad = 2 * scale
    draw.rectangle(
        (x + pad, y + pad, x + (w * 2 // 10), y + h - pad),
        fill=0,
    )


def list_sequence_frames(sequence_dir: Path) -> List[Path]:
    if not sequence_dir.is_dir():
        return []
    frames = [
        p
        for p in sequence_dir.iterdir()
        if p.is_file() and p.suffix.lower() in (".png", ".jpg", ".jpeg", ".bmp", ".webp")
    ]

    def frame_key(path: Path) -> Tuple[int, str]:
        match = re.search(r"(\d+)$", path.stem)
        return (int(match.group(1)) if match else 0, path.name)

    return sorted(frames, key=frame_key)


def pick_frame_from_history(
    frames: List[Path], period: str, history: Dict
) -> Optional[Tuple[Path, int]]:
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
    cfg: Dict,
    today: dt.date,
    picks: Dict[str, Dict],
    battery_percent: Optional[int],
    width: int,
    height: int,
    background: Optional[Image.Image] = None,
) -> Image.Image:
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
    show_cfg = cfg["display"]["show"]
    battery_cfg = cfg["battery"]
    title_size = int(cfg["font"]["title_size"])
    text_size_max = int(cfg["font"]["text_size_max"])
    text_size_min = int(cfg["font"]["text_size_min"])
    # Plate is narrower so margins stay readable on busy frames.
    max_text_width = width - (2 * margin_x) - (2 * text_pad)

    font_title = load_font(title_size)
    intro = choose_intro(cfg, today)

    blocks: List[Tuple[ImageFont.ImageFont, List[str], int]] = []
    blocks.append((font_title, [intro], intro_gap))

    for prefix, key in (
        ("Album :", "albums"),
        ("Musique :", "tracks"),
        ("Film :", "movies"),
        ("Série :", "shows"),
    ):
        if not show_cfg.get(key):
            continue
        line_text = format_line(prefix, picks[key])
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

    low_threshold = int(battery_cfg["low_threshold_percent"])
    show_only_low = bool(battery_cfg["show_only_when_low"])
    if battery_percent is not None and ((show_only_low and battery_percent <= low_threshold) or (not show_only_low)):
        draw_battery_low_icon(draw, width - 180, 60, scale=2)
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
        try:
            display.epd.sleep()
        except Exception:
            pass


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
    enabled_categories = [
        c
        for c in ("albums", "tracks", "movies", "shows")
        if bool(cfg["display"]["show"].get(c))
    ]

    if day_key in history.get("daily", {}):
        picks = history["daily"][day_key]
    else:
        seed = stable_seed_for_period(day_key)
        rng = random.Random(seed)
        picks = {}
        for category in enabled_categories:
            picked = pick_one(
                data.get(category, []),
                category,
                rng,
                history,
                now,
                args.max_history_days,
            )
            picks[category] = {"item": picked, "key": item_key(picked)}
        history.setdefault("daily", {})[day_key] = picks

    for category in enabled_categories:
        if category not in picks:
            seed = stable_seed_for_period(day_key)
            rng = random.Random(seed + len(category))
            picked = pick_one(
                data.get(category, []),
                category,
                rng,
                history,
                now,
                args.max_history_days,
            )
            picks[category] = {"item": picked, "key": item_key(picked)}
            history.setdefault("daily", {})[day_key] = picks

    picked_items = {category: picks[category]["item"] for category in enabled_categories}
    print(f"Refresh: every={every} period={day_key}")
    log_daily_console(cfg, today, picked_items)

    background = None
    sequence_dir = Path(str(cfg.get("background", {}).get("sequence_dir", "image_sequence")))
    if not sequence_dir.is_absolute():
        sequence_dir = Path.cwd() / sequence_dir
    frames = list_sequence_frames(sequence_dir)
    picked_frame = pick_frame_from_history(frames, day_key, history)
    if picked_frame is not None:
        frame_path, day_index = picked_frame
        print(f"Frame: {frame_path.name} ({day_index + 1}/{len(frames)})")
        background = load_background_frame(frame_path, args.width, args.height)
    else:
        print(f"Frame: none (no images in {sequence_dir})")

    battery = get_battery_percent()
    img = build_image(
        cfg=cfg,
        today=today,
        picks=picked_items,
        battery_percent=battery,
        width=args.width,
        height=args.height,
        background=background,
    )

    if args.write_epaper:
        epaper_cfg = cfg.get("epaper", {})
        backend = (args.epaper_backend or epaper_cfg.get("backend") or "it8951").strip().lower()
        vcom = float(args.vcom if args.vcom is not None else epaper_cfg.get("vcom", -1.25))
        module_name = args.waveshare_module
        if module_name == "epd7in8_V2" and epaper_cfg.get("waveshare_module"):
            module_name = str(epaper_cfg["waveshare_module"])
        try:
            try_write_epaper(img, backend, vcom, module_name)
            print(f"E-paper update successful ({backend}, vcom={vcom}).")
        except Exception as exc:
            print(f"E-paper update failed: {exc}")
            save_history(history_path, history)
            return 1

    save_history(history_path, history)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
