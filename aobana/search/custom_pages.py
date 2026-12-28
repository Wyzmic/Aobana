import html
import json
import threading
from collections import OrderedDict
from aobana.search.reading import reading_star_alone, reading_star_inside, reading_star_reading
from aobana.search.titles import format_custom_title, get_sort_key
from aobana.utils import title_filter_match, title_filter_words, name_key
from aobana.search import custom
from aobana.search import custom_search


# Default follows each source's own order, then natural names.
FOLDER_SORTS = {
    'name': lambda r: get_sort_key(r['title']),
    'parts_desc': lambda r: -r.get('files', 1),
    'parts_asc': lambda r: r.get('files', 1),
    'lines_desc': lambda r: -(r.get('lines') or 0),
    'lines_asc': lambda r: r.get('lines') or 0,
}


def folder_page(conn, path='', needle='', mode='title', offset=0, limit=500, exact=False, ruby_only=False, sort='default',
                stop=None, read_at=None, counts=None):
    T = custom.table_of(conn)
    path = name_key(path).strip('/')
    if any(p in ('.', '..') for p in path.split('/')):
        return None
    folder = conn.execute(f'SELECT * FROM {T}_folders WHERE path = ?', (path,)).fetchone()
    if folder is None:
        return None
    shelf = custom.shelf_of(conn)

    def relative_title(item):
        return format_custom_title(item['path'][len(path) + 1:] if path and item['path'].startswith(path + '/') else item['path'])
    kinds = shelf.kinds.get(path, ())
    introduction = shelf.introduction.get(path)
    rows, hl, known_of = [], None, None
    if needle and mode == 'content':
        ids = {shelf.rows[n][0]: shelf.rows[n][6] for n in shelf.shown_below(path)}
        rows, known_of, hl = custom_search.folder_order(conn, path, ids, needle, exact, ruby_only, sort, stop)
    elif title_filter_words(needle):
        words = title_filter_words(needle)
        from aobana.search.furigana import name_filter_texts
        # As the Media list's works and the names inside them: the folders whose own name matches,
        # then the files whose own name does; a matching folder stands for every file in it
        for child in conn.execute(f'SELECT * FROM {T}_folders WHERE files > 0 AND path != ? ORDER BY order_key, path', (path,)):
            child = dict(child)
            if (path and not child['path'].startswith(path + '/')) or not title_filter_match(words, *name_filter_texts(child['name'])):
                continue
            # A folder of one file under its own name is that file, as when browsing
            if child['files'] == 1 and child['path'] in shelf.lone:
                continue
            rows.append(dict(child, type='folder', title=child['name'],
                             relative_title='｜'.join(child['path'][len(path) + 1 if path else 0:].split('/'))))
        own_name = lambda n: format_custom_title(shelf.rows[n][6].rpartition('/')[2]).rpartition('｜')[2]
        rows.extend(shelf.fields(n) for n in shelf.shown_below(path) if title_filter_match(words, *name_filter_texts(own_name(n))))
    else:
        for child in conn.execute(f'SELECT * FROM {T}_folders WHERE parent = ? AND path != ? ORDER BY order_key, name', (path, path)):
            child = dict(child)
            if not child['files']:
                continue
            # A folder is a folder, one file in it or more, but for its one file under its own name
            alone = shelf.lone.get(child['path'])
            if alone is not None and alone not in shelf.folder_pages:
                rows.append(dict(shelf.fields(alone), shown_in=path))
            else:
                rows.append(dict(child, type='folder', title=child['name']))
        shown = {r['path'] for r in rows if r['type'] == 'file'}
        rows.extend(shelf.fields(n) for n in shelf.direct.get(path, ()) if n != introduction and shelf.rows[n][6] not in shown)
        if 'md' in kinds:
            rows.sort(key=lambda r: (r.get('order_key', ''), r['path']))
        if path and '/' not in path and 'md' not in kinds:
            rows.sort(key=lambda r: get_sort_key(r['title']))
    unread_from = None
    if mode != 'content' and sort in FOLDER_SORTS:
        # A title search keeps its folders above its files, each sorted
        rows.sort(key=lambda r: (bool(needle) and r['type'] != 'folder', FOLDER_SORTS[sort](r)))
    elif mode != 'content' and sort == 'read_desc' and read_at:
        # The folders last read in Reading mode first, a read anywhere inside one counting for it
        here = custom.media_of(conn)
        read = [(f, at) for (m, f), at in read_at.items() if m == here]

        def last_read(r):
            if r['type'] != 'folder':
                return 0
            return max((at for f, at in read if f == r['path'] or f.startswith(r['path'] + '/')), default=0)
        rows.sort(key=lambda r: (bool(needle) and r['type'] != 'folder', -last_read(r)))
        # The 未読 line, as in the Media list; a title search's files keep their own heading below.
        # A folder's own files are read with the folder, not one by one: where they stand beside
        # subfolders, no line.
        folders = sum(r['type'] == 'folder' for r in rows)
        listed = folders if needle else len(rows)
        read = sum(1 for r in rows if last_read(r) > 0)
        if 0 < read < listed and (needle or folders == len(rows)):
            unread_from = read
    elif mode != 'content' and sort in ('known_desc', 'known_asc') and counts is not None:
        # The share of the words known, a folder's the sum of its files' counts, as in the Media
        # list; one with nothing counted goes last
        from aobana.search.coverage import figure

        def folder_sum(folder):
            found = [c for c in (counts.get(shelf.rows[n][0]) for n in shelf.below.get(folder, ())) if c]
            return [sum(v) for v in zip(*found)]
        for r in rows:
            c = folder_sum(r['path']) if r['type'] == 'folder' else counts.get(r['id'])
            r['coverage'] = figure(c) if c else None
        known = lambda r: r['coverage']['known'] if r['coverage'] and r['coverage']['known'] is not None else None
        rows.sort(key=lambda r: (bool(needle) and r['type'] != 'folder', known(r) is None,
                                 0 if known(r) is None else (known(r) if sort == 'known_asc' else -known(r))))
    # The 収録数 sorts are offered only where they reorder something: two counts or more in the list
    parts_vary = mode != 'content' and len({FOLDER_SORTS['parts_asc'](r) for r in rows}) > 1
    offset = max(0, offset)
    limit = max(0, limit)
    page = rows[offset:offset + limit]
    if hl is not None:
        # The hits of this page alone are read; each file's place as the list shows it, not its path on disk
        found = {r['rowid']: dict(r) for r in conn.execute(
            f"SELECT rowid, source_id, file, line FROM {T} WHERE rowid IN ({','.join('?' * len(page))})", page.tolist())}
        # A row an index run took out since the order was made is left out
        shown = [(n, found[rowid]) for n, rowid in enumerate(page, offset) if rowid in found and found[rowid]['source_id'] in ids]
        page = [dict(row, type='hit', path=ids[row['source_id']]) for _, row in shown]
        if known_of is not None:
            for (n, _), item in zip(shown, page):
                known, total, i1 = known_of[3 * n:3 * n + 3]
                item['knowledge'] = {'known': known, 'total': total, 'i1': bool(i1)}
    lines = custom.custom_lines_of(conn, [item['rowid'] for item in page]) if hl is not None else None
    for item in page:
        # Only the page's hits are drawn: 21,394 hits took 5.8 s, all but 500 thrown away
        if hl is not None:
            custom.decorate_result(item, conn, hl, lines)
        if needle and 'relative_title' not in item:
            item['relative_title'] = relative_title(item)
    return {'path': path, 'parent': path.rpartition('/')[0], 'folder': dict(folder),
            'items': page, 'total': len(rows), 'has_more': offset + limit < len(rows), 'parts_vary': parts_vary,
            'unread_from': unread_from,
            # Why a reading search found nothing (`学*生＝がくせい`, `生＝せい*`), as /api/search says it
            'reading_star_inside': reading_star_inside(needle) if needle and not exact else [],
            'reading_star_reading': reading_star_reading(needle) if needle and not exact else [],
            'reading_star_alone': reading_star_alone(needle) if needle and not exact else [],
            'folders': sum(r['type'] == 'folder' for r in rows) if needle and mode != 'content' else 0,
            # Reading mode opens a folder of .txt and .md files only
            'readable': bool(kinds) and all(kind in PAGED_KINDS for kind in kinds),
            'page': file_page(conn, shelf.rows[introduction][1]) if introduction is not None and not needle else None}


