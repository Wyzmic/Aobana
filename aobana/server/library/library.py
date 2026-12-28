import collections
import json
import hashlib
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from aobana.media import ANALYSED as MEDIA_ANALYSED, CODED as MEDIA_CODED, DB_FILE, INDEXER, KIND, BASE as MEDIA_BASE, shape as media_shape
from aobana.indexing.process_tree import OwnedProcess

from aobana import paths
from aobana.search import coverage
from aobana.server import keep_awake
from aobana.server import switches
from aobana.utils import media_walk, media_walk_roots, held_removals, filtered_names, norm_relpath, sub_relpath, read_only_uri, count_rows, is_appledouble_name, filtered_rows, filter_row_allowed, write_filtered_rows, outdated_sources, missing_tables, ALLOW_REMOVAL_FLAG, JSONL_FLAG, name_key, MEDIA_TABLES, index_busy

_LOCK = threading.Lock()
_STATE = {"running": False}
if paths.companion_errors():
    _STATE['error'] = paths.companion_errors()[0]['error']


def _beside_db(name):
    path = paths.companion(name)
    folder = os.path.dirname(path)
    if os.path.isdir(os.path.dirname(folder)) and not os.path.isdir(folder):
        paths.make_dirs(folder)
    return path


def _stop_file(kind):
    suffix = '-' + _STATE['run_id'] if kind == 'index' and _STATE.get('run_id') else ''
    return _beside_db(f".{kind}{suffix}.stop")


def _clear_stop(kind):
    try:
        os.remove(_stop_file(kind))
    except OSError:
        pass


def _run_marker():
    return _beside_db('.index_run-' + _STATE.get('run_id', 'legacy') + '.json')


