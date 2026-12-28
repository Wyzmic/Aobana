
import bisect
import contextlib
import functools
import os
import queue
import re
import sqlite3
import threading

from aobana.utils import (
    ALPHA_CHARS, BOOK_KANA_RUBY_RE, BOOK_RUBY_RE, DISPLAY_NONWORD_RE, DISPLAY_PUNCT_RE, GLOSS_KANA_ONE_SCRIPT_RE, GlossRuby, KANJI_CHARS,
    RUBY_RE, SPACED_RUBY_PREV_RE, SubsGlossRuby, build_ruby_lexicon, fold_compat, has_ruby_lexicon, katakana_to_hiragana,
    load_kanji_readings, load_ruby_decisions, load_ruby_merges, load_ruby_trims, ruby_merge_key, ruby_reading, ruby_table,
    read_only_uri, sic_ruby, spaced_ruby_tail, split_spaced_ruby, sudachi_pieces, work_folder,
)
from aobana.media import shape as _shape
from aobana import paths
from aobana.indexing.subtitle_ruby import dictionary_prefixes, normalize_subtitle_ruby
from aobana.indexing.ass_ruby import spelled


_TAGGER_POOL = queue.LifoQueue()
_TAGGER_LOCK = threading.Lock()
_TAGGER_MADE = [0]
_TAGGER_MAX = max(4, min(16, os.cpu_count() or 4))
_TAGGER_DICT = [None]
_TAGGER_HELD = threading.local()


def _take_tagger():
    try:
        return _TAGGER_POOL.get_nowait()
    except queue.Empty:
        pass
    with _TAGGER_LOCK:
        if _TAGGER_MADE[0] < _TAGGER_MAX:
            from sudachipy import tokenizer
            from aobana.utils import SudachiTokenizer
            if _TAGGER_DICT[0] is None:
                from aobana.utils import sudachi_dictionary
                _TAGGER_DICT[0] = sudachi_dictionary()
            _TAGGER_MADE[0] += 1
            return SudachiTokenizer(_TAGGER_DICT[0].create()), tokenizer.Tokenizer.SplitMode.A
    return _TAGGER_POOL.get()


@contextlib.contextmanager
def tagger():
    held = getattr(_TAGGER_HELD, 'pair', None)
    if held is not None:
        yield held
        return
    pair = _take_tagger()
    _TAGGER_HELD.pair = pair
    try:
        yield pair
    finally:
        _TAGGER_HELD.pair = None
        _TAGGER_POOL.put(pair)

_RUBY_LEXICON = None
_RUBY_LEXICON_LOCK = threading.Lock()
_LEXICON_GEN = [0]
_LEXICON_LOCAL = threading.local()
_LEXICON_OPEN = {}
_LEXICON_OPEN_LOCK = threading.Lock()
_LEXICON_MEMO_MAX = 50_000
_LEXICON_MEMO = {}
_DB_PATHS = (('subs', paths.subs_db, 'subtitles'), ('epub', paths.epub_db, 'epubs'),
             ('manga', paths.manga_db, 'manga'), ('custom', paths.custom_db, 'custom'))
_BUILD_ABORT = None
_BUILD_ABORT_STEPS = 10000


def set_build_abort(check):
    global _BUILD_ABORT
    _BUILD_ABORT = check


def work_key(media: str, file: str) -> tuple:
    if _shape(media) == 'custom':
        from aobana.search.result_cache import _result_folder
        return (media, _result_folder(media, file))
    return (media, work_folder(file))


def get_ruby_lexicon():
    global _RUBY_LEXICON
    lexicon = _RUBY_LEXICON
    if lexicon is not None:
        return lexicon
    with _RUBY_LEXICON_LOCK:
        if _RUBY_LEXICON is not None:
            return _RUBY_LEXICON
        gen = _LEXICON_GEN[0]
        rows = []
        for media, db_path, table in _DB_PATHS:
            path = db_path()
            if not paths.is_database(path):
                continue
            conn = sqlite3.connect(read_only_uri(path), uri=True)
            check = _BUILD_ABORT
            if check is not None:
                conn.set_progress_handler(lambda: 1 if check() else 0, _BUILD_ABORT_STEPS)
            try:
                rows += [(work_key(media, f), line) for f, line in conn.execute(
                    f"SELECT file, line FROM {table} WHERE instr(line, ?) > 0", ('(',))]
            finally:
                conn.close()
        lexicon = build_ruby_lexicon(rows)
        if gen == _LEXICON_GEN[0]:
            _RUBY_LEXICON = lexicon
        return lexicon


def _lexicon_usable(conn):
    if has_ruby_lexicon(conn):
        return True, True
    try:
        if conn.execute("SELECT 1 FROM meta WHERE k = 'ruby_lexicon_version'").fetchone() is None:
            return False, False
        columns = {row[1] for row in conn.execute("PRAGMA table_info(ruby_lexicon)")}
    except sqlite3.Error:
        return False, False
    return {'base', 'folder', 'reading'} <= columns, 'alone' in columns


def _lexicon_tables():
    local = _LEXICON_LOCAL
    if getattr(local, 'gen', None) != _LEXICON_GEN[0]:
        for conn in (getattr(local, 'conns', None) or {}).values():
            conn.close()
        conns, complete, alone = {}, True, {}
        for media, db_path, _ in _DB_PATHS:
            # Each request draws on a thread of its own, so this is asked by every one of them
            conn = paths.open_database(db_path(), check_same_thread=False)
            if conn is None:
                continue
            conns[media] = conn
            with paths.one_read(conn):
                usable, alone[media] = _lexicon_usable(conn)
            complete = complete and usable
        local.conns, local.complete, local.gen = conns, complete, _LEXICON_GEN[0]
        local.alone = alone
        thread = threading.current_thread()
        with _LEXICON_OPEN_LOCK:
            _LEXICON_OPEN[thread] = conns
    return local.conns if local.complete else None


def _close_ended_lexicon_tables():
    with _LEXICON_OPEN_LOCK:
        ended = [thread for thread in _LEXICON_OPEN if not thread.is_alive()]
        closing = [_LEXICON_OPEN.pop(thread) for thread in ended]
    for conns in closing:
        for conn in conns.values():
            conn.close()


def release_thread_resources():
    local = _LEXICON_LOCAL
    conns = getattr(local, 'conns', None)
    local.conns, local.complete, local.gen = None, False, None
    with _LEXICON_OPEN_LOCK:
        _LEXICON_OPEN.pop(threading.current_thread(), None)
    for conn in (conns or {}).values():
        try:
            conn.close()
        except Exception:
            pass
    _close_ended_lexicon_tables()


def forget_lexicon_memo():
    _LEXICON_MEMO.clear()


def drop_lexicon(close_live=False):
    global _RUBY_LEXICON
    _LEXICON_GEN[0] += 1
    _RUBY_LEXICON = None
    _LEXICON_MEMO.clear()
    if not close_live:
        _close_ended_lexicon_tables()
        return
    with _LEXICON_OPEN_LOCK:
        closing = list(_LEXICON_OPEN.values())
        _LEXICON_OPEN.clear()
    for conns in closing:
        for conn in conns.values():
            try:
                conn.close()
            except Exception:
                pass


def warm_ruby_lexicon():
    from aobana.search import foreground
    give_way = foreground.patient()
    try:
        give_way()
        with tagger():
            pass
        give_way()
        load_kanji_readings()
        give_way()
        if _lexicon_tables() is None:
            get_ruby_lexicon()
    finally:
        release_thread_resources()


def _lexicon_lookup(conns, media, folder, word):
    memo = _LEXICON_MEMO
    key = (_LEXICON_LOCAL.gen, media, folder, word)
    got = memo.get(key)
    if got is None:
        if len(memo) > _LEXICON_MEMO_MAX:
            memo.clear()
        own = set()
        if media in conns:
            own = {r for (r,) in conns[media].execute(
                "SELECT DISTINCT reading FROM ruby_lexicon WHERE base = ? AND folder = ?", (word, folder))}
        # A sic mark (ママ over 勤) lends no reading to the word (utils.sic_ruby)
        own = {r for r in own if not sic_ruby(word, r)}
        got = memo[key] = (own, _lexicon_anywhere(conns, word))
    return got


