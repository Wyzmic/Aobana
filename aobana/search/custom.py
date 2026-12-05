import contextvars
import functools
import html
from html.parser import HTMLParser
import json
import os
import time

from aobana import paths
from aobana.search.furigana import highlight_and_furigana, work_key
from aobana.search.reading import parse_reading_terms, row_matches, ruby_only_cannot_match
from aobana.search.titles import format_custom_title, get_sort_key
from aobana.utils import load_ruby_trims, title_filter_match, title_filter_words, name_key, ruby_merge_key


@functools.lru_cache(maxsize=2)
def _audio_only_at(second):
    # The ♪ is the page's own: a server Aobana Reibun started searches every line (its Req. Audio picks)
    if os.environ.get('AOBANA_CLIENT') == 'reibun':
        return False
    if not paths.search_audio_only():
        return False
    # The page has the ♪ only while a media with audio is on: with none on, what it last saved is not read
    return bool(paths.media_state().get('audio'))


# The ♪ is a switch on the search page: a work's own search on its page (origin=media) shows no switch and reads every line
_WORK_PAGE = contextvars.ContextVar('aobana_work_page_search', default=False)


def set_work_page_search(on):
    _WORK_PAGE.set(bool(on))


def audio_only():
    if _WORK_PAGE.get():
        return False
    return _audio_only_at(int(time.monotonic()))


def draw_row(row, highlight=None):
    row['line_html'] = draw_line(row['line'], row['marks'], row.get('file', ''), highlight)
    row['display_line'] = row['line_html']


@functools.lru_cache(maxsize=1)
def _trims():
    return load_ruby_trims(paths.RUBY_TABLES_PATH)


def attach_ruby(text, marks):
    # A reading the text wrote over its word (utils.custom_ruby) covers that word, or the part a
    # ruling of the ruby_trim table names: 盲目的文刃(もんじん) over 文刃
    attached = {}
    for i, (kind, start, end, value) in enumerate(marks):
        if kind == 'ruby' and start < end:
            reading = value.partition(':')[2]
            cut = _trims().get((text[start:end], ruby_merge_key(reading)), 0)
            attached[i] = (start + cut, end, reading)
    return attached


VOID_TAGS = {'br', 'img', 'wbr', 'hr'}


# A Markdown file's own styles, drawn in Reading mode when it reads the file (the index keeps none)
MD_STYLES = {
    'md_b': 'font-weight:bold',
    'md_i': 'font-style:italic',
    'md_s': 'text-decoration:line-through',
    'md_mark': 'background:var(--mark-bg, rgba(250, 204, 21, 0.3))',
    'md_code': "font-family:ui-monospace, SFMono-Regular, Consolas, 'Noto Sans Mono', monospace;font-size:0.9em;background:var(--bg-inset)",
}

def link_open(value, style=None):
    kind, _, target = value.partition(':')
    attr = html.escape(target, quote=True)
    styled = f' style="{style}"' if style else ''
    if kind == 'url':
        return f'<a class="rm-md-url" href="{attr}" data-rm-url="{attr}" target="_blank" rel="noopener noreferrer"{styled}>'
    return f'<a class="rm-md-page" data-rm-custom-file="{attr}"{styled}>'


