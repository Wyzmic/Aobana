import bisect
import re
import threading
from array import array
from collections import OrderedDict

from aobana.search.result_cache import (
    _LEAN_CHARS, _LEAN_FOLDER, _LEAN_LINE, _LEAN_MEDIA, _LEAN_ROWID, _LEAN_SCORE, _MEDIA_CODES,
    _result_cache_page, split_folder_key)


class Fallback(Exception):
    pass


# A search of fewer rows than this takes the whole scan: reading every row of a rarer word is
# quicker than the bands' two passes over the rowids
MIN_ROWS = 20_000
# The searches kept for their next pages: at most this many, and their matched rows together at
# most ENTRIES_MAX_ROWS (8 bytes a row), the newest always kept
ENTRIES_MAX = 8
ENTRIES_MAX_ROWS = 4_000_000

_ENTRIES = OrderedDict()
# A search's tables, shared by its おすすめ, 短い順 and 長い順: the rows read are the same in all three,
# only the order differs. Keyed by the kept search's key without its sort; held while an entry uses them
# (a sort switch on a common word dropped the other sort's rows and read them again)
_SHARED = {}
_LOCK = threading.Lock()
_NATIVE = {}
INF = float("inf")
STATS = {}
# One pattern per byte value: a band's places in the lengths array, found in C
_BYTE = [re.compile(re.escape(bytes([b]))) for b in range(256)]


def reset():
    with _LOCK:
        _ENTRIES.clear()
        _SHARED.clear()
    _NATIVE.clear()
    _DRAWN.clear()


def _best_score(eng, d):
    return max(eng.sentence_score('', '', True, 27 - d), eng.sentence_score('', '', True, 27 + d))


def _native_rows(conn, fingerprint):
    key = fingerprint
    if key not in _NATIVE:
        _NATIVE.clear()
        _NATIVE[key] = {r for (r,) in conn.execute(
            "SELECT rowid FROM subtitles WHERE subtitles MATCH ?", ('rb OR rt OR ruby OR rp',))}
    return _NATIVE[key]


_DRAWN = {}


def _drawn_lengths(conn, table, m_type, engine):
    key = engine.db_fingerprint(conn)
    got = _DRAWN.get(key)
    if got is None:
        from aobana.search.furigana import calculate_display_length
        got = {}
        for rowid, line in conn.execute(
                f"SELECT c.id, c.c2 FROM {table}_content c LEFT JOIN line_lengths l ON l.rowid = c.id"
                " WHERE l.rowid IS NULL"):
            got[rowid] = calculate_display_length(line, m_type)
        if len(_DRAWN) > 4:
            _DRAWN.clear()
        _DRAWN[key] = got
    return got


