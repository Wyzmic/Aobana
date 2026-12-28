
import bisect
import dataclasses
import functools
import itertools
import re
import sqlite3
import unicodedata
from dataclasses import dataclass
from operator import itemgetter

from aobana import paths
from aobana.utils import (
    KANJI_CHARS, _SPACED_EQ_RE, load_kanji_readings, quoted_split, ruby_merge_key, ruby_reads, ruby_table,
    sic_ruby,
)


_KANJI_RE = re.compile(rf'[{KANJI_CHARS}〆ヵヶ]')
_KANA = 'ぁ-ゖァ-ヴヷ-ヺー'
_KANA_RE = re.compile(rf'[{_KANA}]')
_SIDE_CHARS = rf'{KANJI_CHARS}〆ヵヶ{_KANA}'
_SIDE_RE = re.compile(rf'[{_SIDE_CHARS}]+')
_READING_RE = re.compile(rf'[{_KANA}]+')
_TERM_RE = re.compile(r'^([-－]?)([^=＝]+)[=＝]([^=＝]+)$')
_QUOTES = ('"', '“', '”')

_VOICED = {
    'か': 'が', 'き': 'ぎ', 'く': 'ぐ', 'け': 'げ', 'こ': 'ご', 'さ': 'ざ', 'し': 'じ', 'す': 'ず',
    'せ': 'ぜ', 'そ': 'ぞ', 'た': 'だ', 'ち': 'ぢじ', 'つ': 'づず', 'て': 'で', 'と': 'ど',
    'は': 'ばぱ', 'ひ': 'びぴ', 'ふ': 'ぶぷ', 'へ': 'べぺ', 'ほ': 'ぼぽ',
}
_SOKUON_FROM = 'つくちき'
_ROWS = ('あいうえお', 'かきくけこ', 'がぎぐげご', 'さしすせそ', 'ざじずぜぞ', 'たちつてと', 'だぢづでど',
         'なにぬねの', 'はひふへほ', 'ばびぶべぼ', 'ぱぴぷぺぽ', 'まみむめも', 'やゆよ', 'らりるれろ', 'わを')
_ROW_OF = {c: i for i, row in enumerate(_ROWS) for c in row}
_E_ROW = frozenset('えけげせぜてでねへべぺめれぇ')
_EXTRA_READINGS = {'ヵ': ('か', 'が', 'こ', 'け'), 'ヶ': ('か', 'が', 'こ', 'け'), '〆': ('しめ',)}
_SPLITS_MAX = 256
SEARCH_MIN_FAMILIES = 2


def fold(text: str) -> str:
    return ruby_merge_key(text or '')


_SMALL = str.maketrans('ぁぃぅぇぉっゃゅょゎ', 'あいうえおつやゆよわ')


def fold_small(reading: str) -> str:
    return reading.translate(_SMALL)


def is_kanji(c: str) -> bool:
    return bool(_KANJI_RE.fullmatch(c))


def is_kana(c: str) -> bool:
    return bool(_KANA_RE.fullmatch(c))


def variants(reading: str) -> frozenset:
    out = {reading}
    if reading[0] in _VOICED:
        out |= {v + reading[1:] for v in _VOICED[reading[0]]}
    if len(reading) > 1 and reading[-1] in _SOKUON_FROM:
        out |= {r[:-1] + 'っ' for r in list(out)}
    return frozenset(out)


@functools.lru_cache(maxsize=65536)
def kanji_readings(c: str, min_families: int = SEARCH_MIN_FAMILIES) -> frozenset:
    if c in _EXTRA_READINGS:
        return frozenset(_EXTRA_READINGS[c])
    if '豈' <= c <= '﫿':
        c = unicodedata.normalize('NFC', c)
    out = set()
    for r, families in load_kanji_readings().get(c, {}).items():
        if families >= min_families:
            out |= variants(r)
    return frozenset(out)


@functools.lru_cache(maxsize=65536)
def _splits(base: str, furi: str, min_families: int = SEARCH_MIN_FAMILIES, small: bool = False):
    out = []
    norm = fold_small if small else (lambda r: r)

    def walk(k, p, acc):
        if len(out) > _SPLITS_MAX:
            return
        if k == len(base):
            if p == len(furi):
                out.append(tuple(acc))
            return
        c = base[k]
        if is_kana(c):
            f = norm(fold(c))
            if furi.startswith(f, p):
                walk(k + 1, p + len(f), acc + [f])
            return
        if c == '々':
            options = kanji_readings(base[k - 1], min_families) if k and is_kanji(base[k - 1]) else ()
        else:
            options = kanji_readings(c, min_families)
        for r in {norm(r) for r in options}:
            if furi.startswith(r, p):
                walk(k + 1, p + len(r), acc + [r])

    walk(0, 0, [])
    return None if len(out) > _SPLITS_MAX else tuple(out)


