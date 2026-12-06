"""face-assistant - 入口。

首次启动：引导配置自定义 AI 模型或激活平台 AI 使用权限，并调整显示效果。
运行中：托盘图标提供 面试背景 / 设置 / 开始-停止监听 / 退出程序。
"""

import sys

from PyQt6.QtWidgets import QApplication, QSystemTrayIcon, QMenu, QDialog
from PyQt6.QtGui import QIcon, QAction, QPixmap, QPainter, QColor
from PyQt6.QtCore import Qt

from config import config
from paths import log_path
from version import APP_VERSION
from core.interview_context import InterviewContext
from core.pipeline import Pipeline
from ui.context_window import ContextWindow
from ui.hotkey import GlobalHotkey
from ui.license_dialog import LicenseDialog
from ui.overlay import OverlayWindow
from ui.settings_window import SettingsWindow
from ui.status_dot import StatusDot


def _setup_logging():
    """windowed 打包后 sys.stdout 为 None，将日志同时写入文件。"""
    path = log_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    log_file = open(path, 'a', encoding='utf-8')
    original = sys.stdout

    class _Tee:
        def write(self, msg):
            try:
                if original is not None:
                    original.write(msg)
            except Exception:
                pass
            log_file.write(msg)
            log_file.flush()

        def flush(self):
            try:
                if original is not None:
                    original.flush()
            except Exception:
                pass
            log_file.flush()

    sys.stdout = _Tee()
    sys.stderr = sys.stdout
    print('\n' + '=' * 50)
    print('face-assistant 启动')
    print('=' * 50)


def _create_tray_icon() -> QIcon:
    """动态生成麦克风托盘图标。"""
    pixmap = QPixmap(64, 64)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    painter.setBrush(QColor(37, 99, 235))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawRoundedRect(24, 10, 16, 28, 8, 8)

    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(QColor(37, 99, 235))
    painter.drawArc(16, 28, 32, 20, 0, 180 * 16)

    painter.setBrush(QColor(37, 99, 235))
    painter.drawRect(30, 48, 4, 6)
    painter.drawRect(22, 54, 20, 4)

    painter.end()
    return QIcon(pixmap)


