import math
import sqlite3
import threading
import time
from aobana import paths
from flask import jsonify, request
from aobana.server import app as server

app = server.app


@app.route("/api/capabilities", methods=["GET"])
def api_capabilities():
    from aobana.search import known_words
    return jsonify({"version": server.VERSION, "media_sets": True, "media": list(server.MEDIA_NAMES),
                    "known_words": {"schema": known_words.ENVELOPE, "version": known_words.ENVELOPE_VERSION}})


def asked_media(args):
    value = args.get("media", "all")
    if args.get("client", "").startswith("reibun-") and value.strip().lower() in ("", "all"):
        value = ",".join(name for name in server.MEDIA_NAMES if name != "audio")
    return server.parse_media(value)


def title_media(dbs, media, q, asked, abort_flag):
    from aobana.search import engine
    from aobana.search.progress import _audio_only_search, _search_targets
    from aobana.search.result_cache import split_folder_key
    try:
        here = engine._folder_list_for(_search_targets(dbs, None, media, None, _audio_only_search(q)), abort_flag)[1]
        everywhere = engine._folder_list_for(_search_targets(dbs, None, "all"), abort_flag)[1]
    except Exception:
        if abort_flag[0]:
            raise sqlite3.OperationalError("interrupted")
        return {}
    names = {name for name, held in everywhere.items() if len(held) > 1}
    names.update(split_folder_key(f)[1] for f in asked if split_folder_key(f)[0])
    return {name: [m for m in server.MEDIA_NAMES if m in here[name]] for name in sorted(names) if name in here}


