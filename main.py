import logging
import uuid
import asyncio
import secrets
import time
import ctypes
from ctypes import wintypes
import json
import os
import re
import ipaddress
import socket
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Annotated, List, Literal, Optional, Dict, Tuple
from contextlib import asynccontextmanager

# --data-dir / --config must apply before config.py resolves paths at import.
# Pre-parse them here (full argparse happens in __main__); OS env
# RMT_DATA_DIR / RMT_CONFIG_FILE still wins if both are set since config
# prefers explicit env.
for _i, _arg in enumerate(sys.argv):
    if _arg == "--data-dir" and _i + 1 < len(sys.argv):
        os.environ.setdefault("RMT_DATA_DIR", sys.argv[_i + 1])
    elif _arg.startswith("--data-dir="):
        os.environ.setdefault("RMT_DATA_DIR", _arg.split("=", 1)[1])
    elif _arg == "--config" and _i + 1 < len(sys.argv):
        os.environ.setdefault("RMT_CONFIG_FILE", sys.argv[_i + 1])
    elif _arg.startswith("--config="):
        os.environ.setdefault("RMT_CONFIG_FILE", _arg.split("=", 1)[1])

import httpx
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Form, HTTPException, Depends, Header, Query, Request, Response
from pydantic import BaseModel, Field
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from starlette.websockets import WebSocketState

import config
import models
import database
import rd_api
import scrapers
import torrentio
from paths import resource_path
from downloader import manager, sanitize_filename, delete_local_artifacts

# --- WebSocket & Update Logic ---
active_connections: List[WebSocket] = []
state_lock = asyncio.Lock()

STREAMABLE_TORRENT_EXTENSIONS = {
    ".avi", ".flv", ".m2ts", ".m4v", ".mkv", ".mov", ".mp4",
    ".mpg", ".mpeg", ".ts", ".webm", ".wmv", ".mp3", ".flac", ".m4a",
}

def _selected_torrent_files(info: Dict) -> List[Dict]:
    files = [file for file in (info.get("files") or []) if isinstance(file, dict)]
    has_selection = any("selected" in file for file in files)
    return [file for file in files if file.get("selected")] if has_selection else files


def torrent_files_are_individually_downloadable(info: Dict) -> bool:
    selected = _selected_torrent_files(info)
    return (
        info.get("status") == "downloaded"
        and bool(selected)
        and len(info.get("links") or []) == len(selected)
        and all(Path(str(file.get("path") or "")).suffix.lower() in STREAMABLE_TORRENT_EXTENSIONS for file in selected)
    )


def _torrent_file_is_streamable(info: Dict, file: Dict, selected_count: Optional[int] = None) -> bool:
    if selected_count is None:
        selected_count = len(_selected_torrent_files(info))
    return (
        info.get("status") == "downloaded"
        and len(info.get("links") or []) == selected_count
        and Path(str(file.get("path") or "")).suffix.lower() in STREAMABLE_TORRENT_EXTENSIONS
    )


def _resolve_torrent_file_link(info: Dict, file_id: int) -> Tuple[Dict, str]:
    links = [link.strip() for link in (info.get("links") or []) if isinstance(link, str) and link.strip()]
    selected_files = _selected_torrent_files(info)
    file_index = next((index for index, file in enumerate(selected_files) if file.get("id") == file_id), None)
    if file_index is None or file_index >= len(links):
        raise HTTPException(status_code=404, detail="Torrent file is not available for download")
    return selected_files[file_index], links[file_index]


async def _broadcast_message(message: Dict):
    # Keep broadcasts ordered per connection while sending to different clients
    # concurrently, so a slow client does not delay delivery to the others.
    async with state_lock:
        connections = [ws for ws in active_connections if ws.client_state == WebSocketState.CONNECTED]
        results = await asyncio.gather(*(ws.send_json(message) for ws in connections), return_exceptions=True)
        for ws, result in zip(connections, results):
            if isinstance(result, Exception) and ws in active_connections:
                active_connections.remove(ws)


async def broadcast_state_update():
    """Sends current state of all downloads to all connected clients."""
    if not active_connections:
        return
    tasks = database.get_all_tasks()
    await _broadcast_message({
        "type": "full_state",
        "downloads": {t.id: t.to_dict() for t in tasks}
    })


async def send_task_update(task: models.DownloadTask):
    """Callback for DownloadManager."""
    if not active_connections:
        return
    await _broadcast_message({"type": "update", "download": task.to_dict()})

# Set the callback in manager
manager.update_callback = send_task_update

STORAGE_CACHE_FILE = os.getenv("STORAGE_CACHE_FILE", str(config.DATA_DIR / "storage.json"))

def _load_storage_cache() -> Dict:
    try:
        with open(STORAGE_CACHE_FILE, encoding="utf-8") as file:
            value = json.load(file)
            return value if isinstance(value, dict) else {}
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return {}

def _save_storage_cache(cache: Dict) -> None:
    try:
        with open(STORAGE_CACHE_FILE, "w", encoding="utf-8") as file:
            json.dump(cache, file, indent=2)
    except OSError:
        logging.warning("Could not save storage metadata cache")

def _command(args: List[str]) -> str:
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=2, check=True).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def _format_filesystem(value: object) -> str:
    normalized = str(value or "Unknown").replace("Apple_", "").replace("_", " ").strip().lower()
    return {
        "apfs": "APFS",
        "hfs plus": "HFS+",
        "hfs": "HFS",
        "exfat": "exFAT",
        "ntfs": "NTFS",
        "fat32": "FAT32",
    }.get(normalized, normalized)


def _windows_volume(mountpoint: str) -> Tuple[str, str, str]:
    get_volume_information = ctypes.WinDLL("kernel32", use_last_error=True).GetVolumeInformationW
    get_volume_information.argtypes = [
        wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(wintypes.DWORD),
        ctypes.POINTER(wintypes.DWORD), wintypes.LPWSTR, wintypes.DWORD,
    ]
    get_volume_information.restype = wintypes.BOOL
    get_drive_type = ctypes.windll.kernel32.GetDriveTypeW
    get_drive_type.argtypes = [wintypes.LPCWSTR]
    get_drive_type.restype = wintypes.UINT
    volume_name = ctypes.create_unicode_buffer(261)
    filesystem = ctypes.create_unicode_buffer(32)
    serial, maximum_component, flags = wintypes.DWORD(), wintypes.DWORD(), wintypes.DWORD()
    try:
        available = get_volume_information(
            mountpoint, volume_name, len(volume_name), ctypes.byref(serial),
            ctypes.byref(maximum_component), ctypes.byref(flags), filesystem, len(filesystem)
        )
    except OSError:
        available = False
    drive_type = {
        2: "Removable", 3: "Fixed disk", 4: "Network", 5: "Optical", 6: "RAM disk"
    }.get(get_drive_type(mountpoint), "Local volume")
    if drive_type == "Fixed disk" and mountpoint[:1].isalpha():
        media_type = _command([
            "powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
            f"(Get-Partition -DriveLetter '{mountpoint[0]}' | Get-Disk).MediaType"
        ])
        if media_type in {"SSD", "HDD"}:
            drive_type = media_type
        else:
            drive_type = "Unknown"
    return volume_name.value or mountpoint, filesystem.value or "Unknown", drive_type

