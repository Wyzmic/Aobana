import math
import os
import sys
import re
import sqlite3
import threading
import time
import uuid

# in UTF-8: open's own default on Windows is the ANSI code page (cp932), where a character it lacks
# (a name or query with ā, ♡, 😀) raised UnicodeEncodeError and failed the request
if sys.stdout is None:
    sys.stdout = open(os.devnull, 'w', encoding='utf-8')
if sys.stderr is None:
    sys.stderr = open(os.devnull, 'w', encoding='utf-8')

from aobana import paths
if __name__ == '__main__':
    paths.start_companions()
if __name__ in ('__main__', '__mp_main__') and getattr(sys.modules.get(__name__), '__dict__', None) is globals():
    sys.modules.setdefault('aobana.server.app', sys.modules[__name__])
from flask.json.provider import DefaultJSONProvider
from flask import Flask, render_template, make_response, request, jsonify, g, abort
from aobana.search.engine import get_search_results, folder_prefix_where, is_reading_search, fts_phrase
from aobana.search.furigana import warm_ruby_lexicon
from aobana.search.reading import parse_reading_terms, reading_fallback_words, reading_star_alone, reading_star_inside, reading_star_reading
from aobana.search.titles import format_book_title, get_formatted_title
from aobana.search import furigana, result_cache
from aobana.search.iplusone import StaleVocabulary
from aobana.server import browser_handoff
from aobana.server.library import library
from aobana.server.library import folder_picker
from aobana.media import EXTRA as _MEDIA_EXTRA, boot as media_lists
from aobana.utils import fold_compat, normalize_query, index_busy, media_wanted, outdated_sources, parse_media, RUBY_RE, BOOK_RUBY_RE, MEDIA_NAMES, MEDIA_TABLES

app = Flask(__name__, template_folder='.', static_folder=os.path.join(paths.BASE_DIR, 'static'))


def _hide_static_from_gallery():
    static = os.path.realpath(app.static_folder)
    if not static.startswith(('/storage/', '/sdcard/')):
        return
    try:
        open(os.path.join(static, '.nomedia'), 'a').close()
    except OSError:
        pass


_hide_static_from_gallery()
app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 365 * 24 * 3600


class _Utf8Json(DefaultJSONProvider):
    ensure_ascii = False

    def dumps(self, obj, **kwargs):
        text = super().dumps(obj, **kwargs)
        try:
            text.encode("utf-8")
        except UnicodeEncodeError:
            return super().dumps(obj, **dict(kwargs, ensure_ascii=True))
        return text


app.json = _Utf8Json(app)


def _asset_version():
    import hashlib
    h = hashlib.sha1()
    root = os.path.join(paths.BASE_DIR, "static")
    for d, dirs, names in os.walk(root):
        dirs[:] = sorted(x for x in dirs if d != root or x not in ("fonts", "icons"))
        for n in sorted(names):
            st = os.stat(os.path.join(d, n))
            h.update(f"{n}:{st.st_size}:{st.st_mtime_ns};".encode())
    return h.hexdigest()[:10]


def _font_version():
    st = os.stat(os.path.join(paths.BASE_DIR, "static", "fonts", "NotoSansJP.ttf"))
    return f"{st.st_size}-{st.st_mtime_ns // 10**9}"


ASSET_V = _asset_version()
FONT_V = _font_version()


def _asset_v():
    return _asset_version() if DEBUG else ASSET_V


@app.route("/favicon.ico")
def favicon():
    return app.send_static_file("aobana.svg")


@app.route("/sw.js")
def service_worker():
    resp = app.send_static_file("sw.js")
    resp.headers["Cache-Control"] = "no-cache"
    return resp

BOOT_ID = os.environ.setdefault("AOBANA_BOOT_ID", uuid.uuid4().hex)

VERSION = "3.5"
RELEASES_URL = "https://github.com/Wyzmic/Aobana/releases/latest"
RELEASES_API = "https://api.github.com/repos/Wyzmic/Aobana/releases"
LATEST_API = f"{RELEASES_API}/latest"
update_info = {"checked": False, "latest": None, "release": None, "page_waiting": 0.0, "page_shown": 0.0}
TERMUX = os.environ.get("AOBANA_TERMUX") == "1"
SELF_UPDATE = TERMUX and os.environ.get("AOBANA_UPDATER") == "1"
ON_PHONE = TERMUX or bool(os.environ.get("TERMUX_VERSION"))
TERMUX_INSTALL = "curl -fsSL https://raw.githubusercontent.com/Wyzmic/Aobana/main/termux/install.sh | bash"


