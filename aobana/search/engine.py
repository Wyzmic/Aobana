
import bisect
import concurrent.futures
import functools
import math
import multiprocessing
import random
import re
import sqlite3
import sys
import threading
import time
from collections import OrderedDict
from concurrent.futures.process import BrokenProcessPool
from operator import itemgetter
from pathlib import Path
from aobana.indexing.subtitle_ruby import has_native_ruby

from aobana.utils import (
    KANJI_CHARS, count_rows, fold_compat, fts_query_error, has_line_lengths, has_token_lengths, index_busy,
    katakana_to_hiragana, media_has, parse_media, read_before_fold, reraise_interrupted, token_surfaces,
)
from aobana.search.furigana import (
    bound_auxiliary, calculate_display_length, detect_script, drawn_ruby_re, drop_lexicon,
    forget_lexicon_memo, highlight_and_furigana, line_analysis, tagger, token_base, work_key,
)
from aobana.search.reading import (
    literal_equal_terms, own_work_readings, parse_reading_terms, prefilter_keys, row_matches,
    ruby_only_cannot_match,
)
from aobana.search.titles import (
    GLOBAL_BOOK_AUTHORS, GLOBAL_BOOK_HEADS, GLOBAL_BOOK_TITLES, GLOBAL_MANGA_TITLES, GLOBAL_TITLES, get_sort_key,
    load_book_authors, title_of,
)
from aobana.search import iplusone, result_cache
from aobana.search.result_cache import (
    _LEAN_CHARS, _LEAN_FOLDER, _LEAN_LINE, _LEAN_MEDIA, _LEAN_ROWID, _LEAN_SCORE, _MEDIA_NAMES,
    _result_cache_get, _result_cache_key, _result_cache_page, _result_cache_put, _result_entry,
    _result_folder, db_fingerprint, format_folder_key, split_folder_key,
)
from aobana.search.media_tab import (
    _BACKGROUND_READERS, _BACKGROUND_READERS_LOCK, _media_library_cached,
)


GLOBAL_FOLDER_COUNTS = {}
GLOBAL_DB_TOTALS = {}


def get_db_total(db_subs, db_epub, media='all', db_manga=None):
    global GLOBAL_DB_TOTALS
    media = parse_media(media)
    from aobana.utils import media_connections
    dbs = media_connections(db_subs, db_epub, db_manga)
    db_subs, db_epub, db_manga = (dbs.get(m) for m in ('subs', 'epub', 'manga'))
    key = (media, db_fingerprint(*dbs.values()))
    if key in GLOBAL_DB_TOTALS:
        return GLOBAL_DB_TOTALS[key]
    lib = _media_library_cached(key[1])
    if lib is not None:
        total = sum(it["lines"] for it in lib if media_has(media, it["media"]))
        GLOBAL_DB_TOTALS[key] = total
        return total

    total = 0
    if media_has(media, 'subs') and db_subs is not None:
        try:
            total += count_rows(db_subs, "subtitles")
        except Exception:
            pass
    if media_has(media, 'epub') and db_epub is not None:
        try:
            total += count_rows(db_epub, "epubs")
        except Exception:
            pass
    if media_has(media, 'manga') and db_manga is not None:
        try:
            total += count_rows(db_manga, "manga")
        except Exception:
            pass

    if media_has(media, 'custom') and dbs.get('custom') is not None:
        total += count_rows(dbs['custom'], 'custom')
    if media_has(media, 'audio') and dbs.get('audio') is not None:
        total += count_rows(dbs['audio'], 'audio')
    GLOBAL_DB_TOTALS[key] = total
    return total


def folder_prefix_where(col: str, folder: str):
    prefixes = (folder + "\\", folder + "/")
    return (f"(({col} >= ? AND {col} < ?) OR ({col} >= ? AND {col} < ?))",
            [x for pre in prefixes for x in (pre, pre + "\U0010ffff")])


def like_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


_SUBS_QUERY_FOLD = str.maketrans({"?": "？", "!": "！"})


def media_query(text: str, m_type) -> str:
    if m_type == 'custom':
        from aobana.utils import CUSTOM_STR_REPLACEMENTS
        for old, new in CUSTOM_STR_REPLACEMENTS:
            text = text.replace(old, new)
        return text
    if m_type == 'audio':
        from aobana.indexing.audiobook_input import tidy
        return tidy(text) if text else text
    return text.translate(_SUBS_QUERY_FOLD) if text and (m_type or "subs") == "subs" else text


def release_db_handles():
    drop_lexicon(close_live=True)
    with _BACKGROUND_READERS_LOCK:
        readers = list(_BACKGROUND_READERS)
    for conn in readers:
        try:
            conn.interrupt()
        except Exception:
            pass
    _close_search_pool()

def quoted_phrase(pos_q: str) -> bool:
    return (pos_q.startswith('"') and pos_q.endswith('"')) or (pos_q.startswith(('“', '”')) and pos_q.endswith('”'))


class QuotedTerm(str):
    pass


def split_negated_terms(query: str):
    tokens = []
    current = ""
    in_quotes = False
    for char in query:
        if char in ('"', '“', '”'):
            in_quotes = not in_quotes
            current += char
        elif not in_quotes and char.isspace():
            if current:
                tokens.append(current)
            current = ""
        else:
            current += char
    if current:
        tokens.append(current)
        
    positives = []
    negatives = []
    for token in tokens:
        if len(token) > 1 and (token.startswith('-') or token.startswith('－')):
            term = token[1:].strip('""“”')
            if term:
                negatives.append(QuotedTerm(term) if quoted_phrase(token[1:]) else term)
        else:
            positives.append(token)
            
    positive_query = " ".join(positives)
    return positive_query, negatives


def _space_tokens(column):
    parts = column.split(' ')
    if '  ' not in column and column != ' ':
        return parts
    out, i = [], 0
    while i < len(parts):
        if parts[i] == '' and i + 1 < len(parts) and parts[i + 1] == '':
            out.append(' ')
            i += 2
        else:
            out.append(parts[i])
            i += 1
    return out


def drawn_sequence_matches(line, groups, work):
    words = [w for w in line_analysis(line, work)['words'] if w['pos'] != '空白']
    for group in groups:
        n = len(group)
        if any(all(token_base(w) == base or w['surface'] == base
                   for w, base in zip(words[i:i+n], group))
               for i in range(len(words)-n+1)):
            return True
    return False


def bound_auxiliary_in_row(bound, base_forms, readings):
    if not base_forms or not readings:
        return None
    bases, reads = _space_tokens(base_forms), _space_tokens(readings)
    lemma, reading = bound
    if len(bases) != len(reads):
        return lemma in bases and any(r.startswith(reading) for r in reads)
    i = -1
    while True:
        try:
            i = bases.index(lemma, i + 1)
        except ValueError:
            return False
        if reads[i].startswith(reading):
            return True


def _is_symbol(pos, surface):
    return pos in ('補助記号', '空白') and not re.search(
        rf'[{KANJI_CHARS}\u3040-\u30FFa-zA-Z0-9ａ-ｚＡ-Ｚ０-９]', surface)


def fts_phrase(text):
    return '"' + text.replace('"', '""') + '"'


def _own_lemma(chunk, words):
    if (len(words) != 1 or words[0].surface() != chunk or words[0].normalized_form() == chunk
            or not re.search(f'[{KANJI_CHARS}]', chunk)):
        return words
    if all(k in words[0].normalized_form() for k in re.findall(f'[{KANJI_CHARS}]', chunk)):
        return words
    from aobana.search import furigana
    own = []
    for m in furigana._TAGGER_DICT[0].lookup(chunk):
        pos = m.part_of_speech()
        if (m.surface() == chunk and m.dictionary_form() == chunk and m.normalized_form() == chunk
                and pos[0] in ('動詞', '形容詞') and pos[5].startswith('終止形')
                and not pos[4].startswith('文語')):
            own.append(m)
    return own[:1] or words


def _words_before_fold(text):
    before = read_before_fold(text)
    if before is None:
        return ()
    with tagger() as (tokenizer_obj, mode):
        return _own_lemma(before, list(tokenizer_obj.as_written.tokenize(before, mode)))


def _query_chunks(q):
    for chunk in q.split():
        yield chunk, False
        if read_before_fold(chunk):
            yield chunk, True


def _learn_target(q):
    with tagger() as (tokenizer_obj, mode):
        words = tokenizer_obj.tokenize(q, mode)
        own = _own_lemma(q, words)
        if own is not words:
            form = own[0].normalized_form()
            return () if iplusone.is_grammar(form) else (form,)
    return iplusone.target_units(q)


@functools.lru_cache(maxsize=256)
def _analyze_query_cached(q):
    content_bases = []
    sql_bases = []
    readings = []
    base_groups = []

    with tagger() as (tokenizer_obj, mode):
        words = tokenizer_obj.tokenize(q, mode)
    if words and all(_is_symbol(w.part_of_speech()[0], w.surface()) for w in words):
        return (), (), (), ()

    script_type = detect_script(q)
    
    if script_type == 'katakana':
        content_bases = [q]
        hiragana_readings = []
        for word in words:
            norm = word.normalized_form()
            if norm != q:
                content_bases.append(norm)
            kana = word.reading_form()
            if kana:
                hiragana_readings.append(katakana_to_hiragana(kana))
        for word in _words_before_fold(q):
            norm = word.normalized_form()
            if norm != q and norm not in content_bases:
                content_bases.append(norm)
        readings = hiragana_readings

        base_parts = [f'base_forms:{fts_phrase(q)}']
        for norm in content_bases:
            if norm != q:
                base_parts.append(f'base_forms:{fts_phrase(norm)}')
        sql_bases = [f'({"|" .join(base_parts).replace("|", " OR ")})']
        base_groups = [[b] for b in content_bases]
    else:
        for chunk, old in _query_chunks(q):
            if not old:
                at_chunk = len(sql_bases)
            sa_verb_match = re.fullmatch(r'(屯|たむろ)(する|し|して|した|してる|している|してるんだ|します|しません|しよう)', chunk)
            ru_verb_match = re.fullmatch(r'(屯|たむろ)(る|り|れ|ろ|ら|って|った|っ|ってる|っている|ってて|ってた|ってろ|ってない|ってたい)', chunk)
            stem_match = re.fullmatch(r'(屯|たむろ)', chunk)
            
            if sa_verb_match:
                sql_bases.append('(readings:"たむろする" OR readings:("たむろ" "する") OR readings:("たむろ" "し"))')
                content_bases.extend(['屯', '為る', '屯する'])
                base_groups.extend([['屯'], ['為る'], ['屯する']])
                readings.extend(['たむろ', 'する', 'たむろっ'])
                continue
                
            if ru_verb_match:
                sql_bases.append('(readings:("たむろ" "る") OR readings:("たむろ" "って") OR readings:("たむろ" "った") OR readings:"たむろっ")')
                content_bases.extend(['屯', 'り', 'って', 'った', '屯する'])
                base_groups.extend([['屯'], ['り'], ['って'], ['った'], ['屯する']])
                readings.extend(['たむろ', 'する', 'たむろっ'])
                continue
                
            if stem_match:
                sql_bases.append('("屯 為る" OR "屯する" OR "屯")')
                content_bases.extend(['屯', '為る', '屯する'])
                base_groups.extend([['屯'], ['為る'], ['屯する']])
                readings.extend(['たむろ', 'する', 'たむろっ'])
                continue
                
            chunk_bases = []
            chunk_readings = []
            stripped_particles = 0
            kept_at = []
            if old:
                words = _words_before_fold(chunk)
            else:
                with tagger() as (tokenizer_obj, mode):
                    words = tokenizer_obj.tokenize(chunk, mode)
                    words = _own_lemma(chunk, words)
            for at, word in enumerate(words):
                pos = word.part_of_speech()[0]
                base = word.normalized_form()
                surface = word.surface()
                
                if surface == 'いい' and base == '言う':
                    base = '良い'
                
                kana = word.reading_form()
                reading = katakana_to_hiragana(kana) if kana else surface

                if not old:
                    readings.append(reading)

                is_symbol = pos == '補助記号' and _is_symbol(pos, surface)
                if (pos not in ('助動詞', '助詞') and not is_symbol) or script_type in ('hiragana', 'katakana'):
                    content_bases.append(base)
                    chunk_bases.append(base)
                    kept_at.append(at)
                    if script_type == 'hiragana':
                        content_bases.append(reading)
                        chunk_readings.append(reading)
                else:
                    stripped_particles += 1
                        
            if chunk_bases:
                if script_type in ('hiragana', 'katakana') or stripped_particles == 0:
                    phrase = fts_phrase(" ".join(chunk_bases))
                    base_groups.append(list(chunk_bases))
                    if chunk_readings and chunk_readings != chunk_bases:
                        base_groups.append(list(chunk_readings))
                else:
                    base_groups.extend([[b] for b in chunk_bases])
                    base_groups.extend([[r] for r in chunk_readings])
                    if len(chunk_bases) > 1:
                        args = " ".join(fts_phrase(b) for b in chunk_bases)
                        span = kept_at[-1] - kept_at[0] - 1
                        phrase = f"NEAR({args}, {max(stripped_particles + 2, span)})"
                    else:
                        phrase = fts_phrase(chunk_bases[0])
                    
                if script_type in ('hiragana', 'katakana'):
                    unbroken = katakana_to_hiragana(chunk) if script_type == 'katakana' else chunk
                    if fts_phrase(unbroken) != phrase:
                        sql_bases.append(f'(({phrase}) OR {fts_phrase(unbroken)})')
                    else:
                        sql_bases.append(f"({phrase})")
                    if unbroken not in content_bases:
                        content_bases.append(unbroken)
                        base_groups.append([unbroken])
                elif len(chunk_bases) > 1 and '"' not in chunk:
                    sql_bases.append(f'(({phrase}) OR {fts_phrase(chunk)})')
                    if chunk not in content_bases:
                        content_bases.append(chunk)
                        base_groups.append([chunk])
                else:
                    sql_bases.append(f"({phrase})")
            if old and len(sql_bases) > at_chunk + 1:
                sql_bases[at_chunk:] = [f"({' OR '.join(dict.fromkeys(sql_bases[at_chunk:]))})"]

        if not content_bases:
            content_bases = readings
            if readings:
                phrase = fts_phrase(" ".join(readings))
                sql_bases = [f"({phrase})"]
                base_groups = [list(readings)]
            
    return tuple(content_bases), tuple(sql_bases), tuple(readings), tuple(tuple(g) for g in base_groups)


def analyze_query(q):
    cb, sb, rd, bg = _analyze_query_cached(q)
    return list(cb), list(sb), list(rd), [list(g) for g in bg]

@functools.lru_cache(maxsize=256)
def excluded_sequence(term, media):
    if media == 'custom':
        from aobana.indexing.custom_indexer import analyze_tokens as analyze
        clean = fold_compat(media_query(term, media))
    elif media == 'audio':
        from aobana.indexing.audiobook_indexer import analyze_tokens as analyze
        clean = fold_compat(media_query(term, media))
    else:
        from aobana.indexing import indexer, epub_indexer, manga_indexer
        module = {'subs': indexer, 'epub': epub_indexer, 'manga': manga_indexer}[media]
        clean = module.get_clean_text(term) if media == 'manga' else module.get_clean_text_for_mecab(term)
        clean = fold_compat(media_query(clean, media))
        if media == 'epub':
            clean = module.drawn_gloss_text(clean)
        analyze = module.analyze_with_sudachi
    sequences = [analyze(clean)[0]]
    before = read_before_fold(clean)
    if before:
        with tagger() as (tokenizer_obj, mode):
            sequences.append(" ".join(w.normalized_form() for w in tokenizer_obj.as_written.tokenize(before, mode)))
    return tuple(dict.fromkeys(s for s in sequences if s))


def query_highlight_args(q, m_type="all"):
    _, terms, _, q_rest = parse_reading_terms(q)
    pos_q, _ = split_negated_terms(q_rest)
    clean_q = media_query(pos_q.strip('""“”'), m_type)
    content_bases, _, readings, base_groups = analyze_query(clean_q)
    return {"content_bases": content_bases, "q": clean_q, "base_groups": base_groups,
            "readings": readings, "reading_terms": terms or None}


def reading_prefilter(terms, line, clean_text, row_readings, media, work, row_bases=None, lens=None):
    if fold_compat(line) != clean_text or next(drawn_ruby_re(media).finditer(line), None) is not None:
        return True
    joined = (row_readings or "").replace(" ", "")
    near = []
    for term in terms:
        keys = prefilter_keys(term)
        if not keys or own_work_readings(work, term.word):
            continue
        if not any(k in joined for k in keys):
            return False
        near.append((term, keys))
    if not near:
        return True
    surf = token_surfaces(clean_text, lens)
    if surf is None:
        return True
    reads, bases = _space_tokens(row_readings or ""), _space_tokens(row_bases or "")
    if len(reads) < len(surf) or len(bases) < len(surf):
        return True
    for term, keys in near:
        kanji, span = set(term.kanji), len(term.word) - 1
        at = [i for i, s in enumerate(surf) if kanji & set(s) or kanji & set(bases[i])]
        if at and not any(k in "".join(reads[max(0, i - span):i + span + 1]) for i in at for k in keys):
            return False
    return True


READING_PREFILTER = True


def line_text(clean_text, media):
    if media == 'custom':
        return (clean_text or '').split('\u2029', 1)[0]
    return clean_text or ''


def sentence_score(line, query, is_exact, length=None):
    if length is None:
        length = calculate_display_length(line)
    score = math.exp(-0.5 * ((length - 27) / 15) ** 2)
    if is_exact:
        score += 0.5
    return score


# sentence_score of a line by its length alone, for pass 1's rows; read from sentence_score itself,
# so a change to the score reaches it (lazy_order's length bands follow the same score)
_SCORE_BY_LENGTH = [sentence_score('', '', False, n) for n in range(4096)]


def add_manga_pages(rows, db_manga):
    rowids = [r["rowid"] for r in rows if r.get("media_type") == "manga"]
    if not rowids or db_manga is None:
        return
    pages = {}
    try:
        for j in range(0, len(rowids), 500):
            part = rowids[j:j + 500]
            pages.update(db_manga.execute(
                f"SELECT rowid, page FROM manga_pages WHERE rowid IN ({','.join('?' * len(part))})", part).fetchall())
    except sqlite3.Error:
        return
    for r in rows:
        if r.get("media_type") == "manga" and r["rowid"] in pages:
            r["page"] = pages[r["rowid"]]


def add_audio_times(rows, db_audio):
    if db_audio is not None and any(r.get("media_type") == "audio" for r in rows):
        from aobana.search import audiobook
        audiobook.decorate(rows, db_audio)


