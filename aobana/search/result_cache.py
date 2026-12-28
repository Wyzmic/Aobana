
import functools
import hashlib
import os
import sqlite3
import threading
from array import array
from collections import OrderedDict
from itertools import zip_longest
from aobana.media import CODED, KIND, SHOWN, shape as _shape
from aobana import paths


def db_fingerprint(*conns):
    out = []
    for conn in conns:
        if conn is None:
            out.append(None)
            continue
        try:
            path = next((r[2] for r in conn.execute("PRAGMA database_list") if r[1] == "main"), "")
        except sqlite3.Error:
            path = ""
        out.append(_file_fingerprint(path))
    return tuple(out)


def _file_fingerprint(path):
    entry = [path]
    for p in (path, path + "-wal"):
        try:
            st = os.stat(p)
            entry.append((st.st_mtime_ns, st.st_size))
        except (OSError, ValueError):
            entry.append(None)
    return tuple(entry)


RESULT_CACHE_ENABLED = True
RESULT_CACHE_MAX_ROWS = 4_000_000
_RESULT_CACHE = OrderedDict()
_RESULT_CACHE_LOCK = threading.Lock()
_MEDIA_CODES = {m: i for i, m in enumerate(CODED)}
_MEDIA_NAMES = CODED
_FOLDER_KEY_PREFIXES = tuple(f"{m}::" for m in _MEDIA_NAMES)


def split_folder_key(key):
    if isinstance(key, str):
        for m, prefix in zip(_MEDIA_NAMES, _FOLDER_KEY_PREFIXES):
            if key.startswith(prefix):
                return m, key[len(prefix):]
    return None, key


def format_folder_key(m_type, name, colliding):
    return f"{m_type}::{name}" if name in colliding else name


def _result_folder(media_type, file):
    if _shape(media_type) == 'custom':
        from pathlib import PurePosixPath
        name = file.replace(chr(92), '/')
        # A Markdown page's folder is named as its source's category: without an export's ids
        # (Notes 0123…/p 4567….md is Notes), as custom_source.Catalog names it
        if name.lower().endswith('.md'):
            from aobana.custom_source import clean_path
            name = clean_path(name) or name
        parts = name.split('/')
        return parts[0] if len(parts) > 1 else PurePosixPath(name).stem
    if media_type == "epub":
        return file.rsplit('\\', 1)[0] if '\\' in file else file.partition("/")[0]
    # A manga's and an audiobook's key is always title\volume, and a title may hold a /; a path
    # with no \ is one written with / (the Mac, Linux, or name_key's), cut at its first folder
    if media_type in ("manga", "audio"):
        return file.partition("\\")[0] if "\\" in file else file.partition("/")[0]
    return file.partition("\\")[0].partition("/")[0]


@functools.lru_cache(maxsize=8)
def _table_hash(files):
    digest = hashlib.sha256()
    for path, state in files:
        digest.update(os.path.basename(path).encode('utf-8'))
        if state is None:
            digest.update(b'missing')
        else:
            with open(path, 'rb') as handle:
                for chunk in iter(lambda: handle.read(65536), b''):
                    digest.update(chunk)
    return digest.hexdigest()[:12]


def _rules_version():
    from aobana.server.app import VERSION
    files = []
    for path in (paths.RUBY_TABLES_PATH, paths.KANJI_READINGS_PATH):
        try:
            stat = os.stat(path)
            state = (stat.st_size, stat.st_mtime_ns)
        except OSError:
            state = None
        files.append((path, state))
    return ('order-2-13', VERSION, _table_hash(tuple(files)))


