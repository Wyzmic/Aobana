
import concurrent.futures
import json
import multiprocessing
import os
import re
import sqlite3
import threading
import time

from aobana import media as registry, paths
from aobana.utils import end_with_parent, parallel_available, read_only_uri, track_pool
from aobana.search import iplusone

# 2: a reading inside a subtitle tag no longer counts. 3: no ruby reading counts, a ruby word once.
# 4: a name Sudachi knows does not count, nor a tag starting a Custom line. 5: a drawn
# gloss does not count, nor 13 sounds (iplusone.SOUNDS); a katakana word JMdict knows does. 6: ウフッ is
# a sound. Bump it when what a sentence counts changes (iplusone.row_units, analyze); a saved i+1
# search goes with it (result_cache). A change to the sounds list needs no bump: the figures are saved
# under iplusone.sounds_key() too.
COVERAGE_FORM = 6
# The corpora whose index appends ruby, read with their stored line (iplusone.row_units)
_RUBY_MEDIA = ("subs", "epub", "manga")
SAVE_EVERY = 5.0
# A first guess at the time a sentence takes (2.5 to 5.6 µs on a large library); a first run
# also looks up every form in the dictionary once.
DEFAULT_SECONDS_PER_ROW = 8e-6
# A count of fewer rows than this runs in one process: starting the workers costs more.
PARALLEL_FROM = 100_000
# About this many rows go to a worker at a time.
CHUNK_ROWS = 50_000
# The tables, in the order counted.
CORPORA = tuple((m, registry.TABLE[m], registry.KIND[m]) for m in registry.SHOWN)
# A target no row holds: analyze then counts a sentence's words and nothing else.
_NO_TARGET = ("",)

_LOCK = threading.Lock()
_STATE = {"running": None, "done": 0, "total": 0, "started": None, "expected": None, "retry_after": 0.0,
          "blocked": None, "wanted": False}
# The last count that ended with files counted, for the notice the page keeps until it is closed:
# {"id", "seconds"}
_FINISHED = {}
_FINISHED_IDS = iter(range(1, 1 << 62))
# Set by the server: what keeps a count from starting ("index", "check") or None. The count, an
# index run and a check never run at once.
_BUSY = [lambda: None]


def set_busy_check(fn):
    _BUSY[0] = fn


def start_lock():
    return _LOCK


def running():
    return _STATE["running"] is not None
_READY = {}
# The same key -> the media a damaged database leaves out of the figures
_LEFT_OUT = {}
_DISK_MISS = None


def _pack_figures(figures):
    packed = {}
    for (media, work), fig in figures.items():
        packed.setdefault(media, {})[work] = fig
    return packed


def _unpack_figures(raw):
    if not isinstance(raw, dict):
        return None
    out = {}
    for media, works in raw.items():
        if not isinstance(works, dict):
            continue
        for work, fig in works.items():
            if isinstance(fig, dict):
                out[(media, work)] = fig
    return out


def _load_ready(fingerprint, key):
    global _DISK_MISS
    path = _cache_path()
    try:
        st = os.stat(path)
    except OSError:
        return None
    sig = (fingerprint, key, st.st_mtime_ns, st.st_size)
    if _DISK_MISS == sig:
        return None
    # Only a file read and found unusable is remembered as a miss: a read that failed for a
    # moment (FileBusy, raised) is tried again next time
    try:
        data = json.loads(paths.read_text(path, encoding="utf-8") or "null")
    except ValueError:
        _DISK_MISS = sig
        return None
    if (isinstance(data, dict) and data.get("form") == COVERAGE_FORM and data.get("policy") == iplusone.POLICY
            and data.get("sounds") == iplusone.sounds_key()
            and data.get("fingerprint") == fingerprint and data.get("db_key") == key
            and isinstance(data.get("figures"), dict)):
        figs = _unpack_figures(data["figures"])
        if figs is not None:
            return figs
    _DISK_MISS = sig
    return None


def _cache_path():
    return paths.companion("coverage_cache.json")


def _db_path(media):
    return paths.media_db(media)


