import ast
import hashlib
import json
import os
import re
import sqlite3
import sys
import threading
import time
import unicodedata
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import datetime

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
if hasattr(sys.stderr, 'reconfigure'):
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')

from sudachipy import tokenizer

from aobana import paths
from aobana.indexing import audiobook_input as reader
from aobana.indexing.audiobook_input import TEXT_ONLY
from aobana.indexing import audiobook_voice as voice
from aobana.indexing import audio_names, audio_pace, kanji_table, line_repeats, run_control as control
from aobana.indexing.preparation import file_stat
from aobana.utils import (
    removal_allowed, INDEX_FORMAT, compact_if_worth, drop_orphan_lengths, emit, ensure_format_column,
    ensure_line_lengths, ensure_ruby_lexicon, ensure_stat_columns, file_sha256, filtered_names, fold_compat,
    has_line_lengths, has_token_lengths, held_removals, is_outdated, katakana_to_hiragana, media_walk, moved_copies,
    name_key, name_not_utf8,
    norm_relpath, parallel_map, read_only_uri, report_outdated, report_unnamed, report_unreadable, say, start_output,
    unread_folder,
    stop_requested, stored_display_length, lazy_tokenizer, sudachi_pieces, token_lengths_blob,
    write_line_lengths, write_token_lengths, write_tokenizer_meta,
)

MEDIA = 'audio'
TABLE = 'audio'
DB_PATH = paths.audio_db()

mode = tokenizer.Tokenizer.SplitMode.A

# A row with no letter, kana, kanji or digit is left out, as the other indexes leave one out.
WORD_RE = re.compile(r'\w')
# A file named by a number alone is a part of the book its folder names.
LETTER_RE = re.compile(r'[^\W\d_]')

SOURCES_SCHEMA = '''
    CREATE TABLE IF NOT EXISTS sources (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        relpath TEXT UNIQUE NOT NULL,
        file_hash TEXT NOT NULL,
        title TEXT NOT NULL,
        volume TEXT NOT NULL DEFAULT '',
        part TEXT NOT NULL DEFAULT '',
        store_id TEXT NOT NULL DEFAULT '',
        author TEXT NOT NULL DEFAULT '',
        audio TEXT,
        audio_by TEXT,
        audio_fits INTEGER,
        audio_title TEXT NOT NULL DEFAULT '',
        seconds REAL,
        loudness REAL,
        audio_key TEXT,
        cover INTEGER NOT NULL DEFAULT 0,
        shape TEXT NOT NULL DEFAULT '',
        cues INTEGER NOT NULL DEFAULT 0,
        left_out INTEGER NOT NULL DEFAULT 0,
        no_word INTEGER NOT NULL DEFAULT 0,
        lines INTEGER NOT NULL DEFAULT 0,
        others TEXT NOT NULL DEFAULT '[]',
        indexed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
'''
# A row's time in its book's audio, in milliseconds; a row's chapter and whose its words are: 0 the
# book's, 1 the speech model's own (a `＊` cue), 2 the book's with no time of their own
# (audiobook_input.TEXT_ONLY: shown and found, never played).
TIMES_SCHEMA = "CREATE TABLE IF NOT EXISTS line_times (rowid INTEGER PRIMARY KEY, start_ms INTEGER NOT NULL, end_ms INTEGER NOT NULL)"
LINES_SCHEMA = "CREATE TABLE IF NOT EXISTS audio_lines (rowid INTEGER PRIMARY KEY, chapter INTEGER NOT NULL, own INTEGER NOT NULL)"
CHAPTERS_SCHEMA = '''
    CREATE TABLE IF NOT EXISTS audio_chapters (
        source_id INTEGER NOT NULL,
        chapter INTEGER NOT NULL,
        title TEXT NOT NULL,
        start_ms INTEGER NOT NULL,
        first_rowid INTEGER,
        lines INTEGER NOT NULL,
        PRIMARY KEY (source_id, chapter)
    )
'''
# Where a book's audio is silent (audiobook_voice.whole_silences, pack_silences): 「指定」 pauses only
# there. Found by scan_silences while the Library's switch is on; a book whose subtitle does not fit
# its audio, or read without ffmpeg, has none. A book read again keeps its own while its audio is
# the one they were found in (sources.audio_key), as they depend on the audio alone.
SILENCES_SCHEMA = "CREATE TABLE IF NOT EXISTS audio_silences (source_id INTEGER PRIMARY KEY, silences BLOB NOT NULL)"
# How the silence is found (voice.whole_silences at voice.SILENCE_DB, SILENCE_S): an index whose
# silence was found another way finds every book's again
SILENCE_METHOD = '1'
SIDE_TABLES = ('line_times', 'audio_lines')

COMMIT_EVERY_FILES = 50


def side_rows_left(conn):
    rows = conn.execute(f"SELECT count(*) FROM {TABLE}_docsize").fetchone()[0]
    sides = list(SIDE_TABLES) + [name for name, there in (('line_lengths', has_line_lengths(conn)),
                                                          ('token_lengths', has_token_lengths(conn))) if there]
    return any(conn.execute(f"SELECT count(*) FROM {side}").fetchone()[0] > rows for side in sides)
COMMIT_EVERY_SECONDS = 20


get_tokenizer = lazy_tokenizer()


def _mode_c(text):
    return get_tokenizer().tokenize(text, tokenizer.Tokenizer.SplitMode.C)


def get_clean_text(line):
    return line


def analyze_tokens(clean_text, spaced=None):
    base_forms, readings = [], []
    words = [w for piece in sudachi_pieces(spaced or clean_text) for w in get_tokenizer().tokenize(piece, mode)]
    if spaced and spaced != clean_text:
        kept, at = [], 0
        for w in words:
            surface = w.surface()
            if clean_text.startswith(surface, at):
                kept.append(w)
                at += len(surface)
            elif surface.strip():
                break
        else:
            if at == len(clean_text):
                words = kept
        if words is not kept:
            words = [w for piece in sudachi_pieces(clean_text) for w in get_tokenizer().tokenize(piece, mode)]
    for word in words:
        base_forms.append(word.normalized_form())
        kana = word.reading_form()
        readings.append(katakana_to_hiragana(kana) if kana else word.surface())
    return " ".join(base_forms), " ".join(readings), token_lengths_blob(w.surface() for w in words)


def _order(name):
    return unicodedata.normalize("NFC", name_key(name)), name


def walk(roots, audio_roots=(), unnamed=None, errors=None):
    subtitles, audio, seen = [], [], set()
    unnamed = [] if unnamed is None else unnamed
    for root in list(roots) + [folder for folder in audio_roots if folder not in roots]:
        read_subtitles = root in roots
        for dirpath, kept, _ in media_walk(root, MEDIA, errors=errors, unnamed=unnamed if read_subtitles else None):
            control.check_stop()
            for name in kept if read_subtitles else ():
                path = os.path.join(dirpath, name)
                if os.path.abspath(path) not in seen:
                    seen.add(os.path.abspath(path))
                    subtitles.append((root, path))
            try:
                names = sorted(os.listdir(dirpath), key=_order)
            except OSError:
                names = []
            for name in names:
                path = os.path.join(dirpath, name)
                if reader.is_audio(name) and name_not_utf8(name):
                    unnamed.append(path)
                elif reader.is_audio(name) and os.path.abspath(path) not in seen and os.path.isfile(path):
                    seen.add(os.path.abspath(path))
                    audio.append((root, path))
    return subtitles, audio


def book_names(relpath):
    parts = re.split(r'[\\/]', relpath)
    stem = reader._base(os.path.splitext(parts[-1])[0])
    title, volume, store = reader.name_marks(stem)
    if not LETTER_RE.search(title) and len(parts) > 1:
        folder_title, volume, store = reader.name_marks(parts[-2])
        return folder_title, ' '.join(x for x in (volume, stem) if x), store, stem
    return title, volume, store, ''