class MarkedHTML(HTMLParser):
    def __init__(self, attached, marks=()):
        super().__init__(convert_charrefs=True)
        self.styles = [(start, end, MD_STYLES[kind]) for kind, start, end, _ in marks if kind in MD_STYLES]
        self.links = [(start, end, value) for kind, start, end, value in marks if kind == 'md_link' and value]
        self.run = None
        self.run_close = '</span>'
        self.parts = []
        self.text_pos = 0
        self.in_reading = 0
        self.open_tags = []
        self.opens = {s: r for s, e, r in attached.values()}
        self.closes = {e: r for s, e, r in attached.values()}

    def end_run(self):
        if self.run is not None:
            self.parts.append(self.run_close)
            self.run = None

    def handle_starttag(self, tag, attrs):
        self.end_run()
        if tag == 'rt':
            self.in_reading += 1
        elif tag not in VOID_TAGS and not self.in_reading:
            self.open_tags.append((tag, self.get_starttag_text()))
        self.parts.append(self.get_starttag_text())

    def handle_endtag(self, tag):
        self.end_run()
        self.parts.append(f'</{tag}>')
        if tag == 'rt':
            self.in_reading -= 1
        elif not self.in_reading and self.open_tags and self.open_tags[-1][0] == tag:
            self.open_tags.pop()

    def around(self, html_part):
        # A highlight open across a written reading's edge is closed and opened again there, or the
        # <b> ends inside the <ruby> and the browser draws the reading beside the word (盲目的文刃)
        closing = ''.join(f'</{t}>' for t, _ in reversed(self.open_tags))
        opening = ''.join(s for _, s in self.open_tags)
        self.parts.append(closing + html_part + opening)

    def handle_data(self, data):
        if self.in_reading:
            self.parts.append(html.escape(data))
            return
        for char in data:
            if self.text_pos in self.opens:
                self.end_run()
                self.around('<ruby>')
            style = ';'.join(v for start, end, v in self.styles if start <= self.text_pos < end) or None
            link = next((v for start, end, v in self.links if start <= self.text_pos < end), None)
            key = (style, link) if link else style
            if key != self.run:
                self.end_run()
                if link:
                    self.parts.append(link_open(link, style))
                    self.run, self.run_close = key, '</a>'
                elif style:
                    self.parts.append(f'<span style="{style}">')
                    self.run, self.run_close = key, '</span>'
            self.parts.append(html.escape(char))
            self.text_pos += 1
            if self.text_pos in self.closes:
                self.end_run()
                self.around(f'<rt>{html.escape(self.closes[self.text_pos])}</rt></ruby>')


def draw_line(text, marks, file='', highlight=None):
    args = {'content_bases': [], 'q': '', 'mark': False, 'bold': False, 'work': work_key('custom', file)}
    args.update(highlight or {})
    rendered = highlight_and_furigana(text, **args)
    parser = MarkedHTML(attach_ruby(text, marks or []), marks or [])
    parser.feed(rendered)
    parser.end_run()
    return f'<span class="custom-text">{"".join(parser.parts)}</span>'


def custom_lines_of(conn, rowids):
    out = {}
    for k in range(0, len(rowids), 500):
        part = rowids[k:k + 500]
        out.update((r['rowid'], r) for r in conn.execute(
            f"SELECT * FROM custom_lines WHERE rowid IN ({','.join('?' * len(part))})", part))
    return out


def decorate_result(row, conn, highlight, lines=None):
    if lines is not None:
        data = lines.get(row['rowid'])
    else:
        data = conn.execute('SELECT * FROM custom_lines WHERE rowid = ?', (row['rowid'],)).fetchone()
    if data is None:
        return False
    data = dict(data)
    row.update(data)
    row['marks'] = json.loads(data['marks'] or '[]')
    row['title'] = shown_title(conn, row['file'])
    draw_row(row, highlight)
    return True


_META_PATH_CACHE = {}


def _meta_paths(conn):
    from aobana.search.result_cache import db_fingerprint
    key = db_fingerprint(conn)
    cached = _META_PATH_CACHE.get(key)
    if cached is not None:
        return cached
    if conn.execute('SELECT 1 FROM sqlite_master WHERE name = ?', ('custom_source_meta',)).fetchone():
        mapping = {name_key(rel): path for rel, path in conn.execute('SELECT relpath, path FROM custom_source_meta')}
    else:
        mapping = {}
    if len(_META_PATH_CACHE) >= 4:
        _META_PATH_CACHE.clear()
    _META_PATH_CACHE[key] = mapping
    return mapping


def shown_title(conn, file):
    if file.lower().endswith('.md'):
        path = _meta_paths(conn).get(name_key(file))
        if path:
            return format_custom_title(path)
    return format_custom_title(file)


def _source_fields(row, metadata=None):
    out = dict(row)
    out['file'] = out['relpath']
    out['path'] = (metadata or {}).get(out['relpath'], {}).get('path', name_key(out['relpath']))
    out['title'] = format_custom_title(out['path'])
    out['type'] = 'file'
    return out


def lone_file_map(sources):
    counts = {}
    first = {}
    for s in sources:
        p = s['path']
        if '/' in p:
            parts = p.split('/')
            for n in range(1, len(parts)):
                k = '/'.join(parts[:n])
                counts[k] = counts.get(k, 0) + 1
                if counts[k] == 1:
                    first[k] = s
        else:
            k = s['category']
            counts[k] = counts.get(k, 0) + 1
            if counts[k] == 1:
                first[k] = s
    out = {}
    for folder, n in counts.items():
        if n != 1:
            continue
        s = first[folder]
        parent, _, name = s['path'].rpartition('/')
        if parent in ('', folder) and os.path.splitext(name)[0].casefold() == folder.rpartition('/')[2].casefold():
            out[folder] = s
    return out


