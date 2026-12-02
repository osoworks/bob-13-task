import hashlib
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class WorkingCopyTests(unittest.TestCase):
    """The GUI must never open evidence in place (SQLite would checkpoint/truncate the WAL)."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _wal_case(self):
        case = self.tmp / 'case'
        case.mkdir()
        db = case / 'ukg.db'
        con = sqlite3.connect(db)
        con.execute('PRAGMA journal_mode=WAL')
        con.execute('PRAGMA wal_autocheckpoint=0')
        con.execute('CREATE TABLE t(x)')
        con.executemany('INSERT INTO t VALUES (?)', [(i,) for i in range(500)])
        con.commit()
        snap = self.tmp / 'evidence'
        snap.mkdir()
        shutil.copyfile(db, snap / 'ukg.db')
        shutil.copyfile(str(db) + '-wal', snap / 'ukg.db-wal')
        con.close()
        return snap / 'ukg.db'

    def test_working_copy_keeps_evidence_bytes(self):
        from main import make_working_copy
        evidence = self._wal_case()
        before = {p.name: digest(p) for p in evidence.parent.iterdir()}
        copy = make_working_copy(str(evidence), str(self.tmp / 'work'), 'ukg.db')
        con = sqlite3.connect(copy)  # read-write open + close checkpoints the *copy*
        self.assertEqual(con.execute('SELECT count(*) FROM t').fetchone()[0], 500)
        con.close()
        after = {p.name: digest(p) for p in evidence.parent.iterdir()}
        self.assertEqual(before, after)

    def test_working_copy_refuses_to_overwrite_source(self):
        from main import make_working_copy
        evidence = self._wal_case()
        with self.assertRaises(ValueError):
            make_working_copy(str(evidence), str(evidence.parent), 'ukg.db')

    def test_artifact_copy_includes_siblings(self):
        from main import make_artifact_copy
        src = self.tmp / 'sru'
        src.mkdir()
        for name in ('SRUDB.dat', 'SRU.log', 'SRU.chk', 'unrelated.txt'):
            (src / name).write_bytes(name.encode())
        out = make_artifact_copy(str(src / 'SRUDB.dat'), str(self.tmp / 'w'), ('*.log', '*.chk'))
        self.assertEqual(sorted(os.listdir(Path(out).parent)), ['SRU.chk', 'SRU.log', 'SRUDB.dat'])

    def test_artifact_copy_never_deletes_input_inside_target(self):
        from main import make_artifact_copy
        work = self.tmp / 'work'
        (work / 'nested').mkdir(parents=True)
        for path in (work / 'SRUDB.dat', work / 'nested' / 'SRUDB.dat'):
            path.write_bytes(b'evidence')
            for dest in (work, work.parent / 'WORK'):  # also case-insensitive on Windows
                if dest.name == 'WORK' and os.name != 'nt':
                    continue
                with self.assertRaises(ValueError):
                    make_artifact_copy(str(path), str(dest), ('*.log',))
                self.assertEqual(path.read_bytes(), b'evidence')

    def test_working_copy_refuses_input_below_target(self):
        from main import make_working_copy
        evidence = self._wal_case()
        nested_parent = evidence.parent.parent
        before = {p.name: digest(p) for p in evidence.parent.iterdir()}
        with self.assertRaises(ValueError):
            make_working_copy(str(evidence), str(nested_parent), 'ukg.db')
        self.assertEqual({p.name: digest(p) for p in evidence.parent.iterdir()}, before)


    def test_wal_pairing_check(self):
        from main import wal_matches_db
        evidence = self._wal_case()
        wal = Path(str(evidence) + '-wal')
        self.assertEqual(wal_matches_db(str(wal), str(evidence)), (True, ''))
        other = self.tmp / 'other.db'  # different page size
        con = sqlite3.connect(other)
        con.execute('PRAGMA page_size=8192')
        con.execute('CREATE TABLE t (x)')
        con.commit()
        con.close()
        ok, reason = wal_matches_db(str(wal), str(other))
        self.assertFalse(ok)
        self.assertIn('페이지 크기', reason)
        broken = self.tmp / 'broken.db-wal'
        raw = bytearray(wal.read_bytes())
        raw[24] ^= 1
        broken.write_bytes(bytes(raw))
        self.assertFalse(wal_matches_db(str(broken), str(evidence))[0])
        junk = self.tmp / 'junk'
        junk.write_bytes(b'not a wal' * 10)
        self.assertFalse(wal_matches_db(str(junk), str(evidence))[0])


class ParseProcessTests(unittest.TestCase):
    def test_no_lost_and_found_yields_empty_table(self):
        tmp = Path(tempfile.mkdtemp())
        try:
            db = tmp / 'rec.db'
            sqlite3.connect(db).close()
            result = subprocess.run([sys.executable, str(ROOT / 'parse_process.py'), str(db)],
                                    capture_output=True)
            self.assertEqual(result.returncode, 0)
            con = sqlite3.connect(db)
            self.assertEqual(con.execute('SELECT count(*) FROM re_WindowCapture').fetchone()[0], 0)
            con.close()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == '__main__':
    unittest.main()