def job_names(job, relpath):
    if job.get('tag_name'):
        return (*reader.name_marks(job['tag_name']), '')
    return book_names(relpath)


def name_by_tags(jobs):
    per_folder, by_name = {}, {}
    for job in jobs:
        folder = os.path.dirname(job['relpaths'][0])
        per_folder[folder] = per_folder.get(folder, 0) + 1
        title, _, _, part = book_names(job['relpaths'][0])
        if not part:
            by_name.setdefault(reader._same(title), []).append(job)
    for group in by_name.values():
        folders = [os.path.dirname(job['relpaths'][0]) for job in group]
        if len(group) < 2 or len(set(folders)) < len(group) or any(per_folder[f] > 1 for f in folders):
            continue
        tags = [reader.audio_info(job['audio'])['title'].strip() if job['audio'] else '' for job in group]
        if all(tags) and len({reader._same(tag) for tag in tags}) == len(tags):
            for job, tag in zip(group, tags):
                job['tag_name'] = tag


def book_key(title, volume):
    return f"{title}\\{volume}"


# A file's (size, mtime_ns), or (None, None): the stat the other indexers record
audio_stat = file_stat


# How a book is read into lines (2: a line split by the pause inside a quote joined, a Latin word
# cut between two cues joined, a quote's first words heard before it taken in; 3: the text rules,
# audiobook_input.tidy; 4: a quote that opens with a cry, a laugh or a sigh taken in too; 5: more
# text rules, spaces inside words among them; 6: a squeezed cue mid-book kept as a row with no
# audio; 7: such a cue near the end with no mark of a sentence left out, a word index;
# 8: a cue closed by ＊ the book's words, kept as written; 9: a chapter's heading read out a line of
# its own, audiobook_input.heading_ends; 10: an entry's name in a glossary too; 11: numbers and their titles, dates
# and their places, lines with a sign, プロローグ… and a message's end too, and a sentence cut after a quoted
# title joined, audiobook_input.AFTER_QUOTE; 12: a speech and its と言った joined too, audiobook_input.SAID, and
# プロローグ… cut off after a shorter silence, and the publisher's page out and the narrators' talk one row,
# audiobook_input.end_page; 13: a speech and its words joined over a longer silence, a word cut by one too, a full row cut
# at its longest silence, and the author's profile found by no search, audiobook_input.end_matter); a book read otherwise,
# or read without ffmpeg where there is one now, is read again
READ_RULES = 13


def _file_name(relpath):
    return name_key(relpath).rsplit('/', 1)[-1]


def _read_from(job, folders=False, hashes=None):
    named = name_key if folders else _file_name
    digest = hashlib.sha256()
    for relpath, sha in zip(job['relpaths'], hashes or _hashes(job)):
        digest.update(named(relpath).encode('utf-8'))
        digest.update(sha.encode('ascii'))
    stat = audio_stat(job['audio']) if job['audio'] else None
    digest.update(repr((named(job['audio_rel'] or ''), job['by'], stat)).encode('utf-8'))
    if job.get('mark'):
        digest.update(job['mark'].encode('utf-8'))
    if job.get('names'):
        digest.update(repr(job['names']).encode('utf-8'))
    if job.get('tag_name'):
        digest.update(job['tag_name'].encode('utf-8'))
    key = repr((name_key(job['audio_rel']), *stat)) if stat and stat[0] is not None else None
    return digest, key


def _hashes(job):
    return [file_sha256(path, control.check_stop) for path in job['subtitles']]


def _with_rules(digest, rules, heard):
    digest = digest.copy()
    digest.update(f"rules {rules} voice {heard}".encode('utf-8'))
    return digest.hexdigest()


def book_states(job, ffmpeg=None):
    # Each subtitle read once for all the states it is named in
    hashes = _hashes(job)
    digest, key = _read_from(job, hashes=hashes)
    state = _with_rules(digest, READ_RULES, bool(job['audio'] and (paths.ffmpeg_path() if ffmpeg is None else ffmpeg)))
    # A book named with its other parts (`… 上` and `… 下` made one title) was read in 3.4
    # without those names: its state then, so its silence and loudness are kept too
    # And as 3.4 named its files, with their folders
    earlier = [digest, _read_from(job, True, hashes)[0]] + (
        [_read_from(dict(job, names=None), True, hashes)[0]] if job.get('names') else [])
    return state, _earlier_states(earlier), key


def _earlier_states(digests):
    return {h for d in digests for h in [d.hexdigest()] + [
        _with_rules(d, rules, heard) for rules in range(1, READ_RULES + 1) for heard in (True, False)]}


def _states_in(job, gone_key):
    gone_key = name_key(gone_key)
    here = next((name_key(rel) for rel in job['relpaths'] if _file_name(rel) == _file_name(gone_key)), None)
    if here is None:
        return set()
    new_dir, old_dir = here[:len(here) - len(_file_name(here))], gone_key[:len(gone_key) - len(_file_name(gone_key))]

    def back(rel):
        rel = name_key(rel)
        return old_dir + rel[len(new_dir):] if rel.startswith(new_dir) else rel

    then = dict(job, relpaths=[back(rel) for rel in job['relpaths']],
                audio_rel=back(job['audio_rel']) if job['audio_rel'] else job['audio_rel'])
    hashes = _hashes(then)
    return _earlier_states([_read_from(then, True, hashes)[0]] + (
        [_read_from(dict(then, names=None), True, hashes)[0]] if job.get('names') else []))


def moved_from_3_4(job, gone_states):
    names = {_file_name(rel) for rel in job['relpaths']}
    for state, gone_key in list(gone_states.items()):
        if _file_name(gone_key) not in names:
            continue
        try:
            then = _states_in(job, gone_key)
        except control.Stopped:
            raise
        except Exception:
            continue
        if state in then:
            del gone_states[state]
            return gone_key, then
    return None, set()


def audio_key(job):
    if not job.get('audio'):
        return None
    size, mtime = audio_stat(job['audio'])
    return None if size is None else repr((name_key(job['audio_rel']), size, mtime))


def same_audio_key(a, b):
    if not a or not b:
        return False
    if a == b:
        return True
    try:
        (name_a, *stat_a), (name_b, *stat_b) = ast.literal_eval(a), ast.literal_eval(b)
    except (ValueError, SyntaxError, TypeError):
        return False
    return stat_a == stat_b and _file_name(name_a) == _file_name(name_b)


def row_audio_key(key, file_hash, before, now):
    if key:
        return key
    return now if file_hash and file_hash in before else None


def fits_now(job, old):
    if old.get('fits') != 0 or not old.get('seconds'):
        return False
    try:
        read = [reader.read_subtitle(path) for path in job['subtitles']]
        cues = read[reader.best([(i, reader.kind(c)) for i, c in enumerate(read)])]
        return bool(reader.fits(cues, old['seconds']))
    except control.Stopped:
        raise
    except Exception:
        return False


def titles_shifted(conn, source_id):
    chapters = conn.execute("SELECT chapter, title, first_rowid, lines FROM audio_chapters WHERE source_id = ?"
                            " ORDER BY chapter", (source_id,)).fetchall()
    if len(chapters) < 3:
        return False
    # One chapter at a time, by rowid: a join over the rowids read the whole table, 16 min a run
    rows = []
    for chapter, _, first, lines in chapters:
        if first is not None and lines:
            rows += [(chapter, line) for (line,) in conn.execute(
                f"SELECT line FROM {TABLE} WHERE rowid >= ? AND rowid < ? ORDER BY rowid",
                (first, first + min(lines, reader.HEAD_LINES)))]
    return reader.shifted_titles([{'title': title} for _, title, _, _ in chapters], reader.first_lines(rows)) is not None


