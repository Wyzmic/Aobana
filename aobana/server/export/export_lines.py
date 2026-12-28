import bisect
import datetime
import html
import os
import re
import sqlite3
import threading
import urllib.parse
import uuid
from flask import abort
from aobana import media as registry, paths
from aobana.server import app as server


app = server.app


KINDS = {'favorites': 'Favorites', 'notes': 'Reading notes'}
FORMATS = {'txt': 'TXT', 'md': 'MD', 'html': 'HTML'}
# What Open serves from the Exports folder, by extension; send_file adds "; charset=utf-8" to a text type
SERVED = {'.html': 'text/html', '.txt': 'text/plain', '.md': 'text/plain'}
# An opened page runs alone: no request to Aobana, nothing but its own styles, script and audio
PAGE_POLICY = ("sandbox allow-scripts; default-src 'none'; style-src 'unsafe-inline'; "
               "script-src 'unsafe-inline'; media-src data:; img-src data:")
MAX_ITEMS = 20000
MAX_TEXT = 32 * 1024 * 1024
# One MP3 second at 64 kbps, as base64 in the page
PAGE_BYTES_PER_SECOND = 64000 / 8 * 4 / 3
# A note's audio covers its quote, at most this many sentences of an audiobook
NOTE_ROWS = 12
# The lines an item's context takes before and after it, as Search's context
CONTEXT_LINES = 3
# The longest sentence or quote looked for in the audiobooks
MATCH_CHARS = 2000
NAME_CHARS = 80
# And at most this many bytes in UTF-8: a file name holds 255 on Linux, macOS and Android, less the
# date and time a whole list adds, a ' (999)' and '.html'. 80 Japanese characters are 240 bytes, so
# a long work's whole list could not be written (File name too long)
NAME_BYTES = 255 - len(' 2026-11-29 04-30') - len(' (999)') - len('.html')

# Where each media's line finds its clip: media -> fn(ref) -> Clip or None, in a request.
# Audiobooks are registered below; another module may add its own media.
CLIPS = {}

_JOBS = {}
_JOBS_LOCK = threading.Lock()
_WRITE_LOCK = threading.Lock()


class Clip:
    __slots__ = ('path', 'start', 'end', 'gain', 'seconds')

    def __init__(self, path, start, end, gain, seconds):
        self.path, self.start, self.end, self.gain, self.seconds = path, start, end, gain, seconds


def overlapping_media_folder(folder=None):
    folder = folder or paths.exports_dir()
    roots = [root for kind in paths.MEDIA_KINDS for root in paths.media_roots(kind)] + paths.audio_media_roots()
    for root in roots:
        if root and paths.folders_overlap(folder, root):
            return root
    return None


def _safe_name(text, fallback):
    text = re.sub(r'[\x00-\x1f\x7f]', ' ', str(text or ''))
    # A lone half of a surrogate pair (a name cut inside one) has no UTF-8 and names no file
    text = re.sub(r'[\ud800-\udfff]', '', text)
    text = text.replace(':', '-').replace('｜', ' ')
    text = re.sub(r'[\\/*?"<>|]', '_', text)
    text = re.sub(r'\s+', ' ', text).strip().strip('.').strip()
    if len(text) > NAME_CHARS:
        text = text[:NAME_CHARS].rstrip()
    while len(text.encode('utf-8')) > NAME_BYTES:
        text = text[:-1].rstrip()
    if re.fullmatch(r'(?i)(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?', text):
        text = '_' + text
    return text or fallback


def _target(kind, fmt, name, stamp):
    folder = os.path.join(paths.exports_dir(), KINDS[kind], FORMATS[fmt])
    stem = _safe_name(name, KINDS[kind])
    if stamp:
        stem = f"{stem} {datetime.datetime.now().strftime('%Y-%m-%d %H-%M')}"
    return folder, stem


