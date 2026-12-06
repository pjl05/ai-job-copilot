"""WebRTC VAD 语音活动检测 + 语音分段。

支持变长输入：内部维护帧缓冲区，将输入切分为 30ms (480 samples) 标准帧后送入 webrtcvad。
状态机: SILENCE -> SPEAKING -> SILENCE(输出语音段)
"""

import numpy as np
import webrtcvad

from config import config

FRAME_MS = 30  # webrtcvad 帧时长
PRE_SPEECH_PADDING_MS = 180
POST_SPEECH_PADDING_MS = 90


class VADSegmenter:
    """实时语音分段器。"""

    def __init__(self, aggressiveness: int | None = None):
        mode = (
            int(config.vad['aggressiveness'])
            if aggressiveness is None
            else int(aggressiveness)
        )
        self.vad = webrtcvad.Vad(mode)
        self._frame_buffer = np.array([], dtype=np.int16)
        self._reset_state()

    def _reset_state(self):
        self._speech_buffer: list[np.ndarray] = []
        self._pre_speech_buffer: list[np.ndarray] = []
        self._silence_frames = 0
        self._speech_frames = 0
        self._is_speaking = False

    def process(self, pcm_int16: np.ndarray) -> bytes | None:
        """
        处理变长音频块，返回完整语音段 PCM bytes (如果语音段结束)，否则 None。
        """
        if pcm_int16.ndim > 1:
            pcm_int16 = pcm_int16[:, 0]

        self._frame_buffer = np.concatenate([self._frame_buffer, pcm_int16])

        frame_size = config.block_size  # 480 samples = 30ms @ 16kHz
        result = None

        while len(self._frame_buffer) >= frame_size:
            frame = self._frame_buffer[:frame_size].copy()
            self._frame_buffer = self._frame_buffer[frame_size:]

            frame_result = self._process_frame(frame)
            if frame_result is not None and result is None:
                result = frame_result

        return result

    def _process_frame(self, frame: np.ndarray) -> bytes | None:
        """处理单个 30ms 帧。"""
        audio_bytes = frame.tobytes()

        try:
            is_speech = self.vad.is_speech(audio_bytes, config.sample_rate)
        except Exception:
            return None

        if is_speech:
            if not self._is_speaking and self._pre_speech_buffer:
                # 补回触发 VAD 之前约 180ms 的音频，避免轻声、口音或爆破音
                # 开头被截掉，从源头提升识别完整度。
                self._speech_buffer.extend(self._pre_speech_buffer)
                self._pre_speech_buffer = []
            self._speech_buffer.append(frame)
            self._speech_frames += 1
            self._silence_frames = 0
            self._is_speaking = True
        elif self._is_speaking:
            # 语音中的短暂静音，保留数据
            self._speech_buffer.append(frame)
            self._silence_frames += 1

            # 静音持续时间达到阈值 -> 语音段结束
            if self._silence_frames * FRAME_MS >= config.vad['silence_duration_ms']:
                total_speech_ms = self._speech_frames * FRAME_MS
                if total_speech_ms >= config.vad['min_speech_ms']:
                    # 达到分段阈值所需的长尾静音只用于判断“本段说完了”，
                    # 不必全部交给 Whisper。保留 90ms 自然词尾，减少慢速
                    # 提问包含多个停顿时的无效推理长度。
                    keep_silence_frames = max(
                        0,
                        POST_SPEECH_PADDING_MS // FRAME_MS,
                    )
                    trim_frames = max(
                        0,
                        self._silence_frames - keep_silence_frames,
                    )
                    speech_buffer = (
                        self._speech_buffer[:-trim_frames]
                        if trim_frames
                        else self._speech_buffer
                    )
                    result = np.concatenate(speech_buffer).astype(np.int16)
                    self._reset_state()
                    return result.tobytes()
                else:
                    self._reset_state()
                    return None
        else:
            self._pre_speech_buffer.append(frame)
            max_frames = max(1, PRE_SPEECH_PADDING_MS // FRAME_MS)
            if len(self._pre_speech_buffer) > max_frames:
                self._pre_speech_buffer = self._pre_speech_buffer[-max_frames:]

        # 防止无限积累
        if self._is_speaking:
            total_ms = len(self._speech_buffer) * FRAME_MS
            if total_ms >= config.vad['max_speech_ms']:
                result = np.concatenate(self._speech_buffer).astype(np.int16)
                self._reset_state()
                return result.tobytes()

        return None

    def flush(self) -> bytes | None:
        """用户主动停止监听时，提交尚未等到静音阈值的最后一段语音。"""
        result = None
        if self._is_speaking:
            chunks = list(self._speech_buffer)
            if len(self._frame_buffer) > 0:
                chunks.append(self._frame_buffer.copy())
            total_speech_ms = self._speech_frames * FRAME_MS
            if chunks and total_speech_ms >= config.vad['min_speech_ms']:
                result = np.concatenate(chunks).astype(np.int16).tobytes()

        self._frame_buffer = np.array([], dtype=np.int16)
        self._reset_state()
        return result
