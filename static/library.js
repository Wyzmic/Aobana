    let libPoll = null;
    let libLast = null;
    let tableRunStartedHere = false;
    let optimizeDoneThisVisit = false;
    let indexRunning = false;
    let anActing = false;
    let libLoading = false, libUpdating = false;
    let libStarting = false;
    let coverageCounting = false;
    function libBusy() { return indexRunning || anRunning || anActing || libLoading || libUpdating || libStarting; }
    function setLibStarting(on) { libStarting = on; syncRunButtons(); }
    async function anAct(work) {
      if (anActing) return;
      const pressed = (window.event?.target || document.activeElement)?.closest?.('#lib-analyse button');
      const spin = pressed && Object.assign(document.createElement('span'), { className: 'spinner an-busy' });
      if (spin) { spin.setAttribute('aria-hidden', 'true'); pressed.after(spin); }
      anActing = true; syncRunButtons();
      try { return await work(); } finally { spin?.remove(); anActing = false; syncRunButtons(); }
    }
    function syncRunButtons() {
      const run = document.getElementById('lib-run');
      const optimize = document.getElementById('lib-optimize');
      const check = document.getElementById('an-run');
      if (run) run.disabled = libBusy() || coverageCounting || !MEDIAS_ON.length;
      if (optimize) optimize.disabled = libBusy() || coverageCounting || optimizeDoneThisVisit;
      if (check) check.disabled = libBusy() || coverageCounting || nothingToCheck();
      document.querySelectorAll('#an-report [data-run-lock]').forEach(b => { b.disabled = libBusy(); });
      anSaveButton();
      syncPairs();
    }
    let figPoll = null;

    function pollFigures() {
      if (figPoll) return;
      const poll = async () => {
        let f;
        try { f = await fetch('/api/library/figures').then(r => r.json()); } catch (e) { figPoll = setTimeout(poll, 1000); return; }
        if (!libLast || TAB !== 'library') { figPoll = null; return; }
        Object.assign(libLast, f);
        for (const [which, disk, indexed, path] of [['subs', f.subs_disk, libLast.subs_indexed, libLast.subs_dir],
                                                    ['books', f.books_disk, libLast.books_indexed, libLast.books_dir],
                                                    ['manga', f.manga_disk, libLast.manga_indexed, libLast.manga_dir],
                                                    ['custom', f.custom_disk, libLast.custom_indexed, libLast.custom_dir],
                                                    ['audio', f.audio_disk, libLast.audio_indexed, libLast.audio_dir]]) {
          const box = document.querySelector(`#lib-card-${which} .lib-facts`);
          if (box) box.innerHTML = folderFacts(which, path, disk, indexed, f.counting && !f.behind);
        }
        const audioBox = document.querySelector('#lib-card-audio .lib-facts-audio-media');
        if (audioBox) audioBox.innerHTML = audioMediaFacts(mediaDirs(libLast, 'audio_media'), f.audio_media_disk, f.counting && !f.behind);
        if (!f.counting) { figPoll = null; pollActivity(); }
        else figPoll = setTimeout(poll, 1000);
      };
      figPoll = setTimeout(poll, 1000);
    }

    function anLoading(key) {
      const el = document.getElementById('an-loading');
      if (!el) return;
      el.hidden = !key;
      if (key) updateIndexBody(el, `<span class="spinner" aria-hidden="true"></span>${esc(t(key))}`);
      libLoading = !!key; syncRunButtons();
    }
    async function initLibraryTab() {
      setTitle(t('tab_library'));
      const kept = store.get('aobana_library_tab');
      openKeptSubTab('lib', kept, 'overview', !!kept && !!document.querySelector(`[data-lib-pane="${CSS.escape(kept)}"]`));
      libPaneOpen = '';
      renderLibraryTabs();
      renderLibState(null);
      anLoading('lib_updating');
      // The check's results and the Audio for books card are asked for with the library, not after it: on
      // a slow phone those second waits ended after the panes showed, and Overview grew under the reader
      let checked = false;
      const analysis = loadAnalysis(true).finally(() => { checked = true; });
      pairsAsked = loadPairs();
      pairsEarly = true;
      await refreshLibrary();
      // A link to a part of this page (#lib-workers, #lib-silence-scan from 指定's why) opens its sub-tab and lands on it
      const target = libHashTarget();
      const part = target && !target.matches('[data-lib-pane]') ? target : null;
      if (part) {
        const pane = part.closest('[data-lib-pane]');
        if (pane && pane.dataset.libPane !== libPaneOpen) { libPaneOpen = pane.dataset.libPane; renderLibraryTabs(); }
        part.scrollIntoView({ block: 'start' });
      }
      // Awaited, so the panes show with the check's card and the Audio for books card in
      // (app.js#settleTabPanel); a link to a part lands on it again once the cards above it are in
      if (!checked) anLoading('an_loading_results');
      await analysis;
      if (pairsAsked) await pairsAsked.catch(() => {});
      anLoading(null);
      if (part) part.scrollIntoView({ block: 'start' });
    }

    // One pane at a time, as Settings has (settings.js#renderSettingsTabs): Overview first, then Folders
    // and Library Check, the workers at the bottom of Overview.
    // The open pane is kept in the address, #lib-folders or #lib-check, so a reload or a link lands on it,
    // and in the store, so the tab opens on it again (app.js#openKeptSubTab).
    let libPaneOpen = '';
    function libHashTarget() {
      const id = decodeURIComponent(window.location.hash.slice(1));
      if (!id) return null;
      return document.querySelector(`[data-lib-pane="${CSS.escape(id.replace(/^lib-/, ''))}"]`) || document.getElementById(id);
    }
    // The check's results may no longer match the files (selection_valid): a dot on its sub-tab, seen from any
    function libCheckStale() { return !!anReport && !anCanSelect; }
    function renderLibraryTabs(keepFocus = false) {
      const bar = document.getElementById('lib-tabs');
      if (!bar) return;
      const panes = [...document.querySelectorAll('[data-lib-pane]')];
      if (!libPaneOpen) {
        const target = libHashTarget();
        const pane = target && target.closest('[data-lib-pane]');
        libPaneOpen = pane ? pane.dataset.libPane : 'overview';
      }
      if (!panes.some(p => p.dataset.libPane === libPaneOpen)) libPaneOpen = 'overview';
      store.set('aobana_library_tab', libPaneOpen);
      const prevScroll = bar.scrollLeft;
      // A redraw keeps focus on the sub-tab that had it, open or not; a sub-tab just opened takes it
      const focusKey = keepFocus ? libPaneOpen : bar.contains(document.activeElement) ? document.activeElement.dataset.tabKey : '';
      const stale = libCheckStale();
      updateIndexBody(bar, panes.map(p => {
        const key = p.dataset.libPane, on = key === libPaneOpen;
        const dot = key === 'check' && stale ? '<span class="lib-tab-dot" aria-hidden="true"></span>' : '';
        return `<button type="button" role="tab" class="nav-tab set-tab ${on ? 'active' : ''}" data-tab-key="${key}" aria-selected="${on}" onclick="openLibraryPane('${key}')"${dot ? ` title="${esc(t('lib_check_stale'))}"` : ''}>${esc(t(p.dataset.libLabel))}${dot}</button>`;
      }).join(''));
      panes.forEach(p => { p.hidden = p.dataset.libPane !== libPaneOpen; });
      bindTabStripKeys(bar, (name, focus) => openLibraryPane(name, focus));
      bar.scrollLeft = prevScroll;
      const active = bar.querySelector('.set-tab.active');
      scrollStripTo(bar, active);
      requestAnimationFrame(() => scrollStripTo(bar, bar.querySelector('.set-tab.active')));
      const focusTo = focusKey && bar.querySelector(`.set-tab[data-tab-key="${focusKey}"]`);
      if (focusTo) { try { focusTo.focus({ preventScroll: true }); } catch (e) {} }
    }
    window.addEventListener('hashchange', () => {
      if (!document.getElementById('lib-tabs') || TAB !== 'library') return;
      libPaneOpen = '';
      renderLibraryTabs();
      const target = libHashTarget();
      if (target && !target.matches('[data-lib-pane]')) settingsScrollTo(target);
    });
    // Back after a jump (an Overview row) returns to the pane and the place it was made from;
    // Forward lands on the jump's target again
    window.addEventListener('popstate', e => {
      if (!document.getElementById('lib-tabs') || TAB !== 'library') return;
      libPaneOpen = '';
      renderLibraryTabs();
      const s = e.state || {};
      if (typeof s.libScroll === 'number') {
        const y = s.libScroll;
        window.scrollTo({ top: y, behavior: 'instant' });
        requestAnimationFrame(() => window.scrollTo({ top: y, behavior: 'instant' }));
      } else if (s.libTarget) {
        const el = document.getElementById(s.libTarget);
        if (el && !el.closest('[data-lib-pane][hidden]')) settingsScrollTo(el);
      }
    });
    // `target`: the id of a part to land on in that pane (a media's row on Folders, from Overview).
    // `push`: a jump from inside a pane is a step of its own, which Back undoes; the sub-tab bar
    // replaces the entry, as Settings' does.
    function openLibraryPane(name, focusTab = false, target = '', push = false) {
      const url = window.location.pathname + window.location.search + (name === 'overview' ? '' : `#lib-${name}`);
      const cur = history.state && typeof history.state === 'object' ? history.state : {};
      if (push) {
        history.replaceState({ ...cur, libScroll: window.scrollY }, '');
        history.pushState({ libTarget: target }, '', url);
      } else {
        const { libScroll, libTarget, ...rest } = cur;
        history.replaceState(rest, '', url);
      }
      libPaneOpen = name;
      renderLibraryTabs(focusTab);
      const el = target && document.getElementById(target);
      if (el) settingsScrollTo(el); else window.scrollTo({ top: 0, behavior: 'instant' });
    }

    // The line beside Index library says what the app knows without reading the folders: nothing indexed
    // yet, files an older version indexed (read again by the next run), or what is indexed. Whether files
    // were added or changed only Index library's own estimate can tell, so it is not guessed here.
    const LIB_OV_MEDIA = [['subs', 'subs', 'subs.db'], ['books', 'epub', 'epub.db'], ['manga', 'manga', 'manga.db'], ['audio', 'audio', 'audio.db'], ['custom', 'custom', 'custom.db']];
    function libPct(pct) { return pct > 0 && pct < 1 ? '<1%' : `${Math.round(pct)}%`; }
    // `lib` null: still loading, so the line holds its place from the first frame
    function renderLibState(lib, files, rows, failed) {
      const el = document.getElementById('lib-state');
      if (!el) return;
      el.hidden = !MEDIAS_ON.length;
      const outdated = lib ? outdatedMedia(lib).reduce((n, [, count]) => n + count, 0) : 0;
      const known = !!lib && LIB_OV_MEDIA.every(([which, on]) => !MEDIA_ON[on] || lib[which + '_indexed']);
      let kind = 'ok', body;
      // The library's answer failed: said so, not 「読み込み中…」 for good
      if (failed) { kind = 'warn'; body = esc(t('load_failed')); }
      else if (!known) { kind = 'wait'; body = esc(t('lib_updating')); }
      else if (!rows) { kind = 'warn'; body = esc(t('lib_state_empty')); }
      else if (outdated) { kind = 'warn'; body = esc(t('lib_state_outdated', { n: fmt(outdated) })); }
      else body = `<strong>${esc(t('lib_state_indexed'))}</strong><span class="lib-state-counts">${libStateCount('lib_state_files', files)}${libStateCount('lib_state_rows', rows)}</span>`;
      updateIndexBody(el, `<span class="lib-state-dot ${kind}" aria-hidden="true"></span><span class="lib-state-body ${kind}">${body}</span>`);
    }
    // A count keeps its number and its word on one line, and the number stands out: on a narrow
    // screen the counts go under "Indexed" together
    function libStateCount(key, n) {
      const num = esc(fmt(n));
      return `<span class="lib-state-n">${esc(t(key, { n: fmt(n) })).replace(num, `<b>${num}</b>`)}</span>`;
    }
    // One line per media that is on, largest first: its share of the indexed sentences and lines as a bar
    // and its database's size; a press opens the Folders sub-tab at that media. The Audio for books card
    // is asked for again with it, but the first time: the Library's first load asked already, and waits
    // for that answer to show its panes with the card in (initLibraryTab)
    let pairsAsked = null, pairsEarly = false;
    function askPairs() {
      if (pairsEarly) pairsEarly = false;
      else pairsAsked = loadPairs();
    }
    function renderLibraryOverview(lib) {
      const box = document.getElementById('lib-overview');
      if (!box) return;
      const sizes = lib.db_sizes || {};
      const rows = LIB_OV_MEDIA.filter(([, on]) => MEDIA_ON[on]).map(([which, , db]) => ({ which, indexed: lib[which + '_indexed'], size: sizes[db] }));
      const total = rows.reduce((n, r) => n + (r.indexed?.rows || 0), 0);
      renderLibState(lib, rows.reduce((n, r) => n + (r.indexed?.files || 0), 0), total);
      box.hidden = !rows.length;
      if (!rows.length) { box.innerHTML = ''; askPairs(); return; }
      const bytes = rows.reduce((n, r) => n + (r.size || 0), 0);
      rows.sort((a, b) => (b.indexed?.rows || 0) - (a.indexed?.rows || 0));
      updateIndexBody(box, `<h3>${esc(t('lib_ov_title'))}${bytes ? `<span class="lib-ov-total">${esc(fmtBytes(bytes))}</span>` : ''}</h3>
        <div class="lib-ov-list">${rows.map(r => {
          const n = r.indexed?.rows || 0, pct = total ? 100 * n / total : 0;
          const count = !r.indexed ? esc(t('lib_updating')) : n ? `${esc(t('lib_ov_rows_' + r.which, { n: fmt(n) }))} <small>· ${esc(libPct(pct))}</small>` : esc(t('lib_ov_none'));
          return `<button type="button" class="lib-ov-row" onclick="openLibraryPane('folders', false, 'lib-card-${r.which}', true)" title="${esc(t('lib_ov_open', { media: t('set_media_' + r.which) }))}">`
            + `<strong>${esc(t('set_media_' + r.which))}</strong>`
            + `<span class="lib-ov-track" aria-hidden="true"><span class="lib-ov-fill" style="width:${pct.toFixed(1)}%"></span></span>`
            + `<span class="lib-ov-num">${count}</span>`
            + `<span class="lib-ov-size">${r.size == null ? '' : esc(fmtBytes(r.size))}</span></button>`;
        }).join('')}</div>`);
      askPairs();
    }
    // The check at a glance on Overview: when it last ran, how many files, how many are left out, and
    // whether its results may be out of date. No button to the sub-tab: the bar above has it
    let anGlance = null;
    function renderCheckGlance() {
      const box = document.getElementById('lib-check-glance');
      if (!box) return;
      renderLibraryTabs();
      if (nothingToCheck() || (!anGlance && !anRunning)) { box.hidden = true; return; }
      let facts;
      if (anRunning) facts = t('an_running');
      else if (!anReport) facts = t('lib_check_never');
      else {
        const files = Object.entries(anReport.summary || {}).reduce((n, [m, s]) => n + (MEDIA_ON[m] ? s.files || 0 : 0), 0);
        facts = t('an_summary', { files: fmt(files), when: anReport.generated_at });
        const out = anGlance?.filtered?.count || 0;
        if (out) facts += ' · ' + t('lib_check_left_out', { n: fmt(out) });
      }
      box.hidden = false;
      // The chip beside the title, as the other cards' headings carry their figures
      updateIndexBody(box, `<h3>${esc(t('lib_tab_check'))}`
        + (libCheckStale() && !anRunning ? `<span class="lib-chip warn">${esc(t('lib_check_stale'))}</span>` : '')
        + `</h3><div class="facts lib-glance-facts">${esc(facts)}</div>`);
    }

    // Which audiobook reads which book, on Overview above the check: always there, greyed with why
    // while Books or Audiobooks is off (a link to its switch), either has nothing indexed, or an index
    // run or the check runs. The paired books are a list to read; a run is polled
    let pairsLast = null, pairsPoll = null, pairsWhyLast = null;
    async function loadPairs() {
      clearTimeout(pairsPoll);
      let d = null;
      // An answer that failed is said so, never drawn as "nothing indexed"; a busy index is asked again
      try { d = await fetch('/api/library/pairs').then(okJson); } catch (e) { d = { failed: true, busy: !!e.busy }; }
      if (TAB !== 'library') return;
      pairsLast = d;
      renderPairs();
      if (d.busy || (d.state && d.state.running)) pairsPoll = setTimeout(loadPairs, 1000);
    }
    function pairsWhy(d) {
      const off = [['epub', 'books'], ['audio', 'audio']].filter(([m]) => !MEDIA_ON[m]).map(([, which]) => which);
      if (off.length === 2) return t('pairs_why_media_both', { a: t('set_media_books'), b: t('set_media_audio') });
      if (off.length) return t('pairs_why_media', { media: t('set_media_' + off[0]), which: off[0] });
      if (indexRunning || d?.blocked === 'index' || d?.busy) return esc(t('pairs_why_index'));
      if (anRunning || d?.blocked === 'check') return esc(t('pairs_why_check'));
      if (d?.failed) return esc(t('load_failed'));
      if (d && (!d.books_n || !d.audio_n)) return esc(t('pairs_why_empty'));
      return '';
    }
    // Redrawn when what greys it changes (syncRunButtons), not on every call
    function syncPairs() {
      const why = pairsWhy(pairsLast);
      if (why !== pairsWhyLast) renderPairs();
    }
    function renderPairs() {
      const box = document.getElementById('lib-pairs');
      if (!box) return;
      const d = pairsLast || {}, s = d.state || {};
      const why = pairsWhy(pairsLast);
      pairsWhyLast = why;
      const running = !!s.running, locked = !!why || running || !pairsLast;
      const shown = d.ran && MEDIA_ON.epub && MEDIA_ON.audio && d.books_n && d.audio_n;
      const chip = shown && d.stale && !running ? `<span class="lib-chip warn">${esc(t('pairs_stale'))}</span>` : '';
      const aud = a => `${esc(a.title)}${a.volume ? ` <small>${esc(a.volume)}</small>` : ''}${a.heard ? '' : ` <span class="pairs-tag">${esc(t('pairs_no_audio'))}</span>`}`;
      let state = '';
      if (running) state = `<div class="lib-refresh" role="status"><span class="spinner" aria-hidden="true"></span>${esc(t('pairs_running', { done: fmt(s.done || 0), total: fmt(s.total || 0) }))}</div>`;
      else if (s.error) state = `<div class="notice">${esc(t('pairs_failed', { e: s.error }))}</div>`;
      let facts = '', list = '';
      if (pairsLast && !d.ran && !why) facts = esc(t('pairs_never'));
      if (shown) {
        const books = d.books || [];
        const audio = books.reduce((n, b) => n + b.audio.length, 0);
        facts = esc(t('pairs_summary', { books: fmt(books.length), audio: fmt(audio), when: d.ran_at || '' }));
        if (d.stale && !running) facts += `<div class="seg-why">${esc(t('pairs_stale_note'))}</div>`;
        if (books.length) list = `<details class="pairs-list"${pairsOpen(books.length)}><summary>${esc(t('pairs_books_title', { n: fmt(books.length) }))}</summary><ul>`
          + books.map(b => `<li class="pairs-book"><div class="pairs-name"><strong>${esc(b.title)}</strong>${b.author ? ` <small>${esc(b.author)}</small>` : ''}</div><ul>`
            + b.audio.map(a => `<li class="pairs-row"><span class="pairs-what">${aud(a)} <small class="pairs-said">${esc(t('pairs_said', { pct: (a.tried > 0 ? 100 * a.said / a.tried : 0).toFixed(2) }))}</small></span></li>`).join('')
            + '</ul></li>').join('') + '</ul></details>';
      }
      updateIndexBody(box, `<h3>${esc(t('pairs_title'))}${chip}</h3>
        <div class="facts">${esc(t('pairs_lead'))}</div>
        <div class="btns"><button type="button" class="btn" id="pairs-run" onclick="runPairs()"${locked ? ' disabled' : ''}>${esc(t('pairs_run'))}</button>${running ? `<button type="button" class="btn" onclick="stopPairs()">${esc(t('stop_btn'))}</button>` : ''}</div>
        ${why ? `<div class="seg-why pairs-why">${why}</div>` : ''}${state}${facts ? `<div class="facts pairs-facts">${facts}</div>` : ''}${list}`);
      const details = box.querySelector('details.pairs-list');
      if (details) details.ontoggle = () => { pairsOpened = details.open; };
    }
    // The list is open while short (8 books or fewer), until it is opened or closed by hand
    let pairsOpened = null;
    function pairsOpen(n) { return (pairsOpened === null ? n <= 8 : pairsOpened) ? ' open' : ''; }
    async function runPairs() {
      await apiPost('/api/library/pairs/run', {}).catch(() => null);
      loadPairs();
    }
    async function stopPairs() {
      await apiPost('/api/library/pairs/stop', {}).catch(() => null);
      loadPairs();
    }

    async function runIndex() {
      if (!MEDIAS_ON.length) return;
      const only = libScope();
      if (only === 'manga') {
        document.getElementById('lib-note').hidden = true;
        document.getElementById('lib-estimate').innerHTML = '';
        return startIndex(only);
      }
      if (!MEDIA_BOOT.check_asked && only !== 'custom' && !nothingToCheck()) {
        MEDIA_BOOT.check_asked = true;
        let d = null;
        try { d = await fetch('/api/library/analysis?status=1').then(r => r.json()); } catch (e) {}
        apiPost('/api/library/check-asked', {}).catch(() => {});
        if (d && !d.check_asked && !(d.status && d.status.running)) {
          document.getElementById('checkfirst-modal').classList.add('open');
          document.documentElement.style.overflow = 'hidden';
          return;
        }
      }
      if (askUnsaved(only)) return;
      document.getElementById('lib-note').hidden = true;
      const box = document.getElementById('lib-estimate');
      setLibStarting(true);
      box.innerHTML = `<div class="notice">${esc(t('lib_estimating'))}</div>`;
      const est = await fetch('/api/library/estimate' + (only ? `?only=${only}` : '')).then(r => r.json()).catch(() => null);
      const media = (est && est.media) || {};
      const newFiles = Object.entries(media).reduce((a, [k, m]) => a + (MEDIA_ON[k] ? m.new_files || 0 : 0), 0);
      // Finding the audiobooks' silence alone can take long too: its time is shown before it starts
      const scanning = MEDIA_ON.audio && (!only || only === 'audio') && (media.audio?.scan_seconds || 0) >= 60;
      if (!est || est.error || !(newFiles || scanning)) { box.innerHTML = ''; return startIndex(only); }
      box.innerHTML = renderEstimate(est, only);
    }

    let stopKind = null;
    function askStop(kind, outdated) {
      stopKind = kind;
      const m = document.getElementById('stop-modal');
      m.querySelector('h2').textContent = t(kind === 'index' ? 'stop_index_title' : 'stop_check_title');
      m.querySelector('p').textContent = t(kind === 'check' ? 'stop_check_body' : outdated ? 'stop_index_outdated' : 'stop_index_body');
      m.classList.add('open');
      document.documentElement.style.overflow = 'hidden';
    }
    async function closeStop(stop) {
      document.getElementById('stop-modal').classList.remove('open');
      document.documentElement.style.overflow = '';
      if (!stop || !stopKind) return;
      const res = await apiPost(stopKind === 'index' ? '/api/index/stop' : '/api/library/analyse/stop').catch(() => null);
      if (res && stopKind === 'index') renderIndexStatus(res);
      else if (res) renderAnalysisStatus(res);
    }

    function closeCheckFirst(check) {
      document.getElementById('checkfirst-modal').classList.remove('open');
      document.documentElement.style.overflow = '';
      if (!check) return runIndex();
      openLibraryPane('check', false, 'lib-analyse');
      runAnalysis();
    }

    function anUnsaved(only) {
      const S = anReport?.sections || {}, on = m => MEDIA_ON[m] && (!only || only === m);
      const out = { dups: 0, files: 0, reread: on('subs') ? S.reindex?.count || 0 : 0 };
      for (const [k, s] of Object.entries(S)) {
        const [kind, media, reason] = k.split(':');
        if (!on(media)) continue;
        if (kind === 'dup') out.dups += s.size || 0;
        else if (kind === 'find' && anDefaultTicked({ media, reason })) out.files += (s.ids || []).length;
      }
      return out;
    }
    function askUnsaved(only) {
      const key = anReport?.findings_key;
      if (!key || key === anFindingsAsked || !anCanSelect) return false;
      const u = anUnsaved(only);
      if (!u.dups && !u.files && !u.reread) return false;
      anFindingsAsked = key;
      apiPost('/api/library/findings-asked', { key }).catch(() => {});
      const lines = [['dups', 'unsaved_dups'], ['files', 'unsaved_files'], ['reread', 'unsaved_reread']]
        .filter(([k]) => u[k]).map(([k, label]) => `<li>${esc(t(label, { n: fmt(u[k]) }))}</li>`).join('');
      const m = document.getElementById('unsaved-modal');
      m.querySelector('ul').innerHTML = lines;
      const hints = [u.dups ? 'unsaved_hint_dups' : u.files ? 'unsaved_hint_files' : '', u.reread ? 'unsaved_hint_reread' : ''];
      m.querySelector('.unsaved-hint').textContent = hints.filter(Boolean).map(k => t(k)).join(LANG === 'ja' ? '' : ' ');
      m.classList.add('open');
      document.documentElement.style.overflow = 'hidden';
      return true;
    }
    function closeUnsaved(review) {
      document.getElementById('unsaved-modal').classList.remove('open');
      document.documentElement.style.overflow = '';
      if (review === false) return runIndex();
      if (review) openLibraryPane('check', false, 'an-completed');
    }

    function fmtDuration(s) {
      if (s < 60) return t('est_sec');
      const m = Math.round(s / 60);
      return m < 60 ? t('est_min', { n: m }) : t('est_hour', { h: Math.floor(m / 60), m: m % 60 });
    }

    function libScope() {
      return MEDIAS_ON.length === 1 ? MEDIAS_ON[0] : '';
    }

    function syncMediaOn(state) {
      if (!state) return;
      MEDIA_ON.subs = !!state.subs; MEDIA_ON.epub = !!state.books; MEDIA_ON.manga = !!state.manga; MEDIA_ON.custom = !!state.custom; MEDIA_ON.audio = !!state.audio;
      MEDIAS_ON.splice(0, MEDIAS_ON.length, ...MEDIAS_ALL.slice(1).filter(m => MEDIA_ON[m]));
      document.documentElement.classList.toggle('no-heard', !MEDIA_ON.audio);
      const off = list => list.filter(m => !MEDIA_ON[m]).map(m => t('lib_stage_' + m)).join(LANG === 'ja' ? '・' : ', ');
      const list = off(['subs', 'epub', 'manga', 'audio', 'custom']);
      for (const id of ['lib-media-off', 'an-media-off']) {
        const el = document.getElementById(id);
        if (!el) continue;
        el.textContent = list ? t('lib_media_off', { list }) : '';
        el.hidden = !list;
      }
      // Every media off: Folders says so under its lead, with the way to turn one on
      const foldersOff = document.getElementById('lib-folders-off');
      if (foldersOff) {
        if (!MEDIAS_ON.length && !foldersOff.innerHTML) foldersOff.innerHTML = t('lib_folders_all_off');
        foldersOff.hidden = !!MEDIAS_ON.length;
      }
    }

    function renderEstimate(est, only) {
      let rows = '';
      let short = null;
      const EST_MEDIA = { subs: ['subs.db', 'subs_outdated'], epub: ['epub.db', 'books_outdated'], manga: ['manga.db', 'manga_outdated'], audio: ['audio.db', 'audio_outdated'], custom: ['custom.db', 'custom_outdated'] };
      for (const [k, [name, outdatedKey]] of Object.entries(EST_MEDIA)) {
        const m = est.media[k];
        if (!m || !MEDIA_ON[k] || (only && k !== only)) continue;
        const reread = libLast ? libLast[outdatedKey] : 0;
        if (!m.new_files && !m.pending_removals && !reread && !m.tables?.length && !m.scan_seconds) continue;
        rows += `<div>${esc(t('lib_stage_' + k))}</div><div class="num">${esc(t('est_new', { n: fmt(m.new_files) }))}</div>`;
        if (m.pending_removals) rows += `<div></div><div>${esc(t('est_removals', { n: fmt(m.pending_removals) }))}</div>`;
        if (reread) rows += `<div></div><div>${esc(t('est_reread', { n: fmt(reread) }))}</div>`;
        if (m.tables?.length) rows += `<div></div><div>${esc(t('est_tables'))}</div>`;
        if (m.scan_seconds) rows += `<div></div><div>${esc(t('est_scan', { t: fmtDuration(Math.max(60, m.scan_seconds)) }))}</div>`;
        rows += `<div></div><div class="num">${esc(t('est_db', { name, now: fmtBytes(m.db_now), after: fmtBytes(m.db_now + m.db_add) }))}</div>`;
        if (m.disk_free != null && m.db_add > m.disk_free) short = m.disk_free;
      }
      rows += `<div></div><div class="num"><b>${esc(t('est_total', { n: fmtBytes(est.total_bytes) }))}</b></div>`;
      rows += `<div></div><div class="num"><b>${esc(t(est.duration_unknown ? 'est_time_new' : 'est_time', { t: fmtDuration(Math.max(60, est.seconds)), w: est.workers }))}</b></div>`;
      if (est.duration_unknown) rows += `<div></div><div class="an-note">${esc(t('est_extra_work'))}</div>`;
      const warn = est.warn ? `<div class="notice warn">${esc(t('est_warn'))}</div>` : '';
      const disk = short != null ? `<div class="notice warn">${esc(t('est_disk', { free: fmtBytes(short) }))}</div>` : '';
      return `<div class="notice ${est.warn ? 'warn' : ''}">
        <b>${esc(t('est_title'))}</b>
        <div class="estimate-grid">${rows}</div>
        ${warn}${disk}
        <div style="color:var(--text-muted); font-size:0.9em;">${esc(t('est_note'))}</div>
        <div class="btns" style="display:flex; gap:0.5em; margin-top:0.6em;">
          <button class="btn primary" onclick="startIndex('${only}')">${esc(t('est_start'))}</button>
          <button class="btn" onclick="cancelEstimate()">${esc(t('est_cancel'))}</button>
        </div></div>`;
    }

    function cancelEstimate() {
      document.getElementById('lib-estimate').innerHTML = '';
      setLibStarting(false);
    }

    async function startIndex(only, outdated, tables, allowRemoval) {
      document.getElementById('lib-estimate').innerHTML = '';
      setLibStarting(true);
      if (tables) {
        tableRunStartedHere = true;
        document.getElementById('lib-optimize').disabled = true;
      } else document.getElementById('lib-outdated').hidden = true;
      const body = only ? { only } : {};
      if (outdated) body.outdated = true;
      if (tables) body.tables = true;
      if (allowRemoval) body.allow_removal = true;
      const res = await apiPost('/api/index', body).catch(() => null);
      if (!res || !res.started) setLibStarting(false);
      if (res && res.nothing) {
        tableRunStartedHere = false;
        const note = document.getElementById('lib-note');
        note.textContent = t('lib_nothing'); note.className = 'notice warn'; note.hidden = false;
        refreshLibrary();
        return;
      }
      if (!res || !res.started) { tableRunStartedHere = false; refreshLibrary(); return; }
      if (res) renderIndexStatus(res);
      startPolling();
      pollActivity();
    }

    let anPoll = null;
    const AN_ORDER = ['encoding', 'audiobook', 'duplicate','garbled', 'language_review', 'bilingual', 'other_language', 'no_japanese', 'empty_or_wall', 'image_only', 'drm', 'unreadable', 'unsupported', 'html_error', 'duplicate_path'];

    function nothingToCheck() {
      return !MEDIA_ON.subs && !MEDIA_ON.epub && !MEDIA_ON.custom && !(MEDIA_ON.manga && mediaDirs(libLast || {}, 'manga').length > 1);
    }
    let anRunning = false;
    function syncCheckScope() {
      const btn = document.getElementById('an-run');
      if (btn) btn.disabled = nothingToCheck() || libBusy();
      // The sub-tab stays with a line on why there is nothing to check
      const why = document.getElementById('an-nothing');
      if (why) why.hidden = !nothingToCheck();
    }

    // `keepAnswer`: the check a move starts itself keeps the move's answer; one started by hand clears it
    async function runAnalysis(keepAnswer = false) {
      if (nothingToCheck()) return;
      if (!keepAnswer) anAudiobookDone = null;
      const only = libScope() === 'manga' ? '' : libScope();
      await anAct(async () => {
        const res = await apiPost('/api/library/analyse', only ? { only } : {}).catch(() => null);
        if (res) renderAnalysisStatus(res);
      });
      pollAnalysis();
      pollActivity();
    }

    function pollAnalysis() {
      if (anPoll) return;
      const poll = async () => {
        let d;
        try { d = await fetch('/api/library/analysis?status=1').then(r => r.json()); } catch (e) { anPoll = setTimeout(poll, 1000); return; }
        if (TAB !== 'library') { anPoll = null; return; }
        renderAnalysisStatus(d.status);
        if (!d.status.running) { anPoll = null; await loadAnalysis(); pollActivity(); }
        else anPoll = setTimeout(poll, 1000);
      };
      anPoll = setTimeout(poll, 1000);
    }

    // quiet: the Library's first load says what it waits for itself (initLibraryTab)
    async function loadAnalysis(quiet = false) {
      let d;
      if (!quiet) anLoading('an_loading_results');
      const media = ['subs', 'epub', 'manga', 'custom'].filter(m => MEDIA_ON[m]).join(',');
      try { d = await fetch('/api/library/analysis?' + new URLSearchParams({ media })).then(okJson); }
      catch (e) {
        if (isCancel(e)) return;
        if (e.busy) { setTimeout(loadAnalysis, 1000); return; }
        // No report shown yet: the pane says so, never an empty pane
        const box = document.getElementById('an-report');
        if (box && !anReport) box.innerHTML = `<div class="error-text">${esc(t('load_failed'))}</div>`;
        return;
      } finally { if (!quiet) anLoading(null); }
      renderAnalysisStatus(d.status);
      if (d.status.running) pollAnalysis(); else { anViewMedia = media; renderAnalysis(d); }
    }

    function renderAnalysisStatus(s) {
      const btn = document.getElementById('an-run');
      const box = document.getElementById('an-status');
      s = s || {};
      anRunning = !!s.running;
      syncRunButtons();
      renderCheckGlance();
      btn.querySelector('span').textContent = s.running ? t('an_running') : t('an_run');
      if (s.running) {
        const numeric = Number.isFinite(s.total) && s.total > 0;
        const pct = numeric ? Math.min(100, Math.round(100 * s.done / s.total)) : 0;
        const phase = s.phase || 'traversal';
        const count = numeric ? `${fmt(s.done || 0)} / ${fmt(s.total)}`
          : phase === 'reading' && s.total === 0 ? t('an_cached', { n: fmt(s.cached || 0) }) : '';
        updateIndexBody(box, `<div class="progress${numeric ? '' : ' indeterminate'}"><div style="width:${numeric ? pct : 35}%"></div></div>
          <div class="progress-text">${esc(t('an_stage_' + s.stage))} · ${esc(t('an_phase_' + phase))}${count ? ' — ' + esc(count) : ''} ${s.current ? '· ' + esc(s.current) : ''}</div>
          <div class="progress-text">${esc(t('an_elapsed', { e: fmtDuration(s.phase_elapsed ?? Math.max(0, Date.now() / 1000 - (s.started_at || Date.now() / 1000))) }))}${s.remaining == null ? '' : ' · ' + esc(fmtEta(s.remaining, 'index'))}${s.workers ? ' · ' + esc(t('an_workers', { n: fmt(s.workers) })) : ''}</div>
          <div class="btns"><button class="btn" onclick="askStop('check')" ${s.stopping ? 'disabled' : ''}>${esc(t(s.stopping ? 'stopping' : 'stop_btn'))}</button></div>`);
      } else {
        box.innerHTML = s.error ? `<div class="notice err">${esc(t('lib_error', { e: s.error }))}</div>`
          : s.stopped ? `<div class="notice warn">${esc(t('an_stopped'))}</div>` : '';
      }
    }

    const AN_REASON_KEYS = {
      no_japanese: 'an_reason_no_japanese',
      image_only: 'an_why_image_only', drm: 'an_reason_drm', empty_or_wall: 'an_reason_empty_or_wall'
    };
    function anUnreadableWhy(it) {
      const error = String(it.error || ''), d = it.details || {};
      if (error.includes('Invalid UTF-16')) return t('an_why_bad_utf16');
      if (error.includes('Cannot decode as')) return t('an_why_undecodable');
      if (d.binary) return t('an_why_binary');
      if (d.damaged) return t('an_why_damaged');
      if (d.mojibake) return t('an_why_mojibake', { n: fmt(d.mojibake) });
      return '';
    }

    function anReason(reason, media) {
      return t(reason === 'bilingual' && media === 'custom' ? 'an_reason_custom_bilingual' : 'an_reason_' + reason);
    }

    function anWhy(it) {
      if (it.reason === 'duplicate_kept') return t('an_kept');
      if (it.reason === 'duplicate') {
        const keep = it.keep.split(/[\\/]/).pop();
        if (it.how === 'subplz') return t('an_why_subplz', { keep });
        return it.how === 'same_bytes' ? t('an_why_bytes', { keep }) : t('an_why_dup', { keep, pct: Math.round(100 * it.share) });
      }
      if (it.reason === 'html_error' || it.reason === 'unsupported') return '';
      if (it.reason === 'audiobook') return '';
      if (it.reason === 'unreadable') return anUnreadableWhy(it);
      if (AN_REASON_KEYS[it.reason]) return t(AN_REASON_KEYS[it.reason]);
      if (it.reason === 'garbled' && it.media === 'epub') return t('an_why_garbled', { lines: fmt(it.lines), n: fmt(it.details?.replacement_lines || 0) });
      const counts = t('an_why_lang', { lines: fmt(it.lines), ja: fmt(it.ja), zh: fmt(it.zh), en: fmt(it.en) });
      return it.read_only ? `${counts} · ${t('an_encoding_read_only')}` : counts;
    }

    const AN_PAGE = 200;
    const AN_FILTERABLE = ['bilingual', 'other_language', 'language_review', 'image_only', 'drm', 'garbled', 'unreadable', 'unsupported', 'html_error', 'no_japanese', 'empty_or_wall'];
    let anSections = [], anReport = null, anView = '', anViewMedia = '', anFindingsAsked = null;
    let anPicked = new Set(), anUnpicked = new Set(), anRecheck = new Set(), anRecheckKeys = { dups: [], other: [] };
    let anGroups = new Map(), anIdMedia = new Map(), anGroupMedia = new Map();
    const anChoice = new Map();
    let anDraftGeneration = null, anCanSelect = true;
    const anSavedKey = f => `${f.media}\t${f.name}`;
    const anKeyEntry = key => { const at = key.indexOf('\t'); return { media: key.slice(0, at), name: key.slice(at + 1) }; };
    const anSectionsOf = prefix => Object.entries(anReport?.sections || {}).filter(([k]) => k.startsWith(prefix));
    function anDefaultTicked(i) {
      return AN_FILTERABLE.includes(i.reason) && i.reason !== 'language_review'
        && !(i.reason === 'bilingual' && i.media === 'custom') && !(i.reason === 'garbled' && i.media === 'epub');
    }
    function anStored(key) { try { return JSON.parse(store.get(key, 'null')); } catch (_) { return null; } }
    function anSaveDraft() {
      store.set('aobana_library_draft', JSON.stringify({ generation: anDraftGeneration,
        picked: [...anPicked], unpicked: [...anUnpicked],
        choices: [...anChoice] }));
    }
    function anRestoreDraft(generation) {
      const draft = anStored('aobana_library_draft');
      anChoice.clear();
      anPicked = new Set(anSectionsOf('find:').flatMap(([k, s]) => anDefaultTicked({ media: k.split(':')[1], reason: k.split(':')[2] }) ? s.ids || [] : []));
      anUnpicked = new Set();
      if (!anCanSelect) { anPicked.clear(); anDraftGeneration = generation; return; }
      if (draft && draft.generation === generation) {
        if (Array.isArray(draft.picked)) anPicked = new Set(draft.picked);
        if (Array.isArray(draft.unpicked)) anUnpicked = new Set(draft.unpicked);
        for (const [id, choice] of Array.isArray(draft.choices) ? draft.choices : []) {
          if (choice && typeof choice === 'object' && (choice.all === true || typeof choice.keeper === 'string')) anChoice.set(id, choice);
        }
      }
      anDraftGeneration = generation;
    }
    function anNotice(key) {
      const notice = anStored('aobana_library_notice');
      return notice && notice.key === key ? `<div class="notice ok">${esc(t(notice.key, { n: fmt(notice.n) }))}</div>` : '';
    }
    const AN_REPAIR_REASONS = { 'Native ruby markup in stored text': 'an_repair_native', 'Stored text garbled': 'an_repair_garbled',
      'Stored text differs': 'an_repair_text',
      'No Japanese dialogue': 'an_reason_no_japanese',
      'ASS content named .srt': 'an_repair_ass_srt', 'Dot-millisecond timecodes': 'an_repair_dot_time', 'UTF-16': 'an_repair_encoding', 'CP932': 'an_repair_encoding' };
    function anEncodingError(code) {
      const key = code === 'read_only' ? 'an_encoding_read_only' : 'an_encoding_err_' + code;
      return I18N.ja[key] ? t(key) : '';
    }
    function anRepairReason(reason) {
      return String(reason || '').split('; ').map(part => {
        const key = AN_REPAIR_REASONS[part];
        if (key) return t(key, { e: part });
        if (part.startsWith('Ignored malformed ASS override: ')) return t('an_repair_override', { tag: part.slice(32) });
        const lines = part.match(/^Line count (\d+) -> (\d+)$/);
        if (lines) return t('an_repair_lines', { now: fmt(Number(lines[1])), n: fmt(Number(lines[2])) });
        return part;
      }).join(' · ');
    }
    function anDecisionNotice(key, n, media) {
      const previous = anStored('aobana_library_notice');
      store.set('aobana_library_notice', JSON.stringify({ key, n, at: Date.now() / 1000,
        media: [...new Set([...(previous?.media || []), ...media])] }));
    }
    function anReveal(media, path) {
      if (ON_PHONE || !path || !['subs', 'epub', 'custom'].includes(media)) return '';
      return `<button type="button" class="reveal-btn" data-media="${esc(media)}" data-check="${encodeURIComponent(path)}" onclick="revealInFolder(event, this)" aria-label="${esc(t('reveal'))}" title="${esc(t('reveal'))}">${REVEAL_SVG}</button>`;
    }
    const anInRoot = (root, path) => root ? root.replace(/[\\/]+$/, '') + (root.includes('\\') ? '\\' : '/') + path.replace(/[\\/]/g, root.includes('\\') ? '\\' : '/') : path;
    function anRow(it) {
      if (it.reason === 'duplicate_path') return `<label class="an-row"><span></span><span class="name">${esc(anInRoot(it.root, it.path))}</span><span class="why">${esc(anInRoot(it.first_root, it.path))}</span></label>`;
      const label = it.media === 'epub' && it.title ? `${it.title}${it.author ? ' / ' + it.author : ''} — ${it.path}` : it.path;
      const box = AN_FILTERABLE.includes(it.reason)
        ? `<input type="checkbox" class="an-pick" value="${it.id}" ${anPicked.has(Number(it.id)) ? 'checked' : ''} ${anCanSelect ? '' : 'disabled'}>` : '<span></span>';
      return `<label class="an-row">${box}<span class="name">${esc(label)}${anReveal(it.media, it.path)}</span><span class="why">${esc(anWhy(it))}</span></label>`;
    }
    function anFilteredRow(f) {
      const evidence = f.language_evidence;
      const language = ['bilingual', 'other_language', 'language_review'].includes(f.reason);
      const detail = language ? `<span class="an-evidence">${evidence ? esc(t('an_why_lang', Object.fromEntries(['lines','ja','zh','en'].map(k => [k, fmt(evidence[k])]))))
        + ' · ' + esc(t('an_evidence_' + f.evidence_state)) + (evidence.check_at ? ' · ' + esc(evidence.check_at) : '') : esc(t('an_evidence_unavailable'))}</span>` : '';
      return `<label class="an-row"><input type="checkbox" class="an-unpick" value="${esc(anSavedKey(f))}" ${anUnpicked.has(anSavedKey(f)) ? 'checked' : ''}>
        <span class="name">${esc(t('an_stage_' + f.media))} · ${esc(f.name)}${f.exists === false ? ' ' + esc(t('an_missing')) : anReveal(f.media, f.path || f.name)}</span>
        <span class="why">${esc(anReason(f.reason, f.media))}${f.keep ? ' · ' + esc(t('an_kept_is', { keep: f.keep.split(/[\\/]/).pop() })) : ''}${detail}</span></label>`;
    }
    function anNote(reason, media) {
      for (const key of [`an_note_${media}_${reason}`, 'an_note_' + reason]) {
        const text = t(key);
        if (text !== key) return `<div class="an-note">${esc(text)}</div>`;
      }
      return '';
    }
    function anRecheckRow(it) {
      const key = anSavedKey(it);
      const counts = it.lines ? ' · ' + t('an_why_lang', { lines: fmt(it.lines), ja: fmt(it.ja), zh: fmt(it.zh), en: fmt(it.en) }) : it.error ? ' · ' + it.error : '';
      return `<label class="an-row"><input type="checkbox" class="an-recheck" value="${esc(key)}" ${anRecheck.has(key) ? 'checked' : ''}>
        <span class="name">${esc(t('an_stage_' + it.media))} · ${esc(it.path)}${anReveal(it.media, it.path)}</span>
        <span class="why">${esc(t('an_recheck_why', { was: anReason(it.saved, it.media), now: it.now ? anReason(it.now, it.media) : t('an_recheck_clear') }) + counts)}</span></label>`;
    }
    function anSection(units, draw, size, summary, bar = '', after = '', key = '') {
      const sec = Array.isArray(units) ? { units, count: units.length, left: units.reduce((n, u) => n + size(u), 0) }
        : { name: units.name, units: [], count: units.count, left: units.left ?? units.count, ids: units.ids, keys: units.keys };
      const idx = anSections.push(Object.assign(sec, { draw, size, shown: 0 })) - 1;
      return `<details class="an-section" data-an="${idx}" data-an-key="${esc(key)}"><summary>${summary}</summary>${bar}<div class="an-list"></div>${after}</details>`;
    }
    function anQuery(extra) {
      return new URLSearchParams({ view: anView, media: anViewMedia, ...extra });
    }
    async function anDrawMore(details) {
      const idx = Number(details.dataset.an), sec = anSections[idx], list = details.querySelector('.an-list');
      if (!sec || !list || sec.busy) return;
      if (sec.name && sec.shown >= sec.units.length && sec.units.length < sec.count) {
        sec.busy = true;
        const res = await fetch('/api/library/analysis/page?' + anQuery({ section: sec.name, offset: sec.units.length })).then(r => r.json()).catch(() => null);
        sec.busy = false;
        if (anSections[idx] !== sec || !res) return;
        if (res.stale) { loadAnalysis(); return; }
        if (sec.name.startsWith('dup:')) res.rows.forEach(g => {
          anGroups.set(g.id, g);
          const c = anChoice.get(g.id);
          if (c && !c.all && !(g.members.some(m => m.name === c.keeper) && anCanKeep(g, c.keeper))) anChoice.delete(g.id);
        });
        sec.units.push(...res.rows);
        if (!res.rows.length) sec.count = sec.units.length;
      }
      if (sec.shown >= sec.units.length) return;
      let html = '', rows = 0;
      while (sec.shown < sec.units.length && rows++ < AN_PAGE) {
        const u = sec.units[sec.shown++]; html += sec.draw(u); sec.left -= sec.size(u);
      }
      list.querySelector('.an-more')?.remove();
      list.insertAdjacentHTML('beforeend', html + (sec.shown < sec.count
        ? `<button type="button" class="an-more sidebar-more">${esc(t('sidebar_more', { n: fmt(sec.left) }))}</button>` : ''));
    }
    function wireAnalysis(box) {
      if (box.dataset.wired) return;
      box.dataset.wired = '1';
      box.addEventListener('toggle', e => {
        const d = e.target;
        if (d.matches('details.an-section[data-an]') && d.open && !d.querySelector('.an-list').children.length) anDrawMore(d);
      }, true);
      box.addEventListener('scroll', e => {
        const s = e.target;
        if (s.classList?.contains('an-list') && s.scrollTop + s.clientHeight > s.scrollHeight - 400) anDrawMore(s.closest('details'));
      }, { capture: true, passive: true });
      box.addEventListener('click', e => {
        const more = e.target.closest('.an-more'); if (more) anDrawMore(more.closest('details'));
        const apply = e.target.closest('[data-an-apply]'); if (apply) anApplyGroup(apply.dataset.anApply);
        const all = e.target.closest('[data-an-apply-all]'); if (all) anApplyAll(all.dataset.anApplyAll);
      });
      box.addEventListener('change', e => {
        const cb = e.target;
        if (cb.classList.contains('an-pick')) (cb.checked ? anPicked.add(Number(cb.value)) : anPicked.delete(Number(cb.value)));
        else if (cb.classList.contains('an-unpick')) (cb.checked ? anUnpicked.add(cb.value) : anUnpicked.delete(cb.value));
        else if (cb.classList.contains('an-recheck')) (cb.checked ? anRecheck.add(cb.value) : anRecheck.delete(cb.value));
        else if (cb.classList.contains('an-keeper')) {
          const id = cb.dataset.group;
          if (!cb.value) anChoice.delete(id);
          else anChoice.set(id, cb.value === 'all' ? { all: true, by: 'hand' } : { keeper: cb.value.slice(2), by: 'hand' });
          anSaveDraft(); anRedrawGroups([id]); anSaveButton(); return;
        } else return;
        anSaveDraft(); anSelectLabel(cb.closest('details.an-section')); anSaveButton();
      });
    }
    function renderFiltered(saved) {
      const bar = `<div class="btns"><button type="button" class="btn an-all" data-filtered="1" onclick="selectAllSection(this)">${esc(t('an_select_all'))}</button></div>`;
      let html = `<section class="an-part" id="an-saved"><h3>${esc(t('an_filtered_title'))} (${fmt(saved.count)})</h3><div class="facts">${esc(t('an_saved_lead'))}</div>`;
      const blocks = [];
      for (const media of ['subs', 'epub', 'custom']) {
        if (!MEDIA_ON[media]) continue;
        const sections = saved.sections.filter(s => s.media === media);
        const reasons = [...AN_ORDER, ...new Set(sections.filter(s => !AN_ORDER.includes(s.reason)).map(s => s.reason))];
        let block = '';
        for (const reason of reasons) {
          const s = sections.find(x => x.reason === reason);
          if (s) block += anSection({ name: s.key, count: s.count, keys: null }, anFilteredRow, () => 1,
            `${esc(t('an_stage_' + media))} · ${esc(anReason(reason, media))} (${fmt(s.count)})`, anNote(reason, media) + bar, '', 'saved:' + media + ':' + reason);
        }
        if (block) blocks.push(block);
      }
      html += blocks.join('<hr class="an-divider">');
      return html + `<div class="btns an-after"><button class="btn primary" id="an-restore" onclick="unfilterPicked()" ${anUnpicked.size ? '' : 'disabled'}>${esc(t('an_unfilter'))}</button></div><div id="an-restore-msg">${anNotice('an_unfiltered')}</div></section>`;
    }
    const AN_EQUIVALENT = { subs: 0.9, epub: 0.5, custom: 0.8 };
    function anCanKeep(g, name) {
      return name === g.keeper || g.members.every(m => (g.comparisons?.[name]?.[m.name] ?? 0) >= (AN_EQUIVALENT[g.media] || 1));
    }
    function anNeedsExclusion(g, m, keeper = g.keeper) {
      return m.name !== keeper && (!m.saved || m.saved.reason === 'duplicate' && m.saved.keep !== keeper);
    }
    function anDuplicateChoices() {
      return [...anChoice].flatMap(([id, c]) => {
        const g = anGroups.get(id);
        if (!g) return [c.all ? { group: id, keep_all: true } : { group: id, keeper: c.keeper }];
        if (c.all) return g.members.some(m => m.saved?.reason === 'duplicate') ? [{ group: g.id, keep_all: true }] : [];
        const exclude = g.members.filter(m => anNeedsExclusion(g, m, c.keeper)).map(m => m.name);
        const restore = g.members.some(m => m.name === c.keeper && m.saved?.reason === 'duplicate');
        return exclude.length || restore ? [{ group: g.id, keeper: c.keeper, exclude }] : [];
      });
    }
    function anSaveButton() {
      const save = document.getElementById('an-save');
      const busy = libBusy();
      if (save) save.disabled = busy || !anCanSelect || !anPicked.size && !anDuplicateChoices().length;
      const restore = document.getElementById('an-restore'); if (restore) restore.disabled = busy || !anUnpicked.size;
      for (const [id, dups] of [['an-recheck-include', false], ['an-recheck-keep', false], ['an-recheck-dups-include', true]]) {
        const b = document.getElementById(id);
        if (b) b.disabled = busy || !anRecheckKeys[dups ? 'dups' : 'other'].some(key => anRecheck.has(key));
      }
    }
    function renderAnalysis(d) {
      const box = document.getElementById('an-report'); wireAnalysis(box);
      if (d?.error) { box.innerHTML = `<div class="notice err">${esc(t('lib_error', { e: d.error }))}</div>`; return; }
      const r = d?.report, S = r?.sections || {};
      const generation = JSON.stringify([r?.selection_generation || r?.generation || 'no-report', r?.roots || {}, d?.current_roots || {}, d?.data_dir || '']);
      const open = new Set(generation === anDraftGeneration ? [...box.querySelectorAll('details.an-section[open]')].map(n => n.dataset.anKey) : []);
      anReport = r; anView = d?.view || ''; anCanSelect = d?.selection_valid !== false; anSections = []; anGroups = new Map();
      anFindingsAsked = d?.findings_asked ?? null;
      anRecheckKeys = { dups: S['recheck-dups']?.keys || [], other: S.recheck?.keys || [] };
      const rechecked = new Set([...anRecheckKeys.dups, ...anRecheckKeys.other]);
      anRecheck = new Set([...anRecheck].filter(key => rechecked.has(key)));
      anIdMedia = new Map(anSectionsOf('find:').flatMap(([k, s]) => (s.ids || []).map(id => [id, k.split(':')[1]])));
      anGroupMedia = new Map(anSectionsOf('dup:').flatMap(([k, s]) => s.groups.map(([id]) => [id, k.split(':')[1]])));
      if (generation !== anDraftGeneration) {
        anRestoreDraft(generation);
        anRecheckKeys.dups.forEach(key => anRecheck.add(key));
      }
      anPicked = new Set([...anPicked].filter(id => anIdMedia.has(id)));
      for (const [id, c] of anChoice) if (!anGroupMedia.has(id)) anChoice.delete(id);
      let html = `<section class="an-part" id="an-completed"><h3>${esc(t('an_completed_title'))}</h3>` + anAudiobookBlock(d);
      if (!r) html += `<div class="facts">${esc(t('an_no_completed'))}</div>`;
      else {
        const files = Object.entries(r.summary || {}).reduce((n, [m, s]) => n + (MEDIA_ON[m] ? s.files || 0 : 0), 0);
        html += `<div class="facts">${esc(t('an_summary', { files: fmt(files), when: r.generated_at }))}</div>`;
        const queued = S.pending?.count || 0, repair = S.reindex?.count || 0, rechecks = rechecked.size;
        if (repair || rechecks) html += `<div class="facts">${esc(t('an_act_lead'))}</div>`;
        const attempt = r.last_attempt;
        if (attempt && !attempt.running && (attempt.stopped || attempt.error || !attempt.finished_at)) html += `<div class="notice warn">${esc(t('an_interrupted_snapshot', {
          when: new Date((attempt.finished_at || attempt.started_at) * 1000).toLocaleString(), done: fmt(attempt.done || 0), total: fmt(attempt.total || 0), stage: t('an_stage_' + attempt.stage) }))}</div>`;
        const conversions = attempt?.encoding_results || [];
        if (conversions.length) {
          const converted = conversions.filter(i => i.status === 'converted').length, failed = conversions.filter(i => i.status === 'failed');
          if (converted) html += `<div class="notice ok">${esc(t('an_encoding_result', { n: fmt(converted), dir: d.backups_dir || '' }))}</div>`;
          if (failed.length) html += `<div class="notice warn">${esc(t('an_encoding_failed_count', { f: fmt(failed.length) }))}</div>`
            + anSection(failed, i => `<div class="an-row"><span></span><span class="name">${esc(i.name)}${anReveal('subs', i.name)}</span><span class="why">${esc(anEncodingError(i.error))}</span></div>`, () => 1, esc(t('an_encoding_failures')), '', '', 'encoding-failures');
        }
        if (queued) html += anSection({ name: 'pending', count: queued }, i => `<div class="an-row an-queued"><span></span><span class="name">${esc(i.name)}${anReveal('subs', i.name)}</span><span class="why">${esc(anRepairReason(i.reason))}</span></div>`, () => 1,
          esc(t('an_pending_title', { n: fmt(queued) })), `<div class="an-note">${esc(t('an_pending_lead'))}</div>`, '', 'pending');
        if (r.pending_refresh_error) html += `<div class="notice warn">${esc(t('an_apply_failed'))}</div>`;
        if (repair) html += anSection({ name: 'reindex', count: repair }, i => `<div class="an-row"><span></span><span class="name">${esc(i.path)}${anReveal('subs', i.path)}</span><span class="why">${esc(anRepairReason(i.reason))}</span></div>`, () => 1,
          esc(t('an_repair_summary', { n: fmt(repair) })), '', `<div class="btns an-after"><button class="btn primary" data-run-lock onclick="repairSubtitles()" ${libBusy() ? 'disabled' : ''}>${esc(t('an_repair'))}</button></div><div class="an-note">${esc(t('an_reindex_notice'))}</div>`, 'reindex');
        const recheckDups = anRecheckKeys.dups.length, recheckOther = anRecheckKeys.other.length;
        if (recheckDups) html += anSection({ name: 'recheck-dups', count: recheckDups, keys: anRecheckKeys.dups }, anRecheckRow, () => 1,
          esc(t('an_recheck_dups_title', { n: fmt(recheckDups) })),
          `<div class="an-note">${esc(t('an_recheck_dups_lead'))}</div><div class="btns"><button type="button" class="btn an-all" data-recheck="1" onclick="selectAllSection(this)">${esc(t('an_select_all'))}</button></div>`,
          `<div class="btns an-after"><button class="btn primary" id="an-recheck-dups-include" onclick="recheckDecide(false, true)">${esc(t('an_unfilter'))}</button></div><div id="an-recheck-dups-msg">${anNotice('an_recheck_dups_included')}</div>`, 'recheck-dups');
        else html += anNotice('an_recheck_dups_included');
        if (recheckOther) html += anSection({ name: 'recheck', count: recheckOther, keys: anRecheckKeys.other }, anRecheckRow, () => 1,
          esc(t('an_recheck_title', { n: fmt(recheckOther) })),
          `<div class="an-note">${esc(t('an_recheck_lead'))}</div><div class="btns"><button type="button" class="btn an-all" data-recheck="1" onclick="selectAllSection(this)">${esc(t('an_select_all'))}</button></div>`,
          `<div class="btns an-after"><button class="btn primary" id="an-recheck-include" onclick="recheckDecide(false)">${esc(t('an_unfilter'))}</button><button class="btn primary" id="an-recheck-keep" onclick="recheckDecide(true)">${esc(t('an_recheck_keep'))}</button></div><div id="an-recheck-msg">${anNotice('an_recheck_kept')}${anNotice('an_recheck_included')}</div>`, 'recheck');
        const blocks = [];
        for (const media of ['subs', 'epub', 'manga', 'custom']) {
          if (!MEDIA_ON[media]) continue;
          let findings = '';
          for (const reason of AN_ORDER) {
            const dups = reason === 'duplicate' && S['dup:' + media], list = S[`find:${media}:${reason}`];
            if (dups) {
              const size = g => g.members.filter(m => anNeedsExclusion(g, m)).length;
              findings += anSection({ name: 'dup:' + media, count: dups.count, left: dups.size }, duplicateGroupHtml, size,
                `${esc(t('an_stage_' + media))} · ${esc(t('an_reason_duplicate'))} (${fmt(dups.size)})`,
                anNote('duplicate', media) + `<div class="btns"><button type="button" class="btn" data-an-apply-all="${media}" ${anCanSelect ? '' : 'disabled'}>${esc(t(anAppliedAll(media) ? 'an_unapply_all' : 'an_apply_all'))}</button></div>`, '', 'find:' + media + ':' + reason);
            } else if (list) {
              const bar = AN_FILTERABLE.includes(reason) ? `<div class="btns"><button type="button" class="btn an-all" onclick="selectAllSection(this)" ${anCanSelect ? '' : 'disabled'}>${esc(t('an_select_all'))}</button></div>` : '';
              const action = reason === 'encoding' && media === 'subs' ? `<div class="btns an-after"><button class="btn primary" data-run-lock onclick="repairEncoding()" ${libBusy() ? 'disabled' : ''}>${esc(t('an_encoding_repair'))}</button></div><div class="an-note">${esc(t('an_encoding_notice', { dir: d.backups_dir || '' }))}</div>`
                : reason === 'audiobook' && media === 'subs' ? anAudiobookAction(d) : '';
              findings += anSection({ name: `find:${media}:${reason}`, count: list.count, ids: list.ids || [] }, anRow, () => 1, `${esc(t('an_stage_' + media))} · ${esc(anReason(reason, media))} (${fmt(list.count)})`, anNote(reason, media) + bar, action, 'find:' + media + ':' + reason);
              if (reason === 'duplicate') findings += `<div class="notice warn">${esc(t('an_apply_failed'))}</div>`;
            }
          }
          if (findings) blocks.push(findings);
        }
        html += `<div class="an-findings${repair || queued || rechecks ? ' an-after-reindex' : ''}">`
          + (blocks.length ? `<div class="facts">${esc(t('an_completed_lead'))}</div>` : '');
        if (!anCanSelect) html += `<div class="notice warn">${esc(t('an_apply_failed'))}</div>`;
        html += blocks.join('<hr class="an-divider">') || `<div class="an-note">${esc(t('an_none'))}</div>`;
        html += `<div class="btns an-after"><button class="btn primary" id="an-save" onclick="filterFlagged()">${esc(t('an_filter'))}</button></div><div id="an-move-msg">${anNotice('an_filtered_done')}</div></div>`;
      }
      box.innerHTML = html + '</section>' + renderFiltered(d?.filtered || { count: 0, sections: [] });
      box.querySelectorAll('details.an-section').forEach(el => { if (open.has(el.dataset.anKey)) { el.open = true; anDrawMore(el); } });
      anSelectLabels(box); anSaveButton(); anSaveDraft();
      anGlance = d || {}; renderCheckGlance();
    }
    function anSectionPicks(details) {
      const sec = details && anSections[Number(details.dataset.an)]; if (!sec) return null;
      if (details.querySelector('.an-all[data-filtered]')) return { ids: sec.keys, set: anUnpicked };
      if (details.querySelector('.an-all[data-recheck]')) return { ids: sec.keys, set: anRecheck };
      return { ids: sec.ids, set: anPicked };
    }
    function anAllTicked(p) { return !!p.ids?.length && p.ids.every(id => p.set.has(id)); }
    function anSelectLabel(details) {
      const btn = details?.querySelector('.an-all'), p = btn && anSectionPicks(details);
      if (p) btn.textContent = t(anAllTicked(p) ? 'an_deselect_all' : 'an_select_all');
    }
    function anSelectLabels(box) { box.querySelectorAll('details.an-section').forEach(anSelectLabel); }
    function anSyncBoxes(details) {
      details.querySelectorAll('.an-pick').forEach(cb => { cb.checked = anPicked.has(Number(cb.value)); });
      details.querySelectorAll('.an-unpick').forEach(cb => { cb.checked = anUnpicked.has(cb.value); });
      details.querySelectorAll('.an-recheck').forEach(cb => { cb.checked = anRecheck.has(cb.value); });
    }
    async function selectAllSection(btn) {
      const details = btn.closest('.an-section'), sec = details && anSections[Number(details.dataset.an)];
      if (sec && sec.keys === null) {
        btn.disabled = true;
        const res = await fetch('/api/library/analysis/keys?' + anQuery({ section: sec.name })).then(r => r.json()).catch(() => null);
        btn.disabled = false;
        if (res?.stale) { loadAnalysis(); return; }
        if (!res?.keys || anSections[Number(details.dataset.an)] !== sec) return;
        sec.keys = res.keys;
      }
      const p = anSectionPicks(details); if (!p?.ids) return;
      const untick = anAllTicked(p); p.ids.forEach(id => (untick ? p.set.delete(id) : p.set.add(id)));
      anSyncBoxes(details); anSelectLabel(details); anSaveButton(); anSaveDraft();
    }
    function anOptionLabel(g, m) {
      if (g.media === 'epub' && m.title) return `${m.title}${m.author ? ' / ' + m.author : ''} — ${m.path}`;
      return m.hints?.services?.length ? `${m.path} · ${m.hints.services.join(', ')}` : m.path;
    }
    function duplicateGroupHtml(group) {
      const c = anChoice.get(group.id), keeper = c?.keeper || group.keeper, off = anCanSelect ? '' : 'disabled';
      const options = [`<option value="" ${c ? '' : 'selected'}>${esc(t('an_choice_none'))}</option>`,
        ...group.members.map(m => {
          const ok = anCanKeep(group, m.name);
          const tag = m.name === group.keeper ? t('an_recommended_tag') : ok ? '' : t('an_not_same_tag');
          return `<option value="${esc('m:' + m.name)}" ${c?.keeper === m.name ? 'selected' : ''} ${ok ? '' : 'disabled'}>${esc(anOptionLabel(group, m) + (tag ? ' ' + tag : ''))}</option>`;
        }),
        ...(c?.all || group.members.some(m => m.saved?.reason === 'duplicate') ? [`<option value="all" ${c?.all ? 'selected' : ''}>${esc(t('an_choice_all'))}</option>`] : [])];
      const restore = c?.keeper && group.members.some(m => m.name === c.keeper && m.saved?.reason === 'duplicate');
      const rule = t(group.reason === 'subplz' ? 'an_subplz_rule' : group.reason === 'same_bytes' ? 'an_bytes_rule' : group.reason === 'similar_text' ? 'an_custom_near_rule' : group.media === 'custom' ? 'an_custom_rule' : group.media === 'epub' ? 'an_book_rule' : 'an_match_rule');
      let html = `<div class="an-dup-group" data-group="${esc(group.id)}"><div class="an-group-head">`
        + `<label class="an-keeper-label">${esc(t('an_keeper'))}<select class="an-keeper" data-group="${esc(group.id)}" ${off}>${options.join('')}</select></label>`
        + `<div class="btns"><button type="button" class="btn" data-an-apply="${esc(group.id)}" ${off}>${esc(t(c?.by === 'apply' ? 'an_unapply' : 'an_apply'))}</button><span class="facts">${esc(rule)}</span></div>`
        + (restore ? `<div class="facts">${esc(t('an_keeper_restore', { name: c.keeper }))}</div>` : '') + '</div>';
      for (const m of group.members) {
        const share = m.name === keeper ? (c ? t('an_kept') : t('an_recommended'))
          : keeper === group.keeper ? t(group.media === 'epub' ? 'an_reciprocal_book' : 'an_reciprocal', { a: Math.round(100 * m.overlap[0]), b: Math.round(100 * m.overlap[1]) })
          : t('an_match_keeper', { pct: Math.round(100 * (group.comparisons?.[keeper]?.[m.name] ?? 0)) });
        const why = [share, c && !c.all && anNeedsExclusion(group, m, keeper) ? t('an_left_out_on_save') : '',
          m.saved ? t('an_saved_exclusion') : '', m.hints?.services?.length ? m.hints.services.join(', ') : ''].filter(Boolean).join(' · ');
        html += `<div class="an-row ${c?.all || m.name === keeper ? 'kept' : ''}"><span></span><span class="name">${esc(m.path)}${anReveal(group.media, m.path)}</span><span class="why">${esc(why)}</span></div>`;
      }
      return html + '</div>';
    }
    function anListedGroups(media) { return anReport?.sections?.['dup:' + media]?.groups || []; }
    function anAppliedAll(media) {
      return anListedGroups(media).some(([id]) => anChoice.get(id)?.by === 'all');
    }
    function anRedrawGroups(ids) {
      const want = new Set(ids);
      const focused = document.activeElement?.classList?.contains('an-keeper') ? document.activeElement.dataset.group : null;
      document.querySelectorAll('#an-report .an-dup-group').forEach(el => {
        const g = want.has(el.dataset.group) && anGroups.get(el.dataset.group);
        if (g) el.outerHTML = duplicateGroupHtml(g);
      });
      if (focused && want.has(focused)) document.querySelector(`#an-report select.an-keeper[data-group="${CSS.escape(focused)}"]`)?.focus();
      document.querySelectorAll('#an-report [data-an-apply-all]').forEach(b => { b.textContent = t(anAppliedAll(b.dataset.anApplyAll) ? 'an_unapply_all' : 'an_apply_all'); });
    }
    function anApplyGroup(id) {
      const g = anGroups.get(id);
      if (!g || !anCanSelect) return;
      if (anChoice.get(id)?.by === 'apply') anChoice.delete(id); else anChoice.set(id, { keeper: g.keeper, by: 'apply' });
      anSaveDraft(); anRedrawGroups([id]); anSaveButton();
    }
    function anApplyAll(media) {
      if (!anCanSelect) return;
      const groups = anListedGroups(media);
      if (anAppliedAll(media)) groups.forEach(([id]) => { if (anChoice.get(id)?.by === 'all') anChoice.delete(id); });
      else groups.forEach(([id, keeper]) => { if (!anChoice.has(id)) anChoice.set(id, { keeper, by: 'all' }); });
      anSaveDraft(); anRedrawGroups(groups.map(([id]) => id)); anSaveButton();
    }
    // A change the check refused, in words: indexing, no answer from the server, or anything else (a code never shown)
    function anFailed(res) {
      const key = res.error === 'busy' ? 'an_err_busy' : res.error === 'network' ? 'an_err_offline' : 'an_apply_failed';
      return `<div class="notice warn">${esc(t(key))}</div>`;
    }
    function repairSubtitles() {
      return anAct(async () => {
        const res = await apiPost('/api/library/repair', { generation: anReport.generation }).catch(() => ({ error: 'network' }));
        if (res.error) { anMessage(anFailed(res)); return; }
        await loadAnalysis();
      });
    }
    function repairEncoding() {
      return anAct(async () => {
        const res = await apiPost('/api/library/encoding-repair', { generation: anReport.generation }).catch(() => ({ error: 'network' }));
        if (res.error) { anMessage(anFailed(res)); return; }
        renderAnalysisStatus(res.status); if (res.started) pollAnalysis();
      });
    }
    let anAudiobookDone = null;
    function anAudiobookAction(d) {
      const ab = d?.audiobooks || {}, lock = `data-run-lock ${libBusy() ? 'disabled' : ''}`;
      const move = ab.folder ? `<button class="btn primary" ${lock} onclick="moveAudiobooks()">${esc(t('an_audiobook_move'))}</button>` : '';
      const note = !ab.folder ? t(ab.why === 'off' ? 'an_audiobook_off' : 'an_audiobook_no_folder')
        : ab.audio_folder ? t('an_audiobook_move_note_audio', { dir: ab.folder, audio: ab.audio_folder }) : t('an_audiobook_move_note', { dir: ab.folder });
      // Said before the press, in the note's place: on another disk nothing moves, the press lists what to move by hand
      const disk = ab.folder && ab.other_disk ? `<div class="notice warn">${esc(t('an_audiobook_other_disk'))}</div>` : '';
      return `<div class="btns an-after">${move}<button class="btn primary" ${lock} onclick="keepAudiobooks()">${esc(t('an_audiobook_keep'))}</button></div>${disk || `<div class="an-note">${esc(note)}</div>`}<div id="an-audiobook-msg"></div>`;
    }
    function anAudiobookWhy(back, reason) {
      const key = (back ? 'an_audiobook_back_why_' : 'an_audiobook_why_') + reason;
      return I18N.ja[key] ? ' — ' + t(key) : '';
    }
    function anAudiobookBlock(d) {
      return `<div id="an-audiobook-top">${anAudiobookTop(d?.audiobooks)}</div>`;
    }
    function anAudiobookTop(state) {
      const pending = state?.pending, done = anAudiobookDone;
      let html = pending ? `<div class="facts">${esc(t('an_audiobook_moved_line', { n: fmt(pending.count), when: pending.at }))}</div>`
        + `<div class="btns"><button class="btn primary" data-run-lock onclick="moveAudiobooksBack()" ${libBusy() ? 'disabled' : ''}>${esc(t('an_audiobook_back'))}</button></div><div id="an-audiobook-back-msg"></div>` : '';
      if (!done) return html;
      const back = done.op === 'back';
      if (done.op === 'keep') return html + `<div class="notice ok">${esc(t('an_audiobook_kept_done', { n: fmt(done.kept) }))}</div>`;
      if (done.moved || done.audio) {
        const said = [t(back ? 'an_audiobook_back_done' : 'an_audiobook_moved_done', { n: fmt(done.moved), dir: done.dir || '' })];
        if (done.audio) said.push(t(back ? 'an_audiobook_back_audio' : 'an_audiobook_moved_audio', { audio: fmt(done.audio) }));
        said.push(t('an_audiobook_index'));
        html += `<div class="notice ok">${esc(said.join(LANG === 'ja' ? '' : ' '))}</div>`;
      }
      if (done.skipped?.length) html += `<div class="notice warn">${esc(t(back ? 'an_audiobook_back_skipped' : 'an_audiobook_skipped', { n: fmt(done.skipped.length) }))}<ul>`
        + capList(done.skipped.map(s => s.path + anAudiobookWhy(back, s.reason))) + '</ul></div>';
      if (done.by_hand?.length) html += `<div class="notice warn">${esc(t('an_audiobook_by_hand'))}<ul>` + capList(done.by_hand.map(m => `${m.from} → ${m.to}`)) + '</ul></div>';
      return html;
    }
    function anAudiobookFailed(res) {
      const key = res.error === 'off' ? 'an_audiobook_off' : res.error === 'no_folder' ? 'an_audiobook_no_folder' : '';
      return key ? `<div class="notice warn">${esc(t(key))}</div>` : anFailed(res);
    }
    async function audiobookAct(url, op, slot, body = {}) {
      let done = false;
      await anAct(async () => {
        const res = await apiPost(url, body).catch(() => ({ error: 'network' }));
        if (res.error) { anMessage(anAudiobookFailed(res), slot); return; }
        anAudiobookDone = { ...res, op, dir: res.state?.folder || '' };
        done = true;
      });
      if (!done) return;
      const top = document.getElementById('an-audiobook-top');
      if (top && anAudiobookDone.state) top.innerHTML = anAudiobookTop(anAudiobookDone.state);
      if (op === 'keep') await loadAnalysis(); else { await refreshLibrary(); await runAnalysis(true); }
    }
    function moveAudiobooks() { return audiobookAct('/api/library/audiobooks/move', 'move', 'an-audiobook-msg', { generation: anReport.generation }); }
    function keepAudiobooks() { return audiobookAct('/api/library/audiobooks/keep', 'keep', 'an-audiobook-msg', { generation: anReport.generation }); }
    function moveAudiobooksBack() { return audiobookAct('/api/library/audiobooks/move-back', 'back', 'an-audiobook-back-msg'); }
    function anMessage(html, id = 'an-move-msg') {
      for (const slot of html ? [id] : ['an-move-msg', 'an-restore-msg']) { const el = document.getElementById(slot); if (el) el.innerHTML = html; }
    }
    async function anWithProgress(large, request) {
      if (!large) return request;
      const spin = document.querySelector('#lib-analyse .an-busy');
      const note = document.createElement('span'); note.className = 'an-note an-progress';
      let timer = null, done = false;
      const poll = async () => {
        const p = await fetch('/api/library/filter/progress').then(r => r.json()).catch(() => null);
        if (done) return;
        if (p?.running && p.total) {
          const left = p.done ? p.elapsed / p.done * (p.total - p.done) : null;
          note.textContent = [`${fmt(p.done)} / ${fmt(p.total)}`, fmtEta(left, 'filter')].filter(Boolean).join(' · ');
          if (spin?.isConnected && !note.isConnected) spin.after(note);
        }
        timer = setTimeout(poll, 1000);
      };
      timer = setTimeout(poll, 500);
      try { return await request; } finally { done = true; clearTimeout(timer); note.remove(); }
    }
    function filterFlagged() { return anAct(saveFlagged); }
    function unfilterPicked() { return anAct(includePicked); }
    function recheckDecide(keep, dups = false) { return anAct(() => saveRecheck(keep, dups)); }
    async function saveFlagged() {
      const ids = [...anPicked].filter(id => anIdMedia.has(id)), choices = anDuplicateChoices();
      if (!ids.length && !choices.length) return;
      const btn = document.getElementById('an-save'); if (btn) btn.disabled = true;
      const files = ids.length + choices.reduce((n, c) => n + (c.exclude?.length ?? 1), 0);
      const res = await anWithProgress(files > 500, apiPost('/api/library/filter', { ids, choices, generation: anReport.selection_generation || anReport.generation }).catch(() => ({ error: 'network' })));
      if (res.error) { anMessage(`<div class="notice warn">${esc(res.error === 'busy' ? t('an_err_busy') : t('an_apply_failed'))}</div>`); anSaveButton(); return; }
      anChoice.clear(); anPicked.clear(); anSaveDraft();
      anDecisionNotice('an_filtered_done', res.saved + res.included,
        [...ids.map(id => anIdMedia.get(id)), ...choices.map(c => anGroupMedia.get(c.group))].filter(Boolean));
      await loadAnalysis(); await refreshLibrary();
    }
    async function includePicked() {
      const entries = [...anUnpicked].map(anKeyEntry);
      if (!entries.length) return;
      const btn = document.getElementById('an-restore'); if (btn) btn.disabled = true;
      const res = await apiPost('/api/library/unfilter', { entries }).catch(() => ({ error: 'network' }));
      if (res.error) { anMessage(anFailed(res), 'an-restore-msg'); anSaveButton(); return; }
      anUnpicked.clear(); anSaveDraft(); anDecisionNotice('an_unfiltered', res.unfiltered, entries.map(e => e.media));
      await loadAnalysis(); await refreshLibrary();
    }
    async function saveRecheck(keep, dups) {
      const picked = anRecheckKeys[dups ? 'dups' : 'other'].filter(key => anRecheck.has(key));
      const entries = picked.map(anKeyEntry);
      if (!entries.length) return;
      for (const id of ['an-recheck-include', 'an-recheck-keep', 'an-recheck-dups-include']) { const b = document.getElementById(id); if (b) b.disabled = true; }
      const res = await apiPost(keep ? '/api/library/keep-left-out' : '/api/library/unfilter', { entries }).catch(() => ({ error: 'network' }));
      if (res.error) { anMessage(anFailed(res), dups ? 'an-recheck-dups-msg' : 'an-recheck-msg'); anSaveButton(); return; }
      picked.forEach(key => anRecheck.delete(key));
      anDecisionNotice(keep ? 'an_recheck_kept' : dups ? 'an_recheck_dups_included' : 'an_recheck_included', keep ? res.kept : res.unfiltered, entries.map(e => e.media));
      await loadAnalysis(); if (!keep) await refreshLibrary();
    }


    let libPollGeneration = 0;
    let libPollRun = null;
    function startPolling() {
      if (libPoll || TAB !== 'library') return;
      const generation = ++libPollGeneration;
      const poll = async () => {
        if (generation !== libPollGeneration || TAB !== 'library') return;
        let s;
        const after = libLogRun ? `?since=${libLogSeq}&run=${encodeURIComponent(libLogRun)}` : '';
        try { s = await fetch('/api/index/status' + after).then(r => r.json()); } catch (e) {}
        if (generation !== libPollGeneration || TAB !== 'library') return;
        if (s) {
          if (libPollRun && s.run_id && libPollRun !== s.run_id) {
            libPollRun = s.run_id;
          }
          renderIndexStatus(s);
        }
        if (s && !s.running) {
          libPoll = null;
          libPollRun = null;
          pollActivity(); refreshLibrary(); loadAnalysis();
        } else {
          libPoll = setTimeout(poll, 1000);
        }
      };
      libPoll = setTimeout(poll, 1000);
    }
    window.addEventListener('pagehide', () => {
      ++libPollGeneration;
      ++libPageGeneration;
      if (libPoll) clearTimeout(libPoll);
      if (libRefreshTimer) clearTimeout(libRefreshTimer);
      if (figPoll) clearTimeout(figPoll);
      if (anPoll) clearTimeout(anPoll);
      libPoll = null;
      libRefreshTimer = figPoll = anPoll = null;
    });

    function updateIndexBody(target, html) {
      const template = document.createElement('template');
      template.innerHTML = html;
      function patch(parent, fresh) {
        [...fresh.childNodes].forEach((next, i) => {
          let old = parent.childNodes[i];
          if (!old || old.nodeType !== next.nodeType || old.nodeName !== next.nodeName) {
            if (old) parent.replaceChild(next.cloneNode(true), old);
            else parent.appendChild(next.cloneNode(true));
            return;
          }
          if (old.nodeType === Node.TEXT_NODE) {
            if (old.nodeValue !== next.nodeValue) old.nodeValue = next.nodeValue;
          } else if (old.nodeType === Node.ELEMENT_NODE) {
            [...old.attributes].forEach(a => { if (!next.hasAttribute(a.name)) old.removeAttribute(a.name); });
            [...next.attributes].forEach(a => { if (old.getAttribute(a.name) !== a.value) old.setAttribute(a.name, a.value); });
            patch(old, next);
          }
        });
        while (parent.childNodes.length > fresh.childNodes.length) parent.lastChild.remove();
      }
      patch(target, template.content);
    }

    let libLogSeq = 0;
    let libLogRun = null;
    let libLogFollow = true;
    function updateIndexLog(box, s) {
      let log = box.querySelector('details.log');
      if (!log) {
        log = document.createElement('details'); log.className = 'log';
        const summary = document.createElement('summary'); summary.textContent = t('lib_log');
        const controls = document.createElement('div'); controls.className = 'btns';
        const copy = document.createElement('button'); copy.className = 'btn'; copy.textContent = t('lib_log_copy');
        const follow = document.createElement('button'); follow.className = 'btn'; follow.textContent = t('lib_log_pause');
        const pre = document.createElement('pre');
        copy.onclick = () => copyToClipboard(pre.textContent);
        follow.onclick = () => {
          libLogFollow = !libLogFollow;
          follow.textContent = t(libLogFollow ? 'lib_log_pause' : 'lib_log_follow');
        };
        controls.append(copy, follow); log.append(summary, controls, pre); box.append(log);
      }
      const pre = log.querySelector('pre');
      const atEnd = pre.scrollHeight - pre.scrollTop - pre.clientHeight < 24;
      const rows = s.log || [];
      if (s.run_id && s.run_id !== libLogRun) {
        pre.replaceChildren(); libLogSeq = 0; libLogRun = s.run_id;
      }
      const first = (s.log_seq ?? rows.length) - rows.length + 1;
      for (let i = Math.max(0, libLogSeq - first + 1); i < rows.length; ++i) pre.appendChild(document.createTextNode(rows[i] + '\n'));
      libLogSeq = Math.max(libLogSeq, first + rows.length - 1);
      while (pre.childNodes.length > 2000 && !window.getSelection()?.toString()) pre.firstChild.remove();
      log.hidden = !pre.childNodes.length;
      if (libLogFollow && atEnd && !window.getSelection()?.toString()) pre.scrollTop = pre.scrollHeight;
    }

    const LINE_COUNTED_PHASES = ['preparation', 'writing'];
    const phaseCount = s => t(['removals', 'levels', 'silences'].includes(s.phase) ? 'lib_phase_files' : 'lib_phase_lines',
                              { d: fmt(s.phase_done), n: fmt(s.phase_total) });
    function libErrorText(s) {
      if (s.error === 'companion_conflict') {
        const files = (s.folder_errors || []).filter(e => e.error === 'companion_conflict').map(e => e.file);
        return t('lib_err_companion_conflict', { file: files.join(LANG === 'ja' ? '、' : ', ') });
      }
      if (s.error === 'companion_migration_failed') return t('lib_err_companion_failed');
      return t('lib_error', { e: s.error });
    }
    function renderIndexStatus(s) {
      const btn = document.getElementById('lib-run');
      const box = document.getElementById('lib-status');
      s = s || {};
      const decision = anStored('aobana_library_notice');
      if (decision && !s.running && !s.error && !s.stopped && !s.tables && !s.repair
          && s.started_at > decision.at && s.finished_at && !s.failed?.length
          && !s.root_missing?.length && !s.root_not_set?.length && !Object.keys(s.removal_held || {}).length
          && decision.media?.every(media => s.stages?.includes(media))) {
        store.del('aobana_library_notice'); anMessage('');
      }
      let body = box.querySelector('.index-main');
      if (!body) { body = document.createElement('div'); body.className = 'index-main'; box.replaceChildren(body); }
      if (tableRunStartedHere && s.started_at && !s.running) {
        optimizeDoneThisVisit = !!(s.tables && !s.error && !s.stopped);
        tableRunStartedHere = false;
        if (libLast) renderOutdated(libLast);
      }
      indexRunning = !!s.running;
      if (s.running || s.finished_at || s.error || s.stopped) libStarting = false;
      syncRunButtons();
      btn.querySelector('span').textContent = s.running ? t('lib_running') : t('lib_run');
      if (!s.started_at) {
        const u = s.unfinished;
        updateIndexBody(body, u ? `<div class="notice warn">${esc(t(u.error ? 'lib_unfinished_failed' : u.outdated ? 'lib_unfinished_outdated' : 'lib_unfinished'))}</div>` : '');
        return;
      }
      let html = '';
      if (s.running) {
        const pct = s.total ? Math.round(100 * s.done / s.total) : 0;
        html += `<div class="progress"><div style="width:${pct}%"></div></div>
          <div class="progress-text">${esc(t('lib_stage_' + s.stage))} — ${s.phase
            ? esc(t('lib_phase_' + s.phase)) + (s.phase_total && !LINE_COUNTED_PHASES.includes(s.phase) ? ' ' + esc(phaseCount(s)) : '')
            : (s.current ? esc(s.current) : '')}</div>
          <div class="progress-text">${esc(t(s.total ? 'lib_phase_counts_of' : 'lib_phase_counts', { p: fmt(s.prepared_done || 0), n: fmt(s.total || 0), c: fmt(s.committed_done || 0) }))}${s.remaining == null ? '' : ' · ' + esc(fmtEta(s.remaining, 'index-phase'))}</div>
          <div class="btns"><button class="btn" onclick="askStop('index', ${s.outdated ? 'true' : 'false'})" ${s.stopping ? 'disabled' : ''}>${esc(t(s.stopping ? 'stopping' : 'stop_btn'))}</button></div>`;
      } else {
        const results = s.results || {};
        if (s.error) html += `<div class="notice err">${esc(libErrorText(s))}</div>`;
        else if (s.stopped) html += `<div class="notice warn">${esc(t('lib_stopped'))}</div>`;
        else if (s.tables) html += `<div class="notice ok">${esc(t('lib_tables_ready'))}</div>`;
        else html += `<div class="notice ok">${esc(t('lib_done'))} <a href="/">${esc(t('lib_done_search'))} →</a></div>`;
        const stages = ['subs', 'epub', 'manga', 'audio', 'custom'].filter(k => results[k]);
        if (stages.length) {
          html += `<table class="summary-table"><tr><th></th><th>${esc(t('lib_col_new'))}</th><th>${esc(t('lib_col_same'))}</th><th>${esc(t('lib_col_removed'))}</th></tr>`;
          stages.forEach(k => {
            const r = results[k];
            html += `<tr><td>${esc(t('lib_stage_' + k))}</td><td>${fmt(r.indexed)}</td><td>${fmt(r.unchanged)}</td><td>${fmt(r.removed)}</td></tr>`;
          });
          html += '</table>';
        }
        if (s.json_unsupported) html += `<div class="notice">${esc(t('lib_json_unsupported', { n: fmt(s.json_unsupported) }))}</div>`;
      }
      (s.root_not_set || []).forEach(st => {
        html += `<div class="notice">${esc(t('lib_root_not_set', { s: t('lib_stage_' + st) }))}</div>`;
      });
      (s.root_missing || []).forEach(st => {
        html += `<div class="notice warn">${esc(t('lib_root_missing', { s: t('lib_stage_' + st) }))}</div>`;
      });
      const held = Object.keys(s.removal_held || {}).filter(st => ['subs', 'epub', 'manga', 'custom', 'audio'].includes(st));
      if (!s.running && held.length) {
        held.forEach(st => {
          const h = s.removal_held[st];
          html += `<div class="notice warn">${esc(t('lib_removal_held', { s: t('lib_stage_' + st), gone: fmt(h.gone), indexed: fmt(h.indexed) }))}</div>`;
        });
        const only = '[' + held.map(st => `'${st}'`).join(',') + ']';
        html += `<div class="btns"><button class="btn" onclick="startIndex(${only}, false, false, true)">${esc(t('lib_remove_anyway'))}</button></div>`;
      }
      if ((s.skipped_clash || []).length) {
        html += `<div class="notice warn">${esc(t('lib_skipped_clash'))}<ul>${capList(s.skipped_clash, s.skipped_clash_total)}</ul></div>`;
      }
      if ((s.failed || []).length) {
        html += `<div class="notice err">${esc(t('lib_failed'))}<ul>${capList(s.failed, s.failed_total)}</ul></div>`;
      }
      updateIndexBody(body, html);
      updateIndexLog(box, s);
    }

