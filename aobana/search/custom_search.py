import json
import threading
from array import array
from bisect import bisect_left, bisect_right
from collections import OrderedDict

from aobana.search.furigana import work_key
from aobana.search import wildcard
from aobana.search.reading import literal_equal_terms, parse_reading_terms, reading_star_alone, reading_star_inside, reading_star_reading, row_matches, ruby_only_cannot_match
from aobana.search import custom


def _sort_hits(conn, rows, sort, vocab, size, stop=None, needle='', exact=False):
    T = custom.table_of(conn)
    from aobana.search import engine, iplusone
    target = ()
    target_known, kana = False, None
    # One searched word (or one plain reading search): its rows' i+1, as the Search tab counts them
    if needle and not exact and '"' not in needle and not wildcard.has_wildcard(needle, exact):
        q_plain, r_terms, r_neg, _ = parse_reading_terms(needle, exact)
        word, negs = engine.split_negated_terms(q_plain)
        word = word.strip()
        starred = any(t.start_edge or t.end_edge or t.lead or t.trail for t in r_terms)
        if word and ' ' not in word and not (negs or r_neg or starred) and len(r_terms) <= 1:
            target = engine._learn_target(word) or ()
            target_known = bool(target) and vocab.knows(target)
            kana = iplusone.typed_kana(word, target) if target and not r_terms else None
    ids, forms = [r['rowid'] for r in rows], {}
    for at in range(0, len(ids), 900):
        if stop and stop[0]:
            raise Stopped()
        chunk = ids[at:at + 900]
        forms.update((r[0], (r[1], r[2], r[3])) for r in conn.execute(
            f"SELECT rowid, base_forms, clean_text, readings FROM {T} WHERE rowid IN ({','.join('?' * len(chunk))})", chunk))
    knowledge, score = {}, {}
    for r in rows:
        bases, clean, readings = forms.get(r['rowid'], ('', '', ''))
        units = iplusone.row_units(bases, clean, 'custom', r['line'])
        others = iplusone.same_kana(units, readings, target, kana) if kana else ()
        if others:
            i1, known, total = iplusone.classify_kana(units, target, others, vocab, target_known)[0][:3]
        else:
            i1, known, total = iplusone.analyze(units, target, vocab, target_known=target_known)[:3]
        knowledge[r['rowid']] = (known, total, i1)
        level = min(total - known, engine.DIFFICULTY_TOP)
        score[r['rowid']] = ((level if sort == 'hard' else -level) * 10.0
                             + engine.sentence_score(r['line'] or '', '', False, size[r['rowid']]))
    rows.sort(key=lambda r: -score[r['rowid']])
    return knowledge


# The order of the last folder searches, for the pages read on in them and a return to one: {what was asked, of
# which state of the database and the settings: (known words, rowids, counts)}
_ORDERS = OrderedDict()
_ORDERS_KEPT = 6
_ORDERS_LOCK = threading.Lock()


def _spans(conn):
    T = custom.table_of(conn)
    spans = {r[0]: (r[1], r[2]) for r in conn.execute(f'SELECT c0, MIN(id), MAX(id) FROM {T}_content GROUP BY c0')}
    ordered = sorted(spans.values())
    return None if any(b[0] <= a[1] for a, b in zip(ordered, ordered[1:])) else spans


