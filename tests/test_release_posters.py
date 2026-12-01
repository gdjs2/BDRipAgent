import httpx
import pytest

from backend.app import release_posters
from backend.app.movie_metadata import IMDbLookupError
from shared.db import session
from shared.models import MovieJob
from shared.posters import amazon_poster, checked_image, poster_url, separate_poster, without_poster

DEFAULT = "https://m.media-amazon.com/images/M/MV5B111@._V1_.jpg"
ALTERNATIVE = "https://m.media-amazon.com/images/M/MV5B222@._V1_.jpg"
DOUBAN = "https://img9.doubanio.com/view/photo/l/public/p111.jpg"
DESCRIPTION = (
    f"[img]{DEFAULT}[/img]\n\n◎片　　名　测试电影\nhttps://www.imdb.com/title/tt27811632/\n\n用户修改的简介。"
)


def test_poster_processing_preserves_body_and_inline_images():
    assert poster_url(DESCRIPTION) == DEFAULT
    assert without_poster(DESCRIPTION) == DESCRIPTION.split("\n\n", 1)[1]
    centered = f"[center][img]{DEFAULT}[/img][/center]\n\nText [img]{ALTERNATIVE}[/img]"
    assert poster_url(centered) == DEFAULT
    assert without_poster(centered) == f"Text [img]{ALTERNATIVE}[/img]"
    body = f"[center][img]{DEFAULT}[/img]\nMy centered text[/center]"
    assert without_poster(body) == body
    for value in [
        "http://127.0.0.1/a.jpg",
        "https://evil.example/a.jpg",
        DEFAULT + "[img]",
        "https://user:secret@img9.doubanio.com/a.jpg",
    ]:
        with pytest.raises(ValueError):
            checked_image(value)


@pytest.mark.parametrize("cover", [DEFAULT, DOUBAN, "https://image.tmdb.org/t/p/original/a.jpg"])
def test_legacy_poster_preserves_only_imdb_overrides_and_keeps_explicit_selections(cover):
    description = f"[img]{cover}[/img]\n\nBody [img]{DOUBAN}[/img]"
    legacy = separate_poster({"movie_description": description})
    assert legacy["movie_description"] == f"Body [img]{DOUBAN}[/img]"
    assert legacy.get("poster_url", "") == (cover if cover == DEFAULT else "")
    for selected in ("", DOUBAN):
        explicit = separate_poster({"movie_description": description, "poster_url": selected})
        assert explicit["poster_url"] == selected


def setup_movie(new_job):
    ident = new_job["id"]
    with session() as db:
        job = db.get(MovieJob, ident)
        job.imdb_id = "tt27811632"
        job.analysis = {
            **job.analysis,
            "release_naming": {
                "source_url": "https://movie.douban.com/subject/26967871/",
                "description": DESCRIPTION,
            },
        }
        db.commit()
    return ident


def test_supported_provider_posters_can_override_the_release_cover():
    from worker.adapters.release_runner import release_poster

    for value in [
        "https://m.media-amazon.com.evil/a.jpg",
        "",
    ]:
        assert amazon_poster(value) == ""
        assert release_poster(value, DEFAULT) == DEFAULT
    assert amazon_poster(ALTERNATIVE) == ALTERNATIVE
    assert release_poster(ALTERNATIVE, DEFAULT) == ALTERNATIVE
    assert release_poster(DOUBAN, DEFAULT) == DOUBAN
    assert (
        release_poster("https://image.tmdb.org/t/p/original/a.jpg", DEFAULT)
        == "https://image.tmdb.org/t/p/original/a.jpg"
    )


def test_gallery_failure_keeps_imdb_default_and_does_not_use_douban(client, new_job, monkeypatch):
    ident = setup_movie(new_job)
    with session() as db:
        job = db.get(MovieJob, ident)
        job.analysis = {
            **job.analysis,
            "release_naming": {
                "source_url": "https://movie.douban.com/subject/26967871/",
                "description": DESCRIPTION.replace(DEFAULT, DOUBAN),
            },
        }
        db.commit()
    monkeypatch.setattr(
        release_posters,
        "fetch_movie",
        lambda *a, **k: {
            "imdb_id": "tt27811632",
            "posters": [{"url": DEFAULT, "thumbnail_url": DEFAULT}],
            "warnings": ["Gallery unavailable"],
        },
    )
    result = client.post(
        f"/api/jobs/{ident}/release/posters", json={"url": "https://movie.douban.com/subject/26967871/"}
    )
    assert result.status_code == 200
    assert [p["url"] for p in result.json()["posters"]] == [DEFAULT]
    assert result.json()["warnings"]


