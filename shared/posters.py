"""Keep release poster selection separate from the editable PT-Gen BBCode."""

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
    """Return a validated IMDb image URL, for filtering IMDb galleries."""
    try:
        checked_image(value)
    except (ValueError, TypeError):
        return ""
    return value if urlsplit(value).hostname in {"m.media-amazon.com", "ia.media-amazon.com"} else ""


def release_poster(value):
    """Validate covers from the supported movie metadata providers."""
    try:
        checked_image(value)
    except (ValueError, TypeError):
        return ""
    return value


def separate_poster(details):
    """Separate old covers, retaining only legacy explicit IMDb selections."""
    result = dict(details)
    description = result.get("movie_description", "")
    if not isinstance(description, str):
        return result
    legacy = release_poster(poster_url(description))
    if legacy:
        if "poster_url" not in result and amazon_poster(legacy):
            result["poster_url"] = legacy
        result["movie_description"] = without_poster(description)
    return result


def image_variants(value):
    """Some Douban CDN objects exist only in certain size variants."""
    checked_image(value)
    parsed = urlsplit(value)
    match = re.fullmatch(r"/view/photo/[^/]+/public/(p\d+\.(?:jpg|png|webp))", parsed.path)
    if not re.fullmatch(r"img\d+\.doubanio\.com", parsed.hostname or "") or not match:
        return [value]
    return list(
        dict.fromkeys(
            [
                value,
                *[
                    f"https://{parsed.hostname}/view/photo/{size}/public/{match[1]}"
                    for size in ("r", "l_ratio_poster", "l", "m")
                ],
            ]
        )
    )


def poster_key(value):
    parsed = urlsplit(value)
    if amazon_poster(value):
        return parsed.path.split("._", 1)[0]
    if re.fullmatch(r"img\d+\.doubanio\.com", parsed.hostname or ""):
        return parsed.path.rsplit("/", 1)[-1]
    return value
