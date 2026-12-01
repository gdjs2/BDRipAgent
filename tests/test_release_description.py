from types import SimpleNamespace

import httpx
import pytest
from fastapi import HTTPException
from pydantic import SecretStr

from backend.app import release_description

DESCRIPTION = "◎译　　名　寂静的朋友\n◎片　　名　Silent Friend\n\n◎简　　介\n\n测试简介。"


def test_release_generation_fills_missing_description_without_mutating_saved_details(
    environment, monkeypatch
):
    from worker.pipeline.release import default_description

    environment.ptgen_api_token = SecretStr("test-internal-token")
    calls = []

    async def generate(body):
        calls.append(body.url)
        return {"description": DESCRIPTION}

    monkeypatch.setattr(release_description, "generate", generate)
    ctx = SimpleNamespace(
        settings=environment,
        job=SimpleNamespace(imdb_id="tt27811632"),
        progress=lambda *args, **kwargs: None,
        check=lambda: None,
    )
    saved = {"movie_description": "", "source": "1080p Blu-ray"}
    details, generated, warning = default_description(ctx, saved)
    assert generated and warning is None and calls == ["tt27811632"]
    assert details["movie_description"] == DESCRIPTION and saved["movie_description"] == ""


@pytest.mark.parametrize(
    "text,imdb,configured",
    [("My edited BBCode", "tt27811632", True), ("", None, True), ("", "tt27811632", False)],
)
def test_release_generation_preserves_edits_and_skips_unavailable_defaults(
    environment, monkeypatch, text, imdb, configured
):
    from worker.pipeline.release import default_description

    environment.ptgen_api_token = SecretStr("test-token" if configured else "")

    async def unexpected(*args, **kwargs):
        pytest.fail("Existing text or unavailable defaults must not fetch metadata")

    monkeypatch.setattr(release_description, "generate", unexpected)
    ctx = SimpleNamespace(settings=environment, job=SimpleNamespace(imdb_id=imdb))
    saved = {"movie_description": text}
    assert default_description(ctx, saved) == (saved, False, None)


def test_failed_default_description_keeps_release_fallback_and_warns(environment, monkeypatch):
    from worker.pipeline.release import default_description

    environment.ptgen_api_token = SecretStr("test-token")

    async def fail(*args):
        raise HTTPException(504, "private upstream diagnostics")

    monkeypatch.setattr(release_description, "generate", fail)
    ctx = SimpleNamespace(
        settings=environment,
        job=SimpleNamespace(imdb_id="tt27811632"),
        progress=lambda *args, **kwargs: None,
        check=lambda: None,
    )
    saved = {"movie_description": ""}
    details, generated, warning = default_description(ctx, saved)
    assert details == saved and not generated and "built-in" in warning
    assert "private upstream" not in warning


@pytest.mark.parametrize("from_draft", [False, True])
@pytest.mark.parametrize("saved_poster", [None, "", "https://image.tmdb.org/t/p/original/chosen.jpg"])
@pytest.mark.parametrize(
    "cover",
    [
        "https://img9.doubanio.com/view/photo/l_ratio_poster/public/p111.jpg",
        "https://m.media-amazon.com/images/M/MV5B111@._V1_.jpg",
    ],
)
def test_default_description_never_selects_ptgen_cover(
    environment, monkeypatch, from_draft, saved_poster, cover
):
    from worker.pipeline.release import default_description

    generated = {"description": f"[img]{cover}[/img]\n\n{DESCRIPTION}", "poster_url": cover}
    environment.ptgen_api_token = SecretStr("test-token")

    async def generate(body):
        return generated

    monkeypatch.setattr(release_description, "generate_for_naming", generate)
    ctx = SimpleNamespace(
        settings=environment,
        job=SimpleNamespace(
            imdb_id="tt27811632", analysis={"release_naming": generated} if from_draft else {}
        ),
        progress=lambda *args, **kwargs: None,
        check=lambda: None,
    )
    saved = {"movie_description": "", **({"poster_url": saved_poster} if saved_poster is not None else {})}
    result, filled, warning = default_description(ctx, saved)
    assert filled and warning is None and result["movie_description"] == DESCRIPTION
    assert result.get("poster_url", "") == (saved_poster or "")


