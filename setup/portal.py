"""Flask captive-portal wizard for displayyy setup."""

from __future__ import annotations

import datetime as dt
import json
import os
import threading
import time
from pathlib import Path
from typing import Any, Dict

from flask import Flask, redirect, render_template, request, session, url_for

from apply_settings import apply_all, load_config
from network import current_timezone, list_saved_wifi_names, list_timezones

SETUP_DIR = Path(__file__).resolve().parent
REPO_ROOT = SETUP_DIR.parent
CONFIG_PATH = REPO_ROOT / "config.json"
CONTENT_PATH = REPO_ROOT / "content.json"
PENDING_PATH = Path("/run/displayyy-wizard-pending.json")

import sys

sys.path.insert(0, str(REPO_ROOT / "app"))
from categories import category_rows, load_content, wizard_title  # noqa: E402

app = Flask(
    __name__,
    template_folder=str(SETUP_DIR / "templates"),
    static_folder=str(SETUP_DIR / "static"),
)
app.secret_key = os.environ.get("DISPLAYYY_SETUP_SECRET", "displayyy-local-setup-only")


def _content_categories(cfg: Dict[str, Any] | None = None) -> list[Dict[str, str]]:
    return category_rows(load_content(CONTENT_PATH), cfg)


def _cfg_defaults() -> Dict[str, Any]:
    cfg = load_config(CONFIG_PATH)
    refresh = cfg.get("refresh", {})
    display = cfg.get("display", {})
    show = display.get("show", {}) or {}
    setup = cfg.get("setup", {})
    now = dt.datetime.now()
    intros = cfg.get("intro_options") or []
    if not isinstance(intros, list) or not intros:
        intros = [str(cfg.get("intro", "Pour aujourd'hui :"))]
    categories = _content_categories(cfg)
    show_map = {
        row["key"]: bool(show.get(row["key"], True)) for row in categories
    }
    try:
        rotate = int(display.get("rotate", 0))
    except (TypeError, ValueError):
        rotate = 0
    if rotate not in (0, 180):
        rotate = 0
    return {
        "timezone": setup.get("timezone") or current_timezone(),
        "manual_date": now.strftime("%Y-%m-%d"),
        "manual_time": now.strftime("%H:%M:%S"),
        "keep_auto_sync": True,
        "wifi_enabled": bool(setup.get("wifi_enabled", True)),
        "bluetooth_enabled": bool(setup.get("bluetooth_enabled", True)),
        "intro_options": [str(x) for x in intros],
        "refresh_every": str(refresh.get("every", "day")),
        "refresh_at": str(refresh.get("at", "00:05")),
        "show": show_map,
        "rotate": rotate,
    }


def _wizard() -> Dict[str, Any]:
    if "wizard" not in session:
        session["wizard"] = _cfg_defaults()
    return session["wizard"]


STEPS = [
    ("welcome", "Bienvenue"),
    ("wifi", "Wi-Fi"),
    ("time", "Heure"),
    ("refresh", "Mise à jour"),
    ("display", "Contenu"),
    ("intros", "Phrases d'intro"),
    ("radio", "Connexions"),
    ("done", "Terminé"),
]


def step_index(name: str) -> int:
    for i, (slug, _) in enumerate(STEPS):
        if slug == name:
            return i
    return 0


def _run(
    cmd: list[str],
    *,
    timeout: int = 60,
    cwd: Path | None = None,
) -> subprocess.CompletedProcess:
    import subprocess

    print(f"+ {' '.join(cmd)}", flush=True)
    try:
        return subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
            cwd=str(cwd) if cwd else None,
        )
    except subprocess.TimeoutExpired as exc:
        print(f"TIMEOUT after {timeout}s: {cmd}", flush=True)
        return subprocess.CompletedProcess(cmd, 124, "", str(exc))


def _schedule_poweroff(minutes: int = 2) -> None:
    """Arm a halt that still runs even if the finish thread hangs."""
    import subprocess

    for cmd in (
        ["/usr/sbin/shutdown", "-h", f"+{minutes}", "displayyy setup complete"],
        ["/sbin/shutdown", "-h", f"+{minutes}", "displayyy setup complete"],
        ["shutdown", "-h", f"+{minutes}", "displayyy setup complete"],
    ):
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=10, check=False)
            print(f"schedule poweroff: {cmd} -> {r.returncode} {r.stderr or r.stdout}", flush=True)
            if r.returncode == 0:
                return
        except Exception as exc:
            print(f"schedule poweroff failed: {exc}", flush=True)
    # Last resort
    subprocess.Popen(["systemctl", "poweroff", "--no-block"])


def _poweroff_now() -> None:
    import subprocess

    print("Powering off now…", flush=True)
    for cmd in (
        ["/usr/sbin/shutdown", "-h", "now", "displayyy setup complete"],
        ["/sbin/shutdown", "-h", "now", "displayyy setup complete"],
        ["systemctl", "poweroff", "--no-block"],
        ["shutdown", "-h", "now"],
    ):
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=10, check=False)
            print(f"poweroff: {cmd} -> {r.returncode} {r.stderr or r.stdout}", flush=True)
            if r.returncode == 0:
                return
        except Exception as exc:
            print(f"poweroff failed: {exc}", flush=True)


