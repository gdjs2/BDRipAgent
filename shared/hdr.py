"""HDR format contracts and a consistent SDR review transform."""

import subprocess
from fractions import Fraction

from PIL import Image


def hdr_info(video):
    sides = video.get("side_data_list", [])
    dovi = next((s for s in sides if s.get("side_data_type") == "DOVI configuration record"), None)
    dovi_detected = any(
        "dovi" in str(s.get("side_data_type", "")).lower()
        or "dolby vision" in str(s.get("side_data_type", "")).lower()
        for s in sides
    )
    transfer = video.get("color_transfer")
    plus = any(
        "2094-40" in str(s.get("side_data_type", "")) or "HDR10+" in str(s.get("side_data_type", ""))
        for s in sides
    )
    hdr = (
        transfer in ("smpte2084", "arib-std-b67")
        or dovi_detected
        or plus
        or any(
            s.get("side_data_type") in ("Mastering display metadata", "Content light level metadata")
            for s in sides
        )
    )
    return {
        "hdr": hdr,
        "transfer": transfer,
        "dolby_vision": dovi,
        "dolby_vision_detected": dovi_detected,
        "hdr10plus": plus,
        "label": "Dolby Vision"
        if dovi
        else "HDR10+"
        if plus
        else "HLG"
        if transfer == "arib-std-b67"
        else "HDR10"
        if hdr
        else "SDR",
    }


def validate_uhd_source(video):
    if not (3840 <= video["width"] <= 4096 and 0 < video["height"] <= 2160):
        raise ValueError("The UHD workflow requires a native 4K source; it does not upscale video")
    if video.get("field_order") not in (None, "unknown", "progressive"):
        raise ValueError("UHD encoding requires a progressive source")
    if video.get("sample_aspect_ratio", "1:1") not in ("1:1", "N/A"):
        raise ValueError("UHD encoding requires square pixels")
    if video["bit_depth"] > 10:
        raise ValueError("The UHD HEVC Main10 workflow cannot reduce a 12-bit source")
    if video.get("pix_fmt") not in (None, "yuv420p", "yuvj420p", "yuv420p10le"):
        raise ValueError("The UHD HEVC Main10 workflow requires 4:2:0 source chroma")
    info = hdr_info(video)
    dovi = info["dolby_vision"]
    if info["dolby_vision_detected"] and dovi is None:
        raise ValueError("Dolby Vision metadata has no configuration record; its profile cannot be verified")
    if dovi and (dovi.get("dv_profile"), dovi.get("dv_bl_signal_compatibility_id")) not in (
        (7, 6),
        (8, 1),
        (8, 4),
    ):
        raise ValueError(
            "Supported DoVi inputs are Profile 7.6, 8.1 and 8.4. Profile 5 needs a separate color-processing workflow."
        )
    if dovi and info["transfer"] != (
        "arib-std-b67" if dovi.get("dv_bl_signal_compatibility_id") == 4 else "smpte2084"
    ):
        raise ValueError("Dolby Vision base-layer transfer characteristics do not match its profile")
    if info["hdr"]:
        if (
            video["bit_depth"] < 10
            or video.get("color_primaries") != "bt2020"
            or video.get("color_space") != "bt2020nc"
        ):
            raise ValueError("HDR input requires 10-bit BT.2020 non-constant-luminance video")
        if info["transfer"] not in ("smpte2084", "arib-std-b67"):
            raise ValueError("HDR transfer characteristics must identify PQ or HLG")
    return info


def describe_hdr(video):
    info = hdr_info(video)
    if not info["hdr"]:
        return None
    dovi = info["dolby_vision"]
    if dovi:
        base = "HLG" if info["transfer"] == "arib-std-b67" else "HDR10"
        return (
            f"Dolby Vision Profile {dovi['dv_profile']}.{dovi['dv_bl_signal_compatibility_id']} / {base}"
            + (" / HDR10+" if info["hdr10plus"] else "")
        )
    return info["label"]


def validate_hdr_policy(video, policy):
    info = hdr_info(video)
    dovi = info["dolby_vision"]
    if policy not in ("preserve", "profile_81_base_layer"):
        raise ValueError("Unknown Dolby Vision output policy")
    if policy == "profile_81_base_layer" and (not dovi or dovi.get("dv_profile") != 7):
        raise ValueError("Base-layer conversion applies only to Dolby Vision Profile 7 sources")
    if dovi and dovi.get("dv_profile") == 7 and policy != "profile_81_base_layer":
        raise ValueError(
            "Profile 7 requires explicit approval for Profile 8.1 base-layer encoding; the enhancement layer is not retained"
        )
    return info