def _darwin_volume(mountpoint: str) -> Tuple[str, str, str]:
    info = {}
    try:
        data = subprocess.run(
            ["diskutil", "info", "-plist", mountpoint], capture_output=True, timeout=2, check=True
        ).stdout
    except (OSError, subprocess.SubprocessError):
        data = b""
    if data:
        import plistlib
        try:
            info = plistlib.loads(data)
        except (plistlib.InvalidFileException, ValueError):
            info = {}

    name = info.get("VolumeName") or info.get("MediaName") or mountpoint
    filesystem_value = (
        info.get("FileSystemType") or info.get("FilesystemType") or
        info.get("FileSystemPersonality") or info.get("FilesystemName") or
        info.get("Type") or info.get("Content")
    )
    drive_type = "SSD" if info.get("SolidState") else "HDD"
    if info.get("RemovableMedia"):
        drive_type = "Removable"

    if not filesystem_value:
        try:
            text_info = subprocess.run(
                ["diskutil", "info", mountpoint], capture_output=True, text=True,
                timeout=2, check=True
            ).stdout
        except (OSError, subprocess.SubprocessError):
            text_info = ""
        for line in text_info.splitlines():
            key, separator, value = line.partition(":")
            normalized_key = key.strip().lower()
            if not separator:
                continue
            if normalized_key in {"volume name", "device / media name"} and name == mountpoint:
                name = value.strip() or name
            if normalized_key in {
                "file system personality", "filesystem personality", "file system type",
                "filesystem type", "type (bundle)", "content",
            }:
                filesystem_value = value.strip()
                if filesystem_value:
                    break

    filesystem = _format_filesystem(filesystem_value)
    return name, filesystem, drive_type

def _linux_volume(mountpoint: str) -> Tuple[str, str, str]:
    mount_info = _command(["findmnt", "-no", "SOURCE,FSTYPE", mountpoint]).split(maxsplit=1)
    source = mount_info[0] if mount_info else ""
    filesystem = mount_info[1] if len(mount_info) > 1 else "Unknown"
    details = dict(re.findall(r'(\w+)="([^"]*)"', _command(["lsblk", "-P", "-n", "-o", "LABEL,MODEL,ROTA,RM,TYPE", source])))
    name = details.get("LABEL") or details.get("MODEL") or source or mountpoint
    if filesystem.lower() in {"cifs", "nfs", "nfs4", "smbfs"}:
        drive_type = "Network"
    elif details.get("TYPE") == "rom":
        drive_type = "Optical"
    elif details.get("RM") == "1":
        drive_type = "Removable"
    elif details.get("ROTA") == "0":
        drive_type = "SSD"
    elif details.get("ROTA") == "1":
        drive_type = "HDD"
    else:
        drive_type = "Local volume"
    return name, filesystem, drive_type

def volume_metadata(mountpoint: str) -> Tuple[str, str, str]:
    if os.name == "nt":
        return _windows_volume(mountpoint)
    if sys.platform == "darwin":
        return _darwin_volume(mountpoint)
    return _linux_volume(mountpoint)

def _mount_filesystems() -> Dict[str, str]:
    """Return mount types when the platform exposes them, without requiring extra packages."""
    if sys.platform == "darwin":
        mounts = {}
        for line in _command(["mount"]).splitlines():
            match = re.search(r" on (.+) \(([^,]+)(?:,|\))", line)
            if match:
                mounts[match.group(1)] = match.group(2).lower()
        return mounts
    if sys.platform.startswith("linux"):
        try:
            with open("/proc/self/mountinfo", encoding="utf-8") as file:
                lines = file.read().splitlines()
        except OSError:
            return {}
        mounts = {}
        for line in lines:
            before, separator, after = line.partition(" - ")
            fields, details = before.split(), after.split()
            if separator and len(fields) >= 5 and details:
                path = re.sub(r"\\([0-7]{3})", lambda match: chr(int(match.group(1), 8)), fields[4])
                mounts[path] = details[0].lower()
        return mounts
    return {}


def volume_mountpoints() -> List[str]:
    if os.name == "nt":
        drives = os.listdrives() if hasattr(os, "listdrives") else []
        get_drive_type = ctypes.windll.kernel32.GetDriveTypeW
        get_drive_type.argtypes = [wintypes.LPCWSTR]
        get_drive_type.restype = wintypes.UINT
        return [drive for drive in drives if get_drive_type(drive) not in {1, 6}]
    mountpoints = []
    for line in _command(["df", "-P", "-l"]).splitlines()[1:]:
        fields = line.split(maxsplit=5)
        if len(fields) == 6:
            mountpoints.append(fields[5])

    filesystem_types = _mount_filesystems()
    virtual_types = {
        "autofs", "devfs", "devicefs", "devtmpfs", "tmpfs", "ramfs", "squashfs",
        "proc", "sysfs", "cgroup", "cgroup2", "pstore", "debugfs", "tracefs",
        "securityfs", "configfs", "fusectl", "mqueue", "hugetlbfs", "nsfs",
    }
    mountpoints = [
        path for path in mountpoints
        if path == "/" or (
            filesystem_types.get(path) not in virtual_types
            and filesystem_types.get(path) not in {"overlay", "aufs"}
        )
    ]
    if sys.platform != "darwin":
        return mountpoints

    # APFS helper volumes share container accounting, while developer cryptex
    # images are system-managed mounts rather than storage destinations.
    auxiliary_prefixes = (
        "/System/Volumes/VM",
        "/System/Volumes/Preboot",
        "/System/Volumes/Update",
        "/System/Volumes/xarts",
        "/System/Volumes/iSCPreboot",
        "/System/Volumes/Hardware",
        "/private/var/run/com.apple.security.cryptexd/mnt/",
    )
    unique = []
    seen_usage = set()
    for mountpoint in mountpoints:
        if mountpoint == "/System/Developer" or mountpoint.startswith(auxiliary_prefixes):
            continue
        try:
            usage = shutil.disk_usage(mountpoint)
            usage_key = (usage.total, usage.used, usage.free)
        except OSError:
            continue
        if usage_key in seen_usage:
            continue
        seen_usage.add(usage_key)
        unique.append(mountpoint)
    return unique

class SettingsUpdate(BaseModel):
    rd_api_key: Optional[str] = Field(default=None, max_length=256)
    app_password: Optional[str] = Field(default=None, max_length=256)
    download_folder: Optional[str] = Field(default=None, max_length=1024)
    max_concurrent_downloads: Optional[int] = Field(default=None, ge=1, le=20)
    webhook_url: Optional[str] = Field(default=None, max_length=2048)
    webhook_token: Optional[str] = Field(default=None, max_length=512)
    webhook_events: Optional[List[str]] = Field(default=None, max_length=len(config.WEBHOOK_EVENT_NAMES))
    prowlarr_url: Optional[str] = Field(default=None, max_length=2048)
    prowlarr_api_key: Optional[str] = Field(default=None, max_length=256)
    prowlarr_result_limit: Optional[int] = Field(default=None, ge=1, le=500)
    torrentio_url: Optional[str] = Field(default=None, max_length=2048)
    torrentio_filter: Optional[str] = Field(default=None, max_length=2048)


class LoginRequest(BaseModel):
    password: str = Field(min_length=1, max_length=256)


class FileSelection(BaseModel):
    file_ids: List[int] = Field(min_length=1, max_length=10000)


class DownloadCreate(BaseModel):
    link: str = Field(min_length=1, max_length=16384, description="HTTP(S) URL or magnet link")
    download_folder: Optional[str] = Field(default=None, max_length=1024, description="Destination folder on the server")
    source: Literal["auto", "rd", "http"] = Field(default="auto", description="How to handle HTTP(S) links")


class DiscoveryDownload(BaseModel):
    info_hash: str = Field(pattern=r"^[0-9a-fA-F]{40}$")
    download_folder: Optional[str] = Field(default=None, max_length=1024)


AUTH_COOKIE = "rmt_session"
SESSION_TTL = 60 * 60 * 24 * 30
sessions: Dict[str, float] = {}


def _sessions_file() -> Path:
    return config.DATA_DIR / "sessions.json"


def _load_sessions() -> None:
    try:
        with open(_sessions_file(), encoding="utf-8") as file:
            data = json.load(file)
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return
    now = time.time()
    if isinstance(data, dict):
        for token, expiry in data.items():
            try:
                if float(expiry) > now:
                    sessions[str(token)] = float(expiry)
            except (TypeError, ValueError):
                continue


