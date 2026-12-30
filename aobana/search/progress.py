
import sqlite3
import threading
import time
from aobana import media as registry
from aobana.utils import index_busy, media_has

# The media whose lines have clips, which ♪ keeps: the audiobooks, and an added medium with its own
HEARD = registry.widen({m: m == 'audio' for m in registry.BASE}, 'clips')
from aobana.search.result_cache import _result_cache_get, _result_cache_key


_RESULT_FLIGHT = {}
_RESULT_FLIGHT_LOCK = threading.Lock()
_ABORTED = object()


def _result_flight_join(key, abort_flag, held):
    while True:
        with _RESULT_FLIGHT_LOCK:
            ev = _RESULT_FLIGHT.get(key)
            if ev is None:
                ev = _RESULT_FLIGHT[key] = threading.Event()
                held.append((key, ev))
                return None
        while not ev.wait(0.25):
            if abort_flag and abort_flag[0]:
                return _ABORTED
        entry = _result_cache_get(key)
        if entry is not None:
            return entry


def _result_flight_release(held):
    with _RESULT_FLIGHT_LOCK:
        while held:
            key, ev = held.pop()
            if _RESULT_FLIGHT.get(key) is ev:
                del _RESULT_FLIGHT[key]
            ev.set()


SEARCH_COST = {"subtitles": 20e-6, "epubs": 16e-6, "manga": 20e-6, "custom": 20e-6, "audio": 20e-6, "pass": 0.0, "like": 0.6e-6, "fixed": 0.5,
               "reading": 0.2e-3}
# An added medium's table starts at the cost of the medium it is like, and learns its own from there
for _medium in registry.CODED:
    SEARCH_COST.setdefault(registry.TABLE[_medium], SEARCH_COST[registry.TABLE[registry.shape(_medium)]])
_READING_SLICES, _READING_SLICE_ROWS = 16, 2000
_SLICE_LO, _SLICE_HI = object(), object()


def _in_slice(params, lo, hi):
    return [lo if p is _SLICE_LO else hi if p is _SLICE_HI else p for p in params]
_SEARCH_PROGRESS = {}
_SEARCH_PROGRESS_LOCK = threading.Lock()
# A lazy page's progress entry by its search's abort_flag, which every read of the count and of the
# bands is given: the rows read so far, for search_progress. Without it the line said one figure, the
# whole scan's, all through
_LAZY_READS = {}
# A lazy page's bands as this machine reads them (seconds a row read), a moving average over the pages
# that ran alone; None until measured, and the line shows nothing while it needs one. A fixed second for
# the steps after the count, measured on the Mac, said 0 s left all through a phone's 16 s
_LAZY_COST = {"bands": None}
# Bands of fewer rows than this are read in about no time on any machine, before their cost is known
_LAZY_SMALL_BAND = 2000
# Bands longer than this at the speed learned are not priced by it: a page's bands read 4 times faster
# when an earlier search warmed the same pages
_LAZY_GUESS_MAX = 3.0
# The bands' own speed counts once they have run this long or read this share of their rows: their
# first rows come slower than the rest
_LAZY_BAND_SETTLE = (2.0, 0.25)


def _lazy_entry(abort_flag):
    return _LAZY_READS.get(id(abort_flag)) if abort_flag is not None else None


def _lazy_tick(abort_flag, rows):
    entry = _lazy_entry(abort_flag)
    if entry is not None:
        entry["lazy_done"] += rows


def _lazy_at(abort_flag, table, rowid, conn=None):
    entry = _lazy_entry(abort_flag)
    if entry is None or entry.get("lazy_counted") is not None:
        return
    at = entry.setdefault("count_at", {})
    if rowid is None:
        at[table] = 1.0
        return
    spans = entry.setdefault("count_span", {})
    span = spans.get(table)
    if span is None and conn is not None:
        # From the table's first rowid: a table whose rows start high read 0.89 at its first chunk
        lo = conn.execute(f"SELECT MIN(rowid) FROM {table}").fetchone()[0] or 0
        hi = conn.execute(f"SELECT MAX(rowid) FROM {table}").fetchone()[0] or 0
        span = spans[table] = (lo, hi)
    if span is not None and span[1] > span[0]:
        at[table] = max(at.get(table, 0.0), min(max((rowid - span[0]) / (span[1] - span[0]), 0.0), 1.0))


