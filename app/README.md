# `app/` — e-paper refresh

Daily picks, image render, IT8951 write, battery icons (UART), optional shutdown.

| File | Role |
|------|------|
| `render_daily.py` | Main script |
| `categories.py` | Discover media pools from `content.json` keys |
| `hat_uart.py` | Battery from HAT `Vin_Voltage` + charge current |
| `battery_forecast.py` | Drain forecast + USB Charge/Plein display |
| `requirements.txt` | Pillow, pyserial |

Categories are whatever top-level **lists** exist in `content.json` (e.g. `albums`, `movies`, or a new `podcasts`). Enable/disable via `display.show.<key>`; optional French labels via `display.labels` / `display.titles`.

Samples live at the **repo root**: `config.sample.json`, `content.sample.json` (copy to `config.json` / `content.json`).

Run from the **repo root** (so `image_sequence/` and `config.json` resolve):

```bash
cd ~/displayyy
python3 app/render_daily.py --config config.json --json content.json --history history.json --write-epaper --no-shutdown-after-refresh
```

Japanese / CJK titles need a CJK font (otherwise □ squares):

```bash
sudo apt install -y fonts-noto-cjk
```
