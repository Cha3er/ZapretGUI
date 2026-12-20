"""Zapret domain logic mirroring service.bat behavior."""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import urllib.request

from . import winutil
from .strategy_args import extract_winws_args, service_version

SERVICE_NAME = "zapret"
WINDIVERT_SERVICES = ["WinDivert", "WinDivert14"]
CONFLICTING_BYPASS_SERVICES = ["GoodbyeDPI", "discordfix_zapret", "winws1", "winws2"]
SRV_REGISTRY = r"SYSTEM\CurrentControlSet\Services\zapret"
STRATEGY_REG_VALUE = "zapret-discord-youtube"
# Zapret 2.0.0 switched from the C engine to the Lua-based winws2.
WINWS_EXE = "winws2.exe"
WINWS_EXES = ("winws.exe", "winws2.exe")

GITHUB_VERSION_URL = "https://raw.githubusercontent.com/Flowseal/zapret-discord-youtube/main/.service/version.txt"
GITHUB_RELEASE_URL = "https://github.com/Flowseal/zapret-discord-youtube/releases/tag/"
GITHUB_DOWNLOAD_URL = "https://github.com/Flowseal/zapret-discord-youtube/releases/latest"
IPSET_UPDATE_URL = "https://raw.githubusercontent.com/Flowseal/zapret-discord-youtube/refs/heads/main/.service/ipset-service.txt"
HOSTS_UPDATE_URL = "https://raw.githubusercontent.com/Flowseal/zapret-discord-youtube/refs/heads/main/.service/hosts"
DPI_SUITE_URL = "https://hyperion-cs.github.io/dpi-checkers/ru/tcp-16-20/suite.v2.json"

DUMMY_IPSET = "203.0.113.113/32"

# Default candidate zapret locations (user can override in app settings)
def default_zapret_candidates() -> list[str]:
    cands: list[str] = []
    env = os.environ.get("ZAPRET_DIR")
    if env:
        cands.append(env)
    # Zapret managed by ZapretGUI itself (auto-downloaded into app folder)
    try:
        from .updater import bundled_zapret_dir

        cands.append(bundled_zapret_dir())
    except Exception:
        pass
    # Pick up any extracted zapret-discord-youtube-* build on F:/C:,
    # newest version first (2.0.0 > 1.10.4 lexicographically).
    for root in ("F:" + os.sep, "C:" + os.sep):
        try:
            names = [
                n for n in os.listdir(root)
                if n.lower().startswith("zapret-discord-youtube")
                and os.path.isdir(os.path.join(root, n))
            ]
        except OSError:
            continue
        for name in sorted(names, reverse=True):
            cands.append(os.path.join(root, name))
    cands += [
        r"F:\zapret-discord-youtube-2.0.0",
        r"F:\zapret-discord-youtube",
        r"C:\zapret-discord-youtube-2.0.0",
        r"C:\zapret-discord-youtube",
        r"C:\zapret",
    ]
    here = os.path.dirname(os.path.abspath(__file__))
    cands.append(os.path.dirname(os.path.dirname(here)))
    # de-duplicate while preserving order
    seen = set()
    out = []
    for c in cands:
        key = os.path.normcase(os.path.abspath(c))
        if key not in seen:
            seen.add(key)
            out.append(c)
    return out


def is_zapret_dir(path: str) -> bool:
    if not path or not os.path.isdir(path):
        return False
    if not os.path.exists(os.path.join(path, "service.bat")):
        return False
    if not os.path.isdir(os.path.join(path, "bin")):
        return False
    if any(os.path.exists(os.path.join(path, "bin", exe)) for exe in WINWS_EXES):
        return True
    return os.path.isdir(os.path.join(path, "lists"))


def find_zapret() -> str | None:
    for c in default_zapret_candidates():
        if is_zapret_dir(c):
            return os.path.abspath(c)
    return None


# --------------------------------------------------------------------------- #
# TCP timestamps
# --------------------------------------------------------------------------- #
def tcp_timestamps_enabled() -> bool:
    if not winutil.is_windows():
        return True
    r = winutil.run(["netsh", "interface", "tcp", "show", "global"])
    for line in r.output.splitlines():
        if "timestamps" in line.lower() and "enabled" in line.lower():
            return True
    return False


