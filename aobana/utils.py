import functools
import hashlib
import json
import os
import re
import shutil
import tempfile
import sqlite3
import sys
import threading
import unicodedata
import weakref
from datetime import datetime
from aobana.media import CODED as MEDIA_NAMES, TABLE as _MEDIA_TABLE, shape as _shape, widen as _widen

_HW_DAKU_MAP = {
    'ｶﾞ': 'ガ', 'ｷﾞ': 'ギ', 'ｸﾞ': 'グ', 'ｹﾞ': 'ゲ', 'ｺﾞ': 'ゴ',
    'ｻﾞ': 'ザ', 'ｼﾞ': 'ジ', 'ｽﾞ': 'ズ', 'ｾﾞ': 'ゼ', 'ｿﾞ': 'ゾ',
    'ﾀﾞ': 'ダ', 'ﾁﾞ': 'ヂ', 'ﾂﾞ': 'ヅ', 'ﾃﾞ': 'デ', 'ﾄﾞ': 'ド',
    'ﾊﾞ': 'バ', 'ﾋﾞ': 'ビ', 'ﾌﾞ': 'ブ', 'ﾍﾞ': 'ベ', 'ﾎﾞ': 'ボ',
    'ﾊﾟ': 'パ', 'ﾋﾟ': 'ピ', 'ﾌﾟ': 'プ', 'ﾍﾟ': 'ペ', 'ﾎﾟ': 'ポ',
    'ｳﾞ': 'ヴ'
}

_HW_MAP = str.maketrans({
    'ｧ': 'ァ', 'ｱ': 'ア', 'ｨ': 'ィ', 'ｲ': 'イ', 'ｩ': 'ゥ', 'ｳ': 'ウ',
    'ｪ': 'ェ', 'ｴ': 'エ', 'ｫ': 'ォ', 'ｵ': 'オ', 'ｶ': 'カ', 'ｷ': 'キ',
    'ｸ': 'ク', 'ｹ': 'ケ', 'ｺ': 'コ', 'ｻ': 'サ', 'ｼ': 'シ', 'ｽ': 'ス',
    'ｾ': 'セ', 'ｿ': 'ソ', 'ﾀ': 'タ', 'ﾁ': 'チ', 'ｯ': 'ッ', 'ﾂ': 'ツ',
    'ﾃ': 'テ', 'ﾄ': 'ト', 'ﾅ': 'ナ', 'ﾆ': 'ニ', 'ﾇ': 'ヌ', 'ﾈ': 'ネ',
    'ﾉ': 'ノ', 'ﾊ': 'ハ', 'ﾋ': 'ヒ', 'ﾌ': 'フ', 'ﾍ': 'ヘ', 'ﾎ': 'ホ',
    'ﾏ': 'マ', 'ﾐ': 'ミ', 'ﾑ': 'ム', 'ﾒ': 'メ', 'ﾓ': 'モ', 'ｬ': 'ャ',
    'ﾔ': 'ヤ', 'ｭ': 'ュ', 'ﾕ': 'ユ', 'ｮ': 'ョ', 'ﾖ': 'ヨ', 'ﾗ': 'ラ',
    'ﾘ': 'リ', 'ﾙ': 'ル', 'ﾚ': 'レ', 'ﾛ': 'ロ', 'ﾜ': 'ワ', 'ｦ': 'ヲ',
    'ﾝ': 'ン', 'ｰ': 'ー', 'ﾞ': '゛', 'ﾟ': '゜'
})

def convert_hw_katakana(text: str) -> str:
    for hw, fw in _HW_DAKU_MAP.items():
        text = text.replace(hw, fw)
    return text.translate(_HW_MAP)

KANA_RE = r'[\u3040-\u309F\u30A0-\u30FF\u31F0-\u31FF\uFF65-\uFF9F\u3031-\u3035\U0001B000-\U0001B16Fa-zA-Z0-9ａ-ｚＡ-Ｚ０-９ー・･ﾞﾟﾞ゛゜.･･\s\-/／＼]+'
KANJI_CHARS = r"\u4E00-\u9FFF\u3400-\u4DBF\uF900-\uFAFF\U00020000-\U0003347F\U0002F800-\U0002FA1F\u3005\U0001B000-\U0001B16F"
KANJI_PATTERN = rf"[{KANJI_CHARS}０-９0-9]+(?:[ヶヵ][{KANJI_CHARS}]+)*[\u3040-\u309F]*"
ALPHA_CHARS = r"a-zA-Zａ-ｚＡ-Ｚ0-9０-９α-ωΑ-Ω\'\.\u00C0-\u024F\u2160-\u217F"
ALPHA_PATTERN = rf"[{ALPHA_CHARS}]+(?:[ \t\-　]+[{ALPHA_CHARS}]+)*"
RUBY_BASE_RE = rf"(?:{KANJI_PATTERN}|{ALPHA_PATTERN})"
_SPACED_KANJI_BASE = rf"[{KANJI_CHARS}]+(?:[ 　][{KANJI_CHARS}]+)+"
_SUBS_BOUNDED_READING = rf'(?:{KANA_RE}|[●•]+|[ぁ-ゖァ-ヺー︱]+)'
RUBY_RE = re.compile(rf'(?:(?:｜｜|[｜|])((?<=｜｜)[^()\n\r\t]+?|{_SPACED_KANJI_BASE}|[^()\n\r\t 　]+?)|({RUBY_BASE_RE}))\(((?(1){_SUBS_BOUNDED_READING}|{KANA_RE}))\)')
BOOK_RUBY_BASE = r'[^()｜\n\r\t]'
BOOK_RUBY_RE = re.compile(rf'(?:｜({BOOK_RUBY_BASE}+?)|(?!)({RUBY_BASE_RE}))\(({KANA_RE})\)')
BOOK_BAR_RUBY_RE = re.compile(rf'｜({BOOK_RUBY_BASE}+?)\((?![^()\n\r]*[{KANJI_CHARS}])[^()\n\r]*\)')

NATIVE_TAG_RE = re.compile(r'[<＜]\s*/?\s*(?:ruby|rb|rt|rp)\b[^>＞]*[>＞]', re.I)
NATIVE_ENCODED_TAG_RE = re.compile(r'&lt;\s*/?\s*(?:ruby|rb|rt|rp)\b.*?&gt;', re.I)
NATIVE_RUBY_RE = re.compile(r'<ruby\b[^>]*>(.*?)</ruby\s*>', re.I | re.S)
NATIVE_RB_RE = re.compile(r'<rb\b[^>]*>(.*?)</rb\s*>', re.I | re.S)
NATIVE_PAIR_RE = re.compile(r'<rb\b[^>]*>(.*?)</rb\s*>\s*<rt\b[^>]*>(.*?)</rt\s*>', re.I | re.S)
NATIVE_RB_LABEL_RE = re.compile(r'[（(]\s*<rb\b[^>]*>(.*?)</rb\s*>([ぁ-ゖー 　]+|[ァ-ヺー 　]+|[ｦ-ﾟ 　]+)[）)]', re.I)
NATIVE_RB_TAIL_RE = re.compile(r'[ぁ-ゖァ-ヺーｦ-ﾟ 　]+')


def ruby_re_for(media: str):
    if _shape(media) in ('custom', 'audio'):
        return re.compile(r'(?!)')
    return BOOK_RUBY_RE if media in ('epub', 'manga') else RUBY_RE


_CUSTOM_READING = r'[ぁ-ゖァ-ヺーゝゞヽヾ・]+'
CUSTOM_RUBY_RE = re.compile(rf'(?:｜([^｜()（）《》\n]+?)|([{KANJI_CHARS}〆ヶ]+))'
                            rf'(?:[(]({_CUSTOM_READING})[)]|（({_CUSTOM_READING})）|《({_CUSTOM_READING})》)')
NAME_RUBY_RE = re.compile(rf'([{KANJI_CHARS}〆ヶ]+)[ 　]?'
                          rf'(?:[(]({_CUSTOM_READING})[)]|（({_CUSTOM_READING})）|《({_CUSTOM_READING})》)')


def custom_ruby(line):
    parts, marks, readings, at, pos = [], [], [], 0, 0
    for m in CUSTOM_RUBY_RE.finditer(line):
        base = m.group(1) or m.group(2)
        reading = m.group(3) or m.group(4) or m.group(5)
        parts.append(line[at:m.start()])
        pos += m.start() - at
        parts.append(base)
        marks.append(['ruby', pos, pos + len(base), 'W:' + reading])
        readings.append(reading)
        pos += len(base)
        at = m.end()
    if not marks:
        return line, [], []
    parts.append(line[at:])
    return ''.join(parts), marks, readings


def media_connections(dbs, db_epub=None, db_manga=None):
    if isinstance(dbs, dict):
        return dbs
    return {"subs": dbs, "epub": db_epub, "manga": db_manga}


def parse_media(value):
    if not value or ',' not in value:
        return value
    names = [m for m in MEDIA_NAMES if m in {p.strip().lower() for p in value.split(',')}]
    if not names:
        return value
    return 'all' if len(names) == len(MEDIA_NAMES) else ','.join(names)


def media_has(media, name):
    return media == 'all' or name in media.split(',')


def media_wanted(media):
    return tuple(m for m in MEDIA_NAMES if media_has(media, m))


def _book_display_ruby(bar_reading=None):
    reading = KANA_RE if bar_reading is None else rf'(?(1){bar_reading}|{KANA_RE})'
    return re.compile(rf'(?:｜({BOOK_RUBY_BASE}+?)\(|([{KANJI_CHARS}]+)[（(])({reading})[）)]')


BOOK_DISPLAY_RUBY_RE = _book_display_ruby('[^()]+')
BOOK_KANA_RUBY_RE = _book_display_ruby()
GLOSS_KANA_RE = re.compile(r'[ぁ-ゖァ-ヺー・]+(?:[ 　]+[ぁ-ゖァ-ヺー・]+)*')
GLOSS_KANA_ONE_SCRIPT_RE = re.compile(r'[ァ-ヺー・]+(?:[ 　]+[ァ-ヺー・]+)*|[ぁ-ゖー・]+(?:[ 　]+[ぁ-ゖー・]+)*')


class GlossRuby:

    def __init__(self, accept, pattern=None):
        self.accept = accept
        self.pattern = BOOK_DISPLAY_RUBY_RE if pattern is None else pattern

    def ok(self, m) -> bool:
        whole = m.group(0)
        if m.group(1) is not None:
            return whole.endswith(')')
        opened = whole[len(m.group(2))]
        return (whole[-1] == (')' if opened == '(' else '）')
                and not (m.start() and m.string[m.start() - 1] == '｜')
                and GLOSS_KANA_RE.fullmatch(m.group(3)) is not None
                and self.accept(m))

    def finditer(self, text):
        return (m for m in self.pattern.finditer(text) if self.ok(m))

    def sub(self, repl, text):
        def one(m):
            if not self.ok(m):
                return m.group(0)
            return m.expand(repl) if isinstance(repl, str) else repl(m)
        return self.pattern.sub(one, text)


SUBS_GLOSS_RE = re.compile(rf'(?:(?!)()|([{KANJI_CHARS}]+))（([ぁ-ゖァ-ヺー・ 　]+)）')


class SubsGlossRuby:

    def __init__(self, accept):
        self.accept = accept

    def finditer(self, text):
        ruby = list(RUBY_RE.finditer(text))
        if '（' not in text:
            return iter(ruby)
        glosses = [m for m in SUBS_GLOSS_RE.finditer(text)
                   if not (m.start() and text[m.start() - 1] in '｜|')
                   and GLOSS_KANA_RE.fullmatch(m.group(3)) is not None
                   and not any(r.start() < m.end() and m.start() < r.end() for r in ruby)
                   and self.accept(m)]
        return iter(sorted(ruby + glosses, key=lambda m: m.start()))


_KANJI_WORD_RE = re.compile(rf'[{KANJI_CHARS}]{{2,}}')

_COMPAT_KANJI_RE = re.compile(r'[豈-﫿\U0002F800-\U0002FA1F]')


