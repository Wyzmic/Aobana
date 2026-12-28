import os
import re
import subprocess
import sys
import threading
from aobana.media import CODED as MEDIA_CODED, shape as media_shape
from aobana import paths
from aobana.utils import name_key, MEDIA_TABLES
from aobana.server.library import library


def open_folder(which, index=0):
    if not isinstance(which, str) or which not in (*paths.MEDIA_KINDS, "audio_media", "data"):
        return "unknown"
    if which == 'data':
        path = paths.db_dir()
    else:
        roots = paths.audio_media_roots() if which == 'audio_media' else paths.media_roots(which)
        if type(index) is not int or not 0 <= index < len(roots):
            return 'not_found'
        path = roots[index]
    if not path or not os.path.isdir(path):
        return "not_found"
    return _os_open(path)


def _reveal_target(media, folder, file, dbs, db_epub=None, db_manga=None):
    from aobana.utils import media_connections
    dbs = media_connections(dbs, db_epub, db_manga)
    db_subs = dbs.get("subs")
    db_epub = dbs.get("epub")
    db_manga = dbs.get("manga")
    split = lambda rel: re.split(r"[\\/]", rel)
    if media == "subs" and db_subs is not None:
        root = paths.roots_value('subs')
        if file:
            got = db_subs.execute("SELECT relpath FROM sources WHERE relpath = ?", (file,)).fetchone()
            return (split(got[0]), True, root) if got else (None, "not_indexed", None)
        from aobana.search.engine import folder_prefix_where
        where, params = folder_prefix_where("relpath", folder)
        rels = [r[0] for r in db_subs.execute(f"SELECT relpath FROM sources WHERE {where}", params)]
        if rels:
            return _shared_folder([split(r)[:-1] for r in rels]) or [folder], False, root
        got = db_subs.execute("SELECT relpath FROM sources WHERE relpath = ?", (folder,)).fetchone()
        return (split(got[0]), True, root) if got else (None, "not_indexed", None)
    if media == "epub" and db_epub is not None:
        root = paths.roots_value('epub')
        if file:
            from aobana import utils
            table = "chapters" if utils.has_chapters(db_epub) else "epubs"
            got = db_epub.execute(
                f"SELECT s.relpath FROM {table} c JOIN sources s ON s.id = c.source_id WHERE c.file = ? LIMIT 1",
                (file,)).fetchone()
        else:
            # The Media list names a book by its title, or its file name without its extension: the
            # extension in any case, as the walk reads it (utils.MEDIA_EXTS), the name itself exactly
            got = db_epub.execute(
                "SELECT relpath FROM sources WHERE title = ? OR (title = '' AND relpath = ? || substr(relpath, -5) "
                "AND lower(substr(relpath, -5)) = ?) ORDER BY relpath LIMIT 1", (folder, folder, ".epub")).fetchone()
        return (split(got[0]), True, root) if got else (None, "not_indexed", None)
    if media == "manga" and db_manga is not None:
        root = paths.roots_value('manga')
        if file:
            got = db_manga.execute("SELECT relpath FROM sources WHERE title || char(92) || volume = ? LIMIT 1",
                                   (file,)).fetchone()
            return (split(got[0]), True, root) if got else (None, "not_indexed", None)
        rels = [r[0] for r in db_manga.execute("SELECT relpath FROM sources WHERE title = ?", (folder,))]
        return (_shared_folder([split(r)[:-1] for r in rels]), False, root) if rels else (None, "not_indexed", None)
    if media in MEDIA_CODED and media_shape(media) == 'custom' and dbs.get(media) is not None:
        conn = dbs[media]
        if file:
            from aobana.search.custom import source_row
            got = source_row(conn, file, 'relpath')
            return (split(got[0]), True, paths.roots_value(media)) if got else (None, 'not_indexed', None)
        # The metadata matched by name_key in Python: a join on replace() reads every pair of rows.
        meta_table = f'{MEDIA_TABLES[media]}_source_meta'
        meta = {name_key(r[0]): (r[1], r[2]) for r in conn.execute(
            f'SELECT relpath, path, paired_folder FROM {meta_table}')} if conn.execute(
            'SELECT 1 FROM sqlite_master WHERE name = ?', (meta_table,)).fetchone() else {}
        rows = []
        for rel, category in conn.execute('SELECT relpath, category FROM sources ORDER BY relpath'):
            path, paired = meta.get(name_key(rel), (None, None))
            rows.append((rel, category, path or rel, paired))
        scoped = [row for row in rows
                  if row[1] == folder or name_key(row[2]).startswith(name_key(folder) + '/')]
        children = [row for row in scoped if row[3] != folder]
        rels = children or scoped
        return (_shared_folder([split(row[0])[:-1] for row in rels]), False, paths.roots_value(media)) if rels else (None, 'not_indexed', None)
    if media == 'audio' and dbs.get('audio') is not None:
        conn, root = dbs['audio'], paths.roots_value('audio')
        if file:
            got = conn.execute("SELECT relpath FROM sources WHERE title || char(92) || volume = ? ORDER BY id LIMIT 1",
                               (file,)).fetchone()
            return (split(got[0]), True, root) if got else (None, 'not_indexed', None)
        rels = [r[0] for r in conn.execute("SELECT relpath FROM sources WHERE title = ? ORDER BY id", (folder,))]
        if not rels:
            return None, 'not_indexed', None
        # The folder that holds all the title's books; where that is an audiobooks folder itself
        # (there may be several), the first book's subtitle, selected
        shared = _shared_folder([split(r)[:-1] for r in rels])
        return (shared, False, root) if shared else (split(rels[0]), True, root)
    return None, "unknown", None


