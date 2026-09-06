"""Flask captive-portal wizard for displayyy setup."""

from __future__ import annotations

import contextlib
import datetime as dt
import json
import os
import subprocess
import sys
import threading
import time
from copy import deepcopy
from pathlib import Path
from typing import Any

from apply_settings import (
    FONT_PRESET_IDS,
    WARN_PERCENT_CHOICES,
    apply_all,
    detect_font_preset,
    load_config,
)
from flask import Flask, g, redirect, render_template, request, session, url_for
from network import current_timezone, list_saved_wifi_names, list_timezones
from power_detect import detect_power_source

SETUP_DIR = Path(__file__).resolve().parent
REPO_ROOT = SETUP_DIR.parent
CONFIG_PATH = REPO_ROOT / "config.json"
CONTENT_PATH = REPO_ROOT / "content.json"
PENDING_PATH = Path("/run/displayyy-wizard-pending.json")
FINISHING_PATH = Path("/run/displayyy-setup-finishing")

sys.path.insert(0, str(REPO_ROOT / "app"))
from categories import category_rows, load_content, wizard_title  # noqa: E402
from i18n import (  # noqa: E402
    apply_locale_to_display,
    default_intros,
    format_long_date,
    format_power_detail,
    locale_from_config,
    maybe_replace_builtin_intros,
    normalize_locale,
    t,
)

app = Flask(
    __name__,
    template_folder=str(SETUP_DIR / "templates"),
    static_folder=str(SETUP_DIR / "static"),
)
app.secret_key = os.environ.get("DISPLAYYY_SETUP_SECRET", "displayyy-local-setup-only")


@app.context_processor
def inject_i18n() -> dict[str, Any]:
    loc = normalize_locale(getattr(g, "locale", None) or session.get("locale"))
    return {"locale": loc, "t": lambda key, **kwargs: t(key, loc, **kwargs)}


def _set_request_locale(loc: str) -> str:
    loc = normalize_locale(loc)
    g.locale = loc
    session["locale"] = loc
    return loc


def _apply_locale(w: dict[str, Any], loc: str) -> dict[str, Any]:
    loc = normalize_locale(loc)
    w["intro_options"] = maybe_replace_builtin_intros(w.get("intro_options") or [], loc)
    w["locale"] = loc
    w["power_detail"] = format_power_detail(
        locale=loc,
        pi_pwr_in=bool(w.get("pi_pwr_in_auto")),
        battery_present=bool(w.get("battery_present")),
        vout_current_ma=w.get("vout_current_ma"),
    )
    session["locale"] = loc
    return w


def _active_locale(w: dict[str, Any] | None = None) -> str:
    requested = request.args.get("locale") or request.form.get("locale")
    if requested:
        loc = normalize_locale(requested)
        if w is not None:
            _apply_locale(w, loc)
            session["wizard"] = w
            session.modified = True
        else:
            session["locale"] = loc
        return loc
    if w and w.get("locale"):
        return normalize_locale(w["locale"])
    if session.get("locale"):
        return normalize_locale(session["locale"])
    return locale_from_config(load_config(CONFIG_PATH))


def _content_categories(
    cfg: dict[str, Any] | None = None,
    locale: str | None = None,
) -> list[dict[str, str]]:
    data = deepcopy(cfg) if cfg is not None else load_config(CONFIG_PATH)
    loc = normalize_locale(locale or locale_from_config(data))
    data["locale"] = loc
    apply_locale_to_display(data, loc)
    return category_rows(load_content(CONTENT_PATH), data)


def _sequence_available() -> bool:
    """True when image_sequence has at least one frame on disk."""
    cfg = load_config(CONFIG_PATH)
    rel = str((cfg.get("background") or {}).get("sequence_dir", "image_sequence"))
    sequence_dir = Path(rel)
    if not sequence_dir.is_absolute():
        sequence_dir = (REPO_ROOT / sequence_dir).resolve()
    if not sequence_dir.is_dir():
        return False
    exts = {".png", ".jpg", ".jpeg", ".bmp", ".webp"}
    return any(p.is_file() and p.suffix.lower() in exts for p in sequence_dir.iterdir())