def indexed_rows(conn, outdated=False):
    silences = ("id IN (SELECT source_id FROM audio_silences)" if conn.execute(
        "SELECT 1 FROM sqlite_master WHERE name = 'audio_silences'").fetchone() else "0")
    return {name_key(row[1]): {'id': row[0], 'hash': None if outdated and is_outdated(MEDIA, row[1], row[3]) else row[2],
                               'fits': row[4], 'seconds': row[5], 'file_hash': row[2], 'audio_key': row[6],
                               'loudness': row[7], 'silences': row[8], 'relpath': row[1]}
            for row in conn.execute("SELECT id, relpath, file_hash, index_format, audio_fits, seconds, audio_key, loudness,"
                                    f" {silences} AS silences FROM sources")}


def reads_again(conn, job, old, state, key):
    return (old['hash'] != state or bool(key and old['audio_key'] and old['audio_key'] != key)
            or fits_now(job, old) or titles_shifted(conn, old['id']))


def _lines(cues, chapters, heads=frozenset()):
    rows, left_out = reader.sentences(cues, chapters, heads)
    kept = [(reader.chapter_of(chapters, start), start, end, own_words, text)
            for start, end, text, own_words in rows if WORD_RE.search(text)]
    gaps = reader.ruby_gap_book([row[4] for row in kept])
    kept = [row[:4] + (reader.tidy(row[4], gaps), reader.tidy(row[4], gaps, True)) for row in kept]
    places = [reader.word_gaps(row[4], _mode_c) if reader.WORD_GAP.search(row[4]) else [] for row in kept]
    if reader.word_gap_book([p for line in places for p in line], len(kept)):
        kept = [row[:4] + reader.close_word_gaps(row[4], row[5], line) for row, line in zip(kept, places)]
    return rows, left_out, kept


def _first_lines(cues, chapters):
    kept = [(reader.chapter_of(chapters, start), text) for start, _, text, _ in reader.sentences(cues, chapters, frozenset())[0]
            if WORD_RE.search(text)]
    gaps = reader.ruby_gap_book([text for _, text in kept])
    taken, firsts = {}, []
    for chapter, text in kept:
        taken[chapter] = taken.get(chapter, 0) + 1
        if taken[chapter] <= reader.HEAD_LINES:
            firsts.append((chapter, reader.tidy(text, gaps)))
    return reader.first_lines(firsts)


def read_book(job):
    read = []
    for path in job['subtitles']:
        read.append(reader.read_subtitle(path))
    if not any(read):
        reader.refuse_no_cue(job['subtitles'])
    # A subtitle with no cue is not the one to read while another of the book has some
    picked = reader.best([(i, reader.kind(cues)) for i, cues in enumerate(read) if cues or not any(read)])
    cues = read[picked]
    count, own, comma = reader.shape(cues)
    info = reader.audio_info(job['audio']) if job['audio'] else None
    audio_rel, by, fits = job['audio_rel'], job['by'], None
    if info is not None:
        unreadable = job['audio'].lower().endswith(reader.MP4_EXTENSIONS) and not info['seconds']
        # An .mp3 (any file not an MP4) found by its store id or title alone says no length of itself:
        # ffmpeg reads it, the one the loudness uses (Settings, else the PATH's); none without one
        if not unreadable and not info['seconds'] and by in ('store', 'title'):
            ffmpeg = paths.ffmpeg_path()
            seconds = reader.duration(job['audio'], ffmpeg) if ffmpeg else None
            if seconds:
                info = dict(info, seconds=seconds)
        fits = reader.fits(cues, info['seconds'])
        # An audio file still being written, or found by its title alone and of another length or of
        # a length that cannot be read, is not this subtitle's audio
        if unreadable or (by in ('store', 'title') and not fits):
            info, audio_rel, by = None, None, ('unreadable' if unreadable else
                                               'length unknown' if not info['seconds'] else 'other length')
    chapters = (info['chapters'] if info else None) or [{'title': '', 'start_ms': 0}]
    # Under three chapters no title is ever moved (shifted_titles)
    titles = reader.shifted_titles(chapters, _first_lines(cues, chapters)) if len(chapters) >= 3 else None
    if titles:
        chapters = [dict(chapter, title=title) for chapter, title in zip(chapters, titles)]
    rows, left_out, kept = _lines(cues, chapters, reader.heading_ends(cues, chapters))
    title, volume, store, part = job_names(job, job['relpaths'][picked])
    if job.get('names'):
        title, volume = job['names']
    if job.get('mark'):
        volume = f"{volume} [{job['mark']}]".strip()
    facts = {
        'relpath': job['relpaths'][picked], 'title': title, 'volume': volume, 'store_id': store, 'part': part,
        'author': info['author'] if info else '', 'audio': audio_rel, 'audio_by': by,
        'audio_fits': None if fits is None else int(fits), 'audio_title': info['title'] if info else '',
        'seconds': info['seconds'] if info else None, 'cover': int(bool(info and info['cover'])),
        'shape': reader.kind(cues), 'cues': count, 'left_out': left_out, 'no_word': len(rows) - len(kept),
        'lines': len(kept), 'others': [r for i, r in enumerate(job['relpaths']) if i != picked],
    }
    return facts, chapters, kept


def _searched(text, spaced, own):
    if own == reader.END_MATTER or (own and text == reader.FREE_TALK):
        return ('',) + tuple(analyze_tokens(''))
    clean_text = fold_compat(get_clean_text(text))
    return (clean_text,) + tuple(analyze_tokens(clean_text, fold_compat(get_clean_text(spaced))))


def _prepare(job):
    try:
        facts, chapters, kept = read_book(job)
        rows = []
        for i, (chapter, start, end, own, text, spaced) in enumerate(kept):
            if i % 128 == 0:
                control.check_stop()
            clean_text, base_forms, readings, lens = _searched(text, spaced, own)
            rows.append((chapter, start, end, int(own), text, clean_text, base_forms, readings, lens,
                         stored_display_length(text, MEDIA), kanji_table.tokens(clean_text)))
        control.check_stop()
        heard = job['audio'] if facts['audio'] and facts['audio_fits'] != 0 else None
        ffmpeg = paths.ffmpeg_path()
        times, _ = voice.move([(r[0], r[1], r[2], r[3], r[4], r[7]) for r in rows], heard, ffmpeg)
        rows = [(r[0], start, end) + r[3:] for r, (start, end) in zip(rows, times)]
        control.check_stop()
    except control.Stopped:
        raise
    except Exception as e:
        return ('error', job['key'], None, f"{type(e).__name__}: {e}")
    return ('rows', job['key'], job['state'], (facts, chapters, rows))


def filtered_out(job, filtered):
    return any(name_key(rel) in filtered for rel in job['relpaths'])


def report_skipped(skipped):
    for path, kept in skipped:
        try:
            same = file_sha256(path, control.check_stop) == file_sha256(kept, control.check_stop)
        except OSError:
            same = False
        if same:
            say(f"SKIPPED_SAME_NAME {path}: the same as {kept}")
        else:
            emit("skipped_clash", f"SKIPPED_CLASH {path}: the name of {kept}", file=path)


def jobs_of(roots, audio_roots=(), unnamed=None, errors=None, skipped=None):
    subtitles, audio = walk(roots, audio_roots, unnamed, errors)
    root_of = {path: root for root, path in subtitles + audio}
    books, spare = reader.library([path for _, path in subtitles + audio])
    named = lambda path: name_key(norm_relpath(path, root_of[path]))
    # Each name belongs to one book: the first book it is the first name of, else the first that has it
    holder = {}
    for path in [book['subtitles'][0] for book in books] + [path for book in books for path in book['subtitles']]:
        holder.setdefault(named(path), path)
    jobs = []
    for book in books:
        mine = [path for path in book['subtitles'] if holder[named(path)] == path]
        for path in book['subtitles']:
            if path not in mine and skipped is not None:
                skipped.append((path, holder[named(path)]))
        if book['subtitles'][0] not in mine:
            continue
        relpaths = [norm_relpath(path, root_of[path]) for path in mine]
        jobs.append({'key': name_key(relpaths[0]), 'subtitles': mine, 'relpaths': relpaths, 'audio': book['audio'],
                     'audio_rel': norm_relpath(book['audio'], root_of[book['audio']]) if book['audio'] else None,
                     'by': book['by']})
    name_by_tags(jobs)
    mark_series(jobs)
    mark_shared_names(jobs)
    return jobs, [norm_relpath(path, root_of[path]) for path in spare]


