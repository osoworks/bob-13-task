"""Read-only recovery and validation utilities for Windows Recall ukg.db.

Subcommands
  carve      Carve WindowCapture records from every page of ukg.db and every
             frame of ukg.db-wal (current and previous salt generations),
             including unallocated/freeblock regions of table-leaf pages.
  integrity  Run PRAGMA integrity_check on a disposable copy with the FTS5
             virtual-table definition removed, so the msft_icu tokenizer
             (unavailable outside Windows Recall) does not abort the check.
  evaluate   Score carved rows of an AFTER store against a BEFORE store of the
             same device (ground truth = rows present before deletion).

Evidence files are only opened for reading; SQLite is only ever pointed at
temporary copies. Output files must not already exist.
Format reference: https://www.sqlite.org/fileformat2.html
"""
import argparse
import csv
import json
import shutil
import sqlite3
import struct
import tempfile
from pathlib import Path

WC_COLUMNS = ['Id', 'Name', 'ImageToken', 'IsForeground', 'WindowId', 'WindowBounds',
              'WindowTitle', 'Properties', 'TimeStamp', 'IsProcessed', 'ActivationUri',
              'ActivityId', 'FallbackUri']
EVENTS = frozenset({'ForegroundChangedEvent', 'WindowCaptureEvent', 'WindowChangedEvent',
                    'WindowCreatedEvent', 'WindowDestroyedEvent'})
TS_MIN, TS_MAX = 1_600_000_000_000, 1_900_000_000_000  # epoch milliseconds
WAL_MAGIC = (0x377f0682, 0x377f0683)


# ---------------------------------------------------------------- record layer
def read_varint(buf, pos):
    value = 0
    for k in range(9):
        if pos + k >= len(buf):
            raise IndexError('varint past end of buffer')
        byte = buf[pos + k]
        if k == 8:
            return (value << 8) | byte, pos + 9
        value = (value << 7) | (byte & 0x7f)
        if byte < 0x80:
            return value, pos + k + 1


def serial_size(serial_type):
    if serial_type < 12:
        return (0, 1, 2, 3, 4, 6, 8, 8, 0, 0, 0, 0)[serial_type]
    return (serial_type - 12) // 2 if serial_type % 2 == 0 else (serial_type - 13) // 2


def decode_value(serial_type, raw):
    if serial_type == 0:
        return None
    if 1 <= serial_type <= 6:
        return int.from_bytes(raw, 'big', signed=True)
    if serial_type == 7:
        return struct.unpack('>d', raw)[0]
    if serial_type in (8, 9):
        return serial_type - 8
    if serial_type % 2 == 0:
        return bytes(raw)
    return bytes(raw).decode('utf-8', 'replace')


def parse_record(payload):
    """Decode a SQLite record. Raises ValueError/IndexError on malformed input."""
    header_len, pos = read_varint(payload, 0)
    if header_len < 2 or header_len > len(payload):
        raise ValueError('bad record header length')
    types = []
    while pos < header_len:
        serial_type, pos = read_varint(payload, pos)
        if serial_type in (10, 11):
            raise ValueError('reserved serial type')
        types.append(serial_type)
    if pos != header_len:
        raise ValueError('record header overrun')
    values, body = [], header_len
    for serial_type in types:
        size = serial_size(serial_type)
        if body + size > len(payload):
            raise ValueError('record body truncated')
        values.append(decode_value(serial_type, payload[body:body + size]))
        body += size
    return values