@app.route("/api/search", methods=["GET"])
def api_search():
    client_key = server._client_key()
    accepted_at = time.monotonic()
    server._keep_client(client_key)
    q = server.fold_compat(server.normalize_query(request.args.get("q", ""), request.args.get("exact") == "on"))
    sort = server.parse_sort(request.args.get("sort", "recommended"))
    folders = tuple(sorted(f for f in request.args.getlist("folder") if f))
    folder = folders[0] if len(folders) == 1 else (folders or None)
    pins = tuple(f for f in request.args.getlist("pin") if f)
    exact = request.args.get("exact") == "on"
    ruby_only = request.args.get("ruby_only") == "on"
    limit = max(0, request.args.get("limit", 500, type=int))
    offset = max(0, request.args.get("offset", 0, type=int))
    file_param = request.args.get("file", "")
    media = asked_media(request.args)
    seed = request.args.get("seed", type=int)
    learn = server._learn_param()
    if learn is None:
        return server._no_known_words()

    db_subs, db_epub = server.get_db()
    db_manga = server.get_manga_db()
    dbs = server._media_connections(db_subs, db_epub)
    away = paths.db_dir_missing()
    if away:
        # The databases' folder is not there (its drive): said as such, never as "nothing found"
        return jsonify({
            "results": [], "folder_counts": {}, "global_total": 0, "all_folders": [],
            "has_more": False, "db_dir_missing": away
        })
    if server._media_unavailable(media, dbs):
        return jsonify({
            "results": [], "folder_counts": {}, "global_total": 0, "all_folders": [],
            "has_more": False, "outside_media": list(dict.fromkeys([*folders, *pins]))
        })
    abort_flag = [False]
    search = server._search_identity(q, sort, seed, media, exact, folder, file_param, request.args.get("origin", ""), ruby_only, learn)
    mine = (search, abort_flag, dbs)
    # i+1 of the chosen titles' every sentence is a search too, with no word (engine.whole_titles)
    from aobana.search.engine import whole_titles
    whole = whole_titles(q, folders, file_param, learn)
    searches = bool(q) or whole

    with server.queries_lock:
        running = server.active_queries.get(client_key, [])
        if searches:
            server._interrupt([r for r in running if r[0] != search])
        server.active_queries[client_key] = ([r for r in running if r[0] == search] if searches else running) + [mine]

    info = {}
    try:
        results, folder_counts, global_total, all_folders, has_more = server.get_search_results(
            dbs, q, sort=sort, folder=folder, exact=exact,
            abort_flag=abort_flag, limit=limit, offset=offset, file=file_param,
            db_epub=db_epub, media=media, seed=seed, db_manga=db_manga, info=info,
            search_workers=paths.search_workers(), search_delay=paths.search_worker_delay(server.is_reading_search(q, exact)),
            search_started=accepted_at, pins=pins, ruby_only=ruby_only, learn=learn
        )
        if abort_flag[0]:
            return jsonify({"aborted": True}), 499
        shared = {} if request.args.get("client", "").startswith("reibun-") else \
            title_media(dbs, media, q, (*folders, *pins), abort_flag)
        # An empty level of a search that finds no line at all: the page says there is none and
        # tries no other level (a misspelt reading went i+1, i+2, i+3, each empty)
        level = info.get("learn")
        if level and not whole and not results and not offset and level["mode"] not in ("off", "first"):
            any_line = server.get_search_results(
                dbs, q, sort=sort, folder=folder, exact=exact, abort_flag=abort_flag, limit=1, offset=0,
                file=file_param, db_epub=db_epub, media=media, seed=seed, db_manga=db_manga, info={},
                search_workers=paths.search_workers(), search_delay=paths.search_worker_delay(server.is_reading_search(q, exact)),
                search_started=accepted_at, pins=pins, ruby_only=ruby_only, learn=""
            )[0]
            if abort_flag[0]:
                return jsonify({"aborted": True}), 499
            level["no_lines"] = not any_line
    except sqlite3.OperationalError as e:
        if abort_flag[0] or "interrupted" in str(e):
            return jsonify({"aborted": True}), 499
        raise
    except server.StaleVocabulary:
        return server._no_known_words()
    finally:
        with server.queries_lock:
            left = [r for r in server.active_queries.get(client_key, []) if r is not mine]
            if left:
                server.active_queries[client_key] = left
            else:
                server.active_queries.pop(client_key, None)
    # A book's chapter in Media, and Media's 本文 list: each line its own audiobook says, with that
    # audio. Search and Aobana Reibun never ask for it
    if request.args.get("voice") == "1" and (file_param and media == "epub" or request.args.get("origin") == "media"):
        db_audio, db_epub = server.get_audio_db(), server.get_db()[1]
        if db_audio is not None and db_epub is not None:
            from aobana.search import audiobook
            results = [dict(r) for r in results]
            audiobook.voice_books(results, db_audio, db_epub)
    for r in results:
        r.pop("readings", None)
        r.pop("base_forms", None)

    return jsonify({
        "results": results,
        "folder_counts": folder_counts,
        "global_total": global_total,
        "all_folders": all_folders,
        "has_more": has_more,
        "scoped": bool(info.get("scoped")),
        "outside_media": info.get("outside_media", []),
        "title_media": shared,
        "reading_words": [term.word for term in server.parse_reading_terms(q, exact)[1]] if q else [],
        "reading_dropped": server.reading_fallback_words(q, exact) if q else [],
        "reading_star_inside": server.reading_star_inside(q) if q and not exact else [],
        "reading_star_reading": server.reading_star_reading(q) if q and not exact else [],
        "reading_star_alone": server.reading_star_alone(q) if q and not exact else [],
        "learn": info.get("learn"),
        "list": info.get("list"),
    })

