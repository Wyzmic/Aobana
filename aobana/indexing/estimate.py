import hashlib
import json
import math
import os
import shutil
import sqlite3
import time
from collections import defaultdict
from contextlib import closing
from aobana import media as registry, paths
from aobana.utils import filtered_rows, name_key, parallel_map, read_only_uri
from aobana.indexing import analyser


DB_BYTES_PER_CHAR = registry.widen({"subs": 33.491, "epub": 25.2075, "manga": 28.9054, "custom": 31.5327,
                                 "audio": 26.695}, "db_bytes_per_char")
# 12 workers; line_lengths and ruby_lexicon scale for fewer workers, others are serial.
TABLE_COST_WORKERS = 12
TABLE_COST_PER_ROW = {
    'subs': {'source_ranges': (0.0538806, 0.000000844402), 'line_lengths': (10.20955, 0.00000218972),
             'ruby_lexicon': (4.400246, 0.000000447187), 'kanji': (16.23601, 0.00000405135)},
    'epub': {'chapters': (2.33139, 0.00000151689), 'line_lengths': (8.54414, 0.00000249295),
             'ruby_lexicon': (22.674577, 0.00000440320), 'kanji': (25.36763, 0.00000751510)},
    'manga': {'line_lengths': (10.00263, 0.00000383628), 'ruby_lexicon': (0.485455, 0.00000150073),
              'kanji': (15.99744, 0.00000340153)},
}
TABLE_COST_PER_ROW['custom'] = dict(TABLE_COST_PER_ROW['manga'])
TABLE_COST_PER_ROW['audio'] = {k: v for k, v in TABLE_COST_PER_ROW['subs'].items() if k != 'source_ranges'}
TABLE_COST_PER_ROW = registry.widen(TABLE_COST_PER_ROW, 'table_cost_per_row')
for _media, _seconds in registry.widen({'subs': 0.00000500, 'epub': 0.00000763, 'manga': 0.00000108, 'custom': 0.00000380,
                                     'audio': 0.00000500}, 'repeats_seconds').items():
    TABLE_COST_PER_ROW[_media]['repeats'] = (0.125, _seconds)
REPEATS_POOL_PER_ROW = {'subs': 15.0 / 53_622_566, 'epub': 152.4 / 136_963_885}


def _repeats_seconds(media, rows, workers):
    from aobana.indexing.line_repeats import POOL_MIN_ROWS
    one = TABLE_COST_PER_ROW[media]['repeats'][1]
    if workers <= 1 or rows < POOL_MIN_ROWS:
        return rows * one
    pooled = REPEATS_POOL_PER_ROW.get(media)
    if pooled is None:
        return rows * one / workers
    return rows * pooled * max(1, TABLE_COST_WORKERS / workers)
PARALLEL_EFFICIENCY = registry.widen({"subs": 0.9, "epub": 0.89, "manga": 0.89, "custom": 0.89, "audio": 0.8},
                                  "parallel_efficiency")
SAMPLE = registry.widen({"subs": 40, "epub": 40, "manga": 40, "custom": 400, "audio": 12}, "sample")
SCALE_BY_BYTES = {"custom", "audio"}
WRITE_SECONDS_PER_ROW = registry.widen({**{m: 0 for m in registry.CODED}, "custom": 0.00031}, "write_seconds_per_row")
ESTIMATE_MEDIA = {m: (lambda m=m: paths.roots_value(m), lambda m=m: paths.media_db(m), registry.TABLE[m], registry.KIND[m])
                  for m in registry.CODED}
WARN_TOTAL_BYTES = 10 * 1024 ** 3


def _sample_job(job):
    media, path, relpath, *book = job
    if media == "subs":
        from aobana.indexing import indexer
        indexer.get_tokenizer()
    elif media == "manga":
        from aobana.indexing import manga_indexer
        manga_indexer.get_tokenizer()
    elif registry.shape(media) == "custom":
        import importlib
        importlib.import_module(registry.INDEXER[media]).get_tokenizer()
    elif media == "audio":
        from aobana.indexing import audiobook_indexer
        audiobook_indexer.get_tokenizer()
    else:
        from aobana.indexing import epub_indexer
        epub_indexer.get_tokenizer()
    t = time.perf_counter()
    try:
        c, r, *heard = _sample_one(media, path, relpath, *book)
    except Exception:
        c, r, heard = 0, 0, ()
    return c, r, time.perf_counter() - t, heard[0] if heard else None


