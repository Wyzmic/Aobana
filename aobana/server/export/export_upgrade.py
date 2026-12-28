import collections
import datetime
import filecmp
import html
import html.parser
import json
import math
import os
import re
import shutil
import stat
import threading
import unicodedata
import uuid

from aobana import paths
from aobana.server import app as server
from aobana.server.export import export_stream


class _OldPage(html.parser.HTMLParser):

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.lang, self.title, self.cards, self.labels = 'ja', '', [], {}
        self.card = self.kind = None
        self.text, self.pieces, self.outer = '', [], None

    def _begin(self, kind):
        self.kind, self.text, self.pieces = kind, '', []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        cls = (a.get('class') or '').split()
        if tag == 'br':
            self.text += '\n'
        elif tag == 'html':
            self.lang = 'en' if a.get('lang') == 'en' else 'ja'
        elif tag == 'title':
            self._begin('title')
        elif tag == 'button' and a.get('id') == 'all':
            self._begin('play_all')
        elif tag == 'article' and 'card' in cls:
            self.card = {'before': [], 'after': [], 'cut_before': {}, 'cut_after': {}, 'clip': None,
                         'sentence': None, 'parts': None, 'source': None, 'note': None, 'voice': None}
        elif self.card is None:
            return
        elif tag == 'p' and cls[:1] in (['cx'], ['ja'], ['src'], ['voice']):
            self._begin(cls[0])
        elif tag == 'div' and 'note' in cls:
            self._begin('note')
        elif tag == 'b' and self.kind == 'note':
            self.outer, self.text = self.text, ''
            self.kind = 'note_label'
        elif tag == 'mark' and self.kind == 'ja':
            self.pieces.append(self.text)
            self.text = ''
        elif tag == 'span' and self.kind == 'voice':
            self.labels.setdefault('voice_label', self.text.strip().rstrip(':').strip())
            self.text = ''
        elif tag == 'button' and 'lp' in cls:
            self.labels.setdefault('line_label', a.get('aria-label') or '')
            self.outer, self.kind = (self.kind, self.text), 'skip'
        elif tag == 'audio':
            src = a.get('src') or ''
            head = 'data:audio/mpeg;base64,'
            cut = src[len(head):] if src.startswith(head) else None
            if not cut:
                return
            if 'cx' in cls or self.kind == 'cx':
                side = 'after' if self.card['sentence'] is not None else 'before'
                self.card['cut_' + side][len(self.card[side])] = cut
            else:
                self.card['clip'] = cut

    def handle_endtag(self, tag):
        kind, text = self.kind, self.text
        if tag == 'article' and self.card is not None:
            self.cards.append(self.card)
            self.card = None
        elif tag == 'title' and kind == 'title':
            self.title, self.kind = text, None
        elif tag == 'button' and kind == 'play_all':
            self.labels.setdefault('play_all', text.replace('▶', '').strip())
            self.kind = None
        elif tag == 'button' and kind == 'skip':
            self.kind, self.text = self.outer
        elif tag == 'b' and kind == 'note_label':
            self.labels.setdefault('note_label', text)
            self.kind, self.text = 'note', self.outer
        elif tag == 'mark' and kind == 'ja':
            self.pieces.append(text)
            self.text = ''
        elif tag == 'p' and kind == 'cx':
            self.card['after' if self.card['sentence'] is not None else 'before'].append(text)
            self.kind = None
        elif tag == 'p' and kind == 'ja':
            pieces = self.pieces + [text]
            self.card['parts'] = pieces if len(pieces) == 3 else None
            self.card['sentence'] = ''.join(pieces)
            self.kind = None
        elif tag == 'p' and kind == 'src':
            self.card['source'], self.kind = text, None
        elif tag == 'div' and kind == 'note':
            self.card['note'], self.kind = text, None
        elif tag == 'p' and kind == 'voice':
            self.card['voice'], self.kind = text, None

    def handle_data(self, data):
        if self.kind is not None and self.kind != 'skip':
            self.text += data


