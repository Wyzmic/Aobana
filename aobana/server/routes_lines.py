import re
import sqlite3
from flask import jsonify, request
from aobana import media as _registry
from aobana.server import app as server
from aobana.server.reader import reader_state
from aobana.server.reader import routes_reader


app = server.app


def _window(name, default):
    # Lines either side of the match, for the AutoImage context fill: clamped to 0-10; absent
    # means the page's own window
    n = request.args.get(name, type=int)
    return default if n is None else max(0, min(10, n))


# The Custom-shaped media (aobana/media.py): Custom and each added medium `like` it
_CUSTOM_SHAPED = tuple(m for m in _registry.CODED if _registry.shape(m) == 'custom')


def _custom_context(conn, rowid, file, q, exact=False, ruby_only=False):
    from aobana.search.custom_pages import context_page
    return jsonify(context_page(conn, rowid, file, q, _window('before', 3), _window('after', 3), exact, ruby_only)
                   if conn is not None else {'lines': [], 'focus_index': 0})


def _read_failed(error):
    return isinstance(error, sqlite3.DatabaseError) and not (
        isinstance(error, sqlite3.OperationalError) and str(error).startswith("no such "))


@app.route("/api/episodes", methods=["GET"])
def api_episodes():
    folder = request.args.get("folder", "")
    media = request.args.get("media", "all")
    if not folder:
        return jsonify({"files": []})
        
    db_subs, db_epub = server.get_db()
    files_data = []
    failed = False
    
    if media in ("all", "subs") and db_subs is not None:
        where, params = server.folder_prefix_where("relpath", folder)
        try:
            from aobana.indexing import source_ranges
            count_sql = (", (SELECT COALESCE(SUM(lines),0) FROM source_ranges WHERE source_id=sources.id) AS lines"
                         if source_ranges.ready(db_subs) else "")
            cur = db_subs.execute(f"SELECT relpath{count_sql} FROM sources WHERE {where} ORDER BY relpath ASC", params)
            for row in cur:
                relpath = row["relpath"]
                title = server.get_formatted_title(db_subs, relpath)
                item = {
                    "file": relpath,
                    "title": title,
                    "subfolders": re.split(r"[\\/]", relpath)[1:-1],
                }
                if count_sql:
                    item["lines"] = row["lines"]
                files_data.append(item)
        except Exception as error:
            # An index run holding the database: busy (503), never an empty list
            if server.index_busy(error):
                raise
            failed = failed or _read_failed(error)

    book_chapters = False
    if not files_data and media in ("all", "epub") and db_epub is not None:
        where, params = server.folder_prefix_where("file", folder)
        try:
            from aobana import utils
            if utils.has_chapters(db_epub):
                folder_sql = "MAX(folder)" if utils.has_chapter_folder(db_epub) else "NULL"
                cur_epub = db_epub.execute(
                    f"SELECT file, {folder_sql} AS folder FROM chapters WHERE {where} GROUP BY file ORDER BY file ASC", params)
            else:
                cur_epub = db_epub.execute(
                    f"SELECT DISTINCT file, NULL AS folder FROM epubs WHERE {where} ORDER BY file ASC", params)
            for row in cur_epub:
                file_key = row["file"]
                title = server.format_book_title(file_key, db_epub=db_epub)
                item = {"file": file_key, "title": title}
                if row["folder"]:
                    item["book_folder"] = row["folder"]
                files_data.append(item)
            def chapter_number(item):
                m = re.match(r"(\d+)\.", item["file"][len(folder) + 1:])
                return (int(m.group(1)) if m else 0, item["file"])
            files_data.sort(key=chapter_number)
            book_chapters = bool(files_data)
        except Exception as error:
            if server.index_busy(error):
                raise
            failed = failed or _read_failed(error)

    db_manga = server.get_manga_db()
    if not files_data and media in ("all", "manga") and db_manga is not None:
        from aobana.search.titles import format_manga_title
        try:
            for row in db_manga.execute(
                    "SELECT volume FROM sources WHERE title = ? ORDER BY relpath ASC", (folder,)):
                file_key = f"{folder}\\{row['volume']}"
                if not any(x["file"] == file_key for x in files_data):
                    files_data.append({"file": file_key, "title": format_manga_title(file_key)})
        except Exception as error:
            if server.index_busy(error):
                raise
            failed = failed or _read_failed(error)

    if not files_data and media in ("all", "audio"):
        from aobana.server.routes_audiobook import episodes
        try:
            files_data = episodes(server.get_audio_db(), folder)
        except sqlite3.OperationalError as error:
            if server.index_busy(error):
                raise
            failed = failed or _read_failed(error)
        if files_data:
            return jsonify({"files": files_data})

    # A database that could not be read is an error, never a title with no files
    if failed and not files_data:
        return jsonify({"error": "The database could not be read"}), 500

    if files_data and not book_chapters:
        from aobana.search.titles import episode_order
        episode_order(files_data, grouping='subfolders' in files_data[0])

    return jsonify({"files": files_data})

