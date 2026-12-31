"""Settings, first-run setup, account info, storage diagnostics, and health/metrics routes."""
import asyncio
import ctypes
from ctypes import wintypes
import ipaddress
import json
import logging
import os
import re
import shutil
import socket
import subprocess
import sys
from typing import Dict, List, Optional, Tuple
from urllib.parse import urlparse

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field

import config
import database
import rd_api
from downloader import manager
from routers.auth import verify_api_key

router = APIRouter(tags=["Settings"])

STORAGE_CACHE_FILE = os.getenv("STORAGE_CACHE_FILE", str(config.DATA_DIR / "storage.json"))


class FolderPreset(BaseModel):
    name: str = Field(min_length=1, max_length=config.MAX_FOLDER_PRESET_NAME_LENGTH)
    path: str = Field(min_length=1, max_length=config.MAX_FOLDER_PRESET_PATH_LENGTH)


class SettingsUpdate(BaseModel):
    rd_api_key: Optional[str] = Field(default=None, max_length=256)
    app_password: Optional[str] = Field(default=None, max_length=256)
    download_folder: Optional[str] = Field(default=None, max_length=1024)
    folder_presets: Optional[List[FolderPreset]] = Field(default=None, max_length=config.MAX_FOLDER_PRESETS)
    max_concurrent_downloads: Optional[int] = Field(default=None, ge=1, le=20)
    auto_retry_max: Optional[int] = Field(default=None, ge=0, le=10)
    auto_retry_backoff_seconds: Optional[float] = Field(default=None, ge=1, le=300)
    auto_retry_max_backoff_seconds: Optional[float] = Field(default=None, ge=1, le=3600)
    webhook_url: Optional[str] = Field(default=None, max_length=2048)
    webhook_token: Optional[str] = Field(default=None, max_length=512)
    webhook_events: Optional[List[str]] = Field(default=None, max_length=len(config.WEBHOOK_EVENT_NAMES))
    prowlarr_url: Optional[str] = Field(default=None, max_length=2048)
    prowlarr_api_key: Optional[str] = Field(default=None, max_length=256)
    prowlarr_result_limit: Optional[int] = Field(default=None, ge=1, le=500)
    torrentio_url: Optional[str] = Field(default=None, max_length=2048)
    torrentio_filter: Optional[str] = Field(default=None, max_length=2048)


class TestWebhookRequest(BaseModel):
    url: Optional[str] = Field(default=None, max_length=2048)


class RdKeyCheck(BaseModel):
    rd_api_key: str = ""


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
        get_volume_information(
            mountpoint, volume_name, len(volume_name), ctypes.byref(serial),
            ctypes.byref(maximum_component), ctypes.byref(flags), filesystem, len(filesystem)
        )
    except OSError:
        pass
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


async def _deliver_test_webhook(url: str) -> None:
    """POST a canned completed-download payload, raising HTTPException on failure."""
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
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.post(url, json=body, headers=headers)
            response.raise_for_status()
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"Webhook test failed: {exc}") from exc


async def _validate_setup_webhook_destination(url: str) -> None:
    """Reject pre-auth setup webhook targets that resolve to local networks."""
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
        return
    if not addresses or any(not is_public(item[4][0]) for item in addresses):
        raise HTTPException(status_code=400, detail="Webhook URL must target a public host")


@router.get("/api/health")
async def health():
    try:
        database.get_all_tasks()
        disk = shutil.disk_usage(os.path.expanduser(config.DOWNLOAD_FOLDER))
        return {"status": "ok", "database": "ok", "download_folder": "ok", "free_bytes": disk.free}
    except OSError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.get("/api/ready")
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


@router.get("/metrics")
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


@router.get("/api/version")
async def version():
    return {"version": config.APP_VERSION, "data_dir": str(config.DATA_DIR)}


@router.get("/api/setup/status")
async def setup_status():
    return {
        "setup_required": not config.is_configured(),
        "default_download_folder": config.DOWNLOAD_FOLDER,
        "default_max_concurrent_downloads": config.MAX_CONCURRENT_DOWNLOADS,
        "version": config.APP_VERSION,
    }


@router.post("/api/setup")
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


@router.post("/api/setup/check-rd")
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


@router.post("/api/setup/test-webhook")
async def setup_test_webhook(payload: TestWebhookRequest):
    """Try a webhook URL during first-run setup without saving it."""
    if config.is_configured():
        raise HTTPException(status_code=409, detail="Already configured")
    url = (payload.url or "").strip()
    await _validate_setup_webhook_destination(url)
    await _deliver_test_webhook(url)
    return {"success": True}


@router.get("/api/account/info")
async def get_account_overall(auth=Depends(verify_api_key)):
    user_info = await rd_api.rd_request("/user")
    traffic_info = await rd_api.rd_request("/traffic")
    return {"user": user_info, "traffic": traffic_info}


@router.get("/api/folders")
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
    return {
        "path": folder,
        "parent": parent if parent != folder else None,
        "directories": directories,
        "roots": roots,
    }


@router.get("/api/storage")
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


@router.get("/api/settings")
async def get_settings(auth=Depends(verify_api_key)):
    return config.public_settings()


@router.put("/api/settings")
async def update_settings(settings: SettingsUpdate, auth=Depends(verify_api_key)):
    try:
        result = config.update_settings(
            rd_api_key=settings.rd_api_key,
            app_password=settings.app_password,
            download_folder=settings.download_folder,
            folder_presets=(
                [preset.model_dump() for preset in settings.folder_presets]
                if settings.folder_presets is not None
                else None
            ),
            max_concurrent_downloads=settings.max_concurrent_downloads,
            auto_retry_max=settings.auto_retry_max,
            auto_retry_backoff_seconds=settings.auto_retry_backoff_seconds,
            auto_retry_max_backoff_seconds=settings.auto_retry_max_backoff_seconds,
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


@router.post("/api/settings/test-webhook")
async def test_webhook(payload: TestWebhookRequest, auth=Depends(verify_api_key)):
    """Send a test `download.completed`-shaped payload without starting a download."""
    url = (payload.url or config.WEBHOOK_URL or "").strip()
    if not url:
        raise HTTPException(status_code=400, detail="No webhook URL configured")
    await _deliver_test_webhook(url)
    return {"success": True}