def _lexicon_anywhere(conns, word):
    key = (_LEXICON_LOCAL.gen, 'anywhere', word)
    got = _LEXICON_MEMO.get(key)
    if got is None:
        got = _LEXICON_MEMO[key] = {r for conn in conns.values() for (r,) in conn.execute(
            "SELECT DISTINCT reading FROM ruby_lexicon WHERE base = ?", (word,)) if not sic_ruby(word, r)}
    return got


def lexicon_works(conns, media, word):
    key = (_LEXICON_LOCAL.gen, 'works', media, word)
    got = _LEXICON_MEMO.get(key)
    if got is None:
        if len(_LEXICON_MEMO) > _LEXICON_MEMO_MAX:
            _LEXICON_MEMO.clear()
        got = {}
        # A table from before `alone` (_lexicon_usable): every ruby of the work counts
        alone = "MAX(alone)" if getattr(_LEXICON_LOCAL, 'alone', {}).get(media, True) else "1"
        for folder, reading, by_itself in conns[media].execute(
                f"SELECT folder, reading, {alone} FROM ruby_lexicon WHERE base = ? GROUP BY folder, reading",
                (word,)) if media in conns else ():
            if not sic_ruby(word, reading):
                every, single = got.setdefault(folder, (set(), set()))
                every.add(reading)
                if by_itself:
                    single.add(reading)
        _LEXICON_MEMO[key] = got
    return got


_SUDACHI_READINGS = {}
_SUDACHI_READINGS_MAX = 50_000

def _sudachi_reading(word: str) -> str:
    # Read once and returned from a local: another thread may empty the cache at its cap meanwhile
    reading = _SUDACHI_READINGS.get(word)
    if reading is None:
        if len(_SUDACHI_READINGS) >= _SUDACHI_READINGS_MAX:
            _SUDACHI_READINGS.clear()
        from sudachipy import tokenizer
        with tagger() as (tokenizer_obj, _):
            toks = tokenizer_obj.tokenize(word, tokenizer.Tokenizer.SplitMode.C)
        reading = _SUDACHI_READINGS[word] = katakana_to_hiragana("".join(t.reading_form() for t in toks))
    return reading


def ruby_evidence(work):
    conns = _lexicon_tables()
    if conns is None:
        by_work, corpus, _ = get_ruby_lexicon()

        def readings(word):
            return ({r for r in by_work.get((work, word), ()) if not sic_ruby(word, r)},
                    {r for r in corpus.get(word, ()) if not sic_ruby(word, r)})
    else:
        media, folder = work if work else (None, None)

        def readings(word):
            return _lexicon_lookup(conns, media, folder, word)

    def evidence(word):
        own, anywhere = readings(word)
        for r in sorted(own):
            yield r, 0
        for r in sorted(anywhere - own):
            yield r, 1
        s = _sudachi_reading(word)
        if s and s != word:
            yield s, 2
    return evidence


RUBY_TABLES_PATH = paths.RUBY_TABLES_PATH

_RUBY_DECISIONS = None


def ruby_decisions() -> dict:
    global _RUBY_DECISIONS
    if _RUBY_DECISIONS is None:
        _RUBY_DECISIONS = {**load_ruby_decisions(RUBY_TABLES_PATH, 'gloss_names'),
                           **load_ruby_decisions(RUBY_TABLES_PATH, 'ruby_decisions')}
    return _RUBY_DECISIONS

def spaced_ruby_split(prev, base, furi, work):
    decided = ruby_decisions()
    key = (prev, base, furi)
    if key in decided:
        return decided[key]
    return split_spaced_ruby(prev, base, furi, ruby_evidence(work))


def spaced_ruby_bare(prev, base, furi, split, work):
    if (prev, base, furi) in ruby_decisions():
        return 0
    return spaced_ruby_tail(prev, split[0], ruby_evidence(work))


def iter_spaced_ruby_candidates():
    for media, db_path, table in _DB_PATHS:
        path = db_path()
        if not paths.is_database(path):
            continue
        conn = sqlite3.connect(read_only_uri(path), uri=True)
        try:
            rows = conn.execute(f"SELECT rowid, file, line FROM {table} WHERE instr(line, ?) > 0 OR instr(line, ?) > 0",
                                ('(', '（' if media == 'epub' else '(')).fetchall()
        finally:
            conn.close()
        for rowid, f, line in rows:
            work, last = work_key(media, f), 0
            for m in display_ruby_re(media).finditer(line):
                gap, last = line[last:m.start()], m.end()
                pm = None if m.group(1) else SPACED_RUBY_PREV_RE.search(gap)
                if pm:
                    prev, base, furi = pm.group(1), m.group(2), ruby_reading(m)
                    yield (media, rowid, work, prev, base, furi, spaced_ruby_split(prev, base, furi, work))

