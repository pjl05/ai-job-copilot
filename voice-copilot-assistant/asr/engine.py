"""ASR 引擎：faster-whisper 语音转文字。

正式版从用户数据目录加载外置模型；开发环境允许使用项目内 models。
模型缺失时由 model_manager 从 OSS 下载，不再隐式访问 HuggingFace。
"""

import os
import threading

from config import config
from core.interview_context import InterviewContext
from paths import model_dir


class ASREngine:
    """封装 faster-whisper，接收 PCM bytes 输出文本。"""

    # VAD 已经筛出语音，识别前再统一响度。这样既能补偿偏小的麦克风，
    # 也能避免分段后的回环音频因音量变化而忽大忽小。
    NORMALIZE_MIN_RMS = 0.002
    NORMALIZE_TARGET_RMS = 0.08
    NORMALIZE_MAX_GAIN = 6.0
    NORMALIZE_PEAK_LIMIT = 0.98

    def __init__(self, interview_context: InterviewContext | None = None):
        self._model = None
        self._model_lock = threading.Lock()
        self._preload_thread: threading.Thread | None = None
        self._interview_context = interview_context or InterviewContext()

    def _resolve_model_path(self) -> str:
        """返回经过模型管理器准备好的本地模型路径。"""
        name = config.asr['model']
        local = model_dir(name)
        if local.exists() and (local / 'model.bin').exists():
            return str(local)
        raise FileNotFoundError(
            f'语音模型不存在：{local}。请重新启动程序并完成模型下载。'
        )

    def _ensure_model(self):
        """线程安全地加载模型；后台预热与首次识别可同时调用。"""
        if self._model is not None:
            return

        with self._model_lock:
            if self._model is not None:
                return

            from faster_whisper import WhisperModel

            model_path = self._resolve_model_path()
            device = config.asr['device']
            compute_type = config.asr['compute_type']
            print(f'[ASR] 正在加载模型: {model_path} (device={device}, compute={compute_type})...')

            model_options = self._model_options(device, compute_type)
            try:
                self._model = WhisperModel(
                    model_size_or_path=model_path,
                    **model_options,
                )
                print('[ASR] 模型加载完成')
            except Exception as e:
                print(f'[ASR] 按配置加载失败 ({e})，回退 CPU/int8')
                self._model = WhisperModel(
                    model_size_or_path=model_path,
                    **self._model_options('cpu', 'int8'),
                )
                print('[ASR] 模型加载完成 (CPU 回退)')

    @staticmethod
    def _model_options(device: str, compute_type: str) -> dict:
        options = {
            'device': device,
            'compute_type': compute_type,
        }
        if device == 'cpu':
            # CTranslate2 默认线程数在不同机器上差异较大。限制到 2—8 个
            # 执行线程，可缩短 CPU 推理，又不会让会议软件失去响应。
            cpu_count = os.cpu_count() or 4
            options['cpu_threads'] = min(8, max(2, cpu_count - 1))
        return options

    def preload_async(self) -> None:
        """在后台预热模型，避免第一次实际提问时才开始加载。"""
        if self._model is not None:
            return
        if self._preload_thread is not None and self._preload_thread.is_alive():
            return
        self._preload_thread = threading.Thread(
            target=self._preload_worker,
            name='asr-preload',
            daemon=True,
        )
        self._preload_thread.start()

    def _preload_worker(self) -> None:
        try:
            self._ensure_model()
        except Exception as e:
            # 不阻止应用启动；真正识别时仍会再次尝试并输出原有错误。
            print(f'[ASR] 后台预加载失败: {e}')

    def transcribe(self, pcm_bytes: bytes) -> str:
        """
        将 PCM 音频数据 (16kHz, mono, int16) 转为文字。
        返回识别文本，空字符串表示未识别到内容。
        """
        self._ensure_model()

        # PCM bytes -> numpy float32
        import numpy as np
        audio = np.frombuffer(pcm_bytes, dtype=np.int16).astype(np.float32) / 32768.0
        audio = self._normalize_audio(audio)

        language = config.asr['language']
        language = None if language in ('auto', '', None) else language

        options = self._transcription_options(language)

        try:
            segments, _ = self._model.transcribe(audio, **options)
        except TypeError as exc:
            # 兼容尚不支持 hotwords 参数的旧版 faster-whisper；此时改用
            # initial_prompt 提供岗位和项目专有名词提示。
            if 'hotwords' not in options or 'hotwords' not in str(exc):
                raise
            hotwords = options.pop('hotwords')
            base_prompt = options.get('initial_prompt', '')
            options['initial_prompt'] = (
                f'{base_prompt} 本次面试相关准确术语：{hotwords}'
            ).strip()
            segments, _ = self._model.transcribe(audio, **options)

        text = ''.join(seg.text for seg in segments).strip()
        return text

    @classmethod
    def _normalize_audio(cls, audio):
        """移除直流偏置并温和抬升低响度人声，不放大近静音底噪。"""
        import numpy as np

        if audio.size == 0:
            return audio
        normalized = audio.astype(np.float32, copy=True)
        normalized -= float(np.mean(normalized))
        rms = float(np.sqrt(np.mean(normalized * normalized)))
        if not np.isfinite(rms) or rms < cls.NORMALIZE_MIN_RMS:
            return normalized
        gain = min(cls.NORMALIZE_MAX_GAIN, cls.NORMALIZE_TARGET_RMS / rms)
        if gain <= 1.0:
            return normalized
        peak = float(np.max(np.abs(normalized)))
        if peak > 0:
            gain = min(gain, cls.NORMALIZE_PEAK_LIMIT / peak)
        return normalized * max(1.0, gain)

    def _transcription_options(self, language: str | None) -> dict:
        """构建实时识别参数，独立出来便于验证准确率/延迟策略。"""
        hotwords = self._interview_context.asr_hotwords()
        options = {
            'language': language,
            # 2 束比原来的 greedy decoding 更稳，同时控制 CPU 延迟；官方
            # faster-whisper 默认是 5 束，这里为实时场景取折中值。
            'beam_size': int(config.asr.get('beam_size', 2)),
            # 禁用多温度失败重试，避免低置信度口音片段偶发耗时显著变长。
            'temperature': 0.0,
            'condition_on_previous_text': False,
            # 外部 WebRTC VAD 已确认这是语音；关闭 Whisper 的二次静音丢弃，
            # 避免小音量或带口音片段因置信度较低而直接没有结果。
            'no_speech_threshold': None,
            'vad_filter': False,  # 我们已有自己的实时 VAD
            'without_timestamps': True,
        }
        options['initial_prompt'] = (
            '这是一段中英文混合的岗位面试提问。请使用简体中文准确转写完整问题；'
            '英文单词、技术名词、产品名和英文缩写必须保留准确英文拼写，不要音译成'
            '无关中文，也不要因说话停顿而省略后半句。'
            '常见提问包括：请做一下自我介绍、介绍项目经历、项目难点、技术选型、'
            '职责边界、量化结果、为什么选择这个岗位。'
        )
        if hotwords:
            # initial_prompt 负责面试场景和简体中文风格，hotwords 负责本场
            # 面试的公司、项目和技术术语，两者信息不同，不做重复堆叠。
            options['hotwords'] = hotwords
        return options
