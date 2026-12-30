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
      return `${bm.file || ''}|${sec}|${ch}|${pg}|${Number(bm.past || 0)}`;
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
      if (anchor && anchor.past) nextBm.past = anchor.past;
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
      // A bookmark made during a look saves the visit too: the bookmark already put the work in 続きから読む
      if (rmState.peek && delta.bookmark_add) await rmKeepVisit(document.querySelector('#rm-peek-note button'));
      return true;
    }

    async function rmAddBookmarkHere() {
      if (!(await rmWhenDrawn())) return false;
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
      rmToast(`${t('rm_furi')} ${tTouch('rm_furi_' + next)}`);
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
          const gName = g.kind === 'season' ? t('group_season', { n: seasonNumber(g.order) })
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
          <button type="button" class="icon-btn rm-toc-bm-x" aria-label="${esc(t('rm_bookmark_delete_one'))}" onclick="rmDeleteBookmark(${bi})">${CLOSE_SVG}</button>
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
        // The member and id come from the book: passed as data, never written into the handler's code
        list.innerHTML = subBar + headings.map(h =>
          `<button type="button" class="rm-toc-item rm-toc-heading-item${h.sub ? ' rm-toc-sub-item' : ''}" data-member="${esc(h.member || '')}" data-anchor="${esc(h.id || '')}" onclick="rmJumpHeading(this.dataset.member, this.dataset.anchor)"><span>${esc(h.label)}</span></button>`
        ).join('');
        return;
      }
      const filterBar = rmState.files.length >= 20 ? `<div class="rm-toc-filter-wrap">
        <input type="search" id="rm-toc-filter" class="folder-filter rm-toc-filter" placeholder="${esc(t('rm_toc_filter'))}" value="${esc(rmTocQuery)}" autocomplete="off" spellcheck="false" oninput="if(!isComposing)rmSetTocQuery(this.value)">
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
      // A size for each layout, as a book's
      const mangaScaleKey = p.manga_layout === 'strip' ? 'image_scale' : 'page_image_scale';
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
              <button type="button" class="sq-btn dd-btn rm-quit-btn" onclick="toggleQuitMenu(event)" aria-haspopup="menu" aria-expanded="false" title="${esc(t('quit_app'))}" aria-label="${esc(t('quit_app'))}"><svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3v8"/><path d="M6.3 6.8a8 8 0 1 0 11.4 0"/></svg></button>
              <div class="dd-menu" role="menu">
                <button type="button" class="dd-item quit-item" role="menuitem" onclick="rmQuitFromReader(event, false)"><svg class="dd-ico" viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3v8"/><path d="M6.3 6.8a8 8 0 1 0 11.4 0"/></svg><span>${esc(t('quit_app'))}</span></button>
                <button type="button" class="dd-item quit-item" role="menuitem" onclick="rmQuitFromReader(event, true)"><svg class="dd-ico" viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M10 9v6M14 9v6"/></svg><span>${esc(t('quit_keep_tabs'))}</span></button>
                <div class="quit-note" role="status" hidden></div>
              </div>
            </div>
            <button type="button" class="sq-btn" onclick="rmToggleSettings(false)" aria-label="${esc(t('close'))}">${CLOSE_SVG}</button>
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
              <button type="button" class="seg-btn ${p.manga_boxes === 'off' ? 'active' : ''}" onclick="rmUpdatePrefs({manga_boxes:'off'})">${esc(t('rm_manga_boxes_off'))}</button>
              <button type="button" class="seg-btn ${p.manga_boxes === 'hover' ? 'active' : ''}" onclick="rmUpdatePrefs({manga_boxes:'hover'})">${esc(tTouch('rm_manga_boxes_hover'))}</button>
              <button type="button" class="seg-btn ${p.manga_boxes === 'always' ? 'active' : ''}" onclick="rmUpdatePrefs({manga_boxes:'always'})">${esc(t('rm_manga_boxes_always'))}</button>
            </div>
          </div>
          <div class="rm-set-row">
            <span class="rm-set-label">${esc(t('rm_font'))}</span>
            ${rmFontSelectHtml(p.font_family, 'reader')}
          </div>
          <div class="rm-set-row">
            <span class="rm-set-label">${esc(t('rm_image_scale'))}</span>
            <div class="rm-range-row">
              <input type="range" min="${RM_IMAGE_SCALE.min}" max="${RM_IMAGE_SCALE.max}" step="${RM_IMAGE_SCALE.step}" value="${rmImageScale(p, mangaScaleKey)}" oninput="rmLiveRangePref('${mangaScaleKey}', Number(this.value), this.nextElementSibling, this.value + '%')" onchange="rmUpdatePrefs({${mangaScaleKey}:Number(this.value)}, {rebuildSettings:false, endDrag:true})">
              <span class="rm-range-val">${rmImageScale(p, mangaScaleKey)}%</span>
            </div>
          </div>` : ''}`}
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
              <button type="button" class="seg-btn ${p.furigana === 'off' ? 'active' : ''}" onclick="rmUpdatePrefs({furigana:'off'})">${esc(t('rm_furi_off'))}</button>
              <button type="button" class="seg-btn ${p.furigana === 'hover' ? 'active' : ''}" onclick="rmUpdatePrefs({furigana:'hover'})">${esc(tTouch('rm_furi_hover'))}</button>
              <button type="button" class="seg-btn ${p.furigana === 'on' ? 'active' : ''}" onclick="rmUpdatePrefs({furigana:'on'})">${esc(t('rm_furi_on'))}</button>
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
              <input type="range" min="${RM_IMAGE_SCALE.min}" max="${RM_IMAGE_SCALE.max}" step="${RM_IMAGE_SCALE.step}" value="${rmImageScale(p)}" oninput="rmLiveRangePref('image_scale', Number(this.value), this.nextElementSibling, this.value + '%')" onchange="rmUpdatePrefs({image_scale:Number(this.value)}, {rebuildSettings:false, endDrag:true})">
              <span class="rm-range-val">${rmImageScale(p)}%</span>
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

    // A part drawn takes the keys to the page, except from someone in a panel that is open: the audio's own
    // turn of the chapter took the cursor out of a note half written
    function rmFocusPart() {
      const el = document.activeElement;
      const panel = el && el.closest && el.closest('#rm-notes-panel, #rm-search-panel, #rm-settings-panel, #rm-toc-drawer');
      if (!panel || panel.hidden) rmFocusStage();
    }
    function rmFocusStage() {
      // A window over the book keeps the keyboard: ↓ and Space scrolled the book behind it
      if (document.querySelector('.modal-overlay.open')) return;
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
    // A phone's keyboard does not resize the book. The keyboard covers the page (index.html's
    // interactive-widget=resizes-visual), but Edge's bottom bar hides under it and the page grows by
    // its height, so while a box in Reading mode has the focus the window
    // keeps the height it had, and the pages under the keyboard stay as they were; the height is let go
    // once the keyboard has closed, or when the width changes
    const RM_KB_TYPED = 'input[type=text], input[type=search], input:not([type]), textarea';
    let rmKbPinH = 0, rmKbPinW = 0, rmKbLetGo = 0, rmKbWasUp = false, rmKbUnpin = 0, rmKbUnpinForced = false;
    // The height above the keyboard: the page itself no longer shrinks with it
    const rmViewH = () => Math.round(window.visualViewport ? visualViewport.height : window.innerHeight);
    function rmKbPin(e) {
      if (!TOUCH_ONLY || !isReadingModeOpen() || !e.target.matches?.(RM_KB_TYPED)) return;
      const dlg = document.getElementById('reading-mode');
      if (!dlg || !dlg.contains(e.target)) return;
      clearTimeout(rmKbLetGo);
      // A box focused again while the keyboard closes keeps the height held
      clearTimeout(rmKbUnpin);
      rmKbUnpin = 0;
      rmKbUnpinForced = false;
      if (rmKbPinH) return;
      rmKbPinH = window.innerHeight;
      rmKbPinW = window.innerWidth;
      dlg.style.height = rmKbPinH + 'px';
      dlg.style.bottom = 'auto';
      dlg.style.setProperty('--rm-kb-pin-h', rmKbPinH + 'px');
      // Edge hides its bottom bar as the keyboard opens and the page grows by it at once, before the
      // keyboard has slid in: the strip below the held window is painted in its colour (reader.css)
      dlg.classList.add('rm-kb-held');
      // Edge paints what it has not redrawn yet in the page's own colour: the area the keyboard uncovers
      // on closing showed the app's colour, not the book's, for a frame or two
      document.documentElement.style.backgroundColor = getComputedStyle(dlg).backgroundColor;
    }
    // On a phone Search's and Notes' windows keep their height under the keyboard (reader.css): what the
    // keyboard covers of one is added below its list, and its height is held so that room does not make it
    // grow. Measured when the keyboard comes up and again when Search's results change
    function rmKbRoom(id, holdVar, roomVar) {
      const sc = document.getElementById(id);
      if (!sc) return;
      // Its list keeps its scroll: measured without the room, the browser pulled it back, and the box went under the keyboard
      const list = sc.querySelector('.rm-notes-body, .rm-search-list'), kept = list ? list.scrollTop : 0;
      sc.style.removeProperty(holdVar);
      sc.style.removeProperty(roomVar);
      if (rmKbPinH && rmPhoneLayout() && !sc.closest('[hidden]') && rmViewH() < rmKbPinH * 0.75) {
        const r = sc.getBoundingClientRect(), cover = Math.round(r.bottom - rmViewH());
        if (cover > 0) {
          sc.style.setProperty(holdVar, Math.round(r.height) + 'px');
          sc.style.setProperty(roomVar, cover + 'px');
        }
      }
      if (list && list.scrollTop !== kept) list.scrollTop = kept;
    }
    function rmSearchKbRoom() {
      rmKbRoom('rm-search-card', '--rm-search-hold-h', '--rm-search-room');
      rmKbRoom('rm-notes-card', '--rm-notes-hold-h', '--rm-notes-room');
    }
    // The height is let go once the page has held still for KB_SETTLE_MS (core.js), as kb-up follows it:
    // Edge passes through a taller page as its keyboard closes, its bottom bar still hidden, and a window
    // let go then grew with it and came back. A new width, or Reading mode closed, lets go at once
    function rmKbRelease(force) {
      if (!rmKbPinH) return;
      if (window.innerWidth !== rmKbPinW || !isReadingModeOpen()) {
        const field = document.activeElement;
        rmKbUnpinNow();
        // A phone turned while a box keeps the focus: held again at the new size, as a new focus is
        if (isReadingModeOpen() && field?.matches?.(RM_KB_TYPED)) rmKbPin({ target: field });
        return;
      }
      const typing = document.activeElement?.matches?.(RM_KB_TYPED);
      if (!force && !rmKbUnpin && (typing || rmViewH() < rmKbPinH - 1)) return;
      rmKbUnpinForced = rmKbUnpinForced || !!force;
      clearTimeout(rmKbUnpin);
      rmKbUnpin = setTimeout(() => {
        rmKbUnpin = 0;
        const forced = rmKbUnpinForced;
        rmKbUnpinForced = false;
        if (!rmKbPinH) return;
        if (!forced && (document.activeElement?.matches?.(RM_KB_TYPED) || rmViewH() < rmKbPinH - 1)) return;
        rmKbUnpinNow();
        // The page was held through the keyboard's resizes: laid out now for the size it has
        if (isReadingModeOpen()) rmOnResize();
      }, KB_SETTLE_MS);
    }
    function rmKbUnpinNow() {
      clearTimeout(rmKbUnpin);
      rmKbUnpin = 0;
      rmKbUnpinForced = false;
      if (!rmKbPinH) return;
      rmKbPinH = rmKbPinW = 0;
      rmKbWasUp = false;
      const dlg = document.getElementById('reading-mode');
      if (dlg) { dlg.style.height = ''; dlg.style.bottom = ''; dlg.style.removeProperty('--rm-kb-pin-h'); dlg.classList.remove('rm-kb-held'); }
      document.documentElement.style.backgroundColor = '';
      rmSearchKbRoom();
    }
    document.addEventListener('focusin', rmKbPin);
    // Let go once the focus has left the boxes, unless the keyboard is still up (a press on この話 kept it
    // open, and the book jumped behind it): then when it closes
    document.addEventListener('focusout', () => {
      clearTimeout(rmKbLetGo);
      rmKbLetGo = setTimeout(() => {
        const up = window.innerWidth === rmKbPinW && rmViewH() < rmKbPinH * 0.75;
        rmKbRelease(!up && !document.activeElement?.matches?.(RM_KB_TYPED));
      }, 700);
    });
    // The keyboard hidden with Back or its own key leaves the box: nothing else tells the page, and the
    // window stayed held at its height
    function rmKbHolds() {
      if (rmKbPinH && window.innerWidth === rmKbPinW) {
        const h = rmViewH(), field = document.activeElement;
        if (h < rmKbPinH * 0.75) rmKbWasUp = true;
        else if (rmKbWasUp && h >= rmKbPinH * 0.85 && field?.matches?.(RM_KB_TYPED) && document.getElementById('reading-mode')?.contains(field)) {
          rmKbWasUp = false;
          field.closest('.sb-wrap')?.dispatchEvent(new Event('sb-close'));
          field.blur();
          clearTimeout(rmKbLetGo);
          rmKbRelease(true);
        }
      }
      rmKbRelease(false);
      return !!rmKbPinH && window.innerWidth === rmKbPinW;
    }
    // The keyboard moves only the visible area now, which the window's resize does not always follow
    if (window.visualViewport) visualViewport.addEventListener('resize', () => { if (isReadingModeOpen()) { rmKbHolds(); rmSearchKbRoom(); window.rmNotesCaretAbove?.(); } });
    window.rmSearchKbRoom = rmSearchKbRoom;

    function rmOnResize() {
      // A new width is laid out even while the keyboard's height is held
      if (isReadingModeOpen() && rmKbHolds() && window.innerWidth === rmBoxW) return;
      if (isReadingModeOpen() && !rmResizeFrom && window.innerWidth === rmBoxW && window.innerHeight === rmBoxH) return;
      if (!isReadingModeOpen()) {
        rmLastWide = window.innerWidth > 720;
        rmResizeFrom = null;
        rmBoxW = window.innerWidth;
        rmBoxH = window.innerHeight;
        return;
      }
      if (rmState.part && rmState.drawn && !rmResizeAnchor) rmResizeAnchor = rmResizeStartAnchor();
      if (!rmResizeFrom) rmResizeFrom = { w: rmBoxW, h: rmBoxH };
      clearTimeout(rmResizeTimer);
      rmResizeTimer = setTimeout(rmRelayoutAfterResize, rmBarResize() ? RM_BAR_SETTLE_MS : 160);
      if (!rmResizeAnchor || rmResizeFrame || rmState.media === 'manga' || rmState.layout === 'paginated') return;
      rmResizeFrame = requestAnimationFrame(() => {
        rmResizeFrame = 0;
        if (rmResizeAnchor && rmResizeTimer && !rmPlaceHeld(rmResizeAnchor)) rmRestoreAnchorAt(rmResizeAnchor);
      });
    }
    let rmResizeFrame = 0;

    function rmRelayoutAfterResize() {
      rmResizeTimer = null;
      const anchor = rmResizeAnchor || (isReadingModeOpen() && rmState.drawn ? rmLayoutAnchor() : null);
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
      // Still being drawn: its last step lays it out for the size it finds
      if (!rmState.drawn) return;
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
      if (keep && !playing && rmPlaceHeld(keep)) rmNoteRest(keep);
      else if (keep) {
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
      // A window over the book has the keys, and Esc closes it (app.js); the shortcuts window is below
      if (document.querySelector('.modal-overlay.open:not(#shortcuts-modal)')) return;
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
      // A chip of the search bar is typing too: ← from the box's start onto a chip turned the page
      if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || document.activeElement?.closest?.('.sb-field')) return;
      // The player's bar keeps its keys, but a button of it that a click focused leaves Space, ← and → to
      // the audio and lets that focus go, as on the page and after any other click; Tab's focus keeps them
      if (e.target && e.target.closest && e.target.closest('[data-rm-overlay-bar]')) {
        if ((e.key !== ' ' && e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') || typeof isClickFocus !== 'function' || !isClickFocus(e.target)) return;
        if ((typeof rmExtraKey === 'function' && rmExtraKey(e)) || rmAudioKey(e)) rmKeyActs(e);
        return;
      }
      if (isHelpKey) { rmKeyActs(e); rmStopGlide(); toggleShortcutsModal(); return; }

      // A button Tab has reached is pressed by Space, as anywhere; one a click left the focus on gives Space back
      // to the page
      if (e.key === ' ' && e.target?.matches?.('button, summary, [role="button"], [role="tab"]') && !isClickFocus(e.target)) return;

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