def _audio_context(rowid, q, exact=False, ruby_only=False):
    from aobana.server.routes_audiobook import context
    return context(rowid, q, exact, ruby_only)


@app.route("/api/context", methods=["GET"])
def api_context():
    rowid = request.args.get("rowid", type=int)
    file = request.args.get("file", "")
    q = server.fold_compat(server.normalize_query(request.args.get("q", ""), request.args.get("exact") == "on"))
    media = request.args.get("media", "").strip().lower()
    exact = request.args.get("exact") == "on"
    # ルビのみ: a reading term marked only where the search counts it
    ruby_only = request.args.get("ruby_only") == "on"
    if rowid is None:
        return jsonify({"error": "Missing rowid"}), 400
    if media in _CUSTOM_SHAPED:
        return _custom_context(server.get_media_db(media), rowid, file, q, exact, ruby_only)
    if media == "manga":
        return _manga_context(server.get_manga_db(), rowid, file, q, exact, ruby_only)
    if media == "audio":
        return _audio_context(rowid, q, exact, ruby_only)

    db_subs, db_epub = server.get_db()
    from aobana.search.engine import _search_targets, reader_target
    if media in ("subs", "epub"):
        db_manga = None
        targets = _search_targets({"subs": db_subs, "epub": db_epub}, db_epub, media)
    else:
        db_manga = server.get_manga_db()
        targets = _search_targets(server._media_connections(db_subs, db_epub), db_epub, media or 'all', db_manga)
    if media not in ("subs", "epub") and file:
        target = reader_target(targets, file, rowid)
        if target:
            media = target[2]
    if media in _CUSTOM_SHAPED:
        return _custom_context(server.get_media_db(media), rowid, file, q, exact, ruby_only)
    if media == "manga":
        return _manga_context(db_manga, rowid, file, q, exact, ruby_only)
    if media == "audio":
        return _audio_context(rowid, q, exact, ruby_only)

    if not file:
        # Every database has its own row numbers: a rowid alone names a line only when one
        # database has it. Two that do are not guessed between
        found = [(r['file'], kind) for table, conn, kind in targets if conn is not None
                 for r in [conn.execute(f"SELECT file FROM {table} WHERE rowid = ?", (rowid,)).fetchone()] if r]
        if len(found) > 1:
            return jsonify({"error": "This row number is in more than one medium: give its media"}), 400
        if found:
            file, media = found[0]
        if media == 'manga':
            return _manga_context(db_manga, rowid, file, q, exact, ruby_only)
        if media in _CUSTOM_SHAPED:
            return _custom_context(server.get_media_db(media), rowid, file, q, exact, ruby_only)
        if media == 'audio':
            return _audio_context(rowid, q, exact, ruby_only)

    if not file:
        return jsonify({"error": "Missing file or unknown rowid"}), 400

    rows = []
    
    is_epub = False
    if media == "epub":
        is_epub = True
    elif media == "subs":
        is_epub = False
    elif db_epub is not None:
        try:
            chk = db_epub.execute("SELECT 1 FROM epubs WHERE rowid = ? AND file = ?", (rowid, file)).fetchone()
            if chk:
                is_epub = True
        except Exception as error:
            # An index run holding epub.db: busy (503), never a book's line looked for in the subtitles
            if server.index_busy(error):
                raise

    if is_epub and db_epub is not None:
        try:
            cur = db_epub.execute("""
                SELECT rowid, line FROM epubs 
                WHERE rowid BETWEEN ? AND ? AND file = ? 
                  AND source_id = (SELECT source_id FROM epubs WHERE rowid = ?)
                ORDER BY rowid ASC
            """, (rowid - _window("before", 3), rowid + _window("after", 3), file, rowid))
            rows = cur.fetchall()
        except Exception as error:
            # An index run holding epub.db: busy (503), as a subtitle's context says, never an empty one
            if server.index_busy(error):
                raise

    if not is_epub and db_subs is not None:
        query = """
            SELECT rowid, line FROM subtitles 
            WHERE rowid BETWEEN ? AND ? AND file = ? 
              AND source_id = (SELECT source_id FROM subtitles WHERE rowid = ?)
            ORDER BY rowid ASC
        """
        cur = db_subs.execute(query, (rowid - _window("before", 3), rowid + _window("after", 3), file, rowid))
        rows = cur.fetchall()
    
    from aobana.search.engine import query_highlight_args
    from aobana.search.furigana import highlight_and_furigana, work_key

    hl = query_highlight_args(q, "epub" if is_epub else "subs", exact, ruby_only)
    context_html_lines = []
    for r in rows:
        line = r['line']
        hl_context = highlight_and_furigana(line, mark=True, bold=False, work=work_key("epub" if is_epub else "subs", file), **hl)
        context_html_lines.append(hl_context)
        
    html = '<div class="spacer"></div>'.join(context_html_lines)
    match = next((i for i, r in enumerate(rows) if r['rowid'] == rowid), None)
    text = None
    db = db_epub if is_epub else db_subs
    if match is not None and db is not None:
        r = db.execute(f"SELECT clean_text FROM {'epubs' if is_epub else 'subtitles'} WHERE rowid = ?",
                       (rowid,)).fetchone()
        text = r["clean_text"] if r else None
    return jsonify({"context": html, "lines": context_html_lines, "match": match, "text": text})

