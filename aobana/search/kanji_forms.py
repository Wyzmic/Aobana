import itertools
import re

from aobana.utils import KANJI_CHARS

# One character with two codes, always found: 表外漢字字体表's 簡易慣用字体, the 2010 常用漢字表's
# 𠮟叱 塡填 剝剥 頰頬, JIS X 0213:2004's added kanji, the table's two-code design differences, and
# the 俗字 髙 𠮷 﨑
ALWAYS = """
    唖啞 穎頴 鴎鷗 攪撹 麹麴 鹸鹼 噛嚙 繍繡 蒋蔣 醤醬 曾曽 掻搔 痩瘦 祷禱 屏屛 并幷 枡桝 麺麵 濾沪 芦蘆 蝋蠟 彎弯 叱𠮟 填塡 剥剝 頬頰 倶俱 呑吞 嘘噓 妍姸 繋繫 靭靱
    臈﨟 高髙 吉𠮷 崎﨑
"""

# 旧字体, behind 旧字体・異体字: the 常用漢字表's old forms in brackets, less the compatibility kanji
# fold_compat already folds (as are all the old forms of 戸籍法施行規則 別表第三 二)
OLD_FORMS = """
    亜亞 悪惡 圧壓 囲圍 医醫 為爲 壱壹 隠隱 栄榮 営營 衛衞 駅驛 円圓 塩鹽 縁緣 艶艷 応應 欧歐 殴毆 桜櫻 奥奧 横橫 温溫 穏穩 仮假 価價 画畫 会會 絵繪 壊壞 懐懷 概槪
    拡擴 殻殼 覚覺 学學 岳嶽 楽樂 渇渴 缶罐 巻卷 陥陷 勧勸 寛寬 関關 歓歡 観觀 気氣 帰歸 偽僞 戯戲 犠犧 旧舊 拠據 挙擧 虚虛 峡峽 挟挾 狭狹 郷鄕 暁曉 区區 駆驅 勲勳
    薫薰 径徑 茎莖 恵惠 掲揭 渓溪 経經 蛍螢 軽輕 継繼 鶏鷄 芸藝 撃擊 欠缺 研硏 県縣 倹儉 剣劍 険險 圏圈 検檢 献獻 権權 顕顯 験驗 厳嚴 広廣 効效 恒恆 黄黃 鉱鑛 号號
    国國 黒黑 砕碎 済濟 斎齋 剤劑 雑雜 参參 桟棧 蚕蠶 惨慘 賛贊 残殘 糸絲 歯齒 児兒 辞辭 湿濕 実實 写寫 釈釋 寿壽 収收 従從 渋澁 獣獸 縦縱 粛肅 処處 緒緖 叙敍 将將
    称稱 渉涉 焼燒 証證 奨奬 条條 状狀 乗乘 浄淨 剰剩 畳疊 縄繩 壌壤 嬢孃 譲讓 醸釀 触觸 嘱囑 真眞 寝寢 慎愼 尽盡 図圖 粋粹 酔醉 穂穗 随隨 髄髓 枢樞 数數 瀬瀨 声聲
    斉齊 静靜 窃竊 摂攝 専專 浅淺 戦戰 践踐 銭錢 潜潛 繊纖 禅禪 双雙 壮壯 争爭 荘莊 捜搜 挿插 巣巢 装裝 総總 騒騷 増增 蔵藏 臓臟 即卽 属屬 続續 堕墮 対對 体體 帯帶
    滞滯 台臺 滝瀧 択擇 沢澤 担擔 単單 胆膽 団團 断斷 弾彈 遅遲 痴癡 虫蟲 昼晝 鋳鑄 庁廳 徴徵 聴聽 勅敕 鎮鎭 逓遞 鉄鐵 点點 転轉 伝傳 灯燈 当當 党黨 盗盜 稲稻 闘鬭
    徳德 独獨 読讀 届屆 弐貳 悩惱 脳腦 覇霸 拝拜 廃廢 売賣 麦麥 発發 髪髮 抜拔 晩晚 蛮蠻 秘祕 浜濱 瓶甁 払拂 仏佛 併倂 並竝 辺邊 変變 歩步 宝寶 豊豐 褒襃 翻飜 毎每
    万萬 満滿 黙默 弥彌 訳譯 薬藥 与與 予豫 余餘 誉譽 揺搖 様樣 謡謠 来來 頼賴 乱亂 覧覽 竜龍 両兩 猟獵 緑綠 涙淚 塁壘 礼禮 励勵 戻戾 霊靈 齢齡 暦曆 歴歷 恋戀 錬鍊
    炉爐 労勞 郎郞 楼樓 録錄 湾灣
"""