class TrayController:
    """系统托盘：背景 / 设置 / 开始-停止监听 / 退出程序。"""

    def __init__(self, app: QApplication, pipeline: Pipeline, overlay: OverlayWindow,
                 status_dot: StatusDot, interview_context: InterviewContext):
        self.app = app
        self.pipeline = pipeline
        self.overlay = overlay
        self.status_dot = status_dot
        self.interview_context = interview_context
        # 应用启动后默认不监听，由用户主动开启。
        self.paused = True
        self._settings_open = False
        self.tray = QSystemTrayIcon()
        self.tray.setIcon(_create_tray_icon())
        self.tray.setToolTip('face-assistant（监听已停止）')

        # 必须长期持有菜单和 QAction；只用局部变量可能被 Python 回收，
        # 导致打包版本的右键菜单项消失。
        self.menu = QMenu()
        self.context_action = QAction('配置/更换面试背景...')
        self.context_action.triggered.connect(self.open_context)
        self.menu.addAction(self.context_action)

        self.settings_action = QAction('设置...')
        self.settings_action.triggered.connect(self.open_settings)
        self.menu.addAction(self.settings_action)

        self.update_action = QAction('检查更新...')
        self.menu.addAction(self.update_action)

        self.toggle_action = QAction('开始监听')
        self.toggle_action.triggered.connect(self.toggle_listening)
        self.menu.addAction(self.toggle_action)

        self.end_session_action = QAction('结束本次面试并清除记忆')
        self.end_session_action.triggered.connect(self.end_interview_session)
        self.menu.addAction(self.end_session_action)

        self.menu.addSeparator()
        self.quit_action = QAction('退出程序')
        self.quit_action.triggered.connect(self.quit_app)
        self.menu.addAction(self.quit_action)

        self.tray.setContextMenu(self.menu)
        self.tray.show()
        self.overlay.sig_capture_protection_failed.connect(
            self._show_capture_protection_error
        )

    def _show_capture_protection_error(self, message: str):
        """捕获排除失败时明确告警；回答窗口已经按 fail-closed 隐藏。"""
        self.tray.showMessage(
            'face-assistant 隐私保护失败',
            f'回答已停止显示，避免被屏幕共享捕获。\n{message}',
            QSystemTrayIcon.MessageIcon.Critical,
            8000,
        )

    def open_settings(self):
        """打开设置：先暂停监听（避免真实回答抢占预览），关闭后恢复。"""
        if self._settings_open:
            return
        self._settings_open = True
        self.pipeline.cancel_pending()
        was_paused = self.paused
        if not was_paused:
            self.pipeline.stop(submit=False)
        try:
            dlg = SettingsWindow(self.overlay, first_run=False)
            dlg.exec()
        finally:
            if not was_paused:
                self.pipeline.start()
            self._settings_open = False

    def open_context(self):
        """暂停监听并整体替换本次运行使用的面试背景。"""
        if self._settings_open:
            return
        self._settings_open = True
        self.pipeline.cancel_pending()
        was_paused = self.paused
        if not was_paused:
            self.pipeline.stop(submit=False)
        try:
            ContextWindow(
                self.interview_context,
                self.pipeline.llm.analyze_background,
            ).exec()
        finally:
            if not was_paused:
                self.pipeline.start()
            self._settings_open = False

    def toggle_listening(self):
        if self._settings_open:
            return
        self.paused = not self.paused
        if self.paused:
            self.pipeline.stop(submit=True)
            self.toggle_action.setText('开始监听')
            self.tray.setToolTip('face-assistant（监听已停止）')
            self.status_dot.flash(listening=False)
        else:
            self.pipeline.start()
            self.toggle_action.setText('停止监听并回答')
            self.tray.setToolTip('face-assistant（正在采集问题）')
            self.status_dot.flash(listening=True)

    def end_interview_session(self):
        """停止监听并清除本场面试的背景、AI 分析和问答记忆。"""
        if self._settings_open:
            return
        self.pipeline.stop(submit=False)
        self.pipeline.cancel_pending()
        self.paused = True
        self.interview_context.clear()
        self.overlay.hide_now()
        self.toggle_action.setText('开始监听')
        self.tray.setToolTip('face-assistant（本次面试已结束）')
        self.status_dot.flash(listening=False)
        self.tray.showMessage(
            'face-assistant',
            '本次会话和问答记忆已清除；最近一次背景草稿仍保存在本机。',
            QSystemTrayIcon.MessageIcon.Information,
            5000,
        )

    def quit_app(self):
        """彻底停止后台功能并退出整个应用。"""
        self.pipeline.shutdown()
        self.interview_context.clear()
        self.overlay.hide_now()
        self.status_dot.hide()
        self.tray.hide()
        self.app.quit()


def _ensure_ai_configured(overlay: OverlayWindow) -> bool:
    """确保至少一种 AI 模式（自定义模型或平台激活）已配置可用。"""
    if config.api_mode == 'personal' and config.has_api_access:
        return True

    if config.api_mode == 'platform':
        from licensing import verify_saved_license
        license_result = verify_saved_license()
        if license_result.ok and config.has_api_access:
            return True
        prompt_message = (
            '请输入激活码以开通工具和 AI 功能，或切换为自定义 AI 模型。'
            if license_result.ok
            else (license_result.message or '请先完成平台激活或配置自定义 AI 模型。')
        )
    else:
        prompt_message = '首次使用请配置自定义 AI 模型，或输入平台激活码。'

    while True:
        license_dialog = LicenseDialog(prompt_message)
        if license_dialog.exec() != QDialog.DialogCode.Accepted:
            return False

        if license_dialog.use_custom_mode:
            settings_dlg = SettingsWindow(
                overlay,
                first_run=True,
                initial_api_mode='personal',
            )
            if (
                settings_dlg.exec() == QDialog.DialogCode.Accepted
                and config.has_api_access
            ):
                return True
            prompt_message = '自定义 AI 模型尚未配置完成，请重试或改用平台激活码。'
            continue

        if config.has_api_access:
            return True
        prompt_message = '激活未完成 AI 权限开通，请重试或切换为自定义 AI 模型。'


