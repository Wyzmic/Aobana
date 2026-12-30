import contextlib
import copy
import errno
import json
import os
import re
import sys
import threading
import time
import unicodedata

from aobana.media import BASE, BESIDE_DBS, CODED, DB_FILE, FOLDER, KIND, ROOT_ENV, SHOWN

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MARKER_PATH = os.path.join(BASE_DIR, "aobana.installed")
PROJECT_DIR = BASE_DIR


def _user_data_dir():
    if os.environ.get("AOBANA_DATA_DIR"):
        return os.environ["AOBANA_DATA_DIR"]
    if sys.platform == "win32":
        root = os.environ.get("LOCALAPPDATA") or os.path.expanduser(r"~\AppData\Local")
        return os.path.join(root, "Aobana")
    if sys.platform == "darwin":
        return os.path.expanduser("~/Library/Application Support/Aobana")
    root = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    return os.path.join(root, "aobana")


INSTALLED = os.path.exists(MARKER_PATH)

DATA_FOLDER = "data"

DB_NAMES = tuple(DB_FILE[m] for m in CODED)
DB_COMPANION_DBS = ("search_cache.db", "analysis.db") + BESIDE_DBS
DB_COMPANIONS = ("filtered.tsv", "analysis.json", "analysis.view.jsonl", "analysis-attempt.json", "estimate.json",
                 "media_cache.json", "media_inner.json.gz", "coverage_cache.json", "outdated_cache.json", "library_summary.json", "library_figures.json", "line_firsts.json", "title_runs.json",
                 "settings_snapshot.json", ".index_run.json", ".index.stop", ".check.stop",
                 "pending-reindex.json", "pending-reindex.json.writer.lock",
                 "pending-reindex.json.bad", "pending-reindex.json.good", "filtered.tsv.epub-pending", ".index-runs", "audio-names-before.json",
                 "history")

COMPANION_FOLDERS = ('choices', 'check', 'cache', 'runs')
_COMPANION_MIGRATION_LOCK = threading.RLock()
_FLAT_COMPANION_ROOTS = set()
_COMPANION_ERRORS = []
_MIGRATION_LOCK_NAME = '.companion-migration.writer.lock'


def companion_link(path):
    from pathlib import Path
    path = Path(path)
    return path.is_symlink() or getattr(path, 'is_junction', lambda: False)()


def companion_folder(name):
    if not isinstance(name, str) or name in ('', '.', '..') or '/' in name or '\\' in name:
        raise ValueError('A companion must be one file name.')
    if name in DB_NAMES or any(name == db + suffix for db in DB_NAMES
                              for suffix in ('-wal', '-shm', '-journal')):
        return ''
    if name.endswith(('.writer.lock', '.phase-history.json')):
        return 'runs'
    if name == '.index-runs' or re.fullmatch(r'\.index_run(?:-[A-Za-z0-9]+)?\.json', name):
        return 'runs'
    if re.fullmatch(r'\.(?:index(?:-[A-Za-z0-9]+)?|check)\.stop', name):
        return 'runs'
    if name in ('filtered.tsv', 'filtered.tsv.epub-pending', 'pending-reindex.json', 'pending-reindex.json.bad', 'pending-reindex.json.good',
                'audio-names-before.json'):
        return 'choices'
    if name == 'history':
        return 'check'
    if name.startswith('analysis.') or name == 'analysis-attempt.json':
        if name in DB_COMPANIONS or any(name == 'analysis.db' + s for s in ('', '-wal', '-shm', '-journal')):
            return 'check'
    if name in DB_COMPANIONS or any(
            name == db + s for db in ('search_cache.db',) + BESIDE_DBS for s in ('', '-wal', '-shm', '-journal')):
        return 'cache'
    raise ValueError('Unknown database companion: ' + name)


def companion(name, db=None):
    root = os.path.dirname(os.path.abspath(db or subs_db()))
    folder = companion_folder(name)
    new = os.path.join(root, folder, name) if folder else os.path.join(root, name)
    old = os.path.join(root, name)
    flat = _FLAT_COMPANION_ROOTS | set(json.loads(os.environ.get('AOBANA_FLAT_COMPANION_ROOTS', '[]')))
    if folder and not os.path.exists(new) and (root in flat or os.path.exists(old)):
        return old
    return new


def companion_writer_lock(db):
    absolute = os.path.abspath(db)
    root, name = os.path.dirname(absolute), os.path.basename(absolute)
    if os.path.basename(root) in COMPANION_FOLDERS and name not in DB_NAMES:
        root = os.path.dirname(root)
    return companion(name + '.writer.lock', os.path.join(root, 'subs.db'))


def writer_lock_paths(db):
    absolute = os.path.abspath(db)
    root, name = os.path.dirname(absolute), os.path.basename(absolute)
    if os.path.basename(root) in COMPANION_FOLDERS and name not in DB_NAMES:
        root = os.path.dirname(root)
    return {absolute + '.writer.lock', os.path.join(root, name + '.writer.lock'),
            os.path.join(root, 'runs', name + '.writer.lock')}


def migrate_companions(db=None):
    from pathlib import Path
    from aobana.indexing.run_control import WriterLease, writer_active
    root = Path(db or subs_db()).absolute().parent
    if not root.exists():
        return []
    with _COMPANION_MIGRATION_LOCK:
        if any(writer_active(root / name) for name in DB_NAMES + DB_COMPANION_DBS + ('filtered.tsv', 'pending-reindex.json')):
            raise RuntimeError('An existing writer prevents companion migration.')
        if companion_link(root / 'runs'):
            raise OSError('Companion directory is a link: runs')
        lease = WriterLease(root / 'subs.db')
        lease.path = str(root / 'runs' / _MIGRATION_LOCK_NAME)
        with lease:
            return _move_companions(db)


