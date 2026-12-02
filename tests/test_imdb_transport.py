"""Exercise the pinned client's actual GraphQL transport/parser without a network."""

import json
import sys
from types import SimpleNamespace

import imdbinfo
import pytest
from imdbinfo import services

from backend.app import imdb_provider

IDENT = "tt7698468"
POSTER = "https://m.media-amazon.com/images/M/fixture.jpg"


@pytest.fixture
def graphql(monkeypatch):
    services.clear_all_caches()
    title = {
        "__typename": "Title",
        "id": IDENT,
        "titleText": {"text": "A Call to Spy"},
        "originalTitleText": {"text": "A Call to Spy"},
        "releaseYear": {"year": 2019},
        "titleType": {"id": "movie", "text": "Movie"},
        "spokenLanguages": {"spokenLanguages": [{"id": "en", "text": "English"}]},
        "akas": {"edges": [{"node": {"text": "Liberté"}}]},
        "releaseDate": {"year": 2019, "month": 6, "day": 21},
        "ratingsSummary": {"aggregateRating": 6.7, "voteCount": 1234},
        "genres": {"genres": [{"text": "Drama"}]},
        "plot": {"plotText": {"plainText": "Three women work as spies."}},
        "primaryImage": {"url": POSTER},
        "images": {
            "edges": [{"node": {"type": "poster", "url": POSTER}}],
            "pageInfo": {"hasNextPage": False},
        },
    }
    calls = []

    def post(url, *, headers, json):
        calls.append(json)
        assert url == "https://api.graphql.imdb.com/"
        assert headers["Referer"] == "https://www.imdb.com/"
        assert headers["x-imdb-client-name"] == "imdb-web-next"
        data = (
            {"mainSearch": {"edges": [{"node": {"entity": title}}]}}
            if "mainSearch" in json["query"]
            else {"title": title}
        )
        return SimpleNamespace(status_code=200, json=lambda: {"data": data})

    monkeypatch.setattr(services.niquests, "post", post)
    monkeypatch.setattr(services, "request_json_url", lambda *a, **k: pytest.fail("IMDb HTML was fetched"))
    yield title, calls
    services.clear_all_caches()


def test_real_client_feeds_job_lookup_and_release_fields(graphql, monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["imdb_provider.py", IDENT])
    assert imdb_provider.main() == 0
    value = json.loads(capsys.readouterr().out)
    assert value["imdb_id"] == IDENT
    assert value["title"] == "A Call to Spy" and value["year"] == 2019
    assert "Liberté" in value["title_akas"]
    assert value["original_languages"] == ["en"] and value["poster_url"] == POSTER
    # BDRip_Scripts consumes these attributes in its BBCode/NFO metadata adapter.
    movie = imdbinfo.get_movie(IDENT, locale="en")
    assert (movie.rating, movie.votes) == (6.7, 1234)
    assert movie.release_date == "2019-06-21"
    assert movie.genres == ["Drama"] and movie.plot == "Three women work as spies."


def test_real_client_search_and_poster_gallery_use_supported_transport(graphql):
    results = imdbinfo.search_title("A Call to Spy")
    assert results.titles[0].imdbId == IDENT
    pages = list(imdb_provider.all_posters(imdbinfo, IDENT))
    assert pages[0][0]["url"] == POSTER
    assert 'types: ["poster"]' in graphql[1][-1]["query"]


def test_null_graphql_title_has_missing_title_exit_code(graphql, monkeypatch, capsys):
    graphql[0].clear()
    monkeypatch.setattr(sys, "argv", ["imdb_provider.py", IDENT])
    assert imdb_provider.main() == 4
    assert json.loads(capsys.readouterr().err)["error_type"] == "ParseError"