def _reader_offset(conn, table, file, rowid):
    n, hi = 0, rowid
    while hi > 1:
        lo = max(1, hi - 2000)
        rows = conn.execute(f'SELECT rowid, file FROM {table} WHERE rowid >= ? AND rowid < ? ORDER BY rowid DESC',
                            (lo, hi)).fetchall()
        for r in rows:
            if r[1] != file:
                return n
            n += 1
        if not rows or rows[-1][0] != lo:
            return n
        hi = lo
    return n


_READER_SPACE_RE = re.compile(r'[\s\u3000\u200b]+')


def _reader_nth(conn, table, media, file, rowid, offset):
    got = conn.execute(f"SELECT clean_text FROM {table} WHERE rowid = ?", (rowid,)).fetchone()
    needle = _READER_SPACE_RE.sub('', (got[0] if got else '') or '')
    if len(needle) < 2:
        return 0
    try:
        if media == 'audio':
            part = conn.execute('SELECT l.chapter, c.first_rowid FROM audio_lines l JOIN audio a ON a.rowid = l.rowid '
                                'JOIN audio_chapters c ON c.source_id = a.source_id AND c.chapter = l.chapter WHERE l.rowid = ?',
                                (rowid,)).fetchone()
            if part is None or part[1] is None:
                return 0
            rows = conn.execute('SELECT a.clean_text FROM audio a JOIN audio_lines l ON l.rowid = a.rowid '
                                'WHERE a.rowid >= ? AND a.rowid < ? AND l.chapter = ? ORDER BY a.rowid', (part[1], rowid, part[0]))
        else:
            rows = conn.execute(f'SELECT clean_text FROM {table} WHERE rowid >= ? AND rowid < ? AND file = ? ORDER BY rowid',
                                (rowid - offset, rowid, file))
        before = ''.join(_READER_SPACE_RE.sub('', r[0] or '') for r in rows)
    except sqlite3.OperationalError as error:
        if server.index_busy(error):
            raise
        return 0
    return _copies_before(before, needle)


def _custom_nth(conn, rowid):
    from aobana.search.custom_pages import _content
    try:
        got = conn.execute(f'SELECT c0, c2 FROM {_content(conn)} WHERE id = ?', (rowid,)).fetchone()
        needle = _READER_SPACE_RE.sub('', (got[1] if got else '') or '')
        if len(needle) < 2:
            return 0
        rows = conn.execute(f'SELECT c2 FROM {_content(conn)} WHERE c0 = ? AND id < ? ORDER BY id', (got[0], rowid))
        before = ''.join(_READER_SPACE_RE.sub('', r[0] or '') for r in rows)
    except sqlite3.OperationalError as error:
        if server.index_busy(error):
            raise
        return 0
    return _copies_before(before, needle)


