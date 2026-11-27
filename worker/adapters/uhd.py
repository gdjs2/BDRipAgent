"""Build explicit UHD encodes with native HDR dynamic metadata preservation."""

from shared.encoding import EncodeTarget
from shared.hdr import validate_extra_options, validate_hdr_policy
from shared.uhd import UHDEncodingOptions
from worker.adapters.handbrake import Crop, encode_command
from worker.adapters.media import validate_sdr_progressive


def encode_uhd_command(
    binary,
    source,
    output,
    video,
    crop: Crop,
    options: UHDEncodingOptions,
    target: EncodeTarget,
    *,
    dolby_vision_policy="preserve",
):
    if missing := options.missing():
        raise ValueError("Configure the 4K encoding options first: " + ", ".join(missing))
    width, height = video["width"], video["height"]
    if not (3840 <= width <= 4096 and 0 < height <= 2160):
        raise ValueError("The 4K foundation accepts native UHD/4K dimensions; it does not upscale video")
    hdr = validate_hdr_policy(video, dolby_vision_policy)
    if hdr["hdr"]:
        from shared.hdr import validate_uhd_source

        validate_uhd_source(video)
        if (options.codec, options.encoder, options.bit_depth) != ("x265", "x265_10bit", 10):
            raise ValueError("HDR passthrough requires the x265 10-bit encoder")
    else:
        validate_sdr_progressive(video)
    if not hdr["hdr"] and video.get("color_space") in ("bt2020nc", "bt2020c", "ictcp"):
        raise ValueError("The 4K foundation currently supports SDR BT.709/601 only")
    if video.get("sample_aspect_ratio", "1:1") not in ("1:1", "N/A"):
        raise ValueError("The 4K foundation requires square pixels")
    if options.bit_depth < video["bit_depth"]:
        raise ValueError("The configured 4K profile would reduce source bit depth")
    if options.crf_min is not None and options.crf_max is not None and options.crf_min > options.crf_max:
        raise ValueError("The 4K CRF minimum cannot exceed its maximum")
    if target.rate_control == "crf" and (
        (options.crf_min is not None and target.crf < options.crf_min)
        or (options.crf_max is not None and target.crf > options.crf_max)
    ):
        raise ValueError("CRF is outside the configured 4K limits")
    validate_extra_options(options.extra_options)
    command = encode_command(
        binary,
        source,
        output,
        video,
        crop,
        options.model_dump(),
        target.crf,
        rate_control=target.rate_control,
        bitrate_kbps=target.bitrate_kbps,
    )
    return inject_dynamic_metadata(command) if hdr["hdr"] else command


def inject_dynamic_metadata(command):
    """HandBrake injects frame-associated metadata through its native x265 path."""
    return [*command, "--hdr-dynamic-metadata", "all"]
