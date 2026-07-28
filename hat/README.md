# `hat/` — Power Management HAT helpers

RP2040 firmware helpers for Waveshare Power Management HAT (B). Not run by systemd.

| File | Role |
|------|------|
| `hat_firmware_main.c` | Reference `main()`: `Period_Time` + PWR button |
| `hat_period_time_config.py` | **Patches** `Period_Time.c` from root `config.json` |

## Patch wake times (no manual paste)

```bash
cd ~/displayyy

# Production = refresh.at from config.json (e.g. 00:05)
python3 hat/hat_period_time_config.py --config config.json

# Test = wake in 10 minutes
python3 hat/hat_period_time_config.py --test-in-minutes 10
```

Default target: `~/Power-Management-HAT-B/examples/Period_Time.c`

```bash
# Print only (no write):
python3 hat/hat_period_time_config.py --config config.json --print-only

# Custom path:
python3 hat/hat_period_time_config.py --config config.json \
  --period-time-c ~/Power-Management-HAT-B/examples/Period_Time.c
```

Then build + flash (Pi **PWR IN**):

```bash
cd ~/Power-Management-HAT-B/build && make -j1
openocd -f interface/raspberrypi-swd.cfg -f target/rp2040.cfg \
  -c "program ./Power_Management_HAT.elf verify reset exit"
```

First-time: `cp hat/hat_firmware_main.c ~/Power-Management-HAT-B/Power_Management_HAT.c`  
See root README Step C.