def _compat_kanji(m):
    c = unicodedata.normalize("NFC", m.group(0))
    return c if len(c) == 1 else m.group(0)


def fold_compat(text: str) -> str:
    return _COMPAT_KANJI_RE.sub(_compat_kanji, text) if text else text


_SPACED_EQ_RE = re.compile(r'(?<=[^\s=＝])[ \t　]*([=＝])[ \t　]*(?=[^\s=＝])')


def _minus_run(chunk: str, follows: bool) -> str:
    run = len(chunk) - len(chunk.lstrip('-－ーｰ'))
    if run == 0 or (run == 1 and chunk[0] in '-－') or (run == len(chunk) and not follows):
        return chunk
    return ('-' if set(chunk[:run]) == {'-'} else '－') + chunk[run:]


# What may stand before a minus that starts an exclusion inside a star term (_glued_minus): a
# star, kana or a kanji. A Latin letter, a digit or a symbol keeps its hyphen (`*e-mail*`, `*^-^*`).
_GLUE_BEFORE = re.compile(r'[*＊\u3040-\u30ff\u3400-\u9fff々〆]')


def _glued_minus(chunk: str, starred: bool = False) -> list:
    if not (starred or any(c in '*＊' for c in chunk)) or any(c in '"“”' for c in chunk):
        return [chunk]
    for at in range(1, len(chunk) - 1):
        if (chunk[at] in '-－' and _GLUE_BEFORE.match(chunk[at - 1])
                and chunk[:at].strip('*＊-－') and chunk[at + 1:].strip('*＊-－')):
            return [chunk[:at]] + _glued_minus(chunk[at:], True)
    return [chunk]


def quoted_split(text: str):
    terms, current, quoted = [], [], False
    for char in text:
        if char in ('"', '“', '”'):
            quoted = not quoted
        if char.isspace() and not quoted:
            if current:
                terms.append(''.join(current))
                current = []
        else:
            current.append(char)
    if current:
        terms.append(''.join(current))
    return terms

def normalize_query(q: str, exact: bool = False) -> str:
    chunks = quoted_split(q)
    if not exact:
        chunks = [piece for chunk in chunks for piece in _glued_minus(chunk)]
    chunks = [_minus_run(chunk, at + 1 < len(chunks)) for at, chunk in enumerate(chunks)]
    out, at = [], 0
    while at < len(chunks):
        if chunks[at] in ('-', '－') and at + 1 < len(chunks):
            out.append(_minus_run(chunks[at] + chunks[at + 1], at + 2 < len(chunks)))
            at += 2
        else:
            out.append(chunks[at])
            at += 1
    parts = re.split(r'(["“”])', ' '.join(out))
    quoted = False
    for i, part in enumerate(parts):
        if part in ('"', '“', '”'):
            quoted = not quoted
        elif not quoted:
            parts[i] = _SPACED_EQ_RE.sub(r'\1', part)
    return ''.join(parts)


_TITLE_FILTER_GAPS = re.compile(r'[\s・]')


def fold_title_filter(text: str) -> str:
    # Spaces and the name dot never count: 夏目漱石 finds 夏目 漱石, マルコポーロ マルコ・ポーロ
    return _TITLE_FILTER_GAPS.sub('', katakana_to_hiragana(unicodedata.normalize('NFKC', text or '')).lower())


def title_filter_words(needle: str) -> list:
    return [w for w in (fold_title_filter(part) for part in (needle or '').split()) if w]


def title_filter_match(words, *texts) -> bool:
    hay = [fold_title_filter(t) for t in texts if t]
    return all(any(w in h for h in hay) for w in words)


def index_busy(error) -> bool:
    text = str(error).lower()
    return "is locked" in text or "database is busy" in text


_FTS_QUERY_ERRORS = ("fts5:", "unterminated string", "no such column", "unknown special query")


def fts_query_error(error) -> bool:
    text = str(error).lower()
    return any(s in text for s in _FTS_QUERY_ERRORS)


def ruby_index_extras(line: str, regex, base_forms: str, readings: str):
    if '(' not in line:
        return base_forms, readings
    line = fold_compat(line)
    matches = [m for m in regex.finditer(line) if len(m.group(3).strip()) >= 2]
    if not matches:
        return base_forms, readings
    normalized = [re.sub(r'[ 　]', '', m.group(3)).replace('･', '・') for m in matches]
    readings = readings + " " + " ".join(katakana_to_hiragana(r) for r in normalized)
    base_forms = base_forms + " " + " ".join(normalized)
    bases = ruby_index_bases(matches, base_forms)
    if bases:
        base_forms = base_forms + " " + " ".join(bases)
    return base_forms, readings


def ruby_index_bases(matches, base_forms: str) -> list:
    tokens = set(base_forms.split())
    bases = []
    for m in matches:
        base = re.sub(r'[ 　]', '', m.group(1) or m.group(2))
        if _KANJI_WORD_RE.fullmatch(base) and base not in tokens:
            tokens.add(base)
            bases.append(base)
    return bases

SPACES_BEFORE_DASH_RE = re.compile('[ 　]{2,}(?=[―—])')

def replace_until_fixed(text, rules, dash_spaces=True):
    if dash_spaces:
        text = SPACES_BEFORE_DASH_RE.sub(' ', text)
    if not _sources_re(rules).search(text):
        return text
    for _ in range(len(text) + 1):
        before = text
        for src, dst in rules:
            text = text.replace(src, dst)
        if text == before:
            break
    return text


_SOURCES_RE = {}


def _sources_re(rules):
    key = tuple(rules)
    found = _SOURCES_RE.get(key)
    if found is None:
        found = re.compile('|'.join(re.escape(src) for src, _ in key)) if key else re.compile('(?!)')
        _SOURCES_RE[key] = found
    return found


SUBS_STR_REPLACEMENTS = [
    (">>", " "),
    ("?　", "？"), ("? ",  "？"), ("?",   "？"),
    ("？　", "？"), ("？ ", "？"),
    ("!　", "！"), ("! ",  "！"), ("!",   "！"),
    ("！　", "！"), ("！ ", "！"),
    ("｡", "。"), ("。　", "。"), ("。 ", "。"), (" 。", "。"),
    ("､", "、"), ("、 ", "、"), (" 、", "、"),
    ("……",    "…"), ("...",   "…"), ("････", "…"), ("･･･", "…"), ("･･", "："), ("…　",   "…"),
    ("… ",    "…"), (" …",    "…"), ("　…",   "…"),
    ("➡　", "――"), ("➡ ",  "――"), ("➡",   "――"),
    ("➨　", "――"), ("➨ ",  "――"), ("➨",   "――"),
    (" ―",  "――"), ("　―", "――"), (" —",  "――"), ("　—", "――"),
    ("｢",      "「"), ("｣",     "」"), ("「　",  "「"),
    (" 「",   "「"), ("」　",  "」"), ("」 ",   "」"),
    ("　(", "("), (" ( ", "("), ("( ",  "("), ("(　", "("),
    (" )",  ")"), ("　)", ")"), ("[", "（"), ("]", "）"),
    ("<",    "＜"), (">",    "＞"), ("＞ ",  "＞"), ("＞　", "＞"),
    ("＜ ",  "＜"), ("＜　", "＜"),
    ("）　", "）"), ("） ",  "）"), ("　（", "（"), (" （",  "（"),
    ("~ ",  "~"), (" ~",  "~"),
    ("〜",  "～"),
    (" : ", "："), (":",   "："),
    (" ･ ", "･"), (" ･",  "･"), ("･ ",  "･"), ("･",   "・"),
    (" ・","・"), ("・ ","・"),
    ('"',   '”'), ("→",   ""),
    ("◻",   ""),
    ("☏",   "☎"),
]

EPUB_STR_REPLACEMENTS = [
    ("｢", "「"), ("｣", "」"),
    ("｡", "。"), ("､", "、"),
    ("･", "・"),

    ("〜", "～"),

    ("？　", "？"), ("？ ", "？"),
    ("！　", "！"), ("！ ", "！"),
    ("。　", "。"), ("。 ", "。"), (" 。", "。"),
    ("、　", "、"), ("、 ", "、"), (" 、", "、"),
    ("「　", "「"), (" 「", "「"), ("」　", "」"), ("」 ", "」"),
    ("『　", "『"), (" 『", "『"), ("』　", "』"), ("』 ", "』"),
    ("（　", "（"), (" （", "（"), ("）　", "）"), ("） ", "）"),
    ("　（", "（"), ("　）", "）"),
    ("〈　", "〈"), (" 〈", "〈"), ("〉　", "〉"), ("〉 ", "〉"),
    ("《　", "《"), (" 《", "《"), ("》　", "》"), ("》 ", "》"),
    ("【　", "【"), (" 【", "【"), ("】　", "】"), ("】 ", "】"),
    (" ・", "・"), ("・ ", "・"),
    ("~ ", "~"), (" ~", "~"),

    (" ―", "――"), ("　―", "――"), (" —", "――"), ("　—", "――"),

    ("……", "…"),
    ("...", "…"),
    ("…　", "…"), ("… ", "…"), (" …", "…"), ("　…", "…"),
]

CUSTOM_STR_REPLACEMENTS = []
# An audiobook's subtitle is the book's own text, and its list is its own: a rule changes how a
# line looks and is searched, never what the voice says. No word, bracket, number or reading goes;
# only a space after a mark that ends a clause, and a mark no one sees. A run of dots or dashes is
# written one way, as the subtitles write it: …… and longer are …, and two or more dashes, ── ―――
# ─― alike, are ―― (AUDIO_DASH_RUN). A lone dash stays: it is a hyphen or a long vowel more often
# (ＡＲＸ─７, 紀尾井町３─２３, メッセ─ジ, ２—１). 〜 and ～ stay as written: every
# tokenizer reads ～ as 〜, so the words are the same either way.
# The books' list also drops a space before an opening bracket or before …; an audiobook keeps those
# (青年　……いや: a speaker's name before his words). audiobook_input.tidy applies it.
AUDIO_STR_REPLACEMENTS = [
    ("\u200b", ""), ("\u200c", ""), ("\u200d", ""), ("\u2060", ""), ("\ufeff", ""),
    ("？　", "？"), ("？ ", "？"), ("！　", "！"), ("！ ", "！"),
    ("。　", "。"), ("。 ", "。"), (" 。", "。"),
    ("、　", "、"), ("、 ", "、"), (" 、", "、"),
    ("」　", "」"), ("」 ", "」"), ("』　", "』"), ("』 ", "』"),
    ("）　", "）"), ("） ", "）"), ("〉　", "〉"), ("〉 ", "〉"),
    ("》　", "》"), ("》 ", "》"), ("】　", "】"), ("】 ", "】"),
    ("〟　", "〟"), ("〟 ", "〟"), ("］　", "］"), ("］ ", "］"),
    ("……", "…"),
]
AUDIO_DASH_RUN = re.compile('[―─—]{2,}')
# A half-width ? or ! that a Japanese character stands before, or that kana or a kanji follows, is the
# full-width one (ほんと!?, 言うな!! 」, レベル１６６!?, 〝嘘〟!?); beside Latin letters and half-width
# digits it stays (go!, watch?v=, minute?）, 2!).
# The same on a query, so a search typed either way finds it (engine.media_query).
AUDIO_MARK_RE = re.compile('(?<=[ぁ-ゟァ-ヿー㐀-鿿豈-﫿々〆〇～〜…‥―─、。「」『』（）〈〉《》【】〟？！０-９])[?!]+'
                           '|[?!]+(?=[ぁ-ゟァ-ヿー㐀-鿿豈-﫿々〆〇])')
_AUDIO_MARKS = str.maketrans({"?": "？", "!": "！"})


def audio_marks(text):
    return AUDIO_MARK_RE.sub(lambda m: m.group().translate(_AUDIO_MARKS), text) if ('?' in text or '!' in text) else text


def audio_dashes(text):
    return AUDIO_DASH_RUN.sub('――', text)


