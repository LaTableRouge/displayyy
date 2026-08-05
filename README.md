# Displayyy

Daily media picks on a **Raspberry Pi Zero 2 W** + **Waveshare 7.8″ e-paper** (IT8951): one album, one track, one movie, one show per refresh, with an optional Bad Apple background frame.

---

## Layout

```text
displayyy/
  README.md              ← this file (full guide)
  config.json            ← local (gitignored)
  content.json           ← local
  history.json           ← local
  image_sequence/        ← local background frames
  lists/                 ← local content generators
  app/                   ← e-paper refresh  → app/README.md
  setup/                 ← captive portal wizard → setup/README.md
  hat/                   ← HAT firmware helpers → hat/README.md
  systemd/               ← timer + service → systemd/README.md
  docker/                ← pre-commit hook image (laptop)
  scripts/git-hooks/     ← Docker-backed git hooks
```

Three folders only — each has a short README. Runtime data stays at the **repo root** so paths on the Pi stay simple.

### Dev tooling (laptop)

Git hooks run **inside Docker** (pre-commit + Ruff + Prettier + djLint) so tooling stays off the host.

```bash
./scripts/git-hooks/install.sh
# On main, skip the branch guard when linting everything:
SKIP=no-commit-to-branch docker compose run --rm hooks run --all-files
```

Lints: Python (Ruff), CSS/JSON (Prettier), HTML/Jinja (`setup/templates`, djLint). Commit messages use **commitlint** (same Conventional Commits style as Husky). Branch names: `feature/…`, `fix/…`, `chore/…`, etc. Direct commits on `main`/`master` are blocked.

---

## Releases & updates

Tag a version on GitHub → Actions builds a **runtime-only** package (no READMEs, no linters/docker/hooks, no local `config.json` / `content.json` / `image_sequence`).

### Publish (laptop)

```bash
git checkout main
git pull
git tag v0.2.0
git push origin v0.2.0
```

Release assets: `displayyy-v0.2.0.tar.gz` / `.zip` containing `app/`, `setup/`, `hat/`, `systemd/`, samples, `VERSION`, `scripts/update-from-release.sh`.

### Update the Pi

From the install root (`~/displayyy`):

```bash
# first time after installing from git, or after copying the script once:
chmod +x scripts/update-from-release.sh

./scripts/update-from-release.sh          # latest
./scripts/update-from-release.sh v0.2.0   # specific tag
```

Keeps: `config.json`, `content.json`, `history.json`, `image_sequence/`.  
Overwrites: code trees + sample configs. Refreshes systemd units under `/etc` if they already exist (needs sudo).

---

## How it works

```text
HAT RTC wakes Pi at refresh.at (e.g. 00:05)
    → Pi boots (~1–2 min)
    → displayyy.timer runs app/render_daily.py
    → new picks + frame written to e-paper
    → Pi shuts down (power.shutdown_after_refresh)
    → HAT cuts 5 V — panel keeps the image
```

Between refreshes the e-paper needs almost no power. The Pi should be off most of the time.

| Step | What | Where |
|------|------|--------|
| **A** | PWR button + “Pi running” pin (BCM 21) | HAT firmware + `waveshare-shutdown.service` |
| **B** | Auto `shutdown` after each refresh | `config.json` → `power.shutdown_after_refresh` |
| **C** | Scheduled wake + cut 5 V after halt | HAT `Period_Time` + `hat/patch_auto_powercut.py` |
| **D** | Setup wizard (captive portal) | `setup/` + short PWR press (`hat/patch_setup_button.py`) |

---

## Why is `refresh.at` in three places?

You only **edit** the time in `config.json`. It still shows up elsewhere because three separate systems run the schedule — and only the Pi can read JSON.

| System | Hardware | Reads `config.json`? | What it does |
|--------|----------|----------------------|--------------|
| `app/render_daily.py` | Raspberry Pi | Yes | Picks content and writes the e-paper |
| `displayyy.timer` | Raspberry Pi (systemd) | No | Runs the refresh on a schedule |
| `Period_Time.c` | HAT RP2040 (firmware) | No | Powers the Pi on at wake time |

### `config.json` — what you edit

```json
"refresh": {
  "every": "day",
  "at": "00:05"
}
```

This is the **single source of truth**. Change the time here, then sync the two copies below.

### `displayyy.timer` — when to refresh *if the Pi is on*

systemd does not read JSON. It only understands unit files such as:

```ini
OnCalendar=*-*-* 00:05:00
OnBootSec=2min
```

`systemd/apply_schedule.py` copies `refresh.every` / `refresh.at` from `config.json` into `/etc/systemd/system/displayyy.timer`:

```bash
sudo python3 ~/displayyy/systemd/apply_schedule.py --config ~/displayyy/config.json --restart
```

Run that after every change to `refresh` in config. Do not edit the timer by hand.

`OnBootSec=2min` matters for battery use: the HAT wakes the Pi → Linux boots → **two minutes later** the refresh runs (Wi‑Fi, SPI, etc. need time). `OnCalendar` is a backup if the Pi happens to stay on past midnight.

### `Period_Time.c` — when to *power the Pi on*

The HAT has its own microcontroller and RTC. It never sees `config.json`. Waveshare stores the wake time in **compiled firmware** (`Power_On_Time`).

`hat/hat_period_time_config.py` reads `config.json` and **writes** the times into `~/Power-Management-HAT-B/examples/Period_Time.c`. You still rebuild and flash the HAT (Waveshare limitation — the RP2040 does not read JSON).

### How they work together

```text
Pi is OFF at 00:05
  → displayyy.timer alone would do nothing (systemd is not running)
  → HAT Period_Time turns 5 V on at Power_On_Time

Pi boots
  → OnBootSec=2min fires displayyy.service → app/render_daily.py
  → power.shutdown_after_refresh halts the Pi
  → HAT cuts 5 V until the next wake
```

| Piece | Role |
|-------|------|
| HAT `Power_On_Time` | Turn power on (hardware wake) |
| `OnBootSec=2min` | Run refresh after boot |
| `OnCalendar` | Extra trigger if the Pi stayed on |
| `power.shutdown_after_refresh` | Shut down after a successful refresh |

### After changing `refresh.at`

```bash
# 1. Pi schedule
sudo python3 ~/displayyy/systemd/apply_schedule.py --config ~/displayyy/config.json --restart

# 2. HAT wake (patches Period_Time.c, then make + flash)
cd ~/displayyy
python3 hat/hat_period_time_config.py --config config.json
cd ~/Power-Management-HAT-B/build && make -j1
# then openocd flash (Pi PWR IN)
```

---

## Fresh Pi setup (checklist)

Use **Raspberry Pi OS Desktop** (not Lite). Hostname `displayyy`, user `admin`, SSH on, Wi‑Fi 2.4 GHz.

### Hardware stack (power off when changing HATs)

```text
Pi Zero 2 W → Power Management HAT (B) → IT8951 HAT → FPC panel
```

- CR1220 on the HAT is **optional** (RTC clock backup if the HAT loses all power). Not required if USB/battery keeps the HAT powered.
- `epaper.vcom` in config must match the FPC sticker (e.g. `-1.25`).

### 1. OS + network

```bash
sudo raspi-config   # timezone Europe/Paris, SPI on
sudo usermod -aG spi,gpio,dialout admin
```

Set a **static IPv4** early (`nmcli` or router DHCP reservation) so SSH works after wake.

### 2. Packages + IT8951 driver

```bash
sudo apt update
sudo apt install -y python3-pip python3-pil python3-numpy python3-serial git fonts-dejavu-core fonts-noto-cjk openocd
cd ~
git clone https://github.com/GregDMeyer/IT8951.git IT8951-python
cd IT8951-python
python3 -m pip install --break-system-packages "./[rpi]"
```

### 3. Copy project to the Pi

```powershell
scp -r app hat systemd README.md config.sample.json content.sample.json `
  admin@192.168.1.45:~/displayyy/
```

On the Pi:

```bash
mkdir -p ~/displayyy
cp ~/displayyy/config.sample.json ~/displayyy/config.json
# edit config.json, copy content.json + image_sequence/ to ~/displayyy/
```

### 4. Test the display

```bash
cd ~/displayyy
python3 app/render_daily.py --config config.json --json content.json --history history.json \
  --write-epaper --no-shutdown-after-refresh
```

### 5. Schedule

```bash
sudo cp ~/displayyy/systemd/displayyy.service ~/displayyy/systemd/displayyy.timer /etc/systemd/system/
sudo python3 ~/displayyy/systemd/apply_schedule.py --config ~/displayyy/config.json --restart
```

`refresh.every`: `day` (at `refresh.at`), `hour`, or `minute` (testing only).

### 6. Auto shutdown after refresh (Step B)

In `config.json`:

```json
"power": { "shutdown_after_refresh": true }
```

```bash
echo 'admin ALL=(ALL) NOPASSWD: /usr/sbin/shutdown, /sbin/shutdown' | sudo tee /etc/sudoers.d/displayyy
sudo chmod 440 /etc/sudoers.d/displayyy
```

### 7. HAT soft-shutdown listener (Step A)

```bash
mkdir -p ~/bin/PowerManagementHAT
wget -O ~/bin/PowerManagementHAT/StatusDetection.py \
  https://raw.githubusercontent.com/waveshare/Power-Management-HAT/master/StatusDetection.py

