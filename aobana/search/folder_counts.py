
import bisect
import concurrent.futures
import contextlib
import functools
import re
import sqlite3
import threading
import time
from collections import OrderedDict
from concurrent.futures.process import BrokenProcessPool
from pathlib import Path
from aobana.utils import reraise_interrupted
from aobana.search.furigana import bound_auxiliary, detect_script
from aobana.search import foreground, kept, line_firsts, result_cache, wildcard
from aobana.search.result_cache import db_fingerprint, format_folder_key, _result_folder


_MATCH_COUNTS = OrderedDict()
# Each count's matched rows before ♪ (the rows a scan would read), for lazy_order's MIN_ROWS; the
# keys of _MATCH_COUNTS, dropped with them
_MATCH_READ = {}
_COUNT_RUNS = {}
_REPEAT_BITS = {}
# Each cache is read into a local once: another thread may clear it between a check and a read
_MISSING = object()
_MATCH_LOCK = threading.Lock()


# A medium whose rows name their file (Custom, manga) has its whole text table read for the runs:
# a quarter second on a computer, ten seconds on a phone's storage, at the first search of every start. One
# that takes this long is kept beside the database (kept.py). RUNS_FORM goes up when a title is named or its
# runs are cut otherwise (result_cache._result_folder, line_repeats.runs): the kept ones would name the old way
RUNS_KEEP_S = 0.2
RUNS_FILE, RUNS_FORM = "title_runs.json", 1


def _kept_runs(at, m_type):
    entry = kept.entry(RUNS_FILE, RUNS_FORM, at, m_type)
    try:
        titles, starts, ends = entry["titles"], entry["starts"], entry["ends"]
        names = [titles[i] for i in entry["names"]]
        return (starts, ends, names, set(entry["by_line"])) if len(starts) == len(ends) == len(names) else None
    except (KeyError, IndexError, TypeError):
        return None


def _keep_runs(at, m_type, got):
    starts, ends, names, by_line = got
    place = {}
    numbers = [place.setdefault(name, len(place)) for name in names]
    kept.keep(RUNS_FILE, RUNS_FORM, at, m_type, {"starts": starts, "ends": ends, "names": numbers,
                                                 "titles": list(place), "by_line": sorted(by_line)})


def _count_runs_of(conn, m_type):
    key = (db_fingerprint(conn), m_type)
    got = _COUNT_RUNS.get(key, _MISSING)
    if got is _MISSING:
        from aobana.indexing import line_repeats
        got = _kept_runs(*key)
        if got is None:
            started = time.monotonic()
            got = line_repeats.runs(conn, m_type)
            if got is not None and time.monotonic() - started >= RUNS_KEEP_S and db_fingerprint(conn) == key[0]:
                _keep_runs(*key, got)
        if len(_COUNT_RUNS) > 8:
            _COUNT_RUNS.clear()
        _COUNT_RUNS[key] = got
    return got


def _repeat_marks(conn, m_type):
    key = (db_fingerprint(conn), m_type)
    got = _REPEAT_BITS.get(key, _MISSING)
    if got is _MISSING:
        from aobana.indexing import line_repeats
        got = line_repeats.bits(conn, m_type)
        # One entry a database, as _length_bytes keeps: one database must not clear the others
        if len(_REPEAT_BITS) > 16:
            _REPEAT_BITS.clear()
        _REPEAT_BITS[key] = got
    return got


# The counts below read a word's matched rowids into one array and count each title's rows by
# bisecting it, in C, instead of a Python step per row. Any shape they do not expect (rowids not
# ascending, runs that overlap) takes the row-by-row loop, which gives the same counts.
_MARK_BYTES = {}
_BIT_TABLES = [bytes((b >> k) & 1 for b in range(256)) for k in range(8)]


def _mark_bytes(conn, m_type, marks):
    key = (db_fingerprint(conn), m_type)
    got = _MARK_BYTES.get(key)
    if got is None:
        if len(_MARK_BYTES) > 16:
            _MARK_BYTES.clear()
        got = _MARK_BYTES[key] = _unpack_bits(marks)
    return got


def _unpack_bits(marks):
    out = bytearray(len(marks) * 8)
    for k, table in enumerate(_BIT_TABLES):
        out[k::8] = marks.translate(table)
    return bytes(out)


