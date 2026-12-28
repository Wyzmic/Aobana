import json
import math
import os
import re
import sqlite3
import threading
import time
import unicodedata
from collections import Counter

from aobana import paths

PAIRS_FILE = "audiobook-pairs.json"
VERSION = 1
# The sentences of one audiobook looked for in the books, one from each stretch of it
PAIR_TRIES = 30
# The fewest letters a sentence looked for has: a shorter one is said in other books too
PAIR_MIN_KEY = 14
# The fewest different kanji it has: the books' rows that may say it are found by them
PAIR_MIN_KANJI = 3
# A book is the audiobook's when it says at least this many of the sentences, and this share
PAIR_MIN_HITS = 3
PAIR_MIN_SHARE = 0.1
# Another book is the audiobook's too when it says this share of the first's: another edition
PAIR_EDITION = 0.5
# The looking stops once one book says this many, from this many tried, and no other book any
PAIR_SURE = 8
PAIR_SURE_TRIES = 10
# The most rows read for one sentence: more, and it is too common to tell a book by
PAIR_MAX_ROWS = 300
# How far outside an audiobook's stretch of its book (0 to 1) a note still counts as in it
SPAN_MARGIN = 0.05
# Looked for by its reading where no book says an audiobook's sentences as written (an edition in
# another spelling: 御三 and おさん): a sentence of this many kana or more, said where each of its three
# stretches of PAIR_READING_PART kana is in a book's row. Two of three paired books whose sentences
# differ only at their start; all three still pair the Mac's one such edition, 8 of 19
PAIR_READING_KEY = 18
PAIR_READING_PART = 12

_LOCK = threading.Lock()
_STATE = {"running": False, "done": 0, "total": 0, "error": None, "stop": False}
_KEPT = {}
_KANJI_RE = re.compile(r'[㐀-䶿一-鿿豈-﫿\U00020000-\U0003134f々〆]')


def store_path():
    return os.path.join(paths.STORE_DIR, PAIRS_FILE)


def load():
    path = store_path()
    try:
        stat = os.stat(path)
    except OSError:
        return None
    key = (path, stat.st_mtime_ns, stat.st_size)
    if _KEPT.get("key") != key:
        # A read that fails (FileBusy) raises and is not kept as "never matched"
        try:
            data = json.loads(paths.read_text(path, encoding="utf-8") or "null")
        except ValueError:
            data = None
        if not isinstance(data, dict) or data.get("version") != VERSION:
            data = None
        _KEPT.update(key=key, data=data)
    return _KEPT.get("data")


def save(data):
    path = store_path()
    paths.make_dirs(os.path.dirname(path))
    tmp = f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"
    # A write that fails (a full disk) takes its part-written copy with it
    try:
        with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=1)
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        paths.replace_file(tmp, path)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def stamp(conn):
    if conn is None:
        return [0, ""]
    n, at = conn.execute("SELECT count(*), max(indexed_at) FROM sources").fetchone()
    return [n or 0, str(at or "")]


def _kanji(text):
    return len(set(_KANJI_RE.findall(text)))


def _reading_key(readings):
    return ''.join(ch for ch in unicodedata.normalize('NFKC', readings or '') if unicodedata.category(ch)[0] in 'LNM')


