import collections
from functools import lru_cache
import hashlib
import json
import os
import re
import threading

from aobana.media import shape as _shape
from aobana.utils import katakana_to_hiragana

POLICY = 'iplusone-1'
# Grammar, not vocabulary: a form one of whose dictionary entries is a particle or an auxiliary
# (は is also a noun and a letter's name in the dictionary, ます a noun), or one that is only symbols.
GRAMMAR_POS = frozenset(('助詞', '助動詞'))
SYMBOL_POS = frozenset(('補助記号', '記号', '空白'))
WORD = re.compile(r'[ぁ-ヿ㐀-鿿豈-﫿\U00020000-\U0003347FA-Za-zＡ-Ｚａ-ｚ]')
# i+1 first under おすすめ: how far apart two groups' scores are; おすすめ's own score is at most 1.5
# (the length's 1, the exact match's 0.5), so a group never reaches into the one before it.
GROUP_STEP = 10.0
# i+1 first: the lines that write the searched word in kana as another of its readings (つらい for
# からい) come after every line that holds it as typed, in groups of their own.
OTHER_READING = 100


def first_score(score, i1, known, total, other_reading=False):
    group = 0 if i1 else max(1, total - known)
    return score - GROUP_STEP * (group + OTHER_READING * other_reading)


_DICT = []


def _dictionary():
    if not _DICT:
        from aobana.search.furigana import tagger, _TAGGER_DICT
        with tagger():
            _DICT.append(_TAGGER_DICT[0])
    return _DICT[0]


@lru_cache(maxsize=200_000)
def is_grammar(form):
    if not WORD.search(form):
        return True
    pos = [m.part_of_speech() for m in _dictionary().lookup(form) if m.normalized_form() == form]
    if any(p[0] in GRAMMAR_POS or p[1] == '助動詞語幹' for p in pos):
        return True
    return bool(pos) and all(p[0] in SYMBOL_POS for p in pos)


@lru_cache(maxsize=200_000)
def is_name(form):
    pos = [m.part_of_speech() for m in _dictionary().lookup(form) if m.normalized_form() == form]
    return bool(pos) and all(p[1] == '固有名詞' for p in pos)


KANA_ONLY = re.compile(r'[ぁ-ゖァ-ヺー]+')
KATAKANA_ONLY = re.compile(r'[ァ-ヺー]+')
# Parts of speech that make an interjection's form also a word in its own right (is_noise)
WORD_POS = frozenset(('動詞', '形容詞', '副詞', '代名詞', '連体詞', '接続詞', '形状詞'))
# Sounds the dictionary also gives as an adverb or a verb (うう, くっ, おす) that JMdict lists only as
# interjections: noise too. さあ, ほう and うむ stay words (「さあ、行こう」).
SOUNDS = frozenset(('うう', 'くっ', 'ふう', 'くう', 'だあ', 'ぬう', 'くくく', 'おす', 'けっ', 'ぷっ', 'イヤー',
                    'ぶう', 'ひょう', 'ウフッ',
                    'ウフ', 'ブヒ', 'イヒヒ', 'グフフ', 'アワワ', 'ホーホー', 'バブバブ', 'グチャ', 'シッシッ', 'ブッブー',
                    'ウッキッキー', 'ゲフンゲフン', 'ウィウィ', 'ウイウイ', 'イヤン', 'ピエン', 'バチコーン', 'デュクシ'))


@lru_cache(maxsize=200_000)
def is_noise(form):
    if form in SOUNDS or form in table_sounds():
        return True
    pos = {m.part_of_speech()[0] for m in _dictionary().lookup(form) if m.normalized_form() == form}
    if not pos:
        return bool(KATAKANA_ONLY.fullmatch(form)) and form not in jmdict_katakana()
    return (len(form) <= 3 and bool(KANA_ONLY.fullmatch(form)) and '感動詞' in pos
            and pos.isdisjoint(WORD_POS))


@lru_cache(maxsize=1)
def jmdict_katakana():
    from aobana.paths import RUBY_TABLES_PATH
    from aobana.utils import ruby_table
    return frozenset(cols[0] for _, cols in ruby_table(RUBY_TABLES_PATH, 'katakana'))


