
import itertools
import re
import unicodedata
from typing import NamedTuple

from aobana.search import kanji_forms
from aobana.utils import quoted_split

STARS = ('*', '＊')
QUOTES = '"“”'
# What a middle star does not reach across, with CLOSERS. ―― and … are left out: in a large
# library about half the lines with one of them between `なければ` and `ない` are the grammar searched
# (さもなければ――…ない).
SENTENCE_ENDS = '。｡！？!?'
# What closes a quote or bracket. A middle star stops at one too, as at 。！？, but crosses 、 and
# spaces. A piece that starts with one may take the 。！？ just before it, so `「*」` finds 「さわるな！」.
CLOSERS = '」』）)］]】〉》〕｝}〟”’'
MIDDLE_STOPS = SENTENCE_ENDS + CLOSERS
# How much a character between the pieces lowers a line in おすすめ (engine.py's pass 1), past the
# first GAP_FREE: a gap of 24 costs as much as the best length over the worst, so the far,
# unrelated pairs sink. The first four count nothing: the grammar sits there (知れば知るほど, 2;
# しなければ ならない, 3), and a closer one is no better (やいばほど for `ば*ほど`, 0).
GAP_STEP = 0.05
GAP_FREE = 4
_HALF = '0123456789abcdefghijklmnopqrstuvwxyz'
_FOLD = str.maketrans({**{c.upper(): c for c in _HALF if c.isalpha()},
                       **{chr(ord(c) + 0xFEE0): c for c in _HALF},
                       **{chr(ord(c.upper()) + 0xFEE0): c for c in _HALF if c.isalpha()},
                       '～': '〜'})


_FOLDS = {}


def _fold_table(old_forms):
    table = _FOLDS.get(old_forms)
    if table is None:
        table = _FOLDS[old_forms] = _FOLD if old_forms is None else {**_FOLD, **kanji_forms.fold_table(old_forms)}
    return table


def kanji_twins(old_forms):
    return {} if old_forms is None else kanji_forms.twins(old_forms)


def fold(text, old_forms=None):
    return text.translate(_fold_table(old_forms))


# ～ as 〜 too, as the tokenizers read it: the subtitles' rules write every 〜 as ～, so a query
# typed on a Mac (〜) is in no subtitle line as written
_WIDTH = str.maketrans({**{chr(ord(c) + 0xFEE0): c for c in _HALF + _HALF.upper()}, '～': '〜'})


def fold_width(text):
    return text.translate(_WIDTH)


# The dashes the search reads as one: ―, ─ and — alike, any run of them, so no
# count of dashes and no kind decides a match. The index never held them (FTS5's unicode61 drops
# them), so only the text comparisons fold: pass 1, 完全一致, quotes, exclusions, the stars, the highlight.
DASHES = '―─—'
_DASH_RUN = re.compile('[―─—]+')
_DASH_TOKENS = re.compile('[―─—]+(?: [―─—]+)*')
# Enough rounds of halving for a run of 128 dashes (dash_sql)
_DASH_ROUNDS = 7


def has_dash(text):
    return bool(text) and any(d in text for d in DASHES)


def folds_signs(text):
    return has_dash(text) or (bool(text) and ('〜' in text or '～' in text))


def fold_dashes(text):
    return _DASH_RUN.sub('―', text) if has_dash(text) else text


def fold_dash_tokens(text):
    return _DASH_TOKENS.sub('―', text) if has_dash(text) else text


def dash_sql(column, tokens=False):
    expr = f"replace(replace({column}, '─', '―'), '—', '―')"
    for _ in range(_DASH_ROUNDS):
        expr = f"replace({expr}, '――', '―')"
    if tokens:
        for _ in range(_DASH_ROUNDS):
            expr = f"replace({expr}, '― ―', '―')"
    return expr


def collapse_dashes(text):
    if not has_dash(text):
        return text, None
    out, where, prev = [], [], False
    for i, ch in enumerate(text):
        dash = ch in DASHES
        if not (dash and prev):
            out.append('―' if dash else ch)
            where.append(i)
        prev = dash
    where.append(len(text))
    return ''.join(out), where


def written_in(part, whole):
    return fold_dashes(fold_width(part)) in fold_dashes(fold_width(whole))