def test_gallery_identity_mismatch_is_rejected(client, new_job, monkeypatch):
    ident = setup_movie(new_job)
    monkeypatch.setattr(
        release_posters, "fetch_movie", lambda *a, **k: {"imdb_id": "tt1234567", "posters": []}
    )
    assert client.post(f"/api/jobs/{ident}/release/posters", json={"url": "tt27811632"}).status_code == 502


def test_poster_subprocess_retains_flushed_default_on_gallery_timeout(monkeypatch):
    import json
    import subprocess

    from backend.app import movie_metadata

    payload = {"imdb_id": "tt27811632", "posters": [{"url": DEFAULT}], "warnings": []}

    def timeout(argv, **kwargs):
        assert argv[-1] == "--posters" and "-I" in argv
        raise subprocess.TimeoutExpired(argv, 25, output=(json.dumps(payload) + "\n").encode())

    monkeypatch.setattr(movie_metadata.subprocess, "run", timeout)
    result = movie_metadata.fetch_movie("tt27811632", posters=True)
    assert result["posters"] == payload["posters"] and result["warnings"]


def test_imdb_gallery_includes_only_posters_and_retains_default_on_errors(capsys):
    import json
    from types import SimpleNamespace

    from backend.app.imdb_provider import posters

    movie = SimpleNamespace(imdbId="tt27811632", cover_url=DEFAULT)
    gallery = SimpleNamespace(
        imdb_id="27811632",
        items=[
            SimpleNamespace(type="poster", url=ALTERNATIVE, caption="Alternative poster"),
            SimpleNamespace(type="still_frame", url=DOUBAN, caption="A scene"),
        ],
    )
    provider = SimpleNamespace(get_media_gallery=lambda *a, **k: gallery)
    posters(provider, movie)
    result = json.loads(capsys.readouterr().out.splitlines()[-1])
    assert result["default_poster_url"] == DEFAULT
    assert [p["url"] for p in result["posters"]] == [DEFAULT, ALTERNATIVE]
    gallery.imdb_id = "1234567"
    posters(provider, movie)
    result = json.loads(capsys.readouterr().out.splitlines()[-1])
    assert [p["url"] for p in result["posters"]] == [DEFAULT] and result["warnings"]


def test_default_cover_reuses_job_metadata_without_gallery_or_ptgen(client, new_job, monkeypatch):
    ident = setup_movie(new_job)
    with session() as db:
        db.get(MovieJob, ident).imdb_metadata = {"imdb_id": "tt27811632", "poster_url": DEFAULT}
        db.commit()

    def unexpected(*args, **kwargs):
        pytest.fail("Stored IMDb cover should not trigger metadata or gallery lookup")

    monkeypatch.setattr(release_posters, "lookup_imdb", unexpected)
    monkeypatch.setattr(release_posters, "fetch_movie", unexpected)
    before = client.get(f"/api/jobs/{ident}").json()
    response = client.get(f"/api/jobs/{ident}/release/default-poster")
    assert response.status_code == 200 and response.json() == {"imdb_id": "tt27811632", "poster_url": DEFAULT}
    assert client.get(f"/api/jobs/{ident}").json() == before


def test_default_cover_uses_cached_imdb_lookup_for_legacy_jobs(client, new_job, monkeypatch):
    from backend.app import movie_metadata

    ident = setup_movie(new_job)
    movie_metadata.clear_metadata_cache()
    calls = []

    def fetch(imdb_id):
        calls.append(imdb_id)
        return {"imdb_id": imdb_id, "title": "Movie", "year": 2026, "poster_url": DEFAULT}

    monkeypatch.setattr(movie_metadata, "fetch_movie", fetch)
    for _ in range(2):
        result = client.get(f"/api/jobs/{ident}/release/default-poster")
        assert result.status_code == 200 and result.json()["poster_url"] == DEFAULT
    assert calls == ["tt27811632"]
    movie_metadata.clear_metadata_cache()
    client.headers.clear()
    assert client.get(f"/api/jobs/{ident}/release/default-poster").status_code == 401