def _read_old_page(text):
    head = text[:1000]
    if export_page._stale_look(head):
        meta = re.search(r'<p class="meta">(.*?)</p>', text, re.S)
    elif any(mark in text for mark in export_page.OLD_PAGE_MARKS) and '<meta name="aobana-page"' not in text:
        # The count line is the span of <p class="meta">: read it by its place, the one span before the cards
        meta = re.search(r'<p class="meta"><span>(.*?)</span>', text, re.S)
    else:
        return None
    reader = _OldPage()
    reader.feed(text)
    reader.close()
    page = {'lang': reader.lang, 'title': reader.title, 'meta': html.unescape(meta.group(1)) if meta else ''}
    cards, audio, around = [], [], []
    for c in reader.cards:
        sentence = c['sentence'] if c['sentence'] is not None else ''
        card = {'sentence': sentence, 'source': c['source'], 'note': c['note'], 'voice': c['voice']}
        if c['parts'] and len(c['parts']) == 3:
            card['parts'] = c['parts']
        more = {}
        if c['before'] or c['after']:
            b = len(c['before'])
            card['context'] = {'lines': c['before'] + [sentence] + c['after'], 'at': [b, b]}
            more = {**c['cut_before'], **{b + 1 + i: cut for i, cut in c['cut_after'].items()}}
        cards.append(card)
        audio.append(c['clip'])
        around.append(more)
    return page, cards, audio, around, reader.labels


def _quote_in(text, quote):
    if not quote:
        return None
    k = text.find(quote)
    if k >= 0:
        return text[:k], quote, text[k + len(quote):]
    kept = [i for i, ch in enumerate(text) if not ch.isspace()]
    bare, want = ''.join(text[i] for i in kept), ''.join(quote.split())
    at = bare.find(want) if want else -1
    if at < 0:
        return None
    start, end = kept[at], kept[at + len(want) - 1] + 1
    return text[:start], text[start:end], text[end:]


class _NoteFinder:

    def __init__(self):
        from aobana.server.reader.reader_state import _READER_NOTES_LOCK, _read_reader_notes
        with _READER_NOTES_LOCK:
            works = _read_reader_notes()['works']
        self.notes = [(*key.split(':', 1), n) for key, items in works.items() if isinstance(items, list) and ':' in key
                      for n in items if isinstance(n, dict) and isinstance(n.get('file'), str)]

    def lines(self, quote, memo, memo_line=False, work=None, place=None):
        quote, memo = (quote or '').strip(), (memo or '').strip()
        same = (lambda n: str(n.get('text') or '').strip().split('\n')[0].strip() == memo) if memo_line \
            else (lambda n: str(n.get('text') or '').strip() == memo)
        hits = [(media, n) for media, folder, n in self.notes if (work is None or folder in work) and same(n)
                and (place is None or place(media, folder, n))
                and (n.get('quote') == quote if quote else n.get('selected') is not True) and (n.get('selected') is True) == bool(quote)]
        if len(hits) != 1:
            return None
        media, note = hits[0]
        found = export_lines._context({'media': media, 'note': note})
        if not found:
            return None
        first, last = found['at']
        whole = ('' if media in ('epub', 'audio') else '\n').join(html.unescape(line) for line in found['lines'][first:last + 1])
        if not quote:
            return whole, None
        at = _quote_in(whole, note['quote'])
        return (whole, at) if at else None

    def quote_works(self, quote):
        quote = (quote or '').strip()
        return {(media, folder) for media, folder, n in self.notes if n.get('selected') is True and n.get('quote') == quote}


# A note's place as the 保存 tab and every notes export write it, the same in 3.2, 3.3 and 3.4 (saved.js
# savedNotePlace, savedPlace and savedShortPart; core.js fmt; i18n.js page_n): its part, then a manga
# volume's page, or else how far in it is, rounded as Math.round rounds
PAGE_N = {'ja': '{n} ページ', 'en': 'p. {n}'}


def _note_place(media, folder, note, lang):
    title = str(note.get('part_title') or note.get('file') or '')
    cut = title.find(folder + '｜') if folder else -1
    part = title[cut + len(folder) + 1:] if cut >= 0 and cut + len(folder) + 1 < len(title) else title
    out = [part] if part else []
    page, ratio = note.get('page'), note.get('scroll_ratio')
    if media == 'manga' and page:
        if isinstance(page, bool) or not isinstance(page, (int, float)) or page != int(page):
            return None
        out.append(PAGE_N[lang].format(n=f'{int(page):,}'))
    elif isinstance(ratio, (int, float)) and not isinstance(ratio, bool):
        share = ratio * 100
        whole = math.floor(share)
        out.append(f'{whole + (share - whole >= 0.5)}%')
    return ' · '.join(out)