def _unfinished():
    try:
        from pathlib import Path
        markers = list(Path(paths.companion('.index-runs')).parent.glob('.index_run-*.json'))
        legacy = Path(_beside_db('.index_run.json'))
        if legacy.exists():
            markers.append(legacy)
        if not markers:
            return None
        with max(markers, key=lambda p: p.stat().st_mtime).open(encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None

_STAGES = tuple((m, INDEXER[m]) for m in MEDIA_CODED)
MEDIA_ADDED = tuple(m for m in MEDIA_CODED if m not in MEDIA_BASE)
_STAGE_MEDIA = dict(KIND)


def _count_files(root, media, progress=None, count_other=True):
    found = other = 0
    if not any(os.path.isdir(folder) for folder in paths.root_list(root)):
        return None
    last = time.monotonic()
    errors = []
    for _, _, kept, rest in media_walk_roots(root, media, deduplicate=False, errors=errors):
        found += len(kept)
        if count_other:
            other += rest
        if progress and time.monotonic() - last > 0.25:
            last = time.monotonic()
            progress(found, other)
    out = {"files": found, "loose": 0, "other": other}
    # A folder the walk could not open would count 0 files, as if it were empty: say so instead.
    tops = {os.path.normcase(os.path.abspath(f)) for f in paths.root_list(root)}
    # One of several folders gone is said as gone, not as a folder Aobana may not read
    gone = {top for top in tops if not os.path.isdir(top)}
    if gone:
        out["root_missing_one"] = True
    blocked = {os.path.normcase(os.path.abspath(e.filename)) for e in errors if getattr(e, "filename", None)} - gone
    if blocked:
        out["unreadable"] = len(blocked - tops)
        out["root_unreadable"] = bool(blocked & tops)
    return out


def _count_audio_files(roots, progress=None):
    folders = [folder for folder in paths.root_list(roots) if os.path.isdir(folder)]
    if not folders:
        return None
    from aobana.indexing.audiobook_input import is_audio
    found, last, errors = 0, time.monotonic(), []
    for folder in folders:
        for dirpath, _, _ in media_walk(folder, 'audio', errors=errors):
            try:
                names = os.listdir(dirpath)
            except OSError as exc:
                errors.append(exc)
                continue
            found += sum(1 for name in names if is_audio(name) and os.path.isfile(os.path.join(dirpath, name)))
            if progress and time.monotonic() - last > 0.25:
                last = time.monotonic()
                progress(found, 0)
    out = {"files": found, "loose": 0, "other": 0}
    # As _count_files: a folder the walk could not open is said, not counted as empty.
    tops = {os.path.normcase(os.path.abspath(f)) for f in folders}
    blocked = {os.path.normcase(os.path.abspath(e.filename)) for e in errors if getattr(e, "filename", None)}
    if blocked:
        out["unreadable"] = len(blocked - tops)
        out["root_unreadable"] = bool(blocked & tops)
    return out


def _has_files(root, media):
    if not any(os.path.isdir(folder) for folder in paths.root_list(root)):
        return False
    return any(kept for folder in paths.root_list(root) for _, kept, _ in media_walk(folder, media))


def _rebuild_can_read(root, media, db=None, allow_removal=False):
    folders = paths.root_list(root)
    if not folders or not all(os.path.isdir(folder) for folder in folders):
        return False
    # The whole walk: a subfolder it could not open keeps the old index too, as a missing folder does
    from aobana.indexing.rebuild import old_sources
    errors, found = [], set()
    named = sub_relpath if media == "subs" else norm_relpath
    for folder, directory, kept, _ in media_walk_roots(folders, media, errors=errors):
        found.update(name_key(named(os.path.join(directory, name), folder)) for name in kept)
    if not found or errors:
        return False
    # Files moved to another folder count as gone here: the run in place tells them apart
    old = old_sources(db) if db else {}
    return not held_removals(len(old), set(old) - found, filtered_names(paths.filtered_list(), media), allow_removal, tell=False)[1]


def _stage_inputs(stage):
    return paths.roots_value(stage), stage, paths.media_db(stage)


def _read_table_needs():
    out = {}
    for stage, _ in _STAGES:
        db = _stage_inputs(stage)[2]
        out[stage] = []
        if not os.path.isfile(db):
            continue
        try:
            conn = sqlite3.connect(read_only_uri(db), uri=True)
            try:
                out[stage] = missing_tables(conn, stage)
            finally:
                conn.close()
        except sqlite3.Error:
            pass
    return out


def _has_outdated(stage):
    db = _stage_inputs(stage)[2]
    if not os.path.isfile(db):
        return False
    try:
        conn = sqlite3.connect(read_only_uri(db), uri=True)
        try:
            return outdated_sources(conn, stage, strict=True) > 0
        finally:
            conn.close()
    except Exception:
        # A count that failed may hide files read by older rules: the run re-reads them (--outdated), it never skips them
        return True


_FSTATE = {"running": False}
_FIG_STALE = {"stale": True}
_FIG_SAVE_EVERY = 2.0
LONG_TASK_SECONDS = 60


def _figures_path():
    return _beside_db("library_figures.json")


_DISK_KEYS = tuple(KIND[m] + "_disk" for m in MEDIA_CODED)
_DISK_MEDIA = MEDIA_CODED
assert len(_DISK_KEYS) == len(_DISK_MEDIA)
# The walk also counts the audiobooks' audio folders' audio files; not a media name a request may give
_FIG_KEYS = _DISK_KEYS + ("audio_media_disk",)
_FIG_MEDIA = _DISK_MEDIA + ("audio_media",)


def _figures_key():
    return [paths.audio_media_roots() if media == 'audio_media' else paths.roots_value(media) for media in _FIG_MEDIA]


# Which of the folders exist: one renamed or deleted while the app runs is walked again, so its
# files leave the count
def _roots_present(key):
    return [[os.path.isdir(folder) for folder in paths.root_list(root)] for root in key]


def _load_figures():
    try:
        with open(_figures_path(), encoding="utf-8") as fh:
            saved = json.load(fh)
        return saved if isinstance(saved, dict) else None
    except (OSError, ValueError):
        return None


def _save_figures(doc):
    tmp = f"{_figures_path()}.{os.getpid()}.{threading.get_ident()}.tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(doc, fh)
        paths.replace_file(tmp, _figures_path())
    except OSError:
        paths.discard(tmp)


def _walk_figures(key, shown, kept=None):
    started = time.time()
    doc = {"key": key, "present": _roots_present(key), "complete": False, **{k: None for k in _FIG_KEYS}}
    kept = kept or {}
    last_save = 0.0

    def publish(save=False):
        nonlocal last_save
        with _LOCK:
            _FSTATE.update({k: doc[k] for k in _FIG_KEYS})
        if save or time.monotonic() - last_save > _FIG_SAVE_EVERY:
            last_save = time.monotonic()
            if not shown:
                _save_figures(doc)

    try:
        for name, root, media in zip(_FIG_KEYS, key, _FIG_MEDIA):
            if name in kept:
                doc[name] = kept[name]
                continue
            def progress(found, other, name=name):
                doc[name] = {"files": found, "loose": 0, "other": other, "counting": True}
                publish()
            if any(os.path.isdir(folder) for folder in paths.root_list(root)):
                doc[name] = {"files": 0, "loose": 0, "other": 0, "counting": True}
            doc[name] = (_count_audio_files(root, progress) if media == 'audio_media'
                         else _count_files(root, media, progress, count_other=name != "manga_disk"))
            publish()
        doc.update(complete=True, counted_at=time.time())
        _save_figures(doc)
    finally:
        seconds = time.time() - started
        if not shown and doc["complete"] and seconds > LONG_TASK_SECONDS:
            _add_notice("figures", seconds)
        with _LOCK:
            _FSTATE.update(running=False, finished_at=time.time(), saved=doc if doc["complete"] else None)
        if _FSTATE.get("again"):
            ensure_figures()


def ensure_figures(visit=False):
    key = _figures_key()
    kept = None
    with _LOCK:
        if _FSTATE.get("running"):
            _FSTATE["again"] = _FSTATE.get("key") != key
            return
        saved = _FSTATE.get("saved") or _load_figures()
        present = _roots_present(key)
        good = bool(saved and saved.get("key") == key and saved.get("complete")
                    and saved.get("present", present) == present)
        if good and not _FIG_STALE["stale"]:
            _FSTATE["saved"] = saved
            if not visit:
                return
            # Files added or removed by hand show at the next visit, not only after Index library or a
            # start: a library of about 8,000 files walks in 0.33 s on the Mac and under 0.15 s on the phone.
            # Custom's and each medium shaped like it wait for those, as before: on the phone a
            # folder of 310,098 .ogg took 83-92 s
            kept = {f"{KIND[m]}_disk": saved.get(f"{KIND[m]}_disk") for m in MEDIA_CODED if media_shape(m) == 'custom'}
        _FIG_STALE["stale"] = False
        _FSTATE.update(running=True, key=key, again=False, started_at=time.time(), saved=saved if good else None,
                       **{k: None for k in _FIG_KEYS})
    threading.Thread(target=_walk_figures, args=(key, good, kept), daemon=True).start()


def _left_out_shown():
    return [] if paths.db_dir_missing() else filtered_rows(paths.filtered_list())


def figures(visit=False):
    ensure_figures(visit)
    with _LOCK:
        running = bool(_FSTATE.get("running"))
        saved = _FSTATE.get("saved")
        keys = _FIG_KEYS
        if saved and saved.get("key") == _figures_key():
            out = {k: saved.get(k) for k in keys}
        else:
            out = {k: _FSTATE.get(k) for k in keys}
    out = {k: (dict(v) if v else v) for k, v in out.items()}
    out["counting"] = running
    # The walk runs behind the saved figures (a visit, a start): a folder with none saved was missing at
    # the last walk and still is, so the page keeps saying so meanwhile rather than "counting"
    out["behind"] = bool(running and saved and saved.get("key") == _figures_key())
    listed = _left_out_shown()
    for key, media in zip(_DISK_KEYS, _DISK_MEDIA):
        if out[key]:
            out[key]["filtered"] = sum(1 for r in listed if r["media"] == media)
    return out


_NOTICES = []
_NOTICE_IDS = iter(range(1, 1 << 62))


def _add_notice(kind, seconds, **extra):
    with _LOCK:
        _NOTICES.append({"id": next(_NOTICE_IDS), "kind": kind, "seconds": round(seconds),
                         "finished_at": time.time(), **extra})
        del _NOTICES[:-10]


def _repaired_notices(entries):
    for entry in entries:
        if isinstance(entry, dict) and isinstance(entry.get("file"), str):
            _add_notice("repaired", 0, file=entry["file"], bad=str(entry.get("bad") or ""),
                        source=entry.get("source") if entry.get("source") in ("text", "good") else "none")


def activity():
    cov = coverage.progress()
    _repaired_notices(paths.take_repairs())
    with _LOCK:
        return {"index": bool(_STATE.get("running")), "check": bool(_ASTATE.get("running")),
                "moving": bool(_STATE.get("moving")), "figures": bool(_FSTATE.get("running")), "notices": [dict(n) for n in _NOTICES],
                "coverage": cov}


def busy_reason():
    if _STATE.get("running") or _STATE.get("moving"):
        return "index"
    if _ASTATE.get("running"):
        return "check"
    return None


coverage.set_busy_check(busy_reason)


def dismiss_notice(notice_id):
    with _LOCK:
        _NOTICES[:] = [n for n in _NOTICES if n["id"] != notice_id]


def describe(dbs, db_epub=None, db_manga=None, visit=False):
    subs, books = paths.subs_dir(), paths.books_dir()
    fig = figures(visit)
    summary = summaries()
    needs = summary.get("needs", {s: [] for s, _ in _STAGES})
    return {
        "installed": paths.INSTALLED,
        "media": paths.media_state(),
        "setup_needed": paths.setup_needed(),
        "default_folders": {k: paths.default_media_folder(k) for k in paths.MEDIA_KINDS},
        "subs_dir": subs,
        "books_dir": books,
        "manga_dir": paths.manga_dir(),
        "custom_dir": paths.custom_dir(),
        "audio_dir": paths.audio_dir(),
        "data_dir": paths.db_dir(),
        "db_dir_missing": paths.db_dir_missing(),
        "db_default": paths.default_db_dir(),
        "db_is_default": _same_folder(paths.db_dir(), paths.default_db_dir()),
        "db_sizes": _db_sizes(paths.db_dir()),
        "port": paths.server_port(),
        "port_env": bool(os.environ.get("AOBANA_PORT")),
        "workers": switches.workers_facts(),
        "search_workers": switches.search_workers_facts(),
        "subs_disk": fig["subs_disk"],
        "books_disk": fig["books_disk"],
        "manga_disk": fig["manga_disk"],
        "custom_disk": fig["custom_disk"],
        "audio_disk": fig["audio_disk"],
        "audio_media_disk": fig.get("audio_media_disk"),
        "counting": fig["counting"],
        "behind": fig["behind"],
        "subs_indexed": summary.get("subs_indexed"),
        "books_indexed": summary.get("books_indexed"),
        "manga_indexed": summary.get("manga_indexed"),
        "custom_indexed": summary.get("custom_indexed"),
        "audio_indexed": summary.get("audio_indexed"),
        "updating": summary.get("updating", True),
        "subs_outdated": summary.get("subs_outdated", 0),
        "books_outdated": summary.get("books_outdated", 0),
        "manga_outdated": summary.get("manga_outdated", 0),
        "custom_outdated": summary.get("custom_outdated", 0),
        "audio_outdated": summary.get("audio_outdated", 0),
        "subs_unreadable": bool(summary.get("subs_unreadable")),
        "books_unreadable": bool(summary.get("books_unreadable")),
        "manga_unreadable": bool(summary.get("manga_unreadable")),
        "custom_unreadable": bool(summary.get("custom_unreadable")),
        "audio_unreadable": bool(summary.get("audio_unreadable")),
        "subs_tables": needs.get("subs", []),
        "books_tables": needs.get("epub", []),
        "manga_tables": needs.get("manga", []),
        "custom_tables": needs.get("custom", []),
        # A medium the registry adds: its card's figures, named as Custom's
        **{f"{m}_{k}": v for m in MEDIA_ADDED for k, v in (
            ("disk", fig.get(f"{KIND[m]}_disk")), ("indexed", summary.get(f"{m}_indexed")),
            ("outdated", summary.get(f"{m}_outdated", 0)), ("tables", needs.get(m, [])),
            ("unreadable", bool(summary.get(f"{m}_unreadable"))))},
        "audio_tables": needs.get("audio", []),
        "silence_scan": switches.silence_scan_facts(),
        # The switches Settings' first frame draws, so this answer keeps the settings snapshot too
        "subtitle_tags": paths.subtitle_tags(), "search_own_words": paths.search_own_words(), "search_forms": paths.search_forms(), "search_turns": paths.search_turns(),
        "subtitle_tag_mode": paths.subtitle_tag_mode(),
        "line_pause": paths.line_pause(), "keep_awake": keep_awake.facts(), "phone_browser": paths.phone_browser(),
        "custom_trim": paths.custom_trim(), "custom_ruby": paths.custom_ruby(),
        "index": index_status(),
        "folder_errors": paths.companion_errors(),
        "console_shown": paths.console_shown(), "console_kind": console_kind(), "console_log": console_log(),
        **{key: paths.media_roots(kind) for kind, key in paths.MEDIA_DIR_LIST_KEYS.items()},
        paths.AUDIO_MEDIA_DIRS: paths.audio_media_roots(),
    }


_SETTINGS_SNAPSHOT_VERSION = 2
_SETTINGS_FIELDS = ("media", "subs_dir", "books_dir", "manga_dir", "custom_dir", "audio_dir", "audio_dirs", "data_dir",
                    "db_is_default", "db_sizes", "port", "port_env", "search_workers",
                    "folder_picker", "subs_dirs", "books_dirs", "manga_dirs", "custom_dirs", "audio_media_dirs",
                    "console_kind", "console_shown", "console_log",
                    # Every switch Settings draws: without them its first paint showed Custom's two Off
                    # switches On until the live answer came
                    "custom_trim", "custom_ruby", "subtitle_tags", "search_own_words", "search_forms", "search_turns", "line_pause",
                    "keep_awake", "phone_browser", "silence_scan", "subtitle_tag_mode")


def settings_view_data():
    db = paths.db_dir()
    return {"media": paths.media_state(), "subs_dir": paths.subs_dir(),
            "books_dir": paths.books_dir(), "manga_dir": paths.manga_dir(),
            "custom_dir": paths.custom_dir(), "audio_dir": paths.audio_dir(), "data_dir": db, "db_is_default": _same_folder(db, paths.default_db_dir()),
            "db_sizes": _db_sizes(db), "port": paths.server_port(),
            "port_env": bool(os.environ.get("AOBANA_PORT")),
            "search_workers": switches.search_workers_facts(),
            "subtitle_tags": paths.subtitle_tags(), "search_own_words": paths.search_own_words(), "search_forms": paths.search_forms(), "search_turns": paths.search_turns(),
            "subtitle_tag_mode": paths.subtitle_tag_mode(),
            "line_pause": paths.line_pause(), "silence_scan": switches.silence_scan_facts(),
            "keep_awake": keep_awake.facts(), "phone_browser": paths.phone_browser(),
            "custom_trim": paths.custom_trim(), "custom_trim_pending": switches._custom_trim_pending(),
            "custom_ruby": paths.custom_ruby(), "custom_ruby_pending": switches._custom_ruby_pending(),
            "console_shown": paths.console_shown(), "console_kind": console_kind(), "console_log": console_log(),
            **{key: paths.media_roots(kind) for kind, key in paths.MEDIA_DIR_LIST_KEYS.items()},
            paths.AUDIO_MEDIA_DIRS: paths.audio_media_roots()}


def console_kind():
    if os.environ.get("AOBANA_TERMUX") == "1" or os.environ.get("TERMUX_VERSION"):
        return None
    if os.environ.get("AOBANA_WINDOW_PID"):
        return "window"
    return "console" if sys.platform == "win32" else "terminal"


def console_log():
    return os.environ.get("AOBANA_LOG_WINDOW") == "1"


_SNAPSHOT_SAVED = {}


def _settings_snapshot_path():
    return _beside_db("settings_snapshot.json")


def load_settings_snapshot():
    try:
        with open(_settings_snapshot_path(), encoding="utf-8") as fh:
            doc = json.load(fh)
        if (not isinstance(doc, dict) or doc.get("version") != _SETTINGS_SNAPSHOT_VERSION
                or not _same_folder(doc.get("data_dir", ""), paths.db_dir())):
            return None
        data = doc.get("settings")
        return data if isinstance(data, dict) and all(k in data for k in _SETTINGS_FIELDS) else None
    except (OSError, ValueError, TypeError):
        return None


def save_settings_snapshot(data):
    if not isinstance(data, dict) or not all(k in data for k in _SETTINGS_FIELDS):
        return
    path = _settings_snapshot_path()
    doc = {"version": _SETTINGS_SNAPSHOT_VERSION, "data_dir": paths.db_dir(),
           "settings": {k: data[k] for k in _SETTINGS_FIELDS}}
    # The Library tab asks every second while its figures update: an unchanged view is not written again
    if _SNAPSHOT_SAVED.get(path) == doc and os.path.isfile(path):
        return
    tmp = f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(doc, fh, ensure_ascii=False)
        os.replace(tmp, path)
        _SNAPSHOT_SAVED.clear()
        _SNAPSHOT_SAVED[path] = doc
    except OSError:
        try:
            os.remove(tmp)
        except OSError:
            pass


def _library_busy():
    with _LOCK:
        if _STATE.get("running") or _STATE.get("moving") or _ASTATE.get("running"):
            return True
    from aobana.indexing.run_control import writer_active
    return any(writer_active(_stage_inputs(stage)[2]) for stage, _ in _STAGES)


def set_folders(subs_dir=None, books_dir=None, manga_dir=None, custom_dir=None,
                subs_dirs=None, books_dirs=None, manga_dirs=None, custom_dirs=None, audio_dirs=None,
                audio_media_dirs=None, extra=None):
    if _library_busy():
        return "busy"
    def change(cfg):
        final = {paths.MEDIA_DIR_KEYS[kind]: paths.set_roots(kind, cfg) for kind in paths.MEDIA_KINDS}
        # The audio folders overlap no other folder either, an audiobooks subtitles folder included
        final["audio_media_dir"] = paths.audio_media_roots(cfg)
        changed = set()
        for key, value in (("subs_dir", subs_dirs if subs_dirs is not None else subs_dir),
                           ("books_dir", books_dirs if books_dirs is not None else books_dir),
                           ("manga_dir", manga_dirs if manga_dirs is not None else manga_dir),
                           ("custom_dir", custom_dirs if custom_dirs is not None else custom_dir),
                           ("audio_dir", audio_dirs), ("audio_media_dir", audio_media_dirs),
                           *((paths.MEDIA_DIR_KEYS[KIND[m]], (extra or {}).get(KIND[m])) for m in MEDIA_ADDED)):
            if callable(value):
                value, refused = value()
                if refused:
                    return refused
            if value is None:
                continue
            folders = []
            for folder in paths.root_list(value):
                folder = os.path.expanduser(str(folder).strip().strip('"'))
                if not os.path.isabs(folder):
                    return f"not_full:{key}"
                folder = os.path.abspath(folder)
                if not os.path.isdir(folder):
                    return f"not_found:{key}"
                folders.append(folder)
            cfg.pop(key, None)
            cfg[key + 's'] = folders
            final[key] = folders
            changed.add(key)
        return folder_overlap(final, changed)
    return paths.update_config(change)


def change_folder(which, old, new, shown=None):
    kinds = (*paths.MEDIA_KINDS, "audio_media")
    if which not in kinds or old is None and new is None:
        return "bad", False
    def saved(kind):
        return paths.audio_media_roots() if kind == "audio_media" else paths.media_roots(kind)
    moved = False
    def folders():
        nonlocal moved
        moved = isinstance(shown, dict) and any(kind in shown and shown[kind] != saved(kind) for kind in kinds)
        now = saved(which)
        if old is not None and old not in now or new is None and which != "audio_media" and len(now) < 2:
            return None, "changed"
        at = len(now) if old is None else now.index(old)
        return now[:at] + ([] if new is None else [new]) + now[at + 1:], None
    if which in [KIND[m] for m in MEDIA_ADDED]:
        return set_folders(extra={which: folders}), moved
    return set_folders(**{which + "_dirs": folders}), moved


def folder_overlap(final, changed):
    held = [(key, i, folder) for key, folders in final.items() for i, folder in enumerate(folders)]
    for n, (key, i, folder) in enumerate(held):
        for other, j, there in held[n + 1:]:
            if (key in changed or other in changed) and paths.folders_overlap(folder, there):
                first, second = (key, other) if key in changed else (other, key)
                return f"overlap:{first}:{second}"
    return None


def set_media(media):
    if _library_busy():
        return "busy"
    def change(cfg):
        state = {k: paths.media_enabled(k, cfg) for k in paths.MEDIA_KINDS}
        # Made only once every media turned on has passed the overlap check: a later clash leaves no folder
        made = []
        for kind, on in (media or {}).items():
            if kind not in paths.MEDIA_KINDS:
                continue
            state[kind] = bool(on)
            current = next(iter(paths.media_roots(kind)), None)
            if kind not in ("subs", "books") and current and not cfg.keys() & {
                    paths.MEDIA_DIR_LIST_KEYS[kind], paths.MEDIA_DIR_KEYS[kind]}:
                current = None
            if on and not current:
                folder = paths.default_media_folder(kind)
                final = {paths.MEDIA_DIR_KEYS[k]: paths.set_roots(k, cfg) for k in paths.MEDIA_KINDS}
                final[paths.MEDIA_DIR_KEYS[kind]] = [folder]
                final["audio_media_dir"] = paths.audio_media_roots(cfg)
                clash = folder_overlap(final, {paths.MEDIA_DIR_KEYS[kind]})
                if clash:
                    return clash
                made.append((kind, folder))
                cfg[paths.MEDIA_DIR_LIST_KEYS[kind]] = [folder]
        for kind, folder in made:
            try:
                os.makedirs(folder, exist_ok=True)
            except OSError:
                return f"not_found:{paths.MEDIA_DIR_KEYS[kind]}"
        cfg["media"] = state
    err = paths.update_config(change)
    if err:
        return err
    _FIG_STALE["stale"] = True
    _after_db_change()
    return None


def first_folder(held, folder):
    if paths.folder_key(folder) in map(paths.folder_key, held):
        return held
    return [folder] + held[1:]


def finish_setup(media, subs_dir=None, books_dir=None, manga_dir=None, custom_dir=None, audio_dir=None):
    media = {k: bool((media or {}).get(k)) for k in paths.MEDIA_KINDS}
    if not any(media.values()):
        return "none_on"
    if _library_busy():
        return "busy"
    chosen = {}
    for kind, value in (("subs", subs_dir), ("books", books_dir), ("manga", manga_dir), ("custom", custom_dir),
                        ("audio", audio_dir)):
        value = str(value or "").strip().strip('"')
        if media[kind] and value:
            folder = os.path.expanduser(value)
            if not os.path.isabs(folder):
                return f"not_full:{paths.MEDIA_DIR_KEYS[kind]}"
            folder = os.path.abspath(folder)
            try:
                os.makedirs(folder, exist_ok=True)
            except OSError:
                return f"not_found:{paths.MEDIA_DIR_KEYS[kind]}"
            # The card shows a media's first folder alone: the one chosen takes its place, the others stay
            chosen[kind] = lambda kind=kind, folder=folder: (first_folder(paths.media_roots(kind), folder), None)
    err = set_folders(chosen.get("subs"), chosen.get("books"), chosen.get("manga"), chosen.get("custom"),
                      audio_dirs=chosen.get("audio"))
    if err:
        return err
    def change(cfg):
        for key in paths.MEDIA_DIR_LIST_KEYS.values():
            cfg.setdefault(key, [])
        cfg.pop("check_asked", None)
        cfg.pop("findings_asked", None)
    paths.update_config(change)
    err = set_media(media)
    if not err:
        _forget_last_run()
        _forget_check()
    return err


CHECK_ASKED = "3.5"


def results_old(report):
    from aobana.indexing import analyser
    if not report:
        return False
    return report.get("version") != analyser.VERSION or report.get("book_version", analyser.BOOK_VERSION) != analyser.BOOK_VERSION


def check_stale():
    if not has_report():
        return False
    header = _VIEW.get('header')
    if not header:
        from aobana.server.library import check_view as view
        try:
            header = view.read_header(view_path())
        except (OSError, ValueError):
            return False
    report = (header or {}).get('report')
    if not report:
        return False
    if results_old(report):
        return True
    roots = {m: paths.roots_value(m) for m in MEDIA_ANALYSED}
    return not all(paths.same_roots(roots.get(media), root)
                   for media, root in (report.get('roots') or {}).items())


def check_asked():
    return paths.load_config().get("check_asked") == CHECK_ASKED


def mark_check_asked():
    def change(cfg):
        if cfg.get("check_asked") == CHECK_ASKED:
            return False
        cfg["check_asked"] = CHECK_ASKED
    paths.update_config(change)


def findings_key(report):
    found = sorted([i['media'], i['reason'], i['name']] for i in report.get('items', []) if i['reason'] != 'duplicate_kept')
    groups = sorted([g['media'], g['keeper'], sorted(m['name'] for m in g['members'])] for g in report.get('groups', []))
    reread = sorted(i['name'] for i in (report.get('repair') or {}).get('items') or [])
    return hashlib.sha256(json.dumps([found, groups, reread], ensure_ascii=False).encode('utf-8')).hexdigest()[:16]


def findings_asked():
    return paths.load_config().get("findings_asked")


def mark_findings_asked(key):
    def change(cfg):
        if cfg.get("findings_asked") == key:
            return False
        cfg["findings_asked"] = key
    paths.update_config(change)


def _forget_last_run():
    with _LOCK:
        if not _STATE.get("running"):
            moving = _STATE.get("moving")
            _STATE.clear()
            _STATE["running"] = False
            if moving:
                _STATE["moving"] = moving


def _forget_check():
    with _LOCK:
        if _ASTATE.get("running"):
            return
        _ASTATE.clear()
        _ASTATE["running"] = False
    folder = os.path.dirname(_report_path())
    for name in ("analysis.json", "analysis.view.jsonl", "analysis.db"):
        _remove_retrying(os.path.join(folder, name))


_DB_NAMES = paths.DB_NAMES
_DB_SIDECARS = ("", "-wal", "-shm", "-journal")
_DB_OF_MEDIA = {KIND[m]: DB_FILE[m] for m in MEDIA_CODED}


_DB_COMPANION_DBS = paths.DB_COMPANION_DBS
_DB_COMPANIONS = paths.DB_COMPANIONS


def _db_files(folder):
    if not os.path.isdir(folder):
        return []
    found = [n for n in os.listdir(folder) if n not in paths.COMPANION_FOLDERS and paths.beside_db(n)]
    for group in paths.COMPANION_FOLDERS:
        directory = Path(folder) / group
        if not directory.is_dir() or paths.companion_link(directory):
            continue
        for child in directory.iterdir():
            try:
                owned = paths.companion_folder(child.name) == group
            except ValueError:
                owned = False
            if owned and paths.beside_db(child.name) and not paths.companion_link(child):
                found.append(os.path.join(group, child.name))
    return sorted(found)


def _entry_size(path):
    if os.path.isdir(path):
        return sum(os.path.getsize(os.path.join(root, n)) for root, _, names in os.walk(path) for n in names
                   if not is_appledouble_name(n))
    return os.path.getsize(path)


def _db_sizes(folder):
    return {n: (os.path.getsize(os.path.join(folder, n)) if os.path.isfile(os.path.join(folder, n)) else None)
            for n in _DB_NAMES}


def _same_folder(a, b):
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


_MOVE = {"running": False}
_COPY_CHUNK = 16 * 1024 * 1024

_RELEASE_HOOKS = []


def register_release(fn):
    _RELEASE_HOOKS.append(fn)


def _release_handles():
    for fn in _RELEASE_HOOKS:
        try:
            fn()
        except Exception:
            pass
    try:
        from aobana.search.engine import release_db_handles
        release_db_handles()
    except Exception:
        pass


def move_databases(target):
    from aobana.server.update import updater
    # Not while the difficulty count's workers hold the databases, nor while an update downloads: it ends the app
    with _LOCK, coverage.start_lock():
        if (_STATE.get("running") or _STATE.get("moving") or _ASTATE.get("running") or coverage.running()
                or updater.status.get("state") in ("downloading", "installing")):
            return "busy", []
        _STATE["moving"] = True
    started = False
    try:
        error, plan = _move_plan(target)
        if error:
            return error, plan or []
        with _LOCK:
            _MOVE.clear()
            _MOVE.update(running=True, done=0, total=plan["total"], started_at=time.time(),
                         dest=plan["dest"], error=None, old_kept=[])
        threading.Thread(target=_move_worker, args=(plan,), daemon=True).start()
        started = True
        return None, []
    finally:
        if not started:
            with _LOCK:
                _STATE.pop("moving", None)


def move_status():
    with _LOCK:
        out = dict(_MOVE)
    if out.get("started_at"):
        out["elapsed"] = round((out.get("finished_at") or time.time()) - out["started_at"], 1)
    return out


def _move_plan(target):
    raw = str(target or "").strip().strip('"')
    default = raw in ("", "default")
    dest = paths.default_db_dir() if default else os.path.abspath(os.path.expanduser(raw))
    if default:
        try:
            paths.make_dirs(dest)
        except OSError:
            return "not_found", None
    src = paths.db_dir()
    from aobana.indexing.run_control import writer_active
    if any(writer_active(os.path.join(src, name)) for name in paths.DB_NAMES + paths.DB_COMPANION_DBS):
        return 'busy', None
    if not os.path.isdir(dest):
        return "not_found", None
    if _same_folder(src, dest):
        return "same", None
    there = _db_files(dest)
    if there:
        return "exists", there
    probe = os.path.join(dest, ".aobana-write-test")
    try:
        with open(probe, "w"):
            pass
        os.remove(probe)
    except OSError:
        return "not_writable", None
    files = _db_files(src)
    total = sum(_entry_size(os.path.join(src, n)) for n in files)
    return None, {"src": src, "dest": dest, "default": default, "total": total}


def _move_worker(plan):
    error, old_kept = "failed", []
    try:
        error, old_kept = _move_files(plan)
    except Exception:
        error = "failed"
    finally:
        with _LOCK:
            _MOVE.update(running=False, error=error, old_kept=old_kept, finished_at=time.time())
            _STATE.pop("moving", None)


def _copy_counting(s, d):
    with open(s, "rb") as fi, open(d, "wb") as fo:
        while True:
            chunk = fi.read(_COPY_CHUNK)
            if not chunk:
                break
            fo.write(chunk)
            with _LOCK:
                _MOVE["done"] += len(chunk)
    shutil.copystat(s, d)


def _move_files(plan):
    src, dest = plan["src"], plan["dest"]
    _release_handles()
    from aobana.search.result_cache import clear_result_cache
    clear_result_cache()
    files = _db_files(src)
    with _LOCK:
        _MOVE["total"] = sum(_entry_size(os.path.join(src, n)) for n in files)

    renamed, copied = [], []
    try:
        for name in files:
            s, d = os.path.join(src, name), os.path.join(dest, name)
            paths.make_dirs(os.path.dirname(d))
            size = _entry_size(s)
            try:
                os.replace(s, d)
                renamed.append(name)
                with _LOCK:
                    _MOVE["done"] += size
                continue
            except OSError:
                pass
            tmp = d + ".moving"
            if os.path.isdir(s):
                shutil.copytree(s, tmp, copy_function=_copy_counting)
            else:
                _copy_counting(s, tmp)
            if _entry_size(tmp) != size:
                raise OSError(f"size mismatch copying {name}")
            os.replace(tmp, d)
            copied.append(name)
        def change(cfg):
            if plan["default"]:
                cfg.pop("db_dir", None)
            else:
                cfg["db_dir"] = dest
        paths.update_config(change)
    except OSError:
        for name in renamed:
            try:
                os.replace(os.path.join(dest, name), os.path.join(src, name))
            except OSError:
                pass
        for name in copied:
            try:
                _remove_retrying(os.path.join(dest, name))
            except OSError:
                pass
        for name in files:
            try:
                _remove_retrying(os.path.join(dest, name + ".moving"))
            except OSError:
                pass
        _after_db_change()
        return "failed", []

    _release_handles()
    old_kept = [os.path.join(src, name) for name in copied if not _remove_retrying(os.path.join(src, name))]
    # The companion folders the move emptied go too; one that still holds anything stays, and a
    # link is never touched (rmdir on a junction would remove it)
    for group in paths.COMPANION_FOLDERS:
        directory = os.path.join(src, group)
        if os.path.isdir(directory) and not paths.companion_link(directory):
            try:
                os.rmdir(directory)
            except OSError:
                pass
    _FIG_STALE["stale"] = True
    _after_db_change()
    return None, old_kept


def _remove_retrying(path):
    for attempt in range(10):
        try:
            if os.path.isdir(path):
                shutil.rmtree(path)
            else:
                os.remove(path)
            return True
        except FileNotFoundError:
            return True
        except OSError:
            time.sleep(0.3)
    return False


def drop_index(kind):
    name = _DB_OF_MEDIA.get(kind) if isinstance(kind, str) else None
    if not name:
        return "unknown", []
    with _LOCK, coverage.start_lock():
        if _STATE.get("running") or _STATE.get("moving") or _ASTATE.get("running") or coverage.running():
            return "busy", []
        _STATE["moving"] = True
    try:
        folder = paths.db_dir()
        # Another process (the command line, a second server) writing it counts as a run too
        from aobana.indexing.run_control import writer_active
        if writer_active(os.path.join(folder, name)):
            return "busy", []
        files = [os.path.join(folder, name + s) for s in _DB_SIDECARS if os.path.isfile(os.path.join(folder, name + s))]
        if not files:
            return "none", []
        if kind == "audio":
            # The names go with the index, and the next run may name a joined book otherwise: its
            # reading place, bookmarks and notes are found by the old name (audio_names)
            from aobana.indexing import audio_names
            names = audio_names.before(os.path.join(folder, name))
            if names:
                audio_names.keep(names)
        from aobana.search.result_cache import clear_result_cache
        _release_handles()
        clear_result_cache()
        _after_db_change(warm=False)
        kept = [f for f in files if not _remove_retrying(f)]
        _after_db_change()
        _FIG_STALE["stale"] = True
        switches._SILENCE_FACTS.clear()
        _forget_last_run()
        return None, kept
    finally:
        with _LOCK:
            _STATE.pop("moving", None)


def _after_db_change(warm=True):
    try:
        from aobana.search.engine import reset_caches
        from aobana.search.media_tab import warm_media_library
        reset_caches()
        if warm:
            threading.Thread(target=warm_media_library, daemon=True).start()
    except Exception:
        pass


def _inside(path, base):
    try:
        return os.path.commonpath([path, base]) == base
    except ValueError:
        return False


def _index_remaining(s):
    since, first, first_weight = (tuple(s.get('rate_from') or ()) + (None, 0, None))[:3]
    done, total = s.get('done') or 0, s.get('total') or 0
    if since is None or not total or done >= total or done - first < 3 or time.time() - since < 5:
        return None
    # By the files' weight where the indexer gives one (audiobooks: a book's subtitle bytes, more
    # with its audio), rather than their count
    weights = s.get('weights')
    if weights and first_weight is not None and weights[0] > first_weight:
        return round((time.time() - since) * max(weights[1] - weights[0], 0) / (weights[0] - first_weight), 1)
    return round((time.time() - since) * (total - done) / (done - first), 1)


def _after_files(s):
    done, total = s.get('done') or 0, s.get('total') or 0
    if not total or done < total:
        return None
    weights, seen = s.get('weights'), s.get('left_seen')
    if seen and (not weights or len(weights) < 3 or seen[1] >= weights[2]):
        return round(max(seen[0] - (time.time() - seen[1]), 0), 1)
    if s.get('after') is None or not weights or len(weights) < 3:
        return None
    return round(max(s['after'] - (time.time() - weights[2]), 0), 1)


def _index_time_left(s):
    own = _index_remaining(s)
    if own is not None:
        return round(own + (s.get('after') or 0), 1)
    if s.get('remaining') is not None:
        return s['remaining']
    return _after_files(s)


STATUS_LIST_CAP = 100


def index_status(since=None, run=None):
    with _LOCK:
        out = {k: (list(v) if isinstance(v, list) else v) for k, v in _STATE.items()}
    if since is not None and run and run == out.get('run_id'):
        log, last = out.get('log', []), out.get('log_seq', 0)
        out['log'] = log[max(0, len(log) - max(0, last - since)):] if since < last else []
        if out.get('running'):
            for key in ('failed', 'skipped_clash'):
                out[key + '_total'] = len(out.get(key) or [])
                out[key] = (out.get(key) or [])[:STATUS_LIST_CAP]
    if out.get('running'):
        out['elapsed'] = time.time() - out.get('started_at', time.time())
        out['remaining'] = _index_time_left(out)
    if not out.get("running"):
        out["unfinished"] = _unfinished()
        if paths.companion_errors() and not out.get('error'):
            out['error'] = paths.companion_errors()[0]['error']
        if str(out.get('error', '')).startswith('companion_'):
            out['folder_errors'] = paths.companion_errors()
    return out


def stop_indexing():
    with _LOCK:
        if not _STATE.get("running"):
            return False
        _STATE["stopping"] = True
    try:
        open(_stop_file("index"), "w").close()
    except OSError:
        return False
    return True


def stop_analysis():
    with _LOCK:
        if not _ASTATE.get("running"):
            return False
        _ASTATE["stopping"] = True
    try:
        open(_stop_file("check"), "w").close()
    except OSError:
        return False
    return True


def start_indexing(only=None, outdated=False, tables=False, allow_removal=False):
    if paths.db_dir_missing():
        return "db_missing"
    if tables:
        needed = _read_table_needs()
        media = paths.media_state()
        stages = tuple(st for st in _STAGES if needed[st[0]] and media[_STAGE_MEDIA[st[0]]]
                       and not _has_outdated(st[0]))
    else:
        if isinstance(only, list):
            if not only or any(not isinstance(st, str) or st not in _STAGE_MEDIA for st in only):
                raise ValueError("Invalid media selection.")
            selected = frozenset(only)
        else:
            selected = frozenset(_STAGE_MEDIA) if only in (None, "", "all") else frozenset((only,))
        media = paths.media_state()
        stages = tuple(st for st in _STAGES if st[0] in selected
                       and media[_STAGE_MEDIA[st[0]]])
    def wanted(stage):
        root, kind, db = _stage_inputs(stage)
        return os.path.isfile(db) or (not tables and _has_files(root, kind))
    asked = stages
    stages = tuple(st for st in stages if wanted(st[0]))
    if not stages:
        # "missing": a folder set and not there, said as such, not as a library with no files
        def gone(stage):
            root = _stage_inputs(stage)[0]
            return bool(root) and not any(os.path.isdir(f) for f in paths.root_list(root))
        return "missing" if any(gone(st[0]) for st in asked) else "nothing"
    if not tables:
        outdated = bool(outdated) or any(_has_outdated(st) for st, _ in stages)
    from aobana.indexing.run_control import writer_active
    if any(writer_active(_stage_inputs(stage)[2]) for stage, _ in stages):
        return False
    with _LOCK, coverage.start_lock():
        if _STATE.get("running") or _STATE.get("moving") or _ASTATE.get("running") or coverage.running():
            return False
        if allow_removal and not tables:
            held = dict(_STATE.get("removal_held", {}))
            stages = tuple(st for st in stages if st[0] in held)
            if not stages:
                return "nothing"
        # The count each held media's card showed: the run removes that list only
        expect = {st[0]: held[st[0]]["gone"] for st in stages} if allow_removal and not tables else {}
        _STATE.clear()
        _STATE.update({
            "run_id": uuid.uuid4().hex, "prepared_done": 0, "committed_done": 0,
            "phase_done": 0, "phase_total": 0, "elapsed": 0, "remaining": None,
            "running": True, "stage": stages[0][0], "stages": [st[0] for st in stages],
            "done": 0, "total": 0, "current": "",
            "started_at": time.time(), "finished_at": None, "error": None, "error_reason": None,
            "results": {}, "skipped_clash": [], "failed": [], "ignored_other": {}, "filtered": {},
            "root_missing": [], "root_not_set": [], "log": [], "log_seq": 0, "stopping": False, "stopped": False,
            "outdated": bool(outdated), "tables": bool(tables), "phase": "", "removal_held": {},
            "allow_removal": bool(allow_removal), "removal_expect": expect, "json_unsupported": 0,
        })
    _clear_stop("index")
    try:
        with open(_run_marker(), "w", encoding="utf-8") as fh:
            json.dump({"run_id": _STATE["run_id"], "started_at": time.time(), "stages": [st[0] for st in stages],
                       "outdated": bool(outdated), "tables": bool(tables)}, fh)
    except OSError:
        pass
    threading.Thread(target=_run, args=(stages, outdated, tables, allow_removal), daemon=True).start()
    return True


def _set(**kw):
    with _LOCK:
        _STATE.update(kw)


def _child_cmd(module, args=()):
    source_bootstrap = ("import runpy, sys, os; "
                        f"sys.path.insert(0, {paths.BASE_DIR!r}); "
                        "os.environ['AOBANA_RUN_CHILD'] = '1'; "
                        f"os.environ['AOBANA_FLAT_COMPANION_ROOTS'] = {json.dumps(sorted(paths._FLAT_COMPANION_ROOTS))!r}; "
                        f"runpy.run_module({module!r}, run_name='__main__', alter_sys=True)")
    return [sys.executable, "-c", source_bootstrap] + list(args)


def _failure_reason(lines, code=None):
    if code is not None and code in (-9, 137):
        return "killed"
    for line in reversed(lines):
        match = re.match(r"(?:[A-Za-z_]\w*\.)*([A-Za-z_]\w*): (.*)", line)
        if not match:
            continue
        name, message = match.group(1), match.group(2).casefold()
        if "disk is full" in message or "errno 28]" in message or "winerror 112]" in message:
            return "disk_full"
        if name == "OperationalError" and ("readonly database" in message or "database is locked" in message
                                           or "database table is locked" in message or "unable to open database" in message):
            return "db_write"
        if name == "PermissionError" and re.search(r"\.db(?:-\w+)?'", message):
            return "db_write"
        if name in ("WorkerLost", "BrokenProcessPool", "MemoryError"):
            return "killed"
        if name.endswith(("Error", "Exception")):
            return None
    return None


def _pump(proc, handle, tail=None):
    try:
        for line in proc.stdout:
            if tail is not None and not line.startswith("{"):
                tail.append(line.rstrip("\r\n"))
            handle(line.rstrip("\r\n"))
    except BaseException:
        proc.kill()
        raise
    finally:
        proc.stdout.close()
    return proc.wait()


def _event(line):
    try:
        ev = json.loads(line)
    except ValueError:
        ev = None
    if not isinstance(ev, dict) or not isinstance(ev.get("type"), str):
        return {"type": "malformed", "text": line}
    if ev["type"] == "repaired":
        # A store the child took back: the notice shows on every tab, as the server's own
        _repaired_notices([ev])
    return ev


def _log(state, text):
    if not text.strip():
        return
    state["log"].append(text)
    del state["log"][:-200]
    state["log_seq"] = state.get("log_seq", 0) + 1


def _clear_stale_for_rebuild():
    from aobana.search import result_cache
    result_cache.clear_result_cache()
    for name in ("media_cache.json", "media_inner.json.gz", "coverage_cache.json", "outdated_cache.json", "library_summary.json", "library_figures.json", "line_firsts.json", "title_runs.json", "estimate.json"):
        try:
            os.remove(_beside_db(name))
        except OSError:
            pass
    logs = paths.logs_dir()
    for entry in (os.listdir(logs) if os.path.isdir(logs) else []):
        p = os.path.join(logs, entry)
        try:
            shutil.rmtree(p) if os.path.isdir(p) and not os.path.islink(p) else os.remove(p)
        except OSError:
            pass
    with _LOCK:
        _log(_STATE, "REBUILD: saved searches, library summaries and logs/ cleared")


def _search_reset():
    try:
        from aobana.search.engine import reset_caches
        reset_caches()
    except Exception:
        pass


def _search_index_run(running):
    try:
        from aobana.search.engine import index_run
        index_run(running)
    except Exception:
        pass


def _carry_audio_places(before, db):
    from aobana.indexing import audio_names
    renames = audio_names.renamed_since(before, db)
    if renames is None:
        _carry_note("Audiobook places not moved yet: the audiobook index could not be read")
        return False
    if not renames:
        return True
    try:
        from aobana.server.reader import reader_state
        moved = reader_state.carry_audio_books(renames)
    except Exception as e:
        _carry_note(f"Audiobook places not moved to their new names ({type(e).__name__}: {e})")
        return False
    _carry_note(f"{len(renames)} audiobook(s) renamed; reading places moved: {moved}")
    return True


def _carry_note(text):
    with _LOCK:
        if isinstance(_STATE.get("log"), list):
            _log(_STATE, text)
            return
    print(text, flush=True)


def carry_kept_audio_names():
    from aobana.indexing import audio_names
    from aobana.indexing.run_control import writer_active
    kept = audio_names.kept()
    db = paths.audio_db()
    with _LOCK:
        if _STATE.get("running"):
            return
    if writer_active(db):
        return
    if not kept:
        try:
            from aobana.server.reader import reader_state
            reader_state.carry_unseen_audio_names(audio_names.unseen(db))
        except (OSError, ValueError) as e:
            _carry_note(f"Audiobook places not moved to their new names ({type(e).__name__}: {e})")
        return
    if _carry_audio_places(kept, db) and audio_names.settled(kept, db):
        audio_names.keep({})


def _run(stages, outdated=False, tables=False, allow_removal=False):
    with keep_awake.held():
        _run_stages(stages, outdated, tables, allow_removal)


def _run_stages(stages, outdated=False, tables=False, allow_removal=False):
    _release_handles()
    if not _STATE.get('run_id'):
        _set(run_id=uuid.uuid4().hex)
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1",
               AOBANA_STOP_FILE=_stop_file("index"), AOBANA_RUN_ID=_STATE["run_id"])
    cleared = False
    _search_index_run(True)
    try:
        for stage, script in stages:
            # Stop pressed as the last stage ended: no next stage starts, and none deletes its index
            if _STATE.get("stopping") or os.path.exists(_stop_file("index")):
                _set(stopped=True)
                break
            _set(stage=stage, done=0, total=0, current="", phase="", rate_from=None, weights=None, remaining=None,
                 after=None, left_seen=None)
            from aobana.indexing import rebuild as rebuilding
            root, media, db = _stage_inputs(stage)
            from aobana.indexing import audio_names
            books_before = audio_names.before(db) if media == "audio" and not tables else {}
            # Written down before the run: its first commit already holds the new names
            if books_before:
                audio_names.keep(books_before)
            allow = allow_removal
            if allow_removal and _STATE.get("removal_expect", {}).get(stage) is not None:
                allow = int(_STATE["removal_expect"][stage])
            rebuild = not tables and rebuilding.wanted(db, media) and _rebuild_can_read(root, media, db, allow)
            if rebuild:
                _release_handles()
                rebuilding.drop_old(db)
                if media == "subs":
                    from aobana.indexing import pending_reindex
                    try:
                        os.remove(pending_reindex.state_path())
                    except FileNotFoundError:
                        pass
                if not cleared:
                    cleared = True
                    _clear_stale_for_rebuild()
                with _LOCK:
                    _log(_STATE, f"REBUILD {media}: the old index was deleted; every file is read into a new one")
            args = [JSONL_FLAG] + (["--tables"] if tables else ["--outdated"] if outdated and not rebuild else [])
            if allow_removal and not tables:
                shown = _STATE.get("removal_expect", {}).get(stage)
                args.append(ALLOW_REMOVAL_FLAG if shown is None else f"{ALLOW_REMOVAL_FLAG}={int(shown)}")
            owned = OwnedProcess(_child_cmd(script, args), env, paths.BASE_DIR, _stop_file('index'))
            _set(writer_pid=owned.proc.pid, writer_identity=owned.identity)
            from aobana.indexing.run_control import process_identity
            try:
                with open(_run_marker(), 'w', encoding='utf-8') as marker:
                    json.dump(dict(run_id=_STATE['run_id'], pid=os.getpid(), identity=process_identity(os.getpid()),
                        writer_pid=owned.proc.pid, writer_identity=owned.identity, stages=_STATE.get('stages'),
                        started_at=_STATE.get('started_at'), outdated=outdated, tables=tables), marker)
            except OSError:
                pass
            tail = collections.deque(maxlen=60)
            try:
                code = _pump(owned.proc, lambda line: _read_line(stage, line), tail)
            except BaseException:
                owned.terminate()
                raise
            finally:
                forced = owned.forced
                owned.close()
            _search_reset()
            if books_before and _carry_audio_places(books_before, db) and (
                    (code == 0 and not forced and not _STATE.get("stopped")) or audio_names.settled(books_before, db)):
                audio_names.keep({})
            if forced:
                _set(stopped=True, forced=True, phase='rollback')
            if code != 0:
                _set(error=f"{script} exited with code {code}", error_reason=None if forced else _failure_reason(tail, code))
                break
            if _STATE.get("stopped"):
                break
    except Exception as e:
        _set(error=f"{type(e).__name__}: {e}", error_reason=_failure_reason([f"{type(e).__name__}: {e}"]))
    finally:
        _search_reset()
        _search_index_run(False)
        _set(running=False, stopping=False, stage="done", current="", finished_at=time.time())
        _clear_stop("index")
        invalidate_summaries()
        invalidate_inventory()
        _FIG_STALE["stale"] = True
        seconds = time.time() - (_STATE.get("started_at") or time.time())
        if seconds > LONG_TASK_SECONDS:
            _add_notice("index", seconds, stopped=bool(_STATE.get("stopped")), error=_STATE.get("error"))
        try:
            from pathlib import Path
            if _STATE.get('error') and not _STATE.get('forced'):
                marker = Path(_run_marker())
                doc = json.loads(marker.read_text(encoding='utf-8'))
                doc['error'] = _STATE['error']
                marker.write_text(json.dumps(doc), encoding='utf-8')
            elif not _STATE.get('forced'):
                from aobana.indexing.run_control import process_identity
                ran = set(_STATE.get('stages') or ())
                for marker in Path(paths.companion('.index-runs')).parent.glob('.index_run-*.json'):
                    try:
                        doc = json.loads(marker.read_text(encoding='utf-8'))
                        other_live = (doc.get('pid') and doc['pid'] != os.getpid()
                                      and process_identity(doc['pid']) == doc.get('identity'))
                        covered = (not _STATE.get('stopped') and not other_live
                                   and set(doc.get('stages') or (s for s, _ in _STAGES)) <= ran)
                        if doc.get('run_id') == _STATE.get('run_id') or covered:
                            marker.unlink()
                    except (OSError, ValueError):
                        pass
        except (OSError, ValueError):
            pass
        try:
            from aobana.search.media_tab import warm_media_library
            threading.Thread(target=warm_media_library, daemon=True).start()
        except Exception:
            pass