@pytest.mark.parametrize("valid", [False, True])
def test_completed_job_default_reuses_only_same_movie_renderer_cache(
    client, new_job, environment, monkeypatch, valid
):
    import json

    ident = setup_movie(new_job)
    cache = environment.workspace_root / ident / "release-cache" / "movie-metadata.json"
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(
        json.dumps(
            {
                "imdb_id": "tt27811632" if valid else "tt9999999",
                "metadata": {"imdb_url": "https://www.imdb.com/title/tt27811632/", "poster_url": DEFAULT},
            }
        )
    )
    calls = []

    def lookup(imdb_id):
        calls.append(imdb_id)
        return {"poster_url": ALTERNATIVE}

    monkeypatch.setattr(release_posters, "lookup_imdb", lookup)
    result = client.get(f"/api/jobs/{ident}/release/default-poster")
    assert result.status_code == 200 and result.json()["poster_url"] == (DEFAULT if valid else ALTERNATIVE)
    assert calls == ([] if valid else ["tt27811632"])


def test_manual_job_without_imdb_has_no_automatic_cover(client, new_job, monkeypatch):
    monkeypatch.setattr(release_posters, "lookup_imdb", lambda *a: pytest.fail("Manual job fetched IMDb"))
    result = client.get(f"/api/jobs/{new_job['id']}/release/default-poster")
    assert result.status_code == 200 and result.json() == {"imdb_id": None, "poster_url": ""}


@pytest.mark.parametrize("imdb_url", [None, 123])
def test_default_cover_ignores_malformed_renderer_cache_url(
    client, new_job, environment, monkeypatch, imdb_url
):
    import json

    ident = setup_movie(new_job)
    cache = environment.workspace_root / ident / "release-cache" / "movie-metadata.json"
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(
        json.dumps({"imdb_id": "tt27811632", "metadata": {"imdb_url": imdb_url, "poster_url": ALTERNATIVE}})
    )
    monkeypatch.setattr(release_posters, "lookup_imdb", lambda *args: {"poster_url": DEFAULT})
    result = client.get(f"/api/jobs/{ident}/release/default-poster")
    assert result.status_code == 200 and result.json()["poster_url"] == DEFAULT


def test_poster_gallery_is_read_only_bound_to_current_movie_and_deduplicated(client, new_job, monkeypatch):
    ident = setup_movie(new_job)
    before = client.get(f"/api/jobs/{ident}").json()

    def request(imdb_id, *, posters):
        assert imdb_id == "tt27811632" and posters
        return {
            "imdb_id": imdb_id,
            "default_poster_url": DEFAULT,
            "posters": [
                {"url": DEFAULT, "thumbnail_url": DEFAULT, "label": "IMDb default"},
                {"url": DEFAULT.replace("._V1_", "._V1_SX300_"), "thumbnail_url": DEFAULT},
                {"url": ALTERNATIVE, "thumbnail_url": ALTERNATIVE, "label": "Alternative"},
                {"url": DOUBAN, "thumbnail_url": DOUBAN},
                {"url": "https://evil.example/a.jpg", "thumbnail_url": DEFAULT},
            ],
            "warnings": [],
        }

    monkeypatch.setattr(release_posters, "fetch_movie", request)
    response = client.post(
        f"/api/jobs/{ident}/release/posters", json={"url": "https://movie.douban.com/subject/26967871/"}
    )
    assert response.status_code == 200, response.text
    assert len(response.json()["posters"]) == 2 and not response.json()["has_more"]
    assert response.json()["source_url"] == "https://www.imdb.com/title/tt27811632/"
    assert response.json()["provider"] == "imdb"
    assert response.json()["default_poster_url"] == DEFAULT
    assert response.json()["posters"][0]["url"] == DEFAULT
    assert client.get(f"/api/jobs/{ident}").json() == before
    body = {
        "chinese_name": "测试电影",
        "source": "1080p Blu-ray",
        "tracker": "https://tracker.example/announce",
        "movie_description": DESCRIPTION.replace(DEFAULT, ALTERNATIVE),
    }
    saved = client.patch(f"/api/jobs/{ident}/release", json=body)
    assert saved.status_code == 200, saved.text
    details = saved.json()["analysis"]["release_details"]
    assert details["poster_url"] == ALTERNATIVE
    assert details["movie_description"] == without_poster(DESCRIPTION)


