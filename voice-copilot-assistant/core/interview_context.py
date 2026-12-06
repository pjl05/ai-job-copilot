"""本次面试使用的背景、AI 预分析和临时问答记忆。"""

import re
import threading


def _compact_text(text: str) -> str:
    """移除粘贴文本中的冗余空白，减少重复发送的背景 token。"""
    compacted: list[str] = []
    previous_blank = False
    for raw_line in text.splitlines():
        line = ' '.join(raw_line.split())
        if not line:
            if compacted and not previous_blank:
                compacted.append('')
            previous_blank = True
            continue
        compacted.append(line)
        previous_blank = False
    return '\n'.join(compacted).strip()


class InterviewContext:
    """线程安全的会话内存；新背景会清除上一场面试的问答历史。"""

    MAX_HOTWORDS = 50
    MAX_HOTWORD_CHARS = 500
    # 只保留最近三轮即可支持连续追问，同时控制实时请求的上下文长度。
    MAX_HISTORY_TURNS = 3
    MAX_HISTORY_CHARS = 2400

    def __init__(self):
        self._lock = threading.Lock()
        self._resume_text = ''
        self._job_text = ''
        self._analysis_text = ''
        self._hotwords: list[str] = []
        self._history: list[tuple[str, str]] = []

    def replace(
        self,
        resume_text: str,
        job_text: str,
        analysis_text: str = '',
        hotwords: list[str] | None = None,
    ) -> None:
        """开始一场新面试，整体替换背景并清空旧问答记忆。"""
        with self._lock:
            self._resume_text = _compact_text(resume_text)
            self._job_text = _compact_text(job_text)
            self._analysis_text = _compact_text(analysis_text)
            self._hotwords = self._normalize_hotwords(hotwords or [])
            self._history = []

    def snapshot(self) -> tuple[str, str]:
        with self._lock:
            return self._resume_text, self._job_text

    def analysis_snapshot(self) -> tuple[str, list[str]]:
        with self._lock:
            return self._analysis_text, list(self._hotwords)

    def add_exchange(self, question: str, answer: str) -> None:
        """记录一次成功问答，只保留当前面试最近的有限历史。"""
        question = _compact_text(question)
        answer = _compact_text(answer)
        if not question or not answer:
            return
        with self._lock:
            self._history.append((question, answer))
            if len(self._history) > self.MAX_HISTORY_TURNS:
                self._history = self._history[-self.MAX_HISTORY_TURNS:]

    def history_snapshot(self) -> list[tuple[str, str]]:
        """返回不超过字符预算的最近问答，保持时间正序。"""
        with self._lock:
            selected: list[tuple[str, str]] = []
            used = 0
            for question, answer in reversed(self._history):
                size = len(question) + len(answer)
                if selected and used + size > self.MAX_HISTORY_CHARS:
                    break
                selected.append((question, answer))
                used += size
            return list(reversed(selected))

    def asr_hotwords(self) -> str:
        """返回适合 Whisper 提示的紧凑术语串。"""
        with self._lock:
            return '，'.join(self._hotwords)

    def clear(self) -> None:
        self.replace('', '')

    @property
    def has_content(self) -> bool:
        with self._lock:
            return bool(
                self._resume_text
                or self._job_text
                or self._analysis_text
                or self._history
            )

    @classmethod
    def _normalize_hotwords(cls, hotwords: list[str]) -> list[str]:
        result: list[str] = []
        seen: set[str] = set()
        used_chars = 0
        for raw_word in hotwords:
            word = ' '.join(str(raw_word).split()).strip('，,、;；。 ')
            # 允许 C、R 等单字符英文技术名；单字符中文仍然没有足够的
            # 识别提示价值，避免浪费 Whisper 的提示长度。
            if (
                not word
                or len(word) > 40
                or (len(word) < 2 and not re.fullmatch(r'[A-Za-z0-9]', word))
            ):
                continue
            key = word.casefold()
            if key in seen:
                continue
            extra = len(word) + (1 if result else 0)
            if len(result) >= cls.MAX_HOTWORDS or used_chars + extra > cls.MAX_HOTWORD_CHARS:
                break
            seen.add(key)
            result.append(word)
            used_chars += extra
        return result
