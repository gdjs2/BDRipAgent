import pytest
from sqlalchemy import select

from agent.schemas import Selection, validate_selection
from shared.config import ScreenshotPolicy
from shared.db import session
from shared.models import MovieJob, Screenshot, Task
from shared.naming import (
    audio_channels,
    language_name,
    release_audio_token,
    release_name,
    source_description,
    track_name,
)
from shared.screenshot_rules import check_other_variants, conflicts, other_variant_frames
from tests.test_agent import fixture_selection
from worker.adapters.media import validate_sdr_progressive
from worker.adapters.release_runner import display_release_name, release_heading


def audio(codec, codec_id, **extra):
    return {
        "kind": "audio",
        "codec": codec,
        "codec_id": codec_id,
        "language": "eng",
        "channels": 6,
        "channel_layout": "L R C LFE Ls Rs",
        **extra,
    }


@pytest.mark.parametrize(
    "code,expected",
    [
        ("eng", "English"),
        ("en-US", "English (United States)"),
        ("jpn", "Japanese"),
        ("fre", "French"),
        ("chi", "Chinese"),
        ("und", "Undetermined"),
    ],
)
def test_readable_languages(code, expected):
    assert language_name(code) == expected


@pytest.mark.parametrize(
    "track,expected",
    [
        (audio("DTS", "A_DTS"), "English DTS 5.1"),
        (audio("DTS", "A_DTS", format_features="XLL"), "English DTS-HD MA 5.1"),
        (audio("DTS-HD Master Audio", "A_DTS", channels=8, channel_layout="7.1"), "English DTS-HD MA 7.1"),
        (audio("AC-3", "A_AC3"), "English Dolby Digital 5.1"),
        (audio("E-AC-3", "A_EAC3"), "English Dolby Digital Plus 5.1"),
        (
            audio("TrueHD", "A_TRUEHD", commercial_name="Dolby TrueHD with Dolby Atmos"),
            "English Dolby Atmos 5.1",
        ),
        (audio("PCM", "A_PCM/INT/LIT", channels=2, channel_layout="stereo"), "English LPCM 2.0"),
    ],
)
def test_audio_track_labels(track, expected):
    assert track_name(track) == expected


def test_channel_layout_distinguishes_six_full_range_channels():
    assert audio_channels(audio("FLAC", "A_FLAC", channel_layout="L R C Lb Rb Cs")) == "6.0"
    assert audio_channels(audio("FLAC", "A_FLAC", channel_layout="5.1(side)")) == "5.1"


@pytest.mark.parametrize("codec,fmt", [("S_HDMV/PGS", "PGS"), ("S_TEXT/UTF8", "SRT"), ("S_TEXT/ASS", "ASS")])
def test_subtitle_optional_flags_are_omitted_unless_set(codec, fmt):
    track = {"kind": "subtitles", "codec_id": codec, "codec": fmt, "language": "eng"}
    assert track_name(track) == f"English {fmt}"
    assert track_name({**track, "hearing_impaired": True, "forced": True}) == f"English {fmt} SDH Forced"


def test_release_naming_uses_full_dts_hd_ma_token_and_core_first_rules():
    dd = audio("AC-3", "A_AC3")
    ma = audio("DTS-HD Master Audio", "A_DTS", channels=8, channel_layout="7.1")
    assert (
        release_name("No Other Choice", 2025, "x264", [dd]) == "No.Other.Choice.2025.1080p.BluRay.x264-WiKi"
    )
    assert (
        release_name("Amélie: A Film", 2001, "x265", [ma])
        == "Amelie.A.Film.2001.1080p.BluRay.x265.10bit.DTS-HD.MA.7.1-WiKi"
    )
    assert release_audio_token([ma, dd]) == ""
    assert release_audio_token([audio("DTS", "A_DTS")]) == "DTS"
    assert release_audio_token([audio("DTS-HD Master Audio", "A_DTS")]) == "DTS-HD.MA.5.1"
    assert release_audio_token([audio("TrueHD", "A_TRUEHD")]) == "TrueHD.5.1"
    assert (
        release_audio_token([audio("TrueHD", "A_TRUEHD", commercial_name="Dolby TrueHD with Dolby Atmos")])
        == "Atmos.TrueHD.5.1"
    )
    with pytest.raises(ValueError):
        release_name("Movie", None, "x264")
    with pytest.raises(ValueError):
        release_name("电影", 2025, "x264")


@pytest.mark.parametrize(
    "metadata",
    [
        {"color_transfer": "smpte2084"},
        {"color_transfer": "arib-std-b67"},
        {"side_data_list": [{"side_data_type": "DOVI configuration record"}]},
        {"side_data_list": [{"side_data_type": "Mastering display metadata"}]},
        {"field_order": "tt"},
        {"field_order": "bb"},
        {"field_order": "tb"},
    ],
)
def test_hdr_and_interlaced_are_rejected(metadata):
    with pytest.raises(ValueError):
        validate_sdr_progressive(metadata)
    validate_sdr_progressive({"color_transfer": "bt709", "field_order": "progressive"})


