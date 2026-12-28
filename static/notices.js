    let activityTimer = null;
    let activityPolling = false;
    let activityAgain = false;
    let activityBusy = false;
    const ACTIVITY_WAKE_KEY = 'aobana_activity_wake';
    function wakeOtherTabs() {
      try { localStorage.setItem(ACTIVITY_WAKE_KEY, `${Date.now()}:${Math.random()}`); } catch (e) {}
    }
    async function pollActivity() {
      if (activityPolling) { activityAgain = true; return; }
      activityPolling = true;
      clearTimeout(activityTimer);
      let a = null;
      try { a = await fetch('/api/activity').then(r => r.json()); } catch (e) {}
      // A drawing error must not leave the poll marked running: every later poll was dropped
      try {
        if (a) renderNotices(a.notices || []);
        if (a) renderCoverageNotice(a.coverage);
        if (a) {
          const wasBusy = activityBusy;
          const cov = a.coverage || {};
          activityBusy = !!(a.index || a.check || a.figures || cov.running || cov.blocked);
          if (activityBusy && !wasBusy) wakeOtherTabs();
          // A run ended: the Library's and Saved's dots follow what it left
          if (wasBusy && !activityBusy) refreshAttention();
        }
      } finally {
        activityPolling = false;
      }
      if (activityBusy || activityAgain) activityTimer = setTimeout(pollActivity, 1000);
      activityAgain = false;
    }
    function noticeText(n) {
      // A saved file of settings or answers that did not read, taken back as far as it could be
      if (n.kind === 'repaired') {
        const kept = n.bad ? t('notice_repaired_kept', { bad: n.bad }) : t('notice_repaired_not_kept');
        return `${t(`notice_repaired_${n.source}`, { file: n.file })}${LANG === 'ja' ? '' : ' '}${kept}`;
      }
      const state = n.error ? '_error' : (n.stopped ? '_stopped' : '');
      return t(`notice_${n.kind}${n.kind === 'figures' ? '' : state}`, { time: fmtDuration(n.seconds) });
    }
    function renderNotices(list) {
      const box = document.getElementById('task-notices');
      // A focused window polls on 'focus', which can come before the page's body is read: the box is
      // not there yet, and DOMContentLoaded's poll draws the notices
      if (!box) return;
      const html = list.map(n => `<div class="task-notice${n.error || n.stopped || n.kind === 'repaired' ? ' warn' : ''}" role="status">
          <span>${esc(noticeText(n))}</span>
          <button class="btn" type="button" onclick="dismissNotice(${Number(n.id)}, this)">${esc(t('close'))}</button>
        </div>`).join('');
      if (box.dataset.html === html) return;
      const ids = list.map(n => String(n.id));
      const known = (box.dataset.ids || '').split(',');
      if (ids.some(id => !known.includes(id))) taskStackNewest(box);
      box.dataset.ids = ids.join(',');
      box.dataset.html = html;
      box.innerHTML = html;
    }
    // The notices at the bottom right stand in the order they came, as in a notification centre: the
    // newest lowest, pushing the older ones up; the difficulty count under them all (app.css #task-stack).
    // A box joining the stack is the newest, and so are the index and check notices when one more comes
    let taskStackTurn = 0;
    function taskStackNewest(el) {
      if (el && el.id !== 'coverage-notice') el.style.order = String(++taskStackTurn);
    }
    document.addEventListener('DOMContentLoaded', () => {
      const stack = document.getElementById('task-stack');
      if (stack) new MutationObserver(changes => changes.forEach(m => m.addedNodes.forEach(n => {
        if (n.nodeType === 1) taskStackNewest(n);
      }))).observe(stack, { childList: true });
    });
    function renderCoverageNotice(cov) {
      cov = cov || {};
      const counting = !!cov.running;
      if (counting !== coverageCounting) { coverageCounting = counting; if (typeof syncRunButtons === 'function') syncRunButtons(); }
      let box = document.getElementById('coverage-notice');
      const state = cov.running ? 'running' : cov.blocked ? 'blocked:' + cov.blocked : cov.finished ? 'finished:' + cov.finished.id : '';
      if (!state) { if (box) box.remove(); return; }
      if (!box || box.dataset.state !== state) {
        if (!box) {
          const stack = document.getElementById('task-stack');
          if (!stack) return;
          box = document.createElement('div');
          box.id = 'coverage-notice';
          box.setAttribute('role', 'status');
          stack.appendChild(box);
        }
        box.dataset.state = state;
        box.className = 'task-notice' + (cov.blocked ? ' warn' : '');
        box.innerHTML = cov.running
          ? `<div><div>${esc(t('coverage_counting'))}</div><div class="progress"><div></div></div><div class="progress-text"></div></div>`
          : cov.blocked ? `<span>${esc(t('coverage_wait_' + cov.blocked))}</span>`
          : `<span>${esc(t('notice_coverage', { time: fmtDuration(cov.finished.seconds) }))}</span>
             <button class="btn" type="button" onclick="dismissCoverageNotice(${Number(cov.finished.id)})">${esc(t('close'))}</button>`;
      }
      if (cov.running) {
        const part = cov.total ? Math.min(100, 100 * cov.done / cov.total) : 0;
        box.querySelector('.progress > div').style.width = part.toFixed(1) + '%';
        box.querySelector('.progress-text').textContent = cov.remaining == null ? t('duration_unknown') : fmtEta(cov.remaining, 'coverage');
      }
    }
    async function dismissCoverageNotice(id) {
      document.getElementById('coverage-notice')?.remove();
      const result = await apiPost('/api/activity/dismiss', { id, kind: 'coverage' }).catch(() => null);
      if (result) wakeOtherTabs();
    }
    async function dismissNotice(id, btn) {
      btn.closest('.task-notice').remove();
      const box = document.getElementById('task-notices');
      if (box) delete box.dataset.html;
      const result = await apiPost('/api/activity/dismiss', { id }).catch(() => null);
      if (result) wakeOtherTabs();
    }
    document.addEventListener('DOMContentLoaded', pollActivity);
    window.addEventListener('focus', pollActivity);
    window.addEventListener('storage', e => {
      if (e.key === ACTIVITY_WAKE_KEY) pollActivity();
      else if (e.key === NEWS_KEY || e.key === ATTENTION_KEY) {
        if (e.key === ATTENTION_KEY) { try { Object.assign(attention, JSON.parse(store.get(ATTENTION_KEY) || '{}')); } catch (err) {} }
        drawTabDots();
      }
    });

    function openWelcome() {
      const m = document.getElementById('welcome-modal');
      document.getElementById('welcome-btns').hidden = setupMode();
      document.getElementById('welcome-setup-btns').hidden = !setupMode();
      document.getElementById('welcome-s0').hidden = !setupMode();
      const s1 = document.getElementById('welcome-s1');
      s1.dataset.i18nHtml = setupMode() ? 'welcome_s1_setup' : 'welcome_s1';
      s1.innerHTML = t(s1.dataset.i18nHtml);
      m.classList.add('open');
      document.documentElement.style.overflow = 'hidden';
    }

    function setupMode() { return MEDIA_BOOT.setup || store.get('setup_again') === '1'; }
    const setupState = MEDIA_BOOT.setup ? { subs: true, books: true, manga: false, audio: false, custom: false } : { ...MEDIA_BOOT.on };
    function openSetupStep() {
      const card = document.getElementById('welcome-card');
      card.style.minHeight = card.offsetHeight + 'px';
      document.getElementById('welcome-pane').hidden = true;
      document.getElementById('setup-step').hidden = false;
      renderSetupRows();
    }
    function backToWelcome() {
      document.getElementById('setup-step').hidden = true;
      document.getElementById('welcome-pane').hidden = false;
    }
    function renderSetupRows() {
      const defaults = MEDIA_BOOT.defaults || {};
      const box = document.getElementById('setup-rows');
      const kept = {};
      box.querySelectorAll('input[data-which]').forEach(i => kept[i.dataset.which] = i.value);
      box.innerHTML = MEDIA_KINDS.map(which => `<div class="set-media-row">
          <div class="btns set-media-head">
            <strong>${esc(t('set_media_' + which))}</strong>
            <div class="seg seg-fit">
              <button type="button" class="seg-btn ${setupState[which] ? '' : 'active'}" onclick="setSetupOn('${which}', false)">${esc(t('lib_cache_off'))}</button>
              <button type="button" class="seg-btn ${setupState[which] ? 'active' : ''}" onclick="setSetupOn('${which}', true)">${esc(t('lib_cache_on'))}</button>
            </div>
          </div>
          <div class="btns" ${setupState[which] ? '' : 'hidden'}>
            <input type="text" data-which="${which}" value="${esc(kept[which] ?? (MEDIA_BOOT.folders || {})[which] ?? defaults[which] ?? '')}" spellcheck="false" style="flex:1; min-width:0;">
            ${MEDIA_BOOT.picker ? `<button class="btn" onclick="setupBrowse('${which}')">${esc(t('setup_browse'))}</button>` : ''}
          </div>
        </div>`).join('');
    }
    function setSetupOn(which, on) {
      setupState[which] = on;
      renderSetupRows();
    }
    async function setupBrowse(which) {
      const input = document.querySelector(`#setup-rows input[data-which="${which}"]`);
      const msg = document.getElementById('setup-msg');
      msg.textContent = t('lib_picking');
      const res = await apiPost('/api/library/pick', { which, title: t('set_media_' + which) })
        .catch(() => ({ status: 'unavailable' }));
      msg.textContent = '';
      if (res.status === 'ok') input.value = res.path;
    }
    function setupError(error) {
      if (error === 'busy') return t('lib_err_busy');
      if (error === 'none_on') return t('setup_pick_one');
      if (error.startsWith('overlap:')) return overlapText(error);
      const which = MEDIA_KINDS.find(k => error.endsWith(k + '_dir')) || 'subs';
      if (error.startsWith('not_full')) return t('lib_err_notfull', { path: (MEDIA_BOOT.defaults || {})[which] || '' });
      return t('setup_err_make');
    }
    async function finishSetup(goGuide) {
      const msg = document.getElementById('setup-msg');
      if (!MEDIA_KINDS.some(k => setupState[k])) { msg.textContent = t('setup_pick_one'); return; }
      const val = which => (document.querySelector(`#setup-rows input[data-which="${which}"]`) || {}).value || '';
      const btns = document.querySelectorAll('#setup-step .setup-finish');
      btns.forEach(b => b.disabled = true);
      const res = await apiPost('/api/setup', { media: setupState, subs_dir: val('subs'), books_dir: val('books'), manga_dir: val('manga'), custom_dir: val('custom'), audio_dir: val('audio') })
        .catch(() => ({ error: 'network' }));
      btns.forEach(b => b.disabled = false);
      if (res.error) {
        msg.innerHTML = `<span class="warn">${esc(setupError(res.error))}</span>`;
        return;
      }
      store.set('welcomed', '1');
      store.set('seen_version', APP_VERSION);
      store.set('news_from', APP_VERSION);
      store.del('setup_again');
      window.location.href = goGuide ? '/?tab=guide' : '/?tab=library';
    }
    function closeWelcome(goGuide) {
      store.set('welcomed', '1');
      store.set('seen_version', APP_VERSION);
      // A new user indexes with this version and is told of nothing it already has
      store.set('news_from', APP_VERSION);
      document.getElementById('welcome-modal').classList.remove('open');
      document.documentElement.style.overflow = '';
      if (goGuide) window.location.href = '/?tab=guide';
      else checkForUpdate();
    }

    // A dot beside a tab's name. Yellow while something there is waiting to be done, until it is:
    // files to read again or tables to build (Library), favourites a re-index could not find
    // (Saved). Blue for what this version adds there, until all of it has been seen, the tab open
    // or not; inside, each new thing has a blue dot of its own, kept until the page is left. A thing
    // is seen once it has been on screen for a second (the Guide's once scrolled through, guide.js
    // guideNewsWatch). A user who starts on a version is told of nothing it already had.
    // What each version adds: its tab, the name its element carries (data-new), the version, and in
    // Settings the pane it is on. A rewritten Guide section is new again under the newer version.
    const NEWS = [
      { tab: 'settings', id: 'forms', v: '3.5', pane: 'general' },
      { tab: 'settings', id: 'known_kana', v: '3.5', pane: 'data' },
      { tab: 'guide', id: 'search', v: '3.5' },
      { tab: 'guide', id: 'known', v: '3.5' },
      { tab: 'guide', id: 'cards', v: '3.5' },
      { tab: 'guide', id: 'media', v: '3.5' },
      { tab: 'guide', id: 'reader', v: '3.5' },
      { tab: 'guide', id: 'keys', v: '3.5' },
    ];
    const NEWS_KEY = 'aobana_news';
    function versionAfter(a, b) {
      const x = String(a).split('.').map(Number), y = String(b).split('.').map(Number);
      for (let i = 0; i < Math.max(x.length, y.length); i++) {
        if ((x[i] || 0) !== (y[i] || 0)) return (x[i] || 0) > (y[i] || 0);
      }
      return false;
    }
    // What this page saw, kept here too: where the browser keeps nothing, a dot still goes once seen
    const newsSeenHere = new Set();
    function newsState() {
      let s = null;
      try { s = JSON.parse(store.get(NEWS_KEY) || 'null'); } catch (e) {}
      const seen = new Set((s && s.seen) || []);
      newsSeenHere.forEach(k => seen.add(k));
      return { seen };
    }
    function newsSave(s) {
      s.seen.forEach(k => newsSeenHere.add(k));
      store.set(NEWS_KEY, JSON.stringify({ seen: [...s.seen] }));
    }
    // The version a returning user came from, kept from its first start on a version that has the
    // dots; a new user's is the version it started on (closeWelcome, finishSetup). One that ran this
    // version, went back to an older one and updates again came from the older one
    function newsFrom() {
      const from = store.get('news_from'), seen = store.get('seen_version') || '0';
      if (store.get('welcomed') === '1' && (from === null || (seen !== '0' && versionAfter(from, seen)))) store.set('news_from', seen);
      return store.get('news_from');
    }
    // An element's name (tab:id), and what is kept as seen: the name with its version, so a thing
    // rewritten in a later version is new again
    const newsKey = item => item.tab + ':' + item.id;
    const newsSeenKey = item => newsKey(item) + '@' + item.v;
    function newsItems(s) {
      const from = newsFrom();
      if (from === null) return [];
      return NEWS.filter(item => versionAfter(item.v, from) && !s.seen.has(newsSeenKey(item)));
    }
    // What was new when the page opened: its dots stay until the page is left, even once seen
    let newsAtLoad = null;
    function newsNow() {
      if (!newsAtLoad) {
        const s = newsState();
        newsAtLoad = new Set(newsItems(s).map(newsKey));
      }
      return newsAtLoad;
    }
    // A tab, or a pane of Settings, keeps its dot until all that is new there has been seen, not
    // just opened, and the one open too: it goes as the last thing is seen
    function newsTabHas(tab, s) {
      return newsItems(s).some(item => item.tab === tab);
    }
    function newsPaneHas(pane) {
      return newsItems(newsState()).some(item => item.pane === pane);
    }
    function newsSeen(key) {
      const s = newsState();
      const keys = NEWS.filter(item => newsKey(item) === key).map(newsSeenKey);
      if (keys.every(k => s.seen.has(k))) return;
      keys.forEach(k => s.seen.add(k));
      newsSave(s);
      drawTabDots();
      // Only the blue dot goes; the Data pane's yellow one (an old known-word list) stays, as settings.js draws it
      document.querySelectorAll('.set-tab[data-tab-key]').forEach(b => {
        if (newsPaneHas(b.dataset.tabKey)) return;
        const dot = b.querySelector('.tab-dot.new');
        if (!dot) return;
        if (b.dataset.tabKey === 'data' && typeof attention !== 'undefined' && attention.settings) dot.className = 'tab-dot warn';
        else dot.remove();
      });
    }
    function newsDotHtml() {
      return `<span class="news-dot" role="img" aria-label="${esc(t('dot_new'))}" title="${esc(t('dot_new'))}"></span>`;
    }
    // Each element of `root` named in NEWS and new at the page's start gets its dot, and counts as
    // seen once it has been on screen for a second (with `watch`; the Guide counts its own)
    let newsWatch = null;
    function newsMark(root, watch = true) {
      if (!root) return;
      const now = newsNow();
      root.querySelectorAll('[data-new]').forEach(el => {
        const key = TAB + ':' + el.dataset.new;
        if (!now.has(key) || el.querySelector(':scope > .news-dot')) return;
        el.insertAdjacentHTML('beforeend', newsDotHtml());
        if (!watch) return;
        if (!('IntersectionObserver' in window)) { newsSeen(key); return; }
        if (!newsWatch) newsWatch = new IntersectionObserver(entries => entries.forEach(e => {
          clearTimeout(e.target._newsTimer);
          if (e.isIntersecting) e.target._newsTimer = setTimeout(() => {
            newsSeen(TAB + ':' + e.target.dataset.new);
            newsWatch.unobserve(e.target);
          }, 1000);
        }), { threshold: 0.6 });
        newsWatch.observe(el);
      });
    }

    // Yellow: the Library while files wait to be read again or tables to be built, Saved while a
    // favourite is not found in the index (favorites.js relocateSaved marks it changed)
    // Kept from the last answer, so the dots are drawn before the page first shows: drawn after the
    // server's answer, they pushed the tabs to their right aside a second after every load
    const ATTENTION_KEY = 'aobana_attention';
    const attention = { library: false, saved: false, settings: false, tablesOnly: false };
    try { Object.assign(attention, JSON.parse(store.get(ATTENTION_KEY) || '{}')); } catch (e) {}
    function keepAttention() { store.set(ATTENTION_KEY, JSON.stringify(attention)); }
    function libraryWaits(lib) {
      // The Library's own list (settings.js tablesWaiting): the tab's dot and the line under the
      // index state's light for the same tables
      const tables = tablesWarn(tablesWaiting(lib));
      const outdated = outdatedMedia(lib).length > 0;
      const checkStale = !!lib.check_stale;
      // Index library builds the tables too: with files to read again, the Library's first line says so
      attention.tablesOnly = tables && !outdated && !checkStale;
      // A count that failed is unknown: the dot keeps what the last answer said, never cleared by it
      if (!(tables || outdated || checkStale) && outdatedUnknown(lib)) return attention.library;
      return tables || outdated || checkStale;
    }
    function savedWaits() {
      try { return loadSavedSentences().some(s => s.changed); } catch (e) { return false; }
    }
    async function refreshAttention() {
      let lib = null;
      try { lib = await fetch('/api/library/outdated').then(okJson); } catch (e) {}
      if (lib) {
        attention.library = libraryWaits(lib);
        attention.settings = !!lib.ruby_notice;
      }
      attention.saved = savedWaits();
      keepAttention();
      drawTabDots();
      if (typeof renderSettingsTabs === 'function' && TAB === 'settings') renderSettingsTabs();
      // An index run moved the lines: the favourites are found again here, on any tab, once per
      // change of the databases, so Saved's dot says what that run left behind
      if (lib && lib.stamp && store.get('fav_stamp') !== String(lib.stamp)) {
        const stamp = String(lib.stamp);
        // お気に入り open on screen is found again too, but not under a note being written or ticks
        // being picked: the stamp then waits, and the next check finds them
        const onFavPane = TAB === 'saved' && typeof savedPaneOpen !== 'undefined' && savedPaneOpen === 'favorites';
        if (onFavPane && ((typeof savedNoteEditing !== 'undefined' && savedNoteEditing)
            || (typeof savedNoteAsking !== 'undefined' && savedNoteAsking) || (typeof favPicking !== 'undefined' && favPicking))) return;
        if (typeof savedSentences !== 'undefined' && savedSentences.length) {
          const ok = await relocateSaved().catch(() => false);
          if (ok === false) return;
        }
        store.set('fav_stamp', stamp);
        savedDotUpdate();
      }
    }
    // Puts `kind`'s dot on `el` ('' takes it away); true when one came or went
    function setDot(el, kind) {
      let dot = el.querySelector(':scope > .tab-dot');
      if (!kind) { if (dot) dot.remove(); return !!dot; }
      const came = !dot;
      if (came) { dot = document.createElement('span'); dot.setAttribute('aria-hidden', 'true'); el.append(dot); }
      dot.className = 'tab-dot ' + kind;
      return came;
    }
    function drawTabDots(refit = true) {
      const s = newsState();
      let moved = false;
      document.querySelectorAll('.nav-tab[data-tab]').forEach(a => {
        const tab = a.dataset.tab;
        // Settings' yellow ruby notice shows after the blue "new" dot clears; other tabs keep yellow first
        const kind = tab === 'settings'
          ? (newsTabHas(tab, s) ? 'new' : (attention[tab] ? 'warn' : ''))
          : (attention[tab] ? 'warn' : (newsTabHas(tab, s) ? 'new' : ''));
        a.setAttribute('aria-label', t('tab_' + tab) + (kind ? t(kind === 'warn' ? 'dot_warn_aria' : 'dot_new_aria') : ''));
        if (setDot(a, kind)) moved = true;
        if (tab === 'library') a.href = attention.tablesOnly ? '/?tab=library&focus=optimize' : '/?tab=library';
      });
      // A dot widens its tab: the bar measures its stages again
      if (moved && refit && typeof refitTopbar === 'function') refitTopbar();
      drawMenuDot();
    }
    // A tab in the ☰ drawer: the ☰ carries its dot, yellow before blue (app.js applyTopbarStage)
    function drawMenuDot() {
      const menu = document.getElementById('menu-btn');
      if (!menu) return;
      const dots = [...document.querySelectorAll('.menu-tabs .nav-tab > .tab-dot')];
      setDot(menu, dots.some(d => d.classList.contains('warn')) ? 'warn' : dots.length ? 'new' : '');
    }
    // Saved's dot after its list changed (favorites.js relocateSaved, showSavedSentences)
    function savedDotUpdate() {
      const now = savedWaits();
      if (now === attention.saved) return;
      attention.saved = now;
      keepAttention();
      drawTabDots();
    }
    // Right after the top bar is read (index.html), before the page first shows: the bar is measured
    // with its dots in place (app.js fitTopbar), so nothing moves when the page is ready
    function earlyTabDots() {
      newsNow();
      drawTabDots(false);
    }
    // Once the page is ready: the labels again (the page's own words replace them), then the server
    function startTabDots() {
      drawTabDots();
      refreshAttention();
    }


    async function checkForUpdate() {
      const boot = (document.querySelector('meta[name="aobana-boot"]') || {}).content || '';
      if (store.get('update_seen') === boot) return;
      for (let i = 0; i < 10; i++) {
        let info;
        try { info = await (await fetch('/api/update')).json(); } catch (e) { return; }
        if (info.checked) {
          store.set('update_seen', boot);
          if (info.newer && store.get('update_skip') !== info.latest) openUpdate(info);
          return;
        }
        await new Promise(r => setTimeout(r, 1500));
      }
    }
    let updateInfo = null;
    function openUpdate(info) {
      updateInfo = info;
      const m = document.getElementById('update-modal');
      m.querySelector('#update-body').innerHTML = t('update_body', { current: esc(info.current), latest: esc(info.latest) });
      m.querySelector('#update-link').href = info.url;
      if (info.termux) {
        m.querySelector('#update-more').textContent = t(info.self_update ? 'update_more_self' : 'update_more_termux');
        m.querySelector('#update-cmd-text').textContent = info.install_cmd || '';
        m.querySelector('#update-cmd').hidden = !!info.self_update;
        m.querySelector('#update-link').hidden = true;
        m.querySelector('#update-now').hidden = !info.self_update;
      } else if (info.auto) {
        m.querySelector('#update-auto').hidden = false;
        m.querySelector('#update-more').textContent = t('update_more_auto');
        m.querySelector('#update-link').classList.remove('primary');
      }
      m.classList.add('open');
      document.documentElement.style.overflow = 'hidden';
    }
    function closeUpdate() {
      document.getElementById('update-modal').classList.remove('open');
      document.documentElement.style.overflow = '';
    }
    function skipUpdate() {
      if (updateInfo) store.set('update_skip', updateInfo.latest);
      closeUpdate();
    }
    async function copyUpdateCmd(btn) {
      const el = document.getElementById('update-cmd-text');
      if (await copyOrSelect(el.textContent, el)) btn.textContent = t('update_copied');
    }
    async function applyUpdate() {
      const m = document.getElementById('update-modal');
      const from = updateInfo && updateInfo.current;
      try {
        const r = await fetch('/api/update/apply', { method: 'POST', headers: API_HEADERS });
        if (!r.ok) {
          if (r.status === 409) m.querySelector('#update-more').textContent = t('update_moving');
          return;
        }
      } catch (e) { return; }
      m.querySelector('#update-more').textContent = t('update_running');
      m.querySelectorAll('.btns .btn').forEach(b => { b.hidden = true; });
      // Down and back with the same version: the old one was started again
      let wentDown = false;
      for (;;) {
        await new Promise(r => setTimeout(r, 1000));
        try {
          const info = await (await fetch('/api/update', { cache: 'no-store' })).json();
          if (info.current !== from) { location.reload(); return; }
          if (wentDown) return updateFailed();
        } catch (e) { wentDown = true; }
      }
    }
    function updateFailed() {
      const m = document.getElementById('update-modal');
      m.querySelector('#update-more').textContent = t('update_failed');
      m.querySelectorAll('.btns .btn').forEach(b => { b.hidden = true; });
      const link = m.querySelector('#update-link');
      link.hidden = false;
      link.classList.add('primary');
    }

    async function applyAutoUpdate() {
      const m = document.getElementById('update-modal');
      const more = m.querySelector('#update-more'), bar = m.querySelector('#update-progress');
      const from = updateInfo && updateInfo.current;
      const failed = () => {
        bar.hidden = true;
        updateFailed();
      };
      const res = await apiPost('/api/update/apply', { lang: LANG }).catch(() => ({ error: 'network' }));
      if (res.error === 'moving') { more.textContent = t('update_moving'); return; }
      if (res.error) return failed();
      m.querySelectorAll('.btns .btn').forEach(b => { b.hidden = true; });
      bar.hidden = false; bar.value = 0;
      const sleep = ms => new Promise(r => setTimeout(r, ms));
      for (;;) {
        await sleep(400);
        let s;
        try { s = await (await fetch('/api/update/status', { cache: 'no-store' })).json(); } catch (e) { break; }
        if (s.state === 'error') return failed();
        if (s.state === 'installing') break;
        const pct = s.total ? Math.min(100, Math.floor(s.done * 100 / s.total)) : 0;
        bar.value = pct;
        more.textContent = t('update_downloading', { pct });
      }
      bar.hidden = true;
      more.textContent = t('update_installing') + (navigator.platform.startsWith('Win') ? ' ' + t('update_installing_admin') : '');
      let wentDown = false;
      for (;;) {
        await sleep(2000);
        try {
          const info = await (await fetch(`/api/update?waiting=1${document.visibilityState === 'visible' ? '&shown=1' : ''}`, { cache: 'no-store' })).json();
          if (info.current !== from) { location.reload(); return; }
          if (wentDown) return failed();
        } catch (e) { wentDown = true; }
      }
    }

    // The first page a browser opens on a new version shows a window with that version's main changes,
    // from the changelog Aobana ships, so with no network too. The Guide's 変更履歴 opens the whole
    // changelog, this version at the top; no dot marks it
    const APP_VERSION = (document.querySelector('meta[name="aobana-version"]') || {}).content || '';
    function mdInline(s) {
      return esc(s).replace(/\*\*(.+?)\*\*/g, '<b>$1</b>').replace(/`([^`]+)`/g, '<code>$1</code>')
        .replace(/\[([^\]]+)\]\((https?:[^)\s]+)\)/g, '$1');
    }
    function mdChangelog(text) {
      const out = []; let item = null, para = null;
      const flush = () => {
        if (item !== null) { out.push(`<li>${mdInline(item)}</li>`); item = null; }
        if (para !== null) { out.push(`<p>${mdInline(para)}</p>`); para = null; }
      };
      let inList = false;
      for (const line of text.split(/\r?\n/)) {
        const h = line.match(/^(#{1,3})\s+(.*)$/);
        if (h) { flush(); if (inList) { out.push('</ul>'); inList = false; }
                 if (h[1].length > 1) out.push(`<h3 class="whatsnew-sub">${mdInline(h[2])}</h3>`); continue; }
        if (line.startsWith('- ')) { flush(); if (!inList) { out.push('<ul class="whatsnew-list">'); inList = true; }
                                     item = line.slice(2).trim(); continue; }
        if (!line.trim()) { flush(); continue; }
        if (item !== null) item += ' ' + line.trim();
        else { if (inList) { out.push('</ul>'); inList = false; } para = (para ? para + ' ' : '') + line.trim(); }
      }
      flush(); if (inList) out.push('</ul>');
      return out.join('');
    }
    // A version's main changes: the items at the top of its section, before the first heading in bold
    function mainChanges(text, version) {
      const out = []; let here = false, item = null;
      for (const line of text.split(/\r?\n/)) {
        if (line.startsWith('## ')) { if (here) break; here = line.slice(3).split(':')[0].trim() === version; continue; }
        if (!here) continue;
        if (line.startsWith('- ')) { if (item !== null) out.push(item); item = line.slice(2).trim(); }
        else if (/^\*\*[^*]+\*\*\s*$/.test(line) || (line.startsWith('#') && (out.length || item !== null))) break;
        else if (item !== null && line.trim()) item += ' ' + line.trim();
      }
      if (item !== null) out.push(item);
      return out;
    }
    // Without an answer no window opens, and the next page asks again
    async function checkWhatsNew() {
      if (!APP_VERSION || store.get('seen_version') === APP_VERSION) return checkForUpdate();
      let data = null;
      try { data = await okJson(await fetch('/api/changelog')); } catch (e) {}
      const items = data && data.text ? mainChanges(data.text, APP_VERSION) : [];
      // With two tabs open it waits for the one on screen; the other then finds this version seen
      if (items.length) await whenShown(null, true);
      if (store.get('seen_version') === APP_VERSION) return checkForUpdate();
      if (!items.length) return checkForUpdate();
      store.set('seen_version', APP_VERSION);
      const m = document.getElementById('whatsnew-modal');
      m.querySelector('#whatsnew-title').textContent = t('whatsnew_title', { version: APP_VERSION });
      m.querySelector('#whatsnew-list').innerHTML = items.map(s => `<li>${mdInline(s)}</li>`).join('');
      m.classList.add('open');
      document.documentElement.style.overflow = 'hidden';
    }
    function closeWhatsNew() {
      document.getElementById('whatsnew-modal').classList.remove('open');
      document.documentElement.style.overflow = '';
      checkForUpdate();
    }
    let changelogFromNews = false;
    function whatsNewToChangelog() {
      changelogFromNews = true;
      openChangelog().then(() => document.getElementById('whatsnew-modal').classList.remove('open'));
    }
    async function openChangelog() {
      store.set('seen_version', APP_VERSION);
      const m = document.getElementById('changelog-modal');
      m.querySelector('#changelog-body').innerHTML = '';
      m.querySelector('#changelog-lang').hidden = !t('changelog_lang');
      const pressed = performance.now();
      // It opens with its text in it, at its full height; without it only once the answer has taken 0.4 s
      const open = () => { m.classList.add('open'); document.documentElement.style.overflow = 'hidden'; };
      const slow = setTimeout(open, 400);
      let data = null;
      try { data = await (await fetch('/api/changelog')).json(); } catch (e) {}
      m.querySelector('#changelog-body').innerHTML = data && data.text
        ? mdChangelog(data.text) : `<p>${esc(t('changelog_none'))}</p>`;
      if (data && data.url) m.querySelector('#changelog-more').href = data.url;
      if (!m.classList.contains('open') && performance.now() - pressed < 400) { clearTimeout(slow); open(); }
    }
    function closeChangelog() {
      document.getElementById('changelog-modal').classList.remove('open');
      document.documentElement.style.overflow = '';
      if (changelogFromNews) { changelogFromNews = false; checkForUpdate(); }
    }

