import threading
from aobana.server import app as server
from aobana.server.reader import reader_audiobook
from collections import OrderedDict
from flask import g


# Skipping through parts loads only the one stopped on: each tab numbers its
# part loads, and a load stops as soon as a newer one from the same tab has started.
_PART_SEQ_LOCK = threading.Lock()
_PART_LATEST = OrderedDict()
_PART_LATEST_MAX = 256
_PART_CTX = threading.local()


class _PartSuperseded(BaseException):
    pass


def _part_begin(client, seq):
    _PART_CTX.key = None
    if not client or seq is None:
        return True
    with _PART_SEQ_LOCK:
        if seq < _PART_LATEST.get(client, -1):
            return False
        _PART_LATEST[client] = seq
        _PART_LATEST.move_to_end(client)
        while len(_PART_LATEST) > _PART_LATEST_MAX:
            _PART_LATEST.popitem(last=False)
    _PART_CTX.key = (client, seq)
    return True


def _part_check():
    key = getattr(_PART_CTX, "key", None)
    if key is not None and _PART_LATEST.get(key[0], -1) > key[1]:
        raise _PartSuperseded()


def _part_label(media, file_key, folder):
    if not file_key:
        return ""
    try:
        if media == "epub":
            _, db_epub = server.get_db()
            title = server.format_book_title(file_key, db_epub=db_epub)
        elif media == "subs":
            db_subs, _ = server.get_db()
            title = server.get_formatted_title(db_subs, file_key) if db_subs is not None else file_key
        elif media == "manga":
            from aobana.search.titles import format_manga_title
            title = format_manga_title(file_key)
        elif media == "audio":
            conn = server.get_audio_db()
            # Read once a request: 保存 names every place and bookmark of a title
            read = g.setdefault("audiobook_parts", {})
            if folder not in read:
                read[folder] = reader_audiobook._audiobook_reader_files(conn, folder) if conn is not None and folder else []
            parts = read[folder]
            hit = next((p for p in parts if p.get("file") == file_key), None)
            if hit:
                title = f"{hit['mark']} · {hit['title']}" if hit.get("mark") else hit["title"]
            else:
                book, _ = reader_audiobook._audiobook_split_key(file_key)
                from aobana.search.titles import format_audiobook_title
                title = format_audiobook_title(book or file_key)
        else:
            from aobana.search.titles import format_custom_title
            title = format_custom_title(file_key.replace(chr(92), "/").split("/")[-1])
    except Exception:
        title = file_key
    cut = title.find(folder + "｜") if folder else -1
    if cut >= 0 and cut + len(folder) + 1 < len(title):
        title = title[cut + len(folder) + 1:]
    return title