def written_spans(part, whole):
    part = fold_dashes(fold_width(part))
    text, where = collapse_dashes(fold_width(whole))
    spans, at = [], text.find(part) if part else -1
    while at != -1:
        end = at + len(part)
        spans.append((at, end) if where is None else (where[at], where[end]))
        at = text.find(part, at + 1)
    return spans


def _width_char(ch, case):
    if ch == '〜':
        return '[〜～]'
    if not (ch.isascii() and ch.isalnum()):
        return glob_escape(ch)
    forms = {ch, chr(ord(ch) + 0xFEE0)}
    if case:
        forms |= {f for c in (ch.lower(), ch.upper()) for f in (c, chr(ord(c) + 0xFEE0))}
    return '[' + ''.join(sorted(forms)) + ']'


def written_where(column, text, negate=False, case=False):
    if has_dash(text):
        column, text = dash_sql(column), fold_dashes(text)
    if not any((c.isascii() and c.isalnum()) or c == '〜' for c in fold_width(text)):
        return f'instr({column}, ?) {"=" if negate else ">"} 0', [text]
    pattern = '*' + ''.join(_width_char(ch, case) for ch in fold_width(text)) + '*'
    return f'{"NOT " if negate else ""}({column} GLOB ?)', [pattern]


def _glob_char(ch, old_forms=None):
    forms = kanji_twins(old_forms).get(ch)
    if forms:
        return '[' + ''.join(sorted(forms)) + ']'
    if ch in _HALF:
        forms = {ch, ch.upper(), chr(ord(ch) + 0xFEE0), chr(ord(ch.upper()) + 0xFEE0)}
        return '[' + ''.join(sorted(forms)) + ']'
    if ch == '〜':
        return '[〜～]'
    return glob_escape(ch)


class WildTerm(NamedTuple):
    pieces: tuple
    lead: bool
    trail: bool
    old_forms: object = None

    def mapped(self, own):
        pieces = tuple(p for p in (fold_dashes(fold(own(p), self.old_forms)) for p in self.pieces) if p)
        return WildTerm(pieces or self.pieces, self.lead, self.trail, self.old_forms)

    @property
    def has_dash(self):
        return any('―' in p for p in self.pieces)

    @property
    def line_start(self):
        return not self.lead and not self.pieces[0][0].isalnum()

    @property
    def line_end(self):
        return not self.trail and not self.pieces[-1][-1].isalnum()

    @property
    def text_before(self):
        return self.lead and not self.pieces[0][0].isalnum()

    @property
    def text_after(self):
        return self.trail and not self.pieces[-1][-1].isalnum()

    @property
    def needs_edges(self):
        return (not self.lead and not self.line_start) or (not self.trail and not self.line_end)

    @property
    def anywhere(self):
        return False

    @property
    def needs_fold(self):
        twins = kanji_twins(self.old_forms)
        return any(ch in _HALF or ch == '〜' or ch in twins for p in self.pieces for ch in p)


_HALF_KATA_RE = re.compile(r'[\uff66-\uff9f]+')
_HALF_MARKS = '\uff9e\uff9f'


def half_kata_view(text):
    if not text or not _HALF_KATA_RE.search(text):
        return text, None
    out, where, i = [], [], 0
    while i < len(text):
        ch = text[i]
        where.append(i)
        if '\uff66' <= ch <= '\uff9f':
            if i + 1 < len(text) and text[i + 1] in _HALF_MARKS:
                joined = unicodedata.normalize('NFKC', text[i:i + 2])
                if len(joined) == 1:
                    out.append(joined)
                    i += 2
                    continue
            out.append(unicodedata.normalize('NFKC', ch))
        else:
            out.append(ch)
        i += 1
    where.append(len(text))
    return ''.join(out), where


def _fold_half_kata(text):
    return half_kata_view(text)[0]


def _half_table():
    out = {}
    for cp in range(0xFF66, 0xFF9E):
        half = chr(cp)
        out.setdefault(unicodedata.normalize('NFKC', half), half)
        for mark in _HALF_MARKS:
            joined = unicodedata.normalize('NFKC', half + mark)
            if len(joined) == 1:
                out.setdefault(joined, half + mark)
    return str.maketrans(out)


_TO_HALF = _half_table()


