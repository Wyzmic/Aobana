import os
import sqlite3
import stat
from aobana import paths
from aobana.media import ANALYSED as MEDIA_ANALYSED, BASE as MEDIA_BASE, CODED as MEDIA_CODED
from aobana.server.library import folder_picker
from aobana.search import coverage
from aobana.search import known_words
from aobana.server.library import library, open_folder
from flask import jsonify, request
from aobana.server import app as server

app = server.app


@app.route("/api/library/figures", methods=["GET"])
def api_library_figures():
    return jsonify(library.figures())


@app.route("/api/activity", methods=["GET"])
def api_activity():
    from aobana.search import pairing
    return jsonify({**library.activity(), "match": bool(pairing.status()["running"])})


@app.route("/api/activity/dismiss", methods=["POST"])
def api_activity_dismiss():
    server._require_page()
    body = request.get_json(silent=True) or {}
    if body.get("kind") == "coverage":
        coverage.dismiss(body.get("id"))
    else:
        library.dismiss_notice(body.get("id"))
    return jsonify({"ok": True})


def _outdated(conn, media):
    if conn is not None:
        try:
            conn.execute("SELECT count(*) FROM sources").fetchone()
        except sqlite3.OperationalError as error:
            if server.index_busy(error):
                raise
    try:
        return server.outdated_sources(conn, media, strict=True)
    except sqlite3.OperationalError as error:
        if server.index_busy(error):
            raise
        return None
    except Exception:
        return None


def _db_stat(path):
    # One stat per file: an index run may set a database aside between two calls
    try:
        st = os.stat(path)
    except OSError:
        return None
    return st if stat.S_ISREG(st.st_mode) else None


@app.route("/api/library/outdated", methods=["GET"])
def api_library_outdated():
    db_subs, db_epub = server.get_db()
    db_manga = server.get_manga_db()
    needs = library.table_needs()
    dbs = tuple(paths.media_db(m) for m in MEDIA_CODED)
    stats = [s for s in (_db_stat(p) for p in dbs) if s is not None]
    has_database = any(s.st_size > 0 for s in stats)
    # When the databases last changed: the page finds the favourites again once after each change
    # (notices.js refreshAttention), so Saved's dot shows what an index run left behind
    stamp = str(max((s.st_mtime_ns for s in stats), default=0))
    out = {"has_database": has_database, "stamp": stamp,
                    "subs_outdated": _outdated(db_subs, "subs"),
                    "books_outdated": _outdated(db_epub, "epub"),
                    "manga_outdated": _outdated(db_manga, "manga"),
                    "custom_outdated": _outdated(server.get_custom_db(), 'custom'),
                    "audio_outdated": _outdated(server.get_audio_db(), 'audio'),
                    "audio_tables": needs.get("audio", []),
                    "subs_tables": needs.get("subs", []), "books_tables": needs.get("epub", []),
                    "manga_tables": needs.get("manga", []), "custom_tables": needs.get("custom", []),
                    "check_stale": library.check_stale(),
                    # Settings' yellow dot (notices.js refreshAttention) rides on this request, made on every tab
                    "ruby_notice": known_words.ruby_notice_due()}
    for m in MEDIA_CODED:
        # The base media are named above; any other coded medium gets the same two keys
        if m not in MEDIA_BASE:
            out[f"{m}_outdated"] = _outdated(server.get_media_db(m), m)
            out[f"{m}_tables"] = needs.get(m, [])
    return jsonify(out)


@app.route("/api/library/open", methods=["POST"])
def api_library_open():
    server._require_page()
    which = (request.get_json(silent=True) or {}).get("which")
    error = open_folder.open_folder(which, (request.get_json(silent=True) or {}).get('index', 0))
    if error:
        return jsonify({"error": error}), 400
    return jsonify({"ok": True})


