import json
import re

from sudachipy import tokenizer
from aobana import utils
from aobana.custom_source import natural_key
from aobana.indexing import kanji_table

mode = tokenizer.Tokenizer.SplitMode.A
GLOSS_SEP = chr(0x2029)
KANA_ONLY = re.compile('[ぁ-ゖァ-ヺー・･]+')

get_tokenizer = utils.lazy_tokenizer()


def analyze_tokens(clean_text):
    base_forms, readings = [], []
    words = [w for piece in utils.sudachi_pieces(clean_text) for w in get_tokenizer().tokenize(piece, mode)]
    for word in words:
        base_forms.append(word.normalized_form())
        kana = word.reading_form()
        readings.append(utils.katakana_to_hiragana(kana) if kana else word.surface())
    return ' '.join(base_forms), ' '.join(readings), utils.token_lengths_blob(w.surface() for w in words)


def order_key(name):
    return natural_key(name)


def marks_json(marks):
    return json.dumps(marks, ensure_ascii=False, separators=(',', ':')) if marks else None


def row(file_key, line, gap, extra, quiet=False, glosses=()):
    if quiet or not utils.has_readable(line):
        return (file_key, line, line, '', '', None, None, None, gap, extra, False)
    bases, readings, lengths = analyze_tokens(line)
    for gloss in glosses:
        if KANA_ONLY.fullmatch(gloss):
            # A kana reading is a sound, not a word: Sudachi would read こうせいせい as 構成
            kana = utils.katakana_to_hiragana(gloss)
            more = (kana, kana)
        else:
            more = analyze_tokens(gloss)
        bases, readings = f'{bases} {more[0]}'.strip(), f'{readings} {more[1]}'.strip()
    clean = line + ''.join(GLOSS_SEP + g for g in glosses)
    return (file_key, line, clean, bases, readings, lengths, utils.stored_display_length(line, 'custom'),
            kanji_table.tokens(line), gap, extra, True)


class RowRanges:
    # 613 changed files took 250.8 s that way, 0.33 s a file

    def __init__(self, conn, table):
        self.conn = conn
        self.table = table
        self.ranges = None

    def get(self, source_id):
        if self.ranges is None:
            self.ranges = {s: (lo, hi) for s, lo, hi in self.conn.execute(
                f'SELECT source_id, MIN(rowid), MAX(rowid) FROM {self.table} GROUP BY source_id')}
        return self.ranges.pop(source_id, None)


def drop_rows(conn, table, source_id, ranges):
    conn.execute(f'DELETE FROM {table}_quiet WHERE source_id = ?', (source_id,))
    span = ranges.get(source_id)
    if span is None:
        return 0
    return conn.execute(f'DELETE FROM {table} WHERE rowid BETWEEN ? AND ? AND source_id = ?',
                        (*span, source_id)).rowcount


def build_folders(conn, table):
    folders = {'': [None, '', order_key(''), 0, 0]}
    has_meta = conn.execute('SELECT 1 FROM sqlite_master WHERE name = ?', (f'{table}_source_meta',)).fetchone()
    metadata = ({utils.name_key(k): v for k, v in conn.execute(f'SELECT relpath, path FROM {table}_source_meta')}
                if has_meta else {})
    for relpath, category, key, lines in conn.execute('SELECT relpath, category, order_key, lines FROM sources'):
        norm = utils.name_key(relpath)
        parts = metadata.get(norm, norm).split('/')
        parents = [''] + (['/'.join(parts[:n]) for n in range(1, len(parts))] if len(parts) > 1 else [category])
        for path in parents:
            parent, _, name = path.rpartition('/')
            item = folders.setdefault(path, [parent, name, key, 0, 0])
            item[2] = min(item[2], key) if item[3] else key
            item[3] += 1
            item[4] += lines
    rows = [(path, *item) for path, item in folders.items()]
    # Rewritten only when it differs: an unchanged library leaves the database as it was
    if {tuple(r) for r in conn.execute(f'SELECT * FROM {table}_folders')} == set(rows):
        return
    conn.execute(f'DELETE FROM {table}_folders')
    conn.executemany(f'INSERT INTO {table}_folders VALUES (?, ?, ?, ?, ?, ?)', rows)