def _copies_before(before, needle):
    text, n = before + needle, 0
    at = text.find(needle)
    while 0 <= at < len(before):
        n += 1
        at = text.find(needle, at + len(needle))
    return n


def _manga_nth(conn, rowid):
    return conn.execute(
        "SELECT COUNT(*) FROM manga m JOIN manga_pages p ON p.rowid = m.rowid, manga m0 JOIN manga_pages p0 ON p0.rowid = m0.rowid "
        "WHERE m0.rowid = ? AND m.rowid BETWEEN ? AND ? AND m.source_id = m0.source_id AND p.page = p0.page AND m.line = m0.line",
        (rowid, rowid - 1000, rowid - 1)).fetchone()[0]


@app.route("/api/reader/at", methods=["GET"])
def api_reader_at():
    media = request.args.get("media", "").strip().lower()
    file = request.args.get("file", "")
    text = request.args.get("text", "")
    rowid = request.args.get("rowid", type=int)
    if rowid is None or not file or media not in server.MEDIA_NAMES:
        return jsonify({"error": "Missing media, file or rowid"}), 400
    if media in _CUSTOM_SHAPED:
        from aobana.search.custom_pages import reader_place
        conn = server.get_media_db(media)
        place = reader_place(conn, rowid, file, text) if conn is not None else None
        if place is None:
            return jsonify({"status": "file_gone"})
        found = place.pop("found")
        return jsonify({"status": "ok" if found else "line_gone", "media": media, "rowid": rowid,
                        "nth": _custom_nth(conn, rowid) if found else 0, **place})
    from aobana.search.engine import _search_targets, _file_lookup
    db_subs, db_epub = server.get_db()
    targets = _search_targets(server._media_connections(db_subs, db_epub), db_epub, media, server.get_manga_db())
    target = next(((t, c) for t, c, kind in targets if kind == media and c is not None), None)
    if target is None:
        return jsonify({"status": "file_gone"})
    table, conn = target
    from aobana.search.result_cache import _result_folder
    folder = _result_folder(media, file)
    sql, params = _file_lookup(conn, table, media, file)
    if conn.execute(sql, params).fetchone() is None:
        return jsonify({"status": "file_gone", "media": media, "folder": folder})
    row = conn.execute(f"SELECT file, line FROM {table} WHERE rowid = ?", (rowid,)).fetchone()
    found = row is not None and row[0] == file and (not text or row[1] == text)
    offset = _reader_offset(conn, table, file, rowid) if found else 0
    # Reading mode finds the line by its text; `nth` says which copy where the part has it twice
    nth = 0 if not found else _manga_nth(conn, rowid) if media == 'manga' else _reader_nth(conn, table, media, file, rowid, offset)
    # An audiobook's part in Reading mode is its chapter: the row's own, since a saved line keeps no chapter
    part = conn.execute('SELECT chapter FROM audio_lines WHERE rowid = ?', (rowid,)).fetchone() if found and media == 'audio' else None
    return jsonify({"status": "ok" if found else "line_gone", "media": media, "file": file, "folder": folder,
                    "rowid": rowid, "offset": offset, "nth": nth,
                    **({"chapter_no": part[0]} if part is not None and part[0] is not None else {})})


def _manga_context(db_manga, rowid, file, q, exact=False, ruby_only=False):
    if db_manga is None:
        return jsonify({"error": "Missing file or unknown rowid"}), 400
    if not file:
        r = db_manga.execute("SELECT file FROM manga WHERE rowid = ?", (rowid,)).fetchone()
        file = r["file"] if r else ""
    if not file:
        return jsonify({"error": "Missing file or unknown rowid"}), 400

    rows = db_manga.execute("""
        SELECT rowid, line, clean_text FROM manga
        WHERE rowid BETWEEN ? AND ? AND file = ?
          AND source_id = (SELECT source_id FROM manga WHERE rowid = ?)
        ORDER BY rowid ASC
    """, (rowid - _window("before", 3), rowid + _window("after", 3), file, rowid)).fetchall()
    from aobana.search.engine import query_highlight_args
    from aobana.search.furigana import highlight_and_furigana, work_key
    hl = query_highlight_args(q, exact=exact, ruby_only=ruby_only)
    lines = [highlight_and_furigana(r['line'], mark=True, bold=False, work=work_key("manga", file), **hl)
             for r in rows]
    match = next((i for i, r in enumerate(rows) if r['rowid'] == rowid), None)
    text = rows[match]["clean_text"] if match is not None else None
    return jsonify({"context": '<div class="spacer"></div>'.join(lines), "lines": lines, "match": match, "text": text})


