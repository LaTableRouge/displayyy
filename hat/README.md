# `hat/` — Power Management HAT helpers

RP2040 firmware helpers for Waveshare Power Management HAT (B). Not run by systemd.

| File | Role |
|------|------|
| `hat_firmware_main.c` | Reference `main()`: `Period_Time` + PWR button |
| `hat_period_time_config.py` | **Patches** wake times in `Period_Time.c` from `config.json` |
| `patch_auto_powercut.py` | **Cuts 5 V ~6 s after Pi shuts down** (not only at `Power_Off_Time`) |
| `patch_setup_button.py` | Short PWR press → UART `DISPLAYYY_SETUP` → captive portal |

## Patch wake times

```bash
cd ~/displayyy
python3 hat/hat_period_time_config.py --config config.json          # production
python3 hat/hat_period_time_config.py --test-in-minutes 10          # test
```

Default target: `~/Power-Management-HAT-B/examples/Period_Time.c`

## Cut power when the Pi is offline (important)

Stock `Period_Time` only cuts 5 V at `Power_Off_Time` (e.g. 00:20). A daytime `shutdown` leaves the display HAT LEDs on for hours.

Also needs **Step A** (`waveshare-shutdown.service` / `StatusDetection.py`) so BCM 21 stays HIGH while Linux runs — the HAT uses that pin as “Pi online”.

```bash
cd ~/displayyy
python3 hat/patch_auto_powercut.py
python3 hat/hat_period_time_config.py --config config.json
cd ~/Power-Management-HAT-B/build && make -j1
# flash with Pi PWR IN — see root README
```

After flash: unplug Pi PWR IN, `sudo shutdown -h now` → Power + IT8951 LEDs should go dark in ~6 s (STA may keep blinking).

## Build + flash

```bash
cd ~/Power-Management-HAT-B/build && make -j1
openocd -f interface/raspberrypi-swd.cfg -f target/rp2040.cfg \
  -c "program ./Power_Management_HAT.elf verify reset exit"
```

First-time: `cp hat/hat_firmware_main.c ~/Power-Management-HAT-B/Power_Management_HAT.c`  
See root README Step C.
