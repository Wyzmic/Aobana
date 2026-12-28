
import os
import re
import sqlite3
import threading
from aobana import paths
from aobana.utils import media_connections, MEDIA_TABLES
from aobana import media as _registry

# The Custom-shaped media (aobana/media.py): Custom, and each added medium `like` it, in the order shown
_CUSTOM_MEDIA = tuple(m for m in _registry.SHOWN if _registry.shape(m) == 'custom')
from aobana.search.result_cache import (
    _file_fingerprint, db_fingerprint,
)


_BACKGROUND_READERS = set()
_BACKGROUND_READERS_LOCK = threading.Lock()


_MEDIA_LIBRARY = {}
_MEDIA_LIBRARY_LOCK = threading.Lock()
_MEDIA_SCHEDULE_LOCK = threading.Lock()
_MEDIA_SCHEDULED = set()


def _library_sort_key(name):
    from aobana.search.titles import get_sort_key
    return get_sort_key(name)


def get_media_library(dbs, db_epub=None, db_manga=None):
    dbs = media_connections(dbs, db_epub, db_manga)
    key = db_fingerprint(*dbs.values())
    cached = _media_library_cached(key)
    if cached is not None:
        return cached
    with _MEDIA_LIBRARY_LOCK:
        cached = _media_library_cached(key)
        if cached is not None:
            return cached
        return _compute_media_library(dbs, key=key)


# The list last answered, for the databases' files and the media switched on as they were then
_ANSWERED = (None, None)


def files_state():
    on = paths.media_state()
    return tuple(_file_fingerprint(paths.media_db(m)) if on.get(_registry.KIND[m]) else None for m in _registry.CODED)


def answered_library(state):
    kept, items = _ANSWERED
    return items if kept == state else None


def keep_answered(state, dbs, items):
    global _ANSWERED
    if state == files_state() and all(entry is None or entry[1] is None or dbs.get(m) is not None
                                      for m, entry in zip(_registry.CODED, state)) and not unreadable_media(dbs):
        _ANSWERED = (state, items)


MEDIA_SECONDS_PER_GB = 0.1
_MEDIA_COMPUTE = {"started": None, "expected": None}


MEDIA_CACHE_FORM = 3


def _media_cache_path():
    return paths.companion('media_cache.json')