@app.route("/api/reveal", methods=["POST"])
def api_reveal():
    server._require_page()
    if server.ON_PHONE:
        return jsonify({"error": "phone"}), 400
    body = request.get_json(silent=True) or {}
    if body.get("check") or "check_folder" in body:
        folder = "check_folder" in body
        error = open_folder.reveal_check(str(body.get("media") or ""), str(body["check_folder"] if folder else body["check"]), folder)
        return (jsonify({"error": error}), 400) if error else jsonify({"ok": True})
    db_subs, db_epub = server.get_db()
    error = open_folder.reveal(str(body.get("media") or ""), str(body.get("folder") or ""),
                           str(body.get("file") or ""), server._media_connections(db_subs, db_epub))
    if error:
        return jsonify({"error": error}), 400
    return jsonify({"ok": True})


@app.route("/api/library/pick", methods=["POST"])
def api_library_pick():
    server._require_page()
    body = request.get_json(silent=True) or {}
    start = {"subs": paths.subs_dir, "books": paths.books_dir, "manga": paths.manga_dir, "custom": paths.custom_dir,
             "audio": paths.audio_dir, "data": paths.db_dir}.get(body.get("which") if isinstance(body.get("which"), str) else None)
    try:
        which, index = body.get('which'), body.get('index', 0)
        if isinstance(which, str) and which in paths.MEDIA_KINDS + ('audio_media',) and type(index) is int:
            roots = paths.audio_media_roots() if which == 'audio_media' else paths.media_roots(which)
            start = roots[index] if 0 <= index < len(roots) else None
        else:
            start = start() if start else None
    except Exception:
        start = None
    status, path = folder_picker.pick(start, str(body.get("title") or "")[:200])
    return jsonify({"status": status, "path": path})


@app.route("/api/library/check-asked", methods=["POST"])
def api_library_check_asked():
    server._require_page()
    library.mark_check_asked()
    return jsonify({"ok": True})


@app.route("/api/library/findings-asked", methods=["POST"])
def api_library_findings_asked():
    server._require_page()
    key = (request.get_json(silent=True) or {}).get("key")
    if not isinstance(key, str) or not key:
        return jsonify({"error": "no key"}), 400
    library.mark_findings_asked(key)
    return jsonify({"ok": True})


@app.route("/api/library/analyse", methods=["POST"])
def api_library_analyse():
    server._require_page()
    only = (request.get_json(silent=True) or {}).get("only")
    started = library.start_analysis(only)
    return jsonify({"started": started, "db_dir_missing": paths.db_dir_missing(), "coverage": coverage.running(), **library.analysis_status()})


@app.route("/api/library/analyse/stop", methods=["POST"])
def api_library_analyse_stop():
    server._require_page()
    return jsonify({"stopping": library.stop_analysis(), **library.analysis_status()})


def _media_on():
    asked = request.args.get("media")
    kinds = MEDIA_ANALYSED
    return kinds if asked is None else tuple(m for m in asked.split(",") if m in kinds)


@app.route("/api/library/analysis", methods=["GET"])
def api_library_analysis():
    status = library.analysis_status()
    if request.args.get("status"):
        return jsonify({"status": status, "has_report": library.has_report(),
                        "check_asked": library.check_asked()})
    # While a check runs the last finished one is still answered, once per page load: a refresh
    # kept only the progress bar, the results and the left-out files gone. The
    # polls above ask for the status alone.
    try:
        summary = library.analysis_summary(_media_on())
    except RuntimeError as error:
        return jsonify({"status": status, "error": str(error)})
    report = summary["report"]
    roots = {m: paths.roots_value(m) for m in MEDIA_ANALYSED}
    valid = bool(report) and all(paths.same_roots(roots.get(media), root)
                                for media,root in report.get('roots',{}).items())
    return jsonify({"status": status, "report": report, "filtered": summary["filtered"],
                    "view": summary["view"], "current_roots": roots,
                    "data_dir":paths.db_dir(), "backups_dir": paths.backups_dir('encoding'),
                    "selection_valid":valid, "results_old": library.results_old(report), "findings_asked": library.findings_asked(),
                    "audiobooks": library.audiobook_move_state()})