def _same(folder, ext, data):
    try:
        entries = sorted(os.scandir(folder), key=lambda entry: entry.name)
    except OSError:
        return None
    for entry in entries:
        if not entry.name.lower().endswith('.' + ext):
            continue
        try:
            if not entry.is_file() or entry.stat().st_size != len(data):
                continue
            with open(entry.path, 'rb') as fh:
                if fh.read() == data:
                    return entry.path
        except OSError:
            continue
    return None


def _write(folder, stem, ext, data):
    with _WRITE_LOCK:
        os.makedirs(folder, exist_ok=True)
        same = _same(folder, ext, data)
        if same:
            return same, True
        for n in range(1, 1000):
            path = os.path.join(folder, f"{stem}{'' if n == 1 else f' ({n})'}.{ext}")
            try:
                fh = open(path, 'xb')
            except FileExistsError:
                continue
            try:
                with fh:
                    fh.write(data)
                    fh.flush()
                    os.fsync(fh.fileno())
            except BaseException:
                try:
                    os.remove(path)
                except OSError:
                    pass
                raise
            return path, False
    raise OSError('No free name')


def _answer(path):
    root = paths.exports_dir()
    rel = os.path.relpath(path, root).replace(os.sep, '/')
    shown = os.path.basename(root) + '/' + rel
    # Each part percent-encoded: a name keeps a # or a % from its sentence or title (C#, 50%), which a
    # link would read as the address's end or as an escape
    url = '/exports/' + '/'.join(urllib.parse.quote(part, safe='') for part in rel.split('/'))
    return {'path': shown, 'file': rel, 'url': url, 'folder': not server.ON_PHONE}


def _exports_file(rel):
    if not isinstance(rel, str) or not rel or '\x00' in rel or rel.startswith(('/', '\\')):
        return None
    parts = rel.replace('\\', '/').split('/')
    if any(part in ('', '.', '..') for part in parts):
        return None
    root = os.path.realpath(paths.exports_dir())
    path = os.path.realpath(os.path.join(root, *parts))
    if not paths.inside_root(path, root) or path == root or not os.path.isfile(path):
        return None
    return path


def _audiobook_conn():
    return server.get_audio_db()


def _audiobook_row(ref):
    from aobana.search import audiobook
    conn = _audiobook_conn()
    rowid = ref.get('rowid')
    if conn is None or not isinstance(rowid, int) or isinstance(rowid, bool):
        return None
    fact = audiobook.facts(conn, [rowid]).get(rowid)
    if fact is None or fact[4] == audiobook.TEXT_ONLY:
        return None
    return _audiobook_clip(conn, fact[0], fact[1], fact[2])


def _audiobook_clip(conn, source_id, start_ms, end_ms):
    from aobana.search import audiobook
    path = audiobook.heard(conn, [source_id]).get(source_id)
    if not path or end_ms is None or start_ms is None or end_ms <= start_ms:
        return None
    return Clip(path, start_ms / 1000, end_ms / 1000, audiobook.book_gain(conn, source_id), (end_ms - start_ms) / 1000)


def _units(text):
    kept = ''.join(ch for ch in text if not ch.isspace())
    return kept, len(kept.encode('utf-16-le')) // 2


