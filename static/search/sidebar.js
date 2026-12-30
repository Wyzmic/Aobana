    const FOLDER_MEDIA_KEYS = MEDIA_CODED;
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
    // The medium searched alone needs no tag
    function folderTagHtml(media) {
      return media && media !== MEDIA ? `<span class="media-kind ${media}">${esc(folderMediaLabel(media))}</span>` : '';
    }
    function folderDisplayText(f) {
      const { media, name } = splitFolderKey(f);
      return media && media !== MEDIA ? `${name} (${folderMediaLabel(media)})` : name;
    }

    // One title, one key: a name a second medium holds is written with its medium though the search takes in one of
    // them (data.title_media), so what is chosen or pinned is the same title under ♪ and under each medium. A name
    // from an older address is every title of that name
    const titleMedia = {};
    function titleKeys(data) {
      if (!data) return data;
      Object.assign(titleMedia, data.title_media);
      const keysOf = f => (splitFolderKey(f).media ? null : titleMedia[f]?.map(m => `${m}::${f}`)) || [f];
      const one = f => { const keys = keysOf(f); return keys.length === 1 ? keys[0] : f; };
      if (data.all_folders) data.all_folders = data.all_folders.map(one);
      if (data.folder_counts) data.folder_counts = Object.fromEntries(Object.entries(data.folder_counts).map(([f, n]) => [one(f), n]));
      const all = list => [...new Set(list.flatMap(keysOf))];
      const chosen = all(currentFolders), pinned = all(pinnedFolders);
      if (pinned.join('\n') !== pinnedFolders.join('\n')) {
        pinnedFolders = pinned;
        try { sessionStorage.setItem('pinnedFolders', JSON.stringify(pinnedFolders)); } catch (e) {}
      }
      if (chosen.join('\n') !== currentFolders.join('\n')) {
        currentFolders = chosen;
        const url = new URL(window.location);
        url.searchParams.delete('folder');
        chosen.forEach(f => url.searchParams.append('folder', f));
        history.replaceState(history.state, '', url);
        store.set('aobana_last_search', url.pathname + url.search);
        syncHiddenFolders();
        renderFilterNote();
      }
      return data;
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
      if (sidebarTrouble) return `<li class="sidebar-more" id="sidebar-trouble" role="status">${esc(t(sidebarTrouble))}</li>`;
      return countingGen === searchGen && countingShownGen === searchGen
        ? `<li class="sidebar-more" id="sidebar-counting">${esc(t('counting_others'))}</li>` : '';
    }
    // The titles could not be read, or an index run holds the database: the list says so at its end, and `again`
    // asks once more, sooner while it is only busy
    let sidebarTrouble = null;
    function sidebarFailed(e, gen, tries, again) {
      if (isCancel(e) || gen !== searchGen) return;
      sidebarTrouble = e.busy ? 'search_busy' : 'load_failed';
      document.getElementById('sidebar-trouble')?.remove();
      document.getElementById('folder-list-dynamic')?.insertAdjacentHTML('beforeend', countingRow());
      setTimeout(() => { if (gen === searchGen) again(tries + 1); }, e.busy ? 2000 : Math.min(30000, 3000 * 2 ** tries));
    }
    // A read the server stopped (499) is no failure
    const titlesJson = r => r.status === 499 ? { aborted: true } : okJson(r);
    function sidebarFine() {
      sidebarTrouble = null;
      document.getElementById('sidebar-trouble')?.remove();
    }
    async function fillOtherCounts(scoped, gen, tries = 0) {
      const p = searchParams();
      p.delete('folder');
      countingGen = gen;
      document.getElementById('sidebar-counting')?.remove();
      setTimeout(() => {
        if (countingGen !== gen || gen !== searchGen || sidebarTrouble) return;
        countingShownGen = gen;
        document.getElementById('sidebar-counting')?.remove();
        document.getElementById('folder-list-dynamic')?.insertAdjacentHTML('beforeend', countingRow());
      }, 400);
      serverSearchInFlight++;
      try {
        const opts = { signal: currentSearchController.signal };
        let all = await fetch(apiSearchUrl(`${p.toString()}&limit=0&offset=0`).replace('/api/search?', '/api/search/counts?'), opts)
                          .then(titlesJson);
        if (gen === searchGen && all.fallback) {
          all = await fetch(apiSearchUrl(`${p.toString()}&limit=0&offset=0`), opts).then(titlesJson);
        }
        if (gen !== searchGen || all.aborted) return;
        if (!all.all_folders) throw Object.assign(new Error('counts'), { busy: !!all.busy });
        titleKeys(all);
        sidebarFine();
        countingGen = -1;
        countsGen = gen;
        const drawn = sidebarData && sidebarData.q === PARAMS.get('q') ? sidebarData.folder_counts : scoped.folder_counts;
        const counts = { ...all.folder_counts, ...drawn };
        const folders = all.all_folders.slice();
        for (const f of [...(scoped.all_folders || []), ...currentFolders]) if (!folders.includes(f)) folders.push(f);
        renderSidebar({ ...all, folder_counts: counts, all_folders: folders, q: PARAMS.get('q') }, true);
      } catch (e) {
        if (countingGen === gen) countingGen = -1;
        sidebarFailed(e, gen, tries, n => fillOtherCounts(scoped, gen, n));
      } finally {
        serverSearchInFlight = Math.max(0, serverSearchInFlight - 1);
        if (countingGen === gen) countingGen = -1;
        if (gen === searchGen) document.getElementById('sidebar-counting')?.remove();
      }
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

    // A level of whole titles (core.js wholeTitles) counts the chosen ones alone: no other title shows a 0
    function levelCounted(f) {
      return wholeTitles() && !!(sidebarData?.folder_counts || {})[f];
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
              ${(PARAMS.get('q') ? hasCount : isSelected && levelCounted(f)) ? `<span class="count-badge">${fmt(count)}</span>` : ''}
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
      // A phone's sheet reaches under the screen's edge by its --sheet-under (app.css): the list's room ends there
      const cs = getComputedStyle(side);
      const drop = cs.position === 'fixed' ? Math.max(0, parseFloat(cs.paddingBottom) - parseFloat(cs.paddingTop)) : 0;
      const bottom = box.bottom - drop;
      if (r.top < top || r.bottom > bottom) side.scrollTop += r.top - top - (bottom - top - r.height) / 2;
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

    // The button lights up at the click, not once the new page is there. Back to this page as the browser kept it: its own again
    function setMediaMode(next) {
      store.set('media', next);
      document.querySelectorAll('#media-seg-side .seg-btn').forEach(b => b.classList.toggle('active', b.dataset.media === next));
      const url = new URL(window.location);
      url.searchParams.set('media', next);
      window.location.href = url.toString();
    }
    window.addEventListener('pageshow', e => { if (e.persisted) renderSideSeg(); });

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

    let sheetMoving = 0;
    function moveTitleSheet(open) {
      const root = document.documentElement;
      root.classList.add('sheet-moving');
      root.classList.toggle('sheet-open', open);
      clearTimeout(sheetMoving);
      sheetMoving = setTimeout(() => root.classList.remove('sheet-moving'), 260);
    }
    function openTitleSheet() {
      // The sheet's top: the title's row (layouts.css --sheet-row), never over the top bar nor lower than a third
      // down, where a search of many chips puts the row
      const row = document.querySelector('.phone-titles .dd-btn');
      if (row) pageVar('--sheet-row', Math.round(row.getBoundingClientRect().top - 3) + 'px');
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
      badge.hidden = (!PARAMS.get('q') && !(n && currentFolders.some(levelCounted))) || count == null;
      badge.textContent = count == null ? '' : fmt(count);
    }