def _lazy_share(p, rows):
    if p.get("lazy_counted") is None:
        weights = {t: n for t, (kind, n) in rows.items() if kind in ("match", "reading")}
        total = sum(weights.values())
        if total <= 0 or len(weights) != len(rows):
            return {}
        at = p.get("count_at", {})
        read = sum(round(n * at.get(t, 0.0)) for t, n in weights.items())
        return {"read": min(read, total), "rows": total}
    if (p.get("lazy_step") or {}).get("name") != "end":
        return {"sorting": True}
    return {}


def _lazy_counted(abort_flag, reused=False):
    entry = _lazy_entry(abort_flag)
    if entry is not None and entry.get("lazy_counted") is None:
        entry["lazy_counted"] = time.monotonic()
        entry["lazy_reused"] = reused


def _lazy_step(abort_flag, name, **info):
    entry = _lazy_entry(abort_flag)
    if entry is None:
        return
    now = time.monotonic()
    prev = entry.get("lazy_step")
    with _COMPUTING_LOCK:
        alone = len(_LAZY_READS) == 1 and not _COMPUTING
    if prev is not None and alone and not prev.get("cold"):
        _lazy_learn(prev, now - prev["start"], entry["lazy_done"] - prev["base"])
    entry["lazy_step"] = dict(info, name=name, start=now, base=entry["lazy_done"], done=0)


def _lazy_step_tick(abort_flag):
    entry = _lazy_entry(abort_flag)
    if entry is not None and entry.get("lazy_step") is not None:
        entry["lazy_step"]["done"] += 1


def _lazy_learn(step, seconds, rows):
    if step["name"] == "bands" and rows >= 1000:
        got, old = seconds / rows, _LAZY_COST["bands"]
        _LAZY_COST["bands"] = got if old is None else 0.5 * old + 0.5 * got


# The title order's speed is that of its last seconds: its titles take longer as it goes
_LAZY_PACE_WINDOW = 2.0


def _lazy_order_pace(step, now, n):
    marks = step.setdefault("marks", [])
    marks.append((now, n))
    while len(marks) > 2 and now - marks[1][0] >= _LAZY_PACE_WINDOW:
        marks.pop(0)
    t0, n0 = marks[0]
    if now - t0 >= 1.0 and n > n0:
        return (now - t0) / (n - n0)
    return None


def _lazy_after(p, now):
    cost, step = _LAZY_COST, p.get("lazy_step")
    name = step["name"] if step is not None else None
    if name == "end":
        return 0.0
    # Nothing before the order: its time a title is the word's own, not this machine's
    if name in (None, "tables"):
        return None
    el = now - step["start"]
    left = 0.0
    if name == "order":
        n, tied = step["done"], step.get("tied", 0)
        pace = _lazy_order_pace(step, now, n) if n >= 10 else None
        if pace is None:
            return None
        left += max(tied - n, 0) * pace
    if name == "bands":
        rows, read = step.get("rows"), p["lazy_done"] - step["base"]
        if rows is None:
            return None
        settle, share = _LAZY_BAND_SETTLE
        if read >= 2000 and el >= 0.5 and (el >= settle or read >= share * rows):
            return left + _lazy_band_left(step, now, rows, read, el)
        if cost["bands"] is not None and cost["bands"] * rows <= _LAZY_GUESS_MAX:
            rest = cost["bands"] * rows - el
            return None if rest < 0 else left + rest
        return left if rows < _LAZY_SMALL_BAND else None
    rows = step.get("bands")
    if rows is None:
        return None
    if cost["bands"] is not None and cost["bands"] * rows <= _LAZY_GUESS_MAX:
        return left + cost["bands"] * rows
    return left if rows < _LAZY_SMALL_BAND else None


def _lazy_band_left(step, now, rows, read, el):
    last = step.get("last")
    if last is not None and read == last[1]:
        return max(last[2] - (now - last[0]), 0.0)
    got = max(rows - read, 0) * el / read
    if last is not None:
        got = min(got, last[2])
    step["last"] = (now, read, got)
    return got


# Drawing the page (its furigana and marks, Pass 4) at this machine's speed a row, learned from each page
# drawn with no other search running; the fixed price until one is. The first page after a start
# teaches nothing: it draws about twice as slowly as the next ones
_RENDER_ROW = {"seconds": None, "warm": False}


