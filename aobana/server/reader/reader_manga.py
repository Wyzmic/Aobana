import json
import os
import threading
import sqlite3
import json as _json
from collections import OrderedDict
from aobana import paths
from aobana.server.library import library
from aobana.server.reader import reader_parts
from aobana.server.reader import reader_state


def manga_page_location(db_manga, rowid):
    if db_manga is None:
        return None
    try:
        rowid = int(rowid)
    except (TypeError, ValueError, OverflowError):
        return None
    got = db_manga.execute(
        "SELECT m.source_id, p.page FROM manga m JOIN manga_pages p ON p.rowid = m.rowid "
        "WHERE m.rowid = ?", (rowid,)).fetchone()
    return (got[0], got[1]) if got else None


_MOKURO_PAGES = {}
# Every page request thread reads and evicts it: one lock, and each request keeps its own pages
_MOKURO_LOCK = threading.Lock()


def _mokuro_pages(db_manga, source_id):
    if db_manga is None:
        return None, []
    got = db_manga.execute("SELECT relpath FROM sources WHERE id = ?", (source_id,)).fetchone()
    if not got:
        return None, []
    mokuro = paths.resolve_media_path('manga', got[0])
    if not mokuro or not os.path.isfile(mokuro):
        return None, []
    try:
        key = (mokuro, os.path.getmtime(mokuro))
        with _MOKURO_LOCK:
            pages = _MOKURO_PAGES.get(key)
        if pages is None:
            with open(mokuro, encoding="utf-8-sig") as fh:
                pages = json.load(fh).get("pages") or []
            with _MOKURO_LOCK:
                while len(_MOKURO_PAGES) >= 3 and key not in _MOKURO_PAGES:
                    _MOKURO_PAGES.pop(next(iter(_MOKURO_PAGES)))
                _MOKURO_PAGES[key] = pages
        return mokuro, pages
    except (OSError, ValueError, AttributeError):
        return None, []


def manga_volume_image_dirs(mokuro):
    if not mokuro:
        return None
    folder = mokuro[:-len(".mokuro")] if mokuro.lower().endswith(".mokuro") else mokuro
    roots = [os.path.realpath(root) for root in paths.media_roots('manga')]
    home = next((root for root in roots if library._inside(mokuro, root)), None)
    return (folder, home, ())


def _plain_files(folder):
    real = os.path.realpath(folder)
    try:
        with os.scandir(real) as found:
            return real, {entry.name for entry in found if entry.is_file(follow_symlinks=False)}
    except (FileNotFoundError, NotADirectoryError):
        return real, False
    except OSError:
        return real, None


def _image_under(folder, base, img, listed):
    path = os.path.join(folder, img)
    if listed is not None:
        parent, name = os.path.split(path)
        if parent not in listed:
            listed[parent] = _plain_files(parent)
        real, names = listed[parent]
        if names is False:
            return None
        if names and name in names:
            image = os.path.join(real, name)
            return image if library._inside(image, base) else None
    image = os.path.realpath(path)
    return image if library._inside(image, base) and os.path.isfile(image) else None


def manga_volume_image_in_dirs(dirs, img, listed=None):
    if not dirs or not img:
        return None
    folder, home, _extras = dirs
    return _image_under(folder, home, img, listed) if home else None


def manga_volume_image_path(db_manga, source_id, page):
    mokuro, pages = _mokuro_pages(db_manga, source_id)
    try:
        img = pages[page - 1].get("img_path") if 1 <= page <= len(pages) else None
    except AttributeError:
        return None
    return manga_volume_image_in_dirs(manga_volume_image_dirs(mokuro), img)


def _manga_db_fallback(db_manga, folder, file_key, source_id, reason, detail=""):
    reader_state._log_reader_fallback("manga", file_key, reason, detail)
    if source_id is not None:
        rows = []
        bounds = None
        try:
            if db_manga.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='source_ranges'").fetchone():
                sr = db_manga.execute(
                    "SELECT MIN(first_rowid), MAX(last_rowid) FROM source_ranges WHERE source_id = ?",
                    (source_id,),
                ).fetchone()
                if sr and sr[0] is not None:
                    bounds = (sr[0], sr[1])
            elif folder and db_manga.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='manga_repeat_titles'").fetchone():
                rt = db_manga.execute("SELECT spans FROM manga_repeat_titles WHERE title = ?", (folder,)).fetchone()
                if rt and rt[0]:
                    spans = _json.loads(rt[0])
                    if spans:
                        bounds = (min(s[0] for s in spans), max(s[1] for s in spans))
        except (sqlite3.OperationalError, ValueError, TypeError):
            bounds = None
        if bounds is not None:
            rows = db_manga.execute(
                "SELECT m.rowid, m.line, COALESCE(p.page, 1) AS page FROM manga m "
                "LEFT JOIN manga_pages p ON p.rowid = m.rowid "
                "WHERE m.rowid BETWEEN ? AND ? AND m.source_id = ? ORDER BY m.rowid ASC",
                (bounds[0], bounds[1], source_id),
            ).fetchall()
        if not rows:
            rows = db_manga.execute(
                "SELECT m.rowid, m.line, COALESCE(p.page, 1) AS page FROM manga m "
                "LEFT JOIN manga_pages p ON p.rowid = m.rowid "
                "WHERE m.source_id = ? ORDER BY m.rowid ASC",
                (source_id,),
            ).fetchall()
    else:
        rows = db_manga.execute(
            "SELECT m.rowid, m.line, COALESCE(p.page, 1) AS page FROM manga m "
            "LEFT JOIN manga_pages p ON p.rowid = m.rowid "
            "WHERE m.file = ? ORDER BY m.rowid ASC",
            (file_key,),
        ).fetchall()
    from aobana.search.engine import query_highlight_args
    from aobana.search.furigana import highlight_and_furigana, work_key
    wk = work_key("manga", file_key)
    hl = query_highlight_args("", "manga")
    by_page = OrderedDict()
    total_chars = 0
    for r in rows:
        reader_parts._part_check()
        pno = int(r["page"] or 1)
        line = r["line"]
        total_chars += len(line)
        by_page.setdefault(pno, []).append({
            "box": None,
            "vertical": True,
            "font_size": 16,
            "text": line,
            "html": highlight_and_furigana(line, mark=False, bold=False, work=wk, **hl),
        })
    pages = [{
        "page": pno,
        "img_width": 0,
        "img_height": 0,
        "image_url": None,
        "blocks": blks,
    } for pno, blks in by_page.items()]
    return {
        "media": "manga",
        "folder": folder,
        "file": file_key,
        "source_id": source_id,
        "source": "db",
        "fallback_reason": reason,
        "pages": pages,
        "char_count": total_chars,
    }


