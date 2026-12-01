"""Fetch editable BBCode drafts from the private, pinned PT-Gen service."""

import asyncio
import json
import re
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import Field

from backend.app.schemas import StrictModel
from shared.config import get_settings
from shared.posters import poster_url, release_poster, without_poster

router = APIRouter(prefix="/release/description")
MAX_RESPONSE_BYTES = 2 * 1024 * 1024


class GenerateDescription(StrictModel):
    url: str = Field(min_length=1, max_length=2000)


def resource(value):
    value = value.strip()
    if re.fullmatch(r"tt\d{7,10}", value):
        value = f"https://www.imdb.com/title/{value}/"
    parsed = urlsplit(value)
    if (
        parsed.scheme not in {"http", "https"}
        or parsed.username
        or parsed.password
        or parsed.port is not None
        or any(c.isspace() or ord(c) < 32 for c in value)
    ):
        raise ValueError("Enter a Douban movie, IMDb title, or TMDB movie URL")
    patterns = {
        "movie.douban.com": ("douban", r"/subject/(\d+)/?", "https://movie.douban.com/subject/{}/"),
        "www.imdb.com": ("imdb", r"/title/(tt\d{7,10})/?", "https://www.imdb.com/title/{}/"),
        "imdb.com": ("imdb", r"/title/(tt\d{7,10})/?", "https://www.imdb.com/title/{}/"),
        "www.themoviedb.org": ("tmdb", r"/movie/(\d+)/?", "https://www.themoviedb.org/movie/{}"),
        "themoviedb.org": ("tmdb", r"/movie/(\d+)/?", "https://www.themoviedb.org/movie/{}"),
    }
    item = patterns.get(parsed.hostname)
    match = re.fullmatch(item[1], parsed.path) if item else None
    if not match:
        raise ValueError("Enter a Douban movie, IMDb title, or TMDB movie URL")
    provider, _, canonical = item
    ident = match[1]
    return provider, ident, canonical.format(ident)


async def request_ptgen(path, *, timeout=45):
    settings = get_settings()
    token = settings.ptgen_api_token.get_secret_value().strip()
    if not token:
        raise HTTPException(503, "The movie description service is not configured")
    try:
        async with asyncio.timeout(timeout):
            async with httpx.AsyncClient(timeout=timeout, trust_env=False, follow_redirects=False) as client:
                async with client.stream(
                    "GET", settings.ptgen_url.rstrip("/") + path, headers={"Authorization": f"Bearer {token}"}
                ) as response:
                    body = bytearray()
                    async for block in response.aiter_bytes():
                        body.extend(block)
                        if len(body) > MAX_RESPONSE_BYTES:
                            raise HTTPException(502, "The description service returned too much data")
                    try:
                        payload = json.loads(body)
                    except (ValueError, UnicodeDecodeError):
                        raise HTTPException(
                            502, "The description service returned an invalid response"
                        ) from None
    except (TimeoutError, httpx.TimeoutException):
        raise HTTPException(
            504, "Movie description generation timed out. Your existing text is unchanged."
        ) from None
    except httpx.HTTPError:
        raise HTTPException(503, "The movie description service is unavailable. Try again shortly.") from None
    if not isinstance(payload, dict):
        raise HTTPException(502, "The description service returned an invalid response")
    symbol = payload.get("error", {}).get("type") if isinstance(payload.get("error"), dict) else None
    if response.status_code in {401, 403} and symbol == "UNAUTHORIZED":
        raise HTTPException(503, "The description service credentials need updating on the server")
    if response.status_code != 200 or payload.get("code") != 20000:
        messages = {
            "CONFIG_REQUIRED": "This provider needs credentials on the server before it can generate descriptions.",
            "DOUBAN_COOKIE_EXPIRED": "The Douban login has expired. Reconnect Douban in System settings and try again.",
            "UPSTREAM_BLOCKED": "The metadata provider blocked the request. Try again later or use another provider.",
            "NOT_FOUND": "No movie was found at that link. Check the link and try again.",
            "RATE_LIMITED": "Too many description requests. Please wait a minute and try again.",
        }
        raise HTTPException(
            429 if symbol == "RATE_LIMITED" else 502,
            messages.get(symbol, "Movie information could not be fetched. Your existing text is unchanged."),
        )
    data = payload.get("data")
    if not isinstance(data, dict):
        raise HTTPException(502, "The description service returned an invalid response")
    return data


@router.get("/status")
async def status():
    try:
        data = await request_ptgen("/api/config", timeout=5)
    except HTTPException:
        return {"available": False}
    sources = data.get("sources", {})
    return {
        "available": True,
        "douban_cookie": bool(sources.get("douban", {}).get("cookie")),
        "tmdb_key": bool(sources.get("tmdb")),
        "imdb_cookie": bool(sources.get("imdb", {}).get("cookie")),
    }


@router.post("")
async def generate(body: GenerateDescription):
    provider, ident, canonical = resource(body.url)
    path = f"/api/v1/{provider}/{ident}" + ("?type=movie" if provider == "tmdb" else "")
    data = await request_ptgen(path)
    text = data.get("format")
    if not isinstance(text, str):
        raise HTTPException(502, "The provider returned no movie description")
    text = text.replace("\r\n", "\n").strip()
    if not text or len(text) > 100000 or any(ord(c) < 32 and c not in "\n\t" for c in text):
        raise HTTPException(502, "The provider returned an empty or invalid movie description")
    selected = release_poster(poster_url(text))
    return {
        "description": without_poster(text),
        "poster_url": selected,
        "source_url": canonical,
        "provider": provider,
    }


async def generate_for_naming(body: GenerateDescription):
    """Prefer verified Chinese metadata when an IMDb extraction only contains English."""
    provider, ident, _ = resource(body.url)
    if provider != "imdb":
        return await generate(body)
    original_error = None
    try:
        generated = await generate(body)
    except HTTPException as error:
        original_error, generated = error, None
    if generated and re.search(
        r"(?m)^[◎◉][\s　]*(?:译|片)[\s　]*名[^\n]*[\u3400-\u9fff]", generated["description"]
    ):
        return generated
    try:
        found = await request_ptgen(f"/api/douban/search?q={ident}&limit=2")
        items = found.get("items", [])
        if not isinstance(items, list):
            items = []
        seen = set()
        for item in items[:2]:
            sid = str(item.get("sid", "")) if isinstance(item, dict) else ""
            if not re.fullmatch(r"\d{1,12}", sid) or sid in seen:
                continue
            seen.add(sid)
            try:
                candidate = await generate(
                    GenerateDescription(url=f"https://movie.douban.com/subject/{sid}/")
                )
            except HTTPException:
                continue
            # Search ranking alone is never sufficient evidence of identity.
            ids = set(re.findall(r"imdb\.com/title/(tt\d{7,10})", candidate["description"], re.I))
            if ids == {ident}:
                return candidate
    except HTTPException:
        pass  # Keep usable IMDb text; naming can request human review.
    if generated is None:
        raise original_error
    return {
        **generated,
        "naming_warnings": [
            "Chinese movie information could not be verified on Douban. If the name is unavailable, "
            "connect Douban in System settings and generate the description from a Douban movie link, "
            "or enter the Chinese name yourself."
        ],
    }