def test_posters_preserve_current_choice_when_provider_is_unavailable(client, new_job, monkeypatch):
    ident = setup_movie(new_job)

    def fail(*args, **kwargs):
        raise IMDbLookupError("Poster provider unavailable")

    monkeypatch.setattr(release_posters, "fetch_movie", fail)
    before = client.get(f"/api/jobs/{ident}").json()
    result = client.post(
        f"/api/jobs/{ident}/release/posters", json={"url": "https://movie.douban.com/subject/26967871/"}
    )
    assert result.status_code == 502
    assert client.get(f"/api/jobs/{ident}").json() == before


def test_poster_routes_reject_other_movies_arbitrary_urls_and_unauthenticated_requests(
    client, new_job, monkeypatch
):
    ident = setup_movie(new_job)

    for url in ["https://www.imdb.com/title/tt1234567/", "http://127.0.0.1/admin"]:
        assert client.post(f"/api/jobs/{ident}/release/posters", json={"url": url}).status_code == 409
    assert (
        client.post(
            f"/api/jobs/{ident}/release/posters", json={"url": "tt27811632", "page": 1000}
        ).status_code
        == 422
    )
    client.headers.clear()
    assert client.post(f"/api/jobs/{ident}/release/posters", json={"url": "tt27811632"}).status_code == 401


def test_poster_preview_sends_provider_referer_without_operator_credentials(client, monkeypatch):
    original = httpx.AsyncClient

    def response(request):
        assert request.headers["referer"] == "https://www.imdb.com/"
        assert "authorization" not in request.headers and "cookie" not in request.headers
        return httpx.Response(200, content=b"poster-bytes", headers={"content-type": "image/jpeg"})

    monkeypatch.setattr(
        release_posters.httpx,
        "AsyncClient",
        lambda **kw: original(transport=httpx.MockTransport(response), **kw),
    )
    result = client.get("/api/release/poster-image", params={"url": DEFAULT})
    assert result.status_code == 200 and result.content == b"poster-bytes"
    assert result.headers["cache-control"].startswith("private")
    assert (
        client.get("/api/release/poster-image", params={"url": "http://127.0.0.1/secret"}).status_code == 409
    )
    client.headers.clear()
    assert client.get("/api/release/poster-image", params={"url": DEFAULT}).status_code == 401


def test_douban_gallery_is_separate_paginated_and_bound_to_saved_movie(client, new_job, monkeypatch):
    ident = setup_movie(new_job)

    async def request(path):
        assert path == "/poster-gallery/douban/26967871?page=12"
        return {
            "posters": [
                {"url": DOUBAN, "thumbnail_url": DOUBAN, "label": "Chinese cover"},
                {"url": DEFAULT, "thumbnail_url": DEFAULT},
            ],
            "source_url": "https://movie.douban.com/subject/26967871/",
            "has_more": True,
        }

    monkeypatch.setattr(release_posters, "request_ptgen", request)
    result = client.post(
        f"/api/jobs/{ident}/release/posters", json={"url": "tt27811632", "provider": "douban", "page": 12}
    )
    assert result.status_code == 200, result.text
    assert result.json()["provider"] == "douban" and result.json()["page"] == 12
    assert result.json()["has_more"] and [item["url"] for item in result.json()["posters"]] == [DOUBAN]


