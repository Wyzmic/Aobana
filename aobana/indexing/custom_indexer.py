import os
import sqlite3
import sys
import time
from datetime import datetime

from aobana import paths, utils
from aobana.indexing import kanji_table, line_repeats, run_control as control, subtitle_input
from aobana.custom_source import Catalog
# The row helpers Custom shares with the media shaped like it; analyze_tokens and get_tokenizer are
# read through this module too (the analyser, the engine, the checks)
from aobana.indexing.custom_rows import (GLOSS_SEP, KANA_ONLY, RowRanges, analyze_tokens, build_folders,
                                         drop_rows, get_tokenizer, marks_json, mode, order_key, row as _row)
__all__ = ['GLOSS_SEP', 'KANA_ONLY', 'analyze_tokens', 'get_tokenizer', 'mode', 'order_key']
from aobana.indexing.preparation import Unchanged, file_stat, job_hash, known_hash, prepare_changed
from aobana.utils import CUSTOM_STR_REPLACEMENTS

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
if hasattr(sys.stderr, 'reconfigure'):
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')

BASE_DIR = paths.BASE_DIR
TABLE = 'custom'
COMMIT_EVERY_FILES = 50
COMMIT_EVERY_SECONDS = 20


def root_dir():
    return paths.custom_dir()


def db_path():
    return paths.custom_db()


def compute_file_hash(path):
    return utils.file_sha256(path, control.check_stop)


def ruby_extra(line, extra, ruby):
    if not ruby:
        return line, extra, ()
    text, marks, readings = utils.custom_ruby(line)
    if not marks:
        return line, extra, ()
    extra = list(extra or (None,) * 3)
    extra[2] = marks_json(marks)
    return text, tuple(extra), readings


def txt_rows(text, file_key, trim, ruby=False):
    rows, gap = [], 0
    for n, line in enumerate(text.splitlines()):
        if n % 128 == 0:
            control.check_stop()
        if trim:
            line = line.strip(' \t　')
        for old, new in CUSTOM_STR_REPLACEMENTS:
            line = line.replace(old, new)
        if not line:
            gap = 1
            continue
        line, extra, readings = ruby_extra(line, None, ruby)
        rows.append(_row(file_key, line, gap, extra, glosses=readings))
        gap = 0
    return rows


def _md_row(file_key, line, gap, heading, number, ruby):
    line, extra, readings = ruby_extra(line, (heading, number, None), ruby)
    return _row(file_key, line, gap, extra, glosses=readings)


def _prepare(job):
    path, relpath, known_hash, trim = job[:4]
    ruby = job[5] if len(job) > 5 else paths.custom_ruby()
    try:
        file_hash, same = job_hash(known_hash, path, compute_file_hash)
        if same:
            return 'same', relpath, file_hash, None
        with open(path, 'rb') as handle:
            raw = handle.read()
        # What a power cut leaves of a file: its size, all zeros. Damage, not a text with no lines
        if raw and not raw.strip(b'\0'):
            raise ValueError('The file holds only zeros')
        parts = utils.name_key(relpath).split('/')
        title = os.path.splitext(parts[-1])[0]
        category = parts[0] if len(parts) > 1 else title
        text, encoding = subtitle_input.decode_bytes(raw)
        if relpath.lower().endswith('.md'):
            from aobana.custom_source import clean_path, link_target
            from aobana.indexing.custom_markdown import links, parse
            meta = job[4] if len(job) > 4 else None
            if meta is None:
                clean = clean_path(utils.name_key(relpath))
                title = os.path.splitext(clean.split('/')[-1])[0]
                category = clean.split('/')[0] if '/' in clean else title
                stem = os.path.splitext(clean)[0] + '/'
                navigation = {target for _, target, _ in links(text)
                              if (link_target(clean, target) or '').startswith(stem)}
                body, sections = parse(text, title, navigation)
                key = order_key(clean)
            else:
                from aobana.custom_source import page_body
                title, category, key = meta['title'], meta['category'], meta['order_key']
                body, sections = page_body(text, meta)
            rows = [_md_row(relpath, line.strip(' \t　') if trim else line, gap, heading, number, ruby)
                    for line, gap, number, heading in body]
            if not any(row[10] for row in rows):
                return 'skip', relpath, file_hash, 'empty'
            return 'rows', relpath, file_hash, (category, title, key, rows, 'md', sections)
        if not relpath.lower().endswith('.txt'):
            return 'skip', relpath, file_hash, 'unsupported'
        rows = txt_rows(text, relpath, trim, ruby)
        return 'rows', relpath, file_hash, (category, title, order_key(utils.name_key(relpath)), rows, 'txt', [])
    except Exception as error:
        return 'error', relpath, None, f'{type(error).__name__}: {error}'


