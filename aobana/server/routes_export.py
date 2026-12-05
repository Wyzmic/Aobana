import base64
import bisect
import codecs
import concurrent.futures
import datetime
import html
import os
import re
import sqlite3
import subprocess
import threading
import urllib.parse
import uuid

from flask import abort, jsonify, request, send_file

from aobana import paths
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
    if fact is None:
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
    source = audiobook.source_of(conn, book)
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
    return conn, source['id'], rows, first, last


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
    except (ValueError, OSError, IndexError, TypeError, KeyError):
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
        if first not in known or last not in known:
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
    from aobana.server.routes_reader import api_context
    query = {'rowid': rowid, 'file': file, 'media': media, 'before': CONTEXT_LINES, 'after': CONTEXT_LINES}
    with app.test_request_context('/api/context', query_string=query):
        response = app.make_response(api_context())
    data = response.get_json(silent=True) if response.status_code == 200 else None
    lines, at = (data or {}).get('lines'), (data or {}).get('match')
    if not isinstance(lines, list) or not isinstance(at, int) or isinstance(at, bool) or not 0 <= at < len(lines):
        return None
    rows = data.get('rows') if media in ('audio', 'custom') else None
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


def _part_rows(media, file):
    from aobana.indexing import source_ranges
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
    rows = _part_rows(media, note['file']) if quote else None
    if not rows:
        return None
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
    if placed and not known:
        return None
    near = size_chars * offset / total if known else 0

    # A place in the keys as a place in the part's characters, where the note's offset counts: a
    # key leaves out the punctuation and spaces, more of them in one sentence than another
    def at_char(pos):
        row = bisect.bisect_right(starts, pos) - 1
        return chars[row] + (pos - starts[row]) * len(rows[row][1] or '') / max(1, len(keys[row]))
    probe = quote[:16]
    found, pos = None, joined.find(probe)
    while pos >= 0:
        if found is None or abs(at_char(pos) - near) < abs(at_char(found) - near):
            found = pos
        pos = joined.find(probe, pos + 1)
    if found is None:
        return None
    first = bisect.bisect_right(starts, found) - 1
    last = bisect.bisect_right(starts, found + len(quote) - 1) - 1 if note.get('selected') is True else first
    return rows, first, min(max(last, first), first + NOTE_ROWS - 1)


def _text_note_context(ref):
    found = _text_note_rows(ref, placed=True)
    if found is None:
        return None
    rows, first, last = found
    out, _, _ = _around(rows, first, last)
    out['audio'] = None
    return out


# A reading note's context, by its work's media; the others have none
NOTE_CONTEXTS = {'audio': _audiobook_note_context, 'epub': _text_note_context, 'subs': _text_note_context}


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
        if rowids[0] not in known or rowids[1] not in known or known[rowids[0]][0] != known[rowids[1]][0]:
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


@app.route('/api/export/plan', methods=['POST'])
def api_export_plan():
    server._require_page()
    body = request.get_json(silent=True)
    items = _items(body)
    client = body.get('client')
    look = _look_start(client)
    with_context = body.get('context') is True
    with_sound = with_context and body.get('context_audio') is True
    seconds, matched, contexts, extra, found, names = [], 0, [], 0.0, [], []
    for item in items:
        if _look_stale(client, look):
            return jsonify({'error': 'stopped'}), 409
        ref, came, name, clip = _item_found(item)
        matched += came
        seconds.append(_seconds(clip))
        found.append(ref)
        names.append(name or None)
        if with_context:
            context = _context(item.get('context')) if isinstance(item, dict) else None
            if context is not None:
                if not with_sound:
                    context['audio'] = None
                elif context.get('audio') is None:
                    context['audio'] = _context_match(context, item.get('match'))
                # One line at a time, in its lines' order (_context_line_refs): the page sends them back
                refs = _context_line_refs(context)
                context['audio'] = {'lines': refs} if any(refs) else None
                heard = [s for s in (_seconds(_line_clip(ref)) for ref in refs if ref) if s]
                context['seconds'] = round(sum(heard), 2) if heard else None
                extra += context['seconds'] or 0
            contexts.append(context)
    heard = [s for s in seconds if s is not None]
    answer = {'ffmpeg': bool(paths.ffmpeg_path()), 'audio': len(heard), 'matched': matched,
              'bytes': int((sum(heard) + extra) * PAGE_BYTES_PER_SECOND), 'seconds': seconds,
              'found': found, 'names': names, 'blocked': overlapping_media_folder()}
    if with_context:
        answer['contexts'] = contexts
    return jsonify(answer)


