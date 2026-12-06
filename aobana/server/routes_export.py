import base64
import bisect
import codecs
import collections
import concurrent.futures
import datetime
import filecmp
import html
import hashlib
import html.parser
import json
import math
import os
import re
import shutil
import sqlite3
import stat
import subprocess
import threading
import unicodedata
import urllib.parse
import uuid

from flask import abort, jsonify, request, send_file

from aobana import paths
from aobana.server import app as server
from aobana.server import export_stream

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


def _part_rows(media, file, pages=False):
    from aobana.indexing import source_ranges
    if media == 'custom':
        conn = server.get_custom_db()
        if conn is None:
            return None
        from aobana.utils import name_key
        source = conn.execute('SELECT id FROM sources WHERE replace(relpath, char(92), ?) = ?', ('/', name_key(file))).fetchone()
        return [(row[0], row[1]) for row in conn.execute('SELECT id, c3 FROM custom_content WHERE c0 = ? ORDER BY id',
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
NOTE_CONTEXTS = {'audio': _audiobook_note_context, 'epub': _text_note_context, 'subs': _text_note_context,
                 'custom': _text_note_context, 'manga': _text_note_context}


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


# What a page's buttons say, from the page that asks for it (exports.js, in the language of the app)
PAGE_LABELS = ('play_all', 'note_label', 'line_label', 'voice_label', 'pause_label', 'with_context', 'play_card',
               'speed_label', 'volume_label', 'slower_label', 'faster_label', 'theme_label', 'theme_paper',
               'theme_haze', 'theme_night', 'theme_midnight')
# The page's words in each language, for its language button: its labels, its title and its count line
WORD_KEYS = PAGE_LABELS + ('title', 'meta')
# Aobana's four themes as the page's colours (app.css): the scheme, the page, a card, the text, muted
# text, a rule, the accent and its tint; the light two, then the dark two
PAGE_THEMES = {
    'paper': ('light', '#f7f7f5', '#ffffff', '#1d2330', '#5b6576', '#e2e5ea', '#1f5fc4', 'rgba(43,114,231,.10)'),
    'haze': ('light', '#e4eaf1', '#f4f7fa', '#1b2433', '#4f5d70', '#cfd8e3', '#1c56b5', 'rgba(37,103,212,.12)'),
    'night': ('dark', '#181a1b', '#202225', '#f1f1f1', '#a0b0c0', '#2f3136', '#6aa6ff', 'rgba(61,139,253,.15)'),
    'midnight': ('dark', '#000000', '#080808', '#e0e0e0', '#888888', '#1a1a1a', '#6aa6ff', 'rgba(61,139,253,.15)'),
}
LIGHT_THEMES, DARK_THEMES = ('paper', 'haze'), ('night', 'midnight')
# The button for the lines around: a line with a fainter one above and below it
CONTEXT_ICON = ('<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true">'
                '<path d="M5 6h14M5 18h14" opacity=".5"/><path d="M4 12h16" stroke-width="2.6"/></svg>')
PALETTE_ICON = ('<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" '
                'stroke-linejoin="round" aria-hidden="true"><path d="M12 22a10 10 0 1 1 10-10c0 2.8-2.2 4-4 4h-2a2 2 0 0 0-1.6 3.2'
                'c.5.7.1 2.8-2.4 2.8z"/><circle cx="7.5" cy="10.5" r="1.2" fill="currentColor" stroke="none"/><circle cx="11" '
                'cy="6.8" r="1.2" fill="currentColor" stroke="none"/><circle cx="16" cy="7.8" r="1.2" fill="currentColor" stroke="none"/></svg>')
# The format of the page with audio: 2 since Aobana 3.4, written in the page (aobana-page), so a later
# format knows what it reads. The pages of 3.2 and 3.3, the releases with exports before it, have no
# mark; the first line of each one's script tells them apart (OLD_PAGE_MARKS: 3.3's, then 3.2's)
PAGE_FORMAT = 2
OLD_PAGE_MARKS = ("const every=[...document.querySelectorAll('audio')];const players=every.filter(p=>!p.classList.contains('cx'))",
                  "const players=[...document.querySelectorAll('audio')];let at=-1;")
PLAY_ICON = ('<svg class="ip" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" '
             'stroke-linejoin="round" aria-hidden="true"><path d="m9 5 11 7-11 7z"/></svg>'
             '<svg class="iz" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" '
             'stroke-linejoin="round" aria-hidden="true"><path d="M8 5v14M16 5v14"/></svg>')


def _label(text, cls='lbl', tag='span', key=None):
    k = f' data-k="{key}"' if key else ''
    return f'<{tag} class="{cls}" data-label="{text}"{k}></{tag}>'


def _page_theme(theme):
    theme = theme if isinstance(theme, dict) else {}
    mode = theme.get('mode') if theme.get('mode') in ('device', 'light', 'dark') else 'device'
    light = theme.get('light') if theme.get('light') in LIGHT_THEMES else 'paper'
    dark = theme.get('dark') if theme.get('dark') in DARK_THEMES else 'night'
    return mode, light, dark


def _theme_vars(name):
    scheme, page, card, ink, mute, rule, accent, soft = PAGE_THEMES[name]
    return (f'--paper:{page};--sheet:{card};--ink:{ink};--mute:{mute};--rule:{rule};--tsuyu:{accent};--soft:{soft};'
            f'--tint:color-mix(in srgb,{accent} 13%,{card});color-scheme:{scheme}')


def _theme_css(light, dark):
    return (f':root{{{_theme_vars(light)}}}\n@media (prefers-color-scheme:dark){{:root{{{_theme_vars(dark)}}}}}\n'
            + '\n'.join(f'html[data-theme="{name}"]{{{_theme_vars(name)}}}' for name in PAGE_THEMES))


def _say(template, n, date):
    text = re.sub(r'\{n\|([^|}]*)\|([^}]*)\}', lambda m: m.group(1) if n == 1 else m.group(2), template)
    return text.replace('{n}', f'{n:,}').replace('{date}', date)


def _page_words(words):
    if not isinstance(words, dict):
        return None
    out = {}
    for lang in ('ja', 'en'):
        said = words.get(lang)
        if not isinstance(said, dict) or not all(isinstance(said.get(k), str) for k in WORD_KEYS):
            return None
        out[lang] = {k: said[k][:400 if k == 'meta' else 200 if k == 'title' else 40] for k in WORD_KEYS}
    return out


def page_html(page, cards, audio, around=None):
    lang = 'ja' if page.get('lang') == 'ja' else 'en'
    label = {key: _text(page.get(key), 40) for key in PAGE_LABELS}
    mode, light, dark = _page_theme(page.get('theme'))
    words = _page_words(page.get('words'))
    around = around if around is not None else [None] * len(cards)
    out, voiced, with_context = [], 0, False
    for n, (card, clip, more) in enumerate(zip(cards, audio, around), 1):
        card = card if isinstance(card, dict) else {}
        sentence, source, note = card.get('sentence'), card.get('source'), card.get('note')
        before, after = _context_lines(card)
        more = more if isinstance(more, dict) else {}
        skip = len(before) + 1
        heard = 0

        def line(kind, text, cut, preload='none'):
            nonlocal heard
            if not cut:
                return f'<p class="{kind}" lang="ja">{text}</p>'
            heard += 1
            return (f'<p class="{kind} ln" lang="ja"><button type="button" class="lp" aria-label="{label["line_label"]}" data-ka="line_label">'
                    f'{PLAY_ICON}</button><span class="t">{text}</span>'
                    f'<audio preload="{preload}" src="data:audio/mpeg;base64,{cut}"></audio></p>')
        body = [line('cx', _lines(text), more.get(i)) for i, text in enumerate(before)]
        if isinstance(sentence, str) and sentence.strip():
            parts = card.get('parts')
            if isinstance(parts, list) and len(parts) == 3 and all(isinstance(p, str) for p in parts) \
                    and ''.join(parts) == sentence:
                text, kind = f'{_lines(parts[0])}<mark>{_lines(parts[1])}</mark>{_lines(parts[2])}', 'ja quoted'
            else:
                text, kind = _lines(sentence), 'ja'
            body.append(line(kind, text, clip, 'metadata'))
        elif clip:
            # A note with no quote has the audio of its place and no sentence: its ▶ on a row of its own
            body.append(line('ja', '', clip, 'metadata'))
        body += [line('cx', _lines(text), more.get(skip + i)) for i, text in enumerate(after)]
        if isinstance(source, str) and source.strip():
            body.append(f'<p class="src">{_text(source, 600)}</p>')
        if isinstance(note, str) and note.strip():
            body.append(f'<div class="note">{_label(label["note_label"], tag="b", key="note_label")}{_lines(note)}</div>')
        # The audiobook it came from, where another reads the same part (_second_reading)
        voice = card.get('voice')
        if clip and isinstance(voice, str) and voice.strip():
            body.append(f'<p class="voice">{_label(label["voice_label"], key="voice_label")}<span lang="ja">{_text(voice, 200)}</span></p>')
        voiced += heard > 0
        with_context = with_context or heard > (1 if clip else 0)
        # The number above the card's lines, in the ▶ column on a page with audio; beside it, where the
        # card has more than one line to hear, its button for them all, where the lines' text starts
        play = (f'<button type="button" class="cp" aria-label="{label["play_card"]}" data-ka="play_card">{PLAY_ICON}'
                f'{_label(label["play_card"], key="play_card")}</button>' if heard > 1 else '')
        out.append(f'<article class="card"><div class="head">{_label(n, "n lbl", "div")}{play}</div>{"".join(body)}</article>')
    # The theme button, with the app's four themes, and the language button where the page has both
    # languages' words; on every page, with audio or not
    pick = ''.join(f'<button type="button" class="look-opt" data-theme="{name}" role="menuitemradio" aria-checked="false" '
                   f'aria-label="{label["theme_" + name]}" data-ka="theme_{name}">'
                   f'<span class="sw {name}"></span>{_label(label["theme_" + name], key="theme_" + name)}</button>'
                   for name in PAGE_THEMES)
    tools = (f'<div class="look"><button type="button" class="look-btn" aria-label="{label["theme_label"]}" data-ka="theme_label" '
             f'title="{label["theme_label"]}" data-kt="theme_label" aria-haspopup="menu" aria-expanded="false">{PALETTE_ICON}</button>'
             f'<div class="look-panel" role="menu">{pick}</div></div>')
    if words:
        tools += (f'<button type="button" class="lang-btn" aria-label="{"English" if lang == "ja" else "日本語"}" '
                  f'title="{"English" if lang == "ja" else "日本語"}">{_label("A" if lang == "ja" else "あ")}</button>')
    tools = f'<div class="tools">{tools}</div>'
    bar = f'<div class="bar" role="toolbar"><span class="grow"></span>{tools}</div>'
    if voiced:
        every = ''
        if voiced > 1:
            every = f'<button type="button" id="all" class="all">{PLAY_ICON}{_label(label["play_all"], key="play_all")}</button>'
            if with_context:
                every += (f'<button type="button" id="ctx" class="all ctx" aria-pressed="false">{CONTEXT_ICON}'
                          f'{_label(label["with_context"], key="with_context")}</button>')
        # The speed as the app's player has it: a button with the speed that opens a slider with − and +,
        # on a phone the slider itself in the bar (player-ui.js .audio-speed)
        # On a phone the theme and language buttons go up on the first row, at the right of すべて再生 and
        # 前後の文を含める, the speed and volume on the row below (CSS order)
        bar = (f'<div class="bar" role="toolbar">{every}<span class="grow"></span>'
               f'<div class="speed"><button type="button" class="speed-btn" aria-label="{label["speed_label"]}" data-ka="speed_label" '
               f'aria-expanded="false" title="{label["speed_label"]}" data-kt="speed_label">{_label("1×")}</button>'
               f'<div class="speed-panel">{_label(label["speed_label"], "speed-name lbl", key="speed_label")}'
               f'<output class="speed-value lbl" data-label="1.00×"></output><div class="speed-row">'
               f'<button type="button" class="step" data-step="-1" aria-label="{label["slower_label"]}" data-ka="slower_label">{_label("−")}</button>'
               f'<input type="range" id="rate" min=".25" max="3" step=".05" value="1" aria-label="{label["speed_label"]}" data-ka="speed_label">'
               f'<button type="button" class="step" data-step="1" aria-label="{label["faster_label"]}" data-ka="faster_label">{_label("+")}</button>'
               f'</div></div></div>'
               f'<label class="vol">{_label(label["volume_label"], key="volume_label")}'
               f'<input type="range" id="vol" min="0" max="1" step=".01" value="1" aria-label="{label["volume_label"]}" data-ka="volume_label"></label>'
               f'{tools}<span class="brk"></span></div>')
    icon = _icon()
    icon = f'<link rel="icon" type="image/svg+xml" href="{icon}">\n' if icon else ''
    # The page's words as data, never as code: < written as its escape, so no text ends the script
    said = ('<script type="application/json" id="words">'
            + json.dumps(words, ensure_ascii=False).replace('<', '\\u003c').replace('&', '\\u0026') + '</script>\n') if words else ''
    fixed = {'light': light, 'dark': dark}.get(mode)
    fill = {'lang': lang, 'title': _text(page.get('title'), 200), 'meta': _text(page.get('meta'), 400),
            'bar': bar, 'cards': '\n'.join(out), 'icon': icon, 'format': str(PAGE_FORMAT), 'look': PAGE_LOOK,
            'wrap': 'wrap voiced' if voiced else 'wrap', 'pause': label['pause_label'], 'play': label['line_label'],
            'themes': _theme_css(light, dark), 'words': said,
            'theme': (f' data-theme="{fixed}"' if fixed else '') + f' data-light="{light}" data-dark="{dark}"'}
    # One pass, so nothing a card says is read as a slot
    return re.sub(r'\{\{(\w+)\}\}', lambda m: fill[m.group(1)], PAGE)


def _icon():
    try:
        with open(os.path.join(paths.BASE_DIR, 'static', 'aobana.svg'), 'rb') as fh:
            return 'data:image/svg+xml;base64,' + base64.b64encode(fh.read()).decode('ascii')
    except OSError:
        return ''


# The page's look and keys follow the app's: a control's words drawn from data-label and never selected;
# a line's ▶ plain in a column as tall as its first line (player.css .audiobook-line); the line playing
# lit as the app lights it, and the last one heard kept lit, where Space plays it again and ← and → go
# on from; with nothing played yet, Space and → start the first card on the screen; the speed's slider and its − and + (player-ui.js); Space, ← and → left to a field, to IME
# input and to a button the keyboard reached, a clicked button letting them go
PAGE = '''<!doctype html><html lang="{{lang}}"{{theme}}><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="generator" content="Aobana">
<meta name="aobana-page" content="{{format}}">
<meta name="aobana-look" content="{{look}}">
{{icon}}<title>{{title}}</title>
<style>
{{themes}}
:root{--gut:22px}
*{box-sizing:border-box}
body{margin:0;background:var(--paper);color:var(--ink);font:16px/1.6 "Hiragino Sans","Noto Sans JP","Yu Gothic UI","Meiryo",system-ui,sans-serif}
.wrap{max-width:760px;margin:0 auto;padding:28px max(16px,env(safe-area-inset-right)) 40px max(16px,env(safe-area-inset-left))}
h1{font-size:26px;line-height:1.35;margin:0 0 4px;overflow-wrap:anywhere}
.meta{color:var(--mute);font-size:14px;margin:0 0 14px}
.lbl::before{content:attr(data-label)}
button,label,.n,.bar{-webkit-user-select:none;user-select:none}
button{font:inherit;font-size:14px;color:inherit;background:none;border:0;padding:0;margin:0;cursor:pointer;display:inline-flex;align-items:center;justify-content:center;gap:6px;-webkit-tap-highlight-color:transparent}
button *{pointer-events:none}
:focus-visible{outline:2px solid var(--tsuyu);outline-offset:2px}
svg{width:14px;height:14px;flex:none}
.iz{display:none}
.is-on>.ip{display:none}
.is-on>.iz{display:block}
.bar{position:sticky;top:0;z-index:2;display:flex;flex-wrap:wrap;align-items:center;gap:8px 12px;margin:0 -8px 14px;padding:8px;
  background:color-mix(in srgb,var(--paper) 88%,transparent);-webkit-backdrop-filter:blur(8px);backdrop-filter:blur(8px);border-radius:0 0 12px 12px}
.grow{flex:1}
.all{height:34px;padding:0 14px 0 12px;border-radius:8px;border:1.5px solid var(--rule);background:var(--sheet);font-weight:600;color:var(--ink)}
.all svg{color:var(--tsuyu)}
.all.is-on{color:var(--tsuyu);background:var(--soft);border-color:var(--tsuyu)}
.speed{position:relative}
.speed-btn{width:56px;height:32px;border-radius:999px;border:1px solid var(--rule);background:var(--sheet);color:var(--tsuyu);font-size:13px;font-weight:600;font-variant-numeric:tabular-nums}
.speed.open .speed-btn{background:var(--soft);box-shadow:inset 0 0 0 1.5px var(--tsuyu);border-color:transparent}
.speed-panel{display:none;position:absolute;top:calc(100% + 8px);left:50%;translate:-50% 0;z-index:3;width:220px;padding:12px;text-align:center;
  background:var(--sheet);border:1px solid var(--rule);border-radius:12px;box-shadow:0 6px 24px rgba(0,0,0,.18)}
.speed.open .speed-panel{display:block}
.speed-name{display:none}
.speed-value{display:block;margin-bottom:8px;font-weight:600;font-variant-numeric:tabular-nums}
.speed-row{display:flex;align-items:center;gap:8px}
.speed-row input{flex:1;min-width:0}
.step{width:26px;height:26px;border-radius:50%;border:1px solid var(--rule);color:var(--tsuyu);font-size:16px}
.vol{display:inline-flex;align-items:center;gap:8px;font-size:14px;color:var(--mute)}
.vol input{width:90px}
.tools{display:flex;align-items:center;gap:8px;margin-left:auto}
.brk{display:none}
.look{position:relative}
.look-btn,.lang-btn{width:32px;height:32px;border-radius:8px;border:1px solid var(--rule);background:var(--sheet);color:var(--mute)}
.look-btn svg{width:16px;height:16px}
.lang-btn{font-size:13px;font-weight:600}
.look.open .look-btn{color:var(--tsuyu);background:var(--soft);box-shadow:inset 0 0 0 1.5px var(--tsuyu);border-color:transparent}
.look-panel{display:none;position:absolute;top:calc(100% + 8px);right:0;z-index:3;min-width:150px;padding:6px;
  background:var(--sheet);border:1px solid var(--rule);border-radius:12px;box-shadow:0 6px 24px rgba(0,0,0,.18)}
.look.open .look-panel{display:grid;gap:2px}
.look-opt{justify-content:flex-start;gap:10px;height:34px;padding:0 10px;border-radius:8px;color:var(--ink)}
.look-opt[aria-checked="true"]{background:var(--soft);color:var(--tsuyu);font-weight:600}
.sw{width:16px;height:16px;border-radius:5px;border:1px solid var(--rule);position:relative;overflow:hidden;flex:none}
.sw::after{content:"";position:absolute;right:2px;bottom:2px;width:6px;height:6px;border-radius:50%}
.sw.paper{background:#f7f7f5}.sw.paper::after{background:#2b72e7}.sw.haze{background:#e4eaf1}.sw.haze::after{background:#2567d4}
.sw.night{background:#202225}.sw.night::after{background:#3d8bfd}.sw.midnight{background:#000}.sw.midnight::after{background:#3d8bfd}
input[type=range]{-webkit-appearance:none;appearance:none;background:transparent;cursor:pointer;height:14px;margin:0;padding:0;touch-action:none;
  --rest:rgba(128,128,128,.45);--fill:100%;--track:linear-gradient(to right,var(--tsuyu) var(--fill),var(--rest) var(--fill))}
input[type=range]::-webkit-slider-runnable-track{height:3px;border-radius:3px;background:var(--track)}
input[type=range]::-webkit-slider-thumb{-webkit-appearance:none;appearance:none;width:12px;height:12px;border:0;border-radius:50%;background:var(--tsuyu);margin-top:-4.5px}
input[type=range]::-moz-range-track{height:3px;border-radius:3px;background:var(--track)}
input[type=range]::-moz-range-thumb{width:12px;height:12px;border:0;border-radius:50%;background:var(--tsuyu)}
.card{background:var(--sheet);border:1px solid var(--rule);border-radius:12px;padding:12px 16px 14px;margin-bottom:12px;scroll-margin:72px}
.card.playing{border-color:color-mix(in srgb,var(--tsuyu) 75%,var(--rule))}
.head{display:flex;align-items:center;gap:10px;min-height:26px;margin:0 0 4px}
.n{color:var(--mute);font-size:13px;line-height:1.3;font-variant-numeric:tabular-nums}
.voiced .head{display:grid;grid-template-columns:var(--gut) auto;justify-content:start;gap:0}
.cp{font-size:12px;height:24px;padding:0 10px 0 8px;border-radius:999px;background:var(--tint);color:var(--tsuyu);gap:4px}
.cp svg{width:12px;height:12px}
.cp.is-on{background:var(--tsuyu);color:var(--sheet)}
.ja{font-size:18px;line-height:1.6;font-weight:600;margin:0 0 4px;overflow-wrap:anywhere}
.src{color:var(--mute);font-size:13px;margin:0 0 8px;overflow-wrap:anywhere}
.voice{color:var(--mute);font-size:13px;margin:6px 0 0;overflow-wrap:anywhere}
.voice>.lbl::after{content:":";margin-right:.35em}
.note{background:var(--tint);border-radius:8px;padding:8px 10px;margin:0 0 10px;font-size:15px;overflow-wrap:anywhere}
.note b{display:block;font-size:12px;color:var(--mute);font-weight:500}
.cx{color:var(--mute);font-size:16px;line-height:1.6;margin:0 0 4px;overflow-wrap:anywhere}
.ja+.cx{margin-top:2px}
.voiced .card>:not(.head,.ln){margin-left:var(--gut)}
.ln{display:grid;grid-template-columns:var(--gut) minmax(0,1fr);margin-left:-6px;padding-left:6px;border-radius:0 5px 5px 0}
.ln .t{min-width:0}
.lp{position:relative;width:var(--gut);height:1.6em;height:1lh;font-size:inherit;line-height:inherit;justify-content:flex-start;color:var(--mute)}
.quoted{color:var(--mute)}
mark{background:none;color:var(--ink)}
.ln.on{color:var(--ink);background:var(--soft);box-shadow:inset 3px 0 var(--tsuyu)}
.ln.on .lp{color:var(--tsuyu)}
audio{display:none}
.card>:last-child{margin-bottom:0}
@media (hover:hover){.lp:hover,.step:hover,.speed-btn:hover,.look-btn:hover,.lang-btn:hover{color:var(--tsuyu)}.look-opt:hover{background:var(--soft)}.all:hover{border-color:var(--tsuyu)}.cp:hover{filter:brightness(1.05)}}
@media (pointer:coarse){.lp::after{content:"";position:absolute;inset:-8px -6px -8px -10px}.all{height:40px}.speed-btn{height:40px}.look-btn,.lang-btn{width:40px;height:40px}.look-opt{height:42px}
  input[type=range]{height:28px}input[type=range]::-webkit-slider-thumb{width:18px;height:18px;margin-top:-7.5px}input[type=range]::-moz-range-thumb{width:18px;height:18px}}
@media (max-width:720px){.speed-btn{display:none}.speed-panel,.speed.open .speed-panel{display:flex;align-items:center;gap:6px;position:static;translate:none;width:auto;padding:0;border:0;background:none;box-shadow:none;font-size:14px;color:var(--mute)}
  .speed-name{display:inline}.speed-value{display:inline;margin:0;font-weight:normal;min-width:3.2em}.speed-row{width:110px}.speed-row .step{display:none}.vol input{width:110px}.grow{display:none}
  .tools{order:1}.brk{order:2;display:block;flex-basis:100%;height:0}.speed,.vol{order:3}}
@media (max-width:520px){.wrap{padding-top:20px}.bar{gap:6px 10px}.all{padding:0 11px 0 10px}.tools{gap:6px}}
</style></head><body><main class="{{wrap}}">
<h1>{{title}}</h1>
<p class="meta">{{meta}}</p>
{{bar}}
{{cards}}
</main>
{{words}}<script>
(()=>{const $=(s,r=document)=>[...r.querySelectorAll(s)];const LINES=$('p.ln'),CARDS=$('.card'),ALL=document.getElementById('all'),CTX=document.getElementById('ctx'),RATE=document.getElementById('rate'),VOL=document.getElementById('vol'),SPEED=document.querySelector('.speed');
const H=document.documentElement,LOOK=document.querySelector('.look'),LANGB=document.querySelector('.lang-btn'),DARK=matchMedia('(prefers-color-scheme: dark)');
const W=(()=>{const e=document.getElementById('words');try{return e?JSON.parse(e.textContent):null}catch(x){return null}})();
function say(k,d){return W&&W[H.lang]&&W[H.lang][k]||d}
const P={rate:1,volume:1};const audioOf=p=>p.querySelector('audio'),HEARD=LINES.map(audioOf);let run=[],at=-1,from=null,cur=null,clicked=null;
function linesOf(c){return $('p.ln',c).map(audioOf)}
function paint(){const on=!!cur&&!cur.paused;LINES.forEach(p=>{const a=audioOf(p),me=a===cur;p.classList.toggle('on',me);const b=p.querySelector('.lp');b.classList.toggle('is-on',me&&on);b.setAttribute('aria-label',me&&on?say('pause_label','{{pause}}'):say('line_label','{{play}}'))});
CARDS.forEach(c=>{c.classList.toggle('playing',on&&c.contains(cur));const b=c.querySelector('.cp');if(b)b.classList.toggle('is-on',from===c&&on)});if(ALL)ALL.classList.toggle('is-on',from==='all'&&on)}
function play(a){if(cur&&cur!==a)cur.pause();cur=a;a.playbackRate=P.rate;a.volume=P.volume;a.currentTime=0;a.play().catch(()=>{});const c=a.closest('.card'),r=c.getBoundingClientRect();if(r.top<70||r.bottom>innerHeight)c.scrollIntoView({block:'nearest'});paint()}
function start(list,who){if(cur)cur.pause();run=list;at=0;from=who;cur=null;if(list.length)play(list[0]);else paint()}
function toggle(){if(!cur)return;if(cur.paused)cur.play().catch(()=>{});else cur.pause()}
//: ← and → go a line back or on: within what is playing, then on to the page's lines before or after it, as the
//: app's player steps through a file's lines
function step(d){if(!cur)return;const i=at+d;if(run.length>1&&i>=0&&i<run.length){at=i;play(run[at]);return}
const pool=from==='all'&&!ctxOn()?HEARD.filter(a=>a.closest('.ja')):HEARD,j=pool.indexOf(cur)+d;if(j<0||j>=pool.length)return;start([pool[j]],null)}
//: The first card on the screen with a line to hear, below the bar: its sentence, or its first line with audio
function onScreen(){const bar=document.querySelector('.bar'),top=bar?bar.getBoundingClientRect().bottom:0;
for(const c of CARDS){const l=$('p.ln',c),m=l.find(p=>p.classList.contains('ja'))||l[0];if(!m)continue;const r=m.getBoundingClientRect();if(r.bottom>top&&r.top<innerHeight)return audioOf(m)}return null}
$('audio').forEach(a=>{a.addEventListener('play',()=>{$('audio').forEach(q=>{if(q!==a)q.pause()});paint()});a.addEventListener('pause',paint);
a.addEventListener('ended',()=>{if(a!==cur)return;if(at+1<run.length){at++;play(run[at])}else{run=[a];at=0;from=null;paint()}})});
LINES.forEach(p=>{const a=audioOf(p);p.querySelector('.lp').onclick=()=>{if(a===cur&&from===null)toggle();else start([a],null)}});
CARDS.forEach(c=>{const b=c.querySelector('.cp');if(b)b.onclick=()=>{if(from===c)toggle();else start(linesOf(c),c)}});
function startAll(first){const cs=CARDS.slice(Math.max(0,CARDS.indexOf(first)));start(ctxOn()?cs.flatMap(linesOf):cs.flatMap(c=>linesOf(c).filter(a=>a.closest('.ja'))),'all')}
if(ALL)ALL.onclick=()=>{if(from==='all')toggle();else startAll(CARDS[0])};
function ctxOn(){return !!CTX&&CTX.getAttribute('aria-pressed')==='true'}
if(CTX)CTX.onclick=()=>{const on=!ctxOn();CTX.setAttribute('aria-pressed',String(on));CTX.classList.toggle('is-on',on);if(from!=='all')return;const c=cur&&cur.closest('.card'),was=!!cur&&!cur.paused;
if(was)startAll(c);else{if(cur)cur.pause();run=[];at=-1;from=null;cur=null;paint()}};
function fill(input,share){input.style.setProperty('--fill',share*100+'%')}
function rate(r){P.rate=Math.round(Math.min(3,Math.max(.25,r))*100)/100;if(!SPEED)return;SPEED.querySelector('.speed-btn .lbl').dataset.label=+P.rate.toFixed(2)+'×';
SPEED.querySelector('.speed-value').dataset.label=P.rate.toFixed(2)+'×';if(!RATE.matches(':active'))RATE.value=String(P.rate);fill(RATE,(P.rate-.25)/2.75);if(cur)cur.playbackRate=P.rate}
function closeSpeed(){if(!SPEED)return;SPEED.classList.remove('open');SPEED.querySelector('.speed-btn').setAttribute('aria-expanded','false')}
if(SPEED){const btn=SPEED.querySelector('.speed-btn');btn.onclick=()=>{const open=!SPEED.classList.contains('open');closeLook();SPEED.classList.toggle('open',open);btn.setAttribute('aria-expanded',String(open));if(open)RATE.focus()};
RATE.oninput=()=>rate(Number(RATE.value));$('.step',SPEED).forEach(b=>b.onclick=()=>rate(P.rate+Number(b.dataset.step)*.05));rate(1)}
//: The theme: the app's when the page was written (the device's light or dark, or always one) until one is
//: picked here, for as long as the page is open
function shown(){return H.dataset.theme||(DARK.matches?H.dataset.dark:H.dataset.light)}
function markLook(){if(LOOK)$('.look-opt',LOOK).forEach(b=>b.setAttribute('aria-checked',String(b.dataset.theme===shown())))}
function closeLook(){if(!LOOK)return;LOOK.classList.remove('open');LOOK.querySelector('.look-btn').setAttribute('aria-expanded','false')}
if(LOOK){const btn=LOOK.querySelector('.look-btn');btn.onclick=()=>{const open=!LOOK.classList.contains('open');closeSpeed();LOOK.classList.toggle('open',open);
btn.setAttribute('aria-expanded',String(open));markLook()};$('.look-opt',LOOK).forEach(b=>b.onclick=()=>{H.dataset.theme=b.dataset.theme;markLook();closeLook()});
if(DARK.addEventListener)DARK.addEventListener('change',markLook);markLook()}
//: The language: the page's own words in the other one, the title and the count line too; the cards'
//: sentences, sources and notes as they were written
if(LANGB&&W)LANGB.onclick=()=>{H.lang=H.lang==='ja'?'en':'ja';$('[data-k]').forEach(e=>e.dataset.label=say(e.dataset.k,e.dataset.label));
$('[data-ka]').forEach(e=>e.setAttribute('aria-label',say(e.dataset.ka,e.getAttribute('aria-label'))));$('[data-kt]').forEach(e=>e.title=say(e.dataset.kt,e.title));
document.title=say('title',document.title);const h=document.querySelector('h1'),m=document.querySelector('.meta');if(h)h.textContent=say('title',h.textContent);if(m)m.textContent=say('meta',m.textContent);
const other=H.lang==='ja'?'English':'日本語';LANGB.setAttribute('aria-label',other);LANGB.title=other;LANGB.querySelector('.lbl').dataset.label=H.lang==='ja'?'A':'あ';paint()};
if(VOL){fill(VOL,1);VOL.oninput=()=>{P.volume=Number(VOL.value);fill(VOL,P.volume);if(cur)cur.volume=P.volume}}
document.addEventListener('pointerdown',e=>{clicked=e.target.closest?e.target.closest('button'):null;if(SPEED&&!SPEED.contains(e.target))closeSpeed();if(LOOK&&!LOOK.contains(e.target))closeLook()},true);
document.addEventListener('keydown',e=>{if(e.isComposing||e.keyCode===229)return;
if(e.key==='Escape'&&SPEED&&SPEED.classList.contains('open')){e.preventDefault();closeSpeed();SPEED.querySelector('.speed-btn').focus();return}
if(e.key==='Escape'&&LOOK&&LOOK.classList.contains('open')){e.preventDefault();closeLook();LOOK.querySelector('.look-btn').focus();return}
if(e.key==='Tab'){clicked=null;return}
const space=e.key===' ';if(!space&&e.key!=='ArrowLeft'&&e.key!=='ArrowRight')return;
if(e.altKey||e.ctrlKey||e.metaKey||e.shiftKey)return;const t=e.target;
if(t.closest&&t.closest('input,textarea,select,[contenteditable="true"],[role="textbox"]'))return;
const button=t.closest&&t.closest('button');if(button&&button!==clicked)return;
//: Nothing played yet: Space and → start the first card on the screen, as the app's Space starts the first
//: sentence there (§289); with none there, Space scrolls as on any page
const first=cur||e.key==='ArrowLeft'?null:onScreen();if(!cur&&!first)return;
e.preventDefault();if(button)button.blur();clicked=null;if(e.repeat)return;
if(first)start([first],null);else if(space)toggle();else step(e.key==='ArrowRight'?1:-1)});
paint()})();
</script></body></html>
'''
# Today's look of the page in its format, written in it (aobana-look): a page of this format with
# another look, or none, is written again in today's (_upgrade_pages), its cards read back as they are
PAGE_LOOK = hashlib.sha1((PAGE + repr(PAGE_THEMES)).encode('utf-8')).hexdigest()[:12]
PAGE_MARK = f'<meta name="aobana-page" content="{PAGE_FORMAT}">'
LOOK_MARK = f'<meta name="aobana-look" content="{PAGE_LOOK}">'


def _stale_look(head):
    return PAGE_MARK in head and LOOK_MARK not in head


class _OldPage(html.parser.HTMLParser):

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.lang, self.title, self.cards, self.labels = 'ja', '', [], {}
        self.card = self.kind = None
        self.text, self.pieces, self.outer = '', [], None

    def _begin(self, kind):
        self.kind, self.text, self.pieces = kind, '', []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        cls = (a.get('class') or '').split()
        if tag == 'br':
            self.text += '\n'
        elif tag == 'html':
            self.lang = 'en' if a.get('lang') == 'en' else 'ja'
        elif tag == 'title':
            self._begin('title')
        elif tag == 'button' and a.get('id') == 'all':
            self._begin('play_all')
        elif tag == 'article' and 'card' in cls:
            self.card = {'before': [], 'after': [], 'cut_before': {}, 'cut_after': {}, 'clip': None,
                         'sentence': None, 'parts': None, 'source': None, 'note': None, 'voice': None}
        elif self.card is None:
            return
        elif tag == 'p' and cls[:1] in (['cx'], ['ja'], ['src'], ['voice']):
            self._begin(cls[0])
        elif tag == 'div' and 'note' in cls:
            self._begin('note')
        elif tag == 'b' and self.kind == 'note':
            self.outer, self.text = self.text, ''
            self.kind = 'note_label'
        elif tag == 'mark' and self.kind == 'ja':
            self.pieces.append(self.text)
            self.text = ''
        elif tag == 'span' and self.kind == 'voice':
            self.labels.setdefault('voice_label', self.text.strip().rstrip(':').strip())
            self.text = ''
        elif tag == 'button' and 'lp' in cls:
            self.labels.setdefault('line_label', a.get('aria-label') or '')
            self.outer, self.kind = (self.kind, self.text), 'skip'
        elif tag == 'audio':
            src = a.get('src') or ''
            head = 'data:audio/mpeg;base64,'
            cut = src[len(head):] if src.startswith(head) else None
            if not cut:
                return
            if 'cx' in cls or self.kind == 'cx':
                side = 'after' if self.card['sentence'] is not None else 'before'
                self.card['cut_' + side][len(self.card[side])] = cut
            else:
                self.card['clip'] = cut

    def handle_endtag(self, tag):
        kind, text = self.kind, self.text
        if tag == 'article' and self.card is not None:
            self.cards.append(self.card)
            self.card = None
        elif tag == 'title' and kind == 'title':
            self.title, self.kind = text, None
        elif tag == 'button' and kind == 'play_all':
            self.labels.setdefault('play_all', text.replace('▶', '').strip())
            self.kind = None
        elif tag == 'button' and kind == 'skip':
            self.kind, self.text = self.outer
        elif tag == 'b' and kind == 'note_label':
            self.labels.setdefault('note_label', text)
            self.kind, self.text = 'note', self.outer
        elif tag == 'mark' and kind == 'ja':
            self.pieces.append(text)
            self.text = ''
        elif tag == 'p' and kind == 'cx':
            self.card['after' if self.card['sentence'] is not None else 'before'].append(text)
            self.kind = None
        elif tag == 'p' and kind == 'ja':
            pieces = self.pieces + [text]
            self.card['parts'] = pieces if len(pieces) == 3 else None
            self.card['sentence'] = ''.join(pieces)
            self.kind = None
        elif tag == 'p' and kind == 'src':
            self.card['source'], self.kind = text, None
        elif tag == 'div' and kind == 'note':
            self.card['note'], self.kind = text, None
        elif tag == 'p' and kind == 'voice':
            self.card['voice'], self.kind = text, None

    def handle_data(self, data):
        if self.kind is not None and self.kind != 'skip':
            self.text += data


def _read_old_page(text):
    head = text[:1000]
    if _stale_look(head):
        meta = re.search(r'<p class="meta">(.*?)</p>', text, re.S)
    elif any(mark in text for mark in OLD_PAGE_MARKS) and '<meta name="aobana-page"' not in text:
        # The count line is the span of <p class="meta">: read it by its place, the one span before the cards
        meta = re.search(r'<p class="meta"><span>(.*?)</span>', text, re.S)
    else:
        return None
    reader = _OldPage()
    reader.feed(text)
    reader.close()
    page = {'lang': reader.lang, 'title': reader.title, 'meta': html.unescape(meta.group(1)) if meta else ''}
    cards, audio, around = [], [], []
    for c in reader.cards:
        sentence = c['sentence'] if c['sentence'] is not None else ''
        card = {'sentence': sentence, 'source': c['source'], 'note': c['note'], 'voice': c['voice']}
        if c['parts'] and len(c['parts']) == 3:
            card['parts'] = c['parts']
        more = {}
        if c['before'] or c['after']:
            b = len(c['before'])
            card['context'] = {'lines': c['before'] + [sentence] + c['after'], 'at': [b, b]}
            more = {**c['cut_before'], **{b + 1 + i: cut for i, cut in c['cut_after'].items()}}
        cards.append(card)
        audio.append(c['clip'])
        around.append(more)
    return page, cards, audio, around, reader.labels


def _quote_in(text, quote):
    if not quote:
        return None
    k = text.find(quote)
    if k >= 0:
        return text[:k], quote, text[k + len(quote):]
    kept = [i for i, ch in enumerate(text) if not ch.isspace()]
    bare, want = ''.join(text[i] for i in kept), ''.join(quote.split())
    at = bare.find(want) if want else -1
    if at < 0:
        return None
    start, end = kept[at], kept[at + len(want) - 1] + 1
    return text[:start], text[start:end], text[end:]


class _NoteFinder:

    def __init__(self):
        from aobana.server.routes_reader import _READER_NOTES_LOCK, _read_reader_notes
        with _READER_NOTES_LOCK:
            works = _read_reader_notes()['works']
        self.notes = [(*key.split(':', 1), n) for key, items in works.items() if isinstance(items, list) and ':' in key
                      for n in items if isinstance(n, dict) and isinstance(n.get('file'), str)]

    def lines(self, quote, memo, memo_line=False, work=None, place=None):
        quote, memo = (quote or '').strip(), (memo or '').strip()
        same = (lambda n: str(n.get('text') or '').strip().split('\n')[0].strip() == memo) if memo_line \
            else (lambda n: str(n.get('text') or '').strip() == memo)
        hits = [(media, n) for media, folder, n in self.notes if (work is None or folder in work) and same(n)
                and (place is None or place(media, folder, n))
                and (n.get('quote') == quote if quote else n.get('selected') is not True) and (n.get('selected') is True) == bool(quote)]
        if len(hits) != 1:
            return None
        media, note = hits[0]
        found = _context({'media': media, 'note': note})
        if not found:
            return None
        first, last = found['at']
        whole = ('' if media in ('epub', 'audio') else '\n').join(html.unescape(line) for line in found['lines'][first:last + 1])
        if not quote:
            return whole, None
        at = _quote_in(whole, note['quote'])
        return (whole, at) if at else None

    def quote_works(self, quote):
        quote = (quote or '').strip()
        return {(media, folder) for media, folder, n in self.notes if n.get('selected') is True and n.get('quote') == quote}


# A note's place as the 保存 tab and every notes export write it, the same in 3.2, 3.3 and 3.4 (saved.js
# savedNotePlace, savedPlace and savedShortPart; core.js fmt; i18n.js page_n): its part, then a manga
# volume's page, or else how far in it is, rounded as Math.round rounds
PAGE_N = {'ja': '{n} ページ', 'en': 'p. {n}'}


def _note_place(media, folder, note, lang):
    title = str(note.get('part_title') or note.get('file') or '')
    cut = title.find(folder + '｜') if folder else -1
    part = title[cut + len(folder) + 1:] if cut >= 0 and cut + len(folder) + 1 < len(title) else title
    out = [part] if part else []
    page, ratio = note.get('page'), note.get('scroll_ratio')
    if media == 'manga' and page:
        if isinstance(page, bool) or not isinstance(page, (int, float)) or page != int(page):
            return None
        out.append(PAGE_N[lang].format(n=f'{int(page):,}'))
    elif isinstance(ratio, (int, float)) and not isinstance(ratio, bool):
        share = ratio * 100
        whole = math.floor(share)
        out.append(f'{whole + (share - whole >= 0.5)}%')
    return ' · '.join(out)


def _at_label(lang, place):
    return lambda media, folder, note: _note_place(media, folder, note, lang) == place


def _at_source(source):
    def at(media, folder, note):
        for lang, work in (('ja', f'『{folder}』'), ('en', folder)):
            place = _note_place(media, folder, note, lang)
            if place is not None and ' · '.join(x for x in (work, place) if x) == source:
                return True
        return False
    return at


def _work_names(heading):
    name = heading.strip()
    name = name[3:].strip() if name.startswith('## ') else name
    return frozenset({name, name[1:-1]} if len(name) > 2 and name[0] == '『' and name[-1] == '』' else {name})


def _source_works(source):
    parts = str(source or '').split(' · ')
    return frozenset(name for k in range(1, len(parts) + 1) for name in _work_names(' · '.join(parts[:k])))


def _whole_note_lines(cards, finder):
    keys = [(str(c.get('source') or ''), str(c.get('sentence') or '').strip(), str(c.get('note') or '').strip())
            if isinstance(c, dict) else None for c in cards]
    count = collections.Counter(keys)
    for card, key in zip(cards, keys):
        if key is None or card.get('parts') or card.get('context') or count[key] > 1:
            continue
        if key[0]:
            got = finder.lines(card.get('sentence') or '', card.get('note') or '', work=_source_works(key[0]),
                               place=_at_source(key[0]))
        elif key[1] and len(finder.quote_works(key[1])) == 1:
            got = finder.lines(key[1], card.get('note') or '')
        else:
            continue
        if got is None:
            continue
        whole, at = got
        card['sentence'] = whole
        if at and (at[0] or at[2]):
            card['parts'] = list(at)


# A notes file's quote line as the text and Markdown files write it (rmFormatNotes), and a note's
# label (rm_notes_copy_memo_label, rm_notes_copy_quote_label, a step smaller in Markdown)
NOTE_QUOTE_TXT = re.compile(r'^(?:「(.+)」|"(.+)")$')
NOTE_QUOTE_MD = re.compile(r'^> (.+)$')
NOTE_LABEL = re.compile(r'^(?:### )?(?:メモ|引用) \d+（.*）$|^(?:### )?(?:Note|Quote) \d+ \(.*\)$')
NOTE_PLACE = re.compile(r'^(?:### )?(?:(?:メモ|引用) \d+（(.*)）|(?:Note|Quote) \d+ \((.*)\))$')
MD_ESCAPE = re.compile(r'([\\`*_\[\]<>])')


def _md(text):
    return MD_ESCAPE.sub(r'\\\1', text)


def _md_bold(pre, q, post):
    def mark(c):
        return bool(c) and unicodedata.category(c)[0] in 'PS'

    def loose(c):
        return not c or c.isspace() or mark(c)
    a, b = 0, len(q)
    while a < b and (q[a].isspace() or (mark(q[a]) and not loose(q[a - 1] if a else pre[-1:]))):
        a += 1
    while b > a and (q[b - 1].isspace() or (mark(q[b - 1]) and not loose(q[b] if b < len(q) else post[:1]))):
        b -= 1
    if a >= b:
        return _md(pre + q + post)
    return f'{_md(pre + q[:a])}**{_md(q[a:b])}**{_md(q[b:] + post)}'


def upgrade_note_text(text, md, finder):
    if md:
        text = _md_notes_today(text)
    lines = text.split('\n')
    notes = _file_notes(lines, md)
    count = collections.Counter(notes.values())
    out, i = [], 0
    while i < len(lines):
        line = lines[i]
        m = (NOTE_QUOTE_MD if md else NOTE_QUOTE_TXT).match(line)
        if m and i > 0 and NOTE_LABEL.match(lines[i - 1]):
            work, quote, memo, at = notes[i - 1]
            open_, close = ('「', '」') if md or m.group(1) is not None else ('"', '"')
            # By its memo as the file shows it, never again as a quote saved alone: the line after a quote line
            # was then often no memo of its (a line around a note written with 前後の文, a line of dialogue in
            # 「」 under the label), or a memo changed since, and another note took its place
            got = finder.lines(quote, memo, memo_line=True, work=work, place=_at_label(*at)) if count[notes[i - 1]] == 1 else None
            if got and got[1]:
                pre, q, post = got[1]
                out.append(f'{_md_bold(pre, q, post)}  '.replace('\n', ' ') if md else f'{pre}{open_}{q}{close}{post}')
                i += 1
                continue
        if NOTE_LABEL.match(line) and i + 1 < len(lines) and lines[i + 1] and not (NOTE_QUOTE_MD if md else NOTE_QUOTE_TXT).match(lines[i + 1]):
            got = finder.lines('', lines[i + 1], memo_line=True, work=notes[i][0], place=_at_label(*notes[i][3])) \
                if count[notes[i]] == 1 else None
            if got and got[0] and lines[i + 1].strip() != got[0].strip():
                out += [line, f'{_md(got[0])}  '.replace('\n', ' ') if md else got[0]] + ([''] if md else [])
                i += 1
                continue
        out.append(line)
        i += 1
    return '\n'.join(out)


# A note's label in a notes .md of 3.2 and 3.3, a step larger than today's: its works were # and its notes ##
OLD_MD_LABEL = re.compile(r'^## ((?:メモ|引用) \d+（.*）|(?:Note|Quote) \d+ \(.*\))$')


def _md_notes_today(text):
    lines = text.split('\n')
    if not any(OLD_MD_LABEL.match(line) for line in lines) \
            or any(line.startswith('### ') and NOTE_LABEL.match(line) for line in lines):
        return text
    out = []
    for i, line in enumerate(lines):
        m = OLD_MD_LABEL.match(line)
        if m:
            line = '### ' + m.group(1)
        elif i and line.startswith('# '):
            line = '#' + line
        out.append(line)
    return '\n'.join(out).replace('\n\n### ', '\n\n---\n\n### ')


def _memo_line(line, md):
    if not line.strip() or NOTE_LABEL.match(line) or (md and (line.strip() == '---' or line.startswith('## '))):
        return ''
    return line


def _file_notes(lines, md):
    quote_re = NOTE_QUOTE_MD if md else NOTE_QUOTE_TXT
    notes, work = {}, frozenset()
    for i, line in enumerate(lines):
        if not NOTE_LABEL.match(line):
            continue
        if i and lines[i - 1].strip() and not NOTE_LABEL.match(lines[i - 1]):
            work = _work_names(lines[i - 1])
        ja, en = NOTE_PLACE.match(line).groups()
        at = ('ja', ja) if ja is not None else ('en', en)
        below = lines[i + 1] if i + 1 < len(lines) else ''
        m = quote_re.match(below)
        if m:
            after = lines[i + 3] if md and i + 3 < len(lines) and not lines[i + 2] else lines[i + 2] if not md and i + 2 < len(lines) else ''
            notes[i] = (work, next(g for g in m.groups() if g is not None), _memo_line(after, md), at)
        else:
            notes[i] = (work, '', below, at)
    return notes


def _old_page_words(page, n, labels):
    told = {lang: labels.get(lang) for lang in ('ja', 'en')}
    if not all(isinstance(said, dict) for said in told.values()):
        return None
    title = page.get('title') or ''
    kind = next((k for k in ('favorites', 'notes')
                 if any(title == told[lang].get(f'name_{k}') for lang in told)), None)
    date = re.search(r'\d{4}-\d{2}-\d{2}', page.get('meta') or '')
    if kind is None or date is None:
        return None
    count = re.match(r'\s*(\d[\d,]*)\s', page.get('meta') or '')
    n = int(count.group(1).replace(',', '')) if count else n
    words = {}
    for lang, said in told.items():
        name, meta = said.get(f'name_{kind}'), said.get(f'meta_{kind}')
        if not isinstance(name, str) or not isinstance(meta, str):
            return None
        words[lang] = {key: said.get(key) for key in PAGE_LABELS}
        words[lang].update(title=name, meta=_say(meta, n, date.group(0)))
    # Its own words where it has them, in its own language: the buttons it was written with
    for key in PAGE_LABELS:
        if page.get(key) and page.get('lang') in words:
            words[page['lang']][key] = page[key]
    return _page_words(words)


def upgrade_page(text, labels, finder=None):
    read = _read_old_page(text)
    if read is None:
        return None
    page, cards, audio, around, found = read
    if finder is not None:
        _whole_note_lines(cards, finder)
    told = labels.get(page['lang']) if isinstance(labels, dict) and isinstance(labels.get(page['lang']), dict) else {}
    for key in PAGE_LABELS:
        page[key] = found.get(key) or (told.get(key) if isinstance(told.get(key), str) else '')
    if isinstance(labels, dict):
        page['theme'] = labels.get('theme')
        page['words'] = _old_page_words(page, len(cards), labels)
    new = page_html(page, cards, audio, around)
    # Every player of the old page a player of the new one, every card a card: tags, which a card's words
    # never are (escaped), where 'data:audio/mpeg;base64,' may be words of a book about HTML
    if new.count('<audio ') != text.count('<audio ') \
            or new.count('<article class="card">') != text.count('<article class="card">'):
        return None
    return new


_UPGRADE = {'started': False}
_UPGRADE_LOCK = threading.Lock()


def _old_page_file(path):
    st = os.stat(path)
    with open(path, 'rb') as fh:
        head = fh.read(400)
        if b'<meta name="generator" content="Aobana">' not in head:
            return False
        if b'<meta name="aobana-page"' in head:
            return _stale_look(head.decode('utf-8', 'replace'))
        fh.seek(max(0, st.st_size - 4096))
        tail = fh.read()
    return any(mark.encode('utf-8') in tail for mark in OLD_PAGE_MARKS)


def _backup(path):
    rel = os.path.relpath(path, paths.exports_dir())
    folder = os.path.join(paths.STORE_DIR, 'export-backup', os.path.dirname(rel))
    os.makedirs(folder, exist_ok=True)
    stem, ext = os.path.splitext(os.path.basename(rel))
    for n in range(1, 1000):
        target = os.path.join(folder, f"{stem}{'' if n == 1 else f' ({n})'}{ext}")
        if os.path.isfile(target) and not os.path.islink(target):
            if filecmp.cmp(path, target, shallow=False):
                return target
            continue
        if os.path.lexists(target):
            continue
        temp = os.path.join(folder, f'.aobana-backup-{uuid.uuid4().hex[:12]}.tmp')
        try:
            shutil.copyfile(path, temp)
            # Its mode and date where the folder keeps them, never its flags: a page locked in Finder (uchg) gave
            # its copy the lock, which could then be neither put in place nor removed, one more at every start;
            # a folder that refuses a mode must not stop every upgrade
            st = os.stat(path)
            try:
                shutil.copymode(path, temp)
            except OSError:
                pass
            try:
                os.utime(temp, ns=(st.st_atime_ns, st.st_mtime_ns))
            except OSError:
                pass
            os.replace(temp, target)
        except BaseException:
            try:
                os.remove(temp)
            except OSError:
                pass
            raise
        return target
    raise OSError('No free name')


# The files the update left, each said once (_said_left): beside the backups in Aobana's data folder
LEFT_FILE = 'export-upgrade-left.json'


def _exports_rel(path):
    return os.path.relpath(path, paths.exports_dir()).replace(os.sep, '/')


def _size_date(path):
    try:
        st = os.stat(path)
    except OSError:
        return None
    return [st.st_size, st.st_mtime_ns]


def _left_for():
    return f'{server.VERSION} {PAGE_LOOK}'


def _said_left():
    try:
        with open(os.path.join(paths.STORE_DIR, LEFT_FILE), encoding='utf-8') as fh:
            got = json.load(fh)
    except (OSError, ValueError):
        return {}
    files = got.get('files') if isinstance(got, dict) and got.get('for') == _left_for() else None
    return files if isinstance(files, dict) else {}


def _remember_left(files):
    target = os.path.join(paths.STORE_DIR, LEFT_FILE)
    try:
        if not files:
            if os.path.exists(target):
                os.remove(target)
            return
        temp = target + f'.{uuid.uuid4().hex[:12]}.tmp'
        with open(temp, 'w', encoding='utf-8', newline='\n') as fh:
            json.dump({'for': _left_for(), 'files': files}, fh, ensure_ascii=False, indent=1)
        os.replace(temp, target)
    except OSError:
        pass


def _log_left(rel, why):
    stamp = datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    line = f'{stamp} [left] reason={why} file={rel}'.replace('\r', ' ').replace('\n', ' ')
    try:
        os.makedirs(paths.logs_dir(), exist_ok=True)
        with open(os.path.join(paths.logs_dir(), 'export_upgrade.txt'), 'a', encoding='utf-8', newline='\n') as fh:
            fh.write(line + '\n')
    except OSError:
        pass
    try:
        app.logger.info('%s', line)
    except Exception:
        pass


def _read_only(st):
    locked = getattr(stat, 'UF_IMMUTABLE', 0) | getattr(stat, 'SF_IMMUTABLE', 0)
    return not st.st_mode & stat.S_IWUSR or bool(getattr(st, 'st_flags', 0) & locked)


def _upgrade_pages(labels):
    found, root = [], paths.exports_dir()
    # An Exports folder inside a media folder, or holding one, is not written, as it gets no export: its
    # files would be indexed as media (Custom reads .txt and .md)
    if overlapping_media_folder(root):
        _UPGRADE.update(total=0, done=0, upgraded=0, left=0, readonly=0)
        return
    notes_dir = os.path.join(root, KINDS['notes'])
    try:
        finder = _NoteFinder()
    except (OSError, ValueError, TypeError, KeyError):
        finder = None
    for folder, _dirs, files in os.walk(root):
        here, notes_at = os.path.normcase(os.path.abspath(folder)), os.path.normcase(os.path.abspath(notes_dir))
        of_notes = here == notes_at or here.startswith(notes_at + os.sep)
        for name in sorted(files):
            path = os.path.join(folder, name)
            ext = os.path.splitext(name)[1].lower()
            # A link is left alone, its file maybe outside the Exports folder: rewritten in place it became a
            # copy, the link gone (a folder linked in is not walked either)
            if os.path.islink(path):
                continue
            try:
                if ext == '.html' and _old_page_file(path):
                    found.append((path, None, None))
                # A notes .txt or .md whose notes would show more today: the new text found now, so
                # only a file that changes is counted; with the date and size it was read at
                elif of_notes and finder is not None and ext in ('.txt', '.md') and os.path.getsize(path) <= MAX_TEXT:
                    seen = os.stat(path)
                    with open(path, 'rb') as fh:
                        text = fh.read().decode('utf-8')
                    new = upgrade_note_text(text, ext == '.md', finder)
                    if new != text:
                        found.append((path, new, (seen.st_mtime_ns, seen.st_size)))
            # Any error, a MemoryError too: one file never stops the walk
            except Exception:
                continue
    # A file left and said at an earlier start, unchanged since, is tried again but not said again:
    # it counts in neither total nor the counts of files left
    said = _said_left()
    sizes = [_size_date(path) for path, _new, _seen in found]
    quiet = [at is not None and said.get(_exports_rel(path)) == at for (path, _new, _seen), at in zip(found, sizes)]
    _UPGRADE.update(total=quiet.count(False), done=0, upgraded=0, left=0, readonly=0)
    leftover = {}
    for (path, new, seen), hush in zip(found, quiet):
        # A short name of its own beside the file, made only if no file has it: the page's own name and
        # '.upgrade' were longer than a name may be after a long work's list (255 bytes), and a file already
        # there by that name was emptied, then put in the page's place
        temp = os.path.join(os.path.dirname(path), f'.aobana-upgrade-{uuid.uuid4().hex[:12]}.tmp')
        made, why, at = False, 'not read', None
        try:
            st = os.stat(path)
            sign = (st.st_mtime_ns, st.st_size)
            at = [st.st_size, st.st_mtime_ns]
            # Read-only reads as "don't touch": no backup, nothing written beside it.
            # Windows refuses to replace a read-only file, and a temp given its mode could not be removed
            if _read_only(st):
                why = 'read-only'
            # A notes file saved since the walk read it (an edit made while the pages before it were
            # rewritten): left for the next run, never put back as it was
            elif seen is not None and seen != sign:
                why = 'changed while it was upgraded'
            else:
                clips = mark = None
                if new is None:
                    # The page without its audio, each clip a mark that is copied back as the page is written.
                    # One not as Aobana wrote it is read whole, as before, up to the old limit
                    read = export_stream.read_page(path, MAX_TEXT * 8)
                    if read is not None:
                        text, clips, mark = read
                    elif st.st_size > MAX_TEXT * 8:
                        raise ValueError('too big to read whole')
                    else:
                        with open(path, 'rb') as fh:
                            text = fh.read().decode('utf-8')
                    of_notes = os.path.normcase(os.path.abspath(path)).startswith(os.path.normcase(os.path.abspath(notes_dir)) + os.sep)
                    new = upgrade_page(text, labels, finder if of_notes else None)
                if new is None:
                    why = 'not every card and clip would be kept'
                else:
                    why = 'not written'
                    _backup(path)
                    with _WRITE_LOCK:
                        with open(temp, 'xb') as fh:
                            made = True
                            if clips is None:
                                fh.write(new.encode('utf-8'))
                            else:
                                export_stream.write_page(fh, new, path, clips, mark)
                            fh.flush()
                            os.fsync(fh.fileno())
                        # Its mode too, where the folder lets a mode be set: a page made private stays private
                        try:
                            shutil.copymode(path, temp)
                        except OSError:
                            pass
                        os.utime(temp, ns=(st.st_atime_ns, st.st_mtime_ns))
                        # And none saved while it was read and written again
                        now = os.stat(path)
                        if (now.st_mtime_ns, now.st_size) != sign:
                            raise OSError('Changed while it was upgraded')
                        os.replace(temp, path)
                    why = None
        # Any error, a MemoryError for a page too big to hold too: that file is left and counted, and the
        # run goes on, so the notice counts every file it did not rewrite
        except Exception as error:
            why = f'{why}: {type(error).__name__}: {error}'
            try:
                if made:
                    os.remove(temp)
            except OSError:
                pass
        if why is None:
            _UPGRADE['upgraded'] += 1
        else:
            rel = _exports_rel(path)
            if at is not None:
                leftover[rel] = at
            if not hush:
                _UPGRADE['readonly' if why == 'read-only' else 'left'] += 1
                _log_left(rel, why)
        if not hush:
            _UPGRADE['done'] += 1
    _remember_left(leftover)
    _UPGRADE['finished'] = True


def _upgrade_in_app(labels):
    try:
        with app.app_context():
            _upgrade_pages(labels)
    finally:
        _UPGRADE['finished'] = True


@app.route('/api/export/upgrade-pages', methods=['GET', 'POST'])
def api_export_upgrade_pages():
    if request.method == 'POST':
        server._require_page()
        body = request.get_json(silent=True) or {}
        body = body if isinstance(body, dict) else {}
        with _UPGRADE_LOCK:
            if body.get('dismiss'):
                _UPGRADE['dismissed'] = True
            elif not _UPGRADE['started']:
                _UPGRADE['started'] = True
                labels = body.get('labels')
                labels = dict(labels) if isinstance(labels, dict) else {}
                labels['theme'] = body.get('theme')
                threading.Thread(target=_upgrade_in_app, args=(labels,), daemon=True).start()
    return jsonify(dict(_UPGRADE))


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
    body = body if isinstance(body, dict) else {}
    from aobana.server import library
    if body.get('kind') in KINDS and not body.get('file'):
        folder = os.path.join(paths.exports_dir(), KINDS[body['kind']])
        # An Exports folder inside a media folder, or holding one, gets no new folder, as it gets no export
        blocked = None if os.path.isdir(folder) else overlapping_media_folder()
        if blocked:
            return jsonify({'error': 'inside_media', 'folder': blocked}), 409
        try:
            os.makedirs(folder, exist_ok=True)
        except OSError as e:
            return jsonify({'error': str(e)}), 500
        error = library._os_open(folder)
        return (jsonify({'error': error}), 500) if error else jsonify({'ok': True})
    path = _exports_file(body.get('file'))
    if path is None:
        return jsonify({'error': 'missing'}), 404
    error = library._os_open(os.path.dirname(path))
    return (jsonify({'error': error}), 500) if error else jsonify({'ok': True})
