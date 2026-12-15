import json
import re
from contextlib import ExitStack

import numpy as np
from sqlalchemy import delete, select

from shared.config import profiles
from shared.db import session
from shared.encoding import is_smoke_test
from shared.languages import language_tag
from shared.media_details import encoder_summary
from shared.models import CRFResult, EncodeConfig, MovieTrack, TrackSelection
from shared.naming import release_name, track_name
from shared.original_languages import is_original, movie_languages
from shared.paths import contained, write_json
from shared.subtitles import SUBTITLE_ANALYSIS_VERSION, subtitle_is_resolved
from worker.adapters.handbrake import Crop, encode_command, parse_progress
from worker.adapters.integrations import CRFStudioAdapter, Sup2supAdapter
from worker.adapters.media import analyze, probe, video_metadata
from worker.adapters.mkvtoolnix import MKVToolNixProgress
from worker.adapters.source_tracks import extract_tracks, link_file
from worker.adapters.subtitles import classify as classify_subtitle
from worker.adapters.subtitles import prepare as prepare_subtitle
from worker.adapters.track_review import review_tracks
from worker.adapters.video_quality import measure as measure_quality
from worker.pipeline.artifact_archives import archive_artifacts
from worker.pipeline.audio_imports import review_uploaded_audio
from worker.pipeline.mux_publication import begin_mux, publish_mux, seal_mux
from worker.pipeline.release_naming import name_release
from worker.pipeline.subtitle_discovery import discover_subtitles
from worker.pipeline.subtitle_imports import review_uploaded_subtitle
from worker.pipeline.track_analysis import analyze_tracks
from worker.pipeline.validation import (
    EncodeValidator,
    ValidationFailure,
    current_validation,
    file_sha256,
    file_stamp,
    pinned_input,
    verify_mux_picture,
)
from worker.pipeline.validation import timeline as timeline
from worker.progress import plan as progress_plan


def update_analysis(extra):
    def save(db, job):
        job.analysis = {**job.analysis, **extra}

    return save


def analyze_source(ctx):
    result = (
        ctx.job.analysis if all(k in ctx.job.analysis for k in ("video", "crop", "tracks")) else analyze(ctx)
    )
    if ctx.job.analysis.get("workflow") == "uhd":
        from shared.hdr import hdr_info, validate_uhd_source

        validate_uhd_source(result["video"])
        info = hdr_info(result["video"])
        label = (
            "DV.HLG"
            if info["dolby_vision"] and info["transfer"] == "arib-std-b67"
            else "DV.HDR"
            if info["dolby_vision"]
            else "HDR10Plus"
            if info["hdr10plus"]
            else "HLG"
            if info["transfer"] == "arib-std-b67"
            else "HDR"
            if info["hdr"]
            else None
        )
        result = {**result, "hdr_label": label}
    path = ctx.output("metadata", "source-scan.json")
    write_json(path, result)
    ctx.artifact(path, "SOURCE_METADATA")
    from worker.pipeline.track_analysis import save_analysis

    def save(db, job):
        save_analysis(db, job, result)
        if ctx.job.analysis.get("workflow") == "uhd":
            job.analysis = {**job.analysis, "hdr_label": result.get("hdr_label")}

    return save


def review_source_tracks(ctx):
    return analyze_tracks(
        ctx,
        scan=analyze,
        prepare_subtitle=prepare_subtitle,
        classify_subtitle=classify_subtitle,
        review_tracks=review_tracks,
    )


