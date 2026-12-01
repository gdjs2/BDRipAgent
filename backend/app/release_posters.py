"""Browse independent IMDb and Douban poster galleries for a verified movie."""

import asyncio
import json
import time
from collections import OrderedDict
from typing import Literal
from urllib.parse import urlsplit
from uuid import UUID

import httpx
from fastapi import APIRouter, HTTPException, Query, Response
from pydantic import Field
from starlette.concurrency import run_in_threadpool

from backend.app.movie_metadata import IMDbLookupError, fetch_movie, lookup_imdb
from backend.app.release_description import GenerateDescription, request_ptgen, resource
from backend.app.release_movie_ids import provider_ids, resolve_movie_ids, saved_movie_ids
from shared.config import get_settings
from shared.db import session
from shared.paths import contained
from shared.posters import amazon_poster, checked_image, image_variants, poster_key, release_poster

router = APIRouter()
MAX_IMAGE_BYTES = 12 * 1024 * 1024
_galleries = OrderedDict()
_identities = OrderedDict()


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
                for variant in image_variants(url):
                    async with client.stream(
                        "GET",
                        variant,
                        headers={
                            "Referer": referer,
                            "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
                        },
                    ) as response:
                        kind = response.headers.get("content-type", "").split(";", 1)[0].lower()
                        if response.status_code != 200 or kind not in {
                            "image/jpeg",
                            "image/png",
                            "image/webp",
                        }:
                            continue
                        declared = response.headers.get("content-length", "")
                        if declared.isdigit() and int(declared) > MAX_IMAGE_BYTES:
                            raise HTTPException(502, "This poster exceeds the image preview size limit")
                        data = bytearray()
                        async for chunk in response.aiter_bytes():
                            data.extend(chunk)
                            if len(data) > MAX_IMAGE_BYTES:
                                raise HTTPException(502, "This poster exceeds the image preview size limit")
                        break
                else:
                    raise HTTPException(502, "This poster image could not be loaded from its provider")
    except (httpx.HTTPError, TimeoutError):
        raise HTTPException(502, "The poster image provider is unavailable. Try another poster.") from None
    return Response(
        bytes(data),
        media_type=kind,
        headers={"Cache-Control": "private, max-age=3600", "X-Content-Type-Options": "nosniff"},
    )


class FindPosters(GenerateDescription):
    provider: Literal["imdb", "douban"] = "imdb"
    page: int = Field(default=0, ge=0, le=999, strict=True)


def movie_context(job_id):
    from backend.app.release_defaults import analysis_with_release_defaults
    from backend.app.services import get_job

    with session() as db:
        job = get_job(db, str(job_id))
        return job.imdb_id, analysis_with_release_defaults(db, job)


def cached_default_poster(job_id, imdb_id):
    """Use the renderer's verified movie cache for jobs created before covers were stored."""
    try:
        path = contained(
            get_settings().workspace_root, f"{job_id}/release-cache/movie-metadata.json", exists=True
        )
        if path.stat().st_size > 2 * 1024 * 1024:
            return ""
        record = json.loads(path.read_text())
        if not isinstance(record, dict) or record.get("imdb_id") != imdb_id:
            return ""
        metadata = record.get("metadata")
        if not isinstance(metadata, dict):
            return ""
        imdb_url = metadata.get("imdb_url")
        if not isinstance(imdb_url, str):
            return ""
        provider, ident, _ = resource(imdb_url)
        if provider == "imdb" and ident == imdb_id:
            return amazon_poster(metadata.get("poster_url"))
    except (OSError, ValueError, TypeError):
        pass
    return ""


@router.get("/jobs/{job_id}/release/default-poster")
async def default_poster(job_id: UUID):
    from backend.app.services import get_job

    with session() as db:
        job = get_job(db, str(job_id))
        imdb_id = job.imdb_id
        metadata = job.imdb_metadata or {}
        cover = amazon_poster(metadata.get("poster_url")) if metadata.get("imdb_id") == imdb_id else ""
    if not cover and imdb_id:
        cover = cached_default_poster(job_id, imdb_id)
    if cover or not imdb_id:
        return {"imdb_id": imdb_id, "poster_url": cover}
    try:
        metadata = await run_in_threadpool(lookup_imdb, imdb_id)
    except IMDbLookupError as error:
        raise HTTPException(
            error.status_code, "IMDb's default poster is unavailable. Your selected poster is unchanged."
        ) from None
    return {"imdb_id": imdb_id, "poster_url": amazon_poster(metadata.get("poster_url"))}


