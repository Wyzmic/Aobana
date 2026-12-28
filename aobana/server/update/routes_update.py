import os
import threading
import time
from aobana import paths
from aobana.server.update import updater
from flask import jsonify, request
from aobana.server import app as server

app = server.app


@app.route("/api/update", methods=["GET"])
def api_update():
    latest = server.update_info["latest"]
    newer = bool(latest) and server.version_tuple(latest) > server.version_tuple(server.VERSION)
    if request.args.get("waiting"):
        server.update_info["page_waiting"] = time.time()
        if request.args.get("shown"):
            server.update_info["page_shown"] = time.time()
    return jsonify({"checked": server.update_info["checked"], "current": server.VERSION, "latest": latest,
                    "newer": newer, "url": server.RELEASES_URL, "termux": server.TERMUX,
                    "self_update": server.SELF_UPDATE, "install_cmd": server.TERMUX_INSTALL,
                    "auto": bool(newer and updater.pick_asset(server.update_info["release"])),
                    "page_waiting": time.time() - server.update_info["page_waiting"] < 8,
                    "page_shown": time.time() - server.update_info["page_shown"] < 8})


UPDATE_EXIT_CODE = 75


@app.route("/api/update/apply", methods=["POST"])
def api_update_apply():
    server._require_page()
    from aobana.server.library import library
    # An update quits the app as Quit does: never in a folder move, and only once a run has stopped
    if library._STATE.get("moving"):
        return jsonify({"error": "moving"}), 409
    if not server.SELF_UPDATE:
        lang = str((request.get_json(silent=True) or {}).get("lang") or "en")
        error = updater.start(server.update_info["release"], lang, server.VERSION,
                              lambda: _leave_after_runs(0, 1.0))
        if error:
            return jsonify({"error": error}), 400
        return jsonify({"ok": True})
    _leave_after_runs(UPDATE_EXIT_CODE, 0.5)
    return jsonify({"ok": True})


def _stop_runs():
    from aobana.server.library import library
    from aobana.search import pairing
    matching = bool(pairing.status()["running"])
    if matching:
        pairing.stop()
    return bool(library.stop_indexing()) | bool(library.stop_analysis()) | matching


def _wait_runs(stopping):
    from aobana.server.library import library
    from aobana.search import pairing
    end = time.monotonic() + (QUIT_WAIT if stopping or library.busy_reason() else 0)
    while time.monotonic() < end and (library.busy_reason() or pairing.status()["running"]):
        time.sleep(0.2)


def _end_process(code):
    from aobana.utils import stop_pools
    stop_pools()
    os._exit(code)


def _leave_after_runs(code, pause):
    def leave():
        _wait_runs(_stop_runs())
        time.sleep(pause)
        _end_process(code)
    threading.Thread(target=leave, daemon=True).start()


# A space every few seconds: a tab switch is a page load, the worker ends with its page and the next
# page starts another, and Firefox for Android keeps an ended worker's request, its connection
# too, until the server writes again; it gives a server six connections, so with a space a minute
# five quick switches left the next page waiting up to a minute before it was even asked for
HOLD_BEAT = 5
_ALIVE = {"pages": set(), "visible": set(), "browser": "", "holds": 0, "quitting": False, "at": "/", "written": None,
          "start": None, "start_written": None}
_ALIVE_LOCK = threading.Lock()


def _page_address(value):
    at = str(value or "")
    if not at.startswith("/") or at.startswith("//") or len(at) > 1500:
        return None
    if any(ord(c) < 33 or ord(c) == 127 for c in at) or "'" in at or '"' in at or "\\" in at:
        return None
    return at


def _last_place():
    try:
        with open(paths.KEPT_TAB_PATH, encoding="utf-8") as f:
            at = _page_address(f.readline().rstrip("\n"))
    except (OSError, UnicodeDecodeError):
        return
    if at:
        _ALIVE["at"] = at
        _ALIVE["written"] = at + "\n"


_last_place()


def _write_note():
    text = _ALIVE["at"] + "\n"
    if _ALIVE["written"] == text and os.path.exists(paths.KEPT_TAB_PATH):
        return
    tmp = paths.KEPT_TAB_PATH + ".new"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    paths.replace_file(tmp, paths.KEPT_TAB_PATH)
    _ALIVE["written"] = text


def _sync_start_place():
    start = _ALIVE["start"]
    try:
        if start:
            if _ALIVE["start_written"] != start or not os.path.exists(paths.START_PLACE_PATH):
                tmp = paths.START_PLACE_PATH + ".new"
                with open(tmp, "w", encoding="utf-8", newline="\n") as f:
                    f.write(start + "\n")
                paths.replace_file(tmp, paths.START_PLACE_PATH)
                _ALIVE["start_written"] = start
        elif os.path.exists(paths.START_PLACE_PATH):
            os.remove(paths.START_PLACE_PATH)
            _ALIVE["start_written"] = None
    except OSError:
        pass


