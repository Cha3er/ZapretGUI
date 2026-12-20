"""Combined Zapret strategy test engine.

Reimplements `utils/test zapret.ps1` semantics in Python and runs ALL modes
at once:
  * standard tests (HTTP/TLS1.2/TLS1.3 + ping)   -> "standard"
  * YouTube real-transfer (6 MB direct video + 1.5 MB page + image + CDN edge) -> "standard"
  * DPI checkers (TCP 16-20 freeze, POST 64KiB)  -> "dpi"

Produces per-strategy scores for each mode plus a blended score that weights
YouTube transfers as heavily as the whole DPI suite, and picks the best
strategy (flagging close calls within noise).
"""
from __future__ import annotations

import concurrent.futures
import json
import os
import random
import re
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime
from urllib.parse import urlsplit

from . import winutil
from .strategy_args import list_strategies
from .zapret import (
    DPI_SUITE_URL,
    SERVICE_NAME,
    WINWS_EXES,
    ipset_backup_file,
    ipset_file,
    ipset_status,
    lists_dir,
)

# --------------------------------------------------------------------------- #
# Targets
# --------------------------------------------------------------------------- #
@dataclass
class Target:
    name: str
    url: str | None
    ping_target: str | None
    is_url: bool


def load_targets(zapret_dir: str) -> list[Target]:
    path = os.path.join(zapret_dir, "utils", "targets.txt")
    out: list[Target] = []
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            raw = f.read()
    except OSError:
        raw = ""
    for m in re.finditer(r'^\s*(\w+)\s*=\s*"(.+)"\s*$', raw, re.MULTILINE):
        name, value = m.group(1), m.group(2)
        out.append(_convert_target(name, value))
    if not out:
        # defaults like test zapret.ps1
        defaults = [
            ("DiscordMain", "https://discord.com"),
            ("DiscordGateway", "https://gateway.discord.gg"),
            ("DiscordCDN", "https://cdn.discordapp.com"),
            ("DiscordUpdates", "https://updates.discord.com"),
            ("YouTubeWeb", "https://www.youtube.com"),
            ("YouTubeShort", "https://youtu.be"),
            ("YouTubeImage", "https://i.ytimg.com"),
            ("YouTubeVideoRedirect", "https://redirector.googlevideo.com"),
            ("GoogleMain", "https://www.google.com"),
            ("GoogleGstatic", "https://www.gstatic.com"),
            ("CloudflareWeb", "https://www.cloudflare.com"),
            ("CloudflareCDN", "https://cdnjs.cloudflare.com"),
            ("CloudflareDNS1111", "PING:1.1.1.1"),
            ("CloudflareDNS1001", "PING:1.0.0.1"),
            ("GoogleDNS8888", "PING:8.8.8.8"),
            ("GoogleDNS8844", "PING:8.8.4.4"),
        ]
        out = [_convert_target(n, v) for n, v in defaults]
    return out


def _convert_target(name: str, value: str) -> Target:
    if value.startswith("PING:"):
        ping = value[len("PING:"):].strip()
        return Target(name=name, url=None, ping_target=ping, is_url=False)
    ping = re.sub(r"^https?://", "", value).split("/")[0]
    return Target(name=name, url=value, ping_target=ping, is_url=True)


# --------------------------------------------------------------------------- #
# curl helpers
# --------------------------------------------------------------------------- #
def _find_curl() -> str | None:
    return winutil.find_curl()


def _curl(curl: str, args: list[str], timeout: float) -> tuple[str, int, str]:
    try:
        p = subprocess.run(
            [curl] + args,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout + 3,
            creationflags=winutil.CREATE_NO_WINDOW if winutil.is_windows() else 0,
        )
        return (p.stdout or ""), p.returncode, (p.stderr or "")
    except subprocess.TimeoutExpired:
        return "", -9, "timeout"
    except Exception as e:
        return "", -1, str(e)


def _classify_unsup(exit_code: int, text: str) -> bool:
    if exit_code == 35:
        return True
    t = text.lower()
    return any(
        k in t
        for k in [
            "not supported", "does not support", "unsupported protocol",
            "unrecognized option", "unknown option", "unsupported option",
            "unsupported feature", "schannel", "ssl", "tls not supported",
            "protocol not supported",
        ]
    )


def _classify_ssl(text: str) -> bool:
    """dnsHijack patterns from test zapret.ps1 -> token SSL."""
    t = text.lower()
    return any(
        k in t
        for k in [
            "could not resolve host", "certificate", "ssl certificate problem",
            "self-signed", "self signed", "certificate verify failed",
            "unable to get local issuer certificate",
        ]
    )


# --------------------------------------------------------------------------- #
# Standard mode (HTTP/TLS + ping)
# --------------------------------------------------------------------------- #
@dataclass
class StdTargetResult:
    name: str
    http_tokens: list[str]
    ping: str
    is_url: bool


def _decode_console(data: bytes) -> str:
    """Decode localized console tools: Russian Windows ping writes CP866 (oem)."""
    for enc in ("oem", "cp866", "utf-8", "mbcs"):
        try:
            return data.decode(enc)
        except (LookupError, UnicodeDecodeError):
            continue
    return data.decode("cp866", errors="replace")


def _parse_ping_ms(out: str) -> str:
    """Parse ping reply text (localized: 'time=62ms' / 'время=62мс')."""
    if not re.search(r"\bTTL=", out, re.IGNORECASE):
        return "Timeout"
    m = re.search(r"(?:time|время|temps|zeit|tiempo)\s*([=<])\s*(\d+)", out, re.IGNORECASE)
    if m:
        return "0 ms" if m.group(1) == "<" else f"{int(m.group(2))} ms"
    # Generic fallback: any '<op><digits>' right before an ms/мс unit.
    m = re.search(r"([=<])\s*(\d+)\s*(?:ms|мс|мсек)", out, re.IGNORECASE)
    if m:
        return "0 ms" if m.group(1) == "<" else f"{int(m.group(2))} ms"
    return "0 ms"


def _ping_once(target: str, timeout_ms: int = 1000) -> str:
    if not target:
        return "n/a"
    try:
        p = subprocess.run(
            ["ping.exe", "-n", "1", "-w", str(timeout_ms), target],
            capture_output=True,
            timeout=timeout_ms / 1000 + 3,
            creationflags=winutil.CREATE_NO_WINDOW if winutil.is_windows() else 0,
        )
        out = _decode_console(p.stdout or b"")
    except Exception:
        return "Timeout"
    return _parse_ping_ms(out)


