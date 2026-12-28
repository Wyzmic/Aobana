import datetime
import json as _json
import os
from aobana import paths
from aobana.server.reader import reader_state


_READER_BACKUPS_MAX = 5
_READER_EXPORT_VERSION = 1
_READER_IMPORT_MAX_BYTES = 20 * 1024 * 1024
_READER_IMPORT_MODES = ("keep_newer", "merge", "replace")


def _clean_import_work(w, media=None):
    if not isinstance(w, dict):
        return None
    out = {}
    if isinstance(w.get("file"), str):
        out["file"] = w["file"][:512]
    if "part_index" in w and w["part_index"] is not None:
        try:
            out["part_index"] = max(0, int(w["part_index"]))
        except (TypeError, ValueError):
            pass
    out.update(reader_state._clean_anchor_fields(w))
    if w.get("writing_mode") in reader_state._READER_DIRS:
        out["writing_mode"] = w["writing_mode"]
    if w.get("layout") in reader_state._READER_LAYOUTS:
        out["layout"] = w["layout"]
    bms = reader_state._normalize_bookmarks(w, now=0, media=media)
    if bms or "bookmarks" in w or "bookmark" in w:
        out["bookmarks"] = bms
    try:
        out["updated_at"] = max(0, int(w.get("updated_at") or 0))
    except (TypeError, ValueError):
        out["updated_at"] = 0
    return out


def _clean_import_note(raw):
    if not isinstance(raw, dict):
        return None
    nid = raw.get("id")
    if not isinstance(nid, str) or not nid.strip():
        return None
    cleaned = reader_state._clean_note_entry(raw)
    if cleaned is None:
        return None
    cleaned["id"] = nid.strip()[:64]
    for ts_key in ("created_at", "updated_at"):
        try:
            cleaned[ts_key] = max(0, int(raw.get(ts_key) or 0))
        except (TypeError, ValueError):
            cleaned[ts_key] = 0
    # When the note was last exported (routes_export's 「書き出し済み」), kept through a backup
    exported = raw.get("exported_at")
    if isinstance(exported, int) and not isinstance(exported, bool) and exported > 0:
        cleaned["exported_at"] = exported
    return cleaned