def _sample_one(media, path, relpath, book=None):
    if media == "audio":
        # The indexer's own preparation of one book and its loudness: the voice pass and the
        # measure read the audio with ffmpeg, the costliest part of a book
        from aobana.indexing import audiobook_indexer, audiobook_input
        kind, _, _, payload = audiobook_indexer._prepare(dict(book, state=None))
        if kind != "rows":
            return 0, 0, None
        facts, _, rows = payload
        levels = 0.0
        ffmpeg = paths.ffmpeg_path()
        if facts['audio'] and ffmpeg:
            spans = [(r[1], r[2]) for r in rows] if facts['audio_fits'] != 0 else None
            before = time.perf_counter()
            audiobook_input.loudness(book['audio'], facts['seconds'], ffmpeg, spans)
            levels = time.perf_counter() - before
        scanned = (facts['seconds'] or 0) if facts['audio'] and facts['audio_fits'] != 0 and rows else 0
        return sum(len(r[4]) for r in rows), len(rows), (scanned, levels, facts['seconds'] or 0)
    if media == "subs":
        from aobana.indexing import indexer
        rows = indexer.index_rows(indexer.kept_lines(path, relpath), relpath)
        return sum(len(r[0]) for r in rows), len(rows)
    if media == "manga":
        from aobana.indexing import manga_indexer
        with open(path, encoding="utf-8-sig") as fh:
            doc = json.load(fh)
        rows = manga_indexer.volume_rows(manga_indexer.volume_blocks(doc), relpath)
        return sum(len(r[1][1]) for r in rows), len(rows)
    if registry.shape(media) == "custom":
        # The medium's own indexer's reading of one file; a hidden or unsupported file adds nothing
        import importlib
        kind, _, _, payload = importlib.import_module(registry.INDEXER[media])._prepare(
            (path, relpath, None, paths.custom_trim()))
        if kind != "rows":
            return 0, 0
        rows = payload[3]
        return sum(len(r[1]) for r in rows), sum(1 for r in rows if r[10])
    from aobana.indexing import epub_indexer
    author, title, chapters = epub_indexer.extract_epub_content(path)
    rows = epub_indexer.book_rows(title, chapters)
    return sum(len(r[1]) for r in rows), len(rows)


def _estimate_cache_path():
    return paths.companion('estimate.json')


def _load_estimate_cache():
    try:
        with open(_estimate_cache_path(), encoding="utf-8") as fh:
            doc = json.load(fh)
        return doc if isinstance(doc, dict) else {}
    except (OSError, ValueError):
        return {}


def _measured_indexing_rate(db, media, workers):
    if registry.shape(media) in SCALE_BY_BYTES:
        return None
    from aobana.indexing import run_control
    seen = run_control.phase_record(db, 'indexing')
    try:
        seconds = float(seen['seconds'])
        units = float(seen['units'])
        prev_workers = seen.get('workers')
        if prev_workers is not None and int(prev_workers) != int(workers):
            return None
    except (TypeError, KeyError, ValueError):
        return None
    if not (math.isfinite(seconds) and math.isfinite(units)) or seconds <= 0 or units <= 0:
        return None
    return seconds / units


def _save_estimate_cache(doc):
    try:
        paths.make_dirs(os.path.dirname(_estimate_cache_path()))
        tmp = _estimate_cache_path() + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(doc, fh)
        os.replace(tmp, _estimate_cache_path())
    except OSError:
        paths.discard(_estimate_cache_path() + ".tmp")


def _estimate_key(media, new, workers, reread=()):
    h = hashlib.sha1(repr(('scan 2', media, workers, DB_BYTES_PER_CHAR[media], PARALLEL_EFFICIENCY[media],
                           SAMPLE[media])).encode("utf-8"))
    for tag, files in (("new", new), ("reread", reread)):
        h.update(tag.encode("ascii"))
        for p, name, size, mtime in sorted(files):
            h.update(f"\0{p}\0{name}\0{size}\0{mtime}".encode("utf-8", "surrogatepass"))
    return h.hexdigest()


