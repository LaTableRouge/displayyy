"""Hotspot + captive DNS for setup mode (NetworkManager)."""

from __future__ import annotations

import datetime as dt
import subprocess
import sys
import time
from pathlib import Path

_APP = Path(__file__).resolve().parents[1] / "app"
if str(_APP) not in sys.path:
    sys.path.insert(0, str(_APP))

from i18n import DEFAULT_LOCALE, locale_from_config, t  # noqa: E402

HOTSPOT_CON_NAME = "Displayyy-Setup"
DEFAULT_SSID_PREFIX = "Displayyy"
DEFAULT_PASSWORD = "displayyy1"
DNSMASQ_SNIPPET = Path("/etc/NetworkManager/dnsmasq-shared.d/displayyy-captive.conf")
CAPTIVE_DNS_LINE = "address=/#/{gateway}\n"


def run(cmd: list[str], *, check: bool = True, timeout: int = 45) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            check=check,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        if check:
            raise
        return subprocess.CompletedProcess(
            cmd,
            124,
            exc.stdout.decode() if isinstance(exc.stdout, bytes) else (exc.stdout or ""),
            f"timeout after {timeout}s",
        )


def hotspot_ssid() -> str:
    try:
        with open("/etc/machine-id", encoding="utf-8") as f:
            mid = f.read().strip()[-4:].upper()
        return f"{DEFAULT_SSID_PREFIX}-{mid}"
    except OSError:
        return f"{DEFAULT_SSID_PREFIX}-SETUP"


def wlan_interface() -> str:
    result = run(["nmcli", "-t", "-f", "DEVICE,TYPE", "dev", "status"], check=False)
    for line in result.stdout.splitlines():
        parts = line.split(":")
        if len(parts) >= 2 and parts[1] == "wifi":
            return parts[0]
    return "wlan0"


def gateway_ip(iface: str) -> str | None:
    result = run(["nmcli", "-g", "IP4.ADDRESS", "dev", "show", iface], check=False)
    for line in result.stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        # 10.42.0.1/24
        return line.split("/")[0]
    return None


def install_captive_dns(gateway: str) -> None:
    DNSMASQ_SNIPPET.parent.mkdir(parents=True, exist_ok=True)
    DNSMASQ_SNIPPET.write_text(CAPTIVE_DNS_LINE.format(gateway=gateway), encoding="utf-8")
    run(["systemctl", "reload", "NetworkManager"], check=False)


def remove_captive_dns() -> None:
    if DNSMASQ_SNIPPET.is_file():
        DNSMASQ_SNIPPET.unlink()
    run(["systemctl", "reload", "NetworkManager"], check=False)


def stop_hotspot() -> None:
    iface = wlan_interface()
    run(["nmcli", "radio", "wifi", "on"], check=False)
    # Down our hotspot connection if present
    result = run(["nmcli", "-t", "-f", "NAME", "con", "show"], check=False)
    for name in result.stdout.splitlines():
        if name == HOTSPOT_CON_NAME or name.startswith(DEFAULT_SSID_PREFIX):
            run(["nmcli", "con", "down", name], check=False)
            run(["nmcli", "con", "delete", name], check=False)
    run(["nmcli", "dev", "disconnect", iface], check=False)
    remove_captive_dns()


def start_hotspot() -> tuple[str, str, str]:
    """Start AP. Returns (ssid, password, portal_url)."""
    stop_hotspot()
    iface = wlan_interface()
    ssid = hotspot_ssid()
    password = DEFAULT_PASSWORD

    run(["nmcli", "radio", "wifi", "on"], check=False)
    run(
        [
            "nmcli",
            "dev",
            "wifi",
            "hotspot",
            "ifname",
            iface,
            "con-name",
            HOTSPOT_CON_NAME,
            "ssid",
            ssid,
            "password",
            password,
            "band",
            "bg",
        ],
        check=True,
    )
    time.sleep(2)
    gw = gateway_ip(iface) or "10.42.0.1"
    install_captive_dns(gw)
    time.sleep(1)
    portal_url = f"http://{gw}/"
    return ssid, password, portal_url


def list_saved_wifi_names() -> list[str]:
    result = run(["nmcli", "-t", "-f", "NAME,TYPE", "con", "show"], check=False)
    names: list[str] = []
    for line in result.stdout.splitlines():
        parts = line.split(":")
        if len(parts) >= 2 and parts[1] == "802-11-wireless" and parts[0] != HOTSPOT_CON_NAME:
            names.append(parts[0])
    return sorted(set(names))