def folder_order(conn, path, ids, needle, exact, ruby_only, sort, stop=None):
    from aobana import paths
    from aobana.search import iplusone
    from aobana.search.engine import query_highlight_args
    from aobana.search.result_cache import db_fingerprint
    T = custom.table_of(conn)
    vocab = iplusone.current() if sort in ('easy', 'hard') else None
    # Each setting by what is in force: some are read once a second, so a config just saved is not yet all of them
    key = (db_fingerprint(conn), path, hash(frozenset(ids)), needle, exact, ruby_only, sort, paths._config_identity(),
           custom.audio_only())
    with _ORDERS_LOCK:
        got = _ORDERS.get(key)
        if got is not None and got[0] is vocab:
            _ORDERS.move_to_end(key)
            return got[1], got[2], query_highlight_args(needle, 'custom', exact, ruby_only)
    spans = _spans(conn)
    asked = sorted(spans[i] for i in ids if i in spans) if spans is not None else []
    within = (asked[0][0], asked[-1][1]) if asked else None
    if spans is not None and not asked:
        return array('q'), None, query_highlight_args(needle, 'custom', exact, ruby_only)
    sql, args, hl = _content_where(needle, exact, ruby_only, conn, stop, within)
    if within:
        sql, args = f'({sql}) AND {T}.rowid BETWEEN ? AND ?', [*args, *within]
    rows = array('q')
    if spans is None:
        rows.extend(r[0] for r in conn.execute(f'SELECT rowid, source_id FROM {T} WHERE {sql} ORDER BY rowid', args) if r[1] in ids)
    else:
        found = array('q', (r[0] for r in conn.execute(f'SELECT rowid FROM {T} WHERE {sql} ORDER BY rowid', args)))
        # From one hit to the file it is in, then past that file
        n, at = 0, [first for first, _ in asked]
        while n < len(found):
            k = bisect_right(at, found[n]) - 1
            if k >= 0 and found[n] <= asked[k][1]:
                end = bisect_right(found, asked[k][1], n)
                rows.extend(found[n:end])
                n = end
            elif k + 1 < len(at):
                n = bisect_left(found, at[k + 1], n)
            else:
                break
    if stop and stop[0]:
        raise Stopped()
    counts = None
    if sort == 'chrono_desc':
        rows.reverse()
    elif sort in ('desc', 'asc'):
        size = _lengths(conn, T, rows)
        # A row an index run took out since it was found has no length, and leaves the list
        rows = array('q', sorted((rowid for rowid in rows if rowid in size), key=size.__getitem__, reverse=sort == 'desc'))
    elif sort in ('easy', 'hard') and vocab is not None and rows:
        from aobana.search.folder_counts import _lines_of
        lines, size = _lines_of(conn, T, rows), _lengths(conn, T, rows)
        hits = [{'rowid': rowid, 'line': lines[rowid]} for rowid in rows if rowid in lines and rowid in size]
        knowledge = _sort_hits(conn, hits, sort, vocab, size, stop, needle, exact)
        rows = array('q', (r['rowid'] for r in hits))
        counts = array('i', (n for rowid in rows for n in knowledge[rowid]))
    with _ORDERS_LOCK:
        _ORDERS[key] = (vocab, rows, counts)
        while len(_ORDERS) > _ORDERS_KEPT:
            _ORDERS.popitem(last=False)
    return rows, counts, hl


def _lengths(conn, T, rowids):
    from aobana.search.folder_counts import _lines_of
    from aobana.search.furigana import calculate_display_length
    out = {}
    if conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'line_lengths'").fetchone():
        out = {r[0]: r[1] for r in conn.execute('SELECT rowid, chars FROM line_lengths WHERE rowid IN (SELECT value FROM json_each(?))',
                                                (json.dumps(rowids.tolist()),)) if r[1] is not None}
    left = [rowid for rowid in rowids if rowid not in out] if len(out) < len(rowids) else []
    out.update((rowid, calculate_display_length(line or '', 'custom')) for rowid, line in _lines_of(conn, T, left).items())
    return out


class Stopped(Exception):
    pass


def _excluded_where(phrase):
    from aobana.search.engine import QuotedTerm, excluded_sequence
    from aobana.search.wildcard import written_where
    # Its text in either width, as the search page leaves it out
    (text_sql, text_args), (line_sql, line_args) = (written_where(c, str(phrase), negate=True) for c in ('clean_text', 'line'))
    sql, args = f'{text_sql} AND {line_sql}', [*text_args, *line_args]
    for sequence in () if isinstance(phrase, QuotedTerm) else excluded_sequence(str(phrase), 'custom'):
        bases = wildcard.dash_sql('base_forms', tokens=True) if wildcard.has_dash(sequence) else 'base_forms'
        sql, args = f"{sql} AND instr(' ' || {bases} || ' ', ?) = 0", [*args, f' {sequence} ']
    return sql, args


