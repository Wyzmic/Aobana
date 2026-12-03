import os
import re
import statistics
import struct
import subprocess
import sys
import unicodedata

from aobana.indexing import subtitle_input

AUDIO_EXTENSIONS = ('.m4b', '.m4a', '.mp3', '.aac', '.ogg', '.opus', '.flac', '.wav')
TEXT_EXTENSIONS = ('.srt',)
MP4_EXTENSIONS = ('.m4b', '.m4a', '.mp4')

# A cue starting with this is the model's own words: no text of the book fell on that stretch of audio.
OWN_MARK = '＊'
# The two marks of a book-synced subtitle, measured on 1,728 such files against 6,522 show files:
# the lowest audiobook has 7.5% of its cues ending in a touten, the highest show 1.6%.
COMMA_SHARE = 0.04
COMMA_MIN_CUES = 100
AUDIOBOOK, SHOW, UNSURE = 'audiobook', 'show', 'unsure'

# Text no voice says in its time (a colophon, a list of notes the model dropped on one cue).
UNSPOKEN_MIN_CHARS = 30
UNSPOKEN_CHARS_PER_SECOND = 20.0
# A sentence ends at its punctuation or at a closing quote; a pause or a long run ends a row too.
SENTENCE_END = re.compile(r'(?:[。！？!?][」』）)〉》”’]*|[」』])$')
PAUSE_MS = 2000
ROW_MAX_MS = 30000

TIME = re.compile(r'(-?\d+(?:\s*:\s*-?\d+){2,3})\s*[,.]\s*(-?)(\d{1,3})')
TIMECODE = re.compile(TIME.pattern + r'\s*-->\s*' + TIME.pattern)
# A subtitle named like the audio, with at most a language or tool suffix (Book.ja.srt beside Book.m4b).
SUFFIX_RANK = {s: i for i, s in enumerate(('', 'ja', 'ak', 'ae', 'av', 'as', 'az', 'ab'))}


def _ms(colons, sign, fraction):
    parts = [int(p) for p in re.split(r'\s*:\s*', colons)][-3:]
    whole = (parts[0] * 60 + parts[1]) * 60 + parts[2]
    return whole * 1000 + int((sign or '') + fraction.ljust(3, '0'))


def cues(text):
    out, body, span = [], [], None

    def close():
        if span is not None:
            line = ''.join(body).strip()
            if line:
                out.append((span[0], span[1], line))

    for raw in text.splitlines():
        line = raw.strip()
        match = TIMECODE.search(line)
        if match:
            if body and body[-1].isdigit():
                body.pop()
            close()
            g = match.groups()
            span, body = (_ms(*g[:3]), _ms(*g[3:])), []
        elif line and span is not None:
            body.append(line)
    close()
    return out


def shape(rows):
    count = len(rows)
    own = sum(1 for _, _, line in rows if line.startswith(OWN_MARK))
    comma = sum(1 for _, _, line in rows if line.endswith('、')) / count if count else 0.0
    return count, own, comma


def kind(rows):
    count, own, comma = shape(rows)
    marks = (own > 0) + (count >= COMMA_MIN_CUES and comma >= COMMA_SHARE)
    return (SHOW, UNSURE, AUDIOBOOK)[marks]


def spoken(start, end, line):
    seconds = max(0.001, (end - start) / 1000)
    return len(line) < UNSPOKEN_MIN_CHARS or len(line) / seconds <= UNSPOKEN_CHARS_PER_SECOND


def cue_length(line):
    return len(_cue_text(line))


def said_too_fast(start, end, line):
    return cue_length(line) / max(0.001, (end - start) / 1000) > UNSPOKEN_CHARS_PER_SECOND


# A Latin word the cues cut in two: one cue ends in Latin letters, the next begins with a small one.
# The cut is mended only when the whole word stands elsewhere in the same subtitle: on the 744 such
# cuts of the dev library that sign was never wrong, where "inside brackets" was wrong twice.
LATIN_RUN = re.compile('[A-Za-zＡ-Ｚａ-ｚ]+')
LATIN_TAIL = re.compile('[A-Za-zＡ-Ｚａ-ｚ]+$')
LATIN_HEAD = re.compile('^[a-zａ-ｚ][A-Za-zＡ-Ｚａ-ｚ]*')
# A pause inside these brackets, closed by the next row, does not end the row before it. Both rows need a
# letter: a row of marks alone (「……) has no word to fix its time, and is not kept as a line. Nothing the
# aligner squeezed may touch the cut: a cue left out between the rows, or a cue just before the first row
# said faster than a voice, has words that sound in the pause, which the joined line would hold unwritten.
BRACKETS = {'「': '」', '『': '』', '（': '）', '(': ')'}
CLOSERS = {v: k for k, v in BRACKETS.items()}
LETTER = re.compile(r'[^\W\d_]')
# The longest silence P2 and P3 let a mended cut hold: a longer one, inside a quote, often hides words the
# subtitle lacks. L08 (_runs_on) has no such bound, only its line's ROW_MAX_MS: of the 21 seams over it
# that L08 joins in the dev library, Whisper heard the line's own words in 17, the subtitle's times off.
JOIN_GAP_MS = 4000


# A book whose subtitle kept a space where each furigana stood (職員室 の扉 の前, 届 く): ten spaces
# or more between a kanji and hiragana in every thousand lines. On the dev library 17 books had 15 to
# 1,187 a thousand lines and the next 2.4; in such a book a half-width space between two Japanese
# characters goes, and one beside a Latin letter or a digit stays (12 月22 日, many a slip).
GAP_BOOK_PER_1000 = 10
GAP_SIGN = re.compile('(?<=[㐀-鿿豈-﫿々〆]) (?=[ぁ-ゟ])')
_JAPANESE = 'ぁ-ゟァ-ヿー㐀-鿿豈-﫿々〆〇、。！？「」『』（）〈〉《》【】…‥―─・＝'
GAP = re.compile('(?<=[' + _JAPANESE + ']) +(?=[' + _JAPANESE + '])')
# A space after a pause the text writes, before the words that follow it (そのとき──　誰かが); one
# between two such marks stays (──　──), so each keeps its count as a pause (audiobook_voice), and
# so does one before letters spaced out one by one (──　マ　ジ　か　よ).
AFTER_PAUSE = re.compile('(?<=[…‥―─])[ 　]+(?=[^…‥―─ 　](?![ 　]))')


