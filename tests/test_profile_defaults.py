from pathlib import Path
from shutil import copytree

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config

from shared.config import get_settings, profiles
from shared.db import engine, session
from shared.models import SystemSettings


def create(client, environment, suffix="single", **options):
    name = f"{suffix}.mkv"
    (environment.source_root / name).write_bytes(b"disposable fixture")
    route = "/api/jobs/pair" if suffix == "pair" else "/api/jobs"
    return client.post(route, json={"source_path": name, "title": "Defaults", "year": 2026, **options})


def test_veryslow_profile_changes_only_preset():
    available = profiles()
    assert available["x265-live"]["preset"] == "slower"
    assert available["x265-live-veryslow"] == {**available["x265-live"], "preset": "veryslow"}


def test_profiles_roundtrip_and_new_jobs_only(client, environment, new_job):
    defaults = {
        "default_profile_x264_1080p": "x264-animation",
        "default_profile_x265_1080p": "x265-live-veryslow",
        "default_profile_x265_uhd": "x265-uhd",
    }
    result = client.patch("/api/system/settings", json=defaults)
    assert result.status_code == 200, result.text
    with session() as db:
        assert {key: getattr(db.get(SystemSettings, 1), key) for key in defaults} == defaults
    assert defaults.items() <= client.get("/api/system/settings").json().items()
    single = create(client, environment)
    assert single.status_code == 201, single.text
    assert single.json()["analysis_profile"] == "x265-live-veryslow"
    pair = create(client, environment, "pair")
    assert pair.status_code == 201, pair.text
    assert [job["analysis_profile"] for job in pair.json()] == ["x265-live-veryslow", "x264-animation"]
    for category, expected in (("x264_1080p", "x264-animation"), ("x265_uhd", "x265-uhd")):
        job = create(client, environment, category, profile_category=category)
        assert job.status_code == 201, job.text
        assert job.json()["analysis_profile"] == expected
        assert job.json()["encode_config"] is None
        assert not any(task["type"] == "encode" for task in job.json()["tasks"])
    old = client.get(f"/api/jobs/{new_job['id']}").json()
    assert old["analysis_profile"] == "x265-live"
    assert client.patch(
        "/api/system/settings", json={"default_profile_x265_1080p": "x265-animation"}
    ).is_success
    assert client.get(f"/api/jobs/{single.json()['id']}").json()["analysis_profile"] == "x265-live-veryslow"


def test_explicit_profiles_win_and_pair_uses_opposite_codec_default(client, environment):
    assert client.patch(
        "/api/system/settings",
        json={
            "default_profile_x264_1080p": "x264-animation",
            "default_profile_x265_1080p": "x265-live-veryslow",
        },
    ).is_success
    explicit = create(client, environment, analysis_profile="x265-live")
    assert explicit.status_code == 201
    assert explicit.json()["analysis_profile"] == "x265-live"
    pair = create(client, environment, "pair", analysis_profile="x264-live")
    assert pair.status_code == 201, pair.text
    assert [job["analysis_profile"] for job in pair.json()] == ["x264-live", "x265-live-veryslow"]
    pair = create(client, environment, "pair", analysis_profile="x265-animation", second_profile="x264-live")
    assert pair.status_code == 201, pair.text
    assert [job["analysis_profile"] for job in pair.json()] == ["x265-animation", "x264-live"]
    assert create(client, environment, "pair", profile_category="x265_uhd").status_code == 409
    assert (
        create(client, environment, profile_category="x265_uhd", analysis_profile="x265-live").status_code
        == 409
    )


@pytest.mark.parametrize(
    "field,value",
    [
        ("default_profile_x264_1080p", "x265-live"),
        ("default_profile_x265_1080p", "x264-live"),
        ("default_profile_x265_1080p", "x265-uhd"),
        ("default_profile_x265_uhd", "x265-live-veryslow"),
        ("default_profile_x265_uhd", "missing"),
        ("default_profile_x265_1080p", ""),
        ("default_profile_x265_1080p", None),
    ],
)
def test_invalid_defaults_reject_entire_update(client, field, value):
    before = client.get("/api/system/settings").json()
    response = client.patch("/api/system/settings", json={field: value, "default_rate_control": "bitrate"})
    assert response.status_code == 422, response.text
    assert client.get("/api/system/settings").json() == before


def test_removed_default_is_actionable_and_explicit_profile_still_works(client, environment):
    with session() as db:
        db.add(SystemSettings(id=1, default_profile_x265_1080p="removed-custom-profile"))
        db.commit()
    response = create(client, environment)
    assert response.status_code == 409
    assert "System settings" in response.text and "removed-custom-profile" in response.text
    assert create(client, environment, analysis_profile="x265-live").status_code == 201


def test_custom_uhd_default_is_used_without_substituting_sdr(client, environment, tmp_path, monkeypatch):
    custom_root = tmp_path / "profiles"
    copytree(environment.profiles_root, custom_root)
    (custom_root / "custom-uhd.yaml").write_text((custom_root / "x265-uhd.yaml").read_text())
    monkeypatch.setenv("PROFILES_ROOT", str(custom_root))
    get_settings.cache_clear()
    response = client.patch("/api/system/settings", json={"default_profile_x265_uhd": "custom-uhd"})
    assert response.status_code == 200, response.text
    result = create(client, environment, profile_category="x265_uhd")
    assert result.status_code == 201, result.text
    assert result.json()["analysis_profile"] == "custom-uhd"
    assert result.json()["analysis"]["workflow"] == "uhd"
    assert result.json()["encode_config"] is None


def test_default_profile_migration_preserves_existing_preferences(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path}/profiles-upgrade.sqlite")
    get_settings.cache_clear()
    engine.cache_clear()
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    try:
        command.upgrade(config, "0014")
        with engine().begin() as connection:
            connection.execute(
                sa.text(
                    "UPDATE system_settings SET generate_artifact_archives=true, "
                    "default_rate_control='bitrate', encoding_bitrate_unit='Kbps'"
                )
            )
        command.upgrade(config, "head")
        command.check(config)
        with engine().connect() as connection:
            row = connection.execute(sa.text("SELECT * FROM system_settings")).mappings().one()
            assert row["generate_artifact_archives"]
            assert row["default_rate_control"] == "bitrate"
            assert row["encoding_bitrate_unit"] == "Kbps"
            assert row["default_profile_x264_1080p"] == "x264-live"
            assert row["default_profile_x265_1080p"] == "x265-live"
            assert row["default_profile_x265_uhd"] == "x265-uhd"
        command.downgrade(config, "0014")
        command.upgrade(config, "head")
        command.check(config)
    finally:
        engine().dispose()
        engine.cache_clear()
        get_settings.cache_clear()
