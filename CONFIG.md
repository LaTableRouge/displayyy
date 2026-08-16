# Config reference (`config.json`)

Copy from [`config.sample.json`](config.sample.json). Local `config.json` is gitignored.

Full install / hardware guide: [`README.md`](README.md).

---

## How keys relate

```mermaid
flowchart TB
  subgraph content [Content]
    intro["intro / intro_options"]
    show["display.show.*"]
    labels["display.labels.*"]
    titles["display.titles.*"]
  end

  subgraph look [Look]
    font["font.*"]
    layout["layout.*"]
    bg["background.enabled + sequence_dir"]
    rotate["display.rotate"]
  end

  subgraph schedule [Schedule and power]
    refresh["refresh.every / refresh.at"]
    power["power.shutdown_after_refresh"]
  end

  subgraph battery [Battery area]
    warn["warn_percent / warn_days_left"]
    usb["USB charge wait / full heuristics"]
    uart["battery.uart.* → Vin"]
  end

  subgraph hw [Hardware]
    epaper["epaper.*"]
    setup["setup.*"]
  end

  show --> picks[Daily picks]
  intro --> picks
  picks --> render[render_daily.py]
  font --> render
  layout --> render
  bg --> render
  rotate --> render
  uart --> batteryIcon[Top-right icons]
  warn --> batteryIcon
  usb --> batteryIcon
  batteryIcon --> render
  refresh --> timer[displayyy.timer + HAT wake]
  power --> halt[Halt after write]
  render --> epaper
  render --> halt
```

**Plain vs decorated screen**

```mermaid
flowchart LR
  frames{image_sequence has images?}
  frames -->|no| plain[White bg · no text plate]
  frames -->|yes| en{background.enabled?}
  en -->|true| plate[Frame + white plate + border]
  en -->|false| plain
```

---

## Top-level

| Key             | Type        | Default / notes                                                     |
| --------------- | ----------- | ------------------------------------------------------------------- |
| `intro`         | string      | Active intro line (often first of `intro_options`)                  |
| `intro_options` | string[]    | Pool; one chosen per day (wizard can edit)                          |
| `locale`        | `en` · `fr` | Wizard + default e-paper labels / intro pool (`lang/<locale>.json`) |

---

## `font`

| Key             | Default | Meaning                              |
| --------------- | ------- | ------------------------------------ |
| `title_size`    | `70`    | Intro line size                      |
| `text_size_max` | `55`    | Item lines start here, shrink to fit |
| `text_size_min` | `35`    | Floor for item lines                 |

Same sizes with or without a background frame. Plain mode only drops the plate and widens margins slightly.

---

## `display`

| Key            | Default                              | Meaning                                                               |
| -------------- | ------------------------------------ | --------------------------------------------------------------------- |
| `show.<key>`   | `true` for known `content.json` keys | Include that category in the daily pick                               |
| `rotate`       | `0`                                  | `0` or `180` (wizard)                                                 |
| `labels.<key>` | built-in for `locale`                | E-paper prefix; stock values follow `locale`, custom strings are kept |
| `titles.<key>` | built-in for `locale`                | Wizard checkbox titles (same override rule)                           |

Empty `show` (all off) is rejected on apply — at least one category stays on.

---

## `layout`

| Key              | Default | Meaning                                     |
| ---------------- | ------- | ------------------------------------------- |
| `margin_x`       | `80`    | Side margin (px)                            |
| `intro_gap`      | `80`    | Space under intro                           |
| `item_block_gap` | `26`    | Space between items                         |
| `item_max_lines` | `2`     | Wrap limit per item                         |
| `text_pad`       | `36`    | Padding inside the text plate               |
| `text_border`    | `4`     | Plate outline width (ignored in plain mode) |

---

## `background`

| Key            | Default            | Meaning                                      |
| -------------- | ------------------ | -------------------------------------------- |
| `sequence_dir` | `"image_sequence"` | Frame folder (relative to repo / config dir) |
| `enabled`      | `true`             | Use frames when the folder has images        |

Wizard shows **Background** only if the folder contains images. Off → same plain layout as a missing folder.

Supported extensions: `.png`, `.jpg`, `.jpeg`, `.bmp`, `.webp`. One frame advanced per refresh period (`history.json` → `sequence`).

---

## `refresh`

| Key     | Default   | Meaning                                          |
| ------- | --------- | ------------------------------------------------ |
| `every` | `"day"`   | `day` · `hour` · `minute` (test only)            |
| `at`    | `"00:05"` | Local wake / calendar time when `every` is `day` |

