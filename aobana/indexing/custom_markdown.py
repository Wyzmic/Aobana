import html
import re
import unicodedata

REFERENCE = re.compile(r'^ {0,3}\[([^]]+)\]:\s*(\S+)(?:\s+.*)?$')
PREFIX = re.compile(r'^\s*(?:>\s*)*(?:(?:[-+*]|\d+[.)])\s+)?(?:\[[ xX]\]\s+)?')
HEADING = re.compile(r'^ {0,3}(#{1,6})(?:[ \t]+|$)(.*?)(?:[ \t]+#+[ \t]*)?$')
URL = re.compile(r'<?(?:https?://|mailto:)[^\s<>]+>?', re.I)
LABELS = ('追加', 'リンク', '公式サイト')
RULE = re.compile(r'^ {0,3}([-*_])(?:[ \t]*\1){2,}[ \t]*$')
TABLE_DELIMITER = re.compile(r'^\s*\|?\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)*\|?\s*$')
WIKI = re.compile(r'(!?)\[\[([^\[\]|#]*)(?:#[^\[\]|]*)?(?:\|([^\[\]]*))?\]\]')
FOOTNOTE = re.compile(r'^ {0,3}\[\^[^\]]+\]:[ \t]?(.*)$')
FOOTNOTE_REF = re.compile(r'\[\^[^\]\s]+\]')
COMMENT = re.compile(r'<!--.*?-->|%%.*?%%', re.S)


def _blank_comments(text):
    return COMMENT.sub(lambda m: '\n' * m[0].count('\n'), text)


def _front_matter(lines):
    if not lines or lines[0].strip() != '---':
        return 0
    for index in range(1, len(lines)):
        if lines[index].strip() in ('---', '...'):
            return index + 1
    return 0


def _table_start(lines, index):
    return ('|' in lines[index] and index + 1 < len(lines) and '|' in lines[index + 1]
            and TABLE_DELIMITER.match(lines[index + 1]) is not None)


def _cells(line):
    value = line.strip()
    value = value[1:] if value.startswith('|') else value
    value = value[:-1] if value.endswith('|') and not value.endswith(chr(92) + '|') else value
    cells = [c.strip().replace(chr(92) + '|', '|') for c in re.split(r'(?<!\\)\|', value)]
    return '　'.join(c for c in cells if c)


def _wiki(match):
    if match[1]:
        return ''
    return (match[3] if match[3] is not None else match[2].rsplit('/', 1)[-1]).strip()


class Link:
    def __init__(self, start, stop, image, label, target, raw):
        self.start, self.stop = start, stop
        self.values = (raw, image, label, target)

    def __getitem__(self, index):
        return self.values[index]

    def span(self):
        return self.start, self.stop


def scan_links(value):
    index = 0
    while index < len(value):
        start = index
        image = value[index:index + 2] == '!['
        if value[index] != '[' and not image:
            index += 2 if value[index] == chr(92) else 1
            continue
        left = index + int(image)
        cursor, depth = left + 1, 1
        while cursor < len(value) and depth:
            char = value[cursor]
            if char == chr(92):
                cursor += 2
                continue
            depth += (char == '[') - (char == ']')
            cursor += 1
        if depth or value[cursor:cursor + 1] != '(':
            index = left + 1
            continue
        label = value[left + 1:cursor - 1]
        target_start = cursor + 1
        cursor, depth = target_start, 1
        while cursor < len(value) and depth:
            char = value[cursor]
            if char == chr(92):
                cursor += 2
                continue
            depth += (char == '(') - (char == ')')
            cursor += 1
        if depth:
            index = left + 1
            continue
        yield Link(start, cursor, '!' if image else '', label, value[target_start:cursor - 1], value[start:cursor])
        index = cursor


def replace_links(value, replace):
    for match in reversed(list(scan_links(value))):
        value = value[:match.start] + replace(match) + value[match.stop:]
    return value


def _label(value):
    kept = []

    def keep(match):
        kept.append(match[1])
        return '\x00' + str(len(kept) - 1) + '\x01'
    value = re.sub(r'\\([!"#$%&\'()*+,\-./:;<=>?@\[\]\\^_`{|}~])', keep, value)
    value = WIKI.sub(_wiki, FOOTNOTE_REF.sub('', value))
    value = re.sub(r'<(rt|rp)\b[^>]*>.*?</\1\s*>', '', value, flags=re.I)
    value = re.sub(r'<[^>]+>', '', value)
    value = re.sub(r'(`+)(.*?)\1', r'\2', value)
    for pattern in (r'\*\*(.+?)\*\*', r'__(.+?)__', r'~~(.+?)~~', r'==(.+?)==', r'(?<![A-Za-z0-9*])\*(?!\s)(.+?)(?<!\s)\*(?![A-Za-z0-9])', r'(?<![A-Za-z0-9_])_(?!\s)(.+?)(?<!\s)_(?![A-Za-z0-9])'):
        value = re.sub(pattern, r'\1', value)
    return html.unescape(re.sub('\x00(\\d+)\x01', lambda m: kept[int(m[1])], value))


