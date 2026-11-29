"""Offline integrity and layout checks for the Microsoft SDK adapter."""
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import msvc_sdk


class SdkTests(unittest.TestCase):
    def test_inconsistent_cache_key_cannot_fetch_a_different_manifest(self):
        lock = json.loads(Path(__file__).with_name('windows-sdk.json').read_text())
        lock['channel_item']['payloads'][0]['sha256'] = '0'*64
        with tempfile.TemporaryDirectory() as temporary, \
                patch.object(Path, 'read_bytes', return_value=json.dumps(lock).encode()), \
                patch.object(msvc_sdk, 'fetch_manifest') as fetch:
            with self.assertRaisesRegex(RuntimeError, 'Inconsistent'):
                msvc_sdk.prepare(Path(temporary), Path('cargo-xwin'), 'aarch64')
            fetch.assert_not_called()

    def test_untrusted_download_endpoint_is_rejected(self):
        for url in ['http://download.microsoft.com/file', 'https://foreign.invalid/file',
                    'https://user@download.microsoft.com/file']:
            with self.subTest(url=url), self.assertRaisesRegex(RuntimeError, 'Microsoft'):
                msvc_sdk.microsoft_url(url)

    def test_manifest_tamper_stops_before_any_sdk_setup(self):
        lock = {'package_manifest': {'url': 'https://download.microsoft.com/file',
                                    'bytes': 4, 'sha256': '0'*64}}
        response = io.BytesIO(b'evil')
        response.geturl = lambda: lock['package_manifest']['url']
        with patch('urllib.request.urlopen', return_value=response), \
                self.assertRaisesRegex(RuntimeError, 'checksum mismatch'):
            msvc_sdk.fetch_manifest(lock)

    def test_redirect_outside_microsoft_is_rejected(self):
        lock = {'package_manifest': {'url': 'https://download.microsoft.com/file'}}
        response = io.BytesIO(b'data')
        response.geturl = lambda: 'https://foreign.invalid/file'
        with patch('urllib.request.urlopen', return_value=response), \
                self.assertRaisesRegex(RuntimeError, 'Microsoft'):
            msvc_sdk.fetch_manifest(lock)

    def test_union_preserves_bytes_and_rejects_conflicts(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            a, b, out = root/'a', root/'b', root/'include'
            a.mkdir(); b.mkdir()
            (a/'header.h').write_text('original')
            (b/'header.h').write_text('original')
            msvc_sdk.merge_tree(a, out)
            msvc_sdk.merge_tree(b, out)
            self.assertTrue((out/'header.h').is_symlink())
            self.assertEqual((out/'header.h').read_text(), 'original')
            first = msvc_sdk.inventory(out)
            self.assertEqual(first['files'], 1)
            self.assertEqual(first, msvc_sdk.inventory(out))
            (b/'header.h').write_text('different')
            with self.assertRaisesRegex(RuntimeError, 'Conflicting SDK file'):
                msvc_sdk.merge_tree(b, out)


if __name__ == '__main__':
    unittest.main()