def tcp_enable() -> bool:
    if not winutil.is_windows():
        return True
    if tcp_timestamps_enabled():
        return True
    r = winutil.run(["netsh", "interface", "tcp", "set", "global", "timestamps=enabled"])
    return r.returncode == 0


# --------------------------------------------------------------------------- #
# Service install / remove / status
# --------------------------------------------------------------------------- #
def install_service(zapret_dir: str, strategy_name: str) -> dict:
    """Mirror service.bat :service_install. Returns report dict."""
    report = {"ok": False, "strategy": strategy_name, "args": None, "steps": [], "error": None}
    zapret_dir = os.path.abspath(zapret_dir)
    bin_path = os.path.join(zapret_dir, "bin")
    winws = os.path.join(bin_path, WINWS_EXE)
    strategy_path = os.path.join(zapret_dir, strategy_name)

    if not os.path.exists(winws):
        report["error"] = f"{WINWS_EXE} not found in {bin_path}"
        return report
    if not os.path.exists(strategy_path):
        report["error"] = f"strategy not found: {strategy_path}"
        return report

    args = extract_winws_args(zapret_dir, strategy_path)
    report["args"] = args
    if not args:
        report["error"] = "failed to extract winws arguments from strategy"
        return report

    tcp_enable()
    report["steps"].append("tcp timestamps enabled")

    # stop existing service / kill winws
    winutil.run(["net", "stop", SERVICE_NAME])
    winutil.sc(["delete", SERVICE_NAME])
    for exe in WINWS_EXES:
        winutil.kill_process(exe)
    report["steps"].append("previous service removed / winws stopped")

    # create service via a temporary batch using service.bat's exact sc syntax
    # (sc.exe quoting on Windows is fragile; batch `sc create ... binPath= "\"...\""` is proven)
    tmp_bat = os.path.join(winutil.temp_dir(), f"zapretgui_sc_create_{os.getpid()}.bat")
    winws_esc = winws.replace("%", "%%")
    args_esc = args.replace("%", "%%")
    batch = (
        "@echo off\r\n"
        f'sc create {SERVICE_NAME} binPath= "\\"{winws_esc}\\" {args_esc}" '
        f'DisplayName= zapret start= auto\r\n'
    )
    try:
        with open(tmp_bat, "w", encoding="utf-8") as fh:
            fh.write(batch)
        r = winutil.run(["cmd.exe", "/c", tmp_bat], timeout=30)
    finally:
        try:
            os.remove(tmp_bat)
        except OSError:
            pass
    if r.returncode != 0:
        report["error"] = "sc create failed: " + r.output.strip()
        return report
    report["steps"].append("service created")

    winutil.sc(["description", SERVICE_NAME, "Zapret DPI bypass software"])

    r = winutil.sc(["start", SERVICE_NAME])
    started = r.returncode == 0 or winutil.service_state(SERVICE_NAME) == "RUNNING"
    report["steps"].append("service started" if started else "service start returned: " + r.output.strip())

    base = os.path.splitext(strategy_name)[0]
    winutil.reg_set_sz("HKEY_LOCAL_MACHINE", SRV_REGISTRY, STRATEGY_REG_VALUE, base)
    report["steps"].append("strategy recorded in registry")

    report["ok"] = winutil.service_state(SERVICE_NAME) in ("RUNNING", "START_PENDING") or started
    if not report["ok"]:
        report["error"] = "service created but not running; see logs"
    return report