def _move_companions(db=None):
    from pathlib import Path
    from aobana.indexing.run_control import writer_active
    root = Path(db or subs_db()).absolute().parent
    with _COMPANION_MIGRATION_LOCK:
        if not root.exists():
            return []
        for name in DB_NAMES + DB_COMPANION_DBS + ('filtered.tsv', 'pending-reindex.json'):
            if writer_active(root / name):
                raise RuntimeError('An existing writer prevents companion migration.')
        targets = []
        conflicts = set()
        for source in sorted(root.iterdir()):
            if beside_db(source.name):
                try:
                    folder = companion_folder(source.name)
                except ValueError:
                    continue
                if folder and (root / folder / source.name).exists():
                    base = next((n for n in DB_COMPANION_DBS if source.name == n or source.name.startswith(n + '-')), source.name)
                    conflicts.add(base)
                    _COMPANION_ERRORS.append(dict(error='companion_conflict', file=source.name, root=str(root)))
        for source in sorted(root.iterdir()):
            if not beside_db(source.name):
                continue
            try:
                folder = companion_folder(source.name)
            except ValueError:
                continue
            if not folder:
                continue
            if any(source.name == name or source.name.startswith(name + '-') for name in conflicts):
                continue
            destination = root / folder / source.name
            if companion_link(source) or companion_link(destination.parent):
                raise OSError('Companion link cannot be migrated: ' + source.name)
            if destination.exists() or destination.is_symlink():
                raise FileExistsError('Both companion locations exist: ' + source.name)
            targets.append((source, destination))
        created, moved = [], []
        try:
            for name in COMPANION_FOLDERS:
                directory = root / name
                if companion_link(directory):
                    raise OSError('Companion directory is a link: ' + name)
                if not directory.exists():
                    directory.mkdir()
                    created.append(directory)
            for source, destination in targets:
                os.rename(source, destination)
                moved.append((source, destination))
        except OSError:
            rollback_failures = []
            for source, destination in reversed(moved):
                try:
                    os.rename(destination, source)
                except OSError:
                    rollback_failures.append(str(destination))
            for directory in reversed(created):
                try:
                    directory.rmdir()
                except OSError:
                    pass
            if rollback_failures:
                raise OSError('Migration recovery required; retained at: ' + ', '.join(rollback_failures))
            raise
        return [str(destination.relative_to(root)) for _, destination in moved]


def start_companions():
    if os.environ.get('AOBANA_RUN_CHILD') == '1':
        return []
    _COMPANION_ERRORS.clear()
    outcomes = []
    roots = dict.fromkeys(os.path.dirname(os.path.abspath(getter()))
                         for getter in (lambda m=m: media_db(m) for m in CODED))
    for root in roots:
        _FLAT_COMPANION_ROOTS.discard(root)
        try:
            moved = migrate_companions(os.path.join(root, 'subs.db'))
            outcomes.append(dict(root=root, moved=moved, skipped=False))
        except (RuntimeError, OSError) as error:
            _FLAT_COMPANION_ROOTS.add(root)
            if isinstance(error, OSError):
                _COMPANION_ERRORS.append(dict(error='companion_migration_failed', root=root, details=str(error)))
            outcomes.append(dict(root=root, moved=[], skipped=True))
    return outcomes


def companion_errors():
    return [dict(error) for error in _COMPANION_ERRORS]


def beside_db(name):
    if name == _MIGRATION_LOCK_NAME:
        return True
    if name in COMPANION_FOLDERS:
        return True
    if re.fullmatch(r'\.index_run-[A-Za-z0-9]+\.json|\.index-[A-Za-z0-9]+\.stop', name):
        return True
    if name in DB_COMPANIONS:
        return True
    if name.endswith('.writer.lock') and name.removesuffix('.writer.lock') in DB_COMPANIONS:
        return True
    return any(name == db + suffix for db in DB_NAMES + DB_COMPANION_DBS
               for suffix in ("", "-wal", "-shm", "-journal", ".writer.lock", ".phase-history.json"))


def _source_store():
    return os.path.join(BASE_DIR, DATA_FOLDER)


STORE_DIR = _user_data_dir() if INSTALLED else (os.environ.get("AOBANA_DATA_DIR") or _source_store())
CONFIG_PATH = os.path.join(STORE_DIR, "config.json")
KEPT_TAB_PATH = os.path.join(STORE_DIR, "kept-tab")
START_PLACE_PATH = os.path.join(STORE_DIR, "start-place")


def read_text(path, encoding="utf-8-sig", tries=20):
    for attempt in range(tries):
        try:
            with open(path, encoding=encoding) as fh:
                return fh.read()
        except FileNotFoundError:
            return None
        except PermissionError as error:
            if attempt == tries - 1:
                raise FileBusy(*error.args) from error
            time.sleep(0.05)


def _read_json(path, repair=False, tries=20):
    try:
        text = read_text(path, tries=tries)
        if text is None:
            return {}
        data = json.loads(text)
        if isinstance(data, dict):
            return data
        if not repair:
            return {}
    except ValueError:
        if not repair:
            return {}
    return repair_store(path)


_SPACE = " " + chr(9) + chr(10) + chr(13)
_REPAIRS = []
_REPAIRED = {}
_REPAIR_LOCK = threading.RLock()


def keep_good(path, text):
    good = f"{path}.good"
    tmp = f"{good}.{os.getpid()}.{threading.get_ident()}.tmp"
    try:
        with open(tmp, "w", encoding="utf-8", newline="") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        # A short hold (an antivirus scan) waited out, as every other save does
        replace_file(tmp, good)
    except OSError:
        _remove_quietly(tmp)


def _skip(s, i):
    while i < len(s) and s[i] in _SPACE:
        i += 1
    return i


