# Config reference (`config.json`)

Copy from [`config.sample.json`](config.sample.json). Local `config.json` is gitignored.  
Install / hardware: [`README.md`](README.md).

This file is a **key reference**. Behaviour that spans several keys is under **Workflows** below.

---

## Workflows

### Daily refresh (normal)

1. HAT wakes the Pi at `refresh.at` (when `every` is `day`).
2. `render_daily.py` picks content, draws the screen, writes e-paper.
3. If `power.shutdown_after_refresh` is `true` → Pi halts (HAT cuts 5 V; image stays).

### Low battery (on cell, no USB)

Icons only if UART read of `Vin` succeeds (not `unknown`).

| Condition | Screen |
| --------- | ------ |
| % ≤ `warn_percent` (default 40) | low icon |
| Forecast days left ≤ `warn_days_left` (default 2) | low icon + `~Nj` / `~Nd` |
| Drop ≥ `warn_drop_percent_24h` (default 15) between last two samples within `warn_drop_hours` (36 h) | low icon + `~1j` (rapid drain) |
| % OK and forecast OK | nothing |

Icon / `~Nj` sit top-right (outside the text plate). After the background frame is drawn, that zone is sampled: clearly dark → white ink; clearly light → black ink; mixed (≈35–65 % dark) → mini white plate + black ink.

### Plug HAT USB-C to charge

**Only the HAT USB-C port counts** (`Vin` ≥ `battery.uart.usb_voltage_threshold`). Pi PWR IN does **not** count as “charging” for icons / stay-on.

```text
Plug HAT USB-C
    → refresh (or next poll) reads Vin ≥ 4.5 V → state = usb
    → icon = charging
    → if skip_shutdown_while_usb_charging: Pi stays on
    → wait loop (usb_poll_minutes) until either:
         • usb_charge_hours since first USB sample → icon = full
           → one more e-paper refresh with “full”
           → then halt (if shutdown_after_refresh)
         • USB unplugged → stop waiting
         • usb_charge_wait_hours elapsed → halt anyway
```

| Key | Role in this flow |
| --- | ----------------- |
| `show_usb_status` | Draw charging / full icons |
| `usb_charge_hours` | Only rule for “full” (default 6 h) |
| `skip_shutdown_while_usb_charging` | No halt while USB and not yet full |
| `refresh_when_usb_full` | Enable the wait + final refresh |
| `usb_poll_minutes` | How often to re-check |
| `usb_charge_wait_hours` | Safety timeout |

`full_percent` is **not** used for USB (5 V on Vin is not cell %).

### UART / setup button

`displayyy-setup-button` and battery reads share `/dev/serial0`.  
During a read, the app sets `/tmp/displayyy-uart-pause` so the listener releases the port (no sudo).  
If reads stay `unknown` → no battery/charge icons. After deploying `app/hat_uart.py` + `setup/button_listener.py`, restart `displayyy-setup-button`.

---

## Top-level

| Key | Type | Notes |
| --- | ---- | ----- |
| `intro` | string | Active intro line |
| `intro_options` | string[] | Pool; one per day |
| `locale` | `en` · `fr` | Labels / wizard / intro pool |

---

## `font`

| Key | Default | Meaning |
| --- | ------- | ------- |
| `title_size` | `70` | Intro size |
| `text_size_max` | `55` | Item lines start here |
| `text_size_min` | `35` | Floor |

Wizard presets (Content step): **small** 56/42/28 · **normal** 70/55/35 · **large** 84/66/42.

---

## `display`

| Key | Default | Meaning |
| --- | ------- | ------- |
| `show.<key>` | `true` | Include category in daily pick |
| `rotate` | `0` | `0` or `180` |
| `labels.<key>` | from `locale` | E-paper prefix |
| `titles.<key>` | from `locale` | Wizard titles |

At least one `show.*` must stay on.

---

## `layout`

