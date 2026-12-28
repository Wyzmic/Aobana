    function mediaTabFilter() {
      const m = store.get('mediaTabFilter');
      return MEDIAS.includes(m) ? m : MEDIAS[0];
    }
    const MEDIA_TAB_FILTER = mediaTabFilter();
    const mediaTabUnfiltered = () => MEDIAS.length === 1 || mediaTabFilter() === 'all';

    function statPills(it) {
      // Sorted by known words, the row shows them in place of its files and lines
      if (it.coverage !== undefined) return coveragePills(it.coverage);
      if (customShaped(it.media)) {
        return `${it.file ? '' : `<span class="stat-pill secondary">${esc(t('custom_files', { n: fmt(it.episodes) }))}</span>`}<span class="stat-pill">${esc(t('stat_lines', { n: fmt(it.lines) }))}</span>`;
      }
      if (it.media === 'audio') {
        return `<span class="stat-pill secondary">${esc(t('stat_vols', { n: fmt(it.episodes) }))}</span>
                <span class="stat-pill">${esc(t('stat_sents', { n: fmt(it.lines) }))}</span>`;
      }
      if (it.media === 'manga') {
        return `<span class="stat-pill secondary">${esc(t('stat_vols', { n: fmt(it.episodes) }))}</span>
                <span class="stat-pill">${esc(t('stat_lines', { n: fmt(it.lines) }))}</span>`;
      }
      if (it.media === 'epub') {
        return `<span class="stat-pill secondary">${esc(t('stat_chaps', { n: fmt(it.episodes) }))}</span>
                <span class="stat-pill">${esc(t('stat_sents', { n: fmt(it.lines) }))}</span>`;
      }
      return `<span class="stat-pill secondary">${esc(t('stat_eps', { n: fmt(it.episodes) }))}</span>
              <span class="stat-pill">${esc(t('stat_lines', { n: fmt(it.lines) }))}</span>`;
    }

    function coveragePills(c) {
      const pct = v => v == null ? '—' : Number(v).toFixed(1);
      const title = esc(t('coverage_title'));
      if (!c || c.known == null) return `<span class="stat-pill" title="${title}">${esc(t('stat_known', { n: '—' }))}</span>`;
      return `<span class="stat-pill" title="${title}">${esc(t('stat_known', { n: pct(c.known) }))}</span>
              <span class="stat-pill secondary" title="${title}">${esc(t('stat_i0', { n: pct(c.i0) }))}</span>
              <span class="stat-pill secondary" title="${title}">${esc(t('stat_i1', { n: pct(c.i1) }))}</span>`;
    }

    const MEDIA_STATE = 'aobana_last_media';
    const MEDIA_LIST_STATE = 'aobana_media_list';
    const MEDIA_ENTRY = 'aobana_media_entry:';
    const MEDIA_ENTRIES = 'aobana_media_entries';
    const MEDIA_ENTRY_KEEP = 100;
    let mediaEntryListed = '';
    function mediaEntryId() {
      const s = (history.state && typeof history.state === 'object') ? history.state : {};
      if (s.mediaEntry) return String(s.mediaEntry);
      const id = String(s.aobanaSeq || Date.now());
      try { history.replaceState({ ...s, mediaEntry: id }, ''); } catch (e) {}
      return id;
    }
    function saveMediaEntry(state) {
      const id = mediaEntryId();
      try {
        if (mediaEntryListed !== id) {
          let ids = JSON.parse(sessionStorage.getItem(MEDIA_ENTRIES) || '[]');
          ids = (Array.isArray(ids) ? ids : []).filter(v => v !== id);
          ids.push(id);
          while (ids.length > MEDIA_ENTRY_KEEP) sessionStorage.removeItem(MEDIA_ENTRY + ids.shift());
          sessionStorage.setItem(MEDIA_ENTRIES, JSON.stringify(ids));
          mediaEntryListed = id;
        }
        sessionStorage.setItem(MEDIA_ENTRY + id, JSON.stringify({ ...state, url: mediaUrl(), page: mediaPageKey() }));
      } catch (e) {}
    }
    // Where Back, Forward, a reload or the path bar's ← and → put this page back, for its first frame
    // (app.js#goToKeptPlace); a Custom file and a page reopening Reading mode keep their own boot
    function mediaKeptY() {
      if (mediaFresh) return 0;
      // A Custom page's own place (custom.js), unless it opens at a line, or opens Reading mode again
      if (PARAMS.get('folder') && customShaped(PARAMS.get('media'))) {
        if (PARAMS.get('at') || PARAMS.get('at_note')) return 0;
        let c = readMediaEntry();
        if (!c) try { c = JSON.parse(sessionStorage.getItem('aobana_custom:' + mediaUrl()) || 'null'); } catch (e) {}
        if (!c || (c.q && !keepsSearch())) return 0;
        let reading = false;
        try { reading = sessionStorage.getItem('aobana_rm_open') === '1'; } catch (e) {}
        return c.reader && reading ? 0 : c.y > 0 ? c.y : 0;
      }
      let kept = readMediaEntry();
      // The list opened from the bar comes back where it was left too, unless it held a search (initMediaTab)
      if (!kept && !PARAMS.get('folder')) {
        try { kept = JSON.parse(sessionStorage.getItem(MEDIA_LIST_STATE) || 'null'); } catch (e) {}
        if (kept && !keepsSearch() && (kept.q || kept.hits)) kept = null;
      }
      // A work page come back to from the bar, as initMediaDetail puts it back: the first frame stands there,
      // the bar stuck (it showed at the top, floating, then jumped)
      if (!kept && PARAMS.get('folder')) {
        const st = readMediaState();
        if (st && st.url === mediaUrl()) kept = st;
      }
      return kept && !kept.reader && kept.y > 0 ? kept.y : 0;
    }
    // Back, Forward or reload: what this very page showed. The path bar's ← or →: the last visit to it in this tab
    let mediaEntryKept;
    function readMediaEntry() {
      if (mediaEntryKept === undefined) mediaEntryKept = findMediaEntry();
      return mediaEntryKept;
    }
    function findMediaEntry() {
      const s = (history.state && typeof history.state === 'object') ? history.state : {};
      if (mediaFresh || !keepsSearch()) return null;
      const url = mediaUrl(), page = mediaPageKey();
      const mine = v => v && (v.page ? v.page === page : v.url === url) ? { ...v, url } : null;
      try {
        if (s.mediaEntry) return mine(JSON.parse(sessionStorage.getItem(MEDIA_ENTRY + s.mediaEntry) || 'null'));
        if (!mediaReturned) return null;
        const ids = JSON.parse(sessionStorage.getItem(MEDIA_ENTRIES) || '[]');
        for (let i = ids.length - 1; i >= 0; i--) {
          const v = mine(JSON.parse(sessionStorage.getItem(MEDIA_ENTRY + ids[i]) || 'null'));
          if (v) return v;
        }
      } catch (e) {}
      return null;
    }
    // The page an address shows, however it is written: a list row opens a Custom category
    // without custom_path, its folders' ← with it; a file's custom_return only says where ← goes.
    function mediaPageKey() {
      const p = new URLSearchParams(location.search), folder = p.get('folder');
      if (!folder) return 'list';
      if (customShaped(p.get('media'))) return [p.get('media'), folder, p.get('custom_path') ?? folder, p.get('custom_file') ?? ''].join('\n');
      return ['title', p.get('media') || 'all', folder].join('\n');
    }
    // Pressed ← or →: the page it opens comes back as it was left, as with Back. A part of the path opens it clean.
    const MEDIA_RETURN = 'aobana_media_return';
    const mediaReturned = (() => {
      let to = null;
      try { to = sessionStorage.getItem(MEDIA_RETURN); sessionStorage.removeItem(MEDIA_RETURN); } catch (e) {}
      return !!to && to === location.pathname + location.search;
    })();
    // The page's own name in the path, tapped: the page opened again as new, with nothing kept from before
    // (no search, no open chapter, no place), at its top
    const MEDIA_FRESH = 'aobana_media_fresh';
    const mediaFresh = (() => {
      let to = null;
      try { to = sessionStorage.getItem(MEDIA_FRESH); sessionStorage.removeItem(MEDIA_FRESH); } catch (e) {}
      return !!to && to === location.pathname + location.search;
    })();
    document.addEventListener('click', e => {
      const a = e.target.closest && e.target.closest('.path-bar a.path-here');
      if (!a || e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
      e.preventDefault();
      const here = location.pathname + location.search;
      try { sessionStorage.setItem(MEDIA_FRESH, here); } catch (err) {}
      location.assign(here);
    });
    document.addEventListener('click', e => {
      const a = e.target.closest && e.target.closest('.path-bar a.path-back');
      if (!a || e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
      try { sessionStorage.setItem(MEDIA_RETURN, a.pathname + a.search); } catch (err) {}
    });
    if (TAB === 'media' && 'scrollRestoration' in history) history.scrollRestoration = 'manual';
    let mediaRestoring = false;
    let mediaDetailFiles = [];
    const mediaGroupState = new Map();
    let mediaDetailFolder = '';
    let mediaDetailMedia = 'all';
    let mediaDetailMode = store.get('mediaDetailMode') === 'content' ? 'content' : 'title';
    let mediaDetailContentActive = false;
    let mediaDetailCtrl = null;
    let mediaDetailGen = 0;
    function mediaUrl() { return window.location.pathname + window.location.search; }
    function readMediaState() {
      try { const v = JSON.parse(store.get(MEDIA_STATE) || 'null'); return v && typeof v.url === 'string' ? v : null; }
      catch (e) { return null; }
    }
    function saveMediaState(opts = {}) {
      if (customShaped(PARAMS.get('media')) && PARAMS.get('folder')) {
        // A Custom page keeps its own state (custom.js), the open reader with it.
        if (typeof customSaveState === 'function') customSaveState(opts);
        return;
      }
      if (TAB !== 'media' || mediaRestoring) return;
      if (!opts.keepEntryReader && document.documentElement.classList.contains('rm-leaving')) return;
      if (!PARAMS.get('folder')) {
        const opts = mediaListOptions();
        // The medium and the sort of the list shown, not what another tab has picked since
        const shown = mediaAsked.gen === mediaGen ? mediaAsked.params : null;
        const listState = { url: mediaUrl(), q: document.getElementById('media-filter')?.value || '',
          // With one medium on there is nothing to choose: 全て is not lost once more are on again
          media: MEDIAS.length === 1 ? null : shown?.get('media') || mediaTabFilter(), sort: (!mediaHitsQ && shown?.get('sort')) || mediaSort(), loaded: mediaOffset, y: Math.round(window.scrollY),
          at: mediaListAnchor(), mode: mediaListMode, hits: mediaHitsQ, exact: opts.exact, ruby_only: opts.rubyOnly };
        try { sessionStorage.setItem(MEDIA_LIST_STATE, JSON.stringify(listState)); } catch (e) {}
        saveMediaEntry(listState);
        store.set(MEDIA_STATE, JSON.stringify({ url: mediaUrl(), open: [], y: listState.y }));
        return;
      }
      const filterEl = document.getElementById('media-detail-filter');
      const qEl = document.getElementById('media-detail-q');
      if (mediaDetailMode === 'content' && mediaDetailContentActive && qEl && mediaDetailQuery()) {
        const opts = mediaDetailOptions();
        const hits = {
          url: mediaUrl(), mode: 'content', q: mediaDetailQuery(), exact: opts.exact, ruby_only: opts.rubyOnly,
          open: [], y: Math.round(window.scrollY), at: mediaAnchor()
        };
        store.set(MEDIA_STATE, JSON.stringify(hits));
        saveMediaEntry(hits);
        return;
      }
      const open = [];
      document.querySelectorAll('#results .episode-card:not(.collapsed)').forEach(card => {
        const h = card.querySelector('.episode-header');
        const loaded = card.querySelectorAll('.episode-line').length;
        if (h && loaded) open.push({ file: h.dataset.file, loaded, start: parseInt(card.dataset.start || '0', 10) });
      });
      const titleQ = (mediaDetailMode === 'title' && filterEl) ? filterEl.value.trim() : '';
      const reader = opts.keepEntryReader || (typeof rmCurrentRecipe === 'function' ? rmCurrentRecipe() : null);
      const basePage = {
        url: mediaUrl(), mode: mediaDetailMode, q: titleQ, open,
        groups: [...mediaGroupState], y: Math.round(window.scrollY), at: mediaAnchor(),
      };
      const entryPage = reader ? { ...basePage, reader } : basePage;
      store.set(MEDIA_STATE, JSON.stringify(opts.keepEntryReader ? basePage : entryPage));
      saveMediaEntry(entryPage);
    }
    function mediaTopHit(below = 0) {
      const bar = document.querySelector('.topbar');
      const slot = bar && bar.querySelector('.topbar-path');
      const probeY = Math.max(0, bar ? bar.getBoundingClientRect().bottom : 0, slot && slot.offsetHeight ? slot.getBoundingClientRect().bottom : 0) + 8;
      return document.elementFromPoint(Math.round(window.innerWidth / 2), probeY + below);
    }
    function mediaAnchor() {
      const hit = mediaTopHit();
      const group = hit && hit.closest('.media-subfolder > summary');
      if (group) return { group: group.parentElement.dataset.group, dy: Math.round(group.getBoundingClientRect().top) };
      const el = hit && hit.closest('.episode-line, .episode-header');
      const card = el && el.closest('.episode-card');
      if (!card) return null;
      const header = card.querySelector('.episode-header');
      const idx = el.classList.contains('episode-line') ? [...card.querySelectorAll('.episode-line')].indexOf(el) : -1;
      return { file: header.dataset.file, idx, dy: Math.round(el.getBoundingClientRect().top) };
    }
    function scrollToMediaAnchor(state) {
      if (state.y === 0) { window.scrollTo(0, 0); return; }
      const at = state.at;
      if (at && at.group) {
        episodesDrawRest();
        const group = [...document.querySelectorAll('.media-subfolder')].find(g => g.dataset.group === at.group);
        if (group) {
          const summary = group.querySelector(':scope > summary');
          summary.scrollIntoView({ block: 'start' });
          window.scrollBy(0, summary.getBoundingClientRect().top - at.dy);
          return;
        }
      }
      if (at && at.file) episodesDrawRest();
      const header = at && [...document.querySelectorAll('#results .episode-header')].find(h => h.dataset.file === at.file);
      const el = header && (at.idx < 0 ? header : header.parentElement.querySelectorAll('.episode-line')[at.idx]);
      if (!el) { window.scrollTo(0, state.y || 0); return; }
      el.scrollIntoView({ block: 'start' });
      window.scrollBy(0, el.getBoundingClientRect().top - at.dy);
    }
    // Set again once the cards near it are drawn, which gives them their height: the cards above it moved it by
    // several cards on a reload (the 13th episode came back as the 19th)
    async function placeMediaAnchor(state) {
      for (let i = 0; i < 3; i++) {
        if (i) await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
        const y = window.scrollY;
        scrollToMediaAnchor(state);
        placeTopbarNow();
        if (i && Math.abs(window.scrollY - y) < 1) break;
      }
    }
    let mediaScrollQueued = false;
    window.addEventListener('scroll', () => {
      if (TAB !== 'media' || mediaScrollQueued) return;
      mediaScrollQueued = true;
      setTimeout(() => { mediaScrollQueued = false; saveMediaState(); }, 300);
    }, { passive: true });

    // A Media page keeps the line at the top of the screen through a width change, a phone turned or the
    // window resized (before, a line at 452 px went 3,326 px above the screen). The lines above it
    // change height with the width and nothing holds the page (overflow-anchor: none, app.css), so the line
    // is noted as the page scrolls and put back after the width changes; then held while the cards near it
    // take their new height, until the reader scrolls, taps or presses a key, or 1.5 s pass.
    let widthAnchor = null, widthNoteQueued = false, widthNoteLate = 0, widthHold = null;
    // The top edge the reader sees: the bar, and the docked path and search rows under it while they show.
    // A phone hides them scrolling down and a wide screen shows them, so a phone turned covers or uncovers
    // the lines under the bar (before, the line held went under the rows shown in landscape).
    function mediaShownEdge() {
      const bar = document.querySelector('.topbar');
      if (!bar) return 0;
      const slot = bar.querySelector('.topbar-path');
      const shown = slot && slot.offsetHeight && bar.classList.contains('has-path') && !bar.classList.contains('dock-away');
      return Math.max(0, bar.getBoundingClientRect().bottom, shown ? slot.getBoundingClientRect().bottom : 0);
    }
    // The first line at or just under that edge, and its distance from it: Custom's lines have gaps between them
    function widthAnchorHere() {
      if (window.scrollY <= 0) return null;
      const edge = mediaShownEdge();
      for (let below = 0; below <= 120; below += 12) {
        const hit = document.elementFromPoint(Math.round(window.innerWidth / 2), edge + 8 + below);
        const el = hit && hit.closest('.episode-line, .episode-header, .media-subfolder > summary, .media-row');
        if (el) return { el, dy: el.getBoundingClientRect().top - edge };
      }
      return null;
    }
    function noteWidthAnchor() {
      widthNoteQueued = false;
      if (widthHold || (typeof isReadingModeOpen === 'function' && isReadingModeOpen())) return;
      widthAnchor = { w: window.innerWidth, at: widthAnchorHere() };
    }
    // Noted each frame of a scroll and once more when it stops, as the docked rows slide away as it goes;
    // and when the page's lines come or go with no scroll (a Custom file drawn after its jump)
    const noteWidthAnchorLate = () => { clearTimeout(widthNoteLate); widthNoteLate = setTimeout(noteWidthAnchor, 250); };
    window.addEventListener('scroll', () => {
      if (TAB !== 'media') return;
      noteWidthAnchorLate();
      if (widthNoteQueued) return;
      widthNoteQueued = true;
      requestAnimationFrame(noteWidthAnchor);
    }, { passive: true });
    if (TAB === 'media') document.addEventListener('DOMContentLoaded', () => new ResizeObserver(noteWidthAnchorLate).observe(document.body));
    window.addEventListener('resize', () => {
      if (TAB !== 'media' || !widthAnchor || window.innerWidth === widthAnchor.w) return;
      if (!widthAnchor.at || (typeof isReadingModeOpen === 'function' && isReadingModeOpen())) { widthAnchor.w = window.innerWidth; return; }
      const at = widthAnchor.at;
      const put = () => {
        if (!at.el.isConnected) return;
        window.scrollBy(0, at.el.getBoundingClientRect().top - (mediaShownEdge() + at.dy));
        // The page's own scroll: the docked rows stay as they are (search.js dockKeep)
        if (typeof dockKeep === 'function') dockKeep();
      };
      put();
      if (widthHold) { widthHold.until = performance.now() + 1500; return; }
      const evs = ['wheel', 'touchstart', 'pointerdown', 'keydown'];
      const sized = new ResizeObserver(() => { if (widthHold && !widthHold.stop) put(); });
      widthHold = { until: performance.now() + 1500, stop: false };
      const halt = () => { if (widthHold) widthHold.stop = true; };
      const end = () => {
        sized.disconnect();
        evs.forEach(ev => window.removeEventListener(ev, halt, true));
        widthHold = null;
        widthAnchor = { w: window.innerWidth, at: widthAnchorHere() };
      };
      sized.observe(document.getElementById('results') || document.body);
      evs.forEach(ev => window.addEventListener(ev, halt, { capture: true, passive: true }));
      const settle = now => {
        if (!widthHold || widthHold.stop || now > widthHold.until) return end();
        put();
        requestAnimationFrame(settle);
      };
      requestAnimationFrame(settle);
    });

    async function restoreMediaState(state) {
      mediaRestoring = true;
      try {
        mediaGroupState.clear();
        for (const pair of state.groups || []) {
          if (Array.isArray(pair) && typeof pair[0] === 'string') mediaGroupState.set(pair[0], !!pair[1]);
        }
        renderEpisodesList(mediaDetailFiles);
        if (state.mode === 'title' || state.mode === 'content') {
          setMediaDetailMode(state.mode, true);
        }
        if (state.mode === 'content' && state.q) {
          const qEl = document.getElementById('media-detail-q');
          const filterEl = document.getElementById('media-detail-filter');
          if (mediaDetailBar) mediaDetailBar.set({ q: state.q, exact: state.exact, ruby_only: state.ruby_only });
          else if (qEl) qEl.value = state.q;
          if (filterEl) filterEl.value = mediaDetailQuery();
          setMediaDetailOptions(state.exact, state.ruby_only);
          await runMediaDetailContentSearch(state.q, mediaDetailOptions());
          await placeMediaAnchor(state);
          return;
        }
        if (state.mode === 'title' && state.q) {
          const filterEl = document.getElementById('media-detail-filter');
          const qEl = document.getElementById('media-detail-q');
          if (qEl) qEl.value = state.q;
          if (filterEl) {
            filterEl.value = state.q;
            filterMediaDetailTitles(state.q);
          }
        }
        if ((state.open || []).length) episodesDrawRest();
        for (const o of state.open || []) {
          const header = [...document.querySelectorAll('#results .episode-header')].find(h => h.dataset.file === o.file);
          if (!header) continue;
          await expandEpisode(header, o.start || 0);
          const content = header.parentElement.querySelector('.episode-content');
          while (content.querySelectorAll('.episode-line').length < o.loaded) {
            const sentinel = content.querySelector('.ep-sentinel');
            if (!sentinel) break;
            epSentinelObserver.unobserve(sentinel);
            const before = content.querySelectorAll('.episode-line').length;
            await loadMoreEpisodeSentinel(sentinel, sentinel.dataset.file, parseInt(sentinel.dataset.offset, 10));
            // A page that failed or found the library busy added no line: left to the scroll, not asked again at once
            if (content.querySelectorAll('.episode-line').length <= before) {
              if (sentinel.isConnected) epSentinelObserver.observe(sentinel);
              break;
            }
          }
        }
        await placeMediaAnchor(state);
        if (state.reader && state.reader.media && typeof openReadingMode === 'function' && rmSupportsMedia(state.reader.media)) {
          await openReadingMode({ ...state.reader, fromRestore: true });
        }
      } finally {
        mediaRestoring = false;
        document.documentElement.classList.remove('rm-booting');
      }
    }
    // Forward from a Search or Saved page may restore this work's page from BFCache: reopen the reader
    window.addEventListener('pageshow', e => {
      if (!e.persisted || TAB !== 'media' || !PARAMS.get('folder')) return;
      if (typeof isReadingModeOpen === 'function' && isReadingModeOpen()) return;
      const entry = findMediaEntry();
      if (entry && entry.reader && entry.reader.media && typeof openReadingMode === 'function' && rmSupportsMedia(entry.reader.media)) {
        openReadingMode({ ...entry.reader, fromRestore: true });
      }
    });

    function keepsSearch() {
      if (mediaReturned) return true;
      const nav = performance.getEntriesByType ? performance.getEntriesByType('navigation')[0] : null;
      return !nav || nav.type === 'back_forward' || nav.type === 'reload';
    }
    function withoutSearch(state) {
      if (!state.q) return state;
      return { ...state, q: '', open: state.mode === 'content' ? [] : (state.open || []), y: 0, at: null };
    }
    function handleMediaTabClick(e) {
      if (TAB === 'media') return;
      const last = readMediaState();
      if (last) {
        e.preventDefault();
        window.location.href = last.url;
      }
    }

    // 「まもなく完了」 shows for 2 s once the time left is under 2 s; a line still running then says at
    // once that it takes longer. key: the line's own name, so each line keeps its own clock; a line
    // not asked for 5 s starts again
    const etaSoon = new Map();
    function fmtEta(sec, key = '') {
      if (sec == null) return '';
      if (sec < 2) {
        const now = Date.now(), was = etaSoon.get(key);
        const since = was && now - was.last < 5000 ? was.since : now;
        etaSoon.set(key, { since, last: now });
        return t(now - since >= 1900 ? 'eta_longer' : 'eta_soon');
      }
      etaSoon.delete(key);
      const s = Math.ceil(sec);
      if (s < 60) return t('eta_left', { t: t('eta_s', { n: s }) });
      const m = Math.floor(s / 60), r = s % 60;
      return t('eta_left', { t: r && m < 10 ? t('eta_ms', { m, s: r }) : t('eta_m', { m: Math.round(s / 60) }) });
    }

    const MEDIA_PAGE = '500';
    const MEDIA_SORTS = ['name', 'read_desc', 'known_desc', 'known_asc', 'parts_desc', 'parts_asc', 'lines_desc', 'lines_asc'];
    // Easiest and hardest need known words, as the i+1 menu does
    const isKnownSort = v => v === 'known_desc' || v === 'known_asc';
    function mediaSort() {
      const v = store.get('mediaSort', 'name');
      return MEDIA_SORTS.includes(v) && (KNOWN.available || !isKnownSort(v)) ? v : 'name';
    }
    // 易しい順 and 難しい順 in every folder too, a folder's figures the sum of its files'
    const CUSTOM_SORTS = ['default', ...MEDIA_SORTS];
    function customSort() {
      const v = store.get('customSort', 'default');
      return CUSTOM_SORTS.includes(v) && (KNOWN.available || !isKnownSort(v)) ? v : 'default';
    }
    function mediaSortLabel(v) { return t('media_sort_' + v); }
    let mediaPartsVary = true;
    let mediaSortFor = '';
    let mediaGen = 0, mediaCtrl = null, mediaOffset = 0, mediaHasMore = false, mediaBusy = false;
    let mediaMoreObserver = null, mediaFilterTimer = null, mediaInnerTimer = null;
    // What the list on screen was asked with. Its later pages ask the same: the medium and the sort are the
    // browser's, and another tab may have changed them since
    let mediaAsked = { gen: -1, params: null };
    function mediaListAsk(make) {
      if (mediaAsked.gen !== mediaGen) mediaAsked = { gen: mediaGen, params: make() };
      const params = new URLSearchParams(mediaAsked.params);
      params.set('offset', String(mediaOffset));
      return params;
    }
    // A list left before its first page came, shown again by Safari as it was: nothing is loading any more
    window.addEventListener('pageshow', e => {
      if (e.persisted && TAB === 'media' && !PARAMS.get('folder') && !mediaOffset && document.querySelector('#media-list .status-line, #media-list:empty')) loadMediaPage(true);
    });
    let mediaListMode = store.get('mediaListMode') === 'content' ? 'content' : 'title';
    let mediaHitsQ = '', mediaBar = null;
    // The sorts a 本文 search in Media offers (the list, a title, a Custom folder or file): 時系列順 and its reverse.
    // The Search tab keeps every sort and the i+n marks
    const MEDIA_CONTENT_SORTS = ['chrono', 'chrono_desc'];
    const mediaContentSorts = () => MEDIA_CONTENT_SORTS;
    function mediaContentSort() {
      const v = store.get('mediaContentSort');
      return mediaContentSorts().includes(v) ? v : 'chrono';
    }
    function drawMediaContentSort(el, onChange) {
      makeDropdown(el, {
        options: mediaContentSorts().map(v => ({ value: v, label: t('sort_' + v), pre: sortIcon(v) })),
        value: mediaContentSort(), title: t('sort_title'),
        onChange: v => { store.set('mediaContentSort', v); drawMediaContentSort(el, onChange); mediaListTop(); onChange(v); },
      });
    }
    // A 本文 search asked for while another list is shown keeps that list, at its top, until its answer is drawn;
    // an answer slower than 0.4 s empties it and shows the loading line, as on the Search tab. `current`: this
    // search is still the newest. Returns what stops the wait
    function emptyIfSlow(shown, current, empty) {
      if (!shown) { empty(); return () => {}; }
      mediaListTop();
      const timer = setTimeout(() => { if (current()) empty(); }, 400);
      return () => clearTimeout(timer);
    }
    const mediaHitRows = new Map();

    async function fetchMedia(params, signal, onWait) {
      for (;;) {
        await whenShown(signal, true);
        const r = await fetch('/api/media?' + params.toString(), { signal });
        if (r.status !== 202) return okJson(r);
        const st = await r.json();
        if (onWait) onWait(st);
        if (st.requires_index || st.requires_tables) await whenShown(signal, false);
        else await new Promise(res => setTimeout(res, 700));
      }
    }

    function whenShown(signal, now) {
      return new Promise((resolve, reject) => {
        if (now && !document.hidden) return resolve();
        const stop = () => { document.removeEventListener('visibilitychange', seen); };
        const seen = () => { if (!document.hidden) { stop(); resolve(); } };
        document.addEventListener('visibilitychange', seen);
        if (signal) signal.addEventListener('abort', () => { stop(); reject(new DOMException('Aborted', 'AbortError')); }, { once: true });
      });
    }

    function mediaRowHtml(it, mark = '') {
      const p = new URLSearchParams({ tab: 'media', folder: it.folder, media: it.media });
      // A Custom category of one file under its own name opens the file
      const href = it.file ? customUrl(it.folder, '', it.file, undefined, it.media) : '/?' + p.toString();
      return `<a class="media-row" href="${esc(href)}" draggable="false">
          <span class="media-kind ${it.media}">${esc(t('kind_' + it.media))}</span>
          <span class="media-names">
            <div class="media-name">${markName(it.folder, mark)}</div>
            ${it.author ? `<div class="media-author">${markTitle(it.author, mark)}</div>` : ''}
          </span>
          <span class="media-stats">${statPills(it)}</span>
        </a>`;
    }

    function mediaInnerHtml(it, mark = '') {
      const href = customShaped(it.media) ? customUrl(it.folder, it.path, it.inner === 'file' ? it.file : undefined, undefined, it.media)
        : '/?' + new URLSearchParams({ tab: 'media', folder: it.folder, media: it.media, at_file: it.file });
      // The work's name leads an episode's or chapter's title; the line under it names the work
      const cut = it.title.indexOf(it.folder + '｜');
      const name = cut >= 0 ? it.title.slice(cut + it.folder.length + 1) : it.title;
      return `<a class="media-row media-inner" href="${esc(href)}" data-key="${esc(['inner', it.media, it.inner, it.path || it.file].join(':'))}" draggable="false">
          <span class="media-kind ${it.media}">${esc(t('kind_' + it.media))}</span>
          <span class="media-names">
            <div class="media-name">${markName(name || it.title, mark)}</div>
            <div class="media-author">${markTitle([it.folder, ...it.trail].join(' › '), mark)}</div>
          </span>
          ${it.inner === 'folder' ? `<span class="media-stats"><span class="stat-pill">${esc(t('custom_folder'))}</span></span>` : ''}
        </a>`;
    }

    async function loadMediaPage(reset, quiet) {
      if (reset) {
        mediaGen++;
        clearTimeout(mediaInnerTimer);
        clearTimeout(coverageTimer);
        if (mediaCtrl) mediaCtrl.abort();
        cancelServerSearch(0);
        stopSearchEta();
        document.getElementById('main-loading').style.display = 'none';
        mediaOffset = 0; mediaHasMore = false; mediaBusy = false;
      }
      if (mediaBusy) return;
      if (mediaHitsQ) return loadMediaHits();
      mediaBusy = true;
      const gen = mediaGen;
      mediaCtrl = new AbortController();
      const params = mediaListAsk(() => new URLSearchParams({ media: mediaTabFilter(),
        q: (document.getElementById('media-filter').value || '').trim(), limit: MEDIA_PAGE, sort: mediaSort() }));
      const needle = params.get('q');
      const listEl = document.getElementById('media-list');
      const moreEl = document.getElementById('media-more');
      // Not while asking again for the names inside the works: the wait line stays (it flickered)
      if (!quiet && !mediaOffset && !listEl.firstElementChild) {
        waitHtml(listEl, `<div class="status-line" style="padding:2em;text-align:center;">${esc(t('loading'))}</div>`);
      }
      let data;
      try {
        [data] = await Promise.all([fetchMedia(params, mediaCtrl.signal, st => {
          if (gen !== mediaGen || mediaOffset) return;
          listEl.innerHTML = `<div class="status-line" style="padding:2em;text-align:center;">${esc(t('media_preparing'))}…` +
            `<div class="load-eta">${esc(st.requires_index ? t('media_index_needed') : st.requires_tables ? t('media_tables_needed') : st.remaining == null ? t('duration_unknown') : fmtEta(st.remaining, 'media'))}</div></div>`;
        }), NAME_READY]);
      } catch (e) {
        if (e.name !== 'AbortError' && gen === mediaGen) {
          // A later page that fails keeps the rows above it: its line goes where that page would have
          const pad = mediaOffset ? '1em' : '2em';
          const line = e.busy ? busyLine(pad) : `<div class="status-line error-text" style="padding:${pad};">${esc(t('load_failed'))}</div>`;
          if (mediaOffset) moreEl.innerHTML = line;
          else listEl.innerHTML = line;
        }
        if (gen === mediaGen) mediaBusy = false;
        return;
      }
      if (gen !== mediaGen) return;
      mediaBusy = false;
      if (!mediaOffset) {
        // Above the list: the databases' folder that is not there, or the damaged ones it leaves out
        document.getElementById('media-trouble')?.remove();
        const trouble = data.db_dir_missing ? t('db_dir_missing', { path: data.db_dir_missing })
          : data.unreadable ? t('media_unreadable', { list: data.unreadable.map(m => t('set_media_' + (MEDIA_KIND[m] || m))).join(t('outdated_sep')) }) : '';
        // The media whose lines are damaged: listed, but with no share of known words to sort by
        const uncounted = ((data.coverage && data.coverage.unreadable) || []).filter(m => !(data.unreadable || []).includes(m));
        const lines = [trouble, uncounted.length && t('media_uncounted', { list: uncounted.map(m => t('set_media_' + (MEDIA_KIND[m] || m))).join(t('outdated_sep')) })].filter(Boolean);
        if (lines.length) listEl.insertAdjacentHTML('beforebegin', `<div class="notice warn" id="media-trouble" role="status">${lines.map(line => esc(line)).join('<br>')}</div>`);
        if (data.db_dir_missing) {
          listEl.innerHTML = '<div class="status-line"></div>';
          listEl.hidden = true; moreEl.textContent = '';
          return;
        }
      }
      if (!mediaOffset && !needle && !data.total && mediaTabUnfiltered()) {
        document.getElementById('media-body').hidden = true;
        document.getElementById('media-empty').hidden = false;
        return;
      }
      showMediaSummary(data);
      if (!mediaOffset && (!!data.parts_vary !== mediaPartsVary || mediaSortFor !== mediaTabFilter())) { mediaPartsVary = !!data.parts_vary; initMediaSort(); }
      const head = `<div class="media-inner-head">${esc(t('media_inner_head'))}</div>`;
      const unreadHead = `<div class="media-inner-head">${esc(t('media_unread_head'))}</div>`;
      const html = data.items.map((it, i) => (data.unread_from != null && mediaOffset + i === data.unread_from && !it.inner ? unreadHead : '')
        + (mediaOffset + i === data.works && it.inner ? head : '')
        + (it.inner ? mediaInnerHtml(it, needle) : mediaRowHtml(it, needle))).join('');
      const none = `<div class="status-line" style="padding:2em;">${esc(t('media_none'))}</div>`;
      if (!mediaOffset) {
        listEl.hidden = !html && !!data.inner_pending;
        // Nothing found is said only once the names inside the works are searched too
        listEl.innerHTML = html || (data.inner_pending ? '' : none);
      } else if (html) {
        listEl.insertAdjacentHTML('beforeend', html);
      } else if (!listEl.firstElementChild && !data.inner_pending) {
        listEl.innerHTML = none;
      }
      mediaOffset += data.items.length;
      mediaHasMore = data.has_more;
      moreEl.textContent = mediaHasMore ? t('loading') : '';
      if (mediaHasMore && !mediaRestoring) watchMediaEnd();
      showMediaInnerWait(data, gen);
      if (mediaOffset === data.items.length) watchCoverage(data.coverage, gen);
    }

    let coverageTimer = null;
    function watchCoverage(cov, gen) {
      clearTimeout(coverageTimer);
      const head = document.getElementById('media-coverage-wait');
      if (!cov || cov.ready || !cov.words) { if (head) head.remove(); return; }
      const text = t(cov.blocked ? 'coverage_wait_' + cov.blocked : 'coverage_counting');
      if (head) head.textContent = text;
      else document.getElementById('media-list').insertAdjacentHTML('afterbegin', `<div id="media-coverage-wait" class="media-inner-head">${esc(text)}</div>`);
      pollActivity();
      coverageTimer = setTimeout(async () => {
        if (gen !== mediaGen) return;
        const params = new URLSearchParams({ media: mediaTabFilter(), q: '', offset: '0', limit: '1', sort: mediaSort() });
        let st = null;
        try { st = await fetchMedia(params, mediaCtrl && mediaCtrl.signal); } catch (e) {
          if (gen !== mediaGen || (e && e.name === 'AbortError')) {
            document.getElementById('media-coverage-wait')?.remove();
            return;
          }
          coverageTimer = setTimeout(() => watchCoverage(cov, gen), 2000);
          return;
        }
        if (gen !== mediaGen) return;
        if (st && st.coverage && st.coverage.ready) loadMediaPage(true, true).then(saveMediaState);
        else watchCoverage(st && st.coverage, gen);
      }, 1000);
    }

    function showMediaInnerWait(data, gen) {
      clearTimeout(mediaInnerTimer);
      if (!data.inner_pending || mediaHasMore) return;
      const left = data.inner_pending.remaining;
      document.getElementById('media-more').innerHTML = `<div class="status-line" style="padding:1em;text-align:center;">${esc(t('media_inner_preparing'))}` +
        (left == null ? '' : `<div class="load-eta">${esc(fmtEta(left, 'media-inner'))}</div>`) + '</div>';
      mediaInnerTimer = setTimeout(() => { if (gen === mediaGen && !mediaBusy) loadMediaPage(false, true); }, 1500);
    }

    function showMediaSummary(data) {
      // Subtitles, books and manga answer under older names; every other medium under its own (a medium the
      // registry adds, too: its count was left out of the total)
      const counts = { subs: data.shows, epub: data.books, manga: data.manga };
      for (const m of MEDIAS_ON) if (!(m in counts)) counts[m] = data[m];
      const one = MEDIAS_ON.length === 1 ? MEDIAS_ON[0] : mediaTabFilter() === 'all' ? null : mediaTabFilter();
      const summary = one ? t('media_summary_' + one, { n: fmt(counts[one] || 0) })
        : [t('media_summary_total', { n: fmt(MEDIAS_ON.reduce((sum, m) => sum + (counts[m] || 0), 0)) }),
           ...MEDIAS_ON.map(m => t('media_summary_' + m, { n: fmt(counts[m] || 0) }))].join(' · ');
      document.getElementById('media-summary').textContent = summary;
    }

    function mediaHitHtml(r) {
      const media = r.media_type || 'subs';
      const key = media + ':' + r.rowid;
      mediaHitRows.set(key, r);
      const href = customShaped(media) ? customUrl(r.folder, r.folder, undefined, undefined, media) : '/?' + new URLSearchParams({ tab: 'media', folder: r.folder, media });
      // The page as text: pageLabel's link to the image would end the row's own link there
      const page = r.page ? ` · ${esc(t('page_n', { n: fmt(r.page) }))}` : '';
      const play = media === 'audio' || media === 'epub' ? audioButton(r) : '';
      return `<a class="media-row custom-hit" href="${esc(href)}" data-key="${esc(key)}" draggable="false">
          <span class="media-kind ${media}">${esc(t('kind_' + media))}</span>
          <span class="media-names"><div class="media-name">${nameHtml(r.title || r.folder)}${page}</div><div class="main-sentence">${play}${r.display_line}</div></span>
        </a>`;
    }

    async function loadMediaHits() {
      mediaBusy = true;
      const gen = mediaGen, first = !mediaOffset;
      mediaCtrl = new AbortController();
      const qs = mediaListAsk(() => {
        const opts = mediaListOptions();
        const p = new URLSearchParams({ q: mediaHitsQ, origin: 'media', media: mediaTabFilter(), sort: mediaContentSort(),
          limit: MEDIA_PAGE, voice: '1' });
        if (opts.exact) p.set('exact', 'on');
        if (opts.rubyOnly) p.set('ruby_only', 'on');
        return p;
      });
      const listEl = document.getElementById('media-list');
      const moreEl = document.getElementById('media-more');
      const loading = document.getElementById('main-loading');
      let answered = () => {};
      if (first) {
        store.del('aobana_last_search');
        answered = emptyIfSlow(!mediaRestoring && !listEl.hidden && !!listEl.firstElementChild, () => gen === mediaGen, () => {
          listEl.hidden = true;
          listEl.innerHTML = '';
          moreEl.textContent = '';
          loading.style.display = 'flex';
        });
        startSearchEta(qs.toString(), gen, () => mediaGen);
        fetchMedia(new URLSearchParams({ media: mediaTabFilter(), limit: '0' }), mediaCtrl.signal)
          .then(data => { if (gen === mediaGen && data.items) showMediaSummary(data); }).catch(() => {});
      }
      serverSearchInFlight++;
      try {
        const res = await fetch(apiSearchUrl(qs.toString()), { signal: mediaCtrl.signal });
        if (res.status === 499) return;
        const data = await okJson(res);
        if (gen !== mediaGen || data.aborted) return;
        listEl.hidden = false;
        if (data.busy) {
          if (first) listEl.innerHTML = busyLine('2em');
          else moreEl.innerHTML = busyLine('1em');
          return;
        }
        if (first) mediaHitRows.clear();
        const html = (data.results || []).map(mediaHitHtml).join('');
        const note = first ? readingStarNote(data) : '';
        if (first) listEl.innerHTML = (note ? `<p class="reading-note">${esc(note)}</p>` : '')
          + (html || `<div class="status-line" style="padding:2em;">${esc(t('no_results'))}</div>`);
        else listEl.insertAdjacentHTML('beforeend', html);
        mediaOffset += (data.results || []).length;
        mediaHasMore = !!data.has_more;
        moreEl.textContent = mediaHasMore ? t('loading') : '';
        if (mediaHasMore && !mediaRestoring) watchMediaEnd();
      } catch (e) {
        if (e.name !== 'AbortError' && gen === mediaGen) {
          listEl.hidden = false;
          if (e.busy) { if (first) listEl.innerHTML = busyLine('2em'); else moreEl.innerHTML = busyLine('1em'); }
          else if (first) listEl.innerHTML = `<div class="status-line error-text" style="padding:2em;">${esc(t('error'))}</div>`;
          else moreEl.textContent = t('error');
        }
      } finally {
        serverSearchInFlight = Math.max(0, serverSearchInFlight - 1);
        answered();
        if (gen === mediaGen) {
          mediaBusy = false;
          if (first) { stopSearchEta(); loading.style.display = 'none'; }
        }
      }
    }

    async function openMediaHit(e) {
      const a = e.target.closest('#media-list .custom-hit');
      if (!a || e.defaultPrevented || e.button !== 0 || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
      if (e.target.closest('button')) return;
      const row = mediaHitRows.get(a.dataset.key);
      if (!row) return;
      e.preventDefault();
      if (a.dataset.opening) return;
      a.dataset.opening = '1';
      let got = {};
      try { got = await readerAtUrl(row); } catch (err) {}
      delete a.dataset.opening;
      if (got.busy) { a.querySelector('.main-sentence')?.insertAdjacentHTML('afterend', busyLine('0.4em 0')); return; }
      window.location.href = got.url || a.href;
    }

    async function readerAtUrl(row) {
      const media = row.media_type || 'subs';
      const res = await fetch('/api/reader/at?' + new URLSearchParams({ media, file: row.file, rowid: String(row.rowid), text: row.line || '' }));
      if (await busyAnswer(res)) return { busy: true };
      const d = await res.json();
      if (!d || !d.status) return {};
      if (customShaped(media)) {
        const url = d.status === 'file_gone' ? customUrl(row.folder, row.folder, undefined, undefined, media) : customUrl(d.folder, d.path, d.file, undefined, media);
        return { url: url + (d.status === 'ok' ? `&at=${encodeURIComponent(d.rowid)}` : `&at_note=${d.status}`), place: d };
      }
      const p = new URLSearchParams({ tab: 'media', folder: d.folder, media });
      if (d.status !== 'file_gone') p.set('at_file', d.file);
      if (d.status === 'ok') { p.set('at', String(d.rowid)); p.set('at_offset', String(d.offset)); }
      else p.set('at_note', d.status);
      return { url: '/?' + p.toString(), place: d };
    }

    function watchMediaEnd() {
      const moreEl = document.getElementById('media-more');
      if (!mediaMoreObserver) {
        mediaMoreObserver = new IntersectionObserver(entries => {
          if (entries.some(e => e.isIntersecting) && mediaHasMore && !mediaBusy) loadMediaPage(false);
        }, { rootMargin: '800px 0px' });
      }
      mediaMoreObserver.unobserve(moreEl);
      mediaMoreObserver.observe(moreEl);
    }

    const mediaRowKey = el => el.dataset.key || el.getAttribute('href');
    function mediaListAnchor() {
      const bar = document.querySelector('.topbar');
      const edge = (bar ? bar.getBoundingClientRect().bottom : 0) + 8;
      const row = [...document.querySelectorAll('#media-list .media-row')].find(el => el.getBoundingClientRect().bottom > edge);
      return row ? { url: mediaRowKey(row), dy: row.getBoundingClientRect().top } : null;
    }
    function restoreMediaListScroll(state) {
      // A list left at its top opens at its top: at a narrower window the rows sit lower, and the
      // anchor scrolled past the header
      if (state.y === 0) { window.scrollTo(0, 0); return; }
      const row = state.at && [...document.querySelectorAll('#media-list .media-row')].find(el => mediaRowKey(el) === state.at.url);
      if (row) window.scrollTo({ top: window.scrollY + row.getBoundingClientRect().top - state.at.dy, behavior: 'instant' });
      else window.scrollTo(0, state.y || 0);
    }
    document.addEventListener('click', e => {
      if (TAB === 'media' && e.target.closest('#media-list .media-row')) saveMediaState();
    }, true);

    async function initMediaTab() {
      const folder = PARAMS.get('folder');
      const clean = !keepsSearch();
      // Read before anything this page saves can take its place
      readMediaEntry();
      // The list's own buttons and its 「これ以上ありません」 are no part of a work's page: hidden before the names it waits for are in
      if (folder) document.getElementById('media-body').hidden = true;
      // custom.js ends rm-booting once it knows whether Reading mode opens again
      if (folder && customShaped(PARAMS.get('media'))) return initCustomBrowser(folder, PARAMS.get('media'));
      if (folder) return initMediaDetail(folder, clean);
      document.documentElement.classList.remove('rm-booting');
      try { sessionStorage.removeItem('aobana_rm_open'); } catch (e) {}
      document.getElementById('media-list').before(document.getElementById('main-loading'));
      initMediaListSearch();
      watchDockRow(document.querySelector('#media-body .media-toolbar-wrap'));
      let prior = readMediaEntry();
      if (!prior) try { prior = JSON.parse(sessionStorage.getItem(MEDIA_LIST_STATE) || 'null'); } catch (e) {}
      // Opened by a click: the list without its search, at the top; its mode, chips, sort and media stay
      if (clean && prior && (prior.q || prior.hits)) prior = { ...prior, q: '', hits: '', loaded: 0, y: 0, at: null };
      mediaRestoring = true;
      try {
        if (prior) {
          document.getElementById('media-filter').value = prior.q || '';
          // The 本文 box as it was searched: its chips (search_bar.js), else the typed words
          if (mediaBar) mediaBar.set(prior.mode === 'content' && prior.hits ? { q: prior.hits, exact: prior.exact, ruby_only: prior.ruby_only } : { q: prior.q || '' });
          else document.getElementById('media-q').value = prior.q || '';
          store.set('mediaSort', prior.sort);
          if (prior.media && MEDIAS.length > 1) store.set('mediaTabFilter', prior.media);
          document.querySelectorAll('#media-seg .seg-btn').forEach(b => b.classList.toggle('active', b.dataset.media === mediaTabFilter()));
          if (prior.mode === 'title' || prior.mode === 'content') mediaListMode = prior.mode;
          mediaHitsQ = mediaListMode === 'content' ? (prior.hits || '') : '';
          setMediaListOptions(prior.exact, prior.ruby_only);
        }
        showMediaListMode();
        setTitle(t('tab_media'));
        initMediaSort();
        const firstPage = loadMediaPage(true);
        const restoreGen = mediaGen;
        await firstPage;
        while (prior && mediaGen === restoreGen && mediaHasMore && mediaOffset < prior.loaded) {
          const before = mediaOffset;
          await loadMediaPage(false);
          if (mediaOffset <= before) break;
        }
        if (prior && mediaGen === restoreGen) {
          if (document.fonts) await document.fonts.ready;
          await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
          if (mediaGen === restoreGen) {
            restoreMediaListScroll(prior);
            placeTopbarNow();
            await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
            if (mediaGen === restoreGen) { restoreMediaListScroll(prior); placeTopbarNow(); }
          }
        }
      } finally { mediaRestoring = false; }
      saveMediaState();
      if (mediaHasMore) watchMediaEnd();
    }
    function initMediaSort() {
      mediaSortFor = mediaTabFilter();
      const sorts = MEDIA_SORTS.filter(v => (mediaPartsVary || !v.startsWith('parts')) && (KNOWN.available || !isKnownSort(v)));
      makeDropdown(document.getElementById('media-sort'), {
        options: sorts.map(v => ({ value: v, label: mediaSortLabel(v) })),
        value: sorts.includes(mediaSort()) ? mediaSort() : 'name', title: t('media_sort_title'), icon: ICON_ROWS,
        onChange: v => { store.set('mediaSort', v); initMediaSort(); mediaListTop(); loadMediaPage(true).then(saveMediaState); },
      });
      // Its width decides what fits beside the box and the switch on a phone
      fitDockedRow();
    }

    function setMediaTabFilter(m) {
      store.set('mediaTabFilter', m);
      document.querySelectorAll('#media-seg .seg-btn').forEach(b => b.classList.toggle('active', b.dataset.media === m));
      mediaListTop();
      loadMediaPage(true).then(saveMediaState);
    }
    function mediaListTop() { window.scrollTo({ top: 0, behavior: 'instant' }); }

    function onMediaFilterInput() {
      const q = document.getElementById('media-q'), val = document.getElementById('media-filter').value;
      // The 本文 bar takes the text whole, its chips with it, as a Custom folder's does
      if (mediaBar) mediaBar.set({ q: val }); else if (q) q.value = val;
      clearTimeout(mediaFilterTimer);
      mediaFilterTimer = setTimeout(() => loadMediaPage(true).then(saveMediaState), 150);
    }

    function initMediaListSearch() {
      const form = document.getElementById('media-form'), q = document.getElementById('media-q');
      document.querySelectorAll('#media-mode .seg-btn').forEach(b => { b.onclick = () => setMediaListMode(b.dataset.mode); });
      document.getElementById('media-list').addEventListener('click', openMediaHit);
      q.addEventListener('compositionstart', () => { isComposing = true; });
      q.addEventListener('compositionend', () => { isComposing = false; justConfirmed = true; setTimeout(() => { justConfirmed = false; }, 60); });
      q.addEventListener('keydown', e => { if (e.key === 'Enter' && (e.isComposing || e.keyCode === 229 || isComposing || justConfirmed)) e.preventDefault(); });
      // The search bar's chips and menu, as on the Search tab: 完全一致 and ルビのみ move into its menu
      mediaBar = initSearchBar({ form, draft: q, id: 'media-sb', exactEl: document.getElementById('media-exact'),
        rubyEl: document.getElementById('media-ruby-only'), mediaRuby: true, noteAfter: form.closest('.media-toolbar') || form,
        submit: p => { setMediaListOptions(p.exact, p.ruby_only); runMediaHits(p.q.trim()); } });
      if (mediaBar) form.classList.add('sb-form');
      // 本文's own sort, the Search tab's without おすすめ and ランダム, kept apart from it
      const sortBox = document.createElement('div');
      sortBox.id = 'media-csort'; sortBox.className = 'media-csort';
      form.appendChild(sortBox);
      drawMediaContentSort(sortBox, () => { if (mediaHitsQ) runMediaHits(mediaHitsQ); });
      const shownQ = () => (mediaBar ? mediaBar.params().q : q.value).trim();
      q.addEventListener('input', () => {
        // The whole search, chips and all, as タイトル's text
        document.getElementById('media-filter').value = shownQ();
        // An emptied box, chips and all, shows the works again
        if (!shownQ() && mediaHitsQ && !isComposing) runMediaHits('');
      });
      form.onsubmit = e => {
        e.preventDefault();
        if (isComposing || justConfirmed) return;
        if (!mediaBar) { runMediaHits(q.value.trim()); return; }
        const p = mediaBar.sync(); setMediaListOptions(p.exact, p.ruby_only); runMediaHits(p.q.trim());
      };
      form.querySelectorAll('input[type=checkbox]').forEach(el => {
        el.onchange = () => {
          el.closest('.exact-chip').classList.toggle('on', el.checked);
          if (q.value.trim()) runMediaHits(q.value.trim()); else saveMediaState();
        };
      });
    }
    function runMediaHits(text) {
      mediaHitsQ = text;
      mediaListTop();
      loadMediaPage(true).then(saveMediaState);
    }
    function showMediaListMode() {
      const title = mediaListMode === 'title';
      document.getElementById('media-filter').hidden = !title;
      document.getElementById('media-form').hidden = title;
      document.getElementById('media-sort').hidden = !title;
      document.querySelectorAll('#media-mode .seg-btn').forEach(b => b.classList.toggle('active', b.dataset.mode === mediaListMode));
      fitDockedRow();
    }
    function setMediaListMode(mode) {
      if (mode === mediaListMode) return;
      mediaListMode = mode === 'content' ? 'content' : 'title';
      store.set('mediaListMode', mediaListMode);
      showMediaListMode();
      const box = document.getElementById(mediaListMode === 'title' ? 'media-filter' : 'media-q');
      box.focus();
      // 本文 searches its bar, chips and all, as its own search button does
      const p = mediaListMode === 'content' && mediaBar ? mediaBar.params() : null;
      if (p) setMediaListOptions(p.exact, p.ruby_only);
      const text = (p ? p.q : box.value).trim();
      // Nothing typed and no hits shown: the same list in either mode, nothing to load again
      if (!text && !mediaHitsQ) { saveMediaState(); return; }
      if (mediaListMode === 'title') { mediaHitsQ = ''; mediaListTop(); loadMediaPage(true).then(saveMediaState); }
      else runMediaHits(text);
    }
    function mediaListOptions() {
      return { exact: !!document.getElementById('media-exact')?.checked, rubyOnly: !!document.getElementById('media-ruby-only')?.checked };
    }
    function setMediaListOptions(exact, rubyOnly) {
      for (const [id, on] of [['media-exact', exact], ['media-ruby-only', rubyOnly]]) {
        const cb = document.getElementById(id);
        if (!cb) continue;
        cb.checked = !!on;
        cb.closest('.exact-chip').classList.toggle('on', !!on);
      }
    }

    function mediaPathBar(crumbs, backHref, reveal = '') {
      const parts = crumbs.map((c, i) => i < crumbs.length - 1
        ? `<a class="path-part" href="${esc(c.href)}" draggable="false">${esc(c.label)}</a>`
        : `<span class="path-current"><a class="path-part path-here" href="${esc(mediaUrl())}" draggable="false" aria-current="page">${esc(c.label)}</a><span class="path-reveal">${reveal}</span></span>`);
      const next = pathTrail(crumbs);
      const forward = next
        ? `<a class="path-back" href="${esc(next)}" draggable="false" aria-label="${esc(t('path_forward'))}" title="${esc(t('path_forward'))}">→</a>`
        : `<button type="button" class="path-back" aria-label="${esc(t('path_forward'))}" title="${esc(t('path_forward'))}" disabled>→</button>`;
      return `<div class="path-bar"><a class="path-back" href="${esc(backHref)}" draggable="false" aria-label="${esc(t('path_back'))}" title="${esc(t('path_back'))}">←</a>${forward}<nav class="path-crumbs" aria-label="${esc(t('path_label'))}">${parts.join('<span class="path-sep" aria-hidden="true">›</span>')}</nav></div>`;
    }

    function pathTrail(crumbs) {
      const here = location.pathname + location.search;
      const chain = [...crumbs.slice(0, -1).map(c => c.href), here];
      let trail = [];
      try { trail = JSON.parse(sessionStorage.getItem('aobana_path_trail') || '[]'); } catch (e) {}
      const onTrail = Array.isArray(trail) && trail.length >= chain.length && chain.every((href, i) => trail[i] === href);
      if (!onTrail) trail = chain;
      try { sessionStorage.setItem('aobana_path_trail', JSON.stringify(trail)); } catch (e) {}
      return trail[chain.length] || '';
    }

    function takeOpenTarget() {
      const keys = ['at', 'at_file', 'at_offset', 'at_note'];
      if (!keys.some(k => PARAMS.has(k))) return null;
      const at = { rowid: PARAMS.get('at') || '', file: PARAMS.get('at_file') || '',
        offset: parseInt(PARAMS.get('at_offset') || '0', 10) || 0, note: PARAMS.get('at_note') || '' };
      const url = new URL(window.location);
      keys.forEach(k => url.searchParams.delete(k));
      history.replaceState(null, '', url);
      return at;
    }
    function showOpenNote(at, place) {
      if (at && (at.note === 'line_gone' || at.note === 'file_gone'))
        place.insertAdjacentHTML('beforebegin', `<div class="notice reader-notice">${esc(t('reader_' + at.note))}</div>`);
    }
    // The line a jump landed on: the first Space plays it instead of scrolling, while it is on the screen and
    // nothing has played since (player-ui.js)
    let landedLine = null;
    function landedPlayButton() {
      const at = landedLine?.isConnected ? landedLine.getBoundingClientRect() : null;
      const top = document.querySelector('.topbar')?.getBoundingClientRect().bottom || 0;
      return at && at.bottom > top && at.top < window.innerHeight ? landedLine.querySelector('.audio-play[data-audio-row]') : null;
    }
    function goToTargetLine(line) {
      landedLine = line;
      goToTargetLine.letGo?.();
      for (let d = line.closest('details'); d; d = d.parentElement.closest('details')) d.open = true;
      // Taken off and put back, so a second jump to the same line lights it again; off once faded
      line.classList.remove('reader-target');
      void line.offsetWidth;
      line.classList.add('reader-target', 'landed-line');
      const faded = e => {
        if (e.animationName !== 'reader-target') return;
        line.classList.remove('reader-target');
        line.removeEventListener('animationend', faded);
      };
      line.addEventListener('animationend', faded);
      line.scrollIntoView({ block: 'center' });
      // The cards above it take their real height only once near the screen (content-visibility),
      // and nothing holds the page still (overflow-anchor: none, app.css): the line rose as they
      // shrank, 84 to 292 px in a manga, up to a second later. It is centred again while it is lit
      // (1.5 s), until the reader scrolls, taps or presses a key: as the list changes size, before
      // the frame is drawn, and each frame (the top bar's height can change too).
      // Safari can throw the page to its top some 30 ms after a move (core.js#placeUnstuck), the last one too:
      // held on until it has stood still 0.3 s, 3 s at the most
      const start = performance.now(), evs = ['wheel', 'touchstart', 'pointerdown', 'keydown'];
      let until = start + 1500, stop = false, was = window.scrollY;
      const centre = () => {
        if (stop) return;
        const before = window.scrollY;
        placeUnstuck(was, () => line.scrollIntoView({ block: 'center' }));
        was = window.scrollY;
        if (was !== before) until = Math.min(start + 3000, Math.max(until, performance.now() + 300));
      };
      const sized = new ResizeObserver(centre);
      sized.observe(line.closest('#results') || document.body);
      // Its place (search.css .landed-line) goes with the hold, not with the light: a line that began to play
      // puts the light out at once, and this one slid from there down to the middle
      const letGo = goToTargetLine.letGo = () => {
        stop = true;
        sized.disconnect();
        line.classList.remove('landed-line');
        evs.forEach(ev => window.removeEventListener(ev, letGo, true));
      };
      evs.forEach(ev => window.addEventListener(ev, letGo, { capture: true, passive: true }));
      const settle = now => {
        if (stop) return;
        if (!line.isConnected || now > until) { letGo(); return; }
        centre();
        requestAnimationFrame(settle);
      };
      requestAnimationFrame(settle);
    }
    async function openMediaTarget(at) {
      const results = document.getElementById('results');
      showOpenNote(at, results);
      episodesDrawRest();
      let header = at.file && [...results.querySelectorAll('.episode-header')].find(h => h.dataset.file === encodeURIComponent(at.file));
      // An audiobook's line: the chapter row that holds it, opened at the line's place in it
      const chapter = !header && at.rowid && !at.note && audioChapterItems(mediaDetailFiles)
        .find(it => it.chapter && it.chapter.book === at.file && +at.rowid >= it.chapter.first && +at.rowid < it.chapter.first + it.lines);
      if (chapter) {
        header = [...results.querySelectorAll('.episode-header')].find(h => h.dataset.file === encodeURIComponent(chapter.file));
        at = { ...at, offset: +at.rowid - chapter.chapter.first };
      }
      if (!header) return;
      for (let d = header.closest('details'); d; d = d.parentElement.closest('details')) { d.open = true; mediaGroupState.set(d.dataset.group, true); }
      const rowid = at.note ? '' : at.rowid;
      await expandEpisode(header, rowid ? Math.max(0, at.offset - 200) : 0);
      const line = rowid && header.parentElement.querySelector(`.episode-line[data-rowid="${CSS.escape(rowid)}"]`);
      if (line) goToTargetLine(line);
      // Centred: at the top the pinned bar and its docked rows covered the file's name
      else header.scrollIntoView({ block: 'center' });
    }

    // `media`: the Custom-shaped medium the page is of; by default the one this page shows
    function customUrl(category, path, file, returnPath, media) {
      const own = PARAMS.get('media');
      media = media || (customShaped(own) ? own : 'custom');
      const p = new URLSearchParams({ tab: 'media', media, folder: category, custom_path: path });
      if (file) p.set('custom_file', file);
      if (file && returnPath) p.set('custom_return', returnPath);
      return '/?' + p.toString();
    }


    // The 保存 tab opens Reading mode on the work's own page: the place goes ahead in the session,
    // the page opens it once loaded, and the list stays hidden meanwhile (rm-booting)
    function jumpToReadingMode(jump) {
      if (!rmSupportsMedia(jump.media) || !jump.folder) return;
      try {
        sessionStorage.setItem('aobana_rm_jump', JSON.stringify(jump));
        sessionStorage.setItem('aobana_rm_open', '1');
      } catch (e) {}
      window.location.href = customShaped(jump.media)
        ? customUrl(jump.folder.split('/')[0], jump.folder, undefined, undefined, jump.media)
        : '/?' + new URLSearchParams({ tab: 'media', folder: jump.folder, media: jump.media });
    }
    // Reading mode where a work was left, from a list on another page: Back leads to that list (backSeq: this page's
    // history entry, core.js aobanaSeq), as from a card. The line it was left at is lit, as from its own page (resume)
    function openWorkHere(jump) {
      const backSeq = (history.state && typeof history.state === 'object' && history.state.aobanaSeq) || 0;
      jumpToReadingMode({ ...jump, resume: !jump.target, back: 'card', backSeq });
    }
    // The address of a work opened in Reading mode where it was left (read=1 below)
    function readingUrl({ media, folder }) {
      return (customShaped(media) ? customUrl(folder.split('/')[0], folder, undefined, undefined, media)
        : '/?' + new URLSearchParams({ tab: 'media', folder, media })) + '&read=1';
    }
    function takeReadingJump(media, folder) {
      try {
        const j = JSON.parse(sessionStorage.getItem('aobana_rm_jump') || 'null');
        if (j && j.folder === folder && (media === 'all' || j.media === media)) {
          sessionStorage.removeItem('aobana_rm_jump');
          return j;
        }
      } catch (e) {}
      return takeReadParam(media, folder);
    }
    // read=1 (app.js readerPlace, the next start's page after Reading mode): Reading mode opens
    // where the work was left, once; the address loses read=1, so a reload or Back opens the page.
    function takeReadParam(media, folder) {
      if (PARAMS.get('read') !== '1') return null;
      const m = PARAMS.get('media');
      const url = new URL(window.location);
      url.searchParams.delete('read');
      try { history.replaceState(history.state, '', url); } catch (e) {}
      PARAMS.delete('read');
      if (!m || !MEDIAS_ALL.includes(m) || (media !== 'all' && m !== media) || !rmSupportsMedia(m)) return null;
      return { media: m, folder, resume: true };
    }
