import base64
import hashlib
import importlib.util
import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from update_support import (
    RemoteArtifact,
    UpdateError,
    download_artifact,
    install_model_archive,
    is_newer_version,
    parse_app_manifest,
    parse_model_manifest,
    verify_file_signature,
)


class UpdateManifestTest(unittest.TestCase):
    def test_semver_comparison(self):
        self.assertTrue(is_newer_version('1.0.1', '1.0.0'))
        self.assertTrue(is_newer_version('1.1.0', '1.0.9'))
        self.assertTrue(is_newer_version('1.0.0', '1.0.0-rc.1'))
        self.assertFalse(is_newer_version('1.0.0', '1.0.0'))
        self.assertFalse(is_newer_version('1.0.0-rc.1', '1.0.0'))

    def test_parses_application_manifest(self):
        manifest = {
            'schema': 1,
            'version': '1.2.3',
            'notes': '说明',
            'pub_date': '2026-10-08T00:00:00Z',
            'platforms': {
                'windows-x86_64': {
                    'url': 'https://example.com/setup.exe',
                    'signature': 'signature',
                    'sha256': 'ab' * 32,
                    'size': 123,
                }
            },
        }
        update = parse_app_manifest(manifest)
        self.assertEqual(update.version, '1.2.3')
        self.assertEqual(update.artifact.size, 123)

    def test_rejects_non_https_download(self):
        manifest = {
            'schema': 1,
            'version': '1.2.3',
            'platforms': {
                'windows-x86_64': {
                    'url': 'http://example.com/setup.exe',
                    'signature': 'signature',
                    'sha256': 'ab' * 32,
                    'size': 123,
                }
            },
        }
        with self.assertRaises(UpdateError):
            parse_app_manifest(manifest)

    def test_parses_model_manifest(self):
        release = parse_model_manifest({
            'schema': 1,
            'model': 'small',
            'version': 'small-1',
            'url': 'https://example.com/model.zip',
            'signature': 'signature',
            'sha256': 'cd' * 32,
            'size': 456,
        })
        self.assertEqual(release.version, 'small-1')


class ModelArchiveTest(unittest.TestCase):
    def test_installs_valid_model_atomically(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            archive = root / 'model.zip'
            target = root / 'models' / 'small'
            with zipfile.ZipFile(archive, 'w') as bundle:
                bundle.writestr('model.bin', b'model')
                bundle.writestr('tokenizer.json', json.dumps({'ok': True}))

            install_model_archive(archive, target, 'small-1')

            self.assertEqual((target / 'model.bin').read_bytes(), b'model')
            self.assertEqual(
                (target / '.model-version').read_text(encoding='utf-8').strip(),
                'small-1',
            )

    def test_rejects_zip_path_traversal(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            archive = root / 'bad.zip'
            with zipfile.ZipFile(archive, 'w') as bundle:
                bundle.writestr('../outside.txt', b'bad')
                bundle.writestr('model.bin', b'model')

            with self.assertRaises(UpdateError):
                install_model_archive(archive, root / 'small', 'small-1')
            self.assertFalse((root / 'outside.txt').exists())


@unittest.skipUnless(importlib.util.find_spec('cryptography'), 'cryptography 未安装')
class SignatureTest(unittest.TestCase):
    def test_verifies_digest_signature(self):
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / 'artifact.bin'
            path.write_bytes(b'test artifact')
            key = Ed25519PrivateKey.generate()
            digest = __import__('hashlib').sha256(path.read_bytes()).digest()
            signature = key.sign(
                b'face-assistant-artifact-v1\0'
                b'app:1.0.0:windows-x86_64\0' + digest
            )
            public_raw = key.public_key().public_bytes(
                encoding=serialization.Encoding.Raw,
                format=serialization.PublicFormat.Raw,
            )

            verify_file_signature(
                path,
                base64.b64encode(signature).decode('ascii'),
                base64.b64encode(public_raw).decode('ascii'),
                'app:1.0.0:windows-x86_64',
            )
            with self.assertRaises(UpdateError):
                verify_file_signature(
                    path,
                    base64.b64encode(signature).decode('ascii'),
                    base64.b64encode(public_raw).decode('ascii'),
                    'app:9.9.9:windows-x86_64',
                )

            path.write_bytes(b'tampered')
            with self.assertRaises(UpdateError):
                verify_file_signature(
                    path,
                    base64.b64encode(signature).decode('ascii'),
                    base64.b64encode(public_raw).decode('ascii'),
                    'app:1.0.0:windows-x86_64',
                )

    def test_downloads_and_verifies_signed_artifact(self):
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

        payload = b'signed download payload'
        digest = hashlib.sha256(payload).digest()
        key = Ed25519PrivateKey.generate()
        signature = key.sign(
            b'face-assistant-artifact-v1\0'
            b'app:1.0.0:windows-x86_64\0' + digest
        )
        public_raw = key.public_key().public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw,
        )
        artifact = RemoteArtifact(
            url='https://example.com/artifact.bin',
            signature=base64.b64encode(signature).decode('ascii'),
            sha256=hashlib.sha256(payload).hexdigest(),
            size=len(payload),
            signed_id='app:1.0.0:windows-x86_64',
        )

        class FakeResponse(io.BytesIO):
            headers = {'Content-Length': str(len(payload))}

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                self.close()

            def geturl(self):
                return artifact.url

        with tempfile.TemporaryDirectory() as temp_dir, patch(
            'update_support.urllib.request.urlopen',
            return_value=FakeResponse(payload),
        ):
            destination = Path(temp_dir) / 'artifact.bin'
            download_artifact(
                artifact,
                destination,
                base64.b64encode(public_raw).decode('ascii'),
            )
            self.assertEqual(destination.read_bytes(), payload)
            self.assertFalse(destination.with_name('artifact.bin.part').exists())


if __name__ == '__main__':
    unittest.main()
