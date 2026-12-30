    function renderBatches(most = Infinity) {
      const resultsContainer = document.getElementById('results');
      const emptyState = document.getElementById('empty-state');
      // お気に入り is put in around a note being written (saved.js savedDraw)
      const list = TAB === 'saved' ? document.createElement('div') : resultsContainer;
      list.innerHTML = '';
      starRows.clear();

      if (allResults.length === 0) {
        emptyState.style.display = 'block';
        resultsContainer.innerHTML = '';
        if (observer) observer.disconnect();
        return;
      } else {
        emptyState.style.display = 'none';
      }

      batchesWaiting = [];
      const numBatches = Math.ceil(allResults.length / BATCH_SIZE);
      for (let i = 0; i < numBatches; i++) {
        const wrapper = document.createElement('div');
        wrapper.className = 'batch-wrapper';
        wrapper.dataset.index = i;
        if (i < most) wrapper.innerHTML = buildBatchHTML(i);
        else { wrapper.classList.add('batch-waits'); batchesWaiting.push(wrapper); }
        list.appendChild(wrapper);
      }
      if (list !== resultsContainer) savedDraw(resultsContainer, list);
    }

    // A new search's answer: its first 25 cards, more than a screen, in the first frame, and the page as long as with all of
    // them; then 25 more a frame, those nearest to what is on screen first. 500 at once kept a phone waiting
    // about twice as long for the first. Whole where a card is put back (restoreSearchReturn), and where the page
    // already stands further down
    let batchesWaiting = [];
    function renderAnswer() {
      const parts = allResults.length > BATCH_SIZE && !searchReturnWaits() && window.scrollY <= 0;
      renderBatches(parts ? 1 : Infinity);
      setupLoadMoreSentinel();
      if (parts) fillNextBatch(searchGen);
    }
    function fillBatch(wrapper) {
      wrapper.innerHTML = buildBatchHTML(+wrapper.dataset.index);
      wrapper.classList.remove('batch-waits');
    }
    // What goes through all the cards (the keys, a page being left) has them all first
    function wholeResults() {
      for (const wrapper of batchesWaiting.splice(0)) fillBatch(wrapper);
    }
    function fillNextBatch(gen) {
      const next = () => {
        if (gen !== searchGen || !batchesWaiting.length) return;
        const far = batchesWaiting.map(w => { const r = w.getBoundingClientRect(); return Math.max(r.top - window.innerHeight, -r.bottom, 0); });
        fillBatch(batchesWaiting.splice(far.indexOf(Math.min(...far)), 1)[0]);
        fillNextBatch(gen);
      };
      // A page behind another draws no frame
      if (document.hidden) setTimeout(next); else requestAnimationFrame(() => setTimeout(next));
    }

    function setupLoadMoreSentinel() {
      const resultsContainer = document.getElementById('results');
      let sentinel = document.getElementById('load-more-sentinel');
      if (!sentinel) {
          sentinel = document.createElement('div');
          sentinel.id = 'load-more-sentinel';
          resultsContainer.insertAdjacentElement('afterend', sentinel);
      }

      if (!hasMoreResults && !allResults.length) {
          sentinel.innerHTML = '';
      } else if (!hasMoreResults) {
          sentinel.innerHTML = `<div class="status-line" style="padding-top:4em;">${esc(t('no_more'))}</div>`;
      } else {
          sentinel.innerHTML = '';
      }

      if (loadMoreObserver) loadMoreObserver.disconnect();

      loadMoreObserver = new IntersectionObserver(async (entries) => {
          if (entries[0].isIntersecting && hasMoreResults && !isFetchingMore) {
              isFetchingMore = true;
              setTimeout(async () => {
                  isFetchingMore = false;
                  await fetchMoreResults();
              }, 150);
          }
      }, { rootMargin: '500px 0px 500px 0px' });

      loadMoreObserver.observe(sentinel);
    }

    let resultsList = null;
    async function fetchMoreResults() {
        if (!hasMoreResults || isFetchingMore) return;
        isFetchingMore = true;
        const myGen = searchGen;
        const sentinel = document.getElementById('load-more-sentinel');

        serverSearchInFlight++;
        try {
            sentinel.innerHTML = `<div class="status-line" style="padding:1.5em;">${esc(t('loading'))}</div>`;

            const response = await fetch(apiSearchUrl(`${searchParams().toString()}&limit=500&offset=${currentOffset}`));
            const data = await response.json();

            if (myGen !== searchGen) {
                return false;
            }
            if (data.busy) {
                sentinel.innerHTML = busyLine('1.5em');
                return false;
            }
            if (response.status === 409 && data.error === 'known_words_unavailable') { learnUnavailable(); return false; }
            if (resultsList && data.list && data.list !== resultsList) { searchChanged(); return false; }
            // An error answer carries no results: a page that failed, not the end of the list
            if (!Array.isArray(data.results)) throw new Error(data.error || `HTTP ${response.status}`);

            if (data.results.length > 0) {
                const startIndex = allResults.length;
                allResults = allResults.concat(data.results);
                updateReadingNote();
                hasMoreResults = data.has_more;
                currentOffset += 500;
                appendBatches(startIndex, data.results.length);
            } else {
                hasMoreResults = false;
            }

            if (!hasMoreResults) {
                sentinel.innerHTML = `<div class="status-line" style="padding:1.5em;">${esc(t('no_more'))}</div>`;
            } else {
                sentinel.innerHTML = '';
                const rect = sentinel.getBoundingClientRect();
                if (rect.top < window.innerHeight + 500) {
                    setTimeout(fetchMoreResults, 100);
                }
            }
            return true;
        } catch (err) {
            console.error("Fetch more error:", err);
            // A page that failed says so, so a cut list is not taken for the whole one
            if (myGen === searchGen && !isCancel(err)) sentinel.innerHTML = `<div class="error-text" style="padding:1.5em;">${esc(t('load_failed'))}</div>`;
            return false;
        } finally {
            serverSearchInFlight = Math.max(0, serverSearchInFlight - 1);
            isFetchingMore = false;
        }
    }

    function appendBatches(startIndex, count) {
      const resultsContainer = document.getElementById('results');
      const startBatch = Math.floor(startIndex / BATCH_SIZE);
      const endBatch = Math.ceil((startIndex + count) / BATCH_SIZE);

      for (let i = startBatch; i < endBatch; i++) {
        if (!document.querySelector(`.batch-wrapper[data-index="${i}"]`)) {
            const wrapper = document.createElement('div');
            wrapper.className = 'batch-wrapper';
            wrapper.dataset.index = i;
            wrapper.innerHTML = buildBatchHTML(i);
            resultsContainer.appendChild(wrapper);
        }
      }
    }

    const starRows = new Map();
    let starSeq = 0;
    function starKey(item) { const k = String(++starSeq); starRows.set(k, item); return k; }
    function starRow(btn) {
      const item = btn && starRows.get(btn.dataset.star);
      return item ? JSON.parse(JSON.stringify(item)) : null;
    }

    const isSubs = r => (r.media_type || 'subs') === 'subs';
    // ★ drawn as an outline, filled while saved; the context button's ⌄, turned to ⌃ while the context is open
    const STAR_SVG = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3.3l2.6 5.4 5.9.8-4.3 4.1 1 5.9L12 16.7l-5.2 2.8 1-5.9-4.3-4.1 5.9-.8z"/></svg>';
    const CHEV_SVG = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m6 9.5 6 6 6-6"/></svg>';
    // The context button shows whether its context is open (a busy notice or a failed fetch counts as open)
    function setCtxOpen(card, on) {
      const btn = card?.querySelector('.tb.ctx');
      if (!btn) return;
      btn.classList.toggle('open', on);
      btn.setAttribute('aria-expanded', on ? 'true' : 'false');
    }
    function buildBatchHTML(batchIndex) {
      const start = batchIndex * BATCH_SIZE;
      const end = Math.min(start + BATCH_SIZE, allResults.length);
      const currentQ = PARAMS.get('q') || '';
      const currentExact = PARAMS.get('exact') === 'on';
      let html = '';
      for (let i = start; i < end; i++) {
        const r = allResults[i];
        const rId = lineId(r.line);
        const isSaved = savedSentences.some(s => s.id === rId);

        // The voice of a line that several say: the one shown now goes with its ★; a line saved before that has its own
        const several = globalThis.LINE_AUDIO;
        if (several?.voiceOf && (several.media || []).includes(r.media_type)) r.said_by = TAB === 'saved' ? r.said_by || 'own' : several.voiceOf(r);
        const savedItemData = {...r, id: rId};
        // The query it was found with, and 完全一致 with it: a star in an exact query is itself (wildcard.py)
        if (!savedItemData.original_q) {
          savedItemData.original_q = currentQ;
          if (currentExact) savedItemData.exact = true;
        }

        // お気に入り's Select mode (saved.js): the card carries its checkbox, ticked or not
        const picking = TAB === 'saved' && typeof favPicking !== 'undefined' && favPicking;
        const ticked = picking && favPicked.has(rId);
        // A top row with the known words and 字 at the left and the card's buttons at the right, then the
        // source line with the context button under ★, then the sentence across the whole card
        // A favourite a re-index rewrote (relocateSaved): its rowid holds another line now, so no
        // Media, Reading mode or fetched context; the mark says why
        const changed = TAB === 'saved' && !!r.changed;
        const save = `<button type="button" class="tb star${isSaved ? ' star-active' : ''}" onclick="toggleSave('${rId}', this)" data-star="${starKey(savedItemData)}" aria-label="${esc(t('sc_save'))}" title="${esc(t('sc_save'))}">${STAR_SVG}</button>`;
        html += `
        <div class="card result-card${ticked ? ' fav-picked' : ''}" id="card-${rId}">
          ${picking ? favSelBoxHTML(rId, ticked) : ''}
          <div class="card-top">
            <div class="chars">${knowledgeHtml(r)}${r.char_count !== undefined ? esc(t('chars', { n: r.char_count })) : ''}${changed ? `<span class="fav-changed" title="${esc(t('fav_changed_tip'))}">${esc(t('fav_changed'))}</span>` : ''}</div>
            <div class="card-tools">${changed ? '' : openIconsHTML(r)}${audioCopyButton(r, 'tb')}${copySentenceButton()}${save}${TAB === 'saved' && typeof exportOneButtonHTML === 'function' ? exportOneButtonHTML(rId) : ''}</div>
          </div>
          <div class="card-meta">
            <div class="src">${audioButton(r)}${srcWithReveal(r)}</div>
            <div class="actions-box">${changed && !r.context ? '' : `
              <button type="button" class="tb ctx" onclick="toggleContext(this)" aria-label="${esc(t('sc_context'))}" title="${esc(t('sc_context'))}" aria-expanded="false" data-rowid="${r.rowid}" data-file="${encodeURIComponent(r.file)}" data-media="${esc(r.media_type || '')}" data-saved-context="${r.context ? encodeURIComponent(r.context) : ''}">${CHEV_SVG}</button>`}
            </div>
          </div>
          <div class="file-title">
            <span class="main-sentence">${isSubs(r) ? markSubTags(r.display_line) : r.display_line}</span>
          </div>
          ${TAB === 'saved' ? favNoteHtml(rId) : ''}
          <div class="context">${r.context ? r.context : ''}</div>
        </div>
        `;
      }
      return html;
    }

    // A card's context: the room for it opens and closes smoothly, the cards below moving along, and its words stand
    // still: a soft edge runs down over them with the room, line after line, and back up as it closes. Pressed again on
    // the way, it turns round from where it is. `high`: its height while it showed only the loading line. `how`: 'whole',
    // opened by the player, which scrolls to a line in it: its whole height at once, only faded in; 'still', open again
    // after a reload or Back: as it stood, with no motion, its button too
    const CTX_SOFT = 72;
    function slideContext(ctx, open, how = '', high = 0) {
      const now = ctx.slide ? -parseFloat(getComputedStyle(ctx).marginBottom) || 0 : null;
      ctx.slide?.cancel();
      ctx.slide = null;
      ctx.shutting = !open;
      const end = () => { ctx.slide = null; ctx.shutting = false; if (!open) ctx.style.display = 'none'; };
      if (open) ctx.style.display = 'block';
      if (how === 'still' || motionOff()) { end(); return; }
      const time = { duration: 150, easing: 'ease-out' };
      if (how === 'whole') ctx.slide = ctx.animate([{ opacity: 0 }, { opacity: 1 }], time);
      else {
        const full = ctx.getBoundingClientRect().height, whole = full + parseFloat(getComputedStyle(ctx).marginTop);
        const long = full + CTX_SOFT;
        const at = gone => ({ marginBottom: -gone + 'px', clipPath: `inset(0px 0px ${gone}px 0px)`,
          maskImage: `linear-gradient(#000 calc(100% - ${CTX_SOFT}px), transparent)`, maskRepeat: 'no-repeat',
          maskSize: `100% ${long}px`, maskPosition: `0px ${-long * gone / whole}px` });
        ctx.slide = ctx.animate([at(now ?? (!open ? 0 : high ? full - high : whole)), at(open ? 0 : whole)], time);
      }
      ctx.slide.onfinish = end;
    }
    async function toggleContext(btn, how = '') {
      const card = btn.closest('.card');
      const ctx = card ? card.querySelector('.context') : btn.parentElement.parentElement.nextElementSibling;
      // `waits`: pressed open, its lines not there yet
      const isHidden = ctx.shutting || (window.getComputedStyle(ctx).display === 'none' && !ctx.waits);
      // A selection of nothing but blanks that reaches the closed context would take in all of it as it opens
      const sel = getSelection();
      if (isHidden && sel.rangeCount && !sel.isCollapsed && !sel.toString().trim() && sel.getRangeAt(0).intersectsNode(ctx)) sel.removeAllRanges();
      if (how === 'still' && card) card.classList.add('still');
      setCtxOpen(card, isHidden);
      if (how === 'still' && card) {
        // Styled now: a card off the screen gets its style only once it is shown, and its arrow would turn then
        btn.querySelectorAll('svg').forEach(svg => getComputedStyle(svg).transform);
        void getComputedStyle(btn).color;
        card.classList.remove('still');
      }
      if (isHidden) {
        // A favorite's saved context is from an older window: fetched again, kept only for a failed fetch
        const savedCtx = btn.dataset.savedContext;
        if (!ctx.dataset.loaded) {
          // It opens with its lines in it, and with the loading line only once the answer has taken 0.4 s
          ctx.innerHTML = `<div class="status-line">${esc(t('loading'))}</div>`;
          // How high the loading line stood, once it showed: the lines grow on from there
          let stood = 0;
          const open = () => {
            if (ctx.waits !== open) return;
            ctx.waits = null;
            slideContext(ctx, true, how);
          };
          ctx.waits = open;
          setTimeout(() => {
            if (ctx.waits !== open) return;
            ctx.style.display = 'block';
            stood = ctx.getBoundingClientRect().height;
            open();
          }, 400);
          try {
            const rowid = btn.dataset.rowid;
            const fileEnc = btn.dataset.file;
            let q = PARAMS.get('q') || '';
            let exactOn = PARAMS.get('exact') === 'on';
            const rubyOnly = PARAMS.get('ruby_only') === 'on' ? '&ruby_only=on' : '';
            try {
               const starBtn = card?.querySelector('[data-star]') || btn.previousElementSibling;
               const btnData = starRow(starBtn);
               if (btnData && btnData.original_q) { q = btnData.original_q; exactOn = exactOn || btnData.exact === true; }
            } catch(e) {}
            const media = btn.dataset.media ? `&media=${encodeURIComponent(btn.dataset.media)}` : '';
            const exact = exactOn ? '&exact=on' : '';
            const asked = `/api/context?rowid=${rowid}&file=${fileEnc}&q=${encodeURIComponent(q)}${media}${exact}${rubyOnly}&before=3&after=3`;
            const res = await fetch(asked);
            // Not kept as loaded: opened again after the run, it reads the context
            if (await busyAnswer(res)) { ctx.innerHTML = savedCtx ? decodeURIComponent(savedCtx) : busyLine('0.5em 0'); return; }
            const data = await res.json();
            // Kept as loaded only once the context came: an error answer is asked for again when opened next
            if (res.ok && data.context) {
              ctx.dataset.loaded = 'true';
              ctx.innerHTML = (btn.dataset.media || 'subs') === 'subs' ? markSubTags(data.context) : data.context;
              if (data.media_type === 'audio' && data.rows?.some(row => row.audio)) {
                // An audiobook's context plays on from the line pressed, to the context's last line
                ctx.innerHTML = data.rows.map(row => `<div class="audio-context-line" data-rowid="${row.rowid}">${audioButton(row, false, null, data.rows.map(r => r.rowid))}<span>${row.display_line}</span>${audioCopyButton(row, 'reveal-btn context-copy')}</div>`).join('<div class="spacer"></div>');
              }
            } else if (savedCtx) {
              ctx.innerHTML = decodeURIComponent(savedCtx);
            } else {
              ctx.innerHTML = `<div class="error-text">${esc(t('error'))}</div>`;
            }
          } catch (e) {
            if (!isCancel(e)) ctx.innerHTML = savedCtx ? decodeURIComponent(savedCtx) : `<div class="error-text">${esc(t('load_failed'))}</div>`;
          } finally {
            if (ctx.waits === open) open();
            else if (stood && !ctx.shutting && ctx.style.display === 'block') slideContext(ctx, true, how, stood);
          }
        } else slideContext(ctx, true, how);
      } else if (ctx.waits) {
        ctx.waits = null;
      } else slideContext(ctx, false);
    }

    function openInMediaIconHTML(r) {
      if (!MEDIA_SHOWN.includes(r.media_type || 'subs') || !r.file || !r.rowid) return '';
      const label = esc(t('open_in_media'));
      return `<button type="button" class="tb" onclick="openInMedia(this, event)" aria-label="${label}" title="${label}">${spriteIcon('media')}</button>`;
    }

    function openInReaderIconHTML(r) {
      const media = r.media_type || 'subs';
      if (!r.file || !r.rowid || typeof rmSupportsMedia !== 'function' || !rmSupportsMedia(media)) return '';
      if (customShaped(media) && !/\.(txt|md)$/i.test(r.file)
          && !(typeof rmExtraCustomReadable === 'function' && rmExtraCustomReadable(r.file, r.file))) return '';
      const label = esc(t('open_in_reader'));
      return `<button type="button" class="tb" onclick="openInReader(this, event)" aria-label="${label}" title="${label}">${rmBookSvg()}</button>`;
    }

    // Said beside the button pressed, for 6 seconds
    function lineOpenFailed(el) {
      const scope = el.parentElement;
      if (!scope) return;
      const old = scope.querySelector(':scope > .reveal-msg');
      if (old) old.remove();
      const msg = document.createElement('span');
      msg.className = 'reveal-msg warn';
      msg.setAttribute('role', 'status');
      msg.textContent = t('open_line_failed');
      el.after(msg);
      setTimeout(() => msg.remove(), 6000);
    }
    async function cardLinePlace(el, event) {
      if (event) event.stopPropagation();
      const card = el.closest('.card');
      const row = card && starRow(card.querySelector('[data-star]'));
      if (!row) return null;
      el.disabled = true;
      let got = {};
      try { got = await readerAtUrl(row); } catch (e) {}
      el.disabled = false;
      // The card's context box says so; it reads the context again when opened next
      const ctx = got.busy && card && card.querySelector('.context');
      if (ctx) {
        ctx.innerHTML = busyLine('0.5em 0');
        ctx.style.display = 'block';
        setCtxOpen(card, true);
        delete ctx.dataset.loaded;
        return null;
      }
      if (!got.url) { lineOpenFailed(el); return null; }
      saveSearchReturn(card);
      return { row, got };
    }
    async function openInMedia(el, event) {
      const p = await cardLinePlace(el, event);
      if (p) window.location.href = p.got.url;
    }
    // Reading mode finds the line by its text, as the reader lays out the file, not by the index's
    // rows; a manga line by its page. A line or file that is gone opens Media, with its notice.
    // The reader's Back returns to the card (reader_core.js closeReadingMode). A look: the work's
    // place and 続きから読む stay as they were until the reader's 保存
    async function openInReader(el, event) {
      const p = await cardLinePlace(el, event);
      if (!p) return;
      const d = p.got.place;
      if (!d || d.status !== 'ok') { window.location.href = p.got.url; return; }
      const media = p.row.media_type || 'subs';
      const doc = new DOMParser().parseFromString(p.row.display_line || p.row.line || '', 'text/html');
      // Without its readings: a text the reader does not hold whole is found only in part, lit from a guess
      doc.querySelectorAll('rt, rp').forEach(n => n.remove());
      // An audiobook's part is a chapter of the book: the book's name, a backslash, its number. The
      // server's, since a saved line (保存) keeps no chapter (favorites.js cleanFavorite)
      const chapter = d.chapter_no ?? p.row.chapter_no ?? 0;
      const file = media === 'audio' ? d.file + String.fromCharCode(92) + chapter : d.file;
      // nth: which copy of the sentence, where its part says it more than once (/api/reader/at)
      const target = media === 'manga' ? { file, page: p.row.page || 1, line: p.row.line || '', nth: d.nth || 0 } : { file, text: doc.body.textContent || '', nth: d.nth || 0 };
      // backSeq: this page's history entry (core.js aobanaSeq), the one Back returns to
      const backSeq = (history.state && typeof history.state === 'object' && history.state.aobanaSeq) || 0;
      jumpToReadingMode({ media, folder: (customShaped(media) && d.path) || d.folder, file, target, explicitStart: true, back: 'card', backSeq, peek: true });
    }

    const SEARCH_RETURN = 'aobana_search_return';
    function saveSearchReturn(card, auto) {
      wholeResults();
      const cards = [...document.querySelectorAll('#results .card')];
      const open = [];
      cards.forEach((c, i) => {
        const ctx = c.querySelector('.context');
        // By the style toggleContext writes: asked for its computed one, the browser styled each skipped card, and 500
        // held the page for half a second as it was left
        if (ctx && (ctx.waits || (ctx.style.display && ctx.style.display !== 'none'))) open.push(i);
      });
      // y: where the page stood, so it stands there from the first frame while the results come
      // (app.js#searchKeptY)
      const state = { url: location.pathname + location.search, tab: TAB, count: allResults.length,
        index: cards.indexOf(card), dy: Math.round(card.getBoundingClientRect().top), y: Math.round(window.scrollY), open };
      // お気に入り: by the sentence, not its number. A ★ taken off keeps its card until the list is drawn again
      if (TAB === 'saved') { state.id = card.id; state.openIds = open.map(i => cards[i].id); }
      if (auto) state.auto = 1;
      // The search row slid back in on a phone: it stands there again (search.js pinSearchBox)
      if (document.querySelector('form.search-bar.pinned:not(.pin-away)')) state.row = 1;
      try { sessionStorage.setItem(SEARCH_RETURN, JSON.stringify(state)); } catch (e) {}
    }
    // The cards above it take their real height only once near the screen (content-visibility,
    // app.css), and nothing holds the page still (overflow-anchor: none): placed once, the card
    // drifted by tens of pixels. It is held at its height for 1.5 s, as the list changes size and
    // each frame, until a scroll, a tap or a key (as media.js holds a line). Answers once the card
    // has stood still two frames, 0.4 s at the most: the results show then, not while it moves
    // (they moved 500 px in three frames as they showed)
    function holdCardAt(card, dy) {
      let settled, still = 0;
      const ready = new Promise(r => { settled = r; });
      setTimeout(() => settled(), 400);
      // still: the frames since the card last had to move
      const place = () => {
        const off = card.getBoundingClientRect().top - dy;
        if (Math.abs(off) >= 1) still = 0;
        window.scrollBy(0, off);
      };
      place();
      const until = performance.now() + 1500, evs = ['wheel', 'touchstart', 'pointerdown', 'keydown'];
      let stop = false;
      const sized = new ResizeObserver(() => { if (!stop) place(); });
      sized.observe(document.getElementById('results') || document.body);
      const halt = () => { stop = true; };
      evs.forEach(ev => window.addEventListener(ev, halt, { capture: true, passive: true }));
      const settle = now => {
        if (stop || !card.isConnected || now > until) {
          sized.disconnect();
          evs.forEach(ev => window.removeEventListener(ev, halt, true));
          settled();
          return;
        }
        if (++still >= 3) settled();
        place();
        requestAnimationFrame(settle);
      };
      requestAnimationFrame(settle);
      return ready;
    }
    // While the card is being put back, the page's place is held (search.js#searchHoldsPlace)
    function searchReturnWaits() {
      try { return JSON.parse(sessionStorage.getItem(SEARCH_RETURN) || 'null')?.url === location.pathname + location.search; } catch (e) { return false; }
    }
    let searchReturnRunning = false;
    async function restoreSearchReturn() {
      let s = null, real = [];
      try { s = JSON.parse(sessionStorage.getItem(SEARCH_RETURN) || 'null'); } catch (e) {}
      const gen = searchGen;
      searchReturnRunning = true;
      try {
        // Another page's return stays for that page (a search left for 保存, then Back)
        if (!s || s.url !== location.pathname + location.search || s.tab !== TAB) return;
        try { sessionStorage.removeItem(SEARCH_RETURN); } catch (e) {}
        if (s.index < 0) return;
        // Saved on leaving, not by a card: Back, Forward or a reload (the Search tab makes it a card's,
        // app.js), never a page opened afresh
        const how = performance.getEntriesByType ? (performance.getEntriesByType('navigation')[0] || {}).type : '';
        if (s.auto && how !== 'back_forward' && how !== 'reload') return;
        for (let tries = 0; TAB === 'search' && allResults.length < s.count && hasMoreResults && tries < 200; tries++) {
          if (isFetchingMore) { await new Promise(r => setTimeout(r, 100)); continue; }
          // A page that failed or found the server busy ends the wait: asked again at once, it fails the same way
          if (await fetchMoreResults() === false) break;
        }
        const cards = [...document.querySelectorAll('#results .card')];
        const byId = id => cards.findIndex(c => c.id === id);
        // Its own ★ was taken off: the card that stands in its place now
        const card = s.id ? cards[byId(s.id)] || cards[Math.min(s.index, cards.length - 1)] : cards[s.index];
        if (!card) return;
        if (Array.isArray(s.openIds)) s.open = s.openIds.map(byId);
        // Opened before the card is placed: an open context above it moves it down
        const btns = (Array.isArray(s.open) ? s.open : []).map(i => cards[i] && cards[i].querySelector('button[onclick*="toggleContext"]'));
        await Promise.all(btns.filter(Boolean).map(btn => toggleContext(btn, 'still').catch(() => {})));
        // The cards over it take their real height at once, not a skipped card's (content-visibility, search.css): for
        // two frames the first was 24 px taller, and the whole page moved by that and back, its top bar with it
        const over = cards.slice(Math.max(0, cards.indexOf(card) - 20), cards.indexOf(card) + 1);
        real = [...new Set(over.flatMap(c => [c, c.closest('.batch-wrapper')]))].filter(Boolean);
        real.forEach(el => { el.style.contentVisibility = 'visible'; });
        await holdCardAt(card, s.dy);
      } finally {
        real.forEach(el => { el.style.contentVisibility = ''; });
        searchReturnRunning = false;
        // The search's loading line, left while the card was put back (search.js#initFetch), goes as the cards
        // show; a search started since owns it
        const loading = document.getElementById('main-loading');
        if (loading && searchGen === gen) loading.style.display = 'none';
        document.documentElement.classList.remove('search-return');
        releaseKeptPlace();
      }
    }
    // A page the browser kept whole needs nothing, and a later reload must not jump
    window.addEventListener('pageshow', e => { if (e.persisted) try { sessionStorage.removeItem(SEARCH_RETURN); } catch (_) {} });
    // Left another way (a tab, Forward): the first card on screen and the open contexts. A card's
    // own return, saved as it was pressed, stays
    // A reload that changes the results comes back at their top, not at the card saved (search.js#toggleAudioOnly):
    // that card is another one in the new results
    let searchReturnDropped = false;
    function dropSearchReturn() {
      searchReturnDropped = true;
      try { sessionStorage.removeItem(SEARCH_RETURN); } catch (e) {}
    }
    window.addEventListener('pagehide', e => {
      if (e.persisted || searchReturnDropped || TAB !== 'search' || !allResults.length) return;
      try {
        const s = JSON.parse(sessionStorage.getItem(SEARCH_RETURN) || 'null');
        if (s && !s.auto && s.url === location.pathname + location.search) return;
      } catch (_) { return; }
      const card = [...document.querySelectorAll('#results .card')].find(c => c.getBoundingClientRect().bottom > 0);
      if (card) saveSearchReturn(card, true);
    });

    const unstarredAt = new Map();
    function toggleSave(id, btn) {
      const data = starRow(btn);
      if (!data) return;
      const saved = savedSentences.find(s => s.id === id);
      if (saved && saved.note) openFavBox(id, btn, data, 'remove');
      else if (saved || btn.classList.contains('star-active')) favUnsave(id, btn);
      else openFavBox(id, btn, data, 'save');
    }

    // True once the list is stored; false when storage is full, so ★'s box stays open with its note
    function favSave(id, data, note) {
      // The stored list first: a tab the browser had frozen may not have had the other tab's change yet
      savedSentences = loadSavedSentences();
      const existing = savedSentences.find(s => s.id === id);
      if (existing) {
        // Another tab already starred this sentence: attach the note if empty, or join (other tab first)
        if (note) {
          const merged = joinFavNote(existing.note || '', note);
          if (merged !== (existing.note || '')) {
            existing.note = merged;
            existing.note_at = Date.now();
            if (!store.set('savedSentences', JSON.stringify(savedSentences))) {
              savedSentences = loadSavedSentences();
              favStorageFullNotice();
              favSyncStars(id, savedSentences.some(s => s.id === id));
              if (TAB === 'saved') { updateSavedMeta(); favNoteRefresh(id); }
              return false;
            }
          }
        }
        favSyncStars(id, true);
        if (TAB === 'saved') { updateSavedMeta(); favNoteRefresh(id); }
        return true;
      }
      favStoredRow(id, data);
      data.note = note;
      data.note_at = note ? Date.now() : 0;
      if (TAB === 'saved' && unstarredAt.has(id)) {
        savedSentences.splice(Math.min(unstarredAt.get(id), savedSentences.length), 0, data);
        unstarredAt.delete(id);
      } else {
        savedSentences.unshift(data);
      }
      if (!store.set('savedSentences', JSON.stringify(savedSentences))) {
        savedSentences = loadSavedSentences();
        favStorageFullNotice();
        favSyncStars(id, false);
        if (TAB === 'saved') { updateSavedMeta(); favNoteRefresh(id); }
        return false;
      }
      favSyncStars(id, true);
      if (TAB === 'saved') { updateSavedMeta(); favNoteRefresh(id); }
      return true;
    }

    function favUnsave(id, btn) {
      savedSentences = loadSavedSentences();
      const at = savedSentences.findIndex(s => s.id === id);
      if (TAB === 'saved' && at >= 0) unstarredAt.set(id, at);
      savedSentences = savedSentences.filter(s => s.id !== id);
      if (!store.set('savedSentences', JSON.stringify(savedSentences))) {
        if (TAB === 'saved') unstarredAt.delete(id);
        savedSentences = loadSavedSentences();
        favStorageFullNotice();
        favSyncStars(id, savedSentences.some(s => s.id === id));
        if (TAB === 'saved') { updateSavedMeta(); favNoteRefresh(id); }
        return;
      }
      btn?.classList.remove('star-active');
      favSyncStars(id, false);
      if (TAB === 'saved') { updateSavedMeta(); favNoteRefresh(id); }
    }

    // The star on the sentence's card, also after the list was drawn again while the box was open
    function favSyncStars(id, on) {
      document.getElementById('card-' + id)?.querySelector('[data-star]')?.classList.toggle('star-active', on);
    }

    // Another tab saved or removed a ★ or a note: this tab takes the stored list, so its next write
    // keeps the other tab's change instead of putting its own old list back, and its stars and the
    // 保存 list follow. The list is not drawn again while a note is being written here.
    window.addEventListener('storage', e => { if (e.key === 'savedSentences') favTakeStored(loadSavedSentences()); });
    // A page the browser kept whole hears of no change made while it was away: it looks when it is shown again
    window.addEventListener('pageshow', e => {
      if (!e.persisted) return;
      const stored = loadSavedSentences();
      if (JSON.stringify(stored) !== JSON.stringify(savedSentences)) favTakeStored(stored);
    });
    function favTakeStored(stored) {
      savedSentences = stored;
      const ids = new Set(savedSentences.map(s => s.id));
      document.querySelectorAll('.card[id^="card-"]').forEach(card => {
        card.querySelector('[data-star]')?.classList.toggle('star-active', ids.has(card.id.slice(5)));
      });
      if (typeof savedDotUpdate === 'function') savedDotUpdate();
      if (TAB !== 'saved' || typeof savedPaneOpen === 'undefined') return;
      updateSavedMeta();
      if (savedPaneOpen !== 'favorites' || favBox) return;
      if (favNoteEditing) favRedrawWaits = true; else showSavedSentences();
    }

    // Enter starts a new line, so a note can be long; Shift+Enter or Ctrl+Enter (⌘ on a Mac) saves,
    // as Reading mode's notes do, but never the Enter that ends an IME conversion (the search box's
    // own guard, app.js isComposing); Esc leaves without saving. `grow` sizes the field as it fills.
    function bindNoteKeys(ta, onSave, onCancel, grow = growNote) {
      let composing = false, confirmedAt = 0;
      ta.addEventListener('compositionstart', () => { composing = true; });
      ta.addEventListener('compositionend', () => { composing = false; confirmedAt = Date.now(); });
      ta.addEventListener('keydown', e => {
        const ime = e.isComposing || e.keyCode === 229 || composing || Date.now() - confirmedAt < 60;
        if (ime || (e.key !== 'Enter' && e.key !== 'Escape')) return;
        if (e.key === 'Enter' && !(e.shiftKey || e.ctrlKey || e.metaKey)) return;
        e.preventDefault();
        e.stopPropagation();
        if (e.key === 'Enter') onSave(); else onCancel();
      });
      ta.addEventListener('input', () => grow(ta));
    }
    // The field grows with what is written, up to `max` px (then it scrolls inside), and keeps the
    // line being typed in view
    function growNote(ta, max = Infinity) {
      ta.style.height = 'auto';
      const h = ta.scrollHeight + ta.offsetHeight - ta.clientHeight;
      ta.style.height = Math.min(h, max) + 'px';
      ta.style.overflowY = h > max ? 'auto' : 'hidden';
      if (document.activeElement !== ta || ta.selectionEnd < ta.value.length) return;
      if (h > max) ta.scrollTop = ta.scrollHeight;
      else if (!ta.closest('.fav-box')) {
        const vv = window.visualViewport;
        const over = ta.getBoundingClientRect().bottom - (vv ? vv.offsetTop + vv.height : window.innerHeight) + 12;
        if (over > 0) window.scrollBy(0, over);
      }
    }
    // ★'s box grows until it would leave what the screen shows, then its field scrolls; on a phone
    // its field stops at a third of what the keyboard leaves, so the sheet stays low on the keyboard.
    // The box is placed again as it grows
    function growFavNote(ta) {
      const fb = favBox;
      const vh = favRoom();
      const rest = fb ? fb.box.offsetHeight - ta.offsetHeight : 120;
      growNote(ta, favOnPhone() ? Math.max(44, Math.min(vh / 3, vh - 12 - rest)) : Math.max(72, vh * 0.6 - rest));
      placeFavBox();
      if (!fb || favOnPhone()) return;
      const over = fb.box.getBoundingClientRect().bottom - window.innerHeight + 12;
      if (over > 0) window.scrollBy(0, over);
    }

    // The sentence as it reads, without its furigana or buttons
    function favQuote(btn) {
      const s = btn.closest('.card')?.querySelector('.main-sentence');
      if (!s) return '';
      const c = s.cloneNode(true);
      c.querySelectorAll('rt, rp, button, .reveal-msg').forEach(el => el.remove());
      return c.textContent.replace(/\s+/g, ' ').trim();
    }


    let favBox = null;
    // What the keyboard leaves of a phone's screen, kept from the last time by the screen's width: the box
    // opens in its place above a keyboard still to come. It opened at the screen's foot and jumped up as the
    // keyboard came
    const FAV_KB_KEY = 'aobana_keyboard_room';
    function favKeptRoom(vv) {
      try {
        const k = JSON.parse(localStorage.getItem(FAV_KB_KEY) || '{}')[Math.round(vv.width)];
        // Not for a window of another height (a split screen)
        return k && k.room > 0 && Math.abs(k.full - vv.height) < 80 ? k.room : 0;
      } catch (e) { return 0; }
    }
    function favKeepRoom(vv, full) {
      try {
        const all = JSON.parse(localStorage.getItem(FAV_KB_KEY) || '{}');
        all[Math.round(vv.width)] = { full: Math.round(full), room: Math.round(vv.height) };
        localStorage.setItem(FAV_KB_KEY, JSON.stringify(all));
      } catch (e) {}
    }
    // The height the box is placed in: the kept one until a keyboard has come and held still
    function favRoom() {
      const vv = window.visualViewport;
      if (!vv) return window.innerHeight;
      return (favBox && !favBox.kbHeld && favBox.room) || vv.height;
    }
    const favOnPhone = () => matchMedia('(max-width: 720px)').matches;
    function openFavBox(id, btn, data, mode) {
      closeFavBox();
      const saved = savedSentences.find(s => s.id === id);
      const back = document.createElement('div');
      back.className = 'fav-box-back';
      const box = document.createElement('div');
      box.className = 'fav-box';
      box.setAttribute('role', 'dialog');
      box.setAttribute('aria-label', t(mode === 'remove' ? 'favnote_remove_title' : 'favnote_title'));
      const head = `<div class="fav-box-head"><div class="fav-box-quote">${esc(favQuote(btn))}</div>
        <button type="button" class="icon-btn fav-box-x" data-act="cancel" aria-label="${esc(t('close'))}">${CLOSE_SVG}</button></div>`;
      box.innerHTML = mode === 'remove'
        ? `${head}<div class="fav-box-was">${esc(saved.note)}</div>
          <div class="fav-box-ask">${esc(t('favnote_remove_ask'))}</div>
          <div class="fav-box-btns"><button type="button" class="btn" data-act="cancel">${esc(t('rm_notes_cancel'))}</button><button type="button" class="btn primary" data-act="remove">${esc(t('favnote_remove'))}</button></div>`
        : `${head}<textarea class="rm-notes-textarea fav-box-note" rows="1" placeholder="${esc(t('favnote_placeholder'))}" aria-label="${esc(t('favnote_placeholder'))}"></textarea>
          <div class="fav-box-btns"><button type="button" class="btn" data-act="cancel">${esc(t('rm_notes_cancel'))}</button><button type="button" class="btn primary" data-act="save">${esc(t('rm_notes_save'))}</button></div>`;
      const fb = { id, btn, data, box, back, mode, seen: new Map() };
      // The box closes once the save is kept: a full storage leaves it open with the note typed
      const save = () => { const note = box.querySelector('.fav-box-note').value.trim(); if (!favSave(id, data, note)) return false; closeFavBox(); return true; };
      const remove = () => { closeFavBox(); favUnsave(id, btn); };
      box.addEventListener('click', e => {
        const act = e.target.closest('[data-act]')?.dataset.act;
        if (act === 'cancel') closeFavBox();
        else if (act === 'save') save();
        else if (act === 'remove') remove();
      });
      back.addEventListener('click', () => closeFavBox());
      back.addEventListener('touchmove', noDragBehind, { passive: false });
      box.addEventListener('touchmove', noDragBehind, { passive: false });
      const onKey = e => {
        if (e.key === 'Escape' && !(e.isComposing || e.keyCode === 229)) { e.preventDefault(); e.stopPropagation(); closeFavBox(); }
      };
      // The keyboard opening or the window changing size: the box is sized and placed again. On a phone
      // the box closes at once on the first sign of the keyboard going down (before placing again, so
      // it never jumps down onto the restored bar and lingers for KB_SETTLE_MS): the keyboard was up
      // (the height under three quarters of the tallest seen at this width) and the height is back over
      // 85% of it. A note typed is saved first (hiding the keyboard threw it away); one left empty is as Cancel.
      // A turned phone keeps each width's tallest height. A viewport scroll only moves the box, without
      // re-measuring the note field
      const kbGone = () => {
        const vv = window.visualViewport;
        if (favBox !== fb || !vv || !favOnPhone() || !box.querySelector('.fav-box-note')) return false;
        const h = vv.height;
        if (fb.kbW !== vv.width) {
          // Turned and back with the keyboard up, its width's full height again, never the keyboard-open one
          fb.seen.set(fb.kbW, fb.tallest);
          fb.kbW = vv.width;
          fb.tallest = fb.seen.get(vv.width) || Math.max(h, window.innerHeight);
          fb.kbSeen = h < fb.tallest * 0.75;
          fb.room = 0;
          return false;
        }
        fb.tallest = Math.max(fb.tallest || 0, h);
        if (h < fb.tallest * 0.75) fb.kbSeen = true;
        else if (fb.kbSeen && h >= fb.tallest * 0.85) {
          // A full storage keeps the box open with the note, and says so (favSave)
          fb.kbSeen = false;
          fb.room = 0;
          if (box.querySelector('.fav-box-note').value.trim()) return save();
          closeFavBox();
          return true;
        }
        return false;
      };
      const place = e => {
        if (kbGone()) return;
        if (fb.kbSeen && e?.type !== 'scroll') {
          clearTimeout(fb.hold);
          fb.hold = setTimeout(() => {
            if (favBox !== fb || !fb.kbSeen) return;
            fb.kbHeld = true;
            favKeepRoom(window.visualViewport, fb.tallest);
            const ta = box.querySelector('.fav-box-note');
            if (ta) growFavNote(ta);
          }, KB_SETTLE_MS);
        }
        const note = box.querySelector('.fav-box-note');
        if (note && e?.type !== 'scroll') growFavNote(note); else placeFavBox();
      };
      document.addEventListener('keydown', onKey, true);
      window.addEventListener('resize', place);
      window.visualViewport?.addEventListener('resize', place);
      window.visualViewport?.addEventListener('scroll', place);
      fb.unbind = () => {
        document.removeEventListener('keydown', onKey, true);
        window.removeEventListener('resize', place);
        window.visualViewport?.removeEventListener('resize', place);
        window.visualViewport?.removeEventListener('scroll', place);
      };
      // Opened with the keyboard already up: core.js's tallest height and kb-up start the count
      if (window.visualViewport) {
        const root = document.documentElement;
        fb.kbW = window.visualViewport.width;
        fb.tallest = Math.max(window.visualViewport.height, parseFloat(pageVar('--kb-full-h')) || 0);
        fb.kbSeen = root.classList.contains('kb-up');
      }
      favBox = fb;
      const phone = favOnPhone();
      if (phone && mode !== 'remove' && window.visualViewport && !fb.kbSeen
          && matchMedia('(pointer: coarse)').matches) fb.room = favKeptRoom(window.visualViewport);
      box.classList.toggle('on-phone', phone);
      back.classList.toggle('on-phone', phone);
      document.body.append(back, box);
      placeFavBox();
      const ta = box.querySelector('.fav-box-note');
      if (ta) {
        bindNoteKeys(ta, save, () => closeFavBox(), growFavNote);
        growFavNote(ta);
        try { ta.focus({ preventScroll: true }); } catch (e) {}
      } else {
        try { box.querySelector('[data-act="remove"]').focus({ preventScroll: true }); } catch (e) {}
      }
    }

    function closeFavBox() {
      const fb = favBox;
      if (!fb) return;
      favBox = null;
      fb.unbind();
      fb.box.remove();
      fb.back.remove();
    }

    function placeFavBox() {
      const fb = favBox;
      if (!fb) return;
      const { box, back } = fb;
      const phone = favOnPhone();
      box.classList.toggle('on-phone', phone);
      back.classList.toggle('on-phone', phone);
      if (phone) {
        const vv = window.visualViewport;
        const w = vv ? vv.width : window.innerWidth, h = favRoom(), gap = 8;
        // A card floating a fixed gap above the bottom of what the keyboard leaves, and in from the
        // sides. Edge for Android hides its bottom bar under the keyboard without giving the page that
        // room, and tells the page only a moment later: a sheet kept flush stepped 55 px up, then down
        box.style.width = (w - 2 * gap) + 'px';
        box.style.left = Math.round((vv ? vv.offsetLeft : 0) + gap) + 'px';
        box.style.top = Math.round((vv ? vv.offsetTop : 0) + Math.max(gap, h - gap - box.offsetHeight)) + 'px';
        return;
      }
      // The list may have been drawn again since: the sentence's card as it is now
      const card = (fb.btn.isConnected && fb.btn.closest('.card')) || document.getElementById('card-' + fb.id);
      if (!card) return;
      const cr = card.getBoundingClientRect();
      const under = (card.querySelector('.file-title') || card).getBoundingClientRect();
      const bw = Math.max(260, Math.min(440, cr.width - 24));
      box.style.width = bw + 'px';
      box.style.left = Math.round(window.scrollX + Math.max(8, cr.right - 12 - bw)) + 'px';
      box.style.top = Math.round(window.scrollY + under.bottom + 6) + 'px';
    }

    // A manga result's page label opens Reading mode at that page, as a look: on a card as the
    // card's 読書モードで開く does, on a Media page at once.
    // Favorites too: their rowids follow a re-index (relocateSaved).
    function pageLabel(r) {
      const label = esc(t('page_n', { n: fmt(r.page) }));
      if (r.media_type !== 'manga' || !r.rowid || typeof rmSupportsMedia !== 'function' || !rmSupportsMedia('manga')) return label;
      return `<a class="page-link" role="button" tabindex="0" data-file="${esc(r.file || '')}" data-page="${Number(r.page) || 1}" onclick="openPageInReader(this, event)" onkeydown="if(event.key==='Enter'||event.key===' ')openPageInReader(this, event)" title="${esc(t('page_open'))}">${label}</a>`;
    }
    function openPageInReader(el, event) {
      if (event) { event.preventDefault(); event.stopPropagation(); }
      if (el.closest('.result-card')) return openInReader(el, event);
      const file = el.dataset.file, page = Number(el.dataset.page) || 1;
      if (!file || typeof mediaDetailFolder === 'undefined' || !mediaDetailFolder) return;
      openReadingMode({ media: 'manga', folder: mediaDetailFolder, file, target: { file, page }, explicitStart: true, peek: true });
    }

    const REVEAL_SVG = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round"><path d="M3 6A1.5 1.5 0 0 1 4.5 4.5h4.6l2 2.2h8.4A1.5 1.5 0 0 1 21 8.2v9.8a1.5 1.5 0 0 1-1.5 1.5h-15A1.5 1.5 0 0 1 3 18z"/></svg>';
    function revealIconHTML(media, file, folder = '') {
      if (ON_PHONE || !MEDIA_SHOWN.includes(media) || (!file && !folder)) return '';
      const target = file ? `data-file="${encodeURIComponent(file)}"` : `data-folder="${encodeURIComponent(folder)}"`;
      return `<button type="button" class="reveal-btn" data-media="${esc(media)}" ${target} onclick="revealInFolder(event, this)" aria-label="${esc(t('reveal'))}" title="${esc(t('reveal'))}">${REVEAL_SVG}</button>`;
    }

    function ownMarkHTML(r) {
      if (!r.own_words) return '';
      // The narrators' talk after the book, and the author's profile, say so instead
      const note = esc(t(r.free_talk ? 'free_talk_note' : r.end_matter ? 'end_matter_note' : 'own_words_note'));
      return `<button type="button" class="own-mark" onclick="showOwnNote(this, event)" aria-label="${note}" title="${note}">＊</button>`;
    }
    function showOwnNote(button, event) {
      event?.preventDefault(); event?.stopPropagation();
      const scope = button.closest('.src, .main-sentence') || button.parentElement;
      scope.querySelector('.own-msg')?.remove();
      const msg = document.createElement('span');
      msg.className = 'reveal-msg own-msg';
      msg.dataset.rmUi = '1';
      msg.textContent = button.getAttribute('aria-label') || t('own_words_note');
      scope.append(msg);
      setTimeout(() => msg.remove(), 9000);
    }
    // Reading mode drops a button's onclick: there the mark's note opens from here
    document.addEventListener('click', e => {
      const mark = e.target.closest?.('.own-mark');
      if (mark && !mark.getAttribute('onclick')) showOwnNote(mark, e);
    });

    function srcWithReveal(r) {
      const title = namePartsHtml(nameParts(r.title || r.folder || ''));
      // An audiobook's result says when in the audio it is, a sentence the speech model wrote with ＊ before it
      return `${title}${r.page ? ' · ' + pageLabel(r) : ''}${r.time ? ' · ' + ownMarkHTML(r) + esc(r.time) : ''}`;
    }
    // Open in Reading mode only beside Open in Media, as before
    function openIconsHTML(r) {
      const media = openInMediaIconHTML(r);
      return media && media + openInReaderIconHTML(r);
    }

    const copyIcon = name => spriteIcon(name === 'audio' ? 'audio-copy' : name);
    function copySentenceButton() {
      const label = esc(t('copy_sentence'));
      return `<button type="button" class="tb text-copy" onclick="copySentence(this, event)" aria-label="${label}" title="${label}">${copyIcon('copy')}</button>`;
    }
    // What the card shows: an element the page hides (furigana off, a speaker tag hidden) is left
    // out. The HTML keeps the ruby and the match: <b> where a Reibun card bolds it (the match, and
    // hl-tail; hl-tail-p is plain there). The text puts a reading in （）after its word. With `range`,
    // only the selected part, without its readings: a selection copies the text as it reads
    const copyBold = (tag, el) => tag === 'mark' || tag === 'b' || el.classList.contains('hl-tail');
    // A subtitle's tag (Settings, 字幕): 表示 draws it grey beside the line, so the copy button leaves
    // it out, and a selection that takes it copies it grey; so does ⚟ or ☎ under 非表示
    const subTagGrey = el => el.classList.contains('sub-tag') && (document.documentElement.classList.contains('sub-tags-label')
      || (el.classList.contains('sub-mark') && document.documentElement.classList.contains('sub-tags-off')));
    // Grey as <font color>: Anki's paste keeps a span's colour only while Anki is light
    const COPY_GREY = '#a0a0a0';
    function copiedLine(node, html, range = null, readings = true) {
      let out = '';
      for (const child of node.childNodes) {
        if (range && !range.intersectsNode(child)) continue;
        if (child.nodeType === Node.TEXT_NODE) {
          const data = range ? child.data.slice(child === range.startContainer ? range.startOffset : 0,
                                                child === range.endContainer ? range.endOffset : undefined) : child.data;
          out += html ? esc(data) : data; continue;
        }
        if (child.nodeType !== Node.ELEMENT_NODE || getComputedStyle(child).display === 'none' || (!range && subTagGrey(child))) continue;
        const tag = child.tagName.toLowerCase();
        if (!readings && (tag === 'rt' || tag === 'rp')) continue;
        const inner = copiedLine(child, html, range, readings);
        const grey = html && inner && subTagGrey(child);
        const styled = s => grey ? `<font color="${COPY_GREY}">${s}</font>` : s;
        if (tag === 'br') out += html ? '<br>' : '\n';
        else if (html && inner && copyBold(tag, child)) out += styled(`<b>${inner}</b>`);
        else if (html) out += styled(tag === 'ruby' && !inner.includes('<rt>') || !['ruby', 'rt', 'rp', 'rb'].includes(tag) ? inner : `<${tag}>${inner}</${tag}>`);
        else if (tag === 'rt') out += inner ? `（${inner}）` : '';
        else if (tag !== 'rp') out += inner;
      }
      return out;
    }
    // One <b> for a match the page drew in pieces (食べ + させられた), as Reibun joins them
    const copiedHtml = (line, range = null, readings = true) => copiedLine(line, true, range, readings).trim().replace(/<\/b><b>/g, '');
    async function copySentence(button, event) {
      event?.preventDefault(); event?.stopPropagation();
      const line = button.closest('.card')?.querySelector('.file-title .main-sentence');
      if (!line) return;
      const html = copiedHtml(line), text = copiedLine(line, false).trim();
      if (!(await copyToClipboard(text, html))) return;
      copyDone(button, 'copy', 'copy_sentence');
    }
    // A selection inside one Custom line, or one subtitle line whose tags are hidden or grey, is copied
    // the same way, without its readings and with a selected tag grey; any other selection is the
    // browser's own copy
    document.addEventListener('copy', e => {
      const sel = getSelection();
      if (!e.clipboardData || !sel.rangeCount || sel.isCollapsed) return;
      const range = sel.getRangeAt(0), from = range.startContainer;
      const line = (from.nodeType === Node.ELEMENT_NODE ? from : from.parentElement)?.closest('.main-sentence');
      const tagsShown = !document.documentElement.matches('.sub-tags-off, .sub-tags-label');
      if (!line || !line.contains(range.endContainer) || !line.querySelector(tagsShown ? '.custom-text' : '.custom-text, .sub-tag')) return;
      const html = copiedHtml(line, range, false);
      if (!html) return;
      e.clipboardData.setData('text/html', html);
      e.clipboardData.setData('text/plain', copiedLine(line, false, range, false).trim());
      e.preventDefault();
    });
    // A double or triple click on a card's empty space selects nothing. The browser took the nearest
    // letter, or a line break that ran on through the closed context, which then opened selected
    // and copied as a blank
    const overText = (x, y) => {
      const at = document.caretPositionFromPoint ? document.caretPositionFromPoint(x, y) : document.caretRangeFromPoint?.(x, y);
      const node = at && (at.offsetNode || at.startContainer), off = at ? (at.offset ?? at.startOffset) : 0;
      if (!node || node.nodeType !== Node.TEXT_NODE) return false;
      const r = document.createRange();
      for (const i of [off - 1, off]) {
        if (i < 0 || i >= node.length) continue;
        r.setStart(node, i); r.setEnd(node, i + 1);
        if ([...r.getClientRects()].some(b => x >= b.left - 1 && x <= b.right + 1 && y >= b.top - 1 && y <= b.bottom + 1)) return true;
      }
      return false;
    };
    document.addEventListener('mousedown', e => {
      if (e.detail < 2 || e.button !== 0 || !e.target.closest?.('.card')) return;
      if (e.target.closest('button, a, input, textarea, select, [contenteditable]')) return;
      if (!overText(e.clientX, e.clientY)) e.preventDefault();
    });
    async function copyToClipboard(text, html = '') {
      // Safari writes the page's own text colour into copied HTML, white from a dark page, and Anki keeps it:
      // said here to take the colour of where it is pasted
      if (html && /^Apple/.test(navigator.vendor || '')) html = `<span style="color:inherit">${html}</span>`;
      const types = {'text/plain': new Blob([text], {type: 'text/plain'})};
      if (html) types['text/html'] = new Blob([html], {type: 'text/html'});
      try { await navigator.clipboard.write([new ClipboardItem(types)]); return true; }
      catch (_) {
        // Not a secure page (the phone on the LAN): the old way, the copy event's own clipboard.
        const put = e => { e.clipboardData.setData('text/plain', text); if (html) e.clipboardData.setData('text/html', html); e.preventDefault(); };
        document.addEventListener('copy', put);
        try { return document.execCommand('copy'); } catch (_) { return false; }
        finally { document.removeEventListener('copy', put); }
      }
    }
    // Copied, or else `el` is selected, so a long press copies it (the update command, Reibun's code)
    async function copyOrSelect(text, el) {
      if (await copyToClipboard(text)) return true;
      const range = document.createRange(); range.selectNodeContents(el);
      const sel = getSelection(); sel.removeAllRanges(); sel.addRange(range);
      return false;
    }
    function copyDone(button, icon, label) {
      clearTimeout(button._copied);
      button.innerHTML = copyIcon('done'); button.title = t('copied');
      button._copied = setTimeout(() => { button.innerHTML = copyIcon(icon); button.title = t(label); }, 1500);
    }

    async function revealInFolder(event, button) {
      if (event) event.stopPropagation();
      const body = { media: button.dataset.media };
      if (button.dataset.file) body.file = decodeURIComponent(button.dataset.file);
      if (button.dataset.folder) body.folder = decodeURIComponent(button.dataset.folder);
      if (button.dataset.check) body.check = decodeURIComponent(button.dataset.check);
      if (button.dataset.checkFolder !== undefined) body.check_folder = decodeURIComponent(button.dataset.checkFolder);
      const res = await apiPost('/api/reveal', body).catch(() => null);
      const row = button.closest('.episode-header');
      const scope = row ? row.parentElement : button.parentElement;
      const old = scope.querySelector(':scope > .reveal-msg');
      if (old) old.remove();
      if (res && !res.error) return;
      const msg = document.createElement('span');
      msg.className = 'reveal-msg warn';
      msg.textContent = res && ['not_found', 'not_indexed'].includes(res.error) ? t('reveal_err_gone') : revealErrText(res);
      (row || button).after(msg);
      setTimeout(() => msg.remove(), 6000);
    }