def _keeps_silence(book, file_hash, key):
    from aobana.indexing import audiobook_indexer as books
    if not book:
        return False
    if key:
        return books.same_audio_key(key, books.audio_key(book[0]))
    _, before, now = books.book_states(book[0])
    return bool(now) and books.row_audio_key(None, file_hash, before, now) == now


def _audio_books(known, excluded):
    from aobana.indexing import audiobook_indexer as books
    jobs, _ = books.jobs_of(paths.media_roots("audio"), paths.audio_media_roots())
    rows, by_name = [], {}
    for job in jobs:
        if books.filtered_out(job, excluded):
            continue
        stats = [books.audio_stat(p) for p in job['subtitles']]
        name = next((r for r in job['relpaths'] if name_key(r) in known), job['relpaths'][0])
        stamp = repr((stats, job['audio_rel'], books.audio_stat(job['audio']) if job['audio'] else None))
        rows.append((name, name, job['subtitles'][0], sum(size or 0 for size, _ in stats), stamp))
        title = job['names'][0] if job.get('names') else books.job_names(job, name)[0]
        by_name[name_key(name)] = (job, title)
    return rows, by_name


def _audio_read_again(db, books, workers):
    from concurrent.futures import ThreadPoolExecutor
    from aobana.indexing import audiobook_indexer as ab
    ffmpeg = bool(paths.ffmpeg_path())

    def state_of(job):
        try:
            return ab.book_states(job, ffmpeg)
        except Exception:
            return None

    try:
        with closing(sqlite3.connect(read_only_uri(db), uri=True)) as c:
            rows = ab.indexed_rows(c)
            pairs = [(name, job, rows[name]) for name, (job, _) in books.items() if name in rows]
            with ThreadPoolExecutor(max(1, min(workers, len(pairs)))) as pool:
                states = list(pool.map(state_of, [job for _, job, _ in pairs]))
            return {name for (name, job, old), got in zip(pairs, states)
                    if got and ab.reads_again(c, job, old, got[0], got[2])}
    except sqlite3.Error:
        return set()


def _sample_files(media, files, workers, rng, books=None):
    by_ext = defaultdict(list)
    for f in files:
        by_ext[os.path.splitext(f[0])[1].lower()].append(f)
    chars = rows = serial = heard = 0.0
    sampled, measures = {}, []
    for ext, group in sorted(by_ext.items()):
        sample = rng.sample(group, min(len(group), SAMPLE[media]))
        s_chars = s_rows = busy = s_heard = 0.0
        jobs = [(media, p, name) + ((books[name_key(name)][0],) if books else ()) for p, name, _ in sample]
        for c, r, secs, a in parallel_map(_sample_job, jobs,
                                          min(workers, len(sample))):
            busy += secs
            s_chars += c
            s_rows += r
            if a:
                s_heard += a[0]
                measures.append((a[1], a[2]))
        scale = len(group) / max(1, len(sample))
        if registry.shape(media) in SCALE_BY_BYTES:
            scale = sum(f[2] for f in group) / max(1, sum(f[2] for f in sample))
        chars += s_chars * scale
        rows += s_rows * scale
        serial += busy * scale
        heard += s_heard * scale
        sampled[ext] = len(sample)
    measures = [(levels, length) for levels, length in measures if levels and length]
    if measures:
        from aobana.indexing import audio_pace
        at_once = max(1, min(workers, max(sampled.values())))
        audio_pace.keep(paths.media_db(media), 'levels', at_once, sum(levels for levels, _ in measures) / at_once,
                        sum(length for _, length in measures) / 3600)
    return chars, rows, serial, sampled, heard


