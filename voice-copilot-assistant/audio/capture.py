"""音频捕获：麦克风输入 + 系统音频回环（WASAPI Loopback）。

使用 pyaudiowpatch 捕获系统回环音频，sounddevice 不支持 WASAPI loopback。
麦克风也通过 pyaudiowpatch 统一处理。
捕获后重采样到 16kHz，推入各自的队列。
"""

import queue
import threading

import numpy as np
import pyaudiowpatch as pyaudio

from config import config


class AudioCapture:
    """同时捕获麦克风和系统回环音频，重采样到 16kHz，分别推入各自的队列。"""

    # 系统回环捕获的是经过 Windows 音量处理后的混音；音量较小时，先做温和
    # 的自动增益再交给 VAD/Whisper。阈值避免把纯底噪放大成人声。
    LOOPBACK_TARGET_RMS = 2600.0
    LOOPBACK_MIN_RMS = 80.0
    LOOPBACK_MAX_GAIN = 8.0
    LOOPBACK_PEAK_LIMIT = 30000.0

    # 哪些源已成功启动（供上层判断是否需要轮询对应队列）
    mic_active: bool = False
    loopback_active: bool = False

    def __init__(self, enabled_sources: str = 'both'):
        """
        enabled_sources:
            'mic'      只启动麦克风
            'loopback' 只启动系统回环
            'both'     两者都启动（默认）
        """
        self.mic_queue: queue.Queue = queue.Queue(maxsize=500)
        self.loopback_queue: queue.Queue = queue.Queue(maxsize=500)
        self._running = False
        self._pa = None
        self._mic_stream = None
        self._loopback_stream = None
        self._lock = threading.Lock()
        # 各流的采样率和声道数（用于回调中重采样）
        self._mic_rate = 16000
        self._mic_channels = 1
        self._loopback_rate = 48000
        self._loopback_channels = 2
        self._loopback_gain = 1.0
        if enabled_sources not in ('mic', 'loopback', 'both'):
            enabled_sources = 'both'
        self._enabled_sources = enabled_sources

    def set_enabled_sources(self, enabled_sources: str):
        """更新下次 start() 要启用的音频源。"""
        if enabled_sources not in ('mic', 'loopback', 'both'):
            enabled_sources = 'both'
        self._enabled_sources = enabled_sources

    def _find_loopback_device(self):
        """查找默认输出设备对应的 WASAPI Loopback 设备。"""
        try:
            # 优先使用 pyaudiowpatch 的专用方法
            return self._pa.get_default_wasapi_loopback()
        except Exception:
            pass
        # 回退：遍历设备列表查找 isLoopbackDevice
        try:
            default_output = self._pa.get_default_output_device_info()
            for i in range(self._pa.get_device_count()):
                dev = self._pa.get_device_info_by_index(i)
                if (dev.get('isLoopbackDevice')
                        and dev['maxInputChannels'] > 0
                        and default_output['name'] in dev['name']):
                    return dev
            # 取任意 loopback 设备
            for i in range(self._pa.get_device_count()):
                dev = self._pa.get_device_info_by_index(i)
                if dev.get('isLoopbackDevice') and dev['maxInputChannels'] > 0:
                    return dev
        except Exception as e:
            print(f'[音频] 查找回环设备失败: {e}')
        return None

    def _find_mic_device(self):
        """查找默认输入设备。"""
        try:
            return self._pa.get_default_input_device_info()
        except Exception as e:
            print(f'[音频] 查找麦克风设备失败: {e}')
            return None

    @staticmethod
    def _resample(audio: np.ndarray, src_rate: int, dst_rate: int) -> np.ndarray:
        """线性插值重采样到目标采样率。"""
        if src_rate == dst_rate:
            return audio
        num_samples = int(len(audio) * dst_rate / src_rate)
        if num_samples <= 0:
            return np.array([], dtype=np.int16)
        indices = np.linspace(0, len(audio) - 1, num_samples)
        return np.interp(indices, np.arange(len(audio)), audio).astype(np.int16)

    def _mic_callback(self, in_data, frame_count, time_info, status):
        if not self._running:
            return (None, pyaudio.paComplete)
        try:
            audio = np.frombuffer(in_data, dtype=np.int16)
            # 多声道转单声道
            if self._mic_channels > 1:
                audio = audio.reshape(-1, self._mic_channels).mean(axis=1).astype(np.int16)
            # 重采样到 16kHz
            audio = self._resample(audio, self._mic_rate, config.sample_rate)
            if len(audio) > 0:
                self.mic_queue.put_nowait(audio)
        except queue.Full:
            pass
        except Exception as e:
            print(f'[音频] 麦克风回调错误: {e}')
        return (None, pyaudio.paContinue)

    def _loopback_callback(self, in_data, frame_count, time_info, status):
        if not self._running:
            return (None, pyaudio.paComplete)
        try:
            audio = np.frombuffer(in_data, dtype=np.int16)
            # 多声道转单声道
            if self._loopback_channels > 1:
                channels = audio.reshape(-1, self._loopback_channels)
                # 选择能量最高的声道，避免单边通话音频在平均时被衰减。
                channel_energy = np.mean(
                    channels.astype(np.float32) ** 2,
                    axis=0,
                )
                audio = channels[:, int(np.argmax(channel_energy))].copy()
            # 重采样到 16kHz
            audio = self._resample(audio, self._loopback_rate, config.sample_rate)
            audio = self._normalize_loopback_level(audio)
            if len(audio) > 0:
                self.loopback_queue.put_nowait(audio)
        except queue.Full:
            pass
        except Exception as e:
            print(f'[音频] 回环回调错误: {e}')
        return (None, pyaudio.paContinue)

    def _normalize_loopback_level(self, audio: np.ndarray) -> np.ndarray:
        """对偏小的系统声音做平滑自动增益，并用峰值限制防止削波。"""
        if len(audio) == 0:
            return audio

        samples = audio.astype(np.float32)
        rms = float(np.sqrt(np.mean(samples * samples)))
        if not np.isfinite(rms) or rms < self.LOOPBACK_MIN_RMS:
            # 静音阶段缓慢回到 1 倍，避免把设备底噪持续抬高。
            self._loopback_gain += (1.0 - self._loopback_gain) * 0.05
            return audio

        desired_gain = float(np.clip(
            self.LOOPBACK_TARGET_RMS / rms,
            1.0,
            self.LOOPBACK_MAX_GAIN,
        ))
        # 小声时较快抬升，突然变大时更快降低，减少音量泵动和爆音。
        smoothing = 0.35 if desired_gain > self._loopback_gain else 0.65
        smoothed_gain = (
            self._loopback_gain
            + (desired_gain - self._loopback_gain) * smoothing
        )
        peak = float(np.max(np.abs(samples)))
        if peak > 0:
            smoothed_gain = min(
                smoothed_gain,
                self.LOOPBACK_PEAK_LIMIT / peak,
            )
        # 峰值已经接近满幅时允许短暂低于 1 倍，确保限幅真实生效。
        self._loopback_gain = max(0.1, smoothed_gain)
        return np.clip(
            samples * self._loopback_gain,
            -32768,
            32767,
        ).astype(np.int16)

    def start(self):
        with self._lock:
            if self._running:
                return
            self._running = True
            self._loopback_gain = 1.0
            self.mic_active = False
            self.loopback_active = False
            self._pa = pyaudio.PyAudio()

            # 麦克风
            if self._enabled_sources in ('mic', 'both'):
                self._start_mic_stream()
            else:
                print('[音频] 已禁用：麦克风（按用户设置）')

            # 系统回环
            if self._enabled_sources in ('loopback', 'both'):
                self._start_loopback_stream()
            else:
                print('[音频] 已禁用：系统回环（按用户设置）')

    def _start_mic_stream(self):
        mic_dev = self._find_mic_device()
        if not mic_dev:
            print('[音频] 警告: 未找到麦克风设备')
            return
        try:
            self._mic_rate = int(mic_dev['defaultSampleRate'])
            self._mic_channels = min(int(mic_dev['maxInputChannels']), 2)
            # 尝试直接用 16kHz 打开
            open_rate = 16000
            try:
                self._mic_stream = self._pa.open(
                    format=pyaudio.paInt16,
                    channels=1,
                    rate=open_rate,
                    input=True,
                    input_device_index=int(mic_dev['index']),
                    frames_per_buffer=int(open_rate * 0.03),
                    stream_callback=self._mic_callback,
                )
                self._mic_rate = open_rate
                self._mic_channels = 1
            except Exception:
                # 回退到设备原生采样率
                self._mic_stream = self._pa.open(
                    format=pyaudio.paInt16,
                    channels=self._mic_channels,
                    rate=self._mic_rate,
                    input=True,
                    input_device_index=int(mic_dev['index']),
                    frames_per_buffer=int(self._mic_rate * 0.03),
                    stream_callback=self._mic_callback,
                )
            self._mic_stream.start_stream()
            self.mic_active = True
            print(f'[音频] 麦克风流已启动: {mic_dev["name"]} @ {self._mic_rate}Hz')
        except Exception as e:
            print(f'[音频] 启动麦克风失败: {e}')
            self._mic_stream = None

    def _start_loopback_stream(self):
        loopback_dev = self._find_loopback_device()
        if not loopback_dev:
            print('[音频] 警告: 未找到系统回环设备')
            return
        try:
            self._loopback_rate = int(loopback_dev['defaultSampleRate'])
            self._loopback_channels = min(int(loopback_dev['maxInputChannels']), 2)
            self._loopback_stream = self._pa.open(
                format=pyaudio.paInt16,
                channels=self._loopback_channels,
                rate=self._loopback_rate,
                input=True,
                input_device_index=int(loopback_dev['index']),
                frames_per_buffer=int(self._loopback_rate * 0.03),
                stream_callback=self._loopback_callback,
            )
            self._loopback_stream.start_stream()
            self.loopback_active = True
            print(f'[音频] 系统回环流已启动: {loopback_dev["name"]} @ {self._loopback_rate}Hz')
        except Exception as e:
            print(f'[音频] 启动系统回环失败: {e}')
            self._loopback_stream = None

    def stop(self):
        with self._lock:
            self._running = False
            for stream in (self._mic_stream, self._loopback_stream):
                if stream is not None:
                    try:
                        stream.stop_stream()
                        stream.close()
                    except Exception:
                        pass
            if self._pa is not None:
                try:
                    self._pa.terminate()
                except Exception:
                    pass
            self._mic_stream = None
            self._loopback_stream = None
            self._pa = None
            self.mic_active = False
            self.loopback_active = False
            print('[音频] 所有音频流已停止')

    def list_devices(self):
        """打印所有可用音频设备（调试用）。"""
        if self._pa is None:
            self._pa = pyaudio.PyAudio()
        print('\n=== 输入设备 ===')
        for i in range(self._pa.get_device_count()):
            dev = self._pa.get_device_info_by_index(i)
            if dev['maxInputChannels'] > 0:
                lb = ' (Loopback)' if dev.get('isLoopbackDevice') else ''
                print(f'  [{i}] {dev["name"]}{lb} | ch:{dev["maxInputChannels"]} sr:{dev["defaultSampleRate"]}')
        print()