def _salvage(s, i, dec):
    opener = s[i:i + 1]
    if opener not in ("{", "["):
        try:
            value, end = dec.raw_decode(s, i)
        except ValueError:
            return None
        return value, end, True
    closer = "}" if opener == "{" else "]"
    out = {} if opener == "{" else []
    i += 1
    while True:
        i = _skip(s, i)
        if s[i:i + 1] == closer:
            return out, i + 1, True
        if opener == "{":
            try:
                key, i = dec.raw_decode(s, i)
            except ValueError:
                return out, i, False
            i = _skip(s, i)
            if not isinstance(key, str) or s[i:i + 1] != ":":
                return out, i, False
            i = _skip(s, i + 1)
        got = _salvage(s, i, dec)
        if got is None or not got[2]:
            # An entry cut short is left out whole: half a record is not one
            return out, i, False
        value, i, _ = got
        if opener == "{":
            out[key] = value
        else:
            out.append(value)
        i = _skip(s, i)
        if s[i:i + 1] == ",":
            i += 1
        elif s[i:i + 1] != closer:
            return out, i, False


def salvage_keys(text):
    dec = json.JSONDecoder()
    s = text.lstrip(chr(0xFEFF) + chr(0) + _SPACE)
    whole, cut = {}, {}
    if not s.startswith("{"):
        return whole, cut
    i = 1
    while True:
        i = _skip(s, i)
        try:
            key, i = dec.raw_decode(s, i)
        except ValueError:
            break
        i = _skip(s, i)
        if not isinstance(key, str) or s[i:i + 1] != ":":
            break
        got = _salvage(s, _skip(s, i + 1), dec)
        if got is None:
            break
        value, i, done = got
        if not done:
            if value:
                cut[key] = value
            break
        whole[key] = value
        i = _skip(s, i)
        if s[i:i + 1] != ",":
            break
        i += 1
    return whole, cut


def salvage_list(text):
    s = text.lstrip(chr(0xFEFF) + chr(0) + _SPACE)
    if not s.startswith("["):
        return []
    got = _salvage(s, 0, json.JSONDecoder())
    return got[0] if got else []


def _good_copy(path):
    try:
        data = json.loads(read_text(f"{path}.good", encoding="utf-8") or "null")
    except (ValueError, OSError):
        return {}
    return data if isinstance(data, dict) else {}


def taken_back(path, text, valid=None):
    whole, cut = salvage_keys(text)
    good = _good_copy(path)
    doc = dict(good)
    doc.update({k: v for k, v in cut.items() if k not in good})
    doc.update(whole)
    for source, candidate in (("text" if whole or set(cut) - set(good) else "good", doc), ("good", good)):
        if candidate and (valid is None or valid(candidate)):
            return candidate, source
    return {}, "none"