def ruby_gap_book(texts):
    return bool(texts) and sum(len(GAP_SIGN.findall(t)) for t in texts) * 1000 >= GAP_BOOK_PER_1000 * len(texts)


def tidy(text, gaps=False, breaks=False):
    from aobana.utils import AUDIO_STR_REPLACEMENTS, audio_dashes, audio_marks, replace_until_fixed
    text = audio_dashes(audio_marks(text))
    if gaps:
        text = GAP.sub('', text)
    if breaks:
        return replace_until_fixed(text, [r for r in AUDIO_STR_REPLACEMENTS if r[0].replace(' ', '').replace('\u3000', '') != r[1]])
    text = replace_until_fixed(text, AUDIO_STR_REPLACEMENTS)
    return AFTER_PAUSE.sub('', text)


def _cue_text(line):
    return line.lstrip(OWN_MARK).strip() if line.startswith(OWN_MARK) else line


def whole_words(rows):
    texts = [_cue_text(line) for _, _, line in rows]
    found = set()
    for n, text in enumerate(texts):
        for match in LATIN_RUN.finditer(text):
            if match.start() == 0 and n and LATIN_TAIL.search(texts[n - 1]):
                continue
            if match.end() == len(text) and n + 1 < len(texts) and LATIN_RUN.match(texts[n + 1]):
                continue
            found.add(match.group())
    return found


def _open_brackets(text):
    stack = []
    for ch in text:
        if ch in BRACKETS:
            stack.append(ch)
        elif ch in CLOSERS and stack:
            if stack[-1] != CLOSERS[ch]:
                return None
            stack.pop()
    return stack


def _closes(stack, text):
    stack = list(stack)
    for ch in text:
        if not stack:
            break
        if ch in BRACKETS:
            stack.append(ch)
        elif ch in CLOSERS:
            if stack[-1] != CLOSERS[ch]:
                return False
            stack.pop()
    return not stack


def sentences(rows, chapters=None):
    pieces, left_out, cur = [], 0, None

    def close(why):
        nonlocal cur
        if cur is not None:
            pieces.append(Piece(cur, False, why))
            cur = None

    kept = []
    for n, (start, end, line) in enumerate(rows):
        own = line.startswith(OWN_MARK)
        line = _cue_text(line)
        if not line or end <= start or not spoken(start, end, line):
            left_out += 1
            continue
        kept.append((start, end, line, own, n))
    for start, end, line, own, n in kept:
        if own:
            close('own')
            pieces.append(Piece([(start, end, line, n)], True, 'own'))
            continue
        if cur is not None:
            first, last = cur[0][0], max(c[1] for c in cur)
            if start < first:
                close('order')
            elif start - last > PAUSE_MS:
                close('pause' if end - first <= ROW_MAX_MS else 'long')
            elif end - first > ROW_MAX_MS:
                close('long')
        cur = (cur or []) + [(start, end, line, n)]
        if SENTENCE_END.search(line):
            close('end')
    close('end')
    rushed = {n for n, (start, end, line) in enumerate(rows) if said_too_fast(start, end, line)}
    return [p.row() for p in _mend(pieces, whole_words(rows), chapters or [{'start_ms': 0}], rushed)], left_out


class Piece:

    def __init__(self, cues, own, why):
        self.cues, self.own, self.why = cues, own, why
        self.start, self.end = cues[0][0], max(c[1] for c in cues)
        self.text = ''.join(c[2] for c in cues)

    def row(self):
        return self.start, self.end, self.text, self.own


def _mend(pieces, words, chapters, rushed=frozenset()):
    out = []
    i = -1
    while i + 1 < len(pieces):
        i += 1
        piece = pieces[i]
        prev = out[-1] if out else None
        if prev is None or piece.own or chapter_of(chapters, prev.start) != chapter_of(chapters, piece.start):
            out.append(piece)
            continue
        last, first = prev.cues[-1], piece.cues[0]
        tail, head = LATIN_TAIL.search(last[2]), LATIN_HEAD.match(first[2])
        near = piece.start - prev.end <= JOIN_GAP_MS
        cut_word = (near and prev.why != 'order' and first[3] == last[3] + 1 and tail and head
                    and tail.group() + head.group() in words)
        stack = _open_brackets(prev.text) if prev.why == 'pause' and not prev.own else None
        in_quote = (near and bool(stack) and _closes(stack, piece.text)
                    and LETTER.search(prev.text) and LETTER.search(piece.text)
                    and first[3] == last[3] + 1 and prev.cues[0][3] - 1 not in rushed)
        if (cut_word or in_quote) and piece.end - prev.start <= ROW_MAX_MS:
            out[-1] = Piece(prev.cues + piece.cues, False, piece.why)
        elif (cut_word and len(prev.cues) > 1 and piece.end - last[0] <= ROW_MAX_MS
              and not (LATIN_HEAD.match(last[2]) and LATIN_TAIL.search(prev.cues[-2][2]))):
            out[-1] = Piece(prev.cues[:-1], prev.own, prev.why)
            out.append(Piece([last] + piece.cues, False, piece.why))
        else:
            upto = _runs_on(prev, pieces, i, chapters, rushed)
            if upto is None:
                out.append(piece)
            else:
                out[-1] = Piece(prev.cues + [c for p in pieces[i:upto + 1] for c in p.cues], False, pieces[upto].why)
                i = upto
    return out


def _runs_on(prev, pieces, i, chapters, rushed):
    if prev.why != 'pause' or prev.own or not LETTER.search(prev.text) or prev.cues[0][3] - 1 in rushed:
        return None
    stack = _open_brackets(prev.text)
    if not stack or _closes(stack, pieces[i].text):
        return None
    chapter, before, text = chapter_of(chapters, prev.start), prev, ''
    for k in range(i, len(pieces)):
        p = pieces[k]
        if (p.own or before.why != 'pause' or chapter_of(chapters, p.start) != chapter
                or p.cues[0][3] != before.cues[-1][3] + 1
                or not LETTER.search(p.text) or p.end - prev.start > ROW_MAX_MS):
            return None
        text += p.text
        if _open_brackets(prev.text + text) is None:
            return None
        if _closes(stack, text) or SENTENCE_END.search(p.text):
            return k
        before = p
    return None