def remove_services(also_conflicts: bool = False) -> dict:
    """Mirror service.bat :service_remove."""
    steps = []
    if winutil.service_exists(SERVICE_NAME):
        winutil.run(["net", "stop", SERVICE_NAME])
        r = winutil.sc(["delete", SERVICE_NAME])
        steps.append("zapret removed" if r.returncode == 0 else "zapret delete returned: " + r.output.strip())
    else:
        steps.append("zapret not installed")

    for exe in WINWS_EXES:
        winutil.kill_process(exe)
    steps.append("winws stopped")

    for svc in WINDIVERT_SERVICES:
        if winutil.service_exists(svc):
            winutil.run(["net", "stop", svc])
            winutil.sc(["delete", svc])
            steps.append(f"{svc} removed")
        else:
            # service.bat always attempts net stop / sc delete for WinDivert*
            winutil.run(["net", "stop", svc])
            winutil.sc(["delete", svc])

    if also_conflicts:
        for svc in CONFLICTING_BYPASS_SERVICES:
            if winutil.service_exists(svc):
                winutil.run(["net", "stop", svc])
                winutil.sc(["delete", svc])
                steps.append(f"conflicting service {svc} removed")
        for svc in WINDIVERT_SERVICES:
            winutil.run(["net", "stop", svc])
            winutil.sc(["delete", svc])
    return {"ok": True, "steps": steps}


def service_status(zapret_dir: str | None) -> dict:
    """Mirror service.bat :service_status."""
    info = {
        "zapret_state": winutil.service_state(SERVICE_NAME),
        "zapret_installed": winutil.service_exists(SERVICE_NAME),
        "installed_from": winutil.reg_get("HKEY_LOCAL_MACHINE", SRV_REGISTRY, STRATEGY_REG_VALUE),
        "windivert_state": winutil.service_state("WinDivert"),
        "windivert_installed": winutil.service_exists("WinDivert"),
        "windivert14_state": winutil.service_state("WinDivert14"),
        "winws_running": any(winutil.process_running(exe) for exe in WINWS_EXES),
        "engine": WINWS_EXE,
        "windivert_sys_present": False,
        "bin_path": None,
        "start_type": winutil.service_start_type(SERVICE_NAME),
        "version": service_version(zapret_dir) if zapret_dir else None,
    }
    bin_dir = os.path.join(zapret_dir, "bin") if zapret_dir else None
    if bin_dir:
        info["bin_path"] = bin_dir
        info["windivert_sys_present"] = any(
            name.lower().endswith(".sys") for name in os.listdir(bin_dir)
        ) if os.path.isdir(bin_dir) else False
    return info


def restart_service(zapret_dir: str) -> dict:
    info = service_status(zapret_dir)
    if not info["zapret_installed"]:
        return {"ok": False, "error": "zapret service is not installed"}
    winutil.run(["net", "stop", SERVICE_NAME])
    r = winutil.sc(["start", SERVICE_NAME])
    return {"ok": r.returncode == 0 or winutil.service_state(SERVICE_NAME) == "RUNNING",
            "state": winutil.service_state(SERVICE_NAME)}


# --------------------------------------------------------------------------- #
# IPSet filter
# --------------------------------------------------------------------------- #
def lists_dir(zapret_dir: str) -> str:
    return os.path.join(zapret_dir, "lists")


def ipset_file(zapret_dir: str) -> str:
    return os.path.join(lists_dir(zapret_dir), "ipset-all.txt")


def ipset_backup_file(zapret_dir: str) -> str:
    return ipset_file(zapret_dir) + ".backup"


def ipset_status(zapret_dir: str) -> str:
    """Mirror service.bat :ipset_switch_status -> loaded/none/any."""
    f = ipset_file(zapret_dir)
    try:
        with open(f, encoding="utf-8", errors="replace") as fh:
            raw = fh.read()
    except OSError:
        return "none"
    lines = [l for l in raw.splitlines() if l.strip() != ""]
    if len(lines) == 0:
        return "any"
    if DUMMY_IPSET in raw:
        return "none"
    return "loaded"


def ipset_count(zapret_dir: str) -> int:
    try:
        with open(ipset_file(zapret_dir), encoding="utf-8", errors="replace") as fh:
            return sum(1 for l in fh if l.strip())
    except OSError:
        return 0