_LENGTHS_READY = {}
_KANJI_READY = {}


def _kanji_ready(conn, table):
    key = (db_fingerprint(conn), table)
    if key not in _KANJI_READY:
        if len(_KANJI_READY) > 16:
            _KANJI_READY.clear()
        from aobana.indexing import kanji_table
        _KANJI_READY[key] = kanji_table.ready(conn, table)
    return _KANJI_READY[key]


_SEARCH_POOL_LOCK = threading.Lock()
_SEARCH_POOL = None
_SEARCH_POOL_SIZE = 0
_SEARCH_POOL_CANCEL = None
_SEARCH_POOL_PROGRESS = None
_SEARCH_POOL_IDLE = 60.0
_SEARCH_POOL_TIMER = None
_SEARCH_POOL_USES = 0
_SEARCH_POOL_GEN = [0]
_SEARCH_POOL_BORN = 0
_INDEX_RUN = threading.Event()
_POOL_STOP_WAIT = 2.0
_POOL_STOPPING = threading.Event()
_POOL_HOLDER = [None]
_SCAN_WORKER_CANCEL = None
_SCAN_WORKER_PROGRESS = None
_POOL_MIN_ROWS = 20000


class _WorkerAbort:
    def __getitem__(self, index):
        return _SCAN_WORKER_CANCEL is not None and _SCAN_WORKER_CANCEL.is_set()


def _init_scan_worker(cancel_event, progress_val=None):
    global _SCAN_WORKER_CANCEL, _SCAN_WORKER_PROGRESS
    _SCAN_WORKER_CANCEL = cancel_event
    _SCAN_WORKER_PROGRESS = progress_val
    from aobana.search import furigana
    furigana.set_build_abort(cancel_event.is_set)


def _shut_search_pool(kill=False):
    global _SEARCH_POOL, _SEARCH_POOL_SIZE, _SEARCH_POOL_CANCEL, _SEARCH_POOL_PROGRESS, _SEARCH_POOL_TIMER
    if _SEARCH_POOL_TIMER is not None:
        _SEARCH_POOL_TIMER.cancel()
        _SEARCH_POOL_TIMER = None
    if _SEARCH_POOL_CANCEL is not None:
        try:
            _SEARCH_POOL_CANCEL.set()
        except Exception:
            pass
    if _SEARCH_POOL is not None and kill:
        stop = getattr(_SEARCH_POOL, "terminate_workers", None)
        if stop is not None:
            stop()
        else:
            for proc in list((getattr(_SEARCH_POOL, "_processes", None) or {}).values()):
                try:
                    proc.terminate()
                except Exception:
                    pass
            _SEARCH_POOL.shutdown(wait=False, cancel_futures=True)
    elif _SEARCH_POOL is not None:
        _SEARCH_POOL.shutdown(wait=True, cancel_futures=True)
    _SEARCH_POOL = None
    _SEARCH_POOL_SIZE = 0
    _SEARCH_POOL_CANCEL = None
    _SEARCH_POOL_PROGRESS = None


def _close_search_pool():
    with _SEARCH_POOL_LOCK:
        _shut_search_pool()


def _retire_search_pool():
    _SEARCH_POOL_GEN[0] += 1
    if _SEARCH_POOL_LOCK.acquire(blocking=False):
        try:
            _shut_search_pool()
        finally:
            _SEARCH_POOL_LOCK.release()


def index_run(running):
    if running:
        _INDEX_RUN.set()
        _retire_search_pool()
    else:
        _INDEX_RUN.clear()


def _search_pool(workers):
    global _SEARCH_POOL, _SEARCH_POOL_SIZE, _SEARCH_POOL_CANCEL, _SEARCH_POOL_PROGRESS, _SEARCH_POOL_TIMER
    global _SEARCH_POOL_USES, _SEARCH_POOL_BORN
    _SEARCH_POOL_USES += 1
    if _SEARCH_POOL_TIMER is not None:
        _SEARCH_POOL_TIMER.cancel()
        _SEARCH_POOL_TIMER = None
    if _SEARCH_POOL is not None and (_SEARCH_POOL_SIZE != workers or getattr(_SEARCH_POOL, "_broken", False)
                                     or _SEARCH_POOL_BORN != _SEARCH_POOL_GEN[0]):
        _shut_search_pool()
    if _SEARCH_POOL is None:
        _SEARCH_POOL_BORN = _SEARCH_POOL_GEN[0]
        ctx = multiprocessing.get_context("spawn")
        _SEARCH_POOL_CANCEL = ctx.Event()
        _SEARCH_POOL_PROGRESS = ctx.Value("q", 0)
        _SEARCH_POOL = concurrent.futures.ProcessPoolExecutor(
            max_workers=workers, mp_context=ctx,
            initializer=_init_scan_worker,
            initargs=(_SEARCH_POOL_CANCEL, _SEARCH_POOL_PROGRESS))
        _SEARCH_POOL_SIZE = workers
    _SEARCH_POOL_CANCEL.clear()
    _SEARCH_POOL_PROGRESS.value = 0
    return _SEARCH_POOL


def _search_pool_done(futures):
    global _SEARCH_POOL_TIMER
    if _SEARCH_POOL_CANCEL is not None:
        try:
            _SEARCH_POOL_CANCEL.set()
        except Exception:
            pass
    left = [f for f in (futures or ()) if f is not None]
    for future in left:
        future.cancel()
    if left:
        _POOL_STOPPING.set()
        try:
            busy = concurrent.futures.wait(left, timeout=_POOL_STOP_WAIT).not_done
            if busy:
                _shut_search_pool(kill=True)
                return
        finally:
            _POOL_STOPPING.clear()
    if _INDEX_RUN.is_set():
        _shut_search_pool()
    elif _SEARCH_POOL is not None:
        _SEARCH_POOL_TIMER = threading.Timer(_SEARCH_POOL_IDLE, _idle_search_pool, (_SEARCH_POOL_USES,))
        _SEARCH_POOL_TIMER.daemon = True
        _SEARCH_POOL_TIMER.start()


def _take_pool_lock(abort_flag):
    end = time.monotonic() + _POOL_STOP_WAIT + 2.0
    wait = False
    while True:
        if _SEARCH_POOL_LOCK.acquire(timeout=0.1) if wait else _SEARCH_POOL_LOCK.acquire(blocking=False):
            _POOL_HOLDER[0] = abort_flag
            return True
        holder = _POOL_HOLDER[0]
        if not (_POOL_STOPPING.is_set() or (holder is not None and holder[0])):
            return False
        if (abort_flag and abort_flag[0]) or time.monotonic() >= end:
            return False
        wait = True


def _give_pool_lock():
    _POOL_HOLDER[0] = None
    _SEARCH_POOL_LOCK.release()


def _idle_search_pool(uses):
    if not _SEARCH_POOL_LOCK.acquire(blocking=False):
        return
    try:
        if uses == _SEARCH_POOL_USES:
            _shut_search_pool()
    finally:
        _SEARCH_POOL_LOCK.release()


def _small_table(conn, table):
    try:
        top = conn.execute(f"SELECT MAX(rowid) FROM {table}").fetchone()[0] or 0
    except sqlite3.Error:
        return False
    return top < _POOL_MIN_ROWS


def _scan_chunk_worker(db_path, media, q, sort, exact, seed, lo, hi, abort_flag=None, folder=None, ruby_only=False,
                       learn='', work_page=None):
    # A work page's search and Aobana Reibun's read every line, ♪ or not: a worker that read the ♪
    # from config.json kept only the voiced rows of its share
    if work_page is not None:
        from aobana.search.custom import set_work_page_search
        set_work_page_search(work_page)
    conn = sqlite3.connect(Path(db_path).as_uri() + "?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only=ON")
    if abort_flag is None:
        abort_flag = _WorkerAbort() if _SCAN_WORKER_CANCEL is not None else [False]
    conn.set_progress_handler(lambda: 1 if abort_flag[0] else 0, 1000)
    try:
        return _search_results({media: conn}, q, None, sort, folder, exact,
                               abort_flag,
                               0, 0, None, None, media, seed, [],
                               scan_bounds=(lo, hi), scan_only=True,
                               ruby_only=ruby_only, learn=learn)
    except sqlite3.OperationalError as e:
        if "interrupted" in str(e):
            return [], set(), 0
        raise
    finally:
        conn.close()


def _parallel_scan_remainder(conn, table, media, q, sort, exact, seed, lo, base, raw,
                             workers, abort_flag, entry, ruby_only=False, learn=''):
    hi = conn.execute(f"SELECT MAX(rowid) FROM {table}").fetchone()[0] or 0
    if lo > hi:
        return base, 0
    db_path = next((r[2] for r in conn.execute("PRAGMA database_list") if r[1] == "main"), "")
    if not db_path:
        return None
    count = min(workers * 4, hi - lo + 1)
    width = (hi - lo + count) // count
    bounds = [(start, min(start + width - 1, hi)) for start in range(lo, hi + 1, width)]
    base_done = entry.get("pass_done", 0) if entry is not None else 0
    if entry is not None:
        entry["parallel_base"] = base_done
        entry["parallel_start"] = None
        entry["parallel_first_done"] = 0
    done_seen = {}
    futures = None
    locked = _take_pool_lock(abort_flag)
    try:
        if locked:
            try:
                pool = _search_pool(workers)
                work_page = _work_page_now()
                futures = [pool.submit(_scan_chunk_worker, db_path, media, q, sort, exact,
                                       seed, a, b, ruby_only=ruby_only, learn=learn, work_page=work_page)
                           for a, b in bounds]
                if entry is not None and len(futures) > 1:
                    entry["workers"] = min(workers, len(futures))
            except (ImportError, OSError, NotImplementedError, BrokenProcessPool):
                futures = None

        merged = list(base)
        seen_raw = dict.fromkeys(raw)
        seen_raw.update(((row[_LEAN_FOLDER], row[_LEAN_LINE]), i) for i, row in enumerate(merged))
        total_seen = 0
        for i, (a, b) in enumerate(bounds):
            if abort_flag and abort_flag[0]:
                return None
            if futures is None:
                part, part_raw, part_seen = _scan_chunk_worker(
                    db_path, media, q, sort, exact, seed, a, b, abort_flag, ruby_only=ruby_only, learn=learn)
                total_seen += part_seen
                if entry is not None:
                    entry["pass_done"] = base_done + total_seen
            else:
                while True:
                    if abort_flag and abort_flag[0]:
                        return None
                    if entry is not None:
                        live = _SEARCH_POOL_PROGRESS.value if _SEARCH_POOL_PROGRESS is not None else 0
                        for k, fut in enumerate(futures):
                            if (fut is not None and k not in done_seen and fut.done()
                                    and not fut.cancelled() and fut.exception() is None):
                                done_seen[k] = fut.result()[2]
                        best_done = max(live, sum(done_seen.values()))
                        if best_done > 0 and entry.get("parallel_start") is None:
                            entry["parallel_start"] = time.monotonic()
                            entry["parallel_first_done"] = best_done
                        entry["pass_done"] = max(entry.get("pass_done", 0), base_done + best_done)
                    try:
                        part, part_raw, part_seen = futures[i].result(timeout=0.2)
                        futures[i] = None
                        done_seen[i] = part_seen
                        if entry is not None:
                            live = _SEARCH_POOL_PROGRESS.value if _SEARCH_POOL_PROGRESS is not None else 0
                            best_done = max(live, sum(done_seen.values()))
                            if best_done > 0 and entry.get("parallel_start") is None:
                                entry["parallel_start"] = time.monotonic()
                                entry["parallel_first_done"] = best_done
                            entry["pass_done"] = max(entry.get("pass_done", 0), base_done + best_done)
                        break
                    except concurrent.futures.TimeoutError:
                        continue
                    except Exception:
                        futures[i] = None
                        part, part_raw, part_seen = _scan_chunk_worker(
                            db_path, media, q, sort, exact, seed, a, b, abort_flag, ruby_only=ruby_only,
                            learn=learn)
                        done_seen[i] = part_seen
                        if entry is not None:
                            entry["pass_done"] = max(entry.get("pass_done", 0), base_done + sum(done_seen.values()))
                        break
                total_seen += part_seen
            for row_number, row in enumerate(part):
                if row_number % 1000 == 0 and abort_flag and abort_flag[0]:
                    return None
                line = (row[_LEAN_FOLDER], row[_LEAN_LINE])
                if line not in seen_raw:
                    seen_raw[line] = len(merged)
                    merged.append(row)
        if entry is not None and entry.get("merge_start") is None:
            entry["merge_start"] = time.monotonic()
        merged.sort(key=lambda row: row[_LEAN_LINE])
        return merged, total_seen
    finally:
        if locked:
            try:
                _search_pool_done(futures)
            finally:
                _give_pool_lock()


