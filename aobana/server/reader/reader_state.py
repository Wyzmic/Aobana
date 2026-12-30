import re
import datetime
import json as _json
import os
import threading
import time
from flask import jsonify
from aobana.server import app as server
from aobana import paths
from aobana.media import CODED, READABLE, shape, widen


_READER_ALLOWED_MEDIA = READABLE
_READER_EXTRA_PROFILES = {}
_CUSTOM_READER_HOOKS = []
_READER_STATE_LOCK = threading.Lock()


def register_reader_profile(key, default_layout=None, extra_enums=None, para_space=None, line_pause=False):
    _READER_EXTRA_PROFILES[str(key)] = {
        "default_layout": default_layout,
        "extra_enums": dict(extra_enums or {}),
        "para_space": para_space,
        "line_pause": bool(line_pause),
    }


def register_custom_reader(files_fn, part_fn, profile_fn):
    _CUSTOM_READER_HOOKS.append({
        "files": files_fn,
        "part": part_fn,
        "profile": profile_fn,
    })


def _valid_prefs_media(media):
    return media in _READER_ALLOWED_MEDIA or media in _READER_EXTRA_PROFILES


# The Custom-shaped media (aobana/media.py): a work is its top folder, as Custom's
_CUSTOM_SHAPED = tuple(m for m in CODED if shape(m) == "custom")


def _custom_prefs_key(folder, file_key=""):
    for hook in _CUSTOM_READER_HOOKS:
        got = hook["profile"](folder, file_key)
        if got and got in _READER_EXTRA_PROFILES:
            return got
    return "custom"
_READER_NOTES_LOCK = threading.Lock()

_READER_PREFS_DEFAULT = {
    "theme": "app",
    "font_size": 20,
    "font_weight": 400,
    "line_height": 1.85,
    "para_space": 0.35,
    "font_family": "",
    "width_pct": 75,
    "height_pct": 85,
    "scroll_width_pct": 75,
    "scroll_height_pct": 85,
    "pad_x_px": 32,
    "pad_y_px": 12,
    "image_scale": 100,
    "page_image": "default",
    "page_image_scale": 100,
    "image_unit": "own",
    "furigana": "on",
    "writing_mode": "auto",
    "layout": "paginated",
    "sub_timestamps": True,
    "manga_boxes": "hover",
    "manga_layout": "single",
    "edge_click_nav": True,
    "scroll_turn_page": True,
    "edge_click_width": 25,
    "show_progress": True,
    "auto_hide_bar": False,
    "hide_bar_scroll": False,
    "fallback_notice": True,
}

_READER_THEMES = ("app", "paper", "haze", "sepia", "night", "midnight")
_READER_FURI = ("on", "hover", "off")
_READER_LAYOUTS = ("paginated", "continuous")
_READER_DIRS = ("vertical", "horizontal")
_READER_PREF_DIRS = ("auto", "vertical", "horizontal")
_READER_MANGA_BOXES = ("hover", "always", "off")
_READER_MANGA_LAYOUTS = ("single", "strip")
# A book's images in page view: "default" as the book sets them, never past the page; "custom"
# sized by page_image_scale, as image_scale does in scroll view: 100 is a picture's own size, never
# past the page; under it the largest share of the page, over it up to that much of its own size
_READER_PAGE_IMAGE = ("default", "custom")
# Until 3.5 the two sizes were a share of the screen and started at 80; settings saved then have no
# image_unit, and their 80 is today's 100
_READER_IMAGE_START_BEFORE = 80
_READER_BOOKMARKS_MAX = 100
_READER_BOOKMARK_NAME_MAX = 80


def _reader_state_path():
    return os.path.join(paths.STORE_DIR, "reader-state.json")


def _reader_notes_path():
    return os.path.join(paths.STORE_DIR, "reader-notes.json")


def _log_reader_fallback(media, file_key, reason, detail=""):
    stamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    safe_file = str(file_key or "").replace("\r", " ").replace("\n", " ")
    safe_detail = str(detail or "").replace("\r", " ").replace("\n", " ")
    line = f"{stamp} [fallback] media={media} file={safe_file} reason={reason}"
    if safe_detail:
        line += f" detail={safe_detail}"
    try:
        log_dir = paths.logs_dir()
        os.makedirs(log_dir, exist_ok=True)
        with open(os.path.join(log_dir, "reader_fallbacks.txt"), "a", encoding="utf-8", newline="\n") as fh:
            fh.write(line + "\n")
    except OSError:
        pass
    try:
        server.app.logger.info("%s", line)
    except Exception:
        pass