def _render_learn(entry):
    rows, start = entry.get("render_rows", 0), entry.get("render_start")
    if start is None or rows < 50 or not entry.get("render_alone"):
        return
    with _SEARCH_PROGRESS_LOCK:
        if len(_SEARCH_PROGRESS) != 1:
            return
    if not _RENDER_ROW["warm"]:
        _RENDER_ROW["warm"] = True
        return
    got = (time.monotonic() - start) / rows
    old = _RENDER_ROW["seconds"]
    _RENDER_ROW["seconds"] = got if old is None else 0.5 * old + 0.5 * got


# The merge and the sort after a whole scan (from the merge's start to the page) at this machine's speed
# a matched row, for each order on one process or the workers: the last two scans that ended with no
# other search running, used once they agree within a factor 2; until then the merge timed by one
# process's speed (merge_seconds)
_FINISH_ROW = {}
_FINISH_GUESS_MAX = 3.0


def _finish_known(key):
    seen = _FINISH_ROW.get(key)
    if not seen or len(seen) < 2 or max(seen) > 2 * min(seen):
        return None
    return sum(seen) / len(seen)


def _finish_learn(entry):
    start = entry.get("merge_start") or entry.get("finalize_start")
    rows = entry.get("expected_rows")
    if start is None or not rows or not entry.get("render_alone"):
        return
    matched = sum(n for kind, n in rows.values() if kind == "match")
    if matched < 100_000:
        return
    got = (entry["render_start"] - start) / matched
    seen = _FINISH_ROW.setdefault((entry.get("sort"), entry.get("workers", 1) > 1), [])
    seen.append(got)
    del seen[:-2]


def _render_left(p, now, matched):
    per = _RENDER_ROW["seconds"]
    if per is None:
        return SEARCH_COST["fixed"]
    start = p.get("render_start")
    if start is not None:
        return max(per * p.get("render_rows", 0) - (now - start), 0.0)
    limit = p.get("limit") or 0
    return per * (min(limit, matched) if matched else limit)


def _lazy_left(p, now):
    if p.get("lazy_reused") or p.get("lazy_counted") is None:
        return None
    return _lazy_after(p, now)


def _file_lookup(conn, table, kind, file):
    from aobana import utils
    if kind == 'epub' and utils.has_chapters(conn):
        return 'SELECT 1 FROM chapters WHERE file = ? LIMIT 1', [file]
    has_sources = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'sources'").fetchone()
    if has_sources and kind == 'subs':
        return 'SELECT 1 FROM sources WHERE relpath = ? LIMIT 1', [file]
    if has_sources and kind in ('manga', 'audio'):
        return 'SELECT 1 FROM sources WHERE title || char(92) || volume = ? LIMIT 1', [file]
    return f'SELECT 1 FROM {table} WHERE file = ? LIMIT 1', [file]


def reader_target(targets, file, rowid=None):
    for table, conn, kind in targets:
        if conn is None:
            continue
        try:
            if rowid is not None:
                sql, params = f'SELECT 1 FROM {table} WHERE file = ? AND rowid = ? LIMIT 1', [file, rowid]
            else:
                sql, params = _file_lookup(conn, table, kind, file)
            if conn.execute(sql, params).fetchone():
                return table, conn, kind
        except sqlite3.OperationalError as error:
            if index_busy(error):
                raise
    return None


def _audio_only_now():
    from aobana.search.custom import audio_only
    return audio_only()


def _work_page_now():
    from aobana.search.custom import _WORK_PAGE
    return bool(_WORK_PAGE.get())


def _audio_only_search(q):
    from aobana.search.custom import audio_only
    return bool(q) and audio_only()