def _media_cache_read():
    try:
        import json
        with open(_media_cache_path(), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _media_library_cached(key):
    got = _MEDIA_LIBRARY.get(key)
    if got is not None:
        return got
    data = _media_cache_read()
    if data and data.get("key") == repr(key) and data.get("form") == MEDIA_CACHE_FORM and isinstance(data.get("items"), list):
        _MEDIA_LIBRARY.clear()
        _MEDIA_LIBRARY[key] = data["items"]
        return data["items"]
    return None


def _db_bytes(dbs):
    total = 0
    for entry in db_fingerprint(*dbs.values()):
        if entry:
            total += sum(st[1] for st in entry[1:] if st)
    return total


def media_library_status(dbs, db_epub=None, db_manga=None):
    import time
    dbs = media_connections(dbs, db_epub, db_manga)
    db_subs = dbs.get("subs")
    key = db_fingerprint(*dbs.values())
    if _media_library_cached(key) is not None:
        return {"ready": True}
    if db_subs is not None:
        try:
            prepared = _ranges_ready(db_subs)
        except sqlite3.DatabaseError:
            prepared = True
        if not prepared:
            from aobana.utils import outdated_sources
            need = {'requires_index': True} if outdated_sources(db_subs, 'subs') else {'requires_tables': ['source_ranges']}
            return dict({'ready': False, 'elapsed': 0, 'remaining': None}, **need)
    _schedule_warm(key)
    started = _MEDIA_COMPUTE["started"] or time.monotonic()
    expected = _MEDIA_COMPUTE["expected"] or _media_expected_seconds(dbs)
    elapsed = time.monotonic() - started
    return {"ready": False, "elapsed": round(elapsed, 1),
            "remaining": round(expected-elapsed, 1) if expected > elapsed else None}


def _schedule_warm(key):
    with _MEDIA_SCHEDULE_LOCK:
        if key in _MEDIA_SCHEDULED:
            return
        _MEDIA_SCHEDULED.add(key)

    def build():
        try:
            warm_media_library()
        finally:
            with _MEDIA_SCHEDULE_LOCK:
                _MEDIA_SCHEDULED.discard(key)
    threading.Thread(target=build, daemon=True).start()


def _media_expected_seconds(dbs, db_epub=None, db_manga=None):
    dbs = media_connections(dbs, db_epub, db_manga)
    data = _media_cache_read() or {}
    rate = data.get("seconds_per_gb") or MEDIA_SECONDS_PER_GB
    return rate * _db_bytes(dbs) / 1024 ** 3


def warm_media_library_at_start():
    from aobana.search import foreground
    warm_media_library(foreground.patient())


def warm_media_library(give_way=lambda: None):
    # The readings the page draws over names, asked at each page's start; then the names inside the works too,
    # from media_inner.json.gz or built: a filter meanwhile shows the works
    for step in (get_media_library, name_reading_pieces, inner_names):
        give_way()
        if paths.db_dir_missing():
            return
        if not _warm_step(step):
            return


def _warm_step(step):
    conns = {}
    try:
        on = paths.media_state()
        for media, (path, kind) in {"subs": (paths.subs_db(), "subs"), "epub": (paths.epub_db(), "books"), "manga": (paths.manga_db(), "manga"), "custom": (paths.custom_db(), "custom"), "audio": (paths.audio_db(), "audio"),
                                    **{x["name"]: (paths.media_db(x["name"]), x["kind"]) for x in _registry.EXTRA}}.items():
            conns[media] = paths.open_index(path, MEDIA_TABLES[media], check_same_thread=False) if on.get(kind) else None
        with _BACKGROUND_READERS_LOCK:
            _BACKGROUND_READERS.update(c for c in conns.values() if c is not None)
        step(conns)
        return True
    except Exception:
        return False
    finally:
        with _BACKGROUND_READERS_LOCK:
            _BACKGROUND_READERS.difference_update(conns.values())
        for c in conns.values():
            if c is not None:
                c.close()


def _compute_media_library(dbs, db_epub=None, key=None, db_manga=None):
    dbs = media_connections(dbs, db_epub, db_manga)
    import time
    _MEDIA_COMPUTE["started"] = time.monotonic()
    _MEDIA_COMPUTE["expected"] = _media_expected_seconds(dbs)
    opened = []
    try:
        conns = [c for c in dbs.values() if c is not None]
        for c in conns:
            if not c.in_transaction:
                c.execute('BEGIN')
                opened.append(c)
        out = _each_readable(dbs, _count_media_library, key)
        if key in _UNREADABLE:
            out.sort(key=lambda it: _library_sort_key(it["folder"]))
    finally:
        for c in opened:
            c.rollback()
        seconds = time.monotonic() - _MEDIA_COMPUTE["started"]
        _MEDIA_COMPUTE["started"] = _MEDIA_COMPUTE["expected"] = None
    if db_fingerprint(*dbs.values()) != key:
        return out
    _MEDIA_LIBRARY.clear()
    _MEDIA_LIBRARY[key] = out
    if key in _UNREADABLE:
        return out
    size = _db_bytes(dbs)
    tmp = None
    try:
        import json
        path = _media_cache_path()
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"key": repr(key), "form": MEDIA_CACHE_FORM, "items": out, "seconds": round(seconds, 2),
                       "seconds_per_gb": round(seconds / (size / 1024 ** 3), 3) if size else None},
                      f, ensure_ascii=False)
        os.replace(tmp, path)
    except OSError:
        if tmp:
            try:
                os.remove(tmp)
            except OSError:
                pass
    return out