def split_tries(base: str, furi: str, min_families: int = SEARCH_MIN_FAMILIES):
    splits = _splits(base, furi, min_families)
    if splits == ():
        splits = _splits(base, fold_small(furi), min_families, True)
    return splits


@functools.lru_cache(maxsize=1)
def frozen_splits() -> dict:
    out = {}
    for _, (base, said, cut) in ruby_table(paths.RUBY_TABLES_PATH, 'reading_splits'):
        found = []
        for part in cut.split(';'):
            where, _, piece = part.partition(':')
            lo, _, hi = where.partition('-')
            found.append((int(lo), int(hi or lo) + 1, piece))
        out[(base, said)] = tuple(sorted(found))
    return out


def _frozen_split(base: str, furi: str, i: int, j: int):
    cut = frozen_splits().get((base, furi))
    if cut is None:
        return False, None
    starts = {lo: (hi, piece) for lo, hi, piece in cut}
    inside = {k for lo, hi, _ in cut for k in range(lo + 1, hi)}
    out, k = [], i
    while k < j:
        if k in starts and starts[k][0] <= j:
            out.append(starts[k][1])
            k = starts[k][0]
        elif k in inside or k in starts or not is_kana(base[k]):
            return True, None
        else:
            out.append(fold(base[k]))
            k += 1
    return True, ''.join(out)


def split_reading(base: str, furi: str, i: int, j: int):
    furi = fold(furi)
    held, answer = _frozen_split(base, furi, i, j)
    if held:
        return answer
    splits = None
    for families in (SEARCH_MIN_FAMILIES, 1):
        splits = split_tries(base, furi, families)
        if splits != ():
            break
    if not splits:
        return None
    found = {''.join(s[i:j]) for s in splits}
    return found.pop() if len(found) == 1 else None


def same_reading(found: str, wanted: str, slang: bool = False) -> bool:
    return (_same(found, wanted, slang)
            or _same(fold_small(found or ''), fold_small(wanted or ''), slang))


def _same(found: str, wanted: str, slang: bool) -> bool:
    if found == wanted:
        return True
    if not found or not wanted or len(found) != len(wanted):
        return False
    n = len(wanted)

    def ok_first(f, w):
        return f == w or f in _VOICED.get(w, '')

    def ok_last(f, w):
        return (f == w or (f == 'っ' and w in _SOKUON_FROM)
                or (slang and f in _ROW_OF and _ROW_OF.get(f) == _ROW_OF.get(w)))

    if n == 1:
        f, w = found, wanted
        return ok_first(f, w) or ok_last(f, w)
    return ok_first(found[0], wanted[0]) and ok_last(found[-1], wanted[-1]) and found[1:-1] == wanted[1:-1]


def _skeleton(word: str):
    parts, k = [], 0
    while k < len(word):
        if is_kana(word[k]):
            parts.append(re.escape(fold(word[k])))
            k += 1
        else:
            while k < len(word) and not is_kana(word[k]):
                k += 1
            parts.append('(.+?)')
    return re.compile('^' + ''.join(parts) + '$')


@dataclass(frozen=True)
class ReadingTerm:
    word: str
    reading: str
    stem: str
    conjugates: bool
    i_adj: bool
    lemmas: tuple
    start_edge: bool = False
    end_edge: bool = False
    lead: bool = False
    trail: bool = False
    old_forms: object = None

    @property
    def kanji(self) -> str:
        return ''.join(c for c in self.word if is_kanji(c))

    @functools.cached_property
    def all_kanji(self) -> frozenset:
        return frozenset(f for c in self.kanji for f in self.forms_of(c))

    def fold(self, text: str) -> str:
        table = self._fold_table
        return text.translate(table) if table and text else text

    @functools.cached_property
    def _fold_table(self):
        if self.old_forms is None:
            return None
        from aobana.search import kanji_forms
        return kanji_forms.fold_table(self.old_forms)

    @functools.cached_property
    def spellings(self) -> tuple:
        if self.old_forms is None:
            return (self.word,)
        from aobana.search import kanji_forms
        return (self.word, *kanji_forms.spellings(self.word, self.old_forms))

    def forms_of(self, char: str) -> set:
        if self.old_forms is None:
            return {char}
        from aobana.search import kanji_forms
        return set(kanji_forms.twins(self.old_forms).get(char) or {char})