def provider(monkeypatch, environment, handler):
    environment.ptgen_api_token = SecretStr("private-ptgen-test-token")
    original = httpx.AsyncClient
    monkeypatch.setattr(
        release_description.httpx,
        "AsyncClient",
        lambda **kw: original(transport=httpx.MockTransport(handler), **kw),
    )


@pytest.mark.parametrize(
    "url,path,source",
    [
        ("https://movie.douban.com/subject/26967871/?from=search", "/api/v1/douban/26967871", "douban"),
        ("tt27811632", "/api/v1/imdb/tt27811632", "imdb"),
        ("https://www.imdb.com/title/tt27811632/", "/api/v1/imdb/tt27811632", "imdb"),
        ("https://www.themoviedb.org/movie/550", "/api/v1/tmdb/550", "tmdb"),
    ],
)
def test_generator_uses_private_api_and_returns_editable_bbcode(
    client, environment, monkeypatch, url, path, source
):
    def handler(request):
        assert request.url.host == "ptgen" and request.url.path == path
        assert request.headers["Authorization"] == "Bearer private-ptgen-test-token"
        if source == "tmdb":
            assert request.url.params["type"] == "movie"
        return httpx.Response(
            200, json={"code": 20000, "data": {"format": DESCRIPTION, "cookie": "never exposed"}}
        )

    provider(monkeypatch, environment, handler)
    response = client.post("/api/release/description", json={"url": url})
    assert response.status_code == 200, response.text
    assert response.json()["description"] == DESCRIPTION
    assert response.json()["provider"] == source
    assert "never exposed" not in response.text and "private-ptgen" not in response.text


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/admin",
        "https://movie.douban.com.evil.example/subject/26967871/",
        "https://movie.douban.com@evil.example/subject/26967871/",
        "https://user:password@movie.douban.com/subject/26967871/",
        "https://movie.douban.com:8443/subject/26967871/",
        "file:///etc/passwd",
        "https://www.imdb.com/title/../../admin",
        "https://www.themoviedb.org/tv/1",
        "https://movie.douban.com/subject/26967871/\nprivate",
    ],
)
def test_generator_rejects_arbitrary_urls_without_contacting_service(client, monkeypatch, url):
    async def unexpected(*args, **kwargs):
        pytest.fail("Unvalidated resource URL reached PT-Gen")

    monkeypatch.setattr(release_description, "request_ptgen", unexpected)
    assert client.post("/api/release/description", json={"url": url}).status_code == 409


@pytest.mark.parametrize(
    "status,symbol,expected",
    [
        (401, "UNAUTHORIZED", 503),
        (403, "DOUBAN_COOKIE_EXPIRED", 502),
        (501, "CONFIG_REQUIRED", 502),
        (429, "RATE_LIMITED", 429),
        (403, "UPSTREAM_BLOCKED", 502),
        (404, "NOT_FOUND", 502),
        (500, "UNKNOWN", 502),
    ],
)
def test_upstream_errors_are_actionable_and_do_not_leak_secrets(
    client, environment, monkeypatch, status, symbol, expected
):
    provider(
        monkeypatch,
        environment,
        lambda _: httpx.Response(
            status,
            json={
                "code": 50000,
                "message": "private provider cookie",
                "error": {"type": symbol},
                "data": None,
            },
        ),
    )
    response = client.post("/api/release/description", json={"url": "tt27811632"})
    assert response.status_code == expected
    assert "private provider cookie" not in response.text