def _cfg_defaults() -> dict[str, Any]:
    cfg = load_config(CONFIG_PATH)
    refresh = cfg.get("refresh", {})
    display = cfg.get("display", {})
    show = display.get("show", {}) or {}
    setup = cfg.get("setup", {})
    now = dt.datetime.now()
    intros = cfg.get("intro_options") or []
    loc = locale_from_config(cfg)
    if not isinstance(intros, list) or not intros:
        intros = default_intros(loc)
    categories = _content_categories(cfg)
    show_map = {row["key"]: bool(show.get(row["key"], True)) for row in categories}
    try:
        rotate = int(display.get("rotate", 0))
    except (TypeError, ValueError):
        rotate = 0
    if rotate not in (0, 180):
        rotate = 0
    background = cfg.get("background") or {}
    has_sequence = _sequence_available()
    power = cfg.get("power") or {}
    battery = cfg.get("battery") or {}
    try:
        warn_pct = int(battery.get("warn_percent", 40))
    except (TypeError, ValueError):
        warn_pct = 40
    if warn_pct not in WARN_PERCENT_CHOICES:
        warn_pct = 40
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
        "has_sequence": has_sequence,
        "background_enabled": bool(background.get("enabled", True)) if has_sequence else False,
        "font_preset": detect_font_preset(cfg),
        "shutdown_after_refresh": bool(power.get("shutdown_after_refresh", False)),
        "warn_percent": warn_pct,
        "hat_wake_editable": False,
        "pi_pwr_in_auto": False,
        "power_detail": "",
        "power_probed": False,
        "vout_current_ma": None,
        "battery_present": False,
        "locale": loc,
    }


def _wizard() -> dict[str, Any]:
    if "wizard" not in session:
        session["wizard"] = _cfg_defaults()
    w = session["wizard"]
    # Backfill keys added after older wizard sessions started.
    w.setdefault("font_preset", "normal")
    if w.get("font_preset") not in FONT_PRESET_IDS:
        w["font_preset"] = "normal"
    w.setdefault("shutdown_after_refresh", False)
    try:
        warn_pct = int(w.get("warn_percent", 40))
    except (TypeError, ValueError):
        warn_pct = 40
    w["warn_percent"] = warn_pct if warn_pct in WARN_PERCENT_CHOICES else 40
    session["wizard"] = w
    return w


def _ensure_power_flags(w: dict[str, Any]) -> dict[str, Any]:
    """Detect Pi PWR IN once per wizard session (needed to edit/flash wake time)."""
    if w.get("power_probed"):
        return w
    src = detect_power_source()
    loc = normalize_locale(w.get("locale") or session.get("locale"))
    w["pi_pwr_in_auto"] = bool(src.pi_pwr_in)
    w["hat_wake_editable"] = bool(src.pi_pwr_in)
    w["vout_current_ma"] = src.vout_current_ma
    w["battery_present"] = src.battery_present
    w["power_detail"] = format_power_detail(
        locale=loc,
        pi_pwr_in=src.pi_pwr_in,
        battery_present=src.battery_present,
        vout_current_ma=src.vout_current_ma,
    )
    w["power_probed"] = True
    print(f"Power detect: pi_pwr_in={src.pi_pwr_in} ({w['power_detail']})", flush=True)
    session["wizard"] = w
    session.modified = True
    return w


ALL_STEP_SLUGS = [
    "welcome",
    "wifi",
    "time",
    "refresh",
    "display",
    "intros",
    "radio",
    "power",
    "done",
]


def wizard_steps(w: dict[str, Any] | None = None) -> list[tuple[str, str]]:
    """Omit Time + Refresh unless Pi PWR IN (HAT flash / Set_Time possible)."""
    if w is None:
        w = _wizard()
    w = _ensure_power_flags(w)
    loc = normalize_locale(w.get("locale") or session.get("locale"))
    slugs = list(ALL_STEP_SLUGS)
    if not w.get("hat_wake_editable"):
        slugs = [s for s in slugs if s not in ("time", "refresh")]
    return [(s, t(f"step.{s}", loc)) for s in slugs]


def step_index(name: str, steps: list[tuple[str, str]] | None = None) -> int:
    seq = steps if steps is not None else wizard_steps()
    for i, (slug, _) in enumerate(seq):
        if slug == name:
            return i
    return 0


def _run(
    cmd: list[str],
    *,
    timeout: int = 60,
    cwd: Path | None = None,
) -> subprocess.CompletedProcess:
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