def _term(word: str, reading: str):
    if not _SIDE_RE.fullmatch(word) or not any(is_kanji(c) for c in word):
        return None
    if not _READING_RE.fullmatch(reading):
        return None
    r = fold(reading)
    if not _skeleton(word).match(r):
        return None
    last = max(k for k, c in enumerate(word) if is_kanji(c))
    tail = fold(word[last + 1:])
    stem = r[:len(r) - len(tail)] if tail else r
    from aobana.search import furigana
    with furigana.tagger() as (tok, mode):
        toks = list(tok.tokenize(word, mode))
        entries = [m for m in furigana._TAGGER_DICT[0].lookup(word) if fold(m.reading_form()) == r]
    if entries:
        lemmas = (frozenset(m.normalized_form().split('-')[0] for m in entries),)
        pos = {m.part_of_speech()[0] for m in entries}
        conjugates = bool(pos & {'動詞', '形容詞', '助動詞'})
        i_adj = '形容詞' in pos and word.endswith('い')
        return ReadingTerm(word, r, stem, conjugates, i_adj, lemmas)
    lemmas = []
    for t in toks:
        pos = t.part_of_speech()[0]
        surface = t.surface()
        is_symbol = pos == '補助記号' and not re.search(rf'[{KANJI_CHARS}぀-ヿ]', surface)
        # A particle inside the word stays: 気に入る is 気, に, 入る, so 気に入った is found by its reading too
        inside = pos == '助詞' and lemmas and any(is_kanji(c) for c in word[t.end():])
        if (pos not in ('助動詞', '助詞') or inside) and not is_symbol:
            base = t.normalized_form()
            if surface == 'いい' and base == '言う':
                base = '良い'
            lemmas.append(frozenset((base,)))
    last_pos = toks[-1].part_of_speech()[0] if toks else ''
    content = [t for t in toks if t.part_of_speech()[0] not in ('助動詞', '助詞', '補助記号')]
    i_adj = bool(content) and content[-1].part_of_speech()[0] == '形容詞' and word.endswith('い')
    return ReadingTerm(word, r, stem, last_pos in ('動詞', '形容詞', '助動詞'), i_adj, tuple(lemmas))


_chunks = quoted_split


_READING_MARKS = str.maketrans('', '', '↓↑・／＼/\\')


def _is_term_shape(word: str, reading: str) -> bool:
    return bool(_SIDE_RE.fullmatch(word) and any(is_kanji(c) for c in word)
                and _READING_RE.fullmatch(reading))


def _term_dictionary_form(word: str, reading: str):
    from aobana.search import furigana
    last = max(k for k, c in enumerate(word) if is_kanji(c))
    forms = []
    with furigana.tagger():
        lexicon = furigana._TAGGER_DICT[0]
        for end in range(len(word), last, -1):
            head = word[:end]
            for m in lexicon.lookup(head):
                form = m.dictionary_form()
                if (m.surface() == head and m.part_of_speech()[0] in ('動詞', '形容詞')
                        and form != word and form not in forms):
                    forms.append(form)
    for form in forms:
        if _is_term_shape(form, reading):
            term = _term(form, reading)
            if term is not None:
                return term
    return None


def _term_leading_kana(word: str, reading: str):
    lead = 0
    while lead < len(word) and is_kana(word[lead]):
        lead += 1
    head = fold(word[:lead])
    if not head or fold(reading).startswith(head):
        return None
    return _term(word, head + reading)


@functools.lru_cache(maxsize=1024)
def resolve_term(word: str, reading: str):
    reading = reading.translate(_READING_MARKS)
    term = _term(word, reading)
    if term is None and _is_term_shape(word, reading):
        term = _term_dictionary_form(word, reading) or _term_leading_kana(word, reading)
    return term


def _starred(word: str):
    plain = word.replace('＊', '*')
    bare = plain.strip('*')
    if not bare or '*' in bare:
        return None
    return bare, plain.startswith('*'), plain.endswith('*')


def _chunk_term(chunk: str, exact: bool = False):
    m = None if any(c in chunk for c in _QUOTES) else _TERM_RE.match(chunk)
    if exact and m and any(s in m.group(2) for s in '*＊'):
        return None
    starred = m and _starred(m.group(2))
    if not starred:
        return None
    bare, lead, trail = starred
    term = resolve_term(bare, m.group(3))
    if term and bare != m.group(2):
        one = lead != trail
        term = dataclasses.replace(term, start_edge=not lead and trail, end_edge=lead and not trail,
                                   lead=lead and one, trail=trail and one)
    return (m.group(1), term) if term else None


def _fallback_word(chunk, exact=False):
    match = None if any(c in chunk for c in _QUOTES) else _TERM_RE.match(chunk)
    if exact and match and any(s in match[2] for s in '*＊'):
        return None
    starred = match and _starred(match[2])
    if (starred and _is_term_shape(starred[0], match[3].translate(_READING_MARKS))
            and resolve_term(starred[0], match[3]) is None):
        return match[1] + match[2]
    return None


