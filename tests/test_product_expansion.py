import json
import shutil
import subprocess
from pathlib import Path

import pytest

from backend.app.track_choices import source_key
from shared.db import session
from shared.encoding import EncodeTarget
from shared.models import MovieJob, SourceTrackChoices, Task
from shared.naming import release_name
from shared.uhd import UHDEncodingOptions, metadata_requirements, preparation
from tests.test_source_choices import CHOICES, read, ready, save
from tests.test_source_sharing import peer
from tests.test_subtitle_uploads import registered_upload
from worker.adapters.handbrake import Crop
from worker.adapters.media import video_metadata
from worker.adapters.uhd import encode_uhd_command, inject_dynamic_metadata
from worker.pipeline import subtitle_discovery as pipeline
from worker.pipeline.validation import EncodeValidator, timeline
from worker.tasks import execute


def test_manual_upload_removal_updates_shared_inventory_and_coverage(client, new_job, environment):
    ident, sibling = new_job["id"], peer(client)["id"]
    for job_id in (ident, sibling):
        ready(job_id)
    track = registered_upload(client, ident, code="ko").json()["track"]
    track_id = track["track_id"]
    path = environment.workspace_root / track["info"]["upload_path"]
    choices = {**CHOICES, "original_languages": ["ko"], "subtitle_track_ids": [track_id, 9]}
    assert save(client, ident, choices).status_code == 200
    assert "ko" not in read(client, sibling)["subtitle_discovery"]["missing"]
    url = f"/api/jobs/{sibling}/subtitles/{track_id}"
    response = client.delete(url)
    assert response.status_code == 200, response.text
    for job_id in (ident, sibling):
        value = read(client, job_id)
        assert track_id not in [t["track_id"] for t in value["tracks"]]
        assert value["track_selection"]["subtitle_track_ids"] == [9]
        assert "ko" in value["subtitle_discovery"]["missing"]
    assert path.is_file()
    assert client.delete(url).status_code == 200  # Idempotent inventory removal.
    assert client.delete(f"/api/jobs/{ident}/subtitles/9").status_code == 404  # Immutable native track.
    client.headers.clear()
    assert client.delete(url).status_code == 401


def test_manual_upload_removal_waits_for_sibling_work(client, new_job):
    ident, sibling = new_job["id"], peer(client)["id"]
    ready(ident)
    ready(sibling)
    track_id = registered_upload(client, ident).json()["track"]["track_id"]
    with session() as db:
        db.add(Task(job_id=sibling, type="mux", stage="REMUXING", status="RUNNING"))
        db.commit()
    assert client.delete(f"/api/jobs/{ident}/subtitles/{track_id}").status_code == 409


def test_alternative_search_processes_covered_language_and_skips_existing_result(
    client, new_job, monkeypatch, tmp_path
):
    ident = new_job["id"]
    ready(ident)  # English is already in the native inventory.
    with session() as db:
        job = db.get(MovieJob, ident)
        job.analysis = {**job.analysis, "video": {**job.analysis["video"], "fps": "24/1"}}
        db.commit()
    calls, processed = [], []
    monkeypatch.setattr(pipeline, "source_references", lambda ctx: [{"id": "9:1", "text": "Reference"}])

    def search(ctx, inventory):
        calls.append(inventory)
        assert inventory["search_mode"] == "alternatives"
        assert inventory["known_missing"] == ["en"]
        return {
            "decision": {
                "original_languages": ["en"],
                "original_language_sources": [],
                "summary": "Alternatives",
                "candidates": [
                    {
                        "language": "en",
                        "source_url": "https://example.com/subtitles",
                        "download_url": f"https://example.com/{number}.srt",
                        "format": "srt",
                        "release": str(number),
                        "reason": "Different candidate",
                    }
                    for number in (1, 2)
                ],
            }
        }

    monkeypatch.setattr(pipeline, "agent_request", search)
    monkeypatch.setattr(pipeline, "public_url", lambda url: url)
    monkeypatch.setattr(pipeline, "fetch_candidate", lambda *a: [(tmp_path / "input.srt", "input.srt", {})])

    def process(ctx, candidate, *args):
        processed.append(candidate.release)
        return {"track_id": 9 if candidate.release == "1" else 1000001, "duplicate": candidate.release == "1"}

    monkeypatch.setattr(pipeline, "process_file", process)
    response = client.post(
        f"/api/jobs/{ident}/subtitles/discover",
        json={"original_languages": ["en"], "target_languages": ["eng"], "search_mode": "alternatives"},
    )
    assert response.status_code == 202, response.text
    task = next(t for t in response.json()["tasks"] if t["type"] == "discover_subtitles")
    # An existing search must not silently absorb a different request.
    assert client.post(f"/api/jobs/{ident}/subtitles/discover", json={}).status_code == 202
    assert (
        client.post(f"/api/jobs/{ident}/subtitles/discover", json={"search_mode": "missing"}).status_code
        == 409
    )
    execute(task["id"])
    with session() as db:
        saved = db.get(Task, task["id"])
        assert saved.status == "SUCCEEDED", saved.error_message
        report = db.get(SourceTrackChoices, source_key(db.get(MovieJob, ident))).data["subtitle_discovery"]
    assert len(calls) == 1 and processed == ["1", "2"]
    assert report["missing"] == []
    assert [t["track_id"] for t in report["added_tracks"]] == [1000001]