def ascending(a):
    import operator
    from itertools import islice
    return not any(map(operator.ge, a, islice(a, 1, None)))


def _runs_disjoint(starts, ends):
    import operator
    from itertools import islice
    return (None not in starts and None not in ends
            and not any(map(operator.ge, starts, islice(starts, 1, None)))
            and not any(map(operator.ge, ends, islice(starts, 1, None))))


def _length_bytes(conn, table, part=None, key=None):
    from collections import deque
    if part is None:
        key = db_fingerprint(conn)
        part = functools.partial(contextlib.nullcontext, conn)
    got = engine._LEN_BYTES.get(key, _MISSING)
    if got is not _MISSING:
        return got
    got = None
    try:
        with part() as c:
            top = max(c.execute(f"SELECT max(id) FROM {table}_content").fetchone()[0] or 0,
                      c.execute("SELECT max(rowid) FROM line_lengths").fetchone()[0] or 0)
            stored = c.execute("SELECT count(*) FROM line_lengths").fetchone()[0] if top else 0
        if 0 < top <= engine.LENGTH_MAP_TOP and stored <= engine.LENGTH_MAP_MAX:
            got = bytearray(b"\xff") * (top + 1)
            lens = engine._packed('ifnull(min(chars, 255), 255)', 2)
            for a in range(1, top + 1, 262144):
                b = a + 262143
                ids = None
                with part() as c:
                    n, lo, hi, packed = c.execute(
                        f"SELECT count(*), min(rowid), max(rowid), {lens} FROM line_lengths WHERE rowid BETWEEN ? AND ?",
                        (a, b)).fetchone()
                    # Rows without a stored length leave gaps: each length goes to its own rowid (in C)
                    if n and hi - lo + 1 != n:
                        ids = c.execute(f"SELECT {engine._packed('rowid', 16)} FROM line_lengths"
                                        " WHERE rowid BETWEEN ? AND ?", (a, b)).fetchone()[0]
                if not n:
                    continue
                packed = engine._unpack_lengths(packed)
                if len(packed) != n:
                    got = None
                    break
                if ids is None:
                    got[lo:hi + 1] = packed
                    continue
                ids = engine._unpack_rowids(ids)
                if len(ids) != n:
                    got = None
                    break
                deque(map(got.__setitem__, ids, packed), maxlen=0)
            if got is not None:
                got = bytes(got)
    except sqlite3.OperationalError as error:
        reraise_interrupted(error)
        got = None
    if conn is None and result_cache._file_fingerprint(key[0][0]) != key[0]:
        return None
    # One entry a database (five), and a re-index clears them (reset_caches); a cap of four would
    # clear and rebuild them on every search once a sixth database came
    if len(engine._LEN_BYTES) > 16:
        engine._LEN_BYTES.clear()
    engine._LEN_BYTES[key] = got
    return got


def _spans_within(spans, first, top):
    out = []
    for a, b in sorted(spans):
        a, b = max(a, first), min(b, top)
        if a > b:
            continue
        if out and a <= out[-1][1] + 1:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    if sum(b - a + 1 for a, b in out) * 2 >= top - first + 1:
        return None
    return out


_LEN_PENDING = set()
_LEN_LOCK = threading.Lock()
# One database's map at a time: six threads computing at once held up the search that asked for them
_LEN_READING = threading.Lock()


def _length_map_now(conn, table):
    key = db_fingerprint(conn)
    got = engine._LEN_BYTES.get(key, _MISSING)
    if got is not _MISSING:
        return got
    path = key[0][0] if key and key[0] else ""
    if not path:
        return None
    with _LEN_LOCK:
        if key in _LEN_PENDING:
            return None
        _LEN_PENDING.add(key)

    give_way = foreground.patient()

    @contextlib.contextmanager
    def part():
        give_way()
        c = sqlite3.connect(Path(path).as_uri() + "?mode=ro", uri=True)
        try:
            yield c
        finally:
            c.close()

    def read():
        try:
            with _LEN_READING:
                _length_bytes(None, table, part, key)
        except Exception:
            pass
        finally:
            with _LEN_LOCK:
                _LEN_PENDING.discard(key)

    threading.Thread(target=read, name="aobana-length-map", daemon=True).start()
    return None