@app.route('/api/export/voices', methods=['POST'])
def api_export_voices():
    server._require_page()
    from aobana.search import audiobook, pairing
    matches = _items(request.get_json(silent=True), 'matches')
    conn, db_epub = _audiobook_conn(), server.get_db()[1]
    paired, out = {}, []
    for match in matches:
        voice = None
        try:
            if conn is not None and isinstance(match, dict) and match.get('media') == 'audio' and isinstance(match.get('note'), dict):
                found = _audiobook_note_rows(match)
                if found is not None and audiobook.heard(conn, [found[1]]):
                    _, _, rows, first, last = found
                    said = audiobook.row_source(conn, rows[first][0])
                    voice = {'file': said[1], 'rows': [row[0] for row in rows[first:last + 1]]} if said else None
            elif conn is not None and db_epub is not None and isinstance(match, dict) and match.get('media') == 'epub' \
                    and isinstance(match.get('text'), str) and 0 < len(match['text']) <= MATCH_CHARS \
                    and isinstance(match.get('work'), str):
                work = match['work']
                if work not in paired:
                    paired[work] = pairing.book_audiobooks(conn, db_epub, work)
                if paired[work]:
                    around, share = _match_place(match.get('place'))
                    found = audiobook.same_sentence(conn, match['text'], work, 'epub', around, share, paired[work])
                    if found and audiobook.heard(conn, [found[0]]):
                        said = audiobook.row_source(conn, found[1])
                        voice = {'file': said[1], 'rows': list(range(found[1], found[2] + 1))} if said else None
        except (ValueError, OSError, IndexError, TypeError, KeyError, sqlite3.Error):
            voice = None
        out.append(voice)
    return jsonify({'voices': out})


@app.route('/api/export/marked', methods=['POST'])
def api_export_marked():
    server._require_page()
    from aobana.server import routes_reader as reader
    wanted = {}
    for ref in _items(request.get_json(silent=True), 'notes'):
        if not isinstance(ref, dict) or not all(isinstance(ref.get(k), str) and ref.get(k) for k in ('media', 'folder', 'id')):
            continue
        media = ref['media'].strip().lower()
        if media in reader._READER_ALLOWED_MEDIA:
            wanted.setdefault(f"{media}:{reader._work_folder(media, ref['folder'])}", set()).add(ref['id'])
    now = int(datetime.datetime.now().timestamp())
    works = {}
    with reader._READER_NOTES_LOCK:
        doc = reader._read_reader_notes()
        for wkey, ids in wanted.items():
            notes = doc['works'].get(wkey)
            if not isinstance(notes, list):
                continue
            hit = False
            for note in notes:
                if isinstance(note, dict) and note.get('id') in ids:
                    note['exported_at'] = now
                    hit = True
            if hit:
                works[wkey] = reader._sorted_work_notes(notes)
        if works:
            reader._write_reader_notes(doc)
    return jsonify({'ok': True, 'at': now, 'works': works})


def _written(folder, stem, ext, data):
    try:
        path, same = _write(folder, stem, ext, data)
    except OSError as error:
        return jsonify({'error': 'write', 'detail': str(error)}), 500
    return jsonify(dict(_answer(path), same=same))


@app.route('/api/title-keys', methods=['POST'])
def api_title_keys():
    server._require_page()
    from aobana.search import titles
    names = _items(request.get_json(silent=True), 'titles')
    return jsonify({'keys': [titles.get_sort_key(name).hex() if isinstance(name, str) else '' for name in names]})


