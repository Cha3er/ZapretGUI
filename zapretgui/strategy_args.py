"""Strategy discovery + winws2.exe argument extraction.

Argument extraction reuses service.bat's *own* verbatim parsing block inside a
temporary batch file executed by cmd.exe, so behavior is identical to the
original `Install Service`. (Reverse-engineering cmd's `for` quoting by hand is
fragile; letting cmd itself parse is robust.)

Zapret 2.0.0 replaced the C engine (`winws.exe`) with the Lua-based
`winws2.exe`; the parser below understands both the old
`args_with_value` block and the new `args=--chdir` block.
"""
from __future__ import annotations

import os
import re
import subprocess

from . import winutil

GAME_FILTER_DEFAULTS = {"GameFilter": "12", "GameFilterTCP": "12", "GameFilterUDP": "12"}


def natural_key(name: str) -> str:
    """Same numeric-padding sort service.bat uses for strategy files."""
    return re.sub(r"(\d+)", lambda m: m.group(0).rjust(8, "0"), name)


def list_strategies(zapret_dir: str) -> list[str]:
    """All *.bat in zapret root except service*. Natural-sorted."""
    out = []
    try:
        for name in os.listdir(zapret_dir):
            if not name.lower().endswith(".bat"):
                continue
            if name.lower().startswith("service"):
                continue
            full = os.path.join(zapret_dir, name)
            if os.path.isfile(full):
                out.append(name)
    except OSError:
        return []
    out.sort(key=lambda n: natural_key(n).lower())
    return out


# --------------------------------------------------------------------------- #
# Game filter
# --------------------------------------------------------------------------- #
def game_filter_file(zapret_dir: str) -> str:
    return os.path.join(zapret_dir, "utils", "game_filter.enabled")


def validate_port_range(value: str) -> bool:
    """Match service.bat :validate_game_filter_range semantics."""
    v = (value or "").replace(" ", "")
    if not v:
        return False
    for part in v.split(","):
        if not part:
            return False
        m = re.fullmatch(r"([1-9]\d*)(?:-([1-9]\d*))?", part)
        if not m:
            return False
        start = int(m.group(1))
        end = int(m.group(2)) if m.group(2) else start
        if len(m.group(1)) > 5 or (m.group(2) and len(m.group(2)) > 5):
            return False
        if start > 65535 or end > 65535 or start > end:
            return False
    return True


def read_game_filter(zapret_dir: str) -> dict:
    """Return {'mode','tcp','udp'} matching service.bat :game_switch_status."""
    mode = "disabled"
    tcp_range = "1024-65535"
    udp_range = "1024-65535"
    path = game_filter_file(zapret_dir)
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                raw = f.read()
        except OSError:
            raw = ""
        for line in raw.splitlines():
            if "=" in line:
                key, _, val = line.partition("=")
                key = key.strip().lower()
                val = val.strip()
                if key == "mode":
                    mode = val
                elif key == "all":
                    mode = "all"
                elif key == "udp":
                    if val == "":
                        mode = "udp"
                    elif validate_port_range(val):
                        udp_range = val
                elif key == "tcp":
                    if val == "":
                        mode = "tcp"
                    elif validate_port_range(val):
                        tcp_range = val
        # service.bat treats a bare `all`/`udp`/`tcp` key as mode
        for line in raw.splitlines():
            s = line.strip().lower()
            if s == "all":
                mode = "all"
            elif s == "udp":
                mode = "udp"
            elif s == "tcp":
                mode = "tcp"
    if mode not in ("disabled", "all", "tcp", "udp"):
        mode = "disabled"
    return {"mode": mode, "tcp": tcp_range, "udp": udp_range}


def write_game_filter(zapret_dir: str, mode: str, tcp: str = "1024-65535", udp: str = "1024-65535") -> bool:
    path = game_filter_file(zapret_dir)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if mode == "disabled":
            content = "mode=disabled\ntcp=%s\nudp=%s\n" % (tcp, udp)
        else:
            content = "mode=%s\ntcp=%s\nudp=%s\n" % (mode, tcp, udp)
        with open(path, "w", encoding="utf-8") as f:
            f.write(content)
        return True
    except OSError:
        return False