def prepare_tracks(ctx):
    with session() as db:
        selection = db.scalar(select(TrackSelection).where(TrackSelection.job_id == ctx.job.id))
    crop = Crop(**ctx.job.analysis["crop"])
    tracks = {
        t["track_id"]: t for t in [*ctx.job.analysis["tracks"], *ctx.job.analysis.get("uploaded_tracks", [])]
    }
    # These arrays are the user's ordered choices, not sets: retain their order through preparation and mux.
    chosen = [tracks[i] for i in [*selection.audio_track_ids, *selection.subtitle_track_ids]]
    steps = progress_plan(ctx, extraction=25, processing=75)
    native = [t for t in chosen if t.get("origin") not in ("upload", "discovery")]
    files, _ = extract_tracks(steps["extraction"], native) if native else ({}, None)
    for track in chosen:
        if track.get("origin") in ("upload", "discovery"):
            source = contained(ctx.settings.workspace_root, track["upload_path"], exists=True)
            path = ctx.output("uploaded-tracks", f"{track['upload_id']}{source.suffix}")
            link_file(source, path)
            files[track["track_id"]] = {"path": path, "timestamps": None}
    steps["extraction"].done("Selected tracks available")
    track_steps = (
        progress_plan(
            steps["processing"], **{str(t["track_id"]): 1 if t["kind"] == "audio" else 10 for t in chosen}
        )
        if chosen
        else {}
    )
    extraction = [
        (track, files[track["track_id"]]["path"], files[track["track_id"]]["timestamps"]) for track in chosen
    ]

    prepared = []
    for track, path, timestamps in extraction:
        track_id = track["track_id"]
        audio = track["kind"] == "audio"
        step = track_steps[str(track_id)]
        relative = ctx.artifact(path, "AUDIO" if audio else "SUBTITLE_ORIGINAL", info={"track_id": track_id})
        item = {**track, "path": relative}
        if audio and timestamps is not None:
            item["timestamps"] = ctx.artifact(timestamps, "AUDIO_TIMESTAMPS")
        elif not audio and (track.get("origin") != "upload" or track.get("discovery")):
            subtitle_steps = progress_plan(
                step, detection=40 if not subtitle_is_resolved(item) else 0, crop=60
            )
            subtitle_steps["crop"].progress(None, phase=f"Processing subtitle track {track_id}")
            if not subtitle_is_resolved(item):
                if item.get("subtitle_detection", {}).get("schema_version") == SUBTITLE_ANALYSIS_VERSION:
                    raise ValueError(
                        f"Track {track_id}: review unresolved language or SDH before preparation"
                    )
                item = classify_subtitle(subtitle_steps["detection"], item, path)
                subtitle_steps["detection"].done("Subtitle analysis complete")
            cached = ctx.job.analysis.get("prepared_track_cache", {}).get(str(track_id), {}).get("path")
            if cached and contained(ctx.workspace, cached).is_file():
                item["path"] = cached
                subtitle_steps["crop"].done(f"Reusing cropped subtitle track {track_id}")
            else:
                cropped = ctx.output("subtitles", f"track-{track_id}.cropped.sup")
                subtitle_steps["crop"].progress(None, phase=f"Cropping subtitle track {track_id}")
                provenance = track.get("discovery", {})
                shared_crop = (
                    contained(
                        ctx.settings.workspace_root, track["upload_path"].rsplit("/", 1)[0] + "/cropped.sup"
                    )
                    if track.get("discovery", {}).get("crop_checked")
                    else None
                )
                if (
                    shared_crop
                    and shared_crop.is_file()
                    and provenance.get("crop") == crop.model_dump()
                    and provenance.get("source_video")
                    == {key: ctx.job.analysis["video"][key] for key in ("width", "height")}
                ):
                    link_file(shared_crop, cropped)
                    ctx.log(f"Reusing Sup2sup-checked discovery crop for track {track_id}.")
                else:
                    Sup2supAdapter().crop(
                        subtitle_steps["crop"], path, cropped, crop, ctx.job.analysis["video"]
                    )
                item["path"] = ctx.artifact(cropped, "SUBTITLE_CROPPED", info={"track_id": track_id})
        prepared.append(item)
        step.done(f"Track {track_id} prepared", completed_tracks=len(prepared), total_tracks=len(chosen))
    name = release_name(
        ctx.job.title,
        ctx.job.year,
        profiles()[ctx.job.analysis_profile]["codec"],
        [t for t in prepared if t["kind"] == "audio"],
        resolution_class="2160p" if ctx.job.analysis.get("workflow") == "uhd" else "1080p",
        dynamic_range=ctx.job.analysis.get("hdr_label"),
        rerip=ctx.job.rerip,
    )

    def save(db, job):
        save_prepared_tracks(db, job, prepared)
        job.release_name = ("SMOKE-TEST." if is_smoke_test(job) else "") + name

    return save


