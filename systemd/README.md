# `systemd/` — schedule

Installs the timer that runs `app/render_daily.py` after boot and on `refresh.at`.

| File | Role |
|------|------|
| `displayyy.service` | Oneshot: render + write e-paper |
| `displayyy.timer` | `OnBootSec=2min` + `OnCalendar` |
| `apply_schedule.py` | Rewrite timer from root `config.json` |

```bash
sudo cp ~/displayyy/systemd/displayyy.service ~/displayyy/systemd/displayyy.timer /etc/systemd/system/
sudo python3 ~/displayyy/systemd/apply_schedule.py --config ~/displayyy/config.json --restart
```

After changing `refresh.every` / `refresh.at`, re-run `apply_schedule.py --restart`.