def _read_line(stage, line):
    ev = _event(line)
    with _LOCK:
        try:
            _index_event(stage, ev)
        except (KeyError, TypeError, ValueError) as e:
            _log(_STATE, f"Unreadable progress line ({type(e).__name__}): {line}")


def _index_event(stage, ev):
    kind = ev["type"]
    if kind not in ("progress", "heartbeat", "total") and isinstance(ev.get("text"), str):
        _log(_STATE, ev["text"])
    if kind == 'heartbeat':
        if ev.get('run_id') == _STATE.get('run_id'):
            _STATE.update({k: ev[k] for k in ('phase','phase_done','phase_total','prepared_done',
                'committed_done','elapsed','remaining') if k in ev})
            if isinstance(ev.get('remaining'), (int, float)):
                _STATE['left_seen'] = (float(ev['remaining']), time.time())
    elif kind == "total":
        _STATE.update(total=int(ev["total"]), phase="")
    elif kind == "phase":
        if "done" in ev:
            _STATE.update(phase=str(ev["phase"]), done=int(ev["done"]), total=int(ev["total"]))
        else:
            _STATE.update(phase=str(ev["phase"]), done=0, total=0, current="")
    elif kind == "progress":
        done = int(ev["done"])
        weights = (float(ev["weight_done"]), float(ev["weight_total"]), time.time()) if "weight_total" in ev else None
        if not _STATE.get("rate_from") or done < _STATE["rate_from"][1]:
            _STATE["rate_from"] = (time.time(), done, weights[0] if weights else None)
        _STATE.update(done=done, total=int(ev["total"]), current=str(ev["file"]), weights=weights,
                      after=float(ev["after"]) if isinstance(ev.get("after"), (int, float)) else None)
    elif kind == "skipped_clash":
        _STATE["skipped_clash"].append(str(ev["file"]))
    elif kind == "ignored_other":
        _STATE["ignored_other"][stage] = int(ev["count"])
    elif kind == "filtered":
        _STATE["filtered"][stage] = int(ev["count"])
    elif kind == "failed":
        _STATE["failed"].append(f"{ev['file']}: {ev['error']}")
    elif kind == "removal_held":
        _STATE["removal_held"][stage] = {"gone": int(ev["gone"]), "indexed": int(ev["indexed"]),
                                         "changed": bool(ev.get("changed"))}
    elif kind == "root_missing":
        _STATE["root_missing"].append(stage)
    elif kind == "root_not_set":
        _STATE["root_not_set"].append(stage)
    elif kind == "stopped":
        _STATE["stopped"] = True
    elif kind == "json_unsupported":
        _STATE["json_unsupported"] = int(ev["count"])
    elif kind == "summary":
        _STATE["results"][stage] = {"unchanged": int(ev["unchanged"]), "indexed": int(ev["indexed"]),
                                    "removed": int(ev["removed"])}


