# `hat/` — Power Management HAT helpers

RP2040 patches for Waveshare Power Management HAT (B). Full flash guide: root [`README.md`](../README.md) Step C.

| File | Role |
|------|------|
| `hat_firmware_main.c` | Reference `main()`: `Period_Time` + PWR button |
| `hat_period_time_config.py` | Patch wake times in `Period_Time.c` from `config.json` |
| `patch_auto_powercut.py` | Cut 5 V ~6 s after Pi halt (not only at `Power_Off_Time`) |
| `patch_setup_button.py` | Short PWR → UART `DISPLAYYY_SETUP` → captive portal |

```bash
cd ~/displayyy
python3 hat/hat_period_time_config.py --config config.json          # production
python3 hat/hat_period_time_config.py --test-in-minutes 10          # test wake
python3 hat/patch_auto_powercut.py
python3 hat/patch_setup_button.py
# then: make + openocd flash (Pi PWR IN) — see root README
```

Default `Period_Time.c`: `~/Power-Management-HAT-B/examples/Period_Time.c`.  
Needs Step A (`waveshare-shutdown.service`) so BCM 21 stays HIGH while Linux runs.