def test_imdb_posters_are_not_truncated_to_fifty_and_pages_reuse_lookup(client, new_job, monkeypatch):
    ident = setup_movie(new_job)
    calls = []

    def fetch(imdb_id, **kwargs):
        calls.append(imdb_id)
        return {
            "imdb_id": imdb_id,
            "posters": [
                {"url": f"https://m.media-amazon.com/images/M/MV5B{i}@._V1_.jpg", "thumbnail_url": DEFAULT}
                for i in range(65)
            ],
        }

    monkeypatch.setattr(release_posters, "fetch_movie", fetch)
    pages = [
        client.post(f"/api/jobs/{ident}/release/posters", json={"url": "tt27811632", "page": page}).json()
        for page in range(3)
    ]
    assert [len(page["posters"]) for page in pages] == [30, 30, 5]
    assert [page["has_more"] for page in pages] == [True, True, False]
    assert len(calls) == 1


def test_poster_and_description_save_independently_and_legacy_covers_can_be_cleared(client, new_job):
    ident = setup_movie(new_job)
    body = {
        "chinese_name": "电影",
        "source": "Blu-ray",
        "tracker": "https://tracker.example/announce",
        "movie_description": DESCRIPTION,
        "poster_url": DOUBAN,
    }
    first = client.patch(f"/api/jobs/{ident}/release", json=body).json()["analysis"]["release_details"]
    assert first["poster_url"] == DOUBAN and first["movie_description"] == without_poster(DESCRIPTION)
    cleared = client.patch(f"/api/jobs/{ident}/release", json={**body, "poster_url": ""})
    details = cleared.json()["analysis"]["release_details"]
    assert details["poster_url"] == "" and details["movie_description"] == without_poster(DESCRIPTION)


def test_douban_proxy_retries_missing_size_with_referer_without_cookies(client, monkeypatch):
    original = httpx.AsyncClient
    calls = []

    def response(request):
        calls.append(str(request.url))
        assert request.headers["referer"] == "https://movie.douban.com/"
        assert "cookie" not in request.headers and "authorization" not in request.headers
        if "/photo/r/" not in request.url.path:
            return httpx.Response(404)
        return httpx.Response(200, content=b"original", headers={"content-type": "image/jpeg"})

    monkeypatch.setattr(
        release_posters.httpx,
        "AsyncClient",
        lambda **kw: original(transport=httpx.MockTransport(response), **kw),
    )
    result = client.get("/api/release/poster-image", params={"url": DOUBAN})
    assert result.status_code == 200 and result.content == b"original"
    assert len(calls) == 2


def test_imdb_poster_transport_follows_poster_only_cursor_pages():
    from types import SimpleNamespace

    from backend.app.imdb_provider import all_posters

    queries = []

    def request(headers, imdb_id, payload, url):
        queries.append(payload["query"])
        return {
            "data": {
                "title": {
                    "id": imdb_id,
                    "images": {
                        "edges": [{"node": {"type": "poster", "url": DEFAULT}}],
                        "pageInfo": {"endCursor": "next", "hasNextPage": len(queries) == 1},
                    },
                }
            }
        }

    def extended():
        pass

    def public():
        pass

    extended.__globals__["request_graphql_url"] = request
    extended.__globals__["GRAPHQL_URL"] = "https://caching.graphql.imdb.com/"
    public.__globals__["_get_extended_title_info"] = SimpleNamespace(__wrapped__=extended)
    provider = SimpleNamespace(get_media_gallery=SimpleNamespace(__wrapped__=public))
    pages = list(all_posters(provider, "tt27811632"))
    assert len(pages) == 2 and all('types: ["poster"]' in query for query in queries)
    assert 'after: "next"' in queries[1]


@pytest.mark.parametrize(
    "status,kind,length",
    [
        (302, "image/jpeg", "1"),
        (200, "text/html", "1"),
        (200, "image/jpeg", str(release_posters.MAX_IMAGE_BYTES + 1)),
    ],
)
def test_poster_preview_rejects_redirects_nonimages_and_oversized_bodies(
    client, monkeypatch, status, kind, length
):
    original = httpx.AsyncClient
    monkeypatch.setattr(
        release_posters.httpx,
        "AsyncClient",
        lambda **kw: original(
            transport=httpx.MockTransport(
                lambda request: httpx.Response(
                    status, content=b"x", headers={"content-type": kind, "content-length": length}
                )
            ),
            **kw,
        ),
    )
    assert client.get("/api/release/poster-image", params={"url": DEFAULT}).status_code == 502