def _read_cache(fingerprint):
    try:
        data = json.loads(paths.read_text(_cache_path(), encoding="utf-8") or "null")
    except ValueError:
        data = None
    if (not isinstance(data, dict) or data.get("form") != COVERAGE_FORM or data.get("policy") != iplusone.POLICY
            or data.get("sounds") != iplusone.sounds_key()
            or data.get("fingerprint") != fingerprint or not isinstance(data.get("sources"), dict)):
        rate = data.get("seconds_per_row") if isinstance(data, dict) else None
        return {"form": COVERAGE_FORM, "policy": iplusone.POLICY, "sounds": iplusone.sounds_key(),
                "fingerprint": fingerprint,
                "seconds_per_row": rate, "sources": {}}
    return data


def _write_cache(data):
    path = _cache_path()
    paths.make_dirs(os.path.dirname(path))
    tmp = f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"
    # A write that fails (a full disk) takes its part-written copy with it
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise
    for attempt in range(20):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if attempt == 19:
                try:
                    os.remove(tmp)
                except OSError:
                    pass
                raise
            time.sleep(0.05)
        except OSError:
            try:
                os.remove(tmp)
            except OSError:
                pass
            raise


def sentence_counts(tokens, vocab):
    _, known, total = iplusone.analyze(tokens, _NO_TARGET, vocab, target_known=False)
    return known, total


def _work_of(media, row):
    if media == "subs":
        return re.split(r"[\\/]", row["relpath"])[0]
    if media == "epub":
        rel = row["relpath"]
        return row["title"] or (rel[:-5] if rel.lower().endswith(".epub") else rel)
    if media in ("manga", "audio"):
        return row["title"]
    return row["category"]


def _sources(conn, media):
    conn.row_factory = sqlite3.Row
    try:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(sources)")}
        want = [c for c in ("id", "relpath", "file_hash", "index_format", "title", "category") if c in cols]
        rows = conn.execute(f"SELECT {', '.join(want)} FROM sources").fetchall()
    finally:
        conn.row_factory = None
    lines = _line_counts(conn, media)
    out = []
    for r in rows:
        r = dict(r)
        r.setdefault("title", None)
        r.setdefault("category", None)
        key = "\t".join((r["relpath"] or "", r.get("file_hash") or "", str(r.get("index_format") or "")))
        out.append((r["id"], key, _work_of(media, r), lines.get(r["id"], 0)))
    return out


def _line_counts(conn, media):
    try:
        if media == "subs":
            from aobana.indexing.source_ranges import ready, counts
            if ready(conn):
                return {sid: n for sid, _, n in counts(conn)}
        if media == "epub":
            from aobana import utils
            if utils.has_chapters(conn):
                return dict(conn.execute("SELECT source_id, SUM(lines) FROM chapters GROUP BY source_id"))
        if registry.shape(media) in ("custom", "audio"):
            return dict(conn.execute("SELECT id, lines FROM sources"))
        table = dict((m, t) for m, t, _ in CORPORA)[media]
        return dict(conn.execute(f"SELECT source_id, COUNT(*) FROM {table} GROUP BY source_id"))
    except sqlite3.Error:
        return {}


def _open(media_on):
    conns = {}
    for media, _, kind in CORPORA:
        path = _db_path(media)
        if media_on.get(kind) and paths.is_database(path):
            conns[media] = sqlite3.connect(read_only_uri(path), uri=True, check_same_thread=False)
    return conns


def _db_key(conns):
    from aobana.search.result_cache import db_fingerprint
    return repr(db_fingerprint(*(conns.get(m) for m, _, _ in CORPORA)))


def _figures(plan, sources):
    sums = {}
    for media, items in plan.items():
        got = sources.get(media, {})
        for _, key, work, _ in items:
            c = got.get(key)
            if c:
                s = sums.setdefault((media, work), [0, 0, 0, 0, 0, 0])
                for i, v in enumerate(c):
                    s[i] += v
    out = {}
    for k, (_, rows, known, total, i0, i1) in sums.items():
        out[k] = {"sentences": rows,
                  "known": round(100.0 * known / total, 1) if total else None,
                  "i0": round(100.0 * i0 / rows, 1) if rows else None,
                  "i1": round(100.0 * i1 / rows, 1) if rows else None}
    return out