def reading_star_inside(q):
    if not q or ('=' not in q and '＝' not in q) or not any(s in q for s in '*＊'):
        return []
    out = []
    for chunk in _chunks(_join_spaced(q)):
        m = None if any(c in chunk for c in _QUOTES) else _TERM_RE.match(chunk)
        if (m and _KANJI_RE.search(m.group(2))
                and _READING_RE.fullmatch(m.group(3).translate(_READING_MARKS))
                and any(s in m.group(2) for s in '*＊') and _starred(m.group(2)) is None
                and m.group(2).replace('＊', '*').strip('*')):
            out.append(m.group(2))
    return out


def _reading_star_terms(q, alone):
    if not q or ('=' not in q and '＝' not in q) or not any(s in q for s in '*＊'):
        return []
    out = []
    for chunk in _chunks(_join_spaced(q)):
        m = None if any(c in chunk for c in _QUOTES) else _TERM_RE.match(chunk)
        if not m:
            continue
        word, reading = m.group(2).replace('＊', '*'), m.group(3).replace('＊', '*')
        kana = reading.replace('*', '').translate(_READING_MARKS)
        if not kana or not _READING_RE.fullmatch(kana):
            continue
        stars_alone = not word.strip('*') and '*' in word
        if stars_alone if alone else (not stars_alone and '*' in reading and _KANJI_RE.search(word)):
            out.append(chunk.lstrip('-－'))
    return out


def reading_star_reading(q):
    return _reading_star_terms(q, False)


def reading_star_alone(q):
    return _reading_star_terms(q, True)


def reading_fallback_words(q, exact=False):
    return [word.lstrip('-－') for chunk in _chunks(_join_spaced(q))
            if (word := _fallback_word(chunk, exact)) is not None]


def _join_spaced(q: str) -> str:
    parts, current, quoted = [], [], False
    for char in q:
        if char in _QUOTES:
            text = ''.join(current)
            parts.append(text if quoted else _SPACED_EQ_RE.sub(r'\1', text))
            parts.append(char)
            current = []
            quoted = not quoted
        else:
            current.append(char)
    text = ''.join(current)
    parts.append(text if quoted else _SPACED_EQ_RE.sub(r'\1', text))
    return ''.join(parts)


def literal_equal_terms(q, exact=False):
    return tuple(chunk.strip('"“”') for chunk in _chunks(_join_spaced(q))
                 if not chunk.startswith(('-', '－')) and not _chunk_term(chunk, exact)
                 and re.search(r'[^=＝\s][=＝][^=＝\s]', chunk))


def parse_reading_terms(q: str, exact: bool = False):
    if not q or ('=' not in q and '＝' not in q):
        return q, (), (), q
    # 旧字体・異体字 is part of the key: a term parsed with it off kept it off after it was turned on
    from aobana.search import kanji_forms
    return _parse_reading_terms(q, exact, None if exact else kanji_forms.old_forms_on())


def _lemma_forms(lemmas, on):
    from aobana.search import kanji_forms
    return tuple(frozenset(f for lemma in group for f in (lemma, *kanji_forms.spellings(lemma, on)))
                 for group in lemmas)


@functools.lru_cache(maxsize=256)
def _parse_reading_terms(q, exact, on):
    joined = _join_spaced(q)
    plain, rest, terms, neg = [], [], [], []
    for chunk in _chunks(joined):
        found = _chunk_term(chunk, exact)
        if not found:
            chunk = _fallback_word(chunk, exact) or chunk
            plain.append(chunk)
            rest.append(chunk)
            continue
        sign, term = found
        if sign:
            neg.append(term)
        else:
            terms.append(term)
            plain.append(term.word)
    if not terms and not neg:
        if reading_fallback_words(joined, exact):
            return ' '.join(plain), (), (), ' '.join(rest)
        return joined, (), (), joined
    if not exact:
        # A term finds each form of its kanji, as the plain search does; an excluded one drops only its own
        # and its kana spellings by either form's lemma (澤＝さわ finds サワ, whose lemma is 沢)
        terms = [dataclasses.replace(t, old_forms=on, lemmas=_lemma_forms(t.lemmas, on)) for t in terms]
    return ' '.join(plain), tuple(terms), tuple(neg), ' '.join(rest)


class Overlaps:

    def __init__(self, items):
        named = bool(items) and isinstance(items[0], dict)
        self.items = sorted(items, key=itemgetter('start') if named else itemgetter(0))
        self.bounds = [(x['start'], x['end']) if named else (x[0], x[1]) for x in self.items]
        self.starts = [s for s, _ in self.bounds]
        self.reach = list(itertools.accumulate((e for _, e in self.bounds), max))

    def over(self, a: int, b: int):
        k = bisect.bisect_right(self.reach, a)
        while k < len(self.items) and self.starts[k] < b:
            if self.bounds[k][1] > a:
                yield self.items[k]
            k += 1

    def any_over(self, a: int, b: int) -> bool:
        return next(self.over(a, b), None) is not None


