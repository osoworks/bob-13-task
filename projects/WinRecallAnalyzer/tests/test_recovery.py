import contextlib
import io
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path

import recall_recovery as rr

SCHEMA = '''CREATE TABLE "WindowCapture" (
    "Id" INTEGER PRIMARY KEY, "Name" TEXT NOT NULL, "ImageToken" TEXT,
    "IsForeground" INTEGER, "WindowId" INTEGER, "WindowBounds" TEXT,
    "WindowTitle" TEXT, "Properties" BLOB, "TimeStamp" INTEGER NOT NULL,
    "IsProcessed" INTEGER NOT NULL DEFAULT 1, "ActivationUri" TEXT,
    "ActivityId" TEXT, "FallbackUri" TEXT)'''
EVENTS = sorted(rr.EVENTS)


def make_row(i):
    blob = bytes((i * 7 + k) % 256 for k in range(40 + i % 30))
    return (i, EVENTS[i % len(EVENTS)], 'token-%d' % i if i % 3 == 0 else None, i % 2,
            1000 + i, '{"x":%d}' % i, 'Window title %d' % i, blob,
            1_734_678_000_000 + i * 1000, 1, None, None, None)


class RecordTests(unittest.TestCase):
    def test_varint(self):
        self.assertEqual(rr.read_varint(b'\x7f', 0), (127, 1))
        self.assertEqual(rr.read_varint(b'\x81\x00', 0), (128, 2))

    def test_parse_record_rejects_truncated_body(self):
        with self.assertRaises(ValueError):
            rr.parse_record(bytes([3, 0x17, 0x01]) + b'abc')  # 5-byte text declared, 3 present

    def test_shape_filter(self):
        row = list(make_row(5))
        self.assertTrue(rr.looks_like_window_capture(row))
        row[1] = 'SomethingElse'
        self.assertFalse(rr.looks_like_window_capture(row))


class CarveTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _populate(self, con, ids):
        con.execute('PRAGMA secure_delete=OFF')
        con.execute(SCHEMA)
        con.executemany('INSERT INTO WindowCapture VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)',
                        [make_row(i) for i in ids])
        con.commit()

    def _assert_recovers(self, db, wal, deleted):
        found = {c['row'][0]: c for c in rr.candidates(db, wal)}
        for i in deleted:
            self.assertIn(i, found, 'deleted row %d not carved' % i)
            self.assertEqual(found[i]['status'], 'deleted_candidate')
            self.assertEqual(tuple(found[i]['row']), make_row(i))
        self.assertFalse([i for i in found if i not in set(range(1, 301))], 'phantom ids carved')

    def test_rollback_journal_freelist(self):
        db = self.tmp / 'ukg.db'
        con = sqlite3.connect(db)
        self._populate(con, range(1, 301))
        con.execute('DELETE FROM WindowCapture WHERE Id BETWEEN 50 AND 250')
        con.commit()
        con.close()
        raw = db.read_bytes()
        # Rows overwritten by b-tree rebalancing are physically gone. The first cell of
        # each freeblock loses its length/rowid bytes and is deliberately not guessed.
        surviving = [i for i in range(50, 251) if (b'Window title %d' % i) in raw]
        self.assertGreater(len(surviving), 100)
        found = {c['row'][0]: c for c in rr.candidates(db)}
        recovered = [i for i in surviving if i in found]
        self.assertGreaterEqual(len(recovered), 0.95 * len(surviving))
        for i in recovered:
            self.assertEqual(tuple(found[i]['row']), make_row(i))
        self.assertFalse([i for i in found if not 1 <= i <= 300], 'phantom ids carved')

    def test_wal_previous_frames(self):
        db = self.tmp / 'ukg.db'
        con = sqlite3.connect(db)
        con.execute('PRAGMA journal_mode=WAL')
        con.execute('PRAGMA wal_autocheckpoint=0')
        self._populate(con, range(1, 301))
        con.execute('PRAGMA wal_checkpoint(TRUNCATE)')
        con.execute('DELETE FROM WindowCapture WHERE Id > 100')
        con.commit()
        snap = self.tmp / 'snap'
        snap.mkdir()
        shutil.copyfile(db, snap / 'ukg.db')
        shutil.copyfile(str(db) + '-wal', snap / 'ukg.db-wal')
        con.close()
        result = rr.candidates(snap / 'ukg.db', snap / 'ukg.db-wal')
        live = {c['row'][0] for c in result if c['status'] == 'live'}
        self.assertEqual(live, set(range(1, 101)))
        self._assert_recovers(snap / 'ukg.db', snap / 'ukg.db-wal', range(101, 301, 13))

    def _wal_snapshot(self):
        db = self.tmp / 'ukg.db'
        con = sqlite3.connect(db)
        con.execute('PRAGMA journal_mode=WAL')
        con.execute('PRAGMA wal_autocheckpoint=0')
        self._populate(con, range(1, 301))
        con.execute('DELETE FROM WindowCapture WHERE Id > 100')
        con.commit()
        snap = self.tmp / 'snap'
        snap.mkdir()
        shutil.copyfile(db, snap / 'ukg.db')
        shutil.copyfile(str(db) + '-wal', snap / 'ukg.db-wal')
        con.close()
        return snap / 'ukg.db', snap / 'ukg.db-wal'

    def test_wal_frame_status(self):
        db, wal = self._wal_snapshot()
        raw = bytearray(wal.read_bytes())
        page_size = int.from_bytes(raw[8:12], 'big')
        status = rr.wal_frame_status(bytes(raw), page_size)
        self.assertTrue(status and set(status) == {'committed'}, status)
        frame_size = 24 + page_size
        commits = [k for k in range(len(status))
                   if int.from_bytes(raw[32 + k * frame_size + 4:32 + k * frame_size + 8], 'big')]
        self.assertGreater(len(status) - 1, commits[-2] + 1)  # last transaction spans >1 frame
        torn = bytes(raw[:32 + commits[-1] * frame_size])  # crash before the final commit frame
        status = rr.wal_frame_status(torn, page_size)
        self.assertEqual(status[:commits[-2] + 1], ['committed'] * (commits[-2] + 1))
        self.assertEqual(set(status[commits[-2] + 1:]), {'uncommitted'})
        raw[32 + 24 + 100] ^= 0xff  # corrupt frame 0: SQLite rejects it and every later frame
        status = rr.wal_frame_status(bytes(raw), page_size)
        self.assertEqual(set(status), {'unverified'})

    def test_wal_chain_not_reanchored_after_mismatch(self):
        import struct
        ps, salt = 512, struct.pack('>II', 123, 456)
        head = struct.pack('>IIII', 0x377f0682, 3007000, ps, 0) + salt
        seed = rr._wal_checksum(head, 0, 0, False)
        wal = head + struct.pack('>II', *seed)
        for k in range(3):
            data, fh = bytes([k + 1]) * ps, struct.pack('>II', k + 1, 3 if k == 2 else 0)
            seed = rr._wal_checksum(fh + data, *seed, False)
            wal += fh + salt + struct.pack('>II', *seed) + data
        self.assertEqual(rr.wal_frame_status(wal, ps), ['committed'] * 3)
        for frame in range(3):
            bad = bytearray(wal)
            bad[32 + frame * (24 + ps) + 24 + 100] ^= 1
            self.assertEqual(rr.wal_frame_status(bytes(bad), ps),
                             ['uncommitted'] * frame + ['unverified'] * (3 - frame))
        bad = bytearray(wal)
        bad[24] ^= 1  # header checksum wrong: nothing in the current generation is verified
        self.assertEqual(rr.wal_frame_status(bytes(bad), ps), ['unverified'] * 3)

    def test_unverified_wal_rows_are_labelled(self):
        db, wal = self._wal_snapshot()
        raw = bytearray(wal.read_bytes())
        frame_size = 24 + int.from_bytes(raw[8:12], 'big')
        for off in range(32, len(raw), frame_size):
            raw[off + 16:off + 24] = bytes(8)  # every stored frame checksum is wrong
        wal.write_bytes(bytes(raw))
        self.assertEqual(set(rr.wal_frame_status(bytes(raw), frame_size - 24)), {'unverified'})
        result = rr.candidates(db, wal)
        wal_only = [c for c in result if all(s.startswith('wal') for s in c['sources'].split(';'))]
        self.assertTrue(wal_only)
        self.assertTrue(all(c['page_check'] == 'unverified_page' for c in wal_only))
        self.assertTrue(all(c['page_check'] == 'verified_page' for c in result
                            if any(s.startswith('db') for s in c['sources'].split(';'))))

    def test_evaluate_against_snapshot(self):
        before, after = self.tmp / 'before.db', self.tmp / 'after.db'
        con = sqlite3.connect(before)
        self._populate(con, range(1, 301))
        con.close()
        shutil.copyfile(before, after)
        con = sqlite3.connect(after)
        con.execute('PRAGMA secure_delete=OFF')
        con.execute('DELETE FROM WindowCapture')
        con.commit()
        con.close()
        score = rr.evaluate(before, after)
        self.assertEqual(score['ground_truth_rows'], 300)
        self.assertEqual(score['false_positives_within_ground_truth_range'], 0)
        self.assertGreater(score['recovered'], 0)
        self.assertEqual(score['recovered'], score['exact_row_matches_any_version'])
        self.assertEqual(score['recovered'], score['exact_row_matches_selected_version'])

    def test_merge_into_recovered_db(self):
        db = self.tmp / 'ukg.db'
        con = sqlite3.connect(db)
        self._populate(con, range(1, 301))
        con.execute('DELETE FROM WindowCapture WHERE Id > 200')
        con.commit()
        con.close()
        carved = set(rr.best_deleted_versions(db))
        self.assertTrue(carved and carved <= set(range(201, 301)))
        rec = self.tmp / 'rec.db'
        shared = sorted(carved)[:5]  # 3 identical to the carved row, 2 with other content
        con = sqlite3.connect(rec)
        con.execute(rr.RE_WC_SCHEMA)
        insert = 'INSERT INTO re_WindowCapture VALUES (%s)' % ','.join('?' * len(rr.WC_COLUMNS))
        con.executemany(insert, [make_row(i) for i in shared[:3]])
        con.executemany('INSERT INTO re_WindowCapture (Id, Name) VALUES (?, ?)',
                        [(i, 'legacy') for i in shared[3:] + [9999]])  # 9999: legacy-only
        con.commit()
        con.close()
        before = db.read_bytes()
        stats = rr.merge_into_recovered_db(db, None, rec)
        self.assertEqual(db.read_bytes(), before)
        self.assertEqual(stats['found_by_both'], 5)
        self.assertEqual(stats['found_by_both_same_content'], 3)
        self.assertEqual(stats['found_by_both_different_content'], 2)
        self.assertEqual(stats['legacy_only'], 1)
        self.assertEqual(stats['carver_added'], len(carved) - 5)
        self.assertEqual(stats['carver_added_unverified'], 0)  # rollback-journal DB: file pages only
        con = sqlite3.connect(rec)
        sources = {r[0]: r[1:] for r in con.execute(
            'SELECT Id, RecoverySource, PageSourceCheck FROM re_WindowCapture')}
        added = con.execute('SELECT * FROM re_WindowCapture WHERE Id=?', (sorted(carved)[-1],)).fetchone()
        con.close()
        self.assertEqual(sources[9999], ('sqlite_recover', 'sqlite_recover'))
        self.assertEqual(sources[shared[0]], (rr.SOURCE_SAME, 'verified_page'))
        self.assertEqual(sources[shared[4]][0], rr.SOURCE_DIFFERENT)
        self.assertTrue(sources[sorted(carved)[-1]][0].startswith('carver'))
        self.assertEqual(sources[sorted(carved)[-1]][1], 'verified_page')
        expected = list(make_row(sorted(carved)[-1]))
        expected[8] = str(expected[8])  # re_WindowCapture.TimeStamp has TEXT affinity (legacy schema)
        self.assertEqual(list(added[:13]), expected)
        # every carved version and each conflicting .recover row is preserved for review
        con = sqlite3.connect(rec)
        versions = con.execute('SELECT Id, Origin, ShownInRecoveryTable, Name FROM re_WindowCapture_versions').fetchall()
        counts = dict(con.execute('SELECT Id, CarvedVersions FROM re_WindowCapture WHERE CarvedVersions IS NOT NULL'))
        con.close()
        self.assertEqual(stats['version_rows'], len(versions))
        self.assertEqual({v[0] for v in versions if v[1] == 'carver'}, carved)
        self.assertEqual(sorted(v[0] for v in versions if v[1] == 'sqlite_recover'), shared[3:])
        self.assertTrue(all(v[3] == 'legacy' for v in versions if v[1] == 'sqlite_recover'))
        self.assertEqual(set(counts), carved)
        for i in carved:  # exactly one version per Id is the one shown in re_WindowCapture
            self.assertEqual(sum(v[2] for v in versions if v[0] == i), 1)

    def test_related_tables_and_relation_filter(self):
        db = self.tmp / 'ukg.db'
        con = sqlite3.connect(db)
        self._populate(con, range(1, 101))
        con.execute('CREATE TABLE "App" ("Id" INTEGER PRIMARY KEY, "WindowsAppId" TEXT UNIQUE NOT NULL, '
                    '"IconUri" TEXT, "Name" TEXT NOT NULL, "Path" TEXT NOT NULL, "Properties" TEXT)')
        con.execute('CREATE TABLE "Web" ("Id" INTEGER PRIMARY KEY, "Domain" TEXT NOT NULL, '
                    '"Uri" TEXT UNIQUE NOT NULL, "IconUri" TEXT, "Properties" TEXT)')
        con.execute('CREATE TABLE "WindowCaptureAppRelation" ("WindowCaptureId" INTEGER NOT NULL, '
                    '"AppId" INTEGER NOT NULL, PRIMARY KEY(WindowCaptureId, AppId))')
        con.execute('CREATE TABLE "WindowCaptureWebRelation" ("WindowCaptureId" INTEGER NOT NULL, '
                    '"WebId" INTEGER NOT NULL, PRIMARY KEY(WindowCaptureId, WebId))')
        apps = [(1000 + k, r'C:\Apps\tool%d.exe' % k, None, 'Tool %d' % k, r'C:\Apps\tool%d.exe' % k, None)
                for k in range(40)]
        webs = [(2000 + k, 'example%d.org' % k, 'https://example%d.org/page' % k, None, None) for k in range(40)]
        con.executemany('INSERT INTO App VALUES (?,?,?,?,?,?)', apps)
        con.executemany('INSERT INTO Web VALUES (?,?,?,?,?)', webs)
        con.executemany('INSERT INTO WindowCaptureAppRelation VALUES (?,?)', [(i, 1000 + i % 40) for i in range(1, 101)])
        con.executemany('INSERT INTO WindowCaptureWebRelation VALUES (?,?)', [(i, 2000 + i % 40) for i in range(1, 101)])
        con.commit()
        for table in ('WindowCaptureAppRelation', 'WindowCaptureWebRelation', 'App', 'Web'):
            con.execute('DELETE FROM %s' % table)
        con.commit()
        con.close()
        related = rr.related_candidates(db)
        self.assertGreater(len(related['App']), 0)
        self.assertGreater(len(related['Web']), 0)
        for i, row in related['App'].items():
            self.assertEqual(tuple(row), apps[i - 1000])
        for i, row in related['Web'].items():
            self.assertEqual(tuple(row), webs[i - 2000])
        for pair in related['AppRelation']:
            self.assertEqual(pair[1], 1000 + pair[0] % 40)
        for pair in related['WebRelation']:
            self.assertEqual(pair[1], 2000 + pair[0] % 40)

    def test_inputs_unchanged_and_no_overwrite(self):
        db = self.tmp / 'ukg.db'
        con = sqlite3.connect(db)
        self._populate(con, range(1, 50))
        con.close()
        before = db.read_bytes()
        out = self.tmp / 'out.csv'
        with contextlib.redirect_stdout(io.StringIO()):
            rr.main(['carve', str(db), str(out)])
        self.assertEqual(db.read_bytes(), before)
        self.assertEqual(sorted(p.name for p in self.tmp.iterdir()), ['out.csv', 'ukg.db'])
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            rr.main(['carve', str(db), str(out)])


class IntegrityTests(unittest.TestCase):
    def test_missing_tokenizer_is_isolated(self):
        tmp = Path(tempfile.mkdtemp())
        try:
            db = tmp / 'ukg.db'
            con = sqlite3.connect(db)
            con.execute(SCHEMA)
            con.execute("CREATE VIRTUAL TABLE T USING fts5(a, tokenize='unicode61')")
            con.execute("INSERT INTO T VALUES ('hello')")
            con.commit()
            con.execute('PRAGMA writable_schema=ON')
            con.execute("UPDATE sqlite_master SET sql=replace(sql,'unicode61','msft_icu') WHERE name='T'")
            con.commit()
            con.close()
            result = rr.structural_integrity(db)
            self.assertTrue(result['integrity_check'][0].startswith('ERROR'))
            self.assertEqual(result['virtual_tables_excluded'], ['T'])
            self.assertEqual(result['structural_integrity_check'], ['ok'])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == '__main__':
    unittest.main()
