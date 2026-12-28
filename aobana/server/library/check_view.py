import gzip
import json
import os
import re
import sys

from aobana import paths
from aobana.media import ANALYSED as MEDIA_ANALYSED
from aobana.server.library import library

PAGE = 200
HEAD_WIDTH = 20
HISTORY_FORMAT = 2
# The header's shape: a view of another format, an older app's, is built again
VIEW_FORMAT = 3


def folder_keys(names):
    dirs = [re.split(r'[\\/]', name or '')[:-1] for name in names]
    shared = 0
    while dirs and all(len(d) > shared for d in dirs) and len({d[shared] for d in dirs}) == 1:
        shared += 1
    return ['/'.join(d[:shared + 1]) for d in dirs]


def _by_folder(rows, name_of):
    groups = {}
    for row, key in zip(rows, folder_keys([name_of(r) for r in rows])):
        groups.setdefault(key, []).append(row)
    order = sorted(groups, key=lambda f: (-len(groups[f]), f.casefold(), f))
    return [r for f in order for r in groups[f]], [[f, len(groups[f])] for f in order]


def _overruled(group, keepers_of):
    indexed = [m for m in group['members'] if not m.get('saved')]
    if len(indexed) != 1 or indexed[0]['name'] == group['keeper']:
        return False
    return any(other is not group and any(m['name'] == group['keeper'] for m in other['members'])
               for other in keepers_of.get((group['media'], indexed[0]['name']), ()))


def actionable_groups(groups):
    keepers_of = {}
    for group in groups:
        keepers_of.setdefault((group['media'], group['keeper']), []).append(group)
    out = []
    for group in groups:
        if _overruled(group, keepers_of):
            continue
        if any(library.needs_exclusion(group, m, group['keeper']) for m in group['members']) or any(
                m['name'] == group['keeper'] and (m.get('saved') or {}).get('reason') == 'duplicate' for m in group['members']):
            out.append(group)
    return out


def _folders_of(rows):
    rows, folders = _by_folder(rows, lambda i: i['name'])
    return rows, {'folders': folders}


def _sections(report):
    out = []
    queued = report.get('pending_items') or []
    queued_names = {i['name'] for i in queued}
    due = (report.get('repair') or {}).get('items') or []
    out.append(('pending', *_folders_of(queued)))
    out.append(('reindex', *_folders_of([i for i in due if i['name'] not in queued_names])))
    out.append(('repair-doc', due, {}))
    recheck = report.get('recheck') or []
    for media in MEDIA_ANALYSED:
        for name, dups in (('recheck-dups', True), ('recheck', False)):
            rows = [i for i in recheck if i['media'] == media and (i['saved'] == 'duplicate' and not i.get('now')) == dups]
            if rows:
                rows, folders = _by_folder(rows, lambda i: i['name'])
                out.append((f'{name}:{media}', rows, {'keys': [f"{i['media']}\t{i['name']}" for i in rows], 'folders': folders}))
    groups = report.get('groups') or []
    books = {item['name']: item for item in report.get('items', []) if item['media'] == 'epub' and item.get('title')}
    for media in MEDIA_ANALYSED:
        reasons = {}
        for item in report.get('items', []):
            if item['media'] != media or item.get('filtered') or item['reason'] == 'duplicate_kept':
                continue
            if item['reason'] == 'duplicate' and groups:
                continue
            reasons.setdefault(item['reason'], []).append(item)
        for reason, rows in reasons.items():
            rows, folders = _by_folder(rows, lambda i: i['name'])
            # A folder's ticks for its own box: [folder, rows, of them the ones that can be ticked]
            at = 0
            for folder in folders:
                folder.append(sum(r['reason'] in library.FILTERABLE for r in rows[at:at + folder[1]]))
                at += folder[1]
            out.append((f'find:{media}:{reason}', rows,
                        {'ids': [int(i['id']) for i in rows if i['reason'] in library.FILTERABLE], 'folders': folders}))
        listed = actionable_groups([g for g in groups if g['media'] == media]) if groups else []
        if listed:
            for group in listed:
                for member in group['members']:
                    book = books.get(member['name']) if media == 'epub' else None
                    if book:
                        member['title'], member['author'] = book.get('title'), book.get('author')
            listed, folders = _by_folder(listed, lambda g: g['keeper'])
            out.append((f'dup:{media}', listed, {'folders': folders,
                'groups': [[g['id'], g['keeper']] for g in listed],
                'size': sum(sum(library.needs_exclusion(g, m, g['keeper']) for m in g['members']) for g in listed)}))
    return out


def history_dir():
    return paths.companion('history')


def _history_name(report):
    stamp = re.sub(r'[^0-9]', '', str(report.get('generated_at') or ''))[:14]
    tag = re.sub(r'[^A-Za-z0-9]', '', str(report.get('selection_generation') or report.get('generation') or ''))[-12:]
    return f'{stamp or "0"}-{tag or "x"}.json.gz'


def list_key(name):
    if name == 'repair-doc':
        return None
    m = re.fullmatch(r'find:(\w+):duplicate', name)
    return f'dup:{m.group(1)}' if m else name


def list_media(key):
    if key in ('pending', 'reindex'):
        return 'subs'
    return key.split(':')[1] if ':' in key else None


def snapshot(report, sections):
    files = {}
    for media, summary in (report.get('summary') or {}).items():
        if isinstance(summary, dict) and type(summary.get('files')) is int:
            files[media] = summary['files']
    counts = {}
    for name, rows, extra in sections:
        key = list_key(name)
        n = extra.get('size', 0) if name.startswith('dup:') else len(rows)
        if key and n:
            counts[key] = counts.get(key, 0) + n
    return {'format': HISTORY_FORMAT, 'generation': report.get('selection_generation') or report.get('generation'),
            'generated_at': report.get('generated_at'), 'files': files, 'counts': counts}