_ASTATE = {"running": False}
FILTERABLE = ("bilingual", "other_language", "language_review", "image_only", "drm", "garbled", "unreadable", "unsupported", "html_error", "no_japanese", "empty_or_wall")


def analysis_status():
    with _LOCK:
        return {k: (list(v) if isinstance(v, list) else v) for k, v in _ASTATE.items()}


def start_analysis(only=None):
    if paths.db_dir_missing() or only == "manga" and len(paths.media_roots(only)) <= 1:
        return False
    media = paths.media_state()
    on = [m for m in MEDIA_ANALYSED
          if media[_STAGE_MEDIA[m]] and (m in ('subs', 'epub', 'custom') or len(paths.media_roots(m)) > 1)]
    if only in MEDIA_ANALYSED:
        if only not in on:
            return False
    elif not on:
        return False
    else:
        only = on[0] if len(on) == 1 else None
    with _LOCK, coverage.start_lock():
        if _ASTATE.get("running") or _STATE.get("running") or _STATE.get("moving") or coverage.running():
            return False
        _ASTATE.clear()
        _ASTATE.update(running=True, stage="subs" if only != "epub" else "epub", done=0, total=0, error_reason=None,
                       current="", started_at=time.time(), finished_at=None, error=None, log=[],
                       stopping=False, stopped=False)
    _clear_stop("check")
    _save_analysis_attempt()
    mark_check_asked()
    threading.Thread(target=_run_analysis, args=(only,), daemon=True).start()
    return True