def _clamp_font_family(val):
    # An installed font's family name, or "" for the bundled Noto Sans JP. The old two choices
    # ("mincho", "gothic") and anything that could leave a CSS string become "".
    if not isinstance(val, str):
        return ""
    val = val.strip()
    if not val or len(val) > 100 or val in ("mincho", "gothic"):
        return ""
    if any(ch in "\"'\\;{}<>" or ord(ch) < 32 or ord(ch) == 127 for ch in val):
        return ""
    return val


# The gap 段落の間 sets, in lines, where it is not a book's 0.35: Custom's blank line, between
# subtitle lines, between manga text cards. A registered profile may give its own.
_READER_PARA_SPACE_DEFAULT = widen({"custom": 0.5, "subs": 0.2, "manga": 0.2, "audio": 0.3}, "para_space")

# The pause between lines while an audiobook's chapter, or a profile registered with line_pause,
# plays on: "default" plays the audio's own, "custom" makes it line_pause_s
# seconds, 0 to 10 by tenths, 0.5 at first (reader_prefs.js RM_LINE_PAUSE)
_READER_LINE_PAUSES = ("default", "custom")
_READER_LINE_PAUSE_S = (0.0, 10.0, 0.5)


def _clamp_prefs(raw, media=""):
    out = dict(_READER_PREFS_DEFAULT)
    extra = _READER_EXTRA_PROFILES.get(media)
    out["para_space"] = _READER_PARA_SPACE_DEFAULT.get(media, out["para_space"])
    if extra and isinstance(extra.get("para_space"), (int, float)):
        out["para_space"] = float(extra["para_space"])
    if media in ("subs", "audio"):
        out["layout"] = "continuous"
    elif extra and extra.get("default_layout") in _READER_LAYOUTS:
        out["layout"] = extra["default_layout"]
    if extra:
        for ekey, allowed in extra.get("extra_enums", {}).items():
            if allowed:
                out[ekey] = allowed[0]
    pauses = media == "audio" or bool(extra and extra.get("line_pause"))
    if pauses:
        out["line_pause"] = _READER_LINE_PAUSES[0]
        out["line_pause_s"] = _READER_LINE_PAUSE_S[2]
    if media == "audio":
        # An audiobook sentence's time is off until turned on; subtitles keep sub_timestamps, on
        out["audio_times"] = False
    if not isinstance(raw, dict):
        return out
    if media == "audio" and isinstance(raw.get("audio_times"), bool):
        out["audio_times"] = raw["audio_times"]
    if pauses:
        if raw.get("line_pause") in _READER_LINE_PAUSES:
            out["line_pause"] = raw["line_pause"]
        pause_s = raw.get("line_pause_s")
        if isinstance(pause_s, (int, float)) and not isinstance(pause_s, bool):
            lo, hi, _ = _READER_LINE_PAUSE_S
            if lo <= pause_s <= hi:
                out["line_pause_s"] = round(float(pause_s), 1)
    if extra:
        for ekey, allowed in extra.get("extra_enums", {}).items():
            if raw.get(ekey) in allowed:
                out[ekey] = raw[ekey]
    if raw.get("theme") in _READER_THEMES:
        out["theme"] = raw["theme"]
    out["font_family"] = _clamp_font_family(raw.get("font_family"))
    if raw.get("furigana") in _READER_FURI:
        out["furigana"] = raw["furigana"]
    if raw.get("writing_mode") in _READER_PREF_DIRS:
        out["writing_mode"] = raw["writing_mode"]
    # One layout, whatever the text direction. Before, each direction had its own; the one
    # the media reads in carries over (subtitles and Custom horizontal, books vertical).
    layout = raw.get("layout")
    if layout not in _READER_LAYOUTS:
        wm = raw.get("writing_mode")
        horizontal = wm == "horizontal" or (wm != "vertical" and media in ("subs", "custom"))
        layout = raw.get("h_layout" if horizontal else "v_layout")
    if layout in _READER_LAYOUTS:
        out["layout"] = layout
    if raw.get("manga_boxes") in _READER_MANGA_BOXES:
        out["manga_boxes"] = raw["manga_boxes"]
    if raw.get("manga_layout") in _READER_MANGA_LAYOUTS:
        out["manga_layout"] = raw["manga_layout"]
    if raw.get("page_image") in _READER_PAGE_IMAGE:
        out["page_image"] = raw["page_image"]
    legacy_scroll = None
    if "scroll_size_pct" in raw:
        try:
            sv = int(raw["scroll_size_pct"])
            if 10 <= sv <= 100:
                legacy_scroll = sv
        except (TypeError, ValueError, OverflowError):
            pass
    if legacy_scroll is not None:
        out["scroll_width_pct"] = legacy_scroll
        out["scroll_height_pct"] = legacy_scroll
    for key, lo, hi, cast in (
        ("font_size", 8, 72, int),
        ("font_weight", 200, 900, int),
        ("line_height", 1.0, 2.6, float),
        ("para_space", 0.0, 1.0, float),
        ("width_pct", 10, 100, int),
        ("height_pct", 10, 100, int),
        ("scroll_width_pct", 10, 100, int),
        ("scroll_height_pct", 10, 100, int),
        ("pad_x_px", 0, 72, int),
        ("pad_y_px", 0, 72, int),
        ("image_scale", 25, 200, int),
        ("page_image_scale", 25, 200, int),
        ("edge_click_width", 5, 40, int),
    ):
        if key in raw and not isinstance(raw[key], bool):
            try:
                val = cast(raw[key])
                if lo <= val <= hi:
                    out[key] = round(val, 2) if cast is float else val
            except (TypeError, ValueError, OverflowError):
                pass
    if raw.get("image_unit") != "own":
        for key in ("image_scale", "page_image_scale"):
            if out[key] == _READER_IMAGE_START_BEFORE:
                out[key] = _READER_PREFS_DEFAULT[key]
    for bkey in ("sub_timestamps", "show_progress", "edge_click_nav", "scroll_turn_page", "auto_hide_bar", "hide_bar_scroll", "fallback_notice"):
        if isinstance(raw.get(bkey), bool):
            out[bkey] = raw[bkey]
    return out