def _index(analysis, key: str) -> Overlaps:
    cache = analysis.setdefault('_overlaps', {})
    if key not in cache:
        cache[key] = Overlaps(analysis[key])
    return cache[key]


def token_reading(w) -> str:
    reading = fold(w.get('reading') or '')
    cut = w.get('cut')
    if cut:
        inner = fold(cut.strip('（()）'))
        if inner and reading.endswith(inner) and len(reading) > len(inner):
            reading = reading[:-len(inner)]
    return reading


def _align(w):
    if 'align' in w:
        return w['align']
    surface, reading, segs = w['surface'], token_reading(w), None
    if surface and reading and _READING_RE.fullmatch(reading):
        runs, k = [], 0
        while k < len(surface):
            j = k + 1
            if not is_kana(surface[k]):
                while j < len(surface) and not is_kana(surface[j]):
                    j += 1
            runs.append((k, j, not is_kana(surface[k])))
            k = j
        pattern = ''.join('(.+?)' if block else f'({re.escape(fold(surface[a:b]))})' for a, b, block in runs)
        m = re.fullmatch(pattern, reading)
        if m:
            segs = [(w['start'] + a, w['start'] + b, m.group(n + 1), block)
                    for n, (a, b, block) in enumerate(runs)]
    w['align'] = segs
    return segs


_NO_READINGS = (frozenset(), frozenset())


def own_work_readings(work, word: str) -> set:
    if not work:
        return set()
    from aobana.search import furigana
    conns = furigana._lexicon_tables()
    if conns is None:
        by_work, _, _ = furigana.get_ruby_lexicon()
        own = by_work.get((work, word), set())
    else:
        own, _ = furigana.lexicon_works(conns, work[0], word).get(work[1], _NO_READINGS)
    return {fold(r) for r in own if not sic_ruby(word, r)}


_RUBY_WORKS_MEMO = {}


def works_with_ruby_on(media: str, kanji: str):
    from aobana.search import furigana
    conns = furigana._lexicon_tables()
    if conns is None:
        return None
    key = (furigana._LEXICON_LOCAL.gen, media, kanji)
    got = _RUBY_WORKS_MEMO.get(key)
    if got is None:
        if len(_RUBY_WORKS_MEMO) > 4096:
            _RUBY_WORKS_MEMO.clear()
        conn = conns.get(media)
        got = _RUBY_WORKS_MEMO[key] = frozenset() if conn is None else frozenset(f for (f,) in conn.execute(
            "SELECT DISTINCT folder FROM ruby_lexicon WHERE instr(base, ?) > 0", (kanji,)))
    return got


def work_has_ruby_on(work, kanji: str):
    media, folder = work
    if media != 'epub':
        works = works_with_ruby_on(media, kanji)
        return None if works is None else folder in works
    from aobana.search import furigana
    conns = furigana._lexicon_tables()
    if conns is None:
        return None
    key = (furigana._LEXICON_LOCAL.gen, media, folder, kanji)
    got = _RUBY_WORKS_MEMO.get(key)
    if got is None:
        if len(_RUBY_WORKS_MEMO) > 65536:
            _RUBY_WORKS_MEMO.clear()
        conn = conns.get(media)
        try:
            sources = [] if conn is None else [s for (s,) in conn.execute(
                "SELECT DISTINCT source_id FROM chapters WHERE file = ? OR (file >= ? AND file < ?)"
                " OR (file >= ? AND file < ?)",
                (folder, folder + chr(92), folder + chr(93), folder + '/', folder + '0'))]
            if len(sources) > 500:
                got = True
            else:
                got = bool(sources) and conn.execute(
                    "SELECT 1 FROM ruby_lexicon WHERE source_id IN (%s) AND folder = ? AND instr(base, ?) > 0"
                    " LIMIT 1" % ",".join("?" * len(sources)), (*sources, folder, kanji)).fetchone() is not None
        except sqlite3.Error:
            return None
        _RUBY_WORKS_MEMO[key] = got
    return got


def ruby_only_cannot_match(terms, line: str, media: str, work) -> bool:
    from aobana.indexing.subtitle_ruby import has_native_ruby
    from aobana.search.furigana import drawn_ruby_re
    if has_native_ruby(line) or next(drawn_ruby_re(media).finditer(line), None) is not None:
        return False
    for term in terms:
        if not term.kanji:
            return False
        if (work and any(work_has_ruby_on(work, k) is not False for k in sorted(term.forms_of(term.kanji[0])))
                and _work_may_read(work, term)):
            continue
        return True
    return False


