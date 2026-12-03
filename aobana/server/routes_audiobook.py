import subprocess

from flask import abort, jsonify, make_response, request, send_file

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
    conn = server.get_audio_db()
    if conn is None:
        abort(404)
    path = _book_audio(conn, source_id)
    return _no_cache(send_file(path, mimetype=audiobook.mime(path), conditional=True, max_age=0))


@app.route('/api/audiobook/clip/aobana-book-<int:rowid>.ogg')
def api_audiobook_clip(rowid):
    from aobana.search import audiobook
    from aobana.server.audio_cut import FfmpegMissing, cut_ogg
    conn = server.get_audio_db()
    if conn is None:
        abort(404)
    fact = audiobook.facts(conn, [rowid]).get(rowid)
    if fact is None:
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


def _drawer(q, file):
    from aobana.search.engine import query_highlight_args
    from aobana.search.furigana import highlight_and_furigana, work_key
    hl = query_highlight_args(q)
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
        data = audiobook.player_file(conn, file, rowids or None, chapter, _drawer('', file) if few else None)
    return (jsonify(data), 200) if data is not None else (jsonify({'error': 'Unknown file'}), 404)


def context(rowid, q):
    from aobana.search import audiobook
    from aobana.server.routes_reader import _window
    conn = server.get_audio_db()
    found = audiobook.row_source(conn, rowid) if conn is not None and rowid is not None else None
    if found is None:
        return jsonify({"error": "Missing file or unknown rowid"}), 400
    source_id, file, _, _ = found
    rows = conn.execute(
        "SELECT rowid, line, clean_text FROM audio WHERE rowid BETWEEN ? AND ? AND source_id = ? ORDER BY rowid",
        (rowid - _window("before", 3), rowid + _window("after", 3), source_id)).fetchall()
    draw = _drawer(q, file)
    lines = [draw(r['line']) for r in rows]
    out = [{'rowid': r['rowid'], 'file': file, 'media_type': 'audio', 'display_line': html}
           for r, html in zip(rows, lines)]
    audiobook.decorate(out, conn)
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
        rows = conn.execute("SELECT id, volume, lines, audio, seconds FROM sources WHERE title = ? ORDER BY relpath",
                            (folder,)).fetchall()
        # By the volume's number and part (6巻, 6.5巻, 10巻; 上 before 下), not its file's name
        rows.sort(key=lambda row: volume_order(row[1]))
        heard = audiobook.heard(conn, [row[0] for row in rows])
        for source_id, volume, lines, _, seconds in rows:
            file = book_key(folder, volume)
            files.append({'file': file, 'title': format_audiobook_title(file), 'lines': lines,
                          'audio': source_id in heard, 'seconds': seconds,
                          'chapters': audiobook.chapters(conn, source_id)})
    return files