@app.route("/api/locate", methods=["GET"])
def api_locate():
    texts = [t.replace('\xa0', ' ').strip() for t in request.args.getlist("text") if t.strip()]
    media_req = request.args.get("media", "").strip().lower()
    if not texts:
        return jsonify({"error": "Missing text"}), 400
    db_subs, db_epub = server.get_db()
    db_manga = server.get_manga_db()
    db_custom = server.get_media_db(media_req) if media_req in _CUSTOM_SHAPED else None
    db_audio = server.get_audio_db() if media_req == "audio" else None
    if db_subs is None and db_epub is None and db_manga is None and db_custom is None and db_audio is None:
        return jsonify({"rows": []})

    from aobana.search.furigana import tagger
    from aobana.search.titles import title_of
    from aobana.search.custom import shown_title
    def contains(column):
        return " AND ".join([f"instr(replace({column}, char(160), ' '), ?) > 0"] * len(texts))
    forms = []
    for text in texts:
        with tagger() as (tokenizer_obj, mode):
            words = tokenizer_obj.tokenize(text, mode)
        for word in words:
            form = word.normalized_form()
            if form and any(ch.isalnum() for ch in form) and form not in forms:
                forms.append(form)
    forms = sorted(forms, key=len, reverse=True)[:3]
    match = " AND ".join('base_forms:' + server.fts_phrase(f) for f in forms) if forms else ""

    def query_corpus(db, table, media_type, scan=False):
        text = "line" if media_type in _CUSTOM_SHAPED else "clean_text"
        if scan:
            res = db.execute(
                f"SELECT rowid, file, line, {text} AS clean_text FROM {table} WHERE " + contains(text)
                + f" ORDER BY length({text}) LIMIT 500",
                tuple(texts)).fetchall()
        else:
            try:
                res = db.execute(
                    f"SELECT rowid, file, line, {text} AS clean_text FROM {table} WHERE {table} MATCH ? AND "
                    + contains(text) + f" ORDER BY length({text}) LIMIT 500", (match, *texts)).fetchall()
            except sqlite3.OperationalError:
                return None
        out = []
        for r in res:
            title = shown_title(db, r["file"]) if media_type in _CUSTOM_SHAPED else title_of(media_type, r["file"], db, db)
            out.append({
                "rowid": r["rowid"],
                "file": r["file"],
                "line": r["line"],
                "clean_text": r["clean_text"],
                "title": title,
                "media_type": media_type
            })
        return out

    corpora = []
    if media_req in ("", "all", "subs") and db_subs is not None:
        corpora.append((db_subs, "subtitles", "subs"))
    if media_req in ("", "all", "epub") and db_epub is not None:
        corpora.append((db_epub, "epubs", "epub"))
    if media_req in ("", "all", "manga") and db_manga is not None:
        corpora.append((db_manga, "manga", "manga"))
    if db_custom is not None:
        corpora.append((db_custom, _registry.TABLE[media_req], media_req))
    if db_audio is not None:
        corpora.append((db_audio, "audio", "audio"))
    rows, scan = [], []
    for corpus in corpora:
        got = query_corpus(*corpus) if match else None
        if got is None:
            scan.append(corpus)
        else:
            rows.extend(got)
    if not rows:
        scan = corpora
    for corpus in scan:
        rows.extend(query_corpus(*corpus, scan=True))

    rows.sort(key=lambda r: len(r.get("clean_text") or ""))
    rows = rows[:500]
    if db_audio is not None:
        from aobana.search import audiobook
        audiobook.decorate(rows, db_audio)
    return jsonify({"rows": rows})

RELOCATE_MAX = 5000