@lru_cache(maxsize=1)
def table_sounds():
    from aobana.paths import RUBY_TABLES_PATH
    from aobana.utils import ruby_table
    return frozenset(cols[0] for _, cols in ruby_table(RUBY_TABLES_PATH, 'sounds'))


@lru_cache(maxsize=1)
def sounds_key():
    import hashlib
    text = '\n'.join(sorted(SOUNDS | table_sounds()))
    return hashlib.sha256(text.encode('utf-8')).hexdigest()[:16]


def is_skipped(form):
    return is_grammar(form) or is_name(form) or is_noise(form)


# The suffixes for people and plurals (俺たち, 小杉さん, 馬鹿め) and the prefixes 大 and お/ご (大喧嘩,
# お茶): no word of their own beside a word. Short lists, until the index can store each word's
# part of speech.
SUFFIXES = frozenset(('達', 'さん', 'ちゃん', '君', 'め'))
PREFIXES = frozenset(('大', '御'))
AFFIXES = SUFFIXES | PREFIXES


def is_affix_at(tokens, i):
    tok = tokens[i]
    if tok in SUFFIXES and i > 0 and not is_grammar(tokens[i - 1]):
        return True
    return tok in PREFIXES and i + 1 < len(tokens) and not is_grammar(tokens[i + 1])


_FORMS_LOCK = threading.Lock()
_SEEN_MAX = 500_000
_SEEN = set()
_GRAMMAR = set()


def _learn_forms(forms):
    if len(_SEEN) >= _SEEN_MAX:
        return {f for f in forms if is_skipped(f)}
    extra = set()
    with _FORMS_LOCK:
        for f in forms:
            g = is_skipped(f)
            if len(_SEEN) < _SEEN_MAX:
                if g:
                    _GRAMMAR.add(f)
                _SEEN.add(f)
            elif g:
                extra.add(f)
    return extra


def tokenize(text):
    from aobana.search.furigana import tagger
    from aobana.utils import sudachi_pieces
    with tagger() as (tok, mode):
        pieces = [list(tok.tokenize(p, mode)) for p in sudachi_pieces(text)]
    return tuple(m.normalized_form() for ms in pieces for m in ms if not m.surface().isspace())


def target_units(query):
    from aobana.search.furigana import tagger
    with tagger() as (tok, mode):
        words = [m for m in tok.tokenize(query, mode) if not m.surface().isspace()]
    whole = len(words) == 1
    while len(words) > 1 and words[-1].part_of_speech()[0] in ('助動詞', '助詞'):
        words.pop()
    units = tuple(m.normalized_form() for m in words)
    if any(not is_grammar(u) for u in units):
        return units
    q = query.strip()
    if _first_kanji(q):
        return units
    forms = _word_forms(q)
    return () if not forms else units if whole else (forms[0] if len(forms) == 1 else q,)


@lru_cache(maxsize=2_000)
def _word_forms(kana):
    if len(kana) < 2 or not KANA_ONLY.fullmatch(kana):
        return ()
    return tuple(sorted({m.normalized_form() for m in _dictionary().lookup(kana)
                         if m.dictionary_form() == kana and m.part_of_speech()[0] in KANA_KINDS
                         and m.part_of_speech()[1] not in ('固有名詞', '助動詞語幹')}))


def _katakana(text):
    return ''.join(chr(ord(c) + 0x60) if 'ぁ' <= c <= 'ゖ' else c for c in text)


def entry_units(expression, reading=''):
    units = tokenize(expression)
    if len(units) == 1 and reading:
        want = _katakana(reading)
        forms = {m.normalized_form() for m in _dictionary().lookup(expression) if m.reading_form() == want}
        if len(forms) == 1:
            units = (forms.pop(),)
    return units


_VOICED = str.maketrans('がぎぐげござじずぜぞだぢづでどばびぶべぼぱぴぷぺぽ', 'かきくけこさしすせそたちつてとはひふへほはひふへほ')
KANA = re.compile(r'[ぁ-ゖァ-ヺー]+')
LETTER_OR_DIGIT = re.compile(r'[ぁ-ヿ㐀-鿿豈-﫿\U00020000-\U0003347FA-Za-zＡ-Ｚａ-ｚ0-9０-９]')
SPACE_READING = 'きごう'


