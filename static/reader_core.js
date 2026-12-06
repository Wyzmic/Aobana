    function rmRenderChunked(container, items, renderItem, onDone) {
      const gen = ++rmState.chunkGen;
      container.innerHTML = '';
      let idx = 0;
      const step = () => {
        if (gen !== rmState.chunkGen) return;
        const t0 = performance.now();
        const frag = document.createDocumentFragment();
        const tmp = document.createElement('div');
        while (idx < items.length) {
          tmp.innerHTML = renderItem(items[idx], idx);
          while (tmp.firstChild) frag.appendChild(tmp.firstChild);
          idx++;
          if (idx % 16 === 0 && performance.now() - t0 >= 8) break;
        }
        container.appendChild(frag);
        if (idx < items.length) {
          requestAnimationFrame(step);
        } else if (onDone) {
          onDone();
        }
      };
      requestAnimationFrame(step);
    }

    function rmGetRtlDist(el) {
      return Math.max(0, Math.abs(el.scrollLeft));
    }
    function rmSetRtlDist(el, dist, smooth = false) {
      const maxD = Math.max(0, el.scrollWidth - el.clientWidth);
      const clamped = Math.max(0, Math.min(maxD, dist));
      el.scrollTo({ left: -clamped, behavior: smooth ? 'smooth' : 'instant' });
    }

    // A manga volume with no page image shows its pages as text cards, with the text settings
    // subtitles have.
    const RM_PART_CLIENT = Math.random().toString(36).slice(2) + Date.now().toString(36);
    function rmMangaTextOnly(part) {
      const pages = (part && part.pages) || [];
      return pages.length > 0 && pages.every(pg => !pg.image_url);
    }

    // Manga with no page images (read from the index, or its images missing) shows its text on
    // cards, always as a scroll, in vertical writing unless the text direction is set to horizontal.
    function rmMangaIsText(part) {
      return !!(part && (part.source === 'db' || rmMangaTextOnly(part)));
    }
    function rmMangaIsStrip(p, part) {
      return p.manga_layout === 'strip' || rmMangaIsText(part);
    }
    function rmMangaTextVertical(p) {
      return p.writing_mode !== 'horizontal';
    }

    // Text with no typesetting of its own (subtitles, manga text, .txt and .md, a book read from the
    // index) is set by the Japanese rules for vertical text (W3C jlreq 3.2.3) when Japanese is beside
    // it: one or two half-width digits, and one or two ! or ?, sit side by side in one character's
    // space (縦中横); longer numbers and abbreviations in capitals and digits up to six long (NHK, C78)
    // stand upright one character at a time. A run with a small letter (a word), or touching
    // .,:/-+%'"_&@#, a full-width digit, or a Latin word or a comma one space away (the last number
    // of "Tr.3, 6, 8"), stays sideways: words, URLs and
    // code read as in books. A book read from its file keeps its own markup. Only spans are added,
    // never characters, so places, notes, copying and Yomitan read the same text.
    const RM_TCY_JA = /[　-〿぀-ヿ㐀-䶿一-鿿豈-﫿！-｠‥…]/;
    const RM_TCY_RUN = /[0-9A-Za-z]+|[!?]+/g;
    const RM_TCY_SKIP = 'rt, rp, code, pre, kbd, samp, script, style, svg, math, .tcy, .rm-tcy, .rm-up, .rm-sub-ts';
    function rmAutoTcyWanted(part) {
      return !!part && !(part.media === 'epub' && part.source === 'file');
    }
    // 'rm-tcy' (side by side), 'rm-up' (upright one by one) or '' (sideways) for one run
    function rmTcyKind(run, s, i) {
      const prev = s[i - 1], next = s[i + run.length];
      if (run[0] === '!' || run[0] === '?') {
        if (run.length > 2 || (prev && /[0-9A-Za-z'"_]/.test(prev)) || (next && /[0-9A-Za-z'"_]/.test(next))) return '';
        return RM_TCY_JA.test(prev || '') || RM_TCY_JA.test(next || '') ? 'rm-tcy' : '';
      }
      if (/[a-z]/.test(run)) return '';
      const digits = /^[0-9]+$/.test(run);
      if (!digits && run.length > 6) return '';
      // and the characters only code and web addresses put beside a number: = ; < > { } ^ | ~ $ \
      const near = /[.,:\/\-+%'"_&@#０-９=;<>{}^|~$\\]/;
      if ((prev && near.test(prev)) || (next && near.test(next))) return '';
      const word = /[0-9A-Za-z,]/;
      if ((prev === ' ' && word.test(s[i - 2] || '')) || (next === ' ' && word.test(s[i + run.length + 1] || ''))) return '';
      const before = prev === ' ' ? s[i - 2] : prev, after = next === ' ' ? s[i + run.length + 1] : next;
      if (!RM_TCY_JA.test(before || '') && !RM_TCY_JA.test(after || '')) return '';
      return digits && run.length <= 2 ? 'rm-tcy' : 'rm-up';
    }
    // Up to two characters of the text before (back) or after a text node in the same line or
    // paragraph, furigana left out: a number in a ruby base is judged by the text around the ruby.
    function rmTcyContext(node, back) {
      const block = node.parentElement && node.parentElement.closest('.rm-sub-text, p, li, td, th, dd, dt, h1, h2, h3, h4, h5, h6, blockquote, div');
      if (!block) return '';
      const w = document.createTreeWalker(block, NodeFilter.SHOW_TEXT, {
        acceptNode: n => (n.parentElement.closest('rt, rp, .rm-sub-ts') ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT),
      });
      w.currentNode = node;
      let s = '';
      while (s.length < 2) {
        const n = back ? w.previousNode() : w.nextNode();
        if (!n) break;
        s = back ? n.nodeValue + s : s + n.nodeValue;
      }
      return back ? s.slice(-2) : s.slice(0, 2);
    }
    function rmAutoTcy(root) {
      if (!root) return;
      const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, {
        acceptNode(n) {
          if (!/[0-9A-Z!?]/.test(n.nodeValue)) return NodeFilter.FILTER_REJECT;
          const el = n.parentElement;
          return el && !el.closest(RM_TCY_SKIP) ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_REJECT;
        },
      });
      const nodes = [];
      while (walker.nextNode()) nodes.push(walker.currentNode);
      for (const node of nodes) {
        const s = node.nodeValue;
        const hits = [];
        RM_TCY_RUN.lastIndex = 0;
        let m, pre = null, post = '';
        while ((m = RM_TCY_RUN.exec(s))) {
          let kind;
          if (m.index < 2 || m.index + m[0].length > s.length - 2) {
            if (pre === null) { pre = rmTcyContext(node, true); post = rmTcyContext(node, false); }
            kind = rmTcyKind(m[0], pre + s + post, m.index + pre.length);
          } else {
            kind = rmTcyKind(m[0], s, m.index);
          }
          if (kind) hits.push([m.index, m[0].length, kind]);
        }
        if (!hits.length) continue;
        const frag = document.createDocumentFragment();
        let at = 0;
        for (const [i, len, kind] of hits) {
          if (i > at) frag.append(s.slice(at, i));
          const span = document.createElement('span');
          span.className = kind;
          span.textContent = s.slice(i, i + len);
          frag.append(span);
          at = i + len;
        }
        if (at < s.length) frag.append(s.slice(at));
        node.replaceWith(frag);
      }
    }

    // Full-width spaces at the start of a paragraph, or of a line after a line break, are the
    // book's indent. A book read from its file and Custom draw them from an empty span's
    // attribute (app.css .rm-indent), which a selection, a copy and Yomitan pass over. Drawn as
    // the same spaces, the line keeps its justification and the bracket after them its width.
    // The file and the index keep the spaces, and places and notes never count them, so nothing
    // moves. A space inside a line stays text.
    const RM_INDENT_LEAD = /^([ \t\n\r\f]*)(\u3000+)/;
    const RM_INDENT_SKIP = 'rt, rp, pre, code, kbd, samp, textarea, script, style, svg, math, [data-rm-ui]';
    const RM_INDENT_BLOCKS = new Set(['address', 'article', 'aside', 'blockquote', 'body', 'caption', 'center',
      'dd', 'details', 'dialog', 'div', 'dl', 'dt', 'fieldset', 'figcaption', 'figure', 'footer', 'form',
      'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'header', 'hgroup', 'hr', 'legend', 'li', 'main', 'nav', 'ol', 'p',
      'pre', 'section', 'summary', 'table', 'tbody', 'td', 'tfoot', 'th', 'thead', 'tr', 'ul']);
    const RM_INDENT_DRAWN = new Set(['img', 'image', 'svg', 'video', 'audio', 'canvas', 'iframe', 'object', 'embed',
      'input', 'select', 'textarea', 'button', 'math']);
    // 'start' for a line break or a block, 'drawn' for text or an image, '' when it draws nothing
    function rmIndentScanBack(n) {
      if (n.nodeType === 3) return /[^ \t\n\r\f]/.test(n.nodeValue) ? 'drawn' : '';
      if (n.nodeType !== 1) return '';
      const tag = n.localName;
      if (tag === 'br' || RM_INDENT_BLOCKS.has(tag)) return 'start';
      if (tag === 'rt' || tag === 'rp') return '';
      if (RM_INDENT_DRAWN.has(tag)) return 'drawn';
      for (let c = n.lastChild; c; c = c.previousSibling) {
        const seen = rmIndentScanBack(c);
        if (seen) return seen;
      }
      return '';
    }
    function rmIndentAtLineStart(node, root) {
      for (let n = node; ;) {
        for (let prev = n.previousSibling; prev; prev = prev.previousSibling) {
          const seen = rmIndentScanBack(prev);
          if (seen) return seen === 'start';
        }
        const up = n.parentNode;
        if (!up || up === root || up.nodeType !== 1 || RM_INDENT_BLOCKS.has(up.localName)) return true;
        n = up;
      }
    }
    function rmIndentSpaces(root) {
      if (!root) return;
      const doc = root.ownerDocument;
      const walker = doc.createTreeWalker(root, NodeFilter.SHOW_TEXT, {
        acceptNode(n) {
          if (!RM_INDENT_LEAD.test(n.nodeValue)) return NodeFilter.FILTER_REJECT;
          const el = n.parentElement;
          return el && !el.closest(RM_INDENT_SKIP) ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_REJECT;
        },
      });
      const nodes = [];
      while (walker.nextNode()) nodes.push(walker.currentNode);
      for (const node of nodes) {
        if (!rmIndentAtLineStart(node, root)) continue;
        const m = RM_INDENT_LEAD.exec(node.nodeValue);
        const span = doc.createElement('span');
        span.className = 'rm-indent';
        span.setAttribute('aria-hidden', 'true');
        span.setAttribute('data-rm-sp', m[2]);
        const frag = doc.createDocumentFragment();
        if (m[1]) frag.append(m[1]);
        frag.append(span);
        const rest = node.nodeValue.slice(m[0].length);
        if (rest) frag.append(rest);
        node.replaceWith(frag);
      }
    }

    function rmResolveDirAndLayout() {
      const p = rmGetPrefs();
      const partWm = (rmState.part && rmState.part.writing_mode) || 'horizontal';
      rmState.dir = (p.writing_mode === 'vertical' || p.writing_mode === 'horizontal') ? p.writing_mode : partWm;
      // The layout is one choice, the text direction another: changing one never changes the other.
      rmState.layout = p.layout === 'continuous' ? 'continuous' : 'paginated';
    }

    let rmFallbackTimer = null;
    let rmFallbackFadeTimer = null;
    function rmHideFallbackBanner() {
      clearTimeout(rmFallbackTimer);
      clearTimeout(rmFallbackFadeTimer);
      const banner = document.getElementById('rm-fallback-banner');
      if (!banner) return;
      banner.classList.remove('rm-fading');
      banner.hidden = true;
    }
    function rmShowFallbackBanner(text) {
      clearTimeout(rmFallbackTimer);
      clearTimeout(rmFallbackFadeTimer);
      const banner = document.getElementById('rm-fallback-banner');
      if (!banner) return;
      if (!text) {
        banner.classList.remove('rm-fading');
        banner.hidden = true;
        banner.innerHTML = '';
        return;
      }
      banner.classList.remove('rm-fading');
      banner.innerHTML = `<strong>!</strong><span>${esc(text)}</span>`;
      banner.hidden = false;
      rmFallbackTimer = setTimeout(() => {
        banner.classList.add('rm-fading');
        rmFallbackFadeTimer = setTimeout(() => {
          banner.hidden = true;
          banner.classList.remove('rm-fading');
        }, 460);
      }, 4500);
    }

    function rmFallbackText(reason) {
      const key = 'rm_fallback_' + String(reason || 'other').split(':')[0];
      return I18N[LANG][key] ? t(key) : t('rm_fallback_other');
    }

    let rmBarHidden = false;
    let rmBarShownBy = 'init';
    let rmBarHoverTimer = null;
    let rmBarLastPos = 0;
    let rmBarIgnoreScrollUntil = 0;

    function rmHasOpenOverlay() {
      const ids = ['rm-settings-panel', 'rm-toc-drawer', 'rm-bm-menu', 'rm-notes-panel'];
      for (const id of ids) {
        const el = document.getElementById(id);
        if (el && !el.hidden) return true;
      }
      return !!rmFontPopupState;
    }

    function rmIsScrollableBarMode() {
      if (rmState.media === 'manga') {
        const p = rmGetPrefs();
        return rmMangaIsStrip(p, rmState.part);
      }
      return rmState.layout !== 'paginated';
    }

    function rmReadTopbarScrollPos() {
      if (rmState.media === 'manga') {
        const ms = document.getElementById('rm-manga-stage');
        if (!ms) return 0;
        return ms.classList.contains('rm-manga-vtext') ? rmGetRtlDist(ms) : Math.max(0, ms.scrollTop);
      }
      const sc = rmScrollerEl();
      if (!sc) return 0;
      return rmState.dir === 'vertical' ? rmGetRtlDist(sc) : Math.max(0, sc.scrollTop);
    }

    function rmSyncBarHeight() {
      const dlg = document.getElementById('reading-mode');
      const bar = document.getElementById('rm-topbar');
      if (!dlg || !bar) return;
      const h = bar.offsetHeight;
      if (h > 20) dlg.style.setProperty('--rm-bar-h', h + 'px');
    }

    function rmCanHoverTopbar() {
      return !(window.matchMedia && window.matchMedia('(hover: none)').matches);
    }

    function rmBarAutoHideActive(p = rmGetPrefs()) {
      return !!((p.auto_hide_bar && rmCanHoverTopbar()) || (p.hide_bar_scroll && rmIsScrollableBarMode()));
    }

    function rmSyncAutoHideClasses(p = rmGetPrefs()) {
      const dlg = document.getElementById('reading-mode');
      if (!dlg) return false;
      const hoverOn = !!(p.auto_hide_bar && rmCanHoverTopbar());
      const scrollable = rmIsScrollableBarMode();
      const scrollOn = !!(p.hide_bar_scroll && scrollable);
      const active = hoverOn || scrollOn;
      dlg.classList.toggle('rm-autohide', active);
      dlg.classList.toggle('rm-autohide-pad', scrollOn && !hoverOn);
      rmSyncBarHeight();
      if (!active) rmSetTopbarHidden(false, 'off');
      return active;
    }

    function rmSetTopbarHidden(hidden, reason = '') {
      clearTimeout(rmBarHoverTimer);
      rmBarHoverTimer = null;
      const dlg = document.getElementById('reading-mode');
      if (!dlg) return;
      const wantHidden = !!hidden && rmBarAutoHideActive() && !rmHasOpenOverlay();
      rmBarHidden = wantHidden;
      if (!wantHidden && reason) rmBarShownBy = reason;
      dlg.classList.toggle('rm-bar-hidden', wantHidden);
    }

    function rmResetTopbarForMode() {
      rmBarIgnoreScrollUntil = Date.now() + 200;
      const p = rmGetPrefs();
      if (!rmSyncAutoHideClasses(p)) return;
      if (rmHasOpenOverlay()) {
        rmSetTopbarHidden(false, 'overlay');
        return;
      }
      if (p.auto_hide_bar && rmCanHoverTopbar()) {
        if (rmIsScrollableBarMode()) rmBarLastPos = rmReadTopbarScrollPos();
        rmSetTopbarHidden(true);
        return;
      }
      const pos = rmReadTopbarScrollPos();
      rmBarLastPos = pos;
      rmSetTopbarHidden(pos > 24, 'scroll');
    }

    function rmOnBarScroll() {
      const p = rmGetPrefs();
      if (!isReadingModeOpen() || !p.hide_bar_scroll || rmHasOpenOverlay()) return;
      if (!rmIsScrollableBarMode()) return;
      const pos = rmReadTopbarScrollPos();
      if (Date.now() < rmBarIgnoreScrollUntil) {
        rmBarLastPos = pos;
        return;
      }
      if (pos <= 12) {
        rmSetTopbarHidden(false, 'scroll');
        rmBarLastPos = pos;
        return;
      }
      const delta = pos - rmBarLastPos;
      if (delta > 8) {
        rmSetTopbarHidden(true);
        rmBarLastPos = pos;
      } else if (delta < -8) {
        rmSetTopbarHidden(false, 'scroll');
        rmBarLastPos = pos;
      }
    }

    function rmOnDialogMouseMove(e) {
      const p = rmGetPrefs();
      if (!isReadingModeOpen() || !p.auto_hide_bar || !rmCanHoverTopbar() || rmHasOpenOverlay()) return;
      const bar = document.getElementById('rm-topbar');
      const barH = (bar && bar.offsetHeight) || 46;
      if (e.clientY <= barH + 4) {
        clearTimeout(rmBarHoverTimer);
        rmBarHoverTimer = null;
        if (rmBarHidden) rmSetTopbarHidden(false, 'hover');
      } else if (!rmBarHidden && (rmBarShownBy === 'hover' || !p.hide_bar_scroll) && e.clientY > barH + 24 && !e.target.closest('#rm-topbar, #rm-bm-menu')) {
        if (!rmBarHoverTimer) {
          rmBarHoverTimer = setTimeout(() => {
            rmBarHoverTimer = null;
            const cur = rmGetPrefs();
            if (isReadingModeOpen() && cur.auto_hide_bar && !rmHasOpenOverlay() && (rmBarShownBy === 'hover' || !cur.hide_bar_scroll)) {
              rmSetTopbarHidden(true);
            }
          }, 220);
        }
      }
    }

    function rmEnsureDialogShell() {
      const dlg = document.getElementById('reading-mode');
      if (!dlg || dlg.dataset.built) return dlg;
      dlg.dataset.built = '1';
      dlg.innerHTML = `
        <div class="rm-topbar" id="rm-topbar">
          <button type="button" class="btn rm-back-btn" id="rm-back-btn" onclick="closeReadingMode()" aria-label="${esc(t('rm_back'))}"><span aria-hidden="true">←</span><span class="rm-back-text"> ${esc(t('rm_back'))}</span></button>
          <button type="button" class="sq-btn" id="rm-toc-btn" onclick="rmToggleToc()" title="${esc(t('rm_toc'))}" aria-label="${esc(t('rm_toc'))}">${svgIcon('<path d="M4 6h16M4 12h16M4 18h10"/>')}</button>
          <div class="rm-topbar-title">
            <span class="rm-work-title" id="rm-work-title"></span>
            <span class="rm-part-title" id="rm-title"></span>
          </div>
          <div class="rm-bar-actions">
            <span class="rm-extra-actions" id="rm-extra-actions"></span>
            <button type="button" class="sq-btn" id="rm-search-btn" onclick="rmToggleSearch()" title="${esc(t('rm_search'))}" aria-label="${esc(t('rm_search'))}">${svgIcon('<circle cx="11" cy="11" r="6.5"/><path d="M16 16l4.5 4.5"/>')}</button>
            <button type="button" class="sq-btn" id="rm-notes-btn" onpointerdown="if(typeof rmCaptureNotesSelection==='function')rmCaptureNotesSelection()" onclick="if(typeof rmToggleNotes==='function')rmToggleNotes()" title="${esc(t('rm_notes'))}" aria-label="${esc(t('rm_notes'))}">${svgIcon('<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="8" y1="13" x2="16" y2="13"/><line x1="8" y1="17" x2="13" y2="17"/>')}</button>
            <button type="button" class="sq-btn" id="rm-bm-btn" onclick="rmOnBookmarkClick()" title="${esc(t('rm_bookmark_set'))}" aria-label="${esc(t('rm_bookmark_set'))}">${svgIcon('<path d="M6 3h12a1 1 0 0 1 1 1v17l-7-4-7 4V4a1 1 0 0 1 1-1z"/>')}</button>
            <button type="button" class="sq-btn" id="rm-settings-btn" onclick="rmToggleSettings()" title="${esc(t('rm_settings'))}" aria-label="${esc(t('rm_settings'))}">${svgIcon('<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9c.26.6.85 1 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/>')}</button>
          </div>
        </div>
        <div class="rm-bm-menu" id="rm-bm-menu" hidden></div>
        <div class="rm-main" id="rm-main">
          <div class="rm-fallback-banner" id="rm-fallback-banner" hidden onclick="rmHideFallbackBanner()"></div>
          <div class="rm-stage" id="rm-stage" tabindex="-1"></div>
          <div class="rm-edge-hint rm-edge-left" id="rm-edge-left" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.8" stroke-linecap="round" stroke-linejoin="round"><path d="M15 4l-8 8 8 8"/></svg></div>
          <div class="rm-edge-hint rm-edge-right" id="rm-edge-right" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.8" stroke-linecap="round" stroke-linejoin="round"><path d="M9 4l8 8-8 8"/></svg></div>
          <div class="rm-bound-hint rm-bound-left" id="rm-bound-left" aria-hidden="true"></div>
          <div class="rm-bound-hint rm-bound-right" id="rm-bound-right" aria-hidden="true"></div>
          <div class="rm-bound-hint rm-bound-top" id="rm-bound-top" aria-hidden="true"></div>
          <div class="rm-bound-hint rm-bound-bottom" id="rm-bound-bottom" aria-hidden="true"></div>
        </div>
        <div class="rm-footer" id="rm-footer" onclick="rmToggleFooterMin()">
          <span id="rm-foot-left"></span>
          <div class="rm-progress-track"><div class="rm-progress-fill" id="rm-progress-fill"></div></div>
          <span id="rm-foot-right"></span>
        </div>
        <div class="rm-drawer-backdrop" id="rm-toc-drawer" hidden onclick="if(event.target===this)rmToggleToc(false)">
          <div class="rm-drawer-panel">
            <div class="rm-drawer-head">
              <div class="rm-drawer-tabs" role="tablist">
                <button type="button" role="tab" class="rm-drawer-tab" data-toc-tab="toc" onclick="rmSetTocTab('toc')">${esc(t('rm_toc'))}</button>
                <button type="button" role="tab" class="rm-drawer-tab" data-toc-tab="bm" onclick="rmSetTocTab('bm')">${esc(t('rm_bookmarks'))}<span class="rm-drawer-tab-n" id="rm-toc-bm-n"></span></button>
              </div>
              <button type="button" class="sq-btn" onclick="rmToggleToc(false)" aria-label="${esc(t('close'))}">✕</button>
            </div>
            <div class="rm-drawer-list" id="rm-toc-list"></div>
          </div>
        </div>
        <div class="rm-settings-backdrop" id="rm-settings-panel" hidden onclick="if(event.target===this)rmToggleSettings(false)">
          <div class="rm-settings-card" id="rm-settings-card"></div>
        </div>
        <div class="rm-notes-backdrop" id="rm-notes-panel" hidden onclick="if(event.target===this && typeof rmToggleNotes==='function')rmToggleNotes(false)">
          <div class="rm-notes-card" id="rm-notes-card"></div>
        </div>
        <div class="rm-notes-backdrop rm-search-backdrop" id="rm-search-panel" hidden onclick="if(event.target===this)rmToggleSearch(false)">
          <div class="rm-notes-card rm-search-card" id="rm-search-card" role="dialog" aria-labelledby="rm-search-title"></div>
        </div>
        <div class="sr-only" id="rm-live" aria-live="polite" aria-atomic="true"></div>
        <style id="rm-epub-style"></style>`;

      dlg.addEventListener('click', e => {
        const bmMenu = document.getElementById('rm-bm-menu');
        const path = e.composedPath ? e.composedPath() : [];
        const insideBm = path.includes(bmMenu) || (e.target && e.target.closest && e.target.closest('#rm-bm-menu, #rm-bm-btn'));
        if (bmMenu && !bmMenu.hidden && !insideBm) {
          bmMenu.hidden = true;
          rmResetTopbarForMode();
        }
      });
      dlg.addEventListener('mousemove', rmOnDialogMouseMove, { passive: true });

      document.addEventListener('keydown', rmOnKeyDown);
      document.addEventListener('keyup', rmOnKeyUp);
      window.addEventListener('blur', rmStopGlide);
      window.addEventListener('resize', rmOnResize);
      window.addEventListener('pagehide', () => { if (isReadingModeOpen()) rmSaveProgressNow(true); });
      return dlg;
    }

    async function openReadingMode({ media, folder, file, page = 0, explicitStart = false, fromRestore = false, resume = false, target = null, toast = '', back = '', backSeq = 0 }) {
      if (!rmSupportsMedia(media)) return;
      // Opened from Media or Search, Reading mode stops what plays there, as leaving a page does: its
      // lines are no longer on the screen, and the reader's own ▶ plays the work's audio
      if (!isReadingModeOpen() && typeof pagePlayer !== 'undefined' && pagePlayer && pagePlayer.state !== 'closed') pagePlayer.navigation();
      const dlg = rmEnsureDialogShell();
      const openGen = (rmState.openGen = (rmState.openGen || 0) + 1);
      rmState.open = true;
      rmState.media = media;
      rmState.prefsKey = '';
      rmState.folder = folder;
      rmState.fallbackNoticed = false;
      rmState.textMissed = false;
      rmState.partMemory = new Map();
      const hSt = (history.state && typeof history.state === 'object') ? history.state : null;
      if (fromRestore && hSt && hSt.rmSession) {
        rmState.historySession = hSt.rmSession;
        rmState.historyDepth = typeof hSt.rmDepth === 'number' ? hSt.rmDepth : 0;
      } else {
        rmState.historySession = Date.now() + Math.floor(Math.random() * 1000);
        rmState.historyDepth = 0;
      }
      // Opened from a card's Open in Reading mode: Back returns to that card
      rmState.backTo = back || (fromRestore && hSt && hSt.rmBack) || '';
      rmState.backSeq = back ? backSeq : ((fromRestore && hSt && hSt.rmBackSeq) || 0);
      rmHideFallbackBanner();
      rmApplyPrefsToDom(false);
      dlg.hidden = false;
      document.documentElement.classList.add('rm-open');
      document.documentElement.classList.remove('rm-booting');
      document.body.classList.add('rm-open');
      try { sessionStorage.setItem('aobana_rm_open', '1'); } catch (e) {}
      if (typeof tellPlace === 'function') tellPlace();
      document.getElementById('rm-work-title').textContent = folder;
      document.getElementById('rm-title').textContent = t('loading');
      document.getElementById('rm-stage').innerHTML = `<div class="status-line" style="padding:3em;text-align:center;">${esc(t('loading'))}</div>`;

      try {
        const res = await fetch(`/api/reading/chapters?media=${encodeURIComponent(media)}&folder=${encodeURIComponent(folder)}`);
        if (!res.ok) throw new Error('chapters failed');
        const data = await res.json();
        await NAME_READY;
        if (openGen !== rmState.openGen || !isReadingModeOpen()) return;
        rmState.files = data.files || [];
        rmState.prefsKey = data.prefs_key || media;
        if (data.prefs) rmSetPrefsCache(rmState.prefsKey, data.prefs);
        rmApplyPrefsToDom(false);
        rmState.work = data.work || {};
        let targetFile = file || rmState.work.file || (rmState.files[0] && rmState.files[0].file) || '';
        let idx = rmState.files.findIndex(f => f.file === targetFile);
        // An audiobook's volume (Media's row) opens at its first chapter
        if (idx < 0) idx = rmState.files.findIndex(f => f.book && f.book === targetFile);
        // A chapter with nothing to read is no part: its volume's next chapter opens
        if (idx < 0 && media === 'audio') {
          const cut = targetFile.lastIndexOf(String.fromCharCode(92)), book = targetFile.slice(0, cut), no = Number(targetFile.slice(cut + 1));
          const later = f => f.book === book && Number(f.file.slice(f.file.lastIndexOf(String.fromCharCode(92)) + 1)) >= no;
          if (cut > 0) idx = rmState.files.findIndex(later);
          if (idx < 0 && cut > 0) idx = rmState.files.findIndex(f => f.book === book);
        }
        if (idx < 0) idx = 0;
        if (!rmState.files.length) {
          document.getElementById('rm-stage').innerHTML = `<div class="status-line" style="padding:3em;text-align:center;">${esc(t('rm_no_content'))}</div>`;
          return;
        }
        rmRenderToc();
        if (typeof rmLoadWorkNotes === 'function') rmLoadWorkNotes();
        // A place from the 保存 tab (a bookmark, a note) opens there, as the reader's own jumps do
        const placed = target && rmState.files[idx].file === target.file;
        // Only 続きから読む lights the saved place: a reload or Back reopens the reader unlit
        const resumed = resume && !placed && rmState.work && rmState.work.anchor_v && rmState.work.file === rmState.files[idx].file ? rmState.work : null;
        await rmLoadPart(idx, placed
          ? { targetAnchor: target.anchor_v ? target : null, targetRatio: target.scroll_ratio, targetPage: target.page || 1, targetText: target.text || '', targetNth: target.nth || 0 }
          : {
            restorePos: !explicitStart && (fromRestore || (rmState.work && rmState.work.file === rmState.files[idx].file)),
            targetPage: page || (rmState.work && rmState.work.file === rmState.files[idx].file ? (rmState.work.page || 1) : 1),
          });
        // A place whose part is gone (a re-index) opens where the work was left, and says so
        if (openGen === rmState.openGen) {
          if ((target && !placed) || rmState.textMissed) rmToast(t('rm_place_gone'));
          else if (toast) rmToast(toast);
          // A card's sentence is lit where it opened, as a jump from the reader's search is
          if (placed && target.text && !target.anchor_v && !rmState.textMissed && media !== 'manga') rmMarkLanded(target.text, target.nth || 0);
          // 保存's 移動 to a reading note: what the note holds lit (reader_ui.js rmMarkNote)
          else if (placed && target.anchor_v && target.lit === 'note' && media !== 'manga' && typeof rmMarkNote === 'function') rmMarkNote(target);
          // 続きから読む: the saved place lit (reader_ui.js rmMarkSavedPlace)
          else if (resumed && media !== 'manga' && rmState.layout !== 'paginated' && typeof rmMarkSavedPlace === 'function') rmMarkSavedPlace(resumed);
        }
        try {
          const base = (history.state && typeof history.state === 'object') ? history.state : {};
          history.replaceState({ ...base, rmSession: rmState.historySession, rmDepth: rmState.historyDepth || 0, rmPos: rmCapturePos(), rmBack: rmState.backTo, rmBackSeq: rmState.backSeq }, '');
        } catch (e) {}
        saveMediaState();
      } catch (e) {
        if (openGen !== rmState.openGen || !isReadingModeOpen() || isCancel(e)) return;
        document.getElementById('rm-stage').innerHTML = `<div class="error-text" style="padding:2em;text-align:center;">${esc(t('load_failed'))}</div>`;
      }
    }

    // Back, one entry at a time, until the entry made at `seq` or before it (core.js aobanaSeq, a
    // time, so it holds across pages): core.js steps over the dead guards on the way itself
    function rmBackTo(seq) {
      const step = () => {
        const s = (history.state && typeof history.state === 'object') ? history.state : {};
        if (s.aobanaSeq && s.aobanaSeq > seq) history.back();
        else {
          window.removeEventListener('popstate', step);
          document.documentElement.classList.remove('rm-leaving');
        }
      };
      window.addEventListener('popstate', step);
      history.back();
    }

    // Closed on the way back to the card's page (rmBackTo): the reader stays drawn until that page
    // shows (app.css html.rm-leaving), so the Media page under it does not flash between them.
    // Dropped where Back stays on this page, after 2 s, and on a page the browser kept whole
    function rmLeave() {
      const html = document.documentElement;
      const drop = () => html.classList.remove('rm-leaving');
      html.classList.add('rm-leaving');
      setTimeout(drop, 2000);
      window.addEventListener('pageshow', drop, { once: true });
    }

    // Back took the reader's own entry (core.js BACK_LAYERS): opened from a card, it goes on to the
    // card's entry, as the reader's ← does; a phone's Back is this one
    function rmCloseFromBack() {
      const seq = rmState.backTo === 'card' ? rmState.backSeq : 0;
      if (seq) rmLeave();
      closeReadingMode(true);
      if (seq) rmBackTo(seq);
    }

    function closeReadingMode(fromPop = false) {
      const dlg = document.getElementById('reading-mode');
      if (!dlg) return;
      // Opened from a card: Back returns to the card, as the browser's Back does (the place is kept
      // on pagehide), and Forward opens the reader there again
      if (!fromPop && rmState.backTo === 'card' && isReadingModeOpen()) {
        rmSaveProgressNow(false);
        saveMediaState();
        if (rmState.backSeq) {
          // Back to the card's own entry, found by its time, not by a count: a panel closed by ✕, a
          // part picked in 目次 or a jump from この作品を検索 leaves its guard behind, which a count
          // missed, and Back stopped on the work's Media page. Closed first, the reader's
          // guards are dead and Back steps over them (core.js).
          const seq = rmState.backSeq;
          rmLeave();
          closeReadingMode(true);
          rmBackTo(seq);
          return;
        }
        // Under the reader's own steps lie core.js's entries for the reader and each panel still open
        const panels = ['rm-toc-drawer', 'rm-settings-panel', 'rm-notes-panel', 'rm-bm-menu', 'rm-search-panel']
          .filter(id => { const el = document.getElementById(id); return el && !el.hidden; }).length;
        history.go(-((rmState.historyDepth || 0) + 2 + panels));
        return;
      }
      const depthToRewind = (!fromPop && rmState.historyDepth > 0) ? rmState.historyDepth : 0;
      rmState.historyDepth = 0;
      rmState.historySession = 0;
      rmState.openGen = (rmState.openGen || 0) + 1;
      if (rmState.partCtrl) { rmState.partCtrl.abort(); rmState.partCtrl = null; }
      rmStopGlide();
      if (rmState.open) rmSaveProgressNow(false);
      rmState.open = false;
      rmState.prefsKey = '';
      rmState.chunkGen++;
      const extraAct = document.getElementById('rm-extra-actions');
      if (extraAct) extraAct.innerHTML = '';
      // The audio of what was read stops with the reader: it does not play on behind the page. Opening
      // the reader stopped what played before it, so all that plays now was started here, a paired
      // book's audiobook too, which is none of the book's parts and played on behind Media
      if (typeof pagePlayer !== 'undefined' && pagePlayer && pagePlayer.state !== 'closed') pagePlayer.close();
      if (typeof rmOnCloseHook === 'function') rmOnCloseHook();
      clearTimeout(rmState.saveTimer);
      // Nothing of this visit's place carries into the next opening
      rmLanded = null;
      rmState.partMemory = new Map();
      rmClearDragAnchor();
      clearTimeout(rmResizeTimer);
      rmResizeTimer = null;
      rmResizeAnchor = null;
      rmResizeFrom = null;
      rmLastWide = window.innerWidth > 720;
      const toc = document.getElementById('rm-toc-drawer');
      const setp = document.getElementById('rm-settings-panel');
      const notesp = document.getElementById('rm-notes-panel');
      if (typeof rmSearchOnClose === 'function') rmSearchOnClose();
      rmCloseFontPopup(false);
      rmSetTopbarHidden(false, 'close');
      if (toc) toc.hidden = true;
      if (setp) setp.hidden = true;
      if (notesp) notesp.hidden = true;
      if (typeof rmResetNotesOnClose === 'function') rmResetNotesOnClose();
      dlg.hidden = true;
      dlg.classList.remove('rm-edge-preview', 'rm-bound-preview-x', 'rm-bound-preview-y');
      document.documentElement.classList.remove('rm-open');
      document.body.classList.remove('rm-open');
      try { sessionStorage.removeItem('aobana_rm_open'); } catch (e) {}
      if (typeof tellPlace === 'function') tellPlace();
      saveMediaState();
      if (rmState.media && rmState.folder) rmRefreshEntryButton(rmState.media, rmState.folder);
      if (depthToRewind > 0) {
        rmIgnorePopCount += 1;
        try { history.go(-depthToRewind); } catch (e) { rmIgnorePopCount = Math.max(0, rmIgnorePopCount - 1); }
      }
    }

    function rmOpenInSettings() {
      if (isReadingModeOpen()) rmSaveProgressNow(false);
      saveMediaState();
      const prof = RM_EXTRA_PROFILES[rmPrefsMedia()];
      if (prof && typeof prof.openInSettings === 'function') return prof.openInSettings();
      store.set('reader_settings_media', rmState.media === 'manga' && rmMangaTextOnly(rmState.part) ? 'manga-text' : rmState.media);
      window.location.href = '/?tab=settings#set-reader';
    }

    async function rmLoadPart(index, opts = {}) {
      if (index < 0 || index >= rmState.files.length) return false;
      rmLanded = null;
      rmClearDragAnchor();
      rmState.partIndex = index;
      const item = rmState.files[index];
      if (typeof rmOnPartWillChange === 'function') rmOnPartWillChange(item);
      rmAudioPartWillChange(item);
      const fullTitle = item.title || item.file;
      const head = rmTocCommonHead(rmState.files.map(it => it.title || it.file));
      const shortTitle = (head && fullTitle.startsWith(head) && fullTitle.length > head.length) ? fullTitle.slice(head.length) : fullTitle;
      const titleEl = document.getElementById('rm-title');
      titleEl.textContent = shortTitle;
      titleEl.title = fullTitle;
      const stage = document.getElementById('rm-stage');
      stage.innerHTML = `<div class="status-line" style="padding:3em;text-align:center;">${esc(t('loading'))}</div>`;
      rmHighlightToc();
      // The index notice belongs to the part it came with: moving to another part clears it.
      rmHideFallbackBanner();

      const gen = rmState.loadGen = (rmState.loadGen || 0) + 1;
      // Skipping through parts loads only the one stopped on: a newer load cancels the one in
      // flight, and waits a moment so a quick run of clicks sends no request for each part passed;
      // the server stops a load once a newer one from this page has started.
      const skipping = !!rmState.partCtrl;
      if (rmState.partCtrl) rmState.partCtrl.abort();
      const ctrl = rmState.partCtrl = new AbortController();
      if (skipping) {
        await new Promise(res => setTimeout(res, 180));
        if (gen !== rmState.loadGen || !isReadingModeOpen()) return false;
      }
      let r = null;
      let part = null;
      try {
        r = await fetch(`/api/reading/part?media=${encodeURIComponent(rmState.media)}&folder=${encodeURIComponent(rmState.folder)}&file=${encodeURIComponent(item.file)}&client=${RM_PART_CLIENT}&seq=${gen}`, { signal: ctrl.signal });
        if (r.ok) part = await r.json();
      } catch (e) { if (pageLeaving()) return false; }
      if (rmState.partCtrl === ctrl) rmState.partCtrl = null;
      if (gen !== rmState.loadGen || !isReadingModeOpen()) return false;
      if (!part) {
        stage.innerHTML = `<div class="error-text" style="padding:2em;text-align:center;">${esc(t('load_failed'))}</div>`;
        return false;
      }
      rmState.part = part;
      if (part.prefs_key) rmState.prefsKey = part.prefs_key;
      if (typeof rmPreparePart === 'function') rmPreparePart(part);
      rmPrepareAudioPart(part);
      rmResolveDirAndLayout();
      rmFillExtraActions(part);
      rmRenderToc();

      // The index-fallback notice shows once per entry into reading mode, bottom right, and fades
      // after 4.5 s; a click dismisses it earlier. The Settings tab can turn it off per media.
      if (part.source === 'db' && !rmState.fallbackNoticed && rmGetPrefs().fallback_notice !== false) {
        rmState.fallbackNoticed = true;
        rmShowFallbackBanner(rmFallbackText(part.fallback_reason));
      }

      const styleEl = document.getElementById('rm-epub-style');
      styleEl.textContent = part.media === 'epub' ? (part.css || '') : '';

      rmApplyPrefsToDom(false);
      rmRenderPartContent(opts);
      rmAnnounce(shortTitle);
      rmUpdateBookmarkBtn();
      if (typeof rmOnNotesPartChange === 'function') rmOnNotesPartChange();
      saveMediaState();
      if (opts.fromHistory) rmSaveProgressNow(false);
      else rmScheduleSaveProgress();
      return true;
    }

    function rmSyncFuriganaAria() {
      const stage = document.getElementById('rm-stage');
      if (!stage) return;
      const hoverMode = rmGetPrefs().furigana === 'hover';
      stage.querySelectorAll('ruby rt').forEach(rt => {
        const ruby = rt.closest('ruby');
        const hide = hoverMode && !(ruby && ruby.classList.contains('rm-ruby-open'));
        if (hide) rt.setAttribute('aria-hidden', 'true');
        else rt.removeAttribute('aria-hidden');
      });
    }

    function rmAnnounce(text) {
      const el = document.getElementById('rm-live');
      if (!el || !text) return;
      el.textContent = String(text);
    }

    function rmPageAnnounceText() {
      if (!rmState.part) return '';
      if (rmState.media === 'manga') {
        const total = Math.max(1, (rmState.part.pages || []).length);
        const cur = Math.max(1, Math.min(total, rmState.mangaPage));
        return t('rm_page_of', { a: fmt(cur), b: fmt(total) });
      }
      if (rmState.layout !== 'paginated') return '';
      const sCount = Math.max(1, rmState.sections.length);
      if (sCount > 1 && rmState.pageCount === 1) {
        return t('rm_page_of', { a: fmt(rmState.secIndex + 1), b: fmt(sCount) });
      }
      if (sCount > 1) {
        return `${fmt(rmState.secIndex + 1)}/${fmt(sCount)} · ${t('rm_page_of', { a: fmt(rmState.pageIndex + 1), b: fmt(rmState.pageCount) })}`;
      }
      return t('rm_page_of', { a: fmt(rmState.pageIndex + 1), b: fmt(rmState.pageCount) });
    }

    function rmApplyPrefsToDom(relayout = true, rebuildSettings = true, anchorOverride = null) {
      const dlg = document.getElementById('reading-mode');
      if (!dlg) return;
      const prevAnchor = (relayout && rmState.part) ? (anchorOverride || rmLayoutAnchor()) : null;
      const p = rmGetPrefs();
      const effTheme = (p.theme && p.theme !== 'app') ? p.theme : currentTheme();
      dlg.setAttribute('data-rm-theme', effTheme);
      const edgePct = Math.max(5, Math.min(40, Number(p.edge_click_width) || 25));
      dlg.style.setProperty('--rm-edge-w', edgePct + '%');
      rmSyncAutoHideClasses(p);

      const stage = document.getElementById('rm-stage');
      if (stage) {
        stage.style.setProperty('--rm-font-size', p.font_size + 'px');
        stage.style.setProperty('--rm-font-weight', String(p.font_weight || 400));
        stage.style.setProperty('--rm-line-height', String(p.line_height));
        // 段落の間 in lines; a browser without the lh unit gets the same gap in em. Manga's cards are
        // spaced by the text's line, not the stage's, so they get it in px.
        const paraLh = Number.isFinite(Number(p.para_space)) ? Number(p.para_space) : rmDefaultPrefs(rmPrefsMedia()).para_space;
        stage.style.setProperty('--rm-para-gap', RM_LH_UNIT ? `${paraLh}lh` : `${(paraLh * p.line_height).toFixed(3)}em`);
        stage.style.setProperty('--rm-para-gap-px', `${(paraLh * p.line_height * p.font_size).toFixed(2)}px`);
        if (typeof rmSyncBoxVars === 'function') rmSyncBoxVars(stage, p);
        else {
          stage.style.setProperty('--rm-max-w', (p.scroll_width_pct || 75) + '%');
          stage.style.setProperty('--rm-max-h', (p.scroll_height_pct || 85) + '%');
        }
        stage.style.fontFamily = rmFontStack(p.font_family);
        stage.classList.toggle('rm-furi-off', p.furigana === 'off');
        stage.classList.toggle('rm-furi-hover', p.furigana === 'hover');
        stage.classList.toggle('rm-hide-ts', !rmTimesShown(p));
        stage.classList.toggle('rm-boxes-hover', p.manga_boxes === 'hover');
        stage.classList.toggle('rm-boxes-always', p.manga_boxes === 'always');
        stage.classList.toggle('rm-boxes-off', p.manga_boxes === 'off');
      }
      const footer = document.getElementById('rm-footer');
      if (footer) footer.hidden = !p.show_progress;
      rmSetEdgeHint(null);

      if (relayout && rmState.part) {
        const prevDir = rmState.dir;
        const prevLayout = rmState.layout;
        rmResolveDirAndLayout();
        rmSyncAutoHideClasses(p);
        if (rmState.media === 'manga') {
          const curStrip = !!document.querySelector('#rm-manga-stage.rm-manga-strip');
          const wantStrip = rmMangaIsStrip(p, rmState.part);
          const curVText = !!document.querySelector('#rm-manga-stage.rm-manga-vtext');
          const wantVText = rmMangaIsText(rmState.part) && rmMangaTextVertical(p);
          if (curStrip !== wantStrip || curVText !== wantVText) {
            rmRenderMangaPart({ restorePos: false, targetPage: (prevAnchor && prevAnchor.page) || rmState.mangaPage, targetAnchor: prevAnchor });
          } else if (!wantStrip && typeof rmMangaFit === 'function') {
            requestAnimationFrame(() => rmMangaFit(false));
          } else if (wantStrip && typeof rmResizeStripPages === 'function') {
            rmResizeStripPages();
            if (prevAnchor) rmRestoreAnchor(prevAnchor);
          }
        } else if (prevDir !== rmState.dir || prevLayout !== rmState.layout) {
          if (typeof rmPreparePart === 'function') rmPreparePart(rmState.part);
          rmPrepareAudioPart(rmState.part);
          rmFillExtraActions(rmState.part);
          rmRenderPartContent({ targetAnchor: prevAnchor, targetRatio: prevAnchor ? prevAnchor.scroll_ratio : 0 });
        } else if (rmState.layout === 'paginated') {
          rmApplyStageLayoutClasses();
          rmMeasurePagination(prevAnchor);
          if (prevAnchor) rmRestoreAnchor(prevAnchor);
          else rmApplyPaginatedOffset(rmState.pageIndex);
          rmUpdateProgressUI();
        } else {
          rmApplyStageLayoutClasses();
          rmMeasurePagination();
          if (prevAnchor) rmRestoreAnchor(prevAnchor);
          rmUpdateProgressUI();
        }
        if (rmState.media !== 'manga') requestAnimationFrame(rmRemarkPlaying);
      }
      const setp = document.getElementById('rm-settings-panel');
      if (rebuildSettings && setp && !setp.hidden) rmRenderSettingsPanel();
      rmSyncFuriganaAria();
      rmSyncEdgeZones();
    }

    // Edge click/tap widths in px. In page view (text or single-page manga), each side stops at
    // the content/page edge so a large % setting never overlaps it while the saved % stays intact.
    function rmEdgeZonePx(containerEl) {
      if (!containerEl) return { left: 0, right: 0 };
      const rect = containerEl.getBoundingClientRect();
      if (rect.width <= 0) return { left: 0, right: 0 };
      const pct = Math.max(5, Math.min(40, Number(rmGetPrefs().edge_click_width) || 25)) / 100;
      let left = rect.width * pct;
      let right = rect.width * pct;
      if (rmState.media !== 'manga' && rmState.layout === 'paginated') {
        const box = document.getElementById('rm-scroller');
        if (box && box.clientWidth > 0) {
          const br = box.getBoundingClientRect();
          left = Math.min(left, Math.max(0, br.left - rect.left));
          right = Math.min(right, Math.max(0, rect.right - br.right));
        }
      } else if (rmState.media === 'manga') {
        const mStage = document.getElementById('rm-manga-stage');
        const canvas = document.getElementById('rm-mokuro-canvas');
        const page = canvas && (canvas.firstElementChild || canvas);
        if (mStage && !mStage.classList.contains('rm-manga-strip') && page) {
          const br = page.getBoundingClientRect();
          if (br.width > 0) {
            const gapL = Math.max(0, br.left - rect.left);
            const gapR = Math.max(0, rect.right - br.right);
            if (!rmPhoneLayout() || Math.min(gapL, gapR) >= 16) {
              left = Math.min(left, gapL);
              right = Math.min(right, gapR);
            }
          }
        }
      }
      return { left, right };
    }

    function rmSyncEdgeZones() {
      const dlg = document.getElementById('reading-mode');
      const stage = document.getElementById('rm-stage');
      if (!dlg || !stage) return;
      if (stage.clientWidth > 0) {
        const { left, right } = rmEdgeZonePx(stage);
        dlg.style.setProperty('--rm-edge-l', Math.round(left) + 'px');
        dlg.style.setProperty('--rm-edge-r', Math.round(right) + 'px');
      } else {
        dlg.style.removeProperty('--rm-edge-l');
        dlg.style.removeProperty('--rm-edge-r');
      }
    }

    function rmEdgeHitSide(clientX, containerEl) {
      if (!containerEl) return null;
      const rect = containerEl.getBoundingClientRect();
      if (rect.width <= 0) return null;
      const { left, right } = rmEdgeZonePx(containerEl);
      const x = clientX - rect.left;
      if (left > 0 && x >= 0 && x <= left) return 'left';
      if (right > 0 && x >= rect.width - right && x <= rect.width) return 'right';
      return null;
    }

    // A tap or click on a page edge while text is selected turns no page. It clears the selection,
    // as a tap or click on empty space would (the edge's mousedown keeps it otherwise), so the next
    // one turns the page.
    function rmEdgeTapSelection() {
      if (!rmTextSelected()) return false;
      window.getSelection().removeAllRanges();
      return true;
    }

    function rmTextSelected() {
      const sel = window.getSelection && window.getSelection();
      return !!(sel && String(sel).trim());
    }

    function rmSetEdgeHint(side) {
      const l = document.getElementById('rm-edge-left');
      const r = document.getElementById('rm-edge-right');
      const st = document.getElementById('rm-stage');
      if (l) l.classList.toggle('show', side === 'left');
      if (r) r.classList.toggle('show', side === 'right');
      if (st) st.classList.toggle('rm-edge-hover', !!side);
    }

    function rmEdgeNavActive() {
      if (rmGetPrefs().edge_click_nav === false) return false;
      if (rmState.media === 'manga') {
        const p = rmGetPrefs();
        if (rmMangaIsStrip(p, rmState.part)) return false;
        return rmPz.scale <= rmPz.fitScale * 1.04;
      }
      return rmState.layout === 'paginated';
    }

    function rmApplyStageLayoutClasses() {
      const stage = document.getElementById('rm-stage');
      if (!stage) return;
      stage.classList.toggle('rm-vertical', rmState.dir === 'vertical');
      stage.classList.toggle('rm-horizontal', rmState.dir !== 'vertical');
      stage.classList.toggle('rm-paginated', rmState.layout === 'paginated');
      stage.classList.toggle('rm-continuous', rmState.layout !== 'paginated');
    }

    function rmParseSafeDoc(htmlStr) {
      const doc = new DOMParser().parseFromString(`<!doctype html><body>${String(htmlStr || '')}`, 'text/html');
      doc.querySelectorAll('script,style,iframe,frame,object,embed,form,meta,link,base,template,foreignObject,animate,set').forEach(n => n.remove());
      doc.querySelectorAll('*').forEach(n => {
        for (const a of [...n.attributes]) {
          const nm = a.name.toLowerCase();
          const val = String(a.value || '').replace(/[\u0000- \u007f- ]+/g, '');
          if (nm.startsWith('on') || nm === 'srcdoc' || nm === 'formaction') { n.removeAttribute(a.name); continue; }
          if (/(?:^|:)href$/.test(nm) || nm === 'src') {
            const ok = nm === 'src' || (nm.endsWith('href') && n.tagName.toLowerCase() === 'image')
              ? /^\/api\/reading\/epub-asset\//.test(val)
              : (/^#/.test(val) || /^https?:\/\//i.test(val));
            if (!ok) n.removeAttribute(a.name);
          }
        }
      });
      // On a touch screen a link inside the book keeps its target but loses its href: a long press
      // then opens no browser link menu for a "#…" address that leads nowhere outside the reader.
      if (TOUCH_ONLY) doc.querySelectorAll('a[href^="#"]').forEach(a => {
        if (!a.hasAttribute('data-rm-href')) a.setAttribute('data-rm-href', a.getAttribute('href'));
        a.removeAttribute('href');
        a.setAttribute('role', 'link');
      });
      return doc;
    }

    function rmRatioToSection(ratio, secCount) {
      const r = Math.max(0, Math.min(1, Number(ratio) || 0));
      const count = Math.max(1, secCount);
      if (count === 1) return { secIndex: 0, inSecRatio: r, atEnd: r >= 0.999 };
      if (r >= 0.999) return { secIndex: count - 1, inSecRatio: 1, atEnd: true };
      const scaled = r * count;
      const idx = Math.min(count - 1, Math.floor(scaled));
      return { secIndex: idx, inSecRatio: scaled - idx, atEnd: false };
    }

    function rmReadSectionRatio() {
      if (rmState.layout === 'paginated') {
        return rmState.pageCount > 1 ? rmState.pageIndex / (rmState.pageCount - 1) : 0;
      }
      const sc = rmScrollerEl();
      if (!sc) return 0;
      if (rmState.dir === 'vertical') {
        const maxD = Math.max(0, sc.scrollWidth - sc.clientWidth);
        return maxD > 0 ? Math.min(1, rmGetRtlDist(sc) / maxD) : 0;
      }
      const maxY = Math.max(0, sc.scrollHeight - sc.clientHeight);
      return maxY > 0 ? Math.min(1, sc.scrollTop / maxY) : 0;
    }

    function rmNormalizePaginatedSection(root, scroller) {
      if (!root || !scroller) return;
      root.querySelectorAll('img[loading="lazy"]').forEach(img => img.removeAttribute('loading'));
      root.querySelectorAll('svg[preserveAspectRatio="none"]').forEach(svg => svg.removeAttribute('preserveAspectRatio'));
      const mediaEls = [...root.querySelectorAll('img:not(.gaiji):not([class*="gaiji"]), svg')]
        .filter(el => !(el.tagName.toLowerCase() === 'img' && el.closest('svg')));
      const txt = (root.textContent || '').replace(/[\s\u3000\u200b]+/g, '');
      if (mediaEls.length === 1 && !txt) {
        root.replaceChildren(mediaEls[0]);
        root.classList.add('rm-image-page');
        scroller.classList.add('rm-image-viewport');
      } else {
        root.classList.remove('rm-image-page');
        scroller.classList.remove('rm-image-viewport');
      }
    }

    // Center the current page's visible block-axis content inside the viewport (vertical centering
    // in horizontal writing, horizontal centering in vertical writing).
    function rmCenterPaginatedPage(root, sc, vertical, tx, ty) {
      const vr = sc.getBoundingClientRect();
      if (vr.width < 40 || vr.height < 40) return;
      let minB = Infinity;
      let maxB = -Infinity;
      const range = document.createRange();
      const visit = (node) => {
        if (node.nodeType === 3) {
          if (!node.nodeValue || !node.nodeValue.trim()) return;
          range.selectNodeContents(node);
          const rects = range.getClientRects();
          for (let i = 0; i < rects.length; i++) {
            const r = rects[i];
            if (r.width < 0.5 || r.height < 0.5) continue;
            const c = vertical ? ((r.top + r.bottom) * 0.5) : ((r.left + r.right) * 0.5);
            const lo = vertical ? vr.top : vr.left;
            const hi = vertical ? vr.bottom : vr.right;
            if (c < lo - 2 || c > hi + 2) continue;
            const b0 = vertical ? r.left : r.top;
            const b1 = vertical ? r.right : r.bottom;
            if (b0 < minB) minB = b0;
            if (b1 > maxB) maxB = b1;
          }
          return;
        }
        if (node.nodeType !== 1) return;
        const tag = node.tagName;
        if (tag === 'SCRIPT' || tag === 'STYLE' || (node.classList && node.classList.contains('rm-sent-break'))) return;
        // A code box across vertical text counts by its border, not its text, so centring never
        // pushes its edge off the page.
        if (tag === 'IMG' || tag === 'SVG' || tag === 'HR'
          || (vertical && (tag === 'PRE' || (node.classList && node.classList.contains('rm-code-block'))))) {
          const r = node.getBoundingClientRect();
          if (r.width >= 0.5 && r.height >= 0.5) {
            const c = vertical ? ((r.top + r.bottom) * 0.5) : ((r.left + r.right) * 0.5);
            const lo = vertical ? vr.top : vr.left;
            const hi = vertical ? vr.bottom : vr.right;
            if (c >= lo - 2 && c <= hi + 2) {
              const b0 = vertical ? r.left : r.top;
              const b1 = vertical ? r.right : r.bottom;
              if (b0 < minB) minB = b0;
              if (b1 > maxB) maxB = b1;
            }
          }
          return;
        }
        // A Markdown card runs on over pages: each page's piece counts by its border, its text
        // inside it.
        if (node.classList && node.classList.contains('rm-mdbox')) {
          const rs = node.getClientRects();
          for (let i = 0; i < rs.length; i++) {
            const r = rs[i];
            if (r.width < 0.5 || r.height < 0.5) continue;
            const c = vertical ? ((r.top + r.bottom) * 0.5) : ((r.left + r.right) * 0.5);
            if (c < (vertical ? vr.top : vr.left) - 2 || c > (vertical ? vr.bottom : vr.right) + 2) continue;
            const b0 = vertical ? r.left : r.top;
            const b1 = vertical ? r.right : r.bottom;
            if (b0 < minB) minB = b0;
            if (b1 > maxB) maxB = b1;
          }
        }
        const br = node.getBoundingClientRect();
        if (vertical ? (br.bottom < vr.top - 4 || br.top > vr.bottom + 4) : (br.right < vr.left - 4 || br.left > vr.right + 4)) return;
        for (let k = node.firstChild; k; k = k.nextSibling) visit(k);
      };
      for (let k = root.firstChild; k; k = k.nextSibling) visit(k);
      if (!(maxB > minB)) return;
      const vpLo = vertical ? vr.left : vr.top;
      const vpHi = vertical ? vr.right : vr.bottom;
      const span = maxB - minB;
      if (span >= (vpHi - vpLo) - 2) return;
      let delta = Math.round(((vpLo + vpHi) - (minB + maxB)) * 0.5);
      delta = Math.max(Math.ceil(vpLo - minB), Math.min(Math.floor(vpHi - maxB), delta));
      if (!delta) return;
      if (vertical) {
        root.style.transform = ty ? `translate(${delta}px, ${ty}px)` : `translateX(${delta}px)`;
      } else {
        root.style.transform = tx ? `translate(${tx}px, ${delta}px)` : `translateY(${delta}px)`;
      }
    }

    function rmApplyPaginatedOffset(pageIdx) {
      const sc = rmScrollerEl();
      const root = document.getElementById('rm-epub-root');
      if (!sc || !root) return;
      const clamped = Math.max(0, Math.min(rmState.pageCount - 1, pageIdx));
      rmState.pageIndex = clamped;
      if (root.classList.contains('rm-image-page')) {
        root.style.transform = '';
        sc.scrollTop = 0;
        sc.scrollLeft = 0;
        return;
      }
      if (rmState.dir === 'vertical') {
        const stride = rmState.pageH + RM_PAGE_GAP;
        const pos = clamped * stride;
        let ty = 0;
        if (pos + rmState.pageH <= sc.scrollHeight + 1) {
          root.style.transform = '';
          sc.scrollTo({ top: pos, behavior: 'instant' });
        } else {
          sc.scrollTo({ top: 0, behavior: 'instant' });
          ty = -pos;
          root.style.transform = `translateY(${ty}px)`;
        }
        rmCenterPaginatedPage(root, sc, true, 0, ty);
      } else {
        const stride = rmState.pageW + RM_PAGE_GAP;
        const pos = clamped * stride;
        let tx = 0;
        if (pos + rmState.pageW <= sc.scrollWidth + 1) {
          root.style.transform = '';
          sc.scrollTo({ left: pos, behavior: 'instant' });
        } else {
          sc.scrollTo({ left: 0, behavior: 'instant' });
          tx = -pos;
          root.style.transform = `translateX(${tx}px)`;
        }
        rmCenterPaginatedPage(root, sc, false, tx, 0);
      }
    }

    function rmWatchPaginatedAssets(root, keepAtEnd, initAnchor = null) {
      const secSnap = rmState.secIndex;
      const partSnap = rmState.partIndex;
      let initKey = initAnchor ? rmPositionKey() : '';
      const recalc = () => {
        if (!isReadingModeOpen() || rmState.layout !== 'paginated') return;
        if (rmState.secIndex !== secSnap || rmState.partIndex !== partSnap) return;
        const keepInit = !!(initAnchor && initKey && rmPositionKey() === initKey);
        const snap = keepAtEnd ? null : (keepInit ? initAnchor : rmLayoutAnchor());
        rmMeasurePagination();
        if (keepAtEnd) {
          rmApplyPaginatedOffset(rmState.pageCount - 1);
        } else if (snap) {
          rmRestoreAnchor(snap);
          if (keepInit) initKey = rmPositionKey();
        } else {
          rmApplyPaginatedOffset(Math.min(rmState.pageCount - 1, rmState.pageIndex));
        }
        rmUpdateProgressUI();
      };
      root.querySelectorAll('img').forEach(img => {
        if (!img.complete) img.addEventListener('load', recalc, { once: true });
      });
      if (document.fonts && document.fonts.ready) {
        document.fonts.ready.then(recalc).catch(() => {});
      }
    }

    function rmBindFoldEvents(root) {
      if (!root || root.dataset.rmFoldsBound) return;
      root.dataset.rmFoldsBound = '1';
      root.addEventListener('toggle', e => {
        if (!e.target || e.target.tagName !== 'DETAILS') return;
        if (typeof rmOnFoldToggle === 'function') rmOnFoldToggle(e.target);
        if (rmState.layout === 'paginated') {
          const prevPage = rmState.pageIndex;
          rmMeasurePagination();
          rmApplyPaginatedOffset(Math.min(rmState.pageCount - 1, rmState.pageIndex));
          if (rmState.pageIndex !== prevPage && typeof shieldLastControlTap === 'function') shieldLastControlTap();
          rmUpdateProgressUI();
        } else {
          rmScheduleProgressUI();
          rmScheduleSaveProgress();
        }
      }, true);
    }

    function rmRenderPaginatedSection(secIdx, opts = {}) {
      const scroller = document.getElementById('rm-scroller');
      const root = document.getElementById('rm-epub-root');
      if (!scroller || !root) return;
      rmState.secIndex = Math.max(0, Math.min(Math.max(0, rmState.sections.length - 1), secIdx));
      root.style.transform = '';
      scroller.scrollTop = 0;
      scroller.scrollLeft = 0;
      rmSetSafeHtml(root, rmState.sections[rmState.secIndex] || `<div class="status-line">${esc(t('rm_no_content'))}</div>`);
      if (typeof rmAfterPartRender === 'function') rmAfterPartRender(root, rmState.part);
      rmBindFoldEvents(root);
      rmSyncFuriganaAria();
      rmNormalizePaginatedSection(root, scroller);
      rmMeasurePagination();
      if (!opts.skipOffset) {
        const targetPage = opts.atEnd
          ? (rmState.pageCount - 1)
          : Math.min(rmState.pageCount - 1, Math.round((opts.inSecRatio || 0) * Math.max(0, rmState.pageCount - 1)));
        rmApplyPaginatedOffset(targetPage);
        rmUpdateProgressUI();
      }
      if (!opts.deferWatch) rmWatchPaginatedAssets(root, !!opts.atEnd);
    }

    function rmRenderPartContent(opts = {}) {
      rmSetEdgeHint(null);
      if (rmState.media === 'manga' && typeof rmRenderMangaPart === 'function') {
        rmRenderMangaPart(opts);
        return;
      }
      const part = rmState.part;
      const stage = document.getElementById('rm-stage');
      rmApplyStageLayoutClasses();
      rmState.sections = [];
      rmState.sectionMembers = [];
      rmState.secCharStarts = [];
      rmState.secCharLens = [];
      rmState.totalPlainChars = 0;
      rmState.secIndex = 0;
      rmState.pageIndex = 0;
      rmState.pageCount = 1;

      const resolveAnchor = () => {
        if (opts.atEnd) return null;
        if (opts.targetAnchor && opts.targetAnchor.anchor_v) return opts.targetAnchor;
        // A sentence jumped to (a card, the reader's search) sits mid-screen in scroll view
        if (opts.targetText) {
          const at = rmTextAnchor(opts.targetText, opts.targetNth || 0);
          if (at) at.center = true;
          return at;
        }
        if (opts.restoreExactPos && opts.restoreExactPos.anchor && opts.restoreExactPos.anchor.anchor_v) return opts.restoreExactPos.anchor;
        if (opts.restorePos && rmState.work && rmState.work.anchor_v) return rmState.work;
        return null;
      };

      if (rmState.layout === 'paginated') {
        stage.innerHTML = '<div class="rm-page-viewport" id="rm-scroller"><div class="rm-body rm-epub-root rm-page-content" id="rm-epub-root"></div></div>';
        const root = document.getElementById('rm-epub-root');
        const scroller = document.getElementById('rm-scroller');
        const resolveRatio = () => {
          if (opts.atEnd) return 1.0;
          if (opts.targetRatio != null) return opts.targetRatio;
          if (opts.restorePos && rmState.work && typeof rmState.work.scroll_ratio === 'number') return rmState.work.scroll_ratio;
          return 0;
        };
        if (rmHtmlPart(part)) {
          const doc = rmParseSafeDoc(part.html || '');
          if (rmAutoTcyWanted(part)) rmAutoTcy(doc.body);
          rmIndentSpaces(doc.body);
          const spineEls = [...doc.body.querySelectorAll(':scope > section.rm-epub-spine')]
            .filter(sec => (sec.textContent || '').trim() || sec.querySelector('img, svg, hr, table'));
          rmState.sections = spineEls.length ? spineEls.map(sec => sec.innerHTML) : [doc.body.innerHTML];
          rmState.sectionMembers = spineEls.length ? spineEls.map(sec => sec.getAttribute('data-member') || '') : [''];
          rmBuildPartCharIndex(root);
          const anchor = resolveAnchor();
          if (anchor) {
            const sIdx = rmAnchorTargetSection(anchor);
            rmBindStageInteractions();
            rmRenderPaginatedSection(sIdx, { skipOffset: true, deferWatch: true });
            rmRestoreAnchor(anchor);
            rmUpdateProgressUI();
            rmWatchPaginatedAssets(root, false, anchor);
            rmResetTopbarForMode();
            rmFocusStage();
            return;
          }
          if (opts.restoreExactPos) {
            const ep = opts.restoreExactPos;
            const sIdx = Math.max(0, Math.min(rmState.sections.length - 1, ep.secIndex || 0));
            rmBindStageInteractions();
            rmRenderPaginatedSection(sIdx, { inSecRatio: 0 });
            if (ep.pageIndex != null) {
              rmApplyPaginatedOffset(ep.pageIndex);
              rmUpdateProgressUI();
            }
            rmResetTopbarForMode();
            rmFocusStage();
            return;
          }
          const target = opts.atEnd
            ? { secIndex: rmState.sections.length - 1, inSecRatio: 1, atEnd: true }
            : rmRatioToSection(resolveRatio(), rmState.sections.length);
          rmBindStageInteractions();
          rmRenderPaginatedSection(target.secIndex, target);
          rmResetTopbarForMode();
          rmFocusStage();
          return;
        }
        rmState.sections = [''];
        const finishPaginatedLines = () => {
          if (rmAutoTcyWanted(part)) rmAutoTcy(root);
          rmSyncFuriganaAria();
          rmBuildPartCharIndex(root);
          rmBindStageInteractions();
          rmNormalizePaginatedSection(root, scroller);
          rmMeasurePagination();
          const anchor = resolveAnchor();
          if (anchor) {
            rmRestoreAnchor(anchor);
          } else {
            const r = resolveRatio();
            const targetPage = opts.atEnd ? (rmState.pageCount - 1) : Math.min(rmState.pageCount - 1, Math.round(r * Math.max(0, rmState.pageCount - 1)));
            rmApplyPaginatedOffset(targetPage);
          }
          rmUpdateProgressUI();
          rmWatchPaginatedAssets(root, !!opts.atEnd, anchor);
          rmResetTopbarForMode();
          rmFocusStage();
        };
        const lines = part.lines || [];
        if (!lines.length) {
          root.innerHTML = `<div class="status-line">${esc(t('rm_no_content'))}</div>`;
          finishPaginatedLines();
          return;
        }
        if (part.media === 'subs') {
          rmRenderChunked(root, lines, ln => {
            const ts = ln.start ? `<span class="rm-sub-ts">${esc(ln.start)}</span>` : '';
            return `<div class="rm-sub-line">${ts}<span class="rm-sub-text">${markSubTags(ln.html || '')}</span></div>`;
          }, finishPaginatedLines);
        } else {
          rmRenderChunked(root, lines, ln => `<p class="rm-db-line">${ln.html || ''}</p>`, finishPaginatedLines);
        }
        return;
      }

      // Continuous mode (horizontal scroll or vertical RTL scroll)
      stage.innerHTML = rmState.dir === 'vertical'
        ? '<div class="rm-v-viewport" id="rm-scroller"><div class="rm-body rm-epub-root" id="rm-epub-root"></div></div>'
        : '<div class="rm-body rm-epub-root" id="rm-epub-root"></div>';

      const root = document.getElementById('rm-epub-root');
      const finish = () => {
        if (rmAutoTcyWanted(part)) rmAutoTcy(root);
        if (rmHtmlPart(part)) rmIndentSpaces(root);
        {
          const vert = rmState.dir === 'vertical';
          const nav = document.createElement('div');
          nav.className = 'rm-part-nav-end';
          nav.innerHTML = `
            <button type="button" class="btn" ${rmState.partIndex <= 0 ? 'disabled' : ''} onclick="rmStepPart(-1, false)">${vert ? '' : '← '}${esc(t('rm_prev_part'))}</button>
            <button type="button" class="btn primary" ${rmState.partIndex >= rmState.files.length - 1 ? 'disabled' : ''} onclick="rmStepPart(1, false)">${esc(t('rm_next_part'))}${vert ? '' : ' →'}</button>`;
          root.appendChild(nav);
        }
        rmSyncFuriganaAria();
        rmBuildPartCharIndex(root);
        rmBindStageInteractions();
        rmMeasurePagination();
        const anchor = resolveAnchor();
        if (anchor) {
          rmRestoreAnchor(anchor);
        } else if (opts.restoreExactPos) {
          const ep = opts.restoreExactPos;
          const sc = rmScrollerEl();
          if (sc && rmState.dir === 'vertical' && ep.rtlDist != null) {
            rmSetRtlDist(sc, ep.rtlDist, false);
          } else if (sc && rmState.dir !== 'vertical' && ep.scrollTop != null) {
            sc.scrollTo({ top: ep.scrollTop, behavior: 'instant' });
          } else {
            rmRestoreScrollRatio(ep.scrollRatio || 0);
          }
        } else if (opts.atEnd) {
          rmRestoreScrollRatio(1.0);
        } else if (opts.targetRatio != null) {
          rmRestoreScrollRatio(opts.targetRatio);
        } else if (opts.restorePos && rmState.work && typeof rmState.work.scroll_ratio === 'number') {
          rmRestoreScrollRatio(rmState.work.scroll_ratio);
        } else {
          rmRestoreScrollRatio(0);
        }
        rmUpdateProgressUI();
        rmResetTopbarForMode();
        rmFocusStage();
      };

      if (rmHtmlPart(part)) {
        rmSetSafeHtml(root, part.html || `<div class="status-line">${esc(t('rm_no_content'))}</div>`);
        if (typeof rmAfterPartRender === 'function') rmAfterPartRender(root, part);
        rmBindFoldEvents(root);
        finish();
      } else if (part.media === 'subs') {
        const lines = part.lines || [];
        if (!lines.length) {
          root.innerHTML = `<div class="status-line">${esc(t('rm_no_content'))}</div>`;
          finish();
          return;
        }
        rmRenderChunked(root, lines, ln => {
          const ts = ln.start ? `<span class="rm-sub-ts">${esc(ln.start)}</span>` : '';
          return `<div class="rm-sub-line">${ts}<span class="rm-sub-text">${markSubTags(ln.html || '')}</span></div>`;
        }, finish);
      } else {
        const lines = part.lines || [];
        if (!lines.length) {
          root.innerHTML = `<div class="status-line">${esc(t('rm_no_content'))}</div>`;
          finish();
          return;
        }
        rmRenderChunked(root, lines, ln => `<p class="rm-db-line">${ln.html || ''}</p>`, finish);
      }
    }

    // A chapter reads as a script: each sentence with its ▶ before it, which plays on to
    // the chapter's end, and before the ▶ its time in the audio when 文の時刻表示 is on (off at first,
    // first in the line as a subtitle's time is),
    // copy audio at its end and ＊ where the speech model wrote it; the player docks
    // under the text. Sections of 200 sentences, as a script's, keep a long chapter quick to lay out.
    const RM_AUDIO_SECTION = 200;
    function rmPrepareAudioPart(part) {
      if (!part || part.media !== 'audio') return;
      const ui = html => html.replace('<button ', '<button data-rm-ui="1" ');
      const lineHtml = r => {
        const play = typeof audioButton === 'function' ? ui(audioButton(r, false, null, { chapter: r.chapter_no })) : '';
        const copy = typeof audioCopyButton === 'function' ? audioCopyButton(r, 'icon-btn') : '';
        const own = typeof ownMarkHTML === 'function' ? ui(ownMarkHTML(r)) : '';
        const ts = r.time ? `<span class="rm-sub-ts">${esc(r.time)}</span>` : '';
        return `<div class="episode-line audiobook-line" data-rowid="${r.rowid}">${ts}${play}<span class="main-sentence">${own}${r.html || ''}</span>${copy ? `<div class="actions-box" data-rm-ui="1">${copy}</div>` : ''}</div>`;
      };
      const lines = part.lines || [];
      const spines = [];
      for (let i = 0; i < lines.length; i += RM_AUDIO_SECTION) {
        spines.push(`<section class="rm-epub-spine rm-audio-section" data-member="sec-${spines.length}">${lines.slice(i, i + RM_AUDIO_SECTION).map(lineHtml).join('')}</section>`);
      }
      part.html = spines.join('\n');
    }
    function rmAudioHeard(part) {
      return !!part && part.media === 'audio' && (part.lines || []).some(r => r.audio);
    }
    function rmAudioPlayingBook(part) {
      return typeof pagePlayer !== 'undefined' && pagePlayer && pagePlayer.state !== 'closed'
        && !!part && pagePlayer.file?.file === part.book;
    }
    // The top bar's ▶: a sub-profile's own (rmUpdateExtraActions); an audiobook's plays from where the
    // player already is in the book, else from the first sentence on the screen, on through every chapter
    // to the book's end, and on into the next volume, the reader turning to each chapter as it comes
    function rmFillExtraActions(part) {
      const slot = document.getElementById('rm-extra-actions');
      if (part && part.media === 'epub' && rmVoiceButton(part)) {
        if (slot) slot.innerHTML = rmVoiceButton(part);
      } else if (part && part.media === 'audio') {
        const first = rmAudioHeard(part) ? part.lines.find(r => r.audio) : null;
        if (slot) slot.innerHTML = first && typeof audioButton === 'function' ? audioButton(first, false, null, null)
          .replace('class="icon-btn audio-play"', 'class="sq-btn audio-play rm-topbar-play" data-audio-then="volume"')
          .replace(/aria-label="[^"]*"/, `aria-label="${esc(t('player_book'))}" title="${esc(t('player_book'))}"`) : '';
      } else if (typeof rmUpdateExtraActions === 'function') rmUpdateExtraActions(part);
      else if (slot) slot.innerHTML = '';
      if (typeof audioMarkTopPlay === 'function') audioMarkTopPlay();
      if (part && part.media === 'epub') rmVoiceLoad(part);
    }

    // A book its audiobooks were paired with (Library): the top bar's ▶ plays the chapter from the
    // first sentence on the screen, on to the chapter's end, the sentence playing lit. It is lit with
    // the CSS Custom Highlight API: the page's text is not touched, so notes, the saved place and a
    // selection stay where they are. The sentences are asked for once a chapter, after it shows
    const rmVoice = { file: '', lines: null, loading: null, offsets: null };
    function rmVoiceLoad(part) {
      if (!part || part.media !== 'epub' || !MEDIA_ON.audio) return;
      if (rmVoice.file === part.file && (rmVoice.lines || rmVoice.loading)) return;
      const file = part.file;
      Object.assign(rmVoice, { file, lines: null, offsets: null });
      rmVoice.loading = fetch('/api/reading/voices?file=' + encodeURIComponent(file)).then(r => r.ok ? r.json() : null).catch(() => null).then(d => {
        if (rmVoice.file !== file) return;
        rmVoice.loading = null;
        rmVoice.lines = d && Array.isArray(d.lines) ? d.lines : [];
        if (rmVoice.lines.length && rmState.part && rmState.part.file === file) rmFillExtraActions(rmState.part);
      });
    }
    // The chapter's sentences of one audiobook, from its first: a chapter is read by one, but a
    // sentence of the next volume at its end plays no more than its own
    function rmVoiceRun() {
      const lines = rmVoice.lines || [];
      const file = lines.length ? lines[0].voice.file : '';
      return { file, lines: lines.filter(l => l.voice.file === file) };
    }
    function rmVoiceButton(part) {
      if (!part || rmVoice.file !== part.file || !rmVoice.lines || !rmVoice.lines.length || typeof audioIcon !== 'function') return '';
      const run = rmVoiceRun();
      const rows = [...new Set(run.lines.flatMap(l => l.voice.rows))];
      const label = esc(t('player_book'));
      return `<button type="button" class="sq-btn audio-play rm-topbar-play rm-voice-play" data-audio-media="audio" data-audio-file="${esc(encodeURIComponent(run.file))}" data-audio-row="${rows[0]}" data-audio-book="${rows.join(',')}" data-continuous="0" aria-label="${label}" title="${label}">${audioIcon('play')}</button>`;
    }
    // Where each sentence stands in the chapter's text, as anchors count it: found in order, each
    // after the last, a sentence the page words otherwise by a piece of 8 characters, else left out
    function rmVoiceOffsets() {
      if (rmVoice.offsets) return rmVoice.offsets;
      const all = rmPartPlainText();
      const strip = s => (s || '').replace(/[\s　​]+/g, '');
      let from = 0;
      rmVoice.offsets = (rmVoice.lines || []).map(l => {
        const needle = strip(l.text);
        let at = needle.length >= 2 ? all.indexOf(needle, from) : -1;
        for (let i = 0; at < 0 && i + 8 <= needle.length; i += 4) {
          const k = all.indexOf(needle.slice(i, i + 8), from);
          if (k >= 0 && k - from < 4000) at = Math.max(from, k - i);
        }
        if (at < 0) return null;
        from = at + needle.length;
        return { at, len: needle.length, all };
      });
      return rmVoice.offsets;
    }
    // The first sentence on the screen: the one the place on the screen is in, else the next
    function rmVoiceFirstOnScreen() {
      const offsets = rmVoiceOffsets();
      const here = (rmReadAnchor() || {}).char_offset || 0;
      const run = new Set(rmVoiceRun().lines);
      let pick = -1;
      offsets.forEach((o, i) => {
        if (!o || !run.has(rmVoice.lines[i])) return;
        if (o.at <= here && o.at + o.len > here) pick = i;
        else if (pick < 0 && o.at >= here) pick = i;
      });
      return pick < 0 ? null : rmVoice.lines[pick].voice.rows[0];
    }
    // A sentence's text on the page as a range: in a paged chapter only on the section shown
    function rmVoiceRange(o) {
      const root = document.getElementById('rm-epub-root');
      if (!root || !o) return null;
      const paged = rmState.layout === 'paginated';
      const base = paged ? (rmState.secCharStarts[rmState.secIndex] || 0) : 0;
      if (paged && rmState.secCharLens && (o.at < base || o.at >= base + (rmState.secCharLens[rmState.secIndex] || 0))) return null;
      const loc = rmLocateAnchorOffset(root, Math.max(0, o.at - base), o.all.slice(o.at, o.at + 24));
      if (!loc) return null;
      const { nodes } = rmCollectAnchorNodes(root);
      let k = nodes.findIndex(n => n.node === loc.node);
      if (k < 0) return null;
      const range = document.createRange();
      range.setStart(loc.node, loc.rawIdx);
      let left = o.len, idx = loc.rawIdx;
      for (; k < nodes.length && left > 0; k++, idx = 0) {
        const s = nodes[k].text;
        for (; idx < s.length && left > 0; idx++) {
          if (RM_ANCHOR_WS_RE.test(s[idx])) continue;
          if (--left === 0) range.setEnd(nodes[k].node, idx + 1);
        }
      }
      return left > 0 ? null : range;
    }
    function rmVoiceUnmark() {
      if (typeof CSS !== 'undefined' && CSS.highlights) CSS.highlights.delete('rm-voice-line');
    }
    globalThis.rmVoiceUnmark = rmVoiceUnmark;
    // The audio rows of the book sentence lit for `row` (the first sentence that holds it, as
    // rmVoiceFollowRow lights it), while `player` plays this chapter's audiobook; else null
    function rmVoiceLoopRows(player, row) {
      if (!rmState.open || player !== pagePlayer || !rmVoiceOpen(rmState.part)) return null;
      const line = rmVoice.lines.find(l => l.voice.rows.includes(Number(row.rowid)));
      return line ? line.voice.rows : null;
    }
    globalThis.rmVoiceLoopRows = rmVoiceLoopRows;
    // A page the audio turns to in page view is a page turned: the footer and the saved place follow
    // it, as they follow the audio's scroll in scroll view
    function rmFollowTurn(anchor) {
      const was = rmPositionKey();
      rmRestoreAnchor(anchor);
      if (rmState.layout !== 'paginated' || rmPositionKey() === was) return;
      rmUpdateProgressUI();
      rmScheduleSaveProgress();
    }
    // The audiobook sentence playing: its book sentence lit, and brought on the screen while the
    // player follows (the page turned in paged view, as a jump to a sentence does)
    function rmVoiceFollowRow(rowid, shouldFollow, setScrollGuard) {
      const i = (rmVoice.lines || []).findIndex(l => l.voice.rows.includes(Number(rowid)));
      const o = i < 0 ? null : rmVoiceOffsets()[i];
      if (!o) { rmVoiceUnmark(); return null; }
      let range = rmVoiceRange(o);
      const sc = rmScrollerEl();
      const vr = sc && sc.getBoundingClientRect();
      const shown = r => {
        const box = r && r.getBoundingClientRect();
        return !!box && !!vr && rmRectInViewport(box, vr, rmState.dir === 'vertical', rmState.layout === 'paginated', rmState.layout === 'paginated' || rmState.dir === 'vertical' ? 2 : rmAnchorTopPad());
      };
      // The player's 追従 in horizontal scroll, as for an audiobook: on, the sentence playing is kept in
      // the screen's middle band, so it is not left cut off at its foot; off, nothing moves but a
      // sentence that runs off the screen while the one before it was on it, in every layout (a page
      // turns to it). Vertical text scrolled across keeps its band on its side (rmVerticalFollowShift);
      // pages turn to a sentence not on the screen.
      const prev = rmVoice.lastShown;
      const across = rmState.layout !== 'paginated' && rmState.dir !== 'vertical';
      const smooth = matchMedia('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth';
      const stay = !!shouldFollow && !!range && rmFollowFresh(rowid) && shown(range);
      if (stay) shouldFollow = false;
      if (shouldFollow && across && range && sc) {
        if (audioFollowNeeds(range, sc) !== null) {
          if (typeof setScrollGuard === 'function') setScrollGuard();
          audioFollowScroll(range, sc, smooth);
          range = rmVoiceRange(o);
        }
      } else if (shouldFollow && rmState.layout !== 'paginated' && rmState.dir === 'vertical' && range && sc) {
        const shift = rmVerticalFollowShift(range.getBoundingClientRect(), sc);
        if (shift !== null) {
          if (typeof setScrollGuard === 'function') setScrollGuard();
          rmSetRtlDist(sc, rmGetRtlDist(sc) + shift, smooth === 'smooth');
          range = rmVoiceRange(o);
        }
      } else if (!stay && (shouldFollow || (prev != null && prev !== i && rmVoice.prevOn)) && !shown(range)) {
        if (typeof setScrollGuard === 'function') setScrollGuard();
        rmFollowTurn({ ...rmAnchorAtOffset(o.at, o.all), center: !!shouldFollow });
        range = rmVoiceRange(o);
      }
      rmVoice.lastShown = i;
      rmVoice.prevOn = shown(range);
      if (!range || typeof CSS === 'undefined' || !CSS.highlights || typeof Highlight === 'undefined') { rmVoiceUnmark(); return null; }
      CSS.highlights.set('rm-voice-line', new Highlight(range));
      return null;
    }
    // The line last played in each audiobook file, kept in this browser so a reload keeps it too
    // the 200 files played last
    const RM_AUDIO_LAST_KEY = 'aobana_audio_last';
    const rmAudioLastPlayed = {
      read() { try { return new Map(Object.entries(JSON.parse(store.get(RM_AUDIO_LAST_KEY, '{}')) || {})); } catch (e) { return new Map(); } },
      get(file) { const v = this.read().get(file); return v == null || !Number.isFinite(Number(v)) ? null : Number(v); },
      set(file, rowid) {
        const map = this.read();
        if (map.get(file) === rowid) return;
        map.delete(file);
        map.set(file, rowid);
        while (map.size > 200) map.delete(map.keys().next().value);
        store.set(RM_AUDIO_LAST_KEY, JSON.stringify(Object.fromEntries(map)));
      },
    };
    // The sentence a ▶ started on (each ▶ fetches its file anew; a pause and its resume keep it): the
    // page does not move for it while it is on the screen, the bands take over from the next one
    let rmFollowStart = { file: null, rowid: null };
    function rmFollowFresh(rowid) {
      const start = rmFollowStart.rowid;
      if (start == null || typeof pagePlayer === 'undefined' || !pagePlayer || pagePlayer.file !== rmFollowStart.file) return false;
      if (start === Number(rowid)) return true;
      const lines = rmState.part && rmState.part.media === 'epub' ? rmVoice.lines || [] : [];
      const line = lines.find(l => l.voice.rows.includes(start));
      return !!line && line.voice.rows.includes(Number(rowid));
    }
    // Where the top ▶ (and Space) starts while the player is closed or elsewhere: the line last played
    // while it is on the screen, else the first line on the screen with its own ▶. A line played
    // before the reader was moved away from it is not gone back to.
    function rmFirstPlayableOnScreen() {
      const part = rmState.part;
      const sc = rmScrollerEl();
      if (!sc) return null;
      const vr = sc.getBoundingClientRect(), vertical = rmState.dir === 'vertical', paginated = rmState.layout === 'paginated';
      const topPad = (!paginated && !vertical) ? rmAnchorTopPad() : 2;
      const onScreen = box => rmRectInViewport(box, vr, vertical, paginated, topPad);
      if (part && part.media === 'epub') {
        const last = rmVoice.lines?.length ? rmAudioLastPlayed.get(rmVoiceRun().file) : null;
        const i = last == null ? -1 : rmVoiceRun().lines.findIndex(l => l.voice.rows.includes(last));
        const line = i < 0 ? null : rmVoiceRun().lines[i];
        const o = line ? rmVoiceOffsets()[rmVoice.lines.indexOf(line)] : null;
        const range = o ? rmVoiceRange(o) : null;
        return range && onScreen(range.getBoundingClientRect()) ? last : rmVoiceFirstOnScreen();
      }
      const root = document.getElementById('rm-epub-root');
      if (!root) return null;
      const last = part && part.book ? rmAudioLastPlayed.get(part.book) : null;
      const lastLine = last == null ? null : root.querySelector(`.audiobook-line[data-rowid="${CSS.escape(String(last))}"]`);
      if (lastLine && lastLine.querySelector('.audio-play[data-audio-row]') && onScreen(lastLine.getBoundingClientRect())) return String(last);
      for (const btn of root.querySelectorAll('.audiobook-line .audio-play[data-audio-row], .custom-line .audio-play[data-audio-row]')) {
        const line = btn.closest('.audiobook-line, .custom-line');
        if (rmRectInViewport(line.getBoundingClientRect(), vr, vertical, paginated, topPad)) return btn.dataset.audioRow;
      }
      return null;
    }
    // Another chapter stops the one playing: its lines are no longer on the screen to follow. The
    // whole book's turning to its next chapter is no such change (rmState.audioTurning).
    function rmAudioPartWillChange(nextItem) {
      const part = rmState.part;
      if (part && part.media === 'epub' && nextItem && nextItem.file !== part.file && typeof pagePlayer !== 'undefined' && pagePlayer
        && pagePlayer.state !== 'closed' && pagePlayer.fromTop && rmVoice.lines?.length && pagePlayer.file?.file === rmVoiceRun().file) {
        pagePlayer.close();
        rmVoiceUnmark();
        return;
      }
      if (rmState.audioTurning || !part || part.media !== 'audio' || !nextItem || nextItem.file === part.file) return;
      if (rmAudioPlayingBook(part)) pagePlayer.close();
    }
    // A sentence of another chapter of the book playing: the reader turns to that chapter while the
    // player follows, or while the sentence before it was on the screen. True while it turns.
    function rmAudioTurnTo(go) {
      const row = typeof pagePlayer !== 'undefined' && pagePlayer ? pagePlayer.row : null;
      const book = row && pagePlayer.file?.file;
      if (!book) return false;
      const index = rmState.files.findIndex(f => f.book === book && f.file === book + String.fromCharCode(92) + row.section);
      if (index < 0 || index === rmState.partIndex) return false;
      if (!go || rmState.audioTurning) return !!rmState.audioTurning;
      rmState.audioTurning = true;
      rmLoadPart(index, {}).finally(() => {
        rmState.audioTurning = false;
        const now = pagePlayer.row;
        if (now && pagePlayer.state !== 'closed') rmAudioFollowRow(now.rowid, true);
      });
      return true;
    }
    // The top bar's ▶ at the end of a volume: the next volume's first chapter, played on
    function rmAudioBookEnded(file) {
      if (!isReadingModeOpen() || !rmState.files) return;
      let index = -1;
      for (let i = rmState.files.length - 1; i >= 0 && rmState.files[i].book !== file; i--) index = i;
      if (index < 0 || !rmState.files.some(f => f.book === file)) return;
      rmState.audioTurning = true;
      rmLoadPart(index, {}).then(() => {
        document.querySelector('#rm-extra-actions .rm-topbar-play')?.click();
      }).finally(() => { rmState.audioTurning = false; });
    }
    // Follow the sentence playing: marked, and scrolled to the middle while the player follows; with
    // follow off, a sentence that runs off the screen while the one before it was on screen turns the
    // page, as a reader following along would scroll
    let rmAudioLastLine = null;
    function rmAudioLineShown(el, area) {
      if (!el || !el.isConnected || !area) return false;
      const r = el.getBoundingClientRect();
      return r.height > 0 && r.top >= area.top - 2 && r.bottom <= area.bottom + 2;
    }
    // Where each sentence of an audiobook's chapter starts in its text, as anchors count it: page view
    // and vertical text bring a sentence on by its place, as a paired book's are (rmVoiceFollowRow)
    function rmAudioLineOffsets() {
      const part = rmState.part, paged = rmState.layout === 'paginated' && rmState.sections.length;
      const key = (paged ? 'p' : 's') + rmState.sections.length;
      if (part.audioOffsets && part.audioOffsets.key === key) return part.audioOffsets.map;
      const map = new Map();
      const bodies = paged ? rmState.sections.map(html => rmParseSafeDoc(html || '').body) : [document.getElementById('rm-epub-root')];
      let base = 0;
      for (const body of bodies) {
        if (!body) continue;
        const { nodes, total } = rmCollectAnchorNodes(body);
        let k = 0;
        for (const el of body.querySelectorAll('.audiobook-line[data-rowid]')) {
          while (k < nodes.length && !el.contains(nodes[k].node) && (el.compareDocumentPosition(nodes[k].node) & Node.DOCUMENT_POSITION_PRECEDING)) k++;
          if (k < nodes.length && el.contains(nodes[k].node)) map.set(Number(el.dataset.rowid), base + nodes[k].cumStart);
        }
        base += total;
      }
      part.audioOffsets = { key, map };
      return map;
    }
    // Vertical text scrolled across: audioFollowNeeds's band on its side, from a fifth to two thirds of
    // the width from the right edge; a sentence outside it has its start put a third of the way in
    function rmVerticalFollowShift(r, sc) {
      const vr = sc.getBoundingClientRect(), w = vr.width;
      if (!r || !(r.width > 0) || w <= 0) return null;
      if (vr.right - r.right >= w * 0.2 && vr.right - r.left <= w * 0.66) return null;
      const shift = (vr.right - w / 3) - r.right;
      return Math.abs(shift) < 2 ? null : shift;
    }
    // Page view and vertical text: the sentence playing marked; while the player follows, a sentence
    // not wholly on the screen is brought on (mid-screen in vertical text, its page in page view); with
    // follow off, one that runs off the screen while the one before it was on turns the page
    let rmAudioPrevOn = false;
    function rmAudioFollowAt(dlg, rowid, at, shouldFollow, setScrollGuard) {
      const sc = rmScrollerEl();
      const find = () => dlg.querySelector(`.audiobook-line[data-rowid="${CSS.escape(String(rowid))}"]`);
      // As a paired book's sentence: its middle on the page in page view, any of it in vertical text
      // (its mark reaches past the column's edge, so it never lies wholly inside)
      const shown = el => !!el && !!sc && rmRectInViewport(el.getBoundingClientRect(), sc.getBoundingClientRect(), rmState.dir === 'vertical', rmState.layout === 'paginated', 2);
      let line = find();
      const prev = rmAudioLastLine;
      if (shouldFollow && line && rmFollowFresh(rowid) && shown(line)) shouldFollow = false;
      if (shouldFollow && line && sc && rmState.layout !== 'paginated' && rmState.dir === 'vertical') {
        const shift = rmVerticalFollowShift(line.getBoundingClientRect(), sc);
        if (shift !== null) {
          if (typeof setScrollGuard === 'function') setScrollGuard();
          rmSetRtlDist(sc, rmGetRtlDist(sc) + shift, !motionOff());
        }
      } else if (!shown(line) && (shouldFollow || (prev && prev.isConnected && prev !== line && rmAudioPrevOn))) {
        if (typeof setScrollGuard === 'function') setScrollGuard();
        rmFollowTurn({ ...rmAnchorAtOffset(at, rmPartPlainText()), center: !!shouldFollow });
        line = find();
      }
      rmAudioLastLine = line;
      rmAudioPrevOn = shown(line);
      if (line) line.classList.add('audio-playing');
      return line;
    }
    function rmAudioFollowRow(rowid, shouldFollow, setScrollGuard) {
      const dlg = document.getElementById('reading-mode');
      if (!dlg || dlg.hidden) return null;
      const heard = typeof pagePlayer !== 'undefined' && pagePlayer ? pagePlayer.file?.file : '';
      if (heard && rowid != null) rmAudioLastPlayed.set(heard, Number(rowid));
      if (heard && pagePlayer.file !== rmFollowStart.file) rmFollowStart = { file: pagePlayer.file, rowid: Number(rowid) };
      if (rmState.part && rmState.part.media === 'epub') return rmVoiceFollowRow(rowid, shouldFollow, setScrollGuard);
      if (rmState.part && rmState.part.media === 'audio' && (rmState.layout === 'paginated' || rmState.dir === 'vertical')) {
        const at = rmAudioLineOffsets().get(Number(rowid));
        if (at != null) return rmAudioFollowAt(dlg, rowid, at, shouldFollow, setScrollGuard);
      }
      const line = dlg.querySelector(`.audiobook-line[data-rowid="${CSS.escape(String(rowid))}"]`);
      const prev = rmAudioLastLine;
      const sc = rmScrollerEl();
      const area = sc && sc.getBoundingClientRect();
      if (!line) {
        if (!rmAudioTurnTo(shouldFollow || rmAudioLineShown(prev, area))) rmAudioLastLine = null;
        return null;
      }
      rmAudioLastLine = line;
      line.classList.add('audio-playing');
      const turn = !shouldFollow && prev && prev !== line && rmAudioLineShown(prev, area);
      if (!shouldFollow && !turn) return line;
      if (turn && rmAudioLineShown(line, area)) return line;
      if (shouldFollow && rmFollowFresh(rowid) && rmAudioLineShown(line, area)) return line;
      const smooth = matchMedia('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth';
      // Across the page in horizontal text, by bands (core.js audioFollowScroll); vertical text keeps the middle
      if (shouldFollow && sc && rmState.dir !== 'vertical') {
        if (audioFollowNeeds(line, sc) === null) return line;
        if (typeof setScrollGuard === 'function') setScrollGuard();
        audioFollowScroll(line, sc, smooth);
        return line;
      }
      if (typeof setScrollGuard === 'function') setScrollGuard();
      if (shouldFollow || !sc) line.scrollIntoView({ block: 'center', behavior: smooth });
      else {
        const pad = parseFloat(getComputedStyle(line).lineHeight) || 24;
        sc.scrollBy({ top: line.getBoundingClientRect().top - area.top - pad, behavior: smooth });
      }
      return line;
    }
    // ← and → step the audio a sentence back or on, Space plays and pauses; with
    // nothing of this book playing, → starts at the first sentence from the top of the screen down.
    // A book without its audio keeps the reader's own keys.
    // A paired book's audio while the player is open on it, playing or paused, whichever ▶ started it
    function rmVoiceOpen(part) {
      return !!part && part.media === 'epub' && !!rmVoice.lines?.length && typeof pagePlayer !== 'undefined' && !!pagePlayer
        && ['playing', 'loading', 'paused'].includes(pagePlayer.state) && pagePlayer.file?.file === rmVoiceRun().file;
    }
    // The audio a ▶ started is followed where it plays after the page is laid out again: the place
    // kept when the player's bar docked was from before the ▶, and put back it turned a paged book
    // back from the sentence playing
    // The sentence playing, or paused on, marked again once a setting has laid the page out anew: the
    // new page's text carries no mark until the next sentence sets one. The page moves to it only
    // while the player follows and plays.
    function rmRemarkPlaying() {
      if (typeof pagePlayer === 'undefined' || !pagePlayer || !pagePlayer.row || pagePlayer.file?.media !== 'audio') return;
      if (!['playing', 'loading', 'paused'].includes(pagePlayer.state) || !isReadingModeOpen()) return;
      rmAudioFollowRow(pagePlayer.row.rowid, pagePlayer.follow && !pagePlayer.fullscreen && pagePlayer.state !== 'paused');
    }
    // While the player plays and follows a sentence of the chapter shown, a page laid out again (its
    // bar docking as a ▶ starts) is put at that sentence, not first at the place kept before: page
    // view at the sentence's page, a scroll left where it is for the follow. Else null.
    function rmFollowPlace() {
      if (typeof pagePlayer === 'undefined' || !pagePlayer || !pagePlayer.row || !pagePlayer.follow || pagePlayer.fullscreen) return null;
      if (!['playing', 'loading'].includes(pagePlayer.state) || pagePlayer.file?.media !== 'audio') return null;
      const part = rmState.part, rowid = Number(pagePlayer.row.rowid), paged = rmState.layout === 'paginated';
      if (part && part.media === 'epub') {
        if (!rmVoice.lines?.length || pagePlayer.file.file !== rmVoiceRun().file) return null;
        const i = rmVoice.lines.findIndex(l => l.voice.rows.includes(rowid));
        const o = i < 0 ? null : rmVoiceOffsets()[i];
        return o ? { anchor: paged ? rmAnchorAtOffset(o.at, o.all) : null } : null;
      }
      if (!part || part.media !== 'audio') return null;
      if (!paged && rmState.dir !== 'vertical') return document.querySelector(`#rm-epub-root .audiobook-line[data-rowid="${rowid}"]`) ? { anchor: null } : null;
      const at = rmAudioLineOffsets().get(rowid);
      return at == null ? null : { anchor: paged ? rmAnchorAtOffset(at, rmPartPlainText()) : null };
    }
    function rmFollowPlaying() {
      if (typeof pagePlayer === 'undefined' || !pagePlayer || !pagePlayer.row || !pagePlayer.follow || pagePlayer.fullscreen) return;
      if (['playing', 'loading'].includes(pagePlayer.state) && pagePlayer.file?.media === 'audio') rmAudioFollowRow(pagePlayer.row.rowid, true);
    }
    function rmAudioKey(e) {
      const part = rmState.part;
      const paired = !!part && part.media === 'epub' && !!rmVoice.lines?.length;
      if ((!paired && !rmAudioHeard(part)) || typeof pagePlayer === 'undefined' || !pagePlayer) return false;
      // A and D are ← and → here too, as they are for the pages
      const key = { a: 'ArrowLeft', A: 'ArrowLeft', d: 'ArrowRight', D: 'ArrowRight' }[e.key] || e.key;
      if (key !== 'ArrowLeft' && key !== 'ArrowRight' && key !== ' ') return false;
      if (e.altKey || e.ctrlKey || e.metaKey || e.shiftKey) return false;
      // The player open on this book: Space, ← and → are the audio's, and the page follows the sentence
      const open = paired ? rmVoiceOpen(part)
        : rmAudioPlayingBook(part) && ['playing', 'loading', 'paused'].includes(pagePlayer.state);
      if (open) {
        if (e.repeat) return true;
        if (key === ' ') pagePlayer.toggle();
        else {
          if (typeof audioFollowOn === 'function') audioFollowOn();
          // On the way the page turns on: → in horizontal text, ← in vertical
          if (key === (rmState.dir === 'vertical' ? 'ArrowLeft' : 'ArrowRight')) pagePlayer.next(undefined, true, true);
          else pagePlayer.previous();
        }
        return true;
      }
      // Closed (its ✕): ← and → turn pages as in any book, and Space starts the audio where the top
      // bar's ▶ does: the line last played while it is on the screen, else the screen's first sentence
      const top = key === ' ' && document.querySelector('#rm-extra-actions .rm-topbar-play');
      if (!top) return false;
      if (!e.repeat) top.click();
      return true;
    }