def _standard_one(curl: str, url: str, label: str, extra: list[str],
                  timeout: float) -> str:
    base = ["-q", "--noproxy", "*", "-I", "-s", "-m", str(timeout),
            "--connect-timeout", str(min(2, timeout)),
            "-o", "NUL", "-w", "%{http_code}", "--show-error"]
    args = base + extra + [url]
    out, code, err = _curl(curl, args, timeout + 3)
    combined = out + err
    if _classify_ssl(err) or _classify_ssl(combined):
        return f"{label}:SSL"
    if _classify_unsup(code, err) or _classify_unsup(code, combined):
        return f"{label}:UNSUP"
    return f"{label}:OK" if code == 0 else f"{label}:ERROR"


def _check_standard_target(curl: str, t: Target, timeout: float) -> StdTargetResult:
    tokens: list[str] = []
    if t.url:
        tests = [
            ("HTTP", ["--http1.1"]),
            ("TLS1.2", ["--tlsv1.2", "--tls-max", "1.2"]),
            ("TLS1.3", ["--tlsv1.3", "--tls-max", "1.3"]),
        ]
        for label, extra in tests:
            token = _standard_one(curl, t.url, label, extra, timeout)
            # Retry once on transient ERROR/SSL so one random failure does not
            # decide the ranking (same policy as the DPI probes).
            if not token.endswith(":OK") and not token.endswith(":UNSUP"):
                retry = _standard_one(curl, t.url, label, extra, timeout)
                if retry.endswith(":OK"):
                    token = retry
            tokens.append(token)
    ping_result = _ping_once(t.ping_target or "", 1000) if t.ping_target else "n/a"
    return StdTargetResult(t.name, tokens, ping_result, bool(t.url))


# --------------------------------------------------------------------------- #
# YouTube real-transfer checks (video 6 MiB, page ~1.5 MB, thumbnail, edge)
# --------------------------------------------------------------------------- #
_YT_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
_YT_WATCH_URL = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
_YT_IMAGE_URL = "https://i.ytimg.com/vi/dQw4w9WgXcQ/maxresdefault.jpg"
_YT_FALLBACK_EDGE = "https://redirector.googlevideo.com/"
_YT_API_KEY = "AIzaSyAO_FJ2SlqU8Q4STEHLGCilw_Y9_11qcW8"
# ANDROID_VR innertube clients; the web player only returns SABR URLs while
# the VR client returns classic range-addressable videoplayback URLs.
_YT_VR_CLIENTS = [
    ("1.60.19", "com.google.android.apps.youtube.vr.oculus/1.60.19 "
                "(Linux; U; Android 12; GB) gzip", 32,
     "Android", "12", "Oculus", "Quest 3"),
    ("1.61.48", "com.google.android.apps.youtube.vr.oculus/1.61.48 "
                "(Linux; U; Android 14; GB) gzip", 34,
     "Android", "14", "Oculus", "Quest 3"),
]
_YT_VIDEO_BYTES = 6 * 1024 * 1024  # first 6 MiB of a real video stream
_YT_VIDEO_RANGE = f"0-{_YT_VIDEO_BYTES - 1}"
# Throughput thresholds for full credit. Healthy lines on this test stand
# deliver 1.5-10 MB/s; these caps stop random jitter from deciding the winner.
_YT_VIDEO_GOOD_KBPS = 800.0   # ~6.4 Mbit/s: enough for 1080p without stalling
_YT_PAGE_GOOD_KBPS = 400.0    # watch page (~1.5 MB) in under ~4 s


@dataclass
class YtProbe:
    kind: str          # "page" | "video" | "image" | "edge"
    url: str
    timeout: int
    min_bytes: int = 0
    retry: bool = True
    range_spec: str = ""


@dataclass
class YtCheckResult:
    kind: str
    ok: bool
    http_code: str
    size_bytes: int
    time_sec: float
    speed_kbps: float
    detail: str = ""


def _extract_json_object(text: str, marker: str) -> str | None:
    """Return the balanced {...} JSON object that follows marker in text."""
    i = text.find(marker)
    if i < 0:
        return None
    i = text.find("{", i)
    if i < 0:
        return None
    depth = 0
    in_str = False
    esc = False
    for j in range(i, len(text)):
        c = text[j]
        if in_str:
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                in_str = False
            continue
        if c == '"':
            in_str = True
        elif c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return text[i:j + 1]
    return None


def _youtube_watch_page(curl: str) -> str:
    html, _, _ = _curl(
        curl,
        ["-q", "--noproxy", "*", "-s", "-L", "-m", "15",
         "--connect-timeout", "4", "-A", _YT_UA, _YT_WATCH_URL],
        18,
    )
    return html or ""


def _youtube_video_url_from_html(html: str) -> str:
    """Fallback: plain non-ciphered streaming URL from watch page JSON."""
    raw = _extract_json_object(html, "ytInitialPlayerResponse")
    if not raw:
        return ""
    try:
        player = json.loads(raw)
        sd = player.get("streamingData") or {}
        for f in (sd.get("formats") or []) + (sd.get("adaptiveFormats") or []):
            url = f.get("url") or ""
            mime = f.get("mimeType") or ""
            if url and "video" in mime:
                host = urlsplit(url).hostname or ""
                if host.endswith("googlevideo.com"):
                    return url
    except Exception:
        pass
    return ""


def _youtube_edge_url_from_html(html: str) -> str:
    raw = _extract_json_object(html, "ytInitialPlayerResponse")
    if not raw:
        return ""
    try:
        player = json.loads(raw)
        sabr = (player.get("streamingData") or {}).get("serverAbrStreamingUrl") or ""
        host = urlsplit(sabr).hostname
        if host and host.endswith("googlevideo.com"):
            return f"https://{host}/"
    except Exception:
        pass
    return ""


