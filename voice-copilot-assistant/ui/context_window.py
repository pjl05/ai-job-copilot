"""本次面试的简历、岗位背景和 AI 预分析确认窗口。"""

import re
import threading
from collections.abc import Callable

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
)

from config import config
from core.interview_context import InterviewContext


AnalyzeCallback = Callable[[str, str], tuple[str, list[str]]]


class ContextWindow(QDialog):
    """先分析再确认；确认新背景时自动开始一场全新的会话。"""

    sig_analysis_finished = pyqtSignal(bool, str, object, str)

    def __init__(
        self,
        context: InterviewContext,
        analyze_callback: AnalyzeCallback,
        first_run: bool = False,
    ):
        super().__init__()
        self.context = context
        self._analyze_callback = analyze_callback
        self._analyzing = False
        self._analysis_input: tuple[str, str] | None = None
        self._analysis_result: tuple[str, list[str]] | None = None
        self._loaded_saved_draft = False

        self.setWindowTitle('配置本次面试背景')
        self.setMinimumSize(660, 680)
        self.resize(760, 780)

        layout = QVBoxLayout(self)

        intro = QLabel(
            '第一步填写简历与岗位信息并点击“AI 分析背景”；第二步检查分析结果后，'
            '点击“确认使用该背景”。确认后会开始一场全新的临时会话，上一场面试的'
            '背景和问答记忆会被清除；最近一次确认的背景会保存在本机，方便下次使用。'
            '为了让回答真正像你，请尽量写清“我做了什么”和可核实的结果，不要只粘贴项目介绍。'
        )
        intro.setWordWrap(True)
        intro.setStyleSheet('color: #666;')
        layout.addWidget(intro)

        layout.addWidget(QLabel('个人简历文本：'))
        self.resume_edit = QPlainTextEdit()
        self.resume_edit.setPlaceholderText(
            '粘贴个人简介、教育/工作时间线、项目名称、本人职责、具体行动、'
            '使用的技术、可核实的量化结果、优势和真实求职动机。自我介绍会优先使用这些信息……'
        )
        layout.addWidget(self.resume_edit, 2)

        layout.addWidget(QLabel('面试公司与岗位信息：'))
        self.job_edit = QPlainTextEdit()
        self.job_edit.setPlaceholderText(
            '粘贴公司介绍、岗位名称、岗位职责、任职要求等信息……'
        )
        layout.addWidget(self.job_edit, 2)

        self.analysis_status = QLabel('填写或修改内容后，需要重新进行 AI 分析。')
        self.analysis_status.setWordWrap(True)
        self.analysis_status.setStyleSheet('color: #666;')
        layout.addWidget(self.analysis_status)

        self.analysis_preview = QPlainTextEdit()
        self.analysis_preview.setReadOnly(True)
        self.analysis_preview.setPlaceholderText(
            'AI 会在这里生成候选人画像、可引用的真实证据、自我介绍和信息缺口。'
        )
        layout.addWidget(self.analysis_preview, 1)

        hotwords_label = QLabel(
            '语音识别专有词（请检查；把容易听错的技术词、项目名和缩写填在这里）：'
        )
        layout.addWidget(hotwords_label)
        self.hotwords_edit = QPlainTextEdit()
        self.hotwords_edit.setMaximumHeight(90)
        self.hotwords_edit.setPlaceholderText(
            '例如：Kubernetes、Spring Boot、JVM、SQL、事务传播、索引失效、项目英文名；可用逗号、顿号或换行分隔'
        )
        layout.addWidget(self.hotwords_edit)

        resume_text, job_text = context.snapshot()
        analysis_text, hotwords = context.analysis_snapshot()
        if not context.has_content:
            draft = config.interview_draft
            if isinstance(draft, dict):
                saved_resume = draft.get('resume_text', '')
                saved_job = draft.get('job_text', '')
                saved_analysis = draft.get('analysis_text', '')
                resume_text = saved_resume if isinstance(saved_resume, str) else ''
                job_text = saved_job if isinstance(saved_job, str) else ''
                analysis_text = (
                    saved_analysis if isinstance(saved_analysis, str) else ''
                )
                raw_hotwords = draft.get('hotwords', [])
                hotwords = (
                    [str(item) for item in raw_hotwords]
                    if isinstance(raw_hotwords, list)
                    else []
                )
                self._loaded_saved_draft = bool(
                    resume_text or job_text or analysis_text
                )
        self.resume_edit.setPlainText(resume_text)
        self.job_edit.setPlainText(job_text)

        button_row = QHBoxLayout()
        self.clear_button = QPushButton('清空输入')
        self.forget_button = QPushButton('删除已保存背景')
        self.cancel_button = QPushButton('稍后配置' if first_run else '取消')
        self.analyze_button = QPushButton('AI 分析背景')
        self.confirm_button = QPushButton('确认使用该背景')
        self.confirm_button.setEnabled(False)
        self.confirm_button.setStyleSheet(
            'background-color: #2563eb; color: white; padding: 6px 18px; '
            'border-radius: 4px;'
        )

        button_row.addWidget(self.clear_button)
        button_row.addWidget(self.forget_button)
        button_row.addStretch()
        button_row.addWidget(self.cancel_button)
        button_row.addWidget(self.analyze_button)
        button_row.addWidget(self.confirm_button)
        layout.addLayout(button_row)

        self.clear_button.clicked.connect(self._clear_inputs)
        self.forget_button.clicked.connect(self._delete_saved_background)
        self.cancel_button.clicked.connect(self.reject)
        self.analyze_button.clicked.connect(self._start_analysis)
        self.confirm_button.clicked.connect(self._confirm_background)
        self.resume_edit.textChanged.connect(self._invalidate_analysis)
        self.job_edit.textChanged.connect(self._invalidate_analysis)
        self.sig_analysis_finished.connect(self._finish_analysis)

        if analysis_text:
            self._analysis_input = (resume_text, job_text)
            self._analysis_result = (analysis_text, hotwords)
            self._show_analysis(analysis_text, hotwords)
            self.confirm_button.setEnabled(True)
            status_prefix = '已载入上次保存的背景。' if self._loaded_saved_draft else ''
            self.analysis_status.setText(
                f'{status_prefix}当前背景已经完成 AI 分析，可以直接确认使用。'
            )
            self.analysis_status.setStyleSheet('color: #059669;')
        elif self._loaded_saved_draft:
            self.analysis_status.setText(
                '已载入上次保存的背景；内容没有可复用的分析结果，请重新进行 AI 分析。'
            )
        self._sync_analyze_button()

    def _clear_inputs(self):
        self.resume_edit.clear()
        self.job_edit.clear()

    def _delete_saved_background(self):
        """明确删除跨重启草稿，同时清除当前会话背景。"""
        config.interview_draft.clear()
        config.interview_draft.update({
            'resume_text': '',
            'job_text': '',
            'analysis_text': '',
            'hotwords': [],
        })
        config.save()
        self.context.clear()
        self._clear_inputs()
        self._analysis_input = None
        self._analysis_result = None
        self.analysis_preview.clear()
        self.hotwords_edit.clear()
        self.confirm_button.setEnabled(False)
        self.analysis_status.setText('已删除本机保存的面试背景。')
        self.analysis_status.setStyleSheet('color: #059669;')

    def _invalidate_analysis(self):
        if self._analyzing:
            return
        self._analysis_input = None
        self._analysis_result = None
        self.analysis_preview.clear()
        self.hotwords_edit.clear()
        self.confirm_button.setEnabled(False)
        self.analysis_status.setText('内容已修改，需要重新进行 AI 分析。')
        self.analysis_status.setStyleSheet('color: #666;')
        self._sync_analyze_button()

    def _sync_analyze_button(self):
        has_input = bool(
            self.resume_edit.toPlainText().strip()
            or self.job_edit.toPlainText().strip()
        )
        self.analyze_button.setEnabled(has_input and not self._analyzing)

    def _set_inputs_enabled(self, enabled: bool):
        self.resume_edit.setEnabled(enabled)
        self.job_edit.setEnabled(enabled)
        self.hotwords_edit.setEnabled(enabled)
        self.clear_button.setEnabled(enabled)
        self.forget_button.setEnabled(enabled)
        self.cancel_button.setEnabled(enabled)

    def _start_analysis(self):
        if self._analyzing:
            return
        resume_text = self.resume_edit.toPlainText().strip()
        job_text = self.job_edit.toPlainText().strip()
        if not resume_text and not job_text:
            self.analysis_status.setText('请先填写简历或岗位信息。')
            self.analysis_status.setStyleSheet('color: #dc2626;')
            return

        self._analyzing = True
        self._analysis_input = (resume_text, job_text)
        self._analysis_result = None
        self.analysis_preview.clear()
        self.analysis_status.setText('AI 正在分析背景并提取语音识别专有词，请稍候……')
        self.analysis_status.setStyleSheet('color: #2563eb;')
        self._set_inputs_enabled(False)
        self.analyze_button.setEnabled(False)
        self.confirm_button.setEnabled(False)

        threading.Thread(
            target=self._analysis_worker,
            args=(resume_text, job_text),
            name='background-analysis',
            daemon=True,
        ).start()

    def _analysis_worker(self, resume_text: str, job_text: str):
        try:
            summary, hotwords = self._analyze_callback(resume_text, job_text)
            self.sig_analysis_finished.emit(True, summary, hotwords, '')
        except Exception as exc:
            self.sig_analysis_finished.emit(False, '', [], str(exc))

    def _finish_analysis(
        self,
        success: bool,
        summary: str,
        hotwords: object,
        error: str,
    ):
        self._analyzing = False
        self._set_inputs_enabled(True)
        self._sync_analyze_button()

        if not success:
            self._analysis_result = None
            self.confirm_button.setEnabled(False)
            self.analysis_status.setText(f'AI 分析失败：{error or "未知错误"}。请重试。')
            self.analysis_status.setStyleSheet('color: #dc2626;')
            return

        normalized_hotwords = (
            [str(word) for word in hotwords]
            if isinstance(hotwords, list)
            else []
        )
        self._analysis_result = (summary, normalized_hotwords)
        self._show_analysis(summary, normalized_hotwords)
        self.confirm_button.setEnabled(True)
        self.confirm_button.setDefault(True)
        self.analysis_status.setText('分析完成。请检查结果，然后确认使用该背景。')
        self.analysis_status.setStyleSheet('color: #059669;')

    def _show_analysis(self, summary: str, hotwords: list[str]):
        self.analysis_preview.setPlainText(f'【背景摘要】\n{summary.strip()}')
        self.hotwords_edit.setPlainText('、'.join(hotwords))

    def _edited_hotwords(self) -> list[str]:
        return [
            word.strip()
            for word in re.split(
                r'[,，、;；\n]+',
                self.hotwords_edit.toPlainText(),
            )
            if word.strip()
        ]

    def _confirm_background(self):
        if self._analysis_input is None or self._analysis_result is None:
            return
        current_input = (
            self.resume_edit.toPlainText().strip(),
            self.job_edit.toPlainText().strip(),
        )
        if current_input != self._analysis_input:
            self._invalidate_analysis()
            return

        summary, _analyzed_hotwords = self._analysis_result
        hotwords = self._edited_hotwords()
        self.context.replace(
            current_input[0],
            current_input[1],
            summary,
            hotwords,
        )
        config.interview_draft.clear()
        config.interview_draft.update({
            'resume_text': current_input[0],
            'job_text': current_input[1],
            'analysis_text': summary,
            'hotwords': list(hotwords),
        })
        config.save()
        self.accept()

    def reject(self):
        if self._analyzing:
            self.analysis_status.setText('AI 分析进行中，完成后才能关闭此窗口。')
            return
        super().reject()