def main():
    _setup_logging()

    # Windows: 显式设置 AppUserModelID，否则任务栏显示 python.exe 默认图标
    if sys.platform == 'win32':
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
                'FaceHelper.VoiceAssistant.1')
        except Exception:
            pass

    app = QApplication(sys.argv)
    app.setApplicationName('face-assistant')
    app.setApplicationDisplayName('face-assistant')
    app.setApplicationVersion(APP_VERSION)
    app.setQuitOnLastWindowClosed(False)

    # 应用级图标：所有窗口（含设置面板）任务栏图标与托盘一致
    app_icon = _create_tray_icon()
    app.setWindowIcon(app_icon)

    overlay = OverlayWindow()

    # 若未配置自定义模型且未通过平台校验，则弹出引导让用户任选其一完成配置。
    if not _ensure_ai_configured(overlay):
        print('未完成 AI 服务配置或激活，退出。')
        sys.exit(0)

    # 正式安装包不再携带数百 MB 的 Whisper 模型。首次运行从 OSS 下载并
    # 验签，之后模型保存在用户数据目录，普通程序更新不会重复下载。
    from model_manager import ensure_model_available
    if not ensure_model_available():
        print('语音模型未准备完成，退出。')
        sys.exit(0)

    status_dot = StatusDot()
    interview_context = InterviewContext()
    pipeline = Pipeline(interview_context)
    # 用户填写面试背景时并行加载本地模型，降低第一次提问延迟。
    pipeline.preload_asr()

    # 流水线信号 -> 覆盖层
    pipeline.set_text.connect(overlay._on_set_text)
    pipeline.show_overlay.connect(overlay._on_show_normal)
    pipeline.hide_overlay.connect(overlay._on_hide)
    pipeline.log.connect(lambda msg: print(msg))

    # 每次启动都提供一次新的会话背景配置；取消可直接无背景使用。
    ContextWindow(
        interview_context,
        pipeline.llm.analyze_background,
        first_run=True,
    ).exec()

    # 默认保持停止状态；用户通过 Ctrl+Space 或托盘菜单主动开始监听。
    tray = TrayController(app, pipeline, overlay, status_dot, interview_context)

    from updater import UpdateController
    updater = UpdateController(app, tray.quit_app)
    tray.update_action.triggered.connect(updater.check_manually)
    updater.schedule_startup_check()

    # Windows 全局快捷键：Ctrl+Space 切换监听状态。
    hotkey = GlobalHotkey(tray.toggle_listening)
    if hotkey.register():
        print('[快捷键] Ctrl+Space 注册成功')
    elif sys.platform == 'win32':
        print('[快捷键] Ctrl+Space 注册失败，可能已被其他程序占用')
        tray.tray.showMessage(
            'face-assistant', 'Ctrl+Space 注册失败，可能已被其他程序占用',
            QSystemTrayIcon.MessageIcon.Warning, 3000,
        )

    app.aboutToQuit.connect(hotkey.unregister)
    app.aboutToQuit.connect(pipeline.shutdown)
    print(f'[应用] 当前版本 {APP_VERSION}')
    print('[Pipeline] 默认未开启监听；按 Ctrl+Space 开始采集，再按一次提交问题')
    status_dot.flash(listening=False)

    sys.exit(app.exec())


if __name__ == '__main__':
    main()