def _audiobook_note_rows(ref):
    from aobana.search import audiobook
    from aobana.search.engine import media_query
    note = ref.get('note')
    conn = _audiobook_conn()
    if conn is None or not isinstance(note, dict) or not isinstance(note.get('file'), str):
        return None
    book, sep, chapter = note['file'].rpartition(chr(92))
    if not sep or not book or not (chapter.isascii() and chapter.isdigit()):
        return None
    source = audiobook.source_of(conn, audiobook.current_key(conn, book))
    if source is None:
        return None
    rows = audiobook.book_rows(conn, source['id'], chapter=int(chapter))
    if not rows:
        return None
    text, starts, at = '', [], 0
    for row in rows:
        kept, n = _units(row[1])
        starts.append(at)
        text += kept
        at += n
    offset = note.get('char_offset')
    offset = offset if isinstance(offset, int) and not isinstance(offset, bool) and offset >= 0 else 0
    quote, length = _units(media_query(note['quote'], 'audio') if isinstance(note.get('quote'), str) else '')
    if quote:
        probe = quote[:12]
        found, pos = None, text.find(probe)
        while pos >= 0:
            units = len(text[:pos].encode('utf-16-le')) // 2
            if found is None or abs(units - offset) < abs(found - offset):
                found = units
            pos = text.find(probe, pos + 1)
        if found is None:
            return None
        offset = found
    elif offset >= at:
        return None
    first = max(i for i, start in enumerate(starts) if start <= offset)
    last = first
    if quote and note.get('selected') is True:
        end = offset + max(1, length) - 1
        last = max(i for i, start in enumerate(starts) if start <= end)
    last = min(last, first + NOTE_ROWS - 1)
    # Only the sentences the audio says: a text-only one's time is squeezed between its neighbours'
    timed = [n for n in range(first, last + 1) if rows[n][5] != audiobook.TEXT_ONLY]
    if not timed:
        return None
    return conn, source['id'], rows, timed[0], timed[-1]


def _audiobook_note(ref):
    found = _audiobook_note_rows(ref)
    if found is None:
        return None
    conn, source_id, rows, first, last = found
    return _audiobook_clip(conn, source_id, rows[first][2], rows[last][3])


def _audiobook(ref):
    return _audiobook_note(ref) if 'note' in ref else _audiobook_row(ref)


CLIPS['audio'] = _audiobook


def _clip(ref):
    if not isinstance(ref, dict):
        return None
    find = CLIPS.get(ref.get('media'))
    if find is None:
        return None
    try:
        return find(ref)
    except (ValueError, OSError, IndexError, TypeError, KeyError, sqlite3.Error):
        return None


def _book_share(rowid, file):
    _, db_epub = server.get_db()
    if db_epub is None:
        return None
    source = db_epub.execute("SELECT source_id FROM chapters WHERE file = ?", (file,)).fetchone()
    if source is None:
        return None
    first, last = db_epub.execute("SELECT MIN(first_rowid), MAX(last_rowid) FROM chapters WHERE source_id = ?",
                                  (source[0],)).fetchone()
    if first is None or last <= first:
        return None
    return min(1.0, max(0.0, (rowid - first) / (last - first)))


def _match_place(place):
    if not isinstance(place, dict) or place.get('media') != 'epub':
        return '', None
    try:
        if 'note' in place:
            found = _text_note_rows(place)
            if found is None:
                return '', None
            rows, first, last = found
            return ''.join(rows[i][1] or '' for i in range(first, last + 1)), _book_share(rows[first][0], place['note']['file'])
        rowid, file = place.get('rowid'), place.get('file')
        if isinstance(rowid, int) and not isinstance(rowid, bool) and isinstance(file, str):
            return '', _book_share(rowid, file)
    except (ValueError, OSError, IndexError, TypeError, KeyError, ZeroDivisionError, sqlite3.Error):
        pass
    return '', None


def _match_found(match):
    if not isinstance(match, dict) or not isinstance(match.get('text'), str) or len(match['text']) > MATCH_CHARS:
        return None
    finder = _same_finder(match)
    if finder is None:
        return None
    conn, find, around, paired = finder
    try:
        found = find(match['text'], around)
        if found is None:
            return None
        return (*found, _second_reading(conn, paired, found[0]))
    except (ValueError, OSError, IndexError, TypeError, KeyError, sqlite3.Error):
        return None


def _match_clip(match):
    from aobana.search import audiobook
    found = _match_found(match)
    if found is None:
        return None
    conn = _audiobook_conn()
    try:
        source_id, first, last, _ = found
        known = audiobook.facts(conn, [first, last])
        if first not in known or last not in known or audiobook.TEXT_ONLY in (known[first][4], known[last][4]):
            return None
        return _audiobook_clip(conn, source_id, known[first][1], known[last][2])
    except (ValueError, OSError, IndexError, TypeError, KeyError, sqlite3.Error):
        return None