def version_tuple(v):
    return tuple(int(n) for n in re.findall(r"\d+", v or ""))


def check_for_update():
    try:
        import json
        import urllib.request
        req = urllib.request.Request(LATEST_API, headers={
            "Accept": "application/vnd.github+json", "User-Agent": f"Aobana/{VERSION}"})
        with urllib.request.urlopen(req, timeout=8) as resp:
            release = json.load(resp)
        tag = str(release.get("tag_name") or "")
        update_info["latest"] = tag.lstrip("vV") or None
        update_info["release"] = release
    except Exception:
        pass
    finally:
        update_info["checked"] = True


from aobana.search.media_tab import warm_media_library_at_start
from aobana.search import foreground


def start_background():
    from aobana.server import keep_awake
    # Before anything reads a database: a write cut off last time is undone first (library._roll_back_cut_write)
    library.roll_back_cut_writes()
    targets = [check_for_update, warm_ruby_lexicon, warm_media_library_at_start, library.move_encoding_backups,
               result_cache.remove_disk_cache, keep_awake.clear_left, library.carry_kept_audio_names]
    if os.environ.get("AOBANA_CLIENT") == "reibun":
        update_info["checked"] = True
        targets = [warm_ruby_lexicon]
    # The ones that compute wait while a page is being answered: a search asked as the server comes up
    # goes first, and does for itself what it needs of them
    for target in targets:
        threading.Thread(target=target, daemon=True).start()

def mapped_bytes(path, size):
    return 0 if paths.on_removable_drive(path) else size


def get_db():
    media = paths.media_state() if 'db_subs' not in g or 'db_epub' not in g else None
    if 'db_subs' not in g:
        subs_path = paths.subs_db()
        g.db_subs = paths.open_index(subs_path, MEDIA_TABLES["subs"]) if media["subs"] else None
        if g.db_subs is not None:
            g.db_subs.row_factory = sqlite3.Row
            g.db_subs.execute(f"PRAGMA mmap_size = {mapped_bytes(subs_path, 2147483648)};")

    if 'db_epub' not in g:
        epub_path = paths.epub_db()
        g.db_epub = paths.open_index(epub_path, MEDIA_TABLES["epub"]) if media["books"] else None
        if g.db_epub is not None:
            g.db_epub.row_factory = sqlite3.Row
            g.db_epub.execute(f"PRAGMA mmap_size = {mapped_bytes(epub_path, 536870912)};")

    return g.db_subs, g.db_epub


def get_manga_db():
    if 'db_manga' not in g:
        path = paths.manga_db()
        g.db_manga = paths.open_index(path, MEDIA_TABLES["manga"]) if paths.media_enabled("manga") else None
        if g.db_manga is not None:
            g.db_manga.row_factory = sqlite3.Row
    return g.db_manga


def get_custom_db():
    if 'db_custom' not in g:
        path = paths.custom_db()
        g.db_custom = paths.open_index(path, MEDIA_TABLES["custom"]) if paths.media_enabled('custom') else None
        if g.db_custom is not None:
            g.db_custom.row_factory = sqlite3.Row
    return g.db_custom

def get_audio_db():
    if 'db_audio' not in g:
        path = paths.audio_db()
        g.db_audio = paths.open_index(path, MEDIA_TABLES["audio"]) if paths.media_enabled('audio') else None
        if g.db_audio is not None:
            g.db_audio.row_factory = sqlite3.Row
    return g.db_audio


def get_media_db(media):
    if media in ('subs', 'epub'):
        return get_db()[media == 'epub']
    own = {'manga': get_manga_db, 'custom': get_custom_db, 'audio': get_audio_db}.get(media)
    if own is not None:
        return own()
    key = f'db_{media}'
    if key not in g:
        conn = paths.open_index(paths.media_db(media), MEDIA_TABLES[media]) if paths.media_enabled(media) else None
        if conn is not None:
            conn.row_factory = sqlite3.Row
        setattr(g, key, conn)
    return g.get(key)