def _shared_folder(dirs):
    shared = list(dirs[0]) if dirs else []
    for d in dirs[1:]:
        n = 0
        while n < len(shared) and n < len(d) and shared[n] == d[n]:
            n += 1
        del shared[n:]
    return shared


def reveal(media, folder, file, dbs, db_epub=None, db_manga=None):
    if not (folder or file):
        return "unknown"
    from aobana.utils import media_connections
    dbs = media_connections(dbs, db_epub, db_manga)
    parts, select, root = _reveal_target(media, folder, file, dbs)
    if parts is None:
        return select
    if any(part in ('.', '..') for part in parts) or any(os.path.isabs(part) for part in parts):
        return 'outside'
    target = paths.resolve_media_path(media, '/'.join(parts), file_only=select) if parts else next(
        (folder for folder in paths.root_list(root) if os.path.isdir(folder)), None)
    if not target:
        return 'not_found'
    if not (os.path.isfile(target) if select else os.path.isdir(target)):
        return "not_found"
    return _os_reveal(target) if select else _os_open(target)


def reveal_check(media, path, folder=False):
    if any(part in ('.', '..') for part in name_key(path).split('/')) or os.path.isabs(path):
        return "outside"
    if media not in library._DISK_MEDIA:
        return "not_found"
    if folder:
        target = paths.resolve_media_path(media, path, file_only=False) if path else next(
            (f for f in paths.media_roots(media) if os.path.isdir(f)), None)
        return _os_open(target) if target and os.path.isdir(target) else "not_found"
    target = paths.resolve_media_path(media, path)
    if not target or not os.path.isfile(target):
        return "not_found"
    return _os_reveal(target)


def _os_reveal(path):
    try:
        if sys.platform == "win32":
            threading.Thread(target=_reveal_windows, args=(path,), daemon=True).start()
        elif sys.platform == "darwin":
            subprocess.Popen(["open", "-R", path])
        else:
            return _os_open(os.path.dirname(path))
    except Exception as e:
        return f"failed:{e}"
    return None