# 異体字, behind the same switch: the variants of 戸籍法施行規則 別表第三 二, in names, and 臘 with
# its 俗字 臈 and 﨟, the one reviewed pair beyond the lists. 臘 folds to 臈, as 﨟 does, so the three
# fold to one character
VARIANTS = """
    園薗 駆駈 島嶋 杯盃 富冨 峰峯 野埜 涼凉 臈臘
"""

# More of them, behind the same switch: pairs that five or more Japanese dictionaries call one kanji
SAME_KANJI = """
    淵渕 躯軀 掴摑 裏裡 焔焰 遥遙 蝉蟬 説說 棲栖 映暎 凛凜 顛顚 溌潑 奘弉 煙烟 籠篭 嚢囊 涜瀆 呪咒 煕熙 剣劔 糾糺 箪簞 徳悳 紙帋 侠俠 舗鋪 涙泪 渋澀 慚慙 弁辨 檜桧 鶏雞 闊濶 槙槇 倅伜 堯尭 鉄銕 熔鎔 屡屢 清淸 婿聟 国圀 頸頚 毘毗 壺壷 藪薮 纏纒 妊姙
    飲飮 爾尓 聡聰 柏栢 稽𥡴 墻牆 鵞鵝 讃讚 舎舍 濤涛 顔顏 莱萊 淵渊 教敎 径逕 辺邉 芻蒭 館舘 窓窗 燻熏 麁麤 腸膓 覊羈 糧粮 犂犁 島嶌 埒埓 你儞 従从
    婿壻 挙舉 滲渗 禰祢 雁鴈 駄馱 僭僣 氷冰 剣剱 唇脣 氈氊 没沒 竃竈 絶絕 躙躪 輒輙 隣鄰 閉閇 冊册 廈厦 厨廚 厩廏 叡睿 齧囓 強强 怪恠 鬱欝 歳歲 鼓皷 睨𥆩 罰罸 逃迯 鑑鑒 間閒 俎爼 寇冦 詠咏 嘗甞 回囘 姦姧 崎嵜 巌巖 弁辯 彦彥 恥耻 拿拏 柳栁 梅楳 澄澂 焔燄 略畧 稟禀 膣腟 蠅蝿 儘侭 剋尅 剣劒 厠廁 場塲 宝寳
    曳曵 檗蘗 炯烱 珍珎 産產 疆畺 覩睹 窓窻 籐籘 羹羮 脈脉 髄膸 螂蜋 解觧 諡謚 軟輭 鑽鑚 青靑 飾餝 虎乕 亀龜 準凖 卯夘 尚尙 往徃 晃晄 桿杆 檮梼 箋牋 禄祿 筍笋 群羣 萌萠 蛇虵 賤賎 迸逬 鎖鏁 闘鬪 隷隸 麼麽 兎兔 内內 冤寃 況况 風凮 劫刧 匝帀 厩廐 廠厰 告吿 址阯 塹壍 愧媿 幣幤 廻𢌞 悦悅 憩憇 戸戶 擡抬 村邨
    汚汙 涅𣵀 煕熈 畝畆 碗盌 蓋盖 窯窰 竪豎 蓑簑 蓑簔 籤籖 線綫 綿緜 繊纎 羇覉 船舩 荊荆 菟莵 虱蝨 雑襍 訛譌 讐讎 踊踴 輛輌 韮韭 韻韵 驒騨 鶯鴬 鼠鼡
"""

# A chunk with more spellings than this has them cut to two: every kanji in its usual form, and in its last
MAX_SPELLINGS = 64


def _twins(*tables):
    twins = {}
    for table in tables:
        for pair in table.split():
            group = set(pair) | twins.get(pair[0], set()) | twins.get(pair[1], set())
            for char in group:
                twins[char] = group
    return twins


_ALWAYS_TWINS = _twins(ALWAYS)
_ALL_TWINS = _twins(ALWAYS, OLD_FORMS, VARIANTS, SAME_KANJI)


def twins(old_forms=True):
    return _ALL_TWINS if old_forms else _ALWAYS_TWINS