def _content(conn):
    T = custom.table_of(conn)
    if conn.execute(f"SELECT 1 FROM sqlite_master WHERE name = '{T}_quiet'").fetchone() is None:
        return f'{T}_content'
    return f'(SELECT id, c0, c1, c2 FROM {T}_content UNION ALL SELECT rowid, source_id, file, line FROM {T}_quiet)'


# A .txt or .md file is read a page at a time, as an episode is: a .txt of 102,033 lines took
# 14 s and 40 MB as one answer. A .md page starts and ends at a heading, so a fold is never cut.
PAGED_KINDS = ('txt', 'md')
PAGE_LINES = 500
CONTEXT_ABOVE = 200


def _page_bounds(starts, total, offset, limit, at=None, before=None):
    import bisect
    reach = 4 * limit

    def back(i):
        if starts is None:
            return i
        k = bisect.bisect_right(starts, i) - 1
        return starts[k] if k >= 0 and i - starts[k] <= reach else i

    def ahead(i):
        if starts is None or i >= total:
            return min(i, total)
        k = bisect.bisect_left(starts, i)
        to = starts[k] if k < len(starts) else total
        return to if to - i <= reach else i
    if before is not None:
        end = max(0, min(before, total))
        return back(max(0, end - limit)), end
    start = max(0, at - CONTEXT_ABOVE) if at is not None else offset
    start = back(min(max(0, start), total))
    return start, max(ahead(min(total, start + limit)), min(total, start + 1))


