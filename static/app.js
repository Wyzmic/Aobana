    const CARET = '<svg class="dd-caret" viewBox="0 0 20 20"><path d="M5.516 7.548a.625.625 0 0 1 .884-.884l3.6 3.6 3.6-3.6a.625.625 0 1 1 .884.884l-4.042 4.042a.625.625 0 0 1-.884 0z"/></svg>';
    // Its button is as wide as its longest choice needs (`sized`), so it takes no more room than its words do
    // in the language shown and keeps one width whichever is picked: every choice lies in the label, unseen.
    // `again`: the choice shown can be picked too, for one the page went to by itself
    function makeDropdown(el, { options, value, icon = '', title = '', onChange, left = false, labelFor, sized = true, again = false }) {
      const cur = options.find(o => o.value === value) || options[0];
      const face = o => labelFor ? labelFor(o) : `${o.pre || ''}${esc(o.label)}`;
      el.classList.add('dd');
      if (left) el.classList.add('left');
      el.innerHTML = `
        <button type="button" class="dd-btn" title="${esc(title)}" aria-haspopup="listbox" aria-expanded="false">
          ${icon ? `<span class="dd-icon">${icon}</span>` : ''}
          <span class="dd-label${sized ? ' dd-sized' : ''}">${sized ? `<span class="dd-cur">${face(cur)}</span>${options.map(o => `<span class="dd-size" aria-hidden="true">${face(o)}</span>`).join('')}` : face(cur)}</span>${CARET}
        </button>
        <div class="dd-menu" role="listbox">
          ${options.map(o => `${o.sep ? '<div class="dd-sep" role="separator"></div>' : ''}<div class="dd-item ${o.value === cur.value ? 'selected' : ''}" role="option" tabindex="-1" aria-selected="${o.value === cur.value}" data-value="${esc(o.value)}">${o.pre || ''}<span>${esc(o.label)}</span></div>`).join('')}
        </div>`;
      const btn = el.querySelector('.dd-btn');
      const items = [...el.querySelectorAll('.dd-item')];
      const setOpen = open => {
        document.querySelectorAll('.dd.open').forEach(d => {
          d.classList.remove('open');
          d.querySelector('.dd-btn')?.setAttribute('aria-expanded', 'false');
        });
        el.classList.toggle('open', open);
        btn.setAttribute('aria-expanded', open ? 'true' : 'false');
        if (open) {
          el.classList.remove('flip');
          const edge = el.closest('.main-content')?.getBoundingClientRect().left || 0;
          if (el.querySelector('.dd-menu').getBoundingClientRect().left < Math.max(0, edge)) el.classList.add('flip');
        }
      };
      btn.addEventListener('click', e => {
        e.stopPropagation();
        setOpen(!el.classList.contains('open'));
      });
      btn.addEventListener('keydown', e => {
        if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
          e.preventDefault();
          if (!el.classList.contains('open')) setOpen(true);
          const idx = Math.max(0, items.findIndex(i => i.classList.contains('selected')));
          items[idx]?.focus();
        }
      });
      items.forEach((item, idx) => {
        const pick = () => {
          setOpen(false);
          if (again || item.dataset.value !== cur.value) onChange(item.dataset.value);
          else btn.focus();
        };
        item.addEventListener('click', e => { e.stopPropagation(); pick(); });
        item.addEventListener('keydown', e => {
          if (e.key === 'ArrowDown') { e.preventDefault(); items[(idx + 1) % items.length]?.focus(); }
          else if (e.key === 'ArrowUp') { e.preventDefault(); items[(idx - 1 + items.length) % items.length]?.focus(); }
          else if (e.key === 'Home') { e.preventDefault(); items[0]?.focus(); }
          else if (e.key === 'End') { e.preventDefault(); items[items.length - 1]?.focus(); }
          else if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); pick(); }
          else if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); setOpen(false); btn.focus(); }
        });
      });
    }
    // An open menu takes the arrows wherever the focus is: a click gives its button none in Safari. From the
    // first arrow its items hold the focus and take the rest
    document.addEventListener('keydown', e => {
      if (!['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(e.key) || e.ctrlKey || e.altKey || e.metaKey || imeBusy(e)) return;
      const menu = document.querySelector('.dd.open');
      const at = document.activeElement;
      if (!menu || menu.contains(at) || at?.matches?.('input, textarea, select, [contenteditable]')) return;
      const items = [...menu.querySelectorAll('.dd-menu [role="option"], .quit-item')].filter(i => i.offsetParent);
      if (!items.length) return;
      e.preventDefault();
      e.stopImmediatePropagation();
      const picked = items.find(i => i.classList.contains('selected'));
      (e.key === 'Home' ? items[0] : e.key === 'End' ? items.at(-1) : picked || (e.key === 'ArrowUp' ? items.at(-1) : items[0])).focus();
    }, true);
    document.addEventListener('click', e => {
      document.querySelectorAll('.dd.open').forEach(d => {
        d.classList.remove('open');
        d.querySelector('.dd-btn')?.setAttribute('aria-expanded', 'false');
      });
      if (!e.target.closest('.topbar')) setMenu(false);
    });

    const LABEL_STAGES = ['c-guide', 'c-settings', 'c-library', 'c-saved', 'c-media', 'c-search'];
    const TAB_ORDER = ['search', 'media', 'saved', 'library', 'settings', 'guide'];
    const SETTINGS = ['shortcuts-btn'];
    const DRAWER_STAGE = LABEL_STAGES.length + 1;
    const TABS_STAGE = DRAWER_STAGE;
    const LAST_STAGE = TABS_STAGE + TAB_ORDER.length;
    let topbarThresholds = [];
    let currentTopbarStage = -1;
    // A touch screen has no keyboard to press ? on: the shortcuts button goes, the Guide keeps one
    const topbarTouch = matchMedia('(hover: none) and (pointer: coarse)');
    const topbarNoShortcuts = () => ON_PHONE || topbarTouch.matches;

    function applyTopbarStage(stage) {
      const bar = document.querySelector('.topbar');
      const tabs = bar.querySelector('.nav-tabs');
      const menu = document.getElementById('topbar-menu');
      const menuTabs = menu.querySelector('.menu-tabs');
      const menuRight = menu.querySelector('.menu-right');
      const right = bar.querySelector(':scope > .topbar-right');
      const noShortcuts = topbarNoShortcuts();
      const settingsIn = noShortcuts || stage < DRAWER_STAGE ? 0 : SETTINGS.length;
      const tabsIn = Math.max(0, stage - TABS_STAGE);
      const inDrawer = [...SETTINGS.slice(0, settingsIn), ...TAB_ORDER.slice(TAB_ORDER.length - tabsIn)];
      // Without the shortcuts button the ☰ comes only once a tab goes into it
      bar.classList.toggle('compact', noShortcuts ? tabsIn > 0 : stage >= DRAWER_STAGE);
      LABEL_STAGES.forEach((c, idx) => {
        let on = idx < stage;
        if (inDrawer.includes(c.slice(2))) on = false;
        bar.classList.toggle(c, on);
      });
      TAB_ORDER.forEach(name => {
        const a = document.querySelector(`.nav-tab[data-tab="${name}"]`);
        if (a) (inDrawer.includes(name) ? menuTabs : tabs).appendChild(a);
      });
      // The quit button stays in the bar, last on the right, at every width
      const quit = document.getElementById('quit-dd');
      SETTINGS.forEach(id => {
        const el = document.getElementById(id);
        if (!el) return;
        el.hidden = noShortcuts;
        if (inDrawer.includes(id)) menuRight.appendChild(el);
        else right.insertBefore(el, quit && quit.parentElement === right ? quit : null);
      });
      right.classList.toggle('is-empty', !quit && (noShortcuts || settingsIn === SETTINGS.length));
      menuRight.classList.toggle('is-empty', noShortcuts || !settingsIn);
      drawMenuDot();
    }
    // A tab's dot came or went (notices.js drawTabDots): the stages are measured again
    function refitTopbar() {
      topbarThresholds = [];
      fitTopbar();
    }

    function topbarGap() {
      const bar = document.querySelector('.topbar');
      const tabs = bar.querySelector('.nav-tabs');
      const last = tabs.lastElementChild;
      if (!last) return Infinity;
      const right = bar.querySelector(':scope > .topbar-right');
      if (!right.classList.contains('is-empty')) return right.getBoundingClientRect().left - last.getBoundingClientRect().right;
      if (bar.classList.contains('compact')) return document.getElementById('menu-btn').getBoundingClientRect().left - last.getBoundingClientRect().right;
      // Nothing after the tabs (a touch screen, no ☰ yet): the bar's own inner edge
      const edge = bar.getBoundingClientRect().right - (parseFloat(getComputedStyle(bar).paddingRight) || 0);
      return edge - last.getBoundingClientRect().right;
    }

    const topbarPhone = matchMedia('(max-width: 720px)');
    let topbarMeasuredPhone = null;
    let topbarMeasuredTouch = null;
    function updateTopbarThresholds() {
      const bar = document.querySelector('.topbar');
      if (!bar) return;
      if (bar.getBoundingClientRect().width <= 0) return;
      const hadNoAnim = bar.classList.contains('no-anim'), y = window.scrollY;
      bar.classList.add('no-anim');
      const wasSticky = bar.classList.contains('is-sticky');
      bar.classList.remove('is-sticky');
      const thresholds = [];
      for (let s = 0; s < LAST_STAGE; s++) {
        applyTopbarStage(s);
        thresholds.push(Math.ceil(bar.getBoundingClientRect().width - topbarGap() + 8));
      }
      topbarThresholds = thresholds;
      topbarMeasuredPhone = topbarPhone.matches;
      topbarMeasuredTouch = topbarNoShortcuts();
      bar.classList.toggle('is-sticky', wasSticky);
      applyTopbarStage(Math.max(0, currentTopbarStage));
      // On a phone the page is shorter for a moment meanwhile, and the browser draws a place near its end up with it
      if (window.scrollY !== y) window.scrollTo({ top: y, behavior: 'instant' });
      if (!hadNoAnim) {
        void bar.offsetHeight;
        requestAnimationFrame(() => requestAnimationFrame(() => bar.classList.remove('no-anim')));
      }
    }

    function fitTopbar(measuredWidth) {
      const bar = document.querySelector('.topbar');
      if (!bar) return;
      if (!topbarThresholds.length || topbarMeasuredPhone !== topbarPhone.matches || topbarMeasuredTouch !== topbarNoShortcuts()) updateTopbarThresholds();
      const cs = getComputedStyle(bar);
      const stickyOffset = -(parseFloat(cs.marginLeft) + parseFloat(cs.marginRight)) || 0;
      const rawW = measuredWidth !== undefined ? measuredWidth : Math.round(bar.offsetWidth);
      const w = rawW - stickyOffset;

      let stage = 0;
      while (stage < topbarThresholds.length && w < topbarThresholds[stage]) stage++;
      applyTopbarStage(stage);
      while (stage < LAST_STAGE && topbarGap() < 8) applyTopbarStage(++stage);
      if (!bar.classList.contains('compact')) setMenu(false);
      const changed = stage !== currentTopbarStage;
      currentTopbarStage = stage;
      if (changed) fitSidebar();
    }

    document.addEventListener('DOMContentLoaded', () => {
      let lastWidth = -1;
      new ResizeObserver(entries => {
        const bar = entries[0].target;
        const w = entries[0].borderBoxSize ? Math.round(entries[0].borderBoxSize[0].inlineSize) : Math.round(bar.offsetWidth);
        if (w !== lastWidth) {
          lastWidth = w;
          fitTopbar(w);
        }
      }).observe(document.querySelector('.topbar'));
      window.addEventListener('resize', () => fitTopbar());
    });
    if (document.fonts) {
      document.fonts.ready.then(() => { updateTopbarThresholds(); fitTopbar(); });
      // The labels' font can arrive after `ready` first answered, and a label in it is narrower or wider than in the
      // font drawn until then: each arrival of a font the bar uses measures again, so a width shows the same labels
      // however the page came to it
      document.fonts.addEventListener('loadingdone', e => {
        const bar = document.querySelector('.topbar');
        const used = bar ? getComputedStyle(bar).fontFamily : '';
        if (e.fontfaces.some(f => used.includes(f.family.replace(/["']/g, '')))) { updateTopbarThresholds(); fitTopbar(); }
      });
    }
    window.matchMedia('(max-width: 720px)').addEventListener('change', () => { updateTopbarThresholds(); fitTopbar(); });
    topbarTouch.addEventListener('change', () => { updateTopbarThresholds(); fitTopbar(); });

    function topbarSentinel(bar) {
      let sentinel = document.getElementById('topbar-sentinel');
      if (!sentinel) {
        sentinel = document.createElement('div');
        sentinel.id = 'topbar-sentinel';
        sentinel.style.cssText = 'height:0;pointer-events:none;';
        bar.parentElement.insertBefore(sentinel, bar);
      }
      return sentinel;
    }
    document.addEventListener('DOMContentLoaded', () => {
      const bar = document.querySelector('.topbar');
      if (!bar) return;
      const sentinel = topbarSentinel(bar);
      // Also at each scroll, which comes before the frame it moved is drawn: the observer answers after it, and a
      // page put back where it was left showed the bar floating for a frame.
      new IntersectionObserver(syncTopbarStuck, { threshold: 0 }).observe(sentinel);
      window.addEventListener('scroll', syncTopbarStuck, { passive: true });
    });
    function syncTopbarStuck() {
      const bar = document.querySelector('.topbar');
      const sentinel = document.getElementById('topbar-sentinel');
      if (!bar || !sentinel) return;
      const stuck = sentinel.getBoundingClientRect().top < 0;
      if (bar.classList.contains('is-sticky') !== stuck) {
        // Unstuck, the docked rows go back into the page in the same frame: a frame later, the floating bar
        // showed them under it, edge to edge, for a frame (scrolling back up to the top)
        topbarChange(bar, () => { bar.classList.toggle('is-sticky', stuck); if (!stuck && docked.length) undockRow(); });
        fitTopbar();
        queueDock();
      }
    }
    // A place set in an animation frame (media.js): its scroll comes a frame after it is drawn, so the bar and its
    // docked rows are set there and then
    function placeTopbarNow() {
      syncTopbarStuck();
      checkDock();
    }

    // The top bar's ✕ menu: Aobana stops as when its console window is closed (routes_update
    // api_quit). A running index or check is stopped first; the page then says Aobana has quit.
    // Reading mode's 表示設定 has the same menu on its power button (reader_ui.js).
    function toggleQuitMenu(e) {
      e.stopPropagation();
      const dd = e.currentTarget.closest('.quit-dd');
      const open = !dd.classList.contains('open');
      document.querySelectorAll('.dd.open').forEach(d => {
        d.classList.remove('open');
        d.querySelector('.dd-btn')?.setAttribute('aria-expanded', 'false');
      });
      dd.classList.toggle('open', open);
      dd.querySelector('.dd-btn').setAttribute('aria-expanded', open ? 'true' : 'false');
      const note = dd.querySelector('.quit-note');
      note.hidden = true;
      if (!open) return;
      dd.classList.remove('flip');
      if (dd.querySelector('.dd-menu').getBoundingClientRect().left < 0) dd.classList.add('flip');
      fetch('/api/activity').then(r => r.json()).then(a => {
        if (!dd.classList.contains('open') || !(a.index || a.check)) return;
        note.textContent = t(a.index ? 'quit_busy_index' : 'quit_busy_check');
        note.hidden = false;
      }).catch(() => {});
    }
    // Keys as in every other menu: arrows open it and move between its items, Esc closes it and
    // returns to the ✕.
    document.addEventListener('keydown', e => {
      const dd = e.target.closest?.('.quit-dd');
      if (!dd) return;
      const btn = dd.querySelector('.dd-btn');
      const items = [...dd.querySelectorAll('.quit-item')];
      const at = items.indexOf(document.activeElement);
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault();
        if (!dd.classList.contains('open')) btn.click();
        const step = e.key === 'ArrowDown' ? 1 : -1;
        items[at < 0 ? (step > 0 ? 0 : items.length - 1) : (at + step + items.length) % items.length]?.focus();
      } else if (e.key === 'Escape' && dd.classList.contains('open')) {
        e.preventDefault();
        e.stopImmediatePropagation();
        btn.click();
        btn.focus();
      }
    });
    // fromReader: the quit in Reading mode's 表示設定: the next start opens Reading mode where it
    // is, even in a new tab (routes_update api_quit). Its "keep tabs" leaves the tab on the reader.
    async function quitAobana(e, keep, fromReader = false) {
      e.stopPropagation();
      const dd = e.target.closest?.('.quit-dd') || document.getElementById('quit-dd');
      const note = dd.querySelector('.quit-note');
      const reading = fromReader ? readerPlace() : '';
      const say = msg => {
        if (fromReader && typeof rmToast === 'function') { rmToast(msg); return; }
        note.textContent = msg;
        note.hidden = false;
      };
      // A running index, check or Match is stopped first, from its own button, and the quit pressed again:
      // a mistap does not end a long run. With no answer, the quit below finds out why.
      try {
        const a = await okJson(await fetch('/api/activity', { cache: 'no-store' }));
        const busy = a.index ? 'quit_busy_index' : a.check ? 'quit_busy_check' : a.match ? 'quit_busy_match' : '';
        if (busy) { say(t(busy)); return false; }
      } catch (err) {}
      let res;
      try {
        const r = await fetch('/api/quit', { method: 'POST', headers: { 'Content-Type': 'application/json', ...API_HEADERS }, body: JSON.stringify({ keep: !!keep || !!reading, reading }) });
        res = await r.json();
      } catch (err) {
        // No answer Aobana could give: one quick ask tells an Aobana that has already quit (another
        // tab, "keep tabs", its window closed) from one that runs and did not take the quit.
        const alive = await fetch(`/api/alive?page=${PAGE_ID}`, { cache: 'no-store' }).then(r => r.ok, () => false);
        res = { error: alive ? 'network' : 'gone' };
      }
      // Already quit: "quit" shows the page a quit shows, saying so; "keep tabs" leaves the tab as it
      // is, as a quit with kept tabs does, and says so.
      if (res.error === 'gone') {
        if (keep) { say(t('quit_already')); kickWatch(); return false; }
        dd.classList.remove('open');
        if (quitChannel) quitChannel.postMessage('quit');
        showQuitPage(false, reading, true);
        return true;
      }
      if (res.error) {
        say(t(res.error === 'moving' ? 'quit_moving' : 'quit_failed'));
        return false;
      }
      dd.classList.remove('open');
      if (quitChannel) quitChannel.postMessage(keep || reading ? 'keep' : 'quit');
      showQuitPage(keep, keep ? '' : reading);
      return true;
    }
    // Every Aobana tab closes, or says Aobana has quit where the browser keeps it open: a page
    // may close its own tab only while the tab holds that one page (a new tab, nothing else
    // opened in it yet), and every tab and search here is a page of its own. Such a tab waits
    // for Aobana to start again, then loads its page again (watchServer below). "Quit and keep
    // tabs" leaves every tab as it is, on the screen it shows. Either way the tab tells the next
    // start it is open, and the launcher opens no other tab (launcher.py wait_and_open).
    // reading: the quit in Reading mode's 表示設定 shows the same page; the tab's next load is the
    // reader's address, as the next start's is, and Reading mode stays open behind the page so the
    // tab keeps telling the server where it is (routes_update _sync_start_place).
    // already: the quit found Aobana gone, and the page says it had already quit.
    function showQuitPage(keep, reading = '', already = false) {
      if (document.documentElement.classList.contains('quit-done')) return;
      document.querySelectorAll('.dd.open').forEach(d => d.classList.remove('open'));
      // A kept tab plays on with what it has loaded, and its player still pauses
      if (keep) { kickWatch(); return; }
      // A full quit stops the audio: the quit page covers the player, so nothing could pause it
      if (typeof pagePlayer !== 'undefined' && pagePlayer && pagePlayer.state !== 'closed') pagePlayer.close();
      // A full quit keeps no place: the tab's next load, at the next start, is Search, with
      // nothing this tab held (the chosen titles, Reading mode left open), as in a new tab.
      try { history.replaceState(null, '', reading || '/'); } catch (err) {}
      try { sessionStorage.clear(); } catch (err) {}
      const page = document.createElement('div');
      page.className = 'quit-page';
      const done = t(already ? 'quit_already' : 'quit_done');
      // The lead breaks at its 、 and 。 and before a 「: a Latin word or a 」 keeps the kana after it, so no line starts with を
      const lead = t(reading ? 'quit_done_reader_lead' : 'quit_done_lead')
        .replace(/([A-Za-z0-9]) (?=[\u3040-\u30ff\u4e00-\u9fff])/g, '$1\u00a0').replace(/([」』）])(?=[\u3040-\u30ff])/g, '$1\u2060');
      page.innerHTML = `<div class="quit-box"><h1>${esc(done)}</h1><p>${esc(lead)}</p></div>`;
      document.body.appendChild(page);
      document.documentElement.classList.add('quit-done');
      document.title = done;
      reloadWhenBack = true;
      kickWatch();
      try { window.close(); } catch (err) {}
    }
    const quitChannel = 'BroadcastChannel' in window ? new BroadcastChannel('aobana-quit') : null;
    if (quitChannel) quitChannel.onmessage = e => { if (e.data === 'quit' || e.data === 'keep') showQuitPage(e.data === 'keep'); };

    // The server is told which tabs are open (routes_update api_alive), so a tab left open when
    // the console window or Terminal was closed is used again at the next start, and the
    // launcher opens no second tab. A tab says so when it loads and each time it is shown, and
    // asks every 0.2 s only while it is shown and the server is gone; nothing is asked while the
    // server runs. One shared worker (static/alive.js) holds one quiet request for all tabs, so a
    // tab out of sight comes back too where the browser keeps the worker running (a computer;
    // a phone may freeze it). After a quit the page loads again once the server is back. A tab
    // shown or put out of sight says where it is: a phone's shortcut opens that very address, which
    // Firefox answers with this tab instead of a new one (termux/aobana-shortcut.sh open_page).
    const PAGE_ID = Math.random().toString(36).slice(2, 12);
    let reloadWhenBack = false;
    let kickWatch = () => {};
    let byeWorker = () => {};
    let tellPlace = () => {};
    // The build this page was loaded with: app.js's ?v=
    const PAGE_ASSETS = (() => {
      try { return new URL((document.querySelector('script[src*="/static/app.js"]') || {}).src || '', location.href).searchParams.get('v') || ''; } catch (err) { return ''; }
    })();
    let backChecking = false;
    async function onServerBack() {
      if (reloadWhenBack) {
        try { sessionStorage.clear(); } catch (err) {}
        location.reload();
        return;
      }
      // A kept tab loads again in place when Aobana comes back as another build (an update, new
      // code), so its scripts match the server's; the tab's own storage stays, and Reading mode
      // opens again where it was. The same build changes nothing on screen.
      if (backChecking || !PAGE_ASSETS) return;
      backChecking = true;
      try {
        const r = await fetch(aliveUrl(), { cache: 'no-store' });
        const v = r.ok ? (r.headers.get('X-Aobana-Assets') || '') : '';
        if (v && v !== PAGE_ASSETS) {
          // Reading mode opens again at the place shown, as a jump from the 保存 tab does (media.js)
          if (typeof rmState !== 'undefined' && rmState.open && rmState.part && typeof rmCurrentBookmarkCandidate === 'function') {
            try { sessionStorage.setItem('aobana_rm_jump', JSON.stringify({ media: rmState.media, folder: rmState.folder, file: rmState.part.file, target: rmCurrentBookmarkCandidate(), explicitStart: true, peek: !!rmState.peek })); } catch (err) {}
          }
          location.reload();
          return;
        }
      } catch (err) {}
      backChecking = false;
    }
    function watchServer() {
      let gone = false, waiting = false, timer = 0;
      const ask = () => {
        clearTimeout(timer);
        fetch(aliveUrl(), { cache: 'no-store' }).then(r => r.ok && (r.headers.get('X-Aobana-Assets') || true), () => false).then(res => {
          const ok = !!res;
          // Back after a quit: the quick asking stops with it. A tab out of sight through the
          // whole restart never saw it go: the new build's stamp says so
          if (ok && (gone || (typeof res === 'string' && PAGE_ASSETS && res !== PAGE_ASSETS))) { waiting = false; onServerBack(); }
          gone = !ok;
          if ((gone || waiting) && document.visibilityState === 'visible') timer = setTimeout(ask, 200);
        });
      };
      const shown = () => {
        if (document.visibilityState === 'visible') ask();
        else try { navigator.sendBeacon('/api/alive', new URLSearchParams({ page: PAGE_ID, at: here(), reading: readerPlace(), hidden: '1' })); } catch (err) {}
      };
      // Reading mode opened or closed in a tab on screen: the next start follows (routes_update _sync_start_place)
      tellPlace = () => { if (document.visibilityState === 'visible' && !gone) ask(); };
      document.addEventListener('visibilitychange', shown);
      // The first pageshow follows the ask below; only a page back from the cache asks again
      window.addEventListener('pageshow', e => { if (e.persisted) shown(); });
      ask();
      kickWatch = () => { waiting = true; ask(); };
      if (!('SharedWorker' in window)) return;
      // The page's own ?v=, so a new build's worker is fetched, not a year-old cached one
      const v = ((document.querySelector('script[src*="/static/app.js"]') || {}).src || '').split('?')[1] || '';
      let worker;
      try { worker = new SharedWorker(`/static/alive.js${v ? '?' + v : ''}`); } catch (err) { return; }
      const hello = () => worker.port.postMessage(`hello:${PAGE_ID}`);
      worker.port.onmessage = e => { if (e.data === 'back') onServerBack(); };
      worker.port.start();
      hello();
      window.addEventListener('pageshow', e => { if (e.persisted) hello(); });
      byeWorker = () => worker.port.postMessage(`bye:${PAGE_ID}`);
    }
    const here = () => location.pathname + location.search + location.hash;
    const aliveUrl = () => `/api/alive?page=${PAGE_ID}${document.visibilityState === 'visible' ? `&shown=1&at=${encodeURIComponent(here())}&reading=${encodeURIComponent(readerPlace())}` : ''}`;
    // Reading mode's own address while it is open: its work's page with read=1, which opens Reading
    // mode where the work was left (media.js takeReadingJump), in this tab or a new one.
    // A look (rmState.peek) is none: read=1 opens where the work was left, which a look did not move
    function readerPlace() {
      if (typeof rmState === 'undefined' || !rmState.open || rmState.peek || !rmState.folder || !rmState.media) return '';
      const page = customShaped(rmState.media) && typeof customUrl === 'function'
        ? customUrl(rmState.folder.split('/')[0], rmState.folder, undefined, undefined, rmState.media)
        : '/?' + new URLSearchParams({ tab: 'media', folder: rmState.folder, media: rmState.media });
      return page + '&read=1';
    }
    watchServer();
    // A tab that loads while Aobana is not running shows a page of Aobana's own, which loads this
    // page once it runs again (static/sw.js), not the browser's error page that never comes back.
    if ('serviceWorker' in navigator) navigator.serviceWorker.register('/sw.js').catch(() => {});
    window.addEventListener('pagehide', () => {
      byeWorker();
      try { navigator.sendBeacon('/api/alive', new URLSearchParams({ page: PAGE_ID })); } catch (err) {}
    });

    function setMenu(open) {
      const bar = document.querySelector('.topbar');
      if (!bar) return;
      bar.classList.toggle('open', open);
      document.getElementById('menu-btn').setAttribute('aria-expanded', open ? 'true' : 'false');
      fitSidebar();
    }
    function toggleMenu(e) {
      e.stopPropagation();
      setMenu(!document.querySelector('.topbar').classList.contains('open'));
    }

    const ICON_ROWS = '<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M8 6h13M8 12h13M8 18h13"/><path d="M3.5 6h.01M3.5 12h.01M3.5 18h.01"/></svg>';

    const SORT_ICONS = {
      recommended: '<path d="M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9z"/><path d="M19 16v4M17 18h4"/>',
      chrono: '<circle cx="12" cy="12" r="9"/><path d="M12 7.5V12l3 2"/><path d="M12 3.5v.5M20.5 12H20M12 20.5V20M3.5 12H4"/>',
      desc: '<path d="M4 6h16M4 12h11M4 18h6"/>',
      asc: '<path d="M4 6h6M4 12h11M4 18h16"/>',
      chrono_desc: '<path d="M3.6 12a8.5 8.5 0 1 0 2.6-6.1"/><path d="M3.5 3.5v4h4"/><path d="M12 7.5V12l3 2"/>',
      easy: '<path d="M6 20v-5"/><path d="M12 20v-10M18 20V5" opacity=".3"/>',
      hard: '<path d="M6 20v-5M12 20v-10M18 20V5"/>',
      random: '<path d="M3 7h3c4 0 6 10 10 10h5"/><path d="M3 17h3c1.6 0 2.9-1.6 4-3.5M13.9 9.5C15 8 16.2 7 18 7h3"/><path d="M18.5 4.5L21 7l-2.5 2.5M18.5 14.5L21 17l-2.5 2.5"/>',
    };
    const sortIcon = v => svgIcon(SORT_ICONS[v], 'class="dd-ico" width="16" height="16"');
    function renderTopbarControls() {
      updateTopbarThresholds();
      fitTopbar();
    }

    function mediaRows(list) {
      if (list.length <= 3) return [list];
      const cut = Math.ceil(list.length / 2);
      return [list.slice(0, cut), list.slice(cut)];
    }

    // Media: one button each, remembered. Drawn as soon as its row is read (index.html): drawn at DOMContentLoaded,
    // the first frame showed the sidebar without them, the filter under them 63 px higher
    function renderSideSeg() {
      const seg = document.getElementById('media-seg-side');
      if (!seg) return;
      const btn = m => `<button type="button" class="seg-btn ${m === MEDIA ? 'active' : ''}" data-media="${m}" onclick="setMediaMode('${m}')">${esc(mediaLabel(m, true))}</button>`;
      seg.innerHTML = mediaRows(MEDIAS).map(r => `<div class="seg-row">${r.map(btn).join('')}</div>`).join('');
      seg.hidden = MEDIAS.length === 1;
    }

    function renderSearchControls() {
      renderSideSeg();
      for (const id of ['media-dd-side', 'media-dd-phone']) {
        const dd = document.getElementById(id);
        if (!dd) continue;
        dd.hidden = MEDIAS.length === 1;
        // In Japanese an audiobook's short name, as on the buttons: the full one made the menu the row's widest
        makeDropdown(dd, { options: MEDIAS.map(m => ({ value: m, label: mediaLabel(m, LANG === 'ja') })), value: MEDIA, onChange: setMediaMode });
      }
      updatePhoneTitles();
      const sortOptions = SORTS.filter(v => KNOWN.available || !DIFFICULTY_SORTS.includes(v))
        .map(v => ({ value: v, label: t('sort_' + v), pre: sortIcon(v) }));
      const sortChange = v => {
        store.set('sort', v);
        document.getElementById('sort-input').value = v;
        submitSearchForm();
      };
      const sortEl = document.getElementById('sort-select');
      if (sortEl) makeDropdown(sortEl, { options: sortOptions, value: SORT, title: t('sort_title'), onChange: sortChange });
      // The phone's sort, under the box: its icon, and its choice's name where the row has room (search.js placePhone)
      const sortPhone = document.getElementById('sort-select-phone');
      if (sortPhone) {
        const cur = sortOptions.find(o => o.value === SORT) || sortOptions[0];
        makeDropdown(sortPhone, { sized: false, options: sortOptions, value: SORT, title: `${t('sort_title')}: ${cur.label}`,
                                  onChange: sortChange, labelFor: o => `${o.pre}<span class="sq-label">${esc(o.label)}</span>` });
        sortPhone.querySelector('.dd-btn').setAttribute('aria-label', `${t('sort_title')}: ${cur.label}`);
      }
      document.getElementById('sort-input').value = SORT;
      renderLearnControl();
      document.getElementById('media-input').value = MEDIA;
      syncHiddenFolders();
      initSearchBar();
      renderMultiSwitch();
      document.querySelectorAll('.furi-btn').forEach(b => b.classList.toggle('off', document.documentElement.classList.contains('no-furigana')));
      showAudioOnly(MEDIA_BOOT.search_audio_only === true);
    }

    // The sort and i+1 send the form as Search does: the chips first become its `q`, `exact` and `ruby_only`
    function submitSearchForm() {
      // Through the bar's own send, so a box of nothing but * is searched by no sort or i+1 pick either (search_bar.js loneStar)
      if (typeof sbSubmit === 'function') { sbSubmit(); return; }
      const form = document.querySelector('form.search-bar');
      if (typeof sbSync === 'function') sbSync();
      form.submit();
    }

    // 絞り込み (the title list's switch, search_bar.js#renderMultiSwitch)
    function setMultiPick(on) {
      multiPick = on;
      store.set('multiPick', multiPick ? 'on' : 'off');
      clearPins();
      pinFolders(currentFolders);
      if (!multiPick && currentFolders.length > 1) applyFolders(currentFolders.slice(-1), true);
      if (allResults.length === 0 && (PARAMS.get('q') || wholeTitles())) setEmptyStateForFolders(currentFolders);
      if (multiPick && pinnedFolders.length) sidebarShown = SIDEBAR_PAGE;
      if (sidebarData) { drawSidebar(); revealChosen(); }
      if (multiPick && pinnedFolders.length) { const side = document.querySelector('.sidebar'); if (side) side.scrollTop = 0; }
      renderFilterNote();
      refreshFolderHints();
    }

    // Called by index.html as soon as the top bar is read, before any panel, so the first frame shows the
    // page as the boot will, with no text flashing in the bar or the page on a tap on a tab.
    // Until DOMContentLoaded it drew the Search panel on every tab, the one the HTML leaves showing, and a bar
    // with every label. The bar's labels follow its width; the page's scrollbar takes the same room on every
    // tab, short or long (app.css), so the width is the same from the first frame on every tab.
    function bootFirstFrame() {
      document.head.insertAdjacentHTML('beforeend', `<style id="boot-tab">[data-tab-panel]:not([data-tab-panel="${TAB}"]) { display: none !important; }</style>`);
      applyI18n(document.querySelector('.topbar'));
      document.querySelectorAll('.nav-tab').forEach(a => a.classList.toggle('active', a.dataset.tab === TAB));
      goToKeptPlace();
      fitTopbar();
      // The bar's height for the sticky sidebar's offset from the first frame: set at DOMContentLoaded, the sidebar
      // stood 58 px higher for a frame on a reload where the page was left (search.js#updateTopbarH sets it after)
      const bar = document.querySelector('.topbar');
      if (bar) pageVar('--topbar-h', bar.offsetHeight + 'px');
      // Media's list and work pages, Custom's folders and files with them, wait to be drawn and set where they
      // were left (settleMediaPage): a Custom page showed the list's buttons for a frame, then a half-drawn page
      if (TAB === 'media') document.documentElement.classList.add('media-settling');
      // Search's row waits to be set up (index.html #first-frame), hidden where a browser draws before that. This
      // listener is the last one added, so it shows the row once every other has run
      if (TAB === 'search' && document.readyState === 'loading') {
        document.documentElement.classList.add('search-settling');
        document.addEventListener('DOMContentLoaded', () => document.documentElement.classList.remove('search-settling'));
      }
    }

    // Media's list and work pages draw in passes (the bar of buttons, the list, then the place it was left:
    // a reload showed the top for 90 ms, then jumped 1,500 px). They show once drawn and placed, in one
    // go. A page at its top shows after 400 ms at the latest, so a slow answer shows its loading line; one
    // come back to a place waits up to 3 s, as shown sooner it stood at its top, then jumped (a big Custom
    // folder answers in about 1 s on a phone)
    function settleMediaPage(done) {
      const show = () => { document.documentElement.classList.remove('media-settling'); releaseKeptPlace(); };
      setTimeout(show, keptPlaceHeld ? 3000 : 400);
      Promise.resolve(done).finally(show);
    }

    // Saved, Library and Settings draw in passes as their data comes (a list, then its ▶s; the counts, then
    // the check; a snapshot, then the settings), and each pass moved the text for a frame (not so on
    // Search or Guide, which draw once; Media: settleMediaPage). Their panes show
    // once the tab's init has drawn them, in one go, and after 400 ms at the latest, so a slow answer
    // shows its loading line. The sub-tab bar waits with them (its Library Check dot comes with the
    // check); the heading shows at once.
    // The card stands at the height it had last time, for this sub-tab at this width: drawn at once with the
    // heading, it grew from 614 to 1,300 px while its panes came. Its height is kept once the panes are
    // drawn, never at the 400 ms show.
    const TAB_HEIGHTS_KEY = 'aobana_tab_heights';
    function tabHeightKey(panel) {
      const pane = panel.querySelector(':is(.lib-pane, .set-pane, .saved-pane):not([hidden])');
      const sub = pane ? (pane.dataset.libPane || pane.dataset.setPane || pane.dataset.savedPane || '') : '';
      return `${TAB}/${sub}/${window.innerWidth}`;
    }
    function readTabHeights() { try { return JSON.parse(localStorage.getItem(TAB_HEIGHTS_KEY) || '{}') || {}; } catch (e) { return {}; } }
    function settleTabPanel(done) {
      const panel = document.querySelector(`[data-tab-panel="${TAB}"]`);
      if (!panel) return;
      panel.classList.add('tab-settling');
      const card = panel.querySelector(':scope > .panel');
      const kept = card && readTabHeights()[tabHeightKey(panel)];
      // The page does not scroll while the card stands at its kept height and is still loading: the
      // reader could scroll down into an empty card. The wheel, a finger and the scrolling keys do
      // nothing then; the page keeps its scrollbar, so nothing moves sideways. Let go at 8 s however it goes.
      let unlock = () => {};
      if (kept > 0) {
        const s = getComputedStyle(card), edge = ['paddingTop', 'paddingBottom', 'borderTopWidth', 'borderBottomWidth'].reduce((n, k) => n + (parseFloat(s[k]) || 0), 0);
        card.style.minHeight = (s.boxSizing === 'border-box' ? kept : kept - edge) + 'px';
        const keys = ['ArrowUp', 'ArrowDown', 'PageUp', 'PageDown', 'Home', 'End', ' '];
        const hold = e => {
          if (e.type === 'keydown' && (!keys.includes(e.key) || e.target.closest?.('input, textarea, select, [contenteditable]'))) return;
          e.preventDefault();
        };
        for (const ev of ['wheel', 'touchmove', 'keydown']) window.addEventListener(ev, hold, { passive: false, capture: true });
        const timer = setTimeout(() => unlock(), 8000);
        unlock = () => {
          clearTimeout(timer);
          for (const ev of ['wheel', 'touchmove', 'keydown']) window.removeEventListener(ev, hold, { capture: true });
        };
      }
      const show = () => { panel.classList.remove('tab-settling'); releaseKeptPlace(); };
      setTimeout(show, 400);
      Promise.resolve(done).finally(() => {
        show();
        unlock();
        if (!card) return;
        card.style.minHeight = '';
        const heights = readTabHeights(), key = tabHeightKey(panel);
        delete heights[key];
        heights[key] = card.offsetHeight;
        const keys = Object.keys(heights);
        for (const k of keys.slice(0, Math.max(0, keys.length - 40))) delete heights[k];
        try { localStorage.setItem(TAB_HEIGHTS_KEY, JSON.stringify(heights)); } catch (e) {}
      });
    }

    // Settings, Library and Saved come back where they were left after Back, Forward and a reload: the place
    // is kept for each step of the tab's history, its sub-tab included, and set again once the panes are drawn.
    // Come to from another tab, they open on the sub-tab last open, at its top (openKeptSubTab); a link and a
    // sub-tab open at the top. The browser's own try came before the panes were drawn and found a short page:
    // the top.
    const tabPlaceHere = () => location.pathname + location.search + location.hash;
    const tabPlaceKey = () => 'aobana_place_' + ((history.state && history.state.aobanaSeq) || '');
    function readTabPlace() {
      const nav = (performance.getEntriesByType('navigation')[0] || {}).type;
      let kept = null;
      if (nav === 'back_forward' || nav === 'reload') try { kept = JSON.parse(sessionStorage.getItem(tabPlaceKey()) || 'null'); } catch (e) {}
      return kept && kept.y > 0 && kept.at === tabPlaceHere() ? kept : null;
    }
    function keepTabPlace(done) {
      if ('scrollRestoration' in history) history.scrollRestoration = 'manual';
      window.addEventListener('pagehide', () => {
        try { sessionStorage.setItem(tabPlaceKey(), JSON.stringify({ at: tabPlaceHere(), y: Math.round(window.scrollY) })); } catch (e) {}
      });
      const kept = readTabPlace();
      // 保存's お気に入り puts its first card back itself (cards.js restoreSearchReturn, html.search-return)
      if (document.documentElement.classList.contains('search-return')) return done;
      if (!kept) { holdTabTop(done); return done; }
      const place = placeWhenGrown(kept.y);
      Promise.resolve(done).finally(() => { releaseKeptPlace(); place(); });
      return done;
    }
    // The page's place, set by the function this returns: a page still growing then (the Library's counts) gets it
    // when long enough, unless the reader scrolls first or 3 s pass. `held`: a page that shrinks and grows again
    // as it is drawn (the start page, search.js) is kept there that long, in ms
    function placeWhenGrown(y, held = 0) {
      let grown = null, stopped = false;
      const stop = () => { stopped = true; if (grown) grown.disconnect(); ['wheel', 'touchstart', 'keydown', 'mousedown'].forEach(t => window.removeEventListener(t, stop, true)); };
      ['wheel', 'touchstart', 'keydown', 'mousedown'].forEach(t => window.addEventListener(t, stop, true));
      setTimeout(stop, held || 3000);
      const place = () => {
        if (stopped) return;
        window.scrollTo({ top: y, behavior: 'instant' });
        if (!held && Math.abs(window.scrollY - y) < 2) return stop();
        if (!grown) { grown = new ResizeObserver(place); grown.observe(document.body); }
      };
      return place;
    }
    // A tab opened anew stays at its top: the browser goes to the element its address names, and shows that place
    // for a frame before a script can put it back. So no box has a sub-tab's name (#lib-folders) as its id: the
    // boxes end in -box. Held all the same until the panes are drawn and the page has loaded, unless the reader
    // scrolls first or 3 s pass.
    // The app landing on a part itself (settingsScrollTo: Settings' manga text from Reading mode) lets the top go
    let tabTopHeld = null;
    function releaseTabTop() { if (tabTopHeld) tabTopHeld(); tabTopHeld = null; }
    function holdTabTop(done) {
      if (!location.hash) return;
      // Only a sub-tab's name holds the top: an address naming a part of the tab (#search-workers-card,
      // #lib-workers) is the tab's own to land on once its cards are in (settingsScrollTo)
      // A hash that is not valid percent-encoding names no part: nothing to hold
      let id;
      try { id = decodeURIComponent(location.hash.slice(1)); } catch { return; }
      const named = id.match(/^([a-z]+)-(.+)$/);
      const pane = named && document.querySelector(`[data-${named[1]}-pane="${CSS.escape(named[2])}"]`);
      if (!pane && document.getElementById(id)) return;
      const evs = ['wheel', 'touchstart', 'keydown', 'mousedown'];
      let held = true;
      const back = () => { if (held && window.scrollY) window.scrollTo({ top: 0, behavior: 'instant' }); };
      const off = () => { held = false; window.removeEventListener('scroll', back); evs.forEach(t => window.removeEventListener(t, off, true)); };
      tabTopHeld = off;
      window.addEventListener('scroll', back);
      evs.forEach(t => window.addEventListener(t, off, true));
      const loaded = document.readyState === 'complete' ? null : new Promise(r => window.addEventListener('load', r, { once: true }));
      Promise.all([Promise.resolve(done).catch(() => {}), loaded]).then(() => { back(); setTimeout(() => { back(); off(); }, 50); });
      setTimeout(off, 3000);
    }

    // A page put back where it was left (Back, Forward, a reload) is there from the first frame, its height held
    // until it is drawn: it showed its top, the bar floating, for a few frames, then jumped.
    // Library, Settings, Saved (keepTabPlace), Media (mediaKeptY) and Search (searchKeptY) put a page back.
    let keptPlaceHeld = false;
    function goToKeptPlace() {
      // A search's place is the app's to set (cards.js restoreSearchReturn): the browser's own, on a reload,
      // put the page back at its top after it stood where it was left
      if (TAB === 'search' && 'scrollRestoration' in history) history.scrollRestoration = 'manual';
      const kept = TAB === 'library' || TAB === 'settings' || TAB === 'saved' ? readTabPlace() : null;
      const y = kept ? kept.y : TAB === 'media' ? mediaKeptY() : TAB === 'search' ? searchKeptY() : 0;
      const bar = document.querySelector('.topbar');
      if (!(y > 0) || !bar) return;
      if ('scrollRestoration' in history) history.scrollRestoration = 'manual';
      document.body.style.minHeight = `${y + window.innerHeight}px`;
      // The sidebar's row too (app.css .kept-place): the sidebar sticks inside it, and until the results came it was
      // too short to hold it there, so the sidebar stood off the top, then moved down twice
      document.documentElement.style.setProperty('--kept-h', `${y + window.innerHeight}px`);
      document.documentElement.classList.add('kept-place');
      keptPlaceHeld = true;
      window.scrollTo(0, y);
      topbarSentinel(bar);
      syncTopbarStuck();
      if (TAB !== 'search') return;
      // Let go at 4 s, as its hidden results are (index.html), unless its search is still awaited or its card being
      // put back (search.js#searchHoldsPlace): then once that is done
      const letGo = () => typeof searchHoldsPlace === 'function' && searchHoldsPlace() ? setTimeout(letGo, 250) : releaseKeptPlace();
      setTimeout(letGo, 4000);
      // Chrome puts a page back at its top once it has read it, on a reload: until the results come and
      // their card takes over, the page goes back where it was left, unless the reader scrolls
      const evs = ['wheel', 'touchstart', 'keydown', 'mousedown'];
      const guard = () => {
        if (!keptPlaceHeld || document.querySelector('#results .card')) return off();
        if (Math.round(window.scrollY) !== y) window.scrollTo(0, y);
      };
      const off = () => {
        window.removeEventListener('scroll', guard);
        evs.forEach(ev => window.removeEventListener(ev, off, true));
      };
      window.addEventListener('scroll', guard, { passive: true });
      evs.forEach(ev => window.addEventListener(ev, off, { capture: true, passive: true }));
    }
    // The search's return (cards.js restoreSearchReturn) puts its card back once the results are in;
    // until then the page stands where it was left, its results hidden
    function searchKeptY() {
      if (!document.documentElement.classList.contains('search-return')) return 0;
      let s = null;
      try { s = JSON.parse(sessionStorage.getItem('aobana_search_return') || 'null'); } catch (e) {}
      return s && s.y > 0 ? s.y : 0;
    }
    function releaseKeptPlace() {
      if (!keptPlaceHeld) return;
      keptPlaceHeld = false;
      document.body.style.minHeight = '';
      document.documentElement.classList.remove('kept-place');
      // What stands under the bar by that place looks again (search.js pinSearchBox): a search with no result moves nothing itself
      window.dispatchEvent(new Event('scroll'));
    }

    // Library, Settings and 保存 come back on the sub-tab last open, at its top, when they are come to
    // from another tab, as 保存 did already. The sub-tab goes in the address, so a reload and Back
    // keep it with its place. Never over an address that names a sub-tab or a part, nor on a reload or
    // Back, which keep their own. `known`: the kept sub-tab is one this page has
    function openKeptSubTab(prefix, kept, first, known) {
      if (location.hash || !kept || kept === first || !known) return;
      const how = (performance.getEntriesByType('navigation')[0] || {}).type;
      if (how === 'reload' || how === 'back_forward') return;
      history.replaceState(history.state, '', `${location.pathname}${location.search}#${prefix}-${kept}`);
    }

    document.addEventListener("DOMContentLoaded", () => {
      applyI18n();
      renderTopbarControls();
      document.querySelectorAll('.nav-tab').forEach(a => a.classList.toggle('active', a.dataset.tab === TAB));
      document.querySelectorAll('[data-tab-panel]').forEach(p => { p.hidden = p.dataset.tabPanel !== TAB; });
      document.getElementById('boot-tab')?.remove();

      if (TAB === 'search') {
        store.set('aobana_last_search', window.location.pathname + window.location.search);
        renderSearchControls();
        initFetch();
        pinSearchBox();
        initSidebarTooltip();
        const filter = document.getElementById('folder-filter');
        filter.setAttribute('aria-label', t('filter_folders'));
        filter.addEventListener('input', filterFolders);
        document.querySelector('.sidebar').addEventListener('scroll', e => {
          const s = e.currentTarget;
          if (s.scrollTop + s.clientHeight > s.scrollHeight - 600) moreSidebar();
        }, { passive: true });
        document.getElementById('folder-list-dynamic').addEventListener('click', e => {
          if (e.detail > 1) { e.preventDefault(); return; }
          const link = e.target.closest('.folder-link[data-folder]');
          if (link) setFolder(link.dataset.folder || null, e);
        });
        // A title is a button with no link behind it, so a long press on a phone opens no link
        // menu; Enter and Space pick it as a click does.
        document.getElementById('folder-list-dynamic').addEventListener('keydown', e => {
          if (e.key !== 'Enter' && e.key !== ' ') return;
          const link = e.target.closest('.folder-link[data-folder]');
          if (link) { e.preventDefault(); link.click(); }
        });
      } else if (TAB === 'saved') {
        settleTabPanel(keepTabPlace(initSavedTab()));
      } else if (TAB === 'media') {
        const seg = document.getElementById('media-seg');
        seg.innerHTML = MEDIAS.map(m => `<button type="button" class="seg-btn ${m === MEDIA_TAB_FILTER ? 'active' : ''}" data-media="${m}" onclick="setMediaTabFilter('${m}')">${esc(mediaLabel(m, true))}</button>`).join('');
        seg.hidden = MEDIAS.length === 1;
        document.getElementById('media-filter').addEventListener('input', onMediaFilterInput);
        settleMediaPage(initMediaTab());
        initSidebarTooltip();
      } else if (TAB === 'library') {
        settleTabPanel(keepTabPlace(initLibraryTab()));
        initSidebarTooltip();
      } else if (TAB === 'settings') {
        settleTabPanel(keepTabPlace(initSettingsTab()));
      } else if (TAB === 'guide') {
        initGuideTab();
      }

      if (!MEDIAS_ON.length) showMediaOff();
      // The tabs' dots (notices.js), then one window at most: the welcome (a new user), what's new
      // (a new version's first page), or the update
      startTabDots();
      if (setupMode() || store.get('welcomed') !== '1') openWelcome();
      else checkWhatsNew();
    });

    function initSidebarTooltip() {
      const tooltip = document.getElementById('sidebar-tooltip');
      if (!tooltip) return;

      let tooltipTimeout = null;
      let isTooltipActive = false;
      let closeGraceTimeout = null;

      function showTooltip(targetLink, text) {
        tooltip.textContent = text;
        tooltip.style.display = 'block';
        tooltip.style.visibility = 'hidden';
        // Measured from the corner: at the last place it showed, near the right edge, its width shrank to
        // the room left there, a character a line in Japanese
        tooltip.style.left = '0px';
        tooltip.style.top = '0px';
        // data-tip-side="left": one line, left of its target on the same row (the Check's dots)
        const leftSide = targetLink.dataset?.tipSide === 'left';
        tooltip.classList.toggle('one-line', leftSide);

        const rect = targetLink.getBoundingClientRect();
        const tipRect = tooltip.getBoundingClientRect();
        const viewWidth = pageWidthNow();

        let left = rect.right + 10;
        let top = rect.top + (rect.height - tipRect.height) / 2;
        if (leftSide && rect.left - tipRect.width - 4 >= 12) left = rect.left - tipRect.width - 4;

        else if (left + tipRect.width > viewWidth - 12) {
          left = Math.max(12, Math.min(rect.left, viewWidth - tipRect.width - 12));
          top = rect.bottom + 6;
          if (top + tipRect.height > window.innerHeight - 12) {
            top = rect.top - tipRect.height - 6;
          }
        }
        if (top < 12) top = 12;
        if (top + tipRect.height > window.innerHeight - 12) {
          top = window.innerHeight - tipRect.height - 12;
        }

        tooltip.style.left = `${left}px`;
        tooltip.style.top = `${top}px`;
        tooltip.style.visibility = 'visible';
        tooltip.classList.add('visible');
        isTooltipActive = true;
      }

      function hideTooltip() {
        clearTimeout(tooltipTimeout);
        tooltip.classList.remove('visible');
        tooltip.style.display = 'none';
      }

      function scheduleHide() {
        clearTimeout(tooltipTimeout);
        hideTooltip();
        clearTimeout(closeGraceTimeout);
        closeGraceTimeout = setTimeout(() => { isTooltipActive = false; }, 200);
      }

      const sidebarEl = document.querySelector('.sidebar');
      if (sidebarEl) {
        sidebarEl.addEventListener('mouseover', (e) => {
          const link = e.target.closest('.folder-link');
          if (!link) { scheduleHide(); return; }
          // The name itself, not the label around it with the medium's tag: the label never overflows, and since
          // 3.0 no cut-off title showed its full name.
          const span = link.querySelector('.folder-name') || link.querySelector('span:first-child');
          if (!span) { scheduleHide(); return; }

          if (span.scrollWidth - span.clientWidth > 1) {
            const text = labelText(span).trim();
            clearTimeout(tooltipTimeout);
            clearTimeout(closeGraceTimeout);
            if (isTooltipActive) {
              showTooltip(link, text);
            } else {
              tooltipTimeout = setTimeout(() => { showTooltip(link, text); }, 120);
            }
          } else {
            scheduleHide();
          }
        });

        sidebarEl.addEventListener('mouseout', (e) => {
          const link = e.target.closest('.folder-link');
          if (link) {
            if (e.relatedTarget && link.contains(e.relatedTarget)) return;
            scheduleHide();
          }
        });

        sidebarEl.addEventListener('scroll', () => { hideTooltip(); isTooltipActive = false; }, { passive: true });
      }

      // The Check's counts: what it was, on hover with a mouse (data-tip); a phone taps
      // instead (library_check.js#anToggleDot)
      document.addEventListener('mouseover', (e) => {
        if (TOUCH_ONLY) return;
        const el = e.target.closest?.('[data-tip]');
        if (!el) return;
        clearTimeout(tooltipTimeout);
        clearTimeout(closeGraceTimeout);
        if (isTooltipActive) showTooltip(el, el.dataset.tip);
        else tooltipTimeout = setTimeout(() => { showTooltip(el, el.dataset.tip); }, 120);
      });
      document.addEventListener('mouseout', (e) => {
        const el = e.target.closest?.('[data-tip]');
        if (el && !(e.relatedTarget && el.contains(e.relatedTarget))) scheduleHide();
      });

      document.addEventListener('mouseover', (e) => {
        const row = e.target.closest('.media-row');
        if (!row) return;
        const el = e.target.closest('.media-name, .media-author');
        if (el && el.scrollWidth - el.clientWidth > 1) {
          clearTimeout(tooltipTimeout);
          clearTimeout(closeGraceTimeout);
          if (isTooltipActive) showTooltip(el, labelText(el).trim());
          else tooltipTimeout = setTimeout(() => { showTooltip(el, labelText(el).trim()); }, 120);
        } else {
          scheduleHide();
        }
      });
      document.addEventListener('mouseout', (e) => {
        const el = e.target.closest('.media-row .media-name, .media-row .media-author');
        if (el && !(e.relatedTarget && el.contains(e.relatedTarget))) scheduleHide();
      });

      window.addEventListener('scroll', () => { hideTooltip(); isTooltipActive = false; }, { passive: true, capture: true });
      document.addEventListener('mousedown', () => { hideTooltip(); isTooltipActive = false; });
    }

    let isComposing = false;
    let justConfirmed = false;
    // The IME guard as one test: a key while a conversion is open, or the one that confirmed it, is the IME's
    function imeBusy(e) {
      return !!(e && (e.isComposing || e.keyCode === 229)) || isComposing || justConfirmed;
    }
    let activeCardIndex = -1;
    let lastNavTime = 0;

    function getVisibleCards() {
      wholeResults();
      return Array.from(document.querySelectorAll('#results .card, #results .media-subfolder > summary'))
        .filter(el => !el.closest('[hidden]') && !(el.matches('summary') ? el.parentElement.parentElement : el).closest('details:not([open])'));
    }

    function updateActiveCard(newIndex) {
      const cards = getVisibleCards();
      if (cards.length === 0) return;
      cards.forEach(c => c.classList.remove('keyboard-active'));
      if (newIndex < 0) newIndex = 0;
      if (newIndex >= cards.length) newIndex = cards.length - 1;
      activeCardIndex = newIndex;
      const activeCard = cards[activeCardIndex];
      if (activeCard) {
        activeCard.classList.add('keyboard-active');
        showActiveCard(activeCard, activeCardIndex === 0);
      }
    }
    // A card picked with the keys shows whole in the part of the window nothing covers: the top bar, a docked path
    // or filter row and Search's pinned box sit over the page, and the card stopped under them (going up,
    // the first card stayed half hidden). The first card brings the page to its top when it
    // shows whole there, as the page was before any scroll.
    function showActiveCard(card, first) {
      const r = card.getBoundingClientRect();
      if (first && r.bottom + window.scrollY <= window.innerHeight) { window.scrollTo({ top: 0, behavior: 'instant' }); return; }
      let { top, bottom } = clearBand(Math.round(r.left + r.width / 2));
      const gap = 8;
      if (r.top < top + gap) {
        // Going up brings back a row slid away while going down: it covers its place under the bar once the page moves
        for (const el of document.querySelectorAll('.pin-away')) {
          const s = getComputedStyle(el);
          if (s.position === 'sticky' || s.position === 'fixed') top = Math.max(top, (parseFloat(s.top) || 0) + el.offsetHeight);
        }
      }
      if (r.top < top + gap) window.scrollBy({ top: r.top - top - gap, behavior: 'instant' });
      else if (r.bottom > bottom - gap) window.scrollBy({ top: Math.min(r.bottom - bottom + gap, r.top - top - gap), behavior: 'instant' });
    }
    // What covers the window down a column: whatever is fixed or sticky there, measured, as the rows docked differ by page
    function clearBand(x) {
      const covers = y => {
        for (let n = document.elementFromPoint(x, y); n && n !== document.body; n = n.parentElement) {
          const p = getComputedStyle(n).position;
          if (p === 'fixed' || p === 'sticky') return true;
        }
        return false;
      };
      const h = window.innerHeight;
      let top = 0, bottom = h;
      for (let y = 0; y < h / 2; y += 4) if (covers(y)) top = y + 4;
      for (let y = h - 1; y > h / 2; y -= 4) if (covers(y)) bottom = y - 3;
      return { top, bottom };
    }

    // Two lists: the app's keys and Reading mode's. It opens on the one in use.
    function showShortcutsTab(name) {
      document.querySelectorAll('#shortcuts-modal [data-sc-tab]').forEach(b => {
        const on = b.dataset.scTab === name;
        b.classList.toggle('active', on);
        b.setAttribute('aria-selected', on ? 'true' : 'false');
      });
      document.querySelectorAll('#shortcuts-modal [data-sc-pane]').forEach(p => { p.hidden = p.dataset.scPane !== name; });
    }
    function toggleShortcutsModal() {
      const modal = document.getElementById('shortcuts-modal');
      if (modal) {
        const reading = typeof isReadingModeOpen === 'function' && isReadingModeOpen();
        if (!modal.classList.contains('open')) showShortcutsTab(reading ? 'reader' : 'app');
        const isOpen = modal.classList.toggle('open');
        // Another window still open keeps the page from scrolling
        if (!reading) document.documentElement.style.overflow = isOpen || document.querySelector('.modal-overlay.open') ? 'hidden' : '';
      }
    }

    // An open window keeps the keyboard, as a native modal dialog does: focus moves to the window,
    // Tab and Shift+Tab go round its own controls, and closing it gives focus back to what opened it.
    // The window itself takes focus, not its first button, so Enter never confirms by accident.
    const DIALOG_FOCUSABLE = 'a[href], button:not([disabled]), input:not([disabled]):not([type="hidden"]), select:not([disabled]), textarea:not([disabled]), summary, [tabindex]:not([tabindex="-1"])';
    const dialogStack = [];
    const dialogOpeners = new WeakMap();
    const isShown = el => !!el && el.isConnected && el.getClientRects().length > 0;
    function topDialog() {
      for (let i = dialogStack.length - 1; i >= 0; i--) if (dialogStack[i].classList.contains('open')) return dialogStack[i];
      // ★'s box (cards.js openFavBox) is a window too, though no .modal-overlay
      return typeof favBox !== 'undefined' && favBox && favBox.box && favBox.box.isConnected ? favBox.box : null;
    }
    function dialogFocusables(m) {
      return [...m.querySelectorAll(DIALOG_FOCUSABLE)].filter(el => !el.closest('[hidden]') && isShown(el));
    }
    function dialogOpened(m) {
      if (dialogStack.includes(m)) return;
      const prev = document.activeElement;
      const under = prev && prev.closest ? prev.closest('.modal-overlay.open') : null;
      dialogOpeners.set(m, {
        el: prev && prev !== document.body && !m.contains(prev) ? prev : null,
        fallback: under && under !== m ? (dialogOpeners.get(under) || {}).el || null : null,
      });
      dialogStack.push(m);
      if (m.contains(document.activeElement)) return;
      const card = m.querySelector('[role="dialog"]') || m;
      if (!card.hasAttribute('tabindex')) card.tabIndex = -1;
      card.focus({ preventScroll: true });
    }
    function dialogClosed(m) {
      const i = dialogStack.indexOf(m);
      if (i < 0) return;
      dialogStack.splice(i, 1);
      const from = dialogOpeners.get(m) || {};
      dialogOpeners.delete(m);
      const active = document.activeElement;
      if (active && active !== document.body && !m.contains(active)) return;
      const back = [from.el, from.fallback].find(isShown);
      if (back) { try { back.focus({ preventScroll: true }); } catch (e) {} }
      else if (active && m.contains(active)) active.blur();
    }
    function trapDialogTab(e) {
      if (e.key !== 'Tab' || e.altKey || e.ctrlKey || e.metaKey) return;
      const m = topDialog();
      if (!m) return;
      const items = dialogFocusables(m);
      const card = m.querySelector('[role="dialog"]') || m;
      const active = document.activeElement;
      if (!items.length) { e.preventDefault(); card.focus({ preventScroll: true }); return; }
      const first = items[0], last = items[items.length - 1];
      const inside = m.contains(active) && active !== card && items.includes(active);
      if (e.shiftKey && (!inside || active === first)) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && (!inside || active === last)) { e.preventDefault(); first.focus(); }
    }
    document.addEventListener('DOMContentLoaded', () => {
      const watch = new MutationObserver(records => {
        for (const r of records) {
          const m = r.target;
          const open = m.classList.contains('open');
          if (open && !dialogStack.includes(m)) dialogOpened(m);
          else if (!open && dialogStack.includes(m)) dialogClosed(m);
        }
      });
      const watchDialog = m => {
        watch.observe(m, { attributes: true, attributeFilter: ['class'] });
        m.addEventListener('touchmove', noDragBehind, { passive: false });
        if (m.classList.contains('open')) dialogOpened(m);
      };
      document.querySelectorAll('.modal-overlay').forEach(watchDialog);
      // A window built after the page loaded (exports.js exportModal) is watched as it joins the page
      new MutationObserver(records => {
        for (const r of records) for (const n of r.addedNodes) if (n.nodeType === 1 && n.matches('.modal-overlay')) watchDialog(n);
      }).observe(document.body, { childList: true });
      document.addEventListener('keydown', trapDialogTab, true);
    });

    // The tab tapped while it is open, in the bar or the ☰, does the same on every tab: the page slides
    // to its top as it is, its sub-tab kept, with no reload. 保存 and Library bring their lists and
    // counts up to date where they stand. Before, four tabs loaded again, Library back on Overview
    document.addEventListener('click', e => {
      const a = e.target.closest ? e.target.closest('.nav-tab[data-tab]') : null;
      if (!a || a.dataset.tab !== TAB || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
      e.preventDefault();
      setMenu(false);
      // Pressed again while the page slides up, it changes nothing: only the first press counts
      if (slideBusy) return;
      if (TAB === 'media' && typeof mediaToTop === 'function') mediaToTop();
      else slideToTop();
      if (TAB === 'saved') refreshSavedPane();
      else if (TAB === 'library') refreshLibraryTapped();
    });

    // The wheel's events as they come: a trackpad's coast after the fingers lift is one stream in one
    // direction, only ever slowing down. A new scroll is one after a pause, one the other way, or one that has
    // sped up three events running to three times where it began (fingers put back on the trackpad start from
    // next to nothing). Speed is the last three events' distance over their time, by the events' own clock:
    // when the page is busy, Chrome hands the events over late and merged, and only their speed stays true.
    // While the page slides, a pause counts only once six frames came on time in it since the page was last
    // busy: a busy page draws none, and draws a few before the late events come. An event that moves nothing up or down is none of
    // these: a Mac sends some within a coast. Whether an event can
    // be cancelled says nothing either: on a Mac, Chrome lets some of a coast's own events be cancelled.
    // Read by slideToTop's own listener, which runs after this one.
    const WHEEL_GAP = 120;
    let wheelLast = { t: -1e9, dir: 0, pts: [], v: null, rises: 0, from: 0 };
    let wheelNew = true, wheelEmpty = false, wheelQuiet = true, wheelFree = 0;
    window.addEventListener('wheel', e => {
      const now = performance.now();
      const unit = e.deltaMode === 1 ? 40 : e.deltaMode === 2 ? window.innerHeight : 1;
      const dy = (e.deltaY || 0) * unit, size = Math.abs(dy), dir = Math.sign(dy);
      wheelEmpty = size < 1;
      wheelFree = 0;
      if (wheelEmpty) { wheelNew = false; return; }
      const gap = slideHeld ? wheelQuiet : now - wheelLast.t > WHEEL_GAP;
      wheelQuiet = false;
      const near = !gap && dir === wheelLast.dir, ts = e.timeStamp || now;
      const pts = [...(near ? wheelLast.pts : []), [ts, size]].slice(-4);
      const v = pts.length === 4 && ts > pts[0][0] ? (pts[1][1] + pts[2][1] + pts[3][1]) / (ts - pts[0][0]) : null;
      const rises = near && v !== null && wheelLast.v !== null && v > wheelLast.v ? wheelLast.rises + 1 : 0;
      const from = rises === 1 ? wheelLast.v : wheelLast.from;
      wheelNew = !near || (rises >= 3 && v >= 3 * from && v - from >= 0.3);
      wheelLast = { t: now, dir, pts, v, rises, from };
    }, { passive: true, capture: true });

    // The page slid to its top by the bar (its tab, its number key), the same on every tab: the browser's own
    // smooth scroll's time, its slowing at the end a fifth shorter, and on Media one glide over lines still
    // to load. The coast of a scroll from before neither stops it nor moves the page down after it;
    // a new scroll (the wheel again, a touch, a key, the scrollbar) stops it where it is. The tab
    // pressed again, or its key, is no new scroll. Before, Chrome let none of this happen: Media's climb stopped
    // at the coast's next event, and the smooth scroll took no wheel until it ended. target: where to go now,
    // read each frame, null when done: a place, or {to, hold} (Media's lines not loaded yet above, mediaToTop);
    // without one, the top.
    let slideRun = 0, slideBusy = false, slideHeld = 0;
    // Search and Media, further than 15,000 px from the top (at 1280 px about 81 of する's cards, or 480 of a
    // show's lines): the bar's tab and key put the page at its top at once, no glide. The rest of slideToTop
    // holds as it is: Media's lines still to load above (counted in the distance), the coast that may not move
    // the page after.
    const SLIDE_JUMP = 15000;
    // Chrome's smooth scroll's time: 1.29 s for 6,000 px, 1.49 s for 8,000 (its root over 60); 2.4 s at most
    const slideTime = d => Math.min(2400, 1000 * Math.sqrt(d) / 60);
    // Its curve: a soft start, most of the way in the middle, then the slowing at the end
    const slideEase = p => {
      const bez = (t, a, b) => 3 * a * t * (1 - t) ** 2 + 3 * b * t * t * (1 - t) + t ** 3;
      let lo = 0, hi = 1;
      for (let i = 0; i < 24; i++) { const m = (lo + hi) / 2; if (bez(m, 0.45, 0.3) < p) lo = m; else hi = m; }
      return bez((lo + hi) / 2, 0, 1);
    };
    function slideToTop(target = () => (window.scrollY < 1 ? null : 0)) {
      if (slideBusy) return;
      const run = ++slideRun;
      slideBusy = true;
      let jump = null;
      const events = ['wheel', 'touchstart', 'keydown', 'pointerdown'];
      const ownKey = String(TAB_ORDER.indexOf(TAB) + 1);
      const end = () => { if (run === slideRun) slideBusy = false; };
      let climbing = true;
      const off = () => {
        events.forEach(ev => window.removeEventListener(ev, on, { capture: true }));
        if (slideHeld === run) { slideHeld = 0; document.documentElement.classList.remove('sliding'); }
      };
      const on = e => {
        if (run !== slideRun) return off();
        if (e.type === 'wheel' && !wheelNew) { if (e.cancelable && !wheelEmpty) e.preventDefault(); return; }
        if (climbing && (e.type === 'keydown' ? e.key === ownKey || e.repeat
            : e.type !== 'wheel' && e.target.closest && e.target.closest(`.nav-tab[data-tab="${TAB}"]`))) return;
        off();
        if (climbing) { slideRun++; climbing = false; slideBusy = false; }
      };
      events.forEach(ev => window.addEventListener(ev, on, { passive: false, capture: true }));
      // The coast cannot be refused event by event: Chrome lets only a gesture's first wheel event be cancelled,
      // and the coast's gesture began before the key. So the page takes no wheel while it slides, and after,
      // until the coast ends (app.css html.sliding); the slide's own scrolling goes on
      wheelQuiet = performance.now() - wheelLast.t > WHEEL_GAP;
      wheelFree = wheelQuiet ? 6 : 0;
      slideHeld = run;
      document.documentElement.classList.add('sliding');
      // A scroll the browser still runs (the wheel's own smoothing of the coast) is ended first: it fought the
      // glide frame by frame
      window.scrollTo({ top: window.scrollY, behavior: 'instant' });
      // One glide from where the page stands to where it goes. A load that puts lines above moves the page and
      // its goal alike, and the glide goes on from there; a goal that moves alone is met from where the page
      // stands, without a jump. hold: the lowest the page may go now (Media's next lines not come yet); time
      // stands still while it waits there.
      let leg = null, set = null, prev = null;
      const frame = now => {
        if (run !== slideRun) return off();
        const dt = prev === null ? 0 : now - prev;
        prev = now;
        // A frame run late, or long after the one before, is the page busy: the count starts again, and the
        // pause is by the frame's own time (a frame begun before the page got busy runs after it)
        const late = performance.now() - now;
        if (dt >= 50 || late >= 50) wheelFree = 0;
        else if (dt > 0) wheelFree++;
        if (wheelFree >= 6 && now - wheelLast.t > WHEEL_GAP) wheelQuiet = true;
        if (climbing) {
          const y = window.scrollY, aim = target();
          if (leg && set !== null && Math.abs(y - set) >= 1) { leg.from += y - set; leg.to += y - set; }
          if (aim === null) { climbing = false; end(); }
          else {
            const to = typeof aim === 'number' ? aim : aim.to, hold = typeof aim === 'number' ? -Infinity : aim.hold;
            if (jump === null) jump = (TAB === 'search' || TAB === 'media') && y - to > SLIDE_JUMP;
            if (jump) {
              const pos = Math.round(Math.max(to, hold));
              if (Math.abs(y - pos) >= 1) window.scrollTo({ top: pos, behavior: 'instant' });
            } else if (!leg) {
              if (Math.abs(y - Math.max(to, hold)) >= 1) leg = { from: y, to, t0: now, dur: slideTime(Math.abs(y - to)) };
            } else if (Math.abs(to - leg.to) >= 1) {
              const e = slideEase(Math.min(1, (now - leg.t0) / leg.dur));
              if (e > 0.95) leg = { from: y, to, t0: now, dur: slideTime(Math.abs(y - to)) };
              else { leg.from = (y - to * e) / (1 - e); leg.to = to; }
            }
            if (leg) {
              let pos = leg.from + (leg.to - leg.from) * slideEase(Math.max(0, Math.min(1, (now - leg.t0) / leg.dur)));
              if (pos < hold) { pos = hold; leg.t0 += dt; }
              window.scrollTo({ top: Math.round(pos), behavior: 'instant' });
              set = window.scrollY;
            }
          }
        } else if (wheelQuiet) return off();
        requestAnimationFrame(frame);
      };
      frame(performance.now());
    }

    function handleSearchTabClick(e) {
      if (TAB === 'search') return;
      const last = store.get('aobana_last_search');
      if (last) {
        e.preventDefault();
        // The search comes back as it was left, not from its top: its return, saved as it closed,
        // counts as a card's (cards.js restoreSearchReturn)
        try {
          const back = JSON.parse(sessionStorage.getItem('aobana_search_return') || 'null');
          if (back && back.auto && back.url === last) {
            delete back.auto;
            sessionStorage.setItem('aobana_search_return', JSON.stringify(back));
          }
        } catch (err) {}
        window.location.href = last;
      }
    }

    function handleSearchSubmit(e, form) {
      if (isComposing || justConfirmed) {
        if (e && e.preventDefault) e.preventDefault();
        return false;
      }
      // The chips become the query (search_bar.js) in a field of their own, the `q` read after it; a query
      // wholly in quotes stays so, as the server reads it
      if (typeof sbSync === 'function') sbSync();
      const qInput = form.querySelector('input[name="q"]');
      const exactInput = form.querySelector('input[name="exact"]');
      const exactOn = !!exactInput && !exactInput.disabled;
      qInput.value = normalizeQuery(qInput.value, exactOn);

      const qVal = qInput.value.trim();
      if (qVal) {
        const p = new URLSearchParams();
        p.set('q', qVal);
        if (exactOn) p.set('exact', 'on');
        const rubyOnlyInput = form.querySelector('input[name="ruby_only"]');
        if (rubyOnlyInput && !rubyOnlyInput.disabled) p.set('ruby_only', 'on');
        if (SORT) p.set('sort', SORT);
        if (MEDIA && MEDIA !== 'all') p.set('media', MEDIA);
        const learnInput = form.querySelector('#learn-input');
        if (learnInput && !learnInput.disabled) p.set('learn', learnInput.value);
        currentFolders.forEach(f => p.append('folder', f));
        const searchUrl = '/?' + p.toString();
        store.set('aobana_last_search', searchUrl);
      } else {
        cancelServerSearch(1);
        store.del('aobana_last_search');
      }
    }

    document.addEventListener("DOMContentLoaded", () => {
      const qInput = document.querySelector('input[name="q"]');
      const qForm = document.querySelector('form.search-bar');
      if (qInput && qForm) {
        qForm.addEventListener('compositionstart', () => {
          isComposing = true;
        });
        qForm.addEventListener('compositionend', () => {
          isComposing = false;
          justConfirmed = true;
          setTimeout(() => { justConfirmed = false; }, 60);
        });
        qInput.addEventListener('keydown', (e) => {
          if (e.key === 'Enter') {
            if (e.isComposing || e.keyCode === 229 || isComposing || justConfirmed) {
              e.preventDefault();
              return false;
            }
          }
        });
      }
    });

    // A tab opened by its number key leaves the page's search box alone; opened any other way,
    // Search's box takes the focus, and the Media list's too, unless the tab was opened by a number key. The key
    // leaves a mark for the page it opens, good for 3 s. The box is focused here rather than by autofocus,
    // which a page cannot undo: in a window without the focus it lands without a focus event.
    const TAB_BY_KEY = (() => {
      try {
        const at = Number(sessionStorage.getItem('aobana_tab_key') || 0);
        sessionStorage.removeItem('aobana_tab_key');
        return Date.now() - at < 3000;
      } catch (e) { return false; }
    })();
    // Not on a touch screen: no keyboard opens there, and a browser keeps its bars on screen while a box has the focus
    // Never on a title's or a folder's page: ↓, Space and End work there at once, and Q goes to its box
    if (!TAB_BY_KEY && !TOUCH_ONLY && (TAB === 'search' || (TAB === 'media' && !PARAMS.get('folder')))) {
      // Search's box, or in Media's list the one the Q key picks, once the page has drawn it. Not after a click
      // or a key press, Reading mode came back over the page, a window is open or something else has the focus.
      let acted = false;
      const act = () => { acted = true; };
      ['pointerdown', 'keydown'].forEach(t => window.addEventListener(t, act, { capture: true, once: true }));
      const box = () => TAB === 'search' ? document.querySelector('form.search-bar input[name="q"]')
        : ['media-filter', 'media-q', 'custom-cq', 'custom-q']
          .map(id => document.getElementById(id)).find(el => el && el.offsetParent !== null);
      const settle = () => {
        if (acted || (typeof isReadingModeOpen === 'function' && isReadingModeOpen()) || topDialog()
            || (document.activeElement && document.activeElement !== document.body)) return true;
        const el = box();
        if (!el) return false;
        el.focus({ preventScroll: true });
        return true;
      };
      document.addEventListener('DOMContentLoaded', () => {
        if (settle()) return;
        const mo = new MutationObserver(() => { if (settle()) mo.disconnect(); });
        mo.observe(document.body, { childList: true, subtree: true });
        setTimeout(() => mo.disconnect(), 5000);
      });
    }

    document.addEventListener('keydown', function(e) {
      if (typeof isReadingModeOpen === 'function' && isReadingModeOpen()) {
        // A window over the book (what's new, the changelog, an update) is closed by Esc here, and the book stays
        if (e.key !== 'Escape' || !document.querySelector('.modal-overlay.open:not(#shortcuts-modal)')) return;
        e.stopImmediatePropagation();
      }
      const activeTag = document.activeElement ? document.activeElement.tagName : '';
      // A chip of a search bar or its × is typing too
      const isInputActive = activeTag === 'INPUT' || activeTag === 'TEXTAREA' || activeTag === 'SELECT' || !!document.activeElement?.closest?.('.sb-field');

      if ((e.key === '?' || (e.shiftKey && (e.code === 'Slash' || e.key === '/')) || (e.key === '7' && !e.repeat)) && !isInputActive && !e.ctrlKey && !e.altKey && !e.metaKey) {
        const open = topDialog();
        if (open && open.id !== 'shortcuts-modal') return;
        e.preventDefault();
        toggleShortcutsModal();
        return;
      }

      if (e.key === 'Escape') {
        // The Escape that ends an IME conversion is the IME's: it closed the page's menus
        if (imeBusy(e)) return;
        const modal = document.getElementById('shortcuts-modal');
        if (modal && modal.classList.contains('open')) { toggleShortcutsModal(); return; }
        const welcome = document.getElementById('welcome-modal');
        if (welcome && welcome.classList.contains('open')) { if (!setupMode()) closeWelcome(false); return; }
        const reset = document.getElementById('reset-modal');
        if (reset && reset.classList.contains('open')) { closeReset(false); return; }
        const changelog = document.getElementById('changelog-modal');
        if (changelog && changelog.classList.contains('open')) { closeChangelog(); return; }
        const whatsNew = document.getElementById('whatsnew-modal');
        if (whatsNew && whatsNew.classList.contains('open')) { closeWhatsNew(); return; }
        const ankiModal = document.getElementById('anki-modal');
        if (ankiModal && ankiModal.classList.contains('open')) { if (!(e.isComposing || e.keyCode === 229)) closeAnkiDialog(); return; }
        const isOpen = id => { const m = document.getElementById(id); return m && m.classList.contains('open'); };
        if (isOpen('stop-modal')) { closeStop(false); return; }
        if (isOpen('checkfirst-modal')) {
          document.getElementById('checkfirst-modal').classList.remove('open');
          document.documentElement.style.overflow = document.querySelector('.modal-overlay.open') ? 'hidden' : '';
          return;
        }
        if (isOpen('unsaved-modal')) { closeUnsaved(); return; }
        if (closeGuideToc()) return;
        if (isOpen('update-modal')) {
          const later = document.querySelector('#update-modal [onclick="closeUpdate()"]');
          if (later && !later.hidden) closeUpdate();
          return;
        }
        if (document.documentElement.classList.contains('sheet-open') && typeof closeTitleSheet === 'function') { closeTitleSheet(); return; }
        document.querySelectorAll('.dd.open').forEach(d => {
          d.classList.remove('open');
          d.querySelector('.dd-btn')?.setAttribute('aria-expanded', 'false');
        });
        setMenu(false);
      }

      if (e.ctrlKey || e.altKey || e.metaKey) {
        return;
      }

      // Not behind an open window or the audio's full-screen view: the gate below takes the key
      if ((e.key === 'q' || e.key === 'Q' || e.code === 'KeyQ') && !isInputActive && !e.shiftKey
          && !topDialog() && !document.documentElement.classList.contains('audio-fullscreen')) {
        const qInput = [document.querySelector('input[name="q"]'), ...['media-detail-q', 'media-detail-filter', 'media-filter', 'media-q', 'custom-cq', 'custom-q'].map(id => document.getElementById(id))].find(el => el && el.offsetParent !== null);
        if (qInput) {
          e.preventDefault();
          qInput.focus();
          qInput.select();
          // Every bar's box opens its menu too (search_bar.js); Custom's 本文 box was not found
          qInput.dispatchEvent(new Event('sb-open'));
        }
        return;
      }

      if (!isInputActive) {
        // Behind an open window, or the audio's full-screen view, the cards and the bar's numbers take no keys
        if (topDialog() || document.documentElement.classList.contains('audio-fullscreen')) return;

        // The bar by number: 0 the Aobana icon, 1 to 6 the tabs left to
        // right, 7 the shortcuts window (above), 8 the quit menu, opened with its first item
        // focused: Enter quits, the arrows pick, Esc closes. Nothing is quit by the key itself.
        if (/^[0-68]$/.test(e.key) && !e.repeat) {
          const n = Number(e.key);
          if (n === 8) {
            const dd = document.getElementById('quit-dd');
            if (!dd) return;
            e.preventDefault();
            if (!dd.classList.contains('open')) dd.querySelector('.dd-btn').click();
            dd.querySelector('.quit-item')?.focus();
            return;
          }
          const targetTab = n === 0 ? null : TAB_ORDER[n - 1];
          const el = n === 0 ? document.querySelector('.topbar .brand') : document.querySelector(`.nav-tab[data-tab="${targetTab}"]`);
          if (el) {
            e.preventDefault();
            if (n === 0 || targetTab !== TAB) {
              try { sessionStorage.setItem('aobana_tab_key', String(Date.now())); } catch (err) {}
            }
            el.click();
          }
          return;
        }

        if ((e.key === 'f' || e.key === 'F') && !e.shiftKey) {
          e.preventDefault();
          releaseClickFocus();
          toggleFurigana();
          return;
        }

        // Nothing behind an open menu moves or is pressed
        if (document.querySelector('.dd.open')) return;

        const now = Date.now();
        const isNavKey = ((e.key === 'a' || e.key === 'A') && !e.shiftKey) || e.key === 'ArrowUp' ||
                         ((e.key === 'd' || e.key === 'D') && !e.shiftKey) || e.key === 'ArrowDown';
        if (isNavKey && e.repeat && (now - lastNavTime < 65)) {
          e.preventDefault();
          return;
        }

        if (((e.key === 'd' || e.key === 'D') && !e.shiftKey) || e.key === 'ArrowDown') {
          const cards = getVisibleCards();
          if (cards.length) {
            e.preventDefault();
            lastNavTime = now;
            releaseClickFocus();
            updateActiveCard(activeCardIndex + 1);
          }
        } else if (((e.key === 'a' || e.key === 'A') && !e.shiftKey) || e.key === 'ArrowUp') {
          const cards = getVisibleCards();
          if (cards.length) {
            e.preventDefault();
            lastNavTime = now;
            releaseClickFocus();
            updateActiveCard(activeCardIndex - 1);
          }
        } else if ((e.key === 'c' || e.key === 'C') && !e.shiftKey) {
          const cards = getVisibleCards();
          if (activeCardIndex >= 0 && activeCardIndex < cards.length) {
            const card = cards[activeCardIndex];
            const ctxBtn = card.querySelector('button[onclick*="toggleContext"]');
            releaseClickFocus();
            if (ctxBtn) { e.preventDefault(); ctxBtn.click(); }
            const epHeader = card.querySelector('.episode-header');
            if (epHeader) { e.preventDefault(); epHeader.click(); }
            if (card.matches('.media-subfolder > summary')) { e.preventDefault(); card.click(); }
          }
        } else if ((e.key === 's' || e.key === 'S') && !e.shiftKey) {
          const cards = getVisibleCards();
          if (activeCardIndex >= 0 && activeCardIndex < cards.length) {
            const card = cards[activeCardIndex];
            const starBtn = card.querySelector('button[onclick*="toggleSave"]');
            if (starBtn) { e.preventDefault(); releaseClickFocus(); starBtn.click(); }
          }
        } else if (e.key === 'Enter' && !e.shiftKey && !e.repeat) {
          // The card D and A picked opens in Media at its line; a folder row opens or shuts.
          // A focused button or link keeps its own Enter.
          const focused = document.activeElement;
          if (focused && focused !== document.body && focused.closest('a[href], button, summary, [tabindex]')) return;
          const cards = getVisibleCards();
          const card = cards[activeCardIndex];
          if (!card || !card.classList.contains('keyboard-active')) return;
          if (card.matches('.media-subfolder > summary')) { e.preventDefault(); card.click(); return; }
          const open = card.querySelector('button[onclick^="openInMedia"]');
          if (open && !open.disabled) { e.preventDefault(); open.click(); }
        }
      }
    });