def fold(reading):
    return katakana_to_hiragana(reading).translate(_VOICED)


@lru_cache(maxsize=20_000)
def readings_of(form):
    return frozenset(fold(m.reading_form()) for m in _dictionary().lookup(form)
                     if m.normalized_form() == form and m.dictionary_form() == form)


KANA_KINDS = frozenset(('名詞', '動詞', '形容詞', '形状詞', '副詞'))
KANA_FORM = re.compile(r'[ぁ-ゖー]+')


def kana_spellings(singles, single=False):
    d = _dictionary()
    kinds = {}
    for form in singles:
        for m in d.lookup(form):
            if m.normalized_form() == form and m.dictionary_form() == form:
                pos = m.part_of_speech()
                if pos[0] in KANA_KINDS and pos[1] not in ('固有名詞', '数詞'):
                    kinds.setdefault(katakana_to_hiragana(m.reading_form()), set()).add(pos[0])
    out = set()
    for reading, known_kinds in kinds.items():
        if (len(reading) < 2 and not single) or not KANA_FORM.fullmatch(reading) or reading in singles or is_skipped(reading):
            continue
        own = {m.part_of_speech()[0] for m in d.lookup(reading)
               if m.normalized_form() == reading and katakana_to_hiragana(m.reading_form()) == reading}
        if own & known_kinds:
            out.add(reading)
    return frozenset(out)


def _common_start(a, b):
    n = 0
    for x, y in zip(a, b):
        if x != y:
            break
        n += 1
    return n


@lru_cache(maxsize=200_000)
def kana_reading(surface, form):
    found = {fold(m.dictionary_form()) for m in _dictionary().lookup(surface) if m.normalized_form() == form}
    got = found & readings_of(form)
    if not got and found:
        best = sorted(((_common_start(r, fold(surface)), r) for r in readings_of(form)), reverse=True)
        if best and best[0][0] and (len(best) == 1 or best[1][0] < best[0][0]):
            got = {best[0][1]}
    return got.pop() if len(got) == 1 else None


def typed_reading(query, target):
    q = query.strip()
    if len(target) != 1 or not KANA.fullmatch(q) or len(readings_of(target[0])) < 2:
        return None
    from aobana.search.furigana import tagger
    with tagger() as (tok, mode):
        got = {fold(m.dictionary_form()) for m in tok.tokenize(q, mode) if m.normalized_form() == target[0]}
    got &= readings_of(target[0])
    return got.pop() if len(got) == 1 else None


def typed_kana(query, target):
    q = query.strip()
    if len(target) != 1 or not KANA_FORM.fullmatch(q):
        return None
    if q in _word_forms(q):
        return q
    from aobana.search.furigana import tagger
    with tagger() as (tok, mode):
        words = [m for m in tok.tokenize(q, mode) if not m.surface().isspace()]
    kana = katakana_to_hiragana(words[0].dictionary_form()) if words and words[0].normalized_form() == target[0] else q
    return kana if len(kana) > 1 and KANA_FORM.fullmatch(kana) else None


@lru_cache(maxsize=200_000)
def _said(form, kana):
    kinds = {m.part_of_speech()[0] for m in _dictionary().lookup(form)
             if m.normalized_form() == form and m.dictionary_form() == form
             and katakana_to_hiragana(m.reading_form()) == kana
             and m.part_of_speech()[0] in KANA_KINDS and m.part_of_speech()[1] not in ('固有名詞', '数詞')}
    if not kinds:
        return None
    return kana[:-1] if kinds & {'動詞', '形容詞'} else kana


@lru_cache(maxsize=32)
def _not_said(form, kana):
    return {form}