def _write_store(path, data):
    tmp = f"{path}.{os.getpid()}.{threading.get_ident()}.repair.tmp"
    try:
        with open(tmp, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        # A short hold waited out, so the repair reaches the disk
        replace_file(tmp, path)
        return True
    except OSError:
        _remove_quietly(tmp)
        return False


def _identity(path):
    try:
        st = os.stat(path)
    except OSError:
        return None
    return (st.st_ino, st.st_size, st.st_mtime_ns)


def repair_store(path, valid=None, indent=2):
    with _REPAIR_LOCK:
        # The identity before the read: a save that lands after it is never written over
        ident = _identity(path)
        try:
            with open(path, "rb") as fh:
                raw = fh.read()
        except FileNotFoundError:
            return {}
        except PermissionError as error:
            raise FileBusy(*error.args) from error
        text = raw.decode("utf-8", errors="replace")
        try:
            # Taken back by another thread or process since the caller's read
            now = json.loads(text)
            if isinstance(now, dict) and (valid is None or valid(now)):
                return now
        except ValueError:
            pass
        doc, source = taken_back(path, text, valid)
        if ident is not None and _REPAIRED.get(path) == ident:
            return doc
        kept = _write_store(f"{path}.bad", raw)
        # Not over a save made since the read above. Nothing the store can use: the file goes, its
        # bytes in the .bad, so the next read finds none rather than the same damage again.
        # No .bad, no write: the damaged file is then the only copy of its bytes
        written = False
        if kept and _identity(path) == ident:
            if valid is None or valid(doc):
                written = _write_store(path, json.dumps(doc, ensure_ascii=False, indent=indent).encode("utf-8"))
            elif kept:
                try:
                    os.remove(path)
                    written = True
                except OSError:
                    pass
        _REPAIRED[path] = None if written else ident
        _said_repaired(path, f"{path}.bad" if kept else "", source)
        return doc


def _said_repaired(path, bad, source):
    entry = {"file": os.path.abspath(path), "bad": os.path.abspath(bad) if bad else "", "source": source}
    if os.environ.get("AOBANA_RUN_CHILD") == "1":
        # A run's child tells the server, which shows the notice
        from aobana.utils import emit
        emit("repaired", f"REPAIRED {entry['file']}: taken back from {source}", **entry)
        return
    _REPAIRS.append(entry)
    del _REPAIRS[:-10]


def take_repairs():
    with _REPAIR_LOCK:
        out = list(_REPAIRS)
        _REPAIRS.clear()
    return out


MEDIA_NAMES = tuple(FOLDER[m] for m in CODED)


def make_source_folders():
    if INSTALLED:
        return
    root = _default_media_root()
    cfg = load_config()
    try:
        entries = set(os.listdir(root)) if os.path.isdir(root) else set()
        if entries <= set(MEDIA_NAMES):
            for i, (key, env) in enumerate((("subs_dir", "SUBS_ROOT_DIR"), ("books_dir", "EPUB_ROOT_DIR"))):
                new = os.path.join(root, MEDIA_NAMES[i])
                named = cfg.get(key + 's')
                if os.environ.get(env):
                    continue
                if key + 's' in cfg and (not named or not same_roots(named, new)):
                    continue
                os.makedirs(new, exist_ok=True)
    except OSError:
        pass


_CONFIG_MEMO = None
_CONFIG_COLD = [True]


def _config_identity():
    out = []
    for path in ((CONFIG_PATH, MARKER_PATH) if INSTALLED else (CONFIG_PATH,)):
        try:
            st = os.stat(path)
            out.append((path, st.st_ino, st.st_size, st.st_mtime_ns))
        except OSError:
            out.append((path, None, None, None))
    return tuple(out)


def load_config(strict=False):
    global _CONFIG_MEMO
    memo, key = _CONFIG_MEMO, _config_identity()
    if memo is not None and memo[0] == key:
        return copy.deepcopy(memo[1])
    try:
        cfg = _load_config()
    except OSError:
        if strict:
            raise
        if memo is not None:
            return copy.deepcopy(memo[1])
        child = os.environ.get("AOBANA_RUN_CHILD") == "1"
        if not child and not _CONFIG_COLD[0]:
            return {}
        _CONFIG_COLD[0] = False
        # A process takes its port, folders and databases at import (app.PORT, epub_indexer's
        # EPUB_ROOT_DIR and DB_PATH): {} there means the defaults for the whole run. A child fails
        # instead; the server waits once, then runs on {} and reads the file again at its next call.
        try:
            cfg = _load_config(tries=200)
        except OSError:
            if child:
                raise
            return {}
    _CONFIG_MEMO = (key, copy.deepcopy(cfg))
    return cfg


def _load_config(tries=20):
    cfg = _read_json(CONFIG_PATH, repair=True, tries=tries)
    if not INSTALLED:
        return cfg
    seed = _read_json(MARKER_PATH, tries=tries)
    stamp = seed.get("installed_at")
    new_install = stamp is not None and cfg.get("installed_at") != stamp
    if not new_install:
        return cfg
    before = dict(cfg)
    if "subs_dir" in seed or "books_dir" in seed:
        cfg.update(subs_dirs=root_list(seed.get('subs_dir')), books_dirs=root_list(seed.get('books_dir')))
        cfg.pop('subs_dir', None)
        cfg.pop('books_dir', None)
    if "manga_dir" in seed:
        cfg['manga_dirs'] = root_list(seed.get('manga_dir'))
        cfg.pop('manga_dir', None)
    if isinstance(seed.get("port"), int):
        cfg["port"] = seed["port"]
    if "db_dir" in seed:
        if seed["db_dir"]:
            cfg["db_dir"] = seed["db_dir"]
        else:
            cfg.pop("db_dir", None)
    cfg["installed_at"] = stamp
    try:
        for folder in (folder for kind in ('subs', 'books', 'manga')
                       for folder in root_list(cfg.get(MEDIA_DIR_LIST_KEYS[kind], cfg.get(MEDIA_DIR_KEYS[kind])))):
            if folder:
                os.makedirs(folder, exist_ok=True)
        if cfg.get("db_dir"):
            os.makedirs(cfg["db_dir"], exist_ok=True)
        if cfg != before:
            with _CONFIG_LOCK:
                now = _read_json(CONFIG_PATH, repair=True)
                if now.get("installed_at") != stamp:
                    now.update({k: v for k, v in cfg.items() if k not in before or before[k] != v})
                    for k in before.keys() - cfg.keys():
                        now.pop(k, None)
                    save_config(now)
                cfg = now
    except OSError:
        pass
    return cfg


MEDIA_KINDS = tuple(KIND[m] for m in CODED)
MEDIA_DIR_KEYS = {KIND[m]: KIND[m] + "_dir" for m in CODED}
MEDIA_DIR_LIST_KEYS = {kind: key + 's' for kind, key in MEDIA_DIR_KEYS.items()}


def media_enabled(kind, cfg=None):
    cfg = load_config() if cfg is None else cfg
    media = cfg.get("media")
    if isinstance(media, dict) and kind in media:
        return bool(media[kind])
    if kind == "custom":
        return False
    if kind == "audio":
        # On once a folder was named for it: no copy from before it has one, and its default
        # folder is made by nobody
        return bool(cfg.get("audio_dirs") or cfg.get("audio_dir") or os.environ.get("AUDIO_ROOT_DIR"))
    if kind == "manga":
        if "manga_dirs" in cfg or "manga_dir" in cfg or os.environ.get("MANGA_ROOT_DIR"):
            return bool(manga_dir())
        return os.path.isdir(_source_media(2))
    folder = {"subs": subs_dir, "books": books_dir}.get(kind)
    return bool(folder and folder())


def media_state():
    cfg = load_config()
    return {k: media_enabled(k, cfg) for k in MEDIA_KINDS}


def setup_needed():
    if not INSTALLED:
        return False
    cfg = load_config()
    return "media" not in cfg and not any(k in cfg for k in (*MEDIA_DIR_KEYS.values(), *MEDIA_DIR_LIST_KEYS.values()))


def default_media_folder(kind):
    return _source_media(MEDIA_KINDS.index(kind))


_CONFIG_LOCK = threading.RLock()


def update_config(fn):
    with _CONFIG_LOCK:
        cfg = load_config(strict=True)
        err = fn(cfg)
        if err is None:
            save_config(cfg)
        return err


def save_config(cfg):
    with _CONFIG_LOCK:
        _save_config(cfg)


def _save_config(cfg):
    global _CONFIG_MEMO
    _CONFIG_MEMO = None
    os.makedirs(STORE_DIR, exist_ok=True)
    tmp = f"{CONFIG_PATH}.{os.getpid()}.{threading.get_ident()}.tmp"
    text = json.dumps(cfg, ensure_ascii=False, indent=2)
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(text)
            # On disk before the replace: a power cut can leave a file written moments before as zeros,
            # and a config that cannot be read is taken back only as far as it reads.
            fh.flush()
            os.fsync(fh.fileno())
    except BaseException:
        # A full disk: the old file stays, and no part of the new one is left beside it.
        _remove_quietly(tmp)
        raise
    # On Windows the replace fails while another thread has config.json open for its read
    # (load_config runs on every call): replace_file waits that read out.
    replace_file(tmp, CONFIG_PATH)
    keep_good(CONFIG_PATH, text)


def _remove_quietly(path):
    try:
        os.remove(path)
    except OSError:
        pass


class FileBusy(PermissionError):
    pass


# For other modules' writers: a temp file a failed save left is removed
discard = _remove_quietly


def replace_file(tmp, path, tries=20):
    for attempt in range(tries):
        try:
            os.replace(tmp, path)
            return
        except PermissionError as error:
            if attempt == tries - 1:
                try:
                    os.remove(tmp)
                except OSError:
                    pass
                raise FileBusy(*error.args) from error
            time.sleep(0.05)


def _documents_dir():
    if sys.platform == "win32":
        try:
            import ctypes
            buf = ctypes.create_unicode_buffer(260)
            if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf) == 0 and buf.value:
                return buf.value
        except Exception:
            pass
    home = os.path.expanduser("~")
    documents = os.path.join(home, "Documents")
    if sys.platform.startswith("linux") and not os.path.isdir(os.path.join(documents, "Aobana")):
        return _desktop_documents(home) or documents
    return documents


