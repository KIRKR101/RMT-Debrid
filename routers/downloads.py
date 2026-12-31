"""Download queue, control, bulk actions, and history routes."""
import logging
import re
import uuid
from typing import Annotated, List, Literal, Optional

from fastapi import APIRouter, Depends, Form, HTTPException, Query
from pydantic import BaseModel, Field

import config
import database
import models
import rd_api
from downloader import delete_local_artifacts, manager
from routers.auth import verify_api_key
from routers.state import (
    HISTORY_STATUSES,
    broadcast_state_update,
    download_folder_path,
    require_rd_configured,
)

router = APIRouter(tags=["Downloads"])


class FileSelection(BaseModel):
    file_ids: List[int] = Field(min_length=1, max_length=10000)


class BulkAction(BaseModel):
    action: str = Field(pattern=r"^(pause|resume|cancel|retry)$")
    ids: Optional[List[str]] = Field(default=None, max_length=1000)


async def enqueue_magnet(link: str, download_to_server: bool, download_folder: Optional[str] = None):
    require_rd_configured()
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


@router.get("/api/status")
async def status(auth=Depends(verify_api_key)):
    tasks = database.get_all_tasks()
    return {
        "type": "full_state",
        "downloads": {task.id: task.to_dict() for task in tasks},
    }


@router.post("/api/download", status_code=202)
async def add_new_download(
    link: str = Form(...),
    download_folder: Optional[str] = Form(default=None, max_length=1024),
    auth=Depends(verify_api_key),
    source: Annotated[Literal["auto", "rd", "http"], Form()] = "auto",
):
    link = link.strip()
    if not link:
        raise HTTPException(status_code=400, detail="Link cannot be empty")

    if not re.match(r"^(magnet:\?.+|https?://.+)$", link, re.IGNORECASE):
        raise HTTPException(status_code=400, detail="Only magnet and HTTP(S) links are supported")

    download_folder = download_folder_path(download_folder)

    task_id = str(uuid.uuid4())
    download_type = "magnet" if link.lower().startswith("magnet:") else "direct"

    if download_type == "magnet":
        return await enqueue_magnet(link, download_to_server=True, download_folder=download_folder)

    if source == "auto":
        source = "rd" if config.RD_API_KEY and await rd_api.matches_supported_host(link) else "http"
    if source == "rd":
        require_rd_configured()
    else:
        download_type = "http"

    task = models.DownloadTask(
        id=task_id,
        type=download_type,
        original_link=link,
        download_folder=download_folder,
        status="pending",
    )

    await manager.register_task(task)
    await manager.start_task(task_id)

    return {"status": "accepted", "id": task_id}


@router.get("/api/download/{download_id}/files")
async def get_download_files(download_id: str, auth=Depends(verify_api_key)):
    task = manager.get_task(download_id) or database.get_task(download_id)
    if not task:
        raise HTTPException(status_code=404, detail="Download not found")
    if task.type != "magnet":
        raise HTTPException(status_code=400, detail="File selection is only available for torrents")
    return {"id": task.id, "status": task.status, "files": task.files_json or []}


@router.post("/api/download/{download_id}/files")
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


@router.post("/api/download/{download_id}/pause")
async def pause_download(download_id: str, auth=Depends(verify_api_key)):
    if not manager.get_task(download_id):
        raise HTTPException(status_code=404, detail="Download not found")
    await manager.pause_task(download_id)
    return {"message": "Pause request sent"}


@router.post("/api/download/{download_id}/resume")
async def resume_download(download_id: str, auth=Depends(verify_api_key)):
    if not manager.get_task(download_id):
        raise HTTPException(status_code=404, detail="Download not found")
    await manager.resume_task(download_id)
    return {"message": "Resume request sent"}


@router.post("/api/download/{download_id}/cancel")
async def cancel_download(download_id: str, auth=Depends(verify_api_key)):
    if not manager.get_task(download_id):
        raise HTTPException(status_code=404, detail="Download not found")
    await manager.cancel_task(download_id)
    return {"message": "Cancel request sent"}


@router.delete("/api/download/{download_id}")
async def delete_download(download_id: str, delete_local: bool = False, auth=Depends(verify_api_key)):
    # Stop and fully await a running task before deleting its database row.
    if not database.get_task(download_id):
        raise HTTPException(status_code=404, detail="Task not found")
    await manager.cancel_task(download_id)
    remote_error = await manager.cleanup_remote(download_id)
    local_error = (
        delete_local_artifacts(manager.get_task(download_id) or database.get_task(download_id))
        if delete_local
        else None
    )

    if database.delete_task_db(download_id):
        manager.tasks.pop(download_id, None)
        manager.runtime_states.pop(download_id, None)
        await broadcast_state_update()
        warnings = [error for error in (remote_error, local_error) if error]
        return {"success": True, "warnings": warnings}

    raise HTTPException(status_code=404, detail="Task not found")


@router.post("/api/downloads/bulk-action")
async def bulk_action(payload: BulkAction, auth=Depends(verify_api_key)):
    """Pause / resume / cancel / retry many downloads at once (ids omitted = all active)."""
    tasks = database.get_all_tasks()
    if payload.ids:
        wanted = set(payload.ids)
        tasks = [t for t in tasks if t.id in wanted]
    elif payload.action in ("pause", "cancel"):
        active = {
            "pending", "starting", "unrestricting", "downloading", "retrying", "processing_torrent",
            "waiting_rd", "rd_downloading", "selecting_files", "paused",
        }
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
                await manager.resume_task(task.id)
            handled += 1
        except Exception:
            logging.exception("Bulk %s failed for %s", payload.action, task.id)
    await broadcast_state_update()
    return {"action": payload.action, "handled": handled}


@router.delete("/api/downloads/completed")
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


@router.get("/api/downloads/history")
async def list_download_history(
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    from_time: Optional[float] = Query(default=None, ge=0),
    to_time: Optional[float] = Query(default=None, ge=0),
    auth=Depends(verify_api_key),
):
    """Return paginated history records ordered newest-first."""
    if from_time is not None and to_time is not None and from_time > to_time:
        raise HTTPException(status_code=400, detail="Start date must be before end date")
    items, total = database.query_tasks(
        statuses=HISTORY_STATUSES,
        from_time=from_time,
        to_time=to_time,
        limit=limit,
        offset=offset,
    )
    return {
        "downloads": [task.to_dict() for task in items],
        "total": total,
        "limit": limit,
        "offset": offset,
        "has_more": offset + len(items) < total,
    }


@router.delete("/api/downloads/history")
async def clear_download_history(
    from_time: Optional[float] = Query(default=None, ge=0),
    to_time: Optional[float] = Query(default=None, ge=0),
    auth=Depends(verify_api_key),
):
    """Remove history records, optionally limited to a time range."""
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


@router.delete("/api/downloads/history/{download_id}")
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
