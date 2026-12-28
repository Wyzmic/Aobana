import math
import subprocess
import sys
import threading

from aobana import paths

LIMIT = 16 * 1024 * 1024
SLOTS = threading.BoundedSemaphore(2)


class FfmpegMissing(Exception):
    pass


def _level(gain_db):
    if isinstance(gain_db, bool) or not isinstance(gain_db, (int, float)) or not math.isfinite(gain_db):
        raise ValueError('Invalid gain')
    if not gain_db:
        return []
    chain = f'volume={gain_db:.1f}dB' + (',alimiter=limit=0.989:level=disabled:latency=1' if gain_db > 0 else '')
    return ['-af', chain]


def cut_ogg(path, start, end, timeout=30, gain_db=0.0):
    if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in (start, end)) \
            or start < 0 or end <= start:
        raise ValueError('Invalid bounds')
    return _run(['-ss', f'{start:.3f}', '-i', str(path), '-t', f'{end - start:.3f}'], gain_db, '64k', timeout)


def level_ogg(path, gain_db, timeout=30, start=None, end=None):
    source = [*(['-ss', f'{start:.3f}'] if start else []), '-i', str(path)]
    return _run(source + (['-t', f'{end - (start or 0):.3f}'] if end else []), gain_db, '96k', timeout)


# An export's audio (routes_export): MP3, which every browser and mail program plays, at 64 kbps
# constant, mono, the source's sample rate where MP3 has it
MP3 = ['-ac', '1', '-c:a', 'libmp3lame', '-b:a', '64k', '-id3v2_version', '0', '-write_xing', '0']


def cut_mp3(path, start, end, timeout=30, gain_db=0.0):
    if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in (start, end)) \
            or start < 0 or end <= start:
        raise ValueError('Invalid bounds')
    return _run(['-ss', f'{start:.3f}', '-i', str(path), '-t', f'{end - start:.3f}'], gain_db, None, timeout, MP3)


def level_mp3(path, gain_db, timeout=30):
    return _run(['-i', str(path)], gain_db, None, timeout, MP3)


def _ogg_samples(data):
    at, skip, last = 0, 0, 0
    while data[at:at + 4] == b'OggS' and at + 27 <= len(data):
        position = int.from_bytes(data[at + 6:at + 14], 'little', signed=True)
        body = at + 27 + data[at + 26]
        if data[body:body + 8] == b'OpusHead':
            skip = int.from_bytes(data[body + 10:body + 12], 'little')
        last = max(last, position)
        at = body + sum(data[at + 27:body])
    return max(0, last - skip)


def _is_mp3(data):
    return len(data) > 4 and data[0] == 0xFF and data[1] & 0xE0 == 0xE0


def _run(source, gain_db, bitrate, timeout, codec=None):
    level = _level(gain_db)
    exe = paths.ffmpeg_path()
    if not exe:
        raise FfmpegMissing()
    out = [*codec, '-f', 'mp3'] if codec else ['-c:a', 'libopus', '-b:a', bitrate, '-f', 'ogg']
    cmd = [exe, '-nostdin', '-hide_banner', '-loglevel', 'error', *source, '-map', '0:a:0', '-vn', *level,
           '-fflags', '+bitexact', '-flags:a', '+bitexact', '-map_metadata', '-1', *out, 'pipe:1']
    flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0) if sys.platform == 'win32' else 0
    with SLOTS:
        done = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout, creationflags=flags)
    data = done.stdout
    # A file half copied, or cut short, has nothing at its later lines: that is no clip
    whole = _is_mp3(data) if codec else _ogg_samples(data) > 0
    if done.returncode != 0 or not whole or len(data) > LIMIT:
        raise ValueError('Cut failed')
    return data
