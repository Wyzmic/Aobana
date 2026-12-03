import base64
import codecs
import concurrent.futures
import datetime
import html
import os
import re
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


def _audiobook_note(ref):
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
    return _audiobook_clip(conn, source['id'], rows[first][2], rows[last][3])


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


def _items(body, key='items'):
    items = body.get(key) if isinstance(body, dict) else None
    if not isinstance(items, list) or len(items) > MAX_ITEMS:
        abort(400)
    return items


@app.route('/api/export/plan', methods=['POST'])
def api_export_plan():
    server._require_page()
    items = _items(request.get_json(silent=True))
    seconds = []
    for item in items:
        clip = _clip(item.get('audio')) if isinstance(item, dict) else None
        seconds.append(round(clip.seconds, 2) if clip and clip.seconds else (0.0 if clip else None))
    heard = [s for s in seconds if s is not None]
    return jsonify({'ffmpeg': bool(paths.ffmpeg_path()), 'audio': sum(1 for s in heard),
                    'bytes': int(sum(heard) * PAGE_BYTES_PER_SECOND), 'seconds': seconds,
                    'blocked': overlapping_media_folder()})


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
    clips = [_clip(card.get('audio')) if isinstance(card, dict) else None for card in cards]
    if not any(clips):
        return jsonify({'error': 'no_audio'}), 400
    job = uuid.uuid4().hex
    with _JOBS_LOCK:
        for old in [k for k, v in _JOBS.items() if v.get('finished')][:-8]:
            _JOBS.pop(old, None)
        _JOBS[job] = {'done': 0, 'total': sum(1 for c in clips if c), 'finished': False}
    threading.Thread(target=_page_job, args=(job, page, cards, clips, folder, stem), daemon=True).start()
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


def _page_job(job, page, cards, clips, folder, stem):
    from aobana.server.audio_cut import FfmpegMissing
    audio = [None] * len(cards)
    missing = 0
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
                    missing += 1
                done += 1
                _progress(job, done=done)
        if not any(audio):
            _progress(job, finished=True, error='no_audio')
            return
        path, same = _write(folder, stem, 'html', page_html(page, cards, audio).encode('utf-8'))
        _progress(job, finished=True, result=dict(_answer(path), missing=missing, same=same))
    except FfmpegMissing:
        _progress(job, finished=True, error='ffmpeg')
    except Exception as error:
        _progress(job, finished=True, error='write', detail=str(error))


def _text(value, limit=20000):
    return html.escape(value[:limit] if isinstance(value, str) else '')


def _lines(value):
    return _text(value).replace('\n', '<br>')


def page_html(page, cards, audio):
    lang = 'ja' if page.get('lang') == 'ja' else 'en'
    note_label = _text(page.get('note_label'), 40)
    out = []
    for n, (card, clip) in enumerate(zip(cards, audio), 1):
        card = card if isinstance(card, dict) else {}
        sentence, source, note = card.get('sentence'), card.get('source'), card.get('note')
        body = []
        if isinstance(sentence, str) and sentence.strip():
            body.append(f'<p class="ja" lang="ja">{_lines(sentence)}</p>')
        if isinstance(source, str) and source.strip():
            body.append(f'<p class="src">{_text(source, 600)}</p>')
        if isinstance(note, str) and note.strip():
            body.append(f'<div class="note"><b>{note_label}</b>{_lines(note)}</div>')
        if clip:
            body.append(f'<audio controls preload="metadata" src="data:audio/mpeg;base64,{clip}"></audio>')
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
.note{{background:var(--tint);border-radius:8px;padding:8px 10px;margin:0 0 10px;font-size:15px;overflow-wrap:anywhere}}
.note b{{display:block;font-size:12px;color:var(--mute);font-weight:500}}
.card>:last-child{{margin-bottom:0}}
audio{{display:block;width:100%;height:36px}}
</style></head><body><main class="wrap">
<h1>{title}</h1>
<p class="meta"><span>{meta}</span>{play}</p>
{cards}
</main>
<script>
const players=[...document.querySelectorAll('audio')];let at=-1;
function mark(p){{players.forEach(q=>q.closest('.card').classList.toggle('playing',q===p))}}
function next(){{at++;if(at>=players.length){{at=-1;mark(null);return}}const p=players[at];mark(p);p.currentTime=0;p.play().catch(()=>{{}})}}
players.forEach((p,i)=>{{p.addEventListener('play',()=>{{players.forEach(q=>{{if(q!==p)q.pause()}});mark(p);if(at>=0)at=i}});p.addEventListener('ended',()=>{{if(at>=0)next();else mark(null)}})}});
const all=document.getElementById('all');if(all)all.onclick=()=>{{players.forEach(q=>q.pause());at=-1;next()}};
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