def save_prepared_tracks(db, job, prepared):
    detected = {t["track_id"]: t for t in prepared if t["kind"] == "subtitles"}
    tracks = [detected.get(t["track_id"], t) for t in job.analysis.get("tracks", [])]
    cache = {**job.analysis.get("prepared_track_cache", {}), **{str(t["track_id"]): t for t in prepared}}
    job.analysis = {
        **job.analysis,
        "prepared_tracks": prepared,
        "prepared_track_cache": cache,
        "tracks": tracks,
    }
    for row in db.scalars(
        select(MovieTrack).where(MovieTrack.job_id == job.id, MovieTrack.kind == "subtitles")
    ):
        if row.track_id in detected:
            row.info = detected[row.track_id]


def crf_analysis(ctx):
    result = CRFStudioAdapter().run_analysis(
        ctx, profiles()[ctx.job.analysis_profile], Crop(**ctx.job.analysis["crop"])
    )
    path = ctx.output("crf", "normalized.json")
    write_json(path, result)
    ctx.artifact(path, "CRF_RESULTS")

    def save(db, job):
        db.execute(delete(CRFResult).where(CRFResult.job_id == job.id))
        db.add(CRFResult(job_id=job.id, data=result))

    return save


def encode(ctx):
    with session() as db:
        config = db.scalar(select(EncodeConfig).where(EncodeConfig.job_id == ctx.job.id)).data
    if is_smoke_test(ctx.job) != (config.get("execution_mode") == "smoke"):
        raise ValueError("Smoke test selection does not match the job")
    if is_smoke_test(ctx.job):
        source = ctx.source()
        ctx.log("SMOKE TEST: skipping HandBrake encoding; downstream stages will reuse the source video.")
        inspection_path = ctx.output("encode", "smoke-source.json")
        inspection = json.loads(ctx.run([ctx.settings.mkvmerge_bin, "-J", source], output=inspection_path))
        video_tracks = [t for t in inspection["tracks"] if t["type"] == "video"]
        if len(video_tracks) != 1:
            raise ValueError("Smoke test requires exactly one source video track")
        ctx.artifact(inspection_path, "SOURCE_METADATA")
        report = ctx.output("encode", "smoke-test.json")
        write_json(report, {"smoke_test": True, "encoding_skipped": True, "source_path": ctx.job.source_path})
        ctx.artifact(report, "SMOKE_TEST")
        return update_analysis(
            {
                "encoder_average_qp": {},
                "encoding_skipped": True,
                "smoke_video_track_id": video_tracks[0]["id"],
            }
        )
    ctx.progress(None, phase="Preparing video encoder")
    encode_dir = (
        "encode/revisions/" + ctx.job.analysis["encode_revision"]["id"]
        if ctx.job.analysis.get("encode_revision")
        else "encode"
    )
    output = ctx.output(encode_dir, "video.mkv")
    if config["profile_snapshot"].get("workflow") == "uhd":
        from shared.encoding import EncodeTarget
        from shared.uhd import UHDEncodingOptions
        from worker.adapters.uhd import encode_uhd_command

        snapshot = config["profile_snapshot"]
        command = encode_uhd_command(
            ctx.settings.handbrake_bin,
            ctx.source(),
            output,
            ctx.job.analysis["video"],
            Crop(**ctx.job.analysis["crop"]),
            UHDEncodingOptions.model_validate(
                {key: value for key, value in snapshot.items() if key in UHDEncodingOptions.model_fields}
            ),
            EncodeTarget.model_validate(
                {key: config[key] for key in ("rate_control", "crf", "bitrate_kbps") if key in config}
            ),
            dolby_vision_policy=snapshot.get("dolby_vision_policy", "preserve"),
        )
        ctx.progress(None, phase="Encoding UHD video with native HDR/DoVi metadata passthrough")
    else:
        command = encode_command(
            ctx.settings.handbrake_bin,
            ctx.source(),
            output,
            ctx.job.analysis["video"],
            Crop(**ctx.job.analysis["crop"]),
            config["profile_snapshot"],
            config.get("crf"),
            rate_control=config.get("rate_control", "crf"),
            bitrate_kbps=config.get("bitrate_kbps"),
        )
    ctx.run(
        command,
        progress_parser=parse_progress,
        pausable=True,
    )
    ctx.progress(None, phase="Saving encoded video and encoder statistics")
    path = ctx.artifact(output, "ENCODED_VIDEO")
    log_text = ctx.log_path.read_text(errors="replace")
    summary = encoder_summary(log_text, config["codec"])
    if summary:
        info_path = ctx.output(encode_dir, ctx.job.release_name + ".encoder.txt")
        info_path.write_text(summary + "\n", encoding="utf-8")
        ctx.artifact(info_path, "ENCODER_INFO")
    stats = {}
    for line in log_text.splitlines():
        match = re.search(r"frame\s+([IPB]):.*?(?:Avg QP:|QP:)\s*([\d.]+)", line, re.I)
        if match:
            stats[match[1].upper()] = float(match[2])
    return update_analysis({"encoded_path": path, "encoder_average_qp": stats})


