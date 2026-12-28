import difflib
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
# A cue closed by it too (＊さあ行こう＊) is a show's lyric or thought, not the model's (_own_words).
OWN_MARK = '＊'
# The two marks of a book-synced subtitle, measured on 1,728 such files against 6,522 show files:
# the lowest audiobook has 7.5% of its cues ending in a touten, the highest show 1.6%.
COMMA_SHARE = 0.04
COMMA_MIN_CUES = 100
AUDIOBOOK, SHOW, UNSURE = 'audiobook', 'show', 'unsure'

# Text no voice says in its time (a colophon, a list of notes the model dropped on one cue).
UNSPOKEN_MIN_CHARS = 30
UNSPOKEN_CHARS_PER_SECOND = 20.0
# Such a cue in the middle of the book is the book's text, squeezed by the aligner: it is kept as a
# row of its own, found by search, with no audio of its own (its time holds other words). At the
# book's edges (its first 1% and last 3%, by the subtitle's last time) it is credits, a contents page
# or a URL, and stays out, as does one with a ＊ inside (the model's words).
EDGE_HEAD = 0.01
EDGE_TAIL = 0.03
# Past LATE_PLACE of the book, such a cue with none of LATE_MARKS is a word index, not story: it stays out
LATE_PLACE = 0.9
LATE_MARKS = '、，,。！？!?」』…'
# A row's `own`: 0 the book's words, timed; 1 the model's words (a ＊ cue); TEXT_ONLY the book's words
# with no time of their own
TEXT_ONLY = 2
# The author's profile and what is left of the publisher's page, at the book's end (end_matter): what is said there is often
# something else, so the row is shown and played, and no search finds it
END_MATTER = 3
# A sentence ends at its punctuation or at a closing quote; a pause or a long run ends a row too.
SENTENCE_END = re.compile(r'(?:[。！？!?][」』）)〉》”’]*|[」』])$')
PAUSE_MS = 2000
ROW_MAX_MS = 30000

# A fraction of any width, read as the decimal it is (as the subtitle indexer reads it)
TIME = re.compile(r'(-?\d+(?:\s*:\s*-?\d+){2,3})\s*[,.]\s*(-?)(\d+)')
TIMECODE = re.compile(TIME.pattern + r'\s*-->\s*' + TIME.pattern)
# A subtitle named like the audio, with at most a language or tool suffix (Book.ja.srt beside Book.m4b).
SUFFIX_RANK = {s: i for i, s in enumerate(('', 'ja', 'ak', 'ae', 'av', 'as', 'az', 'ab'))}


def _ms(colons, sign, fraction):
    parts = [int(p) for p in re.split(r'\s*:\s*', colons)][-3:]
    whole = (parts[0] * 60 + parts[1]) * 60 + parts[2]
    return whole * 1000 + int((sign or '') + fraction.ljust(3, '0')[:3])


def cues(text):
    out, body, span, gap = [], [], None, False

    def close():
        if span is not None:
            line = ''.join(body).strip()
            if line:
                out.append((span[0], span[1], line))

    for raw in text.splitlines():
        line = raw.strip()
        match = TIMECODE.search(line)
        if match:
            # A number is the next cue's index only right above its timecode, no blank line between
            if body and body[-1].isdigit() and not gap:
                body.pop()
            close()
            g = match.groups()
            span, body, gap = (_ms(*g[:3]), _ms(*g[3:])), [], False
        elif line and span is not None:
            body.append(line)
            gap = False
        elif not line:
            gap = True
    close()
    return out


def _own_words(line):
    return line.startswith(OWN_MARK) and not (len(line) > 1 and line.endswith(OWN_MARK))


def shape(rows):
    count = len(rows)
    own = sum(1 for _, _, line in rows if _own_words(line))
    comma = sum(1 for _, _, line in rows if line.endswith('、')) / count if count else 0.0
    return count, own, comma


def kind(rows):
    count, own, comma = shape(rows)
    marks = (own > 0) + (count >= COMMA_MIN_CUES and comma >= COMMA_SHARE)
    return (SHOW, UNSURE, AUDIOBOOK)[marks]


def mid_book(start, end, last):
    return start >= EDGE_HEAD * last and end <= (1 - EDGE_TAIL) * last


def word_index(start, line, last):
    return start > LATE_PLACE * last and not any(ch in LATE_MARKS for ch in line)


def spoken(start, end, line):
    seconds = max(0.001, (end - start) / 1000)
    return len(line) < UNSPOKEN_MIN_CHARS or len(line) / seconds <= UNSPOKEN_CHARS_PER_SECOND


def cue_length(line):
    return len(_cue_text(line))


def said_too_fast(start, end, line):
    return cue_length(line) / max(0.001, (end - start) / 1000) > UNSPOKEN_CHARS_PER_SECOND


# A Latin word the cues cut in two: one cue ends in Latin letters, the next begins with a small one.
# The cut is mended only when the whole word stands elsewhere in the same subtitle: on the 744 such
# cuts of a large library that sign was never wrong, where "inside brackets" was wrong twice.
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
# The longest silence a mended cut may hold (_runs_on aside): a longer one, inside a quote, often hides words the
# subtitle lacks. _runs_on has no such bound, only its line's ROW_MAX_MS: of the 21 seams over it
# that it joins in a large library, Whisper heard the line's own words in 17, the subtitle's times off.
JOIN_GAP_MS = 4000


# A book whose subtitle kept a space where each furigana stood (職員室 の扉 の前, 届 く): twelve
# spaces or more between a kanji and hiragana, and two or more in every thousand lines. A book with
# a few numbered notes or verse breaks has fewer, and its spaces are meant. In such a book a
# half-width space between two Japanese characters goes, and one beside a Latin letter or a digit
# stays (12 月22 日, many a slip).
GAP_BOOK_MIN = 12
GAP_BOOK_PER_1000 = 2
GAP_SIGN = re.compile('(?<=[㐀-鿿豈-﫿々〆]) (?=[ぁ-ゟ])')
_JAPANESE = 'ぁ-ゟァ-ヿー㐀-鿿豈-﫿々〆〇、。！？「」『』（）〈〉《》【】…‥―─・＝'
GAP = re.compile('(?<=[' + _JAPANESE + ']) +(?=[' + _JAPANESE + '])')
# A space after a pause the text writes, before the words that follow it (そのとき──　誰かが); one
# between two such marks stays (──　──), so each keeps its count as a pause (audiobook_voice), and
# so does one before letters spaced out one by one (──　マ　ジ　か　よ). A single dash is no pause:
# it closes a subtitle or a name (─灰色の城─　山田), so its space stays.
# ? and ! after a closing mark and a space (「えっ」 ?!): full-width in the splitting text too, its
# space kept, as the shown text has them, so the two still line up (audiobook_indexer.analyze_tokens).
CLOSER_MARKS = re.compile('(?<=[」』）〉》】〟])([ 　]+)([?!]+)')
AFTER_PAUSE = re.compile('(?:(?<=[…‥])|(?<=――))[ 　]+(?=[^…‥―─ 　](?![ 　]))')
# A space inside a word (鯱　鉾ばらず, 帝　国): between two kanji, where Sudachi reads one known word
# across it once it goes (mode C, not a name), a word that begins and ends where the line's own words
# do. Letters spaced out one by one (天　下　一) are not, nor a space beside kana (ゴク　ゴク, a rhythm).
# Joined only in a book with the habit (WORD_GAP_*): a person's name 林 道 reads as the word 林道
# too, and one line cannot tell them apart.
WORD_GAP = re.compile('(?<=[㐀-鿿豈-﫿々〆])[ 　]+(?=[㐀-鿿豈-﫿々〆])')
WORD_GAP_MIN = 4
WORD_GAP_PER_1000 = 0.65
WORD_GAP_WORDS = 2
# Sudachi reads at most about 49,000 bytes at once; a longer line is read around each space alone
WORD_GAP_WINDOW = 400


