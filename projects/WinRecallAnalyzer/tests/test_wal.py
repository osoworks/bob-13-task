import struct
import unittest
from wal_audit import checksum

class WalTests(unittest.TestCase):
    def test_checksum_known_words(self):
        self.assertEqual(checksum(struct.pack('<4I',1,2,3,4),'<'),(7,14))
        self.assertEqual(checksum(struct.pack('>4I',1,2,3,4),'>'),(7,14))