# clean_text up to its first U+2029, the line as shown (engine.line_text), as one fixed SQL expression
_SHOWN_TEXT_SQL = "substr(clean_text, 1, instr(clean_text || char(8233), char(8233)) - 1)"


def _phrase_where(table, phrase, bases, readings):
    from aobana.search.engine import fts_phrase
    match, args = ' AND '.join(bases), []
    if not match and readings:
        spoken = fts_phrase(' '.join(readings))
        match = f'readings: {spoken}' if spoken != '""' else ''
    if match:
        args.append(match)
    w_sql, w_args = _written(phrase, _SHOWN_TEXT_SQL)
    return (f'{table} MATCH ? AND {w_sql}' if match else w_sql), [*args, *w_args]


def _written(text, column='clean_text'):
    if '=' in text or '＝' in text:
        column, text = f"replace({column}, '=', '＝')", text.replace('=', '＝')
    return wildcard.written_where(column, text)


def _wild_split(wanted, excluded, exact):
    from aobana.search import wildcard
    from aobana.search.engine import quoted_phrase
    if exact:
        return wanted, excluded, [], []
    wild = []
    if not quoted_phrase(wanted):
        wanted, wild = wildcard.split_terms(wanted)
    excluded, wild_out = wildcard.split_negated(excluded)
    return wanted, excluded, wild, wild_out


def _wild_clauses(wild, wild_out, conn=None, lead=False):
    T = custom.table_of(conn)
    from aobana.search import wildcard
    wheres, args = [], []
    if lead and wild and conn is not None:
        from aobana.indexing import kanji_table
        from aobana.search.engine import _kanji_ready
        k = kanji_table.query(''.join(p for term in wild for p in term.pieces),
                              wildcard.kanji_twins(next(iter(wild)).old_forms))
        if k and _kanji_ready(conn, T):
            wheres.append(f'{T}.rowid IN (SELECT rowid FROM {T}_kanji(?))')
            args.append(k)
    for term in dict.fromkeys(wild):
        if len(wheres) >= 100:
            break
        sql, params = wildcard.where(term)
        wheres.append(sql)
        args.extend(params)
    return wheres, args


def _wild_keeps(wild, wild_out, clean_text, lens):
    from aobana.search import wildcard
    from aobana.search.engine import line_text
    text = line_text(clean_text, 'custom')
    edges = wildcard.edges_of(text, lens) if any(t.needs_edges for t in wild + wild_out) else None
    return (all(wildcard.matches(t, text, edges) for t in wild)
            and not any(wildcard.matches(t, text, edges) for t in wild_out))


def _wild_rows(conn, table, sql, args, wild, wild_out, stop=None):
    from aobana.utils import has_token_lengths
    lens = (f', token_lengths.lens FROM {table} LEFT JOIN token_lengths ON token_lengths.rowid = {table}.rowid'
            if has_token_lengths(conn) else f', NULL FROM {table}')
    kept = []
    for rowid, clean_text, row_lens in conn.execute(f'SELECT {table}.rowid, clean_text{lens} WHERE {sql}', args):
        if stop and stop[0]:
            raise Stopped()
        if _wild_keeps(wild, wild_out, clean_text, row_lens):
            kept.append(rowid)
    return 'rowid IN (SELECT value FROM json_each(?))', [json.dumps(kept)]


