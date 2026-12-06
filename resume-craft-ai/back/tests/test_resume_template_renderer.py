from __future__ import annotations

import unittest
from io import BytesIO
from zipfile import ZipFile

from docx import Document

from app.core.exceptions import ValidationError
from app.services.resume_template_renderer import render_resume_template


class ResumeTemplateRendererTests(unittest.TestCase):
    def _render(self, renderer_key: str, config: dict | None = None) -> bytes:
        return render_resume_template(
            renderer_key=renderer_key,
            config=config or {},
            basic={"name": "测试用户", "phone": "13800000000"},
            socials=[],
            career_intention="后端开发工程师",
            sections=[
                {"category": "education", "label": "教育背景", "content": "示例大学"}
            ],
            section_order=None,
            photo_bytes=None,
            density="normal",
        )

    def test_all_registered_renderers_create_readable_docx(self) -> None:
        for renderer_key in ("classic_single", "accent_single", "compact_single"):
            with self.subTest(renderer_key=renderer_key):
                payload = self._render(renderer_key)
                document = Document(BytesIO(payload))
                text = "\n".join(paragraph.text for paragraph in document.paragraphs)
                self.assertIn("测试用户", text)
                self.assertIn("示例大学", text)

    def test_admin_color_configuration_is_applied(self) -> None:
        payload = self._render("classic_single", {"primary_color": "315E8A"})
        with ZipFile(BytesIO(payload)) as archive:
            xml = archive.read("word/document.xml").decode("utf-8")
        self.assertIn('w:color w:val="315E8A"', xml)

    def test_unknown_renderer_is_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            self._render("arbitrary.python.path")


if __name__ == "__main__":
    unittest.main()