def local_payload_size(payload_len, usable):
    max_local = usable - 35
    if payload_len <= max_local:
        return payload_len
    min_local = ((usable - 12) * 32 // 255) - 23
    k = min_local + ((payload_len - min_local) % (usable - 4))
    return k if k <= max_local else min_local


def looks_like_window_capture(values):
    if not 9 <= len(values) <= len(WC_COLUMNS):
        return False
    ts = values[8]
    return values[1] in EVENTS and isinstance(ts, int) and TS_MIN < ts < TS_MAX


def _text_or_null(value):
    return value is None or isinstance(value, str)


def classify_record(values):
    """Map a decoded record to the Recall table it can belong to, by shape only.

    'Relation' (two positive integers) is ambiguous on its own; callers must confirm
    it against known WindowCapture/App/Web Ids (Recall Ids share one sequence).
    """
    n = len(values)
    if looks_like_window_capture(values):
        return 'WindowCapture'
    if n == 6 and values[0] is None and all(isinstance(values[k], str) and values[k] for k in (1, 4)) \
            and isinstance(values[3], str) and _text_or_null(values[2]) and _text_or_null(values[5]):
        return 'App'
    if n == 5 and values[0] is None and isinstance(values[1], str) and isinstance(values[2], str) \
            and '://' in values[2] and _text_or_null(values[3]) and _text_or_null(values[4]):
        return 'Web'
    if n == 2 and all(type(v) is int and 0 < v < 1 << 40 for v in values):
        return 'Relation'
    return None


# ------------------------------------------------------------------ page layer
def _read_cell(page, offset, usable, pages):
    payload_len, pos = read_varint(page, offset)
    rowid, pos = read_varint(page, pos)
    local = local_payload_size(payload_len, usable)
    data = bytes(page[pos:pos + local])
    if local < payload_len:
        overflow = struct.unpack('>I', page[pos + local:pos + local + 4])[0]
        seen = set()
        while overflow and len(data) < payload_len and overflow in pages and overflow not in seen:
            seen.add(overflow)
            opage = pages[overflow]
            data += opage[4:4 + min(usable - 4, payload_len - len(data))]
            overflow = struct.unpack('>I', opage[:4])[0]
    return rowid, data, payload_len


def _scan_region(page, start, end, usable, pages, region):
    for offset in range(start, end - 3):
        try:
            rowid, data, payload_len = _read_cell(page, offset, usable, pages)
            if not 3 <= payload_len < 200_000:
                continue
            values = parse_record(data)
        except (ValueError, IndexError, struct.error):
            continue
        table = classify_record(values)
        if table:
            yield table, region, rowid, values, len(data) >= payload_len


def carve_page(page, pgno, usable, pages):
    """Yield (table, region, rowid, values, complete) for Recall-shaped records."""
    hdr = 100 if pgno == 1 else 0
    if len(page) < hdr + 12:
        return
    page_type = page[hdr]
    if page_type == 0x05:  # table interior: old leaf content may survive in the gap
        ncell = struct.unpack('>H', page[hdr + 3:hdr + 5])[0]
        content_start = struct.unpack('>H', page[hdr + 5:hdr + 7])[0] or 65536
        yield from _scan_region(page, hdr + 12 + 2 * ncell, min(content_start, usable),
                                usable, pages, 'unallocated')
        return
    if page_type in (0x02, 0x0A):  # index pages hold no table records
        return
    if page_type != 0x0D:  # freelist trunk or otherwise overwritten header
        yield from _scan_region(page, hdr + 8, usable, usable, pages, 'non_btree')
        return
    ncell = struct.unpack('>H', page[hdr + 3:hdr + 5])[0]
    content_start = struct.unpack('>H', page[hdr + 5:hdr + 7])[0] or 65536
    for k in range(ncell):
        try:
            offset = struct.unpack('>H', page[hdr + 8 + 2 * k:hdr + 10 + 2 * k])[0]
            rowid, data, payload_len = _read_cell(page, offset, usable, pages)
            values = parse_record(data)
        except (ValueError, IndexError, struct.error):
            continue
        table = classify_record(values)
        if table:
            yield table, 'cell', rowid, values, len(data) >= payload_len
    regions, seen = [], set()
    freeblock = struct.unpack('>H', page[hdr + 1:hdr + 3])[0]
    while freeblock and freeblock not in seen and freeblock + 4 <= usable:
        seen.add(freeblock)
        nxt, size = struct.unpack('>HH', page[freeblock:freeblock + 4])
        regions.append((freeblock, min(freeblock + size, usable)))
        freeblock = nxt
    regions.append((hdr + 8 + 2 * ncell, min(content_start, usable)))
    for start, end in regions:
        yield from _scan_region(page, start, end, usable, pages, 'unallocated')


def _wal_checksum(data, s0, s1, big_endian):
    words = struct.unpack(('>' if big_endian else '<') + '%dI' % (len(data) // 4), data)
    for k in range(0, len(words), 2):
        s0 = (s0 + words[k] + s1) & 0xffffffff
        s1 = (s1 + words[k + 1] + s0) & 0xffffffff
    return s0, s1


def wal_frame_status(wal, page_size):
    """Classify every WAL frame as 'committed', 'uncommitted' or 'unverified'.

    Current generation (header salt): as in SQLite, the cumulative checksum chain
    starts at the WAL header; after the first mismatch every later frame of that
    generation is 'unverified'. Older generations: their chain start was overwritten,
    so the chain is anchored once, at the stored checksum of the first surviving frame
    of that salt run (that frame itself stays 'unverified'), and is never re-anchored
    after a mismatch. 'committed': in an intact chain and followed in it by a commit
    frame. 'uncommitted': in an intact chain but no later commit (SQLite would ignore
    it). 'unverified': everything else. Older-generation results are therefore weaker
    than current-generation ones: they cannot detect damage to the anchor frame.
    """
    big_endian = struct.unpack('>I', wal[:4])[0] & 1
    salt = wal[16:24]
    header_ck = struct.unpack('>II', wal[24:32])
    header_ok = _wal_checksum(wal[:24], 0, 0, big_endian) == header_ck
    seed, run_salt, broken = header_ck, salt, not header_ok
    frame_size = 24 + page_size
    checks = []
    for frame in range((len(wal) - 32) // frame_size):
        off = 32 + frame * frame_size
        head = wal[off:off + 24]
        frame_salt, stored = head[8:16], struct.unpack('>II', head[16:24])
        if frame_salt != run_salt:  # start of a surviving older-generation run: anchor once
            ok, broken = None, False
        elif broken:
            ok = None
        else:
            ok = _wal_checksum(head[:8] + wal[off + 24:off + frame_size], *seed, big_endian) == stored
            broken = not ok
        commit = struct.unpack('>I', head[4:8])[0] != 0
        checks.append((ok, commit, frame_salt))
        seed, run_salt = stored, frame_salt
    status = ['unverified'] * len(checks)
    committed_ahead = False
    for frame in range(len(checks) - 1, -1, -1):  # walk back so commits propagate to earlier frames
        ok, commit, frame_salt = checks[frame]
        nxt = checks[frame + 1] if frame + 1 < len(checks) else None
        if not (nxt and nxt[0] is True and nxt[2] == frame_salt):
            committed_ahead = False  # chain ends after this frame
        if ok is True:
            committed_ahead = committed_ahead or commit
            status[frame] = 'committed' if committed_ahead else 'uncommitted'
        else:
            committed_ahead = False
    return status


def carve(db_path, wal_path=None, tables=('WindowCapture',)):
    """Return raw carved hits from ukg.db and (optionally) its WAL for the given tables."""
    db = Path(db_path).read_bytes()
    if db[:16] != b'SQLite format 3\x00':
        raise ValueError('Not a SQLite database: %s' % db_path)
    usable = struct.unpack('>H', db[16:18])[0]
    usable = 65536 if usable == 1 else usable
    usable -= db[20]  # reserved bytes per page
    page_size = usable + db[20]
    pages = {n + 1: db[n * page_size:(n + 1) * page_size] for n in range(len(db) // page_size)}
    hits = []
    for pgno, page in pages.items():
        for table, region, rowid, values, complete in carve_page(page, pgno, usable, pages):
            if table in tables:
                hits.append(dict(table=table, source='db', generation='', frame='', page=pgno,
                                 region=region, rowid=rowid, values=values, complete=complete))
    if wal_path and Path(wal_path).exists():
        wal = Path(wal_path).read_bytes()
        if len(wal) >= 32 and struct.unpack('>I', wal[:4])[0] in WAL_MAGIC:
            wal_page = struct.unpack('>I', wal[8:12])[0]
            if wal_page != page_size:
                raise ValueError('WAL page size %d != DB page size %d' % (wal_page, page_size))
            salt = wal[16:24]
            frame_size = 24 + page_size
            frame_status = wal_frame_status(wal, page_size)
            for frame in range((len(wal) - 32) // frame_size):
                off = 32 + frame * frame_size
                pgno = struct.unpack('>I', wal[off:off + 4])[0]
                generation = 'current' if wal[off + 8:off + 16] == salt else 'previous'
                page = wal[off + 24:off + frame_size]
                overlay = dict(pages)
                overlay[pgno] = page
                for table, region, rowid, values, complete in carve_page(page, pgno, usable, overlay):
                    if table in tables:
                        hits.append(dict(table=table, source='wal', generation=generation, frame=frame,
                                         frame_status=frame_status[frame], page=pgno, region=region,
                                         rowid=rowid, values=values, complete=complete))
    return hits


def hit_verified(hit):
    """Page bytes come from the database file or a checksummed, committed WAL frame.

    This qualifies where the page came from, not the record: a record carved from
    unallocated space of a verified page is still a deleted-record candidate.
    """
    return hit['source'] == 'db' or hit.get('frame_status') == 'committed'


# ------------------------------------------------------------- sqlite helpers
def _disposable_copy(db_path, tmp, wal_path=None):
    """Copy DB (+ WAL: explicit path, else the <db>-wal sibling) into tmp."""
    src = Path(db_path)
    dst = Path(tmp) / 'copy.db'
    shutil.copyfile(src, dst)
    wal = Path(wal_path) if wal_path else src.with_name(src.name + '-wal')
    if wal.exists():
        shutil.copyfile(wal, dst.with_name('copy.db-wal'))
    return dst


RELATED_TABLES = ('WindowCapture', 'App', 'Web', 'Relation')


def live_state(db_path, wal_path=None):
    """Live Ids / relation pairs (DB + current WAL), read from a temporary copy."""
    with tempfile.TemporaryDirectory() as tmp:
        con = sqlite3.connect(_disposable_copy(db_path, tmp, wal_path))
        try:
            def fetch(sql):
                try:
                    return {r[0] if len(r) == 1 else tuple(r) for r in con.execute(sql)}
                except sqlite3.Error:
                    return set()
            return dict(
                WindowCapture=fetch('SELECT Id FROM WindowCapture'),
                App=fetch('SELECT Id FROM App'),
                Web=fetch('SELECT Id FROM Web'),
                AppRelation=fetch('SELECT WindowCaptureId, AppId FROM WindowCaptureAppRelation'),
                WebRelation=fetch('SELECT WindowCaptureId, WebId FROM WindowCaptureWebRelation'))
        finally:
            con.close()


def live_ids(db_path, wal_path=None):
    """Ids visible in WindowCapture (DB + current WAL)."""
    return live_state(db_path, wal_path)['WindowCapture']


def structural_integrity(db_path):
    """integrity_check with the FTS5 virtual table definition removed (copy only)."""
    with tempfile.TemporaryDirectory() as tmp:
        copy = _disposable_copy(db_path, tmp)
        con = sqlite3.connect(copy)
        try:
            try:
                original = [r[0] for r in con.execute('PRAGMA integrity_check')]
            except sqlite3.Error as error:
                original = ['ERROR: %s' % error]
            con.execute('PRAGMA wal_checkpoint(TRUNCATE)')
            vtables = [r[0] for r in con.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND sql LIKE 'CREATE VIRTUAL TABLE%'")]
            con.execute('PRAGMA writable_schema=ON')
            con.execute("DELETE FROM sqlite_master WHERE type='table' AND sql LIKE 'CREATE VIRTUAL TABLE%'")
            con.commit()
        finally:
            con.close()
        con = sqlite3.connect(copy)
        try:
            structural = [r[0] for r in con.execute('PRAGMA integrity_check')]
        finally:
            con.close()
    return dict(integrity_check=original, virtual_tables_excluded=vtables,
                structural_integrity_check=structural)


# ------------------------------------------------------------- summarisation
def _norm(rowid, values):
    row = list(values) + [None] * (len(WC_COLUMNS) - len(values))
    row[0] = rowid  # INTEGER PRIMARY KEY is stored as NULL in the record
    return row


def _tag(hit):
    parts = [hit['source']]
    if hit['generation']:
        parts += [hit['generation'], hit.get('frame_status', '')]
    return '/'.join(p for p in parts + [hit['region']] if p)


def candidates(db_path, wal_path=None, hits=None, live=None):
    """Distinct WindowCapture (Id, values) versions with provenance and live/deleted status.

    page_check is 'verified_page' when at least one copy of this exact version lies on
    a database-file page or in a committed WAL frame, else 'unverified_page'. It
    qualifies where the bytes came from, not whether the record content is correct
    (unallocated space of a genuine page can hold stale or partly overwritten records).
    """
    live = live_ids(db_path, wal_path) if live is None else live
    hits = carve(db_path, wal_path) if hits is None else hits
    merged = {}
    for hit in hits:
        if hit.get('table', 'WindowCapture') != 'WindowCapture':
            continue
        row = _norm(hit['rowid'], hit['values'])
        key = json.dumps([v.hex() if isinstance(v, bytes) else v for v in row], ensure_ascii=False)
        entry = merged.setdefault(key, dict(row=row, sources=set(), complete=False, verified=False))
        entry['sources'].add(_tag(hit))
        entry['complete'] |= hit['complete']
        entry['verified'] |= hit_verified(hit)
    out = []
    for entry in merged.values():
        rowid = entry['row'][0]
        out.append(dict(status='live' if rowid in live else 'deleted_candidate',
                        page_check='verified_page' if entry['verified'] else 'unverified_page',
                        sources=';'.join(sorted(entry['sources'])),
                        complete=entry['complete'], row=entry['row']))
    out.sort(key=lambda e: (e['row'][0], e['status']))
    return out


def related_candidates(db_path, wal_path=None, hits=None, live=None):
    """Deleted App/Web rows and WindowCapture-App/Web relation pairs.

    A relation record is only two integers, so a pair is accepted only when its
    first value is a known (live or carved) WindowCapture Id and its second a known
    App or Web Id. Recall draws all of these Ids from one shared sequence.
    """
    live = live_state(db_path, wal_path) if live is None else live
    hits = carve(db_path, wal_path, RELATED_TABLES) if hits is None else hits

    def best_rows(table):
        best = {}
        for hit in hits:
            if hit['table'] != table or hit['rowid'] in live[table]:
                continue
            row = list(hit['values'])
            row[0] = hit['rowid']
            score = (hit_verified(hit), hit['complete'], sum(v is not None for v in row))
            if row[0] not in best or score > best[row[0]][0]:
                best[row[0]] = (score, row)
        return {i: row for i, (_, row) in best.items()}

    apps, webs = best_rows('App'), best_rows('Web')
    wc_known = live['WindowCapture'] | {h['rowid'] for h in hits if h['table'] == 'WindowCapture'}
    app_known, web_known = live['App'] | set(apps), live['Web'] | set(webs)
    app_rel, web_rel = set(), set()
    for hit in hits:
        if hit['table'] != 'Relation':
            continue
        pair = tuple(hit['values'])
        if pair[0] not in wc_known:
            continue
        if pair[1] in app_known and pair not in live['AppRelation']:
            app_rel.add(pair)
        elif pair[1] in web_known and pair not in live['WebRelation']:
            web_rel.add(pair)
    return dict(App=apps, Web=webs, AppRelation=app_rel, WebRelation=web_rel)


RE_WC_SCHEMA = '''CREATE TABLE IF NOT EXISTS re_WindowCapture (
    Id INTEGER PRIMARY KEY, Name TEXT, ImageToken TEXT, IsForeground BOOLEAN,
    WindowId INTEGER, WindowBounds TEXT, WindowTitle TEXT, Properties TEXT,
    TimeStamp TEXT, IsProcessed BOOLEAN, ActivationUri TEXT, ActivityId TEXT,
    FallbackUri TEXT)'''
RE_RELATED_SCHEMAS = (
    'CREATE TABLE IF NOT EXISTS re_App (Id INTEGER PRIMARY KEY, WindowsAppId TEXT, IconUri TEXT, '
    'Name TEXT, Path TEXT, Properties TEXT)',
    'CREATE TABLE IF NOT EXISTS re_Web (Id INTEGER PRIMARY KEY, Domain TEXT, Uri TEXT, IconUri TEXT, '
    'Properties TEXT)',
    'CREATE TABLE IF NOT EXISTS re_WindowCaptureAppRelation (WindowCaptureId INTEGER, AppId INTEGER, '
    'PRIMARY KEY (WindowCaptureId, AppId))',
    'CREATE TABLE IF NOT EXISTS re_WindowCaptureWebRelation (WindowCaptureId INTEGER, WebId INTEGER, '
    'PRIMARY KEY (WindowCaptureId, WebId))')


def _deleted_versions(cands):
    by_id = {}
    for cand in cands:
        if cand['status'] == 'deleted_candidate':
            by_id.setdefault(cand['row'][0], []).append(cand)
    return by_id


def _pick_best(versions):
    """Prefer verified page sources, then complete payloads, then the most non-NULL fields."""
    return max(versions, key=lambda c: (c['page_check'] == 'verified_page', c['complete'],
                                        sum(v is not None for v in c['row'])))


def best_deleted_versions(db_path, wal_path=None, hits=None, live=None):
    """One version per deleted Id: {Id: (row, sources)}; see _pick_best for the order."""
    return {i: (best['row'], best['sources']) for i, best in (
        (i, _pick_best(v)) for i, v in _deleted_versions(candidates(db_path, wal_path, hits, live)).items())}


def _comparable(value):
    """Undo column-affinity differences between re_WindowCapture and carved records."""
    if isinstance(value, (bytes, type(None))):
        return value
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return str(value)


RE_VERSIONS_SCHEMA = '''CREATE TABLE IF NOT EXISTS re_WindowCapture_versions (
    Id INTEGER, VersionNo INTEGER, Origin TEXT, Name TEXT, ImageToken TEXT, IsForeground,
    WindowId, WindowBounds TEXT, WindowTitle TEXT, Properties, TimeStamp, IsProcessed,
    ActivationUri TEXT, ActivityId TEXT, FallbackUri TEXT, PageSourceCheck TEXT, Sources TEXT,
    PayloadComplete INTEGER, ShownInRecoveryTable INTEGER, PRIMARY KEY (Id, VersionNo))'''
LEGACY_LIVE = 'legacy_wal_page_copy (live in evidence, not deleted)'
LEGACY_NOT_LIVE = 'legacy_wal_page_copy (not live in evidence)'
SOURCE_SAME = 'sqlite_recover+carver'
SOURCE_DIFFERENT = 'sqlite_recover (carver version differs)'


def merge_into_recovered_db(evidence_db, wal_path, recovered_db):
    """Add carved deleted rows to the re_* tables of the GUI's recovered database.

    Rows already produced by the sqlite3 .recover pipeline are kept as they are. They
    are tagged sqlite_recover+carver only when some carved version of the same Id has
    identical column values, otherwise 'sqlite_recover (carver version differs)'.
    Carver-only rows are inserted. PageSourceCheck states whether the carved bytes came
    from a database-file page / committed WAL frame ('verified_page') or only from WAL
    frames failing checksum or commit checks ('unverified_page'); it says nothing about
    content accuracy. Rows found only by .recover are marked 'sqlite_recover'.
    Evidence is read as bytes / via temporary copies.
    """
    hits = carve(evidence_db, wal_path, RELATED_TABLES)
    live = live_state(evidence_db, wal_path)
    versions = _deleted_versions(candidates(evidence_db, wal_path, hits, live['WindowCapture']))
    related = related_candidates(evidence_db, wal_path, hits, live)
    con = sqlite3.connect(recovered_db)
    try:
        con.execute(RE_WC_SCHEMA)
        for ddl in RE_RELATED_SCHEMAS:
            con.execute(ddl)
        columns = [r[1] for r in con.execute('PRAGMA table_info(re_WindowCapture)')]
        for extra in ('RecoverySource', 'PageSourceCheck', 'CarvedVersions'):
            if extra not in columns:
                con.execute('ALTER TABLE re_WindowCapture ADD COLUMN %s %s'
                            % (extra, 'INTEGER' if extra == 'CarvedVersions' else 'TEXT'))
        con.execute(RE_VERSIONS_SCHEMA)
        con.execute("UPDATE re_WindowCapture SET RecoverySource='sqlite_recover' WHERE RecoverySource IS NULL")
        con.execute("UPDATE re_WindowCapture SET PageSourceCheck='sqlite_recover' "
                    "WHERE PageSourceCheck IS NULL")
        shared = [c for c in WC_COLUMNS if c in columns]
        legacy = {r[0]: [_comparable(v) for v in r] for r in con.execute(
            'SELECT %s FROM re_WindowCapture' % ','.join('"%s"' % c for c in shared))}
        legacy_raw = {r[0]: r for r in con.execute(
            'SELECT %s FROM re_WindowCapture' % ','.join('"%s"' % c for c in shared))}
        positions = [WC_COLUMNS.index(c) for c in shared]
        added = same = different = unverified_added = 0
        version_rows = []
        for rowid, cands in versions.items():
            # Keep every carved version (and a conflicting .recover row) for the analyst;
            # re_WindowCapture shows one row per Id, re_WindowCapture_versions shows all.
            match = [c for c in cands if rowid in legacy
                     and [_comparable(c['row'][k]) for k in positions] == legacy[rowid]]
            shown = (match[0] if match else None) if rowid in legacy else _pick_best(cands)
            for number, cand in enumerate(sorted(cands, key=lambda c: c['sources']), 1):
                version_rows.append([rowid, number, 'carver'] + list(cand['row'][1:]) + [
                    cand['page_check'], cand['sources'], int(cand['complete']), int(cand is shown)])
            if rowid in legacy:
                if not match:
                    raw = dict(zip(shared, legacy_raw[rowid]))
                    version_rows.append([rowid, 0, 'sqlite_recover'] + [raw.get(c) for c in WC_COLUMNS[1:]]
                                        + ['sqlite_recover', None, None, 1])
            con.execute('UPDATE re_WindowCapture SET CarvedVersions=? WHERE Id=?', (len(cands), rowid))
            if rowid in legacy:
                if match:
                    page_check = 'verified_page' if any(c['page_check'] == 'verified_page' for c in match) \
                        else 'unverified_page'
                    con.execute('UPDATE re_WindowCapture SET RecoverySource=?, PageSourceCheck=? '
                                'WHERE Id=?', (SOURCE_SAME, page_check, rowid))
                    same += 1
                else:
                    con.execute('UPDATE re_WindowCapture SET RecoverySource=? WHERE Id=?',
                                (SOURCE_DIFFERENT, rowid))
                    different += 1
            else:
                best = shown
                con.execute('INSERT INTO re_WindowCapture (%s, RecoverySource, PageSourceCheck, CarvedVersions) '
                            'VALUES (%s)' % (','.join(WC_COLUMNS), ','.join('?' * (len(WC_COLUMNS) + 3))),
                            list(best['row']) + ['carver (%s)' % best['sources'], best['page_check'], len(cands)])
                added += 1
                unverified_added += best['page_check'] != 'verified_page'
        both = same + different
        con.execute('DELETE FROM re_WindowCapture_versions')
        if version_rows:
            con.executemany('INSERT INTO re_WindowCapture_versions VALUES (%s)' % ','.join('?' * len(version_rows[0])),
                            version_rows)
        multi = sum(1 for cands in versions.values() if len(cands) > 1)

        # Provenance of App/Web/relation rows. The legacy WAL-page step copies whole tables
        # (live rows included); the carver adds deleted rows only. Keep them distinguishable.
        related_tables = (
            ('re_App', ('Id', 'WindowsAppId', 'IconUri', 'Name', 'Path', 'Properties'), ('Id',),
             related['App'].values(), live['App']),
            ('re_Web', ('Id', 'Domain', 'Uri', 'IconUri', 'Properties'), ('Id',),
             related['Web'].values(), live['Web']),
            ('re_WindowCaptureAppRelation', ('WindowCaptureId', 'AppId'), ('WindowCaptureId', 'AppId'),
             sorted(related['AppRelation']), live['AppRelation']),
            ('re_WindowCaptureWebRelation', ('WindowCaptureId', 'WebId'), ('WindowCaptureId', 'WebId'),
             sorted(related['WebRelation']), live['WebRelation']))
        related_added, legacy_related = {}, {}
        for table, cols, key, rows, live_keys in related_tables:
            if 'RecoverySource' not in [r[1] for r in con.execute('PRAGMA table_info(%s)' % table)]:
                con.execute('ALTER TABLE %s ADD COLUMN RecoverySource TEXT' % table)
            existing = con.execute('SELECT %s FROM %s WHERE RecoverySource IS NULL' % (','.join(key), table)).fetchall()
            for k in existing:  # rows written by the legacy step
                k = k[0] if len(k) == 1 else tuple(k)
                tag = LEGACY_LIVE if k in live_keys else LEGACY_NOT_LIVE
                con.execute('UPDATE %s SET RecoverySource=? WHERE %s' % (table, ' AND '.join('%s=?' % c for c in key)),
                            [tag] + list(k if isinstance(k, tuple) else (k,)))
            legacy_related[table] = len(existing)
            before = con.total_changes
            con.executemany('INSERT OR IGNORE INTO %s (%s, RecoverySource) VALUES (%s)'
                            % (table, ','.join(cols), ','.join('?' * (len(cols) + 1))),
                            [list(r) + ['carver (deleted)'] for r in rows])
            related_added[table] = con.total_changes - before
        related_added = dict(App=related_added['re_App'], Web=related_added['re_Web'],
                             AppRelation=related_added['re_WindowCaptureAppRelation'],
                             WebRelation=related_added['re_WindowCaptureWebRelation'])
        con.commit()
    finally:
        con.close()
    return dict(legacy_rows=len(legacy), carved_ids=len(versions), carver_added=added,
                carver_added_unverified=unverified_added, found_by_both=both,
                found_by_both_same_content=same, found_by_both_different_content=different,
                legacy_only=len(legacy) - both, total=len(legacy) + added,
                ids_with_multiple_carved_versions=multi, version_rows=len(version_rows),
                related_added=related_added, legacy_related_rows=legacy_related)


def evaluate(before_db, after_db, after_wal=None):
    """Compare carved deleted records of AFTER with the rows of an earlier snapshot BEFORE."""
    with tempfile.TemporaryDirectory() as tmp:
        con = sqlite3.connect(_disposable_copy(before_db, tmp))
        try:
            truth = {r[0]: list(r) for r in con.execute(
                'SELECT %s FROM WindowCapture' % ','.join('"%s"' % c for c in WC_COLUMNS[:9]))}
            def fetch(sql):
                try:
                    return con.execute(sql).fetchall()
                except sqlite3.Error:  # table absent in this snapshot
                    return []
            truth_related = dict(
                App={r[0]: list(r) for r in fetch('SELECT * FROM App')},
                Web={r[0]: list(r) for r in fetch('SELECT * FROM Web')},
                AppRelation=set(fetch('SELECT WindowCaptureId, AppId FROM WindowCaptureAppRelation')),
                WebRelation=set(fetch('SELECT WindowCaptureId, WebId FROM WindowCaptureWebRelation')))
        finally:
            con.close()
    hits = carve(after_db, after_wal, RELATED_TABLES)
    live = live_state(after_db, after_wal)
    found, verified = {}, set()
    versions = _deleted_versions(candidates(after_db, after_wal, hits, live['WindowCapture']))
    for rowid, cands in versions.items():
        found[rowid] = [c['row'][:9] for c in cands]
        if any(c['page_check'] == 'verified_page' for c in cands):
            verified.add(rowid)
    gt_max = max(truth) if truth else 0
    matched = [i for i in found if i in truth]
    # any_version: some carved version equals the truth (quality of the candidate set);
    # selected: the single version the tool would output (_pick_best) equals the truth.
    exact = sum(any(r == truth[i] for r in found[i]) for i in matched)
    exact_selected = sum(_pick_best(versions[i])['row'][:9] == truth[i] for i in matched)
    mismatched = {}
    for i in matched:
        best = max(found[i], key=lambda r: sum(a == b for a, b in zip(r, truth[i])))
        for col, a, b in zip(WC_COLUMNS, best, truth[i]):
            if a != b:
                mismatched[col] = mismatched.get(col, 0) + 1
    result = dict(ground_truth_rows=len(truth), recovered=len(matched),
                  recall=round(len(matched) / len(truth), 4) if truth else None,
                  exact_row_matches_any_version=exact, exact_row_matches_selected_version=exact_selected,
                  exact_rate_selected_version=round(exact_selected / len(truth), 4) if truth else None,
                  field_mismatches=mismatched,
                  recovered_with_verified_page=sum(1 for i in matched if i in verified),
                  recovered_from_unverified_wal_only=sum(1 for i in matched if i not in verified),
                  # Only Ids up to max(ground truth) can be judged; newer Ids have no ground truth.
                  false_positives_within_ground_truth_range=sum(
                      1 for i in found if i <= gt_max and i not in truth),
                  candidates_newer_than_ground_truth=sum(1 for i in found if i > gt_max),
                  candidates_newer_than_ground_truth_unverified=sum(
                      1 for i in found if i > gt_max and i not in verified))

    related = related_candidates(after_db, after_wal, hits, live)
    all_truth_ids = set(truth) | set(truth_related['App']) | set(truth_related['Web'])
    id_max = max(all_truth_ids) if all_truth_ids else 0
    for table in ('App', 'Web'):
        expected = {i: r for i, r in truth_related[table].items() if i not in live[table]}
        got = related[table]
        result[table] = dict(
            deleted_in_ground_truth=len(expected),
            recovered=sum(1 for i in got if i in expected),
            exact=sum(1 for i in got if i in expected and got[i] == expected[i]),
            false_positives=sum(1 for i in got if i <= id_max and i not in truth_related[table]),
            candidates_newer_than_ground_truth=sum(1 for i in got if i > id_max))
    for table in ('AppRelation', 'WebRelation'):
        expected = truth_related[table] - live[table]
        got = related[table]
        result[table] = dict(
            deleted_in_ground_truth=len(expected), recovered=len(got & expected),
            false_positives=sum(1 for p in got - truth_related[table] if p[0] <= gt_max),
            candidates_newer_than_ground_truth=sum(1 for p in got if p[0] > gt_max))
    return result


# ----------------------------------------------------------------------- CLI
def _wal_for(db_path, explicit):
    if explicit:
        return explicit
    default = Path(str(db_path) + '-wal')
    return default if default.exists() else None


def _write_new(path, writer):
    path = Path(path)
    if path.exists():
        raise FileExistsError('Output already exists: %s' % path)
    with path.open('x', encoding='utf-8-sig', newline='') as stream:
        writer(stream)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest='command', required=True)
    p = sub.add_parser('carve', help='carve WindowCapture records to CSV')
    p.add_argument('db')
    p.add_argument('output_csv')
    p.add_argument('--wal', help='WAL path (default: <db>-wal if present)')
    p.add_argument('--deleted-only', action='store_true')
    p = sub.add_parser('integrity', help='structural integrity check excluding FTS5 tables')
    p.add_argument('db')
    p = sub.add_parser('evaluate', help='score recovery against an earlier snapshot')
    p.add_argument('before_db')
    p.add_argument('after_db')
    p.add_argument('--wal', help='WAL of the AFTER store (default: <after_db>-wal)')
    args = parser.parse_args(argv)

    try:
        if args.command == 'carve':
            rows = candidates(args.db, _wal_for(args.db, args.wal))
            if args.deleted_only:
                rows = [r for r in rows if r['status'] == 'deleted_candidate']

            def write(stream):
                out = csv.writer(stream)
                out.writerow(['status', 'page_check', 'sources', 'complete'] + WC_COLUMNS)
                for r in rows:
                    out.writerow([r['status'], r['page_check'], r['sources'], r['complete']] +
                                 [v.hex() if isinstance(v, bytes) else v for v in r['row']])
            _write_new(args.output_csv, write)
            deleted = len({r['row'][0] for r in rows if r['status'] == 'deleted_candidate'})
            print(json.dumps(dict(versions=len(rows), deleted_candidate_ids=deleted,
                                  output=str(args.output_csv)), indent=2))
        elif args.command == 'integrity':
            print(json.dumps(structural_integrity(args.db), indent=2, ensure_ascii=False))
        else:
            print(json.dumps(evaluate(args.before_db, args.after_db,
                                      _wal_for(args.after_db, args.wal)), indent=2))
    except (OSError, ValueError, sqlite3.Error) as error:
        parser.exit(1, '%s\n' % error)


if __name__ == '__main__':
    main()
