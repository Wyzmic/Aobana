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
    // The pane the address names; one that is not valid percent-encoding (#%E0) names none
    function savedHashPane() {
      try { return decodeURIComponent(location.hash.slice(1)).replace(/^saved-/, ''); } catch { return ''; }
    }

    function initSavedTab() {
      setTitle(t('tab_saved'));
      // The cards reuse the search tab's containers (toggleContext, the keyboard navigation), moved here
      document.querySelector('[data-saved-pane="favorites"]').append(document.getElementById('empty-state'), document.getElementById('results'));
      const kept = store.get('aobana_saved_tab');
      openKeptSubTab('saved', kept, 'favorites', savedPaneKnown(kept));
      const hash = savedHashPane();
      return openSavedPane(savedPaneKnown(hash) ? hash : 'favorites', false);
    }

    // The tab tapped while open (app.js): the open pane's list as it now stands, asked for before it is
    // drawn, so nothing blinks. Left as it is while a note is written or asked about, 選択 is on or an
    // Undo waits
    async function refreshSavedPane() {
      const pane = savedPaneOpen;
      if (savedNoteEditing || savedNoteAsking || favNoteEditing || favPicking || Object.keys(savedUndoBatch).length) return;
      if (pane === 'favorites') {
        savedSentences = loadSavedSentences();
        unstarredAt.clear();
        savedFavoritesReady = false;
        return openSavedPane(pane, false);
      }
      let data = null;
      // A failed answer leaves the list as it stands: its body read as data emptied it
      try { data = await fetch(pane === 'reading' ? '/api/reading/state?titles=1' : '/api/reading/notes').then(okJson); }
      catch (e) { return; }
      if (savedPaneOpen !== pane || savedNoteEditing || savedNoteAsking || favPicking) return;
      if (pane === 'reading') savedWorks = (data && data.works) || {};
      else savedNotes = (data && data.works) || {};
      return openSavedPane(pane, false);
    }

    window.addEventListener('hashchange', () => {
      if (TAB !== 'saved') return;
      const hash = savedHashPane();
      if (savedPaneKnown(hash) && hash !== savedPaneOpen) openSavedPane(hash, false);
    });

    // お気に入り asks the server where each ★ is now and which have audio (favorites.js relocateSaved), once
    // a page. Unanswered (the server starting, or gone a moment), the ★s would show no ▶ until the
    // page loads again: it is asked again 2, 4, 8 and 16 s later while お気に入り is open, and on its
    // next opening
    function relocateFavorites(tries = 0) {
      savedFavoritesReady = true;
      return relocateSaved().then(ok => ok !== false, () => false).then(answered => {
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
      // Select mode is one pane's: another pane ends it, its ticks with it
      if (favPicking && pane !== savedPaneOpen) savedSelToggle(false);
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
      // Settled once the pane is drawn with what its first answers bring (app.js#settleTabPanel)
      if (pane === 'favorites') {
        showSavedSentences();
        const keys = favLoadTitleKeys().then(learned => { if (learned && savedPaneOpen === 'favorites') showSavedSentences(); });
        return Promise.allSettled([keys, savedFavoritesReady ? null : relocateFavorites()]);
      }
      return pane === 'reading' ? renderSavedReading() : renderSavedNotes();
    }

    // お気に入り's toolbar while it has a sentence: its order, and Export (exports.js) for the whole
    // list in that order
    function savedSyncExportBar() {
      const bar = document.querySelector('[data-export-bar="favorites"]');
      if (!bar) return;
      const order = favOrder();
      const works = savedSentences.length ? favWorks() : [];
      const work = favWorkChosen();
      // 選択 turns Select mode on (完了 while it is on, its bar at the foot: savedSelBar); Export
      // here is the whole list's, gone while the bar has its own
      const pickRow = `${savedSelButtonHTML()}${favPicking ? '' : `<button type="button" class="btn" onclick="exportOpen('favorites')">${esc(t('export_open'))}</button>`}`;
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
          title: t('fav_work_title'), left: true, sized: false, onChange: savedSetFavWork });
      }
      bar.hidden = !html;
      favRenderUnreadableNotice();
      savedSelBar();
    }

    // Notice shown on Favorites when localStorage held an unreadable savedSentences backup.
    function favRenderUnreadableNotice() {
      const pane = document.querySelector('[data-saved-pane="favorites"]');
      if (!pane) return;
      const keys = typeof unreadableSavedKeys === 'function' ? unreadableSavedKeys() : [];
      let box = document.getElementById('fav-unreadable-notice');
      if (!keys.length) { if (box) box.remove(); return; }
      if (!box) {
        box = document.createElement('div');
        box.id = 'fav-unreadable-notice';
        box.className = 'notice warn fav-unreadable-notice';
        box.setAttribute('role', 'alert');
        const bar = pane.querySelector('[data-export-bar="favorites"]');
        if (bar) bar.after(box); else pane.prepend(box);
      }
      const asking = box.dataset.asking === '1';
      box.innerHTML = `<div>${esc(t('fav_unreadable_notice'))}</div>`
        + (asking ? `<div>${esc(t('fav_unreadable_delete_ask'))}</div>` : '')
        + `<div class="btns" style="margin-top:0.5em;"><button type="button" class="btn" onclick="downloadUnreadableSaved()">${esc(t('fav_unreadable_download'))}</button>`
        + (asking
          ? `<button type="button" class="btn" onclick="favUnreadableAsk(false)">${esc(t('rm_notes_cancel'))}</button><button type="button" class="btn primary" onclick="favUnreadableDelete()">${esc(t('fav_unreadable_delete_yes'))}</button>`
          : `<button type="button" class="btn" onclick="favUnreadableAsk(true)">${esc(t('fav_unreadable_delete'))}</button>`)
        + '</div>';
    }

    // 削除 asks on the notice itself, as a note's Delete does: the question, then Cancel and the confirming Delete
    function favUnreadableAsk(on) {
      const box = document.getElementById('fav-unreadable-notice');
      if (!box) return;
      if (on) box.dataset.asking = '1'; else delete box.dataset.asking;
      favRenderUnreadableNotice();
    }
    // The kept copies go, and the notice with them
    function favUnreadableDelete() {
      const box = document.getElementById('fav-unreadable-notice');
      if (box) delete box.dataset.asking;
      removeUnreadableSaved();
      favRenderUnreadableNotice();
    }

    // 新しい順 is the list as saved, 古い順 the other way. 作品順 goes work by work in Media's title
    // order (the server's Shift-JIS key), each work's sentences in their order there. メモ付きを先に puts
    // the sentences with a note first, each part newest first.
    const FAV_ORDERS = ['newest', 'oldest', 'work', 'notes'];
    const FAV_ORDER_KEY = 'aobana_saved_order';
    const FAV_MEDIA = MEDIA_SHOWN;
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
    // list shows. 選択 turns Select mode on in お気に入り or in 読書メモ: each item gets a checkbox,
    // a press anywhere on it ticks it, and the bar at the foot counts the ticks, with Export for them
    // and a clear. Another work takes the favorites' ticks away; 完了, another pane, or leaving the
    // tab ends Select mode.
    const FAV_WORK_KEY = 'aobana_saved_work';
    const favWorkKey = s => `${s.media_type || 'subs'}|${favWork(s)}`;
    let favPicking = false;
    const favPicked = new Set();
    const notePicked = new Set();
    const savedNoteKey = (g, n) => JSON.stringify([g.wkey, n.id]);

    function savedSelButtonHTML() {
      return `<button type="button" class="btn saved-sel-btn" aria-pressed="${favPicking}" onclick="savedSelToggle()">${esc(t(favPicking ? 'fav_pick_done' : 'fav_pick'))}</button>`;
    }

    // The ticked favorites in the pane's order, and the ticked notes by work as the pane lists them
    const savedPickedFavs = () => favOrdered().filter(s => favPicked.has(s.id));
    function savedPickedNoteGroups() {
      const groups = (document.querySelector('[data-saved-pane="notes"]') || {})._groups || [];
      return groups.map(g => ({ g, list: g.notes.filter(n => notePicked.has(savedNoteKey(g, n))) })).filter(r => r.list.length);
    }

    // An item's checkbox: a real one, named by the item's own words, without furigana
    function savedSelBoxHTML(attr, key, on, label) {
      const name = String(label || '').replace(/\s+/g, ' ').trim();
      return `<input type="checkbox" class="sel-box" ${attr}="${esc(key)}"${on ? ' checked' : ''} aria-label="${esc(name.length > 80 ? name.slice(0, 80) + '…' : name)}">`;
    }
    function favSelBoxHTML(id, on) {
      const s = savedSentences.find(x => x.id === id);
      return savedSelBoxHTML('data-sel-fav', id, on, s ? exportPlainLine(s.display_line || s.line) : id);
    }

    function savedSelToggle(on = !favPicking) {
      favPicking = !!on;
      favPicked.clear();
      notePicked.clear();
      document.getElementById('results')?.classList.toggle('fav-picking', favPicking);
      document.querySelectorAll('#results .card').forEach(favPickSyncCard);
      savedSyncExportBar();
      if (savedPaneOpen === 'notes' && savedNotes) renderSavedNotes();
      savedSelBar();
    }

    // Every item the open pane lists, ticked
    function savedSelAll() {
      if (savedPaneOpen === 'favorites') favOrdered().forEach(s => favPicked.add(s.id));
      else if (savedPaneOpen === 'notes') {
        ((document.querySelector('[data-saved-pane="notes"]') || {})._groups || [])
          .forEach(g => savedNotesOfKind(g.notes, savedNotesKind).forEach(n => notePicked.add(savedNoteKey(g, n))));
      }
      savedSelSync();
    }
    function savedSelClear() {
      favPicked.clear();
      notePicked.clear();
      savedSelSync();
    }

    // A favorite keeps when, in ms, a note in s (the notes' own times); the mark says the day, the
    // year too for another year's
    const savedDoneAt = (item, inSeconds) => {
      const v = Number(item && item.exported_at);
      return Number.isFinite(v) && v > 0 ? (inSeconds ? v * 1000 : v) : 0;
    };
    function savedDoneHTML(ms) {
      if (!ms) return '';
      const d = new Date(ms), md = `${d.getMonth() + 1}/${d.getDate()}`;
      const date = d.getFullYear() === new Date().getFullYear() ? md : LANG === 'ja' ? `${d.getFullYear()}/${md}` : `${md}/${d.getFullYear()}`;
      return `<span class="saved-done">${esc(t('export_done_mark', { date }))}</span>`;
    }

    // The items of the open pane never exported: what 「未書き出しを選択」 ticks
    function savedSelNewKeys() {
      if (savedPaneOpen === 'favorites') return favOrdered().filter(s => !savedDoneAt(s)).map(s => s.id);
      if (savedPaneOpen !== 'notes') return [];
      return ((document.querySelector('[data-saved-pane="notes"]') || {})._groups || [])
        .flatMap(g => savedNotesOfKind(g.notes, savedNotesKind).filter(n => !savedDoneAt(n, true)).map(n => savedNoteKey(g, n)));
    }
    // Ticks those alone, so Export sends only what no export has written yet
    function savedSelNew() {
      favPicked.clear();
      notePicked.clear();
      savedSelNewKeys().forEach(k => (savedPaneOpen === 'favorites' ? favPicked : notePicked).add(k));
      savedSelSync();
    }

    // Each checkbox drawn to its tick, and the bar's count
    function savedSelSync() {
      document.querySelectorAll('#results .card').forEach(favPickSyncCard);
      document.querySelectorAll('[data-saved-pane="notes"] .sel-box[data-sel-note]').forEach(box => {
        box.checked = notePicked.has(box.dataset.selNote);
        box.closest('.rm-note-item')?.classList.toggle('sel-picked', box.checked);
      });
      savedSelBar();
    }

    // How many the open pane has ticked
    const savedSelCount = () => savedPaneOpen === 'favorites' ? savedPickedFavs().length
      : savedPickedNoteGroups().reduce((a, r) => a + r.list.length, 0);
    // Export of the ticks, to the open pane's own folder
    function savedSelExport() {
      if (!savedSelCount()) return;
      if (savedPaneOpen === 'favorites') exportOpen('favorites');
      else exportOpen('notes', 'picked');
    }

    // The bar at the foot while Select mode is on in お気に入り or 読書メモ: how many are ticked (read
    // out as it changes), すべて選択 for the open pane, a clear, Export and 完了
    function savedSelBar() {
      let bar = document.getElementById('saved-sel-bar');
      if (!(favPicking && TAB === 'saved' && (savedPaneOpen === 'favorites' || savedPaneOpen === 'notes'))) {
        bar?.remove();
        return;
      }
      if (!bar) {
        bar = document.createElement('div');
        bar.id = 'saved-sel-bar';
        bar.className = 'saved-sel-bar';
        bar.setAttribute('role', 'region');
        bar.setAttribute('aria-label', t('sel_bar'));
        bar.innerHTML = `<span class="saved-sel-count" aria-live="polite"></span>
          <div class="saved-sel-btns">
            <button type="button" class="btn" onclick="savedSelAll()">${esc(t('fav_pick_all'))}</button>
            <button type="button" class="btn" data-sel="new" onclick="savedSelNew()">${esc(t('fav_pick_new'))}</button>
            <button type="button" class="btn" data-sel="clear" onclick="savedSelClear()">${esc(t('fav_pick_none'))}</button>
            <button type="button" class="btn primary" data-sel="export" onclick="savedSelExport()">${esc(t('export_open'))}</button>
            <button type="button" class="btn" onclick="savedSelToggle(false)">${esc(t('fav_pick_done'))}</button>
          </div>`;
        document.getElementById('task-stack').insertBefore(bar, document.getElementById('coverage-notice'));
      }
      const n = savedSelCount();
      const text = t('fav_picked', { n: fmt(n) });
      const count = bar.querySelector('.saved-sel-count');
      if (count.textContent !== text) count.textContent = text;
      bar.querySelector('[data-sel="clear"]').disabled = !n;
      bar.querySelector('[data-sel="new"]').disabled = !savedSelNewKeys().length;
      bar.querySelector('[data-sel="export"]').disabled = !n;
    }
    // A page kept by the browser for Back comes back out of Select mode, as a tab left
    window.addEventListener('pagehide', () => { if (favPicking) savedSelToggle(false); });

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

    // A card in Select mode carries its checkbox, ticked or not; out of it, none
    function favPickSyncCard(card) {
      const id = card.id.replace(/^card-/, '');
      const on = favPicking && favPicked.has(id);
      card.classList.toggle('fav-picked', on);
      let box = card.querySelector(':scope > .sel-box');
      if (favPicking && !box) {
        card.insertAdjacentHTML('afterbegin', favSelBoxHTML(id, on));
        box = card.querySelector(':scope > .sel-box');
      } else if (!favPicking && box) {
        box.remove();
        box = null;
      }
      if (box) box.checked = on;
    }
    // The item a press in Select mode ticks: a favorite's card, or a note in 読書メモ
    function savedSelItem(target) {
      if (!favPicking || TAB !== 'saved') return null;
      if (savedPaneOpen === 'favorites') return target.closest?.('#results .card') || null;
      if (savedPaneOpen === 'notes') return target.closest?.('[data-saved-pane="notes"] .rm-note-item') || null;
      return null;
    }
    function savedSelFlip(item, on) {
      const box = item.querySelector('.sel-box');
      if (!box) return;
      const key = box.dataset.selFav ?? box.dataset.selNote;
      const set = box.dataset.selFav != null ? favPicked : notePicked;
      on = on ?? !set.has(key);
      if (on) set.add(key); else set.delete(key);
      box.checked = on;
      item.classList.toggle(box.dataset.selFav != null ? 'fav-picked' : 'sel-picked', on);
      savedSelBar();
    }
    // In Select mode a press anywhere on an item ticks it, before any button inside it acts; the
    // checkbox itself ticks as a checkbox does, by a press or by Space, and says so (change)
    function favPickEvent(e) {
      const item = savedSelItem(e.target);
      if (!item || e.target.closest?.('.sel-box')) return;
      e.preventDefault();
      e.stopPropagation();
      savedSelFlip(item);
    }
    document.addEventListener('click', favPickEvent, true);
    document.addEventListener('change', e => {
      const box = e.target.closest?.('.sel-box');
      const item = box && savedSelItem(box);
      if (item) savedSelFlip(item, box.checked);
    });
    // A tap that ticks an item is no lookup. Yomitan reads a tap as the finger lifts, so the point is
    // covered from the touch on (core.js makeShield), inside the item, where the click then ticks it.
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
      if ((e.pointerType !== 'touch' && e.pointerType !== 'pen') || !e.isPrimary) return;
      const card = savedSelItem(e.target);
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
      savedSyncOpenExports();
    }
    // 書き出しフォルダを開く beside the heading, on the two lists that export: お気に入り's or 読書メモ's
    // folder in Exports. Not on a phone, whose file manager the server cannot open.
    function savedSyncOpenExports() {
      const row = document.querySelector('#saved-head .saved-head-row');
      if (!row) return;
      let btn = document.getElementById('saved-open-exports');
      if (!btn) {
        btn = document.createElement('button');
        btn.type = 'button';
        btn.id = 'saved-open-exports';
        btn.className = 'btn saved-open-exports';
        btn.addEventListener('click', savedOpenExports);
        row.appendChild(btn);
      }
      // Below 640 px the folder alone, its name as its tooltip and label: the heading's line keeps it
      const label = t('saved_open_exports');
      if (btn.dataset.label !== label) {
        btn.dataset.label = label;
        btn.title = label;
        btn.setAttribute('aria-label', label);
        btn.innerHTML = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/></svg><span class="saved-open-text">${esc(label)}</span>`;
      }
      btn.hidden = (typeof ON_PHONE !== 'undefined' && ON_PHONE) || !['favorites', 'notes'].includes(savedPaneOpen);
    }
    async function savedOpenExports() {
      const btn = document.getElementById('saved-open-exports');
      btn.nextElementSibling?.classList.contains('saved-open-err') && btn.nextElementSibling.remove();
      const res = await apiPost('/api/export/open-folder', { kind: savedPaneOpen }).catch(() => null);
      if (res && res.ok) return;
      const msg = document.createElement('span');
      msg.className = 'muted saved-open-err';
      msg.setAttribute('role', 'status');
      msg.textContent = res && res.error === 'inside_media' ? t('saved_open_err_media', { folder: res.folder || '' })
        : revealErrText(res);
      btn.after(msg);
    }

    // A redraw never takes out the field being typed in: the new list is put in around it, so its text, its
    // cursor and what an input method has not ended yet stay. A field the new list has no place for (another
    // work chosen) leaves its text here, and its note opens with it when it is drawn again.
    const savedDrafts = new Map();
    const SAVED_FIELD = 'textarea[data-note-key]';
    const favNoteKey = id => 'fav:' + id;
    const savedKeyEditing = key => (!!favNoteEditing && key === favNoteKey(favNoteEditing))
      || (!!savedNoteEditing && key === JSON.stringify([savedNoteEditing.wkey, savedNoteEditing.id]));
    function savedDraw(el, fresh) {
      if (typeof fresh === 'string') { const box = document.createElement('div'); box.innerHTML = fresh; fresh = box; }
      const field = el.querySelector(SAVED_FIELD);
      const spot = field && [...fresh.querySelectorAll(SAVED_FIELD)].find(f => f.dataset.noteKey === field.dataset.noteKey);
      if (field && !spot) savedDrafts.set(field.dataset.noteKey, field.value);
      for (const key of [...savedDrafts.keys()]) if (!savedKeyEditing(key)) savedDrafts.delete(key);
      if (!spot) { el.replaceChildren(...fresh.childNodes); savedFieldReady(el); return; }
      for (let old = el, now = fresh; old !== field;) {
        const a = [...old.children].find(c => c.contains(field)), b = [...now.children].find(c => c.contains(spot));
        const kids = [...now.childNodes], at = kids.indexOf(b);
        [...old.childNodes].forEach(n => { if (n !== a) n.remove(); });
        a.before(...kids.slice(0, at));
        a.after(...kids.slice(at + 1));
        const keep = n => a === field && n === 'style';
        [...a.attributes].forEach(x => { if (!b.hasAttribute(x.name) && !keep(x.name)) a.removeAttribute(x.name); });
        [...b.attributes].forEach(x => { if (!keep(x.name)) a.setAttribute(x.name, x.value); });
        old = a;
        now = b;
      }
    }
    // A field just drawn: its size, and a favorite's keys (a reading note's are in its own markup)
    function savedFieldReady(el) {
      const ta = el.querySelector(SAVED_FIELD);
      if (!ta) return;
      if (ta.id === 'saved-note-edit') { rmAutoGrowTextarea(ta, false); try { ta.focus({ preventScroll: true }); } catch (e) {} return; }
      const id = favNoteEditing;
      bindNoteKeys(ta, () => favNoteSave(id), () => favNoteEdit(null));
      growNote(ta);
    }

    // The note with Edit, or Add a note; Edit opens the field in its place. An empty note is no note.
    let favNoteEditing = null;
    let favNoteOpenedWith = '';
    function favNoteHtml(id) {
      const s = savedSentences.find(x => x.id === id);
      if (!s) return '<div class="fav-note" hidden></div>';
      if (favNoteEditing === id) {
        return `<div class="fav-note editing">
          <textarea class="rm-notes-textarea fav-note-input" rows="2" data-note-key="${esc(favNoteKey(id))}" placeholder="${esc(t('favnote_placeholder'))}" aria-label="${esc(t('favnote_placeholder'))}">${esc(savedDrafts.get(favNoteKey(id)) ?? (s.note || ''))}</textarea>
          <div class="rm-notes-comp-actions">
            <button type="button" class="btn" onclick="favNoteEdit(null)">${esc(t('rm_notes_cancel'))}</button>
            <button type="button" class="btn primary" onclick="favNoteSave('${id}')">${esc(t(s.note ? 'rm_notes_update' : 'rm_notes_save'))}</button>
          </div>
        </div>`;
      }
      // 「書き出し済み」 at the row's end, where an export wrote it
      const done = savedDoneHTML(savedDoneAt(s));
      return s.note
        ? `<div class="fav-note"><div class="fav-note-text">${esc(s.note)}</div><button type="button" class="btn fav-note-btn" onclick="favNoteEdit('${id}')">${esc(t('rm_notes_edit'))}</button>${done}</div>`
        : `<div class="fav-note"><button type="button" class="btn fav-note-btn fav-note-add" onclick="favNoteEdit('${id}')">${esc(t('favnote_add'))}</button>${done}</div>`;
    }

    function favNoteRefresh(id) {
      if (favNoteEditing === id && !savedSentences.some(s => s.id === id)) favNoteEditing = null;
      const old = document.getElementById('card-' + id)?.querySelector('.fav-note');
      if (!old) return;
      const box = document.createElement('div');
      box.innerHTML = favNoteHtml(id);
      old.className = box.firstElementChild.className;
      old.hidden = box.firstElementChild.hidden;
      savedDraw(old, box.firstElementChild);
    }

    // One field open at a time: another one closes, unsaved
    function favNoteEdit(id) {
      const was = favNoteEditing;
      favNoteEditing = id || null;
      if (was && was !== favNoteEditing) favNoteRefresh(was);
      if (!favNoteEditing) { favNoteOpenedWith = ''; favRedrawIfWaiting(); return; }
      const opened = savedSentences.find(x => x.id === id);
      favNoteOpenedWith = opened ? (opened.note || '') : '';
      favNoteRefresh(id);
      const ta = document.getElementById('card-' + id)?.querySelector('.fav-note-input');
      if (!ta) { favNoteEditing = null; favNoteOpenedWith = ''; return; }
      try { ta.focus({ preventScroll: true }); ta.setSelectionRange(ta.value.length, ta.value.length); } catch (e) {}
    }

    function favNoteSave(id) {
      const ta = document.getElementById('card-' + id)?.querySelector('.fav-note-input');
      const card = document.getElementById('card-' + id);
      const note = ta ? ta.value.trim() : '';
      const openedWith = favNoteOpenedWith;
      // The stored list first, as favSave: another tab's ★ or note since this one last read it stays
      savedSentences = loadSavedSentences();
      let s = savedSentences.find(x => x.id === id);
      if (ta && !s && note) {
        // Another tab removed this favorite while the note was being typed: restore it with the note
        const data = typeof starRow === 'function' ? starRow(card?.querySelector('[data-star]')) : null;
        if (data) {
          favStoredRow(id, data);
          data.note = note;
          data.note_at = Date.now();
          savedSentences.unshift(data);
          if (!store.set('savedSentences', JSON.stringify(savedSentences))) {
            savedSentences = loadSavedSentences();
            favStorageFullNotice();
            // Storage full: the field stays open with the note typed, beside the warning
            favSyncStars(id, false);
            updateSavedMeta();
            return;
          }
          favSyncStars(id, true);
          updateSavedMeta();
        }
      } else if (ta && s) {
        // If another tab changed the note while this field was open, join both (other tab first)
        const storedNote = s.note || '';
        const nextNote = storedNote !== openedWith ? joinFavNote(storedNote, note) : note;
        if (nextNote !== storedNote) {
          s.note = nextNote;
          s.note_at = Date.now();
          if (!store.set('savedSentences', JSON.stringify(savedSentences))) {
            savedSentences = loadSavedSentences();
            favStorageFullNotice();
            return;
          }
        }
      }
      favNoteEditing = null;
      favNoteOpenedWith = '';
      favNoteRefresh(id);
      favRedrawIfWaiting();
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
        waitHtml(pane, `<div class="status-line" style="padding:2em;">${esc(t('loading'))}</div>`);
        try {
          const data = await fetch('/api/reading/state?titles=1').then(okJson);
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
          const x = `<button type="button" class="icon-btn saved-bm-x" aria-label="${esc(t('rm_bookmark_delete_one'))}" onclick="savedDeleteBookmark(${i}, ${bi})">${CLOSE_SVG}</button>`;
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
            <button type="button" class="icon-btn saved-remove" aria-label="${esc(t('saved_reading_remove', { name: w.folder }))}" onclick="savedRemoveRow(${i})">${CLOSE_SVG}</button>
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
    let savedUndoing = false;

    function savedRemoveRow(i) {
      const w = (document.querySelector('[data-saved-pane="reading"]')._rows || [])[i];
      if (w) savedRemoveWorks([w.wkey]);
    }

    async function savedRemoveWorks(keys) {
      const res = await apiPost('/api/reading/state', { remove: keys }).catch(() => null);
      if (!res || !res.removed) { savedNoteFailed(res); return; }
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

    // Puts back every work removed since the popup appeared, each at its own place in the list. The works
    // live only here until the server has them: a save that failed keeps the button, or shows it again
    // when 続きから読む was left meanwhile
    async function savedUndo() {
      const batch = { ...savedUndoBatch };
      if (savedUndoing || !Object.keys(batch).length) return;
      savedUndoing = true;
      const res = await apiPost('/api/reading/state', { restore: batch }).catch(() => null);
      savedUndoing = false;
      if (!res || !res.ok) {
        savedUndoBatch = { ...batch, ...savedUndoBatch };
        savedUndoShow();
        savedNoteFailed(res);
        return;
      }
      for (const wkey of Object.keys(batch)) delete savedUndoBatch[wkey];
      savedUndoShow();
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
      if (!res || !res.work) { savedNoteFailed(res); return; }
      if (Array.isArray(res.work.bookmarks) && savedWorks && savedWorks[w.wkey]) {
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
      openWorkHere({ media: w.media, folder: w.folder, file: bm.file, target: bm, explicitStart: true, toast: t('rm_bookmark_jumped') });
    }

    function savedOpenWork(i, toBookmark) {
      const w = (document.querySelector('[data-saved-pane="reading"]')._rows || [])[i];
      if (!w) return;
      if (toBookmark) {
        savedOpenBookmark(i, 0);
      } else {
        // Where it was left: Reading mode's own place for the work
        openWorkHere({ media: w.media, folder: w.folder });
      }
    }

    function savedNoteGroups() {
      return Object.entries(savedNotes || {})
        .filter(([, list]) => Array.isArray(list) && list.length)
        .map(([wkey, notes]) => ({ wkey, ...savedSplitKey(wkey), notes, newest: Math.max(...notes.map(n => n.updated_at || n.created_at || 0)) }))
        .sort((a, b) => b.newest - a.newest);
    }

    const savedNotePlace = (n, g) => savedPlace(g.media, savedShortPart(n.part_title || n.file, g.folder), n.scroll_ratio, n.page);

    // A note's quote in an audiobook, or in a book its audiobook says, has a ▶: the whole
    // sentences it stands on, as its export's audio. Asked once for the notes as loaded, the buttons
    // put in when the answer comes. Never stored with the note: a note keeps its words, not its audio.
    // The tab keeps the last answer (sessionStorage), so a reload draws the ▶ in its first frame and the
    // quote does not move right under it when the answer comes
    const SAVED_VOICES_KEY = 'aobana_saved_note_voices';
    let savedNoteVoices = (() => { try { return new Map(JSON.parse(sessionStorage.getItem(SAVED_VOICES_KEY) || '[]')); } catch (e) { return new Map(); } })();
    let savedNoteVoicesFor = null;
    function savedNoteVoiceButton(key) {
      const voice = savedNoteVoices.get(key);
      return voice ? audioButton({ media_type: 'epub', voice }) : '';
    }
    async function savedNoteVoicesLoad(groups) {
      if (savedNoteVoicesFor === savedNotes || typeof exportNoteCard !== 'function') return;
      const asked = savedNotes;
      savedNoteVoicesFor = asked;
      const wanted = [];
      for (const g of groups) {
        if (!MEDIA_ON.audio || (g.media === 'epub' ? !MEDIA_ON.epub : g.media !== 'audio')) continue;
        for (const n of g.notes) {
          const card = exportNoteCard(n, g, false);
          const ask = g.media === 'audio' ? card.audio : card.match;
          if (ask) wanted.push([savedNoteKey(g, n), ask]);
        }
      }
      if (!wanted.length) return;
      const res = await apiPost('/api/export/voices', { matches: wanted.map(w => w[1]) }).catch(() => null);
      if (asked !== savedNotes || !res || !Array.isArray(res.voices)) { if (asked === savedNotes) savedNoteVoicesFor = null; return; }
      savedNoteVoices = new Map(wanted.map((w, i) => [w[0], res.voices[i]]).filter(v => v[1]));
      try { sessionStorage.setItem(SAVED_VOICES_KEY, JSON.stringify([...savedNoteVoices])); } catch (e) {}
      // The kept answer may be out of date (a re-index moves rows, an audiobook gone): the new one wins
      for (const box of document.querySelectorAll('.rm-note-item-quote[data-voice-key]')) {
        const old = box.querySelector(':scope > .audio-play'), html = savedNoteVoiceButton(box.dataset.voiceKey);
        if (old && old.outerHTML === html) continue;
        if (old) old.remove();
        if (html) box.insertAdjacentHTML('afterbegin', html);
      }
    }

    async function renderSavedNotes() {
      const pane = document.querySelector('[data-saved-pane="notes"]');
      if (!savedNotes) {
        const box = document.createElement('div');
        waitHtml(box, `<div class="status-line" style="padding:2em;">${esc(t('loading'))}</div>`);
        savedDraw(pane, box);
        try {
          const data = await fetch('/api/reading/notes').then(okJson);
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
        savedDraw(pane, `<div class="saved-empty">${esc(t('saved_no_notes'))}</div>`);
        return;
      }
      const furi = !!rmNotesState.copyFuri;
      // 選択 as in お気に入り; while it is on, the bar at the foot has Export
      pane.classList.toggle('saved-sel', favPicking);
      const bar = `<div class="saved-notes-toolbar">${rmNotesCopyRowsHtml()}<div class="saved-notes-toolbar-btns">${savedSelButtonHTML()}${favPicking ? '' : `<button type="button" class="btn saved-export-btn" onclick="exportOpen('notes')">${esc(t('export_open'))}</button>`}</div></div>`;
      // Two tabs, メモ and 引用, each by work: a memo shows its quote in it, 引用 lists the quotes saved alone
      const rowsOf = kind => groups.map((g, gi) => ({ g, gi, list: savedNotesOfKind(g.notes, kind) })).filter(r => r.list.length);
      const count = kind => rowsOf(kind).reduce((a, r) => a + r.list.length, 0);
      const [kind, , countKey, emptyKey] = SAVED_NOTE_KINDS.find(([k]) => k === savedNotesKind);
      const seg = `<div class="seg seg-fit saved-notes-kind-seg">${SAVED_NOTE_KINDS.map(([k, label]) =>
        `<button type="button" class="seg-btn ${k === kind ? 'active' : ''}" onclick="savedSetNotesKind('${k}')">${esc(countLabel(t(label), count(k)))}</button>`).join('')}</div>`;
      const rows = rowsOf(kind);
      savedDraw(pane, seg + bar + (rows.length
        ? rows.map(r => savedNotesGroupHtml(r.g, r.gi, r.list, kind, countKey, furi)).join('')
        : `<div class="saved-empty">${esc(t(emptyKey))}</div>`));
      savedNoteVoicesLoad(groups);
    }

    const SAVED_NOTE_KINDS = [['memos', 'rm_notes_kind_memos', 'saved_notes_count', 'saved_no_memos'], ['quotes', 'rm_notes_kind_quotes', 'saved_quotes_count', 'saved_no_quotes']];
    const savedNotesOfKind = (notes, kind) => notes.filter(n => (kind === 'quotes') === rmNoteIsQuote(n));

    // The tab is kept like 続きから読む's media; an edit or a Delete waiting in the other tab is dropped
    function savedSetNotesKind(kind) {
      savedNotesKind = kind === 'quotes' ? 'quotes' : 'memos';
      store.set('aobana_saved_notes_kind', savedNotesKind);
      savedNoteEditing = null;
      savedNoteAsking = null;
      // The other tab's ticks go, as another work takes the favorites' ticks away: the bar counts what the tab shows
      notePicked.clear();
      renderSavedNotes();
      savedSelBar();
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
        const key = savedNoteKey(g, n);
        const ticked = favPicking && notePicked.has(key);
        return `<div class="rm-note-item${kind === 'quotes' ? ' is-quote' : ''}${ticked ? ' sel-picked' : ''}">
          ${favPicking ? savedSelBoxHTML('data-sel-note', key, ticked, [savedNotePlace(n, g), rmNoteShownQuote(n, false), n.text].filter(Boolean).join(' · ')) : ''}
          <div class="rm-note-item-head">
            <button type="button" class="rm-note-place" ${on ? '' : 'disabled'} onclick="savedJumpNote(${gi}, ${ni})">${esc(savedNotePlace(n, g))}</button>
            ${savedDoneHTML(savedDoneAt(n, true))}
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
          ${q ? `<div class="rm-note-item-quote"${g.media === 'epub' || g.media === 'audio' ? ` data-voice-key="${esc(key)}"` : ''}>${savedNoteVoiceButton(key)}${esc(q)}</div>` : ''}
          ${editing
            ? `<textarea class="rm-notes-textarea" id="saved-note-edit" data-note-key="${esc(key)}" placeholder="${esc(t('rm_notes_placeholder'))}" oninput="rmAutoGrowTextarea(this)" onkeydown="if(!event.isComposing&&event.keyCode!==229&&(event.shiftKey||event.ctrlKey||event.metaKey)&&event.key==='Enter'){event.preventDefault();savedSaveNote(${gi}, ${ni});}">${esc(savedDrafts.get(key) ?? (n.text || ''))}</textarea>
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
      openWorkHere({ media: g.media, folder: g.folder, file: n.file, target: { ...n, lit: 'note' }, explicitStart: true, toast: t('rm_notes_jumped') });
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
      // was: the stored text the edit began with (savedSaveNote)
      savedNoteEditing = n ? { wkey: g.wkey, id: n.id, was: n.text || '' } : null;
      renderSavedNotes();
    }

    // A save or a removal that failed says so, at the foot with the other notices, for 5 s; a held file has
    // its own notice (core.js showFileBusy). The field, the question or the row stays as it was
    function savedNoteFailed(res) {
      if (res && res.error === 'file_busy') return;
      document.getElementById('saved-note-failed')?.remove();
      const el = document.createElement('div');
      el.id = 'saved-note-failed';
      el.className = 'task-notice warn';
      el.setAttribute('role', 'alert');
      const span = document.createElement('span');
      span.textContent = res && res.error === 'note_too_long' ? t('rm_notes_too_long', { limit: fmt(res.limit) }) : t('error');
      el.append(span);
      document.getElementById('task-stack').insertBefore(el, document.getElementById('coverage-notice'));
      setTimeout(() => el.remove(), 5000);
    }

    async function savedSaveNote(gi, ni) {
      const { g, n } = savedNoteAt(gi, ni);
      const ta = document.getElementById('saved-note-edit');
      const text = ta ? ta.value.trim() : '';
      // A memo keeps its text; a note with a quote may be left as the quote alone
      if (!n || (!text && !rmNoteShownQuote(n, false))) return;
      const edit = savedNoteEditing;
      const was = edit ? edit.was : n.text || '';
      // The note as it is stored now: changed in another tab since this edit began, both texts are kept, the
      // stored one first, as a favorite's note is; removed there, it comes back whole
      let stored = null;
      try { stored = (await fetch(`/api/reading/notes?media=${encodeURIComponent(g.media)}&folder=${encodeURIComponent(g.folder)}`).then(okJson)).notes; } catch (e) {}
      if (!Array.isArray(stored)) { savedNoteFailed(); return; }
      const now = stored.find(x => x.id === n.id);
      const out = now && (now.text || '') !== was ? joinFavNote(now.text, text) : text;
      const res = await apiPost('/api/reading/notes', { media: g.media, folder: g.folder, note: now ? { id: n.id, file: n.file, text: out } : { ...n, text } }).catch(() => null);
      if (!res || !Array.isArray(res.notes)) { savedNoteFailed(res); return; }
      savedNotes[g.wkey] = savedKeepPartTitles(res.notes, g.notes);
      // Only this note's field closes: another one opened meanwhile stays, and so does this one when more was
      // typed while the answer was on its way
      if (edit && savedNoteEditing === edit) {
        if (!ta.isConnected || ta.value.trim() === text) savedNoteEditing = null;
        else {
          if (out !== text) ta.setRangeText(out.slice(0, out.length - text.length), 0, 0, 'preserve');
          edit.was = out;
        }
      }
      renderSavedNotes();
    }

    // Delete asks once, on the note itself: Cancel appears before it, so a second click on the same place deletes
    async function savedAskDelete(gi, ni, btn) {
      const { g, n } = gi == null ? {} : savedNoteAt(gi, ni);
      const from = askRect(btn);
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
      if (!r || !r.ok) {
        const d = r ? await r.clone().json().catch(() => null) : null;
        if (d && d.error === 'file_busy') showFileBusy();
        savedNoteFailed(d);
        return;
      }
      const data = await okJson(r).catch(() => null);
      if (!data) { savedNoteFailed(); return; }
      savedNoteAsking = null;
      if (savedNoteEditing && savedNoteEditing.wkey === g.wkey && savedNoteEditing.id === n.id) savedNoteEditing = null;
      if (Array.isArray(data.notes) && data.notes.length) savedNotes[g.wkey] = savedKeepPartTitles(data.notes, g.notes);
      else delete savedNotes[g.wkey];
      renderSavedNotes();
    }