def _desktop_documents(home):
    config = os.environ.get("XDG_CONFIG_HOME") or os.path.join(home, ".config")
    try:
        with open(os.path.join(config, "user-dirs.dirs"), encoding="utf-8") as handle:
            lines = handle.read().splitlines()
    except (OSError, UnicodeDecodeError):
        return None
    for line in lines:
        key, sep, value = line.strip().partition("=")
        if key != "XDG_DOCUMENTS_DIR" or not sep:
            continue
        value = value.strip().strip('"')
        if value.startswith("$HOME"):
            value = home + value[len("$HOME"):]
        elif not value.startswith("/"):
            return None
        folder = os.path.normpath(value)
        if folder != os.path.normpath(home) and os.path.isdir(folder):
            return folder
        return None
    return None


def _default_media_root():
    if INSTALLED:
        return os.path.join(_documents_dir(), "Aobana")
    return os.path.join(BASE_DIR, "content")


def subs_dir():
    return next(iter(media_roots('subs')), None)


def books_dir():
    return next(iter(media_roots('epub')), None)


def manga_dir():
    return next(iter(media_roots('manga')), None)


def media_roots(media):
    # A medium's code or its kind ('books' for 'epub'): an added medium may name its kind otherwise too
    if media not in KIND:
        media = next((m for m in CODED if KIND[m] == media), media)
    kind, i, env = KIND[media], CODED.index(media), ROOT_ENV[media]
    if os.environ.get(env):
        # Audiobooks keep their subtitles and their audio in two folders as often as in one; an empty
        # part (a trailing or doubled separator) is no folder: '' would be the working directory
        return [f for f in os.environ[env].split(os.pathsep) if f] if media == 'audio' else [os.environ[env]]
    cfg = load_config()
    key = MEDIA_DIR_LIST_KEYS[kind]
    if key in cfg:
        value = cfg[key]
        return [folder for folder in value if isinstance(folder, str) and folder] if isinstance(value, list) else []
    old = MEDIA_DIR_KEYS[kind]
    if old in cfg:
        return [cfg[old]] if cfg[old] else []
    default = _source_media(i)
    if media == 'subs' and not INSTALLED and not os.path.exists(default) and _shows_at_top(_default_media_root()):
        default = _default_media_root()
    return [default]


def _shows_at_top(root):
    if not os.path.isdir(root):
        return False
    return not any(os.path.isdir(os.path.join(root, name)) for name in MEDIA_NAMES if name != FOLDER['subs'])


def root_list(value):
    return list(value) if isinstance(value, (list, tuple)) else [value] if value else []


def roots_value(media):
    roots = media_roots(media)
    return roots[0] if len(roots) == 1 else roots or None


def same_roots(left, right):
    normalize = lambda value: [os.path.normcase(os.path.realpath(root)) for root in root_list(value)]
    return normalize(left) == normalize(right)


def folder_key(path):
    return os.path.normcase(os.path.realpath(path))


def folders_overlap(a, b):
    a, b = folder_key(a), folder_key(b)
    try:
        if os.path.commonpath((a, b)) in (a, b):
            return True
    except ValueError:
        pass
    return _holds(a, b) or _holds(b, a)


def _holds(outer, inner):
    while True:
        try:
            if os.path.samefile(outer, inner):
                return True
        except OSError:
            pass
        parent = os.path.dirname(inner)
        if parent == inner:
            return False
        inner = parent


def set_roots(kind, cfg):
    env = {KIND[m]: ROOT_ENV[m] for m in CODED}[kind]
    if os.environ.get(env):
        return [f for f in os.environ[env].split(os.pathsep) if f] if kind == 'audio' else [os.environ[env]]
    if MEDIA_DIR_LIST_KEYS[kind] in cfg:
        value = cfg[MEDIA_DIR_LIST_KEYS[kind]]
        return [folder for folder in value if isinstance(folder, str) and folder] if isinstance(value, list) else []
    if cfg.get(MEDIA_DIR_KEYS[kind]):
        return [cfg[MEDIA_DIR_KEYS[kind]]]
    return media_roots(kind) if media_enabled(kind, cfg) else []


def inside_root(path, root):
    try:
        return os.path.commonpath((os.path.realpath(root), os.path.realpath(path))) == os.path.realpath(root)
    except ValueError:
        return False