@app.route('/api/export', methods=['POST'])
def api_export():
    server._require_page()
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        abort(400)
    kind, fmt = body.get('kind'), body.get('format')
    if kind not in KINDS or fmt not in FORMATS:
        return jsonify({'error': 'Unknown kind or format'}), 400
    blocked = overlapping_media_folder()
    if blocked:
        return jsonify({'error': 'inside_media', 'folder': blocked}), 409
    folder, stem = _target(kind, fmt, body.get('name'), body.get('stamp') is True)
    if fmt != 'html':
        text = body.get('text')
        if not isinstance(text, str) or not text.strip() or len(text) > MAX_TEXT:
            return jsonify({'error': 'Nothing to write'}), 400
        data = (codecs.BOM_UTF8 if fmt == 'txt' else b'') + (text.rstrip() + '\n').encode('utf-8')
        return _written(folder, stem, fmt, data)
    page = body.get('page')
    if not isinstance(page, dict):
        abort(400)
    cards = _items(page, 'cards')
    if not cards:
        return jsonify({'error': 'Nothing to write'}), 400
    if body.get('audio') is False:
        return _written(folder, stem, 'html', page_html(page, cards, [None] * len(cards)).encode('utf-8'))
    if not paths.ffmpeg_path():
        return jsonify({'error': 'ffmpeg'}), 503
    # Each card's own line's audio, as the plan found it, then each line of its context with audio, cut together
    clips = [_card_clip(card) for card in cards]
    places = []
    for n, card in enumerate(cards):
        refs = _context_line_refs(card.get('context')) if isinstance(card, dict) else []
        for i, ref in enumerate(refs):
            clip = _line_clip(ref) if ref else None
            if clip:
                places.append((n, i))
                clips.append(clip)
    if not any(clips):
        return jsonify({'error': 'no_audio'}), 400
    job = uuid.uuid4().hex
    with _JOBS_LOCK:
        for old in [k for k, v in _JOBS.items() if v.get('finished')][:-8]:
            _JOBS.pop(old, None)
        _JOBS[job] = {'done': 0, 'total': sum(1 for c in clips if c), 'finished': False}
    threading.Thread(target=_page_job, args=(job, page, cards, clips, places, folder, stem), daemon=True).start()
    return jsonify({'job': job})


@app.route('/api/export/job/<job>')
def api_export_job(job):
    with _JOBS_LOCK:
        state = dict(_JOBS.get(job) or {})
    if not state:
        return jsonify({'error': 'Unknown job'}), 404
    return jsonify(state)


def _progress(job, **change):
    with _JOBS_LOCK:
        if job in _JOBS:
            _JOBS[job].update(change)


def _cut(clip):
    from aobana.server.audio_cut import cut_mp3, level_mp3
    if clip.start is None:
        return level_mp3(clip.path, clip.gain, timeout=120)
    return cut_mp3(clip.path, clip.start, clip.end, timeout=60, gain_db=clip.gain)


def _page_job(job, page, cards, clips, places, folder, stem):
    from aobana.server.audio_cut import FfmpegMissing
    audio = [None] * len(clips)
    # The cards with a clip that could not be cut, its own or one of its context's lines
    owners = list(range(len(cards))) + [n for n, _ in places]
    missing = set()
    try:
        wanted = [i for i, clip in enumerate(clips) if clip]
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            futures = {pool.submit(_cut, clips[i]): i for i in wanted}
            done = 0
            for future in concurrent.futures.as_completed(futures):
                i = futures[future]
                try:
                    audio[i] = base64.b64encode(future.result()).decode('ascii')
                except FfmpegMissing:
                    raise
                except (ValueError, OSError, subprocess.SubprocessError):
                    missing.add(owners[i])
                done += 1
                _progress(job, done=done)
        if not any(audio):
            _progress(job, finished=True, error='no_audio')
            return
        own, around = audio[:len(cards)], [{} for _ in cards]
        for (n, i), cut in zip(places, audio[len(cards):]):
            if cut:
                around[n][i] = cut
        path, same = _write(folder, stem, 'html', page_html(page, cards, own, around).encode('utf-8'))
        _progress(job, finished=True, result=dict(_answer(path), missing=len(missing), same=same))
    except FfmpegMissing:
        _progress(job, finished=True, error='ffmpeg')
    except Exception as error:
        _progress(job, finished=True, error='write', detail=str(error))


def _text(value, limit=20000):
    return html.escape(value[:limit] if isinstance(value, str) else '')


def _lines(value):
    return _text(value).replace('\n', '<br>')


def _context_lines(card):
    context = card.get('context')
    lines = context.get('lines') if isinstance(context, dict) else None
    at = context.get('at') if isinstance(context, dict) else None
    if not isinstance(lines, list) or len(lines) > 4 * CONTEXT_LINES + NOTE_ROWS or not isinstance(at, list) \
            or len(at) != 2 or not all(isinstance(i, int) and not isinstance(i, bool) for i in at) \
            or not 0 <= at[0] <= at[1] < len(lines):
        return [], []
    lines = [line if isinstance(line, str) else '' for line in lines]
    return lines[:at[0]], lines[at[1] + 1:]


