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
from aobana.indexing import audiobook_voice as voice
from aobana.indexing import kanji_table, line_repeats, run_control as control
from aobana.indexing.preparation import file_stat
from aobana.utils import (
    ALLOW_REMOVAL_FLAG, INDEX_FORMAT, compact_if_worth, drop_orphan_lengths, emit, ensure_format_column,
    ensure_line_lengths, ensure_ruby_lexicon, ensure_stat_columns, file_sha256, filtered_names, fold_compat,
    has_line_lengths, held_removals, is_outdated, katakana_to_hiragana, media_walk, name_key, name_not_utf8,
    norm_relpath, parallel_map, read_only_uri, report_outdated, report_unnamed, say, start_output,
    stop_requested, stored_display_length, sudachi_tokenizer, sudachi_pieces, token_lengths_blob,
    write_line_lengths, write_token_lengths, write_tokenizer_meta,
)

MEDIA = 'audio'
TABLE = 'audio'
DB_PATH = paths.audio_db()

_TOKENIZER = None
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
# A row's time in its book's audio, in milliseconds; a row's chapter and whether its words are the
# speech model's own (a `＊` cue) and not the book's.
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
# its audio, or read without ffmpeg, has none, and a book read again loses its own.
SILENCES_SCHEMA = "CREATE TABLE IF NOT EXISTS audio_silences (source_id INTEGER PRIMARY KEY, silences BLOB NOT NULL)"
SIDE_TABLES = ('line_times', 'audio_lines')

COMMIT_EVERY_FILES = 50
COMMIT_EVERY_SECONDS = 20


def get_tokenizer():
    global _TOKENIZER
    if _TOKENIZER is None:
        _TOKENIZER = sudachi_tokenizer()
    return _TOKENIZER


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


def walk(roots, audio_roots=(), unnamed=None):
    subtitles, audio, seen = [], [], set()
    unnamed = [] if unnamed is None else unnamed
    for root in list(roots) + [folder for folder in audio_roots if folder not in roots]:
        read_subtitles = root in roots
        for dirpath, kept, _ in media_walk(root, MEDIA, unnamed=unnamed if read_subtitles else None):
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
# audiobook_input.tidy; 4: a quote that opens with a cry, a laugh or a sigh taken in too); a book
# read otherwise, or read without ffmpeg where there is one now, is read again
READ_RULES = 4


def book_state(job):
    digest = hashlib.sha256()
    for path, relpath in zip(job['subtitles'], job['relpaths']):
        digest.update(name_key(relpath).encode('utf-8'))
        digest.update(file_sha256(path, control.check_stop).encode('ascii'))
    digest.update(repr((name_key(job['audio_rel'] or ''), job['by'], audio_stat(job['audio']) if job['audio'] else None)).encode('utf-8'))
    if job.get('mark'):
        digest.update(job['mark'].encode('utf-8'))
    if job.get('names'):
        digest.update(repr(job['names']).encode('utf-8'))
    if job.get('tag_name'):
        digest.update(job['tag_name'].encode('utf-8'))
    digest.update(f"rules {READ_RULES} voice {bool(job['audio'] and paths.ffmpeg_path())}".encode('utf-8'))
    return digest.hexdigest()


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


def read_book(job):
    read = []
    for path in job['subtitles']:
        read.append(reader.read_subtitle(path))
    picked = reader.best([(i, reader.kind(cues)) for i, cues in enumerate(read)])
    cues = read[picked]
    count, own, comma = reader.shape(cues)
    info = reader.audio_info(job['audio']) if job['audio'] else None
    audio_rel, by, fits = job['audio_rel'], job['by'], None
    if info is not None:
        unreadable = job['audio'].lower().endswith(reader.MP4_EXTENSIONS) and not info['seconds']
        fits = reader.fits(cues, info['seconds'])
        # An audio file still being written, or found by its title alone and of another length,
        # is not this subtitle's audio
        if unreadable or (by in ('store', 'title') and not fits):
            info, audio_rel, by = None, None, 'unreadable' if unreadable else 'other length'
    chapters = (info['chapters'] if info else None) or [{'title': '', 'start_ms': 0}]
    rows, left_out = reader.sentences(cues, chapters)
    kept = [(reader.chapter_of(chapters, start), start, end, own_words, text)
            for start, end, text, own_words in rows if WORD_RE.search(text)]
    gaps = reader.ruby_gap_book([row[4] for row in kept])
    kept = [row[:4] + (reader.tidy(row[4], gaps), reader.tidy(row[4], gaps, True)) for row in kept]
    titles = reader.shifted_titles(chapters, reader.first_lines((row[0], row[4]) for row in kept))
    if titles:
        chapters = [dict(chapter, title=title) for chapter, title in zip(chapters, titles)]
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