def _matched_chunks(conn, table, sql, params, abort_flag, lengths=False, spans=None):
    lmap = _length_map_now(conn, table) if lengths else None
    joined = lengths and lmap is None
    if spans is not None:
        yield from _span_chunks(conn, table, sql, params, abort_flag, lengths, spans, lmap)
        return
    # A page of rows after the last one read (FTS5 walks rowids in order and stops at the LIMIT): a
    # word with few rows is one query, not one query for each rowid range up to the last rowid
    inner = (f"SELECT {table}.rowid AS r, ifnull(min(line_lengths.chars, 255), 255) AS c FROM {table}"
             f" LEFT JOIN line_lengths ON line_lengths.rowid = {table}.rowid" if joined
             else f"SELECT {table}.rowid AS r FROM {table}")
    stmt = (f"SELECT {engine._packed('r', 16)}, {engine._packed('c', 2) if joined else 'NULL'} FROM ({inner}"
            f" WHERE ({sql}) AND {table}.rowid > ? ORDER BY {table}.rowid LIMIT {engine._CHUNK})")
    last = 0
    while True:
        if abort_flag and abort_flag[0]:
            raise engine._Aborted()
        b, lens = conn.execute(stmt, [*params, last]).fetchone()
        a = engine._unpack_rowids(b)
        if not len(a):
            return
        lens = _chunk_lengths(a, lens, lmap, joined)
        progress._lazy_tick(abort_flag, len(a))
        progress._lazy_at(abort_flag, table, a[-1], conn)
        yield a, lens
        if len(a) < engine._CHUNK:
            return
        last = a[-1]


def _chunk_lengths(a, lens, lmap, joined):
    if lmap is not None:
        if max(a) >= len(lmap) or min(a) < 1:
            raise engine._Shape()
        return bytes(map(lmap.__getitem__, a))
    if joined:
        lens = engine._unpack_lengths(lens)
        if len(lens) != len(a):
            raise engine._Shape()
        return lens
    return None


def _span_chunks(conn, table, sql, params, abort_flag, lengths, spans, lmap):
    # The first and last matched rowid (FTS5 walks rowids in order); min() and max() over the whole
    # table would read all of it.
    first = conn.execute(f"SELECT {table}.rowid FROM {table} WHERE {sql} ORDER BY {table}.rowid LIMIT 1",
                         params).fetchone()
    if first is None:
        return
    first = first[0]
    top = conn.execute(f"SELECT {table}.rowid FROM {table} WHERE {sql} ORDER BY {table}.rowid DESC LIMIT 1",
                       params).fetchone()[0]
    ranges = [(first, top)]
    # ♪ with few books heard: their rowid runs alone, not every matched row of the index
    within = _spans_within(spans, first, top)
    if within is not None:
        ranges = within
    joined = lengths and lmap is None
    ids = engine._packed(f"{table}.rowid", 16)
    if joined:
        stmt = (f"SELECT {ids}, {engine._packed('ifnull(min(line_lengths.chars, 255), 255)', 2)}"
                f" FROM {table} LEFT JOIN line_lengths ON line_lengths.rowid = {table}.rowid"
                f" WHERE ({sql}) AND {table}.rowid BETWEEN ? AND ?")
    else:
        stmt = f"SELECT {ids}, NULL FROM {table} WHERE ({sql}) AND {table}.rowid BETWEEN ? AND ?"
    chunks = [(lo, min(lo + engine._CHUNK - 1, end)) for start, end in ranges for lo in range(start, end + 1, engine._CHUNK)]
    for lo, hi in chunks:
        if abort_flag and abort_flag[0]:
            raise engine._Aborted()
        b, lens = conn.execute(stmt, [*params, lo, hi]).fetchone()
        if not b:
            continue
        a = engine._unpack_rowids(b)
        progress._lazy_tick(abort_flag, len(a))
        progress._lazy_at(abort_flag, table, a[-1], conn)
        yield a, _chunk_lengths(a, lens, lmap, joined)


def _rows_up_to(conn, table, sql, params):
    from aobana.search.lazy_order import MIN_ROWS
    return conn.execute(f"SELECT count(*) FROM (SELECT 1 FROM {table} WHERE {sql} LIMIT ?)",
                        [*params, MIN_ROWS]).fetchone()[0]