@router.get("/jobs/{job_id}/release/movie-ids")
async def movie_ids(job_id: UUID):
    imdb_id, analysis = movie_context(job_id)
    key = (
        str(job_id),
        imdb_id,
        json.dumps({k: analysis.get(k) for k in ("release_details", "release_naming")}, sort_keys=True),
    )
    cached = _identities.get(key)
    if cached and cached[0] > time.monotonic():
        return cached[1]
    result = await resolve_movie_ids(imdb_id, analysis)
    _identities[key] = (time.monotonic() + 60, result)
    while len(_identities) > 128:
        _identities.popitem(last=False)
    return result


@router.post("/jobs/{job_id}/release/posters")
async def find(job_id: UUID, body: FindPosters):
    provider, ident, _ = resource(body.url)
    imdb_id, analysis = movie_context(job_id)
    ids = saved_movie_ids(imdb_id, analysis)
    if provider == "imdb":
        if ids["imdb_id"] and ids["imdb_id"] != ident:
            raise ValueError("The movie link belongs to a different IMDb title.")
        ids["imdb_id"] = ident
    elif ids.get(provider + "_id") != ident or not ids["imdb_id"]:
        crossrefs = await provider_ids(provider, ident)
        if ids["imdb_id"] and crossrefs.get("imdb_id") != ids["imdb_id"]:
            raise ValueError("The movie link could not be verified against this job's IMDb title.")
        ids.update(crossrefs)
    if body.provider == "douban":
        if not ids["douban_id"]:
            ids = await resolve_movie_ids(ids["imdb_id"], analysis)
        if not ids["douban_id"]:
            raise HTTPException(
                404, "No verified Douban page was found. Generate PT-Gen from this movie's Douban link first."
            )
        gallery = await request_ptgen(f"/poster-gallery/douban/{ids['douban_id']}?page={body.page}")
        if (
            not isinstance(gallery.get("posters"), list)
            or gallery.get("source_url") != f"https://movie.douban.com/subject/{ids['douban_id']}/"
        ):
            raise HTTPException(502, "Douban returned an invalid poster gallery")
        unique = {}
        for item in gallery["posters"]:
            if not isinstance(item, dict):
                continue
            url, thumbnail = release_poster(item.get("url")), release_poster(item.get("thumbnail_url"))
            if (
                url
                and thumbnail
                and urlsplit(url).hostname.endswith(".doubanio.com")
                and urlsplit(thumbnail).hostname.endswith(".doubanio.com")
            ):
                unique.setdefault(
                    poster_key(url),
                    {
                        "url": url,
                        "thumbnail_url": thumbnail,
                        "label": str(item.get("label", "Douban poster"))[:120],
                    },
                )
        return {
            "posters": list(unique.values()),
            "source_url": gallery["source_url"],
            "provider": "douban",
            "page": body.page,
            "has_more": bool(gallery.get("has_more")),
            "warnings": [],
        }
    imdb_id = ids["imdb_id"]
    if not imdb_id:
        raise ValueError("Enter this movie's IMDb URL to browse IMDb posters.")
    try:
        key = (str(job_id), imdb_id)
        cached = _galleries.get(key)
        if cached and cached[0] > time.monotonic():
            gallery = cached[1]
            _galleries.move_to_end(key)
        else:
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
    _galleries[key] = (time.monotonic() + 300, gallery)
    while len(_galleries) > 16:
        _galleries.popitem(last=False)
    unique = {}
    for item in gallery["posters"]:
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
        "posters": list(unique.values())[body.page * 30 : (body.page + 1) * 30],
        "source_url": f"https://www.imdb.com/title/{imdb_id}/",
        "provider": "imdb",
        "default_poster_url": amazon_poster(gallery.get("default_poster_url")),
        "page": body.page,
        "has_more": len(unique) > (body.page + 1) * 30,
        "warnings": gallery.get("warnings", []),
    }