def _search_targets(db_subs, db_epub, media, db_manga=None, audio_only=False):
    from aobana.utils import media_connections
    dbs = media_connections(db_subs, db_epub, db_manga)
    db_subs, db_epub, db_manga = (dbs.get(m) for m in ('subs', 'epub', 'manga'))
    targets = []
    if media_has(media, 'subs') and db_subs is not None:
        targets.append(('subtitles', db_subs, 'subs'))
    if media_has(media, 'epub') and db_epub is not None:
        targets.append(('epubs', db_epub, 'epub'))
    if media_has(media, 'manga') and db_manga is not None:
        targets.append(('manga', db_manga, 'manga'))
    if media_has(media, 'custom') and dbs.get('custom') is not None:
        targets.append(('custom', dbs['custom'], 'custom'))
    if media_has(media, 'audio') and dbs.get('audio') is not None:
        targets.append(('audio', dbs['audio'], 'audio'))
    for x in registry.EXTRA:
        if media_has(media, x['name']) and dbs.get(x['name']) is not None:
            targets.append((x['table'], dbs[x['name']], x['name']))
    if audio_only:
        heard = [target for target in targets if target[2] == 'audio']
        if heard:
            return heard
    if not targets and db_subs is not None:
        targets.append(('subtitles', db_subs, 'subs'))
    return targets


_COMPUTING = {}
_COMPUTING_LOCK = threading.Lock()


def _computing_enter():
    me = {"shared": False}
    with _COMPUTING_LOCK:
        if _COMPUTING:
            me["shared"] = True
            for other in _COMPUTING.values():
                other["shared"] = True
        _COMPUTING[id(me)] = me
    return me


def _computing_exit(me):
    with _COMPUTING_LOCK:
        _COMPUTING.pop(id(me), None)


# How much longer a row takes on the workers than on one process, by order, learned from the searches
# that read tables both ways, for the time left of a table on the workers before one has finished
_WORKER_ROW_RATIO = {}


# Seconds a row of each table took this machine, by order, kind and whether the workers read it (a
# table that crossed the delay counts as theirs), its merge's share and its waits included: a moving
# average over the searches that ran alone. Another order than 時系列順 prices the tables it has still
# to read by these, and shows nothing until each is known. The learned costs' ratios between tables
# are another machine's, and the workers are not that many times faster everywhere
_TABLE_ROW = {}


def _learn_table_row(sort, table, kind, workers, seconds, rows):
    if rows >= 20000 and seconds > 0:
        key = (sort, table, kind, workers)
        old = _TABLE_ROW.get(key)
        _TABLE_ROW[key] = seconds / rows if old is None else 0.5 * old + 0.5 * seconds / rows


def _table_rows_left(p, to_read, at, on_workers, rate, kind_now):
    sort = p.get("sort")
    deadline = p["start"] + p.get("delay", 10)
    many = max(1, p.get("max_workers", p.get("workers", 1))) > 1
    mine = _TABLE_ROW.get((sort, p["table"], kind_now, on_workers))
    scale = rate / mine if mine else 1.0
    # Within the usual spread of one table's speed, none: the learned speed has its merge in it
    scale = scale if scale > 1.5 or scale < 0.67 else 1.0
    left = 0.0
    for t, kind, n in to_read:
        wk = on_workers or (many and at >= deadline)
        c = _TABLE_ROW.get((sort, t, kind, wk))
        if c is None and many and not wk:
            # Started before the delay, it may cross it, and was learned as the workers'
            c = _TABLE_ROW.get((sort, t, kind, True))
        if c is None and n < 20000:
            c = rate
        elif c is not None:
            c *= scale
        if c is None:
            return None
        left += n * c
        at += n * c
    return left


def _learn_worker_ratio(entry):
    runs = list(entry.get("table_runs", {}).values())
    one = [(s, n) for s, wk, n in runs if not wk and n >= 20000]
    many = [(s, n) for s, wk, n in runs if wk and n >= 20000]
    if not one or not many:
        return
    r_one = sum(s for s, _ in one) / sum(n for _, n in one)
    r_many = sum(s for s, _ in many) / sum(n for _, n in many)
    if r_one <= 0:
        return
    ratio = min(max(r_many / r_one, 0.2), 5.0)
    old = _WORKER_ROW_RATIO.get(entry.get("sort"))
    _WORKER_ROW_RATIO[entry.get("sort")] = ratio if old is None else 0.5 * old + 0.5 * ratio


def _learn_cost(name, seconds, rows, alone=True, workers=1, min_rows=20000):
    if alone and workers == 1 and rows >= min_rows and seconds > 0:
        SEARCH_COST[name] = 0.7 * SEARCH_COST[name] + 0.3 * (seconds / rows)