def _clamp_media_prefs(raw):
    # Each media keeps its own display settings. A flat dict from before the split seeds them
    # all; Custom, new later, starts from the books' settings and is its own after that.
    if not isinstance(raw, dict):
        raw = {}
    nested = any(isinstance(raw.get(m), dict) for m in _READER_ALLOWED_MEDIA)
    out = {}
    # Custom without its own settings is seeded from books' as they are now (books come first),
    # so a 2.6 file's horizontal layout of books does not become Custom's one layout.
    for m in _READER_ALLOWED_MEDIA:
        src = raw.get(m) if nested else raw
        if m == "custom" and not (nested and isinstance(src, dict)):
            src = out["epub"]
        out[m] = _clamp_prefs(src, m)
    for k in _READER_EXTRA_PROFILES:
        src = raw.get(k) if isinstance(raw.get(k), dict) else None
        out[k] = _clamp_prefs(src, k)
    return out


def _clean_anchor_fields(src):
    out = {}
    for ikey in ("anchor_v", "sec_index", "char_offset", "page"):
        if ikey in src and src[ikey] is not None:
            try:
                out[ikey] = max(0, int(src[ikey]))
            except (TypeError, ValueError):
                pass
    if "scroll_ratio" in src and src["scroll_ratio"] is not None:
        try:
            r = float(src["scroll_ratio"])
            out["scroll_ratio"] = max(0.0, min(1.0, round(r, 5)))
        except (TypeError, ValueError):
            pass
    if "page_frac" in src and src["page_frac"] is not None:
        try:
            pf = float(src["page_frac"])
            out["page_frac"] = max(0.0, min(1.0, round(pf, 5)))
        except (TypeError, ValueError):
            pass
    if "edge" in src and src["edge"] is not None:
        try:
            ed = float(src["edge"])
            if ed == ed:
                out["edge"] = max(-4000.0, min(4000.0, round(ed, 1)))
        except (TypeError, ValueError):
            pass
    # A place on a picture: how far past its letter it lies (reader_anchors.js rmReadAnchor)
    if "past" in src and src["past"] is not None:
        try:
            past = max(-20, min(20, int(src["past"])))
            if past:
                out["past"] = past
        except (TypeError, ValueError, OverflowError):
            pass
    if "quote" in src and isinstance(src["quote"], str):
        q = src["quote"].replace("\r", " ").replace("\n", " ").strip()
        out["quote"] = q[:120]
    return out


