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
            self.assertEqual(migrated._data['config_version'], 10)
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
            self.assertEqual(migrated._data['config_version'], 10)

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

            self.assertEqual(migrated._data['config_version'], 10)
            self.assertEqual(migrated.api_mode, 'platform')
            self.assertEqual(migrated.llm['model'], 'deepseek-flash')
            self.assertEqual(migrated.custom_base_url, 'https://api.deepseek.com/v1')
            self.assertEqual(migrated.custom_model, 'deepseek-chat')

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
