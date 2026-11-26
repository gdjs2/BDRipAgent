"""Full-frame VMAF and XPSNR, sharing one source/encode decode pass."""

import json
import math
import re
from fractions import Fraction

from shared.paths import contained, write_json
from worker.adapters.handbrake import Crop


def comparison_options(source, encoded, crop):
    width, height = crop.dimensions(source["width"], source["height"])
    if (width, height) != (encoded["width"], encoded["height"]):
        raise ValueError("Quality comparison requires identical cropped source and encode dimensions")
    depth = max(source["bit_depth"], encoded["bit_depth"])
    if depth not in (8, 10, 12):
        raise ValueError("VMAF comparison supports 8, 10, or 12-bit video")
    # HandBrake profiles output 4:2:0; reject unsupported chroma rather than silently resampling it.
    if any(
        v.get("pix_fmt") not in ("yuv420p", "yuvj420p", "yuv420p10le", "yuv420p12le")
        for v in (source, encoded)
    ):
        raise ValueError("Quality comparison currently requires YUV 4:2:0 source and encoded video")
    fps = Fraction(source["fps"])
    if fps <= 0:
        raise ValueError("Invalid source frame rate")
    return {
        "width": width,
        "height": height,
        "pixel_format": "yuv420p" if depth == 8 else f"yuv420p{depth}le",
        "model": "vmaf_4k_v0.6.1" if source["width"] >= 3840 else "vmaf_v0.6.1",
        "fps": str(fps),
        "hdr": source.get("color_transfer") in ("smpte2084", "arib-std-b67"),
    }


def quality_command(binary, source, encoded, crop, options, directory, threads):
    # Paths here are generated ASCII-relative paths, never movie names or user input.
    vmaf = directory / "vmaf.json"
    xpsnr = directory / "xpsnr.log"
    fps = Fraction(options["fps"])
    # Validation has already proved one-to-one frame correspondence. Pair by frame
    # ordinal to avoid Matroska's millisecond rounding selecting a neighbouring frame.
    normalize = f"format={options['pixel_format']},settb=expr={fps.denominator}/{fps.numerator},setpts=N"
    graph = (
        f"[0:v:0]crop={options['width']}:{options['height']}:{crop.left}:{crop.top}:exact=1,"
        f"{normalize},split=2[refv][refx];"
        f"[1:v:0]{normalize},split=2[distv][distx];"
        f"[distv][refv]libvmaf=model=version={options['model']}:n_threads={threads}:"
        f"n_subsample=1:log_fmt=json:log_path={vmaf}:shortest=1:repeatlast=0[v];"
        f"[refx][distx]xpsnr=stats_file={xpsnr}:shortest=1:repeatlast=0[x]"
    )
    return [
        binary,
        "-hide_banner",
        "-nostdin",
        "-nostats",
        "-y",
        "-threads",
        str(threads),
        "-noautorotate",
        "-i",
        source,
        "-threads",
        str(threads),
        "-noautorotate",
        "-i",
        encoded,
        "-filter_complex_threads",
        str(threads),
        "-filter_complex",
        graph,
        "-map",
        "[v]",
        "-map",
        "[x]",
        "-fps_mode",
        "passthrough",
        "-progress",
        "pipe:1",
        "-stats_period",
        "2",
        "-f",
        "null",
        "-",
    ]


def progress_parser(total):
    buffer = ""
    frames = 0

    def parse(chunk):
        nonlocal buffer, frames
        buffer += chunk
        lines = buffer.split("\n")
        buffer = lines.pop()
        changed = False
        for line in lines:
            if re.fullmatch(r"frame=\d+", line.strip()):
                frames = int(line.split("=", 1)[1])
                changed = True
        if not changed:
            return None
        return {
            "percentage": min(99, frames / total * 100),
            "phase": "Measuring VMAF and XPSNR",
            "measured_frames": frames,
            "total_frames": total,
            "indeterminate": frames >= total,
        }

    return parse


