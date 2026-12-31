"""Shared helpers and state hooks used across API routers."""
import os
from typing import Awaitable, Callable, Optional

from fastapi import HTTPException

import config

HISTORY_STATUSES = {"completed", "added_to_rd", "cancelled"}

_broadcast_callback: Optional[Callable[[], Awaitable[None]]] = None


def set_broadcast_callback(callback: Callable[[], Awaitable[None]]) -> None:
    global _broadcast_callback
    _broadcast_callback = callback


async def broadcast_state_update() -> None:
    if _broadcast_callback is not None:
        await _broadcast_callback()


def download_folder_path(value: Optional[str]) -> Optional[str]:
    value = value.strip() if value else None
    if value:
        if len(value) > 1024 or "\x00" in value:
            raise HTTPException(status_code=400, detail="Invalid download folder")
        return os.path.abspath(os.path.expanduser(value))
    return None


def require_rd_configured() -> None:
    if not config.is_configured():
        raise HTTPException(
            status_code=503,
            detail="Real-Debrid API key not configured. Complete setup via POST /api/setup or the Settings panel.",
        )