@pytest.mark.parametrize(
    "payload",
    [
        [],
        {"code": 20000, "data": None},
        {"code": 20000, "data": {"format": ""}},
        {"code": 20000, "data": {"format": "bad\x00text"}},
        {"code": 20000, "data": {"format": "x" * 100001}},
        {"code": 50000, "error": None},
    ],
)
def test_invalid_provider_payload_is_rejected(client, environment, monkeypatch, payload):
    provider(monkeypatch, environment, lambda _: httpx.Response(200, json=payload))
    assert client.post("/api/release/description", json={"url": "tt27811632"}).status_code == 502


@pytest.mark.parametrize("failure", ["timeout", "connection", "malformed", "oversized"])
def test_service_failures_preserve_saved_description(client, new_job, environment, monkeypatch, failure):
    def handler(request):
        if failure == "timeout":
            raise httpx.ReadTimeout("private URL")
        if failure == "connection":
            raise httpx.ConnectError("private URL")
        return httpx.Response(
            200,
            content=b"invalid"
            if failure == "malformed"
            else b"x" * (release_description.MAX_RESPONSE_BYTES + 1),
        )

    provider(monkeypatch, environment, handler)
    before = client.get(f"/api/jobs/{new_job['id']}").json()["analysis"]
    response = client.post("/api/release/description", json={"url": "tt27811632"})
    assert response.status_code == {"timeout": 504, "connection": 503}.get(failure, 502)
    assert client.get(f"/api/jobs/{new_job['id']}").json()["analysis"] == before


def test_generated_description_uses_existing_shared_save(client, new_job, environment, monkeypatch):
    provider(
        monkeypatch,
        environment,
        lambda _: httpx.Response(200, json={"code": 20000, "data": {"format": DESCRIPTION}}),
    )
    text = client.post("/api/release/description", json={"url": "tt27811632"}).json()["description"]
    body = {
        "chinese_name": "寂静的朋友",
        "source": "1080p Blu-ray AVC-GROUP",
        "tracker": "https://tracker.example/announce",
        "movie_description": text,
        "shared_revision": 0,
    }
    saved = client.patch(f"/api/jobs/{new_job['id']}/release", json=body)
    assert saved.status_code == 200, saved.text
    assert saved.json()["analysis"]["release_details"]["movie_description"] == DESCRIPTION


@pytest.mark.parametrize(
    "cover",
    [
        "https://img9.doubanio.com/view/photo/l_ratio_poster/public/p111.jpg",
        "https://image.tmdb.org/t/p/original/a.jpg",
    ],
)
def test_generated_cover_is_removed_without_changing_selected_poster(client, environment, monkeypatch, cover):
    provider(
        monkeypatch,
        environment,
        lambda _: httpx.Response(
            200, json={"code": 20000, "data": {"format": f"[img]{cover}[/img]\n\n{DESCRIPTION}"}}
        ),
    )
    result = client.post("/api/release/description", json={"url": "tt27811632"})
    assert result.status_code == 200
    assert result.json()["description"] == DESCRIPTION and result.json()["poster_url"] == ""


def test_status_exposes_only_configuration_flags_and_routes_require_auth(client, environment, monkeypatch):
    provider(
        monkeypatch,
        environment,
        lambda _: httpx.Response(
            200,
            json={
                "code": 20000,
                "data": {
                    "sources": {"douban": {"cookie": True}, "imdb": {"cookie": False}, "tmdb": True},
                    "secret": "hidden",
                },
            },
        ),
    )
    assert client.get("/api/release/description/status").json() == {
        "available": True,
        "douban_cookie": True,
        "imdb_cookie": False,
        "tmdb_key": True,
    }
    environment.ptgen_api_token = SecretStr("")
    assert client.get("/api/release/description/status").json() == {"available": False}
    client.headers.clear()
    assert client.get("/api/release/description/status").status_code == 401
    assert client.post("/api/release/description", json={"url": "tt27811632"}).status_code == 401