def _save_sessions() -> None:
    try:
        path = _sessions_file()
        path.parent.mkdir(parents=True, exist_ok=True)
        now = time.time()
        live = {token: expiry for token, expiry in sessions.items() if expiry > now}
        with open(path, "w", encoding="utf-8") as file:
            json.dump(live, file, indent=2)
    except OSError:
        logging.warning("Could not persist sessions")


def _api_keys() -> List[str]:
    keys = []
    if config.API_KEY:
        keys.append(config.API_KEY)
    extra = os.getenv("RMT_API_TOKENS", "")
    keys.extend(k.strip() for k in extra.split(",") if k.strip())
    return keys


# --- Auth Dependency ---
async def verify_api_key(request: Request, x_api_key: Optional[str] = Header(None)):
    """Authenticate browser sessions, while retaining legacy API-key clients."""
    if not config.APP_PASSWORD:
        return
    session = request.cookies.get(AUTH_COOKIE)
    now = time.time()
    if session and sessions.get(session, 0) > now:
        return
    if session:
        sessions.pop(session, None)
        _save_sessions()
    if x_api_key and x_api_key in _api_keys():
        return
    raise HTTPException(status_code=401, detail="Authentication required")

# --- Lifespan ---
@asynccontextmanager
async def lifespan(app: FastAPI):
    # Init DB
    database.create_db_and_tables()
    _load_sessions()

    # Init HTTPX client for RD API
    rd_api.http_client = httpx.AsyncClient(follow_redirects=True, timeout=rd_api.HTTPX_TIMEOUT)
    logging.info("Connected to Real-Debrid API client.")

    # Load and resume tasks
    saved_tasks = database.get_all_tasks()
    for task in saved_tasks:
        # Re-register and possibly resume
        manager.tasks[task.id] = task
        manager.runtime_states[task.id] = models.RuntimeState()
        manager.runtime_states[task.id].local_download_started = task.status in ("paused", "downloading")
        manager.runtime_states[task.id].resume_requested = task.status == "downloading"

        # Versions before shutdown-safe lifecycle handling incorrectly persisted
        # active downloads as cancelled with no reason. Recover those legacy rows;
        # new user cancellations carry an explicit reason and remain cancelled.
        if task.status == "cancelled" and task.error_message in {
            None,
            "Cancellation requested.",
            "Monitoring cancelled by request.",
            "Cancelled during unrestriction.",
        }:
            task.status = "pending"
            database.save_task(task)

        if task.status in ["pending", "downloading", "unrestricting", "processing_torrent", "rd_downloading", "waiting_rd", "starting", "selecting_files"]:
            # If it was interrupted, we might want to restart/resume
            # For now, let's just make it possible to restart manually or resume if simple
            # Actually, let's mark it as pending and start if it was active
            logging.info(f"Resuming task {task.id} ({task.name})")
            await manager.start_task(task.id)

    yield

    # Shutdown
    logging.info("Shutting down...")
    # Stop workers before closing the shared HTTP client. Their persisted state
    # remains resumable on the next start instead of becoming "cancelled".
    for task_id in list(manager.runtime_states.keys()):
        await manager.stop_task(task_id)
    if rd_api.http_client:
        await rd_api.http_client.aclose()

app = FastAPI(title="Real-Debrid Downloader", lifespan=lifespan)
_STATIC_DIR = resource_path("static")
if _STATIC_DIR.is_dir():
    if (_STATIC_DIR / "_app").is_dir():
        app.mount("/_app", StaticFiles(directory=str(_STATIC_DIR / "_app")), name="svelte-app")
    app.mount("/static", StaticFiles(directory=str(_STATIC_DIR)), name="static")
# --- Routes ---

@app.get("/", response_class=HTMLResponse)
async def read_root():
    return FileResponse(str(_STATIC_DIR / "index.html"))


@app.post("/api/auth/login")
async def login(credentials: LoginRequest, request: Request, response: Response):
    if not config.APP_PASSWORD:
        return {"authenticated": True, "auth_configured": False}
    if not secrets.compare_digest(credentials.password, config.APP_PASSWORD):
        raise HTTPException(status_code=401, detail="Invalid password")
    token = secrets.token_urlsafe(32)
    sessions[token] = time.time() + SESSION_TTL
    _save_sessions()
    response.set_cookie(AUTH_COOKIE, token, max_age=SESSION_TTL, httponly=True, samesite="lax", secure=request.url.scheme == "https")
    return {"authenticated": True, "auth_configured": True}


@app.post("/api/auth/logout")
async def logout(request: Request, response: Response):
    sessions.pop(request.cookies.get(AUTH_COOKIE), None)
    _save_sessions()
    response.delete_cookie(AUTH_COOKIE)
    return {"authenticated": False}


@app.get("/api/auth/session")
async def auth_session(request: Request):
    if not config.APP_PASSWORD:
        return {"authenticated": True, "auth_configured": False}
    token = request.cookies.get(AUTH_COOKIE)
    authenticated = bool(token and sessions.get(token, 0) > time.time())
    return {"authenticated": authenticated, "auth_configured": True}


@app.get("/api/health")
async def health():
    try:
        database.get_all_tasks()
        disk = shutil.disk_usage(os.path.expanduser(config.DOWNLOAD_FOLDER))
        return {"status": "ok", "database": "ok", "download_folder": "ok", "free_bytes": disk.free}
    except OSError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.get("/api/ready")
async def ready():
    """Readiness for load balancers / autostart: DB readable + folder writable."""
    try:
        database.get_all_tasks()
        folder = os.path.expanduser(config.DOWNLOAD_FOLDER)
        os.makedirs(folder, exist_ok=True)
        probe = os.path.join(folder, ".writetest")
        with open(probe, "w", encoding="utf-8") as handle:
            handle.write("ok")
        os.remove(probe)
        disk = shutil.disk_usage(folder)
        return {"status": "ready", "free_bytes": disk.free, "version": config.APP_VERSION}
    except OSError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.get("/metrics")
async def metrics():
    """Minimal Prometheus exposition (no auth: safe counters only, no filenames)."""
    tasks = database.get_all_tasks()
    by_status: Dict[str, int] = {}
    for task in tasks:
        by_status[task.status] = by_status.get(task.status, 0) + 1
    try:
        free_bytes = shutil.disk_usage(os.path.expanduser(config.DOWNLOAD_FOLDER)).free
    except OSError:
        free_bytes = -1
    lines = [
        "# HELP rmt_downloads_total Downloads by status.",
        "# TYPE rmt_downloads_total gauge",
    ]
    for status_name in sorted(by_status):
        lines.append(f'rmt_downloads_total{{status="{status_name}"}} {by_status[status_name]}')
    lines += [
        "# HELP rmt_download_folder_free_bytes Free bytes in download folder.",
        "# TYPE rmt_download_folder_free_bytes gauge",
        f"rmt_download_folder_free_bytes {free_bytes}",
        "# HELP rmt_version_info App version (value always 1).",
        "# TYPE rmt_version_info gauge",
        f'rmt_version_info{{version="{config.APP_VERSION}"}} 1',
    ]
    return Response(content="\n".join(lines) + "\n", media_type="text/plain; version=0.0.4")


class TestWebhookRequest(BaseModel):
    url: Optional[str] = Field(default=None, max_length=2048)


async def _deliver_test_webhook(url: str) -> None:
    """POST a canned completed-download payload, raising HTTPException on failure."""
    import httpx as _httpx

    url = (url or "").strip()
    if not url:
        raise HTTPException(status_code=400, detail="Enter a webhook URL first")
    if not re.match(r"^https?://.+", url, re.IGNORECASE):
        raise HTTPException(status_code=400, detail="Webhook URL must use HTTP or HTTPS")
    body = {
        "event": "download.completed",
        "download_id": "test",
        "name": "webhook-test.zip",
        "status": None,
        "progress": None,
        "size_mb": 1.0,
        "output_path": os.path.join(os.path.expanduser(config.DOWNLOAD_FOLDER), "webhook-test.zip"),
    }
    headers = {"Content-Type": "application/json"}
    if config.WEBHOOK_TOKEN:
        headers["Authorization"] = f"Bearer {config.WEBHOOK_TOKEN}"
    try:
        async with _httpx.AsyncClient(timeout=10.0) as client:
            response = await client.post(url, json=body, headers=headers)
            response.raise_for_status()
    except _httpx.HTTPError as exc:
            raise HTTPException(status_code=502, detail=f"Webhook test failed: {exc}") from exc