def ruby_gap_book(texts):
    hits = sum(len(GAP_SIGN.findall(t)) for t in texts)
    return bool(texts) and hits >= GAP_BOOK_MIN and hits * 1000 >= GAP_BOOK_PER_1000 * len(texts)


def word_gaps(text, tokenize):
    found, whole, long = [], None, len(text.encode('utf-8')) >= 40000
    for m in WORD_GAP.finditer(text):
        a, b = m.start(), m.end()
        if (a >= 2 and text[a - 2] in ' \u3000') or (b + 1 < len(text) and text[b + 1] in ' \u3000'):
            continue
        lo, hi = (max(0, a - WORD_GAP_WINDOW), min(len(text), b + WORD_GAP_WINDOW)) if long else (0, len(text))
        at = a - lo
        span = next((t for t in tokenize(text[lo:a] + text[b:hi]) if t.begin() < at < t.end()), None)
        if span is None or span.is_oov() or span.part_of_speech()[1] == '固有名詞':
            continue
        if long or whole is None:
            whole = {p for t in tokenize(text[lo:hi]) for p in (t.begin(), t.end())}
        cuts = {p if p <= at else p - (b - a) for p in whole}
        if span.begin() in cuts and span.end() in cuts:
            found.append((a, b, span.surface()))
    return found


def word_gap_book(places, lines):
    return (len(places) >= WORD_GAP_MIN and len(places) * 1000 >= WORD_GAP_PER_1000 * lines
            and len({word for _, _, word in places}) >= WORD_GAP_WORDS)


def close_word_gaps(shown, spaced, gaps):
    if not gaps:
        return shown, spaced
    where, j = [], 0
    for ch in shown:
        while j < len(spaced) and spaced[j] != ch and spaced[j] in ' \u3000':
            j += 1
        if j >= len(spaced) or spaced[j] != ch:
            where = None
            break
        where.append(j)
        j += 1
    out_shown, out_spaced = shown, spaced
    for a, b, _ in reversed(gaps):
        out_shown = out_shown[:a] + out_shown[b:]
        if where is not None:
            out_spaced = out_spaced[:where[a]] + out_spaced[where[b - 1] + 1:]
    if where is None:
        out_spaced = out_shown
    return out_shown, out_spaced


def tidy(text, gaps=False, breaks=False):
    from aobana.utils import AUDIO_STR_REPLACEMENTS, audio_dashes, audio_marks, replace_until_fixed
    text = audio_dashes(audio_marks(text))
    if gaps:
        text = GAP.sub('', text)
    # The marks again once the spaces have gone: 」 ?! is 」?! only after
    if breaks:
        rules = [r for r in AUDIO_STR_REPLACEMENTS if r[0].replace(' ', '').replace('\u3000', '') != r[1]]
        text = audio_marks(replace_until_fixed(text, rules, False))
        return CLOSER_MARKS.sub(lambda m: m.group(1) + audio_marks('。' + m.group(2))[1:], text)
    text = replace_until_fixed(text, AUDIO_STR_REPLACEMENTS, False)
    return audio_marks(AFTER_PAUSE.sub('', text))


def _cue_text(line):
    return line.lstrip(OWN_MARK).strip() if _own_words(line) else line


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


# A row that is full is cut at its longest silence, not where the seconds ran out: LONG_MIN_MS at least stay in it, and a
# cue that ends in 、 or 。 is a better place than another. A cue that only opens what the next one says ends no row
LONG_MIN_MS = 8000
LONG_COMMA_MS = 400
OPENS_ONLY = re.compile('(?:^|[^ぁ-ゟ])[【《〈［（(「『][^】》〉］）)」』]{0,6}$')


# The two signs around a cut that stand inside one word, number or dash
ONE_WORD = re.compile('[ァ-ヿ]{2}|[0-9０-９A-Za-zＡ-Ｚａ-ｚ.．-]{2}|[―—─…‥]{2}|.[ぁぃぅぇぉっゃゅょー]')


def _long_cut(cues, after):
    best, at = -1, len(cues)
    for n in range(len(cues), 0, -1):
        line, coming = cues[n - 1][2], cues[n] if n < len(cues) else after
        if cues[n - 1][1] - cues[0][0] < LONG_MIN_MS:
            break
        score = max(0, coming[0] - cues[n - 1][1]) + LONG_COMMA_MS * (line[-1:] in '、，,。）') - 2 * PAUSE_MS * bool(
            OPENS_ONLY.search(line) or coming[2][:1] in '（(' or ONE_WORD.fullmatch(line[-1:] + coming[2][:1]))
        if score > best:
            best, at = score, n
    return at


# The end of the sentence before, at the start of the next cue (待って！！ | 」「わ、分かった…」)
STRAY_END = re.compile('[。！？!?]?[」』]+|。')


def sentences(rows, chapters=None, heads=frozenset()):
    pieces, left_out, cur = [], 0, None

    def close(why, after=None):
        nonlocal cur
        if cur is not None:
            stay = _long_cut(cur, after) if after else len(cur)
            pieces.append(Piece(cur[:stay], False, why))
            cur = cur[stay:] or None

    kept = []
    last = max((end for _, end, _ in rows), default=0)
    page, talk = end_page(rows)
    matter = end_matter(rows, chapters or (), page)
    for n, (start, end, line) in enumerate(rows[:talk]):
        own = _own_words(line)
        if n in page:
            # What no voice had time for stays out whole
            line = before_page(line) if spoken(start, end, _cue_text(line)) else ''
            if not _cue_text(line):
                left_out += 1
                continue
        line = _cue_text(line)
        if not line or end <= start:
            left_out += 1
            continue
        if not spoken(start, end, line):
            if own or OWN_MARK in line or not mid_book(start, end, last) or word_index(start, line, last):
                left_out += 1
                continue
            own = TEXT_ONLY
        shut = STRAY_END.match(line)
        if shut and kept and not own and not kept[-1][3] and kept[-1][2][-1:] not in '。」』':
            kept[-1] = (*kept[-1][:2], kept[-1][2] + shut.group(), *kept[-1][3:])
            line = line[shut.end():]
            if not line:
                continue
        kept.append((start, end, line, own, n))
    for start, end, line, own, n in kept:
        if own == TEXT_ONLY:
            close('text')
            pieces.append(Piece([(start, end, line, n)], TEXT_ONLY, 'text'))
            continue
        if own:
            close('own')
            pieces.append(Piece([(start, end, line, n)], True, 'own'))
            continue
        if cur is not None and (cur[-1][3] in matter) != (n in matter):
            close('matter')
        if cur is not None:
            first, last = cur[0][0], max(c[1] for c in cur)
            if start < first:
                close('order')
            elif start - last > PAUSE_MS:
                close('pause' if end - first <= ROW_MAX_MS else 'long')
            elif end - first > ROW_MAX_MS:
                close('long', (start, end, line))
        cur = (cur or []) + [(start, end, line, n)]
        if SENTENCE_END.search(line):
            close('end')
        elif n in heads:
            close('head')
    close('end')
    rushed = {n for n, (start, end, line) in enumerate(rows) if said_too_fast(start, end, line)}
    chapters = chapters or [{'start_ms': 0}]
    out = _mend(pieces, whole_words(rows), chapters, rushed)
    for piece in out:
        if piece.cues[0][3] in matter:
            piece.own = END_MATTER
    return [p.row() for p in out] + _talk_rows(rows, talk, chapters), left_out