def inspect_encode(ctx, steps, config, source, encoded, canonical):
    frame_index = {}
    steps["metadata"].progress(None, phase="Reading encoded video metadata")
    metadata = video_metadata(probe(ctx, encoded, "encoded-probe.json"))
    if config["profile_snapshot"].get("workflow") == "uhd":
        from worker.adapters.hdr import inspect

        metadata = inspect(ctx, encoded, metadata, "encoded-metadata")
    steps["metadata"].done("Encoded metadata ready")
    ctx.log("Decoding source and encoded video to validate frame counts and timestamp correspondence")

    from worker.adapters.frame_preview import inspect_video, save_preview_index, source_inspection

    original = source_inspection(ctx, steps["source"], pinned_source=source)
    source_pts = original[0]
    index_path = ctx.output("encode", "source-frame-pts.npy")
    np.save(index_path, source_pts)
    frame_index["source_frame_index"] = ctx.artifact(index_path, "SOURCE_FRAME_INDEX")
    output = inspect_video(ctx, encoded, steps["encoded"], metadata, "Validating encoded frames")
    encoded_pts = output[0]
    steps["checks"].progress(None, phase="Checking frame correspondence and encode settings")
    result = EncodeValidator().validate(
        ctx.job.analysis["video"],
        metadata,
        Crop(**ctx.job.analysis["crop"]),
        config["profile_snapshot"],
        source_pts,
        encoded_pts,
        encoded.stat().st_size,
    )
    from shared.hdr import hdr_info

    if config["profile_snapshot"].get("workflow") == "uhd" and hdr_info(ctx.job.analysis["video"])["hdr"]:
        from worker.adapters.hdr import validate_frame_metadata

        report = validate_frame_metadata(
            ctx.job.analysis["video"],
            metadata,
            original[3],
            output[3],
            Crop(**ctx.job.analysis["crop"]),
            config["profile_snapshot"].get("dolby_vision_policy", "preserve"),
        )
        result["hdr_validation"] = report
        result["errors"].extend(report["errors"])
        result["valid"] = not result["errors"]
        path = ctx.output("hdr", "frame-validation.json")
        write_json(path, report)
        ctx.artifact(path, "HDR_FRAME_VALIDATION")
    if result["valid"]:
        frame_index["frame_preview_index"] = save_preview_index(
            ctx, ctx.source(), canonical, original, output
        )
    return result, metadata, frame_index