def same_kana(tokens, readings, target, kana):
    never = _not_said(target[0], kana)
    if never.issuperset(tokens):
        return ()
    found = {}
    for tok in tokens:
        if tok not in never and tok not in found:
            start = _said(tok, kana)
            if start is None:
                never.add(tok)
            else:
                found[tok] = start
    if not found:
        return ()
    rs = _aligned(tokens, readings)
    if rs is None:
        every = [katakana_to_hiragana(r) for r in (readings or '').split()]
        return tuple((f,) for f, start in found.items() if any(r.startswith(start) for r in every))
    return tuple((f,) for f, start in found.items()
                 if any(tok == f and katakana_to_hiragana(rs[i]).startswith(start) for i, tok in enumerate(tokens)))


def classify_kana(tokens, target, others, vocab, target_known, typed=None, readings='', clean_text='', stop_at=None):
    best = None
    for one in ((target,) if target[0] in tokens else ()) + tuple(others):
        own = one == target
        known = target_known if own else vocab.knows(one)
        got = classify(tokens, one, vocab, known, typed if own else None, readings, clean_text,
                       stop_at=None if stop_at is None else 1 if known else 0)
        if got[0]:
            return got, one
        if best is None or (best[0][3] and not got[3]):
            best = got, one
    return best


def _aligned(tokens, readings):
    rs = (readings or '').split()
    if len(rs) == len(tokens):
        out = rs
    else:
        out, j = [], 0
        for i, tok in enumerate(tokens):
            while (j < len(rs) and rs[j] == SPACE_READING and len(rs) - j > len(tokens) - i
                   and LETTER_OR_DIGIT.search(tok)):
                j += 1
            if j >= len(rs):
                return None
            out.append(rs[j])
            j += 1
        if j != len(rs):
            return None
    if any(r == SPACE_READING and LETTER_OR_DIGIT.search(tok) for tok, r in zip(tokens, out)):
        return None
    return out


@lru_cache(maxsize=1024)
def _first_kanji(form):
    got = re.search(r'[㐀-鿿豈-﫿\U00020000-\U0003347F々]', form)
    return got.group() if got else ''


def other_reading(tokens, readings, clean_text, form, typed):
    if form not in tokens:
        return False
    where = [i for i, tok in enumerate(tokens) if tok == form]
    kanji = _first_kanji(form)
    if kanji and clean_text.count(kanji) >= len(where):
        return False
    if clean_text.count(typed) >= len(where):
        return False
    rs = _aligned(tokens, readings)
    if rs is None:
        return False
    text = katakana_to_hiragana(clean_text)
    pieces = collections.Counter(katakana_to_hiragana(rs[i]) for i in where)
    for r, n in pieces.items():
        if text.count(r) < n or kana_reading(r, form) in (None, typed):
            return False
    return True


GRAMMAR, KNOWN, UNKNOWN = 0, 1, 2


class Vocabulary:

    __slots__ = ('singles', 'phrases', 'fingerprint', 'entries', 'kind', 'longest', 'parts', 'part_forms',
                 'kana', 'kana_mode')

    def __init__(self, singles, phrases, fingerprint, entries, kana=0, kana_mode=None):
        # `kana`: how many of `singles` are kana spellings the switch added (kana_spellings)
        self.kana = kana
        self.kana_mode = tuple(kana_mode) if kana_mode is not None else None
        self.singles = frozenset(singles)
        self.phrases = {}
        for seq in phrases:
            self.phrases.setdefault(seq[0], []).append(tuple(seq))
        self.longest = max((len(p) for ps in self.phrases.values() for p in ps), default=1)
        self.parts = {}
        for ps in self.phrases.values():
            for p in ps:
                for off, f in enumerate(p):
                    self.parts.setdefault(f, []).append((p, off))
        self.part_forms = frozenset(self.parts)
        self.fingerprint = fingerprint
        self.entries = entries
        self.kind = {}

    def kind_of(self, form):
        k = GRAMMAR if is_skipped(form) else KNOWN if form in self.singles else UNKNOWN
        if len(self.kind) < 500_000:
            self.kind[form] = k
        return k

    def knows(self, unit):
        unit = tuple(unit)
        if len(unit) == 1 and is_grammar(unit[0]) and any(f in self.singles for f in _word_forms(unit[0])):
            return True
        return (len(unit) == 1 and unit[0] in self.singles) or unit in self.phrases.get(unit[0], ())

    def to_json(self):
        out = {'policy': POLICY, 'fingerprint': self.fingerprint, 'entries': self.entries,
               'kana': self.kana, 'singles': sorted(self.singles),
               'phrases': sorted(p for ps in self.phrases.values() for p in ps)}
        if self.kana_mode is not None:
            out['kana_mode'] = list(self.kana_mode)
        return out