def _bookmark_place_key(bm, media=None):
    if not isinstance(bm, dict):
        return ("", 0, 0, 0, 0)
    try:
        sec = int(bm.get("sec_index") or 0)
    except (TypeError, ValueError):
        sec = 0
    try:
        ch = int(bm.get("char_offset") or 0)
    except (TypeError, ValueError):
        ch = 0
    try:
        pg = int(bm.get("page") or 0)
    except (TypeError, ValueError):
        pg = 0
    use_pg = (pg if media == "manga" else 0) if media is not None else (pg if (sec == 0 and ch == 0) else 0)
    try:
        past = int(bm.get("past") or 0)
    except (TypeError, ValueError):
        past = 0
    return (str(bm.get("file") or ""), sec, ch, use_pg, past)


def _clean_bookmark_entry(bm, now=None):
    if not isinstance(bm, dict) or not isinstance(bm.get("file"), str) or not bm["file"]:
        return None
    if now is None:
        now = int(datetime.datetime.now().timestamp())
    cleaned = _clean_anchor_fields(bm)
    entry = {
        "file": bm["file"][:512],
        "scroll_ratio": cleaned.get("scroll_ratio", 0.0),
        "page": cleaned.get("page", 0),
        "char_offset": cleaned.get("char_offset", 0),
        "label": str(bm.get("label") or "")[:120],
    }
    for extra in ("anchor_v", "sec_index", "quote", "page_frac", "edge", "past"):
        if extra in cleaned:
            entry[extra] = cleaned[extra]
    raw_name = bm.get("name")
    if isinstance(raw_name, str):
        nm = raw_name.replace("\r", " ").replace("\n", " ").strip()[:_READER_BOOKMARK_NAME_MAX]
        if nm:
            entry["name"] = nm
    try:
        cat = int(bm.get("created_at") or 0)
    except (TypeError, ValueError):
        cat = 0
    entry["created_at"] = cat if cat > 0 else now
    return entry


def _normalize_bookmarks(work, now=None, media=None):
    # Every bookmark, also over _READER_BOOKMARKS_MAX: two works joined into one can hold more, and
    # the limit is for setting new ones (_clean_work_state)
    if not isinstance(work, dict):
        return []
    if now is None:
        now = int(datetime.datetime.now().timestamp())
    raw_list = []
    if isinstance(work.get("bookmarks"), list):
        raw_list.extend(work["bookmarks"])
    if isinstance(work.get("bookmark"), dict):
        raw_list.append(work["bookmark"])
    out = []
    seen = set()
    for bm in raw_list:
        cleaned = _clean_bookmark_entry(bm, now=now)
        if not cleaned:
            continue
        pk = _bookmark_place_key(cleaned, media=media)
        if pk in seen:
            continue
        seen.add(pk)
        out.append(cleaned)
    return out


def _work_folder(media, folder):
    if media in _CUSTOM_SHAPED and isinstance(folder, str) and "/" in folder:
        return folder.split("/")[0]
    return folder


def _fold_custom_keys(works, merge):
    for wkey in [k for k in works if isinstance(k, str) and k.split(":", 1)[0] in _CUSTOM_SHAPED and ":" in k and "/" in k]:
        sub = works.pop(wkey)
        media, folder = wkey.split(":", 1)
        root = media + ":" + _work_folder(media, folder)
        works[root] = merge(works[root], sub) if root in works else sub
    return works


def _merge_works(a, b):
    if not isinstance(a, dict) or not isinstance(b, dict):
        return a if isinstance(a, dict) else b
    newer, older = (b, a) if int(b.get("updated_at") or 0) > int(a.get("updated_at") or 0) else (a, b)
    out = dict(newer)
    bms = [x for w in (newer, older) for x in (w.get("bookmarks") or []) if isinstance(x, dict)]
    if bms:
        out["bookmarks"] = _normalize_bookmarks({"bookmarks": bms}, now=0, media="custom")
    return out


def _merge_notes(a, b):
    a = a if isinstance(a, list) else []
    ids = {n.get("id") for n in a if isinstance(n, dict)}
    return a + [n for n in (b if isinstance(b, list) else []) if not (isinstance(n, dict) and n.get("id") in ids)]


def _with_bookmark(work, bm, now, media):
    had = _normalize_bookmarks({"bookmarks": work.get("bookmarks") or []}, now=now, media=media)
    out = _normalize_bookmarks({"bookmarks": [bm] + had}, now=now, media=media)
    return had if len(out) > max(_READER_BOOKMARKS_MAX, len(had)) else out