def _count_runs(conn, sql, spec, abort_flag=None, budget=0.6):
    runs, params = spec["runs"], spec["params"]
    total_width = sum(hi - lo + 1 for lo, hi in runs) or 1
    t0 = time.monotonic()
    conn.set_progress_handler(
        lambda: 1 if (abort_flag and abort_flag[0]) or (time.monotonic() - t0 > budget) else 0, 5000)
    n = done_width = 0
    try:
        for lo, hi in runs:
            try:
                n += conn.execute(sql, [*params, lo, hi]).fetchone()[0]
            except sqlite3.OperationalError as e:
                if (abort_flag and abort_flag[0]) or "interrupted" not in str(e):
                    raise
                break
            done_width += hi - lo + 1
            if time.monotonic() - t0 > budget:
                break
    finally:
        conn.set_progress_handler(None, 0)
    if done_width < total_width:
        n = n * total_width // done_width if done_width else total_width // 6
    return n


def _reading_candidates(conn, table, sql, params, abort_flag=None):
    max_id = conn.execute(f"SELECT MAX(rowid) FROM {table}").fetchone()[0] or 0
    if max_id <= _READING_SLICES * _READING_SLICE_ROWS:
        return conn.execute(sql, params).fetchone()[0]
    step = max_id // _READING_SLICES
    found = read = 0
    for k in range(_READING_SLICES):
        if abort_flag and abort_flag[0]:
            break
        lo = k * step + 1
        hi = lo + _READING_SLICE_ROWS - 1
        found += conn.execute(f"{sql} AND {table}.rowid BETWEEN ? AND ?", [*params, lo, hi]).fetchone()[0]
        read += _READING_SLICE_ROWS
    return round(found * max_id / read) if read else 0


def _kanji_led_candidates(conn, table, sql, spec, abort_flag=None):
    from aobana.indexing import kanji_table
    k = spec["kanji"]
    in_range = f"SELECT count(*) FROM {kanji_table.name(table)}(?) WHERE rowid BETWEEN ? AND ?"
    runs = spec.get("runs")
    if runs is None:
        lead = conn.execute(f"SELECT count(*) FROM {kanji_table.name(table)}(?)", [k]).fetchone()[0]
        runs = [(1, conn.execute(f"SELECT MAX(rowid) FROM {table}").fetchone()[0] or 0)]
    else:
        lead = sum(conn.execute(in_range, [k, lo, hi]).fetchone()[0] for lo, hi in runs)
    if not lead:
        return 0

    def kept(lo, hi):
        return conn.execute(sql, _in_slice(spec["slice"], lo, hi)).fetchone()[0]

    width = sum(hi - lo + 1 for lo, hi in runs)
    if width <= _READING_SLICES * _READING_SLICE_ROWS:
        return sum(kept(lo, hi) for lo, hi in runs)
    step = width // _READING_SLICES
    found = held = 0
    for s in range(_READING_SLICES):
        if abort_flag and abort_flag[0]:
            break
        at = s * step
        for r_lo, r_hi in runs:
            if at <= r_hi - r_lo:
                lo = r_lo + at
                hi = min(lo + _READING_SLICE_ROWS - 1, r_hi)
                break
            at -= r_hi - r_lo + 1
        found += kept(lo, hi)
        held += conn.execute(in_range, [k, lo, hi]).fetchone()[0]
    return round(lead * found / held) if held else lead


