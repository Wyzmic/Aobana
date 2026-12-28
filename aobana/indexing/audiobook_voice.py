import array
import re
import subprocess
import sys
import threading
import time
import zlib

from aobana.indexing import audiobook_input as reader

# The book's pace: a line's seconds from its morae and the pauses its text writes (commas, a
# sentence end inside it, …… and ――), fitted per book by least squares on its lines of the book's
# own words; lines further out than PACE_TRIM spreads are left out of the fit, twice.
COMMA = re.compile(r'[、，,]')
INNER_END = re.compile(r'[。！？!?]+(?=.)')
WRITTEN_PAUSE = re.compile(r'[…‥]+|[─―—]{2,}|・{2,}')
SMALL_KANA = frozenset('ゃゅょぁぃぅぇぉゎ')
SYMBOL_READING = 'きごう'
PACE_MIN_LINES, PACE_MIN_MORAE, PACE_TRIM = 200, 3, 3.0
# A subtitle that follows its audio this loosely (the spread of its lines around the pace) is
# left as it is.
PACE_MAX_SPREAD_S = 0.6

# When a quote moves (measured on 40 books and then every book against Whisper):
# it is SHORT_SPREADS spreads and SHORT_S seconds shorter than its text, the voice
# before it is at least VOICE_MIN_S and stands APART_S from the line before, that line is no more
# than OTHER_SPREADS spreads short, and the quote's new length is no more than FIT_SPREADS short of
# its text's.
SHORT_SPREADS, SHORT_S, OTHER_SPREADS, APART_S, FIT_SPREADS, VOICE_MIN_S = 3.0, 0.6, 0.5, 0.4, 1.0, 0.5
# A line may come out longer than its text by this much: a voice that is slow there, a pause it
# writes.
FIT_OVER_SPREADS = 5.0
# A moved edge sits this far outside the voice, as the aligner's own edges do (median 0.17 s).
PAD_S = 0.15

# The voice: silencedetect at -42 dB, silences of 0.15 s or more, each gap read with a margin, many
# gaps to one ffmpeg.
SILENCE_DB, SILENCE_S, WINDOW_MARGIN_S, WINDOW_BATCH = -42, 0.15, 0.4, 24
# Sound shorter than this is not voice (a click, the encoder's first frame).
RUN_MIN_S = 0.05
# ffmpeg 7 names each silencedetect by its place in the chain (Parsed_silencedetect_N); ffmpeg 6 by
# its address alone ([silencedetect @ 0x…], group 1 None), which cannot tell two windows apart
SILENCE_RE = re.compile(r'\[(?:Parsed_silencedetect_(\d+)|silencedetect) @ [^\]]*\] silence_(start|end): '
                        r'(-?\d+(?:\.\d+)?)')


def morae(readings):
    count = 0
    for token in readings.split():
        if token == SYMBOL_READING:
            continue
        count += sum(1 for ch in token if ('ぁ' <= ch <= 'ゖ' or 'ァ' <= ch <= 'ヺ' or ch == 'ー')
                     and ch not in SMALL_KANA)
    return count


def features(text, readings):
    return (float(morae(readings)), float(len(COMMA.findall(text))), float(len(INNER_END.findall(text))),
            float(len(WRITTEN_PAUSE.findall(text))), 1.0)


def _solve(a, b):
    n = len(b)
    m = [list(row) + [b[i]] for i, row in enumerate(a)]
    for col in range(n):
        pivot = max(range(col, n), key=lambda r: abs(m[r][col]))
        if abs(m[pivot][col]) < 1e-9:
            return None
        m[col], m[pivot] = m[pivot], m[col]
        for r in range(n):
            if r != col:
                f = m[r][col] / m[col][col]
                for c in range(col, n + 1):
                    m[r][c] -= f * m[col][c]
    return [m[i][n] / m[i][i] for i in range(n)]


def _fit(samples):
    k = len(samples[0][0])
    used = [j for j in range(k) if any(f[j] for f, _ in samples)]
    a = [[sum(f[i] * f[j] for f, _ in samples) for j in used] for i in used]
    b = [sum(f[i] * y for f, y in samples) for i in used]
    found = _solve(a, b)
    if found is None:
        return None
    coef = [0.0] * k
    for j, value in zip(used, found):
        coef[j] = value
    return coef


def _median(values):
    s = sorted(values)
    n = len(s)
    return (s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2) if n else 0.0


def predict(coef, f):
    return sum(c * x for c, x in zip(coef, f))


def pace(samples):
    if len(samples) < PACE_MIN_LINES:
        return None
    keep = samples
    coef = spread = None
    for _ in range(3):
        coef = _fit(keep)
        if coef is None:
            return None
        res = [y - predict(coef, f) for f, y in keep]
        centre = _median(res)
        spread = 1.4826 * _median([abs(r - centre) for r in res])
        if spread <= 0:
            return None
        keep = [(f, y) for f, y in samples if abs(y - predict(coef, f)) <= PACE_TRIM * spread]
        if len(keep) < PACE_MIN_LINES:
            return None
    return coef, spread