def _finish_background(wizard: dict[str, Any]) -> None:
    """Apply settings, refresh screen, then optional HAT flash. Halt already armed."""
    from apply_settings import flash_hat_firmware
    from network import (
        connect_wifi,
        restore_home_wifi,
        set_bluetooth,
        set_wifi_radio,
        stop_hotspot,
    )

    try:
        time.sleep(2)
        do_flash = bool(wizard.get("hat_wake_editable"))
        try:
            # Flash AFTER e-paper refresh — OpenOCD reset must not skip/block the panel write.
            log = apply_all(
                REPO_ROOT,
                wizard,
                connect_wifi_now=False,
                flash_firmware=False,
            )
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
        result = _run(refresh, timeout=120, cwd=REPO_ROOT)
        if result.stdout:
            print(result.stdout, flush=True)
        if result.stderr:
            print(result.stderr, flush=True)
        if result.returncode != 0:
            print(f"e-paper refresh failed (exit {result.returncode})", flush=True)

        if do_flash:
            # Avoid button listener treating OpenOCD/UART noise as setup trigger.
            _run(["systemctl", "stop", "displayyy-setup-button.service"], timeout=30)
            try:
                for line in flash_hat_firmware(REPO_ROOT, locale=wizard.get("locale")):
                    print(f"flash: {line}", flush=True)
            except Exception as exc:
                print(f"flash_hat_firmware failed: {exc}", flush=True)
            time.sleep(2)

        print("Setup work done — powering off now.", flush=True)
        _poweroff_now()
    except Exception as exc:
        print(f"_finish_background crashed: {exc}", flush=True)
        _poweroff_now()
    finally:
        with contextlib.suppress(OSError):
            FINISHING_PATH.unlink(missing_ok=True)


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
    loc = _set_request_locale(_active_locale())
    steps = wizard_steps(_wizard())
    return render_template(
        "finished.html",
        step_index=len(steps) - 1,
        step_total=len(steps),
        title=t("step.done", loc),
    )


