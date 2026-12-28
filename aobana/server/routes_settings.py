import os
from aobana.server.library import folder_picker
from aobana.server import launcher
from aobana.server import switches, browser_handoff
from aobana.server.library import library
from flask import jsonify, request
from aobana.server import app as server

app = server.app


@app.route("/api/library", methods=["GET"])
def api_library():
    db_subs, db_epub = server.get_db()
    data = {**library.describe(server._media_connections(db_subs, db_epub), visit=request.args.get("visit") == "1"),
            "folder_picker": folder_picker.available()}
    library.save_settings_snapshot(data)
    return jsonify(data)


def _settings_payload():
    return {**library.settings_view_data(), "folder_picker": folder_picker.available()}


@app.route("/api/library/settings", methods=["GET"])
def api_library_settings():
    data = _settings_payload()
    library.save_settings_snapshot(data)
    return jsonify(data)


@app.route("/api/library/settings-snapshot", methods=["GET"])
def api_library_settings_snapshot():
    return jsonify({"settings": library.load_settings_snapshot()})


@app.route("/api/library", methods=["POST"])
def api_library_set():
    server._require_page()
    body = request.get_json(silent=True) or {}
    if "db_dir" in body:
        error, files = library.move_databases(body.get("db_dir"))
        if error:
            return jsonify({"error": error, "files": files}), 400
        return jsonify({"ok": True, "started": True})
    if isinstance(body.get("folder"), dict):
        # One folder of a media's list; the whole lists below are for a caller that means to replace them
        one = body["folder"]
        error, moved = library.change_folder(one.get("which"), one.get("from"), one.get("to"), body.get("shown"))
        if error:
            return jsonify({"error": error, "moved": moved}), 400
        library.save_settings_snapshot(_settings_payload())
        return jsonify({"ok": True, "moved": moved})
    if "media" in body:
        error = library.set_media(body.get("media") if isinstance(body.get("media"), dict) else {})
    elif "index_workers" in body:
        error = switches.set_workers(body.get("index_workers"))
    elif "search_workers" in body:
        error = switches.set_search_workers(body.get("search_workers"))
    elif "console_shown" in body:
        error = switches.set_console_shown(body.get("console_shown"))
    elif "search_audio_only" in body:
        error = switches.set_search_audio_only(body.get("search_audio_only"))
    elif "search_own_words" in body:
        error = switches.set_search_own_words(body.get("search_own_words"))
    elif "search_forms" in body:
        error = switches.set_search_forms(body.get("search_forms"))
    elif "search_turns" in body:
        error = switches.set_search_turns(body.get("search_turns"))
    elif "line_pause" in body:
        error = switches.set_line_pause(body.get("line_pause"))
    elif "silence_scan" in body:
        error = switches.set_silence_scan(body.get("silence_scan"))
    elif "keep_awake" in body:
        error = switches.set_keep_awake(body.get("keep_awake"))
    elif "phone_browser" in body:
        error = switches.set_phone_browser(body.get("phone_browser"))
    elif "subtitle_tags" in body:
        error = switches.set_subtitle_tags(body.get("subtitle_tags"))
    elif "custom_trim" in body:
        error = switches.set_custom_trim(body.get("custom_trim"))
    elif "custom_ruby" in body:
        error = switches.set_custom_ruby(body.get("custom_ruby"))
    elif "port" in body:
        error = switches.set_port(body.get("port"))
        if not error and not os.environ.get("AOBANA_PORT"):
            browser_handoff.save_profile_handoff(int(str(body["port"]).strip()), server.PORT, body.get("profile"))
    else:
        error = library.set_folders(body.get("subs_dir"), body.get("books_dir"), body.get("manga_dir"),
                                    body.get("custom_dir"), body.get("subs_dirs"), body.get("books_dirs"),
                                    body.get("manga_dirs"), body.get("custom_dirs"), body.get("audio_dirs"),
                                    body.get("audio_media_dirs"),
                                    extra={library.KIND[m]: body.get(library.KIND[m] + "_dirs") for m in library.MEDIA_ADDED})
    if error:
        return jsonify({"error": error}), 400
    library.save_settings_snapshot(_settings_payload())
    return jsonify({"ok": True})


@app.route("/api/library/move", methods=["GET"])
def api_library_move():
    return jsonify(library.move_status())


@app.route("/api/setup", methods=["POST"])
def api_setup():
    server._require_page()
    body = request.get_json(silent=True) or {}
    media = body.get("media") if isinstance(body.get("media"), dict) else {}
    error = library.finish_setup(media, body.get("subs_dir"), body.get("books_dir"), body.get("manga_dir"),
                                 body.get("custom_dir"), body.get("audio_dir"))
    if error:
        return jsonify({"error": error}), 400
    return jsonify({"ok": True})


@app.route("/api/library/drop", methods=["POST"])
def api_library_drop():
    server._require_page()
    error, kept = library.drop_index((request.get_json(silent=True) or {}).get("which"))
    if error:
        return jsonify({"error": error}), 400
    library.save_settings_snapshot(_settings_payload())
    return jsonify({"ok": True, "kept": kept})


@app.route("/api/window/log", methods=["POST"])
def api_window_log():
    server._require_page()
    if not library.console_log():
        return jsonify({"error": "no_log_window"}), 409
    launcher.terminal_window(False)
    return jsonify({"ok": True})


@app.route("/api/profile-handoff", methods=["POST"])
def api_profile_handoff():
    server._require_page()
    body = request.get_json(silent=True) or {}
    if "items" in body:
        browser_handoff.refresh_profile_handoff(server.PORT, body["items"])
    elif "applied" in body:
        browser_handoff.drop_profile_handoff(server.PORT, body["applied"])
    elif body.get("drop"):
        browser_handoff.drop_profile_handoff(server.PORT)
    return jsonify({"ok": True})


# A browser's own settings kept on the server too (browser_handoff.BROWSER_KEPT_KEYS): items are the keys
# changed since the last send (None: removed); drop is Settings' Reset. A GET answers the copy, for a
# browser that lost its storage (index.html).
@app.route("/api/browser-settings", methods=["GET", "POST"])
def api_browser_settings():
    server._require_page()
    if request.method == "GET":
        return jsonify({"items": browser_handoff.load_browser_settings()})
    body = request.get_json(silent=True) or {}
    error = browser_handoff.drop_browser_settings() if body.get("drop") else browser_handoff.update_browser_settings(body.get("items"))
    if error:
        return jsonify({"error": error}), 400 if error == "bad" else 503
    return jsonify({"ok": True})
