"""Resolve platform IDs using explicit links and verified provider cross-references."""

import asyncio
import re

from fastapi import HTTPException

from backend.app.release_description import request_ptgen, resource

PATTERNS = {
    "imdb_id": r"https?://(?:www\.)?imdb\.com/title/(tt\d{7,10})(?!\d)",
    "douban_id": r"https?://movie\.douban\.com/subject/(\d{1,12})(?!\d)",
    "tmdb_id": r"https?://(?:www\.)?themoviedb\.org/movie/(\d{1,12})(?!\d)",
}


def text_ids(text):
    result = {}
    for key, pattern in PATTERNS.items():
        found = set(re.findall(pattern, text, re.I))
        if len(found) == 1:
            result[key] = found.pop().lower()
    return result


def data_ids(data, provider=None, ident=None):
    result = text_ids(str(data.get("format", "")))
    imdb = str(data.get("imdb_id", ""))
    if re.fullmatch(r"tt\d{7,10}", imdb, re.I):
        result["imdb_id"] = imdb.lower()
    tmdb = re.fullmatch(r"(?:movie[/:])?(\d{1,12})", str(data.get("tmdb_id", "")))
    if tmdb:
        result["tmdb_id"] = tmdb[1]
    if provider and ident:
        result[provider + "_id"] = ident
    return result


def saved_movie_ids(imdb_id, analysis):
    result = {"imdb_id": imdb_id, "tmdb_id": None, "douban_id": None}
    draft = analysis.get("release_naming") or {}
    descriptions = [
        (analysis.get("release_details") or {}).get("movie_description", ""),
        draft.get("description", ""),
    ]
    for description in descriptions:
        parsed = text_ids(description)
        if imdb_id and parsed.get("imdb_id") != imdb_id:
            continue
        for key, ident in parsed.items():
            if not result[key]:
                result[key] = ident
    if draft.get("source_url"):
        try:
            provider, ident, _ = resource(draft["source_url"])
        except ValueError:
            pass
        else:
            parsed = text_ids(draft.get("description", ""))
            if not imdb_id or parsed.get("imdb_id") == imdb_id:
                result[provider + "_id"] = result[provider + "_id"] or ident
    return result


async def provider_ids(provider, ident):
    suffix = "?type=movie&full=false" if provider == "tmdb" else "?full=false"
    data = await request_ptgen(f"/api/v1/{provider}/{ident}{suffix}", timeout=10)
    return data_ids(data, provider, ident)


async def find_douban(imdb_id):
    data = await request_ptgen(f"/api/douban/search?q={imdb_id}&limit=3", timeout=10)
    items = data.get("items", [])
    if not isinstance(items, list):
        return {}
    for item in items[:3]:
        ident = str(item.get("sid", "")) if isinstance(item, dict) else ""
        if not re.fullmatch(r"\d{1,12}", ident):
            continue
        try:
            crossrefs = await provider_ids("douban", ident)
        except HTTPException:
            continue
        if crossrefs.get("imdb_id") == imdb_id:
            return crossrefs
    return {}


async def resolve_movie_ids(imdb_id, analysis):
    result = saved_movie_ids(imdb_id, analysis)
    # Explicit source links can establish IMDb identity for manually created jobs.
    known = [
        (provider, result[provider + "_id"]) for provider in ("douban", "tmdb") if result[provider + "_id"]
    ]
    if not result["imdb_id"]:
        responses = await asyncio.gather(*(provider_ids(*item) for item in known), return_exceptions=True)
        for response in responses:
            if isinstance(response, dict):
                for key, ident in response.items():
                    result[key] = result[key] or ident
    if not result["imdb_id"]:
        return result
    anchor = result["imdb_id"]
    requests = []
    if not result["douban_id"]:
        requests.append(find_douban(anchor))
    if not result["tmdb_id"]:
        # TMDB's official external-ID endpoint avoids title matching entirely.
        requests.append(request_ptgen(f"/movie-identities/imdb/{anchor}", timeout=10))
    responses = await asyncio.gather(*requests, return_exceptions=True)
    for response in responses:
        if not isinstance(response, dict) or response.get("imdb_id") != anchor:
            continue
        for key in ("douban_id", "tmdb_id"):
            value = response.get(key)
            if not result[key] and isinstance(value, str) and re.fullmatch(r"\d{1,12}", value):
                result[key] = value
    return result
