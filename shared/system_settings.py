"""Persisted application options shared by the API and media workers."""

from shared.models import SystemSettings
from shared.profile_defaults import DEFAULT_PROFILES


def artifact_archives_enabled(db):
    config = db.get(SystemSettings, 1)
    return bool(config and config.generate_artifact_archives)


def system_preferences(db):
    config = db.get(SystemSettings, 1)
    return {
        "generate_artifact_archives": bool(config and config.generate_artifact_archives),
        "default_rate_control": config.default_rate_control if config else "crf",
        "encoding_bitrate_unit": config.encoding_bitrate_unit if config else "Mbps",
        **{
            f"default_profile_{category}": getattr(config, f"default_profile_{category}") if config else name
            for category, name in DEFAULT_PROFILES.items()
        },
    }