# A row that ends in 」 though its sentence goes on: a title or a word quoted, then its particle
# within CASE_GAP_MS, a breath's silence (題名『…』 | は熱狂的…). In front of hiragana は or で may be a word's own first letter, and が、 and で、 open a sentence
CASE_GAP_MS = 2000
AFTER_QUOTE = re.compile('を|は(?!、と)(?=[、ァ-ヺ㐀-鿿々0-9０-９A-Za-zＡ-Ｚａ-ｚ「『（《〈【])|[にの](?=[、ァ-ヿ㐀-鿿々0-9０-９A-Za-zＡ-Ｚａ-ｚ「『（《〈【])'
                         '|[がで](?=[ァ-ヺ㐀-鿿々0-9０-９A-Za-zＡ-Ｚａ-ｚ「『（《〈【])|とか(?=[「『])'
                         '|など|だの|ではな[いく]|ばかり|まで(?!も)|には(?![はっ])|、|[くぐ]らい(?![ぁ-ゟ]*[！!])|みたい(?=[なにだでをがはもの、])'
                         '|なんて(?=[ァ-ヺ㐀-鿿々])(?!日|奴|人|女|男|顔|声|目|凄|酷|美|素|可|馬|阿|大|小|長|短|多|少|高|低|強|弱|良|悪|早|遅|広|狭|深|浅|重|軽|熱|冷|暗|明|甘|辛|痛|怖|恐|悲|嬉|楽|面|不|奇|変|妙|珍|無|失|綺|優|残|事|言葉|バカ)')
# Or a speech, and the words that say whose it is (「行こう」 | と彼は言った。): と, という, って. Not a word that only begins
# with と (とうとう, とにかく), nor と that opens a sentence of its own (と、その時…)
SAID = re.compile(
    'って(?!いうか|か[、。])|と(?!'
    # a word of its own
    'う(?:とう|に|て|ぶん)|に(?:かく|も)|り(?:あえ|わけ|な|つ|も|と|す)|っ(?:て|さ|く|つ|ぽ|と)|つ(?:ぜん|じょ|と)|こ(?:ろ|と)|た[んと]|ち[のゅ]|が[っめ]|じ[るたま]'
    '|も(?:あれ|かく|すれ|に|だち|ども|こ|み|よ|え|る)|ど[めのろくけ]|ほほ|なえ|び(?:っ|き|ら|こ|か|[出上降])|く[にべとい]|し(?:ょ|より|を|ま)|き(?:どき|おり|たま|に|々|折|として|め)|お[りくか]'
    '|ても|ん|ろ|まれ|まど|めど|ー|るに|かく|ばっち|ぼ|ぎれ|げ|ぐろ|さか|て|なり'
    # words that open a sentence
    '|はいえ|同時|いう(?:か|わけで|こと[では]、)|いっても、|(?:なる|する)と|(?:なれ|すれ)ば'
    '|[、，]?[ 　]*(?:ある(?![。、」])|その(?:[時瞬刹直途際]|とき|とたん)|そこ[でへに]|突然|突如|急に|不意|ふい|ふと|いきなり|次の|ここで|今度|同時|途端|とたん|横から|背後|後ろ|後から|隣))')


# The publisher's page at a book's end (its address, copyright and contact lines): no voice reads it, and the aligner
# spread it over whatever is said there. A title with its printing's date stays: the narrator says that.
PAGE_FROM = 0.93
PAGE = re.compile(r'ISBN|[Ⓒ©]|\(C\)|無断[でに転複]|第三者(?:に|への)譲渡|底[ 　]*本(?:[ 　：:２]|発行|$)|電子書籍(?:版[ 　]*(?:ver|発行)|は|の全部|の内容|購入時)|発行(?:者|人|所|元)'
                  r'|編[ 　]*集[ 　]*人|印刷所|製本所|株式会社|〒|https?:|www\.|\.co[m.]|お問い合わせ|カスタマー|サポートは|年末年始|公衆送信|違法行為'
                  r'|関連法|著作権法|処罰され|もとづいて制作し|ご明記|Japanese text only|転載等|規約により|にもとづきます|一切関係ありません|お答えできない|表示の差|製品版の|ご注意本|無償にかかわら|メールアドレス|営業）')
# One of these makes it that page: an address or a web page alone may be the book's own
PAGE_CORE = re.compile(r'ISBN|[Ⓒ©]|\(C\)|無断[でに転複]|第三者(?:に|への)譲渡|電子書籍|発行(?:者|人|所|元)|もとづいて制作し|底[ 　]*本[ 　]*[：:]')
# Of a cue with one of them, the author's profile or thanks, which the voice does read
PAGE_NOT = re.compile('感謝|ありがと|御礼|お礼|皆様|みなさま|皆さ|おかげ|くださっ|応援|ございま|思いま|生まれ|出身|在住|受賞|デビュー|好きな|卒業|著者紹介|基づいて[制製]作')
# The author's thanks may name a web address or a company: what is read out up to the last of them is the afterword
THANKS = re.compile('感謝|ありがと|謝辞|御礼|お礼|編集様|よろしくお願い|頑張りたい')
# Alone it may open the publisher's own message (ありがとうございます。ぜひ感想をお聞かせください。)
BARE_THANKS = re.compile('ありがとうございま(?:す|した)[。！]?')
PAGE_NEAR_MS = 60000
# Between two cues of the page this many others are its pieces; after it so many cues of plain text say the book goes on
PAGE_PIECES = 3
PAGE_PLAIN_MAX = 15
# The narrator names the audiobook when the book is over; what is said after it, to the end, is the narrators' own talk
# where that is more than a closing word: one row, FREE_TALK, that no search finds.
ANNOUNCED = re.compile('本オー?ディオ|^＊オーディオブックは')
FREE_TALK = 'フリートーク'
TALK_MIN_CUES = 12
TALK_MIN_MS = 60000
# The narrators speak of the recording and the work; a bonus story read after the announcement does not, and stays
TALK_WORDS = re.compile('演じ|収録|朗読|担当|読ませて|読んで|感想|聴い|聞いて|お聞き|声優|キャラ|台本|皆さん|みなさん|皆様|楽しん|作品|セリフ|アフレコ'
                        '|録[らりっ]|えーと|ですけど|ですよね|ですかね|と思います|と思いまし|させていただ')
TALK_SHARE = 0.06


def _after_thanks(rows, page):
    first = min(page, default=len(rows))
    said = [n for n in range(first + 1, len(rows))
            if n not in page and THANKS.search(rows[n][2]) and not _own_words(rows[n][2])]
    return 0 if all(BARE_THANKS.fullmatch(rows[n][2].strip()) for n in said) else said[-1] + 1