def validate_extra_options(value):
    protected = {
        "colorprim",
        "transfer",
        "colormatrix",
        "range",
        "master-display",
        "max-cll",
        "dolby-vision-profile",
        "dolby-vision-rpu",
        "dhdr10-info",
        "hdr10",
        "hdr10-opt",
        "repeat-headers",
    }
    keys = {part.split("=", 1)[0].strip().lower().removeprefix("no-") for part in (value or "").split(":")}
    if keys & protected:
        raise ValueError(
            "UHD color/HDR metadata options are managed by the pipeline, not extra encoder parameters"
        )


def static_metadata(video):
    result = {}
    for side in video.get("side_data_list", []):
        kind = side.get("side_data_type")
        if kind not in ("Mastering display metadata", "Content light level metadata"):
            continue
        result[kind] = {}
        for key, value in side.items():
            if key == "side_data_type":
                continue
            try:
                result[kind][key] = str(Fraction(str(value)))
            except (ValueError, ZeroDivisionError):
                result[kind][key] = value
    return result


def hdr_errors(source, encoded, policy="preserve"):
    errors = []
    if static_metadata(source) != static_metadata(encoded):
        errors.append("Mastering display or content-light metadata changed")
    before, after = hdr_info(source), hdr_info(encoded)
    dovi, result = before["dolby_vision"], after["dolby_vision"]
    if bool(dovi) != bool(result):
        errors.append("Dolby Vision configuration was lost or unexpectedly added")
    elif dovi:
        expected = (
            (8, 1)
            if dovi.get("dv_profile") == 7 and policy == "profile_81_base_layer"
            else (dovi.get("dv_profile"), dovi.get("dv_bl_signal_compatibility_id"))
        )
        if (result.get("dv_profile"), result.get("dv_bl_signal_compatibility_id")) != expected:
            errors.append("Dolby Vision output profile does not match the explicit policy")
        if (
            not result.get("rpu_present_flag")
            or not result.get("bl_present_flag")
            or result.get("el_present_flag")
        ):
            errors.append("Dolby Vision output must contain RPU metadata and a single encoded base layer")
    if before["hdr10plus"] and not after["hdr10plus"]:
        errors.append("HDR10+ metadata is missing from the output")
    return errors


def review_filter(video):
    """Same fixed 1000-nit-to-SDR transform for source and encoded review images."""
    if not hdr_info(video)["hdr"]:
        return ""
    return (
        "zscale=transfer=linear:npl=100,format=gbrpf32le,"
        "zscale=primaries=bt709,tonemap=tonemap=hable:desat=0:peak=10,"
        "zscale=transfer=bt709:matrix=bt709:range=full,format=rgb24,sidedata=mode=delete"
    )


def review_image(frame, video):
    from shared.config import get_settings

    transform = review_filter(video)
    if not transform:
        return frame.to_image()
    command = [
        get_settings().ffmpeg_bin,
        "-v",
        "error",
        "-nostdin",
        "-threads",
        "2",
        "-f",
        "rawvideo",
        "-pixel_format",
        "yuv420p10le",
        "-video_size",
        f"{frame.width}x{frame.height}",
        "-color_primaries",
        "bt2020",
        "-color_trc",
        video["color_transfer"],
        "-colorspace",
        "bt2020nc",
        "-color_range",
        "pc" if video.get("color_range") == "pc" else "tv",
        "-i",
        "pipe:0",
        "-filter_threads",
        "1",
        "-vf",
        transform,
        "-frames:v",
        "1",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "pipe:1",
    ]
    planar = frame.reformat(format="yuv420p10le")
    # PyAV does not expose 10-bit planar frames through to_ndarray; omit each
    # plane's alignment padding when serializing FFmpeg's rawvideo input.
    pixels = b"".join(
        memoryview(plane)[row * plane.line_size : row * plane.line_size + plane.width * 2]
        for plane in planar.planes
        for row in range(plane.height)
    )
    try:
        result = subprocess.run(command, input=pixels, capture_output=True, timeout=20, check=True)
    except (subprocess.SubprocessError, OSError):
        raise ValueError(
            "Could not prepare the HDR-to-SDR review image; verify FFmpeg zscale/tonemap support"
        ) from None
    if len(result.stdout) != frame.width * frame.height * 3:
        raise ValueError("HDR review conversion returned an incomplete image")
    return Image.frombytes("RGB", (frame.width, frame.height), result.stdout)