def _iter_media_rows(conn, media, table, todo, total_files):
    cols = f"source_id, base_forms, clean_text, {'line' if media in _RUBY_MEDIA else 'NULL'}"
    if len(todo) * 2 < total_files:
        spans_sql = None
        if media == "subs":
            from aobana.indexing.source_ranges import ready
            if ready(conn):
                spans_sql = "SELECT first_rowid, last_rowid FROM source_ranges WHERE source_id = ? ORDER BY first_rowid"
        elif media == "epub":
            from aobana import utils
            if utils.has_chapters(conn):
                spans_sql = "SELECT first_rowid, last_rowid FROM chapters WHERE source_id = ? ORDER BY first_rowid"
        if spans_sql:
            for sid in sorted(todo):
                for lo, hi in conn.execute(spans_sql, (sid,)).fetchall():
                    for row in conn.execute(
                        f"SELECT {cols} FROM {table} WHERE rowid BETWEEN ? AND ?",
                        (lo, hi),
                    ):
                        if row[0] == sid:
                            yield row
            return
    for row in conn.execute(f"SELECT {cols} FROM {table}"):
        yield row


def _add_sentence(c, known, total):
    c[0] += 1
    if total:
        c[1] += 1
        c[2] += known
        c[3] += total
        if known == total:
            c[4] += 1
        elif total - known == 1:
            c[5] += 1


_WORKER = {}


def _init_count_worker(vocab_json):
    end_with_parent()
    _WORKER["vocab"] = iplusone.Vocabulary(vocab_json["singles"], vocab_json["phrases"],
                                           vocab_json["fingerprint"], vocab_json["entries"])
    _WORKER["conns"] = {}


def _count_chunk(media, table, db_path, items):
    vocab = _WORKER["vocab"]
    conn = _WORKER["conns"].get(db_path)
    if conn is None:
        conn = _WORKER["conns"][db_path] = sqlite3.connect(read_only_uri(db_path), uri=True)
    out = []
    for sid, key, spans in items:
        c = [0, 0, 0, 0, 0, 0]
        for lo, hi in spans:
            for row_sid, base_forms, clean_text, line in conn.execute(
                    f"SELECT source_id, base_forms, clean_text, {'line' if media in _RUBY_MEDIA else 'NULL'} FROM {table}"
                    " WHERE rowid BETWEEN ? AND ?", (lo, hi)):
                if row_sid == sid:
                    _add_sentence(c, *sentence_counts(iplusone.row_units(base_forms, clean_text, media, line), vocab))
        out.append((key, c))
    return out


def _spans(conn, media, table):
    sql = None
    if media == "subs":
        from aobana.indexing.source_ranges import ready
        if ready(conn):
            sql = "SELECT source_id, first_rowid, last_rowid FROM source_ranges ORDER BY source_id, first_rowid"
    elif media == "epub":
        from aobana import utils
        if utils.has_chapters(conn):
            sql = "SELECT source_id, first_rowid, last_rowid FROM chapters ORDER BY source_id, first_rowid"
    if sql is None:
        sql = f"SELECT source_id, MIN(rowid), MAX(rowid) FROM {table} GROUP BY source_id"
    out = {}
    for sid, lo, hi in conn.execute(sql):
        out.setdefault(sid, []).append((lo, hi))
    return out


def _db_file(conn):
    for _, name, path in conn.execute("PRAGMA database_list"):
        if name == "main":
            return path
    return None


def _leave_out(plan, media, error):
    from aobana.search.media_tab import _damaged
    if not _damaged(error):
        raise error
    plan.pop(media, None)