def end_page(rows):
    last = max((end for _, end, _ in rows), default=0)
    first = next((n for n, row in enumerate(rows) if row[0] > PAGE_FROM * last), len(rows))
    own = {n: _own_words(rows[n][2]) for n in range(first, len(rows))}
    signs = {n: set(PAGE.findall(rows[n][2])) for n in own if not PAGE_NOT.search(rows[n][2])}
    signs = {n: found for n, found in signs.items() if found}
    page = {n for n, found in signs.items()
            if len(found) > 1 or any(m != n and abs(rows[m][0] - rows[n][0]) <= PAGE_NEAR_MS for m in signs)}
    plain = [n for n in own if not own[n] and n not in signs and not PAGE_NOT.search(rows[n][2]) and len(rows[n][2]) >= 8]
    page = {n for n in page if sum(m > n for m in plain) <= PAGE_PLAIN_MAX}
    if not any(PAGE_CORE.search(rows[n][2]) for n in page):
        return set(), None
    said = _after_thanks(rows, page)
    page = {n for n in page if n >= said or PAGE_CORE.search(rows[n][2])}
    book = [n for n in own if not own[n]]
    at = {n: i for i, n in enumerate(book)}
    known = sorted(n for n in page if n in at)
    for a, b in zip(known, known[1:]):
        between = book[at[a] + 1:at[b]]
        if len(between) <= PAGE_PIECES and not any(PAGE_NOT.search(rows[n][2]) or DATE_SAID.search(rows[n][2]) for n in between):
            page.update(between)
    talk = next((n for n in own if own[n] and ANNOUNCED.search(rows[n][2])), None)
    if talk is not None:
        said = [rows[n][2] for n in range(talk, len(rows)) if own[n] and n not in page]
        if (last - rows[talk][0] < TALK_MIN_MS or len(said) < TALK_MIN_CUES
                or sum(bool(TALK_WORDS.search(line)) for line in said) < TALK_SHARE * len(said)):
            talk = None
    return page, talk


# The end of a sentence of the page itself, or of its line about fiction
PAGE_TAIL = re.compile('禁止します。|譲渡する|フィクションです。|使用することはできません。|^.{0,12}(?:できません|いただきます|あります|送ってください)[。！]')


def before_page(line):
    sign = PAGE.search(line)
    head = line[:sign.start()] if sign else ''
    if sign and sign.group().startswith('底') and LETTER.search(head) and not DATE_SAID.search(head):
        return head
    ends = [m.end() for m in re.finditer('[。！？!?][」』）]*', head)]
    kept = head[:ends[-1]] if ends and ends[-1] >= 6 else ''
    return '' if PAGE_TAIL.search(kept) else kept


# A title with the date it was printed, or the date alone
DATE_SAID = re.compile('[0-9０-９〇一二三四五六七八九十][ 　]*日[ 　]*(?:.{0,8}(?:発行|初版|刷))?$')


# A chapter of the audio that is only these, by its title (著者紹介/奥付)
END_PART = re.compile('(?:著者|作者)(?:紹介|略歴|プロフィール)|奥付')
# One longer than this holds more than its title says (an afterword, a whole last chapter), and so does one with that heading
END_PART_MAX_MS = 120000
AFTERWORD = re.compile('[＊ 　]*(?:あとがき|後書き|解説)[ 　]*$')


def end_matter(rows, chapters, page):
    last = max((end for _, end, _ in rows), default=0)
    spans = []
    for n, chapter in enumerate(chapters):
        start, end = chapter['start_ms'], chapters[n + 1]['start_ms'] if n + 1 < len(chapters) else last
        parts = re.split('[/／・]', (chapter.get('title') or '').strip())
        if (start > last / 2 and end - start <= END_PART_MAX_MS and all(END_PART.fullmatch(part.strip()) for part in parts)
                and not any(start <= row[0] < end and AFTERWORD.match(row[2]) for row in rows)):
            spans.append((start, end))
    said = _after_thanks(rows, page)
    first = min((n for n in page if n >= said), default=len(rows))
    return {n for n, (start, _, line) in enumerate(rows)
            if any(a <= start < b for a, b in spans) or (n > first and not _own_words(line))}


def _talk_rows(rows, talk, chapters):
    out = []
    for start, end, _ in rows[talk:] if talk is not None else ():
        if out and chapter_of(chapters, out[-1][0]) == chapter_of(chapters, start):
            out[-1] = (out[-1][0], max(out[-1][1], end), FREE_TALK, True)
        elif end > start:
            out.append((start, end, FREE_TALK, True))
    return out


class Piece:

    def __init__(self, cues, own, why):
        self.cues, self.own, self.why = cues, own, why
        self.start, self.end = cues[0][0], max(c[1] for c in cues)
        self.text = ''.join(c[2] for c in cues)

    def row(self):
        return self.start, self.end, self.text, self.own


# No word begins with a small kana or ー: the pause stands inside one (ひるがえ | った), and っ goes on in た, て, ち or と
WORD_ON = re.compile('[ぁぃぅぇぉゃゅょァィゥェォャュョッ]|っ(?!て)|ー(?!ー)')
WORD_CUT = re.compile('[ぁ-ゟ㐀-鿿]っ$')
WORD_REST = re.compile('[たてちと]')


def _mend(pieces, words, chapters, rushed=frozenset()):
    out = []
    i = -1
    while i + 1 < len(pieces):
        i += 1
        piece = pieces[i]
        prev = out[-1] if out else None
        if prev is None or piece.own or prev.own == TEXT_ONLY or chapter_of(chapters, prev.start) != chapter_of(chapters, piece.start):
            out.append(piece)
            continue
        last, first = prev.cues[-1], piece.cues[0]
        tail, head = LATIN_TAIL.search(last[2]), LATIN_HEAD.match(first[2])
        near = piece.start - prev.end <= JOIN_GAP_MS and prev.why != 'head'
        cut_word = (near and prev.why != 'order' and first[3] == last[3] + 1 and tail and head
                    and tail.group() + head.group() in words)
        stack = _open_brackets(prev.text) if prev.why == 'pause' and not prev.own else None
        in_quote = (near and bool(stack) and _closes(stack, piece.text)
                    and LETTER.search(prev.text) and LETTER.search(piece.text)
                    and first[3] == last[3] + 1 and prev.cues[0][3] - 1 not in rushed)
        in_word = (prev.why in ('pause', 'long') and not prev.own and first[3] == last[3] + 1
                   and (WORD_ON.match(piece.text) and prev.text[-1:] not in '、。，…―—' or WORD_CUT.search(prev.text) and WORD_REST.match(piece.text)))
        if (cut_word or in_quote or in_word) and piece.end - prev.start <= ROW_MAX_MS:
            out[-1] = Piece(prev.cues + piece.cues, False, piece.why)
        elif (prev.why == 'end' and not prev.own and prev.text[-1:] in '」』' and 0 <= piece.start - prev.end <= CASE_GAP_MS
              and first[3] == last[3] + 1 and (AFTER_QUOTE.match(piece.text) or SAID.match(piece.text)) and _open_brackets(prev.text) == []
              and piece.end - prev.start <= ROW_MAX_MS):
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


def refuse_no_cue(files):
    for path in files:
        with open(path, 'rb') as handle:
            text, _ = subtitle_input.decode_bytes(handle.read())
        if text.strip():
            raise subtitle_input.SubtitleInputError('unsupported', 'Unrecognized subtitle format')


def is_audio(name):
    return not name.startswith('._') and name.lower().endswith(AUDIO_EXTENSIONS)


def candidates(audio_name, names):
    return list(_by_stem(names).get(os.path.splitext(audio_name)[0], ()))


def _by_stem(names):
    found = {}
    for name in names:
        base, ext = os.path.splitext(name)
        if ext.lower() not in TEXT_EXTENSIONS or name.startswith('._'):
            continue
        found.setdefault(base, []).append((0, '', name))
        stem, dot, suffix = base.rpartition('.')
        if dot:
            suffix = suffix.lower()
            found.setdefault(stem, []).append((SUFFIX_RANK.get(suffix, len(SUFFIX_RANK)), suffix, name))
    return {stem: [name for _, _, name in sorted(rows)] for stem, rows in found.items()}