# SQLite's codes for a file it cannot read: SQLITE_IOERR, SQLITE_CORRUPT, SQLITE_NOTADB
_DAMAGE_CODES = (10, 11, 26)
# The media left out of the lists because their database is damaged, for the databases of `key`
_UNREADABLE = {}


def _damaged(error):
    return (getattr(error, 'sqlite_errorcode', None) or 0) & 0xff in _DAMAGE_CODES


def _ranges_ready(db_subs):
    from aobana.indexing.source_ranges import ready
    if ready(db_subs):
        return True
    try:
        db_subs.execute("SELECT v FROM meta WHERE k='source_ranges_version'").fetchone()
    except sqlite3.DatabaseError as error:
        if _damaged(error):
            raise
    return False


def _each_readable(dbs, work, key):
    try:
        return work(dbs)
    except sqlite3.DatabaseError as error:
        if not _damaged(error):
            raise
    out, bad = [], set()
    for media, db in dbs.items():
        if db is None:
            continue
        try:
            out.extend(work({**dict.fromkeys(dbs), media: db}))
        except sqlite3.DatabaseError as error:
            if not _damaged(error):
                raise
            bad.add(media)
    _UNREADABLE[key] = _UNREADABLE.get(key, set()) | bad
    for old in [k for k in _UNREADABLE if k != key]:
        _UNREADABLE.pop(old, None)
    return out


def unreadable_media(dbs):
    bad = _UNREADABLE.get(db_fingerprint(*dbs.values()), ())
    return [media for media in dbs if media in bad]


def _count_media_library(dbs, db_epub=None, db_manga=None):
    dbs = media_connections(dbs, db_epub, db_manga)
    db_subs = dbs.get("subs")
    db_epub = dbs.get("epub")
    db_manga = dbs.get("manga")
    items = {}
    if db_subs is not None:
        try:
            from aobana.indexing.source_ranges import counts
            if _ranges_ready(db_subs):
                rows = counts(db_subs)
                lines = None
            else:
                raise sqlite3.OperationalError('Subtitle source ranges need explicit table preparation.')
            for sid, relpath, count in rows:
                show = re.split(r"[\\/]", relpath)[0]
                it = items.setdefault(("subs", show), {
                    "media": "subs", "folder": show, "author": "", "episodes": 0, "lines": 0})
                it["episodes"] += 1
                it["lines"] += count
        except sqlite3.Error:
            raise
    if db_epub is not None:
        try:
            from aobana import utils
            stats_sql = ("SELECT source_id, SUM(lines), COUNT(*) FROM chapters GROUP BY source_id"
                         if utils.has_chapters(db_epub) else
                         "SELECT source_id, COUNT(*), COUNT(DISTINCT file) FROM epubs GROUP BY source_id")
            stats = {sid: (n, ch) for sid, n, ch in db_epub.execute(stats_sql)}
            for sid, relpath, title, author in db_epub.execute(
                    "SELECT id, relpath, title, author FROM sources"):
                name = title or (relpath[:-5] if relpath.lower().endswith(".epub") else relpath)
                n, ch = stats.get(sid, (0, 0))
                it = items.setdefault(("epub", name), {
                    "media": "epub", "folder": name, "author": author or "", "episodes": 0, "lines": 0})
                it["episodes"] += ch
                it["lines"] += n
        except sqlite3.Error:
            raise
    if db_manga is not None:
        try:
            lines = dict(db_manga.execute(
                "SELECT source_id, COUNT(*) FROM manga GROUP BY source_id").fetchall())
            for sid, series in db_manga.execute("SELECT id, title FROM sources"):
                it = items.setdefault(("manga", series), {
                    "media": "manga", "folder": series, "author": "", "episodes": 0, "lines": 0})
                it["episodes"] += 1
                it["lines"] += lines.get(sid, 0)
        except sqlite3.Error:
            raise
    if dbs.get('audio') is not None:
        # An audiobook title: its volumes and their sentences, and its author, the one most of its volumes name
        authors = {}
        for title, author, n in dbs['audio'].execute("SELECT title, author, COUNT(*) FROM sources WHERE author != ? GROUP BY title, author", ('',)):
            if (n, len(author)) > authors.get(title, (0, 0, ''))[:2]:
                authors[title] = (n, len(author), author)
        for title, volumes, lines in dbs['audio'].execute("SELECT title, COUNT(*), SUM(lines) FROM sources GROUP BY title"):
            items[('audio', title)] = {'media': 'audio', 'folder': title, 'author': authors.get(title, (0, 0, ''))[2],
                                       'episodes': volumes, 'lines': lines or 0}
    for m in _CUSTOM_MEDIA:
        if dbs.get(m) is None:
            continue
        from aobana.search.custom import all_sources, lone_file
        sources = None
        table = _registry.TABLE[m]
        for category, files, lines in dbs[m].execute(f'SELECT path, files, lines FROM {table}_folders WHERE parent = ? AND path != ?', ('', '')):
            items[(m, category)] = {'media': m, 'folder': category, 'author': '', 'episodes': files, 'lines': lines}
            if files == 1:
                # A category of one file under its own name opens that file
                sources = sources if sources is not None else all_sources(dbs[m])[1]
                alone = lone_file(sources, category)
                if alone is not None:
                    items[(m, category)]['file'] = alone['file']
    return sorted(items.values(), key=lambda it: _library_sort_key(it["folder"]))