def window_voice(path, windows, ffmpeg, timeout=600):
    out = []
    at, batch = 0, WINDOW_BATCH
    while at < len(windows):
        gaps = windows[at:at + batch]
        read = [(max(0.0, a - WINDOW_MARGIN_S), b + WINDOW_MARGIN_S) for a, b in gaps]
        cmd = [ffmpeg, '-nostdin', '-nostats', '-hide_banner', '-threads', '1']
        for a, b in read:
            cmd += ['-ss', f'{a:.3f}', '-t', f'{b - a:.3f}', '-i', path]
        chain = ';'.join(f'[{i}:a:0]aformat=channel_layouts=mono,silencedetect=n={SILENCE_DB}dB:d={SILENCE_S}[v{i}]'
                         for i in range(len(read)))
        chain += ';' + ''.join(f'[v{i}]' for i in range(len(read))) + f'concat=n={len(read)}:v=0:a=1'
        code, text = reader._ffmpeg(cmd + ['-filter_complex', chain] + reader.AUDIO_ONLY + ['-f', 'null', '-'], timeout)
        if code != 0:
            return None
        found_all = list(SILENCE_RE.finditer(text))
        if len(read) > 1 and any(found.group(1) is None for found in found_all):
            # ffmpeg 6 (Ubuntu 24.04's 6.1): one window a run, whose lines are all its own. Before,
            # no line was read there, so every window read as voice
            batch = 1
            continue
        silences = [[] for _ in read]
        open_at = [None] * len(read)
        for found in found_all:
            # Each window's chain is aformat then silencedetect, so the filters count in pairs
            i = 0 if found.group(1) is None else (int(found.group(1)) - 1) // 2
            t = float(found.group(3))
            if not 0 <= i < len(read):
                continue
            if found.group(2) == 'start':
                open_at[i] = max(0.0, t)
            elif open_at[i] is not None:
                silences[i].append((open_at[i], t))
                open_at[i] = None
        for i, ((a, b), (lo, hi)) in enumerate(zip(read, gaps)):
            if open_at[i] is not None:
                silences[i].append((open_at[i], b - a))
            runs, t = [], 0.0
            for s, e in silences[i]:
                if s > t:
                    runs.append((a + t, a + s))
                t = max(t, e)
            if t < b - a:
                runs.append((a + t, b))
            out.append([(max(x, lo), min(y, hi)) for x, y in runs if min(y, hi) - max(x, lo) >= RUN_MIN_S])
        at += len(gaps)
    return out


# A quote that opens with a pause it writes (「……, 「――) is left as it is: the sound before it may
# be the breath or the sigh that pause writes.
QUOTE_OPEN = ('「', '『')
WRITTEN_OPEN = '…‥―─—・'


def opens_quote(text):
    return text.startswith(QUOTE_OPEN) and len(text) > 1 and text[1] not in WRITTEN_OPEN


def proposals(lines, coef, spread):
    short = [(end - start) / 1000 - predict(coef, features(text, readings))
             for _, start, end, _, text, readings in lines]
    least = APART_S + VOICE_MIN_S
    out = []
    for i in range(len(lines) - 1):
        p, n = lines[i], lines[i + 1]
        if p[0] != n[0] or p[3] or n[3] or (n[1] - p[2]) / 1000 < least:
            continue
        if not opens_quote(n[4]) or not reader.SENTENCE_END.search(p[4]):
            continue
        if short[i + 1] <= -SHORT_SPREADS * spread and short[i + 1] <= -SHORT_S and short[i] >= -OTHER_SPREADS * spread:
            out.append((i, short[i + 1]))
    return out


def decide(gap_start, gap_end, runs, short, spread):
    if not runs or sum(y - x for x, y in runs) < VOICE_MIN_S:
        return None
    first = runs[0][0]
    if first - gap_start < APART_S:
        return None
    edge = max(gap_start, first - PAD_S)
    grown = gap_end - edge
    return edge if -FIT_SPREADS * spread <= short + grown <= FIT_OVER_SPREADS * spread else None


def move(lines, path, ffmpeg):
    times = [(start, end) for _, start, end, *_ in lines]
    if not ffmpeg or not path:
        return times, 0
    samples = [(features(text, readings), (end - start) / 1000) for _, start, end, own, text, readings in lines
               if not own and morae(readings) >= PACE_MIN_MORAE]
    fitted = pace(samples)
    if fitted is None or fitted[1] > PACE_MAX_SPREAD_S:
        return times, 0
    coef, spread = fitted
    wanted = proposals(lines, coef, spread)
    if not wanted:
        return times, 0
    windows = [(lines[i][2] / 1000, lines[i + 1][1] / 1000) for i, _ in wanted]
    voices = window_voice(path, windows, ffmpeg)
    if voices is None:
        return times, 0
    moved = 0
    for (i, short), (lo, hi), runs in zip(wanted, windows, voices):
        edge = decide(lo, hi, runs, short, spread)
        if edge is not None:
            times[i + 1] = (round(edge * 1000), times[i + 1][1])
            moved += 1
    return times, moved


