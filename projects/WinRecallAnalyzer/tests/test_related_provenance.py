"""Legacy WAL-page copies and carved deleted App rows stay distinguishable in re_App."""
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path

import recall_recovery as rr
from test_recovery import SCHEMA, make_row


class RelatedProvenanceTests(unittest.TestCase):
    def test_legacy_rows_and_carved_rows_are_tagged(self):
        tmp = Path(tempfile.mkdtemp())
        try:
            db = tmp / 'ukg.db'
            con = sqlite3.connect(db)
            con.execute('PRAGMA secure_delete=OFF')
            con.execute(SCHEMA)
            con.execute('CREATE TABLE "App" ("Id" INTEGER PRIMARY KEY, "WindowsAppId" TEXT UNIQUE NOT NULL, '
                        '"IconUri" TEXT, "Name" TEXT NOT NULL, "Path" TEXT NOT NULL, "Properties" TEXT)')
            for ddl in ('CREATE TABLE "Web" ("Id" INTEGER PRIMARY KEY, "Domain" TEXT NOT NULL, "Uri" TEXT, '
                        '"IconUri" TEXT, "Properties" TEXT)',
                        'CREATE TABLE "WindowCaptureAppRelation" ("WindowCaptureId" INTEGER, "AppId" INTEGER, '
                        'PRIMARY KEY(WindowCaptureId, AppId))',
                        'CREATE TABLE "WindowCaptureWebRelation" ("WindowCaptureId" INTEGER, "WebId" INTEGER, '
                        'PRIMARY KEY(WindowCaptureId, WebId))'):
                con.execute(ddl)
            con.executemany('INSERT INTO WindowCapture VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)',
                            [make_row(i) for i in range(1, 60)])
            apps = [(1000 + k, r'C:\Apps\tool%d.exe' % k, None, 'Tool %d' % k, r'C:\Apps\tool%d.exe' % k, None)
                    for k in range(30)]
            con.executemany('INSERT INTO App VALUES (?,?,?,?,?,?)', apps)
            con.commit()
            con.execute('DELETE FROM App WHERE Id >= 1010')  # 1000-1009 stay live
            con.commit()
            con.close()
            rec = tmp / 'rec.db'
            con = sqlite3.connect(rec)
            con.execute(rr.RE_WC_SCHEMA)
            con.execute('CREATE TABLE re_App (Id INTEGER PRIMARY KEY, WindowsAppId TEXT, IconUri TEXT, '
                        'Name TEXT, Path TEXT, Properties TEXT)')
            # what the legacy step does: copy the (live) App table as seen through the WAL pages
            con.executemany('INSERT INTO re_App VALUES (?,?,?,?,?,?)', apps[:10] + [(5000, 'x', None, 'Gone', 'p', None)])
            con.commit()
            con.close()
            stats = rr.merge_into_recovered_db(db, None, rec)
            con = sqlite3.connect(rec)
            tags = dict(con.execute('SELECT Id, RecoverySource FROM re_App'))
            con.close()
            self.assertEqual(stats['legacy_related_rows']['re_App'], 11)
            self.assertEqual({tags[i] for i in range(1000, 1010)}, {rr.LEGACY_LIVE})
            self.assertEqual(tags[5000], rr.LEGACY_NOT_LIVE)
            carved = [i for i, t in tags.items() if t == 'carver (deleted)']
            self.assertTrue(carved)
            self.assertTrue(all(1010 <= i < 1030 for i in carved))
            self.assertEqual(stats['related_added']['App'], len(carved))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == '__main__':
    unittest.main()
