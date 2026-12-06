import unittest

from core.manual_capture import ManualSpeechCollector


class ManualSpeechCollectorTest(unittest.TestCase):
    def test_combines_every_segment_only_when_taken(self):
        collector = ManualSpeechCollector(sample_rate=1000)
        collector.add('loopback', b'first')
        collector.add('loopback', b'second')

        source, pcm = collector.take('loopback')

        self.assertEqual(source, 'loopback')
        self.assertTrue(pcm.startswith(b'first'))
        self.assertTrue(pcm.endswith(b'second'))
        self.assertEqual(collector.take('loopback'), None)

    def test_both_mode_prefers_interviewer_loopback_audio(self):
        collector = ManualSpeechCollector(sample_rate=16000)
        collector.add('mic', b'candidate')
        collector.add('loopback', b'interviewer')

        self.assertEqual(
            collector.take('both'),
            ('loopback', b'interviewer'),
        )

    def test_falls_back_to_microphone_when_loopback_has_no_speech(self):
        collector = ManualSpeechCollector(sample_rate=16000)
        collector.add('mic', b'question')

        self.assertEqual(collector.take('both'), ('mic', b'question'))


if __name__ == '__main__':
    unittest.main()
