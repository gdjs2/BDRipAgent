import json
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from shared.db import session
from shared.encoding import EncodeTarget
from shared.hdr import hdr_errors, hdr_info, review_image, validate_hdr_policy, validate_uhd_source
from shared.models import MovieJob, Task
from shared.uhd import UHDEncodingOptions
from worker.adapters.handbrake import Crop
from worker.adapters.hdr import FrameHDRStats, inspect, validate_frame_metadata, verify_mux
from worker.adapters.media import video_metadata
from worker.adapters.uhd import encode_uhd_command
from worker.pipeline.validation import EncodeValidator, timeline


def hdr_video(profile=None):
    sides = (
        []
        if profile is None
        else [
            {
                "side_data_type": "DOVI configuration record",
                "dv_profile": profile,
                "dv_bl_signal_compatibility_id": 6 if profile == 7 else 1,
                "rpu_present_flag": 1,
                "el_present_flag": int(profile == 7),
                "bl_present_flag": 1,
            }
        ]
    )
    return {
        "width": 3840,
        "height": 2160,
        "bit_depth": 10,
        "fps": "24/1",
        "duration": 2,
        "color_primaries": "bt2020",
        "color_transfer": "smpte2084",
        "color_space": "bt2020nc",
        "color_range": "tv",
        "sample_aspect_ratio": "1:1",
        "side_data_list": sides,
    }


def test_uhd_creation_has_explicit_settings_and_no_guessed_crf_analysis(client, environment):
    (environment.source_root / "UHD.mkv").write_bytes(b"source")
    response = client.post(
        "/api/jobs",
        json={"source_path": "UHD.mkv", "title": "UHD", "year": 2026, "analysis_profile": "x265-uhd"},
    )
    assert response.status_code == 201, response.text
    ident = response.json()["id"]
    assert ".2160p." in response.json()["release_name"]
    with session() as db:
        job = db.get(MovieJob, ident)
        job.analysis = {
            **job.analysis,
            "video": hdr_video(7),
            "crop": {"top": 0, "bottom": 0, "left": 0, "right": 0},
        }
        from backend.app.services import advance

        for task in db.scalars(select(Task).where(Task.job_id == ident)):
            task.status = "SUCCEEDED"
        advance(db, job)
        db.commit()
        assert job.state == "WAITING_FOR_ENCODE_SELECTION"
        assert not db.scalar(select(Task.id).where(Task.job_id == ident, Task.type == "crf_analysis"))
    url = f"/api/jobs/{ident}/uhd-encode-selection"
    assert client.post(url, json={"crf": 20}).status_code == 422
    assert client.post(url, json={"preset": "fast", "crf": 20}).status_code == 409
    assert (
        client.post(
            url,
            json={
                "preset": "fast",
                "crf": 20,
                "extra_options": "transfer=bt709",
                "dolby_vision_policy": "profile_81_base_layer",
            },
        ).status_code
        == 409
    )
    saved = client.post(
        url, json={"preset": "fast", "crf": 20, "dolby_vision_policy": "profile_81_base_layer"}
    )
    assert saved.status_code == 202, saved.text
    assert saved.json()["encode_config"]["data"]["profile_snapshot"]["preset"] == "fast"
    assert saved.json()["state"] == "ENCODING"


def test_dovi_policy_and_metadata_loss_are_explicit():
    with pytest.raises(ValueError, match="enhancement layer"):
        validate_hdr_policy(hdr_video(7), "preserve")
    assert not hdr_errors(hdr_video(7), hdr_video(8), "profile_81_base_layer")
    assert hdr_errors(hdr_video(8), hdr_video())
    assert hdr_errors(hdr_video(7), hdr_video(8))
    with pytest.raises(ValueError, match="only to Dolby Vision Profile 7"):
        validate_hdr_policy(hdr_video(8), "profile_81_base_layer")


def test_uhd_release_accepts_preset_specific_logs_but_requires_complete_frame_totals(tmp_path):
    from worker.adapters.release_runner import uhd_encoder_summary

    path = tmp_path / "encode.log"
    path.write_text(
        "x265 [info]: Main 10 profile, Level-5 (Main tier)\nx265 [info]: frame I: 1\nx265 [info]: frame P: 3\nx265 [info]: frame B: 12\n"
    )
    assert "frame B: 12" in uhd_encoder_summary(path, 16)
    with pytest.raises(ValueError, match="all validated"):
        uhd_encoder_summary(path, 17)
    path.write_text("x265 [info]: frame I: 16\n")
    with pytest.raises(ValueError):
        uhd_encoder_summary(path, 16)


