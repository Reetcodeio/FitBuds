"""How long an MP4, MOV or 3GP video is, read from its index without decoding it.

The day's minutes and the cost of an analysis both depend on this, so a file only counts as
measured when nothing in it could play for longer than the answer.
"""

import os
import struct

INDEX_LIMIT = 32 * 1024 * 1024  # Ten minutes of phone video has an index well under 1 MB.


class Unmeasured(Exception):
    pass


def seconds(file):
    """Length in seconds, or None if it cannot be trusted. Leaves the file at its start."""
    try:
        return _seconds(file)
    except (Unmeasured, struct.error):
        return None
    finally:
        file.seek(0)


def _seconds(file):
    end = file.seek(0, os.SEEK_END)
    index, at = None, 0
    while end - at >= 8:
        file.seek(at)
        kind, head, size = _header(file.read(16), end - at)
        if kind == b"moof":
            raise Unmeasured  # Filmed in pieces: the index does not cover them.
        if kind == b"moov":
            if index is not None or size > INDEX_LIMIT:
                raise Unmeasured
            file.seek(at + head)
            index = file.read(size - head)
        at += size
    if index is None:
        raise Unmeasured
    parts = boxes(index)
    if b"mvex" in parts or len(parts.get(b"mvhd", [])) != 1:
        raise Unmeasured
    clock, whole = _clock(parts[b"mvhd"][0])
    lengths, picture = [whole], False
    for trak in map(boxes, parts.get(b"trak", [])):
        for media in map(boxes, trak.get(b"mdia", [])):
            handler = media[b"hdlr"][0][8:12] if media.get(b"hdlr") else b""
            if handler not in (b"vide", b"soun"):
                continue
            picture = picture or handler == b"vide"
            scale, claimed = _clock(_only(media, b"mdhd"))
            table = boxes(_only(boxes(_only(media, b"minf")), b"stbl"))
            lengths += [claimed, _frames(_only(table, b"stts")) / scale]
        for edits in map(boxes, trak.get(b"edts", [])):
            lengths += [_edits(x) / clock for x in edits.get(b"elst", [])]
    longest = max(lengths)
    if not picture or longest <= 0:
        raise Unmeasured
    return longest


def _header(data, left):
    size, kind = struct.unpack(">I4s", data[:8])
    head = 8
    if size == 1:
        size, head = struct.unpack(">Q", data[8:16])[0], 16
    elif size == 0:
        size = left  # Runs to the end.
    if not head <= size <= left:
        raise Unmeasured
    return kind, head, size


def boxes(data):
    """The boxes inside a box, by name."""
    found, at = {}, 0
    while len(data) - at >= 8:
        kind, head, size = _header(data[at : at + 16], len(data) - at)
        found.setdefault(kind, []).append(data[at + head : at + size])
        at += size
    return found


def _only(parts, kind):
    if len(parts.get(kind, [])) != 1:
        raise Unmeasured
    return parts[kind][0]


def _clock(box):
    """Ticks per second and length in seconds, from a movie or track header."""
    if box[:1] == b"\x01":
        scale, ticks, unknown = *struct.unpack(">IQ", box[20:32]), (1 << 64) - 1
    else:
        scale, ticks, unknown = *struct.unpack(">II", box[12:20]), (1 << 32) - 1
    if not scale or ticks == unknown:
        raise Unmeasured
    return scale, ticks / scale


def _frames(box):
    count = struct.unpack(">I", box[4:8])[0]
    if len(box) < 8 + 8 * count:
        raise Unmeasured
    return sum(n * each for n, each in struct.iter_unpack(">II", box[8 : 8 + 8 * count]))


def _edits(box):
    count = struct.unpack(">I", box[4:8])[0]
    shape = ">QqI" if box[:1] == b"\x01" else ">IiI"
    size = struct.calcsize(shape)
    if len(box) < 8 + size * count:
        raise Unmeasured
    return sum(x[0] for x in struct.iter_unpack(shape, box[8 : 8 + size * count]))