def _clean_work_state(raw, existing=None, media=None):
    out = dict(existing) if isinstance(existing, dict) else {}
    now = int(datetime.datetime.now().timestamp())
    if "bookmark" in out or "bookmarks" in out:
        existing_bms = _normalize_bookmarks(out, now=0, media=media)
        out.pop("bookmark", None)
        out["bookmarks"] = existing_bms
    if not isinstance(raw, dict):
        return out
    if isinstance(raw.get("file"), str):
        out["file"] = raw["file"][:512]
    if "part_index" in raw and raw["part_index"] is not None:
        try:
            out["part_index"] = max(0, int(raw["part_index"]))
        except (TypeError, ValueError):
            pass
    # A place saved without page_frac, edge or past (null) drops the one an earlier place left.
    for key in ("page_frac", "edge", "past"):
        if key in raw and raw[key] is None:
            out.pop(key, None)
    out.update(_clean_anchor_fields(raw))
    if "writing_mode" in raw:
        wm = raw["writing_mode"]
        out["writing_mode"] = wm if wm in _READER_DIRS else None
    if "layout" in raw:
        lo = raw["layout"]
        out["layout"] = lo if lo in _READER_LAYOUTS else None
    if "bookmarks" in raw:
        bms = raw["bookmarks"]
        held = len(out.get("bookmarks") or [])
        out.pop("bookmark", None)
        if bms is None:
            out["bookmarks"] = []
        elif isinstance(bms, list):
            room = max(_READER_BOOKMARKS_MAX, held)
            out["bookmarks"] = _normalize_bookmarks({"bookmarks": bms}, now=now, media=media)[:room]
    elif "bookmark" in raw:
        bm = raw["bookmark"]
        out.pop("bookmark", None)
        if bm is None:
            out["bookmarks"] = []
        elif isinstance(bm, dict) and isinstance(bm.get("file"), str):
            out["bookmarks"] = _with_bookmark(out, bm, now, media)
    # One bookmark removed or added against the list on disk, so a second tab on the same work
    # keeps the bookmarks the first one made
    if isinstance(raw.get("bookmark_remove"), dict):
        gone = _bookmark_place_key(raw["bookmark_remove"], media=media)
        out.pop("bookmark", None)
        out["bookmarks"] = [b for b in (out.get("bookmarks") or []) if _bookmark_place_key(b, media=media) != gone]
    add = raw.get("bookmark_add")
    if isinstance(add, dict) and isinstance(add.get("file"), str):
        out.pop("bookmark", None)
        out["bookmarks"] = _with_bookmark(out, add, now, media)
    out["updated_at"] = now
    return out


# work -> its place's last saves: when the reader was there (`at`), and each open page's count (`tabs`)
_PLACE_SAVES = {}


def _place_sent(sent):
    now = time.monotonic()
    if not isinstance(sent, dict) or not isinstance(sent.get("tab"), str) or not all(
            isinstance(sent.get(k), int) and not isinstance(sent.get(k), bool) for k in ("n", "ago")):
        return None, 0, now
    return sent["tab"][:64], sent["n"], now - max(0, sent["ago"]) / 1000


def place_comes_late(wkey, sent):
    last = _PLACE_SAVES.get(wkey)
    tab, n, at = _place_sent(sent)
    return bool(last and tab and (n <= last["tabs"].get(tab, 0) or at < last["at"] and last["tab"] != tab))


def note_place_saved(wkey, sent):
    tab, n, at = _place_sent(sent)
    tabs = dict((_PLACE_SAVES.get(wkey) or {}).get("tabs") or {})
    if tab:
        tabs.pop(tab, None)
        tabs[tab] = n
    _PLACE_SAVES[wkey] = {"tab": tab, "at": at, "tabs": dict(list(tabs.items())[-20:])}


def _read_reader_state():
    # A file that cannot be read raises (paths.read_text, FileBusy), never {}: every save
    # writes back what it read, and {} would wipe every other work's place
    path = _reader_state_path()
    try:
        text = paths.read_text(path, encoding="utf-8")
        # An empty file is a damaged one (a power cut), never "nothing saved"
        data = {} if text is None else _json.loads(text)
        if not isinstance(data, dict):
            raise ValueError("not an object")
    except ValueError:
        # Taken back as far as it reads, else from its last good copy (paths.repair_store)
        data = paths.repair_store(path)
    prefs = _clamp_media_prefs(data.get("prefs"))
    works = data.get("works") if isinstance(data.get("works"), dict) else {}
    return {"prefs": prefs, "works": _fold_custom_keys(works, _merge_works)}