def game_filter_env(zapret_dir: str) -> dict:
    """Translate game filter state into winws env vars (service.bat logic)."""
    gf = read_game_filter(zapret_dir)
    mode = gf["mode"]
    tcp_range = gf["tcp"]
    udp_range = gf["udp"]
    env = dict(GAME_FILTER_DEFAULTS)
    if mode == "all":
        env["GameFilter"] = tcp_range
        env["GameFilterTCP"] = tcp_range
        env["GameFilterUDP"] = udp_range
    elif mode == "tcp":
        env["GameFilter"] = tcp_range
        env["GameFilterTCP"] = tcp_range
        env["GameFilterUDP"] = "12"
    elif mode == "udp":
        env["GameFilter"] = udp_range
        env["GameFilterTCP"] = "12"
        env["GameFilterUDP"] = udp_range
    else:
        env["GameFilter"] = "12"
        env["GameFilterTCP"] = "12"
        env["GameFilterUDP"] = "12"
    return env


def game_filter_status_text(zapret_dir: str) -> str:
    gf = read_game_filter(zapret_dir)
    mode = gf["mode"]
    if mode == "all":
        return f"включён (TCP+UDP), tcp={gf['tcp']}, udp={gf['udp']}"
    if mode == "tcp":
        return f"включён (TCP), {gf['tcp']}"
    if mode == "udp":
        return f"включён (UDP), {gf['udp']}"
    return "выключен"


# --------------------------------------------------------------------------- #
# YouTube WS (Zapret 2.0.0, service.bat :youtube_ws_status)
# --------------------------------------------------------------------------- #
YOUTUBE_WS_MODES = ("disabled", "ws-fake", "ws-disorder", "ws-disorder2")
YOUTUBE_WS_DEFAULT = "ws-disorder"

_YOUTUBE_WS_ACTIONS = {
    "ws-fake": (
        "--lua-desync=fake:blob=gz:tcp_seq=-10000:tcp_ack=-66000:"
        "ip_id=zero:repeats=5 "
        "--lua-desync=multidisorder:pos=1,midsld:ip_id=zero"
    ),
    "ws-disorder": "--lua-desync=multidisorder:pos=1,midsld-1:ip_id=zero",
    "ws-disorder2": (
        "--lua-desync=multidisorder:pos=1,sld+2,midsld+2,endhost-3:ip_id=zero"
    ),
}
_YOUTUBE_WS_EXTRA = {"ws-fake": "--blob=gz:0x00000000"}
_YOUTUBE_WS_OPTIONS = (
    r"--wf-tcp-empty=1 --ipcache-hostname=1 "
    r'--lua-init=@"..\lua\wssize-compensate.lua" '
    r'--lua-init=@"..\lua\wssize-retry.lua"'
)


def youtube_ws_file(zapret_dir: str) -> str:
    return os.path.join(zapret_dir, "utils", "youtube_ws.enabled")


def read_youtube_ws(zapret_dir: str) -> str:
    """Return the configured YouTube WS mode (service.bat default: ws-disorder)."""
    path = youtube_ws_file(zapret_dir)
    if not os.path.exists(path):
        return YOUTUBE_WS_DEFAULT
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            raw = f.read()
    except OSError:
        return YOUTUBE_WS_DEFAULT
    for line in raw.splitlines():
        m = re.fullmatch(r"\s*mode\s*=\s*([A-Za-z][A-Za-z0-9-]*)\s*", line)
        if m:
            mode = m.group(1).lower()
            return mode if mode in YOUTUBE_WS_MODES else "disabled"
    return "disabled"


def write_youtube_ws(zapret_dir: str, mode: str) -> bool:
    mode = (mode or "").lower()
    if mode not in YOUTUBE_WS_MODES:
        mode = "disabled"
    path = youtube_ws_file(zapret_dir)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(f"mode={mode}\n")
        return True
    except OSError:
        return False


def youtube_ws_env(zapret_dir: str) -> dict:
    """Translate YouTube WS state into service.bat's variables."""
    mode = read_youtube_ws(zapret_dir)
    env = {"YoutubeWSOptions": "", "YoutubeWSProfile": ""}
    if mode == "disabled":
        return env
    actions = _YOUTUBE_WS_ACTIONS.get(mode, "")
    options = _YOUTUBE_WS_OPTIONS
    extra = _YOUTUBE_WS_EXTRA.get(mode)
    if extra:
        options += " " + extra
    profile = (
        "--name=GooglevideoWS --filter-tcp=443 "
        "--hostlist-domains=googlevideo.com --payload=all --in-range=-s1 "
        "--lua-desync=wssize_first_retry --lua-desync=wssize_compensate "
        "--in-range=x --lua-desync=wssize:wsize=1:scale=1 "
        "--payload=tls_client_hello " + actions + " --new"
    )
    env["YoutubeWSOptions"] = options
    env["YoutubeWSProfile"] = profile
    return env