def write_history(report, snap, folder=None):
    folder = folder or history_dir()
    path = os.path.join(folder, _history_name(report))
    # A file of its own name it cannot read (damaged, or an older format) is written again
    if os.path.exists(path) and _read_snapshot(path) is not None:
        return True
    tmp = f'{path}.{os.getpid()}.tmp'
    try:
        data = gzip.compress(json.dumps(snap, ensure_ascii=False, separators=(',', ':')).encode('utf-8'))
        paths.make_dirs(folder)
        with open(tmp, 'wb') as out:
            out.write(data)
        os.replace(tmp, path)
        return True
    except OSError:
        try:
            os.remove(tmp)
        except OSError:
            pass
        return False


def _read_snapshot(path):
    try:
        with gzip.open(path, 'rt', encoding='utf-8') as fh:
            before = json.load(fh)
    except Exception:
        # A damaged file raises what its damage gives (OSError, EOFError, zlib.error, ValueError): any is unreadable
        return None
    if not isinstance(before, dict) or before.get('format') != HISTORY_FORMAT:
        return None
    if not isinstance(before.get('files'), dict) or not isinstance(before.get('counts'), dict):
        return None
    return before


def read_before(report, folder=None):
    folder = folder or history_dir()
    mine = _history_name(report)
    try:
        names = sorted((n for n in os.listdir(folder) if n.endswith('.json.gz') and n < mine), reverse=True)
    except OSError:
        return None
    for name in names:
        before = _read_snapshot(os.path.join(folder, name))
        if before:
            return before
    return None


def changes(before, now):
    if not before:
        return None
    had = {m for m, n in before['files'].items() if isinstance(n, int)}
    files = {m: [before['files'][m], n] for m, n in now['files'].items() if m in had and before['files'][m] != n}
    was = {k: v if type(v) is int else 0 for k, v in before['counts'].items()}
    counts = {}
    for k in set(now['counts']) | set(was):
        if list_media(k) not in had:
            continue
        pair = [was.get(k, 0), now['counts'].get(k, 0)]
        if pair[0] != pair[1] or k.startswith('recheck'):
            counts[k] = pair
    return {'files': files, 'counts': counts}


def _history(report, sections):
    try:
        # This Check's own snapshot, kept at its end: a save after it moves a list's count, never its dot
        own = _read_snapshot(os.path.join(history_dir(), _history_name(report)))
        now = own or snapshot(report, sections)
        found = changes(read_before(report), now)
        if own is None:
            write_history(report, now)
        return found
    except Exception:
        # The tab shows no dots then; its lists are the same
        return None


def build(path, key):
    report = library.analysis_report(with_key=True)
    header = {'key': key, 'format': VIEW_FORMAT, 'report': None, 'sections': {}, 'changes': None}
    tmp = f'{path}.{os.getpid()}.tmp'
    try:
        with open(tmp, 'wb') as out:
            out.write(b'0' * HEAD_WIDTH + b'\n')
            if report is not None:
                header['report'] = {k: v for k, v in report.items()
                                    if k not in ('items', 'groups', 'recheck', 'repair', 'pending_items', 'last_attempt')}
                header['report']['repair_meta'] = {k: v for k, v in (report.get('repair') or {}).items() if k != 'items'}
                sections = _sections(report)
                header['changes'] = _history(report, sections)
                for name, rows, extra in sections:
                    pages = []
                    for n, row in enumerate(rows):
                        if n % PAGE == 0:
                            pages.append(out.tell())
                        out.write(json.dumps(row, ensure_ascii=False, separators=(',', ':')).encode('utf-8') + b'\n')
                    header['sections'][name] = dict(extra, count=len(rows), pages=pages)
            at = out.tell()
            out.write(json.dumps(header, ensure_ascii=False, separators=(',', ':')).encode('utf-8') + b'\n')
            out.seek(0)
            out.write(str(at).rjust(HEAD_WIDTH, '0').encode('ascii'))
        library.replace_retrying(tmp, path)
    except BaseException:
        # A view that failed leaves no partial file: it can be hundreds of MB
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def read_header(path):
    with open(path, 'rb') as fh:
        at = int(fh.readline())
        fh.seek(at)
        return json.loads(fh.readline())


def read_rows(path, section, start, limit):
    pages = section['pages']
    if start >= section['count'] or limit <= 0:
        return []
    with open(path, 'rb') as fh:
        fh.seek(pages[start // PAGE])
        for _ in range(start % PAGE):
            fh.readline()
        return [json.loads(fh.readline()) for _ in range(min(limit, section['count'] - start))]


def _save():
    request = json.loads(sys.stdin.buffer.read().decode('utf-8'))
    library._save_progress = lambda done, total: print(json.dumps({'progress': [done, total]}), flush=True)
    error, result = library.filter_flagged(request.get('ids') or [], request.get('generation'), request.get('choices') or [])
    print(json.dumps({'result': [error, result]}, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    if sys.argv[1:2] == ['--view']:
        key = json.loads(sys.argv[2])
        if [k[0] for k in key] != [k[0] for k in library._view_key()]:
            sys.exit('check_view: the server reads other files than this process')
        build(library.view_path(), key)
    elif sys.argv[1:2] == ['--save']:
        _save()
    else:
        sys.exit('usage: check_view --view KEY | --save')
