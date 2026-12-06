r"""配置管理：config.json 读写 + 运行时热更新。

Windows 下配置文件位于 %LOCALAPPDATA%\FaceHelper，首次保存时自动生成。
"""

import copy
import json
import re
from typing import Any
from urllib.parse import urlparse, urlunparse

from paths import config_path

# 当前发行策略开放自定义 OpenAI 兼容模型与平台 API 双模式。
PLATFORM_ONLY_MODE = False

# 默认配置（也是"恢复默认"的依据）
DEFAULT_CONFIG: dict[str, Any] = {
    "config_version": 11,
    "api_key": "",
    "api_mode": "personal",
    "license": {
        "device_id": "",
        "token": "",
        "api_access_token": "",
    },
    "custom_llm": {
        "base_url": "https://api.deepseek.com/v1",
        "model": "deepseek-chat",
        "full_url": False,
        "display_name": "",
    },
    "asr": {
        "model": "small",
        "device": "cpu",
        "compute_type": "int8",
        "language": "zh",
        "beam_size": 2,
    },
    "llm": {
        "model": "deepseek-flash",
        "max_tokens": 180,
    },
    "vad": {
        "aggressiveness": 2,
        "silence_duration_ms": 350,
        "min_speech_ms": 450,
        "max_speech_ms": 30000,
    },
    "overlay": {
        "font_size": 15,            # 字体大小 px
        "font_color": [255, 0, 0],  # 默认使用醒目的红色文字
        "opacity": 255,             # 默认完全不透明，保证首次使用时清晰可见
        "outline_width": 1.0,       # 黑色细描边增强不同背景下的可读性
        "outline_color": [0, 0, 0],
        "position_y": 40,           # 垂直位置百分比 0(顶)-100(底)
        "alignment": "center",      # 水平对齐 left/center/right
        "max_width_percent": 70,     # 每行最大宽度占屏幕宽度的百分比
        "display_duration_ms": 8000,
        "fade_ms": 300,
    },
    "audio": {
        "sample_rate": 16000,
        "channels": 1,
        "block_size": 480,  # 30ms @16kHz
    },
    # 音频源模式：mic(仅麦克风) / loopback(仅系统回环) / both(两者都要)
    "audio_sources": "both",
    # 最近一次确认的背景草稿会跨重启保留；问答历史仍只存在内存中。
    "interview_draft": {
        "resume_text": "",
        "job_text": "",
        "analysis_text": "",
        "hotwords": [],
    },
}


def normalize_openai_base_url(url: str) -> str:
    """规范化 OpenAI 兼容接口地址，自动补齐 /v1 并去除尾部斜杠。"""
    cleaned = str(url or '').strip().rstrip('/')
    if not cleaned:
        return DEFAULT_CONFIG['custom_llm']['base_url']
    if '://' not in cleaned:
        cleaned = f'https://{cleaned}'
    parsed = urlparse(cleaned)
    path = parsed.path.rstrip('/')
    if not path:
        new_path = '/v1'
    elif re.search(r'/v\d+(?:beta)?(?:/openai)?$', path) or path.endswith('/openai'):
        new_path = path
    else:
        new_path = f'{path}/v1'
    return urlunparse(parsed._replace(path=new_path))


def validate_full_endpoint_url(url: str) -> str:
    """校验并返回完整请求地址（要求以 http:// 或 https:// 开头，不做路径拼接）。"""
    cleaned = str(url or '').strip()
    if not cleaned:
        raise ValueError('请填写自定义请求地址')
    parsed = urlparse(cleaned)
    if parsed.scheme.lower() not in ('http', 'https') or not parsed.netloc:
        raise ValueError('开启“完整 URL”时，请求地址必须以 http:// 或 https:// 开头')
    return cleaned


def _deep_merge(base: dict, override: dict) -> dict:
    """用 override 深合并到 base（新增键也接受，缺失键保留默认）。"""
    for key, value in override.items():
        if key in base and isinstance(base[key], dict) and isinstance(value, dict):
            _deep_merge(base[key], value)
        else:
            base[key] = value
    return base