def _reading_where(needle, exact, ruby_only, conn, stop=None, within=None):
    T = custom.table_of(conn)
    from aobana.search.engine import analyze_query, _match_where, fts_phrase, like_escape, split_negated_terms
    from aobana.search.engine import line_text, quoted_phrase, split_quoted_terms, without_quoted
    from aobana.search.furigana import detect_script, line_analysis
    q_plain, terms, neg_terms, q_rest = parse_reading_terms(needle, exact)
    # `"食べて" 好く＝すく`: 食べて as written (engine.split_quoted_terms), in the SQL and on each row
    quoted = split_quoted_terms(split_negated_terms(q_plain)[0], exact)[1]
    rest = split_negated_terms(without_quoted(q_rest, quoted))[0]
    excluded = split_negated_terms(q_plain)[1]
    rest_exact = exact or quoted_phrase(rest)
    rest, excluded, wild, wild_out = _wild_split(rest, excluded, exact)
    rest = rest.strip('""“”')
    if not terms and not rest and not wild and not quoted:
        return '0', []
    # 検索の表記ゆれ as on the search page (engine.search's reading branch): the words folded and read
    # with their other spellings, each term by its own, and a word a switch turned off judged on each row
    from aobana.search import kanji_forms
    rest_forms = kanji_forms.search_forms(rest, rest_exact) if rest else None
    if rest_forms is not None:
        rest = rest.translate(kanji_forms.fold_table(rest_forms))
    plain = split_quoted_terms(split_negated_terms(q_plain)[0], exact)[0]
    if not exact and not quoted_phrase(plain):
        plain = wildcard.split_terms(plain)[0]
    plain_exact = exact or quoted_phrase(plain)
    plain = plain.strip('""“”')
    plain_forms = kanji_forms.search_forms(plain, plain_exact) if plain else None
    if plain_forms is not None:
        plain = plain.translate(kanji_forms.fold_table(plain_forms))
    form_on = kanji_forms.switches()
    strict = None if plain_exact or not plain else kanji_forms.strict_words(plain, form_on)

    def where(table):
        wheres, params = _span_where(table, within)
        for word in quoted:
            w_sql, w_args = wildcard.written_where('clean_text', word)
            wheres.append(w_sql)
            params.extend(w_args)
        if rest and rest_exact:
            w_sql, w_args = _phrase_where(table, rest, *analyze_query(rest)[1:3])
            wheres.append(w_sql)
            params.extend(w_args)
        elif rest:
            _, bases, readings, _ = analyze_query(rest, rest_forms)
            found = _match_where(table, bases, readings, detect_script(rest))
            found = found or (wildcard.written_where('line', rest) if wildcard.folds_signs(rest)
                              else ('line LIKE ? ESCAPE char(92)', ['%' + like_escape(rest) + '%']))
            wheres.append(found[0])
            params.extend(found[1])
        for term in terms:
            found = None
            if not exact:
                _, bases, readings, _ = analyze_query(term.fold(term.word), term.old_forms)
                found = _match_where(table, bases, readings, detect_script(term.word))
                if found and len(term.lemmas) == 1:
                    lemmas = ' OR '.join(f'base_forms:{fts_phrase(lemma)}' for lemma in sorted(term.lemmas[0]))
                    found = (found[0], [f'({found[1][0]}) OR ({lemmas})'])
            # Its other forms too (ReadingTerm.spellings): 龍＝りゅう finds 竜, read りゅう
            any_spelling = '(' + ' OR '.join(['instr(clean_text, ?) > 0'] * len(term.spellings)) + ')'
            if found:
                wheres.append(f'({table}.rowid IN (SELECT rowid FROM {table} WHERE {found[0]}) OR {any_spelling})')
                params.extend(found[1])
            else:
                wheres.append(any_spelling)
            params.extend(term.spellings)
        for phrase in excluded:
            sql, args = _excluded_where(phrase)
            wheres.append(sql)
            params.extend(args)
        w_sql, w_args = _wild_clauses(wild, wild_out)
        wheres.extend(w_sql)
        params.extend(w_args)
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
    sql, args = where(T)
    kept = []
    for rowid, file, line, clean_text, row_readings, row_bases, row_lens in conn.execute(
            f'SELECT {select(T)} WHERE {sql}', args):
        # The connection's interrupt is lost when it lands between statements: the flag is not
        if stop and stop[0]:
            raise Stopped()
        work = work_key('custom', file)
        exact_words = (*quoted, rest) if (rest and rest_exact) else quoted
        if exact_words and any(not wildcard.written_in(word, line_text(clean_text, 'custom')) for word in exact_words):
            continue
        if (wild or wild_out) and not _wild_keeps(wild, wild_out, clean_text, row_lens):
            continue
        if strict and not kanji_forms.spelling_kept(line_text(clean_text, 'custom'), strict, form_on):
            continue
        if terms and engine.READING_PREFILTER and not reading_prefilter(
                terms, line, clean_text, row_readings, 'custom', work, row_bases, row_lens):
            continue
        if ruby_only and terms and engine.READING_PREFILTER and ruby_only_cannot_match(terms, line, 'custom', work):
            continue
        known = None if neg_terms or ruby_only else engine.stored_matches(
            terms, line, clean_text, row_readings, 'custom', work, row_bases, row_lens, exact)
        if known is None:
            known = row_matches(line_analysis(line, work), terms, neg_terms, work, exact, ruby_only)
        if known:
            kept.append(rowid)
    return 'rowid IN (SELECT value FROM json_each(?))', [json.dumps(kept)]