class _Table:
    def __init__(self, tidx, table, conn, m_type, where_sql, params, pass1, cols_sql, engine, abort_flag, heard=None,
                 read=None):
        self.tidx, self.table, self.conn, self.m_type = tidx, table, conn, m_type
        self.abort_flag = abort_flag
        self.pass1, self.cols_sql, self.engine = pass1, cols_sql, engine
        self.by_len = {}
        # raw folder -> [lean, first rowid] of the bands read; length -> True when every folder of
        # the band is read, else the set of folders read
        self.kept = {}
        self.done = {}
        runs = engine._count_runs_of(conn, m_type)
        if runs is None:
            raise Fallback("no runs")
        self.starts, self.ends, self.names = runs[0], runs[1], runs[2]
        self.by_name = {}
        for lo, hi, name in zip(self.starts, self.ends, self.names):
            self.by_name.setdefault(name, []).append((lo, hi))
        native = _native_rows(conn, engine.db_fingerprint(conn)) if m_type == "subs" else set()
        drawn = _drawn_lengths(conn, table, m_type, engine) if m_type == "epub" else {}
        # Every matched row's rowid and stored length in two arrays, read in C. A length of 255 or
        # more, none stored, or a row that may hold native ruby reads 255 here and is placed below.
        if read is not None:
            # The count's own pass read these rows with this very WHERE, and found them ascending
            rowids, lens = read
        else:
            try:
                rowids, lens = engine._matched(conn, table, where_sql, params, abort_flag, True, heard)
            except engine._Aborted:
                raise Fallback("aborted")
            except engine._Shape:
                raise Fallback("a rowid outside the length map")
            if not engine.ascending(rowids):
                raise Fallback("rowids not ascending")
        if heard is not None:
            spans = sorted(heard)
            if not engine._runs_disjoint([a for a, _ in spans], [b for _, b in spans]):
                raise Fallback("book runs overlap")
            kept_ids, kept_lens = array("q"), bytearray()
            for lo, hi in spans:
                i, j = bisect.bisect_left(rowids, lo), bisect.bisect_right(rowids, hi)
                kept_ids.extend(rowids[i:j])
                kept_lens += lens[i:j]
            rowids, lens = kept_ids, kept_lens
        for rowid in native:
            i = bisect.bisect_left(rowids, rowid)
            if i < len(rowids) and rowids[i] == rowid:
                lens[i] = 255
        # A matched row in no title run is counted by its file, but a band read title by title never
        # reads it (none in any index measured): the whole scan lists it
        inside = sum(bisect.bisect_right(rowids, hi) - bisect.bisect_left(rowids, lo)
                     for lo, hi in zip(self.starts, self.ends))
        if inside != len(rowids):
            raise Fallback("a row in no title run")
        self.rowids, self.lens = rowids, lens
        self.extra = {}
        unknown = []
        odd = [m.start() for m in _BYTE[255].finditer(lens)]
        if odd:
            ids = [rowids[p] for p in odd]
            stored = {}
            for k in range(0, len(ids), 500):
                part = ids[k:k + 500]
                stored.update(conn.execute(
                    f"SELECT rowid, chars FROM line_lengths WHERE rowid IN ({','.join('?' * len(part))})", part))
            for rowid in ids:
                chars = stored.get(rowid)
                if chars is None:
                    chars = drawn.get(rowid)
                    if chars is None:
                        unknown.append(rowid)
                        continue
                elif rowid in native:
                    unknown.append(rowid)
                    continue
                self.extra.setdefault(chars, array("q")).append(rowid)
        self.matched = len(rowids)
        self.extra_lengths = set()
        self.log = []
        if unknown:
            items = self._read_fold(unknown, None)
            self._keep(items)
            self.extra_lengths.update(item[0][_LEAN_CHARS] for item in items)
        self.lengths = (set(lens) - {255}) | set(self.extra) | self.extra_lengths

    def _read(self, rowids):
        out = []
        for i in range(0, len(rowids), 500):
            part = rowids[i:i + 500]
            out.extend(self.conn.execute(
                f"SELECT {self.cols_sql} WHERE {self.table}.rowid IN ({','.join('?' * len(part))})", list(part)))
            self.engine._lazy_tick(self.abort_flag, len(part))
        out.sort(key=lambda r: r[0])
        return out

    def _read_fold(self, rowids, length):
        rows = self._read(rowids)
        first, kept = {}, []
        for r in rows:
            got = self.pass1(r, self.m_type)
            if got is None:
                raise Fallback("pass 1 dropped a row")
            if length is not None and got[_LEAN_CHARS] != length:
                raise Fallback("drawn length differs from the stored one")
            key = (got[_LEAN_FOLDER], r[1])
            at = first.get(key)
            if at is None:
                first[key] = len(kept)
                kept.append([got, r[0]])
        STATS["read"] = STATS.get("read", 0) + len(rows)
        return kept

    def _band(self, length):
        a = self.by_len.get(length)
        if a is None:
            if length < 255:
                rowids = self.rowids
                a = array("q", [rowids[m.start()] for m in _BYTE[length].finditer(self.lens)])
            else:
                a = array("q")
            more = self.extra.get(length)
            if more:
                a = array("q", sorted(a + more))
            self.by_len[length] = a
        return a

    def _rowids_in(self, length, folders):
        a = self._band(length)
        if not a:
            return []
        if folders is None:
            return a
        out = []
        for f in folders:
            for lo, hi in self.by_name.get(f, ()):
                i, j = bisect.bisect_left(a, lo), bisect.bisect_right(a, hi)
                out.extend(a[i:j])
        return out

    def open(self, length, folders=None):
        done = self.done.get(length)
        if done is True:
            return
        if folders is None:
            skip = done or set()
            if skip:
                want = [f for f in self.by_name if f not in skip]
                rowids = self._rowids_in(length, want)
            else:
                rowids = self._rowids_in(length, None)
            self._keep(self._read_fold(rowids, length) if len(rowids) else [])
            self.done[length] = True
            return
        skip = done or set()
        want = [f for f in folders if f not in skip and f in self.by_name]
        if not want:
            return
        rowids = self._rowids_in(length, want)
        self._keep(self._read_fold(rowids, length) if len(rowids) else [])
        self.done[length] = skip | set(want)

    def _keep(self, items):
        for item in items:
            self.kept.setdefault(item[0][_LEAN_FOLDER], []).append(item)
            self.log.append(item)

    def rows(self, folders=None):
        if folders is None:
            for lst in self.kept.values():
                yield from lst
        else:
            for f in folders:
                yield from self.kept.get(f, ())