MANGA_STR_REPLACEMENTS = [
    ("〜", "～"),
    ("カラ一", "カラー"), ("力ラー", "カラー"),
    ("デー夕", "データ"),
]
MANGA_WORD_REPLACEMENTS = {
    "十ミ": "ナミ", "口ビン": "ロビン", "二コ": "ニコ",
    "工ネル": "エネル", "ロジャ一": "ロジャー", "アラバス夕": "アラバスタ", "フランキ一": "フランキー",
    "エ一ス": "エース", "ゾ口": "ゾロ", "へルメッポ": "ヘルメッポ", "ア一ロン": "アーロン",
    "シャー口ット": "シャーロット", "ドレスロ一ザ": "ドレスローザ", "ドンキホ一テ": "ドンキホーテ",
    "バギ一": "バギー", "サイファ一ポール": "サイファーポール", "ボルサリ一ノ": "ボルサリーノ",
    "スモーカ一": "スモーカー", "トンタッ夕": "トンタッタ", "クイ一ン": "クイーン", "ブロギ一": "ブロギー",
    "メリ一": "メリー", "リッチ一": "リッチー", "ガレ一ラ": "ガレーラ", "クマシ一": "クマシー",
    "オールブル一": "オールブルー", "オ一ルブルー": "オールブルー", "ウォ一ターセブン": "ウォーターセブン",
    "カル一": "カルー",
    "みどりは緑星": "｜緑星(みどりぼし)",
    "口マ": "ロマ", "力ヤ": "カヤ", "力ネキ": "カネキ", "二シキ": "ニシキ", "二ムラ": "ニムラ", "ク口": "クロ",
    "十オト": "ナオト", "ヒナ夕": "ヒナタ", "夕ケミ": "タケミ",
    # Kanji words misread by one look-alike, each read on the printed page; none is a word of its own
    "吶術": "呪術", "喉術": "呪術", "徊戦": "廻戦", "襖戦": "廻戦", "襖軼": "廻戦", "廻軼": "廻戦", "映種": "喰種", "啖種": "喰種", "喚種": "喰種", "喧種": "喰種", "唸種": "喰種",
    "抽者": "拙者", "描者": "拙者", "淮特": "准特", "推特等": "准特等", "推特評捜査": "准特等捜査", "維特等": "准特等", "淮将": "准将",
    "携等捜査": "特等捜査", "援査官": "捜査官", "攫査官": "捜査官", "携査": "捜査", "娼集": "編集", "卍薈": "卍會", "屈史": "歴史",
    "緊破": "撃破", "緊退": "撃退", "緊走": "暴走", "緊栄": "繁栄", "緊丸": "睾丸", "熕悩": "煩悩", "痙囚": "殛囚", "痙刑": "殛刑",
    "矜特": "矜恃", "矜侍": "矜恃", "爆異": "驚異", "頷域": "領域", "頷土": "領土", "疱丁": "庖丁", "妊務": "任務", "妊機": "好機",
    "妊番衆": "庭番衆", "妊否衆": "庭番衆", "贈星": "贈呈", "贈量": "贈呈", "掏束": "拘束", "靺造": "鞣造", "採稲場": "採掘場",
    "潰物": "漬物", "釗奪": "剥奪", "描縛": "捕縛", "哭破": "突破", "揶制": "抑制", "演賊": "海賊", "輸郭": "輪郭", "矯小": "矮小",
    "竣足": "俊足", "滅莉師": "滅却師", "滅部師": "滅却師", "滅球師": "滅却師", "任務送行": "任務遂行", "通りに送行": "通りに遂行",
    "を送行し": "を遂行し", "諷歌し": "謳歌し",
}
_MANGA_KATAKANA = 'ァ-ヴヵヶ'
MANGA_KATAKANA_REPLACEMENTS = [
    (re.compile(rf'(?<=[{_MANGA_KATAKANA}])一(?![ノヵヶ])(?=[{_MANGA_KATAKANA}])'), 'ー'),
    (re.compile(rf'(?<=[{_MANGA_KATAKANA}]ー)一(?![ノヵヶ])(?=[{_MANGA_KATAKANA}])'), ''),
    (re.compile(rf'(?<=[ァ-ヂテ-ヴヵヶー])二(?=[{_MANGA_KATAKANA}])|二(?=[ャュョァィゥェォ])'), 'ニ'),
    (re.compile(rf'(?<=[{_MANGA_KATAKANA}ー])口(?=[{_MANGA_KATAKANA}])'), 'ロ'),
]
_MANGA_WORD_RE = re.compile("|".join(re.escape(k) for k in sorted(MANGA_WORD_REPLACEMENTS, key=lambda k: (-len(k), k))))
MANGA_RE_REPLACEMENTS = [
    (re.compile(r'．{2,}'), '…'),
    (re.compile(r'…{2,}'), '…'),
    (re.compile(r'^ー+'), '――'),
]


def normalize_manga_text(text: str) -> str:
    for src, dst in MANGA_STR_REPLACEMENTS:
        text = text.replace(src, dst)
    for pattern, dst in MANGA_RE_REPLACEMENTS:
        text = pattern.sub(dst, text)
    text = _MANGA_WORD_RE.sub(lambda m: MANGA_WORD_REPLACEMENTS[m[0]], text)
    for pattern, dst in MANGA_KATAKANA_REPLACEMENTS:
        text = pattern.sub(dst, text)
    return text


_KATAKANA_TO_HIRAGANA = str.maketrans(
    'ァアィイゥウェエォオカガキギクグケゲコゴサザシジスズセゼソゾタダチヂッツヅテデトドナニヌネノハバパヒビピフブプヘベペホボポマミムメモャヤュユョヨラリルレロヮワヰヱヲンヴヵヶ',
    'ぁあぃいぅうぇえぉおかがきぎくぐけげこごさざしじすずせぜそぞただちぢっつづてでとどなにぬねのはばぱひびぴふぶぷへべぺほぼぽまみむめもゃやゅゆょよらりるれろゎわゐゑをんゔゕゖ'
)


def katakana_to_hiragana(text: str) -> str:
    return text.translate(_KATAKANA_TO_HIRAGANA)


def normalize_cjk_spacing(text: str) -> str:
    t = text.strip()
    if not t:
        return ""

    t = re.sub(r'[ \t　]+', ' ', t).strip()
    tokens = t.split(' ')
    if len(tokens) <= 1:
        return t

    cjk_single_re = re.compile(r'^[一-鿿぀-ヿ々゠-ヿ0-9０-９]$')

    new_tokens = []
    buf = []

    for tok in tokens:
        if cjk_single_re.match(tok):
            buf.append(tok)
            buf_str = ''.join(buf)
            if re.match(r'^第[一二三四五六七八九十百0-9０-９]+[部章巻節話篇]$', buf_str):
                new_tokens.append(buf_str)
                buf = []
        else:
            if buf:
                new_tokens.append(''.join(buf))
                buf = []
            new_tokens.append(tok)

    if buf:
        new_tokens.append(''.join(buf))

    return ' '.join(new_tokens).strip()


BOOK_SERIES_PREFIXES = [
    r'^國體詳解双書\s*',
    r'^ＮＨＫ出版\s*学びのきほん\s*',
    r'^NHK出版\s*学びのきほん\s*',
    r'^ＮＨＫ\s*「?１００分ｄｅ名著」?\s*ブックス?\s*',
    r'^NHK\s*「?100分de名著」?\s*ブックス?\s*',
    r'^別冊ＮＨＫ１００分de名著\s*',
    r'^別冊NHK100分de名著\s*',
    r'^岩波少年文庫\s*\d*\s*',
    r'^P[\+＋]D\s*BOOKS\s*',
    r'^古典現代語訳叢書\s*',
    r'^ことば選び辞典\s*',
    r'^古典文学の世界\s*',
    r'^日本語シリーズ\s*',
    r'^桑原岩雄著作復刻選\s*',
]
BOOK_BRACKET_VOL_RE = re.compile(
    r"\s*[\(\（\[\［\【\〔〈《<]\s*"
    r"(上|中|下|前|後|前編|中編|後編|前篇|中篇|後篇|上巻|中巻|下巻|冬上|冬下|春・夏|秋|"
    r"[0-9０-９]{1,3}|[一二三四五六七八九十]{1,3}|"
    r"第?[0-9０-９一二三四五六七八九十百]+(?:巻|話|部|編|篇|章|回|冊|集|幕)|"
    r"(?:Vol|Volume|Part)\.?\s*[0-9０-９IVX]+)"
    r"\s*[\)\）\]\］\】\〕〉》>](?![のにをがはとでやもへ歳才代])",
    re.IGNORECASE,
)
BOOK_PUB_KEYWORDS_RE = re.compile(
    r"文庫|新書|ブックス|BOOKS|ノベル|NOVEL|コミックス|COMIC|出版|書房|書店|選書|叢書|シリーズ|"
    r"コレクション|レーベル|ディスカヴァー|Impress|インプレス|NextPublishing|OnDeck|"
    r"限定|特典|SS|イラスト|書き下ろし|書下ろし|電子|版|付|合本|試し読み|無料|記念",
    re.IGNORECASE,
)
BOOK_ANGLE_JUNK_RE = re.compile(r"\s*[〈《<]([^〉》<>]*)[〉》>]", re.IGNORECASE)
BOOK_ANGLE_PUB_RE = re.compile(
    r"文庫|新書|ブックス|BOOKS|ノベル|NOVELS|限定版|特別版|特典版|新装版|改訂版|増補決定版|オールカラー版|完全版|トークメーカー版|電子",
    re.IGNORECASE,
)
BOOK_TRAILING_IMPRINT_RE = re.compile(
    r"\s*(?:PHP文芸文庫|PHP文庫|徳間文庫|えちかわ文庫|プリンセス文庫|ｅマニア文庫|ステイタス文庫|鹿砦社新書|Forest2545新書|スマートブックス)$"
)
BOOK_DANGLING_EDGE_RE = re.compile(r"(?:\s+-\s*$|\s*[:：]\s*$)")
BOOK_UPLOADER_PLACEHOLDERS = frozenset({"Unknown", "unknown", "Yuri Yuru"})
BOOK_PROMO_BRACKET_RE = re.compile(r"音声|DL|付|対応|記念|限定|特典|無料|改訂|新装|完訳|語録|no[\s_]*name", re.IGNORECASE)
BOOK_INVISIBLE_RE = re.compile("[\u200b-\u200d\u2060\ufeff]")
BOOK_AUTHOR_ROLE_RE = re.compile(
    r"(?:[\(\（](?:編|編集|著|訳|監修|原作|イラスト|漫画)[\)\）]|"
    r"[・\s]+(?:編|著|訳|監修)$|"
    r"(?<=編集部)編$|"
    r"(?<=[゠-ヿ])(?:著|訳|編)$)"
)
BOOK_RAW_FILE_CH_RE = re.compile(
    r"^(?:text\d+|part\d+|item\d+|sec\d+|p-\d+|ch\d+|c\d+|section\d+|page\d+)$|\.x?html$",
    re.IGNORECASE,
)
_BOOK_BRACKET = r"[\(\（\[\［\【\〔][^\(\（\[\［\【\〔\)\）\]\］\】\〕]*[\)\）\]\］\】\〕]"


def _angle_tag(m, whole):
    inner = m.group(1).strip()
    if BOOK_ANGLE_PUB_RE.search(inner):
        return ""
    if not m.group(0).lstrip().startswith("<"):
        return m.group(0)
    rest = BOOK_ANGLE_JUNK_RE.sub("", whole[:m.start()] + whole[m.end():])
    key = re.sub(r"[\s「」『』]|シリーズ$", "", inner)
    if key and key in re.sub(r"\s", "", rest):
        return ""
    return m.group(0)


_NUMERIC_REF_RE = re.compile(r"&#(?:(\d{1,7})|[xX]([0-9a-fA-F]{1,6}));")


def unescape_numeric_refs(s: str) -> str:
    def _ch(m):
        n = int(m.group(1)) if m.group(1) else int(m.group(2), 16)
        if n > 0x10FFFF or 0xD800 <= n <= 0xDFFF or n < 0x20:
            return m.group(0)
        return " " if n == 0xA0 else chr(n)
    return _NUMERIC_REF_RE.sub(_ch, s) if s and "&#" in s else s