def pairs(names):
    audio = sorted(n for n in names if is_audio(n))
    texts = sorted(n for n in names if n.lower().endswith(TEXT_EXTENSIONS) and not n.startswith('._'))
    if len(audio) == 1 and len(texts) == 1:
        return [(audio[0], texts)]
    found = _by_stem(names)
    return [(name, list(found.get(os.path.splitext(name)[0], ()))) for name in audio]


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
# A name that ends in a number, a space or none before it: `庭師と猫2`, `猫の宿 03`
_LOOSE_NUMBER = re.compile(r'^(.*?)[ 　]*([0-9０-９]+)$')
# A mark that is a number alone (`[01]`): a pack's order in a folder, not the store's volume
_LIST_NUMBER = re.compile(r'^[0-9０-９]{1,3}$')
# A number as a name writes a volume's: digits (a decimal too), a Roman numeral as a word or as
# one character (`VIII`, `Ⅱ`); a kanji numeral only after a space (`雨の図書館 二`)
_NUMERAL = (r'[0-9０-９]+(?:[.．][0-9０-９]+)?|[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩⅪⅫ]'
            r'|(?<![A-Za-z])(?=[IVX])X{0,3}(?:IX|IV|V?I{0,3})(?![A-Za-z])')
_KANJI_NUMERAL = r'二十|十[一二三四五六七八九]?|[一二三四五六七八九壱弐参拾]'
_AFTER_NUMBER = r'(?=$|[ 　꞉:：.．\-—―‐－〜～・〔（(［\[〈【])'
# A name's first number that ends a word: `庭師と猫 1 ひみつ…`, `海の国 02꞉ 群青の巻`,
# `銀の船Ⅱ - 帰り道 -`, `坂の上の茶屋 二 春祭り…`, `North∕South Wind(1)`, `ロラン・サーガ(1) 灰色の城`
_NAMED_NUMBERS = (
    re.compile(r'^(.*?[^\s0-9０-９])[ 　]*' + _NUMBER_PREFIX + f'({_NUMERAL})' + _NUMBER_SUFFIX + _AFTER_NUMBER + '(.*)$'),
    re.compile(r'^(.*?\S)(?:[ 　]+|(?<=[~～〜」』）)]))' + f'({_KANJI_NUMERAL})' + _AFTER_NUMBER + '(.*)$'),
    re.compile(r'^(.*?\S)[ 　]*[（(]([0-9０-９]+)[)）](?=$|[ 　])(.*)$'),
    # A number after a space that runs into its Japanese subtitle: `新装版 雨の図書館 2ミナと新しい鍵`,
    # `風の通り道　１旅立ち編` (not `The 1st`)
    re.compile(r'^(.*?\S)[ 　]+([0-9０-９]{1,2})(?=[^\W\d_A-Za-zＡ-Ｚａ-ｚ])(.*)$'),
)
# A subtitle that starts with its volume's number: `１旅立ち編`, `VIII 灯台守の隠しごと`, `二 春祭り…`
_LEAD_NUMBER = re.compile(f'^(?:({_NUMERAL})(?![0-9０-９.．])|({_KANJI_NUMERAL}){_AFTER_NUMBER})')
# What a series' name does not end in (`坂の上の茶屋 ： 1`, `雨の図書館 #01`)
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
    first = volume.split(' ', 1)[0] if volume else ''
    shape = mark_shape(first)
    # A volume that is a part alone (`上`, `中`, `下`: two halves of a book with no number)
    if shape is None and first in PART_RANK:
        return (0, 0.0, (PART_RANK[first],), volume)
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
            # `[5巻・上] 庭師と猫 5 上 届いた手紙`: the part the mark has is not said twice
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
    placed.update(_part_pairs([(key, without_label(title)) for key, title, volume in books
                               if not volume and key not in placed],
                              set(series) | {k for k, _, _, _ in placed.values()}))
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
        if key in out:
            continue
        name = without_label(title)
        lone = None if volume else lone_part_title(name)
        if lone:
            out[key] = (lone, '')
        elif key in listed or name != title:
            out[key] = (name, volume)
    return out


def names_part(title):
    end = _PART_END.search(title)
    return bool(end and end.start())


def lone_part_title(title):
    end = _PART_END.search(title)
    if not end or not end.start():
        return None
    name = title[:end.start()].rstrip(_SPACES + _NAME_TAIL)
    if not name or not _LETTER.search(name) or not _balanced(name):
        return None
    written = f'{name}（{end.group(1)}）'
    return None if written == title else written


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
        # The pair goes wherever it closes: `‐スルー・ザ・ナイト‐〈上〉`, `-after- 灯台守の事件簿`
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


# A part right after a volume's number in a name (`庭師と猫 5 上 届いた手紙`), or at its end
# after a space or in brackets (`銀の船 II　冬の港　上`): the volume's
_PART_AFTER = re.compile(r'^[（(［\[]?(上|中|下|前編|中編|後編)[）)］\]]?(?=$|[ 　])')
# A reading in brackets right after a series' name: kana alone
_READING = re.compile(r'(?<=\S)[（(][ぁ-ゖァ-ヺー・]+[)）]$')
_PART_END = re.compile(r'(?:^|[ 　]+|(?=[（(［\[〈〔【]))[（(［\[〈〔【]?(上|中|下|前編|中編|後編)[）)］\]〉〕】]?$')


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


def _part_pairs(books, made):
    found = {}
    for key, title in books:
        end = _PART_END.search(title)
        if not end or not end.start():
            continue
        name = title[:end.start()].rstrip(_SPACES + _NAME_TAIL)
        if not name or not _LETTER.search(name) or not _balanced(name):
            continue
        found.setdefault(_series_key(name), []).append((key, name, end.group(1)))
    out = {}
    for k, members in found.items():
        if k in made or len({part for _, _, part in members}) < 2:
            continue
        for key, name, part in members:
            out[key] = (k, name, part, '')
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
    if digits.isdecimal():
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


# The silence after a heading read out, on 453 books: a reader waits a second or more after nearly every
# heading. A chapter named after its own first sentence runs on: no silence there, or a comma or a dash
HEAD_PAUSE_MS = 1000
HEAD_CUES = 14
HEAD_RUNS_ON = re.compile(r'[、，,…‥―─—〜～・-][」』]*$')


# A glossary or an index read out: its heading, with HEAD_PAUSE_MS of silence on both sides, then entries. An
# entry comes after a sentence's end and ENTRY_PAUSE_MS: its name, often the name in Latin letters and the
# years, then its text. The name's line ends at the last silence of HEAD_PAUSE_MS inside the name, else at its
# first cue when NAME_PAUSE_MS follows. A glossary may stand in the middle of a book with no chapter of its
# own: it is over once ENTRY_REACH cues pass without an entry, and fewer than ENTRY_MIN entries are none.
GLOSSARY = re.compile(r'(?:索引|用語解説|用語集)$')
GLOSSARY_MAX_CHARS = 20
ENTRY_PAUSE_MS = 1500
NAME_PAUSE_MS = 500
NAME_CUES = 4
ENTRY_REACH = 40
ENTRY_MIN = 10
# What may follow an entry's name before its text: words without hiragana, and the years in brackets
NAME_GOES_ON = re.compile(r'[^ぁ-ゟ]*(?:[（(][^）)]*[)）])?')