def _read_analysis_line(line):
    ev = _event(line)
    persist = False
    with _LOCK:
        try:
            kind = ev["type"]
            if kind == "check_phase":
                persist = (_ASTATE.get('phase') != ev.get('phase') or
                           time.monotonic()-_ASTATE.get('_saved_at',0) >= 2)
                _ASTATE.update({k:ev[k] for k in ('stage','phase','done','total','elapsed','phase_elapsed',
                    'remaining','workers','cached','files','current') if k in ev})
                if persist:
                    _ASTATE['_saved_at'] = time.monotonic()
            elif kind == "progress":
                _ASTATE.update(done=int(ev["done"]), total=int(ev["total"]), current=str(ev["file"]))
            elif kind == "stage":
                _ASTATE.update(stage=str(ev["stage"]), done=0, total=0, current="")
            elif kind == "total":
                _ASTATE["total"] = int(ev["total"])
            elif kind == "stopped":
                _ASTATE["stopped"] = True
            elif isinstance(ev.get("text"), str):
                _log(_ASTATE, ev["text"])
        except (KeyError, TypeError, ValueError) as e:
            _log(_ASTATE, f"Unreadable progress line ({type(e).__name__}): {line}")
    if persist:
        _save_analysis_attempt()


def _run_analysis(only, keep_running=False):
    with keep_awake.held():
        return _run_analysis_steps(only, keep_running)


def _run_analysis_steps(only, keep_running=False):
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1",
               AOBANA_STOP_FILE=_stop_file("check"))
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    cmd = _child_cmd("aobana.indexing.analyser", [JSONL_FLAG] + (["--only", only] if only else []))
    try:
        proc = subprocess.Popen(cmd, cwd=paths.BASE_DIR, env=env, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, encoding="utf-8", errors="replace",
                                creationflags=flags)
        tail = collections.deque(maxlen=60)
        if _pump(proc, _read_analysis_line, tail) != 0:
            with _LOCK:
                _ASTATE.update(error=f"analyser.py exited with code {proc.returncode}",
                               error_reason=_failure_reason(tail, proc.returncode))
    except Exception as e:
        with _LOCK:
            _ASTATE["error"] = f"{type(e).__name__}: {e}"
    finally:
        invalidate_inventory()
        invalidate_summaries()
        if not keep_running:
            with _LOCK:
                _ASTATE.update(running=False, stopping=False, current="", finished_at=time.time())
            _save_analysis_attempt()
            _clear_stop("check")
        seconds = time.time() - (_ASTATE.get("started_at") or time.time())
        if not keep_running and seconds > LONG_TASK_SECONDS:
            _add_notice("check", seconds, stopped=bool(_ASTATE.get("stopped")), error=_ASTATE.get("error"))
        if not keep_running:
            threading.Thread(target=_keep_check_history, name="check-history", daemon=True).start()


def _keep_check_history():
    try:
        check_view()
    except Exception:
        # The page builds it again when it asks; a Check never fails for its history
        pass


def _report_path():
    return paths.companion('analysis.json')


def _save_analysis_attempt():
    path = _beside_db('analysis-attempt.json')
    with _LOCK:
        state = {k: _ASTATE.get(k) for k in ('running', 'stopped', 'started_at', 'finished_at', 'stage',
            'phase','done','total','elapsed','phase_elapsed','remaining','workers','cached','files','error','encoding_results')}
    tmp = None
    try:
        paths.make_dirs(os.path.dirname(path))
        tmp = f'{path}.{os.getpid()}.{threading.get_ident()}.tmp'
        with open(tmp, 'w', encoding='utf-8') as out:
            json.dump(state, out)
        paths.replace_file(tmp, path)
    except OSError:
        if tmp:
            paths.discard(tmp)


