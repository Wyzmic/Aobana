import ctypes
import errno
import functools
import gc
import json
import os
import shutil
import sqlite3
import struct
import sys
import threading
import time
import tracemalloc
import uuid
from pathlib import Path

CURRENT = None
KEEP_RUNS = 3

class Stopped(Exception):
    pass

def check_stop():
    from aobana.utils import stop_requested
    if stop_requested():
        if CURRENT and CURRENT.phase != 'rollback':
            CURRENT.publish(phase='rollback', phase_done=0, phase_total=0)
        raise Stopped()

class WriterLease:
    def __init__(self, db):
        from aobana import paths
        self.path = paths.companion_writer_lock(db)
        self.aliases = paths.writer_lock_paths(db)
        self.fh = None

    def __enter__(self):
        if any(name != self.path and _lock_active(name) for name in self.aliases):
            raise RuntimeError('Another index writer owns this database.')
        from aobana import paths
        paths.make_dirs(Path(self.path).parent)
        made = not os.path.exists(self.path)
        self.fh = open(self.path, 'a+b')
        try:
            if os.path.getsize(self.path) == 0:
                self.fh.write(b'0')
                self.fh.flush()
            self.fh.seek(0)
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(self.fh.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                _posix_lock(self.fh, True)
        except OSError as error:
            self.fh.close()
            if os.name != 'nt' and error.errno not in _HELD:
                # No lock can be held here, so none is: say why, and leave no lock file behind
                # (ENOLCK on a network folder read as another writer for good)
                if made:
                    try:
                        os.remove(self.path)
                    except OSError:
                        pass
                raise RuntimeError(f'This folder cannot lock files ({error.strerror or error}), '
                                   'so Index library cannot run here.') from None
            raise RuntimeError('Another index writer owns this database.') from None
        return self

    def __exit__(self, *args):
        self.fh.close()

def writer_active(db):
    from aobana import paths
    names = paths.writer_lock_paths(db)
    return any(_lock_active(name) for name in names)


_NO_FLOCK = {getattr(errno, name) for name in ('ENOSYS', 'EOPNOTSUPP', 'ENOTSUP') if hasattr(errno, name)}
# The errors of a lock another process holds; any other means this file system cannot lock at all
_HELD = {getattr(errno, name) for name in ('EAGAIN', 'EWOULDBLOCK', 'EACCES') if hasattr(errno, name)}
# struct flock as Linux lays it out (macOS orders its fields differently)
_OFD_LAYOUT = sys.platform.startswith(('linux', 'android'))
# Linux's F_OFD_SETLK, the same on every architecture; python-build-standalone's fcntl lacks the name
_F_OFD_SETLK = 37

def _posix_lock(fh, exclusive):
    import fcntl
    try:
        fcntl.flock(fh, (fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH) | fcntl.LOCK_NB)
    except OSError as error:
        if error.errno not in _NO_FLOCK or not _OFD_LAYOUT:
            raise
        kind = fcntl.F_WRLCK if exclusive else fcntl.F_RDLCK
        fcntl.fcntl(fh.fileno(), getattr(fcntl, 'F_OFD_SETLK', _F_OFD_SETLK),
                    struct.pack('hhqqi4x', kind, 0, 0, 0, 0))

def _lock_active(name):
    try:
        fh = open(name, 'rb')
    except OSError:
        return False
    try:
        if os.name == 'nt':
            import msvcrt
            try:
                msvcrt.locking(fh.fileno(),msvcrt.LK_NBRLCK,1)
            except OSError:
                return True
            msvcrt.locking(fh.fileno(),msvcrt.LK_UNLCK,1)
        else:
            try:
                _posix_lock(fh, False)
            except OSError as error:
                return error.errno in _HELD
        return False
    finally:
        fh.close()

def process_identity(pid):
    if os.name == 'nt':
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.OpenProcess.restype = ctypes.c_void_p
        kernel.CloseHandle.argtypes = [ctypes.c_void_p]
        kernel.GetProcessTimes.argtypes = [ctypes.c_void_p] + [ctypes.c_void_p] * 4
        kernel.GetExitCodeProcess.argtypes = [ctypes.c_void_p,ctypes.c_void_p]
        handle = kernel.OpenProcess(0x1000, False, pid)
        if not handle:
            return None
        values = [ctypes.c_ulonglong() for _ in range(4)]
        try:
            exit_code = ctypes.c_ulong()
            if not kernel.GetExitCodeProcess(handle,ctypes.byref(exit_code)) or exit_code.value != 259:
                return None
            if kernel.GetProcessTimes(handle, *(ctypes.byref(v) for v in values)):
                return str(values[0].value)
        finally:
            kernel.CloseHandle(handle)
    else:
        if sys.platform == 'darwin':
            class BSDInfo(ctypes.Structure):
                _fields_ = [('ids',ctypes.c_uint32*12),('comm',ctypes.c_char*16),
                            ('name',ctypes.c_char*32),('details',ctypes.c_uint32*6),
                            ('start_sec',ctypes.c_uint64),('start_usec',ctypes.c_uint64)]
            value = _darwin_info(pid,3,BSDInfo)
            return f'{value.start_sec}:{value.start_usec}' if value else None
        try:
            return Path(f'/proc/{pid}/stat').read_text().rsplit(')', 1)[1].split()[19]
        except OSError:
            return None

def _darwin_info(pid,flavor,structure):
    try:
        lib = ctypes.CDLL('/usr/lib/libproc.dylib')
        lib.proc_pidinfo.argtypes = [ctypes.c_int,ctypes.c_int,ctypes.c_uint64,ctypes.c_void_p,ctypes.c_int]
        value = structure()
        size = ctypes.sizeof(value)
        if lib.proc_pidinfo(pid,flavor,0,ctypes.byref(value),size) == size:
            return value
    except OSError:
        pass
    return None

def memory():
    if os.name == 'nt':
        class Counters(ctypes.Structure):
            _fields_ = [('cb', ctypes.c_ulong), ('faults', ctypes.c_ulong)] + [
                (n, ctypes.c_size_t) for n in ('peak_rss','rss','peak_paged','paged','peak_nonpaged',
                                              'nonpaged','pagefile','peak_pagefile','private')]
        c = Counters()
        c.cb = ctypes.sizeof(c)
        k = ctypes.WinDLL('kernel32')
        k.GetCurrentProcess.restype = ctypes.c_void_p
        p = ctypes.WinDLL('psapi')
        p.GetProcessMemoryInfo.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong]
        if p.GetProcessMemoryInfo(k.GetCurrentProcess(), ctypes.byref(c), c.cb):
            return dict(rss=c.rss, private=c.private)
    else:
        if sys.platform == 'darwin':
            class TaskInfo(ctypes.Structure):
                _fields_ = [('size',ctypes.c_uint64),('rss',ctypes.c_uint64),
                            ('times',ctypes.c_uint64*4),('counts',ctypes.c_int32*12)]
            value = _darwin_info(os.getpid(),4,TaskInfo)
            return dict(rss=value.rss if value else None,private=None)
        try:
            values = Path('/proc/self/statm').read_text().split()
            return dict(rss=int(values[1])*os.sysconf('SC_PAGE_SIZE'), private=None)
        except OSError:
            pass
    return dict(rss=None, private=None)