def _matched(conn, table, sql, params, abort_flag, lengths=False, spans=None):
    from array import array
    rowids = array("q")
    lens = bytearray() if lengths else None
    for a, l in _matched_chunks(conn, table, sql, params, abort_flag, lengths, spans):
        rowids += a
        if lengths:
            lens += l
    return rowids, lens


def _count_slices(conn, m_type, rowids, starts, ends, run_by_line, run_out, marks):
    from array import array
    flags = None
    if marks is not None and len(rowids):
        mb = _mark_bytes(conn, m_type, marks)
        if rowids[-1] >= len(mb):
            mb = mb + bytes(rowids[-1] + 1 - len(mb))
        flags = bytes(map(mb.__getitem__, rowids))
    per_run = [0] * len(starts)
    later = array("q")
    by_line = []
    # From one matched row to the run it falls in, then past that run's rows: a word with few rows
    # visits their runs alone, not every title's
    j, n, last = 0, len(rowids), len(starts) - 1
    while j < n:
        k = bisect.bisect_right(starts, rowids[j]) - 1
        if k < 0 or rowids[j] > ends[k]:
            i = j
            j = bisect.bisect_left(rowids, starts[k + 1], j) if k < last else n
            later.extend(rowids[i:j])
            continue
        i = j
        j = bisect.bisect_right(rowids, ends[k], i)
        if run_out[k]:
            continue
        if run_by_line[k]:
            by_line.append((k, i, j))
            continue
        per_run[k] = (j - i) - (flags.count(1, i, j) if flags is not None else 0)
    return per_run, list(later), by_line


