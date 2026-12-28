import contextvars
import functools
import html
from html.parser import HTMLParser
import json
import os
import sqlite3
import time

from aobana import media as _registry, paths
from aobana.search.furigana import highlight_and_furigana, work_key
from aobana.search.titles import format_custom_title
from aobana.utils import load_ruby_trims, name_key, ruby_merge_key, _rows_key


# The FTS tables of the Custom-shaped media: Custom's own and each added medium `like` it
_CUSTOM_SHAPED = [_registry.TABLE[m] for m in _registry.CODED if _registry.shape(m) == 'custom']


def table_of(conn):
    if conn is None:
        return 'custom'
    found = conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name IN"
                         " (SELECT value FROM json_each(?)) ORDER BY name = 'custom' LIMIT 1",
                         (json.dumps(_CUSTOM_SHAPED),)).fetchone()
    return found[0] if found else 'custom'


def media_of(conn):
    table = table_of(conn)
    return next((m for m, t in _registry.TABLE.items() if t == table), 'custom')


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


def draw_row(row, highlight=None, unknown=None):
    row['line_html'] = draw_line(row['line'], row['marks'], row.get('file', ''), highlight, unknown=unknown)
    row['display_line'] = row['line_html']


@functools.lru_cache(maxsize=1)
def _trims():
    return load_ruby_trims(paths.RUBY_TABLES_PATH)


def attach_ruby(text, marks):
    # A reading the text wrote over its word (utils.custom_ruby) covers that word, or the part a
    # line of the ruby_trim table names: 盲目的文刃(もんじん) over 文刃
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


def draw_line(text, marks, file='', highlight=None, unknown=None):
    args = {'content_bases': [], 'q': '', 'mark': False, 'bold': False, 'work': work_key('custom', file)}
    args.update(highlight or {})
    if unknown:
        args['unknown'] = unknown
    rendered = highlight_and_furigana(text, **args)
    # A line with no marks is drawn as it comes: the parser would write the same page back
    if not marks:
        return f'<span class="custom-text">{rendered}</span>'
    parser = MarkedHTML(attach_ruby(text, marks or []), marks or [])
    parser.feed(rendered)
    parser.end_run()
    return f'<span class="custom-text">{"".join(parser.parts)}</span>'


class _PageLines(dict):
    paths = None


def custom_lines_of(conn, rowids):
    T = table_of(conn)
    out = _PageLines()
    for k in range(0, len(rowids), 500):
        part = rowids[k:k + 500]
        out.update((r['rowid'], r) for r in conn.execute(
            f"SELECT * FROM {T}_lines WHERE rowid IN ({','.join('?' * len(part))})", part))
    return out


def decorate_result(row, conn, highlight, lines=None, unknown=None):
    if lines is not None:
        data = lines.get(row['rowid'])
    else:
        data = conn.execute(f'SELECT * FROM {table_of(conn)}_lines WHERE rowid = ?', (row['rowid'],)).fetchone()
    if data is None:
        return False
    data = dict(data)
    row.update(data)
    row['marks'] = json.loads(data['marks'] or '[]')
    row['title'] = shown_title(conn, row['file'], lines)
    draw_row(row, highlight, unknown)
    return True


_META_PATH_CACHE = {}


def _meta_paths(conn):
    T = table_of(conn)
    from aobana.search.result_cache import db_fingerprint
    key = db_fingerprint(conn)
    cached = _META_PATH_CACHE.get(key)
    if cached is not None:
        return cached
    if conn.execute('SELECT 1 FROM sqlite_master WHERE name = ?', (f'{T}_source_meta',)).fetchone():
        mapping = {name_key(rel): path for rel, path in conn.execute(f'SELECT relpath, path FROM {T}_source_meta')}
    else:
        mapping = {}
    if len(_META_PATH_CACHE) >= 4:
        _META_PATH_CACHE.clear()
    _META_PATH_CACHE[key] = mapping
    return mapping


def shown_title(conn, file, page=None):
    if file.lower().endswith('.md'):
        # Asked for every row, a page of 500 results took 500 statements and 1,000 file questions
        known = page.paths if isinstance(page, _PageLines) else None
        if known is None:
            known = _meta_paths(conn)
            if isinstance(page, _PageLines):
                page.paths = known
        path = known.get(name_key(file))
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
        if _stands_for(first[folder]['path'], folder):
            out[folder] = first[folder]
    return out


def _stands_for(path, folder):
    parent, _, name = path.rpartition('/')
    return parent in ('', folder) and os.path.splitext(name)[0].casefold() == folder.rpartition('/')[2].casefold()


def lone_file(sources, folder):
    inside = [s for s in sources if s['path'].startswith(folder + '/') or (s['category'] == folder and '/' not in s['path'])]
    return inside[0] if len(inside) == 1 and _stands_for(inside[0]['path'], folder) else None


class _RelpathMap(dict):
    def get(self, key, default=None):
        v = super().get(key)
        return super().get(name_key(key), default) if v is None and isinstance(key, str) else (default if v is None else v)

    def __contains__(self, key):
        return super().__contains__(key) or (isinstance(key, str) and super().__contains__(name_key(key)))