@app.route("/api/relocate", methods=["POST"])
def api_relocate():
    server._require_page()
    body = request.get_json(silent=True)
    sent = body.get("items", []) if isinstance(body, dict) else []
    if not isinstance(sent, list):
        return jsonify({"error": "items must be a list"}), 400
    # RELOCATE_MAX a request; the page sends more in batches, and an answer that cut says how many
    items = sent[:RELOCATE_MAX]
    db_subs, db_epub = server.get_db()
    db_manga = server.get_manga_db()
    from aobana.search.furigana import tagger
    out, renamed = [], None
    for it in items:
        if not isinstance(it, dict):
            out.append(None)
            continue
        # An audiobook star too: looked up among the subtitles it answered gone, and the page dropped it
        db, table = {"epub": (db_epub, "epubs"), "manga": (db_manga, "manga"),
                     **{m: (server.get_media_db(m), _registry.TABLE[m]) for m in _CUSTOM_SHAPED},
                     "audio": (server.get_audio_db(), "audio")}.get(
            it.get("media_type"), (db_subs, "subtitles"))
        line, rowid, file = it.get("line") or "", it.get("rowid"), it.get("file") or ""
        asked = file
        # An audiobook an index run named otherwise (`… 上` alone, then `…` with the volume 上): its
        # sentence is looked for under the new name
        if it.get("media_type") == "audio" and isinstance(file, str):
            if renamed is None:
                renamed = reader_state.audio_renames()
            file = reader_state.renamed_audio_key(file, renamed)
        if (db is None or not isinstance(line, str) or not line or not isinstance(file, str)
                or not isinstance(rowid, int) or isinstance(rowid, bool)):
            out.append(None)
            continue
        r = db.execute(f"SELECT file, line FROM {table} WHERE rowid = ?", (rowid,)).fetchone()
        if r and r["line"] == line and r["file"] == file:
            # A previously changed favourite found again at its original place clears its changed mark
            out.append(None if file == asked and not it.get("changed") else {"rowid": rowid, "file": file})
            continue
        from aobana.search.engine import _source_runs, _result_folder
        kind = it.get('media_type') or 'subs'
        folder = _result_folder(kind, file)
        ranges = None
        if kind == 'epub':
            from aobana import utils
            if utils.has_chapters(db):
                clause, params = server.folder_prefix_where('file', folder)
                ranges = db.execute('SELECT first_rowid,last_rowid,file FROM chapters WHERE '+clause,params).fetchall()
        else:
            ranges = _source_runs(db, table, kind, {folder})
        exact_rows = []
        if ranges is not None:
            for lo, hi, *_ in ranges:
                candidate = db.execute(f'SELECT rowid,file,line FROM {table} WHERE rowid BETWEEN ? AND ? '
                                       'AND line = ? ORDER BY (file != ?), abs(rowid-?) LIMIT 1',
                                       (lo, hi, line, file, rowid)).fetchone()
                if candidate:
                    exact_rows.append(candidate)
        else:
            exact_rows = db.execute(f'SELECT rowid,file,line FROM {table} WHERE file = ? AND line = ? '
                                    'ORDER BY abs(rowid-?) LIMIT 1',(file,line,rowid)).fetchall()
        if exact_rows:
            best = min(exact_rows,key=lambda x:(x['file'] != file,abs(x['rowid']-rowid)))
            out.append({'rowid':best['rowid'],'file':best['file']})
            continue
        # An audiobook's sentence has no ruby marks of its own
        if _registry.shape(kind) in ('custom', 'audio'):
            text = line.strip()
        else:
            ruby = server.RUBY_RE if it.get("media_type") not in ("epub", "manga") else server.BOOK_RUBY_RE
            text = ruby.sub(r'\1\2', line).replace('｜', '').strip()
        forms = []
        with tagger() as (tokenizer_obj, mode):
            words = tokenizer_obj.tokenize(text, mode)
        for word in words:
            form = word.normalized_form()
            if form and any(ch.isalnum() for ch in form) and form not in forms:
                forms.append(form)
        forms = sorted(forms, key=len, reverse=True)[:3]
        rows = []
        if forms:
            try:
                rows = db.execute(
                    f"SELECT rowid, file, line FROM {table} WHERE {table} MATCH ? LIMIT 2000",
                    (" AND ".join('base_forms:' + server.fts_phrase(f) for f in forms),)).fetchall()
            except sqlite3.OperationalError:
                out.append(None)
                continue
        work = lambda f: _result_folder(kind, f)
        same = [x for x in rows if x["line"] == line and work(x['file']) == work(file)]
        best = (min(same, key=lambda x: (work(x["file"]) != work(file), abs(x["rowid"] - rowid))) if same else None)
        out.append({"rowid": best["rowid"], "file": best["file"]} if best else {"gone": True})
    routes_reader._renamed_audio_titles(items, out)
    return jsonify({"items": out, "audio": routes_reader._saved_audio(items, out),
                    **({"cut": len(sent) - len(items)} if len(sent) > len(items) else {})})