def clean_book_title(title: str) -> str:
    if not title:
        return ""
    t = BOOK_INVISIBLE_RE.sub("", unescape_numeric_refs(title)).strip()
    whole = re.fullmatch(r"[\[［]([^\[\]［］]+)[\]］]", t)
    if whole:
        t = whole.group(1).strip()
    for sp in BOOK_SERIES_PREFIXES:
        t = re.sub(sp, "", t, flags=re.IGNORECASE)
    t_vol = BOOK_BRACKET_VOL_RE.sub(
        lambda m: " " + m.group(1) + (" " if re.match(r"\w", m.string[m.end():m.end() + 1]) else ""), t)

    protected = {}

    def _protect(m):
        whole = m.group(0)
        after = t_vol[m.end():]
        if (m.start() > 0 and after and re.match(r"^[のにをがはとでやもへ歳才代]", after)
                and not BOOK_PUB_KEYWORDS_RE.search(whole[1:-1].strip())):
            key = f"__PROT_BRACKET_{len(protected)}__"
            protected[key] = whole
            return key
        return whole

    t = re.sub(_BOOK_BRACKET, _protect, t_vol)
    for _ in range(3):
        t_next = re.sub(_BOOK_BRACKET, "", t)
        if t_next == t:
            break
        t = t_next
    for k, v in protected.items():
        t = t.replace(k, v)

    t = re.sub(r"\s*ビギナーズ・クラシックス\s*日本の古典.*$", "", t)
    t = re.sub(r"\s*古典現代語訳叢書.*$", "", t)
    t = re.sub(r"^\d+\s*新・古文入門", "新・古文入門", t)
    t = BOOK_ANGLE_JUNK_RE.sub(lambda m: _angle_tag(m, t), t)
    t = t.replace("_", " ")
    t = BOOK_TRAILING_IMPRINT_RE.sub("", t)
    t = BOOK_DANGLING_EDGE_RE.sub("", t)
    t = t.replace("/", "／")
    t = re.sub(r"[ \t　]+", " ", t).strip()
    return normalize_cjk_spacing(t)


def _balanced(x):
    return all(
        sum(x.count(o) for o in op) == sum(x.count(c) for c in cl)
        for op, cl in (("(（", ")）"), ("[［【〔", "]］】〕"), ("〈《<", "〉》>"))
    )


def book_title_and_author(epub_path, opf_title, opf_author):
    fname = os.path.basename(epub_path)
    fname_clean = fname[:-5] if fname.lower().endswith(".epub") else fname

    file_author = file_title = ""
    m_bracket = re.match(r"^\[(.*?)\]\s*(.*)$", fname_clean)
    m_dash = re.match(r"^(.*?)\s*-\s*(.*)$", fname_clean)
    if m_bracket and not m_bracket.group(2).strip():
        file_title = m_bracket.group(1).strip()
    elif m_bracket:
        file_author = m_bracket.group(1).strip()
        file_title = m_bracket.group(2).strip().lstrip("_")
    elif m_dash and _balanced(m_dash.group(1)):
        file_author = m_dash.group(1).strip()
        file_title = m_dash.group(2).strip()
        if any(BOOK_PUB_KEYWORDS_RE.search(b) for b in re.findall(_BOOK_BRACKET, file_author)):
            file_author, file_title = file_title, file_author
    else:
        file_title = fname_clean

    author = BOOK_INVISIBLE_RE.sub("", unescape_numeric_refs(opf_author)).strip() if opf_author else ""
    if author in BOOK_UPLOADER_PLACEHOLDERS:
        if file_author and not BOOK_PROMO_BRACKET_RE.search(file_author):
            author = file_author.replace("_", " ")
        elif author.lower() == "unknown":
            author = ""
    elif not author and file_author and not BOOK_PROMO_BRACKET_RE.search(file_author):
        author = file_author
    if author:
        author = BOOK_AUTHOR_ROLE_RE.sub("", author).strip() or author
        author = re.sub(r"\s*([／、])\s*", r"\1", author)

    opf_ok = bool(opf_title and not re.search(
        r"^\d{4,}_|申請データ|draft|titlepage|^[\[［]?(?:main )?title here[\]］]?$|\*{3,}", opf_title, re.IGNORECASE)
        and clean_book_title(opf_title))
    raw = opf_title if opf_ok else file_title
    title = clean_book_title(raw)
    if (not opf_ok and author and title
            and re.sub(r"\s", "", clean_book_title(author)) == re.sub(r"\s", "", title)):
        author = ""
    return normalize_cjk_spacing(author), title


SPACED_RUBY_PREV_RE = re.compile(rf"([{KANJI_CHARS}]+)[ 　]$")
_RUBY_SEP = "・･ 　"


def ruby_reading(m) -> str:
    return re.sub(r'[ 　]', '', m.group(3))


_RUBY_READS_RE = re.compile(KANA_RE)


def ruby_reads(furi) -> bool:
    return _RUBY_READS_RE.fullmatch(furi or '') is not None


# A sic mark over a word (ママ, マヽ: 原文のまま) is no reading of it, unless the word holds 母 or 媽,
# which ママ reads
SIC_RUBY = frozenset(('ママ', 'マヽ'))


def sic_ruby(base, reading) -> bool:
    return reading in SIC_RUBY and not any(c in (base or '') for c in '母媽')


def work_folder(file: str) -> str:
    return name_key(file).split('/', 1)[0]


_KANJI_CHAR_RE = re.compile(rf"[{KANJI_CHARS}]")


def lexicon_entries(media: str, line: str):
    spans, text, last, pos = [], [], 0, 0
    for m in ruby_re_for(media).finditer(line):
        gap = line[last:m.start()].replace('｜', '')
        base = m.group(1) or m.group(2)
        spans.append((pos + len(gap), base, ruby_reading(m)))
        text += (gap, base)
        pos += len(gap) + len(base)
        last = m.end()
    text.append(line[last:].replace('｜', ''))
    text = ''.join(text)
    for s, base, r in spans:
        e = s + len(base)
        glued = (s > 0 and _KANJI_CHAR_RE.match(text[s - 1])) or (e < len(text) and _KANJI_CHAR_RE.match(text[e]))
        yield base, r, not glued


def build_ruby_lexicon(rows):
    by_work, corpus, alone = {}, {}, {}
    for work, line in rows:
        for base, r, single in lexicon_entries(work[0], line):
            by_work.setdefault((work, base), set()).add(r)
            corpus.setdefault(base, set()).add(r)
            if single:
                alone.setdefault((work, base), set()).add(r)
    return by_work, corpus, alone


RUBY_LEXICON_VERSION = "3"
RUBY_LEXICON_SCHEMA = (
    "CREATE TABLE ruby_lexicon (source_id INTEGER NOT NULL, folder TEXT NOT NULL, base TEXT NOT NULL, "
    "reading TEXT NOT NULL, alone INTEGER NOT NULL, "
    "PRIMARY KEY (base, folder, reading, source_id, alone)) WITHOUT ROWID",
    "CREATE INDEX ruby_lexicon_source ON ruby_lexicon(source_id)",
)


def has_ruby_lexicon(conn) -> bool:
    try:
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'ruby_lexicon'").fetchone() is None:
            return False
        row = conn.execute("SELECT v FROM meta WHERE k = 'ruby_lexicon_version'").fetchone()
        return row is not None and row[0] == RUBY_LEXICON_VERSION
    except sqlite3.Error:
        return False


def lexicon_rows(media, rows):
    out = set()
    for sid, f, line in rows:
        if '(' in line:
            folder = work_folder(f)
            for base, r, alone in lexicon_entries(media, line):
                out.add((sid, folder, base, r, int(alone)))
    return out


def write_ruby_lexicon(conn, media, rows):
    def stream():
        for sid, f, line in rows:
            if '(' in line:
                folder = work_folder(f)
                for base, reading, alone in lexicon_entries(media, line):
                    yield sid, folder, base, reading, int(alone)
    conn.executemany("INSERT OR IGNORE INTO ruby_lexicon VALUES (?, ?, ?, ?, ?)", stream())


def drop_ruby_lexicon(conn, source_ids):
    conn.executemany("DELETE FROM ruby_lexicon WHERE source_id = ?", [(s,) for s in source_ids])


MEDIA_TABLES = dict(_MEDIA_TABLE)
# The tables of its own a medium builds once, as "module:function" returning those an index lacks
MISSING_TABLES_HOOK = _widen({m: None for m in MEDIA_NAMES}, "missing_tables")


def read_only_uri(path) -> str:
    name = str(path).replace("%", "%25").replace("?", "%3f").replace("#", "%23")
    return f"file:{name}?mode=ro"


def missing_tables(conn, media, strict=False) -> list:
    if conn is None:
        return []
    table = MEDIA_TABLES[media]
    try:
        if conn.execute("SELECT 1 FROM sqlite_master WHERE name = ?", (table,)).fetchone() is None:
            return []
        out = []
        if media == "subs":
            from aobana.indexing.source_ranges import ready
            if not ready(conn):
                out.append("source_ranges")
        if media == "epub" and not has_chapters(conn):
            out.append("chapters")
        if not has_line_lengths(conn):
            out.append("line_lengths")
        if not has_ruby_lexicon(conn):
            out.append("ruby_lexicon")
        from aobana.indexing import kanji_table
        if kanji_table.supported() and not kanji_table.ready(conn, table):
            out.append("kanji")
        from aobana.indexing import line_repeats
        if not line_repeats.ready(conn, media):
            out.append("repeats")
        # A medium's own tables, where it names a module:function that lists those it lacks
        hook = MISSING_TABLES_HOOK.get(media)
        if hook:
            import importlib
            module, _, name = hook.partition(":")
            out += getattr(importlib.import_module(module), name)(conn)
        return out
    except sqlite3.Error:
        if strict:
            raise
        return []


def ruby_lexicon_drift(conn, table, media):
    have = set(conn.execute("SELECT source_id, folder, base, reading, alone FROM ruby_lexicon"))
    want = lexicon_rows(media, conn.execute(
        f"SELECT source_id, file, line FROM {table} WHERE instr(line, ?) > 0", ('(',)))
    return len(want - have), len(have - want)