def test_hdr_validation_requires_real_metadata_and_rejects_payload_changes():
    crop = Crop(top=0, bottom=0, left=0, right=0)
    before = {**FrameHDRStats().result(), "decoded_frames": 16, "dovi_frames": 16, "dovi_payload_frames": 16}
    assert validate_frame_metadata(hdr_video(8), hdr_video(8), before, before, crop, "preserve")["valid"]
    changed = {**before, "dovi_payload_sha256": "changed"}
    assert not validate_frame_metadata(hdr_video(8), hdr_video(8), before, changed, crop, "preserve")["valid"]
    missing = FrameHDRStats().result()
    assert not validate_frame_metadata(hdr_video(8), hdr_video(8), missing, missing, crop, "preserve")[
        "valid"
    ]
    plus = {**before, "dovi_frames": 0, "hdr10plus_frames": 16}
    assert not validate_frame_metadata(
        hdr_video(), hdr_video(), plus, {**plus, "hdr10plus_payload_sha256": "changed"}, crop, "preserve"
    )["valid"]
    static = {
        **hdr_video(),
        "side_data_list": [{"side_data_type": "Content light level metadata", "max_content": 1000}],
    }
    assert hdr_errors(static, hdr_video())
    with pytest.raises(ValueError, match="configuration record"):
        validate_uhd_source({**hdr_video(), "side_data_list": [{"side_data_type": "Dolby Vision RPU Data"}]})
    with pytest.raises(ValueError, match="4:2:0"):
        validate_uhd_source({**hdr_video(), "pix_fmt": "yuv422p10le"})


