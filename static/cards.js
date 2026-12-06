    function renderBatches() {
      const resultsContainer = document.getElementById('results');
      const emptyState = document.getElementById('empty-state');
      resultsContainer.innerHTML = '';
      starRows.clear();

      if (allResults.length === 0) {
        emptyState.style.display = 'block';
        if (observer) observer.disconnect();
        return;
      } else {
        emptyState.style.display = 'none';
      }

      const numBatches = Math.ceil(allResults.length / BATCH_SIZE);
      for (let i = 0; i < numBatches; i++) {
        const wrapper = document.createElement('div');
        wrapper.className = 'batch-wrapper';
        wrapper.dataset.index = i;
        wrapper.innerHTML = buildBatchHTML(i);
        resultsContainer.appendChild(wrapper);
      }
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
                return;
            }
            if (data.busy) {
                sentinel.innerHTML = busyLine('1.5em');
                return;
            }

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
        } catch (err) {
            console.error("Fetch more error:", err);
            sentinel.innerHTML = '';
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
    function buildBatchHTML(batchIndex) {
      const start = batchIndex * BATCH_SIZE;
      const end = Math.min(start + BATCH_SIZE, allResults.length);
      const currentQ = PARAMS.get('q') || '';
      let html = '';
      for (let i = start; i < end; i++) {
        const r = allResults[i];
        const rId = lineId(r.line);
        const isSaved = savedSentences.some(s => s.id === rId);

        const savedItemData = {...r, id: rId};
        if (!savedItemData.original_q) savedItemData.original_q = currentQ;

        // お気に入り's Select mode (saved.js): the card carries its checkbox, ticked or not
        const picking = TAB === 'saved' && typeof favPicking !== 'undefined' && favPicking;
        const ticked = picking && favPicked.has(rId);
        html += `
        <div class="card${ticked ? ' fav-picked' : ''}" id="card-${rId}">
          ${picking ? favSelBoxHTML(rId, ticked) : ''}
          <div class="card-meta">
            <div class="src">${audioButton(r)}${withCopy(srcWithReveal(r), audioCopyButton(r))}</div>
            <div class="chars">${knowledgeHtml(r)}${r.char_count !== undefined ? esc(t('chars', { n: r.char_count })) : ''}</div>
          </div>
          <div class="file-title">
            <span class="main-sentence">${isSubs(r) ? markSubTags(r.display_line) : r.display_line}</span>
            <div class="actions-box">
              <button class="icon-btn ${isSaved ? 'star-active' : ''}" onclick="toggleSave('${rId}', this)" data-star="${starKey(savedItemData)}" aria-label="${esc(t('sc_save'))}">
                <span>★</span>
              </button>
              <button class="icon-btn" onclick="toggleContext(this)" aria-label="${esc(t('sc_context'))}" data-rowid="${r.rowid}" data-file="${encodeURIComponent(r.file)}" data-media="${esc(r.media_type || '')}" data-saved-context="${r.context ? encodeURIComponent(r.context) : ''}">
                <span>⋯</span>
              </button>
              ${TAB === 'saved' && typeof exportOneButtonHTML === 'function' ? exportOneButtonHTML(rId) : ''}
            </div>
          </div>
          ${TAB === 'saved' ? favNoteHtml(rId) : ''}
          <div class="context">${r.context ? r.context : ''}</div>
        </div>
        `;
      }
      return html;
    }

    async function toggleContext(btn) {
      const card = btn.closest('.card');
      const ctx = card ? card.querySelector('.context') : btn.parentElement.parentElement.nextElementSibling;
      const isHidden = window.getComputedStyle(ctx).display === 'none';
      if (isHidden) {
        // A favorite's saved context is from an older window: fetched again, kept only for a failed fetch
        const savedCtx = btn.dataset.savedContext;
        if (!ctx.dataset.loaded) {
          ctx.innerHTML = `<div class="status-line">${esc(t('loading'))}</div>`;
          ctx.style.display = 'block';
          ctx.classList.remove('anim-close');
          ctx.classList.add('anim-open');
          try {
            const rowid = btn.dataset.rowid;
            const fileEnc = btn.dataset.file;
            let q = PARAMS.get('q') || '';
            try {
               const starBtn = card?.querySelector('[data-star]') || btn.previousElementSibling;
               const btnData = starRow(starBtn);
               if (btnData && btnData.original_q) q = btnData.original_q;
            } catch(e) {}
            const media = btn.dataset.media ? `&media=${encodeURIComponent(btn.dataset.media)}` : '';
            const asked = `/api/context?rowid=${rowid}&file=${fileEnc}&q=${encodeURIComponent(q)}${media}&before=3&after=3`;
            const res = await fetch(asked);
            // Not kept as loaded: opened again after the run, it reads the context
            if (await busyAnswer(res)) { ctx.innerHTML = savedCtx ? decodeURIComponent(savedCtx) : busyLine('0.5em 0'); return; }
            const data = await res.json();
            if (data.context) {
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
            ctx.dataset.loaded = 'true';
          } catch (e) {
            if (!isCancel(e)) ctx.innerHTML = savedCtx ? decodeURIComponent(savedCtx) : `<div class="error-text">${esc(t('load_failed'))}</div>`;
          }
        } else {
          ctx.style.display = 'block';
          ctx.classList.remove('anim-open');
          ctx.classList.add('anim-open');
        }
      } else {
        ctx.classList.remove('anim-open');
        ctx.classList.add('anim-close');
        setTimeout(() => {
          if (ctx.classList.contains('anim-close')) {
            ctx.style.display = 'none';
            ctx.classList.remove('anim-close');
          }
        }, 140);
      }
    }

    const ICON_MEDIA = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="4" width="18" height="16" rx="2"/><path d="M3 9h18M8 4v5M16 4v5"/></svg>';
    function openInMediaIconHTML(r) {
      if (!['subs', 'epub', 'manga', 'custom', 'audio'].includes(r.media_type || 'subs') || !r.file || !r.rowid) return '';
      const label = esc(t('open_in_media'));
      return `<button type="button" class="reveal-btn" onclick="openInMedia(this, event)" aria-label="${label}" title="${label}">${ICON_MEDIA}</button>`;
    }

    function openInReaderIconHTML(r) {
      const media = r.media_type || 'subs';
      if (!r.file || !r.rowid || typeof rmSupportsMedia !== 'function' || !rmSupportsMedia(media)) return '';
      if (media === 'custom' && !/\.(txt|md)$/i.test(r.file)) return '';
      const label = esc(t('open_in_reader'));
      return `<button type="button" class="reveal-btn" onclick="openInReader(this, event)" aria-label="${label}" title="${label}">${rmBookSvg()}</button>`;
    }

    async function cardLinePlace(el, event) {
      if (event) event.stopPropagation();
      const card = el.closest('.card');
      const ctxBtn = card && card.querySelector('button[onclick*="toggleContext"]');
      const row = ctxBtn && starRow(ctxBtn.previousElementSibling);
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
        delete ctx.dataset.loaded;
        return null;
      }
      if (!got.url) return null;
      saveSearchReturn(card);
      return { row, got };
    }
    async function openInMedia(el, event) {
      const p = await cardLinePlace(el, event);
      if (p) window.location.href = p.got.url;
    }
    // Reading mode finds the line by its text, as the reader lays out the file, not by the index's
    // rows; a manga line by its page. A line or file that is gone opens Media, with its notice.
    // The reader's Back returns to the card (reader_core.js closeReadingMode).
    async function openInReader(el, event) {
      const p = await cardLinePlace(el, event);
      if (!p) return;
      const d = p.got.place;
      if (!d || d.status !== 'ok') { window.location.href = p.got.url; return; }
      const media = p.row.media_type || 'subs';
      const doc = new DOMParser().parseFromString(p.row.display_line || p.row.line || '', 'text/html');
      doc.querySelectorAll('rt, rp').forEach(n => n.remove());
      // An audiobook's part is a chapter of the book: the book's name, a backslash, its number. The
      // server's, since a saved line (保存) keeps no chapter (core.js cleanFavorite)
      const chapter = d.chapter_no ?? p.row.chapter_no ?? 0;
      const file = media === 'audio' ? d.file + String.fromCharCode(92) + chapter : d.file;
      // nth: which copy of the sentence, where its part says it more than once (/api/reader/at)
      const target = media === 'manga' ? { file, page: p.row.page || 1 } : { file, text: doc.body.textContent || '', nth: d.nth || 0 };
      // backSeq: this page's history entry (core.js aobanaSeq), the one Back returns to
      const backSeq = (history.state && typeof history.state === 'object' && history.state.aobanaSeq) || 0;
      jumpToReadingMode({ media, folder: media === 'custom' ? d.path : d.folder, file, target, explicitStart: true, back: 'card', backSeq });
    }

    const SEARCH_RETURN = 'aobana_search_return';
    function saveSearchReturn(card, auto) {
      const cards = [...document.querySelectorAll('#results .card')];
      const open = [];
      cards.forEach((c, i) => {
        const ctx = c.querySelector('.context');
        if (ctx && window.getComputedStyle(ctx).display !== 'none') open.push(i);
      });
      // y: where the page stood, so it stands there from the first frame while the results come
      // (app.js#searchKeptY)
      const state = { url: location.pathname + location.search, tab: TAB, count: allResults.length,
        index: cards.indexOf(card), dy: Math.round(card.getBoundingClientRect().top), y: Math.round(window.scrollY), open };
      if (auto) state.auto = 1;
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
    let searchReturnRunning = false;
    async function restoreSearchReturn() {
      let s = null;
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
        for (let tries = 0; allResults.length < s.count && hasMoreResults && tries < 200; tries++) {
          if (isFetchingMore) { await new Promise(r => setTimeout(r, 100)); continue; }
          await fetchMoreResults();
        }
        const cards = document.querySelectorAll('#results .card');
        const card = cards[s.index];
        if (!card) return;
        // Opened before the card is placed: an open context above it moves it down
        const btns = (Array.isArray(s.open) ? s.open : []).map(i => cards[i] && cards[i].querySelector('button[onclick*="toggleContext"]'));
        await Promise.all(btns.filter(Boolean).map(btn => toggleContext(btn).catch(() => {})));
        await holdCardAt(card, s.dy);
      } finally {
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
    window.addEventListener('pagehide', e => {
      if (e.persisted || TAB !== 'search' || !allResults.length) return;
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

    function favSave(id, data, note) {
      // The stored list first: a tab the browser had frozen may not have had the other tab's change yet
      savedSentences = loadSavedSentences();
      if (savedSentences.some(s => s.id === id)) { favSyncStars(id, true); return; }
      data.note = note;
      data.note_at = note ? Date.now() : 0;
      if (TAB === 'saved' && unstarredAt.has(id)) {
        savedSentences.splice(Math.min(unstarredAt.get(id), savedSentences.length), 0, data);
        unstarredAt.delete(id);
      } else {
        savedSentences.unshift(data);
      }
      store.set('savedSentences', JSON.stringify(savedSentences));
      favSyncStars(id, true);
      if (TAB === 'saved') { updateSavedMeta(); favNoteRefresh(id); }
    }

    function favUnsave(id, btn) {
      savedSentences = loadSavedSentences();
      const at = savedSentences.findIndex(s => s.id === id);
      if (TAB === 'saved' && at >= 0) unstarredAt.set(id, at);
      savedSentences = savedSentences.filter(s => s.id !== id);
      store.set('savedSentences', JSON.stringify(savedSentences));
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
    window.addEventListener('storage', e => {
      if (e.key !== 'savedSentences') return;
      savedSentences = loadSavedSentences();
      const ids = new Set(savedSentences.map(s => s.id));
      document.querySelectorAll('.card[id^="card-"]').forEach(card => {
        card.querySelector('[data-star]')?.classList.toggle('star-active', ids.has(card.id.slice(5)));
      });
      if (TAB !== 'saved' || typeof savedPaneOpen === 'undefined') return;
      updateSavedMeta();
      if (savedPaneOpen === 'favorites' && !favBox && !favNoteEditing) showSavedSentences();
    });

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
    // ★'s box grows until it would leave what the screen shows (on a phone, what the keyboard
    // leaves), then its field scrolls; the box is placed again as it grows
    function growFavNote(ta) {
      const fb = favBox;
      const vv = window.visualViewport;
      const vh = vv ? vv.height : window.innerHeight;
      const rest = fb ? fb.box.offsetHeight - ta.offsetHeight : 120;
      growNote(ta, Math.max(72, (favOnPhone() ? vh - 24 : vh * 0.6) - rest));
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
        <button type="button" class="icon-btn fav-box-x" data-act="cancel" aria-label="${esc(t('close'))}"><span>✕</span></button></div>`;
      box.innerHTML = mode === 'remove'
        ? `${head}<div class="fav-box-was">${esc(saved.note)}</div>
          <div class="fav-box-ask">${esc(t('favnote_remove_ask'))}</div>
          <div class="fav-box-btns"><button type="button" class="btn" data-act="cancel">${esc(t('rm_notes_cancel'))}</button><button type="button" class="btn primary" data-act="remove">${esc(t('favnote_remove'))}</button></div>`
        : `${head}<textarea class="rm-notes-textarea fav-box-note" rows="1" placeholder="${esc(t('favnote_placeholder'))}" aria-label="${esc(t('favnote_placeholder'))}"></textarea>
          <div class="fav-box-btns"><button type="button" class="btn" data-act="cancel">${esc(t('rm_notes_cancel'))}</button><button type="button" class="btn primary" data-act="save">${esc(t('rm_notes_save'))}</button></div>`;
      const fb = { id, btn, data, box, back, mode };
      const save = () => { const note = box.querySelector('.fav-box-note').value.trim(); closeFavBox(); favSave(id, data, note); };
      const remove = () => { closeFavBox(); favUnsave(id, btn); };
      box.addEventListener('click', e => {
        const act = e.target.closest('[data-act]')?.dataset.act;
        if (act === 'cancel') closeFavBox();
        else if (act === 'save') save();
        else if (act === 'remove') remove();
      });
      back.addEventListener('click', () => closeFavBox());
      const onKey = e => {
        if (e.key === 'Escape' && !(e.isComposing || e.keyCode === 229)) { e.preventDefault(); e.stopPropagation(); closeFavBox(); }
      };
      // The keyboard opening or the window changing size: the box is sized and placed again
      const place = () => { const note = box.querySelector('.fav-box-note'); if (note) growFavNote(note); else placeFavBox(); };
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
      favBox = fb;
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
        const w = vv ? vv.width : window.innerWidth, h = vv ? vv.height : window.innerHeight;
        const bw = Math.min(440, w - 24);
        box.style.width = bw + 'px';
        box.style.left = Math.round((vv ? vv.offsetLeft : 0) + (w - bw) / 2) + 'px';
        box.style.top = Math.round((vv ? vv.offsetTop : 0) + Math.max(12, (h - box.offsetHeight) / 2)) + 'px';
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

    // False when the server gave no answer (saved.js relocateFavorites asks again)
    async function relocateSaved() {
      const sent = savedSentences.map(s => s.id);
      const items = savedSentences.map(s => ({ rowid: s.rowid, file: s.file, line: s.line, media_type: s.media_type }));
      if (!items.length) return true;
      // The server reads 5,000 a request (RELOCATE_MAX): more go in batches
      const answers = new Map();
      for (let at = 0; at < items.length; at += 5000) {
        const res = await apiPost('/api/relocate', { items: items.slice(at, at + 5000) }).catch(() => null);
        if (!res || !Array.isArray(res.items)) return false;
        res.items.forEach((u, i) => answers.set(sent[at + i], { u, v: (Array.isArray(res.audio) && res.audio[i]) || null }));
      }
      // Each answer by its sentence, into the stored list as it is now: a ★ or a note made while the
      // server answered (in this tab or another) stays, and the list is written only when a line
      // moved or left. A write of the list read before the wait would put back an old copy over
      // another tab's change
      savedSentences = loadSavedSentences();
      let moved = 0;
      const gone = new Set();
      // A saved line's ▶ and copy audio, as its Search card has: the server says which lines have audio now
      const before = savedVoices.size;
      savedVoices.clear();
      for (const s of savedSentences) {
        const a = answers.get(s.id);
        if (!a) continue;
        if (a.u) {
          moved++;
          if (a.u.gone) { gone.add(s.id); continue; }
          s.rowid = a.u.rowid; s.file = a.u.file;
        }
        if (a.v && (a.v.audio || a.v.voice)) savedVoices.set(s.id, a.v);
      }
      if (!moved && !before && !savedVoices.size) return true;
      if (moved) {
        savedSentences = savedSentences.filter(s => !gone.has(s.id));
        store.set('savedSentences', JSON.stringify(savedSentences));
      }
      if (TAB === 'saved') showSavedSentences();
      return true;
    }

    // id -> {audio, time} of the saved lines that have audio now, a book's line {voice}; never
    // stored: a star keeps the sentence, not its audio
    const savedVoices = new Map();
    // In the order its menu chose (saved.js favOrdered)
    function showSavedSentences() {
      const list = typeof favOrdered === 'function' ? favOrdered() : savedSentences;
      allResults = list.map(s => savedVoices.has(s.id) ? {...s, ...savedVoices.get(s.id)} : s);
      updateSavedMeta();
      const empty = document.getElementById('empty-state');
      empty.dataset.i18n = 'no_saved';
      empty.textContent = t('no_saved');
      renderBatches();
    }

    function pageLabel(r) {
      const label = esc(t('page_n', { n: fmt(r.page) }));
      if (r.media_type !== 'manga' || !r.rowid) return label;
      return `<a class="page-link" href="/manga/view/${Number(r.rowid)}" target="aobana-manga-page" title="${esc(t('page_open'))}">${label}</a>`;
    }

    const REVEAL_SVG = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round"><path d="M3 6A1.5 1.5 0 0 1 4.5 4.5h4.6l2 2.2h8.4A1.5 1.5 0 0 1 21 8.2v9.8a1.5 1.5 0 0 1-1.5 1.5h-15A1.5 1.5 0 0 1 3 18z"/></svg>';
    function revealIconHTML(media, file, folder = '') {
      if (ON_PHONE || !['subs', 'epub', 'manga', 'custom', 'audio'].includes(media) || (!file && !folder)) return '';
      const target = file ? `data-file="${encodeURIComponent(file)}"` : `data-folder="${encodeURIComponent(folder)}"`;
      return `<button type="button" class="reveal-btn" data-media="${esc(media)}" ${target} onclick="revealInFolder(event, this)" aria-label="${esc(t('reveal'))}" title="${esc(t('reveal'))}">${REVEAL_SVG}</button>`;
    }

    function ownMarkHTML(r) {
      if (!r.own_words) return '';
      const note = esc(t('own_words_note'));
      return `<button type="button" class="own-mark" onclick="showOwnNote(this, event)" aria-label="${note}" title="${note}">＊</button>`;
    }
    function showOwnNote(button, event) {
      event?.preventDefault(); event?.stopPropagation();
      const scope = button.closest('.reveal-glue, .src, .main-sentence') || button.parentElement;
      scope.querySelector('.own-msg')?.remove();
      const msg = document.createElement('span');
      msg.className = 'reveal-msg own-msg';
      msg.dataset.rmUi = '1';
      msg.textContent = t('own_words_note');
      scope.append(msg);
      setTimeout(() => msg.remove(), 9000);
    }
    // Reading mode drops a button's onclick: there the mark's note opens from here
    document.addEventListener('click', e => {
      const mark = e.target.closest?.('.own-mark');
      if (mark && !mark.getAttribute('onclick')) showOwnNote(mark, e);
    });

    function srcWithReveal(r) {
      const named = nameParts(r.title || r.folder || '');
      const title = namePartsHtml(named);
      const mediaIcon = openInMediaIconHTML(r);
      const icon = mediaIcon && mediaIcon + openInReaderIconHTML(r);
      // An audiobook's result says when in the audio it is, a sentence the speech model wrote with ＊ before it
      if (!icon) return `${title}${r.page ? ' · ' + pageLabel(r) : ''}${r.time ? ' · ' + ownMarkHTML(r) + esc(r.time) : ''}`;
      if (r.time) return `${title} · <span class="reveal-glue">${ownMarkHTML(r)}${esc(r.time)}${icon}</span>`;
      if (r.page) return `${title} · <span class="reveal-glue">${pageLabel(r)}${icon}</span>`;
      // The icon glued to the last letter, or to the last word with its reading over it
      const end = named.pop() || { text: '' };
      if (end.base) return `${namePartsHtml(named)}<span class="reveal-glue">${namePartsHtml([end])}${icon}</span>`;
      const chars = [...end.text];
      const last = chars.pop() || '';
      return `${namePartsHtml(named)}${esc(chars.join(''))}<span class="reveal-glue">${esc(last)}${icon}</span>`;
    }

    const COPY_ICONS = {
      copy: '<rect x="9" y="9" width="12" height="12" rx="2"/><path d="M5 15H4a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1h10a1 1 0 0 1 1 1v1"/>',
      audio: '<path d="M9 18V5l12-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="18" cy="16" r="3"/>',
      done: '<path d="M20 6 9 17l-5-5"/>'
    };
    const copyIcon = name => svgIcon(COPY_ICONS[name]);
    // Inside the source line's last glued span, so the buttons never wrap to a line of their own.
    function withCopy(src, more = '') {
      const label = esc(t('copy_sentence'));
      const buttons = `${more}<button type="button" class="reveal-btn text-copy" onclick="copySentence(this, event)" aria-label="${label}" title="${label}">${copyIcon('copy')}</button>`;
      return src.endsWith('</span>') ? src.slice(0, -7) + buttons + '</span>' : src + buttons;
    }
    // What the card shows: an element the page hides (furigana off, a speaker tag hidden) is left
    // out. The HTML keeps the ruby and the match: <b> where a Reibun card bolds it (the match, and
    // hl-tail; hl-tail-p is plain there). The text puts a reading in （）after its word.
    const copyBold = (tag, el) => tag === 'mark' || tag === 'b' || el.classList.contains('hl-tail');
    function copiedLine(node, html) {
      let out = '';
      for (const child of node.childNodes) {
        if (child.nodeType === Node.TEXT_NODE) { out += html ? esc(child.data) : child.data; continue; }
        if (child.nodeType !== Node.ELEMENT_NODE || getComputedStyle(child).display === 'none') continue;
        const tag = child.tagName.toLowerCase();
        const inner = copiedLine(child, html);
        if (tag === 'br') out += html ? '<br>' : '\n';
        else if (html && inner && copyBold(tag, child)) out += `<b>${inner}</b>`;
        else if (html) out += tag === 'ruby' && !inner.includes('<rt>') || !['ruby', 'rt', 'rp', 'rb'].includes(tag) ? inner : `<${tag}>${inner}</${tag}>`;
        else if (tag === 'rt') out += inner ? `（${inner}）` : '';
        else if (tag !== 'rp') out += inner;
      }
      return out;
    }
    // One <b> for a match the page drew in pieces (食べ + させられた), as Reibun joins them
    const copiedHtml = line => copiedLine(line, true).trim().replace(/<\/b><b>/g, '');
    async function copySentence(button, event) {
      event?.preventDefault(); event?.stopPropagation();
      const line = button.closest('.card')?.querySelector('.file-title .main-sentence');
      if (!line) return;
      const html = copiedHtml(line), text = copiedLine(line, false).trim();
      if (!(await copyToClipboard(text, html))) return;
      copyDone(button, 'copy', 'copy_sentence');
    }
    async function copyToClipboard(text, html = '') {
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