def _table_ranges(top, workers):
    if not top:
        return []
    chunk = min(LENGTHS_CHUNK_ROWS, max(10_000, (top + max(1, workers) - 1) // max(1, workers)))
    return [(lo, min(top, lo + chunk - 1)) for lo in range(1, top + 1, chunk)]


def _ruby_chunk(job):
    db_path, table, media, lo, hi, out_path = job
    src = sqlite3.connect(read_only_uri(db_path), uri=True)
    out = sqlite3.connect(out_path)
    try:
        out.execute("CREATE TABLE r (source_id INTEGER, folder TEXT, base TEXT, reading TEXT, alone INTEGER, "
                    "PRIMARY KEY (source_id, folder, base, reading, alone)) WITHOUT ROWID")
        batch = set()
        for sid, file, line in src.execute(
                f"SELECT source_id, file, line FROM {table} WHERE rowid BETWEEN ? AND ? "
                "AND instr(line, ?) > 0", (lo, hi, '(')):
            folder = work_folder(file)
            for base, reading, alone in lexicon_entries(media, line):
                batch.add((sid, folder, base, reading, int(alone)))
            if len(batch) >= 1000:
                out.executemany("INSERT OR IGNORE INTO r VALUES (?, ?, ?, ?, ?)", batch)
                batch.clear()
        if batch:
            out.executemany("INSERT OR IGNORE INTO r VALUES (?, ?, ?, ?, ?)", batch)
        out.commit()
    finally:
        out.close()
        src.close()
    return out_path


def _companion_spool_dir(db_path):
    from aobana import paths
    directory = os.environ.get('AOBANA_SPOOL_DIR') or os.path.dirname(paths.companion('.index-runs', db_path))
    paths.make_dirs(directory)
    return directory


def ensure_ruby_lexicon(conn, table, media, workers=1) -> bool:
    conn.execute("CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT NOT NULL)")
    conn.commit()
    if has_ruby_lexicon(conn):
        return False
    top = conn.execute(f"SELECT rowid FROM {table} ORDER BY rowid DESC LIMIT 1").fetchone()
    db_path = next((row[2] for row in conn.execute("PRAGMA database_list") if row[1] == "main"), "")
    ranges = _table_ranges(top[0], workers) if top else []
    parallel = bool(db_path and len(ranges) > 1 and workers > 1)
    work = None
    parts = []
    try:
        if parallel:
            work = tempfile.mkdtemp(prefix=f".ruby_lexicon-{table}-",
                                    dir=_companion_spool_dir(db_path))
            jobs = [(db_path, table, media, lo, hi, os.path.join(work, f"{i:06d}.db"))
                    for i, (lo, hi) in enumerate(ranges)]
            actual = min(workers, len(jobs))
            say(f"LEXICON Workers: {actual}")
            running = parallel_map(_ruby_chunk, jobs, actual, ordered=False, stop=stop_requested)
            span, done = {job[5]: job[4] - job[3] + 1 for job in jobs}, 0
            try:
                for i, part in enumerate(running, 1):
                    parts.append(part)
                    if stop_requested():
                        return False
                    done += span[part]
                    emit("phase", f"LEXICON {i}/{len(jobs)}", phase="lexicon", done=done, total=top[0])
            finally:
                running.close()
        if stop_requested():
            return False
        try:
            conn.execute("BEGIN")
            conn.execute("DROP TABLE IF EXISTS ruby_lexicon")
            for sql in RUBY_LEXICON_SCHEMA:
                conn.execute(sql)
            if parallel:
                for part in parts:
                    if stop_requested():
                        raise InterruptedError
                    src = sqlite3.connect(part)
                    try:
                        conn.executemany("INSERT OR IGNORE INTO ruby_lexicon VALUES (?, ?, ?, ?, ?)",
                                         src.execute("SELECT source_id, folder, base, reading, alone FROM r"))
                    finally:
                        src.close()
            else:
                rows = conn.execute(f"SELECT source_id, file, line FROM {table} WHERE instr(line, ?) > 0", ('(',))
                write_ruby_lexicon(conn, media, rows)
            if stop_requested():
                raise InterruptedError
            conn.execute("INSERT OR REPLACE INTO meta (k, v) VALUES ('ruby_lexicon_version', ?)",
                         (RUBY_LEXICON_VERSION,))
            conn.commit()
            return True
        except InterruptedError:
            conn.rollback()
            return False
        except Exception:
            conn.rollback()
            raise
    finally:
        if work:
            shutil.rmtree(work, ignore_errors=True)


def split_spaced_ruby(prev: str, base: str, reading: str, evidence):
    whole = katakana_to_hiragana(reading)
    base_readings, best = None, None
    for r_prev, rank in evidence(prev):
        head = katakana_to_hiragana(r_prev)
        if len(head) < 2 or len(whole) <= len(head) or not whole.startswith(head):
            continue
        r_base = reading[len(head):].lstrip(_RUBY_SEP)
        if not r_base:
            continue
        if base_readings is None:
            base_readings = {katakana_to_hiragana(r) for r, _ in evidence(base)}
        proven = katakana_to_hiragana(r_base) in base_readings
        if len(prev) < 2 and not proven:
            continue
        key = (proven, -rank, len(head))
        if best is None or key > best[0]:
            best = (key, reading[:len(head)], r_base)
    return (best[1], best[2]) if best else None


def spaced_ruby_tail(prev: str, r_prev: str, evidence) -> int:
    whole = katakana_to_hiragana(r_prev)
    if any(rank == 2 and katakana_to_hiragana(r) == whole for r, rank in evidence(prev)):
        return 0
    for i in range(1, len(prev)):
        if any(katakana_to_hiragana(r) == whole for r, _ in evidence(prev[i:])):
            return i
    return 0


RUBY_TABLES = {
    "ruby_decisions": ("prev", "base", "reading", "decision"),
    "gloss_names": ("prev", "base", "reading", "decision"),
    "ruby_dict_merge": ("base", "reading"),
    "ruby_whole": ("base", "reading"),
    "ruby_trim": ("base", "reading", "cut"),
    "gloss_ruby": ("base", "reading"),
    "unclosed_ruby": ("tag", "base", "reading"),
    "ass_pairs": ("base", "reading"),
    "rb_readings": ("base", "tail", "reading"),
    "ruby_kana_base": ("base", "reading"),
    "manga_word_readings": ("word", "reading", "families", "trusted"),
    "manga_fused_dictionary": ("kana", "kanji", "okuri", "reading"),
    "manga_fused_reviewed": ("kana", "kanji", "base", "reading"),
    "manga_fused_exceptions": ("kana", "kanji"),
    "jukujikun": ("base", "reading"),
    "reading_splits": ("base", "reading", "cut"),
    "katakana": ("form",),
    "sounds": ("form",),
    "read_after": ("before", "verb", "guessed", "said", "word"),
    "two_readings": ("word", "guessed", "also", "stands", "not_in", "near"),
    "word_readings": ("words", "guessed", "said"),
}


@functools.lru_cache(maxsize=4)
def _ruby_tables(path) -> dict:
    out = {}
    if not os.path.exists(path):
        return out
    with open(path, encoding="utf-8") as f:
        for n, row in enumerate(f, 1):
            if row.strip():
                name, *cols = row.rstrip("\n").split("\t")
                out.setdefault(name, []).append((n, cols))
    for name, rows in out.items():
        n, header = rows[0]
        if tuple(header) != RUBY_TABLES.get(name):
            raise ValueError(f"{path}:{n}: table {name!r} has header {header}, want {RUBY_TABLES.get(name)}")
    return out


def ruby_table(path, name) -> list:
    return _ruby_tables(path).get(name, [])[1:]


def load_ruby_decisions(path, table) -> dict:
    out = {}
    for n, (prev, base, reading, decision) in ruby_table(path, table):
        if decision == "B":
            out[(prev, base, reading)] = None
            continue
        r_prev, sep, r_base = decision.partition("|")
        if (not sep or not r_prev or not r_base or not reading.startswith(r_prev)
                or reading[len(r_prev):].lstrip(_RUBY_SEP) != r_base):
            raise ValueError(f"{path}:{n}: {decision!r} does not split {reading!r}")
        out[(prev, base, reading)] = (r_prev, r_base)
    return out


def ruby_merge_key(furi: str) -> str:
    return katakana_to_hiragana("".join(c for c in furi if c not in _RUBY_SEP))


def load_ruby_merges(path, table) -> frozenset:
    return frozenset((base, ruby_merge_key(reading)) for _, (base, reading) in ruby_table(path, table))


@functools.lru_cache(maxsize=2)
def load_kanji_readings(path=None) -> dict:
    from aobana import paths
    path = path or paths.KANJI_READINGS_PATH
    out = {}
    if not os.path.exists(path):
        return out
    with open(path, encoding="utf-8") as f:
        header = f.readline().rstrip("\n").split("\t")
        if header != ["kanji", "reading", "families"]:
            raise ValueError(f"{path}:1: header {header}, want ['kanji', 'reading', 'families']")
        for line in f:
            if line.strip():
                kanji, reading, families = line.rstrip("\n").split("\t")
                out.setdefault(kanji, {})[reading] = int(families)
    return out


def load_ruby_trims(path, table="ruby_trim") -> dict:
    out = {}
    for n, (base, reading, cut) in ruby_table(path, table):
        cut = int(cut)
        if not 0 <= cut < len(base):
            raise ValueError(f"{path}:{n}: cut {cut} leaves nothing of {base!r} under the ruby")
        out[(base, ruby_merge_key(reading))] = cut
    return out


@functools.lru_cache(maxsize=4096)
def _under(folder: str, root: str) -> str:
    return os.path.relpath(os.path.join(folder, "x"), root)[:-1]


def fast_relpath(path: str, root: str) -> str:
    folder, name = os.path.split(path)
    # Windows drops a dot or a space a name ends with; "" and "..": not a file of `folder`
    if name and name[-1] not in ". " and os.path.isabs(folder) and os.path.isabs(root):
        under = _under(folder, root)
        if not under.startswith(".."):
            return under + name
    return os.path.relpath(path, root)


def norm_relpath(path: str, root: str) -> str:
    return unicodedata.normalize("NFC", fast_relpath(path, root))


def name_key(name: str) -> str:
    return name.replace("\\", "/")


def clean_sub_stem(filename: str) -> str:
    if filename.lower().endswith(('.srt', '.ass', '.ssa')):
        filename = filename[:-4]
    filename = re.sub(r'\.(?:ja|jp|jpn|ja-en|ja-jp|jpn-en|jp-en)$', '', filename, flags=re.IGNORECASE)
    filename = re.sub(r'\s*\[[0-9A-Fa-f]{8}\]', '', filename)
    stripped = re.sub(r'^\s*\[[^\]]*\]\s*', '', filename)
    if stripped and not stripped.startswith('['):
        filename = stripped
    return filename


def is_appledouble_name(fname: str) -> bool:
    return fname.startswith('._')


MEDIA_EXTS = _widen({"subs": (".srt", ".ass", ".ssa"), "epub": (".epub",), "manga": (".mokuro",),
                     "custom": (".txt", ".md"), "audio": (".srt",)}, "exts")
# The folders a media's walk does not enter, by name: none but where a medium names its own.
WALK_SKIP_DIRS = _widen({m: () for m in MEDIA_NAMES}, "skip_dirs")
# An audiobook's audio beside its subtitle is its own file, not a stray one.
AUDIO_FILE_EXTS = (".m4b", ".m4a", ".mp3", ".aac", ".ogg", ".opus", ".flac", ".wav")


def media_file(fname: str, media: str) -> bool:
    return fname.lower().endswith(MEDIA_EXTS[media]) and not is_appledouble_name(fname)


def _walk_key(name: str):
    return unicodedata.normalize("NFC", name_key(name)), name


def media_walk(root: str, media: str, errors=None, unnamed=None):
    for dirpath, dirnames, filenames in os.walk(root, onerror=errors.append if errors is not None else None):
        dirnames[:] = [d for d in dirnames if d not in WALK_SKIP_DIRS[media]]
        dirnames.sort(key=_walk_key)
        filenames.sort(key=_walk_key)
        for name in [d for d in dirnames if name_not_utf8(d)]:
            dirnames.remove(name)
            inside = os.path.join(dirpath, name)
            if unnamed is not None and any(media_file(f, media) for _, _, files in os.walk(inside) for f in files):
                unnamed.append(inside)
        kept, other = [], 0
        for f in filenames:
            if name_not_utf8(f):
                if unnamed is not None and media_file(f, media):
                    unnamed.append(os.path.join(dirpath, f))
                continue
            if media_file(f, media):
                kept.append(f)
            elif not f.startswith('.') and not (media == 'audio' and f.lower().endswith(AUDIO_FILE_EXTS)):
                other += 1
        yield dirpath, kept, other


def name_not_utf8(name: str) -> bool:
    try:
        name.encode('utf-8')
    except UnicodeEncodeError:
        return True
    return False


def printable_name(path: str, root: str = '') -> str:
    name = os.path.relpath(path, root) if root else path
    return os.fsencode(name).decode('utf-8', 'backslashreplace')


NAME_NOT_UTF8 = "the name is not UTF-8; rename it to index it"


def _root_holding(whole, tops):
    for root in tops:
        try:
            if os.path.commonpath([whole, root]) == root:
                return root
        except ValueError:
            continue
    return None


def report_unnamed(unnamed, roots):
    from aobana import paths
    tops = [os.path.abspath(r) for r in paths.root_list(roots)]
    for path in unnamed:
        whole = os.path.abspath(path)
        root = _root_holding(whole, tops) or ''
        name = printable_name(whole, root)
        emit("failed", f"FAILED {name}: {NAME_NOT_UTF8}", file=name, error=NAME_NOT_UTF8)


def report_unreadable(errors, roots):
    from aobana import paths
    tops = [os.path.abspath(r) for r in paths.root_list(roots)]
    folders = set()
    for error in errors:
        if not getattr(error, 'filename', None):
            continue
        whole = os.path.abspath(error.filename)
        root = _root_holding(whole, tops)
        if root is None:
            continue
        rel = os.path.relpath(whole, root)
        name = printable_name(whole, root)
        message = f"{type(error).__name__}: {error}"
        emit("failed", f"FAILED {name}: {message}", file=name, error=message)
        # Composed, as the stored names are (norm_relpath): a Mac's folder may be stored decomposed
        folders.add('' if rel == os.curdir else name_key(unicodedata.normalize("NFC", rel)))
    return folders


def skipped_clash(name):
    emit("skipped_clash", f"SKIPPED_CLASH {name}", file=name)


def unread_folder(key, folders):
    return any(not f or key == f or key.startswith(f + '/') for f in folders)


def media_walk_roots(roots, media, duplicates=None, deduplicate=True, errors=None, unnamed=None):
    from aobana import paths
    seen = {}
    for index, root in enumerate(paths.root_list(roots)):
        for directory, kept, other in media_walk(root, media, errors, unnamed):
            winners = []
            for filename in kept:
                path = os.path.join(directory, filename)
                relative = norm_relpath(path, root)
                key = name_key(sub_relpath(path, root) if media == 'subs' else relative)
                if key in seen and seen[key][0] != index:
                    if duplicates is not None:
                        duplicates.append(dict(name=sub_relpath(path, root) if media == 'subs' else relative,
                                               path=os.path.relpath(path, root), root=root,
                                               first_root=seen[key][1], reason='duplicate_path'))
                    if deduplicate:
                        continue
                else:
                    seen[key] = (index, root)
                winners.append(filename)
            yield root, directory, winners, other


def sub_relpath(path: str, root: str) -> str:
    rel = norm_relpath(path, root)
    if os.sep in rel or (os.altsep and os.altsep in rel):
        return rel
    show = clean_sub_stem(rel).strip(' ._') or rel
    return os.path.join(show, rel)


FILTER_COLUMNS = ("media", "name", "reason", "keep", "date", "origin", "size", "mtime", "evidence", "reviewed")


_FILTER_CACHE = {}

def filtered_rows(path: str) -> list:
    try:
        st = os.stat(path)
        identity = (os.path.abspath(path), st.st_mtime_ns, st.st_size, st.st_ino)
    except FileNotFoundError:
        return []
    # Any other stat error raises, as the read does: a save writes back what it read, so [] would wipe it
    rows = _FILTER_CACHE.get(identity)
    if rows is None:
        rows = _read_filtered_rows(path)
        _FILTER_CACHE.clear()
        _FILTER_CACHE[identity] = rows
    return [dict(r) for r in rows]

def _read_filtered_rows(path: str) -> list:
    from aobana import paths
    text = paths.read_text(path)
    rows = []
    for line in (text or "").split("\n"):
        parts = line.rstrip("\r").split("\t")
        if len(parts) < 2 or not parts[1] or parts[0] == "media":
            continue
        parts += [""] * (len(FILTER_COLUMNS) - len(parts))
        rows.append(dict(zip(FILTER_COLUMNS, parts)))
    return rows


def filtered_names(path: str, media: str) -> set:
    return {name_key(r["name"]) for r in filtered_rows(path) if r["media"] == media}


JSONL_FLAG = "--jsonl"
_JSONL_ENV = "AOBANA_JSONL"
_PROGRESS = os.environ.get("AOBANA_PROGRESS") == "1"
_OUTPUT_READY = False


def start_output():
    if JSONL_FLAG in sys.argv:
        os.environ[_JSONL_ENV] = "1"
    else:
        os.environ.pop(_JSONL_ENV, None)
    _ready_output()


def _ready_output():
    global _OUTPUT_READY
    _OUTPUT_READY = True
    try:
        sys.stdout.reconfigure(encoding="utf-8" if os.environ.get(_JSONL_ENV) == "1" else None,
                               errors="replace")
    except (AttributeError, ValueError):
        pass


def emit(kind: str, text: str, quiet: bool = False, **fields):
    if not _OUTPUT_READY:
        _ready_output()
    if kind in ('phase', 'summary'):
        from aobana.indexing import run_control
        if run_control.CURRENT and kind == 'summary':
            run_control.CURRENT.summarized = True
            run_control.CURRENT.end_heartbeat()
        elif run_control.CURRENT:
            run_control.CURRENT.publish(phase=fields.get('phase', ''),
                phase_done=fields.get('done',0), phase_total=fields.get('total',0))
    if os.environ.get(_JSONL_ENV) == "1":
        _write_line(json.dumps({"type": kind, "text": text, **fields}, ensure_ascii=False))
    elif not quiet or _PROGRESS:
        _write_line(text)


_WRITE_LOCK = threading.Lock()


def _write_line(line: str):
    out = sys.stdout
    if out is None:
        return
    with _WRITE_LOCK:
        out.write(line + "\n")
        out.flush()


def say(text: str):
    emit("log", text)


REMOVAL_HOLD_SHARE = 0.5
ALLOW_REMOVAL_FLAG = "--allow-removal"


def removal_allowed(argv):
    for arg in argv:
        if arg == ALLOW_REMOVAL_FLAG:
            return True
        if arg.startswith(ALLOW_REMOVAL_FLAG + "="):
            try:
                return int(arg.split("=", 1)[1])
            except ValueError:
                return False
    return False


def moved_copies(conn, gone, current, before) -> set:
    # A name indexed before this run is not a move: two files with the same bytes (one episode in
    # two folders) would let a drive that dropped out lose its rows without the hold
    gone = set(gone)
    if not gone:
        return set()
    on_disk, gone_hash = set(), {}
    for relpath, digest in conn.execute("SELECT relpath, file_hash FROM sources"):
        if not digest:
            continue
        key = name_key(relpath)
        if key in gone:
            gone_hash[key] = digest
        elif key in current and key not in before:
            on_disk.add(digest)
    return {key for key, digest in gone_hash.items() if digest in on_disk}


def held_removals(indexed: int, gone, filtered, allow: bool, moved=(), tell=True):
    gone = list(gone)
    missing = [r for r in gone if r not in filtered and r not in moved]
    # `allow` a count (removal_allowed): only the list the card showed is removed
    changed = not isinstance(allow, bool) and len(missing) != allow
    if changed:
        allow = False
    if allow or not missing or len(missing) <= indexed * REMOVAL_HOLD_SHARE:
        return gone, []
    if tell:
        emit("removal_held", f"REMOVAL_HELD {len(missing)}/{indexed}", gone=len(missing), indexed=indexed,
             changed=bool(changed))
    return [r for r in gone if r in filtered or r in moved], missing


def refresh_auto_filtered(path: str, media: str, disk: dict) -> list:
    disk = {name_key(n): p for n, p in disk.items()}
    with filter_list_lease(path):
        rows = filtered_rows(path)
        kept = []
        for row in rows:
            if row["media"] != media or row.get("origin") != "auto":
                kept.append(row)
                continue
            file_path = disk.get(name_key(row["name"]))
            try:
                st = os.stat(file_path) if file_path else None
            except OSError:
                st = None
            if (st is not None and str(st.st_size) == row.get("size")
                    and str(st.st_mtime_ns) == row.get("mtime")):
                kept.append(row)
        if len(kept) != len(rows):
            write_filtered_rows(path, kept)
    return kept


def filter_list_lease(path: str):
    import time
    from aobana.indexing.run_control import WriterLease, writer_active
    for _ in range(120):
        if not writer_active(path):
            break
        time.sleep(0.5)
    return WriterLease(path)


FILTER_BAD_CHARS = (chr(9), chr(10), chr(13))


def filter_row_allowed(row: dict) -> bool:
    return all(not any(c in str(row.get(col, "")) for c in FILTER_BAD_CHARS) for col in FILTER_COLUMNS)


def validate_filtered_rows(rows: list):
    for r in rows:
        if not filter_row_allowed(r):
            raise ValueError("bad_filter_name")


def write_filtered_rows(path: str, rows: list):
    from aobana import paths
    validate_filtered_rows(rows)
    paths.make_dirs(os.path.dirname(os.path.abspath(path)))
    tmp = f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"
    try:
        with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
            fh.write("\t".join(FILTER_COLUMNS) + "\n")
            for r in rows:
                fh.write("\t".join(str(r.get(c, "")) for c in FILTER_COLUMNS) + "\n")
            # On disk before the replace: a list a power cut zeroed would let every file kept out back in
            fh.flush()
            os.fsync(fh.fileno())
    except BaseException:
        paths._remove_quietly(tmp)
        raise
    paths.replace_file(tmp, path)


def append_filtered_rows(path: str, new_rows: list) -> int:
    if not new_rows:
        return 0
    with filter_list_lease(path):
        rows = filtered_rows(path)
        have = {(r["media"], name_key(r["name"])) for r in rows}
        added = 0
        for r in new_rows:
            if not filter_row_allowed(r):
                say(f"FILTER_REFUSED {r.get('name', '')!r}: tab or line break in name")
                continue
            key = (r.get("media", ""), name_key(r.get("name", "")))
            if key[0] and key[1] and key not in have:
                rows.append(r)
                have.add(key)
                added += 1
        if added:
            write_filtered_rows(path, rows)
    return added


_KANA = re.compile(r"[ぁ-ゖァ-ヺー]")
_CJK = re.compile(r"[一-鿿]")
_LATIN_WORD = re.compile(r"[A-Za-z]{2,}")
CHINESE_RE = re.compile(r"[们們这说說么麼吗嗎沒谁给哪呢吧啊你妳]")
_CHUNK_SPLIT = re.compile(r"([\s　]+)")


def simplified(text: str) -> int:
    n = 0
    for ch in _CJK.findall(text):
        try:
            ch.encode("cp932")
            continue
        except UnicodeEncodeError:
            pass
        try:
            ch.encode("gb2312")
        except UnicodeEncodeError:
            continue
        try:
            ch.encode("big5")
        except UnicodeEncodeError:
            n += 1
    return n


_SPEAKER_TAG = re.compile(r"[（(][^）)]*[）)]")


def is_chinese_text(text: str) -> bool:
    text = text.strip()
    if not text or _KANA.search(text):
        return False
    text = _SPEAKER_TAG.sub("", text).strip() or text
    if CHINESE_RE.search(text):
        return True
    return bool(simplified(text)) and len(_CJK.findall(text)) >= 3


_chinese_chunk = is_chinese_text


def line_kind(line: str) -> str:
    if _KANA.search(line):
        return "mix" if any(_chinese_chunk(c) for c in re.split(r"[\s　]+", line)) else "ja"
    if len(_CJK.findall(line)) >= 5 and (CHINESE_RE.search(line) or simplified(line)):
        return "zh"
    if not _CJK.search(line) and len(_LATIN_WORD.findall(line)) >= 3:
        return "en"
    return "other"


def strip_chinese_chunks(line: str):
    if not _KANA.search(line):
        return line, []
    parts = _CHUNK_SPLIT.split(line)
    removed = [p for p in parts[::2] if _chinese_chunk(p)]
    if not removed:
        return line, []
    out = []
    for i in range(0, len(parts), 2):
        chunk = parts[i]
        if not chunk or _chinese_chunk(chunk):
            continue
        if out:
            out.append(parts[i - 1])
        out.append(chunk)
    return "".join(out), removed


def system_dic_path() -> str:
    try:
        import sudachidict_core
        return os.path.join(
            os.path.dirname(sudachidict_core.__file__), "resources", "system.dic")
    except Exception:
        return ""


def file_sha256(path, stop=None) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            if stop:
                stop()
            h.update(chunk)
    return h.hexdigest()


def _sha256_file(path: str) -> str:
    return file_sha256(path)


def tokenizer_identity(recorded=None) -> dict:
    import importlib.metadata as md

    ident = {}
    for key, dist in (("sudachidict_version", "SudachiDict-core"),
                      ("sudachipy_version", "SudachiPy")):
        try:
            ident[key] = md.version(dist)
        except Exception:
            ident[key] = "unknown"

    requires = ""
    try:
        for r in (md.metadata("SudachiDict-core").get_all("Requires-Dist") or []):
            if "sudachipy" in r.lower():
                requires = r
                break
    except Exception:
        pass
    ident["sudachidict_requires"] = requires
    ident["dictionary_format"] = "v1" if ">=0.7" in requires.replace(" ", "") else "v0"

    path = system_dic_path()
    try:
        st = os.stat(path)
        size, mtime = str(st.st_size), str(st.st_mtime_ns)
        recorded = recorded or {}
        same = (recorded.get("system_dic_bytes") == size and recorded.get("system_dic_mtime_ns") == mtime
                and recorded.get("system_dic_sha256", "unknown") != "unknown")
        ident["system_dic_sha256"] = recorded["system_dic_sha256"] if same else _sha256_file(path)
        ident["system_dic_bytes"] = size
        ident["system_dic_mtime_ns"] = mtime
    except Exception:
        ident["system_dic_sha256"] = "unknown"
        ident["system_dic_bytes"] = "unknown"
    return ident


INDEX_FORMAT = _widen({"subs": 6, "epub": 9, "manga": 2, "custom": 7, "audio": 2}, "index_format")
# A scope is the file types a raise touches, or a test of a file's path.
# Subtitles 6 touches no file by its path: by its lines (speaker_marks.marks_outdated, which the
# count below and the indexer add)
FORMAT_SCOPE = {("subs", 3): (".ass", ".ssa"), ("subs", 6): lambda relpath: False, ("custom", 5): (".json",)}


def required_format(media, relpath) -> int:
    for n in range(INDEX_FORMAT[media], 1, -1):
        scope = FORMAT_SCOPE.get((media, n))
        if scope is None or (scope(relpath) if callable(scope) else relpath.lower().endswith(scope)):
            return n
    return 1


def is_outdated(media, relpath, index_format) -> bool:
    return index_format < required_format(media, relpath)


def trim_outdated(kind, trimmed, trim) -> bool:
    return kind in ("txt", "md") and (1 if trimmed is None else trimmed) != int(trim)


def ruby_outdated(kind, ruby, on) -> bool:
    return kind in ("txt", "md") and (0 if ruby is None else ruby) != int(on)


def ensure_format_column(conn):
    cols = {r[1] for r in conn.execute("PRAGMA table_info(sources)")}
    if "index_format" not in cols:
        conn.execute("ALTER TABLE sources ADD COLUMN index_format INTEGER NOT NULL DEFAULT 1")


def ensure_stat_columns(conn):
    cols = {r[1] for r in conn.execute("PRAGMA table_info(sources)")}
    for col in ("file_size", "file_mtime_ns"):
        if col not in cols:
            conn.execute(f"ALTER TABLE sources ADD COLUMN {col} INTEGER")


# outdated_sources' answers, per database file as it is on disk (and Custom's two switches): every
# page load asks (the re-index notice), and Custom's count reads each file's row in Python, so
# several loads at once each took as long as all of them together
_OUTDATED = {}
_OUTDATED_LOCK = threading.Lock()


def _file_key(path):
    try:
        st = os.stat(path)
        return st.st_mtime_ns, st.st_size
    except (OSError, ValueError):
        return None


def _rows_key(conn):
    cols = {r[1] for r in conn.execute("PRAGMA table_info(sources)")}
    sums = "".join(f", total({c})" for c in ("index_format", "trimmed", "ruby") if c in cols)
    return tuple(conn.execute(f"SELECT count(*), max(rowid){sums} FROM sources").fetchone())


def outdated_sources(conn, media, strict=False) -> int:
    if conn is None:
        return 0
    try:
        path = next((r[2] for r in conn.execute("PRAGMA database_list") if r[1] == "main"), "")
        key = saved = switches = None
        # A writer's own changes not yet committed are not in the file: counted afresh. A reader's
        # BEGIN (the Library's summary) has none, and takes the answer kept
        if path and not (conn.in_transaction and conn.total_changes):
            from aobana import paths
            switches = (paths.custom_trim(), paths.custom_ruby()) if media == "custom" else None
            key = (media, path, _file_key(path), _file_key(path + "-wal"), _rows_key(conn), switches)
        with _OUTDATED_LOCK:
            if key is not None:
                if key in _OUTDATED:
                    return _OUTDATED[key]
                # Only for the answer on disk: every page load asks for the one in memory
                saved = _saved_outdated_key(conn, media, switches)
            count = _read_saved_outdated(media, path, saved)
            if count is None:
                count = _count_outdated(conn, media)
                _save_outdated(media, path, saved, count)
            if key is not None:
                if len(_OUTDATED) > 16:
                    _OUTDATED.clear()
                _OUTDATED[key] = count
        return count
    except Exception:
        # A count that failed is no answer: read as 0, it says nothing is outdated
        if strict:
            raise
        return 0


# outdated_sources' answers kept across a restart: until the first Index library after an
# update, a large subtitle library's count reads every line of the files read before it
OUTDATED_SAVED_FORM = 1


def _rules_key(media):
    scoped = sorted(n for m, n in FORMAT_SCOPE if m == media)
    marks = None
    if media == "subs":
        from aobana.indexing import speaker_marks
        try:
            with open(speaker_marks.__file__, "rb") as fh:
                marks = hashlib.sha256(fh.read()).hexdigest()
        except OSError:
            return None
    return (INDEX_FORMAT[media], scoped, marks)


def _saved_outdated_key(conn, media, switches):
    try:
        rules = _rules_key(media)
        table = MEDIA_TABLES.get(media)
        if rules is None or table is None:
            return None
        last = conn.execute(f"SELECT rowid FROM {table} ORDER BY rowid DESC LIMIT 1").fetchone()
        return repr((OUTDATED_SAVED_FORM, rules, _rows_key(conn), last and last[0], switches))
    except Exception:
        return None


def _outdated_file(path):
    # Beside the database counted, not the configured ones
    from aobana import paths
    return paths.companion("outdated_cache.json", path)


def _read_saved_outdated(media, path, saved):
    if saved is None:
        return None
    try:
        from aobana import paths
        data = json.loads(paths.read_text(_outdated_file(path), encoding="utf-8") or "null")
        entry = data.get(media) if isinstance(data, dict) else None
        if isinstance(entry, dict) and entry.get("db") == os.path.abspath(path) and entry.get("key") == saved \
                and isinstance(entry.get("count"), int):
            return entry["count"]
    except Exception:
        pass
    return None


def _save_outdated(media, path, saved, count):
    if saved is None:
        return
    tmp = None
    try:
        from aobana import paths
        target = _outdated_file(path)
        try:
            data = json.loads(paths.read_text(target, encoding="utf-8") or "null")
        except ValueError:
            data = None
        data = data if isinstance(data, dict) else {}
        data[media] = {"db": os.path.abspath(path), "key": saved, "count": count}
        paths.make_dirs(os.path.dirname(target))
        tmp = f"{target}.{os.getpid()}.{threading.get_ident()}.tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False)
        paths.replace_file(tmp, target)
    except Exception:
        if tmp:
            try:
                os.remove(tmp)
            except Exception:
                pass


def _count_outdated(conn, media):
    cols = {r[1] for r in conn.execute("PRAGMA table_info(sources)")}
    if "index_format" not in cols:
        return conn.execute("SELECT COUNT(*) FROM sources").fetchone()[0]
    if media == "custom" and "kind" in cols:
        from aobana import paths
        trimmed, trim = "trimmed" if "trimmed" in cols else "NULL", paths.custom_trim()
        ruby, on = "ruby" if "ruby" in cols else "NULL", paths.custom_ruby()
        return sum(is_outdated(media, relpath, fmt) or trim_outdated(kind, done, trim) or ruby_outdated(kind, read, on)
                   for relpath, fmt, kind, done, read in conn.execute(
                       f"SELECT relpath, index_format, kind, {trimmed}, {ruby} FROM sources"))
    by_lines = 0
    if media == "subs":
        from aobana.indexing.speaker_marks import marks_outdated
        by_lines = len(marks_outdated(conn))
    return by_lines + sum(is_outdated(media, relpath, fmt) for relpath, fmt in conn.execute(
        "SELECT relpath, index_format FROM sources WHERE index_format < ?", (INDEX_FORMAT[media],)))


def report_outdated(conn, media):
    try:
        count = outdated_sources(conn, media, strict=True)
    except Exception:
        say("OUTDATED unknown")
        return 0
    if count:
        say(f"OUTDATED {count}")
    return count


def compact_index(conn, table):
    from aobana.indexing.run_control import phase
    phase('optimize')
    conn.commit()
    conn.execute(f"INSERT INTO {table}({table}) VALUES('optimize')")
    if conn.execute("SELECT 1 FROM sqlite_master WHERE name = ?", (f"{table}_kanji",)).fetchone():
        conn.execute(f"INSERT INTO {table}_kanji({table}_kanji) VALUES('optimize')")
    conn.commit()
    phase('compact')
    conn.execute("VACUUM")
    say(f"COMPACTED {table}")


CHAPTERS_SCHEMA = (
    "CREATE TABLE chapters (source_id INTEGER NOT NULL, file TEXT NOT NULL, "
    "first_rowid INTEGER NOT NULL, last_rowid INTEGER NOT NULL, lines INTEGER NOT NULL, "
    "folder TEXT, PRIMARY KEY (source_id, file))",
    "CREATE INDEX chapters_file ON chapters(file)",
)


def has_chapters(conn) -> bool:
    try:
        return conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'chapters'").fetchone() is not None
    except sqlite3.Error:
        return False


def has_chapter_folder(conn) -> bool:
    try:
        return any(r[1] == "folder" for r in conn.execute("PRAGMA table_info(chapters)"))
    except sqlite3.Error:
        return False


def ensure_chapter_folder(conn):
    if has_chapters(conn) and not has_chapter_folder(conn):
        conn.execute("ALTER TABLE chapters ADD COLUMN folder TEXT")


def count_rows(conn, table) -> int:
    if table == "subtitles":
        from aobana.indexing.source_ranges import ready
        if ready(conn):
            return conn.execute('SELECT COALESCE(SUM(lines),0) FROM source_ranges').fetchone()[0]
    if table == "epubs" and has_chapters(conn):
        return conn.execute("SELECT COALESCE(SUM(lines), 0) FROM chapters").fetchone()[0]
    try:
        return conn.execute(f"SELECT COUNT(*) FROM {table}_docsize").fetchone()[0]
    except sqlite3.Error:
        return conn.execute(f"SELECT COUNT(rowid) FROM {table}").fetchone()[0]


def chapter_spans(rows):
    spans = {}
    for rowid, sid, f in rows:
        s = spans.get((sid, f))
        if s is None:
            spans[(sid, f)] = [rowid, rowid, 1]
        else:
            s[0], s[1], s[2] = min(s[0], rowid), max(s[1], rowid), s[2] + 1
    return [(sid, f, a, b, n) for (sid, f), (a, b, n) in spans.items()]


def ensure_chapters(conn) -> bool:
    if has_chapters(conn):
        return False
    conn.commit()
    conn.execute("BEGIN")
    for sql in CHAPTERS_SCHEMA:
        conn.execute(sql)
    conn.executemany("INSERT INTO chapters (source_id, file, first_rowid, last_rowid, lines) VALUES (?, ?, ?, ?, ?)",
                     chapter_spans(conn.execute("SELECT rowid, source_id, file FROM epubs")))
    conn.commit()
    return True


SUDACHI_MAX_BYTES = 49149

_SUDACHI_DICTIONARY = []
_SUDACHI_DICTIONARY_LOCK = threading.Lock()


def sudachi_dictionary():
    if not _SUDACHI_DICTIONARY:
        with _SUDACHI_DICTIONARY_LOCK:
            if not _SUDACHI_DICTIONARY:
                from sudachipy import dictionary
                _SUDACHI_DICTIONARY.append(dictionary.Dictionary(dict="core"))
    return _SUDACHI_DICTIONARY[0]


# The Windows IME types ～ (U+FF5E) and the Mac's 〜 (U+301C), and Sudachi reads them apart: 〜 in a
# word is a long vowel (う〜ん ううん, あ〜あ ああ), ～ a mark (う～ん うん, あ～あ あっ ～ あっ). So every
# tokenizer reads ～ as 〜, a line's words and a query's alike. The text is not changed.
TILDE_FOLD = str.maketrans('～', '〜')


class _AsWritten:
    __slots__ = ('_word', '_text')

    def __init__(self, word, text):
        self._word, self._text = word, text

    def surface(self):
        return self._text[self._word.begin():self._word.end()]

    raw_surface = surface

    def __str__(self):
        return self.surface()

    def __len__(self):
        return len(self._word)

    def __getattr__(self, name):
        return getattr(self._word, name)


class SudachiTokenizer:
    __slots__ = ('as_written',)

    def __init__(self, tok):
        self.as_written = tok

    def tokenize(self, text, mode=None):
        if '～' not in text:
            return self.as_written.tokenize(text, mode)
        return [_AsWritten(w, text) for w in self.as_written.tokenize(text.translate(TILDE_FOLD), mode)]


def sudachi_tokenizer():
    return SudachiTokenizer(sudachi_dictionary().create())


def lazy_tokenizer():
    made = []

    def get_tokenizer():
        if not made:
            made.append(sudachi_tokenizer())
        return made[0]
    return get_tokenizer


def parallel_available():
    try:
        import multiprocessing.synchronize
        return True
    except ImportError:
        return False


def read_before_fold(text):
    return text.replace('〜', '～') if ('～' in text or '〜' in text) else None


def sudachi_pieces(text: str):
    if len(text.encode('utf-8')) <= SUDACHI_MAX_BYTES:
        return [text]
    pieces, buf, size = [], [], 0
    for ch in text:
        n = len(ch.encode('utf-8'))
        if size + n > SUDACHI_MAX_BYTES:
            pieces.append(''.join(buf))
            buf, size = [], 0
        buf.append(ch)
        size += n
    pieces.append(''.join(buf))
    return pieces


LINE_LENGTHS_VERSION = "2"
LINE_LENGTHS_SCHEMA = "CREATE TABLE line_lengths (rowid INTEGER PRIMARY KEY, chars INTEGER NOT NULL)"
DISPLAY_PUNCT_RE = re.compile(r'[ 　。…―～！？”“!?]')
DISPLAY_NONWORD_RE = re.compile(r'[^\w、\.,]')

READABLE_RE = re.compile('[\u3040-\u309F\u30A0-\u30FF\u31F0-\u31FF\uFF66-\uFF9D' + KANJI_CHARS
                         + 'A-Za-z\uFF21-\uFF3A\uFF41-\uFF5A]')


def has_readable(text):
    return bool(READABLE_RE.search(text or ''))


def stored_display_length(line, media):
    if not line:
        return 0
    if _shape(media) in ("custom", "audio"):
        processed = line
    elif media == "epub":
        if BOOK_KANA_RUBY_RE.search(line):
            return None
        processed = line
    elif media == "manga":
        processed = BOOK_RUBY_RE.sub(r'\1\2', line) if '(' in line else line
    else:
        processed = RUBY_RE.sub(r'\1\2', line) if '(' in line else line
    return len(DISPLAY_NONWORD_RE.sub('', DISPLAY_PUNCT_RE.sub('', processed)))


_POOLS = weakref.WeakSet()
_POOLS_HOOKED = [False]


def track_pool(pool):
    with _POOLS_LOCK:
        _POOLS.add(pool)
        if not _POOLS_HOOKED[0]:
            # Python's exit waits for every job a pool was given (concurrent.futures' own hook): this
            # hook, made after it, runs first and stops the workers where they are
            register = getattr(threading, "_register_atexit", None)
            if register is not None:
                register(stop_pools)
            _POOLS_HOOKED[0] = True
    return pool


def stop_pools():
    with _POOLS_LOCK:
        pools = list(_POOLS)
        _POOLS.clear()
    for pool in pools:
        try:
            stop = getattr(pool, "terminate_workers", None)
            if stop is not None:
                stop()
                continue
            for proc in list((getattr(pool, "_processes", None) or {}).values()):
                proc.terminate()
            pool.shutdown(wait=False, cancel_futures=True)
        except Exception:
            pass


_POOLS_LOCK = threading.Lock()


def end_with_parent():
    import multiprocessing
    parent = multiprocessing.parent_process()
    if parent is None:
        return

    def watch():
        parent.join()
        os._exit(1)
    threading.Thread(target=watch, name="parent-watch", daemon=True).start()


def reraise_interrupted(error):
    if isinstance(error, sqlite3.OperationalError) and 'interrupted' in str(error):
        raise error


def has_line_lengths(conn) -> bool:
    try:
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'line_lengths'").fetchone() is None:
            return False
        row = conn.execute("SELECT v FROM meta WHERE k = 'line_lengths_version'").fetchone()
        return row is not None and row[0] == LINE_LENGTHS_VERSION
    except sqlite3.Error as error:
        reraise_interrupted(error)
        return False


def write_line_lengths(conn, rows, media, computed=False):
    keep, clear = [], []
    for rowid, line in rows:
        n = line if computed else stored_display_length(line, media)
        if n is None:
            clear.append((rowid,))
        else:
            keep.append((rowid, n))
        if len(keep) + len(clear) >= 4096:
            conn.executemany("INSERT OR REPLACE INTO line_lengths VALUES (?, ?)", keep)
            conn.executemany("DELETE FROM line_lengths WHERE rowid = ?", clear)
            keep.clear()
            clear.clear()
    conn.executemany("INSERT OR REPLACE INTO line_lengths VALUES (?, ?)", keep)
    if clear:
        conn.executemany("DELETE FROM line_lengths WHERE rowid = ?", clear)


def _lengths_chunk(job):
    db_path, table, media, lo, hi, out_path = job
    src = sqlite3.connect(read_only_uri(db_path), uri=True)
    out = sqlite3.connect(out_path)
    out.execute("CREATE TABLE IF NOT EXISTS l (rowid INTEGER PRIMARY KEY, chars INTEGER NOT NULL)")
    rows = []
    for rowid, line in src.execute(f"SELECT rowid, line FROM {table} WHERE rowid BETWEEN ? AND ?", (lo, hi)):
        n = stored_display_length(line, media)
        if n is not None:
            rows.append((rowid, n))
        if len(rows) >= 4096:
            out.executemany("INSERT INTO l VALUES (?, ?)", rows)
            rows.clear()
    out.executemany("INSERT INTO l VALUES (?, ?)", rows)
    out.commit()
    out.close()
    src.close()
    return out_path


LENGTHS_CHUNK_ROWS = 250_000


def ensure_line_lengths(conn, db_path, table, media, workers=1) -> bool:
    conn.execute("CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT NOT NULL)")
    conn.commit()
    if has_line_lengths(conn):
        return False
    top = conn.execute(f"SELECT rowid FROM {table} ORDER BY rowid DESC LIMIT 1").fetchone()
    work = os.path.join(_companion_spool_dir(db_path), f".line_lengths-{table}")
    shutil.rmtree(work, ignore_errors=True)
    parts = []
    if top:
        os.makedirs(work, exist_ok=True)
        jobs = [(db_path, table, media, lo, hi, os.path.join(work, f"{i:06d}.db"))
                for i, (lo, hi) in enumerate(_table_ranges(top[0], workers))]
        actual = min(workers, len(jobs))
        say(f"LENGTHS Workers: {actual}")
        span, done = {job[5]: job[4] - job[3] + 1 for job in jobs}, 0
        for i, part in enumerate(parallel_map(_lengths_chunk, jobs, actual, ordered=False,
                                              stop=stop_requested), 1):
            parts.append(part)
            if stop_requested():
                break
            done += span[part]
            emit("phase", f"LENGTHS {i}/{len(jobs)}", phase="lengths", done=done, total=top[0])
        if stop_requested():
            shutil.rmtree(work, ignore_errors=True)
            return False
    conn.commit()
    conn.execute("BEGIN")
    conn.execute("DROP TABLE IF EXISTS line_lengths")
    conn.execute(LINE_LENGTHS_SCHEMA)
    for part in sorted(parts):
        src = sqlite3.connect(part)
        try:
            conn.executemany("INSERT INTO line_lengths VALUES (?, ?)", src.execute("SELECT rowid, chars FROM l ORDER BY rowid"))
        finally:
            src.close()
    conn.execute("INSERT OR REPLACE INTO meta (k, v) VALUES ('line_lengths_version', ?)", (LINE_LENGTHS_VERSION,))
    conn.commit()
    shutil.rmtree(work, ignore_errors=True)
    return True


def drop_orphan_lengths(conn, table):
    if has_line_lengths(conn):
        conn.execute(f"DELETE FROM line_lengths WHERE rowid NOT IN (SELECT id FROM {table}_docsize)")
    if has_token_lengths(conn):
        conn.execute(f"DELETE FROM token_lengths WHERE rowid NOT IN (SELECT id FROM {table}_docsize)")


TOKEN_LENGTHS_SCHEMA = "CREATE TABLE IF NOT EXISTS token_lengths (rowid INTEGER PRIMARY KEY, lens BLOB NOT NULL)"


def token_lengths_blob(surfaces) -> bytes:
    return bytes(min(len(s), 255) for s in surfaces)


def token_surfaces(clean_text, blob):
    if not blob or 255 in blob or sum(blob) != len(clean_text):
        return None
    out, at = [], 0
    for n in blob:
        out.append(clean_text[at:at + n])
        at += n
    return out


def has_token_lengths(conn) -> bool:
    try:
        return conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'token_lengths'").fetchone() is not None
    except sqlite3.Error as error:
        reraise_interrupted(error)
        return False


def write_token_lengths(conn, rows):
    conn.execute(TOKEN_LENGTHS_SCHEMA)
    conn.executemany("INSERT OR REPLACE INTO token_lengths VALUES (?, ?)", rows)


def stop_requested():
    path = os.environ.get("AOBANA_STOP_FILE")
    return bool(path) and os.path.exists(path)


COMPACT_SHARE = 0.25


def compact_if_worth(conn, table, deleted, inserted):
    if not deleted:
        return
    conn.commit()
    before = count_rows(conn, table) - inserted + deleted
    if before > 0 and deleted / before >= COMPACT_SHARE:
        compact_index(conn, table)


def write_tokenizer_meta(conn, tokenized_rows: int) -> dict:
    conn.execute("CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT NOT NULL)")
    if tokenized_rows <= 0:
        return dict(conn.execute("select k, v from meta").fetchall())

    # Only what an earlier run's tokenizing wrote: an audiobook index also keeps its passes' notes
    # there (loudness_method, audio_without_subtitle), which tokenized nothing
    meta = dict(conn.execute("select k, v from meta").fetchall())
    ident = tokenizer_identity(recorded=meta)
    prior = {k: v for k, v in meta.items() if k in ident or k in ("tokenized_at", "mixed_with")}
    was = prior.get("system_dic_sha256")
    if prior and was != ident["system_dic_sha256"]:
        ident["mixed_with"] = (
            "%s rows predate this run and were tokenized with sudachidict=%s system_dic=%s"
            % ("some", prior.get("sudachidict_version", "?"), was or "unrecorded"))
    ident["tokenized_at"] = datetime.now().isoformat(timespec="seconds")
    conn.executemany(
        "INSERT INTO meta(k, v) VALUES (?, ?) "
        "ON CONFLICT(k) DO UPDATE SET v = excluded.v",
        sorted(ident.items()))
    return ident


def parallel_map(fn, items, workers, ordered=True, stop=None):
    from aobana.indexing.preparation import bounded_map
    yield from bounded_map(fn, items, workers, ordered=ordered, stop=stop)
