import json
import os
import re
import sqlite3

from aobana import paths
from aobana.utils import name_key, read_only_uri

FILE_NAME = "audio-names-before.json"
# {old book key: its name now} of every book a run named otherwise, kept for good (reader_state)
RENAMES_NAME = "audio-renames.json"
_KNOWN = {"stamp": None, "names": {}}
# What a part is called (audiobook_input._PART_END), wherever it stands
_PART_WORD = re.compile("[上中下]|[前後]編")


def kept_path():
    path = paths.companion(FILE_NAME)
    folder = os.path.dirname(path)
    if os.path.isdir(os.path.dirname(folder)) and not os.path.isdir(folder):
        paths.make_dirs(folder)
    return path


def books(db):
    if not os.path.isfile(db):
        return {}
    try:
        conn = sqlite3.connect(read_only_uri(db), uri=True)
        try:
            return {relpath: f"{title}{chr(92)}{volume or ''}" for relpath, title, volume in
                    conn.execute("SELECT relpath, title, volume FROM sources")}
        finally:
            conn.close()
    except sqlite3.Error:
        return None


def kept():
    try:
        text = paths.read_text(kept_path(), encoding="utf-8")
        data = json.loads(text) if text else {}
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in data.items() if isinstance(k, str) and isinstance(v, str)} if isinstance(data, dict) else {}


def before(db):
    return {**(books(db) or {}), **kept()}


def keep(names):
    path = kept_path()
    tmp = None
    try:
        if not names:
            if os.path.exists(path):
                os.remove(path)
            return True
        tmp = f"{path}.{os.getpid()}.tmp"
        with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(names, fh, ensure_ascii=False)
            fh.flush()
            os.fsync(fh.fileno())
        paths.replace_file(tmp, path)
        return True
    except OSError:
        if tmp:
            try:
                os.remove(tmp)
            except OSError:
                pass
        return False


_MOVES = "audio_moves"


def _moves(conn):
    try:
        row = conn.execute("SELECT v FROM meta WHERE k = ?", (_MOVES,)).fetchone()
        moves = json.loads(row[0]) if row else {}
    except (sqlite3.OperationalError, ValueError):
        return {}
    return moves if isinstance(moves, dict) else {}


def record_move(conn, old, new):
    old, new = name_key(old), name_key(new)
    moves = {k: new if v == old else v for k, v in _moves(conn).items()}
    moves[old] = new
    conn.execute("CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT NOT NULL)")
    conn.execute("INSERT INTO meta(k, v) VALUES (?, ?) ON CONFLICT(k) DO UPDATE SET v = excluded.v",
                 (_MOVES, json.dumps({k: v for k, v in moves.items() if k != v}, ensure_ascii=False)))


def forget_move(conn, relpath):
    moves = _moves(conn)
    if moves.pop(name_key(relpath), None):
        conn.execute("UPDATE meta SET v = ? WHERE k = ?", (json.dumps(moves, ensure_ascii=False), _MOVES))


def _names_now(old, db):
    now = books(db)
    if now is None:
        return None
    now = {name_key(relpath): name for relpath, name in now.items()}
    moves = {}
    if any(name_key(relpath) not in now for relpath in old) and now:
        try:
            conn = sqlite3.connect(read_only_uri(db), uri=True)
            try:
                moves = _moves(conn)
            finally:
                conn.close()
        except sqlite3.Error:
            return None
    return {relpath: now.get(name_key(relpath)) or now.get(moves.get(name_key(relpath))) for relpath in old}


def renamed_since(old, db):
    now = _names_now(old, db)
    if now is None:
        return None
    return {name: now[relpath] for relpath, name in old.items() if now[relpath] and now[relpath] != name}


def unseen(db):
    now = books(db) or {}
    if not any(_PART_WORD.search(relpath) for relpath in now):
        return {}
    from aobana.indexing import audiobook_indexer, audiobook_input
    held, out = {name.split(chr(92), 1)[0] for name in now.values()}, {}
    for relpath, name in now.items():
        title, volume, _, _ = audiobook_indexer.book_names(relpath)
        title = audiobook_input.without_label(title)
        if not volume and audiobook_input.names_part(title):
            old = audiobook_indexer.book_key(title, volume)
            out[old] = None if old in out else name
    return {old: name for old, name in out.items() if name and old.split(chr(92), 1)[0] not in held}


def settled(old, db):
    now = _names_now(old, db)
    return now is not None and all(now.values())


def renames_path():
    return os.path.join(paths.STORE_DIR, RENAMES_NAME)


def known(strict=False):
    path = renames_path()
    try:
        stat = os.stat(path)
        stamp = (stat.st_mtime_ns, stat.st_size)
    except OSError:
        stamp = None
    if stamp is None:
        return {}
    if stamp == _KNOWN["stamp"]:
        return dict(_KNOWN["names"])
    try:
        try:
            text = paths.read_text(path, encoding="utf-8")
            data = {} if text is None else json.loads(text)
            if not isinstance(data, dict):
                raise ValueError("not an object")
        except ValueError:
            data = paths.repair_store(path)
    except OSError:
        if strict:
            raise
        return {}
    names = {k: v for k, v in data.items() if isinstance(k, str) and isinstance(v, str)} if isinstance(data, dict) else {}
    _KNOWN.update(stamp=stamp, names=names)
    return dict(names)


def current_key(key, names):
    if not isinstance(key, str):
        return key
    if key in names:
        return names[key]
    book, sep, chapter = key.rpartition(chr(92))
    return names[book] + sep + chapter if sep and book in names else key


def titles(names):
    return {old.split(chr(92), 1)[0]: new.split(chr(92), 1)[0] for old, new in names.items()}
