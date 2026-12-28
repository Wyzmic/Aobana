import copy
import importlib

_PAGE_PICTURES = None


def page_pictures(raw, page, zf, lines=()):
    if _PAGE_PICTURES is None:
        return raw
    module, _, name = _PAGE_PICTURES.partition(":")
    return getattr(importlib.import_module(module), name)(raw, page, zf, lines)


def _extra():
    try:
        import aobana.media_extra as media_extra
    except ModuleNotFoundError as e:
        if e.name != "aobana.media_extra":
            raise
        return ()
    for x in media_extra.MEDIA:
        if x["name"] in BASE or x["like"] not in BASE:
            raise ValueError(f"media_extra: {x['name']!r} must be new and like one of {BASE}")
    global _PAGE_PICTURES
    _PAGE_PICTURES = getattr(media_extra, "PAGE_PICTURES", None)
    return tuple(media_extra.MEDIA)


# The five media of the public app, in the order they came (CODED below).
BASE = ('subs', 'epub', 'manga', 'custom', 'audio')


# The media the optional module adds; none in the public app.
EXTRA = _extra()
_ADDED = tuple(x["name"] for x in EXTRA)

# The order the page shows them in: Custom always last, audiobooks before the added media.
SHOWN = ('subs', 'epub', 'manga', 'audio') + _ADDED + ('custom',)

# The order they came into the app. Each one's place here is its code in the result cache's rows
# and its place in a request's media set (`subs,manga`, Aobana Reibun). A new medium goes at the
# end, never between: the codes stay as they are.
CODED = BASE + _ADDED

# The media Check's analysis has a section for, in the page's order: Audiobooks has none, nor an
# added medium that does not ask for one.
ANALYSED = tuple(m for m in SHOWN if m != 'audio' and not any(x["name"] == m and not x.get("analysed")
                                                              for x in EXTRA))

# The media Reading mode opens: every one today. A medium it cannot open stays out of this list.
READABLE = SHOWN

# Settings and the config name each medium by its folder: books for epub (paths.MEDIA_KINDS).
KIND = {'subs': 'subs', 'epub': 'books', 'manga': 'manga', 'custom': 'custom', 'audio': 'audio',
        **{x["name"]: x["kind"] for x in EXTRA}}

# Each medium's FTS5 table.
TABLE = {'subs': 'subtitles', 'epub': 'epubs', 'manga': 'manga', 'custom': 'custom', 'audio': 'audio',
         **{x["name"]: x["table"] for x in EXTRA}}

# Each medium's database file, in the data folder.
DB_FILE = {'subs': 'subs.db', 'epub': 'epub.db', 'manga': 'manga.db', 'custom': 'custom.db',
           'audio': 'audio.db', **{x["name"]: x["db"] for x in EXTRA}}

# The environment variable that names a medium's folder over the config.
ROOT_ENV = {'subs': 'SUBS_ROOT_DIR', 'epub': 'EPUB_ROOT_DIR', 'manga': 'MANGA_ROOT_DIR',
            'custom': 'CUSTOM_ROOT_DIR', 'audio': 'AUDIO_ROOT_DIR', **{x["name"]: x["env"] for x in EXTRA}}

# A medium's default folder under the media root, where no config names one.
FOLDER = {'subs': 'Subtitles', 'epub': 'Books', 'manga': 'Manga', 'custom': 'Custom', 'audio': 'Audiobooks',
          **{x["name"]: x["folder"] for x in EXTRA}}

# The databases a medium keeps beside its index, with the caches (paths.DB_COMPANION_DBS).
BESIDE_DBS = tuple(name for x in EXTRA for name in x.get("beside", ()))

# The module Index library runs for a medium.
INDEXER = {'subs': 'aobana.indexing.indexer', 'epub': 'aobana.indexing.epub_indexer',
           'manga': 'aobana.indexing.manga_indexer', 'custom': 'aobana.indexing.custom_indexer',
           'audio': 'aobana.indexing.audiobook_indexer', **{x["name"]: x["indexer"] for x in EXTRA}}


# The medium an added one is shaped like (its rows, its reader, its search), each medium itself
# where it is its own: an added medium shaped like Custom is drawn and searched by Custom's code.
LIKE = {**{m: m for m in CODED}, **{x["name"]: x["like"] for x in EXTRA}}


def shape(media):
    return LIKE.get(media, media)


def widen(table, fact):
    out = dict(table)
    for x in EXTRA:
        own = x.get("facts", {})
        if fact in own:
            out[x["name"]] = own[fact]
        elif x["like"] in table:
            out[x["name"]] = copy.deepcopy(table[x["like"]])
    return out


def boot():
    return {"shown": list(SHOWN), "coded": list(CODED), "analysed": list(ANALYSED),
            "readable": list(READABLE), "kinds": dict(KIND), "like": dict(LIKE),
            "added": [m for m in CODED if m not in BASE]}
