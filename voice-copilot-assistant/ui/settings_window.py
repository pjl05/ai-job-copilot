"""设置窗口：API Key + 显示参数调整，改动实时预览到覆盖层。"""

import copy
import sys
import threading

from PyQt6.QtCore import Qt, QRectF, pyqtSignal
from PyQt6.QtGui import QColor, QPainter
from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QFormLayout, QHBoxLayout, QGroupBox,
    QLabel, QLineEdit, QSlider, QPushButton, QComboBox, QCheckBox,
    QColorDialog, QScrollArea, QWidget, QFrame, QApplication,
)

from config import config, validate_full_endpoint_url

PREVIEW_TEXT = (
    '我会先明确业务目标和当前瓶颈，再结合数据选择合适的解决方案。'
    '例如处理接口响应较慢的问题时，先通过日志和监控定位耗时环节，'
    '再检查数据库查询、缓存命中率和外部服务调用，逐项验证优化效果。'
    '实施后持续观察响应时间和错误率，并保留回滚方案。'
    '这段较长的示例用于预览回答的显示效果：拖动最大行宽滑块，'
    '可以看到每行长度和自动换行的变化。'
)
COMMON_TRANSPARENT_STYLE = {
    'font_color': [244, 245, 246],
    'opacity': 120,
    'outline_width': 0.5,
    'outline_color': [244, 245, 246],
}
CUSTOM_MODEL_PRESETS = [
    ('选择常用预设快速填充...', '', ''),
    ('DeepSeek (deepseek-chat)', 'https://api.deepseek.com/v1', 'deepseek-chat'),
    ('OpenAI (gpt-4o-mini)', 'https://api.openai.com/v1', 'gpt-4o-mini'),
    (
        '通义千问 Qwen (qwen-plus)',
        'https://dashscope.aliyuncs.com/compatible-mode/v1',
        'qwen-plus',
    ),
    (
        'Kimi / Moonshot (moonshot-v1-8k)',
        'https://api.moonshot.cn/v1',
        'moonshot-v1-8k',
    ),
    (
        '硅基流动 SiliconFlow (Qwen2.5-7B)',
        'https://api.siliconflow.cn/v1',
        'Qwen/Qwen2.5-7B-Instruct',
    ),
    ('+ 自定义模型（手动配置）', '', ''),
]


class WidthPreview(QWidget):
    """设置窗口内的行宽示意；实际换行信息由屏幕预览提供。"""

    def __init__(self):
        super().__init__()
        self._text = ''
        self._percent = 70
        self._alignment = 'center'
        self.setMinimumHeight(125)
        self.setToolTip('屏幕宽度的缩略示意；完整实际效果同时显示在屏幕上')

    def set_preview(self, text: str, percent: int, alignment: str):
        self._text = text
        self._percent = percent
        self._alignment = alignment
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        screen_rect = QRectF(1, 1, self.width() - 2, self.height() - 2)
        painter.setPen(QColor('#cbd5e1'))
        painter.setBrush(QColor('#f8fafc'))
        painter.drawRoundedRect(screen_rect, 5, 5)

        available_width = screen_rect.width() - 16
        box_width = available_width * self._percent / 100
        if self._alignment == 'left':
            x = screen_rect.left() + 8 + available_width * 0.05
        elif self._alignment == 'right':
            x = screen_rect.right() - 8 - available_width * 0.05 - box_width
        else:
            x = screen_rect.center().x() - box_width / 2
        box = QRectF(x, 12, box_width, self.height() - 24)
        painter.setPen(QColor('#2563eb'))
        painter.setBrush(QColor('#eff6ff'))
        painter.drawRect(box)

        # 示意图保留可读字号；真实屏幕的像素宽度和行数显示在下方。
        font = self.font()
        font.setPixelSize(12)
        painter.setFont(font)
        painter.setPen(QColor('#334155'))
        painter.setClipRect(box.adjusted(3, 3, -3, -3))
        alignments = {
            'left': Qt.AlignmentFlag.AlignLeft,
            'right': Qt.AlignmentFlag.AlignRight,
            'center': Qt.AlignmentFlag.AlignHCenter,
        }
        painter.drawText(
            box.adjusted(4, 4, -4, -4),
            int(Qt.TextFlag.TextWrapAnywhere | Qt.AlignmentFlag.AlignTop
                | alignments[self._alignment]),
            self._text,
        )
        painter.end()


