# Displayyy — daily media picks on e-paper

A Raspberry Pi Zero 2 W + Waveshare 7.8" e-paper (IT8951) device that shows **one album**, **one track**, **one movie**, and **one show** each day, chosen from a local JSON library.

---

## Fresh SD card — recommended setup (checklist)

Use **Raspberry Pi OS (Desktop)**, not Lite — Wi‑Fi / Bluetooth / first setup is easier on Zero 2 W.

### Hardware (power off when changing HATs)

- [ ] Stack: **Pi Zero 2 W → Power HAT (optional) → IT8951 HAT → FPC**
- [ ] Power via **Pi PWR IN** for now (HAT USB-C / battery may not power the Pi — known issue)

### 1. Flash OS

- [ ] [Raspberry Pi Imager](https://www.raspberrypi.com/software/) → **Raspberry Pi OS (Desktop)**
- [ ] Hostname `displayyy`, user `admin` + password, **SSH** on
- [ ] Wi‑Fi **2.4 GHz**, country **FR**
- [ ] Write SD, insert, power on, wait 2–3 minutes

### 2. First boot

- [ ] Login (HDMI + keyboard, or SSH if Wi‑Fi already works)
- [ ] Timezone: `sudo raspi-config` → Localisation → Timezone → Europe/Paris
- [ ] Pair Bluetooth keyboard/mouse if needed
- [ ] `hostname -I` shows a `192.168.x.x`  
  - If only IPv6 / nothing: `sudo dhclient -v wlan0` then check again

### 3. Static IPv4 (do this early)

- [ ] List connection name: `nmcli -t -f NAME,DEVICE con show --active`
- [ ] Set static IP (adapt SSID / addresses):

```bash
sudo nmcli con modify "YOUR_WIFI_SSID" \
  ipv4.method manual \
  ipv4.addresses 192.168.1.45/24 \
  ipv4.gateway 192.168.1.1 \
  ipv4.dns "192.168.1.1" \
  connection.autoconnect yes

sudo nmcli con up "YOUR_WIFI_SSID"
hostname -I
```

- [ ] From PC: `ssh admin@192.168.1.45`
- [ ] Optional: router DHCP reservation with `cat /sys/class/net/wlan0/address`

### 4. SPI + packages (e-paper)

- [ ] `sudo raspi-config` → Interface Options → **SPI** → Yes
- [ ] `sudo usermod -aG spi,gpio admin`
- [ ] Install packages:

```bash
sudo apt update
sudo apt install -y python3-pip python3-pil python3-numpy git fonts-dejavu-core
sudo reboot
```

- [ ] After reboot: `ls /dev/spidev*` OK

### 5. IT8951 Python driver

Use [GregDMeyer/IT8951](https://github.com/GregDMeyer/IT8951) — **not** the Waveshare C `IT8951` demo folder.

- [ ] Install:

```bash
cd ~
git clone https://github.com/GregDMeyer/IT8951.git IT8951-python
cd IT8951-python
python3 -m pip install --break-system-packages "./[rpi]"
python3 -c "from IT8951.display import AutoEPDDisplay; print('ok')"
```

(Quotes around `"./[rpi]"` are required.)

### 6. Copy Displayyy from the PC

- [ ] `mkdir -p ~/displayyy` on the Pi
- [ ] Copy project files (example from Windows PowerShell):

```powershell
scp render_daily.py config.json content.json requirements.txt `
  displayyy.service displayyy.timer apply_schedule.py `
  admin@192.168.1.45:~/displayyy/
```

- [ ] Copy `image_sequence/` via **SD boot staging** or a **zip** (large `scp -r` often drops Wi‑Fi on Zero 2 W)
- [ ] `ls ~/displayyy/image_sequence | wc -l` (expect **323** if using the Bad Apple set)
- [ ] Set `epaper.vcom` in `config.json` to the FPC sticker value (e.g. `-1.25`)

### 7. Test e-paper

- [ ] Run:

```bash
cd ~/displayyy
python3 render_daily.py --config config.json --json content.json --history history.json --write-epaper
```

- [ ] Screen shows intro + picks (+ background frame if sequence is present)
- [ ] Optional — restart animation at frame 1: remove the `"sequence"` block from `history.json`, then run again

### 8. Schedule (from `config.refresh`)

In `config.json`:

```json
"refresh": {
  "every": "day",
  "at": "00:05"
}
```

| `every` | Meaning |
|---------|---------|
| `day` | Once per day at `at` (default `00:05`) |
| `hour` | Every hour |
| `minute` | Every minute (heavy on e-paper; for testing) |

Each period gets **new picks** + next background frame.

- [ ] Install timer:

```bash
sudo cp ~/displayyy/displayyy.service ~/displayyy/displayyy.timer /etc/systemd/system/
sudo python3 ~/displayyy/apply_schedule.py --config ~/displayyy/config.json --restart
timedatectl
sudo systemctl list-timers | grep displayyy
```

After changing `refresh.every`, re-run `apply_schedule.py --restart` on the Pi.

---

## What this device does (full picture)

### Hardware

| Piece | Role |
|--------|------|
| **Raspberry Pi Zero 2 W** | Host: renders text, runs schedule, drives the HAT over SPI |
| **Waveshare IT8951 Driver HAT (B)** | E-paper controller (SPI to Pi, FPC to panel) |
| **7.8" e-paper panel** (1872×1404) | Keeps the image with almost no power after refresh |
| **Power Management / UPS HAT** (optional) | Battery + charging; USB-C path may need Waveshare support |
| **microSD** | OS + app + `content.json` + optional `image_sequence/` |

### Software behaviour

1. **Boot** → after ~2 minutes, `displayyy.timer` runs once; then on the schedule from `config.refresh.every` (`day` / `hour` / `minute`).
2. **`render_daily.py`**: picks album / track / movie / show for the current period, builds 1872×1404 image, optional Bad Apple frame from `image_sequence/` (one per period via `history.json` → `sequence`), white text plate, writes IT8951, then sleeps the controller.
3. Between refreshes the panel holds the image; the Pi stays on (Linux idle).

### Content rules

| Category | Fields | On screen |
|----------|--------|-----------|
| **albums** | `title`, `creator` | `Album : Title - Artist` |
| **tracks** | `title`, `creator` | `Musique : Song - Artist` |
| **movies** | `title` | `Film : Title` |
| **shows** | `title` | `Série : Title` |

Build `content.json` on a PC with `lists/generate_content.ps1`, then copy to the Pi.

### Files

| File | Purpose |
|------|---------|
| `render_daily.py` | Pick, render, optional e-paper write |
| `apply_schedule.py` | Install `displayyy.timer` from `config.refresh` |
| `config.sample.json` | Sample settings |
| `content.sample.json` | Sample library |
| `displayyy.service` / `displayyy.timer` | systemd oneshot + schedule |
| `lists/generate_content.ps1` | Build `content.json` from media |

Local / ignored: `config.json`, `content.json`, `history.json`, `image_sequence/`.

---

## If Wi‑Fi / SSH fails (serial fallback)

Tutorials:

- [YouTube: USB serial / gadget](https://www.youtube.com/watch?v=DtscCh6bv3Q)
- [Pi via USB guide](https://lepczynski.it/en/iot_en/connecting-a-raspberry-pi-via-usb-the-complete-guide/)

1. Data USB → Pi **USB** port → Device Manager → **COM** port  
2. PuTTY → Serial → `COMx` → **115200** → login as `admin`  
3. Temporary IPv4: `sudo dhclient -v wlan0` then `hostname -I`  
4. Set **static IP** (same `nmcli` commands as in the checklist above)

---

## Power notes

Not the absolute lowest power (Pi stays on; Wi‑Fi if enabled). Good enough for daily e-paper: one refresh/day, IT8951 sleep, local JSON only.

Lower later: halt between days, Wi‑Fi off when idle, unplug HDMI when not developing.

---

## Layout preview

```text
+-----------------------------------------------------------+
|                                               [low bat?]  |
|                                                           |
|              Let's discover or rediscover:                |
|                                                           |
|                 Album: Dookie - Green Day                 |
|                   Movie: Drive My Car                     |
|                     Show: Severance                       |
|                                                           |
+-----------------------------------------------------------+
```

(Centered text on a white plate over the daily background frame.)

Battery icon only when % is available and ≤ threshold (default 20%). Sysfs today: `BAT0`.