def test_default_selection_is_seven_and_requires_characters():
    policy = ScreenshotPolicy()
    assert (policy.count, policy.representative, policy.encode_challenging) == (7, 4, 3)
    candidates, choices = fixture_selection()
    for choice in choices:
        choice["character_visible"] = False
    errors = validate_selection(
        Selection(selected=choices),
        candidates,
        ScreenshotPolicy(count=4, representative=2, encode_challenging=2),
        1000,
    )
    assert any("visibly feature characters" in e for e in errors)


def create_pair_fixture(client, environment):
    (environment.source_root / "Movie.mkv").write_bytes(b"test")
    payload = {
        "source_path": "Movie.mkv",
        "title": "Movie",
        "year": 2025,
        "analysis_profile": "x264-live",
        "second_profile": "x265-live",
    }
    bad = client.post("/api/jobs/pair", json={**payload, "second_profile": "x264-live"})
    assert bad.status_code == 409
    assert client.get("/api/jobs").json() == []
    response = client.post("/api/jobs/pair", json=payload)
    assert response.status_code == 201, response.text
    jobs = response.json()
    assert {j["analysis_profile"] for j in jobs} == {"x264-live", "x265-live"}
    assert all(j["state"] == "ANALYZING_SOURCE" for j in jobs)
    assert all(j["screenshot_policy"]["count"] == 7 for j in jobs)
    assert jobs[0]["release_name"].endswith("x264-WiKi")
    return jobs


def test_cross_codec_reservations_and_manual_override_cannot_overlap(client, environment):
    jobs = create_pair_fixture(client, environment)
    with session() as db:
        first, second = (db.get(MovieJob, j["id"]) for j in jobs)
        db.add(
            Screenshot(
                job_id=first.id,
                candidate_id=1,
                selected=True,
                info={"source_frame_number": 2400, "timeline_seconds": 100, "scene_id": 1},
            )
        )
        second.state = "COMPLETE"
        second.validation = {"metrics": {"source_duration": 400}}
        second.screenshot_policy = {**second.screenshot_policy, "min_timeline_bins": 1}
        for task in db.scalars(select(Task).where(Task.job_id == second.id)):
            task.status = "SUCCEEDED"
        old = Screenshot(
            job_id=second.id,
            candidate_id=1,
            selected=True,
            info={"source_frame_number": 4800, "timeline_seconds": 200, "scene_id": 2},
        )
        new = Screenshot(
            job_id=second.id,
            candidate_id=2,
            selected=False,
            info={"source_frame_number": 2640, "timeline_seconds": 110, "scene_id": 1},
        )
        db.add_all([old, new])
        db.flush()
        reservations = other_variant_frames(db, second)
        assert conflicts(new.info, reservations)
        assert not conflicts(old.info, reservations)
        assert conflicts({**old.info, "source_frame_number": 2400}, reservations)
        assert not conflicts({**old.info, "timeline_seconds": 130}, reservations)
        with pytest.raises(ValueError, match="other codec"):
            check_other_variants(db, second, [new.info])
        old_id = old.id
        db.commit()
    result = client.post(f"/api/jobs/{jobs[1]['id']}/screenshots/{old_id}/replace", json={"candidate_id": 2})
    assert result.status_code == 409, result.text
    with session() as db:
        assert db.get(Screenshot, old_id).selected
    # Changing file identity means a different movie version and no reservations.
    with session() as db:
        second = db.get(MovieJob, jobs[1]["id"])
        second.source_mtime_ns = "different"
        assert other_variant_frames(db, second) == []


def test_pair_creation_is_atomic_and_keeps_both_human_gates(client, environment):
    create_pair_fixture(client, environment)


@pytest.mark.parametrize("old", ["English DTS-MA 6.1", "English DTS MA 6.1", "English DTS-HD MA 6.1"])
def test_saved_master_audio_labels_use_full_codec_name(old):
    assert track_name(audio("DTS-HD Master Audio", "A_DTS", name_override=old)) == "English DTS-HD MA 6.1"


def test_master_audio_label_keeps_custom_description_and_other_formats():
    assert (
        track_name(audio("DTS-HD Master Audio", "A_DTS", name_override="Original mix · DTS-MA 5.1"))
        == "Original mix · DTS-HD MA 5.1"
    )
    assert track_name(audio("DTS", "A_DTS", name_override="Original soundtrack")) == "Original soundtrack"
    assert track_name(audio("DTS-HD High Resolution", "A_DTS")) == "English DTS-HD HRA 5.1"


@pytest.mark.parametrize("codec", ["x264", "x265"])
def test_star_wars_release_filename_keeps_full_master_audio_identity(codec):
    ma = audio("DTS-HD Master Audio", "A_DTS", channels=7, channel_layout="6.1", format_features="ES XCh XLL")
    name = release_name("Star Wars: Episode V - The Empire Strikes Back", 1980, codec, [ma])
    assert name.endswith(".DTS-HD.MA.6.1-WiKi")
    assert ".DTS.MA" not in name
    assert track_name(ma) == "English DTS-HD MA 6.1"


