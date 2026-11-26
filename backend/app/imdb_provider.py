"""Small process boundary for BDRip_Scripts' imdbinfo.get_movie integration."""

import contextlib
import json
import sys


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