def validate(ctx, *, previous_report=None):
    frame_index = {}
    steps = progress_plan(ctx, metadata=2, source=44, encoded=44, checks=10)
    smoke = is_smoke_test(ctx.job)
    with session() as db:
        row = db.scalar(select(EncodeConfig).where(EncodeConfig.job_id == ctx.job.id))
        if row is None or (not smoke and "profile_snapshot" not in row.data):
            raise ValueError(
                "Validation requires the saved encoding profile; the retained encode was not accepted"
            )
        config = row.data
    if smoke:
        if config.get("execution_mode") != "smoke" or not ctx.job.analysis.get("encoding_skipped"):
            raise ValueError("Smoke test requires an explicitly skipped encoding task")
        from worker.pipeline.smoke import validation_report

        ctx.log("SMOKE TEST: checking source readability; encode validation is skipped, not passed.")
        result = validation_report(ctx)
        metadata = ctx.job.analysis["video"]
    else:
        encoded = contained(ctx.workspace, ctx.job.analysis["encoded_path"], exists=True)
        with pinned_input(ctx.source()) as (source, source_stamp), pinned_input(encoded) as (pinned, stamp):
            if previous_report is not None and source_stamp != previous_report.get("source_stamp"):
                raise ValueError(
                    "The source differs from the accepted validation; only the working encode may be restored"
                )
            digest = file_sha256(pinned, ctx.check)
            if previous_report is not None and digest != previous_report["encoded_identity"]["sha256"]:
                raise ValueError("The working encode no longer matches its validated content")
            result, metadata, frame_index = inspect_encode(ctx, steps, config, source, pinned, encoded)
            result["source_stamp"] = source_stamp
            result["encoded_identity"] = {
                "path": ctx.job.analysis["encoded_path"],
                "revision": ctx.job.analysis.get("encode_revision", {}).get("id"),
                "sha256": digest,
                "file_stamp": stamp,
            }
    result["metrics"]["average_qp"] = ctx.job.analysis.get("encoder_average_qp", {})
    path = ctx.output("encode", "validation.json")
    write_json(path, result)
    ctx.artifact(path, "VALIDATION")
    if not smoke and not result["valid"]:
        raise ValidationFailure(result)

    def accept(db, job):
        if not smoke and not current_validation(ctx, job, result):
            raise ValueError("The validated encode changed before its result was accepted")
        job.validation = result
        job.analysis = {**job.analysis, "encoded_video": metadata, **frame_index}

    return accept