def lone_file(sources, folder):
    inside = [s for s in sources if s['path'].startswith(folder + '/') or (s['category'] == folder and '/' not in s['path'])]
    if len(inside) != 1:
        return None
    parent, _, name = inside[0]['path'].rpartition('/')
    if parent not in ('', folder) or os.path.splitext(name)[0].casefold() != folder.rpartition('/')[2].casefold():
        return None
    return inside[0]


class _RelpathMap(dict):
    def get(self, key, default=None):
        v = super().get(key)
        return super().get(name_key(key), default) if v is None and isinstance(key, str) else (default if v is None else v)

    def __contains__(self, key):
        return super().__contains__(key) or (isinstance(key, str) and super().__contains__(name_key(key)))


def all_sources(conn):
    def rows(sql):
        cursor = conn.execute(sql)
        names = [d[0] for d in cursor.description]
        return [dict(zip(names, r)) for r in cursor]
    metadata = _RelpathMap({name_key(r['relpath']): r for r in rows('SELECT * FROM custom_source_meta')}) if conn.execute(
        'SELECT 1 FROM sqlite_master WHERE name = ?', ('custom_source_meta',)).fetchone() else _RelpathMap()
    return metadata, [_source_fields(r, metadata) for r in rows('SELECT id, relpath, category, kind, lines, order_key FROM sources ORDER BY order_key, relpath')]


# Default follows each source's own order, then natural names.
FOLDER_SORTS = {
    'name': lambda r: get_sort_key(r['title']),
    'parts_desc': lambda r: -r.get('files', 1),
    'parts_asc': lambda r: r.get('files', 1),
    'lines_desc': lambda r: -(r.get('lines') or 0),
    'lines_asc': lambda r: r.get('lines') or 0,
}


class Stopped(Exception):
    pass


def _excluded_where(phrase):
    from aobana.search.engine import QuotedTerm, excluded_sequence
    sql, args = 'instr(clean_text, ?) = 0 AND instr(line, ?) = 0', [str(phrase), str(phrase)]
    for sequence in () if isinstance(phrase, QuotedTerm) else excluded_sequence(str(phrase), 'custom'):
        sql, args = f"{sql} AND instr(' ' || base_forms || ' ', ?) = 0", [*args, f' {sequence} ']
    return sql, args


def _reading_where(needle, exact, ruby_only, conn, stop=None):
    from aobana.search.engine import analyze_query, _match_where, fts_phrase, like_escape, split_negated_terms
    from aobana.search.furigana import detect_script, line_analysis
    q_plain, terms, neg_terms, q_rest = parse_reading_terms(needle)
    rest = split_negated_terms(q_rest)[0].strip('""“”')
    excluded = split_negated_terms(q_plain)[1]
    if not terms and not rest:
        return '0', []

    def where(table):
        wheres, params = [], []
        if rest and exact:
            wheres.append('instr(clean_text, ?) > 0')
            params.append(rest)
        elif rest:
            _, bases, readings, _ = analyze_query(rest)
            found = _match_where(table, bases, readings, detect_script(rest))
            found = found or ('line LIKE ? ESCAPE char(92)', ['%' + like_escape(rest) + '%'])
            wheres.append(found[0])
            params.extend(found[1])
        for term in terms:
            found = None
            if not exact:
                _, bases, readings, _ = analyze_query(term.word)
                found = _match_where(table, bases, readings, detect_script(term.word))
                if found and len(term.lemmas) == 1:
                    lemmas = ' OR '.join(f'base_forms:{fts_phrase(lemma)}' for lemma in sorted(term.lemmas[0]))
                    found = (found[0], [f'({found[1][0]}) OR ({lemmas})'])
            if found:
                wheres.append(f'({table}.rowid IN (SELECT rowid FROM {table} WHERE {found[0]}) OR instr(clean_text, ?) > 0)')
                params.extend(found[1])
            else:
                wheres.append('instr(clean_text, ?) > 0')
            params.append(term.word)
        for phrase in excluded:
            sql, args = _excluded_where(phrase)
            wheres.append(sql)
            params.extend(args)
        return ' AND '.join(wheres), params

    from aobana.search import engine
    from aobana.search.engine import reading_prefilter
    from aobana.utils import has_token_lengths
    lens = has_token_lengths(conn)

    def select(table):
        # The search page's columns, so its prefilter skips the rows that cannot hold the word before Sudachi reads them
        cols = f'{table}.rowid, {table}.file, {table}.line, {table}.clean_text, {table}.readings, {table}.base_forms'
        if lens:
            return f'{cols}, token_lengths.lens FROM {table} LEFT JOIN token_lengths ON token_lengths.rowid = {table}.rowid'
        return f'{cols}, NULL FROM {table}'
    sql, args = where('custom')
    kept = []
    for rowid, file, line, clean_text, row_readings, row_bases, row_lens in conn.execute(
            f'SELECT {select("custom")} WHERE {sql}', args):
        # The connection's interrupt is lost when it lands between statements: the flag is not
        if stop and stop[0]:
            raise Stopped()
        work = work_key('custom', file)
        if terms and engine.READING_PREFILTER and not reading_prefilter(
                terms, line, clean_text, row_readings, 'custom', work, row_bases, row_lens):
            continue
        if ruby_only and terms and engine.READING_PREFILTER and ruby_only_cannot_match(terms, line, 'custom', work):
            continue
        if row_matches(line_analysis(line, work), terms, neg_terms, work, exact, ruby_only):
            kept.append(rowid)
    return 'rowid IN (SELECT value FROM json_each(?))', [json.dumps(kept)]