@app.route("/api/search/counts", methods=["GET"])
def api_search_counts():
    from aobana.search.engine import folder_match_counts
    client_key = server._client_key()
    accepted_at = time.monotonic()
    server._keep_client(client_key)
    q = server.fold_compat(server.normalize_query(request.args.get("q", ""), request.args.get("exact") == "on"))
    sort = server.parse_sort(request.args.get("sort", "recommended"))
    seed = request.args.get("seed", type=int)
    media = asked_media(request.args)
    exact = request.args.get("exact") == "on"
    ruby_only = request.args.get("ruby_only") == "on"
    from aobana.search import iplusone
    if request.args.get("learn") in iplusone.LEVELS:
        return jsonify({"fallback": True})
    db_subs, db_epub = server.get_db()
    db_manga = server.get_manga_db()
    dbs = server._media_connections(db_subs, db_epub)
    if server._media_unavailable(media, dbs):
        return jsonify({"folder_counts": {}, "all_folders": [], "global_total": 0})
    abort_flag = [False]
    mine = (server._search_identity(q, sort, seed, media, exact, None, "", request.args.get("origin", ""), ruby_only,
                             server._learn_param() or ""), abort_flag, dbs)
    with server.queries_lock:
        server.active_queries.setdefault(client_key, []).append(mine)
    try:
        got = folder_match_counts(
            dbs, q, exact=exact, db_epub=db_epub, media=media,
            db_manga=db_manga, abort_flag=abort_flag,
            search_workers=paths.search_workers(), search_delay=paths.search_worker_delay(),
            search_started=accepted_at, sort=sort)
        shared = title_media(dbs, media, q, request.args.getlist("pin"), abort_flag)
        if abort_flag[0]:
            return jsonify({"aborted": True}), 499
    except sqlite3.OperationalError as e:
        if abort_flag[0] or "interrupted" in str(e):
            return jsonify({"aborted": True}), 499
        raise
    finally:
        with server.queries_lock:
            left = [r for r in server.active_queries.get(client_key, []) if r is not mine]
            if left:
                server.active_queries[client_key] = left
            else:
                server.active_queries.pop(client_key, None)
    if got is None:
        return jsonify({"fallback": True})
    counts, order, total = got
    return jsonify({"folder_counts": counts, "all_folders": order, "global_total": total, "title_media": shared})


@app.route("/api/search/progress", methods=["GET"])
def api_search_progress():
    from aobana.search.engine import search_progress
    client_key = server._client_key()
    server._keep_client(client_key)
    db_subs, db_epub = server.get_db()
    db_manga = server.get_manga_db()
    q = server.fold_compat(server.normalize_query(request.args.get("q", ""), request.args.get("exact") == "on"))
    sort = server.parse_sort(request.args.get("sort", "recommended"))
    seed = request.args.get("seed", type=int)
    media = asked_media(request.args)
    exact = request.args.get("exact") == "on"
    ruby_only = request.args.get("ruby_only") == "on"
    folders = tuple(sorted(f for f in request.args.getlist("folder") if f))
    folder = folders[0] if len(folders) == 1 else (folders or None)
    file_param = request.args.get("file", "")
    abort_flag = [False]
    learn = server._learn_param() or ""
    mine = (server._search_identity(q, sort, seed, media, exact, folder, file_param, request.args.get("origin", ""), ruby_only,
                             learn), abort_flag, server._media_connections(db_subs, db_epub))
    with server.queries_lock:
        server.active_queries.setdefault(client_key, []).append(mine)
    try:
        return jsonify(search_progress(
            server._media_connections(db_subs, db_epub), db_epub, q, sort=sort, seed=seed, media=media, exact=exact,
            folder=folder, file=file_param or None, db_manga=db_manga,
            status_only=request.args.get("status") == "1", abort_flag=abort_flag,
            ruby_only=ruby_only, learn=learn))
    except sqlite3.OperationalError as e:
        if "interrupted" in str(e):
            return jsonify({"running": False, "aborted": True})
        raise
    finally:
        with server.queries_lock:
            left = [r for r in server.active_queries.get(client_key, []) if r is not mine]
            if left:
                server.active_queries[client_key] = left
            else:
                server.active_queries.pop(client_key, None)


CANCEL_GRACE_MAX = 60


@app.route("/api/search/cancel", methods=["POST"])
def api_search_cancel():
    server._require_page()
    client_key = server._client_key()
    body = request.get_json(silent=True) or {}
    try:
        grace = float(body.get("grace", 0))
    except (TypeError, ValueError):
        grace = 0
    # NaN passes min and max unchanged and no timer can wait it: it cancels at once
    grace = 0 if math.isnan(grace) else min(max(grace, 0), CANCEL_GRACE_MAX)
    if not grace:
        server._cancel_client(client_key)
        return jsonify({"ok": True})
    timer = threading.Timer(grace, server._cancel_client, args=(client_key,))
    timer.daemon = True
    with server.queries_lock:
        old = server.pending_cancels.pop(client_key, None)
        server.pending_cancels[client_key] = timer
    if old is not None:
        old.cancel()
    timer.start()
    return jsonify({"ok": True, "grace": grace})
