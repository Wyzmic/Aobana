import os
import sqlite3
import sys
from aobana import paths
from aobana.server import keep_awake
from aobana.utils import parallel_available, read_only_uri, trim_outdated, ruby_outdated
from aobana.server.library import library


usable_cpus = paths.usable_cpus
recommended_workers = paths.recommended_workers


def workers_machine():
    if paths.on_phone():
        return "phone"
    return "mac" if sys.platform == "darwin" else "desktop"


def workers_facts():
    saved = paths.load_config().get("index_workers")
    return {"cpus": usable_cpus(), "recommended": recommended_workers(), "max": usable_cpus(),
            "machine": workers_machine(),
            "saved": saved if type(saved) is int and 1 <= saved <= usable_cpus() else None,
            "effective": paths.index_workers(), "env": bool(os.environ.get("AOBANA_INDEX_WORKERS")),
            "parallel": parallel_available()}


def set_workers(value):
    def change(cfg):
        if value == "auto":
            cfg.pop("index_workers", None)
            return None
        try:
            n = int(str(value).strip())
        except (TypeError, ValueError):
            return "bad_workers"
        if not 1 <= n <= usable_cpus():
            return "bad_workers"
        cfg["index_workers"] = n
    return paths.update_config(change)


def search_workers_facts():
    cfg = paths.load_config()
    count = cfg.get("search_workers")
    cpus = paths.usable_cpus()
    rec = paths.recommended_search_workers()
    return {"cpus": cpus, "recommended": rec, "workers": paths.search_workers(),
            "machine": workers_machine(), "saved_workers": count if type(count) is int else None}


def set_search_workers(count):
    if count != "auto":
        if (not isinstance(count, (str, int)) or isinstance(count, bool)
                or not (str(count).strip().isascii() and str(count).strip().isdigit())):
            return "bad_search_workers"
        count = int(str(count).strip())
        if not 1 <= count <= paths.usable_cpus():
            return "bad_search_workers"

    def change(cfg):
        cfg.pop("search_worker_delay", None)
        if count == "auto":
            cfg.pop("search_workers", None)
        else:
            cfg["search_workers"] = count
    return paths.update_config(change)


def set_console_shown(value):
    if not isinstance(value, bool):
        return "bad_console"

    def change(cfg):
        if value:
            cfg["console"] = "shown"
        else:
            cfg.pop("console", None)
    return paths.update_config(change)


def set_phone_browser(value):
    if value != "none" and value not in paths.PHONE_BROWSERS:
        return "bad_phone_browser"

    def change(cfg):
        if value == "none":
            cfg.pop("phone_browser", None)
        else:
            cfg["phone_browser"] = value
    return paths.update_config(change)


def set_search_audio_only(value):
    if not isinstance(value, bool):
        return "bad_search_audio_only"

    def change(cfg):
        if value:
            cfg["search_audio_only"] = True
        else:
            cfg.pop("search_audio_only", None)
    err = paths.update_config(change)
    from aobana.search import custom
    custom._audio_only_at.cache_clear()
    return err


def set_search_own_words(value):
    if not isinstance(value, bool):
        return "bad_search_own_words"

    def change(cfg):
        if value:
            cfg.pop("search_own_words", None)
        else:
            cfg["search_own_words"] = False
    out = paths.update_config(change)
    # The search reads the switch once a second: the next one reads the new value
    from aobana.search import audiobook
    audiobook._own_out_at.cache_clear()
    return out


def _keep_choice(cfg, name, keys, mode, switches, one):
    saved = cfg.get(name)
    off = {key: False for key in keys if isinstance(saved, dict) and saved.get(key) is False}
    if mode == "custom" and switches:
        off = {key: False for key, on in dict(off if one else {}, **switches).items() if not on}
    keep = dict({} if mode == "standard" else {"mode": mode}, **off)
    if keep:
        cfg[name] = keep
    else:
        cfg.pop(name, None)


def set_search_forms(value):
    one = isinstance(value, dict) and isinstance(value.get("set"), dict)
    if one:
        value = dict(value["set"], mode="custom")
    if not isinstance(value, dict) or value.get("mode") not in ("standard", "custom"):
        return "bad_search_forms"
    switches = {key: value[key] for key in paths.SEARCH_FORM_SWITCHES if key in value}
    if any(not isinstance(on, bool) for on in switches.values()):
        return "bad_search_forms"

    def change(cfg):
        _keep_choice(cfg, "search_forms", paths.SEARCH_FORM_SWITCHES, value["mode"], switches, one)
    return paths.update_config(change)


def set_search_turns(value):
    from aobana.media import SHOWN
    one = isinstance(value, dict) and isinstance(value.get("set"), dict)
    if one:
        value = dict(value["set"], mode="custom")
    if not isinstance(value, dict) or value.get("mode") not in ("off", "standard", "custom"):
        return "bad_search_turns"
    media = {key: value[key] for key in SHOWN if key in value}
    if any(not isinstance(on, bool) for on in media.values()):
        return "bad_search_turns"

    def change(cfg):
        _keep_choice(cfg, "search_turns", SHOWN, value["mode"], media, one)
    return paths.update_config(change)


