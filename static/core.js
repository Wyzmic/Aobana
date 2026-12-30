    const PAGE_BOOT = (document.querySelector('meta[name="aobana-boot"]') || {}).content || '';
    const RUN_KEYS = new Set(['aobana_last_search', 'aobana_last_media']);
    // A browser's own settings kept on the server too (browser_handoff.BROWSER_KEPT_KEYS, index.html): a
    // change of a kept key is sent a moment later, the keys changed since the last send only, and
    // at once when the page is hidden. Settings' Reset empties the copy (keptDrop).
    const kept = (() => {
      let keys = [];
      try { keys = JSON.parse((document.getElementById('aobana-kept-keys') || {}).textContent || '[]'); } catch (e) {}
      return { keys: new Set(keys), queue: {}, timer: null };
    })();
    function keptChange(k, v) {
      if (!kept.keys.has(k)) return;
      kept.queue[k] = v;
      clearTimeout(kept.timer);
      kept.timer = setTimeout(keptSend, 1500);
    }
    function keptSend() {
      clearTimeout(kept.timer);
      kept.timer = null;
      const items = kept.queue;
      if (!Object.keys(items).length) return;
      kept.queue = {};
      const body = JSON.stringify({ items });
      // keepalive outlives a closed tab, but browsers cap its body at 64 KB, counted in bytes as sent:
      // a kana is 3 of them. A larger body goes as an ordinary request, so it is never refused again and again
      fetch('/api/browser-settings', { method: 'POST', keepalive: new TextEncoder().encode(body).length < 60000,
                                       headers: { 'Content-Type': 'application/json', 'X-Aobana': '1' }, body })
        .then(r => { if (!r.ok) throw new Error(String(r.status)); })
        // Not kept this time (the server away, its folder not writable): sent again with the next change
        .catch(() => { kept.queue = { ...items, ...kept.queue }; });
    }
    function keptDrop() {
      clearTimeout(kept.timer);
      kept.queue = {};
      return fetch('/api/browser-settings', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Aobana': '1' },
                                              body: JSON.stringify({ drop: true }) }).catch(() => null);
    }
    document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'hidden') keptSend(); });
    const store = {
      get(k, d = null) { try { const v = localStorage.getItem(k); return v === null ? d : v; } catch (e) { return d; } },
      set(k, v) {
        if (RUN_KEYS.has(k) && PAGE_BOOT && store.get('aobana_boot') !== PAGE_BOOT) return false;
        // Only a real change reaches the server's copy: syncTheme writes 'theme' at every load, and
        // another browser's load must not put its own theme over the copy
        const was = store.get(k);
        try { localStorage.setItem(k, v); } catch (e) { return false; }
        if (was !== String(v)) keptChange(k, String(v));
        // Every change of the favourites: Saved's yellow dot follows (notices.js savedDotUpdate)
        if (k === 'savedSentences' && typeof savedDotUpdate === 'function') setTimeout(savedDotUpdate);
        return true;
      },
      del(k) { const was = store.get(k); try { localStorage.removeItem(k); } catch (e) { return; } if (was !== null) keptChange(k, null); },
    };
    // No copy on the server yet (the first start with this version): this browser's kept keys
    // start it
    if ((document.querySelector('meta[name="aobana-kept-exists"]') || {}).content !== '1') {
      for (const k of kept.keys) { const v = store.get(k); if (v !== null) keptChange(k, v); }
    }
    (function () {
      const boot = PAGE_BOOT;
      if (boot && store.get('aobana_boot') !== boot) {
        store.del('aobana_last_search');
        store.del('aobana_last_media');
        store.set('aobana_boot', boot);
      }
    })();
    // A page being left: Firefox fails every request still running as soon as the next page starts
    // loading (a tab, a link, a reload, the address bar), and this one stays on screen until that
    // page arrives. Such a failure counts as a cancel (an AbortError, which every caller passes
    // over), so the page being left shows no 「エラーが発生しました。」. The
    // page's own moves say so as they start (the Navigation API); the browser's own (a reload, the
    // address bar) only through beforeunload, listened to only while a request runs: Firefox keeps
    // no page with a request running in its back-forward cache anyway. A load that never ends
    // (stopped, a download) frees the page again after 10 s.
    let pageLeavingAt = 0;
    function pageLeaving() { return pageLeavingAt > 0 && Date.now() - pageLeavingAt < 10000; }
    function markPageLeaving() { pageLeavingAt = Date.now(); }

    // On a phone a drag on a dim behind a dialog or the ★ card, or on the card where nothing scrolls,
    // moves nothing behind it: a touchmove listener (passive: false) on the dim and the card. A box that
    // can scroll still does. Not touch-action: none, after which Edge dropped the first drag once the
    // dim was gone; not the page's overflow, which let the card slide under the keyboard
    function noDragBehind(e) {
      if (!e.cancelable || !matchMedia('(max-width: 720px)').matches) return;
      for (let el = e.target; el && el !== e.currentTarget; el = el.parentElement) {
        if (el.scrollHeight > el.clientHeight + 1 && /auto|scroll/.test(getComputedStyle(el).overflowY)) return;
      }
      e.preventDefault();
    }
    if (window.navigation && typeof window.navigation.addEventListener === 'function') {
      window.navigation.addEventListener('navigate', e => {
        if (e.destination && !e.destination.sameDocument && !e.downloadRequest) markPageLeaving();
      });
    }
    window.addEventListener('pageshow', () => { pageLeavingAt = 0; });
    function isCancel(e) { return !!e && e.name === 'AbortError'; }
    function asLeftPage(err) {
      return pageLeaving() && !isCancel(err) ? new DOMException('The page is being left', 'AbortError') : err;
    }
    (function () {
      let running = 0;
      const begin = () => { if (running++ === 0) window.addEventListener('beforeunload', markPageLeaving); };
      const end = () => { if (--running === 0) window.removeEventListener('beforeunload', markPageLeaving); };
      const watched = promise => { begin(); return promise.catch(err => { throw asLeftPage(err); }).finally(end); };
      const pageFetch = window.fetch.bind(window);
      window.fetch = (...args) => watched(pageFetch(...args));
      for (const m of ['json', 'text', 'blob', 'arrayBuffer']) {
        const read = Response.prototype[m];
        if (read) Response.prototype[m] = function () { return watched(read.call(this)); };
      }
    })();
    function esc(s) {
      return String(s == null ? '' : s).replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
    }
    // A name's written reading, 漢字（かな）, drawn as furigana over its word: every such piece of a name the
    // server found, longest first by its first letter, with the reading it draws, or 0 where it stays as written
    // A page drawn before they come (a first start on a big library) waits 1.5 s at most, then shows names as written
    let NAME_PIECES = new Map();
    const NAME_READY = Promise.race([new Promise(done => setTimeout(done, 1500)), fetch('/api/name-readings').then(r => r.ok ? r.json() : {}).then(d => {
      const byFirst = new Map();
      for (const [piece, drawn] of Object.entries((d && d.pieces) || {})) {
        if (!byFirst.has(piece[0])) byFirst.set(piece[0], []);
        byFirst.get(piece[0]).push([piece, drawn]);
      }
      for (const list of byFirst.values()) list.sort((a, b) => b[0].length - a[0].length);
      NAME_PIECES = byFirst;
    }).catch(() => {})]);
    // A name as its parts: { text } as written, { base, reading } a word with its reading over it
    function nameParts(s) {
      const text = String(s == null ? '' : s), parts = [];
      let at = 0;
      for (let i = 0; i < text.length;) {
        const hit = (NAME_PIECES.get(text[i]) || []).find(([piece]) => text.startsWith(piece, i));
        if (!hit) { i++; continue; }
        const [piece, drawn] = hit;
        if (drawn) {
          parts.push({ text: text.slice(at, i + drawn[0]) }, { base: piece.slice(drawn[0], drawn[1]), reading: drawn[2] });
          at = i + piece.length;
        }
        i += piece.length;
      }
      parts.push({ text: text.slice(at) });
      return parts.filter(p => p.base || p.text);
    }
    // The reading sits over its word, and the line grows above the word to hold it (search.css ruby.name-ruby)
    function nameRubyHtml(baseHtml, reading) {
      return `<ruby class="name-ruby"><span class="name-rb">${baseHtml}</span><rt>${esc(reading)}</rt></ruby>`;
    }
    function namePartsHtml(parts) {
      return parts.map(p => p.base ? nameRubyHtml(esc(p.base), p.reading) : esc(p.text)).join('');
    }
    function nameHtml(s) { return namePartsHtml(nameParts(s)); }
    // What a title filter finds a name by: as written, its words alone, and read
    function nameFilterTexts(s) {
      const parts = nameParts(s);
      if (!parts.some(p => p.base)) return [s];
      return [s, parts.map(p => p.base || p.text).join(''), parts.map(p => p.reading || p.text).join('')];
    }
    function fmt(n) { return Number(n || 0).toLocaleString(LANG === 'ja' ? 'ja-JP' : 'en-US'); }
    // A count after a label: 「メモ（2）」 in Japanese (style guide J6), "Notes (2)" in English
    function countLabel(label, n) { return LANG === 'ja' ? `${label}（${fmt(n)}）` : `${label} (${fmt(n)})`; }
    if (document.getAnimations) {
      let animSync = 0;
      new MutationObserver(() => {
        if (animSync) return;
        animSync = requestAnimationFrame(() => {
          animSync = 0;
          for (const a of document.getAnimations()) {
            if (a.startTime !== 0 && 'animationName' in a && a.effect && a.effect.getTiming().iterations === Infinity) a.startTime = 0;
          }
        });
      }).observe(document.documentElement, { childList: true, subtree: true, attributes: true, attributeFilter: ['class', 'hidden'] });
    }
    const ON_PHONE = (document.querySelector('meta[name="aobana-termux"]') || {}).content === '1';

    const LIST_CAP = 100;
    function capList(list, total = list.length) {
      return list.slice(0, LIST_CAP).map(f => `<li>${esc(f)}</li>`).join('')
        + (total > LIST_CAP ? `<li>${esc(t('list_more', { n: fmt(total - LIST_CAP) }))}</li>` : '');
    }
    const svgIcon = (paths, attrs = 'aria-hidden="true"') =>
      `<svg ${attrs} viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">${paths}</svg>`;
    // The icons a result card and an audiobook's line repeat, drawn whole each time: a <use> of one in the page is
    // a page of its own to the browser, and a chapter's 1,700 took it four times as long to style as these
    const LINE_ICONS = {
      media: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M3 9h18M8 4v5M16 4v5"/>',
      book: '<path d="M2 5.5A2.5 2.5 0 0 1 4.5 3H11v17H4.5A2.5 2.5 0 0 0 2 22z"/><path d="M22 5.5A2.5 2.5 0 0 0 19.5 3H13v17h6.5a2.5 2.5 0 0 1 2.5 2z"/>',
      copy: '<rect x="9" y="9" width="12" height="12" rx="2"/><path d="M5 15H4a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1h10a1 1 0 0 1 1 1v1"/>',
      'audio-copy': '<path d="M9 18V5l12-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="18" cy="16" r="3"/>',
      done: '<path d="M20 6 9 17l-5-5"/>',
      play: '<path d="m9 5 11 7-11 7z"/>',
      pause: '<path d="M8 5v14M16 5v14"/>',
    };
    const spriteIcon = name => svgIcon(LINE_ICONS[name], 'class="ico" aria-hidden="true"');
    // A close or remove button's ✕, the audio bar's own: the font's ✕ and × sat off the middle of a button
    const CLOSE_SVG = '<svg class="x-ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m6 6 12 12M6 18 18 6"/></svg>';

    let LANG = document.documentElement.getAttribute('lang') === 'en' ? 'en' : 'ja';
    function t(key, vars) {
      let s = (I18N[LANG] && I18N[LANG][key]) ?? I18N.ja[key] ?? key;
      if (vars) s = s.replace(/\{(\w+)\|([^|}]*)\|([^}]*)\}/g, (m, k, one, many) =>
        k in vars ? (Number(String(vars[k]).replace(/[^\d.-]/g, '')) === 1 ? one : many) : m);
      if (vars) for (const [k, v] of Object.entries(vars)) s = s.split(`{${k}}`).join(v);
      return s;
    }
    // A gesture's words for the screen they are read on: the key's _touch sibling on a touch screen, where it has one
    function tTouch(key, vars) {
      const touch = key + '_touch';
      return t(TOUCH_ONLY && I18N[LANG] && touch in I18N[LANG] ? touch : key, vars);
    }
    // A season's number as the titles under it write theirs: full-width in Japanese (「２期」 over
    // 「２期０１話」), as it is in English
    function seasonNumber(n) {
      return LANG === 'ja' ? String(n).replace(/\d/g, d => String.fromCharCode(d.charCodeAt(0) + 0xFEE0)) : String(n);
    }
    function applyI18n(root = document) {
      root.querySelectorAll('[data-i18n]').forEach(el => { el.textContent = t(el.dataset.i18n); });
      root.querySelectorAll('[data-i18n-html]').forEach(el => { el.innerHTML = t(el.dataset.i18nHtml); });
      root.querySelectorAll('[data-i18n-placeholder]').forEach(el => { el.placeholder = t(el.dataset.i18nPlaceholder); });
      root.querySelectorAll('[data-i18n-title]').forEach(el => { el.title = t(el.dataset.i18nTitle); });
      root.querySelectorAll('[data-i18n-aria]').forEach(el => { el.setAttribute('aria-label', t(el.dataset.i18nAria)); });
    }

    const TOUCH_ONLY = !!(window.matchMedia && matchMedia('(hover: none) and (pointer: coarse)').matches);
    // How long a phone's visible height must hold before a sheet follows it (kb-up, Reading mode's notes)
    const KB_SETTLE_MS = 90;
    const LABEL_CONTROLS = '.brand, .nav-tab, .seg-btn, .dd-btn, .dd-item, .exact-chip, .sq-btn, .btn, .icon-btn, '
      + '.search-btn, .reveal-btn, .path-back, .path-crumbs, .modal-close, .menu-btn, .sidebar-more, .media-kind, summary, label[for], '
      + '.rm-topbar-title, .rm-drawer-head, .rm-set-label, .rm-range-val, .rm-footer, .rm-toc-bm-item, '
      + '.rm-bm-where, .rm-bm-name, .rm-toast, .rm-peek-note, .rm-sub-ts, .rm-font-btn, .rm-font-opt, .rm-note-place, .rm-fallback-banner, '
      + '.anki-check, .anki-deck, .known-cols label, .an-keeper-label, .audio-volume, .history-chip button, .history-more, .help-fold, .filter-chip button, .guide-toc-list a, .quit-note, .lib-ov-row, .an-dot, .sb-head, .sb-note-row, .sb-note-under, .saved-undo'
      + (TOUCH_ONLY ? ', .folder-link, .media-row, .filter-chip, .history-chip a, .rm-search-row, .episode-header, .rm-toc-group, .rm-toc-item' : '');
    function hideLabelText(node) {
      const parent = node.parentElement;
      if (!parent || !node.data.trim() || parent.closest('svg, style, script, textarea, select, option')) return;
      const span = document.createElement('span');
      span.className = 'lbl';
      span.dataset.label = node.data;
      node.replaceWith(span);
    }
    function hideLabels(root) {
      const controls = root.matches?.(LABEL_CONTROLS) ? [root] : [];
      controls.push(...(root.querySelectorAll?.(LABEL_CONTROLS) || []));
      for (const el of controls) {
        const walk = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
        const texts = [];
        while (walk.nextNode()) texts.push(walk.currentNode);
        texts.forEach(hideLabelText);
      }
    }
    function labelText(el) {
      return [...el.querySelectorAll('.lbl')].map(s => s.dataset.label).join('') || el.textContent;
    }
    function startHidingLabels() {
      hideLabels(document.body);
      new MutationObserver(records => {
        for (const r of records) {
          if (r.type === 'characterData') {
            if (r.target.parentElement?.closest(LABEL_CONTROLS)) hideLabelText(r.target);
            continue;
          }
          for (const n of r.addedNodes) {
            if (n.nodeType === 3) { if (n.parentElement?.closest(LABEL_CONTROLS)) hideLabelText(n); }
            else if (n.nodeType === 1) {
              if (n.parentElement?.closest(LABEL_CONTROLS)) hideLabels(n.parentElement.closest(LABEL_CONTROLS));
              else hideLabels(n);
            }
          }
        }
      }).observe(document.body, { childList: true, subtree: true, characterData: true });
    }
    if (document.body) startHidingLabels();
    else document.addEventListener('DOMContentLoaded', startHidingLabels);

    // Keep a closing fold from pulling text above it down under the finger when scrollTop clamps
    // at the bottom, and shield the tap point briefly if a control itself disappears on tap.
    const FOLD_SPACERS = new WeakMap();
    function isWindowScroller(sc) {
      return !sc || sc === document.scrollingElement || sc === document.documentElement || sc === document.body;
    }
    function findFoldScroller(el, existingOnly) {
      for (let p = el && el.parentElement; p && p !== document.body && p !== document.documentElement; p = p.parentElement) {
        if (FOLD_SPACERS.has(p)) return p;
        if (existingOnly) continue;
        const st = getComputedStyle(p);
        if ((st.overflowY === 'auto' || st.overflowY === 'scroll' || st.overflowY === 'overlay') && p.scrollHeight > p.clientHeight + 1) {
          return p;
        }
      }
      const root = document.scrollingElement || document.documentElement;
      if (existingOnly) return FOLD_SPACERS.has(root) ? root : null;
      return root;
    }
    function getFoldScrollPos(sc) {
      return isWindowScroller(sc) ? window.scrollY : sc.scrollTop;
    }
    function setFoldScrollPos(sc, top) {
      if (isWindowScroller(sc)) window.scrollTo({ top, behavior: 'instant' });
      else sc.scrollTop = top;
    }
    function reclaimFoldSpacer(sc) {
      if (!sc) return;
      const state = FOLD_SPACERS.get(sc);
      if (!state || state.extra <= 0) return;
      if (!state.el.isConnected) { state.extra = 0; return; }
      const curScroll = getFoldScrollPos(sc);
      if (curScroll <= 0) {
        state.el.remove();
        state.extra = 0;
        return;
      }
      const clientH = isWindowScroller(sc) ? window.innerHeight : sc.clientHeight;
      const maxNow = Math.max(0, sc.scrollHeight - clientH);
      // Both heights are rounded, and a zoomed window's is a fraction: one pixel stays, or the page moves by one
      const slack = Math.floor(maxNow - curScroll) - 1;
      if (slack > 0) {
        state.extra = Math.max(0, state.extra - slack);
        if (state.extra <= 0) { state.el.remove(); state.extra = 0; }
        else state.el.style.height = state.extra + 'px';
      }
    }
    function setFoldSpacer(sc, height) {
      let state = FOLD_SPACERS.get(sc);
      if (!state) {
        const el = document.createElement('div');
        el.className = 'fold-scroll-spacer';
        el.setAttribute('aria-hidden', 'true');
        el.setAttribute('data-rm-ui', '1');
        el.style.cssText = 'height:0;flex-shrink:0;pointer-events:none;';
        state = { el, extra: 0 };
        FOLD_SPACERS.set(sc, state);
        (isWindowScroller(sc) ? window : sc).addEventListener('scroll', () => reclaimFoldSpacer(sc), { passive: true });
      }
      // Beside the list of titles the room goes into the column, so the list, which sticks beside it, stays too
      const column = isWindowScroller(sc) && [...document.querySelectorAll('.flex-row > .main-content')].find(el => el.offsetParent);
      const host = column || (isWindowScroller(sc) ? document.body : sc);
      if (!host) return;
      if (!state.el.isConnected) { state.extra = 0; host.appendChild(state.el); }
      const next = Math.max(0, Math.ceil(height));
      state.extra = next;
      if (next <= 0) state.el.remove();
      else state.el.style.height = next + 'px';
    }
    function anchorFoldClose(e) {
      if (e.defaultPrevented) return;
      const summary = e.target && e.target.closest && e.target.closest('summary');
      if (!summary) return;
      const details = summary.parentElement;
      if (!details || details.tagName !== 'DETAILS' || details.querySelector(':scope > summary') !== summary) return;
      const innerBtn = e.target.closest('button, a, input, select, textarea');
      if (innerBtn && summary.contains(innerBtn)) return;
      if (!details.open) return;
      if (details.closest('.rm-paginated')) return;
      const sc = findFoldScroller(details, false);
      if (!sc || getComputedStyle(sc).writingMode.startsWith('vertical')) return;
      e.preventDefault();
      closeInPlace(sc, summary, details, () => { details.open = false; });
    }
    // `line` stays where it is on the screen while `box` gets smaller, also at the very end of the page: room is kept
    // under it, and goes again as the reader scrolls up
    function closeInPlace(sc, line, box, change) {
      const beforeScroll = getFoldScrollPos(sc);
      const beforeTop = line.getBoundingClientRect().top;
      const beforeH = box.getBoundingClientRect().height;
      change();
      const dy = line.getBoundingClientRect().top - beforeTop;
      if (dy > 0.5) {
        const prevState = FOLD_SPACERS.get(sc);
        const curExtra = prevState && prevState.el.isConnected ? prevState.extra : 0;
        const collapsed = Math.max(dy, beforeH - box.getBoundingClientRect().height);
        setFoldSpacer(sc, curExtra + collapsed);
        setFoldScrollPos(sc, beforeScroll);
        reclaimFoldSpacer(sc);
      }
    }
    let tapShieldEl = null;
    let tapShieldTimer = null;
    let lastControlTap = null;
    function clearTapShield() {
      if (tapShieldTimer) { clearTimeout(tapShieldTimer); tapShieldTimer = null; }
      if (tapShieldEl) { tapShieldEl.remove(); tapShieldEl = null; }
    }
    function shieldTapPoint(x, y) {
      if (!document.body || !Number.isFinite(x) || !Number.isFinite(y) || (x === 0 && y === 0)) return;
      clearTapShield();
      tapShieldEl = makeShield(x, y, 48);
      document.body.appendChild(tapShieldEl);
      // Yomitan reads a tap some time after the finger lifts, so a touch screen keeps the cover longer;
      // the next touch removes it at once.
      tapShieldTimer = setTimeout(clearTapShield, TOUCH_ONLY ? 400 : 160);
    }
    // An empty <button>: Yomitan looks up a button's own text (text-source-generator.js), here none
    function makeShield(x, y, size) {
      const el = document.createElement('button');
      el.type = 'button';
      el.tabIndex = -1;
      el.className = 'tap-shield';
      el.setAttribute('aria-hidden', 'true');
      el.setAttribute('data-rm-ui', '1');
      el.style.cssText = `all:unset;position:fixed;left:${Math.round(x - size / 2)}px;top:${Math.round(y - size / 2)}px;width:${size}px;height:${size}px;z-index:2147483640;background:rgba(0,0,0,0.01);pointer-events:auto;`;
      return el;
    }
    // A tap outside an open menu on a touch screen only closes it. Yomitan reads that tap when the
    // finger lifts, before the click, so the point is covered from the touch on; the click is then
    // sent to the cover, where each menu's own outside-click rule closes it, and the page under
    // the finger gets nothing. A mouse is left alone. The font list closes on pointerdown itself.
    // A third field: the menu is covered only for a tap on text, so a button or a link under it acts
    // at once. The search menus of the pages, not Reading mode's, whose tap outside closes its whole window.
    const OPEN_POPUPS = [
      ['.dd.open', '.dd'],
      ['#rm-font-popup', '#rm-font-popup, .rm-font-btn'],
      ['#rm-bm-menu:not([hidden])', '#rm-bm-menu, #rm-bm-btn'],
      ['.topbar.open', '.topbar'],
      ['.guide-toc-list:not([hidden])', '.guide-toc'],
      ['.audio-speed.open', '.audio-speed'],
      ['.sb-wrap.sb-open:not(#rm-search-panel .sb-wrap)', '.sb-wrap', true],
    ];
    const ACTS_AT_ONCE = 'a[href], button, input, select, textarea, summary, label, [role="button"], [role="link"], '
      + '[role="tab"], [role="option"], [role="checkbox"], [role="switch"], [contenteditable=""], [contenteditable="true"]';
    let outsideShield = null;
    function clearOutsideShield() {
      if (!outsideShield) return;
      clearTimeout(outsideShield.timer);
      outsideShield.el.remove();
      outsideShield = null;
    }
    window.addEventListener('pointerdown', e => {
      clearOutsideShield();
      if (e.pointerType !== 'touch' && e.pointerType !== 'pen') return;
      if (!e.isPrimary || !e.target || !e.target.closest || !document.body) return;
      let host = null;
      for (const [open, inside, textOnly] of OPEN_POPUPS) {
        const menu = document.querySelector(open);
        if (!menu || e.target.closest(inside)) continue;
        if (textOnly && e.target.closest(ACTS_AT_ONCE + ', ' + LABEL_CONTROLS)) continue;
        host = menu.closest('.rm-dialog') || document.body;
        break;
      }
      if (!host) return;
      const el = makeShield(e.clientX, e.clientY, 64);
      host.appendChild(el);
      outsideShield = { el, timer: setTimeout(clearOutsideShield, 1000) };
    }, true);
    window.addEventListener('pointercancel', clearOutsideShield, true);
    window.addEventListener('click', e => {
      if (!outsideShield) return;
      if (e.target === outsideShield.el) { setTimeout(clearOutsideShield, 0); return; }
      e.preventDefault();
      e.stopImmediatePropagation();
      outsideShield.el.click();
      clearOutsideShield();
    }, true);
    function shieldLastControlTap() {
      if (lastControlTap && performance.now() - lastControlTap.at < 200) {
        shieldTapPoint(lastControlTap.x, lastControlTap.y);
      }
    }
    function maybeShieldDisappearedControl(hit) {
      if (!hit || hit.done) return;
      if (hit.x < 0 || hit.y < 0 || hit.x >= window.innerWidth || hit.y >= window.innerHeight) return;
      const top = document.elementFromPoint(hit.x, hit.y);
      if (!top || (!hit.ctrl.contains(top) && !top.closest(LABEL_CONTROLS))) {
        hit.done = true;
        shieldTapPoint(hit.x, hit.y);
      }
    }
    // The page's own width, in parts of a pixel. Never documentElement.clientWidth: it rounds, and at a zoom where the
    // page ends between two pixels a strip as wide as that stuck out, with a sideways scrollbar at every few widths; and
    // on a page too short to scroll it counts the room kept for the scrollbar, so a menu placed by it ended under there
    function pageWidthNow() { return document.documentElement.getBoundingClientRect().width; }
    // Heights the css reads, each on the elements that read it and not on the page: there a change styles every
    // element of the page again, 0.4 s on a phone with a long file open, at each move of the browser's own bar, each
    // row docked in the top bar and each size of the player's bar. A new var() of one of these names goes on this list.
    // One rule each, so an element drawn later has it too; not inherited, so what stands in them is left alone
    const PAGE_VARS = {
      '--kb-full-h': '#task-stack, .sidebar, .audio-bar, .rm-drawer-list',
      '--kb-vh': '.sidebar, .rm-drawer-panel, .rm-drawer-list, .rm-notes-card',
      '--sheet-row': '.sidebar',
      '--topbar-h': '.sidebar, #main-loading, form.search-bar',
      '--bar-h': '.sidebar, form.search-bar, .dock-watch, .landed-line, .guide-toc-list, #guide-body h2, #lib-silence-scan, '
        + '#lib-workers, #set-reader-box, .set-reader-media, .set-reader-sub',
      '--audio-bar-height': 'body, #task-stack, .sidebar, .audio-bar, .audio-study, .rm-main',
    };
    const pageVars = {};
    let pageVarRules = null;
    // The value as it is now, '' before the first; with `value`, written when it is another
    function pageVar(name, value) {
      if (value === undefined || value === pageVars[name]) return pageVars[name] || '';
      if (!pageVarRules) {
        const sheet = document.createElement('style'), names = Object.keys(PAGE_VARS);
        sheet.id = 'page-vars';
        sheet.textContent = names.map(n => `${PAGE_VARS[n]} { }`).join('\n')
          + names.map(n => `\n@property ${n} { syntax: '*'; inherits: false; }`).join('');
        document.head.appendChild(sheet);
        pageVarRules = Object.fromEntries(names.map((n, i) => [n, sheet.sheet.cssRules[i].style]));
      }
      pageVarRules[name].setProperty(name, value);
      return pageVars[name] = value;
    }
    // A phone's keyboard is up: a text field has the focus and the window is under three quarters of
    // the tallest it was at this width. The keyboard covers the page (index.html's
    // interactive-widget=resizes-visual), and Edge hides its bottom bar while it is up, so innerHeight
    // grows then: it is measured against itself, not against innerHeight. html.kb-up and --kb-vh (the
    // height above the keyboard) let a sheet with a box in it fill that height instead of its usual share
    // of it (app.css, reader.css)
    if (window.visualViewport && window.matchMedia && matchMedia('(pointer: coarse)').matches) {
      const TYPED = 'input[type=text], input[type=search], input:not([type]), textarea';
      let width = 0, tallest = 0, wasUp = false, pinRelease = 0;
      // The full height is kept per width: a phone turned and back while a box is typed in finds its own
      // again, and a width not seen yet starts from the window's, never from the keyboard-open height
      const tallestAt = new Map();
      const atWidth = (h, typing) => {
        if (window.innerWidth === width) return;
        if (width) tallestAt.set(width, tallest);
        width = window.innerWidth;
        tallest = typing ? (tallestAt.get(width) || Math.max(h, Math.round(window.innerHeight))) : 0;
      };
      const inTitleSheet = el => el?.id === 'folder-filter' && document.documentElement.classList.contains('sheet-open');
      const kbSync = () => {
        const h = Math.round(visualViewport.height);
        const rotated = width !== 0 && window.innerWidth !== width;
        const active = document.activeElement;
        const typing = !!active?.matches?.(TYPED);
        atWidth(h, typing);
        // The full height follows the window while nothing is typed in (not down to a closing keyboard's),
        // and is held while a box is: the tallest ever seen stayed after a moment taller (Edge's screenshot
        // hides its bars), and the sheet and its room were taller than the screen from then on
        if (!tallest || (!typing && h >= tallest * 0.85)) tallest = h;
        const up = typing && h < tallest * 0.75;
        const root = document.documentElement;
        pageVar('--kb-full-h', tallest + 'px');
        root.classList.toggle('kb-up', up);
        // --kb-vh is left as it was otherwise: only html.kb-up reads it
        if (up) pageVar('--kb-vh', h + 'px');
        if (wasUp && !up) root.classList.remove('kb-pin');
        else if (!typing && h >= tallest * 0.85) root.classList.remove('kb-pin');
        // A phone keyboard hidden while a search box keeps focus leaves the box and shuts its menu;
        // ignores keyboard height changes (h stays below 0.85 * tallest) and rotation (width changed)
        if (!rotated && wasUp && !up && typing && h >= tallest * 0.85) {
          const sb = active.closest?.('.sb-wrap');
          if (sb) { sb.dispatchEvent(new Event('sb-close')); active.blur(); }
        }
        wasUp = up;
      };
      // Followed once the height holds: a keyboard can open a bar taller and settle a frame later
      // (Edge on Android: 55 px for about 35 ms), and a sheet that followed both sizes jumped up and back
      let settle = 0;
      visualViewport.addEventListener('resize', () => {
        clearTimeout(settle);
        settle = setTimeout(kbSync, KB_SETTLE_MS);
      });
      const typedIn = el => {
        if (el?.matches?.(TYPED)) {
          clearTimeout(pinRelease);
          const h = Math.round(visualViewport.height);
          atWidth(h, true);
          if (!tallest || h >= tallest * 0.85) tallest = h;
          pageVar('--kb-full-h', tallest + 'px');
          document.documentElement.classList.add('kb-pin');
        }
        setTimeout(kbSync, 350);
      };
      document.addEventListener('focusin', e => typedIn(e.target));
      // Back hides the keyboard and leaves the box its focus: the next tap brings the keyboard with no focusin
      document.addEventListener('click', e => { if (inTitleSheet(e.target)) typedIn(e.target); });
      document.addEventListener('focusout', e => {
        clearTimeout(pinRelease);
        pinRelease = setTimeout(() => {
          if (!document.activeElement?.matches?.(TYPED) && Math.round(visualViewport.height) >= tallest * 0.85) {
            document.documentElement.classList.remove('kb-pin');
          }
        }, 700);
        setTimeout(kbSync, 350);
      });
      kbSync();
    }
    const FIELD_GROUPS = '.lib-edit, .fav-box, .fav-note, .rm-notes-composer, .rm-note-item';
    document.addEventListener('mousedown', e => {
      const field = document.activeElement;
      if (!field || !field.matches || !field.matches('input[type=text], input:not([type]), textarea')) return;
      const group = e.target.closest && e.target.closest('button') && e.target.closest(FIELD_GROUPS);
      if (group && group.contains(field)) e.preventDefault();
    }, true);
    let activeControlClick = null;
    document.addEventListener('pointerdown', clearTapShield, true);
    document.addEventListener('mousedown', e => {
      if (e.detail > 1 && e.target && e.target.closest) {
        const hdr = e.target.closest('summary, .episode-header');
        if (hdr) {
          const inner = e.target.closest('button, a, input, select, textarea');
          if (!inner || !hdr.contains(inner)) e.preventDefault();
        }
      }
    });
    document.addEventListener('click', e => {
      const hdr = e.target && e.target.closest && e.target.closest('summary, .episode-header');
      if (!hdr) return;
      const sel = window.getSelection && window.getSelection();
      if (sel && !sel.isCollapsed && !(hdr.contains(sel.anchorNode) && hdr.contains(sel.focusNode))) {
        sel.removeAllRanges();
      }
    }, true);
    document.addEventListener('click', e => {
      const ctrl = e.target && e.target.closest && e.target.closest(LABEL_CONTROLS);
      if (ctrl && (e.clientX || e.clientY)) {
        const hit = { ctrl, x: e.clientX, y: e.clientY, at: performance.now(), done: false };
        activeControlClick = hit;
        lastControlTap = hit;
        queueMicrotask(() => maybeShieldDisappearedControl(hit));
      } else {
        activeControlClick = null;
      }
    }, true);
    document.addEventListener('click', e => {
      anchorFoldClose(e);
      const hit = activeControlClick;
      activeControlClick = null;
      maybeShieldDisappearedControl(hit);
    });
    document.addEventListener('toggle', e => {
      if (e.target && e.target.tagName === 'DETAILS' && e.target.open) {
        reclaimFoldSpacer(findFoldScroller(e.target, true));
      }
    }, true);
    // A button a click or a tap focused takes the keyboard's focus ring in Chromium at the next key
    // (:focus-visible), even a key the page acts on elsewhere: ▷ kept the ring while ← and → moved
    // the audio to other lines. Such a key lets the click's focus go (releaseClickFocus); a focus
    // the keyboard gave stays, ring and all.
    let clickFocused = null, pointerLast = false;
    document.addEventListener('pointerdown', () => { pointerLast = true; }, true);
    document.addEventListener('keydown', () => { pointerLast = false; }, true);
    // A search box (type="search") is not emptied by the browser on Escape: each box keeps its own Escape
    document.addEventListener('keydown', e => { if (e.key === 'Escape' && !e.isComposing && e.keyCode !== 229 && e.target?.matches?.('input[type=search]')) e.preventDefault(); }, true);
    document.addEventListener('focusin', e => { clickFocused = pointerLast ? e.target : null; }, true);
    function isClickFocus(el) {
      return !!el && el === clickFocused && el === document.activeElement
        && !el.matches('input, textarea, select, [contenteditable="true"], [role="textbox"], [role="slider"]');
    }
    function releaseClickFocus() {
      const el = document.activeElement;
      if (!isClickFocus(el)) return;
      clickFocused = null;
      // Reading mode keeps its keys on its page, which draws no ring
      const stage = typeof isReadingModeOpen === 'function' && isReadingModeOpen() && document.getElementById('rm-stage');
      if (stage && stage !== el) { try { stage.focus({ preventScroll: true }); } catch (e) {} }
      else el.blur();
    }
    function setLang(lang) {
      store.set('lang', lang);
      location.reload();
    }
    document.documentElement.style.setProperty('--no-more', JSON.stringify(t('no_more')));

    const PARAMS = new URLSearchParams(window.location.search);
    // A link that searches for spaces alone is one with no word, as the box and the server read it
    if (PARAMS.has('q') && !PARAMS.get('q').trim()) PARAMS.set('q', '');
    const TAB = PARAMS.get('view') === 'saved' ? 'saved'
              : ['search', 'saved', 'media', 'library', 'settings', 'guide'].includes(PARAMS.get('tab')) ? PARAMS.get('tab') : 'search';
    // 時系列順 both ways, and 易しい順 / 難しい順 by the known words (shown only with a list)
    const SORTS = ['recommended', 'desc', 'asc', 'easy', 'hard', 'chrono', 'chrono_desc', 'random'];
    const DIFFICULTY_SORTS = ['easy', 'hard'];
    const MEDIA_BOOT = (() => {
      try { return JSON.parse(document.getElementById('aobana-media').textContent); }
      catch (e) { return { on: { subs: true, books: true }, setup: false, media: { shown: ['subs', 'epub'], coded: ['subs', 'epub'], analysed: ['subs', 'epub'], readable: ['subs', 'epub'], kinds: { subs: 'subs', epub: 'books' } } }; }
    })();
    // The media's lists, from the server's one list (aobana/media.py): the order the page shows them
    // in, the order of their codes in a folder key and a media set, the ones Check's analysis has, the
    // ones Reading mode opens, and each one's name in Settings (books for epub).
    const MEDIA_SHOWN = MEDIA_BOOT.media.shown;
    const MEDIA_CODED = MEDIA_BOOT.media.coded;
    const MEDIA_ANALYSED = MEDIA_BOOT.media.analysed;
    const MEDIA_READABLE = MEDIA_BOOT.media.readable;
    const MEDIA_KIND = MEDIA_BOOT.media.kinds;
    // A medium read as Custom is read (Custom, and one the registry adds `like` it: its folders, files and pages)
    // The media the registry adds to the five: Library's cards and lists take them as they come
    const MEDIA_ADDED = MEDIA_BOOT.media.added || [];
    const customShaped = m => ((MEDIA_BOOT.media.like || {})[m] || m) === 'custom';
    const MEDIA_ON = Object.fromEntries(MEDIA_CODED.map(m => [m, !!MEDIA_BOOT.on[MEDIA_KIND[m]]]));
    const MEDIAS_ALL = ['all', ...MEDIA_SHOWN];
    const MEDIAS_ON = MEDIAS_ALL.slice(1).filter(m => MEDIA_ON[m]);
    const MEDIAS = MEDIAS_ON.length > 1 ? ['all', ...MEDIAS_ON] : MEDIAS_ON.length ? MEDIAS_ON : ['all'];
    // `button`: a media button's label, an audiobook's short (ｵｰﾃﾞｨｵﾌﾞｯｸ, Audio); a menu and a sentence name it in full
    function mediaLabel(m, button) {
      if (m === 'all') return t(MEDIAS_ON.length === 2 ? 'media_both' : 'media_all');
      return t(button && m === 'audio' ? 'media_audio_button' : 'media_' + m);
    }
    const SORT = SORTS.includes(PARAMS.get('sort')) ? PARAMS.get('sort')
               : (SORTS.includes(store.get('sort')) ? store.get('sort') : 'recommended');
    const MEDIA = MEDIAS.includes(PARAMS.get('media')) ? PARAMS.get('media')
                : (MEDIAS.includes(store.get('media')) ? store.get('media') : MEDIAS[0]);
    let KNOWN = (() => {
      try { return JSON.parse(document.getElementById('aobana-known-words').textContent); }
      catch (e) { return { available: false, sources: [] }; }
    })();
    // オフ, i+1 を優先, then the exact levels; 'only' is i+1, its old name kept
    const LEARNS = ['off', 'first', 'lv0', 'only', 'lv2', 'lv3', 'none'];
    const LEARN_LEVELS = ['lv0', 'only', 'lv2', 'lv3'];
    const LEARN = !KNOWN.available ? 'off' : LEARNS.includes(PARAMS.get('learn')) ? PARAMS.get('learn')
                : (LEARNS.includes(store.get('learn')) ? store.get('learn') : 'off');
    let currentFolders = TAB === 'search' ? PARAMS.getAll('folder').filter(Boolean) : [];
    // No word, titles chosen and a level picked (i+0 to i+3, 既知語なし): a search of their every sentence
    function wholeTitles(folders = currentFolders) {
      return TAB === 'search' && !PARAMS.get('q') && folders.length > 0 && LEARN !== 'off' && LEARN !== 'first';
    }
    let pinnedFolders = [];
    try { pinnedFolders = JSON.parse(sessionStorage.getItem('pinnedFolders') || '[]'); } catch (e) {}
    if (!Array.isArray(pinnedFolders)) pinnedFolders = [];
    let multiPick = store.get('multiPick') === 'on';
    function clearPins() {
      pinnedFolders = [];
      try { sessionStorage.removeItem('pinnedFolders'); } catch (e) {}
    }
    function unpinFolder(f) {
      pinnedFolders = pinnedFolders.filter(p => p !== f);
      try { sessionStorage.setItem('pinnedFolders', JSON.stringify(pinnedFolders)); } catch (e) {}
    }
    function pinFolders(list) {
      if (!multiPick) return;
      const before = pinnedFolders.length;
      for (const f of list) if (f && !pinnedFolders.includes(f)) pinnedFolders.push(f);
      if (pinnedFolders.length !== before) {
        try { sessionStorage.setItem('pinnedFolders', JSON.stringify(pinnedFolders)); } catch (e) {}
      }
    }
    if (TAB === 'search') pinFolders(currentFolders);
    function searchParams() {
      const p = new URLSearchParams(window.location.search);
      p.delete('tab');
      p.set('sort', SORT);
      p.set('media', MEDIA);
      if (LEARN !== 'off') p.set('learn', LEARN);
      else p.delete('learn');
      p.delete('pin');
      pinnedFolders.forEach(f => p.append('pin', f));
      return p;
    }

    let allResults = [];
    let observer;
    const BATCH_SIZE = 25;
    // A lone surrogate (a favourites file can hold one) made encodeURIComponent throw, and the page's
    // script stopped at load: it is keyed as U+FFFD, a surrogate pair as it is
    function lineId(line) {
      const text = String(line).replace(/[\uD800-\uDBFF][\uDC00-\uDFFF]|[\uD800-\uDFFF]/g, m => m.length === 2 ? m : '\uFFFD');
      return btoa(unescape(encodeURIComponent(text)));
    }

    const RUBY_HTML_TAGS = {
      ruby: ['alpha'], rt: [], rp: [], rb: [], mark: ['hl-guess'], b: ['hl-guess'], br: [],
      span: ['hl-tail', 'hl-tail-p'], div: ['spacer'],
    };
    // A subtitle's speaker and sound tags, （ナミ） or (拍手), by i+1's rule (iplusone._tag_opens; a test
    // holds the two equal): one pair of brackets, not doubled, no sentence mark in it, on a line with
    // words outside every bracket. A line that is only （…） keeps it, and so do （（…）） and
    // （これはうまい！）. Wrapped so Settings can grey or hide them; a reading is not part of the text
    const SUB_TAG_OPEN = '（(', SUB_TAG_CLOSE = '）)';
    const SUB_TAG_GROUP = /[（(]([^（()）]*)[）)]/g;
    const SUB_TAG_MARK = /[。、！？!?…‥「」『』]/;
    const SUB_TAG_WORD = /[ぁ-ヿ㐀-鿿豈-﫿\u{20000}-\u{3347F}A-Za-zＡ-Ｚａ-ｚ0-9０-９]/u;
    function subTagSpans(text) {
      const spans = [];
      if (typeof text !== 'string' || !/[（(][^（()）]*[）)]/.test(text)) return spans;
      let depth = 0, outside = '';
      for (const ch of text) {
        if (SUB_TAG_OPEN.includes(ch)) depth++;
        else if (SUB_TAG_CLOSE.includes(ch)) depth = Math.max(0, depth - 1);
        else if (depth !== 1) outside += ch;
      }
      if (!SUB_TAG_WORD.test(outside)) return spans;
      for (const m of text.matchAll(SUB_TAG_GROUP)) {
        const a = m.index, b = a + m[0].length;
        if (!m[1].trim() || SUB_TAG_MARK.test(m[1])) continue;
        if ((a && SUB_TAG_OPEN.includes(text[a - 1])) || (b < text.length && SUB_TAG_CLOSE.includes(text[b]))) continue;
        spans.push([a, b]);
      }
      return spans;
    }
    // ⚟ (a voice off screen) and ☎ (one on the phone), on a line with words: grey with the tags under
    // 表示, and still shown, grey, under 非表示, which hides only the tags: they are no speaker's name
    // (sub-mark). A small gap follows one, drawn by the page, unless a bracket, a quote or a space
    // already does; and one comes before it after words, as in した⚟, unless a space, a bracket or 。
    // already does. Under 非表示 the tags beside it are gone, so the gap is judged past them too:
    // ⚟（スタッフB）流量 reads ⚟ 流量 (sub-voice-off, sub-voice-before-off)
    const SUB_VOICE_MARK = /[⚟☎]\uFE0F?/g;
    const SUB_VOICE_SPACED = /^[\s（(「『《≪｟〈＜“〝⟨⦅♪♬⚟☎]/;
    const SUB_VOICE_SPACED_BEFORE = /[\s（(「『《≪｟〈＜“〝⟨⦅）」』》≫｠〉＞”〟⟩⦆。、！？♪♬⚟☎\uFE0F]$/;
    function subVoiceSpans(text, tags) {
      if (!SUB_TAG_WORD.test(text.replace(SUB_VOICE_MARK, ''))) return [];
      const spans = [];
      for (const m of text.matchAll(SUB_VOICE_MARK)) {
        const a = m.index, b = a + m[0].length;
        if (tags.some(([x, y]) => a >= x && a < y)) continue;
        const after = b < text.length && !SUB_VOICE_SPACED.test(text.slice(b)) ? ' sub-voice' : '';
        const before = a > 0 && !SUB_VOICE_SPACED_BEFORE.test(text.slice(0, a)) ? ' sub-voice-before' : '';
        let end = b, start = a;
        for (let t; (t = tags.find(([x]) => x === end));) end = t[1];
        for (let t; (t = tags.find(([, y]) => y === start));) start = t[0];
        const afterOff = !after && end > b && end < text.length && !SUB_VOICE_SPACED.test(text.slice(end)) ? ' sub-voice-off' : '';
        const beforeOff = !before && start < a && start > 0 && !SUB_VOICE_SPACED_BEFORE.test(text.slice(0, start)) ? ' sub-voice-before-off' : '';
        spans.push([a, b, `sub-tag sub-mark${after}${before}${afterOff}${beforeOff}`]);
      }
      return spans;
    }
    // One line's tags wrapped in place, across the match's <b> and a name's readings; true when any was
    function markSubTagLine(doc, root) {
      const walker = doc.createTreeWalker(root, NodeFilter.SHOW_TEXT);
      const nodes = [];
      let text = '';
      while (walker.nextNode()) {
        const node = walker.currentNode;
        if (node.parentElement.closest('rt, rp')) continue;
        nodes.push([node, text.length]);
        text += node.data;
      }
      const tags = subTagSpans(text);
      const spans = tags.concat(subVoiceSpans(text, tags)).sort((x, y) => x[0] - y[0]);
      const at = (pos, end) => nodes.find(([node, from]) => end ? pos > from && pos <= from + node.data.length : pos >= from && pos < from + node.data.length);
      for (const [a, b, cls] of spans.reverse()) {
        const first = at(a, false), last = at(b, true);
        if (!first || !last) continue;
        const range = doc.createRange();
        range.setStart(first[0], a - first[1]);
        range.setEnd(last[0], b - last[1]);
        const span = doc.createElement('span');
        span.className = cls || 'sub-tag';
        span.appendChild(range.extractContents());
        range.insertNode(span);
      }
      return spans.length > 0;
    }
    // A search card's line, or a context's lines one by one
    function markSubTags(html) {
      if (typeof html !== 'string' || !/[（(⚟☎]/.test(html)) return html;
      const SPACER = '<div class="spacer"></div>';
      return html.split(SPACER).map(line => {
        const doc = new DOMParser().parseFromString(`<!doctype html><body>${line}`, 'text/html');
        return markSubTagLine(doc, doc.body) ? doc.body.innerHTML : line;
      }).join(SPACER);
    }
    const RUBY_HTML_DROP = new Set(['script', 'style', 'template', 'noscript', 'iframe', 'object', 'embed',
      'svg', 'math', 'textarea', 'title', 'xmp', 'noembed', 'noframes', 'select', 'head']);
    const RUBY_HTML_ESC = {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#x27;'};
    function sanitizeRubyHtml(html) {
      if (typeof html !== 'string' || !html) return '';
      const doc = new DOMParser().parseFromString(`<!doctype html><body>${html}`, 'text/html');
      const walk = node => {
        let out = '';
        for (const n of node.childNodes) {
          if (n.nodeType === Node.TEXT_NODE) {
            out += n.data.replace(/[&<>"']/g, c => RUBY_HTML_ESC[c]);
          } else if (n.nodeType === Node.ELEMENT_NODE) {
            const tag = n.localName;
            if (RUBY_HTML_DROP.has(tag)) continue;
            const classes = Object.prototype.hasOwnProperty.call(RUBY_HTML_TAGS, tag) ? RUBY_HTML_TAGS[tag] : null;
            const cls = n.getAttribute('class');
            const keep = classes && (tag === 'span' || tag === 'div' ? classes.includes(cls) : true);
            if (!keep) { out += walk(n); continue; }
            if (tag === 'br') { out += '<br>'; continue; }
            const attr = cls && classes.includes(cls) ? ` class="${cls}"` : '';
            out += `<${tag}${attr}>${walk(n)}</${tag}>`;
          }
        }
        return out;
      };
      return walk(doc.body);
    }

    const searchSeed = (() => {
      const fresh = Math.floor(Math.random() * 2147483647);
      if (TAB !== 'search') return fresh;
      const p = new URLSearchParams(window.location.search);
      const url = [p.get('q') || '', p.get('sort') || 'recommended', p.get('media') || 'all',
                   p.get('exact') || '', p.getAll('folder').join('\u0001'), p.get('ruby_only') || ''].join('\u0000');
      try {
        const last = JSON.parse(sessionStorage.getItem('aobana_seed') || 'null');
        if (last && last.url === url) return last.seed;
        sessionStorage.setItem('aobana_seed', JSON.stringify({ url, seed: fresh }));
      } catch (e) {}
      return fresh;
    })();
    const clientToken = (() => {
      try {
        let tok = sessionStorage.getItem('subsClient');
        if (!tok) {
          tok = Math.random().toString(36).slice(2) + Date.now().toString(36);
          sessionStorage.setItem('subsClient', tok);
        }
        return tok;
      } catch (e) {
        return 'tab-' + Math.random().toString(36).slice(2);
      }
    })();
    function apiSearchUrl(qs) {
      return `/api/search?${qs}&seed=${searchSeed}&client=${encodeURIComponent(clientToken)}`;
    }
    const API_HEADERS = { 'X-Aobana': '1' };
    // Why a file or folder did not open, in words: the system's own reason where it gave one, else a plain
    // sentence, never a code of the server's ('outside', 'unknown') nor a blank after the colon
    function revealErrText(res) {
      const e = res && typeof res.error === 'string' ? res.error : '';
      if (!res) return t('reveal_err_offline');
      return e.startsWith('failed:') && e.length > 7 ? t('reveal_err', { e: e.slice(7) }) : t('reveal_err_plain');
    }
    function apiPost(url, body) {
      return fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json', ...API_HEADERS }, body: JSON.stringify(body || {}) })
        .then(r => r.json()).then(res => { if (res && res.error === 'file_busy') showFileBusy(); return res; });
    }
    // A save another program kept from its file (app.py _file_busy): one notice, in Reading mode's
    // own place when it is open, else at the foot of the page; the old file is kept
    function showFileBusy() {
      showFileBusy.at = Date.now();
      if (typeof isReadingModeOpen === 'function' && isReadingModeOpen() && typeof rmToast === 'function') { rmToast(t('file_busy')); return; }
      // A notice at the bottom right with the others, the newest, for 5 s: it stood alone at the foot of
      // the page, over the player bar's buttons and the notice there
      document.getElementById('file-busy-notice')?.remove();
      const el = document.createElement('div');
      el.id = 'file-busy-notice';
      el.className = 'task-notice warn';
      el.setAttribute('role', 'alert');
      el.innerHTML = '<span></span>';
      el.firstChild.textContent = t('file_busy');
      document.getElementById('task-stack').insertBefore(el, document.getElementById('coverage-notice'));
      clearTimeout(showFileBusy.timer);
      showFileBusy.timer = setTimeout(() => el.remove(), 5000);
    }
    // A request of its own (a DELETE) that a held file answered gives the same notice
    function checkFileBusy(r) {
      if (r && r.status === 503) r.clone().json().then(d => { if (d && d.error === 'file_busy') showFileBusy(); }).catch(() => {});
    }
    let serverSearchInFlight = 0;
    function cancelServerSearch(grace) {
      if (serverSearchInFlight <= 0) return;
      serverSearchInFlight = 0;
      try {
        fetch(`/api/search/cancel?client=${encodeURIComponent(clientToken)}`, {
          method: 'POST', keepalive: true,
          headers: { 'Content-Type': 'application/json', ...API_HEADERS },
          body: JSON.stringify({ grace: grace || 0 }),
        }).catch(() => {});
      } catch (e) {}
    }
    window.addEventListener('pagehide', () => {
      if (TAB !== 'search') cancelServerSearch(1);
    });
    // Safari shows a page it kept whole at its top where the page sets its own place (scrollRestoration manual),
    // and can put it there once more a frame later: put back where it was left, and held there 0.3 s or until a
    // scroll, a tap or a key. Another browser leaves it in its place, and nothing moves
    let keptWholeY = 0;
    window.addEventListener('pagehide', e => { keptWholeY = e.persisted ? window.scrollY : 0; });
    window.addEventListener('pageshow', e => {
      if (!e.persisted || !(keptWholeY > 0) || window.scrollY !== 0 || history.scrollRestoration !== 'manual') return;
      const until = performance.now() + 300, evs = ['wheel', 'touchstart', 'pointerdown', 'keydown'];
      let stop = false;
      const halt = () => { stop = true; };
      evs.forEach(ev => window.addEventListener(ev, halt, { capture: true, passive: true }));
      const hold = () => {
        if (!stop && window.scrollY === 0) window.scrollTo({ top: keptWholeY, behavior: 'instant' });
        if (!stop && performance.now() < until) requestAnimationFrame(hold);
        else evs.forEach(ev => window.removeEventListener(ev, halt, true));
      };
      hold();
    });

    // Safari, in a window as narrow as a phone: a frame after the page was put on a line far down it stands at
    // its top again, and every later scroll ends there too, as long as the bar at the top is sticky. The bar is let
    // go for two frames while the page is placed. `was` is where it stood; another browser never comes here
    function placeUnstuck(was, place) {
      const bar = was > 0 && window.scrollY === 0 && document.querySelector('.topbar');
      if (!bar || bar.style.position) { place(); return; }
      bar.style.position = 'static';
      place();
      requestAnimationFrame(() => requestAnimationFrame(() => { bar.style.position = ''; }));
    }

    let currentSearchController = null;
    let currentOffset = 0;
    let isFetchingMore = false;
    let hasMoreResults = true;
    let loadMoreObserver = null;
    let searchGen = 0;
    let outsideMedia = new Set();

    function choiceOutsideMedia() {
      return !multiPick && currentFolders.length > 0 && currentFolders.every(f => outsideMedia.has(f));
    }

    function setEmptyStateForFolders(folders) {
      const empty = document.getElementById('empty-state');
      if (!empty) return;
      if (onlyExcludes(PARAMS.get('q') || '', PARAMS.get('exact') === 'on')) {
        empty.dataset.i18n = 'no_results_only_excluded';
        empty.textContent = t('no_results_only_excluded');
      } else if (folders.length && folders.every(f => outsideMedia.has(f))) {
        empty.dataset.i18n = 'no_results_outside_media';
        empty.textContent = t('no_results_outside_media', { n: folders.length });
      } else if (folders.length) {
        empty.dataset.i18n = 'no_results_chosen';
        empty.textContent = t('no_results_chosen');
        insideWordsHint(empty);
      } else {
        empty.dataset.i18n = 'no_results';
        empty.textContent = t('no_results');
        insideWordsHint(empty);
      }
    }
    // A search that finds nothing offers its words inside other words, `*word*`, one tap away.
    // 完全一致 goes off for it: under 完全一致 a star is itself. An exclusion, a reading term and a
    // quoted phrase stay as they are; a query with a star already gets no offer
    function insideWordsQuery(q) {
      const words = [];
      let current = '', quoted = false;
      for (const char of normalizeQuery(q, false)) {
        if ('"“”'.includes(char)) quoted = !quoted;
        if (char === ' ' && !quoted) { if (current) words.push(current); current = ''; }
        else current += char;
      }
      if (current) words.push(current);
      if (words.some(w => /[*＊]/u.test(w))) return '';
      let wrapped = 0;
      const out = words.map(w => {
        if ('-－'.includes(w[0]) || /[=＝"“”]/u.test(w)) return w;
        wrapped++;
        return `*${w}*`;
      });
      return wrapped ? out.join(' ') : '';
    }
    function insideWordsHint(empty) {
      const q = insideWordsQuery(PARAMS.get('q') || '');
      if (!q) return;
      const p = new URLSearchParams(location.search);
      p.set('q', q);
      p.delete('exact');
      // The message and the link are drawn here: a language switch's relabel would drop the link
      empty.dataset.i18n = '';
      empty.insertAdjacentHTML('beforeend', `<div class="empty-hint">${esc(t('no_results_inside'))}<span class="history-chip"><a href="/?${p.toString()}" draggable="false">${esc(q)}</a></span></div>`);
    }
    // The line playing moves down a still page, and the page moves only when the line leaves the
    // band from a fifth to two thirds of the view, putting it a third of the way down. Centring every
    // line lit each one below the middle and then slid it back up, sentence after sentence.
    // sc: the scroller, or the window. A caller with a scroll guard raises it only when this scrolls.
    function audioFollowNeeds(line, sc) {
      const box = sc ? sc.getBoundingClientRect() : null;
      const top = box ? box.top : 0;
      const bar = parseFloat(pageVar('--audio-bar-height')) || 0;
      const h = box ? box.height : window.innerHeight - (document.documentElement.classList.contains('audio-open') ? bar : 0);
      const r = line.getBoundingClientRect();
      if (r.height <= 0 || h <= 0) return null;
      if (r.top - top >= h * 0.2 && r.bottom - top <= h * 0.66) return null;
      return r.top - (top + h / 3);
    }
    // How the page follows the audio: gliding, but at once while a held key runs through the lines
    function audioScrollHow() {
      return (typeof pagePlayer !== 'undefined' && pagePlayer?.skimming) || matchMedia('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth';
    }
    function audioFollowScroll(line, sc, behavior) {
      const dy = audioFollowNeeds(line, sc);
      if (dy === null) return false;
      (sc || window).scrollBy({ top: dy, behavior });
      return true;
    }
    // The middle of the page the player bar leaves (player-ui.js: a search card playing)
    function audioCentreScroll(el, behavior) {
      const bar = document.documentElement.classList.contains('audio-open')
        ? parseFloat(pageVar('--audio-bar-height')) || 0 : 0;
      // Between the top bar (with any row docked in it) and the player's bar; the bar's height, as
      // it stands once stuck to the top: still at the page's start, it floats a gap lower
      const top = document.querySelector('.topbar')?.getBoundingClientRect().height || 0;
      const r = el.getBoundingClientRect();
      if (r.height <= 0) return;
      window.scrollBy({ top: (r.top + r.bottom) / 2 - (top + window.innerHeight - bar) / 2, behavior });
    }

    // A waiting line or spinner put in `box`: it takes no room and shows only once the answer has taken 0.4 s, so a
    // quick one draws its text in one step, as Search's results do
    function waitHtml(box, html) {
      // A box already waiting goes on as it is: a second wait would take the shown line away again
      if (box.firstElementChild?.matches('[data-wait]')) return;
      box.innerHTML = `<div data-wait hidden>${html}</div>`;
      const wait = box.firstElementChild;
      setTimeout(() => { wait.hidden = false; }, 400);
    }
    function busyLine(pad) {
      return `<div class="status-line" style="padding:${pad};">${esc(t('search_busy'))}</div>`;
    }
    // What a search could not use, said where its results go: a reading on a word with a * inside
    // (`学*生＝がくせい`), a * in the reading (`生＝せい*`), or a word of * alone (`*＝せい`).
    // Every search box reads its answer through this, so none is left silent
    function readingStarNote(data) {
      const sep = LANG === 'ja' ? '・' : ', ';
      const list = key => (Array.isArray(data?.[key]) ? data[key] : []);
      return ['reading_star_inside', 'reading_star_reading', 'reading_star_alone'].map(key => [key, list(key)])
        .filter(([, words]) => words.length).map(([key, words]) => t(key, { word: words.join(sep) })).join(LANG === 'ja' ? '' : ' ');
    }
    async function busyAnswer(res) {
      if (!res || res.status !== 503) return false;
      try { return !!(await res.clone().json()).busy; } catch (e) { return false; }
    }
    // An answer's data, never an error's body read as data: a 500 drew an empty Media list and no
    // folders. An error throws, with `busy` set when an index run holds the database
    async function okJson(res) {
      if (res.ok) return res.json();
      const err = new Error('HTTP ' + res.status);
      err.busy = await busyAnswer(res);
      throw err;
    }

    let epSentinelObserver = new IntersectionObserver((entries) => {
        entries.forEach(entry => {
            if (entry.isIntersecting) {
                const sentinel = entry.target;
                const fileEnc = sentinel.dataset.file;
                const offset = parseInt(sentinel.dataset.offset, 10);
                epSentinelObserver.unobserve(sentinel);
                setTimeout(() => {
                    loadMoreEpisodeSentinel(sentinel, fileEnc, offset);
                }, 100);
            }
        });
    }, { rootMargin: '500px 0px 500px 0px' });
    const epUpObserver = new IntersectionObserver(entries => {
      entries.forEach(entry => { if (entry.isIntersecting) loadEarlierLines(entry.target); });
    }, { rootMargin: '400px 0px 400px 0px' });

    function setTitle(part) {
      document.title = part ? `${part} | ${t('app')}` : t('app');
    }

    // A Delete that asks: the confirming Delete takes the place of the one pressed. When the row
    // grows (Cancel added) and wraps, its other buttons hide while it asks.
    function askRect(btn) {
      if (!btn || !btn.getBoundingClientRect) return null;
      const r = btn.getBoundingClientRect();
      return { right: r.right, top: r.top };
    }
    function keepAskInPlace(row, from) {
      const yes = row && row.querySelector('.btn.primary');
      if (!yes || !from) return;
      const r = yes.getBoundingClientRect();
      if (Math.abs(r.right - from.right) > 2 || Math.abs(r.top - from.top) > 2) row.classList.add('asking-tight');
    }

    // Scrolls item fully into view inside strip only, never moving the page; with it, as much of the
    // items beside it as fits, the one on the side it sits nearer first: a tab picked at an edge
    // shows the one past it
    function scrollStripTo(strip, item) {
      if (!strip || !item || strip.scrollWidth <= strip.clientWidth) return;
      const sr = strip.getBoundingClientRect();
      const ir = item.getBoundingClientRect();
      if (ir.width <= 0 || sr.width <= 0) return;
      const pad = 8;
      const max = Math.max(0, strip.scrollWidth - strip.clientWidth);
      const at = r => r.left - sr.left + strip.scrollLeft;
      let lo = at(ir), hi = lo + ir.width;
      const nearRight = ir.left + ir.width / 2 > sr.left + sr.width / 2;
      const sides = nearRight ? [item.nextElementSibling, item.previousElementSibling]
                              : [item.previousElementSibling, item.nextElementSibling];
      for (const n of sides) {
        const nr = n && n.getBoundingClientRect();
        if (!nr || nr.width <= 0) continue;
        const nlo = Math.min(lo, at(nr)), nhi = Math.max(hi, at(nr) + nr.width);
        if (nhi - nlo + 2 * pad <= sr.width) { lo = nlo; hi = nhi; }
      }
      let left = strip.scrollLeft;
      if (lo - pad < left) left = lo - pad;
      else if (hi + pad > left + sr.width) left = hi + pad - sr.width;
      strip.scrollLeft = Math.max(0, Math.min(max, left));
    }

    function bindTabStripKeys(strip, onPick) {
      if (!strip || strip.dataset.stripKeys) return;
      strip.dataset.stripKeys = '1';
      strip.addEventListener('keydown', e => {
        const tabs = [...strip.querySelectorAll('[role="tab"]:not([disabled])')];
        const i = tabs.indexOf(document.activeElement);
        if (i < 0 || tabs.length < 2) return;
        let next = -1;
        if (e.key === 'ArrowRight') next = (i + 1) % tabs.length;
        else if (e.key === 'ArrowLeft') next = (i - 1 + tabs.length) % tabs.length;
        else if (e.key === 'Home') next = 0;
        else if (e.key === 'End') next = tabs.length - 1;
        if (next < 0) return;
        e.preventDefault();
        const key = tabs[next].dataset.tabKey;
        if (key) onPick(key, true);
      });
    }


    // The browser's Back, a phone's back gesture too, closes what is open on top of the page first,
    // the topmost first, and leaves Reading mode before it leaves the page, on every screen. Each
    // thing that opens adds a history entry of its own, its guard; Back off a guard closes its
    // thing. A thing closed any other way leaves its guard behind, dead: the entry is never taken
    // back, since a page may be leaving at that moment, and Back steps over a dead guard, so no
    // press is lost on one. Each entry carries the time it was made (aobanaSeq), which tells Back
    // from Forward. A window that cannot be closed (the first-run setup, an update under way) gets
    // no guard.
    const shownById = id => { const el = document.getElementById(id); return !!(el && !el.hidden); };
    function closableModal() {
      return [...document.querySelectorAll('.modal-overlay.open')].find(m =>
        !(m.id === 'welcome-modal' && typeof setupMode === 'function' && setupMode())
        && !(m.id === 'update-modal' && document.querySelector('#update-modal [onclick="closeUpdate()"]')?.hidden !== false));
    }
    function closeMenus() {
      document.querySelectorAll('.dd.open').forEach(d => {
        d.classList.remove('open');
        d.querySelector('.dd-btn')?.setAttribute('aria-expanded', 'false');
      });
      if (typeof setMenu === 'function') setMenu(false);
    }
    const BACK_LAYERS = [
      ['reader', () => typeof isReadingModeOpen === 'function' && isReadingModeOpen(), () => rmCloseFromBack()],
      ['rm-toc', () => shownById('rm-toc-drawer'), () => rmToggleToc(false)],
      ['rm-settings', () => shownById('rm-settings-panel'), () => rmToggleSettings(false)],
      ['rm-notes', () => shownById('rm-notes-panel'), () => rmToggleNotes(false)],
      ['rm-search', () => shownById('rm-search-panel'), () => rmToggleSearch(false)],
      ['rm-bm', () => shownById('rm-bm-menu'), () => { document.getElementById('rm-bm-menu').hidden = true; rmFocusStage(); }],
      // The audio's full-screen view (player-ui.js), over the page and Reading mode
      ['audio-full', () => document.documentElement.classList.contains('audio-fullscreen'), () => typeof audioLeaveFullscreen === 'function' && audioLeaveFullscreen()],
      ['modal', () => !!closableModal(), () => document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }))],
      // ★'s box (cards.js openFavBox)
      ['fav-box', () => typeof favBox !== 'undefined' && !!favBox, () => closeFavBox()],
      ['sheet', () => document.documentElement.classList.contains('sheet-open'), () => closeTitleSheet()],
      ['guide-toc', () => !!document.querySelector('.guide-toc-list:not([hidden])'), () => closeGuideToc()],
      ['menu', () => !!document.querySelector('.dd.open, .topbar.open'), closeMenus],
    ];
    const historyPush = history.pushState.bind(history);
    const historyReplace = history.replaceState.bind(history);
    const stateOf = s => (s && typeof s === 'object') ? s : {};
    let backLastSeq = 0;
    function backSeq() { backLastSeq = Math.max(Date.now(), backLastSeq + 1); return backLastSeq; }
    function backGuard(s) { return (s && s.aobanaGuard && s.aobanaGuard === s.aobanaSeq && s.aobanaLayer) || ''; }
    function backLayer(name) { return BACK_LAYERS.find(l => l[0] === name); }
    function backLayerOpen(name) { const l = backLayer(name); try { return !!(l && l[1]()); } catch (e) { return false; } }
    function backDead(s) { const name = backGuard(s); return !!name && !backLayerOpen(name); }
    // Entries other code makes get their time; a replaced entry keeps its time and its guard.
    history.pushState = function (state, title, url) {
      historyPush({ ...stateOf(state), aobanaSeq: backSeq() }, title, url);
      backAt = history.state;
    };
    history.replaceState = function (state, title, url) {
      const cur = stateOf(history.state);
      const keep = { aobanaSeq: cur.aobanaSeq || backSeq() };
      if (backGuard(cur)) { keep.aobanaGuard = cur.aobanaGuard; keep.aobanaLayer = cur.aobanaLayer; }
      historyReplace({ ...stateOf(state), ...keep }, title, url);
      backAt = history.state;
    };
    if (!stateOf(history.state).aobanaSeq) historyReplace({ ...stateOf(history.state), aobanaSeq: backSeq() }, '');
    let backAt = history.state;
    let backFlow = '';
    let backFlowTimer = 0;
    function backStepOver(dir) {
      backFlow = dir;
      clearTimeout(backFlowTimer);
      backFlowTimer = setTimeout(() => { backFlow = ''; }, 1000);
      history[dir]();
    }
    // Forward onto the entry of a reader left with Back opens it again, at the place it was left (reader_core.js rmCloseFromBack)
    function backReopenReader(now) {
      if (!now || backGuard(now) !== 'reader' || backLayerOpen('reader') || typeof openReadingMode !== 'function') return false;
      const snap = typeof rmReadRestore === 'function' && rmReadRestore(now.aobanaSeq);
      if (!snap || !snap.media || !snap.folder) return false;
      backOpen.add('reader');
      if (typeof rmState !== 'undefined') rmState.guardSeq = now.aobanaSeq;
      openReadingMode({ ...snap, fromRestore: true });
      return true;
    }
    // Registered before every other popstate listener (core.js loads first), so a press that only
    // closes something reaches none of them.
    window.addEventListener('popstate', e => {
      const was = backAt, now = e.state;
      backAt = now;
      if (backFlow) {
        const dir = backFlow;
        backFlow = '';
        clearTimeout(backFlowTimer);
        if (dir === 'forward' && backReopenReader(now)) { e.stopImmediatePropagation(); return; }
        if (backDead(now)) { e.stopImmediatePropagation(); backStepOver(dir); }
        return;
      }
      const forward = !!(was && now && was.aobanaSeq && now.aobanaSeq && now.aobanaSeq > was.aobanaSeq);
      if (forward) {
        if (backReopenReader(now)) { e.stopImmediatePropagation(); return; }
        if (backDead(now)) { e.stopImmediatePropagation(); backStepOver('forward'); }
        return;
      }
      const name = backGuard(was);
      if (name) {
        e.stopImmediatePropagation();
        // A window that opened before the book, as what's new does at a start, stands over it: Back closes
        // the window, and the book gets its entry again
        if (name === 'reader' && backLayerOpen('reader') && backLayerOpen('modal')) {
          backLayer('modal')[2]();
          backOpen.delete('reader');
          backSync();
          return;
        }
        if (backLayerOpen(name)) { backOpen.delete(name); backLayer(name)[2](); }
        // A dead guard showed what the entry under it shows, so Back goes on from that entry.
        else history.back();
        return;
      }
      if (backDead(now)) { e.stopImmediatePropagation(); backStepOver('back'); }
    });
    window.addEventListener('pageshow', e => { if (e.persisted) backAt = history.state; });
    const backOpen = new Set();
    function backSync() {
      for (const [name] of BACK_LAYERS) {
        const open = backLayerOpen(name);
        if (open && !backOpen.has(name)) {
          backOpen.add(name);
          // Its guard may be here already: a reload in Reading mode, or Forward onto it.
          if (backGuard(history.state) === name) {
            if (name === 'reader' && typeof rmState !== 'undefined') rmState.guardSeq = history.state.aobanaSeq;
            continue;
          }
          const seq = backSeq();
          try { historyPush({ ...stateOf(history.state), aobanaSeq: seq, aobanaGuard: seq, aobanaLayer: name }, ''); } catch (e) {}
          backAt = history.state;
          if (name === 'reader' && typeof rmState !== 'undefined') rmState.guardSeq = seq;
        } else if (!open) backOpen.delete(name);
      }
    }
    // A class put back as it was opens and closes nothing: each scroll writes several a frame (a tooltip put away
    // that is not shown, the pinned row's pieces measured), and backSync looks through the whole page
    const backWatch = new MutationObserver(records => {
      const seen = { class: new Set(), hidden: new Set() };
      const changed = r => {
        if (r.type !== 'attributes') return true;
        if (seen[r.attributeName].has(r.target)) return false;
        seen[r.attributeName].add(r.target);
        return r.target.getAttribute(r.attributeName) !== r.oldValue;
      };
      if (records.some(changed)) backSync();
    });
    backWatch.observe(document.documentElement, { attributes: true, attributeOldValue: true, subtree: true, attributeFilter: ['class', 'hidden'] });
    // ★'s box comes and goes as nodes of the body, with no class changing
    const backWatchBody = () => backWatch.observe(document.body, { childList: true });
    if (document.body) backWatchBody(); else document.addEventListener('DOMContentLoaded', backWatchBody);
