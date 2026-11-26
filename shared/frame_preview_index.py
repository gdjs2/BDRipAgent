"""Small, versioned frame metadata saved during the validation decode."""

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from uuid import uuid4

import numpy as np

PICTURE_TYPES = {1: "I", 2: "P", 3: "B", 4: "S", 5: "SI", 6: "SP", 7: "BI"}
TOLERANCE = 0.003
INDEX_VERSION = 1


def file_identity(path):
    path = Path(path)
    stat = path.stat()
    return (str(path), stat.st_ino, stat.st_size, stat.st_mtime_ns)


def media_identity(source, encoded):
    return json.dumps([file_identity(source), file_identity(encoded)])


@dataclass
class FramePreviewIndex:
    source_pts: np.ndarray
    encoded_pts: np.ndarray
    source_types: np.ndarray
    encoded_types: np.ndarray
    encoded_keyframes: np.ndarray
    paired: np.ndarray
    b_frames: np.ndarray

    def metadata(self, number):
        original = PICTURE_TYPES.get(int(self.source_types[number]), "Unknown")
        encoded = (
            PICTURE_TYPES.get(int(self.encoded_types[number]), "Unknown")
            if self.paired[number]
            else "Unknown"
        )
        return {
            "frame_number": number,
            "time": float(self.source_pts[number] - self.source_pts[0]),
            "preview_time": float(self.encoded_pts[number] - self.encoded_pts[0]),
            "source_pts_seconds": float(self.source_pts[number]),
            "source_type": original,
            "encoded_type": encoded,
            "eligible": original == encoded == "B",
        }

    def adjacent(self, number, direction):
        position = int(np.searchsorted(self.b_frames, number, side="right" if direction > 0 else "left"))
        if direction < 0:
            position -= 1
        return int(self.b_frames[position]) if 0 <= position < len(self.b_frames) else None

    def image_range(self, number):
        # Cache a small group of adjacent images without decoding across GOPs.
        key = int(np.searchsorted(self.encoded_keyframes, number, side="right"))
        first_key = int(self.encoded_keyframes[key - 1]) if key else 0
        next_key = (
            int(self.encoded_keyframes[key]) if key < len(self.encoded_keyframes) else len(self.encoded_pts)
        )
        return max(first_key, number // 12 * 12), min(next_key - 1, number // 12 * 12 + 11)


def write_frame_preview_index(
    path, source, encoded, source_pts, encoded_pts, source_types, encoded_types, keyframes
):
    arrays = {
        "source_pts": np.asarray(source_pts, dtype=np.float64),
        "encoded_pts": np.asarray(encoded_pts, dtype=np.float64),
        "source_types": np.asarray(source_types, dtype=np.uint8),
        "encoded_types": np.asarray(encoded_types, dtype=np.uint8),
        "encoded_keyframes": np.asarray(keyframes, dtype=np.int64),
    }
    _validate(arrays)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid4()}.tmp")
    try:
        with temporary.open("wb") as stream:
            np.savez_compressed(
                stream, version=INDEX_VERSION, identity=media_identity(source, encoded), **arrays
            )
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def _validate(arrays):
    source, encoded = arrays["source_pts"], arrays["encoded_pts"]
    for points, types in ((source, arrays["source_types"]), (encoded, arrays["encoded_types"])):
        if (
            points.ndim != 1
            or len(points) < 2
            or not np.isfinite(points).all()
            or np.any(np.diff(points) <= 0)
            or types.shape != points.shape
        ):
            raise ValueError("Invalid frame preview index")
    if len(source) != len(encoded):
        raise ValueError("Frame preview index requires validated equal frame counts")
    keys = arrays["encoded_keyframes"]
    if (
        keys.ndim != 1
        or not len(keys)
        or keys[0] != 0
        or keys[-1] >= len(encoded)
        or np.any(np.diff(keys) <= 0)
    ):
        raise ValueError("Invalid encoded keyframe index")


@lru_cache(maxsize=8)
def _load(signature, identity):
    with np.load(signature[0], allow_pickle=False) as saved:
        if int(saved["version"]) != INDEX_VERSION or str(saved["identity"]) != identity:
            return None
        arrays = {
            key: saved[key]
            for key in ("source_pts", "encoded_pts", "source_types", "encoded_types", "encoded_keyframes")
        }
    _validate(arrays)
    paired = (
        np.abs(
            (arrays["source_pts"] - arrays["source_pts"][0])
            - (arrays["encoded_pts"] - arrays["encoded_pts"][0])
        )
        <= TOLERANCE
    )
    common = np.flatnonzero(paired & (arrays["source_types"] == 3) & (arrays["encoded_types"] == 3))
    for array in (*arrays.values(), paired, common):
        array.flags.writeable = False
    return FramePreviewIndex(**arrays, paired=paired, b_frames=common)


def load_frame_preview_index(path, source, encoded):
    if not path or not Path(path).is_file():
        return None
    try:
        return _load(file_identity(path), media_identity(source, encoded))
    except (ValueError, KeyError, OSError):
        return None  # An old, replaced, or interrupted index can be rebuilt safely.
