    let libPoll = null;
    let libLast = null;
    let tableRunStartedHere = false;
    let optimizeDoneThisVisit = false;
    // The tables card, once shown, stays on this visit, as done once the tables are built: it goes
    // when the Library tab or its sub-tab changes (settings.js#renderOutdated)
    let tablesCardHeld = false;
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
                                                    ['audio', f.audio_disk, libLast.audio_indexed, libLast.audio_dir],
                                                    ...MEDIA_ADDED.map(m => [m, f[m + '_disk'], libLast[m + '_indexed'], (libLast[m + '_dirs'] || [])[0] ?? null])]) {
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
      tablesCardHeld = false;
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
        settingsScrollTo(part);
      }
      // Awaited, so the panes show with the check's card and the Audio for books card in
      // (app.js#settleTabPanel); a link to a part lands on it again once the cards above it are in
      if (!checked) anLoading('an_loading_results');
      await analysis;
      if (pairsAsked) await pairsAsked.catch(() => {});
      anLoading(null);
      if (part) settingsScrollTo(part);
    }

    // One pane at a time, as Settings has (settings.js#renderSettingsTabs): Overview first, then Folders
    // and Library Check, the workers at the bottom of Overview.
    // The open pane is kept in the address, #lib-folders or #lib-check, so a reload or a link lands on it,
    // and in the store, so the tab opens on it again (app.js#openKeptSubTab).
    let libPaneOpen = '';
    function libHashTarget() {
      // An address that is not valid percent-encoding (#%E0) lands on no part, as an unknown one
      let id;
      try { id = decodeURIComponent(window.location.hash.slice(1)); } catch { return null; }
      if (!id) return null;
      return document.querySelector(`[data-lib-pane="${CSS.escape(id.replace(/^lib-/, ''))}"]`) || document.getElementById(id);
    }
    // The check's results may no longer match the files (selection_valid), or come from an older Check (results_old):
    // a dot on its sub-tab, seen from any
    function libCheckStale() { return !!anReport && (!anCanSelect || anOld); }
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
        const dot = key === 'check' && stale ? '<span class="tab-dot warn" aria-hidden="true"></span>' : '';
        return `<button type="button" role="tab" class="nav-tab set-tab ${on ? 'active' : ''}" data-tab-key="${key}" aria-selected="${on}" onclick="openLibraryPane('${key}')"${dot ? ` title="${esc(t('lib_check_stale'))}"` : ''}>${esc(t(p.dataset.libLabel))}${dot}</button>`;
      }).join(''));
      panes.forEach(p => { p.hidden = p.dataset.libPane !== libPaneOpen; });
      markLibDoneShown();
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
      if (name !== libPaneOpen && tablesCardHeld) {
        tablesCardHeld = false;
        if (libLast) renderOutdated(libLast);
      }
      libPaneOpen = name;
      renderLibraryTabs(focusTab);
      const el = target && document.getElementById(target);
      if (el) settingsScrollTo(el); else window.scrollTo({ top: 0, behavior: 'instant' });
    }

    // The line beside Index library says what the app knows without reading the folders: nothing indexed
    // yet, files an older version indexed (read again by the next run), or what is indexed. Whether files
    // were added or changed only Index library's own estimate can tell, so it is not guessed here.
    const LIB_OV_MEDIA = [['subs', 'subs', 'subs.db'], ['books', 'epub', 'epub.db'], ['manga', 'manga', 'manga.db'], ['audio', 'audio', 'audio.db'],
      ...MEDIA_ADDED.map(m => [m, m, m + '.db']), ['custom', 'custom', 'custom.db']];
    function libPct(pct) { return pct > 0 && pct < 1 ? '<1%' : `${Math.round(pct)}%`; }
    // `lib` null: still loading, so the line holds its place from the first frame
    function renderLibState(lib, files, rows, failed) {
      const el = document.getElementById('lib-state');
      if (!el) return;
      el.hidden = !MEDIAS_ON.length;
      const stale = lib ? outdatedMedia(lib) : [];
      const outdated = stale.reduce((n, [, count]) => n + count, 0);
      const known = !!lib && LIB_OV_MEDIA.every(([which, on]) => !MEDIA_ON[on] || lib[which + '_indexed']);
      let kind = 'ok', body;
      // The library's answer failed: said so, not 「読み込み中…」 for good
      if (failed) { kind = 'warn'; body = esc(t('load_failed')); }
      else if (lib?.db_dir_missing) { kind = 'warn'; body = esc(t('db_dir_missing', { path: lib.db_dir_missing })); }
      // Counts being taken again after a run are the old ones: zero from an empty library said
      // 「まだ何もインデックスされていません」 right above 「インデックスの作成が完了しました」
      else if (!known || (lib.updating && !rows)) { kind = 'wait'; body = esc(t('lib_updating')); }
      else if (!rows) { kind = 'warn'; body = esc(t('lib_state_empty')); }
      else if (outdated) { kind = 'warn'; body = esc(t('lib_state_outdated', { n: fmt(outdated), list: outdatedList(stale) })); }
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
      const box = document.getElementById('lib-overview-box');
      if (!box) return;
      const sizes = lib.db_sizes || {};
      const rows = LIB_OV_MEDIA.filter(([, on]) => MEDIA_ON[on]).map(([which, , db]) => ({ which, indexed: lib[which + '_indexed'], size: sizes[db], unreadable: !!lib[which + '_unreadable'] }));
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
          const chip = r.unreadable ? ` <span class="lib-chip warn">${esc(t('lib_ov_unreadable'))}</span>` : '';
          return `<button type="button" class="lib-ov-row" onclick="openLibraryPane('folders', false, 'lib-card-${r.which}', true)" title="${esc(t('lib_ov_open', { media: t('set_media_' + r.which) }))}">`
            + `<strong>${esc(t('set_media_' + r.which))}${chip}</strong>`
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
      if (d?.blocked === 'tables') return esc(t('pairs_why_tables'));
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

    // One press at a time: a second click while the first still asked whether a check had run
    // estimated behind the check-first window
    let runIndexFlight = false;
    async function runIndex() {
      if (runIndexFlight || libStarting) return;
      runIndexFlight = true;
      try { return await runIndexOnce(); } finally { runIndexFlight = false; }
    }
    async function runIndexOnce() {
      if (!MEDIAS_ON.length) return;
      const only = libScope();
      // The databases' folder away: said at once, before anything is asked or estimated (startIndex)
      const now = await fetch('/api/index/status').then(okJson).catch(() => null);
      if (now?.db_dir_missing) {
        document.getElementById('lib-note').hidden = true;
        return startIndex(only);
      }
      if (only === 'manga') {
        document.getElementById('lib-note').hidden = true;
        document.getElementById('lib-estimate').innerHTML = '';
        return startIndex(only);
      }
      if (!MEDIA_BOOT.check_asked && only !== 'custom' && !nothingToCheck()) {
        let d = null;
        try { d = await fetch('/api/library/analysis?status=1').then(r => r.json()); } catch (e) {}
        if (d && d.check_asked) {
          MEDIA_BOOT.check_asked = true;
        } else if (d && !d.check_asked && !(d.status && d.status.running)) {
          // Mark and persist check_asked only when the question is actually drawn
          MEDIA_BOOT.check_asked = true;
          apiPost('/api/library/check-asked', {}).catch(() => {});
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
      // Aobana not reached: said here, and nothing started: it went on to start the run, which failed
      // too and left the Folders tab saying it could not load
      if (!est) { box.innerHTML = `<div class="notice warn">${esc(t('error'))}</div>`; setLibStarting(false); return; }
      const media = (est && est.media) || {};
      const newFiles = Object.entries(media).reduce((a, [k, m]) => a + (MEDIA_ON[k] ? m.new_files || 0 : 0), 0);
      // A pass over the audio alone (the audiobooks' silence) can take long too: its time is shown before it starts
      const scanning = Object.entries(media).some(([k, m]) => MEDIA_ON[k] && (!only || only === k) && (m.scan_seconds || 0) >= 60);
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
      const kind = stopKind;
      const res = await apiPost(kind === 'index' ? '/api/index/stop' : '/api/library/analyse/stop').catch(() => null);
      if (res && kind === 'index') renderIndexStatus(res);
      else if (res) renderAnalysisStatus(res);
      // Not reached: said under the run it was meant to stop, which goes on
      else {
        const box = document.getElementById(kind === 'index' ? 'lib-status' : 'an-status');
        if (box) box.insertAdjacentHTML('beforeend', `<div class="notice warn">${esc(t('error'))}</div>`);
      }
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
      MEDIA_ADDED.forEach(m => { MEDIA_ON[m] = !!state[MEDIA_KIND[m]]; });
      MEDIAS_ON.splice(0, MEDIAS_ON.length, ...MEDIAS_ALL.slice(1).filter(m => MEDIA_ON[m]));
      document.documentElement.classList.toggle('no-heard', !MEDIA_ON.audio);
      const off = list => list.filter(m => !MEDIA_ON[m]).map(m => t('lib_stage_' + m)).join(LANG === 'ja' ? '・' : ', ');
      const list = off(MEDIA_SHOWN);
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
      const EST_MEDIA = { subs: ['subs.db', 'subs_outdated'], epub: ['epub.db', 'books_outdated'], manga: ['manga.db', 'manga_outdated'], audio: ['audio.db', 'audio_outdated'],
        ...Object.fromEntries(MEDIA_ADDED.map(m => [m, [m + '.db', m + '_outdated']])), custom: ['custom.db', 'custom_outdated'] };
      for (const [k, [name, outdatedKey]] of Object.entries(EST_MEDIA)) {
        const m = est.media[k];
        if (!m || !MEDIA_ON[k] || (only && k !== only)) continue;
        // Or the estimate's own count where it is larger: an audiobook whose state changed with no
        // format raise is read again, though the summary counts only an older format
        const reread = Math.max(libLast ? libLast[outdatedKey] || 0 : 0, m.reread_files || 0);
        if (!m.new_files && !m.pending_removals && !reread && !m.tables?.length && !m.scan_seconds) continue;
        const figs = [esc(t('est_new', { n: fmt(m.new_files) }))];
        if (m.pending_removals) figs.push(esc(t('est_removals', { n: fmt(m.pending_removals) })));
        if (reread) figs.push(esc(t('est_reread', { n: fmt(reread) })));
        if (m.tables?.length) figs.push(esc(t('est_tables')));
        if (m.scan_seconds) figs.push(esc(t(I18N.en['est_scan_' + k] ? 'est_scan_' + k : 'est_scan', { t: fmtDuration(Math.max(60, m.scan_seconds)) })));
        const db = esc(t('est_db', { name, now: fmtBytes(m.db_now), after: fmtBytes(m.db_now + m.db_add) }));
        rows += `<div class="est-item"><div class="est-name">${esc(t('lib_stage_' + k))}</div>${figs.map(f => `<div>${f}</div>`).join('')}<div class="est-db">${db}</div></div>`;
        if (m.disk_free != null && m.db_add > m.disk_free) short = m.disk_free;
      }
      let sums = `<div>${esc(t('est_total', { n: fmtBytes(est.total_bytes) }))}</div>`;
      sums += `<div>${esc(t(est.duration_unknown ? 'est_time_new' : 'est_time', { t: fmtDuration(Math.max(60, est.seconds)), w: est.workers }))}</div>`;
      if (est.duration_unknown) sums += `<div class="an-note">${esc(t('est_extra_work'))}</div>`;
      const warn = est.warn ? `<div class="notice warn">${esc(t('est_warn'))}</div>` : '';
      const disk = short != null ? `<div class="notice warn">${esc(t('est_disk', { free: fmtBytes(short) }))}</div>` : '';
      return `<div class="notice estimate">
        <div class="est-title">${esc(t('est_title'))}</div>
        <div class="est-list">${rows}</div>
        <div class="est-sum">${sums}</div>
        ${warn}${disk}
        <div class="est-note">${esc(t('est_note'))}</div>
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
        note.textContent = t(res.folder_missing ? 'lib_nothing_missing' : 'lib_nothing'); note.className = 'notice warn'; note.hidden = false;
        refreshLibrary();
        return;
      }
      if (res?.db_dir_missing) {
        tableRunStartedHere = false;
        refreshLibrary();
        return;
      }
      if (!res || !res.started) {
        tableRunStartedHere = false;
        // Not started and no run to show for it (refused, unreachable, or another program writing
        // the index): say so; refreshLibrary draws the outdated note again
        if (!res || !res.running) {
          const note = document.getElementById('lib-note');
          note.textContent = t('lib_not_started'); note.className = 'notice warn'; note.hidden = false;
        }
        refreshLibrary();
        return;
      }
      if (res) renderIndexStatus(res);
      startPolling();
      pollActivity();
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
        // An answer that is not a status (busy, an error) is asked again: read as one, it ended the poll mid-run
        try { s = await fetch('/api/index/status' + after).then(r => r.ok ? r.json() : null); } catch (e) {}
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
          // The run's end is the activity poll's too: a short run (最適化する) can start and end between two of
          // its polls, never seen busy, and the tabs' dots stayed as they were until the page was loaded again
          activityBusy = true;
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
      return t('lib_error', { e: runErrorText(s) });
    }
    // Why a run or a Check failed, where the server knows it (library._failure_reason); else its own words
    const RUN_ERROR_KEYS = { disk_full: 'lib_err_disk_full', db_write: 'lib_err_db_write', killed: 'lib_err_killed' };
    function runErrorText(s) {
      return Object.hasOwn(RUN_ERROR_KEYS, s.error_reason || '') ? t(RUN_ERROR_KEYS[s.error_reason]) : s.error;
    }
    // A finished run's green notice, its table and its files that could not be read show until the Library tab
    // is left: the run's finish time is kept as seen when the page goes, and a run seen is not announced again.
    // Seen is on screen: a run that ends while another sub-tab is open, or this tab is behind another, waits.
    // A run that failed or was stopped, and the warnings, stay
    const LIB_DONE_SEEN = 'aobana_lib_done_seen';
    let libDoneShown = null, libDoneDrawn = null;
    function markLibDoneShown() {
      if (libDoneDrawn && libPaneOpen === 'overview' && document.visibilityState === 'visible') libDoneShown = libDoneDrawn;
    }
    document.addEventListener('visibilitychange', markLibDoneShown);
    window.addEventListener('pagehide', () => { if (libDoneShown) store.set(LIB_DONE_SEEN, String(libDoneShown)); });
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
      const seen = !s.running && !s.error && !s.stopped && !!s.finished_at && store.get(LIB_DONE_SEEN) === String(s.finished_at);
      if (s.running) {
        // A pass after the files (loudness, silence, removals, a table) fills the bar again by its own count, or
        // moves without one
        const ownPhase = s.phase && !LINE_COUNTED_PHASES.includes(s.phase);
        const numeric = ownPhase ? s.phase_total > 0 : s.total > 0;
        const pct = !numeric ? 0 : Math.min(100, Math.round(100 * (ownPhase ? (s.phase_done || 0) / s.phase_total : s.done / s.total)));
        // Two tones while the files are read: light for read, solid for saved. The workers read ahead,
        // so the saved part alone stood empty for the first minute of a big run
        const read = !ownPhase && numeric ? Math.max(pct, Math.min(100, Math.round(100 * (s.prepared_done || 0) / s.total))) : null;
        html += `<div class="progress${numeric || !ownPhase ? '' : ' indeterminate'}${read == null ? '' : ' two-tone'}">${read == null ? '' : `<div class="read" style="width:${read}%"></div>`}<div style="width:${numeric || !ownPhase ? pct : 35}%"></div></div>
          <div class="progress-text">${esc(t('lib_stage_' + s.stage))} — ${s.phase
            ? esc(t('lib_phase_' + s.phase)) + (s.phase_total && !LINE_COUNTED_PHASES.includes(s.phase) ? ' ' + esc(phaseCount(s)) : '')
            : (s.current ? esc(s.current) : '')}</div>
          <div class="progress-text">${esc(t(s.total ? 'lib_phase_counts_of' : 'lib_phase_counts', { p: fmt(s.prepared_done || 0), n: fmt(s.total || 0), c: fmt(s.committed_done || 0) }))}${s.remaining == null ? '' : ' · ' + esc(fmtEta(s.remaining, 'index-phase'))}</div>
          <div class="btns"><button class="btn" onclick="askStop('index', ${s.outdated ? 'true' : 'false'})" ${s.stopping ? 'disabled' : ''}>${esc(t(s.stopping ? 'stopping' : 'stop_btn'))}</button></div>`;
      } else {
        const results = s.results || {};
        if (s.error) html += `<div class="notice err">${esc(libErrorText(s))}</div>`;
        else if (s.stopped) html += `<div class="notice warn">${esc(t('lib_stopped'))}</div>`;
        if (!s.error && !s.stopped && s.finished_at && !seen) { libDoneDrawn = s.finished_at; markLibDoneShown(); }
        if (s.error || s.stopped || seen) {}
        else if (s.tables) { if (!tablesCardHeld) html += `<div class="notice ok">${esc(t('lib_tables_ready'))}</div>`; }
        const stages = seen ? [] : MEDIA_SHOWN.filter(k => results[k]);
        // A run that read, removed and failed nothing says the index was already up to date
        const nothing = stages.length && !(s.failed || []).length && !Object.keys(s.removal_held || {}).length
          && !(s.root_missing || []).length && !(s.root_not_set || []).length && !(s.skipped_clash || []).length
          && stages.every(k => !results[k].indexed && !results[k].removed && !results[k].failed);
        if (s.error || s.stopped || seen || s.tables) {}
        else html += `<div class="notice ok">${esc(t(nothing ? 'lib_done_none' : 'lib_done'))} <a href="/">${esc(t('lib_done_search'))} →</a></div>`;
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
      const held = Object.keys(s.removal_held || {}).filter(st => MEDIA_CODED.includes(st));
      if (!s.running && held.length) {
        held.forEach(st => {
          const h = s.removal_held[st];
          if (h.changed) html += `<div class="notice warn">${esc(t('lib_removal_changed', { s: t('lib_stage_' + st) }))}</div>`;
          html += `<div class="notice warn">${esc(t('lib_removal_held', { s: t('lib_stage_' + st), gone: fmt(h.gone), indexed: fmt(h.indexed) }))}</div>`;
        });
        const only = '[' + held.map(st => `'${st}'`).join(',') + ']';
        html += `<div class="btns"><button class="btn" onclick="startIndex(${only}, false, false, true)">${esc(t('lib_remove_anyway'))}</button></div>`;
      }
      if ((s.skipped_clash || []).length) {
        html += `<div class="notice warn">${esc(t('lib_skipped_clash'))}<ul>${capList(s.skipped_clash, s.skipped_clash_total)}</ul></div>`;
      }
      if ((s.failed || []).length && !seen) {
        html += `<div class="notice err">${esc(t('lib_failed'))}<ul>${capList(s.failed, s.failed_total)}</ul></div>`;
      }
      updateIndexBody(body, html);
      updateIndexLog(box, s);
    }