# The lines of the last files drawn with no search: a page, Reading mode and ▶ each ask for the
# same whole file, and drawing it is most of the answer. A re-index or another reading table is a new key.
_DRAWN = OrderedDict()
_DRAWN_LOCK = threading.Lock()
_DRAWN_FILES = 4
_DRAWN_KEYS = ('line_html', 'display_line')


def _drawn_lines(conn, source):
    from aobana.search.result_cache import _rules_version, db_fingerprint
    key = (db_fingerprint(conn), source['id'], source['relpath'], _rules_version())
    with _DRAWN_LOCK:
        lines = _DRAWN.setdefault(key, {})
        _DRAWN.move_to_end(key)
        while len(_DRAWN) > _DRAWN_FILES:
            _DRAWN.popitem(last=False)
    return lines


def file_page(conn, file, needle='', exact=False, ruby_only=False, stop=None, offset=0, limit=None, at=None, before=None,
              heading='', draw=True):
    T = custom.table_of(conn)
    source = custom.source_row(conn, file)
    if source is None:
        return None
    # A search on a file page keeps its matching lines only, highlighted
    hits, hl = None, None
    if needle:
        first, last = conn.execute(f'SELECT MIN(id), MAX(id) FROM {T}_content WHERE c0 = ?', (source['id'],)).fetchone()
        sql, args, hl = custom_search._content_where(needle, exact, ruby_only, conn, stop, (first or 0, last or 0))
        hits = {r[0] for r in conn.execute(f'SELECT rowid FROM custom WHERE ({sql}) AND source_id = ?', (*args, source['id']))}
    sections = [dict(s) for s in conn.execute('SELECT section_no, heading FROM custom_sections WHERE source_id = ? ORDER BY section_no', (source['id'],))]
    # タイトル順 on a file page sorts its folds by the folders' key
    for s in sections:
        if s['heading']:
            s['sort_key'] = get_sort_key(s['heading']).hex()
    # Every line's place first, the lines of the page alone drawn
    order = [(r[0], r[1]) for r in conn.execute(f'SELECT c.id, l.section_no FROM {_content(conn)} c JOIN custom_lines l ON l.rowid = c.id '
                                                f'WHERE c.c0 = ? ORDER BY c.id', (source['id'],))
             if hits is None or r[0] in hits]
    # A .md fold starts at each heading, as the page groups them
    titled = {s['section_no']: s['heading'] for s in sections if s['heading']} if source['kind'] == 'md' else {}

    def fold_firsts(rows):
        return [i for i, (_, sec) in enumerate(rows) if i == 0 or (sec != rows[i - 1][1] and sec in titled)]
    firsts = fold_firsts(order)
    # Whether the page folds, and its one-line folds, are the whole file's
    fold_lines, counts, fold_of = len(order), {}, None
    for i, (_, sec) in enumerate(order):
        if sec in titled and (i == 0 or sec != order[i - 1][1]):
            fold_of = sec
        counts[fold_of] = counts.get(fold_of, 0) + 1
    if title_filter_words(heading) and source['kind'] in PAGED_KINDS:
        words, first, fold_of, kept = title_filter_words(heading), set(firsts), None, []
        for i, row in enumerate(order):
            if i in first:
                fold_of = titled.get(row[1])
            if fold_of and title_filter_match(words, fold_of):
                kept.append(row)
        order = kept
        firsts = fold_firsts(order)
    total = len(order)
    start, end = 0, total
    if limit is not None and source['kind'] in PAGED_KINDS:
        place = next((i for i, (rowid, _) in enumerate(order) if rowid == at), None) if at is not None else None
        start, end = _page_bounds(firsts if titled else None, total, offset, limit, place, before)
    page = order[start:end]
    wanted = {rowid for rowid, _ in page}
    rows = []
    drawn = _drawn_lines(conn, source) if page and draw and hl is None else None
    if page:
        for r in conn.execute(f'SELECT c.id AS rowid, c.c1 AS file, c.c2 AS line, l.* FROM {_content(conn)} c JOIN {T}_lines l ON l.rowid = c.id '
                              f'WHERE c.c0 = ? AND c.id BETWEEN ? AND ? ORDER BY c.id', (source['id'], page[0][0], page[-1][0])):
            if r['rowid'] not in wanted:
                continue
            item = dict(r)
            item['marks'] = json.loads(item['marks'] or '[]')
            if draw:
                kept = drawn.get(r['rowid']) if drawn is not None else None
                if kept is not None:
                    item.update(zip(_DRAWN_KEYS, kept))
                else:
                    custom.draw_row(item, hl)
                    if drawn is not None:
                        drawn[r['rowid']] = tuple(item[k] for k in _DRAWN_KEYS)
            rows.append(item)
    if (start, end) != (0, total):
        # A page's own sections: those its lines are in, and the empty ones before its next heading
        lo = page[0][1] if start else None
        hi = order[end][1] if end < total else None
        sections = [s for s in sections if (lo is None or s['section_no'] >= lo)
                    and (hi is None or s['section_no'] < hi or s['section_no'] == page[-1][1])]
    logical = source['relpath']
    if source['kind'] == 'md' and conn.execute('SELECT 1 FROM sqlite_master WHERE name = ?', (f'{T}_source_meta',)).fetchone():
        meta = custom._row_named(conn, f'{T}_source_meta', source['relpath'], 'path')
        logical = meta[0] if meta else logical
    return {'file': source['relpath'], 'path': logical, 'title': format_custom_title(logical), 'kind': source['kind'], 'lines': rows, 'sections': sections,
            'start': start, 'end': end, 'total': total, 'fold_lines': fold_lines, 'headed': len(titled),
            'reading_star_inside': reading_star_inside(needle) if needle and not exact else [],
            'reading_star_reading': reading_star_reading(needle) if needle and not exact else [],
            'reading_star_alone': reading_star_alone(needle) if needle and not exact else [],
            'all_one': all(n <= 1 for sec, n in counts.items() if sec is not None)}


