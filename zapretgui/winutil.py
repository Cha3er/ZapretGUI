"""Windows helpers: elevation, hidden process execution, services, registry."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass

CREATE_NO_WINDOW = 0x08000000
CREATE_NEW_PROCESS_GROUP = 0x00000200

IS_WINDOWS = os.name == "nt"


def is_windows() -> bool:
    return IS_WINDOWS


# --------------------------------------------------------------------------- #
# Administrator rights / self elevation
# --------------------------------------------------------------------------- #
def is_admin() -> bool:
    if not IS_WINDOWS:
        return os.geteuid() == 0 if hasattr(os, "geteuid") else False
    try:
        import ctypes

        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def _pythonw() -> str:
    exe = sys.executable or "python.exe"
    if exe.lower().endswith("python.exe"):
        cand = os.path.join(os.path.dirname(exe), "pythonw.exe")
        if os.path.exists(cand):
            return cand
    return exe


def self_elevate(argv0: str | None = None) -> bool:
    """Relaunch this script elevated via UAC. Returns True if relaunched."""
    if is_admin() or not IS_WINDOWS:
        return False
    try:
        import ctypes

        script = os.path.abspath(argv0 or sys.argv[0])
        params = " ".join([f'"{script}"'] + [f'"{a}"' for a in sys.argv[1:]])
        rc = ctypes.windll.shell32.ShellExecuteW(
            None, "runas", _pythonw(), params, None, 1
        )
        return int(rc) > 32
    except Exception:
        return False


# --------------------------------------------------------------------------- #
# Process execution (no console windows)
# --------------------------------------------------------------------------- #
@dataclass
class CmdResult:
    returncode: int
    stdout: str
    stderr: str

    @property
    def output(self) -> str:
        return (self.stdout or "") + (self.stderr or "")


def run(
    cmd: list[str] | str,
    *,
    cwd: str | None = None,
    env: dict | None = None,
    input: str | None = None,
    timeout: float | None = None,
    capture: bool = True,
    creationflags_extra: int = 0,
) -> CmdResult:
    """Run a command without flashing a console window. Never raises."""
    flags = creationflags_extra
    if IS_WINDOWS:
        flags |= CREATE_NO_WINDOW
    try:
        proc = subprocess.run(
            cmd,
            cwd=cwd,
            env=env,
            input=input,
            timeout=timeout,
            capture_output=capture,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=flags,
            shell=False,
        )
        return CmdResult(proc.returncode, proc.stdout or "", proc.stderr or "")
    except subprocess.TimeoutExpired as e:
        out = e.stdout or ""
        err = e.stderr or ""
        if isinstance(out, bytes):
            out = out.decode("utf-8", "replace")
        if isinstance(err, bytes):
            err = err.decode("utf-8", "replace")
        return CmdResult(-9, out, err + "\n[timeout]")
    except FileNotFoundError as e:
        return CmdResult(-1, "", f"[not found] {e}")
    except Exception as e:  # pragma: no cover - defensive
        return CmdResult(-1, "", f"[error] {e}")


def popen_detached(cmd: list[str] | str, *, cwd: str | None = None, env: dict | None = None):
    """Start a background process with no window. Returns Popen or None."""
    flags = CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP if IS_WINDOWS else 0
    try:
        return subprocess.Popen(
            cmd,
            cwd=cwd,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=flags,
            shell=False,
        )
    except Exception:
        return None


def which(name: str) -> str | None:
    return shutil.which(name)


def find_curl() -> str | None:
    sys_curl = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "curl.exe")
    if os.path.exists(sys_curl):
        return sys_curl
    return shutil.which("curl.exe") or shutil.which("curl")


def find_powershell() -> str:
    # Prefer Windows PowerShell like service.bat; fall back to pwsh.
    sys_ps = os.path.join(
        os.environ.get("SystemRoot", r"C:\Windows"),
        "System32", "WindowsPowerShell", "v1.0", "powershell.exe",
    )
    if os.path.exists(sys_ps):
        return sys_ps
    return shutil.which("pwsh") or shutil.which("powershell") or "powershell.exe"


def find_pwsh() -> str:
    p = shutil.which("pwsh")
    if p:
        return p
    return find_powershell()


def temp_dir() -> str:
    base = os.environ.get("TEMP") or os.environ.get("TMP") or tempfile.gettempdir()
    os.makedirs(base, exist_ok=True)
    return base


# --------------------------------------------------------------------------- #
# Windows services
# --------------------------------------------------------------------------- #
def sc(args: list[str], timeout: float = 30.0) -> CmdResult:
    return run(["sc.exe"] + args, timeout=timeout)


def service_exists(name: str) -> bool:
    if not IS_WINDOWS:
        return False
    r = sc(["query", name])
    return r.returncode == 0 and "FAILED" not in r.output.upper()


def service_state(name: str) -> str | None:
    """Return STATE name (RUNNING/STOPPED/...) or None if not installed."""
    if not IS_WINDOWS:
        return None
    r = sc(["query", name])
    out = r.output
    if r.returncode != 0 or "FAILED 1060" in out or "1060" in out:
        return None
    # sc.exe is localized, but the state token itself is always English.
    m = re.search(
        r"\b(RUNNING|STOPPED|START_PENDING|STOP_PENDING|PAUSED|"
        r"CONTINUE_PENDING|PAUSE_PENDING)\b",
        out,
        re.IGNORECASE,
    )
    if m:
        return m.group(1).upper()
    m = re.search(r"STATE\s*:\s*\d+\s+([A-Z_]+)", out, re.IGNORECASE)
    return m.group(1).upper() if m else "UNKNOWN"


def service_start_type(name: str) -> str | None:
    if not IS_WINDOWS:
        return None
    r = sc(["qc", name])
    out = r.output
    # sc.exe is localized, but START_TYPE tokens are always English.
    m = re.search(
        r"\b(AUTO_START|DEMAND_START|DISABLED|SYSTEM_START|BOOT_START)\b",
        out,
        re.IGNORECASE,
    )
    if m:
        return m.group(1).upper()
    m = re.search(r"START_TYPE\s*:\s*\d+\s+([A-Z_]+)", out, re.IGNORECASE)
    if m:
        return m.group(1).upper()
    # sc qc may require admin; the registry value is readable without it.
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            rf"SYSTEM\CurrentControlSet\Services\{name}",
        ) as key:
            value, _ = winreg.QueryValueEx(key, "Start")
        return {
            0: "BOOT_START",
            1: "SYSTEM_START",
            2: "AUTO_START",
            3: "DEMAND_START",
            4: "DISABLED",
        }.get(int(value))
    except Exception:
        return None


def service_binpath(name: str) -> str | None:
    if not IS_WINDOWS:
        return None
    r = sc(["qc", name])
    m = re.search(r"BINARY_PATH_NAME\s*:\s*(.+)", r.output)
    return m.group(1).strip() if m else None


def process_running(image: str) -> bool:
    if not IS_WINDOWS:
        return False
    r = run(["tasklist.exe", "/FI", f"IMAGENAME eq {image}", "/NH"])
    return image.lower() in r.stdout.lower()


def kill_process(image: str) -> None:
    if not IS_WINDOWS:
        return
    run(["taskkill.exe", "/IM", image, "/F", "/T"])


def taskkill_pid(pid: int) -> None:
    if not IS_WINDOWS:
        return
    run(["taskkill.exe", "/PID", str(pid), "/F", "/T"])


def list_processes(image: str) -> list[dict]:
    """Return [{pid, name, cmdline, exe}] for processes named `image`."""
    if not IS_WINDOWS:
        return []
    ps = find_powershell()
    script = (
        "$ErrorActionPreference='SilentlyContinue';"
        f"Get-CimInstance Win32_Process -Filter \"Name='{image}'\" | "
        "ForEach-Object { [pscustomobject]@{ pid=$_.ProcessId; name=$_.Name; "
        "cmdline=$_.CommandLine; exe=$_.ExecutablePath } } | ConvertTo-Json -Compress"
    )
    r = run([ps, "-NoProfile", "-NonInteractive", "-Command", script], timeout=30)
    txt = r.stdout.strip()
    if not txt:
        return []
    import json

    try:
        data = json.loads(txt)
    except Exception:
        return []
    if isinstance(data, dict):
        data = [data]
    out = []
    for d in data:
        out.append(
            {
                "pid": d.get("pid"),
                "name": d.get("name"),
                "cmdline": d.get("cmdline") or "",
                "exe": d.get("exe") or "",
            }
        )
    return out


# --------------------------------------------------------------------------- #
# Registry
# --------------------------------------------------------------------------- #
def reg_get(root: str, subkey: str, value: str):
    if not IS_WINDOWS:
        return None
    try:
        import winreg

        hive = getattr(winreg, root)
        with winreg.OpenKey(hive, subkey, 0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as k:
            data, _typ = winreg.QueryValueEx(k, value)
            return data
    except Exception:
        return None


def reg_set_sz(root: str, subkey: str, value: str, data: str) -> bool:
    if not IS_WINDOWS:
        return False
    try:
        import winreg

        hive = getattr(winreg, root)
        with winreg.CreateKey(hive, subkey) as k:
            winreg.SetValueEx(k, value, 0, winreg.REG_SZ, data)
        return True
    except Exception:
        return False


def reg_query_all(root: str, subkey: str) -> list[tuple[str, object]]:
    if not IS_WINDOWS:
        return []
    try:
        import winreg

        hive = getattr(winreg, root)
        out = []
        with winreg.OpenKey(hive, subkey, 0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as k:
            i = 0
            while True:
                try:
                    name, data, _t = winreg.EnumValue(k, i)
                    out.append((name, data))
                    i += 1
                except OSError:
                    break
        return out
    except Exception:
        return []


def reg_query_subkeys(root: str, subkey: str) -> list[str]:
    if not IS_WINDOWS:
        return []
    try:
        import winreg

        hive = getattr(winreg, root)
        out = []
        with winreg.OpenKey(hive, subkey, 0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as k:
            i = 0
            while True:
                try:
                    out.append(winreg.EnumKey(k, i))
                    i += 1
                except OSError:
                    break
        return out
    except Exception:
        return []