def _work_may_read(work, term) -> bool:
    # 入り口 is 入口 in a line too, whose ruby may read it: a word with kana between its kanji
    if len(term.lemmas) > 1 or any(re.search(rf'[{KANJI_CHARS}][ぁ-ゖァ-ヺー]+[{KANJI_CHARS}]', w)
                                   for w in {term.word}.union(*term.lemmas)):
        return True
    # The word's letters, and an inflected form of its lemma up to the last kanji (見た: 見)
    lemmas = [l for some in term.lemmas for l in some if any(map(is_kanji, l))]
    for word in {term.word, *(w[:max(k for k, c in enumerate(w) if is_kanji(c)) + 1] for w in [term.word, *lemmas])}:
        ways = ['']
        for c in word:
            ways = [w + f for w in ways for f in sorted(term.forms_of(c))]
            if len(ways) > 64:
                return True
        for written in ways:
            own = own_work_readings(work, written)
            if len(own) == 1 and work_ruby_counts(work, written, next(iter(own))):
                return True
    return False


def own_work_alone(work, word: str) -> set:
    if not work:
        return set()
    from aobana.search import furigana
    conns = furigana._lexicon_tables()
    if conns is None:
        _, _, alone = furigana.get_ruby_lexicon()
        own = alone.get((work, word), set())
    else:
        _, own = furigana.lexicon_works(conns, work[0], word).get(work[1], _NO_READINGS)
    return {fold(r) for r in own if not sic_ruby(word, r)}


@functools.lru_cache(maxsize=65536)
def dictionary_entries(word: str) -> frozenset:
    from aobana.search import furigana
    with furigana.tagger():
        entries = furigana._TAGGER_DICT[0].lookup(word)
    return frozenset((fold_small(fold(m.reading_form())), m.part_of_speech()[1] == '固有名詞')
                     for m in entries if m.surface() == word)


_DIGITS_RE = re.compile(r'[0-9０-９]+')


def work_ruby_counts(work, word: str, reading: str) -> bool:
    if _DIGITS_RE.fullmatch(word):
        return False
    if len(word) == 1 and reading not in own_work_alone(work, word):
        return False
    entries = dictionary_entries(word)
    return not entries or (fold_small(reading), True) in entries


def _whole_words(analysis, a: int, b: int) -> bool:
    for w in _index(analysis, 'words').over(a, b):
        if w['start'] < a or w['end'] > b:
            return False
    return True


def span_reading(analysis, a: int, b: int, work=None, why: list = None):
    text = analysis['clean_text']
    if not 0 <= a < b <= len(text):
        return None
    pieces = {}
    covered = [False] * (b - a)

    def put(lo, hi, reading, source):
        pieces[lo] = (hi, reading)
        for k in range(lo, hi):
            covered[k - a] = True
        if why is not None and source not in why:
            why.append(source)

    for sp in _index(analysis, 'ruby_spans').over(a, b):
        # Nor is a sic mark, `｜勤(ママ)` (utils.sic_ruby)
        if not ruby_reads(sp['furi']) or sic_ruby(text[sp['start']:sp['end']], sp['furi']):
            continue
        s, e = sp['start'], sp['end']
        lo, hi = max(s, a), min(e, b)
        if s >= a and e <= b:
            put(lo, hi, fold(sp['furi']), 'ruby')
            continue
        r = split_reading(text[s:e], sp['furi'], lo - s, hi - s)
        if r is None:
            return None
        put(lo, hi, r, 'ruby split')

    if not pieces and work:
        own = own_work_readings(work, text[a:b])
        if len(own) == 1 and _whole_words(analysis, a, b) \
                and work_ruby_counts(work, text[a:b], next(iter(own))):
            if why is not None:
                why.append('work')
            return next(iter(own))

    for w in _index(analysis, 'words').over(a, b):
        lo, hi = max(w['start'], a), min(w['end'], b)
        if all(covered[k - a] for k in range(lo, hi)):
            continue
        segs = _align(w)
        if segs is None:
            whole = token_reading(w)
            if w['start'] >= a and w['end'] <= b and not any(covered[k - a] for k in range(lo, hi)) \
                    and whole and _READING_RE.fullmatch(whole):
                put(lo, hi, whole, 'sudachi')
                continue
            return None
        for s, e, r, block in segs:
            if not block:
                continue
            k = max(s, a)
            while k < min(e, b):
                if covered[k - a]:
                    k += 1
                    continue
                j = k
                while j < min(e, b) and not covered[j - a]:
                    j += 1
                if k == s and j == e:
                    put(k, j, r, 'sudachi')
                else:
                    part = split_reading(text[s:e], r, k - s, j - s)
                    if part is None:
                        return None
                    put(k, j, part, 'split')
                k = j

    out, k = [], a
    while k < b:
        if k in pieces:
            hi, r = pieces[k]
            out.append(r)
            k = hi
        elif is_kana(text[k]):
            out.append(fold(text[k]))
            k += 1
        else:
            return None
    return ''.join(out)