sudo tee /etc/systemd/system/waveshare-shutdown.service >/dev/null <<'EOF'
[Unit]
Description=Waveshare Power HAT shutdown monitor
After=multi-user.target

[Service]
Type=simple
ExecStart=/usr/bin/python3 /home/admin/bin/PowerManagementHAT/StatusDetection.py
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF

sudo systemctl enable --now waveshare-shutdown.service
```

Long PWR (~3–7 s) → Pi soft shutdown → HAT cuts power.

This script also holds **BCM 21 HIGH** (“Pi running”). Without it, firmware auto-cut after `shutdown` cannot tell the Pi is online vs offline.

---

## Power Management HAT — firmware (Step C)

Wiki: [Power Management HAT (B)](https://www.waveshare.com/wiki/Power_Management_HAT_(B))
Source: [waveshareteam/Power-Management-HAT-B](https://github.com/waveshareteam/Power-Management-HAT-B)

Details also in [`hat/README.md`](hat/README.md).

### One-time: Pico SDK on the Pi

Pi Zero 2 W has little RAM — use `make -j1` and add **1 GB swap** if the build is killed:

```bash
sudo fallocate -l 1G /swapfile && sudo chmod 600 /swapfile && sudo mkswap /swapfile && sudo swapon /swapfile
cd ~
git clone https://github.com/waveshareteam/Power-Management-HAT-B.git
# pico_setup.sh + openocd — see Waveshare wiki if not done yet
```

### Enable UART (battery % + RTC debug)

```bash
sudo raspi-config nonint do_serial 2   # hardware UART on, login shell off
sudo reboot
timeout 5 cat /dev/serial0             # expect Vin_Voltage / Now_time lines
```

Battery % comes from **UART**, not Pi I2C (`i2cdetect` empty is normal).

### Firmware layout

Only **one** demo `.c` file can be compiled (linker conflict otherwise):

```bash
cd ~/Power-Management-HAT-B/examples
mv Button_Ctr.c Button_Ctr.c.off
mv Cycle.c Cycle.c.off
```

Use the reference main (schedule + PWR button):

```bash
cp ~/displayyy/hat/hat_firmware_main.c ~/Power-Management-HAT-B/Power_Management_HAT.c
```

### Set wake times

**Production** (matches `refresh.at`) — patches `Period_Time.c` automatically:

```bash
cd ~/displayyy
python3 hat/hat_period_time_config.py --config config.json
```

**Test** (wake in 10 minutes):

```bash
python3 hat/hat_period_time_config.py --test-in-minutes 10
```

Print without writing: add `--print-only`.

### Build + flash

Power the Pi from **Pi PWR IN** while flashing (HAT reset can cut power). Avoid `rm -rf build/` unless needed — it forces a long rebuild.

```bash
cd ~/Power-Management-HAT-B/build
make -j1
openocd -f interface/raspberrypi-swd.cfg -f target/rp2040.cfg \
  -c "program ./Power_Management_HAT.elf verify reset exit"
