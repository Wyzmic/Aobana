    // The box holds the query as chips and the text still being typed. A chip is only a view of the search
    // text: the form sends the same `q`, `exact` and `ruby_only` the routes read, so a link reads back the
    // same. 完全一致 on one word is that word in quotes (`"食べて"`, engine.split_quoted_terms); on several
    // words with none selected it is the whole search (`exact=on`). ルビのみ needs a reading chip.
    const SB_WS = /[\s　]/u, SB_MINUS = '-－ーｰ', SB_QUOTES = '"“”';
    const SB_KANJI = /[\p{Script=Han}〆ヵヶ]/u, SB_KANA_ONLY = /^[ぁ-ゖァ-ヴヷ-ヺー↓↑・／＼/\\]+$/u;
    const sbHasStar = s => /[*＊]/u.test(s);
    const sbHasQuote = s => /["“”]/u.test(s);
    const sbStartsMinus = s => !!s && SB_MINUS.includes(s[0]);
    const sbReadingBad = w => sbHasStar(w) ? 'star' : sbHasQuote(w) ? 'quote' : sbStartsMinus(w) ? 'minus' : '';
    function sbExactBad(x) {
      const sw = sbSwap('exact', x);
      if (!sw) return 'star';
      const bare = sw.x.replace(/^[-－ーｰ]+/u, '');
      if (!bare) return 'minus';
      const u = sbUnquote(bare);
      if (!u || !/[^*＊\s　]/u.test(u) || sbHasStar(u)) return 'star';
      return sbHasQuote(u) ? 'quote' : '';
    }
    function sbExcludeBad(x) {
      const bare = (x || '').replace(/^[-－ーｰ]+/u, '');
      if (!bare) return 'minus';
      if (sbTermToChip('-' + bare, false)?.k === 'exclude') return '';
      if (sbHasStar(bare)) return 'star';
      if (sbHasQuote(bare)) return 'quote';
      return '';
    }
    // 部分一致 on word x: a lone minus, nothing but stars, or a quote left in it (*"国* took every term after it)
    function sbContainsBad(x) {
      const bare = (x || '').replace(/^[-－ーｰ]+/u, '');
      if (!bare) return 'minus';
      const clean = sbDropQuotes(sbUnquote(bare));
      if (!/[^*＊\s　]/u.test(clean)) return 'star';
      return sbHasQuote(clean) ? 'quote' : '';
    }
    // A word with a kanji and its reading, typed so far (平均＝, 平均＝へ): { v, r }, else null
    function sbReadingTyped(x) {
      const m = /^([^＝=]+)[＝=]([^＝=]*)$/u.exec(x);
      return m && !sbReadingBad(m[1]) && SB_KANJI.test(m[1]) && (!m[2] || SB_KANA_ONLY.test(m[2])) ? { v: m[1], r: m[2] } : null;
    }
    // 構う＝ with no reading after it is the word alone
    const sbNoOpenReading = x => { const m = sbReadingTyped(x); return m && !m.r ? m.v : x; };
    // 平均＝ｈ while the IME has only the ｈ of へ: 平均＝, so the menu's rows do not change at each letter
    function sbNoHalfKana(x) {
      const cut = x.replace(/[a-zａ-ｚ]+$/iu, '');
      return cut !== x && sbReadingTyped(cut) ? cut : x;
    }
    // Why a menu row makes no chip of word x: a message (sb_no_…), '-' when the chip it would make is one sbSettle
    // does not keep, '' when it makes one. 読み: a word with a kanji, alone or with the reading typed after its ＝
    function sbPickBad(k, x) {
      if (k === 'reading') return sbReadingBad(x) || (SB_KANJI.test(x) && !/[＝=]/u.test(x) || sbReadingTyped(x) ? '' : '-');
      // 行く＝ゆく in quotes is searched as those very characters and finds nothing; -行く＝ゆく the same. A word
      // with its reading has no 完全一致, as it has no 部分一致 (sbSettle)
      if (k !== 'exclude' && sbReadingTyped(x.replace(/^[-－ーｰ]+/u, ''))) return '-';
      const bad = k === 'exact' ? sbExactBad(x) : k === 'exclude' ? sbExcludeBad(x) : sbContainsBad(x);
      return bad || (sbSettle(sbChipOf(k, sbSwap(k, x).x)).done ? '' : '-');
    }
    // A refused row's line: its message, or its own description when it has none
    const sbBadText = (bad, own) => bad && bad !== '-' ? t('sb_no_' + bad) : own;
    // A word made into a chip of kind k: 国 → *国*, -酒 → 酒, "食べて" → 食べて
    // An excluded word stays excluded: 部分一致 on -飲む is -*飲む*, 完全一致 -"飲む", as the search reads them
    function sbChipOf(k, x) {
      const bare = sbNoOpenReading(x.replace(/^[-－ーｰ]+/u, ''));
      if (k !== 'reading' && k !== 'exclude' && bare !== x && bare) { const c = sbChipOf(k, bare); return { k: 'exclude', v: c.k === 'exact' ? '"' + c.v + '"' : c.v }; }
      if (k === 'exclude') {
        const parsed = bare ? sbTermToChip('-' + bare, false) : null;
        return { k: 'exclude', v: parsed && parsed.k === 'exclude' ? parsed.v : bare };
      }
      return k === 'reading' ? Object.assign({ k, v: x, r: '' }, sbReadingTyped(x)) : k === 'contains' ? { k, v: sbHasStar(x) ? x : '*' + x + '*' }
        : { k, v: sbUnquote(x) };
    }
    // A chip as typed, made what it is: 部分一致's word in stars, 完全一致's out of its quotes, 除外's without its
    // minus. Done only when its search text reads back as the same chip (sbTermToChip), so a reload and ⌘Z keep it.
    // Not done: a star in a 完全一致 or 読み chip's word (`star`), or a field left empty. One rule for every
    // way a chip being typed ends, and for the menu's rows (sbPickBad)
    function sbSettle(c) {
      const v = c.v || '', r = c.r || '';
      if (c.k === 'reading') {
        const bad = sbReadingBad(v) || (sbHasStar(r) ? 'star' : sbHasQuote(r) ? 'quote' : '');
        const back = !bad && !SB_WS.test(v + r) && sbTermToChip(v + '＝' + r, false);
        return { done: !!back && back.k === 'reading' && back.v === v && back.r === r, bad };
      }
      if (c.k === 'exact') {
        const u = sbUnquote(v);
        const bad = sbHasStar(v) ? 'star' : sbHasQuote(u) ? 'quote' : '';
        const back = !bad && sbTermToChip('"' + u + '"', false);
        const done = !!back && back.k === 'exact' && back.v === u;
        if (done) c.v = u;
        return { done, bad: bad || (back && back.k === 'exclude' ? 'minus' : '') };
      }
      if (c.k === 'exclude') {
        const bare = sbNoOpenReading(v.replace(/^[-－ーｰ]+/u, ''));
        const parsed = bare ? sbTermToChip('-' + bare, false) : null;
        if (parsed && parsed.k === 'exclude') { c.v = parsed.v; return { done: true, bad: '' }; }
        const bad = sbHasStar(bare) ? 'star' : sbHasQuote(bare) ? 'quote' : '';
        return { done: false, bad };
      }
      if (c.k === 'contains') {
        const clean = sbDropQuotes(sbUnquote(v));
        const w = sbHasStar(clean) ? clean : '*' + clean + '*';
        const bad = sbHasQuote(clean) ? 'quote' : '';
        // 丸＝がん or -国 in stars reads back as text or as 除外: no 部分一致 of its own
        const back = !bad && !SB_WS.test(clean) && sbTermToChip(w, false);
        const done = !!back && back.k === 'contains' && back.v === w;
        if (done) c.v = w;
        return { done, bad: bad || (back && back.k === 'exclude' ? 'minus' : '') };
      }
      return { done: true, bad: '' };
    }
    // A 読み chip not done, as text: one ＝ between word and reading (none added when the word holds one);
    // `bare`, the word alone
    const sbReadingText = (c, bare) => !c.v ? '' : bare ? c.v : c.v + (/[＝=]/u.test(c.v) ? '' : '＝') + (c.r || '');
    // Quotes inside stars mean nothing: *"国"* is *国* (as it stood, a search that finds no line)
    function sbDropQuotes(term) {
      const m = /^([*＊]*)["“”]([^"“”*＊\s　]+)["“”]([*＊]*)$/u.exec(term);
      return m && (m[1] || m[3]) ? m[1] + m[2] + m[3] : term;
    }
    // 完全一致 and 部分一致 on one word: the newer pick takes the word's place, "国" → *国*, *国* or 国* → "国".
    // { x, from }: the word for the new chip, and the kind it was before, if any; null for 完全一致 on a
    // word with a star inside it (ば*ほど), which no 完全一致 can be
    function sbSwap(k, x) {
      // An excluded word keeps its minus outside: -"国" → -*国*, never *-"国"*
      const minus = k !== 'exclude' && x.length > 1 && SB_MINUS.includes(x[0]) ? x.match(new RegExp('^[' + SB_MINUS + ']+'))[0] : '';
      if (minus) { const sw = sbSwap(k, x.slice(minus.length)); return sw && { x: '-' + sw.x, from: sw.from }; }
      if (k === 'contains' && sbUnquote(x) !== x) return { x: sbUnquote(x), from: 'exact' };
      if (k !== 'exact' || !sbHasStar(x)) return { x, from: null };
      const inner = sbUnquote(x).replace(/^[*＊]+|[*＊]+$/gu, '');
      return inner && !sbHasStar(inner) ? { x: inner, from: 'contains' } : null;
    }
    // A reading on a word with a star at its start or end (生*＝せい, *生＝せい), which stays text: a reading all the same
    function sbIsStarReading(term) {
      if (!term || sbHasQuote(term) || SB_MINUS.includes(term[0])) return false;
      const eq = term.search(/[＝=]/u);
      if (eq <= 0 || eq >= term.length - 1) return false;
      const w = term.slice(0, eq), r = term.slice(eq + 1), inner = w.replace(/^[*＊]+|[*＊]+$/gu, '');
      return sbHasStar(w) && !!inner && !sbHasStar(inner) && SB_KANJI.test(inner) && SB_KANA_ONLY.test(r);
    }
    const sbHasStarReading = q => sbSplitTerms(q || '').some(sbIsStarReading);
    function sbSplitTerms(q) {
      const out = []; let cur = '', quoted = false;
      for (const ch of q) {
        if (SB_QUOTES.includes(ch)) quoted = !quoted;
        if (!quoted && SB_WS.test(ch)) { if (cur) out.push(cur); cur = ''; } else cur += ch;
      }
      if (cur) out.push(cur);
      return out;
    }
    // A minus inside the stars or quotes is a slip for one before them: *-国* is -*国*, "-食べて" is -"食べて"
    function sbSlip(term) {
      const m = /^([*＊]+|["“”])[-－]+(?=[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}〆ヵヶ])/u.exec(term);
      return m ? '-' + m[1] + term.slice(m[0].length) : term;
    }
    // One typed term as a chip, or null when it stays text: what was typed is never dropped
    function sbTermToChip(term, exactOn) {
      term = sbDropQuotes(term);
      const slip = sbSlip(term);
      if (slip !== term) return sbTermToChip(slip, exactOn);
      // "食べて": 完全一致 on that word; with a star it stays text, as a star in quotes is the star itself
      if (term.length > 2 && SB_QUOTES.includes(term[0]) && SB_QUOTES.includes(term[term.length - 1])) {
        const v = term.slice(1, -1);
        return sbHasStar(v) || /["“”\s　]/u.test(v) ? null : { k: 'exact', v };
      }
      if (!term || SB_QUOTES.includes(term[0])) return null;
      if (term.length > 1 && SB_MINUS.includes(term[0])) {
        const rest = term.replace(new RegExp('^[' + SB_MINUS + ']+'), '');
        // -"食べる" and -*飲む* are exclusions too, kept as typed: the search leaves out that spelling, or any line with it inside
        const c = rest ? sbTermToChip(rest, exactOn) : null;
        // -構う＝かまう: the word with that reading left out, as the search reads it, sent with the full-width ＝
        if (c && c.k === 'reading') return { k: 'exclude', v: c.v + '＝' + c.r };
        if (/[＝=]/u.test(rest)) return null;
        if (c && c.k === 'exact' && c.v) return { k: 'exclude', v: '"' + c.v + '"' };
        if (c && c.k === 'contains') return { k: 'exclude', v: c.v };
        return rest && !sbHasStar(rest) && !/[＝=]/u.test(rest) && !sbHasQuote(rest) ? { k: 'exclude', v: rest } : null;
      }
      const eq = term.search(/[＝=]/u);
      if (eq > 0 && eq < term.length - 1) {
        const w = term.slice(0, eq), r = term.slice(eq + 1);
        // A star inside the word or in the reading is not possible: it stays text, and the search says so.
        // A word with no kanji or a reading not in kana (2+2=4, a=b) is no reading: text, as the search reads it
        return sbHasStar(r) || sbHasStar(w) || sbHasQuote(w) || sbHasQuote(r) || /[＝=]/u.test(r) || !SB_KANJI.test(w) || !SB_KANA_ONLY.test(r) ? null : { k: 'reading', v: w, r };
      }
      // A quote inside stars stays text: as a chip it read every term after it as inside its quote
      if (!exactOn && sbHasStar(term) && /[^*＊]/u.test(term) && !sbHasQuote(term)) return { k: 'contains', v: term };
      return null;
    }
    const sbIsWhole = c => c.k === 'exact' && c.v == null;
    // 部分一致, on its own or on an excluded word (-*国*): none goes with the whole search's 完全一致
    const sbIsStarred = c => c.k === 'contains' || (c.k === 'exclude' && sbHasStar(c.v || ''));
    const sbUnquote = s => s.length > 2 && SB_QUOTES.includes(s[0]) && SB_QUOTES.includes(s[s.length - 1]) ? s.slice(1, -1) : s;
    // A chip as the query spells it
    const sbChipText = c => c.k === 'exact' ? (c.v ? '"' + c.v + '"' : '') : c.k === 'contains' ? c.v
      : c.k === 'exclude' ? '-' + c.v : c.k === 'reading' ? c.v + '＝' + c.r : '';
    const sbChipShown = c => c.k === 'reading' ? c.v + '＝' + c.r : c.v || '';
    // A chip's word without its condition: "食べて" → 食べて, *国* → 国, 語＝ご → 語 (a star inside stays: ば*ほど)
    const sbPlainWord = c => c.k === 'contains' ? (c.v || '').replace(/^[*＊]+|[*＊]+$/gu, '') : c.v || '';
    // What row k of the menu does to chip c while c is the one open: { bad } when the two cannot go together,
    // { on, gone, to } when the press takes that condition off (`gone`, what goes; `to` null: the word is plain text
    // again), else { to }, the chip it becomes. 除外 holds one more condition inside: -*日*, -"日", -構う＝かまう
    function sbRowOnChip(k, c) {
      const v = c.v.replace(c.k === 'exclude' ? /^[-－ーｰ]+/u : /^/u, '');
      if (k === c.k) {
        const inner = k === 'exclude' ? sbTermToChip(v, false) : null;
        return { on: true, gone: k === 'reading' ? sbReadingText(c, !c.r) : v, to: inner && inner.k !== 'exclude' ? inner : null };
      }
      if (c.k === 'exclude') {
        const read = sbReadingTyped(v), held = read ? 'reading' : sbHasStar(v) ? 'contains' : sbUnquote(v) !== v ? 'exact' : '';
        if (held === k) {
          const word = read ? read.v : k === 'exact' ? sbUnquote(v) : sbPlainWord({ k, v });
          // -ば*ほど and -"ー" are no 除外 without theirs
          return sbHasStar(word) || !sbSettle({ k: 'exclude', v: word }).done ? { bad: '-' }
            : { on: true, gone: read ? '＝' + read.r : k === 'exact' ? '" "' : '*', to: { k: 'exclude', v: word } };
        }
        if (k === 'reading') { const bad = sbPickBad(k, v); return bad ? { bad } : { to: { k: 'exclude', v: v + '＝' } }; }
      }
      // The chip as the search text spells it; one not finished, its word as typed
      const now = Object.assign({}, c), done = c.k !== 'reading' && sbSettle(now).done;
      const x = done ? sbChipText(now) : c.k === 'reading' ? sbReadingText(c, !c.r) : c.k === 'exclude' ? '-' + v : v;
      const bad = sbPickBad(k, x);
      return bad ? { bad } : { to: sbChipOf(k, sbSwap(k, x).x) };
    }
    // The chips and the typed text as the routes' parameters: { q, exact, ruby_only }
    function sbToParams(chips, draft) {
      const exact = chips.some(sbIsWhole);
      // A slip typed and searched at once goes as the chip it makes: *-国* as -*国*. A term that makes no chip
      // (a star under the whole search's 完全一致) goes as typed
      const typed = (draft || '').trim().split(/([\s　]+)/u).map(sbDropQuotes)
        .map(w => sbSlip(w) !== w && sbTermToChip(w, exact) ? sbSlip(w) : w).join('');
      const q = [...chips.map(sbChipText).filter(Boolean), typed].filter(Boolean).join(' ');
      return { q, exact, ruby_only: chips.some(c => c.k === 'ruby') };
    }
    // One plain word under the whole search's 完全一致 is that word's own 完全一致 (`"藤"`): the same
    // lines, and no mark standing alone beside one word. The word, or '' when the search is not that
    function sbOneExact(q, exact) {
      const terms = exact ? sbSplitTerms(q) : [];
      const w = terms.length === 1 ? terms[0] : '';
      return w && !sbHasStar(w) && !/["“”＝=]/u.test(w) && !SB_MINUS.includes(w[0]) ? w : '';
    }
    // { q, exact, ruby_only } back into chips and the text left over
    function sbParse({ q = '', exact = false, ruby_only = false } = {}) {
      const chips = [], rest = [];
      const one = sbOneExact(q, exact);
      if (one) return { chips: [{ k: 'exact', v: one }], draft: '' };
      if (exact) chips.push({ k: 'exact' });
      for (const term of sbSplitTerms(q)) {
        const c = sbTermToChip(term, exact);
        if (c) chips.push(c); else rest.push(term);
      }
      // ルビのみ needs a reading: on a link with none it showed a chip that did nothing
      if (ruby_only && (chips.some(c => c.k === 'reading') || rest.some(sbIsStarReading))) chips.push({ k: 'ruby' });
      return { chips, draft: rest.join(' ') };
    }
    const sbKindName = k => ({ exact: t('exact'), contains: t('sb_contains'), exclude: t('sb_exclude'), reading: t('sb_reading'), ruby: t('ruby_only') })[k];
    // A chip shows its kind as an icon in the kind's colour; the menu's rows show the icon beside the full name
    const SB_ICONS = {
      exact: '<path fill="currentColor" stroke-width="1" d="M5 16V12a5 5 0 0 1 5-5v2.5A2.5 2.5 0 0 0 7.5 12H10v4zM14 16V12a5 5 0 0 1 5-5v2.5a2.5 2.5 0 0 0-2.5 2.5H19v4z"/>',
      contains: '<path d="M12 4.5v15M5.5 8.25l13 7.5M18.5 8.25l-13 7.5"/>',
      exclude: '<circle cx="12" cy="12" r="8.5"/><path d="M8 12h8"/>',
      reading: '<path d="M8 4.5h8"/><rect x="5" y="9" width="14" height="11" rx="2"/>',
      ruby: '<path stroke-width="3" d="M7 5h10"/><rect x="5" y="10" width="14" height="10" rx="2" opacity=".45"/>',
    };
    const sbKindIcon = (k, named) => `<span class="sb-ico"${named ? '' : ` role="img" title="${esc(sbKindName(k))}" aria-label="${esc(sbKindName(k))}"`}>`
      + svgIcon(SB_ICONS[k], 'class="dd-ico" width="15" height="15" aria-hidden="true"') + '</span>';
    // A recent search as typed: its words, then each condition as typed (-酒, *国*, 好く＝すく, "食べて"),
    // 完全一致 for the whole search and ルビのみ as their icons, last
    function sbHistoryHtml(h) {
      const { chips, draft } = sbParse(h);
      const tail = { exact: 1, ruby: 2 };
      const order = chips.slice().sort((a, b) => ((sbIsWhole(a) || a.k === 'ruby') ? tail[a.k] : 0) - ((sbIsWhole(b) || b.k === 'ruby') ? tail[b.k] : 0));
      const words = draft ? `<span class="sb-hw">${esc(draft)}</span>` : '';
      const ruby = chips.some(c => c.k === 'ruby');
      return words + order.filter(c => c.k !== 'ruby').map(c => sbChipText(c)
        ? `<span class="sb-htyped" data-k="${c.k}"${ruby && c.k === 'reading' ? ' data-ruby="on"' : ''}>${esc(sbChipText(c))}</span>`
        : `<span class="sb-hpill" data-k="${c.k}">${sbKindIcon(c.k)}</span>`).join('');
    }

    // Set by initSearchBar: the box's own functions for app.js (the form's submit, the Q key)
    let sbSync = null, sbOpen = null, sbSubmit = null;
    // With no options, the Search tab's box. Another box passes its form, its
    // input, an id for its menu, the search it opens with, its own 完全一致 and ルビのみ checkboxes, the
    // `mediaRuby` (its ルビのみ kept apart from the Search tab's), `grey` (the empty box's text: what it searches), and `submit(p)`, which runs its search from the parameters
    function initSearchBar(o = {}) {
      const main = !o.form;
      const form = o.form || document.querySelector('form.search-bar');
      const wrap = form && form.querySelector('.search-input-wrap');
      const draft = o.draft || (wrap && wrap.querySelector('input[name="q"]'));
      if (!draft || draft.dataset.sb) return null;
      draft.dataset.sb = '1';
      const id = o.id || 'sb';
      const exactInput = main ? document.getElementById('exact-input') : o.exactEl, rubyInput = main ? document.getElementById('ruby-only-input') : o.rubyEl;
      const rubyKept = () => o.mediaRuby ? store.get('media_ruby_only_pref') : store.get('ruby_only_pref');
      const phone = () => matchMedia('(max-width: 720px)').matches;
      const touch = () => matchMedia('(pointer: coarse)').matches;
      const S = { chips: [], open: false, active: -1, note: null, focusChip: -1, editing: null, sel: [] };
      const has = k => S.chips.some(c => c.k === k);
      const hasWhole = () => S.chips.some(sbIsWhole);

      wrap.classList.add('sb-wrap');
      const field = document.createElement('div');
      field.className = 'search-input sb-field';
      draft.classList.remove('search-input'); draft.classList.add('sb-draft');
      draft.setAttribute('role', 'combobox'); draft.setAttribute('aria-autocomplete', 'list');
      draft.setAttribute('aria-expanded', 'false'); draft.setAttribute('aria-controls', id + '-menu');
      wrap.insertBefore(field, draft); field.appendChild(draft);
      const menu = document.createElement('div');
      menu.className = 'dd-menu sb-menu'; menu.id = id + '-menu'; menu.setAttribute('role', 'listbox');
      wrap.appendChild(menu);
      const under = document.createElement('p');
      under.className = 'reading-note sb-note-under'; under.hidden = true; under.setAttribute('role', 'status');
      (main ? document.querySelector('[data-tab-panel="search"] .phone-row') || form : o.noteAfter || form).after(under);

      const start = sbParse(main ? { q: PARAMS.get('q') || '', exact: PARAMS.get('exact') === 'on', ruby_only: PARAMS.get('ruby_only') === 'on' } : o.start || {});
      // The words loaded back as they are, with no space added: Backspace edits the last word at once,
      // and a second word starts with a space typed
      S.chips = start.chips; draft.value = start.draft || '';
      // ルビのみ is a plain switch, kept: only a press on its row changes it, with or without a reading
      // in the box. A search opened with a reading shows that search's own, and stores nothing
      let rubyOn = S.chips.some(c => c.k === 'reading') || sbHasStarReading(draft.value) ? S.chips.some(c => c.k === 'ruby') : rubyKept() === 'on';
      const rubyKey = o.mediaRuby ? 'media_ruby_only_pref' : 'ruby_only_pref';
      // Every bar of the page that keeps the same switch shows the change at once (Media's 本文 bar and Reading mode's)
      const setRubyOn = on => {
        rubyOn = on;
        if (o.mediaRuby) store.set('media_ruby_only_pref', on ? 'on' : 'off'); else store.set('ruby_only_pref', on ? 'on' : 'off');
        window.dispatchEvent(new CustomEvent('sb-ruby', { detail: { key: rubyKey, on, from: draft } }));
      };
      window.addEventListener('sb-ruby', e => {
        if (e.detail.key !== rubyKey || e.detail.from === draft || e.detail.on === rubyOn) return;
        rubyOn = e.detail.on;
        renderAll();
      });

      // ルビのみ is no chip of its own: it is drawn as the reading chips' second colour
      const lastChip = () => { let n = S.chips.length - 1; while (n >= 0 && S.chips[n].k === 'ruby') n--; return n; };
      function chipHtml(c, i) {
        if (c.k === 'ruby') return '';
        const name = sbKindName(c.k) + (sbChipShown(c) ? ' ' + sbChipShown(c) : '');
        let val = '';
        if (S.editing && S.editing.i === i) {
          if (c.k === 'reading') val = `<input class="sb-in" type="search" data-f="v" value="${esc(c.v)}" placeholder="${esc(t('sb_word'))}" aria-label="${esc(t('sb_word'))}" autocomplete="off" spellcheck="false"><span class="sb-eq">＝</span><input class="sb-in" type="search" data-f="r" value="${esc(c.r || '')}" placeholder="${esc(t('sb_reading_of'))}" aria-label="${esc(t('sb_reading_of'))}" autocomplete="off" spellcheck="false">`;
          else val = `<input class="sb-in" type="search" data-f="v" value="${esc(c.v || '')}" aria-label="${esc(sbKindName(c.k))}" autocomplete="off" spellcheck="false">`;
        } else if (sbChipShown(c)) val = `<span class="filter-chip-name">${esc(sbChipShown(c))}</span>`;
        return `<span class="filter-chip sb-chip${S.focusChip === i ? ' sb-focus' : ''}" data-k="${c.k}"${c.k === 'reading' && has('ruby') ? ' data-ruby="on"' : ''} data-i="${i}" tabindex="-1">`
          + `${sbKindIcon(c.k)}${val}`
          // Not a Tab stop: Tab means the menu's rows; a chip's own keys are ←, → and Delete
          + `<button type="button" data-rm="${i}" tabindex="-1" aria-label="${esc(t('remove_filter', { f: name }))}">${CLOSE_SVG}</button></span>`;
      }
      // The whole search's 完全一致 first and ルビのみ last, the rest as added (a stable sort)
      function orderChips() {
        const editing = S.editing && S.chips[S.editing.i];
        // The switch on and a reading in the box: the reading chips' second colour, and `ruby_only` sent
        S.chips = S.chips.filter(c => c.k !== 'ruby');
        if (rubyOn && (S.chips.some(c => c.k === 'reading') || sbHasStarReading(draft.value))) S.chips.push({ k: 'ruby' });
        const rank = c => sbIsWhole(c) ? 0 : c.k === 'ruby' ? 2 : 1;
        S.chips = S.chips.map((c, n) => [c, n]).sort((a, b) => (rank(a[0]) - rank(b[0])) || a[1] - b[1]).map(x => x[0]);
        if (editing) S.editing.i = S.chips.indexOf(editing);
      }
      // How a chip being typed ends: the one rule the menu's rows check too
      const settleChip = sbSettle;
      // A chip still being typed, left by a pick of another row or by the search going: as finishEdit leaves it.
      // Left for a switch (`toSwitch`), a 読み chip's word goes on without its ＝: the switch says what it is
      function dropUnfinished(toSwitch) {
        const e = S.editing; if (!e) return;
        S.editFrom = null;
        const c = S.chips[e.i], chip = field.querySelector(`.sb-chip[data-i="${e.i}"]`);
        S.editing = null;
        if (!c) return;
        chip?.querySelectorAll('.sb-in').forEach(inp => { c[inp.dataset.f] = inp.value.trim(); });
        const { done, bad } = settleChip(c);
        if (done) {
          if (sbIsStarred(c) && hasWhole()) S.chips = S.chips.filter(x => !sbIsWhole(x));
          return;
        }
        if (bad && !toSwitch) say(sbKindName(c.k) + ': ' + t('sb_no_' + bad));
        const text = c.k === 'reading' ? sbReadingText(c, toSwitch) : c.v;
        S.chips.splice(e.i, 1);
        if (text) draft.value = (draft.value ? draft.value + ' ' : '') + text;
      }
      function renderChips() {
        orderChips();
        // A chip's box taken away mid-conversion sends its compositionend nowhere: the IME guard lets go here
        const lost = document.activeElement;
        if (isComposing && lost && field.contains(lost) && lost.classList.contains('sb-in')) isComposing = false;
        field.querySelectorAll('.sb-chip').forEach(e => e.remove());
        draft.insertAdjacentHTML('beforebegin', S.chips.map(chipHtml).join(''));
        if (S.editing) {
          const inp = field.querySelector(`.sb-chip[data-i="${S.editing.i}"] .sb-in[data-f="${S.editing.f}"]`);
          if (inp) { inp.focus(); inp.setSelectionRange(inp.value.length, inp.value.length); }
        }
        draft.placeholder = S.chips.length ? '' : t(o.grey || 'placeholder');
        field.querySelectorAll('.sb-in').forEach(fitIn);
        fitDraft();
        settled = draft.value;
      }
      // A font as the canvas takes it: the longhands, since a computed `font` can be empty
      const fontOf = cs => [cs.fontStyle, cs.fontWeight, cs.fontSize, cs.fontFamily].join(' ');
      // A chip's own box is as wide as what is typed in it, one letter at least: its text where the closed chip's
      // name was, its frame and padding drawn into the gaps beside it (search.css .sb-in), so an opened chip is as
      // wide as the closed one
      function fitIn(inp) {
        const cs = getComputedStyle(inp), em = parseFloat(cs.fontSize) || 14;
        const ctx = fitIn.ctx || (fitIn.ctx = document.createElement('canvas').getContext('2d'));
        ctx.font = fontOf(cs);
        const frame = parseFloat(cs.paddingLeft) + parseFloat(cs.paddingRight) + parseFloat(cs.borderLeftWidth) + parseFloat(cs.borderRightWidth);
        inp.style.width = Math.ceil(Math.max(em, ctx.measureText(inp.value || inp.placeholder || '').width) + frame) + 'px';
      }
      field.addEventListener('input', e => {
        if (!e.target.classList.contains('sb-in')) return;
        fitIn(e.target);
        // The box may have grown a line: the menu under it moves at once (the observer below waits for a frame)
        fitMenu();
        if (!e.isComposing && e.inputType !== 'insertCompositionText') spaceEnds(e.target);
        // The rows say what they do to the chip being typed
        if (S.open) { S.active = -1; renderMenu(); }
      });
      // The Enter that ends an IME conversion is the IME's, in every box and in a chip's own boxes (app.js isComposing)
      field.addEventListener('compositionstart', () => { isComposing = true; });
      // Safari confirms with an insertFromComposition, read by the box's input; Chrome and Firefox only with
      // composition text, so what the conversion ended with (a space, a ＝) is read here
      let confirmedByInput = false;
      field.addEventListener('compositionend', e => {
        isComposing = false; justConfirmed = true; setTimeout(() => { justConfirmed = false; }, 60);
        if (e.target.classList.contains('sb-in')) spaceEnds(e.target);
        else if (e.target === draft) {
          const done = confirmedByInput; confirmedByInput = false;
          if (!done && e.data && draft.value.slice(0, draft.selectionStart ?? 0).endsWith(e.data) && typedEnds(e.data, '')) return;
          if (S.open) renderMenu();
        }
      });
      // A space in a chip's own box finishes the chip, as a space after a typed term does (a reading's word
      // moves on to its reading); what came after the space goes on in the box
      function spaceEnds(inp) {
        const v = inp.value.replace(/^[\s　]+/u, ''), at = v.search(/[\s　]/u);
        if (at < 0) { if (v !== inp.value) { inp.value = v; fitIn(inp); } return; }
        const rest = v.slice(at).trim(), e = S.editing, c = e && S.chips[e.i];
        inp.value = v.slice(0, at);
        if (c && c.k === 'reading' && inp.dataset.f === 'v') {
          finishEdit('next');
          const r = field.querySelector(`.sb-chip[data-i="${S.editing?.i}"] .sb-in[data-f="r"]`);
          if (r && rest) { r.value = rest; fitIn(r); spaceEnds(r); }
          return;
        }
        finishEdit();
        if (!rest) return;
        draft.value = (draft.value.trim() ? draft.value.trim() + ' ' : '') + rest;
        draft.setSelectionRange(draft.value.length, draft.value.length);
        chipifyTyped('done'); renderAll(); tellPage();
      }
      // A chip taken away by hand: the page hears it as a change of the box, so a box emptied shows its list again
      let quiet = false;
      const tellPage = () => { quiet = true; try { draft.dispatchEvent(new Event('input')); } finally { quiet = false; } };
      // The typed text's own width, so an empty one beside the chips takes no line of its own (it wrapped
      // under them at 6em, an empty second line in the box); it still grows to the line's end
      const measureCtx = document.createElement('canvas').getContext('2d');
      const textWidth = s => { measureCtx.font = fontOf(getComputedStyle(draft)); return measureCtx.measureText(s).width; };
      function fitDraft() {
        const em = parseFloat(getComputedStyle(draft).fontSize) || 16;
        const text = draft.value || draft.placeholder;
        // Empty beside chips: the caret alone, close to the last chip (search.css .sb-empty): a phone's two chips left
        // no room on their line even for 1em
        draft.classList.toggle('sb-empty', !text);
        draft.style.flexBasis = text ? Math.ceil(Math.max(3 * em, textWidth(text) + 12)) + 'px' : '';
      }
      if (document.fonts) document.fonts.ready.then(fitDraft);
      function rows() {
        const r = [], w = typedText(), terms = sbSplitTerms(w);
        const one = w && terms.length === 1 ? w : '';
        // The words a row takes: the selected ones (grown to whole words), else the box's only word
        const sel = selWords(), words = sel ? sel.words : one ? [one] : [];
        const many = !sel && terms.length > 1;
        const ex = (k, live) => words.length && live ? '→ ' + live : t('sb_ex_' + k);
        // A row whose press takes its chips off says so, and only then shows 有効: with a word typed the press adds
        const offEx = gone => '→ ' + t('sb_ex_off', { v: gone.map(c => sbIsWhole(c) ? t('sb_whole') : sbChipShown(c)).filter(Boolean).join(LANG === 'ja' ? '、' : ', ') });
        if (S.note) r.push({ note: true });
        r.push({ head: t('sb_head') });
        const at = rowChip();
        if (at) for (const k of ['exact', 'contains', 'exclude', 'reading']) {
          const to = sbRowOnChip(k, at.c), own = t(k === 'exact' ? 'exact_title' : 'sb_d_' + k);
          r.push({ id: k, k, act: 'chip', on: !!to.on, off: !!to.bad, desc: sbBadText(to.bad, own),
            ex: to.bad ? '' : to.on ? '→ ' + t('sb_ex_off', { v: to.gone }) : '→ ' + sbChipText(to.to) + (k === 'reading' ? '…' : '') });
        }
        else {
          // Several words, none selected: the whole search. A star at a word's end goes (*国* → "国", sbSwap); one
          // inside it cannot be exact: in quotes a star is itself
          const bad = !many ? (words.map(x => sbPickBad('exact', x)).find(Boolean) || '') : '';
          const off = !!bad;
          const live = many ? t('sb_ex_all') : words.length && !off ? '→ ' + words.map(x => sbChipText(chipOf('exact', sbSwap('exact', x).x))).join(' ') : t('sb_ex_exact');
          // As pickExact: nothing typed takes every 完全一致 off; several words take the whole search's off when it is on
          const removes = !sel && !off && ((!terms.length && has('exact')) || (many && hasWhole()));
          r.push({ id: 'exact', k: 'exact', act: 'exact', on: removes, off, desc: sbBadText(bad, t('exact_title')),
            ex: off ? '' : removes ? offEx(S.chips.filter(c => c.k === 'exact')) : live });
        }
        if (!at) for (const k of ['contains', 'exclude', 'reading']) {
          const manyOff = k === 'reading' && words.length > 1;
          const bad = manyOff ? '' : (words.map(x => sbPickBad(k, x)).find(Boolean) || '');
          const off = manyOff || !!bad;
          const live = !off ? words.map(x => k !== 'reading' ? sbChipText(chipOf(k, sbSwap(k, x).x)) : sbChipText(chipOf(k, x)) + '…').join(' ') : '';
          // As pick: no selection, a chip of this kind and not one word typed
          const removes = !off && !sel && has(k) && terms.length !== 1;
          r.push({ id: k, k, act: 'new', on: removes, off, desc: manyOff ? t('sb_one_word') : sbBadText(bad, t('sb_d_' + k)),
            ex: off ? '' : removes ? offEx(S.chips.filter(c => c.k === k)) : ex(k, live) });
        }
        // ルビのみ on with no reading in the box: a grey line says it waits for one
        const waits = rubyOn && !has('reading') && !sbHasStarReading(draft.value);
        r.push({ id: 'ruby', k: 'ruby', act: 'toggle', on: rubyOn, desc: t('ruby_only_title'), ex: t(waits ? 'sb_ruby_next' : 'sb_ex_ruby') });
        return r;
      }
      function renderMenu() {
        if (!S.open) return;
        const rs = rows();
        S.sel = rs.filter(r => !r.note && !r.head);
        if (S.active >= S.sel.length || (S.active >= 0 && S.sel[S.active].off)) S.active = -1;
        let html = '', idx = 0;
        // Every row keeps its second line's room, so the menu stays one size as a row turns grey or ルビのみ goes on
        for (const r of rs) {
          if (r.note) { html += `<div class="sb-note-row" role="status"><span>${esc(S.note.text)}</span></div>`; continue; }
          if (r.head) { html += `<div class="sb-head" role="presentation"><span>${esc(r.head)}</span></div>`; continue; }
          const cls = `dd-item sb-row${r.sub ? ' sb-sub' : ''}${r.off ? ' sb-off' : ''}${S.active === idx ? ' sb-active' : ''}`;
          html += `<div class="${cls}" id="${id}-row-${idx}" role="option" data-idx="${idx}" data-k="${r.k}" aria-selected="${S.active === idx}" aria-disabled="${!!r.off}">`
            + `<span class="sb-tagcol">${sbKindIcon(r.k, true)}<span class="media-kind sb-tag">${esc(sbKindName(r.k))}</span></span>`
            + `<span class="sb-desc"><span>${esc(r.desc)}</span><span class="sb-ex">${esc(r.ex)}</span></span>`
            + `${r.on ? `<span class="sb-state">${esc(t('sb_on'))}</span>` : ''}</div>`;
          idx++;
        }
        menu.innerHTML = `<i class="sb-thumb" aria-hidden="true"></i>` + html;
        draft.setAttribute('aria-activedescendant', S.active >= 0 ? id + '-row-' + S.active : '');
        fitMenu();
      }
      function renderNote() {
        under.hidden = !(S.note && !S.open);
        if (!under.hidden) under.innerHTML = `<span>${esc(S.note.text)}</span>`;
      }
      // A panel between the box and the page that cuts off what passes its edges (Reading mode's drawer)
      function clipper() {
        for (let a = wrap.parentElement; a && a !== document.body; a = a.parentElement) {
          const cs = getComputedStyle(a);
          if (cs.overflowX !== 'visible' || cs.overflowY !== 'visible') return a;
        }
        return null;
      }
      // The menu is its own size: rows on one line, the box's width at least, over what stands beside the box
      // It shrinks only where the room ends: the window, the title list beside the page, or the panel it opens in,
      // whose clip hid it whole on a phone and cut its left side off on a desktop: there it is drawn fixed over the
      // panel, inside its edges. It fits above a phone's keyboard (visualViewport; the page's viewport resizes with it)
      function fitMenu() {
        if (!S.open) return;
        Object.assign(menu.style, { position: '', top: '', left: '', minWidth: '', maxWidth: '' });
        menu.style.removeProperty('--sb-room');
        const w = wrap.getBoundingClientRect(), clip = clipper();
        let lo = 12, hi = pageWidthNow() - 12;
        if (clip) {
          const c = clip.getBoundingClientRect();
          lo = Math.max(lo, c.left + 12); hi = Math.min(hi, c.right - 12);
          Object.assign(menu.style, { position: 'fixed', top: Math.round(w.bottom + 6) + 'px', left: Math.round(w.left) + 'px' });
        } else {
          // Never over the title list beside the page: it stops at the page's own left edge and wraps its rows
          lo = Math.max(lo, Math.min(w.left, document.querySelector('.main-content')?.getBoundingClientRect().left ?? 12));
        }
        const room = Math.max(0, Math.floor(hi - lo));
        menu.style.maxWidth = room + 'px';
        // The menu's own width (search.css --sb-menu-w) or the box's, whichever is wider, inside the room
        menu.style.setProperty('--sb-room', room + 'px');
        if (clip) menu.style.minWidth = `min(max(${Math.round(w.width)}px, var(--sb-menu-w)), ${room}px)`;
        // Wider than the room right of the box, it moves left, never past the room's left edge
        const m = menu.getBoundingClientRect();
        if (m.right > hi) {
          const shift = Math.max(Math.round(lo - m.left), Math.round(hi - m.right));
          menu.style.left = (clip ? Math.round(m.left + shift) : Math.min(0, shift)) + 'px';
        }
        const top = menu.getBoundingClientRect().top;
        let avail = innerHeight - top - 10;
        const vv = window.visualViewport;
        if (vv) avail = Math.min(avail, vv.offsetTop + vv.height - top - 10);
        menu.style.maxHeight = Math.max(140, Math.floor(avail)) + 'px';
        fitThumb();
      }
      // A window too short for the menu scrolls it; with a mouse the bar is drawn over the rows (search.css .sb-thumb),
      // so they keep their width
      function fitThumb() {
        const all = menu.scrollHeight, seen = menu.clientHeight, thumb = menu.querySelector('.sb-thumb');
        if (!thumb) return;
        thumb.hidden = all <= seen + 1;
        if (thumb.hidden) return;
        const room = seen - 6, tall = Math.max(24, room * seen / all);
        thumb.style.setProperty('--thumb-h', tall + 'px');
        thumb.style.setProperty('--thumb-y', 3 + (room - tall) * menu.scrollTop / (all - seen) + 'px');
      }
      menu.addEventListener('scroll', fitThumb, { passive: true });
      window.visualViewport?.addEventListener('resize', fitMenu);
      // The bar grows a line as a chip is typed or chips wrap: a menu drawn fixed under it moves down with it
      if (window.ResizeObserver) new ResizeObserver(() => fitMenu()).observe(wrap);
      const renderAll = () => { renderChips(); renderMenu(); renderNote(); };

      function openMenu() {
        if (S.open) return;
        // One menu at a time: the sort's or i+1's shuts (a press in the box stops its click, so the page's own
        // closing never saw it, and both stayed open)
        if (typeof closeMenus === 'function') closeMenus();
        S.open = true; S.active = -1;
        wrap.classList.add('sb-open'); draft.setAttribute('aria-expanded', 'true');
        renderMenu(); renderNote();
      }
      function closeMenu() {
        if (!S.open) return;
        S.open = false; S.active = -1;
        wrap.classList.remove('sb-open'); draft.setAttribute('aria-expanded', 'false'); draft.setAttribute('aria-activedescendant', '');
        menu.querySelectorAll('.sb-active').forEach(r => { r.classList.remove('sb-active'); r.setAttribute('aria-selected', 'false'); });
        renderNote();
      }
      // A docked row that slides away on a phone shuts its menu (search.js shutBarMenus)
      wrap.addEventListener('sb-close', closeMenu);
      // Q on any page opens its bar's menu (app.js); only Search's bar has a name the page knows
      draft.addEventListener('sb-open', () => openMenu());
      function say(text) { S.note = { text }; }
      // What the box holds, for the menu's rows: a letter the IME has not made a kana of yet is not there yet. A
      // press on a row can end the conversion before its click, with that letter left in the box: the row the
      // finger or mouse went down on still counts
      let pressedText = null;
      function typedText() {
        const w = draft.value.trim();
        return isComposing || draft.value === pressedText ? sbNoHalfKana(w) : w;
      }

      const past = [], future = [];
      // The box as it stands, a chip being typed with what is in its own boxes
      const state = () => {
        const chips = S.chips.map(c => Object.assign({}, c)), e = S.editing;
        if (e && chips[e.i]) field.querySelector(`.sb-chip[data-i="${e.i}"]`)?.querySelectorAll('.sb-in').forEach(inp => { chips[e.i][inp.dataset.f] = inp.value.trim(); });
        return { chips, draft: draft.value, ruby: rubyOn };
      };
      const sameState = (a, b) => JSON.stringify([a.chips, a.draft, a.ruby]) === JSON.stringify([b.chips, b.draft, b.ruby]);
      function remember(before) {
        if (sameState(before, state())) return;
        past.push(before); if (past.length > 10) past.shift();
        future.length = 0;
      }
      const changed = fn => { const before = state(); const r = fn(); remember(before); return r; };
      // The typed text as the last change of the chips left it: Ctrl+Z after typing takes the box back to it first
      let settled = '';
      function restore(s) {
        S.editing = null; S.editFrom = null; S.focusChip = -1; S.active = -1; S.note = null;
        // A chip still being typed when the step was kept comes back only if it was finished
        S.chips = s.chips.map(c => Object.assign({}, c)).filter(c => sbIsWhole(c) || c.k === 'ruby' || settleChip(c).done);
        draft.value = s.draft;
        if (s.ruby !== rubyOn) setRubyOn(s.ruby);
        renderAll(); draft.focus(); draft.setSelectionRange(draft.value.length, draft.value.length);
        tellPage();
      }
      // Each step is whole: what was typed since the last change of the chips is one step, a change of the chips
      // another. The browser's own undo never runs in the box: past the chips' steps it retyped a chip's word
      // letter by letter, and its redo typed -酒 again beside the 酒 chip
      function undo() {
        const now = state();
        if (draft.value !== settled) { future.push(now); restore(Object.assign({}, now, { draft: settled })); return true; }
        if (past.length) { future.push(now); restore(past.pop()); }
        return true;
      }
      function redo() { if (future.length) { past.push(state()); restore(future.pop()); } return true; }
      // Ctrl+Z (⌘Z) undoes, Ctrl+Shift+Z (⌘⇧Z) and Ctrl+Y redo; false when it is not such a key
      function undoKey(e) {
        if (!(e.ctrlKey || e.metaKey) || e.altKey) return false;
        const k = e.key.toLowerCase();
        const step = k === 'z' ? (e.shiftKey ? redo : undo) : k === 'y' && e.ctrlKey && !e.shiftKey ? redo : null;
        return !!step && step();
      }

      // The whole search's 完全一致 goes with neither 部分一致 nor a word's own 完全一致 (the search sent the word's
      // quotes inside the whole phrase and found nothing): the older one goes. The line under the bar says only
      // why something was not done; what a press changed is seen in the chips
      function addChip(c) {
        if (hasWhole() && (sbIsStarred(c) || (c.k === 'exact' && c.v != null))) S.chips = S.chips.filter(x => !sbIsWhole(x));
        S.chips.push(c);
      }
      function removeAt(i) {
        const [gone] = S.chips.splice(i, 1);
        return gone;
      }
      function chipToText(i) {
        const c = S.chips[i];
        removeAt(i);
        const text = sbChipText(c);
        if (text) draft.value = text + (draft.value ? ' ' + draft.value : '');
        S.focusChip = -1; S.editing = null; S.active = -1;
        renderAll(); draft.focus(); draft.setSelectionRange(text.length, text.length);
      }
      // A switch, or a row's second press, leaves a chip being typed as it is, its fields kept: only the chips it
      // names change
      function keepTyping(change) {
        const e = S.editing, c = e && S.chips[e.i];
        if (c) field.querySelector(`.sb-chip[data-i="${e.i}"]`)?.querySelectorAll('.sb-in').forEach(inp => { c[inp.dataset.f] = inp.value.trim(); });
        change();
        const i = c ? S.chips.indexOf(c) : -1;
        S.editing = i >= 0 ? { i, f: e.f } : null;
        // The chip edited where it stands is gone with the change: its step went with it
        if (!S.editing) S.editFrom = null;
      }
      function toggleFlag(k) {
        if (k === 'ruby') { setRubyOn(!rubyOn); return; }
        // The whole search's 完全一致 only: a word's own is not this switch
        if (k === 'exact' ? hasWhole() : has(k)) { S.chips = S.chips.filter(c => k === 'exact' ? !sbIsWhole(c) : c.k !== k); return; }
        if (k === 'exact' && S.chips.some(sbIsStarred)) {
          const gone = S.chips.filter(sbIsStarred);
          S.chips = S.chips.filter(c => !sbIsStarred(c));
          untag(gone.map(c => c.k === 'exclude' ? { k: 'exclude', v: '-' + c.v.replace(/^[*＊]+|[*＊]+$/gu, '') } : c));
        }
        // The whole search exact: each word's own 完全一致 goes back to a plain word, inside the whole phrase
        const words = k === 'exact' ? S.chips.filter(c => c.k === 'exact' && c.v) : [];
        if (words.length) {
          S.chips = S.chips.filter(c => !words.includes(c));
          draft.value = [draft.value.trim(), ...words.map(c => c.v)].filter(Boolean).join(' ');
        }
        if (k === 'exact') S.chips.unshift({ k }); else S.chips.push({ k });
      }
      // Chips whose condition is taken off: their words stay in the box as plain words, before what is typed there
      function untag(gone) {
        const words = gone.map(sbPlainWord).filter(Boolean);
        if (words.length) draft.value = [...words, draft.value.trim()].filter(Boolean).join(' ') + ' ';
      }
      function turnOff(k) {
        const gone = S.chips.filter(c => c.k === k);
        for (let i = S.chips.length - 1; i >= 0; i--) if (S.chips[i].k === k) removeAt(i);
        untag(gone);
        S.focusChip = -1;
      }
      const chipOf = sbChipOf;
      // The chip a row acts on: the one open, or the one ← stands on, with its word as typed so far. None while it has
      // no word, so a row pressed on an empty chip makes its own in its place
      function rowChip() {
        const i = S.editing ? S.editing.i : S.focusChip, chip = S.chips[i];
        if (!chip || chip.k === 'ruby' || sbIsWhole(chip)) return null;
        const c = Object.assign({}, chip);
        if (S.editing) field.querySelector(`.sb-chip[data-i="${i}"]`)?.querySelectorAll('.sb-in').forEach(inp => { c[inp.dataset.f] = isComposing ? sbNoHalfKana(inp.value.trim()) : inp.value.trim(); });
        return (c.v || '').replace(c.k === 'exclude' ? /^[-－ーｰ]+/u : /^/u, '') ? { i, c } : null;
      }
      // The chip changes where it stands and stays open, so a second row adds to it or takes the first one back
      function changeChip(k, at) {
        const to = sbRowOnChip(k, at.c);
        if (to.bad) return;
        S.focusChip = -1; S.editing = null; S.editFrom = null;
        if (!to.to) { S.chips.splice(at.i, 1); untag([k === 'exclude' ? { k, v: to.gone } : at.c]); return; }
        S.chips[at.i] = to.to;
        if (hasWhole() && (sbIsStarred(to.to) || to.to.k === 'exact')) S.chips = S.chips.filter(x => !sbIsWhole(x));
        S.editing = { i: S.chips.indexOf(to.to), f: to.to.k === 'reading' ? 'r' : 'v' };
      }
      function newValueChip(k, sel) {
        const badOf = sbPickBad;
        if (sel) {
          // The selected words, each its own chip; 読み takes one word only
          if (k === 'reading' && sel.words.length !== 1) return;
          const bad = sel.words.map(x => badOf(k, x)).find(Boolean);
          if (bad) { if (bad !== '-') say(sbKindName(k) + ': ' + t('sb_no_' + bad)); return; }
          const sws = sel.words.map(x => sbSwap(k, x));
          if (sws.some(sw => !sw)) { say(sbKindName(k) + ': ' + t('sb_no_star')); return; }
          draft.value = sel.rest; lastSel = null;
          for (const sw of sws) addChip(chipOf(k, sw.x));
          if (k === 'reading') S.editing = { i: S.chips.length - 1, f: 'r' };
          return;
        }
        dropUnfinished(true);
        const w = typedText();
        const one = w && sbSplitTerms(w).length === 1 ? w : '';
        if (one) {
          const bad = badOf(k, one);
          if (bad) { if (bad !== '-') say(sbKindName(k) + ': ' + t('sb_no_' + bad)); return; }
        }
        const sw = one ? sbSwap(k, one) : null;
        if (one && !sw) { say(sbKindName(k) + ': ' + t('sb_no_star')); return; }
        if (one) draft.value = '';
        addChip(one ? chipOf(k, sw.x) : k === 'reading' ? { k, v: '', r: '' } : { k, v: '' });
        if (k === 'reading' || !one) S.editing = { i: S.chips.length - 1, f: k === 'reading' && one ? 'r' : 'v' };
      }
      function finishEdit(move) {
        const e = S.editing; if (!e) return;
        const chip = field.querySelector(`.sb-chip[data-i="${e.i}"]`), c = S.chips[e.i];
        if (!c) { S.editing = null; return; }
        chip?.querySelectorAll('.sb-in').forEach(inp => { c[inp.dataset.f] = inp.value.trim(); });
        if (c.k === 'reading' && move === 'next' && e.f === 'v' && c.v && !sbReadingBad(c.v) && !/[＝=]/u.test(c.v)) { S.editing = { i: e.i, f: 'r' }; renderChips(); return; }
        S.editing = null;
        // A word or reading rejected by its kind: back to text, and the line under the bar says why
        const { done, bad } = settleChip(c);
        if (bad) say(sbKindName(c.k) + ': ' + t('sb_no_' + bad));
        if (!done) {
          const text = c.k === 'reading' ? sbReadingText(c) : c.v;
          S.chips.splice(e.i, 1);
          if (text) draft.value = (draft.value ? draft.value + ' ' : '') + text;
        } else if (sbIsStarred(c) && hasWhole()) S.chips = S.chips.filter(x => !sbIsWhole(x));
        // 'blur': the focus went elsewhere on the page (another box, the page itself) and stays there
        S.active = -1; renderAll(); if (move !== 'blur') draft.focus();
        // A chip edited where it stands is one step of undo; a new one being typed was its row's step
        if (S.editFrom) { const from = S.editFrom; S.editFrom = null; remember(from); }
      }
      // A chip taken away by its × or Backspace: one step of undo. Taken while it was edited where it stands,
      // the step brings it back as it was before (the empty box it had was no chip to bring back)
      function dropEdited(c) {
        let from = S.editFrom;
        // A new chip being typed: the step keeps it as it would have been made, or without it if it was no chip yet
        if (!from) {
          from = state();
          const e = S.editing, f = e && S.chips[e.i] === c ? from.chips[e.i] : null;
          if (f && !settleChip(f).done) from.chips.splice(e.i, 1);
        }
        S.editing = null; S.editFrom = null; S.focusChip = -1; S.active = -1;
        const i = S.chips.indexOf(c);
        if (i >= 0) removeAt(i);
        renderAll(); remember(from);
      }
      // A tap or Enter on a chip opens it where it stands, in the small box a new chip uses: the order stays.
      // The whole search's 完全一致 has no word to edit: it goes back to text as before
      function editInPlace(i) {
        const c = S.chips[i];
        if (!c || sbIsWhole(c) || c.k === 'ruby') { changed(() => chipToText(i)); return; }
        // A chip changed or taken away leaves no row picked: Enter in the box then searches
        S.editFrom = state(); S.note = null; S.focusChip = -1; S.active = -1;
        S.editing = { i, f: 'v' };
        renderAll();
      }
      // Space after a term in the box's own syntax (-酒, *国*, 好く＝すく, "食べて") makes it a chip.
      // `all`: every term before the caret; 'done': every term a space ends (a paste), the last one still typed
      function chipifyTyped(all) {
        const pos = all === 'whole' ? draft.value.length : (draft.selectionStart ?? draft.value.length);
        const before = draft.value.slice(0, pos), after = draft.value.slice(pos);
        const terms = sbSplitTerms(before);
        const exactOn = hasWhole(), open = all === 'done' && !SB_WS.test(before.slice(-1));
        let changed = false;
        const keep = [];
        terms.forEach((term, n) => {
          const last = n === terms.length - 1;
          const c = (all ? !(open && last) : last) ? sbTermToChip(term, exactOn) : null;
          if (c) { addChip(c); changed = true; } else keep.push(term);
        });
        if (changed) {
          // The words left keep their space after them, so the next one typed is a word of its own
          const rest = keep.length ? keep.join(' ') + (open ? '' : ' ') : '';
          draft.value = rest + after.trimStart();
          if (document.activeElement === draft) draft.setSelectionRange(rest.length, rest.length);
        }
        return changed;
      }
      // Terms made chips: the line under the bar goes, unless making them wrote one (a pair taken off)
      function chipified(all) {
        const had = S.note; S.note = null;
        if (chipifyTyped(all)) return true;
        S.note = had; return false;
      }
      // The search has a reading, so ルビのみ changes what it finds
      const rubyCounts = p => sbParse({ q: p.q, exact: p.exact, ruby_only: true }).chips.some(c => c.k === 'ruby');
      // Before the form goes: the chips back into the parameters the routes read
      const sync = () => {
        // A chip being typed is done, and drawn so: its box stayed, and its keys did nothing
        if (S.editing) { dropUnfinished(); renderAll(); }
        // Bars that do not reload the page turn typed syntax (*様, 様*, -酒, "…", 語＝よみ) into chips on search, as the Search tab's reload does
        if (!main) { const before = state(); if (chipified('whole')) { renderAll(); remember(before); } }
        const p = sbToParams(S.chips, draft.value);
        // A reading still typed, no chip yet, is a reading all the same
        p.ruby_only = rubyOn && rubyCounts(p);
        // The whole query goes to the form in a field of its own, so the box keeps what was typed until the
        // page goes (in the box it hid the words, or showed the chips' text). The form reads its fields as it
        // is sent, so the box is `q` again right after
        if (main) {
          draft.removeAttribute('name'); sent.name = 'q'; sent.value = p.q;
          setTimeout(() => { sent.removeAttribute('name'); draft.name = 'q'; }, 0);
        }
        // The Search tab's are hidden fields sent only when on; another box's, its own checkboxes
        for (const [el, on] of [[exactInput, p.exact], [rubyInput, p.ruby_only]]) {
          if (el && el.type === 'checkbox') el.checked = !!on; else if (el) el.disabled = !on;
        }
        return p;
      };
      const sent = document.createElement('input');
      if (main) { sent.type = 'hidden'; form.appendChild(sent); }
      const openBar = () => { draft.focus(); openMenu(); };
      if (main) { sbSync = sync; sbOpen = openBar; sbSubmit = submit; }
      // A search of nothing but * finds the character itself, seconds later, in code and data files: the line
      // under the bar says how a star is used instead, and nothing is searched
      function loneStar() {
        // A chip still being typed counts as what it will be: a * typed into a 完全一致 chip is text again
        if (S.editing) { dropUnfinished(); renderAll(); }
        if (!/^[*＊\s　]+$/u.test(sbToParams(S.chips, draft.value).q)) return false;
        say(t('sb_lone_star')); closeMenu(); renderNote();
        return true;
      }
      // Guards against a synthetic or OS char/Enter event submitting the form right after a handled Enter
      let skipEnter = 0, ownSubmit = false;
      form.addEventListener('pointerdown', e => { if (!field.contains(e.target)) skipEnter = 0; }, true);
      form.addEventListener('submit', e => {
        if (!ownSubmit && skipEnter && performance.now() - skipEnter < 250) {
          e.preventDefault(); e.stopImmediatePropagation(); skipEnter = 0; return;
        }
        if (loneStar()) { e.preventDefault(); e.stopImmediatePropagation(); return; }
        // The search goes: its menu shuts as Enter's does (the search button sits inside the box, so no press outside shuts it)
        if (!imeBusy()) closeMenu();
      }, true);
      function submit() {
        skipEnter = 0;
        // A search that goes takes the line under the bar with it; a lone star writes its own again
        S.note = null;
        closeMenu();
        if (loneStar()) return;
        if (o.submit) { o.submit(sync()); return; }
        ownSubmit = true;
        try {
          if (typeof form.requestSubmit === 'function') form.requestSubmit();
          else if (handleSearchSubmit(null, form) !== false) form.submit();
        } finally { ownSubmit = false; }
      }

      // 完全一致: the selected words or the only word each get their own; several words with none selected,
      // the whole search
      function pickExact() {
        const sel = selWords(), n = sbSplitTerms(draft.value.trim()).length;
        if (sel) { newValueChip('exact', sel); return; }
        // A word waiting in the box gets its own chip, beside one already made: the row turned that one off
        if (n === 1) { newValueChip('exact'); return; }
        // Several words: the whole search, as the row's example says (→ 検索全体), a word's own 完全一致 or not
        if (n > 1) { keepTyping(() => hasWhole() ? turnOff('exact') : toggleFlag('exact')); return; }
        if (has('exact')) { keepTyping(() => turnOff('exact')); return; }
        newValueChip('exact');
      }
      // The box holds one word for a row to take
      const oneWordTyped = () => sbSplitTerms(draft.value.trim()).length === 1;
      function pick(r) {
        if (!r || r.off) return;
        S.note = null;
        // A chip edited where it stands is its own step before the row's: ⌘Z takes them back in the order they
        // were made, and Escape no longer takes the row's back with the edit
        if (S.editing && S.editFrom) { const from = S.editFrom; S.editFrom = null; remember(from); }
        const typed = draft.value, at = r.act === 'chip' ? rowChip() : null;
        changed(() => {
          if (r.act === 'toggle') keepTyping(() => toggleFlag(r.id));
          else if (r.act === 'chip') { if (at) changeChip(r.id, at); }
          else if (r.act === 'exact') pickExact();
          else { const sel = selWords(); if (sel) newValueChip(r.id, sel); else if (has(r.id) && !oneWordTyped()) keepTyping(() => turnOff(r.id)); else newValueChip(r.id); }
          S.active = -1;
          renderAll();
        });
        // What is typed in the chip after this is a step of its own, and Escape goes back to here
        if (at && S.editing) S.editFrom = state();
        // Text taken out of the box mid-conversion ends it with no compositionend: the next Enter was ignored
        if (draft.value !== typed) isComposing = false;
        if (!S.editing) draft.focus();
        tellPage();
        // ルビのみ on or off beside a reading, none still being typed: the search goes at once
        if (r.id === 'ruby' && !S.editing && !imeBusy() && rubyCounts(sbToParams(S.chips, draft.value))) submit();
      }

      // A finger opens the menu with a tap only: drawn along the box or held, it is the browser's, which selects
      // the text with its cut, copy and paste. A mouse opens it on the press.
      let tapFrom = null, skipClick = 0;
      // A press that opened a chip itself: the click after it finds the chips drawn again (a whole-search chip
      // turned to text took the next one's place) and does nothing
      const pressed = () => { skipClick = performance.now() + 600; };
      field.addEventListener('pointerdown', e => {
        // A new press: the last press's click is not coming (the chip it opened was drawn again under the
        // pointer), so it must not swallow this one's (a × pressed right after opening a chip did nothing)
        skipClick = 0;
        if (e.target.closest('button,.sb-in')) return;
        // A press on the chip being typed, beside its box (a double click's second press): its box keeps the caret
        const open = S.editing && field.querySelector(`.sb-chip[data-i="${S.editing.i}"]`);
        if (open?.contains(e.target)) { e.preventDefault(); open.querySelector(`.sb-in[data-f="${S.editing.f}"]`)?.focus(); return; }
        // A press on the box or on another chip while one is being typed: that one is done first, then the chip
        // pressed opens (drawing the chips again took it from under the pointer, and its click found nothing)
        let next = null, closed = false;
        const hit = e.target.closest('.sb-chip');
        if (S.editing) {
          next = hit && S.chips[+hit.dataset.i];
          finishEdit();
          if (!S.chips.includes(next)) next = null;
        } else if (hit) { next = S.chips[+hit.dataset.i]; closed = true; }
        if (e.pointerType === 'touch') { tapFrom = { x: e.clientX, y: e.clientY, at: e.timeStamp, next, closed }; return; }
        // A closed chip pressed opens where it stands, the menu with it; the typed box never takes the focus
        // on the way (it went there first, then to the chip's box)
        if (next) { e.preventDefault(); pressed(); editInPlace(S.chips.indexOf(next)); if (closed) openMenu(); return; }
        if (e.target !== draft) { e.preventDefault(); draft.focus(); }
        openMenu();
      });
      field.addEventListener('pointerup', e => {
        const from = tapFrom;
        tapFrom = null;
        if (!from || e.pointerType !== 'touch' || e.target.closest('button,.sb-in')) return;
        if (Math.hypot(e.clientX - from.x, e.clientY - from.y) > 10 || e.timeStamp - from.at > 450) return;
        if (from.next && S.chips.includes(from.next) && !S.editing) { e.preventDefault(); pressed(); editInPlace(S.chips.indexOf(from.next)); if (from.closed) openMenu(); tapOpened = performance.now(); return; }
        if (e.target !== draft) draft.focus();
        openMenu();
      });
      // The tap's own mouse press, which comes after it, leaves the caret at the end of the chip it opened
      // (it went where the finger was: *様|子*, and Backspace took a letter)
      let tapOpened = -1e9;
      field.addEventListener('mousedown', e => {
        if (performance.now() - tapOpened < 800 && e.target.closest('.sb-in')) e.preventDefault();
        tapOpened = -1e9;
      });
      field.addEventListener('pointercancel', () => { tapFrom = null; });
      field.addEventListener('click', e => {
        e.stopPropagation();
        // A double click is one: its second click took the chip that slid under the pointer
        if (e.detail > 1) return;
        if (performance.now() < skipClick) { skipClick = 0; return; }
        const rm = e.target.closest('[data-rm]');
        if (rm) {
          S.note = null;
          const gone = S.chips[+rm.dataset.rm];
          // Another chip being typed is done first, as a press beside it does
          if (S.editing && S.chips[S.editing.i] !== gone) finishEdit();
          dropEdited(gone);
          draft.focus(); tellPage(); return;
        }
        const chip = e.target.closest('.sb-chip');
        if (chip && !e.target.closest('.sb-in') && !S.editing) editInPlace(+chip.dataset.i);
      });
      menu.addEventListener('pointerdown', e => {
        if (!e.target.closest('input')) e.preventDefault();
        pressedText = isComposing ? draft.value : null;
      });
      menu.addEventListener('click', e => {
        e.stopPropagation();
        const row = e.target.closest('[data-idx]');
        if (row) pick(S.sel[+row.dataset.idx]);
      });
      // A plain press on a top-bar link (a tab, the name) leaves the page: the menu goes with the page, not
      // before it. Let go off the link, it shuts then
      let leaving = null;
      const leaveLink = e => (e.button === 0 && !e.ctrlKey && !e.metaKey && !e.shiftKey && !e.altKey
        && e.target.closest?.('.topbar a[href]:not([href^="#"]):not([target])')) || null;
      document.addEventListener('pointerdown', e => {
        if (wrap.contains(e.target)) return;
        leaving = S.open ? leaveLink(e) : null;
        if (!leaving) closeMenu();
      }, true);
      document.addEventListener('pointerup', e => { if (leaving && !leaving.contains(e.target)) { leaving = null; closeMenu(); } }, true);
      document.addEventListener('pointercancel', () => { if (leaving) { leaving = null; closeMenu(); } }, true);
      document.addEventListener('focusin', e => { if (!wrap.contains(e.target) && !(leaving && leaving.contains(e.target))) closeMenu(); });
      window.addEventListener('pageshow', e => { if (e.persisted && leaving) { leaving = null; closeMenu(); } });

      // The words selected in the box, grown to whole words (国 in 外国籍 takes 外国籍): a row's pick uses
      // them. Kept while the focus is away (a tap on the menu), dropped once the text changes
      let lastSel = null;
      document.addEventListener('selectionchange', () => {
        if (document.activeElement !== draft) return;
        const s = draft.selectionStart, en = draft.selectionEnd, had = !!lastSel;
        lastSel = s !== en ? { s, e: en, v: draft.value } : null;
        if (S.open && (had || lastSel)) renderMenu();
      });
      function selWords() {
        if (!lastSel || lastSel.v !== draft.value) return null;
        const v = draft.value; let a = lastSel.s, b = lastSel.e;
        while (a > 0 && !SB_WS.test(v[a - 1])) a--;
        while (b < v.length && !SB_WS.test(v[b])) b++;
        const words = sbSplitTerms(v.slice(a, b));
        return words.length ? { words, rest: (v.slice(0, a).trimEnd() + ' ' + v.slice(b).trimStart()).trim() } : null;
      }
      field.addEventListener('keypress', e => {
        if (skipEnter && (e.key === 'Enter' || e.key === '\r' || e.keyCode === 13) && performance.now() - skipEnter < 250) e.preventDefault();
      });
      // The browser's Edit menu and a phone keyboard's undo: the box's own steps too
      draft.addEventListener('beforeinput', e => {
        if (e.inputType !== 'historyUndo' && e.inputType !== 'historyRedo') return;
        e.preventDefault(); (e.inputType === 'historyUndo' ? undo : redo)();
      });
      draft.addEventListener('input', e => {
        if (quiet) return;
        // Typed after an undo: the steps undone are gone, as in any editor
        if (e.inputType && !e.inputType.startsWith('history')) future.length = 0;
        fitDraft();
        // The menu opens as typing starts, an IME's first letter too: it waited for the conversion's end, and
        // on a phone, whose keyboard composes every word, for the word's
        // and its rows follow the word as it is composed (a phone composes every word)
        if (e.inputType === 'insertCompositionText' || e.isComposing) {
          if (S.open) { S.active = -1; renderMenu(); } else if (draft.value) openMenu();
          return;
        }
        // A key, an IME's confirmed text or a paste: what counts is that it ends in a space (or a ＝)
        const typed = /^insert(Text|FromPaste|ReplacementText|FromComposition)$/.test(e.inputType) ? (e.data ?? '') : '';
        confirmedByInput = e.inputType === 'insertFromComposition';
        if (typedEnds(typed, e.inputType)) return;
        openMenu(); S.active = -1; renderMenu();
      });
      // What was typed ends in a space (its terms made chips) or a ＝ (a reading chip, the menu opened): true for the ＝
      function typedEnds(typed, inputType) {
        const before = state();
        if (/[ 　]$/u.test(typed)) {
          const pos = draft.selectionStart;
          draft.value = draft.value.slice(0, pos - 1) + ' ' + draft.value.slice(pos); draft.setSelectionRange(pos, pos);
          before.draft = draft.value;
          if (chipified(typed.length > 1)) { renderAll(); remember(before); }
        } else if (/^insertFrom(Paste|Drop)$/.test(inputType) && chipified(true)) {
          // A paste: every term is a chip at once, the last one too, so one Enter searches; Backspace opens
          // the last one again to change it
          renderAll(); remember(before);
        } else if (/[=＝]$/u.test(typed)) {
          // The = key: the word before it becomes a reading chip, the caret in its reading
          const pos = draft.selectionStart, head = draft.value.slice(0, pos - 1), terms = sbSplitTerms(head);
          const w = terms[terms.length - 1] || '';
          if (w && SB_KANJI.test(w) && !/[＝=]/u.test(w) && !sbReadingBad(w) && /\S$/u.test(head)) {
            const left = head.slice(0, head.length - w.length).trimEnd(), right = draft.value.slice(pos);
            // The words on each side of the new chip stay apart: 酒 入る|いる made 酒いる
            draft.value = left && right && !SB_WS.test(right[0]) ? left + ' ' + right : left + right;
            S.chips.push({ k: 'reading', v: w, r: '' }); S.editing = { i: S.chips.length - 1, f: 'r' };
            renderAll(); remember(before); openMenu(); return true;
          }
        }
        return false;
      }
      draft.addEventListener('keydown', e => {
        if (imeBusy(e)) { if (e.key === 'Enter') e.preventDefault(); return; }
        const atStart = draft.selectionStart === 0 && draft.selectionEnd === 0;
        if (undoKey(e)) { e.preventDefault(); return; }
        // The arrows walk the menu's rows, and so does Tab while it is open (Shift+Tab up); past either end no
        // row is picked, so Enter searches. With the menu shut Tab leaves the box
        if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
          e.preventDefault();
          openMenu();
          stepRow(e.key === 'ArrowDown');
        } else if (e.key === 'Tab' && S.open && S.sel.length) {
          e.preventDefault();
          stepRow(!e.shiftKey);
        } else if (e.key === 'Enter') {
          e.preventDefault();
          if (S.open && S.active >= 0) { skipEnter = performance.now(); pick(S.sel[S.active]); } else submit();
        } else if (e.key === 'Escape') {
          // The menu first, in every box (Reading mode's drawer at the next Escape, then Reading mode). Kept from
          // the browser, which empties a search box on Escape
          e.preventDefault();
          if (S.open) { e.stopPropagation(); closeMenu(); } else draft.blur();
        } else if (e.key === 'Tab') closeMenu();
        else if (e.key === 'Backspace' && atStart && lastChip() >= 0) { e.preventDefault(); S.note = null; changed(() => chipToText(lastChip())); }
        else if (e.key === 'ArrowLeft' && atStart && lastChip() >= 0) { e.preventDefault(); focusChip(lastChip()); }
      });
      function stepRow(down) {
        const n = S.sel.length; if (!n) return;
        let i = S.active;
        for (let step = 0; step <= n; step++) {
          i = down ? (i + 1 >= n ? -1 : i + 1) : (i < 0 ? n - 1 : i - 1);
          if (i < 0 || !S.sel[i].off) break;
        }
        S.active = i; renderMenu();
        menu.querySelector('.sb-active')?.scrollIntoView({ block: 'nearest' });
      }
      // No redraw here: a redraw took the focus off the chip being left, and the next arrow was lost
      function focusChip(i) {
        S.focusChip = i;
        field.querySelectorAll('.sb-chip').forEach(c => c.classList.toggle('sb-focus', +c.dataset.i === i));
        // The rows are about the chip it stands on, or the box again
        renderMenu();
        if (i < 0) { draft.focus(); draft.setSelectionRange(0, 0); return; }
        field.querySelector(`.sb-chip[data-i="${i}"]`)?.focus();
      }
      field.addEventListener('keydown', e => {
        const chip = e.target.closest('.sb-chip'); if (!chip) return;
        if (imeBusy(e)) { if (e.key === 'Enter') e.preventDefault(); return; }
        const i = +chip.dataset.i;
        if (e.target.classList.contains('sb-in')) {
          if (e.key === 'Enter' || (e.key === 'Tab' && !e.shiftKey && S.chips[i].k === 'reading' && e.target.dataset.f === 'v')) { e.preventDefault(); if (e.key === 'Enter') skipEnter = performance.now(); finishEdit('next'); }
          // Tab: the chip is done, the caret in the text after the chips (it went to the chip's ×, still open)
          else if (e.key === 'Tab' && !e.shiftKey) { e.preventDefault(); finishEdit(); }
          else if ((e.key === '=' || e.key === '＝') && e.target.dataset.f === 'v' && S.chips[i].k === 'reading') { e.preventDefault(); finishEdit('next'); }
          else if (e.key === 'Backspace' && !e.target.value && e.target.dataset.f === 'r') { e.preventDefault(); S.editing = { i, f: 'v' }; renderChips(); }
          // Backspace in an empty box takes the chip away (a reading: once both its boxes are empty)
          else if (e.key === 'Backspace' && !e.target.value && !(S.chips[i].k === 'reading' && chip.querySelector('.sb-in[data-f="r"]')?.value)) {
            e.preventDefault(); dropEdited(S.chips[i]); draft.focus(); tellPage();
          }
          // Escape in a chip edited where it stands puts it back as it was; a new chip is done as with Enter
          else if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); if (S.editFrom) restore(S.editFrom); else finishEdit(); }
          return;
        }
        // Enter or Space on a chip's × is the button's own click: it takes the chip away (Enter opened the chip)
        if (e.target.closest('button[data-rm]') && (e.key === 'Enter' || e.key === ' ')) { e.stopPropagation(); return; }
        if (undoKey(e)) { e.preventDefault(); return; }
        if (e.key === 'ArrowLeft') { e.preventDefault(); focusChip(Math.max(0, i - 1)); }
        else if (e.key === 'ArrowRight') { e.preventDefault(); focusChip(i < lastChip() ? i + 1 : -1); }
        else if (e.key === 'Enter') { e.preventDefault(); e.stopPropagation(); editInPlace(i); }
        else if (e.key === 'Backspace') { e.preventDefault(); e.stopPropagation(); changed(() => chipToText(i)); }
        else if (e.key === 'Delete') { e.preventDefault(); changed(() => { removeAt(i); S.focusChip = -1; S.active = -1; renderAll(); }); focusChip(Math.min(i, lastChip())); tellPage(); }
        else if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); focusChip(-1); }
        // Every other key on a chip is the bar's, not the page's: ↑ ↓ walked the cards behind it, ← → turned
        // Reading mode's page; Tab still leaves, a shortcut with a modifier still acts
        if (e.key !== 'Tab' && !e.ctrlKey && !e.metaKey && !e.altKey) e.stopPropagation();
      });
      // The chip's box the focus is in, however it got there (Shift+Tab or a click from the reading to the word):
      // Enter then goes on from that box
      field.addEventListener('focusin', e => {
        if (S.editing && e.target.matches?.(`.sb-chip[data-i="${S.editing.i}"] .sb-in`)) S.editing.f = e.target.dataset.f;
      });
      field.addEventListener('focusout', e => {
        // Away from the chip being typed, to elsewhere on the page: it is done, the focus where it went
        if (S.editing && !field.contains(e.relatedTarget) && !menu.contains(e.relatedTarget)) setTimeout(() => { if (S.editing && !field.contains(document.activeElement)) finishEdit('blur'); }, 0);
        if (S.focusChip >= 0 && !e.relatedTarget?.closest?.('.sb-chip')) { S.focusChip = -1; field.querySelectorAll('.sb-focus').forEach(c => c.classList.remove('sb-focus')); renderMenu(); }
      });
      renderChips();
      // For another box: its search as parameters, the box filled from a search (a restored page, the
      // title filter's text), and the menu opened
      return {
        sync, open: openBar,
        params: () => { const p = sbToParams(S.chips, draft.value); p.ruby_only = rubyOn && rubyCounts(p); return p; },
        set(p) {
          const st = sbParse(p || {});
          past.length = 0; future.length = 0;
          S.chips = st.chips; S.note = null; S.editing = null; S.editFrom = null; S.focusChip = -1; S.active = -1;
          draft.value = st.draft || '';
          if (S.chips.some(c => c.k === 'reading')) rubyOn = S.chips.some(c => c.k === 'ruby');
          renderAll(); fitDraft();
        },
      };
    }

    // 絞り込み in the title list: the app's オフ / オン switch, its tooltip the app's own
    function renderMultiSwitch() {
      const box = document.getElementById('multi-switch');
      if (!box) return;
      box.title = t('multi_title');
      box.innerHTML = `<span>${esc(t('multi'))}</span><div class="seg seg-fit" role="group" aria-label="${esc(t('multi'))}">`
        + `<button type="button" class="seg-btn${multiPick ? '' : ' active'}" data-multi="0" aria-pressed="${!multiPick}">${esc(t('lib_cache_off'))}</button>`
        + `<button type="button" class="seg-btn${multiPick ? ' active' : ''}" data-multi="1" aria-pressed="${multiPick}">${esc(t('lib_cache_on'))}</button></div>`;
      box.onclick = e => {
        const b = e.target.closest('[data-multi]');
        if (b && (b.dataset.multi === '1') !== multiPick) { setMultiPick(b.dataset.multi === '1'); renderMultiSwitch(); }
      };
    }