async def _validate_setup_webhook_destination(url: str) -> None:
    """Reject pre-auth setup webhook targets that resolve to local networks.

    This check is intentionally pre-auth only: anyone can reach the setup
    endpoint before a household password exists, so it must not become a
    blind SSRF proxy. Authenticated settings/test-webhook paths are
    deliberately permissive (homelab webhooks routinely target LAN hosts
    such as 192.168.x.x or localhost ntfy/Prowlarr instances); callers there
    are already trusted with full settings write. Best effort only: DNS
    results may change between check time and request time (TOCTOU).
    """
    from urllib.parse import urlparse

    parsed = urlparse(url)
    hostname = parsed.hostname
    if not hostname:
        raise HTTPException(status_code=400, detail="Webhook URL must include a hostname")
    try:
        port = parsed.port or (443 if parsed.scheme.lower() == "https" else 80)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Webhook URL has an invalid port") from exc

    def is_public(address: str) -> bool:
        ip = ipaddress.ip_address(address)
        return not (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_unspecified)

    try:
        direct_ip = ipaddress.ip_address(hostname)
    except ValueError:
        direct_ip = None
    if direct_ip is not None:
        if not is_public(str(direct_ip)):
            raise HTTPException(status_code=400, detail="Webhook URL must target a public host")
        return

    try:
        addresses = await asyncio.to_thread(
            socket.getaddrinfo, hostname, port, type=socket.SOCK_STREAM
        )
    except socket.gaierror:
        # Let the HTTP request return the useful connection error for names that
        # are not resolvable in the server's current DNS environment.
        return
    if not addresses or any(not is_public(item[4][0]) for item in addresses):
        raise HTTPException(status_code=400, detail="Webhook URL must target a public host")


@app.post("/api/settings/test-webhook")
async def test_webhook(payload: TestWebhookRequest, auth=Depends(verify_api_key)):
    """Send a test `download.completed`-shaped payload without starting a download.

    No SSRF destination check here by design: the caller is authenticated
    (trusted household) and homelab targets are commonly private/LAN.
    See _validate_setup_webhook_destination for the pre-auth rationale.
    """
    url = (payload.url or config.WEBHOOK_URL or "").strip()
    if not url:
        raise HTTPException(status_code=400, detail="No webhook URL configured")
    await _deliver_test_webhook(url)
    return {"success": True}


class RdKeyCheck(BaseModel):
    rd_api_key: str = ""


@app.post("/api/setup/check-rd")
async def setup_check_rd(payload: RdKeyCheck):
    """Validate a Real-Debrid key during first-run setup without saving it."""
    if config.is_configured():
        raise HTTPException(status_code=409, detail="Already configured")
    result = await rd_api.validate_token(payload.rd_api_key.strip())
    if "error" in result:
        status_code = 401 if result.get("status_code") == 401 else 502
        raise HTTPException(status_code=status_code, detail=str(result["error"]))
    return {
        "username": result.get("username"),
        "type": result.get("type"),
        "expiration": result.get("expiration"),
        "points": result.get("points"),
    }


@app.post("/api/setup/test-webhook")
async def setup_test_webhook(payload: TestWebhookRequest):
    """Try a webhook URL during first-run setup without saving it."""
    if config.is_configured():
        raise HTTPException(status_code=409, detail="Already configured")
    url = (payload.url or "").strip()
    await _validate_setup_webhook_destination(url)
    await _deliver_test_webhook(url)
    return {"success": True}


class BulkAction(BaseModel):
    action: str = Field(pattern=r"^(pause|resume|cancel|retry)$")
    ids: Optional[List[str]] = Field(default=None, max_length=1000)


@app.post("/api/downloads/bulk-action")
async def bulk_action(payload: BulkAction, auth=Depends(verify_api_key)):
    """Pause / resume / cancel / retry many downloads at once (ids omitted = all active)."""
    tasks = database.get_all_tasks()
    if payload.ids:
        wanted = set(payload.ids)
        tasks = [t for t in tasks if t.id in wanted]
    elif payload.action in ("pause", "cancel"):
        active = {"pending", "starting", "unrestricting", "downloading", "processing_torrent",
                  "waiting_rd", "rd_downloading", "selecting_files", "paused"}
        tasks = [t for t in tasks if t.status in active and (payload.action != "pause" or t.status != "paused")]
    elif payload.action in ("resume", "retry"):
        tasks = [t for t in tasks if t.status in ("paused", "failed", "rd_error", "cancelled")]
    handled = 0
    for task in tasks:
        if not manager.get_task(task.id):
            manager.tasks[task.id] = task
            manager.runtime_states[task.id] = models.RuntimeState()
        try:
            if payload.action == "pause":
                await manager.pause_task(task.id)
            elif payload.action == "resume":
                await manager.resume_task(task.id)
            elif payload.action == "cancel":
                await manager.cancel_task(task.id)
            elif payload.action == "retry":
                # Retry reuses resume path for terminal states.
                await manager.resume_task(task.id)
            handled += 1
        except Exception:
            logging.exception("Bulk %s failed for %s", payload.action, task.id)
    await broadcast_state_update()
    return {"action": payload.action, "handled": handled}


@app.delete("/api/downloads/completed")
async def bulk_clear_completed(auth=Depends(verify_api_key)):
    """Remove all completed/failed/cancelled rows (local files kept)."""
    removed = 0
    for task in database.get_all_tasks():
        if task.status in ("completed", "added_to_rd", "failed", "rd_error", "cancelled"):
            await manager.cancel_task(task.id)
            if database.delete_task_db(task.id):
                manager.tasks.pop(task.id, None)
                manager.runtime_states.pop(task.id, None)
                removed += 1
    await broadcast_state_update()
    return {"removed": removed}


HISTORY_STATUSES = {"completed", "added_to_rd", "failed", "rd_error", "cancelled"}


@app.delete("/api/downloads/history")
async def clear_download_history(
    from_time: Optional[float] = Query(default=None, ge=0),
    to_time: Optional[float] = Query(default=None, ge=0),
    auth=Depends(verify_api_key),
):
    """Remove terminal download records, optionally limited to a time range."""
    if from_time is not None and to_time is not None and from_time > to_time:
        raise HTTPException(status_code=400, detail="Start date must be before end date")
    removed = 0
    for task in database.get_all_tasks():
        if task.status not in HISTORY_STATUSES:
            continue
        if from_time is not None and task.added_time < from_time:
            continue
        if to_time is not None and task.added_time >= to_time:
            continue
        await manager.cancel_task(task.id)
        if database.delete_task_db(task.id):
            manager.tasks.pop(task.id, None)
            manager.runtime_states.pop(task.id, None)
            removed += 1
    await broadcast_state_update()
    return {"removed": removed}


@app.delete("/api/downloads/history/{download_id}")
async def delete_history_item(download_id: str, auth=Depends(verify_api_key)):
    task = database.get_task(download_id)
    if not task or task.status not in HISTORY_STATUSES:
        raise HTTPException(status_code=404, detail="History item not found")
    await manager.cancel_task(download_id)
    if database.delete_task_db(download_id):
        manager.tasks.pop(download_id, None)
        manager.runtime_states.pop(download_id, None)
        await broadcast_state_update()
        return {"success": True}
    raise HTTPException(status_code=404, detail="History item not found")