def read_subtitle(path):
    with open(path, 'rb') as handle:
        text, _ = subtitle_input.decode_bytes(handle.read())
    return cues(text)


def is_audio(name):
    return not name.startswith('._') and name.lower().endswith(AUDIO_EXTENSIONS)


def candidates(audio_name, names):
    stem = os.path.splitext(audio_name)[0]
    found = []
    for name in names:
        base, ext = os.path.splitext(name)
        if ext.lower() not in TEXT_EXTENSIONS or name.startswith('._'):
            continue
        suffix = None
        if base == stem:
            suffix = ''
        elif base.startswith(stem + '.') and '.' not in base[len(stem) + 1:]:
            suffix = base[len(stem) + 1:].lower()
        if suffix is not None:
            found.append((SUFFIX_RANK.get(suffix, len(SUFFIX_RANK)), suffix, name))
    return [name for _, _, name in sorted(found)]


def pairs(names):
    audio = sorted(n for n in names if is_audio(n))
    texts = sorted(n for n in names if n.lower().endswith(TEXT_EXTENSIONS) and not n.startswith('._'))
    if len(audio) == 1 and len(texts) == 1:
        return [(audio[0], texts)]
    return [(name, candidates(name, names)) for name in audio]


def best(shaped):
    order = {AUDIOBOOK: 0, UNSURE: 1, SHOW: 2}
    ranked = sorted(enumerate(shaped), key=lambda item: (order[item[1][1]], item[0]))
    return ranked[0][1][0] if ranked else None


ID_MARK = re.compile(r'\s*\[(?:B0[0-9A-Z]{8}|[A-Za-z][A-Za-z0-9.]* [0-9]+)\]\s*$')
VOLUME_MARK = re.compile(r'^\s*\[([^\]]*[0-9０-９][^\]]*)\]\s*')


def name_marks(stem):
    store = volume = ''
    match = ID_MARK.search(stem)
    if match:
        store, stem = match.group(0).strip()[1:-1], stem[:match.start()]
    match = VOLUME_MARK.match(stem)
    if match and stem[match.end():].strip():
        volume, stem = match.group(1).strip(), stem[match.end():]
    return stem.strip(), volume, store


def _same(text):
    return ''.join(unicodedata.normalize('NFKC', text).casefold().split())


# A volume mark as the store writes it: `3巻`, `6.5巻`, `5巻・上・前編`
PART_RANK = {'上': 1, '前編': 1, '中': 2, '中編': 2, '下': 3, '後編': 3}
MARK_SHAPE = re.compile(r'^([0-9０-９]+(?:[.．][0-9０-９]+)?)巻((?:・(?:上|中|下|前編|中編|後編))*)$')
_ROMAN = ('', 'I', 'II', 'III', 'IV', 'V', 'VI', 'VII', 'VIII', 'IX', 'X', 'XI', 'XII', 'XIII', 'XIV', 'XV',
          'XVI', 'XVII', 'XVIII', 'XIX', 'XX', 'XXI', 'XXII', 'XXIII', 'XXIV', 'XXV', 'XXVI', 'XXVII', 'XXVIII',
          'XXIX', 'XXX')
_KANJI = ('', '一|壱', '二|弐', '三|参', '四', '五', '六', '七', '八', '九', '十|拾', '十一', '十二', '十三', '十四',
          '十五', '十六', '十七', '十八', '十九', '二十')
_NUMBER_PREFIX = r'(?:第|[#＃]|(?:Lv|LV|lv|Ｌｖ|Vol|vol|VOL|Ｖｏｌ|ｖｏｌ|No|no|Ep|EP|ep)[.．]?[ 　]*)?'
_NUMBER_SUFFIX = r'(?:巻|話|部)?'
_SPACES = ' 　'
_OPENS, _CLOSES = '（([［〈【「『〔', '）)]］〉】」』〕'
_LETTER = re.compile(r'[^\W\d_]')
# A name that ends in a number, a space or none before it: `安達としまむら2`, `猫の宿 03`
_LOOSE_NUMBER = re.compile(r'^(.*?)[ 　]*([0-9０-９]+)$')
# A mark that is a number alone (`[01]`): a pack's order in a folder, not the store's volume
_LIST_NUMBER = re.compile(r'^[0-9０-９]{1,3}$')
# A number as a name writes a volume's: digits (a decimal too), a Roman numeral as a word or as
# one character (`VIII`, `Ⅱ`); a kanji numeral only after a space (`わたしの幸せな結婚 二`)
_NUMERAL = (r'[0-9０-９]+(?:[.．][0-9０-９]+)?|[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩⅪⅫ]'
            r'|(?<![A-Za-z])(?=[IVX])X{0,3}(?:IX|IV|V?I{0,3})(?![A-Za-z])')
