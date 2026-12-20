"""Download and self-update helpers for ZapretGUI.

Two independent update flows live here:

* ``install_bundled_zapret`` downloads the official Flowseal Zapret release
  zip from GitHub and keeps it inside the application folder (``<app>/zapret``).
* ``check_app_update`` + ``prepare_app_update`` implement GitHub Releases based
  self-updating of ZapretGUI itself: check the latest release, download the
  release asset, then launch a tiny batch helper which waits for this process
  to exit, replaces application files (never touching ``zapret\\``) and
  restarts ZapretGUI.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
from typing import Callable

from .version import APP_REPO, APP_VERSION, ZAPRET_REPO, repo_override

GITHUB_API = "https://api.github.com"
USER_AGENT = "ZapretGUI"
ProgressFn = Callable[[int, int], None] | None
StatusFn = Callable[[str], None] | None

# Files from an existing bundled Zapret which must survive a re-download.
_PRESERVE_ZAPRET_FILES = (
    "lists/ipset-all.txt",
    "utils/check_updates.enabled",
    "utils/game_filter.enabled",
    "utils/youtube_ws.enabled",
    "bin/ACTIVE_DISCORD_UDP.bin",
    "bin/ACTIVE_GAME_UDP.bin",
)
_PRESERVE_ZAPRET_DIRS = ("utils/test results",)


# --------------------------------------------------------------------------- #
# Paths / version helpers
# --------------------------------------------------------------------------- #
def app_dir() -> str:
    """Folder of the running application (exe folder when frozen)."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    # <root>/zapretgui/updater.py -> <root>
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def bundled_zapret_dir() -> str:
    return os.path.join(app_dir(), "zapret")


def version_tuple(v: str | None) -> tuple:
    parts = []
    for p in str(v or "").strip().lstrip("vV").split("."):
        num = "".join(ch for ch in p if ch.isdigit())
        parts.append(int(num) if num else 0)
    return tuple(parts)


def _is_newer(remote: str | None, local: str | None) -> bool:
    return version_tuple(remote) > version_tuple(local)


def normalize_repo(repo: str | None) -> str | None:
    if not repo:
        return None
    repo = repo.strip().strip("/")
    m = re.search(r"github\.com[/:]([^/]+/[^/.]+?)(?:\.git)?$", repo)
    if m:
        repo = m.group(1)
    if repo.count("/") != 1:
        return None
    owner, name = repo.split("/", 1)
    if not owner or not name or owner.upper() == "OWNER":
        return None
    return f"{owner}/{name}"


def detect_repo() -> str | None:
    """Repo configured explicitly, via env, or from the local git remote."""
    env = normalize_repo(repo_override())
    if env:
        return env
    env = normalize_repo(os.environ.get("ZAPRETGUI_REPO"))
    if env:
        return env
    configured = normalize_repo(APP_REPO)
    if configured:
        return configured
    # Running from a git clone: read .git/config without requiring git.exe
    try:
        cfg = os.path.join(app_dir(), ".git", "config")
        if os.path.isfile(cfg):
            with open(cfg, encoding="utf-8", errors="replace") as fh:
                text = fh.read()
            m = re.search(
                r'\[remote\s+"origin"\][^\[]*?url\s*=\s*(\S+)',
                text,
                re.IGNORECASE | re.DOTALL,
            )
            if m:
                return normalize_repo(m.group(1))
    except OSError:
        pass
    return None


# --------------------------------------------------------------------------- #
# HTTP helpers
# --------------------------------------------------------------------------- #
def _request(url: str) -> urllib.request.Request:
    if not url.lower().startswith("https://"):
        raise ValueError("only HTTPS downloads are allowed")
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "application/vnd.github+json",
        "Cache-Control": "no-cache",
    }
    return urllib.request.Request(url, headers=headers)