# Where a book is silent: the whole file read once by ffmpeg's silencedetect, at the
# voice's own settings (SILENCE_DB, SILENCE_S). 「指定」 pauses only inside these (audiobook.pauses):
# where a line's subtitle ends before its last sound, or the next starts after its first, the pause
# moves into the silence beside it, and where nothing between two lines is silent it plays on.
# Stop ends it at once (STOP_POLL_S), not when the book is done. The time allowed is several times a
# phone's by the slow command: past it a book would stay without its silence, and nothing would say so.
SILENCE_TIMEOUT_S, SILENCE_TIMEOUT_PER_HOUR_S, STOP_POLL_S = 120, 300, 0.5
WHOLE_SILENCE_RE = re.compile(r'silence_(start|end): (-?\d+(?:\.\d+)?)')
# How far ffmpeg came, in the line it ends with
READ_TO_RE = re.compile(r'time=(\d+):(\d\d):(\d\d(?:\.\d+)?)')
# A book may end this much before its container says, read whole
SHORT_BY_S = 5
# Which command finds it, for what is measured of its pace: 2, all in one thread (silence_command); 1, before that,
# ffmpeg's own reading (silence_command_plain)
SILENCE_WAY = 2


def _ffmpeg_until(cmd, timeout, stop, heard=None):
    flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0) if sys.platform == 'win32' else 0
    try:
        proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                creationflags=flags)
    except (OSError, subprocess.SubprocessError):
        return None, ''
    lines = []

    def drain():
        for line in proc.stderr:
            lines.append(line)
            found = heard and WHOLE_SILENCE_RE.search(line.decode('utf-8', 'replace'))
            if found:
                heard(float(found.group(2)))
    reading = threading.Thread(target=drain, daemon=True)
    reading.start()
    deadline = time.monotonic() + timeout
    while True:
        try:
            proc.wait(timeout=STOP_POLL_S)
            reading.join()
            return proc.returncode, b''.join(lines).decode('utf-8', 'replace')
        except subprocess.TimeoutExpired:
            if stop() or time.monotonic() > deadline:
                proc.kill()
                proc.wait()
                reading.join()
                return None, ''


def _in_graph(path):
    return re.sub(r"([\\'\[\],;])", r'\\\1', re.sub(r"([\\':])", r'\\\1', path))


def silence_command(path, ffmpeg):
    return [ffmpeg, '-nostdin', '-nostats', '-hide_banner', '-filter_complex_threads', '1', '-filter_complex',
            f'amovie=filename={_in_graph(path)},asetpts=PTS-STARTPTS,silencedetect=n={SILENCE_DB}dB:d={SILENCE_S},'
            'asetnsamples=n=262144:p=0[a]', '-map', '[a]', '-f', 'null', '-']


def silence_command_plain(path, ffmpeg):
    return [ffmpeg, '-nostdin', '-nostats', '-hide_banner', '-threads', '1', '-i', path, '-vn', '-ac', '1',
            '-af', f'silencedetect=n={SILENCE_DB}dB:d={SILENCE_S}', '-f', 'null', '-']


def _read_to(text):
    found = READ_TO_RE.findall(text)
    return int(found[-1][0]) * 3600 + int(found[-1][1]) * 60 + float(found[-1][2]) if found else None


def whole_silences(path, ffmpeg, seconds=None, stop=None, heard=None):
    timeout = SILENCE_TIMEOUT_S + SILENCE_TIMEOUT_PER_HOUR_S * (seconds or 0) / 3600
    for command in (silence_command, silence_command_plain):
        cmd = command(path, ffmpeg)
        code, text = (_ffmpeg_until(cmd, timeout, stop or (lambda: False), heard) if stop or heard
                      else reader._ffmpeg(cmd, timeout))
        read_to = _read_to(text)
        if code == 0 and read_to is not None and read_to >= (seconds or 0) - SHORT_BY_S:
            break
        if stop and stop():
            return None
    if code != 0:
        return None
    out, open_at = [], None
    for found in WHOLE_SILENCE_RE.finditer(text):
        t = max(0, round(float(found.group(2)) * 1000))
        if found.group(1) == 'start':
            open_at = t
        elif open_at is not None:
            if t > open_at and (not out or open_at >= out[-1][1]):
                out.append((open_at, t))
            open_at = None
    if open_at is not None:
        end = round((read_to or seconds or 0) * 1000)
        if end > open_at:
            out.append((open_at, end))
    return out


def pack_silences(silences):
    values, at = array.array('I'), 0
    for start, end in silences:
        values.extend((start - at, end - start))
        at = end
    if sys.byteorder == 'big':
        values.byteswap()
    return zlib.compress(values.tobytes(), 6)


def unpack_silences(blob):
    if not blob:
        return []
    values = array.array('I')
    values.frombytes(zlib.decompress(blob))
    if sys.byteorder == 'big':
        values.byteswap()
    out, at = [], 0
    for i in range(0, len(values) - 1, 2):
        start = at + values[i]
        at = start + values[i + 1]
        out.append((start, at))
    return out