class ColorButton(QPushButton):
    """点击弹出取色器、自身显示当前颜色的按钮。

    live_preview=True 时：拖动取色器中的颜色滑块会立即更新按钮和调用 on_change，
    与其他设置项一致；点击确定保留新颜色，点击取消则回滚到打开前的颜色。
    """

    def __init__(self, rgb: list[int], on_change, live_preview: bool = True):
        super().__init__()
        self._rgb = list(rgb)
        self._original_rgb = list(rgb)
        self._on_change = on_change
        self._live_preview = live_preview
        self.setFixedWidth(80)
        self.setFixedHeight(28)
        self._refresh()
        self.clicked.connect(self._pick)

    def _refresh(self):
        r, g, b = self._rgb
        # 深色/浅色文字自适应
        luminance = 0.299 * r + 0.587 * g + 0.114 * b
        text_color = '#000' if luminance > 140 else '#fff'
        self.setStyleSheet(
            f'background-color: rgb({r},{g},{b}); color: {text_color};'
            f'border: 1px solid #bbb; border-radius: 4px;'
        )
        self.setText(f'{r},{g},{b}')

    def set_color(self, rgb):
        self._rgb = list(rgb)
        self._original_rgb = list(rgb)
        self._refresh()

    @property
    def rgb(self):
        return list(self._rgb)

    def _apply(self, color: QColor):
        """应用新颜色：更新按钮 + 触发预览。"""
        self._rgb = [color.red(), color.green(), color.blue()]
        self._refresh()
        self._on_change()

    def _pick(self):
        if not self._live_preview:
            color = QColorDialog.getColor(QColor(*self._rgb), self, '选择颜色')
            if color.isValid():
                self._apply(color)
                self._original_rgb = list(self._rgb)
            return

        color_before_dialog = list(self._rgb)
        dialog = QColorDialog(QColor(*self._rgb), self)
        dialog.setWindowTitle('选择颜色')
        dialog.setOption(QColorDialog.ColorDialogOption.ShowAlphaChannel, False)

        # 拖动任一滑块都会触发；实时更新按钮与预览
        dialog.currentColorChanged.connect(self._apply)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            # 将本次确认的颜色作为下一次打开取色器时的回滚基准。
            selected = dialog.selectedColor()
            if selected.isValid():
                self._apply(selected)
            self._original_rgb = list(self._rgb)
        else:
            # 只撤销本次取色操作，不覆盖更早已经确认的颜色。
            self._rgb = color_before_dialog
            self._refresh()
            self._on_change()


class SliderRow(QWidget):
    """一行：标签 + 滑块 + 数值。"""

    def __init__(self, label: str, minimum: int, maximum: int, value: int, suffix: str, on_change):
        super().__init__()
        self._on_change = on_change
        self._suffix = suffix

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self.name_label = QLabel(label)
        self.name_label.setFixedWidth(80)

        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setMinimum(minimum)
        self.slider.setMaximum(maximum)
        self.slider.setValue(value)

        self.value_label = QLabel()
        self.value_label.setFixedWidth(56)
        self.value_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        layout.addWidget(self.name_label)
        layout.addWidget(self.slider)
        layout.addWidget(self.value_label)

        self.slider.valueChanged.connect(self._changed)
        self._update_label(value)

    def _changed(self, v):
        self._update_label(v)
        self._on_change()

    def _update_label(self, v):
        self.value_label.setText(f'{v}{self._suffix}')

    @property
    def value(self):
        return self.slider.value()

    def set_value(self, v):
        self.slider.setValue(int(v))


