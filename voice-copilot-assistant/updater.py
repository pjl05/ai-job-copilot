"""PyQt 应用自动更新控制器。"""

from __future__ import annotations

import subprocess
import sys
import threading
from pathlib import Path
from urllib.parse import urlparse

from PyQt6.QtCore import QObject, QThread, QTimer, Qt, pyqtSignal, pyqtSlot
from PyQt6.QtWidgets import QMessageBox, QProgressDialog

from paths import is_frozen, updates_dir
from release_config import UPDATE_MANIFEST_URL, UPDATE_PUBLIC_KEY
from update_support import (
    AppUpdate,
    DownloadCancelled,
    download_artifact,
    fetch_json,
    is_newer_version,
    parse_app_manifest,
)
from version import APP_VERSION


class _CheckWorker(QObject):
    completed = pyqtSignal(object, bool)
    failed = pyqtSignal(str, bool)

    def __init__(self, manual: bool):
        super().__init__()
        self.manual = manual

    @pyqtSlot()
    def run(self):
        try:
            update = parse_app_manifest(fetch_json(UPDATE_MANIFEST_URL))
            self.completed.emit(
                update if is_newer_version(update.version, APP_VERSION) else None,
                self.manual,
            )
        except Exception as exc:
            self.failed.emit(str(exc), self.manual)


class _DownloadWorker(QObject):
    progress = pyqtSignal(int, int)
    completed = pyqtSignal(str)
    failed = pyqtSignal(str, bool)

    def __init__(self, update: AppUpdate, destination: Path, cancel_event: threading.Event):
        super().__init__()
        self.update = update
        self.destination = destination
        self.cancel_event = cancel_event

    @pyqtSlot()
    def run(self):
        try:
            path = download_artifact(
                self.update.artifact,
                self.destination,
                UPDATE_PUBLIC_KEY,
                progress=lambda current, total: self.progress.emit(current, total),
                cancelled=self.cancel_event.is_set,
            )
            self.completed.emit(str(path))
        except DownloadCancelled:
            self.failed.emit('更新下载已取消。', True)
        except Exception as exc:
            self.failed.emit(str(exc), False)