def _result_cache_key(q, sort, seed, media, exact, folder, file, targets, ruby_only=False, learn=''):
    if not RESULT_CACHE_ENABLED or (sort == "random" and seed is None):
        return None
    key = (_rules_version(), q, sort, seed if sort == "random" else None, media, bool(exact), folder or None,
           file or None, db_fingerprint(*[conn for _, conn, _ in targets])) + (('ruby-only',) if ruby_only else ())
    # 検索の表記ゆれ: the switches turned off, which drop rows
    from aobana.search import kanji_forms
    forms_off = tuple(name for name, on in kanji_forms.switches().items() if not on)
    if forms_off:
        key += ('forms-off', forms_off)
    # The media left out of the turns, which change every order with ties
    if sort in TURN_SORTS and turn_rule() != PLAIN_TURNS:
        key += ('turns',) + turn_rule()
    # i+1: its mode and the known words' fingerprint, which names the rules too; 'groups-typed'
    # names おすすめ's i+1 first by unknown words, a known target's i+1 and the reading typed, so an
    # order saved under an older rule is never served; the coverage form, raised whenever what a
    # sentence counts changes, so a saved i+1 search goes with it
    if learn:
        from aobana.search.coverage import COVERAGE_FORM
        key += ('learn', learn, 'groups-typed-sounds', COVERAGE_FORM)
        # and the sounds list itself (iplusone.sounds_key): a sound added later needs no bump
        from aobana.search import iplusone
        key += ('sounds', iplusone.sounds_key())
    # 易しい順 and 難しい順 order by the known words with i+1 off too: their fingerprint
    elif sort in ("easy", "hard"):
        from aobana.search import iplusone
        vocab = iplusone.current()
        key += ('known', vocab.fingerprint if vocab is not None else None)
    # The audiobooks' sentences the speech model wrote, left out while Settings says so
    if any(kind == 'audio' for _, _, kind in targets):
        from aobana.search.audiobook import own_words_out
        if own_words_out():
            key += ('own-words-out',)
    # ♪ narrows the audiobooks' sentences; the books whose audio is there now are part of the search
    if any(kind == 'audio' for _, _, kind in targets):
        from aobana.search.custom import audio_only
        if audio_only():
            key += ('audio-only',)
            for _, conn, kind in targets:
                if kind == 'audio' and conn is not None:
                    from aobana.search.audiobook import heard_now
                    key += (tuple(heard_now(conn)[0]),)
    return key


def list_name(key):
    import hashlib
    return hashlib.sha1(repr(key[9:]).encode('utf-8', 'replace')).hexdigest()[:16] if key else None


def _result_cache_get(key):
    if key is None:
        return None
    with _RESULT_CACHE_LOCK:
        entry = _RESULT_CACHE.get(key)
        if entry is not None:
            _RESULT_CACHE.move_to_end(key)
            return entry
    return None


def clear_result_cache():
    with _RESULT_CACHE_LOCK:
        _RESULT_CACHE.clear()


def remove_disk_cache():
    folder = os.path.dirname(os.path.abspath(paths.subs_db()))
    for where in (os.path.join(folder, "cache"), folder):
        for suffix in ("", "-wal", "-shm", "-journal"):
            try:
                os.remove(os.path.join(where, "search_cache.db" + suffix))
            except OSError:
                pass
    def drop(cfg):
        cfg.pop("search_cache", None)
    try:
        if "search_cache" in paths.load_config():
            paths.update_config(drop)
    except Exception:
        pass


_LEAN_LINE, _LEAN_ROWID, _LEAN_MEDIA, _LEAN_FOLDER, _LEAN_SCORE, _LEAN_CHARS = range(6)


# A medium's turn among lines of one score: the page's own order of the media
_TURN = {m: i for i, m in enumerate(SHOWN)}


# The orders whose tied lines take turns: おすすめ, 短い順 and 長い順, 易しい順 and 難しい順
TURN_SORTS = ("recommended", "asc", "desc", "easy", "hard")


def turn_keys(sort, scores, chars, parted=False):
    if sort not in ("asc", "desc"):
        return scores
    if not parted:
        return chars
    return [(0 if s > 0.5 else 1 if s >= -0.5 else 2, c) for s, c in zip(scores, chars)]


def turn_rule():
    got = paths.search_turns()
    if got["mode"] == "off":
        return ("apart", ())
    if got["mode"] != "custom":
        return ("standard", SHOWN)
    # Counted among the media the library has on; a medium it has off has no lines
    held = [m for m in SHOWN if paths.media_enabled(KIND[m])]
    if all(got[m] for m in held):
        return ("standard", SHOWN)
    return ("last", tuple(m for m in SHOWN if got[m]))


# 標準: the order a saved search has without a word about the turns
PLAIN_TURNS = ("standard", SHOWN)