def create_schema(conn):
    conn.execute('''CREATE TABLE IF NOT EXISTS sources (
        id INTEGER PRIMARY KEY AUTOINCREMENT, relpath TEXT UNIQUE NOT NULL,
        category TEXT NOT NULL, kind TEXT NOT NULL, file_hash TEXT NOT NULL,
        title TEXT NOT NULL, order_key TEXT NOT NULL, lines INTEGER NOT NULL,
        indexed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, index_format INTEGER NOT NULL
    )''')
    conn.execute('''CREATE VIRTUAL TABLE IF NOT EXISTS custom USING fts5(
        source_id UNINDEXED, file UNINDEXED, line UNINDEXED, clean_text UNINDEXED,
        base_forms, readings, tokenize="unicode61"
    )''')
    # A file's reader page and a line's context read that file's lines only, not every line
    conn.execute('CREATE INDEX IF NOT EXISTS custom_content_source ON custom_content (c0)')
    conn.execute('''CREATE TABLE IF NOT EXISTS custom_lines (
        rowid INTEGER PRIMARY KEY, heading TEXT, section_no INTEGER,
        gap_before INTEGER NOT NULL DEFAULT 0, marks TEXT
    )''')
    columns = {r[1] for r in conn.execute('PRAGMA table_info(sources)')}
    # trimmed: the custom_trim a .txt or .md was read with (NULL: before the column, read trimmed)
    if 'trimmed' not in columns:
        conn.execute('ALTER TABLE sources ADD COLUMN trimmed INTEGER')
    # ruby: the custom_ruby a .txt or .md was read with (NULL: before the column, read without readings)
    if 'ruby' not in columns:
        conn.execute('ALTER TABLE sources ADD COLUMN ruby INTEGER')
    conn.execute('''CREATE TABLE IF NOT EXISTS custom_skipped (
        relpath TEXT PRIMARY KEY, file_hash TEXT NOT NULL, reason TEXT NOT NULL
    )''')
    conn.execute('''CREATE TABLE IF NOT EXISTS custom_folders (
        path TEXT PRIMARY KEY, parent TEXT, name TEXT NOT NULL, order_key TEXT NOT NULL,
        files INTEGER NOT NULL, lines INTEGER NOT NULL
    )''')
    conn.execute('''CREATE TABLE IF NOT EXISTS custom_sections (
        source_id INTEGER NOT NULL, section_no INTEGER NOT NULL, heading TEXT,
        image_only INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (source_id, section_no)
    )''')
    conn.execute('''CREATE TABLE IF NOT EXISTS custom_quiet (
        rowid INTEGER PRIMARY KEY, source_id INTEGER NOT NULL, file TEXT NOT NULL, line TEXT NOT NULL
    )''')
    conn.execute('CREATE INDEX IF NOT EXISTS custom_quiet_source ON custom_quiet (source_id)')
    conn.execute('CREATE TABLE IF NOT EXISTS custom_source_meta (relpath TEXT PRIMARY KEY, path TEXT NOT NULL, folder_page INTEGER NOT NULL, paired_folder TEXT)')
    if 'paired_folder' not in {r[1] for r in conn.execute('PRAGMA table_info(custom_source_meta)')}:
        conn.execute('ALTER TABLE custom_source_meta ADD COLUMN paired_folder TEXT')


def build_tables(conn, db=None):
    utils.ensure_line_lengths(conn, db or db_path(), TABLE, 'custom', paths.index_workers())
    control.check_stop()
    utils.ensure_ruby_lexicon(conn, TABLE, 'custom', paths.index_workers())
    control.check_stop()
    kanji_table.build(conn, TABLE)
    build_folders(conn, TABLE)