def test_uhd_preparation_leaves_choices_empty_and_does_not_enable_production(client):
    value = client.get("/api/config").json()["uhd_preparation"]
    assert value["status"] == "choose_settings_per_job" and value["production_enabled"]
    assert all(v is None for v in value["options"].values())
    assert "preset" in value["missing_options"]
    assert next(s for s in value["stages"] if s["key"] == "inject_dynamic_metadata")["implemented"]
    assert inject_dynamic_metadata(["HandBrakeCLI"])[-2:] == ["--hdr-dynamic-metadata", "all"]


def test_configured_uhd_sdr_command_preserves_native_crop_and_explicit_target():
    video = {"width": 3840, "height": 2160, "bit_depth": 10, "color_space": "bt709"}
    crop = Crop(top=280, bottom=280, left=0, right=0)
    options = UHDEncodingOptions(codec="x265", encoder="x265_10bit", preset="fast", bit_depth=10)
    command = encode_uhd_command(
        "HandBrakeCLI",
        Path("source.mkv"),
        Path("out.mkv"),
        video,
        crop,
        options,
        EncodeTarget(rate_control="bitrate", bitrate_kbps=20000),
    )
    assert command[command.index("--width") + 1] == "3840"
    assert command[command.index("--height") + 1] == "1600"
    assert command[command.index("--encoder-preset") + 1] == "fast"
    assert command[command.index("--vb") + 1] == "20000" and "--two-pass" in command
    assert preparation(options)["production_enabled"]
    with pytest.raises(ValueError, match="Configure the 4K"):
        encode_uhd_command("hb", "s", "o", video, crop, UHDEncodingOptions(), EncodeTarget(crf=18))
    with pytest.raises(ValueError, match="does not upscale"):
        encode_uhd_command("hb", "s", "o", {**video, "width": 1920}, crop, options, EncodeTarget(crf=18))
    assert release_name("Movie", 2026, "x265", resolution_class="2160p").startswith("Movie.2026.2160p.")
    assert release_name("Movie", 2026, "x265").startswith("Movie.2026.1080p.")


@pytest.mark.parametrize(
    "metadata,expected",
    [
        ({"color_transfer": "smpte2084"}, "hdr"),
        ({"side_data_list": [{"side_data_type": "DOVI configuration record"}]}, "dolby_vision_detected"),
        (
            {"side_data_list": [{"side_data_type": "HDR Dynamic Metadata SMPTE2094-40 (HDR10+)"}]},
            "hdr10plus_detected",
        ),
        ({"side_data_list": [{"side_data_type": "Mastering display metadata"}]}, "static_metadata_detected"),
    ],
)
def test_uhd_metadata_detection_cannot_bypass_unimplemented_hdr_stages(metadata, expected):
    video = {"width": 3840, "height": 2160, "bit_depth": 10, **metadata}
    requirements = metadata_requirements(video)
    assert requirements[expected] and not requirements["bitstream_scan_complete"]
    options = UHDEncodingOptions(codec="x265", encoder="x265_10bit", preset="fast", bit_depth=10)
    with pytest.raises(ValueError):
        encode_uhd_command(
            "hb", "s", "o", video, Crop(top=0, bottom=0, left=0, right=0), options, EncodeTarget(crf=18)
        )


@pytest.mark.skipif(shutil.which("HandBrakeCLI") is None, reason="Requires the native worker image")
def test_native_uhd_sdr_encode_preserves_frames_and_cropped_dimensions(tmp_path):
    source, output = tmp_path / "source.mkv", tmp_path / "encoded.mkv"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=3840x2160:rate=24",
            "-frames:v",
            "8",
            "-c:v",
            "ffv1",
            "-threads",
            "1",
            str(source),
        ],
        check=True,
        capture_output=True,
    )

    def probe(path):
        return video_metadata(
            json.loads(
                subprocess.check_output(
                    ["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
                )
            )
        )

    video = probe(source)
    crop = Crop(top=280, bottom=280, left=0, right=0)
    # Explicit lightweight test settings; these are not production defaults.
    options = UHDEncodingOptions(
        codec="x264", encoder="x264", preset="ultrafast", bit_depth=8, extra_options="threads=2"
    )
    command = encode_uhd_command("HandBrakeCLI", source, output, video, crop, options, EncodeTarget(crf=24))
    subprocess.run(list(map(str, command)), check=True, capture_output=True, timeout=90)
    result = EncodeValidator().validate(
        video,
        probe(output),
        crop,
        options.model_dump(),
        timeline(source),
        timeline(output),
        output.stat().st_size,
    )
    assert result["valid"], result["errors"]