def mark_series(jobs):
    names = {job['key']: job_names(job, job['relpaths'][0]) for job in jobs}
    parts_in = {}
    for job in jobs:
        if names[job['key']][3]:
            folder = os.path.dirname(job['relpaths'][0])
            parts_in[folder] = parts_in.get(folder, 0) + 1
    books = []
    for job in jobs:
        title, volume, _, part = names[job['key']]
        books.append((job['key'], title, volume[:len(volume) - len(part)].rstrip() if part else volume))
    named = reader.series_names(books)
    for (key, title, volume), job in zip(books, jobs):
        part = names[key][3]
        if part:
            title, volume = named.get(key, (title, volume))
            if parts_in[os.path.dirname(job['relpaths'][0])] > 1:
                volume = f'{volume} {part}'.strip()
            job['names'] = (title, volume)
        elif key in named:
            job['names'] = named[key]


def mark_shared_names(jobs):
    shared = {}
    for job in jobs:
        title, volume, store, _ = job_names(job, job['relpaths'][0])
        title, volume = job.get('names') or (title, volume)
        shared.setdefault((title, volume), []).append((store, job))
    for group in shared.values():
        if len(group) < 2:
            continue
        stores = [store for store, _ in group]
        plain, number = False, 1
        for store, job in sorted(group, key=lambda item: item[1]['key']):
            if store and stores.count(store) == 1:
                job['mark'] = store
            elif not plain:
                plain = True
            else:
                number += 1
                job['mark'] = str(number)


# How a book's loudness is measured: from its sentences (2); an index measured another way is measured again
LEVEL_METHOD = '2'


def sentence_spans(conn, source_id):
    first, count = conn.execute("SELECT MIN(first_rowid), SUM(lines) FROM audio_chapters WHERE source_id = ?",
                                (source_id,)).fetchone()
    if first is None or not count:
        return []
    return conn.execute("SELECT t.start_ms, t.end_ms FROM line_times t LEFT JOIN audio_lines l ON l.rowid = t.rowid "
                        "WHERE t.rowid BETWEEN ? AND ? AND (l.own IS NULL OR l.own != ?) ORDER BY t.rowid",
                        (first, first + count - 1, TEXT_ONLY)).fetchall()


# A book's share of the reading, by its subtitle's bytes, which follow its hours of audio: 1 to
# read it, 2.2 with its audio, whose line edges are read too
AUDIO_READ_WEIGHT = 2.2

# The passes after the reading (with ffmpeg: the loudness, then the silence while the Library's
# switch is on) are timed in seconds of their own, by the subtitles' bytes and this machine's own pace
# (audio_pace: its last whole run of each, else a few seconds of the books). Not by the reading's speed:


def subtitle_size(job):
    try:
        return max(sum(os.path.getsize(path) for path in job['subtitles']), 1)
    except OSError:
        return 1


def book_weight(job):
    size = subtitle_size(job)
    return size * AUDIO_READ_WEIGHT if job.get('audio') else size


