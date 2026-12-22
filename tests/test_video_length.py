"""The day's minutes are counted from the file itself, never from what the phone says."""

import io
import struct
import unittest

from api.video_length import seconds
from tests.videos import box, mp4, times, track


def length(data):
    return seconds(io.BytesIO(data))


class VideoLengthTest(unittest.TestCase):
    def test_reads_the_length_wherever_the_index_sits(self):
        self.assertEqual(length(mp4(90)), 90)
        whole = mp4(90)
        cut = whole.index(b"moov") - 4
        start = whole.index(b"mdat") - 4
        self.assertEqual(length(whole[:start] + whole[cut:] + whole[start:cut]), 90)

    def test_reads_a_64_bit_header(self):
        long = box(b"mvhd", struct.pack(">IQQIQ", 1 << 24, 0, 0, 600, 600 * 75), bytes(80))
        self.assertEqual(length(box(b"moov", long, track(b"vide", 10))), 75)

    def test_a_header_that_claims_less_than_the_frames_does_not_win(self):
        self.assertEqual(length(mp4(3600, claims=10)), 3600)

    def test_the_longest_part_counts(self):
        self.assertEqual(length(mp4(5, tracks=[track(b"vide", 5), track(b"soun", 42)])), 42)
        self.assertEqual(length(mp4(5, tracks=[track(b"vide", 5, edits=300)])), 300)

    def test_leaves_the_file_where_it_was(self):
        f = io.BytesIO(mp4(9))
        seconds(f)
        self.assertEqual(f.tell(), 0)

    def test_refuses_what_it_cannot_measure(self):
        head = times(b"mvhd", 10)
        for why, data in {
            "not a video": b"hello",
            "empty": b"",
            "no index": box(b"ftyp", b"isom") + box(b"mdat", b"x"),
            "sound only": mp4(tracks=[track(b"soun", 5)]),
            "in pieces, so the index does not cover it all": mp4(extra=box(b"mvex")),
            "pieces after the index": mp4() + box(b"moof"),
            "two indexes": mp4() + box(b"moov", head, track(b"vide", 1)),
            "unknown length": box(b"moov", box(b"mvhd", struct.pack(">IIIII", 0, 0, 0, 1000, 0xFFFFFFFF)), track(b"vide", 1)),
            "no clock": box(b"moov", times(b"mvhd", 1, 1)[:20] + bytes(200), track(b"vide", 1)),
            "zero length": mp4(0),
            "cut off": mp4()[:-30],
            "a box smaller than its own header": struct.pack(">I4s", 4, b"ftyp") * 4,
            "a frame list longer than its box": box(
                b"moov",
                head,
                box(b"trak", box(b"mdia", times(b"mdhd", 1), box(b"hdlr", bytes(8), b"vide", bytes(13)),
                                 box(b"minf", box(b"stbl", box(b"stts", struct.pack(">II", 0, 1 << 30)))))),
            ),
        }.items():
            with self.subTest(why):
                self.assertIsNone(length(data))


if __name__ == "__main__":
    unittest.main()