def youtube_ws_status_text(zapret_dir: str) -> str:
    mode = read_youtube_ws(zapret_dir)
    return "выключен" if mode == "disabled" else mode



# --------------------------------------------------------------------------- #
# winws argument extraction via service.bat's own block
# --------------------------------------------------------------------------- #
def _service_version(zapret_dir: str) -> str | None:
    try:
        with open(os.path.join(zapret_dir, "service.bat"), encoding="utf-8", errors="replace") as f:
            for line in f:
                m = re.search(r'LOCAL_VERSION\s*=\s*"?([0-9][0-9.]*)', line)
                if m:
                    return m.group(1)
    except OSError:
        return None
    return None


def _parsing_block(zapret_dir: str) -> list[str]:
    path = os.path.join(zapret_dir, "service.bat")
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            lines = f.read().splitlines()
    except OSError:
        return []
    start = None
    end = None
    for i, l in enumerate(lines):
        s = l.strip().lower()
        if start is None and re.match(r'set\s+"args(_with_value)?\s*=', s):
            start = i
        if "echo final args" in s:
            end = i
    if start is None:
        return []
    if end is None or end < start:
        end = start + 80
    block = lines[start:end + 1]
    cleaned = []
    for l in block:
        sl = l.strip().lower()
        if sl == "call :tcp_enable":
            continue
        if sl.startswith("sc create") or sl.startswith("sc description") or sl.startswith("sc start"):
            continue
        if sl.startswith("net stop") or sl.startswith("sc delete"):
            continue
        if sl.startswith("reg add"):
            continue
        if sl.startswith("pause"):
            continue
        if sl.startswith("goto"):
            continue
        cleaned.append(l)
    return cleaned


def extract_winws_args(zapret_dir: str, strategy_path: str) -> str | None:
    """Return final winws args string (with `\"`-escaped quotes) or None."""
    if not winutil.is_windows():
        return None
    block = _parsing_block(zapret_dir)
    if not block:
        return None
    zapret_dir = os.path.abspath(zapret_dir)
    harness_path = os.path.join(zapret_dir, "__zapretgui_harness.bat")
    gf = game_filter_env(zapret_dir)
    yt = youtube_ws_env(zapret_dir)
    pre = [
        "@echo off",
        "chcp 437 >nul",
        f'cd /d "{zapret_dir}"',
        "setlocal EnableDelayedExpansion",
        f'set "selectedFile={strategy_path}"',
        f'set "GameFilter={gf["GameFilter"]}"',
        f'set "GameFilterTCP={gf["GameFilterTCP"]}"',
        f'set "GameFilterUDP={gf["GameFilterUDP"]}"',
        f'set "YoutubeWSOptions={yt["YoutubeWSOptions"]}"',
        f'set "YoutubeWSProfile={yt["YoutubeWSProfile"]}"',
        'set QUOTE="',
    ]
    # env for cmd (so %BIN%/%LISTS%/%LUA% and others expand inside the read lines)
    env = dict(os.environ)
    env.update(gf)
    env.update(yt)
    env["BIN"] = os.path.join(zapret_dir, "bin") + os.sep
    env["LISTS"] = os.path.join(zapret_dir, "lists") + os.sep
    env["LUA"] = os.path.join(zapret_dir, "lua") + os.sep
    body = "\n".join(pre) + "\n" + "\n".join(block) + "\nendlocal\n"
    try:
        with open(harness_path, "w", encoding="ascii", errors="replace") as f:
            f.write(body)
    except OSError:
        return None
    try:
        proc = subprocess.run(
            ["cmd.exe", "/c", harness_path, strategy_path],
            cwd=zapret_dir,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=winutil.CREATE_NO_WINDOW,
            timeout=60,
        )
    except Exception:
        return None
    finally:
        try:
            os.remove(harness_path)
        except OSError:
            pass
    text = (proc.stdout or "") + "\n" + (proc.stderr or "")
    for line in text.splitlines():
        idx = line.find("Final args:")
        if idx >= 0:
            return line[idx + len("Final args:"):].strip()
    return None


def service_version(zapret_dir: str) -> str | None:
    return _service_version(zapret_dir)