def pass_threads(name, workers):
    if name == 'levels':
        return max(1, workers)
    return 1 if paths.on_phone() else max(min(2, workers), workers // SCAN_SHARE)


def pass_seconds(name, size, workers, db=None, count=None):
    if size <= 0:
        return 0.0
    threads = pass_threads(name, workers)
    if count is not None and count > 0:
        threads = min(threads, count)
    return audio_pace.seconds(db or DB_PATH, name, threads, size=size)


def silence_bytes(conn, skip=()):
    if not paths.silence_scan() or not paths.ffmpeg_path():
        return 0
    return sum(size or 0 for source_id, size in conn.execute(
        "SELECT id, file_size FROM sources WHERE audio IS NOT NULL AND COALESCE(audio_fits, 1) != 0 AND lines > 0"
        " AND id NOT IN (SELECT source_id FROM audio_silences)") if source_id not in skip)


def longest_first(todo, seconds_at=2):
    return sorted((item for item in todo if item[1]), key=lambda item: -(item[seconds_at] or float('inf')))


class AudioClock:

    def __init__(self, seconds, threads):
        known = [s for s in seconds if s]
        self.fill = sum(known) / len(known) if known else 1.0
        self.total = sum(s or self.fill for s in seconds)
        self.count = len(seconds)
        self.threads = threads
        self.heard = 0.0
        self.books = 0
        self.part = {}
        self.lock = threading.Lock()
        self.start = time.monotonic()

    def hearing(self, key, seconds):
        most = seconds or self.fill

        def heard(at):
            with self.lock:
                self.part[key] = min(max(at, 0), most)
        return heard

    def book_done(self, seconds, key=None):
        with self.lock:
            self.part.pop(key, None)
            self.heard += seconds or self.fill
            self.books += 1
        return self.left()

    def left_or(self, estimate):
        left = self.left()
        return left if left is not None else max(estimate - (time.monotonic() - self.start), 0.0)

    def left(self):
        spent = time.monotonic() - self.start
        with self.lock:
            reading = sum(self.part.values())
        if reading:
            heard = self.heard + reading
            # A book of 7 h takes its 3 threads 20 to 30 s: a run of a few new books showed no time
            # left until its first book ended
            return None if spent < 2 else spent * max(self.total - heard, 0) / heard
        if self.books < min(self.threads, self.count) or spent < 2 or self.heard <= 0:
            return None
        left = self.count - self.books
        to_go = max(self.total - self.heard, 0)
        # With 150 books on 9 threads, counting only the books ended, the first figure was
        # 29.5 s for 21.3 s left, the books on the threads a third of what was heard
        part = min(self.threads, left) * to_go / left / 2 if left > 0 else 0
        return spent * (to_go - part) / (self.heard + part)


def measure_levels(conn, audio_of, workers, then=0.0):
    ffmpeg = paths.ffmpeg_path()
    if not ffmpeg:
        return
    conn.execute("CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT NOT NULL)")
    if (conn.execute("SELECT v FROM meta WHERE k = 'loudness_method'").fetchone() or ('',))[0] != LEVEL_METHOD:
        conn.execute("UPDATE sources SET loudness = NULL")
        conn.execute("INSERT INTO meta(k, v) VALUES ('loudness_method', ?) ON CONFLICT(k) DO UPDATE SET v = excluded.v",
                     (LEVEL_METHOD,))
        conn.commit()
    todo = [(row[0], audio_of.get(name_key(row[1])), row[2], row[3] != 0, row[4], row[5]) for row in conn.execute(
        "SELECT id, audio, seconds, audio_fits, relpath, file_size FROM sources WHERE audio IS NOT NULL AND loudness IS NULL"
        " ORDER BY id")]
    todo = longest_first(todo)
    if not todo:
        return
    say(f"Measuring the loudness of {len(todo)} audiobook(s)...")
    threads = min(pass_threads('levels', workers), len(todo))
    size = sum(item[5] or 0 for item in todo)
    estimate = pass_seconds('levels', size, workers, count=len(todo))
    control.phase('levels', 0, len(todo), estimate + then,
                  record={'bytes': size, **audio_pace.work('levels', [item[2] for item in todo], threads)})
    clock = AudioClock([item[2] for item in todo], threads)
    measured = done = 0
    queue = iter(todo)
    running = {}
    fell_back = set()
    with ThreadPoolExecutor(threads) as pool:
        while True:
            # A new book starts as soon as one ends, two a thread at most with their sentences read: no
            # thread waits for the slowest book of a batch, and the time left moves at one pace
            while len(running) < threads * 2 and not stop_requested():
                item = next(queue, None)
                if item is None:
                    break
                source_id, audio, seconds, fits, relpath, _ = item
                spans = sentence_spans(conn, source_id) if fits else None
                running[pool.submit(reader.loudness, audio, seconds, ffmpeg, spans,
                                    fell_back=lambda key=source_id: fell_back.add(key))] = (source_id, seconds, relpath)
            if stop_requested():
                for future in [future for future in running if future.cancel()]:
                    del running[future]
            if not running:
                break
            for future in wait(running, return_when=FIRST_COMPLETED)[0]:
                source_id, seconds, relpath = running.pop(future)
                value = future.result()
                if value is not None:
                    conn.execute("UPDATE sources SET loudness = ? WHERE id = ?", (value, source_id))
                    measured += 1
                # A subtitle that fits its audio and whose sentences could not be measured (ffmpeg
                # ended, out of memory) says so: its level is the stretches' then, an intro and an outro in it
                if source_id in fell_back:
                    say(f"Measured the loudness of {relpath} by stretches of its audio: its sentences could not be measured.")
                done += 1
                clock.book_done(seconds)
                # Stored before the phase is told, as scan_silences does: a stop there keeps it
                conn.commit()
                control.phase('levels', done, len(todo), clock.left_or(estimate) + then)
            conn.commit()
    say(f"Measured the loudness of {measured} audiobook(s).")


# The books whose silence is found at once: half the index workers, and two wherever more than one works. One
# ffmpeg keeps one core busy (voice.silence_command). Seconds for an hour of audio on a 24-thread PC with 12
# workers: 2.1 for one book alone, 0.9 at four, 0.5 at eight, no better at twelve. On a phone one: 4.6 alone, 4.4
# at two, with a quarter more CPU.
SCAN_SHARE = 2


def scan_silences(conn, audio_of, workers):
    if not paths.silence_scan():
        gone = conn.execute("DELETE FROM audio_silences").rowcount
        if gone:
            conn.commit()
            say(f"Removed the silence of {gone} audiobook(s).")
        return
    ffmpeg = paths.ffmpeg_path()
    if not ffmpeg:
        return
    # An index from before the method was recorded found its silence by this one
    conn.execute("CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT NOT NULL)")
    method = conn.execute("SELECT v FROM meta WHERE k = 'silence_method'").fetchone()
    if method is not None and method[0] != SILENCE_METHOD:
        gone = conn.execute("DELETE FROM audio_silences").rowcount
        if gone:
            say(f"Finding the silence of every audiobook again: it is now found another way ({gone} found before).")
    if method is None or method[0] != SILENCE_METHOD:
        conn.execute("INSERT INTO meta(k, v) VALUES ('silence_method', ?) ON CONFLICT(k) DO UPDATE SET v = excluded.v",
                     (SILENCE_METHOD,))
        conn.commit()
    todo = [(row[0], audio_of.get(name_key(row[1])), row[2], row[3]) for row in conn.execute(
        "SELECT id, audio, seconds, file_size FROM sources WHERE audio IS NOT NULL AND COALESCE(audio_fits, 1) != 0"
        " AND lines > 0 AND id NOT IN (SELECT source_id FROM audio_silences) ORDER BY id")]
    todo = longest_first(todo)
    if not todo:
        return
    hours = sum(seconds or 0 for _, _, seconds, _ in todo) / 3600
    say(f"Finding the silence of {len(todo)} audiobook(s), {hours:.0f} h of audio...")
    threads = min(pass_threads('silences', workers), len(todo))
    size = sum(item[3] or 0 for item in todo)
    estimate = pass_seconds('silences', size, workers, count=len(todo))
    control.phase('silences', 0, len(todo), estimate,
                  record={'bytes': size, **audio_pace.work('silences', [item[2] for item in todo], threads)})
    found = done = 0
    clock = AudioClock([seconds for _, _, seconds, _ in todo], threads)
    heard = {source_id: seconds for source_id, _, seconds, _ in todo}
    pool = ThreadPoolExecutor(threads)
    try:
        futures = {pool.submit(voice.whole_silences, path, ffmpeg, seconds, stop_requested,
                               clock.hearing(source_id, seconds)): source_id
                   for source_id, path, seconds, _ in todo}
        pending = set(futures)
        # Each second, not only as a book ends: a book takes its thread tens of seconds
        while pending and not stop_requested():
            finished, pending = wait(pending, timeout=1, return_when=FIRST_COMPLETED)
            for future in finished:
                source_id = futures[future]
                silences = future.result()
                done += 1
                if silences is not None:
                    conn.execute("INSERT OR REPLACE INTO audio_silences VALUES (?, ?)",
                                 (source_id, voice.pack_silences(silences)))
                    conn.commit()
                    found += 1
                clock.book_done(heard[source_id], source_id)
            control.phase('silences', done, len(todo), clock.left_or(estimate))
    finally:
        pool.shutdown(wait=True, cancel_futures=True)
    say(f"Found the silence of {found} audiobook(s).")


def build_tables(conn, db=None):
    ensure_line_lengths(conn, db or DB_PATH, TABLE, MEDIA, paths.index_workers())
    if stop_requested():
        return
    ensure_ruby_lexicon(conn, TABLE, MEDIA, paths.index_workers())
    if stop_requested():
        return
    kanji_table.build(conn, TABLE)


def create_tables(conn):
    conn.execute(SOURCES_SCHEMA)
    have = {row[1] for row in conn.execute("PRAGMA table_info(sources)")}
    if 'loudness' not in have:
        conn.execute("ALTER TABLE sources ADD COLUMN loudness REAL")
    if 'audio_key' not in have:
        conn.execute("ALTER TABLE sources ADD COLUMN audio_key TEXT")
    conn.execute(f'''
        CREATE VIRTUAL TABLE IF NOT EXISTS {TABLE} USING fts5(
            source_id UNINDEXED,
            file UNINDEXED,
            line UNINDEXED,
            clean_text UNINDEXED,
            base_forms,
            readings,
            tokenize = "unicode61"
        )
    ''')
    conn.execute(TIMES_SCHEMA)
    conn.execute(LINES_SCHEMA)
    conn.execute(CHAPTERS_SCHEMA)
    conn.execute(SILENCES_SCHEMA)
    ensure_format_column(conn)
    ensure_stat_columns(conn)


def drop_book(conn, source_id):
    for table, column in (("sources", "id"), ("audio_chapters", "source_id"), ("audio_silences", "source_id")):
        conn.execute(f"DELETE FROM {table} WHERE {column} = ?", (source_id,))


@control.owned(lambda: DB_PATH)
def run_tables():
    say(f"Building the audiobook index's tables ({DB_PATH})...")
    with control.connection(DB_PATH) as conn:
        if conn.execute("SELECT 1 FROM sqlite_master WHERE name = ?", (TABLE,)).fetchone() is None:
            say("Tables ready: no audiobook index yet.")
            return
        build_tables(conn)
        if not stop_requested():
            line_repeats.ensure(conn, MEDIA, DB_PATH, paths.index_workers(), show=True)
    if stop_requested():
        emit("stopped", "STOPPED")
    else:
        say("Tables ready.")


@control.owned(lambda: DB_PATH)
def run_audiobook_indexer(force=False, outdated=False, allow_removal=False):
    roots = paths.media_roots(MEDIA)
    say(f"Starting audiobook indexer on {roots} (force={force}, outdated={outdated})...")
    if not roots or not paths.media_enabled(MEDIA):
        emit("root_not_set", "ROOT_NOT_SET audio", media=MEDIA)
        say("No audiobooks folder is set (Library tab). Nothing was changed.")
        return
    audio_roots = paths.audio_media_roots()
    # A missing audio folder stops the run too: read without it, every book whose audio is there
    # would lose its audio
    if any(not os.path.isdir(root) for root in roots + audio_roots):
        missing = next(root for root in roots + audio_roots if not os.path.isdir(root))
        emit("root_missing", f"ROOT_MISSING {missing}", folder=missing)
        say("Audiobook indexing aborted: an audiobooks folder does not exist. Nothing was changed.")
        return
    paths.make_dirs(os.path.dirname(os.path.abspath(DB_PATH)))

    with control.connection(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        if force:
            say("Force rebuild requested. Dropping existing tables in audio.db...")
            for t in (TABLE, "sources", "line_times", "audio_lines", "audio_chapters", "audio_silences", "line_lengths",
                      "token_lengths", "ruby_lexicon"):
                conn.execute(f"DROP TABLE IF EXISTS {t}")
            kanji_table.drop(conn, TABLE)
            line_repeats.drop(conn, MEDIA)
            conn.commit()
        create_tables(conn)
        report_outdated(conn, MEDIA)
        conn.commit()
        top = conn.execute(f"SELECT rowid FROM {TABLE} ORDER BY rowid DESC LIMIT 1").fetchone()
        build_tables(conn)
        lengths = has_line_lengths(conn)
        control.check_stop()
        kanji = kanji_table.ready(conn, TABLE)
        existing = indexed_rows(conn, outdated)
        deleted_rows = inserted_rows = 0
        floor = top[0] if top else 0
        next_rowid = floor + 1
        replaced = []
        new_or_updated = skipped = failed = removed = 0
        kept_silences = kept_levels = 0
        swept = [0]

        def flush():
            nonlocal deleted_rows
            control.check_stop()
            if replaced:
                marks = ",".join("?" * len(replaced))
                deleted_rows += conn.execute(f"DELETE FROM {TABLE} WHERE rowid <= ? AND source_id IN ({marks})",
                                             [floor] + replaced).rowcount
                replaced.clear()
            if kanji and deleted_rows != swept[0]:
                kanji_table.drop_orphans(conn, TABLE)
                swept[0] = deleted_rows
            conn.commit()
            control.committed(new_or_updated, skipped, removed)

        unnamed, walk_errors = [], []
        skipped_names = []
        jobs, spare = jobs_of(roots, audio_roots, unnamed, walk_errors, skipped_names)
        report_unnamed(unnamed, list(roots) + list(audio_roots))
        report_skipped(skipped_names)
        unread = report_unreadable(walk_errors, list(roots) + list(audio_roots))
        filtered = filtered_names(paths.filtered_list(), MEDIA)
        n_filtered = sum(1 for job in jobs if filtered_out(job, filtered))
        jobs = [job for job in jobs if not filtered_out(job, filtered)]
        say(f"Found {len(jobs)} audiobook subtitle(s) and {sum(1 for j in jobs if j['audio']) + len(spare)} audio file(s).")
        emit("total", f"TOTAL {len(jobs)}", quiet=True, total=len(jobs))
        if n_filtered:
            emit("filtered", f"FILTERED {n_filtered}", count=n_filtered)
        # A book's row is kept under the subtitle it was read from, which need not be its set's first
        # (`Book.ja.srt` over `Book.srt`): found by any of them, and none of them removed
        for job in jobs:
            if job['key'] not in existing:
                held = next((name_key(rel) for rel in job['relpaths'] if name_key(rel) in existing), None)
                if held:
                    existing[job['key']] = existing[held]
        # A book's other names that have a row of their own, from when each was a book: those rows go
        # when the book takes its row, in the same commit. A name belongs to one book (jobs_of)
        absorbed = {}
        for job in jobs:
            own = existing.get(job['key'])
            spare_rows = {existing[k]['id']: k for k in map(name_key, job['relpaths'])
                          if k in existing and existing[k]['id'] != own['id']} if own else {}
            if spare_rows:
                absorbed[job['key']] = spare_rows
        on_disk = {name_key(rel) for job in jobs for rel in job['relpaths']}
        indexed_before = set(existing)

        def absorb(key, relpath):
            nonlocal removed
            for source_id, name in absorbed.pop(key, {}).items():
                drop_book(conn, source_id)
                # Its reading place, bookmarks and notes go to the book that took it, as a moved book's do
                if name != name_key(relpath):
                    audio_names.record_move(conn, name, relpath)
                replaced.append(source_id)
                removed += 1
                say(f"Removed audiobook: {name} (now one book with {key})")

        # A book whose row is gone from its name but whose state is a gone row's was moved: it takes
        # that row over, its id, silence and loudness, and the row is not removed
        gone_states = {row['file_hash']: key for key, row in existing.items()
                       if key not in on_disk and row['file_hash']}
        moved_from = set()

        workers = paths.index_workers() if len(jobs) > 1 else 1
        if workers > 1:
            say(f"Workers: {workers}")
        control.phase('preparation', total=len(jobs))

        ffmpeg = bool(paths.ffmpeg_path())

        def state_of(job):
            try:
                return book_states(job, ffmpeg), None
            except control.Stopped:
                raise
            except Exception as e:
                return (None, set(), None), f"{type(e).__name__}: {e}"

        changed = []
        with ThreadPoolExecutor(max(1, workers)) as pool:
            for job, ((state, before, key), error) in zip(jobs, pool.map(state_of, jobs)):
                control.check_stop()
                old = existing.get(job['key'])
                moved = None if old or error else gone_states.pop(state, None)
                if not (old or error or moved):
                    moved, then = moved_from_3_4(job, gone_states)
                    before = before | then
                if moved:
                    old = existing[job['key']] = existing[moved]
                    moved_from.add(moved)
                    job['moved'] = moved
                if error:
                    # Its state unread, a row from before audio_key keeps the hash that proves which audio
                    # its silence and loudness were found in: blanked, they were found again at the next run
                    if old and (old['audio_key'] or not job.get('audio')):
                        conn.execute("UPDATE sources SET file_hash = '' WHERE id = ?", (old['id'],))
                    failed += 1
                    control.looked_at()
                    emit("failed", f"FAILED {job['relpaths'][0]}: {error}", file=job['relpaths'][0], error=error)
                # The state names files without their folders: audio moved into a folder is read again for
                # its new path, its silence and loudness kept
                elif not moved and old and not reads_again(conn, job, old, state, key):
                    skipped += 1
                    absorb(job['key'], old['relpath'])
                    # An unchanged book counts as looked at, as an unchanged file of the other media does
                    # (preparation.prepare_changed): one book read again of 453 said 「解析 1 / 453 件」
                    control.looked_at()
                    # Read from this audio: a row from before the column gets its key
                    if key and not old['audio_key']:
                        conn.execute("UPDATE sources SET audio_key = ? WHERE id = ? AND audio IS NOT NULL", (key, old['id']))
                else:
                    job['state'], job['before'], job['audio_key'] = state, sorted(before), key
                    changed.append(job)
        by_key = {job['key']: job for job in changed}

        def same_audio(job, old):
            return bool(old and job['audio_key']) and same_audio_key(row_audio_key(
                old['audio_key'], old['file_hash'], job['before'], job['audio_key']), job['audio_key'])

        meta_written = False
        pending, last_commit = 0, time.monotonic()
        stopped = False
        done = skipped + failed
        weight = {job['key']: book_weight(job) for job in changed}
        weight_total, weight_done = sum(weight.values()), 0
        # The passes after the reading, in seconds: the books read now and those still waiting for one
        after = 0.0
        if paths.ffmpeg_path():
            again = {existing[job['key']]['id'] for job in changed if job['key'] in existing}
            # A book read again with the audio its silence was found in keeps it. Its loudness only where every
            # sentence keeps its times, which new rules change in nearly every book: it counts as measured again
            kept = [same_audio(job, existing.get(job['key'])) for job in changed]
            heard_now = sum(subtitle_size(job) for job in changed if job.get('audio'))
            waiting = sum(size or 0 for source_id, size in conn.execute(
                "SELECT id, file_size FROM sources WHERE audio IS NOT NULL AND loudness IS NULL") if source_id not in again)
            after = pass_seconds('levels', heard_now + waiting, workers)
            if paths.silence_scan():
                heard = [job for job, same in zip(changed, kept) if job.get('audio') and not (
                    same and existing[job['key']]['silences'])]
                found_now, found_before = sum(map(subtitle_size, heard)), silence_bytes(conn, again)
                if found_now or found_before:
                    # A run started without the Library's estimate, on a machine that has said nothing yet
                    audio = [job['audio'] for job in (heard if found_now else jobs) if job.get('audio')]
                    audio_pace.measure(DB_PATH, audio, paths.ffmpeg_path(), min(
                        pass_threads('silences', paths.index_workers()), len(audio)), stop_requested)
                after += pass_seconds('silences', found_now + found_before, paths.index_workers())
        for kind, key, state, payload in parallel_map(_prepare, changed, workers if len(changed) > 1 else 1,
                                                      stop=stop_requested):
            if stop_requested():
                stopped = True
                break
            done += 1
            weight_done += weight[key]
            job = by_key[key]
            emit("progress", f"PROGRESS {done}/{len(jobs)} {job['relpaths'][0]}", quiet=True, done=done,
                 total=len(jobs), file=job['relpaths'][0], weight_done=weight_done, weight_total=weight_total,
                 after=round(after, 1))
            old = existing.get(key)
            if kind == 'error':
                if old:
                    # Its audio_key first, where its hash is the proof (row_audio_key): the blank hash is not
                    kept = None if old['audio_key'] else row_audio_key(None, old['file_hash'], job['before'], job['audio_key'])
                    conn.execute("UPDATE sources SET file_hash = '', audio_key = COALESCE(audio_key, ?) WHERE id = ?",
                                 (kept, old['id']))
                failed += 1
                emit("failed", f"FAILED {job['relpaths'][0]}: {payload}", file=job['relpaths'][0], error=str(payload))
                continue
            control.phase('writing', done - 1, len(jobs))
            facts, chapters, rows = payload
            rows = list(rows)
            if not meta_written:
                write_tokenizer_meta(conn, 1)
                meta_written = True
            relpath = facts['relpath']
            old = old or existing.get(name_key(relpath))
            absorb(key, relpath)
            stat = audio_stat(job['subtitles'][job['relpaths'].index(relpath)])
            # The silence and the loudness depend on the audio, the loudness on the sentences' times
            # too when the subtitle fits (measure_levels): kept while those are what they were found from
            same = bool(facts['audio']) and same_audio(job, old)
            fits = facts['audio_fits'] != 0
            keep_silences = same and fits and bool(old['silences'])
            loudness = None
            if same and old['loudness'] is not None and (old['fits'] != 0) == fits and (
                    not fits or [tuple(s) for s in sentence_spans(conn, old['id'])] == [(r[1], r[2]) for r in rows if r[3] != TEXT_ONLY]):
                loudness = old['loudness']
            values = (relpath, state, facts['title'], facts['volume'], facts['part'], facts['store_id'], facts['author'],
                      facts['audio'], facts['audio_by'], facts['audio_fits'], facts['audio_title'], facts['seconds'],
                      facts['cover'], facts['shape'], facts['cues'], facts['left_out'], facts['no_word'], facts['lines'],
                      json.dumps(facts['others'], ensure_ascii=False), datetime.now().isoformat(' '),
                      INDEX_FORMAT[MEDIA], *stat, loudness, job['audio_key'] if facts['audio'] else None)
            columns = ("relpath, file_hash, title, volume, part, store_id, author, audio, audio_by, audio_fits, "
                       "audio_title, seconds, cover, shape, cues, left_out, no_word, lines, others, indexed_at, "
                       "index_format, file_size, file_mtime_ns, loudness, audio_key")
            if old:
                source_id = old['id']
                replaced.append(source_id)
                conn.execute(f"UPDATE sources SET {', '.join(c + ' = ?' for c in columns.split(', '))} WHERE id = ?",
                             values + (source_id,))
                conn.execute("DELETE FROM audio_chapters WHERE source_id = ?", (source_id,))
                # Moved, or its row now under another of its subtitles' names
                if job.get('moved') or name_key(old['relpath']) != name_key(relpath):
                    audio_names.record_move(conn, job.get('moved') or old['relpath'], relpath)
            else:
                source_id = conn.execute(f"INSERT INTO sources ({columns}) VALUES ({', '.join('?' * len(values))})",
                                         values).lastrowid
                audio_names.forget_move(conn, relpath)
            new_or_updated += 1
            kept_silences += keep_silences
            kept_levels += loudness is not None
            file_key = book_key(facts['title'], facts['volume'])
            inserted_rows += conn.executemany(
                f"INSERT INTO {TABLE}(rowid, source_id, file, line, clean_text, base_forms, readings) VALUES (?, ?, ?, ?, ?, ?, ?)",
                [(next_rowid + i, source_id, file_key) + r[4:8] for i, r in enumerate(rows)]).rowcount
            conn.executemany("INSERT OR REPLACE INTO line_times VALUES (?, ?, ?)",
                             [(next_rowid + i, r[1], r[2]) for i, r in enumerate(rows)])
            conn.executemany("INSERT OR REPLACE INTO audio_lines VALUES (?, ?, ?)",
                             [(next_rowid + i, r[0], r[3]) for i, r in enumerate(rows)])
            first, count = {}, {}
            for i, r in enumerate(rows):
                first.setdefault(r[0], next_rowid + i)
                count[r[0]] = count.get(r[0], 0) + 1
            conn.executemany("INSERT INTO audio_chapters VALUES (?, ?, ?, ?, ?, ?)",
                             [(source_id, n, chapter['title'], chapter['start_ms'], first.get(n), count.get(n, 0))
                              for n, chapter in enumerate(chapters)])
            if not keep_silences:
                conn.execute("DELETE FROM audio_silences WHERE source_id = ?", (source_id,))
            if lengths:
                write_line_lengths(conn, ((next_rowid + i, r[9]) for i, r in enumerate(rows)), MEDIA, computed=True)
            write_token_lengths(conn, ((next_rowid + i, r[8]) for i, r in enumerate(rows)))
            if kanji:
                kanji_table.write(conn, TABLE, ((next_rowid + i, r[10]) for i, r in enumerate(rows)), computed=True)
            next_rowid += len(rows)
            heard = "with its audio" if facts['audio'] else f"no audio ({facts['audio_by']})" if facts['audio_by'] else "no audio"
            say(f"Indexed audiobook: {relpath} ({len(rows)} sentences, {len(chapters)} chapters, {heard})")
            pending += 1
            if pending >= COMMIT_EVERY_FILES or time.monotonic() - last_commit >= COMMIT_EVERY_SECONDS:
                flush()
                pending, last_commit = 0, time.monotonic()
        control.check_stop()
        flush()
        if kept_silences or kept_levels:
            say(f"Kept the silence of {kept_silences} and the loudness of {kept_levels} audiobook(s) read again:"
                " their audio has not changed.")

        if not stopped:
            gone_now = {k for k in set(existing) - on_disk - moved_from if not unread_folder(k, unread)}
            gone, _ = held_removals(len({row['id'] for row in existing.values()}), gone_now, filtered, allow_removal,
                                    moved_copies(conn, gone_now, on_disk, indexed_before))
            control.phase('removals', total=len(gone))
            for key in sorted(gone):
                control.check_stop()
                source_id = existing[key]['id']
                deleted_rows += conn.execute(f"DELETE FROM {TABLE} WHERE source_id = ?", (source_id,)).rowcount
                drop_book(conn, source_id)
                removed += 1
                say(f"Removed {'filtered' if key in filtered else 'deleted'} audiobook: {key}")

        # The side tables' rows whose sentence is gone (a book read again or removed), cleared in a
        # commit of their own before the passes a stop may cut short; also at a run that finds some
        # left (each table holds one row per sentence, so the counts say)
        if deleted_rows or side_rows_left(conn):
            for side in SIDE_TABLES:
                conn.execute(f"DELETE FROM {side} WHERE rowid NOT IN (SELECT id FROM {TABLE}_docsize)")
            drop_orphan_lengths(conn, TABLE)
            # The kanji table's too: flush() sweeps it only after the passes, which a stop skips
            if kanji and deleted_rows != swept[0]:
                kanji_table.drop_orphans(conn, TABLE)
                swept[0] = deleted_rows
            conn.commit()

        if not stopped:
            measure_levels(conn, {name_key(job['audio_rel']): job['audio'] for job in jobs if job['audio_rel']}, workers,
                           then=pass_seconds('silences', silence_bytes(conn), paths.index_workers()))
            stopped = stop_requested()

        write_tokenizer_meta(conn, 0)
        conn.execute("CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT NOT NULL)")
        # Every audio file on disk no book ended with: one no subtitle took, and one a book
        # refused (still being written, or of another length)
        used = {name_key(row[0]) for row in conn.execute("SELECT audio FROM sources WHERE audio IS NOT NULL")}
        heard = spare + [job['audio_rel'] for job in jobs if job['audio_rel']]
        unused = sorted({rel for rel in heard if name_key(rel) not in used})
        conn.execute("INSERT INTO meta(k, v) VALUES ('audio_without_subtitle', ?) ON CONFLICT(k) DO UPDATE SET v = excluded.v",
                     (json.dumps(unused, ensure_ascii=False),))
        flush()
        if not stopped:
            line_repeats.ensure(conn, MEDIA, DB_PATH, paths.index_workers())
            compact_if_worth(conn, TABLE, deleted_rows, inserted_rows)
            # Last: the books can be searched while their silence is found
            scan_silences(conn, {name_key(job['audio_rel']): job['audio'] for job in jobs if job['audio_rel']},
                          paths.index_workers())
            stopped = stop_requested()
        if stopped:
            emit("stopped", "STOPPED")

    emit("summary", f"Audiobook indexing complete! Skipped {skipped} unchanged files. Indexed {new_or_updated} new/updated books. Removed {removed} deleted."
         + (f" Failed {failed}." if failed else ""),
         unchanged=skipped, indexed=new_or_updated, removed=removed, failed=failed)


def check():
    roots = paths.media_roots(MEDIA)
    conn = sqlite3.connect(read_only_uri(DB_PATH), uri=True)
    jobs, spare = jobs_of(roots, paths.audio_media_roots())
    filtered = filtered_names(paths.filtered_list(), MEDIA)
    jobs = [job for job in jobs if not filtered_out(job, filtered)]
    indexed = {name_key(relpath): (source_id, lines, audio, left_out, is_outdated(MEDIA, relpath, fmt), file_hash)
               for source_id, relpath, lines, audio, left_out, fmt, file_hash
               in conn.execute("SELECT id, relpath, lines, audio, left_out, index_format, file_hash FROM sources")}
    spans = {source_id: (first, last, rows) for source_id, first, last, rows in conn.execute(
        f"SELECT source_id, MIN(rowid), MAX(rowid), COUNT(*) FROM {TABLE} GROUP BY source_id")}
    counted = {source_id: span[2] for source_id, span in spans.items()}
    out = {'books': len(indexed), 'rows': sum(counted.values()),
           'with_audio': sum(1 for v in indexed.values() if v[2]), 'left_out': sum(v[3] for v in indexed.values()),
           'on_disk_not_indexed': 0, 'indexed_not_on_disk': 0, 'rows_differ': 0, 'audio_differs': 0,
           'rows_differ_older_rules': 0, 'unreadable': 0}
    seen = set()
    for job in jobs:
        try:
            facts, _, kept = read_book(job)
        except control.Stopped:
            raise
        except (OSError, reader.subtitle_input.SubtitleInputError) as e:
            # A book the index run reports FAILED (a subtitle no encoding reads) is counted, not a traceback
            out['unreadable'] += 1
            seen.update(name_key(rel) for rel in job['relpaths'])
            say(f"UNREADABLE {job['relpaths'][0]}: {type(e).__name__}: {e}")
            continue
        key = name_key(facts['relpath'])
        seen.add(key)
        if key not in indexed:
            out['on_disk_not_indexed'] += 1
            continue
        source_id, lines, audio, _, older, file_hash = indexed[key]
        # A book read by older rules (INDEX_FORMAT, READ_RULES) keeps their rows until Index library reads it again
        differs = int(not (len(kept) == lines == counted.get(source_id, 0)))
        if differs and not older:
            state, before, _ = book_states(job)
            older = file_hash != state and file_hash in before
        out['rows_differ_older_rules' if older else 'rows_differ'] += differs
        out['audio_differs'] += int((audio or None) != (facts['audio'] or None))
    out['indexed_not_on_disk'] = len(set(indexed) - seen)
    one = lambda sql: conn.execute(sql).fetchone()[0]
    out['rows_without_time'] = one(f"SELECT COUNT(*) FROM {TABLE}_docsize d WHERE NOT EXISTS (SELECT 1 FROM line_times t WHERE t.rowid = d.id)")
    out['times_without_row'] = one(f"SELECT COUNT(*) FROM line_times t WHERE NOT EXISTS (SELECT 1 FROM {TABLE}_docsize d WHERE d.id = t.rowid)")
    out['rows_without_chapter'] = one(f"SELECT COUNT(*) FROM {TABLE}_docsize d WHERE NOT EXISTS (SELECT 1 FROM audio_lines l WHERE l.rowid = d.id)")
    out['times_backwards'] = one("SELECT COUNT(*) FROM line_times WHERE end_ms <= start_ms")
    out['chapter_rows_differ'] = one("SELECT COUNT(*) FROM sources s WHERE s.lines != (SELECT COALESCE(SUM(c.lines), 0) FROM audio_chapters c WHERE c.source_id = s.id)")
    out['rows_of_no_book'] = one(f"SELECT COUNT(*) FROM {TABLE} WHERE source_id NOT IN (SELECT id FROM sources)")
    # A book's rows are one run from its first chapter's first row: the player, Media and the counts read it so
    firsts = dict(conn.execute("SELECT source_id, MIN(first_rowid) FROM audio_chapters GROUP BY source_id"))
    out['runs_broken'] = sum(1 for source_id, (first, last, rows) in spans.items()
                             if not (firsts.get(source_id) == first and last - first + 1 == rows))
    out['names_shared'] = one("SELECT COUNT(*) FROM (SELECT 1 FROM sources GROUP BY title, volume HAVING COUNT(*) > 1)")
    if conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'audio_silences'").fetchone():
        out['with_silences'] = one("SELECT COUNT(*) FROM audio_silences")
        out['silences_of_no_book'] = one("SELECT COUNT(*) FROM audio_silences WHERE source_id NOT IN (SELECT id FROM sources)")
    conn.close()
    for name, value in out.items():
        say(f"{name} {value}")
    bad = sum(value for name, value in out.items()
              if name not in ('books', 'rows', 'with_audio', 'left_out', 'unreadable', 'with_silences'))
    say("CHECK OK" if not bad else "CHECK FAILED")
    return not bad


if __name__ == "__main__":
    if "--check" in sys.argv:
        sys.exit(0 if check() else 1)
    from aobana.indexing.process_tree import cli_owner
    cli_owner('aobana.indexing.audiobook_indexer')
    start_output()
    if "--tables" in sys.argv:
        if os.path.exists(DB_PATH):
            run_tables()
        sys.exit(0)
    # The books' names before the run, for the server to move their places to new names (audio_names)
    waiting = bool(audio_names.kept())
    names = audio_names.before(DB_PATH)
    if names:
        audio_names.keep(names)
    run_audiobook_indexer(force="--force" in sys.argv, outdated="--outdated" in sys.argv,
                          allow_removal=removal_allowed(sys.argv))
    renamed = audio_names.renamed_since(names, DB_PATH)
    # Under Index library (--jsonl) the server moves them as soon as this ends
    if renamed and "--jsonl" not in sys.argv:
        print(f"{len(renamed)} audiobook(s) renamed: their reading places move when Aobana next starts or indexes")
    elif names and not waiting and renamed is not None:
        audio_names.keep({})