def _span_where(table, within):
    return ([f'{table}.rowid BETWEEN ? AND ?'], list(within)) if within else ([], [])


def _content_where(needle, exact, ruby_only, conn=None, stop=None, within=None):
    T = custom.table_of(conn)
    from aobana.search import engine, kanji_forms
    from aobana.search.engine import analyze_query, _match_where, query_highlight_args, like_escape, split_negated_terms
    from aobana.search.engine import line_text, split_quoted_terms
    from aobana.search.furigana import bound_auxiliary, detect_script
    from aobana.utils import katakana_to_hiragana
    wanted, excluded = split_negated_terms(needle)
    # `"食べて" 猫`: 食べて as written, the rest as always (engine.split_quoted_terms)
    wanted, quoted = split_quoted_terms(wanted, exact)
    wanted, excluded, wild, wild_out = _wild_split(wanted, excluded, exact)
    # A query wholly in quotes is its phrase as written, as on the search page (engine.quoted_phrase)
    from aobana.search.engine import quoted_phrase
    phrase = exact
    if not exact and not quoted and len(wanted) > 2 and quoted_phrase(wanted):
        phrase = True
    elif quoted and not wanted.strip() and not wild:
        # Only quoted words: the first is the phrase, the rest as written, as on the search page
        wanted, quoted, phrase = quoted[0], quoted[1:], True
    # `2+2=4`: a text around ＝ that is no reading, as written
    literal = [] if phrase else list(literal_equal_terms(wanted))
    wanted = wanted.strip('""“”')

    def match(table):
        if not wanted and not wild and not quoted:
            return '0', []
        parts, args = _span_where(table, within)
        if wanted:
            # 完全一致: in either width, its letters in their case, as on the search page
            # In the line as shown, not its hidden glosses after U+2029, as on the search page
            if phrase:
                # Whole words only, as there: 猫 is not in 猫型, nor 人 in 人生
                where = _phrase_where(table, wanted, bases, readings)
            else:
                where = _match_where(table, bases, readings, detect_script(wanted))
            # ―― finds ── and ― too: the text with each dash run as one
            sql, w_args = where or (wildcard.written_where('clean_text', wanted, case=True) if wildcard.folds_signs(wanted)
                                    else ('clean_text LIKE ? ESCAPE char(92)', ['%' + like_escape(wanted) + '%']))
            parts.append(f'({sql})')
            args.extend(w_args)
        for word in (*quoted, *literal):
            w_sql, w_args = _written(word)
            parts.append(w_sql)
            args.extend(w_args)
        for left_out in excluded:
            out_sql, out_args = _excluded_where(left_out)
            parts.append(out_sql)
            args.extend(out_args)
        w_sql, w_args = _wild_clauses(wild, wild_out, conn, lead=not wanted)
        sql, args = ' AND '.join([*parts, *w_sql]), [*args, *w_args]
        if (wild or wild_out) and conn is not None:
            return _wild_rows(conn, table, sql, args, wild, wild_out, stop)
        return sql, args

    def judged(table, sql, args):
        # Signs alone (no word) are found by their text
        if conn is None or not (strict or quoted or (content_bases and not phrase)):
            return sql, args
        ftable = kanji_forms.fold_table(forms) if forms is not None else None
        bound = bound_auxiliary(folded) if wanted and not phrase else None
        script = detect_script(folded)
        # A query of one chunk read as several words: they stand together in the line
        apart = ' ' not in folded and any(len(g) > 1 for g in groups)
        reading = ''.join(readings)
        # One plain word: SQLite tells the rows that show it, and only the others are read here (の in
        # every line of a big folder)
        plain = not (strict or quoted or bound or apart or ftable) and len(content_bases) <= 50
        kept, looked, look_args = [], '', []
        if plain:
            holds = [f'instr({column}, ?) > 0' for column in ('clean_text', 'base_forms', 'readings') for _ in content_bases]
            looked, look_args = f' AND NOT ({" OR ".join(holds)})', [*content_bases] * 3
            sql = f'({sql})'
        seen = []
        for rowid, file, line, clean_text, row_readings, row_bases in conn.execute(
                f'SELECT rowid, file, line, clean_text, readings, base_forms FROM {table} WHERE {sql}{looked}', [*args, *look_args]):
            seen.append(rowid)
            if stop and stop[0]:
                raise Stopped()
            lt = line_text(clean_text, 'custom')
            if any(not wildcard.written_in(word.replace('=', '＝'), lt.replace('=', '＝')) for word in quoted):
                continue
            if wanted and not phrase:
                if bound and engine.bound_auxiliary_in_row(bound, row_bases, row_readings) is False:
                    continue
                m_line, m_clean = (line.translate(ftable), clean_text.translate(ftable)) if ftable else (line, clean_text)
                if (apart and not wildcard.written_in(folded, m_clean)
                        and not (script == 'hiragana' and wildcard.written_in(folded, katakana_to_hiragana(m_clean)))
                        and not engine.drawn_sequence_matches(m_line, groups, work_key('custom', file))):
                    continue
                if not (any(b in m_clean or b in (row_readings or '') or b in (row_bases or '') for b in content_bases)
                        or (reading and reading in (row_readings or '').replace(' ', ''))
                        or wildcard.written_in(folded, line_text(m_clean, 'custom'))
                        or (m_clean != clean_text and kanji_forms.folded_holds(line_text(m_clean, 'custom'), content_bases))):
                    continue
            if strict and not kanji_forms.spelling_kept(lt, strict, form_on):
                continue
            kept.append(rowid)
        if plain:
            out = sorted(set(seen) - set(kept))
            return (f'{sql} AND rowid NOT IN (SELECT value FROM json_each(?))', [*args, json.dumps(out)]) if out else (sql, args)
        return 'rowid IN (SELECT value FROM json_each(?))', [json.dumps(kept)]

    strict = None
    if not exact and (reading_star_inside(needle) or reading_star_reading(needle) or reading_star_alone(needle)):
        sql, args = '0', []
    elif parse_reading_terms(needle, exact)[1:3] != ((), ()):
        sql, args = _reading_where(needle, exact, ruby_only, conn, stop, within)
    else:
        forms = kanji_forms.search_forms(wanted, phrase) if wanted else None
        folded = wanted.translate(kanji_forms.fold_table(forms)) if forms is not None else wanted
        form_on = kanji_forms.switches()
        strict = None if phrase or not folded else kanji_forms.strict_words(folded, form_on)
        content_bases, bases, readings, groups = analyze_query(folded, forms) if folded else ([], [], [], [])
        sql, args = match(T)
        sql, args = judged(T, sql, args)
    if ruby_only:
        sql = f'({sql}) AND EXISTS (SELECT 1 FROM {T}_lines r WHERE r.rowid = {T}.rowid AND r.marks LIKE ?)'
        args = [*args, '%"ruby"%']
    return f'({sql})', list(args), query_highlight_args(needle, 'custom', exact, ruby_only)