def search_progress(db_subs, db_epub, q, sort="recommended", seed=None, media="all", exact=False,
                    folder=None, file=None, db_manga=None, status_only=False, abort_flag=None,
                    ruby_only=False, learn=''):
    import time
    sort = engine.scan_sort(sort)
    whole = engine.whole_titles(q, folder, file, learn)
    if whole:
        exact = ruby_only = False
    targets = _search_targets(db_subs, db_epub, media, db_manga, _audio_only_search(q))
    if isinstance(folder, (list, tuple)):
        folder_set = {f for f in folder if f} or None
    else:
        folder_set = {folder} if folder else None
    if q or whole:
        folder_media = None
        if folder_set:
            try:
                _, folder_media = engine._folder_list_for(targets, abort_flag)
                folder_set = {f for f in folder_set if engine._folder_in_media(f, folder_media)} or None
            except Exception:
                pass
        key, _ = engine._search_key(q, sort, seed, media, exact, folder_set, file, targets, folder_media, ruby_only, learn)
        plain = engine._search_key(q, sort, seed, media, exact, folder_set, file, targets, folder_media, ruby_only)[0] \
            if learn else None
    else:
        key = _result_cache_key(q, sort, seed, media, exact, folder, file, targets, ruby_only)
        plain = None
    with _SEARCH_PROGRESS_LOCK:
        p = _SEARCH_PROGRESS.get(key)
        if p is None and plain is not None:
            p = _SEARCH_PROGRESS.get(plain)
    if p is None:
        # 易しい順 / 難しい順 searched as おすすめ (no known words, an i+N level) is kept under its key
        if sort in engine.DIFFICULTY_SORTS and engine.difficulty_as_recommended(learn):
            return search_progress(db_subs, db_epub, q, "recommended", seed, media, exact, folder, file, db_manga,
                                   status_only, abort_flag, ruby_only, learn)
        return {"running": False}
    now = time.monotonic()
    if status_only:
        return {"running": True, "elapsed": round(now - p["start"], 1),
                "workers": p.get("workers", 1), "delay": p.get("delay", 10)}
    if p.get("expected_rows") is None:
        conns = {table: conn for table, conn, _ in targets}
        rows = {}
        uncounted = False
        for table, sql, params, kind in p["counts"]:
            conn = conns.get(table)
            try:
                if sql is None:
                    rows[table] = ("like", conn.execute(f"SELECT MAX(rowid) FROM {table}").fetchone()[0] or 0)
                elif kind == "kanji":
                    rows[table] = ("reading", _kanji_led_candidates(conn, table, sql, params, abort_flag))
                elif isinstance(params, dict):
                    rows[table] = ("reading" if kind == "reading" else "match",
                                   _count_runs(conn, sql, params, abort_flag))
                elif kind == "reading":
                    rows[table] = ("reading", _reading_candidates(conn, table, sql, params, abort_flag))
                else:
                    t0 = time.monotonic()
                    conn.set_progress_handler(
                        lambda: 1 if (abort_flag and abort_flag[0]) or (time.monotonic() - t0 > 0.6) else 0,
                        5000)
                    try:
                        n = conn.execute(sql, params).fetchone()[0]
                    except sqlite3.OperationalError as e:
                        conn.set_progress_handler(None, 0)
                        if abort_flag and abort_flag[0]:
                            raise
                        if "interrupted" not in str(e):
                            raise
                        max_id = conn.execute(f"SELECT MAX(rowid) FROM {table}").fetchone()[0] or 0
                        sample_hi = max(1, max_id // 64)
                        t1 = time.monotonic()
                        conn.set_progress_handler(
                            lambda: 1 if (abort_flag and abort_flag[0]) or (time.monotonic() - t1 > 0.6) else 0,
                            5000)
                        try:
                            sample = conn.execute(f"{sql} AND rowid <= ?", [*params, sample_hi]).fetchone()[0]
                            n = sample * 64
                        except sqlite3.OperationalError:
                            if abort_flag and abort_flag[0]:
                                raise
                            n = max_id // 6
                    finally:
                        conn.set_progress_handler(None, 0)
                    rows[table] = ("reading" if kind == "reading" else "match", n)
            except sqlite3.OperationalError as e:
                if "interrupted" in str(e) and abort_flag and abort_flag[0]:
                    raise
                uncounted = True
            except sqlite3.Error:
                uncounted = True
            except AttributeError:
                rows[table] = ("match", 0)
        if uncounted:
            return {"running": True, "elapsed": round(time.monotonic() - p["start"], 1),
                    "workers": p.get("workers", 1), "delay": p.get("delay", 10)}
        p["expected_rows"] = rows
        now = time.monotonic()
    rows = p["expected_rows"]
    matched = sum(n for kind, n in rows.values() if kind == "match")
    w = max(1, p.get("workers", 1))
    eff_w = min(w, 8)
    def cost(kind, table):
        return SEARCH_COST["like"] if kind == "like" else SEARCH_COST["reading"] if kind == "reading" \
            else SEARCH_COST[table]

    def row_seconds(kind, on_workers, same_only=False):
        # Seconds per row over the tables of this kind already read, their sorting and waits included,
        # those read on the same processes first. The learned costs are no measure here: each table
        # learns on its own, so one search mixes costs learned at different times
        runs = [(spent, rows[t][1], wk) for t, (spent, wk, _) in list(p.get("table_runs", {}).items())
                if t in rows and rows[t][0] == kind and rows[t][1] > 0]
        pool = [(s, n) for s, n, wk in runs if wk == on_workers]
        scale = 1.0
        if not pool and not same_only:
            # Read the other way only: by how much slower the workers have read a row than one process
            pool = [(s, n) for s, n, _ in runs]
            ratio = _WORKER_ROW_RATIO.get(p.get("sort"), 1.0)
            scale = ratio if on_workers else 1.0 / ratio
        spent, n = sum(s for s, _ in pool), sum(n for _, n in pool)
        return spent / n * scale if n >= 20000 and spent >= 0.3 else None

    guessed = [False]

    def merge_seconds(workers):
        learned = _finish_known((p.get("sort"), workers > 1))
        guessed[0] = learned is None
        if learned is not None:
            return matched * learned
        # The merge reads each matched row on one process, at about a tenth of a row's time in its
        # table on one process (a sixth after the workers); the workers' speed per row is no measure
        one = p.get("row_one")
        if one is None:
            one = row_seconds("match", False)
        if one is None:
            return matched * (3.3e-6 if workers > 1 else 2.0e-6) * min(p.get("speed", 1.0), 1.0)
        return matched * (0.165 if workers > 1 else 0.1) * one

    finalize_est = merge_seconds(w)
    sql_left = 0.0

    if p["phase"] == "lazy":
        left = _lazy_left(p, now)
        out = {"running": True, "elapsed": round(now - p["start"], 1),
               "remaining": None if left is None else round(left + _render_left(p, now, matched), 1),
               "workers": p.get("workers", 1), "delay": p.get("delay", 10)}
        # No time to tell: the count's share read, then that the results are put in order, as a whole scan
        if left is None:
            out.update(_lazy_share(p, rows))
            if out.get("rows"):
                p["shown_share"] = out["read"] / out["rows"]
        return out
    if p["phase"] == "query":
        in_table = now - p["table_start"]
        cur = rows.get(p["table"])
        cur_total = (cur[1] * cost(cur[0], p["table"]) / eff_w) if cur else 0
        rest = sum(n * cost(kind, t) / eff_w
                   for t, (kind, n) in rows.items() if t not in p["sql_seconds"] and t != p["table"])
        done = p["pass_done"]
        if cur and cur[1] > 0 and done >= int(cur[1] * 0.95) and p.get("merge_start") is None:
            p["merge_start"] = now
        p_start = p.get("parallel_start")
        counted = cur and cur[0] in ("match", "reading")
        # This search's own speed: the rows read between polls of this table, its workers' once they
        # start. A 時系列順 scan sorts its rows before the first comes, so the rows over the whole time
        # in the table read as far too slow; a learned cost is another machine's, or a quiet one's
        # Measured from the first poll that finds rows moving: the workers' start, like the sort,
        # reads none
        # A new window, too, when the workers are called: while they start, the one process reads slower
        window = p.get("rate_window")
        if window is None or window[0] != (p["table"], p_start, p.get("workers", 1)):
            window = p["rate_window"] = ((p["table"], p_start, p.get("workers", 1)), now, done, False)
        elif not window[3] and done > window[2]:
            window = p["rate_window"] = (window[0], now, done, True)
        # Rows that stopped since the last poll measure nothing: the figure counts down. Over a
        # window whose rows had stopped, the speed fell each poll and the figure climbed
        moved = done != p.get("last_done")
        p["last_done"] = done
        rate = ((now - window[1]) / (done - window[2])
                if moved and window[3] and done - window[2] >= 2000 and now - window[1] >= 0.5 else None)
        if (rate is None and moved and p.get("sort") != "chrono" and not p_start and p.get("workers", 1) == 1
                and done >= 2000 and now - p["table_start"] >= 0.5):
            # Another order's rows move from the start on one process: before the polls have a window,
            # its speed since the table started. Not on the workers, whose first rows come slowly
            rate = (now - p["table_start"]) / done
        last = p.get("last_left")
        if counted:
            later = eff_w if p_start else 1
            to_read = [(t, kind, n) for t, (kind, n) in rows.items() if t not in p["sql_seconds"] and t != p["table"]]
            if rate is not None:
                # The tables still to read at that speed a row, a table of another kind by the learned
                # costs' ratio, on the workers when they start past the delay (a table started then
                # reads on them, P8)
                cur_left = max(cur[1] - done, 0) * rate
                here = cost(cur[0], p["table"]) / (eff_w if p_start else 1)
                later = (min(max(1, p.get("max_workers", w)), 8)
                         if now + cur_left >= p["start"] + p.get("delay", 10) else (eff_w if p_start else 1))
                p["speed"] = min(max(rate / here, 0.1), 10.0)
                if not p_start and cur[0] == "match" and p.get("workers", 1) == 1:
                    p["row_one"] = rate
                per_row = rate * (eff_w if p_start else 1) / later
                if p.get("sort") != "chrono":
                    rest = _table_rows_left(p, to_read, now + cur_left, bool(p_start), rate, cur[0])
                else:
                    rest = sum(n * per_row * (1.0 if kind == cur[0] else cost(kind, t) / cost(cur[0], p["table"]))
                               for t, kind, n in to_read)
                sql_left = None if rest is None else cur_left + rest
                finalize_est = merge_seconds(later)
            else:
                # Not measured yet, or the rows stopped: the last estimate counted down, or no line
                # before the first
                sql_left = None if last is None else max(last[1] - (now - last[0]), 0.0)
            # At least what the tables already read took a row: a 時系列順 table on the workers reads
            # no row while it sorts, so its moving rows alone said まもなく完了 with 9 s left
            # Only there: another order's rows move from the start, and each table reads at its own
            # speed, so the first table's speed set for the others said too much
            here_row = row_seconds(cur[0], bool(p_start)) if p.get("sort") == "chrono" else None
            if here_row is not None:
                floor = max(cur[1] * here_row - in_table, 0.0)
                for t, kind, n in to_read:
                    floor += n * (row_seconds(kind, later > 1) or 0.0)
                sql_left = floor if sql_left is None else max(sql_left, floor)
        else:
            sql_left = max(cur_total - in_table, 0.1 * cur_total) + rest
        m_start = p.get("merge_start")
        pass_left = max(finalize_est - (now - m_start), 0.0) if m_start else finalize_est
    elif p["phase"] == "finalize":
        # A lazy page has no merge: its rows are the page's own
        lazy_end = (p.get("lazy_step") or {}).get("name") == "end"
        m_start = p.get("merge_start") or p.get("finalize_start") or now
        pass_left = 0.0 if lazy_end else max(finalize_est - (now - m_start), 0.0)
        guessed[0] = guessed[0] and not lazy_end
    elif p["phase"] == "pass":
        done, total = p["pass_done"], p["pass_total"]
        spent = now - p["pass_start"]
        rate = spent / done if done > 1000 else SEARCH_COST["pass"]
        pass_left = (total - done) * rate
    else:
        pass_left = 0.0
    left = None if sql_left is None else sql_left + pass_left
    # A merge not timed on this machine yet, and long by the Mac's ratio: no line rather than that guess
    if left is not None and guessed[0] and p["phase"] in ("query", "finalize") and finalize_est > _FINISH_GUESS_MAX:
        left = None
    if sql_left is not None and p["phase"] == "query":
        p["last_left"] = (now, sql_left)
    out = {"running": True, "elapsed": round(now - p["start"], 1),
           "remaining": None if left is None else round(left + _render_left(p, now, matched), 1),
           "workers": p.get("workers", 1), "delay": p.get("delay", 10)}
    # No time to tell: how many of the rows to read the scan has read, or that it is putting them in
    # order. A count read row by row only: a LIKE scan's count is its table's rows, not those it yields
    if left is None:
        if p["phase"] == "query" and rows and all(kind in ("match", "reading") for kind, _ in rows.values()):
            total = sum(n for _, n in rows.values())
            cur = rows.get(p["table"])
            read = sum(n for t, (_, n) in rows.items() if t in p["sql_seconds"] and t != p["table"])
            read += min(p["pass_done"], cur[1]) if cur else 0
            if total > 0:
                floor = p.get("share_floor") or 0.0
                if floor:
                    read = round(total * floor + min(read, total) * (1 - floor))
                out["read"], out["rows"] = min(read, total), total
        elif p["phase"] == "finalize" and (p.get("lazy_step") or {}).get("name") != "end":
            out["sorting"] = True
    return out


# engine imports this module; its own names are read from engine when a function runs.
from aobana.search import engine