def folder_match_counts(db_subs, q, exact=False, db_epub=None, media='all', db_manga=None, abort_flag=None,
                        search_workers=1, search_delay=10, search_started=None, sort='chrono', keep=None):
    if search_started is None:
        search_started = time.monotonic()
    fold = engine.scan_sort(sort) != 'chrono'
    if engine.is_reading_search(q, exact) or wildcard.has_wildcard(q, exact):
        return None
    pos_q, neg_terms = engine.split_negated_terms(q)
    clean_q = pos_q.strip('""“”')
    if (not clean_q or exact or any(n.strip('""“”') for n in neg_terms)
            or engine.quoted_phrase(pos_q) or engine.split_quoted_terms(pos_q)[1] or bound_auxiliary(clean_q)
            or re.search(r'(?:屯|たむろ)', clean_q)):
        return None
    from aobana.search import kanji_forms
    if not all(kanji_forms.switches().values()):
        # A switch of 検索の表記ゆれ turned off: pass 1 drops the spellings it no longer allows
        return None
    forms = kanji_forms.search_forms(clean_q)
    if forms is not None:
        clean_q = clean_q.translate(kanji_forms.fold_table(forms))
        if engine.spellings_widen(clean_q, forms):
            # Another spelling read as other words: pass 1 keeps its rows by the folded line's words
            # (𠮟責 is not 叱る), so the whole search counts
            return None
    _, sql_bases, readings, _ = engine.analyze_query(clean_q, forms)
    script_type = detect_script(clean_q)
    if readings and (not sql_bases or (len(readings) >= 2 and script_type == 'hiragana')):
        return None
    targets = progress._search_targets(db_subs, db_epub, media, db_manga, progress._audio_only_search(q))
    wheres = {}
    for table, conn, m_type in targets:
        if conn is None:
            continue
        wheres[table] = engine._match_where(table, sql_bases, readings, script_type)
        if wheres[table] is None:
            return None
        if m_type == 'audio' and progress._audio_only_search(q):
            # ♪, a sentence whose book has its audio: kept by its book's rowid run in _count_by_runs
            # (heard_spans), so no row's source_id is read; a row kept as text alone is left out, as the search does
            from aobana.indexing.audiobook_input import TEXT_ONLY
            sql, params = wheres[table]
            wheres[table] = (f"{sql} AND {table}.rowid NOT IN (SELECT rowid FROM audio_lines WHERE own = ?)", params + [TEXT_ONLY])
        if m_type == 'audio':
            from aobana.search.audiobook import own_where, own_words_out
            if own_words_out():
                if fold:
                    return None
                own_sql, own_params = own_where(f"{table}.rowid")
                sql, params = wheres[table]
                wheres[table] = (f"{sql} AND {own_sql}", params + own_params)
    key = (q, media, fold, db_fingerprint(*[c for _, c, _ in targets]))
    if any(kind == 'audio' for _, _, kind in targets):
        from aobana.search.audiobook import own_words_out
        if own_words_out():
            key += ('own-words-out',)
    if progress._audio_only_search(q):
        key += ('audio-only',)
        for _, conn, kind in targets:
            if kind == 'audio' and conn is not None:
                from aobana.search.audiobook import heard_now
                key += (tuple(heard_now(conn)[0]),)
    if result_cache.RESULT_CACHE_ENABLED:
        with _MATCH_LOCK:
            hit = _MATCH_COUNTS.get(key)
            if hit is not None and (keep is None or key in _MATCH_READ):
                try:
                    _MATCH_COUNTS.move_to_end(key)
                except KeyError:
                    pass
                if keep is not None:
                    keep["_read"] = _MATCH_READ.get(key, 0)
                return hit
    from aobana import utils
    colliding = (engine._colliding_folders(engine._folder_list_for(targets, abort_flag)[1])
                 if sum(1 for _, c, _ in targets if c is not None) > 1 else set())
    counts = {}
    tally = [0]
    for table, conn, m_type in targets:
        if conn is None:
            continue
        sql, params = wheres[table]
        if m_type == "epub" and utils.has_chapters(conn):
            got = _count_by_chapters(conn, table, sql, params, abort_flag,
                                     search_workers=search_workers,
                                     search_delay=search_delay,
                                     search_started=search_started,
                                     marked=fold and _repeat_marks(conn, m_type) is not None, keep=keep)
        else:
            got = _count_by_runs(conn, table, m_type, sql, params, fold, abort_flag,
                                 _heard_mixed(conn) if m_type == 'audio' and progress._audio_only_search(q) else (),
                                 heard_spans(conn) if m_type == 'audio' and progress._audio_only_search(q) else None,
                                 keep=keep, tally=tally)
        if got is None:
            return None
        progress._lazy_at(abort_flag, table, None)
        for f, n in got.items():
            k = format_folder_key(m_type, f, colliding)
            counts[k] = counts.get(k, 0) + n
    out = (counts, sorted(counts, key=lambda f: counts[f], reverse=True), sum(counts.values()))
    if keep is not None:
        keep["_read"] = tally[0]
    # A cancelled search keeps no counts: a later identical search counts again
    if result_cache.RESULT_CACHE_ENABLED and not (abort_flag and abort_flag[0]):
        with _MATCH_LOCK:
            _MATCH_COUNTS[key] = out
            _MATCH_READ[key] = tally[0]
            # A count leaves with its rows read: a count kept without them gave the page _read 0, and the
            # whole scan ran again
            while len(_MATCH_COUNTS) > 16:
                old, _ = _MATCH_COUNTS.popitem(last=False)
                _MATCH_READ.pop(old, None)
    return out


def _lines_by_rowid(conn, table, rowids):
    out = {}
    for k in range(0, len(rowids), 500):
        part = rowids[k:k + 500]
        out.update((r, (f, line)) for r, f, line in conn.execute(
            f"SELECT rowid, file, line FROM {table} WHERE rowid IN ({','.join('?' * len(part))})", part))
    return out


def _lines_of(conn, table, rowids):
    col = engine._content_column(conn, table, "line")
    out = {}
    for k in range(0, len(rowids), 500):
        part = rowids[k:k + 500]
        holes = ",".join("?" * len(part))
        out.update(conn.execute(f"SELECT id, {col} FROM {table}_content WHERE id IN ({holes})" if col
                                else f"SELECT rowid, line FROM {table} WHERE rowid IN ({holes})", part))
    return out


def _heard_mixed(conn):
    from aobana.search.audiobook import heard_now
    return {_result_folder("audio", title) for title in heard_now(conn)[1]} | _text_only_titles(conn)


_TEXT_ONLY_TITLES = {}


