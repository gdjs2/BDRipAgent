"""Find poster alternatives at the current, identity-checked movie information URL."""

import asyncio
from urllib.parse import urlsplit
from uuid import UUID

import httpx
from fastapi import APIRouter, HTTPException, Query, Response
from pydantic import Field

from backend.app.release_description import GenerateDescription, generate_for_naming, request_ptgen, resource
from shared.db import session
from shared.posters import checked_image, poster_url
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

    _, _, canonical = resource(body.url)
    with session() as db:
        job = get_job(db, str(job_id))
        imdb_id, draft = job.imdb_id, dict(job.analysis.get("release_naming", {}))
    if draft.get("source_url") == canonical and draft.get("description"):
        generated = {"description": draft["description"], "source_url": canonical}
    else:
        generated = await generate_for_naming(GenerateDescription(url=canonical))
    check_identity(generated["description"], imdb_id)
    provider, ident, source_url = resource(generated["source_url"])
    posters, warnings, more = [], [], False
    current = poster_url(generated["description"])
    if current and body.page == 0:
        try:
            checked_image(current)
            posters.append({"url": current, "thumbnail_url": current, "label": "Provider default"})
        except ValueError:
            pass
    if provider in {"douban", "tmdb"}:
        try:
            gallery = await request_ptgen(f"/poster-gallery/{provider}/{ident}?page={body.page}")
            candidates = gallery.get("posters")
            if not isinstance(candidates, list):
                raise HTTPException(502, "The poster provider returned an invalid gallery")
            for item in candidates[:30]:
                try:
                    url = checked_image(item["url"])
                    thumbnail = checked_image(item["thumbnail_url"])
                except (ValueError, KeyError, TypeError):
                    continue
                posters.append(
                    {"url": url, "thumbnail_url": thumbnail, "label": str(item.get("label", "Poster"))[:120]}
                )
            more = gallery.get("has_more") is True and body.page < 9
        except HTTPException as error:
            if not posters:
                raise
            warnings.append(str(error.detail))
    else:
        warnings.append(
            "Only the current IMDb poster is available. Use a Douban or TMDB movie link to browse alternatives."
        )
    # CDN hosts and sizes can differ for the same Douban photograph.
    unique = {}
    for item in posters:
        key = item["url"].rsplit("/", 1)[-1] if ".doubanio.com/" in item["url"] else item["url"]
        unique[key] = item
    return {
        "posters": list(unique.values()),
        "source_url": source_url,
        "provider": provider,
        "page": body.page,
        "has_more": more,
        "warnings": warnings,
    }
