"""Authenticated control and viewer authorization for the dedicated Douban profile."""

from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, HTTPException, Request, Response

from backend.app.release_description import request_ptgen
from shared.config import get_settings

router = APIRouter(prefix="/douban/session")


def same_origin(request):
    origin = request.headers.get("x-viewer-origin") or request.headers.get("origin")
    host = (
        request.headers.get("x-viewer-host")
        or request.headers.get("x-forwarded-host")
        or request.headers.get("host")
    )
    if origin:
        parsed = urlsplit(origin)
        if parsed.scheme not in {"http", "https"} or parsed.netloc.lower() != (host or "").lower():
            raise HTTPException(403, "Open the Douban login browser from this website")


async def browser_call(path, method="GET"):
    settings = get_settings()
    token = settings.ptgen_api_token.get_secret_value()
    if not token:
        raise HTTPException(503, "The Douban login service is not configured")
    try:
        async with httpx.AsyncClient(timeout=40, trust_env=False, follow_redirects=False) as client:
            response = await client.request(
                method,
                settings.douban_browser_url.rstrip("/") + path,
                headers={"Authorization": f"Bearer {token}"},
            )
        if response.status_code != 200:
            raise HTTPException(503, "The Douban login browser is unavailable. Try reconnecting.")
        data = response.json()
        if not isinstance(data, dict):
            raise ValueError()
        # Never forward a browser profile or cookie value through the public API.
        return {
            key: data.get(key)
            for key in (
                "browser_open",
                "viewer_active",
                "cookie_saved",
                "last_sync",
                "last_error",
                "login_required",
            )
        }
    except (httpx.HTTPError, ValueError):
        raise HTTPException(503, "The Douban login browser is unavailable. Try reconnecting.") from None


async def snapshot():
    try:
        result = await browser_call("/status")
    except HTTPException:
        return {"available": False}
    try:
        health = await request_ptgen("/health", timeout=5)
        value = health.get("capabilities", {}).get("doubanCookieStatus")
    except HTTPException:
        value = "unknown"
    valid = (
        False
        if result.get("login_required")
        else True
        if value == "valid"
        else False
        if value == "invalid"
        else None
    )
    return {"available": True, **result, "cookie_valid": valid}


@router.get("")
async def status(response: Response):
    response.headers["Cache-Control"] = "no-store"
    return await snapshot()


@router.get("/authorize", status_code=204)
async def authorize_viewer(request: Request):
    same_origin(request)
    data = await browser_call("/status")
    if not data.get("viewer_active"):
        raise HTTPException(403, "Start or reconnect the Douban login browser first")
    return Response(status_code=204)


@router.post("/start")
async def start(request: Request):
    same_origin(request)
    await browser_call("/start", "POST")
    return await snapshot()


@router.post("/sync")
async def sync(request: Request):
    same_origin(request)
    await browser_call("/sync", "POST")
    warning = None
    try:
        await request_ptgen("/api/douban/cookie-status?refresh=1", timeout=25)
    except HTTPException as error:
        warning = error.detail
    result = await snapshot()
    if warning:
        result["warning"] = warning
    return result


@router.post("/finish")
async def finish(request: Request):
    same_origin(request)
    await browser_call("/finish", "POST")
    return await snapshot()


@router.delete("")
async def forget(request: Request):
    same_origin(request)
    await browser_call("/session", "DELETE")
    return await snapshot()