def _ends_e_row(text: str) -> bool:
    t = fold(text).rstrip('ーっ')
    return bool(t) and t[-1] in _E_ROW


_GUESSED = frozenset(('sudachi', 'split'))
_AUTHORED = frozenset(('ruby', 'ruby split', 'work'))

_STEM_ENDS = ('すぎ', 'スギ', '過ぎ')
_STEM_END_WORDS = frozenset(('そう', 'そー', 'ソウ', 'さう', 'み', 'ミ', 'げ', 'ゲ', 'う', 'ウ'))


@functools.lru_cache(maxsize=4096)
def _spells_particle(kana: str) -> bool:
    from aobana.search import furigana
    with furigana.tagger():
        entries = furigana._TAGGER_DICT[0].lookup(kana)
    return any(m.part_of_speech()[0] == '助詞' and m.part_of_speech()[1] != '終助詞' for m in entries)


def _stem_counts(seq, j: int, stem: str) -> bool:
    if j >= len(seq):
        return True
    w = seq[j]
    s = w['surface']
    if w['pos'] == '補助記号' or s[0] in 'っッーｰ～〜ぇいイ' or s.startswith(_STEM_ENDS) or s in _STEM_END_WORDS:
        return True
    if w['pos'] == '接尾辞' and s[0] in 'がガ':
        return True
    if s in ('さ', 'サ') and w['pos'] == '接尾辞':
        after = seq[j + 1]['pos_full'] if j + 1 < len(seq) else None
        return (after is not None and after[0] == '助詞' and after[1] != '終助詞') \
            or not _spells_particle(stem)
    return False


def occurrences(analysis, term: ReadingTerm, work=None, exact=False, ruby_only=False, second=True):
    spots = _occurrences(analysis, term, work, exact, ruby_only, second)
    if not (term.start_edge or term.end_edge or term.lead or term.trail):
        yield from spots
        return
    from aobana.search.wildcard import is_text
    text = analysis['clean_text']
    line_end = len(text.rstrip())
    words = analysis['words']
    starts, ends = {w['start'] for w in words}, {w['end'] for w in words}
    for spot in spots:
        if ((not term.start_edge or spot[0] in starts)
                and (not term.end_edge or spot[1] in ends)
                and (not term.lead or (0 < spot[0] <= line_end and is_text(text[spot[0] - 1])))
                and (not term.trail or (spot[1] < line_end and is_text(text[spot[1]])))):
            yield spot


_ALSO_AT_ONCE = 4


def _read_also(analysis, pick: int) -> dict:
    kept = analysis.setdefault('_also', {})
    if pick not in kept:
        n, words = -1, []
        for w in analysis['words']:
            if 'also' in w:
                n += 1
                if pick >> n % _ALSO_AT_ONCE & 1:
                    # Without what a word (`align`, _align) and the line keep of the first reading
                    w = {**{k: v for k, v in w.items() if k != 'align'}, 'reading': w['also']}
            words.append(w)
        other = dict(analysis, words=words)
        other.pop('_overlaps', None)
        kept[pick] = other
    return kept[pick]


def _also_read(analysis, a: int, b: int, work, wanted: str) -> bool:
    # 本 in 日本 is not read by the second reading of the whole word
    two = [w for w in _index(analysis, 'words').over(a, b)
           if 'also' in w and not ('also_to' in w and (w['start'] < a or w['also_to'] > b))]
    if not two:
        return False
    if '_also_at' not in analysis:
        analysis['_also_at'] = {w['start']: n for n, w in enumerate(w for w in analysis['words'] if 'also' in w)}
    # 私の日本: わたしのにほん, わたしのにっぽん, わたくしのにほん. Past four such words, all of them at once
    bits = [1 << analysis['_also_at'][w['start']] % _ALSO_AT_ONCE for w in two]
    picks = ({sum(bit for n, bit in enumerate(bits) if some >> n & 1) for some in range(1, 2 ** len(bits))}
             if len(bits) <= _ALSO_AT_ONCE else {2 ** _ALSO_AT_ONCE - 1})
    for pick in sorted(picks):
        r = span_reading(_read_also(analysis, pick), a, b, work)
        if r is not None and same_reading(r, wanted):
            return True
    return False