def mux_command(ctx, output, *, video=None, source=None):
    if source is None:
        source = ctx.source()
    smoke = is_smoke_test(ctx.job)
    if video is None:
        video = source if smoke else contained(ctx.workspace, ctx.job.analysis["encoded_path"], exists=True)
    video_id = ctx.job.analysis["smoke_video_track_id"] if smoke else 0
    tracks = ctx.job.analysis["prepared_tracks"]
    originals = movie_languages(ctx.job.analysis, metadata=getattr(ctx.job, "imdb_metadata", None))
    metrics = ctx.job.validation["metrics"]
    video_offset_ms = (metrics["source_first_pts"] - metrics["encoded_first_pts"]) * 1000
    command = [
        ctx.settings.mkvmerge_bin,
        "--gui-mode",
        "-o",
        str(output),
        "--title",
        f"{ctx.job.title} ({ctx.job.year})",
        "--track-name",
        f"{video_id}:SMOKE TEST - Source reused" if smoke else f"{video_id}:",
        "--original-flag",
        f"{video_id}:1",
        "--video-tracks",
        str(video_id),
        "--no-audio",
        "--no-subtitles",
        "--no-chapters",
        "--no-global-tags",
        "--no-track-tags",
        "--no-attachments",
        "--sync",
        f"{video_id}:{round(video_offset_ms)}",
        str(video),
    ]
    for track in tracks:
        command += [
            "--language",
            f"0:{track['language']}",
            "--track-name",
            f"0:{track_name(track)}",
            "--default-track-flag",
            f"0:{int(track['default'])}",
            "--forced-display-flag",
            f"0:{int(track['forced'])}",
            "--hearing-impaired-flag",
            f"0:{int(track.get('hearing_impaired', False))}",
            "--visual-impaired-flag",
            f"0:{int(track.get('visual_impaired', False))}",
            "--commentary-flag",
            f"0:{int(track.get('commentary', False))}",
            "--original-flag",
            f"0:{int(is_original(track, originals))}",
        ]
        if track.get("timestamps"):
            command += ["--timestamps", f"0:{contained(ctx.workspace, track['timestamps'], exists=True)}"]
        command += [str(contained(ctx.workspace, track["path"], exists=True))]
    # Read chapters/global tags directly from immutable input without importing unselected tracks.
    command += [
        "--no-video",
        "--no-audio",
        "--no-subtitles",
        "--no-attachments",
        "--no-track-tags",
        str(source),
    ]
    command += ["--track-order", ",".join([f"0:{video_id}", *(f"{i}:0" for i in range(1, len(tracks) + 1))])]
    return command


