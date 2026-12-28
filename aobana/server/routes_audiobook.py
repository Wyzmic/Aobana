import os
import subprocess

from flask import abort, jsonify, make_response, request, send_file

from aobana import paths
from aobana.server import app as server

app = server.app

# The most rows one answer draws with furigana: a whole book is sent as text
DRAWN_ROWS = 400


def _no_cache(response):
    response.headers['Cache-Control'] = 'private, no-cache'
    response.headers['X-Content-Type-Options'] = 'nosniff'
    return response


def _book_audio(conn, source_id):
    from aobana.search import audiobook
    row = conn.execute("SELECT audio FROM sources WHERE id = ?", (source_id,)).fetchone()
    path = audiobook.audio_path(row[0]) if row else None
    if not path:
        abort(404)
    return path


@app.route('/api/audiobook/audio/<int:source_id>', methods=['GET', 'HEAD'])
def api_audiobook_audio(source_id):
    from aobana.search import audiobook
    from aobana.server import audio_mark
    conn = server.get_audio_db()
    if conn is None:
        abort(404)
    path = _book_audio(conn, source_id)
    kind = audiobook.mime(path)
    mark = audio_mark.wrong_mark(path) if kind == 'audio/mp4' else None
    if mark is None:
        return _no_cache(send_file(path, mimetype=kind, conditional=True, max_age=0))
    # A name of its own for the browser: what it kept of the uncorrected file is not used again
    now = os.stat(path)
    response = send_file(path, mimetype=kind, conditional=True, max_age=0, etag=f'{now.st_mtime_ns}-{now.st_size}-right')
    return _no_cache(audio_mark.put_right(response, mark))


@app.route('/api/audiobook/clip/aobana-book-<int:rowid>.ogg')
def api_audiobook_clip(rowid):
    from aobana.search import audiobook
    from aobana.server.audio_cut import FfmpegMissing, cut_ogg
    conn = server.get_audio_db()
    if conn is None:
        abort(404)
    fact = audiobook.facts(conn, [rowid]).get(rowid)
    # A text-only sentence has no audio of its own: its time holds its neighbours' words
    if fact is None or fact[4] == audiobook.TEXT_ONLY:
        abort(404)
    path = _book_audio(conn, fact[0])
    try:
        response = make_response(cut_ogg(path, fact[1] / 1000, fact[2] / 1000, gain_db=audiobook.book_gain(conn, fact[0])))
    except FfmpegMissing:
        return jsonify({'error': 'ffmpeg missing'}), 503
    except (ValueError, OSError, subprocess.SubprocessError):
        return jsonify({'error': 'Cut failed'}), 502
    response.headers['Content-Type'] = 'audio/ogg'
    return _no_cache(response)


def _drawer(q, file, exact=False, ruby_only=False):
    from aobana.search.engine import query_highlight_args
    from aobana.search.furigana import highlight_and_furigana, work_key
    hl = query_highlight_args(q, "audio", exact=exact, ruby_only=ruby_only)
    work = work_key('audio', file)
    return lambda line: highlight_and_furigana(line, mark=True, bold=False, work=work, **hl)


def _ints(value):
    return [int(part) for part in value.split(',') if part.isascii() and part.isdigit()]


@app.route('/api/audiobook/player')
def api_audiobook_player():
    from aobana.search import audiobook
    conn = server.get_audio_db()
    file = request.args.get('file', '')
    rowids = _ints(request.args.get('rows', '') or request.args.get('row', ''))
    chapter = request.args.get('chapter', type=int)
    data = None
    if conn is not None:
        few = bool(rowids) and len(rowids) <= DRAWN_ROWS
        with paths.one_read(conn):
            file = audiobook.current_key(conn, file)
            data = audiobook.player_file(conn, file, rowids or None, chapter, _drawer('', file) if few else None)
    return (jsonify(data), 200) if data is not None else (jsonify({'error': 'Unknown file'}), 404)


def context(rowid, q, exact=False, ruby_only=False):
    from aobana.indexing.audiobook_input import END_MATTER, FREE_TALK
    from aobana.search import audiobook
    from aobana.server.routes_lines import _window
    conn = server.get_audio_db()
    found = audiobook.row_source(conn, rowid) if conn is not None and rowid is not None else None
    if found is None:
        return jsonify({"error": "Missing file or unknown rowid"}), 400
    source_id, file, _, _ = found
    rows = conn.execute(
        "SELECT rowid, line, clean_text FROM audio WHERE rowid BETWEEN ? AND ? AND source_id = ? "
        "AND (rowid = ? OR clean_text != '' OR (line != ? AND rowid NOT IN (SELECT rowid FROM audio_lines WHERE own = ?))) ORDER BY rowid",
        (rowid - _window("before", 3), rowid + _window("after", 3), source_id, rowid, FREE_TALK, END_MATTER)).fetchall()
    draw = _drawer(q, file, exact, ruby_only)
    lines = [draw(r['line']) for r in rows]
    out = [{'rowid': r['rowid'], 'file': file, 'media_type': 'audio', 'display_line': html}
           for r, html in zip(rows, lines)]
    audiobook.decorate(out, conn)
    for r, row in zip(rows, out):
        if row.get('own_words') and r['line'] == FREE_TALK:
            row['free_talk'] = True
    match = next((i for i, r in enumerate(rows) if r['rowid'] == rowid), None)
    return jsonify({"context": '<div class="spacer"></div>'.join(lines), "lines": lines, "match": match,
                    "text": rows[match]["clean_text"] if match is not None else None,
                    "media_type": "audio", "rows": out})


def episodes(conn, folder):
    from aobana.indexing.audiobook_indexer import book_key
    from aobana.indexing.audiobook_input import volume_order
    from aobana.search import audiobook
    from aobana.search.titles import format_audiobook_title
    files = []
    if conn is not None and folder:
        folder = audiobook.current_title(conn, folder)
        rows = conn.execute("SELECT id, volume, lines, audio, seconds FROM sources WHERE title = ? ORDER BY relpath",
                            (folder,)).fetchall()
        # By the volume's number and part (6巻, 6.5巻, 10巻; 上 before 下), not its file's name
        rows.sort(key=lambda row: volume_order(row[1]))
        heard = audiobook.heard(conn, [row[0] for row in rows])
        for source_id, volume, lines, _, seconds in rows:
            file = book_key(folder, volume)
            chapters = audiobook.chapters(conn, source_id)
            # How long each chapter plays: to the next one's start, the last to the book's end
            for at, chapter in enumerate(chapters):
                end = chapters[at + 1]['start_ms'] if at + 1 < len(chapters) else (seconds or 0) * 1000
                start = chapter['start_ms']
                chapter['seconds'] = round((end - start) / 1000) if start is not None and end and end > start else None
            files.append({'file': file, 'title': format_audiobook_title(file), 'lines': lines,
                          'audio': source_id in heard, 'seconds': seconds, 'chapters': chapters})
    return files