def resolve_media_path(media, relative, roots=None, file_only=True):
    from aobana.utils import name_key
    parts = name_key(relative).split('/')
    if any(part in ('', '.', '..') for part in parts) or os.path.isabs(relative):
        return None
    for root in media_roots(media) if roots is None else root_list(roots):
        base = os.path.realpath(root)
        target = os.path.realpath(os.path.join(base, *parts))
        inside = inside_root(target, base)
        if inside and (os.path.isfile(target) if file_only else os.path.exists(target)):
            return target
        if media == 'subs' and len(parts) == 2:
            # A loose subtitle is checked at its own path, as written and in another Unicode spelling
            from aobana.utils import sub_relpath
            for spelled in (os.path.join(base, parts[-1]), _nfc_spelling(base, [parts[-1]])):
                if not spelled:
                    continue
                loose = os.path.realpath(spelled)
                if inside_root(loose, base) and os.path.isfile(loose) and \
                        name_key(sub_relpath(spelled, base)) == name_key(relative):
                    return loose
        target = _nfc_spelling(base, parts)
        if target and inside_root(target, base) and (os.path.isfile(target) if file_only else os.path.exists(target)):
            return target
        # A `\` read as a separator above (an index carried from Windows) finds nothing: on a Mac or Linux it may
        # be a letter of the name itself, so the name as written is tried last
        if os.sep == '/' and '\\' in relative:
            literal = relative.split('/')
            for target in (os.path.realpath(os.path.join(base, *literal)), _nfc_spelling(base, literal)):
                if target and inside_root(target, base) and (os.path.isfile(target) if file_only else os.path.exists(target)):
                    return target
    return None


def _ignores_case(folder, names):
    for path in [folder] + [os.path.join(folder, name) for name in names[:200]]:
        head, tail = os.path.split(path.rstrip(os.sep))
        if tail and tail.swapcase() != tail:
            try:
                return os.path.samefile(path, os.path.join(head, tail.swapcase()))
            except OSError:
                return False
    return False


def _nfc_spelling(base, parts):
    current = base
    for part in parts:
        exact = os.path.join(current, part)
        if os.path.lexists(exact):
            current = exact
            continue
        want = unicodedata.normalize("NFC", part)
        try:
            names = [entry.name for entry in os.scandir(current)]
        except OSError:
            return None
        found = [name for name in names if unicodedata.normalize("NFC", name) == want]
        if not found and _ignores_case(current, names):
            # A volume that finds a name by another case (a Mac's, Windows') finds this one too
            want = want.casefold()
            found = [name for name in names if unicodedata.normalize("NFC", name).casefold() == want]
        if len(found) != 1:
            return None
        current = os.path.join(current, found[0])
    return os.path.realpath(current)


def index_roots(media, first, roots=None):
    roots = media_roots(media) if roots is None else roots
    return roots if (roots[0] if roots else None) == first else root_list(first)


def custom_dir():
    return next(iter(media_roots('custom')), None)


def _source_media(i):
    return os.path.join(_default_media_root(), MEDIA_NAMES[i])


def server_port():
    for value in (os.environ.get("AOBANA_PORT"), load_config().get("port")):
        try:
            if value not in (None, ""):
                return int(value)
        except (TypeError, ValueError):
            pass
    return 5005 if sys.platform == "darwin" else 5000


def debug_mode():
    env = os.environ.get("AOBANA_DEBUG")
    if env is not None:
        return env == "1"
    return load_config().get("debug") is True


def custom_trim():
    return load_config().get("custom_trim", True) is not False


def custom_ruby():
    return load_config().get("custom_ruby", True) is not False


def console_shown(cfg=None):
    return (load_config() if cfg is None else cfg).get("console") == "shown"


PHONE_BROWSERS = ("firefox", "edge")


def phone_browser(cfg=None):
    saved = (load_config() if cfg is None else cfg).get("phone_browser")
    return saved if saved in PHONE_BROWSERS else "none"


def search_audio_only(cfg=None):
    if cfg is None and os.environ.get("AOBANA_VERIFY") == "1":
        return False
    return (load_config() if cfg is None else cfg).get("search_audio_only") is True


def search_own_words(cfg=None):
    if cfg is None and os.environ.get("AOBANA_VERIFY") == "1":
        return True
    return (load_config() if cfg is None else cfg).get("search_own_words") is not False


LINE_PAUSE_KINDS = ("audio",)
LINE_PAUSE_S = (0.0, 10.0, 0.5)


def line_pause(cfg=None):
    saved = (load_config() if cfg is None else cfg).get("line_pause")
    saved = saved if isinstance(saved, dict) else {}
    low, high, start = LINE_PAUSE_S
    out = {}
    for kind in LINE_PAUSE_KINDS:
        item = saved.get(kind) if isinstance(saved.get(kind), dict) else {}
        s = item.get("s")
        fits = isinstance(s, (int, float)) and not isinstance(s, bool) and low <= s <= high
        out[kind] = {"mode": "custom" if item.get("mode") == "custom" else "default",
                     "s": round(float(s), 1) if fits else start}
    return out


# 検索の表記ゆれ's four switches (kanji_forms.SWITCHES)
SEARCH_FORM_SWITCHES = ("old_forms", "same_word", "hiragana", "katakana")


def search_forms(cfg=None):
    stored = {} if cfg is None and os.environ.get("AOBANA_VERIFY") == "1" else \
        (load_config() if cfg is None else cfg).get("search_forms")
    custom = isinstance(stored, dict) and stored.get("mode") == "custom"
    out = {"mode": "custom" if custom else "standard"}
    for key in SEARCH_FORM_SWITCHES:
        out[key] = not custom or stored.get(key) is not False
    return out


def search_turns(cfg=None):
    stored = {} if cfg is None and os.environ.get("AOBANA_VERIFY") == "1" else \
        (load_config() if cfg is None else cfg).get("search_turns")
    mode = stored.get("mode") if isinstance(stored, dict) else None
    custom = mode == "custom"
    out = {"mode": mode if mode in ("off", "custom") else "standard"}
    for key in SHOWN:
        out[key] = not custom or stored.get(key) is not False
    return out