def _text_only_titles(conn):
    key = db_fingerprint(conn)
    got = _TEXT_ONLY_TITLES.get(key)
    if got is None:
        from aobana.indexing.audiobook_input import TEXT_ONLY
        from aobana.search.audiobook import book_spans
        rowids = [r for (r,) in conn.execute("SELECT rowid FROM audio_lines WHERE own = ?", (TEXT_ONLY,))]
        titles = set()
        if rowids:
            names = {i: title + chr(92) + volume for i, title, volume in conn.execute(
                "SELECT id, title, volume FROM sources")}
            spans = sorted(book_spans(conn))
            starts = [lo for lo, _, _ in spans]
            for rowid in rowids:
                k = bisect.bisect_right(starts, rowid) - 1
                if k >= 0 and rowid <= spans[k][1] and spans[k][2] in names:
                    titles.add(_result_folder("audio", names[spans[k][2]]))
        got = frozenset(titles)
        if len(_TEXT_ONLY_TITLES) > 4:
            _TEXT_ONLY_TITLES.clear()
        _TEXT_ONLY_TITLES[key] = got
    return got


def heard_spans(conn):
    from aobana.search.audiobook import book_spans, heard_now
    ids = set(heard_now(conn)[0])
    return {(lo, hi) for lo, hi, sid in book_spans(conn) if sid in ids}


def _count_by_runs(conn, table, m_type, sql, params, fold, abort_flag, also_by_line=(), heard=None,
                   keep=None, tally=None):
    at = db_fingerprint(conn)
    runs = _count_runs_of(conn, m_type)
    starts, ends, names, by_line = runs if runs is not None else ([], [], [], set())
    if also_by_line:
        by_line = set(by_line) | set(also_by_line)
    marks = _repeat_marks(conn, m_type) if fold else None
    run_by_line = [fold and name in by_line for name in names]
    run_out = [False] * len(starts) if heard is None else [(a, b) not in heard for a, b in zip(starts, ends)]
    fast = None
    if runs is not None and _runs_disjoint(starts, ends):
        try:
            rowids, lens = _matched(conn, table, sql, params, abort_flag, keep is not None, heard)
        except engine._Aborted:
            return None
        except engine._Shape:
            rowids = None
        if rowids is not None and ascending(rowids):
            fast = _count_slices(conn, m_type, rowids, starts, ends, run_by_line, run_out, marks)
            if tally is not None:
                # The rows a scan reads: every row the word matches, before ♪ keeps its books' runs
                tally[0] += len(rowids) if heard is None else _rows_up_to(conn, table, sql, params)
            if keep is not None:
                keep[table] = (sql, list(params), rowids, lens)
    firsts, slices = None, ()
    if fast is not None:
        per_run, later, slices = fast
        if slices and not also_by_line:
            firsts = line_firsts.known(conn, m_type, runs, at)
        if firsts is not None:
            firsts.add(per_run, rowids, slices)
        elif slices:
            later = sorted([*later, *(rowid for _, i, j in slices for rowid in rowids[i:j])])
        cur = ()
    else:
        per_run = [0] * len(starts)
        later = []
        cur = conn.execute(f"SELECT rowid FROM {table} WHERE {sql}", params)
    i, lo, hi, here_by_line = -1, 1, 0, False
    while cur:
        batch = cur.fetchmany(20000)
        if not batch:
            break
        if abort_flag and abort_flag[0]:
            cur.close()
            return None
        for (rowid,) in batch:
            if not lo <= rowid <= hi:
                k = bisect.bisect_right(starts, rowid) - 1
                if k < 0 or rowid > ends[k]:
                    later.append(rowid)
                    continue
                i, lo, hi, here_by_line = k, starts[k], ends[k], run_by_line[k]
            if run_out[i]:
                continue
            if here_by_line:
                later.append(rowid)
            elif marks is not None and (rowid >> 3) < len(marks) and marks[rowid >> 3] >> (rowid & 7) & 1:
                continue
            else:
                per_run[i] += 1
        progress._lazy_at(abort_flag, table, batch[-1][0], conn)
    counts = {}
    for name, n in zip(names, per_run):
        if n:
            counts[name] = counts.get(name, 0) + n
    if later:
        if abort_flag and abort_flag[0]:
            return None
        seen = {}
        for file, line in _lines_by_rowid(conn, table, later).values():
            f = _result_folder(m_type, file)
            if fold:
                lines = seen.setdefault(f, set())
                if line in lines:
                    continue
                lines.add(line)
            counts[f] = counts.get(f, 0) + 1
    return counts


