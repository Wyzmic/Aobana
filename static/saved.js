    // The 保存 tab: お気に入り (the starred sentences), 続きから読む (where each work in Reading mode
    // was left, and its bookmark) and 読書メモ (every work's notes). The pane last open opens again.
    const SAVED_PANES = [['favorites', 'saved_tab_favorites'], ['reading', 'saved_tab_reading'], ['notes', 'saved_tab_notes']];
    let savedPaneOpen = '';
    let savedFavoritesReady = false;
    let savedWorks = null;
    let savedNotes = null;
    let savedNoteEditing = null;
    let savedNoteAsking = null;
    let savedReadingMedia = store.get('aobana_saved_reading_media') || 'all';
    let savedNotesKind = store.get('aobana_saved_notes_kind') === 'quotes' ? 'quotes' : 'memos';

    const savedPaneKnown = key => SAVED_PANES.some(([k]) => k === key);

    function initSavedTab() {
      setTitle(t('tab_saved'));
      // The cards reuse the search tab's containers (toggleContext, the keyboard navigation), moved here
      document.querySelector('[data-saved-pane="favorites"]').append(document.getElementById('empty-state'), document.getElementById('results'));
      const hash = decodeURIComponent(location.hash.slice(1)).replace(/^saved-/, '');
      const kept = store.get('aobana_saved_tab');
      openSavedPane(savedPaneKnown(hash) ? hash : savedPaneKnown(kept) ? kept : 'favorites', false);
    }

    window.addEventListener('hashchange', () => {
      if (TAB !== 'saved') return;
      const hash = decodeURIComponent(location.hash.slice(1)).replace(/^saved-/, '');
      if (savedPaneKnown(hash) && hash !== savedPaneOpen) openSavedPane(hash, false);
    });

    // お気に入り asks the server where each ★ is now and which have audio (cards.js relocateSaved), once
    // a page. Unanswered (the server starting, or gone a moment), the ★s would show no ▶ until the
    // page loads again: it is asked again 2, 4, 8 and 16 s later while お気に入り is open, and on its
    // next opening
    function relocateFavorites(tries = 0) {
      savedFavoritesReady = true;
      relocateSaved().then(ok => ok !== false, () => false).then(answered => {
        // After the first relocation, which draws the list again
        if (!tries && savedPaneOpen === 'favorites') restoreSearchReturn();
        if (answered) return;
        savedFavoritesReady = false;
        if (tries < 4) setTimeout(() => {
          if (!savedFavoritesReady && savedPaneOpen === 'favorites') relocateFavorites(tries + 1);
        }, 2000 * 2 ** tries);
      });
    }

    function openSavedPane(pane, setHash = true, focusTab = false) {
      if (!savedPaneKnown(pane)) pane = 'favorites';
      // Undo lives only while 続きから読む stays open
      if (pane !== 'reading') savedUndoDrop();
      savedPaneOpen = pane;
      store.set('aobana_saved_tab', pane);
      const bar = document.getElementById('saved-tabs');
      const prevScroll = bar ? bar.scrollLeft : 0;
      const hadFocus = focusTab || (bar && bar.contains(document.activeElement));
      bar.innerHTML = SAVED_PANES.map(([key, label]) =>
        `<button type="button" role="tab" class="nav-tab set-tab ${key === pane ? 'active' : ''}" data-tab-key="${key}" aria-selected="${key === pane}" onclick="openSavedPane('${key}')">${esc(t(label))}</button>`).join('');
      bindTabStripKeys(bar, (key, focus) => openSavedPane(key, true, focus));
      bar.scrollLeft = prevScroll;
      const active = bar.querySelector('.set-tab.active');
      scrollStripTo(bar, active);
      requestAnimationFrame(() => scrollStripTo(bar, bar.querySelector('.set-tab.active')));
      if (hadFocus && active) { try { active.focus({ preventScroll: true }); } catch (e) {} }
      document.querySelectorAll('[data-saved-pane]').forEach(p => { p.hidden = p.dataset.savedPane !== pane; });
      if (setHash) history.replaceState(history.state, '', location.pathname + location.search + '#saved-' + pane);
      updateSavedMeta();
      if (pane === 'favorites') {
        showSavedSentences();
        favLoadTitleKeys().then(learned => { if (learned && savedPaneOpen === 'favorites') showSavedSentences(); });
        if (!savedFavoritesReady) relocateFavorites();
      } else if (pane === 'reading') renderSavedReading();
      else renderSavedNotes();
    }

    // お気に入り's toolbar while it has a sentence: its order, and Export (exports.js) for the whole
    // list in that order
    function savedSyncExportBar() {
      const bar = document.querySelector('[data-export-bar="favorites"]');
      if (!bar) return;
      const order = favOrder();
      const works = savedSentences.length ? favWorks() : [];
      const work = favWorkChosen();
      // The tick row: how many are ticked, all or none, Export for them, and 完了
      const picked = favOrdered().filter(s => favPicked.has(s.id)).length;
      const pickRow = favPicking
        ? `<span class="saved-picked" role="status">${esc(t('fav_picked', { n: fmt(picked) }))}</span>
           <button type="button" class="btn" onclick="favPickAll(${picked ? 'false' : 'true'})">${esc(t(picked ? 'fav_pick_none' : 'fav_pick_all'))}</button>
           <button type="button" class="btn primary" ${picked ? '' : 'disabled'} onclick="exportOpen('favorites')">${esc(t('export_open'))}</button>
           <button type="button" class="btn" onclick="favPickToggle(false)">${esc(t('fav_pick_done'))}</button>`
        : `<button type="button" class="btn" onclick="favPickToggle(true)">${esc(t('fav_pick'))}</button>
           <button type="button" class="btn" onclick="exportOpen('favorites')">${esc(t('export_open'))}</button>`;
      // The work menu's lines with their counts are part of what the bar is drawn from, so a ★
      // removed or put back here redraws the counts
      const workOptions = works.length > 1 ? [{ value: '', label: t('fav_work_all', { n: fmt(savedSentences.length) }) },
        ...works.map(w => ({ value: w.key, label: t('fav_work_option', { name: w.label, n: fmt(w.n) }) }))] : [];
      const html = savedSentences.length
        ? `<div class="sort-dd saved-order" data-order="${order}"></div>${workOptions.length ? `<div class="sort-dd saved-work" data-work="${esc(work)}"></div>` : ''}${pickRow}`
        : '';
      const drawn = html + JSON.stringify(workOptions);
      if (bar.dataset.html !== drawn) {
        bar.dataset.html = drawn;
        bar.innerHTML = html;
        const dd = bar.querySelector('.saved-order');
        if (dd) makeDropdown(dd, { options: FAV_ORDERS.map(v => ({ value: v, label: t('saved_order_' + v) })), value: order,
          title: t('media_sort_title'), icon: ICON_ROWS, left: true, onChange: savedSetFavOrder });
        const wd = bar.querySelector('.saved-work');
        if (wd) makeDropdown(wd, { options: workOptions, value: work,
          title: t('fav_work_title'), left: true, onChange: savedSetFavWork });
      }
      bar.hidden = !html;
    }

    // 新しい順 is the list as saved, 古い順 the other way. 作品順 goes work by work in Media's title
    // order (the server's Shift-JIS key), each work's sentences in their order there. メモ付きを先に puts
    // the sentences with a note first, each part newest first.
    const FAV_ORDERS = ['newest', 'oldest', 'work', 'notes'];
    const FAV_ORDER_KEY = 'aobana_saved_order';
    const FAV_MEDIA = ['subs', 'epub', 'manga', 'audio', 'custom'];
    const favOrder = () => FAV_ORDERS.includes(store.get(FAV_ORDER_KEY)) ? store.get(FAV_ORDER_KEY) : 'newest';
    const favWork = s => s.folder || s.title || '';
    const favTitleKeys = new Map();
    let favCollator = null;

    // 作品順's keys for the works not asked yet; true when it learned any
    async function favLoadTitleKeys() {
      if (favOrder() !== 'work') return false;
      const want = [...new Set(savedSentences.map(favWork))].filter(w => !favTitleKeys.has(w));
      if (!want.length) return false;
      const res = await apiPost('/api/title-keys', { titles: want }).catch(() => null);
      if (!res || !Array.isArray(res.keys)) return false;
      want.forEach((w, i) => favTitleKeys.set(w, typeof res.keys[i] === 'string' ? res.keys[i] : ''));
      return true;
    }

    // One work at a time, or all: the list shows that work's sentences, and Export takes what the
    // list shows. 選択 puts a tick on each card; a press anywhere on a card ticks it, and Export then
    // takes the ticked sentences only. Another work, or 完了, takes the ticks away.
    const FAV_WORK_KEY = 'aobana_saved_work';
    const favWorkKey = s => `${s.media_type || 'subs'}|${favWork(s)}`;
    let favPicking = false;
    const favPicked = new Set();

    // The works the favorites come from, in 作品順's order where it is known, with their counts
    function favWorks() {
      const by = new Map();
      for (const s of savedSentences) {
        const k = favWorkKey(s);
        if (!by.has(k)) by.set(k, { key: k, name: favWork(s), media: s.media_type || 'subs', n: 0 });
        by.get(k).n++;
      }
      favCollator = favCollator || new Intl.Collator('ja', { numeric: true });
      const twice = new Set([...by.values()].map(w => w.name).filter((n, i, all) => all.indexOf(n) !== i));
      return [...by.values()].map(w => ({ ...w, label: twice.has(w.name) ? `${w.name} · ${t('kind_' + w.media)}` : w.name }))
        .sort((x, y) => ((favTitleKeys.get(x.name) || '') < (favTitleKeys.get(y.name) || '') ? -1 : (favTitleKeys.get(x.name) || '') > (favTitleKeys.get(y.name) || '') ? 1 : 0)
          || favCollator.compare(x.name, y.name));
    }
    // The chosen work, while it still has a favorite
    function favWorkChosen() {
      const k = store.get(FAV_WORK_KEY) || '';
      return k && savedSentences.some(s => favWorkKey(s) === k) ? k : '';
    }
    function favWorkChosenName() {
      const k = favWorkChosen();
      return k ? (favWorks().find(w => w.key === k) || {}).label || '' : '';
    }
    async function savedSetFavWork(v) {
      store.set(FAV_WORK_KEY, v || '');
      favPicked.clear();
      savedSyncExportBar();
      if (TAB !== 'saved' || savedPaneOpen !== 'favorites') return;
      showSavedSentences();
      window.scrollTo({ top: 0, behavior: 'instant' });
    }

    // Export's list: what the pane shows, the ticked sentences only while the ticks are out
    function favExportList() {
      const list = favOrdered();
      return favPicking ? list.filter(s => favPicked.has(s.id)) : list;
    }

    function favPickToggle(on = !favPicking) {
      favPicking = !!on;
      favPicked.clear();
      document.getElementById('results')?.classList.toggle('fav-picking', favPicking);
      document.querySelectorAll('#results .card').forEach(favPickSyncCard);
      savedSyncExportBar();
    }
    function favPickAll(on) {
      if (on) favOrdered().forEach(s => favPicked.add(s.id));
      else favPicked.clear();
      document.querySelectorAll('#results .card').forEach(favPickSyncCard);
      savedSyncExportBar();
    }
    // A card in tick mode is one checkbox: role, state and a place in the Tab order
    function favPickSyncCard(card) {
      const id = card.id.replace(/^card-/, '');
      const on = favPicking && favPicked.has(id);
      card.classList.toggle('fav-picked', on);
      if (favPicking) {
        card.setAttribute('role', 'checkbox');
        card.setAttribute('aria-checked', String(on));
        card.tabIndex = 0;
      } else {
        card.removeAttribute('role');
        card.removeAttribute('aria-checked');
        card.removeAttribute('tabindex');
      }
    }
    // In tick mode a press anywhere on a card ticks it, before any button inside it acts
    function favPickEvent(e) {
      if (!favPicking || TAB !== 'saved' || savedPaneOpen !== 'favorites') return;
      const card = e.target.closest?.('#results .card');
      if (!card) return;
      if (e.type === 'keydown' && !(e.key === ' ' || e.key === 'Enter')) return;
      if (e.type === 'keydown' && e.target !== card) return;
      e.preventDefault();
      e.stopPropagation();
      const id = card.id.replace(/^card-/, '');
      if (favPicked.has(id)) favPicked.delete(id); else favPicked.add(id);
      favPickSyncCard(card);
      savedSyncExportBar();
    }
    document.addEventListener('click', favPickEvent, true);
    document.addEventListener('keydown', favPickEvent, true);
    // A tap that ticks a card is no lookup. Yomitan reads a tap as the finger lifts, so the point is
    // covered from the touch on (core.js makeShield), inside the card, where the click then ticks it.
    // A card is its children's containing block (content-visibility), so the cover sits by the card.
    let favPickShield = null;
    function favPickUnshield() {
      if (!favPickShield) return;
      clearTimeout(favPickShield.timer);
      favPickShield.el.remove();
      favPickShield = null;
    }
    window.addEventListener('pointerdown', e => {
      favPickUnshield();
      if (!favPicking || TAB !== 'saved' || savedPaneOpen !== 'favorites') return;
      if ((e.pointerType !== 'touch' && e.pointerType !== 'pen') || !e.isPrimary) return;
      const card = e.target.closest?.('#results .card');
      if (!card) return;
      const r = card.getBoundingClientRect();
      const el = makeShield(e.clientX - r.left - card.clientLeft, e.clientY - r.top - card.clientTop, 64);
      el.style.position = 'absolute';
      card.appendChild(el);
      favPickShield = { el, timer: setTimeout(favPickUnshield, 1000) };
    }, true);
    window.addEventListener('pointercancel', favPickUnshield, true);

    function favOrdered() {
      const chosen = favWorkChosen();
      const list = chosen ? savedSentences.filter(s => favWorkKey(s) === chosen) : savedSentences.slice();
      const order = favOrder();
      if (order === 'oldest') return list.reverse();
      if (order === 'notes') return [...list.filter(s => s.note), ...list.filter(s => !s.note)];
      if (order !== 'work') return list;
      favCollator = favCollator || new Intl.Collator('ja', { numeric: true });
      const at = new Map(list.map((s, i) => [s, i]));
      const key = s => favTitleKeys.get(favWork(s)) || '';
      const num = v => (v === null || v === undefined || v === '' || !Number.isFinite(Number(v))) ? Infinity : Number(v);
      return list.sort((a, b) => {
        const ka = key(a), kb = key(b);
        return (ka < kb ? -1 : ka > kb ? 1 : 0)
          || favCollator.compare(favWork(a), favWork(b))
          || FAV_MEDIA.indexOf(a.media_type || 'subs') - FAV_MEDIA.indexOf(b.media_type || 'subs')
          || favCollator.compare(a.file || '', b.file || '')
          || (num(a.rowid) - num(b.rowid) || 0)
          || at.get(a) - at.get(b);
      });
    }

    // A new order is a new list: it starts at the page's top, as Media's sort does
    async function savedSetFavOrder(v) {
      store.set(FAV_ORDER_KEY, FAV_ORDERS.includes(v) ? v : 'newest');
      savedSyncExportBar();
      await favLoadTitleKeys();
      if (TAB !== 'saved' || savedPaneOpen !== 'favorites') return;
      showSavedSentences();
      window.scrollTo({ top: 0, behavior: 'instant' });
    }

    function updateSavedMeta() {
      const meta = document.getElementById('saved-meta');
      if (!meta) return;
      if (savedPaneOpen === 'reading') meta.textContent = savedWorks ? t('saved_reading_count', { n: fmt(savedReadingShown().length) }) : '';
      else if (savedPaneOpen === 'notes') meta.textContent = savedNotes ? t('saved_notes_count', { n: fmt(Object.values(savedNotes).reduce((a, l) => a + l.length, 0)) }) : '';
      else meta.textContent = t('saved_count', { n: fmt(favWorkChosen() ? favOrdered().length : savedSentences.length) });
      savedSyncExportBar();
    }

    // The note with Edit, or Add a note; Edit opens the field in its place. An empty note is no note.
    let favNoteEditing = null;
    function favNoteHtml(id) {
      const s = savedSentences.find(x => x.id === id);
      if (!s) return '<div class="fav-note" hidden></div>';
      if (favNoteEditing === id) {
        return `<div class="fav-note editing">
          <textarea class="rm-notes-textarea fav-note-input" rows="2" placeholder="${esc(t('favnote_placeholder'))}" aria-label="${esc(t('favnote_placeholder'))}">${esc(s.note || '')}</textarea>
          <div class="rm-notes-comp-actions">
            <button type="button" class="btn" onclick="favNoteEdit(null)">${esc(t('rm_notes_cancel'))}</button>
            <button type="button" class="btn primary" onclick="favNoteSave('${id}')">${esc(t(s.note ? 'rm_notes_update' : 'rm_notes_save'))}</button>
          </div>
        </div>`;
      }
      return s.note
        ? `<div class="fav-note"><div class="fav-note-text">${esc(s.note)}</div><button type="button" class="btn fav-note-btn" onclick="favNoteEdit('${id}')">${esc(t('rm_notes_edit'))}</button></div>`
        : `<div class="fav-note"><button type="button" class="btn fav-note-btn fav-note-add" onclick="favNoteEdit('${id}')">${esc(t('favnote_add'))}</button></div>`;
    }

    function favNoteRefresh(id) {
      if (favNoteEditing === id && !savedSentences.some(s => s.id === id)) favNoteEditing = null;
      const old = document.getElementById('card-' + id)?.querySelector('.fav-note');
      if (old) old.outerHTML = favNoteHtml(id);
    }

    // One field open at a time: another one closes, unsaved
    function favNoteEdit(id) {
      const was = favNoteEditing;
      favNoteEditing = id || null;
      if (was && was !== favNoteEditing) favNoteRefresh(was);
      if (!favNoteEditing) return;
      favNoteRefresh(id);
      const ta = document.getElementById('card-' + id)?.querySelector('.fav-note-input');
      if (!ta) { favNoteEditing = null; return; }
      bindNoteKeys(ta, () => favNoteSave(id), () => favNoteEdit(null));
      growNote(ta);
      try { ta.focus({ preventScroll: true }); ta.setSelectionRange(ta.value.length, ta.value.length); } catch (e) {}
    }

    function favNoteSave(id) {
      const ta = document.getElementById('card-' + id)?.querySelector('.fav-note-input');
      // The stored list first, as favSave: another tab's ★ or note since this one last read it stays
      savedSentences = loadSavedSentences();
      const s = savedSentences.find(x => x.id === id);
      if (ta && s) {
        const note = ta.value.trim();
        if (note !== (s.note || '')) {
          s.note = note;
          s.note_at = Date.now();
          store.set('savedSentences', JSON.stringify(savedSentences));
        }
      }
      favNoteEditing = null;
      favNoteRefresh(id);
    }

    function savedSplitKey(wkey) {
      const cut = wkey.indexOf(':');
      return { media: wkey.slice(0, cut), folder: wkey.slice(cut + 1) };
    }

    // A part's name without the author and work before it, as Reading mode's contents show it
    function savedShortPart(title, folder) {
      const s = String(title || '');
      const cut = folder ? s.indexOf(folder + '｜') : -1;
      return cut >= 0 && cut + folder.length + 1 < s.length ? s.slice(cut + folder.length + 1) : s;
    }

    function savedPlace(media, part, ratio, page) {
      const out = [];
      if (part) out.push(part);
      if (media === 'manga' && page) out.push(t('page_n', { n: fmt(page) }));
      else if (typeof ratio === 'number') out.push(`${Math.round(ratio * 100)}%`);
      return out.join(' · ');
    }

    const savedOffTag = () => `<span class="muted">${esc(LANG === 'ja' ? `（${t('saved_media_off')}）` : `(${t('saved_media_off')})`)}</span>`;

    const savedWorkBookmarks = w => rmWorkBookmarks(w || null);

    function savedReadingRows() {
      return Object.entries(savedWorks || {})
        .map(([wkey, w]) => ({ wkey, ...savedSplitKey(wkey), ...w }))
        .filter(w => w.file || savedWorkBookmarks(w).length > 0)
        .sort((a, b) => (b.updated_at || 0) - (a.updated_at || 0));
    }

    // The works the media bar shows: all, or one media's
    function savedReadingShown() {
      const all = savedReadingRows();
      return savedReadingMedia === 'all' ? all : all.filter(w => w.media === savedReadingMedia);
    }

    async function renderSavedReading() {
      const pane = document.querySelector('[data-saved-pane="reading"]');
      if (!savedWorks) {
        pane.innerHTML = `<div class="status-line" style="padding:2em;">${esc(t('loading'))}</div>`;
        try {
          const data = await fetch('/api/reading/state?titles=1').then(r => r.json());
          savedWorks = (data && data.works) || {};
        } catch (e) {
          if (isCancel(e)) return;
          pane.innerHTML = `<div class="error-text" style="padding:2em;">${esc(t('load_failed'))}</div>`;
          return;
        }
      }
      const all = savedReadingRows();
      // By media, as the Media tab's own bar: 全て, then each media that is on
      const kinds = MEDIAS.length > 1 ? MEDIAS : [];
      if (!kinds.includes(savedReadingMedia)) savedReadingMedia = 'all';
      const rows = savedReadingShown();
      pane._rows = rows;
      updateSavedMeta();
      const seg = kinds.length && all.length
        ? `<div class="seg saved-media-seg">${kinds.map(m => `<button type="button" class="seg-btn ${m === savedReadingMedia ? 'active' : ''}" onclick="savedSetReadingMedia('${m}')">${esc(mediaLabel(m, true))}</button>`).join('')}</div>`
        : '';
      if (!rows.length) {
        const none = all.length ? t('saved_no_reading_kind', { media: mediaLabel(savedReadingMedia) }) : t('saved_no_reading');
        pane.innerHTML = seg + `<div class="saved-empty">${esc(none)}</div>`;
        return;
      }
      pane.innerHTML = seg + `<div class="media-list">${rows.map((w, i) => {
        const on = !!MEDIA_ON[w.media];
        const where = w.file ? savedPlace(w.media, savedShortPart(w.part_title || w.file, w.folder), w.scroll_ratio, w.page) : '';
        const bms = savedWorkBookmarks(w);
        const bmLines = bms.map((bm, bi) => {
          const bmWhere = savedPlace(w.media, savedShortPart(bm.part_title || bm.label || bm.file, w.folder), bm.scroll_ratio, bm.page);
          const text = bm.name ? `${bm.name} · ${bmWhere}` : bmWhere;
          const lbl = `<span>${esc(t('saved_bookmark_at', { where: text }))}</span>`;
          const go = bms.length > 1 ? `<button type="button" class="btn saved-bm-go-btn" ${on ? '' : 'disabled'} onclick="savedOpenBookmark(${i}, ${bi})">${esc(t('rm_bookmark_go_one'))}</button>` : '';
          const x = `<button type="button" class="icon-btn saved-bm-x" title="${esc(t('rm_bookmark_delete_one'))}" aria-label="${esc(t('rm_bookmark_delete_one'))}" onclick="savedDeleteBookmark(${i}, ${bi})"><span>×</span></button>`;
          return `<div class="media-author saved-bm-line">${lbl}${go}${x}</div>`;
        }).join('');
        return `<div class="media-row saved-work-row">
          <span class="media-kind ${esc(w.media)}">${esc(t('kind_' + w.media))}</span>
          <span class="media-names">
            <div class="media-name">${esc(w.folder)}${on ? '' : ' ' + savedOffTag()}</div>
            ${where ? `<div class="media-author">${esc(where)}</div>` : ''}
            ${bms.length ? `<div class="saved-bm-list ${bms.length > SAVED_BM_SHOWN ? 'many' : ''}">${bmLines}</div>` : ''}
          </span>
          <span class="saved-row-actions">
            ${bms.length === 1 ? `<button type="button" class="btn" ${on ? '' : 'disabled'} onclick="savedOpenBookmark(${i}, 0)">${esc(t('rm_bookmark_go'))}</button>` : ''}
            ${w.file ? `<button type="button" class="btn primary" ${on ? '' : 'disabled'} onclick="savedOpenWork(${i}, false)">${esc(t('rm_continue'))}</button>` : ''}
            <button type="button" class="icon-btn saved-remove" title="${esc(t('saved_reading_remove', { name: w.folder }))}" aria-label="${esc(t('saved_reading_remove', { name: w.folder }))}" onclick="savedRemoveRow(${i})"><span>×</span></button>
          </span>
        </div>`;
      }).join('')}</div>`;
    }

    function savedSetReadingMedia(m) {
      savedReadingMedia = m;
      store.set('aobana_saved_reading_media', m);
      renderSavedReading();
    }

    // Removed works wait here while the Undo popup shows; each removal adds to the same Undo
    let savedUndoBatch = {};

    function savedRemoveRow(i) {
      const w = (document.querySelector('[data-saved-pane="reading"]')._rows || [])[i];
      if (w) savedRemoveWorks([w.wkey]);
    }

    async function savedRemoveWorks(keys) {
      const res = await apiPost('/api/reading/state', { remove: keys }).catch(() => null);
      if (!res || !res.removed) return;
      keys.forEach(k => { if (savedWorks) delete savedWorks[k]; });
      // Left 続きから読む while it was on its way: no Undo there, as leaving ends it
      if (savedPaneOpen !== 'reading') return;
      for (const [wkey, entry] of Object.entries(res.removed)) {
        if (!(wkey in savedUndoBatch)) savedUndoBatch[wkey] = entry;
      }
      renderSavedReading();
      savedUndoShow();
    }

    function savedUndoShow() {
      const n = Object.keys(savedUndoBatch).length;
      if (!n) return savedUndoDrop();
      let box = document.getElementById('saved-undo');
      if (!box) {
        box = document.createElement('div');
        box.id = 'saved-undo';
        box.className = 'saved-undo';
        box.setAttribute('role', 'status');
        box.innerHTML = `<span class="saved-undo-text"></span><button type="button" class="btn primary" onclick="savedUndo()">${esc(t('saved_undo'))}</button>`;
        document.getElementById('task-stack').insertBefore(box, document.getElementById('coverage-notice'));
      }
      box.querySelector('.saved-undo-text').textContent = t('saved_reading_removed', { n: fmt(n) });
    }

    function savedUndoDrop() {
      savedUndoBatch = {};
      document.getElementById('saved-undo')?.remove();
    }

    // Puts back every work removed since the popup appeared, each at its own place in the list
    async function savedUndo() {
      const batch = savedUndoBatch;
      savedUndoDrop();
      if (!Object.keys(batch).length) return;
      await apiPost('/api/reading/state', { restore: batch }).catch(() => null);
      savedWorks = null;
      if (savedPaneOpen === 'reading') renderSavedReading();
    }

    // Over 5 bookmarks a work, its list scrolls in its own box; × deletes at once
    const SAVED_BM_SHOWN = 5;

    async function savedDeleteBookmark(i, bi) {
      const w = (document.querySelector('[data-saved-pane="reading"]')._rows || [])[i];
      if (!w) return;
      const bm = savedWorkBookmarks(w)[bi];
      if (!bm) return;
      // Only this bookmark goes, so one added in Reading mode meanwhile stays
      const res = await apiPost('/api/reading/state', { media: w.media, folder: w.folder, work: { bookmark_remove: bm } }).catch(() => null);
      if (res && res.work && Array.isArray(res.work.bookmarks) && savedWorks && savedWorks[w.wkey]) {
        savedWorks[w.wkey] = { ...savedWorks[w.wkey], bookmarks: res.work.bookmarks };
        delete savedWorks[w.wkey].bookmark;
      }
      savedRedrawKeepingScroll();
    }

    // A redraw keeps each work's bookmark box where it was scrolled
    function savedRedrawKeepingScroll() {
      const pane = document.querySelector('[data-saved-pane="reading"]');
      const tops = [...pane.querySelectorAll('.saved-bm-list')].map(el => el.scrollTop);
      renderSavedReading();
      pane.querySelectorAll('.saved-bm-list').forEach((el, k) => { if (tops[k]) el.scrollTop = tops[k]; });
    }

    function savedOpenBookmark(i, bi = 0) {
      const w = (document.querySelector('[data-saved-pane="reading"]')._rows || [])[i];
      if (!w) return;
      const bm = savedWorkBookmarks(w)[bi];
      if (!bm) return;
      jumpToReadingMode({ media: w.media, folder: w.folder, file: bm.file, target: bm, explicitStart: true, toast: t('rm_bookmark_jumped') });
    }

    function savedOpenWork(i, toBookmark) {
      const w = (document.querySelector('[data-saved-pane="reading"]')._rows || [])[i];
      if (!w) return;
      if (toBookmark) {
        savedOpenBookmark(i, 0);
      } else {
        // Where it was left: Reading mode's own place for the work
        jumpToReadingMode({ media: w.media, folder: w.folder });
      }
    }

    function savedNoteGroups() {
      return Object.entries(savedNotes || {})
        .filter(([, list]) => Array.isArray(list) && list.length)
        .map(([wkey, notes]) => ({ wkey, ...savedSplitKey(wkey), notes, newest: Math.max(...notes.map(n => n.updated_at || n.created_at || 0)) }))
        .sort((a, b) => b.newest - a.newest);
    }

    const savedNotePlace = (n, g) => savedPlace(g.media, savedShortPart(n.part_title || n.file, g.folder), n.scroll_ratio, n.page);

    async function renderSavedNotes() {
      const pane = document.querySelector('[data-saved-pane="notes"]');
      if (!savedNotes) {
        pane.innerHTML = `<div class="status-line" style="padding:2em;">${esc(t('loading'))}</div>`;
        try {
          const data = await fetch('/api/reading/notes').then(r => r.json());
          savedNotes = (data && data.works) || {};
        } catch (e) {
          if (isCancel(e)) return;
          pane.innerHTML = `<div class="error-text" style="padding:2em;">${esc(t('load_failed'))}</div>`;
          return;
        }
      }
      const groups = savedNoteGroups();
      pane._groups = groups;
      updateSavedMeta();
      if (!groups.length) {
        pane.innerHTML = `<div class="saved-empty">${esc(t('saved_no_notes'))}</div>`;
        return;
      }
      const furi = !!rmNotesState.copyFuri;
      const bar = `<div class="saved-notes-toolbar">${rmNotesCopyRowsHtml()}<button type="button" class="btn saved-export-btn" onclick="exportOpen('notes')">${esc(t('export_open'))}</button></div>`;
      // Two tabs, メモ and 引用, each by work: a memo shows its quote in it, 引用 lists the quotes saved alone
      const rowsOf = kind => groups.map((g, gi) => ({ g, gi, list: savedNotesOfKind(g.notes, kind) })).filter(r => r.list.length);
      const count = kind => rowsOf(kind).reduce((a, r) => a + r.list.length, 0);
      const [kind, , countKey, emptyKey] = SAVED_NOTE_KINDS.find(([k]) => k === savedNotesKind);
      const seg = `<div class="seg seg-fit saved-notes-kind-seg">${SAVED_NOTE_KINDS.map(([k, label]) =>
        `<button type="button" class="seg-btn ${k === kind ? 'active' : ''}" onclick="savedSetNotesKind('${k}')">${esc(countLabel(t(label), count(k)))}</button>`).join('')}</div>`;
      const rows = rowsOf(kind);
      pane.innerHTML = seg + bar + (rows.length
        ? rows.map(r => savedNotesGroupHtml(r.g, r.gi, r.list, kind, countKey, furi)).join('')
        : `<div class="saved-empty">${esc(t(emptyKey))}</div>`);
      const ta = document.getElementById('saved-note-edit');
      if (ta) { rmAutoGrowTextarea(ta, false); try { ta.focus({ preventScroll: true }); } catch (e) {} }
    }

    const SAVED_NOTE_KINDS = [['memos', 'rm_notes_kind_memos', 'saved_notes_count', 'saved_no_memos'], ['quotes', 'rm_notes_kind_quotes', 'saved_quotes_count', 'saved_no_quotes']];
    const savedNotesOfKind = (notes, kind) => notes.filter(n => (kind === 'quotes') === rmNoteIsQuote(n));

    // The tab is kept like 続きから読む's media; an edit or a Delete waiting in the other tab is dropped
    function savedSetNotesKind(kind) {
      savedNotesKind = kind === 'quotes' ? 'quotes' : 'memos';
      store.set('aobana_saved_notes_kind', savedNotesKind);
      savedNoteEditing = null;
      savedNoteAsking = null;
      renderSavedNotes();
    }

    // One work's memos or quotes; ni is the note's place in the work's list, as savedNoteAt reads it
    function savedNotesGroupHtml(g, gi, list, kind, countKey, furi) {
      const on = !!MEDIA_ON[g.media];
      // 「メモと引用をコピー」 copies the whole work, memos with their quotes and the quotes saved alone,
      // from either tab; it is left out where it would copy the same as the tab's own button
      const both = g.notes.some(n => rmNoteIsQuote(n)) && g.notes.some(n => !rmNoteIsQuote(n))
        || (kind === 'memos' && list.some(n => rmNoteShownQuote(n, furi)));
      const items = list.map(n => {
        const ni = g.notes.indexOf(n);
        const q = rmNoteShownQuote(n, furi);
        const editing = savedNoteEditing && savedNoteEditing.wkey === g.wkey && savedNoteEditing.id === n.id;
        const asking = savedNoteAsking && savedNoteAsking.wkey === g.wkey && savedNoteAsking.id === n.id;
        return `<div class="rm-note-item${kind === 'quotes' ? ' is-quote' : ''}">
          <div class="rm-note-item-head">
            <button type="button" class="rm-note-place" ${on ? '' : 'disabled'} onclick="savedJumpNote(${gi}, ${ni})">${esc(savedNotePlace(n, g))}</button>
            <div class="rm-note-item-actions"${asking ? ' data-asking="1"' : ''}>
              <button type="button" class="btn" ${on ? '' : 'disabled'} onclick="savedJumpNote(${gi}, ${ni})">${esc(t('rm_notes_jump'))}</button>
              <button type="button" class="btn" onclick="savedCopyNotes(${gi}, ${ni}, true, this)">${esc(t('rm_notes_copy'))}</button>
              <button type="button" class="btn" onclick="exportOpen('notes', ${gi}, ${ni})">${esc(t('export_open'))}</button>
              <button type="button" class="btn" onclick="savedEditNote(${gi}, ${ni})">${esc(t('rm_notes_edit'))}</button>
              ${asking
                ? `<button type="button" class="btn" data-ask="1" onclick="savedAskDelete(null)">${esc(t('rm_notes_cancel'))}</button><button type="button" class="btn primary" data-ask="1" onclick="savedDeleteNote(${gi}, ${ni})">${esc(t('rm_notes_delete'))}</button>`
                : `<button type="button" class="btn" onclick="savedAskDelete(${gi}, ${ni}, this)">${esc(t('rm_notes_delete'))}</button>`}
            </div>
          </div>
          ${q ? `<div class="rm-note-item-quote">${esc(q)}</div>` : ''}
          ${editing
            ? `<textarea class="rm-notes-textarea" id="saved-note-edit" placeholder="${esc(t('rm_notes_placeholder'))}" oninput="rmAutoGrowTextarea(this)" onkeydown="if(!event.isComposing&&event.keyCode!==229&&(event.ctrlKey||event.metaKey)&&event.key==='Enter'){event.preventDefault();savedSaveNote(${gi}, ${ni});}">${esc(n.text || '')}</textarea>
              <div class="rm-notes-comp-actions">
                <button type="button" class="btn" onclick="savedEditNote(null)">${esc(t('rm_notes_cancel'))}</button>
                <button type="button" class="btn primary" onclick="savedSaveNote(${gi}, ${ni})">${esc(t('rm_notes_update'))}</button>
              </div>`
            : (n.text ? `<div class="rm-note-item-body">${esc(n.text)}</div>` : '')}
        </div>`;
      }).join('');
      const copyBtn = (withQuotes, key) => `<button type="button" class="btn" onclick="savedCopyNotes(${gi}, -1, ${withQuotes}, this, '${kind}')">${esc(t(key))}</button>`;
      return `<div class="panel saved-notes-group">
        <div class="saved-notes-group-head">
          <span class="media-kind ${esc(g.media)}">${esc(t('kind_' + g.media))}</span>
          <strong class="saved-notes-work">${esc(g.folder)}</strong>
          ${on ? '' : savedOffTag()}
          <span class="muted">${esc(t(countKey, { n: fmt(list.length) }))}</span>
          <div class="saved-notes-group-actions">
            <button type="button" class="btn" onclick="exportOpen('notes', ${gi}, -1)">${esc(t('export_open'))}</button>
            ${kind === 'quotes' ? copyBtn(true, 'rm_notes_copy_quotes') : copyBtn(false, 'rm_notes_copy_notes')}${both ? `<button type="button" class="btn" onclick="savedCopyNotes(${gi}, -1, true, this, 'all')">${esc(t('rm_notes_copy_notes_quotes'))}</button>` : ''}
          </div>
        </div>
        <div class="saved-notes-items">${items}</div>
      </div>`;
    }

    function savedNoteAt(gi, ni) {
      const g = (document.querySelector('[data-saved-pane="notes"]')._groups || [])[gi];
      return { g, n: g && ni != null && ni >= 0 ? g.notes[ni] : null };
    }

    // A save answers with the work's notes as stored; the part names the 保存 tab was given stay
    function savedKeepPartTitles(notes, before) {
      const byFile = new Map(before.filter(n => n.part_title).map(n => [n.file, n.part_title]));
      return notes.map(n => n.part_title || !byFile.has(n.file) ? n : { ...n, part_title: byFile.get(n.file) });
    }

    function savedJumpNote(gi, ni) {
      const { g, n } = savedNoteAt(gi, ni);
      if (!n) return;
      jumpToReadingMode({ media: g.media, folder: g.folder, file: n.file, target: n, explicitStart: true, toast: t('rm_notes_jumped') });
    }

    // One note (ni ≥ 0, with its quote) or the work's memos, quotes or both (kind 'all'), as the Notes drawer copies them
    async function savedCopyNotes(gi, ni, withQuotes, btn, kind = 'memos') {
      const { g, n } = savedNoteAt(gi, ni);
      if (!g) return;
      const md = rmFormatNotes(n ? [n] : kind === 'all' ? g.notes : savedNotesOfKind(g.notes, kind), !!rmNotesState.copyFuri, true, withQuotes, { work: g.folder, place: x => savedNotePlace(x, g) });
      if (!(await copyToClipboard(md))) return;
      // A control's words are its .lbl's data-label, not DOM text (core.js); read once, so a second press keeps them
      if (btn._label == null) btn._label = labelText(btn);
      clearTimeout(btn._copied);
      btn.textContent = t('copied');
      btn._copied = setTimeout(() => { btn.textContent = btn._label; }, 1500);
    }

    function savedEditNote(gi, ni) {
      const { g, n } = gi == null ? {} : savedNoteAt(gi, ni);
      savedNoteAsking = null;
      savedNoteEditing = n ? { wkey: g.wkey, id: n.id } : null;
      renderSavedNotes();
    }

    async function savedSaveNote(gi, ni) {
      const { g, n } = savedNoteAt(gi, ni);
      const ta = document.getElementById('saved-note-edit');
      const text = ta ? ta.value.trim() : '';
      // A memo keeps its text; a note with a quote may be left as the quote alone
      if (!n || (!text && !rmNoteShownQuote(n, false))) return;
      const res = await apiPost('/api/reading/notes', { media: g.media, folder: g.folder, note: { id: n.id, file: n.file, text } }).catch(() => null);
      if (!res || !Array.isArray(res.notes)) return;
      savedNotes[g.wkey] = savedKeepPartTitles(res.notes, g.notes);
      savedNoteEditing = null;
      renderSavedNotes();
    }

    // Delete asks once, on the note itself: Cancel appears before it, so a second click on the same place deletes
    async function savedAskDelete(gi, ni, btn) {
      const { g, n } = gi == null ? {} : savedNoteAt(gi, ni);
      const from = askRect(btn);
      savedNoteEditing = null;
      savedNoteAsking = n ? { wkey: g.wkey, id: n.id } : null;
      await renderSavedNotes();
      keepAskInPlace(document.querySelector('.rm-note-item-actions[data-asking]'), from);
    }

    async function savedDeleteNote(gi, ni) {
      const { g, n } = savedNoteAt(gi, ni);
      if (!n) return;
      const r = await fetch('/api/reading/notes', {
        method: 'DELETE',
        headers: { 'Content-Type': 'application/json', ...API_HEADERS },
        body: JSON.stringify({ media: g.media, folder: g.folder, id: n.id }),
      }).catch(() => null);
      if (!r || !r.ok) { checkFileBusy(r); return; }
      const data = await r.json();
      savedNoteAsking = null;
      if (Array.isArray(data.notes) && data.notes.length) savedNotes[g.wkey] = savedKeepPartTitles(data.notes, g.notes);
      else delete savedNotes[g.wkey];
      renderSavedNotes();
    }
