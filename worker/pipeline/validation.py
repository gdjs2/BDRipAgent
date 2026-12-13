import hashlib
import os
from contextlib import contextmanager
from fractions import Fraction
from pathlib import Path

import av

from shared.paths import contained
from worker.adapters.handbrake import Crop


def file_stamp(info):
    return [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns]


@contextmanager
def pinned_input(path):
    """Native readers open the same inode, even if the public pathname is replaced."""
    with path.open("rb") as stream:
        stamp = file_stamp(os.fstat(stream.fileno()))
        yield Path(f"/proc/{os.getpid()}/fd/{stream.fileno()}"), stamp
        if file_stamp(path.stat()) != stamp or file_stamp(os.fstat(stream.fileno())) != stamp:
            raise ValueError("Validation input changed during inspection; retry with the intended file")


def file_sha256(path, check):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(4 * 1024 * 1024):
            check()
            digest.update(chunk)
    return digest.hexdigest()


def current_encode(job, workspace, identity):
    """Cheap fence for a digest already computed on a pinned, unchanged validation input."""
    if (
        not isinstance(identity, dict)
        or not isinstance(identity.get("sha256"), str)
        or "revision" not in identity
    ):
        return False
    relative = job.analysis.get("encoded_path")
    if (
        len(identity["sha256"]) != 64
        or not relative
        or identity.get("path") != relative
        or identity.get("revision") != job.analysis.get("encode_revision", {}).get("id")
    ):
        return False
    try:
        return file_stamp(contained(workspace, relative, exists=True).stat()) == identity.get("file_stamp")
    except (OSError, ValueError):
        return False


def current_validation(ctx, job, report):
    if not current_encode(job, ctx.workspace, report["encoded_identity"]):
        return False
    try:
        return file_stamp(ctx.source().stat()) == report.get("source_stamp")
    except (OSError, ValueError, RuntimeError):
        return False


class ValidationFailure(ValueError):
    def __init__(self, report):
        super().__init__("Encode validation failed: " + "; ".join(report["errors"]))
        self.report = report


def timeline(path, check=lambda: None, *, on_progress=None, frame_types=None, keyframes=None, hdr_stats=None):
    points = []
    with av.open(str(path)) as container:
        stream = container.streams.video[0]
        stream.thread_type = "AUTO"
        stream.codec_context.thread_count = min(8, os.cpu_count() or 1)
        for index, frame in enumerate(container.decode(video=0)):
            if index % 240 == 0:
                check()
            if frame.pts is None:
                raise ValueError("Decoded frame has no presentation timestamp")
            pts = float(frame.pts * frame.time_base)
            if points and pts <= points[-1]:
                raise ValueError("Video presentation timestamps are not strictly increasing")
            points.append(pts)
            if hdr_stats is not None:
                hdr_stats.record(frame, index)
            if frame_types is not None:
                frame_types.append(int(frame.pict_type))
            if keyframes is not None and frame.key_frame:
                keyframes.append(index)
            if on_progress and index % 240 == 0:
                on_progress(len(points), pts - points[0])
    if len(points) < 2:
        raise ValueError("Video contains fewer than two frames")
    if on_progress:
        on_progress(len(points), points[-1] - points[0])
    return points


