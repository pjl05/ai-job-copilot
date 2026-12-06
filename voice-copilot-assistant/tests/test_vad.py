import unittest
from types import SimpleNamespace

import numpy as np

from audio.vad import FRAME_MS, POST_SPEECH_PADDING_MS, VADSegmenter
from config import config


class VADSegmenterTest(unittest.TestCase):
    def test_completed_segment_trims_detection_silence_but_keeps_word_tail(self):
        segmenter = VADSegmenter()
        speech_frames = max(
            1,
            int(config.vad['min_speech_ms']) // FRAME_MS,
        )
        silence_frames = (
            int(config.vad['silence_duration_ms']) + FRAME_MS - 1
        ) // FRAME_MS
        decisions = [True] * speech_frames + [False] * silence_frames
        segmenter.vad = SimpleNamespace(
            is_speech=lambda *_args: decisions.pop(0),
        )
        frame = np.full(config.block_size, 200, dtype=np.int16)

        result = None
        for _ in range(speech_frames + silence_frames):
            result = segmenter._process_frame(frame)

        self.assertIsNotNone(result)
        kept_silence_frames = POST_SPEECH_PADDING_MS // FRAME_MS
        expected_frames = speech_frames + kept_silence_frames
        self.assertEqual(len(result), expected_frames * config.block_size * 2)


if __name__ == '__main__':
    unittest.main()
