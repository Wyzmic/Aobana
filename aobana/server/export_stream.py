import re
import secrets

# A clip is the base64 of an <audio> tag's src, as every page Aobana wrote holds it; words of a card are
# escaped, so they never hold a tag
TAG = re.compile(rb'<audio\b[^<>]*?\bsrc="data:audio/mpeg;base64,')
NOT_B64 = re.compile(rb'[^A-Za-z0-9+/=]')
CHUNK = 1 << 20


def read_page(path, limit):
    mark = 'aobanaclip' + secrets.token_hex(8) + 'n'
    out, clips, size = [], [], 0
    # buf holds the file from offset at; pos is where the scan stands in it
    buf, pos, at, eof = b'', 0, 0, False
    with open(path, 'rb') as fh:
        while True:
            found = TAG.search(buf, pos)
            if found is None:
                if eof:
                    out.append(buf[pos:])
                    size += len(buf) - pos
                    break
                # An <audio tag may be cut by the read: keep from the last < that is still open
                keep = buf.rfind(b'<', pos)
                if keep < 0 or buf.find(b'>', keep) >= 0:
                    keep = len(buf)
                out.append(buf[pos:keep])
                size += keep - pos
                if size > limit:
                    return None
                piece = fh.read(CHUNK)
                eof = not piece
                at += keep
                buf, pos = buf[keep:] + piece, 0
                continue
            out.append(buf[pos:found.end()])
            size += found.end() - pos
            start = at + found.end()
            stop = NOT_B64.search(buf, found.end())
            while stop is None:
                at += len(buf)
                buf = fh.read(CHUNK)
                if not buf:
                    return None
                stop = NOT_B64.search(buf)
            if buf[stop.start():stop.start() + 1] != b'"':
                return None
            ref = f'{mark}{len(clips)}'.encode('ascii')
            out.append(ref)
            size += len(ref)
            clips.append((start, at + stop.start()))
            pos = stop.start()
            if size > limit:
                return None
    data = b''.join(out)
    if data.count(mark.encode('ascii')) != len(clips):
        return None
    return data.decode('utf-8'), clips, mark


def write_page(fh, text, path, clips, mark):
    data = text.encode('utf-8')
    used, pos = set(), 0
    with open(path, 'rb') as src:
        for found in re.finditer(re.escape(mark.encode('ascii')) + rb'(\d+)', data):
            n = int(found.group(1))
            if n in used or n >= len(clips):
                raise ValueError('a clip written twice, or not of this page')
            used.add(n)
            fh.write(data[pos:found.start()])
            start, end = clips[n]
            src.seek(start)
            left = end - start
            while left:
                piece = src.read(min(CHUNK, left))
                if not piece:
                    raise OSError('the page became shorter while it was updated')
                fh.write(piece)
                left -= len(piece)
            pos = found.end()
        fh.write(data[pos:])
    if len(used) != len(clips):
        raise ValueError('a clip of the page is missing from the new one')