def ipset_set_mode(zapret_dir: str, target: str) -> dict:
    """Mirror service.bat :ipset_switch. target in loaded/none/any."""
    list_file = ipset_file(zapret_dir)
    backup = ipset_backup_file(zapret_dir)
    current = ipset_status(zapret_dir)
    os.makedirs(lists_dir(zapret_dir), exist_ok=True)
    try:
        if target == "none":
            # current -> none: backup real list, write dummy
            if os.path.exists(backup):
                os.remove(backup)
            if os.path.exists(list_file):
                shutil.copy2(list_file, backup)
            with open(list_file, "w", encoding="utf-8") as f:
                f.write(DUMMY_IPSET + "\n")
            return {"ok": True, "mode": "none"}
        if target == "any":
            # backup a real list before emptying so 'loaded' can restore it
            if current == "loaded" and not os.path.exists(backup) and os.path.exists(list_file):
                shutil.copy2(list_file, backup)
            with open(list_file, "w", encoding="utf-8") as f:
                f.write("")
            return {"ok": True, "mode": "any"}
        if target == "loaded":
            # restore from backup
            if not os.path.exists(backup):
                return {"ok": False, "mode": current,
                        "error": "no backup to restore; update list first"}
            if os.path.exists(list_file):
                os.remove(list_file)
            shutil.move(backup, list_file)
            return {"ok": True, "mode": "loaded"}
    except OSError as e:
        return {"ok": False, "error": str(e)}
    return {"ok": False, "error": "unknown target"}


def ipset_cycle(zapret_dir: str) -> dict:
    """service.bat cycles loaded->none->any->loaded."""
    cur = ipset_status(zapret_dir)
    nxt = {"loaded": "none", "none": "any", "any": "loaded"}[cur]
    return ipset_set_mode(zapret_dir, nxt)


def update_ipset_list(zapret_dir: str) -> dict:
    """Mirror service.bat :ipset_update."""
    list_file = ipset_file(zapret_dir)
    os.makedirs(lists_dir(zapret_dir), exist_ok=True)
    try:
        # backup current before overwrite
        if os.path.exists(list_file) and ipset_status(zapret_dir) == "loaded":
            shutil.copy2(list_file, ipset_backup_file(zapret_dir))
        tmp = list_file + ".download"
        _download(IPSET_UPDATE_URL, tmp, timeout=15)
        if not os.path.exists(tmp) or os.path.getsize(tmp) == 0:
            if os.path.exists(tmp):
                os.remove(tmp)
            return {"ok": False, "error": "download failed or empty"}
        os.replace(tmp, list_file)
        return {"ok": True, "count": ipset_count(zapret_dir)}
    except Exception as e:
        return {"ok": False, "error": str(e)}


# --------------------------------------------------------------------------- #
# Auto-update-check flag
# --------------------------------------------------------------------------- #
def check_updates_enabled(zapret_dir: str) -> bool:
    return os.path.exists(os.path.join(zapret_dir, "utils", "check_updates.enabled"))


def set_check_updates(zapret_dir: str, enabled: bool) -> bool:
    flag = os.path.join(zapret_dir, "utils", "check_updates.enabled")
    try:
        os.makedirs(os.path.dirname(flag), exist_ok=True)
        if enabled:
            with open(flag, "w", encoding="utf-8") as f:
                f.write("ENABLED\n")
        else:
            if os.path.exists(flag):
                os.remove(flag)
        return True
    except OSError:
        return False


# --------------------------------------------------------------------------- #
# Replace active fakes
# --------------------------------------------------------------------------- #
def _sha256(path: str) -> str | None:
    try:
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                h.update(chunk)
        return h.hexdigest().upper()
    except OSError:
        return None


def list_fakes(zapret_dir: str) -> dict:
    bin_dir = os.path.join(zapret_dir, "bin")
    fakes = []  # (name, sha256)
    if os.path.isdir(bin_dir):
        for name in sorted(os.listdir(bin_dir)):
            if not name.lower().endswith(".bin"):
                continue
            base = name[:-4]
            if base.startswith("ACTIVE_"):
                continue
            fakes.append((base, _sha256(os.path.join(bin_dir, name))))
    discord_active = os.path.join(bin_dir, "ACTIVE_DISCORD_UDP.bin")
    game_active = os.path.join(bin_dir, "ACTIVE_GAME_UDP.bin")
    discord_hash = _sha256(discord_active)
    game_hash = _sha256(game_active)

    def current(target_hash):
        if not target_hash:
            return None
        for name, h in fakes:
            if h and h.upper() == target_hash.upper():
                return name
        return None

    return {
        "fakes": [n for n, _ in fakes],
        "current_discord": current(discord_hash),
        "current_game": current(game_hash),
        "discord_active_exists": os.path.exists(discord_active),
        "game_active_exists": os.path.exists(game_active),
    }


