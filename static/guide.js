    const GUIDE = {
      ja: `
        <h1>ガイド</h1>
        <p class="lead">露草（あおばな）の使い方。</p>

        <h2>露草とは</h2>
        <p>自分の持っている字幕ファイル・電子書籍・漫画・オーディオブック・カスタムのテキストから、日本語の例文を検索するアプリです。すべてこの端末の中で動き、インターネットには何も送りません（起動時に新しいバージョンがあるかを GitHub に確認し、更新を選んだときだけダウンロードします）。検索は語の活用形や読みにも対応していて、例文はふりがな付きで表示されます。</p>

        <h2>1. ファイルを入れる</h2>
        <p>読み込まれるのは <code>.srt</code>・<code>.ass</code>・<code>.ssa</code>（字幕）、<code>.epub</code>（電子書籍）、<code>.mokuro</code>（漫画）、<code>.srt</code> と <code>.m4b</code>・<code>.mp3</code> などの音声（オーディオブック）、<code>.txt</code>・<code>.md</code>（カスタム）です。<code>.pdf</code> などは無視されます。<code>.ass</code> は日本語の台詞だけを読み込みます（中国語・英語の行、多くの看板、図形は除き、認識できた小さなルビ行は台詞に付けます。特殊な配置ではルビを読み取れないことがあります）。フォルダの場所は<a href="/?tab=settings">設定</a>タブで確認・変更できます。使わないメディアはそこでオフにできます。</p>
        <pre>字幕フォルダ/
├─ 作品A/
│   ├─ 作品A S01E01.srt
│   └─ 作品A S01E02.srt
└─ 作品B/
    └─ 第1期/                  ← 作品フォルダの中なら、さらに分けてもOK
        └─ 作品B 第01話.srt

書籍フォルダ/
├─ [著者] 書名.epub
└─ 好きなサブフォルダ/
    └─ [著者] 書名.epub

漫画フォルダ/
└─ シリーズA/
    ├─ シリーズA 01.mokuro
    └─ シリーズA 02.mokuro

オーディオブックフォルダ/
└─ 作品A/
    ├─ 作品A 1巻.srt
    └─ 作品A 1巻.m4b             ← 音声は別の音声フォルダでもOK

カスタムフォルダ/
└─ 歌詞/                      ← フォルダ名がカテゴリ名になる
    ├─ 曲A.txt
    └─ メモ.md</pre>
        <ul>
          <li><b>字幕は作品ごとにフォルダを作ってください。</b>一番上のフォルダ名が作品名になります。字幕フォルダの直下に置いた字幕ファイルは、ファイル名を作品名とする 1 つの作品として読み込まれます。</li>
          <li>話数はファイル名の <code>S01E02</code>、<code>第2話</code>、<code>- 02</code> などから読み取ります。</li>
          <li>書籍の題名と著者は EPUB のメタデータから取ります。メタデータがない場合は、ファイル名 <code>[著者] 書名.epub</code> から取ります。</li>
          <li><b>漫画はシリーズごとにフォルダを作ってください。</b>フォルダ名がシリーズ名、ファイル名が巻の名前になります。<code>.mokuro</code> は <a href="https://github.com/kha-white/mokuro" target="_blank" rel="noopener">mokuro</a> が漫画の画像を OCR して書き出すファイルです。Aobana はその文字だけを読むので、画像はなくてもかまいません。文字は mokuro が読み取ったものです。よくある読み間違いの一部は直しますが、ほかの読み間違いや読み落としはそのまま表示されます。</li>
          <li><b>オーディオブックは、<a href="/?tab=settings">設定</a>タブでオンにすると使えます。</b>音声に合わせた字幕（<code>.srt</code>）をオーディオブックフォルダに入れると、文ごとに検索できます。同じ名前の音声ファイル（<code>.m4b</code>・<code>.mp3</code> など）がオーディオブックフォルダのどこかにあるか、字幕と音声ファイルが同じフォルダに 1 つずつだけあれば、検索結果の ▶ でその文から再生できます。<a href="/?tab=library">ライブラリ</a>タブの「書籍の音声」の「照合する」で、どのオーディオブックがどの書籍を読んでいるかを見つけると、その書籍もメディアタブ・読書モード・保存タブでオーディオブックの音声を再生できます。音声のコピー、音量をそろえること、文の間の休止、音声付きの書き出しには ffmpeg が必要です（再生だけなら要りません）。</li>
          <li><b>カスタムはカテゴリごとにフォルダを作ってください。</b>一番上のフォルダ名がカテゴリ名になります。1 行ずつ検索でき、空行は段落（歌詞なら連）の区切りになります。漢字の後ろに書かれたかなの読み（漢字(かな)・漢字（かな）・漢字《かな》、｜で始まる語）はふりがなで表示します。<b>設定</b>タブのカスタムフォルダの下でオフにできます。<code>.md</code> では見出しが区切りになり、強調などの記号、リンク先、画像、表の罫線は除いて文字だけを読みます。表の行と入れ子のリストは 1 行ずつ読みます。親ページに子ページのリンクが並んでいる場合は、その順番で表示します。</li>
        </ul>

        <h2>2. インデックスを作成する</h2>
        <p><a href="/?tab=library">ライブラリ</a>タブで「インデックス作成」を押すと、すべての文を解析して検索用のデータベースを作ります。大きなライブラリでは数分以上かかることがあります。進行状況には処理段階と保存済みのファイル数が表示されます。「中止」しても保存済みの結果は残り、同じ操作を実行すると続きから処理できます。2 回目以降は追加・変更・削除されたファイルだけを処理します。ファイルを入れ替えたら、もう一度押してください。設定タブの「詳細」で「長い処理の間はスリープさせない」をオンにすると、「点検する」「インデックス作成」「照合する」が終わるまで端末がスリープしません（画面は消えることがあります）。</p>
        <p>1 つのメディアだけをインデックスするには、ほかのメディアを設定タブでオフにします。字幕・書籍・オーディオブック・カスタムのファイルが増えるときは、作成前にデータベースの大きさと所要時間の見積もりが出ます（漫画だけのときは見積もりなしですぐに始まります）。データベースの合計が 10 GB を超えそうなときは、検索が遅くなるため、始める前に確認が表示されます。「ライブラリの点検」タブの「点検する」では、字幕・書籍・カスタムから日本語以外のファイルや重複ファイルを探し、選んだものをインデックスから外せます（ファイルは移動も削除もしません）。二か国語の字幕は日本語の部分だけがインデックスされます。</p>

        <p>字幕は UTF-8、BOM 付き UTF-16、Shift-JIS、EUC-JP、ISO-2022-JP に対応し、時刻の小数点はカンマとピリオドの両方を読めます。拡張子が .srt でも ASS の内容を認識します。「点検する」で、一部を読めなかったファイル、読めないファイル、日本語の行がないファイルを確認できます。「次回の対象にする」は一覧の字幕を次の「インデックス作成」で読み直す対象として保存します。押しただけではインデックスは始まりません。「UTF-8 に変換」は元のファイルをバックアップしてから変換し、もう一度点検します。検索への反映には「インデックス作成」が必要です。「最適化する」は、ファイルを読み直さずに検索用の表を準備します。</p>
        <p>重複は組ごとに、残すファイル・「全て残す」・「未選択」のどれかを選びます。「適用」はその組でおすすめのファイルを選び、「おすすめをまとめて適用」は未選択の組すべてで選びます。もう一度押すと、その操作で選んだものだけを取り消します。ほかの一覧では、インデックスに残したいファイルのチェックを外します。最後に「選んだ内容を保存」で保存してください。戻すときは保存済みの一覧で選び、「チェックしたファイルを再び対象にする」で保存します。検索に反映するには、その後「インデックス作成」を押してください。字幕は双方の台詞の 90% 以上（書籍は文の 50% 以上）が一致するとき、または SubPlz の組か同じ内容のファイルのとき、重複とみなします。おすすめ以外のファイルを残すには、そのファイルが組のすべてのファイルと同じように一致する必要があります。</p>
        <h2 data-new="search">3. 検索する</h2>
        <ul>
          <li><b>語形はまとめて検索されます。</b><code>食べる</code> で「食べた」「食べて」なども見つかります。ひらがなの <code>たべる</code> でも検索できます。</li>
          <li><span class="g-new" data-in="search"><b>検索の条件</b></span> — 検索欄を押すと（<span class="kbd-key">Q</span> でも）条件のメニューが開き、完全一致・部分一致・除外・読み・ルビのみを選べます。欄の語がその条件になり、色付きの印で欄の中に並びます。先に語を選ぶと、選んだ語に付きます。もう一度押すと外れます。<code>-酒</code>・<code>*国*</code>・<code>名＝めい</code>・<code>"食べて"</code> と入力してスペースを押しても条件になります。<span class="kbd-key">=</span> は前の語を読みの指定にし、<span class="kbd-key">←</span> <span class="kbd-key">→</span> で条件の間を移り、<span class="kbd-key">Backspace</span> で条件を文字に戻します。</li>
          <li><b>完全一致</b> — 入力した形そのままで探します。<code>"食べて"</code> のように <code>"</code> で囲んでも同じです。<span class="g-new" data-in="search">長い検索の中の <code>"食べて"</code> は、その語だけをそのままの形で探し、ほかの語はいつもどおりに探します（<code>"食べて" 猫</code> に「猫が食べた」は出ません）。欄に語が 2 つ以上あって何も選んでいないときは、検索全体が完全一致になります。検索全体の完全一致と部分一致は一緒に使えず、あとから選んだ方が残ります（Ctrl+Z、Mac では ⌘Z で戻せます）。</span></li>
          <li><span class="g-new" data-in="search"><b>語の一部で検索</b></span> — <code>*</code>（全角の <code>＊</code> でも可）は、端では続く文字（かな・漢字・英字・数字）を表し、句読点や行の終わりには合いません。途中では何文字でも（0 文字でも）表します。<code>*国*</code> は「外国人」のように語の一部でも見つけます。<code>*</code> のない端は語の切れ目に合わせます。<code>国*</code> は「国家」のように国で始まる語、<code>*国</code> は「中国」のように国で終わる語です。途中の <code>*</code> は語をまたぎ、<code>ば*ほど</code> は「知れば知るほど」のような行を探します。英字と数字は全角・半角、大文字・小文字を区別しません。<code>*</code> のない端が記号のときは行の端に合わせ、<code>*♪</code> は ♪ で終わる行、<code>「*</code> は「で始まる行を探します。記号の隣の <code>*</code> はそこに文字があることを表し、<code>*？！*</code> は前後に文字のある ？！ を探します。途中の <code>*</code> は文の終わり（。！？）と閉じかっこ（」』）など）を越えず、おすすめでは離れすぎた組み合わせを後ろに並べます。読みの指定にも使えます。<code>生*＝せい</code> は「生活」のように語の頭の 生、<code>*生＝せい</code> は「学生」のように語の終わりの 生 を探します。語の途中に <code>*</code> のある読みの指定（<code>学*生＝がくせい</code>）は探せません。i+1 は <code>*憬*</code> のような 1 語の検索でも使え、行ごとにその語を対象にします（<code>ば*ほど</code> のような途中の <code>*</code> では使えません）。完全一致のときと <code>"</code> で囲んだときは、<code>*</code> をそのままの文字として探します。</li>
          <li><span class="g-new" data-in="search"><b>表記ゆれ</b></span> — 別の書き方の語も見つかります。「沢田」で「澤田」、「飲む」で「呑んだ」、「林檎」で「りんご」と「リンゴ」も出ます。<a href="/?tab=settings">設定</a>タブの「一般」→「検索の表記ゆれ」で、種類ごとにオフにできます。完全一致では、入力した書き方だけを探します。</li>
          <li><b>除外</b> — 検索語の前に <code>ー</code>（伸ばし棒）を付けると、その語を含む行を除きます。日本語入力のまま <code>-</code> キーで入力でき、半角の <code>-</code> でも同じです。<code>ー</code> の前にはスペースを入れます。例えば <code>チェーン ーチェーンロック</code> は「チェーンロック」を含む行を除いて検索します。いくつでも重ねられ、<code>食べる ー食べない ー食べたい</code> は「食べない」「食べなかった」「食べたい」などの形を除きます。語を引用符で囲むと（<code>ー"なる"</code>）、書いたとおりの形だけを除き、「なった」などのほかの形は残します。</li>
          <li><b>読みで検索</b> — 語と読みを <code>＝</code> でつなぐと（半角の <code>=</code> でも可）、その読みの箇所だけを探します（<code>名＝めい</code> は「有名」など、<code>名＝な</code> は「名前」などの名です）。除外にも使えます（<code>ー行く＝ゆく</code>）。ルビのない箇所の読みは推定で、点線の下線が付きます。同じ作品のほかの箇所にルビがあれば、その読みを使います。</li>
          <li><b>ルビのみ</b> — 読みで検索するとき、ルビで読みが分かる箇所だけを残します。</li>
          <li><b>並べ替え</b> — おすすめ（読みやすい長さ順）、長い順、短い順、易しい順、難しい順、時系列順、時系列の逆順、ランダム。易しい順と難しい順は、既知語を読み込むと選べます。選んだ並べ替えは次回も使われます。<span class="g-new" data-in="search">順位が同じ行（同じ長さの行など）は、メディアごとに 1 行ずつ順番に並びます。設定タブの「一般」→「順位が同じ行」で変えられます。</span></li>
          <li><b>全て / 字幕 / 書籍 / 漫画 / オーディオブック / カスタム</b> — サイドバーの上のボタンで、検索対象を切り替えます。これも記憶されます。オンのメディアが 2 つのときは「両方」と表示されます。</li>
          <li><b>作品で絞り込む</b> — サイドバーの作品名を押すと、その作品の中だけを検索します。もう一度押すと外れます。<span class="g-new" data-in="search">いくつも選ぶには、作品一覧の上の「絞り込み」をオンにします。</span></li>
          <li><b>♪ 音声のある文のみ</b> — 作品名の絞り込み欄の横（スマートフォンでは検索欄の横）のスイッチで、音声ファイルのあるオーディオブックの文だけを残します。オーディオブックがオンのときに表示されます。</li>
        </ul>

        <p>検索ページの検索はタブを切り替えても続きます。メディアで新しい本文検索をすると置き換わりますが、作品一覧の閲覧や絞り込みでは止まりません。インデックス作成、表の準備、データベースの移動・削除では検索を停止して更新します。ファイルを読むだけの点検では検索は止まりません。</p>
        <h2 data-new="known">既知語と i+1</h2>
        <p>知っている語のリストを読み込むと、並べ替えの横に i+1 のメニューが出ます。i+1 の例文は、知らない語が 1 語だけの文です。その 1 語は検索した語で、検索した語を知っているときはほかの語です。かなで検索すると、その読みの文だけが入ります（からい なら、つらい と書いた文は入りません）。「i+1 を優先」はそれを上に並べます（おすすめ順では、そのあと知らない語の少ない文から）。「i+1」はそれだけを表示します。<span class="g-new" data-in="known">「i+0」は知らない語のない文、「i+2」「i+3」は知らない語が 2 語・3 語の文、「既知語なし」は検索した語のほかに知っている語のない文です。選んだ段階の文がないときは、いちばん近い段階を表示します。オフのとき以外は、知らない語に細い下線が付きます。</span>1 語で検索すると、i+1 がオフでも、各例文に「既知 5/8」のように知っている語の数が出ます（助詞などは数えません）。i+1 の例文は数字の色が変わります。設定でこの数を消すと、i+1 の例文にだけ「i+1」と出ます。<a href="/?tab=media">メディア</a>の一覧は「易しい順」と「難しい順」でも並べ替えられ、各作品に知っている語の割合と、知らない語のない文（i+0）と 1 語の文（i+1）の割合が出ます。リストは<a href="/?tab=settings#set-known-words">設定</a>タブの「データ」の「既知語」で読み込みます。</p>
        <ul>
          <li><b>ファイルから</b> — 1 行に 1 語のテキスト、Anki の「ノートをテキストで書き出す」で保存したファイル、Jiten と Migaku の書き出しを読めます。読み込む前に、語と読みの列を確かめられます。</li>
          <li><b>Anki から</b> — Anki と Aobana Reibun が開いていれば、「Anki から取り込む」でデッキを選べます。既定では間隔 21 日以上の成熟したカードの語を取り込みます。あとで「Anki から更新」を押すと、同じデッキを読み直します。Anki を閉じても、取り込んだリストはそのまま使えます。</li>
        </ul>
        <h2 data-new="cards">例文の操作</h2>
        <ul>
          <li><b>★</b> お気に入りに保存します。開いた枠にメモも書けます（書かずに保存してもかまいません）。Enter で改行し、「保存」か Shift+Enter（Ctrl+Enter、Mac では ⌘+Enter）で保存します。<a href="/?tab=saved">保存</a>タブの「お気に入り」で見られます（このブラウザに保存され、Aobana にも写しが残ります）。</li>
          <li><b>下向きの矢印</b>（ほかのボタンの下）前後の文脈を表示します。</li>
          <li><b>ふ</b> ふりがなの表示・非表示を切り替えます。</li>
          <li><b>読書モードで開く</b>（「メディアで開く」の右）その文の位置から読書モードで開きます。戻ると検索に戻ります。<span class="g-new" data-in="cards">読んだ位置は保存されず、読書モードの右下の「位置を保存」を押すと「続きから読む」に入ります。</span></li>
          <li><b>▶</b>（オーディオブック）その文から音声を再生し、「自動再生」がオンなら次の結果へ続きます。「音声をコピー」で、Anki に貼ると音声が入るリンクをコピーします。</li>
          <li><b>文をコピー</b>（「読書モードで開く」の右）文をコピーします。ふりがなを表示しているときはふりがなも付き、検索した語は太字になります。Anki などにそのまま貼り付けられ、テキストだけの場所では読みが語のあとの（）に入ります。</li>
        </ul>

        <h2 data-new="media">メディア</h2>
        <p><a href="/?tab=media">メディア</a>タブには、インデックス済みのすべての作品・書籍・漫画・オーディオブック・カスタムのカテゴリが一覧で表示されます。一覧の「本文」は、表示中のタブの全作品の台詞・文を検索し、ヒットを押すとその行から開きます。「タイトル」で絞り込むと、名前が合う話・章・巻、カスタムのフォルダ・ファイルも「作品の中」に表示し、名前の合った部分を太字にします。カスタムのフォルダでは、名前が合うフォルダを先に、ファイルを「フォルダの中」に表示します。作品を開くと、各話・各章・各巻を最初から順に読めます。漫画の文にはページ番号が付きます。<span class="g-new" data-in="media">ページ番号を押すと、読書モードでそのページが開きます（「読書モードで開く」と同じく、位置は「位置を保存」を押すまで保存されません）。</span>パスの ← と →、ブラウザの戻る・進む、再読み込みでは、ページを前回の状態に戻します。検索語、並び順、読み込んだ一覧、スクロール位置も復元します。パスの名前、一覧、タブを押して開いたページは、検索語なしで表示されます。ほかのタブから戻ると現在のメディア画面を保ちます。字幕の期はフォルダ名・ファイル名の明確な手掛かりでまとめ、判別できる OVA・スペシャル・劇場版もグループにします。判別できない話は通常の行で表示します。グループが 1 つなら開き、複数なら閉じた状態で始まります。戻ったときは開閉状態を復元します。上部の選択中のタブを押すと、そのページの先頭へ移動できます。</p>

        <h2 data-new="reader">読書モード</h2>
        <p>字幕・書籍・漫画の作品ページでは「読書モード」で元のファイル（字幕・EPUB・mokuro）をそのまま読めます（元のファイルが読めないときはインデックス済みのテキストを案内付きで表示します）。カスタムでは .txt と .md のフォルダとファイルのページに「読書モード」があり、同じように元のファイルを読みます。オーディオブックでは作品ページの「読書モード」で章ごとに読め、文の前の ▶ でその文から章の終わりまで、上のバーの「ここから最後まで再生」で次の章や巻へ続けて再生できます。<span class="g-new" data-in="reader">作品ページでは巻ごとに章が並び、章を開くとその章の文が出ます。章の「ここから読書モードで開く」で、その章から読めます。</span>検索結果の「読書モードで開く」でも、その文から開けます。<span class="g-new" data-in="reader">この開き方では読んだ位置を保存せず、右下の「位置を保存」を押すと「続きから読む」に入ります。</span>「この作品を検索」（Q キー、Ctrl+F、Mac では ⌘F）は、作品の中でその語を含む文を順に一覧し、押した文へ移動します。「完全一致」と「ルビのみ」は検索タブと同じです。表示形式（ページ送り・スクロール）は文字方向とは別の設定で、字幕は「スクロール」、書籍・漫画・カスタムは「ページ送り」が既定です<span class="g-new" data-in="reader">（オーディオブックは横書きの「スクロール」で始まり、縦書きとページ送りにもできます）</span>。読み進めた位置は作品ごとに自動で保存されます。しおりは 100 件まで挟めます（B キーで今の位置に挟む・外す）。しおりは「目次」の「しおり」タブと保存タブに並びます。「メモ」（N キー）で今の位置にメモを残せ、先に文を選ぶとその文を引用にします（引用だけでも保存できます）。メモや本文をコピーでき、ふりがなを含めるかやメモを Markdown でコピーするかも選べます。読んだ作品とメモは<a href="/?tab=saved">保存</a>タブの「続きから読む」と「読書メモ」にまとまります。位置・しおり・メモは<a href="/?tab=settings#lib-reader-backup">設定</a>タブの「データ」で書き出し・読み込みできます。表示設定は字幕・書籍・漫画・オーディオブック・カスタムで別々で、読書モード内と<a href="/?tab=settings#set-reader">設定</a>タブの「読書モード」の両方から変えられます。</p>
        <p>ページは ← と →（A と D）で文字方向に合わせて送り、Space と PageDown でも進みます。オーディオブックと、それと照合した本では、Space で再生・一時停止し、プレーヤーを開いている間は ← と → で前・次の文に移ります。画面の端の[[クリック|タップ]]、マウスホイール、タッチ画面のスワイプでも送れ、表示設定で端の[[クリック|タップ]]とホイールをそれぞれオフにできます。表示設定では本文の幅と高さに加えて、左右と上下の余白（画面の端から本文までの最小の間隔）も決められます。字幕、文字で表示する漫画、<span class="g-new" data-in="reader">オーディオブック</span>、カスタムのファイルの縦書きでは、1〜2 桁の数字と「!」「?」を 1 文字分に横に並べ、3 桁以上の数字と大文字の略語（NHK など）は 1 文字ずつ縦向きに組みます。小文字を含む英単語、URL、コードは横倒しのままです。元のファイルから開いた書籍は、そのファイルの組み方のままです。</p>
        <p>オーディオブックの「文の間の休止」を「指定」にすると、文ごとに設定した時間だけ止まってから次の文を再生します。文ごとに聞き返したり、声に出してまねたりする間が取れます。メディアと検索の分は<a href="/?tab=settings#set-line-pause-audio">設定</a>タブの「メディア」で、読書モードの分は表示設定で決めます。「指定」は本の無音のところで止まるため、<a href="/?tab=library#lib-silence-scan">ライブラリ</a>タブの「音声の無音を調べる」をオンにしてインデックスを作成した本で使えます（音声 100 時間につき約 1〜4 分かかります）。</p>

        <h2>保存と書き出し</h2>
        <p><a href="/?tab=saved">保存</a>タブの「お気に入り」には ★ を付けた文が並び、メモはその文の下に表示されます。メモは「編集」で直せ、メモのない文には「メモを追加」があります。並び順（新しい順・古い順・作品順・メモ付きを先に）を選べ、2 つ以上の作品の文があるときは作品で絞り込めます。</p>
        <p>「お気に入り」と「読書メモ」の「書き出す」で、一覧全体または 1 件をファイルに保存します。「選択」で選んだものだけを書き出すこともでき、「未書き出しを選択」はまだ書き出していないものを選びます。書き出したものには「書き出し済み」と日付が付きます。「テキストで書き出す」は .txt・.md・.html（音声なし）、「音声付きで書き出す」は音声の入った 1 つの HTML ページで、インターネットなしでも再生できます（音声があるのはオーディオブックの文と、同じ作品のオーディオブックが読んでいる文です）。「前後の文を含める」（既定でオン）で、各項目の前後の文も入ります。お気に入りでは「出典を含める」をオフにすると、作品名と場所を省きます。ファイルはダウンロードされず、書き出しフォルダ（インストール版は <code>Documents/Aobana/Exports</code>、スマートフォンは Aobana フォルダの <code>exports</code>）に保存されます。通知の「開く」で開けます。</p>
        <p>見出しの横の「書き出しフォルダを開く」でその一覧の書き出しフォルダを開けます（スマートフォンを除く）。音声付きのページには専用のプレーヤーがあり、各行の ▶、「すべて再生」、速さと音量を使えます。Space で再生・一時停止、← と → で前・次の行に移ります（まだ何も再生していなければ、Space で画面にある最初のカードから再生します）。どのページも、上のボタンで 4 種類のテーマ（Aobana のテーマからセピアを除いたもの）を選べ、「あ」「A」のボタンでページの表示を日本語と英語で切り替えられます（カードの文はそのままです）。以前のバージョンで書き出したページと読書メモは、新しいバージョンを初めて起動したときに新しい形式に書き直され、元のファイルは Aobana のデータフォルダの <code>export-backup</code> に残ります。</p>

        <p><b>Q</b> で、検索・メディア・カスタムの表示中の検索欄や絞り込み欄に移り、入力内容を選択できます。</p>
        <h2 data-new="keys">ショートカット</h2>
        <p><span class="kbd-key">Q</span> 検索バー · <span class="kbd-key">D</span>/<span class="kbd-key">↓</span> 次へ · <span class="kbd-key">A</span>/<span class="kbd-key">↑</span> 前へ · <span class="kbd-key">C</span> 文脈 · <span class="kbd-key">S</span> お気に入り · <span class="kbd-key">F</span> ふりがな · <span class="kbd-key">?</span> ヘルプ · <span class="kbd-key">Esc</span> 閉じる</p>
        <p><span class="g-new" data-in="keys"><span class="kbd-key">1</span>〜<span class="kbd-key">6</span> 上のタブ（左から） · <span class="kbd-key">0</span> 露草のアイコン · <span class="kbd-key">7</span> ショートカット一覧 · <span class="kbd-key">8</span> 終了のメニュー</span></p>

        <h2 id="reibun">Anki アドオン: Aobana Reibun</h2>
        <!--reibun-->
        <p>Aobana Reibun（例文）は、Anki のカードに日本語の例文を入れるアドオンです。Aobana を使うと、手持ちの字幕・書籍・漫画・オーディオブック・カスタムのファイルから例文を選び、ふりがな、作品名、前後の文脈を、漫画ならそのページの画像、オーディオブックならその文の音声も一緒に入れます。Aobana が動いていなければアドオンが起動し、終わったら止めます。</p>
        <ul>
          <li><b>まとめて入れる</b> — Anki の「ツール → Aobana Reibun → Run」でデッキ全体に、ブラウザでは選んだノートに入れます。フィールドが埋まっているときは、スキップ・置き換え・追加から選べます。</li>
          <li><b>復習中に 1 枚ずつ</b> — <span class="kbd-key">Ctrl+Shift+W</span>（Mac では <span class="kbd-key">⌘+Shift+W</span>）を押すと、今のカードに Aobana の例文が入ります。</li>
          <li><b>ほかの 2 つのソース</b> — Nadeshiko（API キーが必要）と Immersion Kit（キー不要）の例文も、スクリーンショットと音声つきで入れられます（<span class="kbd-key">Ctrl+Shift+O</span>・<span class="kbd-key">Ctrl+Shift+K</span>、Mac では <span class="kbd-key">⌘+Shift+O</span>・<span class="kbd-key">⌘+Shift+K</span>）。</li>
          <li><b>i+1 の既知語</b> — Anki が開いている間、Aobana はアドオンを通してデッキの語を読めます。<a href="/?tab=settings#set-known-words">設定</a>の「既知語」で「Anki から取り込む」を押します。「一時停止のカードを除く」で、一時停止したカードだけのノートを除けます。Anki の中身は変わりません。</li>
        </ul>
        <p>Anki の「ツール → アドオン」で「アドオンを入手...」を押し、上のコードを入力するとインストールできます。AnkiAutoImage のコードから作り始めました。</p>

        <h2>表示と設定</h2>
        <p>言語、テーマ、アクセント、アニメーションは「設定 → 一般」で変えられます。アニメーションをオフにすると、フェードやスライドがすぐに終わります。ショートカット一覧は ? キー、右上のボタン（パソコン）、このガイドの上のボタンで開けます。</p>

        <h2>アプリの終了</h2>
        <p>上部バーの右端にある ✕ を押して選びます。ブラウザのタブを閉じるだけでは止まりません。</p>
        <ul>
          <li><b>Aobana を終了</b> — Aobana を止め、そのウィンドウを閉じます。使ったタブは開いたまま「Aobana を終了しました」と表示され、次に起動したときに「検索」を開きます。ブラウザは、何も操作していないタブしかページから閉じられません。</li>
          <li><b>タブを残して終了</b> — タブはそのページのまま残り、次に起動すると、新しいタブを開かずにそのタブを使います。</li>
        </ul>
        <p>インデックス作成、ライブラリの点検、照合の実行中は終了しません。先にそれを中止してください。</p>
        <p>Aobana は「Aobana」という名前のウィンドウで動いていて、最初は最小化されています（macOS では閉じています）。そのウィンドウを閉じても終了します。macOS と Linux では、これらの実行中は先に確認があります。表示したいときは、「設定 → 一般」で「コンソールウィンドウ」（macOS と Linux では「Aobana のウィンドウ」）を「表示」にします。macOS では、Dock のアイコンを右クリックして「ログを表示」を選ぶと、すぐに表示されます。</p>

        <h2>スマートフォン（Android）</h2>
        <p>Termux:Widget のショートカット「Aobana」をタップすると起動し、ブラウザで開きます。起動中にもう一度タップすると、Aobana のタブに戻ります。開くブラウザは、「設定 → 詳細」の「開くブラウザ」で選べます。</p>
        <ul>
          <li><b>終了</b> — ✕ の「Aobana を終了」で Aobana が止まり、Termux も閉じます。「タブを残して終了」はタブをそのページのまま残します。Termux で Ctrl-C を押すか、セッションを閉じても「Aobana を終了」と同じように終了します。Android の設定から Termux を止めるのではなく、この方法で終了してください。</li>
          <li><b>ブラウザ</b> — Yomitan が使えるのは Firefox と Edge です。ショートカットは「設定 → 詳細」の「開くブラウザ」で選んだブラウザで開きます（入っていないときは既定のブラウザで開きます）。Firefox を使うときは、最近使ったアプリに残しておいてください。スワイプして閉じたあとは、ショートカットが新しいタブで Aobana を開きます。Chrome などの Chromium 系ブラウザでは、Aobana 用に開いたタブを使い回します。</li>
          <li><b>Yomitan と戻る操作</b> — Yomitan は、文字のないところをタップすると閉じます。戻るボタンや戻るジェスチャーは、開いているメニューやパネルを先に閉じます。</li>
        </ul>
      `,
      en: `
        <h1>Guide</h1>
        <p class="lead">How to use Aobana (露草).</p>

        <h2>What Aobana is</h2>
        <p>An app for searching Japanese example sentences in the subtitle files, e-books, manga, audiobooks and text files you own. Everything runs on this device, and nothing is sent to the internet (at start it asks GitHub whether a newer version exists, and downloads one only when you choose to update). Searches understand conjugations and readings, and sentences are shown with furigana.</p>

        <h2>1. Add your files</h2>
        <p>Aobana reads <code>.srt</code>, <code>.ass</code> and <code>.ssa</code> (subtitles), <code>.epub</code> (e-books), <code>.mokuro</code> (manga), <code>.srt</code> with <code>.m4b</code>, <code>.mp3</code> or other audio (audiobooks), and <code>.txt</code> and <code>.md</code> (Custom). Other formats, including <code>.pdf</code>, are ignored. From an <code>.ass</code>, only the Japanese dialogue is read: Chinese and English lines, most signs and drawings are left out; recognized small furigana lines are attached to their dialogue. Unusual layouts may lose ruby. The <a href="/?tab=settings">Settings</a> tab shows where the folders are and lets you change them, or turn off a media type you don't use.</p>
        <pre>Subtitles folder/
├─ Show A/
│   ├─ Show A S01E01.srt
│   └─ Show A S01E02.srt
└─ Show B/
    └─ Season 1/                ← sub-folders inside a show folder are fine
        └─ Show B 第01話.srt

Books folder/
├─ [Author] Title.epub
└─ any sub-folder/
    └─ [Author] Title.epub

Manga folder/
└─ Series A/
    ├─ Series A 01.mokuro
    └─ Series A 02.mokuro

Audiobooks folder/
└─ Book A/
    ├─ Book A 01.srt
    └─ Book A 01.m4b           ← audio can also live in an audio folder

Custom folder/
└─ Lyrics/                     ← the folder's name becomes the category
    ├─ Song A.txt
    └─ Notes.md</pre>
        <ul>
          <li><b>Give each show its own folder.</b> The top folder's name becomes the show's name. A subtitle file placed directly in the subtitles folder is read as a show of its own, named after the file.</li>
          <li>Episode numbers are read from file names such as <code>S01E02</code>, <code>第2話</code> or <code>- 02</code>.</li>
          <li>A book's title and author come from the EPUB's metadata, or, when that is missing, from the file name <code>[Author] Title.epub</code>.</li>
          <li><b>Give each manga series its own folder.</b> The folder's name becomes the series' name, and each file's name its volume's. A <code>.mokuro</code> file is what <a href="https://github.com/kha-white/mokuro" target="_blank" rel="noopener">mokuro</a> writes when it runs OCR on manga pages. Aobana reads only its text, so the images are not needed. The text is what mokuro read: Aobana corrects some common misreadings, but others, and missed words, stay.</li>
          <li><b>Audiobooks are off until you turn them on in the <a href="/?tab=settings">Settings</a> tab.</b> Put a subtitle timed to the audiobook (<code>.srt</code>) in the audiobooks folder to search it sentence by sentence. With the audio file of the same name anywhere in the audiobooks folder (<code>.m4b</code>, <code>.mp3</code> and others), or the only audio file beside the only subtitle in a folder, ▶ on a result plays from that sentence. "Match", under "Audio for books" in the <a href="/?tab=library">Library</a> tab, finds which audiobook reads which book, and a matched book then plays its audiobook in the Media tab, Reading mode and the Saved tab. Copying audio, the even loudness, the pause between sentences and exports with audio need ffmpeg (playing alone does not).</li>
          <li><b>Give each Custom category its own folder.</b> The top folder's name becomes the category's name. Each line is searchable, and a blank line separates paragraphs (a lyric's verses). A kana reading written after a kanji word (漢字(かな), 漢字（かな）, 漢字《かな》, or a word that starts with ｜) shows as furigana; turn this off under the Custom folder in the <b>Settings</b> tab. In an <code>.md</code> file, headings create sections, and only the text is read: formatting marks, link addresses, images and table borders are left out. Each table row and each item of a nested list is read as one line. When a parent page lists links to its subpages, that order is used.</li>
        </ul>

        <h2>2. Build the index</h2>
        <p>Press "Index library" in the <a href="/?tab=library">Library</a> tab. Every sentence is analyzed into a search database; a large library can take much longer than a few minutes. Progress shows the current phase and committed files. Stop keeps completed work; run the same operation again to continue. Later runs only process files that were added, changed or removed, so run it again whenever your files change. With "Stay awake during long tasks" on, in Settings → Advanced, the device does not go to sleep until "Check", "Index library" or "Match" finishes (the screen may still turn off).</p>
        <p>To index one media type only, turn the others off in the Settings tab. When subtitles, books, audiobooks or Custom files were added, you first see how large the databases will get and how long it will take (manga alone starts at once, with no estimate); past 10 GB in total, Aobana asks before it starts, as searches get slower. "Check" on the "Library Check" tab finds subtitles, books and Custom files that are not Japanese, and duplicates, and leaves the ones you tick out of the index (nothing is moved or deleted). Bilingual subtitles are indexed with their Japanese part only.</p>

        <p>Subtitles can be UTF-8, UTF-16 with a BOM, Shift-JIS, EUC-JP or ISO-2022-JP. Times with a comma or a dot are both read, and an ASS file named .srt is still read as ASS. Check library lists files it could not read fully, files it cannot read, and files with no Japanese lines. "Add to next index" marks the listed subtitles to be read again at the next "Index library"; it does not start indexing. "Convert to UTF-8" keeps a copy of each original file, converts it, and checks the library again. Press "Index library" afterward to update search. "Optimize tables" prepares the search tables without reading your files again.</p>
        <p>For each group of duplicates, choose the file to keep, "Keep all" or "Not chosen". "Apply" chooses the recommended file for its group, and "Apply all recommendations" does so for every group not yet chosen; pressing either again undoes only what that press chose. In the other lists, untick any file you want to keep in the index. Then save with "Save choices". To restore files, tick them in the saved list and save with "Include the ticked files again". Press "Index library" afterward to update search. Two subtitle files are copies when at least 90% of their lines match both ways (books: 50% of sentences), or when they are a SubPlz set or the same file. To keep a copy other than the recommended one, it must match every file of its group that way.</p>
        <h2 data-new="search">3. Search</h2>
        <ul>
          <li><b>Search conjugated forms</b>: <code>食べる</code> also finds 食べた, 食べて and so on, and the reading <code>たべる</code> works too.</li>
          <li><span class="g-new" data-in="search"><b>Filters</b></span>: [[click|tap]] the search box (or press <span class="kbd-key">Q</span>) to open its menu of filters: Exact, Contains, Exclude, Reading and Ruby only. The word in the box takes the filter, shown as a colored tag inside the box; select words first to put it on those. Press a filter again to remove it. Typing <code>-酒</code>, <code>*国*</code>, <code>名＝めい</code> or <code>"食べて"</code> and then a space makes a filter too. <span class="kbd-key">=</span> sets a reading for the word before it, <span class="kbd-key">←</span> <span class="kbd-key">→</span> move between filters, and <span class="kbd-key">Backspace</span> turns a filter back into text.</li>
          <li><b>Exact</b> matches exactly what you typed. Wrapping the query in quotes (<code>"食べて"</code>) does the same. <span class="g-new" data-in="search">Inside a longer search, <code>"食べて"</code> finds that word exactly as typed and the other words as usual (<code>"食べて" 猫</code> does not find 猫が食べた). With two or more words in the box and none selected, Exact applies to the whole search. Exact on the whole search and Contains don't go together: the one picked last stays (Ctrl+Z, or ⌘Z on a Mac, brings the other back).</span></li>
          <li><span class="g-new" data-in="search"><b>Search inside words</b></span>: <code>*</code> (or <code>＊</code>) at an end stands for more text there: a kana, a kanji, a letter or a digit, never only punctuation or the line's end. In the middle it stands for any text, or none. <code>*国*</code> finds 国 inside a word, as in 外国人. An end without <code>*</code> must fall where a word starts or ends: <code>国*</code> finds words that start with 国 (国家), <code>*国</code> words that end with it (中国). A <code>*</code> in the middle can span several words: <code>ば*ほど</code> finds lines such as 知れば知るほど. Letters and digits match in either width and case. An end without <code>*</code> that is a symbol must fall at the start or end of the line: <code>*♪</code> finds lines that end with ♪, <code>「*</code> lines that start with 「. A <code>*</code> next to a symbol means some text there: <code>*？！*</code> finds ？！ with text before and after it. A <code>*</code> in the middle does not cross a sentence end (。！？) or a closing quote or bracket (」』）), and Recommended puts pieces far apart last. It works with a reading too: <code>生*＝せい</code> finds 生 read せい at a word's start (生活), <code>*生＝せい</code> at its end (学生). A reading cannot go with a <code>*</code> inside the word (<code>学*生＝がくせい</code>). i+1 works with one starred word such as <code>*憬*</code>: each line's target is the word the pattern falls in (not with a <code>*</code> in the middle, as in <code>ば*ほど</code>). With Exact on, or in quotes, <code>*</code> is searched as itself.</li>
          <li><span class="g-new" data-in="search"><b>Spelling variants</b></span>: a word is also found written another way. 沢田 finds 澤田, 飲む finds 呑んだ, and 林檎 finds りんご and リンゴ. "Spelling variants" in <a href="/?tab=settings">Settings</a> → General turns each kind off. Exact finds only the way you typed it.</li>
          <li><b>Exclude</b>: put <code>-</code> before a word, after a space, to exclude lines containing it. With Japanese input on, the same key types <code>ー</code>, the long-vowel mark, and that works too. For example, <code>チェーン -チェーンロック</code> searches for チェーン without チェーンロック. Exclusions stack: <code>食べる -食べない -食べたい</code> leaves out forms such as 食べない, 食べなかった and 食べたい. Put the word in quotes (<code>-"なる"</code>) to leave out only that exact text: なった and other forms stay.</li>
          <li><b>Search by reading</b>: join a word and its reading with <code>＝</code> or <code>=</code> to find only that reading (<code>名＝めい</code> finds the 名 in 有名, <code>名＝な</code> the one in 名前). Exclusions take a reading too (<code>-行く＝ゆく</code>). Without ruby, the reading is a guess, shown with a dotted underline; if the same work gives the word ruby elsewhere, that reading is used.</li>
          <li><b>Ruby only</b>: in a search by reading, keeps only matches whose reading is in the ruby.</li>
          <li><b>Sort</b>: recommended (easy-to-read lengths first), longest, shortest, easiest, hardest, chronological, latest first, random. Easiest and hardest need known words imported. Your choice is remembered. <span class="g-new" data-in="search">Equally ranked lines, such as lines of the same length, take turns between the media, one line each; "Equally ranked lines" in Settings → General changes this.</span></li>
          <li><b>All / Subs / Books / Manga / Audio / Custom</b>: the buttons at the top of the sidebar choose what to search. Also remembered.</li>
          <li><b>Filter by title</b>: [[click|tap]] a title in the sidebar to search inside it only. [[Click|Tap]] it again to remove it. <span class="g-new" data-in="search">To pick several, turn on "Filtered" above the title list.</span></li>
          <li><b>♪ Only lines with audio</b>: the switch beside the title filter (on a phone, beside the search box) keeps only the audiobook sentences whose audio file is there. It shows while Audiobooks is on.</li>
        </ul>

        <p>A Search page query keeps running when you change tabs. A new content search in Media replaces it; browsing or filtering the title list does not. Indexing, table preparation and moving or deleting a database interrupt searches so the database can be updated. Check library only reads your files and does not interrupt a search.</p>
        <h2 data-new="known">Known words and i+1</h2>
        <p>Import a list of words you know, and an i+1 menu appears beside the sort. An i+1 sentence has one word you don't know: the one you searched, or another word if you already know that one. Search in kana and only that reading counts: からい leaves out lines that write つらい. "i+1 first" puts those sentences on top (under Recommended, then the ones with the fewest unknown words); "i+1" shows just them. <span class="g-new" data-in="known">"i+0" shows the sentences with no word you don't know, "i+2" and "i+3" those with two or three, and "0 known" those with no word you know besides the one searched. When the level you picked has no sentences, the nearest one that has some is shown. Unless the menu is off, each word you don't know has a fine line under it.</span> Search one word and each sentence shows how many of its words you know, like "5/8 known", even with i+1 off (particles and the like don't count). On an i+1 sentence the number is colored. Turn the counts off in Settings and only the i+1 sentences are marked, with "i+1". The <a href="/?tab=media">Media</a> list also sorts by "Easiest" and "Hardest", and each work then shows the share of its words you know, and the share of its sentences with no unknown word (i+0) and with one (i+1). Lists are imported in <a href="/?tab=settings#set-known-words">Settings</a> under "Data", in "Known words".</p>
        <ul>
          <li><b>From a file</b>: one word per line, a file saved with Anki's "Notes in Plain Text" export, or a Jiten or Migaku export. Before importing, you can check which columns hold the word and its reading.</li>
          <li><b>From Anki</b>: with Anki open and Aobana Reibun installed, "Import from Anki" lets you pick decks. By default it takes the words of mature cards, with an interval of 21 days or more. "Update from Anki" reads the same decks again later. The imported list keeps working with Anki closed.</li>
        </ul>
        <h2 data-new="cards">Sentence buttons</h2>
        <ul>
          <li><b>★</b> saves it to Favorites, with a note if you like, in the box that opens. Enter starts a new line; "Save" or Shift+Enter (Ctrl+Enter, or ⌘+Enter on a Mac) saves. You find them in the <a href="/?tab=saved">Saved</a> tab (stored in this browser, with a copy kept by Aobana).</li>
          <li><b>The down arrow</b> (under the other buttons) shows the surrounding context.</li>
          <li><b>ふ</b> shows or hides furigana.</li>
          <li><b>Open in Reading mode</b> (right of Open in Media) opens Reading mode at the sentence; Back returns to the search. <span class="g-new" data-in="cards">Your place is not saved until you press "Save place" at the bottom right of Reading mode, which adds the work to "Continue reading".</span></li>
          <li><b>▶</b> (audiobooks) plays the audio from the sentence, and on into the next result while Autoplay is on. "Copy audio" copies a link that adds the audio when pasted into Anki.</li>
          <li><b>Copy sentence</b> (right of Open in Reading mode) copies the sentence: with its furigana while furigana is shown, and the searched word in bold. It pastes as it is into Anki and other rich editors; where only text goes, the reading follows its word in （）.</li>
        </ul>

        <h2 data-new="media">Media</h2>
        <p>The <a href="/?tab=media">Media</a> tab lists every indexed show, book, manga series, audiobook and Custom category. In the list, "Content" searches the lines of every work on the tab, and a hit opens its work at that line. "Titles" also lists the episodes, chapters, volumes and Custom folders and files whose names match, under "Inside the works", the matching part of each name in bold. In a Custom folder, it lists the matching folders first, then the files under "Inside the folders". Open one to read its episodes, chapters or volumes in order; manga lines carry their page number. <span class="g-new" data-in="media">[[Click|Tap]] it to open that page in Reading mode (as with "Open in Reading mode", your place is not saved until you press "Save place").</span> The path's ← and →, the browser's Back and Forward, and reload bring a page back as you left it: its search, sort, loaded titles and scrolling position. A page opened by [[clicking|tapping]] a name in the path, a row or a tab opens without its search. Returning from another app tab keeps the current Media view. Subtitle seasons use explicit folder or filename clues, with OVA, special and film groups when recognized. Unclassified episodes stay as ordinary rows. One group opens by default; multiple groups start collapsed, and your open groups restore on return. [[Click|Tap]] the active tab at the top to scroll that page to the top.</p>

        <h2 data-new="reader">Reading mode</h2>
        <p>On subtitle, book and manga pages, press "Reading mode" to read from the original file (subtitle, EPUB or mokuro); if the file cannot be read, indexed text is shown with a notice. In Custom, folders and files of .txt and .md have "Reading mode" too, and it reads the original file in the same way. In Audiobooks, "Reading mode" on a book's page reads it chapter by chapter: ▶ before a sentence plays from it to the chapter's end, and "Play from here to the end" in the top bar plays on through the next chapters and volumes. <span class="g-new" data-in="reader">A book's page lists each volume's chapters; open one to see its sentences, or press its "Open in Reading mode from here" to read from that chapter.</span> "Open in Reading mode" on a search result opens it at that sentence. <span class="g-new" data-in="reader">Opened this way, your place is not saved; press "Save place" at the bottom right to add the work to "Continue reading".</span> "Search this work" (Q, Ctrl+F, or ⌘F on a Mac) lists, in order, the work's sentences that have a word, and goes to the one you [[click|tap]]. "Exact" and "Ruby only" work as in Search. The layout (Paginated or Scroll) is its own setting, apart from the writing direction: subtitles default to "Scroll", books, manga and Custom to "Paginated" <span class="g-new" data-in="reader">(audiobooks start horizontal and scrolled, and can be vertical and paginated too)</span>. Your reading progress is saved automatically for each work. A work holds up to 100 bookmarks (B adds one at your place, or removes it). They are listed in the "Bookmarks" tab of Contents and in the Saved tab. "Notes" (the N key) keeps a note at your place, with the text you selected first as its quote (a quote can also be saved on its own). Notes and the text can be copied with or without furigana, and notes can be copied as plain text or Markdown. The works you read and their notes are listed under "Continue reading" and "Reading notes" in the <a href="/?tab=saved">Saved</a> tab. Places, bookmarks and notes can be exported and imported under "Data" in <a href="/?tab=settings#lib-reader-backup">Settings</a>. Display options are kept separately for subtitles, books, manga, audiobooks and Custom, and can be changed inside Reading mode or under "Reading mode" in <a href="/?tab=settings#set-reader">Settings</a>.</p>
        <p>← and → (or A and D) turn the page in the direction the text runs, and Space and Page Down go forward. In an audiobook or a book matched with one, Space plays and pauses, and while its player is open ← and → go to the sentence before or after. [[Clicking|Tapping]] the screen's edges, the mouse wheel and swiping on a touch screen turn pages too; Display turns the edge [[clicks|taps]] and the wheel off separately. Besides the text's width and height, Display sets the side and top-and-bottom margins: the least space between the screen's edge and the text. In vertical subtitles, manga shown as text, <span class="g-new" data-in="reader">audiobooks</span> and Custom files, 1–2 digits and ! or ? sit side by side in one character's space; longer numbers and abbreviations in capitals (NHK) stand upright one character at a time. Words with small letters, URLs and code stay sideways. A book shown from its own file keeps that file's layout.</p>
        <p>With an audiobook's "Pause between sentences" set to "Set time", the audio stops for the time you set after each sentence, then plays the next: time to repeat each sentence, or to say it aloud. Media and Search take theirs from "Media" in the <a href="/?tab=settings#set-line-pause-audio">Settings</a> tab, and Reading mode from Display. "Set time" stops where the book is silent, so it works for books indexed with "Find silences in the audio" on, in the <a href="/?tab=library#lib-silence-scan">Library</a> tab (about 1 to 4 minutes per 100 hours of audio).</p>

        <h2>Saved and exports</h2>
        <p>In the <a href="/?tab=saved">Saved</a> tab, "Favorites" lists the sentences you starred, each note under its sentence. "Edit" changes a note, and a sentence without one has "Add a note". You can choose the order (Newest first, Oldest first, By work, With notes first), and pick one work when your favorites come from two or more.</p>
        <p>"Export" in Favorites and Reading notes saves the whole list, or one item, as a file. "Select" lets you tick items and export only those, and "Tick not exported" ticks the ones not exported yet. What an export wrote shows "Exported" and the day. "Export as text" writes .txt, .md or .html (no audio); "Export with audio" writes one HTML page with the audio inside, which plays without the internet (audiobook sentences have audio, and so does any line its work's audiobook also reads). "Include the context", on by default, adds the lines around each item. For favorites, turning "Include where it's from" off leaves out each sentence's title and place. Nothing is downloaded: the file goes to the export folder (<code>Documents/Aobana/Exports</code> for the installed app, <code>exports</code> in the Aobana folder on a phone). "Open" in the notice opens it.</p>
        <p>"Open exports folder", beside the heading, opens that list's folder (not on a phone). A page with audio has its own player: ▶ on each line, "Play all", a speed and a volume. Space plays and pauses, ← and → go a line back or on; with nothing played yet, Space starts the first card on the screen. On every page, a button at the top picks one of four themes (Aobana's, without Sepia), and the あ / A button puts the page's own words in Japanese or English (the cards stay as written). Pages and reading notes exported by an earlier version are rewritten in the new format the first time a new version starts; the originals stay in <code>export-backup</code> in Aobana's data folder.</p>

        <p><b>Q</b> focuses and selects the visible search or filter field on Search, Media and Custom. It is a quick way to start again.</p>
        <h2 data-new="keys">Keyboard shortcuts</h2>
        <p><span class="kbd-key">Q</span> search bar · <span class="kbd-key">D</span>/<span class="kbd-key">↓</span> next · <span class="kbd-key">A</span>/<span class="kbd-key">↑</span> previous · <span class="kbd-key">C</span> context · <span class="kbd-key">S</span> favorite · <span class="kbd-key">F</span> furigana · <span class="kbd-key">?</span> help · <span class="kbd-key">Esc</span> close</p>
        <p><span class="g-new" data-in="keys"><span class="kbd-key">1</span> to <span class="kbd-key">6</span> the tabs at the top (from the left) · <span class="kbd-key">0</span> the Aobana icon · <span class="kbd-key">7</span> keyboard shortcuts · <span class="kbd-key">8</span> the quit menu</span></p>

        <h2 id="reibun">Anki add-on: Aobana Reibun</h2>
        <!--reibun-->
        <p>Aobana Reibun (例文, "example sentences") is an Anki add-on that fills your cards with Japanese example sentences. With Aobana, it picks a sentence from your own subtitles, books, manga, audiobooks and Custom files, with its furigana, the title it comes from, the lines around it, for manga the page's image, and for an audiobook the sentence's audio. If Aobana is not running, the add-on starts it and stops it when done.</p>
        <ul>
          <li><b>A whole deck at once</b>: "Tools → Aobana Reibun → Run" fills a deck, and the Browser fills the notes you select. When a field is already filled, you choose to skip it, replace it or add to it.</li>
          <li><b>One card while reviewing</b>: <span class="kbd-key">Ctrl+Shift+W</span> (<span class="kbd-key">⌘+Shift+W</span> on a Mac) puts an Aobana sentence on the current card.</li>
          <li><b>Two more sources</b>: Nadeshiko (needs an API key) and Immersion Kit (no key) add sentences with a screenshot and audio (<span class="kbd-key">Ctrl+Shift+O</span>, <span class="kbd-key">Ctrl+Shift+K</span>; <span class="kbd-key">⌘+Shift+O</span>, <span class="kbd-key">⌘+Shift+K</span> on a Mac).</li>
          <li><b>Known words for i+1</b>: while Anki is open, Aobana can read your decks' words through the add-on. Press "Import from Anki" under "Known words" in <a href="/?tab=settings#set-known-words">Settings</a>. "Leave out suspended cards" leaves out notes whose cards are all suspended. Nothing in Anki changes.</li>
        </ul>
        <p>To install it, open "Tools → Add-ons" in Anki, press "Get Add-ons..." and enter the code above. It started from AnkiAutoImage's code.</p>

        <h2>Appearance and settings</h2>
        <p>Language, theme, accent and Animations are in Settings → General; with Animations off, fades and slides end at once. The keyboard shortcuts open with the ? key, the button at the top right (on a computer) or the button at the top of this guide.</p>

        <h2>Quitting</h2>
        <p>Press the ✕ at the right of the top bar and choose. Closing the browser tab does not stop Aobana.</p>
        <ul>
          <li><b>Quit Aobana</b>: stops Aobana and closes its window. A tab you have used stays open and says Aobana has quit; the next time you start Aobana, it opens Search. Browsers let a page close only a tab nothing was done in.</li>
          <li><b>Quit and keep tabs</b>: the tabs stay on their page, and the next start uses them instead of opening a new tab.</li>
        </ul>
        <p>While an index, a library check or a match is running, Aobana does not quit: stop it first.</p>
        <p>Aobana runs in a window titled "Aobana", minimized at first (on macOS, closed). Closing that window quits too; on macOS and Linux it asks first while one of these runs. To see it, set "Console window" ("Aobana window" on macOS and Linux) to "Shown" in Settings → General. On macOS, right-click the icon in the Dock and choose "Show Log" to see it at once.</p>

        <h2>On a phone (Android)</h2>
        <p>Tap the "Aobana" shortcut of Termux:Widget to start it; it opens in your browser. Tapping it again while Aobana runs goes back to its tab. Settings → Advanced → "Browser to open" picks the browser.</p>
        <ul>
          <li><b>Quitting</b>: "Quit Aobana" in the ✕ menu stops Aobana and closes Termux. "Quit and keep tabs" leaves the tab on its page. Ctrl-C in Termux, or closing its session, quits as "Quit Aobana" does. Quit this way rather than stopping Termux from Android's settings.</li>
          <li><b>Browser</b>: Yomitan works in Firefox and Edge. The shortcut opens the browser picked in Settings → Advanced → "Browser to open" (or the default browser if it is not installed). When using Firefox, keep it in your recent apps: after it has been swiped away, the shortcut opens Aobana in a new tab. In Chrome and other Chromium browsers, the shortcut reuses the tab it opened for Aobana.</li>
          <li><b>Yomitan and Back</b>: Yomitan closes when you tap where there is no text. The Back button or gesture closes an open menu or panel first.</li>
        </ul>
      `,
    };
    const REIBUN_CODE = '1429349152';
    // A gesture written [[mouse|touch]]: the first word with a mouse, the second on a touch screen
    const GUIDE_GESTURE = /\[\[([^|\]]*)\|([^\]]*)\]\]/g;
    function reibunTop() {
      if (!REIBUN_CODE) return `<div class="guide-top"><span class="guide-version">Aobana Reibun</span></div>`;
      const code = esc(REIBUN_CODE);
      return `<div class="guide-top"><span class="guide-version">Aobana Reibun</span>` +
        `<code id="reibun-code">${code}</code>` +
        `<button class="btn" onclick="copyReibunCode(this)">${esc(t('reibun_copy'))}</button>` +
        `<a class="btn" href="https://ankiweb.net/shared/info/${code}" target="_blank" rel="noopener">AnkiWeb</a></div>`;
    }
    async function copyReibunCode(btn) {
      if (await copyOrSelect(REIBUN_CODE, document.getElementById('reibun-code'))) btn.textContent = t('update_copied');
    }
    function initGuideTab() {
      setTitle(t('tab_guide'));
      document.getElementById('guide-body').innerHTML =
        `<div class="guide-top"><span class="guide-version guide-version-main">Aobana ${esc(APP_VERSION)}</span>` +
        `<button class="btn" id="guide-changelog" onclick="openChangelog()">${esc(t('changelog'))}</button>` +
        `<button class="btn" onclick="openWelcome()">${esc(t('welcome_again'))}</button>` +
        `<button class="btn" onclick="toggleShortcutsModal()">${esc(t('sc_title'))}</button></div>` +
        GUIDE[LANG].replace('<!--reibun-->', reibunTop()).replace(GUIDE_GESTURE, (m, mouse, touch) => TOUCH_ONLY ? touch : mouse);
      guideFrameGaps(document.getElementById('guide-body'));
      guideToc();
      if (location.hash === '#reibun') document.getElementById('reibun').scrollIntoView({ block: 'start' });
    }

    function guideFrameGaps(body) {
      body.querySelectorAll('code, .kbd-key').forEach(el => {
        const before = el.previousSibling, after = el.nextSibling;
        el.classList.toggle('gap-before', !!before && /[（(/〜]$/.test(before.nodeType === 3 ? before.data : ''));
        el.classList.toggle('gap-after', !!after && /^[）)/〜]/.test(after.nodeType === 3 ? after.data : ''));
      });
    }

    function guideToc() {
      const body = document.getElementById('guide-body');
      const heads = [...body.querySelectorAll('h2')];
      if (heads.length < 2) return;
      heads.forEach((h, i) => { if (!h.id) h.id = 'guide-' + (i + 1); });
      // A section this version added or rewrote: a blue dot after its heading, its entry here and
      // the contents button, all kept until the Guide is opened again after it was seen
      const fresh = h => h.dataset.new && newsNow().has('guide:' + h.dataset.new);
      newsMark(body, false);
      // What such a section added is underlined, so a long section shows what to read; gone with its dot
      body.querySelectorAll('.g-new').forEach(s => s.classList.toggle('on', newsNow().has('guide:' + s.dataset.in)));
      guideNewsWatch(body);
      const anyFresh = heads.some(fresh);
      const nav = document.createElement('nav');
      nav.className = 'guide-toc';
      nav.setAttribute('aria-label', t('guide_toc'));
      nav.innerHTML = `<button type="button" class="icon-btn guide-toc-btn" aria-expanded="false" aria-label="${esc(t('guide_toc'))}" title="${esc(t('guide_toc'))}"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"><path d="M6 7h12M6 12h12M6 17h12"/></svg><span>${esc(t('guide_toc'))}</span>${anyFresh ? newsDotHtml() : ''}</button>`
        + `<ol class="guide-toc-list" hidden>${heads.map(h => `<li><a role="button" tabindex="0" data-to="${esc(h.id)}">${esc(h.textContent.trim().replace(/^\d+\.\s*/, ''))}${fresh(h) ? newsDotHtml() : ''}</a></li>`).join('')}</ol>`;
      (body.querySelector('h1') || body).append(nav);
      const button = nav.querySelector('.guide-toc-btn'), list = nav.querySelector('.guide-toc-list');
      const links = [...list.querySelectorAll('a')];
      const mark = () => {
        const line = (parseFloat(pageVar('--bar-h')) || 0) + 32;
        let at = 0;
        heads.forEach((h, i) => { if (h.getBoundingClientRect().top <= line) at = i; });
        links.forEach((a, i) => a.toggleAttribute('aria-current', i === at));
      };
      button.onclick = () => {
        const open = list.hidden;
        list.hidden = !open;
        button.setAttribute('aria-expanded', String(open));
        if (open) { mark(); list.querySelector('[aria-current]')?.scrollIntoView({ block: 'nearest' }); }
      };
      // A section is a button with no link behind it, so a long press on a phone opens no link menu.
      links.forEach((a, i) => {
        a.onclick = e => {
          e.preventDefault();
          closeGuideToc();
          heads[i].scrollIntoView({ block: 'start' });
        };
        a.onkeydown = e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); a.click(); } };
      });
      document.addEventListener('click', e => { if (!nav.contains(e.target)) closeGuideToc(); });
      let ticking = false;
      window.addEventListener('scroll', () => {
        if (list.hidden || ticking) return;
        ticking = true;
        requestAnimationFrame(() => { ticking = false; mark(); });
      }, { passive: true });
    }
    // A new section counts as seen once each of its underlined parts has had its last line on
    // screen below the top bar, however fast the page went by; a jump over it (a contents entry,
    // End) does not count. The Guide tab's own dot goes with the last (notices.js newsSeen).
    function guideNewsWatch(body) {
      const left = new Map();
      body.querySelectorAll('.g-new.on').forEach(s => {
        if (!left.has(s.dataset.in)) left.set(s.dataset.in, new Set());
        left.get(s.dataset.in).add(s);
      });
      if (!left.size) return;
      let ticking = false, jumping = false, jumpTimer = 0;
      const stop = () => {
        window.removeEventListener('scroll', onScroll);
        window.removeEventListener('keydown', onKey);
        clearTimeout(jumpTimer);
      };
      const look = () => {
        ticking = false;
        const top = parseFloat(pageVar('--bar-h')) || 0;
        left.forEach((parts, key) => {
          parts.forEach(s => {
            const r = s.getBoundingClientRect();
            if (r.bottom > top && r.bottom <= innerHeight) parts.delete(s);
          });
          if (!parts.size) { left.delete(key); newsSeen('guide:' + key); }
        });
        if (!left.size) stop();
      };
      const pauseJump = () => {
        jumping = true;
        clearTimeout(jumpTimer);
        jumpTimer = setTimeout(() => { jumping = false; look(); }, 180);
      };
      const onKey = e => { if (e.key === 'End' || e.key === 'Home') pauseJump(); };
      const onScroll = () => {
        if (jumping) { pauseJump(); return; }
        if (!ticking) { ticking = true; requestAnimationFrame(look); }
      };
      window.addEventListener('keydown', onKey, { passive: true });
      window.addEventListener('scroll', onScroll, { passive: true });
      requestAnimationFrame(look);
    }
    function closeGuideToc() {
      const list = document.querySelector('.guide-toc-list');
      if (!list || list.hidden) return false;
      list.hidden = true;
      document.querySelector('.guide-toc-btn').setAttribute('aria-expanded', 'false');
      return true;
    }

