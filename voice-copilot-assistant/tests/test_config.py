import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import config as config_module


class ConfigPersistenceTest(unittest.TestCase):
    def test_v8_keeps_inputs_but_requires_new_structured_analysis(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / 'config.json'
            path.write_text(json.dumps({
                'config_version': 7,
                'interview_draft': {
                    'resume_text': '已保存简历',
                    'job_text': '已保存岗位',
                    'analysis_text': '旧版普通摘要',
                    'hotwords': ['旧术语'],
                },
            }, ensure_ascii=False), encoding='utf-8')

            with patch.object(config_module, 'config_path', return_value=path):
                migrated = config_module.Config()

            self.assertEqual(migrated.interview_draft['resume_text'], '已保存简历')
            self.assertEqual(migrated.interview_draft['job_text'], '已保存岗位')
            self.assertEqual(migrated.interview_draft['analysis_text'], '')
            self.assertEqual(migrated.interview_draft['hotwords'], [])
            self.assertEqual(migrated._data['config_version'], 11)
            self.assertEqual(migrated.llm['max_tokens'], 180)

    def test_v9_shortens_only_the_previous_default_answer_budget(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / 'config.json'
            path.write_text(json.dumps({
                'config_version': 8,
                'llm': {'max_tokens': 220},
            }), encoding='utf-8')

            with patch.object(config_module, 'config_path', return_value=path):
                migrated = config_module.Config()

            self.assertEqual(migrated.llm['max_tokens'], 180)
            self.assertEqual(migrated._data['config_version'], 11)

    def test_interview_draft_survives_restart_and_reset_defaults(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / 'config.json'
            with patch.object(config_module, 'config_path', return_value=path):
                first = config_module.Config()
                first.interview_draft.update({
                    'resume_text': '我的简历',
                    'job_text': '目标岗位',
                    'analysis_text': '背景摘要',
                    'hotwords': ['项目甲'],
                })
                first.save()

                restarted = config_module.Config()
                self.assertEqual(
                    restarted.interview_draft['resume_text'],
                    '我的简历',
                )
                self.assertEqual(
                    restarted.interview_draft['hotwords'],
                    ['项目甲'],
                )

                restarted.reset_defaults()
                self.assertEqual(
                    restarted.interview_draft['analysis_text'],
                    '背景摘要',
                )

    def test_v10_adds_isolated_custom_llm_and_enables_dual_mode(self):
        self.assertFalse(config_module.PLATFORM_ONLY_MODE)
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / 'config.json'
            path.write_text(json.dumps({
                'config_version': 9,
                'api_mode': 'platform',
                'llm': {'model': 'deepseek-flash', 'max_tokens': 180},
            }), encoding='utf-8')

            with patch.object(config_module, 'config_path', return_value=path):
                migrated = config_module.Config()

            self.assertEqual(migrated._data['config_version'], 11)
            self.assertEqual(migrated.api_mode, 'platform')
            self.assertEqual(migrated.llm['model'], 'deepseek-flash')
            self.assertEqual(migrated.custom_base_url, 'https://api.deepseek.com/v1')
            self.assertEqual(migrated.custom_model, 'deepseek-chat')
            self.assertFalse(migrated.custom_full_url)
            self.assertEqual(migrated.custom_display_name, '')

    def test_v11_adds_full_url_and_display_name_preserving_custom_llm(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / 'config.json'
            path.write_text(json.dumps({
                'config_version': 10,
                'api_mode': 'personal',
                'api_key': 'sk-old',
                'custom_llm': {
                    'base_url': 'https://api.openai.com/v1',
                    'model': 'gpt-4o-mini',
                },
            }), encoding='utf-8')

            with patch.object(config_module, 'config_path', return_value=path):
                migrated = config_module.Config()

            self.assertEqual(migrated._data['config_version'], 11)
            self.assertEqual(migrated.custom_base_url, 'https://api.openai.com/v1')
            self.assertEqual(migrated.custom_model, 'gpt-4o-mini')
            self.assertFalse(migrated.custom_full_url)
            self.assertEqual(migrated.custom_display_name, '')

    def test_full_url_display_name_validation_and_snapshot_rollback(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / 'config.json'
            with patch.object(config_module, 'config_path', return_value=path):
                cfg = config_module.Config()
                snap = cfg.snapshot()

                cfg._data['api_mode'] = 'personal'
                cfg._data['api_key'] = 'sk-test'
                cfg.custom_llm['full_url'] = True
                cfg.custom_llm['model'] = 'custom-model'
                cfg.custom_llm['display_name'] = '  ' + ('A' * 80) + '  '
                self.assertEqual(len(cfg.custom_display_name), 64)
                self.assertTrue(cfg.custom_full_url)

                # full_url=True 时要求合法的 http/https 地址
                cfg.custom_llm['base_url'] = 'api.example.com/v1/chat/completions'
                self.assertFalse(cfg.has_api_access)

                cfg.custom_llm['base_url'] = 'https://proxy.example.com/custom/chat?v=1'
                self.assertTrue(cfg.has_api_access)

                # snapshot / restore 回滚
                cfg.restore(snap)
                self.assertFalse(cfg.custom_full_url)
                self.assertEqual(cfg.custom_display_name, '')
                self.assertEqual(cfg.custom_base_url, 'https://api.deepseek.com/v1')

    def test_validate_full_endpoint_url(self):
        self.assertEqual(
            config_module.validate_full_endpoint_url(
                '  https://gateway.example.com/openai/chat?api-version=2024  '
            ),
            'https://gateway.example.com/openai/chat?api-version=2024',
        )
        self.assertEqual(
            config_module.validate_full_endpoint_url('http://127.0.0.1:8000/chat'),
            'http://127.0.0.1:8000/chat',
        )
        for bad in ('', 'api.example.com/chat', 'ftp://example.com/chat', 'https://'):
            with self.assertRaises(ValueError):
                config_module.validate_full_endpoint_url(bad)

    def test_has_api_access_for_personal_cloud_and_platform(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / 'config.json'
            with patch.object(config_module, 'config_path', return_value=path):
                cfg = config_module.Config()

                # 云端自定义模式无 key 时不可用
                cfg._data['api_mode'] = 'personal'
                cfg._data['api_key'] = ''
                cfg.custom_llm['base_url'] = 'https://api.deepseek.com/v1'
                cfg.custom_llm['model'] = 'deepseek-chat'
                self.assertFalse(cfg.has_api_access)

                # 填入 key 后可用
                cfg._data['api_key'] = 'sk-test'
                self.assertTrue(cfg.has_api_access)

                # 缺少 model 或 base_url 时不可用
                cfg.custom_llm['model'] = ''
                self.assertFalse(cfg.has_api_access)
                cfg.custom_llm['model'] = 'qwen-plus'
                cfg.custom_llm['base_url'] = ''
                self.assertFalse(cfg.has_api_access)

                # 常见云端服务商同样必须填写 API Key（不再允许本地空 Key）
                cfg.custom_llm['base_url'] = 'https://dashscope.aliyuncs.com/compatible-mode/v1'
                cfg._data['api_key'] = ''
                self.assertFalse(cfg.has_api_access)
                cfg._data['api_key'] = 'sk-qwen'
                self.assertTrue(cfg.has_api_access)

                cfg.custom_llm['base_url'] = 'https://api.moonshot.cn/v1'
                cfg._data['api_key'] = ''
                self.assertFalse(cfg.has_api_access)

                # 平台模式检查 api_access_token
                cfg._data['api_mode'] = 'platform'
                cfg.license['api_access_token'] = ''
                self.assertFalse(cfg.has_api_access)
                cfg.license['api_access_token'] = 'token-123'
                self.assertTrue(cfg.has_api_access)

    def test_normalize_openai_base_url(self):
        self.assertEqual(
            config_module.normalize_openai_base_url('https://api.deepseek.com'),
            'https://api.deepseek.com/v1',
        )
        self.assertEqual(
            config_module.normalize_openai_base_url('https://api.deepseek.com/'),
            'https://api.deepseek.com/v1',
        )
        self.assertEqual(
            config_module.normalize_openai_base_url('https://api.deepseek.com/v1/'),
            'https://api.deepseek.com/v1',
        )
        self.assertEqual(
            config_module.normalize_openai_base_url('api.openai.com'),
            'https://api.openai.com/v1',
        )
        self.assertEqual(
            config_module.normalize_openai_base_url('https://dashscope.aliyuncs.com/compatible-mode'),
            'https://dashscope.aliyuncs.com/compatible-mode/v1',
        )
        self.assertEqual(
            config_module.normalize_openai_base_url('https://dashscope.aliyuncs.com/compatible-mode/v1/'),
            'https://dashscope.aliyuncs.com/compatible-mode/v1',
        )
        self.assertEqual(
            config_module.normalize_openai_base_url('https://api.moonshot.cn'),
            'https://api.moonshot.cn/v1',
        )
        self.assertEqual(
            config_module.normalize_openai_base_url('https://api.siliconflow.cn/'),
            'https://api.siliconflow.cn/v1',
        )
        self.assertEqual(
            config_module.normalize_openai_base_url('https://open.bigmodel.cn/api/paas/v4/'),
            'https://open.bigmodel.cn/api/paas/v4',
        )


if __name__ == '__main__':
    unittest.main()