_KANJI_NUMERAL = r'二十|十[一二三四五六七八九]?|[一二三四五六七八九壱弐参拾]'
_AFTER_NUMBER = r'(?=$|[ 　꞉:：.．\-—―‐－〜～・〔（(［\[〈【])'
# A name's first number that ends a word: `四つ子ぐらし 1 ひみつ…`, `三国志 02꞉ 群青の巻`,
# `星界の戦旗Ⅱ - 守るべきもの -`, `浅草鬼嫁日記 二 あやかし…`, `Fate∕strange Fake(1)`, `グイン・サーガ(1) 豹頭の仮面`
_NAMED_NUMBERS = (
    re.compile(r'^(.*?[^\s0-9０-９])[ 　]*' + _NUMBER_PREFIX + f'({_NUMERAL})' + _NUMBER_SUFFIX + _AFTER_NUMBER + '(.*)$'),
    re.compile(r'^(.*?\S)(?:[ 　]+|(?<=[~～〜」』）)]))' + f'({_KANJI_NUMERAL})' + _AFTER_NUMBER + '(.*)$'),
    re.compile(r'^(.*?\S)[ 　]*[（(]([0-9０-９]+)[)）](?=$|[ 　])(.*)$'),
    # A number after a space that runs into its Japanese subtitle: `新装版 魔女の宅急便 2キキと新しい魔法`,
    # `獣の奏者　１闘蛇編` (not `The 1st`)
    re.compile(r'^(.*?\S)[ 　]+([0-9０-９]{1,2})(?=[^\W\d_A-Za-zＡ-Ｚａ-ｚ])(.*)$'),
)
# A subtitle that starts with its volume's number: `１闘蛇編`, `VIII 沈黙の魔女の隠しごと`, `二 あやかし…`
_LEAD_NUMBER = re.compile(f'^(?:({_NUMERAL})(?![0-9０-９.．])|({_KANJI_NUMERAL}){_AFTER_NUMBER})')
# What a series' name does not end in (`京都寺町三条のホームズ ： 1`, `声優ラジオのウラオモテ #01`)
_NAME_TAIL = '꞉:：.．#＃・'
# A tag in brackets alone (`[番外編1巻]`, `[外伝]`): no series' name
_TAG = re.compile(r'^[\[［（(【〈「『〔][^\]］）)】〉」』〕]*[\]］）)】〉」』〕]$')
# What follows a volume's number before its subtitle, and the dashes or waves a subtitle sits between
_REST_LEAD, _REST_WRAP = '꞉:：.．・', '-—―‐－─〜～~'
# Dashes, and waves, that a name writes one way or another (`逆襲~五` beside `逆襲～`)
_WRAP_KINDS = ('-—―‐－─‑–', '〜～~')
# A rest that is a part alone (`上`, `（下）`): such a name stays a title of its own
_PART_ONLY = re.compile(r'^[（(［\[]?(?:上|中|下|前編|中編|後編)[）)］\]]?$')
# A label at a title's end, in brackets after an optional `.`, `:` or space: an imprint, an
# edition or a store's series (`. （小学館）`, `꞉ (講談社文庫)`, `（文庫版）`, `(新装版)`)
_LABEL = re.compile(r'[.．:：꞉]?[ 　]*[（(〔][^（()）〔〕]*(?:文庫|版|館|社|書店|出版|新書|ブックス|シリーズ)[)）〕]$')


def mark_shape(volume):
    match = MARK_SHAPE.match(volume or '')
    if not match:
        return None
    return unicodedata.normalize('NFKC', match.group(1)), [p for p in match.group(2).split('・') if p]


def volume_order(volume):
    shape = mark_shape(volume.split(' ', 1)[0] if volume else '')
    if shape is None:
        return (1, 0.0, (), volume or '')
    number, parts = shape
    return (0, float(number), tuple(PART_RANK[p] for p in parts), volume)


def _without_parts(title, parts):
    for part in reversed(parts):
        match = re.search(f'[{_SPACES}]*[{re.escape(_OPENS)}]?{part}[{re.escape(_CLOSES)}]?$', title)
        if match:
            title = title[:match.start()].rstrip(_SPACES)
    return title


def _balanced(text):
    return all(text.count(o) <= text.count(c) for o, c in zip(_OPENS, _CLOSES))


def _cut_at_number(title, number):
    whole, _, frac = number.partition('.')
    wide = str.maketrans('0123456789', '０１２３４５６７８９')
    digits = [f'0*{whole}' + (f'[.．]{frac}' if frac else ''),
              f'０*{whole.translate(wide)}' + (f'[.．]{frac.translate(wide)}' if frac else '')]
    patterns = [r'(?<![0-9０-９.．])' + _NUMBER_PREFIX + f"(?:{'|'.join(digits)})" + _NUMBER_SUFFIX
                + r'(?![0-9０-９]|[.．][0-9０-９])']
    if not frac and int(whole) < len(_ROMAN):
        # A Roman numeral as a word; a kanji numeral only where it ends the name
        patterns.append(r'(?<![A-Za-z])' + _NUMBER_PREFIX + _ROMAN[int(whole)] + r'(?![A-Za-z])')
        patterns.append(r'(?<![一二三四五六七八九十壱弐参拾])' + _NUMBER_PREFIX + f'(?:{_KANJI[int(whole)]})'
                        + _NUMBER_SUFFIX + '$')
    found = None
    for pattern in patterns:
        for match in re.finditer(pattern, title):
            if found is None or match.start() > found.start():
                found = match
    if found is None:
        return None
    series, rest = title[:found.start()].rstrip(_SPACES + _NAME_TAIL), title[found.end():].strip(_SPACES).lstrip(':：\ua789' + _SPACES)
    if len(series) < 2 or not _LETTER.search(series) or not _balanced(series):
        return None
    return series, rest


def _series_key(name):
    return _same(re.sub('[〜～~]', '~', re.sub('[‐‑–—―－]', '-', name.replace('꞉', ':'))))


