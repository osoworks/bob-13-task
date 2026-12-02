"""Research helpers: read-only event export and bounded Properties decoding."""
import argparse
import csv
from contextlib import closing
from pathlib import Path
import sqlite3
import zlib


def decode_blob(hex_text, skip_bytes=0, limit=16 * 1024 * 1024):
    data = bytes.fromhex(hex_text)
    if skip_bytes < 0 or skip_bytes >= len(data):
        raise ValueError('Header offset is outside the input')
    decoder = zlib.decompressobj()
    result = decoder.decompress(data[skip_bytes:], limit + 1)
    if len(result) > limit or decoder.unconsumed_tail:
        raise ValueError('Decompressed data exceeds the size limit')
    if not decoder.eof:
        raise ValueError('Incomplete zlib stream')
    return result


def export_events(database, output):
    source = Path(database).resolve(strict=True)
    # Exclusive creation prevents accidentally overwriting evidence or exports.
    with closing(sqlite3.connect(source.as_uri() + '?mode=ro', uri=True)) as conn:
        cursor = conn.execute('''
            SELECT wc.TimeStamp, wc.Name AS EventName, wc.WindowTitle,
                   app.Name AS AppName, app.Path AS AppProcess
            FROM WindowCapture wc
            LEFT JOIN WindowCaptureAppRelation rel ON rel.WindowCaptureId = wc.Id
            LEFT JOIN App app ON app.Id = rel.AppId
            ORDER BY wc.TimeStamp, wc.Id
        ''')
        with Path(output).open('x', newline='', encoding='utf-8-sig') as stream:
            writer = csv.writer(stream)
            writer.writerow([column[0] for column in cursor.description])
            writer.writerows(cursor)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    events = commands.add_parser('events')
    events.add_argument('database')
    events.add_argument('output')
    blob = commands.add_parser('blob')
    blob.add_argument('hex_file')
    blob.add_argument('output')
    blob.add_argument('--skip-bytes', type=int, default=0)
    args = parser.parse_args()
    try:
        if args.command == 'events':
            export_events(args.database, args.output)
        else:
            data = decode_blob(Path(args.hex_file).read_text(encoding='utf-8-sig'), args.skip_bytes)
            with Path(args.output).open('xb') as stream:
                stream.write(data)
    except (OSError, ValueError, sqlite3.Error, zlib.error) as error:
        parser.exit(1, f'Error: {error}\n')


if __name__ == '__main__':
    main()
