from fastapi import HTTPException

from backend.app import release_movie_ids
from shared.db import session
from shared.models import MovieJob


def setup(new_job, **analysis):
    with session() as db:
        job = db.get(MovieJob, new_job["id"])
        job.imdb_id = "tt0133093"
        job.analysis = {**job.analysis, **analysis}
        db.commit()
    return new_job["id"]


def test_ids_use_saved_crossrefs_without_contacting_providers(client, new_job, monkeypatch):
    ident = setup(
        new_job,
        release_details={
            "movie_description": "https://www.imdb.com/title/tt0133093/\nhttps://movie.douban.com/subject/1291843/\nhttps://www.themoviedb.org/movie/603"
        },
    )

    async def unexpected(*args, **kwargs):
        raise AssertionError("All platform IDs were already explicit")

    monkeypatch.setattr(release_movie_ids, "request_ptgen", unexpected)
    result = client.get(f"/api/jobs/{ident}/release/movie-ids")
    assert result.status_code == 200
    assert result.json() == {"imdb_id": "tt0133093", "douban_id": "1291843", "tmdb_id": "603"}


def test_ids_verify_douban_search_crossref_and_use_official_tmdb_lookup(client, new_job, monkeypatch):
    ident = setup(new_job)
    calls = []

    async def request(path, **kwargs):
        calls.append(path)
        if path.startswith("/api/douban/search"):
            return {"items": [{"sid": "1"}, {"sid": "1291843"}]}
        if path.startswith("/api/v1/douban/1?"):
            return {"imdb_id": "tt9999999", "format": "Wrong search result"}
        if path.startswith("/api/v1/douban/1291843?"):
            return {"imdb_id": "tt0133093"}
        assert path == "/movie-identities/imdb/tt0133093"
        return {"imdb_id": "tt0133093", "tmdb_id": "603"}

    monkeypatch.setattr(release_movie_ids, "request_ptgen", request)
    result = client.get(f"/api/jobs/{ident}/release/movie-ids").json()
    assert result == {"imdb_id": "tt0133093", "douban_id": "1291843", "tmdb_id": "603"}
    assert len(calls) == 4
    assert client.get(f"/api/jobs/{ident}/release/movie-ids").json() == result
    assert len(calls) == 4


def test_provider_failure_keeps_independent_platform_and_rejects_conflicting_saved_identity(
    client, new_job, monkeypatch
):
    ident = setup(
        new_job,
        release_naming={
            "source_url": "https://movie.douban.com/subject/999/",
            "description": "https://www.imdb.com/title/tt9999999/\nhttps://movie.douban.com/subject/999/",
        },
    )

    async def request(path, **kwargs):
        if path.startswith("/api/douban/search"):
            raise HTTPException(502, "Expired Douban login")
        return {"imdb_id": "tt0133093", "tmdb_id": "603"}

    monkeypatch.setattr(release_movie_ids, "request_ptgen", request)
    result = client.get(f"/api/jobs/{ident}/release/movie-ids").json()
    assert result == {"imdb_id": "tt0133093", "douban_id": None, "tmdb_id": "603"}


def test_missing_ids_remain_unknown_and_endpoint_requires_auth(client, new_job):
    result = client.get(f"/api/jobs/{new_job['id']}/release/movie-ids")
    assert result.json() == {"imdb_id": None, "douban_id": None, "tmdb_id": None}
    client.headers.clear()
    assert client.get(f"/api/jobs/{new_job['id']}/release/movie-ids").status_code == 401


def test_unanchored_related_movie_links_cannot_select_another_movies_gallery(client, new_job, monkeypatch):
    from backend.app import release_posters

    ident = setup(
        new_job,
        release_details={"movie_description": "Related movie: https://movie.douban.com/subject/999999/"},
    )

    async def unavailable(*args, **kwargs):
        raise HTTPException(502, "Provider unavailable")

    async def wrong_gallery(*args, **kwargs):
        raise AssertionError("An unverified link reached the gallery provider")

    monkeypatch.setattr(release_movie_ids, "request_ptgen", unavailable)
    monkeypatch.setattr(release_posters, "request_ptgen", wrong_gallery)
    ids = client.get(f"/api/jobs/{ident}/release/movie-ids").json()
    assert ids == {"imdb_id": "tt0133093", "douban_id": None, "tmdb_id": None}
    result = client.post(
        f"/api/jobs/{ident}/release/posters", json={"url": "tt0133093", "provider": "douban"}
    )
    assert result.status_code == 404