# Two audiobooks paired with one book read the same part of it when their stretches of it share
# at least this much of the shorter: two editions of one book, never two volumes or two halves
SAME_PART = 0.5


def _second_reading(conn, paired, source_id):
    from aobana.search import pairing
    from aobana.search.titles import format_audiobook_title
    mine = next((p for p in paired or [] if p[0] == source_id), None)
    if mine is None:
        return ''

    # The stretch as the pairs found it, without the margin book_audiobooks adds on each side
    def stretch(p):
        return p[1] + pairing.SPAN_MARGIN, p[2] - pairing.SPAN_MARGIN
    lo, hi = stretch(mine)
    for other in paired:
        if other[3] >= mine[3]:
            continue
        olo, ohi = stretch(other)
        shorter = min(hi - lo, ohi - olo)
        if shorter > 0 and min(hi, ohi) - max(lo, olo) >= SAME_PART * shorter:
            row = conn.execute("SELECT title, volume FROM sources WHERE id = ?", (source_id,)).fetchone()
            if row is None or not row[0]:
                return ''
            return format_audiobook_title(f"{row[0]}{chr(92)}{row[1]}" if row[1] else row[0])
    return ''


def _same_finder(match):
    from aobana.search import audiobook
    if not isinstance(match, dict) or match.get('media') == 'audio':
        return None
    work, media = match.get('work'), match.get('media')
    work = work if isinstance(work, str) else ''
    media = media if isinstance(media, str) else ''
    conn = _audiobook_conn()
    if conn is None:
        return None
    around, share = _match_place(match.get('place'))
    paired = None
    if media == 'epub':
        from aobana.search import pairing
        paired = pairing.book_audiobooks(conn, server.get_db()[1], work)

    def find(text, near=''):
        return audiobook.same_sentence(conn, text, work, media, near, share, paired)
    return conn, find, around, paired


def _item_clip(item):
    if not isinstance(item, dict):
        return None, False
    clip = _clip(item.get('audio'))
    if clip is not None:
        return clip, False
    clip = _match_clip(item.get('match'))
    return clip, clip is not None


# The most audiobook sentences an item's own audio may span, as the plan found it and the page
# sends it back: a note's NOTE_ROWS or a quote's audiobook.SAME_MAX_ROWS, with room for the
# sentences a quote's run passes over (a line of punctuation alone has no letters to match)
ITEM_SPAN_ROWS = 4 * NOTE_ROWS


def _own_ref(own):
    if not isinstance(own, dict) or not isinstance(own.get('media'), str):
        return None
    rowid = own.get('rowid')
    rowid = rowid if isinstance(rowid, int) and not isinstance(rowid, bool) else None
    try:
        if own['media'] == 'audio' and 'note' in own:
            found = _audiobook_note_rows(own)
            if found is None:
                return None
            _, _, rows, first, last = found
            return {'media': 'audio', 'rowids': [rows[first][0], rows[last][0]]}
    except (ValueError, OSError, IndexError, TypeError, KeyError, sqlite3.Error):
        return None
    if rowid is None:
        return None
    if own['media'] == 'audio':
        return {'media': 'audio', 'rowids': [rowid, rowid]}
    return {'media': own['media'], 'rowid': rowid} if own['media'] in CLIPS else None


def _item_found(item):
    if not isinstance(item, dict):
        return None, False, '', None
    ref = _own_ref(item.get('audio'))
    clip = _line_clip(ref, ITEM_SPAN_ROWS) if ref else None
    if clip is not None:
        return ref, False, '', clip
    found = _match_found(item.get('match'))
    ref = {'media': 'audio', 'rowids': [found[1], found[2]]} if found else None
    clip = _line_clip(ref, ITEM_SPAN_ROWS) if ref else None
    if clip is None:
        return None, False, '', None
    return ref, True, found[3], clip


