import hashlib
import json
import os
import stat
import threading
import time

from aobana import paths
from aobana.indexing import audiobook_input
from aobana.utils import MEDIA_EXTS, file_sha256, name_key

LOG_NAME = 'audiobooks.jsonl'
KEPT_NAME = 'audiobooks-kept-as-shows.json'
# A Move back answer that settles a move: put back, or nothing left to put back
SETTLED = ('moved', 'changed', 'missing', 'taken')
_LOCK = threading.Lock()


def log_path():
    return paths.moves_dir(LOG_NAME)


def kept_path():
    return paths.moves_dir(KEPT_NAME)


def _fsync_dir(folder):
    if os.name == 'nt':
        return
    try:
        fd = os.open(folder, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def _write_json(path, doc, keep_good=False):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f'{path}.{os.getpid()}.tmp'
    text = json.dumps(doc, ensure_ascii=False, indent=1)
    try:
        with open(tmp, 'w', encoding='utf-8') as out:
            out.write(text)
            out.flush()
            os.fsync(out.fileno())
        paths.replace_file(tmp, path)
    except BaseException:
        paths.discard(tmp)
        raise
    _fsync_dir(os.path.dirname(path))
    if keep_good:
        paths.keep_good(path, text)


def _torn_tail(path):
    try:
        with open(path, 'rb') as fh:
            if not fh.seek(0, os.SEEK_END):
                return False
            fh.seek(-1, os.SEEK_END)
            return fh.read(1) != b'\n'
    except FileNotFoundError:
        return False


def _append(entries):
    if not entries:
        return
    path = log_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    torn = _torn_tail(path)
    with open(path, 'a', encoding='utf-8') as out:
        if torn:
            out.write('\n')
        for entry in entries:
            out.write(json.dumps(entry, ensure_ascii=False) + '\n')
        out.flush()
        os.fsync(out.fileno())


def _read_log():
    try:
        with open(log_path(), encoding='utf-8', errors='replace') as fh:
            lines = fh.read().splitlines()
    except OSError:
        return []
    out = []
    for line in lines:
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict) and isinstance(entry.get('id'), str):
            out.append(entry)
    return out


def _open_moves():
    entries = _read_log()
    settled = {e['id'] for e in entries if e.get('op') == 'back' and e.get('status') in SETTLED}
    return [e for e in entries if e.get('op') == 'move' and e['id'] not in settled
            and all(isinstance(e.get(k), str) for k in ('from', 'to', 'root', 'target_root'))]


def pending():
    moves = _open_moves()
    if not moves:
        return None
    return {'count': sum(1 for m in moves if m.get('kind') == 'subtitle'),
            'files': len(moves), 'at': max(str(m.get('at') or '') for m in moves)}


def _kept_list(doc):
    return isinstance(doc, dict) and isinstance(doc.get('names'), list)


def kept_as_shows():
    path = kept_path()
    try:
        text = paths.read_text(path, encoding='utf-8')
        doc = {} if text is None else json.loads(text)
        if not isinstance(doc, dict) or (doc and not _kept_list(doc)):
            raise ValueError('not a kept list')
    except ValueError:
        # Taken back (paths.repair_store): read as empty, the next Keep as shows replaced every earlier answer
        doc = paths.repair_store(path, valid=_kept_list, indent=1)
    names = doc.get('names')
    return {name_key(n) for n in names if isinstance(n, str)} if isinstance(names, list) else set()


def keep_as_shows(names):
    with _LOCK:
        kept = kept_as_shows()
        new = sorted({name_key(n) for n in names if isinstance(n, str) and n} - kept)
        if new:
            _write_json(kept_path(), {'version': 1, 'names': sorted(kept | set(new))}, keep_good=True)
        return len(new)


def ready():
    if not paths.media_enabled('audio'):
        return None, 'off'
    folder = paths.audio_dir()
    if not folder or not os.path.isdir(folder):
        return None, 'no_folder'
    return folder, None


def other_disk(subs_roots, folder):
    roots = [root for root in paths.root_list(subs_roots) if os.path.isdir(root)]
    try:
        target = _device(folder)
        return bool(roots) and all(_device(root) != target for root in roots)
    except OSError:
        return False


