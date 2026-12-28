import sqlite3
import datetime
import os
import urllib.parse
import xml.etree.ElementTree as _ET
import zipfile
import zlib
from flask import jsonify, make_response, request, send_file
from aobana.server import app as server
from aobana.server.reader import reader_manga
from flask import Response
from aobana import media as media_list, paths
from aobana.server.reader import reader_state, reader_backup
from aobana.server.reader import reader_parts, reader_audiobook, reader_custom, reader_subtitles
from aobana.server.reader import reader_epub
from aobana.server import routes_lines


app = server.app


@app.route("/api/reading/voices", methods=["GET"])
def api_reading_voices():
    file = request.args.get("file", "")
    db_audio, db_epub = server.get_audio_db(), server.get_db()[1]
    if not file or db_audio is None or db_epub is None:
        return jsonify({"lines": []})
    from aobana.search import audiobook
    from aobana.server.export.export_lines import _part_rows
    try:
        work = db_epub.execute("SELECT s.title FROM chapters c JOIN sources s ON s.id = c.source_id WHERE c.file = ?",
                               (file,)).fetchone()
        rows = _part_rows("epub", file) if work else None
    except sqlite3.Error:
        rows = None
    if not rows:
        return jsonify({"lines": []})
    lines = [{"media_type": "epub", "rowid": rowid, "file": file, "line": text or "", "folder": work[0]} for rowid, text in rows]
    audiobook.voice_books(lines, db_audio, db_epub)
    return jsonify({"lines": [{"rowid": r["rowid"], "text": r["line"], "voice": r["voice"]} for r in lines if r.get("voice")]})


def _renamed_audio_titles(items, moved):
    db = server.get_audio_db()
    if db is None:
        return
    from aobana.search import audiobook
    from aobana.search.result_cache import _result_folder
    from aobana.search.titles import format_audiobook_title
    for it, answer in zip(items, moved):
        if (not isinstance(it, dict) or it.get("media_type") != "audio" or not isinstance(answer, dict)
                or "rowid" not in answer or answer.get("file") == it.get("file")
                or _result_folder("audio", answer["file"]) == _result_folder("audio", it.get("file") or "")):
            continue
        row = {"rowid": answer["rowid"], "file": answer["file"], "media_type": "audio",
               "title": format_audiobook_title(answer["file"])}
        audiobook.decorate([row], db)
        answer.update(folder=_result_folder("audio", answer["file"]),
                      **{k: row[k] for k in ("title", "chapter", "chapter_no", "time") if k in row})


def _saved_audio(items, moved):
    rows = {**{m: {} for m in routes_lines._CUSTOM_SHAPED}, "audio": {}, "epub": {}}
    for at, (it, to) in enumerate(zip(items, moved)):
        kind = it.get("media_type") if isinstance(it, dict) else None
        rowid = (to or it).get("rowid") if kind in rows and not (to or {}).get("gone") else None
        if isinstance(rowid, int) and not isinstance(rowid, bool):
            rows[kind][at] = {"rowid": rowid, "media_type": kind}
            if kind == "epub":
                rows[kind][at].update(file=(to or it).get("file"), line=it.get("line") if isinstance(it.get("line"), str) else "")
    found = [None] * len(items)
    db_audio = server.get_audio_db()
    if rows["audio"] and db_audio is not None:
        from aobana.search import audiobook
        audiobook.decorate(list(rows["audio"].values()), db_audio)
    for m in routes_lines._CUSTOM_SHAPED:
        db_custom = server.get_media_db(m) if rows[m] else None
        if db_custom is None:
            continue
        from aobana.search.custom import custom_lines_of
        # A Custom line's audio is its table's own column, where the table has one
        try:
            lines = custom_lines_of(db_custom, [row["rowid"] for row in rows[m].values()])
        except sqlite3.OperationalError:
            lines = {}
        for row in rows[m].values():
            line = lines.get(row["rowid"])
            row["audio"] = dict(line).get("audio") if line is not None else None
    db_epub = server.get_db()[1] if rows["epub"] else None
    if rows["epub"] and db_audio is not None and db_epub is not None:
        from aobana.search import audiobook
        book = list(rows["epub"].values())
        for row in book:
            got = db_epub.execute("SELECT s.title FROM epubs e JOIN sources s ON s.id = e.source_id WHERE e.rowid = ?",
                                  (row["rowid"],)).fetchone()
            row["folder"] = got[0] if got else ""
        audiobook.voice_books(book, db_audio, db_epub)
    for kind in rows:
        for at, row in rows[kind].items():
            if row.get("audio"):
                found[at] = {"audio": row["audio"], **({"time": row["time"]} if row.get("time") else {})}
            elif row.get("voice"):
                found[at] = {"voice": row["voice"]}
    return found


