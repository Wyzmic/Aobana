from aobana.server.reader import reader_parts


# Audiobooks in Reading mode: a title is the work and each chapter of its volumes a part,
# in the audio's order, so a part is as long as a subtitle episode, not a whole volume. A part's
# key is its volume's key, a backslash and the chapter's number.
def _audiobook_part_key(book, chapter):
    return f"{book}{chr(92)}{chapter}"


def _audiobook_split_key(file_key):
    book, sep, chapter = (file_key or "").rpartition(chr(92))
    if not sep or not book or not (chapter.isascii() and chapter.isdigit()):
        return None, None
    return book, int(chapter)


def _audiobook_reader_files(conn, folder):
    from collections import Counter
    from aobana.indexing.audiobook_input import mark_shape
    from aobana.server import routes_audiobook
    volumes = routes_audiobook.episodes(conn, folder)
    names = [vol["file"].partition(chr(92))[2] for vol in volumes]
    marks = [name.split(' ', 1)[0] if mark_shape(name.split(' ', 1)[0]) else name for name in names]
    shared = Counter(marks)
    files = []
    for vol, volume, mark in zip(volumes, names, marks):
        chapters = [c for c in vol["chapters"] if c["lines"]]
        mark = mark if shared[mark] == 1 else volume
        for c in chapters:
            label = c["title"] or (vol["title"] if len(chapters) == 1 else f"{vol['title']} {c['time']}")
            item = {"file": _audiobook_part_key(vol["file"], c["chapter"]), "book": vol["file"],
                    "title": label, "lines": c["lines"]}
            if len(volumes) > 1:
                item["book_folder"] = vol["title"]
                item["mark"] = mark
            files.append(item)
    return files


def _load_audiobook_chapter(conn, folder, file_key):
    from aobana.indexing.audiobook_input import END_MATTER, FREE_TALK
    from aobana.search import audiobook
    from aobana.search.engine import query_highlight_args
    from aobana.search.furigana import highlight_and_furigana, work_key
    book, chapter = _audiobook_split_key(file_key)
    source = audiobook.source_of(conn, book) if book else None
    if source is None:
        return None
    named = {c["chapter"]: c["title"] for c in audiobook.chapters(conn, source["id"])}
    if chapter not in named:
        return None
    heard = source["id"] in audiobook.heard(conn, [source["id"]])
    wk = work_key("audio", book)
    hl = query_highlight_args("", "audio")
    lines = []
    total_chars = 0
    for rowid, line, start_ms, end_ms, _, own in audiobook.book_rows(conn, source["id"], chapter=chapter):
        reader_parts._part_check()
        total_chars += len(line)
        row = {"rowid": rowid, "file": book, "media_type": "audio", "chapter_no": chapter,
               "time": audiobook.stamp(start_ms), "text": line,
               "html": highlight_and_furigana(line, mark=False, bold=False, work=wk, **hl)}
        if own == 1:
            row["own_words"] = True
            if line == FREE_TALK:
                row["free_talk"] = True
        elif own == END_MATTER:
            row["own_words"] = row["end_matter"] = True
        if heard and own != audiobook.TEXT_ONLY:
            row["audio"] = [audiobook.clip(source["id"], start_ms, end_ms)]
        lines.append(row)
    return {
        "media": "audio",
        "folder": folder,
        "file": file_key,
        "book": book,
        "chapter": chapter,
        "title": named[chapter],
        "kind": "audiobook",
        "source": "file",
        "fallback_reason": None,
        "writing_mode": "horizontal",
        "css": "",
        "html": "",
        "lines": lines,
        "char_count": total_chars,
        "pause_lock": audiobook.pause_lock(source, audiobook.book_silences(conn, source["id"])) if heard else None,
    }
