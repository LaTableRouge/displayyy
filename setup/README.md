# `setup/` — captive portal wizard

Short **PWR press** (after HAT patch) → hotspot → phone wizard. Language: **EN / FR** in the header. Full install: root [`README.md`](../README.md) § Setup wizard.

## Wizard steps

1. Welcome  
2. **Wi‑Fi** (optional — empty = keep current)  
3. **Timezone + date/time** — only if **Pi PWR IN** (HAT `Set_Time` flash)  
4. **Refresh schedule** — same gate (HAT `Power_On` flash)  
5. **Content + orientation** (+ background if frames exist) + **font preset** (S/M/L)  
6. **Intro lines** (min. 1)  
7. **Wi‑Fi / Bluetooth** on/off  
8. **Power** — shut down after refresh + low-battery warn threshold (30/40/50 %)  
9. Save → apply (+ HAT flash when steps 3–4 were shown) → refresh → soft shutdown  

Steps 3–4: auto if HAT output current is low/negative (Pi PWR IN). Battery presence
is separate (`Vin`). Battery + PWR IN often keeps current high → welcome checkbox.

Enable `displayyy-radios.service` so radio prefs apply at boot.

## Quick tests

```bash
sudo python3 setup/setup_mode.py --manual

sudo -u admin python3 setup/render_setup_screen.py \
  --ssid Displayyy-TEST --url http://10.42.0.1/ --config config.json

journalctl -u displayyy-setup.service -n 80 --no-pager
```

Setup stops `displayyy.timer` while active. Finish path: apply → refresh → halt (no reboot).

## If PWR no longer shuts down

```bash
systemctl is-active waveshare-shutdown.service
sudo systemctl enable --now waveshare-shutdown.service
grep -n Power_Ctrl_By_Button ~/Power-Management-HAT-B/Power_Management_HAT.c
```