def replace_active_fake(zapret_dir: str, fake_type: str, fake_name: str) -> dict:
    bin_dir = os.path.join(zapret_dir, "bin")
    source = os.path.join(bin_dir, fake_name + ".bin")
    if fake_type == "discord":
        active = os.path.join(bin_dir, "ACTIVE_DISCORD_UDP.bin")
    elif fake_type == "game":
        active = os.path.join(bin_dir, "ACTIVE_GAME_UDP.bin")
    else:
        return {"ok": False, "error": "unknown fake type"}
    if not os.path.exists(source):
        return {"ok": False, "error": f"fake not found: {source}"}
    try:
        if os.path.exists(active):
            os.remove(active)
        shutil.copy2(source, active)
        return {"ok": True}
    except OSError as e:
        return {"ok": False, "error": str(e)}


# --------------------------------------------------------------------------- #
# Updates
# --------------------------------------------------------------------------- #
def _download(url: str, dest: str, timeout: float = 15) -> None:
    req = urllib.request.Request(url, headers={"Cache-Control": "no-cache", "User-Agent": "ZapretGUI"})
    with urllib.request.urlopen(req, timeout=timeout) as resp, open(dest, "wb") as f:
        shutil.copyfileobj(resp, f)


def _fetch_text(url: str, timeout: float = 8) -> str | None:
    try:
        req = urllib.request.Request(url, headers={"Cache-Control": "no-cache", "User-Agent": "ZapretGUI"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read().decode("utf-8", "replace").strip()
    except Exception:
        return None


def version_tuple(v: str) -> tuple:
    parts = []
    for p in v.strip().split("."):
        num = "".join(ch for ch in p if ch.isdigit())
        parts.append(int(num) if num else 0)
    return tuple(parts)


def check_for_updates(zapret_dir: str) -> dict:
    """Mirror service.bat :service_check_updates."""
    local = service_version(zapret_dir) or "0.0.0"
    remote = _fetch_text(GITHUB_VERSION_URL, timeout=5)
    if remote is None:
        return {"ok": False, "local": local, "remote": None,
                "update_available": False,
                "error": "failed to fetch latest version (no network / GitHub unreachable)",
                "release_url": GITHUB_DOWNLOAD_URL}
    update_available = version_tuple(remote) > version_tuple(local)
    return {
        "ok": True,
        "local": local,
        "remote": remote,
        "update_available": update_available,
        "release_url": GITHUB_RELEASE_URL + remote,
        "download_url": GITHUB_DOWNLOAD_URL,
    }


# --------------------------------------------------------------------------- #
# Hosts file
# --------------------------------------------------------------------------- #
def hosts_file_path() -> str:
    root = os.environ.get("SystemRoot", r"C:\Windows")
    return os.path.join(root, "System32", "drivers", "etc", "hosts")


def update_hosts_check(zapret_dir: str) -> dict:
    """Mirror service.bat :hosts_update (check; doesn't auto-apply)."""
    tmp = os.path.join(winutil.temp_dir(), "zapret_hosts.txt")
    try:
        _download(HOSTS_UPDATE_URL + "?t=zapretgui", tmp, timeout=10)
    except Exception as e:
        return {"ok": False, "error": f"failed to download hosts file: {e}",
                "hosts_url": HOSTS_UPDATE_URL, "temp": None, "needs_update": True}
    try:
        with open(tmp, encoding="utf-8", errors="replace") as f:
            content = [l.rstrip("\n") for l in f.read().splitlines() if l.strip()]
    except OSError as e:
        return {"ok": False, "error": str(e), "needs_update": True, "temp": tmp}
    first = content[0] if content else ""
    last = content[-1] if content else ""
    hosts = hosts_file_path()
    try:
        with open(hosts, encoding="utf-8", errors="replace") as f:
            hosts_text = f.read()
    except OSError:
        hosts_text = ""
    needs_update = (first not in hosts_text) or (last not in hosts_text)
    return {
        "ok": True,
        "needs_update": needs_update,
        "first": first,
        "last": last,
        "temp": tmp,
        "hosts_file": hosts,
        "hosts_url": HOSTS_UPDATE_URL,
        "repo_count": len(content),
    }


def apply_hosts_update(zapret_dir: str) -> dict:
    """One-click apply (extra vs service.bat which only checks + opens editor).

    Downloads repo hosts block and appends any missing lines to hosts, after
    making a backup. Requires admin.
    """
    res = update_hosts_check(zapret_dir)
    tmp = res.get("temp")
    hosts = hosts_file_path()
    if not tmp or not os.path.exists(tmp):
        return {"ok": False, "error": res.get("error") or "no downloaded hosts"}
    try:
        with open(tmp, encoding="utf-8", errors="replace") as f:
            new_lines = [l.rstrip() for l in f.read().splitlines() if l.strip()]
        try:
            with open(hosts, encoding="utf-8", errors="replace") as f:
                existing = f.read()
        except OSError:
            existing = ""
        # backup
        backup = hosts + ".zapretgui.bak"
        try:
            with open(hosts, "rb") as fsrc, open(backup, "wb") as fdst:
                shutil.copyfileobj(fsrc, fdst)
        except OSError:
            pass
        existing_lines = {l.strip() for l in existing.splitlines() if l.strip()}
        missing = [l for l in new_lines if l.strip() not in existing_lines]
        if not missing:
            return {"ok": True, "applied": 0, "backup": backup, "note": "already up to date"}
        with open(hosts, "a", encoding="utf-8") as f:
            if existing and not existing.endswith("\n"):
                f.write("\n")
            f.write("\n# --- ZapretGUI (Flowseal zapret) ---\n")
            for l in missing:
                f.write(l + "\n")
        return {"ok": True, "applied": len(missing), "backup": backup}
    except OSError as e:
        return {"ok": False, "error": str(e)}


# --------------------------------------------------------------------------- #
# Diagnostics  (mirror service.bat :service_diagnostics)
# --------------------------------------------------------------------------- #
def _sc_query_grep(needle: str) -> bool:
    r = winutil.run(["sc.exe", "query"])
    return needle.lower() in r.output.lower()


def run_diagnostics(zapret_dir: str) -> list[dict]:
    """Return list of {name, status(ok/warn/fail/info), message}."""
    checks: list[dict] = []

    def add(name, status, message=""):
        checks.append({"name": name, "status": status, "message": message})

    add("Zapret path", "info", os.path.abspath(zapret_dir))

    # Base Filtering Engine
    if winutil.service_state("BFE") == "RUNNING":
        add("Base Filtering Engine", "ok", "check passed")
    else:
        add("Base Filtering Engine", "fail", "not running; required for zapret")

    # Proxy
    proxy_enable = winutil.reg_get("HKEY_CURRENT_USER", r"Software\Microsoft\Windows\CurrentVersion\Internet Settings", "ProxyEnable")
    if proxy_enable in (1, "1", 0x1, "0x1"):
        proxy_server = winutil.reg_get("HKEY_CURRENT_USER", r"Software\Microsoft\Windows\CurrentVersion\Internet Settings", "ProxyServer")
        add("System proxy", "warn", f"enabled: {proxy_server}; ensure valid or disable")
    else:
        add("System proxy", "ok", "check passed")

    # TCP timestamps
    if tcp_timestamps_enabled():
        add("TCP timestamps", "ok", "check passed")
    else:
        add("TCP timestamps", "warn", "disabled; enabling...")
        if tcp_enable():
            add("TCP timestamps (enabled)", "ok", "successfully enabled")
        else:
            add("TCP timestamps (enabled)", "fail", "failed to enable")

    # Adguard
    if winutil.process_running("AdguardSvc.exe"):
        add("Adguard", "fail", "AdguardSvc.exe found; may break Discord")
    else:
        add("Adguard", "ok", "check passed")

    # Killer
    if _sc_query_grep("Killer"):
        add("Killer", "fail", "Killer services found; conflicts with zapret")
    else:
        add("Killer", "ok", "check passed")

    # Intel Connectivity Network Service
    r = winutil.run(["sc.exe", "query"]).output.lower()
    if "intel" in r and "connectivity" in r and "network" in r:
        add("Intel Connectivity Network Service", "fail", "found; conflicts with zapret")
    else:
        add("Intel Connectivity Network Service", "ok", "check passed")

    # Check Point
    if _sc_query_grep("TracSrvWrapper") or _sc_query_grep("EPWD"):
        add("Check Point", "fail", "Check Point services found; conflicts with zapret")
    else:
        add("Check Point", "ok", "check passed")

    # SmartByte
    if _sc_query_grep("SmartByte"):
        add("SmartByte", "fail", "SmartByte services found; uninstall or disable")
    else:
        add("SmartByte", "ok", "check passed")

    # Cyrillic path
    if re.search(r"[а-яА-ЯёЁ]", os.path.abspath(zapret_dir)):
        add("Cyrillic path", "warn", "path contains Cyrillic; move zapret (e.g. C:\\zapret)")
    else:
        add("Cyrillic path", "ok", "check passed")

    # OneDrive
    onedrive = os.environ.get("OneDrive", "")
    if onedrive and os.path.abspath(zapret_dir).lower().startswith(onedrive.lower()):
        add("OneDrive", "fail", "zapret in OneDrive folder; move it")
    else:
        add("OneDrive", "ok", "check passed")

    # WinDivert64.sys
    bin_dir = os.path.join(zapret_dir, "bin")
    has_sys = os.path.isdir(bin_dir) and any(n.lower().endswith(".sys") for n in os.listdir(bin_dir))
    if has_sys:
        add("WinDivert64.sys", "ok", "present")
    else:
        add("WinDivert64.sys", "fail", "WinDivert64.sys NOT found")

    # VPN
    vpn = []
    for line in winutil.run(["sc.exe", "query"]).output.splitlines():
        if "vpn" in line.lower() or "HappService" in line:
            vpn.append(line.strip())
    if any("vpn" in v.lower() or "happservice" in v.lower() for v in vpn):
        add("VPN", "warn", "VPN services found; ensure all VPNs disabled")
    else:
        add("VPN", "ok", "check passed")

    # Secure DNS (DohFlags>0 anywhere under Dnscache\InterfaceSpecificParameters)
    doh_found = False
    base = r"SYSTEM\CurrentControlSet\Services\Dnscache\InterfaceSpecificParameters"
    stack = [base]
    seen = 0
    while stack and seen < 500:
        key = stack.pop()
        seen += 1
        for name, data in winutil.reg_query_all("HKEY_LOCAL_MACHINE", key):
            if name.lower() == "dohflags":
                try:
                    if int(data) > 0:
                        doh_found = True
                except (TypeError, ValueError):
                    pass
        for sub in winutil.reg_query_subkeys("HKEY_LOCAL_MACHINE", key):
            stack.append(key + "\\" + sub)
    if doh_found:
        add("Secure DNS", "ok", "check passed")
    else:
        add("Secure DNS", "warn", "configure secure DNS (non-default provider); Windows 11 encrypted DNS")

    # hosts file youtube
    hosts = hosts_file_path()
    try:
        with open(hosts, encoding="utf-8", errors="replace") as f:
            htxt = f.read().lower()
    except OSError:
        htxt = ""
    if "youtube.com" in htxt or "youtu.be" in htxt:
        add("hosts (youtube)", "warn", "hosts contains youtube.com/youtu.be; may break YouTube")
    else:
        add("hosts (youtube)", "ok", "check passed")

    # WinDivert conflict
    winws_running = any(winutil.process_running(exe) for exe in WINWS_EXES)
    windivert_running = winutil.service_state("WinDivert") in ("RUNNING", "STOP_PENDING")
    if (not winws_running) and windivert_running:
        add("WinDivert conflict", "warn", "winws not running but WinDivert active")
    else:
        add("WinDivert conflict", "ok", "check passed")

    # Conflicting bypass services
    found_conflicts = [s for s in CONFLICTING_BYPASS_SERVICES if winutil.service_exists(s)]
    if found_conflicts:
        add("Conflicting bypasses", "fail", "found: " + ", ".join(found_conflicts))
    else:
        add("Conflicting bypasses", "ok", "check passed")

    return checks


def fix_conflicts() -> list[str]:
    """Remove conflicting services + WinDivert (service.bat diagnostic fix)."""
    done = []
    for s in CONFLICTING_BYPASS_SERVICES:
        if winutil.service_exists(s):
            winutil.run(["net", "stop", s])
            winutil.sc(["delete", s])
            done.append(f"removed {s}")
    for s in WINDIVERT_SERVICES:
        winutil.run(["net", "stop", s])
        winutil.sc(["delete", s])
    return done


def clear_discord_cache() -> list[str]:
    """Mirror service.bat :clear_discord_cache for all Discord variants."""
    done = []
    appdata = os.environ.get("APPDATA", "")
    variants = [
        ("Discord.exe", "Discord", "discord"),
        ("DiscordPTB.exe", "Discord PTB", "discordptb"),
        ("DiscordCanary.exe", "Discord Canary", "discordcanary"),
        ("DiscordDevelopment.exe", "Discord Development", "discorddevelopment"),
    ]
    for proc, label, folder in variants:
        base = os.path.join(appdata, folder)
        if not os.path.isdir(base):
            continue
        if winutil.process_running(proc):
            winutil.kill_process(proc)
            done.append(f"closed {label}")
        for sub in ("Cache", "Code Cache", "GPUCache"):
            p = os.path.join(base, sub)
            if os.path.isdir(p):
                try:
                    shutil.rmtree(p, ignore_errors=True)
                    done.append(f"cleared {label} {sub}")
                except OSError:
                    pass
    if not done:
        done.append("no Discord installations found / nothing to clear")
    return done


# --------------------------------------------------------------------------- #
# lists / user lists
# --------------------------------------------------------------------------- #
def load_user_lists(zapret_dir: str) -> None:
    """Mirror service.bat :load_user_lists."""
    lp = lists_dir(zapret_dir)
    os.makedirs(lp, exist_ok=True)
    f = os.path.join(lp, "ipset-exclude-user.txt")
    if not os.path.exists(f):
        with open(f, "w", encoding="utf-8") as fh:
            fh.write(DUMMY_IPSET + "\n")
    f = os.path.join(lp, "list-general-user.txt")
    if not os.path.exists(f):
        with open(f, "w", encoding="utf-8") as fh:
            fh.write("# Never leave this file empty\ndomain.example.abc\n")
    f = os.path.join(lp, "list-exclude-user.txt")
    if not os.path.exists(f):
        with open(f, "w", encoding="utf-8") as fh:
            fh.write("domain.example.abc\n")


def backup_lists(zapret_dir: str, dest_root: str) -> dict:
    """Extra: snapshot lists + utils flags."""
    src = lists_dir(zapret_dir)
    try:
        os.makedirs(dest_root, exist_ok=True)
        dst = os.path.join(dest_root, "lists")
        if os.path.exists(dst):
            shutil.rmtree(dst)
        shutil.copytree(src, dst)
        # also copy game filter / youtube ws / update flags
        for name in ("game_filter.enabled", "youtube_ws.enabled", "check_updates.enabled"):
            src_flag = os.path.join(zapret_dir, "utils", name)
            if os.path.exists(src_flag):
                shutil.copy2(src_flag, os.path.join(dest_root, name))
        return {"ok": True, "dest": dst}
    except OSError as e:
        return {"ok": False, "error": str(e)}