def _count_parallel(vocab, conns, plan, cache, stop, workers):
    fp = vocab.fingerprint
    tasks = []
    for media, table, _ in CORPORA:
        if media not in plan:
            continue
        done = cache["sources"].setdefault(media, {})
        keep = {key for _, key, _, _ in plan[media]}
        for key in [k for k in done if k not in keep]:
            del done[key]
        todo = [(sid, key, n) for sid, key, _, n in plan[media] if key not in done]
        if not todo:
            continue
        try:
            spans = _spans(conns[media], media, table)
        except sqlite3.DatabaseError as error:
            _leave_out(plan, media, error)
            continue
        db_path = _db_file(conns[media])
        chunk, rows = [], 0
        for sid, key, n in todo:
            chunk.append((sid, key, spans.get(sid, [])))
            rows += n
            if rows >= CHUNK_ROWS:
                tasks.append((media, table, db_path, chunk, rows))
                chunk, rows = [], 0
        if chunk:
            tasks.append((media, table, db_path, chunk, rows))
        for sid, key, _ in todo:
            if not spans.get(sid):
                done[key] = [0, 0, 0, 0, 0, 0]
    if not tasks:
        _write_cache(cache)
        return True
    t0 = time.monotonic()
    last_save = t0
    counted = 0
    ctx = multiprocessing.get_context("spawn")
    pool = track_pool(concurrent.futures.ProcessPoolExecutor(max_workers=workers, mp_context=ctx,
                                                             initializer=_init_count_worker,
                                                             initargs=(vocab.to_json(),)))
    finished = False
    first = None
    try:
        futures = {pool.submit(_count_chunk, media, table, db_path, items): (media, rows)
                   for media, table, db_path, items, rows in tasks}
        pending = set(futures)
        while pending:
            got, pending = concurrent.futures.wait(pending, timeout=0.5,
                                                   return_when=concurrent.futures.FIRST_COMPLETED)
            for fut in got:
                media, rows = futures[fut]
                done = cache["sources"][media]
                try:
                    for key, c in fut.result():
                        done[key] = c
                except sqlite3.DatabaseError as error:
                    _leave_out(plan, media, error)
                counted += rows
                with _LOCK:
                    _STATE["done"] += rows
            now = time.monotonic()
            with _LOCK:
                done_now, total = _STATE["done"], _STATE["total"]
                if done_now and total and _STATE["started"] is not None:
                    # The speed from the first chunk done on, over a second at least: the workers'
                    # start counts nothing, and from the start the first figure was many times the real
                    if first is None:
                        first = (now, done_now)
                    elif done_now > first[1] and now - first[0] >= 1.0:
                        _STATE["expected"] = (now - _STATE["started"]
                                              + (total - done_now) * (now - first[0]) / (done_now - first[1]))
            stopping = stop()
            if stopping or now - last_save >= SAVE_EVERY:
                cur = iplusone.current()
                if cur is None or cur.fingerprint != fp:
                    return False
                _write_cache(cache)
                last_save = now
            if stopping:
                return False
        if counted >= 1000:
            cache["seconds_per_row"] = (time.monotonic() - t0) / counted
        _write_cache(cache)
        finished = True
        return True
    finally:
        # Taken before the shutdown, which may empty the list; each waited for once ended: a worker
        # still closing held the database open, and Windows renames or deletes no open file
        procs = list((getattr(pool, "_processes", None) or {}).values())
        pool.shutdown(wait=finished, cancel_futures=True)
        if not finished:
            for proc in procs:
                try:
                    proc.terminate()
                except OSError:
                    pass
            for proc in procs:
                proc.join(5)


def _count(vocab, conns, plan, cache, stop):
    fp = vocab.fingerprint
    last_save = time.monotonic()
    t0 = time.monotonic()
    counted = 0
    scanned = 0
    for media, table, _ in CORPORA:
        if media not in plan:
            continue
        done = cache["sources"].setdefault(media, {})
        keep = {key for _, key, _, _ in plan[media]}
        for key in [k for k in done if k not in keep]:
            del done[key]
        todo = {sid: key for sid, key, _, _ in plan[media] if key not in done}
        if not todo:
            continue
        conn = conns[media]
        acc, finished, prev, whole = {}, set(), None, True
        conn.execute("BEGIN")
        try:
            for sid, base_forms, clean_text, line in _iter_media_rows(conn, media, table, todo, len(plan[media])):
                scanned += 1
                if sid != prev:
                    if prev in todo:
                        finished.add(prev)
                    if sid in finished:
                        # Rows of one file out of order (not seen so far): its counts are saved only whole, at the end
                        whole = False
                        finished.discard(sid)
                        done.pop(todo[sid], None)
                    prev = sid
                key = todo.get(sid)
                if key is None:
                    continue
                c = acc.get(sid)
                if c is None:
                    c = acc[sid] = [0, 0, 0, 0, 0, 0]
                known, total = sentence_counts(iplusone.row_units(base_forms, clean_text, media, line), vocab)
                c[0] += 1
                if total:
                    c[1] += 1
                    c[2] += known
                    c[3] += total
                    if known == total:
                        c[4] += 1
                    elif total - known == 1:
                        c[5] += 1
                counted += 1
                if not counted % 2000:
                    now = time.monotonic()
                    with _LOCK:
                        _STATE["done"] += 2000
                        if _STATE["done"] >= 2000 and _STATE["total"] and _STATE["started"] is not None:
                            _STATE["expected"] = (now - _STATE["started"]) * _STATE["total"] / _STATE["done"]
                    stopping = stop()
                    if stopping or now - last_save >= SAVE_EVERY:
                        cur = iplusone.current()
                        if cur is None or cur.fingerprint != fp:
                            return False
                        if whole:
                            for s in finished:
                                done[todo[s]] = acc[s]
                        if scanned <= counted * 1.25:
                            cache["seconds_per_row"] = (now - t0) / counted
                        _write_cache(cache)
                        last_save = now
                    if stopping:
                        return False
        except sqlite3.DatabaseError as error:
            _leave_out(plan, media, error)
            continue
        finally:
            conn.rollback()
        for sid, key in todo.items():
            done[key] = acc.get(sid, [0, 0, 0, 0, 0, 0])
        if counted and scanned <= counted * 1.25 and (counted >= 1000 or cache.get("seconds_per_row") is None):
            cache["seconds_per_row"] = (time.monotonic() - t0) / counted
        _write_cache(cache)
    return True


