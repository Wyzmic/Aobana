    // The page's own search (not a title picked in it) while its answer is awaited, by its generation
    let pageSearchGen = 0;
    // A search put back where it was left (Back, a reload: app.js#goToKeptPlace, index.html) holds that place while
    // its answer is awaited and its card is put back, however long, its loading line in view (app.css). An answer
    // past 4 s let it go: the top, the bar floating, then a jump back with the answer
    function searchHoldsPlace() { return pageSearchGen > 0 || searchReturnRunning; }
    // The search whose answer has not come yet. Left while it ran, a page Safari shows again as it was has nothing
    // running any more: it searches again
    let searchUnanswered = null;
    window.addEventListener('pageshow', e => { if (e.persisted && searchUnanswered && TAB === 'search') initFetch(searchUnanswered.inPage); });
    async function initFetch(inPage) {
      const q = PARAMS.get('q');
      setTitle(q ? t('title_results', { q }) : t('tab_search'));
      sidebarTrouble = null;
      const whole = wholeTitles(), searches = q || whole;
      searchUnanswered = searches ? { inPage } : null;

      if (currentSearchController) {
          currentSearchController.abort();
      }
      currentSearchController = new AbortController();
      const knownCounts = inPage && q && countsGen === searchGen && sidebarData && sidebarData.global_total != null ? sidebarData : null;
      searchGen++;
      hasMoreResults = false;
      stopSearchEta();
      const holding = !!(inPage && searches && allResults.length);
      if (!holding) updateCountNote(null);

      if (!searches) {
        document.getElementById('main-loading').style.display = 'none';
        // The last title of a level let go: its sentences leave with it, or its error line, and the room held for them
        const left = document.getElementById('results');
        left.style.minHeight = '';
        if (allResults.length) { allResults = []; renderBatches(); setupLoadMoreSentinel(); }
        else left.innerHTML = '';
        document.getElementById('empty-state').style.display = 'none';
        updateLearnNote(null);
        cancelServerSearch(0);
        showSearchHistory(inPage);
        return;
      }
      renderFilterNote();

      if (q) saveToHistory(q, PARAMS.get('exact') === 'on', PARAMS.get('ruby_only') === 'on');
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
        if (gen === searchGen) { searchUnanswered = null; titleKeys(data); }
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
        readingStarText = readingStarNote(data);
        setEmptyStateForFolders(currentFolders);
        if (data.db_dir_missing) {
          const empty = document.getElementById('empty-state');
          empty.dataset.i18n = '';
          empty.textContent = t('db_dir_missing', { path: data.db_dir_missing });
        }
        // A search with no line at all: the ordinary 'no results', and no other level tried
        if (!whole && LEARN !== 'off' && LEARN !== 'first' && data.learn && !data.learn.unsupported && !data.learn.no_lines && !currentFolders.length) {
          // an empty level switches to the nearest one with sentences, and says so
          if (!inPage && !(data.results || []).length && switchLearnLevel(data.learn.target_known)) return;
          const empty = document.getElementById('empty-state');
          empty.dataset.i18n = '';
          empty.textContent = LEARN === 'only'
            ? t(data.learn.target_known ? 'learn_empty_known' : 'learn_empty', { word: PARAMS.get('q') || '' })
            : t('learn_empty_level', { word: PARAMS.get('q') || '', level: t('learn_' + LEARN) });
        }

        clearTimeout(holdTimer);
        allResults = data.results;
        updateReadingNote();
        updateLearnNote(data);
        hasMoreResults = data.has_more;
        resultsList = data.list;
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
        if (inPage) { renderBatches(); setupLoadMoreSentinel(); } else { renderAnswer(); restoreSearchReturn(); }

      } catch (err) {
        if (err.name !== 'AbortError') {
            console.error("Fetch error:", err);
            if (gen === searchGen) {
              searchUnanswered = null;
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
    let readingStarText = '';
    function updateReadingNote() {
      const note = document.getElementById('reading-note');
      const sep = LANG === 'ja' ? '・' : ', ';
      if (readingStarText) {
        note.textContent = readingStarText;
        note.hidden = false;
        return;
      }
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

    const HISTORY_MAX = 30;
    function normalizeQuery(q, exact = false) {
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
      const glued = (chunk, starred = false) => {
        if (exact === true || !(starred || /[*＊]/u.test(chunk)) || /["“”]/u.test(chunk)) return [chunk];
        const cs = [...chunk];
        const word = part => part.some(c => !'*＊-－'.includes(c));
        for (let at = 1; at < cs.length - 1; at++) {
          if ('-－'.includes(cs[at]) && /[*＊\u3040-\u30ff\u3400-\u9fff々〆]/u.test(cs[at - 1])
              && word(cs.slice(0, at)) && word(cs.slice(at + 1))) {
            return [cs.slice(0, at).join(''), ...glued(cs.slice(at).join(''), true)];
          }
        }
        return [chunk];
      };
      chunks.splice(0, chunks.length, ...chunks.flatMap(chunk => glued(chunk)));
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

    function onlyExcludes(q, exact = false) {
      const words = [];
      let current = '', quoted = false;
      for (const char of normalizeQuery(q, exact)) {
        if ('"“”'.includes(char)) quoted = !quoted;
        if (char === ' ' && !quoted) { if (current) words.push(current); current = ''; }
        else current += char;
      }
      if (current) words.push(current);
      return words.length > 0 && words.every(w => w.length > 1 && '-－'.includes(w[0]) && w.slice(1).replace(/["“”]/gu, ''));
    }

    // A recent search is its words with 完全一致 and ルビのみ, so its chip runs it again as it was:
    // `void*` exact finds 49 lines, `void*` alone 510. An entry from before is its words alone
    function historyEntry(item) {
      if (typeof item === 'string') return item ? { q: item, exact: false, ruby_only: false } : null;
      if (!item || typeof item !== 'object' || typeof item.q !== 'string' || !item.q) return null;
      return oneExactEntry({ q: item.q, exact: item.exact === true, ruby_only: item.ruby_only === true });
    }
    // One word under the whole search's 完全一致 is kept as the word's own (`"藤"`), as the box sends it:
    // one entry, whichever way it was searched
    function oneExactEntry(h) {
      const one = sbOneExact(h.q, h.exact);
      return one ? { q: '"' + one + '"', exact: false, ruby_only: false } : h;
    }
    const historyKey = h => `${h.exact ? 1 : 0}${h.ruby_only ? 1 : 0}${h.q}`;
    function readHistory() {
      let history;
      try { history = JSON.parse(store.get('searchHistory', '[]')); } catch (e) { history = []; }
      return (Array.isArray(history) ? history : []).map(historyEntry).filter(Boolean).slice(0, HISTORY_MAX);
    }

    function saveToHistory(q, exact = false, rubyOnly = false) {
      const entry = oneExactEntry({ q: normalizeQuery(q, exact), exact, ruby_only: rubyOnly });
      const history = readHistory().filter(h => historyKey(h) !== historyKey(entry));
      history.unshift(entry);
      store.set('searchHistory', JSON.stringify(history.slice(0, HISTORY_MAX)));
    }

    const STACKED = window.matchMedia('(max-width: 720px)');
    function folderHintKey() {
      return (multiPick ? 'folder_hint' : 'folder_hint_one') + (STACKED.matches ? '_above' : '');
    }
    function refreshFolderHints() {
      document.querySelectorAll('.folder-hint').forEach(p => { p.textContent = tTouch(folderHintKey()); });
    }
    STACKED.addEventListener('change', refreshFolderHints);
    // 最近の検索 takes two rows; the rest waits behind 「ほか {n} 件」 at the second row's end until it is pressed
    let historyAll = false;
    function fitHistory() {
      const box = document.querySelector('#history-state .history-chips');
      if (!box || !box.offsetWidth) return;
      const more = box.querySelector('.history-more'), chips = [...box.querySelectorAll('.history-chip:not(.history-more)')];
      chips.forEach(c => { c.hidden = false; });
      // Out of the row while the chips are measured; hidden, it would lose the keyboard's place
      more.style.position = 'absolute';
      const second = [...new Set(chips.map(c => c.offsetTop))][1];
      more.hidden = second === undefined || chips.at(-1).offsetTop <= second;
      more.style.position = '';
      if (more.hidden) return;
      more.setAttribute('aria-expanded', String(historyAll));
      more.textContent = t('close');
      for (let n = 1; !historyAll && n < chips.length; n++) {
        chips[chips.length - n].hidden = true;
        more.textContent = t('list_more', { n: fmt(n) });
        if (more.offsetTop <= second) break;
      }
    }
    // The press moves the button to the other end of the list, and the browser leaves it lit until the mouse
    // moves: a new one in its place is not
    function toggleHistory(more) {
      const had = document.activeElement === more;
      historyAll = !historyAll;
      if (more.matches(':hover')) {
        const fresh = more.cloneNode(true);
        more.replaceWith(fresh);
        if (had) fresh.focus({ preventScroll: true });
      }
      const y = window.scrollY;
      fitHistory();
      if (historyAll) return;
      // Closed, it leaves no room at the page's end, nor what the help kept there: the page moves only as far as it must
      setFoldSpacer(document.documentElement, 0);
      window.scrollTo({ top: y, behavior: 'instant' });
    }
    // Back, Forward and a reload find the page as it was left: the list open or not, and its place. Kept under the
    // history entry, as Library, Settings and 保存 keep theirs (app.js tabPlaceKey)
    function readStartPlace() {
      const nav = (performance.getEntriesByType('navigation')[0] || {}).type;
      if (nav !== 'back_forward' && nav !== 'reload') return null;
      try {
        const kept = JSON.parse(sessionStorage.getItem(tabPlaceKey()) || 'null');
        return kept && kept.at === tabPlaceHere() ? kept : null;
      } catch (e) { return null; }
    }
    window.addEventListener('pagehide', () => {
      if (TAB !== 'search' || (new URLSearchParams(location.search).get('q') || '').trim()) return;
      try { sessionStorage.setItem(tabPlaceKey(), JSON.stringify({ at: tabPlaceHere(), y: Math.round(window.scrollY), all: historyAll })); } catch (e) {}
    });
    function historyHtml(history) {
      if (!history.length) return '';
      const keep = new URLSearchParams();
      currentFolders.forEach(f => keep.append('folder', f));
      const chips = history.map(({ q, exact, ruby_only }, i) => {
        const p = new URLSearchParams(keep); p.set('q', q);
        if (exact) p.set('exact', 'on');
        if (ruby_only) p.set('ruby_only', 'on');
        // Drawn as typed: the words, then each condition (search_bar.js#sbHistoryHtml)
        return `<span class="history-chip"><button type="button" data-i="${i}" aria-label="${esc(t('remove_recent', { q }))}">${CLOSE_SVG}</button><a href="/?${p.toString()}" draggable="false">${sbHistoryHtml({ q, exact, ruby_only })}</a></span>`;
      }).join('');
      return `<section><div class="history-label">${esc(t('recent'))}</div><div class="history-chips">${chips}<button type="button" class="history-chip history-more" hidden></button></div></section>`;
    }

    // 続きから読む: the four works read last, each opened where it was left. Drawn from the last answer at once and asked for
    // again at every visit; until the very first answer (0.4 s at most) the help waits, so it is not pushed down
    const START_READING_KEY = 'aobana_start_reading';
    let startAsked = false;
    function startReadingKnown() {
      try { const rows = JSON.parse(store.get(START_READING_KEY, 'null')); return Array.isArray(rows) ? rows : null; } catch (e) { return null; }
    }
    function startReadingHtml(rows) {
      const on = rows.filter(w => w && MEDIA_ON[w.media] && rmSupportsMedia(w.media));
      if (!on.length) return '';
      return `<div class="history-label">${esc(t('start_reading'))}</div><div class="media-list">${on.map(w => `
        <a class="media-row start-row" href="${esc(readingUrl(w))}" data-media="${esc(w.media)}" data-folder="${esc(w.folder)}" draggable="false">
          <span class="media-kind ${esc(w.media)}">${esc(t('kind_' + w.media))}</span>
          <span class="media-names"><div class="media-name">${esc(w.folder)}</div></span>
          <span class="start-where">${esc(savedPlace(w.media, savedShortPart(w.part, w.folder), null, w.page))}</span>
        </a>`).join('')}</div>`;
    }
    function drawStartReading(rows) {
      const box = document.getElementById('start-reading');
      const html = startReadingHtml(rows);
      if (!box || box._html === html) return;
      box._html = box.innerHTML = html;
      box.hidden = !html;
    }
    async function refreshStartReading() {
      const help = document.getElementById('start-help');
      const show = () => { help.hidden = false; };
      const late = setTimeout(show, 400);
      try {
        const on = MEDIA_CODED.filter(m => MEDIA_ON[m] && rmSupportsMedia(m)).map(m => `&on=${m}`).join('');
        const { works } = await fetch(`/api/reading/state?titles=1&latest=4${on}`).then(okJson);
        const rows = Object.entries(works || {}).map(([key, w]) => ({ ...w, ...savedSplitKey(key) }))
          .filter(w => w.file && MEDIA_ON[w.media] && rmSupportsMedia(w.media))
          .sort((a, b) => (b.updated_at || 0) - (a.updated_at || 0)).slice(0, 4)
          .map(w => ({ media: w.media, folder: w.folder, part: w.part_title || w.file, page: w.page }));
        store.set(START_READING_KEY, JSON.stringify(rows));
        drawStartReading(rows);
      } catch (e) { }
      clearTimeout(late);
      startAsked = true;
      show();
    }

    // 検索の使い方: each way to search with examples in the search box's colours, written as they are typed, each a link that runs its search
    // Other spellings are found as 検索の表記ゆれ says (Settings): the example is one the switches now on find, none with all off
    const HELP_VARIANTS = [['old_forms', '沢田', '澤田'], ['same_word', '飲む', '呑む'], ['hiragana', '林檎', 'りんご'], ['katakana', '林檎', 'リンゴ']];
    function helpVariant() {
      const now = searchFormsNow(), on = HELP_VARIANTS.find(([key]) => now[key]);
      return on ? helpExample(on[1], t('help_ex_variant', { w: on[2] })) : '';
    }
    function refreshStartHelp() {
      try { MEDIA_BOOT.search_forms = JSON.parse(store.get('aobana_search_forms', 'null')) || MEDIA_BOOT.search_forms; } catch (e) { return; }
      const help = document.getElementById('start-help');
      if (help) help.innerHTML = startHelpHtml();
    }
    // The switches changed in another tab while this page stays open
    window.addEventListener('storage', e => { if (e.key === 'aobana_search_forms' && e.newValue) refreshStartHelp(); });
    function helpExample(q, says = '', ruby = false) {
      const p = new URLSearchParams();
      currentFolders.forEach(f => p.append('folder', f));
      p.set('q', q);
      if (ruby) p.set('ruby_only', 'on');
      const { chips, draft } = sbParse({ q, ruby_only: ruby });
      const tag = (words, kind = '') => `<span class="filter-chip sb-chip"${kind}><span class="filter-chip-name">${esc(words)}</span></span>`;
      const typed = c => c.k === 'exact' ? `"${sbChipShown(c)}"` : (c.k === 'exclude' ? '-' : '') + sbChipShown(c);
      const marked = chips.filter(c => c.k !== 'ruby').map(c => tag(typed(c), ` data-k="${c.k}"${ruby ? ' data-ruby="on"' : ''}`)).join('');
      // In the box's own order: its tags, then the plain words
      const tags = marked + (draft ? tag(draft) : '');
      return `<span class="help-one"><a class="help-ex" href="/?${p.toString()}" draggable="false">${tags}</a>${says ? `<span${says[0] === '「' ? ' class="help-quote"' : ''}>${esc(says)}</span>` : ''}</span>`;
    }
    // Each part folded by a press on its title, and it stays so (kept with the browser's settings, under its data-fold)
    function helpPart(id, key, title, says, rows) {
      const folded = store.get(key) === '1';
      return `<div class="help-head"><button type="button" class="help-fold" data-fold="${key}" aria-expanded="${!folded}" aria-controls="${id}">${esc(title)}${svgIcon('<path d="m6 9 6 6 6-6"/>', 'width="16" height="16" aria-hidden="true"')}</button><span class="help-try">${esc(says)}</span></div>`
        + `<dl class="help" id="${id}">${rows.map(([name, body]) => `<div class="help-row"><dt>${name}</dt><dd>${body}</dd></div>`).join('')}</dl>`;
    }
    function startHelpHtml() {
      const kind = k => `<span class="help-kind" data-k="${k}">${sbKindIcon(k, true)}${esc(sbKindName(k))}</span>`;
      const rows = [
        [esc(t('help_plain')), helpExample('行く', t('help_ex_forms')) + helpVariant() + helpExample('猫 犬', t('help_ex_both'))],
        [kind('exact'), helpExample('"食べて"', t('help_ex_exact'))],
        [kind('contains'), helpExample('国*', t('help_ex_start')) + helpExample('*国', t('help_ex_end')) + helpExample('*国*', t('help_ex_inside')) + helpExample('ば*ほど', t('help_ex_between'))],
        [kind('exclude'), helpExample('飲む -酒', t('help_ex_exclude'))],
        [kind('reading'), helpExample('名＝めい', t('help_ex_mei')) + helpExample('名＝な', t('help_ex_na')) + helpExample('入る＝いる', t('help_ex_iru'))],
        [kind('ruby'), helpExample('丸＝がん', t('help_ex_ruby'), true)],
        [esc(t('help_titles')), `<span class="folder-hint">${esc(tTouch(folderHintKey()))}</span>`],
        // Only where the i+1 menu is (learn.js#renderLearnControl): with no list of known words there is none to pick from
        ...(KNOWN.available ? [['i+1', `<span>${esc(t('help_learn'))}</span>`]] : []),
      ];
      // 検索のコツ: the kinds put together
      const tips = [['one', 'おいしい "食べて"'], ['form', '見る -"見て"'], ['word', '名＝な -名前'], ['between', 'しか*ない -"しかない"'], ['reading', '人気＝ひとけ ない']]
        .map(([k, q]) => [esc(t(`tip_${k}`)), helpExample(q, t(`tip_${k}_says`))]);
      return helpPart('start-help-body', 'aobana_help_folded', t('start_help'), tTouch('help_try'), rows)
        + helpPart('start-tips-body', 'aobana_tips_folded', t('start_tips'), t('tips_try'), tips);
    }
    function foldStartHelp(button) {
      const open = button.getAttribute('aria-expanded') !== 'true', turn = () => button.setAttribute('aria-expanded', String(open));
      if (open) turn();
      else closeInPlace(document.documentElement, button, document.getElementById('history-state'), turn);
      store.set(button.dataset.fold, open ? '0' : '1');
    }

    let startWidth = null;
    function showSearchHistory(inPage) {
      const history = readHistory();
      const panel = document.getElementById('history-state');
      renderFilterNote();
      const known = startReadingKnown(), kept = startWidth ? null : readStartPlace();
      if (kept) historyAll = !!kept.all;
      panel.innerHTML = `${historyHtml(history)}<section id="start-reading" hidden></section><section id="start-help"${known || startAsked ? '' : ' hidden'}>${startHelpHtml()}</section>`;
      panel.querySelectorAll('.history-chip:not(.history-more) button').forEach(b => b.addEventListener('click', e => {
        e.preventDefault();
        const gone = historyKey(history[Number(b.dataset.i)]);
        store.set('searchHistory', JSON.stringify(readHistory().filter(h => historyKey(h) !== gone)));
        showSearchHistory(true);
        // By the keyboard, on to the next ✕
        if (!e.detail) [...document.querySelectorAll('#history-state .history-chip:not([hidden]):not(.history-more) button')].slice(0, Number(b.dataset.i) + 1).pop()?.focus();
      }));
      panel.querySelector('.history-chips')?.addEventListener('click', e => { const more = e.target.closest('.history-more'); if (more) toggleHistory(more); });
      document.getElementById('start-help').addEventListener('click', e => { const b = e.target.closest('.help-fold'); if (b) foldStartHelp(b); });
      // Opened from here, Back leads here again; a click for a new tab follows the link
      document.getElementById('start-reading').addEventListener('click', e => {
        const row = e.target.closest('.start-row');
        if (!row || e.button || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
        e.preventDefault();
        openWorkHere({ media: row.dataset.media, folder: row.dataset.folder });
      });
      panel.style.display = 'block';
      drawStartReading(known || []);
      fitHistory();
      if (kept && kept.y > 0) placeWhenGrown(kept.y, 1500)();
      if (!startWidth) {
        startWidth = new ResizeObserver(fitHistory);
        startWidth.observe(panel);
        window.addEventListener('pageshow', e => { if (e.persisted && TAB === 'search' && !PARAMS.get('q')) { refreshStartHelp(); refreshStartReading(); } });
      }
      refreshStartReading();
      if (inPage && sidebarData) { renderSidebar(sidebarData, true); return; }

      const historySignal = currentSearchController ? currentSearchController.signal : undefined;
      const gen = searchGen;
      const asked = [...new Set([...currentFolders, ...pinnedFolders])].map(f => `&pin=${encodeURIComponent(f)}`).join('');
      const askTitles = (tries = 0) => fetch(apiSearchUrl(`q=&media=${encodeURIComponent(MEDIA)}&limit=0${asked}`), historySignal ? { signal: historySignal } : {})
        .then(titlesJson)
        .then(async data => {
          await NAME_READY;
          if (!data || data.aborted) return;
          if (data.busy) throw Object.assign(new Error('titles'), { busy: true });
          sidebarFine();
          titleKeys(data);
          const mediaFolders = new Set(data.all_folders || []);
          outsideMedia = new Set([...currentFolders, ...pinnedFolders].filter(f => !mediaFolders.has(f)));
          if (!inPage && choiceOutsideMedia()) { applyFolders([], true); return; }
          renderSidebar(data);
          if (!data.global_total && !(data.all_folders || []).length) showEmptyLibrary();
        })
        .catch(e => sidebarFailed(e, gen, tries, askTitles));
      askTitles();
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
          <span class="filter-chip${currentFolders.includes(f) ? '' : ' dim'}"><span class="filter-chip-name">${esc(name)}</span>${folderTagHtml(media)}<button type="button" data-folder="${esc(f)}" aria-label="${esc(t('remove_filter', { f: label }))}">${CLOSE_SVG}</button></span>`;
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
        const isFixed = el => {
          for (let n = el; n && n !== document.body && n !== document.documentElement; n = n.parentElement) {
            if (getComputedStyle(n).position === 'fixed') return true;
          }
          return false;
        };
        const fit = () => {
          if (document.activeElement !== box || !keyboardOpen() || isFixed(box)) return;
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
      // A piece beside the box: level with any part of it. Its top against the box's top took a sort centred
      // on a box of two lines (chips wrapped in it) for one wrapped under it, and the box's strip hid it
      const levelWithBox = el => levelWith(el, box);
      let lastY = window.scrollY;
      // Until the reader first touches, scrolls the wheel, clicks or presses a key, a scroll is the page putting
      // itself back (a reload, Back: cards.js#holdCardAt), not the reader's: the row neither shows nor hides on it,
      // and comes in hidden. A card put back a few pixels higher read as a scroll up, the row shown under the bar
      // Unless it was there as the page was left (cards.js saveSearchReturn): then it is there from the first frame
      let readerMoved = false, rowKept = false;
      if (document.documentElement.classList.contains('search-return')) {
        try { rowKept = !!JSON.parse(sessionStorage.getItem('aobana_search_return') || '{}').row; } catch (e) {}
      }
      const moved = () => {
        readerMoved = true;
        ['wheel', 'touchstart', 'pointerdown', 'keydown'].forEach(ev => window.removeEventListener(ev, moved, true));
      };
      ['wheel', 'touchstart', 'pointerdown', 'keydown'].forEach(ev => window.addEventListener(ev, moved, { capture: true, passive: true }));
      // The empty line that lets the row stick past the form's end (layouts.css --row-reach): its height, in the
      // form's own while it shows. A screen at most, and no more than the results: past their end it would
      // leave room to scroll below the last card. A page put back holds its length before its results are in, a
      // screen then: with no height the line left the form 12 px too tall for as long as the row stayed pinned
      const reach = () => form.classList.contains('row-stick') && !form.classList.contains('pinned')
        ? parseFloat(getComputedStyle(form, '::after').height) || 0 : 0;
      const setReach = () => {
        const kept = document.documentElement.classList.contains('kept-place');
        const px = Math.round(Math.min(window.innerHeight, kept ? Infinity : results ? results.offsetHeight : 0)) + 'px';
        if (form.style.getPropertyValue('--row-reach') !== px) form.style.setProperty('--row-reach', px);
      };
      let fullH = form.offsetHeight;
      let baseMB = parseFloat(getComputedStyle(form).marginBottom) || 0;
      const update = () => {
        setReach();
        const barRect = document.querySelector('.topbar').getBoundingClientRect();
        const barBottom = barRect.bottom;
        const gap = side && getComputedStyle(side).position === 'sticky' ? parseFloat(getComputedStyle(side).top) - barRect.height : 8;
        const pinned = form.classList.contains('pinned');
        const extra = reach();
        if (!pinned) {
          fullH = form.offsetHeight - extra;
          baseMB = (parseFloat(getComputedStyle(form).marginBottom) || 0) + extra;
        }
        const r = !pinned && form.getBoundingClientRect();
        const home = pinned
          ? { top: spacer.getBoundingClientRect().top, bottom: spacer.getBoundingClientRect().top + fullH }
          : { top: r.top, bottom: r.bottom - extra };
        // A page put back where it was left holds that place before its results come (app.js#goToKeptPlace): the row
        // is under the bar there already; it stood under it, half hidden, and i+1 showed alone, until they came
        const hasResults = !!(results && results.firstElementChild) || document.documentElement.classList.contains('kept-place');
        const away = form.classList.contains('pin-away');
        const down = window.scrollY - lastY > 4;
        const sticky = home.bottom - box.offsetHeight >= barBottom + Math.max(0, gap) - 1;
        const under = !phone.matches ? !sticky
          : pinned && !away && !down ? !sticky : home.bottom <= barBottom;
        const pin = hasResults && under;
        form.classList.toggle('row-stick', hasResults);
        form.classList.toggle('row-stuck', hasResults && !pin && home.top < barBottom + Math.max(0, gap) - 0.5);
        form.style.setProperty('--stick-top', barRect.height + 'px');
        form.style.setProperty('--stick-gap', Math.max(0, gap) + 'px');
        if (pin && !pinned) {
          if (phone.matches && (readerMoved ? window.scrollY >= lastY : !rowKept)) {
            form.style.transition = 'none';
            form.classList.add('pin-away');
            shutBarMenus(form);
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
          form.style.setProperty('--strip-r', (pageWidthNow() - col.right) + 'px');
          const all = pieces();
          all.forEach(el => el.classList.remove('pin-off'));
          const off = all.map(el => !levelWithBox(el));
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
          if (!browserScroll(y - lastY)) form.classList.toggle('pin-away', y > lastY);
          if (form.classList.contains('pin-away')) shutBarMenus(form);
          lastY = y;
        }
      };
      const opts = form.querySelector('.search-options');
      const prow = document.querySelector('[data-tab-panel="search"] .phone-row');
      const learn = document.getElementById('learn-select'), learnIn = document.getElementById('learn-input');
      const sortPhone = document.getElementById('sort-select-phone'), mediaPhone = document.getElementById('media-dd-phone');
      const phoneBtns = prow ? [...prow.querySelectorAll(':scope > .audio-only-btn, :scope > .furi-btn')] : [];
      const titles = prow && prow.querySelector(':scope > .phone-titles');
      // The title chooser stays in the row under the box, with the sort and i+1, from the first phone width on.
      // The sort shows its choice where the chooser keeps 200 px beside it.
      const placePhone = () => {
        if (!opts || !prow || !learn || !sortPhone) return;
        if (phone.matches) {
          if (learn.parentElement !== prow) sortPhone.after(learn);
          phoneBtns.forEach(b => { if (b.parentElement !== opts) opts.append(b); });
          if (titles) {
            if (titles.parentElement !== prow) prow.prepend(titles);
            sortPhone.classList.add('sq-wide');
            if (titles.getBoundingClientRect().width < 200) sortPhone.classList.remove('sq-wide');
          }
        } else {
          if (learn.parentElement !== opts) (learnIn && learnIn.parentElement === opts ? learnIn.before(learn) : opts.append(learn));
          phoneBtns.forEach(b => { if (b.parentElement !== prow) (mediaPhone ? mediaPhone.before(b) : prow.append(b)); });
          if (titles && titles.parentElement !== prow) prow.prepend(titles);
        }
      };
      const arrange = () => {
        placePhone();
        const chips = pieces().slice(1);
        chips.forEach(el => {
          el.style.order = el.style.marginBlock = '';
          el.style.removeProperty('--row1-dy');
          el.classList.remove('pin-off', 'row1');
        });
        box.classList.remove('row1');
        const stick = form.classList.contains('row-stick');
        form.classList.remove('row-stick');
        const beside = chips.filter(levelWithBox);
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
        form.style.setProperty('--strip-br', (pageWidthNow() - b.right) + 'px');
        form.classList.toggle('row-stick', stick);
      };
      const relayout = () => {
        const was = form.classList.contains('pinned') && { away: form.classList.contains('pin-away') };
        if (was) {
          form.classList.remove('pinned');
          form.style.paddingTop = form.style.marginTop = form.style.marginBottom = '';
          pieces().forEach(el => el.classList.remove('pin-off'));
        }
        update(); arrange(); update();
        if (was && !was.away) form.classList.remove('pin-away');
      };
      window.addEventListener('scroll', update, { passive: true });
      window.addEventListener('resize', relayout);
      let colWidth = column.clientWidth, pageWidth = pageWidthNow();
      if (window.ResizeObserver) {
        const watch = new ResizeObserver(() => {
          const page = pageWidthNow();
          if (column.clientWidth === colWidth && page === pageWidth) return;
          colWidth = column.clientWidth; pageWidth = page;
          relayout();
        });
        watch.observe(column); watch.observe(document.documentElement);
        // And when the box or a piece beside it changes size at the same width: chips added or taken away
        // (search_bar.js), i+1 shown once the known words are in, the sort's label in another order. The
        // row was arranged for the box as it was, and a piece that moved beside it stayed under its strip
        const sized = () => [box, ...pieces().slice(1)].map(el => el.classList.contains('pin-off') ? 'x'
          : el.offsetWidth + ':' + el.offsetHeight).join(',');
        let lastSized = sized();
        const watchRow = new ResizeObserver(() => {
          const now = sized();
          if (now === lastSized) return;
          lastSized = now;
          relayout();
          lastSized = sized();
        });
        [box, ...form.querySelectorAll('.search-options > :not(input[type=hidden])'), ...phoneBtns].forEach(el => watchRow.observe(el));
      }
      if (results) new MutationObserver(update).observe(results, { childList: true });
      arrange();
      update();
      if (document.fonts) document.fonts.ready.then(relayout);
      if (side) side.addEventListener('scroll', () => side.classList.toggle('scrolled', side.scrollTop > 0), { passive: true });
    }

    function showAudioOnly(on) {
      // The ♪ is there while a media with audio is on
      document.documentElement.classList.toggle('no-heard', !MEDIA_ON.audio);
      document.querySelectorAll('.audio-only-btn').forEach(b => { b.classList.toggle('on', on); b.setAttribute('aria-pressed', String(on)); });
    }
    // ♪ or the known words changed elsewhere, so the next page is another list's: this page searches anew, with
    // its own order, media and i+1, and nothing of the two is mixed
    function searchChanged() {
      const p = searchParams();
      p.delete('pin');
      p.set('learn', LEARN);
      dropSearchReturn();
      location.replace('/?' + p.toString());
    }
    async function toggleAudioOnly() {
      const on = !document.querySelector('.audio-only-btn')?.classList.contains('on');
      const res = await apiPost('/api/library', { search_audio_only: on }).catch(() => ({}));
      if (res.error || res.ok === false) return;
      showAudioOnly(on);
      if (!PARAMS.get('q') && !wholeTitles()) return;
      dropSearchReturn();
      location.reload();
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
      if (cs.position !== 'sticky') { s.style.height = s.style.maxHeight = s.style.marginBottom = ''; return; }
      const stickyTop = parseFloat(cs.top) || 16;
      const gap = parseFloat(getComputedStyle(document.body).paddingBottom) || 16;
      const high = top => Math.round(Math.max(200, window.innerHeight - Math.max(top, stickyTop) - gap));
      const h = high(s.getBoundingClientRect().top);
      // What it gains as the page scrolls is not the page's: counted in, it kept a page scrolled by those 12 px that had grown shorter
      const gained = h - high(s.parentElement.getBoundingClientRect().top + window.scrollY);
      s.style.transition = 'none';
      s.style.height = s.style.maxHeight = h + 'px';
      s.style.marginBottom = gained > 0 ? -gained + 'px' : '';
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
      pageVar('--bar-h', bar.getBoundingClientRect().height + 'px');
      pageVar('--topbar-h', bar.offsetHeight + (slot ? slot.offsetHeight : 0) + 'px');
      const w = pageWidthNow();
      if (w === pageW) return false;
      pageW = w;
      passPageW(document.getElementById('topbar-path'), ...document.querySelectorAll('.dock-watch'));
      fitDockedRow();
      if (slot) pageVar('--topbar-h', bar.offsetHeight + slot.offsetHeight + 'px');
      return true;
    }
    // The width goes on the rows that read it (app.css .topbar-path, .dock-watch), not on the page: there each
    // resize restyled every line of the page, 140 to 210 ms with an audiobook's 4,433 lines open in Media
    function passPageW(...rows) {
      if (pageW < 0) return;
      for (const row of rows) row?.style.setProperty('--page-w', pageW + 'px');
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
        const { row, ph, note } = docked.pop();
        row.querySelectorAll('.dock-off').forEach(el => el.classList.remove('dock-off'));
        if (ph && ph.isConnected) moveKeepingFocus(row, n => ph.replaceWith(n));
        else row.remove();
        if (note) { if (row.isConnected) row.after(note); else note.remove(); }
        if (row.isConnected) (row.matches(MODE_ROWS) ? [row] : row.querySelectorAll(MODE_ROWS)).forEach(unfoldRow);
      }
      const bar = document.querySelector('.topbar');
      if (bar && !docked.length) bar.classList.remove('has-path', 'dock-away');
      updateTopbarH();
    }
    const dockPhone = matchMedia('(max-width: 720px)');
    // On a wide window each row sticks in the page where it docks (layouts.css .dock-watch): the browser scrolls ahead
    // of checkDock, so a row would leave the screen before it docks. A row's place under the bar is the height of
    // the rows above it, each with the slot's gap.
    const dockSizes = new ResizeObserver(() => placeDockRows());
    function placeDockRows() {
      const slot = document.getElementById('topbar-path');
      const gap = slot ? parseFloat(getComputedStyle(slot).paddingBottom) || 0 : 0;
      let above = 0;
      for (const row of dockWatched) {
        row.style.setProperty('--dock-above', above + 'px');
        above += row.getBoundingClientRect().height + gap;
      }
    }
    function watchDockRow(...rows) {
      undockRow();
      dockSizes.disconnect();
      dockWatched = rows.filter(Boolean);
      for (const row of dockWatched) { row.classList.add('dock-watch'); dockSizes.observe(row); }
      passPageW(...dockWatched);
      placeDockRows();
      queueDock();
    }
    // A row in the page shows all of itself: only docked does fitDockedRow hide what folds
    // A piece beside a box: level with any part of it. Its top against the box's top took a piece centred on a box
    // of two lines (chips wrapped in it) for one wrapped under it
    function levelWith(el, box) {
      const r = el.getBoundingClientRect(), b = box.getBoundingClientRect();
      return r.top < b.bottom - 4 && r.bottom > b.top + 4;
    }
    function unfoldRow(row) {
      row.querySelectorAll('.dock-off').forEach(el => el.classList.remove('dock-off'));
    }
    const MODE_ROWS = '.media-detail-search, .media-find';
    function fitDockedRow() {
      document.querySelectorAll(MODE_ROWS).forEach(unfoldRow);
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
      if (!row) return;
      // The bar's line is a line of its own under the row, never a piece of it left out
      const pieces = [...row.querySelectorAll(':scope > :not([hidden]):not(form):not(.sb-note-under), :scope > form:not([hidden]) > *')];
      const first = pieces.find(el => el.matches('.folder-filter, .search-input-wrap'));
      if (!first) return;
      const off = pieces.map(el => el !== first && !levelWith(el, first));
      pieces.forEach((el, i) => el.classList.toggle('dock-off', off[i]));
      // The switch docks only where the box keeps its room beside it (media.css --box-min)
      const seg = row.querySelector(':scope > .seg:not(.dock-off)');
      const boxMin = parseFloat(getComputedStyle(row).getPropertyValue('--box-min')) || 0;
      if (seg && first.getBoundingClientRect().width < boxMin) seg.classList.add('dock-off');
    }
    // A scroll the phone's browser makes as its own bar slides away or back is not the reader's: the rows that
    // hide going down neither hide nor come back for it. Firefox slides its bar as the finger starts; Edge only
    // after some scrolling, the page then moving back by the bar's height, so a row hidden going down came
    // back and went again at once. Such a scroll goes against the finger; with no
    // finger on the page, it comes with the window's height changing.
    let fingerY = null, fingerDir = 0, viewH = window.innerHeight, viewMovedAt = -1e9;
    window.addEventListener('touchstart', e => { fingerY = e.touches[0].clientY; fingerDir = 0; }, { capture: true, passive: true });
    window.addEventListener('touchmove', e => {
      const y = e.touches[0].clientY;
      if (fingerY !== null && Math.abs(y - fingerY) > 2) { fingerDir = y < fingerY ? 1 : -1; fingerY = y; }
    }, { capture: true, passive: true });
    ['wheel', 'keydown', 'mousedown'].forEach(ev => window.addEventListener(ev, () => { fingerDir = 0; }, { capture: true, passive: true }));
    window.addEventListener('resize', () => {
      if (window.innerHeight !== viewH) { viewH = window.innerHeight; viewMovedAt = performance.now(); }
    });
    function browserScroll(dy) {
      const h = window.innerHeight;
      if (h !== viewH) { viewH = h; viewMovedAt = performance.now(); }
      if (fingerDir) return Math.sign(dy) === -fingerDir;
      return performance.now() - viewMovedAt < 400;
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
      else if (Math.abs(y - dockLastY) <= 4) return;
      else if (!browserScroll(y - dockLastY)) bar.classList.toggle('dock-away', y > dockLastY && dockHomesGone());
      if (bar.classList.contains('dock-away')) shutBarMenus(document.getElementById('topbar-path'));
      dockLastY = y;
    }
    // The search bar's menu in a row that slides away on a phone shuts, and stays shut when the row comes back;
    // the other menus stay as they were
    function shutBarMenus(root) {
      if (root) root.querySelectorAll('.sb-wrap.sb-open').forEach(w => w.dispatchEvent(new Event('sb-close')));
    }
    // A scroll the page makes itself (media.js, the top line held through a width change) is not the
    // reader's: on a phone the docked rows neither hide nor come back for it
    function dockKeep() { dockLastY = window.scrollY; }
    window.addEventListener('scroll', dockAway, { passive: true });
    window.addEventListener('resize', () => { if (!updateTopbarH()) fitDockedRow(); });
    // Every row that has reached its place docks, or leaves, before the frame is drawn: one a frame, the shadow under
    // the row in the bar fell for a moment on the next one, still in the page
    function checkDock() {
      let moved = 0;
      while (moved <= dockWatched.length && dockStep()) moved++;
      if (!moved) return;
      updateTopbarH();
      // The frame after looks once more, as after each row before
      queueDock();
    }
    // One row docked or put back; false when none has to move
    function dockStep() {
      const bar = document.querySelector('.topbar');
      const slot = document.getElementById('topbar-path');
      if (!dockWatched.length || !bar || !slot) return false;
      if (!docked.length && !dockWatched[0].isConnected) { dockWatched = []; return false; }
      const sticky = bar.classList.contains('is-sticky');
      const pad = getComputedStyle(slot);
      const padT = parseFloat(pad.paddingTop) || 0, padB = parseFloat(pad.paddingBottom) || 0;
      const edge = n => n ? docked[n - 1].row.getBoundingClientRect().bottom + padB : bar.getBoundingClientRect().bottom + padT;
      if (docked.length && !(sticky && docked.at(-1).ph.getBoundingClientRect().top <= edge(docked.length - 1))) {
        undockRow(docked.length - 1);
        return true;
      }
      const row = dockWatched[docked.length];
      if (!row || !row.isConnected || !sticky || row.getBoundingClientRect().top > edge(docked.length)) return false;
      if (dockPhone.matches && row.getBoundingClientRect().bottom > bar.getBoundingClientRect().bottom) return false;
      const cs = getComputedStyle(row);
      const ph = document.createElement('div');
      ph.className = 'dock-placeholder';
      ph.style.cssText = `height:${row.getBoundingClientRect().height}px;margin:${cs.marginTop} 0 ${cs.marginBottom};`;
      // The bar's line under it (a chip taken off, with 元に戻す) docks with it: left in the page, it was out of view
      const note = row.nextElementSibling?.matches('.sb-note-under') ? row.nextElementSibling : null;
      topbarChange(bar, () => {
        // The path row shown first: a box moved into it while hidden could not take its focus back
        bar.classList.add('has-path');
        moveKeepingFocus(row, n => { n.replaceWith(ph); slot.appendChild(n); });
        if (note) slot.appendChild(note);
        docked.push({ row, ph, note });
        fitDockedRow();
        if (dockPhone.matches && window.scrollY >= dockLastY) {
          slot.style.transition = 'none';
          bar.classList.add('dock-away');
          // Its bar's menu shuts with it, as when it slides away
          shutBarMenus(slot);
          requestAnimationFrame(() => requestAnimationFrame(() => { slot.style.transition = ''; }));
        }
      });
      return true;
    }
    let dockQueued = false;
    function queueDock() {
      if (dockQueued) return;
      dockQueued = true;
      requestAnimationFrame(() => { dockQueued = false; checkDock(); });
    }
    window.addEventListener('scroll', queueDock, { passive: true });
    window.addEventListener('resize', queueDock);