class _Shared:
    def __init__(self, tables, counts, folder_media):
        self.tables, self.counts, self.folder_media = tables, counts, folder_media
        self.lock = threading.Lock()
        self.rows = sum(t.matched for t in tables)


class _Entry:
    def __init__(self, shared, sort, colliding, eng):
        self.shared, self.tables, self.sort = shared, shared.tables, sort
        self.counts, self.colliding, self.folder_media = shared.counts, colliding, shared.folder_media
        self.lock = shared.lock
        # Each scope's order so far: its settled rows sorted, the rows read but not settled, the next
        # step and how much of each table's rows it has taken. A later page goes on from there.
        self.memo = {}
        self.rows = shared.rows
        tables = self.tables
        lengths = set()
        for t in tables:
            lengths |= t.lengths
        self.lengths = lengths
        if sort == "recommended":
            # Nearest 27 first; a step's bound is the highest score left while it is unread
            ds = sorted({abs(L - 27) for L in lengths})
            self.steps = [[L for L in sorted({27 - d, 27 + d}) if L in lengths] for d in ds]
            self.bounds = [_best_score(eng, d) for d in ds]
        elif sort == "asc":
            ls = sorted(lengths)
            self.steps = [[L] for L in ls]
            self.bounds = ls
        else:
            ls = sorted(lengths, reverse=True)
            self.steps = [[L] for L in ls]
            self.bounds = ls

    def _key(self, item, tidx):
        lean = item[0]
        if self.sort == "recommended":
            return (-lean[_LEAN_SCORE], tidx, lean[_LEAN_LINE], item[1])
        if self.sort == "asc":
            return (lean[_LEAN_CHARS], tidx, lean[_LEAN_LINE], item[1])
        return (-lean[_LEAN_CHARS], tidx, lean[_LEAN_LINE], item[1])

    def _final(self, lean, step):
        if step >= len(self.steps):
            return True
        b = self.bounds[step]
        if self.sort == "recommended":
            return lean[_LEAN_SCORE] > b
        if self.sort == "asc":
            return lean[_LEAN_CHARS] < b
        return lean[_LEAN_CHARS] > b

    def _scope(self, folder_keys):
        if folder_keys is None:
            return None
        out = {}
        for key in folder_keys:
            media, raw = split_folder_key(key)
            media_set = {media} if media else self.folder_media.get(raw, set())
            for t in self.tables:
                if t.m_type in media_set:
                    out.setdefault(t.tidx, set()).add(raw)
        return out

    def ordered(self, need, folder_keys=None):
        memo = self.memo.get(None if folder_keys is None else tuple(folder_keys))
        if memo is None:
            memo = self.memo[None if folder_keys is None else tuple(folder_keys)] = {
                "final": [], "pending": [], "step": 0, "seen": {}}
        final, pending, seen = memo["final"], memo["pending"], memo["seen"]
        if len(final) >= need:
            return final[:need]
        scope = self._scope(folder_keys)
        live = [(t, None if scope is None else scope.get(t.tidx)) for t in self.tables]
        live = [(t, f) for t, f in live if scope is None or f]

        def take():
            for t, folders in live:
                for f, lst in ((None, t.log),) if folders is None else ((f, t.kept.get(f, ())) for f in folders):
                    n = seen.get((t.tidx, f), 0)
                    if len(lst) > n:
                        pending.extend((self._key(item, t.tidx), t.tidx, item[0]) for item in lst[n:])
                        seen[(t.tidx, f)] = len(lst)

        step = memo["step"]
        take()
        while True:
            keep, settled = [], []
            for x in pending:
                (settled if self._final(x[2], step) else keep).append(x)
            pending[:] = keep
            settled.sort(key=lambda x: x[0])
            final.extend(settled)
            if len(final) >= need or step >= len(self.steps):
                memo["step"] = step
                return final[:need]
            for L in self.steps[step]:
                for t, folders in live:
                    t.open(L, folders)
            step += 1
            take()

    def title_order(self, tick=None):
        counts = self.counts
        by_count = {}
        for k, n in counts.items():
            by_count.setdefault(n, []).append(k)
        best = {}
        for n, keys in by_count.items():
            if len(keys) < 2:
                continue
            for k in keys:
                top = self.ordered(1, [k])
                best[k] = top[0][0] if top else (INF,)
                if tick is not None:
                    tick()
        return sorted(counts, key=lambda k: (-counts[k], best.get(k, ())))

    def bands_ahead(self, need, folder_keys=None):
        scope = self._scope(folder_keys)
        rows = held = 0
        for lengths in self.steps:
            for L in lengths:
                for t in self.tables:
                    folders = None if scope is None else scope.get(t.tidx)
                    if scope is not None and not folders:
                        continue
                    n = len(t._rowids_in(L, None if folders is None else list(folders)))
                    held += n
                    done = t.done.get(L)
                    if done is True:
                        continue
                    if done:
                        n -= len(t._rowids_in(L, [f for f in done if folders is None or f in folders]))
                    rows += max(n, 0)
            if held >= need:
                break
        return rows