def reader_place(conn, rowid, file, text):
    T = custom.table_of(conn)
    source = custom.source_row(conn, file, 'id, relpath, category, kind, lines, order_key')
    if source is None:
        return None
    # Only a Markdown page has a place of its own
    meta = custom._row_named(conn, f'{T}_source_meta', source['relpath'], 'path') if source['kind'] == 'md' and conn.execute(
        'SELECT 1 FROM sqlite_master WHERE name = ?', (f'{T}_source_meta',)).fetchone() else None
    row = conn.execute(f'SELECT c0, c2 FROM {_content(conn)} WHERE id = ?', (rowid,)).fetchone()
    found = row is not None and row[0] == source['id'] and (not text or row[1] == text)
    folder = (meta[0] if meta else name_key(source['relpath'])).rpartition('/')[0] or source['category']
    shelf = custom.shelf_of(conn)
    alone = shelf.lone.get(folder)
    if alone is not None and shelf.rows[alone][0] == source['id']:
        folder = folder.rpartition('/')[0]
    return {'file': source['relpath'], 'folder': source['category'], 'path': folder, 'found': found}


def context_page(conn, rowid, file='', query='', before=3, after=3, exact=False, ruby_only=False):
    T = custom.table_of(conn)
    target = conn.execute(f'SELECT c.c0 AS source_id, c.c1 AS file, l.* FROM {T}_lines l JOIN {T}_content c ON c.id = l.rowid WHERE l.rowid = ?', (rowid,)).fetchone()
    if target is None or (file and name_key(target['file']) != name_key(file)):
        return {'lines': [], 'focus_index': 0}
    candidates = [dict(r) for r in conn.execute(f'SELECT c.id AS rowid, c.c1 AS file, c.c2 AS line, l.* FROM {_content(conn)} c JOIN custom_lines l ON l.rowid = c.id '
                                                f'WHERE c.c0 = ? AND l.section_no IS ? ORDER BY c.id',
                                                (target['source_id'], target['section_no']))]
    focus = next(i for i, r in enumerate(candidates) if r['rowid'] == rowid)
    start = max(0, focus - before)
    window = candidates[start:focus + after + 1]
    from aobana.search.engine import query_highlight_args
    for item in window:
        item['marks'] = json.loads(item['marks'] or '[]')
        custom.draw_row(item, query_highlight_args(query, 'custom', exact, ruby_only))
    # Lines spaced as every other media's context: a paragraph gap is the reader's, not a second spacer here
    context = []
    for i, item in enumerate(window):
        heading = f'<div class="custom-heading">{html.escape(item["heading"])}</div>' if i == 0 and item['heading'] else ''
        context.append(heading + item['display_line'])
    return {'context': '<div class="spacer"></div>'.join(context), 'lines': [r['display_line'] for r in window],
            'match': focus - start, 'text': candidates[focus]['line'], 'focus_index': focus - start,
            'rows': window, 'media_type': custom.media_of(conn)}
