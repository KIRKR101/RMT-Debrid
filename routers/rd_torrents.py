"""Real-Debrid remote torrents listing, file inspection, streaming, import, and deletion."""
import uuid
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, HTTPException, Query

import models
import rd_api
from downloader import manager
from routers.auth import verify_api_key
from routers.state import download_folder_path

router = APIRouter(tags=["Real-Debrid Torrents"])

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


@router.get("/api/rd/torrents")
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


@router.get("/api/rd/torrents/{torrent_id}")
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
            {
                **{key: file[key] for key in ("id", "path", "bytes", "selected", "status") if key in file},
                "individually_downloadable": _torrent_file_is_streamable(info, file, len(files)),
            }
            for file in files
        ]
    }


@router.post("/api/rd/torrents/{torrent_id}/files/{file_id}/download", status_code=202)
async def download_rd_torrent_file(
    torrent_id: str,
    file_id: int,
    download_folder: Optional[str] = None,
    auth=Depends(verify_api_key),
):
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
        download_folder=download_folder_path(download_folder),
        status="pending",
    )
    await manager.register_task(task)
    await manager.start_task(task_id)
    return {"added": 1, "ids": [task_id]}


@router.get("/api/rd/torrents/{torrent_id}/files/{file_id}/streaming")
async def get_rd_torrent_file_streaming(torrent_id: str, file_id: int, auth=Depends(verify_api_key)):
    """Return API-backed streaming links for one torrent file."""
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


@router.post("/api/rd/torrents/{torrent_id}/import", status_code=202)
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
        download_folder=download_folder_path(download_folder),
        name=info.get("filename") or f"torrent_{torrent_id}",
        rd_id=torrent_id,
        status="starting",
    )
    await manager.register_task(task)
    await manager.start_task(task_id)
    return {"added": 1, "ids": [task_id]}


@router.delete("/api/rd/torrents/{torrent_id}")
async def delete_rd_torrent(torrent_id: str, auth=Depends(verify_api_key)):
    result = await rd_api.rd_request(f"/torrents/delete/{torrent_id}", method="DELETE")
    if isinstance(result, dict) and result.get("success"):
        return {"success": True, "id": torrent_id}
    if isinstance(result, dict) and "error" in result:
        status_code = 404 if result.get("status_code") == 404 else 502
        raise HTTPException(status_code=status_code, detail=str(result.get("error", "Real-Debrid request failed")))
    raise HTTPException(status_code=502, detail="Real-Debrid request failed")