MEDIA_SORTS = {"name": None, "parts_desc": ("episodes", True), "parts_asc": ("episodes", False),
               "lines_desc": ("lines", True), "lines_asc": ("lines", False), "read_desc": None,
               "known_desc": None, "known_asc": None}
# read_desc: the works last read in Reading mode first, the latest first; the rest by name after.
# known_desc / known_asc: the share of the words known, the easiest or the hardest first (coverage.py).


INNER_CACHE_FORM = 4
_INNER_FIELDS = ("inner", "media", "folder", "title", "trail", "match")
_INNER = {}
_INNER_LOCK = threading.Lock()
_INNER_PROGRESS = {"started": None, "done": 0, "total": 0}
INNER_SUBS_WEIGHT = 2


def _inner_cache_path():
    return paths.companion('media_inner.json.gz')


def _inner_cache_read(key):
    import gzip
    import json
    try:
        with gzip.open(_inner_cache_path(), "rt", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict) or data.get("key") != repr(key) or data.get("form") != INNER_CACHE_FORM:
            return None
        return [dict(r[6], **dict(zip(_INNER_FIELDS, r[:6]))) for r in data["rows"]]
    except (OSError, ValueError, EOFError, KeyError, TypeError, IndexError):
        return None


def _inner_cache_write(key, out, seconds):
    import gzip
    import json
    path = _inner_cache_path()
    tmp = path + ".tmp"
    rows = [[it[k] for k in _INNER_FIELDS] + [{k: v for k, v in it.items() if k not in _INNER_FIELDS}] for it in out]
    try:
        paths.make_dirs(os.path.dirname(path))
        with gzip.open(tmp, "wt", encoding="utf-8") as f:
            json.dump({"key": repr(key), "form": INNER_CACHE_FORM, "seconds": round(seconds, 2), "rows": rows},
                      f, ensure_ascii=False, separators=(",", ":"))
        os.replace(tmp, path)
    except OSError:
        try:
            os.remove(tmp)
        except OSError:
            pass