def _finish_chapter_counts(conn, table, names, per_chapter, stray, fold=False):
    counts = {}
    for name, n in zip(names, per_chapter):
        if n:
            counts[name] = counts.get(name, 0) + n
    seen = {}
    for k in range(0, len(stray), 500):
        part = stray[k:k + 500]
        for row in conn.execute(f"SELECT file{', line' if fold else ''} FROM {table} WHERE rowid IN ({','.join('?' * len(part))})", part):
            f = _result_folder("epub", row[0])
            if fold:
                lines = seen.setdefault(f, set())
                if row[1] in lines:
                    continue
                lines.add(row[1])
            counts[f] = counts.get(f, 0) + 1
    return counts


def _count_chunk_worker(db_path, table, sql, params, lo, hi, abort_flag=None, marked=False):
    conn = sqlite3.connect(Path(db_path).as_uri() + "?mode=ro", uri=True)
    conn.execute("PRAGMA query_only=ON")
    if abort_flag is None:
        abort_flag = engine._WorkerAbort() if engine._SCAN_WORKER_CANCEL is not None else [False]
    conn.set_progress_handler(lambda: 1 if abort_flag[0] else 0, 5000)
    try:
        chapters = conn.execute(
            "SELECT first_rowid, last_rowid, file FROM chapters WHERE last_rowid >= ? AND first_rowid <= ? ORDER BY first_rowid",
            (lo, hi)).fetchall()
        if not chapters:
            return {}
        starts = [c[0] for c in chapters]
        ends = [c[1] for c in chapters]
        names = [_result_folder("epub", c[2]) for c in chapters]
        per_chapter = [0] * len(starts)
        stray = []
        marks = _repeat_marks(conn, "epub") if marked else None
        i, c_lo, c_hi = 0, starts[0], ends[0]
        cur = conn.execute(
            f"SELECT {table}.rowid FROM {table} WHERE ({sql}) AND {table}.rowid BETWEEN ? AND ?",
            [*params, lo, hi])
        while True:
            batch = cur.fetchmany(50000)
            if not batch:
                break
            if abort_flag and abort_flag[0]:
                return None
            for row in batch:
                rowid = row[0]
                if not c_lo <= rowid <= c_hi:
                    i = max(bisect.bisect_right(starts, rowid) - 1, 0)
                    c_lo, c_hi = starts[i], ends[i]
                    if not c_lo <= rowid <= c_hi:
                        stray.append(rowid)
                        continue
                if marks is None or not ((rowid >> 3) < len(marks) and marks[rowid >> 3] >> (rowid & 7) & 1):
                    per_chapter[i] += 1
        return _finish_chapter_counts(conn, table, names, per_chapter, stray, marks is not None)
    except sqlite3.OperationalError as e:
        if "interrupted" in str(e):
            return None
        raise
    finally:
        conn.close()


def _parallel_count_remainder(conn, table, sql, params, lo, base_counts, workers, abort_flag, marked=False):
    hi =conn.execute(f"SELECT MAX(rowid) FROM {table}").fetchone()[0] or 0
    if lo > hi:
        return dict(base_counts)
    db_path = next((r[2] for r in conn.execute("PRAGMA database_list") if r[1] == "main"), "")
    if not db_path:
        return None
    locked = engine._take_pool_lock(abort_flag)
    if not locked:
        return None
    count = min(workers * 4, hi - lo + 1)
    width = (hi - lo + count) // count
    bounds = [(start, min(start + width - 1, hi)) for start in range(lo, hi + 1, width)]
    futures = None
    try:
        try:
            pool = engine._search_pool(workers)
            futures = [pool.submit(_count_chunk_worker, db_path, table, sql, params, a, b, None, marked)
                       for a, b in bounds]
        except (ImportError, OSError, NotImplementedError, BrokenProcessPool):
            return None
        counts = dict(base_counts)
        for i, (a, b) in enumerate(bounds):
            while True:
                if abort_flag and abort_flag[0]:
                    return None
                try:
                    part_counts = futures[i].result(timeout=0.2)
                    futures[i] = None
                    break
                except concurrent.futures.TimeoutError:
                    continue
                except Exception:
                    futures[i] = None
                    part_counts = _count_chunk_worker(db_path, table, sql, params, a, b, abort_flag, marked)
                    break
            # A cancelled chunk counted none of its books: the counts would be short, not whole
            if part_counts is None:
                return None
            for title, n in part_counts.items():
                counts[title] = counts.get(title, 0) + n
            progress._lazy_at(abort_flag, table, b, conn)
        return counts
    finally:
        try:
            engine._search_pool_done(futures)
        finally:
            engine._give_pool_lock()