def _rows_at_once(conn, sql, args=()):
    names = [d[0] for d in conn.execute(f'SELECT * FROM ({sql}) LIMIT 0', args).description]
    columns = ', '.join('"' + n.replace('"', '""') + '"' for n in names)
    return names, json.loads(conn.execute(f'SELECT json_group_array(json_array({columns})) FROM ({sql})', args).fetchone()[0])


def _read_sources(conn):
    T = table_of(conn)
    def rows(sql):
        names, found = _rows_at_once(conn, sql)
        return [dict(zip(names, r)) for r in found]
    metadata = _RelpathMap({name_key(r['relpath']): r for r in rows(f'SELECT * FROM {T}_source_meta')}) if conn.execute(
        'SELECT 1 FROM sqlite_master WHERE name = ?', (f'{T}_source_meta',)).fetchone() else _RelpathMap()
    return metadata, rows('SELECT id, relpath, category, kind, lines, order_key FROM sources ORDER BY order_key, relpath')


def all_sources(conn):
    metadata, sources = _read_sources(conn)
    return metadata, [_source_fields(r, metadata) for r in sources]


class Shelf:

    def __init__(self, conn):
        metadata, sources = _read_sources(conn)
        self.rows, self.folder_pages = [], set()
        # By folder, '' the top: every file below it, those directly in it, its lines, its one file
        # under its own name, the page paired with it, the kinds below it. A page that only stands
        # for its folder counts for the first, the lines and the one file, not for the others
        self.below, self.direct, self.lines, self.lone, self.introduction, self.kinds = {}, {}, {}, {}, {}, {}
        above = {}
        for n, s in enumerate(sources):
            meta = metadata.get(s['relpath'], {}) if metadata else {}
            path = meta.get('path', name_key(s['relpath']))
            lines = s['lines']
            self.rows.append((s['id'], s['relpath'], s['category'], s['kind'], lines, s['order_key'], path))
            parent, below, _ = path.rpartition('/')
            # The folders custom_rows.build_folders counts a file in, made once for the files side by side
            folders = above.get(parent if below else (s['category'],))
            if folders is None:
                parts = parent.split('/')
                folders = above[parent if below else (s['category'],)] = ('', *(
                    ('/'.join(parts[:i]) for i in range(1, len(parts) + 1)) if below else (s['category'],)))
                for folder in folders:
                    if folder not in self.below:
                        self.below[folder], self.lines[folder] = [], 0
            for folder in folders:
                self.below[folder].append(n)
                self.lines[folder] += lines
            if meta.get('folder_page'):
                self.folder_pages.add(n)
                continue
            for folder in folders:
                self.kinds.setdefault(folder, set()).add(s['kind'])
            for folder in folders[-1:] if below else folders:
                self.direct.setdefault(folder, []).append(n)
            if meta.get('paired_folder') in folders:
                self.introduction.setdefault(meta['paired_folder'], n)
        for folder, inside in self.below.items():
            if folder and len(inside) == 1 and _stands_for(self.rows[inside[0]][6], folder):
                self.lone[folder] = inside[0]

    def shown_below(self, folder):
        inside = self.below.get(folder, ())
        return [n for n in inside if n not in self.folder_pages] if self.folder_pages else inside

    def fields(self, n):
        id_, relpath, category, kind, lines, key, path = self.rows[n]
        return {'id': id_, 'relpath': relpath, 'category': category, 'kind': kind, 'lines': lines, 'order_key': key,
                'file': relpath, 'path': path, 'title': format_custom_title(path), 'type': 'file'}


# One shelf a database, for its files as they are on disk: opening a folder went through
# every file of every folder
_SHELVES = {}


def _is_on_disk(conn, path):
    # Never waited for: beside an index run about to commit this look would stand in its way, and it in this one's
    there = paths.open_database(path, timeout=0)
    if there is None:
        return False
    try:
        return _rows_key(there) == _rows_key(conn)
    except sqlite3.Error:
        return False
    finally:
        there.close()


def shelf_of(conn):
    from aobana.search.result_cache import db_fingerprint
    def key():
        return db_fingerprint(conn)[0]
    wanted = key()
    where = wanted[0]
    kept = _SHELVES.get(where)
    if kept is not None and kept[0] == wanted:
        return kept[1]
    shelf = Shelf(conn)
    # Not kept when an index run wrote meanwhile, for a database that is no file, nor from one put
    # aside for a new file while this connection had it open: the time and size are the new one's
    if where and key() == wanted and _is_on_disk(conn, where):
        _SHELVES[where] = (wanted, shelf)
    return shelf


def source_row(conn, file, columns='*'):
    return _row_named(conn, 'sources', file, columns)


def _row_named(conn, table, file, columns):
    name = name_key(file)
    found = conn.execute(f'SELECT {columns} FROM {table} WHERE relpath IN (?, ?) ORDER BY rowid LIMIT 1',
                         (name, name.replace('/', chr(92)))).fetchone()
    return found or conn.execute(f'SELECT {columns} FROM {table} WHERE replace(relpath, char(92), ?) = ?', ('/', name)).fetchone()