def audio_target():
    folder = paths.audio_media_dir()
    return folder if folder and os.path.isdir(folder) else None


def _device(path):
    return os.stat(path).st_dev


def _rename_new(src, dst):
    try:
        os.link(src, dst)
    except FileExistsError:
        return False
    except OSError:
        if os.path.lexists(dst):
            return False
        os.rename(src, dst)
        return True
    try:
        os.unlink(src)
    except OSError:
        _unlink_new(dst, src)
        raise
    return True


def _unlink_new(dst, src):
    try:
        os.unlink(dst)
        return
    except PermissionError:
        mode = os.stat(dst).st_mode
    os.chmod(dst, mode | stat.S_IWRITE)
    try:
        os.unlink(dst)
    finally:
        os.chmod(src, mode)


def _drop_empty(folder, root):
    root = os.path.realpath(root)
    folder = os.path.realpath(folder)
    while folder != root and paths.inside_root(folder, root):
        try:
            os.rmdir(folder)
        except OSError:
            return
        folder = os.path.dirname(folder)


def _audio_beside(src):
    folder, name = os.path.split(src)
    try:
        names = os.listdir(folder)
    except OSError:
        return []
    return sorted(audio for audio, found in audiobook_input.pairs(names) if name in found)


def _stat_entry(path):
    st = os.stat(path)
    return st.st_size, st.st_mtime_ns


def move(items, subs_roots):
    target_root, why = ready()
    if why:
        raise ValueError(why)
    roots = [os.path.realpath(r) for r in paths.root_list(subs_roots)]
    target_real = os.path.realpath(target_root)
    audio_real = os.path.realpath(audio_target()) if audio_target() else None
    if any(paths.folders_overlap(r, t) for r in roots for t in (target_real, audio_real) if t):
        raise ValueError('overlap')
    target_device = _device(target_real)
    audio_device = _device(audio_real) if audio_real else None
    # The list must take a line before any file moves
    os.makedirs(os.path.dirname(log_path()), exist_ok=True)
    with open(log_path(), 'a', encoding='utf-8'):
        pass
    batch = time.strftime('%Y%m%d%H%M%S-') + hashlib.sha256(os.urandom(8)).hexdigest()[:6]
    at = time.strftime('%Y-%m-%d %H:%M:%S')
    result = {'moved': 0, 'audio': 0, 'skipped': [], 'by_hand': []}
    by_hand, emptied, taken, hand_audio = {}, set(), set(), []
    with _LOCK:
        for n, item in enumerate(items):
            rel = str(item.get('path') or '')
            root = os.path.realpath(item.get('root') or roots[0]) if roots else ''
            src = os.path.join(root, rel) if root and rel else ''
            if not src or root not in roots or not paths.inside_root(src, root) or os.path.isabs(rel):
                result['skipped'].append({'path': rel, 'reason': 'outside'})
                continue
            if not os.path.isfile(src):
                result['skipped'].append({'path': rel, 'reason': 'missing'})
                continue
            sha = (item.get('details') or {}).get('sha')
            try:
                if sha and file_sha256(src) != sha:
                    result['skipped'].append({'path': rel, 'reason': 'changed'})
                    continue
                device = _device(os.path.dirname(src))
            except OSError:
                result['skipped'].append({'path': rel, 'reason': 'failed'})
                continue
            dst = os.path.join(target_real, os.path.relpath(src, root))
            if device != target_device:
                by_hand.setdefault((root, os.path.dirname(src), os.path.dirname(dst)), []).append((src, dst))
                continue
            group = [(src, dst, 'subtitle', target_real)]
            for a in _audio_beside(src):
                a_src = os.path.join(os.path.dirname(src), a)
                if not audio_real:
                    group.append((a_src, os.path.join(os.path.dirname(dst), a), 'audio', target_real))
                    continue
                a_dst = os.path.join(audio_real, os.path.relpath(a_src, root))
                try:
                    same_disk = _device(os.path.dirname(a_src)) == audio_device
                except OSError:
                    same_disk = False
                if same_disk:
                    group.append((a_src, a_dst, 'audio', audio_real))
                elif a_src not in taken and all(h['from'] != a_src for h in hand_audio):
                    hand_audio.append({'from': a_src, 'to': a_dst})
            for k, (source, dest, kind, base) in enumerate(group):
                if source in taken:
                    continue
                shown = os.path.relpath(source, root)
                made = not os.path.isdir(os.path.dirname(dest))
                try:
                    size, mtime = _stat_entry(source)
                    os.makedirs(os.path.dirname(dest), exist_ok=True)
                    done = _rename_new(source, dest)
                except OSError:
                    done = None
                if not done:
                    if made:
                        _drop_empty(os.path.dirname(dest), base)
                    result['skipped'].append({'path': shown, 'reason': 'failed' if done is None else 'exists'})
                    if kind == 'subtitle':
                        break
                    continue
                try:
                    _append([{'op': 'move', 'id': f'{batch}-{n}-{k}', 'batch': batch, 'at': at, 'kind': kind,
                              'from': source, 'to': dest, 'root': root, 'target_root': base,
                              'size': size, 'mtime_ns': mtime}])
                except OSError:
                    # A move Move back could not find is put back at once, and nothing more moves
                    _rename_new(dest, source)
                    if made:
                        _drop_empty(os.path.dirname(dest), base)
                    raise
                taken.add(source)
                emptied.add(os.path.dirname(source))
                result['moved' if kind == 'subtitle' else 'audio'] += 1
        for folder in sorted(emptied, key=len, reverse=True):
            _drop_empty(folder, next((r for r in roots if paths.inside_root(folder, r)), folder))
    result['by_hand'] = _by_hand(by_hand, audio_real) + hand_audio
    return result


