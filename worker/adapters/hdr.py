"""Independent HDR metadata and bitstream checks around native HandBrake passthrough."""

import hashlib
import json

from shared.hdr import hdr_errors, hdr_info
from shared.paths import write_json


def inspect(ctx, path, video, name):
    output = ctx.output("hdr", name + ".json")
    raw = json.loads(
        ctx.run(
            [
                ctx.settings.ffprobe_bin,
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-read_intervals",
                "%+#1",
                "-show_frames",
                "-of",
                "json",
                path,
            ],
            output=output,
        )
    )
    sides = list(video.get("side_data_list", []))
    for frame in raw.get("frames", []):
        for item in frame.get("side_data_list", []):
            if item not in sides:
                sides.append(item)
    # Repeated stream/frame declarations describe the same static metadata.
    by_type = {side.get("side_data_type"): side for side in sides}
    result = {**video, "side_data_list": list(by_type.values())}
    ctx.artifact(output, "HDR_METADATA")
    return result


class FrameHDRStats:
    def __init__(self):
        self.frames = 0
        self.counts = {"dovi": 0, "hdr10plus": 0}
        self.positions = {key: hashlib.sha256() for key in self.counts}
        self.payload = hashlib.sha256()
        self.hdr10plus_payload = hashlib.sha256()
        self.payload_frames = 0

    def record(self, frame, index):
        self.frames += 1
        sides = {side.type.name: side for side in frame.side_data}
        for key, present in (
            ("dovi", "DOVI_RPU_BUFFER" in sides or "DOVI_METADATA" in sides),
            ("hdr10plus", "DYNAMIC_HDR_PLUS" in sides),
        ):
            if present:
                self.counts[key] += 1
                self.positions[key].update(index.to_bytes(8, "big"))
        if "DOVI_RPU_BUFFER" in sides:
            self.payload_frames += 1
            self.payload.update(bytes(sides["DOVI_RPU_BUFFER"]))
        if "DYNAMIC_HDR_PLUS" in sides:
            self.hdr10plus_payload.update(bytes(sides["DYNAMIC_HDR_PLUS"]))

    def result(self):
        return {
            "schema_version": 1,
            "decoded_frames": self.frames,
            **{key + "_frames": value for key, value in self.counts.items()},
            **{key + "_positions_sha256": value.hexdigest() for key, value in self.positions.items()},
            "dovi_payload_frames": self.payload_frames,
            "dovi_payload_sha256": self.payload.hexdigest(),
            "hdr10plus_payload_sha256": self.hdr10plus_payload.hexdigest(),
        }


def validate_frame_metadata(source, encoded, original, output, crop, policy):
    errors = hdr_errors(source, encoded, policy)
    before = hdr_info(source)
    for key, required in (
        ("dovi", bool(before["dolby_vision"])),
        ("hdr10plus", before["hdr10plus"] or original["hdr10plus_frames"] > 0),
    ):
        if not required:
            continue
        if not original[key + "_frames"]:
            errors.append(
                f"The source decoder exposed no {key} frame metadata; preservation cannot be verified"
            )
        if (
            original[key + "_frames"] != output[key + "_frames"]
            or original[key + "_positions_sha256"] != output[key + "_positions_sha256"]
        ):
            errors.append(f"Per-frame {key} metadata count or frame correspondence changed")
    if before["dolby_vision"] and not any(crop.model_dump().values()) and policy == "preserve":
        if (
            original["dovi_payload_frames"] != original["dovi_frames"]
            or output["dovi_payload_frames"] != output["dovi_frames"]
        ):
            errors.append("Raw Dolby Vision frame metadata could not be verified")
        elif original["dovi_payload_sha256"] != output["dovi_payload_sha256"]:
            errors.append("Uncropped Dolby Vision RPU metadata changed")
    if (
        original["hdr10plus_frames"]
        and original["hdr10plus_payload_sha256"] != output["hdr10plus_payload_sha256"]
    ):
        errors.append("HDR10+ frame metadata payload changed")
    return {
        "valid": not errors,
        "errors": errors,
        "source": original,
        "encoded": output,
        "policy": policy,
        "metadata_injection": "HandBrake native x265 frame-associated passthrough",
    }


def verify_mux(ctx, encoded, final, reference, final_video, *, verified_bitstreams=None):
    final_video = inspect(ctx, final, final_video, "final-container")
    errors = hdr_errors(reference, final_video)
    for key in (
        "width",
        "height",
        "bit_depth",
        "color_primaries",
        "color_transfer",
        "color_space",
        "color_range",
    ):
        if reference.get(key) not in (None, "unknown", "unspecified") and reference[key] != final_video.get(
            key
        ):
            errors.append(f"Final container changed {key}")
    if errors:
        raise ValueError("Final MKV HDR validation failed: " + "; ".join(errors))
    identities = verified_bitstreams or tuple(
        hevc_identity(path, getattr(ctx, "check", lambda: None)) for path in (encoded, final)
    )
    for label, identity in zip(("encoded", "final"), identities, strict=True):
        output = ctx.output("hdr", label + "-bitstream-hash.json")
        write_json(output, identity)
    if identities[0] != identities[1]:
        raise ValueError("Final MKV changed the validated encoded video bitstream")
    report = ctx.output("hdr", "mux-validation.json")
    write_json(report, {"valid": True, "video_bitstream": identities[0], "video": final_video})
    ctx.artifact(report, "HDR_MUX_VALIDATION")
    return final_video


