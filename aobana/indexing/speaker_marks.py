import re
import sqlite3

_ARROW_NAME_PART = r"[^\s　≪≫《》｟｠。、！？!?‼⁉…「」『』（）()・]{1,5}"
_ARROW_NAME = re.compile(r"(?:^|(?<=[\s　。！？!?‼⁉…」』）)｟｠]))(" + _ARROW_NAME_PART + r"(?:・" + _ARROW_NAME_PART + r")*)≫$")
_ARROW_MARKS = re.compile(r"[≪《》≫]")


def speaker_arrows(lines):
    cuts, opened, unclosed = [[] for _ in lines], None, []
    outer = False
    for i, line in enumerate(lines):
        here = False
        if outer:
            opened, outer = None, False
        for m in _ARROW_MARKS.finditer(line):
            mark = m.group(0)
            if mark in "≪《":
                opened, here, outer = i, True, False
                unclosed.append((i, m.start(), mark))
                continue
            rest = line[m.end():].lstrip(" 　")
            if here or (opened is not None and line[:m.start()].strip()
                        and (not rest or rest[0] in "(（≪《")):
                inner = unclosed.pop()[0]
                # A thought closed inside another, both begun on one line, leaves the outer one open to the
                # end of this line; past it, or begun on an earlier line, a ≪ is a voice off screen
                outer = bool(unclosed) and unclosed[-1][0] == inner
                opened, here = inner if outer else None, False
                continue
            if mark == "≫":
                # A ≫ with a name before it names the speaker, a (tag) after it or not; but a word
                # between a bare ≫ and a ≫(名前) is what the unnamed voice says (≫ ガチャ≫(重則)), and one
                # between two tags what the first speaker says ((西谷)分かる≫(他校生))
                name = _ARROW_NAME.search(line[:m.end()]) if rest else None
                if name and rest[0] in "(（" and line[:name.start()].rstrip(" 　").endswith(("≫", ")", "）")):
                    name = None
                cuts[i].append((name.start(), m.end(), f"（{name.group(1)}）") if name else (m.start(), len(line) - len(rest), ""))
    for i, start, mark in unclosed:
        if mark == "≪":
            after = lines[i][start + 1:]
            cuts[i].append((start, len(lines[i]) - len(after.lstrip(" 　")) if after.strip() else start + 1, "⚟"))
    out = []
    for line, here in zip(lines, cuts):
        for start, end, text in sorted(here, reverse=True):
            line = line[:start] + text + line[end:]
        out.append(line.strip() if here else line)
    return out


_COLON_PART = r"[^\s　：／・《》｟｠「」『』（）()、。！？!?…]{1,6}"
_COLON_NAME = re.compile(r"([《｟])(" + _COLON_PART + r"(?:[／・]" + _COLON_PART + r")*)：")
_LEAD_DASH = re.compile(r"^[-－][ 　]*(?=\S)")
# A dash directly before a number is its minus sign (－５℃), unless a second speaker's dash follows
# (-２人です-はい): one before no number, or after no number, sign, ～, comma, と or から (－５～－７, -３-２,
# －２と－１)
_MINUS = re.compile(r"^[-－][0-9０-９]+(?![0-9０-９])(?:[.．][0-9０-９]+(?![0-9０-９]))?(?:[ 　]?[℃°]|"
                    r"(?!.*(?:[-－](?![-－0-9０-９])|[^-－0-9０-９～〜~+＋×÷=＝(（と、,，](?<!から)[-－])))")
_SOUND_NOTE = re.compile(r"〔([^〔〕]*)〕")


def caption_marks(lines):
    out = []
    for line in lines:
        new = _COLON_NAME.sub(r"\1（\2）", line)
        new = (new if _MINUS.match(new) else _LEAD_DASH.sub("", new)).replace("∈", "⚟")
        new = _SOUND_NOTE.sub(r"（\1）", new)
        out.append(new if new != line else line)
    return out


# The files a format-5 index holds that these rules would change: a line with a mark they rewrite
# (≪ ≫ 《 ｟ ∈ 〔), or a dash first, found by GLOB; each such file then run through both rules whole
# (a ≫ closes a ≪ of an earlier line)
MARKS_GLOB = ("*[≪≫《｟∈〔]*", "[-－]*")
# Fewer files than this at the old format are read through their rowid runs; more, by one pass
# over every line (a file's runs are its own B-tree reads; the one pass reads the table once)
_BY_RUNS = 2000


def _runs(conn, ids):
    from aobana.indexing import source_ranges
    runs = {}
    if not source_ranges.ready(conn):
        # An index from before source_ranges: its files are counted too, not read as none changed
        prev = None
        for rowid, sid in conn.execute("SELECT rowid, source_id FROM subtitles ORDER BY rowid"):
            if sid in ids:
                spans = runs.setdefault(sid, [])
                if sid == prev and spans:
                    spans[-1][1] = rowid
                else:
                    spans.append([rowid, rowid])
            prev = sid
        return {sid: [tuple(s) for s in spans] for sid, spans in runs.items()}
    for sid, first, last in conn.execute("SELECT source_id, first_rowid, last_rowid FROM source_ranges ORDER BY source_id, first_rowid"):
        if sid in ids:
            runs.setdefault(sid, []).append((first, last))
    return runs


def marks_outdated(conn, fmt=5):
    try:
        ids = {r[0] for r in conn.execute("SELECT id FROM sources WHERE index_format = ?", (fmt,))}
    except sqlite3.OperationalError:
        return set()
    if not ids:
        return set()
    runs = _runs(conn, ids)
    marked = "(line GLOB ? OR line GLOB ?)"
    if len(ids) < _BY_RUNS:
        maybe = {sid for sid, spans in runs.items() if any(conn.execute(
            f"SELECT 1 FROM subtitles WHERE rowid BETWEEN ? AND ? AND {marked} LIMIT 1", (lo, hi, *MARKS_GLOB)).fetchone()
            for lo, hi in spans)}
    else:
        maybe = {r[0] for r in conn.execute(f"SELECT DISTINCT source_id FROM subtitles WHERE {marked}", MARKS_GLOB)} & ids
    found = set()
    for sid in maybe:
        lines = [r[0] for lo, hi in runs.get(sid, ())
                 for r in conn.execute("SELECT line FROM subtitles WHERE rowid BETWEEN ? AND ? ORDER BY rowid", (lo, hi))]
        if caption_marks(speaker_arrows(lines)) != lines:
            found.add(sid)
    return found


def promote_unmarked(conn, changed, fmt=5, to=6):
    keep = sorted(changed)
    conn.execute("CREATE TEMP TABLE IF NOT EXISTS _marks_keep (id INTEGER PRIMARY KEY)")
    conn.execute("DELETE FROM _marks_keep")
    conn.executemany("INSERT INTO _marks_keep (id) VALUES (?)", ((i,) for i in keep))
    n = conn.execute("UPDATE sources SET index_format = ? WHERE index_format = ? AND id NOT IN (SELECT id FROM _marks_keep)",
                     (to, fmt)).rowcount
    conn.execute("DROP TABLE _marks_keep")
    return n
