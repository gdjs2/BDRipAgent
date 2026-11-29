import httpx
import pytest
from pydantic import SecretStr

from backend.app import douban_session


@pytest.fixture
def connected(monkeypatch):
    state = {
        "browser_open": True,
        "viewer_active": True,
        "cookie_saved": True,
        "last_sync": "2026-11-29T00:00:00Z",
        "last_error": None,
    }
    calls = []

    async def browser(path, method="GET"):
        calls.append((path, method))
        if path == "/session" and method == "DELETE":
            state.update(browser_open=False, viewer_active=False, cookie_saved=False)
        return dict(state)

    async def ptgen(path, **kwargs):
        assert path in {"/health", "/api/douban/cookie-status?refresh=1"}
        return {"capabilities": {"doubanCookieStatus": "valid" if state["cookie_saved"] else "unconfigured"}}

    monkeypatch.setattr(douban_session, "browser_call", browser)
    monkeypatch.setattr(douban_session, "request_ptgen", ptgen)
    return state, calls


def test_login_controls_status_and_forget_require_authenticated_operator(client, connected):
    state, calls = connected
    assert client.get("/api/douban/session").json()["cookie_valid"] is True
    assert client.get("/api/douban/session/authorize").status_code == 204
    for action in ["start", "sync", "finish"]:
        assert client.post(f"/api/douban/session/{action}").status_code == 200
    response = client.delete("/api/douban/session")
    assert not response.json()["cookie_saved"]
    assert ("/session", "DELETE") in calls
    assert client.get("/api/douban/session/authorize").status_code == 403
    client.headers.clear()
    assert client.get("/api/douban/session").status_code == 401
    assert client.get("/api/douban/session/authorize").status_code == 401
    for action in ["start", "sync", "finish"]:
        assert client.post(f"/api/douban/session/{action}").status_code == 401
    assert client.delete("/api/douban/session").status_code == 401


def test_viewer_and_mutations_reject_cross_origin_requests(client, connected):
    headers = {"Origin": "https://evil.example"}
    assert client.get("/api/douban/session/authorize", headers=headers).status_code == 403
    for action in ["start", "sync", "finish"]:
        assert client.post(f"/api/douban/session/{action}", headers=headers).status_code == 403
    assert client.delete("/api/douban/session", headers=headers).status_code == 403
    assert (
        client.get(
            "/api/douban/session/authorize",
            headers={"X-Viewer-Origin": "http://localhost:8080", "X-Viewer-Host": "localhost:8080"},
        ).status_code
        == 204
    )
    assert (
        client.post(
            "/api/douban/session/start",
            headers={"Origin": "https://movies.example", "X-Forwarded-Host": "movies.example"},
        ).status_code
        == 200
    )


def test_browser_login_redirect_overrides_old_cached_cookie_health(client, connected):
    state, _ = connected
    state["login_required"] = True
    assert client.get("/api/douban/session").json()["cookie_valid"] is False


def test_private_browser_responses_are_filtered(client, environment, monkeypatch):
    environment.ptgen_api_token = SecretStr("private-internal-token")
    original = httpx.AsyncClient

    def response(request):
        assert request.url.host == "douban-browser"
        assert request.headers["Authorization"] == "Bearer private-internal-token"
        return httpx.Response(
            200,
            json={
                "browser_open": True,
                "viewer_active": True,
                "cookie_saved": True,
                "header": "private-cookie",
                "profile": {"password": "private-password"},
            },
        )

    monkeypatch.setattr(
        douban_session.httpx,
        "AsyncClient",
        lambda **kwargs: original(transport=httpx.MockTransport(response), **kwargs),
    )

    async def ptgen(*args, **kwargs):
        return {"capabilities": {}}

    monkeypatch.setattr(douban_session, "request_ptgen", ptgen)
    result = client.get("/api/douban/session")
    assert result.status_code == 200 and result.json()["available"]
    assert "private-cookie" not in result.text and "private-password" not in result.text
    assert "private-internal-token" not in result.text


def test_disconnected_service_is_recoverable_and_does_not_expose_errors(client, environment, monkeypatch):
    environment.ptgen_api_token = SecretStr("")
    assert client.get("/api/douban/session").json() == {"available": False}
    assert client.post("/api/douban/session/start").status_code == 503