_REVEAL_PS = r"""
$dir = $env:AOBANA_REVEAL_DIR; $name = $env:AOBANA_REVEAL_NAME
$sh = New-Object -ComObject Shell.Application
function Find {
  foreach ($w in @($sh.Windows())) { try { if ($w.Document.Folder.Self.Path -eq $dir) { return $w } } catch {} }
}
$w = Find
$new = -not $w
if ($new) {
  Start-Process -FilePath (Join-Path $env:WINDIR 'explorer.exe') -ArgumentList ('/select,"' + (Join-Path $dir $name) + '"')
  for ($i = 0; $i -lt 50 -and -not $w; $i++) { Start-Sleep -Milliseconds 150; $w = Find }
  if (-not $w) { exit 1 }
  for ($i = 0; $i -lt 30; $i++) {
    try { if (@($w.Document.SelectedItems() | ForEach-Object { $_.Name }) -contains $name) { break } } catch {}
    Start-Sleep -Milliseconds 150
  }
  Start-Sleep -Milliseconds 300
}
$it = $w.Document.Folder.ParseName($name)
if ($it) { $w.Document.SelectItem($it, 29) }
[Console]::Out.WriteLine($w.HWND); [Console]::Out.Flush()
if ($new -and $it) { Start-Sleep -Milliseconds 700; $w.Document.SelectItem($it, 29) }
"""


def _reveal_windows(path):
    import base64

    env = dict(os.environ, AOBANA_REVEAL_DIR=os.path.dirname(path), AOBANA_REVEAL_NAME=os.path.basename(path))
    try:
        proc = subprocess.Popen(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                                 "-EncodedCommand", base64.b64encode(_REVEAL_PS.encode("utf-16-le")).decode()], env=env, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except Exception:
        before = {hwnd for hwnd, _ in _windows_explorer_windows()}
        explorer = os.path.join(os.environ.get("WINDIR", os.environ.get("SystemRoot", "")), "explorer.exe")
        subprocess.Popen(f'"{explorer}" /select,"{path}"')
        _bring_windows_folder_forward(os.path.dirname(path), before)
        return
    out = proc.stdout.readline().strip()
    hwnd = int(out) if out.isdigit() else 0
    if hwnd:
        _raise_window(hwnd)
    try:
        proc.wait(timeout=20)
    except subprocess.TimeoutExpired:
        proc.kill()


def _windows_explorer_windows():
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.EnumWindows.argtypes = [ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM), wintypes.LPARAM]
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    windows = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(hwnd, _):
        if user32.IsWindowVisible(hwnd):
            kind = ctypes.create_unicode_buffer(128)
            user32.GetClassNameW(hwnd, kind, len(kind))
            if kind.value in ("CabinetWClass", "ExploreWClass"):
                title = ctypes.create_unicode_buffer(512)
                user32.GetWindowTextW(hwnd, title, len(title))
                windows.append((hwnd, title.value))
        return True

    user32.EnumWindows(visit, 0)
    return windows


def _raise_window(hwnd):
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                   ctypes.c_int, ctypes.c_int, wintypes.UINT]
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.ShowWindow(hwnd, 9)
    user32.SetWindowPos(hwnd, -1, 0, 0, 0, 0, 0x43)
    user32.SetWindowPos(hwnd, -2, 0, 0, 0, 0, 0x03)
    user32.SetForegroundWindow(hwnd)


def _bring_windows_folder_forward(path, before):
    import time

    name = os.path.basename(os.path.normpath(path)).casefold()
    for _ in range(20):
        windows = _windows_explorer_windows()
        new = [hwnd for hwnd, _ in windows if hwnd not in before]
        old_match = [hwnd for hwnd, title in windows if title.casefold() == name]
        if new or (_ >= 9 and old_match):
            _raise_window(new[0] if new else old_match[0])
            return
        time.sleep(0.1)


def _os_open(path):
    try:
        if sys.platform == "win32":
            before = {hwnd for hwnd, _ in _windows_explorer_windows()}
            explorer = os.path.join(os.environ.get("WINDIR", os.environ.get("SystemRoot", "")), "explorer.exe")
            # Always quoted: Explorer splits an unquoted path at a comma, and a list quotes it only at a space
            subprocess.Popen(f'"{explorer}" "{path}"')
            threading.Thread(target=_bring_windows_folder_forward, args=(path, before), daemon=True).start()
        elif sys.platform == "darwin":
            subprocess.Popen(["open", path])
        else:
            on_phone = os.environ.get("AOBANA_TERMUX") == "1" or os.environ.get("TERMUX_VERSION")
            opener = "termux-open" if on_phone else "xdg-open"
            subprocess.Popen([opener, path])
    except Exception as e:
        return f"failed:{e}"
    return None
