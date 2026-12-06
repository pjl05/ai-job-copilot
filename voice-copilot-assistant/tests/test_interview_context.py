import unittest

from core.interview_context import InterviewContext


class InterviewContextTest(unittest.TestCase):
    def test_keeps_single_letter_english_hotwords(self):
        context = InterviewContext()
        context.replace('简历', '岗位', '摘要', ['R', 'C', '无', 'SQL'])

        self.assertEqual(context.asr_hotwords(), 'R，C，SQL')

    def test_new_background_clears_previous_history(self):
        context = InterviewContext()
        context.replace('旧简历', '旧岗位', '旧分析', ['旧公司'])
        context.add_exchange('旧问题', '旧回答')

        context.replace('新简历', '新岗位', '新分析', ['新公司', 'Python'])

        self.assertEqual(context.snapshot(), ('新简历', '新岗位'))
        self.assertEqual(context.analysis_snapshot(), ('新分析', ['新公司', 'Python']))
        self.assertEqual(context.history_snapshot(), [])
        self.assertEqual(context.asr_hotwords(), '新公司，Python')

    def test_clear_removes_all_session_memory(self):
        context = InterviewContext()
        context.replace('简历', '岗位', '分析', ['项目名称'])
        context.add_exchange('问题', '回答')

        context.clear()

        self.assertFalse(context.has_content)
        self.assertEqual(context.snapshot(), ('', ''))
        self.assertEqual(context.analysis_snapshot(), ('', []))
        self.assertEqual(context.history_snapshot(), [])
        self.assertEqual(context.asr_hotwords(), '')


if __name__ == '__main__':
    unittest.main()