class Run:
    def __init__(self, db):
        self.run_id = os.environ.get('AOBANA_RUN_ID') or uuid.uuid4().hex
        if not self.run_id.isalnum():
            raise ValueError('Invalid run identity.')
        self.db = db
        from aobana import paths
        self.root = Path(paths.companion('.index-runs', db)) / self.run_id
        self.phase = 'traversal'
        self.started = time.monotonic()
        self.phase_started = self.started
        self.done = self.total = self.prepared = self.committed = 0
        self.indexed = self.removed = self.unchanged = 0
        self.peak_spool = 0
        self.end = threading.Event()
        self.left = None
        self.index_started = None
        self.index_seconds = 0.0
        # What a phase measured beside its count, kept in its history (an audiobook pass: its
        # subtitles' bytes and its threads, so the next run's time left is this machine's)
        self.record = {}
        self.thread = None
        self.conn = None
        self.logs = []
        self.lock = threading.RLock()

    def end_heartbeat(self):
        self.end.set()
        if self.thread and self.thread is not threading.current_thread():
            self.thread.join(2)

    def publish(self, **kw):
        from aobana.utils import emit
        # One call at a time: the heartbeat's thread stored back the phase it read over a change made meanwhile
        with self.lock:
            phase = kw.pop('phase', self.phase)
            record = kw.pop('record', None)
            if phase != self.phase:
                self.trace()
                if phase != 'rollback':
                    self.save_history()
                    if self.phase in ('preparation', 'writing') and phase not in ('preparation', 'writing'):
                        if self.index_started is not None:
                            self.index_seconds += time.monotonic() - self.index_started
                            self.index_started = None
                if phase in ('preparation', 'writing') and self.index_started is None:
                    self.index_started = time.monotonic()
                self.phase_started = time.monotonic()
                self.left = None
                self.record = {}
            if record:
                self.record = dict(record)
            self.phase = phase
            self.done = kw.pop('phase_done', self.done)
            self.total = kw.pop('phase_total', self.total)
            if 'left' in kw:
                left = kw.pop('left')
                self.left = None if left is None else (left, time.monotonic())
            left = None if self.left is None else round(max(self.left[0] - (time.monotonic() - self.left[1]), 0.0), 1)
            emit('heartbeat', '', quiet=True, run_id=self.run_id, phase=self.phase,
                 phase_done=self.done, phase_total=self.total, prepared_done=self.prepared,
                 committed_done=self.committed, elapsed=time.monotonic()-self.started,
                 remaining=left, **{k:v for k,v in kw.items() if k not in ('elapsed', 'remaining')})

    def save_history(self):
        if self.phase in ('rollback','traversal','preparation','writing'):
            return
        if self.total and self.done < self.total:
            return
        entry = dict(seconds=time.monotonic()-self.phase_started, units=self.done, total=self.total, **self.record)

        def change(history):
            if entry.get('threads') and 'hours' in entry:
                # Beside the last run, the last at each number of books at once: one new book, heard
                # alone, does not hide what a whole library took. A run of less audio than the one
                # kept takes its place only from HISTORY_HOURS on
                old = as_dict(history.get(self.phase))
                kept = as_dict(old.get('by_threads')) or ({str(old['threads']): old} if old.get('threads') else {})
                before = as_dict(kept.get(str(entry['threads'])))
                other = any(before.get(k) != entry.get(k) for k in ('machine', 'way'))
                if other or entry['hours'] >= min(before.get('hours') or HISTORY_HOURS, HISTORY_HOURS):
                    kept[str(entry['threads'])] = dict(entry)
                entry['by_threads'] = kept
            history[self.phase] = entry
        change_history(self.db, change, make_folder=False)

    def save_indexing_history(self):
        # Wall time across preparation and writing for the estimate's per-file speed on this machine
        if self.index_started is not None:
            self.index_seconds += time.monotonic() - self.index_started
            self.index_started = None
        if self.indexed <= 0 or self.index_seconds <= 0:
            return
        from aobana import paths
        # A small run is mostly its fixed cost (workers, Sudachi, hashing the unchanged files): kept, one
        # book's run made the next library's estimate 16 times too long, so the last big run stays
        if self.indexed < max(20, 4 * paths.index_workers()):
            return
        change_history(self.db, lambda history: history.update(indexing=dict(
            seconds=round(self.index_seconds, 3), units=self.indexed, workers=paths.index_workers())))

    def trace(self):
        def size(path):
            try:
                return path.stat().st_size
            except OSError:
                return 0
        files = list(self.root.glob('*'))
        spool = sum(size(p) for p in files if p.suffix == '.spool')
        self.peak_spool = max(self.peak_spool, spool)
        temp = sum(size(p) for p in files if p.name.startswith(('sqlite','etilqs')))
        table_temp = sum(size(p) for p in self.root.glob('.*/*.db'))
        journal = sum(size(Path(str(self.db)+suffix)) for suffix in ('-journal','-wal','-shm'))
        row = dict(run_id=self.run_id, pid=os.getpid(), identity=process_identity(os.getpid()),
                   role='writer', phase=self.phase, elapsed=time.monotonic()-self.started,
                   phase_elapsed=time.monotonic()-self.phase_started, spool_bytes=spool,
                   peak_spool_bytes=self.peak_spool, sqlite_temp_bytes=temp, table_temp_bytes=table_temp,
                   sqlite_sidecar_bytes=journal, **memory())
        if tracemalloc.is_tracing():
            row['python_bytes'], row['python_peak'] = tracemalloc.get_traced_memory()
        # A line that cannot be written (a full disk) is dropped: trace runs in attempt()'s finally,
        # before the spools go and the connection closes, and in publish() before a Stop's rollback
        try:
            with (self.root / 'metrics.jsonl').open('a', encoding='utf-8') as f:
                f.write(json.dumps(row)+'\n')
        except OSError:
            pass

    def heartbeat(self):
        last = 0
        while not self.end.wait(.1):
            try:
                from aobana.utils import stop_requested
                conn = self.conn
                if conn and stop_requested():
                    conn.interrupt()
                if time.monotonic()-last >= 1:
                    last = time.monotonic()
                    self.trace()
                    self.publish()
            # A connection the run closed after it was read here has nothing left to interrupt
            except (OSError, sqlite3.ProgrammingError):
                pass