Also drives systemd (`apply_schedule.py`) and HAT `Period_Time` (patch + flash). See README § _Why is refresh.at in three places?_.

---

## `power`

| Key                      | Default           | Meaning                               |
| ------------------------ | ----------------- | ------------------------------------- |
| `shutdown_after_refresh` | `false` in sample | Halt after a successful e-paper write |

Production battery use: set `true`. Dev: keep `false` or stop `displayyy.timer`.

---

## `battery`

### Icons (when drawn)

| Situation                       | Icon                            |
| ------------------------------- | ------------------------------- |
| On battery, level OK            | _(nothing)_                     |
| On battery, warning             | low (+ optional `~Nd` / `~N j`) |
| HAT USB (`Vin` ≥ threshold)     | charging → full                 |
| No cell (`Vin` &lt; absent max) | absent ⊗                        |

### Keys

| Key                                | Default | Meaning                                                |
| ---------------------------------- | ------- | ------------------------------------------------------ |
| `low_threshold_percent`            | `20`    | UART state `"low"` at or below this %                  |
| `warn_percent`                     | `30`    | Show low icon at or below this %                       |
| `warn_days_left`                   | `2`     | Show low icon (+ days-left label) if forecast ≤ N days |
| `forecast_enabled`                 | `true`  | Use `history.json` drain samples                       |
| `forecast_samples`                 | `7`     | Max recent samples for the slope                       |
| `reserve_percent`                  | `20`    | Forecast target floor                                  |
| `show_usb_status`                  | `true`  | Charging / full icons on USB                           |
| `full_percent`                     | `95`    | Treat last cell % as full                              |
| `usb_charge_hours`                 | `6`     | Hours on USB → treat as full                           |
| `skip_shutdown_while_usb_charging` | `true`  | Do not halt while icon is `charging`                   |
| `refresh_when_usb_full`            | `true`  | Poll until full, refresh once, then halt               |
| `usb_poll_minutes`                 | `15`    | Poll interval while waiting                            |
| `usb_charge_wait_hours`            | `12`    | Max wait, then halt anyway                             |
| `show_absent_icon`                 | `true`  | Draw ⊗ when no cell                                    |

**USB detection** uses HAT **USB-C** (`Vin`), not Pi PWR IN. Skip-shutdown only applies when state is `usb` **and** icon is still `charging` (not `full`).

### `battery.uart`

| Key                     | Default        | Meaning        |
| ----------------------- | -------------- | -------------- |
| `device`                | `/dev/serial0` | UART path      |
| `baud`                  | `115200`       | Baud rate      |
| `timeout_seconds`       | `4`            | Read timeout   |
| `voltage_min`           | `3.3`          | 0% map         |
| `voltage_max`           | `4.2`          | 100% map       |
| `voltage_absent_max`    | `3.0`          | Below → absent |
| `usb_voltage_threshold` | `4.5`          | At/above → USB |

`percent ≈ (Vin − min) / (max − min) × 100` while in the battery band.

Forecast (days left): need ≥ 2 on-battery samples with a **drop** in %; rate = drop / elapsed days; days = `(current% − reserve) / rate`.

Samples: `history.json` → `battery.samples`.

During each UART read, `displayyy-setup-button.service` is stopped briefly so it does not lock `/dev/serial0` (otherwise status becomes `unknown` and no battery icon is drawn).

---

## `setup`

| Key                 | Default             | Meaning                                 |
| ------------------- | ------------------- | --------------------------------------- |
| `timezone`          | e.g. `Europe/Paris` | Wizard / timedatectl                    |
| `wifi_enabled`      | `true`              | Preference at boot (`displayyy-radios`) |
| `bluetooth_enabled` | `true`              | Same                                    |

---

## `epaper`

| Key                | Default        | Meaning                         |
| ------------------ | -------------- | ------------------------------- |
| `backend`          | `"it8951"`     | Writer backend                  |
| `vcom`             | `-1.25`        | **Must match FPC sticker**      |
| `waveshare_module` | `"epd7in8_V2"` | Waveshare module name when used |

---

## On-screen layout (sketch)

```text
+-----------------------------------------------------------+
|                                               [battery?]  |
|              intro line                                   |
|                 <label> : title - creator …               |
|                 (one block per enabled show key)          |
+-----------------------------------------------------------+
```

With frames + `background.enabled`: white plate + border over the daily frame.  
Without: plain white, no plate.
