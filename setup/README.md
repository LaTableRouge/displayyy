# `setup/` — captive portal wizard

Author Clock–style provisioning: **short PWR press** (after HAT patch) → Wi‑Fi hotspot → phone wizard.

## Wizard steps

1. Welcome  
2. **Wi‑Fi** (optional — leave empty to keep current)  
3. **Timezone + date/time** (manual, or “use this phone’s time”)  
4. **Refresh schedule** (`refresh.every`, `refresh.at`)  
5. **Contenu + orientation** (clés de `content.json` + rotate 0/180)  
6. **Phrases d'intro** (ajouter / retirer, min. 1)  
7. **Wi‑Fi / Bluetooth** on/off  
8. Save → refresh screen → soft shutdown  

Boot persistence: enable `displayyy-radios.service` (applies `setup.wifi_enabled` / `setup.bluetooth_enabled`).

## One-time install (on the Pi)

```bash
cd ~/displayyy
sudo apt install -y python3-flask
pip3 install --break-system-packages -r setup/requirements.txt   # if flask not enough

# HAT: short press sends DISPLAYYY_SETUP on UART (flash once)
python3 hat/patch_setup_button.py
# rebuild + flash HAT — see hat/README.md

sudo cp systemd/displayyy-setup.service systemd/displayyy-setup-button.service systemd/displayyy-radios.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now displayyy-setup-button.service
sudo systemctl enable displayyy-radios.service
```

## Usage

- **Short press** HAT PWR (Pi must be on) → hotspot `Displayyy-XXXX`, password `displayyy1`  
- Phone joins Wi‑Fi → browser opens captive portal (or go to `http://10.42.0.1/`)  
- E‑paper shows SSID + URL  

**Manual test (no button):**

```bash
sudo python3 setup/setup_mode.py --manual
```

## E-paper setup screen

When setup starts, the panel should show SSID + password + portal URL.

Test without full hotspot:

```bash
cd ~/displayyy
sudo -u admin python3 setup/render_setup_screen.py \
  --ssid Displayyy-TEST \
  --url http://10.42.0.1/ \
  --config config.json
```

If that fails, paste the traceback. Logs during real setup:

```bash
journalctl -u displayyy-setup.service -n 80 --no-pager
```
  
- Stops `displayyy.timer` while active.  
- After **Enregistrer et éteindre**: confirmation page → apply settings → refresh screen → soft shutdown (HAT cuts 5 V). No reboot (that tripped auto-cut mid-boot).
- Long PWR (~3–7 s soft / ~8 s hard cut) still needs working HAT firmware + `waveshare-shutdown.service`.  
- Re-flash HAT if you rebuild firmware without `patch_setup_button.py` **and** `hat_firmware_main.c` (must call `Power_Ctrl_By_Button()`).

## If PWR no longer shuts down

```bash
systemctl is-active waveshare-shutdown.service
sudo systemctl enable --now waveshare-shutdown.service
# Hard cut: hold PWR > 8 seconds (should kill 5V even if soft-shutdown script is down)
# Confirm main still has button loop:
grep -n Power_Ctrl_By_Button ~/Power-Management-HAT-B/Power_Management_HAT.c
```