def _card_clip(card):
    if isinstance(card, dict) and 'found' in card:
        return _line_clip(card['found'], ITEM_SPAN_ROWS) if card['found'] else None
    return _item_clip(card)[0]


def _line_context(ref):
    media, rowid, file = ref.get('media'), ref.get('rowid'), ref.get('file')
    if media not in server.MEDIA_NAMES or not isinstance(rowid, int) or isinstance(rowid, bool) \
            or not isinstance(file, str):
        return None
    from aobana.server.routes_lines import api_context
    query = {'rowid': rowid, 'file': file, 'media': media, 'before': CONTEXT_LINES, 'after': CONTEXT_LINES}
    with app.test_request_context('/api/context', query_string=query):
        response = app.make_response(api_context())
    data = response.get_json(silent=True) if response.status_code == 200 else None
    lines, at = (data or {}).get('lines'), (data or {}).get('match')
    if not isinstance(lines, list) or not isinstance(at, int) or isinstance(at, bool) or not 0 <= at < len(lines):
        return None
    # Audiobooks and every Custom-shaped medium time their context lines themselves
    rows = data.get('rows') if media == 'audio' or registry.shape(media) == 'custom' else None
    rowids = [row['rowid'] for row in rows if isinstance(row, dict) and isinstance(row.get('rowid'), int)] \
        if isinstance(rows, list) and len(rows) == len(lines) else []
    return {'lines': [line if isinstance(line, str) else '' for line in lines], 'at': [at, at],
            'audio': {'media': media, 'rowids': rowids} if rowids else None}


def _around(rows, first, last, text=1):
    lo, hi = max(0, first - CONTEXT_LINES), min(len(rows) - 1, last + CONTEXT_LINES)
    return {'lines': [html.escape(rows[i][text] or '') for i in range(lo, hi + 1)], 'at': [first - lo, last - lo]}, lo, hi


def _audiobook_note_context(ref):
    found = _audiobook_note_rows(ref)
    if found is None:
        return None
    _, _, rows, first, last = found
    out, lo, hi = _around(rows, first, last)
    out['audio'] = {'media': 'audio', 'rowids': [rows[i][0] for i in range(lo, hi + 1)]}
    return out


def _part_rows(media, file, pages=False):
    from aobana.indexing import source_ranges
    if registry.shape(media) == 'custom':
        conn = server.get_media_db(media)
        if conn is None:
            return None
        from aobana.search.custom import source_row
        source = source_row(conn, file, 'id')
        return [(row[0], row[1]) for row in conn.execute(f'SELECT id, c3 FROM {registry.TABLE[media]}_content WHERE c0 = ? ORDER BY id',
                                                         (source[0],))] or None if source else None
    if media == 'manga':
        conn = server.get_manga_db()
        if conn is None:
            return None
        return [tuple(row) if pages else (row[0], row[1]) for row in conn.execute(
            'SELECT m.rowid, m.clean_text, COALESCE(p.page, 1) FROM manga m LEFT JOIN manga_pages p ON p.rowid = m.rowid '
            'WHERE m.file = ? ORDER BY m.rowid', (file,))] or None
    db_subs, db_epub = server.get_db()
    if media == 'epub' and db_epub is not None:
        spans = db_epub.execute("SELECT first_rowid, last_rowid FROM chapters WHERE file = ?", (file,)).fetchall()
        conn, table = db_epub, 'epubs'
    elif media == 'subs' and db_subs is not None and source_ranges.ready(db_subs):
        source = db_subs.execute("SELECT id FROM sources WHERE relpath = ?", (file,)).fetchone()
        spans = db_subs.execute("SELECT first_rowid, last_rowid FROM source_ranges WHERE source_id = ? "
                                "ORDER BY first_rowid", (source[0],)).fetchall() if source else []
        conn, table = db_subs, 'subtitles'
    else:
        return None
    rows = []
    for first, last in spans:
        rows.extend((row[0], row[1]) for row in conn.execute(
            f"SELECT rowid, clean_text FROM {table} WHERE rowid BETWEEN ? AND ? AND file = ? ORDER BY rowid",
            (first, last, file)))
    return rows or None


