# `setup/` — captive portal wizard

Short **PWR press** (after HAT patch) → hotspot → phone wizard. Full install: root [`README.md`](../README.md) § Setup wizard.

## Wizard steps

1. Welcome  
2. **Wi‑Fi** (optional — empty = keep current)  
3. **Timezone + date/time**  
4. **Refresh schedule**  
5. **Contenu + orientation** (`content.json` keys + rotate 0/180)  
6. **Phrases d'intro** (min. 1)  
7. **Wi‑Fi / Bluetooth** on/off  
8. Save → refresh → soft shutdown  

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