def _target(value):
    value = value.strip()
    if value.startswith('<'):
        return value[1:value.find('>')]
    return re.split(r'\s+[\'"]', value, maxsplit=1)[0].replace(r'\(', '(').replace(r'\)', ')')


def links(text):
    text = _blank_comments(text.lstrip('﻿'))
    lines = text.splitlines()
    lines = lines[_front_matter(lines):]
    code = _fenced(lines)
    references = {m[1].casefold(): m[2] for index, line in enumerate(lines)
                  if index not in code and (m := REFERENCE.match(line)) and not FOOTNOTE.match(line)}
    # A code block by parse's own rule (_fenced), the fence lines too: what shows as code links nothing
    for index, line in enumerate(lines):
        if index in code or FENCE_LINE.match(line) or REFERENCE.match(line):
            continue
        value = PREFIX.sub('', line).strip()
        for match in scan_links(value):
            if not match[1]:
                yield _label(match[2]), _target(match[3]), match.span() == (0, len(value))
        for match in re.finditer(r'(?<!!)\[([^]]+)\]\[([^]]*)\]', value):
            target = references.get((match[2] or match[1]).casefold())
            if target:
                yield _label(match[1]), target, match.span() == (0, len(value))


FENCE_LINE = re.compile(r'^ {0,3}(`{3,}|~{3,})')


def _fenced(lines):
    # The lines inside a fenced code block, by parse's own rule for where a fence opens and closes.
    inside, fenced = set(), None
    for index, raw in enumerate(lines):
        fence = re.match(r'^ {0,3}(`{3,}|~{3,})', raw)
        if fence and fenced is None:
            fenced = (fence[1][0], len(fence[1]))
        elif fence and fence[1][0] == fenced[0] and len(fence[1]) >= fenced[1] and not raw.strip()[len(fence[1]):].strip():
            fenced = None
        elif fenced:
            inside.add(index)
    return inside


def containers(lines, navigation):
    hidden, headings = set(), {}
    code = _fenced(lines)
    for index in range(len(lines) - 1, -1, -1):
        match = re.match(r'^(\s*)(?:[-+*]|\d+[.)])\s+(.+)$', lines[index])
        if not match or RULE.match(lines[index]) or index in code:
            continue
        indent = len(match[1].expandtabs(4))
        children = []
        for child in range(index + 1, len(lines)):
            value = lines[child]
            if not value.strip():
                continue
            if len(value) - len(value.lstrip()) <= indent:
                break
            children.append(child)
        if not children:
            if match[2].strip() in LABELS:
                hidden.add(index)
            continue
        useful = False
        for child in children:
            value = lines[child].strip()
            if child in hidden or URL.fullmatch(value):
                continue
            matches = list(scan_links(value))
            remainder = replace_links(value, lambda m: '' if m[1] or _target(m[3]) in navigation
                                      or re.match(r'^(?:https?://|mailto:)', _target(m[3]), re.I) else m[0])
            if matches and not remainder.strip():
                continue
            useful = True
        if not useful or match[2].strip() in LABELS:
            hidden.add(index)
    return hidden, headings


