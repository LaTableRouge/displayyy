"""Render setup instructions on the e-paper panel."""

from __future__ import annotations

import sys
import traceback
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "app"))

from render_daily import load_config, load_font, try_write_epaper  # noqa: E402


def _font(size: int) -> ImageFont.ImageFont:
    return load_font(size)


def _text_width(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont) -> int:
    try:
        return int(draw.textlength(text, font=font))
    except Exception:
        box = draw.textbbox((0, 0), text, font=font)
        return int(box[2] - box[0])


def render_setup_image(
    ssid: str,
    portal_url: str,
    password: str = "displayyy1",
    width: int = 1872,
    height: int = 1404,
) -> Image.Image:
    img = Image.new("L", (width, height), 255)
    draw = ImageDraw.Draw(img)
    title_font = _font(64)
    label_font = _font(40)
    value_font = _font(56)
    hint_font = _font(36)

    url_host = portal_url.replace("http://", "").replace("https://", "").rstrip("/")

    y = 80
    title = "Configuration rapide"
    draw.text(
        ((width - _text_width(draw, title, title_font)) // 2, y), title, fill=0, font=title_font
    )
    y += 110

    blocks = [
        ("1. Connectez votre telephone au Wi-Fi", None),
        ("SSID", ssid),
        ("Mot de passe", password),
        ("2. Ouvrez le portail (ou attendez le popup)", None),
        ("URL", url_host),
    ]

    for label, value in blocks:
        if value is None:
            y += 20
            draw.text((100, y), label, fill=0, font=label_font)
            y += 60
            continue
        draw.text((100, y), label, fill=0, font=hint_font)
        y += 48
        # Emphasize SSID / URL
        tw = _text_width(draw, value, value_font)
        draw.rectangle((90, y - 8, 90 + tw + 40, y + 70), outline=0, width=4)
        draw.text((110, y), value, fill=0, font=value_font)
        y += 100

    footer = "Le portail s'ouvre souvent tout seul apres connexion."
    draw.text((100, height - 120), footer, fill=0, font=hint_font)
    return img.convert("1")


def write_setup_screen(
    ssid: str,
    portal_url: str,
    config_path: Path,
    password: str = "displayyy1",
) -> None:
    cfg = load_config(config_path)
    epaper = cfg.get("epaper", {})
    backend = str(epaper.get("backend", "it8951"))
    vcom = float(epaper.get("vcom", -1.25))
    module = str(epaper.get("waveshare_module", "epd7in8_V2"))
    rotate = int(cfg.get("display", {}).get("rotate", 0))

    print(f"Writing setup screen: ssid={ssid!r} url={portal_url!r} rotate={rotate}", flush=True)
    img = render_setup_image(ssid, portal_url, password=password)
    if rotate == 180:
        img = img.rotate(180, expand=True)
    try_write_epaper(img, backend, vcom, module)
    print(f"Setup screen written OK ({ssid})", flush=True)


def main() -> int:
    import argparse

    parser = argparse.ArgumentParser(description="Show setup instructions on e-paper.")
    parser.add_argument("--ssid", required=True)
    parser.add_argument("--url", required=True)
    parser.add_argument("--password", default="displayyy1")
    parser.add_argument("--config", default=str(REPO_ROOT / "config.json"))
    args = parser.parse_args()
    try:
        write_setup_screen(args.ssid, args.url, Path(args.config), password=args.password)
    except Exception:
        traceback.print_exc()
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