@control.owned(lambda: db_path())
def run_tables():
    DB_PATH = db_path()
    with control.connection(DB_PATH) as conn:
        if conn.execute('SELECT 1 FROM sqlite_master WHERE name = ?', (TABLE,)).fetchone() is None:
            utils.say('Tables ready: no custom index yet.')
            return
        build_tables(conn, DB_PATH)
        conn.commit()
        line_repeats.ensure(conn, 'custom', DB_PATH, paths.index_workers(), show=True)
    utils.say('Tables ready.')


@control.owned(lambda: db_path())
def run_custom_indexer(force=False, outdated=False, allow_removal=False):
    CUSTOM_ROOT_DIR, DB_PATH = root_dir(), db_path()
    utils.say(f'Starting custom indexer on {CUSTOM_ROOT_DIR} (force={force}, outdated={outdated})...')
    roots = paths.index_roots('custom', CUSTOM_ROOT_DIR, paths.media_roots('custom'))
    if CUSTOM_ROOT_DIR is None:
        utils.emit('root_not_set', 'ROOT_NOT_SET custom', media='custom')
        return
    if not paths.media_enabled('custom'):
        utils.say('Custom is off in Settings. Nothing was changed.')
        return
    if any(not os.path.isdir(root) for root in roots):
        missing = next(root for root in roots if not os.path.isdir(root))
        utils.emit('root_missing', f'ROOT_MISSING {missing}', folder=missing)
        return
    paths.make_dirs(os.path.dirname(os.path.abspath(DB_PATH)))
    excluded = control.StreamLog(os.path.join(paths.logs_dir(), 'excluded_custom_lines.txt'),
                                 lambda row: f'[{row[0]}] {row[1]}')
    with control.connection(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        if force:
            for table in (TABLE, 'sources', 'custom_lines', 'custom_folders', 'custom_skipped', 'custom_sections', 'custom_quiet', 'custom_source_meta', 'line_lengths', 'token_lengths', 'ruby_lexicon'):
                conn.execute(f'DROP TABLE IF EXISTS {table}')
            kanji_table.drop(conn, TABLE)
            line_repeats.drop(conn, 'custom')
            conn.commit()
        create_schema(conn)
        utils.ensure_stat_columns(conn)
        utils.report_outdated(conn, 'custom')
        conn.commit()
        build_tables(conn, DB_PATH)
        # Written only when built and in step, as the other indexers do (no table on SQLite before 3.43)
        kanji = kanji_table.ready(conn, TABLE)
        existing = {utils.name_key(row['relpath']): dict(row) for row in conn.execute('SELECT * FROM sources')}
        stat_of = {}
        skipped_before = {utils.name_key(r['relpath']): dict(r) for r in conn.execute('SELECT * FROM custom_skipped')}
        filtered = utils.filtered_names(paths.filtered_list(), 'custom')
        jobs, current, other_count, n_filtered = [], set(), 0, 0
        trim, ruby = paths.custom_trim(), paths.custom_ruby()
        unnamed, walk_errors = [], []
        for source_root, folder, kept, other in utils.media_walk_roots(roots, 'custom', unnamed=unnamed, errors=walk_errors):
            control.check_stop()
            other_count += other
            for name in kept:
                path = os.path.join(folder, name)
                relpath = utils.norm_relpath(path, source_root)
                key = utils.name_key(relpath)
                if key in filtered:
                    n_filtered += 1
                    continue
                if key in current:
                    utils.skipped_clash(relpath)
                    continue
                current.add(key)
                old = existing.get(key)
                known = old['file_hash'] if old else (skipped_before[key]['file_hash'] if key in skipped_before else None)
                if outdated and old and (utils.is_outdated('custom', relpath, old['index_format'])
                                         or utils.trim_outdated(old['kind'], old['trimmed'], trim)
                                         or utils.ruby_outdated(old['kind'], old['ruby'], ruby)):
                    known = None
                # A skipped file records no reader format: --outdated reads it again, as a newer reader may read it
                if outdated and not old and key in skipped_before:
                    known = None
                # A source of a kind Custom does not read (a database another build wrote) is read
                # again whatever its hash, so it is refused as unsupported and its rows go
                if old and old['kind'] not in ('txt', 'md'):
                    known = None
                # The stat before any hash: a file written after it reads as changed next run
                stat_of[relpath] = file_stat(path)
                if old:
                    known = known_hash(known, (old['file_size'], old['file_mtime_ns']), path, stat_of[relpath])
                jobs.append((path, relpath, known, trim))
        utils.report_unnamed(unnamed, roots)
        unread = utils.report_unreadable(walk_errors, roots)
        jobs.sort(key=lambda job: order_key(utils.name_key(job[1])))
        md_jobs = [job for job in jobs if job[1].lower().endswith('.md')]
        # An indexed file not on disk keeps its place until its removal: a held removal (most of the
        # library gone at once) leaves its rows, so its title stays its folder page's too
        missing = set(existing) - current
        stored_meta = {utils.name_key(r[0]) for r in conn.execute('SELECT relpath FROM custom_source_meta')}
        md_keys = {utils.name_key(job[1]) for job in md_jobs}
        if md_jobs and all(isinstance(job[2], Unchanged) for job in md_jobs) and md_keys == stored_meta - missing:
            jobs = [(*job, None, ruby) for job in jobs]
        else:
            catalog = Catalog((job[0], job[1]) for job in jobs)
            jobs = [(*job, catalog.get(job[1]), ruby) for job in jobs]
            source_meta = [(job[1], meta['path'], meta['folder_page'], meta['paired_folder']) for job in jobs
                           if (meta := catalog.get(job[1])) is not None]
            source_meta += [tuple(r) for r in conn.execute('SELECT * FROM custom_source_meta')
                            if utils.name_key(r[0]) in missing]
            if {tuple(r) for r in conn.execute('SELECT * FROM custom_source_meta')} != set(source_meta):
                conn.execute('DELETE FROM custom_source_meta')
                conn.executemany('INSERT INTO custom_source_meta VALUES (?, ?, ?, ?)', source_meta)
            # By id: a WHERE on replace(relpath, ...) read every source once a page (16,000 files: 19 s)
            conn.executemany('UPDATE sources SET category = ?1, title = ?2, order_key = ?3 WHERE id = ?4 '
                             'AND (category IS NOT ?1 OR title IS NOT ?2 OR order_key IS NOT ?3)',
                             [(meta['category'], meta['title'], meta['order_key'], existing[relpath]['id'])
                              for relpath, meta in catalog.meta.items() if relpath in existing])
        # A .txt is placed by its path written with `/`, as a .md is: on Windows its key came from the
        # path with `\`, which sorts after a letter, so a subfolder's file came before a loose one.
        # Corrected in place, by id, without reading the file again
        conn.executemany('UPDATE sources SET order_key = ?1 WHERE id = ?2 AND order_key IS NOT ?1',
                         [(order_key(key), row['id']) for key, row in existing.items() if row['kind'] == 'txt'])
        n_txt = sum(job[1].lower().endswith('.txt') for job in jobs)
        n_md = len(md_jobs)
        utils.say(f'Found {n_txt} .txt and {n_md} .md file(s) in {CUSTOM_ROOT_DIR}.')
        utils.say(f'other files: {other_count}')
        reasons = {}
        conn.executemany('DELETE FROM custom_skipped WHERE relpath = ?',
                         [(r['relpath'],) for k, r in skipped_before.items() if k not in current])
        utils.emit('total', f'TOTAL {len(jobs)}', quiet=True, total=len(jobs))
        if n_filtered:
            utils.emit('filtered', f'FILTERED {n_filtered}', count=n_filtered)
        top = conn.execute('SELECT MAX(COALESCE((SELECT rowid FROM custom ORDER BY rowid DESC LIMIT 1), 0), '
                           'COALESCE((SELECT MAX(rowid) FROM custom_quiet), 0))').fetchone()
        next_rowid = top[0] + 1
        ranges = RowRanges(conn, TABLE)
        indexed = skipped = failed = removed = deleted_rows = inserted_rows = pending = 0
        last_commit = time.monotonic()
        meta_written = False

        drops, swept = [0], [0]

        def drop(source_id):
            drops[0] += 1
            return drop_rows(conn, TABLE, source_id, ranges)

        def flush():
            control.check_stop()
            # Each sweep reads its whole table (dev: 4 M VM steps and more each): only after a delete
            if drops[0] != swept[0]:
                conn.execute('DELETE FROM custom_lines WHERE rowid NOT IN (SELECT id FROM custom_docsize) '
                             'AND rowid NOT IN (SELECT rowid FROM custom_quiet)')
                utils.drop_orphan_lengths(conn, TABLE)
                if kanji:
                    kanji_table.drop_orphans(conn, TABLE)
                swept[0] = drops[0]
            build_folders(conn, TABLE)
            conn.commit()
            control.committed(indexed, skipped, removed)

        workers = paths.index_workers() if len(jobs) > 1 else 1
        control.phase('preparation', total=len(jobs))
        for n, (kind, relpath, file_hash, payload) in enumerate(
                prepare_changed(_prepare, jobs, workers, compute_file_hash, stop=utils.stop_requested), 1):
            control.check_stop()
            utils.emit('progress', f'PROGRESS {n}/{len(jobs)} {relpath}', quiet=True, done=n, total=len(jobs), file=relpath)
            nkey = utils.name_key(relpath)
            old = existing.get(nkey)
            if kind == 'same':
                if old is None and nkey in skipped_before:
                    reasons[skipped_before[nkey]['reason']] = reasons.get(skipped_before[nkey]['reason'], 0) + 1
                else:
                    skipped += 1
                    if old and (old['file_size'], old['file_mtime_ns']) != stat_of[relpath]:
                        # Touched, not changed: hashed once, then not again
                        conn.execute('UPDATE sources SET file_size = ?, file_mtime_ns = ? WHERE id = ?',
                                     (*stat_of[relpath], old['id']))
                continue
            if kind == 'skip':
                reasons[payload] = reasons.get(payload, 0) + 1
                conn.execute('INSERT OR REPLACE INTO custom_skipped (relpath, file_hash, reason) VALUES (?, ?, ?)',
                             (relpath, file_hash, payload))
                if old:
                    deleted_rows += drop(old['id'])
                    utils.drop_ruby_lexicon(conn, [old['id']])
                    conn.execute('DELETE FROM sources WHERE id = ?', (old['id'],))
                    removed += 1
                    pending += 1
                continue
            if nkey in skipped_before:
                conn.execute('DELETE FROM custom_skipped WHERE relpath = ?', (skipped_before[nkey]['relpath'],))
            if kind == 'error':
                if old:
                    conn.execute('UPDATE sources SET file_hash = ? WHERE id = ?', ('', old['id']))
                excluded.extend([(relpath, payload)])
                utils.emit('failed', f'FAILED {relpath}: {payload}', file=relpath, error=str(payload))
                failed += 1
                continue
            control.phase('writing', n-1, len(jobs))
            category, title, key, rows, source_kind, sections = payload
            rows = list(rows)
            if not meta_written:
                utils.write_tokenizer_meta(conn, 1)
                meta_written = True
            readable = sum(1 for r in rows if r[10])
            trimmed = int(trim) if source_kind in ('txt', 'md') else None
            read_ruby = int(ruby) if source_kind in ('txt', 'md') else None
            if old:
                source_id = old['id']
                deleted_rows += drop(source_id)
                utils.drop_ruby_lexicon(conn, [source_id])
                conn.execute('UPDATE sources SET relpath = ?, category = ?, kind = ?, file_hash = ?, title = ?, order_key = ?, lines = ?, indexed_at = ?, index_format = ?, trimmed = ?, ruby = ?, file_size = ?, file_mtime_ns = ? WHERE id = ?',
                             (relpath, category, source_kind, file_hash, title, key, readable, datetime.now().isoformat(' '), utils.INDEX_FORMAT['custom'], trimmed, read_ruby, *stat_of[relpath], source_id))
            else:
                source_id = conn.execute('INSERT INTO sources (relpath, category, kind, file_hash, title, order_key, lines, index_format, trimmed, ruby, file_size, file_mtime_ns) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
                                         (relpath, category, source_kind, file_hash, title, key, readable, utils.INDEX_FORMAT['custom'], trimmed, read_ruby, *stat_of[relpath])).lastrowid
            inserted_rows += conn.executemany('INSERT INTO custom (rowid, source_id, file, line, clean_text, base_forms, readings) VALUES (?, ?, ?, ?, ?, ?, ?)',
                                              [(next_rowid + i, source_id, *r[:5]) for i, r in enumerate(rows) if r[10]]).rowcount
            conn.executemany('INSERT INTO custom_quiet (rowid, source_id, file, line) VALUES (?, ?, ?, ?)',
                             [(next_rowid + i, source_id, r[0], r[1]) for i, r in enumerate(rows) if not r[10]])
            conn.execute('DELETE FROM custom_sections WHERE source_id = ?', (source_id,))
            conn.executemany('INSERT INTO custom_sections (source_id, section_no, heading) VALUES (?, ?, ?)',
                             [(source_id, s[0], s[1]) for s in sections])
            conn.executemany('INSERT INTO custom_lines (rowid, gap_before, heading, section_no, marks) VALUES (?, ?, ?, ?, ?)',
                             [(next_rowid + i, r[8], *(tuple(r[9] or ()) + (None,) * 3)[:3]) for i, r in enumerate(rows)])
            utils.write_line_lengths(conn, ((next_rowid + i, r[6]) for i, r in enumerate(rows) if r[10]), 'custom', computed=True)
            utils.write_token_lengths(conn, ((next_rowid + i, r[5]) for i, r in enumerate(rows) if r[10]))
            if kanji:
                kanji_table.write(conn, TABLE, ((next_rowid + i, r[7]) for i, r in enumerate(rows) if r[10]), computed=True)
            next_rowid += len(rows)
            indexed += 1
            pending += 1
            utils.say(f'Indexed custom: {relpath} ({len(rows)} lines)')
            if pending >= COMMIT_EVERY_FILES or time.monotonic() - last_commit >= COMMIT_EVERY_SECONDS:
                flush()
                pending, last_commit = 0, time.monotonic()
        gone_now = {k for k in set(existing) - current if not utils.unread_folder(k, unread)}
        gone, held = utils.held_removals(len(existing), gone_now, filtered, allow_removal,
                                         utils.moved_copies(conn, gone_now, current, existing))
        control.phase('removals', total=len(gone))
        for key in sorted(gone):
            control.check_stop()
            source_id = existing[key]['id']
            deleted_rows += drop(source_id)
            utils.drop_ruby_lexicon(conn, [source_id])
            conn.execute('DELETE FROM sources WHERE id = ?', (source_id,))
            removed += 1
            pending += 1
            utils.say(f'Removed custom: {existing[key]["relpath"]}')
            if pending >= 200 or time.monotonic() - last_commit >= COMMIT_EVERY_SECONDS:
                flush()
                pending, last_commit = 0, time.monotonic()
        if gone:
            gone_keys = set(gone)
            conn.executemany('DELETE FROM custom_source_meta WHERE relpath = ?',
                             [(r[0],) for r in conn.execute('SELECT relpath FROM custom_source_meta')
                              if utils.name_key(r[0]) in gone_keys])
        if indexed or removed or drops[0]:
            flush()
        if drops[0]:
            conn.execute('DELETE FROM custom_sections WHERE source_id NOT IN (SELECT id FROM sources)')
        # The orphaned custom_lines went at the flush above, the same sweep (a rowid in custom is one in custom_docsize)
        conn.commit()
        line_repeats.ensure(conn, 'custom', DB_PATH, paths.index_workers())
        utils.compact_if_worth(conn, TABLE, deleted_rows, inserted_rows)
    excluded.close()
    if reasons.get('empty'):
        utils.say(f'Markdown files with no readable lines: {reasons["empty"]}')
    utils.emit('summary', f'Custom indexing complete! Skipped {skipped} unchanged files. Indexed {indexed} new/updated files. Removed {removed} deleted.'
               + (f' Failed {failed}.' if failed else ''), unchanged=skipped, indexed=indexed, removed=removed, failed=failed)


if __name__ == '__main__':
    from aobana.indexing.process_tree import cli_owner
    cli_owner('aobana.indexing.custom_indexer')
    utils.start_output()
    if '--tables' in sys.argv:
        if os.path.exists(db_path()):
            run_tables()
    else:
        run_custom_indexer(force='--force' in sys.argv, outdated='--outdated' in sys.argv,
                           allow_removal=utils.removal_allowed(sys.argv))
