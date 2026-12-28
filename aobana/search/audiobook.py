import bisect
import functools
import json
import math
import os
import re
import sqlite3
import time
import unicodedata

from aobana import paths
from aobana.indexing.audiobook_input import END_MATTER, FREE_TALK, TEXT_ONLY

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


def audio_path(relpath, roots=None):
    from aobana.utils import name_key
    parts = name_key(relpath).split('/') if relpath else ['']
    if os.path.isabs(relpath or '') or any(part in ('', '.', '..') for part in parts):
        return None
    for root in paths.audio_roots_all() if roots is None else roots:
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
            out[row[0]] = (int(row[1]), row[2], row[3], row[4], int(row[5]), row[6] or '')
    return out


def heard(conn, source_ids):
    out = {}
    roots = paths.audio_roots_all()
    for part, marks in _in(sorted(set(source_ids))):
        for source_id, relpath in conn.execute(f"SELECT id, audio FROM sources WHERE id IN ({marks})", part):
            path = audio_path(relpath, roots)
            if path:
                out[source_id] = path
    return out


# The books with their audio there, as the ♪ reads them: kept a few seconds, a search asks several times
_HEARD = {}


def heard_now(conn):
    where = conn.execute("PRAGMA database_list").fetchall()[0][2]
    key = (where, int(time.monotonic()) // 3)
    # The answer found or made is the one returned: another request may clear the cache meanwhile
    got = _HEARD.get(key)
    if got is None:
        books = conn.execute("SELECT id, title, audio FROM sources").fetchall()
        ids = sorted(heard(conn, [book[0] for book in books if book[2]]))
        with_audio, without = {b[1] for b in books if b[0] in set(ids)}, {b[1] for b in books if b[0] not in set(ids)}
        got = (ids, with_audio & without)
        _HEARD.clear()
        _HEARD[key] = got
    return got


def heard_where(conn, column='audio.source_id'):
    return f'{column} IN (SELECT value FROM json_each(?))', [json.dumps(heard_now(conn)[0])]


def timed_where(rowid='audio.rowid'):
    return f'{rowid} NOT IN (SELECT rowid FROM audio_lines WHERE own = ?)', [TEXT_ONLY]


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
        if own == 1:
            row['own_words'] = True
            if row.get('line') == FREE_TALK:
                row['free_talk'] = True
        elif own == END_MATTER:
            row['own_words'] = row['end_matter'] = True
        if chapter and row.get('title') and not row['title'].endswith('｜' + chapter):
            row['title'] = f"{row['title']}｜{chapter}"
        # A row with no time of its own has no ▶ (AB-3b b)
        if source_id in files and own != TEXT_ONLY:
            row['audio'] = [clip(source_id, start_ms, end_ms)]


def source_of(conn, file):
    # By the book's own row: `file` is UNINDEXED in the FTS table, where `file = ?` reads every sentence before the book's first
    found = conn.execute("SELECT * FROM sources WHERE title || char(92) || volume = ? ORDER BY id LIMIT 1",
                         (file,)).fetchone() if file else None
    return dict(found) if found else None


def current_key(conn, key):
    if not key or source_of(conn, key) is not None:
        return key
    from aobana.indexing import audio_names
    names = audio_names.known()
    return audio_names.current_key(key, names) if names else key


def current_title(conn, title):
    from aobana.indexing import audio_names
    names = audio_names.known()
    now = audio_names.titles(names).get(title) if names and title else None
    if not now or conn.execute("SELECT 1 FROM sources WHERE title = ? LIMIT 1", (title,)).fetchone():
        return title
    return now


def voice_books(rows, conn, db_epub):
    from aobana.search import pairing
    from aobana.utils import BOOK_RUBY_RE, index_busy
    paired, spans, heard_ids = {}, {}, {}
    for row in rows:
        if row.get('media_type') != 'epub' or not isinstance(row.get('rowid'), int):
            continue
        work = row.get('folder') or row.get('title') or ''
        try:
            if work not in paired:
                paired[work] = pairing.book_audiobooks(conn, db_epub, work)
            if not paired[work]:
                continue
            file = row.get('file')
            if file not in spans:
                spans[file] = _book_span(db_epub, file)
        except sqlite3.OperationalError as error:
            # The audio is an extra on lines that come all the same: a held database never answers busy for them
            if index_busy(error):
                return
            raise
        first, last = spans[file]
        share = min(1.0, max(0.0, (row['rowid'] - first) / (last - first))) if first is not None and last > first else None
        text = BOOK_RUBY_RE.sub(lambda m: m.group(1) or m.group(2) or '', row.get('line') or '').strip()
        try:
            found = same_sentence(conn, text, work, 'epub', '', share, paired[work])
            if found is None:
                continue
            source_id, a, b = found
            if source_id not in heard_ids:
                heard_ids[source_id] = bool(heard(conn, [source_id]))
            said = row_source(conn, a) if heard_ids[source_id] else None
        except sqlite3.OperationalError as error:
            # Held: one wait in all, never one for each row left
            if index_busy(error):
                return
            continue
        except (ValueError, OSError, IndexError, TypeError, KeyError, sqlite3.Error):
            continue
        if said is not None:
            row['voice'] = {'file': said[1], 'rows': list(range(a, b + 1))}


def _book_span(db_epub, file):
    source = db_epub.execute("SELECT source_id FROM chapters WHERE file = ?", (file,)).fetchone()
    if source is None:
        return None, None
    return tuple(db_epub.execute("SELECT MIN(first_rowid), MAX(last_rowid) FROM chapters WHERE source_id = ?",
                                 (source[0],)).fetchone())


def row_source(conn, rowid):
    row = conn.execute("SELECT source_id, file, line, clean_text FROM audio WHERE rowid = ?", (rowid,)).fetchone()
    return None if row is None else (int(row[0]), row[1], row[2], row[3])


def chapters(conn, source_id):
    return [{'chapter': chapter, 'title': title, 'time': stamp(start_ms), 'start_ms': start_ms,
             'first_rowid': first_rowid, 'lines': lines}
            for chapter, title, start_ms, first_rowid, lines in conn.execute(
                "SELECT chapter, title, start_ms, first_rowid, lines FROM audio_chapters WHERE source_id = ? "
                "ORDER BY chapter", (source_id,))]


def chapter_span(conn, key):
    key = current_key(conn, key)
    if not key or source_of(conn, key) is not None:
        return None
    book, sep, number = key.rpartition(chr(92))
    source = source_of(conn, book) if sep and number.isascii() and number.isdigit() else None
    if source is None:
        return None
    row = conn.execute("SELECT first_rowid, lines FROM audio_chapters WHERE source_id = ? AND chapter = ?",
                       (source['id'], int(number))).fetchone()
    if not row or row[0] is None or not row[1]:
        return None
    return row[0], row[0] + row[1] - 1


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
    # The rows with their own time: a row kept as text alone has none (its time holds other words), so
    # what plays on and where 「指定」 pauses are read from the timed rows around it
    timed = [n for n, r in enumerate(rows) if r[5] != TEXT_ONLY]
    spans = [(rows[n][2], rows[n][3]) for n in timed]
    # A chapter or a book plays on as one track: a row a squeezed cue's words run past says so
    on = {timed[i] for i in played_on(spans, fast_cues(source['relpath']))} if path and rowids is None else ()
    # 「指定」 pauses only in the book's silence: where it stops and resumes after a row, or
    # play_on where nothing between that row and the book's next one is silent; a book without its
    # silence plays every row on, as 「既定」 does
    silences = book_silences(conn, source['id']) if path else None
    lock = pause_lock(source, silences) if path else None
    gaps = pauses(spans, silences) if silences is not None and not lock else ()
    # Each timed row's next timed row and the gap between them, kept where only rows kept as text lie between
    after = {timed[i]: (timed[i + 1], gaps[i]) for i in range(len(gaps))}
    for n, (rowid, line, start_ms, end_ms, at, own) in enumerate(rows):
        lines.append({'key': f'a{rowid}', 'rowid': rowid, 'text': line, 'html': html(line) if html else None,
                      'speaker': '', 'section': at, 'group': None, 'heading': titles.get(at, ''),
                      'clip': clip(source['id'], start_ms, end_ms) if path and own != TEXT_ONLY else None})
        if own == TEXT_ONLY:
            continue
        if n in on or lock:
            lines[-1]['play_on'] = True
        elif n in after and rows[after[n][0]][0] - rowid == after[n][0] - n:
            gap = after[n][1]
            if gap is None:
                lines[-1]['play_on'] = True
            else:
                lines[-1]['pause'] = [gap[0] / 1000, gap[1] / 1000]
                # The row the pause leads to: rows kept as text alone may lie between (they play nothing)
                lines[-1]['pause_to'] = rows[after[n][0]][0]
    from aobana.search.titles import format_audiobook_title
    return {'file': file, 'title': format_audiobook_title(file), 'media': MEDIA, 'lines': lines, 'graph': None,
            'gain_db': gain_db(source.get('loudness')), 'seconds': source['seconds'], 'pause_lock': lock}


# The fewest letters a sentence is looked for with: はい, うん and そうか are said in every book
SAME_MIN_KEY = 4
# The fewest letters a title is compared with, as the work's or as the audiobook's
SAME_MIN_TITLE = 2
# The most consecutive sentences one sentence or quote is found over, as a reading note's audio
SAME_MAX_ROWS = 12
# The most rows read for one sentence: a sentence more rows may say is too common to place
SAME_MAX_CANDIDATES = 50000
# Where a text is cut into the parts its candidates are found by: a sentence's end, a clause's, or a
# space, where a subtitle line parts its clauses that an audiobook may say in two sentences
_SAME_PARTS_RE = re.compile(r'[\s。．.！？!?、，,;；:：]+')
# Whether a work with no audiobook of its own takes the audio of another book that alone says the
# whole line, in that story's voice. Off: only the work's own audiobook gives audio
SAME_OTHER_BOOKS = False
# The fewest letters a line is found with over the end of one of the audiobook's sentences and the
# start of the next: a shorter one found there is chance (なんだ…これ？ as …なんだ。 and これも…)
SAME_HOLD_KEY = 8
# The fewest letters a quote is found with by itself where the audiobook does not say the line it is
# on: a shorter one is found in another sentence
SAME_ALONE_KEY = 8
# How far outside a paired volume's stretch of its book (0 to 1) a line is still found in that volume,
# where two volumes or more read the book: farther, the same words are another passage (the cover's
# title in the last volume's colophon, a contents line as a later volume's heading)
SAME_FAR = 0.1
# The most audiobooks whose sentences are kept as one text at once (own_text)
OWN_TEXT_BOOKS = 8
_OWN_TEXT = {}


def _same_plain(text, media=''):
    from aobana import utils
    text = text if isinstance(text, str) else ''
    if utils._shape(media) == 'custom':
        text = utils.custom_ruby(text)[0]
    elif media in ('subs', 'epub', 'manga'):
        text = utils.ruby_re_for(media).sub(lambda m: m.group(1) or m.group(2) or '', text)
    return unicodedata.normalize('NFKC', text)


def same_key(text, media=''):
    return ''.join(ch for ch in _same_plain(text, media) if unicodedata.category(ch)[0] in 'LNM')


def _same_anchor(plain):
    from aobana.search.reading import _KANJI_RE
    parts = [part for part in _SAME_PARTS_RE.split(plain) if same_key(part)]
    if not parts:
        return ''
    return max(parts, key=lambda part: (len(set(_KANJI_RE.findall(part))), len(same_key(part))))


def _same_words(part):
    from aobana.search.furigana import tagger
    from aobana.utils import fold_compat, sudachi_pieces
    words = set()
    with tagger() as (tokenizer, mode):
        for piece in sudachi_pieces(fold_compat(part)):
            for word in tokenizer.tokenize(piece, mode):
                words.update(re.findall(r'[^\W_]+', word.normalized_form()))
    return sorted(words)


def _same_candidates(conn, anchor):
    from aobana.indexing import kanji_table
    from aobana.search.engine import _kanji_ready, fts_phrase
    query = kanji_table.query(anchor) if _kanji_ready(conn, 'audio') else None
    # A row kept as text alone has no clip: never a candidate
    # Such rows go before the cap, not after: counted in it, a list short of later hits passed for a whole one
    if query:
        sql = (f"SELECT a.rowid, a.source_id, a.clean_text FROM {kanji_table.name('audio')}(?) k "
               f"JOIN audio a ON a.rowid = k.rowid JOIN audio_lines l ON l.rowid = a.rowid WHERE l.own != ? LIMIT ?")
        params = (query, TEXT_ONLY, SAME_MAX_CANDIDATES + 1)
    else:
        words = _same_words(anchor)
        if not words:
            return []
        query = 'base_forms : (' + ' AND '.join(fts_phrase(word) for word in words) + ')'
        sql = ("SELECT audio.rowid, audio.source_id, audio.clean_text FROM audio JOIN audio_lines l ON l.rowid = audio.rowid "
               "WHERE audio MATCH ? AND l.own != ? LIMIT ?")
        params = (query, TEXT_ONLY, SAME_MAX_CANDIDATES + 1)
    rows = conn.execute(sql, params).fetchall()
    return None if len(rows) > SAME_MAX_CANDIDATES else rows


def _same_near(conn, rowid, source_id):
    # A row kept as text alone is missing from the run: a run over it would have a hole in its sound
    return {row[0]: same_key(row[2]) for row in conn.execute(
        "SELECT a.rowid, a.source_id, a.clean_text FROM audio a JOIN audio_lines l ON l.rowid = a.rowid "
        "WHERE a.rowid BETWEEN ? AND ? AND l.own != ?",
        (rowid - SAME_MAX_ROWS + 1, rowid + SAME_MAX_ROWS - 1, TEXT_ONLY)) if row[1] == source_id}


def _same_extend(near, rowid, at, size, key):
    first = last = rowid
    start, end = at, at + size
    while start > 0 or end < len(key):
        if last - first + 1 >= SAME_MAX_ROWS:
            return None
        if start > 0:
            first -= 1
            part = near.get(first)
            if part is None or len(part) > start or key[start - len(part):start] != part:
                return None
            start -= len(part)
        else:
            last += 1
            part = near.get(last)
            if part is None or key[end:end + len(part)] != part:
                return None
            end += len(part)
    return first, last


def same_runs(conn, text, media=''):
    key = same_key(text, media)
    if len(key) < SAME_MIN_KEY:
        return []
    candidates = _same_candidates(conn, _same_anchor(_same_plain(text, media)))
    if not candidates:
        return []
    heard_ids = set(heard_now(conn)[0])
    runs = set()
    for rowid, source_id, line in candidates:
        if source_id not in heard_ids:
            continue
        own = same_key(line)
        if not own or own not in key:
            continue
        if own == key:
            runs.add((source_id, rowid, rowid))
            continue
        near = None
        at = key.find(own)
        while at >= 0:
            near = near if near is not None else _same_near(conn, rowid, source_id)
            run = _same_extend(near, rowid, at, len(own), key)
            if run:
                runs.add((source_id, *run))
            at = key.find(own, at + 1)
    return sorted(runs, key=lambda run: run[1])


def own_books(conn, work):
    wanted = same_key(work)
    if len(wanted) < SAME_MIN_TITLE:
        return []
    heard_ids = set(heard_now(conn)[0])
    found = []
    for source_id, title, volume in conn.execute("SELECT id, title, volume FROM sources ORDER BY id"):
        key = same_key(title)
        if source_id in heard_ids and len(key) >= SAME_MIN_TITLE and (wanted in key or key in wanted):
            whole = same_key(f"{title}{volume or ''}")
            found.append((source_id, title, bool(volume) and key != whole and whole in wanted))
    # Of a title's parts (`雨の図書館` 上 and 下), the ones the work's name names (`雨の図書館 上`) when
    # it names any: the other part's audio is another book's
    named = {title for _, title, part in found if part}
    return [source_id for source_id, title, part in found if part or title not in named]


def own_text(conn, source_id):
    where = conn.execute("PRAGMA database_list").fetchall()[0][2]
    stamp = conn.execute("SELECT file_hash, indexed_at FROM sources WHERE id = ?", (source_id,)).fetchone()
    kept = _OWN_TEXT.get((where, source_id))
    if kept is not None and kept[0] == stamp:
        return kept[1]
    keys, starts, rowids, size = [], [], [], 0
    first, last = book_span(conn, source_id)
    if first is not None:
        for rowid, owner, line, own in conn.execute(
                "SELECT a.rowid, a.source_id, a.clean_text, l.own FROM audio a JOIN audio_lines l ON l.rowid = a.rowid "
                "WHERE a.rowid BETWEEN ? AND ? ORDER BY a.rowid", (first, last)):
            # A row kept as text alone: a mark no key holds, so a quote is never found over it
            if own == TEXT_ONLY:
                keys.append(chr(0))
                size += 1
                continue
            key = same_key(line) if owner == source_id else ''
            if key:
                keys.append(key)
                starts.append(size)
                rowids.append(rowid)
                size += len(key)
    text = (''.join(keys), starts, rowids)
    try:
        while len(_OWN_TEXT) >= OWN_TEXT_BOOKS:
            _OWN_TEXT.pop(next(iter(_OWN_TEXT)), None)
    except (StopIteration, RuntimeError):
        pass
    _OWN_TEXT[(where, source_id)] = (stamp, text)
    return text


def _places(text, key):
    out, at = [], text.find(key)
    while at >= 0:
        out.append(at)
        at = text.find(key, at + 1)
    return out


def _own_find(conn, books, key, share=None, stretches=None):
    places = []
    for source_id in books:
        joined, starts, _ = own_text(conn, source_id)
        for at in _places(joined, key):
            row = bisect.bisect_right(starts, at)
            if len(key) >= SAME_HOLD_KEY or row == len(starts) or starts[row] >= at + len(key):
                places.append((source_id, at, len(joined)))
    known = isinstance(share, (int, float)) and not isinstance(share, bool)
    if known and stretches and len(stretches) > 1:
        places = [place for place in places
                  if stretches[place[0]][0] - SAME_FAR <= share <= stretches[place[0]][1] + SAME_FAR]
    if len({place[0] for place in places}) > 1 and stretches:
        inside = [place for place in places if known and stretches[place[0]][0] <= share <= stretches[place[0]][1]]
        places = inside or places
        best = min({place[0] for place in places}, key=lambda source_id: stretches[source_id][2])
        places = [place for place in places if place[0] == best]
    if len({place[0] for place in places}) != 1:
        return None
    if len(places) > 1:
        if not isinstance(share, (int, float)) or isinstance(share, bool):
            return None
        places.sort(key=lambda place: abs(place[1] / place[2] - share))
    return places[0][:2]


def own_place(conn, books, text, media='', around='', share=None, stretches=None):
    key = same_key(text, media)
    if not key:
        return None
    hold = same_key(around, media) if isinstance(around, str) else ''
    if key not in hold:
        hold = key
    place = _own_find(conn, books, hold, share, stretches) if len(hold) >= SAME_MIN_KEY else None
    if place is not None:
        source_id, at = place[0], place[1] + hold.find(key)
    elif hold != key and len(key) >= SAME_ALONE_KEY:
        place = _own_find(conn, books, key, share, stretches)
        if place is None:
            return None
        source_id, at = place
    else:
        return None
    _, starts, rowids = own_text(conn, source_id)
    first = bisect.bisect_right(starts, at) - 1
    last = bisect.bisect_right(starts, at + len(key) - 1) - 1
    if last - first + 1 > SAME_MAX_ROWS:
        return None
    return source_id, rowids[first], rowids[last]


def same_sentence(conn, text, work='', media='', around='', share=None, paired=None):
    if media == 'epub' and paired is not None:
        if not paired:
            return None
        return own_place(conn, [p[0] for p in paired], text, media, around, share,
                         {p[0]: (p[1], p[2], p[3]) for p in paired})
    own = own_books(conn, work)
    if own and media == 'epub':
        return own_place(conn, own, text, media, around, share)
    if not own and not SAME_OTHER_BOOKS:
        return None
    runs = same_runs(conn, text, media)
    if own:
        runs = [run for run in runs if run[0] in own]
    return runs[0] if runs and len({run[0] for run in runs}) == 1 else None