class Connection(sqlite3.Connection):
    def close(self):
        # A run's connection its own code closed is not interrupted or rolled back on Stop
        if CURRENT is not None and CURRENT.conn is self:
            CURRENT.conn = None
        super().close()

    def commit(self):
        deadline = time.monotonic() + 300
        while True:
            check_stop()
            try:
                return super().commit()
            except sqlite3.OperationalError as error:
                if 'locked' not in str(error).lower() or time.monotonic() >= deadline:
                    raise
                time.sleep(.05)

    def execute(self, sql, parameters=()):
        # A statement outside a transaction (VACUUM, a table made or dropped) waits for a reader as
        # commit() does; inside one it is not retried (SQLite: roll back first)
        if self.in_transaction:
            return super().execute(sql, parameters)
        deadline = time.monotonic() + 300
        while True:
            try:
                return super().execute(sql, parameters)
            except sqlite3.OperationalError as error:
                if ('database is locked' not in str(error) or self.in_transaction
                        or time.monotonic() >= deadline):
                    raise
                check_stop()
                time.sleep(.05)

def connection(db):
    conn = sqlite3.connect(db, timeout=0.25, factory=Connection)
    conn.execute('PRAGMA cache_size=-32768')
    conn.execute('PRAGMA temp_store=FILE')
    conn.execute('PRAGMA cache_spill=ON')
    from aobana.utils import stop_requested
    conn.set_progress_handler(lambda: int(stop_requested()), 2000)
    if CURRENT:
        CURRENT.conn = conn
        try:
            directory = str(CURRENT.root).replace("'", "''")
            conn.execute("PRAGMA temp_store_directory='" + directory + "'")
        except sqlite3.Error:
            pass
    return conn