_MANGA_PAGE_MISSING = """<!doctype html><html lang="ja"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>露草</title>
<style>body{margin:0;min-height:100vh;display:grid;place-items:center;font-family:system-ui,sans-serif;
background:#f6f5f2;color:#3a3a3a}@media (prefers-color-scheme:dark){body{background:#16181c;color:#c9ccd2}}
p{margin:.4em 1em;text-align:center}</style></head><body><div>
<p>このページの画像が見つかりません。</p><p lang="en">The image of this page was not found.</p>
</div></body></html>"""


def _manga_missing():
    return make_response(_MANGA_PAGE_MISSING, 404, {"Content-Type": "text/html; charset=utf-8",
                                                    "Cache-Control": "no-store"})


@app.route("/manga/page/<int:rowid>", methods=["GET"])
def manga_page_image(rowid):
    where = reader_manga.manga_page_location(server.get_manga_db(), rowid)
    return manga_volume_image(*where) if where else _manga_missing()


@app.route("/manga/image/<int:source_id>/<int:page>", methods=["GET"])
def manga_volume_image(source_id, page):
    image = reader_manga.manga_volume_image_path(server.get_manga_db(), source_id, page)
    if not image:
        return _manga_missing()
    # The EPUB asset route's rule: image types only, anything else refused, and an SVG sandboxed. A
    # page is opened alone in a tab, and an SVG or an .html named as a page would run its script as
    # this site, with every route of the app in reach.
    ext = os.path.splitext(image)[1].lower()
    mime = reader_epub._EPUB_ASSET_MIMES.get(ext)
    if not mime:
        return make_response("", 403)
    response = send_file(image, mimetype=mime, conditional=True, max_age=3600)
    response.headers["Cache-Control"] = "private, max-age=3600"
    response.headers["X-Content-Type-Options"] = "nosniff"
    if ext == ".svg":
        response.headers["Content-Security-Policy"] = reader_epub._SVG_ALONE_CSP
    return response


@app.route("/api/reading/fonts", methods=["GET"])
def api_reading_fonts():
    from aobana.server import system_fonts
    return jsonify({"fonts": system_fonts.japanese_fonts()})


@app.route("/api/reading/epub-asset/<int:source_id>/<path:member>", methods=["GET"])
def api_reading_epub_asset(source_id, member):
    _, db_epub = server.get_db()
    if db_epub is None:
        return make_response("", 404)
    src = db_epub.execute("SELECT relpath FROM sources WHERE id = ?", (source_id,)).fetchone()
    if not src:
        return make_response("", 404)
    epub_path = paths.resolve_media_path("books", src["relpath"])
    if not epub_path or not os.path.isfile(epub_path):
        return make_response("", 404)
    # Flask decoded the path once, as the sanitizer quoted it once: no second decode
    norm = reader_epub._norm_zip_member("", member, decoded=True)
    if not norm:
        return make_response("", 400)
    ext = os.path.splitext(norm)[1].lower()
    mime = reader_epub._EPUB_ASSET_MIMES.get(ext)
    if not mime:
        return make_response("", 403)
    try:
        with zipfile.ZipFile(epub_path, "r") as zf:
            info = zf.getinfo(norm)
            if info.file_size > 25 * 1024 * 1024:
                return make_response("", 413)
            data = zf.read(info)
    except (OSError, zipfile.BadZipFile, KeyError):
        return make_response("", 404)
    resp = Response(data, mimetype=mime)
    resp.headers["Cache-Control"] = "private, max-age=3600"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    if ext == ".svg":
        resp.headers["Content-Security-Policy"] = reader_epub._SVG_ALONE_CSP
    return resp


