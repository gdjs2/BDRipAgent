"""Persisted application options shared by the API and media workers."""

from shared.models import SystemSettings


def artifact_archives_enabled(db):
    config = db.get(SystemSettings, 1)
    return bool(config and config.generate_artifact_archives)