def _at_label(lang, place):
    return lambda media, folder, note: _note_place(media, folder, note, lang) == place


def _at_source(source):
    def at(media, folder, note):
        for lang, work in (('ja', f'『{folder}』'), ('en', folder)):
            place = _note_place(media, folder, note, lang)
            if place is not None and ' · '.join(x for x in (work, place) if x) == source:
                return True
        return False
    return at


def _work_names(heading):
    name = heading.strip()
    name = name[3:].strip() if name.startswith('## ') else name
    return frozenset({name, name[1:-1]} if len(name) > 2 and name[0] == '『' and name[-1] == '』' else {name})


def _source_works(source):
    parts = str(source or '').split(' · ')
    return frozenset(name for k in range(1, len(parts) + 1) for name in _work_names(' · '.join(parts[:k])))


def _whole_note_lines(cards, finder):
    keys = [(str(c.get('source') or ''), str(c.get('sentence') or '').strip(), str(c.get('note') or '').strip())
            if isinstance(c, dict) else None for c in cards]
    count = collections.Counter(keys)
    for card, key in zip(cards, keys):
        if key is None or card.get('parts') or card.get('context') or count[key] > 1:
            continue
        if key[0]:
            got = finder.lines(card.get('sentence') or '', card.get('note') or '', work=_source_works(key[0]),
                               place=_at_source(key[0]))
        elif key[1] and len(finder.quote_works(key[1])) == 1:
            got = finder.lines(key[1], card.get('note') or '')
        else:
            continue
        if got is None:
            continue
        whole, at = got
        card['sentence'] = whole
        if at and (at[0] or at[2]):
            card['parts'] = list(at)


# A notes file's quote line as the text and Markdown files write it (rmFormatNotes), and a note's
# label (rm_notes_copy_memo_label, rm_notes_copy_quote_label, a step smaller in Markdown)
NOTE_QUOTE_TXT = re.compile(r'^(?:「(.+)」|"(.+)")$')
NOTE_QUOTE_MD = re.compile(r'^> (.+)$')
NOTE_LABEL = re.compile(r'^(?:### )?(?:メモ|引用) \d+（.*）$|^(?:### )?(?:Note|Quote) \d+ \(.*\)$')
NOTE_PLACE = re.compile(r'^(?:### )?(?:(?:メモ|引用) \d+（(.*)）|(?:Note|Quote) \d+ \((.*)\))$')
MD_ESCAPE = re.compile(r'([\\`*_\[\]<>])')


def _md(text):
    return MD_ESCAPE.sub(r'\\\1', text)


def _md_bold(pre, q, post):
    def mark(c):
        return bool(c) and unicodedata.category(c)[0] in 'PS'

    def loose(c):
        return not c or c.isspace() or mark(c)
    a, b = 0, len(q)
    while a < b and (q[a].isspace() or (mark(q[a]) and not loose(q[a - 1] if a else pre[-1:]))):
        a += 1
    while b > a and (q[b - 1].isspace() or (mark(q[b - 1]) and not loose(q[b] if b < len(q) else post[:1]))):
        b -= 1
    if a >= b:
        return _md(pre + q + post)
    return f'{_md(pre + q[:a])}**{_md(q[a:b])}**{_md(q[b:] + post)}'