def _content_where(needle, exact, ruby_only, conn=None, stop=None):
    from aobana.search.engine import analyze_query, _match_where, query_highlight_args, like_escape, split_negated_terms
    from aobana.search.furigana import detect_script
    # `猫 -犬`: the words matched, and a line holding an excluded one left out, as the search page does
    wanted, excluded = split_negated_terms(needle)
    wanted = wanted.strip('""“”')

    if parse_reading_terms(needle)[1:3] != ((), ()):
        sql, args = _reading_where(needle, exact, ruby_only, conn, stop)
    elif not wanted:
        sql, args = '0', []
    else:
        _, bases, readings, _ = analyze_query(wanted)
        where = None if exact else _match_where('custom', bases, readings, detect_script(wanted))
        sql, args = where or ('clean_text LIKE ? ESCAPE char(92)', ['%' + like_escape(wanted) + '%'])
        for phrase in excluded:
            out_sql, out_args = _excluded_where(phrase)
            sql, args = f'({sql}) AND {out_sql}', [*args, *out_args]
    if ruby_only:
        sql = f'({sql}) AND EXISTS (SELECT 1 FROM custom_lines r WHERE r.rowid = custom.rowid AND r.marks LIKE ?)'
        args = [*args, '%"ruby"%']
    return f'({sql})', list(args), query_highlight_args(needle, 'custom')