class SettingsWindow(QDialog):
    """设置面板。打开时开始实时预览，保存写 config.json，取消回滚。"""

    sig_test_finished = pyqtSignal(int, bool, str)
    sig_quota_finished = pyqtSignal(int, bool, str)

    def __init__(self, overlay, first_run: bool = False, initial_api_mode: str | None = None):
        super().__init__()
        self.overlay = overlay
        self._snapshot = config.snapshot()
        self._first_run = first_run
        self._initial_api_mode = (
            initial_api_mode if initial_api_mode in ('personal', 'platform') else None
        )
        self._building = True  # 构建控件时屏蔽回调
        self._closed = False
        self._test_seq = 0
        self._quota_seq = 0

        self.setWindowTitle('设置 - face-assistant')
        self.setMinimumWidth(520)
        self.resize(560, 760)
        self._build_ui()
        self.sig_test_finished.connect(self._on_test_finished)
        self.sig_quota_finished.connect(self._on_quota_finished)
        self._load_values_to_controls()
        self._building = False

        # 开始预览
        self._push_preview()

    # ---------- 构建 UI ----------

    def _build_ui(self):
        outer = QVBoxLayout(self)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        content = QWidget()
        content_layout = QVBoxLayout(content)

        # AI 模型配置组（自定义 OpenAI 兼容模型 / 平台托管 API）
        api_group = QGroupBox('AI 模型配置')
        api_group_layout = QVBoxLayout(api_group)

        mode_form = QFormLayout()
        mode_form.setContentsMargins(0, 0, 0, 0)
        self.api_mode_combo = QComboBox(api_group)
        self.api_mode_combo.addItems([
            '自定义 OpenAI 兼容模型',
            '平台托管 API（使用激活码）',
        ])
        mode_form.addRow('接入模式：', self.api_mode_combo)
        api_group_layout.addLayout(mode_form)

        # 必须保留容器引用，避免局部变量销毁导致 PyQt 子控件失效。
        self.custom_panel = QWidget(api_group)
        custom_form = QFormLayout(self.custom_panel)
        custom_form.setContentsMargins(0, 4, 0, 0)

        self.preset_combo = QComboBox(self.custom_panel)
        for label, _url, _model in CUSTOM_MODEL_PRESETS:
            self.preset_combo.addItem(label)
        custom_form.addRow('常用预设：', self.preset_combo)

        self.api_format_edit = QLineEdit('OpenAI Chat Completions 格式', self.custom_panel)
        self.api_format_edit.setReadOnly(True)
        self.api_format_edit.setStyleSheet('background-color: #f3f4f6; color: #4b5563;')
        custom_form.addRow('API 格式：', self.api_format_edit)

        self.base_url_edit = QLineEdit(self.custom_panel)
        self.base_url_edit.setPlaceholderText('https://api.deepseek.com/v1')
        self.full_url_cb = QCheckBox('完整 URL', self.custom_panel)
        url_row = QHBoxLayout()
        url_row.setContentsMargins(0, 0, 0, 0)
        url_row.addWidget(self.base_url_edit, 1)
        url_row.addWidget(self.full_url_cb)
        self.base_url_widget = QWidget(self.custom_panel)
        self.base_url_widget.setLayout(url_row)
        custom_form.addRow('自定义请求地址：', self.base_url_widget)

        full_url_hint = QLabel(
            '关闭时自动补充 /v1/chat/completions，开启后按完整地址请求（需以 http:// 或 https:// 开头）。',
            self.custom_panel,
        )
        full_url_hint.setStyleSheet('color: #888; font-size: 12px;')
        full_url_hint.setWordWrap(True)
        custom_form.addRow('', full_url_hint)

        self.model_edit = QLineEdit(self.custom_panel)
        self.model_edit.setPlaceholderText('deepseek-chat')
        custom_form.addRow('模型 ID：', self.model_edit)

        self.display_name_edit = QLineEdit(self.custom_panel)
        self.display_name_edit.setMaxLength(64)
        self.display_name_edit.setPlaceholderText('可选，最长 64 字，未填默认显示模型 ID')
        custom_form.addRow('模型展示名称：', self.display_name_edit)

        self.api_key_edit = QLineEdit(self.custom_panel)
        self.api_key_edit.setPlaceholderText('请输入 API 密钥（sk-...）')
        self.api_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.show_key_cb = QCheckBox('显示', self.custom_panel)
        self.show_key_cb.toggled.connect(self._toggle_key_visible)
        key_row = QHBoxLayout()
        key_row.setContentsMargins(0, 0, 0, 0)
        key_row.addWidget(self.api_key_edit)
        key_row.addWidget(self.show_key_cb)
        self.api_key_widget = QWidget(self.custom_panel)
        self.api_key_widget.setLayout(key_row)
        custom_form.addRow('API 密钥：', self.api_key_widget)

        test_row_widget = QWidget(self.custom_panel)
        test_row = QHBoxLayout(test_row_widget)
        test_row.setContentsMargins(0, 0, 0, 0)
        self.test_conn_btn = QPushButton('测试连接', self.custom_panel)
        self.reset_custom_btn = QPushButton('重置', self.custom_panel)
        self.custom_status_label = QLabel(self.custom_panel)
        self.custom_status_label.setStyleSheet('color: #666; font-size: 12px;')
        self.custom_status_label.setWordWrap(True)
        test_row.addWidget(self.test_conn_btn)
        test_row.addWidget(self.reset_custom_btn)
        test_row.addWidget(self.custom_status_label, 1)
        custom_form.addRow('连接验证：', test_row_widget)

        custom_hint = QLabel(
            '连通性测试会发起一次真实请求，会消耗少量模型 Token；支持常用预设或自定义 OpenAI 兼容端点。',
            self.custom_panel,
        )
        custom_hint.setStyleSheet('color: #888; font-size: 12px;')
        custom_hint.setWordWrap(True)
        custom_form.addRow('', custom_hint)
        api_group_layout.addWidget(self.custom_panel)

        self.platform_panel = QWidget(api_group)
        platform_form = QFormLayout(self.platform_panel)
        platform_form.setContentsMargins(0, 4, 0, 0)
        hint = QLabel('输入管理员提供的一次性激活码（FACE-...）。真实 API Key 仅保存在服务器，不会下发到本机。')
        hint.setStyleSheet('color: #888; font-size: 12px;')
        hint.setWordWrap(True)
        platform_form.addRow('', hint)

        self.platform_code_edit = QLineEdit(self.platform_panel)
        self.platform_code_edit.setPlaceholderText('FACE-XXXX-XXXX-XXXX-XXXX')
        self.platform_activate_btn = QPushButton('激活 / 更换', self.platform_panel)
        self.platform_quota_btn = QPushButton('查询额度', self.platform_panel)
        platform_row = QHBoxLayout()
        platform_row.setContentsMargins(0, 0, 0, 0)
        platform_row.addWidget(self.platform_code_edit)
        platform_row.addWidget(self.platform_activate_btn)
        platform_row.addWidget(self.platform_quota_btn)
        platform_widget = QWidget(self.platform_panel)
        platform_widget.setLayout(platform_row)
        platform_form.addRow('平台激活码：', platform_widget)
        self.platform_status = QLabel(self.platform_panel)
        self.platform_status.setStyleSheet('color: #888; font-size: 12px;')
        self.platform_status.setWordWrap(True)
        platform_form.addRow('', self.platform_status)
        api_group_layout.addWidget(self.platform_panel)

        content_layout.addWidget(api_group)

        self.api_mode_combo.currentIndexChanged.connect(self._sync_api_mode)
        self.preset_combo.currentIndexChanged.connect(self._apply_preset)
        self.full_url_cb.toggled.connect(self._on_full_url_toggled)
        self.base_url_edit.textEdited.connect(self._on_custom_fields_edited)
        self.model_edit.textEdited.connect(self._on_custom_fields_edited)
        self.display_name_edit.textEdited.connect(self._on_custom_meta_edited)
        self.api_key_edit.textEdited.connect(self._on_custom_meta_edited)
        self.test_conn_btn.clicked.connect(self._test_custom_connection)
        self.reset_custom_btn.clicked.connect(self._reset_custom_model)
        self.platform_activate_btn.clicked.connect(self._activate_platform_api)
        self.platform_quota_btn.clicked.connect(self._refresh_platform_quota)

        # 音频源组
        audio_group = QGroupBox('音频源')
        audio_form = QFormLayout(audio_group)
        self.audio_source_combo = QComboBox()
        self.audio_source_combo.addItems([
            '两者都要（麦克风 + 系统声音）',
            '仅麦克风输入（自己的声音）',
            '仅系统声音（会议/视频中对方的声音）',
        ])
        self.audio_source_combo.currentIndexChanged.connect(self._on_audio_source_changed)
        audio_form.addRow('监听来源：', self.audio_source_combo)
        audio_hint = QLabel('设置后下次启动流水线生效（托盘 → 暂停/恢复，或打开设置自动重启）。')
        audio_hint.setStyleSheet('color: #888; font-size: 12px;')
        audio_hint.setWordWrap(True)
        audio_form.addRow('', audio_hint)
        content_layout.addWidget(audio_group)

        # 显示组
        disp_group = QGroupBox('回答文字显示（改动实时预览）')
        disp_form = QFormLayout(disp_group)

        self.preview_edit = QLineEdit()
        self.preview_edit.setPlaceholderText('预览文字')
        self.preview_edit.textChanged.connect(self._push_preview)
        disp_form.addRow('预览文字：', self.preview_edit)

        self.font_size_row = SliderRow('字体大小', 10, 60, 15, ' px', self._push_preview)
        disp_form.addRow(self.font_size_row)

        self.max_width_row = SliderRow('最大行宽', 10, 90, 70, '%', self._push_preview)
        self.max_width_row.setToolTip('占屏幕宽度的比例；超过最大宽度自动换行，不删减回答内容')
        disp_form.addRow(self.max_width_row)
        width_hint = QLabel('拖动滑块查看行宽变化；示意框仅在设置中显示，回答仍为无背景文字。')
        width_hint.setStyleSheet('color: #888; font-size: 12px;')
        width_hint.setWordWrap(True)
        disp_form.addRow('', width_hint)
        self.width_preview = WidthPreview()
        disp_form.addRow('行宽示意：', self.width_preview)
        self.width_preview_info = QLabel()
        self.width_preview_info.setWordWrap(True)
        disp_form.addRow('', self.width_preview_info)

        self.opacity_row = SliderRow('不透明度', 0, 255, 120, '', self._push_preview)
        disp_form.addRow(self.opacity_row)
        if sys.platform == 'win32':
            self.opacity_row.setEnabled(False)
            opacity_hint = QLabel(
                'Windows 捕获排除模式使用无色板文字形状窗口，文字固定为不透明。'
            )
            opacity_hint.setStyleSheet('color: #888; font-size: 12px;')
            opacity_hint.setWordWrap(True)
            disp_form.addRow('', opacity_hint)

        self.outline_row = SliderRow('描边宽度', 0, 50, 5, ' px', self._push_preview)
        disp_form.addRow(self.outline_row)

        self.pos_row = SliderRow('垂直位置', 0, 100, 40, '%', self._push_preview)
        disp_form.addRow(self.pos_row)

        self.duration_row = SliderRow('停留时长', 3, 60, 8, ' 秒', self._push_preview)
        disp_form.addRow(self.duration_row)

        # 颜色行
        color_row_widget = QWidget()
        color_row = QHBoxLayout(color_row_widget)
        color_row.setContentsMargins(0, 0, 0, 0)
        color_row.addWidget(QLabel('字体颜色：'))
        self.font_color_btn = ColorButton([244, 245, 246], self._push_preview)
        color_row.addWidget(self.font_color_btn)
        color_row.addSpacing(20)
        color_row.addWidget(QLabel('描边颜色：'))
        self.outline_color_btn = ColorButton([244, 245, 246], self._push_preview)
        color_row.addWidget(self.outline_color_btn)
        color_row.addStretch()
        disp_form.addRow('', color_row_widget)

        # 水平对齐
        self.align_combo = QComboBox()
        self.align_combo.addItems(['居中', '靠左', '靠右'])
        self.align_combo.currentIndexChanged.connect(self._push_preview)
        disp_form.addRow('水平对齐：', self.align_combo)

        self.common_style_btn = QPushButton('浅色文字样式')
        self.common_style_btn.setToolTip('切换为浅色文字，不改变字号、位置和停留时间')
        disp_form.addRow('快速样式：', self.common_style_btn)

        content_layout.addWidget(disp_group)
        content_layout.addStretch()

        scroll.setWidget(content)
        outer.addWidget(scroll, 1)

        # 底部按钮
        btn_row = QHBoxLayout()
        self.reset_btn = QPushButton('恢复默认')
        self.cancel_btn = QPushButton('取消')
        self.save_btn = QPushButton('保存')
        self.save_btn.setDefault(True)
        self.save_btn.setStyleSheet('background-color: #2563eb; color: white; padding: 6px 18px; border-radius: 4px;')
        btn_row.addWidget(self.reset_btn)
        btn_row.addStretch()
        btn_row.addWidget(self.cancel_btn)
        btn_row.addWidget(self.save_btn)
        outer.addLayout(btn_row)

        self.reset_btn.clicked.connect(self._reset_defaults)
        self.common_style_btn.clicked.connect(self._apply_common_transparent_style)
        self.cancel_btn.clicked.connect(self.reject)
        self.save_btn.clicked.connect(self._save)

    # ---------- 数据与控件同步 ----------

    def _load_values_to_controls(self):
        op = config.overlay
        target_mode = self._initial_api_mode or config.api_mode
        self.api_mode_combo.setCurrentIndex(1 if target_mode == 'platform' else 0)
        self.base_url_edit.setText(config.custom_base_url)
        self.full_url_cb.setChecked(config.custom_full_url)
        self._update_full_url_placeholder(config.custom_full_url)
        self.api_key_edit.setText(config.api_key)
        self.model_edit.setText(config.custom_model)
        self.display_name_edit.setText(config.custom_display_name)
        self._sync_preset_combo_from_fields()
        self.custom_status_label.setText('')

        has_platform_token = bool(str(config.license.get('api_access_token', '')).strip())
        self.platform_quota_btn.setEnabled(has_platform_token)
        if has_platform_token:
            self.platform_status.setStyleSheet('color: #059669; font-size: 12px;')
            self.platform_status.setText('本机已激活平台 API 使用权限，可点击“查询额度”或输入新激活码更换。')
        else:
            self.platform_status.setStyleSheet('color: #888; font-size: 12px;')
            self.platform_status.setText('尚未激活平台 API 使用权限。')
        self._sync_api_mode()
        # 音频源：0=both / 1=mic / 2=loopback
        source_map = {'both': 0, 'mic': 1, 'loopback': 2}
        self.audio_source_combo.setCurrentIndex(source_map.get(config.audio_sources, 0))
        self.preview_edit.setText(PREVIEW_TEXT)
        self.font_size_row.set_value(op['font_size'])
        self.max_width_row.set_value(op['max_width_percent'])
        self.opacity_row.set_value(op['opacity'])
        self.outline_row.set_value(int(round(op['outline_width'] * 10)))
        self.pos_row.set_value(op['position_y'])
        self.duration_row.set_value(op['display_duration_ms'] // 1000)
        self.font_color_btn.set_color(op['font_color'])
        self.outline_color_btn.set_color(op['outline_color'])
        align_map = {'center': 0, 'left': 1, 'right': 2}
        self.align_combo.setCurrentIndex(align_map.get(op['alignment'], 0))

    def _collect_to_config(self):
        """把控件当前值写入 config 内存。"""
        config._data['api_mode'] = (
            'platform' if self.api_mode_combo.currentIndex() == 1 else 'personal'
        )
        config._data['api_key'] = self.api_key_edit.text().strip()
        config.custom_llm['base_url'] = self.base_url_edit.text().strip()
        config.custom_llm['model'] = self.model_edit.text().strip()
        config.custom_llm['full_url'] = bool(self.full_url_cb.isChecked())
        config.custom_llm['display_name'] = self.display_name_edit.text().strip()[:64]
        sources = ['both', 'mic', 'loopback']
        config._data['audio_sources'] = sources[self.audio_source_combo.currentIndex()]
        op = config.overlay
        op['font_size'] = self.font_size_row.value
        op['max_width_percent'] = self.max_width_row.value
        op['opacity'] = self.opacity_row.value
        op['outline_width'] = self.outline_row.value / 10.0
        op['position_y'] = self.pos_row.value
        op['display_duration_ms'] = self.duration_row.value * 1000
        op['font_color'] = self.font_color_btn.rgb
        op['outline_color'] = self.outline_color_btn.rgb
        aligns = ['center', 'left', 'right']
        op['alignment'] = aligns[self.align_combo.currentIndex()]

    def _push_preview(self):
        """控件值 -> config -> 覆盖层实时刷新。"""
        if self._building:
            return
        self._collect_to_config()
        text = self.preview_edit.text().strip() or PREVIEW_TEXT
        # 默认示例至少覆盖两行，确保大屏、较小字号和较宽行宽时也能
        # 观察到换行；用户自行输入的预览文字始终原样使用。
        screen = QApplication.primaryScreen() or self.screen()
        max_width = self.overlay._max_text_width(screen.geometry().width())
        _font, fm = self.overlay._font_and_metrics()
        if text == PREVIEW_TEXT:
            # 按最大可选行宽固定示例长度，拖动行宽时只改变排版，
            # 不要在跨过阈值时突然增加或删除一整段文字。
            sample_width = max(
                1,
                int(screen.geometry().width() * 0.9)
                - self.overlay.PANEL_PADDING_X * 2,
            )
            while fm.horizontalAdvance(text) < sample_width * 2:
                text += PREVIEW_TEXT
        lines = self.overlay._wrap_text(text, fm, max_width)
        self.width_preview.set_preview(
            text, self.max_width_row.value, config.overlay['alignment'],
        )
        self.width_preview_info.setText(
            f'屏幕实际文字宽度上限：{max_width} 像素 · 当前示例：{len(lines)} 行'
        )
        self.overlay.refresh_preview(text)

    # ---------- 按钮 ----------

    def _reset_defaults(self):
        self._building = True
        self._initial_api_mode = None
        config.reset_defaults()
        self._load_values_to_controls()
        self._building = False
        self._push_preview()

    def _apply_common_transparent_style(self):
        """应用浅色文字样式，并立即刷新预览。"""
        self._building = True
        self.font_color_btn.set_color(COMMON_TRANSPARENT_STYLE['font_color'])
        self.opacity_row.set_value(COMMON_TRANSPARENT_STYLE['opacity'])
        self.outline_row.set_value(
            int(round(COMMON_TRANSPARENT_STYLE['outline_width'] * 10))
        )
        self.outline_color_btn.set_color(COMMON_TRANSPARENT_STYLE['outline_color'])
        self._building = False
        self._push_preview()

    def _toggle_key_visible(self, checked: bool):
        self.api_key_edit.setEchoMode(
            QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password
        )

    def _sync_api_mode(self, _index: int = 0):
        platform = self.api_mode_combo.currentIndex() == 1
        self.custom_panel.setVisible(not platform)
        self.platform_panel.setVisible(platform)
        self.custom_panel.setEnabled(not platform)
        self.platform_panel.setEnabled(platform)

    @staticmethod
    def _manual_preset_index() -> int:
        return len(CUSTOM_MODEL_PRESETS) - 1

    def _matched_preset_index(self) -> int:
        if self.full_url_cb.isChecked():
            return self._manual_preset_index()
        url = self.base_url_edit.text().strip()
        model = self.model_edit.text().strip()
        if not url and not model:
            return self._manual_preset_index()
        for idx, (_label, preset_url, preset_model) in enumerate(CUSTOM_MODEL_PRESETS):
            if idx > 0 and preset_url and url == preset_url and model == preset_model:
                return idx
        return self._manual_preset_index()

    def _sync_preset_combo_from_fields(self):
        self.preset_combo.blockSignals(True)
        self.preset_combo.setCurrentIndex(self._matched_preset_index())
        self.preset_combo.blockSignals(False)

    def _update_full_url_placeholder(self, checked: bool):
        self.base_url_edit.setPlaceholderText(
            'https://api.example.com/v1/chat/completions'
            if checked
            else 'https://api.deepseek.com/v1'
        )

    def _on_full_url_toggled(self, checked: bool):
        if self._building:
            return
        self._update_full_url_placeholder(checked)
        self._sync_preset_combo_from_fields()
        self._collect_to_config()

    def _on_custom_fields_edited(self, _text: str = ''):
        if self._building:
            return
        self._sync_preset_combo_from_fields()
        self._collect_to_config()

    def _on_custom_meta_edited(self, _text: str = ''):
        if self._building:
            return
        self._collect_to_config()

    def _apply_preset(self, index: int):
        if self._building or index <= 0 or index >= len(CUSTOM_MODEL_PRESETS):
            return
        _label, preset_url, preset_model = CUSTOM_MODEL_PRESETS[index]
        self._building = True
        if not preset_url and not preset_model:
            self.base_url_edit.clear()
            self.model_edit.clear()
            self.display_name_edit.clear()
            self.full_url_cb.setChecked(False)
            self._update_full_url_placeholder(False)
            self._building = False
            self.custom_status_label.setStyleSheet('color: #666; font-size: 12px;')
            self.custom_status_label.setText(
                '已进入纯手动配置，请填写请求地址、模型 ID 与 API 密钥。'
            )
            self._collect_to_config()
            return

        self.base_url_edit.setText(preset_url)
        self.model_edit.setText(preset_model)
        self.full_url_cb.setChecked(False)
        self._update_full_url_placeholder(False)
        self._building = False
        self.custom_status_label.setStyleSheet('color: #666; font-size: 12px;')
        self.custom_status_label.setText('已填充预设，请填写 API 密钥后点击“测试连接”。')
        self._collect_to_config()

    def _reset_custom_model(self):
        self._building = True
        self.base_url_edit.clear()
        self.model_edit.clear()
        self.display_name_edit.clear()
        self.api_key_edit.clear()
        self.full_url_cb.setChecked(False)
        self._update_full_url_placeholder(False)
        self.preset_combo.blockSignals(True)
        self.preset_combo.setCurrentIndex(self._manual_preset_index())
        self.preset_combo.blockSignals(False)
        self._building = False
        self.custom_status_label.setStyleSheet('color: #666; font-size: 12px;')
        self.custom_status_label.setText('已重置为纯手动配置，请填写模型信息。')
        self._collect_to_config()

    def _test_custom_connection(self):
        base_url = self.base_url_edit.text().strip()
        api_key = self.api_key_edit.text().strip()
        model = self.model_edit.text().strip()
        full_url = self.full_url_cb.isChecked()
        display_name = self.display_name_edit.text().strip()[:64]

        self._test_seq += 1
        seq = self._test_seq
        self.test_conn_btn.setEnabled(False)
        self.custom_status_label.setStyleSheet('color: #2563eb; font-size: 12px;')
        self.custom_status_label.setText('正在测试连接…')

        def _worker():
            from llm.client import LLMClient
            try:
                msg = LLMClient.test_connection(
                    base_url,
                    api_key,
                    model,
                    full_url=full_url,
                )
                if display_name:
                    msg = f'连接成功（{display_name}）'
                self.sig_test_finished.emit(seq, True, msg)
            except Exception as exc:
                self.sig_test_finished.emit(seq, False, str(exc) or '连接失败')

        threading.Thread(
            target=_worker,
            name='llm-test-connection',
            daemon=True,
        ).start()

    def _on_test_finished(self, seq: int, ok: bool, message: str):
        if self._closed or seq != self._test_seq:
            return
        self.test_conn_btn.setEnabled(True)
        self.custom_status_label.setStyleSheet(
            'color: #059669; font-size: 12px;' if ok else 'color: #dc2626; font-size: 12px;'
        )
        self.custom_status_label.setText(message if ok else f'测试失败：{message}')

    def _activate_platform_api(self):
        from licensing import activate
        code = self.platform_code_edit.text().strip()
        self.platform_activate_btn.setEnabled(False)
        self.platform_quota_btn.setEnabled(False)
        self.platform_status.setStyleSheet('color: #666; font-size: 12px;')
        self.platform_status.setText('正在激活平台 API 使用权限…')
        QApplication.processEvents()
        result = activate(code)
        if result.ok:
            self._snapshot['license'] = copy.deepcopy(config.license)
            self._snapshot['api_mode'] = 'platform'
            self.platform_code_edit.clear()
            self.platform_status.setStyleSheet('color: #059669; font-size: 12px;')
        else:
            self.platform_status.setStyleSheet('color: #dc2626; font-size: 12px;')
        self.platform_status.setText(result.message)
        self.platform_activate_btn.setEnabled(True)
        self.platform_quota_btn.setEnabled(
            bool(str(config.license.get('api_access_token', '')).strip())
        )

    def _refresh_platform_quota(self):
        self._quota_seq += 1
        seq = self._quota_seq
        self.platform_quota_btn.setEnabled(False)
        self.platform_status.setStyleSheet('color: #2563eb; font-size: 12px;')
        self.platform_status.setText('正在查询剩余额度…')

        def _worker():
            from licensing import verify_api_access
            result = verify_api_access()
            self.sig_quota_finished.emit(seq, result.ok, result.message)

        threading.Thread(
            target=_worker,
            name='platform-quota-check',
            daemon=True,
        ).start()

    def _on_quota_finished(self, seq: int, ok: bool, message: str):
        if self._closed or seq != self._quota_seq:
            return
        self.platform_quota_btn.setEnabled(
            bool(str(config.license.get('api_access_token', '')).strip())
        )
        self.platform_status.setStyleSheet(
            'color: #059669; font-size: 12px;' if ok else 'color: #dc2626; font-size: 12px;'
        )
        self.platform_status.setText(message)

    def _on_audio_source_changed(self, _index: int):
        """音频源改动即时写入 config（无需预览刷新）。"""
        if self._building:
            return
        self._collect_to_config()

    def _save(self):
        self._collect_to_config()
        if config.api_mode == 'personal' and config.custom_full_url:
            try:
                validate_full_endpoint_url(config.custom_base_url)
            except ValueError as exc:
                from PyQt6.QtWidgets import QMessageBox
                QMessageBox.warning(self, '提示', str(exc))
                return
        if not config.has_api_access:
            from PyQt6.QtWidgets import QMessageBox
            if config.api_mode == 'platform':
                msg = '请先输入激活码完成平台 API 激活，或切换为自定义 AI 模型。'
            else:
                msg = '请填写完整的自定义请求地址、模型 ID 和 API 密钥。'
            QMessageBox.warning(self, '提示', msg)
            return
        self._closed = True
        config.save()
        self.overlay.end_preview()
        self.accept()

    def reject(self):
        """取消/X：回滚配置并结束预览。"""
        self._closed = True
        config.restore(self._snapshot)
        self.overlay.end_preview()
        super().reject()