def compile_vocabulary(entries):
    units = set()
    for expression, reading in entries:
        seq = entry_units(expression, reading) if expression else ()
        if seq and any(not is_grammar(u) for u in seq):
            units.add(seq)
    singles = {s[0] for s in units if len(s) == 1}
    phrases = sorted(s for s in units if len(s) > 1)
    digest = hashlib.sha256(json.dumps([POLICY, sorted(units)], ensure_ascii=False).encode('utf-8'))
    return Vocabulary(singles, phrases, digest.hexdigest()[:16], len(units))


_GROUP = re.compile(r'[\uff08(]([^\uff08()\uff09]*)[\uff09)]')
_OPEN = frozenset('\uff08(')
_CLOSE = frozenset('\uff09)')
_SENTENCE_MARK = re.compile(r'[\u3002\u3001\uff01\uff1f!?\u2026\u2025\u300c\u300d\u300e\u300f]')


def _tag_opens(text):
    if not text or not _GROUP.search(text):
        return set()
    depth, outside = 0, []
    for ch in text:
        if ch in _OPEN:
            depth += 1
        elif ch in _CLOSE:
            depth = max(0, depth - 1)
        elif depth != 1:
            outside.append(ch)
    if not LETTER_OR_DIGIT.search(''.join(outside)):
        return set()
    tags = set()
    for m in _GROUP.finditer(text):
        a, b, inner = m.start(), m.end(), m.group(1)
        if not inner.strip() or _SENTENCE_MARK.search(inner):
            continue
        if (a and text[a - 1] in _OPEN) or (b < len(text) and text[b] in _CLOSE):
            continue
        tags.add(sum(1 for ch in text[:a] if ch in _OPEN))
    return tags


def _without_tags(tokens, text):
    if '(' not in tokens:
        return tokens
    tags = _tag_opens(text)
    if not tags:
        return tokens
    if (tokens.count('(') != sum(1 for ch in text if ch in _OPEN)
            or tokens.count(')') != sum(1 for ch in text if ch in _CLOSE)):
        # The index left some brackets out (a tag mid-line) or joined one to the next sign
        # ()⟨): only a tag that starts the line still lines up, its `)` before any other `(`.
        if 0 in tags and tokens[0] == '(' and ')' in tokens:
            end = tokens.index(')')
            if '(' not in tokens[1:end]:
                return tokens[end + 1:]
        return tokens
    out, opened, skipping = [], 0, False
    for tok in tokens:
        if skipping:
            if tok == ')':
                skipping = False
            continue
        if tok == '(':
            if opened in tags:
                skipping = True
                opened += 1
                continue
            opened += 1
        out.append(tok)
    return tuple(out)


def _without_ruby_extras(tokens, line, regex):
    from aobana.utils import fold_compat, ruby_index_bases
    matches = [m for m in regex.finditer(fold_compat(line)) if len(m.group(3).strip()) >= 2]
    if not matches:
        return tokens
    readings = [re.sub(r'[ \u3000]', '', m.group(3)).replace('\uff65', '\u30fb') for m in matches]
    n = len(readings)
    start = next((p for p in range(len(tokens) - n, -1, -1) if list(tokens[p:p + n]) == readings), None)
    if start is None:
        return tokens
    head, tail = list(tokens[:start]), list(tokens[start + n:])
    for base in ruby_index_bases(matches, ' '.join(head)):
        if not tail or tail[0] != base:
            break
        tail.pop(0)
        for i in range(len(head)):
            joined, j = '', i
            while j < len(head) and len(joined) < len(base):
                joined += head[j]
                j += 1
            if joined == base and j - i > 1:
                head[i:j] = [base]
                break
    return tuple(head) + tuple(tail)