def _finish_background(wizard: Dict[str, Any]) -> None:
    """Apply settings, refresh screen. Halt is already scheduled (+2 min) on finish click."""
    from network import (
        connect_wifi,
        restore_home_wifi,
        set_bluetooth,
        set_wifi_radio,
        stop_hotspot,
    )

    try:
        time.sleep(2)
        try:
            log = apply_all(REPO_ROOT, wizard, connect_wifi_now=False)
            for line in log:
                print(f"apply: {line}", flush=True)
        except Exception as exc:
            print(f"apply_all failed: {exc}", flush=True)

        try:
            stop_hotspot()
        except Exception as exc:
            print(f"stop_hotspot failed: {exc}", flush=True)
        time.sleep(1)

        wifi_ssid = str(wizard.get("wifi_ssid") or "").strip()
        wifi_password = str(wizard.get("wifi_password") or "")
        wifi_enabled = bool(wizard.get("wifi_enabled", True))
        bluetooth_enabled = bool(wizard.get("bluetooth_enabled", True))

        try:
            if wifi_enabled:
                if wifi_ssid:
                    ok, msg = connect_wifi(wifi_ssid, wifi_password)
                    print(f"Wi-Fi apply: {ok} {msg}", flush=True)
                else:
                    ok, msg = restore_home_wifi()
                    print(f"Wi-Fi restore: {ok} {msg}", flush=True)
            else:
                ok, msg = set_wifi_radio(False)
                print(f"Wi-Fi radio: {ok} {msg}", flush=True)
        except Exception as exc:
            print(f"wifi step failed: {exc}", flush=True)

        try:
            ok, msg = set_bluetooth(bluetooth_enabled)
            print(f"Bluetooth: {ok} {msg}", flush=True)
        except Exception as exc:
            print(f"bluetooth failed: {exc}", flush=True)

        _run(["systemctl", "enable", "--now", "displayyy.timer"], timeout=30)
        _run(["systemctl", "restart", "displayyy.timer"], timeout=30)
        _run(["systemctl", "enable", "--now", "displayyy-radios.service"], timeout=30)

        refresh = [
            "sudo",
            "-u",
            "admin",
            "python3",
            str(REPO_ROOT / "app" / "render_daily.py"),
            "--config",
            str(CONFIG_PATH),
            "--json",
            str(REPO_ROOT / "content.json"),
            "--history",
            str(REPO_ROOT / "history.json"),
            "--write-epaper",
            "--no-shutdown-after-refresh",
        ]
        print("Refreshing e-paper…", flush=True)
        # Bound the wait — halt is already armed for +2 min.
        result = _run(refresh, timeout=90, cwd=REPO_ROOT)
        if result.stdout:
            print(result.stdout, flush=True)
        if result.stderr:
            print(result.stderr, flush=True)

        print("Setup work done — powering off now.", flush=True)
        _poweroff_now()
    except Exception as exc:
        print(f"_finish_background crashed: {exc}", flush=True)
        _poweroff_now()


@app.route("/")
def index():
    return redirect(url_for("step", name="welcome"))


@app.route("/generate_204")
@app.route("/hotspot-detect.html")
@app.route("/canonical.html")
@app.route("/success.txt")
def captive_probe():
    return redirect(url_for("step", name="welcome"))


@app.route("/finished")
def finished():
    """Confirmation page (GET) — reliable on captive-portal browsers."""
    return render_template(
        "finished.html",
        step_index=len(STEPS) - 1,
        step_total=len(STEPS),
        title="Terminé",
    )