def analysis_report(with_key=False):
    try:
        with open(_report_path(), encoding="utf-8") as fh:
            raw = fh.read()
            report = json.loads(raw)
        report['selection_generation'] = report.get('generation') or 'legacy-' + hashlib.sha256(raw.encode('utf-8')).hexdigest()
        if with_key:
            report['findings_key'] = findings_key(report)
        saved = {(r['media'], name_key(r['name'])):r for r in filtered_rows(paths.filtered_list())}
        from aobana.indexing import audiobook_move
        shows = audiobook_move.kept_as_shows()
        if shows:
            report['items'] = [i for i in report.get('items', []) if i.get('reason') != 'audiobook'
                               or name_key(i['name']) not in shows]
        for item in report.get('items', []):
            item['filtered'] = (item['media'],name_key(item['name'])) in saved
        for group in report.get('groups', []):
            for member in group['members']:
                member['saved'] = saved.get((group['media'], name_key(member['name'])))
        report['recheck'] = [i for i in report.get('recheck', [])
                             if (row := saved.get((i['media'], name_key(i['name'])))) and row['reason'] == i['saved']
                             and row.get('reviewed') != i['mark']]
        if report.get('repair', {}).get('items'):
            report['repair']['items'] = _repair_still_due(report['repair']['items'], saved)
        from aobana.indexing import pending_reindex
        try:
            queued = pending_reindex.load()['items']
            report['pending_refresh'] = len(queued)
            report['pending_items'] = [dict(name=i['name'], reason=i.get('reason', '')) for i in queued]
        except (OSError,ValueError):
            report['pending_refresh_error'] = True
        try:
            with open(_beside_db('analysis-attempt.json'), encoding='utf-8') as attempt:
                report['last_attempt'] = json.load(attempt)
        except (OSError, ValueError):
            pass
        return report
    except (OSError, ValueError):
        return None


def has_report():
    return os.path.isfile(_report_path())


def view_path():
    return _beside_db('analysis.view.jsonl')


def replace_retrying(tmp, path):
    for attempt in range(60):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if attempt == 59:
                raise
            time.sleep(0.5)


def needs_exclusion(group, member, keeper):
    saved = member.get('saved')
    return member['name'] != keeper and (not saved or saved['reason'] == 'duplicate' and saved.get('keep') != keeper)


_VIEW = {'key': None, 'header': None}
_VIEW_LOCK = threading.Lock()
_AN_MEDIA = MEDIA_ANALYSED


def _view_key():
    from aobana.indexing import audiobook_move
    from aobana.indexing import pending_reindex
    from aobana.indexing import run_control
    db = paths.subs_db()
    files = (_report_path(), paths.filtered_list(), str(pending_reindex.state_path()), audiobook_move.kept_path())
    key = json.loads(json.dumps([_identity(p) for p in files + (db, db + '-wal')]))
    # While a run writes subs.db the view keeps the subs.db it was built from, or every batch would
    # rebuild it; the run's end reloads the Check (library.js), and the writer gone, the key moves on
    held = _VIEW['key']
    if held and run_control.writer_active(db):
        key[len(files):] = held[len(files):]
    return key


def _view_token(key):
    return hashlib.sha256(json.dumps(key).encode('utf-8')).hexdigest()[:16]


def _clean_view_tmps(path):
    folder = os.path.dirname(os.path.abspath(path))
    pattern = re.compile(re.escape(os.path.basename(path)) + r'\.\d+\.tmp')
    try:
        names = os.listdir(folder)
    except OSError:
        return
    for name in names:
        if pattern.fullmatch(name):
            try:
                os.remove(os.path.join(folder, name))
            except OSError:
                pass


def check_view():
    from aobana.server.library import check_view as view
    with _VIEW_LOCK:
        for _ in range(3):
            key = _view_key()
            if _VIEW['key'] == key:
                return _VIEW['header']
            if not has_report():
                _VIEW.update(key=key, header=None)
                return None
            try:
                header = view.read_header(view_path())
            except (OSError, ValueError):
                header = None
            # A view of another shape (an older app's, before the folders and the history) is built again too
            if not header or header.get('key') != key or 'findings_key' not in (header.get('report') or {'findings_key': None}) \
                    or header.get('format') != view.VIEW_FORMAT:
                vp = view_path()
                _clean_view_tmps(vp)
                flags = subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0
                try:
                    out = subprocess.run(_child_cmd('aobana.server.library.check_view', ['--view', json.dumps(key)]),
                                         cwd=paths.BASE_DIR, capture_output=True, encoding='utf-8', errors='replace',
                                         timeout=900, creationflags=flags, env=dict(os.environ, PYTHONIOENCODING='utf-8'))
                except (OSError, subprocess.SubprocessError) as error:
                    _clean_view_tmps(vp)
                    raise RuntimeError(f'{type(error).__name__}: {error}') from error
                if out.returncode != 0:
                    _clean_view_tmps(vp)
                    raise RuntimeError((out.stdout.strip().splitlines() or [f'exit {out.returncode}'])[-1])
                try:
                    header = view.read_header(vp)
                except (OSError, ValueError) as error:
                    raise RuntimeError(f'{type(error).__name__}: {error}') from error
            if header.get('key') == key == _view_key():
                header['token'] = _view_token(key)
                _VIEW.update(key=key, header=header)
                return header
        raise RuntimeError('the check results kept changing while they were read')


def _view_parts(header, name, media_on):
    if not header:
        return []
    if name in ('pending', 'reindex'):
        keys = [name] if 'subs' in media_on else []
    elif name in ('recheck', 'recheck-dups'):
        keys = [f'{name}:{media}' for media in _AN_MEDIA if media in media_on]
    elif name.startswith(('find:', 'dup:')) and name.split(':')[1] in media_on:
        keys = [name]
    else:
        keys = []
    return [header['sections'][k] for k in keys if k in header['sections']]


def view_section_rows(header, name):
    from aobana.server.library import check_view as view
    section = (header or {}).get('sections', {}).get(name)
    return view.read_rows(view_path(), section, 0, section['count']) if section else []


def _rechecked(header, media_on):
    return {k for name in ('recheck', 'recheck-dups') for part in _view_parts(header, name, media_on)
            for k in part.get('keys', [])}


_SAVED = {'key': None, 'sections': {}}


def _saved_sections():
    inventory = (_identity(paths.filtered_list()), json.dumps(_figures_key()))
    with _LOCK:
        key = (inventory, _INVENTORY['key'] == inventory, _INVENTORY['generation'])
        if _SAVED['key'] == key:
            return _SAVED['sections']
    from aobana.server.library import check_view as view
    sections = {}
    for row in filtered_list():
        sections.setdefault(f"saved:{row['media']}:{row['reason']}", []).append(row)
    # In folders, as the Check's own lists: each list by folder, the largest first
    folders = {}
    for name, rows in sections.items():
        folders[name] = dict(zip((r['name'] for r in rows), view.folder_keys([r['name'] for r in rows])))
        sections[name] = view._by_folder(rows, lambda r: r['name'])[0]
    with _LOCK:
        _SAVED.update(key=key, sections=sections, folders=folders)
    return sections


def _saved_rows(name, rechecked):
    rows = _saved_sections().get(name, [])
    return [r for r in rows if f"{r['media']}\t{r['name']}" not in rechecked] if rechecked else rows


# The page draws a list's first five folders (library_check.js, AN_FOLDERS_FIRST)
SAVED_FOLDERS_FIRST = 5


def _saved_folders(name, rows):
    _saved_sections()
    with _LOCK:
        key_of = (_SAVED.get('folders') or {}).get(name, {})
    folders = []
    for start, key in enumerate(key_of.get(r['name'], '') for r in rows):
        if folders and folders[-1][0] == key:
            folders[-1][1] += 1
            folders[-1][4] += 1
        else:
            folders.append([key, 1, start, start, 1])
    return folders


def analysis_summary(media_on):
    header = check_view()
    token = _view_token(_VIEW['key'])
    report = None
    if header and header.get('report'):
        report = dict(header['report'], sections={})
        names = ['pending', 'reindex', 'recheck-dups', 'recheck'] + [k for k in header['sections'] if k.startswith(('find:', 'dup:'))]
        for name in names:
            parts = _view_parts(header, name, media_on)
            count = sum(p['count'] for p in parts)
            if not count:
                continue
            entry = {'count': count}
            for field in ('ids', 'keys', 'groups'):
                if any(field in p for p in parts):
                    entry[field] = [x for p in parts for x in p.get(field, [])]
            if any('size' in p for p in parts):
                entry['size'] = sum(p.get('size', 0) for p in parts)
            # A list's folders, each with where its rows start in the list (the parts one after another),
            # then where its ticks start in the list's ids or keys and how many: a folder's own box
            if all('folders' in p for p in parts):
                entry['folders'], at, picks = [], 0, 0
                for p in parts:
                    start = at
                    for folder, n, *ticks in p['folders']:
                        n_picks = ticks[0] if ticks else n
                        entry['folders'].append([folder, n, start, picks, n_picks])
                        start += n
                        picks += n_picks
                    at += p['count']
            report['sections'][name] = entry
        try:
            with open(_beside_db('analysis-attempt.json'), encoding='utf-8') as attempt:
                report['last_attempt'] = json.load(attempt)
        except (OSError, ValueError):
            pass
    rechecked = _rechecked(header, media_on)
    saved, total = [], 0
    for name in _saved_sections():
        rows = _saved_rows(name, rechecked)
        total += len(rows)
        if rows:
            # A left-out list's first folders, as its keys: the rest when the page asks (analysis_folders), so
            # the first answer stays small however many folders the list has
            folders = _saved_folders(name, rows)
            saved.append({'key': name, 'media': name.split(':')[1], 'reason': name.split(':', 2)[2], 'count': len(rows),
                          'folders': folders[:SAVED_FOLDERS_FIRST], 'folders_n': len(folders)})
    if report is not None:
        report['changes'] = shown_changes(header.get('changes'), media_on)
    return {'report': report, 'filtered': {'count': total, 'sections': saved}, 'view': token}


def shown_changes(changes, media_on):
    if not changes:
        return changes
    counts, joined = {}, {}
    for key, pair in (changes.get('counts') or {}).items():
        name, _, media = key.partition(':')
        if name in ('recheck', 'recheck-dups'):
            if media in media_on:
                total = joined.setdefault(name, [0, 0])
                total[0] += pair[0]
                total[1] += pair[1]
        else:
            counts[key] = pair
    counts.update({name: pair for name, pair in joined.items() if pair[0] != pair[1]})
    return {'files': changes.get('files') or {}, 'counts': counts}


def _current_header(token):
    key = _view_key()
    with _VIEW_LOCK:
        if _VIEW['key'] != key or _view_token(key) != token:
            return False, None
        return True, _VIEW['header']


def analysis_page(name, start, media_on, token, size=200):
    from aobana.server.library import check_view as view
    current, header = _current_header(token)
    if not current:
        return None
    if name.startswith('saved:'):
        return _saved_rows(name, _rechecked(header, media_on))[start:start + size]
    out = []
    for part in _view_parts(header, name, media_on):
        if start >= part['count']:
            start -= part['count']
            continue
        out += view.read_rows(view_path(), part, start, size - len(out))
        start = 0
        if len(out) >= size:
            break
    return out


def analysis_folders(name, media_on, token):
    current, header = _current_header(token)
    if not current or not name.startswith('saved:'):
        return None
    return _saved_folders(name, _saved_rows(name, _rechecked(header, media_on)))


def analysis_keys(name, media_on, token):
    current, header = _current_header(token)
    if not current or not name.startswith('saved:'):
        return None
    return [f"{r['media']}\t{r['name']}" for r in _saved_rows(name, _rechecked(header, media_on))]


def _repair_still_due(items, saved):
    from contextlib import closing
    db = paths.subs_db()
    if not os.path.isfile(db):
        return []
    names = json.dumps([i['name'] for i in items], ensure_ascii=False)
    try:
        with closing(sqlite3.connect(Path(db).resolve().as_uri() + '?mode=ro', uri=True)) as conn:
            now = {r[0]: (r[1], r[2], str(r[3])) for r in conn.execute(
                'SELECT s.relpath, s.id, s.file_hash, s.indexed_at FROM json_each(?) j '
                'JOIN sources s ON s.relpath = j.value', (names,))}
    except sqlite3.Error:
        return items
    seen = {}
    if any('indexed_at' not in i for i in items):
        from aobana.indexing.analyser import cache_path
        try:
            with closing(sqlite3.connect(Path(cache_path()).resolve().as_uri() + '?mode=ro', uri=True)) as cache:
                seen = {r[0]: r[1] for r in cache.execute('SELECT source_id, indexed_at FROM stored')}
        except sqlite3.Error:
            pass
    due = []
    for item in items:
        if ('subs', name_key(item['name'])) in saved:
            continue
        row = now.get(item['name'])
        if row is None or row[:2] != (item.get('source_id'), item.get('indexed_hash')):
            continue
        at = item['indexed_at'] if 'indexed_at' in item else seen.get(item.get('source_id'))
        if at is None or at == row[2]:
            due.append(item)
    return due