def page_html(page, cards, audio, around=None):
    lang = 'ja' if page.get('lang') == 'ja' else 'en'
    note_label = _text(page.get('note_label'), 40)
    line_label = _text(page.get('line_label'), 40)
    voice_label = _text(page.get('voice_label'), 40)
    around = around if around is not None else [None] * len(cards)
    out = []
    for n, (card, clip, more) in enumerate(zip(cards, audio, around), 1):
        card = card if isinstance(card, dict) else {}
        sentence, source, note = card.get('sentence'), card.get('source'), card.get('note')
        before, after = _context_lines(card)
        more = more if isinstance(more, dict) else {}
        skip = len(before) + 1

        def cx(line, i):
            cut = more.get(i)
            if not cut:
                return f'<p class="cx" lang="ja">{_lines(line)}</p>'
            return (f'<p class="cx ln" lang="ja"><button type="button" class="lp" aria-label="{line_label}">▶</button>'
                    f'{_lines(line)}<audio class="cx" preload="none" src="data:audio/mpeg;base64,{cut}"></audio></p>')
        body = [cx(line, i) for i, line in enumerate(before)]
        if isinstance(sentence, str) and sentence.strip():
            parts = card.get('parts')
            if isinstance(parts, list) and len(parts) == 3 and all(isinstance(p, str) for p in parts) \
                    and ''.join(parts) == sentence:
                text = f'{_lines(parts[0])}<mark>{_lines(parts[1])}</mark>{_lines(parts[2])}'
            else:
                text = _lines(sentence)
            body.append(f'<p class="ja" lang="ja">{text}</p>')
        body += [cx(line, skip + i) for i, line in enumerate(after)]
        if isinstance(source, str) and source.strip():
            body.append(f'<p class="src">{_text(source, 600)}</p>')
        if isinstance(note, str) and note.strip():
            body.append(f'<div class="note"><b>{note_label}</b>{_lines(note)}</div>')
        if clip:
            body.append(f'<audio controls preload="metadata" src="data:audio/mpeg;base64,{clip}"></audio>')
            # The audiobook it came from, where another reads the same part (_second_reading)
            voice = card.get('voice')
            if isinstance(voice, str) and voice.strip():
                body.append(f'<p class="voice">{voice_label}: <span lang="ja">{_text(voice, 200)}</span></p>')
        # The number on a line of its own above, so every line of the card starts at its edge
        out.append(f'<article class="card"><div class="n">{n}</div>{"".join(body)}</article>')
    play = (f'<button type="button" id="all">▶ {_text(page.get("play_all"), 40)}</button>'
            if any(audio) else '')
    icon = _icon()
    icon = f'<link rel="icon" type="image/svg+xml" href="{icon}">\n' if icon else ''
    return PAGE.format(lang=lang, title=_text(page.get('title'), 200), meta=_text(page.get('meta'), 400),
                       play=play, cards='\n'.join(out), icon=icon)


def _icon():
    try:
        with open(os.path.join(paths.BASE_DIR, 'static', 'aobana.svg'), 'rb') as fh:
            return 'data:image/svg+xml;base64,' + base64.b64encode(fh.read()).decode('ascii')
    except OSError:
        return ''


