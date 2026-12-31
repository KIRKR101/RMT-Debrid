import asyncio
import logging
import os
import sys
import time
from contextlib import asynccontextmanager
from typing import Dict, List, Optional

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
from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from starlette.websockets import WebSocketState

import config
import database
import models
import rd_api
from downloader import manager
from paths import resource_path
from routers import auth, discover, downloads, rd_torrents, settings, state, v1

# Re-exports for callers and tests importing symbols from `main`.
from routers.auth import AUTH_COOKIE, LoginRequest, SESSION_TTL, api_keys as _api_keys, sessions, verify_api_key
from routers.discover import DiscoveryDownload, add_discovered_to_rd, discover as discover_releases, discover_details, discover_titles, download_discovered
from routers.downloads import (
    BulkAction,
    FileSelection,
    add_new_download,
    bulk_action,
    bulk_clear_completed,
    cancel_download,
    clear_download_history,
    delete_download,
    delete_history_item,
    enqueue_magnet as _enqueue_magnet,
    get_download_files,
    list_download_history,
    pause_download,
    resume_download,
    select_download_files,
    status,
)
from routers.rd_torrents import (
    STREAMABLE_TORRENT_EXTENSIONS,
    _resolve_torrent_file_link,
    _selected_torrent_files,
    _torrent_file_is_streamable,
    delete_rd_torrent,
    download_rd_torrent_file,
    get_rd_torrent,
    get_rd_torrent_file_streaming,
    import_rd_torrent,
    list_rd_torrents,
    torrent_files_are_individually_downloadable,
)
from routers.settings import (
    RdKeyCheck,
    SettingsUpdate,
    SetupRequest,
    TestWebhookRequest,
    _darwin_volume,
    _deliver_test_webhook,
    _linux_volume,
    _validate_setup_webhook_destination,
    _windows_volume,
    browse_folders,
    get_account_overall,
    get_settings,
    get_storage,
    health,
    metrics,
    ready,
    setup,
    setup_check_rd,
    setup_status,
    setup_test_webhook,
    test_webhook,
    update_settings,
    version,
    volume_metadata,
    volume_mountpoints,
)
from routers.state import HISTORY_STATUSES
from routers.v1 import (
    DownloadCreate,
    api_download_files,
    api_select_download_files,
    control_api_download,
    create_api_download,
    delete_api_download,
    get_api_download,
    list_api_downloads,
)

# --- WebSocket & Update Logic ---
active_connections: List[WebSocket] = []
state_lock = asyncio.Lock()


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
        "downloads": {t.id: t.to_dict() for t in tasks},
    })


async def send_task_update(task: models.DownloadTask):
    """Callback for DownloadManager."""
    if not active_connections:
        return
    await _broadcast_message({"type": "update", "download": task.to_dict()})


manager.update_callback = send_task_update
state.set_broadcast_callback(broadcast_state_update)


# --- Lifespan ---
@asynccontextmanager
async def lifespan(app: FastAPI):
    database.create_db_and_tables()
    auth.load_sessions()

    rd_api.http_client = httpx.AsyncClient(follow_redirects=True, timeout=rd_api.HTTPX_TIMEOUT)
    logging.info("Connected to Real-Debrid API client.")

    saved_tasks = database.get_all_tasks()
    for task in saved_tasks:
        manager.tasks[task.id] = task
        manager.runtime_states[task.id] = models.RuntimeState()
        manager.runtime_states[task.id].local_download_started = task.status in ("paused", "downloading")
        manager.runtime_states[task.id].resume_requested = task.status == "downloading"

        if task.status == "cancelled" and task.error_message in {
            None,
            "Cancellation requested.",
            "Monitoring cancelled by request.",
            "Cancelled during unrestriction.",
        }:
            task.status = "pending"
            database.save_task(task)

        if task.status in [
            "pending", "downloading", "retrying", "unrestricting", "processing_torrent",
            "rd_downloading", "waiting_rd", "starting", "selecting_files",
        ]:
            logging.info(f"Resuming task {task.id} ({task.name})")
            await manager.start_task(task.id)

    yield

    logging.info("Shutting down...")
    for task_id in list(manager.runtime_states.keys()):
        await manager.stop_task(task_id)
    if rd_api.http_client:
        await rd_api.http_client.aclose()


app = FastAPI(title="Real-Debrid Downloader", lifespan=lifespan)

for _router in (
    auth.router,
    settings.router,
    downloads.router,
    discover.router,
    rd_torrents.router,
    v1.router,
):
    app.include_router(_router)

_STATIC_DIR = resource_path("static")
if _STATIC_DIR.is_dir():
    if (_STATIC_DIR / "_app").is_dir():
        app.mount("/_app", StaticFiles(directory=str(_STATIC_DIR / "_app")), name="svelte-app")
    app.mount("/static", StaticFiles(directory=str(_STATIC_DIR)), name="static")


@app.get("/", response_class=HTMLResponse)
async def read_root():
    return FileResponse(str(_STATIC_DIR / "index.html"))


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

    tasks = database.get_all_tasks()
    await websocket.send_json({
        "type": "full_state",
        "downloads": {t.id: t.to_dict() for t in tasks},
    })

    try:
        while True:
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
    try:
        _handler = logging.FileHandler(str(config.DATA_DIR / "rmt-debrid.log"))
        _handler.setFormatter(logging.Formatter("%(asctime)s - %(levelname)s - [%(name)s] - %(message)s"))
        logging.getLogger().addHandler(_handler)
    except OSError:
        logging.warning("Could not attach file log handler")
    logging.info("Starting RMT-Debrid v%s (data_dir=%s)", config.APP_VERSION, config.DATA_DIR)
    if getattr(sys, "frozen", False):
        uvicorn.run(app, host=_args.host, port=_args.port, reload=False)
    else:
        uvicorn.run("main:app", host=_args.host, port=_args.port, reload=_args.reload)
