"""流水线编排：手动采集完整问题 → ASR → LLM → 覆盖层显示。"""

import queue
import threading
import time

from PyQt6.QtCore import QObject, QTimer, pyqtSignal

from audio.capture import AudioCapture
from audio.vad import VADSegmenter
from asr.engine import ASREngine
from core.interview_context import InterviewContext
from core.manual_capture import ManualSpeechCollector
from llm.client import LLMClient
from config import config


class Pipeline(QObject):
    """
    主流水线，协调所有组件。
    - 主线程: QTimer 轮询音频队列，VAD 只收集有效语音
    - 工作线程: ASR + LLM 流式处理
    - 信号: 跨线程安全更新 UI

    只有用户主动停止监听时，才会把本轮累计的所有语音段合并并提交。
    """

    # 发给 Overlay 的信号
    set_text = pyqtSignal(str)
    show_overlay = pyqtSignal()
    hide_overlay = pyqtSignal()

    # 调试信号
    log = pyqtSignal(str)

    POLL_INTERVAL_MS = 30  # 音频轮询间隔

    def __init__(self, interview_context: InterviewContext | None = None):
        super().__init__()
        self.interview_context = interview_context or InterviewContext()
        self.audio = AudioCapture(enabled_sources=config.audio_sources)
        self.mic_vad = VADSegmenter()
        self.loopback_vad = VADSegmenter()
        self._speech_collector = ManualSpeechCollector(config.sample_rate)
        self.asr = ASREngine(self.interview_context)
        self.llm = LLMClient(self.interview_context)

        self._process_queue: queue.Queue = queue.Queue()
        self._running = False
        self._worker_thread: threading.Thread | None = None
        self._worker_stop_event: threading.Event | None = None
        self._generation_lock = threading.Lock()
        self._request_generation = 0

        self._timer = QTimer()
        self._timer.timeout.connect(self._poll_audio)

    def preload_asr(self):
        """尽早后台加载 ASR 模型。"""
        self.asr.preload_async()

    def start(self):
        """开始采集一轮完整问题；此阶段不会触发识别或回答。"""
        if self._running:
            return
        self._running = True
        self.preload_asr()

        # 每次开始都是一轮全新的手动问题采集。
        self._drain_queue(self.audio.mic_queue)
        self._drain_queue(self.audio.loopback_queue)
        self.mic_vad = VADSegmenter()
        self.loopback_vad = VADSegmenter()
        self._speech_collector.reset()

        # 启动音频捕获
        self.audio.set_enabled_sources(config.audio_sources)
        self.audio.start()

        # 工作线程跨多轮采集复用；停止监听只提交问题，不中断正在生成的回答。
        self._ensure_worker()

        # 启动音频轮询计时器
        self._timer.start(self.POLL_INTERVAL_MS)

        self.log.emit('[Pipeline] 已开始采集问题；再次停止监听后才会识别并回答')

    def stop(self, submit: bool = False):
        """停止采集；submit=True 时将本轮完整问题提交后台处理。"""
        if not self._running:
            return
        self._running = False
        self._timer.stop()
        self.audio.stop()

        # 音频流关闭后再取尽回调已经写入的尾部数据，并强制收束最后一个
        # 尚未等到静音阈值的语音段。
        self._collect_source('mic', self.audio.mic_queue, self.mic_vad)
        self._collect_source(
            'loopback',
            self.audio.loopback_queue,
            self.loopback_vad,
        )
        self._speech_collector.add('mic', self.mic_vad.flush())
        self._speech_collector.add('loopback', self.loopback_vad.flush())

        if not submit:
            self._speech_collector.reset()
            self.log.emit('[Pipeline] 已停止监听，本轮采集已取消')
            return

        captured = self._speech_collector.take(config.audio_sources)
        if captured is None:
            self.log.emit('[Pipeline] 已停止监听，但未检测到可识别的完整语音')
            return

        source, pcm = captured
        self._ensure_worker()
        with self._generation_lock:
            generation = self._request_generation
        self._process_queue.put((
            source,
            pcm,
            time.perf_counter(),
            generation,
        ))
        duration = len(pcm) / (config.sample_rate * 2)
        self.log.emit(
            f'[Pipeline] 已停止监听，提交完整问题（{source}，{duration:.1f}s）'
        )

    def shutdown(self):
        """退出程序时取消采集和待处理问题，并终止后台工作线程。"""
        self.stop(submit=False)
        self.cancel_pending()
        if self._worker_stop_event is not None:
            self._worker_stop_event.set()

    def cancel_pending(self):
        """使正在处理或排队的旧问题失效，但允许以后继续启动新一轮。"""
        with self._generation_lock:
            self._request_generation += 1
        self._drain_queue(self._process_queue)

    def _is_current_generation(self, generation: int) -> bool:
        with self._generation_lock:
            return generation == self._request_generation

    def _ensure_worker(self):
        if self._worker_thread is not None and self._worker_thread.is_alive():
            return
        stop_event = threading.Event()
        self._worker_stop_event = stop_event
        self._worker_thread = threading.Thread(
            target=self._process_loop,
            args=(stop_event,),
            name='asr-llm-worker',
            daemon=True,
        )
        self._worker_thread.start()

    @staticmethod
    def _drain_queue(target: queue.Queue):
        while True:
            try:
                target.get_nowait()
            except queue.Empty:
                return

    def _poll_audio(self):
        """主线程轮询音频队列；分段只累计，不在停顿时提前回答。"""
        # 麦克风（仅当流已启动时轮询）
        if self.audio.mic_active:
            self._collect_source('mic', self.audio.mic_queue, self.mic_vad)

        # 系统回环（仅当流已启动时轮询）
        if self.audio.loopback_active:
            self._collect_source(
                'loopback',
                self.audio.loopback_queue,
                self.loopback_vad,
            )

    def _collect_source(
        self,
        source: str,
        audio_queue: queue.Queue,
        vad: VADSegmenter,
    ) -> None:
        while True:
            try:
                chunk = audio_queue.get_nowait()
            except queue.Empty:
                return
            segment = vad.process(chunk)
            if segment:
                self._speech_collector.add(source, segment)

    def _process_loop(self, stop_event: threading.Event):
        """工作线程：ASR + LLM 处理循环。"""
        while not stop_event.is_set():
            try:
                source, pcm, queued_at, generation = self._process_queue.get(
                    timeout=0.2,
                )
            except queue.Empty:
                continue

            if not self._is_current_generation(generation):
                continue

            # ASR 语音转文字
            asr_started = time.perf_counter()
            text = self.asr.transcribe(pcm)
            asr_finished = time.perf_counter()
            if (
                not text
                and not stop_event.is_set()
                and self._is_current_generation(generation)
            ):
                self.log.emit('[ASR] 未识别到有效问题，请重新开始并完整采集')
            if (
                stop_event.is_set()
                or not self._is_current_generation(generation)
                or not text
            ):
                continue

            self.log.emit(f'[{source}] ASR: {text}')
            self.log.emit(
                f'[耗时] 排队 {(asr_started - queued_at) * 1000:.0f}ms | '
                f'ASR {(asr_finished - asr_started):.2f}s'
            )
            self.log.emit(f'[LLM] 发送问题: {text}')

            # LLM 流式问答
            llm_started = time.perf_counter()
            first_token_at: float | None = None

            def on_token(token: str):
                nonlocal first_token_at
                if (
                    stop_event.is_set()
                    or not self._is_current_generation(generation)
                ):
                    return
                if first_token_at is None:
                    first_token_at = time.perf_counter()
                    self.log.emit(
                        f'[耗时] LLM 首字 {(first_token_at - llm_started):.2f}s | '
                        f'语音段就绪到首字 {(first_token_at - queued_at):.2f}s'
                    )

            self.log.emit('[LLM] 等待响应...')
            result = self.llm.ask_stream(text, on_token=on_token)

            if (
                stop_event.is_set()
                or not self._is_current_generation(generation)
            ):
                continue

            # 完整回答只绘制一次。Windows 无色板窗口需要根据文字生成窗口
            # mask；逐 token 重建会造成抖动、模糊和额外 UI 开销。
            answer = result.strip() if result is not None else ''
            if answer:
                self.interview_context.add_exchange(text, result)
                self.set_text.emit(answer)
                self.show_overlay.emit()
                self.log.emit(f'[LLM] 回答: {answer[:80]}')
                self.log.emit(f'[耗时] LLM 完成 {time.perf_counter() - llm_started:.2f}s')
            else:
                status = self.llm.last_status
                if status == 'ignored_filler':
                    self.log.emit('[LLM] 已忽略明确口头填充词')
                elif status == 'unexpected_ignore':
                    self.log.emit('[LLM] 模型错误地忽略了问题，请提供本段日志')
                elif status == 'empty':
                    self.log.emit('[LLM] 服务返回了空内容')
                else:
                    self.log.emit('[LLM] 请求失败')
                self.hide_overlay.emit()
