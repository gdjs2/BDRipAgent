"""NAL comparison boundaries; native packaging is covered in test_mux_publication."""

from contextlib import contextmanager
from fractions import Fraction
from types import SimpleNamespace

import av
import pytest

from worker.adapters.hdr import coded_identity
from worker.pipeline.validation import verify_mux_picture


def nal(kind, payload=b"original"):
    return bytes((kind << 1, 1)) + payload


PARAMETERS = [nal(kind) for kind in (32, 33, 34)]
SEI = nal(39)
PICTURES = [nal(20), nal(1), nal(21)]


def configuration(headers):
    # Minimal hvcC framing for the parser, not decodable parameter-set payloads.
    prefix = bytes((1,)) + bytes(20) + bytes((3, len(headers)))
    return prefix + b"".join(
        bytes(((unit[0] >> 1) & 63, 0, 1)) + len(unit).to_bytes(2, "big") + unit for unit in headers
    )


@pytest.fixture
def streams(monkeypatch):
    samples = {}

    class Packet(bytes):
        time_base = Fraction(1, 1000)
        duration = 40

        def __new__(cls, units, index):
            packet = super().__new__(
                cls, b"".join(len(unit).to_bytes(4, "big") + unit for unit in units)
            )
            packet.pts = index * 40
            packet.size = len(packet)
            return packet

    @contextmanager
    def open_sample(path):
        packets, extra = samples[path]
        stream = SimpleNamespace(
            time_base=Fraction(1, 1000),
            codec_context=SimpleNamespace(name="hevc", extradata=extra),
        )
        yield SimpleNamespace(
            streams=SimpleNamespace(video=[stream]),
            demux=lambda _: (Packet(units, i) for i, units in enumerate(packets)),
        )

    monkeypatch.setattr(av, "open", open_sample)
    samples["encoded"] = ([[unit] for unit in PICTURES], configuration([*PARAMETERS, SEI]))
    samples["final"] = (
        [[*PARAMETERS, SEI, PICTURES[0]], [PICTURES[1]], [*PARAMETERS, PICTURES[2]]],
        samples["encoded"][1],
    )
    return samples


def verify():
    return verify_mux_picture(
        SimpleNamespace(check=lambda: None),
        "encoded",
        "final",
        {"codec": "hevc"},
        {"source_first_pts": 0, "encoded_first_pts": 0, "encoded_frames": 3},
    )


def test_repeated_leading_parameters_keep_picture_identity_and_timing(streams):
    expected, actual = verify()
    assert expected == actual
    assert actual["coded_nals"] == 3


@pytest.mark.parametrize("kind", [32, 33, 34, 39, 40, 62])
def test_changed_later_parameter_or_metadata_is_not_ignored(streams, kind):
    packets, extra = streams["final"]
    packets[2].insert(0, nal(kind, b"changed"))
    with pytest.raises(ValueError, match="bitstream"):
        verify()


@pytest.mark.parametrize("kind", [39, 40])
def test_later_sei_is_not_ignored_even_when_identical_to_codec_private(streams, kind):
    header = nal(kind)
    extra = configuration([*PARAMETERS, header])
    streams["encoded"] = (streams["encoded"][0], extra)
    streams["final"] = (
        [[*PARAMETERS, header, PICTURES[0]], [PICTURES[1]], [*PARAMETERS, header, PICTURES[2]]],
        extra,
    )
    with pytest.raises(ValueError, match="bitstream"):
        verify()


@pytest.mark.parametrize("change", ["picture", "boundary", "trailing parameter", "codec private"])
def test_other_coded_changes_still_fail(streams, change):
    packets, extra = streams["final"]
    if change == "picture":
        packets[2][-1] = nal(21, b"changed picture")
    elif change == "boundary":
        packets[1].append(packets[2].pop())
    elif change == "trailing parameter":
        packets[2].append(PARAMETERS[0])
    else:
        streams["final"] = (packets, extra[:1] + b"\x01" + extra[2:])
    with pytest.raises(ValueError, match="bitstream"):
        verify()


def test_later_dynamic_metadata_keeps_frame_association(streams):
    dynamic = nal(39, b"frame-associated HDR")
    streams["encoded"][0][1].insert(0, dynamic)
    streams["final"][0][1].insert(0, dynamic)
    assert verify()[0] == coded_identity("encoded", lambda: None, codec="hevc")
    streams["final"][0][1].remove(dynamic)
    streams["final"][0][2].insert(3, dynamic)
    with pytest.raises(ValueError, match="bitstream"):
        verify()


@pytest.mark.parametrize("change", ["restore", "remove", "matching"])
def test_parameter_restoration_after_in_band_update_is_significant(streams, change):
    update = nal(34, b"updated PPS")
    streams["encoded"][0][1].insert(0, update)
    streams["final"][0][1].insert(0, update)
    if change in ("remove", "matching"):
        streams["encoded"][0][2][:0] = PARAMETERS
    if change == "remove":
        streams["final"][0][2] = [PICTURES[2]]
    if change == "matching":
        expected, actual = verify()
        assert expected == actual
    else:
        with pytest.raises(ValueError, match="bitstream"):
            verify()


def test_ambiguous_codec_private_definitions_keep_later_parameters(streams):
    extra = configuration([*PARAMETERS, nal(34, b"alternate PPS"), SEI])
    streams["encoded"] = (streams["encoded"][0], extra)
    streams["final"] = (streams["final"][0], extra)
    with pytest.raises(ValueError, match="bitstream"):
        verify()
