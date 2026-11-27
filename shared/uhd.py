"""4K workflow contracts; encoder choices remain explicitly unconfigured."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class UHDEncodingOptions(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    codec: Literal["x264", "x265"] | None = None
    encoder: str | None = Field(default=None, min_length=1)
    preset: str | None = Field(default=None, min_length=1)
    bit_depth: Literal[8, 10, 12] | None = None
    tune: str | None = None
    extra_options: str | None = None
    video_profile: str | None = None
    level: str | None = None
    crf_min: float | None = Field(default=None, ge=0, le=51)
    crf_max: float | None = Field(default=None, ge=0, le=51)
    dolby_vision_output_profile: int | None = Field(default=None, ge=1)

    def missing(self):
        return [
            key
            for key in ("codec", "encoder", "preset", "bit_depth")
            if getattr(self, key) is None
            or (isinstance(getattr(self, key), str) and not getattr(self, key).strip())
        ]


def metadata_requirements(video):
    """Describe supplied probe evidence, not a complete bitstream metadata scan."""
    sides = [str(item.get("side_data_type", "")).casefold() for item in video.get("side_data_list", [])]
    dovi = any("dovi" in kind or "dolby vision" in kind for kind in sides)
    hdr10plus = any("hdr10+" in kind or "smpte2094-40" in kind or "smpte 2094-40" in kind for kind in sides)
    static = any("mastering display" in kind or "content light" in kind for kind in sides)
    return {
        "hdr": video.get("color_transfer") in ("smpte2084", "arib-std-b67") or dovi or hdr10plus or static,
        "static_metadata_detected": static,
        "dolby_vision_detected": dovi,
        "hdr10plus_detected": hdr10plus,
        "dynamic_injection_required": dovi or hdr10plus,
        "bitstream_scan_complete": False,
    }


def preparation(options=None, video=None):
    options = options or UHDEncodingOptions()
    return {
        "resolution_class": "2160p",
        "status": "choose_settings_per_job",
        "production_enabled": True,
        "supported_hdr": [
            "HDR10",
            "HDR10+",
            "HLG",
            "Dolby Vision 8.1",
            "Dolby Vision 8.4",
            "Dolby Vision 7.6 with explicit base-layer conversion",
        ],
        "options": options.model_dump(),
        "missing_options": options.missing(),
        "source_metadata": metadata_requirements(video) if video is not None else None,
        "stages": [
            {"key": "inspect_source_metadata", "implemented": True},
            {"key": "prepare_hdr_metadata", "implemented": True},
            {"key": "encode_sdr_video", "implemented": True},
            {"key": "validate_frame_correspondence", "implemented": True},
            {
                "key": "inject_dynamic_metadata",
                "implemented": True,
                "execution": "during native HandBrake encoding",
            },
            {"key": "validate_hdr_bitstream", "implemented": True},
            {"key": "remux_uhd_tracks", "implemented": True},
            {"key": "validate_uhd_release", "implemented": True},
        ],
    }