# The corpora whose index appends ruby (indexer, epub_indexer, manga_indexer), each with its own regex
def _ruby_regex(media):
    from aobana.utils import BOOK_RUBY_RE, RUBY_RE
    return {'subs': RUBY_RE, 'epub': BOOK_RUBY_RE, 'manga': BOOK_RUBY_RE}.get(media)


def row_units(base_forms, clean_text='', media='', line=None):
    shaped = _shape(media)
    if shaped == 'custom' and '\u2029' in (clean_text or ''):
        # The speaker tag goes on a gloss row too
        head = clean_text.split('\u2029', 1)[0]
        return _without_leading_tag(tokenize(head), head)
    tokens = tuple((base_forms or '').split())
    regex = _ruby_regex(media)
    if media == 'epub' and clean_text and ('(' in clean_text or '\uff08' in clean_text):
        # A book's drawn gloss 漢字（かな）: the indexer appended its reading and whole base last (epub_indexer.drawn_gloss_ruby)
        from aobana.indexing.epub_indexer import drawn_gloss_ruby
        drawn = drawn_gloss_ruby(clean_text)
        if drawn:
            tokens = _without_ruby_extras(tokens, drawn, regex)
    if regex is not None and isinstance(line, str) and ('(' in line or '\uff08' in line):
        tokens = _without_ruby_extras(tokens, line, regex)
    if media == 'subs':
        return _without_tags(tokens, clean_text or '')
    if shaped == 'custom':
        return _without_leading_tag(tokens, clean_text or '')
    return tokens


def _without_leading_tag(tokens, text):
    if not tokens or tokens[0] != '(' or ')' not in tokens or not text or text[0] not in _OPEN:
        return tokens
    end = tokens.index(')')
    if '(' in tokens[1:end] or end == len(tokens) - 1:
        return tokens
    return tokens[end + 1:]


def _hits(tokens, target):
    n = len(target)
    if n == 1:
        t = target[0]
        if t not in tokens:
            return ()
        return {i for i, tok in enumerate(tokens) if tok == t}
    return {i + j for i in range(len(tokens) - n + 1) if tuple(tokens[i:i + n]) == target for j in range(n)}


def _covered(tokens, vocab, wanted):
    out = set()
    phrases, longest, n = vocab.phrases, vocab.longest, len(tokens)
    tried = set()
    for p in wanted:
        if p in out:
            continue
        for i in range(max(0, p - longest + 1), p + 1):
            if i in tried:
                continue
            tried.add(i)
            for phrase in phrases.get(tokens[i], ()):
                end = i + len(phrase)
                if end <= n and tuple(tokens[i:end]) == phrase:
                    out.update(q for q in range(i, end) if q in wanted)
    return out


def _unknown_at(tokens, hit, vocab, stop_at=None):
    kind, kind_of = vocab.kind.get, vocab.kind_of
    unknown_at = {}
    others = set()
    for i, tok in enumerate(tokens):
        k = kind(tok)
        if k is None:
            k = kind_of(tok)
        if k == GRAMMAR or (hit and i in hit) or (tok in AFFIXES and is_affix_at(tokens, i)):
            continue
        others.add(tok)
        if k == UNKNOWN:
            unknown_at[i] = tok
            if stop_at is not None and not vocab.phrases and len(set(unknown_at.values())) > stop_at:
                return None
    if unknown_at and vocab.phrases:
        for i in _covered(tokens, vocab, unknown_at):
            del unknown_at[i]
    return unknown_at, others


class Marks(frozenset):
    places = {}


def unknown_forms(tokens, target, vocab):
    hit = _hits(tokens, target) if target else ()
    at = _unknown_at(tokens, hit, vocab)[0]
    marks = Marks(at.values())
    seen, taken = {}, {}
    for i, tok in enumerate(tokens):
        if tok in marks:
            k = seen[tok] = seen.get(tok, -1) + 1
            if i in at:
                taken.setdefault(tok, set()).add(k)
    marks.places = {f: (frozenset(ks), seen[f] + 1) for f, ks in taken.items() if len(ks) <= seen[f]}
    return marks


