"""Public JSON v1 downloads API."""
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field

import database
import models
from downloader import manager
from routers import downloads as downloads_router
from routers.auth import verify_api_key

router = APIRouter(prefix="/api/v1", tags=["Downloads API"])


class DownloadCreate(BaseModel):
    link: str = Field(min_length=1, max_length=16384, description="HTTP(S) URL or magnet link")
    download_folder: Optional[str] = Field(default=None, max_length=1024, description="Destination folder on the server")
    source: Literal["auto", "rd", "http"] = Field(default="auto", description="How to handle HTTP(S) links")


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


@router.get("/downloads")
async def list_api_downloads(
    status: Optional[str] = Query(default=None),
    limit: Optional[int] = Query(default=None, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    auth=Depends(verify_api_key),
):
    """List downloads ordered newest-first, with optional status filter and pagination."""
    db_items, total = database.query_tasks(status=status, limit=limit, offset=offset)

    # Overlay live in-memory state (speed/progress) onto fetched DB rows.
    merged = {task.id: manager.tasks.get(task.id, task) for task in db_items}

    # Include any in-memory tasks not yet persisted (e.g. during mocked tests) on page 1.
    if offset == 0:
        for task in manager.tasks.values():
            if task.id not in merged and (status is None or task.status == status):
                merged[task.id] = task
                total += 1

    ordered = sorted(merged.values(), key=lambda task: task.added_time, reverse=True)
    if limit is not None:
        ordered = ordered[:limit]

    has_more = (offset + len(ordered)) < total if limit is not None else False
    return {
        "downloads": [task.to_dict() for task in ordered],
        "total": total,
        "limit": limit,
        "offset": offset,
        "has_more": has_more,
    }


@router.post("/downloads", status_code=202)
async def create_api_download(payload: DownloadCreate, response: Response, auth=Depends(verify_api_key)):
    """Queue an HTTP(S) or magnet link and start it in the background."""
    result = await downloads_router.add_new_download(
        link=payload.link,
        download_folder=payload.download_folder,
        source=payload.source,
        auth=auth,
    )
    response.headers["Location"] = f"/api/v1/downloads/{result['id']}"
    return _api_download(result["id"]).to_dict()


@router.get("/downloads/{download_id}")
async def get_api_download(download_id: str, auth=Depends(verify_api_key)):
    """Get current state, progress, errors and destination for a download."""
    return _api_download(download_id).to_dict()


@router.get("/downloads/{download_id}/files")
async def api_download_files(download_id: str, auth=Depends(verify_api_key)):
    """List the files in a torrent download."""
    return await downloads_router.get_download_files(download_id, auth=auth)


@router.post("/downloads/{download_id}/files")
async def api_select_download_files(
    download_id: str,
    selection: downloads_router.FileSelection,
    auth=Depends(verify_api_key),
):
    """Select files when a torrent is waiting for a selection."""
    return await downloads_router.select_download_files(download_id, selection, auth=auth)


@router.post("/downloads/{download_id}/{action}")
async def control_api_download(
    download_id: str,
    action: Literal["pause", "resume", "start", "retry", "cancel"],
    auth=Depends(verify_api_key),
):
    """Pause a local transfer, resume or retry a download, or cancel it."""
    task = _api_runtime_task(download_id)
    allowed = {
        "pause": {"downloading", "retrying"},
        "resume": {"paused"},
        "start": {"paused", "failed", "rd_error", "cancelled"},
        "retry": {"failed", "rd_error", "cancelled"},
        "cancel": {
            "pending", "starting", "unrestricting", "downloading", "retrying", "paused",
            "processing_torrent", "waiting_rd", "rd_downloading", "selecting_files",
        },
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


@router.delete("/downloads/{download_id}")
async def delete_api_download(download_id: str, delete_local: bool = False, auth=Depends(verify_api_key)):
    """Remove a download and its Real-Debrid torrent; optionally delete local files."""
    return await downloads_router.delete_download(download_id, delete_local=delete_local, auth=auth)
