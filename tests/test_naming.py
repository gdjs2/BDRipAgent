"""Portable scene-style titles retain meaningful punctuation and words."""

import re

import pytest

from shared.naming import release_name, scene_title


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("Fast & Furious", "Fast.and.Furious"),
        ("Fast&Furious", "Fast.and.Furious"),
        ("Fast ＆ Furious", "Fast.and.Furious"),
        ("Love &amp; Mercy", "Love.and.Mercy"),
        ("Love &#38; Mercy", "Love.and.Mercy"),
        ("Love &#x26; Mercy", "Love.and.Mercy"),
        ("Schindler's List", "Schindlers.List"),
        ("Schindler’s List", "Schindlers.List"),
        ("Schindler&#39;s List", "Schindlers.List"),
        ("Spider-Man: No Way Home", "Spider-Man.No.Way.Home"),
        ("Spider‑Man: No Way Home", "Spider-Man.No.Way.Home"),
        ("Amélie: A Film", "Amelie.A.Film"),
        ("Movie—A Story", "Movie.A.Story"),
        ("Movie–A Story", "Movie.A.Story"),
        ("Movie\u2028A Story", "Movie.A.Story"),
        ("Star Wars: Episode V - The Empire Strikes Back", "Star.Wars.Episode.V.The.Empire.Strikes.Back"),
        ("  Movie... (Part II) / A Story?!  ", "Movie.Part.II.A.Story"),
        ("A--B / C_-_D", "A.B.C.D"),
    ],
)
def test_scene_title_preserves_meaning_and_portable_characters(title, expected):
    assert scene_title(title) == expected
    assert re.fullmatch(r"[A-Za-z0-9]+(?:[.-][A-Za-z0-9]+)*", expected)
    assert scene_title(expected) == expected


@pytest.mark.parametrize("codec", ["x264", "x265"])
def test_release_names_expand_ampersands_for_both_profiles(codec):
    suffix = ".10bit" if codec == "x265" else ""
    assert (
        release_name("Love & Mercy", 2014, codec) == f"Love.and.Mercy.2014.1080p.BluRay.{codec}{suffix}-WiKi"
    )


@pytest.mark.parametrize("title", ["电影", "...?!", " - ", ""])
def test_titles_without_a_usable_romanized_name_still_require_manual_input(title):
    with pytest.raises(ValueError, match="romanized movie title"):
        release_name(title, 2026, "x264")


def test_expanded_title_still_obeys_filename_length_limit():
    with pytest.raises(ValueError, match="too long"):
        release_name("Movie & " * 40, 2026, "x265")


@pytest.mark.parametrize("codec", ["x264", "x265"])
def test_release_name_limit_reserves_room_for_art_directory(codec):
    from worker.pipeline.release_exports import validate_name

    overhead = len(release_name("A", 2026, codec).encode()) - 1
    name = release_name("A" * (226 - overhead), 2026, codec)
    assert len(name.encode()) == 226
    validate_name(name)
    with pytest.raises(ValueError, match="too long"):
        release_name("A" * (227 - overhead), 2026, codec)


def test_unpublishable_release_name_is_rejected_before_job_is_queued(client, environment):
    (environment.source_root / "Movie.mkv").write_bytes(b"source")
    response = client.post("/api/jobs", json={"source_path": "Movie.mkv", "title": "A" * 200, "year": 2026})
    assert response.status_code == 409
    assert client.get("/api/jobs").json() == []