@app.get("/api/version")
async def version():
    return {"version": config.APP_VERSION, "data_dir": str(config.DATA_DIR)}


class SetupRequest(BaseModel):
    rd_api_key: str = Field(min_length=1, max_length=256)
    download_folder: Optional[str] = Field(default=None, max_length=1024)
    max_concurrent_downloads: Optional[int] = Field(default=None, ge=1, le=20)
    app_password: Optional[str] = Field(default=None, max_length=256)
    webhook_url: Optional[str] = Field(default=None, max_length=2048)
    prowlarr_url: Optional[str] = Field(default=None, max_length=2048)
    prowlarr_api_key: Optional[str] = Field(default=None, max_length=256)
    torrentio_url: Optional[str] = Field(default=None, max_length=2048)
    torrentio_filter: Optional[str] = Field(default=None, max_length=2048)


@app.get("/api/setup/status")
async def setup_status():
    return {
        "setup_required": not config.is_configured(),
        "default_download_folder": config.DOWNLOAD_FOLDER,
        "default_max_concurrent_downloads": config.MAX_CONCURRENT_DOWNLOADS,
        "version": config.APP_VERSION,
    }


@app.post("/api/setup")
async def setup(payload: SetupRequest):
    if config.is_configured():
        raise HTTPException(status_code=409, detail="Already configured")
    try:
        result = config.update_settings(
            rd_api_key=payload.rd_api_key.strip(),
            download_folder=payload.download_folder,
            max_concurrent_downloads=payload.max_concurrent_downloads,
            app_password=payload.app_password,
            webhook_url=payload.webhook_url,
            prowlarr_url=payload.prowlarr_url,
            prowlarr_api_key=payload.prowlarr_api_key,
            torrentio_url=payload.torrentio_url,
            torrentio_filter=payload.torrentio_filter,
        )
        return result
    except (ValueError, OSError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

@app.get("/api/status")
async def status(auth=Depends(verify_api_key)):
    tasks = database.get_all_tasks()
    return {
        "type": "full_state",
        "downloads": {task.id: task.to_dict() for task in tasks},
    }

@app.get("/api/account/info")
async def get_account_overall(auth=Depends(verify_api_key)):
    user_info = await rd_api.rd_request("/user")
    traffic_info = await rd_api.rd_request("/traffic")
    return {"user": user_info, "traffic": traffic_info}

@app.get("/api/folders")
def browse_folders(path: Optional[str] = Query(default=None, max_length=1024), auth=Depends(verify_api_key)):
    """List directories visible to the service for choosing a download folder."""
    if path is not None and "\x00" in path:
        raise HTTPException(status_code=400, detail="Invalid folder path")
    folder = os.path.abspath(os.path.expanduser(path or config.DOWNLOAD_FOLDER))
    try:
        with os.scandir(folder) as entries:
            directories = []
            for entry in entries:
                try:
                    if entry.is_dir():
                        directories.append({"name": entry.name, "path": entry.path})
                except OSError:
                    continue
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Folder not found")
    except NotADirectoryError:
        raise HTTPException(status_code=400, detail="Path is not a folder")
    except PermissionError:
        raise HTTPException(status_code=403, detail="Permission denied reading folder")
    except OSError:
        raise HTTPException(status_code=400, detail="Unable to read folder")
    directories.sort(key=lambda entry: entry["name"].casefold())
    parent = os.path.dirname(folder)
    roots = [os.path.abspath(os.sep)]
    if os.name == "nt":
        mask = ctypes.windll.kernel32.GetLogicalDrives()
        roots = [f"{chr(65 + i)}:\\" for i in range(26) if mask & (1 << i)]
    return {"path": folder, "parent": parent if parent != folder else None,
            "directories": directories, "roots": roots}


@app.get("/api/settings")
async def get_settings(auth=Depends(verify_api_key)):
    return config.public_settings()


def _require_rd_configured():
    if not config.is_configured():
        raise HTTPException(
            status_code=503,
            detail="Real-Debrid API key not configured. Complete setup via POST /api/setup or the Settings panel.",
        )


async def _enqueue_magnet(link: str, download_to_server: bool, download_folder: Optional[str] = None):
    _require_rd_configured()
    task_id = str(uuid.uuid4())
    task = models.DownloadTask(
        id=task_id,
        type="magnet",
        original_link=link,
        status="pending",
        download_to_server=download_to_server,
        download_folder=download_folder,
    )
    rd_id = await rd_api.add_magnet(link)
    if not rd_id:
        rd_error = rd_api.last_error or {}
        error = str(rd_error.get("error", "Failed to add magnet to Real-Debrid"))
        error = error.replace("RD Error:", "").split("(Code:")[0].strip().replace("_", " ").capitalize()
        code = rd_error.get("error_code")
        raise HTTPException(status_code=400, detail=f"{error} (RD error code {code})" if code else error)
    task.rd_id = rd_id
    task.status = "starting"
    try:
        info = await rd_api.get_torrent_info(rd_id)
    except Exception:
        cleaned = False
        try:
            cleaned = await rd_api.delete_torrent(rd_id)
        except Exception:
            logging.exception("Could not clean up Real-Debrid torrent %s after metadata lookup failed", rd_id)
        else:
            cleaned = bool(cleaned)
        if not cleaned:
            logging.warning("Could not clean up Real-Debrid torrent %s after metadata lookup failed", rd_id)
        raise
    if rd_api.is_infringing(info):
        cleaned = await rd_api.delete_torrent(rd_id)
        detail = "Real-Debrid rejected this torrent as an infringing file."
        if not cleaned:
            detail += " RMT could not remove the remote torrent automatically."
        raise HTTPException(status_code=400, detail=detail)
    if isinstance(info, dict) and info.get("status") == "waiting_files_selection":
        task.name = info.get("filename", task.name)
        task.rd_status = info.get("status")
        task.rd_total_size_bytes = info.get("bytes", 0)
        task.files_json = [
            {"id": file.get("id"), "name": file.get("path"), "size": file.get("bytes"),
             "selected": file.get("selected", 0)}
            for file in (info.get("files") or []) if isinstance(file, dict)
        ]
        task.total_size_mb = sum((file.get("size") or 0) for file in task.files_json) / (1024 * 1024)
        task.status = "selecting_files"
    await manager.register_task(task)
    if task.status != "selecting_files":
        await manager.start_task(task_id)
    return {"status": "accepted", "id": task_id, "rd_id": rd_id}


@app.get("/api/discover/search")
async def discover_titles(q: str = Query(..., min_length=2, max_length=100), type: Optional[str] = Query(default=None), auth=Depends(verify_api_key)):
    if len(q.strip()) < 2:
        raise HTTPException(status_code=400, detail="Search must contain at least 2 characters")
    if type not in {None, "movie", "series"}:
        raise HTTPException(status_code=400, detail="Type must be movie or series")
    try:
        return {"titles": await torrentio.search_titles(q.strip(), media_type=type)}
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.get("/api/discover/{media_type}/{imdb_id}/details")
async def discover_details(
    media_type: str,
    imdb_id: str,
    auth=Depends(verify_api_key),
):
    if media_type not in {"movie", "series"}:
        raise HTTPException(status_code=400, detail="Media type must be movie or series")
    if not re.fullmatch(r"tt\d+", imdb_id):
        raise HTTPException(status_code=400, detail="A valid IMDb ID is required")
    try:
        return await torrentio.get_title_details(media_type, imdb_id)
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.get("/api/discover/{media_type}/{imdb_id}")
async def discover(
    media_type: str,
    imdb_id: str,
    season: Optional[int] = Query(default=None, ge=1, le=1000),
    episode: Optional[int] = Query(default=None, ge=1, le=1000),
    title: Optional[str] = Query(default=None, min_length=1, max_length=200),
    year: Optional[str] = Query(default=None, pattern=r"^\d{4}$"),
    limit: Optional[int] = Query(default=None, ge=1, le=500),
    source: Optional[str] = Query(default=None),
    auth=Depends(verify_api_key),
):
    if media_type not in {"movie", "series"}:
        raise HTTPException(status_code=400, detail="Media type must be movie or series")
    if not re.fullmatch(r"tt\d+", imdb_id):
        raise HTTPException(status_code=400, detail="A valid IMDb ID is required")
    if episode is not None and season is None:
        raise HTTPException(status_code=400, detail="Episode requires a season")
    if source and source not in scrapers.sources():
        raise HTTPException(status_code=400, detail="Unknown scraper source")
    try:
        releases = await scrapers.search(media_type, imdb_id, season=season, episode=episode, title=title, year=year, limit=limit, source=source)
        return {"media_type": media_type, "imdb_id": imdb_id, "season": season, "episode": episode,
                "sources": sorted({name for release in releases for name in release.get("sources", [])}),
                "has_more": releases.has_more,
                "releases": releases}
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.post("/api/discover/download", status_code=202)
async def download_discovered(request: DiscoveryDownload, auth=Depends(verify_api_key)):
    return await add_new_download(link=f"magnet:?xt=urn:btih:{request.info_hash}", download_folder=request.download_folder, auth=auth)


@app.post("/api/discover/add-to-rd", status_code=202)
async def add_discovered_to_rd(request: DiscoveryDownload, auth=Depends(verify_api_key)):
    return await _enqueue_magnet(f"magnet:?xt=urn:btih:{request.info_hash}", download_to_server=False)

@app.get("/api/rd/torrents")
async def list_rd_torrents(
    limit: int = Query(default=50, ge=1, le=5000),
    page: int = Query(default=1, ge=1),
    filter: Optional[str] = Query(default=None, pattern="^active$"),
    auth=Depends(verify_api_key),
):
    # Real-Debrid exposes no total count, so fetch one extra item to know
    # whether another page exists.
    fetch_limit = limit + 1 if limit < 5000 else limit
    result = await rd_api.list_torrents(limit=fetch_limit, page=page, torrent_filter=filter)
    if isinstance(result, dict) and "error" in result:
        raise HTTPException(status_code=502, detail=str(result.get("error", "Real-Debrid request failed")))
    items = result if isinstance(result, list) else []
    if fetch_limit == limit + 1:
        has_more = len(items) > limit
    else:
        has_more = len(items) >= limit
    page_items = items[:limit]
    # Real-Debrid does not expose a total while more pages remain. Keep the
    # metadata honest: totals are available on the last page, while the
    # returned count and both pagination aliases are always scoped to the
    # requested filter.
    total = len(page_items) if not has_more else None
    page_count = page if not has_more else None
    return {
        "torrents": page_items,
        "page": page,
        "limit": limit,
        "returned_count": len(page_items),
        "total": total,
        "page_count": page_count,
        "has_more": has_more,
        "has_next": has_more,
    }

@app.get("/api/rd/torrents/{torrent_id}")
async def get_rd_torrent(torrent_id: str, auth=Depends(verify_api_key)):
    info = await rd_api.get_torrent_info(torrent_id)
    if isinstance(info, list):
        info = info[0] if info else {}
    if not isinstance(info, dict) or ("error" in info and "id" not in info):
        status_code = 404 if isinstance(info, dict) and info.get("status_code") == 404 else 502
        detail = str(info.get("error", "Real-Debrid request failed")) if isinstance(info, dict) else "Real-Debrid request failed"
        raise HTTPException(status_code=status_code, detail=detail)
    files = _selected_torrent_files(info)
    return {
        "files": [
                {**{key: file[key] for key in ("id", "path", "bytes", "selected", "status") if key in file},
                 "individually_downloadable": _torrent_file_is_streamable(info, file, len(files))}
                for file in files
            ]
    }

def _download_folder(value: Optional[str]) -> Optional[str]:
    value = value.strip() if value else None
    if value:
        if len(value) > 1024 or "\x00" in value:
            raise HTTPException(status_code=400, detail="Invalid download folder")
        return os.path.abspath(os.path.expanduser(value))
    return None


@app.post("/api/rd/torrents/{torrent_id}/files/{file_id}/download", status_code=202)
async def download_rd_torrent_file(torrent_id: str, file_id: int, download_folder: Optional[str] = None, auth=Depends(verify_api_key)):
    info = await rd_api.get_torrent_info(torrent_id)
    if isinstance(info, list):
        info = info[0] if info else {}
    if not isinstance(info, dict) or ("error" in info and "id" not in info):
        status_code = 404 if isinstance(info, dict) and info.get("status_code") == 404 else 502
        detail = str(info.get("error", "Real-Debrid request failed")) if isinstance(info, dict) else "Real-Debrid request failed"
        raise HTTPException(status_code=status_code, detail=detail)
    if info.get("status") != "downloaded":
        raise HTTPException(status_code=409, detail="Torrent is not downloaded on Real-Debrid yet")
    selected_file, link = _resolve_torrent_file_link(info, file_id)
    if not torrent_files_are_individually_downloadable(info):
        raise HTTPException(status_code=409, detail="Real-Debrid returned an archive for this torrent selection")
    file_path = str(selected_file.get("path") or "")

    task_id = str(uuid.uuid4())
    task = models.DownloadTask(
        id=task_id,
        type="direct",
        original_link=link,
        name=file_path or f"torrent_{torrent_id}_file_{file_id}",
        download_folder=_download_folder(download_folder),
        status="pending",
    )
    await manager.register_task(task)
    await manager.start_task(task_id)
    return {"added": 1, "ids": [task_id]}

@app.get("/api/rd/torrents/{torrent_id}/files/{file_id}/streaming")
async def get_rd_torrent_file_streaming(torrent_id: str, file_id: int, auth=Depends(verify_api_key)):
    """Return API-backed streaming links for one torrent file.

    Unrestricts the torrent's host link and returns the corresponding
    Real-Debrid streaming-page URL plus track metadata.
    """
    info = await rd_api.get_torrent_info(torrent_id)
    if isinstance(info, list):
        info = info[0] if info else {}
    if not isinstance(info, dict) or ("error" in info and "id" not in info):
        status_code = 404 if isinstance(info, dict) and info.get("status_code") == 404 else 502
        detail = str(info.get("error", "Real-Debrid request failed")) if isinstance(info, dict) else "Real-Debrid request failed"
        raise HTTPException(status_code=status_code, detail=detail)
    if info.get("status") != "downloaded":
        raise HTTPException(status_code=409, detail="Torrent is not downloaded on Real-Debrid yet")
    selected_file, link = _resolve_torrent_file_link(info, file_id)
    if not _torrent_file_is_streamable(info, selected_file):
        raise HTTPException(status_code=409, detail="Real-Debrid did not return an individual playable file link")
    filename = str(selected_file.get("path") or "") or f"torrent_{torrent_id}_file_{file_id}"

    unrestricted = await rd_api.unrestrict_link(link)
    if not isinstance(unrestricted, dict) or "download" not in unrestricted:
        detail = str(unrestricted.get("error", "Real-Debrid request failed")) if isinstance(unrestricted, dict) else "Real-Debrid request failed"
        raise HTTPException(status_code=502, detail=detail)
    if unrestricted.get("streamable") not in (1, True):
        return {"streamable": False, "file_id": file_id, "filename": filename}
    unrestrict_id = unrestricted.get("id")
    if not unrestrict_id:
        return {"streamable": False, "file_id": file_id, "filename": filename}
    media_infos = await rd_api.get_streaming_media_infos(str(unrestrict_id))
    media_info_links = media_infos if isinstance(media_infos, dict) and "error" not in media_infos else {}
    return {
        "streamable": True,
        "file_id": file_id,
        "filename": filename,
        "streaming_url": f"https://real-debrid.com/streaming-{unrestrict_id}",
        "media_infos": media_info_links,
    }

@app.get("/api/storage")
async def get_storage(refresh: bool = False, auth=Depends(verify_api_key)):
    volumes = []
    seen = set()
    cache = _load_storage_cache()
    cache_changed = False
    mountpoints = volume_mountpoints()
    for mountpoint in mountpoints:
        if not mountpoint or mountpoint in seen:
            continue
        try:
            usage = shutil.disk_usage(mountpoint)
        except OSError:
            continue
        seen.add(mountpoint)
        metadata = cache.get(mountpoint, {})
        cached_filesystem = str(metadata.get("filesystem", "")).strip().lower()
        if refresh or mountpoint not in cache or cached_filesystem in {"", "unknown", "n/a"}:
            name, filesystem, drive_type = volume_metadata(mountpoint)
            cache[mountpoint] = {"name": name, "filesystem": filesystem, "type": drive_type}
            cache_changed = True
        else:
            name = metadata.get("name", mountpoint)
            filesystem = _format_filesystem(metadata.get("filesystem", "Unknown"))
            drive_type = metadata.get("type", "Local volume")
        volumes.append({
            "path": mountpoint,
            "name": name,
            "filesystem": filesystem,
            "type": drive_type,
            "total_bytes": usage.total,
            "used_bytes": usage.used,
            "free_bytes": usage.free,
            "used_percent": round(usage.used / usage.total * 100, 1) if usage.total else 0,
        })
    if cache_changed:
        _save_storage_cache(cache)
    if not volumes:
        raise HTTPException(status_code=503, detail="No readable storage volumes found")
    total = sum(volume["total_bytes"] for volume in volumes)
    used = sum(volume["used_bytes"] for volume in volumes)
    free = sum(volume["free_bytes"] for volume in volumes)
    return {
        "total_bytes": total,
        "used_bytes": used,
        "free_bytes": free,
        "used_percent": round(used / total * 100, 1) if total else 0,
        "volumes": volumes,
    }

@app.put("/api/settings")
async def update_settings(settings: SettingsUpdate, auth=Depends(verify_api_key)):
    try:
        result = config.update_settings(
            rd_api_key=settings.rd_api_key,
            app_password=settings.app_password,
            download_folder=settings.download_folder,
            max_concurrent_downloads=settings.max_concurrent_downloads,
            webhook_url=settings.webhook_url,
            webhook_token=settings.webhook_token,
            webhook_events=settings.webhook_events,
            prowlarr_url=settings.prowlarr_url,
            prowlarr_api_key=settings.prowlarr_api_key,
            prowlarr_result_limit=settings.prowlarr_result_limit,
            torrentio_url=settings.torrentio_url,
            torrentio_filter=settings.torrentio_filter,
        )
        if settings.max_concurrent_downloads is not None:
            manager.update_concurrency(result["max_concurrent_downloads"])
        return result
    except (ValueError, OSError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

@app.post("/api/download", status_code=202)
async def add_new_download(link: str = Form(...), download_folder: Optional[str] = Form(default=None, max_length=1024), auth=Depends(verify_api_key), source: Annotated[Literal["auto", "rd", "http"], Form()] = "auto"):
    link = link.strip()
    if not link:
        raise HTTPException(status_code=400, detail="Link cannot be empty")

    if not re.match(r"^(magnet:\?.+|https?://.+)$", link, re.IGNORECASE):
        raise HTTPException(status_code=400, detail="Only magnet and HTTP(S) links are supported")

    download_folder = _download_folder(download_folder)

    task_id = str(uuid.uuid4())
    download_type = "magnet" if link.lower().startswith("magnet:") else "direct"

    if download_type == "magnet":
        return await _enqueue_magnet(link, download_to_server=True, download_folder=download_folder)

    if source == "auto":
        source = "rd" if config.RD_API_KEY and await rd_api.matches_supported_host(link) else "http"
    if source == "rd":
        _require_rd_configured()
    else:
        download_type = "http"

    task = models.DownloadTask(
        id=task_id,
        type=download_type,
        original_link=link,
        download_folder=download_folder,
        status="pending"
    )

    await manager.register_task(task)
    await manager.start_task(task_id)

    return {"status": "accepted", "id": task_id}


@app.get("/api/download/{download_id}/files")
async def get_download_files(download_id: str, auth=Depends(verify_api_key)):
    task = manager.get_task(download_id) or database.get_task(download_id)
    if not task:
        raise HTTPException(status_code=404, detail="Download not found")
    if task.type != "magnet":
        raise HTTPException(status_code=400, detail="File selection is only available for torrents")
    return {"id": task.id, "status": task.status, "files": task.files_json or []}


@app.post("/api/download/{download_id}/files")
async def select_download_files(download_id: str, selection: FileSelection, auth=Depends(verify_api_key)):
    task = manager.get_task(download_id)
    if not task:
        raise HTTPException(status_code=404, detail="Download not found")
    if task.status not in ("selecting_files", "starting", "waiting_rd"):
        raise HTTPException(status_code=409, detail="Torrent is not awaiting file selection")
    if not await manager.select_torrent_files(download_id, selection.file_ids):
        raise HTTPException(status_code=400, detail="Invalid file selection or Real-Debrid rejected the request")
    await manager.start_task(download_id)
    return {"success": True, "id": download_id}

@app.post("/api/rd/torrents/{torrent_id}/import", status_code=202)
async def import_rd_torrent(torrent_id: str, download_folder: Optional[str] = None, auth=Depends(verify_api_key)):
    info = await rd_api.get_torrent_info(torrent_id)
    if isinstance(info, list):
        info = info[0] if info else {}
    if not isinstance(info, dict) or ("error" in info and "id" not in info):
        status_code = 404 if isinstance(info, dict) and info.get("status_code") == 404 else 502
        detail = str(info.get("error", "Real-Debrid request failed")) if isinstance(info, dict) else "Real-Debrid request failed"
        raise HTTPException(status_code=status_code, detail=detail)
    if info.get("status") != "downloaded":
        raise HTTPException(status_code=409, detail="Torrent is not downloaded on Real-Debrid yet")
    links = [link.strip() for link in (info.get("links") or []) if isinstance(link, str) and link.strip()]
    if not links:
        raise HTTPException(status_code=409, detail="Torrent has no downloadable links on Real-Debrid yet")
    task_id = str(uuid.uuid4())
    task = models.DownloadTask(
        id=task_id,
        type="magnet",
        original_link=f"rd://{torrent_id}",
        download_folder=_download_folder(download_folder),
        name=info.get("filename") or f"torrent_{torrent_id}",
        rd_id=torrent_id,
        status="starting",
    )
    await manager.register_task(task)
    await manager.start_task(task_id)
    return {"added": 1, "ids": [task_id]}

@app.delete("/api/rd/torrents/{torrent_id}")
async def delete_rd_torrent(torrent_id: str, auth=Depends(verify_api_key)):
    result = await rd_api.rd_request(f"/torrents/delete/{torrent_id}", method="DELETE")
    if isinstance(result, dict) and result.get("success"):
        return {"success": True, "id": torrent_id}
    if isinstance(result, dict) and "error" in result:
        status_code = 404 if result.get("status_code") == 404 else 502
        raise HTTPException(status_code=status_code, detail=str(result.get("error", "Real-Debrid request failed")))
    raise HTTPException(status_code=502, detail="Real-Debrid request failed")

@app.post("/api/download/{download_id}/pause")
async def pause_download(download_id: str, auth=Depends(verify_api_key)):
    if not manager.get_task(download_id):
        raise HTTPException(status_code=404, detail="Download not found")
    await manager.pause_task(download_id)
    return {"message": "Pause request sent"}

@app.post("/api/download/{download_id}/resume")
async def resume_download(download_id: str, auth=Depends(verify_api_key)):
    if not manager.get_task(download_id):
        raise HTTPException(status_code=404, detail="Download not found")
    await manager.resume_task(download_id)
    return {"message": "Resume request sent"}

@app.post("/api/download/{download_id}/cancel")
async def cancel_download(download_id: str, auth=Depends(verify_api_key)):
    if not manager.get_task(download_id):
        raise HTTPException(status_code=404, detail="Download not found")
    await manager.cancel_task(download_id)
    return {"message": "Cancel request sent"}

@app.delete("/api/download/{download_id}")
async def delete_download(download_id: str, delete_local: bool = False, auth=Depends(verify_api_key)):
    # Stop and fully await a running task before deleting its database row.  The
    # downloader persists its final cancellation state, so deleting first can
    # otherwise allow that final save to recreate a cancelled download.
    if not database.get_task(download_id):
        raise HTTPException(status_code=404, detail="Task not found")
    await manager.cancel_task(download_id)
    remote_error = await manager.cleanup_remote(download_id)
    local_error = delete_local_artifacts(manager.get_task(download_id) or database.get_task(download_id)) if delete_local else None

    # Remove from DB
    if database.delete_task_db(download_id):
        # Remove from manager memory
        manager.tasks.pop(download_id, None)
        manager.runtime_states.pop(download_id, None)
        await broadcast_state_update()
        warnings = [error for error in (remote_error, local_error) if error]
        return {"success": True, "warnings": warnings}

    raise HTTPException(status_code=404, detail="Task not found")

# --- Public JSON download API ---

def _api_download(download_id: str) -> models.DownloadTask:
    task = manager.get_task(download_id) or database.get_task(download_id)
    if task is None:
        raise HTTPException(status_code=404, detail="Download not found")
    return task


def _api_runtime_task(download_id: str) -> models.DownloadTask:
    task = _api_download(download_id)
    if manager.get_task(download_id) is None:
        manager.tasks[download_id] = task
        manager.runtime_states[download_id] = models.RuntimeState()
    return task


@app.get("/api/v1/downloads", tags=["Downloads API"])
async def list_api_downloads(status: Optional[str] = Query(default=None), auth=Depends(verify_api_key)):
    """List downloads, optionally filtering by exact status."""
    tasks = {task.id: task for task in database.get_all_tasks()}
    tasks.update(manager.tasks)
    downloads = sorted(tasks.values(), key=lambda task: task.added_time, reverse=True)
    return {"downloads": [task.to_dict() for task in downloads if status is None or task.status == status]}


@app.post("/api/v1/downloads", status_code=202, tags=["Downloads API"])
async def create_api_download(payload: DownloadCreate, response: Response, auth=Depends(verify_api_key)):
    """Queue an HTTP(S) or magnet link and start it in the background."""
    result = await add_new_download(link=payload.link, download_folder=payload.download_folder,
                                    source=payload.source, auth=auth)
    response.headers["Location"] = f"/api/v1/downloads/{result['id']}"
    return _api_download(result["id"]).to_dict()


@app.get("/api/v1/downloads/{download_id}", tags=["Downloads API"])
async def get_api_download(download_id: str, auth=Depends(verify_api_key)):
    """Get current state, progress, errors and destination for a download."""
    return _api_download(download_id).to_dict()


@app.get("/api/v1/downloads/{download_id}/files", tags=["Downloads API"])
async def api_download_files(download_id: str, auth=Depends(verify_api_key)):
    """List the files in a torrent download."""
    return await get_download_files(download_id, auth=auth)


@app.post("/api/v1/downloads/{download_id}/files", tags=["Downloads API"])
async def api_select_download_files(download_id: str, selection: FileSelection, auth=Depends(verify_api_key)):
    """Select files when a torrent is waiting for a selection."""
    return await select_download_files(download_id, selection, auth=auth)


@app.post("/api/v1/downloads/{download_id}/{action}", tags=["Downloads API"])
async def control_api_download(download_id: str, action: Literal["pause", "resume", "start", "retry", "cancel"], auth=Depends(verify_api_key)):
    """Pause a local transfer, resume or retry a download, or cancel it."""
    task = _api_runtime_task(download_id)
    allowed = {
        "pause": {"downloading"},
        "resume": {"paused"},
        "start": {"paused", "failed", "rd_error", "cancelled"},
        "retry": {"failed", "rd_error", "cancelled"},
        "cancel": {"pending", "starting", "unrestricting", "downloading", "paused", "processing_torrent", "waiting_rd", "rd_downloading", "selecting_files"},
    }
    if task.status not in allowed[action]:
        raise HTTPException(status_code=409, detail=f"Cannot {action} a download with status '{task.status}'")
    if action == "pause":
        await manager.pause_task(download_id)
    elif action == "cancel":
        await manager.cancel_task(download_id)
    else:
        await manager.resume_task(download_id)
    return task.to_dict()


@app.delete("/api/v1/downloads/{download_id}", tags=["Downloads API"])
async def delete_api_download(download_id: str, delete_local: bool = False, auth=Depends(verify_api_key)):
    """Remove a download and its Real-Debrid torrent; optionally delete local files."""
    return await delete_download(download_id, delete_local=delete_local, auth=auth)


# --- WebSocket ---

@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    session = websocket.cookies.get(AUTH_COOKIE)
    session_valid = bool(session and sessions.get(session, 0) > time.time())
    ws_key = websocket.headers.get("x-api-key")
    legacy_valid = bool(ws_key and ws_key in _api_keys())
    if config.APP_PASSWORD and not (session_valid or legacy_valid):
        await websocket.close(code=1008, reason="Authentication required")
        return
    await websocket.accept()
    async with state_lock:
        active_connections.append(websocket)

    # Initial state
    tasks = database.get_all_tasks()
    await websocket.send_json({
        "type": "full_state",
        "downloads": {t.id: t.to_dict() for t in tasks}
    })

    try:
        while True:
            # Keep connection alive
            await websocket.receive_text()
    except WebSocketDisconnect:
        async with state_lock:
            if websocket in active_connections:
                active_connections.remove(websocket)
    except Exception:
        async with state_lock:
             if websocket in active_connections:
                 active_connections.remove(websocket)

@app.get("/{full_path:path}", response_class=HTMLResponse)
async def spa_fallback(full_path: str):
    if full_path.startswith(("api/", "ws", "_app/", "static/")):
        raise HTTPException(status_code=404, detail="Not found")
    return FileResponse(str(_STATIC_DIR / "index.html"))

def _parse_cli_args(argv: Optional[List[str]] = None):
    import argparse

    parser = argparse.ArgumentParser(description="RMT-Debrid headless server")
    parser.add_argument("--host", default=config.SERVER_HOST)
    parser.add_argument("--port", type=int, default=config.SERVER_PORT)
    parser.add_argument("--data-dir", default=str(config.DATA_DIR))
    parser.add_argument("--config", default=str(config._CONFIG_PATH))
    parser.add_argument("--reload", action="store_true", default=config.RELOAD)
    return parser.parse_args(argv)


if __name__ == "__main__":
    import uvicorn

    _args = _parse_cli_args()
    # DATA_DIR was already resolved at import (with --data-dir pre-parsed above),
    # so just log it here. RMT_DATA_DIR env wins if both are set.
    # File logging for headless/exe runs (alongside console).
    try:
        _handler = logging.FileHandler(str(config.DATA_DIR / "rmt-debrid.log"))
        _handler.setFormatter(logging.Formatter("%(asctime)s - %(levelname)s - [%(name)s] - %(message)s"))
        logging.getLogger().addHandler(_handler)
    except OSError:
        logging.warning("Could not attach file log handler")
    logging.info("Starting RMT-Debrid v%s (data_dir=%s)", config.APP_VERSION, config.DATA_DIR)
    if getattr(sys, "frozen", False):
        # Frozen (PyInstaller): no importable "main" module on sys.path, so
        # pass the app object directly. Reload is meaningless in a bundle.
        uvicorn.run(app, host=_args.host, port=_args.port, reload=False)
    else:
        uvicorn.run("main:app", host=_args.host, port=_args.port, reload=_args.reload)
