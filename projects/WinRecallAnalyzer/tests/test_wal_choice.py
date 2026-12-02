"""Which WAL is analysed with ukg.db: explicit selection and the automatic sibling get the same check."""
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path


def make_store(folder, rows, page_size=4096):
    """Return ukg.db with a non-empty WAL next to it (copied while the writer is open)."""
    folder.mkdir(parents=True)
    work = folder / '_w.db'
    con = sqlite3.connect(work)
    con.execute('PRAGMA page_size=%d' % page_size)
    con.execute('PRAGMA journal_mode=WAL')
    con.execute('PRAGMA wal_autocheckpoint=0')
    con.execute('CREATE TABLE t(x)')
    con.executemany('INSERT INTO t VALUES (?)', [(i,) for i in range(rows)])
    con.commit()
    shutil.copyfile(work, folder / 'ukg.db')
    shutil.copyfile(str(work) + '-wal', folder / 'ukg.db-wal')
    con.close()
    for leftover in folder.glob('_w.db*'):
        leftover.unlink()
    return folder / 'ukg.db'


class ResolveWalTests(unittest.TestCase):
    def setUp(self):
        from main import resolve_wal
        self.resolve = resolve_wal
        self.tmp = Path(tempfile.mkdtemp())
        self.db = make_store(self.tmp / 'case', 300)
        self.wal = Path(str(self.db) + '-wal')
        self.other = make_store(self.tmp / 'other', 50)           # another case, same page size
        self.big = make_store(self.tmp / 'big', 50, page_size=8192)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def damage(self, path):
        raw = bytearray(path.read_bytes())
        raw[24] ^= 1  # header checksum
        path.write_bytes(bytes(raw))

    # --- selection cancelled: the sibling WAL ------------------------------------------------
    def test_cancel_uses_valid_sibling(self):
        d = self.resolve(str(self.db))
        self.assertEqual((d['action'], d['path']), ('use', str(self.wal)))
        self.assertTrue(d['note'].startswith('auto'))

    def test_cancel_with_damaged_sibling_is_refused(self):  # the branch that skipped the check
        self.damage(self.wal)
        self.assertEqual(self.resolve(str(self.db))['action'], 'refuse')

    def test_cancel_with_foreign_page_size_sibling_is_refused(self):
        shutil.copyfile(str(self.big) + '-wal', self.wal)
        d = self.resolve(str(self.db))
        self.assertEqual(d['action'], 'refuse')
        self.assertIn('페이지 크기', d['reason'])

    def test_cancel_with_empty_sibling_is_accepted(self):
        self.wal.write_bytes(b'')
        d = self.resolve(str(self.db))
        self.assertEqual(d['action'], 'use')
        self.assertIn('빈 WAL', d['note'])

    def test_cancel_without_sibling_means_no_wal(self):
        self.wal.unlink()
        self.assertEqual(self.resolve(str(self.db)), dict(action='use', path=None, note=None))

    # --- explicit selection ---------------------------------------------------------------------
    def test_selecting_the_sibling_or_an_identical_copy(self):
        self.assertEqual(self.resolve(str(self.db), str(self.wal))['action'], 'use')
        copy = self.tmp / 'copy.db-wal'
        shutil.copyfile(self.wal, copy)
        d = self.resolve(str(self.db), str(copy))
        self.assertEqual(d['action'], 'use')
        self.assertIn('동일', d['note'])

    def test_selecting_another_cases_wal_needs_confirmation(self):
        d = self.resolve(str(self.db), str(self.other) + '-wal')
        self.assertEqual(d['action'], 'confirm')

    def test_selection_without_sibling_is_marked_unverifiable(self):
        self.wal.unlink()
        d = self.resolve(str(self.db), str(self.other) + '-wal')
        self.assertEqual(d['action'], 'use')
        self.assertIn('확인할 수 없음', d['note'])

    def test_selected_broken_or_foreign_wal_is_refused(self):
        junk = self.tmp / 'junk'
        junk.write_bytes(b'not a wal' * 20)
        self.assertEqual(self.resolve(str(self.db), str(junk))['action'], 'refuse')
        self.assertEqual(self.resolve(str(self.db), str(self.big) + '-wal')['action'], 'refuse')
        broken = self.tmp / 'broken.db-wal'
        shutil.copyfile(str(self.other) + '-wal', broken)
        self.damage(broken)
        self.assertEqual(self.resolve(str(self.db), str(broken))['action'], 'refuse')


if __name__ == '__main__':
    unittest.main()