class UpdateController(QObject):
    """负责启动静默检查、手动检查、下载、验签和启动安装器。"""

    def __init__(self, app, quit_callback):
        super().__init__()
        self.app = app
        self.quit_callback = quit_callback
        self._busy = False
        self._check_thread: QThread | None = None
        self._check_worker: QObject | None = None
        self._download_thread: QThread | None = None
        self._download_worker: QObject | None = None
        self._progress_dialog: QProgressDialog | None = None
        self._cancel_event: threading.Event | None = None

    def schedule_startup_check(self):
        self._cleanup_previous_downloads()
        if sys.platform == 'win32' and is_frozen() and UPDATE_PUBLIC_KEY:
            QTimer.singleShot(3000, lambda: self.check_for_updates(manual=False))

    @staticmethod
    def _cleanup_previous_downloads():
        """新版成功启动后清理旧安装器，避免更新缓存持续占用磁盘。"""
        directory = updates_dir()
        if not directory.exists():
            return
        for pattern in ('FaceAssistant_*_x64-setup.exe', '*.exe.part'):
            for path in directory.glob(pattern):
                try:
                    path.unlink()
                except OSError:
                    # 新版可能由仍未退出的安装器启动；Windows 锁定时留到
                    # 下一次启动再清理即可。
                    pass

    def check_manually(self):
        self.check_for_updates(manual=True)

    def check_for_updates(self, manual: bool):
        if self._busy:
            if manual:
                QMessageBox.information(None, '检查更新', '正在检查或下载更新，请稍候。')
            return
        if not UPDATE_PUBLIC_KEY:
            if manual:
                QMessageBox.warning(
                    None,
                    '检查更新',
                    '当前程序不是带更新公钥的正式构建，自动更新不可用。',
                )
            return

        self._busy = True
        thread = QThread(self)
        worker = _CheckWorker(manual)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.completed.connect(self._check_completed)
        worker.failed.connect(self._check_failed)
        worker.completed.connect(thread.quit)
        worker.failed.connect(thread.quit)
        worker.completed.connect(worker.deleteLater)
        worker.failed.connect(worker.deleteLater)
        thread.finished.connect(self._release_check_thread)
        thread.finished.connect(thread.deleteLater)
        self._check_thread = thread
        self._check_worker = worker
        thread.start()

    def _check_completed(self, update: AppUpdate | None, manual: bool):
        self._busy = False
        if update is None:
            print(f'[更新] 当前版本 {APP_VERSION} 已是最新版本')
            if manual:
                QMessageBox.information(
                    None,
                    '检查更新',
                    f'当前版本 {APP_VERSION} 已是最新版本。',
                )
            return

        answer = QMessageBox.question(
            None,
            'face-assistant 更新',
            f'发现新版本 {update.version}（当前版本 {APP_VERSION}）。\n\n'
            f'{update.notes}\n\n是否立即下载并安装？安装时程序会自动退出。',
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self._download(update)

    def _check_failed(self, message: str, manual: bool):
        self._busy = False
        print(f'[更新] 检查失败: {message}')
        if manual:
            QMessageBox.critical(None, '检查更新失败', message)

    def _download(self, update: AppUpdate):
        filename = Path(urlparse(update.artifact.url).path).name
        if not filename.lower().endswith('.exe') or Path(filename).name != filename:
            QMessageBox.critical(None, '更新失败', '更新清单中的安装包文件名无效。')
            return

        self._busy = True
        destination = updates_dir() / filename
        cancel_event = threading.Event()
        dialog = QProgressDialog('正在下载更新...', '取消', 0, 1000)
        dialog.setWindowTitle('face-assistant 更新')
        dialog.setWindowModality(Qt.WindowModality.ApplicationModal)
        dialog.setMinimumDuration(0)
        dialog.setAutoClose(False)
        dialog.setAutoReset(False)
        dialog.setValue(0)
        dialog.canceled.connect(cancel_event.set)

        thread = QThread(self)
        worker = _DownloadWorker(update, destination, cancel_event)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.progress.connect(self._download_progress)
        worker.completed.connect(self._download_completed)
        worker.failed.connect(self._download_failed)
        worker.completed.connect(thread.quit)
        worker.failed.connect(thread.quit)
        worker.completed.connect(worker.deleteLater)
        worker.failed.connect(worker.deleteLater)
        thread.finished.connect(self._release_download_thread)
        thread.finished.connect(thread.deleteLater)

        self._download_thread = thread
        self._download_worker = worker
        self._progress_dialog = dialog
        self._cancel_event = cancel_event
        thread.start()
        dialog.show()

    def _download_progress(self, current: int, total: int):
        dialog = self._progress_dialog
        if dialog is None:
            return
        if total <= 0:
            dialog.setRange(0, 0)
            return
        dialog.setRange(0, 1000)
        dialog.setValue(min(1000, int(current * 1000 / total)))
        dialog.setLabelText(
            f'正在下载更新...\n{current / 1024 / 1024:.1f} MB / '
            f'{total / 1024 / 1024:.1f} MB'
        )

    def _download_completed(self, installer_path: str):
        self._busy = False
        if self._progress_dialog is not None:
            self._progress_dialog.close()
        if sys.platform != 'win32':
            QMessageBox.warning(None, '更新已下载', f'安装包已保存到：\n{installer_path}')
            return
        try:
            subprocess.Popen(
                [
                    installer_path,
                    '/SILENT',
                    '/SP-',
                    '/CLOSEAPPLICATIONS',
                    '/NORESTARTAPPLICATIONS',
                ],
                close_fds=True,
            )
        except Exception as exc:
            QMessageBox.critical(None, '更新失败', f'无法启动安装程序：{exc}')
            return
        print(f'[更新] 安装包已验证，正在退出并安装: {installer_path}')
        QTimer.singleShot(200, self.quit_callback)

    def _download_failed(self, message: str, cancelled: bool):
        self._busy = False
        if self._progress_dialog is not None:
            self._progress_dialog.close()
        if not cancelled:
            QMessageBox.critical(None, '更新失败', message)

    def _release_check_thread(self):
        self._check_thread = None
        self._check_worker = None

    def _release_download_thread(self):
        self._download_thread = None
        self._download_worker = None
        self._progress_dialog = None
        self._cancel_event = None
