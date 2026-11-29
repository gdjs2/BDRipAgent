"""Select only the leading movie poster; preserve the rest of the user's BBCode."""

import re
from urllib.parse import urlsplit

IMAGE = r"\[img(?:=[^\]\r\n]+)?\]\s*(https://[^\s\[\]]+)\s*\[/img\]"
LEADING_POSTER = re.compile(r"^\s*(?:\[center\]\s*" + IMAGE + r"\s*\[/center\]|" + IMAGE + r")", re.I)


def poster_url(description):
    match = LEADING_POSTER.match(description)
    return (match[1] or match[2]) if match else ""


def checked_image(value):
    if (
        not isinstance(value, str)
        or len(value) > 2000
        or any(c.isspace() or c in "[]" or ord(c) < 32 for c in value)
    ):
        raise ValueError("Invalid poster image URL")
    parsed = urlsplit(value)
    if parsed.scheme != "https" or parsed.username or parsed.password or parsed.port or parsed.fragment:
        raise ValueError("Invalid poster image URL")
    if not re.fullmatch(
        r"img\d+\.doubanio\.com|image\.tmdb\.org|(?:m|ia)\.media-amazon\.com", parsed.hostname or ""
    ):
        raise ValueError("Unsupported poster image host")
    return value


def without_poster(description):
    match = LEADING_POSTER.match(description)
    return description[match.end() :].lstrip() if match else description


def amazon_poster(value):
    """Only IMDb's Amazon-hosted covers may override the release header."""
    try:
        checked_image(value)
    except (ValueError, TypeError):
        return ""
    return value if urlsplit(value).hostname in {"m.media-amazon.com", "ia.media-amazon.com"} else ""


def poster_key(value):
    parsed = urlsplit(value)
    return parsed.path.split("._", 1)[0] if amazon_poster(value) else value