# The media the registry adds: their connections are opened by get_media_db and closed with the five
_ADDED_MEDIA = tuple(x["name"] for x in _MEDIA_EXTRA)


@app.teardown_appcontext
def close_db(error):
    for name in ('db_subs', 'db_epub', 'db_manga', 'db_custom', 'db_audio') + tuple(f'db_{m}' for m in _ADDED_MEDIA):
        conn = g.pop(name, None)
        if conn is not None:
            conn.close()


@app.teardown_request
def release_thread_resources(error):
    furigana.release_thread_resources()

active_queries = {}
queries_lock = threading.Lock()
pending_cancels = {}


def _client_key():
    token = request.args.get("client", "")
    return f"client:{token}" if token else f"ip:{request.remote_addr}"


def _learn_param():
    from aobana.search import iplusone
    return iplusone.learn_token(request.args.get("learn", "off"))


def _no_known_words():
    return jsonify({"error": "known_words_unavailable"}), 409


def _search_identity(q, sort, seed, media, exact, folder, file_param, origin="", ruby_only=False, learn=""):
    from aobana.search.custom import audio_only
    media_content = origin == "media"
    return (q, sort, seed if sort == "random" else None, media, exact,
            None if q and not media_content else folder, file_param, media_content, ruby_only, learn, audio_only())


def _interrupt(entries):
    for _, flag, conns in entries:
        flag[0] = True
        for conn in conns.values():
            if conn is not None:
                try:
                    conn.interrupt()
                except Exception:
                    pass


def _cancel_client(client_key):
    with queries_lock:
        pending_cancels.pop(client_key, None)
        running = list(active_queries.get(client_key, []))
    _interrupt(running)


def _keep_client(client_key):
    with queries_lock:
        timer = pending_cancels.pop(client_key, None)
    if timer is not None:
        timer.cancel()


def _interrupt_all_searches(wait=5.0):
    with queries_lock:
        running = [r for rs in active_queries.values() for r in rs]
    _interrupt(running)
    end = time.monotonic() + wait
    while time.monotonic() < end:
        with queries_lock:
            if not active_queries:
                return
        time.sleep(0.05)


library.register_release(_interrupt_all_searches)

@app.route("/", methods=["GET"])
def index():
    q = request.args.get("q", "")
    sort = parse_sort(request.args.get("sort", "recommended"))
    exact = request.args.get("exact", "")
    media = request.args.get("media", "all")
    # The kept copy goes only to a browser whose cookie does not say it has its own (index.html)
    has_own = request.cookies.get(f"aobana_kept_{PORT}") == "1"
    resp = make_response(render_template("index.html", q=q, sort=sort, exact=exact, media=media,
                                         boot=BOOT_ID, asset_v=_asset_v(), font_v=FONT_V,
                                         version=VERSION,
                                         handoff=browser_handoff.load_profile_handoff(PORT),
                                         handoff_pending=browser_handoff.handoff_pending_from(PORT),
                                         kept_keys=list(browser_handoff.BROWSER_KEPT_KEYS),
                                         kept_copy=None if has_own else browser_handoff.load_browser_settings(),
                                         kept_copy_exists=browser_handoff.has_browser_settings(),
                                         media_boot=_media_boot(), termux=ON_PHONE,
                                         known_words=_known_words_boot()))
    resp.headers["Cache-Control"] = "no-store"
    return resp

def _known_words_boot():
    try:
        from aobana.search import known_words
        return known_words.status()
    except Exception:
        return {"available": False, "sources": []}


def _media_boot():
    setup = paths.setup_needed()
    return {"on": paths.media_state(), "setup": setup, "media": media_lists(),
            "defaults": {k: paths.default_media_folder(k) for k in paths.MEDIA_KINDS},
            "folders": {k: next(iter(paths.media_roots(k)), None) for k in paths.MEDIA_KINDS},
            "picker": folder_picker.available(), "check_asked": library.check_asked(),
            "subtitle_tags": paths.subtitle_tags(), "search_audio_only": paths.search_audio_only(),
            "search_own_words": paths.search_own_words(),
            "search_forms": paths.search_forms(),
            "search_turns": paths.search_turns(),
            "subtitle_tag_mode": paths.subtitle_tag_mode(),
            "line_pause": paths.line_pause(),
            "ffmpeg": paths.ffmpeg_path() is not None}