def inner_names(dbs):
    import time
    key = db_fingerprint(*dbs.values())
    got = _INNER.get(key)
    if got is not None:
        return got
    with _INNER_LOCK:
        got = _INNER.get(key)
        if got is not None:
            return got
        _INNER_PROGRESS.update(started=time.monotonic(), done=0, total=0)
        try:
            out = _inner_cache_read(key)
            built = out is None
            if built:
                out = _each_readable(dbs, _build_inner_names, key)
        finally:
            seconds = time.monotonic() - _INNER_PROGRESS["started"]
            _INNER_PROGRESS["started"] = None
        if db_fingerprint(*dbs.values()) != key:
            return out
        _INNER.clear()
        _INNER[key] = out
        if built and key not in _UNREADABLE:
            _inner_cache_write(key, out, seconds)
        return out


def inner_names_now(dbs):
    import time
    key = db_fingerprint(*dbs.values())
    got = _INNER.get(key)
    if got is not None:
        return got, None
    _schedule_warm(key)
    started, done, total = (_INNER_PROGRESS[k] for k in ("started", "done", "total"))
    remaining = None
    # Guessed from the first 2 % on, when the rate has settled
    if started and total and done > total / 50:
        remaining = round(max(0.0, (time.monotonic() - started) * (total - done) / done), 1)
    return None, {"remaining": remaining}


def _build_inner_names(dbs):
    from aobana.utils import fold_title_filter, has_chapters, has_chapter_folder
    from aobana.search import titles
    out = []
    progress = _INNER_PROGRESS
    subs, epub, manga, audio = dbs.get("subs"), dbs.get("epub"), dbs.get("manga"), dbs.get("audio")
    progress["total"] = (
        (subs.execute("SELECT COUNT(*) FROM sources").fetchone()[0] * INNER_SUBS_WEIGHT if subs is not None else 0)
        + (epub.execute("SELECT COUNT(*) FROM chapters").fetchone()[0] if epub is not None and has_chapters(epub) else 0)
        + (manga.execute("SELECT COUNT(*) FROM sources").fetchone()[0] if manga is not None else 0)
        + (audio.execute("SELECT COUNT(*) FROM sources").fetchone()[0] if audio is not None else 0)
        + sum(dbs[m].execute("SELECT COUNT(*) FROM sources").fetchone()[0] for m in _CUSTOM_MEDIA if dbs.get(m) is not None))

    from aobana.search.furigana import name_filter_texts

    def add(kind, media, work, name, trail, **link):
        # Matched on the part the row shows, after the work's name: a book's author before it is the work's own row
        cut = name.find(work + "｜")
        shown = name[cut + len(work) + 1:] if cut >= 0 else name
        # A reading drawn over a word finds it too, and the word without it (furigana.name_filter_texts)
        own = "\n".join(fold_title_filter(text).replace(fold_title_filter(work), "\n")
                        for text in name_filter_texts(shown or name))
        out.append(dict(link, inner=kind, media=media, folder=work, title=name, trail=trail, match=own))
        if kind == "file":
            progress["done"] += INNER_SUBS_WEIGHT if media == "subs" else 1

    if subs is not None:
        seen = set()
        for (relpath,) in subs.execute("SELECT relpath FROM sources ORDER BY relpath"):
            parts = re.split(r"[\\/]", relpath)
            for n in range(2, len(parts)):
                if (parts[0], n, parts[n - 1]) not in seen:
                    seen.add((parts[0], n, parts[n - 1]))
                    add("folder", "subs", parts[0], parts[n - 1], parts[1:n - 1], file=relpath)
            add("file", "subs", parts[0], titles.get_formatted_title(subs, relpath), parts[1:-1], file=relpath)
    if epub is not None and has_chapters(epub):
        works = {sid: title or (relpath[:-5] if relpath.lower().endswith(".epub") else relpath)
                 for sid, relpath, title in epub.execute("SELECT id, relpath, title FROM sources")}
        folder_sql = "MAX(folder)" if has_chapter_folder(epub) else "NULL"
        seen = set()
        for sid, file, book_folder in epub.execute(
                f"SELECT source_id, file, {folder_sql} FROM chapters GROUP BY file ORDER BY file"):
            work = works.get(sid)
            if work is None:
                continue
            if book_folder and (work, book_folder) not in seen:
                seen.add((work, book_folder))
                add("folder", "epub", work, book_folder, [], file=file)
            add("file", "epub", work, titles.format_book_title(file, db_epub=epub), [], file=file)
    if manga is not None:
        for series, volume in manga.execute("SELECT title, volume FROM sources ORDER BY relpath"):
            file = f"{series}\\{volume}"
            add("file", "manga", series, titles.format_manga_title(file), [], file=file)
    if dbs.get("audio") is not None:
        for title, volume in dbs["audio"].execute("SELECT title, volume FROM sources ORDER BY relpath"):
            file = f"{title}\\{volume}"
            add("file", "audio", title, titles.format_audiobook_title(file), [], file=file)
    for m in _CUSTOM_MEDIA:
        custom = dbs.get(m)
        if custom is None:
            continue
        from aobana.search.custom import all_sources, lone_file_map
        metadata, sources = all_sources(custom)
        sources = [s for s in sources if not metadata.get(s["relpath"], {}).get("folder_page")]
        lone_map = lone_file_map(sources)
        shown = set()
        for path, name, files in custom.execute(
                f"SELECT path, name, files FROM {_registry.TABLE[m]}_folders WHERE parent != ? AND files > 0 ORDER BY order_key, path", ("",)):
            if path in lone_map:
                # Its one file under its own name stands for it, as on the folder's page
                continue
            parts = path.split("/")
            add("folder", m, parts[0], name, parts[1:-1], path=path)
        for category in {s["category"] for s in sources}:
            alone = lone_map.get(category)
            if alone is not None:
                # The work's own row opens it already
                shown.add(alone["relpath"])
        for s in sources:
            if s["relpath"] in shown:
                continue
            parts = s["path"].split("/")
            add("file", m, s["category"], titles.format_custom_title(parts[-1]), parts[1:-1],
                path="/".join(parts[:-1]) or s["category"], file=s["file"])
    return out