@pytest.mark.parametrize(
    "codec,format_name,channels",
    [
        ("DTS-HD.MA.5.1", "DTS-HD MA", "5.1"),
        ("DTS-HD.MA5.1", "DTS-HD MA", "5.1"),
        ("DTS-HD.MA.6.1", "DTS-HD MA", "6.1"),
        ("Atmos.TrueHD.5.1.2", "Atmos TrueHD", "5.1.2"),
        ("TrueHD.5.1", "TrueHD", "5.1"),
    ],
)
def test_audio_channel_separators_are_readable_in_release_descriptions(codec, format_name, channels):
    name = f"Movie.2026.1080p.BluRay.x264.{codec}-WiKi"
    expected = f"Movie 2026 1080p BluRay x264 {format_name} {channels}-WiKi"
    assert display_release_name(name) == expected
    assert source_description(name) == expected.removeprefix("Movie 2026 ")


@pytest.mark.parametrize(
    "title,year,expected_title",
    [
        ("Five.Nights.at.Freddys.2", 2025, "Five Nights at Freddys 2"),
        ("2001", 1968, "2001"),
        ("Class.of.1999.2", 1994, "Class of 1999 2"),
        ("3.10.to.Yuma", 2007, "3 10 to Yuma"),
        ("Ordinary.Movie", 2025, "Ordinary Movie"),
    ],
)
@pytest.mark.parametrize("resolution", ["1080p", "2160p"])
def test_release_title_numbers_are_separated_from_the_year(title, year, expected_title, resolution):
    name = f"{title}.{year}.{resolution}.BluRay.x264-WiKi"
    assert display_release_name(name) == f"{expected_title} {year} {resolution} BluRay x264-WiKi"


@pytest.mark.parametrize("channels", ["2.0", "5.1", "6.1", "7.1", "5.1.2"])
@pytest.mark.parametrize("separator", [".", ""])
def test_numbered_release_titles_keep_audio_channel_decimals(channels, separator):
    name = f"Movie.2.2025.1080p.BluRay.x264.DTS-HD.MA{separator}{channels}-WiKi"
    assert display_release_name(name) == f"Movie 2 2025 1080p BluRay x264 DTS-HD MA {channels}-WiKi"


@pytest.mark.parametrize("resolution", ["720p", "1080i", "2160P"])
def test_release_year_boundary_accepts_other_resolution_tokens(resolution):
    name = f"Movie.2.2025.{resolution}.BluRay.x264.DTS.5.1-WiKi"
    assert display_release_name(name) == f"Movie 2 2025 {resolution} BluRay x264 DTS 5.1-WiKi"


@pytest.mark.parametrize(
    "name,expected",
    [
        ("Disc.2.0-GROUP", "Disc 2.0-GROUP"),
        ("Movie.2025.x264.DTS-HD.MA5.1-WiKi", "Movie 2025 x264 DTS-HD MA 5.1-WiKi"),
        ("Movie.1080p.BluRay.x264.TrueHD.7.1-WiKi", "Movie 1080p BluRay x264 TrueHD 7.1-WiKi"),
    ],
)
def test_release_display_keeps_legacy_formatting_without_year_resolution_boundary(name, expected):
    assert display_release_name(name) == expected


@pytest.mark.parametrize(
    "title,year",
    [
        ("The.Running.Man", 2025),
        ("Five.Nights.at.Freddys.2", 2025),
        ("Class.of.1999.2", 1994),
        ("2001", 1968),
    ],
)
@pytest.mark.parametrize("resolution", ["1080p", "2160p"])
def test_middle_release_heading_colors_only_title_and_bluray(title, year, resolution):
    name = f"{title}.{year}.{resolution}.BluRay.x265.10bit.DTS-HD.MA.7.1-WiKi"
    expected = (
        f"[b][size=3][color=#ff0000]{title.replace('.', ' ')}[/color] {year} {resolution} "
        "[color=#054ed3]BluRay[/color] x265 10bit DTS-HD MA 7.1-WiKi [/size][/b]"
    )
    assert release_heading(display_release_name(name)) == expected


@pytest.mark.parametrize(
    "name,expected",
    [
        (
            "BluRay Days 2025 1080p bluray x264-WiKi",
            "[b][size=3][color=#ff0000]BluRay Days[/color] 2025 1080p "
            "[color=#054ed3]BluRay[/color] x264-WiKi [/size][/b]",
        ),
        (
            "Movie 2025 x264-WiKi",
            "[b][size=3][color=#ff0000]Movie[/color] 2025 x264-WiKi [/size][/b]",
        ),
        ("  Movie without year  ", "[b][size=3][color=#ff0000]Movie without year[/color] [/size][/b]"),
    ],
)
def test_middle_release_heading_keeps_legacy_fallbacks_and_limits_color_scope(name, expected):
    assert release_heading(name) == expected