| Key | Default | Meaning |
| --- | ------- | ------- |
| `margin_x` | `80` | Side margin |
| `intro_gap` | `80` | Under intro |
| `item_block_gap` | `26` | Between items |
| `item_max_lines` | `2` | Wrap limit |
| `text_pad` | `36` | Inside plate |
| `text_border` | `4` | Plate outline (plain mode: ignored) |

---

## `background`

| Key | Default | Meaning |
| --- | ------- | ------- |
| `sequence_dir` | `"image_sequence"` | Frame folder |
| `enabled` | `true` | Use frames when folder has images |

Off or empty folder → plain white, no text plate.  
Extensions: `.png` `.jpg` `.jpeg` `.bmp` `.webp`. One frame per refresh period (`history.json` → `sequence`).

---

## `refresh`

| Key | Default | Meaning |
| --- | ------- | ------- |
| `every` | `"day"` | `day` · `hour` · `minute` |
| `at` | `"00:05"` | Local wake time when `every` is `day` |

Also: systemd (`apply_schedule.py`) + HAT `Period_Time`. See README.

---

## `power`

| Key | Default | Meaning |
| --- | ------- | ------- |
| `shutdown_after_refresh` | `false` in sample | Halt after successful e-paper write |

Production on battery: `true`. Dev: `false` or stop `displayyy.timer`.  
Also settable in the wizard (**Power** step).

---

## `battery` (keys)

| Key | Default | Meaning |
| --- | ------- | ------- |
| `low_threshold_percent` | `20` | UART state `"low"` |
| `warn_percent` | `40` | Show low icon at/below (wizard: 30 / 40 / 50) |
| `warn_days_left` | `2` | Low icon + days label if forecast ≤ N |
| `warn_drop_percent_24h` | `15` | Warn if last two samples dropped ≥ N % |
| `warn_drop_hours` | `36` | Max gap between those samples (daily refresh slack) |
| `charge_jump_percent` | `10` | % rise → new drain streak (post-charge) |
| `forecast_enabled` | `true` | Use drain samples |
| `forecast_samples` | `7` | Max samples for slope |
| `reserve_percent` | `20` | Forecast floor |
| `show_usb_status` | `true` | USB icons |
| `full_percent` | `95` | Unused for USB |
| `usb_charge_hours` | `6` | Hours on USB → full |
| `skip_shutdown_while_usb_charging` | `true` | Stay on while charging |
| `refresh_when_usb_full` | `true` | Wait → full refresh → halt |
| `usb_poll_minutes` | `15` | Poll interval |
| `usb_charge_wait_hours` | `12` | Max wait |
| `show_absent_icon` | `true` | ⊗ when no cell |

### `battery.uart`

| Key | Default | Meaning |
| --- | ------- | ------- |
| `device` | `/dev/serial0` | UART path |
| `baud` | `115200` | Baud |
| `timeout_seconds` | `4` | Read timeout |
| `voltage_min` | `3.3` | 0% map |
| `voltage_max` | `4.2` | 100% map |
| `voltage_absent_max` | `3.0` | Below → absent |
| `usb_voltage_threshold` | `4.5` | At/above → USB |

On battery: `percent ≈ (Vin − min) / (max − min) × 100`.  
Forecast: latest **post-charge** streak (split when % jumps up > `charge_jump_percent`); also rapid drop between last two samples. Takes the **shorter** estimate. Samples in `history.json` → `battery.samples`.

---

## `setup`

| Key | Default | Meaning |
| --- | ------- | ------- |
| `timezone` | e.g. `Europe/Paris` | timedatectl |
| `wifi_enabled` | `true` | Boot preference |
| `bluetooth_enabled` | `true` | Same |

---

## `epaper`

| Key | Default | Meaning |
| --- | ------- | ------- |
| `backend` | `"it8951"` | Writer |
| `vcom` | `-1.25` | Must match FPC sticker |
| `waveshare_module` | `"epd7in8_V2"` | When used |

---

## Screen sketch

```text
+-----------------------------------------------------------+
|                                               [battery?]  |
|              intro line                                   |
|                 <label> : title - creator …               |
+-----------------------------------------------------------+
```

Frames + `background.enabled` → plate over frame. Else plain white.