def read_scores(vmaf_path, xpsnr_path, expected_frames):
    data = json.loads(vmaf_path.read_text())
    frames = data.get("frames", [])
    if len(frames) != expected_frames or [f.get("frameNum") for f in frames] != list(range(expected_frames)):
        raise ValueError("VMAF did not measure every validated frame; results were not accepted")
    values = [float(f["metrics"]["vmaf"]) for f in frames]
    if not all(math.isfinite(v) for v in values):
        raise ValueError("VMAF returned invalid scores")
    count = 0
    summary = ""
    with xpsnr_path.open() as stream:
        for line in stream:
            if line.startswith("XPSNR average,"):
                summary = line
            match = re.match(r"n:\s*(\d+)\s", line)
            if match:
                count += 1
                if int(match[1]) != count:
                    raise ValueError("XPSNR frame sequence is incomplete")
    if count != expected_frames:
        raise ValueError("XPSNR did not measure every validated frame; results were not accepted")
    aggregate = re.match(r"XPSNR average, (\d+) frames", summary)
    if not aggregate or int(aggregate[1]) != expected_frames:
        raise ValueError("FFmpeg did not report aggregate XPSNR scores")
    channels = {k.lower(): float(v) for k, v in re.findall(r"([yuvYUV]):\s*(-?[\d.]+|inf)", summary, re.I)}
    if set(channels) != {"y", "u", "v"} or any(math.isnan(v) for v in channels.values()):
        raise ValueError("FFmpeg returned invalid XPSNR channel scores")
    # FFmpeg recommends the minimum of its temporally pooled channel scores.
    minimum = min(channels.values())
    ordered = sorted(values)
    position = (len(ordered) - 1) * 0.05
    lower = int(position)
    p5 = ordered[lower] + (ordered[min(lower + 1, len(ordered) - 1)] - ordered[lower]) * (position - lower)
    return {
        "frames": count,
        "vmaf": {"mean": sum(values) / len(values), "minimum": min(values), "p5": p5},
        "xpsnr": {
            "minimum": "inf" if math.isinf(minimum) else minimum,
            "channels": {k: "inf" if math.isinf(v) else v for k, v in channels.items()},
        },
    }


def measure(ctx):
    from backend.app.video_quality import eligible

    if not eligible(ctx.job):
        raise ValueError("Quality measurement requires a validated encode")
    encoded_path = ctx.job.analysis["encoded_path"]
    encoded = contained(ctx.workspace, encoded_path, exists=True)
    source = ctx.source()
    crop = Crop(**ctx.job.analysis["crop"])
    options = comparison_options(ctx.job.analysis["video"], ctx.job.analysis["encoded_video"], crop)
    frames = ctx.job.validation["metrics"]["source_frames"]
    if frames != ctx.job.validation["metrics"]["encoded_frames"]:
        raise ValueError("Cannot score video with different frame counts")
    root = ctx.output("quality", "summary.json").parent
    ctx.progress(0, phase="Preparing VMAF and XPSNR", total_frames=frames)
    version = ctx.run([ctx.settings.quality_ffmpeg_bin, "-version"]).splitlines()[0]
    ctx.run(
        quality_command(
            ctx.settings.quality_ffmpeg_bin,
            source,
            encoded,
            crop,
            options,
            root.relative_to(ctx.workspace),
            ctx.settings.quality_threads,
        ),
        progress_parser=progress_parser(frames),
    )
    ctx.progress(None, phase="Verifying full-frame quality results")
    result = {
        **read_scores(root / "vmaf.json", root / "xpsnr.log", frames),
        **options,
        "encoded_path": encoded_path,
        "scope": "full_video",
        "crop": crop.model_dump(),
        "ffmpeg": version,
        "warning": "VMAF's standard model is trained for SDR. This HDR score is informational; no tone mapping was applied."
        if options["hdr"]
        else None,
    }
    for filename, kind in (("vmaf.json", "QUALITY_VMAF"), ("xpsnr.log", "QUALITY_XPSNR")):
        ctx.artifact(root / filename, kind)
    write_json(root / "summary.json", result)
    ctx.artifact(root / "summary.json", "VIDEO_QUALITY")

    def save(db, job):
        if job.analysis.get("encoded_path") != encoded_path:
            raise ValueError("Encode changed during quality measurement; discarded stale scores")
        job.analysis = {**job.analysis, "video_quality": result}

    return save