def set_aside(db, damaged=False):
    from aobana import paths
    from aobana.utils import emit
    header = paths.database_header(db)
    if not damaged and (not header or header == paths.SQLITE_HEADER):
        return None
    sidecars = ('', '-wal', '-shm', '-journal')
    base = aside = f"{db}.damaged-{time.strftime('%Y%m%d-%H%M%S')}"
    n = 1
    while any(os.path.lexists(aside + s) for s in sidecars):
        n += 1
        aside = f"{base}-{n}"
    for s in sidecars:
        if os.path.lexists(db + s):
            os.rename(db + s, aside + s)
    what = 'was damaged' if damaged else 'was not a database'
    emit('note', f"{os.path.basename(db)} {what}. It is kept as {os.path.basename(aside)}, "
                 "and a new one is made.")
    return aside

# SQLite's codes for a damaged file: SQLITE_CORRUPT (FTS5's own included) and SQLITE_NOTADB
DAMAGE_CODES = (11, 26)

def is_damaged(db, error):
    from aobana import paths
    from aobana.utils import read_only_uri
    code = getattr(error, 'sqlite_errorcode', None)
    named = 'malformed' in str(error) or 'not a database' in str(error) or 'corrupt' in str(error)
    if not (named if code is None else (code & 0xff) in DAMAGE_CODES) or \
            paths.database_header(db) != paths.SQLITE_HEADER:
        return False
    try:
        conn = sqlite3.connect(read_only_uri(db), uri=True, timeout=5)
        try:
            rows = conn.execute('PRAGMA quick_check(1)').fetchall()
        finally:
            conn.close()
    except sqlite3.OperationalError:
        return False
    except sqlite3.DatabaseError:
        return True
    return rows != [('ok',)]