def _text_note_rows(ref, placed=False):
    from aobana.search import audiobook
    note, media = ref.get('note'), ref.get('media')
    if not isinstance(note, dict) or not isinstance(note.get('file'), str):
        return None
    quote = audiobook.same_key(note.get('quote'), media)
    rows = _part_rows(media, note['file'], pages=media == 'manga') if quote else None
    if not rows:
        return None
    # A manga note keeps its page, not its share of the volume: its quote is looked for on that page
    page = note.get('page') if media == 'manga' else None
    if media == 'manga':
        if not isinstance(page, int) or isinstance(page, bool):
            return None
        on_page = [i for i, row in enumerate(rows) if row[2] == page]
        if not on_page:
            return None
        rows = [(row[0], row[1]) for row in rows]
    keys = [audiobook.same_key(row[1]) for row in rows]
    starts, chars, size, size_chars = [], [], 0, 0
    for row, key in zip(rows, keys):
        starts.append(size)
        chars.append(size_chars)
        size += len(key)
        size_chars += len(row[1] or '')
    joined = ''.join(keys)
    offset, total = note.get('char_offset'), note.get('char_total')
    known = all(isinstance(v, int) and not isinstance(v, bool) for v in (offset, total)) and total > 0 and 0 <= offset <= total
    if page is not None:
        near, known = chars[on_page[0]], True
    if placed and not known:
        return None
    if page is None:
        near = size_chars * offset / total if known else 0

    # A place in the keys as a place in the part's characters, where the note's offset counts: a
    # key leaves out the punctuation and spaces, more of them in one sentence than another
    def at_char(pos):
        row = bisect.bisect_right(starts, pos) - 1
        return chars[row] + (pos - starts[row]) * len(rows[row][1] or '') / max(1, len(keys[row]))
    probe = quote[:16]
    lo, hi = (starts[on_page[0]], starts[on_page[-1]] + len(keys[on_page[-1]])) if page is not None else (0, len(joined))
    found, pos = None, joined.find(probe, lo)
    while 0 <= pos < hi:
        if found is None or abs(at_char(pos) - near) < abs(at_char(found) - near):
            found = pos
        pos = joined.find(probe, pos + 1)
    if found is None:
        return None
    first = bisect.bisect_right(starts, found) - 1
    last = bisect.bisect_right(starts, found + len(quote) - 1) - 1 if note.get('selected') is True or page is not None else first
    return rows, first, min(max(last, first), first + NOTE_ROWS - 1)


def _text_note_context(ref):
    found = _text_note_rows(ref, placed=True)
    if found is None:
        return None
    rows, first, last = found
    out, _, _ = _around(rows, first, last)
    out['audio'] = None
    return out


# A reading note's context, by its work's media: its lines, the ones it stands on marked, so an export
# shows a note's whole line with or without the lines around, in every media
NOTE_CONTEXTS = registry.widen({'audio': _audiobook_note_context, 'epub': _text_note_context, 'subs': _text_note_context,
                             'custom': _text_note_context, 'manga': _text_note_context}, 'note_context')


def _context(ref):
    if not isinstance(ref, dict):
        return None
    try:
        if 'note' in ref:
            find = NOTE_CONTEXTS.get(ref.get('media'))
            return find(ref) if find else None
        return _line_context(ref)
    except (ValueError, OSError, IndexError, TypeError, KeyError, ZeroDivisionError, sqlite3.Error):
        return None


# Furigana in a context line's HTML, left out of its text
RUBY_TEXT_RE = re.compile(r'<(rt|rp)\b[^>]*>.*?</\1\s*>', re.I | re.S)
TAG_RE = re.compile(r'<[^>]+>')


def _line_text(line):
    return html.unescape(TAG_RE.sub('', RUBY_TEXT_RE.sub('', line if isinstance(line, str) else '')))


