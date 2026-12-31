"""Authentication, session persistence, and auth dependency."""
import json
import logging
import os
import secrets
import time
from pathlib import Path
from typing import Dict, List, Optional

from fastapi import APIRouter, Header, HTTPException, Request, Response
from pydantic import BaseModel, Field

import config

router = APIRouter(tags=["Auth"])

AUTH_COOKIE = "rmt_session"
SESSION_TTL = 60 * 60 * 24 * 30
sessions: Dict[str, float] = {}


class LoginRequest(BaseModel):
    password: str = Field(min_length=1, max_length=256)


def _sessions_file() -> Path:
    return config.DATA_DIR / "sessions.json"


def load_sessions() -> None:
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


def save_sessions() -> None:
    try:
        path = _sessions_file()
        path.parent.mkdir(parents=True, exist_ok=True)
        now = time.time()
        live = {token: expiry for token, expiry in sessions.items() if expiry > now}
        with open(path, "w", encoding="utf-8") as file:
            json.dump(live, file, indent=2)
    except OSError:
        logging.warning("Could not persist sessions")


def api_keys() -> List[str]:
    keys = []
    if config.API_KEY:
        keys.append(config.API_KEY)
    extra = os.getenv("RMT_API_TOKENS", "")
    keys.extend(k.strip() for k in extra.split(",") if k.strip())
    return keys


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
        save_sessions()
    if x_api_key and x_api_key in api_keys():
        return
    raise HTTPException(status_code=401, detail="Authentication required")


@router.post("/api/auth/login")
async def login(credentials: LoginRequest, request: Request, response: Response):
    if not config.APP_PASSWORD:
        return {"authenticated": True, "auth_configured": False}
    if not secrets.compare_digest(credentials.password, config.APP_PASSWORD):
        raise HTTPException(status_code=401, detail="Invalid password")
    token = secrets.token_urlsafe(32)
    sessions[token] = time.time() + SESSION_TTL
    save_sessions()
    response.set_cookie(
        AUTH_COOKIE,
        token,
        max_age=SESSION_TTL,
        httponly=True,
        samesite="lax",
        secure=request.url.scheme == "https",
    )
    return {"authenticated": True, "auth_configured": True}


@router.post("/api/auth/logout")
async def logout(request: Request, response: Response):
    sessions.pop(request.cookies.get(AUTH_COOKIE), None)
    save_sessions()
    response.delete_cookie(AUTH_COOKIE)
    return {"authenticated": False}


@router.get("/api/auth/session")
async def auth_session(request: Request):
    if not config.APP_PASSWORD:
        return {"authenticated": True, "auth_configured": False}
    token = request.cookies.get(AUTH_COOKIE)
    authenticated = bool(token and sessions.get(token, 0) > time.time())
    return {"authenticated": authenticated, "auth_configured": True}