def parse(token):
    if not token or token[0] in QUOTES or not any(s in token for s in STARS):
        return None
    folded = token.replace('＊', '*')
    old_forms = kanji_forms.old_forms_on()
    pieces = tuple(fold_dashes(fold(_fold_half_kata(p), old_forms)) for p in folded.split('*') if p)
    if not pieces:
        return None
    return WildTerm(pieces, folded.startswith('*'), folded.endswith('*'), old_forms)


_tokens = quoted_split


def split_terms(query):
    rest, wild = [], []
    for token in _tokens(query):
        term = parse(token)
        if term is None:
            rest.append(token)
        else:
            wild.append(term)
    return ' '.join(rest), wild


def split_negated(negatives):
    rest, wild = [], []
    for neg in negatives:
        term = None if type(neg) is not str else parse(neg)
        if term is None:
            rest.append(neg)
        else:
            wild.append(term)
    return rest, wild


def has_wildcard(query, exact=False):
    if exact or not any(s in query for s in STARS):
        return False
    return any(parse(t[1:] if t[:1] in '-－' and len(t) > 1 else t) for t in _tokens(query))


def glob_escape(text):
    return re.sub(r'([*?\[])', r'[\1]', text)


def where(term, column='clean_text'):
    if term.has_dash:
        column = dash_sql(column)
    # A line kept as written (Custom, the audiobooks) may hold a piece's katakana half-width
    spellings = [term.pieces]
    half = tuple(p.translate(_TO_HALF) for p in term.pieces)
    if half != term.pieces:
        spellings.append(half)
    if len(term.pieces) == 1 and not term.needs_fold:
        sql, params = f'instr({column}, ?) > 0', [s[0] for s in spellings]
    else:
        sql, params = f'{column} GLOB ?', ['*' + '*'.join(''.join(_glob_char(ch, term.old_forms) for ch in p)
                                                          for p in s) + '*' for s in spellings]
    return ('(' + ' OR '.join([sql] * len(params)) + ')' if len(params) > 1 else sql), params


def is_text(ch):
    return unicodedata.category(ch)[0] in 'LN' or ch == '〆'


def _text_at(text, i, line_end):
    return 0 <= i < line_end and is_text(text[i])


def edges_of(clean_text, lens):
    if not lens or 255 in lens or sum(lens) != len(clean_text):
        return None
    return {0, *itertools.accumulate(lens)}


def _match_at(term, text, start, edges, line_end):
    pieces, last = term.pieces, len(term.pieces) - 1
    failed = set()

    def ends_well(end):
        if term.trail:
            return _text_at(text, end, line_end)
        if term.line_end:
            return end == line_end
        return edges is None or end in edges

    def next_stop(k, pos):
        if k == 0:
            return len(text)
        stop = min((i for i in (text.find(c, pos) for c in MIDDLE_STOPS) if i != -1), default=len(text))
        if pieces[k][0] in CLOSERS:
            while stop < len(text) and text[stop] in SENTENCE_ENDS:
                stop += 1
        return stop


    stack = [[0, start, start, next_stop(0, start)]]
    spans = []
    while stack:
        frame = stack[-1]
        k, pos, at, stop = frame
        if at == -1 or at > stop or (k, pos) in failed:
            stack.pop()
            failed.add((k, pos))
            if spans:
                spans.pop()
            continue
        piece = pieces[k]
        end = at + len(piece)
        frame[2] = -1 if k == 0 else text.find(piece, at + 1)
        if k == last:
            if ends_well(end):
                return spans + [(at, end)]
        else:
            if (k + 1, end) not in failed:
                spans.append((at, end))
                nxt = text.find(pieces[k + 1], end)
                stack.append([k + 1, end, nxt, next_stop(k + 1, end)])
    return None


def _starts(term, text, edges):
    line_end = len(text.rstrip())
    first = term.pieces[0]
    if term.line_start:
        begin = len(text) - len(text.lstrip())
        return ([begin] if text.startswith(first, begin) else []), line_end
    starts, at = [], 0
    while True:
        start = text.find(first, at)
        if start == -1:
            return starts, line_end
        if term.lead:
            if _text_at(text, start - 1, line_end):
                starts.append(start)
        elif edges is None or start in edges:
            starts.append(start)
        at = start + 1