def _load_manga_volume(db_manga, folder, file_key):
    if "\\" in file_key:
        series, volume = file_key.split("\\", 1)
    else:
        series, volume = folder, file_key
    src = db_manga.execute(
        "SELECT id, relpath, title, volume FROM sources WHERE title = ? AND volume = ? LIMIT 1",
        (series, volume),
    ).fetchone()
    if src is None:
        return None

    source_id = src["id"]
    relpath = src["relpath"]
    mokuro_path = paths.resolve_media_path("manga", relpath)
    if not mokuro_path or not os.path.isfile(mokuro_path):
        return _manga_db_fallback(db_manga, folder, file_key, source_id, "file_missing", relpath)

    try:
        with open(mokuro_path, encoding="utf-8-sig") as fh:
            doc = _json.load(fh)
        raw_pages = doc.get("pages") if isinstance(doc, dict) else None
        if not isinstance(raw_pages, list):
            raise ValueError("missing pages list")
    except (OSError, ValueError, TypeError) as exc:
        return _manga_db_fallback(db_manga, folder, file_key, source_id, "file_unreadable", f"{type(exc).__name__}: {exc}")

    from aobana.indexing import manga_fused, manga_indexer as m_idx
    from aobana.search.engine import query_highlight_args
    from aobana.search.furigana import highlight_and_furigana, work_key
    from aobana.utils import normalize_manga_text
    wk = work_key("manga", file_key)
    hl = query_highlight_args("", "manga")

    img_dirs = manga_volume_image_dirs(mokuro_path)
    listed = {}
    pages_out = []
    total_chars = 0
    excl_log = getattr(m_idx, "_EXCLUDED_LOG", None)
    excl_mark = len(excl_log) if isinstance(excl_log, list) else 0
    try:
        for page_no, pg in enumerate(raw_pages, 1):
            reader_parts._part_check()
            if not isinstance(pg, dict):
                continue
            img_w = int(pg.get("img_width") or 0)
            img_h = int(pg.get("img_height") or 0)
            has_img = manga_volume_image_in_dirs(img_dirs, pg.get("img_path"), listed) is not None
            image_url = f"/manga/image/{source_id}/{page_no}" if has_img else None
            raws = m_idx.attach_ruby(pg)
            page_items = []
            for blk in m_idx.reading_order(pg):
                if not has_img:
                    reader_parts._part_check()
                raw_lines = [str(ln) for ln in (blk.get("lines") or []) if str(ln).strip()]
                if not raw_lines:
                    continue
                joined = raws.get(id(blk), "".join(raw_lines).strip())
                if not joined:
                    continue
                vert = bool(blk.get("vertical"))
                cleaned = m_idx.VERTICAL_COLON_RE.sub("…", joined) if vert else joined
                unfused = m_idx.unfuse_ruby(normalize_manga_text(cleaned))
                norm_txt = manga_fused.unfuse(unfused)[0] or unfused or joined
                box = blk.get("box")
                if not (isinstance(box, list) and len(box) == 4):
                    box = None
                fbox = [float(v) for v in box] if box else None
                page_items.append((fbox, norm_txt, {
                    "box": fbox,
                    "vertical": vert,
                    "font_size": int(blk.get("font_size") or 16),
                    "lines": raw_lines,
                    "text": norm_txt,
                }))
            blks_out = []
            for norm_txt, item in m_idx.dedupe_page_blocks(page_items):
                total_chars += len(norm_txt)
                item["html"] = None if has_img else highlight_and_furigana(norm_txt, mark=False, bold=False, work=wk, **hl)
                blks_out.append(item)
            pages_out.append({
                "page": page_no,
                "img_width": img_w,
                "img_height": img_h,
                "image_url": image_url,
                "blocks": blks_out,
            })
    except (ValueError, TypeError, KeyError, AttributeError) as exc:
        return _manga_db_fallback(db_manga, folder, file_key, source_id, "file_unreadable", f"{type(exc).__name__}: {exc}")
    finally:
        if isinstance(excl_log, list):
            del excl_log[excl_mark:]

    return {
        "media": "manga",
        "folder": series,
        "file": file_key,
        "source_id": source_id,
        "source": "file",
        "fallback_reason": None,
        "pages": pages_out,
        "char_count": total_chars,
    }
