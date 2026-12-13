"""Named profile defaults, kept separate from per-job encoding snapshots."""

from typing import Literal

ProfileCategory = Literal["x264_1080p", "x265_1080p", "x265_uhd"]
DEFAULT_PROFILES = {
    "x264_1080p": "x264-live",
    "x265_1080p": "x265-live",
    "x265_uhd": "x265-uhd",
}


def profile_category(profile):
    codec = profile.get("codec")
    if profile.get("workflow") == "uhd":
        return "x265_uhd" if codec == "x265" else None
    return f"{codec}_1080p" if codec in {"x264", "x265"} else None


def validate_default_profile(category, name, available):
    if name not in available or profile_category(available[name]) != category:
        raise ValueError(f"Choose an installed {category} profile in System settings (unavailable: {name})")
    return name


def default_profile(preferences, category, available):
    return validate_default_profile(category, preferences[f"default_profile_{category}"], available)
