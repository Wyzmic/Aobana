    // said_by: the voice a line with several was saved in (player-ui.js savedVoice)
    // changed: when a re-index left the line out of the index, in ms (favorites.js relocateSaved); kept
    // across loads, so Saved's yellow dot (notices.js savedWaits) still knows of it
    const FAV_TEXT = new Set(['id', 'legacy_id', 'line', 'file', 'media_type', 'title', 'folder', 'original_q',
      'readings', 'base_forms', 'clean_text', 'note', 'said_by']);
    const FAV_INT = new Set(['rowid', 'page', 'char_count', 'note_at', 'exported_at', 'changed']);
    const FAV_HTML = new Set(['display_line', 'context']);
    function cleanFavorite(s) {
      if (!s || typeof s !== 'object' || typeof s.line !== 'string') return null;
      const out = {};
      for (const k of Object.keys(s)) {
        const v = s[k];
        if (FAV_TEXT.has(k)) {
          if (typeof v === 'string') out[k] = v;
        } else if (FAV_INT.has(k)) {
          const n = typeof v === 'number' ? v : parseInt(v, 10);
          if (Number.isSafeInteger(n)) out[k] = n;
        } else if (k === 'exact') {
          if (v === true) out[k] = true;
        } else if (k === 'score') {
          const n = Number(v);
          if (Number.isFinite(n)) out[k] = n;
        } else if (FAV_HTML.has(k)) {
          if (typeof v === 'string') out[k] = sanitizeRubyHtml(v);
        }
      }
      return out;
    }

    // The browser emptied its storage under this open page (site data cleared, not Settings' Reset, after
    // which the next page has written its theme): the list the page holds is the one to go on with
    let savedListRead = false;
    function savedStillOpen() {
      if (!savedListRead || !savedSentences.length || [...kept.keys].some(k => localStorage.getItem(k) !== null)) return null;
      return savedSentences.slice();
    }
    function loadSavedSentences() {
      let raw, list;
      try {
        raw = localStorage.getItem('savedSentences');
        const open = raw === null ? savedStillOpen() : null;
        if (open) return open;
        list = JSON.parse(raw || '[]');
      } catch (e) {
        console.error('savedSentences unreadable, copied aside:', e);
        keepUnreadableSaved(raw);
        return [];
      }
      if (!Array.isArray(list)) { keepUnreadableSaved(raw); return []; }
      const seen = new Map();
      const out = [];
      let changed = false;
      const dropped = [];
      for (const orig of list) {
        const s = cleanFavorite(orig);
        if (!s) { changed = true; dropped.push(orig); continue; }
        if (JSON.stringify(s) !== JSON.stringify(orig)) changed = true;
        const id = lineId(s.line);
        const kept = seen.get(id);
        if (kept) {
          // The same line twice: one entry, with the newer note of the two, as an import keeps it
          const a = kept.note_at || 0, b = s.note_at || 0;
          if (b > a || (b === a && !kept.note && s.note)) {
            if (s.note) kept.note = s.note; else delete kept.note;
            if (s.note_at !== undefined) kept.note_at = s.note_at;
          }
          changed = true;
          continue;
        }
        seen.set(id, s);
        if (s.id !== id) {
          if (s.legacy_id === undefined && typeof orig.id === 'string') s.legacy_id = orig.id;
          s.id = id;
          changed = true;
        }
        out.push(s);
      }
      if (dropped.length) {
        let text = null;
        try { text = JSON.stringify(dropped); } catch (e) {}
        keepUnreadableSaved(text);
      }
      if (changed) {
        try {
          if (localStorage.getItem('savedSentences_backup_v1') === null) {
            localStorage.setItem('savedSentences_backup_v1', raw);
          }
          localStorage.setItem('savedSentences', JSON.stringify(out));
        } catch (e) {
          console.error('savedSentences re-key not saved:', e);
        }
      }
      return out;
    }

    // A stored list that cannot be read is copied aside, once, before the next save replaces it:
    // savedSentences_unreadable, or that name and the time when it holds another
    function keepUnreadableSaved(raw) {
      if (typeof raw !== 'string') return;
      const KEY = 'savedSentences_unreadable';
      try {
        for (let i = 0; i < localStorage.length; i++) {
          const k = localStorage.key(i);
          if (k && k.startsWith(KEY) && localStorage.getItem(k) === raw) return;
        }
        localStorage.setItem(localStorage.getItem(KEY) === null ? KEY : `${KEY}_${Date.now()}`, raw);
      } catch (e) {
        console.error('savedSentences unreadable, not copied aside:', e);
      }
    }

    // Keep the other tab's note first when both tabs saved a note for the same favorite.
    function joinFavNote(existing, mine) {
      const a = String(existing || '').trim(), b = String(mine || '').trim();
      if (!a) return b;
      if (!b || a === b) return a;
      return `${a}\n${b}`;
    }

    // Notice shown on any tab when localStorage is full and a favorite change could not be saved.
    // With ★'s box open it is said in the box, over its buttons: the notices sit behind a phone's keyboard
    function favStorageFullNotice() {
      const fb = typeof favBox !== 'undefined' && favBox;
      if (fb && fb.box && fb.box.isConnected) {
        let msg = fb.box.querySelector('.fav-box-err');
        if (!msg) {
          msg = document.createElement('div');
          msg.className = 'fav-box-err error-text';
          msg.setAttribute('role', 'alert');
          const btns = fb.box.querySelector('.fav-box-btns');
          if (btns) btns.before(msg); else fb.box.appendChild(msg);
        }
        msg.textContent = t('fav_storage_full');
        if (typeof placeFavBox === 'function') placeFavBox();
        return;
      }
      const stack = document.getElementById('task-stack') || document.body;
      let box = document.getElementById('fav-storage-full-notice');
      if (!box) {
        box = document.createElement('div');
        box.id = 'fav-storage-full-notice';
        box.className = 'task-notice warn';
        box.setAttribute('role', 'alert');
        stack.appendChild(box);
      }
      box.innerHTML = `<span>${esc(t('fav_storage_full'))}</span>`
        + `<button class="btn" type="button" onclick="this.closest('.task-notice').remove()">${esc(t('close'))}</button>`;
    }

    // Keys holding unreadable savedSentences backups kept aside by keepUnreadableSaved.
    function unreadableSavedKeys() {
      const KEY = 'savedSentences_unreadable';
      const keys = [];
      try {
        for (let i = 0; i < localStorage.length; i++) {
          const k = localStorage.key(i);
          if (k === KEY || (k && k.startsWith(KEY + '_'))) keys.push(k);
        }
      } catch (e) {}
      return keys.sort();
    }

    function downloadUnreadableSaved() {
      const keys = unreadableSavedKeys();
      if (!keys.length) return;
      let text = '';
      try {
        text = keys.length === 1
          ? String(localStorage.getItem(keys[0]) || '')
          : keys.map(k => `=== ${k} ===\n${localStorage.getItem(k) || ''}`).join('\n\n');
      } catch (e) { return; }
      const blob = new Blob([text], { type: 'text/plain;charset=utf-8' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = 'aobana-favorites-unreadable.txt';
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    }

    // Deletes the copies keepUnreadableSaved kept aside, and nothing else (Saved's notice, once asked)
    function removeUnreadableSaved() {
      for (const k of unreadableSavedKeys()) store.del(k);
    }

    let savedSentences = loadSavedSentences();
    savedListRead = true;

    // False when the server gave no answer (saved.js relocateFavorites asks again)
    async function relocateSaved() {
      const sent = savedSentences.map(s => s.id);
      const items = savedSentences.map(s => ({ rowid: s.rowid, file: s.file, line: s.line, media_type: s.media_type, ...(s.changed ? { changed: true } : {}) }));
      if (!items.length) return true;
      // The server reads 5,000 a request (RELOCATE_MAX): more go in batches
      const answers = new Map();
      for (let at = 0; at < items.length; at += 5000) {
        const res = await apiPost('/api/relocate', { items: items.slice(at, at + 5000) }).catch(() => null);
        if (!res || !Array.isArray(res.items)) return false;
        res.items.forEach((u, i) => answers.set(sent[at + i], { u, v: (Array.isArray(res.audio) && res.audio[i]) || null }));
      }
      // Each answer by its sentence, into the stored list as it is now: a ★ or a note made while the
      // server answered (in this tab or another) stays, and the list is written only when a line
      // moved or left. A write of the list read before the wait would put back an old copy over
      // another tab's change
      savedSentences = loadSavedSentences();
      let moved = 0;
      // A saved line's ▶ and copy audio, as its Search card has: the server says which lines have audio now
      const before = savedVoices.size;
      savedVoices.clear();
      for (const s of savedSentences) {
        const a = answers.get(s.id);
        if (!a) continue;
        if (a.u && a.u.gone) {
          if (!s.changed) { s.changed = Date.now(); moved++; }
          continue;
        }
        if (a.u) {
          moved++;
          s.rowid = a.u.rowid; s.file = a.u.file;
          // An audiobook an index run named otherwise: its title, as Search shows it now
          for (const key of ['folder', 'title']) if (key in a.u) s[key] = a.u[key];
          delete s.changed;
        }
        if (a.v && (a.v.audio || a.v.voice)) savedVoices.set(s.id, a.v);
      }
      if (!moved && !before && !savedVoices.size) return true;
      // A line a re-index rewrote keeps its ★ and note with the text it was saved with, marked
      // changed; found again later, the mark goes
      if (moved && !store.set('savedSentences', JSON.stringify(savedSentences))) {
        savedSentences = loadSavedSentences();
        favStorageFullNotice();
      }
      if (TAB === 'saved') favRedraw();
      return true;
    }
    // お気に入り is drawn again only when no favourite's note is being written and no ★ taken off waits to
    // be put back: the redraw emptied the field typed in. It waits, and comes as the note closes
    let favRedrawWaits = false;
    function favRedraw() {
      if ((typeof favNoteEditing !== 'undefined' && favNoteEditing) || unstarredAt.size) { favRedrawWaits = true; return; }
      showSavedSentences();
    }
    function favRedrawIfWaiting() {
      if (favRedrawWaits && TAB === 'saved') favRedraw();
    }

    // id -> {audio, time} of the saved lines that have audio now, a book's line {voice}; never
    // stored: a star keeps the sentence, not its audio
    const savedVoices = new Map();
    // A row as stored: without what savedVoices put on its card (a ★ taken off and put back on 保存)
    function favStoredRow(id, data) {
      const v = savedVoices.get(id);
      if (v) for (const k of Object.keys(v)) delete data[k];
      return data;
    }
    // In the order its menu chose (saved.js favOrdered)
    function showSavedSentences() {
      favRedrawWaits = false;
      const list = typeof favOrdered === 'function' ? favOrdered() : savedSentences;
      allResults = list.map(s => savedVoices.has(s.id) ? {...s, ...savedVoices.get(s.id)} : s);
      updateSavedMeta();
      const empty = document.getElementById('empty-state');
      empty.dataset.i18n = TOUCH_ONLY ? 'no_saved_touch' : 'no_saved';
      empty.textContent = t(empty.dataset.i18n);
      renderBatches();
    }