def _run(fingerprint, stop):
    from aobana.search.media_tab import _BACKGROUND_READERS, _BACKGROUND_READERS_LOCK
    conns = {}
    failed = False
    try:
        vocab = iplusone.current()
        if vocab is None or vocab.fingerprint != fingerprint:
            return
        conns = _open(paths.media_state())
        with _BACKGROUND_READERS_LOCK:
            _BACKGROUND_READERS.update(conns.values())
        key = _db_key(conns)
        plan = {}
        for media, conn in conns.items():
            try:
                plan[media] = _sources(conn, media)
            except sqlite3.DatabaseError as error:
                _leave_out(plan, media, error)
        cache = _read_cache(fingerprint)
        todo = sum(n for media, items in plan.items() for _, k, _, n in items
                   if k not in cache["sources"].get(media, {}))
        workers = paths.index_workers()
        parallel = workers > 1 and todo >= PARALLEL_FROM and parallel_available()
        rate = cache.get("seconds_per_row") or DEFAULT_SECONDS_PER_ROW / (workers if parallel else 1)
        with _LOCK:
            _STATE.update(done=0, total=todo, started=time.monotonic(), expected=todo * rate)
        if parallel:
            whole = _count_parallel(vocab, conns, plan, cache, stop, workers)
        else:
            whole = _count(vocab, conns, plan, cache, stop)
        if whole and todo:
            with _LOCK:
                _FINISHED.clear()
                _FINISHED.update(id=next(_FINISHED_IDS), seconds=round(time.monotonic() - _STATE["started"]))
        if whole:
            figs = _figures(plan, cache["sources"])
            packed = _pack_figures(figs)
            damaged = [media for media in conns if media not in plan]
            # Not saved with a media left out: the file does not say which, and the next start counts that one again
            if not damaged and (cache.get("db_key") != key or cache.get("figures") != packed):
                cache["db_key"] = key
                cache["figures"] = packed
                _write_cache(cache)
            with _LOCK:
                _READY.clear()
                _READY[(fingerprint, key)] = figs
                _LEFT_OUT.clear()
                if damaged:
                    _LEFT_OUT[(fingerprint, key)] = damaged
    except (sqlite3.Error, OSError, concurrent.futures.BrokenExecutor):
        failed = True
    finally:
        with _BACKGROUND_READERS_LOCK:
            _BACKGROUND_READERS.difference_update(conns.values())
        for c in conns.values():
            c.close()
        with _LOCK:
            _STATE.update(running=None, started=None, expected=None,
                          retry_after=time.monotonic() + 5.0 if failed else 0.0)


