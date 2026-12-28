import json
import os
import threading
import time
from aobana import paths


HANDOFF_PATH = os.path.join(paths.STORE_DIR, "profile-handoff.json")


def _read_handoff():
    try:
        doc = json.loads(paths.read_text(HANDOFF_PATH, encoding="utf-8") or "null")
        return doc if isinstance(doc, dict) and isinstance(doc.get("items"), dict) else None
    except ValueError:
        return None


def _write_handoff(doc):
    os.makedirs(paths.STORE_DIR, exist_ok=True)
    # One temporary file per thread: two writers on one name replaced each other's
    tmp = f"{HANDOFF_PATH}.{os.getpid()}.{threading.get_ident()}.tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(doc, fh, ensure_ascii=False)
        paths.replace_file(tmp, HANDOFF_PATH)
    except BaseException:
        paths.discard(tmp)
        raise


def _string_items(items):
    return {str(k): v for k, v in items.items() if isinstance(v, str)} if isinstance(items, dict) else None


def save_profile_handoff(to_port, from_port, items):
    items = _string_items(items)
    if to_port == from_port or items is None:
        drop_profile_handoff(from_port)
        return
    _write_handoff({"to_port": to_port, "from_port": from_port, "written_at": time.time(), "items": items})


def refresh_profile_handoff(from_port, items):
    doc, items = _read_handoff(), _string_items(items)
    if doc is None or items is None or doc.get("from_port") != from_port:
        return
    doc["items"], doc["written_at"] = items, time.time()
    _write_handoff(doc)


def load_profile_handoff(port):
    doc = _read_handoff()
    return doc if doc is not None and doc.get("to_port") == port else None


def handoff_pending_from(port):
    doc = _read_handoff()
    return doc is not None and doc.get("from_port") == port


def drop_profile_handoff(port, written_at=None):
    doc = _read_handoff()
    if doc is None or port not in (doc.get("to_port"), doc.get("from_port")):
        return
    if written_at is not None and doc.get("written_at") != written_at:
        return
    try:
        os.remove(HANDOFF_PATH)
    except OSError:
        pass


# A browser's own settings, kept on the server too. The page keeps them in localStorage, one
# browser's own, so another browser started empty. Each change of a kept key comes here a moment
# later (core.js keptChange); a browser that has none of them is given this
# copy at its first load (index.html). The last change wins, key by key. What a browser keeps for
# itself alone (where each tab was, this run's state) is not in the list.
BROWSER_SETTINGS_PATH = os.path.join(paths.STORE_DIR, "browser-settings.json")
BROWSER_KEPT_KEYS = (
    "theme", "theme_mode", "theme_light", "theme_dark", "accent", "lang", "no_motion",
    "sort", "customSort", "ruby_only_pref", "multiPick", "learn", "known_counts", "searchHistory", "furigana",
    "media", "mediaSort", "mediaContentSort", "media_ruby_only_pref", "mediaListMode", "mediaDetailMode", "mediaTabFilter",
    "savedSentences", "fav_stamp", "aobana_saved_order",
    "aobana_export_text", "aobana_export_source", "aobana_export_context", "aobana_export_context_audio",
    "aobana_player_autoplay", "aobana_player_rate", "aobana_player_skip_choices", "aobana_audio_last",
    "aobana_rm_copy_furi", "aobana_rm_copy_md", "rm_search_scope", "aobana_help_folded", "aobana_tips_folded",
    "welcomed", "seen_version", "news_from", "aobana_news", "update_skip",
)
_browser_lock = threading.Lock()


def load_browser_settings(strict=False):
    try:
        doc = json.loads(paths.read_text(BROWSER_SETTINGS_PATH, encoding="utf-8") or "null")
    except ValueError:
        if strict:
            _keep_bad_browser_settings()
        return {}
    except OSError:
        if strict:
            raise
        return {}
    items = doc.get("items") if isinstance(doc, dict) else None
    if not isinstance(items, dict):
        # An empty file or another shape is kept too: the save writes over it next
        if strict and os.path.isfile(BROWSER_SETTINGS_PATH):
            _keep_bad_browser_settings()
        return {}
    return {k: v for k, v in items.items() if k in BROWSER_KEPT_KEYS and isinstance(v, str)}


def _keep_bad_browser_settings():
    try:
        with open(BROWSER_SETTINGS_PATH, "rb") as fh:
            paths._write_store(f"{BROWSER_SETTINGS_PATH}.bad", fh.read())
    except OSError:
        pass


def has_browser_settings():
    return os.path.isfile(BROWSER_SETTINGS_PATH)


def update_browser_settings(items):
    if not isinstance(items, dict):
        return "bad"
    changes = {k: v for k, v in items.items() if k in BROWSER_KEPT_KEYS and (v is None or isinstance(v, str))}
    if not changes:
        return None
    with _browser_lock:
        try:
            kept = load_browser_settings(strict=True)
        except OSError:
            return "write"
        for k, v in changes.items():
            if v is None:
                kept.pop(k, None)
            else:
                kept[k] = v
        os.makedirs(paths.STORE_DIR, exist_ok=True)
        tmp = f"{BROWSER_SETTINGS_PATH}.{os.getpid()}.{threading.get_ident()}.tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump({"written_at": time.time(), "items": kept}, fh, ensure_ascii=False)
                # On disk before the replace: a copy a power cut zeroed loses every kept key
                fh.flush()
                os.fsync(fh.fileno())
            paths.replace_file(tmp, BROWSER_SETTINGS_PATH)
        except OSError:
            try:
                os.remove(tmp)
            except OSError:
                pass
            return "write"
    return None


def drop_browser_settings():
    with _browser_lock:
        try:
            os.remove(BROWSER_SETTINGS_PATH)
        except FileNotFoundError:
            pass
        except OSError:
            return "write"
    return None