def _name_end(rows, n, stop):
    last, more = None, ''
    for k in range(n, min(n + NAME_CUES, stop - 1)):
        line = _cue_text(rows[k][2])
        more += line if k > n else ''
        if SENTENCE_END.search(line) or not NAME_GOES_ON.fullmatch(more):
            break
        silence = rows[k + 1][0] - rows[k][1]
        if not HEAD_RUNS_ON.search(line) and (silence >= HEAD_PAUSE_MS or (k == n and silence >= NAME_PAUSE_MS)):
            last = k
    return last


def glossary_ends(rows, chapters):
    out = set()
    for at in range(1, len(rows) - 1):
        line = rows[at][2].strip()
        if (len(line) > GLOSSARY_MAX_CHARS or not GLOSSARY.search(line)
                or min(rows[at][0] - rows[at - 1][1], rows[at + 1][0] - rows[at][1]) < HEAD_PAUSE_MS):
            continue
        after = next((c['start_ms'] for c in chapters if c['start_ms'] > rows[at][0]), None)
        stop = next((n for n in range(at, len(rows)) if after is not None and rows[n][0] >= after), len(rows))
        found, entry = [], at
        for n in range(at + 1, stop):
            if n - entry > ENTRY_REACH:
                break
            if n > at + 1 and (rows[n][0] - rows[n - 1][1] < ENTRY_PAUSE_MS or not SENTENCE_END.search(rows[n - 1][2])):
                continue
            name = _name_end(rows, n, stop)
            if name is not None:
                found.append(name)
                entry = n
        if len(found) >= ENTRY_MIN:
            out.update([at] + found)
    return out


# Headings no chapter's title gives, each known by the shape of its text and the voice's silence on both sides:
# a number, a date, a line opened by a sign, プロローグ… alone in its cue. A heading begins where a line may
# begin: after a sentence's end, a silence, the model's own words or another heading. The words of a sentence
# never go on after it: a next cue that opens with a particle (GOES_ON) is one, and so is the first word of a
# book's sentence cut by its cues. A shape alone is no heading, nor is a silence alone.
GOES_ON = re.compile(r'[をがはにのでもへと、，。）)」』】〉》]|から|まで|より|って|など|だ|です')
ENDS_OPEN = re.compile(r'(?:[をがはにでもへとや]|(?<!に)て|から|まで|より)$')
# An hour cut from its minutes (12: | 30)
HOUR = re.compile('[0-9０-９][:：]$')
# What the next line opens with, already in this cue: its sign (…作　● | 「題名」), its first word (…する　この | 「…」)
NEXT_BEGUN = re.compile('[ 　](?:[◆◇■□●◎◉▼▽☆♦]|[ぁ-ゟ]{1,4})$')
SIGN_AFTER = '◆◇■□●◎◉▼▽☆♦'
_KANJI_NUMBER = '〇一二三四五六七八九十百'
# (第)(the number)(its counter); 第一 with no counter is a word of a sentence
NUMBER_ALONE = re.compile('(第?)([0-9]{1,3}|[' + _KANJI_NUMBER + ']{1,5}|[IVX]{1,5})([章話部幕節回]?)')
# What follows a number that counts (二 | 百, 15 | ×), and what comes before one that is no heading
COUNTS_ON = re.compile('[（(百千万億兆×÷＋+＝=％%／/・:：]|余[百千万]|[人つ度][はがのをもで目、]')
NUMBER_IN = re.compile('[第、，,・／/×÷＋+＝=:：]$|[。！？!?][―—─]$')
NUMBER_BEFORE_MS = 900
# A number with no neighbour (the one before it or after it in the book) needs a longer silence before it
NUMBER_LONE_MS = 1200
NUMBER_PAUSE_MS = 500
ROMAN = {'I': 1, 'V': 5, 'X': 10}
# The title after a number: the words up to the first silence of TITLE_BREAK_MS, when that is HEAD_PAUSE_MS or
# more. A bare number's needs a book that titles TITLED_SHARE of its numbers, TITLED_MIN at least
TITLE_BREAK_MS = 700
TITLE_CHARS = 45
TITLED_SHARE = 0.5
TITLED_MIN = 3
NUMBER_TITLE = re.compile('(?:第[ 　]*)?(?:[0-9０-９]{1,3}|[' + _KANJI_NUMBER + ']{1,5}|[Ⅰ-Ⅻ])[ 　]*[章話部幕節回]?[ 　]+(?=[^ 　])')
# A word and a number (秘訣３), when the book has the same word with the number before it or after it
SERIES = re.compile('([ぁ-ゟァ-ヿー㐀-鿿々]{2,8})([0-9]{1,2}|[' + _KANJI_NUMBER + ']{1,3})')
SERIES_BEFORE_MS = 1200
SERIES_PAUSE_MS = 900
_DATE_NUMBER = '[0-9０-９〇零一二三四五六七八九十百千元×○]+'
# A date: its year, its month and day (or 上旬), the day of the week, the hour; any of them left out
DATE = re.compile(
    '[〈《（(「『【\\[ 　]*'
    '(?:[^ぁ-ゟ、，。！？「」『』\\s]{0,5}?' + _DATE_NUMBER + '年(?:[ 　]*[（(][^（）()]{1,12}[）)])?[ 　]*)?'
    '(?:(?:' + _DATE_NUMBER + '|[ァ-ヿ㐀-鿿]{1,3})月(?:[ 　]*[（(［][^（）()］]{1,8}[）)］])?'
    '[ 　]*(?:' + _DATE_NUMBER + '日|某日|[上中下初]旬|初頭|末日?)?)?'
    '(?:[ 　]*[（(［]?[月火水木金土日](?:曜日?)?(?:・祝日?)?[）)］]?)?'
    '(?:[ 　]*(?:午前|午後|早朝|深夜|未明)?[ 　]*' + _DATE_NUMBER + '(?:[:：]' + _DATE_NUMBER + '|時(?:' + _DATE_NUMBER + '分|半)?))?')
# What makes it a heading's date and not a word (一年, 四月ちゃん): two of its parts, or an era before the year
DATE_WHOLE = re.compile(
    _DATE_NUMBER + '年.*' + _DATE_NUMBER + '月|月[^月]{0,10}(?:' + _DATE_NUMBER + '日|旬|某日|末)'
    '|^[〈《【]?(?!' + _DATE_NUMBER + ')[^ぁ-ゟ、。]{1,5}' + _DATE_NUMBER + '年')