@pytest.mark.skipif(shutil.which("HandBrakeCLI") is None, reason="Requires the native worker image")
@pytest.mark.parametrize(
    "kind,cropped",
    [
        ("hdr10", False),
        ("dovi81", False),
        ("dovi81", True),
        ("hdr10plus", False),
        ("hlg", False),
        ("dovi84", False),
        ("dovi81-bitrate", False),
    ],
)
def test_native_hdr_metadata_encoding_remux_and_review(
    tmp_path, kind, cropped, client, environment, monkeypatch
):
    import av

    source = tmp_path / "source.mkv"
    encoded, final = tmp_path / "encoded.mkv", tmp_path / "final.mkv"
    dovi = kind.startswith("dovi")
    rpu = Path(__file__).with_name("fixtures") / ("dovi84-rpu.bin" if kind == "dovi84" else "dovi8-rpu.bin")
    transfer = "arib-std-b67" if kind in ("hlg", "dovi84") else "smpte2084"
    parameters = (
        f"pools=1:frame-threads=1:bframes=3:keyint=16:colorprim=bt2020:transfer={transfer}:"
        "colormatrix=bt2020nc:range=limited"
    )
    if transfer == "smpte2084":
        parameters += ":master-display=G(13250,34500)B(7500,3000)R(34000,16000)WP(15635,16450)L(10000000,1):max-cll=1000,400"
    if dovi and shutil.which("dovi_tool") is None:
        pytest.skip("Requires dovi_tool to construct a synthetic Dolby Vision source")
    raw = tmp_path / "raw.hevc"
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
            "16",
            "-pix_fmt",
            "yuv420p10le",
            "-c:v",
            "libx265",
            "-preset",
            "ultrafast",
            "-x265-params",
            parameters,
            str(raw if dovi or kind == "hdr10plus" else source),
        ],
        check=True,
        capture_output=True,
        timeout=120,
    )
    if dovi or kind == "hdr10plus":
        injected = tmp_path / "injected.hevc"
        if dovi:
            subprocess.run(
                ["dovi_tool", "inject-rpu", "-i", str(raw), "--rpu-in", str(rpu), "-o", str(injected)],
                check=True,
                capture_output=True,
            )
        else:
            inject_synthetic_hdr10plus(raw, injected)
        subprocess.run(
            ["mkvmerge", "-o", str(source), "--default-duration", "0:24fps", str(injected)],
            check=True,
            capture_output=True,
        )

    def run(command, output=None, **kwargs):
        result = subprocess.run(list(map(str, command)), check=True, capture_output=True, timeout=120)
        if output:
            output.write_bytes(result.stdout)
        return result.stdout.decode(errors="replace")

    def output(category, name):
        path = tmp_path / category / name
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    ctx = SimpleNamespace(
        settings=SimpleNamespace(ffmpeg_bin="ffmpeg", ffprobe_bin="ffprobe"),
        run=run,
        output=output,
        artifact=lambda *a, **k: None,
    )

    def probe(path):
        return video_metadata(
            json.loads(run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", path]))
        )

    original = inspect(ctx, source, probe(source), "source")
    assert hdr_info(original)["transfer"] == transfer
    if kind == "hdr10plus":
        assert hdr_info(original)["hdr10plus"]
    if dovi:
        assert hdr_info(original)["dolby_vision"]["dv_profile"] == 8
    crop = Crop(top=16 if cropped else 0, bottom=16 if cropped else 0, left=0, right=0)
    options = UHDEncodingOptions(
        codec="x265",
        encoder="x265_10bit",
        preset="ultrafast",
        bit_depth=10,
        video_profile="main10",
        extra_options="pools=1:frame-threads=1:bframes=3",
    )
    target = (
        EncodeTarget(rate_control="bitrate", bitrate_kbps=10000)
        if kind.endswith("bitrate")
        else EncodeTarget(crf=28)
    )
    run(encode_uhd_command("HandBrakeCLI", source, encoded, original, crop, options, target))
    result = inspect(ctx, encoded, probe(encoded), "encoded")
    first, second = FrameHDRStats(), FrameHDRStats()
    source_pts, encoded_pts = timeline(source, hdr_stats=first), timeline(encoded, hdr_stats=second)
    validation = EncodeValidator().validate(
        original,
        result,
        crop,
        {**options.model_dump(), "workflow": "uhd"},
        source_pts,
        encoded_pts,
        encoded.stat().st_size,
    )
    assert validation["valid"], validation["errors"]
    hdr_validation = validate_frame_metadata(
        original, result, first.result(), second.result(), crop, "preserve"
    )
    assert hdr_validation["valid"], hdr_validation
    run(["mkvmerge", "-o", final, encoded])
    verify_mux(ctx, encoded, final, result, probe(final))
    with av.open(str(encoded)) as media:
        image = review_image(next(media.decode(video=0)), result)
    assert image.size == crop.dimensions(3840, 2160) and image.mode == "RGB"
    if kind == "hdr10":
        check_hdr_browser_preview(tmp_path, encoded, environment)
    if dovi and cropped:
        run_worker_workflow(client, environment, monkeypatch, source)


def run_worker_workflow(client, environment, monkeypatch, source):
    """Exercise persisted worker stages, screenshot review and local release output."""
    import yaml

    from shared.config import behavior, get_settings
    from worker.tasks import execute

    config = behavior()
    config.update(
        candidate_count=8, candidate_sample_seconds=0.25, duplicate_hash_distance=0, minimum_blur_score=0
    )
    config_path = environment.source_root.parent / "acceptance.yaml"
    config_path.write_text(yaml.safe_dump(config))
    monkeypatch.setenv("CONFIG_PATH", str(config_path))
    get_settings.cache_clear()
    raw = environment.source_root.parent / "pipeline.hevc"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-i",
            str(source),
            "-map",
            "0:v:0",
            "-c",
            "copy",
            "-bsf:v",
            "hevc_mp4toannexb",
            str(raw),
        ],
        check=True,
        capture_output=True,
    )
    raw.write_bytes(raw.read_bytes() * 12)
    subprocess.run(
        [
            "mkvmerge",
            "-o",
            str(environment.source_root / "Pipeline.mkv"),
            "--default-duration",
            "0:24fps",
            str(raw),
        ],
        check=True,
        capture_output=True,
    )
    created = client.post(
        "/api/jobs",
        json={
            "source_path": "Pipeline.mkv",
            "title": "UHD pipeline test",
            "year": 2026,
            "analysis_profile": "x265-uhd",
            "screenshot_policy": {
                "decoder": "cpu",
                "strategy": "local",
                "count": 7,
                "representative": 4,
                "encode_challenging": 3,
                "min_spacing_seconds": 0,
                "min_timeline_bins": 1,
                "max_per_scene": 20,
            },
        },
    )
    assert created.status_code == 201, created.text
    ident = created.json()["id"]
    base = f"/api/jobs/{ident}"
    for _ in range(40):
        job = client.get(base).json()
        failed = [t for t in job["tasks"] if t["status"] == "FAILED"]
        assert not failed, [
            (
                t["type"],
                t.get("error_message"),
                (environment.workspace_root / ident / t["log_path"]).read_text()[-5000:],
            )
            for t in failed
        ]
        if job["state"] == "COMPLETE":
            break
        if job["state"] == "WAITING_FOR_ENCODE_SELECTION":
            response = client.post(
                base + "/uhd-encode-selection",
                json={"preset": "ultrafast", "crf": 28, "extra_options": "pools=1:frame-threads=1:bframes=3"},
            )
        elif job["track_analysis_complete"] and job["track_selection"] is None:
            response = client.post(
                base + "/tracks/selection", json={"audio_track_ids": [], "subtitle_track_ids": []}
            )
        elif job["state"] == "WAITING_FOR_SCREENSHOT_SELECTION":
            listing = client.get(base + "/screenshots").json()
            chosen = listing["items"][0]["candidate_id"]
            curated = client.patch(
                base + "/screenshots/best",
                json={"candidate_ids": [chosen], "shared_revision": listing["shared_best"]["revision"]},
            )
            assert curated.status_code == 200, curated.text
            response = client.post(base + "/screenshots/selection", json={"candidate_ids": [chosen]})
        elif job["state"] == "WAITING_FOR_RELEASE_DETAILS":
            response = client.post(
                base + "/release",
                json={
                    "chinese_name": "UHD流程测试",
                    "source": "Synthetic 2160p HDR Dolby Vision test",
                    "tracker": "https://example.invalid/announce",
                    "upload_screenshots": False,
                },
            )
        else:
            with session() as db:
                task = db.scalar(
                    select(Task)
                    .where(Task.job_id == ident, Task.status == "QUEUED", Task.lane != "quality")
                    .order_by(Task.created_at)
                )
                assert task is not None, job["state"]
                task_id = task.id
            execute.run(task_id)
            continue
        assert response.is_success, response.text
    assert job["state"] == "COMPLETE", job["state"]
    assert job["validation"]["hdr_validation"]["valid"]
    assert ".2160p." in job["release_name"] and ".DV.HDR" in job["release_name"]
    assert {"HDR_MUX_VALIDATION", "SCREENSHOT_SOURCE", "SCREENSHOT_ENCODE", "RELEASE_TORRENT"} <= {
        a["artifact_type"] for a in job["artifacts"]
    }
    from shared.paths import artifact_root

    nfo = next(a for a in job["artifacts"] if a["artifact_type"] == "RELEASE_NFO")
    assert (
        b"Dolby Vision Profile 8.1"
        in (artifact_root(environment, ident, nfo["storage"]) / nfo["path"]).read_bytes()
    )