def folder_page(conn, path='', needle='', mode='title', offset=0, limit=500, exact=False, ruby_only=False, sort='default',
                stop=None, read_at=None):
    path = name_key(path).strip('/')
    if any(p in ('.', '..') for p in path.split('/')):
        return None
    folder = conn.execute('SELECT * FROM custom_folders WHERE path = ?', (path,)).fetchone()
    if folder is None:
        return None
    metadata, sources = all_sources(conn)

    def below(item):
        return not path or item['path'].startswith(path + '/') or (item['category'] == path and '/' not in item['path'])
    def relative_title(item):
        return format_custom_title(item['path'][len(path) + 1:] if path and item['path'].startswith(path + '/') else item['path'])
    scoped = [s for s in sources if below(s) and not metadata.get(s['relpath'], {}).get('folder_page')]
    introduction = next((s for s in scoped if metadata.get(s['relpath'], {}).get('paired_folder') == path), None)
    rows, hl = [], None
    if needle and mode == 'content':
        sql, args, hl = _content_where(needle, exact, ruby_only, conn, stop)
        ids = {s['id']: s for s in scoped}
        if ids:
            id_list = sorted(ids)
            if len(id_list) <= 400:
                ph = ','.join('?' for _ in id_list)
                scoped_sql = f'({sql}) AND custom.rowid IN (SELECT id FROM custom_content WHERE c0 IN ({ph}))'
                scoped_args = [*args, *id_list]
            else:
                scoped_sql = f'({sql}) AND source_id BETWEEN ? AND ?'
                scoped_args = [*args, id_list[0], id_list[-1]]
        else:
            scoped_sql, scoped_args = None, None
        for r in (conn.execute(f'SELECT rowid, source_id, file, line FROM custom WHERE {scoped_sql} ORDER BY rowid', scoped_args) if scoped_sql else ()):
            if r['source_id'] not in ids:
                continue
            item = dict(r)
            # Its file's place as the list shows it, not its path on disk
            item.update(type='hit', path=ids[r['source_id']]['path'])
            rows.append(item)
    elif title_filter_words(needle):
        words = title_filter_words(needle)
        lone_map = lone_file_map(sources)
        from aobana.search.furigana import name_filter_texts
        # As the Media list's works and the names inside them: the folders whose own name matches,
        # then the files whose own name does; a matching folder stands for every file in it
        for child in conn.execute('SELECT * FROM custom_folders WHERE files > 0 AND path != ? ORDER BY order_key, path', (path,)):
            child = dict(child)
            if (path and not child['path'].startswith(path + '/')) or not title_filter_match(words, *name_filter_texts(child['name'])):
                continue
            # A folder of one file under its own name is that file, as when browsing
            if child['files'] == 1 and child['path'] in lone_map:
                continue
            rows.append(dict(child, type='folder', title=child['name'],
                             relative_title='｜'.join(child['path'][len(path) + 1 if path else 0:].split('/'))))
        rows.extend(s for s in scoped if title_filter_match(words, *name_filter_texts(relative_title(s).rpartition('｜')[2])))
    else:
        lone_map = lone_file_map(sources)
        for child in conn.execute('SELECT * FROM custom_folders WHERE parent = ? AND path != ? ORDER BY order_key, name', (path, path)):
            child = dict(child)
            if not child['files']:
                continue
            # A folder is a folder, one file in it or more, but for its one file under its own name
            alone = lone_map.get(child['path'])
            if alone is not None and alone in scoped:
                rows.append(dict(alone, shown_in=path))
            else:
                rows.append(dict(child, type='folder', title=child['name']))
        shown = {r['path'] for r in rows if r['type'] == 'file'}
        rows.extend(s for s in scoped if s is not introduction and s['path'] not in shown and (s['path'].rpartition('/')[0] == path or (s['category'] == path and '/' not in s['path'])))
        if any(s['kind'] == 'md' for s in scoped):
            rows.sort(key=lambda r: (r.get('order_key', ''), r['path']))
        if path and '/' not in path and not any(s['kind'] == 'md' for s in scoped):
            rows.sort(key=lambda r: get_sort_key(r['title']))
    unread_from = None
    if mode != 'content' and sort in FOLDER_SORTS:
        # A title search keeps its folders above its files, each sorted
        rows.sort(key=lambda r: (bool(needle) and r['type'] != 'folder', FOLDER_SORTS[sort](r)))
    elif mode != 'content' and sort == 'read_desc' and read_at:
        # The folders last read in Reading mode first, a read anywhere inside one counting for it
        read = [(f, at) for (m, f), at in read_at.items() if m == 'custom']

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
    # The 収録数 sorts are offered only where they reorder something: two counts or more in the list
    parts_vary = mode != 'content' and len({FOLDER_SORTS['parts_asc'](r) for r in rows}) > 1
    page = rows[offset:offset + limit]
    lines = custom_lines_of(conn, [item['rowid'] for item in page]) if hl is not None else None
    for item in page:
        # Only the page's hits are drawn: 21,394 hits took 5.8 s, all but 500 thrown away
        if hl is not None:
            decorate_result(item, conn, hl, lines)
        if needle and 'relative_title' not in item:
            item['relative_title'] = relative_title(item)
    return {'path': path, 'parent': path.rpartition('/')[0], 'folder': dict(folder),
            'items': page, 'total': len(rows), 'has_more': offset + limit < len(rows), 'parts_vary': parts_vary,
            'unread_from': unread_from,
            'folders': sum(r['type'] == 'folder' for r in rows) if needle and mode != 'content' else 0,
            # Reading mode opens a folder of .txt and .md files only
            'readable': bool(scoped) and all(s['kind'] in PAGED_KINDS for s in scoped),
            'page': file_page(conn, introduction['file']) if introduction and not needle else None}


def _content(conn):
    if conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'custom_quiet'").fetchone() is None:
        return 'custom_content'
    return '(SELECT id, c0, c1, c2 FROM custom_content UNION ALL SELECT rowid, source_id, file, line FROM custom_quiet)'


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


