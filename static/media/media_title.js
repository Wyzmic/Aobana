    async function initMediaDetail(folder, clean) {
      mediaEntryId();
      const at = takeOpenTarget();
      const rmJump = takeReadingJump(MEDIAS_ALL.includes(PARAMS.get('media')) ? PARAMS.get('media') : 'all', folder);
      await NAME_READY;
      setTitle(folder);
      document.getElementById('media-body').hidden = true;
      const head = document.getElementById('media-detail');
      head.hidden = false;
      head.after(document.getElementById('main-loading'), document.getElementById('results'));
      document.getElementById('results').classList.add('media-reader');
      const media = MEDIAS_ALL.includes(PARAMS.get('media')) ? PARAMS.get('media') : 'all';
      mediaDetailFolder = folder;
      mediaDetailMedia = media;
      mediaDetailContentActive = false;
      // The counts' row is drawn with the page, its pill held blank until the counts come, so the search row
      // under it does not drop 40 px when they do.
      // A book holds a line for its author too (no other media has one)
      // The Reading mode button sits after the counts: a reload draws the counts kept from the last visit at
      // once, and a first visit holds the button unseen until they come; drawn beside the blank pill, it
      // jumped left and back on every reload
      const known = mediaHeadKept(media, folder);
      // A title found gone at the last visit: its page draws no counts, button or search row to take away again
      const gone = !!(known && known.gone), kept = gone ? null : known;
      if (kept && kept.rm && typeof rmEntryKnown !== 'undefined' && !rmEntryKnown.has(rmEntryKey(kept.it.media, folder))) {
        rmEntryKnown.set(rmEntryKey(kept.it.media, folder), { work: { file: kept.rm } });
      }
      const metaRow = gone ? '' : kept ? mediaHeadHTML(kept.it, folder)
        : `${media === 'epub' ? '<div class="muted" aria-hidden="true">&nbsp;</div>' : ''}<div class="media-detail-meta-row"><div class="media-stats"><span class="stat-pill blank" aria-hidden="true">0</span></div>${rmEntryButtonHTML(media, folder).replace('class="btn primary rm-entry-btn"', 'class="btn primary rm-entry-btn rm-entry-wait"')}</div>`;
      head.innerHTML = `${mediaPathBar([{ label: t('back_media'), href: '/?tab=media' }, { label: folder }], '/?tab=media', revealIconHTML(media, '', folder))}<h1>${nameHtml(folder)}</h1><div id="media-detail-meta">${metaRow}</div>
        <div class="media-detail-search"${gone ? ' hidden' : ''}>
          <input id="media-detail-filter" class="folder-filter" type="search" placeholder="${esc(t('media_detail_filter_' + (media === 'all' ? 'subs' : media)))}" spellcheck="false" autocomplete="off" oninput="onMediaDetailTitleInput()" ${mediaDetailMode === 'title' ? '' : 'hidden'}>
          <form id="media-detail-form" class="media-detail-form" autocomplete="off" onsubmit="onMediaDetailContentSubmit(event)" ${mediaDetailMode === 'content' ? '' : 'hidden'}>
            <div class="search-input-wrap">
              <input id="media-detail-q" class="search-input" type="search" placeholder="${esc(t('rm_search'))}" value="" autocomplete="off" spellcheck="false" oninput="onMediaDetailContentInput(this)">
              <span class="search-btn-box">
                <button type="submit" class="search-btn" aria-label="${esc(t('tab_search'))}">
                  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round"><circle cx="11" cy="11" r="6.5"/><path d="M16 16l4.5 4.5"/></svg>
                </button>
              </span>
            </div>
            <label class="exact-chip" id="media-detail-exact-chip" title="${esc(t('exact_title'))}">
              <input type="checkbox" id="media-detail-exact" onchange="onMediaDetailOptionChange()">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12.5l4.5 4.5L19 7"/></svg>
              <span>${esc(t('exact'))}</span>
            </label>
            <label class="exact-chip" id="media-detail-ruby-only-chip" title="${esc(t('ruby_only_title'))}">
              <input type="checkbox" id="media-detail-ruby-only" onchange="onMediaDetailOptionChange()">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12.5l4.5 4.5L19 7"/></svg>
              <span>${esc(t('ruby_only'))}</span>
            </label>
          </form>
          <div class="seg" id="media-detail-seg">
            <button type="button" class="seg-btn ${mediaDetailMode === 'title' ? 'active' : ''}" data-mode="title" onclick="setMediaDetailMode('title')">${esc(t('media_mode_title'))}</button>
            <button type="button" class="seg-btn ${mediaDetailMode === 'content' ? 'active' : ''}" data-mode="content" onclick="setMediaDetailMode('content')">${esc(t('media_mode_content'))}</button>
          </div>
        </div>`;
      // Held by reference: both dock into the top bar as the page scrolls, a page put back where it was left at once
      const pathBar = head.querySelector('.path-bar'), detailSearch = head.querySelector('.media-detail-search');
      watchDockRow(pathBar, detailSearch);
      fitDockedRow();
      const mdQ = document.getElementById('media-detail-q');
      if (mdQ) {
        mdQ.addEventListener('compositionstart', () => { isComposing = true; });
        mdQ.addEventListener('compositionend', () => {
          isComposing = false;
          justConfirmed = true;
          setTimeout(() => { justConfirmed = false; }, 60);
        });
        mdQ.addEventListener('keydown', (e) => {
          if (e.key === 'Enter' && (e.isComposing || e.keyCode === 229 || isComposing || justConfirmed)) {
            e.preventDefault();
            return false;
          }
        });
        // The search bar's chips and menu, as on the Search tab: 完全一致 and ルビのみ move into its menu
        const mdForm = document.getElementById('media-detail-form');
        mediaDetailBar = initSearchBar({ form: mdForm, draft: mdQ, id: 'media-detail-sb', grey: 'rm_search', exactEl: document.getElementById('media-detail-exact'),
          rubyEl: document.getElementById('media-detail-ruby-only'), mediaRuby: true, noteAfter: detailSearch || mdForm,
          submit: p => {
            setMediaDetailOptions(p.exact, p.ruby_only);
            if (!p.q.trim()) clearMediaDetailContentSearch(); else runMediaDetailContentSearch(p.q.trim(), mediaDetailOptions());
          } });
        if (mediaDetailBar) mdForm.classList.add('sb-form');
        // 本文's sort, the Media list's own: 時系列順 keeps the episodes, any other is one list across the
        // title, each line naming its episode
        const mdSort = document.createElement('div');
        mdSort.id = 'media-detail-csort'; mdSort.className = 'media-csort';
        mdForm.appendChild(mdSort);
        drawMediaContentSort(mdSort, () => { const qv = mediaDetailQuery(); if (qv) runMediaDetailContentSearch(qv, mediaDetailNow()); });
        // The docked row fitted again with its sort in it
        fitDockedRow();
      } else mediaDetailBar = null;
      document.getElementById('main-loading').style.display = 'flex';
      const libReq = fetchMedia(new URLSearchParams({ folder, media }), undefined, st => {
        if (st.requires_index || st.requires_tables) throw new Error('no counts before an index');
      }).catch(() => null);
      const showLib = lib => {
        const it = ((lib && lib.items) || [])[0];
        if (mediaDetailFolder !== folder || !document.getElementById('media-detail-meta')) return;
        // No counts (an index from an older version, a title gone): no row, no Reading mode button
        if (!it) { document.getElementById('media-detail-meta').innerHTML = ''; return; }
        if (it.media && mediaDetailMedia === 'all') {
          mediaDetailMedia = it.media;
          const fEl = document.getElementById('media-detail-filter');
          if (fEl) fEl.placeholder = t('media_detail_filter_' + it.media);
        }
        document.getElementById('media-detail-meta').innerHTML = mediaHeadHTML(it, folder);
        mediaHeadKeep(media, folder, it);
        pathBar.querySelector('.path-reveal').innerHTML = revealIconHTML(it.media, '', folder);
      };
      // The Reading mode button's label (読書モード or 続きから読む) comes with the chapters, before the page shows
      const rmReq = typeof rmLoadEntryState === 'function'
        ? (media === 'all' ? libReq.then(lib => rmLoadEntryState((((lib && lib.items) || [])[0] || {}).media, folder)) : rmLoadEntryState(media, folder))
        : null;
      try {
        const [ep, lib, rmData] = await Promise.all([
          fetch(`/api/episodes?folder=${encodeURIComponent(folder)}&media=${encodeURIComponent(media)}`)
            .then(async r => (await busyAnswer(r)) ? { busy: true } : okJson(r)),
          media === 'all' ? libReq : null,
          rmReq,
        ]);
        if (rmData && mediaDetailFolder === folder) {
          rmApplyEntryState(folder, rmData);
          mediaHeadKeepPlace(media, folder, (rmData.work && rmData.work.file) || '');
        }
        if (media === 'all') showLib(lib);
        const libShown = media === 'all' ? null : libReq.then(showLib);
        // An index run holding the database: the busy line, never an empty list
        if (ep.busy) { document.getElementById('results').innerHTML = busyLine('2em'); return; }
        mediaDetailFiles = ep.files || [];
        // A title not in the library (an old address, a title removed since): said, with nothing to filter
        if (!mediaDetailFiles.length) {
          detailSearch.hidden = true;
          // Its head kept from the last visit goes too, and the title is kept as gone: every reload drew its
          // counts, its Reading mode button and its search row, then took them away
          const meta = document.getElementById('media-detail-meta');
          if (meta) meta.innerHTML = '';
          mediaHeadGone(media, folder);
          document.getElementById('main-loading').style.display = 'none';
          document.getElementById('results').innerHTML = `<div class="status-line" style="padding:2em;">${esc(t('media_title_missing'))}</div>`;
          return;
        }
        // In the library again (indexed since): its search row back
        detailSearch.hidden = false;
        renderEpisodesList(mediaDetailFiles);
        const entry = readMediaEntry();
        const state = mediaFresh ? null : entry ? { ...entry, url: mediaUrl() } : readMediaState();
        if (rmJump) {
          document.getElementById('main-loading').style.display = 'none';
          await openReadingMode(rmJump);
        } else if (at) {
          document.getElementById('main-loading').style.display = 'none';
          await openMediaTarget(at);
        } else if (state && state.url === mediaUrl()) {
          document.getElementById('main-loading').style.display = 'none';
          await restoreMediaState(clean ? withoutSearch(state) : state);
        }
        // The counts beside the Reading mode button come before the page shows, when quick: drawn after, they
        // pushed the button sideways. A slow count (the Media list still counting) does not hold the page.
        if (libShown) await Promise.race([libShown, new Promise(done => setTimeout(done, 300))]);
        // Counts still not here: the button shows without them rather than stay hidden
        document.getElementById('rm-entry-btn')?.classList.remove('rm-entry-wait');
        saveMediaState();
      } catch (e) {
        if (!isCancel(e)) document.getElementById('results').innerHTML = `<div class="error-text">${esc(t('load_failed'))}</div>`;
      } finally {
        document.documentElement.classList.remove('rm-booting');
        document.getElementById('main-loading').style.display = 'none';
      }
    }

    // A title page's head: the author, the counts and the Reading mode button after them
    function mediaHeadHTML(it, folder) {
      return `${it.author ? `<div class="muted">${esc(it.author)}</div>` : ''}<div class="media-detail-meta-row"><div class="media-stats">${statPills(it)}</div>${rmEntryButtonHTML(it.media, folder)}</div>`;
    }
    // The last counts of the titles opened lately (the newest 100), and whether each had a place to go on
    // from, so a reload draws its head as it will stay
    const MEDIA_HEAD_KEY = 'mediaHeadKept';
    function mediaHeadKept(media, folder) {
      try {
        const v = (JSON.parse(store.get(MEDIA_HEAD_KEY) || '{}') || {})[media + '\n' + folder];
        return v && (v.gone || (v.it && v.it.media)) ? v : null;
      } catch (e) { return null; }
    }
    function mediaHeadKeep(media, folder, it) {
      let all = {};
      try { all = JSON.parse(store.get(MEDIA_HEAD_KEY) || '{}') || {}; } catch (e) {}
      const key = media + '\n' + folder;
      delete all[key];
      const work = typeof rmEntryKnown !== 'undefined' ? (rmEntryKnown.get(rmEntryKey(it.media, folder)) || {}).work : null;
      const { author, coverage, episodes, file, lines } = it;
      all[key] = { it: { media: it.media, author, coverage, episodes, file, lines }, rm: (work && work.file) || '' };
      const keys = Object.keys(all);
      keys.slice(0, Math.max(0, keys.length - 100)).forEach(k => { delete all[k]; });
      store.set(MEDIA_HEAD_KEY, JSON.stringify(all));
    }

    function mediaHeadGone(media, folder) {
      try {
        const all = JSON.parse(store.get(MEDIA_HEAD_KEY) || '{}') || {};
        const key = media + '\n' + folder;
        if (all[key] && all[key].gone) return;
        delete all[key];
        all[key] = { gone: true };
        store.set(MEDIA_HEAD_KEY, JSON.stringify(all));
      } catch (e) {}
    }
    function mediaHeadKeepPlace(media, folder, file) {
      try {
        const all = JSON.parse(store.get(MEDIA_HEAD_KEY) || '{}') || {};
        const v = all[media + '\n' + folder];
        if (!v || v.gone || v.rm === file) return;
        v.rm = file;
        store.set(MEDIA_HEAD_KEY, JSON.stringify(all));
      } catch (e) {}
    }

    function setMediaDetailMode(mode, quiet) {
      mediaDetailMode = mode === 'content' ? 'content' : 'title';
      store.set('mediaDetailMode', mediaDetailMode);
      document.querySelectorAll('#media-detail-seg .seg-btn').forEach(b => b.classList.toggle('active', b.dataset.mode === mediaDetailMode));
      const filterEl = document.getElementById('media-detail-filter');
      const formEl = document.getElementById('media-detail-form');
      if (filterEl) filterEl.hidden = mediaDetailMode !== 'title';
      if (formEl) formEl.hidden = mediaDetailMode !== 'content';
      fitDockedRow();
      if (quiet) return;
      if (mediaDetailMode === 'title') {
        if (mediaDetailCtrl) { mediaDetailCtrl.abort(); cancelServerSearch(); }
        mediaDetailGen++;
        stopSearchEta();
        document.getElementById('main-loading').style.display = 'none';
        mediaDetailContentActive = false;
        filterMediaDetailTitles(filterEl ? filterEl.value : '');
        if (filterEl) filterEl.focus();
      } else {
        const qEl = document.getElementById('media-detail-q');
        const qVal = mediaDetailQuery();
        if (qVal) {
          runMediaDetailContentSearch(qVal, mediaDetailNow());
        } else if (!episodesListShown()) {
          renderEpisodesList(mediaDetailFiles);
        }
        if (qEl) qEl.focus();
      }
      saveMediaState();
    }

    function onMediaDetailTitleInput() {
      const filterEl = document.getElementById('media-detail-filter');
      const qEl = document.getElementById('media-detail-q');
      if (filterEl && mediaDetailBar) mediaDetailBar.set({ q: filterEl.value });
      else if (filterEl && qEl) qEl.value = filterEl.value;
      filterMediaDetailTitles(filterEl ? filterEl.value : '');
      saveMediaState();
    }

    function filterMediaDetailTitles(rawNeedle) {
      const words = titleFilterWords(rawNeedle);
      if (!words.length) {
        if (!episodesListShown()) renderEpisodesList(mediaDetailFiles);
        return;
      }
      // An audiobook chapter by its own name or its volume's
      const matched = audioChapterItems(mediaDetailFiles).filter(it =>
        titleFilterMatch(words, ...nameFilterTexts(it.title), it.file, ...(it.volume_title ? nameFilterTexts(it.volume_title) : [])));
      if (!matched.length) {
        document.getElementById('results').innerHTML = `<div class="status-line" style="padding:2em;">${esc(t('media_none'))}</div>`;
        return;
      }
      renderEpisodesList(matched, rawNeedle.trim());
    }

    function onMediaDetailContentInput(input) {
      const filterEl = document.getElementById('media-detail-filter');
      // The whole search, chips and all
      if (filterEl) filterEl.value = mediaDetailQuery();
      if (!mediaDetailQuery() && mediaDetailContentActive) {
        clearMediaDetailContentSearch();
      }
    }

    // The 本文 search as sent: the bar's chips and words, else the box's text
    let mediaDetailBar = null;
    function mediaDetailQuery() {
      if (mediaDetailBar) return mediaDetailBar.params().q.trim();
      return (document.getElementById('media-detail-q')?.value || '').trim();
    }

    function mediaDetailOptions() {
      const exactEl = document.getElementById('media-detail-exact');
      const rubyEl = document.getElementById('media-detail-ruby-only');
      return { exact: !!(exactEl && exactEl.checked), rubyOnly: !!(rubyEl && rubyEl.checked) };
    }

    // The options as the bar holds them now: its 完全一致 and ルビのみ were written to the checkboxes only when
    // the search went, so a sort or the switch to 本文 before Enter searched without them
    function mediaDetailNow() {
      if (mediaDetailBar) { const p = mediaDetailBar.params(); setMediaDetailOptions(p.exact, p.ruby_only); }
      return mediaDetailOptions();
    }

    function setMediaDetailOptions(exact, rubyOnly) {
      for (const [id, on] of [['media-detail-exact', exact], ['media-detail-ruby-only', rubyOnly]]) {
        const cb = document.getElementById(id);
        const chip = document.getElementById(id + '-chip');
        if (cb) cb.checked = !!on;
        if (chip) chip.classList.toggle('on', !!on);
      }
    }

    function onMediaDetailOptionChange() {
      const opts = mediaDetailOptions();
      setMediaDetailOptions(opts.exact, opts.rubyOnly);
      const qVal = mediaDetailQuery();
      if (qVal) runMediaDetailContentSearch(qVal, opts);
    }

    function onMediaDetailContentSubmit(e) {
      e.preventDefault();
      if (isComposing || justConfirmed) return;
      if (mediaDetailBar) { const p = mediaDetailBar.sync(); setMediaDetailOptions(p.exact, p.ruby_only); }
      const qVal = mediaDetailQuery();
      if (!qVal) {
        clearMediaDetailContentSearch();
        return;
      }
      runMediaDetailContentSearch(qVal, mediaDetailOptions());
    }

    function clearMediaDetailContentSearch() {
      if (mediaDetailCtrl) { mediaDetailCtrl.abort(); cancelServerSearch(); }
      mediaDetailGen++;
      stopSearchEta();
      document.getElementById('main-loading').style.display = 'none';
      mediaDetailContentActive = false;
      renderEpisodesList(mediaDetailFiles);
      saveMediaState();
    }

    const MEDIA_DETAIL_PAGE = 500;
    let mediaDetailSentinelObs = null;

    function appendMediaDetailMatches(results, q, sort) {
      const container = document.getElementById('results');
      // 時系列の逆順: the episodes from the last, each one's lines as the server sent them (from its last)
      const back = sort === 'chrono_desc';
      const order = new Map(mediaDetailFiles.map((it, i) => [it.file, i]));
      const byFile = new Map();
      for (const r of results) {
        if (!byFile.has(r.file)) byFile.set(r.file, []);
        byFile.get(r.file).push(r);
      }
      for (const [fileKey, rows] of byFile) {
        const safeFile = encodeURIComponent(fileKey);
        let card = [...container.querySelectorAll('.episode-card')].find(c => c.dataset.file === safeFile);
        if (!card) {
          const item = mediaDetailFiles[order.get(fileKey)] || { file: fileKey, title: (rows[0] && rows[0].title) || fileKey };
          const fileHash = btoa(unescape(encodeURIComponent(fileKey))).substring(0, 32).replace(/=/g, '');
          const tpl = document.createElement('template');
          tpl.innerHTML = `
            <div class="card episode-card" id="ep-card-${fileHash}" data-file="${safeFile}">
                ${episodeHeaderHTML(item)}
                <div class="episode-content"></div>
            </div>`.trim();
          card = tpl.content.firstChild;
          // A file the title's list lacks goes last, in either order
          const idx = order.has(fileKey) ? order.get(fileKey) : back ? -1 : Infinity;
          const next = [...container.querySelectorAll('.episode-card')].find(c => {
            const j = order.get(decodeURIComponent(c.dataset.file));
            return back ? (j === undefined ? -1 : j) < idx : (j === undefined ? Infinity : j) > idx;
          });
          container.insertBefore(card, next || container.querySelector('.md-tail, .md-sentinel'));
        }
        card.querySelector('.episode-content').insertAdjacentHTML('beforeend', renderBrowseLinesHTML(rows, true));
      }
    }

    const mediaDetailHitRows = new Map();
    const ICON_GOTO = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M15 10l5 5-5 5"/><path d="M4 4v7a4 4 0 0 0 4 4h12"/></svg>';
    function mediaGotoButtonHTML(r) {
      if (!r.file || !r.rowid) return '';
      mediaDetailHitRows.set(String(r.rowid), r);
      const label = esc(t('media_goto_line'));
      return `<button type="button" class="icon-btn media-goto" data-goto-row="${esc(String(r.rowid))}" aria-label="${label}" title="${label}">${ICON_GOTO}</button>`;
    }
    document.addEventListener('click', async e => {
      const btn = e.target.closest?.('.media-goto[data-goto-row]');
      if (!btn) return;
      e.preventDefault();
      e.stopPropagation();
      const row = mediaDetailHitRows.get(btn.dataset.gotoRow);
      if (!row || btn.disabled) return;
      btn.disabled = true;
      let got = {};
      try { got = await readerAtUrl(row); } catch (err) {}
      btn.disabled = false;
      if (got.busy) { btn.closest('.episode-line')?.insertAdjacentHTML('afterend', busyLine('0.4em 0')); return; }
      if (!got.url) { lineOpenFailed(btn); return; }
      saveMediaState();
      window.location.href = got.url;
    });

    function addMediaDetailSentinel(qs, offset, gen) {
      const container = document.getElementById('results');
      const sentinel = document.createElement('div');
      sentinel.className = 'md-sentinel';
      sentinel.innerHTML = '<div class="spinner" style="margin:20px auto;"></div>';
      container.insertBefore(sentinel, container.querySelector('.md-tail'));
      if (mediaDetailSentinelObs) mediaDetailSentinelObs.disconnect();
      mediaDetailSentinelObs = new IntersectionObserver(async (entries) => {
        if (!entries.some(e => e.isIntersecting)) return;
        mediaDetailSentinelObs.disconnect();
        const next = new URLSearchParams(qs);
        next.set('offset', String(offset));
        serverSearchInFlight++;
        try {
          const res = await fetch(apiSearchUrl(next.toString()), { signal: mediaDetailCtrl.signal });
          if (res.status === 499) return;
          const data = await okJson(res);
          if (gen !== mediaDetailGen || data.aborted) return;
          if (data.busy) { sentinel.innerHTML = busyLine('1em'); return; }
          sentinel.remove();
          appendMediaDetailMatches(data.results || [], qs.get('q'), qs.get('sort'));
          if (data.has_more) addMediaDetailSentinel(qs, offset + MEDIA_DETAIL_PAGE, gen);
        } catch (e) {
          if (e.name !== 'AbortError' && gen === mediaDetailGen) {
            sentinel.innerHTML = e.busy ? busyLine('1em') : `<div class="error-text" style="padding:1em;">${esc(t('error'))}</div>`;
          }
        } finally {
          serverSearchInFlight = Math.max(0, serverSearchInFlight - 1);
        }
      }, { rootMargin: '800px 0px 800px 0px' });
      mediaDetailSentinelObs.observe(sentinel);
    }

    async function runMediaDetailContentSearch(q, { exact = false, rubyOnly = false } = {}) {
      if (mediaDetailSentinelObs) mediaDetailSentinelObs.disconnect();
      if (mediaDetailCtrl) { mediaDetailCtrl.abort(); cancelServerSearch(0); }
      mediaDetailCtrl = new AbortController();
      store.del('aobana_last_search');
      const gen = ++mediaDetailGen;
      const resultsContainer = document.getElementById('results'), loading = document.getElementById('main-loading');
      const answered = emptyIfSlow(!mediaRestoring && !!resultsContainer.firstElementChild && loading.style.display !== 'flex',
        () => gen === mediaDetailGen, () => { resultsContainer.innerHTML = ''; loading.style.display = 'flex'; });
      const qs = new URLSearchParams({
        q,
        origin: 'media',
        folder: mediaDetailFolder,
        media: mediaDetailMedia,
        sort: mediaContentSort(),
        limit: String(MEDIA_DETAIL_PAGE),
        offset: '0',
      });
      if (exact) qs.set('exact', 'on');
      if (rubyOnly) qs.set('ruby_only', 'on');
      startSearchEta(qs.toString(), gen, () => mediaDetailGen);
      serverSearchInFlight++;
      try {
        const res = await fetch(apiSearchUrl(qs.toString()), { signal: mediaDetailCtrl.signal });
        if (res.status === 499) return;
        const data = await okJson(res);
        if (gen !== mediaDetailGen || data.aborted) return;
        if (data.busy) { resultsContainer.innerHTML = busyLine('2em'); return; }
        mediaDetailContentActive = true;
        mediaDetailHitRows.clear();
        const note = readingStarNote(data);
        resultsContainer.innerHTML = note ? `<p class="reading-note">${esc(note)}</p>` : '';
        if (!(data.results || []).length) {
          resultsContainer.insertAdjacentHTML('beforeend', `<div class="status-line" style="padding:2em;">${esc(t('no_results'))}</div>`);
          saveMediaState();
          return;
        }
        hasMoreResults = false;
        if (loadMoreObserver) loadMoreObserver.disconnect();
        appendMediaDetailMatches(data.results, q, qs.get('sort'));
        resultsContainer.insertAdjacentHTML('beforeend', '<div class="md-tail" style="height: 4em; width: 100%;"></div>');
        if (data.has_more) addMediaDetailSentinel(qs, MEDIA_DETAIL_PAGE, gen);
        saveMediaState();
      } catch (e) {
        if (e.name !== 'AbortError' && gen === mediaDetailGen) {
          resultsContainer.innerHTML = e.busy ? busyLine('2em') : `<div class="error-text" style="padding:1em;">${esc(t('error'))}</div>`;
        }
      } finally {
        serverSearchInFlight = Math.max(0, serverSearchInFlight - 1);
        answered();
        if (gen === mediaDetailGen) {
          stopSearchEta();
          loading.style.display = 'none';
        }
      }
    }

    function episodeHeaderHTML(item, mark = '') {
      const safeFile = encodeURIComponent(item.file);
      const readBtn = rmSupportsMedia(mediaDetailMedia)
        ? `<button type="button" class="rm-row-btn" data-file="${safeFile}" onclick="event.stopPropagation(); rmOpenFromRow(this)" title="${esc(t('rm_from_here'))}" aria-label="${esc(t('rm_from_here'))}">${rmBookSvg()}</button>`
        : '';
      const meta = item.chapter ? [item.chapter.time, playLength(item.chapter.seconds)].filter(Boolean).join(' · ') : '';
      return `<div class="episode-header" data-file="${safeFile}" onclick="expandEpisode(this)">
                    <div class="episode-title">${markName(item.title, mark)}</div>
                    ${item.lines === 0 ? `<span class="muted">${esc(t('media_no_dialogue'))}</span>` : ''}
                    ${meta ? `<span class="episode-meta">${esc(meta)}</span>` : ''}
                    ${readBtn}
                    ${mediaDetailMedia === 'epub' ? '' : revealIconHTML(mediaDetailMedia, item.chapter ? item.chapter.book : item.file)}
                    <div class="episode-toggle-icon">▼</div>
                </div>`;
    }

    // How long a chapter plays: 「11 分」, 「2 時間 28 分」
    function playLength(seconds) {
      if (!(seconds > 0)) return '';
      if (seconds < 60) return t('est_sec');
      const m = Math.round(seconds / 60);
      return m < 60 ? t('est_min', { n: m }) : t('est_hour', { h: Math.floor(m / 60), m: m % 60 });
    }

    // An audiobook's volumes fold as a show's seasons do, and each chapter with text is a row that opens
    // its own lines. A title of one volume shows its chapters with no fold; a volume of one unnamed
    // chapter stays one row; a chapter with no text (タイトル, 奥付) is left out.
    // A volume's fold says its own name: the page's title already names the series
    function volumeName(title) {
      const lead = (mediaDetailFolder || '') + '｜';
      return title && title.startsWith(lead) && title.length > lead.length ? title.slice(lead.length) : title;
    }
    function audioChapterItems(list) {
      const books = list.filter(it => Array.isArray(it.chapters));
      if (!books.length) return list;
      const out = [];
      list.forEach((vol, order) => {
        const chs = (vol.chapters || []).filter(c => c.lines > 0 && c.first_rowid != null);
        if (!Array.isArray(vol.chapters) || !chs.length || (chs.length === 1 && !chs[0].title)) {
          out.push({ ...vol, order, chapters: undefined });
          return;
        }
        for (const c of chs) {
          out.push({
            file: vol.file + String.fromCharCode(92) + c.chapter, title: c.title, lines: c.lines, volume_title: vol.title,
            chapter: { book: vol.file, time: c.time, seconds: c.seconds, first: c.first_rowid },
            ...(books.length > 1 ? { subtitle_group: { kind: 'volume', label: vol.file, title: volumeName(vol.title), order } } : {}),
          });
        }
      });
      return out;
    }

    // The whole list is on the page as it was drawn: タイトル and 本文 swap over it without drawing it
    // again (1,091 cards took 0.2 s and their layout as long, at every press)
    let episodesListDrawn = null;
    const EPISODES_PAGE = 500;
    let episodesPageObs = null;
    // Draws the rows not drawn yet, before a row is looked for by its file
    let episodesDrawRest = () => {};
    function episodesListShown() {
      const c = document.getElementById('results');
      return !!episodesListDrawn && episodesListDrawn.files === mediaDetailFiles && c.firstElementChild === episodesListDrawn.first;
    }

    function renderEpisodesList(filesList, filtering = false) {
      const whole = filesList === mediaDetailFiles && !filtering;
      filesList = audioChapterItems(filesList);
      const resultsContainer = document.getElementById('results');
      // `filtering` is the title filter's text when one is typed, marked in each title
      const mark = typeof filtering === 'string' ? filtering : '';
      function episodeHTML(item) {
         const fileHash = btoa(unescape(encodeURIComponent(item.file))).substring(0, 32).replace(/=/g, '');
         return `
            <div class="card episode-card${item.chapter ? ' chapter-card' : ''} collapsed" id="ep-card-${fileHash}${item.chapter ? '-' + item.file.split(String.fromCharCode(92)).pop() : ''}">
                ${episodeHeaderHTML(item, mark)}
                <div class="episode-content"></div>
            </div>`;
      }
      const root = { entries: [], folders: new Map(), count: 0 };
      for (const item of filesList) {
        let node = root;
        const group = item.subtitle_group || (item.book_folder && { kind: 'book', label: item.book_folder });
        const nameParts = group && group.kind !== 'other' ? [group.label] : [];
        for (const name of nameParts) {
          if (!node.folders.has(name)) {
            const key = ['book', 'volume', 'series'].includes(group.kind) ? group.kind + ':' + name : group.kind + ':' + group.order;
            const shown = group.kind === 'season' ? t('group_season', { n: seasonNumber(group.order) })
              : group.kind === 'movie' ? t('group_movie') : group.kind === 'ova' ? t('group_ova')
              : group.kind === 'special' ? t('group_special') : group.kind === 'volume' ? group.title : name;
            const child = { name: shown, key, order: group.order, book: group.kind === 'book' || group.kind === 'volume', entries: [], folders: new Map(), count: 0 };
            node.folders.set(name, child);
            node.entries.push(child);
          }
          node = node.folders.get(name);
          node.count++;
        }
        node.entries.push(item);
      }
      const singleGroup = root.entries.filter(entry => entry.entries).length === 1;
      function entryHTML(entry) {
        return folderHTML({ entries: [entry] });
      }
      function folderHTML(node) {
        return node.entries.sort((a, b) => (a.order ?? 1003) - (b.order ?? 1003)).map(entry => {
          if (!entry.entries) return episodeHTML(entry);
          const open = filtering || (mediaGroupState.has(entry.key) ? mediaGroupState.get(entry.key) : singleGroup);
          if (!filtering) mediaGroupState.set(entry.key, open);
          return `<details class="media-subfolder" data-group="${esc(entry.key)}" ${open ? 'open' : ''}>
            <summary><span class="media-subfolder-arrow" aria-hidden="true">▸</span><span>${esc(entry.name)}</span>
              <span class="media-subfolder-count">${esc(t(entry.book ? 'stat_chaps' : 'stat_eps', { n: fmt(entry.count) }))}</span></summary>
            <div class="media-subfolder-content">${folderHTML(entry)}</div></details>`;
        }).join('');
      }
      // The rows are drawn EPISODES_PAGE cards at a time as the list scrolls, as 本文's matches are: a
      // work of 1,091 files laid all of them out at once and scrolled with a lag. A closed folder counts as
      // one row, its cards are not laid out.
      root.entries.sort((a, b) => (a.order ?? 1003) - (b.order ?? 1003));
      const pages = [];
      let page = [], cards = 0;
      for (const entry of root.entries) {
        page.push(entry);
        cards += entry.entries && (filtering || mediaGroupState.get(entry.key) || (!mediaGroupState.has(entry.key) && singleGroup)) ? entry.count : 1;
        if (cards >= EPISODES_PAGE) { pages.push(page); page = []; cards = 0; }
      }
      if (page.length || !pages.length) pages.push(page);
      if (episodesPageObs) episodesPageObs.disconnect();
      const watchGroups = box => {
        if (!filtering) box.querySelectorAll('.media-subfolder').forEach(group => {
          group.addEventListener('toggle', () => {
            if (!group.isConnected) return;
            mediaGroupState.set(group.dataset.group, group.open);
            saveMediaState();
          });
        });
      };
      const sentinel = '<div class="episodes-more" aria-hidden="true"></div>';
      resultsContainer.innerHTML = pages[0].map(entryHTML).join('') + (pages.length > 1 ? sentinel : '')
        + '<div style="height: 4em; width: 100%;"></div>';
      watchGroups(resultsContainer);
      let next = 1;
      const drawNext = () => {
        const more = resultsContainer.querySelector(':scope > .episodes-more');
        if (!more || next >= pages.length) return false;
        const box = document.createElement('div');
        box.innerHTML = pages[next++].map(entryHTML).join('');
        watchGroups(box);
        more.before(...box.childNodes);
        if (next >= pages.length) { more.remove(); if (episodesPageObs) episodesPageObs.disconnect(); }
        return true;
      };
      episodesDrawRest = () => { while (drawNext()); };
      const more = resultsContainer.querySelector(':scope > .episodes-more');
      if (more) {
        episodesPageObs = new IntersectionObserver(seen => { if (seen.some(e => e.isIntersecting)) drawNext(); }, { rootMargin: '0px 0px 2000px 0px' });
        episodesPageObs.observe(more);
      }
      hasMoreResults = false;
      if (loadMoreObserver) loadMoreObserver.disconnect();
      episodesListDrawn = whole ? { files: mediaDetailFiles, first: resultsContainer.firstElementChild } : null;
    }

    async function expandEpisode(header, start = 0) {
       const fileEnc = header.dataset.file;
       const card = header.parentElement;
       const content = card.querySelector('.episode-content');

       if (card.classList.contains('collapsed')) {
           card.classList.remove('collapsed');

           if (content.innerHTML.trim() === '') {
               waitHtml(content, '<div class="spinner" style="margin-top:20px; margin-bottom:20px;"></div>');
               const folder = PARAMS.get('folder');
               const media = PARAMS.get('media') || 'all';
               try {
                   const response = await fetch(apiSearchUrl(`folder=${encodeURIComponent(folder)}&file=${fileEnc}&media=${encodeURIComponent(media)}&sort=chrono&limit=500&offset=${start}&voice=1`));
                   const data = await response.json();
                   if (data.busy) { content.innerHTML = busyLine('1.5em'); card.dataset.busy = '1'; return; }
                   if (!response.ok || data.aborted) throw new Error('Episode request failed');
                   content.innerHTML = (data.results || []).length ? renderBrowseLinesHTML(data.results)
                       : `<div class="status-line" style="padding:1.5em;">${esc(t('media_no_dialogue'))}</div>`;
                   card.dataset.start = String(start);
                   if (start > 0) {
                       content.insertAdjacentHTML('afterbegin', `<div class="ep-sentinel-up" data-file="${fileEnc}" data-offset="${start}" style="height:1px;"></div>`);
                       epUpObserver.observe(content.firstElementChild);
                   }
                   if (data.has_more) {
                       const sentinelHtml = `<div class="ep-sentinel" data-file="${fileEnc}" data-offset="${start + 500}" style="height:1px;"></div>`;
                       content.insertAdjacentHTML('beforeend', sentinelHtml);
                       const sentinel = content.querySelector('.ep-sentinel');
                       if (sentinel) epSentinelObserver.observe(sentinel);
                   }
               } catch(e) {
                   // Emptied when closed, as a busy answer is, so opening it again reads it
                   card.dataset.failed = '1';
                   if (!isCancel(e)) content.innerHTML = `<div class="error-text" style="padding:1em;">${esc(t('error'))}</div>`;
               }
           }
           saveMediaState();
       } else {
           card.classList.add('collapsed');
           if (card.dataset.busy || card.dataset.failed) { delete card.dataset.busy; delete card.dataset.failed; content.innerHTML = ''; }
           saveMediaState();
       }
    }

    async function loadMoreEpisodeSentinel(sentinel, fileEnc, offset) {
       if (!sentinel.isConnected || sentinel.dataset.loading) return;
       sentinel.dataset.loading = '1';
       const content = sentinel.parentElement;
       const folder = PARAMS.get('folder');
       const media = PARAMS.get('media') || 'all';
       try {
           sentinel.innerHTML = `<div class="status-line" style="padding:1.5em;">${esc(t('loading'))}</div>`;
           const response = await fetch(apiSearchUrl(`folder=${encodeURIComponent(folder)}&file=${fileEnc}&media=${encodeURIComponent(media)}&sort=chrono&limit=500&offset=${offset}&voice=1`));
           const data = await response.json();
           if (data.busy) { sentinel.innerHTML = busyLine('1.5em'); delete sentinel.dataset.loading; return; }
           if (!response.ok || data.aborted) throw new Error('Episode request failed');
           sentinel.remove();
           content.insertAdjacentHTML('beforeend', renderBrowseLinesHTML(data.results || []));
           if (data.has_more) {
               const sentinelHtml = `<div class="ep-sentinel" data-file="${fileEnc}" data-offset="${offset + 500}" style="height:1px;"></div>`;
               content.insertAdjacentHTML('beforeend', sentinelHtml);
               const newSentinel = content.querySelector('.ep-sentinel:last-child');
               if (newSentinel) epSentinelObserver.observe(newSentinel);
           }
           saveMediaState();
       } catch(e) {
           // Said, and free to be asked again: a flag left set made every later call return at once
           delete sentinel.dataset.loading;
           if (!isCancel(e) && sentinel.isConnected) sentinel.innerHTML = `<div class="error-text" style="padding:1em;">${esc(t('error'))}</div>`;
       }
    }

    // Media's tab tapped while open: to the page's real top, in one glide like every other tab's. An episode or
    // file opened at a line has lines above it not loaded yet: they are asked for at once, each load put above
    // without moving the screen, and the glide aims at where the top will be (the lines left, at the height of
    // those shown). It waits at a mark, a third of the way down the screen, only while its lines have not come.
    // What stops it, and what does not: app.js#slideToTop.
    function mediaToTop() {
      const UP = '#results .ep-sentinel-up, #results .custom-sentinel-up';
      const asked = new WeakMap();
      let waiting = null;
      slideToTop(() => {
        const y = window.scrollY, now = performance.now();
        // Every mark above counts, a closed episode's too (kept, hidden): the nearest one is where to wait
        let floor = 0, marks = 0, left = 0;
        for (const el of document.querySelectorAll(UP)) {
          if (el.offsetParent === null) continue;
          const top = el.getBoundingClientRect().top + y;
          if (top >= y + window.innerHeight) continue;
          marks++;
          floor = Math.max(floor, Math.floor(top - window.innerHeight / 3));
          if (!el.classList.contains('ep-sentinel-up')) continue;
          const box = el.parentElement, shown = box.querySelectorAll('.episode-line').length;
          left += (parseInt(el.dataset.offset, 10) || 0) * (shown ? box.getBoundingClientRect().height / shown : 40);
          // Asked again at most every half second: a busy server answers at once
          if (!el.dataset.loading && !(now - (asked.get(el) || -1e9) < 500)) { asked.set(el, now); loadEarlierLines(el); }
        }
        if (!marks) return y < 1 ? null : 0;
        if (Math.abs(y - floor) >= 1) waiting = null;
        // A load that never comes (an index run holding the database, an error) leaves the page there
        else if (waiting === null) waiting = now;
        else if (now - waiting > 10000) return null;
        return { to: -left, hold: floor };
      });
    }

    async function loadEarlierLines(sentinel) {
       if (!sentinel.isConnected || sentinel.dataset.loading) return;
       sentinel.dataset.loading = '1';
       const content = sentinel.parentElement, card = content.parentElement;
       const end = parseInt(sentinel.dataset.offset, 10), from = Math.max(0, end - 500);
       const folder = PARAMS.get('folder');
       const media = PARAMS.get('media') || 'all';
       try {
           const response = await fetch(apiSearchUrl(`folder=${encodeURIComponent(folder)}&file=${sentinel.dataset.file}&media=${encodeURIComponent(media)}&sort=chrono&limit=${end - from}&offset=${from}&voice=1`));
           const data = await response.json();
           if (data.busy || !response.ok || data.aborted) { delete sentinel.dataset.loading; return; }
           epUpObserver.unobserve(sentinel);
           const box = document.createElement('div');
           box.innerHTML = (from > 0 ? `<div class="ep-sentinel-up" data-file="${sentinel.dataset.file}" data-offset="${from}" style="height:1px;"></div>` : '')
               + renderBrowseLinesHTML(data.results || []);
           // A manga page that runs across the join keeps one page mark
           let anchor = sentinel.nextElementSibling;
           const marks = box.querySelectorAll('.page-mark');
           const twice = anchor && anchor.classList.contains('page-mark') && marks.length && marks[marks.length - 1].textContent === anchor.textContent;
           const keep = twice ? anchor.nextElementSibling : anchor;
           const before = keep ? keep.getBoundingClientRect().top : 0;
           if (twice) anchor.remove();
           const first = box.firstElementChild;
           sentinel.replaceWith(...box.childNodes);
           card.dataset.start = String(from);
           if (keep) window.scrollBy(0, keep.getBoundingClientRect().top - before);
           if (from > 0 && first && first.classList.contains('ep-sentinel-up')) epUpObserver.observe(first);
           saveMediaState();
       } catch (e) { delete sentinel.dataset.loading; }
    }

    // An audiobook chapter's name opens Reading mode at that chapter, as a look, as a manga page label does
    function chapterLabel(r) {
      const name = nameHtml(r.chapter);
      if (!r.file || r.chapter_no == null || typeof rmSupportsMedia !== 'function' || !rmSupportsMedia('audio')) return name;
      return `<a class="page-link" role="button" tabindex="0" data-file="${esc(r.file)}" data-chapter="${Number(r.chapter_no)}" onclick="openChapterInReader(this, event)" onkeydown="if(event.key==='Enter'||event.key===' ')openChapterInReader(this, event)" title="${esc(t('chapter_open'))}">${name}</a>`;
    }
    function openChapterInReader(el, event) {
      if (event) { event.preventDefault(); event.stopPropagation(); }
      if (!mediaDetailFolder || !el.dataset.file) return;
      const file = el.dataset.file + String.fromCharCode(92) + el.dataset.chapter;
      openReadingMode({ media: 'audio', folder: mediaDetailFolder, file, explicitStart: true, peek: true });
    }

    // hits: a 本文 search's lines, each with Go to this sentence (left of copy audio where it has one)
    function renderBrowseLinesHTML(results, hits = false) {
        let linesHtml = '';
        let page = null;
        let chapter = null;
        // A paired book's chapter: each line its audiobook says has a ▶, and the others keep
        // its room, so the text stays in line
        const voiced = results.some(r => r.voice);
        results.forEach(r => {
            // An audiobook's line: its chapter's name where the chapter begins, ▶, which plays on to the chapter's end, and copy audio at its end as a voiced Custom line has
            if (r.media_type === 'audio') {
                if (r.chapter_no !== chapter) {
                    chapter = r.chapter_no;
                    if (r.chapter) linesHtml += `<div class="page-mark">${chapterLabel(r)} · ${esc(r.time || '')}</div>`;
                }
                const copy = audioCopyButton(r, 'icon-btn');
                const go = hits ? mediaGotoButtonHTML(r) : '';
                linesHtml += `
              <div class="episode-line audiobook-line" data-rowid="${r.rowid}">
                  ${audioButton(r, false, null, {chapter: r.chapter_no})}<span class="main-sentence">${ownMarkHTML(r)}${r.display_line}</span>${copy || go ? `<div class="actions-box">${go}${copy}</div>` : ''}
              </div>`;
                return;
            }
            if (r.page && r.page !== page) {
                page = r.page;
                linesHtml += `<div class="page-mark">${pageLabel({...r, media_type: 'manga'})}</div>`;
            }
            const go = hits ? mediaGotoButtonHTML(r) : '';
            linesHtml += `
              <div class="episode-line${voiced ? ' book-voice-line' : ''}" data-rowid="${r.rowid}">
                  ${voiced ? audioButton(r) || '<span class="audio-play-gap" aria-hidden="true"></span>' : ''}<span class="main-sentence">${r.display_line}</span>${go ? `<div class="actions-box">${go}</div>` : ''}
              </div>`;
        });
        return linesHtml;
    }
