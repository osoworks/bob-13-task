import hashlib
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

import case_workspace as cw


class CaseWorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.out = self.tmp / 'Recover_Output'

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_previous_case_is_preserved_not_overwritten(self):
        (self.out / 'working_copy').mkdir(parents=True)
        (self.out / 'working_copy' / 'ukg.db').write_bytes(b'case one')
        (self.out / 'recovered_with_sqlite_recovery.db').write_bytes(b'result one')
        archived = Path(cw.archive_previous_case(str(self.out)))
        self.assertEqual((archived / 'working_copy' / 'ukg.db').read_bytes(), b'case one')
        self.assertEqual((archived / 'recovered_with_sqlite_recovery.db').read_bytes(), b'result one')
        self.assertEqual(sorted(os.listdir(self.out)), ['cases'])
        (self.out / 'recovered_with_sqlite_recovery.db').write_bytes(b'result two')
        second = Path(cw.archive_previous_case(str(self.out)))
        self.assertNotEqual(archived, second)
        self.assertEqual(len(os.listdir(self.out / 'cases')), 2)
        self.assertIsNone(cw.archive_previous_case(str(self.out)))  # nothing new to move

    def test_manifest_records_hashes_and_leaves_inputs_alone(self):
        evidence = self.tmp / 'evidence'
        evidence.mkdir()
        (evidence / 'ukg.db').write_bytes(b'db bytes')
        (evidence / 'Prefetch').mkdir()
        for name in ('A.pf', 'B.pf'):
            (evidence / 'Prefetch' / name).write_bytes(name.encode())
        before = {p: p.read_bytes() for p in evidence.rglob('*') if p.is_file()}
        cw.start_manifest(str(self.out))
        cw.record_input('ukg.db', str(evidence / 'ukg.db'), str(self.out))
        self.assertEqual(cw.record_input('Prefetch', str(evidence / 'Prefetch'), str(self.out)), 2)
        data = json.loads((self.out / cw.MANIFEST_NAME).read_text(encoding='utf-8'))
        self.assertEqual([i['role'] for i in data['inputs']], ['ukg.db', 'Prefetch', 'Prefetch'])
        self.assertEqual(data['inputs'][0]['sha256'], hashlib.sha256(b'db bytes').hexdigest())
        self.assertEqual({p: p.read_bytes() for p in evidence.rglob('*') if p.is_file()}, before)

    def test_second_instance_is_refused(self):
        first, second = cw.InstanceLock(str(self.out)), cw.InstanceLock(str(self.out))
        self.assertTrue(first.acquire())
        try:
            self.assertFalse(second.acquire())
        finally:
            first.release()
        self.assertTrue(second.acquire())
        second.release()


    def test_manifest_is_recursive_and_checks_working_copy(self):
        src = self.tmp / 'ev'
        (src / 'ImageStore' / 'sub').mkdir(parents=True)
        (src / 'ImageStore' / 'a').write_bytes(b'a')
        (src / 'ImageStore' / 'sub' / 'b').write_bytes(b'b')
        (src / 'ukg.db').write_bytes(b'db')
        good, bad = self.tmp / 'copy_good', self.tmp / 'copy_bad'
        good.write_bytes(b'db')
        bad.write_bytes(b'xx')
        self.assertEqual(cw.record_input('ImageStore', str(src / 'ImageStore'), str(self.out)), 2)
        cw.record_input('ukg.db', str(src / 'ukg.db'), str(self.out), note='n', copy=str(good))
        cw.record_input('ukg.db', str(src / 'ukg.db'), str(self.out), copy=str(bad))
        cw.record_output('result', str(good), str(self.out))
        cw.record_note('no WAL', str(self.out))
        data = json.loads((self.out / cw.MANIFEST_NAME).read_text(encoding='utf-8'))
        db_entries = [i for i in data['inputs'] if i['role'] == 'ukg.db']
        self.assertEqual([i['copy_matches_source'] for i in db_entries], [True, False])
        self.assertEqual(db_entries[0]['note'], 'n')
        self.assertEqual(len(data['outputs']), 1)
        self.assertEqual(data['notes'], ['no WAL'])


if __name__ == '__main__':
    unittest.main()
