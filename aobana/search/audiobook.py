import functools
import json
import math
import os
import sqlite3
import time

from aobana import paths

MEDIA = 'audio'
# What the browser is told an audio file is, by its extension
MIME = {'.m4b': 'audio/mp4', '.m4a': 'audio/mp4', '.mp3': 'audio/mpeg', '.aac': 'audio/aac', '.ogg': 'audio/ogg',
        '.opus': 'audio/ogg', '.flac': 'audio/flac', '.wav': 'audio/wav'}


# Every book plays, and is cut for a card, at one loudness, -19 LUFS: a quieter book is raised (a limiter
# keeps its peaks under 0 dB), a louder one lowered
TARGET_LUFS = -19.0


def gain_db(loudness):
    if isinstance(loudness, bool) or not isinstance(loudness, (int, float)) or not math.isfinite(loudness):
        return 0.0
    return round(TARGET_LUFS - loudness, 1)


def book_gain(conn, source_id):
    try:
        row = conn.execute("SELECT loudness FROM sources WHERE id = ?", (source_id,)).fetchone()
    except sqlite3.OperationalError:
        return 0.0
    return gain_db(row[0]) if row else 0.0


def stamp(ms):
    seconds = int(ms) // 1000
    return f'{seconds // 3600}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}'


def audio_path(relpath):
    from aobana.utils import name_key
    parts = name_key(relpath).split('/') if relpath else ['']
    if os.path.isabs(relpath or '') or any(part in ('', '.', '..') for part in parts):
        return None
    for root in paths.audio_roots_all():
        path = os.path.join(root, *parts)
        if os.path.isfile(path):
            return path
    return None


def subtitle_path(relpath):
    from aobana.utils import name_key
    parts = name_key(relpath).split('/') if relpath else ['']
    if os.path.isabs(relpath or '') or any(part in ('', '.', '..') for part in parts):
        return None
    for root in paths.media_roots('audio'):
        path = os.path.join(root, *parts)
        if os.path.isfile(path):
            return path
    return None


# The longest a squeezed cue's words are followed: a cue of notes no one reads would hold every
# pause after it for a page
SPILL_MAX_MS = 10000
SPILL_MAX_ROWS = 5


