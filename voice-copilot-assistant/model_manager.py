"""首次运行时从 OSS 安全下载并安装外置 Whisper 模型。"""

from __future__ import annotations

import threading
from pathlib import Path

from PyQt6.QtCore import QObject, QThread, Qt, pyqtSignal, pyqtSlot
from PyQt6.QtWidgets import QMessageBox, QProgressDialog, QWidget

from paths import is_frozen, model_storage_dir, resource_dir, updates_dir
from release_config import (
    MODEL_MANIFEST_URL,
    REQUIRED_MODEL_VERSION,
    UPDATE_PUBLIC_KEY,
)
from update_support import (
    DownloadCancelled,
    download_artifact,
    fetch_json,
    install_model_archive,
    parse_model_manifest,
)


def model_is_available(model_name: str = 'small') -> bool:
    installed = model_storage_dir(model_name)
    if (installed / 'model.bin').is_file():
        marker = installed / '.model-version'
        try:
            if marker.is_file() and marker.read_text(encoding='utf-8').strip() == REQUIRED_MODEL_VERSION:
                return True
        except OSError:
            pass

    # 项目内模型是开发便利项，不参与正式版模型版本管理。
    if not is_frozen():
        return (resource_dir() / 'models' / model_name / 'model.bin').is_file()
    return False


class _ModelDownloadWorker(QObject):
    status = pyqtSignal(str)
    progress = pyqtSignal(int, int)
    completed = pyqtSignal(str)
    failed = pyqtSignal(str, bool)

    def __init__(self, model_name: str, cancel_event: threading.Event):
        super().__init__()
        self.model_name = model_name
        self.cancel_event = cancel_event

    @pyqtSlot()
    def run(self):
        archive: Path | None = None
        try:
            self.status.emit('正在获取语音模型信息...')
            release = parse_model_manifest(
                fetch_json(MODEL_MANIFEST_URL),
                expected_model=self.model_name,
            )
            if release.version != REQUIRED_MODEL_VERSION:
                raise RuntimeError(
                    '服务器模型版本与当前程序要求不一致：'
                    f'程序要求 {REQUIRED_MODEL_VERSION}，服务器提供 {release.version}'
                )
            archive = updates_dir() / f'{release.model}-{release.version}.zip'
            self.status.emit('正在下载语音识别模型...')
            download_artifact(
                release.artifact,
                archive,
                UPDATE_PUBLIC_KEY,
                progress=lambda current, total: self.progress.emit(current, total),
                cancelled=self.cancel_event.is_set,
            )
            if self.cancel_event.is_set():
                raise DownloadCancelled('下载已取消')
            self.status.emit('正在校验并安装语音模型...')
            install_model_archive(
                archive,
                model_storage_dir(self.model_name),
                release.version,
            )
            archive.unlink(missing_ok=True)
            self.completed.emit(release.version)
        except DownloadCancelled:
            if archive is not None:
                archive.unlink(missing_ok=True)
            self.failed.emit('模型下载已取消。', True)
        except Exception as exc:
            if archive is not None:
                archive.unlink(missing_ok=True)
            self.failed.emit(str(exc), False)


class _ModelProgressDialog(QProgressDialog):
    def __init__(self, parent: QWidget | None = None):
        super().__init__('正在准备下载...', '取消', 0, 1000, parent)
        self.ok = False
        self.was_cancelled = False
        self.error_message = ''

    @pyqtSlot(int, int)
    def update_download_progress(self, current: int, total: int):
        if total <= 0:
            self.setRange(0, 0)
            return
        self.setRange(0, 1000)
        self.setValue(min(1000, int(current * 1000 / total)))
        self.setLabelText(
            f'正在下载语音识别模型...\n{current / 1024 / 1024:.1f} MB / '
            f'{total / 1024 / 1024:.1f} MB'
        )

    @pyqtSlot(str)
    def download_completed(self, version: str):
        self.ok = True
        self.setLabelText(f'模型 {version} 安装完成。')
        self.accept()

    @pyqtSlot(str, bool)
    def download_failed(self, message: str, cancelled: bool):
        self.was_cancelled = cancelled
        self.error_message = message
        self.reject()


def ensure_model_available(parent: QWidget | None = None, model_name: str = 'small') -> bool:
    """确保模型就绪；缺失时显示一次带进度的签名下载流程。"""
    if model_is_available(model_name):
        return True

    if not UPDATE_PUBLIC_KEY:
        QMessageBox.critical(
            parent,
            '缺少语音模型',
            '没有找到语音模型，并且当前程序不是带更新公钥的正式构建。\n\n'
            '开发环境请运行 python download_model.py 一键下载，或将模型放入项目的 '
            'models\\small；正式版本请使用 build-update.ps1 构建。',
        )
        return False

    installed = model_storage_dir(model_name) / 'model.bin'
    reason = '更新' if installed.is_file() else '下载'
    answer = QMessageBox.question(
        parent,
        f'{reason}语音识别模型',
        f'当前程序需要语音模型 {REQUIRED_MODEL_VERSION}，需要从服务器{reason}模型。'
        '同一模型版本只下载一次，普通程序更新不会重复下载。\n\n'
        f'是否现在{reason}？',
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.Yes,
    )
    if answer != QMessageBox.StandardButton.Yes:
        return False

    dialog = _ModelProgressDialog(parent)
    dialog.setWindowTitle('face-assistant 模型下载')
    dialog.setWindowModality(Qt.WindowModality.ApplicationModal)
    dialog.setMinimumDuration(0)
    dialog.setAutoClose(False)
    dialog.setAutoReset(False)
    dialog.setValue(0)

    cancel_event = threading.Event()
    thread = QThread()
    worker = _ModelDownloadWorker(model_name, cancel_event)
    worker.moveToThread(thread)
    thread.started.connect(worker.run)

    worker.status.connect(dialog.setLabelText)
    worker.progress.connect(dialog.update_download_progress)
    worker.completed.connect(dialog.download_completed)
    worker.completed.connect(thread.quit)
    worker.failed.connect(dialog.download_failed)
    worker.failed.connect(thread.quit)
    worker.completed.connect(worker.deleteLater)
    worker.failed.connect(worker.deleteLater)
    dialog.canceled.connect(cancel_event.set)

    thread.start()
    dialog.exec()
    if not dialog.ok:
        cancel_event.set()
    thread.quit()
    thread.wait(35000)

    if not dialog.ok and not dialog.was_cancelled:
        QMessageBox.critical(
            parent,
            '模型下载失败',
            f"{dialog.error_message or '模型下载未完成。'}\n\n请检查网络后重新启动程序。",
        )
    return dialog.ok