def _count_by_chapters(conn, table, sql, params, abort_flag, search_workers=1, search_delay=10, search_started=None,
                       marked=False, keep=None):
    # The same runs lazy_order reads after: once, not a second time row by row
    runs = _count_runs_of(conn, "epub")
    if runs is not None:
        starts, ends, names = runs[:3]
    else:
        chapters = conn.execute("SELECT first_rowid, last_rowid, file FROM chapters ORDER BY first_rowid").fetchall()
        starts = [c[0] for c in chapters]
        ends = [c[1] for c in chapters]
        names = [_result_folder("epub", c[2]) for c in chapters]
    if not starts:
        return None
    marks = _repeat_marks(conn, "epub") if marked else None
    deadline = (search_started if search_started is not None else time.monotonic()) + search_delay
    parallel_ok = search_workers > 1 and not engine._small_table(conn, table)
    if parallel_ok and time.monotonic() >= deadline:
        merged = _parallel_count_remainder(conn, table, sql, params, 1, {}, search_workers, abort_flag,
                                           marks is not None)
        if merged is None and abort_flag and abort_flag[0]:
            return None
        if merged is not None:
            return merged
    if _runs_disjoint(starts, ends):
        from array import array
        flat = [False] * len(starts)
        rowids = array("q")
        lens = bytearray() if keep is not None else None
        chunks = _matched_chunks(conn, table, sql, params, abort_flag, keep is not None)
        while True:
            try:
                a, l = next(chunks)
            except StopIteration:
                break
            except engine._Aborted:
                return None
            except engine._Shape:
                rowids = None
                break
            rowids += a
            if lens is not None:
                lens += l
            if parallel_ok and time.monotonic() >= deadline and ascending(rowids):
                per_chapter, stray, _ = _count_slices(conn, "epub", rowids, starts, ends, flat, flat, marks)
                base_counts = _finish_chapter_counts(conn, table, names, per_chapter, stray, marks is not None)
                merged = _parallel_count_remainder(conn, table, sql, params, rowids[-1] + 1,
                                                   base_counts, search_workers, abort_flag, marks is not None)
                if merged is None and abort_flag and abort_flag[0]:
                    return None
                if merged is not None:
                    return merged
                parallel_ok = False
        if rowids is not None and ascending(rowids):
            per_chapter, stray, _ = _count_slices(conn, "epub", rowids, starts, ends, flat, flat, marks)
            if keep is not None:
                keep[table] = (sql, list(params), rowids, lens)
            return _finish_chapter_counts(conn, table, names, per_chapter, stray, marks is not None)
    per_chapter = [0] * len(starts)
    stray = []
    i, lo, hi = 0, starts[0], ends[0]
    cur = conn.execute(f"SELECT {table}.rowid FROM {table} WHERE {sql}", params)
    while True:
        batch = cur.fetchmany(20000)
        if not batch:
            break
        if abort_flag and abort_flag[0]:
            cur.close()
            return None
        for (rowid,) in batch:
            if not lo <= rowid <= hi:
                i = max(bisect.bisect_right(starts, rowid) - 1, 0)
                lo, hi = starts[i], ends[i]
                if not lo <= rowid <= hi:
                    stray.append(rowid)
                    continue
            if marks is None or not ((rowid >> 3) < len(marks) and marks[rowid >> 3] >> (rowid & 7) & 1):
                per_chapter[i] += 1
        progress._lazy_at(abort_flag, table, batch[-1][0], conn)
        if parallel_ok and time.monotonic() >= deadline:
            base_counts = _finish_chapter_counts(conn, table, names, per_chapter, stray, marks is not None)
            merged = _parallel_count_remainder(conn, table, sql, params, batch[-1][0] + 1,
                                               base_counts, search_workers, abort_flag, marks is not None)
            if merged is None and abort_flag and abort_flag[0]:
                cur.close()
                return None
            if merged is not None:
                cur.close()
                return merged
            parallel_ok = False
    return _finish_chapter_counts(conn, table, names, per_chapter, stray, marks is not None)


# engine imports this module; its own names are read from engine when a function runs.
from aobana.search import engine, progress