@app.route("/api/reading/resolve-link", methods=["GET"])
def api_reading_resolve_link():
    file_key = request.args.get("file") or ""
    target = request.args.get("target") or ""
    if not file_key or not target:
        return jsonify({"error": "Missing file or target"}), 400
    _, db_epub = server.get_db()
    if db_epub is None:
        return jsonify({"error": "Books database unavailable"}), 404
    try:
        row = db_epub.execute("SELECT source_id FROM chapters WHERE file = ? LIMIT 1", (file_key,)).fetchone()
    except sqlite3.OperationalError:
        row = None
    if not row:
        return jsonify({"error": "Chapter not found"}), 404
    source_id = row["source_id"]
    src = db_epub.execute("SELECT relpath FROM sources WHERE id = ?", (source_id,)).fetchone()
    epub_path = paths.resolve_media_path("books", src["relpath"]) if src else None
    if not epub_path or not os.path.isfile(epub_path):
        return jsonify({"error": "Book file missing"}), 404
    member, _, frag = target.partition("#")
    frag = urllib.parse.unquote(frag)
    member = reader_epub._norm_zip_member("", member, decoded=True)
    chs = db_epub.execute(
        "SELECT file, first_rowid, last_rowid FROM chapters WHERE source_id = ? ORDER BY first_rowid", (source_id,)
    ).fetchall()
    if not chs:
        return jsonify({"error": "Target not found"}), 404
    lo, hi = chs[0]["first_rowid"], max(c["last_rowid"] for c in chs)
    lines = [(r["file"], r["line"]) for r in db_epub.execute(
        "SELECT file, line FROM epubs WHERE rowid BETWEEN ? AND ? AND source_id = ? ORDER BY rowid", (lo, hi, source_id))]
    try:
        meta = reader_epub._epub_parse_meta(epub_path)
        if not member or member not in meta["spine_idx"]:
            return jsonify({"error": "Target not in the book's reading order"}), 404
        with zipfile.ZipFile(epub_path, "r") as zf:
            tp = reader_epub._anchor_plain(media_list.page_pictures(zf.read(member), member, zf, [line for _, line in lines]), frag)
    except (OSError, zipfile.BadZipFile, KeyError, RuntimeError, ValueError, zlib.error, _ET.ParseError):
        return jsonify({"error": "Book file unreadable"}), 404
    if not tp:
        return jsonify({"error": "Target not found"}), 404
    rows = [(f, reader_epub._plain_for_match(line)) for f, line in lines]
    min_len = min(4, len(tp))
    ch_pos = {c["file"]: i for i, c in enumerate(chs)}
    guess = meta["spine_idx"][member] * len(chs) / max(1, len(meta["spine"]))
    skip_file = file_key if request.args.get("exclude_source") == "1" else None
    best = None
    for i, (f, plain) in enumerate(rows):
        if len(plain) < min_len or f == skip_file:
            continue
        pos = tp.find(plain)
        if pos < 0:
            continue
        score, cur, j = len(plain), pos + len(plain), i + 1
        while j < len(rows) and j - i <= 15 and cur < len(tp):
            pj = rows[j][1]
            j += 1
            if not pj:
                continue
            k = tp.find(pj, cur)
            if k < 0 or k - cur > 40:
                break
            score += len(pj)
            cur = k + len(pj)
        key = (score, -abs(ch_pos.get(f, 0) - guess), -pos)
        if best is None or key > best[0]:
            best = (key, f)
    if best is None:
        return jsonify({"error": "Target not found"}), 404
    return jsonify({"file": best[1], "member": member, "fragment": frag, "spine": meta["spine_idx"][member]})