def take_turns(scores, media, works, rule=None):
    rule = turn_rule() if rule is None else rule
    mode, named = rule
    standard = mode == "standard"
    named = {_TURN[m] for m in named}
    n = len(scores)
    out = list(range(n))
    i = 0
    while i < n:
        s = scores[i]
        j = i + 1
        while j < n and scores[j] == s:
            j += 1
        if j - i > 1:
            seen = {}
            keys = []
            for p in range(i, j):
                m = _TURN[media[p]]
                of = seen.get(m)
                if of is None:
                    of = seen[m] = {}
                w = of.get(works[p])
                if w is None:
                    w = of[works[p]] = [len(of), 0]
                keys.append((m, w[1], w[0], p))
                w[1] += 1
            keys.sort()
            if standard or len(seen) == 1:
                turn, last, k = [], -1, 0
                for m, _, _, p in keys:
                    k = k + 1 if m == last else 0
                    last = m
                    turn.append((k, m, p))
                turn.sort()
                out[i:j] = [x[2] for x in turn]
            elif named.isdisjoint(seen):
                out[i:j] = [x[3] for x in keys]
            else:
                lanes = {}
                for m, _, _, p in keys:
                    lanes.setdefault(m, []).append(p)
                out[i:j] = _named_first(lanes, named, mode == "last")
        i = j
    return out


def _named_first(lanes, named, turns):
    own = [lanes[m] for m in lanes if m in named]
    if turns:
        own = [[p for row in zip_longest(*own) for p in row if p is not None]]
    return [p for lane in own + [lanes[m] for m in lanes if m not in named] for p in lane]


def _result_entry(valid_results, first=None):
    from collections import Counter
    from operator import itemgetter
    keys = list(map(itemgetter(_LEAN_MEDIA, _LEAN_FOLDER), valid_results))
    folder_counts = dict(Counter(keys))
    if first is not None:
        # The titles in the order of their first row before the lines took turns (take_turns)
        folder_counts = {k: folder_counts[k] for k in first}
    names = {k: i for i, k in enumerate(folder_counts)}
    return {
        "media": array("b", map(_MEDIA_CODES.__getitem__, map(itemgetter(_LEAN_MEDIA), valid_results))),
        "fidx": array("i", map(names.__getitem__, keys)),
        "folders": list(names),
        "rowid": array("q", map(itemgetter(_LEAN_ROWID), valid_results)),
        "score": array("d", map(itemgetter(_LEAN_SCORE), valid_results)),
        "char_count": array("q", map(itemgetter(_LEAN_CHARS), valid_results)),
        "folder_counts": folder_counts,
    }


def _result_cache_put(key, entry):
    if key is None:
        return
    with _RESULT_CACHE_LOCK:
        _RESULT_CACHE[key] = entry
        _RESULT_CACHE.move_to_end(key)
        total = sum(len(e["rowid"]) for e in _RESULT_CACHE.values())
        while total > RESULT_CACHE_MAX_ROWS and len(_RESULT_CACHE) > 1:
            _, old = _RESULT_CACHE.popitem(last=False)
            total -= len(old["rowid"])


def _result_cache_page(entry, idx, targets, keep_text=False):
    tables = {m_type: (table, conn) for table, conn, m_type in targets}
    wanted = {}
    for i in idx:
        wanted.setdefault(_MEDIA_NAMES[entry["media"][i]], []).append(entry["rowid"][i])
    rows = {}
    for m_type, rowids in wanted.items():
        if m_type not in tables:
            return None
        table, conn = tables[m_type]
        for j in range(0, len(rowids), 500):
            part = rowids[j:j + 500]
            sql = (f"SELECT rowid, line, file, clean_text, readings, base_forms FROM {table} "
                   f"WHERE rowid IN ({','.join('?' * len(part))})")
            for r in conn.execute(sql, part):
                rows[(m_type, r["rowid"])] = dict(r)
    chunk = []
    for i in idx:
        m_type = _MEDIA_NAMES[entry["media"][i]]
        row_dict = rows.get((m_type, entry["rowid"][i]))
        if row_dict is None:
            return None
        row_dict["media_type"] = m_type
        row_dict["folder"] = _result_folder(m_type, row_dict["file"])
        row_dict["score"] = entry["score"][i]
        row_dict["char_count"] = entry["char_count"][i]
        if not keep_text:
            del row_dict["clean_text"]
        chunk.append(row_dict)
    return chunk