```

Then unplug **Pi PWR IN** and run on **HAT battery / HAT USB** for the wake test.

### Test the full cycle

```bash
sudo systemctl stop displayyy.timer          # optional while testing
sudo shutdown -h now
```

Wait for HAT wake → ~2 min → screen updates → shutdown.

When OK, flash production times (`hat/hat_period_time_config.py` without `--test-in-minutes`).

### Cut 5 V when the Pi shuts down (do this once)

Stock firmware only cuts power at `Power_Off_Time` (e.g. 00:20). If you shut down at 17:30, the display HAT stays powered until midnight — and the overnight wake can get stuck.

Requires Step A (`waveshare-shutdown.service`) so the Running pin (BCM 21) is HIGH while Linux is up.

```bash
systemctl is-active waveshare-shutdown.service   # expect: active
cd ~/displayyy
python3 hat/patch_auto_powercut.py
python3 hat/hat_period_time_config.py --config config.json   # refresh Set_Time = now
cd ~/Power-Management-HAT-B/build && make -j1
# flash (Pi PWR IN), then unplug Pi PWR IN
```

After that, ~6 seconds after Linux halts, Power + screen HAT LEDs should go off (STA may keep blinking).

### Setup wizard (captive portal)

Short **PWR press** (after `hat/patch_setup_button.py` + flash) → hotspot `Displayyy-XXXX` / password `displayyy1` → phone wizard.

```bash
sudo apt install -y python3-flask
pip3 install --break-system-packages -r setup/requirements.txt
python3 hat/patch_setup_button.py   # then rebuild + flash HAT
sudo cp systemd/displayyy-setup*.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now displayyy-setup-button.service
```

Manual test: `sudo python3 setup/setup_mode.py --manual`
Full guide: [`setup/README.md`](setup/README.md).

---

## Config highlights

| Key | Meaning |
|-----|---------|
| `refresh.every` / `refresh.at` | Schedule (`day` + `00:05` default) |
| `power.shutdown_after_refresh` | Halt Pi after successful e-paper write |
| `display.rotate` | `0` or `180` (upside-down mount; also in the setup wizard) |
| `display.show.*` | Toggle each top-level list key from `content.json` (new keys default on) |
| `display.labels.*` | Optional e-paper prefixes (`"Album :"`, …); else built-in / humanized |
| `display.titles.*` | Optional wizard checkbox titles |
| `battery.show_only_when_low` | Legacy; forecast uses `warn_percent` / `warn_days_left` instead |
| `battery.warn_percent` | Show low icon when cell ≤ this % (default `30`) |
| `battery.warn_days_left` | Show icon + `~N j` when forecast ≤ N days (default `2`) |
| `battery.forecast_enabled` | Track samples in `history.json` and estimate drain |
| `battery.show_usb_status` | On USB: **Charge** or **Plein** top-right (default `true`) |
| `battery.full_percent` | Last cell % considered full (default `95`) |
| `battery.usb_charge_hours` | USB → **Plein** after this many hours plugged (default `6`) |
| `battery.skip_shutdown_while_usb_charging` | With `refresh_when_usb_full`: wait for Plein instead of halting (default `true`) |
| `battery.refresh_when_usb_full` | Poll USB, re-render e-paper when **Plein** (default `true`) |
| `battery.usb_poll_minutes` | Poll interval while charging (default `15`) |
| `battery.usb_charge_wait_hours` | Max wait before shutdown anyway (default `12`) |
| `battery.uart.voltage_absent_max` | Below this `Vin` → no-battery icon (default `3.0` V) |
| `battery.show_absent_icon` | Show ⊗ battery when absent (default `true`) |
| `epaper.vcom` | IT8951 VCOM from FPC sticker |

---

## Useful commands

### Manual refresh (no shutdown)

```bash
cd ~/displayyy
python3 app/render_daily.py --config config.json --json content.json --history history.json \
  --write-epaper --no-shutdown-after-refresh
```

### Test battery icons

```bash
python3 app/render_daily.py ... --write-epaper --battery-percent 15 --no-shutdown-after-refresh
python3 app/render_daily.py ... --write-epaper --battery-absent --no-shutdown-after-refresh
```

Without a cell, `Vin` on UART is usually below **3.0 V** → **absent** icon (not low).

### Battery check

```bash
cd ~/displayyy/app
python3 -c "from hat_uart import read_battery_status; print(read_battery_status())"
```

### Timer / logs

```bash
sudo systemctl list-timers | grep displayyy
journalctl -u displayyy.service -n 30 --no-pager
```

### While developing (avoid surprise shutdown)

```bash
sudo systemctl stop displayyy.timer
# set power.shutdown_after_refresh: false in config.json
```

### Regenerate content (Windows PC)

```powershell
cd f:\laragon\www\perso\displayyy
.\lists\generate_content.ps1 -OutputPath content.json
```

---

## On-screen layout

```text
+-----------------------------------------------------------+
|                                               [low bat?]  |
|              À découvrir ou à redécouvrir :               |
|                 Album : …                                 |
|                 Musique : …                               |
|                 Film : …                                  |
|                 Série : …                                 |
+-----------------------------------------------------------+
```

White text plate over the daily background frame. Top-right battery area:

- **On battery:** low icon when ≤ `warn_percent` or forecast ≤ `warn_days_left`; label `~N j` when forecast is available.
- **On USB:** first refresh shows **Charge**; Pi stays on (no shutdown) until **Plein**, then e-paper refreshes again and shuts down. Poll every `usb_poll_minutes` (default 15 min).
- **No cell:** ⊗ when `Vin` &lt; 3 V.

Samples are stored in `history.json` under `battery.samples` (one per refresh).

---

## Wi‑Fi / SSH fallback

If SSH fails after wake: short-press HAT **PWR**, or use USB serial ([gadget guide](https://lepczynski.it/en/iot_en/connecting-a-raspberry-pi-via-usb-the-complete-guide/)).