def connect_wifi(ssid: str, password: str) -> tuple[bool, str]:
    if not ssid.strip():
        return True, "Skipped"
    iface = wlan_interface()
    run(["nmcli", "radio", "wifi", "on"], check=False)
    run(["nmcli", "dev", "wifi", "rescan"], check=False)
    time.sleep(3)

    # Prefer updating an existing connection profile, then activate it.
    existing = list_saved_wifi_names()
    if ssid in existing:
        if password:
            run(
                ["nmcli", "con", "mod", ssid, "wifi-sec.psk", password],
                check=False,
            )
        result = run(["nmcli", "con", "up", ssid], check=False)
        if result.returncode == 0:
            return True, "Connected (existing profile)"
        err = (result.stderr or result.stdout or "unknown error").strip()
        return False, err

    cmd = ["nmcli", "dev", "wifi", "connect", ssid, "ifname", iface]
    if password:
        cmd += ["password", password]
    result = run(cmd, check=False)
    if result.returncode == 0:
        return True, "Connected"
    err = (result.stderr or result.stdout or "unknown error").strip()
    return False, err


def restore_home_wifi() -> tuple[bool, str]:
    """After stopping the setup AP, bring back a saved client Wi-Fi profile."""
    run(["nmcli", "radio", "wifi", "on"], check=False)
    names = list_saved_wifi_names()
    if not names:
        return False, "No saved Wi-Fi profiles"

    # Prefer connections with autoconnect yes.
    result = run(
        ["nmcli", "-t", "-f", "NAME,TYPE,AUTOCONNECT", "con", "show"],
        check=False,
    )
    preferred: list[str] = []
    others: list[str] = []
    for line in result.stdout.splitlines():
        parts = line.split(":")
        if len(parts) < 3 or parts[1] != "802-11-wireless":
            continue
        if parts[0] == HOTSPOT_CON_NAME or parts[0].startswith(DEFAULT_SSID_PREFIX):
            continue
        (preferred if parts[2].lower() in ("yes", "true") else others).append(parts[0])

    for name in preferred + others + names:
        up = run(["nmcli", "con", "up", name], check=False)
        if up.returncode == 0:
            return True, f"Restored {name}"
    return False, "Could not activate a saved Wi-Fi profile"


def current_timezone() -> str:
    result = run(["timedatectl", "show", "-p", "Timezone", "--value"], check=False)
    return result.stdout.strip() or "Europe/Paris"


def list_timezones() -> list[str]:
    result = run(["timedatectl", "list-timezones"], check=False)
    return [z.strip() for z in result.stdout.splitlines() if z.strip()]


def set_timezone(tz: str) -> None:
    run(["timedatectl", "set-timezone", tz], check=True)


def set_system_datetime(when: dt.datetime, *, enable_ntp_after: bool = True) -> None:
    """Set OS clock. Optionally re-enable NTP so Internet can correct later."""
    # Disable NTP first or set-time may be ignored.
    run(["timedatectl", "set-ntp", "false"], check=False)
    stamp = when.strftime("%Y-%m-%d %H:%M:%S")
    run(["timedatectl", "set-time", stamp], check=True)
    if enable_ntp_after:
        run(["timedatectl", "set-ntp", "true"], check=False)


def set_wifi_radio(enabled: bool, *, locale: str | None = None) -> tuple[bool, str]:
    """Turn Wi-Fi radio on/off (NetworkManager)."""
    loc = locale or DEFAULT_LOCALE
    state = "on" if enabled else "off"
    result = run(["nmcli", "radio", "wifi", state], check=False)
    if result.returncode == 0:
        return True, t("net.wifi_radio", loc, state=state)
    err = (result.stderr or result.stdout or "unknown").strip()
    return False, err


def set_bluetooth(enabled: bool, *, locale: str | None = None) -> tuple[bool, str]:
    """Soft-block / unblock Bluetooth via rfkill."""
    loc = locale or DEFAULT_LOCALE
    # Prefer rfkill; fall back to bluetoothctl power.
    action = "unblock" if enabled else "block"
    result = run(["rfkill", action, "bluetooth"], check=False)
    if result.returncode == 0:
        if enabled:
            run(["bluetoothctl", "power", "on"], check=False)
        else:
            run(["bluetoothctl", "power", "off"], check=False)
        return True, t("net.bluetooth", loc, state="on" if enabled else "off")
    # Some images lack bluetooth hardware — treat as soft success.
    err = (result.stderr or result.stdout or "").strip()
    if "cannot find" in err.lower() or "no bluetooth" in err.lower():
        return True, t("net.bluetooth_absent", loc)
    return False, err or "rfkill failed"


def apply_radios_from_config(cfg: dict) -> list[str]:
    setup = cfg.get("setup", {})
    loc = locale_from_config(cfg)
    wifi_on = bool(setup.get("wifi_enabled", True))
    bt_on = bool(setup.get("bluetooth_enabled", True))
    lines: list[str] = []
    ok, msg = set_wifi_radio(wifi_on, locale=loc)
    lines.append(msg if ok else t("net.wifi_fail", loc, msg=msg))
    ok, msg = set_bluetooth(bt_on, locale=loc)
    lines.append(msg if ok else t("net.bluetooth_fail", loc, msg=msg))
    return lines