@app.route("/api/reading/chapters", methods=["GET"])
def api_reading_chapters():
    media = (request.args.get("media") or "").strip().lower()
    folder = request.args.get("folder") or ""
    if media not in reader_state._READER_ALLOWED_MEDIA:
        return jsonify({"error": "Reading mode supports epub, subs, manga, custom and audio only"}), 400
    if not folder:
        return jsonify({"error": "Missing folder"}), 400
    if media in routes_lines._CUSTOM_SHAPED:
        conn = server.get_media_db(media)
        files = reader_custom._custom_reader_files(conn, folder) if conn is not None else []
        if not files and conn is not None:
            for hook in reader_state._CUSTOM_READER_HOOKS:
                got = hook["files"](conn, folder)
                if got:
                    files = got
                    break
        prefs_key = reader_state._custom_prefs_key(folder, files[0]["file"] if files else "") if media == "custom" else media
        with reader_state._READER_STATE_LOCK:
            st = reader_state._read_reader_state()
        w = st["works"].get(f"{media}:{reader_state._work_folder(media, folder)}")
        return jsonify({"media": media, "folder": folder, "files": files, "prefs_key": prefs_key,
                        "prefs": st["prefs"].get(prefs_key, st["prefs"][media]),
                        "work": reader_state._work_for_read(w, media=media) if isinstance(w, dict) else w})
    if media == "audio":
        folder = reader_state.audio_work_now(media, folder)[1]
        files = reader_audiobook._audiobook_reader_files(server.get_audio_db(), folder)
        with reader_state._READER_STATE_LOCK:
            st = reader_state._read_reader_state()
        w = st["works"].get(f"{media}:{folder}")
        return jsonify({"media": media, "folder": folder, "files": files, "prefs": st["prefs"][media],
                        "work": reader_state._work_for_read(w, media=media) if isinstance(w, dict) else w})
    with app.test_request_context(f"/api/episodes?folder={urllib.parse.quote(folder)}&media={urllib.parse.quote(media)}"):
        ep_resp = routes_lines.api_episodes()
    if isinstance(ep_resp, tuple):
        # A database that could not be read is passed on, never a work with no parts
        if ep_resp[1] >= 500:
            return ep_resp
        ep_resp = ep_resp[0]
    data = ep_resp.get_json(silent=True) or {"files": []}
    with reader_state._READER_STATE_LOCK:
        st = reader_state._read_reader_state()
    work_key = f"{media}:{folder}"
    w = st["works"].get(work_key)
    return jsonify({
        "media": media,
        "folder": folder,
        "files": data.get("files", []),
        "prefs": st["prefs"][media],
        "work": reader_state._work_for_read(w, media=media) if isinstance(w, dict) else w,
    })


@app.route("/api/reading/part", methods=["GET"])
def api_reading_part():
    media = (request.args.get("media") or "").strip().lower()
    folder = request.args.get("folder") or ""
    file_key = request.args.get("file") or ""
    if media not in reader_state._READER_ALLOWED_MEDIA:
        return jsonify({"error": "Reading mode supports epub, subs, manga, custom and audio only"}), 400
    if not file_key:
        return jsonify({"error": "Missing file"}), 400
    try:
        seq = int(request.args.get("seq") or "")
    except ValueError:
        seq = None
    if not reader_parts._part_begin((request.args.get("client") or "")[:80], seq):
        return jsonify({"superseded": True}), 409
    try:
        return _reading_part(media, folder, file_key)
    except reader_parts._PartSuperseded:
        return jsonify({"superseded": True}), 409
    finally:
        reader_parts._PART_CTX.key = None


def _reading_part(media, folder, file_key):
    if media == "epub":
        _, db_epub = server.get_db()
        if db_epub is None:
            return jsonify({"error": "Books database unavailable"}), 404
        res = reader_epub._load_epub_chapter(db_epub, folder, file_key)
        if res is None:
            return jsonify({"error": "Chapter not found"}), 404
        return jsonify(res)

    if media == "subs":
        db_subs, _ = server.get_db()
        if db_subs is None:
            return jsonify({"error": "Subtitles database unavailable"}), 404
        res = reader_subtitles._load_subtitle_episode(db_subs, folder, file_key)
        if res is None:
            return jsonify({"error": "Episode not found"}), 404
        return jsonify(res)

    if media == "manga":
        db_manga = server.get_manga_db()
        if db_manga is None:
            return jsonify({"error": "Manga database unavailable"}), 404
        res = reader_manga._load_manga_volume(db_manga, folder, file_key)
        if res is None:
            return jsonify({"error": "Volume not found"}), 404
        return jsonify(res)

    if media in routes_lines._CUSTOM_SHAPED:
        conn = server.get_media_db(media)
        if conn is None:
            return jsonify({"error": "Custom database unavailable"}), 404
        with paths.one_read(conn):
            res = reader_custom._load_custom_file(conn, folder, file_key)
            if res is None:
                for hook in reader_state._CUSTOM_READER_HOOKS:
                    got = hook["part"](conn, folder, file_key)
                    if got is not None:
                        res = got
                        break
        if res == "not_found":
            return jsonify({"error": "File not found"}), 404
        if res is None:
            return jsonify({"error": "Only .txt and .md files open in Reading mode"}), 400
        return jsonify(res)

    if media == "audio":
        conn = server.get_audio_db()
        if conn is None:
            return jsonify({"error": "Audiobooks database unavailable"}), 404
        res = reader_audiobook._load_audiobook_chapter(conn, folder, file_key)
        if res is None:
            return jsonify({"error": "Chapter not found"}), 404
        return jsonify(res)

    return jsonify({"error": "Unsupported media"}), 400


