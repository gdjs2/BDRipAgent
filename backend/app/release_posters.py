"""Find IMDb/Amazon posters independently of the Chinese description provider."""

import asyncio
import re
from urllib.parse import urlsplit
from uuid import UUID

import httpx
from fastapi import APIRouter, HTTPException, Query, Response
from pydantic import Field
from starlette.concurrency import run_in_threadpool

from backend.app.movie_metadata import IMDbLookupError, fetch_movie
from backend.app.release_description import GenerateDescription, generate_for_naming, resource
from shared.db import session
from shared.posters import amazon_poster, checked_image, poster_key
from shared.release_naming import check_identity

router = APIRouter()
MAX_IMAGE_BYTES = 12 * 1024 * 1024


@router.get("/release/poster-image")
async def image(url: str = Query(max_length=2000)):
    checked_image(url)
    host = urlsplit(url).hostname
    referer = (
        "https://movie.douban.com/"
        if host.endswith(".doubanio.com")
        else "https://www.themoviedb.org/"
        if host == "image.tmdb.org"
        else "https://www.imdb.com/"
    )
    try:
        async with asyncio.timeout(25):
            async with httpx.AsyncClient(timeout=20, trust_env=False, follow_redirects=False) as client:
                async with client.stream(
                    "GET",
                    url,
                    headers={
                        "Referer": referer,
                        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
                    },
                ) as response:
                    kind = response.headers.get("content-type", "").split(";", 1)[0].lower()
                    if response.status_code != 200 or kind not in {"image/jpeg", "image/png", "image/webp"}:
                        raise HTTPException(502, "This poster image could not be loaded from its provider")
                    declared = response.headers.get("content-length", "")
                    if declared.isdigit() and int(declared) > MAX_IMAGE_BYTES:
                        raise HTTPException(502, "This poster exceeds the image preview size limit")
                    data = bytearray()
                    async for chunk in response.aiter_bytes():
                        data.extend(chunk)
                        if len(data) > MAX_IMAGE_BYTES:
                            raise HTTPException(502, "This poster exceeds the image preview size limit")
    except (httpx.HTTPError, TimeoutError):
        raise HTTPException(502, "The poster image provider is unavailable. Try another poster.") from None
    return Response(
        bytes(data),
        media_type=kind,
        headers={"Cache-Control": "private, max-age=3600", "X-Content-Type-Options": "nosniff"},
    )


class FindPosters(GenerateDescription):
    page: int = Field(default=0, ge=0, le=9, strict=True)


@router.post("/jobs/{job_id}/release/posters")
async def find(job_id: UUID, body: FindPosters):
    from backend.app.services import get_job

    provider, ident, canonical = resource(body.url)
    with session() as db:
        job = get_job(db, str(job_id))
        imdb_id, draft = job.imdb_id, dict(job.analysis.get("release_naming", {}))
    if provider == "imdb":
        if imdb_id and imdb_id != ident:
            raise ValueError("The movie link belongs to a different IMDb title.")
        imdb_id = ident
    elif draft.get("source_url") == canonical and draft.get("description"):
        check_identity(draft["description"], imdb_id)
    # Existing jobs use their IMDb identity even when the description URL is Douban.
    # Manual jobs need an explicit IMDb link or an unambiguous PT-Gen cross-reference.
    if not imdb_id:
        generated = await generate_for_naming(GenerateDescription(url=canonical))
        ids = set(re.findall(r"imdb\.com/title/(tt\d{7,10})", generated["description"], re.I))
        if len(ids) != 1:
            raise ValueError("Enter this movie's IMDb URL to find Amazon-hosted posters.")
        imdb_id = ids.pop().lower()
    try:
        gallery = await run_in_threadpool(fetch_movie, imdb_id, posters=True)
    except IMDbLookupError as error:
        raise HTTPException(
            error.status_code, "IMDb posters are unavailable. Your saved poster is unchanged."
        ) from None
    if (
        not isinstance(gallery, dict)
        or gallery.get("imdb_id") != imdb_id
        or not isinstance(gallery.get("posters"), list)
    ):
        raise HTTPException(502, "IMDb returned an invalid poster gallery")
    unique = {}
    for item in gallery["posters"][:51]:
        if not isinstance(item, dict):
            continue
        url, thumbnail = amazon_poster(item.get("url")), amazon_poster(item.get("thumbnail_url"))
        if url and thumbnail:
            unique.setdefault(
                poster_key(url),
                {
                    "url": url,
                    "thumbnail_url": thumbnail,
                    "label": str(item.get("label", "IMDb poster"))[:120],
                },
            )
    return {
        "posters": list(unique.values()),
        "source_url": f"https://www.imdb.com/title/{imdb_id}/",
        "provider": "imdb",
        "page": 0,
        "has_more": False,
        "warnings": gallery.get("warnings", []),
    }