def series_names(books):
    listed, plain = {}, []
    for key, title, volume in books:
        if _LIST_NUMBER.match(volume or ''):
            listed[key] = int(unicodedata.normalize('NFKC', volume))
            inner_title, inner_volume, _ = name_marks(title)
            title, volume = (inner_title, inner_volume) if mark_shape(inner_volume) else (title, '')
        plain.append((key, title, volume))
    books = plain
    cut, base = {}, {}
    for key, title, volume in books:
        shape = mark_shape(volume)
        if shape is None:
            continue
        base[key] = _without_parts(title, shape[1])
        got = _cut_at_number(base[key], shape[0])
        if got:
            cut[key] = got
    series = {}
    for key, (name, _) in cut.items():
        series.setdefault(_series_key(name), []).append(name)
    placed = {}
    for key, title, volume in books:
        if key not in base:
            continue
        if key in cut:
            name, rest = cut[key]
            # `[5巻・上] 四つ子ぐらし 5 上 初恋の人の正体`: the part the mark has is not said twice
            for part in mark_shape(volume)[1]:
                said = re.match(f'[{re.escape(_OPENS)}]?{part}[{re.escape(_CLOSES)}]?(?:[{_SPACES}]+|$)', rest)
                if said:
                    rest = rest[said.end():]
        else:
            # A volume whose name has no number (often the first) joins the longest series its name
            # starts with, followed by a space, a bracket or a colon
            text, own = base[key], _series_key(base[key])
            starts = [k for k in series if own.startswith(k) and _ends_word(text, _prefix_length(text, k))]
            if not starts:
                continue
            k = max(starts, key=len)
            name = max(sorted(set(series[k])), key=series[k].count)
            rest = text[_prefix_length(text, k):].strip(_SPACES).lstrip(':：\ua789' + _SPACES)
        placed[key] = (_series_key(name), name, volume, rest)
    placed.update(_listed_series([(key, title, listed[key]) for key, title, volume in books
                                  if key in listed and not volume], set(series)))
    placed.update(_plain_series([(key, without_label(title)) for key, title, volume in books
                                 if not volume and key not in listed and key not in placed],
                                set(series) | {k for k, _, _, _ in placed.values()}))
    # A book with no volume mark joins a series its marked or listed volumes make, where its name
    # is the series' name and a number (volume N), or the name alone (volume 1, where no volume is 1)
    made = set(series) | {k for k, _, _, _ in placed.values()}
    loose = {}
    for key, title, volume in books:
        if volume or key in listed or key in placed:
            continue
        title = without_label(title)
        match = _LOOSE_NUMBER.match(title)
        name = match.group(1) if match else title
        if _series_key(name) in made:
            loose[key] = (_series_key(name), name, int(unicodedata.normalize('NFKC', match.group(2))) if match else 0)
    for key, (k, name, number) in loose.items():
        if not number:
            taken = {float(mark_shape(v)[0]) for c, _, v, _ in placed.values() if c == k}
            if 1 in taken or any(c == k and n == 1 for c, _, n in loose.values()):
                continue
            number = 1
        placed[key] = (k, name, f'{number}巻', '')
    groups = {}
    for key, (k, name, volume, rest) in placed.items():
        groups.setdefault(k, []).append(key)
    out = {}
    for k, members in groups.items():
        if len(members) < 2:
            key = members[0]
            if not placed[key][3]:
                out[key] = (placed[key][1], placed[key][2])
            continue
        names = [placed[key][1] for key in members]
        name = max(sorted(set(names)), key=names.count)
        rests = [placed[key][3] for key in members]
        common = _common_tail(rests)
        for key in members:
            rest = placed[key][3]
            if common:
                rest = rest[:len(rest) - len(common)].rstrip(_SPACES)
            rest = without_label(rest, whole=True)
            out[key] = (name, ' '.join(x for x in (placed[key][2], rest) if x))
    for key, title, volume in books:
        if key not in out and (key in listed or without_label(title) != title):
            out[key] = (without_label(title), volume)
    return out


def without_label(title, whole=False):
    while True:
        match = _LABEL.search(title)
        if not match:
            return title
        left = title[:match.start()].rstrip(_SPACES + '.．:：꞉')
        if not whole and (len(left) < 2 or not _LETTER.search(left)):
            return title
        title = left


def _numeral(text):
    text = unicodedata.normalize('NFKC', text)
    if text[:1].isdigit():
        whole, _, frac = text.partition('.')
        return str(int(whole)) + (f'.{frac}' if frac else '')
    if text in _ROMAN[1:]:
        return str(_ROMAN.index(text))
    for number, written in enumerate(_KANJI):
        if number and text in written.split('|'):
            return str(number)
    return None


def _named_number(title):
    for pattern in _NAMED_NUMBERS:
        match = pattern.match(title)
        if not match:
            continue
        name, number = _open_wrap_off(match.group(1).rstrip(_SPACES + _NAME_TAIL)), _numeral(match.group(2))
        if number and len(_LETTER.findall(name)) >= 2 and _balanced(name) and not _TAG.match(name):
            return name, number, _clean_rest(match.group(3))
    return None


def _open_wrap_off(text):
    kind = next((kind for kind in _WRAP_KINDS if text[-1:] and text[-1] in kind), '')
    if kind and sum(text.count(c) for c in kind) % 2:
        return text[:-1].rstrip(_SPACES)
    return text


def _clean_rest(rest):
    rest = rest.strip(_SPACES).lstrip(_REST_LEAD + _SPACES)
    lead = rest[:1]
    if lead and lead in _REST_WRAP:
        inner = rest[1:].strip(_SPACES)
        kind = next(kind for kind in _WRAP_KINDS if lead in kind)
        close = next((i for i, c in enumerate(inner) if c in kind), -1)
        if close < 0:
            return inner
        # The pair goes wherever it closes: `‐ラン・スルー・ザ・バトルフロント‐〈上〉`, `-after- 沈黙の魔女の事件簿`
        return (inner[:close].rstrip(_SPACES) + inner[close + 1:]).strip(_SPACES)
    return _open_wrap_off(rest)


def _listed_series(books, marked):
    numbered, others = {}, []
    for key, title, number in books:
        got = _named_number(title)
        if got:
            numbered[key] = (*got, number)
        else:
            others.append((key, title, number))
    names = {_series_key(name) for name, _, _, _ in numbered.values()} | set(marked)
    names |= {_series_key(title) for _, title, _ in others}
    # A name's first word, but not a tag in brackets (`[外伝] …`)
    names |= {_series_key(title.split()[0]) for _, title, _ in others
              if len(title.split()) > 1 and title[:1] not in _OPENS}
    members = {key: (_series_key(name), name, volume, rest, number) for key, (name, volume, rest, number) in numbered.items()}
    # The list numbers each name covers: a name one list number covers is no series
    cover, starts_of = {}, {}
    for k, _, _, _, number in members.values():
        cover.setdefault(k, set()).add(number)
    for key, title, number in others:
        own = _series_key(title)
        starts_of[key] = [k for k in names if k and own.startswith(k) and _ends_word(title, _prefix_length(title, k))]
        for k in starts_of[key]:
            cover.setdefault(k, set()).add(number)
    for key, title, number in others:
        starts = [k for k in starts_of[key] if len(cover[k]) >= 2 or k in marked]
        if not starts:
            continue
        k = max(starts, key=len)
        rest = _clean_rest(title[_prefix_length(title, k):])
        if _PART_ONLY.match(rest):
            continue
        volume, lead = str(number), _LEAD_NUMBER.match(rest)
        if lead and _numeral(lead.group(0)):
            volume, rest = _numeral(lead.group(0)), _clean_rest(rest[lead.end():])
        members[key] = (k, title[:_prefix_length(title, k)].rstrip(_SPACES + _NAME_TAIL), volume, rest, number)
    lists = {}
    for k, _, _, _, number in members.values():
        lists.setdefault(k, set()).add(number)
    return {key: (k, name, f'{volume}巻', rest) for key, (k, name, volume, rest, _) in members.items()
            if len(lists[k]) >= 2 or k in marked}