def _youtube_player_lookup(curl: str, client: tuple) -> tuple[str | None, str]:
    """One player API call. Returns (video_url, failure_reason)."""
    version, ua, sdk, os_name, os_ver, make, model = client
    body = {
        "context": {"client": {
            "clientName": "ANDROID_VR", "clientVersion": version,
            "androidSdkVersion": sdk, "deviceMake": make,
            "deviceModel": model, "osName": os_name, "osVersion": os_ver,
            "hl": "en", "gl": "US",
        }},
        "videoId": "dQw4w9WgXcQ",
        "contentCheckOk": True,
        "racyCheckOk": True,
    }
    # Send the JSON body from a temp file via the same _curl helper used by
    # every other probe: no stdin pipe, no text-encoding surprises.
    body_path = None
    try:
        fd, body_path = tempfile.mkstemp(
            prefix="zapretgui_yt_", suffix=".json", dir=winutil.temp_dir()
        )
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(body, f)
        args = [
            "-q", "--noproxy", "*", "-s", "-m", "12", "--connect-timeout", "4",
            "-X", "POST",
            "-H", "Content-Type: application/json",
            "-H", "X-Youtube-Client-Name: 28",
            "-H", f"X-Youtube-Client-Version: {version}",
            "-A", ua, "--data-binary", "@" + body_path,
            f"https://www.youtube.com/youtubei/v1/player?key={_YT_API_KEY}&prettyPrint=false",
        ]
        out, rc, err = _curl(curl, args, 15)
    except Exception as e:
        return None, f"spawn failed: {e}"
    finally:
        if body_path:
            try:
                os.remove(body_path)
            except OSError:
                pass
    if rc != 0:
        err_txt = (err or "").strip().replace("\n", " ")[:80]
        return None, f"curl rc={rc} {err_txt}".strip()
    try:
        data = json.loads(out or "{}")
    except Exception:
        return None, f"bad json: {(out or '')[:60]!r}"
    if data.get("error"):
        e = data["error"]
        return None, f"api {e.get('code')}: {str(e.get('message'))[:60]}"
    ps = data.get("playabilityStatus") or {}
    status = ps.get("status")
    if status and status != "OK":
        return None, f"playability {status}: {ps.get('reason')}"
    sd = data.get("streamingData") or {}
    fmts = (sd.get("formats") or []) + (sd.get("adaptiveFormats") or [])
    best = None
    for f in fmts:
        url = f.get("url")
        mime = f.get("mimeType") or ""
        if not url or "video" not in mime:
            continue
        try:
            length = int(f.get("contentLength") or 0)
        except (TypeError, ValueError):
            length = 0
        if length and length < 1024 * 1024:
            continue
        # prefer muxed MP4 (progressive) formats, then larger streams
        score = (1 if "mp4" in mime else 0,
                 1 if f in (sd.get("formats") or []) else 0, length)
        if best is None or score > best[0]:
            best = (score, url)
    if not best:
        return None, f"no direct urls (formats={len(fmts)})"
    return best[1], ""


def _youtube_direct_video_url(curl: str) -> tuple[str | None, str]:
    """Get a direct googlevideo videoplayback URL (retries transient API errors)."""
    reasons: list[str] = []
    for attempt in range(3):
        client = _YT_VR_CLIENTS[0 if attempt < 2 else min(1, len(_YT_VR_CLIENTS) - 1)]
        url, why = _youtube_player_lookup(curl, client)
        if url:
            return url, ""
        reasons.append(f"{client[0]}: {why}")
        if attempt < 2:
            time.sleep(0.6)
    return None, "; ".join(reasons)


def _yt_probes_with(video_url: str | None) -> list[YtProbe]:
    probes = [YtProbe("page", _YT_WATCH_URL, timeout=15, min_bytes=100_000)]
    edge_url = _YT_FALLBACK_EDGE
    if video_url:
        host = urlsplit(video_url).hostname
        if host and host.endswith("googlevideo.com"):
            edge_url = f"https://{host}/"
        # Range-request a real 6 MiB video segment (blocks/timeouts are the
        # symptom that makes YouTube stall while HEAD checks still pass).
        probes.append(YtProbe("video", video_url, timeout=15,
                              min_bytes=_YT_VIDEO_BYTES,
                              range_spec=_YT_VIDEO_RANGE))
    probes += [
        YtProbe("image", _YT_IMAGE_URL, timeout=8, min_bytes=10_000),
        # Any HTTP status (403/404 expected on root) means DNS+TLS+HTTP works.
        YtProbe("edge", edge_url, timeout=6, min_bytes=0),
    ]
    return probes


def prepare_youtube_probes(curl: str, diag: dict | None = None) -> list[YtProbe]:
    """Resolve the direct videoplayback URL and build probes.

    MUST be called while a zapret strategy is active: requesting the URL
    without bypass fails when the ISP blocks/throttles YouTube, and that
    silently dropped the video probe in earlier runs.
    """
    video_url, video_note = _youtube_direct_video_url(curl)
    html = ""
    if not video_url:
        html = _youtube_watch_page(curl)
        video_url = _youtube_video_url_from_html(html)
    probes = _yt_probes_with(video_url)
    if not video_url and html:
        edge_from_html = _youtube_edge_url_from_html(html)
        if edge_from_html:
            probes[-1] = YtProbe("edge", edge_from_html, timeout=6, min_bytes=0)
    if diag is not None:
        diag["video"] = bool(video_url)
        diag["video_note"] = "" if video_url else (video_note or "no direct video URL")
        diag["kinds"] = [p.kind for p in probes]
    return probes


def _yt_probe_once(curl: str, probe: YtProbe) -> YtCheckResult:
    args = [
        "-q", "--noproxy", "*", "-s", "-L",
        "-m", str(probe.timeout),
        "--connect-timeout", str(min(4, probe.timeout)),
        "-A", _YT_UA,
    ]
    if probe.range_spec:
        args += ["-r", probe.range_spec]
    args += [
        "-o", "NUL",
        "-w", "%{http_code} %{size_download} %{time_total} %{speed_download}",
        probe.url,
    ]
    out, code, err = _curl(curl, args, probe.timeout + 3)
    text = (out or "").strip()
    m = re.fullmatch(r"(\d{3})\s+(\d+)\s+([\d.]+)\s+([\d.]+)", text)
    http_code = "000"
    size = 0
    tsec = 0.0
    if m:
        http_code = m.group(1)
        size = int(m.group(2))
        tsec = float(m.group(3))
    speed = (size / 1024.0 / tsec) if tsec > 0 else 0.0
    if probe.kind == "edge":
        ok = code == 0 and http_code != "000"
    else:
        # curl exit code 0 is required: a range transfer cut short by the
        # timeout (curl 28) is a failure even if some bytes were received.
        ok = code == 0 and http_code in ("200", "206") and size >= probe.min_bytes
    detail = ""
    if not ok:
        parts = []
        if code != 0:
            parts.append(f"curl={code}")
        parts.append(f"http={http_code}")
        if size:
            parts.append(f"{size // 1024}KB")
        if tsec:
            parts.append(f"{round(tsec, 1)}s")
        err_txt = (err or "").strip()[:50]
        if err_txt and err_txt != "timeout":
            parts.append(err_txt)
        detail = " ".join(parts)
    return YtCheckResult(probe.kind, ok, http_code, size, round(tsec, 2),
                         round(speed, 1), detail)


def _run_youtube(curl: str, probes: list[YtProbe]) -> list[YtCheckResult]:
    out: list[YtCheckResult] = []
    for probe in probes:
        res = _yt_probe_once(curl, probe)
        if not res.ok and probe.retry:
            retry = _yt_probe_once(curl, probe)
            if retry.ok or (probe.kind != "edge" and retry.size_bytes > res.size_bytes):
                res = retry
        out.append(res)
    return out


# --------------------------------------------------------------------------- #
# DPI mode (TCP 16-20 freeze)
# --------------------------------------------------------------------------- #
@dataclass
class DpiTarget:
    id: str
    provider: str
    country: str
    host: str