def known_kana(cfg=None):
    return (load_config() if cfg is None else cfg).get("known_kana") is not False


def known_kana_single(cfg=None):
    return (load_config() if cfg is None else cfg).get("known_kana_single") is True


def silence_scan(cfg=None):
    return (load_config() if cfg is None else cfg).get("silence_scan") is not False


def own_ffmpeg():
    exe = os.path.join(BASE_DIR, "ffmpeg", "ffmpeg.exe" if os.name == "nt" else "ffmpeg")
    return exe if os.path.isfile(exe) else None


_FFMPEG_RUNS = {}


def _ffmpeg_runs(exe):
    if exe not in _FFMPEG_RUNS:
        import subprocess
        try:
            _FFMPEG_RUNS[exe] = subprocess.run(
                [exe, "-version"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).returncode == 0
        except subprocess.TimeoutExpired:
            # Slow (a virus scan, a cold disk) is not broken
            _FFMPEG_RUNS[exe] = True
        except OSError:
            _FFMPEG_RUNS[exe] = False
    return _FFMPEG_RUNS[exe]


def ffmpeg_path(cfg=None):
    import shutil
    saved = (load_config() if cfg is None else cfg).get("ffmpeg_path")
    if isinstance(saved, str) and saved and os.path.isfile(saved):
        return saved
    own = own_ffmpeg()
    return own if own and _ffmpeg_runs(own) else shutil.which("ffmpeg")


def ffmpeg_there():
    own = own_ffmpeg()
    return bool(own and _FFMPEG_RUNS.get(own, True)) or ffmpeg_path() is not None


SUBTITLE_TAG_MODES = ("hide", "label", "line")


def subtitle_tag_mode(cfg=None):
    saved = (load_config() if cfg is None else cfg).get("subtitle_tags")
    if saved is False:
        return "hide"
    return saved if saved in SUBTITLE_TAG_MODES else "label"


def subtitle_tags(cfg=None):
    return subtitle_tag_mode(cfg) != "hide"


def usable_cpus():
    if hasattr(os, "process_cpu_count"):
        return os.process_cpu_count() or 1
    if hasattr(os, "sched_getaffinity"):
        return len(os.sched_getaffinity(0)) or 1
    return os.cpu_count() or 1


def on_phone():
    return os.environ.get("AOBANA_TERMUX") == "1" or bool(os.environ.get("TERMUX_VERSION"))


def recommended_workers():
    return usable_cpus() if on_phone() else max(1, usable_cpus() // 2)


def recommended_search_workers():
    if on_phone():
        return max(1, round(usable_cpus() * 3 / 4))
    return recommended_workers()


def search_workers():
    value = load_config().get("search_workers")
    if type(value) is int and 1 <= value <= usable_cpus():
        return value
    return recommended_search_workers()


def search_worker_delay(reading=False):
    return 0 if reading else 5


def index_workers():
    for value in (os.environ.get("AOBANA_INDEX_WORKERS"), load_config().get("index_workers")):
        try:
            if value not in (None, ""):
                return min(usable_cpus(), max(1, int(value)))
        except (TypeError, ValueError):
            pass
    return recommended_workers()


def _windows_drive_can_go(path):
    import ctypes
    from ctypes import wintypes
    drive = os.path.splitdrive(os.path.realpath(path))[0].removeprefix("\\\\?\\")
    if len(drive) != 2:
        return drive.startswith("\\\\") or drive.upper().startswith("UNC")
    kernel = ctypes.WinDLL("kernel32")
    if kernel.GetDriveTypeW(drive + "\\") in (2, 4):
        return True
    kernel.CreateFileW.restype = wintypes.HANDLE
    # No access asked for: the drive's description needs none, so no administrator either
    handle = kernel.CreateFileW("\\\\.\\" + drive, 0, 3, None, 3, 0, None)
    if handle in (None, wintypes.HANDLE(-1).value):
        return False
    try:
        query, out, got = (ctypes.c_ulong * 3)(), (ctypes.c_ulong * 256)(), wintypes.DWORD()
        # IOCTL_STORAGE_QUERY_PROPERTY; the eighth number of its STORAGE_DEVICE_DESCRIPTOR is the bus
        ok = kernel.DeviceIoControl(wintypes.HANDLE(handle), 0x2D1400, query, 12, out, 1024, ctypes.byref(got), None)
        return bool(ok) and got.value >= 32 and out[7] in (4, 7, 12, 13)
    finally:
        kernel.CloseHandle(wintypes.HANDLE(handle))


def on_removable_drive(path):
    if sys.platform == "win32":
        try:
            return _windows_drive_can_go(path)
        except (OSError, AttributeError, ValueError):
            return False
    roots = {"darwin": ("/Volumes/",), "linux": ("/media/", "/run/media/", "/mnt/")}.get(sys.platform, ())
    return bool(roots) and os.path.realpath(path).startswith(roots)


def db_dir_missing():
    folder = db_dir()
    if os.environ.get("SUBS_DB_PATH") or os.path.isdir(folder):
        return None
    own = os.path.join(STORE_DIR, DB_FOLDER)
    return None if os.path.normcase(os.path.abspath(folder)) == os.path.normcase(os.path.abspath(own)) else folder


def make_dirs(folder):
    if os.path.isdir(folder):
        return
    away = db_dir_missing()
    if away:
        root, inside = (os.path.normcase(os.path.abspath(p)) for p in (away, folder))
        if inside == root or inside.startswith(root.rstrip(os.sep) + os.sep):
            raise FileNotFoundError(errno.ENOENT, "The databases folder is not there", away)
    os.makedirs(folder, exist_ok=True)


def db_dir():
    return load_config().get("db_dir") or default_db_dir()


DB_FOLDER = "db"


def default_db_dir():
    if INSTALLED:
        chosen = _read_json(MARKER_PATH).get("db_dir")
        if isinstance(chosen, str) and chosen.strip():
            return chosen
    return os.path.join(STORE_DIR, DB_FOLDER)


def subs_db():
    return os.environ.get("SUBS_DB_PATH") or os.path.join(db_dir(), "subs.db")


def epub_db():
    return os.environ.get("EPUB_DB_PATH") or os.path.join(db_dir(), "epub.db")


def manga_db():
    return os.environ.get("MANGA_DB_PATH") or os.path.join(db_dir(), "manga.db")


def custom_db():
    return os.environ.get("CUSTOM_DB_PATH") or os.path.join(db_dir(), "custom.db")


def audio_db():
    return os.environ.get("AUDIO_DB_PATH") or os.path.join(db_dir(), "audio.db")


def media_db(media):
    if media in BASE:
        return globals()[f"{media}_db"]()
    return os.environ.get(f"{media.upper()}_DB_PATH") or os.path.join(db_dir(), DB_FILE[media])


# The first 16 bytes of every SQLite database file.
SQLITE_HEADER = b"SQLite format 3" + bytes(1)


def database_header(path):
    try:
        with open(path, "rb") as handle:
            return handle.read(len(SQLITE_HEADER))
    except OSError:
        return None


def is_database(path):
    import sqlite3
    from aobana.utils import read_only_uri
    try:
        if not _holds_header(path):
            return False
        conn = sqlite3.connect(read_only_uri(path), uri=True, timeout=0)
    except (OSError, sqlite3.Error):
        return False
    try:
        return _header_reads(conn)
    finally:
        conn.close()


def _holds_header(path):
    return os.path.isfile(path) and os.path.getsize(path) >= len(SQLITE_HEADER)


def _header_reads(conn):
    import sqlite3
    try:
        conn.execute("PRAGMA schema_version").fetchone()
        return True
    except sqlite3.OperationalError as e:
        # locked by an index run's write: a database all the same, as open_index takes it
        return "locked" in str(e) or "busy" in str(e)
    except sqlite3.DatabaseError:
        return False


def open_database(path, **connect):
    import sqlite3
    from aobana.utils import read_only_uri
    try:
        if not _holds_header(path):
            return None
        conn = sqlite3.connect(read_only_uri(path), uri=True, **connect)
    except (OSError, sqlite3.Error):
        return None
    wait = conn.execute("PRAGMA busy_timeout").fetchone()[0]
    conn.execute("PRAGMA busy_timeout = 0")
    there = _header_reads(conn)
    conn.execute(f"PRAGMA busy_timeout = {int(wait)}")
    if there:
        return conn
    conn.close()
    return None


def open_index(path, table, **connect):
    import sqlite3
    from aobana.utils import read_only_uri
    # One connection and one statement: every request opens every database
    try:
        if not _holds_header(path):
            return None
        conn = sqlite3.connect(read_only_uri(path), uri=True, **connect)
    except (OSError, sqlite3.Error):
        return None
    wait = conn.execute("PRAGMA busy_timeout").fetchone()[0]
    conn.execute("PRAGMA busy_timeout = 0")
    try:
        found = conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)).fetchone()
    except sqlite3.OperationalError:
        # locked by an index run: an index all the same, and the query after says busy
        found = _header_reads(conn)
    except sqlite3.DatabaseError:
        found = None
    finally:
        conn.execute(f"PRAGMA busy_timeout = {int(wait)}")
    if found:
        return conn
    conn.close()
    return None


