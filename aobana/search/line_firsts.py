import base64
import sqlite3
import threading
import time
from array import array
from bisect import bisect_left, bisect_right
from contextlib import contextmanager
from itertools import accumulate
from pathlib import Path

from aobana.search import foreground, kept
from aobana.search.result_cache import db_fingerprint

FILE, FORM = "line_firsts.json", 1
# Made again at each start where that takes less than this
KEEP_S = 0.2
# More rows than this between the titles' first and last ones: the lines are read, as before
MOST_ROWS = 8_000_000
_ROWS = 20_000
_KNOWN = {}
_PENDING = set()
_LOCK = threading.Lock()


class Firsts:

    def __init__(self, runs, offsets, of):
        self.starts, self.offsets, self.of = runs[0], offsets, of

    def _firsts(self, rowids, k, i, j):
        shift = self.offsets[k] - self.starts[k]
        return map(self.of.__getitem__, map(shift.__add__, rowids[i:j]))

    def add(self, per_run, rowids, slices):
        found = set()
        for k, i, j in slices:
            found.update(self._firsts(rowids, k, i, j))
        found = sorted(found)
        i = 0
        while i < len(found):
            k = bisect_right(self.offsets, found[i]) - 1
            j = bisect_left(found, self.offsets[k + 1], i)
            per_run[k] += j - i
            i = j

    def copies(self, rowids, slices):
        one, more = {}, {}
        for k, i, j in slices:
            for rowid, first in zip(rowids[i:j], self._firsts(rowids, k, i, j)):
                if one.setdefault(first, rowid) != rowid:
                    more.setdefault(first, [one[first]]).append(rowid)
        return list(more.values())


def _offsets(runs):
    starts, ends, names, by_line = runs
    return list(accumulate((hi - lo + 1 if name in by_line else 0 for lo, hi, name in zip(starts, ends, names)),
                           initial=0))


def known(conn, m_type, runs, at):
    if db_fingerprint(conn) != at:
        return None
    key = (at, m_type)
    got = _KNOWN.get(key)
    if got is not None:
        return got
    path = at[0][0] if at and at[0] else ""
    if not path or key in _PENDING:
        return None
    offsets = _offsets(runs)
    if not 0 < offsets[-1] <= MOST_ROWS:
        return None
    entry = kept.entry(FILE, FORM, at, m_type)
    if entry:
        try:
            of = array("i")
            of.frombytes(base64.b64decode(entry["firsts"]))
            if len(of) == offsets[-1]:
                return _remember(key, Firsts(runs, offsets, of))
        except (KeyError, TypeError, ValueError):
            pass
    with _LOCK:
        if key in _PENDING:
            return None
        _PENDING.add(key)
    threading.Thread(target=_make, args=(key, path, runs, offsets), name="aobana-line-firsts", daemon=True).start()
    return None


def _remember(key, got):
    with _LOCK:
        if len(_KNOWN) > 8:
            _KNOWN.clear()
        _KNOWN[key] = got
    return got


def _make(key, path, runs, offsets):
    at, m_type = key

    @contextmanager
    def opened():
        conn = sqlite3.connect(Path(path).as_uri() + "?mode=ro", uri=True)
        try:
            yield conn
        finally:
            conn.close()
    try:
        started = time.monotonic()
        of = read(opened, m_type, runs, offsets, foreground.patient())
        with opened() as conn:
            now = db_fingerprint(conn)
        # Of a database written meanwhile it would be neither the old lines nor the new
        if of is None or now != at:
            return
        _remember(key, Firsts(runs, offsets, of))
        if time.monotonic() - started >= KEEP_S:
            kept.keep(FILE, FORM, at, m_type, {"firsts": base64.b64encode(of.tobytes()).decode("ascii")})
    except (sqlite3.Error, OSError, MemoryError):
        pass
    finally:
        with _LOCK:
            _PENDING.discard(key)


def read(opened, m_type, runs, offsets, between=lambda: None):
    from aobana.indexing.line_repeats import TABLES
    from aobana.search import engine
    table = TABLES[m_type]
    between()
    with opened() as conn:
        col = engine._content_column(conn, table, "line")
    if not col:
        return None
    starts, ends, names, by_line = runs
    mine = [k for k, name in enumerate(names) if name in by_line]
    # A line stands here as its hash, as in line_repeats._marks_in; a rowid no row has keeps 0, and is never matched
    hashes = array("q", bytes(8 * offsets[-1]))
    n, at = 0, starts[mine[0]]
    while n < len(mine):
        between()
        top = at + _ROWS - 1
        with opened() as conn:
            rows = conn.execute(f"SELECT id, {col} FROM {table}_content WHERE id BETWEEN ? AND ? ORDER BY id", (at, top)).fetchall()
        for rowid, line in rows:
            while n < len(mine) and ends[mine[n]] < rowid:
                n += 1
            if n == len(mine):
                break
            k = mine[n]
            if rowid >= starts[k]:
                hashes[offsets[k] + rowid - starts[k]] = hash(line)
        while n < len(mine) and ends[mine[n]] <= top:
            n += 1
        if n < len(mine):
            at = max(top + 1, starts[mine[n]])
    of = array("i", bytes(4 * offsets[-1]))
    titles = {}
    for k in mine:
        titles.setdefault(names[k], []).append(k)
    for own in titles.values():
        between()
        seen = {}
        for k in own:
            a, b = offsets[k], offsets[k + 1]
            of[a:b] = array("i", map(seen.setdefault, hashes[a:b], range(a, b)))
    return of