def inject_synthetic_hdr10plus(source, output):
    """Attach generated one-window ST 2094-40 metadata to each HEVC picture."""
    import re

    bits = "".join(
        f"{value:0{width}b}"
        for value, width in [
            (1, 2),
            (10000000, 27),
            (0, 1),  # window count, target peak, peak grid flag
            (10000, 17),
            (10000, 17),
            (10000, 17),
            (5000, 17),
            (0, 4),
            (0, 10),
            (0, 1),
            (0, 1),
            (0, 1),
        ]
    )
    bits += "0" * (-len(bits) % 8)
    payload = bytes.fromhex("b5003c00010401") + int(bits, 2).to_bytes(len(bits) // 8, "big")
    rbsp = bytes([4, len(payload)]) + payload + b"\x80"
    escaped, zeros = bytearray(), 0
    for value in rbsp:
        if zeros >= 2 and value <= 3:
            escaped.append(3)
            zeros = 0
        escaped.append(value)
        zeros = zeros + 1 if value == 0 else 0
    result = bytearray()
    for nal in re.split(b"\x00\x00(?:\x00)?\x01", source.read_bytes()):
        if not nal:
            continue
        if ((nal[0] >> 1) & 0x3F) <= 31 and nal[2] & 0x80:
            result.extend(b"\x00\x00\x00\x01\x4e" + bytes([nal[1] & 7]) + escaped)
        result.extend(b"\x00\x00\x00\x01" + nal)
    output.write_bytes(result)


def check_hdr_browser_preview(root, encoded, settings):
    import asyncio
    import io

    import av
    import numpy as np

    from backend.app.media_preview import MediaPreview

    captions = root / "review.srt"
    captions.write_text("1\n00:00:00,000 --> 00:00:00,600\nHDR REVIEW SUBTITLE\n")
    subprocess.run(
        [
            settings.subtitleedit_bin,
            str(captions),
            "bluraysup",
            "--resolution:1920x1080",
            "--fps:24",
            "--font-size:36",
            f"--output-folder:{root}",
            "--output-filename:review.sup",
        ],
        check=True,
        capture_output=True,
    )
    movie = root / "captioned.mkv"
    subprocess.run(
        ["mkvmerge", "-o", str(movie), str(encoded), str(root / "review.sup")],
        check=True,
        capture_output=True,
    )

    async def render():
        preview = MediaPreview()
        try:
            info = await preview.info(movie)
            assert info["display_transform"] == "HDR to SDR review preview"
            plain = await preview.segment(movie, info, 0, 0, -1, -1)
            captioned = await preview.segment(movie, info, 0, 0, -1, 1)
            return plain, captioned
        finally:
            await preview.close()

    pictures = []
    for data in asyncio.run(render()):
        with av.open(io.BytesIO(data), format="mpegts") as media:
            frame = next(media.decode(video=0))
            assert frame.width == 1280 and frame.height == 720
            pictures.append(frame.to_ndarray(format="rgb24").astype(np.int16))
    changed = np.max(np.abs(pictures[1] - pictures[0]), axis=2) > 50
    assert changed[600:].sum() > 100, "1080p PGS must be scaled into the bottom of the 4K review canvas"
