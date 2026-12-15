import sys
import unittest
from pathlib import Path
import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "rps"))
from rps import raw16_to_rgb


class RawFrameTests(unittest.TestCase):
    def test_bggr_channel_order_and_green_average(self):
        frame = np.array([[0, 512], [1022, 1023]], dtype="<u2")
        image = raw16_to_rgb(frame.tobytes(), 2, 2, black=0, gamma=1)
        self.assertEqual(image.tolist(), [[[255, 191, 0]]])

    def test_stride_padding_and_extra_allocation_are_ignored(self):
        frame = np.array([[1023, 1023, 0xffff, 0xffff],
                          [1023, 1023, 0xffff, 0xffff]], dtype="<u2")
        image = raw16_to_rgb(frame.tobytes() + b"extra-allocation", 2, 2, stride=8)
        self.assertEqual(image.tolist(), [[[255, 255, 255]]])

    def test_black_level_and_high_unused_bits(self):
        frame = np.full((2, 2), 0xfc10, dtype="<u2")
        self.assertEqual(raw16_to_rgb(frame.tobytes(), 2, 2).tolist(), [[[0, 0, 0]]])

    def test_short_frame_and_unwritten_dma_are_rejected(self):
        with self.assertRaises(ValueError):
            raw16_to_rgb(b"\0" * 6, 2, 2)
        with self.assertRaises(ValueError):
            raw16_to_rgb(b"\x5a" * 8, 2, 2)

    def test_invalid_layout_is_rejected(self):
        for width, height, stride in ((3, 2, None), (2, 1, None), (2, 2, 3), (4, 2, 4)):
            with self.assertRaises(ValueError):
                raw16_to_rgb(bytes(64), width, height, stride)


if __name__ == "__main__":
    unittest.main()
