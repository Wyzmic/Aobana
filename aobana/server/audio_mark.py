import os
import struct
from functools import lru_cache

from werkzeug.wsgi import ClosingIterator

# Where the description lies in an MP4 file, box in box
PLACE = (b'moov', b'trak', b'mdia', b'minf', b'stbl', b'stsd')
AAC_LC = 2
DEPENDS = 0b10


def _boxes(f, at, end):
    while at + 8 <= end:
        f.seek(at)
        head = f.read(16)
        size, kind = struct.unpack('>I4s', head[:8])
        body = 8
        if size == 1:
            size, body = struct.unpack('>Q', head[8:])[0], 16
        elif size == 0:
            size = end - at
        if size < body:
            return
        yield kind, at + body, min(at + size, end)
        at += size


def _find(f, start, end, names):
    for kind, a, b in _boxes(f, start, end):
        if kind == names[0]:
            if len(names) == 1:
                yield a, b
            else:
                yield from _find(f, a, b, names[1:])


def _part(data, at, tag):
    if data[at] != tag:
        raise ValueError(tag)
    length = 0
    for at in range(at + 1, at + 5):
        length = length << 7 | data[at] & 127
        if data[at] < 128:
            break
    return at + 1, length


def _config(data):
    at = data.find(b'esds')
    if data[12:16] != b'mp4a' or at < 0:
        return None
    at, _ = _part(data, at + 8, 3)
    flags = data[at + 2]
    at += 5 if flags & 128 else 3
    if flags & 64:
        at += 1 + data[at]
    if flags & 32:
        at += 2
    at, _ = _part(data, at, 4)
    return _part(data, at + 13, 5)


@lru_cache(maxsize=1024)
def _look(path, size, mtime_ns):
    with open(path, 'rb') as f:
        for a, b in _find(f, 0, size, PLACE):
            f.seek(a)
            data = f.read(min(b - a, 65536))
            try:
                at, length = _config(data) or (0, 0)
                first, second = data[at], data[at + 1]
            except (IndexError, ValueError):
                continue
            # Room for the promised bits begins at four bytes; a rate written out (15) moves the bit elsewhere
            if 2 <= length < 4 and first >> 3 == AAC_LC and (first & 7) << 1 | second >> 7 != 15 and second & DEPENDS:
                return a + at + 1, second & ~DEPENDS
    return None


def wrong_mark(path):
    try:
        now = os.stat(path)
        return _look(path, now.st_size, now.st_mtime_ns)
    except (OSError, struct.error):
        return None


def _swapped(chunks, at, value):
    for chunk in chunks:
        if 0 <= at < len(chunk):
            chunk = chunk[:at] + bytes([value]) + chunk[at + 1:]
        at -= len(chunk)
        yield chunk


def put_right(response, mark):
    if response.status_code in (200, 206):
        at = mark[0] - (response.content_range.start if response.status_code == 206 else 0)
        sent = response.response
        response.response = ClosingIterator(_swapped(sent, at, mark[1]), sent.close)
    return response
