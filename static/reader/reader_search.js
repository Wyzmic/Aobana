    // A window like Notes: Search's own box, and every line of the work that holds the words, in
    // the order the work reads, a page of 500 at a time as the list scrolls. The index finds them by
    // Search's rules (a word in any of its forms, its reading), so furigana never hides a word, as it
    // did from the browser's find, which also saw only the chapter on screen. A press opens the line.
    const RM_SEARCH_PAGE = 500;
    const rmSearch = { work: '', part: '', q: '', rows: [], total: null, more: false, offset: 0, busy: false, gen: 0, at: -1, ctrl: null, failed: false, note: '', cut: false };
    // Search's 完全一致 and ルビのみ, kept while the page is open, for every work
    const rmSearchOpts = { exact: false, rubyOnly: false };
    // Where it searches: the part on screen (この話, この章, この巻, このファイル) or the whole work, kept
    // like ルビのみ; この話 first; a work of one part has no switch
    const RM_SEARCH_SCOPE_KEY = 'rm_search_scope';
    const rmSearchScope = () => rmState.files.length > 1 && store.get(RM_SEARCH_SCOPE_KEY) !== 'work' ? 'part' : 'work';
    const rmSearchPartNow = () => rmSearchScope() === 'part' ? (rmState.files[rmState.partIndex]?.file || '') : '';
    // A work still loading holds the last work's parts: a search waits for its own (この話 read the last work's part)
    const rmPartsKnown = () => rmState.filesGen === rmState.openGen ? Promise.resolve() : new Promise(res => {
      const done = () => { document.removeEventListener('rm-parts', done); clearTimeout(timer); res(); };
      const timer = setTimeout(done, 15000);
      document.addEventListener('rm-parts', done);
    });
    const RM_SEARCH_CHECK = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12.5l4.5 4.5L19 7"/></svg>';
    // The line a jump landed on is lit, held and faded, in the time and curve of a line found in
    // Media (search.css reader-target), as one shape behind its letters (rmLitDraw); over a box with a ground of its
    // own, which would hide that, as a ::highlight. That takes no animation, so its tint steps through
    // rm-search-hit-1 … -16 (rmHitTints). With reduced motion it shows whole and goes.
    const RM_HIT_IN = 0, RM_HIT_HOLD = 990, RM_HIT_OUT = 510, RM_HIT_STEPS = 16;
    // The tints a line is lit with where a jump landed, and a paired book's sentence playing. Written here with the
    // reader's colours as they are now, not in reader.css with var(): Chrome works a ::highlight with a var() out
    // again for every element whose own variables are not its parent's, each of them for each line of a chapter,
    // which made up most of the wait as one opened
    let rmTintsOf = '';
    function rmHitTints() {
      const dlg = document.getElementById('reading-mode');
      if (!dlg) return;
      const cs = getComputedStyle(dlg);
      const soft = cs.getPropertyValue('--accent-soft').trim(), accent = cs.getPropertyValue('--accent').trim();
      if (rmTintsOf === soft + accent) return;
      rmTintsOf = soft + accent;
      let sheet = document.getElementById('rm-hit-tints');
      if (!sheet) {
        sheet = document.createElement('style');
        sheet.id = 'rm-hit-tints';
        document.head.appendChild(sheet);
      }
      const tints = [['rm-voice-line', soft]];
      for (let i = 1; i <= RM_HIT_STEPS; i++) tints.push([`rm-search-hit-${i}`, `color-mix(in srgb, ${accent} ${30 * i / RM_HIT_STEPS}%, transparent)`]);
      // The line's own letters alone: a reading's box lies partly over them, and there the colour was laid on twice
      sheet.textContent = tints.map(([name, color]) => `::highlight(${name}) { background-color: ${color}; }\n:is(rt, rt *)::highlight(${name}) { background-color: transparent; }\n`).join('');
    }
    let rmSearchMarkRaf = 0, rmSearchMarkName = '', rmSearchLit = null, rmLitBox = null, rmLitNodes = [];
    // Whether nothing between the line and Reading mode's own ground has one of its own (code, a book's own box)
    function rmLitBare(range) {
      const clear = el => { const s = getComputedStyle(el); return s.backgroundImage === 'none' && /^(transparent|rgba\(.*, 0\))$/.test(s.backgroundColor); };
      const common = range.commonAncestorContainer, top = common.nodeType === 1 ? common : common.parentElement;
      for (let el = top; el && el.id !== 'reading-mode'; el = el.parentElement) if (!clear(el)) return false;
      return ![...top.querySelectorAll('*')].some(el => range.intersectsNode(el) && !clear(el));
    }
    // The lit line as one shape behind the page's text, drawn anew where the line stands in each frame. A ::highlight
    // is laid over each piece of the text by itself: a kanji whose furigana is wider than it reaches into the letters
    // beside it, and there the colour lay twice, a line on each side of it, and over the letters' edges
    function rmLitDraw(range, a) {
      const sc = rmScrollerEl();
      if (!sc) return;
      if (!rmLitBox || rmLitBox.parentElement !== sc) {
        rmLitOff();
        rmLitBox = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
        rmLitBox.setAttribute('class', 'rm-lit');
        rmLitBox.setAttribute('aria-hidden', 'true');
        rmLitBox.appendChild(document.createElementNS('http://www.w3.org/2000/svg', 'path'));
        sc.appendChild(rmLitBox);
      }
      const o = rmLitBox.getBoundingClientRect(), px = window.devicePixelRatio || 1, snap = v => Math.round(v * px) / px;
      let d = '';
      if (!rmLitNodes.length || rmLitNodes.some(n => !n.isConnected)) rmLitNodes = rmCollectAnchorNodes(document.getElementById('rm-epub-root')).nodes.map(n => n.node).filter(n => range.intersectsNode(n));
      for (const node of rmLitNodes) {
        const part = document.createRange();
        part.setStart(node, node === range.startContainer ? range.startOffset : 0);
        part.setEnd(node, node === range.endContainer ? range.endOffset : node.length);
        for (const r of part.getClientRects()) {
          if (!r.width || !r.height) continue;
          const [x0, y0, x1, y1] = [snap(r.left) - o.left, snap(r.top) - o.top, snap(r.right) - o.left, snap(r.bottom) - o.top];
          d += `M${x0} ${y0}H${x1}V${y1}H${x0}Z`;
        }
      }
      const path = rmLitBox.firstChild;
      if (path.getAttribute('d') !== d) path.setAttribute('d', d);
      path.setAttribute('fill-opacity', String(Math.round(a * 1000) / 1000));
    }
    function rmLitOff() {
      rmLitNodes = [];
      if (!rmLitBox) return;
      rmLitBox.remove();
      rmLitBox = null;
    }

    const rmSearchWork = () => `${rmState.media}:${rmState.folder}`;
    // Custom's search names the top folder; the reader may hold one folder inside it
    const rmSearchFolder = () => customShaped(rmState.media) ? String(rmState.folder || '').split('/')[0] : rmState.folder;
    // A row's part: its file, or an audiobook's chapter (the book, a backslash, its number)
    const rmSearchFile = r => rmState.media === 'audio' ? r.file + String.fromCharCode(92) + (r.chapter_no || 0) : r.file;
    // The work's own count, from its title's count: a scoped search the server answers from the whole
    // library's search of the same words gives that library's total as global_total
    function rmSearchTotal(data, folder) {
      const counts = data && data.folder_counts;
      const n = counts && Object.prototype.hasOwnProperty.call(counts, folder) ? counts[folder] : null;
      return typeof n === 'number' ? n : -1;
    }
    function rmSearchText(r) {
      const doc = new DOMParser().parseFromString(r.display_line || r.line || '', 'text/html');
      doc.querySelectorAll('rt, rp').forEach(n => n.remove());
      return (doc.body.textContent || '').replace(/[\s　​]+/g, '');
    }

    function rmToggleSearch(force) {
      const el = document.getElementById('rm-search-panel');
      if (!el) return;
      const show = force === undefined ? el.hidden : !!force;
      // Already open on this work (Ctrl+F or Q again): the focus goes to the box, the search typed and its chips
      // kept; it was set back to the last one searched
      if (show && !el.hidden && rmSearch.work === rmSearchWork()) {
        const input = document.getElementById('rm-search-input'), f = input?.closest('.sb-field');
        if (input && !(f || input).contains(document.activeElement)) { try { input.focus({ preventScroll: true }); } catch (e) {} }
        return;
      }
      if (show) {
        if (typeof rmToggleNotes === 'function' && !document.getElementById('rm-notes-panel')?.hidden) rmToggleNotes(false);
        ['rm-toc-drawer', 'rm-settings-panel', 'rm-bm-menu'].forEach(id => { const p = document.getElementById(id); if (p) p.hidden = true; });
        rmCloseFontPopup(false);
        if (rmSearch.work !== rmSearchWork()) rmSearchReset(rmSearchWork());
        el.hidden = false;
        rmSetTopbarHidden(false, 'overlay');
        rmSearchBuild();
        // Opened again in another part, この話 on, or after a close cut the search off: the last
        // search, run again in this part
        if (rmSearch.q && (rmSearch.cut || rmSearch.part !== rmSearchPartNow())) {
          Object.assign(rmSearchOpts, { exact: rmSearch.exact, rubyOnly: rmSearch.rubyOnly });
          rmSearchRun(rmSearch.q);
        }
        const input = document.getElementById('rm-search-input');
        if (input) { try { input.focus({ preventScroll: true }); input.select(); } catch (e) {} }
        document.querySelector('#rm-search-list .rm-search-row.active')?.scrollIntoView({ block: 'center' });
      } else {
        el.hidden = true;
        rmResetTopbarForMode();
        rmFocusStage();
      }
    }

    function rmSearchReset(work) {
      if (rmSearch.ctrl) rmSearch.ctrl.abort();
      Object.assign(rmSearch, { work, part: '', holding: false, slow: false, q: '', exact: false, rubyOnly: false, rows: [], total: null, more: false, offset: 0, busy: false, gen: rmSearch.gen + 1, at: -1, ctrl: null, failed: false, note: '', cut: false });
    }

    // Reading mode closes: the window with it; the list stays for the same work until another opens
    function rmSearchOnClose() {
      const el = document.getElementById('rm-search-panel');
      if (el) el.hidden = true;
      // A search the close cut off runs again when the window opens on this work: its rows held
      // dimmed under 検索中 would stay so, with no answer to come
      const cut = rmSearch.busy;
      if (rmSearch.ctrl) rmSearch.ctrl.abort();
      rmSearch.busy = false;
      rmSearchEndHold();
      if (cut) rmSearch.cut = true;
      rmSearchUnmark();
    }

    let rmBar = null;
    function rmSearchBuild() {
      const card = document.getElementById('rm-search-card');
      if (!card) return;
      if (!card.dataset.built) {
        card.dataset.built = '1';
        card.innerHTML = `
          <div class="rm-drawer-head">
            <span id="rm-search-title">${esc(t('rm_search'))}</span>
            <button type="button" class="sq-btn" onclick="rmToggleSearch(false)" aria-label="${esc(t('close'))}">${CLOSE_SVG}</button>
          </div>
          <form class="rm-search-form" autocomplete="off" onsubmit="rmSearchSubmit(event)">
            <div class="search-input-wrap">
              <input id="rm-search-input" class="search-input" type="search" placeholder="${esc(t('rm_search'))}" aria-label="${esc(t('rm_search'))}" autocomplete="off" spellcheck="false" enterkeyhint="search">
              <span class="search-btn-box">
                <button type="submit" class="search-btn" aria-label="${esc(t('tab_search'))}">
                  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round"><circle cx="11" cy="11" r="6.5"/><path d="M16 16l4.5 4.5"/></svg>
                </button>
              </span>
            </div>
            <span class="rm-search-chips">${[['exact', 'exact'], ['rubyOnly', 'ruby_only']].map(([key, label]) =>
              `<label class="exact-chip" title="${esc(t(label + '_title'))}"><input type="checkbox" data-opt="${key}" onchange="rmSearchOptChange(this)">${RM_SEARCH_CHECK}<span>${esc(t(label))}</span></label>`).join('')}</span>
          </form>
          <div class="rm-search-top">
            <div class="rm-search-meta" id="rm-search-meta" role="status"></div>
            <div class="rm-search-scope" id="rm-search-scope">
              <div class="seg seg-fit" role="group" aria-label="${esc(t('rm_search_scope'))}">
                <button type="button" class="seg-btn" data-scope="part" onclick="rmSearchSetScope('part')"></button>
                <button type="button" class="seg-btn" data-scope="work" onclick="rmSearchSetScope('work')">${esc(t('rm_search_scope_work'))}</button>
              </div>
            </div>
          </div>
          <div class="rm-search-list" id="rm-search-list"></div>`;
        card.querySelector('#rm-search-list').addEventListener('scroll', rmSearchOnScroll, { passive: true });
        new MutationObserver(() => window.rmSearchKbRoom?.()).observe(card.querySelector('#rm-search-list'), { childList: true });
        card.querySelector('#rm-search-list').addEventListener('click', e => {
          const row = e.target.closest('.rm-search-row');
          if (row && !e.target.closest('a, button')) rmSearchJump(Number(row.dataset.i));
        });
        card.querySelector('#rm-search-list').addEventListener('keydown', e => {
          const row = e.target.closest('.rm-search-row');
          if (row && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); rmSearchJump(Number(row.dataset.i)); }
        });
        // The search bar's chips and menu, as on the Search tab: 完全一致 and ルビのみ move into its menu
        const form = card.querySelector('.rm-search-form');
        rmBar = typeof initSearchBar === 'function' ? initSearchBar({ form, draft: document.getElementById('rm-search-input'), id: 'rm-sb', grey: 'rm_search',
          exactEl: card.querySelector('[data-opt="exact"]'), rubyEl: card.querySelector('[data-opt="rubyOnly"]'), mediaRuby: true,
          noteAfter: form, start: { q: rmSearch.q, exact: rmSearch.exact, ruby_only: rmSearch.rubyOnly },
          submit: p => { rmSearchOpts.exact = !!p.exact; rmSearchOpts.rubyOnly = !!p.ruby_only; rmSearchRun(p.q.trim()); } }) : null;
        if (rmBar) form.classList.add('sb-form');
      }
      const input = document.getElementById('rm-search-input');
      // The bar takes the last search only when it changed (a search sent, another work): closed and opened
      // again, it keeps what was typed and not sent
      const shown = JSON.stringify([rmSearch.work, rmSearch.q, rmSearch.exact, rmSearch.rubyOnly]);
      if (rmBar) { if (document.activeElement !== input && rmSearch.barShown !== shown) { rmBar.set({ q: rmSearch.q, exact: rmSearch.exact, ruby_only: rmSearch.rubyOnly }); rmSearch.barShown = shown; } }
      else if (input && document.activeElement !== input) input.value = rmSearch.q;
      rmSearchPaintOpts();
      rmSearchPaintScope();
      rmSearchPaint(true);
    }

    // The part's word by media: a show's episode, a book's or audiobook's chapter, a manga volume, a file
    function rmSearchPaintScope() {
      const box = document.getElementById('rm-search-scope');
      if (!box) return;
      box.hidden = rmState.files.length < 2;
      const scope = rmSearchScope();
      box.querySelectorAll('.seg-btn').forEach(b => {
        // Written only when it changes: a new text is wrapped again (core.js hideLabels)
        if (b.dataset.scope === 'part' && labelText(b) !== t('rm_search_scope_' + rmState.media)) b.textContent = t('rm_search_scope_' + rmState.media);
        b.classList.toggle('active', b.dataset.scope === scope);
        b.setAttribute('aria-pressed', String(b.dataset.scope === scope));
      });
    }

    // The switch moved: the words in the box are searched again in the new place, as a switch in the menu does
    function rmSearchSetScope(scope) {
      if (scope === rmSearchScope()) return;
      store.set(RM_SEARCH_SCOPE_KEY, scope);
      rmSearchPaintScope();
      let q = (document.getElementById('rm-search-input')?.value || '').trim();
      if (rmBar) { const p = rmBar.params(); q = p.q.trim(); rmSearchOpts.exact = !!p.exact; rmSearchOpts.rubyOnly = !!p.ruby_only; }
      if (q) rmSearchRun(q);
      else if (rmSearch.q) rmSearchRun('');
    }

    function rmSearchPaintOpts() {
      document.querySelectorAll('#rm-search-card .rm-search-chips input').forEach(cb => {
        cb.checked = !!rmSearchOpts[cb.dataset.opt];
        cb.closest('.exact-chip').classList.toggle('on', cb.checked);
      });
    }

    // A switch changed: the words in the box are searched again with it, as in Media
    function rmSearchOptChange(cb) {
      rmSearchOpts[cb.dataset.opt] = cb.checked;
      rmSearchPaintOpts();
      const q = (document.getElementById('rm-search-input')?.value || '').trim();
      if (q) rmSearchRun(q);
    }

    function rmSearchSubmit(e) {
      e.preventDefault();
      // The Enter that ends an IME conversion is the IME's, as in every search box (app.js isComposing)
      if (isComposing || justConfirmed) return;
      let q = (document.getElementById('rm-search-input')?.value || '').trim();
      if (rmBar) { const p = rmBar.sync(); q = p.q.trim(); rmSearchOpts.exact = !!p.exact; rmSearchOpts.rubyOnly = !!p.ruby_only; }
      // The same search in the same part is on screen already; the part moved on under an open window
      // (audio playing on): this part's
      if (q === rmSearch.q && rmSearch.exact === rmSearchOpts.exact && rmSearch.rubyOnly === rmSearchOpts.rubyOnly
        && rmSearch.rows.length && rmSearch.part === rmSearchPartNow()) return;
      rmSearchRun(q);
    }

    // A new search keeps the last one's rows and count on screen until its answer, as the Search tab
    // does: a quick answer never flashes the loading line. A slower one shows 検索中 at 0.4 s, the old
    // rows dimmed and not pressable under it, so the window keeps its size and nothing behind shows
    const RM_SEARCH_HOLD_MS = 400;
    let rmSearchHoldTimer = 0;
    function rmSearchEndHold() {
      clearTimeout(rmSearchHoldTimer);
      document.getElementById('rm-search-list')?.classList.remove('rm-search-stale');
      rmSearch.slow = false;
      if (!rmSearch.holding) return false;
      rmSearch.holding = false;
      return true;
    }

    async function rmSearchRun(q) {
      const shown = rmSearch.rows.length > 0 || !!rmSearch.q;
      rmSearchEndHold();
      rmSearchReset(rmSearchWork());
      rmSearch.q = q;
      rmSearch.exact = rmSearchOpts.exact;
      rmSearch.rubyOnly = rmSearchOpts.rubyOnly;
      if (q && rmState.filesGen !== rmState.openGen) {
        const gen = rmSearch.gen;
        rmSearch.busy = true;
        rmSearchPaint(true);
        await rmPartsKnown();
        if (gen !== rmSearch.gen || rmSearch.work !== rmSearchWork()) return;
      }
      rmSearch.part = rmSearchPartNow();
      rmSearch.busy = !!q;
      if (q && shown && document.getElementById('rm-search-list')) {
        const gen = rmSearch.gen;
        rmSearch.holding = true;
        rmSearchHoldTimer = setTimeout(() => {
          if (gen !== rmSearch.gen || !rmSearch.holding) return;
          rmSearch.slow = true;
          document.getElementById('rm-search-list')?.classList.add('rm-search-stale');
          rmSearchPaintMeta();
        }, RM_SEARCH_HOLD_MS);
      } else rmSearchPaint(true);
      if (q) await rmSearchMore(rmSearch.gen);
    }

    async function rmSearchMore(gen) {
      const s = rmSearch;
      const qs = new URLSearchParams({ q: s.q, origin: 'media', folder: rmSearchFolder(), media: rmState.media, sort: 'chrono',
        limit: String(RM_SEARCH_PAGE), offset: String(s.offset) });
      if (s.exact) qs.set('exact', 'on');
      if (s.rubyOnly) qs.set('ruby_only', 'on');
      if (s.part) qs.set('file', s.part);
      s.busy = true;
      s.ctrl = new AbortController();
      rmSearchPaintMeta();
      let data = null;
      try {
        const res = await fetch(apiSearchUrl(qs.toString()), { signal: s.ctrl.signal });
        data = await res.json();
      } catch (e) {
        if (e && e.name === 'AbortError') return;
      }
      if (gen !== s.gen) return;
      s.busy = false;
      const held = rmSearchEndHold();
      if (!data || data.aborted || data.error) { s.failed = true; held ? rmSearchPaint(true) : rmSearchPaintMeta(); return; }
      if (data.busy) { s.failed = 'busy'; held ? rmSearchPaint(true) : rmSearchPaintMeta(); return; }
      s.failed = false;
      if (!s.offset) s.note = readingStarNote(data);
      const results = data.results || [];
      const files = new Set(rmState.files.map(f => f.file));
      const got = results.filter(r => files.has(rmSearchFile(r)));
      // The whole top folder came back for a Custom folder inside it: the list counts its own rows,
      // also when a page holds only this folder's, and once a later page drops rows
      const inner = !s.part && rmSearchFolder() !== rmState.folder;
      if (s.total === null) s.total = !inner && got.length === results.length ? rmSearchTotal(data, rmSearchFolder()) : -1;
      else if (got.length !== results.length) s.total = -1;
      const from = s.rows.length;
      s.rows.push(...got);
      s.offset += results.length;
      s.more = !!data.has_more && results.length > 0;
      rmSearchPaint(held, from);
      // A page that kept no row (all in another Custom folder) asks for the next one at once
      if (!got.length && s.more) rmSearchMore(gen);
    }

    function rmSearchOnScroll(e) {
      const list = e.currentTarget;
      if (rmSearch.busy || !rmSearch.more) return;
      if (list.scrollTop + list.clientHeight >= list.scrollHeight - 600) rmSearchMore(rmSearch.gen);
    }

    function rmSearchPaintMeta() {
      const meta = document.getElementById('rm-search-meta');
      if (!meta) return;
      const s = rmSearch;
      if (s.holding && !s.slow) return;
      let text = '';
      if (s.failed === 'busy') text = t('search_busy');
      else if (s.failed) text = t('error');
      else if (s.busy && !s.rows.length) text = t('searching');
      else if (s.q && !s.rows.length && !s.more) text = t('no_results');
      else if (s.rows.length) text = t('rm_search_count', { n: fmt(s.total >= 0 ? s.total : s.rows.length) }) + (s.total < 0 && s.more ? '+' : '');
      // The note on a reading the search could not use, above the count, as on the Search tab
      const note = s.failed || (s.busy && !s.rows.length) ? '' : s.note;
      meta.textContent = '';
      if (note) meta.append(Object.assign(document.createElement('div'), { className: 'rm-search-note', textContent: note }));
      if (text) meta.append(text);
      meta.hidden = !text && !note;
    }

    // A row: its part (the chapter, episode or volume as the contents name it), the page or time,
    // and the line as Search shows it, the words lit; an audiobook's chapter has its volume's mark first
    function rmSearchRowHtml(r, i, head) {
      const part = rmState.files.find(f => f.file === rmSearchFile(r));
      const full = (part && (part.title || part.file)) || r.title || '';
      const name = head && full.startsWith(head) && full.length > head.length ? full.slice(head.length) : full;
      const mark = part && part.mark && !name.startsWith(part.mark) ? part.mark : '';
      const place = [mark, name, r.page ? t('page_n', { n: fmt(r.page) }) : '', r.time || ''].filter(Boolean).join(' · ');
      const line = (r.media_type || rmState.media) === 'subs' && typeof markSubTags === 'function' ? markSubTags(r.display_line || '') : (r.display_line || esc(r.line || ''));
      return `<div class="rm-search-row${i === rmSearch.at ? ' active' : ''}" role="button" tabindex="0" data-i="${i}">
        <span class="rm-search-place">${esc(place)}</span>
        <span class="rm-search-line">${line}</span>
      </div>`;
    }

    function rmSearchPaint(reset, from = 0) {
      const list = document.getElementById('rm-search-list');
      if (!list) return;
      rmSearchPaintMeta();
      const head = rmTocCommonHead(rmState.files.map(it => it.title || it.file));
      if (reset) {
        list.innerHTML = rmSearch.rows.map((r, i) => rmSearchRowHtml(r, i, head)).join('');
        return;
      }
      list.insertAdjacentHTML('beforeend', rmSearch.rows.slice(from).map((r, k) => rmSearchRowHtml(r, from + k, head)).join(''));
    }

    // Which copy of a line it is, where the part has its text more than once. The server counts from the row
    // through the whole part, as for a card's 読書モードで開く: the part holds copies the search does not
    // find, inside other words (はい in 「このままではいかんか」) and over the end of a line. With no answer it is
    // counted from the rows found, which come in reading order, a copy inside a longer line too
    async function rmSearchNth(i) {
      const r = rmSearch.rows[i], file = rmSearchFile(r), text = rmSearchText(r);
      let n = 0;
      if (text.length < 2) return 0;
      try {
        const { place } = await readerAtUrl(r);
        if (place && place.status === 'ok') return place.nth || 0;
      } catch (e) {}
      if (rmSearch.rows[i] !== r) return 0;
      for (let k = 0; k < i; k++) {
        if (rmSearchFile(rmSearch.rows[k]) !== file) continue;
        const line = rmSearchText(rmSearch.rows[k]);
        for (let at = line.indexOf(text); at >= 0; at = line.indexOf(text, at + text.length)) n++;
      }
      return n;
    }

    async function rmSearchJump(i) {
      const r = rmSearch.rows[i];
      if (!r) return;
      const idx = rmState.files.findIndex(f => f.file === rmSearchFile(r));
      if (idx < 0) { rmToast(t('rm_place_gone')); return; }
      rmSearch.at = i;
      document.querySelectorAll('#rm-search-list .rm-search-row.active').forEach(el => el.classList.remove('active'));
      document.querySelector(`#rm-search-list .rm-search-row[data-i="${i}"]`)?.classList.add('active');
      rmToggleSearch(false);
      const text = rmSearchText(r), nth = await rmSearchNth(i);
      // Another row chosen, another search made or the reader closed meanwhile: that goes on, this ends
      if (rmSearch.at !== i || rmSearch.rows[i] !== r || !isReadingModeOpen()) return;
      const beforePos = rmCapturePos();
      rmState.textMissed = false;
      if (rmState.media === 'manga') {
        const page = r.page || 1;
        if (idx !== rmState.partIndex) {
          if (!(await rmLoadPart(idx, { targetPage: page }))) return;
        } else {
          rmRestoreAnchor({ page });
          rmUpdateProgressUI();
        }
      } else if (idx !== rmState.partIndex) {
        if (!(await rmLoadPart(idx, { targetText: text, targetNth: nth }))) return;
      } else {
        const anchor = rmTextAnchor(text, nth);
        if (anchor) { anchor.center = true; rmRestoreAnchor(anchor); rmUpdateProgressUI(); }
      }
      if (rmState.textMissed) rmToast(t('rm_place_gone'));
      else if (rmState.media === 'manga') rmMarkMangaLine(r.page, r.line, nth);
      else await rmMarkLanded(text, nth);
      rmPushLinkHistory(beforePos, rmCapturePos());
      saveMediaState();
      rmSaveProgressNow(false);
    }

    // A jump's line lit where it landed: the search's, and a card's 読書モードで開く (reader_core.js).
    // A part drawn in chunks (subtitles) finishes after the load returns: the light waits for its line.
    async function rmMarkLanded(text, nth) {
      const on = rmMarkTurn();
      for (let k = 0; k < 15 && on() && !rmSearchMark(text, nth); k++) await new Promise(res => setTimeout(res, 150));
    }

    // One light at a time: the loop of a jump before stops once another jump began, another part came or the
    // reader closed, else it lit its words again in the new chapter and scrolled there
    let rmMarkNo = 0;
    function rmMarkTurn() {
      const no = ++rmMarkNo, load = rmState.loadGen;
      return () => no === rmMarkNo && load === rmState.loadGen && isReadingModeOpen();
    }

    // The line lit for a moment where it landed (rmSearchGlow: the page's own text is not touched, so no
    // anchor moves); a browser without the CSS Custom Highlight API lands on the line unlit
    function rmSearchMark(text, nth) {
      rmSearchUnmark();
      if (typeof CSS === 'undefined' || !CSS.highlights || typeof Highlight === 'undefined') return true;
      const missed = rmState.textMissed;
      const anchor = rmTextAnchor(text, nth);
      rmState.textMissed = missed;
      const root = document.getElementById('rm-epub-root');
      if (!anchor || !root) return false;
      const base = rmState.layout === 'paginated' ? (rmState.secCharStarts[rmState.secIndex] || 0) : 0;
      const loc = rmLocateAnchorOffset(root, Math.max(0, anchor.char_offset - base), anchor.quote);
      if (!loc) return false;
      const { nodes } = rmCollectAnchorNodes(root);
      let k = nodes.findIndex(n => n.node === loc.node);
      if (k < 0) return false;
      const range = document.createRange();
      range.setStart(loc.node, loc.rawIdx);
      // The page's spaces are skipped below, so the line's own are not counted either
      let left = Math.min([...text].filter(ch => !RM_ANCHOR_WS_RE.test(ch)).join('').length, 400), idx = loc.rawIdx;
      for (; k < nodes.length && left > 0; k++, idx = 0) {
        const s = nodes[k].text;
        for (; idx < s.length && left > 0; idx++) {
          if (RM_ANCHOR_WS_RE.test(s[idx])) continue;
          if (--left === 0) range.setEnd(nodes[k].node, idx + 1);
        }
      }
      if (left > 0) return false;
      rmCentreLanded(range);
      rmSearchGlow(range);
      rmJumpedTo(range, anchor.char_offset);
      return true;
    }

    // 続きから読む in scroll view: the saved place is the first character at the top of the screen,
    // so it is lit from there to its sentence's end, with the fade of a jump, to show where reading
    // resumes and what the place was saved by. A part drawn in chunks lights once its line is there.
    // A new direction or layout lights its place the same way, in page view too (rmUpdatePrefs).
    // A page laid out again just after (a new direction's page view) takes the lit text away: lit
    // once more on the new text, up to three times
    async function rmMarkSavedPlace(anchor) {
      const on = rmMarkTurn();
      for (let round = 0; round < 3; round++) {
        let lit = false;
        for (let k = 0; k < 15 && on() && !(lit = rmSavedPlaceMark(anchor)); k++) await new Promise(res => setTimeout(res, 150));
        if (!(lit instanceof Range)) return;
        let gone = false;
        for (let k = 0; k < 10 && !gone; k++) {
          await new Promise(res => setTimeout(res, 100));
          if (!on()) return;
          gone = !lit.startContainer.isConnected || lit.collapsed;
        }
        if (!gone) return;
      }
    }
    function rmSavedPlaceMark(anchor) {
      if (typeof CSS === 'undefined' || !CSS.highlights || typeof Highlight === 'undefined') return true;
      const root = document.getElementById('rm-epub-root');
      if (!root || !anchor) return true;
      // Page view holds the section shown: the place counted from that section's start
      const paged = rmState.layout === 'paginated' && rmState.secCharStarts && rmState.secCharStarts.length;
      const base = paged ? (rmState.secCharStarts[rmState.secIndex] || 0) : 0;
      const at = Math.max(0, anchor.char_offset || 0);
      if (paged && rmState.secCharLens && (at < base || at >= base + (rmState.secCharLens[rmState.secIndex] || 0))) return true;
      const loc = rmLocateAnchorOffset(root, at - base, anchor.quote || '');
      if (!loc) return false;
      const { nodes } = rmCollectAnchorNodes(root);
      let k = nodes.findIndex(n => n.node === loc.node);
      if (k < 0) return false;
      const BLOCK = 'p, li, h1, h2, h3, h4, h5, h6, blockquote, dd, dt, td, th, figcaption, div';
      const block = n => n.parentElement && n.parentElement.closest(BLOCK);
      const own = block(loc.node);
      const range = document.createRange();
      range.setStart(loc.node, loc.rawIdx);
      let idx = loc.rawIdx, seen = 0, end = null;
      for (; k < nodes.length && seen < 300; k++, idx = 0) {
        if (end && block(nodes[k].node) !== own) break;
        const s = nodes[k].text;
        for (; idx < s.length && seen < 300; idx++) {
          if (RM_ANCHOR_WS_RE.test(s[idx])) continue;
          seen++;
          end = [nodes[k].node, idx + 1];
          if ('。！？!?'.includes(s[idx])) {
            while (idx + 1 < s.length && '」』）)”’'.includes(s[idx + 1])) end = [nodes[k].node, ++idx + 1];
            seen = 300;
          }
        }
      }
      if (!end) return false;
      range.setEnd(end[0], end[1]);
      rmSearchUnmark();
      rmSearchGlow(range);
      return range;
    }

    // 移動 to a reading note lights what the note holds as a search's jump lights its line: the quote
    // the reader selected, exactly; a memo with none, its sentence (rmSavedPlaceMark). Laid out again
    // just after, lit once more, as rmMarkSavedPlace does
    async function rmMarkNote(note) {
      const on = rmMarkTurn();
      for (let round = 0; round < 3; round++) {
        let lit = false;
        for (let k = 0; k < 15 && on() && !(lit = rmNoteMark(note)); k++) await new Promise(res => setTimeout(res, 150));
        if (!(lit instanceof Range)) return;
        let gone = false;
        for (let k = 0; k < 10 && !gone; k++) {
          await new Promise(res => setTimeout(res, 100));
          if (!on()) return;
          gone = !lit.startContainer.isConnected || lit.collapsed;
        }
        if (!gone) return;
      }
    }
    function rmNoteMark(note) {
      if (!note || !note.selected || !note.quote) {
        const lit = rmSavedPlaceMark(note);
        if (lit instanceof Range) { rmCentreLanded(lit); rmJumpedTo(lit, note?.char_offset); }
        return lit;
      }
      if (typeof CSS === 'undefined' || !CSS.highlights || typeof Highlight === 'undefined') return true;
      const root = document.getElementById('rm-epub-root');
      if (!root) return true;
      const paged = rmState.layout === 'paginated' && rmState.secCharStarts && rmState.secCharStarts.length;
      const base = paged ? (rmState.secCharStarts[rmState.secIndex] || 0) : 0;
      const at = Math.max(0, note.char_offset || 0);
      if (paged && rmState.secCharLens && (at < base || at >= base + (rmState.secCharLens[rmState.secIndex] || 0))) return true;
      const quote = rmQuoteOnPage(note.quote);
      const loc = rmLocateAnchorOffset(root, at - base, quote);
      if (!loc) return false;
      const { nodes } = rmCollectAnchorNodes(root);
      let k = nodes.findIndex(n => n.node === loc.node);
      if (k < 0) return false;
      const range = document.createRange();
      range.setStart(loc.node, loc.rawIdx);
      // The quote's own letters, its spaces left out as the page's are
      let left = Math.min([...quote].filter(ch => !RM_ANCHOR_WS_RE.test(ch)).join('').length, 400), idx = loc.rawIdx;
      for (; k < nodes.length && left > 0; k++, idx = 0) {
        const s = nodes[k].text;
        for (; idx < s.length && left > 0; idx++) {
          if (RM_ANCHOR_WS_RE.test(s[idx])) continue;
          if (--left === 0) range.setEnd(nodes[k].node, idx + 1);
        }
      }
      if (left > 0) return false;
      rmSearchUnmark();
      rmCentreLanded(range);
      rmSearchGlow(range);
      rmJumpedTo(range, note.char_offset);
      return range;
    }

    // In scroll view the middle of the sentence a jump lit sits 30 % down what the screen shows below the top bar
    // (from the right in vertical text), the whole of it and not only its first character; one too long for that
    // shows its start. Near the part's start or end the scroll stops where it can. Media's lines land as high in
    // the lines seen (search.css .reader-target)
    function rmCentreLanded(range) {
      if (rmState.layout === 'paginated') return;
      const sc = rmScrollerEl();
      const cr = range.getBoundingClientRect();
      if (!sc || !cr || (cr.width < 0.2 && cr.height < 0.2)) return;
      const vr = sc.getBoundingClientRect();
      rmBarIgnoreScrollUntil = Date.now() + 200;
      if (rmState.dir === 'vertical') {
        const delta = Math.min(vr.right - 20, vr.right - 0.3 * vr.width + cr.width / 2) - cr.right;
        rmSetRtlDist(sc, rmGetRtlDist(sc) + delta, false);
        rmBarLastPos = rmGetRtlDist(sc);
      } else {
        const top = vr.top + rmAnchorTopPad();
        const delta = cr.top - Math.max(top, top + 0.3 * (vr.bottom - top) - cr.height / 2);
        sc.scrollTo({ top: Math.max(0, sc.scrollTop + delta), behavior: 'instant' });
        rmBarLastPos = sc.scrollTop;
      }
    }

    // `box`: a manga balloon's light, an element of its own; `over`: a line on a card with a ground of its own
    function rmSearchGlow(range, box = null, over = false) {
      const hl = box || (!over && rmLitBare(range)) ? null : new Highlight(range);
      if (box) rmLitBox = box;
      if (hl) rmHitTints();
      rmSearchLit = range;
      const still = motionOff();
      const ease = x => 1 - (1 - x) * (1 - x);
      const end = RM_HIT_IN + RM_HIT_HOLD + RM_HIT_OUT;
      // A frame late by more than 50 ms (the page busy) moves the fade on by 50 ms, not to its end
      let t = 0, prev = performance.now();
      const frame = now => {
        t += Math.min(50, Math.max(0, now - prev));
        prev = now;
        const a = still ? 1 : t < RM_HIT_IN ? ease(t / RM_HIT_IN)
          : t < RM_HIT_IN + RM_HIT_HOLD ? 1 : 1 - ease(Math.min(1, (t - RM_HIT_IN - RM_HIT_HOLD) / RM_HIT_OUT));
        const step = t >= end ? 0 : Math.max(1, Math.round(a * RM_HIT_STEPS));
        if (!hl) {
          if (!step) { rmSearchUnmark(); return; }
          if (box) box.style.opacity = String(Math.round(a * 1000) / 1000);
          else rmLitDraw(range, 0.3 * a);
          rmSearchMarkRaf = requestAnimationFrame(frame);
          return;
        }
        const name = step ? `rm-search-hit-${step}` : '';
        if (name !== rmSearchMarkName) {
          if (rmSearchMarkName) CSS.highlights.delete(rmSearchMarkName);
          if (name) CSS.highlights.set(name, hl);
          rmSearchMarkName = name;
        }
        rmSearchMarkRaf = step ? requestAnimationFrame(frame) : 0;
        if (!step) rmSearchLit = null;
      };
      rmSearchMarkRaf = requestAnimationFrame(frame);
    }

    function rmSearchUnmark() {
      cancelAnimationFrame(rmSearchMarkRaf);
      rmSearchMarkRaf = 0;
      rmSearchLit = null;
      rmLitOff();
      if (rmSearchMarkName && typeof CSS !== 'undefined' && CSS.highlights) CSS.highlights.delete(rmSearchMarkName);
      rmSearchMarkName = '';
    }