def fetch_dpi_suite(timeout: float, custom_host: str | None = None) -> list[DpiTarget]:
    if custom_host:
        return [DpiTarget("CUSTOM", "Custom", "", custom_host)]
    try:
        req = urllib.request.Request(DPI_SUITE_URL, headers={"User-Agent": "ZapretGUI"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", "replace"))
    except Exception:
        return []
    out = []
    for e in data:
        out.append(DpiTarget(
            id=str(e.get("id") or e.get("Id") or ""),
            provider=str(e.get("provider") or e.get("Provider") or ""),
            country=str(e.get("country") or e.get("Country") or ""),
            host=str(e.get("host") or e.get("Host") or ""),
        ))
    return [t for t in out if t.host]


@dataclass
class DpiLine:
    test_label: str
    code: str
    up_kb: float
    down_kb: float
    time: float
    status: str  # OK / UNSUPPORTED / FAIL / LIKELY_BLOCKED


def _dpi_one(curl: str, payload_file: str, label: str, extra: list[str],
             target: DpiTarget, timeout: int, range_spec: str) -> tuple[DpiLine, bool]:
    args = [
        "-q", "--noproxy", "*",
        "--range", range_spec, "-m", str(timeout), "--connect-timeout", str(min(3, timeout)),
        "-w", "%{http_code} %{size_upload} %{size_download} %{time_total}",
        "-o", "NUL", "-X", "POST", "--data-binary", "@" + payload_file, "-s",
    ] + extra + ["https://" + target.host]
    out, code, err = _curl(curl, args, timeout + 3)
    text = (out + err).strip()
    http_code = "NA"
    up = 0
    down = 0
    tsec = -1.0
    m = re.fullmatch(r"(\d{3})\s+(\d+)\s+(\d+)\s+([\d.]+)", text)
    if m:
        http_code = m.group(1)
        up = int(m.group(2))
        down = int(m.group(3))
        tsec = float(m.group(4))
    elif _classify_unsup(code, text):
        http_code = "UNSUP"
    elif text:
        http_code = "ERR"
    status = "OK"
    if http_code == "UNSUP":
        status = "UNSUPPORTED"
    elif code != 0 or http_code in ("ERR", "NA"):
        status = "FAIL"
    warned = False
    if up > 0 and down == 0 and tsec >= timeout and code != 0:
        status = "LIKELY_BLOCKED"
        warned = True
    line = DpiLine(label, http_code, round(up / 1024, 1), round(down / 1024, 1), tsec, status)
    return line, warned


def _dpi_check(curl: str, payload_file: str, target: DpiTarget, timeout: int, range_spec: str,
               retries: int = 1) -> tuple[DpiTarget, list[DpiLine], bool]:
    tests = [
        ("HTTP", ["--http1.1"]),
        ("TLS1.2", ["--tlsv1.2", "--tls-max", "1.2"]),
        ("TLS1.3", ["--tlsv1.3", "--tls-max", "1.3"]),
    ]
    lines: list[DpiLine] = []
    warned = False
    for label, extra in tests:
        line, w = _dpi_one(curl, payload_file, label, extra, target, timeout, range_spec)
        # One retry for failed/blocked probes suppresses random network jitter.
        if line.status in ("FAIL", "LIKELY_BLOCKED") and retries > 0:
            retry, w2 = _dpi_one(curl, payload_file, label, extra, target, timeout, range_spec)
            if retry.status == "OK" or (retry.status == "UNSUPPORTED" and line.status != "OK"):
                line, w = retry, w2
        warned = warned or w
        lines.append(line)
    return target, lines, warned


# --------------------------------------------------------------------------- #
# winws snapshot / ipset
# --------------------------------------------------------------------------- #
def _winws_snapshot() -> list[dict]:
    out: list[dict] = []
    for exe in WINWS_EXES:
        out.extend(winutil.list_processes(exe))
    return out


def _kill_winws() -> None:
    for exe in WINWS_EXES:
        winutil.kill_process(exe)


def _wait_winws_ready(timeout_ms: int = 5000) -> bool:
    start = time.time()
    while (time.time() - start) * 1000 < timeout_ms:
        if any(winutil.process_running(exe) for exe in WINWS_EXES):
            time.sleep(0.3)
            return True
        time.sleep(0.2)
    return False


def _restore_winws(snapshot: list[dict]) -> None:
    current = {p.get("cmdline", "") for p in _winws_snapshot()}
    for p in snapshot:
        exe = p.get("exe")
        if not exe:
            continue
        cmdline = p.get("cmdline") or ""
        if cmdline in current:
            continue
        if cmdline.strip() == "":
            # no args recovered; restart bare
            cmdline = f'"{exe}"'
        try:
            subprocess.Popen(
                cmdline,
                cwd=os.path.dirname(exe),
                creationflags=winutil.CREATE_NO_WINDOW | winutil.CREATE_NEW_PROCESS_GROUP,
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
        except Exception:
            pass


def _split_args(cmdline: str, exe: str) -> list[str] | None:
    """Recover args after the exe token (mirrors test zapret.ps1 regexes)."""
    cmdline = cmdline.strip()
    rest = None
    m = re.match(r'^\s*"[^"]*"\s*(.*)$', cmdline)
    if m:
        rest = m.group(1)
    elif cmdline.lower().startswith(exe.lower()):
        rest = cmdline[len(exe):]
    else:
        m = re.match(r"^\s*\S+\s*(.*)$", cmdline)
        if m:
            rest = m.group(1)
    if rest is None or rest.strip() == "":
        return None
    return _cmdline_split(rest.strip())


def _cmdline_split(s: str) -> list[str]:
    """Simple Windows command-line tokenizer (quotes group, backslash-quote)."""
    args = []
    cur = []
    in_q = False
    i = 0
    while i < len(s):
        c = s[i]
        if c == '"':
            in_q = not in_q
            i += 1
            continue
        if c.isspace() and not in_q:
            if cur:
                args.append("".join(cur))
                cur = []
            i += 1
            continue
        cur.append(c)
        i += 1
    if cur:
        args.append("".join(cur))
    return args


# ipset switch (mirror test zapret.ps1 Set-IpsetMode using test-backup name)
def _ipset_set_any(zapret_dir: str) -> bool:
    list_file = ipset_file(zapret_dir)
    backup = os.path.join(lists_dir(zapret_dir), "ipset-all.test-backup.txt")
    try:
        if os.path.exists(list_file):
            shutil.copy2(list_file, backup)
        else:
            open(backup, "w", encoding="utf-8").close()
        with open(list_file, "w", encoding="utf-8") as f:
            f.write("")
        return True
    except OSError:
        return False


def _ipset_restore(zapret_dir: str) -> None:
    list_file = ipset_file(zapret_dir)
    backup = os.path.join(lists_dir(zapret_dir), "ipset-all.test-backup.txt")
    try:
        if os.path.exists(backup):
            shutil.move(backup, list_file)
    except OSError:
        pass


def _ipset_flag(zapret_dir: str) -> str:
    return os.path.join(zapret_dir, "ipset_switched.flag")


# --------------------------------------------------------------------------- #
# Scoring
# --------------------------------------------------------------------------- #
@dataclass
class StrategyResult:
    name: str
    started: bool
    # standard
    std_ok: int = 0
    std_err: int = 0
    std_unsup: int = 0
    ping_ok: int = 0
    ping_fail: int = 0
    std_total_checks: int = 0
    ping_total: int = 0
    # dpi
    dpi_ok: int = 0
    dpi_fail: int = 0
    dpi_unsupported: int = 0
    dpi_blocked: int = 0
    dpi_total_checks: int = 0
    dpi_skipped: bool = False
    # youtube real-transfer (page / thumbnail / googlevideo edge)
    yt_ok: int = 0
    yt_total: int = 0
    yt_fail: int = 0
    yt_page_kbps: float = 0.0
    yt_page_time: float = 0.0
    yt_video_kbps: float = 0.0
    yt_video_time: float = 0.0
    yt_has_video: bool = False
    yt_score: float = 0.0
    yt_results: list = field(default_factory=list)
    # final blended score (set by _finalize_scores)
    combined: float = 0.0
    # raw
    std_targets: list = field(default_factory=list)
    dpi_targets: list = field(default_factory=list)

    # ---- original-style scores ----
    @property
    def standard_score(self) -> int:
        # test zapret.ps1 (2.0.0): best config is max HTTP OK, ping is tiebreak
        return self.std_ok

    @property
    def dpi_score(self) -> int:
        return self.dpi_ok

    @property
    def standard_ratio(self) -> float:
        denom = max(1, self.std_total_checks + self.ping_total)
        return (self.std_ok + self.ping_ok) / denom

    @property
    def dpi_ratio(self) -> float:
        if self.dpi_skipped:
            return 0.0
        denom = max(1, self.dpi_total_checks)
        return self.dpi_ok / denom

    @property
    def yt_ratio(self) -> float:
        denom = max(1, self.yt_total)
        return self.yt_ok / denom

    @property
    def combined_score(self) -> float:
        return self.combined


def _count_standard(res: list[StdTargetResult], sr: StrategyResult) -> None:
    """Mirror test zapret.ps1 standard analytics."""
    for r in res:
        sr.std_targets.append(r.__dict__)
        if r.is_url:
            sr.std_total_checks += len(r.http_tokens)
        for tok in r.http_tokens:
            if "OK" in tok:
                sr.std_ok += 1
            elif "UNSUP" in tok:
                sr.std_unsup += 1
            elif "SSL" in tok or "ERROR" in tok:
                sr.std_err += 1
        sr.ping_total += 1
        if r.ping == "Timeout":
            sr.ping_fail += 1
        elif r.ping in ("n/a", ""):
            sr.ping_fail += 1  # original counts n/a as PingFail
        else:
            sr.ping_ok += 1


def _finalize_scores(results: list[StrategyResult], modes, yt_available: bool) -> None:
    """Blend per-mode ratios into one score.

    Weights (when the mode was run):
      * standard HTTP/TLS/ping checks - 30 %
      * DPI 16-20 KiB freeze suite      - 35 %
      * YouTube real-transfer checks    - 35 %
    YouTube gets the same weight as the whole DPI suite because a strategy that
    passes tiny HEAD requests can still stall video playback (large transfer).
    Inside YouTube (with a direct video probe available):
      0.60 * (ok checks / total)
      + 0.30 * min(1, video KB/s / 800)
      + 0.10 * min(1, page KB/s / 400)
    Speeds are threshold-capped: once a strategy streams comfortably above
    the 1080p bitrate it gets full credit, so random CDN jitter (e.g. 0.85 s
    vs 1.16 s for the same 1.5 MB page) no longer decides the ranking.
    Without a video probe it falls back to 0.90 * ok ratio + 0.10 * page factor.
    Hard failures subtract up to 0.5 of the failure ratio.
    """
    max_dpi_total = max((r.dpi_total_checks for r in results), default=0)
    for r in results:
        r.combined = 0.0
        if not r.started:
            r.yt_score = 0.0
            continue
        if r.yt_total:
            ratio = r.yt_ok / r.yt_total
            page_factor = min(1.0, r.yt_page_kbps / _YT_PAGE_GOOD_KBPS) if r.yt_page_kbps > 0 else 0.0
            if r.yt_has_video:
                video_factor = min(1.0, r.yt_video_kbps / _YT_VIDEO_GOOD_KBPS) if r.yt_video_kbps > 0 else 0.0
                r.yt_score = 0.60 * ratio + 0.30 * video_factor + 0.10 * page_factor
            else:
                r.yt_score = 0.90 * ratio + 0.10 * page_factor
        else:
            r.yt_score = 0.0
        num = 0.0
        den = 0.0
        if "standard" in modes:
            num += 0.30 * r.standard_ratio
            den += 0.30
        if "standard" in modes and yt_available and r.yt_total:
            num += 0.35 * r.yt_score
            den += 0.35
        if "dpi" in modes and r.dpi_total_checks:
            num += 0.35 * r.dpi_ratio
            den += 0.35
        base = (num / den) if den else 0.0
        fails = r.std_err + r.dpi_fail + r.dpi_blocked + r.yt_fail
        checks = max(1, r.std_total_checks + r.dpi_total_checks + r.ping_total + r.yt_total)
        if "standard" in modes:
            r.combined = max(0.0, base - 0.5 * (fails / checks))
        else:
            # DPI-only run must rank exactly like test zapret.ps1: by the
            # count of OK checks (same denominator for every strategy).
            denom = max_dpi_total or max(1, r.dpi_total_checks)
            r.combined = r.dpi_ok / denom


# --------------------------------------------------------------------------- #
# Engine
# --------------------------------------------------------------------------- #
@dataclass
class TestReport:
    ok: bool
    error: str | None
    modes: list[str]
    strategies_tested: list[str]
    results: list[StrategyResult]
    best_combined: str | None
    best_standard: str | None
    best_dpi: str | None
    results_file: str | None
    duration_sec: float
    best_youtube: str | None = None
    runner_up: str | None = None
    margin: float = 0.0
    close_call: bool = False
    youtube_video_probe: bool = False
    youtube_probe_note: str = ""


def run_combined_test(
    zapret_dir: str,
    strategies: list[str] | None = None,
    modes: tuple[str, ...] = ("standard", "dpi"),
    progress=None,
    cancel: threading.Event | None = None,
    curl_timeout: float = 4.0,
    dpi_timeout: int = 5,
    dpi_range: int = 65536,
    max_parallel: int | None = None,
    custom_dpi_host: str | None = None,
    save_results: bool = True,
    require_no_service: bool = True,
) -> TestReport:
    start_time = time.time()
    cancel = cancel or threading.Event()

    def emit(event: str, **data):
        if progress:
            try:
                progress(event, data)
            except Exception:
                pass

    zapret_dir = os.path.abspath(zapret_dir)
    curl = _find_curl()
    if not winutil.is_admin():
        return TestReport(False, "administrator rights required for tests", list(modes), [], [], None, None, None, None, 0.0)
    if not curl:
        return TestReport(False, "curl.exe not found", list(modes), [], [], None, None, None, None, 0.0)
    if require_no_service and winutil.service_exists(SERVICE_NAME):
        return TestReport(False, "Windows service 'zapret' is installed; remove it before running tests",
                          list(modes), [], [], None, None, None, None, 0.0)

    if strategies is None:
        strategies = list_strategies(zapret_dir)
    if not strategies:
        return TestReport(False, "no strategies (*.bat) found", list(modes), [], [], None, None, None, None, 0.0)

    os.environ["NO_UPDATE_CHECK"] = "1"
    if max_parallel is None:
        max_parallel = min(16, max(8, (os.cpu_count() or 4) * 2))

    original_ipset = ipset_status(zapret_dir)
    snapshot = _winws_snapshot()
    _kill_winws()

    results: list[StrategyResult] = []
    tmp_payload = None
    dpi_targets: list[DpiTarget] = []
    standard_targets = load_targets(zapret_dir)
    # YouTube probes are built statically here; the direct videoplayback URL
    # is resolved lazily inside the strategy loop (under an active bypass).
    yt_probes: list[YtProbe] = _yt_probes_with(None)
    yt_diag: dict = {"video": False, "video_note": "", "kinds": []}
    yt_resolve_attempts = 0
    yt_probe_announced = False
    yt_note = ""

    flag = _ipset_flag(zapret_dir)

    # restore leftover from a previous interrupted run
    if os.path.exists(flag):
        _ipset_restore(zapret_dir)
        try:
            os.remove(flag)
        except OSError:
            pass

    try:
        if "dpi" in modes:
            emit("phase", message="fetching DPI suite...")
            dpi_targets = fetch_dpi_suite(dpi_timeout, custom_dpi_host)
            emit("dpi_targets", count=len(dpi_targets))
            if original_ipset != "any":
                _ipset_set_any(zapret_dir)
                try:
                    open(flag, "w", encoding="utf-8").close()
                except OSError:
                    pass

        # payload for DPI
        if "dpi" in modes and dpi_targets:
            tmp_payload = os.path.join(winutil.temp_dir(), f"zapretgui_dpi_payload_{os.getpid()}.bin")
            with open(tmp_payload, "wb") as f:
                f.write(random.randbytes(dpi_range))

        total = len(strategies)
        for idx, name in enumerate(strategies):
            if cancel.is_set():
                emit("cancelled")
                break
            sr = StrategyResult(name=name, started=False)
            results.append(sr)
            emit("strategy_start", index=idx + 1, total=total, name=name)

            _kill_winws()
            bat_path = os.path.join(zapret_dir, name)
            proc = _launch_strategy(zapret_dir, bat_path)
            ready = _wait_winws_ready(5000)
            if not ready and not cancel.is_set():
                # WinDivert teardown after the previous strategy/svc removal
                # can delay the first start; one clean relaunch (same as
                # service would do on retry) avoids a false "did not start".
                emit("phase", message=f"{name}: winws2 не поднялся за 5 с — повторный запуск…")
                _kill_winws()
                if proc and proc.poll() is None:
                    try:
                        proc.kill()
                    except Exception:
                        pass
                time.sleep(1.0)
                proc = _launch_strategy(zapret_dir, bat_path)
                ready = _wait_winws_ready(8000)
            sr.started = ready
            if not ready:
                emit("strategy_skipped", name=name, reason="winws did not start")
                _kill_winws()
                if proc and proc.poll() is None:
                    try:
                        proc.kill()
                    except Exception:
                        pass
                continue

            # ---- standard mode ----
            if "standard" in modes and not cancel.is_set():
                emit("mode", name=name, mode="standard")
                std = _run_standard(curl, standard_targets, curl_timeout, max_parallel)
                _count_standard(std, sr)
                emit("mode_done", name=name, mode="standard",
                     ok=sr.std_ok, err=sr.std_err, ping_ok=sr.ping_ok, ping_fail=sr.ping_fail,
                     failures=[
                         f"{t.get('name')} {' '.join(tok for tok in (t.get('http_tokens') or []) if not tok.endswith(':OK'))}".strip()
                         for t in sr.std_targets
                         if any(not tok.endswith(":OK") for tok in (t.get("http_tokens") or []))
                     ])

            # Resolve the direct YouTube video URL through the active strategy.
            # Doing it before any strategy starts fails when the ISP blocks or
            # throttles YouTube without zapret (then the video probe silently
            # disappears). Two attempts: first and, if needed, next strategy.
            if "standard" in modes and not yt_diag.get("video") and not cancel.is_set():
                if yt_resolve_attempts < 2:
                    yt_resolve_attempts += 1
                    emit("phase", message=f"YouTube: получение ссылки на видео через {name}…")
                    diag: dict = {}
                    probes = prepare_youtube_probes(curl, diag)
                    yt_diag = diag
                    if diag.get("video"):
                        yt_probes = probes
                        yt_note = ""
                        yt_probe_announced = True
                        emit("youtube_probes", count=len(probes),
                             edge=probes[-1].url if probes else "",
                             has_video=True, note="",
                             kinds=",".join(diag.get("kinds") or []))
                    else:
                        yt_note = diag.get("video_note") or "нет ссылки на видео"
                        if yt_resolve_attempts >= 2:
                            yt_probe_announced = True
                            emit("youtube_probes", count=len(yt_probes),
                                 edge=yt_probes[-1].url if yt_probes else "",
                                 has_video=False, note=yt_note, kinds="")
                        else:
                            emit("phase", message="YouTube: ссылка на видео не получена ("
                                 + yt_note[:110] + "), повтор на следующей стратегии")

            # ---- YouTube real-transfer checks (part of standard mode) ----
            if "standard" in modes and yt_probes and not cancel.is_set():
                emit("mode", name=name, mode="youtube")
                yt_res = _run_youtube(curl, yt_probes)
                sr.yt_results = [y.__dict__ for y in yt_res]
                sr.yt_total = len(yt_res)
                sr.yt_ok = sum(1 for y in yt_res if y.ok)
                sr.yt_fail = sr.yt_total - sr.yt_ok
                page = next((y for y in yt_res if y.kind == "page" and y.ok), None)
                if page:
                    sr.yt_page_kbps = page.speed_kbps
                    sr.yt_page_time = page.time_sec
                video = next((y for y in yt_res if y.kind == "video" and y.ok), None)
                if video:
                    sr.yt_video_kbps = video.speed_kbps
                    sr.yt_video_time = video.time_sec
                sr.yt_has_video = any(y.kind == "video" for y in yt_res)
                emit("mode_done", name=name, mode="youtube", ok=sr.yt_ok,
                     total=sr.yt_total, kbps=round(sr.yt_video_kbps or sr.yt_page_kbps),
                     failures=[
                         f"{y.kind}:{y.detail or 'FAIL'}"
                         for y in yt_res if not y.ok
                     ])

            # ---- dpi mode ----
            if "dpi" in modes and not cancel.is_set():
                emit("mode", name=name, mode="dpi")
                if not dpi_targets:
                    sr.dpi_skipped = True
                    emit("mode_done", name=name, mode="dpi", note="no DPI targets")
                else:
                    sr.dpi_targets, sr.dpi_ok, sr.dpi_fail, sr.dpi_unsupported, sr.dpi_blocked, sr.dpi_total_checks = \
                        _run_dpi(curl, tmp_payload, dpi_targets, dpi_timeout, "0-%d" % (dpi_range - 1), max_parallel)
                    emit("mode_done", name=name, mode="dpi",
                         ok=sr.dpi_ok, fail=sr.dpi_fail, blocked=sr.dpi_blocked, unsupported=sr.dpi_unsupported,
                         failures=[
                             f"{t.get('id')} {ln.get('test_label')}={ln.get('status')}"
                             for t in sr.dpi_targets
                             for ln in (t.get("lines") or [])
                             if ln.get("status") in ("FAIL", "LIKELY_BLOCKED")
                         ])

            _kill_winws()
            if proc and proc.poll() is None:
                try:
                    proc.kill()
                except Exception:
                    pass
            emit("strategy_done", name=name,
                 standard=sr.standard_score, dpi=sr.dpi_score,
                 yt_ok=sr.yt_ok, yt_total=sr.yt_total,
                 yt_kbps=round(sr.yt_video_kbps or sr.yt_page_kbps))

    except Exception as e:
        emit("error", message=str(e))
        results_error = str(e)
    else:
        results_error = None
    finally:
        _kill_winws()
        _restore_winws(snapshot)
        if original_ipset != "any":
            _ipset_restore(zapret_dir)
        try:
            if os.path.exists(flag):
                os.remove(flag)
        except OSError:
            pass
        if tmp_payload and os.path.exists(tmp_payload):
            try:
                os.remove(tmp_payload)
            except OSError:
                pass

    if "standard" in modes and not yt_probe_announced:
        yt_probe_announced = True
        emit("youtube_probes", count=len(yt_probes),
             edge=yt_probes[-1].url if yt_probes else "",
             has_video=False, note=yt_note or "не проверялось (стратегии не запущены)",
             kinds="")
    _finalize_scores(results, modes, bool(yt_probes))

    # ---- ranking ----
    started = [r for r in results if r.started]
    best_combined = None
    best_standard = None
    best_dpi = None
    best_youtube = None
    runner_up = None
    margin = 0.0
    close_call = False
    if started:
        ranked = sorted(
            started,
            key=lambda r: (r.combined, r.yt_score, r.dpi_ratio, r.standard_ratio,
                           -r.std_err, r.yt_video_kbps),
            reverse=True,
        )
        best_combined = ranked[0].name
        # Category winners mirror test zapret.ps1 exactly:
        #   standard: max HTTP OK, then max Ping OK (ties keep first in order);
        #   dpi:      max OK checks (ties keep first in order).
        if "standard" in modes and any(r.std_total_checks for r in started):
            best_standard = max(
                (r for r in started if r.std_total_checks),
                key=lambda r: (r.std_ok, r.ping_ok),
            ).name
        if "dpi" in modes and any(r.dpi_total_checks for r in started):
            best_dpi = max(
                (r for r in started if r.dpi_total_checks and not r.dpi_skipped),
                key=lambda r: (r.dpi_ok,),
            ).name
        if "standard" in modes and any(r.yt_total for r in started):
            best_youtube = max(
                (r for r in started if r.yt_total),
                key=lambda r: (r.yt_score, r.yt_video_kbps),
            ).name
        if len(ranked) > 1:
            runner_up = ranked[1].name
            margin = round(ranked[0].combined - ranked[1].combined, 4)
            # < 2 points of blended score is within run-to-run noise.
            close_call = margin < 0.02

    results_file = None
    if save_results and started:
        results_file = _save_results(zapret_dir, list(modes), results,
                                     best_combined, best_standard, best_dpi,
                                     best_youtube, runner_up, margin, close_call,
                                     bool(yt_diag.get("video")), yt_note)

    ok = results_error is None
    emit("finished", best_combined=best_combined, best_standard=best_standard,
         best_dpi=best_dpi, best_youtube=best_youtube, runner_up=runner_up,
         margin=margin, close_call=close_call, results_file=results_file)
    return TestReport(
        ok=ok,
        error=results_error,
        modes=list(modes),
        strategies_tested=[r.name for r in results],
        results=results,
        best_combined=best_combined,
        best_standard=best_standard,
        best_dpi=best_dpi,
        results_file=results_file,
        duration_sec=round(time.time() - start_time, 2),
        best_youtube=best_youtube,
        runner_up=runner_up,
        margin=margin,
        close_call=close_call,
        youtube_video_probe=bool(yt_diag.get("video")),
        youtube_probe_note=yt_note,
    )


def _launch_strategy(zapret_dir: str, bat_path: str):
    env = dict(os.environ)
    env["NO_UPDATE_CHECK"] = "1"
    env["BIN"] = os.path.join(zapret_dir, "bin") + os.sep
    env["LISTS"] = os.path.join(zapret_dir, "lists") + os.sep
    try:
        return subprocess.Popen(
            ["cmd.exe", "/c", bat_path],
            cwd=zapret_dir, env=env,
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=winutil.CREATE_NO_WINDOW,
        )
    except Exception:
        return None


def _run_standard(curl: str, targets: list[Target], timeout: float, max_parallel: int) -> list[StdTargetResult]:
    with concurrent.futures.ThreadPoolExecutor(max_workers=max_parallel) as ex:
        futs = [ex.submit(_check_standard_target, curl, t, timeout) for t in targets]
        # Keep the original targets.txt order for readable reports.
        return [f.result() for f in futs]


def _run_dpi(curl, payload_file, targets, timeout, range_spec, max_parallel):
    dpi_targets_out = []
    ok = fail = unsup = blocked = total = 0
    results_by_idx: dict[int, tuple] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=max_parallel) as ex:
        futs = {ex.submit(_dpi_check, curl, payload_file, t, timeout, range_spec): i
                for i, t in enumerate(targets)}
        for f in concurrent.futures.as_completed(futs):
            try:
                results_by_idx[futs[f]] = f.result()
            except Exception:
                continue
    for i in range(len(targets)):
        res = results_by_idx.get(i)
        if not res:
            continue
        target, lines, warned = res
        dpi_targets_out.append({"id": target.id, "provider": target.provider,
                                "country": target.country, "lines": [l.__dict__ for l in lines]})
        for l in lines:
            total += 1
            if l.status == "OK":
                ok += 1
            elif l.status == "FAIL":
                fail += 1
            elif l.status == "UNSUPPORTED":
                unsup += 1
            elif l.status == "LIKELY_BLOCKED":
                blocked += 1
    return dpi_targets_out, ok, fail, unsup, blocked, total


def _save_results(zapret_dir, modes, results, best_combined, best_standard, best_dpi,
                  best_youtube=None, runner_up=None, margin=0.0, close_call=False,
                  yt_video_probe=False, yt_note="") -> str | None:
    try:
        results_dir = os.path.join(zapret_dir, "utils", "test results")
        os.makedirs(results_dir, exist_ok=True)
        date = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        path = os.path.join(results_dir, f"test_results_combined_{date}.txt")
        lines = []
        lines.append(f"ZapretGUI combined test  modes={','.join(modes)}  {date}")
        lines.append("Score = 0.30*standard + 0.35*DPI + 0.35*YouTube - 0.5*fail_ratio")
        lines.append("YouTube = 0.60*(ok/checks) + 0.30*min(1, video KB/s / 800) + 0.10*min(1, page KB/s / 400)")
        lines.append("  (fallback without direct video probe: 0.90*(ok/checks) + 0.10*min(1, page KB/s / 400))")
        lines.append("  speeds are capped at good-enough thresholds; failures and stalls decide")
        lines.append("")
        hdr = (f"{'Strategy':40} {'StdOK':>6} {'StdERR':>6} {'UNSUP':>6} {'PingOK':>6} {'PingF':>6} "
               f"{'DPI OK':>6} {'FAIL':>6} {'UNSUP':>6} {'BLOCK':>6} "
               f"{'YT OK':>6} {'VID KB/s':>9} {'VID s':>6} {'PG KB/s':>9} {'Comb':>7}")
        lines.append(hdr)
        lines.append("-" * len(hdr))
        for r in sorted(results, key=lambda r: r.combined_score, reverse=True):
            if not r.started:
                lines.append(f"{r.name[:40]:40} {'(did not start)'}")
                continue
            lines.append(
                f"{r.name[:40]:40} {r.std_ok:6} {r.std_err:6} {r.std_unsup:6} {r.ping_ok:6} {r.ping_fail:6} "
                f"{r.dpi_ok:6} {r.dpi_fail:6} {r.dpi_unsupported:6} {r.dpi_blocked:6} "
                f"{r.yt_ok:3}/{r.yt_total:<2} {r.yt_video_kbps:9.0f} {r.yt_video_time:6.2f} "
                f"{r.yt_page_kbps:9.0f} {r.combined_score:7.3f}"
            )
        lines.append("")
        lines.append(f"Best combined: {best_combined}")
        if best_standard is not None:
            lines.append(f"Best standard (service rule: max HTTP OK, then ping OK): {best_standard}")
        if best_dpi is not None:
            lines.append(f"Best DPI      (service rule: max OK checks):             {best_dpi}")
        if best_youtube is not None:
            lines.append(f"Best YouTube:  {best_youtube}")
        if runner_up:
            lines.append(f"Runner-up:     {runner_up}  (margin={margin:.3f})")
        if close_call:
            lines.append("WARNING: top strategies are within noise (<0.02); verify YouTube playback manually.")
        lines.append("")
        if yt_video_probe:
            lines.append("YouTube video probe: YES (6 MiB direct videoplayback range transfer)")
        else:
            lines.append("YouTube video probe: NO — " + (yt_note or "no direct video URL"))
        lines.append("YouTube details per strategy:")
        for r in sorted(results, key=lambda r: r.combined_score, reverse=True):
            if not r.started or not r.yt_results:
                continue
            details = "; ".join(
                f"{y.get('kind')}:{'OK' if y.get('ok') else 'FAIL'} "
                f"{y.get('size_bytes', 0) // 1024}KB {y.get('time_sec', 0)}s"
                + (f" ({y.get('detail')})" if y.get("detail") else "")
                for y in r.yt_results
            )
            lines.append(f"  {r.name[:40]:40} {details}")
        lines.append("")
        lines.append("Standard details per strategy:")
        for r in results:
            if not r.started or not r.std_targets:
                continue
            lines.append(f"Config: {r.name} (Type: standard)")
            for t in r.std_targets:
                tokens = " ".join(t.get("http_tokens") or [])
                if not tokens:
                    lines.append(f"  {t.get('name', ''):24} Ping: {t.get('ping', '')}")
                else:
                    lines.append(f"  {t.get('name', ''):24} {tokens} | Ping: {t.get('ping', '')}")
            lines.append("")
        failed_to_start = [r.name for r in results if not r.started]
        if failed_to_start:
            lines.append("=== STRATEGIES THAT FAILED TO START ===")
            lines.extend(failed_to_start)
            lines.append("")
        lines.append("DPI details per strategy:")
        for r in results:
            if not r.started or not r.dpi_targets:
                continue
            lines.append(f"Config: {r.name} (Type: dpi)")
            for t in r.dpi_targets:
                country = t.get("country") or ""
                tag = f"[{country}] " if country else ""
                lines.append(f"  Target: {tag}{t.get('id', '')} ({t.get('provider', '')})")
                target_blocked = False
                for ln in t.get("lines") or []:
                    status = ln.get("status", "")
                    if status == "LIKELY_BLOCKED":
                        target_blocked = True
                    lines.append(
                        f"    [{ln.get('test_label', '')}] code={ln.get('code', '')}  "
                        f"buf_up={ln.get('up_kb', 0)} KB  buf_down={ln.get('down_kb', 0)} KB  "
                        f"time={ln.get('time', 0)}s  status={status}"
                    )
                if target_blocked:
                    lines.append("    Pattern matches 16-20KB freeze; censor likely cutting this strategy.")
                else:
                    lines.append("    No 16-20KB freeze pattern for this target.")
            lines.append("")
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))
        return path
    except OSError:
        return None