@app.route("/api/library/analysis/page", methods=["GET"])
def api_library_analysis_page():
    try:
        start = max(0, int(request.args.get("offset", 0)))
        size = min(200, max(1, int(request.args.get("limit", 200))))
    except ValueError:
        return jsonify({"error": "bad_offset"}), 400
    rows = library.analysis_page(str(request.args.get("section") or ""), start, _media_on(),
                                 str(request.args.get("view") or ""), size=size)
    return jsonify({"stale": True} if rows is None else {"rows": rows})


@app.route("/api/library/analysis/folders", methods=["GET"])
def api_library_analysis_folders():
    folders = library.analysis_folders(str(request.args.get("section") or ""), _media_on(),
                                       str(request.args.get("view") or ""))
    return jsonify({"stale": True} if folders is None else {"folders": folders})


@app.route("/api/library/analysis/keys", methods=["GET"])
def api_library_analysis_keys():
    keys = library.analysis_keys(str(request.args.get("section") or ""), _media_on(),
                                 str(request.args.get("view") or ""))
    return jsonify({"stale": True} if keys is None else {"keys": keys})


@app.route("/api/library/filter", methods=["POST"])
def api_library_filter():
    server._require_page()
    body = request.get_json(silent=True) or {}
    ids = body.get("ids") or []
    try:
        ids = {int(i) for i in ids}
    except (TypeError, ValueError):
        return jsonify({"error": "bad_ids"}), 400
    choices = body.get('choices') or []
    # Before save_choices marks the Library as busy: a value it cannot count left that mark on until a restart
    if not isinstance(choices, list):
        return jsonify({"error": "bad_value"}), 400
    error, result = library.save_choices(ids, body.get('generation'), choices)
    if error:
        return jsonify({"error": error}), 400
    return jsonify({"ok": True, **result})


@app.route('/api/library/filter/progress')
def api_library_filter_progress():
    return jsonify(library.save_progress())


@app.route('/api/library/repair', methods=['POST'])
def api_subtitle_repair():
    server._require_page()
    body = request.get_json(silent=True) or {}
    try:
        header = library.check_view()
    except RuntimeError as error:
        return jsonify({'error':str(error)}), 400
    report = (header or {}).get('report')
    if not report or report.get('generation') != body.get('generation'):
        return jsonify({'error':'stale_report'}), 400
    try:
        pending = library.save_subtitle_refresh(dict(report['repair_meta'], items=library.view_section_rows(header, 'repair-doc')))
    except (ValueError, OSError, KeyError, RuntimeError) as error:
        return jsonify({'error':str(error)}), 400
    return jsonify({'saved':pending,'started':False})


@app.route('/api/library/encoding-repair', methods=['POST'])
def api_encoding_repair():
    server._require_page()
    body = request.get_json(silent=True) or {}
    try:
        header = library.check_view()
    except RuntimeError as error:
        return jsonify({'error':str(error)}),400
    report = (header or {}).get('report')
    if not report or report.get('generation') != body.get('generation'):
        return jsonify({'error':'stale_report'}),400
    try:
        started = library.start_encoding_repair(dict(report, items=library.view_section_rows(header, 'find:subs:encoding')))
    except (ValueError,OSError,RuntimeError) as error:
        return jsonify({'error':str(error)}),400
    return jsonify({'started':started, 'status':library.analysis_status()})


def _audiobook_rows(body):
    try:
        header = library.check_view()
    except RuntimeError as error:
        return str(error), None, None
    report = (header or {}).get('report')
    if not report or report.get('generation') != body.get('generation'):
        return 'stale_report', None, None
    return None, report, library.view_section_rows(header, 'find:subs:audiobook')


@app.route('/api/library/audiobooks/move', methods=['POST'])
def api_library_audiobooks_move():
    server._require_page()
    error, report, rows = _audiobook_rows(request.get_json(silent=True) or {})
    if not error:
        error, result = library.move_to_audiobooks(dict(report, items=rows))
    if error:
        return jsonify({'error': error}), 400
    return jsonify({'ok': True, **result, 'state': library.audiobook_move_state()})


