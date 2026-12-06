"""一次手动问答的语音段收集与音频源选择。"""

from __future__ import annotations


class ManualSpeechCollector:
    """累计一次开始/停止监听之间的全部有效语音段。"""

    # 在被 VAD 分开的语音段之间补一小段静音，避免直接拼接两个词导致
    # Whisper 把边界听成一个词，同时不会触发提前处理。
    GAP_MS = 180

    def __init__(self, sample_rate: int):
        self.sample_rate = int(sample_rate)
        self._segments: dict[str, list[bytes]] = {
            'mic': [],
            'loopback': [],
        }

    def reset(self) -> None:
        for segments in self._segments.values():
            segments.clear()

    def add(self, source: str, pcm: bytes | None) -> None:
        if source in self._segments and pcm:
            self._segments[source].append(bytes(pcm))

    def take(self, audio_sources: str) -> tuple[str, bytes] | None:
        """取出本轮完整问题；两路都有语音时优先系统回环。"""
        if audio_sources == 'mic':
            order = ('mic',)
        elif audio_sources == 'loopback':
            order = ('loopback',)
        else:
            # 面试官声音通常来自会议软件。默认两路模式下优先系统声音，
            # 避免把候选人麦克风中的复述、键盘声当成问题。
            order = ('loopback', 'mic')

        selected_source = next(
            (source for source in order if self._segments[source]),
            None,
        )
        if selected_source is None:
            self.reset()
            return None

        gap_samples = max(0, self.sample_rate * self.GAP_MS // 1000)
        gap = b'\x00\x00' * gap_samples
        pcm = gap.join(self._segments[selected_source])
        self.reset()
        return selected_source, pcm