def saved_at(work):
    try:
        return int(work.get("updated_at") or 0)
    except (TypeError, ValueError, OverflowError):
        return 0


def last_read_times():
    with _READER_STATE_LOCK:
        works = _read_reader_state()["works"]
    out = {}
    for wkey, st in works.items():
        media, sep, folder = str(wkey).partition(":")
        if not sep or not isinstance(st, dict):
            continue
        try:
            at = int(st.get("updated_at") or 0)
        except (TypeError, ValueError):
            continue
        out[(media, folder)] = max(at, out.get((media, folder), 0))
        if media in _CUSTOM_SHAPED and "/" in folder:
            # The Media list shows Custom by its top folders: one read anywhere inside counts there
            top = (media, folder.split("/")[0])
            out[top] = max(at, out.get(top, 0))
    return out


def _write_text_replacing(path, text):
    # Written beside the file, then moved over it; a write or move that fails leaves no .tmp behind
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"
    try:
        with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        paths.replace_file(tmp, path)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def _write_reader_state(doc):
    path = _reader_state_path()
    text = _json.dumps(doc, ensure_ascii=False, indent=2)
    _write_text_replacing(path, text)
    paths.keep_good(path, text)


def _reading_works_remove_restore(body):
    removed, restored = {}, []
    with _READER_STATE_LOCK:
        st = _read_reader_state()
        for wkey in body.get("remove") or []:
            if isinstance(wkey, str) and wkey in st["works"]:
                removed[wkey] = st["works"].pop(wkey)
        for wkey, entry in (body.get("restore") or {}).items() if isinstance(body.get("restore"), dict) else []:
            media_k, sep, folder_k = str(wkey).partition(":")
            if not sep or not folder_k or media_k not in _READER_ALLOWED_MEDIA or not isinstance(entry, dict):
                continue
            if wkey in st["works"]:
                continue
            clean = _clean_work_state(entry)
            if "bookmarks" in clean:
                clean["bookmarks"] = _normalize_bookmarks(entry, now=0, media=media_k)
            try:
                clean["updated_at"] = int(entry.get("updated_at") or clean["updated_at"])
            except (TypeError, ValueError):
                pass
            st["works"][wkey] = clean
            restored.append(wkey)
        if removed or restored:
            _write_reader_state(st)
    return jsonify({"ok": True, "removed": removed, "restored": restored})


def _audio_renames_path():
    from aobana.indexing import audio_names
    return audio_names.renames_path()


def audio_renames(strict=False):
    from aobana.indexing import audio_names
    return audio_names.known(strict)


def renamed_audio_key(key, renames):
    from aobana.indexing import audio_names
    return audio_names.current_key(key, renames)


def _save_audio_renames(renames):
    known = audio_renames(strict=True)
    known = {old: renames.get(new, new) for old, new in known.items()}
    known.update(renames)
    known = {old: new for old, new in known.items() if old != new}
    path = _audio_renames_path()
    text = _json.dumps(known, ensure_ascii=False, indent=2)
    _write_text_replacing(path, text)
    paths.keep_good(path, text)


def _audio_titles(renames):
    from aobana.indexing import audio_names
    return audio_names.titles(renames)


def _rekey(entry, renames):
    if isinstance(entry, dict) and isinstance(entry.get("file"), str):
        entry = dict(entry)
        entry["file"] = renamed_audio_key(entry["file"], renames)
    return entry


def carry_running_names():
    from aobana.indexing import audio_names
    try:
        run = os.stat(audio_names.kept_path()).st_mtime_ns
    except OSError:
        return
    names = audio_names.kept()
    renames = audio_names.renamed_since(names, paths.audio_db()) if names else None
    if not renames or _CARRIED == {"run": run, "renames": renames}:
        return
    try:
        carry_audio_books(renames)
    except (OSError, ValueError):
        return
    _CARRIED.update(run=run, renames=renames)


# What the last carry_running_names moved, so the pages after it only look
_CARRIED = {"run": None, "renames": None}


def audio_work_now(media, folder):
    if media != "audio" or not folder:
        return {}, folder
    from aobana.indexing import audio_names
    carry_running_names()
    names = audio_names.known()
    if not names or folder not in audio_names.titles(names):
        return {}, folder
    from aobana.search import audiobook
    conn = server.get_audio_db()
    now = audiobook.current_title(conn, folder) if conn is not None else folder
    return ({}, folder) if now == folder else (names, now)


