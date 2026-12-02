"""Fallback SRUM reader: AppResourceUseInfo -> SrumECmd-shaped CSV via dissect.esedb.

SrumECmd uses the host's ESE engine, which cannot open SRUDB.dat from newer Windows
builds on older hosts ("Database engine is incompatible"). dissect.esedb (Apache-2.0,
optional: pip install dissect.esedb) parses the file in pure Python and only reads it.
It does not replay ESE transaction logs, so rows that exist only in SRU*.log are absent
(the same limitation applies to SrumECmd on a dirty database without recovery).

On a SRUDB.dat for which an archived SrumECmd 1.x CSV exists, all 320 rows matched in
Id, Timestamp, ExeInfo, Sid, UserId, AppId, Foreground/BackgroundCycleTime and FaceTime.

usage: python srum_reader.py SRUDB.dat OUTPUT_DIR
"""
import csv
import datetime as dt
import struct
import sys
from pathlib import Path

APP_RESOURCE_USE_INFO = '{D10CA2FE-6FCF-4F6D-848E-B2E99266FA89}'
OUTPUT_NAME = 'dissect_AppResourceUseInfo_Output.csv'
COLUMNS = ['Id', 'Timestamp', 'ExeInfo', 'Sid', 'UserId', 'AppId', 'BackgroundCycleTime',
           'FaceTime', 'ForegroundCycleTime']
OLE_EPOCH = dt.datetime(1899, 12, 30)


def ole_datetime(raw):
    """ESE DateTime column (OLE Automation date, returned as its raw 64-bit integer)."""
    days = struct.unpack('<d', struct.pack('<q', raw))[0]
    return OLE_EPOCH + dt.timedelta(days=days)


def sid_string(blob):
    revision, count = blob[0], blob[1]
    authority = int.from_bytes(blob[2:8], 'big')
    subs = struct.unpack('<%dI' % count, blob[8:8 + 4 * count])
    return 'S-%d-%d' % (revision, authority) + ''.join('-%d' % s for s in subs)


def read_app_resource_use(srudb_path):
    from dissect.esedb import EseDB  # optional dependency

    with open(srudb_path, 'rb') as stream:
        db = EseDB(stream)
        names = {}
        for record in db.table('SruDbIdMapTable').records():
            blob = record.get('IdBlob') or b''
            if record.get('IdType') == 3:  # user SID
                names[record.get('IdIndex')] = sid_string(blob) if blob else ''
            else:  # application / service name, UTF-16LE
                names[record.get('IdIndex')] = blob.decode('utf-16-le', 'replace').rstrip('\x00')
        rows = []
        for record in db.table(APP_RESOURCE_USE_INFO).records():
            rows.append(dict(
                Id=record.get('AutoIncId'),
                Timestamp=ole_datetime(record.get('TimeStamp')).strftime('%Y-%m-%d %H:%M:%S'),  # UTC
                ExeInfo=names.get(record.get('AppId'), ''), Sid=names.get(record.get('UserId'), ''),
                UserId=record.get('UserId'), AppId=record.get('AppId'),
                BackgroundCycleTime=record.get('BackgroundCycleTime'), FaceTime=record.get('FaceTime'),
                ForegroundCycleTime=record.get('ForegroundCycleTime')))
    return rows


def write_app_resource_csv(srudb_path, output_dir):
    """Write OUTPUT_NAME into output_dir (must not exist yet); returns its path."""
    rows = read_app_resource_use(srudb_path)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    target = output_dir / OUTPUT_NAME
    with target.open('x', newline='', encoding='utf-8') as stream:
        writer = csv.DictWriter(stream, COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    return target


if __name__ == '__main__':
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    print(write_app_resource_csv(sys.argv[1], sys.argv[2]))