PAGE = '''<!doctype html><html lang="{lang}"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="generator" content="Aobana">
{icon}<title>{title}</title>
<style>
:root{{--paper:#edf0f4;--sheet:#fff;--ink:#111720;--mute:#566273;--rule:#d2d9e2;--tsuyu:#2453d1;--tint:#e2eafc;color-scheme:light}}
@media (prefers-color-scheme:dark){{:root{{--paper:#11151b;--sheet:#192029;--ink:#e5eaf0;--mute:#9aa6b5;--rule:#2c3644;--tsuyu:#7ea4ff;--tint:#1c2946;color-scheme:dark}}}}
*{{box-sizing:border-box}}
body{{margin:0;background:var(--paper);color:var(--ink);font:16px/1.6 "Hiragino Sans","Noto Sans JP","Yu Gothic UI","Meiryo",system-ui,sans-serif}}
.wrap{{max-width:760px;margin:0 auto;padding:28px max(16px,env(safe-area-inset-right)) 40px max(16px,env(safe-area-inset-left))}}
h1{{font-size:26px;line-height:1.35;margin:0 0 4px;overflow-wrap:anywhere}}
.meta{{color:var(--mute);font-size:14px;margin:0 0 18px;display:flex;gap:12px;flex-wrap:wrap;align-items:center}}
button{{font:inherit;font-size:14px;border:0;border-radius:999px;padding:6px 14px;background:var(--tsuyu);color:var(--sheet);cursor:pointer}}
.card{{background:var(--sheet);border:1px solid var(--rule);border-radius:12px;padding:14px 16px;margin-bottom:12px}}
.card.playing{{border-color:var(--tsuyu)}}
.n{{color:var(--mute);font-size:13px;line-height:1.3;margin:0 0 2px}}
.ja{{font-size:18px;line-height:1.6;font-weight:600;margin:0 0 4px;overflow-wrap:anywhere}}
.src{{color:var(--mute);font-size:13px;margin:0 0 8px;overflow-wrap:anywhere}}
.voice{{color:var(--mute);font-size:13px;margin:6px 0 0;overflow-wrap:anywhere}}
.note{{background:var(--tint);border-radius:8px;padding:8px 10px;margin:0 0 10px;font-size:15px;overflow-wrap:anywhere}}
.note b{{display:block;font-size:12px;color:var(--mute);font-weight:500}}
.cx{{color:var(--mute);font-size:16px;line-height:1.6;margin:0 0 4px;overflow-wrap:anywhere}}
.ja+.cx{{margin-top:2px}}
mark{{background:var(--tint);color:var(--tsuyu);border-radius:3px;padding:0 2px}}
.lp{{font-size:11px;line-height:1;padding:3px 6px;margin:0 6px 0 0;vertical-align:2px;background:var(--tint);color:var(--tsuyu)}}
.cx.on{{color:var(--ink)}}
.cx.on .lp{{background:var(--tsuyu);color:var(--sheet)}}
audio.cx{{display:none}}
.card>:last-child{{margin-bottom:0}}
audio{{display:block;width:100%;height:36px}}
</style></head><body><main class="wrap">
<h1>{title}</h1>
<p class="meta"><span>{meta}</span>{play}</p>
{cards}
</main>
<script>
const every=[...document.querySelectorAll('audio')];const players=every.filter(p=>!p.classList.contains('cx'));let at=-1;
function mark(p){{document.querySelectorAll('.card').forEach(c=>c.classList.toggle('playing',!!p&&c.contains(p)))}}
function next(){{at++;if(at>=players.length){{at=-1;mark(null);return}}const p=players[at];mark(p);p.currentTime=0;p.play().catch(()=>{{}})}}
every.forEach(p=>{{p.addEventListener('play',()=>{{every.forEach(q=>{{if(q!==p)q.pause()}});mark(p);if(at>=0)at=players.indexOf(p)}});p.addEventListener('ended',()=>{{if(at>=0)next();else mark(null)}})}});
const all=document.getElementById('all');if(all)all.onclick=()=>{{every.forEach(q=>q.pause());at=-1;next()}};
document.querySelectorAll('.lp').forEach(b=>{{const a=b.parentElement.querySelector('audio');b.onclick=()=>{{if(a.paused){{at=-1;a.currentTime=0;a.play().catch(()=>{{}})}}else a.pause()}};a.addEventListener('play',()=>b.parentElement.classList.add('on'));['pause','ended'].forEach(e=>a.addEventListener(e,()=>b.parentElement.classList.remove('on')))}});
</script></body></html>
'''


@app.route('/exports/<path:rel>')
def exports_file(rel):
    path = _exports_file(rel)
    kind = SERVED.get(os.path.splitext(path or '')[1].lower())
    if path is None or kind is None:
        abort(404)
    response = send_file(path, mimetype=kind, conditional=True, max_age=0)
    response.headers['Cache-Control'] = 'private, no-cache'
    response.headers['X-Content-Type-Options'] = 'nosniff'
    if kind.startswith('text/html'):
        response.headers['Content-Security-Policy'] = PAGE_POLICY
    return response


@app.route('/api/export/open-folder', methods=['POST'])
def api_export_open_folder():
    server._require_page()
    if server.ON_PHONE:
        return jsonify({'error': 'phone'}), 400
    body = request.get_json(silent=True) or {}
    path = _exports_file(body.get('file') if isinstance(body, dict) else None)
    if path is None:
        return jsonify({'error': 'missing'}), 404
    from aobana.server import library
    error = library._os_open(os.path.dirname(path))
    return (jsonify({'error': error}), 500) if error else jsonify({'ok': True})