class Config:
    """全局配置对象。内存值可被设置面板实时修改，save() 持久化。"""

    def __init__(self):
        self._data: dict[str, Any] = copy.deepcopy(DEFAULT_CONFIG)
        self.load()

    def load(self) -> None:
        """从 config.json 加载（与默认值深合并）。"""
        path = config_path()
        if path.exists():
            try:
                with open(path, 'r', encoding='utf-8') as f:
                    user_data = json.load(f)
                # v2 将旧版固定的 500ms 静音等待缩短到 350ms。该参数此前
                # 没有开放给用户设置，因此可安全迁移旧配置。
                if user_data.get('config_version', 1) < 2:
                    vad = user_data.setdefault('vad', {})
                    if vad.get('silence_duration_ms', 500) == 500:
                        vad['silence_duration_ms'] = 350
                    user_data['config_version'] = 2
                # v3 将已经停用的 deepseek-chat 迁移到当前 Flash 模型。
                # 如果用户明确配置了其他有效模型（例如 Pro），则保持不变。
                if user_data.get('config_version', 1) < 3:
                    llm = user_data.setdefault('llm', {})
                    if llm.get('model', 'deepseek-chat') == 'deepseek-chat':
                        llm['model'] = 'deepseek-flash'
                    user_data['config_version'] = 3
                # v4 将旧版“默认浅色半透明”迁移为醒目的红色样式。
                # 只有四个样式参数都仍等于旧默认值时才迁移，避免覆盖用户
                # 已经主动调整并保存的显示方案。
                if user_data.get('config_version', 1) < 4:
                    overlay = user_data.setdefault('overlay', {})
                    is_old_default_style = (
                        overlay.get('font_color', [244, 245, 246]) == [244, 245, 246]
                        and overlay.get('opacity', 120) == 120
                        and overlay.get('outline_width', 0.5) == 0.5
                        and overlay.get('outline_color', [244, 245, 246]) == [244, 245, 246]
                    )
                    if is_old_default_style:
                        overlay.update({
                            'font_color': [255, 0, 0],
                            'opacity': 255,
                            'outline_width': 1.0,
                            'outline_color': [0, 0, 0],
                        })
                    user_data['config_version'] = 4
                # v5 为实时问答采用有限束搜索和更紧凑的回答上限。只有旧默认值
                # 才迁移，保留用户手动配置的其他值。
                if user_data.get('config_version', 1) < 5:
                    asr = user_data.setdefault('asr', {})
                    asr.setdefault('beam_size', 2)
                    llm = user_data.setdefault('llm', {})
                    if llm.get('max_tokens', 500) == 500:
                        llm['max_tokens'] = 320
                    user_data['config_version'] = 5
                # v6 提升短问题识别，并加入最近一次背景草稿的本地持久化。
                if user_data.get('config_version', 1) < 6:
                    vad = user_data.setdefault('vad', {})
                    if vad.get('min_speech_ms', 800) == 800:
                        vad['min_speech_ms'] = 450
                    user_data.setdefault('interview_draft', copy.deepcopy(
                        DEFAULT_CONFIG['interview_draft']
                    ))
                    user_data['config_version'] = 6
                # v7 完整回答一次显示，并进一步限制回答长度以降低完成等待。
                if user_data.get('config_version', 1) < 7:
                    llm = user_data.setdefault('llm', {})
                    if llm.get('max_tokens', 320) == 320:
                        llm['max_tokens'] = 220
                    user_data['config_version'] = 7
                # v8 将背景分析升级为“画像 + 真实证据 + 自我介绍 +
                # 信息缺口”结构。保留用户简历和岗位原文，但不复用旧摘要，
                # 避免升级后仍给出泛化回答。
                if user_data.get('config_version', 1) < 8:
                    draft = user_data.setdefault('interview_draft', {})
                    if isinstance(draft, dict):
                        draft['analysis_text'] = ''
                        draft['hotwords'] = []
                    user_data['config_version'] = 8
                # v9 缩短一次性显示的普通回答。界面不会逐字展示，因此减少
                # 生成尾部内容可以直接降低用户实际看到答案的等待时间。
                if user_data.get('config_version', 1) < 9:
                    llm = user_data.setdefault('llm', {})
                    if llm.get('max_tokens', 220) == 220:
                        llm['max_tokens'] = 180
                    user_data['config_version'] = 9
                # v10 新增独立的自定义 OpenAI 兼容模型配置，与平台模式使用的
                # llm 配置隔离，避免切换模式互相污染 model。
                if user_data.get('config_version', 1) < 10:
                    if not isinstance(user_data.get('custom_llm'), dict):
                        user_data['custom_llm'] = copy.deepcopy(
                            DEFAULT_CONFIG['custom_llm']
                        )
                    user_data['config_version'] = 10
                # v11 为自定义模型新增 full_url 开关与 display_name 展示名称。
                if user_data.get('config_version', 1) < 11:
                    custom_llm = user_data.get('custom_llm')
                    if not isinstance(custom_llm, dict):
                        user_data['custom_llm'] = copy.deepcopy(
                            DEFAULT_CONFIG['custom_llm']
                        )
                    else:
                        custom_llm.setdefault('full_url', False)
                        custom_llm.setdefault('display_name', '')
                    user_data['config_version'] = 11
                self._data = _deep_merge(copy.deepcopy(DEFAULT_CONFIG), user_data)
            except Exception as e:
                print(f'[配置] 读取失败，使用默认配置: {e}')
                self._data = copy.deepcopy(DEFAULT_CONFIG)

    def save(self) -> None:
        """持久化到 config.json。"""
        path = config_path()
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with open(path, 'w', encoding='utf-8') as f:
                json.dump(self._data, f, ensure_ascii=False, indent=2)
        except Exception as e:
            print(f'[配置] 保存失败: {e}')

    def snapshot(self) -> dict:
        """返回当前配置的深拷贝（用于设置面板取消时回滚）。"""
        return copy.deepcopy(self._data)

    def restore(self, data: dict) -> None:
        """从快照恢复（深拷贝）。"""
        self._data = copy.deepcopy(data)

    def reset_defaults(self) -> None:
        # “恢复默认”属于应用设置，不能清除已经绑定到本机的许可证。
        current_license = copy.deepcopy(self._data.get('license', {}))
        current_interview_draft = copy.deepcopy(self.interview_draft)
        self._data = copy.deepcopy(DEFAULT_CONFIG)
        self._data['license'] = current_license
        self._data['interview_draft'] = current_interview_draft

    # ---- 分组访问器（各模块通过属性读取）----
    @property
    def api_key(self) -> str:
        return self._data.get('api_key', '')

    @property
    def api_mode(self) -> str:
        if PLATFORM_ONLY_MODE:
            return 'platform'
        mode = self._data.get('api_mode', 'personal')
        return mode if mode in ('personal', 'platform') else 'personal'

    @property
    def has_api_access(self) -> bool:
        if self.api_mode == 'platform':
            return bool(str(self.license.get('api_access_token', '')).strip())
        if not self.custom_base_url or not self.custom_model:
            return False
        if self.custom_full_url:
            parsed = urlparse(self.custom_base_url)
            if parsed.scheme.lower() not in ('http', 'https') or not parsed.netloc:
                return False
        return bool(self.api_key.strip())

    @property
    def custom_llm(self) -> dict:
        section = self._data.get('custom_llm')
        if not isinstance(section, dict):
            section = copy.deepcopy(DEFAULT_CONFIG['custom_llm'])
            self._data['custom_llm'] = section
        return section

    @property
    def custom_base_url(self) -> str:
        return str(self.custom_llm.get('base_url', '')).strip()

    @property
    def custom_model(self) -> str:
        return str(self.custom_llm.get('model', '')).strip()

    @property
    def custom_full_url(self) -> bool:
        val = self.custom_llm.get('full_url', False)
        if isinstance(val, str):
            return val.strip().lower() in ('1', 'true', 'yes', 'on')
        return bool(val)

    @property
    def custom_display_name(self) -> str:
        return str(self.custom_llm.get('display_name') or '').strip()[:64]

    @property
    def license(self) -> dict:
        return self._data['license']

    @property
    def asr(self) -> dict:
        return self._data['asr']

    @property
    def llm(self) -> dict:
        return self._data['llm']

    @property
    def vad(self) -> dict:
        return self._data['vad']

    @property
    def overlay(self) -> dict:
        return self._data['overlay']

    @property
    def audio(self) -> dict:
        return self._data['audio']

    @property
    def interview_draft(self) -> dict:
        draft = self._data.get('interview_draft')
        if not isinstance(draft, dict):
            draft = copy.deepcopy(DEFAULT_CONFIG['interview_draft'])
            self._data['interview_draft'] = draft
        return draft

    @property
    def sample_rate(self) -> int:
        return self._data['audio']['sample_rate']

    @property
    def channels(self) -> int:
        return self._data['audio']['channels']

    @property
    def block_size(self) -> int:
        return self._data['audio']['block_size']

    @property
    def audio_sources(self) -> str:
        """音频源模式：mic / loopback / both。"""
        mode = self._data.get('audio_sources', 'both')
        if mode not in ('mic', 'loopback', 'both'):
            return 'both'
        return mode


# 全局单例
config = Config()