# A part right after a volume's number in a name (`四つ子ぐらし 5 上 初恋の人の正体`), or at its end
# after a space or in brackets (`三体 II　黒暗森林　上`): the volume's
_PART_AFTER = re.compile(r'^[（(［\[]?(上|中|下|前編|中編|後編)[）)］\]]?(?=$|[ 　])')
# A reading in brackets right after a series' name: kana alone
_READING = re.compile(r'(?<=\S)[（(][ぁ-ゖァ-ヺー・]+[)）]$')
_PART_END = re.compile(r'(?:^|[ 　]+|(?=[（(［\[]))[（(［\[]?(上|中|下|前編|中編|後編)[）)］\]]?$')


def _part_off(rest):
    found = _PART_AFTER.match(rest)
    if found:
        return _clean_rest(rest[found.end():]), found.group(1)
    found = _PART_END.search(rest)
    if found:
        return rest[:found.start()].rstrip(_SPACES), found.group(1)
    return rest, ''


def _plain_series(books, marked):
    numbered, numbers = {}, {}
    for key, title in books:
        got = _named_number(title)
        if not got:
            continue
        name, number, rest = got
        rest, part = _part_off(rest)
        name = _READING.sub('', name) or name
        numbered[key] = (_series_key(name), name, number, part, rest)
        numbers.setdefault(_series_key(name), set()).add(number)
    for key, (k, _, number, _, _) in list(numbered.items()):
        whole = [float(n) for n in numbers[k] if '.' not in n]
        if '.' in number and (not whole or float(number) > max(whole) + 1):
            del numbered[key]
    counted = {}
    for k, _, number, part, _ in numbered.values():
        counted.setdefault(k, set()).add((number, part))
    firsts = {}
    for key, title in books:
        if key in numbered:
            continue
        own = _series_key(title)
        starts = [k for k in numbers if own.startswith(k) and _ends_word(title, _prefix_length(title, k))]
        if not starts:
            continue
        k = max(starts, key=len)
        if any(number == '1' for number, _ in counted.get(k, ())):
            continue
        n = _prefix_length(title, k)
        name = title[:n].rstrip(_SPACES + _NAME_TAIL)
        rest, part = _part_off(_clean_rest(title[n:]))
        if not rest or rest in {r for c, _, _, _, r in numbered.values() if c == k}:
            firsts[key] = (k, name, '1', part, rest)
    volumes = {}
    for k, _, number, part, _ in list(numbered.values()) + list(firsts.values()):
        volumes.setdefault(k, set()).add((number, part))
    series = {k for k, v in volumes.items() if len(v) >= 2 or k in marked}
    out = {}
    for key, (k, name, number, part, rest) in list(numbered.items()) + list(firsts.items()):
        if k in series:
            out[key] = (k, name, f'{number}巻' + (f'・{part}' if part else ''), rest)
    return out


def _prefix_length(text, key):
    for n in range(1, len(text) + 1):
        if len(_series_key(text[:n])) >= len(key):
            return n
    return len(text)


def _ends_word(text, n):
    return n >= len(text) or not _LETTER.match(text[n].replace('꞉', ':'))


def _common_tail(rests):
    if not all(rests):
        return ''
    first = rests[0]
    for n in range(len(first), 0, -1):
        tail = first[-n:]
        whole = n == len(first) or first[-n - 1] in _SPACES or tail[0] in _SPACES + _OPENS
        if whole and all(r.endswith(tail) and (r != tail or tail[0] in _OPENS) for r in rests):
            return tail
    return ''


def _base(stem):
    head, dot, tail = stem.rpartition('.')
    return head if dot and head and tail.lower() in SUFFIX_RANK else stem


def library(files):
    folders = {}
    for path in files:
        folder, name = os.path.split(path)
        folders.setdefault(folder, []).append(name)
    books, taken, free = [], set(), []
    for folder in sorted(folders):
        names = folders[folder]
        claimed = set()
        for audio, found in pairs(names):
            found = [name for name in found if name not in claimed]
            if found:
                claimed.update(found)
                taken.add(os.path.join(folder, audio))
                books.append({'subtitles': [os.path.join(folder, n) for n in found],
                              'audio': os.path.join(folder, audio), 'by': 'folder'})
        sets = {}
        for name in sorted(names):
            if name in claimed or name.startswith('._') or not name.lower().endswith(TEXT_EXTENSIONS):
                continue
            stem = os.path.splitext(name)[0]
            suffix = stem[len(_base(stem)) + 1:].lower()
            sets.setdefault(_base(stem), []).append((SUFFIX_RANK.get(suffix, 0), name))
        for base in sorted(sets):
            book = {'subtitles': [os.path.join(folder, n) for _, n in sorted(sets[base])], 'audio': None,
                    'by': None, 'base': base}
            books.append(book)
            free.append(book)
    audio = [path for path in sorted(files) if is_audio(os.path.basename(path)) and path not in taken]

    def keys(stem):
        title, volume, store = name_marks(unicodedata.normalize('NFC', stem))
        return (('name', _same(stem)), ('store', store),
                ('title', (_same(title), _same(volume)) if title else ''))

    for step in range(3):
        by_key = {}
        for path in audio:
            if path not in taken:
                how, key = keys(os.path.splitext(os.path.basename(path))[0])[step]
                if key:
                    by_key.setdefault(key, []).append(path)
        wanted = {}
        for book in free:
            if book['audio'] is None:
                how, key = keys(book['base'])[step]
                if key:
                    wanted.setdefault(key, []).append(book)
        for key, found in wanted.items():
            if len(found) == 1 and len(by_key.get(key, ())) == 1:
                found[0]['audio'], found[0]['by'] = by_key[key][0], ('name', 'store', 'title')[step]
                taken.add(by_key[key][0])
    for book in books:
        book.pop('base', None)
    return books, [path for path in audio if path not in taken]