def owned(db_getter):
    def decorate(fn):
        def attempt(db, *args, **kw):
            global CURRENT
            from aobana.utils import emit, stop_requested
            run = Run(db)
            CURRENT = run
            from aobana import paths
            paths.make_dirs(run.root)
            mine = []
            for old in run.root.parent.iterdir():
                if old != run.root and old.is_dir() and not old.is_symlink() and (old/'owner.json').exists():
                    try:
                        owner = json.loads((old/'owner.json').read_text(encoding='utf-8'))
                        if owner.get('database') != str(Path(db).resolve()):
                            continue
                        mine.append(old)
                        for p in old.glob('*.spool'):
                            p.unlink(missing_ok=True)
                        for p in old.iterdir():
                            if (p.is_dir() and not p.is_symlink() and
                                    p.name.startswith(('.line_lengths-', '.ruby_lexicon-')) and
                                    p.resolve().is_relative_to(old.resolve())):
                                shutil.rmtree(p)
                    except (OSError, ValueError):
                        pass
            excess = max(0, len(mine) - (KEEP_RUNS - 1))
            for old in sorted(mine, key=lambda p: (p/'owner.json').stat().st_mtime)[:excess]:
                try:
                    if old.resolve().parent == run.root.parent.resolve():
                        shutil.rmtree(old)
                except OSError:
                    pass
            (run.root/'owner.json').write_text(json.dumps(dict(run_id=run.run_id, pid=os.getpid(),
                identity=process_identity(os.getpid()), database=str(Path(db).resolve()))), encoding='utf-8')
            prior = os.environ.get('AOBANA_SPOOL_DIR')
            os.environ['AOBANA_SPOOL_DIR'] = str(run.root)
            if os.environ.get('AOBANA_TRACE_PYTHON') == '1':
                tracemalloc.start()
            thread = run.thread = threading.Thread(target=run.heartbeat, daemon=True)
            thread.start()
            run.trace()
            try:
                check_stop()
                result = fn(*args, **kw)
                # A run that said its own end (its summary, a stop's included) is not ended again
                if not getattr(run, 'summarized', False):
                    check_stop()
                if not stop_requested():
                    run.save_history()
                    run.save_indexing_history()
                return result
            except (Stopped, sqlite3.OperationalError) as e:
                if not isinstance(e, Stopped) and not stop_requested():
                    raise
                run.end.set()
                thread.join(2)
                run.publish(phase='rollback', phase_done=0, phase_total=0)
                if run.conn:
                    run.conn.set_progress_handler(None, 0)
                    for attempt in range(3):
                        try:
                            run.conn.rollback()
                            break
                        except sqlite3.OperationalError as error:
                            if 'interrupted' not in str(error):
                                raise
                emit('stopped', 'STOPPED')
                emit('summary', 'Indexing stopped. Committed work is kept.', indexed=run.indexed,
                     unchanged=run.unchanged, removed=run.removed, failed=0)
            finally:
                run.end.set()
                thread.join(2)
                run.trace()
                for log in run.logs:
                    log.close()
                if run.conn:
                    run.conn.close()
                for p in run.root.glob('*.spool'):
                    p.unlink(missing_ok=True)
                for p in run.root.iterdir():
                    if p.is_dir() and p.name.startswith(('.line_lengths-', '.ruby_lexicon-')):
                        shutil.rmtree(p)
                if prior is None:
                    os.environ.pop('AOBANA_SPOOL_DIR', None)
                else:
                    os.environ['AOBANA_SPOOL_DIR'] = prior
                CURRENT = None

        @functools.wraps(fn)
        def wrapper(*args, **kw):
            from aobana.utils import stop_requested
            db = db_getter()
            with WriterLease(db):
                set_aside(db)
                try:
                    return attempt(db, *args, **kw)
                except sqlite3.DatabaseError as error:
                    if stop_requested() or not is_damaged(db, error):
                        raise
                # a connection the failed run left open closes, so Windows lets the file be renamed
                gc.collect()
                set_aside(db, damaged=True)
                return attempt(db, *args, **kw)
        return wrapper
    return decorate