def parse(text, title, navigation=(), blocks=False):
    source = text.lstrip('\ufeff').splitlines()
    original = _blank_comments(text.lstrip('\ufeff')).splitlines()
    erased = {i for i, (a, b) in enumerate(zip(source, original)) if a.strip() and not b.strip()} if len(source) == len(original) else set()
    start = _front_matter(original)
    original = [''] * start + original[start:]
    code = _fenced(original)
    references = {m[1].casefold(): m[2] for index, line in enumerate(original)
                  if index not in code and (m := REFERENCE.match(line)) and not FOOTNOTE.match(line)}
    hidden_containers, list_headings = containers(original, navigation)
    rows, sections = [], [(0, None, 0)]
    section, heading, gap, first_heading, fenced = 0, None, 0, True, None
    skip_next, table = False, False
    def link_rows(found):
        # The reader's own rows for links the index leaves out: a subpage, a wiki page or a web
        # address alone on its line. They take no gap, so the next line keeps the index's.
        if blocks:
            for kind, label, target in found:
                rows.append(('', gap, section, heading, ('link', None, (kind, label.strip() or target, target))))

    for index, raw in enumerate(original):
        if skip_next:
            skip_next = False
            continue
        if index in hidden_containers or index in erased:
            continue
        if table and (not raw.strip() or '|' not in raw):
            table = False
        if not raw.strip():
            gap = 1
            continue
        fence = re.match(r'^ {0,3}(`{3,}|~{3,})', raw)
        if fence and fenced is None:
            fenced = (fence[1][0], len(fence[1]))
            continue
        if fence and fence[1][0] == fenced[0] and len(fence[1]) >= fenced[1] and not raw.strip()[len(fence[1]):].strip():
            fenced = None
            continue
        block = ('code', None, raw) if fenced else None
        if fenced:
            line = raw
        else:
            if re.fullmatch(r'\s*(?:>\s*)+', raw):
                gap = 1
                continue
            if table or _table_start(original, index):
                skip_next = not table
                table = True
                raw = _cells(raw)
                if not raw:
                    continue
                block = ('table', None, raw)
            elif RULE.match(raw):
                gap = 1
                continue
            footnote = FOOTNOTE.match(raw)
            if footnote:
                raw = footnote[1]
            elif REFERENCE.match(raw):
                continue
            if not raw.strip():
                continue
            match = None if table else HEADING.match(raw)
            setext = not table and index + 1 < len(original) and re.fullmatch(r' {0,3}(?:=+|-+)[ \t]*', original[index + 1])
            if match or setext or index in list_headings:
                label = list_headings.get(index, _label(replace_links(match[2] if match else raw.strip(), lambda m: '' if m[1] else m[2])))
                if setext and not match:
                    skip_next = True
                title_shape = lambda s: re.sub(r'[\s.<>:"/\\|?*]', '', unicodedata.normalize('NFKC', s))
                if first_heading and title_shape(label) == title_shape(title):
                    first_heading = False
                    continue
                first_heading = False
                section += 1
                heading = label
                sections.append((section, heading, 0))
                gap = 0
                continue
            prefix = None if table else PREFIX.match(raw)
            value = raw[prefix.end():] if prefix and prefix[0].strip() else raw
            if block is None:
                mark = prefix[0] if prefix else ''
                number = re.search(r'(\d+)[.)]\s', mark)
                kind = 'ol' if number else 'li' if re.search(r'[-+*]\s', mark) else 'quote' if '>' in mark else ''
                block = (kind, int(number[1]) if number else None, value)
            if prefix and prefix[0].strip() and (quoted := HEADING.match(value)):
                value = quoted[2]
            if WIKI.search(value) and not WIKI.sub('', value).strip():
                link_rows([('wiki', _wiki(m), m[2]) for m in WIKI.finditer(value) if not m[1]])
                continue
            found = list(scan_links(value.strip()))
            if any(not m[1] and _target(m[3]) in navigation for m in found):
                link_rows([('page', _label(m[2]), _target(m[3])) for m in found if not m[1] and _target(m[3]) in navigation])
                value = replace_links(value, lambda m: '' if m[1] or _target(m[3]) in navigation else _label(m[2]))
            elif len(found) == 1 and found[0].span() == (0, len(value.strip())):
                if found[0][1] or re.match(r'^(?:https?://|mailto:)', _target(found[0][3]), re.I):
                    if not found[0][1]:
                        link_rows([('url', _label(found[0][2]), _target(found[0][3]))])
                    continue
            value = replace_links(value, lambda m: '' if m[1] else _label(m[2]))
            value = re.sub(r'(!?)\[([^]]+)\]\[([^]]*)\]',
                           lambda m: '' if m[1] else m[2] if (m[3] or m[2]).casefold() in references else m[0], value)
            value = re.sub(r'(?<![\]!\\])\[([^\[\]]+)\](?![\[(:])',
                           lambda m: m[1] if m[1].casefold() in references else m[0], value)
            addresses = [u.strip('<>') for u in URL.findall(value)]
            value = re.sub(' ?' + URL.pattern, '', value, flags=re.I)
            line = _label(re.sub(r'(?<!\\)\\$', '', value))
            if not line.strip():
                link_rows([('url', u, u) for u in addresses])
                continue
        rows.append((line, gap, section, heading, block) if blocks else (line, gap, section, heading))
        gap = 0
    return rows, sections


INLINE = (('md_code', re.compile(r'(`+)(.+?)\1'), 2), ('md_b', re.compile(r'\*\*(.+?)\*\*|__(.+?)__'), 0),
          ('md_s', re.compile(r'~~(.+?)~~'), 1), ('md_mark', re.compile(r'==(.+?)=='), 1),
          ('md_i', re.compile(r'(?<![A-Za-z0-9*])\*(?!\s)([^*]+?)(?<!\s)\*(?![A-Za-z0-9*])|(?<![A-Za-z0-9_])_(?!\s)([^_]+?)(?<!\s)_(?![A-Za-z0-9_])'), 0))


def inline_links(raw, line, clean=lambda s: s):
    marks, at = [], 0
    for m in scan_links(raw):
        if m[1]:
            continue
        text = clean(_label(m[2])).strip()
        found = line.find(text, at) if text else -1
        if found < 0:
            continue
        marks.append(['md_link', found, found + len(text), _target(m[3])])
        at = found + len(text)
    return marks


def inline_styles(raw, line, clean=lambda s: s):
    marks = []
    for kind, pattern, group in INLINE:
        at = 0
        for m in pattern.finditer(raw):
            inner = m[group] if group else next(g for g in m.groups() if g is not None)
            text = clean(_label(inner)).strip()
            if not text:
                continue
            found = line.find(text, at)
            if found < 0:
                continue
            marks.append([kind, found, found + len(text), ''])
            at = found + len(text)
    return marks