HTML_ESCAPE_MAP = {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#x27;'}

_DISPLAY_PUNCT_RE = DISPLAY_PUNCT_RE
_DISPLAY_NONWORD_RE = DISPLAY_NONWORD_RE

def calculate_display_length(line: str, media: str = 'subs') -> int:
    if not line: return 0
    if media == 'subs':
        line = normalize_subtitle_ruby(line, lookup=_sudachi_reading, prefixes=_native_prefixes)
    ruby = _BOOK_LENGTH_RUBY if media == 'epub' else display_ruby_re(media)
    processed = line if _shape(media) in ('custom', 'audio') else ruby.sub(r'\1\2', line)
    processed = _DISPLAY_PUNCT_RE.sub('', processed)
    processed = _DISPLAY_NONWORD_RE.sub('', processed)
    return len(processed)


@functools.lru_cache(maxsize=4096)
def _native_prefixes(base, tail):
    with tagger() as (tok, mode):
        return dictionary_prefixes(base, tail, lambda text: tok.tokenize(text, mode))

def detect_script(query):
    has_kanji = bool(re.search(rf'[{KANJI_CHARS}]', query))
    has_hiragana = bool(re.search(r'[\u3040-\u309F]', query))
    has_katakana = bool(re.search(r'[\u30A0-\u30FF]', query))
    
    if has_kanji: return 'kanji'
    if has_katakana and not has_hiragana: return 'katakana'
    if has_hiragana: return 'hiragana'
    return 'romaji'

@functools.lru_cache(maxsize=256)
def bound_auxiliary(q):
    if detect_script(q) != 'hiragana':
        return None
    with tagger() as (tokenizer_obj, mode):
        toks = list(tokenizer_obj.tokenize(q, mode))
    if len(toks) != 1 or toks[0].part_of_speech()[0] != '助動詞':
        return None
    kana = toks[0].reading_form()
    return toks[0].normalized_form(), katakana_to_hiragana(kana) if kana else q

RUN_ANCHOR_POS = ('動詞', '形容詞', '形状詞')

RUN_ANCHOR_NOUN_POS2 = '形状詞可能'

RUN_TAIL_POS = ('助動詞', '助詞', '接尾辞')

RUN_TAIL_KEIJOUSHI_POS1 = '助動詞語幹'


TAIL_PARTICLE_WHITELIST = frozenset({'て', 'で', 'ば', 'たり', 'だり',
                                     'ちゃ', 'ながら', 'つつ', 'たって'})

TAIL_REF_POS = ('動詞', '形容詞', '助動詞', '形状詞', '接尾辞')

TAIL_NA_DROP_KATSUYOU = '意志推量形'

TAIL_SUFFIX_NA_POS1 = '形状詞的'

PHONETIC_SKIP_POS = ('助詞', '助動詞', '補助記号', '空白')


def _merged_span(run: list) -> dict:
    return {'start': run[0]['start'], 'end': run[-1]['end'], 'furi': ''.join(sp['furi'] for sp in run),
            'parts': [p for sp in run for p in sp.get('parts', (sp,))]}


def merge_mono_ruby(clean_text: str, spans: list) -> list:
    if len(spans) < 2:
        return spans
    def one_word(a, b):
        base = clean_text[spans[a]['start']:spans[b]['end']]
        furi = ''.join(sp['furi'] for sp in spans[a:b + 1])
        with tagger() as (tokenizer_obj, mode):
            toks = list(tokenizer_obj.tokenize(base, mode))
        return len(toks) == 1 and katakana_to_hiragana(toks[0].reading_form()) == katakana_to_hiragana(furi)

    out, i = [], 0
    while i < len(spans):
        j = i
        while j + 1 < len(spans) and spans[j + 1]['start'] == spans[j]['end']:
            j += 1
        k = next((k for k in range(j, i, -1) if one_word(i, k)), None)
        if k is None:
            out.append(spans[i])
            i += 1
        else:
            out.append(_merged_span(spans[i:k + 1]))
            i = k + 1
    return out


_RUBY_MERGES = None

def merge_dict_ruby(clean_text: str, spans: list) -> list:
    global _RUBY_MERGES
    if _RUBY_MERGES is None:
        _RUBY_MERGES = load_ruby_merges(RUBY_TABLES_PATH, 'ruby_dict_merge')
    if len(spans) < 2 or not _RUBY_MERGES:
        return spans

    def listed(a, b):
        base = clean_text[spans[a]['start']:spans[b]['end']]
        return (base, ruby_merge_key(''.join(sp['furi'] for sp in spans[a:b + 1]))) in _RUBY_MERGES

    out, i = [], 0
    while i < len(spans):
        j = i
        while j + 1 < len(spans) and spans[j + 1]['start'] == spans[j]['end']:
            j += 1
        k = next((k for k in range(j, i, -1) if listed(i, k)), None)
        if k is None:
            out.append(spans[i])
            i += 1
        else:
            out.append(_merged_span(spans[i:k + 1]))
            i = k + 1
    return out


_RUBY_KANA_BASES = None

def kana_base_prefix(gap: str, base: str, furi: str) -> str:
    global _RUBY_KANA_BASES
    bases = _RUBY_KANA_BASES
    if bases is None:
        bases = {}
        for whole, key in load_ruby_merges(RUBY_TABLES_PATH, 'ruby_kana_base'):
            bases.setdefault(key, []).append(whole)
        for wholes in bases.values():
            wholes.sort(key=len, reverse=True)
        _RUBY_KANA_BASES = bases
    for whole in bases.get(ruby_merge_key(furi), ()):
        if len(whole) > len(base) and whole.endswith(base) and gap.endswith(whole[:-len(base)]):
            return whole[:-len(base)]
    return ''


_RUBY_WHOLE = None
_RUBY_TRIMS = None
_JUKUJIKUN = None


def list_cut(base: str, furi: str):
    from aobana.search import reading
    global _JUKUJIKUN
    key = reading.fold(furi)
    starts = []
    for i in range(len(base)):
        splits = reading._splits(base[i:], key)
        if splits is None:
            return None
        if splits:
            starts.append(i)
    if len(starts) != 1:
        return None
    cut = starts[0]
    if _JUKUJIKUN is None:
        whole = {}
        for word, said in load_ruby_merges(RUBY_TABLES_PATH, 'jukujikun'):
            whole.setdefault(word, set()).add(said)
        _JUKUJIKUN = whole
    for i in range(cut):
        for j in range(cut + 1, len(base) + 1):
            if any(said in key for said in _JUKUJIKUN.get(base[i:j], ())):
                return None
    word = _word_read_over(base, cut, key)
    if word is not None:
        return word
    return cut if list_cut_holds(base, furi, cut) else None


def _word_read_over(base: str, cut: int, key: str):
    from aobana.search import reading
    from sudachipy import tokenizer
    with tagger() as (tokenizer_obj, _):
        toks = tokenizer_obj.tokenize(base, tokenizer.Tokenizer.SplitMode.C)
    for t in toks:
        if (t.begin() < cut < t.end() and not t.is_oov()
                and reading.fold(katakana_to_hiragana(t.reading_form())) == key):
            return t.begin()
    return None

def katakana_tail_attested(tail: str, furi: str, work) -> bool:
    if spelled(tail, furi) or re.fullmatch(r'[0-9０-９]+', tail):
        return True
    key = ruby_merge_key(furi)
    return any(rank < 2 and ruby_merge_key(r) == key for r, rank in ruby_evidence(work)(tail))


def ruby_base_trim(base: str, furi: str, work=None) -> int:
    global _RUBY_WHOLE, _RUBY_TRIMS
    if _RUBY_TRIMS is None:
        _RUBY_TRIMS = load_ruby_trims(RUBY_TABLES_PATH)
    key = (base, ruby_merge_key(furi))
    if key in _RUBY_TRIMS:
        return _RUBY_TRIMS[key]
    if _RUBY_WHOLE is None:
        _RUBY_WHOLE = load_ruby_merges(RUBY_TABLES_PATH, 'ruby_whole')
    if key in _RUBY_WHOLE:
        return 0
    # A subtitle's reading: the kanji list's cut first, where it finds one start;
    # a katakana one only whole, as 白鳩(ハト) and 友達(ダチ) are drawn
    if work is not None and work[0] == 'subs':
        cut = list_cut(base, furi)
        if cut == 0 or (cut is not None and detect_script(furi) != 'katakana'):
            return cut
    hfuri = katakana_to_hiragana(furi)
    with tagger() as (tokenizer_obj, mode):
        tokens = list(tokenizer_obj.tokenize(base, mode))
    if len(tokens) > 1:
        tail_reading = ""
        tail_len = 0
        for token in reversed(tokens):
            kana = token.reading_form()
            tail_reading = (katakana_to_hiragana(kana) if kana else token.surface()) + tail_reading
            tail_len += len(token.surface())
            if tail_reading == hfuri:
                return len(base) - tail_len

        last = tokens[-1].surface()
        if len(last) < len(base) and len(furi) <= max(3, len(last) * 3):
            head = katakana_to_hiragana("".join(t.reading_form() or t.surface() for t in tokens[:-1]))
            if not (head and len(hfuri) > len(head) and hfuri.startswith(head)):
                tail = katakana_to_hiragana(tokens[-1].reading_form() or last)
                if len(hfuri) > len(tail) and hfuri.endswith(tail):
                    tail_len, first_long = len(last), None
                    for token in reversed(tokens[:-1]):
                        tail = katakana_to_hiragana(token.reading_form() or token.surface()) + tail
                        tail_len += len(token.surface())
                        if len(tail) >= len(hfuri):
                            if tail[0] == hfuri[0]:
                                return len(base) - tail_len
                            first_long = first_long or tail_len
                    return len(base) - (first_long or tail_len)
                if work is None or detect_script(furi) != 'katakana' or katakana_tail_attested(last, furi, work):
                    return len(base) - len(last)

    if len(base) > 1 and len(furi) == 1 and '一' <= base[-1] <= '鿿':
        return len(base) - 1

    if detect_script(furi) == 'katakana':
        prefix_match = re.match(r'^(歴代全|歴代|全|元|第[０-９0-9一二三四五六七八九十]+期)', base)
        if prefix_match and len(base) > len(prefix_match.group(1)):
            return len(prefix_match.group(1))
    return 0


def _sudachi_normalized_reading(word: str) -> str:
    with tagger() as (tokenizer_obj, mode):
        toks = tokenizer_obj.tokenize(word, mode)
    norm = "".join(t.normalized_form() for t in toks)
    return _sudachi_reading(norm) if norm != word else ""


def gloss_sudachi_evidence(base: str, gloss: str, okuri: str = ""):
    h = ruby_merge_key(gloss)
    cut = ruby_base_trim(base, gloss)
    spans = [base] + ([base[cut:]] if 0 < cut < len(base) else [])
    for s in spans:
        for k in range(len(okuri) + 1):
            written, reading = s + okuri[:k], h + okuri[:k]
            if (ruby_merge_key(_sudachi_reading(written)) == reading
                    or ruby_merge_key(_sudachi_normalized_reading(written)) == reading):
                return written
    return None


def gloss_kanji_list_cut(base: str, gloss: str):
    from aobana.search import reading
    key = ruby_merge_key(gloss)
    for cut in range(len(base)):
        splits = reading.split_tries(base[cut:], key)
        if splits and len(splits) == 1:
            break
    else:
        return None
    return cut if list_cut_holds(base, gloss, cut) else None


def list_cut_holds(base: str, gloss: str, cut: int) -> bool:
    from aobana.search import reading
    key = ruby_merge_key(gloss)
    if cut == 0 or re.search(r'[・ 　]', gloss):
        return True
    if re.fullmatch(r'[ァ-ヺ]', gloss) or (len(base) == 2 and any(
            len(r) >= 2 and key.startswith(r) for r in reading.kanji_readings(base[0]))):
        return False
    with tagger() as (tokenizer_obj, mode):
        tokens = list(tokenizer_obj.tokenize(base, mode))
    begins = [t.begin() for t in tokens]
    if cut in begins:
        return True
    inside = max(i for i, b in enumerate(begins) if b < cut)
    word = katakana_to_hiragana("".join(t.reading_form() for t in tokens[inside:]))
    return ruby_merge_key(word).endswith(key)


_GLOSS_RUBY = None
_GLOSS_DECIDED = None
_GLOSS_KANA_RE = GLOSS_KANA_ONE_SCRIPT_RE
_OKURI_RE = re.compile(r'[ぁ-ゖ]{1,4}')


@functools.lru_cache(maxsize=65536)
def gloss_span(base: str, gloss: str, okuri: str = ""):
    global _GLOSS_RUBY, _GLOSS_DECIDED
    if not _GLOSS_KANA_RE.fullmatch(gloss):
        return None
    if _GLOSS_RUBY is None:
        _GLOSS_RUBY = load_ruby_merges(RUBY_TABLES_PATH, 'gloss_ruby')
    if _GLOSS_DECIDED is None:
        _GLOSS_DECIDED = frozenset((b, r) for _, b, r in ruby_decisions())
    key, bare = ruby_merge_key(gloss), re.sub(r'[ 　]', '', gloss)
    cuts = [c for c in range(len(base))
            if (base[c:], key) in _GLOSS_RUBY or (base[c:], bare) in _GLOSS_DECIDED][:1]
    written = gloss_sudachi_evidence(base, gloss, okuri)
    if written:
        cuts += [next(c for c in range(len(base) + 1) if written.startswith(base[c:]))]
    cuts = [c for c in cuts if c < len(base)]
    cut = min(cuts) if cuts else gloss_kanji_list_cut(base, gloss)
    if cut and _one_word(base) and not ruby_merge_key(_sudachi_reading(base)).endswith(key):
        return 0
    return cut


def _one_word(text: str) -> bool:
    from sudachipy import tokenizer
    with tagger() as (tokenizer_obj, _):
        toks = tokenizer_obj.tokenize(text, tokenizer.Tokenizer.SplitMode.C)
    return len(toks) == 1 and not toks[0].is_oov()


def gloss_is_ruby(base: str, gloss: str, okuri: str = "") -> bool:
    return gloss_span(base, gloss, okuri) is not None


_NAME_GLUED_RE = re.compile(r'[ぁ-ゖァ-ヺー〓]')
_NAME_NUMBER_RE = re.compile(r'第|[〇一二三四五六七八九十百千万]+$')
_NAME_WORD_HEAD_RE = re.compile(rf'[{KANJI_CHARS}〆ヶぁ-ゖ]+$')
_NAME_KANJI_RUN_RE = re.compile(rf'[{KANJI_CHARS}〆ヶ]+')
_NAME_HIRAGANA_RE = re.compile(r'[ぁ-ゖー・]+')


def _name_word_pattern(word: str) -> str:
    return re.sub(r'(?:\(\.\+\))+', '(.+)', ''.join(
        '(.+)' if _NAME_KANJI_RUN_RE.match(c) else re.escape(c) for c in word))


def _name_word(name: str, run: int, key: str):
    head = _NAME_WORD_HEAD_RE.search(name[:run])
    if not head:
        return None
    for k in range(head.start(), run):
        if k > head.start() and not re.match(rf'[{KANJI_CHARS}]', name[k]):
            continue
        word = name[k:run] + _NAME_KANJI_RUN_RE.match(name, run).group(0)
        if re.fullmatch(_name_word_pattern(word), key):
            return k
    return None


def name_reading_fits(base: str, furi: str) -> bool:
    from aobana.search import reading
    key = reading.fold(furi)
    for families in (reading.SEARCH_MIN_FAMILIES, 1):
        splits = reading.split_tries(base, key, families)
        if splits != ():
            return True
    return False


@functools.lru_cache(maxsize=8192)
def name_ruby(name: str) -> tuple:
    from aobana.search import reading
    from aobana.utils import NAME_RUBY_RE
    out = []
    for m in NAME_RUBY_RE.finditer(name):
        base, furi = m.group(1), m.group(2) or m.group(3) or m.group(4)
        if _NAME_NUMBER_RE.match(base):
            continue
        if name_reading_fits(base, furi):
            out.append((m.start(), m.start(), m.start() + len(base), furi, m.end()))
            continue
        hiragana = bool(_NAME_HIRAGANA_RE.fullmatch(furi))
        if hiragana and m.start() and _NAME_GLUED_RE.match(name[m.start() - 1]):
            word = _name_word(name, m.start(), ruby_merge_key(furi))
            if word is not None:
                out.append((word, word, m.start() + len(base), furi, m.end()))
                continue
        cut = gloss_span(base, furi)
        if cut is None:
            key = ruby_merge_key(furi)
            if (not hiragana or len(key) < len(base)
                    or not any(r and key.startswith(r) for r in reading.kanji_readings(base[0]))
                    or not reading.dictionary_entries(furi)):
                continue
            cut = 0
        out.append((m.start(), m.start() + cut, m.start() + len(base), furi, m.end()))
    return tuple(out)


def name_filter_texts(name: str) -> tuple:
    drawn = name_ruby(name) if name and ('（' in name or '(' in name or '《' in name) else ()
    if not drawn:
        return (name,)
    bases, readings, at = [], [], 0
    for _, start, end, furi, close in drawn:
        bases.append(name[at:end])
        readings.append(name[at:start] + furi)
        at = close
    return (name, ''.join(bases) + name[at:], ''.join(readings) + name[at:])


def name_reading_pieces(names) -> dict:
    from aobana.utils import NAME_RUBY_RE
    out = {}
    for name in names:
        if not name or not ('（' in name or '(' in name or '《' in name):
            continue
        drawn = {close: (run, start, end, furi) for run, start, end, furi, close in name_ruby(name)}
        for m in NAME_RUBY_RE.finditer(name):
            hit = drawn.get(m.end())
            if hit:
                out[name[hit[0]:m.end()]] = [hit[1] - hit[0], hit[2] - hit[0], hit[3]]
            else:
                out.setdefault(m.group(0), 0)
    return out


def _gloss_okuri(m) -> str:
    after = _OKURI_RE.match(m.string, m.end())
    return after.group(0) if after else ""


def _accept_gloss(m) -> bool:
    return gloss_is_ruby(m.group(2), m.group(3), _gloss_okuri(m))


_BOOK_DISPLAY_RUBY = GlossRuby(_accept_gloss)
_BOOK_LENGTH_RUBY = GlossRuby(_accept_gloss, BOOK_KANA_RUBY_RE)
_SUBS_DRAWN_RUBY = SubsGlossRuby(_accept_gloss)


def drawn_ruby_re(media: str):
    return _SUBS_DRAWN_RUBY if media == 'subs' else display_ruby_re(media)


def display_ruby_re(media: str):
    if _shape(media) in ('custom', 'audio'):
        from aobana.utils import ruby_re_for
        return ruby_re_for(media)
    if media == 'epub':
        return _BOOK_DISPLAY_RUBY
    return BOOK_RUBY_RE if media == 'manga' else RUBY_RE


_TOKEN_PAREN_RE = re.compile(r'(?<=.)[（(]')
_PAREN_POS = ('補助記号', '括弧開', '*', '*', '*', '*')


def token_base(w):
    base = w['lemma'] if w['lemma'] else w['surface']
    return base.split('-')[0] if '-' in base else base


_READ_AFTER = None
_ONE_KANJI_RE = re.compile(rf'[{KANJI_CHARS}]')


def read_after() -> list:
    global _READ_AFTER
    if _READ_AFTER is None:
        _READ_AFTER = [tuple(cols) for _, cols in ruby_table(RUBY_TABLES_PATH, 'read_after')]
    return _READ_AFTER


def _correct(word: dict, reading: str) -> None:
    if word['reading'] != reading:
        word.setdefault('stored', word['reading'])
        word['reading'] = reading


def read_set_phrases(clean_text: str, words: list) -> None:
    starts = None
    for before, verb, guessed, said, word in read_after():
        phrase = before + verb[0]
        at = clean_text.find(phrase)
        while at != -1:
            starts = starts or {w['start']: w for w in words}
            first, last = starts.get(at), starts.get(at + len(before))
            # 一番気に入った starts a word there, 往生堂に入った does not
            named = (at and before[0] != '気' and not _ONE_KANJI_RE.match(before[1])
                     and _ONE_KANJI_RE.match(clean_text[at - 1]))
            if first and last and not named and last['lemma'] == verb and last['reading'].startswith(guessed):
                _correct(last, said + last['reading'][len(guessed):])
                if word != '-':
                    _correct(first, word)
            at = clean_text.find(phrase, at + 1)


_WORD_READINGS = None
_NUMERALS = '一二三四五六七八九十百千〇零0-9０-９'
_BEFORE_WORD_RE = re.compile(rf'[{KANJI_CHARS}〇零0-9０-９]')
_BEFORE_NUMBER_RE = re.compile(rf'[{_NUMERALS}第数]')
_NUMBER_RE = re.compile(rf'[{_NUMERALS}]')
_BEFORE_COUNTER_RE = re.compile(r'[ァ-ヺーA-Za-zＡ-Ｚａ-ｚ]')


def word_readings() -> dict:
    global _WORD_READINGS
    if _WORD_READINGS is None:
        table = {}
        for _, (words, guessed, said) in ruby_table(RUBY_TABLES_PATH, 'word_readings'):
            words, guessed, said = (tuple(c.split('|')) for c in (words, guessed, said))
            tail = re.search(r'[ぁ-ゖ]*$', words[-1]).group()
            if words[-1] == tail or not (guessed[-1].endswith(tail) and said[-1].endswith(tail)):
                tail = ''
            table.setdefault(words[0], []).append((words, guessed, said, tail))
        for rows in table.values():
            rows.sort(key=lambda row: -len(''.join(row[0])))
        _WORD_READINGS = table
    return _WORD_READINGS


# What a stored word cannot say (read_stored)
_UNSETTLED = object()


def _word_reading_at(clean_text: str, words: list, i: int, rows: list):
    after = words[i + 1]['surface'] if i + 1 < len(words) else None
    for tokens, guessed, said, tail in rows:
        # 一 begins 153 rows: most go by the word after it alone
        if len(tokens) > 1 and (after is None or not after.startswith(
                tokens[1][:-len(tail)] if tail and len(tokens) == 2 else tokens[1])):
            continue
        run = words[i:i + len(tokens)]
        if len(run) < len(tokens) or any(a['end'] != b['start'] for a, b in zip(run, run[1:])):
            continue
        if any(w['surface'] != t or w['reading'] != g for w, t, g in zip(run[:-1], tokens, guessed)):
            continue
        last, reading = run[-1], None
        if last['surface'] == tokens[-1] and last['reading'] == guessed[-1]:
            reading = said[-1]
        elif tail and 'dict_form' not in last:
            # A stored word has no part of speech: 深く may be 興味深い's
            if (last['surface'].startswith(tokens[-1][:-len(tail)])
                    and last['reading'].startswith(guessed[-1][:-len(tail)])):
                return _UNSETTLED
        elif tail and last['pos'] in ('動詞', '形容詞') and last['dict_form'] == tokens[-1]:
            stem = guessed[-1][:-len(tail)]
            if last['reading'].startswith(stem):
                reading = said[-1][:-len(tail)] + last['reading'][len(stem):]
        if reading is None:
            continue
        # 十二日, 二十年ごと, ５時には: a number's part, or the end of a longer word, is not the word
        before = clean_text[run[0]['start'] - 1:run[0]['start']]
        if _NUMBER_RE.match(tokens[0]):
            if _BEFORE_NUMBER_RE.match(before):
                continue
        elif tokens[0] != '何' and _ONE_KANJI_RE.match(tokens[0]) and _BEFORE_WORD_RE.match(before):
            continue
        # 仏 is ほとけ by itself; 仏独, 仏国土 are not
        elif len(tokens) == len(tokens[0]) == 1 and _JOINS_RE.match(clean_text[run[0]['end']:][:1]):
            continue
        # ピーク時には: じ, the end of the word before
        elif tokens[0] == '時' and _BEFORE_COUNTER_RE.match(before):
            continue
        return (*said[:-1], reading)
    return None


_TWO_READINGS = None
_JOINS_RE = re.compile(rf'[{KANJI_CHARS}ァ-ヺー]')


def two_readings() -> dict:
    global _TWO_READINGS
    if _TWO_READINGS is None:
        from aobana.search.kanji_forms import spellings
        table = {}
        for _, (word, guessed, also, stands, phrases, near) in ruby_table(RUBY_TABLES_PATH, 'two_readings'):
            stem = _KANJI_RUN_RE.match(word)[0]
            # 誤解を解: the word is the last 解; 脅かす脅: the first 脅
            not_in, near = _phrases(stem, phrases.split('|')), _near_words(stem, near)
            for spelled in (word, *spellings(word)):
                table.setdefault(spelled, []).append((guessed, also, stands, not_in, near))
        _TWO_READINGS = table
    return _TWO_READINGS


@functools.lru_cache(maxsize=None)
def _near_re(pattern: str):
    return re.compile(pattern)


def _phrases(stem: str, phrases: list) -> tuple:
    return tuple((0 if p.startswith(stem) else p.rindex(stem), p) for p in phrases if p != '-')


def _near_words(stem: str, near: str):
    if near == '-':
        return None
    particles, _, entries = near[1:].partition(':')
    with_kanji = [e for e in entries.split('|') if stem in e]
    # 手 is not the 手 of 相手
    nouns = [('(?<![一-龥々])' if near[0] == '+' and len(e) == 1 else '') + re.escape(e) for e in entries.split('|') if stem not in e]
    pattern = rf"(?:{'|'.join(nouns)})(?:{'|'.join(particles.split('・'))})[ぁ-んァ-ヺー々一-龥]{{0,5}}$" if nouns else r'(?!)'
    starts = _phrases(stem, [e[1:] for e in with_kanji if e.startswith('^')])
    return near[0] == '+', pattern, _phrases(stem, [e for e in with_kanji if not e.startswith('^')]), starts


_KANJI_RUN_RE = re.compile(rf'[{KANJI_CHARS}]+')
# The kana a five-row verb can have after its kanji: 抱く 抱か 抱き 抱い
_U_ROW = str.maketrans('えけげせてでねへべめれ', 'うくぐすつづぬふぶむる')
_FIVE_ROWS = {'く': 'かきくけこい', 'ぐ': 'がぎぐげごい', 'す': 'さしすせそ', 'る': 'らりるれろっ'}


def _kanji_reading(word: str, reading: str) -> str:
    return reading[:len(_KANJI_RUN_RE.match(word)[0]) - len(word)]


@functools.lru_cache(maxsize=1)
def _two_reading_kanji() -> frozenset:
    return frozenset(word[0] for word in two_readings())


def _second_form(word: dict, before, after, row: tuple):
    base, kanji = token_base(word), _KANJI_RUN_RE.match(word['surface'])
    guessed, also, stands, *_ = row
    if not kanji or word['pos'] not in ('動詞', '形容詞'):
        return None
    first = _kanji_reading(base, guessed)
    if word['reading'] != first + katakana_to_hiragana(word['surface'][kanji.end():]):
        return None
    # 降り注ぐ is only ふりそそぐ, 思い描く おもいえがく
    if before and word['pos'] == '動詞' and (before['pos'] == '動詞' or before['surface'] == '思い'):
        return None
    if stands == 'forms_alone' and after and (after['pos'] == '動詞' and _JOINS_RE.match(after['surface'])
                                              or after['pos'] == '助動詞' and after['surface'][:1] in ('れ', 'せ')):
        return None
    return _kanji_reading(base, also) + word['reading'][len(first):], word['start'] + kanji.end()


def _second_reading(clean_text: str, words: list, i: int):
    word = words[i]
    if word['surface'][:1] not in _two_reading_kanji():
        return None
    before = words[i - 1] if i and words[i - 1]['end'] == word['start'] else None
    after = words[i + 1] if i + 1 < len(words) and words[i + 1]['start'] == word['end'] else None
    for row in two_readings().get(word['surface']) or two_readings().get(token_base(word)) or ():
        guessed, also, stands, not_in, near = row
        if not_in and _in_phrase(clean_text, word['start'], not_in) or near and not _holds_near(clean_text, word['start'], near):
            continue
        if stands.startswith('forms'):
            second = _second_form(word, before, after, row)
            if second:
                return second
        elif guessed == word['reading'] and _stands(before, after, stands):
            return also, word['end']
    return None


def _in_phrase(clean_text: str, start: int, not_in: tuple) -> bool:
    before = ''.join(clean_text[max(0, start - 12):start].split())
    text = before + clean_text[start:start + 12]
    return any(text.startswith(phrase, len(before) - at) for at, phrase in not_in if at <= len(before))


def _holds_near(clean_text: str, start: int, near: tuple) -> bool:
    holds, nouns, phrases, starts = near
    before = ''.join(clean_text[max(0, start - 20):start].split())
    found = (_near_re(nouns).search(before) or phrases and _in_phrase(clean_text, start, phrases)
             or starts and (not before or not (before[-1].isalnum() or before[-1] in '々ー〆')) and _in_phrase(clean_text, start, starts))
    return bool(found) == holds


def _stands(before, after, stands: str) -> bool:
    # お家 is おうち
    if before and stands == 'alone' and before['surface'] not in 'お御' and (
            before['pos'] == '接頭辞' or _JOINS_RE.match(before['surface'][-1:])):
        return False
    return not (after and stands != '-' and (after['pos'] == '接尾辞' or stands == 'alone' and _JOINS_RE.match(after['surface'])))


def read_words(clean_text: str, words: list) -> None:
    table, i = word_readings(), 0
    while i < len(words):
        rows = table.get(words[i]['surface'])
        said = _word_reading_at(clean_text, words, i, rows) if rows else None
        for reading in said or ():
            first, _, also = reading.partition('/')
            _correct(words[i], first)
            if also:
                words[i]['also'] = also
            i += 1
        if not said:
            second = _second_reading(clean_text, words, i)
            if second:
                words[i].update(also=second[0], also_to=second[1])
            i += 1


@functools.lru_cache(maxsize=256)
def _corrected_re(kanji: frozenset):
    found = {before + verb[0] for before, verb, *_ in read_after() if kanji.intersection(before + verb)}
    for rows in word_readings().values():
        for tokens, _, _, tail in rows:
            word = ''.join(tokens)
            if kanji.intersection(word):
                found.add(word[:-len(tail)] if tail else word)
    return re.compile('|'.join(map(re.escape, sorted(found)))) if found else None


@functools.lru_cache(maxsize=256)
def _two_re(kanji: frozenset):
    # Only in a search for the whole word: 本＝ほん is not looked for in every 日本
    # 頬＝ほほ looks through the lines with 頰 too
    from aobana.search.kanji_forms import fold_table
    folded = frozenset(''.join(kanji).translate(fold_table()))
    two = sorted((word, rows[0][2]) for word, rows in two_readings().items()
                 if folded.issuperset(_ONE_KANJI_RE.findall(word.translate(fold_table()))))
    patterns = [re.escape(word) for word, stands in two if not stands.startswith('forms')]
    for word, stands in two:
        if stands.startswith('forms'):
            stem = _KANJI_RUN_RE.match(word)[0]
            # 避ける: 避け, and 避く, as in 避くる; 抱く: 抱 and a kana of its row
            patterns.append(word[:-2] + f'[{word[-2]}{word[-2].translate(_U_ROW)}]' if len(word) - len(stem) > 1 else f'{stem}[{_FIVE_ROWS[word[-1]]}]')
    return re.compile('|'.join(patterns)) if patterns else None


def holds_corrected(clean_text: str, kanji: frozenset) -> bool:
    pattern = _corrected_re(kanji)
    return pattern is not None and pattern.search(clean_text) is not None


def holds_two(clean_text: str, kanji: frozenset) -> bool:
    pattern = _two_re(kanji)
    return pattern is not None and pattern.search(clean_text) is not None


def holds_misread(clean_text: str, kanji: frozenset) -> bool:
    return holds_corrected(clean_text, kanji) or holds_two(clean_text, kanji)


@functools.lru_cache(maxsize=65536)
def _pos_of(surface: str) -> frozenset:
    with tagger():
        entries = _TAGGER_DICT[0].lookup(surface)
    return frozenset(m.part_of_speech()[0] for m in entries)


def _may_be(surface: str, pos: str) -> bool:
    known = _pos_of(surface)
    return not known or pos in known


@functools.lru_cache(maxsize=4096)
def may_be_stem(surface: str) -> bool:
    with tagger():
        entries = _TAGGER_DICT[0].lookup(surface)
    return not len(entries) or any(m.part_of_speech()[5].startswith('語幹') for m in entries)


def _stored_second(clean_text: str, words: list, i: int):
    word = words[i]
    if word['surface'][:1] not in _two_reading_kanji():
        return None
    before = words[i - 1]['surface'].strip() if i else ''
    after = words[i + 1]['surface'].strip() if i + 1 < len(words) else ''
    for guessed, also, stands, not_in, near in (two_readings().get(word['surface'])
                                                or two_readings().get(token_base(word)) or ()):
        if not_in and _in_phrase(clean_text, word['start'], not_in) or near and not _holds_near(clean_text, word['start'], near):
            continue
        if stands.startswith('forms'):
            base, kanji = token_base(word), _KANJI_RUN_RE.match(word['surface'])
            first = _kanji_reading(base, guessed)
            if not kanji or word['reading'] != first + katakana_to_hiragana(word['surface'][kanji.end():]):
                continue
            kinds = _pos_of(word['surface'])
            if (not kinds or kinds - {'動詞', '形容詞'}
                    or '動詞' in kinds and before and (before == '思い' or _may_be(before, '動詞'))
                    or stands == 'forms_alone' and after and (_JOINS_RE.match(after) and _may_be(after, '動詞')
                                                              or after[:1] in ('れ', 'せ'))):
                return _UNSETTLED
            return _kanji_reading(base, also) + word['reading'][len(first):], word['start'] + kanji.end()
        if guessed != word['reading']:
            continue
        joined = stands == 'alone' and (before and before not in 'お御' and _JOINS_RE.match(before[-1:])
                                        or after and _JOINS_RE.match(after))
        if joined:
            continue
        if (stands == 'alone' and before and before not in 'お御' and _may_be(before, '接頭辞')
                or stands != '-' and after and _may_be(after, '接尾辞')):
            return _UNSETTLED
        return also, word['end']
    return None


def read_stored(clean_text: str, words: list, kanji: frozenset):
    table, i, doubt = word_readings(), 0, False
    while i < len(words):
        surface = words[i]['surface']
        rows = table.get(surface)
        said = _word_reading_at(clean_text, words, i, rows) if rows else None
        if said is _UNSETTLED:
            return None
        if said:
            for reading in said:
                first, _, also = reading.partition('/')
                _correct(words[i], first)
                if also:
                    words[i]['also'] = also
                i += 1
            continue
        if not kanji.isdisjoint(surface):
            second = _stored_second(clean_text, words, i)
            if second is _UNSETTLED:
                doubt = True
            elif second:
                words[i]['also'], words[i]['also_to'] = second
        i += 1
    read_set_phrases(clean_text, words)
    return doubt


def line_analysis(text: str, work: tuple = None, as_written: bool = False, forms: bool = None) -> dict:
    if not work or work[0] == 'subs':
        text = normalize_subtitle_ruby(text, lookup=_sudachi_reading, prefixes=_native_prefixes)

    ruby_spans = []
    clean_text = ""
    last_idx = 0
    media = work[0] if work else 'subs'
    for m in drawn_ruby_re(media).finditer(text):
        gap = text[last_idx:m.start()]
        base = m.group(1) or m.group(2)
        furi = ruby_reading(m)
        gloss = m.group(0).endswith('）')

        split = None
        if not m.group(1) and not (gloss and media == 'subs'):
            pm = SPACED_RUBY_PREV_RE.search(gap)
            split = pm and spaced_ruby_split(pm.group(1), base, furi, work)
            if split:
                # 盗賊団棟梁 酒天丸(とうりょうしゅてんまる): とうりょう over 棟梁, 盗賊団 bare
                bare = spaced_ruby_bare(pm.group(1), base, furi, split, work)
                clean_text += gap[:pm.start()] + pm.group(1)[:bare]
                ruby_spans.append({'start': len(clean_text), 'end': len(clean_text) + len(pm.group(1)) - bare,
                                   'furi': split[0]})
                clean_text += pm.group(1)[bare:]
                gap = gap[pm.end(1):]
                furi = split[1]

        clean_text += gap
        base_start = len(clean_text)

        prefix = '' if m.group(1) or split or gloss or media != 'subs' else kana_base_prefix(gap, base, furi)
        if prefix:
            base_start -= len(prefix)
        elif not m.group(1) and not split:
            if media == 'epub' or gloss:
                cut = gloss_span(base, m.group(3), _gloss_okuri(m))
            else:
                cut = ruby_base_trim(base, furi, work or ('subs', ''))
            clean_text += base[:cut]
            base_start = len(clean_text)
            base = base[cut:]

        clean_text += base
        base_end = len(clean_text)
        ruby_spans.append({
            'start': base_start,
            'end': base_end,
            'furi': furi
        })
        last_idx = m.end()

    clean_text += text[last_idx:]
    shown_text = clean_text
    clean_text = fold_compat(clean_text)
    if forms is not None:
        from aobana.search.kanji_forms import fold_table
        clean_text = clean_text.translate(fold_table(forms))
    ruby_spans = merge_mono_ruby(clean_text, ruby_spans)
    ruby_spans = merge_dict_ruby(clean_text, ruby_spans)

    words_data = []
    idx = 0
    with tagger() as (tokenizer_obj, mode):
        tok = tokenizer_obj.as_written if as_written else tokenizer_obj
        pieces = [tok.tokenize(piece, mode) for piece in sudachi_pieces(clean_text)]
    for token in (t for toks in pieces for t in toks):
        surface = token.surface()
        start = clean_text.find(surface, idx)
        if start != -1:
            end = start + len(surface)
            pos_full = token.part_of_speech()
            paren = _TOKEN_PAREN_RE.search(surface)
            bracket = None
            if paren:
                bracket = {'surface': surface[paren.start():], 'lemma': '', 'dict_form': '',
                           'reading': '', 'pos': '補助記号', 'pos_full': _PAREN_POS,
                           'start': start + paren.start(), 'end': end}
                surface = surface[:paren.start()]
            word = {
                'surface': surface,
                'lemma': token.normalized_form(),
                'dict_form': token.dictionary_form(),
                'reading': katakana_to_hiragana(token.reading_form() or ''),
                'pos': pos_full[0],
                'pos_full': pos_full,
                'start': start,
                'end': start + len(surface)
            }
            if bracket:
                word['cut'] = bracket['surface']
            words_data.append(word)
            if bracket:
                words_data.append(bracket)
            idx = end
    read_words(clean_text, words_data)
    read_set_phrases(clean_text, words_data)
    return {'clean_text': clean_text, 'shown_text': shown_text, 'ruby_spans': ruby_spans, 'words': words_data}


def highlight_and_furigana(text: str, content_bases: list, q: str, mark: bool = True, bold: bool = False, base_groups: list = None, readings: list = None, work: tuple = None, reading_terms: tuple = None, mark_guessed: bool = False, as_written: bool = False, wild: list = None, forms: bool = None, literals: list = None, unknown: frozenset = None, exact: bool = False, ruby_only: bool = False) -> str:
    if not text: return text
    tag = "mark" if mark else "b"
    if bold: tag = "b"

    analysis = line_analysis(text, work, as_written, forms)
    clean_text, ruby_spans, words_data = analysis['clean_text'], analysis['ruby_spans'], analysis['words']
    shown_text = analysis['shown_text']

    extended_bases = set(content_bases)
    exact_matches = []
    phonetic_matches = []
    furi_matches = []

    if q:
        # The query as typed in either width and with any run of dashes (wildcard.written_spans), as
        # the search keeps the line (engine.py's pass 1): ＯＫ marks OK, こんなの―― marks こんなの──.
        from aobana.search.wildcard import written_spans
        exact_matches.extend(written_spans(q, clean_text))
    typed_n = len(exact_matches)
    # In the line as written, not as another word of the query folded it: `"髙橋" 沢田` marks 髙橋,
    # `"高橋" 沢田` leaves a 髙橋 unmarked; the fold is one character for one, so its spans hold
    written = clean_text if forms is None or not literals else fold_compat(shown_text)
    for lit in literals or ():
        # The same as the search finds it (wildcard.written_in)
        from aobana.search.wildcard import written_spans
        exact_matches.extend(written_spans(lit, written))
    if wild:
        from aobana.search import wildcard
        edges = {e for w in words_data for e in (w['start'], w['end'])}
        for term in wild:
            found = wildcard.find(term, clean_text, edges if term.needs_edges else None)
            if not found and term.needs_edges:
                found = wildcard.find(term, clean_text)
            exact_matches.extend(s for spans in found for s in wildcard.to_word_edges(term, spans, edges))

    term_matched, term_unmatched, term_guessed = [], [], []
    if reading_terms:
        from aobana.search.reading import matched_spans
        term_matched, term_unmatched, term_guessed = matched_spans(analysis, reading_terms, work, exact, ruby_only)

    if readings and q and not re.search(rf'[{KANJI_CHARS}]', q):
        kana_bases = {katakana_to_hiragana(b) for b in content_bases
                      if b and re.fullmatch(r'[぀-ゟ゠-ヿー]+', b)}
        reading_set = {r for r in set(readings) | kana_bases if r and len(r) >= 2}
        if reading_set:
            for w in words_data:
                if w['pos'] in PHONETIC_SKIP_POS:
                    continue
                if w['reading'] in reading_set or w.get('stored') in reading_set:
                    phonetic_matches.append((w['start'], w['end']))
            for r in ruby_spans:
                for sp in (r, *r.get('parts', ())):
                    if sp['furi'] and katakana_to_hiragana(sp['furi']) in reading_set:
                        furi_matches.append((sp['start'], sp['end']))

    word_starts = [w['start'] for w in words_data]
    for m_start, m_end in phonetic_matches + furi_matches:
        for k in range(bisect.bisect_left(word_starts, m_start), len(words_data)):
            w = words_data[k]
            if w['start'] > m_end:
                break
            if w['end'] <= m_end:
                w['reading_match'] = True

    char_hl = ['none'] * len(clean_text)

    if base_groups is None:
        single_bases = extended_bases
        sequences = []
    else:
        single_bases = {b for g in base_groups if len(g) == 1 for b in g}
        sequences = [g for g in base_groups if len(g) > 1]

    bound = bound_auxiliary(q) if q else None
    for w in words_data:
        surface = w['surface']
        base = token_base(w)
        if bound:
            w['is_match'] = base == bound[0] and katakana_to_hiragana(w['reading'] or surface).startswith(bound[1])
        else:
            w['is_match'] = (base in single_bases or surface in single_bases or surface == q
                             or w.get('reading_match', False))
        w['hl'] = "main" if w['is_match'] else "none"

    seq_words = [w for w in words_data if w['pos'] != '空白']
    for seq in sequences:
        n = len(seq)
        for i in range(len(seq_words) - n + 1):
            run = seq_words[i:i + n]
            if all(token_base(w) == b or w['surface'] == b for w, b in zip(run, seq)):
                for w in run:
                    w['is_match'] = True
                    w['hl'] = "main"

    # A search finds a line by the word (人), so the bold goes on the word, never on the same
    # characters inside another word (人生, 他人: a word of its own). A line where
    # no word matches keeps them (the line is split there unlike the index): they show why it was found.
    # A token of signs is no word: （コナン） is one to Sudachi, and the name in it is the word searched.
    if typed_n:
        def inside_another_word(m):
            return any(w['start'] <= m[0] and m[1] <= w['end'] and w['end'] - w['start'] > m[1] - m[0]
                       and not w['is_match'] and w['pos'] != '補助記号' for w in words_data)
        typed = exact_matches[:typed_n]
        kept = [m for m in typed if not inside_another_word(m)]
        if len(kept) < typed_n and (kept or any(w['is_match'] for w in words_data)):
            exact_matches = kept + exact_matches[typed_n:]

    if (not as_written and not reading_terms and '～' in clean_text and not exact_matches
            and not any(w['is_match'] for w in words_data)):
        return highlight_and_furigana(text, content_bases, q, mark, bold, base_groups, readings, work,
                                      reading_terms, mark_guessed, as_written=True, wild=wild, forms=forms, literals=literals, unknown=unknown,
                                      exact=exact, ruby_only=ruby_only)

    if reading_terms:
        from aobana.search.reading import Overlaps
        matched_at, unmatched_at = Overlaps(term_matched), Overlaps(term_unmatched)

        def inside(w):
            return any(a <= w['start'] and w['end'] <= b for a, b in matched_at.over(w['start'], w['end']))

        for w in words_data:
            if w['end'] > w['start'] and inside(w):
                w['is_match'], w['hl'] = True, "main"
            elif unmatched_at.any_over(w['start'], w['end']) and not matched_at.any_over(w['start'], w['end']):
                w['is_match'], w['hl'] = False, "none"
        exact_matches = [m for m in exact_matches if not unmatched_at.any_over(m[0], m[1])]
        exact_matches += term_matched

    def anchor_kind(w):
        p = w['pos_full']
        if p[0] in RUN_ANCHOR_POS:
            return 'full'
        if p[0] == '名詞' and len(p) > 2 and p[2] == RUN_ANCHOR_NOUN_POS2:
            return 'copula'
        return None

    def is_tail(w):
        p = w['pos_full']
        if p[0] in RUN_TAIL_POS:
            return True
        return p[0] == '形状詞' and len(p) > 1 and p[1] == RUN_TAIL_KEIJOUSHI_POS1

    for idx, w in enumerate(words_data):
        if w['hl'] != "main":
            continue
        kind = anchor_kind(w)
        if kind is None:
            continue
        for next_idx in range(idx + 1, len(words_data)):
            next_w = words_data[next_idx]
            if next_w['hl'] == "main":
                break
            if kind == 'copula' and next_idx == idx + 1 and next_w['pos'] != '助動詞':
                break
            if not is_tail(next_w):
                break
            next_w['hl'] = "tail"

    def is_na_adjective(p):
        if p[0] == '形状詞':
            return True
        if p[0] == '名詞' and len(p) > 2 and p[2] == RUN_ANCHOR_NOUN_POS2:
            return True
        return p[0] == '接尾辞' and len(p) > 1 and p[1] == TAIL_SUFFIX_NA_POS1

    def find_reference(j):
        for k in range(j - 1, -1, -1):
            p = words_data[k]['pos_full']
            if p[0] == '助詞':
                continue
            if p[0] in TAIL_REF_POS or is_na_adjective(p):
                return words_data[k]
            return None
        return None

    def classify_tail(w, ref):
        p = w['pos_full']
        if p[0] == '助詞':
            return "tail" if w['surface'] in TAIL_PARTICLE_WHITELIST else "tail-p"
        if p[0] == '接尾辞':
            return "tail"
        if ref is None:
            return "tail-p"
        if is_na_adjective(ref['pos_full']):
            if p[0] == '助動詞' and len(p) > 5 and p[5] == TAIL_NA_DROP_KATSUYOU:
                return "tail-p"
            return "tail"
        return "tail" if ref['surface'] != ref['dict_form'] else "tail-p"

    dropped = False
    for j, w in enumerate(words_data):
        if w['hl'] == "main":
            dropped = False
        elif w['hl'] == "tail":
            if dropped:
                w['hl'] = "tail-p"
            else:
                w['hl'] = classify_tail(w, find_reference(j))
                dropped = w['hl'] == "tail-p"
        else:
            dropped = False

    for w in words_data:
        w_start = w['start']
        w_end = w['end']
        if w['hl'] != "none":
            for i in range(w_start, w_end):
                char_hl[i] = w['hl']
            
    for start, end in exact_matches + phonetic_matches + furi_matches:
        for i in range(start, end):
            char_hl[i] = "main"
            
    in_hl = False
    for i in range(len(char_hl)):
        if char_hl[i] == 'main':
            in_hl = True
        elif char_hl[i] in ('tail', 'tail-p') and in_hl:
            pass
        else:
            in_hl = False
            char_hl[i] = 'none'
    # unk_of: which marked word each character is in (0: none). A word's line goes through a match
    # inside it (他人 searched by 人), and each word is its own line, however ruby splits it.
    unk_of = [0] * len(clean_text)
    unk_starts, unk_ends = set(), set()
    if unknown:
        places = getattr(unknown, 'places', {})
        seen, found = {}, []
        for w in words_data:
            base = token_base(w)
            if base in unknown:
                seen[base] = seen.get(base, -1) + 1
                found.append((w, base, seen[base]))
        spots = []
        for w, base, k in found:
            took = places.get(base)
            # A form also inside a known phrase (私達): only where the count took it, when this line
            # holds it as often as the count's words did
            if took is None or took[1] != seen[base] + 1 or k in took[0]:
                spots.append((w['start'], w['end']))
        spots += [(r['start'], r['end']) for r in ruby_spans
                  if clean_text[r['start']:r['end']] in unknown and clean_text[r['start']:r['end']] not in places]
        n = 0
        for start, end in sorted(spots):
            if end > start and not any(unk_of[start:end]):
                n += 1
                unk_starts.add(start)
                unk_ends.add(end)
                for i in range(start, end):
                    unk_of[i] = n
    if mark_guessed:
        for start, end in term_guessed:
            for i in range(start, end):
                if char_hl[i] == 'main':
                    char_hl[i] = 'main-guess'

    out = []
    ruby_at = {}
    for r in ruby_spans:
        ruby_at.setdefault(r['start'], r)
    i = 0
    current_hl = ("none", 0)

    def close_hl():
        hl, unk = current_hl
        if hl in ("main", "main-guess"): return f"</{tag}>"
        if hl in ("tail", "tail-p") or unk: return "</span>"
        return ""

    def open_hl(p, limit):
        hl, unk = char_hl[p], unk_of[p]
        classes = []
        if hl == "main-guess": classes.append("hl-guess")
        if hl in ("tail", "tail-p"): classes.append("hl-" + hl)
        if unk:
            classes.append("hl-unknown")
            # A piece of a word split by ruby or a match: no gap on the side the word goes on
            q = p + 1
            while q < limit and char_hl[q] == hl and unk_of[q] == unk and q not in ruby_at:
                q += 1
            if p not in unk_starts: classes.append("unk-in")
            if q not in unk_ends: classes.append("unk-on")
        cls = f' class="{" ".join(classes)}"' if classes else ""
        if hl in ("main", "main-guess"): return f"<{tag}{cls}>"
        return f"<span{cls}>" if classes else ""

    while i < len(clean_text):
        ruby = ruby_at.get(i)
        if ruby:
            out.append(close_hl())
            current_hl = ("none", 0)

            base_str = clean_text[ruby['start']:ruby['end']]
            is_alpha = bool(re.search(ALPHA_CHARS, base_str))
            cls = ' class="alpha"' if is_alpha else ''
            out.append(f'<ruby{cls}>')
            for j in range(ruby['start'], ruby['end']):
                hl = (char_hl[j], unk_of[j])
                if hl != current_hl:
                    out.append(close_hl())
                    current_hl = hl
                    out.append(open_hl(j, ruby['end']))
                c = shown_text[j]
                out.append(HTML_ESCAPE_MAP.get(c, c))
            out.append(close_hl())
            current_hl = ("none", 0)

            furi_escaped = "".join(HTML_ESCAPE_MAP.get(c, c) for c in ruby["furi"])
            out.append(f'<rt>{furi_escaped}</rt></ruby>')
            i = ruby['end']
            continue

        hl = (char_hl[i], unk_of[i])
        if hl != current_hl:
            out.append(close_hl())
            current_hl = hl
            out.append(open_hl(i, len(clean_text)))

        c = shown_text[i]
        out.append(HTML_ESCAPE_MAP.get(c, c))
        i += 1

    out.append(close_hl())
    result_html = "".join(out)
    
    if not work or work[0] == 'subs':
        result_html = result_html.replace('(', '（').replace(')', '）')
    
    return result_html