# A subtitle made for this audio ends shortly before the audio does: in 449 pairs, 9.2 s the median
# and 139 s the most (closing music after the last line); a wrong recording, 1,195 s.
TAIL_MAX_S = 300.0


def fits(rows, seconds):
    if not rows or not seconds:
        return None
    last = max(end for _, end, _ in rows) / 1000
    return last <= seconds + 0.5 and seconds - last <= TAIL_MAX_S


def _atoms(data, start, end):
    pos = start
    while pos + 8 <= end:
        size, name = struct.unpack_from('>I4s', data, pos)
        head = 8
        if size == 1 and pos + 16 <= end:
            size, head = struct.unpack_from('>Q', data, pos + 8)[0], 16
        elif size == 0:
            size = end - pos
        if size < head or pos + size > end:
            return
        yield name, pos + head, pos + size
        pos += size


def _find(data, start, end, *path):
    for name, a, b in _atoms(data, start, end):
        if name == path[0]:
            if len(path) == 1:
                return a, b
            if name == b'meta':
                a += 4
            return _find(data, a, b, *path[1:])
    return None


MOOV_LIMIT = 64 * 1024 * 1024


def _moov(path):
    size = os.path.getsize(path)
    with open(path, 'rb') as handle:
        pos = 0
        while pos + 8 <= size:
            handle.seek(pos)
            head = handle.read(16)
            if len(head) < 8:
                return None
            length, name = struct.unpack_from('>I4s', head, 0)
            skip = 8
            if length == 1 and len(head) == 16:
                length, skip = struct.unpack_from('>Q', head, 8)[0], 16
            elif length == 0:
                length = size - pos
            if length < skip:
                return None
            if name == b'moov':
                if length > MOOV_LIMIT:
                    return None
                handle.seek(pos + skip)
                return handle.read(length - skip)
            pos += length
    return None


def _text(data):
    for encoding in ('utf-8', 'utf-16'):
        try:
            return data.decode(encoding).strip(chr(0)).strip()
        except UnicodeDecodeError:
            pass
    return ''


def mp4_info(path):
    moov = _moov(path)
    if moov is None:
        return None
    info = {'seconds': None, 'title': '', 'author': '', 'chapters': [], 'cover': False}
    mvhd = _find(moov, 0, len(moov), b'mvhd')
    if mvhd:
        a, _ = mvhd
        if moov[a] == 1:
            scale, length = struct.unpack_from('>IQ', moov, a + 20)
        else:
            scale, length = struct.unpack_from('>II', moov, a + 12)
        if scale:
            info['seconds'] = length / scale
    ilst = _find(moov, 0, len(moov), b'udta', b'meta', b'ilst')
    if ilst:
        for name, a, b in _atoms(moov, *ilst):
            value = _find(moov, a, b, b'data')
            if not value:
                continue
            payload = moov[value[0] + 8:value[1]]
            if name == b'\xa9nam':
                info['title'] = _text(payload)
            elif name in (b'\xa9ART', b'aART') and not info['author']:
                info['author'] = _text(payload)
            elif name == b'covr':
                info['cover'] = bool(payload)
    chpl = _find(moov, 0, len(moov), b'udta', b'chpl')
    if chpl:
        a, b = chpl
        version = moov[a]
        pos = a + (9 if version == 1 else 5)
        count = moov[pos - 1] if pos - 1 < b else 0
        for _ in range(count):
            if pos + 9 > b:
                break
            start, size = struct.unpack_from('>QB', moov, pos)
            title = _text(moov[pos + 9:pos + 9 + size])
            info['chapters'].append({'title': title, 'start_ms': start // 10000})
            pos += 9 + size
    return info


def audio_info(path):
    empty = {'seconds': None, 'title': '', 'author': '', 'chapters': [], 'cover': False}
    if not path.lower().endswith(MP4_EXTENSIONS):
        return empty
    try:
        return mp4_info(path) or empty
    except (OSError, struct.error, IndexError):
        return empty


# A book's loudness is measured on 24 stretches of 15 s spread over it, joined: within 0.5 LU of the
# whole file for 15 of 16 books, in about a second a book
LOUDNESS_WINDOWS, LOUDNESS_SECONDS = 24, 15
LOUDNESS_RE = re.compile(r'I:\s*(-?\d+(?:\.\d+)?)\s*LUFS')
# A book's level is its spoken sentences' median: 48 sentences of 1 s or more, spread over it,
# each measured alone, so a loud intro, music or an outro does not count; within 0.4 dB of all of them
LEVEL_SENTENCES, LEVEL_MIN_SENTENCES, LEVEL_SENTENCE_MS = 48, 12, 1000
# Twelve sentences an ffmpeg: each input holds the book's whole index of frames, so 48 at once took 1.9 GB
# for a book of 12.5 h, 1.1 GB for 9.6 h; twelve take 0.6 and 0.4 GB, 3% slower, the same levels
LEVEL_GROUP = 12
# A measure's output takes the filter's audio alone: else ffmpeg adds a book's cover (an .m4b's picture)
# and its chapter track to it, and holds the audio back waiting for them. One .m4b measured by its
# sentences took 10 s and 2.4 GB that way, 3 GB for another, and four books at once ran a machine of
# 15 GB out of memory; without them 53 MB for one stretch
AUDIO_ONLY = ['-vn', '-sn', '-dn']
SENTENCE_LEVEL_RE = re.compile(r'\[Parsed_ebur128_\d+ @ [^\]]*\] Summary:\s*Integrated loudness:\s*'
                               r'I:\s*(-?\d+(?:\.\d+)?)\s*LUFS')
DURATION_RE = re.compile(r'Duration:\s*(\d+):(\d\d):(\d\d(?:\.\d+)?)')


def _ffmpeg(cmd, timeout):
    flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0) if sys.platform == 'win32' else 0
    try:
        done = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout, creationflags=flags)
    except (OSError, subprocess.SubprocessError):
        return None, ''
    return done.returncode, done.stderr.decode('utf-8', 'replace')


