import io
import tempfile
import unittest
import urllib.error
from pathlib import Path

import download_model


class _FakeResponse:
    def __init__(self, payload: bytes, content_length: int | None = None):
        self._buf = io.BytesIO(payload)
        length = len(payload) if content_length is None else content_length
        self.headers = {'Content-Length': str(length)} if length >= 0 else {}

    def read(self, size: int = -1) -> bytes:
        return self._buf.read(size)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class DownloadModelTests(unittest.TestCase):
    def test_download_with_mirror_fallback_and_skip_existing(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / 'models' / 'small'
            calls: list[str] = []

            def fake_opener(req, timeout=30):
                url = req.full_url
                calls.append(url)
                if 'hf-mirror.com' in url and url.endswith('config.json'):
                    raise urllib.error.URLError('mirror unreachable')
                name = url.rsplit('/', 1)[-1]
                return _FakeResponse(f'data:{name}'.encode('utf-8'))

            out = download_model.download_small_model(
                dest,
                source='auto',
                opener=fake_opener,
            )
            self.assertEqual(out, dest)
            for name in download_model.MODEL_FILES:
                self.assertEqual((dest / name).read_text(encoding='utf-8'), f'data:{name}')
                self.assertFalse((dest / f'{name}.part').exists())

            # config.json 回退到了 huggingface.co
            self.assertIn(
                'https://huggingface.co/Systran/faster-whisper-small/resolve/main/config.json',
                calls,
            )

            # 再次运行应跳过已存在文件，不再发起网络请求
            calls.clear()
            download_model.download_small_model(dest, source='auto', opener=fake_opener)
            self.assertEqual(calls, [])

    def test_incomplete_download_cleans_part_file_and_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / 'models' / 'small'

            def broken_opener(req, timeout=30):
                return _FakeResponse(b'abc', content_length=100)

            with self.assertRaises(RuntimeError):
                download_model.download_small_model(
                    dest,
                    source='huggingface',
                    opener=broken_opener,
                )

            self.assertFalse((dest / 'config.json').exists())
            self.assertFalse((dest / 'config.json.part').exists())


if __name__ == '__main__':
    unittest.main()
