"""Reproducible recovery experiment on a synthetic Recall-shaped store (no evidence data).

Builds BEFORE/AFTER snapshots of one WAL-mode store with the WindowCapture / App / Web /
relation schema, deletes the earlier captures as Recall's retention cleanup would, keeps
writing new captures, then scores `recall_recovery.py` against the BEFORE snapshot.
All values are fictional and generated from a fixed seed.

usage: python synthetic_eval.py OUTPUT_DIR [--rows N] [--seed S]
OUTPUT_DIR must not exist; it receives before/ and after/ stores and result.json.
The real-data figures in README.md come from private evidence; this script reproduces
the method, not those numbers.
"""
import argparse
import json
import random
import shutil
import sqlite3
from pathlib import Path

import recall_recovery as rr

SCHEMA = '''
CREATE TABLE "WindowCapture" ("Id" INTEGER PRIMARY KEY, "Name" TEXT NOT NULL, "ImageToken" TEXT,
    "IsForeground" INTEGER, "WindowId" INTEGER, "WindowBounds" TEXT, "WindowTitle" TEXT,
    "Properties" BLOB, "TimeStamp" INTEGER NOT NULL, "IsProcessed" INTEGER NOT NULL DEFAULT 1,
    "ActivationUri" TEXT, "ActivityId" TEXT, "FallbackUri" TEXT);
CREATE TABLE "App" ("Id" INTEGER PRIMARY KEY, "WindowsAppId" TEXT UNIQUE NOT NULL, "IconUri" TEXT,
    "Name" TEXT NOT NULL, "Path" TEXT NOT NULL, "Properties" TEXT);
CREATE TABLE "Web" ("Id" INTEGER PRIMARY KEY, "Domain" TEXT NOT NULL, "Uri" TEXT UNIQUE NOT NULL,
    "IconUri" TEXT, "Properties" TEXT);
CREATE TABLE "WindowCaptureAppRelation" ("WindowCaptureId" INTEGER NOT NULL, "AppId" INTEGER NOT NULL,
    PRIMARY KEY (WindowCaptureId, AppId));
CREATE TABLE "WindowCaptureWebRelation" ("WindowCaptureId" INTEGER NOT NULL, "WebId" INTEGER NOT NULL,
    PRIMARY KEY (WindowCaptureId, WebId));
'''
EVENTS = sorted(rr.EVENTS)
APPS = ['Demo Editor', 'Notes', 'Example Browser', 'Mail Client', 'Terminal']


class Store:
    """One store; Ids come from a shared sequence, as in Recall."""

    def __init__(self, path, rng):
        self.rng, self.next_id, self.t = rng, 1, 1_767_225_600_000
        self.con = sqlite3.connect(path)
        self.con.execute('PRAGMA journal_mode=WAL')
        self.con.execute('PRAGMA wal_autocheckpoint=0')
        self.con.execute('PRAGMA secure_delete=OFF')
        self.con.executescript(SCHEMA)
        self.apps = {}
        for name in APPS:
            self.apps[name] = self.new_id()
            self.con.execute('INSERT INTO App VALUES (?,?,?,?,?,?)', (
                self.apps[name], 'demo.%s' % name.lower().replace(' ', ''), None, name,
                r'C:\Program Files\Demo\%s.exe' % name.replace(' ', ''), None))
        self.con.commit()

    def new_id(self):
        self.next_id += 1
        return self.next_id - 1

    def capture(self, k):
        rng = self.rng
        self.t += rng.randint(2_000, 15_000)
        cid, app = self.new_id(), rng.choice(APPS)
        props = bytes(rng.getrandbits(8) for _ in range(rng.choice((40, 300, 1500, 6000))))
        self.con.execute('INSERT INTO WindowCapture VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)', (
            cid, rng.choice(EVENTS), 'token-%06d' % k if rng.random() < 0.5 else None, rng.randint(0, 1),
            rng.randint(1000, 99999), '{"x":%d,"y":%d}' % (rng.randint(0, 1900), rng.randint(0, 1000)),
            '%s - document %d' % (app, k), props, self.t, 1, None, None, None))
        self.con.execute('INSERT INTO WindowCaptureAppRelation VALUES (?,?)', (cid, self.apps[app]))
        if app == 'Example Browser' and rng.random() < 0.6:
            wid = self.new_id()
            self.con.execute('INSERT INTO Web VALUES (?,?,?,?,?)', (wid, 'site%d.example' % k,
                                                                 'https://site%d.example/page' % k, None, None))
            self.con.execute('INSERT INTO WindowCaptureWebRelation VALUES (?,?)', (cid, wid))

    def batch(self, count, start):
        for k in range(start, start + count):
            self.capture(k)
        self.con.commit()


def snapshot(store_path, dest):
    dest.mkdir(parents=True)
    for suffix in ('', '-wal'):
        src = Path(str(store_path) + suffix)
        if src.exists():
            shutil.copyfile(src, dest / ('ukg.db' + suffix))


def run(output_dir, rows=800, seed=13):
    out = Path(output_dir)
    out.mkdir(parents=True)  # refuses an existing folder
    rng = random.Random(seed)
    work = out / '_live'
    work.mkdir()
    store = Store(work / 'ukg.db', rng)
    store.batch(rows, 0)
    store.con.execute('PRAGMA wal_checkpoint(TRUNCATE)')
    store.batch(rows // 4, rows)                   # recent captures only in the WAL
    snapshot(work / 'ukg.db', out / 'before')
    old = [r[0] for r in store.con.execute('SELECT Id FROM WindowCapture ORDER BY Id')]
    for chunk in range(0, len(old), 50):           # retention cleanup in several transactions
        ids = old[chunk:chunk + 50]
        marks = ','.join('?' * len(ids))
        store.con.execute('DELETE FROM WindowCaptureAppRelation WHERE WindowCaptureId IN (%s)' % marks, ids)
        store.con.execute('DELETE FROM WindowCaptureWebRelation WHERE WindowCaptureId IN (%s)' % marks, ids)
        store.con.execute('DELETE FROM WindowCapture WHERE Id IN (%s)' % marks, ids)
        store.con.commit()
    store.con.execute('DELETE FROM Web WHERE Id NOT IN (SELECT WebId FROM WindowCaptureWebRelation)')
    store.con.commit()
    store.con.execute('PRAGMA wal_checkpoint(PASSIVE)')
    store.batch(rows // 8, rows + rows // 4)       # activity continues after the deletion
    snapshot(work / 'ukg.db', out / 'after')
    store.con.close()
    shutil.rmtree(work)
    result = dict(seed=seed, rows_before=len(old),
                  evaluate=rr.evaluate(out / 'before' / 'ukg.db', out / 'after' / 'ukg.db',
                                       out / 'after' / 'ukg.db-wal'))
    (out / 'result.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('output_dir')
    parser.add_argument('--rows', type=int, default=800)
    parser.add_argument('--seed', type=int, default=13)
    args = parser.parse_args()
    print(json.dumps(run(args.output_dir, args.rows, args.seed), indent=2))