def _subtitles_under(folder):
    out, errors = set(), []
    for dirpath, _, names in os.walk(folder, onerror=errors.append):
        out.update(os.path.join(dirpath, n) for n in names
                   if n.lower().endswith(MEDIA_EXTS['subs']) and not n.startswith('._'))
    return None if errors else out


def _by_hand(found, audio_real=None):
    out = []
    for (root, folder, target), files in sorted(found.items()):
        under = None if audio_real or folder == root else _subtitles_under(folder)
        if under is not None and under <= {src for src, _ in files}:
            out.append({'from': folder, 'to': target})
            continue
        for src, dst in sorted(files):
            out.append({'from': src, 'to': dst})
            for a in _audio_beside(src):
                a_src = os.path.join(folder, a)
                to = os.path.join(audio_real, os.path.relpath(a_src, root)) if audio_real else os.path.join(target, a)
                out.append({'from': a_src, 'to': to})
    return out


def move_back():
    result = {'moved': 0, 'audio': 0, 'skipped': []}
    with _LOCK:
        moves = _open_moves()
        at = time.strftime('%Y-%m-%d %H:%M:%S')
        emptied = {}
        for entry in reversed(moves):
            src, dst, root = entry['from'], entry['to'], entry['root']
            shown = os.path.relpath(dst, entry['target_root']) if paths.inside_root(dst, entry['target_root']) else dst
            status = None
            if not os.path.isdir(root):
                result['skipped'].append({'path': shown, 'reason': 'folder_missing'})
                continue
            if not os.path.isfile(dst):
                status = 'missing'
            else:
                try:
                    now = _stat_entry(dst)
                except OSError:
                    now = None
                if now != (entry.get('size'), entry.get('mtime_ns')):
                    status = 'changed'
                elif os.path.lexists(src):
                    status = 'taken'
            if status is None:
                try:
                    os.makedirs(os.path.dirname(src), exist_ok=True)
                    if not _rename_new(dst, src):
                        status = 'taken'
                except OSError:
                    result['skipped'].append({'path': shown, 'reason': 'failed'})
                    continue
            if status is None:
                status = 'moved'
                result['moved' if entry.get('kind') == 'subtitle' else 'audio'] += 1
                emptied[os.path.dirname(dst)] = entry['target_root']
            else:
                result['skipped'].append({'path': shown, 'reason': status})
            _append([{'op': 'back', 'id': entry['id'], 'at': at, 'status': status}])
        for folder in sorted(emptied, key=len, reverse=True):
            _drop_empty(folder, emptied[folder])
    return result