@app.route("/api/reading/state", methods=["GET", "POST"])
def api_reading_state():
    if request.method == "GET":
        media = (request.args.get("media") or "").strip().lower()
        folder = request.args.get("folder") or ""
        if media and not reader_state._valid_prefs_media(media):
            return jsonify({"error": "Reading mode supports epub, subs, manga, custom and audio only"}), 400
        folder = reader_state.audio_work_now(media, folder)[1]
        if not media:
            reader_state.carry_running_names()
        with reader_state._READER_STATE_LOCK:
            st = reader_state._read_reader_state()
        if media and folder:
            w = st["works"].get(f"{media}:{reader_state._work_folder(media, folder)}")
            prefs_key = reader_state._custom_prefs_key(folder) if media == "custom" else media
            return jsonify({"prefs": st["prefs"].get(prefs_key, st["prefs"][media]), "prefs_key": prefs_key,
                            "work": reader_state._work_for_read(w, media=media) if isinstance(w, dict) else w})
        if media:
            return jsonify({"prefs": st["prefs"][media], "prefs_key": media})
        if request.args.get("titles") != "1":
            works_norm = {k: reader_state._work_for_read(v, media=k.split(":", 1)[0] if ":" in str(k) else None)
                          for k, v in st["works"].items() if isinstance(v, dict)}
            return jsonify({"prefs_by_media": st["prefs"], "works": works_norm})
        # The 保存 tab names each work's part and its bookmarks' parts, as Reading mode's contents do
        works, asked = {}, st["works"]
        latest = request.args.get("latest", type=int)
        if latest:
            # The search page's 続きから読む: the works of these media (`on`) read last, no bookmark, so only they are named
            on = request.args.getlist("on")
            asked = {k: {f: v for f, v in w.items() if f not in ("bookmark", "bookmarks")} for k, w in asked.items()
                     if isinstance(w, dict) and w.get("file") and ":" in str(k) and str(k).partition(":")[0] in on}
            asked = dict(sorted(sorted(asked.items()), key=lambda kw: -reader_state.saved_at(kw[1]))[:latest])
        for wkey, w in asked.items():
            media_k, sep, folder_k = str(wkey).partition(":")
            if not sep or media_k not in reader_state._READER_ALLOWED_MEDIA or not isinstance(w, dict):
                continue
            item = reader_state._work_for_read(w, media=media_k)
            item["part_title"] = reader_parts._part_label(media_k, item.get("file") or "", folder_k)
            item["bookmarks"] = [
                dict(bm, part_title=reader_parts._part_label(media_k, bm.get("file") or "", folder_k))
                for bm in item.get("bookmarks") or []
            ]
            works[wkey] = item
        return jsonify({"prefs_by_media": st["prefs"], "works": works})

    server._require_page()
    body = request.get_json(silent=True) or {}
    if not isinstance(body, dict):
        return jsonify({"error": "Invalid payload"}), 400
    if isinstance(body.get("remove"), list) or isinstance(body.get("restore"), dict):
        return reader_state._reading_works_remove_restore(body)
    media = body.get("media") or ""
    folder = body.get("folder") or ""
    if not isinstance(media, str) or not isinstance(folder, str):
        return jsonify({"error": "Invalid payload"}), 400
    media = media.strip().lower()
    if media and not reader_state._valid_prefs_media(media):
        return jsonify({"error": "Reading mode supports epub, subs, manga, custom and audio only"}), 400
    renames, folder = reader_state.audio_work_now(media, folder)
    if renames and isinstance(body.get("work"), dict):
        body["work"] = reader_state.renamed_audio_work(body["work"], renames)
    with reader_state._READER_STATE_LOCK:
        st = reader_state._read_reader_state()
        if isinstance(body.get("prefs"), dict):
            if not media:
                return jsonify({"error": "Display settings need a media"}), 400
            merged = dict(st["prefs"][media])
            merged.update(body["prefs"])
            st["prefs"][media] = reader_state._clamp_prefs(merged, media)
        work_out = placed = None
        if media in reader_state._READER_ALLOWED_MEDIA and folder and isinstance(body.get("work"), dict):
            wkey = f"{media}:{reader_state._work_folder(media, folder)}"
            if isinstance(body["work"].get("file"), str):
                if reader_state.place_comes_late(wkey, body.get("sent")):
                    return jsonify({"ok": True, "prefs": st["prefs"][media], "work": st["works"].get(wkey)})
                placed = wkey
            st["works"][wkey] = reader_state._clean_work_state(body["work"], st["works"].get(wkey), media=media)
            work_out = st["works"][wkey]
        reader_state._write_reader_state(st)
        if placed:
            reader_state.note_place_saved(placed, body.get("sent"))
    return jsonify({"ok": True, "prefs": st["prefs"][media] if media else None, "work": work_out})


