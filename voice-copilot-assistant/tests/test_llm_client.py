import gzip
import json
import unittest
import sys
from types import SimpleNamespace
from unittest.mock import patch

try:
    import openai  # noqa: F401
except ModuleNotFoundError:
    sys.modules['openai'] = SimpleNamespace(OpenAI=object)

from core.interview_context import InterviewContext
import llm.client as llm_client_module
from llm.client import LLMClient


class FakeCompletions:
    def __init__(self):
        self.request = None

    def create(self, **kwargs):
        self.request = kwargs
        if not kwargs.get('stream'):
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content=(
                    '{"summary":"候选人有三年后端经验",'
                    '"hotwords":["Kubernetes","字节跳动"]}'
                )))]
            )
        return [
            SimpleNamespace(
                choices=[SimpleNamespace(delta=SimpleNamespace(content="回答"))]
            )
        ]


class LlmClientRequestTest(unittest.TestCase):
    def test_decodes_gzip_without_content_encoding_header(self):
        raw = gzip.compress('data: {"answer":"正常"}\n'.encode('utf-8'))

        decoded = LLMClient._decode_platform_body(raw)

        self.assertEqual(decoded, 'data: {"answer":"正常"}\n')

    def test_parses_gzipped_platform_sse_without_retry(self):
        client = LLMClient()
        tokens = []
        sse = (
            'data: {"choices":[{"delta":{"content":"第一"}}]}\n\n'
            'data: {"choices":[{"delta":{"content":"第二"}}]}\n\n'
            'data: [DONE]\n\n'
        ).encode('utf-8')

        class FakeResponse:
            headers = {}

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def read(self):
                return gzip.compress(sse)

        with patch('llm.client.urllib.request.urlopen', return_value=FakeResponse()), patch(
            'llm.client.ensure_device_id', return_value='device-id'
        ), patch('llm.client.server_url', return_value='https://example.test'):
            answer = client._platform_completion(
                [{'role': 'user', 'content': '问题'}],
                220,
                stream=True,
                on_token=tokens.append,
            )

        self.assertEqual(answer, '第一第二')
        self.assertEqual(tokens, ['第一', '第二'])

    def test_platform_request_disables_http_compression(self):
        client = LLMClient()
        body = json.dumps({
            'choices': [{'message': {'content': '回答'}}],
        }).encode('utf-8')

        class FakeResponse:
            headers = {}

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def read(self):
                return body

        captured = {}

        def fake_urlopen(request, timeout):
            captured['request'] = request
            captured['timeout'] = timeout
            return FakeResponse()

        with patch('llm.client.urllib.request.urlopen', side_effect=fake_urlopen), patch(
            'llm.client.ensure_device_id', return_value='device-id'
        ), patch('llm.client.server_url', return_value='https://example.test'):
            answer = client._platform_completion(
                [{'role': 'user', 'content': '问题'}],
                220,
                stream=False,
            )

        self.assertEqual(answer, '回答')
        self.assertEqual(
            captured['request'].get_header('Accept-encoding'),
            'identity',
        )
        self.assertEqual(captured['timeout'], 60)

    def test_flash_request_explicitly_disables_reasoning(self):
        completions = FakeCompletions()
        fake_client = SimpleNamespace(
            chat=SimpleNamespace(completions=completions)
        )
        client = LLMClient()
        client._client = fake_client

        fake_config = SimpleNamespace(
            api_mode="platform",
            llm={"model": "deepseek-flash", "max_tokens": 180},
            custom_base_url="https://api.deepseek.com/v1",
            custom_model="deepseek-chat",
        )
        with patch.object(llm_client_module, "config", fake_config), patch.object(
            LLMClient, "_ensure_client", lambda self: None
        ):
            answer = client.ask_stream("请介绍一下自己", lambda _token: None)

        self.assertEqual(answer, "回答")
        self.assertEqual(
            completions.request["extra_body"],
            {
                "thinking": {"type": "disabled"},
                "reasoning_effort": "none",
            },
        )

    def test_custom_mode_omits_extra_body_and_uses_custom_model(self):
        completions = FakeCompletions()
        client = LLMClient()
        client._client = SimpleNamespace(
            chat=SimpleNamespace(completions=completions)
        )
        fake_config = SimpleNamespace(
            api_mode="personal",
            llm={"model": "deepseek-flash", "max_tokens": 180},
            custom_base_url="https://api.openai.com/v1",
            custom_model="gpt-4o-mini",
        )
        with patch.object(llm_client_module, "config", fake_config), patch.object(
            LLMClient, "_ensure_client", lambda self: None
        ):
            answer = client.ask_stream("什么是 GIL", lambda _token: None)

        self.assertEqual(answer, "回答")
        self.assertEqual(completions.request["model"], "gpt-4o-mini")
        self.assertNotIn("extra_body", completions.request)

    def test_ensure_client_rejects_empty_api_key(self):
        fake_config = SimpleNamespace(
            api_mode="personal",
            api_key="   ",
            license={},
            llm={"model": "deepseek-flash", "max_tokens": 180},
            custom_base_url="https://api.deepseek.com/",
            custom_model="deepseek-chat",
        )
        client = LLMClient()
        with patch.object(llm_client_module, "config", fake_config):
            with self.assertRaises(ValueError):
                client._ensure_client()

    def test_ensure_client_normalizes_cloud_url_and_rebuilds_on_model_change(self):
        created_calls = []

        def fake_openai(**kwargs):
            created_calls.append(kwargs)
            return SimpleNamespace(kwargs=kwargs)

        fake_config = SimpleNamespace(
            api_mode="personal",
            api_key="sk-cloud-1",
            license={},
            llm={"model": "deepseek-flash", "max_tokens": 180},
            custom_base_url="https://dashscope.aliyuncs.com/compatible-mode/",
            custom_model="qwen-plus",
        )
        client = LLMClient()
        with patch.object(llm_client_module, "config", fake_config), patch.object(
            llm_client_module, "OpenAI", side_effect=fake_openai
        ):
            client._ensure_client()
            first_sig = client._client_signature

            # 模型变更后签名应更新并重建客户端
            fake_config.custom_model = "qwen-turbo"
            client._ensure_client()
            second_sig = client._client_signature

        self.assertEqual(len(created_calls), 2)
        self.assertEqual(created_calls[0]["api_key"], "sk-cloud-1")
        self.assertEqual(
            created_calls[0]["base_url"],
            "https://dashscope.aliyuncs.com/compatible-mode/v1",
        )
        self.assertNotEqual(first_sig, second_sig)

    def test_ask_stream_skips_chunks_without_choices(self):
        class ChunkEdgeCompletions:
            def create(self, **_kwargs):
                return [
                    SimpleNamespace(choices=[]),
                    SimpleNamespace(choices=None),
                    SimpleNamespace(choices=[SimpleNamespace(delta=None)]),
                    SimpleNamespace(
                        choices=[SimpleNamespace(delta=SimpleNamespace(content="有效内容"))]
                    ),
                ]

        client = LLMClient()
        client._client = SimpleNamespace(
            chat=SimpleNamespace(completions=ChunkEdgeCompletions())
        )
        tokens = []
        with patch.object(LLMClient, "_ensure_client", lambda self: None):
            answer = client.ask_stream("测试问题", tokens.append)

        self.assertEqual(answer, "有效内容")
        self.assertEqual(tokens, ["有效内容"])

    def test_analyze_background_uses_custom_model_without_extra_body(self):
        completions = FakeCompletions()
        client = LLMClient()
        client._client = SimpleNamespace(
            chat=SimpleNamespace(completions=completions)
        )
        fake_config = SimpleNamespace(
            api_mode="personal",
            llm={"model": "deepseek-flash", "max_tokens": 180},
            custom_base_url="https://api.siliconflow.cn/v1",
            custom_model="Qwen/Qwen2.5-7B-Instruct",
        )
        with patch.object(llm_client_module, "config", fake_config), patch.object(
            LLMClient, "_ensure_client", lambda self: None
        ):
            summary, hotwords = client.analyze_background("简历", "岗位")

        self.assertEqual(summary, "候选人有三年后端经验")
        self.assertEqual(hotwords, ["Kubernetes", "字节跳动"])
        self.assertEqual(completions.request["model"], "Qwen/Qwen2.5-7B-Instruct")
        self.assertNotIn("extra_body", completions.request)

    def test_test_connection_validates_key_and_calls_completions(self):
        with self.assertRaises(ValueError):
            LLMClient.test_connection("", "sk-test", "deepseek-chat")
        with self.assertRaises(ValueError):
            LLMClient.test_connection("https://api.deepseek.com/v1", "", "deepseek-chat")
        with self.assertRaises(ValueError):
            LLMClient.test_connection("https://api.moonshot.cn/v1", "   ", "moonshot-v1-8k")
        with self.assertRaises(ValueError):
            LLMClient.test_connection("https://api.deepseek.com/v1", "sk-test", "")

        completions = FakeCompletions()
        captured = {}

        def fake_openai(**kwargs):
            captured.update(kwargs)
            return SimpleNamespace(chat=SimpleNamespace(completions=completions))

        with patch.object(llm_client_module, "OpenAI", side_effect=fake_openai):
            msg = LLMClient.test_connection("https://api.moonshot.cn", "sk-moonshot", "moonshot-v1-8k")

        self.assertIn("连接成功", msg)
        self.assertEqual(captured["api_key"], "sk-moonshot")
        self.assertEqual(captured["base_url"], "https://api.moonshot.cn/v1")
        self.assertEqual(completions.request["model"], "moonshot-v1-8k")
        self.assertNotIn("extra_body", completions.request)

    def test_ensure_client_full_url_mode_updates_signature_and_validates(self):
        created_calls = []

        def fake_openai(**kwargs):
            created_calls.append(kwargs)
            return SimpleNamespace(kwargs=kwargs)

        fake_config = SimpleNamespace(
            api_mode="personal",
            api_key="sk-cloud-1",
            license={},
            llm={"model": "deepseek-flash", "max_tokens": 180},
            custom_base_url="https://api.openai.com/v1",
            custom_model="gpt-4o-mini",
            custom_full_url=False,
        )
        client = LLMClient()
        with patch.object(llm_client_module, "config", fake_config), patch.object(
            llm_client_module, "OpenAI", side_effect=fake_openai
        ):
            client._ensure_client()
            sig_base = client._client_signature
            self.assertFalse(client._use_full_url_http)
            self.assertEqual(len(created_calls), 1)

            # 切换为完整 URL 模式后，签名包含 custom_full_url 且不走 OpenAI SDK 拼接
            fake_config.custom_full_url = True
            fake_config.custom_base_url = "https://proxy.example.com/custom/endpoint"
            client._ensure_client()
            sig_full = client._client_signature

            self.assertNotEqual(sig_base, sig_full)
            self.assertTrue(client._use_full_url_http)
            self.assertIsNone(client._client)
            self.assertEqual(
                client._full_url_endpoint,
                "https://proxy.example.com/custom/endpoint",
            )
            self.assertEqual(len(created_calls), 1)

            # 非 http/https 的完整 URL 应抛出 ValueError
            fake_config.custom_base_url = "proxy.example.com/custom/endpoint"
            with self.assertRaises(ValueError):
                client._ensure_client()

    def test_ask_stream_and_analyze_background_support_full_url(self):
        sse = (
            'data: {"choices":[{"delta":{"content":"完整"}}]}\n\n'
            'data: {"choices":[{"delta":{"content":"地址"}}]}\n\n'
            'data: [DONE]\n\n'
        ).encode('utf-8')
        analysis_json = json.dumps({
            'choices': [{
                'message': {
                    'content': '{"summary":"三年经验","hotwords":["FastAPI"]}'
                }
            }]
        }).encode('utf-8')

        captured_requests = []

        class FakeResponse:
            headers = {}

            def __init__(self, body: bytes):
                self._body = body

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def read(self):
                return self._body

        def fake_urlopen(request, timeout):
            payload = json.loads(request.data.decode('utf-8'))
            captured_requests.append((request, payload, timeout))
            return FakeResponse(sse if payload.get('stream') else analysis_json)

        fake_config = SimpleNamespace(
            api_mode="personal",
            api_key="sk-full-url",
            license={},
            llm={"model": "deepseek-flash", "max_tokens": 180},
            custom_base_url="https://gateway.example.com/api/chat?api-version=2",
            custom_model="custom-llm-id",
            custom_full_url=True,
        )
        client = LLMClient()
        tokens = []
        with patch.object(llm_client_module, "config", fake_config), patch(
            'llm.client.urllib.request.urlopen', side_effect=fake_urlopen
        ):
            answer = client.ask_stream("什么是协程", tokens.append)
            summary, hotwords = client.analyze_background("简历", "岗位")

        self.assertEqual(answer, "完整地址")
        self.assertEqual(tokens, ["完整", "地址"])
        self.assertEqual(summary, "三年经验")
        self.assertEqual(hotwords, ["FastAPI"])
        self.assertEqual(len(captured_requests), 2)
        for req, payload, _timeout in captured_requests:
            self.assertEqual(
                req.full_url,
                "https://gateway.example.com/api/chat?api-version=2",
            )
            self.assertEqual(req.get_header('Authorization'), 'Bearer sk-full-url')
            self.assertEqual(payload['model'], 'custom-llm-id')
            self.assertNotIn('thinking', payload)

    def test_test_connection_supports_full_url(self):
        with self.assertRaises(ValueError):
            LLMClient.test_connection(
                "gateway.example.com/chat", "sk-test", "custom-id", full_url=True
            )

        body = json.dumps({
            'choices': [{'message': {'content': 'OK'}}],
        }).encode('utf-8')
        captured = {}

        class FakeResponse:
            headers = {}

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def read(self):
                return body

        def fake_urlopen(request, timeout):
            captured['url'] = request.full_url
            captured['payload'] = json.loads(request.data.decode('utf-8'))
            captured['auth'] = request.get_header('Authorization')
            captured['timeout'] = timeout
            return FakeResponse()

        with patch('llm.client.urllib.request.urlopen', side_effect=fake_urlopen):
            msg = LLMClient.test_connection(
                "https://my-host.test/v2/completions",
                "sk-custom",
                "custom-id",
                full_url=True,
            )

        self.assertEqual(msg, "连接成功（custom-id）")
        self.assertEqual(captured['url'], "https://my-host.test/v2/completions")
        self.assertEqual(captured['auth'], "Bearer sk-custom")
        self.assertEqual(captured['payload']['model'], "custom-id")
        self.assertEqual(captured['timeout'], 15.0)

    def test_self_intro_uses_personalized_structure_and_larger_budget(self):
        completions = FakeCompletions()
        context = InterviewContext()
        context.replace(
            '候选人原始简历',
            '目标平台研发岗',
            '【可引用的真实证据】\n- 负责订单系统稳定性治理，故障率下降30%。\n\n'
            '【推荐自我介绍】\n我有三年后端经验。',
            ['Java', 'Spring Boot'],
        )
        client = LLMClient(context)
        client._client = SimpleNamespace(
            chat=SimpleNamespace(completions=completions)
        )

        with patch.object(LLMClient, '_ensure_client', lambda self: None):
            answer = client.ask_stream('请简单介绍一下自己', lambda _token: None)

        self.assertEqual(answer, '回答')
        self.assertEqual(completions.request['max_tokens'], 300)
        contents = [item['content'] for item in completions.request['messages']]
        self.assertTrue(any('约60秒' in item for item in contents))
        self.assertTrue(any('推荐自我介绍' in item for item in contents))

    def test_prompt_requires_direct_answer_without_questions(self):
        completions = FakeCompletions()
        client = LLMClient()
        client._client = SimpleNamespace(
            chat=SimpleNamespace(completions=completions)
        )

        with patch.object(LLMClient, '_ensure_client', lambda self: None):
            client.ask_stream('说一下 JVM 内存模型', lambda _token: None)

        prompt = completions.request['messages'][0]['content']
        self.assertIn('第一句话必须直接回答问题', prompt)
        self.assertIn('绝对不要反问', prompt)
        self.assertEqual(completions.request['max_tokens'], 180)

    def test_asr_variant_of_self_intro_is_detected(self):
        self.assertTrue(LLMClient._is_self_introduction_question('做个自我接绍'))
        self.assertFalse(LLMClient._is_self_introduction_question('介绍一下你做的项目'))

    def test_uses_compact_analysis_and_recent_session_history(self):
        completions = FakeCompletions()
        context = InterviewContext()
        context.replace(
            '一份很长的原始简历',
            '一份很长的岗位描述',
            '候选人有三年 Python 后端经验，目标是平台研发岗位。',
            ['Python', 'Kubernetes'],
        )
        context.add_exchange('上一题是什么？', '上一题的回答。')
        client = LLMClient(context)
        client._client = SimpleNamespace(
            chat=SimpleNamespace(completions=completions)
        )

        with patch.object(LLMClient, '_ensure_client', lambda self: None):
            client.ask_stream('现在这一题', lambda _token: None)

        messages = completions.request['messages']
        contents = [message['content'] for message in messages]
        self.assertTrue(any('三年 Python 后端经验' in item for item in contents))
        self.assertFalse(any('一份很长的原始简历' in item for item in contents))
        self.assertEqual(messages[-3]['content'], '上一题是什么？')
        self.assertEqual(messages[-2]['content'], '上一题的回答。')
        self.assertEqual(messages[-1]['content'], '现在这一题')
        self.assertIn('第一人称', messages[0]['content'])
        self.assertIn('不得虚构', messages[0]['content'])

    def test_background_analysis_returns_summary_and_hotwords(self):
        completions = FakeCompletions()
        client = LLMClient()
        client._client = SimpleNamespace(
            chat=SimpleNamespace(completions=completions)
        )

        with patch.object(LLMClient, '_ensure_client', lambda self: None):
            summary, hotwords = client.analyze_background('简历', '岗位')

        self.assertEqual(summary, '候选人有三年后端经验')
        self.assertEqual(hotwords, ['Kubernetes', '字节跳动'])
        self.assertFalse(completions.request['stream'])

    def test_structured_background_keeps_evidence_intro_and_gaps(self):
        summary, hotwords = LLMClient._parse_background_analysis(json.dumps({
            'summary': '三年 Java 后端经验，与目标岗位匹配。',
            'evidence': [
                '在订单项目中负责稳定性治理，故障率下降30%。',
            ],
            'self_intro': '我有三年 Java 后端经验，聚焦高并发系统稳定性。',
            'gaps': ['未说明带队人数'],
            'hotwords': ['Spring Boot', 'MySQL'],
        }, ensure_ascii=False))

        self.assertIn('【可引用的真实证据】', summary)
        self.assertIn('故障率下降30%', summary)
        self.assertIn('【推荐自我介绍】', summary)
        self.assertIn('【信息缺口——不得补造】', summary)
        self.assertEqual(hotwords, ['Spring Boot', 'MySQL'])

    def test_structured_background_keeps_only_six_ranked_evidence_items(self):
        evidence = [f'证据{i}' for i in range(8)]
        summary, _ = LLMClient._parse_background_analysis(json.dumps({
            'summary': '岗位匹配',
            'evidence': evidence,
        }, ensure_ascii=False))

        self.assertIn('证据5', summary)
        self.assertNotIn('证据6', summary)

    def test_only_obvious_fillers_are_ignored_without_api_request(self):
        completions = FakeCompletions()
        client = LLMClient()
        client._client = SimpleNamespace(
            chat=SimpleNamespace(completions=completions)
        )

        with patch.object(LLMClient, '_ensure_client', lambda self: None):
            result = client.ask_stream('嗯。', lambda _token: None)

        self.assertIsNone(result)
        self.assertEqual(client.last_status, 'ignored_filler')
        self.assertIsNone(completions.request)

    def test_garbled_interview_question_is_still_sent(self):
        completions = FakeCompletions()
        client = LLMClient()
        client._client = SimpleNamespace(
            chat=SimpleNamespace(completions=completions)
        )

        with patch.object(LLMClient, '_ensure_client', lambda self: None):
            result = client.ask_stream(
                '数据库中所已失效的原因大概有了些',
                lambda _token: None,
            )

        self.assertEqual(result, '回答')
        self.assertEqual(client.last_status, 'success')
        self.assertNotIn(
            '<IGNORE>',
            completions.request['messages'][0]['content'],
        )
        self.assertEqual(
            completions.request['messages'][-1]['content'],
            '数据库中所已失效的原因大概有了些',
        )


if __name__ == "__main__":
    unittest.main()
