# `app/` — e-paper refresh

| File | Role |
|------|------|
| `render_daily.py` | Main script |
| `i18n.py` | Loads `lang/*.json` (`locale` in `config.json`) |
| `categories.py` | Media pools = top-level lists in `content.json` |
| `hat_uart.py` | Battery from HAT `Vin_Voltage` |
| `battery_forecast.py` | Drain forecast + USB charge/full icons |
| `requirements.txt` | Pillow, pyserial |

Toggle categories with `display.show.<key>`; optional `display.labels` / `display.titles`. Language: `locale` `en` or `fr` (`lang/en.json`, `lang/fr.json`). Samples at repo root (`config.sample.json`, `content.sample.json`).

Run from **repo root**. CJK titles need `fonts-noto-cjk`. Full commands: root [`README.md`](../README.md).