def _occurrences(analysis, term: ReadingTerm, work=None, exact=False, ruby_only=False, second=True):
    from aobana.search.furigana import may_be_stem, token_base
    text = analysis['clean_text']
    seek, word = term.fold(text), term.fold(term.word)

    def doubted(why):
        return bool(_GUESSED.intersection(why)) or (ruby_only and not _AUTHORED.intersection(why))
    i = seek.find(word)
    while i != -1:
        why = []
        r = span_reading(analysis, i, i + len(word), work, why)
        ok = r is not None and same_reading(r, term.reading) or second and _also_read(analysis, i, i + len(word), work, term.reading)
        yield (i, i + len(word), ok, doubted(why))
        i = seek.find(word, i + 1)
    n = 0 if exact else len(term.lemmas)
    if n:
        seq = [w for w in analysis['words'] if w['pos'] != '空白']
        for k in range(len(seq) - n + 1):
            if token_base(seq[k]) not in term.lemmas[0]:
                continue
            run = seq[k:k + n]
            if n > 1 and any(token_base(w) not in lemmas for w, lemmas in zip(run, term.lemmas)):
                continue
            a, b = run[0]['start'], run[-1]['end']
            run_text = text[a:b]
            kanji = [p for p, c in enumerate(run_text) if is_kanji(c)]
            spelled = ''.join(run_text[p] for p in kanji) if kanji else ''.join(
                c for w in run for c in token_base(w) if is_kanji(c))
            if term.fold(spelled) != term.fold(term.kanji):
                continue
            why = []
            if kanji:
                last = kanji[-1] + 1
                r = span_reading(analysis, a, a + last, work, why)
                slang = term.i_adj and _ends_e_row(run_text[last:])
                ok = r is not None and same_reading(r, term.stem, slang) or second and _also_read(analysis, a, a + last, work, term.stem)
            else:
                r = fold(run_text)
                if (term.i_adj and str(run[-1].get('pos_full', ('',) * 6)[5]).startswith('語幹')
                        and not _stem_counts(seq, k + n, run[-1]['surface'])):
                    continue
                if term.conjugates:
                    slang = term.i_adj and _ends_e_row(run_text)
                    ok = same_reading(r[:len(term.stem)], term.stem, slang)
                else:
                    ok = same_reading(r, term.reading)
                if ok and term.i_adj and 'pos_full' not in run[-1] and may_be_stem(run[-1]['surface']):
                    # The index does not say which form a word is in (engine.stored_matches)
                    analysis['unsettled'], ok = True, False
            yield (a, b, ok, doubted(why))


def whole_words_read(term: ReadingTerm, clean_text: str, ends: list, reads: list, work) -> bool:
    if term.start_edge or term.end_edge or term.lead or term.trail:
        return False
    a = term.fold(clean_text).find(term.fold(term.word))
    b = a + len(term.word)
    first = 0 if a == 0 else bisect.bisect_left(ends, a) + 1
    last = bisect.bisect_left(ends, b)
    if a < 0 or first and ends[first - 1] != a or ends[last] != b:
        return False
    parts = [fold(r) for r in reads[first:last + 1]]
    return (all(map(_READING_RE.fullmatch, parts)) and same_reading(''.join(parts), term.reading)
            and not own_work_readings(work, clean_text[a:b]))


def matched_spans(analysis, terms, work=None, exact=False, ruby_only=False):
    matched, unmatched, guessed = [], [], []
    for term in terms:
        for a, b, ok, guess in occurrences(analysis, term, work, exact, ruby_only):
            ok = ok and not (ruby_only and guess)
            (matched if ok else unmatched).append((a, b))
            if ok and guess:
                guessed.append((a, b))
    return matched, unmatched, guessed


def row_matches(analysis, terms, neg_terms, work=None, exact=False, ruby_only=False) -> bool:
    for term in terms:
        if not any(ok and not (ruby_only and guess)
                   for _, _, ok, guess in occurrences(analysis, term, work, exact, ruby_only)):
            return False
    for term in neg_terms:
        # By the first reading alone: 日本 -日本＝にほん would drop every line, no text says which one it is
        if any(ok for _, _, ok, _ in occurrences(analysis, term, work, exact, second=False)):
            return False
    return True


def prefilter_keys(term: ReadingTerm) -> tuple:
    out = set()
    # Full size too: 一＝いっ is what 同一人物 is stored with, いつ
    for s in {term.stem, fold_small(term.stem)}:
        lasts = {s[-1]}
        if s[-1] in _SOKUON_FROM:
            lasts.add('っ')
        if term.i_adj and s[-1] in _ROW_OF:
            lasts |= set(_ROWS[_ROW_OF[s[-1]]])
        for last in lasts:
            key = s[:-1] + last
            out.add(key)
            out |= {v + key[1:] for v in _VOICED.get(key[0], '')}
    return tuple(sorted(out))