def analyze(tokens, target, vocab, stop_at=None, positional=False, target_known=None):
    if target_known is None:
        target_known = bool(target) and vocab.knows(target)
    if len(target) == 1 and not positional and AFFIXES.isdisjoint(tokens):
        forms = set(tokens)
        t = target[0]
        found = t in forms
        forms.discard(t)
        new = forms - _SEEN
        extra = _learn_forms(new) if new else None
        content = forms - _GRAMMAR - extra if extra else forms - _GRAMMAR
        others = len(content)
        unknown_forms = content - vocab.singles
        parts = vocab.parts
        suspects = unknown_forms & vocab.part_forms if parts else ()
        unknown = len(unknown_forms) - len(suspects)
        if stop_at is not None and unknown > stop_at:
            return False, 0, 0
        if suspects:
            present = forms | {t} if found else forms
            for tok in suspects:
                near = [(p, off) for p, off in parts[tok] if present.issuperset(p)]
                if not near or any(not any(0 <= i - off and tuple(tokens[i - off:i - off + len(p)]) == p
                                           for p, off in near)
                                   for i, x in enumerate(tokens) if x == tok):
                    unknown += 1
            if stop_at is not None and unknown > stop_at:
                return False, 0, 0
        total = others + found
        if target_known:
            return found and unknown == 1, total - unknown, total
        return found and not unknown, total - unknown - found, total
    hit = _hits(tokens, target) if target else ()
    got = _unknown_at(tokens, hit, vocab, stop_at)
    if got is None:
        return False, 0, 0
    unknown_at, others = got
    unknown = len(set(unknown_at.values()))
    if stop_at is not None and unknown > stop_at:
        return False, 0, 0
    found = bool(hit)
    total = len(others) + found
    if target_known:
        return found and unknown == 1, total - unknown, total
    return found and not unknown, total - unknown - found, total


def classify(tokens, target, vocab, target_known, typed=None, readings='', clean_text='', stop_at=None):
    if typed and other_reading(tokens, readings, clean_text or '', target[0], typed):
        if stop_at is not None:
            return False, 0, 0, True
        return analyze(tokens, (), vocab) + (True,)
    return analyze(tokens, target, vocab, stop_at=stop_at, target_known=target_known) + (False,)


# The level filters: exactly N unknown words in the sentence, the searched one among them
# when it is unknown; `none`: no word known but the searched one
LEVELS = {'lv0': 0, 'only': 1, 'lv2': 2, 'lv3': 3, 'none': None}


def level(tokens, target, vocab, target_known, typed=None, readings='', clean_text='', stop_at=None):
    if not target or (typed and other_reading(tokens, readings, clean_text or '', target[0], typed)):
        return None
    if not (target[0] in tokens if len(target) == 1 else _hits(tokens, target)):
        return None
    _, known, total = analyze(tokens, target, vocab, stop_at=stop_at, target_known=target_known)
    if not total:
        return None
    return total - known, known - 1 if target_known else known


def _pattern_targets(words, vocab):
    for word in words:
        word = list(word)
        while len(word) > 1 and is_grammar(word[-1]):
            word.pop()
        if not word or all(is_grammar(u) for u in word):
            continue
        target = tuple(word)
        yield target, vocab.knows(target)


def matches_level(mode, tokens, target, vocab, target_known, typed=None, readings='', clean_text=''):
    n = LEVELS[mode]
    if n is None:
        got = level(tokens, target, vocab, target_known, typed, readings, clean_text)
        return got is not None and got[1] == 0 and got[0] > (0 if target_known else 1)
    stop = n if target_known else n - 1
    if stop < 0:
        return False
    got = level(tokens, target, vocab, target_known, typed, readings, clean_text, stop_at=stop)
    return got is not None and got[0] == n


def analyze_line(tokens, vocab):
    _, known, total = analyze(tokens, (), vocab)
    return total - known == 1, known, total


def matches_level_line(mode, tokens, vocab):
    n = LEVELS[mode]
    _, known, total = analyze(tokens, (), vocab, stop_at=n)
    if not total:
        return False
    return known == 0 and total > 1 if n is None else total - known == n