def _inner_match(words, it, items, works_of):
    own = [w for w in words if w in it["match"]]
    if not own:
        return False
    if len(own) == len(words):
        return True
    if not works_of:
        from aobana.utils import fold_title_filter
        from aobana.search.furigana import name_filter_texts
        for work in items:
            works_of[(work["media"], work["folder"])] = "\n".join(
                fold_title_filter(t) for t in (*name_filter_texts(work["folder"]), work["author"]))
    work = works_of.get((it["media"], it["folder"]), "")
    return all(w in it["match"] or w in work for w in words)


def media_page(items, media="all", needle="", offset=0, limit=0, folder=None, sort="name", inner=None, read_at=None,
               coverage=None):
    if folder is not None:
        rows = [it for it in items if it["folder"] == folder and media in ("all", it["media"])]
        return {"items": rows[:1], "total": len(rows[:1]), "has_more": False}
    from aobana.utils import title_filter_match, title_filter_words
    # Each word typed in the work's name or its author, in any order
    words = title_filter_words(needle)
    if words:
        from aobana.search.furigana import name_filter_texts
    rows = [it for it in items
            if media in ("all", it["media"])
            and (not words or title_filter_match(words, *name_filter_texts(it["folder"]), it["author"]))]
    key = MEDIA_SORTS.get(sort)
    unread_from = None
    if key:
        rows = sorted(rows, key=lambda it: it[key[0]] or 0, reverse=key[1])
    elif sort in ("known_desc", "known_asc") and coverage is not None:
        from aobana.search.coverage import sort_items
        rows = sort_items(rows, coverage, hardest=sort == "known_asc")
    elif sort == "read_desc" and read_at:
        rows = sorted(rows, key=lambda it: -read_at.get((it["media"], it["folder"]), 0))
        # The 未読 line goes above the first work never read, only when some were read and some not
        read = sum(1 for it in rows if read_at.get((it["media"], it["folder"]), 0) > 0)
        if 0 < read < len(rows):
            unread_from = read
    works = len(rows)
    if words and inner:
        # A name inside a work: each word in its own part or in the work's name and author, one at least in its own
        works_of = {}
        rows = rows + [{k: v for k, v in it.items() if k != "match"} for it in inner
                       if media in ("all", it["media"]) and _inner_match(words, it, items, works_of)]
    page = rows[offset:offset + limit] if limit else rows[offset:]
    return {"items": page, "total": len(rows), "works": works, "unread_from": unread_from,
            "has_more": offset + len(page) < len(rows),
            "parts_vary": len({it.get("episodes") or 0 for it in rows}) > 1,
            "shows": sum(1 for it in items if it["media"] == "subs"),
            "books": sum(1 for it in items if it["media"] == "epub"),
            "manga": sum(1 for it in items if it["media"] == "manga"),
            "custom": sum(1 for it in items if it["media"] == "custom"),
            **{x["name"]: sum(1 for it in items if it["media"] == x["name"]) for x in _registry.EXTRA},
            "audio": sum(1 for it in items if it["media"] == "audio")}