def renamed_audio_work(work, renames):
    moved = _rekey(work, renames)
    if moved.get("file") != work.get("file"):
        moved.pop("part_index", None)
    if isinstance(work.get("bookmarks"), list):
        moved["bookmarks"] = [_rekey(b, renames) for b in work["bookmarks"]]
    # One bookmark added or removed (_clean_work_state) under its book's new name too
    for key in ("bookmark", "bookmark_add", "bookmark_remove"):
        if isinstance(work.get(key), dict):
            moved[key] = _rekey(work[key], renames)
    return moved


def _audio_book(file):
    return tuple(file.split(chr(92))[:2]) if isinstance(file, str) and file else None


def _same_spot(a, b):
    return _bookmark_place_key(a, media="audio") == _bookmark_place_key(b, media="audio")


def _move_audio_works(works, renames):
    titles, count = _audio_titles(renames), 0
    for wkey in [k for k in works if isinstance(k, str) and k.startswith("audio:")]:
        work = works[wkey]
        if not isinstance(work, dict):
            continue
        moved = _rekey(work, renames)
        marks = [b for b in (work.get("bookmarks") or []) if isinstance(b, dict)]
        moved["bookmarks"] = [_rekey(b, renames) for b in marks]
        dest = "audio:" + titles.get(wkey[len("audio:"):], wkey[len("audio:"):])
        if moved.get("file") == work.get("file") and moved["bookmarks"] == marks and dest == wkey:
            continue
        if moved.get("file") != work.get("file"):
            moved.pop("part_index", None)
        works.pop(wkey)
        if dest in works and isinstance(works[dest], dict):
            other = works[dest]
            newer, older = ((moved, other) if int(moved.get("updated_at") or 0) >= int(other.get("updated_at") or 0)
                            else (other, moved))
            both = list(newer.get("bookmarks") or []) + list(older.get("bookmarks") or [])
            # Two places in one book (its two subtitles were a book each): the older stays as a bookmark
            if _audio_book(older.get("file")) == _audio_book(newer.get("file")) is not None and not _same_spot(older, newer):
                both.append({**older, "label": " ".join(filter(None, _audio_book(older["file"]))), "name": "",
                             "created_at": older.get("updated_at")})
            moved = dict(newer)
            moved["bookmarks"] = _normalize_bookmarks({"bookmarks": both}, now=0, media="audio")
        works[dest] = moved
        count += 1
    return count


def _move_audio_notes(works, renames):
    titles, count = _audio_titles(renames), 0
    for wkey in [k for k in works if isinstance(k, str) and k.startswith("audio:")]:
        items = works[wkey] if isinstance(works[wkey], list) else []
        moved = [_rekey(n, renames) for n in items]
        dest = "audio:" + titles.get(wkey[len("audio:"):], wkey[len("audio:"):])
        if moved == items and dest == wkey:
            continue
        works.pop(wkey)
        works[dest] = _merge_notes(works.get(dest), moved)
        count += 1
    return count


def carry_audio_books(renames):
    if not renames:
        return 0
    from aobana.indexing import audio_names
    # A book moved while its run went on, then named otherwise again: its place is under the name between
    known = audio_names.known()
    between = {known[old]: new for old, new in renames.items() if known.get(old) not in (None, old, new)}
    if between:
        taken = set((audio_names.books(paths.audio_db()) or {}).values())
        renames = {**{old: new for old, new in between.items() if old not in taken}, **renames}
    with _READER_STATE_LOCK:
        _save_audio_renames(renames)
        st = _read_reader_state()
        count = _move_audio_works(st["works"], renames)
        if count:
            _write_reader_state(st)
    with _READER_NOTES_LOCK:
        doc = _read_reader_notes()
        if _move_audio_notes(doc["works"], renames):
            _write_reader_notes(doc)
    return count


def carry_unseen_audio_names(renames):
    known, titles = audio_renames(strict=True), _audio_titles(renames)
    with _READER_STATE_LOCK:
        saved = set(_read_reader_state()["works"])
    with _READER_NOTES_LOCK:
        saved |= set(_read_reader_notes()["works"])
    if any(known.get(old) != new for old, new in renames.items()) or any("audio:" + old in saved for old in titles):
        carry_audio_books(renames)


def _work_for_read(w, media=None):
    if not isinstance(w, dict):
        return w
    item = dict(w)
    if "bookmark" in item or "bookmarks" in item:
        item["bookmarks"] = _normalize_bookmarks(item, now=0, media=media)
        item.pop("bookmark", None)
    else:
        item["bookmarks"] = []
    return item