def set_line_pause(value):
    low, high, start = paths.LINE_PAUSE_S
    if not isinstance(value, dict) or value.get("kind") not in paths.LINE_PAUSE_KINDS:
        return "bad_line_pause"
    kind, mode, s = value["kind"], value.get("mode"), value.get("s")
    if mode is None and s is None or mode not in (None, "default", "custom"):
        return "bad_line_pause"
    if s is not None and (isinstance(s, bool) or not isinstance(s, (int, float)) or not low <= s <= high):
        return "bad_line_pause"

    def change(cfg):
        now = paths.line_pause(cfg)[kind]
        item = {"mode": mode or now["mode"], "s": now["s"] if s is None else round(float(s), 1)}
        saved = cfg.get("line_pause") if isinstance(cfg.get("line_pause"), dict) else {}
        saved = {k: v for k, v in saved.items() if k in paths.LINE_PAUSE_KINDS and k != kind}
        if item != {"mode": "default", "s": start}:
            saved[kind] = item
        if saved:
            cfg["line_pause"] = saved
        else:
            cfg.pop("line_pause", None)
    return paths.update_config(change)


def set_silence_scan(value):
    if not isinstance(value, bool):
        return "bad_silence_scan"

    def change(cfg):
        if value:
            cfg.pop("silence_scan", None)
        else:
            cfg["silence_scan"] = False
    return paths.update_config(change)


def set_keep_awake(value):
    if not isinstance(value, bool):
        return "bad_keep_awake"

    def change(cfg):
        if value:
            cfg["keep_awake"] = True
        else:
            cfg.pop("keep_awake", None)
    error = paths.update_config(change)
    if not error:
        keep_awake.refresh()
    return error


def silence_scan_facts():
    from contextlib import closing
    out = {"on": paths.silence_scan(), "ffmpeg": bool(paths.ffmpeg_path()), "books": 0, "found": 0}
    db = paths.audio_db()
    if not os.path.isfile(db):
        _SILENCE_FACTS.clear()
        return out
    # A database deleted and made again is another file: never the deleted one's counts
    try:
        key = (db, os.stat(db).st_ino)
    except OSError:
        return out
    # An index run holding audio.db: no 5 s wait (Library and Settings took 5.5 s to answer) and
    # not 0 found (「指定」 greyed for that visit): the last counts read, as the other counts wait
    # 0.05 s
    try:
        with closing(sqlite3.connect(read_only_uri(db), uri=True, timeout=.05)) as conn:
            table = conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'audio_silences'").fetchone()
            out["books"], out["found"] = conn.execute(
                "SELECT COUNT(*), " + ("COUNT(audio_silences.source_id) FROM sources LEFT JOIN audio_silences"
                                      " ON audio_silences.source_id = sources.id" if table else "0 FROM sources") +
                " WHERE sources.audio IS NOT NULL AND COALESCE(sources.audio_fits, 1) != 0"
                " AND sources.lines > 0").fetchone()
        _SILENCE_FACTS.clear()
        _SILENCE_FACTS[key] = (out["books"], out["found"])
    except sqlite3.Error:
        out["books"], out["found"] = _SILENCE_FACTS.get(key, (0, 0))
    return out


# The last silence counts read from each audio.db (silence_scan_facts)
_SILENCE_FACTS = {}


def set_subtitle_tags(value):
    mode = "label" if value is True else "hide" if value is False else value
    if not isinstance(mode, str) or mode not in paths.SUBTITLE_TAG_MODES:
        return "bad_subtitle_tags"

    def change(cfg):
        if mode == "label":
            cfg.pop("subtitle_tags", None)
        else:
            cfg["subtitle_tags"] = False if mode == "hide" else mode
    return paths.update_config(change)


def _custom_trim_pending():
    db = paths.custom_db()
    if not os.path.isfile(db):
        return 0
    try:
        conn = sqlite3.connect(read_only_uri(db), uri=True, timeout=.05)
        try:
            cols = {r[1] for r in conn.execute("PRAGMA table_info(sources)")}
            if "kind" not in cols:
                return 0
            trim, done = paths.custom_trim(), "trimmed" if "trimmed" in cols else "NULL"
            return sum(trim_outdated(kind, was, trim) for kind, was in conn.execute(
                f"SELECT kind, {done} FROM sources WHERE kind IN ('txt', 'md')"))
        finally:
            conn.close()
    except sqlite3.Error:
        return 0


def _custom_ruby_pending():
    db = paths.custom_db()
    if not os.path.isfile(db):
        return 0
    try:
        conn = sqlite3.connect(read_only_uri(db), uri=True, timeout=.05)
        try:
            cols = {r[1] for r in conn.execute("PRAGMA table_info(sources)")}
            if "kind" not in cols:
                return 0
            on, done = paths.custom_ruby(), "ruby" if "ruby" in cols else "NULL"
            return sum(ruby_outdated(kind, was, on) for kind, was in conn.execute(
                f"SELECT kind, {done} FROM sources WHERE kind IN ('txt', 'md')"))
        finally:
            conn.close()
    except sqlite3.Error:
        return 0


def set_custom_ruby(value):
    if not isinstance(value, bool):
        return "bad_custom_ruby"
    if library._library_busy():
        return "busy"

    def change(cfg):
        if value:
            cfg.pop("custom_ruby", None)
        else:
            cfg["custom_ruby"] = False
    return paths.update_config(change)


def set_custom_trim(value):
    if not isinstance(value, bool):
        return "bad_custom_trim"
    if library._library_busy():
        return "busy"

    def change(cfg):
        if value:
            cfg.pop("custom_trim", None)
        else:
            cfg["custom_trim"] = False
    return paths.update_config(change)


def set_port(value):
    try:
        port = int(str(value).strip())
    except (TypeError, ValueError):
        return "bad_port"
    if not 1024 <= port <= 65535:
        return "bad_port"
    return paths.update_config(lambda cfg: cfg.update(port=port))
