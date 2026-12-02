"""Validate the current WAL generation; never modify evidence.

Format reference: https://www.sqlite.org/fileformat2.html#walformat
This is validation, not deleted-record recovery.
"""
import argparse
import json
from pathlib import Path
import struct


def checksum(data, endian, state=(0, 0)):
    words = struct.unpack(endian + str(len(data) // 4) + 'I', data)
    a, b = state
    for i in range(0, len(words), 2):
        a = (a + words[i] + b) & 0xffffffff
        b = (b + words[i + 1] + a) & 0xffffffff
    return a, b


def audit(path):
    with Path(path).open('rb') as stream:
        header = stream.read(32)
        if len(header) != 32:
            raise ValueError('Truncated WAL header')
        magic, version, size, sequence, salt1, salt2, c1, c2 = struct.unpack('>8I', header)
        if magic not in (0x377f0682, 0x377f0683) or version != 3007000:
            raise ValueError('Unsupported WAL header')
        if size < 512 or size > 65536 or size & (size - 1):
            raise ValueError('Invalid page size')
        endian = '<' if magic == 0x377f0682 else '>'
        state = checksum(header[:24], endian)
        if state != (c1, c2):
            raise ValueError('WAL header checksum mismatch')
        result = dict(page_size=size, valid_frames=0, commits=0,
                      last_commit_frame=0, stop_reason='end_of_file')
        while True:
            frame = stream.read(24 + size)
            if not frame:
                break
            if len(frame) != 24 + size:
                result['stop_reason'] = 'truncated_frame'
                break
            page, pages, s1, s2, c1, c2 = struct.unpack('>6I', frame[:24])
            if page == 0 or page == 0xffffffff:
                result['stop_reason'] = 'invalid_page_number'
                break
            if (s1, s2) != (salt1, salt2):
                result['stop_reason'] = 'salt_mismatch_or_previous_generation'
                break
            state = checksum(frame[:8] + frame[24:], endian, state)
            if state != (c1, c2):
                result['stop_reason'] = 'checksum_mismatch'
                break
            result['valid_frames'] += 1
            if pages:
                result['commits'] += 1
                result['last_commit_frame'] = result['valid_frames']
        return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('wal')
    args = parser.parse_args()
    try:
        print(json.dumps(audit(args.wal), indent=2))
    except (ValueError, OSError) as error:
        parser.exit(1, str(error) + '\n')