def _prepare(job):
    try:
        facts, chapters, kept = read_book(job)
        rows = []
        for i, (chapter, start, end, own, text, spaced) in enumerate(kept):
            if i % 128 == 0:
                control.check_stop()
            clean_text = fold_compat(get_clean_text(text))
            base_forms, readings, lens = analyze_tokens(clean_text, fold_compat(get_clean_text(spaced)))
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


def jobs_of(roots, audio_roots=(), unnamed=None):
    subtitles, audio = walk(roots, audio_roots, unnamed)
    root_of = {path: root for root, path in subtitles + audio}
    books, spare = reader.library([path for _, path in subtitles + audio])
    jobs, seen = [], {}
    for book in books:
        relpaths = [norm_relpath(path, root_of[path]) for path in book['subtitles']]
        key = name_key(relpaths[0])
        if key in seen:
            say(f"SKIPPED_SAME_NAME {relpaths[0]}: in {root_of[book['subtitles'][0]]} and in {seen[key]}")
            continue
        seen[key] = root_of[book['subtitles'][0]]
        jobs.append({'key': key, 'subtitles': book['subtitles'], 'relpaths': relpaths, 'audio': book['audio'],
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
    return conn.execute("SELECT start_ms, end_ms FROM line_times WHERE rowid BETWEEN ? AND ? ORDER BY rowid",
                        (first, first + count - 1)).fetchall()


# A book's share of the run, by its subtitle's bytes, which follow its hours of audio: 1 to read
# it, 2.2 with its audio, whose line edges are read too; then, with ffmpeg, its loudness, and its
# silence while the Library's switch is on, passes that come after every book is read. The
# reading's own speed times them all, so the time left counts the passes to come
AUDIO_READ_WEIGHT = 2.2
LEVELS_WEIGHT = 6.2
SILENCE_WEIGHT = 210.0


def book_weight(job, levels=False, silences=False):
    try:
        size = max(sum(os.path.getsize(path) for path in job['subtitles']), 1)
    except OSError:
        size = 1
    if not job.get('audio'):
        return size, size
    read = size * AUDIO_READ_WEIGHT
    return read, read + size * ((LEVELS_WEIGHT if levels else 0) + (SILENCE_WEIGHT if silences else 0))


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
        # The dev Mac, 150 books on 9 threads: counting only the books ended, the first figure was
        # 29.5 s for 21.3 s left, the books on the threads a third of what was heard
        part = min(self.threads, left) * to_go / left / 2 if left > 0 else 0
        return spent * (to_go - part) / (self.heard + part)


def measure_levels(conn, audio_of, workers):
    ffmpeg = paths.ffmpeg_path()
    if not ffmpeg:
        return
    conn.execute("CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT NOT NULL)")
    if (conn.execute("SELECT v FROM meta WHERE k = 'loudness_method'").fetchone() or ('',))[0] != LEVEL_METHOD:
        conn.execute("UPDATE sources SET loudness = NULL")
        conn.execute("INSERT INTO meta(k, v) VALUES ('loudness_method', ?) ON CONFLICT(k) DO UPDATE SET v = excluded.v",
                     (LEVEL_METHOD,))
        conn.commit()
    todo = [(row[0], audio_of.get(name_key(row[1])), row[2], row[3] != 0, row[4]) for row in conn.execute(
        "SELECT id, audio, seconds, audio_fits, relpath FROM sources WHERE audio IS NOT NULL AND loudness IS NULL"
        " ORDER BY id")]
    todo = longest_first(todo)
    if not todo:
        return
    say(f"Measuring the loudness of {len(todo)} audiobook(s)...")
    threads = max(1, workers)
    control.phase('levels', 0, len(todo))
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
                source_id, audio, seconds, fits, relpath = item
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
                control.phase('levels', done, len(todo), clock.book_done(seconds))
            conn.commit()
    say(f"Measured the loudness of {measured} audiobook(s).")


# The books whose silence is found at once: a third of the index workers. One ffmpeg keeps about
# 2.3 cores busy; on an 18-thread Mac with 9 workers, 3 at once read 76 hours of audio a minute on
# 8 cores, 5 read 81 on 13 and 9 read 88 on 15: nearly all the speed on half the machine.
SCAN_SHARE = 3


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
    todo = [(row[0], audio_of.get(name_key(row[1])), row[2]) for row in conn.execute(
        "SELECT id, audio, seconds FROM sources WHERE audio IS NOT NULL AND COALESCE(audio_fits, 1) != 0"
        " AND lines > 0 AND id NOT IN (SELECT source_id FROM audio_silences) ORDER BY id")]
    todo = longest_first(todo)
    if not todo:
        return
    hours = sum(seconds or 0 for *_, seconds in todo) / 3600
    say(f"Finding the silence of {len(todo)} audiobook(s), {hours:.0f} h of audio...")
    control.phase('silences', 0, len(todo))
    found = done = 0
    threads = max(1, workers // SCAN_SHARE)
    clock = AudioClock([seconds for *_, seconds in todo], threads)
    heard = {source_id: seconds for source_id, _, seconds in todo}
    pool = ThreadPoolExecutor(threads)
    try:
        futures = {pool.submit(voice.whole_silences, path, ffmpeg, seconds, stop_requested,
                               clock.hearing(source_id, seconds)): source_id
                   for source_id, path, seconds in todo}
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
            control.phase('silences', done, len(todo), clock.left())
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
    if 'loudness' not in {row[1] for row in conn.execute("PRAGMA table_info(sources)")}:
        conn.execute("ALTER TABLE sources ADD COLUMN loudness REAL")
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
    os.makedirs(os.path.dirname(os.path.abspath(DB_PATH)), exist_ok=True)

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
        existing = {name_key(row['relpath']): {'id': row['id'], 'hash': None if outdated and is_outdated(
            MEDIA, row['relpath'], row['index_format']) else row['file_hash'], 'fits': row['audio_fits'],
            'seconds': row['seconds']}
            for row in conn.execute("SELECT id, relpath, file_hash, index_format, audio_fits, seconds FROM sources")}
        deleted_rows = inserted_rows = 0
        floor = top[0] if top else 0
        next_rowid = floor + 1
        replaced = []
        new_or_updated = skipped = failed = removed = 0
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

        unnamed = []
        jobs, spare = jobs_of(roots, audio_roots, unnamed)
        report_unnamed(unnamed, list(roots) + list(audio_roots))
        filtered = filtered_names(paths.filtered_list(), MEDIA)
        n_filtered = sum(1 for job in jobs if job['key'] in filtered)
        jobs = [job for job in jobs if job['key'] not in filtered]
        say(f"Found {len(jobs)} audiobook subtitle(s) and {sum(1 for j in jobs if j['audio']) + len(spare)} audio file(s).")
        emit("total", f"TOTAL {len(jobs)}", quiet=True, total=len(jobs))
        if n_filtered:
            emit("filtered", f"FILTERED {n_filtered}", count=n_filtered)
        on_disk = {job['key'] for job in jobs}

        workers = paths.index_workers() if len(jobs) > 1 else 1
        if workers > 1:
            say(f"Workers: {workers}")
        control.phase('preparation', total=len(jobs))

        def state_of(job):
            try:
                return book_state(job), None
            except control.Stopped:
                raise
            except Exception as e:
                return None, f"{type(e).__name__}: {e}"

        changed = []
        with ThreadPoolExecutor(max(1, workers)) as pool:
            for job, (state, error) in zip(jobs, pool.map(state_of, jobs)):
                control.check_stop()
                old = existing.get(job['key'])
                if error:
                    if old:
                        conn.execute("UPDATE sources SET file_hash = '' WHERE id = ?", (old['id'],))
                    failed += 1
                    emit("failed", f"FAILED {job['relpaths'][0]}: {error}", file=job['relpaths'][0], error=error)
                elif old and old['hash'] == state and not (fits_now(job, old) or titles_shifted(conn, old['id'])):
                    skipped += 1
                else:
                    job['state'] = state
                    changed.append(job)
        by_key = {job['key']: job for job in changed}

        meta_written = False
        pending, last_commit = 0, time.monotonic()
        stopped = False
        done = skipped + failed
        ffmpeg_here = bool(paths.ffmpeg_path())
        weight = {job['key']: book_weight(job, ffmpeg_here, ffmpeg_here and paths.silence_scan()) for job in changed}
        weight_total, weight_done = sum(whole for _, whole in weight.values()), 0
        for kind, key, state, payload in parallel_map(_prepare, changed, workers if len(changed) > 1 else 1,
                                                      stop=stop_requested):
            if stop_requested():
                stopped = True
                break
            done += 1
            weight_done += weight[key][0]
            job = by_key[key]
            emit("progress", f"PROGRESS {done}/{len(jobs)} {job['relpaths'][0]}", quiet=True, done=done,
                 total=len(jobs), file=job['relpaths'][0], weight_done=weight_done, weight_total=weight_total)
            old = existing.get(key)
            if kind == 'error':
                if old:
                    conn.execute("UPDATE sources SET file_hash = '' WHERE id = ?", (old['id'],))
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
            stat = audio_stat(job['subtitles'][job['relpaths'].index(relpath)])
            values = (relpath, state, facts['title'], facts['volume'], facts['part'], facts['store_id'], facts['author'],
                      facts['audio'], facts['audio_by'], facts['audio_fits'], facts['audio_title'], facts['seconds'],
                      facts['cover'], facts['shape'], facts['cues'], facts['left_out'], facts['no_word'], facts['lines'],
                      json.dumps(facts['others'], ensure_ascii=False), datetime.now().isoformat(' '),
                      INDEX_FORMAT[MEDIA], *stat, None)
            columns = ("relpath, file_hash, title, volume, part, store_id, author, audio, audio_by, audio_fits, "
                       "audio_title, seconds, cover, shape, cues, left_out, no_word, lines, others, indexed_at, "
                       "index_format, file_size, file_mtime_ns, loudness")
            if old:
                source_id = old['id']
                replaced.append(source_id)
                conn.execute(f"UPDATE sources SET {', '.join(c + ' = ?' for c in columns.split(', '))} WHERE id = ?",
                             values + (source_id,))
                conn.execute("DELETE FROM audio_chapters WHERE source_id = ?", (source_id,))
            else:
                source_id = conn.execute(f"INSERT INTO sources ({columns}) VALUES ({', '.join('?' * len(values))})",
                                         values).lastrowid
            new_or_updated += 1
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

        if not stopped:
            gone, _ = held_removals(len(existing), set(existing) - on_disk, filtered, allow_removal)
            control.phase('removals', total=len(gone))
            for key in sorted(gone):
                control.check_stop()
                source_id = existing[key]['id']
                deleted_rows += conn.execute(f"DELETE FROM {TABLE} WHERE source_id = ?", (source_id,)).rowcount
                conn.execute("DELETE FROM sources WHERE id = ?", (source_id,))
                conn.execute("DELETE FROM audio_chapters WHERE source_id = ?", (source_id,))
                conn.execute("DELETE FROM audio_silences WHERE source_id = ?", (source_id,))
                removed += 1
                say(f"Removed {'filtered' if key in filtered else 'deleted'} audiobook: {key}")

        if not stopped:
            measure_levels(conn, {name_key(job['audio_rel']): job['audio'] for job in jobs if job['audio_rel']}, workers)
            stopped = stop_requested()

        if deleted_rows:
            for side in SIDE_TABLES:
                conn.execute(f"DELETE FROM {side} WHERE rowid NOT IN (SELECT id FROM {TABLE}_docsize)")
            drop_orphan_lengths(conn, TABLE)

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
    jobs = [job for job in jobs if job['key'] not in filtered]
    indexed = {name_key(relpath): (source_id, lines, audio, left_out) for source_id, relpath, lines, audio, left_out
               in conn.execute("SELECT id, relpath, lines, audio, left_out FROM sources")}
    spans = {source_id: (first, last, rows) for source_id, first, last, rows in conn.execute(
        f"SELECT source_id, MIN(rowid), MAX(rowid), COUNT(*) FROM {TABLE} GROUP BY source_id")}
    counted = {source_id: span[2] for source_id, span in spans.items()}
    out = {'books': len(indexed), 'rows': sum(counted.values()),
           'with_audio': sum(1 for v in indexed.values() if v[2]), 'left_out': sum(v[3] for v in indexed.values()),
           'on_disk_not_indexed': 0, 'indexed_not_on_disk': 0, 'rows_differ': 0, 'audio_differs': 0}
    seen = set()
    for job in jobs:
        facts, _, kept = read_book(job)
        key = name_key(facts['relpath'])
        seen.add(key)
        if key not in indexed:
            out['on_disk_not_indexed'] += 1
            continue
        source_id, lines, audio, _ = indexed[key]
        out['rows_differ'] += int(not (len(kept) == lines == counted.get(source_id, 0)))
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
    bad = sum(value for name, value in out.items() if name not in ('books', 'rows', 'with_audio', 'left_out', 'with_silences'))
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
    run_audiobook_indexer(force="--force" in sys.argv, outdated="--outdated" in sys.argv,
                          allow_removal=ALLOW_REMOVAL_FLAG in sys.argv)
