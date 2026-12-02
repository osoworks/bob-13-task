import unittest
import zlib
from artifact_tools import decode_blob
from search_helpers import replace_placeholders_recursive

class CoreTests(unittest.TestCase):
    def test_cycle(self):
        self.assertEqual(replace_placeholders_recursive('{a}', {'a':'{a}'}), '({a})')
    def test_blob(self):
        self.assertEqual(decode_blob((b'HEAD'+zlib.compress(b'hello')).hex(),4), b'hello')
    def test_limit(self):
        with self.assertRaises(ValueError):
            decode_blob(zlib.compress(b'x'*100).hex(),limit=10)
    def test_truncation(self):
        with self.assertRaises(ValueError):
            decode_blob(zlib.compress(b'hello')[:-1].hex())
    def test_browser_titles(self):
        from web import simplify_title
        for browser in ('Chrome','Microsoft Edge','Whale'):
            self.assertEqual(simplify_title('Example - '+browser), 'Example')