def _fetch_json(url: str, timeout: float = 10) -> dict:
    with urllib.request.urlopen(_request(url), timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", "replace"))


def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def download_file(
    url: str,
    dest: str,
    progress: ProgressFn = None,
    timeout: float = 30,
    expected_size: int | None = None,
) -> int:
    """Download HTTPS url to dest. Returns bytes written."""
    req = _request(url)
    try:
        resp = urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.HTTPError as exc:  # type: ignore[attr-defined]
        raise RuntimeError(f"HTTP {exc.code}: {url}") from exc
    with resp, open(dest, "wb") as out:
        total = int(resp.headers.get("Content-Length") or expected_size or 0)
        done = 0
        if progress:
            progress(0, total)
        while True:
            chunk = resp.read(65536)
            if not chunk:
                break
            out.write(chunk)
            done += len(chunk)
            if progress:
                progress(done, total)
    return done


def _verify_digest(path: str, digest: str | None) -> None:
    if not digest:
        return
    algo, _, expected = digest.partition(":")
    if algo.lower() != "sha256" or not expected:
        return
    actual = _sha256_file(path)
    if actual.lower() != expected.strip().lower():
        raise RuntimeError("downloaded file failed SHA-256 verification")


# --------------------------------------------------------------------------- #
# Zip helpers
# --------------------------------------------------------------------------- #
def _safe_extract_zip(zip_path: str, dest_dir: str) -> None:
    root = os.path.realpath(dest_dir)
    os.makedirs(root, exist_ok=True)
    with zipfile.ZipFile(zip_path) as zf:
        for info in zf.infolist():
            name = info.filename.replace("\\", "/").lstrip("/")
            if not name:
                continue
            parts = [p for p in name.split("/") if p not in ("", ".")]
            if any(p == ".." for p in parts):
                raise RuntimeError(f"unsafe path in archive: {info.filename}")
            mode = (info.external_attr >> 16) & 0o170000
            if mode == 0o120000:
                raise RuntimeError(f"symlink in archive: {info.filename}")
            target = os.path.realpath(os.path.join(root, *parts))
            if target != root and not target.startswith(root + os.sep):
                raise RuntimeError(f"unsafe path in archive: {info.filename}")
            if info.is_dir():
                os.makedirs(target, exist_ok=True)
                continue
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with zf.open(info) as src, open(target, "wb") as dst:
                shutil.copyfileobj(src, dst)


def _find_root(staging: str, predicate: Callable[[str], bool]) -> str | None:
    """Return the directory inside staging that matches predicate."""
    if predicate(staging):
        return staging
    candidates: list[str] = []
    try:
        for name in sorted(os.listdir(staging)):
            full = os.path.join(staging, name)
            if os.path.isdir(full):
                candidates.append(full)
    except OSError:
        return None
    for cand in candidates:
        if predicate(cand):
            return cand
    for cand in candidates:
        try:
            for name in sorted(os.listdir(cand)):
                full = os.path.join(cand, name)
                if os.path.isdir(full) and predicate(full):
                    return full
        except OSError:
            continue
    return None


# --------------------------------------------------------------------------- #
# Bundled Zapret download
# --------------------------------------------------------------------------- #
def _pick_zapret_asset(assets: list[dict]) -> dict | None:
    zips = [a for a in assets if str(a.get("name", "")).lower().endswith(".zip")]
    for a in zips:
        if "zapret" in str(a.get("name", "")).lower():
            return a
    return zips[0] if zips else None


def _is_valid_zapret(path: str) -> bool:
    try:
        from .zapret import is_zapret_dir

        return is_zapret_dir(path)
    except Exception:
        return (
            os.path.isfile(os.path.join(path, "service.bat"))
            and os.path.isdir(os.path.join(path, "bin"))
        )


def _zapret_in_use(dest: str) -> bool:
    try:
        from . import winutil

        if not winutil.is_windows():
            return False
        binpath = winutil.service_binpath("zapret") or ""
        return os.path.normcase(os.path.abspath(dest)) in os.path.normcase(binpath)
    except Exception:
        return False


def install_bundled_zapret(
    dest: str | None = None,
    progress: ProgressFn = None,
    status: StatusFn = None,
    timeout: float = 30,
) -> dict:
    """Download latest official Zapret release zip and install into dest.

    Existing user data (IPSet list, flags, test results, active fakes) is
    preserved.  If the ``zapret`` service runs from dest it is stopped for the
    file swap and restarted afterwards.
    """
    dest = os.path.abspath(dest or bundled_zapret_dir())
    parent = os.path.dirname(dest)
    os.makedirs(parent, exist_ok=True)

    if status:
        status("Получение информации о последнем релизе Zapret…")
    api_url = f"{GITHUB_API}/repos/{ZAPRET_REPO}/releases/latest"
    release = _fetch_json(api_url, timeout=15)
    tag = str(release.get("tag_name") or release.get("name") or "").strip()
    asset = _pick_zapret_asset(release.get("assets") or [])
    if not tag or not asset:
        return {"ok": False, "error": "в последнем релизе Zapret не найден zip-архив"}

    stamp = f"{os.getpid()}_{int(time.time() * 1000)}"
    staging = os.path.join(parent, f".zapret_download_{stamp}")
    backup = os.path.join(parent, f".zapret_old_{stamp}")
    zip_path = os.path.join(staging, "zapret.zip")
    os.makedirs(staging, exist_ok=True)

    service_used = _zapret_in_use(dest)
    service_stopped = False
    try:
        if status:
            status(f"Скачивание Zapret {tag} ({asset.get('name', '')})…")
        size = int(asset.get("size") or 0)
        download_file(
            str(asset.get("browser_download_url") or ""),
            zip_path,
            progress=progress,
            timeout=timeout,
            expected_size=size,
        )
        _verify_digest(zip_path, asset.get("digest"))

        if status:
            status("Распаковка Zapret…")
        extract_dir = os.path.join(staging, "extracted")
        _safe_extract_zip(zip_path, extract_dir)
        root = _find_root(extract_dir, _is_valid_zapret)
        if not root:
            return {"ok": False, "error": "в архиве Zapret не найдены service.bat и bin\\"}
        new_root = os.path.join(staging, "ready")
        if os.path.abspath(root) == os.path.abspath(extract_dir):
            os.replace(extract_dir, new_root)
        else:
            os.replace(root, new_root)

        old_exists = os.path.isdir(dest)
        if old_exists:
            if status:
                status("Сохранение настроек и замена файлов Zapret…")
            # Carry over user settings / lists / results / active fakes.
            for rel in _PRESERVE_ZAPRET_FILES:
                src = os.path.join(dest, *rel.split("/"))
                if os.path.isfile(src):
                    dst = os.path.join(new_root, *rel.split("/"))
                    os.makedirs(os.path.dirname(dst), exist_ok=True)
                    shutil.copy2(src, dst)
            for rel in _PRESERVE_ZAPRET_DIRS:
                src = os.path.join(dest, *rel.split("/"))
                if os.path.isdir(src):
                    dst = os.path.join(new_root, *rel.split("/"))
                    if os.path.isdir(dst):
                        shutil.rmtree(dst, ignore_errors=True)
                        shutil.copytree(src, dst)
                    else:
                        shutil.copytree(src, dst)

            # Stop zapret if winws2.exe runs from this exact folder.
            if service_used:
                try:
                    from . import winutil

                    if winutil.service_state("zapret") in ("RUNNING", "START_PENDING", "STOP_PENDING"):
                        if status:
                            status("Остановка службы zapret для обновления файлов…")
                        winutil.run(["net", "stop", "zapret"])
                        service_stopped = True
                    winutil.kill_process("winws2.exe")
                    winutil.kill_process("winws.exe")
                    time.sleep(0.5)
                except Exception:
                    pass
            os.replace(dest, backup)
        else:
            if status:
                status("Установка Zapret в папку программы…")
        try:
            os.replace(new_root, dest)
        except OSError as exc:
            if old_exists and os.path.isdir(backup) and not os.path.isdir(dest):
                try:
                    os.replace(backup, dest)
                except OSError:
                    pass
            return {
                "ok": False,
                "error": (
                    "не удалось заменить папку Zapret (возможно, файлы заняты "
                    f"winws2/службой): {exc}"
                ),
            }

        # New installs enable the startup check for Zapret updates.
        flag = os.path.join(dest, "utils", "check_updates.enabled")
        if not os.path.isfile(flag):
            try:
                os.makedirs(os.path.dirname(flag), exist_ok=True)
                with open(flag, "w", encoding="utf-8") as fh:
                    fh.write("ENABLED\n")
            except OSError:
                pass

        if old_exists:
            shutil.rmtree(backup, ignore_errors=True)

        restarted = False
        if service_stopped:
            try:
                from . import winutil

                r = winutil.sc(["start", "zapret"])
                restarted = r.returncode == 0 or winutil.service_state("zapret") == "RUNNING"
            except Exception:
                restarted = False
        if status:
            status(f"Zapret {tag} установлен в {dest}")
        return {
            "ok": True,
            "version": tag,
            "path": dest,
            "asset": asset.get("name"),
            "service_stopped": service_stopped,
            "service_restarted": restarted,
        }
    except Exception as exc:
        return {"ok": False, "error": str(exc)}
    finally:
        shutil.rmtree(staging, ignore_errors=True)
        if os.path.isdir(backup):
            shutil.rmtree(backup, ignore_errors=True)


# --------------------------------------------------------------------------- #
# Application self-update (GitHub Releases)
# --------------------------------------------------------------------------- #
def _pick_app_asset(assets: list[dict], *, frozen: bool = False) -> dict | None:
    exes = [a for a in assets if str(a.get("name", "")).lower().endswith(".exe")]
    if frozen:
        # A frozen onefile exe can only be replaced by another exe; a source
        # zip would be unpacked next to it while the old exe keeps running.
        return exes[0] if exes else None
    zips = [a for a in assets if str(a.get("name", "")).lower().endswith(".zip")]
    if zips:
        # Prefer an explicitly built application archive.
        for a in zips:
            if "zapretgui" in str(a.get("name", "")).lower():
                return a
        return zips[0]
    return exes[0] if exes else None


def check_app_update(repo: str | None = None, timeout: float = 10) -> dict:
    """Ask GitHub Releases for the latest ZapretGUI version."""
    local = APP_VERSION
    repo = normalize_repo(repo) or detect_repo()
    base = {
        "ok": False,
        "local": local,
        "remote": None,
        "update_available": False,
        "repo": repo,
        "release_url": None,
        "notes": "",
        "published_at": None,
        "asset": None,
        "error": None,
    }
    if not repo:
        base["error"] = "не указан GitHub-репозиторий приложения (zapretgui/version.py: APP_REPO)"
        return base
    try:
        data = _fetch_json(f"{GITHUB_API}/repos/{repo}/releases/latest", timeout=timeout)
    except Exception as exc:
        base["error"] = f"не удалось проверить обновления приложения: {exc}"
        return base
    tag = str(data.get("tag_name") or data.get("name") or "").strip()
    if not tag:
        base["error"] = "в ответе GitHub нет tag_name"
        return base
    remote = tag.lstrip("vV")
    frozen = bool(getattr(sys, "frozen", False))
    asset = _pick_app_asset(data.get("assets") or [], frozen=frozen)
    if asset is None and not frozen and data.get("zipball_url"):
        asset = {
            "name": f"{repo.replace('/', '-')}-{tag}.zip",
            "browser_download_url": data["zipball_url"],
            "size": 0,
            "digest": None,
            "_zipball": True,
        }
    out = dict(base)
    out.update(
        {
            "ok": True,
            "remote": remote,
            "tag": tag,
            "update_available": _is_newer(remote, local),
            "release_url": data.get("html_url"),
            "notes": data.get("body") or "",
            "published_at": data.get("published_at"),
            "asset": asset,
        }
    )
    return out


def _is_valid_app_root(path: str) -> bool:
    if os.path.isfile(os.path.join(path, "ZapretGUI.pyw")):
        return True
    if os.path.isfile(os.path.join(path, "zapretgui", "gui.py")):
        return True
    if os.path.isfile(os.path.join(path, "ZapretGUI.exe")):
        return True
    return False


def _escape_bat_path(path: str) -> str:
    return path.replace("%", "%%")


def _write_update_helper(
    helper_path: str,
    *,
    pid: int,
    source: str,
    target: str,
    restart_cmd: str,
    log_path: str,
    mode: str,
) -> None:
    """Create a batch script that applies the update after our process exits."""
    if mode == "zip":
        apply_block = (
            f'robocopy "{_escape_bat_path(source)}" "{_escape_bat_path(target)}" '
            '/E /IS /XD zapret .git __pycache__ build dist '
            '/R:3 /W:1 >>"%LOG%" 2>&1\r\n'
            "set \"RC=%ERRORLEVEL%\"\r\n"
            ">>\"%LOG%\" echo robocopy exit %RC%\r\n"
            "if %RC% GEQ 8 goto fail\r\n"
            f'rmdir /s /q "{_escape_bat_path(source)}" >nul 2>&1\r\n'
        )
    else:
        # exe: replace only the running executable
        apply_block = (
            f'move /Y "{_escape_bat_path(source)}" "{_escape_bat_path(target)}" '
            '>>"%LOG%" 2>&1\r\n'
            "if errorlevel 1 goto fail\r\n"
        )
    script = (
        "@echo off\r\n"
        "setlocal EnableExtensions\r\n"
        f'set "PID={pid}"\r\n'
        f'set "LOG={_escape_bat_path(log_path)}"\r\n'
        '>"%LOG%" echo ZapretGUI update started %DATE% %TIME%\r\n'
        # Wait for the running ZapretGUI process to exit (max 60 seconds).
        # PowerShell is used instead of a tasklist|find pipe: in a detached
        # no-console helper process a pipe could leave find.exe waiting forever.
        "powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass "
        f'-Command "Wait-Process -Id {int(pid)} -Timeout 60 -ErrorAction SilentlyContinue"'
        " >nul 2>&1\r\n"
        + apply_block
        + 'cd /d "'
        + _escape_bat_path(target if mode == "zip" else os.path.dirname(target))
        + '"\r\n'
        + f'start "" {restart_cmd}\r\n'
        + 'echo update launched>>"%LOG%"\r\n'
        + "goto end\r\n"
        + ":fail\r\n"
        + 'echo update FAILED>>"%LOG%"\r\n'
        + ":end\r\n"
        + 'del "%~f0" >nul 2>&1\r\n'
        + "exit /b 0\r\n"
    )
    with open(helper_path, "w", encoding="utf-8", newline="") as fh:
        fh.write(script)


def _restart_command() -> str:
    if getattr(sys, "frozen", False):
        exe = os.path.join(app_dir(), os.path.basename(sys.executable))
        return f'"{_escape_bat_path(exe)}"'
    pyw = sys.executable or "pythonw.exe"
    if pyw.lower().endswith("python.exe"):
        cand = os.path.join(os.path.dirname(pyw), "pythonw.exe")
        if os.path.isfile(cand):
            pyw = cand
    entry = os.path.join(app_dir(), "ZapretGUI.pyw")
    return f'"{_escape_bat_path(pyw)}" "{_escape_bat_path(entry)}"'


def prepare_app_update(
    info: dict,
    progress: ProgressFn = None,
    status: StatusFn = None,
    timeout: float = 30,
    helper_name: str | None = None,
    *,
    target_dir: str | None = None,
    restart_cmd: str | None = None,
    wait_pid: int | None = None,
) -> dict:
    """Download release asset, stage it and launch the update helper.

    The helper waits until the current process exits (up to ~60 s), applies the
    update and restarts the application.  The caller should quit the GUI right
    after this returns ok=True.  The keyword-only arguments are escape hatches
    for tests.
    """
    if not info or not info.get("ok"):
        return {"ok": False, "error": (info or {}).get("error") or "нет данных об обновлении"}
    asset = info.get("asset") or {}
    url = str(asset.get("browser_download_url") or "")
    if not url:
        return {"ok": False, "error": "в релизе нет подходящего файла обновления"}
    name = str(asset.get("name") or "update.zip")
    is_zip_asset = name.lower().endswith(".zip") or bool(asset.get("_zipball"))
    frozen = bool(getattr(sys, "frozen", False))
    if frozen and is_zip_asset:
        return {
            "ok": False,
            "error": "для exe-версии в релизе нужен .exe-файл обновления",
        }
    target_root = os.path.abspath(target_dir or app_dir())
    restart = restart_cmd or _restart_command()
    pid_to_wait = os.getpid() if wait_pid is None else wait_pid

    stamp = f"{os.getpid()}_{int(time.time() * 1000)}"
    temp_root = tempfile.mkdtemp(prefix=f"zapretgui_upd_{stamp}_")
    staging = os.path.join(temp_root, "staging")
    os.makedirs(staging, exist_ok=True)
    helper_path = os.path.join(temp_root, helper_name or "apply_update.cmd")
    log_path = os.path.join(tempfile.gettempdir(), "zapretgui_update.log")
    try:
        if status:
            status(f"Скачивание обновления {name}…")
        dl_path = os.path.join(temp_root, name)
        download_file(
            url,
            dl_path,
            progress=progress,
            timeout=timeout,
            expected_size=int(asset.get("size") or 0) or None,
        )
        _verify_digest(dl_path, asset.get("digest"))

        if is_zip_asset:
            if status:
                status("Распаковка обновления…")
            extract_dir = os.path.join(temp_root, "extracted")
            _safe_extract_zip(dl_path, extract_dir)
            root = _find_root(extract_dir, _is_valid_app_root)
            if not root:
                return {
                    "ok": False,
                    "error": "в архиве обновления не найдены файлы ZapretGUI",
                }
            try:
                os.remove(dl_path)
            except OSError:
                pass
            _write_update_helper(
                helper_path,
                pid=pid_to_wait,
                source=root,
                target=target_root,
                restart_cmd=restart,
                log_path=log_path,
                mode="zip",
            )
            mode = "zip"
        else:
            # Standalone exe fallback (only useful for a frozen build).
            if not frozen:
                return {
                    "ok": False,
                    "error": "релиз содержит только .exe; для запуска из исходников нужен zip-архив",
                }
            target_exe = os.path.join(target_root, os.path.basename(sys.executable))
            _write_update_helper(
                helper_path,
                pid=pid_to_wait,
                source=dl_path,
                target=target_exe,
                restart_cmd=restart,
                log_path=log_path,
                mode="exe",
            )
            mode = "exe"

        if status:
            status("Запуск перезапуска приложения для установки обновления…")
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(
            subprocess, "DETACHED_PROCESS", 0
        )
        subprocess.Popen(
            ["cmd.exe", "/c", helper_path],
            cwd=temp_root,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=flags,
            close_fds=True,
        )
        return {
            "ok": True,
            "mode": mode,
            "helper": helper_path,
            "log": log_path,
            "staging": staging if mode == "zip" else temp_root,
            "target": target_root,
        }
    except Exception as exc:
        return {"ok": False, "error": str(exc)}