# What may stand after the date in its heading: a place, a name (no hiragana but の), or a letter's （AよりBへ）
DATE_PLACE = re.compile('[^ぁ-ゟ、，。．！？!?…‥「」『』]*(?:の[^ぁ-ゟ、，。．！？!?…‥「」『』]+)*[〉》】）)]?|[ 　]*[（(][^（）()。]{1,30}[）)]')
# 年間, 月分, 日目: the number counts, it is no date. And a colophon's lines
DATE_COUNTS = re.compile('[間前後頃月日分目代度]|以来|生まれ|[春夏秋冬]')
COLOPHON = re.compile('発行|会社|初版')
# The rest of a heading after its date, up to the next silence: (港の役所、倉庫・灯台合同会議)
PLACE_LINE = re.compile('[^ぁ-ゟ。．！？!?「」『』]*(?:の[^ぁ-ゟ。．！？!?「」『』]+)*(?:にて)?')
DATE_CHARS = 60
DATE_PAUSE_MS = 780
PLACE_PAUSE_MS = 1100
SIGNS = '◆◇■□●◎◉▼▽★☆♦'
SIGN_CLOSED = re.compile('([' + SIGNS + '])[^' + SIGNS + ']+\\1')
SIGN_CLOSED_PAUSE_MS = 900
# One star may open a name inside a sentence or a list: it makes a heading closed by its own sign, or before ：
SIGNS_CLOSED_ONLY = '★☆'
# A line of a road after a sign's line (静岡県静岡市～愛知県知立市)
ROAD = re.compile('[県府都道市区町村駅].*[～〜].*[県府都道市区町村駅]')
ROAD_PAUSE_MS = 1200
HEAD_ALONE = re.compile('プロローグ|エピローグ|序章|終章|あとがき|まえがき|幕間|間章|断章|番外編|インタールード|謝辞|著者紹介|著者プロフィール')
ALONE_BEFORE_MS = 1500
# These words alone need less silence after them than a title does
ALONE_PAUSE_MS = 700
# A message or a thought in 《》〈〉［］【】 is over at its closing bracket, as a speech is at its 」
MESSAGE = {'》': '《', '〉': '〈', '］': '［', '】': '【'}
# A place's line with no date, right before a speech
SPEECH_PAUSE_MS = 1300
PLACE_BEFORE_MS = 2000
PLACE_CHARS = (6, 40)
KANJI = re.compile('[㐀-鿿]')
# A book that writes ． for 。: this many of its cues end in one after a word
FULL_STOP = re.compile('(?<![0-9０-９A-Za-zＡ-Ｚａ-ｚつ' + _KANJI_NUMBER + '])．$')
FULL_STOPS_MIN = 20


def _roman(letters):
    values = [ROMAN[ch] for ch in letters]
    return sum(-v if v < after else v for v, after in zip(values, values[1:] + [0]))


def heading_number(text):
    text = re.sub('[ 　]', '', text)
    if not text or len(text) > 7:
        return None
    match = NUMBER_ALONE.fullmatch(unicodedata.normalize('NFKC', text))
    if not match or (match.group(1) and not match.group(3)):
        return None
    digits, counter = match.group(2), match.group(3)
    if '①' <= text[0] <= '⑳':
        return ('circled', int(digits))
    if digits[0] in ROMAN:
        return ('roman' + counter, _roman(digits))
    return ('digit' + counter if digits.isdecimal() and digits.isascii() else 'kanji' + counter, _number(digits))


def _neighbours(found):
    out, last = set(), {}
    for n, (kind, value) in found:
        if kind in last and last[kind][1] == value - 1:
            out.update((n, last[kind][0]))
        last[kind] = (n, value)
    return out


class _Cues:

    def __init__(self, rows):
        self.rows = rows
        self.texts = [_cue_text(line).strip() for _, _, line in rows]
        self.own = [_own_words(line) for _, _, line in rows]
        self.gaps = [rows[n + 1][0] - rows[n][1] for n in range(len(rows) - 1)]

    def before(self, n):
        return self.gaps[n - 1] if n else PAUSE_MS + 1

    def begins(self, n, silence, heads):
        if n == 0 or self.own[n - 1] or n - 1 in heads:
            return True
        gap = self.gaps[n - 1]
        return gap > PAUSE_MS or (gap >= silence and bool(SENTENCE_END.search(self.texts[n - 1])))

    def ends(self, n):
        line, after = self.texts[n], self.texts[n + 1]
        return not (self.own[n + 1] or (NEXT_BEGUN.search(line) and not (line[-1:] in SIGN_AFTER and line[:1] == line[-1:])) or (HOUR.search(line) and after[:1].isdecimal()) or HEAD_RUNS_ON.search(line) or ENDS_OPEN.search(line) or GOES_ON.match(after)
                    or (LATIN_TAIL.search(line) and LATIN_HEAD.match(after)))

    def phrase(self, n):
        words = ''
        for k in range(n, min(n + HEAD_CUES, len(self.gaps))):
            if self.own[k]:
                return None
            words += self.texts[k]
            if len(words) > TITLE_CHARS or SENTENCE_END.search(self.texts[k]):
                return None
            if self.gaps[k] >= TITLE_BREAK_MS:
                return None if k > n and heading_number(self.texts[k]) else (k, words)
        return None


def _next_number(title, number):
    match = re.search('[^0-9０-９ 　]([0-9０-９]{1,2})$', title)
    return bool(match) and int(match.group(1)) == number[1] + 1


def number_ends(cues, heads):
    found, read_on = [], {}
    for n, gap in enumerate(cues.gaps):
        if len(cues.texts[n]) > 7 or cues.own[n] or cues.before(n) < NUMBER_BEFORE_MS:
            continue
        number, after = heading_number(cues.texts[n]), cues.texts[n + 1]
        if number is None or GOES_ON.match(after) or COUNTS_ON.match(after) or cues.own[n + 1] or heading_number(after):
            continue
        # ８|十余万, 第|三, ０／|20: the number is part of what comes before; ② in a sentence is its list
        if n and not cues.own[n - 1] and (heading_number(cues.texts[n - 1]) or NUMBER_IN.search(cues.texts[n - 1])
                                          or (number[0] == 'circled' and not cues.begins(n, NUMBER_BEFORE_MS, heads))):
            continue
        if gap < NUMBER_PAUSE_MS:
            # Read in one breath with its title (十九 | 灰色の城): the line ends after the title alone
            title = cues.phrase(n + 1)
            if (cues.before(n) <= PAUSE_MS or number[0] == 'circled' or not title or cues.gaps[title[0]] < HEAD_PAUSE_MS
                    or not cues.ends(title[0]) or heading_number(cues.texts[title[0]])):
                continue
            read_on[n] = title[0]
        found.append((n, number))
    near = _neighbours(found)
    out, titles = {end for n, end in read_on.items() if n in near}, {}
    found = [(n, number) for n, number in found if n not in read_on and (n in near or cues.before(n) >= NUMBER_LONE_MS)]
    values = dict(found)
    for n, _ in found:
        out.add(n)
        if n and not cues.own[n - 1]:
            out.add(n - 1)
        title = cues.phrase(n + 1)
        if (title and cues.gaps[title[0]] >= HEAD_PAUSE_MS and cues.ends(title[0]) and title[1][:1] not in ('（', '(')
                and not _next_number(title[1], values[n])):
            titles[n] = title[0]
    titled = len(titles) >= max(TITLED_MIN, TITLED_SHARE * len(found))
    out.update(titles[n] for n, (kind, _) in found if n in titles and (titled or kind[-1:] in '章話部幕'))
    for n, line in enumerate(cues.texts[:-1]):
        if (cues.before(n) > PAUSE_MS or n == 0 or cues.own[n - 1] or n - 1 in heads) and NUMBER_TITLE.match(line) and not cues.own[n]:
            title = cues.phrase(n)
            # 第八章　自 | 然実在は…: one kanji before another is half a word
            half = title and len(title[1]) - NUMBER_TITLE.match(line).end() < 2 and KANJI.match(cues.texts[title[0] + 1])
            if title and not half and cues.gaps[title[0]] >= HEAD_PAUSE_MS and cues.ends(title[0]):
                out.add(title[0])
    return out


def series_ends(cues, heads):
    found = []
    for n, gap in enumerate(cues.gaps):
        if gap >= SERIES_PAUSE_MS and len(cues.texts[n]) <= 11 and not cues.own[n] and cues.begins(n, SERIES_BEFORE_MS, heads):
            match = SERIES.fullmatch(unicodedata.normalize('NFKC', cues.texts[n]))
            if match and match.group(1)[-1] not in '年月日第' and cues.ends(n):
                found.append((n, (match.group(1), _number(match.group(2)))))
    return _neighbours(found)