def duration(path, ffmpeg, timeout=30):
    _, text = _ffmpeg([ffmpeg, '-nostdin', '-hide_banner', '-i', path], timeout)
    found = DURATION_RE.search(text)
    return int(found.group(1)) * 3600 + int(found.group(2)) * 60 + float(found.group(3)) if found else None


def sentence_loudness(path, spans, ffmpeg, timeout=120):
    usable = [(start, end) for start, end in spans or () if end - start >= LEVEL_SENTENCE_MS]
    if len(usable) < LEVEL_MIN_SENTENCES:
        return None
    n = min(LEVEL_SENTENCES, len(usable))
    picks = [usable[round(i * (len(usable) - 1) / (n - 1))] for i in range(n)]
    levels = []
    for at in range(0, n, LEVEL_GROUP):
        group = picks[at:at + LEVEL_GROUP]
        cmd = [ffmpeg, '-nostdin', '-nostats', '-hide_banner', '-threads', '1']
        for start, end in group:
            cmd += ['-ss', f'{start / 1000:.3f}', '-t', f'{(end - start) / 1000:.3f}', '-i', path]
        chain = ';'.join(f'[{i}:a:0]ebur128=framelog=verbose[m{i}]' for i in range(len(group)))
        chain += ';' + ''.join(f'[m{i}]' for i in range(len(group))) + f'concat=n={len(group)}:v=0:a=1'
        code, text = _ffmpeg(cmd + ['-filter_complex', chain] + AUDIO_ONLY + ['-f', 'null', '-'], timeout)
        if code != 0:
            return None
        levels += [float(value) for value in SENTENCE_LEVEL_RE.findall(text)]
    levels = [value for value in levels if value > -70]
    return statistics.median(levels) if len(levels) >= LEVEL_MIN_SENTENCES else None


def loudness(path, seconds, ffmpeg, spans=None, timeout=120, fell_back=None):
    if spans:
        value = sentence_loudness(path, spans, ffmpeg, timeout)
        if value is not None:
            return value
        if fell_back:
            fell_back()
    n, length = LOUDNESS_WINDOWS, LOUDNESS_SECONDS
    if not seconds or seconds <= 0:
        seconds = duration(path, ffmpeg)
    if not seconds or seconds <= 0:
        return None
    cmd = [ffmpeg, '-nostdin', '-nostats', '-hide_banner', '-threads', '1']
    if seconds > 2 * n * length:
        for i in range(n):
            cmd += ['-ss', f'{seconds * (0.03 + 0.94 * i / (n - 1)):.1f}', '-t', str(length), '-i', path]
        chain = ''.join(f'[{i}:a:0]' for i in range(n)) + f'concat=n={n}:v=0:a=1,ebur128=framelog=verbose'
    else:
        cmd += ['-i', path]
        chain = '[0:a:0]ebur128=framelog=verbose'
    code, text = _ffmpeg(cmd + ['-filter_complex', chain] + AUDIO_ONLY + ['-f', 'null', '-'], timeout)
    found = LOUDNESS_RE.search(text[text.rfind('Summary:'):]) if 'Summary:' in text else None
    if code != 0 or not found:
        return None
    value = float(found.group(1))
    return value if value > -70 else None


def chapter_of(chapters, start_ms):
    at = 0
    for i, chapter in enumerate(chapters):
        if chapter['start_ms'] <= start_ms:
            at = i
    return at


# A heading as a chapter's first lines read it out and as its title writes it: 第三章 and 第3章 are one
HEAD_NUMBER = re.compile(r'第([0-9〇零一二三四五六七八九十百]+)([章話部幕節])')
HEAD_WORD = re.compile(r'プロローグ|エピローグ|序章|終章|あとがき|幕間|間章|断章|番外編|インタールード')
KANJI_DIGITS = {'〇': 0, '零': 0, '一': 1, '二': 2, '三': 3, '四': 4, '五': 5, '六': 6, '七': 7, '八': 8, '九': 9}
# The first lines of a chapter that may read its heading out
HEAD_LINES = 3


def _plain(text):
    return ''.join(ch for ch in unicodedata.normalize('NFKC', text or '') if unicodedata.category(ch)[0] in 'LN')


def _number(digits):
    if digits.isdigit():
        return int(digits)
    total = now = 0
    for ch in digits:
        if ch in KANJI_DIGITS:
            now = KANJI_DIGITS[ch]
        else:
            total += (now or 1) * (10 if ch == '十' else 100)
            now = 0
    return total + now


def _heads(plain):
    found = {f'{_number(n)}{kind}' for n, kind in HEAD_NUMBER.findall(plain)} | set(HEAD_WORD.findall(plain))
    return found, HEAD_WORD.sub('', HEAD_NUMBER.sub('', plain))


def reads_title(title, text):
    plain = _plain(text)
    heard = _heads(plain)[0]
    for part in (title or '').split('/'):
        heads, rest = _heads(_plain(part))
        if (heads and heads <= heard) or (len(rest) >= 4 and rest in plain):
            return True
    return False


def first_lines(rows):
    out, taken = {}, {}
    for chapter, line in rows:
        if taken.get(chapter, 0) < HEAD_LINES:
            out[chapter] = out.get(chapter, '') + line
            taken[chapter] = taken.get(chapter, 0) + 1
    return out


def shifted_titles(chapters, firsts):
    titles = [chapter['title'] for chapter in chapters]
    if len(titles) < 3 or all(_heads(_plain(t)) == ({f'{i + 1}章'}, '') for i, t in enumerate(titles)):
        return None
    own = early = 0
    for i, text in firsts.items():
        if not 0 <= i < len(titles):
            continue
        mine, before = reads_title(titles[i], text), i > 0 and reads_title(titles[i - 1], text)
        own += mine and not before
        early += before and not mine
    if own or not early:
        return None
    return [titles[0]] + titles[:-2] + ['/'.join(t for t in titles[-2:] if t)]