def upgrade_note_text(text, md, finder):
    if md:
        text = _md_notes_today(text)
    lines = text.split('\n')
    notes = _file_notes(lines, md)
    count = collections.Counter(notes.values())
    out, i = [], 0
    while i < len(lines):
        line = lines[i]
        m = (NOTE_QUOTE_MD if md else NOTE_QUOTE_TXT).match(line)
        if m and i > 0 and NOTE_LABEL.match(lines[i - 1]):
            work, quote, memo, at = notes[i - 1]
            open_, close = ('「', '」') if md or m.group(1) is not None else ('"', '"')
            # By its memo as the file shows it, never again as a quote saved alone: the line after a quote line
            # was then often no memo of its (a line around a note written with 前後の文, a line of dialogue in
            # 「」 under the label), or a memo changed since, and another note took its place
            got = finder.lines(quote, memo, memo_line=True, work=work, place=_at_label(*at)) if count[notes[i - 1]] == 1 else None
            if got and got[1]:
                pre, q, post = got[1]
                out.append(f'{_md_bold(pre, q, post)}  '.replace('\n', ' ') if md else f'{pre}{open_}{q}{close}{post}')
                i += 1
                continue
        if NOTE_LABEL.match(line) and i + 1 < len(lines) and lines[i + 1] and not (NOTE_QUOTE_MD if md else NOTE_QUOTE_TXT).match(lines[i + 1]):
            got = finder.lines('', lines[i + 1], memo_line=True, work=notes[i][0], place=_at_label(*notes[i][3])) \
                if count[notes[i]] == 1 else None
            if got and got[0] and lines[i + 1].strip() != got[0].strip():
                out += [line, f'{_md(got[0])}  '.replace('\n', ' ') if md else got[0]] + ([''] if md else [])
                i += 1
                continue
        out.append(line)
        i += 1
    return '\n'.join(out)


# A note's label in a notes .md of 3.2 and 3.3, a step larger than today's: its works were # and its notes ##
OLD_MD_LABEL = re.compile(r'^## ((?:メモ|引用) \d+（.*）|(?:Note|Quote) \d+ \(.*\))$')


def _md_notes_today(text):
    lines = text.split('\n')
    if not any(OLD_MD_LABEL.match(line) for line in lines) \
            or any(line.startswith('### ') and NOTE_LABEL.match(line) for line in lines):
        return text
    out = []
    for i, line in enumerate(lines):
        m = OLD_MD_LABEL.match(line)
        if m:
            line = '### ' + m.group(1)
        elif i and line.startswith('# '):
            line = '#' + line
        out.append(line)
    return '\n'.join(out).replace('\n\n### ', '\n\n---\n\n### ')


def _memo_line(line, md):
    if not line.strip() or NOTE_LABEL.match(line) or (md and (line.strip() == '---' or line.startswith('## '))):
        return ''
    return line


def _file_notes(lines, md):
    quote_re = NOTE_QUOTE_MD if md else NOTE_QUOTE_TXT
    notes, work = {}, frozenset()
    for i, line in enumerate(lines):
        if not NOTE_LABEL.match(line):
            continue
        if i and lines[i - 1].strip() and not NOTE_LABEL.match(lines[i - 1]):
            work = _work_names(lines[i - 1])
        ja, en = NOTE_PLACE.match(line).groups()
        at = ('ja', ja) if ja is not None else ('en', en)
        below = lines[i + 1] if i + 1 < len(lines) else ''
        m = quote_re.match(below)
        if m:
            after = lines[i + 3] if md and i + 3 < len(lines) and not lines[i + 2] else lines[i + 2] if not md and i + 2 < len(lines) else ''
            notes[i] = (work, next(g for g in m.groups() if g is not None), _memo_line(after, md), at)
        else:
            notes[i] = (work, '', below, at)
    return notes


def _old_page_words(page, n, labels):
    told = {lang: labels.get(lang) for lang in ('ja', 'en')}
    if not all(isinstance(said, dict) for said in told.values()):
        return None
    title = page.get('title') or ''
    kind = next((k for k in ('favorites', 'notes')
                 if any(title == told[lang].get(f'name_{k}') for lang in told)), None)
    date = re.search(r'\d{4}-\d{2}-\d{2}', page.get('meta') or '')
    if kind is None or date is None:
        return None
    count = re.match(r'\s*(\d[\d,]*)\s', page.get('meta') or '')
    n = int(count.group(1).replace(',', '')) if count else n
    words = {}
    for lang, said in told.items():
        name, meta = said.get(f'name_{kind}'), said.get(f'meta_{kind}')
        if not isinstance(name, str) or not isinstance(meta, str):
            return None
        words[lang] = {key: said.get(key) for key in export_page.PAGE_LABELS}
        words[lang].update(title=name, meta=export_page._say(meta, n, date.group(0)))
    # Its own words where it has them, in its own language: the buttons it was written with
    for key in export_page.PAGE_LABELS:
        if page.get(key) and page.get('lang') in words:
            words[page['lang']][key] = page[key]
    return export_page._page_words(words)