def _validate_reader_import(raw_bytes):
    if len(raw_bytes) > _READER_IMPORT_MAX_BYTES:
        return None, "too_large"
    try:
        doc = _json.loads(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None, "invalid_json"
    if not isinstance(doc, dict):
        return None, "invalid_json"
    if doc.get("app") != "aobana" or doc.get("kind") != "reader":
        return None, "wrong_kind"
    ver = doc.get("version")
    if isinstance(ver, bool) or not isinstance(ver, int):
        return None, "wrong_kind"
    if ver > _READER_EXPORT_VERSION:
        return None, "newer_version"
    if ver < 1:
        return None, "wrong_kind"
    raw_state = doc.get("state")
    raw_notes = doc.get("notes")
    if not isinstance(raw_state, dict) or not isinstance(raw_notes, dict):
        return None, "invalid_json"
    st_works = raw_state.get("works") if raw_state.get("works") is not None else {}
    nt_works = raw_notes.get("works") if raw_notes.get("works") is not None else {}
    if not isinstance(st_works, dict) or not isinstance(nt_works, dict):
        return None, "invalid_json"
    clean_works = {}
    for wkey, w in st_works.items():
        if not isinstance(wkey, str) or len(wkey) > 512:
            continue
        media_k, sep, folder_k = wkey.partition(":")
        if not sep or not folder_k.strip() or media_k not in reader_state._READER_ALLOWED_MEDIA:
            continue
        cw = _clean_import_work(w, media=media_k)
        if cw is not None:
            clean_works[wkey] = cw
    clean_notes = {}
    for wkey, nlist in nt_works.items():
        if not isinstance(wkey, str) or len(wkey) > 512 or not isinstance(nlist, list):
            continue
        media_k, sep, folder_k = wkey.partition(":")
        if not sep or not folder_k.strip() or media_k not in reader_state._READER_ALLOWED_MEDIA:
            continue
        cleaned_list = []
        seen_ids = set()
        for item in nlist:
            cn = _clean_import_note(item)
            if cn and cn["id"] not in seen_ids:
                seen_ids.add(cn["id"])
                cleaned_list.append(cn)
        if cleaned_list:
            clean_notes[wkey] = cleaned_list
    inc_state = {"prefs": reader_state._clamp_media_prefs(raw_state.get("prefs")), "works": clean_works}
    inc_notes = {"works": clean_notes}
    return (inc_state, inc_notes), None


def _diff_reader_import(cur_state, cur_notes, inc_state, inc_notes):
    cur_works = {k: reader_state._work_for_read(v, media=k.split(":", 1)[0] if ":" in str(k) else None)
                 for k, v in (cur_state.get("works") or {}).items() if isinstance(v, dict)}
    inc_works = inc_state.get("works") or {}
    works_c = {"new": 0, "newer_here": 0, "newer_in_file": 0, "same": 0}
    bms_c = {"new": 0, "newer_here": 0, "newer_in_file": 0, "same": 0}
    notes_c = {"new": 0, "newer_here": 0, "newer_in_file": 0, "same": 0}

    cur_bm_map = {}
    for wkey, w in cur_works.items():
        media_k = wkey.split(":", 1)[0] if ":" in str(wkey) else None
        for bm in reader_state._normalize_bookmarks(w, now=0, media=media_k):
            cur_bm_map[(wkey, reader_state._bookmark_place_key(bm, media=media_k))] = bm

    for wkey, iw in inc_works.items():
        media_k = wkey.split(":", 1)[0] if ":" in str(wkey) else None
        cw = cur_works.get(wkey)
        if cw is None:
            works_c["new"] += 1
        else:
            cu = int(cw.get("updated_at") or 0)
            iu = int(iw.get("updated_at") or 0)
            if iu > cu:
                works_c["newer_in_file"] += 1
            elif cu > iu:
                works_c["newer_here"] += 1
            else:
                works_c["same"] += 1
        for bm in reader_state._normalize_bookmarks(iw, now=0, media=media_k):
            cbm = cur_bm_map.get((wkey, reader_state._bookmark_place_key(bm, media=media_k)))
            if cbm is None:
                bms_c["new"] += 1
            else:
                cc = int(cbm.get("created_at") or 0)
                ic = int(bm.get("created_at") or 0)
                if ic > cc:
                    bms_c["newer_in_file"] += 1
                elif cc > ic:
                    bms_c["newer_here"] += 1
                else:
                    bms_c["same"] += 1

    cur_notes_by_id = {}
    for wkey, nlist in (cur_notes.get("works") or {}).items():
        if not isinstance(nlist, list):
            continue
        for n in nlist:
            if isinstance(n, dict) and n.get("id"):
                cur_notes_by_id[n["id"]] = n
    for wkey, nlist in (inc_notes.get("works") or {}).items():
        for n in nlist:
            cn = cur_notes_by_id.get(n["id"])
            if cn is None:
                notes_c["new"] += 1
            else:
                cu = int(cn.get("updated_at") or cn.get("created_at") or 0)
                iu = int(n.get("updated_at") or n.get("created_at") or 0)
                if iu > cu:
                    notes_c["newer_in_file"] += 1
                elif cu > iu:
                    notes_c["newer_here"] += 1
                else:
                    notes_c["same"] += 1

    return {"works": works_c, "bookmarks": bms_c, "notes": notes_c}


def _merge_bookmark_lists(primary, secondary, media=None):
    combined = list(primary) + list(secondary)
    by_key = {}
    order = []
    for bm in combined:
        pk = reader_state._bookmark_place_key(bm, media=media)
        if pk not in by_key:
            by_key[pk] = dict(bm)
            order.append(pk)
        else:
            prev = by_key[pk]
            bc = int(bm.get("created_at") or 0)
            pc = int(prev.get("created_at") or 0)
            if bc > pc:
                by_key[pk] = dict(bm)
            elif bc == pc and not prev.get("name") and bm.get("name"):
                prev["name"] = bm["name"]
    items = [by_key[k] for k in order]
    items.sort(key=lambda b: int(b.get("created_at") or 0), reverse=True)
    return items


def _apply_reader_import(cur_state, cur_notes, inc_state, inc_notes, mode):
    if mode == "replace":
        return (
            {"prefs": reader_state._clamp_media_prefs(inc_state.get("prefs")), "works": dict(inc_state.get("works") or {})},
            {"works": {k: reader_state._sorted_work_notes(list(v), k) for k, v in (inc_notes.get("works") or {}).items() if v}},
        )

    cur_works = {k: reader_state._work_for_read(v, media=k.split(":", 1)[0] if ":" in str(k) else None)
                 for k, v in (cur_state.get("works") or {}).items() if isinstance(v, dict)}
    inc_works = inc_state.get("works") or {}
    out_works = {}
    for wkey in set(cur_works) | set(inc_works):
        media_k = wkey.split(":", 1)[0] if ":" in str(wkey) else None
        cw = cur_works.get(wkey)
        iw = inc_works.get(wkey)
        if cw is None:
            out_works[wkey] = dict(iw)
        elif iw is None:
            out_works[wkey] = dict(cw)
        else:
            cu = int(cw.get("updated_at") or 0)
            iu = int(iw.get("updated_at") or 0)
            winner, loser = (iw, cw) if iu > cu else (cw, iw)
            merged = dict(winner)
            if mode == "merge":
                merged["bookmarks"] = _merge_bookmark_lists(
                    reader_state._normalize_bookmarks(winner, now=0, media=media_k),
                    reader_state._normalize_bookmarks(loser, now=0, media=media_k),
                    media=media_k,
                )
            out_works[wkey] = merged

    by_id = {}
    for wkey, nlist in (cur_notes.get("works") or {}).items():
        if not isinstance(nlist, list):
            continue
        for n in nlist:
            if isinstance(n, dict) and n.get("id"):
                by_id[n["id"]] = (wkey, dict(n))
    for wkey, nlist in (inc_notes.get("works") or {}).items():
        for n in nlist:
            nid = n["id"]
            if nid not in by_id:
                by_id[nid] = (wkey, dict(n))
            else:
                _, cn = by_id[nid]
                cu = int(cn.get("updated_at") or cn.get("created_at") or 0)
                iu = int(n.get("updated_at") or n.get("created_at") or 0)
                if iu > cu:
                    by_id[nid] = (wkey, dict(n))
    out_notes_works = {}
    for wkey, n in by_id.values():
        out_notes_works.setdefault(wkey, []).append(n)
    for wkey in list(out_notes_works):
        out_notes_works[wkey] = reader_state._sorted_work_notes(out_notes_works[wkey], wkey)

    return {"prefs": cur_state["prefs"], "works": out_works}, {"works": out_notes_works}


def _backup_reader_sort_key(name):
    parts = name.split("-")
    if len(parts) >= 3:
        suffix = int(parts[3]) if len(parts) >= 4 and parts[3].isdecimal() else 0
        return (parts[1], parts[2], suffix, name)
    return ("", "", 0, name)


def _backup_reader_files():
    import shutil
    backups_root = os.path.join(paths.STORE_DIR, "backups")
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    name = f"reader-{stamp}"
    # Within one second the next number follows the highest one there, so a pruned name is never reused
    try:
        taken = [nm for nm in os.listdir(backups_root) if nm == name or nm.startswith(name + "-")]
    except OSError:
        taken = []
    if taken:
        last = max((_backup_reader_sort_key(nm)[2] for nm in taken), default=0)
        name = f"{name}-{last + 1}"
    dest = os.path.join(backups_root, name)
    os.makedirs(dest, exist_ok=True)
    for src in (reader_state._reader_state_path(), reader_state._reader_notes_path()):
        if os.path.isfile(src):
            shutil.copy2(src, os.path.join(dest, os.path.basename(src)))
    try:
        entries = [
            nm for nm in os.listdir(backups_root)
            if nm.startswith("reader-") and os.path.isdir(os.path.join(backups_root, nm))
        ]
        entries.sort(key=_backup_reader_sort_key)
        for old in entries[:-_READER_BACKUPS_MAX]:
            if old == name:
                continue
            shutil.rmtree(os.path.join(backups_root, old), ignore_errors=True)
    except OSError:
        pass
    return dest