def spellings(chunk, old_forms=True):
    table = twins(old_forms)
    fold = fold_table(old_forms)
    choices = [sorted(table[c], key=lambda f: (ord(f) in fold, f)) if c in table else [c] for c in chunk]
    count = 1
    for forms in choices:
        count *= len(forms)
    if count == 1:
        return []
    if count > MAX_SPELLINGS:
        ways = {''.join(f[0] for f in choices), ''.join(f[-1] for f in choices)}
    else:
        ways = {''.join(p) for p in itertools.product(*choices)}
    ways.discard(chunk)
    return sorted(ways)


_TABLES = {}


def fold_table(old_forms=True):
    table = _TABLES.get(old_forms)
    if table is None:
        table = {}
        for pairs in ((ALWAYS, OLD_FORMS, VARIANTS, SAME_KANJI) if old_forms else (ALWAYS,)):
            for usual, other in pairs.split():
                table[ord(other)] = usual
        # 駈 and 驅 both fold to 駆
        _TABLES[old_forms] = table
    return table


# 検索の表記ゆれ's switches (paths.search_forms): 旧字体・異体字, 同じ語の別の漢字, ひらがな書き, カタカナ書き
SWITCHES = ("old_forms", "same_word", "hiragana", "katakana")


def switches():
    from aobana import paths
    got = paths.search_forms()
    return {key: got[key] for key in SWITCHES}


def old_forms_on():
    return switches()["old_forms"]


_KANJI_RE = re.compile(rf'[{KANJI_CHARS}〆ヵヶ]')
_KATAKANA_RE = re.compile(r'[ァ-ヴヷ-ヺ]')


def _kanji(text):
    return ''.join(_KANJI_RE.findall(text))


def _kana_switch(text):
    return "katakana" if _KATAKANA_RE.search(text) else "hiragana"


def spelling_allowed(typed, written, on):
    typed_k, written_k = _kanji(typed), _kanji(written)
    if typed_k == written_k:
        return True
    full = fold_table(True)
    if typed_k and written_k and typed_k.translate(full) == written_k.translate(full):
        return on["old_forms"]
    if not written_k or set(written_k) < set(typed_k):
        return on[_kana_switch(written)]
    if not typed_k or set(typed_k) < set(written_k):
        return on[_kana_switch(typed)]
    old = written_k.translate(full) != written_k
    return on["same_word"] and (on["old_forms"] or not old)


def strict_words(q, on):
    if all(on.values()):
        return None
    from aobana.search.furigana import tagger
    from aobana.utils import sudachi_pieces
    full, always = fold_table(True), fold_table(False)
    words = []
    with tagger() as (tokenizer_obj, mode):
        for piece in sudachi_pieces(q.translate(always)):
            for word in tokenizer_obj.tokenize(piece, mode):
                surface = word.surface()
                if surface.strip():
                    words.append((word.normalized_form().translate(full), surface))
    return tuple(words) or None


def spelling_kept(line, words, on):
    from aobana.search.furigana import tagger
    from aobana.utils import sudachi_pieces
    always = fold_table(False)
    plain = line.translate(always)
    folded = line.translate(fold_table(on["old_forms"]))
    # The whole word, never its kanji alone: 子ども's 子 is in 子供, 食べる's 食 in 夕食をたべる
    pending = [w for w in words if w[1] not in plain and w[1].translate(fold_table(on["old_forms"])) not in folded]
    if not pending:
        return True
    full = fold_table(True)
    found = {}
    with tagger() as (tokenizer_obj, mode):
        for piece in sudachi_pieces(plain):
            for word in tokenizer_obj.tokenize(piece, mode):
                found.setdefault(word.normalized_form().translate(full), []).append(word.surface())
    for key, surface in pending:
        written = found.get(key)
        if written and not any(spelling_allowed(surface, w, on) for w in written):
            return False
    return True


def search_forms(q, exact=False):
    if exact:
        return None
    forms = old_forms_on()
    table = twins(forms)
    return forms if any(char in table for char in q) else None


def folded_holds(text, bases):
    from aobana.search.furigana import tagger
    from aobana.utils import sudachi_pieces
    wanted = set(bases)
    with tagger() as (tokenizer_obj, mode):
        return any(word.normalized_form() in wanted or word.dictionary_form() in wanted
                   for piece in sudachi_pieces(text) for word in tokenizer_obj.tokenize(piece, mode))