@contextlib.contextmanager
def one_read(conn):
    mine = not conn.in_transaction
    if mine:
        conn.execute("BEGIN")
    try:
        yield conn
    finally:
        if mine and conn.in_transaction:
            conn.rollback()


def audio_dir():
    return next(iter(media_roots('audio')), None)


# Audiobooks have two kinds of folder. media_roots('audio') are the subtitles folders: their
# subtitles are read, and the audio inside them is found without a second folder. These are the
# audio folders: only audio is read from them, a subtitle there is not
AUDIO_MEDIA_DIRS = "audio_media_dirs"


def audio_media_roots(cfg=None):
    if os.environ.get("AUDIO_MEDIA_DIR") is not None:
        return [folder for folder in os.environ["AUDIO_MEDIA_DIR"].split(os.pathsep) if folder]
    value = (load_config() if cfg is None else cfg).get(AUDIO_MEDIA_DIRS)
    return [folder for folder in value if isinstance(folder, str) and folder] if isinstance(value, list) else []


def audio_media_dir():
    return next(iter(audio_media_roots()), None)


def audio_roots_all():
    out = []
    for root in media_roots('audio') + audio_media_roots():
        if root not in out:
            out.append(root)
    return out


def filtered_list():
    return companion('filtered.tsv')


def logs_dir():
    return os.path.join(STORE_DIR, "logs")


def known_words_dir():
    return os.path.join(STORE_DIR, "known-words")


def backups_dir(*parts):
    return os.path.join(STORE_DIR, "backups", *parts)


def moves_dir(*parts):
    return os.path.join(STORE_DIR, "moves", *parts)


def exports_dir():
    if os.environ.get("AOBANA_DATA_DIR"):
        return os.path.join(STORE_DIR, "exports")
    if INSTALLED:
        return os.path.join(_documents_dir(), "Aobana", "Exports")
    if os.environ.get("AOBANA_TERMUX") == "1" or os.environ.get("TERMUX_VERSION"):
        return os.path.join(BASE_DIR, "exports")
    return os.path.join(STORE_DIR, "exports")


def data_file(*parts):
    return os.path.join(BASE_DIR, "data", *parts)


RUBY_TABLES_PATH = data_file("ruby", "ruby.tsv")

KANJI_READINGS_PATH = data_file("ruby", "kanji_readings.tsv")