def _media_connections(db_subs, db_epub):
    return {"subs": db_subs, "epub": db_epub, "manga": get_manga_db(), "custom": get_custom_db(),
            "audio": get_audio_db(), **{m: get_media_db(m) for m in _ADDED_MEDIA}}


def _media_unavailable(media, dbs, db_epub=None, db_manga=None):
    if media == "all":
        return False
    from aobana.utils import media_connections
    dbs = media_connections(dbs, db_epub, db_manga)
    wanted = media_wanted(media)
    return bool(wanted) and all(dbs.get(m) is None for m in wanted)


SORTS = ("recommended", "random", "asc", "desc", "chrono", "chrono_desc", "easy", "hard")
_unknown_sorts = set()


def parse_sort(value):
    if value in SORTS:
        return value
    if value not in _unknown_sorts and len(_unknown_sorts) < 100:
        _unknown_sorts.add(value)
        print(f"search: unknown sort {value!r}; using recommended", file=sys.stderr)
    return "recommended"


_LOCAL_HOSTS = ("127.0.0.1", "localhost", "[::1]")


def _local_authority(value, port):
    host, sep, p = value.rpartition(":") if not value.endswith("]") else (value, "", "")
    if not sep or not host:
        host, p = value, ""
    return host.lower() in _LOCAL_HOSTS and (p == "" or p == port)


@app.before_request
def _answering():
    g.answering = True
    foreground.begin()


@app.teardown_request
def _answered(error):
    if g.pop("answering", None):
        foreground.end()


@app.before_request
def _work_page_search():
    # Set on every request, so a thread that served a work page's search never carries it into the next.
    # The ♪ is the search page's own: Aobana Reibun's requests (client=reibun-…) read every line too
    from aobana.search.custom import set_work_page_search
    set_work_page_search(request.args.get("origin") == "media" or request.args.get("client", "").startswith("reibun-"))


@app.before_request
def _check_host():
    port = str(request.environ.get("SERVER_PORT", ""))
    if not _local_authority(request.host or "", port):
        abort(400)
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        origin = request.headers.get("Origin")
        if origin is not None and not (origin.startswith("http://") and _local_authority(origin[7:], port)):
            abort(400)


# A value the page never sends answers 400 with a short JSON error here, never an HTTP 500 deeper
# in: a NUL in the address or in a query value; a whole number SQLite cannot hold, in the address,
# in a query value the routes read as one (_INT_ARGS), in a list of them (_INT_LIST_ARGS) or in a
# JSON body; a JSON body that is not an object (every route reads its keys); one nested past what
# Python reads; a number in a JSON body that is not finite (Infinity, -Infinity, NaN, or 1e309,
# which Python reads as infinity); and a text or a key in it that holds half a surrogate pair.
# A body's "prefs" keep their own rule: each bad value falls back to its default (_clamp_prefs).
_SQLITE_INT_MIN, _SQLITE_INT_MAX = -(2 ** 63), 2 ** 63 - 1
_INT_ARGS = ("rowid", "seed", "offset", "limit", "at", "before", "after", "seq", "chapter")
_INT_LIST_ARGS = ("row", "rows")


def _bad_value():
    return jsonify({"error": "bad_value"}), 400


def _sqlite_int_ok(value):
    return isinstance(value, bool) or not isinstance(value, int) or _SQLITE_INT_MIN <= value <= _SQLITE_INT_MAX


def _broken_number_in(body):
    stack = [body]
    while stack:
        value = stack.pop()
        if isinstance(value, float):
            if not math.isfinite(value):
                return True
        elif isinstance(value, int):
            if not _sqlite_int_ok(value):
                return True
        elif isinstance(value, str):
            # Half a surrogate pair is no text: it cannot be saved to a file or a database
            if not value.isascii() and any(0xD800 <= ord(ch) <= 0xDFFF for ch in value):
                return True
        elif isinstance(value, dict):
            stack.extend(v for k, v in value.items() if not (value is body and k == "prefs"))
            stack.extend(value)
        elif isinstance(value, list):
            stack.extend(value)
    return False