def mux(ctx):
    smoke = is_smoke_test(ctx.job)
    accept_legacy = None
    original_report = ctx.job.validation
    smoke_ready = (
        ctx.job.analysis.get("encoding_skipped") is True
        and ctx.job.validation.get("smoke_test") is True
        and ctx.job.validation.get("skipped") is True
        and ctx.job.validation.get("source_readable") is True
        and ctx.job.validation.get("valid") is None
        and not ctx.job.validation.get("errors")
    )
    if smoke and not smoke_ready:
        raise ValueError("Smoke remux requires a readable source and explicitly skipped encode validation")
    if not smoke and not ctx.job.validation.get("valid"):
        raise ValueError("Remux requires a passing validation report")
    if not smoke:
        identity = ctx.job.validation.get("encoded_identity")
        if identity is None or not current_validation(ctx, ctx.job, ctx.job.validation):
            # A copy restored from backup may have a new inode. Never bless a
            # new movie under an existing approval: prove the old bytes first.
            if identity is not None:
                if not isinstance(identity, dict):
                    raise ValueError("Invalid stored encode validation identity")
                relative = ctx.job.analysis["encoded_path"]
                revision = ctx.job.analysis.get("encode_revision", {}).get("id")
                if identity.get("path") != relative or identity.get("revision") != revision:
                    raise ValueError("The working encode path or revision changed")
                if not isinstance(identity.get("sha256"), str) or len(identity["sha256"]) != 64:
                    raise ValueError("Invalid stored encode validation digest")
            ctx.log("Revalidating the retained encode before muxing; no video will be re-encoded.")
            accept_legacy = validate(ctx, previous_report=original_report if identity is not None else None)
            accept_legacy(None, ctx.job)  # Detached snapshot used to build this mux.
    # Legacy prepared jobs may predate the source-wide movie-language snapshot.
    if "original_languages" not in ctx.job.analysis:
        from backend.app.track_choices import original_languages

        with session() as db:
            ctx.job.analysis = {**ctx.job.analysis, "original_languages": original_languages(db, ctx.job)}
    unresolved = [
        t
        for t in ctx.job.analysis["prepared_tracks"]
        if t["kind"] == "subtitles" and not subtitle_is_resolved(t)
    ]
    steps = progress_plan(ctx, detection=20 if unresolved else 0, merge=95, checks=5)
    detections = (
        progress_plan(steps["detection"], **{str(t["track_id"]): 1 for t in unresolved}) if unresolved else {}
    )
    # Older prepared jobs also need content detection before any inherited flags
    # reach a new output. Persist it with the successful mux result.
    prepared = []
    for track in ctx.job.analysis["prepared_tracks"]:
        if track["kind"] == "subtitles" and not subtitle_is_resolved(track):
            step = detections[str(track["track_id"])]
            track = classify_subtitle(step, track, contained(ctx.workspace, track["path"], exists=True))
            step.done("Subtitle analysis ready")
        prepared.append({**track, "original": is_original(track, movie_languages(ctx.job.analysis))})
    ctx.job.analysis = {**ctx.job.analysis, "prepared_tracks": prepared}
    with begin_mux(ctx) as (output, temporary), ExitStack() as pins:
        source, source_stamp = pins.enter_context(pinned_input(ctx.source()))
        video = source
        if not smoke:
            approved = ctx.job.validation["encoded_identity"]
            if source_stamp != ctx.job.validation.get("source_stamp"):
                raise ValueError("The source differs from the accepted validation")
            working = contained(ctx.workspace, ctx.job.analysis["encoded_path"], exists=True)
            video, stamp = pins.enter_context(pinned_input(working))
            if stamp != approved["file_stamp"] or file_sha256(video, ctx.check) != approved["sha256"]:
                raise ValueError("The working video differs from the validated encode")
        inspected = build_and_inspect_mux(ctx, steps, source, video, temporary, output.name, smoke)
        seal_mux(ctx, output, inspected)

    def save(db, job):
        from worker.output_backups import retire_outputs

        if (
            job.validation != original_report
            or job.release_name != ctx.job.release_name
            or job.analysis.get("remux_revision") != ctx.job.analysis.get("remux_revision")
            or is_smoke_test(job) != smoke
        ):
            raise ValueError("The mux inputs changed before publication")
        if smoke and file_stamp(ctx.source().stat()) != source_stamp:
            raise ValueError("The smoke source changed before publication")
        if accept_legacy:
            accept_legacy(db, job)
        if not smoke and not current_validation(ctx, job, job.validation):
            raise ValueError("The source or working encode changed before mux publication")
        final_path = publish_mux(ctx, db, job, output, inspected, smoke)
        save_prepared_tracks(db, job, prepared)
        job.analysis = {
            **job.analysis,
            "final_path": final_path,
            "mux_original_languages": movie_languages(ctx.job.analysis),
        }
        retire_outputs(db, job, kinds={"FINAL_MKV", "SMOKE_TEST_MKV"}, keep_paths={("completed", final_path)})

    return save


def build_and_inspect_mux(ctx, steps, source, video, temporary, final_name, smoke):
    command = mux_command(ctx, temporary, video=video, source=source)
    plan = ctx.output("mux", "plan.json")
    write_json(
        plan,
        {
            "video": ctx.job.source_path if smoke else ctx.job.analysis["encoded_path"],
            "smoke_test": smoke,
            "original_languages": movie_languages(ctx.job.analysis),
            "video_original": True,
            "tracks": ctx.job.analysis["prepared_tracks"],
            "chapters_and_global_tags_from": ctx.job.source_path,
            "final_name": final_name,
            "argv": command,
        },
    )
    ctx.artifact(plan, "MUX_PLAN")
    steps["merge"].progress(None, phase="Merging final MKV", tool="mkvmerge")
    steps["merge"].run(
        command, allowed=(0, 1), progress_parser=MKVToolNixProgress("mkvmerge", "Merging final MKV")
    )
    steps["merge"].done("Final MKV merged")
    steps["checks"].progress(None, phase="Checking merged file")
    with pinned_input(temporary) as (candidate, inspected):
        inspect_mux(ctx, video, candidate, smoke)
    return inspected


