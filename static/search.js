    // The page's own search (not a title picked in it) while its answer is awaited, by its generation
    let pageSearchGen = 0;
    // A search put back where it was left (Back, a reload: app.js#goToKeptPlace, index.html) holds that place while
    // its answer is awaited and its card is put back, however long, its loading line in view (app.css). An answer
    // past 4 s let it go: the top, the bar floating, then a jump back with the answer
    function searchHoldsPlace() { return pageSearchGen > 0 || searchReturnRunning; }
    async function initFetch(inPage) {
      const q = PARAMS.get('q');
      setTitle(q ? t('title_results', { q }) : t('tab_search'));

      if (currentSearchController) {
          currentSearchController.abort();
      }
      currentSearchController = new AbortController();
      const knownCounts = inPage && q && countsGen === searchGen && sidebarData && sidebarData.global_total != null ? sidebarData : null;
      searchGen++;
      hasMoreResults = false;
      stopSearchEta();
      const holding = !!(inPage && q && allResults.length);
      if (!holding) updateCountNote(null);

      if (!q) {
        document.getElementById('main-loading').style.display = 'none';
        cancelServerSearch(0);
        showSearchHistory(inPage);
        return;
      }
      renderFilterNote();

      saveToHistory(q);
      store.set('aobana_last_search', window.location.pathname + window.location.search);

      document.getElementById('history-state').style.display = 'none';
      const resultsBox = document.getElementById('results');
      if (inPage) {
        resultsBox.style.minHeight = resultsBox.offsetHeight + 'px';
        const side = document.querySelector('.sidebar');
        if (side && getComputedStyle(side).position === 'sticky') {
          const stuckAt = Math.max(0, Math.round(side.parentElement.getBoundingClientRect().top + window.scrollY
                                                 - (parseFloat(getComputedStyle(side).top) || 0)));
          if (window.scrollY > stuckAt) window.scrollTo({ top: stuckAt, behavior: 'instant' });
        }
      }
      const gen = searchGen;
      if (!inPage) pageSearchGen = gen;
      const clearResults = () => {
        if (gen !== searchGen) return;
        updateCountNote(null);
        resultsBox.innerHTML = '';
        document.getElementById('empty-state').style.display = 'none';
      };
      const holdTimer = setTimeout(() => {
        if (gen !== searchGen) return;
        clearResults();
        document.getElementById('main-loading').style.display = 'flex';
      }, 400);
      if (!holding) clearResults();
      startSearchEta(searchParams().toString(), gen);
      serverSearchInFlight++;
      try {
        const firstPage = SORT === 'desc' ? 100 : 500;
        const response = await fetch(apiSearchUrl(`${searchParams().toString()}&limit=${firstPage}&offset=0`), {
            signal: currentSearchController.signal
        });
        const data = await response.json();
        await NAME_READY;

        if (data.aborted) return;
        if (response.status === 409 && data.error === 'known_words_unavailable') { learnUnavailable(); return; }
        if (data.busy) {
          clearResults();
          allResults = [];
          const empty = document.getElementById('empty-state');
          empty.dataset.i18n = 'search_busy';
          empty.textContent = t('search_busy');
          empty.style.display = 'block';
          return;
        }

        outsideMedia = new Set(Array.isArray(data.outside_media) ? data.outside_media : []);
        if (!inPage && choiceOutsideMedia()) { setTimeout(() => applyFolders([], true), 0); return; }
        readingWords = Array.isArray(data.reading_words) ? data.reading_words : [];
        readingDropped = Array.isArray(data.reading_dropped) ? data.reading_dropped : [];
        setEmptyStateForFolders(currentFolders);
        if (LEARN === 'only' && data.learn && !data.learn.unsupported && !currentFolders.length) {
          const empty = document.getElementById('empty-state');
          empty.dataset.i18n = '';
          empty.textContent = t(data.learn.target_known ? 'learn_empty_known' : 'learn_empty', { word: PARAMS.get('q') || '' });
        }

        clearTimeout(holdTimer);
        allResults = data.results;
        updateReadingNote();
        updateLearnNote(data);
        hasMoreResults = data.has_more;
        currentOffset = firstPage;

        if (data.scoped && knownCounts) {
          const folders = (knownCounts.all_folders || []).slice();
          for (const f of [...(data.all_folders || []), ...currentFolders]) if (!folders.includes(f)) folders.push(f);
          renderSidebar({ ...data, folder_counts: { ...data.folder_counts, ...knownCounts.folder_counts }, all_folders: folders,
                          q, global_total: knownCounts.global_total }, inPage);
          countsGen = gen;
        } else if (data.scoped) {
          // A list not drawn for this search waits for those counts, 0.4 s at the most, as the loading line does: a
          // page loaded with a title chosen drew that title alone, then the whole list over it.
          // This search's list already drawn stays, its highlight moved at once.
          const sameList = sidebarShown && sidebarData && sidebarData.q === q;
          if (sameList) renderSidebar(scopedSidebar(data), inPage);
          else {
            sidebarData = scopedSidebar(data);
            updatePhoneTitles();
            setTimeout(() => { if (gen === searchGen && countsGen !== gen) renderSidebar(sidebarData, inPage); }, 400);
          }
          fillOtherCounts(data, gen);
        } else {
          renderSidebar(data, inPage);
          if (data.global_total != null) countsGen = gen;
        }
        updateCountNote(data);
        renderBatches();
        setupLoadMoreSentinel();
        if (!inPage) restoreSearchReturn();

      } catch (err) {
        if (err.name !== 'AbortError') {
            console.error("Fetch error:", err);
            if (gen === searchGen) {
              clearResults();
              document.documentElement.classList.remove('search-return');
              // The error line in view, not under a place held for results that will not come
              releaseKeptPlace();
              document.getElementById('results').innerHTML = `<div class="status-line error-text" style="padding:2em;">${esc(t('error'))}</div>`;
            }
        }
      } finally {
        serverSearchInFlight = Math.max(0, serverSearchInFlight - 1);
        if (pageSearchGen === gen) pageSearchGen = 0;
        // The page being left keeps its spinner until the next page shows (core.js pageLeaving)
        if (gen === searchGen && !pageLeaving()) {
          clearTimeout(holdTimer);
          stopSearchEta();
          document.getElementById('results').style.minHeight = '';
        }
        if (currentSearchController && !currentSearchController.signal.aborted && !pageLeaving()) {
            // The page's search leaves it, if shown, while its card is put back, until the cards show
            // (cards.js#restoreSearchReturn): the page went blank between the two, 0.6 s on a phone
            if (inPage || !searchReturnRunning) document.getElementById('main-loading').style.display = 'none';
        }
      }
    }

    let readingWords = [];
    let readingDropped = [];
    function updateReadingNote() {
      const note = document.getElementById('reading-note');
      const sep = LANG === 'ja' ? '・' : ', ';
      if (readingDropped.length) {
        note.textContent = t('reading_fallback', { word: readingDropped.join(sep) });
        note.hidden = false;
        return;
      }
      const show = readingWords.length > 0 && allResults.length > 0 && searchParams().get('ruby_only') !== 'on'
        && !allResults.some(r => String(r.display_line || '').includes('class="hl-guess"'));
      note.textContent = show ? t('reading_note', { word: readingWords.join(sep) }) : '';
      note.hidden = !show;
    }

    const FOLDER_MEDIA_KEYS = ['subs', 'epub', 'manga', 'custom', 'audio'];
    function splitFolderKey(f) {
      if (typeof f === 'string') {
        for (const m of FOLDER_MEDIA_KEYS) {
          const prefix = m + '::';
          if (f.startsWith(prefix)) return { media: m, name: f.slice(prefix.length) };
        }
      }
      return { media: '', name: f || '' };
    }
    function folderMediaLabel(media) {
      return media ? t('kind_' + media) : '';
    }
    function folderTagHtml(media) {
      return media ? `<span class="media-kind ${media}">${esc(folderMediaLabel(media))}</span>` : '';
    }
    function folderDisplayText(f) {
      const { media, name } = splitFolderKey(f);
      return media ? `${name} (${folderMediaLabel(media)})` : name;
    }

    function updateCountNote(data) {
      const note = document.getElementById('count-note');
      if (!note) return;
      const shown = (data && data.scoped && sidebarData && sidebarData.folder_counts) || {};
      const real = (data && data.folder_counts) || {};
      const lines = currentFolders.filter(f => (shown[f] || 0) > (real[f] || 0))
        .map(f => t('count_note', { f: folderDisplayText(f), n: fmt(real[f] || 0) }));
      note.textContent = lines.join(' ');
      note.hidden = !lines.length;
    }

    function scopedSidebar(data) {
      const prev = sidebarData && sidebarData.q === PARAMS.get('q') ? sidebarData : null;
      const counts = { ...data.folder_counts, ...(prev ? prev.folder_counts : {}) };
      const folders = prev ? prev.all_folders.slice() : [];
      for (const f of [...(data.all_folders || []), ...currentFolders]) if (!folders.includes(f)) folders.push(f);
      return { ...data, folder_counts: counts, all_folders: folders, q: PARAMS.get('q'),
               global_total: prev ? prev.global_total : null };
    }
    let countingGen = -1;
    let countsGen = -1;
    function knownEmpty(f) {
      return outsideMedia.has(f) || (countsGen === searchGen && !!sidebarData && !((sidebarData.folder_counts || {})[f] > 0));
    }
    let countingShownGen = -1;
    function countingRow() {
      return countingGen === searchGen && countingShownGen === searchGen
        ? `<li class="sidebar-more" id="sidebar-counting">${esc(t('counting_others'))}</li>` : '';
    }
    async function fillOtherCounts(scoped, gen) {
      const p = searchParams();
      p.delete('folder');
      countingGen = gen;
      document.getElementById('sidebar-counting')?.remove();
      setTimeout(() => {
        if (countingGen !== gen || gen !== searchGen) return;
        countingShownGen = gen;
        document.getElementById('sidebar-counting')?.remove();
        document.getElementById('folder-list-dynamic')?.insertAdjacentHTML('beforeend', countingRow());
      }, 400);
      serverSearchInFlight++;
      try {
        const opts = { signal: currentSearchController.signal };
        let all = await fetch(apiSearchUrl(`${p.toString()}&limit=0&offset=0`).replace('/api/search?', '/api/search/counts?'), opts)
                          .then(r => r.json());
        if (gen === searchGen && all.fallback) {
          all = await fetch(apiSearchUrl(`${p.toString()}&limit=0&offset=0`), opts).then(r => r.json());
        }
        if (gen !== searchGen || all.aborted || !all.all_folders) return;
        countingGen = -1;
        countsGen = gen;
        const drawn = sidebarData && sidebarData.q === PARAMS.get('q') ? sidebarData.folder_counts : scoped.folder_counts;
        const counts = { ...all.folder_counts, ...drawn };
        const folders = all.all_folders.slice();
        for (const f of [...(scoped.all_folders || []), ...currentFolders]) if (!folders.includes(f)) folders.push(f);
        renderSidebar({ ...all, folder_counts: counts, all_folders: folders, q: PARAMS.get('q') }, true);
      } catch (e) {
      } finally {
        serverSearchInFlight = Math.max(0, serverSearchInFlight - 1);
        if (countingGen === gen) countingGen = -1;
        if (gen === searchGen) document.getElementById('sidebar-counting')?.remove();
      }
    }

    let searchEtaTimer = null;
    let searchWorkerTimer = null;
    let searchEtaGeneration = 0;
    function startSearchEta(qs, gen, current) {
      stopSearchEta();
      const epoch = searchEtaGeneration;
      const el = document.getElementById('search-eta');
      const live = current || (() => searchGen);
      const poll = async () => {
        if (gen !== live() || epoch !== searchEtaGeneration) return;
        clearTimeout(searchWorkerTimer);
        searchWorkerTimer = null;
        try {
          const p = await fetch(`/api/search/progress?${qs}&seed=${searchSeed}&client=${encodeURIComponent(clientToken)}`).then(r => r.json());
          if (gen !== live() || epoch !== searchEtaGeneration) return;
          if (p.running) {
            // No time to tell: the share of rows read, then that they are put in order
            el.textContent = p.remaining == null && p.rows > 0 ? `${Math.min(99, Math.floor(p.read * 100 / p.rows))}%`
              : p.remaining == null && p.sorting ? t('search_sorting') : fmtEta(p.remaining, 'search');
            const active = document.getElementById('search-workers-active');
            const key = p.delay > 0 ? 'search_workers_active' : 'search_workers_active_now';
            if (active) active.textContent = p.workers > 1 ? t(key, { n: fmt(p.workers) }) : '';
          }
        } catch (e) {}
        if (gen === live() && epoch === searchEtaGeneration) searchEtaTimer = setTimeout(poll, 1000);
      };
      searchEtaTimer = setTimeout(poll, 3000);
      const pollWorkers = async () => {
        if (gen !== live() || epoch !== searchEtaGeneration) return;
        try {
          const p = await fetch(`/api/search/progress?${qs}&seed=${searchSeed}&client=${encodeURIComponent(clientToken)}&status=1`).then(r => r.json());
          if (gen !== live() || epoch !== searchEtaGeneration) return;
          // The 3 s are the search's own, by the server's clock: a reload or a return joins the search it ran
          // (core.js searchSeed), whose share then shows at once. It showed nothing for 3 s, after 18% before the
          // reload
          if (p.running && p.elapsed >= 3 && searchWorkerTimer !== null) { clearTimeout(searchEtaTimer); poll(); return; }
          const active = document.getElementById('search-workers-active');
          const key = p.delay > 0 ? 'search_workers_active' : 'search_workers_active_now';
          if (active) active.textContent = p.running && p.workers > 1
            ? t(key, { n: fmt(p.workers) }) : '';
        } catch (e) {}
        if (gen === live() && epoch === searchEtaGeneration && searchWorkerTimer !== null) searchWorkerTimer = setTimeout(pollWorkers, 1000);
      };
      searchWorkerTimer = setTimeout(pollWorkers, 500);
    }
    function stopSearchEta() {
      searchEtaGeneration++;
      clearTimeout(searchEtaTimer);
      clearTimeout(searchWorkerTimer);
      searchEtaTimer = null;
      searchWorkerTimer = null;
      const el = document.getElementById('search-eta');
      if (el) el.textContent = '';
      const active = document.getElementById('search-workers-active');
      if (active) active.textContent = '';
    }

    const HISTORY_MAX = 20;
    function normalizeQuery(q) {
      const chunks = [];
      let current = '', quoted = false;
      for (const char of q) {
        if ('"“”'.includes(char)) quoted = !quoted;
        if (/[\u0009-\u000d\u001c-\u0020\u0085\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]/u.test(char) && !quoted) {
          if (current) chunks.push(current);
          current = '';
        } else current += char;
      }
      if (current) chunks.push(current);
      const minusRun = (chunk, follows) => {
        let run = 0;
        while (run < chunk.length && '-－ーｰ'.includes(chunk[run])) run++;
        if (run === 0 || (run === 1 && '-－'.includes(chunk[0])) || (run === chunk.length && !follows)) return chunk;
        return ([...chunk.slice(0, run)].every(c => c === '-') ? '-' : '－') + chunk.slice(run);
      };
      for (let at = 0; at < chunks.length; at++) chunks[at] = minusRun(chunks[at], at + 1 < chunks.length);
      const out = [];
      for (let at = 0; at < chunks.length; at++) {
        if (['-', '－'].includes(chunks[at]) && at + 1 < chunks.length) {
          out.push(minusRun(chunks[at] + chunks[at + 1], at + 2 < chunks.length));
          at++;
        } else out.push(chunks[at]);
      }
      let quotedPart = false;
      return out.join(' ').split(/(["“”])/u).map(part => {
        if ('"“”'.includes(part) && part) { quotedPart = !quotedPart; return part; }
        return quotedPart ? part : part.replace(/(?<=[^\s=＝])[ \t　]*([=＝])[ \t　]*(?=[^\s=＝])/gu, '$1');
      }).join('');
    }

    function onlyExcludes(q) {
      const words = [];
      let current = '', quoted = false;
      for (const char of normalizeQuery(q)) {
        if ('"“”'.includes(char)) quoted = !quoted;
        if (char === ' ' && !quoted) { if (current) words.push(current); current = ''; }
        else current += char;
      }
      if (current) words.push(current);
      return words.length > 0 && words.every(w => w.length > 1 && '-－'.includes(w[0]) && w.slice(1).replace(/["“”]/gu, ''));
    }

    function saveToHistory(q) {
      q = normalizeQuery(q);
      let history;
      try { history = JSON.parse(store.get('searchHistory', '[]')); } catch (e) { history = []; }
      if (!Array.isArray(history)) history = [];
      history = history.filter(item => item !== q);
      history.unshift(q);
      store.set('searchHistory', JSON.stringify(history.slice(0, HISTORY_MAX)));
    }

    const STACKED = window.matchMedia('(max-width: 720px)');
    function folderHintKey() {
      return (multiPick ? 'folder_hint' : 'folder_hint_one') + (STACKED.matches ? '_above' : '');
    }
    function refreshFolderHints() {
      document.querySelectorAll('.folder-hint').forEach(p => { p.textContent = t(folderHintKey()); });
    }
    STACKED.addEventListener('change', refreshFolderHints);
    function readingHint() {
      const link = q => {
        const p = new URLSearchParams();
        currentFolders.forEach(f => p.append('folder', f));
        p.set('q', q);
        return `<a href="/?${p.toString()}" draggable="false">${esc(q)}</a>`;
      };
      const line = esc(t('reading_hint')).replace('{myou}', link('明＝みょう')).replace('{iru}', link('入る＝いる'));
      return `<p class="reading-hint">${line}</p>
        <p class="reading-hint">${esc(t('ruby_only_hint'))}</p>`;
    }

    function showSearchHistory(inPage) {
      let history;
      try { history = JSON.parse(store.get('searchHistory', '[]')); } catch (e) { history = []; }
      if (!Array.isArray(history)) history = [];
      const panel = document.getElementById('history-state');
      renderFilterNote();
      if (history.length > 0) {
        const keep = new URLSearchParams();
        currentFolders.forEach(f => keep.append('folder', f));
        const chips = history.slice(0, HISTORY_MAX).map((q, i) => {
          const p = new URLSearchParams(keep); p.set('q', q);
          return `<span class="history-chip"><button type="button" data-i="${i}" aria-label="${esc(t('remove_recent', { q }))}">✕</button><a href="/?${p.toString()}" draggable="false">${esc(q)}</a></span>`;
        }).join('');
        panel.innerHTML = `<div class="history-label">${esc(t('recent'))}</div><div class="history-chips">${chips}</div>
          <p class="folder-hint">${esc(t(folderHintKey()))}</p>${readingHint()}`;
        panel.querySelectorAll('.history-chip button').forEach(b => b.addEventListener('click', e => {
          e.preventDefault();
          const q = history[Number(b.dataset.i)];
          let now;
          try { now = JSON.parse(store.get('searchHistory', '[]')); } catch (_) { now = []; }
          now = (Array.isArray(now) ? now : []).slice(0, HISTORY_MAX);
          store.set('searchHistory', JSON.stringify(now.filter(item => item !== q)));
          showSearchHistory(true);
        }));
      } else {
        panel.innerHTML = `<p class="folder-hint">${esc(t(folderHintKey()))}</p>${readingHint()}`;
      }
      panel.style.display = 'block';
      if (inPage && sidebarData) { renderSidebar(sidebarData, true); return; }

      const historySignal = currentSearchController ? currentSearchController.signal : undefined;
      fetch(apiSearchUrl(`q=&media=${encodeURIComponent(MEDIA)}&limit=0`), historySignal ? { signal: historySignal } : {})
        .then(r => r.json())
        .then(async data => {
          await NAME_READY;
          if (!data || data.aborted) return;
          const mediaFolders = new Set(data.all_folders || []);
          outsideMedia = new Set([...currentFolders, ...pinnedFolders].filter(f => !mediaFolders.has(f)));
          if (!inPage && choiceOutsideMedia()) { applyFolders([], true); return; }
          renderSidebar(data);
          if (!data.global_total && !(data.all_folders || []).length) showEmptyLibrary();
        })
        .catch(() => {});
    }

    function renderFilterNote() {
      const note = document.getElementById('filter-note');
      if (!note) return;
      const pinnedOnly = multiPick ? pinnedFolders.filter(f => !currentFolders.includes(f)) : [];
      if ((currentFolders.length || pinnedOnly.length) && (multiPick || currentFolders.length > 1)) {
        const shown = [...pinnedFolders.filter(f => currentFolders.includes(f) || pinnedOnly.includes(f)),
                       ...currentFolders.filter(f => !pinnedFolders.includes(f))];
        note.innerHTML = `<span class="filter-label">${esc(t('filtering'))}</span>` + shown.map(f => {
          const { media, name } = splitFolderKey(f);
          const label = folderDisplayText(f);
          return `
          <span class="filter-chip${currentFolders.includes(f) ? '' : ' dim'}"><span class="filter-chip-name">${esc(name)}</span>${folderTagHtml(media)}<button type="button" data-folder="${esc(f)}" title="${esc(t('remove_filter', { f: label }))}" aria-label="${esc(t('remove_filter', { f: label }))}">✕</button></span>`;
        }).join('');
        note.querySelectorAll('button[data-folder]').forEach(b => b.addEventListener('click', e => {
          const f = b.dataset.folder;
          unpinFolder(f);
          if (currentFolders.includes(f)) { setFolder(f, e); return; }
          e.preventDefault();
          if (sidebarData) renderSidebar(sidebarData, true);
          renderFilterNote();
        }));
        note.hidden = false;
      } else {
        note.hidden = true;
      }
    }

    function showMediaOff() {
      for (const id of ['empty-library', 'media-empty']) {
        const panel = document.getElementById(id);
        if (!panel) continue;
        panel.querySelector('h2').dataset.i18n = 'off_title';
        panel.querySelector('p').dataset.i18n = 'off_body';
        const btn = panel.querySelector('a.btn');
        btn.dataset.i18n = 'off_btn';
        btn.href = '/?tab=settings';
        panel.querySelectorAll('[data-i18n]').forEach(el => el.textContent = t(el.dataset.i18n));
      }
    }

    function showEmptyLibrary() {
      const empty = document.getElementById('empty-library');
      if (empty) empty.hidden = false;
      document.getElementById('history-state').style.display = 'none';
    }

    const SIDEBAR_PAGE = 500;
    let sidebarData = null, sidebarMatches = [], sidebarShown = 0, sidebarPinned = 0;
    let folderAuthors = {}, folderAuthorsState = 'none';
    function sidebarRows(from, to) {
      let html = '';
      sidebarMatches.slice(from, to).forEach((f, k) => {
        if (from + k === sidebarPinned && sidebarPinned) html += '<li class="side-divider" aria-hidden="true"></li>';
        html += sidebarRow(f);
      });
      return html;
    }

    function sidebarRow(f) {
      const data = sidebarData;
      const isSelected = currentFolders.includes(f) ? 'selected' : '';
      const count = data.folder_counts && data.folder_counts[f] !== undefined ? data.folder_counts[f] : 0;
      const hasCount = data.global_total != null
        || (data.folder_counts && data.folder_counts[f] !== undefined)
        || currentFolders.includes(f)
        || pinnedFolders.includes(f);
      const { media, name } = splitFolderKey(f);
      return `
          <li>
            <a role="button" tabindex="0" data-folder="${esc(f)}" class="folder-link ${isSelected}" draggable="false">
              <span class="folder-label">
                <span class="folder-name">${markName(name, document.getElementById('folder-filter')?.value)}</span>
                ${folderTagHtml(media)}
              </span>
              ${PARAMS.get('q') && hasCount ? `<span class="count-badge">${fmt(count)}</span>` : ''}
            </a>
          </li>`;
    }

    function renderSidebar(data, inPage) {
      sidebarData = data;
      if (inPage && sidebarShown) {
        if (sidebarSignature(data) === sidebarDrawn) { markSelected(); requestAnimationFrame(revealChosen); return; }
        const sidebar = document.querySelector('.sidebar');
        const top = sidebar ? sidebar.scrollTop : 0;
        drawSidebar();
        if (sidebar) sidebar.scrollTop = top;
        requestAnimationFrame(revealChosen);
        return;
      }
      sidebarShown = SIDEBAR_PAGE;
      drawSidebar();
      // Before the list is first drawn, not after: on a timer, a frame showed the list's top, then jumped to the
      // chosen title.
      requestAnimationFrame(revealChosen);
    }

    function revealChosen() {
      if (multiPick || currentFolders.length !== 1 || !sidebarData) return;
      const f = currentFolders[0];
      const idx = sidebarMatches.indexOf(f);
      if (idx < 0) return;
      if (idx >= sidebarShown) { sidebarShown = idx + 1; drawSidebar(); }
      const side = document.querySelector('.sidebar');
      const row = [...document.querySelectorAll('#folder-list-dynamic .folder-link[data-folder]')].find(a => a.dataset.folder === f);
      if (!side || !row) return;
      const box = side.getBoundingClientRect(), r = row.getBoundingClientRect();
      const top = side.querySelector('.side-controls')?.getBoundingClientRect().bottom ?? box.top;
      if (r.top < top || r.bottom > box.bottom) side.scrollTop += r.top - top - (box.bottom - top - r.height) / 2;
    }

    let sidebarDrawn = null;
    function sidebarSignature(data) {
      return JSON.stringify([data.all_folders || [], data.folder_counts || {}, data.global_total || 0,
                             [...pinnedFolders].sort(), [...currentFolders].sort()]);
    }

    function markSelected() {
      updatePhoneTitles();
      document.querySelectorAll('#folder-list-dynamic .folder-link[data-folder]').forEach(a => {
        const f = a.dataset.folder;
        a.classList.toggle('selected', f ? currentFolders.includes(f) : !currentFolders.length);
      });
    }

    // Spaces and the name dot never count in a title filter: 夏目漱石 finds 夏目 漱石, マルコポーロ マルコ・ポーロ
    function foldTitleFilter(text) {
      return (text || '').normalize('NFKC').replace(/[ァ-ヶ]/g,
        c => String.fromCharCode(c.charCodeAt(0) - 0x60)).toLowerCase().replace(/[\s・]/g, '');
    }
    // A space typed separates words, each found in any of the texts, in any order (utils.title_filter_words)
    function titleFilterWords(needle) {
      return (needle || '').split(/\s+/).map(foldTitleFilter).filter(Boolean);
    }
    function titleFilterMatch(words, ...texts) {
      const hay = texts.filter(Boolean).map(foldTitleFilter);
      return words.every(w => hay.some(h => h.includes(w)));
    }

    function markTitle(text, needle) {
      text = text || '';
      const words = titleFilterWords(needle);
      if (!words.length) return esc(text);
      const chars = text.match(/[\s\S][ﾞﾟ\p{M}]*/gu) || [];
      const from = [];
      let folded = '';
      chars.forEach((c, i) => {
        const f = foldTitleFilter(c);
        folded += f;
        for (let k = 0; k < f.length; k++) from.push(i);
      });
      const marked = new Array(chars.length).fill(false);
      // Each word wherever it is found; a space or ・ inside a found word is marked with it
      for (const want of words) {
        for (let at = folded.indexOf(want); at >= 0; at = folded.indexOf(want, at + want.length)) {
          for (let k = from[at]; k <= from[at + want.length - 1]; k++) marked[k] = true;
        }
      }
      let html = '', open = false;
      chars.forEach((c, i) => {
        if (marked[i] !== open) { html += open ? '</mark>' : '<mark>'; open = marked[i]; }
        html += esc(c);
      });
      return open ? html + '</mark>' : html;
    }

    // A name with its readings drawn (nameParts) and the filter's words marked as markTitle marks them.
    // A word is found as shown or by its reading, as a search finds a word under its furigana; one found
    // by its reading is marked whole, under the reading
    function markName(text, needle) {
      const parts = nameParts(text);
      if (!parts.some(p => p.base)) return markTitle(text, needle);
      const words = titleFilterWords(needle);
      const chars = [];
      parts.forEach((p, n) => (p.base || p.text).match(/[\s\S][ﾞﾟ\p{M}]*/gu).forEach(c => chars.push({ c, n })));
      const marked = new Array(chars.length).fill(false);
      // Shown: every letter as the page shows it. Read: a word's reading in its place, each kana standing for the whole word
      let shown = '', read = '';
      const shownFrom = [], readFrom = [];
      chars.forEach((ch, i) => {
        const f = foldTitleFilter(ch.c);
        shown += f;
        for (let k = 0; k < f.length; k++) shownFrom.push([i]);
        if (!parts[ch.n].base) {
          read += f;
          for (let k = 0; k < f.length; k++) readFrom.push([i]);
        } else if (i === 0 || chars[i - 1].n !== ch.n) {
          const whole = chars.map((x, j) => x.n === ch.n ? j : -1).filter(j => j >= 0);
          const r = foldTitleFilter(parts[ch.n].reading);
          read += r;
          for (let k = 0; k < r.length; k++) readFrom.push(whole);
        }
      });
      for (const want of words) {
        for (const [folded, from] of [[shown, shownFrom], [read, readFrom]]) {
          // A space or ・ inside a found word is marked with it
          for (let at = folded.indexOf(want); at >= 0; at = folded.indexOf(want, at + want.length)) {
            for (let i = Math.min(...from[at]); i <= Math.max(...from[at + want.length - 1]); i++) marked[i] = true;
          }
        }
      }
      let html = '';
      parts.forEach((p, n) => {
        let inner = '', open = false;
        chars.forEach((ch, i) => {
          if (ch.n !== n) return;
          if (marked[i] !== open) { inner += open ? '</mark>' : '<mark>'; open = marked[i]; }
          inner += esc(ch.c);
        });
        if (open) inner += '</mark>';
        html += p.base ? nameRubyHtml(inner, p.reading) : inner;
      });
      return html;
    }

    function drawSidebar() {
      const list = document.getElementById('folder-list-dynamic');
      if (!list || !sidebarData) return;
      sidebarDrawn = sidebarSignature(sidebarData);
      const input = document.getElementById('folder-filter');
      const words = titleFilterWords(input ? input.value : '');
      const listed = sidebarData.all_folders || [];
      const unlisted = currentFolders.filter(f => !listed.includes(f) && !pinnedFolders.includes(f));
      const top = [...listed.filter(f => pinnedFolders.includes(f)),
                   ...pinnedFolders.filter(f => !listed.includes(f)),
                   ...(multiPick ? unlisted : [])];
      const rest = [...listed.filter(f => !pinnedFolders.includes(f)), ...(multiPick ? [] : unlisted)];
      // An audiobook too; a name two media share has each one's author under its own key
      const match = key => {
        if (!words.length) return true;
        const { media, name: f } = splitFolderKey(key);
        return titleFilterMatch(words, ...nameFilterTexts(f), media && folderMediaLabel(media), folderAuthors[key] ?? folderAuthors[f]);
      };
      sidebarPinned = top.filter(match).length;
      sidebarMatches = [...top.filter(match), ...rest.filter(match)];
      let html = `
        <li>
          <a role="button" tabindex="0" data-folder="" class="folder-link ${!currentFolders.length ? 'selected' : ''}" id="folder-all" draggable="false">
            <span>${esc(t('all'))}</span>
            ${!PARAMS.get('q') || sidebarData.global_total == null ? '' : `<span class="count-badge">${fmt(sidebarData.global_total)}</span>`}
          </a>
        </li>`;
      html += sidebarRows(0, sidebarShown);
      list.innerHTML = html + sidebarMoreRow() + countingRow();
      updatePhoneTitles();
    }

    function sidebarMoreRow() {
      const left = sidebarMatches.length - sidebarShown;
      return left > 0 ? `<li class="sidebar-more" id="sidebar-more">${esc(t('sidebar_more', { n: fmt(left) }))}</li>` : '';
    }

    function moreSidebar() {
      const more = document.getElementById('sidebar-more');
      if (!more || !sidebarData) return;
      const from = sidebarShown;
      sidebarShown += SIDEBAR_PAGE;
      more.insertAdjacentHTML('beforebegin', sidebarRows(from, sidebarShown));
      more.outerHTML = sidebarMoreRow() || '<li hidden></li>';
    }

    async function loadFolderAuthors() {
      if (folderAuthorsState !== 'none') return;
      folderAuthorsState = 'loading';
      try {
        const data = await fetch('/api/folder-authors').then(r => r.json());
        folderAuthors = data.authors || {};
        folderAuthorsState = data.ready ? 'loaded' : 'none';
      } catch (e) {
        folderAuthorsState = 'none';
        return;
      }
      if (Object.keys(folderAuthors).length) filterFolders();
    }

    function filterFolders() {
      sidebarShown = SIDEBAR_PAGE;
      drawSidebar();
      if (document.getElementById('folder-filter')?.value.trim()) loadFolderAuthors();
    }

    function setMediaMode(next) {
      store.set('media', next);
      const url = new URL(window.location);
      url.searchParams.set('media', next);
      if (next !== 'all') {
        const folders = url.searchParams.getAll('folder');
        if (folders.length) {
          url.searchParams.delete('folder');
          for (const f of folders) {
            const { media, name } = splitFolderKey(f);
            url.searchParams.append('folder', media === next ? name : f);
          }
        }
      }
      window.location.href = url.toString();
    }

    function setFolder(folder, event) {
      if (event && event.preventDefault) event.preventDefault();
      if (!multiPick) closeTitleSheet();
      if (!folder) applyFolders([]);
      else if (currentFolders.includes(folder)) applyFolders(currentFolders.filter(f => f !== folder));
      else applyFolders(multiPick ? [...currentFolders, folder] : [folder]);
    }

    function applyFolders(next, replace) {
      const withHits = list => list.filter(f => !knownEmpty(f)).sort().join('\n');
      const q = PARAMS.get('q');
      const unchanged = q && currentFolders.length && next.length && withHits(currentFolders) === withHits(next);
      const empty = q && next.length && next.every(knownEmpty);
      currentFolders = next;
      pinFolders(next);
      const url = new URL(window.location);
      url.searchParams.delete('view');
      url.searchParams.delete('folder');
      next.forEach(f => url.searchParams.append('folder', f));
      history[replace ? 'replaceState' : 'pushState'](null, '', url);
      store.set('aobana_last_search', window.location.pathname + window.location.search);
      syncHiddenFolders();
      markSelected();
      renderFilterNote();
      if (!unchanged && !empty) { initFetch(true); return; }
      if (empty) {
        if (currentSearchController) currentSearchController.abort();
        stopSearchEta();
        document.getElementById('main-loading').style.display = 'none';
        cancelServerSearch(0);
        const hadAllCounts = countsGen === searchGen;
        searchGen++;
        if (hadAllCounts) countsGen = searchGen;
        allResults = [];
        hasMoreResults = false;
        setEmptyStateForFolders(next);
        renderBatches();
      }
      renderSidebar(sidebarData, true);
    }

    function syncHiddenFolders() {
      const box = document.getElementById('hidden-folders');
      if (!box) return;
      box.innerHTML = currentFolders.map(f => `<input type="hidden" name="folder" value="${esc(f)}">`).join('');
    }

    window.addEventListener('popstate', () => { if (TAB === 'search' && !isReadingModeOpen()) location.reload(); });

    if (window.visualViewport && matchMedia('(pointer: coarse)').matches) {
      const TYPED = 'input[type=text], input[type=search], input:not([type]), textarea';
      const keyboardOpen = () => {
        const open = !!document.activeElement?.matches?.(TYPED) && visualViewport.height < window.innerHeight * 0.8;
        document.documentElement.classList.toggle('kb-open', open);
        return open;
      };
      visualViewport.addEventListener('resize', keyboardOpen);
      document.addEventListener('focusin', e => {
        const box = e.target;
        if (!box.matches?.(TYPED)) return;
        const fit = () => {
          if (document.activeElement !== box || !keyboardOpen()) return;
          const above = visualViewport.offsetTop + visualViewport.height - 8;
          const over = box.getBoundingClientRect().bottom - above;
          if (over > 0) window.scrollTo({ top: window.scrollY + over, behavior: 'smooth' });
        };
        visualViewport.addEventListener('resize', fit, { once: true });
        setTimeout(fit, 400);
      });
      document.addEventListener('focusout', () => setTimeout(keyboardOpen, 600));
    }

    function pinSearchBox() {
      const form = document.querySelector('form.search-bar');
      const box = form && form.querySelector('.search-input-wrap');
      const column = document.querySelector('[data-tab-panel="search"] .main-content');
      if (!box || !column) return;
      const spacer = document.createElement('div');
      spacer.className = 'search-pin-spacer';
      form.before(spacer);
      const phone = matchMedia('(max-width: 720px)');
      const side = document.querySelector('[data-tab-panel="search"] .sidebar');
      const results = document.getElementById('results');
      const pieces = () => [...form.querySelectorAll(':scope > .search-input-wrap, .search-options > :not(input[type=hidden])')];
      let lastY = window.scrollY;
      // Until the reader first touches, scrolls the wheel, clicks or presses a key, a scroll is the page putting
      // itself back (a reload, Back: cards.js#holdCardAt), not the reader's: the row neither shows nor hides on it,
      // and comes in hidden. A card put back a few pixels higher read as a scroll up, the row shown under the bar
      let readerMoved = false;
      const moved = () => {
        readerMoved = true;
        ['wheel', 'touchstart', 'pointerdown', 'keydown'].forEach(ev => window.removeEventListener(ev, moved, true));
      };
      ['wheel', 'touchstart', 'pointerdown', 'keydown'].forEach(ev => window.addEventListener(ev, moved, { capture: true, passive: true }));
      let fullH = form.offsetHeight;
      let baseMB = parseFloat(getComputedStyle(form).marginBottom) || 0;
      const update = () => {
        const barRect = document.querySelector('.topbar').getBoundingClientRect();
        const barBottom = barRect.bottom;
        const gap = side && getComputedStyle(side).position === 'sticky' ? parseFloat(getComputedStyle(side).top) - barRect.height : 8;
        const pinned = form.classList.contains('pinned');
        if (!pinned) {
          fullH = form.offsetHeight;
          baseMB = parseFloat(getComputedStyle(form).marginBottom) || 0;
        }
        const home = pinned
          ? { top: spacer.getBoundingClientRect().top, bottom: spacer.getBoundingClientRect().top + fullH }
          : form.getBoundingClientRect();
        const hasResults = !!(results && results.firstElementChild);
        const away = form.classList.contains('pin-away');
        const down = window.scrollY - lastY > 4;
        const sticky = home.bottom - box.offsetHeight >= barBottom + Math.max(0, gap);
        const under = !phone.matches ? !sticky
          : pinned && !away && !down ? !sticky : home.bottom <= barBottom;
        const pin = hasResults && under;
        form.classList.toggle('row-stick', hasResults);
        form.classList.toggle('row-stuck', hasResults && !pin && home.top < barBottom + Math.max(0, gap) - 0.5);
        form.style.setProperty('--stick-top', barRect.height + 'px');
        form.style.setProperty('--stick-gap', Math.max(0, gap) + 'px');
        if (pin && !pinned) {
          if (phone.matches && (window.scrollY >= lastY || !readerMoved)) {
            form.style.transition = 'none';
            form.classList.add('pin-away');
            requestAnimationFrame(() => requestAnimationFrame(() => { form.style.transition = ''; }));
          }
        }
        form.classList.toggle('pinned', pin);
        if (pin) {
          const col = column.getBoundingClientRect();
          const padTop = Math.max(0, gap);
          form.style.paddingTop = padTop + 'px';
          form.style.marginTop = -padTop + 'px';
          const s = side && side.getBoundingClientRect();
          const from = s && s.width && s.right <= col.left ? s.right : 0;
          form.style.setProperty('--strip-l', (col.left - from) + 'px');
          form.style.setProperty('--strip-r', (document.documentElement.clientWidth - col.right) + 'px');
          const all = pieces();
          all.forEach(el => el.classList.remove('pin-off'));
          const rowTop = box.getBoundingClientRect().top;
          const off = all.map(el => el.getBoundingClientRect().top > rowTop + 4);
          all.forEach((el, i) => el.classList.toggle('pin-off', off[i]));
          form.style.marginBottom = (baseMB + fullH - form.offsetHeight + padTop) + 'px';
        } else {
          form.style.paddingTop = form.style.marginTop = form.style.marginBottom = '';
          pieces().forEach(el => el.classList.remove('pin-off'));
        }
        const y = window.scrollY;
        const typing = window.visualViewport && visualViewport.height < window.innerHeight * 0.8;
        if (!pin || !phone.matches || typing) {
          form.classList.remove('pin-away');
          lastY = y;
        } else if (!readerMoved) {
          lastY = y;
        } else if (Math.abs(y - lastY) > 4) {
          form.classList.toggle('pin-away', y > lastY);
          lastY = y;
        }
      };
      const arrange = () => {
        const chips = pieces().slice(1);
        chips.forEach(el => {
          el.style.order = el.style.marginBlock = '';
          el.style.removeProperty('--row1-dy');
          el.classList.remove('pin-off', 'row1');
        });
        box.classList.remove('row1');
        const stick = form.classList.contains('row-stick');
        form.classList.remove('row-stick');
        const rowTop = box.getBoundingClientRect().top;
        const beside = chips.filter(el => el.getBoundingClientRect().top <= rowTop + 4);
        if (phone.matches) beside.forEach((el, i) => { el.style.order = String(-(i + 1)); });
        [box, ...beside].forEach(el => el.classList.add('row1'));
        const b = box.getBoundingClientRect();
        beside.forEach(el => {
          const d = Math.max(0, (b.height - el.offsetHeight) / 2) + 'px';
          el.style.marginBlock = d;
          el.style.setProperty('--row1-dy', d);
        });
        const s = side && side.getBoundingClientRect();
        const from = !phone.matches && s && s.width && s.right <= b.left ? s.right : 0;
        form.style.setProperty('--strip-bl', (b.left - from) + 'px');
        form.style.setProperty('--strip-br', (document.documentElement.clientWidth - b.right) + 'px');
        form.classList.toggle('row-stick', stick);
      };
      window.addEventListener('scroll', update, { passive: true });
      window.addEventListener('resize', () => { update(); arrange(); update(); });
      let colWidth = column.clientWidth, pageWidth = document.documentElement.clientWidth;
      if (window.ResizeObserver) {
        const watch = new ResizeObserver(() => {
          const page = document.documentElement.clientWidth;
          if (column.clientWidth === colWidth && page === pageWidth) return;
          colWidth = column.clientWidth; pageWidth = page;
          update(); arrange(); update();
        });
        watch.observe(column); watch.observe(document.documentElement);
      }
      if (results) new MutationObserver(update).observe(results, { childList: true });
      arrange();
      update();
      if (document.fonts) document.fonts.ready.then(() => { arrange(); update(); });
      if (side) side.addEventListener('scroll', () => side.classList.toggle('scrolled', side.scrollTop > 0), { passive: true });
    }

    let sheetMoving = 0;
    function moveTitleSheet(open) {
      const root = document.documentElement;
      root.classList.add('sheet-moving');
      root.classList.toggle('sheet-open', open);
      clearTimeout(sheetMoving);
      sheetMoving = setTimeout(() => root.classList.remove('sheet-moving'), 260);
    }
    function openTitleSheet() {
      moveTitleSheet(true);
      setTimeout(revealChosen, 0);
    }
    function closeTitleSheet() {
      moveTitleSheet(false);
    }
    function updatePhoneTitles() {
      const el = document.getElementById('phone-titles-label');
      if (!el) return;
      const n = currentFolders.length;
      const counts = (sidebarData && sidebarData.folder_counts) || {};
      const known = currentFolders.every(f => counts[f] != null);
      const count = !n ? (sidebarData ? sidebarData.global_total : null)
        : known ? currentFolders.reduce((a, f) => a + counts[f], 0) : null;
      if (n > 1) {
        el.textContent = t('phone_titles_n', { n: fmt(n) });
      } else if (n) {
        const { media, name } = splitFolderKey(currentFolders[0]);
        el.innerHTML = `<span class="phone-title-name">${nameHtml(name)}</span>${folderTagHtml(media)}`;
      } else {
        el.textContent = t('all');
      }
      const badge = el.nextElementSibling;
      badge.hidden = !PARAMS.get('q') || count == null;
      badge.textContent = count == null ? '' : fmt(count);
    }

    function showAudioOnly(on) {
      // The ♪ is there while a media with audio is on
      document.documentElement.classList.toggle('no-heard', !MEDIA_ON.audio);
      document.querySelectorAll('.audio-only-btn').forEach(b => { b.classList.toggle('on', on); b.setAttribute('aria-pressed', String(on)); });
    }
    async function toggleAudioOnly() {
      const on = !document.querySelector('.audio-only-btn')?.classList.contains('on');
      const res = await apiPost('/api/library', { search_audio_only: on }).catch(() => ({}));
      if (res.error || res.ok === false) return;
      showAudioOnly(on);
      if (PARAMS.get('q')) location.reload();
    }

    function toggleFurigana() {
      const off = document.documentElement.classList.toggle('no-furigana');
      store.set('furigana', off ? 'off' : 'on');
      document.querySelectorAll('.furi-btn').forEach(b => b.classList.toggle('off', off));
    }

    function fitSidebar() {
      const s = document.querySelector('.sidebar');
      if (!s) return;
      const cs = getComputedStyle(s);
      if (cs.position !== 'sticky') { s.style.height = s.style.maxHeight = ''; return; }
      const stickyTop = parseFloat(cs.top) || 16;
      const gap = parseFloat(getComputedStyle(document.body).paddingBottom) || 16;
      const topRect = s.getBoundingClientRect().top;
      const h = Math.max(200, window.innerHeight - Math.max(topRect, stickyTop) - gap);
      s.style.transition = 'none';
      s.style.height = s.style.maxHeight = Math.round(h) + 'px';
      requestAnimationFrame(() => { s.style.transition = ''; });
    }
    let fitQueued = false;
    const queueFit = () => { if (!fitQueued) { fitQueued = true; requestAnimationFrame(() => { fitQueued = false; fitSidebar(); }); } };
    window.addEventListener('scroll', queueFit, { passive: true });
    window.addEventListener('resize', queueFit);
    window.addEventListener('load', fitSidebar);
    document.addEventListener('DOMContentLoaded', fitSidebar);
    let pageW = -1;
    function updateTopbarH() {
      const bar = document.querySelector('.topbar');
      if (!bar) return;
      const slot = bar.classList.contains('has-path') ? document.getElementById('topbar-path') : null;
      document.documentElement.style.setProperty('--bar-h', bar.getBoundingClientRect().height + 'px');
      document.documentElement.style.setProperty('--topbar-h', bar.offsetHeight + (slot ? slot.offsetHeight : 0) + 'px');
      const w = document.documentElement.clientWidth;
      if (w === pageW) return false;
      pageW = w;
      document.documentElement.style.setProperty('--page-w', w + 'px');
      fitDockedRow();
      if (slot) document.documentElement.style.setProperty('--topbar-h', bar.offsetHeight + slot.offsetHeight + 'px');
      return true;
    }
    document.addEventListener('DOMContentLoaded', () => {
      const bar = document.querySelector('.topbar');
      if (!bar) return;
      const ro = new ResizeObserver(() => { updateTopbarH(); queueFit(); });
      ro.observe(bar);
      ro.observe(document.documentElement);
      const slot = document.getElementById('topbar-path');
      if (slot) ro.observe(slot);
      updateTopbarH();
    });

    let lastScrollIntent = -Infinity;
    for (const ev of ['wheel', 'touchmove', 'keydown', 'pointerdown']) {
      window.addEventListener(ev, () => { lastScrollIntent = performance.now(); }, { passive: true, capture: true });
    }
    let pointerHeld = false, autoScroll = false;
    window.addEventListener('pointerdown', e => { pointerHeld = true; autoScroll = e.button === 1; }, { passive: true, capture: true });
    for (const ev of ['pointerup', 'pointercancel']) window.addEventListener(ev, () => { pointerHeld = false; }, { passive: true, capture: true });
    for (const ev of ['wheel', 'keydown']) window.addEventListener(ev, () => { autoScroll = false; }, { passive: true, capture: true });
    window.addEventListener('scroll', () => { if (pointerHeld || autoScroll) lastScrollIntent = performance.now(); }, { passive: true, capture: true });
    function topbarChange(bar, change) {
      const instant = performance.now() - lastScrollIntent > 800;
      if (instant) bar.classList.add('no-anim');
      change();
      if (instant) {
        void bar.offsetHeight;
        requestAnimationFrame(() => requestAnimationFrame(() => bar.classList.remove('no-anim')));
      }
      return instant;
    }
    let dockWatched = [], docked = [];
    function moveKeepingFocus(node, place) {
      const active = node.contains(document.activeElement) ? document.activeElement : null;
      const sel = active && 'selectionStart' in active ? [active.selectionStart, active.selectionEnd] : null;
      place(node);
      if (active && document.activeElement !== active) {
        active.focus({ preventScroll: true });
        if (sel) try { active.setSelectionRange(sel[0], sel[1]); } catch (e) {}
      }
    }
    function undockRow(keep = 0) {
      if (docked.length <= keep) return;
      while (docked.length > keep) {
        const { row, ph } = docked.pop();
        row.querySelectorAll('.dock-off').forEach(el => el.classList.remove('dock-off'));
        if (ph && ph.isConnected) moveKeepingFocus(row, n => ph.replaceWith(n));
        else row.remove();
        if (row.isConnected) (row.matches(MODE_ROWS) ? [row] : row.querySelectorAll(MODE_ROWS)).forEach(fitModeRow);
      }
      const bar = document.querySelector('.topbar');
      if (bar && !docked.length) bar.classList.remove('has-path', 'dock-away');
      updateTopbarH();
    }
    const dockPhone = matchMedia('(max-width: 720px)');
    function watchDockRow(...rows) {
      undockRow();
      dockWatched = rows.filter(Boolean);
      queueDock();
    }
    function fitModeRow(row) {
      row.querySelectorAll('.dock-off').forEach(el => el.classList.remove('dock-off'));
      row.classList.remove('chips-below');
      if (!dockPhone.matches) return;
      const seg = row.querySelector(':scope > .seg');
      const box = [...row.querySelectorAll('.folder-filter, .search-input-wrap')].find(el => el.offsetParent !== null);
      if (seg && box && seg.getBoundingClientRect().top > box.getBoundingClientRect().top + 4) row.classList.add('chips-below');
    }
    const MODE_ROWS = '.media-detail-search, .media-find';
    function fitDockedRow() {
      document.querySelectorAll(MODE_ROWS).forEach(fitModeRow);
      const slot = document.getElementById('topbar-path');
      if (!slot) return;
      const crumbs = slot.querySelector('.path-crumbs');
      if (crumbs) {
        crumbs.scrollLeft = crumbs.scrollWidth;
        if (!crumbs.dataset.stripFocus) {
          crumbs.dataset.stripFocus = '1';
          crumbs.addEventListener('focusin', e => {
            const item = e.target.closest('a, button');
            if (item) scrollStripTo(crumbs, item);
          });
        }
      }
      const row = slot.querySelector(MODE_ROWS);
      slot.querySelectorAll('.dock-off').forEach(el => el.classList.remove('dock-off'));
      if (!dockPhone.matches) return;
      const sort = slot.querySelector('#media-sort'), filter = slot.querySelector('#media-filter');
      if (sort && filter) sort.classList.toggle('dock-off', sort.getBoundingClientRect().top > filter.getBoundingClientRect().top + 4);
      if (!row) return;
      const pieces = [...row.querySelectorAll(':scope > :not([hidden]):not(form), :scope > form:not([hidden]) > *')];
      const first = pieces.find(el => el.matches('.folder-filter, .search-input-wrap'));
      if (!first) return;
      const top = first.getBoundingClientRect().top;
      const off = pieces.map(el => el.getBoundingClientRect().top > top + 4);
      pieces.forEach((el, i) => el.classList.toggle('dock-off', off[i]));
    }
    let dockLastY = window.scrollY;
    function dockHomesGone() {
      const bar = document.querySelector('.topbar');
      const edge = bar ? bar.getBoundingClientRect().bottom : 0;
      return docked.every(({ ph }) => !ph.isConnected || ph.getBoundingClientRect().bottom <= edge);
    }
    function dockAway() {
      const bar = document.querySelector('.topbar');
      if (!bar) return;
      const y = window.scrollY;
      const typing = window.visualViewport && visualViewport.height < window.innerHeight * 0.8;
      if (!docked.length || !dockPhone.matches || typing) bar.classList.remove('dock-away');
      else if (Math.abs(y - dockLastY) > 4) bar.classList.toggle('dock-away', y > dockLastY && dockHomesGone());
      else return;
      dockLastY = y;
    }
    // A scroll the page makes itself (media.js, the top line held through a width change) is not the
    // reader's: on a phone the docked rows neither hide nor come back for it
    function dockKeep() { dockLastY = window.scrollY; }
    window.addEventListener('scroll', dockAway, { passive: true });
    window.addEventListener('resize', () => { if (!updateTopbarH()) fitDockedRow(); });
    function checkDock() {
      const bar = document.querySelector('.topbar');
      const slot = document.getElementById('topbar-path');
      if (!dockWatched.length || !bar || !slot) return;
      if (!docked.length && !dockWatched[0].isConnected) { dockWatched = []; return; }
      const sticky = bar.classList.contains('is-sticky');
      const pad = getComputedStyle(slot);
      const padT = parseFloat(pad.paddingTop) || 0, padB = parseFloat(pad.paddingBottom) || 0;
      const edge = n => n ? docked[n - 1].row.getBoundingClientRect().bottom + padB : bar.getBoundingClientRect().bottom + padT;
      if (docked.length && !(sticky && docked.at(-1).ph.getBoundingClientRect().top <= edge(docked.length - 1))) {
        undockRow(docked.length - 1);
        return queueDock();
      }
      const row = dockWatched[docked.length];
      if (!row || !row.isConnected || !sticky || row.getBoundingClientRect().top > edge(docked.length)) return;
      if (dockPhone.matches && row.getBoundingClientRect().bottom > bar.getBoundingClientRect().bottom) return;
      const cs = getComputedStyle(row);
      const ph = document.createElement('div');
      ph.className = 'dock-placeholder';
      ph.style.cssText = `height:${row.getBoundingClientRect().height}px;margin:${cs.marginTop} 0 ${cs.marginBottom};`;
      topbarChange(bar, () => {
        moveKeepingFocus(row, n => { n.replaceWith(ph); slot.appendChild(n); });
        docked.push({ row, ph });
        bar.classList.add('has-path');
        fitDockedRow();
        if (dockPhone.matches && window.scrollY >= dockLastY) {
          slot.style.transition = 'none';
          bar.classList.add('dock-away');
          requestAnimationFrame(() => requestAnimationFrame(() => { slot.style.transition = ''; }));
        }
      });
      updateTopbarH();
      queueDock();
    }
    let dockQueued = false;
    function queueDock() {
      if (dockQueued) return;
      dockQueued = true;
      requestAnimationFrame(() => { dockQueued = false; checkDock(); });
    }
    window.addEventListener('scroll', queueDock, { passive: true });
    window.addEventListener('resize', queueDock);

