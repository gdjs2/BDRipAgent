"""Small process boundary for BDRip_Scripts' imdbinfo.get_movie integration."""

import contextlib
import json
import sys


def all_posters(imdbinfo, imdb_id):
    """Use the pinned client's transport, with a poster-only cursor query.

    The library gallery stops after 50 images of all types. Filtering at IMDb
    and following pageInfo includes the full gallery. Use the services module
    directly; public functions no longer all have cache-wrapper internals.
    """
    transport = imdbinfo.services
    cursor, seen = None, set()
    while True:
        after = f", after: {json.dumps(cursor)}" if cursor else ""
        query = (
            "query { title(id: "
            + json.dumps(imdb_id)
            + ') { id images(first: 100, filter: {types: ["poster"]}'
            + after
            + ") { pageInfo { endCursor hasNextPage } edges { node { url type caption { plainText } } } } } }"
        )
        result = transport.request_graphql_url(
            {"Content-Type": "application/json", "x-imdb-user-country": "US"},
            imdb_id,
            {"query": query},
            transport.GRAPHQL_URL,
        )
        title = result.get("data", {}).get("title")
        if not isinstance(title, dict) or title.get("id") != imdb_id:
            raise ValueError("IMDb gallery identity mismatch")
        images = title.get("images") or {}
        items = []
        for edge in images.get("edges", []):
            node = edge.get("node") or {}
            if str(node.get("type", "")).lower() == "poster" and node.get("url"):
                items.append(
                    {
                        "url": node["url"],
                        "thumbnail_url": node["url"],
                        "label": (node.get("caption") or {}).get("plainText") or "IMDb poster",
                    }
                )
        yield items
        page = images.get("pageInfo") or {}
        if not page.get("hasNextPage"):
            return
        cursor = page.get("endCursor")
        if not isinstance(cursor, str) or not cursor or cursor in seen:
            raise ValueError("IMDb gallery pagination did not advance")
        seen.add(cursor)


def posters(imdbinfo, movie):
    payload = {
        "imdb_id": movie.imdbId,
        "default_poster_url": movie.cover_url or "",
        "posters": [],
        "warnings": [],
    }
    if movie.cover_url:
        payload["posters"].append(
            {"url": movie.cover_url, "thumbnail_url": movie.cover_url, "label": "IMDb default"}
        )
    # Flush the default first so the parent can retain it if the gallery times out.
    print(json.dumps(payload), flush=True)
    try:
        # Retain every successful page if a later request reaches the deadline.
        pages = all_posters(imdbinfo, movie.imdbId)
        while True:
            with contextlib.redirect_stdout(sys.stderr):
                try:
                    page = next(pages)
                except StopIteration:
                    break
            payload["posters"].extend(page)
            print(json.dumps(payload), flush=True)
        return
    except Exception:
        payload["warnings"].append(
            "The complete IMDb gallery is unavailable. Showing the posters retrieved so far."
        )
    try:
        with contextlib.redirect_stdout(sys.stderr):
            gallery = imdbinfo.get_media_gallery(movie.imdbId, locale="en")
        if gallery is None or str(gallery.imdb_id).removeprefix("tt") != movie.imdbId.removeprefix("tt"):
            raise ValueError("IMDb gallery identity mismatch")
        for item in gallery.items:
            if (item.type or "").lower() == "poster":
                payload["posters"].append(
                    {"url": item.url, "thumbnail_url": item.url, "label": item.caption or "IMDb poster"}
                )
    except Exception:
        payload["warnings"].append(
            "IMDb poster alternatives are unavailable. The default cover is still available."
        )
    print(json.dumps(payload), flush=True)


def report_error(error):
    # Report categories/status only; HTTP exceptions may contain proxy credentials.
    status = getattr(error, "status_code", None)
    print(
        json.dumps(
            {"error_type": type(error).__name__, "http_status": status if type(status) is int else None}
        ),
        file=sys.stderr,
    )


def main():
    import imdbinfo

    try:
        # Keep library diagnostics out of the JSON channel.
        with contextlib.redirect_stdout(sys.stderr):
            movie = imdbinfo.get_movie(sys.argv[1], locale="en")
        if movie is None:
            return 4
        if "--posters" in sys.argv[2:]:
            posters(imdbinfo, movie)
            return 0
        print(
            json.dumps(
                {
                    "imdb_id": movie.imdbId,
                    "title": movie.title,
                    "title_localized": movie.title_localized,
                    "title_akas": movie.title_akas,
                    "year": movie.year,
                    "original_languages": movie.languages,
                    "poster_url": movie.cover_url or "",
                }
            )
        )
        return 0
    except imdbinfo.HTTPError as error:
        report_error(error)
        return 4 if error.status_code == 404 else 3
    except imdbinfo.ParseError as error:
        report_error(error)
        # The pinned GraphQL client reports a null title as ParseError rather
        # than HTTP 404. Other parse failures must remain retryable failures.
        return 4 if str(error) == f"Title {sys.argv[1]} not found in GraphQL response" else 3
    except Exception as error:
        report_error(error)
        return 3


if __name__ == "__main__":
    sys.exit(main())
