    const RM_BOOKMARKS_MAX = 100;

    function rmWorkBookmarks(work = rmState.work) {
      if (!work) return [];
      if (Array.isArray(work.bookmarks)) return work.bookmarks;
      if (work.bookmark && typeof work.bookmark === 'object') return [work.bookmark];
      return [];
    }

    function rmBookmarkPlaceKey(bm) {
      if (!bm) return '';
      const sec = Number(bm.sec_index || 0), ch = Number(bm.char_offset || 0);
      const pg = rmState.media === 'manga' ? Number(bm.page || 0) : 0;
      return `${bm.file || ''}|${sec}|${ch}|${pg}`;
    }

    function rmCurrentBookmarkCandidate() {
      if (!rmState.part) return null;
      const anchor = rmReadAnchor();
      const item = rmState.files[rmState.partIndex] || {};
      const curRatio = anchor ? anchor.scroll_ratio : (rmState.media === 'manga' ? 0 : rmReadScrollRatio());
      const nextBm = {
        file: rmState.part.file,
        anchor_v: 1,
        scroll_ratio: curRatio,
        page: rmState.media === 'manga' ? ((anchor && anchor.page) || rmState.mangaPage) : (rmState.pageIndex + 1),
        char_offset: anchor ? (anchor.char_offset || 0) : Math.round((rmState.part.char_count || 0) * curRatio),
        sec_index: anchor ? (anchor.sec_index || 0) : (rmState.secIndex || 0),
        quote: anchor ? (anchor.quote || '') : '',
        label: item.title || rmState.part.file,
        created_at: Math.floor(Date.now() / 1000),
      };
      if (anchor && anchor.page_frac != null) nextBm.page_frac = anchor.page_frac;
      if (anchor && typeof anchor.edge === 'number') nextBm.edge = anchor.edge;
      return nextBm;
    }

    function rmCurrentBookmarkIndex() {
      const cand = rmCurrentBookmarkCandidate();
      if (!cand) return -1;
      const key = rmBookmarkPlaceKey(cand);
      return rmWorkBookmarks().findIndex(b => rmBookmarkPlaceKey(b) === key);
    }

    function rmFormatBookmarkPlace(bm) {
      if (!bm) return '';
      const base = bm.label || bm.file || '';
      if (rmState.media === 'manga' && bm.page) return `${base} · ${t('page_n', { n: fmt(bm.page) })}`;
      if (bm.scroll_ratio != null) return `${base} · ${Math.round((bm.scroll_ratio || 0) * 100)}%`;
      return base;
    }

    function rmUpdateBookmarkBtn() {
      const btn = document.getElementById('rm-bm-btn');
      if (!btn) return;
      const bms = rmWorkBookmarks();
      const label = bms.length ? countLabel(t('rm_bookmarks'), bms.length) : t('rm_bookmark_set');
      btn.title = label;
      btn.setAttribute('aria-label', label);
    }

    // One bookmark at a time, and the list the server answers with: another tab's bookmarks on
    // the same work stay, and a failed write leaves memory unchanged.
    async function rmSaveBookmarkDelta(delta) {
      const res = await apiPost('/api/reading/state', { media: rmState.media, folder: rmState.folder, work: delta }).catch(() => null);
      const bms = res && res.work && Array.isArray(res.work.bookmarks) ? res.work.bookmarks : null;
      if (!bms) return false;
      const work = { ...(rmState.work || {}), bookmarks: bms };
      delete work.bookmark;
      rmState.work = work;
      return true;
    }

    async function rmAddBookmarkHere() {
      const nextBm = rmCurrentBookmarkCandidate();
      if (!nextBm) return false;
      const existing = rmWorkBookmarks();
      const key = rmBookmarkPlaceKey(nextBm);
      const dupIdx = existing.findIndex(b => rmBookmarkPlaceKey(b) === key);
      if (dupIdx >= 0) {
        if (!(await rmSaveBookmarkDelta({ bookmark_remove: existing[dupIdx] }))) {
          rmToast(t('error'));
          return false;
        }
        rmUpdateBookmarkBtn();
        rmRenderToc();
        const bmMenu = document.getElementById('rm-bm-menu');
        if (bmMenu && !bmMenu.hidden) rmRenderBookmarkMenu();
        rmToast(t('rm_bookmark_deleted'));
        return false;
      }
      if (existing.length >= RM_BOOKMARKS_MAX) {
        rmToast(t('rm_bookmark_limit', { n: fmt(RM_BOOKMARKS_MAX) }));
        return false;
      }
      if (!(await rmSaveBookmarkDelta({ bookmark_add: nextBm }))) {
        rmToast(t('error'));
        return false;
      }
      rmUpdateBookmarkBtn();
      rmRenderToc();
      const bmMenu = document.getElementById('rm-bm-menu');
      if (bmMenu && !bmMenu.hidden) rmRenderBookmarkMenu();
      rmToast(`${t('rm_bookmark_saved')} ${rmFormatBookmarkPlace(nextBm)}`);
      return true;
    }

    async function rmGoBookmark(bmIdx = 0) {
      const bms = rmWorkBookmarks();
      const bm = bms[bmIdx];
      const bmMenu = document.getElementById('rm-bm-menu');
      if (bmMenu) bmMenu.hidden = true;
      if (!bm) return;
      const idx = rmState.files.findIndex(f => f.file === bm.file);
      if (idx < 0) { rmToast(t('rm_place_gone')); return; }
      const beforePos = rmCapturePos();
      if (idx !== rmState.partIndex) {
        if (!(await rmLoadPart(idx, { targetAnchor: bm.anchor_v ? bm : null, targetRatio: bm.scroll_ratio, targetPage: bm.page || 1 }))) return;
      } else if (rmState.media === 'manga') {
        rmRestoreAnchor(bm);
      } else {
        rmRestoreAnchor(bm);
        rmUpdateProgressUI();
      }
      rmPushLinkHistory(beforePos, rmCapturePos());
      saveMediaState();
      rmSaveProgressNow(false);
      rmToast(t('rm_bookmark_jumped'));
    }

    async function rmDeleteBookmark(i) {
      const bm = rmWorkBookmarks()[i];
      if (!bm) return;
      if (!(await rmSaveBookmarkDelta({ bookmark_remove: bm }))) {
        rmToast(t('error'));
        return;
      }
      rmUpdateBookmarkBtn();
      rmRenderBookmarkMenu();
      rmRenderToc();
      rmToast(t('rm_bookmark_deleted'));
    }

    function rmRenderBookmarkMenu() {
      const menu = document.getElementById('rm-bm-menu');
      if (!menu) return;
      const bms = rmWorkBookmarks();
      const here = rmCurrentBookmarkIndex() >= 0;
      const headBtn = `<div class="rm-bm-actions">
        <button type="button" class="btn ${here ? '' : 'primary'}" id="rm-bm-add-btn" onclick="rmAddBookmarkHere()">${esc(t(here ? 'rm_bookmark_remove_here' : 'rm_bookmark_add_here'))}</button>
      </div>`;
      if (!bms.length) {
        menu.innerHTML = headBtn + `<div class="rm-bm-where">${esc(t('rm_bookmark_empty'))}</div>`;
        return;
      }
      const head = rmTocCommonHead(rmState.files.map(it => it.title || it.file));
      const shortLbl = s => (head && s.startsWith(head) && s.length > head.length ? s.slice(head.length) : s);
      const rows = bms.map((bm, i) => {
        const place = rmFormatBookmarkPlace({ ...bm, label: shortLbl(bm.label || bm.file || '') });
        return `<div class="rm-bm-item" data-bm-idx="${i}">
          ${bm.name ? `<div class="rm-bm-name">${esc(bm.name)}</div>` : ''}
          <div class="rm-bm-where">${esc(place)}</div>
          <div class="rm-bm-row-actions">
            <button type="button" class="btn primary" onclick="rmGoBookmark(${i})">${esc(t('rm_bookmark_go_one'))}</button>
            <button type="button" class="btn" onclick="rmDeleteBookmark(${i})">${esc(t('rm_notes_delete'))}</button>
          </div>
        </div>`;
      }).join('');
      menu.innerHTML = headBtn + `<div class="rm-bm-list">${rows}</div>`;
    }

    function rmOnBookmarkClick() {
      rmCloseFontPopup(false);
      const notesp = document.getElementById('rm-notes-panel');
      if (notesp && !notesp.hidden && typeof rmToggleNotes === 'function') rmToggleNotes(false);
      const menu = document.getElementById('rm-bm-menu');
      if (!menu) return;
      if (!menu.hidden) {
        menu.hidden = true;
        rmResetTopbarForMode();
        return;
      }
      rmRenderBookmarkMenu();
      menu.hidden = false;
      rmSetTopbarHidden(false, 'overlay');
    }

    function rmCycleFurigana() {
      if (rmState.media === 'manga' && !rmMangaTextOnly(rmState.part)) return;
      const order = ['on', 'hover', 'off'];
      const cur = rmGetPrefs().furigana;
      const next = order[(order.indexOf(cur) + 1) % order.length];
      rmUpdatePrefs({ furigana: next });
      rmToast(`${t('rm_furi')} ${t('rm_furi_' + next)}`);
    }

    // The words every entry shares, up to a ｜ (a book's author and title), are said once in the header.
    function rmTocCommonHead(titles) {
      if (!titles.length) return '';
      let head = titles[0];
      for (const s of titles) {
        let n = 0;
        while (n < head.length && n < s.length && head[n] === s[n]) n++;
        head = head.slice(0, n);
        if (!head) return '';
      }
      const cut = head.lastIndexOf('｜');
      return cut < 0 ? '' : head.slice(0, cut + 1);
    }
    // The drawer's two tabs, 目次 and しおり; inside 目次, files (nested tree when subfolders exist) or in-file sections
    let rmTocTab = 'toc';
    let rmTocSub = 'files';
    let rmTocQuery = '';
    function rmSetTocTab(tab) {
      rmTocTab = tab === 'bm' ? 'bm' : 'toc';
      rmRenderToc();
      const list = document.getElementById('rm-toc-list');
      if (list) list.scrollTop = 0;
      if (rmTocTab === 'toc') {
        const active = list && list.querySelector('.rm-toc-item.active');
        if (active) active.scrollIntoView({ block: 'center' });
      }
    }
    function rmSetTocSub(sub) {
      rmTocSub = sub === 'sections' ? 'sections' : 'files';
      rmRenderToc();
      const list = document.getElementById('rm-toc-list');
      if (list) list.scrollTop = 0;
    }
    function rmSetTocQuery(val) {
      rmTocQuery = String(val || '');
      const list = document.getElementById('rm-toc-list');
      const itemsBox = list && list.querySelector('.rm-toc-tree-body');
      if (itemsBox) {
        itemsBox.innerHTML = rmTocFilesHtml();
      } else {
        rmRenderToc();
      }
    }
    function rmTocBuildTree(files, words) {
      const root = { name: '', folders: new Map(), items: [], count: 0, hasActive: false };
      files.forEach((it, i) => {
        const parts = Array.isArray(it.folder_parts) ? it.folder_parts : [];
        const title = it.title || it.file;
        if (words.length && !titleFilterMatch(words, ...parts.flatMap(nameFilterTexts), ...nameFilterTexts(title))) return;
        let node = root;
        const active = i === rmState.partIndex;
        if (active) node.hasActive = true;
        node.count++;
        for (const seg of parts) {
          let next = node.folders.get(seg);
          if (!next) {
            next = { name: seg, folders: new Map(), items: [], count: 0, hasActive: false };
            node.folders.set(seg, next);
          }
          next.count++;
          if (active) next.hasActive = true;
          node = next;
        }
        node.items.push({ it, i, title, active });
      });
      return root;
    }
    function rmTocRenderTree(node, expandAll, depth = 0) {
      const out = [];
      for (const child of node.folders.values()) {
        const open = expandAll || child.hasActive;
        out.push(`<details class="rm-toc-folder" style="--rm-toc-depth:${depth}"${open ? ' open' : ''}>
          <summary><span class="rm-toc-arrow" aria-hidden="true">▸</span><span class="rm-toc-folder-name">${nameHtml(child.name)}</span><span class="rm-toc-folder-n">${esc(fmt(child.count))}</span></summary>
          <div class="rm-toc-folder-body">${rmTocRenderTree(child, expandAll, depth + 1)}</div>
        </details>`);
      }
      for (const { i, title, active } of node.items) {
        out.push(`<button type="button" class="rm-toc-item ${active ? 'active' : ''}" data-idx="${i}" onclick="rmJumpToc(${i})"><span>${nameHtml(title)}</span></button>`);
      }
      return out.join('');
    }
    function rmTocFilesHtml() {
      const hasTree = rmState.files.some(it => Array.isArray(it.folder_parts) && it.folder_parts.length > 0);
      const words = titleFilterWords(rmTocQuery);
      if (hasTree) {
        const tree = rmTocBuildTree(rmState.files, words);
        return tree.count ? rmTocRenderTree(tree, !!words.length, 0) : `<div class="rm-toc-empty">${esc(t('rm_toc_no_match'))}</div>`;
      }
      const head = rmTocCommonHead(rmState.files.map(it => it.title || it.file));
      const label = s => (head && s.startsWith(head) && s.length > head.length ? s.slice(head.length) : s);
      let lastGroup = '';
      const out = [];
      rmState.files.forEach((it, i) => {
        const shown = label(it.title || it.file);
        if (words.length && !titleFilterMatch(words, ...nameFilterTexts(shown), it.book_folder)) return;
        const g = it.subtitle_group || (it.book_folder && { kind: 'book', label: it.book_folder });
        if (g && g.kind !== 'other') {
          const gName = g.kind === 'season' ? t('group_season', { n: g.order })
            : g.kind === 'movie' ? t('group_movie') : g.kind === 'ova' ? t('group_ova')
            : g.kind === 'special' ? t('group_special') : g.label;
          if (gName && gName !== lastGroup) {
            lastGroup = gName;
            out.push(`<div class="rm-toc-group">${esc(gName)}</div>`);
          }
        }
        out.push(`<button type="button" class="rm-toc-item ${i === rmState.partIndex ? 'active' : ''}" data-idx="${i}" onclick="rmJumpToc(${i})"><span>${nameHtml(shown)}</span></button>`);
      });
      return out.length ? out.join('') : `<div class="rm-toc-empty">${esc(t('rm_toc_no_match'))}</div>`;
    }
    function rmJumpHeading(member, anchorId) {
      rmToggleToc(false);
      const beforePos = rmCapturePos();
      if (rmGoToAnchorInPart(member, anchorId, true)) {
        const root = document.getElementById('rm-epub-root');
        const el = root && anchorId ? document.getElementById(anchorId) : null;
        if (el) {
          for (let p = el; p && p !== root; p = p.parentElement) {
            if (p.tagName === 'DETAILS' && !p.open) p.open = true;
          }
          if (rmState.layout === 'paginated') {
            rmMeasurePagination();
            rmGoToAnchorInPart(member, anchorId, true);
          } else {
            el.scrollIntoView({ block: 'start', behavior: 'instant' });
            rmUpdateProgressUI();
          }
        }
        rmPushLinkHistory(beforePos, rmCapturePos());
        saveMediaState();
        rmSaveProgressNow(false);
      }
    }
    function rmTocBookmarkRows(bms, label) {
      if (!bms.length) return `<div class="rm-toc-empty">${esc(t('rm_bookmark_empty'))}</div>`;
      return bms.map((bm, bi) => {
        const place = rmFormatBookmarkPlace({ ...bm, label: label(bm.label || bm.file || '') });
        const text = bm.name ? `<span class="rm-toc-bm-name">${esc(bm.name)}</span><span class="rm-toc-bm-sub">${esc(place)}</span>` : `<span>${esc(place)}</span>`;
        return `<div class="rm-toc-bm-row" data-bm-idx="${bi}">
          <button type="button" class="rm-toc-item rm-toc-bm-item" onclick="rmToggleToc(false); rmGoBookmark(${bi})">${text}</button>
          <button type="button" class="icon-btn rm-toc-bm-x" title="${esc(t('rm_bookmark_delete_one'))}" aria-label="${esc(t('rm_bookmark_delete_one'))}" onclick="rmDeleteBookmark(${bi})"><span>×</span></button>
        </div>`;
      }).join('');
    }
    function rmRenderToc() {
      const list = document.getElementById('rm-toc-list');
      if (!list) return;
      const bms = rmWorkBookmarks();
      const head = rmTocCommonHead(rmState.files.map(it => it.title || it.file));
      const label = s => (head && s.startsWith(head) && s.length > head.length ? s.slice(head.length) : s);
      document.querySelectorAll('#rm-toc-drawer .rm-drawer-tab').forEach(b => {
        const on = b.dataset.tocTab === rmTocTab;
        b.classList.toggle('active', on);
        b.setAttribute('aria-selected', on ? 'true' : 'false');
      });
      const n = document.getElementById('rm-toc-bm-n');
      if (n) n.textContent = bms.length ? fmt(bms.length) : '';
      if (rmTocTab === 'bm') {
        list.innerHTML = rmTocBookmarkRows(bms, label);
        return;
      }
      const headings = (rmState.part && Array.isArray(rmState.part.toc_headings)) ? rmState.part.toc_headings : [];
      if (!headings.length && rmTocSub === 'sections') rmTocSub = 'files';
      const subBar = headings.length ? `<div class="rm-toc-sub"><div class="seg seg-fit">
        <button type="button" class="seg-btn ${rmTocSub === 'files' ? 'active' : ''}" onclick="rmSetTocSub('files')">${esc(t('rm_toc_files'))}</button>
        <button type="button" class="seg-btn ${rmTocSub === 'sections' ? 'active' : ''}" onclick="rmSetTocSub('sections')">${esc(countLabel(t('rm_toc_sections'), headings.length))}</button>
      </div></div>` : '';
      if (rmTocSub === 'sections' && headings.length) {
        list.innerHTML = subBar + headings.map(h =>
          `<button type="button" class="rm-toc-item rm-toc-heading-item${h.sub ? ' rm-toc-sub-item' : ''}" onclick="rmJumpHeading('${esc(h.member || '')}', '${esc(h.id || '')}')"><span>${esc(h.label)}</span></button>`
        ).join('');
        return;
      }
      const filterBar = rmState.files.length >= 20 ? `<div class="rm-toc-filter-wrap">
        <input type="text" id="rm-toc-filter" class="folder-filter rm-toc-filter" placeholder="${esc(t('rm_toc_filter'))}" value="${esc(rmTocQuery)}" autocomplete="off" spellcheck="false" oninput="if(!isComposing)rmSetTocQuery(this.value)">
      </div>` : '';
      list.innerHTML = subBar + filterBar + `<div class="rm-toc-tree-body">${rmTocFilesHtml()}</div>`;
      const fInput = document.getElementById('rm-toc-filter');
      if (fInput) {
        fInput.addEventListener('compositionstart', () => { isComposing = true; });
        fInput.addEventListener('compositionend', () => { isComposing = false; rmSetTocQuery(fInput.value); });
      }
    }
    function rmHighlightToc() {
      document.querySelectorAll('#rm-toc-list .rm-toc-item[data-idx]').forEach(el => {
        el.classList.toggle('active', Number(el.dataset.idx) === rmState.partIndex);
      });
    }
    async function rmJumpToc(idx) {
      rmToggleToc(false);
      if (idx < 0 || idx >= rmState.files.length) return;
      const beforePos = rmCapturePos();
      if (!(await rmLoadPart(idx, {}))) return;
      rmPushLinkHistory(beforePos, rmCapturePos());
      saveMediaState();
      rmSaveProgressNow(false);
    }
    function rmToggleToc(force) {
      const el = document.getElementById('rm-toc-drawer');
      if (!el) return;
      const show = force === undefined ? el.hidden : !!force;
      el.hidden = !show;
      if (show) {
        rmCloseFontPopup(false);
        const setp = document.getElementById('rm-settings-panel');
        if (setp) setp.hidden = true;
        const notesp = document.getElementById('rm-notes-panel');
        if (notesp) notesp.hidden = true;
        const searchp = document.getElementById('rm-search-panel');
        if (searchp) searchp.hidden = true;
        const bmMenu = document.getElementById('rm-bm-menu');
        if (bmMenu) bmMenu.hidden = true;
        rmRenderToc();
        rmSetTopbarHidden(false, 'overlay');
        const active = el.querySelector('.rm-toc-item.active');
        if (active) active.scrollIntoView({ block: 'center' });
      } else {
        rmResetTopbarForMode();
        rmFocusStage();
      }
    }

    // Quit from 表示設定's menu, the top bar's two choices: the panel closes and the place is saved
    // first, so the next start opens Reading mode as a reader would, without the panel. Quit shows
    // the page saying Aobana has quit; keep tabs leaves this tab on the reader (app.js quitAobana).
    async function rmQuitFromReader(e, keep) {
      rmToggleSettings(false);
      if (typeof rmSaveProgressNow === 'function') rmSaveProgressNow(true);
      if (typeof rmFlushLivePrefs === 'function') rmFlushLivePrefs(true);
      await quitAobana(e, !!keep, true);
    }

    function rmToggleSettings(force) {
      const el = document.getElementById('rm-settings-panel');
      if (!el) return;
      const show = force === undefined ? el.hidden : !!force;
      el.hidden = !show;
      if (show) {
        const toc = document.getElementById('rm-toc-drawer');
        if (toc) toc.hidden = true;
        const notesp = document.getElementById('rm-notes-panel');
        if (notesp) notesp.hidden = true;
        const searchp = document.getElementById('rm-search-panel');
        if (searchp) searchp.hidden = true;
        const bmMenu = document.getElementById('rm-bm-menu');
        if (bmMenu) bmMenu.hidden = true;
        rmSetTopbarHidden(false, 'overlay');
        rmRenderSettingsPanel();
      } else {
        rmCloseFontPopup(false);
        rmResetTopbarForMode();
        rmFocusStage();
      }
    }

    function rmPadRowHtml(axis, p) {
      const key = axis === 'x' ? 'pad_x_px' : 'pad_y_px';
      const val = rmPadPx(p, axis);
      return `<div class="rm-set-row">
            <span class="rm-set-label">${esc(t(axis === 'x' ? 'rm_pad_x' : 'rm_pad_y'))}</span>
            <div class="rm-range-row">
              <input type="range" min="0" max="72" step="1" value="${val}" oninput="rmLiveRangePref('${key}', Number(this.value), this.nextElementSibling, this.value + 'px')" onchange="rmUpdatePrefs({${key}:Number(this.value)}, {rebuildSettings:false, endDrag:true})">
              <span class="rm-range-val">${val}px</span>
            </div>
          </div>`;
    }

    function rmRenderSettingsPanel() {
      const card = document.getElementById('rm-settings-card');
      if (!card) return;
      const prevBody = card.querySelector('.rm-settings-body');
      const prevScroll = prevBody ? prevBody.scrollTop : 0;
      const p = rmGetPrefs();
      const w = rmState.work || {};
      const dirVal = p.writing_mode || 'auto';
      const layoutVal = rmState.layout;
      const themes = [
        ['app', t('rm_theme_app')], ['haze', t('theme_haze')], ['paper', t('theme_paper')],
        ['sepia', t('rm_theme_sepia')], ['night', t('theme_night')], ['midnight', t('theme_midnight')],
      ];
      const isManga = rmState.media === 'manga';
      const mangaText = isManga && rmMangaTextOnly(rmState.part);
      const isSubs = rmState.media === 'subs';
      const fixed = rmFixedPrefs();
      // Page turns exist in page view and in a manga's single pages, never in its strip.
      const pageTurns = isManga
        ? !mangaText && p.manga_layout !== 'strip' && !(rmState.part && rmState.part.source === 'db')
        : layoutVal === 'paginated';
      card.innerHTML = `
        <div class="rm-drawer-head">
          <span>${esc(t('rm_settings'))}</span>
          <span class="rm-drawer-head-btns">
            <div class="dd quit-dd rm-quit-dd">
              <button type="button" class="sq-btn dd-btn rm-quit-btn" onclick="toggleQuitMenu(event)" aria-haspopup="menu" aria-expanded="false" title="${esc(t('quit_app'))}" aria-label="${esc(t('quit_app'))}"><svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3v8"/><path d="M6.3 6.8a8 8 0 1 0 11.4 0"/></svg></button>
              <div class="dd-menu" role="menu">
                <button type="button" class="dd-item quit-item" role="menuitem" onclick="rmQuitFromReader(event, false)"><svg class="dd-ico" viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3v8"/><path d="M6.3 6.8a8 8 0 1 0 11.4 0"/></svg><span>${esc(t('quit_app'))}</span></button>
                <button type="button" class="dd-item quit-item" role="menuitem" onclick="rmQuitFromReader(event, true)"><svg class="dd-ico" viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M10 9v6M14 9v6"/></svg><span>${esc(t('quit_keep_tabs'))}</span></button>
                <div class="quit-note" role="status" hidden></div>
              </div>
            </div>
            <button type="button" class="sq-btn" onclick="rmToggleSettings(false)" aria-label="${esc(t('close'))}">✕</button>
          </span>
        </div>
        <div class="rm-settings-body">
          ${!isManga ? `${fixed.writing_mode ? '' : `
          <div class="rm-set-row">
            <span class="rm-set-label">${esc(t('rm_dir'))}</span>
            <div class="seg seg-fit">
              <button type="button" class="seg-btn ${dirVal === 'auto' ? 'active' : ''}" onclick="rmSetDir('auto')">${esc(t('rm_dir_auto'))}</button>
              <button type="button" class="seg-btn ${dirVal === 'vertical' ? 'active' : ''}" onclick="rmSetDir('vertical')">${esc(t('rm_dir_vertical'))}</button>
              <button type="button" class="seg-btn ${dirVal === 'horizontal' ? 'active' : ''}" onclick="rmSetDir('horizontal')">${esc(t('rm_dir_horizontal'))}</button>
            </div>
          </div>`}${fixed.layout ? '' : `
          <div class="rm-set-row">
            <span class="rm-set-label">${esc(t('rm_layout'))}</span>
            <div class="seg seg-fit">
              <button type="button" class="seg-btn ${layoutVal === 'paginated' ? 'active' : ''}" onclick="rmSetLayout('paginated')">${esc(t('rm_layout_paginated'))}</button>
              <button type="button" class="seg-btn ${layoutVal === 'continuous' ? 'active' : ''}" onclick="rmSetLayout('continuous')">${esc(t('rm_layout_continuous'))}</button>
            </div>
          </div>`}` : mangaText ? `
          <div class="rm-set-row">
            <span class="rm-set-label">${esc(t('rm_dir'))}</span>
            <div class="seg seg-fit">
              <button type="button" class="seg-btn ${rmMangaTextVertical(p) ? 'active' : ''}" onclick="rmUpdatePrefs({writing_mode:'vertical'})">${esc(t('rm_dir_vertical'))}</button>
              <button type="button" class="seg-btn ${rmMangaTextVertical(p) ? '' : 'active'}" onclick="rmUpdatePrefs({writing_mode:'horizontal'})">${esc(t('rm_dir_horizontal'))}</button>
            </div>
          </div>` : `
          <div class="rm-set-row">
            <span class="rm-set-label">${esc(t('rm_manga_layout'))}</span>
            <div class="seg seg-fit">
              <button type="button" class="seg-btn ${p.manga_layout === 'single' ? 'active' : ''}" onclick="rmUpdatePrefs({manga_layout:'single'})">${esc(t('rm_manga_single'))}</button>
              <button type="button" class="seg-btn ${p.manga_layout === 'strip' ? 'active' : ''}" onclick="rmUpdatePrefs({manga_layout:'strip'})">${esc(t('rm_manga_strip'))}</button>
            </div>
          </div>
          ${!mangaText ? `
          <div class="rm-set-row">
            <span class="rm-set-label">${esc(t('rm_manga_boxes'))}</span>
            <div class="seg seg-fit">
              <button type="button" class="seg-btn ${p.manga_boxes === 'hover' ? 'active' : ''}" onclick="rmUpdatePrefs({manga_boxes:'hover'})">${esc(t('rm_manga_boxes_hover'))}</button>
              <button type="button" class="seg-btn ${p.manga_boxes === 'always' ? 'active' : ''}" onclick="rmUpdatePrefs({manga_boxes:'always'})">${esc(t('rm_manga_boxes_always'))}</button>
              <button type="button" class="seg-btn ${p.manga_boxes === 'off' ? 'active' : ''}" onclick="rmUpdatePrefs({manga_boxes:'off'})">${esc(t('rm_manga_boxes_off'))}</button>
            </div>
          </div>
          <div class="rm-set-row">
            <span class="rm-set-label">${esc(t('rm_font'))}</span>
            ${rmFontSelectHtml(p.font_family, 'reader')}
          </div>
          ${p.manga_layout === 'strip' ? `
          <div class="rm-set-row">
            <span class="rm-set-label">${esc(t('rm_image_scale'))}</span>
            <div class="rm-range-row">
              <input type="range" min="25" max="100" step="5" value="${p.image_scale || 80}" oninput="rmLiveRangePref('image_scale', Number(this.value), this.nextElementSibling, this.value + '%')" onchange="rmUpdatePrefs({image_scale:Number(this.value)}, {rebuildSettings:false, endDrag:true})">
              <span class="rm-range-val">${p.image_scale || 80}%</span>
            </div>
          </div>` : ''}` : ''}`}
          <div class="rm-set-row">
            <span class="rm-set-label">${esc(t('rm_theme'))}</span>
            <div class="rm-theme-grid">${themes.map(([v, lbl]) =>
              `<button type="button" class="btn rm-theme-chip ${p.theme === v ? 'active' : ''}" onclick="rmUpdatePrefs({theme:'${v}'})">${esc(lbl)}</button>`
            ).join('')}</div>
          </div>
          ${!isManga || mangaText ? `
          <div class="rm-set-row">
            <span class="rm-set-label">${esc(t('rm_furi'))}</span>
            <div class="seg seg-fit">
              <button type="button" class="seg-btn ${p.furigana === 'on' ? 'active' : ''}" onclick="rmUpdatePrefs({furigana:'on'})">${esc(t('rm_furi_on'))}</button>
              <button type="button" class="seg-btn ${p.furigana === 'hover' ? 'active' : ''}" onclick="rmUpdatePrefs({furigana:'hover'})">${esc(t('rm_furi_hover'))}</button>
              <button type="button" class="seg-btn ${p.furigana === 'off' ? 'active' : ''}" onclick="rmUpdatePrefs({furigana:'off'})">${esc(t('rm_furi_off'))}</button>
            </div>
          </div>
          <div class="rm-set-row">
            <span class="rm-set-label">${esc(t('rm_font'))}</span>
            ${rmFontSelectHtml(p.font_family, 'reader')}
          </div>
          <div class="rm-set-row">
            <span class="rm-set-label">${esc(t('rm_font_weight'))}</span>
            <div class="rm-range-row">
              <input type="range" min="200" max="900" step="100" value="${p.font_weight || 400}" oninput="rmLiveRangePref('font_weight', Number(this.value), this.nextElementSibling, this.value)" onchange="rmUpdatePrefs({font_weight:Number(this.value)}, {rebuildSettings:false, endDrag:true})">
              <span class="rm-range-val">${p.font_weight || 400}</span>
            </div>
          </div>
          <div class="rm-set-row">
            <span class="rm-set-label">${esc(t('rm_font_size'))}</span>
            <div class="rm-range-row">
              <input type="range" min="8" max="72" step="1" value="${p.font_size}" oninput="rmLiveRangePref('font_size', Number(this.value), this.nextElementSibling, this.value + 'px')" onchange="rmUpdatePrefs({font_size:Number(this.value)}, {rebuildSettings:false, endDrag:true})">
              <span class="rm-range-val">${p.font_size}px</span>
            </div>
          </div>
          <div class="rm-set-row">
            <span class="rm-set-label">${esc(t('rm_line_height'))}</span>
            <div class="rm-range-row">
              <input type="range" min="1" max="2.6" step="0.05" value="${p.line_height}" oninput="rmLiveRangePref('line_height', Number(this.value), this.nextElementSibling, Number(this.value).toFixed(2))" onchange="rmUpdatePrefs({line_height:Number(this.value)}, {rebuildSettings:false, endDrag:true})">
              <span class="rm-range-val">${Number(p.line_height).toFixed(2)}</span>
            </div>
          </div>
          ${rmParaSpaceShown() ? `
          <div class="rm-set-row">
            <span class="rm-set-label">${esc(rmParaSpaceLabel())}</span>
            <div class="rm-range-row">
              <input type="range" min="0" max="1" step="0.01" value="${p.para_space}" oninput="rmLiveRangePref('para_space', Number(this.value), this.nextElementSibling, Number(this.value).toFixed(2) + 'lh')" onchange="rmUpdatePrefs({para_space:Number(this.value)}, {rebuildSettings:false, endDrag:true})">
              <span class="rm-range-val">${Number(p.para_space).toFixed(2)}lh</span>
            </div>
          </div>` : ''}
          ${layoutVal === 'continuous' || mangaText ? (() => {
            const vertScroll = mangaText ? rmMangaTextVertical(p) : rmState.dir === 'vertical';
            // A scroll shows the one margin that goes with the size shown: 左右 under the width, 上下 under the height
            const sKey = vertScroll ? 'scroll_height_pct' : 'scroll_width_pct';
            const sVal = vertScroll ? (p.scroll_height_pct || 85) : (p.scroll_width_pct || 75);
            return `<div class="rm-set-row">
            <span class="rm-set-label">${esc(t(vertScroll ? 'rm_max_height' : 'rm_max_width'))}</span>
            <div class="rm-range-row">
              <input type="range" min="10" max="100" step="1" value="${sVal}" oninput="rmLiveRangePref('${sKey}', Number(this.value), this.nextElementSibling, this.value + '%')" onchange="rmUpdatePrefs({${sKey}:Number(this.value)}, {rebuildSettings:false, endDrag:true})">
              <span class="rm-range-val">${sVal}%</span>
            </div>
          </div>${rmPadRowHtml(vertScroll ? 'y' : 'x', p)}`;
          })() : `<div class="rm-set-row">
            <span class="rm-set-label">${esc(t('rm_max_width'))}</span>
            <div class="rm-range-row">
              <input type="range" min="10" max="100" step="1" value="${p.width_pct || 75}" oninput="rmLiveRangePref('width_pct', Number(this.value), this.nextElementSibling, this.value + '%')" onchange="rmUpdatePrefs({width_pct:Number(this.value)}, {rebuildSettings:false, endDrag:true})">
              <span class="rm-range-val">${p.width_pct || 75}%</span>
            </div>
          </div>
          ${fixed.writing_mode === 'horizontal' ? '' : `<div class="rm-set-row">
            <span class="rm-set-label">${esc(t('rm_max_height'))}</span>
            <div class="rm-range-row">
              <input type="range" min="10" max="100" step="1" value="${p.height_pct || 85}" oninput="rmLiveRangePref('height_pct', Number(this.value), this.nextElementSibling, this.value + '%')" onchange="rmUpdatePrefs({height_pct:Number(this.value)}, {rebuildSettings:false, endDrag:true})">
              <span class="rm-range-val">${p.height_pct || 85}%</span>
            </div>
          </div>`}${rmPadRowHtml('x', p)}${fixed.writing_mode === 'horizontal' ? '' : rmPadRowHtml('y', p)}`}
          ${rmState.media === 'epub' && layoutVal === 'continuous' ? `
          <div class="rm-set-row">
            <span class="rm-set-label">${esc(t('rm_image_scale'))}</span>
            <div class="rm-range-row">
              <input type="range" min="25" max="100" step="5" value="${p.image_scale || 80}" oninput="rmLiveRangePref('image_scale', Number(this.value), this.nextElementSibling, this.value + '%')" onchange="rmUpdatePrefs({image_scale:Number(this.value)}, {rebuildSettings:false, endDrag:true})">
              <span class="rm-range-val">${p.image_scale || 80}%</span>
            </div>
          </div>` : ''}
          ${rmState.media === 'epub' && layoutVal === 'paginated' ? rmPageImageHtml(p, v => `rmUpdatePrefs({page_image:'${v}'})`,
            `oninput="rmLiveRangePref('page_image_scale', Number(this.value), this.nextElementSibling, this.value + '%')" onchange="rmUpdatePrefs({page_image_scale:Number(this.value)}, {rebuildSettings:false, endDrag:true})"`) : ''}` : ''}
          ${isSubs && !(rmState.part && rmState.part.source === 'db') ? `
          <div class="rm-set-row-inline">
            <span class="rm-set-label">${esc(t('rm_sub_timestamps'))}</span>
            <div class="seg seg-fit">
              <button type="button" class="seg-btn ${!p.sub_timestamps ? 'active' : ''}" onclick="rmUpdatePrefs({sub_timestamps:false})">${esc(t('lib_cache_off'))}</button>
              <button type="button" class="seg-btn ${p.sub_timestamps ? 'active' : ''}" onclick="rmUpdatePrefs({sub_timestamps:true})">${esc(t('lib_cache_on'))}</button>
            </div>
          </div>` : ''}
          ${RM_EXTRA_PROFILES[rmPrefsMedia()]?.settingsHtml ? RM_EXTRA_PROFILES[rmPrefsMedia()].settingsHtml(p) : ''}
          ${pageTurns ? `
          <div class="rm-set-row-inline">
            <span class="rm-set-label">${esc(rmPageTurnLabel('rm_scroll_turn'))}</span>
            <div class="seg seg-fit">
              <button type="button" class="seg-btn ${p.scroll_turn_page === false ? 'active' : ''}" onclick="rmUpdatePrefs({scroll_turn_page:false})">${esc(t('lib_cache_off'))}</button>
              <button type="button" class="seg-btn ${p.scroll_turn_page !== false ? 'active' : ''}" onclick="rmUpdatePrefs({scroll_turn_page:true})">${esc(t('lib_cache_on'))}</button>
            </div>
          </div>` : ''}
          ${pageTurns ? `
          <div class="rm-set-row-inline">
            <span class="rm-set-label">${esc(rmPageTurnLabel('rm_edge_click'))}</span>
            <div class="seg seg-fit">
              <button type="button" class="seg-btn ${p.edge_click_nav === false ? 'active' : ''}" onclick="rmUpdatePrefs({edge_click_nav:false})">${esc(t('lib_cache_off'))}</button>
              <button type="button" class="seg-btn ${p.edge_click_nav !== false ? 'active' : ''}" onclick="rmUpdatePrefs({edge_click_nav:true})">${esc(t('lib_cache_on'))}</button>
            </div>
          </div>
          ${p.edge_click_nav !== false ? `
          <div class="rm-set-row">
            <span class="rm-set-label">${esc(rmPageTurnLabel('rm_edge_click_width'))}</span>
            <div class="rm-range-row">
              <input type="range" min="5" max="40" step="1" value="${p.edge_click_width || 25}" oninput="rmLiveRangePref('edge_click_width', Number(this.value), this.nextElementSibling, this.value + '%')" onchange="rmUpdatePrefs({edge_click_width:Number(this.value)}, {rebuildSettings:false, endDrag:true})">
              <span class="rm-range-val">${p.edge_click_width || 25}%</span>
            </div>
          </div>` : ''}` : ''}
          <div class="rm-set-row-inline">
            <span class="rm-set-label">${esc(t('rm_progress_show'))}</span>
            <div class="seg seg-fit">
              <button type="button" class="seg-btn ${!p.show_progress ? 'active' : ''}" onclick="rmUpdatePrefs({show_progress:false})">${esc(t('lib_cache_off'))}</button>
              <button type="button" class="seg-btn ${p.show_progress ? 'active' : ''}" onclick="rmUpdatePrefs({show_progress:true})">${esc(t('lib_cache_on'))}</button>
            </div>
          </div>
          ${rmCanHoverTopbar() ? `
          <div class="rm-set-row-inline">
            <span class="rm-set-label">${esc(t('rm_auto_hide_bar'))}</span>
            <div class="seg seg-fit">
              <button type="button" class="seg-btn ${!p.auto_hide_bar ? 'active' : ''}" onclick="rmUpdatePrefs({auto_hide_bar:false})">${esc(t('lib_cache_off'))}</button>
              <button type="button" class="seg-btn ${p.auto_hide_bar ? 'active' : ''}" onclick="rmUpdatePrefs({auto_hide_bar:true})">${esc(t('lib_cache_on'))}</button>
            </div>
          </div>` : ''}
          ${rmIsScrollableBarMode() ? `
          <div class="rm-set-row-inline">
            <span class="rm-set-label">${esc(t('rm_hide_bar_scroll'))}</span>
            <div class="seg seg-fit">
              <button type="button" class="seg-btn ${!p.hide_bar_scroll ? 'active' : ''}" onclick="rmUpdatePrefs({hide_bar_scroll:false})">${esc(t('lib_cache_off'))}</button>
              <button type="button" class="seg-btn ${p.hide_bar_scroll ? 'active' : ''}" onclick="rmUpdatePrefs({hide_bar_scroll:true})">${esc(t('lib_cache_on'))}</button>
            </div>
          </div>` : ''}
          ${isManga && !mangaText && p.manga_layout !== 'strip' ? `
          <div class="rm-set-row-inline">
            <button type="button" class="btn" onclick="rmMangaFit(false); rmToggleSettings(false)">${esc(t('rm_zoom_reset'))}</button>
          </div>` : ''}
          ${rmWorkBookmarks().length ? `<div class="rm-set-row">
            <span class="rm-set-label">${esc(countLabel(t('rm_bookmarks'), rmWorkBookmarks().length))}</span>
            <div class="rm-set-row-inline">
              <button type="button" class="btn primary" onclick="rmToggleSettings(false); rmGoBookmark(0)">${esc(t('rm_bookmark_go'))}</button>
              <button type="button" class="btn" onclick="rmToggleSettings(false); rmOnBookmarkClick()">${esc(t('rm_bookmarks'))}</button>
            </div>
          </div>` : ''}
        </div>
        <div class="rm-settings-foot">
          <button type="button" class="btn" onclick="rmResetPrefs()">${esc(t('rm_reset_defaults'))}</button>
          <button type="button" class="btn" onclick="rmOpenInSettings()">${esc(t('rm_open_settings'))}</button>
        </div>`;
      const nextBody = card.querySelector('.rm-settings-body');
      if (nextBody && prevScroll > 0) nextBody.scrollTop = prevScroll;
      rmFontSyncOpenPopup();
    }

    function rmFocusStage() {
      const stage = document.getElementById('rm-stage');
      if (stage) {
        try { stage.focus({ preventScroll: true }); } catch (e) {}
      }
    }

    let rmLastWide = window.innerWidth > 720;
    // The window size the page was last laid out for
    let rmBoxW = window.innerWidth, rmBoxH = window.innerHeight;
    let rmResizeAnchor = null;
    let rmResizeTimer = null;
    // Dragging a window edge fires dozens of resize events. Page view keeps its page still for the
    // drag (the page box keeps its size) and lays out once, from the place it had at rest, when the
    // size settles; laying out on every frame made the text shake. Scroll view reflows with the
    // window, so its place is held on every frame.
    // On a touch screen a change of height alone is the browser's address bar or the keyboard
    // coming and going: page view waits until the height has stayed put for RM_BAR_SETTLE_MS, and a
    // height back where it started lays out nothing, so the page does not jump mid-toggle.
    const RM_BAR_SETTLE_MS = 320;
    let rmResizeFrom = null;
    function rmBarResize() {
      return TOUCH_ONLY && rmState.layout === 'paginated' && rmState.media !== 'manga'
        && !!rmResizeFrom && rmResizeFrom.w === window.innerWidth;
    }
    function rmOnResize() {
      if (!isReadingModeOpen()) {
        rmLastWide = window.innerWidth > 720;
        rmResizeFrom = null;
        rmBoxW = window.innerWidth;
        rmBoxH = window.innerHeight;
        return;
      }
      if (rmState.part && !rmResizeAnchor) rmResizeAnchor = rmResizeStartAnchor();
      if (!rmResizeFrom) rmResizeFrom = { w: rmBoxW, h: rmBoxH };
      clearTimeout(rmResizeTimer);
      rmResizeTimer = setTimeout(rmRelayoutAfterResize, rmBarResize() ? RM_BAR_SETTLE_MS : 160);
      if (!rmResizeAnchor || rmResizeFrame || rmState.media === 'manga' || rmState.layout === 'paginated') return;
      rmResizeFrame = requestAnimationFrame(() => {
        rmResizeFrame = 0;
        if (rmResizeAnchor && rmResizeTimer) rmRestoreAnchorAt(rmResizeAnchor);
      });
    }
    let rmResizeFrame = 0;

    function rmRelayoutAfterResize() {
      rmResizeTimer = null;
      const anchor = rmResizeAnchor;
      rmResizeAnchor = null;
      const unchanged = rmBarResize() && rmResizeFrom.h === window.innerHeight;
      rmResizeFrom = null;
      rmBoxW = window.innerWidth;
      rmBoxH = window.innerHeight;
      if (unchanged && isReadingModeOpen()) return;
      const wide = window.innerWidth > 720;
      const crossed = wide !== rmLastWide;
      rmLastWide = wide;
      if (!isReadingModeOpen()) return;
      if (crossed) {
        rmSetEdgeHint(null);
        rmApplyPrefsToDom(true, true, anchor);
        rmResetTopbarForMode();
        return;
      }
      if (rmState.media === 'manga') {
        const mStage = document.getElementById('rm-manga-stage');
        if (mStage && mStage.classList.contains('rm-manga-strip')) {
          rmResizeStripPages();
          if (anchor) rmRestoreAnchor(anchor);
        } else if (typeof rmMangaFit === 'function') {
          rmMangaFit(false);
        }
        return;
      }
      rmMeasurePagination();
      const playing = typeof rmFollowPlace === 'function' ? rmFollowPlace() : null;
      const keep = playing ? playing.anchor : anchor;
      if (keep) {
        rmRestoreAnchor(keep);
        rmNoteRest(rmLanded && rmLanded.key === rmPositionKey() ? rmLanded.anchor : keep);
      }
      if (typeof rmFollowPlaying === 'function') rmFollowPlaying();
      rmUpdateProgressUI();
      if (typeof rmSyncEdgeZones === 'function') rmSyncEdgeZones();
    }

    // Manga text cards in vertical writing scroll across, right to left, as a vertical book does.
    function rmMangaVText() {
      return rmState.media === 'manga' && rmMangaIsText(rmState.part) && rmMangaTextVertical(rmGetPrefs());
    }
    function rmIsVerticalScrollMode() {
      if (rmState.media === 'manga') {
        if (rmMangaVText()) return false;
        return rmGetPrefs().manga_layout === 'strip' || rmMangaIsText(rmState.part);
      }
      return rmState.dir === 'horizontal' && rmState.layout === 'continuous';
    }

    // In a scrolling layout a tap moves by most of a screen, smoothly; holding the key glides at a
    // steady speed until it is let go, instead of restarting a jump on every repeat.
    const RM_GLIDE_SCREENS_PER_S = 0.9;
    const rmGlide = { key: null, delta: 0, raf: 0, last: 0, pos: 0 };
    function rmGlideScroller() {
      return rmState.media === 'manga' ? document.getElementById('rm-manga-stage') : rmScrollerEl();
    }
    function rmGlideAcross() {
      return rmMangaVText() || (rmState.media !== 'manga' && rmState.dir === 'vertical');
    }
    function rmGlideDelta(e) {
      if (e.shiftKey) return 0;
      const k = e.key.toLowerCase();
      if (rmIsVerticalScrollMode()) {
        if (k === 'arrowdown') return 1;
        if (k === 'arrowup') return -1;
      } else if (rmMangaVText()) {
        if (k === 'arrowleft') return 1;
        if (k === 'arrowright') return -1;
      } else if (rmState.media === 'manga' || rmState.layout === 'paginated' || rmState.dir !== 'vertical') {
        return 0;
      } else {
        if (k === 'arrowleft') return 1;
        if (k === 'arrowright') return -1;
      }
      const rtl = !rmIsVerticalScrollMode() && (rmState.media === 'manga' || rmState.dir === 'vertical');
      if (k === 'd') return rtl ? -1 : 1;
      if (k === 'a') return rtl ? 1 : -1;
      return 0;
    }
    function rmGlideFrame(ts) {
      const sc = rmGlideScroller();
      if (!rmGlide.key || !sc || !isReadingModeOpen()) { rmStopGlide(); return; }
      const dt = rmGlide.last ? Math.min(50, ts - rmGlide.last) : 0;
      rmGlide.last = ts;
      const across = rmGlideAcross();
      const size = across ? sc.clientWidth : sc.clientHeight;
      const maxPos = across ? Math.max(0, sc.scrollWidth - sc.clientWidth) : Math.max(0, sc.scrollHeight - sc.clientHeight);
      rmGlide.pos = Math.max(0, Math.min(maxPos, rmGlide.pos + rmGlide.delta * size * RM_GLIDE_SCREENS_PER_S * dt / 1000));
      if (across) rmSetRtlDist(sc, rmGlide.pos);
      else sc.scrollTo({ top: rmGlide.pos, behavior: 'instant' });
      rmGlide.raf = requestAnimationFrame(rmGlideFrame);
    }
    function rmStartGlide(key, delta) {
      if (rmGlide.key === key && rmGlide.delta === delta) return;
      rmStopGlide();
      const sc = rmGlideScroller();
      if (!sc) return;
      rmGlide.key = key;
      rmGlide.delta = delta;
      rmGlide.last = 0;
      rmGlide.pos = rmGlideAcross() ? rmGetRtlDist(sc) : sc.scrollTop;
      rmGlide.raf = requestAnimationFrame(rmGlideFrame);
    }
    function rmStopGlide() {
      if (rmGlide.raf) cancelAnimationFrame(rmGlide.raf);
      const was = rmGlide.key;
      rmGlide.raf = 0;
      rmGlide.key = null;
      if (was && isReadingModeOpen()) rmScheduleSaveProgress();
    }
    function rmOnKeyUp(e) {
      if (rmGlide.key && e.key.toLowerCase() === rmGlide.key) rmStopGlide();
    }

    let rmLastNavTime = 0;
    // A key Reading mode acts on lets go of a button a click focused, so its ring does not show
    // on that button while the key works on the page (core.js releaseClickFocus)
    function rmKeyActs(e) {
      e.preventDefault();
      releaseClickFocus();
    }

    function rmOnKeyDown(e) {
      // Reading mode stays open behind the quit page (app.js showQuitPage), with no key of its own
      if (!isReadingModeOpen() || document.documentElement.classList.contains('quit-done')) return;
      if (e.isComposing || e.keyCode === 229 || isComposing || justConfirmed) return;
      // Ctrl+F / ⌘F opens this work's search, not the browser's find (it saw one chapter and missed
      // every word under furigana); in its box, it selects what is typed
      if ((e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey && (e.key === 'f' || e.key === 'F')) { e.preventDefault(); rmToggleSearch(true); return; }
      if (e.ctrlKey || e.altKey || e.metaKey) return;
      const scModal = document.getElementById('shortcuts-modal');
      const isHelpKey = e.key === '?' || (e.shiftKey && (e.code === 'Slash' || e.key === '/'));
      if (scModal && scModal.classList.contains('open')) {
        if (e.key === 'Escape' || isHelpKey) { e.preventDefault(); toggleShortcutsModal(); }
        return;
      }
      if (e.key === 'Escape') {
        e.preventDefault();
        const searchp = document.getElementById('rm-search-panel');
        if (searchp && !searchp.hidden) { rmToggleSearch(false); return; }
        const bmMenu = document.getElementById('rm-bm-menu');
        if (bmMenu && !bmMenu.hidden) { bmMenu.hidden = true; rmFocusStage(); return; }
        const notesp = document.getElementById('rm-notes-panel');
        if (notesp && !notesp.hidden && typeof rmToggleNotes === 'function') { rmToggleNotes(false); rmFocusStage(); return; }
        const setp = document.getElementById('rm-settings-panel');
        const toc = document.getElementById('rm-toc-drawer');
        if (setp && !setp.hidden) { rmToggleSettings(false); rmFocusStage(); return; }
        if (toc && !toc.hidden) { rmToggleToc(false); rmFocusStage(); return; }
        if (rmState.media === 'manga' && rmPz.imgW && rmPz.scale > rmPz.fitScale * 1.04) {
          rmMangaFit(false);
          return;
        }
        closeReadingMode();
        return;
      }

      const tag = document.activeElement ? document.activeElement.tagName : '';
      if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return;
      // The player's bar keeps its keys, but a button of it that a click focused leaves Space, ← and → to
      // the audio and lets that focus go, as on the page and after any other click; Tab's focus keeps them
      if (e.target && e.target.closest && e.target.closest('[data-rm-overlay-bar]')) {
        if ((e.key !== ' ' && e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') || typeof isClickFocus !== 'function' || !isClickFocus(e.target)) return;
        if ((typeof rmExtraKey === 'function' && rmExtraKey(e)) || rmAudioKey(e)) rmKeyActs(e);
        return;
      }
      if (isHelpKey) { rmKeyActs(e); rmStopGlide(); toggleShortcutsModal(); return; }

      // A sub-profile may take keys of its own first.
      if (typeof rmExtraKey === 'function' && rmExtraKey(e)) { rmKeyActs(e); return; }
      if (rmAudioKey(e)) { rmKeyActs(e); return; }

      const glideDelta = rmGlideDelta(e);
      if (glideDelta) {
        rmKeyActs(e);
        if (e.repeat) rmStartGlide(e.key.toLowerCase(), glideDelta);
        else { rmStopGlide(); rmTurnPage(glideDelta); }
        return;
      }

      const vScroll = rmIsVerticalScrollMode();
      if (vScroll) {
        if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') {
          if (rmState.media !== 'manga') {
            rmKeyActs(e);
            if (!e.repeat) rmStepPart(e.key === 'ArrowRight' ? 1 : -1);
          }
          return;
        }
      } else if (rmState.media !== 'manga' && rmState.dir === 'vertical' && (e.key === 'ArrowDown' || e.key === 'ArrowUp')) {
        rmKeyActs(e);
        if (!e.repeat) rmStepPart(e.key === 'ArrowDown' ? 1 : -1);
        return;
      } else if (rmState.media === 'manga' && rmPz.imgW && rmPz.scale > rmPz.fitScale * 1.04) {
        if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
          rmKeyActs(e);
          rmPz.ty += e.key === 'ArrowDown' ? -110 : 110;
          rmApplyPzTransform();
          return;
        }
      } else if (rmState.media === 'manga' && (e.key === 'ArrowDown' || e.key === 'ArrowUp')) {
        // One page at a time, ↑/↓ open the previous / next volume.
        rmKeyActs(e);
        if (!e.repeat) rmStepPart(e.key === 'ArrowDown' ? 1 : -1);
        return;
      }

      const isTurnKey = e.key === 'ArrowLeft' || e.key === 'ArrowRight' || e.key === 'PageDown' || e.key === 'PageUp'
        || e.key === ' ' || ((e.key === 'd' || e.key === 'D' || e.key === 'a' || e.key === 'A') && !e.shiftKey);
      if (isTurnKey) {
        const now = Date.now();
        if (e.repeat && now - rmLastNavTime < 65) { rmKeyActs(e); return; }
        rmLastNavTime = now;
      }

      const rtl = rmState.media === 'manga' || rmState.dir === 'vertical';
      if (e.key === 'ArrowLeft') { rmKeyActs(e); rmTurnPage(rtl ? 1 : -1); return; }
      if (e.key === 'ArrowRight') { rmKeyActs(e); rmTurnPage(rtl ? -1 : 1); return; }
      if (e.key === 'PageDown' || (e.key === ' ' && !e.shiftKey)) { rmKeyActs(e); rmTurnPage(1); return; }
      if (e.key === 'PageUp' || (e.key === ' ' && e.shiftKey)) { rmKeyActs(e); rmTurnPage(-1); return; }
      if ((e.key === 'd' || e.key === 'D') && !e.shiftKey) { rmKeyActs(e); rmTurnPage(rtl ? -1 : 1); return; }
      if ((e.key === 'a' || e.key === 'A') && !e.shiftKey) { rmKeyActs(e); rmTurnPage(rtl ? 1 : -1); return; }
      if (e.key === '[') { rmKeyActs(e); rmStepPart(-1); return; }
      if (e.key === ']') { rmKeyActs(e); rmStepPart(1); return; }
      if ((e.key === 't' || e.key === 'T') && !e.shiftKey) { rmKeyActs(e); rmToggleToc(); return; }
      if ((e.key === 'q' || e.key === 'Q') && !e.shiftKey) { rmKeyActs(e); rmToggleSearch(true); return; }
      if ((e.key === 'b' || e.key === 'B') && !e.shiftKey) { rmKeyActs(e); rmAddBookmarkHere(); return; }
      if ((e.key === 'n' || e.key === 'N') && !e.shiftKey && typeof rmToggleNotes === 'function') { rmKeyActs(e); rmCaptureNotesSelection(); rmToggleNotes(); return; }
      if ((e.key === 'f' || e.key === 'F') && !e.shiftKey) { rmKeyActs(e); rmCycleFurigana(); return; }
      if ((e.key === 's' || e.key === 'S') && !e.shiftKey) { rmKeyActs(e); rmToggleSettings(); return; }
      if (e.key === '0' && rmState.media === 'manga') { rmKeyActs(e); rmMangaFit(false); return; }
    }

    // A window like Notes: Search's own box, and every line of the work that holds the words, in
    // the order the work reads, a page of 500 at a time as the list scrolls. The index finds them by
    // Search's rules (a word in any of its forms, its reading), so furigana never hides a word, as it
    // did from the browser's find, which also saw only the chapter on screen. A press opens the line.
    const RM_SEARCH_PAGE = 500;
    const rmSearch = { work: '', q: '', rows: [], total: null, more: false, offset: 0, busy: false, gen: 0, at: -1, ctrl: null, failed: false };
    // Search's 完全一致 and ルビのみ, kept while the page is open, for every work
    const rmSearchOpts = { exact: false, rubyOnly: false };
    const RM_SEARCH_CHECK = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12.5l4.5 4.5L19 7"/></svg>';
    // The line a jump landed on is lit, held and faded, in the time and curve of a line found in
    // Media (app.css reader-target). A ::highlight takes no animation, so its tint steps through
    // rm-search-hit-1 … -16 (app.css); with reduced motion it shows whole and goes.
    const RM_HIT_IN = 0, RM_HIT_HOLD = 990, RM_HIT_OUT = 510, RM_HIT_STEPS = 16;
    let rmSearchMarkRaf = 0, rmSearchMarkName = '';

    const rmSearchWork = () => `${rmState.media}:${rmState.folder}`;
    // Custom's search names the top folder; the reader may hold one folder inside it
    const rmSearchFolder = () => rmState.media === 'custom' ? String(rmState.folder || '').split('/')[0] : rmState.folder;
    // A row's part: its file, or an audiobook's chapter (the book, a backslash, its number)
    const rmSearchFile = r => rmState.media === 'audio' ? r.file + String.fromCharCode(92) + (r.chapter_no || 0) : r.file;
    // The work's own count, from its title's count: a scoped search the server answers from the whole
    // library's search of the same words gives that library's total as global_total
    function rmSearchTotal(data, folder) {
      const counts = data && data.folder_counts;
      const n = counts && Object.prototype.hasOwnProperty.call(counts, folder) ? counts[folder] : null;
      return typeof n === 'number' ? n : -1;
    }
    function rmSearchText(r) {
      const doc = new DOMParser().parseFromString(r.display_line || r.line || '', 'text/html');
      doc.querySelectorAll('rt, rp').forEach(n => n.remove());
      return (doc.body.textContent || '').replace(/[\s　​]+/g, '');
    }

    function rmToggleSearch(force) {
      const el = document.getElementById('rm-search-panel');
      if (!el) return;
      const show = force === undefined ? el.hidden : !!force;
      if (show) {
        if (typeof rmToggleNotes === 'function' && !document.getElementById('rm-notes-panel')?.hidden) rmToggleNotes(false);
        ['rm-toc-drawer', 'rm-settings-panel', 'rm-bm-menu'].forEach(id => { const p = document.getElementById(id); if (p) p.hidden = true; });
        rmCloseFontPopup(false);
        if (rmSearch.work !== rmSearchWork()) rmSearchReset(rmSearchWork());
        el.hidden = false;
        rmSetTopbarHidden(false, 'overlay');
        rmSearchBuild();
        const input = document.getElementById('rm-search-input');
        if (input) { try { input.focus({ preventScroll: true }); input.select(); } catch (e) {} }
        document.querySelector('#rm-search-list .rm-search-row.active')?.scrollIntoView({ block: 'center' });
      } else {
        el.hidden = true;
        rmResetTopbarForMode();
        rmFocusStage();
      }
    }

    function rmSearchReset(work) {
      if (rmSearch.ctrl) rmSearch.ctrl.abort();
      Object.assign(rmSearch, { work, q: '', exact: false, rubyOnly: false, rows: [], total: null, more: false, offset: 0, busy: false, gen: rmSearch.gen + 1, at: -1, ctrl: null, failed: false });
    }

    // Reading mode closes: the window with it; the list stays for the same work until another opens
    function rmSearchOnClose() {
      const el = document.getElementById('rm-search-panel');
      if (el) el.hidden = true;
      if (rmSearch.ctrl) rmSearch.ctrl.abort();
      rmSearch.busy = false;
      rmSearchUnmark();
    }

    function rmSearchBuild() {
      const card = document.getElementById('rm-search-card');
      if (!card) return;
      if (!card.dataset.built) {
        card.dataset.built = '1';
        card.innerHTML = `
          <div class="rm-drawer-head">
            <span id="rm-search-title">${esc(t('rm_search'))}</span>
            <button type="button" class="sq-btn" onclick="rmToggleSearch(false)" aria-label="${esc(t('close'))}">✕</button>
          </div>
          <form class="rm-search-form" autocomplete="off" onsubmit="rmSearchSubmit(event)">
            <div class="search-input-wrap">
              <input id="rm-search-input" class="search-input" type="text" placeholder="${esc(t('placeholder'))}" aria-label="${esc(t('rm_search'))}" autocomplete="off" spellcheck="false" enterkeyhint="search">
              <span class="search-btn-box">
                <button type="submit" class="search-btn" aria-label="${esc(t('tab_search'))}">
                  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round"><circle cx="11" cy="11" r="6.5"/><path d="M16 16l4.5 4.5"/></svg>
                </button>
              </span>
            </div>
            <span class="rm-search-chips">${[['exact', 'exact'], ['rubyOnly', 'ruby_only']].map(([key, label]) =>
              `<label class="exact-chip" title="${esc(t(label + '_title'))}"><input type="checkbox" data-opt="${key}" onchange="rmSearchOptChange(this)">${RM_SEARCH_CHECK}<span>${esc(t(label))}</span></label>`).join('')}</span>
          </form>
          <div class="rm-search-meta" id="rm-search-meta" role="status"></div>
          <div class="rm-search-list" id="rm-search-list"></div>`;
        card.querySelector('#rm-search-list').addEventListener('scroll', rmSearchOnScroll, { passive: true });
        card.querySelector('#rm-search-list').addEventListener('click', e => {
          const row = e.target.closest('.rm-search-row');
          if (row && !e.target.closest('a, button')) rmSearchJump(Number(row.dataset.i));
        });
        card.querySelector('#rm-search-list').addEventListener('keydown', e => {
          const row = e.target.closest('.rm-search-row');
          if (row && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); rmSearchJump(Number(row.dataset.i)); }
        });
      }
      const input = document.getElementById('rm-search-input');
      if (input && document.activeElement !== input) input.value = rmSearch.q;
      rmSearchPaintOpts();
      rmSearchPaint(true);
    }

    function rmSearchPaintOpts() {
      document.querySelectorAll('#rm-search-card .rm-search-chips input').forEach(cb => {
        cb.checked = !!rmSearchOpts[cb.dataset.opt];
        cb.closest('.exact-chip').classList.toggle('on', cb.checked);
      });
    }

    // A switch changed: the words in the box are searched again with it, as in Media
    function rmSearchOptChange(cb) {
      rmSearchOpts[cb.dataset.opt] = cb.checked;
      rmSearchPaintOpts();
      const q = (document.getElementById('rm-search-input')?.value || '').trim();
      if (q) rmSearchRun(q);
    }

    function rmSearchSubmit(e) {
      e.preventDefault();
      // The Enter that ends an IME conversion is the IME's, as in every search box (app.js isComposing)
      if (isComposing || justConfirmed) return;
      const q = (document.getElementById('rm-search-input')?.value || '').trim();
      if (q === rmSearch.q && rmSearch.exact === rmSearchOpts.exact && rmSearch.rubyOnly === rmSearchOpts.rubyOnly
        && rmSearch.rows.length) return;
      rmSearchRun(q);
    }

    async function rmSearchRun(q) {
      rmSearchReset(rmSearchWork());
      rmSearch.q = q;
      rmSearch.exact = rmSearchOpts.exact;
      rmSearch.rubyOnly = rmSearchOpts.rubyOnly;
      rmSearch.busy = !!q;
      rmSearchPaint(true);
      if (q) await rmSearchMore(rmSearch.gen);
    }

    async function rmSearchMore(gen) {
      const s = rmSearch;
      const qs = new URLSearchParams({ q: s.q, origin: 'media', folder: rmSearchFolder(), media: rmState.media, sort: 'chrono',
        limit: String(RM_SEARCH_PAGE), offset: String(s.offset) });
      if (s.exact) qs.set('exact', 'on');
      if (s.rubyOnly) qs.set('ruby_only', 'on');
      s.busy = true;
      s.ctrl = new AbortController();
      rmSearchPaintMeta();
      let data = null;
      try {
        const res = await fetch(apiSearchUrl(qs.toString()), { signal: s.ctrl.signal });
        data = await res.json();
      } catch (e) {
        if (e && e.name === 'AbortError') return;
      }
      if (gen !== s.gen) return;
      s.busy = false;
      if (!data || data.aborted || data.error) { s.failed = true; rmSearchPaintMeta(); return; }
      if (data.busy) { s.failed = 'busy'; rmSearchPaintMeta(); return; }
      const results = data.results || [];
      const files = new Set(rmState.files.map(f => f.file));
      const got = results.filter(r => files.has(rmSearchFile(r)));
      // The whole top folder came back for a Custom folder inside it: the list counts its own rows
      if (s.total === null) s.total = got.length === results.length ? rmSearchTotal(data, rmSearchFolder()) : -1;
      const from = s.rows.length;
      s.rows.push(...got);
      s.offset += results.length;
      s.more = !!data.has_more && results.length > 0;
      rmSearchPaint(false, from);
      // A page that kept no row (all in another Custom folder) asks for the next one at once
      if (!got.length && s.more) rmSearchMore(gen);
    }

    function rmSearchOnScroll(e) {
      const list = e.currentTarget;
      if (rmSearch.busy || !rmSearch.more) return;
      if (list.scrollTop + list.clientHeight >= list.scrollHeight - 600) rmSearchMore(rmSearch.gen);
    }

    function rmSearchPaintMeta() {
      const meta = document.getElementById('rm-search-meta');
      if (!meta) return;
      const s = rmSearch;
      let text = '';
      if (s.failed === 'busy') text = t('search_busy');
      else if (s.failed) text = t('error');
      else if (s.busy && !s.rows.length) text = t('searching');
      else if (s.q && !s.rows.length && !s.more) text = t('no_results');
      else if (s.rows.length) text = t('rm_search_count', { n: fmt(s.total >= 0 ? s.total : s.rows.length) }) + (s.total < 0 && s.more ? '+' : '');
      meta.textContent = text;
      meta.hidden = !text;
    }

    // A row: its part (the chapter, episode or volume as the contents name it), the page or time,
    // and the line as Search shows it, the words lit; an audiobook's chapter has its volume's mark first
    function rmSearchRowHtml(r, i, head) {
      const part = rmState.files.find(f => f.file === rmSearchFile(r));
      const full = (part && (part.title || part.file)) || r.title || '';
      const name = head && full.startsWith(head) && full.length > head.length ? full.slice(head.length) : full;
      const mark = part && part.mark && !name.startsWith(part.mark) ? part.mark : '';
      const place = [mark, name, r.page ? t('page_n', { n: fmt(r.page) }) : '', r.time || ''].filter(Boolean).join(' · ');
      const line = (r.media_type || rmState.media) === 'subs' && typeof markSubTags === 'function' ? markSubTags(r.display_line || '') : (r.display_line || esc(r.line || ''));
      return `<div class="rm-search-row${i === rmSearch.at ? ' active' : ''}" role="button" tabindex="0" data-i="${i}">
        <span class="rm-search-place">${esc(place)}</span>
        <span class="rm-search-line">${line}</span>
      </div>`;
    }

    function rmSearchPaint(reset, from = 0) {
      const list = document.getElementById('rm-search-list');
      if (!list) return;
      rmSearchPaintMeta();
      const head = rmTocCommonHead(rmState.files.map(it => it.title || it.file));
      if (reset) {
        list.innerHTML = rmSearch.rows.map((r, i) => rmSearchRowHtml(r, i, head)).join('');
        return;
      }
      list.insertAdjacentHTML('beforeend', rmSearch.rows.slice(from).map((r, k) => rmSearchRowHtml(r, from + k, head)).join(''));
    }

    // Which copy of a line it is, where the part has its text more than once: the rows come in reading
    // order, and a copy inside a longer line counts too, as rmTextAnchor meets it there (「もしもし？」
    // before 「もしもし？ held one more copy than the lines equal to it)
    function rmSearchNth(i) {
      const r = rmSearch.rows[i], file = rmSearchFile(r), text = rmSearchText(r);
      let n = 0;
      if (text.length < 2) return 0;
      for (let k = 0; k < i; k++) {
        if (rmSearchFile(rmSearch.rows[k]) !== file) continue;
        const line = rmSearchText(rmSearch.rows[k]);
        for (let at = line.indexOf(text); at >= 0; at = line.indexOf(text, at + text.length)) n++;
      }
      return n;
    }

    async function rmSearchJump(i) {
      const r = rmSearch.rows[i];
      if (!r) return;
      const idx = rmState.files.findIndex(f => f.file === rmSearchFile(r));
      if (idx < 0) { rmToast(t('rm_place_gone')); return; }
      rmSearch.at = i;
      document.querySelectorAll('#rm-search-list .rm-search-row.active').forEach(el => el.classList.remove('active'));
      document.querySelector(`#rm-search-list .rm-search-row[data-i="${i}"]`)?.classList.add('active');
      rmToggleSearch(false);
      const text = rmSearchText(r), nth = rmSearchNth(i);
      const beforePos = rmCapturePos();
      rmState.textMissed = false;
      if (rmState.media === 'manga') {
        const page = r.page || 1;
        if (idx !== rmState.partIndex) {
          if (!(await rmLoadPart(idx, { targetPage: page }))) return;
        } else {
          rmRestoreAnchor({ page });
          rmUpdateProgressUI();
        }
      } else if (idx !== rmState.partIndex) {
        if (!(await rmLoadPart(idx, { targetText: text, targetNth: nth }))) return;
      } else {
        const anchor = rmTextAnchor(text, nth);
        if (anchor) { anchor.center = true; rmRestoreAnchor(anchor); rmUpdateProgressUI(); }
      }
      if (rmState.textMissed) rmToast(t('rm_place_gone'));
      else if (rmState.media !== 'manga') await rmMarkLanded(text, nth);
      rmPushLinkHistory(beforePos, rmCapturePos());
      saveMediaState();
      rmSaveProgressNow(false);
    }

    // A jump's line lit where it landed: the search's, and a card's 読書モードで開く (reader_core.js).
    // A part drawn in chunks (subtitles) finishes after the load returns: the light waits for its line.
    async function rmMarkLanded(text, nth) {
      for (let k = 0; k < 15 && !rmSearchMark(text, nth); k++) await new Promise(res => setTimeout(res, 150));
    }

    // The line lit for a moment where it landed (the CSS Custom Highlight API: the page's own text
    // is not touched, so no anchor moves); a browser without it lands on the line unlit
    function rmSearchMark(text, nth) {
      rmSearchUnmark();
      if (typeof CSS === 'undefined' || !CSS.highlights || typeof Highlight === 'undefined') return true;
      const missed = rmState.textMissed;
      const anchor = rmTextAnchor(text, nth);
      rmState.textMissed = missed;
      const root = document.getElementById('rm-epub-root');
      if (!anchor || !root) return false;
      const base = rmState.layout === 'paginated' ? (rmState.secCharStarts[rmState.secIndex] || 0) : 0;
      const loc = rmLocateAnchorOffset(root, Math.max(0, anchor.char_offset - base), anchor.quote);
      if (!loc) return false;
      const { nodes } = rmCollectAnchorNodes(root);
      let k = nodes.findIndex(n => n.node === loc.node);
      if (k < 0) return false;
      const range = document.createRange();
      range.setStart(loc.node, loc.rawIdx);
      // The page's spaces are skipped below, so the line's own are not counted either
      let left = Math.min([...text].filter(ch => !RM_ANCHOR_WS_RE.test(ch)).join('').length, 400), idx = loc.rawIdx;
      for (; k < nodes.length && left > 0; k++, idx = 0) {
        const s = nodes[k].text;
        for (; idx < s.length && left > 0; idx++) {
          if (RM_ANCHOR_WS_RE.test(s[idx])) continue;
          if (--left === 0) range.setEnd(nodes[k].node, idx + 1);
        }
      }
      if (left > 0) return false;
      rmCentreLanded(range);
      rmSearchGlow(new Highlight(range));
      return true;
    }

    // 続きから読む in scroll view: the saved place is the first character at the top of the screen,
    // so it is lit from there to its sentence's end, with the fade of a jump, to show where reading
    // resumes and what the place was saved by. A part drawn in chunks lights once its line is there.
    // A new direction or layout lights its place the same way, in page view too (rmUpdatePrefs).
    // A page laid out again just after (a new direction's page view) takes the lit text away: lit
    // once more on the new text, up to three times
    async function rmMarkSavedPlace(anchor, kind = 'search') {
      for (let round = 0; round < 3; round++) {
        let lit = false;
        for (let k = 0; k < 15 && !(lit = rmSavedPlaceMark(anchor, kind)); k++) await new Promise(res => setTimeout(res, 150));
        if (!(lit instanceof Range)) return;
        let gone = false;
        for (let k = 0; k < 10 && !gone; k++) {
          await new Promise(res => setTimeout(res, 100));
          gone = !lit.startContainer.isConnected || lit.collapsed;
        }
        if (!gone) return;
      }
    }
    function rmSavedPlaceMark(anchor, kind = 'search') {
      if (typeof CSS === 'undefined' || !CSS.highlights || typeof Highlight === 'undefined') return true;
      const root = document.getElementById('rm-epub-root');
      if (!root || !anchor) return true;
      // Page view holds the section shown: the place counted from that section's start
      const paged = rmState.layout === 'paginated' && rmState.secCharStarts && rmState.secCharStarts.length;
      const base = paged ? (rmState.secCharStarts[rmState.secIndex] || 0) : 0;
      const at = Math.max(0, anchor.char_offset || 0);
      if (paged && rmState.secCharLens && (at < base || at >= base + (rmState.secCharLens[rmState.secIndex] || 0))) return true;
      const loc = rmLocateAnchorOffset(root, at - base, anchor.quote || '');
      if (!loc) return false;
      const { nodes } = rmCollectAnchorNodes(root);
      let k = nodes.findIndex(n => n.node === loc.node);
      if (k < 0) return false;
      const BLOCK = 'p, li, h1, h2, h3, h4, h5, h6, blockquote, dd, dt, td, th, figcaption, div';
      const block = n => n.parentElement && n.parentElement.closest(BLOCK);
      const own = block(loc.node);
      const range = document.createRange();
      range.setStart(loc.node, loc.rawIdx);
      let idx = loc.rawIdx, seen = 0, end = null;
      for (; k < nodes.length && seen < 300; k++, idx = 0) {
        if (end && block(nodes[k].node) !== own) break;
        const s = nodes[k].text;
        for (; idx < s.length && seen < 300; idx++) {
          if (RM_ANCHOR_WS_RE.test(s[idx])) continue;
          seen++;
          end = [nodes[k].node, idx + 1];
          if ('。！？!?'.includes(s[idx])) {
            while (idx + 1 < s.length && '」』）)”’'.includes(s[idx + 1])) end = [nodes[k].node, ++idx + 1];
            seen = 300;
          }
        }
      }
      if (!end) return false;
      range.setEnd(end[0], end[1]);
      rmSearchUnmark();
      rmSearchGlow(new Highlight(range), kind);
      return range;
    }

    // 移動 to a reading note lights what the note holds as a search's jump lights its line: the quote
    // the reader selected, exactly; a memo with none, its sentence (rmSavedPlaceMark). Laid out again
    // just after, lit once more, as rmMarkSavedPlace does
    async function rmMarkNote(note) {
      for (let round = 0; round < 3; round++) {
        let lit = false;
        for (let k = 0; k < 15 && !(lit = rmNoteMark(note)); k++) await new Promise(res => setTimeout(res, 150));
        if (!(lit instanceof Range)) return;
        let gone = false;
        for (let k = 0; k < 10 && !gone; k++) {
          await new Promise(res => setTimeout(res, 100));
          gone = !lit.startContainer.isConnected || lit.collapsed;
        }
        if (!gone) return;
      }
    }
    function rmNoteMark(note) {
      if (!note || !note.selected || !note.quote) {
        const lit = rmSavedPlaceMark(note, 'search');
        if (lit instanceof Range) rmCentreLanded(lit);
        return lit;
      }
      if (typeof CSS === 'undefined' || !CSS.highlights || typeof Highlight === 'undefined') return true;
      const root = document.getElementById('rm-epub-root');
      if (!root) return true;
      const paged = rmState.layout === 'paginated' && rmState.secCharStarts && rmState.secCharStarts.length;
      const base = paged ? (rmState.secCharStarts[rmState.secIndex] || 0) : 0;
      const at = Math.max(0, note.char_offset || 0);
      if (paged && rmState.secCharLens && (at < base || at >= base + (rmState.secCharLens[rmState.secIndex] || 0))) return true;
      const quote = rmQuoteOnPage(note.quote);
      const loc = rmLocateAnchorOffset(root, at - base, quote);
      if (!loc) return false;
      const { nodes } = rmCollectAnchorNodes(root);
      let k = nodes.findIndex(n => n.node === loc.node);
      if (k < 0) return false;
      const range = document.createRange();
      range.setStart(loc.node, loc.rawIdx);
      // The quote's own letters, its spaces left out as the page's are
      let left = Math.min([...quote].filter(ch => !RM_ANCHOR_WS_RE.test(ch)).join('').length, 400), idx = loc.rawIdx;
      for (; k < nodes.length && left > 0; k++, idx = 0) {
        const s = nodes[k].text;
        for (; idx < s.length && left > 0; idx++) {
          if (RM_ANCHOR_WS_RE.test(s[idx])) continue;
          if (--left === 0) range.setEnd(nodes[k].node, idx + 1);
        }
      }
      if (left > 0) return false;
      rmSearchUnmark();
      rmCentreLanded(range);
      rmSearchGlow(new Highlight(range));
      return range;
    }

    // In scroll view the sentence a jump lit sits mid-screen, the whole of it and not only its first
    // character, below the top bar; one longer than the screen shows its start. Near the part's
    // start or end the scroll stops where it can.
    function rmCentreLanded(range) {
      if (rmState.layout === 'paginated') return;
      const sc = rmScrollerEl();
      const cr = range.getBoundingClientRect();
      if (!sc || !cr || (cr.width < 0.2 && cr.height < 0.2)) return;
      const vr = sc.getBoundingClientRect();
      rmBarIgnoreScrollUntil = Date.now() + 200;
      if (rmState.dir === 'vertical') {
        const delta = cr.width > vr.width - 40 ? (vr.right - 20) - cr.right : (vr.left + vr.right) / 2 - (cr.left + cr.right) / 2;
        rmSetRtlDist(sc, rmGetRtlDist(sc) + delta, false);
        rmBarLastPos = rmGetRtlDist(sc);
      } else {
        const top = vr.top + rmAnchorTopPad();
        const delta = cr.height > vr.bottom - top ? cr.top - top : (cr.top + cr.bottom) / 2 - (top + vr.bottom) / 2;
        sc.scrollTo({ top: Math.max(0, sc.scrollTop + delta), behavior: 'instant' });
        rmBarLastPos = sc.scrollTop;
      }
    }

    // kind 'place': the brighter tints of a new direction's or layout's place (app.css rm-place-hit)
    function rmSearchGlow(hl, kind = 'search') {
      const still = motionOff();
      const ease = x => 1 - (1 - x) * (1 - x);
      const end = RM_HIT_IN + RM_HIT_HOLD + RM_HIT_OUT;
      // A frame late by more than 50 ms (the page busy) moves the fade on by 50 ms, not to its end
      let t = 0, prev = performance.now();
      const frame = now => {
        t += Math.min(50, Math.max(0, now - prev));
        prev = now;
        const a = still ? 1 : t < RM_HIT_IN ? ease(t / RM_HIT_IN)
          : t < RM_HIT_IN + RM_HIT_HOLD ? 1 : 1 - ease(Math.min(1, (t - RM_HIT_IN - RM_HIT_HOLD) / RM_HIT_OUT));
        const step = t >= end ? 0 : Math.max(1, Math.round(a * RM_HIT_STEPS));
        const name = step ? `rm-${kind === 'place' ? 'place' : 'search'}-hit-${step}` : '';
        if (name !== rmSearchMarkName) {
          if (rmSearchMarkName) CSS.highlights.delete(rmSearchMarkName);
          if (name) CSS.highlights.set(name, hl);
          rmSearchMarkName = name;
        }
        rmSearchMarkRaf = step ? requestAnimationFrame(frame) : 0;
      };
      rmSearchMarkRaf = requestAnimationFrame(frame);
    }

    function rmSearchUnmark() {
      cancelAnimationFrame(rmSearchMarkRaf);
      rmSearchMarkRaf = 0;
      if (rmSearchMarkName && typeof CSS !== 'undefined' && CSS.highlights) CSS.highlights.delete(rmSearchMarkName);
      rmSearchMarkName = '';
    }