def file_page(conn, file, needle='', exact=False, ruby_only=False, stop=None, offset=0, limit=None, at=None, before=None,
              heading=''):
    source = conn.execute('SELECT * FROM sources WHERE replace(relpath, char(92), ?) = ?', ('/', name_key(file))).fetchone()
    if source is None:
        return None
    # A search on a file page keeps its matching lines only, highlighted
    hits, hl = None, None
    if needle:
        sql, args, hl = _content_where(needle, exact, ruby_only, conn, stop)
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
    if page:
        for r in conn.execute(f'SELECT c.id AS rowid, c.c1 AS file, c.c2 AS line, l.* FROM {_content(conn)} c JOIN custom_lines l ON l.rowid = c.id '
                              f'WHERE c.c0 = ? AND c.id BETWEEN ? AND ? ORDER BY c.id', (source['id'], page[0][0], page[-1][0])):
            if r['rowid'] not in wanted:
                continue
            item = dict(r)
            item['marks'] = json.loads(item['marks'] or '[]')
            draw_row(item, hl)
            rows.append(item)
    if (start, end) != (0, total):
        # A page's own sections: those its lines are in, and the empty ones before its next heading
        lo = page[0][1] if start else None
        hi = order[end][1] if end < total else None
        sections = [s for s in sections if (lo is None or s['section_no'] >= lo)
                    and (hi is None or s['section_no'] < hi or s['section_no'] == page[-1][1])]
    logical = source['relpath']
    if source['kind'] == 'md' and conn.execute('SELECT 1 FROM sqlite_master WHERE name = ?', ('custom_source_meta',)).fetchone():
        meta = conn.execute("SELECT path FROM custom_source_meta WHERE replace(relpath, char(92), '/') = ?", (name_key(source['relpath']),)).fetchone()
        logical = meta[0] if meta else logical
    return {'file': source['relpath'], 'path': logical, 'title': format_custom_title(logical), 'kind': source['kind'], 'lines': rows, 'sections': sections,
            'start': start, 'end': end, 'total': total, 'fold_lines': fold_lines, 'headed': len(titled),
            'all_one': all(n <= 1 for sec, n in counts.items() if sec is not None)}


def reader_place(conn, rowid, file, text):
    source = conn.execute('SELECT id, relpath, category, kind, lines, order_key FROM sources WHERE replace(relpath, char(92), ?) = ?',
                          ('/', name_key(file))).fetchone()
    if source is None:
        return None
    metadata = _RelpathMap()
    if conn.execute('SELECT 1 FROM sqlite_master WHERE name = ?', ('custom_source_meta',)).fetchone():
        metadata = _RelpathMap({name_key(r['relpath']): dict(r) for r in conn.execute(
            "SELECT * FROM custom_source_meta WHERE replace(relpath, char(92), '/') = ?", (name_key(source['relpath']),))})
    fields = _source_fields(source, metadata)
    row = conn.execute(f'SELECT c0, c2 FROM {_content(conn)} WHERE id = ?', (rowid,)).fetchone()
    found = row is not None and row[0] == source['id'] and (not text or row[1] == text)
    folder = fields['path'].rpartition('/')[0] or source['category']
    alone = lone_file(all_sources(conn)[1], folder)
    if alone is not None and alone['id'] == source['id']:
        folder = folder.rpartition('/')[0]
    return {'file': source['relpath'], 'folder': source['category'], 'path': folder, 'found': found}


def context_page(conn, rowid, file='', query='', before=3, after=3):
    target = conn.execute('SELECT c.c0 AS source_id, c.c1 AS file, l.* FROM custom_lines l JOIN custom_content c ON c.id = l.rowid WHERE l.rowid = ?', (rowid,)).fetchone()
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
        draw_row(item, query_highlight_args(query, 'custom'))
    # Lines spaced as every other media's context: a paragraph gap is the reader's, not a second spacer here
    context = []
    for i, item in enumerate(window):
        heading = f'<div class="custom-heading">{html.escape(item["heading"])}</div>' if i == 0 and item['heading'] else ''
        context.append(heading + item['display_line'])
    return {'context': '<div class="spacer"></div>'.join(context), 'lines': [r['display_line'] for r in window],
            'match': focus - start, 'text': candidates[focus]['line'], 'focus_index': focus - start,
            'rows': window, 'media_type': 'custom'}