@app.route("/api/reading/notes", methods=["GET", "POST", "DELETE"])
def api_reading_notes():
    if request.method == "GET":
        media = (request.args.get("media") or "").strip().lower()
        folder = request.args.get("folder") or ""
        file_filter = request.args.get("file") or ""
        if not media and not folder:
            # Every work's notes, for the 保存 tab
            reader_state.carry_running_names()
            with reader_state._READER_NOTES_LOCK:
                doc = reader_state._read_reader_notes()
            works = {}
            for k, v in doc["works"].items():
                if not isinstance(v, list) or not v or ":" not in k:
                    continue
                media_k, folder_k = k.split(":", 1)
                # A note saved without its part's name gets it, so no file path shows in its place
                works[k] = [n if n.get("part_title") else dict(n, part_title=reader_parts._part_label(media_k, n.get("file") or "", folder_k))
                            for n in reader_state._sorted_work_notes(v, k)]
            return jsonify({"works": works})
        if media not in reader_state._READER_ALLOWED_MEDIA:
            return jsonify({"error": "Reading mode supports epub, subs, manga, custom and audio only"}), 400
        if not folder:
            return jsonify({"error": "Missing folder"}), 400
        renames, folder = reader_state.audio_work_now(media, folder)
        file_filter = reader_state.renamed_audio_key(file_filter, renames) if renames else file_filter
        with reader_state._READER_NOTES_LOCK:
            doc = reader_state._read_reader_notes()
            items = list(doc["works"].get(f"{media}:{reader_state._work_folder(media, folder)}") or [])
        if file_filter:
            items = [n for n in items if n.get("file") == file_filter]
        return jsonify({"notes": reader_state._sorted_work_notes(items, f"{media}:")})

    server._require_page()
    body = request.get_json(silent=True) or {}
    if not isinstance(body, dict):
        return jsonify({"error": "Invalid payload"}), 400
    media = body.get("media") or request.args.get("media") or ""
    folder = body.get("folder") or request.args.get("folder") or ""
    if not isinstance(media, str) or media.strip().lower() not in reader_state._READER_ALLOWED_MEDIA:
        return jsonify({"error": "Reading mode supports epub, subs, manga, custom and audio only"}), 400
    media = media.strip().lower()
    if not isinstance(folder, str) or not folder:
        return jsonify({"error": "Missing folder"}), 400
    renames, folder = reader_state.audio_work_now(media, folder)
    wkey = f"{media}:{reader_state._work_folder(media, folder)}"

    if request.method == "DELETE":
        nid = body.get("id") or request.args.get("id") or ""
        if not isinstance(nid, str) or not nid:
            return jsonify({"error": "Missing note id"}), 400
        with reader_state._READER_NOTES_LOCK:
            doc = reader_state._read_reader_notes()
            cur = list(doc["works"].get(wkey) or [])
            nxt = [n for n in cur if n.get("id") != nid]
            if nxt:
                doc["works"][wkey] = nxt
            else:
                doc["works"].pop(wkey, None)
            reader_state._write_reader_notes(doc)
        return jsonify({"ok": True, "notes": reader_state._sorted_work_notes(nxt, wkey)})

    note_raw = body.get("note") if isinstance(body.get("note"), dict) else body
    note_raw = reader_state._rekey(note_raw, renames) if renames else note_raw
    nid = note_raw.get("id") if isinstance(note_raw.get("id"), str) else ""
    if reader_state.note_too_long(note_raw):
        return jsonify({"error": "note_too_long", "limit": reader_state.NOTE_MAX}), 400
    with reader_state._READER_NOTES_LOCK:
        doc = reader_state._read_reader_notes()
        cur = list(doc["works"].get(wkey) or [])
        existing_idx = next((i for i, n in enumerate(cur) if nid and n.get("id") == nid), -1)
        cleaned = reader_state._clean_note_entry(note_raw, cur[existing_idx] if existing_idx >= 0 else None)
        if cleaned is None:
            return jsonify({"error": "Note requires a file and text or a selected quote"}), 400
        if existing_idx >= 0:
            cur[existing_idx] = cleaned
        else:
            cur.append(cleaned)
        doc["works"][wkey] = cur
        reader_state._write_reader_notes(doc)
    return jsonify({"ok": True, "note": cleaned, "notes": reader_state._sorted_work_notes(cur, wkey)})