def matches_level_words(mode, tokens, words, vocab, readings='', clean_text=''):
    return any(matches_level(mode, tokens, target, vocab, known, None, readings, clean_text)
               for target, known in _pattern_targets(words, vocab))


def row_unknown(tokens, target, vocab, typed=None, readings='', clean_text=''):
    if typed and target and other_reading(tokens, readings, clean_text or '', target[0], typed):
        target = ()
    return unknown_forms(tokens, target, vocab)


def row_unknown_words(tokens, words, vocab, readings='', clean_text=''):
    return row_unknown(tokens, _pattern_pick(tokens, words, vocab, readings, clean_text)[1], vocab)


def classify_words(tokens, words, vocab, readings='', clean_text='', only=False):
    return _pattern_pick(tokens, words, vocab, readings, clean_text, only)[0]


def _pattern_pick(tokens, words, vocab, readings='', clean_text='', only=False):
    best = None
    for target, known in _pattern_targets(words, vocab):
        got = classify(tokens, target, vocab, known, None, readings, clean_text,
                       stop_at=(1 if known else 0) if only else None)
        if got[0]:
            return got, target
        if best is None or (got[2] and (best[0][2] == 0 or got[1] / got[2] > best[0][1] / best[0][2])):
            best = got, target
    if only:
        return (False, 0, 0, False), ()
    return best if best is not None else (analyze(tokens, (), vocab) + (False,), ())


_LOCK = threading.Lock()
_LOADED = {}


def snapshot_path():
    from aobana import paths
    return os.path.join(paths.known_words_dir(), 'snapshot.json')


def save_snapshot(vocab):
    from aobana import paths
    path = snapshot_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + '.tmp'
    try:
        with open(tmp, 'w', encoding='utf-8', newline='\n') as fh:
            json.dump(vocab.to_json(), fh, ensure_ascii=False)
        paths.replace_file(tmp, path)
    except BaseException:
        paths.discard(tmp)
        raise
    with _LOCK:
        _LOADED.pop(path, None)


def drop_snapshot():
    path = snapshot_path()
    try:
        os.remove(path)
    except FileNotFoundError:
        pass
    with _LOCK:
        _LOADED.pop(path, None)


def _again():
    from aobana.search import known_words
    try:
        return known_words.rebuild() if known_words.sources() else None
    except OSError:
        return None


def current():
    from aobana import paths
    want_kana = (paths.known_kana(), paths.known_kana_single())
    path = snapshot_path()
    try:
        mtime = os.stat(path).st_mtime_ns
    except FileNotFoundError:
        return _again()
    except OSError:
        return None
    with _LOCK:
        got = _LOADED.get(path)
        if got and got[0] == mtime and got[1].kana_mode == want_kana:
            return got[1]
    try:
        text = paths.read_text(path, encoding='utf-8')
        data = json.loads(text or 'null')
        if not isinstance(data, dict) or data.get('policy') != POLICY:
            return _again()
        km = data.get('kana_mode')
        km_tuple = tuple(km) if isinstance(km, list) and len(km) == 2 else None
        if km_tuple != want_kana:
            # Compiled by 3.4, or with other kana switches: compiled again from the lists, none when
            # no list is left
            from aobana.search import known_words
            return known_words.rebuild()
        vocab = Vocabulary(data['singles'], data['phrases'], data['fingerprint'], data['entries'],
                           data.get('kana', 0), km_tuple)
    except OSError:
        return None
    except (ValueError, KeyError, TypeError):
        return _again()
    if not vocab.entries:
        return None
    with _LOCK:
        _LOADED[path] = (mtime, vocab)
    return vocab


class StaleVocabulary(Exception):
    pass


def resolve(learn):
    if not learn:
        return None
    mode, _, fp = learn.partition(':')
    vocab = current()
    if vocab is None or vocab.fingerprint != fp:
        raise StaleVocabulary(learn)
    return mode, vocab


def learn_token(mode):
    if mode != 'first' and mode not in LEVELS:
        return ''
    vocab = current()
    return f'{mode}:{vocab.fingerprint}' if vocab is not None else None