def inspect_mux(ctx, video, candidate, smoke):
    inspection = json.loads(
        ctx.run([ctx.settings.mkvmerge_bin, "-J", candidate], output=ctx.output("mux", "inspection.json"))
    )
    if len(inspection["tracks"]) != 1 + len(ctx.job.analysis["prepared_tracks"]):
        raise ValueError("Final mux track count does not match mux plan")
    if inspection["container"]["properties"].get("title") != f"{ctx.job.title} ({ctx.job.year})":
        raise ValueError("Final mux title does not match the movie title and year")
    if not inspection["tracks"][0]["properties"].get("flag_original"):
        raise ValueError("Final mux video is missing the original-language flag")
    for actual, expected in zip(inspection["tracks"][1:], ctx.job.analysis["prepared_tracks"], strict=True):
        p = actual["properties"]
        if p.get("track_name") != track_name(expected):
            raise ValueError("Final mux track name does not match the naming policy")
        actual_language = p.get("language_ietf") or p.get("language") or "und"
        if language_tag(actual_language, allow_unknown=True) != language_tag(
            expected["language"], allow_unknown=True
        ):
            raise ValueError("Final mux track language does not match the confirmed language code")
        for flag, key in (
            ("default_track", "default"),
            ("forced_track", "forced"),
            ("flag_hearing_impaired", "hearing_impaired"),
            ("flag_commentary", "commentary"),
            ("flag_visual_impaired", "visual_impaired"),
            ("flag_original", "original"),
        ):
            if bool(p.get(flag, False)) != bool(expected.get(key, False)):
                raise ValueError(f"Final mux did not preserve {key}")
    if not smoke:
        bitstreams = verify_mux_picture(
            ctx, video, candidate, ctx.job.analysis["encoded_video"], ctx.job.validation["metrics"]
        )
    if ctx.job.analysis.get("workflow") == "uhd" and not smoke:
        from worker.adapters.hdr import verify_mux

        verify_mux(
            ctx,
            video,
            candidate,
            ctx.job.analysis["encoded_video"],
            video_metadata(probe(ctx, candidate, "final-probe.json")),
            verified_bitstreams=bitstreams,
        )
    ctx.check()


def generate_candidates(ctx):
    from worker.pipeline.screenshots import generate

    return generate(ctx)


def select_screenshots(ctx):
    from worker.pipeline.screenshots import select_frames

    return select_frames(ctx)


def render_screenshots(ctx):
    from worker.pipeline.screenshots import render

    return render(ctx)


def generate_release(ctx):
    from worker.pipeline.release import generate

    return generate(ctx)


def sync_screenshots(ctx):
    from worker.pipeline.screenshots import sync_shared_pool

    return sync_shared_pool(ctx)


def capture_screenshot(ctx):
    from worker.pipeline.screenshots import capture_frame

    return capture_frame(ctx)


def index_screenshot_frames(ctx):
    from worker.adapters.frame_preview import prepare_frame_index

    return prepare_frame_index(ctx)


HANDLERS = {
    "name_release": name_release,
    "index_screenshot_frames": index_screenshot_frames,
    "measure_quality": measure_quality,
    "capture_screenshot": capture_screenshot,
    "sync_screenshots": sync_screenshots,
    "discover_subtitles": discover_subtitles,
    "review_uploaded_subtitle": review_uploaded_subtitle,
    "review_uploaded_audio": review_uploaded_audio,
    "archive_artifacts": archive_artifacts,
    "analyze": analyze_source,
    "review_tracks": review_source_tracks,
    "prepare_tracks": prepare_tracks,
    "crf_analysis": crf_analysis,
    "encode": encode,
    "validate": validate,
    "mux": mux,
    "generate_candidates": generate_candidates,
    "select_screenshots": select_screenshots,
    "render_screenshots": render_screenshots,
    "generate_release": generate_release,
}