def date_heading(text):
    text = text.strip()
    match = DATE.match(text)
    if len(text) > DATE_CHARS or not DATE_WHOLE.search(match.group()):
        return None
    rest = text[match.end():]
    bare = rest.strip(' 　〉》】』」）)')
    if not bare:
        return 'date'
    return 'place' if DATE_PLACE.fullmatch(rest) and not DATE_COUNTS.match(bare) and not COLOPHON.search(bare) else None


def date_ends(cues, heads):
    out = set()
    for n, line in enumerate(cues.texts[:-1]):
        if ('年' not in line and '月' not in line) or cues.own[n] or not cues.begins(n, HEAD_PAUSE_MS, heads):
            continue
        text, longest, last, k = '', 0, None, n
        while k < len(cues.gaps) and not cues.own[k]:
            text += cues.texts[k]
            kind, gap = date_heading(text), cues.gaps[k]
            if len(text) > DATE_CHARS or (kind is None and k - n > 1):
                break
            if (kind and gap >= (DATE_PAUSE_MS if kind == 'date' else PLACE_PAUSE_MS) and gap >= longest and cues.ends(k)
                    and not text.endswith((':', '：')) and sum(map(text.count, '〈《【（(［[')) <= sum(map(text.count, '〉》】）)］]'))):
                last = k
            longest = max(longest, gap)
            k += 1
        if last is None:
            continue
        end = last
        # A place's line after it is the same heading: the line ends after that one, or nowhere
        if PLACE_LINE.fullmatch(cues.texts[end + 1]):
            place = cues.phrase(end + 1)
            if not (place and PLACE_LINE.fullmatch(place[1]) and cues.gaps[place[0]] >= HEAD_PAUSE_MS and cues.ends(place[0])):
                continue
            end = place[0]
        out.add(end)
    return out


def sign_ends(cues, heads):
    out, seen, runs_on = set(), set(), []
    for n, line in enumerate(cues.texts[:-1]):
        if line[:1] not in SIGNS or not line or cues.own[n] or not cues.begins(n, HEAD_PAUSE_MS, heads):
            continue
        found = cues.phrase(n)
        if not found or len(found[1]) < 3 or found[1][1] in SIGNS or cues.texts[found[0] + 1].startswith('・'):
            continue
        closed = SIGN_CLOSED.fullmatch(found[1])
        if (cues.gaps[found[0]] < (SIGN_CLOSED_PAUSE_MS if closed else HEAD_PAUSE_MS) or re.search('[。！？!?]', found[1])
                or cues.texts[found[0] + 1].startswith('→')
                or not closed and (line[0] in SIGNS_CLOSED_ONLY and not found[1].endswith('：') or any(ch in SIGNS for ch in found[1][1:]))):
            continue
        if not cues.ends(found[0]):
            runs_on.append(found)
            continue
        out.add(found[0])
        seen.add(found[1])
        road = cues.phrase(found[0] + 1)
        if (road and cues.gaps[road[0]] >= ROAD_PAUSE_MS and ROAD.search(road[1]) and cues.ends(road[0])
                and PLACE_LINE.fullmatch(road[1])):
            out.add(road[0])
    # The same line was a heading elsewhere in the book: what follows it is a sentence, で… or not
    return out | {end for end, words in runs_on if words in seen and not cues.own[end + 1]}


def alone_ends(cues, heads):
    out = set()
    opened = 0
    for n, line in enumerate(cues.texts[:-1]):
        if n and (cues.own[n - 1] or cues.gaps[n - 1] > PAUSE_MS or n - 1 in out or n - 1 in heads or SENTENCE_END.search(cues.texts[n - 1])):
            opened = n
        gap = cues.gaps[n]
        if gap < ALONE_PAUSE_MS or cues.own[n]:
            continue
        if HEAD_ALONE.fullmatch(line.strip(' 　')) and cues.begins(n, ALONE_BEFORE_MS, heads) and cues.ends(n):
            out.add(n)
        elif gap < HEAD_PAUSE_MS:
            continue
        elif (line[-1:] in MESSAGE and not GOES_ON.match(cues.texts[n + 1]) and not cues.own[n + 1]
              and cues.texts[n + 1][:1] not in ('（', '(')):
            words = ''.join(cues.texts[opened:n + 1])
            if words.count(MESSAGE[line[-1]]) + 1 == words.count(line[-1]) or words.startswith(MESSAGE[line[-1]]):
                out.add(n)
        elif (gap >= SPEECH_PAUSE_MS and cues.texts[n + 1][:1] in ('「', '『') and cues.before(opened) >= PLACE_BEFORE_MS
              and cues.ends(n)):
            words = ''.join(cues.texts[opened:n + 1])
            if PLACE_CHARS[0] <= len(words) <= PLACE_CHARS[1] and KANJI.search(words) and '、' not in words and PLACE_LINE.fullmatch(words):
                out.add(n)
    return out


def full_stop_ends(cues):
    found = {n for n, line in enumerate(cues.texts) if line.endswith('．') and FULL_STOP.search(line)}
    return found if len(found) >= FULL_STOPS_MIN else set()


def _title_ends(cues, chapters):
    out = {}
    rows = cues.rows
    for i, chapter in enumerate(chapters):
        title = _plain(chapter['title'])
        if not title:
            continue
        words = [_plain(part) for part in re.split(r'[\s:：]+', chapter['title'])]
        opens = {''.join(words[:n]) for n in range(1, len(words))} | {''.join(words[n:]) for n in range(1, len(words))}
        end = chapters[i + 1]['start_ms'] if i + 1 < len(chapters) else None
        # A chapter's mark may stand a moment after its first word
        first = next((n for n, row in enumerate(rows) if row[0] >= chapter['start_ms'] - 1500), len(rows))
        starts = [first]
        while starts[-1] < len(rows) and cues.own[starts[-1]] and len(starts) <= HEAD_CUES:
            starts.append(starts[-1] + 1)
        for start in {starts[0], starts[-1]}:
            heard, last = '', None
            for n in range(start, min(start + HEAD_CUES, len(rows) - 1)):
                if end is not None and rows[n][0] >= end:
                    break
                heard += _plain(rows[n][2])
                if heard == title or (len(heard) >= 2 and heard in opens) or (
                        last is None and len(heard) >= TITLE_LIKE_MIN and cues.gaps[n] >= HEAD_PAUSE_MS and _alike(heard, title)):
                    last = n
                if len(heard) > len(title) + TITLE_LIKE_MIN:
                    break
            if last is not None and cues.gaps[last] >= HEAD_PAUSE_MS and not HEAD_RUNS_ON.search(rows[last][2].strip()):
                out[last] = start
    return out


TITLE_LIKE_MIN = 8
TITLE_LIKE = 0.85


def _alike(heard, title):
    return (abs(len(heard) - len(title)) <= 2 and heard[-2:] == title[-2:] and re.findall('[0-9]+', heard) == re.findall('[0-9]+', title)
            and difflib.SequenceMatcher(None, heard, title, False).ratio() >= TITLE_LIKE)


def heading_ends(rows, chapters):
    if len(rows) < 2:
        return set()
    cues = _Cues(rows)
    titles = _title_ends(cues, chapters)
    out = glossary_ends(rows, chapters) | set(titles)
    # 第三章 and its name are one line where a chapter's title says so
    inside = {n for end, first in titles.items() for n in range(first, end)}
    out |= (number_ends(cues, out) | series_ends(cues, out)) - inside
    out |= sign_ends(cues, out)
    out |= date_ends(cues, out)
    out |= alone_ends(cues, out)
    return out | full_stop_ends(cues)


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