@app.route("/step/<name>", methods=["GET", "POST"])
def step(name: str):
    if name not in {s[0] for s in STEPS}:
        return redirect(url_for("index"))

    w = _wizard()
    idx = step_index(name)

    if request.method == "POST":
        if name == "wifi":
            w["wifi_ssid"] = request.form.get("wifi_ssid", "").strip()
            w["wifi_password"] = request.form.get("wifi_password", "")
            if not w["wifi_ssid"]:
                w["wifi_password"] = ""
                w["wifi_skip"] = True
            else:
                w["wifi_skip"] = False
        elif name == "time":
            w["timezone"] = request.form.get("timezone", w["timezone"]).strip()
            w["manual_date"] = request.form.get("manual_date", "").strip()
            w["manual_time"] = request.form.get("manual_time", "").strip()
            w["keep_auto_sync"] = request.form.get("keep_auto_sync") == "on"
        elif name == "refresh":
            w["refresh_every"] = request.form.get("refresh_every", "day")
            w["refresh_at"] = request.form.get("refresh_at", "00:05")
        elif name == "display":
            categories = _content_categories()
            show_map = dict(w.get("show") or {})
            for row in categories:
                key = row["key"]
                show_map[key] = request.form.get(f"show_{key}") == "on"
            w["show"] = show_map
            try:
                rotate = int(request.form.get("rotate", w.get("rotate", 0)))
            except (TypeError, ValueError):
                rotate = 0
            w["rotate"] = rotate if rotate in (0, 180) else 0
        elif name == "intros":
            opts = list(w.get("intro_options") or [])
            action = request.form.get("action", "")
            if action == "add_intro":
                new = request.form.get("new_intro", "").strip()
                if new and new not in opts:
                    opts.append(new)
            elif action.startswith("remove_intro:"):
                try:
                    i = int(action.split(":", 1)[1])
                    if 0 <= i < len(opts) and len(opts) > 1:
                        opts.pop(i)
                except ValueError:
                    pass
            w["intro_options"] = opts
        elif name == "radio":
            w["wifi_enabled"] = request.form.get("wifi_enabled") == "on"
            w["bluetooth_enabled"] = request.form.get("bluetooth_enabled") == "on"
        elif name == "done" and request.form.get("action") == "finish":
            if w.get("wifi_skip"):
                w["wifi_ssid"] = ""
                w["wifi_password"] = ""
            payload = dict(w)
            session.pop("wizard", None)
            try:
                PENDING_PATH.write_text(
                    json.dumps(payload, ensure_ascii=False),
                    encoding="utf-8",
                )
            except OSError as exc:
                print(f"Could not write pending wizard: {exc}", flush=True)
            # Arm halt immediately so a hung nmcli/e-paper step cannot skip power-off.
            _schedule_poweroff(minutes=2)
            threading.Thread(
                target=_finish_background,
                args=(payload,),
                daemon=False,
            ).start()
            return redirect(url_for("finished"))

        session["wizard"] = w
        session.modified = True

        action = request.form.get("action", "next")
        # Stay on intros page after add/remove.
        if name == "intros" and (
            action == "add_intro" or str(action).startswith("remove_intro:")
        ):
            return redirect(url_for("step", name="intros"))
        if action == "back" and idx > 0:
            return redirect(url_for("step", name=STEPS[idx - 1][0]))
        if action == "next" and idx < len(STEPS) - 1:
            if name == "display" and not any((w.get("show") or {}).values()):
                return render_template(
                    "display.html",
                    error="Cochez au moins une catégorie.",
                    name=name,
                    title=STEPS[idx][1],
                    step_index=idx,
                    step_total=len(STEPS),
                    wizard=w,
                    categories=_content_categories(),
                    now=dt.datetime.now().strftime("%H:%M:%S"),
                    date=dt.datetime.now().strftime("%A %d %B %Y"),
                )
            if name == "intros" and not (w.get("intro_options") or []):
                return render_template(
                    "intros.html",
                    error="Gardez au moins une phrase d'introduction.",
                    name=name,
                    title=STEPS[idx][1],
                    step_index=idx,
                    step_total=len(STEPS),
                    wizard=w,
                    now=dt.datetime.now().strftime("%H:%M:%S"),
                    date=dt.datetime.now().strftime("%A %d %B %Y"),
                )
            return redirect(url_for("step", name=STEPS[idx + 1][0]))

    ctx: Dict[str, Any] = {
        "name": name,
        "title": STEPS[idx][1],
        "step_index": idx,
        "step_total": len(STEPS),
        "wizard": w,
        "now": dt.datetime.now().strftime("%H:%M:%S"),
        "now_hm": dt.datetime.now().strftime("%H:%M:%S"),
        "today": dt.datetime.now().strftime("%Y-%m-%d"),
        "date": dt.datetime.now().strftime("%A %d %B %Y"),
        "error": None,
    }

    if name == "wifi":
        ctx["saved_wifi"] = list_saved_wifi_names()
    if name == "time":
        tz_all = list_timezones()
        ctx["timezones"] = [z for z in tz_all if z.startswith("Europe/")] or tz_all[:40]

    if name == "display":
        categories = _content_categories()
        show_map = dict(w.get("show") or {})
        for row in categories:
            show_map.setdefault(row["key"], True)
        w["show"] = show_map
        session["wizard"] = w
        session.modified = True
        ctx["categories"] = categories
        ctx["wizard"] = w

    if name == "done":
        show_map = w.get("show") or {}
        parts = [
            wizard_title(k)
            for k, on in show_map.items()
            if on
        ]
        ctx["content_summary"] = ", ".join(parts) if parts else "rien de sélectionné"
        rot = int(w.get("rotate", 0) or 0)
        ctx["rotate_summary"] = "inversé (180°)" if rot == 180 else "normal (0°)"
        md = w.get("manual_date") or ""
        mt = (w.get("manual_time") or "")[:5]
        ctx["time_summary"] = f"{md} {mt}".strip() if md else "—"
        ctx["radio_summary"] = (
            f"Wi‑Fi {'on' if w.get('wifi_enabled', True) else 'off'}, "
            f"Bluetooth {'on' if w.get('bluetooth_enabled', True) else 'off'}"
        )
        n_intro = len(w.get("intro_options") or [])
        ctx["intros_summary"] = f"{n_intro} phrase{'s' if n_intro != 1 else ''}"

    return render_template(f"{name}.html", **ctx)


def run_server(host: str = "0.0.0.0", port: int = 80) -> None:
    app.run(host=host, port=port, threaded=True, use_reloader=False)
