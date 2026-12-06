import unittest
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

from asr.engine import ASREngine
from core.interview_context import InterviewContext


class AsrEngineTest(unittest.TestCase):
    def test_cpu_model_uses_bounded_worker_threads(self):
        with patch('asr.engine.os.cpu_count', return_value=16):
            options = ASREngine._model_options('cpu', 'int8')

        self.assertEqual(options['cpu_threads'], 8)
        self.assertEqual(options['compute_type'], 'int8')
        self.assertNotIn(
            'cpu_threads',
            ASREngine._model_options('cuda', 'float16'),
        )

    def test_normalizes_quiet_speech_without_clipping(self):
        quiet = np.tile(np.array([-300, 300], dtype=np.float32), 8000) / 32768.0

        normalized = ASREngine._normalize_audio(quiet)

        self.assertGreater(float(np.sqrt(np.mean(normalized ** 2))), 0.04)
        self.assertLessEqual(float(np.max(np.abs(normalized))), 0.98)

    def test_does_not_amplify_near_silence(self):
        near_silence = np.full(1600, 0.0005, dtype=np.float32)

        normalized = ASREngine._normalize_audio(near_silence)

        self.assertAlmostEqual(float(np.max(np.abs(normalized))), 0.0, places=6)

    def test_uses_deterministic_decode_and_background_hotwords(self):
        context = InterviewContext()
        context.replace('简历', '岗位', '摘要', ['字节跳动', 'Kubernetes'])
        engine = ASREngine(context)
        options = engine._transcription_options('zh')

        self.assertEqual(options['beam_size'], 2)
        self.assertEqual(options['temperature'], 0.0)
        self.assertFalse(options['condition_on_previous_text'])
        self.assertIsNone(options['no_speech_threshold'])
        self.assertIn('字节跳动', options['hotwords'])
        self.assertIn('简体中文', options['initial_prompt'])
        self.assertIn('英文缩写', options['initial_prompt'])
        self.assertIn('自我介绍', options['initial_prompt'])

    def test_old_whisper_fallback_keeps_scene_prompt_and_hotwords(self):
        context = InterviewContext()
        context.replace('简历', '岗位', '摘要', ['字节跳动'])
        engine = ASREngine(context)

        class OldWhisperModel:
            def __init__(self):
                self.calls = []

            def transcribe(self, _audio, **options):
                self.calls.append(options)
                if 'hotwords' in options:
                    raise TypeError("got an unexpected keyword argument 'hotwords'")
                return [SimpleNamespace(text=' 测试问题')], None

        model = OldWhisperModel()
        engine._model = model

        result = engine.transcribe(b'\x00\x00')

        self.assertEqual(result, '测试问题')
        self.assertEqual(len(model.calls), 2)
        fallback_prompt = model.calls[1]['initial_prompt']
        self.assertIn('简体中文', fallback_prompt)
        self.assertIn('字节跳动', fallback_prompt)


if __name__ == '__main__':
    unittest.main()