def has(key):
    with _LOCK:
        return key in _ENTRIES


def _keep_entry(key, tkey, entry):
    from aobana.search import result_cache
    if not result_cache.RESULT_CACHE_ENABLED or key is None:
        return
    with _LOCK:
        _ENTRIES[key] = entry
        if tkey is not None:
            _SHARED[tkey] = entry.shared

        def held():
            return sum({id(e.shared): e.rows for e in _ENTRIES.values()}.values())
        while len(_ENTRIES) > 1 and (len(_ENTRIES) > ENTRIES_MAX or held() > ENTRIES_MAX_ROWS):
            _ENTRIES.popitem(last=False)
        live = {id(e.shared) for e in _ENTRIES.values()}
        for k in [k for k, s in _SHARED.items() if id(s) not in live]:
            del _SHARED[k]


def try_page(ctx):
    eng = ctx["engine"]
    if ctx["r_terms"] or ctx["r_neg"] or ctx["neg_info"] or ctx["is_exact_phrase"] or ctx["literal_terms"]:
        return None
    if ctx["bound"] or ctx["learn_mode"] is not None or ctx["file"]:
        return None
    if ctx["sort"] not in ("recommended", "asc", "desc"):
        return None
    if any(len(g) > 1 for g in ctx["base_groups"]):
        return None
    if any(c.isascii() and c.isalpha() for c in ctx["clean_q"]):
        return None
    from aobana.indexing import line_repeats
    from aobana import utils
    for table, conn, m_type in ctx["targets"]:
        if conn is None:
            continue
        if not line_repeats.ready(conn, m_type) or not utils.has_line_lengths(conn):
            return None
    key = ctx["cache_key"]
    # The result cache's key names the sort third (result_cache._result_cache_key)
    tkey = key[:2] + key[3:] if isinstance(key, tuple) and len(key) > 2 and key[2] == ctx["sort"] else None
    with _LOCK:
        entry = _ENTRIES.get(key)
        if entry is not None:
            _ENTRIES.move_to_end(key)
        shared = _SHARED.get(tkey) if entry is None and tkey is not None else None
    now = {table: conn for table, conn, _ in ctx["targets"]}
    if entry is None and shared is not None:
        STATS["shared"] = STATS.get("shared", 0) + 1
        entry = _Entry(shared, ctx["sort"], ctx["colliding"], eng)
        with entry.lock:
            # The tables were read through the other sort's request, whose connections are closed
            for t in entry.tables:
                t.conn = now[t.table]
            entry.order = entry.title_order()
        _keep_entry(key, tkey, entry)
    if entry is not None:
        # Counted before: no count to time the bands by, so no estimate
        eng._lazy_counted(ctx["abort_flag"], reused=True)
    if entry is None:
        kept = {}
        got = eng.folder_match_counts(
            ctx["dbs"], ctx["q"], exact=ctx["exact"], db_epub=ctx["db_epub"], media=ctx["media"],
            db_manga=ctx["db_manga"], abort_flag=ctx["abort_flag"], search_workers=ctx["search_workers"],
            search_delay=ctx["search_delay"], search_started=ctx["search_started"], sort=ctx["sort"], keep=kept)
        eng._lazy_counted(ctx["abort_flag"])
        # The bar is the rows a scan would read: under ♪ a scan reads every matched row's book to
        # keep a few, while the count reads the heard books' rowid runs alone
        scanned = kept.pop("_read", 0)
        if got is None or not got[2] or max(got[2], scanned) < MIN_ROWS:
            return None
        counts = got[0]
        # The steps from here, timed for the progress line (engine._lazy_step): the titles title_order
        # reads, and whether the tables read the native ruby rows or drawn lengths for the first time
        sizes = {}
        for n in counts.values():
            sizes[n] = sizes.get(n, 0) + 1
        tied = sum(k for k in sizes.values() if k > 1)
        cold = any(conn is not None and (m_type == "subs" and eng.db_fingerprint(conn) not in _NATIVE
                                         or m_type == "epub" and eng.db_fingerprint(conn) not in _DRAWN)
                   for _, conn, m_type in ctx["targets"])
        eng._lazy_step(ctx["abort_flag"], "tables", tied=tied, cold=cold)
        tables = []
        for tidx, (table, conn, m_type) in enumerate(ctx["targets"]):
            if conn is None:
                continue
            wheres, params, _ = ctx["build_where"](table)
            heard = None
            if m_type == "audio" and eng._audio_only_now():
                # ♪ by the book's rowid run, not a source_id read per row (the clause build_where adds)
                at = next(i for i, w in enumerate(wheres) if "json_each" in w)
                n_before = sum(w.count("?") for w in wheres[:at])
                params = params[:n_before] + params[n_before + 1:]
                wheres = wheres[:at] + wheres[at + 1:]
                heard = eng.heard_spans(conn)
            cols_sql = eng._scan_columns(conn, table, False)
            where_sql = " AND ".join(wheres)
            pre = kept.get(table)
            read = pre[2:] if pre is not None and pre[0] == where_sql and pre[1] == list(params) else None
            STATS["reused"] = STATS.get("reused", 0) + (read is not None)
            tables.append(_Table(tidx, table, conn, m_type, where_sql, params, ctx["pass1"],
                                 cols_sql, eng, ctx["abort_flag"], heard, read))
        folder_media = ctx["folder_media"] or eng._folder_list_for(ctx["targets"], ctx["abort_flag"])[1]
        entry = _Entry(_Shared(tables, counts, folder_media), ctx["sort"], ctx["colliding"], eng)
        flag = ctx["abort_flag"]
        with entry.lock:
            eng._lazy_step(flag, "order", tied=tied, bands=entry.bands_ahead(
                ctx["offset"] + ctx["limit"], sorted(ctx["folder_set"]) if ctx["folder_set"] else None))
            entry.order = entry.title_order(lambda: eng._lazy_step_tick(flag))
        _keep_entry(key, tkey, entry)
        counted = True
    else:
        counted = False
    folder_keys = sorted(ctx["folder_set"]) if ctx["folder_set"] else None
    offset, limit = ctx["offset"], ctx["limit"]
    with entry.lock:
        for t in entry.tables:
            t.conn = now[t.table]
            # This request's flag: its reads count toward its own progress line (engine._lazy_tick)
            t.abort_flag = ctx["abort_flag"]
        if counted:
            eng._lazy_step(ctx["abort_flag"], "bands", rows=entry.bands_ahead(offset + limit, folder_keys))
        top = entry.ordered(offset + limit, folder_keys)
    page = top[offset:offset + limit]
    mini = {
        "media": array("b", (_MEDIA_CODES[lean[_LEAN_MEDIA]] for _, _, lean in page)),
        "rowid": array("q", (lean[_LEAN_ROWID] for _, _, lean in page)),
        "score": array("d", (lean[_LEAN_SCORE] for _, _, lean in page)),
        "char_count": array("q", (lean[_LEAN_CHARS] for _, _, lean in page)),
    }
    rows = _result_cache_page(mini, range(len(page)), ctx["targets"], keep_text=ctx["keep_text"])
    if rows is None:
        return None
    counts = {k: entry.counts[k] for k in entry.order}
    if folder_keys is None:
        n_valid = sum(counts.values())
    else:
        chosen = set(folder_keys)
        n_valid = sum(n for k, n in counts.items() if k in chosen)
    return rows, counts, n_valid