@app.route("/api/reading/export", methods=["GET"])
def api_reading_export():
    with reader_state._READER_STATE_LOCK:
        with reader_state._READER_NOTES_LOCK:
            st = reader_state._read_reader_state()
            nt = reader_state._read_reader_notes()
    state_out = {
        "prefs": st["prefs"],
        "works": {k: reader_state._work_for_read(v, media=k.split(":", 1)[0] if ":" in str(k) else None)
                  for k, v in st["works"].items() if isinstance(v, dict)},
    }
    doc = {
        "app": "aobana",
        "kind": "reader",
        "version": reader_backup._READER_EXPORT_VERSION,
        "exported_at": datetime.datetime.now(datetime.timezone.utc).isoformat().replace("+00:00", "Z"),
        "state": state_out,
        "notes": nt,
    }
    return jsonify(doc)


@app.route("/api/reading/import", methods=["POST"])
def api_reading_import():
    server._require_page()
    dry_run = (request.args.get("dry_run") or "").strip().lower() in ("1", "true", "yes")
    mode = (request.args.get("mode") or "keep_newer").strip().lower()
    if mode not in reader_backup._READER_IMPORT_MODES:
        return jsonify({"error": "bad_mode"}), 400
    if "file" in request.files:
        raw_bytes = request.files["file"].read(reader_backup._READER_IMPORT_MAX_BYTES + 1)
    else:
        cl = request.content_length
        if cl is not None and cl > reader_backup._READER_IMPORT_MAX_BYTES:
            return jsonify({"error": "too_large"}), 400
        raw_bytes = request.stream.read(reader_backup._READER_IMPORT_MAX_BYTES + 1) or b""
    parsed, err = reader_backup._validate_reader_import(raw_bytes)
    if err:
        return jsonify({"error": err}), 400
    inc_state, inc_notes = parsed
    # A backup made before an index run named an audiobook otherwise comes back under its new name
    renames = reader_state.audio_renames()
    if renames:
        reader_state._move_audio_works(inc_state.get("works") or {}, renames)
        reader_state._move_audio_notes(inc_notes.get("works") or {}, renames)
    with reader_state._READER_STATE_LOCK:
        with reader_state._READER_NOTES_LOCK:
            cur_state = reader_state._read_reader_state()
            cur_notes = reader_state._read_reader_notes()
            counts = reader_backup._diff_reader_import(cur_state, cur_notes, inc_state, inc_notes)
            if dry_run:
                return jsonify({"ok": True, "dry_run": True, "counts": counts})
            backup_dir = reader_backup._backup_reader_files()
            new_state, new_notes = reader_backup._apply_reader_import(cur_state, cur_notes, inc_state, inc_notes, mode)
            reader_state._write_reader_state(new_state)
            reader_state._write_reader_notes(new_notes)
    return jsonify({"ok": True, "mode": mode, "counts": counts, "backup": backup_dir})
