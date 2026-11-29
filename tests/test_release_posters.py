import httpx
import pytest
from fastapi import HTTPException

from backend.app import release_posters
from shared.db import session
from shared.models import MovieJob
from shared.posters import checked_image, poster_url, without_poster

DEFAULT = "https://img9.doubanio.com/view/photo/m_ratio_poster/public/p111.jpg"
ALTERNATIVE = "https://img3.doubanio.com/view/photo/l/public/p222.jpg"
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


def test_poster_gallery_is_read_only_bound_to_current_movie_and_deduplicated(client, new_job, monkeypatch):
    ident = setup_movie(new_job)
    before = client.get(f"/api/jobs/{ident}").json()

    async def request(path):
        assert path == "/poster-gallery/douban/26967871?page=0"
        return {
            "posters": [
                {"url": DEFAULT.replace("m_ratio_poster", "l"), "thumbnail_url": DEFAULT, "label": "Main"},
                {"url": ALTERNATIVE, "thumbnail_url": ALTERNATIVE, "label": "Alternative"},
                {"url": "https://evil.example/a.jpg", "thumbnail_url": DEFAULT},
            ],
            "has_more": True,
        }

    monkeypatch.setattr(release_posters, "request_ptgen", request)
    response = client.post(
        f"/api/jobs/{ident}/release/posters", json={"url": "https://movie.douban.com/subject/26967871/"}
    )
    assert response.status_code == 200, response.text
    assert len(response.json()["posters"]) == 2 and response.json()["has_more"]
    assert client.get(f"/api/jobs/{ident}").json() == before
    body = {
        "chinese_name": "测试电影",
        "source": "1080p Blu-ray",
        "tracker": "https://tracker.example/announce",
        "movie_description": DESCRIPTION.replace(DEFAULT, ALTERNATIVE),
    }
    saved = client.patch(f"/api/jobs/{ident}/release", json=body)
    assert saved.status_code == 200, saved.text
    assert poster_url(saved.json()["analysis"]["release_details"]["movie_description"]) == ALTERNATIVE


def test_posters_preserve_current_choice_when_provider_is_unavailable(client, new_job, monkeypatch):
    ident = setup_movie(new_job)

    async def fail(path):
        raise HTTPException(502, "Poster provider unavailable")

    monkeypatch.setattr(release_posters, "request_ptgen", fail)
    result = client.post(
        f"/api/jobs/{ident}/release/posters", json={"url": "https://movie.douban.com/subject/26967871/"}
    ).json()
    assert result["posters"][0]["url"] == DEFAULT and result["warnings"]
    assert (
        client.post(
            f"/api/jobs/{ident}/release/posters",
            json={"url": "https://movie.douban.com/subject/26967871/", "page": 1},
        ).status_code
        == 502
    )


def test_poster_routes_reject_other_movies_arbitrary_urls_and_unauthenticated_requests(
    client, new_job, monkeypatch
):
    ident = setup_movie(new_job)

    async def other(body):
        return {"description": DESCRIPTION.replace("tt27811632", "tt1234567"), "source_url": body.url}

    monkeypatch.setattr(release_posters, "generate_for_naming", other)
    for url in ["https://movie.douban.com/subject/12345/", "http://127.0.0.1/admin"]:
        assert client.post(f"/api/jobs/{ident}/release/posters", json={"url": url}).status_code == 409
    assert (
        client.post(f"/api/jobs/{ident}/release/posters", json={"url": "tt27811632", "page": 10}).status_code
        == 422
    )
    client.headers.clear()
    assert client.post(f"/api/jobs/{ident}/release/posters", json={"url": "tt27811632"}).status_code == 401


def test_poster_preview_sends_provider_referer_without_operator_credentials(client, monkeypatch):
    original = httpx.AsyncClient

    def response(request):
        assert request.headers["referer"] == "https://movie.douban.com/"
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