def _tries(rows):
    from aobana.search.audiobook import same_key
    keyed = [(same_key(text), text, words, reads) for text, words, reads in rows]
    seen = Counter(row[0] for row in keyed)
    fit = [row for row in keyed if len(row[0]) >= PAIR_MIN_KEY and seen[row[0]] == 1
           and _kanji(row[0]) >= PAIR_MIN_KANJI]
    if not fit:
        return []
    n = min(PAIR_TRIES, len(fit))
    picked = [max(fit[part * len(fit) // n:(part + 1) * len(fit) // n], key=lambda row: (_kanji(row[0]), len(row[0])))
              for part in range(n)]
    step = next(s for s in (7, 11, 13, 17, 19, 23, 29) if math.gcd(s, n) == 1)
    return [picked[(i * step) % n] for i in range(n)]


def _book_rows(epub, key, text, words, kanji_ready):
    from aobana.indexing import kanji_table
    from aobana.search.engine import fts_phrase
    if kanji_ready:
        query = kanji_table.query(text)
        sql = (f"SELECT e.rowid, e.source_id, e.clean_text FROM epubs e "
               f"WHERE e.rowid IN (SELECT rowid FROM {kanji_table.name('epubs')}(?) LIMIT ?)")
    else:
        found = sorted({w for w in re.findall(r'[^\W_]+', words or '') if len(w) >= 2 and _kanji(w)}, key=lambda w: (-len(w), w))
        if len(found) < 2:
            return []
        query = 'base_forms : (' + ' AND '.join(fts_phrase(w) for w in found[:5]) + ')'
        sql = "SELECT rowid, source_id, clean_text FROM epubs WHERE epubs MATCH ? LIMIT ?"
    rows = epub.execute(sql, (query, PAIR_MAX_ROWS + 1)).fetchall()
    return None if len(rows) > PAIR_MAX_ROWS else rows


def _book_rows_read(epub, reads):
    from aobana.search.engine import fts_phrase
    found = sorted({w for w in re.findall(r'[^\W_]+', reads or '') if len(w) >= 3}, key=lambda w: (-len(w), w))
    if len(found) < 2:
        return []
    rows = epub.execute("SELECT rowid, source_id, readings FROM epubs WHERE epubs MATCH ? LIMIT ?",
                        ('readings : (' + ' AND '.join(fts_phrase(w) for w in found[:5]) + ')', PAIR_MAX_ROWS + 1)).fetchall()
    return None if len(rows) > PAIR_MAX_ROWS else rows


def _reads_like(book_reading, reading):
    part, size = PAIR_READING_PART, len(reading)
    stretches = (reading[:part], reading[(size - part) // 2:(size - part) // 2 + part], reading[-part:])
    return all(stretch in book_reading for stretch in stretches)


def _says(book_key, key):
    return key in book_key or (len(book_key) >= PAIR_MIN_KEY and book_key in key)


def book_stretches(epub):
    return {source_id: (first, last) for source_id, first, last in epub.execute(
        "SELECT source_id, MIN(first_rowid), MAX(last_rowid) FROM chapters GROUP BY source_id")
        if first is not None and last is not None}


def match_audiobook(audio, epub, source_id, stretches, kanji_ready, by_reading=False):
    from aobana.search.audiobook import book_span, same_key
    first, last = book_span(audio, source_id)
    if first is None:
        return 0, {}
    rows = [(row[1], row[2], row[3]) for row in audio.execute(
        "SELECT source_id, clean_text, base_forms, readings FROM audio WHERE rowid BETWEEN ? AND ? ORDER BY rowid",
        (first, last)) if row[0] == source_id and row[1]]
    tried, books = 0, {}
    for key, text, words, reads in _tries(rows):
        reading = _reading_key(reads) if by_reading else ''
        if by_reading and len(reading) < PAIR_READING_KEY:
            continue
        candidates = _book_rows_read(epub, reads) if by_reading else _book_rows(epub, key, text, words, kanji_ready)
        if candidates is None:
            continue
        tried += 1
        said = {}
        for rowid, book, line in candidates:
            if book in said:
                continue
            if _reads_like(_reading_key(line), reading) if by_reading else _says(same_key(line or '', 'epub'), key):
                said[book] = rowid
        for book, rowid in said.items():
            lo, hi = stretches.get(book, (rowid, rowid))
            share = (rowid - lo) / (hi - lo) if hi > lo else 0.0
            entry = books.setdefault(book, [0, share, share])
            entry[0] += 1
            entry[1], entry[2] = min(entry[1], share), max(entry[2], share)
        if tried >= PAIR_SURE_TRIES and len(books) == 1 and next(iter(books.values()))[0] >= PAIR_SURE:
            break
    return tried, books


def decide(tried, books):
    ranked = sorted(books.items(), key=lambda item: (-item[1][0], item[0]))
    if not ranked:
        return []
    top = ranked[0][1][0]
    need = max(PAIR_MIN_HITS, PAIR_MIN_SHARE * tried)
    return [(book, said, lo, hi) for book, (said, lo, hi) in ranked if said >= need and said >= PAIR_EDITION * top]


def _pair_one(audio, epub, source_id, relpath, stretches, kanji_ready, books):
    tried, said = match_audiobook(audio, epub, source_id, stretches, kanji_ready)
    paired = decide(tried, said)
    by = "text"
    if not paired:
        tried_read, said_read = match_audiobook(audio, epub, source_id, stretches, kanji_ready, by_reading=True)
        paired_read = decide(tried_read, said_read)
        if paired_read:
            tried, paired, by = tried_read, paired_read, "reading"
    return tried, [{"audio": relpath, "book": books[book], "said": n, "tried": tried,
                    "span": [round(lo, 4), round(hi, 4)], "by": by}
                   for book, n, lo, hi in paired if book in books]


def _open_pair(audio_path=None, epub_path=None):
    audio = paths.open_index(audio_path or paths.audio_db(), "audio")
    epub = paths.open_index(epub_path or paths.epub_db(), "epubs")
    if audio is None or epub is None:
        for conn in (audio, epub):
            if conn is not None:
                conn.close()
        raise RuntimeError("empty")
    return audio, epub


_PAIR_WORKER = {}


def _init_pair_worker(audio_path, epub_path, stretches, kanji_ready, books):
    from aobana.utils import end_with_parent
    end_with_parent()
    _PAIR_WORKER.update(paths=(audio_path, epub_path), conns=None, stretches=stretches,
                        kanji_ready=kanji_ready, books=books)


def _pair_in_worker(source_id, relpath):
    w = _PAIR_WORKER
    if w["conns"] is None:
        w["conns"] = _open_pair(*w["paths"])
    audio, epub = w["conns"]
    return _pair_one(audio, epub, source_id, relpath, w["stretches"], w["kanji_ready"], w["books"])


def run(stop=lambda: False, progress=lambda done, total: None, workers=None):
    import concurrent.futures
    import multiprocessing
    from aobana.indexing import kanji_table
    audio_path, epub_path = paths.audio_db(), paths.epub_db()
    audio, epub = _open_pair(audio_path, epub_path)
    try:
        before = {"books": stamp(epub), "audio": stamp(audio)}
        kanji_ready = kanji_table.ready(epub, "epubs")
        books = {source_id: relpath for source_id, relpath in epub.execute("SELECT id, relpath FROM sources")}
        stretches = book_stretches(epub)
        audiobooks = audio.execute("SELECT id, relpath FROM sources ORDER BY id").fetchall()
        workers = max(1, min(workers or paths.index_workers(), len(audiobooks) or 1))
        results = [None] * len(audiobooks)
        progress(0, len(audiobooks))
        pool = None
        if workers > 1:
            # Where no process pool can be made (Termux), one process, as preparation.bounded_map does
            try:
                from aobana.utils import track_pool
                pool = track_pool(concurrent.futures.ProcessPoolExecutor(
                    max_workers=workers, mp_context=multiprocessing.get_context("spawn"),
                    initializer=_init_pair_worker, initargs=(audio_path, epub_path, stretches, kanji_ready, books)))
            except (ImportError, OSError, NotImplementedError):
                workers = 1
        if workers == 1:
            for i, (source_id, relpath) in enumerate(audiobooks):
                if stop():
                    return None
                results[i] = _pair_one(audio, epub, source_id, relpath, stretches, kanji_ready, books)
                progress(i + 1, len(audiobooks))
    finally:
        audio.close()
        epub.close()
    if pool is not None:
        done = 0
        try:
            futures = {pool.submit(_pair_in_worker, source_id, relpath): i
                       for i, (source_id, relpath) in enumerate(audiobooks)}
            pending = set(futures)
            while pending and not stop():
                got, pending = concurrent.futures.wait(pending, timeout=0.5,
                                                       return_when=concurrent.futures.FIRST_COMPLETED)
                for future in got:
                    results[futures[future]] = future.result()
                    done += 1
                    progress(done, len(audiobooks))
        except concurrent.futures.process.BrokenProcessPool:
            # A worker that cannot start (a caller's script with no main guard): the rest here
            audio, epub = _open_pair(audio_path, epub_path)
            try:
                for i, (source_id, relpath) in enumerate(audiobooks):
                    if stop():
                        return None
                    if results[i] is None:
                        results[i] = _pair_one(audio, epub, source_id, relpath, stretches, kanji_ready, books)
                        done += 1
                        progress(done, len(audiobooks))
            finally:
                audio.close()
                epub.close()
        finally:
            pool.shutdown(wait=True, cancel_futures=True)
    if stop() or any(result is None for result in results):
        return None
    tried_by, found = {}, []
    for (_, relpath), (tried, rows) in zip(audiobooks, results):
        tried_by[relpath] = tried
        found.extend(rows)
    audio, epub = _open_pair(audio_path, epub_path)
    try:
        after = {"books": stamp(epub), "audio": stamp(audio)}
    finally:
        audio.close()
        epub.close()
    data = {"version": VERSION, "ran_at": time.strftime("%Y-%m-%d %H:%M"),
            "stamp": before if before == after else {"books": [0, ""], "audio": [0, ""]},
            "tried": tried_by, "found": found}
    save(data)
    return data


def _worker():
    from aobana.server import keep_awake
    try:
        with keep_awake.held():
            run(stop=lambda: _STATE["stop"],
                progress=lambda done, total: _STATE.update(done=done, total=total))
    except Exception as error:
        _STATE["error"] = str(error) or type(error).__name__
    finally:
        with _LOCK:
            _STATE.update(running=False, stop=False)


def blocked(busy=None):
    from aobana import utils
    if _STATE["running"]:
        return "running"
    reason = busy() if busy else None
    if reason:
        return reason
    media = paths.media_state()
    if not (media.get("books") and media.get("audio")):
        return "media_off"
    for path, table in ((paths.epub_db(), "epubs"), (paths.audio_db(), "audio")):
        conn = paths.open_index(path, table)
        if conn is None:
            return "empty"
        try:
            if not stamp(conn)[0]:
                return "empty"
            # book_stretches reads the books' chapters
            if table == "epubs" and not utils.has_chapters(conn):
                return "tables"
        except sqlite3.Error:
            return "index"
        finally:
            conn.close()
    return None


def start(busy=None):
    with _LOCK:
        reason = blocked(busy)
        if reason:
            return reason
        _STATE.update(running=True, done=0, total=0, error=None, stop=False)
    threading.Thread(target=_worker, name="audiobook-pairs", daemon=True).start()
    return None


def stop():
    with _LOCK:
        if _STATE["running"]:
            _STATE["stop"] = True


def status():
    with _LOCK:
        return {k: _STATE[k] for k in ("running", "done", "total", "error")}


def _pairs(data):
    out, seen = [], set()
    for p in data.get("found", []):
        if not isinstance(p, dict):
            continue
        pair = (p.get("audio"), p.get("book"))
        if None not in pair and pair not in seen:
            seen.add(pair)
            span = p.get("span") if isinstance(p.get("span"), list) and len(p.get("span")) == 2 else [0.0, 1.0]
            out.append((*pair, p.get("said", 0), p.get("tried", 0), span))
    return out


def _books_named(epub, work):
    rels = [row[0] for row in epub.execute("SELECT relpath FROM sources WHERE title = ?", (work,))]
    if rels or not work:
        return rels
    from aobana.search.audiobook import same_key
    wanted = same_key(work)
    return [rel for rel, title in epub.execute("SELECT relpath, title FROM sources") if wanted and same_key(title) == wanted]


def book_audiobooks(audio, epub, work):
    data = load()
    if data is None:
        return None
    if audio is None or epub is None or not isinstance(work, str):
        return []
    from aobana.search.audiobook import heard_now
    rels = set(_books_named(epub, work))
    pairs = [p for p in _pairs(data) if p[1] in rels]
    if not pairs:
        return []
    ids = {relpath: source_id for source_id, relpath in audio.execute("SELECT id, relpath FROM sources")}
    heard = set(heard_now(audio)[0])
    pairs.sort(key=lambda p: (-(p[2] / p[3]) if p[3] else 0, p[0]))
    out, seen = [], set()
    for audio_rel, _, _, _, span in pairs:
        source_id = ids.get(audio_rel)
        if source_id in heard and source_id not in seen:
            seen.add(source_id)
            out.append((source_id, max(0.0, span[0] - SPAN_MARGIN), min(1.0, span[1] + SPAN_MARGIN), len(out)))
    return out


def summary(audio, epub, busy=None):
    from aobana.search.audiobook import heard_now
    from aobana.search.titles import get_sort_key
    data = load()
    out = {"state": status(), "blocked": blocked(busy), "ran": data is not None,
           "books_n": stamp(epub)[0] if epub is not None else 0, "audio_n": stamp(audio)[0] if audio is not None else 0}
    if data is None or audio is None or epub is None:
        return out
    books = {relpath: (title, author) for relpath, title, author in epub.execute("SELECT relpath, title, author FROM sources")}
    audios = {relpath: (source_id, title, volume) for source_id, relpath, title, volume in
              audio.execute("SELECT id, relpath, title, volume FROM sources")}
    heard = set(heard_now(audio)[0])

    def one(audio_rel):
        source_id, title, volume = audios[audio_rel]
        return {"audio": audio_rel, "title": title, "volume": volume, "heard": source_id in heard}

    grouped = {}
    for audio_rel, book_rel, said, tried, _ in _pairs(data):
        if audio_rel in audios and book_rel in books:
            grouped.setdefault(book_rel, []).append({**one(audio_rel), "said": said, "tried": tried})
    out["ran_at"] = data.get("ran_at", "")
    out["stale"] = data.get("stamp") != {"books": stamp(epub), "audio": stamp(audio)}
    out["books"] = [{"book": rel, "title": books[rel][0], "author": books[rel][1],
                     "audio": sorted(list_, key=lambda a: get_sort_key(f"{a['title']} {a['volume']}"))}
                    for rel, list_ in sorted(grouped.items(), key=lambda item: get_sort_key(books[item[0]][0]))]
    return out
