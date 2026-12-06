    function mediaTabFilter() {
      const m = store.get('mediaTabFilter');
      return MEDIAS.includes(m) ? m : MEDIAS[0];
    }
    const MEDIA_TAB_FILTER = mediaTabFilter();
    const mediaTabUnfiltered = () => MEDIAS.length === 1 || mediaTabFilter() === 'all';

    function statPills(it) {
      // Sorted by known words, the row shows them in place of its files and lines
      if (it.coverage !== undefined) return coveragePills(it.coverage);
      if (it.media === 'custom') {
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
      if (PARAMS.get('folder') && PARAMS.get('media') === 'custom') {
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
      if (p.get('media') === 'custom') return ['custom', folder, p.get('custom_path') ?? folder, p.get('custom_file') ?? ''].join('\n');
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
    function saveMediaState() {
      if (PARAMS.get('media') === 'custom' && PARAMS.get('folder')) {
        // A Custom page keeps its own state (custom.js), the open reader with it.
        if (typeof customSaveState === 'function') customSaveState();
        return;
      }
      if (TAB !== 'media' || mediaRestoring) return;
      if (!PARAMS.get('folder')) {
        const opts = mediaListOptions();
        const listState = { url: mediaUrl(), q: document.getElementById('media-filter')?.value || '',
          media: mediaTabFilter(), sort: mediaSort(), loaded: mediaOffset, y: Math.round(window.scrollY),
          at: mediaListAnchor(), mode: mediaListMode, hits: mediaHitsQ, exact: opts.exact, ruby_only: opts.rubyOnly };
        try { sessionStorage.setItem(MEDIA_LIST_STATE, JSON.stringify(listState)); } catch (e) {}
        saveMediaEntry(listState);
        store.set(MEDIA_STATE, JSON.stringify({ url: mediaUrl(), open: [], y: listState.y }));
        return;
      }
      const filterEl = document.getElementById('media-detail-filter');
      const qEl = document.getElementById('media-detail-q');
      if (mediaDetailMode === 'content' && mediaDetailContentActive && qEl && qEl.value.trim()) {
        const opts = mediaDetailOptions();
        const hits = {
          url: mediaUrl(), mode: 'content', q: qEl.value.trim(), exact: opts.exact, ruby_only: opts.rubyOnly,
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
      const reader = typeof rmCurrentRecipe === 'function' ? rmCurrentRecipe() : null;
      const page = {
        url: mediaUrl(), mode: mediaDetailMode, q: titleQ, open,
        groups: [...mediaGroupState], y: Math.round(window.scrollY), at: mediaAnchor(),
        ...(reader ? { reader } : {}),
      };
      store.set(MEDIA_STATE, JSON.stringify(page));
      saveMediaEntry(page);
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
        const group = [...document.querySelectorAll('.media-subfolder')].find(g => g.dataset.group === at.group);
        if (group) {
          const summary = group.querySelector(':scope > summary');
          summary.scrollIntoView({ block: 'start' });
          window.scrollBy(0, summary.getBoundingClientRect().top - at.dy);
          return;
        }
      }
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
          if (qEl) qEl.value = state.q;
          if (filterEl) filterEl.value = state.q;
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
        for (const o of state.open || []) {
          const header = [...document.querySelectorAll('#results .episode-header')].find(h => h.dataset.file === o.file);
          if (!header) continue;
          await expandEpisode(header, o.start || 0);
          const content = header.parentElement.querySelector('.episode-content');
          while (content.querySelectorAll('.episode-line').length < o.loaded) {
            const sentinel = content.querySelector('.ep-sentinel');
            if (!sentinel) break;
            epSentinelObserver.unobserve(sentinel);
            await loadMoreEpisodeSentinel(sentinel, sentinel.dataset.file, parseInt(sentinel.dataset.offset, 10));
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
    // The known-word sorts are of whole works: not inside one
    const CUSTOM_SORTS = ['default', ...MEDIA_SORTS.filter(v => !isKnownSort(v))];
    function customSort() {
      const v = store.get('customSort', 'default');
      return CUSTOM_SORTS.includes(v) ? v : 'default';
    }
    function mediaSortLabel(v) { return t('media_sort_' + v); }
    let mediaPartsVary = true;
    let mediaSortFor = '';
    let mediaGen = 0, mediaCtrl = null, mediaOffset = 0, mediaHasMore = false, mediaBusy = false;
    let mediaMoreObserver = null, mediaFilterTimer = null, mediaInnerTimer = null;
    let mediaListMode = store.get('mediaListMode') === 'content' ? 'content' : 'title';
    let mediaHitsQ = '';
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
      const href = it.file ? customUrl(it.folder, '', it.file) : '/?' + p.toString();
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
      const href = it.media === 'custom' ? customUrl(it.folder, it.path, it.inner === 'file' ? it.file : undefined)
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
      const needle = (document.getElementById('media-filter').value || '').trim();
      const params = new URLSearchParams({ media: mediaTabFilter(), q: needle,
        offset: String(mediaOffset), limit: MEDIA_PAGE, sort: mediaSort() });
      const listEl = document.getElementById('media-list');
      const moreEl = document.getElementById('media-more');
      // Not while asking again for the names inside the works: the wait line stays (it flickered)
      if (!quiet && !mediaOffset && !listEl.firstElementChild) {
        listEl.innerHTML = `<div class="status-line" style="padding:2em;text-align:center;">${esc(t('loading'))}</div>`;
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
      const counts = { subs: data.shows, epub: data.books, manga: data.manga, custom: data.custom, audio: data.audio };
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
      const href = media === 'custom' ? customUrl(r.folder, r.folder) : '/?' + new URLSearchParams({ tab: 'media', folder: r.folder, media });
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
      const opts = mediaListOptions();
      const qs = new URLSearchParams({ q: mediaHitsQ, origin: 'media', media: mediaTabFilter(), sort: 'chrono',
        limit: MEDIA_PAGE, offset: String(mediaOffset), voice: '1' });
      if (opts.exact) qs.set('exact', 'on');
      if (opts.rubyOnly) qs.set('ruby_only', 'on');
      const listEl = document.getElementById('media-list');
      const moreEl = document.getElementById('media-more');
      const loading = document.getElementById('main-loading');
      if (first) {
        store.del('aobana_last_search');
        mediaHitRows.clear();
        listEl.hidden = true;
        listEl.innerHTML = '';
        moreEl.textContent = '';
        loading.style.display = 'flex';
        startSearchEta(qs.toString(), gen, () => mediaGen);
        fetchMedia(new URLSearchParams({ media: mediaTabFilter(), limit: '0' }), mediaCtrl.signal)
          .then(data => { if (gen === mediaGen && data.items) showMediaSummary(data); }).catch(() => {});
      }
      serverSearchInFlight++;
      try {
        const res = await fetch(apiSearchUrl(qs.toString()), { signal: mediaCtrl.signal });
        const data = await res.json();
        if (gen !== mediaGen || data.aborted) return;
        listEl.hidden = false;
        if (data.busy) {
          if (first) listEl.innerHTML = busyLine('2em');
          else moreEl.innerHTML = busyLine('1em');
          return;
        }
        const html = (data.results || []).map(mediaHitHtml).join('');
        if (first) listEl.innerHTML = html || `<div class="status-line" style="padding:2em;">${esc(t('no_results'))}</div>`;
        else listEl.insertAdjacentHTML('beforeend', html);
        mediaOffset += (data.results || []).length;
        mediaHasMore = !!data.has_more;
        moreEl.textContent = mediaHasMore ? t('loading') : '';
        if (mediaHasMore && !mediaRestoring) watchMediaEnd();
      } catch (e) {
        if (e.name !== 'AbortError' && gen === mediaGen) {
          listEl.hidden = false;
          if (first) listEl.innerHTML = `<div class="status-line error-text" style="padding:2em;">${esc(t('error'))}</div>`;
          else moreEl.textContent = t('error');
        }
      } finally {
        serverSearchInFlight = Math.max(0, serverSearchInFlight - 1);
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
      if (media === 'custom') {
        const url = d.status === 'file_gone' ? customUrl(row.folder, row.folder) : customUrl(d.folder, d.path, d.file);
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
      // custom.js ends rm-booting once it knows whether Reading mode opens again
      if (folder && PARAMS.get('media') === 'custom') return initCustomBrowser(folder);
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
          document.getElementById('media-q').value = prior.q || '';
          store.set('mediaSort', prior.sort);
          store.set('mediaTabFilter', prior.media);
          document.querySelectorAll('#media-seg .seg-btn').forEach(b => b.classList.toggle('active', b.dataset.media === prior.media));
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
      const q = document.getElementById('media-q');
      if (q) q.value = document.getElementById('media-filter').value;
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
      q.addEventListener('input', () => {
        document.getElementById('media-filter').value = q.value;
        // An emptied box shows the works again
        if (!q.value.trim() && mediaHitsQ && !isComposing) runMediaHits('');
      });
      form.onsubmit = e => { e.preventDefault(); if (!isComposing && !justConfirmed) runMediaHits(q.value.trim()); };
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
      const text = box.value.trim();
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
    function goToTargetLine(line) {
      for (let d = line.closest('details'); d; d = d.parentElement.closest('details')) d.open = true;
      // Taken off and put back, so a second jump to the same line lights it again; off once faded
      line.classList.remove('reader-target');
      void line.offsetWidth;
      line.classList.add('reader-target');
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
      const until = performance.now() + 1500, evs = ['wheel', 'touchstart', 'pointerdown', 'keydown'];
      let stop = false;
      const centre = () => { if (!stop) line.scrollIntoView({ block: 'center' }); };
      const sized = new ResizeObserver(centre);
      sized.observe(line.closest('#results') || document.body);
      const halt = () => { stop = true; };
      evs.forEach(ev => window.addEventListener(ev, halt, { capture: true, passive: true }));
      const settle = now => {
        if (stop || !line.isConnected || now > until) {
          sized.disconnect();
          evs.forEach(ev => window.removeEventListener(ev, halt, true));
          return;
        }
        centre();
        requestAnimationFrame(settle);
      };
      requestAnimationFrame(settle);
    }
    async function openMediaTarget(at) {
      const results = document.getElementById('results');
      showOpenNote(at, results);
      const header = at.file && [...results.querySelectorAll('.episode-header')].find(h => h.dataset.file === encodeURIComponent(at.file));
      if (!header) return;
      for (let d = header.closest('details'); d; d = d.parentElement.closest('details')) { d.open = true; mediaGroupState.set(d.dataset.group, true); }
      const rowid = at.note ? '' : at.rowid;
      await expandEpisode(header, rowid ? Math.max(0, at.offset - 200) : 0);
      const line = rowid && header.parentElement.querySelector(`.episode-line[data-rowid="${CSS.escape(rowid)}"]`);
      if (line) goToTargetLine(line);
      // Centred as a line is: at the top the pinned bar and its docked rows covered the file's name
      else header.scrollIntoView({ block: 'center' });
    }

    function customUrl(category, path, file, returnPath) {
      const p = new URLSearchParams({ tab: 'media', media: 'custom', folder: category, custom_path: path });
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
      window.location.href = jump.media === 'custom'
        ? customUrl(jump.folder.split('/')[0], jump.folder)
        : '/?' + new URLSearchParams({ tab: 'media', folder: jump.folder, media: jump.media });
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
      return { media: m, folder };
    }

    async function initMediaDetail(folder, clean) {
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
      // under it does not drop 40 px when they do; the Reading mode button needs no count.
      // A book holds a line for its author too (172 of the dev library's 172 books have one; no other media)
      const metaRow = `${media === 'epub' ? '<div class="muted" aria-hidden="true">&nbsp;</div>' : ''}<div class="media-detail-meta-row"><div class="media-stats"><span class="stat-pill blank" aria-hidden="true">0</span></div>${rmEntryButtonHTML(media, folder)}</div>`;
      head.innerHTML = `${mediaPathBar([{ label: t('back_media'), href: '/?tab=media' }, { label: folder }], '/?tab=media', revealIconHTML(media, '', folder))}<h1>${nameHtml(folder)}</h1><div id="media-detail-meta">${metaRow}</div>
        <div class="media-detail-search">
          <input id="media-detail-filter" class="folder-filter" type="text" placeholder="${esc(t('media_detail_filter_' + (media === 'all' ? 'subs' : media)))}" spellcheck="false" autocomplete="off" oninput="onMediaDetailTitleInput()" ${mediaDetailMode === 'title' ? '' : 'hidden'}>
          <form id="media-detail-form" class="media-detail-form" autocomplete="off" onsubmit="onMediaDetailContentSubmit(event)" ${mediaDetailMode === 'content' ? '' : 'hidden'}>
            <div class="search-input-wrap">
              <input id="media-detail-q" class="search-input" type="text" placeholder="${esc(t('placeholder'))}" value="" autocomplete="off" spellcheck="false" oninput="onMediaDetailContentInput(this)">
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
      }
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
        document.getElementById('media-detail-meta').innerHTML =
          `${it.author ? `<div class="muted">${esc(it.author)}</div>` : ''}<div class="media-detail-meta-row"><div class="media-stats">${statPills(it)}</div>${rmEntryButtonHTML(it.media, folder)}</div>`;
        pathBar.querySelector('.path-reveal').innerHTML = revealIconHTML(it.media, '', folder);
      };
      // The Reading mode button's label (読書モード or 続きから読む) comes with the chapters, before the page shows
      const rmReq = typeof rmLoadEntryState === 'function'
        ? (media === 'all' ? libReq.then(lib => rmLoadEntryState((((lib && lib.items) || [])[0] || {}).media, folder)) : rmLoadEntryState(media, folder))
        : null;
      try {
        const [ep, lib, rmData] = await Promise.all([
          fetch(`/api/episodes?folder=${encodeURIComponent(folder)}&media=${encodeURIComponent(media)}`)
            .then(async r => (await busyAnswer(r)) ? { busy: true } : r.json()),
          media === 'all' ? libReq : null,
          rmReq,
        ]);
        if (rmData && mediaDetailFolder === folder) rmApplyEntryState(folder, rmData);
        if (media === 'all') showLib(lib);
        const libShown = media === 'all' ? null : libReq.then(showLib);
        // An index run holding the database: the busy line, never an empty list
        if (ep.busy) { document.getElementById('results').innerHTML = busyLine('2em'); return; }
        mediaDetailFiles = ep.files || [];
        // A title not in the library (an old address, a title removed since): said, with nothing to filter
        if (!mediaDetailFiles.length) {
          detailSearch.hidden = true;
          document.getElementById('main-loading').style.display = 'none';
          document.getElementById('results').innerHTML = `<div class="status-line" style="padding:2em;">${esc(t('media_title_missing'))}</div>`;
          return;
        }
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
        saveMediaState();
      } catch (e) {
        if (!isCancel(e)) document.getElementById('results').innerHTML = `<div class="error-text">${esc(t('load_failed'))}</div>`;
      } finally {
        document.documentElement.classList.remove('rm-booting');
        document.getElementById('main-loading').style.display = 'none';
      }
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
        const qVal = qEl ? qEl.value.trim() : '';
        if (qVal) {
          runMediaDetailContentSearch(qVal, mediaDetailOptions());
        } else {
          renderEpisodesList(mediaDetailFiles);
        }
        if (qEl) qEl.focus();
      }
      saveMediaState();
    }

    function onMediaDetailTitleInput() {
      const filterEl = document.getElementById('media-detail-filter');
      const qEl = document.getElementById('media-detail-q');
      if (filterEl && qEl) qEl.value = filterEl.value;
      filterMediaDetailTitles(filterEl ? filterEl.value : '');
      saveMediaState();
    }

    function filterMediaDetailTitles(rawNeedle) {
      const words = titleFilterWords(rawNeedle);
      if (!words.length) {
        renderEpisodesList(mediaDetailFiles);
        return;
      }
      const matched = mediaDetailFiles.filter(it => titleFilterMatch(words, ...nameFilterTexts(it.title), it.file));
      if (!matched.length) {
        document.getElementById('results').innerHTML = `<div class="status-line" style="padding:2em;">${esc(t('media_none'))}</div>`;
        return;
      }
      renderEpisodesList(matched, rawNeedle.trim());
    }

    function onMediaDetailContentInput(input) {
      const filterEl = document.getElementById('media-detail-filter');
      if (filterEl) filterEl.value = input.value;
      if (!input.value.trim() && mediaDetailContentActive) {
        clearMediaDetailContentSearch();
      }
    }

    function mediaDetailOptions() {
      const exactEl = document.getElementById('media-detail-exact');
      const rubyEl = document.getElementById('media-detail-ruby-only');
      return { exact: !!(exactEl && exactEl.checked), rubyOnly: !!(rubyEl && rubyEl.checked) };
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
      const qEl = document.getElementById('media-detail-q');
      const qVal = qEl ? qEl.value.trim() : '';
      if (qVal) runMediaDetailContentSearch(qVal, opts);
    }

    function onMediaDetailContentSubmit(e) {
      e.preventDefault();
      if (isComposing || justConfirmed) return;
      const qEl = document.getElementById('media-detail-q');
      const qVal = qEl ? qEl.value.trim() : '';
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

    function appendMediaDetailMatches(results, q) {
      const container = document.getElementById('results');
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
          const idx = order.has(fileKey) ? order.get(fileKey) : Infinity;
          const next = [...container.querySelectorAll('.episode-card')].find(c => {
            const j = order.get(decodeURIComponent(c.dataset.file));
            return (j === undefined ? Infinity : j) > idx;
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
      if (!got.url) return;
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
          const data = await res.json();
          if (gen !== mediaDetailGen || data.aborted) return;
          if (data.busy) { sentinel.innerHTML = busyLine('1em'); return; }
          sentinel.remove();
          appendMediaDetailMatches(data.results || [], qs.get('q'));
          if (data.has_more) addMediaDetailSentinel(qs, offset + MEDIA_DETAIL_PAGE, gen);
        } catch (e) {
          if (e.name !== 'AbortError' && gen === mediaDetailGen) {
            sentinel.innerHTML = `<div class="error-text" style="padding:1em;">${esc(t('error'))}</div>`;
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
      mediaDetailHitRows.clear();
      const resultsContainer = document.getElementById('results');
      resultsContainer.innerHTML = '';
      document.getElementById('main-loading').style.display = 'flex';
      const qs = new URLSearchParams({
        q,
        origin: 'media',
        folder: mediaDetailFolder,
        media: mediaDetailMedia,
        sort: 'chrono',
        limit: String(MEDIA_DETAIL_PAGE),
        offset: '0',
      });
      if (exact) qs.set('exact', 'on');
      if (rubyOnly) qs.set('ruby_only', 'on');
      startSearchEta(qs.toString(), gen, () => mediaDetailGen);
      serverSearchInFlight++;
      try {
        const res = await fetch(apiSearchUrl(qs.toString()), { signal: mediaDetailCtrl.signal });
        const data = await res.json();
        if (gen !== mediaDetailGen || data.aborted) return;
        if (data.busy) { resultsContainer.innerHTML = busyLine('2em'); return; }
        mediaDetailContentActive = true;
        if (!(data.results || []).length) {
          resultsContainer.innerHTML = `<div class="status-line" style="padding:2em;">${esc(t('no_results'))}</div>`;
          saveMediaState();
          return;
        }
        hasMoreResults = false;
        if (loadMoreObserver) loadMoreObserver.disconnect();
        appendMediaDetailMatches(data.results, q);
        resultsContainer.insertAdjacentHTML('beforeend', '<div class="md-tail" style="height: 4em; width: 100%;"></div>');
        if (data.has_more) addMediaDetailSentinel(qs, MEDIA_DETAIL_PAGE, gen);
        saveMediaState();
      } catch (e) {
        if (e.name !== 'AbortError' && gen === mediaDetailGen) {
          resultsContainer.innerHTML = `<div class="error-text" style="padding:1em;">${esc(t('error'))}</div>`;
        }
      } finally {
        serverSearchInFlight = Math.max(0, serverSearchInFlight - 1);
        if (gen === mediaDetailGen) {
          stopSearchEta();
          document.getElementById('main-loading').style.display = 'none';
        }
      }
    }

    function episodeHeaderHTML(item, mark = '') {
      const safeFile = encodeURIComponent(item.file);
      const readBtn = rmSupportsMedia(mediaDetailMedia)
        ? `<button type="button" class="rm-row-btn" data-file="${safeFile}" onclick="event.stopPropagation(); rmOpenFromRow(this)" title="${esc(t('rm_from_here'))}" aria-label="${esc(t('rm_from_here'))}">${rmBookSvg()}</button>`
        : '';
      return `<div class="episode-header" data-file="${safeFile}" onclick="expandEpisode(this)">
                    <div class="episode-title">${markName(item.title, mark)}</div>
                    ${item.lines === 0 ? `<span class="muted">${esc(t('media_no_dialogue'))}</span>` : ''}
                    ${readBtn}
                    ${mediaDetailMedia === 'epub' ? '' : revealIconHTML(mediaDetailMedia, item.file)}
                    <div class="episode-toggle-icon">▼</div>
                </div>`;
    }

    function renderEpisodesList(filesList, filtering = false) {
      const resultsContainer = document.getElementById('results');
      // `filtering` is the title filter's text when one is typed, marked in each title
      const mark = typeof filtering === 'string' ? filtering : '';
      function episodeHTML(item) {
         const fileHash = btoa(unescape(encodeURIComponent(item.file))).substring(0, 32).replace(/=/g, '');
         return `
            <div class="card episode-card collapsed" id="ep-card-${fileHash}">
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
            const key = group.kind === 'book' ? 'book:' + name : group.kind + ':' + group.order;
            const shown = group.kind === 'season' ? t('group_season', { n: group.order })
              : group.kind === 'movie' ? t('group_movie') : group.kind === 'ova' ? t('group_ova')
              : group.kind === 'special' ? t('group_special') : name;
            const child = { name: shown, key, order: group.order, book: group.kind === 'book', entries: [], folders: new Map(), count: 0 };
            node.folders.set(name, child);
            node.entries.push(child);
          }
          node = node.folders.get(name);
          node.count++;
        }
        node.entries.push(item);
      }
      const singleGroup = root.entries.filter(entry => entry.entries).length === 1;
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
      let html = folderHTML(root);
      html += '<div style="height: 4em; width: 100%;"></div>';
      resultsContainer.innerHTML = html;
      if (!filtering) resultsContainer.querySelectorAll('.media-subfolder').forEach(group => {
        group.addEventListener('toggle', () => {
          if (!group.isConnected) return;
          mediaGroupState.set(group.dataset.group, group.open);
          saveMediaState();
        });
      });
      hasMoreResults = false;
      if (loadMoreObserver) loadMoreObserver.disconnect();
    }

    async function expandEpisode(header, start = 0) {
       const fileEnc = header.dataset.file;
       const card = header.parentElement;
       const content = card.querySelector('.episode-content');

       if (card.classList.contains('collapsed')) {
           card.classList.remove('collapsed');

           if (content.innerHTML.trim() === '') {
               content.innerHTML = '<div class="spinner" style="margin-top:20px; margin-bottom:20px;"></div>';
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
                   if (!isCancel(e)) content.innerHTML = `<div class="error-text" style="padding:1em;">${esc(t('error'))}</div>`;
               }
           }
           saveMediaState();
       } else {
           card.classList.add('collapsed');
           if (card.dataset.busy) { delete card.dataset.busy; content.innerHTML = ''; }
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
           content.insertAdjacentHTML('beforeend', renderBrowseLinesHTML(data.results));
           if (data.has_more) {
               const sentinelHtml = `<div class="ep-sentinel" data-file="${fileEnc}" data-offset="${offset + 500}" style="height:1px;"></div>`;
               content.insertAdjacentHTML('beforeend', sentinelHtml);
               const newSentinel = content.querySelector('.ep-sentinel:last-child');
               if (newSentinel) epSentinelObserver.observe(newSentinel);
           }
           saveMediaState();
       } catch(e) {}
    }

    // Media's tab tapped while open: to the page's real top. An episode or file opened at a line has lines above
    // it not loaded yet; each load puts them above without moving the screen, and the scroll goes on to the top
    // after each, until none is left. Each frame takes a share of the way left: a smooth scroll the browser runs
    // stopped at the first load (a new one to the same top was taken as the one already ended). A touch, the
    // wheel or a key stops it.
    let mediaTopRun = 0;
    function mediaToTop() {
      const run = ++mediaTopRun;
      const UP = '#results .ep-sentinel-up, #results .custom-sentinel-up';
      const events = ['wheel', 'touchstart', 'keydown', 'pointerdown'];
      const stop = () => { if (run === mediaTopRun) mediaTopRun++; };
      const end = () => events.forEach(ev => window.removeEventListener(ev, stop, { capture: true }));
      events.forEach(ev => window.addEventListener(ev, stop, { passive: true, capture: true }));
      let waiting = performance.now();
      const step = () => {
        if (run !== mediaTopRun) return end();
        const y = window.scrollY;
        // The next mark met going up (a closed episode keeps its mark, hidden): the scroll waits with it a third of
        // the way down the screen until its lines come, as a frame's step could pass over it unseen
        let floor = 0, marks = 0;
        for (const el of document.querySelectorAll(UP)) {
          if (el.offsetParent === null) continue;
          const top = el.getBoundingClientRect().top + y;
          if (top < y + window.innerHeight) { marks++; floor = Math.max(floor, Math.floor(top - window.innerHeight / 3)); }
        }
        if (y > floor + 1) {
          waiting = performance.now();
          window.scrollTo({ top: Math.max(floor, Math.floor(y - Math.max(40, y * 0.16))), behavior: 'instant' });
        } else if (!marks) return end();
        // A load that never comes (an index run holding the database, an error) leaves the page there
        else if (performance.now() - waiting > 10000) return end();
        requestAnimationFrame(step);
      };
      requestAnimationFrame(step);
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
                    if (r.chapter) linesHtml += `<div class="page-mark">${nameHtml(r.chapter)} · ${esc(r.time || '')}</div>`;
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