class EncodeValidator:
    def validate(self, source, encoded, crop: Crop, profile, source_pts, encoded_pts, file_size):
        errors, warnings = [], []
        width, height = crop.dimensions(source["width"], source["height"])
        if (encoded["width"], encoded["height"]) != (width, height):
            errors.append("Encoded resolution does not match the authoritative HandBrake crop")
        if encoded["sample_aspect_ratio"] not in ["1:1", "N/A"]:
            errors.append("Encoded pixel/display aspect ratio changed")
        fps = float(Fraction(source["fps"]))
        if fps <= 0 or abs(float(Fraction(encoded["fps"])) - fps) > 0.01:
            errors.append("Frame rate changed")
        if encoded["bit_depth"] != profile["bit_depth"]:
            errors.append("Encoded bit depth does not match the selected profile")
        if encoded["bit_depth"] < source["bit_depth"]:
            errors.append("Encoding reduced source bit depth")
        expected_codec = {"x264": "h264", "x265": "hevc"}[profile["codec"]]
        if encoded["codec"] != expected_codec:
            errors.append("Encoded codec does not match the selected profile")
        for key in ["color_primaries", "color_transfer", "color_space", "color_range"]:
            if source.get(key) in [None, "unknown", "unspecified"]:
                warnings.append(f"Source {key} is unspecified")
            elif source[key] != encoded.get(key):
                errors.append(f"Color metadata changed: {key}")
        hdr_types = {
            "Mastering display metadata",
            "Content light level metadata",
            "DOVI configuration record",
        }
        source_hdr = [s for s in source["side_data_list"] if s.get("side_data_type") in hdr_types]
        encoded_hdr = [s for s in encoded["side_data_list"] if s.get("side_data_type") in hdr_types]
        if profile.get("workflow") == "uhd":
            from shared.hdr import hdr_errors

            errors.extend(hdr_errors(source, encoded, profile.get("dolby_vision_policy", "preserve")))
        elif source_hdr != encoded_hdr:
            errors.append("HDR metadata changed")
        if len(source_pts) != len(encoded_pts):
            errors.append("Decoded frame count changed")
        source_duration = source_pts[-1] - source_pts[0] + (source_pts[-1] - source_pts[-2])
        encoded_duration = encoded_pts[-1] - encoded_pts[0] + (encoded_pts[-1] - encoded_pts[-2])
        if abs(source_duration - encoded_duration) > max(0.005, 1 / fps):
            errors.append("Decoded video duration changed")
        drift = max(abs((s - source_pts[0]) - (e - encoded_pts[0])) for s, e in zip(source_pts, encoded_pts))
        if drift > max(0.003, 0.25 / fps):
            errors.append("Frame timestamp continuity/correspondence changed")
        return {
            "valid": not errors,
            "warnings": warnings,
            "errors": errors,
            "metrics": {
                "source_frames": len(source_pts),
                "encoded_frames": len(encoded_pts),
                "source_duration": source_duration,
                "encoded_duration": encoded_duration,
                "source_first_pts": source_pts[0],
                "encoded_first_pts": encoded_pts[0],
                "max_timestamp_drift_seconds": drift,
                "file_size": file_size,
                "bitrate_kbps": file_size * 8 / encoded_duration / 1000,
                "width": encoded["width"],
                "height": encoded["height"],
                "bit_depth": encoded["bit_depth"],
            },
        }


def verify_mux_picture(ctx, encoded, final, metadata, metrics):
    """Compare each coded access unit's order and its presentation time, not just the last PTS."""
    from worker.adapters.hdr import coded_identity

    before, after = {}, {}
    codec = metadata["codec"]
    expected = coded_identity(encoded, ctx.check, codec=codec, timing=before)
    actual = coded_identity(final, ctx.check, codec=codec, timing=after)
    if expected != actual:
        raise ValueError("Final mux changed the validated encoded video bitstream")
    original, merged = before["pts"], after["pts"]
    if not original or len(original) != len(merged) or len(original) != metrics["encoded_frames"]:
        raise ValueError("Final mux video frame count differs from the validated encode")
    # --sync accepts integer milliseconds; Matroska rounds each PTS to a container tick.
    shift = round((metrics["source_first_pts"] - metrics["encoded_first_pts"]) * 1000) / 1000
    tolerance = min(after["tick"] / 2, 0.001) + 1e-8
    if abs(min(original) - metrics["encoded_first_pts"]) > 1e-8 or any(
        abs(e + shift - f) > tolerance for e, f in zip(original, merged, strict=True)
    ):
        raise ValueError("Final mux video timestamps do not match the validated presentation timeline")
    # Inclusive presentation spans can differ by one tick when their two ends
    # are rounded separately. Do not discard a known duration in the final file.
    duration_tolerance = min(max(before["tick"], after["tick"]), 0.001) + 1e-8
    if any(
        a and (not b or abs(a - b) > duration_tolerance)
        for a, b in zip(before["durations"], after["durations"], strict=True)
    ):
        raise ValueError("Final mux changed the validated video frame durations")
    return expected, actual
