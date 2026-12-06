"""一次性验证脚本：配置、导入、模型路径。"""
import sys
sys.path.insert(0, '.')

from config import config
print('=== 配置 ===')
print('api_key:', config.api_key[:10] + '...' if config.api_key else '(空)')
print('asr:', config.asr)
print('overlay:', config.overlay)
print('sample_rate:', config.sample_rate, 'block_size:', config.block_size)

from paths import model_dir
md = model_dir(config.asr['model'])
print('\n=== 模型路径 ===')
print('model_dir:', md)
print('model.bin 存在:', (md / 'model.bin').exists())

print('\n=== 模块导入 ===')
from audio.capture import AudioCapture; print('AudioCapture OK')
from audio.vad import VADSegmenter; print('VADSegmenter OK')
from asr.engine import ASREngine
e = ASREngine()
print('ASR 解析路径:', e._resolve_model_path())
from llm.client import LLMClient; print('LLMClient OK')
from ui.overlay import OverlayWindow; print('OverlayWindow OK')
from ui.settings_window import SettingsWindow; print('SettingsWindow OK')
from core.pipeline import Pipeline; print('Pipeline OK')
print('\n全部通过')