def save_subtitle_refresh(doc):
    with _LOCK:
        if _STATE.get('running') or _STATE.get('moving') or _ASTATE.get('running'):
            raise ValueError('busy')
        from aobana.indexing import pending_reindex
        return pending_reindex.save(doc)


_BACKUPS_LOCK = threading.Lock()


def _encoding_backups():
    with _BACKUPS_LOCK:
        return _move_old_backups()


def _move_old_backups():
    target = Path(paths.backups_dir('encoding'))
    old = Path(paths.logs_dir()) / 'encoding-backups'
    if old.is_dir():
        for source in sorted(p for p in old.rglob('*') if p.is_file()):
            dest = target / source.relative_to(old)
            dest.parent.mkdir(parents=True, exist_ok=True)
            if dest.exists():
                if dest.read_bytes() != source.read_bytes():
                    continue
                source.unlink()
            else:
                shutil.move(str(source), str(dest))
        for folder in sorted((p for p in old.rglob('*') if p.is_dir()), reverse=True):
            try:
                folder.rmdir()
            except OSError:
                pass
        try:
            old.rmdir()
        except OSError:
            pass
    from aobana.indexing.encoding_repair import migrate_backups
    migrate_backups(target)
    return target


def move_encoding_backups():
    try:
        _encoding_backups()
    except OSError:
        pass


def start_encoding_repair(report):
    left_out = {name_key(r['name']) for r in filtered_rows(paths.filtered_list()) if r.get('media') == 'subs'}
    items = [i for i in report.get('items',[]) if i.get('media')=='subs' and i.get('reason')=='encoding'
             and name_key(i.get('name','')) not in left_out]
    root = report.get('roots',{}).get('subs')
    if not root or not paths.same_roots(root, paths.roots_value('subs')):
        raise ValueError('stale_report')
    with _LOCK:
        if _STATE.get('running') or _STATE.get('moving') or _ASTATE.get('running'):
            raise ValueError('busy')
        _ASTATE.clear()
        _ASTATE.update(running=True,stage='subs',phase='encoding',done=0,total=len(items),current='',
            started_at=time.time(),finished_at=None,error=None,log=[],stopping=False,stopped=False,
            encoding_results=[])
    _clear_stop('check')
    _save_analysis_attempt()
    threading.Thread(target=_run_encoding_repair,args=(root,items,report.get('only')),daemon=True).start()
    return True


# encoding_repair.convert's reasons as the codes the page has a string for (an_encoding_err_<code>);
# they reached the page as these English sentences
_ENCODING_ERRORS = {
    'Invalid encoding repair root': 'moved', 'Invalid encoding repair source': 'moved',
    'Encoding repair source changed': 'changed', 'Encoding repair source changed before replacement': 'changed',
    'read_only': 'read_only', 'Unsupported encoding repair': 'unsupported',
    'Ambiguous CP932 byte mapping': 'ambiguous', 'Damaged subtitle text': 'damaged',
    'Encoding round trip failed': 'round_trip', 'Subtitle content changed during conversion': 'round_trip',
}


def _encoding_error(error):
    if isinstance(error, FileNotFoundError):
        return 'missing'
    if isinstance(error, OSError):
        return 'write_failed'
    # 'failed': a cause with no string of its own; the row under the heading adds nothing
    return _ENCODING_ERRORS.get(str(error), 'failed') if isinstance(error, ValueError) else 'failed'


def _run_encoding_repair(root,items,only=None):
    from aobana.indexing.encoding_repair import convert
    from aobana.indexing.run_control import WriterLease
    results=[]
    try:
        with WriterLease(paths.subs_db()):
            backups = _encoding_backups()
            for i,item in enumerate(items,1):
                if os.path.exists(_stop_file('check')):
                    with _LOCK: _ASTATE['stopped']=True
                    break
                try:
                    result=convert(root,item,backups)
                except (OSError,ValueError,KeyError) as error:
                    result={'name':item.get('name',''),'status':'failed','error':_encoding_error(error)}
                results.append(result)
                if result['status'] == 'converted':
                    from aobana.indexing import pending_reindex
                    pending_reindex.converted(root,item['name'],item['details']['sha'],result['sha'])
                with _LOCK:
                    _ASTATE.update(done=i,current=item.get('name',''),encoding_results=list(results))
        if not _ASTATE.get('stopped'):
            _run_analysis(only,keep_running=True)
    except Exception as error:
        with _LOCK: _ASTATE['error']=f'{type(error).__name__}: {error}'
    finally:
        with _LOCK:
            _ASTATE.update(running=False,stopping=False,finished_at=time.time(),current='',encoding_results=results)
        _save_analysis_attempt()
        _clear_stop('check')


def audiobook_move_state():
    from aobana.indexing import audiobook_move
    folder, why = audiobook_move.ready()
    audio = audiobook_move.audio_target() if folder else None
    return {'folder': folder, 'why': why, 'pending': audiobook_move.pending(), 'audio_folder': audio,
            'other_disk': bool(folder) and audiobook_move.other_disk(paths.media_roots('subs'), folder)}


def _audiobook_action(work):
    with _LOCK:
        if _STATE.get('running') or _STATE.get('moving') or _ASTATE.get('running'):
            return 'busy', None
        _STATE['moving'] = True
    try:
        from aobana.indexing.run_control import writer_active
        if any(writer_active(_stage_inputs(stage)[2]) for stage, _ in _STAGES):
            return 'busy', None
        return None, work()
    except (ValueError, OSError) as error:
        return str(error), None
    finally:
        with _LOCK:
            _STATE.pop('moving', None)
            _FIG_STALE['stale'] = True
        invalidate_inventory()


def move_to_audiobooks(report):
    from aobana.indexing import audiobook_move
    root = report.get('roots', {}).get('subs')
    if not root or not paths.same_roots(root, paths.roots_value('subs')):
        return 'stale_report', None
    return _audiobook_action(lambda: audiobook_move.move(report.get('items') or [], root))


def move_audiobooks_back():
    from aobana.indexing import audiobook_move
    return _audiobook_action(audiobook_move.move_back)


def keep_audiobooks_as_shows(names):
    from aobana.indexing import audiobook_move
    return _audiobook_action(lambda: {'kept': audiobook_move.keep_as_shows(names)})


def _write_filtered(rows):
    write_filtered_rows(paths.filtered_list(), rows)
    invalidate_inventory()
    invalidate_summaries()


def _source_place(media, relative):
    source = paths.resolve_media_path(media, relative) if media in _DISK_MEDIA else None
    root = next((folder for folder in paths.media_roots(media)
                 if source and _inside(source, os.path.realpath(folder))), None) if media in _DISK_MEDIA else None
    if root is None and media in _DISK_MEDIA:
        root = next(iter(paths.media_roots(media)), None)
    return root, source


def _read_filtered_list():
    out = []
    for r in _left_out_shown():
        root, p = _source_place(r['media'], r['name'])
        out.append(_filtered_evidence(dict(r, exists=bool(p) and os.path.isfile(p)), root, p))
    return out


def _language_evidence(item, report, root, source):
    if item.get('reason') not in ('bilingual', 'other_language', 'language_review'):
        return ''
    counts = {k: item.get(k) for k in ('lines', 'ja', 'zh', 'en')}
    if any(type(v) is not int or v < 0 for v in counts.values()):
        return ''
    sha = item.get('details', {}).get('sha') or None
    st = os.stat(source) if sha else None
    return json.dumps(dict(version=1, method='line_kind', measurement_version=item.get('details',{}).get('measurement_version',report.get('version')),
        check_at=report.get('generated_at'), root=os.path.realpath(root), sha=sha,
        size=st.st_size if st else None, mtime=st.st_mtime_ns if st else None, **counts), ensure_ascii=False)


def _filtered_evidence(row, root, source=None):
    row['language_evidence'] = None
    row['evidence_state'] = 'unavailable'
    try:
        evidence = json.loads(row.get('evidence') or 'null')
    except (ValueError, TypeError):
        return row
    if not isinstance(evidence, dict) or any(type(evidence.get(k)) is not int or evidence[k] < 0 for k in ('lines','ja','zh','en')):
        return row
    row['language_evidence'] = evidence
    row['evidence_state'] = 'historical'
    if not root or not _same_folder(root, evidence.get('root') or ''):
        row['evidence_state'] = 'stale'
    elif source and evidence.get('sha'):
        try:
            st = os.stat(source)
            row['evidence_state'] = 'current' if (st.st_size,st.st_mtime_ns) == (evidence.get('size'),evidence.get('mtime')) else 'stale'
        except OSError:
            pass
    return row


def filter_flagged(ids, generation=None, choices=None):
    with _LOCK:
        if _STATE.get("running") or _STATE.get("moving") or _ASTATE.get("running"):
            return "busy", None
        _STATE["moving"] = True
    try:
        from aobana.indexing.apply_choices import apply
        from aobana.indexing.run_control import WriterLease
        from aobana.indexing import repair
        roots = {media: paths.roots_value(media) for media in ('subs', 'epub', 'custom')}
        with WriterLease(paths.filtered_list()):
            report = analysis_report()
            if not report:
                return 'no_report', None
            if generation != report['selection_generation']:
                return 'stale_report', None
            original = filtered_rows(paths.filtered_list())
            choices = _with_exclusions(report, choices)
            with _LOCK:
                _SAVE.update(running=True, done=0, total=len(choices), started=time.time())
            rows = apply(report, roots, original, report.get('generation'), choices, _save_progress) if choices else list(original)
            # Names keyed both sides: a list written on another system spells them with /
            have = {(r['media'],name_key(r['name'])) for r in rows}
            id_set = set(ids)
            selected = {i['id']:i for i in report.get('items',[]) if i['id'] in id_set}
            if set(selected) != id_set:
                return 'bad_ids', None
            additions = []
            for item in selected.values():
                media = item['media']; root = roots.get(media)
                if item['reason'] not in FILTERABLE or not root or not paths.same_roots(root,report['roots'].get(media)):
                    return 'stale_roots', None
                root, source = _source_place(media, item['name'])
                if not source:
                    return 'stale_inputs', None
                expected = item.get('details',{}).get('sha')
                if expected and repair.digest(source) != expected:
                    return 'stale_inputs', None
                key = (media,name_key(item['name']))
                if key not in have:
                    additions.append(dict(media=media,name=item['name'],reason=item['reason'],keep=item.get('keep',''),
                        date=time.strftime('%Y-%m-%d %H:%M:%S'),origin='manual',
                        evidence=_language_evidence(item,report,root,source)))
                    have.add(key)
            rows += additions
            refused = []
            if rows != original:
                # A name the list cannot hold is refused alone: the other choices are saved and the refused named
                refused = [r for r in rows if not filter_row_allowed(r)]
                if refused:
                    rows = [r for r in rows if filter_row_allowed(r)]
                    if rows == original:
                        return 'bad_filter_name', None
                _write_filtered(rows)
            gone = {(r['media'], name_key(r['name'])) for r in refused}
            before = {(r['media'],r['name']):r for r in original}
            after = {(r['media'],r['name']):r for r in rows}
            return None, dict(filtered=[i for i, item in selected.items() if (item['media'], name_key(item['name'])) not in gone],
                refused=[r['name'] for r in refused],saved=sum(before.get(k) != v for k,v in after.items()),
                included=len(set(before)-set(after)))
    except RuntimeError:
        return 'busy', None
    except (ValueError, OSError, KeyError) as error:
        return str(error), None
    finally:
        with _LOCK:
            _STATE.pop("moving", None)
            _SAVE['running'] = False


def _with_exclusions(report, choices):
    groups = {g['id']: g for g in report.get('groups', [])}
    out = []
    for choice in choices:
        group = groups.get(choice.get('group')) if isinstance(choice, dict) else None
        if not group or 'exclude' in choice:
            out.append(choice)
            continue
        members = group['members']
        if choice.get('keep_all') is True:
            if any((m.get('saved') or {}).get('reason') == 'duplicate' for m in members):
                out.append(choice)
            continue
        keeper = choice.get('keeper', group['keeper'])
        exclude = [m['name'] for m in members if needs_exclusion(group, m, keeper)]
        if exclude or any(m['name'] == keeper and (m.get('saved') or {}).get('reason') == 'duplicate' for m in members):
            out.append(dict(choice, exclude=exclude))
    return out


