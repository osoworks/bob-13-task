"""The Recovery tab must still run when no WindowCapture row is live (all snapshots deleted).

Earlier versions stopped with "WindowCapture 테이블에서 최소 Id를 가져올 수 없습니다" whenever
MIN(Id) was NULL, although deleted records remained in free pages and the WAL. The tab
code is run in a temporary copy of the program so the repository's Recover_Output is
never written.
"""
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

from test_recovery import SCHEMA, make_row

ROOT = Path(__file__).resolve().parents[1]

RUNNER = textwrap.dedent('''
    import os, shutil, sys
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    app = QApplication([])
    from recovery_table import RecoveryTableWidget
    evidence = sys.argv[1]
    out = os.path.join(os.getcwd(), "Recover_Output")
    os.makedirs(out, exist_ok=True)
    copy = os.path.join(out, "recovered_with_wal.db")
    shutil.copyfile(evidence, copy)            # what main.py does before calling the tab
    w = RecoveryTableWidget()
    w.set_db_paths(evidence, copy)
    print("STATUS=" + w.status_label.text())
    print("ERROR=" + (w.error_label.text() if w.error_label.isVisible() else ""))
    import sqlite3
    con = sqlite3.connect(w.recovered_db_path)
    print("ROWS=%d" % con.execute("SELECT count(*) FROM re_WindowCapture").fetchone()[0])
''')


class AllDeletedRecoveryTests(unittest.TestCase):
    def test_recovery_runs_when_no_capture_is_live(self):
        tmp = Path(tempfile.mkdtemp())
        try:
            evidence = tmp / 'evidence'
            evidence.mkdir()
            db = evidence / 'ukg.db'
            con = sqlite3.connect(db)
            con.execute('PRAGMA journal_mode=WAL')
            con.execute('PRAGMA wal_autocheckpoint=0')
            con.execute('PRAGMA secure_delete=OFF')
            con.execute(SCHEMA)
            con.execute('CREATE TABLE IdTable (NextId INTEGER)')
            con.execute('INSERT INTO IdTable VALUES (1000)')
            con.executemany('INSERT INTO WindowCapture VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)',
                            [make_row(i) for i in range(1, 201)])
            con.commit()
            con.execute('PRAGMA wal_checkpoint(TRUNCATE)')
            con.execute('DELETE FROM WindowCapture')
            con.commit()
            con.execute('PRAGMA wal_checkpoint(PASSIVE)')  # the database file itself has no live row
            shutil.copyfile(db, tmp / 'snap.db')
            shutil.copyfile(str(db) + '-wal', tmp / 'snap.db-wal')
            con.close()
            shutil.copyfile(tmp / 'snap.db', db)
            shutil.copyfile(tmp / 'snap.db-wal', str(db) + '-wal')
            probe = sqlite3.connect('file:%s?mode=ro&immutable=1' % db.as_posix(), uri=True)
            self.assertIsNone(probe.execute('SELECT MIN(Id) FROM WindowCapture').fetchone()[0])
            probe.close()
            before = {p.name: p.read_bytes() for p in evidence.iterdir()}

            app = tmp / 'app'
            app.mkdir()
            for source in ROOT.glob('*.py'):
                shutil.copyfile(source, app / source.name)
            (app / 'run_tab.py').write_text(RUNNER, encoding='utf-8')
            env = dict(os.environ, QT_QPA_PLATFORM='offscreen', PYTHONDONTWRITEBYTECODE='1',
                       PYTHONIOENCODING='utf-8')
            result = subprocess.run([sys.executable, 'run_tab.py', str(db)], cwd=app, env=env,
                                    capture_output=True, text=True, encoding='utf-8', errors='replace',
                                    timeout=300)
            lines = dict(line.split('=', 1) for line in result.stdout.splitlines() if '=' in line
                         and line.split('=', 1)[0] in ('STATUS', 'ERROR', 'ROWS'))
            self.assertNotIn('최소 Id', lines.get('ERROR', '') + result.stdout, result.stdout[-500:])
            self.assertIn(lines.get('STATUS', ''), ('복구 완료.', '부분 복구 완료.'), result.stdout[-800:])
            self.assertGreater(int(lines.get('ROWS', '0')), 0)
            self.assertEqual({p.name: p.read_bytes() for p in evidence.iterdir()}, before)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == '__main__':
    unittest.main()
