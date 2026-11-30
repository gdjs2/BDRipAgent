import time

import pytest
from fastapi import HTTPException
from starlette.requests import Request

from backend.app.auth import authenticated, issue_cookie


def test_non_ascii_login_is_rejected_without_server_error(client):
    client.headers.clear()
    response = client.post("/api/session", json={"token": "错误的访问令牌"})
    assert response.status_code == 401


def test_unpaired_surrogate_login_is_rejected(client):
    client.headers.clear()
    response = client.post(
        "/api/session", content=b'{"token":"\\ud800"}', headers={"Content-Type": "application/json"}
    )
    assert response.status_code == 401


def test_unicode_configured_token_can_issue_a_session(client, environment):
    client.headers.clear()
    environment.api_token = "unicode-access-token-令牌-with-24-characters"
    assert client.post("/api/session", json={"token": environment.api_token}).status_code == 200
    assert client.get("/api/config").status_code == 200


@pytest.mark.parametrize(
    "headers",
    [
        [(b"authorization", b"Bearer invalid-\xff")],
        [(b"cookie", f"movie_session={int(time.time()) + 3600}.nonce.".encode() + b"\xff")],
    ],
)
def test_non_ascii_authentication_headers_are_rejected(environment, headers):
    request = Request({"type": "http", "headers": headers})
    with pytest.raises(HTTPException) as error:
        authenticated(request)
    assert error.value.status_code == 401


@pytest.mark.parametrize(
    "path", ["/select", "/classify-subtitles", "/review-tracks", "/discover-subtitles", "/name-release"]
)
def test_non_ascii_internal_credentials_are_rejected(environment, path):
    from fastapi.testclient import TestClient

    from agent.main import app

    with TestClient(app) as client:
        response = client.post(
            path,
            headers={b"authorization": b"Bearer invalid-\xff"},
            json={
                "job_id": "00000000-0000-0000-0000-000000000001",
                "task_id": "00000000-0000-0000-0000-000000000002",
                **({"track_id": 0} if path == "/classify-subtitles" else {}),
            },
        )
    assert response.status_code == 401


def test_valid_cookie_still_authenticates(environment):
    cookie = issue_cookie()
    request = Request({"type": "http", "headers": [(b"cookie", f"movie_session={cookie}".encode())]})
    assert authenticated(request) == "operator"
