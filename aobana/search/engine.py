
import bisect
import concurrent.futures
import functools
import itertools
import json
import math
import multiprocessing
import random
import re
import sqlite3
import sys
import threading
import time
import unicodedata
from concurrent.futures.process import BrokenProcessPool
from operator import itemgetter
from pathlib import Path
from aobana import media as _registry
from aobana.indexing.subtitle_ruby import has_native_ruby

from aobana.utils import (
    KANJI_CHARS, count_rows, fold_compat, fts_query_error, has_line_lengths, has_token_lengths, index_busy,
    katakana_to_hiragana, media_has, parse_media, quoted_split, read_before_fold, reraise_interrupted,
    end_with_parent, token_surfaces, track_pool,
)
from aobana.search.furigana import (
    _TOKEN_PAREN_RE, bound_auxiliary, calculate_display_length, detect_script, drawn_ruby_re, drop_lexicon,
    forget_lexicon_memo, highlight_and_furigana, holds_misread, line_analysis, read_stored,
    tagger, token_base, work_key,
)
from aobana.search.reading import (
    literal_equal_terms, own_work_readings, parse_reading_terms, prefilter_keys, reading_star_inside,
    reading_star_alone, reading_star_reading, row_matches, ruby_only_cannot_match, whole_words_read,
)
from aobana.search.titles import (
    GLOBAL_BOOK_AUTHORS, GLOBAL_BOOK_HEADS, GLOBAL_BOOK_TITLES, GLOBAL_MANGA_TITLES, GLOBAL_TITLES, get_sort_key,
    load_book_authors, title_of,
)
from aobana.search import iplusone, kanji_forms, wildcard
from aobana.search.result_cache import (
    _LEAN_CHARS, _LEAN_FOLDER, _LEAN_LINE, _LEAN_MEDIA, _LEAN_ROWID, _LEAN_SCORE, _MEDIA_NAMES,
    _result_cache_get, _result_cache_key, _result_cache_page, _result_cache_put, _result_entry, list_name,
    _result_folder, db_fingerprint, format_folder_key, split_folder_key, take_turns, turn_keys, TURN_SORTS,
)
from aobana.search.media_tab import (
    _BACKGROUND_READERS, _BACKGROUND_READERS_LOCK, _media_library_cached,
)
from aobana.search.progress import (
    _ABORTED, _audio_only_now, _audio_only_search, _computing_enter, _computing_exit, _file_lookup,
    _finish_learn, _in_slice, _LAZY_READS, _lazy_step, _learn_cost, _learn_table_row, _learn_worker_ratio,
    HEARD, reader_target, _render_learn, _result_flight_join, _result_flight_release, _SEARCH_PROGRESS,
    search_progress, _SEARCH_PROGRESS_LOCK, _search_targets, _SLICE_HI, _SLICE_LO, _work_page_now,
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
    # One read of the cache: reset_caches may clear it between a test and a read
    known = GLOBAL_DB_TOTALS.get(key)
    if known is not None:
        return known
    lib = _media_library_cached(key[1])
    if lib is not None:
        total = sum(it["lines"] for it in lib if media_has(media, it["media"]))
        GLOBAL_DB_TOTALS[key] = total
        return total

    total, failed = 0, False
    if media_has(media, 'subs') and db_subs is not None:
        try:
            total += count_rows(db_subs, "subtitles")
        except Exception as e:
            reraise_interrupted(e)
            failed = True
    if media_has(media, 'epub') and db_epub is not None:
        try:
            total += count_rows(db_epub, "epubs")
        except Exception as e:
            reraise_interrupted(e)
            failed = True
    if media_has(media, 'manga') and db_manga is not None:
        try:
            total += count_rows(db_manga, "manga")
        except Exception as e:
            reraise_interrupted(e)
            failed = True

    for m in sorted(_CUSTOM_MEDIA):
        if media_has(media, m) and dbs.get(m) is not None:
            try:
                total += count_rows(dbs[m], _registry.TABLE[m])
            except Exception as e:
                reraise_interrupted(e)
                failed = True
    if media_has(media, 'audio') and dbs.get('audio') is not None:
        try:
            total += count_rows(dbs['audio'], 'audio')
        except Exception as e:
            reraise_interrupted(e)
            failed = True
    # A count that failed (a busy or broken index) gives this search its part, never the cache
    if not failed:
        GLOBAL_DB_TOTALS[key] = total
    return total


def folder_prefix_where(col: str, folder: str):
    prefixes = (folder + "\\", folder + "/")
    return (f"(({col} >= ? AND {col} < ?) OR ({col} >= ? AND {col} < ?))",
            [x for pre in prefixes for x in (pre, pre + "\U0010ffff")])


def like_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


_SUBS_QUERY_FOLD = str.maketrans({"?": "？", "!": "！", "[": "（", "]": "）", "<": "＜", ">": "＞",
                                  ":": "：", "~": "～"})


# The media whose rows are Custom's shape (aobana/media.py): Custom, and each added medium `like` it
_CUSTOM_MEDIA = frozenset(m for m in _registry.CODED if _registry.shape(m) == 'custom')


def media_query(text: str, m_type) -> str:
    if m_type in _CUSTOM_MEDIA:
        from aobana.utils import CUSTOM_STR_REPLACEMENTS
        for old, new in CUSTOM_STR_REPLACEMENTS:
            text = text.replace(old, new)
        return text
    if m_type == 'audio':
        from aobana.indexing.audiobook_input import tidy
        return tidy(text) if text else text
    return text.translate(_SUBS_QUERY_FOLD) if text and (m_type or "subs") == "subs" else text


_AUDIO_PIECE_FOLD = str.maketrans({"?": "？", "!": "！"})


def wild_piece(text: str, m_type) -> str:
    text = media_query(text, m_type)
    if m_type == 'audio' and text and not any(c.isascii() and c.isalnum() for c in text):
        return text.translate(_AUDIO_PIECE_FOLD)
    return text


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


def _quoted_token(token):
    return len(token) > 2 and quoted_phrase(token)


def split_quoted_terms(query, exact=False):
    if exact or not query or not any(c in query for c in '"“”'):
        return query, ()
    tokens = quoted_split(query)
    if sum(1 for t in tokens if not (len(t) > 1 and t[0] in '-－')) <= 1:
        return query, ()
    keep, quoted = [], []
    for token in tokens:
        if _quoted_token(token):
            quoted.append(token[1:-1])
        else:
            keep.append(token)
    return ' '.join(keep), tuple(quoted)


def without_quoted(query, quoted):
    if not quoted:
        return query
    return ' '.join(t for t in quoted_split(query) if not (_quoted_token(t) and t[1:-1] in quoted))


class QuotedTerm(str):
    pass


def split_negated_terms(query: str):
    tokens = quoted_split(query)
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
    # A run of dashes is one ―, in the line and in the query (wildcard.DASHES)
    if any(wildcard.has_dash(b) for g in groups for b in g):
        words = _dash_run_words(words)
        groups = [_dash_run_bases(g) for g in groups]
    for group in groups:
        n = len(group)
        if any(all(token_base(w) == base or w['surface'] == base
                   for w, base in zip(words[i:i+n], group))
               for i in range(len(words)-n+1)):
            return True
    return False


def _all_dashes(text):
    return bool(text) and all(c in wildcard.DASHES for c in text)


def _dash_run_words(words):
    out = []
    for w in words:
        if _all_dashes(w['surface']):
            if out and out[-1]['surface'] == '―' and out[-1].get('dash_run'):
                continue
            w = {**w, 'surface': '―', 'lemma': '―', 'dash_run': True}
        out.append(w)
    return out


def _dash_run_bases(group):
    out = []
    for b in group:
        if _all_dashes(b):
            if out and out[-1] == '―':
                continue
            b = '―'
        out.append(b)
    return out


def _aux_tokens(column):
    if '  ' not in column and column != ' ':
        return column.split(' ')
    if '\x00' not in column and '    ' not in column and column[0] != ' ' and column[-1] != ' ':
        return column.replace('   ', ' \x00 ').split(' ')
    return _space_tokens(column)


def wild_sql_terms(wild, wild_out):
    return (list(dict.fromkeys(wild))[:100],
            list(dict.fromkeys(t for t in wild_out if t.anywhere))[:100])


def bound_auxiliary_in_row(bound, base_forms, readings):
    if not base_forms or not readings:
        return None
    lemma, reading = bound
    if reading not in readings or lemma not in base_forms:
        return False
    bases, reads = _aux_tokens(base_forms), _aux_tokens(readings)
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


# The signs Unicode keeps among the kana: ・ ゠ ゛ ゜
_KANA_SIGNS = re.compile('[\u30fb\u30a0\u309b\u309c]')


def _is_symbol(pos, surface, alone=False):
    signs = bool(surface) and all(unicodedata.category(ch)[0] in 'SP' for ch in surface)
    if alone:
        surface = _KANA_SIGNS.sub('', surface)
    return (pos in ('補助記号', '空白') or signs) and not re.search(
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


def _query_chunks(q, forms=None):
    from aobana.search.kanji_forms import spellings
    for chunk in q.split():
        yield chunk, None
        if read_before_fold(chunk):
            yield chunk, 'tilde'
        for spelling in (spellings(chunk, forms) if forms is not None else ()):
            yield spelling, 'form'


def _learn_target(q):
    with tagger() as (tokenizer_obj, mode):
        words = tokenizer_obj.tokenize(q, mode)
        own = _own_lemma(q, words)
        if own is not words:
            form = own[0].normalized_form()
            return () if iplusone.is_grammar(form) else (form,)
    return iplusone.target_units(q)


@functools.lru_cache(maxsize=256)
def _analyze_query_cached(q, forms=None):
    content_bases = []
    sql_bases = []
    readings = []
    base_groups = []

    with tagger() as (tokenizer_obj, mode):
        words = tokenizer_obj.tokenize(q, mode)
    if words and all(_is_symbol(w.part_of_speech()[0], w.surface(), alone=True) for w in words):
        return (), (), (), ()

    script_type = detect_script(q)
    
    if script_type == 'katakana':
        hiragana_readings = []
        # One clause per word written apart, all of them needed: a space is AND here too
        for chunk in q.split():
            if chunk != q:
                with tagger() as (tokenizer_obj, mode):
                    words = tokenizer_obj.tokenize(chunk, mode)
            # The chunk as written, or Sudachi's words of it in their order: a word it cuts
            # (モーニングショー) is one phrase, never each piece alone; one word may be another
            # spelling (ニカ → 二化, コケ → こけ)
            alternatives = [[chunk]]
            for told in (words, _words_before_fold(chunk)):
                norms = [word.normalized_form() for word in told]
                if norms and norms != [chunk] and norms not in alternatives:
                    alternatives.append(norms)
            for word in words:
                kana = word.reading_form()
                if kana:
                    hiragana_readings.append(katakana_to_hiragana(kana))

            # Joined as written: a | in the query stays text in its phrase
            base_parts = [f'base_forms:{fts_phrase(" ".join(alt))}' for alt in alternatives]
            sql_bases.append(f'({" OR ".join(base_parts)})')
            for alt in alternatives:
                content_bases.extend(b for b in alt if b not in content_bases)
                base_groups.append(alt)
        readings = hiragana_readings
    else:
        for chunk, old in _query_chunks(q, forms):
            if old is None:
                at_chunk = len(sql_bases)
            # Another spelling only finds the candidates: pass 1 and the highlight read the line
            # folded (kanji_forms.fold_table), so the folded query's own words decide
            if old == 'form':
                kept_bases, kept_groups = len(content_bases), len(base_groups)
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
            if old == 'tilde':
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

                if old is None:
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
            if old == 'form':
                del content_bases[kept_bases:], base_groups[kept_groups:]
            if old and len(sql_bases) > at_chunk + 1:
                sql_bases[at_chunk:] = [f"({' OR '.join(dict.fromkeys(sql_bases[at_chunk:]))})"]

        if not content_bases:
            content_bases = readings
            if readings:
                phrase = fts_phrase(" ".join(readings))
                sql_bases = [f"({phrase})"]
                base_groups = [list(readings)]
            
    return tuple(content_bases), tuple(sql_bases), tuple(readings), tuple(tuple(g) for g in base_groups)


@functools.lru_cache(maxsize=256)
def spellings_widen(q, forms):
    table = kanji_forms.fold_table(forms)
    with tagger() as (tokenizer_obj, mode):
        def bases(text):
            return [w.normalized_form().translate(table) for w in _own_lemma(text, tokenizer_obj.tokenize(text, mode))]
        for chunk in q.split():
            own = bases(chunk)
            if any(bases(spelling) != own for spelling in kanji_forms.spellings(chunk, forms)):
                return True
    return False


def analyze_query(q, forms=None):
    cb, sb, rd, bg = _analyze_query_cached(q, forms)
    return list(cb), list(sb), list(rd), [list(g) for g in bg]

@functools.lru_cache(maxsize=256)
def excluded_sequence(term, media):
    if media in _CUSTOM_MEDIA:
        from aobana.indexing.custom_rows import analyze_tokens as analyze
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
    # A run of dash tokens as one ―, as the row's base_forms are read (wildcard.fold_dash_tokens)
    return tuple(dict.fromkeys(wildcard.fold_dash_tokens(s) for s in sequences if s))


def query_highlight_args(q, m_type="all", exact=False, ruby_only=False):
    _, terms, _, q_rest = parse_reading_terms(q, exact)
    pos_q, _ = split_negated_terms(q_rest)
    # `"食べて" 猫`: 食べて marked where it stands as written (split_quoted_terms)
    pos_q, quoted = split_quoted_terms(pos_q, exact)
    wild = []
    if not exact and not quoted_phrase(pos_q):
        pos_q, wild = wildcard.split_terms(pos_q)
    if quoted and not pos_q.strip() and not wild and not terms:
        pos_q, quoted = '"' + quoted[0] + '"', quoted[1:]
    clean_q = media_query(pos_q.strip('""“”'), m_type)
    # Folded as the search folds it, and the line too (`forms`, line_analysis), so 高橋 marks 髙橋
    forms = kanji_forms.search_forms(clean_q, exact or quoted_phrase(pos_q))
    if forms is not None:
        clean_q = clean_q.translate(kanji_forms.fold_table(forms))
    content_bases, _, readings, base_groups = analyze_query(clean_q) if clean_q else ([], [], [], [])
    # 完全一致 finds the phrase as written (exact_where's instr), so only the phrase as written is marked: its
    # lemma marked 食べる too in a line found for 食べて
    if exact or quoted_phrase(pos_q):
        content_bases, readings, base_groups = [], [], []
    return {"content_bases": content_bases, "q": clean_q, "base_groups": base_groups,
            "readings": readings, "reading_terms": terms or None, "forms": forms,
            "wild": [t.mapped(lambda s: wild_piece(s, m_type)) for t in wild] or None,
            "literals": [media_query(w, m_type) for w in quoted] or None,
            "exact": exact, "ruby_only": ruby_only}


def drawn_with_ruby(line, clean_text, media):
    return fold_compat(line) != clean_text or next(drawn_ruby_re(media).finditer(line), None) is not None


def reading_keys_held(terms, line, clean_text, row_readings, media, work, drawn=None):
    if drawn_with_ruby(line, clean_text, media) if drawn is None else drawn:
        return []
    joined = (row_readings or "").replace(" ", "")
    near = []
    for term in terms:
        keys = prefilter_keys(term)
        # Each spelling the search finds, as the full pass asks the work's ruby
        if not keys or any(own_work_readings(work, s) for s in term.spellings):
            continue
        if not any(k in joined for k in keys):
            if not holds_misread(clean_text, term.all_kanji):
                return False
            continue
        near.append((term, keys))
    return near


def reading_prefilter(terms, line, clean_text, row_readings, media, work, row_bases=None, lens=None, near=None):
    if near is None:
        near = reading_keys_held(terms, line, clean_text, row_readings, media, work)
    if not near:
        return near is not False
    surf = token_surfaces(clean_text, lens)
    if surf is None:
        return True
    reads, bases = _space_tokens(row_readings or ""), _space_tokens(row_bases or "")
    if len(reads) < len(surf) or len(bases) < len(surf):
        return True
    for term, keys in near:
        kanji, span = term.all_kanji, len(term.word) - 1
        at = [i for i, s in enumerate(surf) if not kanji.isdisjoint(s) or not kanji.isdisjoint(bases[i])]
        if at and not any(k in "".join(reads[max(0, i - span):i + span + 1]) for i in at for k in keys) \
                and not holds_misread(clean_text, term.all_kanji):
            return False
    return True


READING_PREFILTER = True


# 「…」上に向ける, 「あ…」なんだか
_AFTER_A_MARK_RE = re.compile(rf'[」』）！？!?。…](?=[{KANJI_CHARS}ぁ-ゖァ-ヺ])')


def stored_matches(terms, line, clean_text, row_readings, media, work, row_bases, lens, exact, drawn=None):
    if not STORED_MATCHES or not terms or (drawn_with_ruby(line, clean_text, media) if drawn is None else drawn):
        return None
    # The audiobook indexer reads a line with its cues' spaces in it (audiobook_indexer.analyze_tokens), so a word after a
    # mark can be cut and read another way than the line without them
    if media == 'audio' and _AFTER_A_MARK_RE.search(clean_text):
        return None
    reads, bases = _space_tokens(row_readings or ""), _space_tokens(row_bases or "")
    if not lens or len(reads) != len(lens) or len(bases) != len(lens):
        return None
    misread = any(holds_misread(clean_text, t.all_kanji) for t in terms)
    bracket = '（' in clean_text or '(' in clean_text
    if not misread and not bracket and 255 not in lens:
        ends = list(itertools.accumulate(lens))
        if ends[-1] == len(clean_text) and all(whole_words_read(t, clean_text, ends, reads, work) for t in terms):
            return True
    surfaces = token_surfaces(clean_text, lens)
    # 原子（アトム） is one word to Sudachi, cut at its bracket by the full pass
    if surfaces is None or bracket and any(len(s) > 1 and _TOKEN_PAREN_RE.search(s) for s in surfaces):
        return None
    words, at = [], 0
    for surface, read, base in zip(surfaces, reads, bases):
        end = at + len(surface)
        words.append({'surface': surface, 'lemma': base, 'reading': read, 'pos': '空白' if surface.isspace() else '',
                      'start': at, 'end': end})
        at = end
    doubt = False
    if misread:
        doubt = read_stored(clean_text, words, frozenset().union(*(t.all_kanji for t in terms)))
        if doubt is None:
            return None
    analysis = {'clean_text': clean_text, 'ruby_spans': [], 'words': words}
    if row_matches(analysis, terms, (), work, exact):
        return True
    return None if doubt or 'unsettled' in analysis else False


STORED_MATCHES = True


def _token_lens(rows, conns):
    out = {}
    for media, conn in conns.items():
        ids = [r["rowid"] for r in rows if (r.get("media_type") or "subs") == media]
        if not ids or conn is None or not has_token_lengths(conn):
            continue
        for j in range(0, len(ids), 500):
            part = ids[j:j + 500]
            out.update(((media, rowid), lens) for rowid, lens in conn.execute(
                f"SELECT rowid, lens FROM token_lengths WHERE rowid IN ({','.join('?' * len(part))})", part))
    return out


def line_text(clean_text, media):
    if media in _CUSTOM_MEDIA:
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
    ready = _KANJI_READY.get(key)
    if ready is None:
        if len(_KANJI_READY) > 16:
            _KANJI_READY.clear()
        from aobana.indexing import kanji_table
        # The value kept is the one returned, never read back: another search may clear the cache
        ready = _KANJI_READY[key] = kanji_table.ready(conn, table)
    return ready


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
    end_with_parent()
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
        _SEARCH_POOL = track_pool(concurrent.futures.ProcessPoolExecutor(
            max_workers=workers, mp_context=ctx,
            initializer=_init_scan_worker,
            initargs=(_SEARCH_POOL_CANCEL, _SEARCH_POOL_PROGRESS)))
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
        if abort_flag and abort_flag[0]:
            return None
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


def _row_store(conn, table):
    try:
        names = [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]
        stored = [r[1] for r in conn.execute(f"PRAGMA table_info({table}_content)")]
    except sqlite3.Error as error:
        reraise_interrupted(error)
        return None
    if not names or stored != ['id'] + [f'c{i}' for i in range(len(names))]:
        return None
    return (f"(SELECT id AS rowid, " + ", ".join(f"c{i} AS {n}" for i, n in enumerate(names))
            + f" FROM {table}_content) AS {table}")


def _lengths_ready(conn):
    key = db_fingerprint(conn)
    ready = _LENGTHS_READY.get(key)
    if ready is None:
        if len(_LENGTHS_READY) > 16:
            _LENGTHS_READY.clear()
        # The value kept is the one returned, never read back: another search may clear the cache
        ready = _LENGTHS_READY[key] = (has_line_lengths(conn), has_token_lengths(conn))
    return ready


def _scan_columns(conn, table, tokens=False, direct=False):
    chars, lens = _lengths_ready(conn)
    cols = f"{table}.rowid, line, file, clean_text, readings, base_forms"
    cols += ", line_lengths.chars" if chars else ", NULL"
    cols += ", token_lengths.lens" if tokens and lens else ", NULL"
    cols += f" FROM {(direct and _row_store(conn, table)) or table}"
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


def _source_index(conn, table, m_type):
    # (folder_runs, file_runs) for manga, Custom and audiobooks, cached once per database state
    key = (db_fingerprint(conn), m_type)
    got = _SOURCE_INDEX.get(key)
    if got is None:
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
            got = False
        else:
            # A folder's files next to each other in rowid order are one run: only gaps lie between
            folder_runs, file_runs, last = {}, {}, None
            for lo, hi, sid in spans:
                folder, file_key = names[sid]
                file_runs.setdefault(file_key, []).append([lo, hi, file_key])
                runs = folder_runs.setdefault(folder, [])
                if last == folder:
                    runs[-1][1] = hi
                    runs[-1][2] = min(runs[-1][2], file_key)
                else:
                    runs.append([lo, hi, file_key])
                last = folder
            got = (folder_runs, file_runs)
        if len(_SOURCE_INDEX) > 8:
            _SOURCE_INDEX.clear()
        _SOURCE_INDEX[key] = got
    return None if got is False else got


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
    got = _source_index(conn, table, m_type)
    if got is None:
        return None
    folder_runs, _ = got
    return _merge_runs([list(r) for f in folder_set for r in folder_runs.get(f, ())])


def _file_runs(conn, table, m_type, file):
    # One part's rowid runs (a chapter, episode, volume or file), so FTS5 reads that part alone
    if conn is None or not file:
        return None
    if m_type == "epub":
        from aobana import utils
        if not utils.has_chapters(conn):
            return None
        spans = [(lo, hi, f) for lo, hi, f in conn.execute(
            "SELECT first_rowid, last_rowid, file FROM chapters WHERE file = ?", (file,))]
        return _merge_runs(spans)
    if m_type == "subs":
        from aobana.indexing.source_ranges import ready
        if not ready(conn):
            return None
        spans = [(lo, hi, rel) for lo, hi, rel in conn.execute(
            "SELECT r.first_rowid, r.last_rowid, s.relpath FROM source_ranges r "
            "JOIN sources s ON s.id = r.source_id WHERE s.relpath = ?", (file,))]
        return _merge_runs(spans)
    if m_type == "audio":
        from aobana.search import audiobook
        span = audiobook.chapter_span(conn, file)
        if span:
            return [[span[0], span[1], file]]
        return [] if audiobook.source_of(conn, file) is None else None
    got = _source_index(conn, table, m_type)
    if got is None:
        return None
    _, file_runs = got
    return [list(r) for r in file_runs.get(file, ())]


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


def whole_titles(q, folder, file, learn):
    chosen = [folder] if isinstance(folder, str) else folder or ()
    return bool(not q and not file and learn and any(chosen) and learn.partition(':')[0] in iplusone.LEVELS)


def whole_heard(targets, folder_set, folder_media):
    if not _audio_only_now():
        return None
    heard = set()
    for _, conn, m_type in targets:
        names = _media_raw_folders(folder_set or (), m_type, folder_media) if conn is not None and HEARD.get(m_type) else ()
        if not names:
            continue
        from aobana.search.audiobook import heard_now
        if conn.execute('SELECT 1 FROM sources WHERE title IN (SELECT value FROM json_each(?)) '
                        'AND id IN (SELECT value FROM json_each(?)) LIMIT 1',
                        (json.dumps(sorted(names)), json.dumps(heard_now(conn)[0]))).fetchone():
            heard.add(m_type)
    return heard


def _search_key(q, sort, seed, media, exact, folder_set, file, targets, folder_media=None, ruby_only=False,
                learn=''):
    key = _result_cache_key(q, sort, seed, media, exact, None, file, targets, ruby_only, learn)
    whole = whole_titles(q, folder_set, file, learn)
    if not q and not whole:
        return key, None
    if file:
        runs_by_media = {}
        for table, conn, m_type in targets:
            if conn is None:
                continue
            m_runs = _file_runs(conn, table, m_type, file)
            if m_runs is None:
                return key, None
            runs_by_media[m_type] = m_runs
        return (key, runs_by_media) if runs_by_media else (key, None)
    if not folder_set:
        return key, None
    if folder_media is None:
        try:
            _, folder_media = _folder_list_for(targets)
        except Exception:
            folder_media = {}
    runs_by_media = {}
    heard = whole_heard(targets, folder_set, folder_media) if whole else None
    for table, conn, m_type in targets:
        if conn is None:
            continue
        m_folders = _media_raw_folders(folder_set, m_type, folder_media)
        if not m_folders or (heard and m_type not in heard):
            runs_by_media[m_type] = []
            continue
        if m_type == "epub":
            m_runs = _book_scope(targets, m_folders)
        else:
            m_runs = _source_runs(conn, table, m_type, m_folders)
        if m_runs is None:
            if whole:
                # Never under the whole library's key: only the chosen titles are read, by their names here
                runs_by_media = None
                break
            return key, None
        runs_by_media[m_type] = m_runs
    if not runs_by_media and not whole:
        return key, None
    scoped = _result_cache_key(q, sort, seed, media, exact, tuple(sorted(folder_set)), file, targets, ruby_only, learn)
    if whole:
        return scoped, runs_by_media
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


_CONTENT_COLUMNS = {}


def _content_column(conn, table, name):
    key = (db_fingerprint(conn), table)
    cols = _CONTENT_COLUMNS.get(key)
    if cols is None:
        if len(_CONTENT_COLUMNS) > 16:
            _CONTENT_COLUMNS.clear()
        cols = _CONTENT_COLUMNS[key] = [r[0] for r in conn.execute("SELECT name FROM pragma_table_info(?)", (table,))]
    return f"c{cols.index(name)}" if name in cols else ""


def is_reading_search(q, exact=False):
    return parse_reading_terms(q, exact)[1:3] != ((), ())


_CUSTOM_ORDER = {}


def _custom_source_order(rows, conn, media='custom'):
    at = [i for i, r in enumerate(rows) if r[_LEAN_MEDIA] == media]
    if len(at) < 2:
        return
    key = db_fingerprint(conn)
    table = _registry.TABLE[media]
    order = _CUSTOM_ORDER.get(key)
    if order is None:
        rank = {sid: n for n, (sid,) in enumerate(conn.execute('SELECT id FROM sources ORDER BY order_key, relpath'))}
        runs = sorted((first, rank.get(sid, len(rank))) for sid, first in
                      conn.execute(f'SELECT c0, min(id) FROM {table}_content GROUP BY c0'))
        order = ([f for f, _ in runs], [r for _, r in runs])
        # One order per Custom-shaped database
        if len(_CUSTOM_ORDER) > 4:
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


# 易しい順 and 難しい順: the sentences by their unknown words, from the known words in force
DIFFICULTY_SORTS = ("easy", "hard")
# Their top level: this many unknown words or more count as one level
DIFFICULTY_TOP = 5
DIFFICULTY_FIRST = 1000.0


def scan_sort(sort):
    return "chrono" if sort == "chrono_desc" else sort


def difficulty_as_recommended(learn=''):
    if learn and iplusone.resolve(learn)[0] in iplusone.LEVELS:
        return True
    return iplusone.current() is None


def _chosen_rows(cached, matched_fi, sort, parted=False):
    memo = cached.get("chosen")
    if memo is not None and memo[0] == matched_fi:
        return memo[1]
    fidx = cached["fidx"]
    sel = [i for i, fi in enumerate(fidx) if fi in matched_fi]
    if sort in TURN_SORTS:
        score, media, chars = cached["score"], cached["media"], cached["char_count"]
        order = take_turns(turn_keys(sort, [score[i] for i in sel], [chars[i] for i in sel], parted),
                           [_MEDIA_NAMES[media[i]] for i in sel], [fidx[i] for i in sel])
        sel = [sel[i] for i in order]
    cached["chosen"] = (matched_fi, sel)
    return sel


def _file_where(table_name, file, targets):
    if table_name == 'audio':
        from aobana.search import audiobook
        conn = next((c for t, c, _ in targets if t == 'audio'), None)
        span = audiobook.chapter_span(conn, file) if conn is not None else None
        if span:
            return f"{table_name}.rowid BETWEEN ? AND ?", list(span)
    return "file = ?", [file]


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
    failed = False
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
            elif m_type in _CUSTOM_MEDIA:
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
            failed = True
            print(f"search: {table_name}'s titles not read ({e})", file=sys.stderr)
        except Exception as e:
            if abort_flag and abort_flag[0]:
                raise sqlite3.OperationalError("interrupted")
            failed = True
            print(f"search: {table_name}'s titles not read ({e!r})", file=sys.stderr)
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
    # A medium whose titles could not be read is not kept: the next search reads them again
    if failed:
        return listed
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
    # 時系列順's reverse shares its scan and cache; only the pages are read from the end
    reverse_order = sort == "chrono_desc"
    sort = scan_sort(sort)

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
    # i+1 with titles chosen and no word: a search of their every sentence, 完全一致 and ルビのみ without a word to act on
    whole = whole_titles(q, folder, file, learn)
    if whole:
        exact = ruby_only = False
    # ♪ with no word: the list on the left keeps every title; which of the chosen ones are read is whole_heard's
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
    if not q and not whole:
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

    if not q and not whole:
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
        if target_media in _CUSTOM_MEDIA:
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
                    # One episode or volume by its own rows: `file` alone read the whole show's for it
                    own = [r for r in _file_runs(target_db, target_table, target_media, file) or ()
                           if any(lo <= r[0] and r[1] <= hi for lo, hi in bounds)]
                    if 0 < len(own) <= 250:
                        range_sql = " OR ".join("rowid BETWEEN ? AND ?" for _ in own)
                        range_params = [x for r in own for x in r[:2]]
                    where_clause, query_params = f"WHERE ({range_sql}) AND file = ?", range_params + [file]
                else:
                    where_clause, query_params = folder_where, folder_params

        # An audiobook chapter's row on its Media page asks for that chapter alone: one run of rows
        if target_media == 'audio' and file:
            from aobana.search import audiobook
            span = audiobook.chapter_span(target_db, file)
            if span:
                where_clause, query_params = "WHERE rowid BETWEEN ? AND ?", list(span)
                chapter_counts[(raw_folder, file)] = span[1] - span[0] + 1

        def cached_count(key, where, params):
            if key in chapter_counts:
                return chapter_counts[key]
            key = (key, fingerprint)
            # One read of the cache: reset_caches may clear it between a test and a read
            n = GLOBAL_FOLDER_COUNTS.get(key)
            if n is None:
                n = GLOBAL_FOLDER_COUNTS[key] = target_db.execute(f"SELECT COUNT(rowid) FROM {target_table} {where}", params).fetchone()[0]
            return n

        try:
            global_counts[folder] = cached_count(raw_folder, folder_where, folder_params)
            total_in_folder = cached_count((raw_folder, file), where_clause, query_params) if file else global_counts[folder]
            query = f"SELECT rowid, line, file, clean_text, readings, base_forms FROM {target_table} {where_clause} ORDER BY file ASC, rowid ASC LIMIT ? OFFSET ?"
            cur = target_db.execute(query, query_params + [limit, offset])
            rows = cur.fetchall()
            lines = None
            if target_media in _CUSTOM_MEDIA:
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
                if target_media not in _CUSTOM_MEDIA or not decorate_result(row_dict, target_db, {}, lines):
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
        if not exact and (reading_star_inside(q) or reading_star_reading(q) or reading_star_alone(q)):
            return [], {}, 0, [], False
        q_plain, r_terms, r_neg, q_rest = parse_reading_terms(q, exact)
        pos_q, neg_terms = split_negated_terms(q_plain)
        # `"食べて" 猫`: 食べて as written (an instr, here and in pass 1), the rest as always
        pos_q, quoted = split_quoted_terms(pos_q, exact)
        q_rest = without_quoted(q_rest, quoted)
        wild, wild_out = [], []
        if not exact:
            if not quoted_phrase(pos_q):
                pos_q, wild = wildcard.split_terms(pos_q)
            neg_terms, wild_out = wildcard.split_negated(neg_terms)
        if quoted and not pos_q.strip() and not wild:
            # Only quoted words: the first leads as the whole phrase does (its MATCH), the rest as instr
            pos_q, quoted = '"' + quoted[0] + '"', quoted[1:]
        literal_terms = literal_equal_terms(q_rest, exact) + quoted
        is_exact_phrase = exact or quoted_phrase(pos_q)
        wild_edges = any(t.needs_edges for t in wild + wild_out)
        clean_q = pos_q.strip('""“”')
        # Each kanji of a pair as its first form, in the query and in each line pass 1 reads
        forms = kanji_forms.search_forms(clean_q, is_exact_phrase)
        form_table = kanji_forms.fold_table(forms) if forms is not None else None
        if form_table:
            clean_q = clean_q.translate(form_table)
        # 検索の表記ゆれ's switches: one turned off drops a row whose word is written only in a way it
        # no longer allows (呑んだ for 飲む with 同じ語の別の漢字 off)
        form_on = kanji_forms.switches()
        strict = None if is_exact_phrase or not clean_q else kanji_forms.strict_words(clean_q, form_on)
        
        if not clean_q and not wild and not whole:
            return [], {}, 0, [], False

        if not scan_only and folder_set:
            in_media_folders = {f for f in folder_set if _folder_in_media(f, folder_media)}
            if not in_media_folders:
                return [], {f: 0 for f in folder_set}, None, list(all_folders_list), False
            folder_set = in_media_folders
        
        script_type = detect_script(clean_q)
        content_bases, sql_bases, readings, base_groups = analyze_query(clean_q, forms) if clean_q else ([], [], [], [])
        bound = None if is_exact_phrase or not clean_q else bound_auxiliary(clean_q)
        
        rest_clean, rest_query, term_queries = "", None, []
        if r_terms:
            rest_clean = split_negated_terms(q_rest)[0]
            if not is_exact_phrase:
                rest_clean = wildcard.split_terms(rest_clean)[0]
            rest_clean = rest_clean.strip('""“”')
            rest_forms = kanji_forms.search_forms(rest_clean, is_exact_phrase) if rest_clean else None
            if rest_forms is not None:
                rest_clean = rest_clean.translate(kanji_forms.fold_table(rest_forms))
            rest_query = analyze_query(rest_clean, rest_forms) if rest_clean else None
            content_bases = content_bases + sorted({l for t in r_terms for s in t.lemmas for l in s})
            term_queries = [(t.word, analyze_query(t.fold(t.word), t.old_forms), detect_script(t.word),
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
                    'audio_term': media_query(neg_clean, 'audio'),
                    'sequences': {} if isinstance(neg, QuotedTerm) else
                                 {kind: excluded_sequence(neg_clean, kind) for _, _, kind in targets},
                })
        
        global_counts = {}
        valid_results = []
        wild_any = bool(wild or wild_out)
        wild_rows = {m: ([t.mapped(lambda s, m=m: wild_piece(s, m)) for t in wild],
                         [t.mapped(lambda s, m=m: wild_piece(s, m)) for t in wild_out])
                     for m in ('subs', 'audio', 'other')}
        in_sql, out_sql = wild_sql_terms(wild, wild_out)
        wild_left = {m: ([t for o, t in zip(wild, w_in) if not (o.anywhere and o in in_sql)],
                         [t for o, t in zip(wild_out, w_out) if o not in out_sql])
                     for m, (w_in, w_out) in wild_rows.items()}

        quoted_memo = {}

        def quoted_by(m_type):
            got = quoted_memo.get(m_type)
            if got is None:
                kind = (m_type or 'subs') if m_type in (None, 'subs', 'audio') else 'other'
                got = quoted_memo[m_type] = [media_query(w, kind).replace('=', '＝') for w in quoted]
            return got

        def pass1(r, m_type):
            line, clean_text, row_readings, row_bases = r[1], r[3], r[4], r[5]
            subs = (m_type or 'subs') == 'subs'
            row_q = subs_q if subs else audio_q if m_type == 'audio' else clean_q
            m_line, m_clean = (line.translate(form_table), clean_text.translate(form_table)) if form_table else (line, clean_text)
            for n in neg_info:
                term = n['subs_term'] if subs else n['audio_term'] if m_type == 'audio' else n['term']
                if wildcard.written_in(term, clean_text) or wildcard.written_in(term, line):
                    return None
                for sequence in n['sequences'].get(m_type or 'subs', ()):
                    if (' ' + sequence + ' ') in (' ' + wildcard.fold_dash_tokens(row_bases or '') + ' '):
                        return None
            if quoted:
                # A quoted word as written, in the line as shown (Custom's hidden glosses left out)
                shown = line_text(clean_text, m_type).replace('=', '＝')
                if any(not wildcard.written_in(w, shown) for w in quoted_by(m_type)):
                    return None
            spread = 0
            if wild_any:
                if m_type in _CUSTOM_MEDIA:
                    w_in, w_out = wild_rows['other']
                else:
                    w_in, w_out = wild_left[m_type if m_type in ('subs', 'audio') else 'other']
                if w_in or w_out:
                    text = line_text(clean_text, m_type)
                    edges = wildcard.edges_of(text, r[7]) if wild_edges else None
                    for t in w_in:
                        size = wildcard.spread(t, text, edges)
                        if size is None:
                            return None
                        spread += size
                    if any(wildcard.matches(t, text, edges) for t in w_out):
                        return None
            if bound and bound_auxiliary_in_row(bound, row_bases, row_readings) is False:
                return None
            # A kana query the line writes in katakana (a word, a ruby's reading) passes as written there:
            # れーるがん keeps ｜超電磁砲(レールガン), as らーめん, one piece to Sudachi, keeps ラーメン
            if (not r_terms and not is_exact_phrase and ' ' not in clean_q
                    and any(len(g) > 1 for g in base_groups)
                    and not wildcard.written_in(row_q, m_clean if m_type in _CUSTOM_MEDIA else m_line)
                    and not (script_type == 'hiragana' and wildcard.written_in(
                        row_q, katakana_to_hiragana(m_clean if m_type in _CUSTOM_MEDIA else m_line)))
                    and not drawn_sequence_matches(m_line, base_groups, work_key(m_type or 'subs', r[2]))):
                return None
            # 完全一致 finds its phrase in either width, so each row it keeps is exact. The SQL reads
            # Custom's hidden glosses too: a line that holds the phrase in one alone does not show it
            if is_exact_phrase:
                is_exact = wildcard.written_in(row_q.replace('=', '＝'), line_text(m_clean, m_type).replace('=', '＝'))
                if not is_exact and not r_terms:
                    return None
            else:
                is_exact = wildcard.fold_dashes(row_q) in wildcard.fold_dashes(line_text(m_clean, m_type))
            if not is_exact and readings:
                if row_readings and q_reading in row_readings.replace(" ", ""):
                    is_exact = True
            if len(row_q) > 0 and not is_exact:
                for cb in content_bases:
                    if cb in m_clean or (row_readings and cb in row_readings) or (row_bases and cb in row_bases):
                        break
                else:
                    # Ａ and A are one word to Sudachi, so the query as typed counts in either width.
                    # And a run of dashes as one: こんなの―― keeps こんなの──
                    if (not wildcard.written_in(row_q, line_text(m_clean, m_type))
                            and not (m_clean != clean_text and kanji_forms.folded_holds(line_text(m_clean, m_type), content_bases))):
                        return None
            if strict and not kanji_forms.spelling_kept(line_text(clean_text, m_type), strict, form_on):
                return None
            if r_terms or r_neg:
                work = work_key(m_type or "subs", r[2])
                near = drawn = None
                if r_terms:
                    drawn = drawn_with_ruby(line, clean_text, m_type or "subs")
                    if READING_PREFILTER:
                        near = reading_keys_held(r_terms, line, clean_text, row_readings, m_type or "subs", work, drawn)
                        if near is False:
                            return None
                if (ruby_only and r_terms and READING_PREFILTER
                        and ruby_only_cannot_match(r_terms, line, m_type or "subs", work)):
                    return None
                known = None if r_neg or ruby_only else stored_matches(
                    r_terms, line, clean_text, row_readings, m_type or "subs", work, row_bases, r[7], is_exact_phrase, drawn)
                if known is None:
                    if near and not reading_prefilter(r_terms, line, clean_text, row_readings, m_type or "subs", work,
                                                      row_bases, r[7], near):
                        return None
                    known = row_matches(line_analysis(line, work), r_terms, r_neg, work, is_exact_phrase, ruby_only)
                if not known:
                    return None
            native = subs and has_native_ruby(line)
            char_count = r[6] if r[6] is not None and not native else calculate_display_length(line, m_type or "subs")
            fkey = (m_type, r[2])
            folder_name = folder_memo.get(fkey)
            if folder_name is None:
                folder_name = folder_memo[fkey] = _result_folder(m_type, r[2])
            score = (_SCORE_BY_LENGTH[char_count] if 0 <= char_count < len(_SCORE_BY_LENGTH)
                     else sentence_score(line, row_q, False, char_count))
            if spread:
                score -= wildcard.GAP_STEP * spread
            return (line, r[0], m_type, folder_name, score + 0.5 if is_exact else score, char_count)
        folder_memo = {}
        q_reading = "".join(readings)
        subs_q = media_query(clean_q, 'subs')
        # An audiobook's lines are tidied (audiobook_input.tidy): ? and ! beside Japanese are full-width
        audio_q = media_query(clean_q, 'audio')

        learn_mode = learn_vocab = learn_target = row_typed = row_kana = None
        target_known = False
        r_star = (r_terms[0] if len(r_terms) == 1 and not r_neg and not is_exact_phrase and not wild_any
                  and not rest_clean and (r_terms[0].start_edge or r_terms[0].end_edge) else None)
        one_word = (not (r_neg or is_exact_phrase or wild_any or r_star or quoted) and len(r_terms) <= 1
                    and ' ' not in clean_q.strip())
        # The pattern's own reading beside it (`*国 国＝こく`) is still that one word
        r_same = (len(r_terms) == 1 and not (r_terms[0].start_edge or r_terms[0].end_edge) and len(wild) == 1
                  and not rest_clean and wildcard.fold(r_terms[0].word, wild[0].old_forms) in wild[0].pieces[0])
        learn_pattern = (wild[0] if len(wild) == 1 and len(wild[0].pieces) == 1 and (r_same or not clean_q and not r_terms)
                         and not r_neg and not quoted and iplusone.WORD.search(wild[0].pieces[0])
                         else (wildcard.WildTerm((wildcard.fold(r_star.word, r_star.old_forms),),
                                                 not r_star.start_edge, not r_star.end_edge, r_star.old_forms)
                               if r_star is not None else None))
        if not learn and (one_word or learn_pattern) and (not scan_only or sort in DIFFICULTY_SORTS):
            # A worker under 易しい順 / 難しい順 scores its rows as the page counts them
            learn_vocab = iplusone.current()
            learn_target = _learn_target(clean_q) if learn_vocab is not None and one_word else None
            if not (learn_target or (learn_pattern and learn_vocab is not None)):
                learn_vocab = learn_target = None
        if learn:
            learn_mode, learn_vocab = iplusone.resolve(learn)
            if one_word and not whole:
                learn_target = _learn_target(clean_q)
            if not (learn_target or learn_pattern or whole):
                learn_mode = learn_vocab = None
        if learn_target:
            if not r_terms:
                row_typed = iplusone.typed_reading(clean_q, learn_target)
                # Typed in kana, a line that writes the word in kanji holds it too (とまる: 止まる, 泊まる)
                row_kana = iplusone.typed_kana(clean_q, learn_target)
            target_known = learn_vocab.knows(learn_target)
        if learn:
            if info is not None:
                info["learn"] = {"mode": learn_mode or "off", "unsupported": learn_mode is None,
                                 "target_known": target_known, "pattern": learn_pattern is not None,
                                 "titles": whole}
            if learn_mode is None:
                learn = ''
        def pattern_words(row_bases, clean, m_type, lens):
            term = (wild_rows[m_type if m_type in ('subs', 'audio') else 'other'][0][0]
                    if wild else learn_pattern.mapped(lambda s: wild_piece(s, m_type)))
            return wildcard.words_of(term, line_text(clean, m_type), token_surfaces(line_text(clean, m_type), lens),
                                     (row_bases or '').split())

        def row_learn(units, row_bases, clean, row_readings, m_type, lens, only=False):
            if whole:
                return iplusone.analyze_line(units, learn_vocab) + (False,)
            if learn_pattern is None and not learn_target:
                return iplusone.analyze(units, (), learn_vocab, target_known=False) + (False,)
            others = iplusone.same_kana(units, row_readings, learn_target, row_kana) if row_kana else ()
            if others:
                return iplusone.classify_kana(units, learn_target, others, learn_vocab, target_known, row_typed,
                                              row_readings, clean, stop_at=1 if only else None)[0]
            if learn_pattern is None:
                return iplusone.classify(units, learn_target, learn_vocab, target_known, row_typed,
                                         row_readings, clean, stop_at=(1 if target_known else 0) if only else None)
            words = pattern_words(row_bases, clean, m_type, lens)
            return iplusone.classify_words(units, words, learn_vocab, row_readings, clean, only)

        def row_level(units, row_bases, clean, row_readings, m_type, lens):
            others = iplusone.same_kana(units, row_readings, learn_target, row_kana) if row_kana else ()
            if any(iplusone.matches_level(learn_mode, units, one, learn_vocab, learn_vocab.knows(one)) for one in others):
                return True
            if learn_pattern is None:
                return iplusone.matches_level(learn_mode, units, learn_target, learn_vocab, target_known,
                                              row_typed, row_readings, clean)
            words = pattern_words(row_bases, clean, m_type, lens)
            return iplusone.matches_level_words(learn_mode, units, words, learn_vocab, row_readings, clean)

        def row_marks(units, row_bases, clean, row_readings, m_type, lens):
            if learn_pattern is None and not learn_target:
                return iplusone.unknown_forms(units, (), learn_vocab)
            others = iplusone.same_kana(units, row_readings, learn_target, row_kana) if row_kana else ()
            if others:
                one = iplusone.classify_kana(units, learn_target, others, learn_vocab, target_known, row_typed,
                                             row_readings, clean)[1]
                return iplusone.row_unknown(units, one, learn_vocab, row_typed if one == learn_target else None,
                                            row_readings, clean)
            if learn_pattern is None:
                return iplusone.row_unknown(units, learn_target, learn_vocab, row_typed, row_readings, clean)
            words = pattern_words(row_bases, clean, m_type, lens)
            return iplusone.row_unknown_words(units, words, learn_vocab, row_readings, clean)

        want_lens = bool(r_terms) or wild_edges or (learn_pattern is not None
                                                    and (learn_mode is not None or sort in DIFFICULTY_SORTS))
        if learn_mode is not None:
            plain_pass1 = pass1
            grouped = sort == "recommended"

            def pass1(r, m_type):
                if whole:
                    units = iplusone.row_units(r[5], r[3], m_type or 'subs', r[1])
                    return plain_pass1(r, m_type) if iplusone.matches_level_line(learn_mode, units, learn_vocab) else None
                got = plain_pass1(r, m_type)
                if got is None:
                    return None
                units = iplusone.row_units(r[5], r[3], m_type or 'subs', r[1])
                if learn_mode in iplusone.LEVELS and learn_mode != 'only':
                    if not row_level(units, r[5], r[3], r[4], m_type, r[7]):
                        return None
                    return got
                if learn_mode == 'only':
                    if not row_learn(units, r[5], r[3], r[4], m_type, r[7], only=True)[0]:
                        return None
                    return got
                i1, known, total, other = row_learn(units, r[5], r[3], r[4], m_type, r[7])
                if grouped:
                    score = iplusone.first_score(sentence_score(got[_LEAN_LINE], '', False, got[_LEAN_CHARS]),
                                                 i1, known, total, other)
                else:
                    score = 1.0 if i1 else -1.0 if other else 0.0
                return got[:_LEAN_SCORE] + (score,) + got[_LEAN_SCORE + 1:]

        if sort in DIFFICULTY_SORTS:
            if learn_vocab is None:
                learn_vocab = iplusone.current()
            if learn_vocab is None or learn_mode in iplusone.LEVELS:
                # No known words, or a level (its sentences share one count of unknown words, so
                # 既知語なし would order by size alone): おすすめ's order, the pick kept on screen
                sort = "recommended"
            else:
                # i+1 を優先 works here as on every named order: the i+1 lines ahead, the lines that
                # write the word as another reading last, each part in the difficulty order
                first = learn_mode == 'first'
                diff_pass1, harder = (plain_pass1 if first else pass1), sort == "hard"

                def pass1(r, m_type):
                    got = diff_pass1(r, m_type)
                    if got is None:
                        return None
                    units = iplusone.row_units(r[5], r[3], m_type or 'subs', r[1])
                    i1, known, total, other = row_learn(units, r[5], r[3], r[4], m_type, r[7])
                    level = min(total - known, DIFFICULTY_TOP)
                    score = (level if harder else -level) * 10.0 + sentence_score(got[_LEAN_LINE], '', False,
                                                                                    got[_LEAN_CHARS])
                    if first:
                        score += DIFFICULTY_FIRST if i1 else -DIFFICULTY_FIRST if other else 0.0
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

        heard = whole_heard(targets, folder_set, folder_media) if whole else None
        unheard = heard is not None and not heard
        cache_key, runs = _search_key(q, sort, seed, media, exact, folder_set, file, targets, folder_media, ruby_only, learn)
        if info is not None:
            info["list"] = list_name(cache_key)
        if scan_only:
            cache_key = None
            runs = None
        scan_targets = targets
        if runs is not None or whole:
            scan_targets = [t for t in targets if t[1] is not None
                            and (runs.get(t[2]) if file else _media_raw_folders(folder_set or (), t[2], folder_media))
                            and not (heard and t[2] not in heard)]
            # Of whole titles there are no other titles' counts to ask for
            if info is not None and not whole:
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
                cached_sel = _chosen_rows(cached, matched_fi, sort, learn_mode == 'first')
            else:
                cached_sel = range(len(cached["rowid"]))
            if reverse_order:
                cached_sel = cached_sel[::-1]
            cached_page = _result_cache_page(cached, cached_sel[offset:offset + limit], targets,
                                             keep_text=learn_vocab is not None)
        if cached_page is None:
            cached = None

        kanji_ok = ({t: c is not None and _kanji_ready(c, t) for t, c, _ in targets} if r_terms or wild else {})
        leads = {}

        def kanji_lead(table_name, wheres, where_params, terms, scan_bounds, twins=None):
            if not kanji_ok.get(table_name) or any("MATCH" in w and "rowid IN" not in w for w in wheres):
                return
            from aobana.indexing import kanji_table
            bound = " WHERE rowid BETWEEN ? AND ?" if scan_bounds is not None else ""
            bounds = list(scan_bounds) if scan_bounds is not None else []
            for word, match in terms:
                k = kanji_table.query(word, twins)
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

        def wild_wheres(table_name, wheres, where_params):
            own = (lambda s: media_query(s, 'subs')) if table_name == 'subtitles' else ((lambda s: wild_piece(s, 'audio')) if table_name == 'audio' else (lambda s: s))
            in_sql, out_sql = wild_sql_terms(wild, [] if table_name == 'custom' else wild_out)
            for term in in_sql:
                w_sql, w_params = wildcard.where(term.mapped(own))
                wheres.append(w_sql)
                where_params.extend(w_params)
            for term in out_sql:
                w_sql, w_params = wildcard.where(term.mapped(own))
                wheres.append(f"NOT ({w_sql})")
                where_params.extend(w_params)

        def literal_wheres(table_name, wheres, where_params):
            own = (lambda s: media_query(s, 'subs')) if table_name == 'subtitles' else ((lambda s: media_query(s, 'audio')) if table_name == 'audio' else (lambda s: s))
            for phrase in literal_terms:
                w_sql, w_params = wildcard.written_where("replace(clean_text, '=', '＝')", own(phrase).replace('=', '＝'))
                wheres.append(w_sql)
                where_params.extend(w_params)

        def kept_wheres(table_name, wheres, where_params):
            if table_name == 'audio' and _audio_only_now() and not unheard:
                from aobana.search.audiobook import heard_where, timed_where
                heard_sql, heard_params = heard_where(next(c for t, c, _ in targets if t == 'audio'), "audio.source_id")
                wheres.append(heard_sql)
                where_params.extend(heard_params)
                timed_sql, timed_params = timed_where("audio.rowid")
                wheres.append(timed_sql)
                where_params.extend(timed_params)
            if table_name == 'audio':
                from aobana.search.audiobook import own_where, own_words_out
                if own_words_out():
                    own_sql, own_params = own_where("audio.rowid")
                    wheres.append(own_sql)
                    where_params.extend(own_params)

        def build_where(table_name, scan_bounds=scan_bounds):
            wheres = []
            where_params = []
            own = (lambda s: media_query(s, 'subs')) if table_name == 'subtitles' else ((lambda s: media_query(s, 'audio')) if table_name == 'audio' else (lambda s: s))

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
                    w_sql, w_params = wildcard.written_where("replace(clean_text, '=', '＝')", own(phrase).replace('=', '＝'))
                else:
                    w_sql, w_params = wildcard.written_where("clean_text", own(phrase))
                wheres.append(w_sql)
                where_params.extend(w_params)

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
                    elif wildcard.folds_signs(rest_clean):
                        w_sql, w_params = wildcard.written_where("line", own(rest_clean))
                        wheres.append(w_sql)
                        where_params.extend(w_params)
                    else:
                        wheres.append("line LIKE ? ESCAPE char(92)")
                        where_params.append(f"%{like_escape(own(rest_clean))}%")
                term_matches = []
                spellings_of = {t.word: t.spellings for t in r_terms}
                for word, term_query, term_script, lemmas in term_queries:
                    # Its other forms too (ReadingTerm.spellings): 龍＝りゅう finds 竜, read りゅう
                    spelled = spellings_of.get(word, (word,))
                    any_spelling = "(" + " OR ".join(["instr(clean_text, ?) > 0"] * len(spelled)) + ")"
                    match = _match_where(table_name, term_query[1], term_query[2], term_script)
                    if match and lemmas:
                        match = (match[0], [f'({match[1][0]}) OR ({lemmas})'])
                    if match:
                        wheres.append(f"({table_name}.rowid IN (SELECT rowid FROM {table_name} WHERE {match[0]})"
                                      f" OR {any_spelling})")
                        where_params.extend(match[1])
                    else:
                        wheres.append(any_spelling)
                    where_params.extend(spelled)
                    term_matches.append((word, match))
                kanji_lead(table_name, wheres, where_params, term_matches, scan_bounds,
                           None if r_terms[0].old_forms is None else kanji_forms.twins(r_terms[0].old_forms))
            elif clean_q:
                match = _match_where(table_name, sql_bases, readings, script_type)
                if match:
                    wheres.append(match[0])
                    where_params.extend(match[1])
                elif wildcard.folds_signs(clean_q):
                    # ―― finds ── and ― too: the text with each dash run as one; 〜 finds ～
                    w_sql, w_params = wildcard.written_where("line", own(clean_q))
                    wheres.append(w_sql)
                    where_params.extend(w_params)
                else:
                    wheres.append("line LIKE ? ESCAPE char(92)")
                    where_params.append(f"%{like_escape(own(clean_q))}%")

            wild_wheres(table_name, wheres, where_params)
            if wild and not r_terms:
                kanji_lead(table_name, wheres, where_params,
                           [("".join(p for t in wild for p in t.pieces), None)], scan_bounds,
                           wildcard.kanji_twins(wild[0].old_forms))

            literal_wheres(table_name, wheres, where_params)
            seen_neg = set()
            for n in neg_info:
                if len(wheres) >= 100:
                    break
                if n['term'] in seen_neg:
                    continue
                seen_neg.add(n['term'])
                # Its text in either width: -Ａ leaves out Q&A
                for column in ("clean_text", "line"):
                    w_sql, w_params = wildcard.written_where(column, own(n['term']), negate=True)
                    wheres.append(w_sql)
                    where_params.extend(w_params)
                kind = next(kind for table, _, kind in targets if table == table_name)
                for sequence in n['sequences'].get(kind, ()):
                    if len(wheres) >= 100:
                        break
                    bases = wildcard.dash_sql('base_forms', tokens=True) if wildcard.has_dash(sequence) else 'base_forms'
                    wheres.append(f"instr(' ' || {bases} || ' ', ?) = 0")
                    where_params.append(' ' + sequence + ' ')

            kept_wheres(table_name, wheres, where_params)
            if file:
                file_sql, file_params = _file_where(table_name, file, targets)
                wheres.append(file_sql)
                where_params.extend(file_params)
            elif folder and not q and not whole:
                folder_sql, folder_params = folder_prefix_where("file", folder)
                wheres.append(folder_sql)
                where_params.extend(folder_params)
            if scan_bounds is not None:
                wheres.append(f"{table_name}.rowid BETWEEN ? AND ?")
                where_params.extend(scan_bounds)
            if whole and not wheres:
                wheres.append("1")
            match = None
            if r_terms or r_neg or (wild and table_name in leads):
                match = (f"SELECT count(*) FROM {table_name} WHERE {' AND '.join(wheres)}", where_params,
                         "reading")
            elif wheres and "MATCH" in wheres[0]:
                n_params = wheres[0].count("?")
                match = (f"SELECT count(*) FROM {table_name} WHERE {wheres[0]}", where_params[:n_params], "match")
            return wheres, where_params, match

        def _count_sql(table_name, m_type, conn):
            match = build_where(table_name)[2]
            m_runs = runs.get(m_type) if isinstance(runs, dict) else runs
            if whole and m_runs:
                # Every row of the chosen titles is read
                return (f"SELECT count(*) FROM {_row_store(conn, table_name) or table_name} WHERE rowid BETWEEN ? AND ?",
                        {"params": [], "runs": [(lo, hi) for lo, hi, _ in m_runs]}, "match")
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
                     "counts": [(t, *_count_sql(t, m, c)) for t, c, m in scan_targets if c is not None]}
            with _SEARCH_PROGRESS_LOCK:
                _SEARCH_PROGRESS[cache_key] = entry
            progress.append(cache_key)
        else:
            entry = None

        # A plain one-word search of many rows reads only the rows its page needs (lazy_order); any other
        # search, or one it cannot answer, takes the whole scan below with the same answers
        lazy_out = None
        if cached is None and runs is None and not scan_only and cache_key is not None and not whole:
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
                    "base_groups": base_groups, "clean_q": clean_q, "file": file, "wild": wild_any,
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
                       and runs is None and not file and not whole)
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
            cols = _scan_columns(db_conn, table_name, want_lens, direct=" MATCH " not in where_clause)
            plain_cols = cols
            target_folders = (_media_raw_folders(folder_set, m_type, folder_media) if (folder_set and not scan_only)
                              else ({split_folder_key(f)[1] for f in folder_set} if folder_set else None))
            f_filter = target_folders if runs is not None or whole else None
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
                if wildcard.folds_signs(clean_q):
                    w_sql, fallback_params = wildcard.written_where("line", media_query(clean_q, m_type))
                    fallback_wheres = [w_sql]
                else:
                    fallback_wheres = ["line LIKE ? ESCAPE char(92)"]
                    fallback_params = [f"%{like_escape(media_query(clean_q, m_type))}%"]
                wild_wheres(table_name, fallback_wheres, fallback_params)
                literal_wheres(table_name, fallback_wheres, fallback_params)
                for n in neg_info:
                    if len(fallback_wheres) >= 100:
                        break
                    w_sql, w_params = wildcard.written_where("line", n['term'], negate=True)
                    fallback_wheres.append(w_sql)
                    fallback_params.extend(w_params)
                # The row filters too: ♪, the model's own sentences
                kept_wheres(table_name, fallback_wheres, fallback_params)
                if file:
                    file_sql, file_params = _file_where(table_name, file, targets)
                    fallback_wheres.append(file_sql)
                    fallback_params.extend(file_params)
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
                if alone and not whole:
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
    title_first = None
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
        if whole and cached is None:
            # A line a title repeats (an opening's words in every episode) shows once here too, at its first place
            once = {}
            for x in valid_results:
                once.setdefault((x[_LEAN_MEDIA], x[_LEAN_FOLDER], x[_LEAN_LINE]), x)
            valid_results = list(once.values())
    else:
        valid_results.sort(key=lambda x: x[_LEAN_SCORE], reverse=True)
    if cached is None and learn_mode == 'first' and sort not in ("recommended",) + DIFFICULTY_SORTS:
        valid_results = ([x for x in valid_results if x[_LEAN_SCORE] > 0.5]
                         + [x for x in valid_results if -0.5 <= x[_LEAN_SCORE] <= 0.5]
                         + [x for x in valid_results if x[_LEAN_SCORE] < -0.5])
    if cached is None and sort in TURN_SORTS and len(valid_results) > 1:
        # Lines the order ties take turns between the media and the works; the titles
        # keep the order of their first line before the turns
        title_first = dict.fromkeys(map(itemgetter(_LEAN_MEDIA, _LEAN_FOLDER), valid_results))
        valid_results = [valid_results[i] for i in take_turns(
            turn_keys(sort, list(map(itemgetter(_LEAN_SCORE), valid_results)),
                      list(map(itemgetter(_LEAN_CHARS), valid_results)), learn_mode == 'first'),
            list(map(itemgetter(_LEAN_MEDIA), valid_results)), list(map(itemgetter(_LEAN_FOLDER), valid_results)))]
    if cached is None:
        cached = _result_entry(valid_results, title_first)
        valid_results = None
        _result_cache_put(cache_key, cached)
        _result_flight_release(held)
        if folder_set:
            names = cached["folders"]
            matched_fi = {fi for fi, (m, raw) in enumerate(names)
                          if _matches_folder_set(m, raw, folder_set, colliding)}
            cached_sel = _chosen_rows(cached, matched_fi, sort, learn_mode == 'first')
        else:
            cached_sel = range(len(cached["rowid"]))
        if reverse_order:
            cached_sel = cached_sel[::-1]
        cached_page = _result_cache_page(cached, cached_sel[offset:offset + limit], targets,
                                         keep_text=learn_vocab is not None) or []
    if entry is not None:
        entry.update(phase="render", render_start=time.monotonic(), render_rows=len(cached_page or ()))
        with _SEARCH_PROGRESS_LOCK:
            entry["render_alone"] = len(_SEARCH_PROGRESS) == 1
        if lazy_out is None and not whole:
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
    shown_lens = (_token_lens(paginated_chunk, {'subs': db_subs, 'epub': db_epub, 'manga': db_manga,
                                                **{m: dbs.get(m) for m in _CUSTOM_MEDIA}, 'audio': dbs.get('audio')})
                  if learn_vocab is not None and learn_pattern is not None else {})
    custom_lines = {}
    for m in sorted(_CUSTOM_MEDIA):
        custom_ids = [r["rowid"] for r in paginated_chunk if r.get("media_type") == m]
        if custom_ids:
            from aobana.search.custom import custom_lines_of, decorate_result
            custom_lines[m] = custom_lines_of(dbs[m], custom_ids) if dbs.get(m) is not None else {}
    for row_dict in paginated_chunk:
        if abort_flag and abort_flag[0]:
            return [], {}, 0, [], False
            
        row_dict["title"] = title_of(row_dict.get("media_type"), row_dict["file"], db_subs, db_epub)
        line = row_dict["line"]
        m_type = row_dict.get("media_type") or "subs"
        unknown = None
        if learn_vocab is not None:
            clean = row_dict.pop("clean_text", "") or ""
            units = iplusone.row_units(row_dict.get("base_forms"), clean, m_type, line)
            row_args = (row_dict.get("base_forms"), clean, row_dict.get("readings") or "", m_type,
                        shown_lens.get((m_type, row_dict["rowid"])))
            i1, known, total, _ = row_learn(units, *row_args)
            row_dict["knowledge"] = {"known": known, "total": total, "i1": i1}
            # Only while a mode is picked: under オフ no word is marked
            if learn_mode is not None:
                unknown = row_marks(units, *row_args)
        hl = hl_by_media.get(m_type)
        if hl is None:
            hl = hl_by_media[m_type] = query_highlight_args(q, m_type, exact, ruby_only)
        if m_type not in _CUSTOM_MEDIA or not decorate_result(row_dict, dbs[m_type], hl, custom_lines.get(m_type, {}), unknown):
            row_dict["display_line"] = highlight_and_furigana(line, hl["content_bases"], hl["q"], mark=False, bold=True, base_groups=hl["base_groups"], readings=hl["readings"], reading_terms=hl["reading_terms"], wild=hl["wild"], literals=hl["literals"], forms=hl["forms"], exact=hl["exact"], ruby_only=hl["ruby_only"], mark_guessed=True, work=work_key(row_dict.get("media_type") or "subs", row_dict["file"]), unknown=unknown)
        results.append(row_dict)
    add_manga_pages(results, db_manga)
    add_audio_times(results, dbs.get('audio'))

    if q:
        global_counts = folder_counts
        all_folders = sorted(global_counts.keys(), key=lambda f: global_counts[f], reverse=True)
        global_total = sum(global_counts.values())
    else:
        # Whole titles: every title stays listed, the chosen ones with their sentences of this level
        all_folders = list(all_folders_list)
        global_counts = {**{f: 0 for f in all_folders}, **folder_counts}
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


# Last: folder_counts reads engine's names when its functions run.
from aobana.search.folder_counts import folder_match_counts