def _read_reader_notes():
    path = _reader_notes_path()
    try:
        text = paths.read_text(path, encoding="utf-8")
        # An empty file is a damaged one (a power cut), never "nothing saved"
        data = {} if text is None else _json.loads(text)
        if not isinstance(data, dict):
            raise ValueError("not an object")
    except ValueError:
        # Taken back as far as it reads, else from its last good copy (paths.repair_store)
        data = paths.repair_store(path)
    works = data.get("works") if isinstance(data.get("works"), dict) else {}
    return {"works": _fold_custom_keys(works, _merge_notes)}


def _write_reader_notes(doc):
    path = _reader_notes_path()
    text = _json.dumps(doc, ensure_ascii=False, indent=2)
    _write_text_replacing(path, text)
    paths.keep_good(path, text)


# A note's most letters. A longer one is refused (`note_too_long`), so nobody loses its end without a word
NOTE_MAX = 10000


def note_too_long(raw):
    return isinstance(raw.get("text"), str) and len(raw["text"].strip()) > NOTE_MAX


def _clean_note_entry(raw, existing=None):
    import uuid
    now = int(datetime.datetime.now().timestamp())
    base = dict(existing) if isinstance(existing, dict) else {}
    text = raw.get("text", base.get("text", ""))
    if text is None:
        text = ""
    if not isinstance(text, str):
        return None
    base["text"] = text.strip()
    if not base.get("id"):
        base["id"] = f"n_{uuid.uuid4().hex[:12]}"
    if isinstance(raw.get("file"), str) and raw["file"]:
        base["file"] = raw["file"][:512]
    if not base.get("file"):
        return None
    if isinstance(raw.get("part_title"), str):
        base["part_title"] = raw["part_title"].strip()[:200]
    elif "part_title" not in base:
        base["part_title"] = ""
    cleaned = _clean_anchor_fields(raw)
    if "quote" in raw and isinstance(raw["quote"], str):
        cleaned["quote"] = raw["quote"].replace("\r", " ").replace("\n", " ").strip()[:400]
    base.update(cleaned)
    if "quote_furi" in raw and isinstance(raw["quote_furi"], str):
        base["quote_furi"] = raw["quote_furi"].replace("\r", " ").replace("\n", " ").strip()[:800]
    elif "quote_furi" not in base:
        base["quote_furi"] = ""
    if "char_total" in raw and raw["char_total"] is not None:
        try:
            base["char_total"] = max(0, int(raw["char_total"]))
        except (TypeError, ValueError):
            pass
    elif "char_total" not in base:
        base["char_total"] = 0
    if isinstance(raw.get("selected"), bool):
        base["selected"] = raw["selected"]
    elif "selected" not in base:
        base["selected"] = False
    base.setdefault("anchor_v", 1)
    base.setdefault("char_offset", 0)
    base.setdefault("sec_index", 0)
    base.setdefault("scroll_ratio", 0.0)
    base.setdefault("page", 0)
    base.setdefault("quote", "")
    # A note holds text, a quote the reader selected, or both: a quote saved alone has no text.
    if not base["text"] and not (base.get("selected") is True and base.get("quote")):
        return None
    base.setdefault("created_at", now)
    base["updated_at"] = now
    return base


def _note_file_order(file_key):
    # Numbers in a part's name compare as numbers: 11 before 100.
    # isdecimal, as \d: "²" is a digit to isdigit and int() refuses it
    return [(0, int(p), "") if p.isdecimal() else (1, 0, p) for p in re.split(r"(\d+)", str(file_key or "")) if p]


def _note_number(n, key):
    try:
        return int(n.get(key) or 0)
    except (TypeError, ValueError):
        return 0


def _audio_note_order(file_key):
    from aobana.indexing.audiobook_input import volume_order
    _, _, rest = str(file_key or "").partition(chr(92))
    volume, _, chapter = rest.partition(chr(92))
    return volume_order(volume), _note_file_order(chapter)


def _sorted_work_notes(items, wkey=""):
    # By part, then place in it: text by character, manga (char_offset 0) by page.
    # `wkey` (`audio:…`) names the media: an audiobook's parts by their volume's place
    order = _audio_note_order if str(wkey).startswith("audio:") else _note_file_order
    return sorted(
        items,
        key=lambda n: (
            order(n.get("file")),
            _note_number(n, "char_offset"),
            _note_number(n, "page"),
            _note_number(n, "created_at"),
        ),
    )
