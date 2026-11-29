"""Small process boundary for BDRip_Scripts' imdbinfo.get_movie integration."""

import contextlib
import json
import sys


def posters(imdbinfo, movie):
    payload = {"imdb_id": movie.imdbId, "posters": [], "warnings": []}
    if movie.cover_url:
        payload["posters"].append(
            {"url": movie.cover_url, "thumbnail_url": movie.cover_url, "label": "IMDb default"}
        )
    # Flush the default first so the parent can retain it if the gallery times out.
    print(json.dumps(payload), flush=True)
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
                }
            )
        )
        return 0
    except imdbinfo.HTTPError as error:
        report_error(error)
        return 4 if error.status_code == 404 else 3
    except Exception as error:
        report_error(error)
        return 3


if __name__ == "__main__":
    sys.exit(main())
