"""Media discovery and scraper search routes."""
import re
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

import scrapers
import torrentio
from routers import downloads as downloads_router
from routers.auth import verify_api_key

router = APIRouter(tags=["Discover"])


class DiscoveryDownload(BaseModel):
    info_hash: str = Field(pattern=r"^[0-9a-fA-F]{40}$")
    download_folder: Optional[str] = Field(default=None, max_length=1024)


@router.get("/api/discover/search")
async def discover_titles(
    q: str = Query(..., min_length=2, max_length=100),
    type: Optional[str] = Query(default=None),
    auth=Depends(verify_api_key),
):
    if len(q.strip()) < 2:
        raise HTTPException(status_code=400, detail="Search must contain at least 2 characters")
    if type not in {None, "movie", "series"}:
        raise HTTPException(status_code=400, detail="Type must be movie or series")
    try:
        return {"titles": await torrentio.search_titles(q.strip(), media_type=type)}
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get("/api/discover/{media_type}/{imdb_id}/details")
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


@router.get("/api/discover/{media_type}/{imdb_id}")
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
        releases = await scrapers.search(
            media_type,
            imdb_id,
            season=season,
            episode=episode,
            title=title,
            year=year,
            limit=limit,
            source=source,
        )
        return {
            "media_type": media_type,
            "imdb_id": imdb_id,
            "season": season,
            "episode": episode,
            "sources": sorted({name for release in releases for name in release.get("sources", [])}),
            "has_more": releases.has_more,
            "releases": releases,
        }
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post("/api/discover/download", status_code=202)
async def download_discovered(request: DiscoveryDownload, auth=Depends(verify_api_key)):
    return await downloads_router.add_new_download(
        link=f"magnet:?xt=urn:btih:{request.info_hash}",
        download_folder=request.download_folder,
        auth=auth,
    )


@router.post("/api/discover/add-to-rd", status_code=202)
async def add_discovered_to_rd(request: DiscoveryDownload, auth=Depends(verify_api_key)):
    return await downloads_router.enqueue_magnet(
        f"magnet:?xt=urn:btih:{request.info_hash}",
        download_to_server=False,
    )
