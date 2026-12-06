"""首次启动引导弹窗：支持平台激活码或切换自定义 OpenAI 兼容模型。"""

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QApplication,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
)

from licensing import activate


class LicenseDialog(QDialog):
    def __init__(self, initial_message: str = ''):
        super().__init__()
        self.use_custom_mode = False
        self.setWindowTitle('配置 AI 服务 - face-assistant')
        self.setFixedWidth(480)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)

        layout = QVBoxLayout(self)
        title = QLabel('欢迎使用 face-assistant')
        title.setStyleSheet('font-size: 18px; font-weight: 600;')
        layout.addWidget(title)

        description = QLabel(
            '请选择一种 AI 服务方式开始使用：\n'
            '1. 输入激活码（平台免配置模式），无需自行申请 API Key；\n'
            '2. 使用自定义 AI 模型（OpenAI 兼容接口，如 DeepSeek / OpenAI / 通义千问 / Kimi / 硅基流动）。'
        )
        description.setWordWrap(True)
        description.setStyleSheet('color: #555; margin-bottom: 8px;')
        layout.addWidget(description)

        code_label = QLabel('平台激活码：')
        code_label.setStyleSheet('font-weight: 500;')
        layout.addWidget(code_label)

        self.code_edit = QLineEdit()
        self.code_edit.setPlaceholderText('FACE-XXXX-XXXX-XXXX-XXXX')
        self.code_edit.setClearButtonEnabled(True)
        layout.addWidget(self.code_edit)

        self.status_label = QLabel(initial_message)
        self.status_label.setWordWrap(True)
        self.status_label.setStyleSheet('color: #b45309; min-height: 20px;')
        layout.addWidget(self.status_label)

        activate_row = QHBoxLayout()
        activate_row.addStretch()
        self.activate_button = QPushButton('激活（平台免配置模式）')
        self.activate_button.setDefault(True)
        self.activate_button.setStyleSheet(
            'background-color: #2563eb; color: white; padding: 6px 16px; border-radius: 4px;'
        )
        activate_row.addWidget(self.activate_button)
        layout.addLayout(activate_row)

        divider = QFrame()
        divider.setFrameShape(QFrame.Shape.HLine)
        divider.setFrameShadow(QFrame.Shadow.Sunken)
        layout.addWidget(divider)

        bottom_row = QHBoxLayout()
        self.custom_model_button = QPushButton('使用自定义 AI 模型（OpenAI 兼容）')
        self.custom_model_button.setStyleSheet('padding: 6px 12px;')
        self.quit_button = QPushButton('退出')
        bottom_row.addWidget(self.custom_model_button)
        bottom_row.addStretch()
        bottom_row.addWidget(self.quit_button)
        layout.addLayout(bottom_row)

        self.quit_button.clicked.connect(self.reject)
        self.activate_button.clicked.connect(self._activate)
        self.custom_model_button.clicked.connect(self._choose_custom_mode)
        self.code_edit.returnPressed.connect(self._activate)
        self.code_edit.setFocus()

    def _choose_custom_mode(self):
        self.use_custom_mode = True
        self.accept()

    def _activate(self):
        self.use_custom_mode = False
        self.activate_button.setEnabled(False)
        self.custom_model_button.setEnabled(False)
        self.status_label.setStyleSheet('color: #666; min-height: 20px;')
        self.status_label.setText('正在连接服务器…')
        QApplication.processEvents()
        result = activate(self.code_edit.text())
        if result.ok:
            self.status_label.setStyleSheet('color: #059669; min-height: 20px;')
            self.status_label.setText(result.message)
            self.accept()
            return
        self.status_label.setStyleSheet('color: #dc2626; min-height: 20px;')
        self.status_label.setText(result.message)
        self.activate_button.setEnabled(True)
        self.custom_model_button.setEnabled(True)