def status(dbs):
    vocab = iplusone.current()
    if vocab is None:
        return {"words": False}
    fp = vocab.fingerprint
    key = repr(_fingerprint_of(dbs))
    with _LOCK:
        figures = _READY.get((fp, key))
        idle = _STATE["running"] is None
    # The figures saved by a count before a restart; not read while a count runs and saves every few seconds
    if figures is None and idle:
        loaded = _load_ready(fp, key)
        if loaded is not None:
            with _LOCK:
                figures = _READY.get((fp, key))
                if figures is None:
                    _READY.clear()
                    _READY[(fp, key)] = loaded
                    figures = loaded
    if figures is not None:
        damaged = _LEFT_OUT.get((fp, key))
        return {"words": True, "ready": True, "figures": figures, **({"unreadable": damaged} if damaged else {})}
    with _LOCK:
        if _STATE["running"] is None:
            _STATE["wanted"] = True
            _start(fp)
        running_now = _STATE["running"]
        blocked = _STATE["blocked"]
        started = _STATE["started"]
        expected = _STATE["expected"]
        total = _STATE["total"]
        done = min(_STATE["done"], total)
    if running_now is None and blocked:
        return {"words": True, "ready": False, "blocked": blocked, "done": 0, "total": 0}
    elapsed = time.monotonic() - (started or time.monotonic())
    return {"words": True, "ready": False, "elapsed": round(elapsed, 1),
            "remaining": round(max(0.0, expected - elapsed), 1) if expected is not None else None,
            "expected": round(expected, 1) if expected is not None else None,
            "done": done, "total": total}


def _start(fp):
    if _STATE["running"] is not None or not _STATE["wanted"]:
        return
    if time.monotonic() < _STATE.get("retry_after", 0.0):
        return
    busy = _BUSY[0]()
    _STATE["blocked"] = busy
    if busy:
        return
    _STATE.update(running=fp, wanted=False, done=0, total=0, started=time.monotonic(), expected=None)
    _FINISHED.clear()
    threading.Thread(target=_run, args=(fp, lambda: iplusone.current() is None), daemon=True).start()


def progress():
    with _LOCK:
        if _STATE["running"] is None and _STATE["wanted"]:
            vocab = iplusone.current()
            if vocab is None:
                _STATE.update(wanted=False, blocked=None)
            else:
                _start(vocab.fingerprint)
        out = {"running": _STATE["running"] is not None,
               "blocked": _STATE["blocked"] if _STATE["running"] is None and _STATE["wanted"] else None,
               "finished": dict(_FINISHED) or None}
        if out["running"]:
            started = _STATE["started"] or time.monotonic()
            elapsed = time.monotonic() - started
            expected = _STATE["expected"]
            out.update(done=min(_STATE["done"], _STATE["total"]), total=_STATE["total"],
                       remaining=round(max(0.0, expected - elapsed), 1) if expected is not None else None)
        return out


def dismiss(notice_id):
    with _LOCK:
        if _FINISHED.get("id") == notice_id:
            _FINISHED.clear()


def _fingerprint_of(dbs):
    from aobana.search.result_cache import db_fingerprint
    return db_fingerprint(*(dbs.get(m) for m, _, _ in CORPORA))


# (fingerprint, db key, media) -> {cache key: counts}: one corpus's per-file counts, read once from
# the cache when a count is done
_FILE_COUNTS = {}


def figure(c):
    _, rows, known, total, i0, i1 = c
    return {"sentences": rows,
            "known": round(100.0 * known / total, 1) if total else None,
            "i0": round(100.0 * i0 / rows, 1) if rows else None,
            "i1": round(100.0 * i1 / rows, 1) if rows else None}


def source_counts(dbs, media, conn):
    st = status(dbs)
    if not st.get("ready"):
        return None, st
    st.pop("figures", None)
    fp = iplusone.current().fingerprint
    key = (fp, repr(_fingerprint_of(dbs)), media)
    with _LOCK:
        got = _FILE_COUNTS.get(key)
    if got is None:
        got = _read_cache(fp)["sources"].get(media, {})
        with _LOCK:
            _FILE_COUNTS.clear()
            _FILE_COUNTS[key] = got
    cols = {r[1] for r in conn.execute("PRAGMA table_info(sources)")}
    want = ", ".join(c if c in cols else "''" for c in ("id", "relpath", "file_hash", "index_format"))
    out = {}
    for sid, relpath, file_hash, index_format in conn.execute(f"SELECT {want} FROM sources"):
        c = got.get("\t".join((relpath or "", file_hash or "", str(index_format or ""))))
        if c:
            out[sid] = c
    return out, st


def sort_items(rows, figures, hardest):
    out = []
    for it in rows:
        f = figures.get((it["media"], it["folder"]))
        out.append(dict(it, coverage=f) if f else dict(it, coverage=None))
    have = [it for it in out if it["coverage"] and it["coverage"]["known"] is not None]
    none = [it for it in out if not (it["coverage"] and it["coverage"]["known"] is not None)]
    have.sort(key=lambda it: it["coverage"]["known"], reverse=not hardest)
    return have + none