def _parallel_chrono_runs(conn, table, media, q, exact, seed, runs, folder_set, workers, abort_flag, entry, ruby_only=False,
                          learn=''):
    if not _take_pool_lock(abort_flag):
        return None
    pool = None
    pending = {}
    try:
        db_path = next((r[2] for r in conn.execute('PRAGMA database_list') if r[1] == 'main'), '')
        if not db_path:
            return None
        if runs is None:
            top = conn.execute(f'SELECT MAX(rowid) FROM {table}').fetchone()[0] or 0
            intervals = [(1, top)] if top else []
        else:
            intervals = [(lo,hi) for lo,hi,_ in runs]
        total = sum(hi-lo+1 for lo,hi in intervals)
        width = max(1, (total + workers*4 - 1)//(workers*4))
        bounds = [(start,min(start+width-1,hi)) for lo,hi in intervals for start in range(lo,hi+1,width)]
        if len(bounds) < 2:
            return None
        pool = _search_pool(workers)
        if entry is not None:
            entry['workers'] = min(workers,len(bounds))
        merged, seen = [], 0
        cursor = iter(enumerate(bounds))
        while True:
            while len(pending) < workers*2:
                try:
                    index,(lo,hi) = next(cursor)
                except StopIteration:
                    break
                pending[index] = pool.submit(_scan_chunk_worker,db_path,media,q,'chrono',exact,seed,lo,hi,None,tuple(folder_set or ()),ruby_only,learn,_work_page_now())
            if not pending:
                break
            index = min(pending)
            while True:
                if abort_flag and abort_flag[0]:
                    raise sqlite3.OperationalError('interrupted')
                try:
                    part, _, n = pending[index].result(timeout=.2)
                    break
                except concurrent.futures.TimeoutError:
                    continue
            del pending[index]
            merged.extend(part); seen += n
            if entry is not None:
                entry['pass_done'] = seen
        # Each worker's rows end with their file (_search_results), so no row is looked up again
        merged.sort(key=itemgetter(6, _LEAN_ROWID))
        return [r[:6] for r in merged],seen
    except (ImportError,OSError,NotImplementedError,BrokenProcessPool):
        return None
    finally:
        try:
            if pool is not None:
                _search_pool_done(list(pending.values()))
        finally:
            _give_pool_lock()


def _scan_columns(conn, table, tokens=False):
    key = db_fingerprint(conn)
    if key not in _LENGTHS_READY:
        if len(_LENGTHS_READY) > 16:
            _LENGTHS_READY.clear()
        _LENGTHS_READY[key] = (has_line_lengths(conn), has_token_lengths(conn))
    chars, lens = _LENGTHS_READY[key]
    cols = f"{table}.rowid, line, file, clean_text, readings, base_forms"
    cols += ", line_lengths.chars" if chars else ", NULL"
    cols += ", token_lengths.lens" if tokens and lens else ", NULL"
    cols += f" FROM {table}"
    if chars:
        cols += f" LEFT JOIN line_lengths ON line_lengths.rowid = {table}.rowid"
    if tokens and lens:
        cols += f" LEFT JOIN token_lengths ON token_lengths.rowid = {table}.rowid"
    return cols


def _scan_rows(conn, cols, where_clause, params, sort, m_type, pass1, abort_flag, entry,
               raw_lines=None, split_state=None, folder_filter=None):
    rowid = cols.split(".", 1)[0] + ".rowid"
    if sort == "chrono":
        cur = conn.execute(f"SELECT {cols} {where_clause} ORDER BY file ASC, {rowid} ASC", params)
        lean, seen = [], 0
        base = entry.get("pass_base", 0) if entry is not None else 0
        for r in cur:
            seen += 1
            if abort_flag and abort_flag[0] and seen % 100 == 0:
                return None, seen
            if entry is not None and seen % 2000 == 0:
                entry["pass_done"] = base + seen
            if folder_filter is not None and _result_folder(m_type, r[2]) not in folder_filter:
                continue
            got = pass1(r, m_type)
            if got is not None:
                lean.append(got)
        return lean, seen
    base = entry.get("pass_base", 0) if entry is not None else 0
    cur = conn.execute(f"SELECT {cols} {where_clause}", params)
    first = {}
    lean, seen, prev, reported = [], 0, -1, 0
    for r in cur:
        seen += 1
        if abort_flag and abort_flag[0] and seen % 100 == 0:
            return None, seen
        if (split_state is not None and seen % 200 == 0
                and __import__('time').monotonic() >= split_state["deadline"]):
            split_state["next_rowid"] = prev + 1
            split_state["raw_lines"] = first
            cur.close()
            lean.sort(key=lambda x: x[_LEAN_LINE])
            return lean, seen - 1
        if seen % 500 == 0:
            if entry is not None:
                entry["pass_done"] = base + seen
            if _SCAN_WORKER_PROGRESS is not None:
                with _SCAN_WORKER_PROGRESS.get_lock():
                    _SCAN_WORKER_PROGRESS.value += seen - reported
                reported = seen
        if r[0] < prev:
            cur.close()
            return _scan_grouped(conn, cols, rowid, where_clause, params, m_type, pass1,
                                 abort_flag, folder_filter=folder_filter)
        prev = r[0]
        if folder_filter is not None and _result_folder(m_type, r[2]) not in folder_filter:
            continue
        got = pass1(r, m_type)
        if got is None:
            continue
        line = (got[_LEAN_FOLDER], r[1])
        if line not in first:
            first[line] = len(lean)
            lean.append(got)
    if _SCAN_WORKER_PROGRESS is not None and seen > reported:
        with _SCAN_WORKER_PROGRESS.get_lock():
            _SCAN_WORKER_PROGRESS.value += seen - reported
    if raw_lines is None:
        lean.sort(key=lambda x: x[_LEAN_LINE])
    return lean, seen


def _scan_runs(conn, cols, where_clause, params, runs, table, sort, m_type, pass1,
               abort_flag, entry, folder_filter=None):
    bounded = any(p is _SLICE_LO for p in params)
    clause = where_clause if bounded else where_clause[:-1] + f" AND {table}.rowid BETWEEN ? AND ?)"
    lean, seen = [], 0
    keep_file = sort == "chrono" and len(runs) > 1
    if keep_file:
        def row_pass1(r, m):
            g = pass1(r, m)
            return (*g, r[2]) if g is not None else None
    else:
        row_pass1 = pass1
    for lo, hi, _ in runs:
        if entry is not None:
            entry["pass_base"] = seen
        part, n = _scan_rows(conn, cols, clause, _in_slice(params, lo, hi) if bounded else [*params, lo, hi],
                             sort, m_type, row_pass1,
                             abort_flag, entry, folder_filter=folder_filter)
        seen += n
        if part is None:
            return None, seen
        lean.extend(part)
    if keep_file:
        lean.sort(key=lambda x: (x[6], x[_LEAN_ROWID]))
        lean = [x[:6] for x in lean]
    elif sort != "chrono" and len(runs) > 1:
        first = {}
        for x in lean:
            line = (x[_LEAN_FOLDER], x[_LEAN_LINE])
            if line not in first or x[_LEAN_ROWID] < first[line][_LEAN_ROWID]:
                first[line] = x
        lean = sorted(first.values(), key=lambda x: x[_LEAN_LINE])
    return lean, seen


def _scan_grouped(conn, cols, rowid, where_clause, params, m_type, pass1, abort_flag, folder_filter=None):
    first = {}
    seen = 0
    for n, r in enumerate(conn.execute(f"SELECT {cols} {where_clause}", params)):
        seen = n + 1
        if abort_flag and abort_flag[0] and n % 100 == 0:
            return None, seen
        if folder_filter is not None and _result_folder(m_type, r[2]) not in folder_filter:
            continue
        got = pass1(r, m_type)
        if got is not None:
            line = (got[_LEAN_FOLDER], got[_LEAN_LINE])
            if line not in first or got[_LEAN_ROWID] < first[line][_LEAN_ROWID]:
                first[line] = got
    return sorted(first.values(), key=lambda x: x[_LEAN_LINE]), seen


def _book_scope(targets, folder_set):
    from aobana import utils
    epub = next((c for _, c, m in targets if m == "epub" and c is not None), None)
    if epub is None or not folder_set or not utils.has_chapters(epub):
        return None
    spans = []
    for f in folder_set:
        mine = []
        for pre in (f + "\\", f + "/"):
            for file, lo, hi in epub.execute(
                    "SELECT file, first_rowid, last_rowid FROM chapters WHERE file >= ? AND file < ?",
                    (pre, pre + "\U0010ffff")):
                if _result_folder("epub", file) == f:
                    mine.append((lo, hi, file))
        spans.extend(mine)
    return _merge_runs(spans)


def _merge_runs(spans):
    runs = []
    for lo, hi, file in sorted(spans):
        if runs and lo <= runs[-1][1] + 1:
            runs[-1][1] = max(runs[-1][1], hi)
            runs[-1][2] = min(runs[-1][2], file)
        else:
            runs.append([lo, hi, file])
    runs.sort(key=lambda r: r[2])
    return runs


_SOURCE_INDEX = {}


def _source_runs(conn, table, m_type, folder_set):
    if conn is None or not folder_set:
        return None
    if m_type == 'subs':
        from aobana.indexing.source_ranges import ready
        if not ready(conn):
            return None
        runs = []
        for folder in sorted(folder_set):
            where, params = folder_prefix_where('s.relpath', folder)
            runs.extend([a, b, rel] for a, b, rel in conn.execute(
                'SELECT r.first_rowid,r.last_rowid,s.relpath FROM source_ranges r '
                f'JOIN sources s ON s.id=r.source_id WHERE {where}', params))
        return _merge_runs(runs)
    key = (db_fingerprint(conn), m_type)
    folder_runs = _SOURCE_INDEX.get(key)
    if folder_runs is None:
        try:
            if m_type in ("manga", "audio"):
                names = {r[0]: (r[1], f"{r[1]}\\{r[2]}")
                         for r in conn.execute("SELECT id, title, volume FROM sources")}
            else:
                names = {r[0]: (r[1], r[2]) for r in conn.execute('SELECT id, category, relpath FROM sources')}
            if m_type == "audio":
                # A book's run is in its chapters: grouping it out of the sentences read every one of them
                from aobana.search.audiobook import book_spans
                spans = sorted(book_spans(conn))
            else:
                spans = sorted(tuple(r) for r in conn.execute(
                    f"SELECT MIN(id), MAX(id), c0 FROM {table}_content GROUP BY c0"))
        except sqlite3.Error:
            return None
        if any(b[0] <= a[1] for a, b in zip(spans, spans[1:])) or any(s[2] not in names for s in spans):
            folder_runs = False
        else:
            folder_runs, last = {}, None
            for lo, hi, sid in spans:
                folder, file_key = names[sid]
                runs = folder_runs.setdefault(folder, [])
                if last == folder:
                    runs[-1][1] = hi
                    runs[-1][2] = min(runs[-1][2], file_key)
                else:
                    runs.append([lo, hi, file_key])
                last = folder
        if len(_SOURCE_INDEX) > 8:
            _SOURCE_INDEX.clear()
        _SOURCE_INDEX[key] = folder_runs
    if folder_runs is False:
        return None
    return _merge_runs([list(r) for f in folder_set for r in folder_runs.get(f, ())])


def _colliding_folders(folder_media):
    return {f for f, ms in folder_media.items() if len(ms) > 1}


def _folder_in_media(key, folder_media):
    m_req, raw = split_folder_key(key)
    ms = folder_media.get(raw)
    return bool(ms) and (m_req is None or m_req in ms)


def _media_raw_folders(folder_set, m_type, folder_media):
    out = set()
    for f in folder_set:
        m_req, raw = split_folder_key(f)
        if (m_req is None or m_req == m_type) and m_type in folder_media.get(raw, ()):
            out.add(raw)
    return out


def _matches_folder_set(m_type, raw, folder_set, colliding):
    if f"{m_type}::{raw}" in folder_set or raw in folder_set:
        return True
    return format_folder_key(m_type, raw, colliding) in folder_set


def _search_key(q, sort, seed, media, exact, folder_set, file, targets, folder_media=None, ruby_only=False,
                learn=''):
    key = _result_cache_key(q, sort, seed, media, exact, None, file, targets, ruby_only, learn)
    if not q or not folder_set or file:
        return key, None
    if folder_media is None:
        try:
            _, folder_media = _folder_list_for(targets)
        except Exception:
            folder_media = {}
    runs_by_media = {}
    for table, conn, m_type in targets:
        if conn is None:
            continue
        m_folders = _media_raw_folders(folder_set, m_type, folder_media)
        if not m_folders:
            runs_by_media[m_type] = []
            continue
        if m_type == "epub":
            m_runs = _book_scope(targets, m_folders)
        else:
            m_runs = _source_runs(conn, table, m_type, m_folders)
        if m_runs is None:
            return key, None
        runs_by_media[m_type] = m_runs
    if not runs_by_media:
        return key, None
    scoped = _result_cache_key(q, sort, seed, media, exact, tuple(sorted(folder_set)), file, targets, ruby_only, learn)
    if scoped is not None and _result_cache_get(scoped) is not None:
        return scoped, runs_by_media
    from aobana.search import lazy_order
    if key is not None and (_result_cache_get(key) is not None or lazy_order.has(key)):
        return key, None
    return scoped, runs_by_media


def _match_where(table_name, sql_bases, readings, script_type):
    match_str = " AND ".join(sql_bases)
    if match_str:
        if len(readings) >= 2 and script_type == 'hiragana':
            r_str = fts_phrase(" ".join(readings))
            return f"{table_name} MATCH ?", [f"({match_str}) OR (readings: {r_str})"]
        return f"{table_name} MATCH ?", [match_str]
    if readings:
        match_str = fts_phrase(" ".join(readings))
        if match_str != '""':
            return f"{table_name} MATCH ?", [f"readings: {match_str}"]
    return None


_MATCH_COUNTS = OrderedDict()
# Each count's matched rows before ♪ (the rows a scan would read), for lazy_order's MIN_ROWS; the
# keys of _MATCH_COUNTS, dropped with them
_MATCH_READ = {}
_COUNT_RUNS = {}
_REPEAT_BITS = {}


def _count_runs_of(conn, m_type):
    key = (db_fingerprint(conn), m_type)
    if key not in _COUNT_RUNS:
        if len(_COUNT_RUNS) > 8:
            _COUNT_RUNS.clear()
        from aobana.indexing import line_repeats
        _COUNT_RUNS[key] = line_repeats.runs(conn, m_type)
    return _COUNT_RUNS[key]


def _repeat_marks(conn, m_type):
    key = (db_fingerprint(conn), m_type)
    if key not in _REPEAT_BITS:
        if len(_REPEAT_BITS) > 4:
            _REPEAT_BITS.clear()
        from aobana.indexing import line_repeats
        _REPEAT_BITS[key] = line_repeats.bits(conn, m_type)
    return _REPEAT_BITS[key]


# The counts below read a word's matched rowids into one array and count each title's rows by
# bisecting it, in C, instead of a Python step per row. Any shape they do not expect (rowids not
# ascending, runs that overlap) takes the row-by-row loop, which gives the same counts.
_MARK_BYTES = {}
_BIT_BYTES = [bytes((b >> k) & 1 for k in range(8)) for b in range(256)]


def _mark_bytes(conn, m_type, marks):
    key = (db_fingerprint(conn), m_type)
    got = _MARK_BYTES.get(key)
    if got is None:
        if len(_MARK_BYTES) > 4:
            _MARK_BYTES.clear()
        got = _MARK_BYTES[key] = b"".join(map(_BIT_BYTES.__getitem__, marks))
    return got


def ascending(a):
    import operator
    from itertools import islice
    return not any(map(operator.ge, a, islice(a, 1, None)))


def _runs_disjoint(starts, ends):
    import operator
    from itertools import islice
    return (None not in starts and None not in ends
            and not any(map(operator.ge, starts, islice(starts, 1, None)))
            and not any(map(operator.ge, ends, islice(starts, 1, None))))


class _Aborted(Exception):
    pass


class _Shape(Exception):
    pass


# The matched rowids come out of SQLite a chunk of rowids at a time, each chunk as one hex blob
# (group_concat in C), so no Python step runs per row; a row's stored length comes from a byte a
# rowid, read once per index, else from the same blob read with a JOIN. The byte map is read while
# line_lengths holds at most LENGTH_MAP_MAX rows (the time it takes) and the last rowid is not past
# LENGTH_MAP_TOP (1 byte a rowid kept): a re-read file's rows go after the last rowid, so after every
# file is read again the last rowid is about twice the rows.
_CHUNK = 65536
LENGTH_MAP_MAX = 16_000_000
LENGTH_MAP_TOP = 64_000_000
_LEN_BYTES = {}
# unhex() is SQLite 3.41; an older one sends the same numbers as a comma list.
_UNHEX = sqlite3.sqlite_version_info >= (3, 41, 0)


def _packed(expr, width):
    if _UNHEX:
        return f"unhex(group_concat(printf('%0{width}x', {expr}), ''))"
    return f"group_concat({expr})"


def _unpack_lengths(got):
    if not got:
        return b""
    return got if _UNHEX else bytes(map(int, got.split(",")))


def _unpack_rowids(got):
    from array import array
    if not got:
        return array("q")
    if not _UNHEX:
        return array("q", map(int, got.split(",")))
    a = array("q")
    a.frombytes(got)
    if sys.byteorder == "little":
        a.byteswap()
    return a


def _length_bytes(conn, table):
    from collections import deque
    key = db_fingerprint(conn)
    if key in _LEN_BYTES:
        return _LEN_BYTES[key]
    got = None
    try:
        top = max(conn.execute(f"SELECT max(id) FROM {table}_content").fetchone()[0] or 0,
                  conn.execute("SELECT max(rowid) FROM line_lengths").fetchone()[0] or 0)
        stored = conn.execute("SELECT count(*) FROM line_lengths").fetchone()[0] if top else 0
        if 0 < top <= LENGTH_MAP_TOP and stored <= LENGTH_MAP_MAX:
            got = bytearray(b"\xff") * (top + 1)
            lens = _packed('ifnull(min(chars, 255), 255)', 2)
            for a in range(1, top + 1, 262144):
                b = a + 262143
                n, lo, hi, packed = conn.execute(
                    f"SELECT count(*), min(rowid), max(rowid), {lens} FROM line_lengths WHERE rowid BETWEEN ? AND ?",
                    (a, b)).fetchone()
                if not n:
                    continue
                packed = _unpack_lengths(packed)
                if len(packed) != n:
                    got = None
                    break
                if hi - lo + 1 == n:
                    got[lo:hi + 1] = packed
                    continue
                # Rows without a stored length leave gaps: each length goes to its own rowid (in C)
                ids = _unpack_rowids(conn.execute(
                    f"SELECT {_packed('rowid', 16)} FROM line_lengths WHERE rowid BETWEEN ? AND ?", (a, b)).fetchone()[0])
                if len(ids) != n:
                    got = None
                    break
                deque(map(got.__setitem__, ids, packed), maxlen=0)
            if got is not None:
                got = bytes(got)
    except sqlite3.OperationalError as error:
        reraise_interrupted(error)
        got = None
    # One entry a database (five), and a re-index clears them (reset_caches); a cap of four would
    # clear and rebuild them on every search once a sixth database came
    if len(_LEN_BYTES) > 16:
        _LEN_BYTES.clear()
    _LEN_BYTES[key] = got
    return got


def _spans_within(spans, first, top):
    out = []
    for a, b in sorted(spans):
        a, b = max(a, first), min(b, top)
        if a > b:
            continue
        if out and a <= out[-1][1] + 1:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    if sum(b - a + 1 for a, b in out) * 2 >= top - first + 1:
        return None
    return out


_LEN_PENDING = set()
_LEN_LOCK = threading.Lock()


def _length_map_now(conn, table):
    key = db_fingerprint(conn)
    if key in _LEN_BYTES:
        return _LEN_BYTES[key]
    path = key[0][0] if key and key[0] else ""
    if not path:
        return None
    with _LEN_LOCK:
        if key in _LEN_PENDING:
            return None
        _LEN_PENDING.add(key)

    def read():
        try:
            c = sqlite3.connect(Path(path).as_uri() + "?mode=ro", uri=True)
            try:
                _length_bytes(c, table)
            finally:
                c.close()
        except Exception:
            pass
        finally:
            with _LEN_LOCK:
                _LEN_PENDING.discard(key)

    threading.Thread(target=read, name="aobana-length-map", daemon=True).start()
    return None


def _matched_chunks(conn, table, sql, params, abort_flag, lengths=False, spans=None):
    lmap = _length_map_now(conn, table) if lengths else None
    joined = lengths and lmap is None
    if spans is not None:
        yield from _span_chunks(conn, table, sql, params, abort_flag, lengths, spans, lmap)
        return
    # A page of rows after the last one read (FTS5 walks rowids in order and stops at the LIMIT): a
    # word with few rows is one query, not one query for each rowid range up to the last rowid
    inner = (f"SELECT {table}.rowid AS r, ifnull(min(line_lengths.chars, 255), 255) AS c FROM {table}"
             f" LEFT JOIN line_lengths ON line_lengths.rowid = {table}.rowid" if joined
             else f"SELECT {table}.rowid AS r FROM {table}")
    stmt = (f"SELECT {_packed('r', 16)}, {_packed('c', 2) if joined else 'NULL'} FROM ({inner}"
            f" WHERE ({sql}) AND {table}.rowid > ? ORDER BY {table}.rowid LIMIT {_CHUNK})")
    last = 0
    while True:
        if abort_flag and abort_flag[0]:
            raise _Aborted()
        b, lens = conn.execute(stmt, [*params, last]).fetchone()
        a = _unpack_rowids(b)
        if not len(a):
            return
        lens = _chunk_lengths(a, lens, lmap, joined)
        _lazy_tick(abort_flag, len(a))
        _lazy_at(abort_flag, table, a[-1], conn)
        yield a, lens
        if len(a) < _CHUNK:
            return
        last = a[-1]


def _chunk_lengths(a, lens, lmap, joined):
    if lmap is not None:
        if max(a) >= len(lmap) or min(a) < 1:
            raise _Shape()
        return bytes(map(lmap.__getitem__, a))
    if joined:
        lens = _unpack_lengths(lens)
        if len(lens) != len(a):
            raise _Shape()
        return lens
    return None


def _span_chunks(conn, table, sql, params, abort_flag, lengths, spans, lmap):
    # The first and last matched rowid (FTS5 walks rowids in order); min() and max() over the whole
    # table would read all of it.
    first = conn.execute(f"SELECT {table}.rowid FROM {table} WHERE {sql} ORDER BY {table}.rowid LIMIT 1",
                         params).fetchone()
    if first is None:
        return
    first = first[0]
    top = conn.execute(f"SELECT {table}.rowid FROM {table} WHERE {sql} ORDER BY {table}.rowid DESC LIMIT 1",
                       params).fetchone()[0]
    ranges = [(first, top)]
    # ♪ with few books heard: their rowid runs alone, not every matched row of the index
    within = _spans_within(spans, first, top)
    if within is not None:
        ranges = within
    joined = lengths and lmap is None
    ids = _packed(f"{table}.rowid", 16)
    if joined:
        stmt = (f"SELECT {ids}, {_packed('ifnull(min(line_lengths.chars, 255), 255)', 2)}"
                f" FROM {table} LEFT JOIN line_lengths ON line_lengths.rowid = {table}.rowid"
                f" WHERE ({sql}) AND {table}.rowid BETWEEN ? AND ?")
    else:
        stmt = f"SELECT {ids}, NULL FROM {table} WHERE ({sql}) AND {table}.rowid BETWEEN ? AND ?"
    chunks = [(lo, min(lo + _CHUNK - 1, end)) for start, end in ranges for lo in range(start, end + 1, _CHUNK)]
    for lo, hi in chunks:
        if abort_flag and abort_flag[0]:
            raise _Aborted()
        b, lens = conn.execute(stmt, [*params, lo, hi]).fetchone()
        if not b:
            continue
        a = _unpack_rowids(b)
        _lazy_tick(abort_flag, len(a))
        _lazy_at(abort_flag, table, a[-1], conn)
        yield a, _chunk_lengths(a, lens, lmap, joined)


def _rows_up_to(conn, table, sql, params):
    from aobana.search.lazy_order import MIN_ROWS
    return conn.execute(f"SELECT count(*) FROM (SELECT 1 FROM {table} WHERE {sql} LIMIT ?)",
                        [*params, MIN_ROWS]).fetchone()[0]


def _matched(conn, table, sql, params, abort_flag, lengths=False, spans=None):
    from array import array
    rowids = array("q")
    lens = bytearray() if lengths else None
    for a, l in _matched_chunks(conn, table, sql, params, abort_flag, lengths, spans):
        rowids += a
        if lengths:
            lens += l
    return rowids, lens


def _count_slices(conn, m_type, rowids, starts, ends, run_by_line, run_out, marks):
    from array import array
    flags = None
    if marks is not None and len(rowids):
        mb = _mark_bytes(conn, m_type, marks)
        if rowids[-1] >= len(mb):
            mb = mb + bytes(rowids[-1] + 1 - len(mb))
        flags = bytes(map(mb.__getitem__, rowids))
    per_run = [0] * len(starts)
    later = array("q")
    # From one matched row to the run it falls in, then past that run's rows: a word with few rows
    # visits their runs alone, not every title's
    j, n, last = 0, len(rowids), len(starts) - 1
    while j < n:
        k = bisect.bisect_right(starts, rowids[j]) - 1
        if k < 0 or rowids[j] > ends[k]:
            i = j
            j = bisect.bisect_left(rowids, starts[k + 1], j) if k < last else n
            later.extend(rowids[i:j])
            continue
        i = j
        j = bisect.bisect_right(rowids, ends[k], i)
        if run_out[k]:
            continue
        if run_by_line[k]:
            later.extend(rowids[i:j])
            continue
        per_run[k] = (j - i) - (flags.count(1, i, j) if flags is not None else 0)
    return per_run, list(later)


def folder_match_counts(db_subs, q, exact=False, db_epub=None, media='all', db_manga=None, abort_flag=None,
                        search_workers=1, search_delay=10, search_started=None, sort='chrono', keep=None):
    import time
    if search_started is None:
        search_started = time.monotonic()
    fold = sort != 'chrono'
    if is_reading_search(q):
        return None
    pos_q, neg_terms = split_negated_terms(q)
    clean_q = pos_q.strip('""“”')
    if (not clean_q or exact or any(n.strip('""“”') for n in neg_terms)
            or quoted_phrase(pos_q) or bound_auxiliary(clean_q)
            or re.search(r'(?:屯|たむろ)', clean_q)):
        return None
    _, sql_bases, readings, _ = analyze_query(clean_q)
    script_type = detect_script(clean_q)
    if readings and (not sql_bases or (len(readings) >= 2 and script_type == 'hiragana')):
        return None
    targets = _search_targets(db_subs, db_epub, media, db_manga, _audio_only_search(q))
    wheres = {}
    for table, conn, m_type in targets:
        if conn is None:
            continue
        wheres[table] = _match_where(table, sql_bases, readings, script_type)
        if wheres[table] is None:
            return None
        if m_type == 'audio' and _audio_only_search(q):
            # ♪, a sentence whose book has its audio: kept by its book's rowid run in _count_by_runs
            # (heard_spans), so no row's source_id is read
            pass
        if m_type == 'audio':
            from aobana.search.audiobook import own_where, own_words_out
            if own_words_out():
                if fold:
                    return None
                own_sql, own_params = own_where(f"{table}.rowid")
                sql, params = wheres[table]
                wheres[table] = (f"{sql} AND {own_sql}", params + own_params)
    key = (q, media, fold, db_fingerprint(*[c for _, c, _ in targets]))
    if any(kind == 'audio' for _, _, kind in targets):
        from aobana.search.audiobook import own_words_out
        if own_words_out():
            key += ('own-words-out',)
    if _audio_only_search(q):
        key += ('audio-only',)
        for _, conn, kind in targets:
            if kind == 'audio' and conn is not None:
                from aobana.search.audiobook import heard_now
                key += (tuple(heard_now(conn)[0]),)
    if result_cache.RESULT_CACHE_ENABLED and key in _MATCH_COUNTS and (keep is None or key in _MATCH_READ):
        _MATCH_COUNTS.move_to_end(key)
        if keep is not None:
            keep["_read"] = _MATCH_READ.get(key, 0)
        return _MATCH_COUNTS[key]
    from aobana import utils
    colliding = (_colliding_folders(_folder_list_for(targets, abort_flag)[1])
                 if sum(1 for _, c, _ in targets if c is not None) > 1 else set())
    counts = {}
    tally = [0]
    for table, conn, m_type in targets:
        if conn is None:
            continue
        sql, params = wheres[table]
        if m_type == "epub" and utils.has_chapters(conn):
            got = _count_by_chapters(conn, table, sql, params, abort_flag,
                                     search_workers=search_workers,
                                     search_delay=search_delay,
                                     search_started=search_started,
                                     marked=fold and _repeat_marks(conn, m_type) is not None, keep=keep)
        else:
            got = _count_by_runs(conn, table, m_type, sql, params, fold, abort_flag,
                                 _heard_mixed(conn) if m_type == 'audio' and _audio_only_search(q) else (),
                                 heard_spans(conn) if m_type == 'audio' and _audio_only_search(q) else None,
                                 keep=keep, tally=tally)
        if got is None:
            return None
        _lazy_at(abort_flag, table, None)
        for f, n in got.items():
            k = format_folder_key(m_type, f, colliding)
            counts[k] = counts.get(k, 0) + n
    out = (counts, sorted(counts, key=lambda f: counts[f], reverse=True), sum(counts.values()))
    if keep is not None:
        keep["_read"] = tally[0]
    if result_cache.RESULT_CACHE_ENABLED:
        _MATCH_COUNTS[key] = out
        _MATCH_READ[key] = tally[0]
        # A count leaves with its rows read: a count kept without them gave the page _read 0, and the
        # whole scan ran again
        while len(_MATCH_COUNTS) > 16:
            old, _ = _MATCH_COUNTS.popitem(last=False)
            _MATCH_READ.pop(old, None)
    return out


def _lines_by_rowid(conn, table, rowids):
    out = {}
    for k in range(0, len(rowids), 500):
        part = rowids[k:k + 500]
        out.update((r, (f, line)) for r, f, line in conn.execute(
            f"SELECT rowid, file, line FROM {table} WHERE rowid IN ({','.join('?' * len(part))})", part))
    return out


def _heard_mixed(conn):
    from aobana.search.audiobook import heard_now
    return heard_now(conn)[1]


def heard_spans(conn):
    from aobana.search.audiobook import book_spans, heard_now
    ids = set(heard_now(conn)[0])
    return {(lo, hi) for lo, hi, sid in book_spans(conn) if sid in ids}


def _count_by_runs(conn, table, m_type, sql, params, fold, abort_flag, also_by_line=(), heard=None,
                   keep=None, tally=None):
    runs = _count_runs_of(conn, m_type)
    starts, ends, names, by_line = runs if runs is not None else ([], [], [], set())
    if also_by_line:
        by_line = set(by_line) | set(also_by_line)
    marks = _repeat_marks(conn, m_type) if fold else None
    run_by_line = [fold and name in by_line for name in names]
    run_out = [False] * len(starts) if heard is None else [(a, b) not in heard for a, b in zip(starts, ends)]
    fast = None
    if runs is not None and _runs_disjoint(starts, ends):
        try:
            rowids, lens = _matched(conn, table, sql, params, abort_flag, keep is not None, heard)
        except _Aborted:
            return None
        except _Shape:
            rowids = None
        if rowids is not None and ascending(rowids):
            fast = _count_slices(conn, m_type, rowids, starts, ends, run_by_line, run_out, marks)
            if tally is not None:
                # The rows a scan reads: every row the word matches, before ♪ keeps its books' runs
                tally[0] += len(rowids) if heard is None else _rows_up_to(conn, table, sql, params)
            if keep is not None:
                keep[table] = (sql, list(params), rowids, lens)
    if fast is not None:
        per_run, later = fast
        cur = ()
    else:
        per_run = [0] * len(starts)
        later = []
        cur = conn.execute(f"SELECT rowid FROM {table} WHERE {sql}", params)
    i, lo, hi, here_by_line = -1, 1, 0, False
    while cur:
        batch = cur.fetchmany(20000)
        if not batch:
            break
        if abort_flag and abort_flag[0]:
            cur.close()
            return None
        for (rowid,) in batch:
            if not lo <= rowid <= hi:
                k = bisect.bisect_right(starts, rowid) - 1
                if k < 0 or rowid > ends[k]:
                    later.append(rowid)
                    continue
                i, lo, hi, here_by_line = k, starts[k], ends[k], run_by_line[k]
            if run_out[i]:
                continue
            if here_by_line:
                later.append(rowid)
            elif marks is not None and (rowid >> 3) < len(marks) and marks[rowid >> 3] >> (rowid & 7) & 1:
                continue
            else:
                per_run[i] += 1
        _lazy_at(abort_flag, table, batch[-1][0], conn)
    counts = {}
    for name, n in zip(names, per_run):
        if n:
            counts[name] = counts.get(name, 0) + n
    if later:
        if abort_flag and abort_flag[0]:
            return None
        seen = {}
        for file, line in _lines_by_rowid(conn, table, later).values():
            f = _result_folder(m_type, file)
            if fold:
                lines = seen.setdefault(f, set())
                if line in lines:
                    continue
                lines.add(line)
            counts[f] = counts.get(f, 0) + 1
    return counts


def _finish_chapter_counts(conn, table, names, per_chapter, stray, fold=False):
    counts = {}
    for name, n in zip(names, per_chapter):
        if n:
            counts[name] = counts.get(name, 0) + n
    seen = {}
    for k in range(0, len(stray), 500):
        part = stray[k:k + 500]
        for row in conn.execute(f"SELECT file{', line' if fold else ''} FROM {table} WHERE rowid IN ({','.join('?' * len(part))})", part):
            f = _result_folder("epub", row[0])
            if fold:
                lines = seen.setdefault(f, set())
                if row[1] in lines:
                    continue
                lines.add(row[1])
            counts[f] = counts.get(f, 0) + 1
    return counts


def _count_chunk_worker(db_path, table, sql, params, lo, hi, abort_flag=None, marked=False):
    conn = sqlite3.connect(Path(db_path).as_uri() + "?mode=ro", uri=True)
    conn.execute("PRAGMA query_only=ON")
    if abort_flag is None:
        abort_flag = _WorkerAbort() if _SCAN_WORKER_CANCEL is not None else [False]
    conn.set_progress_handler(lambda: 1 if abort_flag[0] else 0, 5000)
    try:
        chapters = conn.execute(
            "SELECT first_rowid, last_rowid, file FROM chapters WHERE last_rowid >= ? AND first_rowid <= ? ORDER BY first_rowid",
            (lo, hi)).fetchall()
        if not chapters:
            return {}
        starts = [c[0] for c in chapters]
        ends = [c[1] for c in chapters]
        names = [_result_folder("epub", c[2]) for c in chapters]
        per_chapter = [0] * len(chapters)
        stray = []
        marks = _repeat_marks(conn, "epub") if marked else None
        i, c_lo, c_hi = 0, starts[0], ends[0]
        cur = conn.execute(
            f"SELECT {table}.rowid FROM {table} WHERE ({sql}) AND {table}.rowid BETWEEN ? AND ?",
            [*params, lo, hi])
        while True:
            batch = cur.fetchmany(50000)
            if not batch:
                break
            if abort_flag and abort_flag[0]:
                return {}
            for row in batch:
                rowid = row[0]
                if not c_lo <= rowid <= c_hi:
                    i = max(bisect.bisect_right(starts, rowid) - 1, 0)
                    c_lo, c_hi = starts[i], ends[i]
                    if not c_lo <= rowid <= c_hi:
                        stray.append(rowid)
                        continue
                if marks is None or not ((rowid >> 3) < len(marks) and marks[rowid >> 3] >> (rowid & 7) & 1):
                    per_chapter[i] += 1
        return _finish_chapter_counts(conn, table, names, per_chapter, stray, marks is not None)
    except sqlite3.OperationalError as e:
        if "interrupted" in str(e):
            return {}
        raise
    finally:
        conn.close()


def _parallel_count_remainder(conn, table, sql, params, lo, base_counts, workers, abort_flag, marked=False):
    hi =conn.execute(f"SELECT MAX(rowid) FROM {table}").fetchone()[0] or 0
    if lo > hi:
        return dict(base_counts)
    db_path = next((r[2] for r in conn.execute("PRAGMA database_list") if r[1] == "main"), "")
    if not db_path:
        return None
    locked = _take_pool_lock(abort_flag)
    if not locked:
        return None
    count = min(workers * 4, hi - lo + 1)
    width = (hi - lo + count) // count
    bounds = [(start, min(start + width - 1, hi)) for start in range(lo, hi + 1, width)]
    futures = None
    try:
        try:
            pool = _search_pool(workers)
            futures = [pool.submit(_count_chunk_worker, db_path, table, sql, params, a, b, None, marked)
                       for a, b in bounds]
        except (ImportError, OSError, NotImplementedError, BrokenProcessPool):
            return None
        counts = dict(base_counts)
        for i, (a, b) in enumerate(bounds):
            while True:
                if abort_flag and abort_flag[0]:
                    return None
                try:
                    part_counts = futures[i].result(timeout=0.2)
                    futures[i] = None
                    break
                except concurrent.futures.TimeoutError:
                    continue
                except Exception:
                    futures[i] = None
                    part_counts = _count_chunk_worker(db_path, table, sql, params, a, b, abort_flag, marked)
                    break
            for title, n in part_counts.items():
                counts[title] = counts.get(title, 0) + n
            _lazy_at(abort_flag, table, b, conn)
        return counts
    finally:
        try:
            _search_pool_done(futures)
        finally:
            _give_pool_lock()


def _count_by_chapters(conn, table, sql, params, abort_flag, search_workers=1, search_delay=10, search_started=None,
                       marked=False, keep=None):
    import time
    chapters = conn.execute("SELECT first_rowid, last_rowid, file FROM chapters ORDER BY first_rowid").fetchall()
    if not chapters:
        return None
    starts = [c[0] for c in chapters]
    ends = [c[1] for c in chapters]
    names = [_result_folder("epub", c[2]) for c in chapters]
    marks = _repeat_marks(conn, "epub") if marked else None
    deadline = (search_started if search_started is not None else time.monotonic()) + search_delay
    parallel_ok = search_workers > 1 and not _small_table(conn, table)
    if parallel_ok and time.monotonic() >= deadline:
        merged = _parallel_count_remainder(conn, table, sql, params, 1, {}, search_workers, abort_flag,
                                           marks is not None)
        if merged is None and abort_flag and abort_flag[0]:
            return None
        if merged is not None:
            return merged
    if _runs_disjoint(starts, ends):
        from array import array
        flat = [False] * len(starts)
        rowids = array("q")
        lens = bytearray() if keep is not None else None
        chunks = _matched_chunks(conn, table, sql, params, abort_flag, keep is not None)
        while True:
            try:
                a, l = next(chunks)
            except StopIteration:
                break
            except _Aborted:
                return None
            except _Shape:
                rowids = None
                break
            rowids += a
            if lens is not None:
                lens += l
            if parallel_ok and time.monotonic() >= deadline and ascending(rowids):
                per_chapter, stray = _count_slices(conn, "epub", rowids, starts, ends, flat, flat, marks)
                base_counts = _finish_chapter_counts(conn, table, names, per_chapter, stray, marks is not None)
                merged = _parallel_count_remainder(conn, table, sql, params, rowids[-1] + 1,
                                                   base_counts, search_workers, abort_flag, marks is not None)
                if merged is None and abort_flag and abort_flag[0]:
                    return None
                if merged is not None:
                    return merged
                parallel_ok = False
        if rowids is not None and ascending(rowids):
            per_chapter, stray = _count_slices(conn, "epub", rowids, starts, ends, flat, flat, marks)
            if keep is not None:
                keep[table] = (sql, list(params), rowids, lens)
            return _finish_chapter_counts(conn, table, names, per_chapter, stray, marks is not None)
    per_chapter = [0] * len(chapters)
    stray = []
    i, lo, hi = 0, starts[0], ends[0]
    cur = conn.execute(f"SELECT {table}.rowid FROM {table} WHERE {sql}", params)
    while True:
        batch = cur.fetchmany(20000)
        if not batch:
            break
        if abort_flag and abort_flag[0]:
            cur.close()
            return None
        for (rowid,) in batch:
            if not lo <= rowid <= hi:
                i = max(bisect.bisect_right(starts, rowid) - 1, 0)
                lo, hi = starts[i], ends[i]
                if not lo <= rowid <= hi:
                    stray.append(rowid)
                    continue
            if marks is None or not ((rowid >> 3) < len(marks) and marks[rowid >> 3] >> (rowid & 7) & 1):
                per_chapter[i] += 1
        _lazy_at(abort_flag, table, batch[-1][0], conn)
        if parallel_ok and time.monotonic() >= deadline:
            base_counts = _finish_chapter_counts(conn, table, names, per_chapter, stray, marks is not None)
            merged = _parallel_count_remainder(conn, table, sql, params, batch[-1][0] + 1,
                                               base_counts, search_workers, abort_flag, marks is not None)
            if merged is None and abort_flag and abort_flag[0]:
                cur.close()
                return None
            if merged is not None:
                cur.close()
                return merged
            parallel_ok = False
    return _finish_chapter_counts(conn, table, names, per_chapter, stray, marks is not None)


_RESULT_FLIGHT = {}
_RESULT_FLIGHT_LOCK = threading.Lock()
_ABORTED = object()


def _result_flight_join(key, abort_flag, held):
    while True:
        with _RESULT_FLIGHT_LOCK:
            ev = _RESULT_FLIGHT.get(key)
            if ev is None:
                ev = _RESULT_FLIGHT[key] = threading.Event()
                held.append((key, ev))
                return None
        while not ev.wait(0.25):
            if abort_flag and abort_flag[0]:
                return _ABORTED
        entry = _result_cache_get(key)
        if entry is not None:
            return entry


def _result_flight_release(held):
    with _RESULT_FLIGHT_LOCK:
        while held:
            key, ev = held.pop()
            if _RESULT_FLIGHT.get(key) is ev:
                del _RESULT_FLIGHT[key]
            ev.set()


SEARCH_COST = {"subtitles": 20e-6, "epubs": 16e-6, "manga": 20e-6, "custom": 20e-6, "audio": 20e-6, "pass": 0.0, "like": 0.6e-6, "fixed": 0.5,
               "reading": 0.2e-3}
_READING_SLICES, _READING_SLICE_ROWS = 16, 2000
_SLICE_LO, _SLICE_HI = object(), object()


def _in_slice(params, lo, hi):
    return [lo if p is _SLICE_LO else hi if p is _SLICE_HI else p for p in params]
_SEARCH_PROGRESS = {}
_SEARCH_PROGRESS_LOCK = threading.Lock()
# A lazy page's progress entry by its search's abort_flag, which every read of the count and of the
# bands is given: the rows read so far, for search_progress. Without it the line said one figure, the
# whole scan's, all through
_LAZY_READS = {}
# A lazy page's bands as this machine reads them (seconds a row read), a moving average over the pages
# that ran alone; None until measured, and the line shows nothing while it needs one. A fixed second for
# the steps after the count, measured on the Mac, said 0 s left all through a phone's 16 s
_LAZY_COST = {"bands": None}
# Bands of fewer rows than this are read in about no time on any machine, before their cost is known
_LAZY_SMALL_BAND = 2000
# Bands longer than this at the speed learned are not priced by it: a page's bands read 4 times faster
# when an earlier search warmed the same pages
_LAZY_GUESS_MAX = 3.0
# The bands' own speed counts once they have run this long or read this share of their rows: their
# first rows come slower than the rest
_LAZY_BAND_SETTLE = (2.0, 0.25)


def _lazy_entry(abort_flag):
    return _LAZY_READS.get(id(abort_flag)) if abort_flag is not None else None


def _lazy_tick(abort_flag, rows):
    entry = _lazy_entry(abort_flag)
    if entry is not None:
        entry["lazy_done"] += rows


def _lazy_at(abort_flag, table, rowid, conn=None):
    entry = _lazy_entry(abort_flag)
    if entry is None or entry.get("lazy_counted") is not None:
        return
    at = entry.setdefault("count_at", {})
    if rowid is None:
        at[table] = 1.0
        return
    spans = entry.setdefault("count_span", {})
    span = spans.get(table)
    if span is None and conn is not None:
        # From the table's first rowid: a table whose rows start high read 0.89 at its first chunk
        lo = conn.execute(f"SELECT MIN(rowid) FROM {table}").fetchone()[0] or 0
        hi = conn.execute(f"SELECT MAX(rowid) FROM {table}").fetchone()[0] or 0
        span = spans[table] = (lo, hi)
    if span is not None and span[1] > span[0]:
        at[table] = max(at.get(table, 0.0), min(max((rowid - span[0]) / (span[1] - span[0]), 0.0), 1.0))


def _lazy_share(p, rows):
    if p.get("lazy_counted") is None:
        weights = {t: n for t, (kind, n) in rows.items() if kind in ("match", "reading")}
        total = sum(weights.values())
        if total <= 0 or len(weights) != len(rows):
            return {}
        at = p.get("count_at", {})
        read = sum(round(n * at.get(t, 0.0)) for t, n in weights.items())
        return {"read": min(read, total), "rows": total}
    if (p.get("lazy_step") or {}).get("name") != "end":
        return {"sorting": True}
    return {}


def _lazy_counted(abort_flag, reused=False):
    entry = _lazy_entry(abort_flag)
    if entry is not None and entry.get("lazy_counted") is None:
        entry["lazy_counted"] = time.monotonic()
        entry["lazy_reused"] = reused


def _lazy_step(abort_flag, name, **info):
    entry = _lazy_entry(abort_flag)
    if entry is None:
        return
    now = time.monotonic()
    prev = entry.get("lazy_step")
    with _COMPUTING_LOCK:
        alone = len(_LAZY_READS) == 1 and not _COMPUTING
    if prev is not None and alone and not prev.get("cold"):
        _lazy_learn(prev, now - prev["start"], entry["lazy_done"] - prev["base"])
    entry["lazy_step"] = dict(info, name=name, start=now, base=entry["lazy_done"], done=0)


def _lazy_step_tick(abort_flag):
    entry = _lazy_entry(abort_flag)
    if entry is not None and entry.get("lazy_step") is not None:
        entry["lazy_step"]["done"] += 1


def _lazy_learn(step, seconds, rows):
    if step["name"] == "bands" and rows >= 1000:
        got, old = seconds / rows, _LAZY_COST["bands"]
        _LAZY_COST["bands"] = got if old is None else 0.5 * old + 0.5 * got


# The title order's speed is that of its last seconds: its titles take longer as it goes
_LAZY_PACE_WINDOW = 2.0


def _lazy_order_pace(step, now, n):
    marks = step.setdefault("marks", [])
    marks.append((now, n))
    while len(marks) > 2 and now - marks[1][0] >= _LAZY_PACE_WINDOW:
        marks.pop(0)
    t0, n0 = marks[0]
    if now - t0 >= 1.0 and n > n0:
        return (now - t0) / (n - n0)
    return None


def _lazy_after(p, now):
    cost, step = _LAZY_COST, p.get("lazy_step")
    name = step["name"] if step is not None else None
    if name == "end":
        return 0.0
    # Nothing before the order: its time a title is the word's own, not this machine's
    if name in (None, "tables"):
        return None
    el = now - step["start"]
    left = 0.0
    if name == "order":
        n, tied = step["done"], step.get("tied", 0)
        pace = _lazy_order_pace(step, now, n) if n >= 10 else None
        if pace is None:
            return None
        left += max(tied - n, 0) * pace
    if name == "bands":
        rows, read = step.get("rows"), p["lazy_done"] - step["base"]
        if rows is None:
            return None
        settle, share = _LAZY_BAND_SETTLE
        if read >= 2000 and el >= 0.5 and (el >= settle or read >= share * rows):
            return left + _lazy_band_left(step, now, rows, read, el)
        if cost["bands"] is not None and cost["bands"] * rows <= _LAZY_GUESS_MAX:
            rest = cost["bands"] * rows - el
            return None if rest < 0 else left + rest
        return left if rows < _LAZY_SMALL_BAND else None
    rows = step.get("bands")
    if rows is None:
        return None
    if cost["bands"] is not None and cost["bands"] * rows <= _LAZY_GUESS_MAX:
        return left + cost["bands"] * rows
    return left if rows < _LAZY_SMALL_BAND else None


def _lazy_band_left(step, now, rows, read, el):
    last = step.get("last")
    if last is not None and read == last[1]:
        return max(last[2] - (now - last[0]), 0.0)
    got = max(rows - read, 0) * el / read
    if last is not None:
        got = min(got, last[2])
    step["last"] = (now, read, got)
    return got


# Drawing the page (its furigana and marks, Pass 4) at this machine's speed a row, learned from each page
# drawn with no other search running; the fixed price until one is. The first page after a start
# teaches nothing: it draws about twice as slowly as the next ones
_RENDER_ROW = {"seconds": None, "warm": False}


def _render_learn(entry):
    rows, start = entry.get("render_rows", 0), entry.get("render_start")
    if start is None or rows < 50 or not entry.get("render_alone"):
        return
    with _SEARCH_PROGRESS_LOCK:
        if len(_SEARCH_PROGRESS) != 1:
            return
    if not _RENDER_ROW["warm"]:
        _RENDER_ROW["warm"] = True
        return
    got = (time.monotonic() - start) / rows
    old = _RENDER_ROW["seconds"]
    _RENDER_ROW["seconds"] = got if old is None else 0.5 * old + 0.5 * got


# The merge and the sort after a whole scan (from the merge's start to the page) at this machine's speed
# a matched row, for each order on one process or the workers: the last two scans that ended with no
# other search running, used once they agree within a factor 2; until then the merge timed by one
# process's speed (merge_seconds)
_FINISH_ROW = {}
_FINISH_GUESS_MAX = 3.0


def _finish_known(key):
    seen = _FINISH_ROW.get(key)
    if not seen or len(seen) < 2 or max(seen) > 2 * min(seen):
        return None
    return sum(seen) / len(seen)


def _finish_learn(entry):
    start = entry.get("merge_start") or entry.get("finalize_start")
    rows = entry.get("expected_rows")
    if start is None or not rows or not entry.get("render_alone"):
        return
    matched = sum(n for kind, n in rows.values() if kind == "match")
    if matched < 100_000:
        return
    got = (entry["render_start"] - start) / matched
    seen = _FINISH_ROW.setdefault((entry.get("sort"), entry.get("workers", 1) > 1), [])
    seen.append(got)
    del seen[:-2]


def _render_left(p, now, matched):
    per = _RENDER_ROW["seconds"]
    if per is None:
        return SEARCH_COST["fixed"]
    start = p.get("render_start")
    if start is not None:
        return max(per * p.get("render_rows", 0) - (now - start), 0.0)
    limit = p.get("limit") or 0
    return per * (min(limit, matched) if matched else limit)


def _lazy_left(p, now):
    if p.get("lazy_reused") or p.get("lazy_counted") is None:
        return None
    return _lazy_after(p, now)


def _file_lookup(conn, table, kind, file):
    from aobana import utils
    if kind == 'epub' and utils.has_chapters(conn):
        return 'SELECT 1 FROM chapters WHERE file = ? LIMIT 1', [file]
    has_sources = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'sources'").fetchone()
    if has_sources and kind == 'subs':
        return 'SELECT 1 FROM sources WHERE relpath = ? LIMIT 1', [file]
    if has_sources and kind in ('manga', 'audio'):
        return 'SELECT 1 FROM sources WHERE title || char(92) || volume = ? LIMIT 1', [file]
    return f'SELECT 1 FROM {table} WHERE file = ? LIMIT 1', [file]


def reader_target(targets, file, rowid=None):
    for table, conn, kind in targets:
        if conn is None:
            continue
        try:
            if rowid is not None:
                sql, params = f'SELECT 1 FROM {table} WHERE file = ? AND rowid = ? LIMIT 1', [file, rowid]
            else:
                sql, params = _file_lookup(conn, table, kind, file)
            if conn.execute(sql, params).fetchone():
                return table, conn, kind
        except sqlite3.OperationalError as error:
            if index_busy(error):
                raise
    return None


def _audio_only_now():
    from aobana.search.custom import audio_only
    return audio_only()


def _work_page_now():
    from aobana.search.custom import _WORK_PAGE
    return bool(_WORK_PAGE.get())


def _audio_only_search(q):
    from aobana.search.custom import audio_only
    return bool(q) and audio_only()


def _search_targets(db_subs, db_epub, media, db_manga=None, audio_only=False):
    from aobana.utils import media_connections
    dbs = media_connections(db_subs, db_epub, db_manga)
    db_subs, db_epub, db_manga = (dbs.get(m) for m in ('subs', 'epub', 'manga'))
    targets = []
    if media_has(media, 'subs') and db_subs is not None:
        targets.append(('subtitles', db_subs, 'subs'))
    if media_has(media, 'epub') and db_epub is not None:
        targets.append(('epubs', db_epub, 'epub'))
    if media_has(media, 'manga') and db_manga is not None:
        targets.append(('manga', db_manga, 'manga'))
    if media_has(media, 'custom') and dbs.get('custom') is not None:
        targets.append(('custom', dbs['custom'], 'custom'))
    if media_has(media, 'audio') and dbs.get('audio') is not None:
        targets.append(('audio', dbs['audio'], 'audio'))
    if audio_only:
        return [target for target in targets if target[2] == 'audio']
    if not targets and db_subs is not None:
        targets.append(('subtitles', db_subs, 'subs'))
    return targets


_COMPUTING = {}
_COMPUTING_LOCK = threading.Lock()


def _computing_enter():
    me = {"shared": False}
    with _COMPUTING_LOCK:
        if _COMPUTING:
            me["shared"] = True
            for other in _COMPUTING.values():
                other["shared"] = True
        _COMPUTING[id(me)] = me
    return me


def _computing_exit(me):
    with _COMPUTING_LOCK:
        _COMPUTING.pop(id(me), None)


# How much longer a row takes on the workers than on one process, by order, learned from the searches
# that read tables both ways, for the time left of a table on the workers before one has finished
_WORKER_ROW_RATIO = {}


# Seconds a row of each table took this machine, by order, kind and whether the workers read it (a
# table that crossed the delay counts as theirs), its merge's share and its waits included: a moving
# average over the searches that ran alone. Another order than 時系列順 prices the tables it has still
# to read by these, and shows nothing until each is known. The learned costs' ratios between tables
# are another machine's, and the workers are not that many times faster everywhere
_TABLE_ROW = {}


def _learn_table_row(sort, table, kind, workers, seconds, rows):
    if rows >= 20000 and seconds > 0:
        key = (sort, table, kind, workers)
        old = _TABLE_ROW.get(key)
        _TABLE_ROW[key] = seconds / rows if old is None else 0.5 * old + 0.5 * seconds / rows


def _table_rows_left(p, to_read, at, on_workers, rate, kind_now):
    sort = p.get("sort")
    deadline = p["start"] + p.get("delay", 10)
    many = max(1, p.get("max_workers", p.get("workers", 1))) > 1
    mine = _TABLE_ROW.get((sort, p["table"], kind_now, on_workers))
    scale = rate / mine if mine else 1.0
    # Within the usual spread of one table's speed, none: the learned speed has its merge in it
    scale = scale if scale > 1.5 or scale < 0.67 else 1.0
    left = 0.0
    for t, kind, n in to_read:
        wk = on_workers or (many and at >= deadline)
        c = _TABLE_ROW.get((sort, t, kind, wk))
        if c is None and many and not wk:
            # Started before the delay, it may cross it, and was learned as the workers'
            c = _TABLE_ROW.get((sort, t, kind, True))
        if c is None and n < 20000:
            c = rate
        elif c is not None:
            c *= scale
        if c is None:
            return None
        left += n * c
        at += n * c
    return left


def _learn_worker_ratio(entry):
    runs = list(entry.get("table_runs", {}).values())
    one = [(s, n) for s, wk, n in runs if not wk and n >= 20000]
    many = [(s, n) for s, wk, n in runs if wk and n >= 20000]
    if not one or not many:
        return
    r_one = sum(s for s, _ in one) / sum(n for _, n in one)
    r_many = sum(s for s, _ in many) / sum(n for _, n in many)
    if r_one <= 0:
        return
    ratio = min(max(r_many / r_one, 0.2), 5.0)
    old = _WORKER_ROW_RATIO.get(entry.get("sort"))
    _WORKER_ROW_RATIO[entry.get("sort")] = ratio if old is None else 0.5 * old + 0.5 * ratio


def _learn_cost(name, seconds, rows, alone=True, workers=1, min_rows=20000):
    if alone and workers == 1 and rows >= min_rows and seconds > 0:
        SEARCH_COST[name] = 0.7 * SEARCH_COST[name] + 0.3 * (seconds / rows)


def _count_runs(conn, sql, spec, abort_flag=None, budget=0.6):
    runs, params = spec["runs"], spec["params"]
    total_width = sum(hi - lo + 1 for lo, hi in runs) or 1
    t0 = time.monotonic()
    conn.set_progress_handler(
        lambda: 1 if (abort_flag and abort_flag[0]) or (time.monotonic() - t0 > budget) else 0, 5000)
    n = done_width = 0
    try:
        for lo, hi in runs:
            try:
                n += conn.execute(sql, [*params, lo, hi]).fetchone()[0]
            except sqlite3.OperationalError as e:
                if (abort_flag and abort_flag[0]) or "interrupted" not in str(e):
                    raise
                break
            done_width += hi - lo + 1
            if time.monotonic() - t0 > budget:
                break
    finally:
        conn.set_progress_handler(None, 0)
    if done_width < total_width:
        n = n * total_width // done_width if done_width else total_width // 6
    return n


def _reading_candidates(conn, table, sql, params, abort_flag=None):
    max_id = conn.execute(f"SELECT MAX(rowid) FROM {table}").fetchone()[0] or 0
    if max_id <= _READING_SLICES * _READING_SLICE_ROWS:
        return conn.execute(sql, params).fetchone()[0]
    step = max_id // _READING_SLICES
    found = read = 0
    for k in range(_READING_SLICES):
        if abort_flag and abort_flag[0]:
            break
        lo = k * step + 1
        hi = lo + _READING_SLICE_ROWS - 1
        found += conn.execute(f"{sql} AND {table}.rowid BETWEEN ? AND ?", [*params, lo, hi]).fetchone()[0]
        read += _READING_SLICE_ROWS
    return round(found * max_id / read) if read else 0


def _kanji_led_candidates(conn, table, sql, spec, abort_flag=None):
    from aobana.indexing import kanji_table
    k = spec["kanji"]
    in_range = f"SELECT count(*) FROM {kanji_table.name(table)}(?) WHERE rowid BETWEEN ? AND ?"
    runs = spec.get("runs")
    if runs is None:
        lead = conn.execute(f"SELECT count(*) FROM {kanji_table.name(table)}(?)", [k]).fetchone()[0]
        runs = [(1, conn.execute(f"SELECT MAX(rowid) FROM {table}").fetchone()[0] or 0)]
    else:
        lead = sum(conn.execute(in_range, [k, lo, hi]).fetchone()[0] for lo, hi in runs)
    if not lead:
        return 0

    def kept(lo, hi):
        return conn.execute(sql, _in_slice(spec["slice"], lo, hi)).fetchone()[0]

    width = sum(hi - lo + 1 for lo, hi in runs)
    if width <= _READING_SLICES * _READING_SLICE_ROWS:
        return sum(kept(lo, hi) for lo, hi in runs)
    step = width // _READING_SLICES
    found = held = 0
    for s in range(_READING_SLICES):
        if abort_flag and abort_flag[0]:
            break
        at = s * step
        for r_lo, r_hi in runs:
            if at <= r_hi - r_lo:
                lo = r_lo + at
                hi = min(lo + _READING_SLICE_ROWS - 1, r_hi)
                break
            at -= r_hi - r_lo + 1
        found += kept(lo, hi)
        held += conn.execute(in_range, [k, lo, hi]).fetchone()[0]
    return round(lead * found / held) if held else lead


def search_progress(db_subs, db_epub, q, sort="recommended", seed=None, media="all", exact=False,
                    folder=None, file=None, db_manga=None, status_only=False, abort_flag=None,
                    ruby_only=False, learn=''):
    import time
    targets = _search_targets(db_subs, db_epub, media, db_manga, _audio_only_search(q))
    if isinstance(folder, (list, tuple)):
        folder_set = {f for f in folder if f} or None
    else:
        folder_set = {folder} if folder else None
    if q:
        folder_media = None
        if folder_set:
            try:
                _, folder_media = _folder_list_for(targets, abort_flag)
                folder_set = {f for f in folder_set if _folder_in_media(f, folder_media)} or None
            except Exception:
                pass
        key, _ = _search_key(q, sort, seed, media, exact, folder_set, file, targets, folder_media, ruby_only, learn)
        plain = _search_key(q, sort, seed, media, exact, folder_set, file, targets, folder_media, ruby_only)[0] \
            if learn else None
    else:
        key = _result_cache_key(q, sort, seed, media, exact, folder, file, targets, ruby_only)
        plain = None
    with _SEARCH_PROGRESS_LOCK:
        p = _SEARCH_PROGRESS.get(key)
        if p is None and plain is not None:
            p = _SEARCH_PROGRESS.get(plain)
    if p is None:
        return {"running": False}
    now = time.monotonic()
    if status_only:
        return {"running": True, "elapsed": round(now - p["start"], 1),
                "workers": p.get("workers", 1), "delay": p.get("delay", 10)}
    if p.get("expected_rows") is None:
        conns = {table: conn for table, conn, _ in targets}
        rows = {}
        uncounted = False
        for table, sql, params, kind in p["counts"]:
            conn = conns.get(table)
            try:
                if sql is None:
                    rows[table] = ("like", conn.execute(f"SELECT MAX(rowid) FROM {table}").fetchone()[0] or 0)
                elif kind == "kanji":
                    rows[table] = ("reading", _kanji_led_candidates(conn, table, sql, params, abort_flag))
                elif isinstance(params, dict):
                    rows[table] = ("reading" if kind == "reading" else "match",
                                   _count_runs(conn, sql, params, abort_flag))
                elif kind == "reading":
                    rows[table] = ("reading", _reading_candidates(conn, table, sql, params, abort_flag))
                else:
                    t0 = time.monotonic()
                    conn.set_progress_handler(
                        lambda: 1 if (abort_flag and abort_flag[0]) or (time.monotonic() - t0 > 0.6) else 0,
                        5000)
                    try:
                        n = conn.execute(sql, params).fetchone()[0]
                    except sqlite3.OperationalError as e:
                        conn.set_progress_handler(None, 0)
                        if abort_flag and abort_flag[0]:
                            raise
                        if "interrupted" not in str(e):
                            raise
                        max_id = conn.execute(f"SELECT MAX(rowid) FROM {table}").fetchone()[0] or 0
                        sample_hi = max(1, max_id // 64)
                        t1 = time.monotonic()
                        conn.set_progress_handler(
                            lambda: 1 if (abort_flag and abort_flag[0]) or (time.monotonic() - t1 > 0.6) else 0,
                            5000)
                        try:
                            sample = conn.execute(f"{sql} AND rowid <= ?", [*params, sample_hi]).fetchone()[0]
                            n = sample * 64
                        except sqlite3.OperationalError:
                            if abort_flag and abort_flag[0]:
                                raise
                            n = max_id // 6
                    finally:
                        conn.set_progress_handler(None, 0)
                    rows[table] = ("reading" if kind == "reading" else "match", n)
            except sqlite3.OperationalError as e:
                if "interrupted" in str(e) and abort_flag and abort_flag[0]:
                    raise
                uncounted = True
            except sqlite3.Error:
                uncounted = True
            except AttributeError:
                rows[table] = ("match", 0)
        if uncounted:
            return {"running": True, "elapsed": round(time.monotonic() - p["start"], 1),
                    "workers": p.get("workers", 1), "delay": p.get("delay", 10)}
        p["expected_rows"] = rows
        now = time.monotonic()
    rows = p["expected_rows"]
    matched = sum(n for kind, n in rows.values() if kind == "match")
    w = max(1, p.get("workers", 1))
    eff_w = min(w, 8)
    def cost(kind, table):
        return SEARCH_COST["like"] if kind == "like" else SEARCH_COST["reading"] if kind == "reading" \
            else SEARCH_COST[table]

    def row_seconds(kind, on_workers, same_only=False):
        # Seconds per row over the tables of this kind already read, their sorting and waits included,
        # those read on the same processes first. The learned costs are no measure here: each table
        # learns on its own, so one search mixes costs learned at different times
        runs = [(spent, rows[t][1], wk) for t, (spent, wk, _) in list(p.get("table_runs", {}).items())
                if t in rows and rows[t][0] == kind and rows[t][1] > 0]
        pool = [(s, n) for s, n, wk in runs if wk == on_workers]
        scale = 1.0
        if not pool and not same_only:
            # Read the other way only: by how much slower the workers have read a row than one process
            pool = [(s, n) for s, n, _ in runs]
            ratio = _WORKER_ROW_RATIO.get(p.get("sort"), 1.0)
            scale = ratio if on_workers else 1.0 / ratio
        spent, n = sum(s for s, _ in pool), sum(n for _, n in pool)
        return spent / n * scale if n >= 20000 and spent >= 0.3 else None

    guessed = [False]

    def merge_seconds(workers):
        learned = _finish_known((p.get("sort"), workers > 1))
        guessed[0] = learned is None
        if learned is not None:
            return matched * learned
        # The merge reads each matched row on one process, at about a tenth of a row's time in its
        # table on one process (a sixth after the workers); the workers' speed per row is no measure
        one = p.get("row_one")
        if one is None:
            one = row_seconds("match", False)
        if one is None:
            return matched * (3.3e-6 if workers > 1 else 2.0e-6) * min(p.get("speed", 1.0), 1.0)
        return matched * (0.165 if workers > 1 else 0.1) * one

    finalize_est = merge_seconds(w)
    sql_left = 0.0

    if p["phase"] == "lazy":
        left = _lazy_left(p, now)
        out = {"running": True, "elapsed": round(now - p["start"], 1),
               "remaining": None if left is None else round(left + _render_left(p, now, matched), 1),
               "workers": p.get("workers", 1), "delay": p.get("delay", 10)}
        # No time to tell: the count's share read, then that the results are put in order, as a whole scan
        if left is None:
            out.update(_lazy_share(p, rows))
            if out.get("rows"):
                p["shown_share"] = out["read"] / out["rows"]
        return out
    if p["phase"] == "query":
        in_table = now - p["table_start"]
        cur = rows.get(p["table"])
        cur_total = (cur[1] * cost(cur[0], p["table"]) / eff_w) if cur else 0
        rest = sum(n * cost(kind, t) / eff_w
                   for t, (kind, n) in rows.items() if t not in p["sql_seconds"] and t != p["table"])
        done = p["pass_done"]
        if cur and cur[1] > 0 and done >= int(cur[1] * 0.95) and p.get("merge_start") is None:
            p["merge_start"] = now
        p_start = p.get("parallel_start")
        counted = cur and cur[0] in ("match", "reading")
        # This search's own speed: the rows read between polls of this table, its workers' once they
        # start. A 時系列順 scan sorts its rows before the first comes, so the rows over the whole time
        # in the table read as far too slow; a learned cost is another machine's, or a quiet one's
        # Measured from the first poll that finds rows moving: the workers' start, like the sort,
        # reads none
        # A new window, too, when the workers are called: while they start, the one process reads slower
        window = p.get("rate_window")
        if window is None or window[0] != (p["table"], p_start, p.get("workers", 1)):
            window = p["rate_window"] = ((p["table"], p_start, p.get("workers", 1)), now, done, False)
        elif not window[3] and done > window[2]:
            window = p["rate_window"] = (window[0], now, done, True)
        # Rows that stopped since the last poll measure nothing: the figure counts down. Over a
        # window whose rows had stopped, the speed fell each poll and the figure climbed
        moved = done != p.get("last_done")
        p["last_done"] = done
        rate = ((now - window[1]) / (done - window[2])
                if moved and window[3] and done - window[2] >= 2000 and now - window[1] >= 0.5 else None)
        if (rate is None and moved and p.get("sort") != "chrono" and not p_start and p.get("workers", 1) == 1
                and done >= 2000 and now - p["table_start"] >= 0.5):
            # Another order's rows move from the start on one process: before the polls have a window,
            # its speed since the table started. Not on the workers, whose first rows come slowly
            rate = (now - p["table_start"]) / done
        last = p.get("last_left")
        if counted:
            later = eff_w if p_start else 1
            to_read = [(t, kind, n) for t, (kind, n) in rows.items() if t not in p["sql_seconds"] and t != p["table"]]
            if rate is not None:
                # The tables still to read at that speed a row, a table of another kind by the learned
                # costs' ratio, on the workers when they start past the delay (a table started then
                # reads on them, P8)
                cur_left = max(cur[1] - done, 0) * rate
                here = cost(cur[0], p["table"]) / (eff_w if p_start else 1)
                later = (min(max(1, p.get("max_workers", w)), 8)
                         if now + cur_left >= p["start"] + p.get("delay", 10) else (eff_w if p_start else 1))
                p["speed"] = min(max(rate / here, 0.1), 10.0)
                if not p_start and cur[0] == "match" and p.get("workers", 1) == 1:
                    p["row_one"] = rate
                per_row = rate * (eff_w if p_start else 1) / later
                if p.get("sort") != "chrono":
                    rest = _table_rows_left(p, to_read, now + cur_left, bool(p_start), rate, cur[0])
                else:
                    rest = sum(n * per_row * (1.0 if kind == cur[0] else cost(kind, t) / cost(cur[0], p["table"]))
                               for t, kind, n in to_read)
                sql_left = None if rest is None else cur_left + rest
                finalize_est = merge_seconds(later)
            else:
                # Not measured yet, or the rows stopped: the last estimate counted down, or no line
                # before the first
                sql_left = None if last is None else max(last[1] - (now - last[0]), 0.0)
            # At least what the tables already read took a row: a 時系列順 table on the workers reads
            # no row while it sorts, so its moving rows alone said まもなく完了 with 9 s left
            # Only there: another order's rows move from the start, and each table reads at its own
            # speed, so the first table's speed set for the others said too much
            here_row = row_seconds(cur[0], bool(p_start)) if p.get("sort") == "chrono" else None
            if here_row is not None:
                floor = max(cur[1] * here_row - in_table, 0.0)
                for t, kind, n in to_read:
                    floor += n * (row_seconds(kind, later > 1) or 0.0)
                sql_left = floor if sql_left is None else max(sql_left, floor)
        else:
            sql_left = max(cur_total - in_table, 0.1 * cur_total) + rest
        m_start = p.get("merge_start")
        pass_left = max(finalize_est - (now - m_start), 0.0) if m_start else finalize_est
    elif p["phase"] == "finalize":
        # A lazy page has no merge: its rows are the page's own
        lazy_end = (p.get("lazy_step") or {}).get("name") == "end"
        m_start = p.get("merge_start") or p.get("finalize_start") or now
        pass_left = 0.0 if lazy_end else max(finalize_est - (now - m_start), 0.0)
        guessed[0] = guessed[0] and not lazy_end
    elif p["phase"] == "pass":
        done, total = p["pass_done"], p["pass_total"]
        spent = now - p["pass_start"]
        rate = spent / done if done > 1000 else SEARCH_COST["pass"]
        pass_left = (total - done) * rate
    else:
        pass_left = 0.0
    left = None if sql_left is None else sql_left + pass_left
    # A merge not timed on this machine yet, and long by the Mac's ratio: no line rather than that guess
    if left is not None and guessed[0] and p["phase"] in ("query", "finalize") and finalize_est > _FINISH_GUESS_MAX:
        left = None
    if sql_left is not None and p["phase"] == "query":
        p["last_left"] = (now, sql_left)
    out = {"running": True, "elapsed": round(now - p["start"], 1),
           "remaining": None if left is None else round(left + _render_left(p, now, matched), 1),
           "workers": p.get("workers", 1), "delay": p.get("delay", 10)}
    # No time to tell: how many of the rows to read the scan has read, or that it is putting them in
    # order. A count read row by row only: a LIKE scan's count is its table's rows, not those it yields
    if left is None:
        if p["phase"] == "query" and rows and all(kind in ("match", "reading") for kind, _ in rows.values()):
            total = sum(n for _, n in rows.values())
            cur = rows.get(p["table"])
            read = sum(n for t, (_, n) in rows.items() if t in p["sql_seconds"] and t != p["table"])
            read += min(p["pass_done"], cur[1]) if cur else 0
            if total > 0:
                floor = p.get("share_floor") or 0.0
                if floor:
                    read = round(total * floor + min(read, total) * (1 - floor))
                out["read"], out["rows"] = min(read, total), total
        elif p["phase"] == "finalize" and (p.get("lazy_step") or {}).get("name") != "end":
            out["sorting"] = True
    return out


def is_reading_search(q):
    return parse_reading_terms(q)[1:3] != ((), ())


_CUSTOM_ORDER = {}


def _custom_source_order(rows, conn):
    at = [i for i, r in enumerate(rows) if r[_LEAN_MEDIA] == 'custom']
    if len(at) < 2:
        return
    key = db_fingerprint(conn)
    order = _CUSTOM_ORDER.get(key)
    if order is None:
        rank = {sid: n for n, (sid,) in enumerate(conn.execute('SELECT id FROM sources ORDER BY order_key, relpath'))}
        runs = sorted((first, rank.get(sid, len(rank))) for sid, first in
                      conn.execute('SELECT c0, min(id) FROM custom_content GROUP BY c0'))
        order = ([f for f, _ in runs], [r for _, r in runs])
        _CUSTOM_ORDER.clear()
        _CUSTOM_ORDER[key] = order
    firsts, ranks = order
    ordered = sorted((rows[i] for i in at), key=lambda r: (ranks[max(0, bisect.bisect_right(firsts, r[_LEAN_ROWID]) - 1)], r[_LEAN_ROWID]))
    for i, r in zip(at, ordered):
        rows[i] = r


_SUBS_ORDER = {}


def _subs_media_order(rows, conn):
    at = [i for i, r in enumerate(rows) if r[_LEAN_MEDIA] == 'subs']
    if len(at) < 2:
        return
    key = db_fingerprint(conn)
    order = _SUBS_ORDER.get(key)
    if order is None:
        from aobana.indexing import source_ranges
        if not source_ranges.ready(conn):
            return
        from aobana.search.titles import episode_order, get_formatted_title
        ranges = conn.execute('SELECT source_id, first_rowid FROM source_ranges').fetchall()
        shows = {}
        for sid, relpath in conn.execute('SELECT id, relpath FROM sources'):
            shows.setdefault(re.split(r'[\\/]', relpath, 1)[0], []).append(
                {'id': sid, 'file': relpath, 'title': get_formatted_title(conn, relpath)})
        rank = {}
        for show, items in shows.items():
            episode_order(items)
            rank.update((x['id'], (show + x['file'][len(show):len(show) + 1], n)) for n, x in enumerate(items))
        runs = sorted((lo, rank[sid]) for sid, lo in ranges if sid in rank)
        order = ([lo for lo, _ in runs], [r for _, r in runs])
        _SUBS_ORDER.clear()
        _SUBS_ORDER[key] = order
    firsts, ranks = order
    if not firsts:
        return
    ordered = sorted((rows[i] for i in at), key=lambda r: (ranks[max(0, bisect.bisect_right(firsts, r[_LEAN_ROWID]) - 1)], r[_LEAN_ROWID]))
    for i, r in zip(at, ordered):
        rows[i] = r


def get_search_results(db, q, folders=None, sort='recommend', folder=None, exact=False, abort_flag=None, limit=500, offset=0, file=None, db_epub=None, media='all', seed=None, db_manga=None, info=None, search_workers=1, search_delay=10, search_started=None, pins=None, ruby_only=False, learn=''):
    held = []
    progress = []
    computing = []
    if _INDEX_RUN.is_set():
        forget_lexicon_memo()
    try:
        return _search_results(db, q, folders, sort, folder, exact, abort_flag, limit, offset,
                               file, db_epub, media, seed, held, progress, db_manga, info, computing,
                               search_workers=search_workers, search_delay=search_delay,
                               search_started=search_started, pins=pins, ruby_only=ruby_only, learn=learn)
    finally:
        for me in computing:
            _computing_exit(me)
        with _SEARCH_PROGRESS_LOCK:
            for key in progress:
                _SEARCH_PROGRESS.pop(key, None)
        _result_flight_release(held)


_FOLDER_LISTS = {}


def _folder_list_for(targets, abort_flag=None):
    list_key = (tuple(m for _, c, m in targets if c is not None),
                db_fingerprint(*[c for _, c, _ in targets if c is not None]))
    listed = _FOLDER_LISTS.get(list_key)
    if listed is not None:
        return listed
    all_folders_set = set()
    folder_media = {}
    for table_name, db_conn, m_type in targets:
        if db_conn is None:
            continue
        if abort_flag and abort_flag[0]:
            raise sqlite3.OperationalError("interrupted")
        try:
            if m_type == 'epub':
                cur = db_conn.execute("SELECT relpath, title FROM sources")
                for r in cur:
                    title = r["title"]
                    f_name = title if title else (r["relpath"][:-5] if r["relpath"].lower().endswith(".epub") else r["relpath"])
                    all_folders_set.add(f_name)
                    folder_media.setdefault(f_name, set()).add(m_type)
            elif m_type == 'custom':
                for r in db_conn.execute('SELECT DISTINCT category FROM sources'):
                    all_folders_set.add(r['category'])
                    folder_media.setdefault(r['category'], set()).add(m_type)
            elif m_type in ('manga', 'audio'):
                for r in db_conn.execute("SELECT DISTINCT title FROM sources"):
                    all_folders_set.add(r["title"])
                    folder_media.setdefault(r["title"], set()).add(m_type)
            else:
                cur = db_conn.execute("SELECT relpath FROM sources")
                for r in cur:
                    f_name = re.split(r"[\\/]", r["relpath"])[0]
                    all_folders_set.add(f_name)
                    folder_media.setdefault(f_name, set()).add(m_type)
        except sqlite3.OperationalError as e:
            if "interrupted" in str(e) or (abort_flag and abort_flag[0]) or index_busy(e):
                raise
        except Exception:
            if abort_flag and abort_flag[0]:
                raise sqlite3.OperationalError("interrupted")
    if abort_flag and abort_flag[0]:
        raise sqlite3.OperationalError("interrupted")
    colliding = _colliding_folders(folder_media)
    all_folders = []
    for f_name in sorted(all_folders_set, key=get_sort_key):
        if f_name in colliding:
            for m in _MEDIA_NAMES:
                if m in folder_media[f_name]:
                    all_folders.append(f"{m}::{f_name}")
        else:
            all_folders.append(f_name)
    listed = (all_folders, folder_media)
    if len(_FOLDER_LISTS) > 8:
        _FOLDER_LISTS.clear()
    _FOLDER_LISTS[list_key] = listed
    return listed


def _search_results(db, q, folders, sort, folder, exact, abort_flag, limit, offset, file, db_epub, media, seed, held, progress=None, db_manga=None, info=None, computing=None, search_workers=1, search_delay=10, search_started=None, scan_bounds=None, scan_only=False, pins=None, ruby_only=False, learn=''):
    import time
    if search_started is None:
        search_started = time.monotonic()
    neg_info = []
    clean_q = ""
    content_bases = []
    readings = []
    cache_key = cached = cached_page = None
    entry = None

    if isinstance(db, dict):
        db_subs, db_epub, db_manga = (db.get(m) for m in ('subs', 'epub', 'manga'))
    elif isinstance(db, (tuple, list)):
        db_subs = db[0] if len(db) > 0 else None
        if len(db) > 1 and db_epub is None:
            db_epub = db[1]
        if len(db) > 2 and db_manga is None:
            db_manga = db[2]
    else:
        db_subs = db

    if db_epub is not None and not scan_only:
        load_book_authors(db_epub)

    dbs = db if isinstance(db, dict) else {'subs': db_subs, 'epub': db_epub, 'manga': db_manga}
    targets = _search_targets(dbs, db_epub, media, db_manga, _audio_only_search(q))

    if isinstance(folder, (list, tuple)):
        folder_set = {f for f in folder if f} or None
    else:
        folder_set = {folder} if folder else None
    if isinstance(pins, (list, tuple, set)):
        pin_list = [f for f in pins if f]
    elif pins:
        pin_list = [pins]
    else:
        pin_list = []
    if not q:
        folder = next(iter(folder_set)) if folder_set and len(folder_set) == 1 else None

    all_folders_list = ()
    folder_media = {}
    need_folders = not scan_only and (not q or folder_set or pin_list
                                      or sum(1 for _, c, _ in targets if c is not None) > 1)
    if need_folders:
        try:
            all_folders_list, folder_media = _folder_list_for(targets, abort_flag)
        except sqlite3.OperationalError as e:
            if "interrupted" in str(e) or (abort_flag and abort_flag[0]):
                return [], {}, 0, [], False
            raise
        checked_folders = list(dict.fromkeys([*(folder_set or ()), *pin_list]))
        outside_media = [f for f in checked_folders if not _folder_in_media(f, folder_media)]
        if info is not None:
            info["outside_media"] = outside_media
    elif info is not None:
        info["outside_media"] = []
    colliding = _colliding_folders(folder_media)

    if not q:
        all_folders = list(all_folders_list)
        global_counts = {f: 0 for f in all_folders}
        if not folder or not _folder_in_media(folder, folder_media):
            return [], global_counts, 0, all_folders, False

        req_media, raw_folder = split_folder_key(folder)
        m_types = {req_media} if req_media else (folder_media.get(raw_folder) or ())
        candidates = [target for target in targets if target[2] in m_types]
        target_info = reader_target(candidates, file) if file else None
        if target_info is None:
            target_info = next(iter(candidates), None)
        if target_info:
            target_table, target_db, target_media = target_info
        else:
            target_table, target_db, target_media = targets[0]

        folder_sql, folder_params = folder_prefix_where("file", raw_folder)
        if target_media == 'custom':
            folder_sql = 'source_id IN (SELECT id FROM sources WHERE category = ?)'
            folder_params = [raw_folder]
        folder_where = "WHERE " + folder_sql
        if file:
            where_clause = "WHERE file = ?"
            query_params = [file]
        else:
            where_clause, query_params = folder_where, folder_params

        fingerprint = db_fingerprint(target_db)
        from aobana import utils
        if target_media == 'epub' and utils.has_chapters(target_db):
            spans = target_db.execute(
                "SELECT file, first_rowid, last_rowid, lines FROM chapters WHERE " + folder_sql,
                folder_params).fetchall()
            mine = [s for s in spans if not file or s[0] == file]
            if not mine:
                return [], {**global_counts, folder: 0}, 0, all_folders, False
            lo, hi = min(s[1] for s in mine), max(s[2] for s in mine)
            folder_where = "WHERE rowid BETWEEN ? AND ? AND " + folder_sql
            folder_params = [min(s[1] for s in spans), max(s[2] for s in spans)] + folder_params
            if file:
                where_clause, query_params = "WHERE rowid BETWEEN ? AND ? AND file = ?", [lo, hi, file]
            else:
                where_clause, query_params = folder_where, folder_params
            chapter_counts = {raw_folder: sum(s[3] for s in spans)}
            if file:
                chapter_counts[(raw_folder, file)] = sum(s[3] for s in mine)
        else:
            chapter_counts = {}
            m_runs = _source_runs(target_db, target_table, target_media, {raw_folder})
            if m_runs is not None:
                if not m_runs:
                    return [], {**global_counts, folder: 0}, 0, all_folders, False
                bounds = []
                for lo, hi, _ in sorted(m_runs):
                    if bounds and lo <= bounds[-1][1] + 1:
                        bounds[-1][1] = max(bounds[-1][1], hi)
                    else:
                        bounds.append([lo, hi])
                if len(bounds) > 250:
                    bounds = [[min(r[0] for r in bounds), max(r[1] for r in bounds)]]
                range_sql = " OR ".join("rowid BETWEEN ? AND ?" for _ in bounds)
                range_params = [x for r in bounds for x in r]
                folder_where = f"WHERE ({range_sql}) AND {folder_sql}"
                folder_params = range_params + folder_params
                if file:
                    where_clause, query_params = f"WHERE ({range_sql}) AND file = ?", range_params + [file]
                else:
                    where_clause, query_params = folder_where, folder_params

        def cached_count(key, where, params):
            if key in chapter_counts:
                return chapter_counts[key]
            key = (key, fingerprint)
            if key not in GLOBAL_FOLDER_COUNTS:
                GLOBAL_FOLDER_COUNTS[key] = target_db.execute(f"SELECT COUNT(rowid) FROM {target_table} {where}", params).fetchone()[0]
            return GLOBAL_FOLDER_COUNTS[key]

        try:
            global_counts[folder] = cached_count(raw_folder, folder_where, folder_params)
            total_in_folder = cached_count((raw_folder, file), where_clause, query_params) if file else global_counts[folder]
            query = f"SELECT rowid, line, file, clean_text, readings, base_forms FROM {target_table} {where_clause} ORDER BY file ASC, rowid ASC LIMIT ? OFFSET ?"
            cur = target_db.execute(query, query_params + [limit, offset])
            rows = cur.fetchall()
            lines = None
            if target_media == 'custom':
                from aobana.search.custom import custom_lines_of, decorate_result
                lines = custom_lines_of(target_db, [r["rowid"] for r in rows])
            
            results = []
            for r in rows:
                row_dict = dict(r)
                row_dict["media_type"] = target_media
                row_dict["folder"] = raw_folder
                row_dict["score"] = 1.0
                row_dict["char_count"] = calculate_display_length(row_dict["line"], target_media)
                row_dict["title"] = title_of(target_media, row_dict["file"], target_db, db_epub)
                line = row_dict["line"]
                if target_media != 'custom' or not decorate_result(row_dict, target_db, {}, lines):
                    row_dict["display_line"] = highlight_and_furigana(line, [], "", mark=False, bold=False, work=work_key(target_media, row_dict["file"]))
                results.append(row_dict)
            add_manga_pages(results, db_manga)
            add_audio_times(results, dbs.get('audio'))

            has_more = (offset + len(rows)) < total_in_folder
            db_total = get_db_total(dbs, db_epub, media, db_manga)
            return results, global_counts, db_total, all_folders, has_more
        except sqlite3.OperationalError as e:
            if "interrupted" in str(e) or (abort_flag and abort_flag[0]) or index_busy(e):
                raise
            db_total = get_db_total(dbs, db_epub, media, db_manga)
            return [], global_counts, db_total, all_folders, False
    else:
        q_plain, r_terms, r_neg, q_rest = parse_reading_terms(q)
        pos_q, neg_terms = split_negated_terms(q_plain)
        literal_terms = literal_equal_terms(q_rest)
        is_exact_phrase = exact or quoted_phrase(pos_q)
        clean_q = pos_q.strip('""“”')
        
        if not clean_q:
            return [], {}, 0, [], False

        if not scan_only and folder_set:
            in_media_folders = {f for f in folder_set if _folder_in_media(f, folder_media)}
            if not in_media_folders:
                return [], {f: 0 for f in folder_set}, None, list(all_folders_list), False
            folder_set = in_media_folders
        
        script_type = detect_script(clean_q)
        content_bases, sql_bases, readings, base_groups = analyze_query(clean_q)
        bound = None if is_exact_phrase else bound_auxiliary(clean_q)
        
        rest_clean, rest_query, term_queries = "", None, []
        if r_terms:
            rest_clean = split_negated_terms(q_rest)[0].strip('""“”')
            rest_query = analyze_query(rest_clean) if rest_clean else None
            content_bases = content_bases + sorted({l for t in r_terms for s in t.lemmas for l in s})
            term_queries = [(t.word, analyze_query(t.word), detect_script(t.word),
                             " OR ".join(f'base_forms:{fts_phrase(lemma)}' for lemma in sorted(t.lemmas[0]))
                             if len(t.lemmas) == 1 else "")
                            for t in r_terms]

        neg_info = []
        for neg in neg_terms:
            neg_clean = neg.strip('""“”')
            if neg_clean:
                neg_info.append({
                    'term': neg_clean,
                    'subs_term': media_query(neg_clean, 'subs'),
                    'sequences': {} if isinstance(neg, QuotedTerm) else
                                 {kind: excluded_sequence(neg_clean, kind) for _, _, kind in targets},
                })
        
        global_counts = {}
        valid_results = []

        def pass1(r, m_type):
            line, clean_text, row_readings, row_bases = r[1], r[3], r[4], r[5]
            subs = (m_type or 'subs') == 'subs'
            row_q = subs_q if subs else clean_q
            for n in neg_info:
                term = n['subs_term'] if subs else n['term']
                if term in clean_text or term in line:
                    return None
                for sequence in n['sequences'].get(m_type or 'subs', ()):
                    if (' ' + sequence + ' ') in (' ' + (row_bases or '') + ' '):
                        return None
            if bound and bound_auxiliary_in_row(bound, row_bases, row_readings) is False:
                return None
            if (not r_terms and not is_exact_phrase and ' ' not in clean_q
                    and any(len(g) > 1 for g in base_groups)
                    and row_q not in (clean_text if m_type == 'custom' else line)
                    and not drawn_sequence_matches(line, base_groups, work_key(m_type or 'subs', r[2]))):
                return None
            is_exact = row_q in line_text(clean_text, m_type)
            if not is_exact and readings:
                if row_readings and q_reading in row_readings.replace(" ", ""):
                    is_exact = True
            if len(row_q) > 0 and not is_exact:
                for cb in content_bases:
                    if cb in clean_text or (row_readings and cb in row_readings) or (row_bases and cb in row_bases):
                        break
                else:
                    return None
            if r_terms or r_neg:
                work = work_key(m_type or "subs", r[2])
                if (r_terms and READING_PREFILTER
                        and not reading_prefilter(r_terms, line, clean_text, row_readings, m_type or "subs", work,
                                                  row_bases, r[7])):
                    return None
                if (ruby_only and r_terms and READING_PREFILTER
                        and ruby_only_cannot_match(r_terms, line, m_type or "subs", work)):
                    return None
                if not row_matches(line_analysis(line, work), r_terms, r_neg, work, is_exact_phrase, ruby_only):
                    return None
            native = subs and has_native_ruby(line)
            char_count = r[6] if r[6] is not None and not native else calculate_display_length(line, m_type or "subs")
            fkey = (m_type, r[2])
            folder_name = folder_memo.get(fkey)
            if folder_name is None:
                folder_name = folder_memo[fkey] = _result_folder(m_type, r[2])
            score = (_SCORE_BY_LENGTH[char_count] if 0 <= char_count < len(_SCORE_BY_LENGTH)
                     else sentence_score(line, row_q, False, char_count))
            return (line, r[0], m_type, folder_name, score + 0.5 if is_exact else score, char_count)
        folder_memo = {}
        q_reading = "".join(readings)
        subs_q = media_query(clean_q, 'subs')

        learn_mode = learn_vocab = learn_target = row_typed = None
        target_known = False
        one_word = not (r_neg or is_exact_phrase) and len(r_terms) <= 1 and ' ' not in clean_q.strip()
        if not learn and one_word and not scan_only:
            learn_vocab = iplusone.current()
            learn_target = _learn_target(clean_q) if learn_vocab is not None else None
            if not learn_target:
                learn_vocab = learn_target = None
        if learn:
            learn_mode, learn_vocab = iplusone.resolve(learn)
            if one_word:
                learn_target = _learn_target(clean_q)
            if not learn_target:
                learn_mode = learn_vocab = None
        if learn_target:
            if not r_terms:
                row_typed = iplusone.typed_reading(clean_q, learn_target)
            target_known = learn_vocab.knows(learn_target)
        if learn:
            if info is not None:
                info["learn"] = {"mode": learn_mode or "off", "unsupported": learn_mode is None,
                                 "target_known": target_known}
            if learn_mode is None:
                learn = ''
        if learn_mode is not None:
            plain_pass1 = pass1
            grouped = sort == "recommended"
            stop = 1 if target_known else 0

            def pass1(r, m_type):
                got = plain_pass1(r, m_type)
                if got is None:
                    return None
                units = iplusone.row_units(r[5], r[3], m_type or 'subs')
                if learn_mode == 'only':
                    if not iplusone.classify(units, learn_target, learn_vocab, target_known, row_typed,
                                             r[4], r[3], stop_at=stop)[0]:
                        return None
                    return got
                i1, known, total, other = iplusone.classify(units, learn_target, learn_vocab, target_known,
                                                            row_typed, r[4], r[3])
                if grouped:
                    score = iplusone.first_score(sentence_score(got[_LEAN_LINE], '', False, got[_LEAN_CHARS]),
                                                 i1, known, total, other)
                else:
                    score = 1.0 if i1 else -1.0 if other else 0.0
                return got[:_LEAN_SCORE] + (score,) + got[_LEAN_SCORE + 1:]

        if scan_only and sort == "chrono":
            # A worker's 時系列順 rows end with their file, for _parallel_chrono_runs to order them by;
            # a file's rows share one string, so it is sent to the parent once
            filed_pass1, last_file = pass1, [None]

            def pass1(r, m_type):
                got = filed_pass1(r, m_type)
                if got is None:
                    return None
                if r[2] != last_file[0]:
                    last_file[0] = r[2]
                return (*got, last_file[0])

        cache_key, runs = _search_key(q, sort, seed, media, exact, folder_set, file, targets, folder_media, ruby_only, learn)
        if scan_only:
            cache_key = None
            runs = None
        scan_targets = targets
        if runs is not None:
            scan_targets = [t for t in targets if t[1] is not None
                            and _media_raw_folders(folder_set or (), t[2], folder_media)]
            if info is not None:
                info["scoped"] = True
        cached = _result_cache_get(cache_key)
        if cached is None and cache_key is not None:
            cached = _result_flight_join(cache_key, abort_flag, held)
            if cached is _ABORTED:
                return [], {}, 0, [], False
        if cached is not None:
            if folder_set:
                names = cached["folders"]
                matched_fi = {fi for fi, (m, raw) in enumerate(names)
                              if _matches_folder_set(m, raw, folder_set, colliding)}
                cached_sel = [i for i, fi in enumerate(cached["fidx"]) if fi in matched_fi]
            else:
                cached_sel = range(len(cached["rowid"]))
            cached_page = _result_cache_page(cached, cached_sel[offset:offset + limit], targets,
                                             keep_text=learn_vocab is not None)
        if cached_page is None:
            cached = None

        kanji_ok = ({t: c is not None and _kanji_ready(c, t) for t, c, _ in targets} if r_terms else {})
        leads = {}

        def kanji_lead(table_name, wheres, where_params, terms, scan_bounds):
            if not kanji_ok.get(table_name) or any("MATCH" in w and "rowid IN" not in w for w in wheres):
                return
            from aobana.indexing import kanji_table
            bound = " WHERE rowid BETWEEN ? AND ?" if scan_bounds is not None else ""
            bounds = list(scan_bounds) if scan_bounds is not None else []
            for word, match in terms:
                k = kanji_table.query(word)
                if k is None:
                    continue
                kanji_sql = f"SELECT rowid FROM {kanji_table.name(table_name)}(?){bound}"
                if match:
                    match_bound = " AND rowid BETWEEN ? AND ?" if bounds else ""
                    wheres.insert(0, f"{table_name}.rowid IN (SELECT rowid FROM {table_name} WHERE ({match[0]})"
                                     f"{match_bound} UNION ALL {kanji_sql})")
                    where_params[0:0] = [*match[1], *bounds, k, *bounds]
                else:
                    wheres.insert(0, f"{table_name}.rowid IN ({kanji_sql})")
                    where_params[0:0] = [k, *bounds]
                leads[table_name] = k
                return

        def build_where(table_name, scan_bounds=scan_bounds):
            wheres = []
            where_params = []
            own = (lambda s: media_query(s, 'subs')) if table_name == 'subtitles' else (lambda s: s)

            def exact_where(phrase, bases, phrase_readings):
                match_str = " AND ".join(bases)
                if match_str:
                    wheres.append(f"{table_name} MATCH ?")
                    where_params.append(match_str)
                elif phrase_readings:
                    match_str = fts_phrase(" ".join(phrase_readings))
                    if match_str != '""':
                        wheres.append(f"{table_name} MATCH ?")
                        where_params.append(f"readings: {match_str}")
                if '=' in phrase or '＝' in phrase:
                    wheres.append("instr(replace(clean_text, '=', '＝'), ?) > 0")
                    where_params.append(own(phrase).replace('=', '＝'))
                else:
                    wheres.append("instr(clean_text, ?) > 0")
                    where_params.append(own(phrase))

            if is_exact_phrase and r_terms:
                if rest_clean:
                    exact_where(rest_clean, rest_query[1], rest_query[2])
                for word, *_ in term_queries:
                    splits = ['*' + re.sub(r'([*?\[])', r'[\1]', word[:i]) + '[(（]*' for i in range(1, len(word))
                              if re.match(f'[{KANJI_CHARS}]', word[i - 1])] if table_name == 'epubs' else []
                    wheres.append("(" + " OR ".join(["instr(clean_text, ?) > 0"] + ["clean_text GLOB ?"] * len(splits)) + ")")
                    where_params.extend([word, *splits])
                kanji_lead(table_name, wheres, where_params, [(word, None) for word, *_ in term_queries], scan_bounds)
            elif is_exact_phrase:
                exact_where(clean_q, sql_bases, readings)
            elif r_terms:
                if rest_clean:
                    match = _match_where(table_name, rest_query[1], rest_query[2], detect_script(rest_clean))
                    if match:
                        wheres.append(match[0])
                        where_params.extend(match[1])
                    else:
                        wheres.append("line LIKE ? ESCAPE char(92)")
                        where_params.append(f"%{like_escape(own(rest_clean))}%")
                term_matches = []
                for word, term_query, term_script, lemmas in term_queries:
                    match = _match_where(table_name, term_query[1], term_query[2], term_script)
                    if match and lemmas:
                        match = (match[0], [f'({match[1][0]}) OR ({lemmas})'])
                    if match:
                        wheres.append(f"({table_name}.rowid IN (SELECT rowid FROM {table_name} WHERE {match[0]})"
                                      " OR instr(clean_text, ?) > 0)")
                        where_params.extend(match[1])
                    else:
                        wheres.append("instr(clean_text, ?) > 0")
                    where_params.append(word)
                    term_matches.append((word, match))
                kanji_lead(table_name, wheres, where_params, term_matches, scan_bounds)
            else:
                match = _match_where(table_name, sql_bases, readings, script_type)
                if match:
                    wheres.append(match[0])
                    where_params.extend(match[1])
                else:
                    wheres.append("line LIKE ? ESCAPE char(92)")
                    where_params.append(f"%{like_escape(own(clean_q))}%")

            for phrase in literal_terms:
                wheres.append("instr(replace(clean_text, '=', '＝'), ?) > 0")
                where_params.append(own(phrase).replace('=', '＝'))
            for n in neg_info:
                wheres.append("instr(clean_text, ?) = 0")
                where_params.append(own(n['term']))
                wheres.append("instr(line, ?) = 0")
                where_params.append(own(n['term']))
                kind = next(kind for table, _, kind in targets if table == table_name)
                for sequence in n['sequences'].get(kind, ()):
                    wheres.append("instr(' ' || base_forms || ' ', ?) = 0")
                    where_params.append(' ' + sequence + ' ')

            if table_name == 'audio' and _audio_only_now():
                from aobana.search.audiobook import heard_where
                heard_sql, heard_params = heard_where(next(c for t, c, _ in targets if t == 'audio'), "audio.source_id")
                wheres.append(heard_sql)
                where_params.extend(heard_params)
            if table_name == 'audio':
                from aobana.search.audiobook import own_where, own_words_out
                if own_words_out():
                    own_sql, own_params = own_where("audio.rowid")
                    wheres.append(own_sql)
                    where_params.extend(own_params)
            if file:
                wheres.append("file = ?")
                where_params.append(file)
            elif folder and not q:
                folder_sql, folder_params = folder_prefix_where("file", folder)
                wheres.append(folder_sql)
                where_params.extend(folder_params)
            if scan_bounds is not None:
                wheres.append(f"{table_name}.rowid BETWEEN ? AND ?")
                where_params.extend(scan_bounds)
            match = None
            if r_terms or r_neg:
                match = (f"SELECT count(*) FROM {table_name} WHERE {' AND '.join(wheres)}", where_params,
                         "reading")
            elif wheres and "MATCH" in wheres[0]:
                n_params = wheres[0].count("?")
                match = (f"SELECT count(*) FROM {table_name} WHERE {wheres[0]}", where_params[:n_params], "match")
            return wheres, where_params, match

        def _count_sql(table_name, m_type):
            match = build_where(table_name)[2]
            m_runs = runs.get(m_type) if isinstance(runs, dict) else runs
            if match is not None and match[2] == "reading" and table_name in leads:
                s_sql, s_params, _ = build_where(table_name, (_SLICE_LO, _SLICE_HI))[2]
                spec = {"kanji": leads[table_name], "slice": s_params}
                if m_runs:
                    spec["runs"] = [(lo, hi) for lo, hi, _ in m_runs]
                return s_sql, spec, "kanji"
            if match is None or not m_runs:
                return match or (None, None, None)
            m_sql, m_params, kind = match
            return (f"{m_sql} AND rowid BETWEEN ? AND ?",
                    {"params": list(m_params), "runs": [(lo, hi) for lo, hi, _ in m_runs]}, kind)

        if cached is None and cache_key is not None and progress is not None:
            now = time.monotonic()
            entry = {"start": search_started or now, "phase": "query", "table": None, "table_start": now,
                     "sql_seconds": {}, "table_runs": {}, "pass_done": 0, "pass_base": 0, "pass_total": 0,
                     "pass_start": None,
                     "workers": 1, "delay": search_delay, "max_workers": search_workers, "limit": limit,
                     "expected_rows": None, "sort": sort,
                     "counts": [(t, *_count_sql(t, m)) for t, c, m in scan_targets if c is not None]}
            with _SEARCH_PROGRESS_LOCK:
                _SEARCH_PROGRESS[cache_key] = entry
            progress.append(cache_key)
        else:
            entry = None

        # A plain one-word search of many rows reads only the rows its page needs (lazy_order); any other
        # search, or one it cannot answer, takes the whole scan below with the same answers
        lazy_out = None
        if cached is None and runs is None and not scan_only and cache_key is not None:
            from aobana.search import lazy_order
            if entry is not None and abort_flag is not None:
                entry.update(phase="lazy", lazy_start=time.monotonic(), lazy_done=0, lazy_counted=None)
                _LAZY_READS[id(abort_flag)] = entry
            try:
                lazy_out = lazy_order.try_page({
                    "engine": sys.modules[__name__], "targets": scan_targets, "build_where": build_where,
                    "pass1": pass1, "sort": sort, "offset": offset, "limit": limit, "folder_set": folder_set,
                    "colliding": colliding, "folder_media": folder_media, "dbs": dbs, "q": q, "exact": exact,
                    "media": media, "db_epub": db_epub, "db_manga": db_manga, "abort_flag": abort_flag,
                    "search_workers": search_workers, "search_delay": search_delay,
                    "search_started": search_started, "cache_key": cache_key, "r_terms": r_terms,
                    "r_neg": r_neg, "neg_info": neg_info, "is_exact_phrase": is_exact_phrase,
                    "literal_terms": literal_terms, "bound": bound, "learn_mode": learn_mode,
                    "base_groups": base_groups, "clean_q": clean_q, "file": file,
                    "keep_text": learn_vocab is not None})
            except lazy_order.Fallback:
                lazy_out = None
            finally:
                if lazy_out is not None:
                    _lazy_step(abort_flag, "end")
                if abort_flag is not None and _LAZY_READS.get(id(abort_flag)) is entry:
                    _LAZY_READS.pop(id(abort_flag), None)
                if entry is not None and lazy_out is None:
                    # Not one the bands answer: the whole scan below, timed as before. Its share read goes on
                    # from the count's last shown, over what is left: it went back to 0% as the scan began
                    entry["phase"] = "query"
                    entry["share_floor"] = entry.get("shown_share", 0.0)
        if lazy_out is not None:
            cached = {"lazy": True}
            cached_page = lazy_out[0]

        if cached is None and computing is not None:
            computing.append(_computing_enter())
        scan_raw_lines = set() if scan_only else None
        total_seen = 0
        parallel_ok = (not scan_only and search_workers > 1 and sort != "chrono"
                       and runs is None and not file)
        deadline = search_started + search_delay
        for table_name, db_conn, m_type in (scan_targets if cached is None else ()):
            if db_conn is None: continue
            if abort_flag and abort_flag[0]:
                return ([], set(), 0) if scan_only else ([], {}, 0, [], False)
            wheres, where_params, _ = build_where(table_name)
            if entry is not None:
                entry["table"], entry["table_start"] = table_name, time.monotonic()
                entry["pass_done"] = entry["pass_base"] = 0
                entry["workers"] = 1
                entry["parallel_start"] = None
                entry["parallel_base"] = 0
                entry["parallel_first_done"] = 0
                entry["merge_start"] = None

            where_clause = f"WHERE ({' AND '.join(wheres)})"
            cols = _scan_columns(db_conn, table_name, bool(r_terms))
            plain_cols = cols
            target_folders = (_media_raw_folders(folder_set, m_type, folder_media) if (folder_set and not scan_only)
                              else ({split_folder_key(f)[1] for f in folder_set} if folder_set else None))
            f_filter = target_folders if runs is not None else None
            m_runs = runs.get(m_type) if isinstance(runs, dict) else (runs if m_type == "epub" else None)
            run_clause, run_params = where_clause, where_params
            if m_runs is not None and table_name in leads:
                run_wheres, run_params, _ = build_where(table_name, (_SLICE_LO, _SLICE_HI))
                run_clause = f"WHERE ({' AND '.join(run_wheres)})"
            table_workers =search_workers if search_workers > 1 and not _small_table(db_conn, table_name) else 1
            table_parallel = parallel_ok and table_workers > 1
            # No handoff in the middle of a 時系列順 scan: the workers started over and threw its work
            # away. A later table still starts on them once the deadline has passed.
            try:
                chrono_parallel = None
                if not scan_only and q and sort == 'chrono' and table_workers > 1 and not file and time.monotonic() >= deadline:
                    chrono_parallel = _parallel_chrono_runs(db_conn,table_name,m_type,q,exact,seed,m_runs,target_folders,search_workers,abort_flag,entry,ruby_only,learn)
                if chrono_parallel is not None:
                    lean, seen = chrono_parallel
                elif m_runs is None:
                    if table_parallel and time.monotonic() >= deadline:
                        merged = _parallel_scan_remainder(
                            db_conn, table_name, m_type, q, sort, exact, seed, 1, [],
                            set(), search_workers, abort_flag, entry, ruby_only, learn)
                        if merged is None and abort_flag and abort_flag[0]:
                            return [], {}, 0, [], False
                        if merged is not None:
                            lean, seen = merged
                        else:
                            lean, seen = _scan_rows(db_conn, cols, where_clause, where_params,
                                                    sort, m_type, pass1, abort_flag, entry,
                                                    folder_filter=f_filter)
                    else:
                        split_state = {"deadline": deadline} if table_parallel else None
                        lean, seen = _scan_rows(db_conn, cols, where_clause, where_params, sort,
                                                m_type, pass1, abort_flag, entry,
                                                raw_lines=scan_raw_lines, split_state=split_state,
                                                folder_filter=f_filter)
                        if split_state is not None and "next_rowid" in split_state:
                            if entry is not None:
                                entry["pass_done"] = seen
                            merged = _parallel_scan_remainder(
                                db_conn, table_name, m_type, q, sort, exact, seed,
                                split_state["next_rowid"], lean,
                                split_state["raw_lines"], search_workers, abort_flag, entry, ruby_only, learn)
                            if merged is None and abort_flag and abort_flag[0]:
                                return [], {}, 0, [], False
                            if merged is not None:
                                lean, tail_seen = merged
                                seen += tail_seen
                            else:
                                lean, seen = _scan_rows(db_conn, cols, where_clause,
                                                        where_params, sort, m_type, pass1,
                                                        abort_flag, entry,
                                                        folder_filter=f_filter)
                else:
                    lean, seen = _scan_runs(db_conn, cols, run_clause, run_params, m_runs, table_name,
                                            sort, m_type, pass1, abort_flag, entry,
                                            folder_filter=f_filter)
            except sqlite3.OperationalError as e:
                if "interrupted" in str(e):
                    raise
                if index_busy(e) or not fts_query_error(e):
                    raise
                print(f"search: {table_name} MATCH failed ({e}); retried as LIKE", file=sys.stderr)
                fallback_wheres = ["line LIKE ? ESCAPE char(92)"]
                fallback_params = [f"%{like_escape(media_query(clean_q, m_type))}%"]
                for n in neg_info:
                    fallback_wheres.append("instr(line, ?) = 0")
                    fallback_params.append(n['term'])
                if file:
                    fallback_wheres.append("file = ?")
                    fallback_params.append(file)
                if scan_bounds is not None:
                    fallback_wheres.append(f"{table_name}.rowid BETWEEN ? AND ?")
                    fallback_params.extend(scan_bounds)
                fb_clause = f"WHERE ({' AND '.join(fallback_wheres)})"
                try:
                    if m_runs is not None:
                        lean, seen = _scan_runs(db_conn, plain_cols, fb_clause, fallback_params, m_runs, table_name,
                                                sort, m_type, pass1, abort_flag, entry,
                                                folder_filter=f_filter)
                    else:
                        lean, seen = _scan_rows(db_conn, plain_cols, fb_clause, fallback_params, sort, m_type,
                                                pass1, abort_flag, entry,
                                                raw_lines=scan_raw_lines, folder_filter=f_filter)
                except sqlite3.OperationalError as e2:
                    if "interrupted" in str(e2) or index_busy(e2):
                        raise
                    print(f"search: {table_name} LIKE failed too ({e2})", file=sys.stderr)
                    lean, seen = [], 0
                except Exception as e2:
                    print(f"search: {table_name} LIKE failed too ({e2!r})", file=sys.stderr)
                    lean, seen = [], 0
            if lean is None:
                return ([], set(), 0) if scan_only else ([], {}, 0, [], False)
            total_seen += seen
            valid_results.extend(lean)
            if entry is not None:
                spent = time.monotonic() - entry["table_start"]
                entry["sql_seconds"][table_name] = spent
                entry["table_runs"][table_name] = (spent, entry.get("parallel_start") is not None, seen)
                alone = not (computing and computing[-1]["shared"])
                if alone:
                    _learn_table_row(sort, table_name, "reading" if r_terms or r_neg else
                                     "match" if "MATCH" in wheres[0] else "like",
                                     entry.get("parallel_start") is not None, spent, seen)
                if r_terms or r_neg:
                    _learn_cost("reading", spent, seen, alone=alone, workers=entry.get("workers", 1), min_rows=2000)
                elif "MATCH" in wheres[0]:
                    _learn_cost(table_name, spent, seen, alone=alone, workers=entry.get("workers", 1))

    if entry is not None:
        _learn_worker_ratio(entry)
    if scan_only:
        return valid_results, scan_raw_lines, total_seen

    results = []
    global_total = 0

    if entry is not None:
        entry["phase"] = "finalize"
        entry["finalize_start"] = time.monotonic()
    if sort == "desc":
        valid_results.sort(key=lambda x: x[_LEAN_CHARS], reverse=True)
    elif sort == "asc":
        valid_results.sort(key=lambda x: x[_LEAN_CHARS], reverse=False)
    elif sort == "random":
        (random.Random(seed) if seed is not None else random).shuffle(valid_results)
    elif sort == "chrono":
        if dbs.get('subs') is not None:
            _subs_media_order(valid_results, dbs['subs'])
        if dbs.get('custom') is not None:
            _custom_source_order(valid_results, dbs['custom'])
    else:
        valid_results.sort(key=lambda x: x[_LEAN_SCORE], reverse=True)
    if cached is None and learn_mode == 'first' and sort != "recommended":
        valid_results = ([x for x in valid_results if x[_LEAN_SCORE] > 0.5]
                         + [x for x in valid_results if -0.5 <= x[_LEAN_SCORE] <= 0.5]
                         + [x for x in valid_results if x[_LEAN_SCORE] < -0.5])
    if cached is None:
        cached = _result_entry(valid_results)
        valid_results = None
        _result_cache_put(cache_key, cached)
        _result_flight_release(held)
        if folder_set:
            names = cached["folders"]
            matched_fi = {fi for fi, (m, raw) in enumerate(names)
                          if _matches_folder_set(m, raw, folder_set, colliding)}
            cached_sel = [i for i, fi in enumerate(cached["fidx"]) if fi in matched_fi]
        else:
            cached_sel = range(len(cached["rowid"]))
        cached_page = _result_cache_page(cached, cached_sel[offset:offset + limit], targets,
                                         keep_text=learn_vocab is not None) or []
    if entry is not None:
        entry.update(phase="render", render_start=time.monotonic(), render_rows=len(cached_page or ()))
        with _SEARCH_PROGRESS_LOCK:
            entry["render_alone"] = len(_SEARCH_PROGRESS) == 1
        if lazy_out is None:
            _finish_learn(entry)
    paginated_chunk = cached_page
    if q and lazy_out is not None:
        folder_counts, n_valid = lazy_out[1], lazy_out[2]
    else:
        folder_counts = {}
        for (m_type, raw), n in cached["folder_counts"].items():
            k = format_folder_key(m_type, raw, colliding)
            folder_counts[k] = folder_counts.get(k, 0) + n
        n_valid = len(cached_sel)

    hl_by_media = {}
    custom_ids = [r["rowid"] for r in paginated_chunk if r.get("media_type") == 'custom']
    if custom_ids:
        from aobana.search.custom import custom_lines_of, decorate_result
        custom_lines = custom_lines_of(dbs['custom'], custom_ids) if dbs.get('custom') is not None else {}
    for row_dict in paginated_chunk:
        if abort_flag and abort_flag[0]:
            return [], {}, 0, [], False
            
        row_dict["title"] = title_of(row_dict.get("media_type"), row_dict["file"], db_subs, db_epub)
        line = row_dict["line"]
        m_type = row_dict.get("media_type") or "subs"
        if learn_vocab is not None:
            clean = row_dict.pop("clean_text", "") or ""
            i1, known, total, _ = iplusone.classify(iplusone.row_units(row_dict.get("base_forms"), clean, m_type),
                                                    learn_target, learn_vocab, target_known, row_typed,
                                                    row_dict.get("readings") or "", clean)
            row_dict["knowledge"] = {"known": known, "total": total, "i1": i1}
        hl = hl_by_media.get(m_type)
        if hl is None:
            hl = hl_by_media[m_type] = query_highlight_args(q, m_type)
        if m_type != 'custom' or not decorate_result(row_dict, dbs['custom'], hl, custom_lines):
            row_dict["display_line"] = highlight_and_furigana(line, hl["content_bases"], hl["q"], mark=False, bold=True, base_groups=hl["base_groups"], readings=hl["readings"], reading_terms=hl["reading_terms"], mark_guessed=True, work=work_key(row_dict.get("media_type") or "subs", row_dict["file"]))
        results.append(row_dict)
    add_manga_pages(results, db_manga)
    add_audio_times(results, dbs.get('audio'))

    if q:
        global_counts = folder_counts
        all_folders = sorted(global_counts.keys(), key=lambda f: global_counts[f], reverse=True)
        global_total = sum(global_counts.values())
    else:
        global_total = get_db_total(dbs, db_epub, media, db_manga)
    has_more = (offset + limit) < n_valid
    if entry is not None:
        _render_learn(entry)
    return results, global_counts, global_total, all_folders, has_more


def reset_caches():
    _retire_search_pool()
    drop_lexicon()
    GLOBAL_BOOK_TITLES.clear()
    GLOBAL_BOOK_HEADS.clear()
    GLOBAL_BOOK_AUTHORS.clear()
    GLOBAL_TITLES.clear()
    GLOBAL_MANGA_TITLES.clear()
    GLOBAL_DB_TOTALS.clear()
    GLOBAL_FOLDER_COUNTS.clear()
    _LEN_BYTES.clear()
    from aobana.search import lazy_order
    lazy_order.reset()