def estimate(only=None):
    import random
    from aobana.indexing import line_repeats
    from aobana.search.result_cache import _result_folder
    workers = paths.index_workers()
    out = {"workers": workers, "media": {}}
    cache = _load_estimate_cache()
    cache_changed = False
    scan = {}
    for media, (root_of, db_of, table, switch) in ESTIMATE_MEDIA.items():
        root, db = root_of(), db_of()
        size_now = os.path.getsize(db) if os.path.isfile(db) else 0
        m = {"db_now": size_now, "new_files": 0, "new_bytes": 0, "db_add": 0, "rows_add": 0, "seconds": 0}
        out["media"][media] = m
        folders = paths.root_list(root) + (paths.audio_media_roots() if media == "audio" else [])
        if (only and media != only) or not root or any(not os.path.isdir(folder) for folder in folders) or not paths.media_enabled(switch):
            continue
        indexed = set()
        stale = set()
        waiting, found_in = {}, {}
        title_rows, title_of, titled, src_rows = {}, {}, False, []
        excluded = {name_key(r['name']) for r in filtered_rows(paths.filtered_list()) if r['media'] == media}
        if os.path.isfile(db):
            try:
                with closing(sqlite3.connect(read_only_uri(db), uri=True)) as c:
                    cols = {r[1] for r in c.execute("PRAGMA table_info(sources)")}
                    fmt_col = "index_format" if "index_format" in cols else "NULL"
                    kind_col = "kind" if "kind" in cols else "NULL"
                    done_col = "trimmed" if "trimmed" in cols else "NULL"
                    read_col = "ruby" if "ruby" in cols else "NULL"
                    src_rows = c.execute(
                        f"SELECT rowid, relpath, {fmt_col}, {kind_col}, {done_col}, {read_col} FROM sources"
                    ).fetchall()
                    indexed = {name_key(r[1]) for r in src_rows}
                    skipped_table = f"{table}_skipped"
                    if registry.shape(media) == "custom" and c.execute(
                            "SELECT 1 FROM sqlite_master WHERE name = ?", (skipped_table,)).fetchone():
                        indexed |= {name_key(r[0]) for r in c.execute(f"SELECT relpath FROM {skipped_table}")}
                    from aobana.utils import is_outdated
                    if "index_format" in cols:
                        stale = {name_key(r[1]) for r in src_rows if is_outdated(media, r[1], r[2])}
                        # Subtitles 6 reads again only the files its caption marks change (speaker_marks)
                        if media == "subs":
                            from aobana.indexing.speaker_marks import marks_outdated
                            marked = marks_outdated(c)
                            stale |= {name_key(r[1]) for r in src_rows if r[0] in marked}
                    else:
                        stale = set(indexed)
                    if media == "custom" and "kind" in cols:
                        from aobana.utils import ruby_outdated, trim_outdated
                        trim, on = paths.custom_trim(), paths.custom_ruby()
                        stale |= {name_key(r[1]) for r in src_rows
                                  if trim_outdated(r[3], r[4], trim) or ruby_outdated(r[3], r[5], on)}
                    if media == "audio" and {"audio", "audio_fits", "seconds", "lines"} <= cols:
                        # The books a run finds the silence of: none found yet, and those found
                        # whose audio has changed (_keeps_silence)
                        from aobana.indexing.audiobook_indexer import SILENCE_METHOD
                        found = c.execute("SELECT 1 FROM sqlite_master WHERE name = 'audio_silences'").fetchone()
                        if found and c.execute("SELECT 1 FROM sqlite_master WHERE name = 'meta'").fetchone():
                            method = c.execute("SELECT v FROM meta WHERE k = 'silence_method'").fetchone()
                            found = method is None or method[0] == SILENCE_METHOD
                        key_col = "audio_key" if "audio_key" in cols else "NULL"
                        has = "id IN (SELECT source_id FROM audio_silences)" if found else "0"
                        for relpath, seconds, file_hash, key, has_it in c.execute(
                                f"SELECT relpath, seconds, file_hash, {key_col}, {has} FROM sources WHERE audio IS NOT NULL"
                                " AND COALESCE(audio_fits, 1) != 0 AND lines > 0"):
                            if has_it:
                                found_in[name_key(relpath)] = (seconds or 0, file_hash, key)
                            else:
                                waiting[name_key(relpath)] = seconds or 0
                    from aobana.utils import missing_tables, held_removals
                    m['tables'] = missing_tables(c, media, strict=True)
                    if m['tables']:
                        from aobana.utils import count_rows
                        m['table_rows'] = count_rows(c, table)
                    if 'repeats' not in m['tables'] and media in line_repeats.TABLES:
                        titled = c.execute(f"SELECT rowid FROM {table} LIMIT 1").fetchone() is not None
            except sqlite3.Error:
                pass
        books = None
        if media == "audio":
            inventory, books = _audio_books(indexed, excluded)
            if indexed and os.path.isfile(db):
                stale |= _audio_read_again(db, books, workers)
        else:
            inventory = analyser._walk(root, media, known=(indexed - stale) | excluded)
        present = {name_key(name) for _, name, _, _, _ in inventory} - excluded
        from aobana.utils import held_removals
        removals, _ = held_removals(len(indexed), indexed-present, excluded, False)
        m['pending_removals'] = len(removals)
        removal_seconds = None
        if removals:
            try:
                with open(paths.companion(os.path.basename(db) + '.phase-history.json', db),encoding='utf-8') as fh:
                    measured = json.load(fh).get('removals',{})
                if measured.get('units',0)>0:
                    removal_seconds = len(removals)*measured['seconds']/measured['units']
                    m['removal_seconds'] = round(removal_seconds,1)
                    m['seconds'] += int(removal_seconds)
            except (OSError, ValueError, KeyError, TypeError):
                pass
        if removals and removal_seconds is None:
            out['duration_unknown'] = True
        indexed |= excluded
        walked = [(p, name, size, mtime) for _, name, p, size, mtime in inventory if name_key(name) not in indexed]
        new = [(p, name, size) for p, name, size, _ in walked]
        m["new_files"], m["new_bytes"] = len(new), sum(s for _, _, s in new)
        stale_walked = [(p, name, size, mtime) for _, name, p, size, mtime in inventory
                        if name_key(name) in stale and name_key(name) not in excluded]
        reread = [(p, name, size) for p, name, size, _ in stale_walked]
        m["reread_files"] = len(reread)
        silent = {name: seconds for name, seconds in waiting.items() if name in present}
        silent.update((name, seconds) for name, (seconds, file_hash, key) in found_in.items()
                      if name in present and name in stale and not _keeps_silence(books.get(name), file_hash, key))
        m["scan_known"] = sum(silent.values())
        if books:
            # The books whose silence the run will find, and how long the longest known of them is
            scan[media] = ([books[name][0]['audio'] for name in [*silent, *(name_key(name) for _, name, _ in new)]
                            if name in books and books[name][0]['audio']], max(silent.values(), default=0))
        names = {name_key(name) for _, name, _ in new + reread} | set(removals)
        # Which title each line is of is read only when a title changes: with nothing new it read every
        # manga and Custom line for a figure of 0
        if titled and names:
            try:
                with closing(sqlite3.connect(read_only_uri(db), uri=True)) as c:
                    titles, _ = line_repeats._titles(c, media)
                title_rows = {t: sum(hi - lo + 1 for *_, lo, hi in runs) for t, runs in titles.items()}
                of_source = {run[0]: t for t, runs in titles.items() for run in runs}
                title_of = {name_key(r[1]): of_source[r[0]] for r in src_rows if r[0] in of_source}
            except sqlite3.Error:
                pass
        elif titled:
            m['repeats_rows'] = 0
        if title_rows:
            changed = {title_of.get(name) or (books[name][1] if books and name in books else
                       media not in ('epub', 'audio') and _result_folder(media, name)) for name in names}
            m['repeats_rows'] = sum(title_rows.get(t, 0) for t in changed if t)
        if not new and not reread:
            continue
        key = _estimate_key(media, walked, workers, stale_walked)
        measured = _measured_indexing_rate(db, media, workers)
        kept = cache.get(media)
        if isinstance(kept, dict) and kept.get("key") == key:
            m.update({k: kept[k] for k in ("db_add", "rows_add", "seconds", "sampled", "scan_audio") if k in kept})
            if measured is not None:
                m["seconds"] = int(round((len(new) + len(reread)) * measured))
                m["time_from"] = "history"
            if removal_seconds is not None:
                m['seconds'] += int(removal_seconds)
            m["kept"] = True
            continue
        rng = random.Random(0)
        chars, rows, serial, m["sampled"], heard = _sample_files(media, new, workers, rng, books)
        _, reread_rows, reread_serial, _, _ = _sample_files(media, reread, workers, rng, books)
        m["scan_audio"] = int(heard)
        serial += reread_serial
        m["db_add"] = int(chars * DB_BYTES_PER_CHAR[media])
        m["rows_add"] = int(rows)
        m["seconds"] = int(serial / max(1.0, workers * PARALLEL_EFFICIENCY[media])) if workers > 1 else int(serial)
        m["seconds"] += int((rows + reread_rows) * WRITE_SECONDS_PER_ROW.get(media, 0))
        cache[media] = {"key": key, **{k: m[k] for k in ("db_add", "rows_add", "seconds", "sampled", "scan_audio")}}
        if measured is not None:
            m["seconds"] = int(round((len(new) + len(reread)) * measured))
            m["time_from"] = "history"
        if removal_seconds is not None:
            m['seconds'] += int(removal_seconds)
        cache_changed = True
    if cache_changed:
        _save_estimate_cache(cache)
    # The audiobooks' silence while the Library's switch is on: the books read now and the ones
    # found before only by their text
    from aobana.indexing import audio_pace, audiobook_indexer
    ffmpeg = paths.silence_scan() and paths.ffmpeg_path()
    # A medium's own pass over its audio, as "module:function" giving the seconds it will take
    # (its argument: the lines of the files not read yet)
    hooks = registry.widen({m: None for m in registry.BASE}, 'scan_seconds')
    for media, m in out['media'].items():
        heard = m.pop('scan_known', 0) + m.get('scan_audio', 0)
        if ffmpeg and heard:
            audio, longest = scan.get(media, ((), 0))
            at_once = min(audiobook_indexer.pass_threads('silences', workers), max(1, len(audio)))
            # A machine that has found no silence yet listens to a few of the books first, a few seconds, once
            audio_pace.measure(paths.media_db(media), audio, ffmpeg, at_once)
            m['scan_seconds'] = int(audio_pace.seconds(paths.media_db(media), 'silences', at_once, heard / 3600,
                                                       longest=longest / 3600))
            m['seconds'] += m['scan_seconds']
        if hooks.get(media) and not (only and media != only) and paths.media_enabled(ESTIMATE_MEDIA[media][3]):
            import importlib
            module, _, name = hooks[media].partition(':')
            seconds = int(getattr(importlib.import_module(module), name)(m.get('rows_add', 0)))
            if seconds:
                m['scan_seconds'] = seconds
                m['seconds'] += seconds
        costs = TABLE_COST_PER_ROW.get(media, {})
        missing = m.get('tables', [])
        if any(name not in costs for name in missing):
            out['duration_unknown'] = True
        rows = m.get('table_rows', 0)
        m['table_add'] = sum(max(4096, int(rows * costs[name][0] + 4095) // 4096 * 4096)
                             for name in missing if name in costs and rows)
        m['table_seconds'] = sum(_repeats_seconds(media, rows, workers) if name == 'repeats' else rows * costs[name][1] *
            (max(1, TABLE_COST_WORKERS / max(1, workers)) if name in ('line_lengths', 'ruby_lexicon') else 1)
            for name in missing if name in costs)
        m['db_add'] += m['table_add']
        m['seconds'] += m['table_seconds']
        if 'repeats_rows' in m:
            m['repeats_rows'] += m['rows_add']
            m['repeats_seconds'] = _repeats_seconds(media, m['repeats_rows'], workers)
            m['seconds'] += m['repeats_seconds']
    total =sum(m["db_now"] + m["db_add"] for m in out["media"].values())
    out.update(total_bytes=total, warn=total > WARN_TOTAL_BYTES,
               seconds=sum(m["seconds"] for m in out["media"].values()))
    for media, (_, db_of, _, _) in ESTIMATE_MEDIA.items():
        db = db_of()
        try:
            folder = os.path.dirname(os.path.abspath(db))
            while not os.path.isdir(folder) and os.path.dirname(folder) != folder:
                folder = os.path.dirname(folder)
            out["media"][media]["disk_free"] = shutil.disk_usage(folder).free
        except OSError:
            out["media"][media]["disk_free"] = None
    return out