def committed(indexed, unchanged, removed=0):
    if CURRENT:
        CURRENT.indexed, CURRENT.unchanged, CURRENT.removed = indexed, unchanged, removed
        CURRENT.committed = indexed
        CURRENT.publish()

def looked_at():
    if CURRENT:
        CURRENT.prepared += 1


def phase(name, done=0, total=0, left=None, record=None):
    check_stop()
    if CURRENT:
        CURRENT.publish(phase=name, phase_done=done, phase_total=total, left=left, record=record)


def as_dict(value):
    return value if isinstance(value, dict) else {}


# So many hours of audio say a machine's pace whatever an earlier run held (Run.save_history)
HISTORY_HOURS = 10


def change_history(db, change, make_folder=True):
    from aobana import paths
    path = Path(paths.companion(Path(db).name + '.phase-history.json', db))
    tmp = Path(str(path) + '.tmp')
    try:
        if make_folder:
            paths.make_dirs(path.parent)
        try:
            history = json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
        except ValueError:
            history = {}
        history = history if isinstance(history, dict) else {}
        change(history)
        tmp.write_text(json.dumps(history), encoding='utf-8')
        os.replace(tmp, path)
    except (OSError, ValueError, TypeError, AttributeError):
        paths.discard(tmp)


def phase_record(db, name):
    from aobana import paths
    try:
        path = Path(paths.companion(Path(db).name + '.phase-history.json', db))
        entry = json.loads(path.read_text(encoding='utf-8')).get(name)
    except (OSError, ValueError, AttributeError):
        return None
    return entry if isinstance(entry, dict) else None

class StreamLog:
    def __init__(self, path, format_row):
        self.path, self.format_row = path, format_row
        self.fh = None
        self.count = self.lines = 0
        if CURRENT:
            CURRENT.logs.append(self)
    def extend(self, rows):
        for row in rows:
            if self.fh is None:
                from aobana import paths
                paths.make_dirs(Path(self.path).parent)
                self.fh = open(self.path, 'w', encoding='utf-8')
            self.fh.write(self.format_row(row)+'\n')
            self.count += 1
    def close(self):
        if self.fh:
            self.fh.close()
    def __bool__(self):
        return False