def _moved(edges, where):
    at = {w: k for k, w in enumerate(where)}
    return {at[e] for e in edges if e in at}


def _view(term, text, edges):
    if term.needs_fold:
        text = fold(text, term.old_forms)
    text, where = half_kata_view(text)
    if where is not None and edges is not None:
        edges = _moved(edges, where)
    if not term.has_dash:
        return text, edges, where
    text, dashes = collapse_dashes(text)
    if dashes is not None:
        if edges is not None:
            edges = _moved(edges, dashes)
        where = dashes if where is None else [where[w] for w in dashes]
    return text, edges, where


def find(term, text, edges=None):
    text, edges, where = _view(term, text, edges)
    starts, line_end = _starts(term, text, edges)
    found, after = [], 0
    for i, start in enumerate(starts):
        if start < after:
            continue
        spans = _match_at(term, text, start, edges, line_end)
        if spans is not None and len(term.pieces) > 1:
            for later in starts[i + 1:]:
                if later >= spans[-1][1]:
                    break
                tighter = _match_at(term, text, later, edges, line_end)
                if tighter is not None and tighter[-1][1] <= spans[-1][1]:
                    spans = tighter
        if spans is not None:
            found.append(spans if where is None else [(where[a], where[b]) for a, b in spans])
            after = spans[-1][1]
    return found


def to_word_edges(term, spans, edges):
    spans = [list(s) for s in spans]
    if edges:
        if term.lead:
            spans[0][0] = max((e for e in edges if e <= spans[0][0]), default=spans[0][0])
        if term.trail:
            spans[-1][1] = min((e for e in edges if e >= spans[-1][1]), default=spans[-1][1])
    return [tuple(s) for s in spans]


def words_of(term, text, surfaces, forms):
    if not surfaces:
        return []
    own, at = [], 0
    for s in surfaces:
        n = 0 if s and not s.strip() else max(1, len(s.split()))
        own.append(tuple(forms[at:at + n]))
        at += n
    if at > len(forms):
        return []
    bounds, at = [], 0
    for s in surfaces:
        bounds.append((at, at + len(s)))
        at += len(s)
    edges = {0} | {b for _, b in bounds}
    out = []
    for spans in find(term, text, edges):
        widened = to_word_edges(term, spans, edges)
        a, b = widened[0][0], widened[-1][1]
        word = tuple(f for i, (s, e) in enumerate(bounds) if s < b and e > a for f in own[i])
        if word and word not in out:
            out.append(word)
    return out


def matches(term, text, edges=None):
    text, edges, _ = _view(term, text, edges)
    if len(term.pieces) == 1:
        piece = term.pieces[0]
        if term.line_start:
            begin = len(text) - len(text.lstrip())
            if not text.startswith(piece, begin):
                return False
            end = begin + len(piece)
            if term.trail:
                return _text_at(text, end, len(text.rstrip()))
            if term.line_end:
                return end == len(text.rstrip())
            return edges is None or end in edges
        line_end = len(text.rstrip())
        plen = len(piece)
        at = 0
        while True:
            start = text.find(piece, at)
            if start == -1:
                return False
            if _text_at(text, start - 1, line_end) if term.lead else (edges is None or start in edges):
                end = start + plen
                if term.trail:
                    if _text_at(text, end, line_end):
                        return True
                elif term.line_end:
                    if end == line_end:
                        return True
                elif edges is None or end in edges:
                    return True
            at = start + 1
    starts, line_end = _starts(term, text, edges)
    return any(_match_at(term, text, start, edges, line_end) is not None for start in starts)


def gap(term, text, edges=None):
    if len(term.pieces) < 2:
        return 0 if matches(term, text, edges) else None
    text, edges, _ = _view(term, text, edges)
    starts, line_end = _starts(term, text, edges)
    best = None
    for start in starts:
        spans = _match_at(term, text, start, edges, line_end)
        if spans is not None:
            size = sum(b[0] - a[1] for a, b in zip(spans, spans[1:]))
            best = size if best is None else min(best, size)
            if best == 0:
                break
    return best


def spread(term, text, edges=None):
    size = gap(term, text, edges)
    return None if size is None else max(0, size - GAP_FREE)