@functools.lru_cache(maxsize=8)
def _fast_cues(path, mtime_ns, size):
    from aobana.indexing import audiobook_input as reader
    cues = [(start, end, reader.cue_length(line), reader.said_too_fast(start, end, line))
            for start, end, line in reader.read_subtitle(path) if end > start]
    # The book's own pace: the median of its cues of a second or more
    paces = sorted(n / ((end - start) / 1000) for start, end, n, fast in cues if end - start >= 1000 and n and not fast)
    pace = paces[len(paces) // 2] if paces else 8.0
    return [(start, end, min(SPILL_MAX_MS, n / pace * 1000 - (end - start))) for start, end, n, fast in cues if fast]


def fast_cues(relpath):
    path = subtitle_path(relpath)
    if path is None:
        return []
    try:
        stat = os.stat(path)
        return _fast_cues(path, stat.st_mtime_ns, stat.st_size)
    except (OSError, ValueError, UnicodeError):
        return []


def played_on(spans, fast):
    import bisect
    starts = [start for start, _ in spans]
    out = set()
    for start, end, spill in fast:
        i = bisect.bisect_left(starts, end) - 1
        if i < 0 or i >= len(spans) - 1 or spill <= 0:
            continue
        at = max(end, spans[i][1])
        for _ in range(SPILL_MAX_ROWS):
            out.add(i)
            gap = spans[i + 1][0] - at
            if gap >= spill or i + 1 >= len(spans) - 1:
                break
            spill -= max(0, gap)
            i += 1
            at = spans[i][1]
    return out


# How far inside a silence 「指定」 stops or resumes when the silence, not the line's own edge, places it:
# the player's timer stops a little late, and a seek lands to the audio's frame
PAUSE_INSIDE_MS = 50


def book_silences(conn, source_id):
    try:
        row = conn.execute("SELECT silences FROM audio_silences WHERE source_id = ?", (source_id,)).fetchone()
    except sqlite3.OperationalError:
        return None
    if row is None:
        return None
    from aobana.indexing.audiobook_voice import unpack_silences
    return unpack_silences(row[0])


def pause_lock(source, silences):
    if source.get("audio_fits") == 0:
        return "unfit"
    if silences is not None:
        return None
    if not paths.silence_scan():
        return "off"
    return "unscanned" if paths.ffmpeg_path() else "ffmpeg"


def pauses(spans, silences):
    import bisect
    starts = [start for start, _ in silences]
    out = []
    for (_, end), (start, _) in zip(spans, spans[1:]):
        lo, hi = min(end, start), max(end, start)
        best = None
        i = bisect.bisect_right(starts, hi) - 1
        while i >= 0 and silences[i][1] >= lo:
            a, b = silences[i]
            over = min(b, hi) - max(a, lo)
            if best is None or over >= best[0]:
                best = (over, a, b)
            i -= 1
        if best is None:
            out.append(None)
            continue
        _, a, b = best
        stop, resume = max(a, lo), min(b, hi)
        if a > lo:
            stop = min(a + PAUSE_INSIDE_MS, resume)
        if b < hi:
            resume = max(b - PAUSE_INSIDE_MS, stop)
        out.append((stop, resume))
    return out


def mime(path):
    return MIME.get(os.path.splitext(path)[1].lower(), 'application/octet-stream')


def clip(source_id, start_ms, end_ms):
    return {'id': str(source_id), 'url': f'/api/audiobook/audio/{source_id}', 'start': start_ms / 1000,
            'end': end_ms / 1000, 'track': f'audiobook-{source_id}'}


def _in(rowids, size=500):
    for at in range(0, len(rowids), size):
        part = rowids[at:at + size]
        yield part, ','.join('?' * len(part))


def facts(conn, rowids):
    out = {}
    for part, marks in _in(list(rowids)):
        for row in conn.execute(
                "SELECT a.rowid, a.source_id, t.start_ms, t.end_ms, l.chapter, l.own, c.title "
                "FROM audio a JOIN line_times t ON t.rowid = a.rowid JOIN audio_lines l ON l.rowid = a.rowid "
                "LEFT JOIN audio_chapters c ON c.source_id = a.source_id AND c.chapter = l.chapter "
                f"WHERE a.rowid IN ({marks})", part):
            out[row[0]] = (int(row[1]), row[2], row[3], row[4], bool(row[5]), row[6] or '')
    return out


def heard(conn, source_ids):
    out = {}
    for part, marks in _in(sorted(set(source_ids))):
        for source_id, relpath in conn.execute(f"SELECT id, audio FROM sources WHERE id IN ({marks})", part):
            path = audio_path(relpath)
            if path:
                out[source_id] = path
    return out


# The books with their audio there, as the ♪ reads them: kept a few seconds, a search asks several times
_HEARD = {}


def heard_now(conn):
    where = conn.execute("PRAGMA database_list").fetchall()[0][2]
    key = (where, int(time.monotonic()) // 3)
    if key not in _HEARD:
        books = conn.execute("SELECT id, title, audio FROM sources").fetchall()
        ids = sorted(heard(conn, [book[0] for book in books if book[2]]))
        with_audio, without = {b[1] for b in books if b[0] in set(ids)}, {b[1] for b in books if b[0] not in set(ids)}
        _HEARD.clear()
        _HEARD[key] = (ids, with_audio & without)
    return _HEARD[key]


def heard_where(conn, column='audio.source_id'):
    return f'{column} IN (SELECT value FROM json_each(?))', [json.dumps(heard_now(conn)[0])]


@functools.lru_cache(maxsize=2)
def _own_out_at(second):
    # Aobana Reibun's searches too, from a server it started as from the page's own
    return not paths.search_own_words()


def own_words_out():
    from aobana.search.custom import _WORK_PAGE
    if _WORK_PAGE.get():
        return False
    return _own_out_at(int(time.monotonic()))


def own_where(rowid='audio.rowid'):
    return f'{rowid} NOT IN (SELECT rowid FROM audio_lines WHERE own = 1)', []


def decorate(rows, conn):
    mine = [r for r in rows if r.get('media_type') == MEDIA]
    try:
        known = facts(conn, [r['rowid'] for r in mine])
        files = heard(conn, [fact[0] for fact in known.values()])
    except Exception:
        return
    for row in mine:
        fact = known.get(row['rowid'])
        if fact is None:
            continue
        source_id, start_ms, end_ms, _, own, chapter = fact
        row['chapter'] = chapter
        row['chapter_no'] = fact[3]
        row['time'] = stamp(start_ms)
        if own:
            row['own_words'] = True
        if chapter and row.get('title') and not row['title'].endswith('｜' + chapter):
            row['title'] = f"{row['title']}｜{chapter}"
        if source_id in files:
            row['audio'] = [clip(source_id, start_ms, end_ms)]


def source_of(conn, file):
    # By the book's own row: `file` is UNINDEXED in the FTS table, where `file = ?` reads every sentence before the book's first
    found = conn.execute("SELECT * FROM sources WHERE title || char(92) || volume = ? ORDER BY id LIMIT 1",
                         (file,)).fetchone() if file else None
    return dict(found) if found else None


def row_source(conn, rowid):
    row = conn.execute("SELECT source_id, file, line, clean_text FROM audio WHERE rowid = ?", (rowid,)).fetchone()
    return None if row is None else (int(row[0]), row[1], row[2], row[3])


def chapters(conn, source_id):
    return [{'chapter': chapter, 'title': title, 'time': stamp(start_ms), 'start_ms': start_ms,
             'first_rowid': first_rowid, 'lines': lines}
            for chapter, title, start_ms, first_rowid, lines in conn.execute(
                "SELECT chapter, title, start_ms, first_rowid, lines FROM audio_chapters WHERE source_id = ? "
                "ORDER BY chapter", (source_id,))]


def book_rows(conn, source_id, rowids=None, chapter=None):
    sql = ("SELECT a.rowid, a.line, t.start_ms, t.end_ms, l.chapter, l.own FROM audio a "
           "JOIN line_times t ON t.rowid = a.rowid JOIN audio_lines l ON l.rowid = a.rowid WHERE ")
    if rowids is not None:
        out = []
        for part, marks in _in(sorted(rowids)):
            out.extend(conn.execute(sql + f"a.rowid IN ({marks}) AND a.source_id = ? ORDER BY a.rowid",
                                    [*part, source_id]).fetchall())
        return out
    first, last = book_span(conn, source_id)
    if first is None:
        return []
    params = [first, last]
    extra = ''
    if chapter is not None:
        extra = ' AND l.chapter = ?'
        params.append(chapter)
    return conn.execute(sql + "a.rowid BETWEEN ? AND ?" + extra + " ORDER BY a.rowid", params).fetchall()


def book_spans(conn):
    return [(first, first + lines - 1, source_id) for source_id, lines, first in conn.execute(
        "SELECT s.id, s.lines, (SELECT MIN(c.first_rowid) FROM audio_chapters c WHERE c.source_id = s.id) "
        "FROM sources s ORDER BY s.id") if first is not None and lines]


def book_span(conn, source_id):
    row = conn.execute("SELECT MIN(first_rowid), SUM(lines) FROM audio_chapters WHERE source_id = ? "
                       "AND first_rowid IS NOT NULL", (source_id,)).fetchone()
    if row is None or row[0] is None:
        return None, None
    return row[0], row[0] + conn.execute("SELECT lines FROM sources WHERE id = ?", (source_id,)).fetchone()[0] - 1


def player_file(conn, file, rowids=None, chapter=None, html=None):
    source = source_of(conn, file)
    if source is None:
        return None
    path = audio_path(source['audio'])
    titles = {c['chapter']: c['title'] for c in chapters(conn, source['id'])}
    lines = []
    rows = book_rows(conn, source['id'], rowids, chapter)
    # A chapter or a book plays on as one track: a row a squeezed cue's words run past says so
    on = played_on([(r[2], r[3]) for r in rows], fast_cues(source['relpath'])) if path and rowids is None else ()
    # 「指定」 pauses only in the book's silence: where it stops and resumes after a row, or
    # play_on where nothing between that row and the book's next one is silent; a book without its
    # silence plays every row on, as 「既定」 does
    silences = book_silences(conn, source['id']) if path else None
    lock = pause_lock(source, silences) if path else None
    gaps = pauses([(r[2], r[3]) for r in rows], silences) if silences is not None and not lock else ()
    for n, (rowid, line, start_ms, end_ms, at, own) in enumerate(rows):
        lines.append({'key': f'a{rowid}', 'rowid': rowid, 'text': line, 'html': html(line) if html else None,
                      'speaker': '', 'section': at, 'group': None, 'heading': titles.get(at, ''),
                      'clip': clip(source['id'], start_ms, end_ms) if path else None})
        if n in on or lock:
            lines[-1]['play_on'] = True
        elif n < len(gaps) and rows[n + 1][0] == rowid + 1:
            if gaps[n] is None:
                lines[-1]['play_on'] = True
            else:
                lines[-1]['pause'] = [gaps[n][0] / 1000, gaps[n][1] / 1000]
    from aobana.search.titles import format_audiobook_title
    return {'file': file, 'title': format_audiobook_title(file), 'media': MEDIA, 'lines': lines, 'graph': None,
            'gain_db': gain_db(source.get('loudness')), 'seconds': source['seconds'], 'pause_lock': lock}