def upgrade_page(text, labels, finder=None):
    read = _read_old_page(text)
    if read is None:
        return None
    page, cards, audio, around, found = read
    if finder is not None:
        _whole_note_lines(cards, finder)
    told = labels.get(page['lang']) if isinstance(labels, dict) and isinstance(labels.get(page['lang']), dict) else {}
    for key in export_page.PAGE_LABELS:
        page[key] = found.get(key) or (told.get(key) if isinstance(told.get(key), str) else '')
    if isinstance(labels, dict):
        page['theme'] = labels.get('theme')
        page['words'] = _old_page_words(page, len(cards), labels)
    new = export_page.page_html(page, cards, audio, around)
    # Every player of the old page a player of the new one, every card a card: tags, which a card's words
    # never are (escaped), where 'data:audio/mpeg;base64,' may be words of a book about HTML
    if new.count('<audio ') != text.count('<audio ') \
            or new.count('<article class="card">') != text.count('<article class="card">'):
        return None
    return new


_UPGRADE = {'started': False}
_UPGRADE_LOCK = threading.Lock()


def _old_page_file(path):
    st = os.stat(path)
    with open(path, 'rb') as fh:
        head = fh.read(400)
        if b'<meta name="generator" content="Aobana">' not in head:
            return False
        if b'<meta name="aobana-page"' in head:
            return export_page._stale_look(head.decode('utf-8', 'replace'))
        fh.seek(max(0, st.st_size - 4096))
        tail = fh.read()
    return any(mark.encode('utf-8') in tail for mark in export_page.OLD_PAGE_MARKS)


def _backup(path):
    rel = os.path.relpath(path, paths.exports_dir())
    folder = os.path.join(paths.STORE_DIR, 'export-backup', os.path.dirname(rel))
    os.makedirs(folder, exist_ok=True)
    stem, ext = os.path.splitext(os.path.basename(rel))
    for n in range(1, 1000):
        target = os.path.join(folder, f"{stem}{'' if n == 1 else f' ({n})'}{ext}")
        if os.path.isfile(target) and not os.path.islink(target):
            if filecmp.cmp(path, target, shallow=False):
                return target
            continue
        if os.path.lexists(target):
            continue
        temp = os.path.join(folder, f'.aobana-backup-{uuid.uuid4().hex[:12]}.tmp')
        try:
            shutil.copyfile(path, temp)
            # Its mode and date where the folder keeps them, never its flags: a page locked in Finder (uchg) gave
            # its copy the lock, which could then be neither put in place nor removed, one more at every start;
            # a folder that refuses a mode must not stop every upgrade
            st = os.stat(path)
            try:
                shutil.copymode(path, temp)
            except OSError:
                pass
            try:
                os.utime(temp, ns=(st.st_atime_ns, st.st_mtime_ns))
            except OSError:
                pass
            os.replace(temp, target)
        except BaseException:
            try:
                os.remove(temp)
            except OSError:
                pass
            raise
        return target
    raise OSError('No free name')


# The files the update left, each said once (_said_left): beside the backups in Aobana's data folder
LEFT_FILE = 'export-upgrade-left.json'


def _exports_rel(path):
    return os.path.relpath(path, paths.exports_dir()).replace(os.sep, '/')


def _size_date(path):
    try:
        st = os.stat(path)
    except OSError:
        return None
    return [st.st_size, st.st_mtime_ns]


def _left_for():
    return f'{server.VERSION} {export_page.PAGE_LOOK}'


def _said_left():
    try:
        with open(os.path.join(paths.STORE_DIR, LEFT_FILE), encoding='utf-8') as fh:
            got = json.load(fh)
    except (OSError, ValueError):
        return {}
    files = got.get('files') if isinstance(got, dict) and got.get('for') == _left_for() else None
    return files if isinstance(files, dict) else {}


def _remember_left(files):
    target = os.path.join(paths.STORE_DIR, LEFT_FILE)
    temp = None
    try:
        if not files:
            if os.path.exists(target):
                os.remove(target)
            return
        temp = target + f'.{uuid.uuid4().hex[:12]}.tmp'
        with open(temp, 'w', encoding='utf-8', newline='\n') as fh:
            json.dump({'for': _left_for(), 'files': files}, fh, ensure_ascii=False, indent=1)
        os.replace(temp, target)
    except OSError:
        # A write cut short (a full disk) leaves no temp behind, one more at every start
        if temp is not None:
            try:
                os.remove(temp)
            except OSError:
                pass