def _sync_kept_tab():
    if _ALIVE["quitting"]:
        return
    try:
        if _ALIVE["pages"]:
            _write_note()
        elif os.path.exists(paths.KEPT_TAB_PATH):
            os.remove(paths.KEPT_TAB_PATH)
            _ALIVE["written"] = None
    except OSError:
        pass


def _note_place(value, reading=None):
    at = _page_address(value)
    if at:
        with _ALIVE_LOCK:
            _ALIVE["at"] = at
            if not _ALIVE["quitting"]:
                _ALIVE["start"] = _page_address(reading)
                _sync_start_place()
            _sync_kept_tab()


def _add_pages(value):
    pages = {p[:40] for p in str(value or "").split(",") if p}
    with _ALIVE_LOCK:
        _ALIVE["pages"] |= pages
        _sync_kept_tab()
    server.update_info["page_waiting"] = time.time()


@app.route("/api/alive", methods=["GET", "POST"])
def api_alive():
    if server.from_other_site():
        # Another website's page is no tab of ours, and names no page to open at the next start
        return ("", 204)
    _on_screen(request.values.get("page"), request.method == "GET" and request.values.get("shown"))
    if request.method == "POST":
        if request.values.get("hidden"):
            _note_place(request.values.get("at"), request.values.get("reading"))
            return ("", 204)
        with _ALIVE_LOCK:
            _ALIVE["pages"].discard(str(request.values.get("page") or "")[:40])
            _sync_kept_tab()
        return ("", 204)
    if request.values.get("shown"):
        _note_place(request.values.get("at"), request.values.get("reading"))
    _add_pages(request.values.get("page"))
    if request.values.get("shown"):
        server.update_info["page_shown"] = time.time()
    return ("", 204, {"X-Aobana-Assets": server._asset_v(), "Cache-Control": "no-store"})


@app.route("/api/alive/pages", methods=["GET"])
def api_alive_pages():
    server._require_page()
    with _ALIVE_LOCK:
        return jsonify({"open": len(_ALIVE["pages"]), "visible": bool(_ALIVE["visible"]),
                        "browser": _ALIVE["browser"]})


def _browser_name(agent):
    for mark, name in (("Edg/", "edge"), ("Firefox/", "firefox"), ("Chrome/", "chrome"), ("Safari/", "safari")):
        if mark in agent:
            return name
    return ""


def _on_screen(value, shown):
    page = str(value or "")[:40]
    with _ALIVE_LOCK:
        if shown and page:
            _ALIVE["visible"].add(page)
            _ALIVE["browser"] = _browser_name(request.headers.get("User-Agent") or "")
        # The browser's shared worker names a tab too, just after the tab said it is on screen: that says nothing
        elif request.method == "POST":
            _ALIVE["visible"].discard(page)


@app.route("/api/alive/hold", methods=["GET"])
def api_alive_hold():
    if server.from_other_site():
        return ("", 204)
    _add_pages(request.args.get("pages"))

    def stream():
        with _ALIVE_LOCK:
            _ALIVE["holds"] += 1
        try:
            yield b" "
            while True:
                time.sleep(HOLD_BEAT)
                yield b" "
        finally:
            with _ALIVE_LOCK:
                _ALIVE["holds"] -= 1
                if not _ALIVE["holds"]:
                    _ALIVE["pages"].clear()
                    _ALIVE["visible"].clear()
                    _sync_kept_tab()
    return server.app.response_class(stream(), mimetype="text/plain",
                                     headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


QUIT_WAIT = 30


@app.route("/api/quit", methods=["POST"])
def api_quit():
    server._require_page()
    from aobana.server.library import library
    if library._STATE.get("moving"):
        return jsonify({"error": "moving"}), 409
    body = request.get_json(silent=True) or {}
    keep = body.get("keep") is True
    reading = _page_address(body.get("reading")) if isinstance(body.get("reading"), str) else None
    if reading:
        keep = True
    with _ALIVE_LOCK:
        if not keep:
            _ALIVE["at"] = "/"
        _ALIVE["start"] = reading
        _sync_start_place()
        if keep or server.ON_PHONE:
            _ALIVE["quitting"] = True
            try:
                _write_note()
            except OSError:
                pass
        else:
            _sync_kept_tab()
    stopping = _stop_runs()

    def leave():
        _wait_runs(stopping)
        time.sleep(1.0)
        from aobana.server import keep_awake
        keep_awake.release_all()
        _end_process(0)
    threading.Thread(target=leave, daemon=True).start()
    return jsonify({"ok": True, "stopping": stopping})


@app.route("/api/update/status", methods=["GET"])
def api_update_status():
    with updater._lock:
        return jsonify(dict(updater.status))


def _changelog_text():
    here = paths.BASE_DIR
    for p in (os.path.join(here, "CHANGELOG.md"), os.path.join(paths.PROJECT_DIR, "release", "public", "CHANGELOG.md")):
        if os.path.isfile(p):
            with open(p, encoding="utf-8") as f:
                return f.read()
    return None


@app.route("/api/changelog", methods=["GET"])
def api_changelog():
    return jsonify({"version": server.VERSION, "text": _changelog_text(), "url": server.RELEASES_URL})
