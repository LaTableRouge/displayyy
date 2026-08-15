# `systemd/` — schedule & services

| File | Role |
|------|------|
| `displayyy.service` | Oneshot: render + write e-paper |
| `displayyy.timer` | `OnBootSec=2min` + `OnCalendar` |
| `displayyy-setup.service` | Captive portal (**start only**, never enable on boot) |
| `displayyy-setup-button.service` | HAT short PWR → setup |
| `displayyy-radios.service` | Wi‑Fi / Bluetooth from `config.json` at boot |
| `apply_schedule.py` | Rewrite timer from root `config.json` |

Install + schedule: root [`README.md`](../README.md) § Fresh Pi / § Schedule. After changing `refresh.*`:

```bash
sudo python3 ~/displayyy/systemd/apply_schedule.py --config ~/displayyy/config.json --restart
```