@app.route('/api/library/audiobooks/move-back', methods=['POST'])
def api_library_audiobooks_move_back():
    server._require_page()
    error, result = library.move_audiobooks_back()
    if error:
        return jsonify({'error': error}), 400
    return jsonify({'ok': True, **result, 'state': library.audiobook_move_state()})


@app.route('/api/library/audiobooks/keep', methods=['POST'])
def api_library_audiobooks_keep():
    server._require_page()
    error, report, rows = _audiobook_rows(request.get_json(silent=True) or {})
    if not error:
        error, result = library.keep_audiobooks_as_shows([row['name'] for row in rows])
    if error:
        return jsonify({'error': error}), 400
    return jsonify({'ok': True, **result})


@app.route("/api/library/unfilter", methods=["POST"])
def api_library_unfilter():
    server._require_page()
    entries = (request.get_json(silent=True) or {}).get("entries") or []
    try:
        entries = [(str(e["media"]), str(e["name"])) for e in entries]
    except (TypeError, KeyError):
        return jsonify({"error": "bad_entries"}), 400
    error, n = library.unfilter(entries)
    if error:
        return jsonify({"error": error}), 400
    return jsonify({"ok": True, "unfiltered": n})


@app.route("/api/library/keep-left-out", methods=["POST"])
def api_library_keep_left_out():
    server._require_page()
    entries = (request.get_json(silent=True) or {}).get("entries") or []
    try:
        entries = [(str(e["media"]), str(e["name"])) for e in entries]
    except (TypeError, KeyError):
        return jsonify({"error": "bad_entries"}), 400
    error, n = library.keep_left_out(entries)
    if error:
        return jsonify({"error": error}), 400
    return jsonify({"ok": True, "kept": n})


@app.route("/api/library/estimate", methods=["GET"])
def api_library_estimate():
    return jsonify(library.estimate(request.args.get("only")))


@app.route("/api/index", methods=["POST"])
def api_index_start():
    server._require_page()
    body = request.get_json(silent=True) or {}
    only = body.get("only")
    if isinstance(only, list):
        if not only or any(not isinstance(st, str) or st not in MEDIA_CODED for st in only):
            return jsonify({"error": "Invalid media selection."}), 400
    elif only not in MEDIA_CODED:
        only = None
    started = library.start_indexing(only, bool(body.get("outdated")),
                                     tables=bool(body.get("tables")), allow_removal=bool(body.get("allow_removal")))
    return jsonify({**library.index_status(), "started": started is True, "nothing": started in ("nothing", "missing"),
                    "folder_missing": started == "missing",
                    "db_dir_missing": paths.db_dir_missing() if started == "db_missing" else None,
                    "coverage": coverage.running()})


@app.route("/api/index/stop", methods=["POST"])
def api_index_stop():
    server._require_page()
    return jsonify({"stopping": library.stop_indexing(), **library.index_status()})


@app.route("/api/index/status", methods=["GET"])
def api_index_status():
    since = request.args.get("since", "")
    return jsonify({**library.index_status(int(since) if since.isascii() and since.isdigit() else None, request.args.get("run")),
                    "db_dir_missing": paths.db_dir_missing()})


# Which audiobook reads which book (search/pairing.py): the Overview's 書籍の音声 card
def _pair_dbs():
    return server.get_audio_db(), server.get_db()[1]


@app.route("/api/library/pairs", methods=["GET"])
def api_library_pairs():
    from aobana.search import pairing
    audio, epub = _pair_dbs()
    return jsonify(pairing.summary(audio, epub, library.busy_reason))


@app.route("/api/library/pairs/run", methods=["POST"])
def api_library_pairs_run():
    from aobana.search import pairing
    server._require_page()
    reason = pairing.start(library.busy_reason)
    if reason:
        return jsonify({"error": reason, **pairing.status()}), 409
    return jsonify({"started": True, **pairing.status()})


@app.route("/api/library/pairs/stop", methods=["POST"])
def api_library_pairs_stop():
    from aobana.search import pairing
    server._require_page()
    pairing.stop()
    return jsonify(pairing.status())
