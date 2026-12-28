import re
import os
from aobana import paths
from aobana.server.reader import reader_parts
from aobana.server.reader import reader_state


_SUB_START_TS_RE = re.compile(r"(\d{1,3}:\d{2}:\d{2})")


def _cue_start(line, sub_idx):
    if not sub_idx.TIMECODE_RE.search(line):
        m = sub_idx.SIGNED_TIMECODE_RE.search(line)
        if m is not None:
            s = max(sub_idx._signed_ms(*m.groups()[:5]), 0) // 1000
            return "%02d:%02d:%02d" % (s // 3600, s // 60 % 60, s % 60)
    m = _SUB_START_TS_RE.search(line)
    return m.group(1) if m else ""


def _extract_timed_subtitles(srt_content, relpath):
    from aobana.indexing import indexer as sub_idx
    logs = [v for v in (getattr(sub_idx, "_EXCLUDED_LOG", None), getattr(sub_idx, "_WAKATI_LOG", None), getattr(sub_idx, "_NOTES", None)) if isinstance(v, list)]
    marks = [len(v) for v in logs]
    try:
        return _extract_timed_subtitles_inner(srt_content, relpath, sub_idx)
    finally:
        for v, n in zip(logs, marks):
            del v[n:]


def _extract_timed_subtitles_inner(srt_content, relpath, sub_idx):
    native_aliases = sub_idx.source_readings(srt_content)
    unwrap = sub_idx.bracket_wrapped(srt_content)
    items = []
    group_texts = []
    current_ts = None

    def flush():
        if current_ts is not None and group_texts:
            joined = sub_idx._merge_group(group_texts)
            if not sub_idx.is_music_only_line(joined):
                plain = sub_idx.bar_ruby_plain(joined)
                if items and sub_idx.bar_ruby_plain(items[-1][1]) == plain and (items[-1][1] == joined or plain in (items[-1][1], joined)):
                    if len(joined) > len(items[-1][1]):
                        items[-1] = (items[-1][0], joined)
                else:
                    items.append((current_ts, joined))

    stripped = ['' if sub_idx.ASS_BREAKS_ONLY_RE.fullmatch(s) else s for s in (raw.strip() for raw in srt_content.splitlines())]
    for i, line in enumerate(stripped):
        if not line:
            continue
        if not i & 63:
            reader_parts._part_check()
        if sub_idx.is_line_number(line) and sub_idx._timecode_follows(stripped, i):
            continue
        if sub_idx.is_timecode(line):
            flush()
            current_ts = _cue_start(line, sub_idx) if sub_idx._cue_shown(line) else None
            group_texts = []
            continue
        if sub_idx.is_punctuation_line(line):
            continue
        if unwrap:
            m = sub_idx.WHOLE_BRACKET_RE.fullmatch(line)
            if m:
                line = m.group(1).strip()
                if not line:
                    continue
        cleaned = sub_idx.clean_line(line, relpath, native_aliases)
        if cleaned:
            group_texts.append(cleaned)
    flush()

    raw_texts = [t for _, t in items]
    cleaned_texts, _ = sub_idx.assess_and_clean_wakati(raw_texts, relpath)
    from aobana.indexing.speaker_marks import caption_marks, speaker_arrows
    # The caption marks run over the whole file's lines, as the indexer runs them
    marked = caption_marks(speaker_arrows([sub_idx.finish_caption(txt) for txt in cleaned_texts]))
    out = [(ts, fin) for (ts, _), fin in zip(items, marked) if fin]
    if not any(sub_idx.JAPANESE_CHARS_RE.search(t) for _, t in out):
        return []
    return out


def _subs_db_fallback(db_subs, folder, file_key, reason, detail=""):
    reader_state._log_reader_fallback("subs", file_key, reason, detail)
    from aobana.indexing import source_ranges
    src = db_subs.execute("SELECT id FROM sources WHERE relpath = ?", (file_key,)).fetchone()
    if src is not None and source_ranges.ready(db_subs):
        rows = []
        for first, last, _n in source_ranges.spans(db_subs, src["id"]):
            rows += db_subs.execute(
                "SELECT rowid, line FROM subtitles WHERE rowid BETWEEN ? AND ? AND source_id = ? ORDER BY rowid ASC",
                (first, last, src["id"]),
            ).fetchall()
    elif src is not None:
        rows = db_subs.execute(
            "SELECT rowid, line FROM subtitles WHERE source_id = ? AND file = ? ORDER BY rowid ASC",
            (src["id"], file_key),
        ).fetchall()
    else:
        rows = db_subs.execute(
            "SELECT rowid, line FROM subtitles WHERE file = ? ORDER BY rowid ASC",
            (file_key,),
        ).fetchall()
    from aobana.search.engine import query_highlight_args
    from aobana.search.furigana import highlight_and_furigana, work_key
    wk = work_key("subs", file_key)
    hl = query_highlight_args("", "subs")
    lines = []
    total_chars = 0
    for r in rows:
        reader_parts._part_check()
        line = r["line"]
        total_chars += len(line)
        lines.append({
            "start": "",
            "html": highlight_and_furigana(line, mark=False, bold=False, work=wk, **hl),
            "text": line,
        })
    return {
        "media": "subs",
        "folder": folder,
        "file": file_key,
        "source": "db",
        "fallback_reason": reason,
        "writing_mode": "horizontal",
        "lines": lines,
        "char_count": total_chars,
    }


def _load_subtitle_episode(db_subs, folder, file_key):
    src = db_subs.execute("SELECT id, relpath FROM sources WHERE relpath = ?", (file_key,)).fetchone()
    if src is None:
        return None
    relpath = src["relpath"]
    sub_path = paths.resolve_media_path("subs", relpath)
    if not sub_path or not os.path.isfile(sub_path):
        return _subs_db_fallback(db_subs, folder, relpath, "file_missing", relpath)

    try:
        from aobana.indexing import subtitle_input, indexer as sub_idx
        info = subtitle_input.read(sub_path)
        content = info["text"]
        if info["format"] == "ass":
            content = sub_idx.ass_to_srt(content)
        timed = _extract_timed_subtitles(content, relpath)
    except Exception as exc:
        return _subs_db_fallback(db_subs, folder, relpath, "file_unreadable", f"{type(exc).__name__}: {exc}")
    if not timed:
        return _subs_db_fallback(db_subs, folder, relpath, "file_no_lines", relpath)

    from aobana.search.engine import query_highlight_args
    from aobana.search.furigana import highlight_and_furigana, work_key
    wk = work_key("subs", relpath)
    hl = query_highlight_args("", "subs")
    lines = []
    total_chars = 0
    for ts, line in timed:
        reader_parts._part_check()
        total_chars += len(line)
        lines.append({
            "start": ts,
            "html": highlight_and_furigana(line, mark=False, bold=False, work=wk, **hl),
            "text": line,
        })
    return {
        "media": "subs",
        "folder": folder,
        "file": relpath,
        "source": "file",
        "fallback_reason": None,
        "writing_mode": "horizontal",
        "lines": lines,
        "char_count": total_chars,
    }