def _context_match(context, match):
    lines = context.get('lines') if isinstance(context, dict) else None
    if not isinstance(lines, list) or not lines:
        return None
    finder = _same_finder(match)
    if finder is None:
        return None
    _, find, _, _ = finder
    refs = []
    try:
        for line in lines:
            text = _line_text(line).strip()
            found = find(text) if text and len(text) <= MATCH_CHARS else None
            refs.append({'media': 'audio', 'rowids': [found[1], found[2]]} if found else None)
    except (ValueError, OSError, IndexError, TypeError, KeyError, sqlite3.Error):
        return None
    return {'lines': refs} if any(refs) else None


def _context_line_refs(context):
    audio = context.get('audio') if isinstance(context, dict) else None
    lines = context.get('lines') if isinstance(context, dict) else None
    if not isinstance(audio, dict) or not isinstance(lines, list) or len(lines) > 4 * CONTEXT_LINES + NOTE_ROWS:
        return []
    if isinstance(audio.get('lines'), list) and len(audio['lines']) == len(lines):
        refs = [ref if isinstance(ref, dict) else None for ref in audio['lines']]
    elif isinstance(audio.get('rowids'), list) and len(audio['rowids']) == len(lines):
        media = audio.get('media')
        refs = [{'media': media, 'rowids': [r, r]} if media == 'audio' else {'media': media, 'rowid': r}
                for r in audio['rowids']]
    else:
        return []
    at = context.get('at')
    own = range(at[0], at[1] + 1) if isinstance(at, list) and len(at) == 2 \
        and all(isinstance(i, int) and not isinstance(i, bool) for i in at) else range(0)
    return [None if i in own else ref for i, ref in enumerate(refs)]


# The most audiobook sentences one line of a context may take
LINE_SPAN_ROWS = 12


def _line_clip(ref, most=LINE_SPAN_ROWS):
    from aobana.search import audiobook
    if not isinstance(ref, dict):
        return None
    rowids = ref.get('rowids')
    if ref.get('media') != 'audio':
        return _clip({'media': ref.get('media'), 'rowid': ref.get('rowid')})
    if not isinstance(rowids, list) or len(rowids) != 2 \
            or not all(isinstance(r, int) and not isinstance(r, bool) for r in rowids) \
            or not 0 <= rowids[1] - rowids[0] < most:
        return None
    try:
        conn = _audiobook_conn()
        known = audiobook.facts(conn, rowids) if conn is not None else {}
        if rowids[0] not in known or rowids[1] not in known or known[rowids[0]][0] != known[rowids[1]][0] \
                or audiobook.TEXT_ONLY in (known[rowids[0]][4], known[rowids[1]][4]):
            return None
        return _audiobook_clip(conn, known[rowids[0]][0], known[rowids[0]][1], known[rowids[1]][2])
    except (ValueError, OSError, IndexError, TypeError, KeyError, sqlite3.Error):
        return None


def _items(body, key='items'):
    items = body.get(key) if isinstance(body, dict) else None
    if not isinstance(items, list) or len(items) > MAX_ITEMS:
        abort(400)
    return items


def _seconds(clip):
    return (round(clip.seconds, 2) if clip.seconds else 0.0) if clip else None


# The newest plan each page asked for, by the page's client token: an older one still running
# for the same page stops at its next item (a switch flipped, or the window opened again)
_LOOKS = {}
_LOOKS_LOCK = threading.Lock()
LOOK_PAGES = 64


def _look_start(client):
    if not isinstance(client, str) or not client or len(client) > 100:
        return ''
    look = uuid.uuid4().hex
    with _LOOKS_LOCK:
        _LOOKS.pop(client, None)
        _LOOKS[client] = look
        while len(_LOOKS) > LOOK_PAGES:
            _LOOKS.pop(next(iter(_LOOKS)))
    return look


def _look_stale(client, look):
    if not look:
        return False
    with _LOOKS_LOCK:
        return _LOOKS.get(client) != look