_NAME_PIECES = {}
_NAME_PIECES_LOCK = threading.Lock()
_KANA_BRACKET_RE = re.compile(r"[(（《\[［][ぁ-ゖァ-ヺーゝゞヽヾ・]")


def _shown_names(dbs):
    from aobana.search import titles
    from aobana.utils import has_chapters, has_chapter_folder
    out = set()

    def add(*names):
        out.update(n for n in names if n and _KANA_BRACKET_RE.search(n))

    subs, epub, manga, audio = (dbs.get(k) for k in ("subs", "epub", "manga", "audio"))
    if subs is not None:
        for (relpath,) in subs.execute("SELECT relpath FROM sources"):
            if _KANA_BRACKET_RE.search(relpath):
                add(*re.split(r"[\\/]", relpath)[:-1], titles.get_formatted_title(subs, relpath))
    if epub is not None:
        titles.load_book_authors(epub)
        for (title,) in epub.execute("SELECT title FROM sources"):
            add(title)
        if has_chapters(epub):
            folder_sql = "folder" if has_chapter_folder(epub) else "NULL"
            for file, folder in epub.execute(f"SELECT file, {folder_sql} FROM chapters"):
                add(folder)
                if _KANA_BRACKET_RE.search(file):
                    add(titles.format_book_title(file, db_epub=epub))
    if manga is not None:
        for title, volume in manga.execute("SELECT title, volume FROM sources"):
            add(title, volume, titles.format_manga_title(f"{title}\\{volume}"))
    if audio is not None:
        for title, volume in audio.execute("SELECT title, volume FROM sources"):
            add(title, volume, titles.format_audiobook_title(f"{title}\\{volume}"))
        for (title,) in audio.execute("SELECT title FROM audio_chapters"):
            add(title)
    for m in _CUSTOM_MEDIA:
        custom = dbs.get(m)
        if custom is None:
            continue
        for path, name in custom.execute(f"SELECT path, name FROM {_registry.TABLE[m]}_folders"):
            add(name, *path.split("/"))
        for relpath, title in custom.execute("SELECT relpath, title FROM sources"):
            parts = relpath.replace("\\", "/").split("/")
            add(title, *parts[:-1])
            if _KANA_BRACKET_RE.search(parts[-1]):
                add(titles.format_custom_title(parts[-1]))
    return out


def name_reading_pieces(dbs):
    from aobana.search.furigana import name_reading_pieces as pieces
    key = db_fingerprint(*dbs.values())
    with _NAME_PIECES_LOCK:
        if key not in _NAME_PIECES:
            out = pieces(sorted(set(_each_readable(dbs, _shown_names, key))))
            _NAME_PIECES.clear()
            _NAME_PIECES[key] = out
        return _NAME_PIECES[key]