@app.before_request
def _refuse_broken_values():
    nul = chr(0)
    if nul in request.path or any(nul in v for _, v in request.args.items(multi=True)):
        return _bad_value()
    if not all(_sqlite_int_ok(v) for v in (request.view_args or {}).values()):
        return _bad_value()
    if not all(_sqlite_int_ok(v) for v in (request.args.get(k, type=int) for k in _INT_ARGS) if v is not None):
        return _bad_value()
    # 18 digits fit in SQLite's whole number whatever they are; int() itself refuses past 4,300
    if any(len(part) > 18 for k in _INT_LIST_ARGS for part in request.args.get(k, "").split(",")
           if part.isascii() and part.isdigit()):
        return _bad_value()
    if request.method not in ("GET", "HEAD", "OPTIONS") and request.is_json:
        try:
            body = request.get_json(silent=True)
        except RecursionError:
            return _bad_value()
        if body is not None and (not isinstance(body, dict) or _broken_number_in(body)):
            return _bad_value()


def _require_page():
    if request.headers.get("X-Aobana") != "1":
        abort(403)


@app.after_request
def _own_frame_only(response):
    # Another website cannot show a page of this server inside its own, where a click lands on what it hides
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    return response


def from_other_site():
    return request.headers.get("Sec-Fetch-Site") == "cross-site"


@app.errorhandler(sqlite3.OperationalError)
def _index_busy(error):
    if index_busy(error):
        return jsonify({"busy": True, "error": "index_busy"}), 503
    raise error


# A save another program kept from its file past the tries (paths.replace_file): the old file is
# kept, and the page says so in words (core.js apiPost), never an HTML 500
@app.errorhandler(paths.FileBusy)
def _file_busy(error):
    return jsonify({"error": "file_busy"}), 503


DEBUG = paths.debug_mode()
PORT = paths.server_port()
app.config['TEMPLATES_AUTO_RELOAD'] = DEBUG

# The routes a page asks every second or so: an answer that went well is not printed in the
# terminal, which otherwise filled with the same lines. A failure, and every other request, is.
QUIET_PATHS = frozenset(("/api/activity", "/api/search/progress", "/api/update", "/api/alive", "/api/alive/pages"))
QUIET_GETS = frozenset(("/api/library", "/api/library/figures", "/api/library/pairs", "/api/index/status"))
QUIET_EXACT_GETS = frozenset(("/api/library/analysis?status=1",))


def quiet_request(method, path, code):
    if str(code) not in ("200", "204"):
        return False
    if path.split("?", 1)[0] in QUIET_PATHS:
        return True
    return method == "GET" and (path.split("?", 1)[0] in QUIET_GETS or path in QUIET_EXACT_GETS)

from aobana.server import routes_search, routes_lines, routes_media
from aobana.server.reader import routes_reader
from aobana.server.library import routes_library
from aobana.server import routes_settings, routes_learn
from aobana.server.update import routes_update
from aobana.server import routes_audiobook
from aobana.server.export import routes_export

if __name__ == "__main__":
    from werkzeug.serving import WSGIRequestHandler

    class _QuietRequestHandler(WSGIRequestHandler):
        def log_request(self, code="-", size="-"):
            if quiet_request(self.command, self.path, code):
                return
            super().log_request(code, size)

    if os.environ.get("WERKZEUG_RUN_MAIN") != "true":
        if sys.platform == "win32":
            try:
                import ctypes
                ctypes.windll.kernel32.SetConsoleTitleW("Aobana")
            except Exception:
                pass
        print(f"Aobana - http://127.0.0.1:{PORT}/")
        print("Termux を閉じるとサーバーが止まります。 / Close Termux to stop the server." if TERMUX else
              "このウィンドウを閉じるとサーバーが止まります。 / Close this window to stop the server.")
    paths.make_source_folders()
    if not DEBUG or os.environ.get("WERKZEUG_RUN_MAIN") == "true":
        start_background()
    app.run(host='127.0.0.1', port=PORT, debug=DEBUG, request_handler=_QuietRequestHandler)