def save_choices(ids, generation, choices):
    with _LOCK:
        if _STATE.get("running") or _STATE.get("moving") or _ASTATE.get("running"):
            return "busy", None
        _STATE["moving"] = True
        _SAVE.update(running=True, done=0, total=len(choices), started=time.time())
    try:
        flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        result, tail = None, []
        with subprocess.Popen(_child_cmd('aobana.server.library.check_view', ['--save']), cwd=paths.BASE_DIR,
                              env=dict(os.environ, PYTHONIOENCODING='utf-8', PYTHONUNBUFFERED='1'),
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              encoding='utf-8', errors='replace', creationflags=flags) as proc:
            proc.stdin.write(json.dumps(dict(ids=sorted(ids), generation=generation, choices=choices), ensure_ascii=False))
            proc.stdin.close()
            for line in proc.stdout:
                try:
                    message = json.loads(line)
                except ValueError:
                    tail = (tail + [line.strip()])[-5:]
                    continue
                if isinstance(message, dict) and 'progress' in message:
                    _save_progress(*message['progress'])
                elif isinstance(message, dict) and 'result' in message:
                    result = message['result']
        if not result:
            return next((t for t in reversed(tail) if t), f'exit {proc.returncode}'), None
        return result[0], result[1]
    except OSError as error:
        return str(error), None
    finally:
        invalidate_inventory()
        invalidate_summaries()
        with _LOCK:
            _STATE.pop("moving", None)
            _SAVE['running'] = False


_SAVE = {'running': False}


def _save_progress(done, total):
    with _LOCK:
        _SAVE.update(done=done, total=total)


def save_progress():
    with _LOCK:
        out = dict(_SAVE)
    if out.get('started'):
        out['elapsed'] = round(time.time() - out.pop('started'), 1)
    return out


def unfilter(entries):
    with _LOCK:
        if _STATE.get("running") or _STATE.get("moving") or _ASTATE.get("running"):
            return "busy", 0
        _STATE["moving"] = True
    try:
        drop = {(str(m), name_key(str(n))) for m, n in entries}
        from aobana.indexing.run_control import WriterLease
        with WriterLease(paths.filtered_list()):
            rows = filtered_rows(paths.filtered_list())
            kept = [r for r in rows if (r["media"], name_key(r["name"])) not in drop]
            if len(kept) != len(rows):
                _write_filtered(kept)
            return None, len(rows) - len(kept)
    except RuntimeError:
        return 'busy', 0
    except OSError as error:
        return str(error), 0
    finally:
        with _LOCK:
            _STATE.pop("moving", None)


def keep_left_out(entries):
    with _LOCK:
        if _STATE.get("running") or _STATE.get("moving") or _ASTATE.get("running"):
            return "busy", 0
        _STATE["moving"] = True
    try:
        try:
            header = check_view()
        except RuntimeError as error:
            return str(error), 0
        recheck = [row for name in (header or {}).get('sections', {}) if name.startswith('recheck')
                   for row in view_section_rows(header, name)]
        wanted = {(str(m), name_key(str(n))) for m, n in entries}
        found = {(i['media'], name_key(i['name'])): i for i in recheck if (i['media'], name_key(i['name'])) in wanted}
        from aobana.indexing.run_control import WriterLease
        with WriterLease(paths.filtered_list()):
            rows = filtered_rows(paths.filtered_list())
            changed = 0
            for r in rows:
                item = found.get((r['media'], name_key(r['name'])))
                if not item or r['reason'] != item['saved']:
                    continue
                if item['now'] in FILTERABLE:
                    r.update(reason=item['now'], keep='')
                r.update(reviewed=item['mark'], date=time.strftime('%Y-%m-%d %H:%M:%S'))
                changed += 1
            if changed:
                _write_filtered(rows)
            return None, changed
    except RuntimeError:
        return 'busy', 0
    except OSError as error:
        return str(error), 0
    finally:
        with _LOCK:
            _STATE.pop("moving", None)


def estimate(only=None):
    away = paths.db_dir_missing()
    if away:
        return {"media": {}, "db_dir_missing": away}
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    cmd = _child_cmd("aobana.indexing.analyser", ["--estimate"])
    if only in MEDIA_CODED:
        cmd += ["--only", only]
    try:
        out = subprocess.run(cmd, cwd=paths.BASE_DIR, capture_output=True, encoding="utf-8",
                             errors="replace", timeout=300, creationflags=flags,
                             env=dict(os.environ, PYTHONIOENCODING="utf-8"))
        return json.loads(out.stdout.strip().splitlines()[-1])
    except Exception as e:
        return {"error": f"{type(e).__name__}: {e}"}


_SUMMARY = {'key': None, 'data': {}, 'running': False, 'generation': 0}
_INVENTORY = {'key': None, 'rows': [], 'running': False, 'generation': 0}

def _identity(path):
    try:
        st = os.stat(path)
        return (os.path.abspath(path), st.st_mtime_ns, st.st_size, st.st_ino)
    except OSError:
        return (os.path.abspath(path), None)

def invalidate_summaries():
    with _LOCK:
        _SUMMARY['key'] = None
        _SUMMARY['generation'] += 1

def invalidate_inventory():
    with _LOCK:
        _INVENTORY['key'] = None
        _INVENTORY['generation'] += 1

def _summary_key():
    return tuple((_identity(_stage_inputs(st)[2]), _identity(_stage_inputs(st)[2]+'-wal')) for st,_ in _STAGES) + (paths.custom_trim(), paths.custom_ruby())

def summaries():
    key = _summary_key()
    db_paths = [os.path.abspath(_stage_inputs(st)[2]) for st,_ in _STAGES]
    from aobana.indexing.run_control import writer_active
    writing = bool(_STATE.get('running')) or any(writer_active(p) for p in db_paths)
    with _LOCK:
        if _SUMMARY.get('paths') != db_paths:
            _SUMMARY.update(data={},key=None,paths=db_paths)
        if not _SUMMARY['data']:
            try:
                with open(_beside_db('library_summary.json'), encoding='utf-8') as f:
                    saved = json.load(f)
                if saved.get('paths') == [os.path.abspath(_stage_inputs(st)[2]) for st,_ in _STAGES]:
                    _SUMMARY['data'] = saved['data']
            except (OSError, ValueError, KeyError):
                pass
        updating = _SUMMARY['key'] != key or writing
        if updating and not _SUMMARY['running'] and not writing:
            _SUMMARY['running'] = True
            threading.Thread(target=_refresh_summary, args=(key, _SUMMARY['generation']), daemon=True).start()
        return dict(_SUMMARY['data'], updating=updating)

def _refresh_summary(key, generation):
    tmp = None
    data = {'needs': {st: [] for st,_ in _STAGES}}
    unknown_needs = False
    busy = False
    with _LOCK:
        previous = dict(_SUMMARY['data'])
    try:
        for st,_ in _STAGES:
            name = 'books' if st == 'epub' else st
            db = _stage_inputs(st)[2]
            if not os.path.isfile(db):
                data[name+'_indexed'] = {'files': 0, 'rows': 0}
                data[name+'_outdated'] = 0
                continue
            try:
                try:
                    missing_ok = _summarize_db(st, name, db, data)
                except sqlite3.OperationalError:
                    if not _roll_back_cut_write(db):
                        raise
                    missing_ok = _summarize_db(st, name, db, data)
                if not missing_ok:
                    unknown_needs = True
            except sqlite3.OperationalError as error:
                data[name+'_indexed'] = previous.get(name+'_indexed') or {'files': 0, 'rows': 0}
                data[name+'_outdated'] = previous.get(name+'_outdated', 0)
                data['needs'].pop(st, None)
                # A lock (an index run saving) is not damage: the last figures, unmarked, not saved to
                # disk, and tried again at the next request; any other failure is marked and settles
                if index_busy(error):
                    busy = unknown_needs = True
                else:
                    data[name+'_unreadable'] = True
            except Exception as error:
                # Damaged database or unexpected error: printed once, last figures kept and marked,
                # other media still refreshed and the retry loop stops
                if not isinstance(error, sqlite3.DatabaseError):
                    print(f'library summary failed for {name}: {type(error).__name__}: {error}', file=sys.stderr, flush=True)
                data[name+'_indexed'] = previous.get(name+'_indexed') or {'files': 0, 'rows': 0}
                data[name+'_outdated'] = previous.get(name+'_outdated', 0)
                data['needs'].pop(st, None)
                data[name+'_unreadable'] = True
        with _LOCK:
            if key != _summary_key() or generation != _SUMMARY['generation']:
                return
            _SUMMARY['data'] = data
            if not unknown_needs:
                _SUMMARY['key'] = key
        if busy:
            return
        path = _beside_db('library_summary.json')
        tmp = path + f'.{os.getpid()}.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(dict(paths=[os.path.abspath(_stage_inputs(st)[2]) for st,_ in _STAGES], data=data),f)
        os.replace(tmp,path)
    except OSError:
        if tmp:
            paths.discard(tmp)
    finally:
        with _LOCK:
            _SUMMARY['running'] = False

def _roll_back_cut_write(db):
    from aobana.indexing.run_control import WriterLease, writer_active
    journal = db + '-journal'
    if not os.path.isfile(journal) or os.path.getsize(journal) == 0 or writer_active(db):
        return False
    try:
        with WriterLease(db):
            conn = sqlite3.connect(db, timeout=1)
            try:
                conn.execute('SELECT count(*) FROM sqlite_master').fetchone()
            finally:
                conn.close()
    except (RuntimeError, OSError, sqlite3.Error):
        return False
    return True


def roll_back_cut_writes():
    for st, _ in _STAGES:
        try:
            db = _stage_inputs(st)[2]
            if os.path.isfile(db):
                _roll_back_cut_write(db)
        except (OSError, RuntimeError, sqlite3.Error):
            pass


def _summarize_db(st, name, db, data):
    conn = sqlite3.connect(read_only_uri(db), uri=True, timeout=.05)
    try:
        conn.execute('BEGIN')
        table = MEDIA_TABLES[st]
        if not conn.execute('SELECT 1 FROM sqlite_master WHERE name=?',(table,)).fetchone():
            data[name+'_indexed'] = {'files': 0, 'rows': 0}
            data[name+'_outdated'] = 0
            # No index yet: no table is missing, so the summary settles
            return True
        data[name+'_indexed'] = {'files':conn.execute('SELECT COUNT(*) FROM sources').fetchone()[0],
                                'rows':count_rows(conn,table)}
        T = table if media_shape(st) == 'custom' else None
        if T and conn.execute("SELECT 1 FROM sqlite_master WHERE name = ?", (f'{T}_skipped',)).fetchone():
            # The files the index left unread, by reason, for the card's lasting line
            data[name+'_indexed']['skipped'] = dict(conn.execute(
                f'SELECT reason, count(*) FROM {T}_skipped GROUP BY reason'))
        # A count that fails keeps the figures last shown (_refresh_summary), never 0: nothing to re-read
        data[name+'_outdated'] = outdated_sources(conn, st, strict=True)
        try:
            data['needs'][st] = missing_tables(conn, st, strict=True)
            return True
        except sqlite3.Error as error:
            data['needs'].pop(st, None)
            # Only a lock is waited out; any other failure marks the index and settles
            if index_busy(error):
                return False
            data[name+'_unreadable'] = True
            return True
    finally:
        conn.close()

def table_needs():
    return summaries().get('needs', {st: [] for st,_ in _STAGES})

def filtered_list():
    key = (_identity(paths.filtered_list()), json.dumps(_figures_key()))
    with _LOCK:
        if _INVENTORY['key'] != key and not _INVENTORY['running']:
            _INVENTORY['running'] = True
            threading.Thread(target=_refresh_inventory, args=(key,_INVENTORY['generation']),daemon=True).start()
        cached = _INVENTORY['rows'] if _INVENTORY['key'] == key else None
    out = []
    for row in cached if cached is not None else [dict(r,exists=None) for r in _left_out_shown()]:
        if row.get('reason') in ('bilingual','other_language','language_review'):
            root, source = _source_place(row['media'], row['name'])
            row = _filtered_evidence(dict(row,exists=bool(source) and os.path.isfile(source)),root,source)
        out.append(row)
    return out

def _refresh_inventory(key, generation):
    try:
        rows = _read_filtered_list()
        with _LOCK:
            if key == (_identity(paths.filtered_list()), json.dumps(_figures_key())) and generation == _INVENTORY['generation']:
                _INVENTORY.update(key=key, rows=rows)
    finally:
        with _LOCK:
            _INVENTORY['running'] = False