@app.route("/step/<name>", methods=["GET", "POST"])
def step(name: str):
    w = _ensure_power_flags(_wizard())
    loc = _set_request_locale(_active_locale(w))
    w["locale"] = loc
    session["wizard"] = w
    session.modified = True
    steps = wizard_steps(w)
    allowed = {s[0] for s in steps}
    if name not in allowed:
        # e.g. /step/refresh without Pi PWR IN
        return redirect(url_for("index"))

    idx = step_index(name, steps)

    if request.method == "POST":
        if name == "welcome":
            if request.form.get("pwr_in_confirm") == "on":
                w["hat_wake_editable"] = True
                w["hat_wake_user_confirmed"] = True
                print("Power: user confirmed Pi PWR IN", flush=True)
        elif name == "wifi":
            w["wifi_ssid"] = request.form.get("wifi_ssid", "").strip()
            w["wifi_password"] = request.form.get("wifi_password", "")
            if not w["wifi_ssid"]:
                w["wifi_password"] = ""
                w["wifi_skip"] = True
            else:
                w["wifi_skip"] = False
        elif name == "time":
            if not w.get("hat_wake_editable"):
                return redirect(url_for("step", name="display"))
            w["timezone"] = request.form.get("timezone", w["timezone"]).strip()
            w["manual_date"] = request.form.get("manual_date", "").strip()
            w["manual_time"] = request.form.get("manual_time", "").strip()
            w["keep_auto_sync"] = request.form.get("keep_auto_sync") == "on"
        elif name == "refresh":
            if not w.get("hat_wake_editable"):
                return redirect(url_for("step", name="display"))
            w["refresh_every"] = request.form.get("refresh_every", "day")
            w["refresh_at"] = request.form.get("refresh_at", "00:05")
        elif name == "display":
            categories = _content_categories(locale=w.get("locale"))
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
            if w.get("has_sequence"):
                w["background_enabled"] = request.form.get("background_enabled") == "on"
            else:
                w["background_enabled"] = False
            preset = str(request.form.get("font_preset") or w.get("font_preset") or "normal")
            w["font_preset"] = preset if preset in FONT_PRESET_IDS else "normal"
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
        elif name == "power":
            w["shutdown_after_refresh"] = request.form.get("shutdown_after_refresh") == "on"
            try:
                warn_pct = int(request.form.get("warn_percent", w.get("warn_percent", 40)))
            except (TypeError, ValueError):
                warn_pct = 40
            w["warn_percent"] = warn_pct if warn_pct in WARN_PERCENT_CHOICES else 40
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
            try:
                FINISHING_PATH.write_text("1", encoding="utf-8")
            except OSError as exc:
                print(f"Could not write finishing flag: {exc}", flush=True)
            # Flash + make can exceed 2 min — arm a longer halt when flashing.
            halt_min = 20 if payload.get("hat_wake_editable") else 2
            _schedule_poweroff(minutes=halt_min)
            threading.Thread(
                target=_finish_background,
                args=(payload,),
                daemon=False,
            ).start()
            return redirect(url_for("finished"))

        session["wizard"] = w
        session.modified = True
        steps = wizard_steps(w)
        idx = step_index(name, steps)

        action = request.form.get("action", "next")
        # Stay on intros page after add/remove.
        if name == "intros" and (action == "add_intro" or str(action).startswith("remove_intro:")):
            return redirect(url_for("step", name="intros"))
        if action == "back" and idx > 0:
            return redirect(url_for("step", name=steps[idx - 1][0]))
        if action == "next" and idx < len(steps) - 1:
            if name == "display" and not any((w.get("show") or {}).values()):
                return render_template(
                    "display.html",
                    error=t("display.error_none", loc),
                    name=name,
                    title=steps[idx][1],
                    step_index=idx,
                    step_total=len(steps),
                    wizard=w,
                    categories=_content_categories(locale=loc),
                    now=dt.datetime.now().strftime("%H:%M:%S"),
                    date=format_long_date(dt.datetime.now(), loc),
                )
            if name == "intros" and not (w.get("intro_options") or []):
                return render_template(
                    "intros.html",
                    error=t("intros.error_none", loc),
                    name=name,
                    title=steps[idx][1],
                    step_index=idx,
                    step_total=len(steps),
                    wizard=w,
                    now=dt.datetime.now().strftime("%H:%M:%S"),
                    date=format_long_date(dt.datetime.now(), loc),
                )
            return redirect(url_for("step", name=steps[idx + 1][0]))

    ctx: dict[str, Any] = {
        "name": name,
        "title": steps[idx][1],
        "step_index": idx,
        "step_total": len(steps),
        "wizard": w,
        "now": dt.datetime.now().strftime("%H:%M:%S"),
        "now_hm": dt.datetime.now().strftime("%H:%M:%S"),
        "today": dt.datetime.now().strftime("%Y-%m-%d"),
        "date": format_long_date(dt.datetime.now(), loc),
        "error": None,
    }

    if name == "wifi":
        ctx["saved_wifi"] = list_saved_wifi_names()
    if name == "time":
        tz_all = list_timezones()
        ctx["timezones"] = [z for z in tz_all if z.startswith("Europe/")] or tz_all[:40]

    if name == "display":
        categories = _content_categories(locale=loc)
        show_map = dict(w.get("show") or {})
        for row in categories:
            show_map.setdefault(row["key"], True)
        w["show"] = show_map
        w["has_sequence"] = _sequence_available()
        if not w["has_sequence"]:
            w["background_enabled"] = False
        session["wizard"] = w
        session.modified = True
        ctx["categories"] = categories
        ctx["wizard"] = w

    if name == "done":
        show_map = w.get("show") or {}
        title_cfg = apply_locale_to_display({"locale": loc, "display": {}}, loc)
        parts = [wizard_title(k, title_cfg) for k, on in show_map.items() if on]
        ctx["content_summary"] = ", ".join(parts) if parts else t("done.content_none", loc)
        rot = int(w.get("rotate", 0) or 0)
        ctx["rotate_summary"] = t("done.rotate_180" if rot == 180 else "done.rotate_0", loc)
        if w.get("has_sequence"):
            ctx["background_summary"] = t(
                "done.decor_yes" if w.get("background_enabled", True) else "done.decor_no",
                loc,
            )
        else:
            ctx["background_summary"] = None
        md = w.get("manual_date") or ""
        mt = (w.get("manual_time") or "")[:5]
        ctx["time_summary"] = f"{md} {mt}".strip() if md else "—"
        ctx["radio_summary"] = t(
            "done.radio_summary",
            loc,
            wifi="on" if w.get("wifi_enabled", True) else "off",
            bluetooth="on" if w.get("bluetooth_enabled", True) else "off",
        )
        n_intro = len(w.get("intro_options") or [])
        ctx["intros_summary"] = t(
            "done.intros_one" if n_intro == 1 else "done.intros_many",
            loc,
            n=n_intro,
        )
        preset = str(w.get("font_preset") or "normal")
        if preset not in FONT_PRESET_IDS:
            preset = "normal"
        ctx["font_summary"] = t(f"done.font_{preset}", loc)
        ctx["shutdown_summary"] = t(
            "done.shutdown_yes" if w.get("shutdown_after_refresh") else "done.shutdown_no",
            loc,
        )
        try:
            warn_pct = int(w.get("warn_percent", 40))
        except (TypeError, ValueError):
            warn_pct = 40
        if warn_pct not in WARN_PERCENT_CHOICES:
            warn_pct = 40
        ctx["warn_summary"] = t("done.warn_percent", loc, pct=warn_pct)

    return render_template(f"{name}.html", **ctx)


def run_server(host: str = "0.0.0.0", port: int = 80) -> None:
    app.run(host=host, port=port, threaded=True, use_reloader=False)