def hevc_identity(path, check=lambda: None):
    return coded_identity(path, check, codec="hevc")


def coded_identity(path, check, *, codec, timing=None):
    """Hash coded NALs and CodecPrivate, normalizing identical repeated headers.

    mkvmerge may prepend CodecPrivate VPS/SPS/PPS/SEI to the first packet,
    and repeat HEVC VPS/SPS/PPS before later random-access pictures. Ignore only
    byte-identical leading copies; later SEI and all picture/dynamic-metadata
    NALs remain in stream order and keep their access-unit association.
    """
    import av

    digest, count = hashlib.sha256(), 0
    with av.open(str(path)) as media:
        stream = media.streams.video[0]
        if timing is not None:
            timing["tick"] = float(stream.time_base)
            timing["pts"] = []
            timing["durations"] = []
        extra = stream.codec_context.extradata or b""
        if stream.codec_context.name != codec:
            raise ValueError("Final mux video codec differs from the validated video")
        length_size, headers = _headers(extra, codec)
        parameter_sets = (
            {nal for nal in headers if ((nal[0] >> 1) & 63) in (32, 33, 34)}
            if codec == "hevc"
            else set()
        )
        # Multiple definitions of one type may share an ID. Without parsing
        # parameter-set IDs, their activation order cannot be normalized safely.
        if len({(nal[0] >> 1) & 63 for nal in parameter_sets}) != len(parameter_sets):
            parameter_sets = set()
        for index, packet in enumerate(media.demux(stream)):
            if index % 240 == 0:
                check()
            if packet.size and timing is not None:
                if packet.pts is None:
                    raise ValueError("Final mux verification requires video packet timestamps")
                timing["pts"].append(float(packet.pts * packet.time_base))
                timing["durations"].append(float((packet.duration or 0) * packet.time_base))
            data, offset = bytes(packet), 0
            leading_headers = True
            repeated_headers = headers if index == 0 else parameter_sets
            while offset < len(data):
                if offset + length_size > len(data):
                    raise ValueError("Truncated coded video packet length")
                size = int.from_bytes(data[offset : offset + length_size], "big")
                offset += length_size
                nal = data[offset : offset + size]
                if size < (2 if codec == "hevc" else 1) or len(nal) != size:
                    raise ValueError("Truncated coded video packet")
                if codec == "hevc" and ((nal[0] >> 1) & 63) in (32, 33, 34) and nal not in headers:
                    # An in-band update makes a later copy of CodecPrivate a
                    # meaningful restoration, not a redundant muxer header.
                    parameter_sets = set()
                if not leading_headers or nal not in repeated_headers:
                    leading_headers = False
                    digest.update(size.to_bytes(4, "big"))
                    digest.update(nal)
                    count += 1
                offset += size
            if packet.size:
                digest.update(bytes(4))  # Preserve access-unit boundaries between pictures.
    return {
        "codec_private_sha256": hashlib.sha256(extra).hexdigest(),
        "coded_nal_sha256": digest.hexdigest(),
        "coded_nals": count,
    }


def _headers(extra, codec):
    if not extra or extra[0] != 1:
        raise ValueError("Cannot verify the video codec configuration")
    if codec == "h264":
        if len(extra) < 7:
            raise ValueError("Truncated AVC configuration")
        length_size, offset, headers = (extra[4] & 3) + 1, 6, set()

        def read_units(number):
            nonlocal offset
            for _ in range(number):
                size = int.from_bytes(extra[offset : offset + 2], "big")
                offset += 2
                nal = extra[offset : offset + size]
                if not size or len(nal) != size:
                    raise ValueError("Truncated AVC parameter set")
                headers.add(nal)
                offset += size

        read_units(extra[5] & 31)
        if offset >= len(extra):
            raise ValueError("Missing AVC picture parameter sets")
        count = extra[offset]
        offset += 1
        read_units(count)
        return length_size, headers
    if codec != "hevc" or len(extra) < 23:
        raise ValueError("Cannot verify the final HEVC codec configuration")
    length_size, offset, headers = (extra[21] & 3) + 1, 23, set()
    for _ in range(extra[22]):
        if offset + 3 > len(extra):
            raise ValueError("Truncated HEVC codec configuration")
        number = int.from_bytes(extra[offset + 1 : offset + 3], "big")
        offset += 3
        for _ in range(number):
            size = int.from_bytes(extra[offset : offset + 2], "big")
            offset += 2
            nal = extra[offset : offset + size]
            if len(nal) != size or size < 2:
                raise ValueError("Truncated HEVC codec header")
            if ((nal[0] >> 1) & 63) in (32, 33, 34, 39, 40):
                headers.add(nal)
            offset += size
    if offset != len(extra):
        raise ValueError("Unexpected data in HEVC codec configuration")
    return length_size, headers