def _log_left(rel, why):
    stamp = datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    line = f'{stamp} [left] reason={why} file={rel}'.replace('\r', ' ').replace('\n', ' ')
    try:
        os.makedirs(paths.logs_dir(), exist_ok=True)
        with open(os.path.join(paths.logs_dir(), 'export_upgrade.txt'), 'a', encoding='utf-8', newline='\n') as fh:
            fh.write(line + '\n')
    except OSError:
        pass
    try:
        server.app.logger.info('%s', line)
    except Exception:
        pass


def _read_only(st):
    locked = getattr(stat, 'UF_IMMUTABLE', 0) | getattr(stat, 'SF_IMMUTABLE', 0)
    return not st.st_mode & stat.S_IWUSR or bool(getattr(st, 'st_flags', 0) & locked)


def _upgrade_pages(labels):
    found, root = [], paths.exports_dir()
    # An Exports folder inside a media folder, or holding one, is not written, as it gets no export: its
    # files would be indexed as media (Custom reads .txt and .md)
    if export_lines.overlapping_media_folder(root):
        _UPGRADE.update(total=0, done=0, upgraded=0, left=0, readonly=0)
        return
    notes_dir = os.path.join(root, export_lines.KINDS['notes'])
    try:
        finder = _NoteFinder()
    except (OSError, ValueError, TypeError, KeyError) as error:
        finder = None
        # Log one line so a broken notes lookup is visible; hold back notes files and notes-folder pages until it works
        _log_left(export_lines.KINDS['notes'], f'notes lookup failed: {type(error).__name__}: {error}')
    for folder, _dirs, files in os.walk(root):
        here, notes_at = os.path.normcase(os.path.abspath(folder)), os.path.normcase(os.path.abspath(notes_dir))
        of_notes = here == notes_at or here.startswith(notes_at + os.sep)
        for name in sorted(files):
            path = os.path.join(folder, name)
            ext = os.path.splitext(name)[1].lower()
            # A link is left alone, its file maybe outside the Exports folder: rewritten in place it became a
            # copy, the link gone (a folder linked in is not walked either)
            if os.path.islink(path):
                continue
            # Hold back notes files and notes-folder pages while the notes lookup cannot be built
            if of_notes and finder is None and ext in ('.html', '.txt', '.md'):
                continue
            try:
                if ext == '.html' and _old_page_file(path):
                    found.append((path, None, None, None))
                # A notes .txt or .md whose notes would show more today: the new text found now, so
                # only a file that changes is counted; with the date and size it was read at
                elif of_notes and finder is not None and ext in ('.txt', '.md') and os.path.getsize(path) <= export_lines.MAX_TEXT:
                    seen = os.stat(path)
                    with open(path, 'rb') as fh:
                        text = fh.read().decode('utf-8')
                    new = upgrade_note_text(text, ext == '.md', finder)
                    if new != text:
                        found.append((path, new, (seen.st_mtime_ns, seen.st_size), None))
            except FileNotFoundError:
                continue
            # Aobana always writes UTF-8: a decode failure in a notes text file means it is not ours
            except UnicodeDecodeError:
                continue
            # A page or notes file that cannot be opened or fails in the walk is logged and counted as left
            except OSError as error:
                if ext == '.html':
                    found.append((path, None, None, None))
                elif of_notes and ext in ('.txt', '.md'):
                    found.append((path, None, None, f'note not read: {type(error).__name__}: {error}'))
                continue
            # Any error, a MemoryError too: one file never stops the walk
            except Exception as error:
                if ext == '.html':
                    found.append((path, None, None, f'page not read: {type(error).__name__}: {error}'))
                elif of_notes and ext in ('.txt', '.md'):
                    found.append((path, None, None, f'note upgrade failed: {type(error).__name__}: {error}'))
                continue
    # A file left and said at an earlier start, unchanged since, is tried again but not said again:
    # it counts in neither total nor the counts of files left
    said = _said_left()
    sizes = [_size_date(path) for path, _new, _seen, _fail in found]
    quiet = [at is not None and said.get(_exports_rel(path)) == at for (path, _new, _seen, _fail), at in zip(found, sizes)]
    _UPGRADE.update(total=quiet.count(False), done=0, upgraded=0, left=0, readonly=0)
    leftover = {}
    for (path, new, seen, fail_why), hush in zip(found, quiet):
        # A short name of its own beside the file, made only if no file has it: the page's own name and
        # '.upgrade' were longer than a name may be after a long work's list (255 bytes), and a file already
        # there by that name was emptied, then put in the page's place
        temp = os.path.join(os.path.dirname(path), f'.aobana-upgrade-{uuid.uuid4().hex[:12]}.tmp')
        made, why, at = False, fail_why or 'not read', None
        if fail_why is not None:
            at = _size_date(path)
        else:
            try:
                st = os.stat(path)
                sign = (st.st_mtime_ns, st.st_size)
                at = [st.st_size, st.st_mtime_ns]
                # Read-only reads as "don't touch": no backup, nothing written beside it.
                # Windows refuses to replace a read-only file, and a temp given its mode could not be removed
                if _read_only(st):
                    why = 'read-only'
                # A notes file saved since the walk read it (an edit made while the pages before it were
                # rewritten): left for the next run, never put back as it was
                elif seen is not None and seen != sign:
                    why = 'changed while it was upgraded'
                else:
                    clips = mark = None
                    if new is None:
                        # The page without its audio, each clip a mark that is copied back as the page is written.
                        # One not as Aobana wrote it is read whole, as before, up to the old limit
                        read = export_stream.read_page(path, export_lines.MAX_TEXT * 8)
                        if read is not None:
                            text, clips, mark = read
                        elif st.st_size > export_lines.MAX_TEXT * 8:
                            raise ValueError('too big to read whole')
                        else:
                            with open(path, 'rb') as fh:
                                text = fh.read().decode('utf-8')
                        of_notes = os.path.normcase(os.path.abspath(path)).startswith(os.path.normcase(os.path.abspath(notes_dir)) + os.sep)
                        new = upgrade_page(text, labels, finder if of_notes else None)
                    if new is None:
                        why = 'not every card and clip would be kept'
                    else:
                        why = 'not written'
                        _backup(path)
                        with export_lines._WRITE_LOCK:
                            with open(temp, 'xb') as fh:
                                made = True
                                if clips is None:
                                    fh.write(new.encode('utf-8'))
                                else:
                                    export_stream.write_page(fh, new, path, clips, mark)
                                fh.flush()
                                os.fsync(fh.fileno())
                            # Its mode too, where the folder lets a mode be set: a page made private stays private
                            try:
                                shutil.copymode(path, temp)
                            except OSError:
                                pass
                            # Its date too, where the folder lets one be set (Android's shared storage does not)
                            try:
                                os.utime(temp, ns=(st.st_atime_ns, st.st_mtime_ns))
                            except OSError:
                                pass
                            # And none saved while it was read and written again
                            now = os.stat(path)
                            if (now.st_mtime_ns, now.st_size) != sign:
                                raise OSError('Changed while it was upgraded')
                            os.replace(temp, path)
                        why = None
            # Any error, a MemoryError for a page too big to hold too: that file is left and counted, and the
            # run goes on, so the notice counts every file it did not rewrite
            except Exception as error:
                why = f'{why}: {type(error).__name__}: {error}'
                try:
                    if made:
                        os.remove(temp)
                except OSError:
                    pass
        if why is None:
            _UPGRADE['upgraded'] += 1
        else:
            rel = _exports_rel(path)
            if at is not None:
                leftover[rel] = at
            if not hush:
                _UPGRADE['readonly' if why == 'read-only' else 'left'] += 1
                _log_left(rel, why)
        if not hush:
            _UPGRADE['done'] += 1
    _remember_left(leftover)
    _UPGRADE['finished'] = True


def _upgrade_in_app(labels):
    try:
        with server.app.app_context():
            _upgrade_pages(labels)
    finally:
        _UPGRADE['finished'] = True


# Last: these modules import this one; their names are read when a function runs.
from aobana.server.export import export_page, export_lines
