// In-reader Notes (メモ) and AI-friendly copy helpers for Reading mode.

const RM_NOTES_COPY_FURI_KEY = 'aobana_rm_copy_furi';
const RM_NOTES_COPY_MD_KEY = 'aobana_rm_copy_md';
const RM_NOTES_BLOCK_TAGS = new Set([
  'P', 'DIV', 'LI', 'BLOCKQUOTE', 'PRE', 'TR', 'DT', 'DD',
  'H1', 'H2', 'H3', 'H4', 'H5', 'H6', 'SECTION', 'ARTICLE', 'HR',
]);

const rmNotesState = {
  workKey: '',
  notes: [],
  scope: 'part',
  kind: 'memos',
  editingId: '',
  // The stored text the edit began with
  editingWas: '',
  stashedDraft: null,
  askingId: '',
  draftAnchor: null,
  draftQuote: '',
  draftQuoteFuri: '',
  draftSelected: false,
  selectedPlain: '',
  selectedFuri: '',
  copyFuri: (() => {
    try { return localStorage.getItem(RM_NOTES_COPY_FURI_KEY) === '1'; } catch (e) { return false; }
  })(),
  copyMarkdown: (() => {
    try { return localStorage.getItem(RM_NOTES_COPY_MD_KEY) === '1'; } catch (e) { return false; }
  })(),
  vpBound: false,
  saving: false,
  // 'loading', 'failed' or '': an empty list is called empty only once it is known to be
  load: '',
};

function rmNotesWorkKey() {
  if (!rmState.media || !rmState.folder) return '';
  return `${rmState.media}:${rmState.folder}`;
}

function rmNotesShortTitle(fileKey, fallbackTitle) {
  const item = (rmState.files || []).find(f => f.file === fileKey);
  const full = (item && item.title) || fallbackTitle || fileKey || '';
  const head = rmTocCommonHead((rmState.files || []).map(it => it.title || it.file));
  return (head && full.startsWith(head) && full.length > head.length) ? full.slice(head.length) : full;
}

function rmExtractNodeText(node, includeFurigana) {
  if (!node) return '';
  const out = [];
  const emitBreak = () => {
    if (out.length && !out[out.length - 1].endsWith('\n')) out.push('\n');
  };
  const walk = (n) => {
    if (!n) return;
    if (n.nodeType === 3) {
      out.push(n.nodeValue || '');
      return;
    }
    if (n.nodeType !== 1) return;
    const tag = n.tagName;
    if (tag === 'SCRIPT' || tag === 'STYLE' || tag === 'NOSCRIPT' || tag === 'SVG' || tag === 'BUTTON') return;
    if (n.hasAttribute && n.hasAttribute('data-rm-ui')) return;
    if (n.classList && (n.classList.contains('rm-sent-break') || n.classList.contains('rm-part-nav-end'))) return;
    if (n.classList && n.classList.contains('rm-sub-ts')) {
      if (!rmTimesShown(rmGetPrefs())) return;
      const ts = labelText(n).trim();
      if (ts) out.push(`[${ts}] `);
      return;
    }
    if (tag === 'BR') {
      out.push('\n');
      return;
    }
    if (tag === 'RT' || tag === 'RP') return;
    if (tag === 'RUBY') {
      let base = '';
      let rt = '';
      for (let c = n.firstChild; c; c = c.nextSibling) {
        if (c.nodeType === 3) {
          base += c.nodeValue || '';
        } else if (c.nodeType === 1) {
          if (c.tagName === 'RT') rt += c.textContent || '';
          else if (c.tagName === 'RP') continue;
          else base += rmExtractNodeText(c, false);
        }
      }
      out.push(includeFurigana && rt.trim() ? `${base}(${rt.trim()})` : base);
      return;
    }
    const isBlock = RM_NOTES_BLOCK_TAGS.has(tag) || (n.classList && (n.classList.contains('rm-db-line') || n.classList.contains('rm-sub-line')));
    if (isBlock) emitBreak();
    for (let c = n.firstChild; c; c = c.nextSibling) walk(c);
    if (isBlock) emitBreak();
  };
  walk(node);
  return out.join('')
    .replace(/\r\n?/g, '\n')
    .replace(/[ \t]+\n/g, '\n')
    .replace(/\n{3,}/g, '\n\n')
    .trim();
}

function rmExtractRangeText(range, includeFurigana) {
  if (!range || range.collapsed) return '';
  try {
    const frag = range.cloneContents();
    const wrap = document.createElement('div');
    wrap.appendChild(frag);
    return rmExtractNodeText(wrap, includeFurigana);
  } catch (e) {
    return String(range).trim();
  }
}

function rmMangaPageOcrText(pageNo) {
  const pages = (rmState.part && rmState.part.pages) || [];
  const pg = pages.find(p => p.page === pageNo) || pages[(pageNo || 1) - 1];
  if (!pg) return '';
  const lines = [];
  for (const blk of (pg.blocks || [])) {
    if (Array.isArray(blk.lines) && blk.lines.length) {
      lines.push(blk.lines.join(''));
    } else if (blk.text) {
      lines.push(blk.text);
    }
  }
  return lines.join('\n').trim();
}

// Capture any active selection inside #rm-stage on pointerdown before clicking the Notes button clears it.
function rmCaptureNotesSelection() {
  rmNotesState.selectedPlain = '';
  rmNotesState.selectedFuri = '';
  rmNotesState.draftSelected = false;
  const stage = document.getElementById('rm-stage');
  if (!stage || !window.getSelection) return;
  const sel = window.getSelection();
  if (!sel || sel.rangeCount === 0 || sel.isCollapsed) return;
  const rg = sel.getRangeAt(0);
  if (!stage.contains(rg.commonAncestorContainer)) return;
  const plain = rmExtractRangeText(rg, false);
  if (!plain) return;
  const furi = rmExtractRangeText(rg, true);
  rmNotesState.selectedPlain = plain;
  rmNotesState.selectedFuri = furi !== plain ? furi : '';
  rmNotesState.draftSelected = true;

  const anchor = rmReadAnchor();
  if (!anchor) return;
  if (rmState.media !== 'manga') {
    const root = document.getElementById('rm-epub-root');
    if (root && root.contains(rg.startContainer)) {
      const { nodes } = rmCollectAnchorNodes(root);
      const baseOff = (rmState.layout === 'paginated' && rmState.secCharStarts[rmState.secIndex]) || 0;
      let selOff = -1;
      for (const entry of nodes) {
        if (entry.node === rg.startContainer) {
          selOff = baseOff + entry.cumStart + rmCountNonWs(entry.text, rg.startOffset);
          break;
        }
        try {
          if (rg.comparePoint(entry.node, 0) >= 0) {
            selOff = baseOff + entry.cumStart;
            break;
          }
        } catch (e) {}
      }
      if (selOff >= 0) {
        anchor.char_offset = selOff;
        delete anchor.edge;
        delete anchor.past;
        const sc = rmScrollerEl();
        const sr = rg.getClientRects()[0];
        if (rmState.layout !== 'paginated' && sc && sr) {
          const vr = sc.getBoundingClientRect();
          anchor.edge = Number((rmState.dir === 'vertical' ? vr.right - sr.right : sr.top - vr.top).toFixed(1));
        }
        const total = rmState.totalPlainChars || (rmState.part && rmState.part.char_count) || 0;
        if (total > 0) anchor.scroll_ratio = Number(Math.max(0, Math.min(1, selOff / total)).toFixed(5));
      }
    }
  }
  anchor.quote = rmCutText(plain.replace(/\s+/g, ' '), 400);
  anchor.char_total = rmState.totalPlainChars || (rmState.part && rmState.part.char_count) || 0;
  rmNotesState.draftAnchor = anchor;
  rmNotesState.draftQuote = anchor.quote;
  rmNotesState.draftQuoteFuri = rmCutText(rmNotesState.selectedFuri.replace(/\s+/g, ' '), 800);
}

function rmRefreshNotesDraftAnchor(clearSelection = false) {
  if (clearSelection) {
    rmNotesState.selectedPlain = '';
    rmNotesState.selectedFuri = '';
    rmNotesState.draftSelected = false;
  }
  if (rmNotesState.draftSelected && rmNotesState.draftAnchor) return;
  const anchor = rmReadAnchor();
  rmNotesState.draftAnchor = anchor;
  if (!anchor) {
    rmNotesState.draftQuote = '';
    rmNotesState.draftQuoteFuri = '';
    return;
  }
  anchor.char_total = rmState.totalPlainChars || (rmState.part && rmState.part.char_count) || 0;
  if (rmState.media === 'manga') {
    const txt = rmCutText(rmMangaPageOcrText(anchor.page || rmState.mangaPage).replace(/\s+/g, ' '), 120);
    rmNotesState.draftQuote = txt;
    rmNotesState.draftQuoteFuri = '';
    anchor.quote = txt;
    return;
  }
  const root = document.getElementById('rm-epub-root');
  const baseOff = (rmState.layout === 'paginated' && rmState.secCharStarts[rmState.secIndex]) || 0;
  const localOff = Math.max(0, (anchor.char_offset || 0) - baseOff);
  const { nodes } = rmCollectAnchorNodes(root);
  const loc = rmLocateAnchorOffset(root, localOff, anchor.quote);
  let quote = anchor.quote || '';
  if (loc && nodes.length) {
    const idx = nodes.findIndex(e => e.node === loc.node);
    if (idx >= 0) quote = rmExtractQuoteAt(nodes, idx, loc.rawIdx, 72);
  }
  anchor.quote = quote;
  rmNotesState.draftQuote = quote;
  rmNotesState.draftQuoteFuri = '';
}

// A note shows a quote only when the reader selected the text. Without a selection the stored
// quote is the few characters at the note's position, kept to find it again, not to read.
function rmNoteShownQuote(note, includeFurigana = rmNotesState.copyFuri) {
  if (!note || !note.selected) return '';
  return (includeFurigana && note.quote_furi) || note.quote || '';
}

// A note with no text of its own is a quote saved alone; one with text is a memo, its quote shown in it.
function rmNoteIsQuote(note) {
  return !!note && !String(note.text || '').trim() && !!rmNoteShownQuote(note, false);
}

// 保存 needs text or a quote: the selection captured for a new note, or the quote an edited note has.
function rmNotesCanSave(text) {
  if (String(text || '').trim()) return true;
  const editing = rmNotesState.editingId ? rmNotesState.notes.find(n => n.id === rmNotesState.editingId) : null;
  if (editing) return !!rmNoteShownQuote(editing, false);
  return !!(rmNotesState.draftSelected && rmNotesState.draftQuote);
}

function rmNotesSyncSaveBtn() {
  const btn = document.getElementById('rm-notes-save');
  const ta = document.getElementById('rm-notes-input');
  if (btn) btn.disabled = !rmNotesCanSave(ta ? ta.value : '');
}

function rmUpdateNotesBtn() {
  const btn = document.getElementById('rm-notes-btn');
  if (!btn) return;
  const n = rmNotesState.notes.length;
  btn.title = n > 0 ? countLabel(t('rm_notes'), n) : t('rm_notes');
}

async function rmLoadWorkNotes() {
  const wk = rmNotesWorkKey();
  rmNotesState.workKey = wk;
  rmNotesState.notes = [];
  rmNotesState.editingId = '';
  rmNotesState.stashedDraft = null;
  rmNotesState.askingId = '';
  rmNotesState.load = wk ? 'loading' : '';
  rmUpdateNotesBtn();
  if (!wk) return;
  const drawn = () => {
    const panel = document.getElementById('rm-notes-panel');
    if (panel && !panel.hidden) rmRenderNotesPanel(true);
  };
  const failed = () => {
    if (rmNotesState.workKey !== wk || rmNotesState.load !== 'loading') return;
    rmNotesState.workKey = '';
    rmNotesState.load = 'failed';
    drawn();
  };
  try {
    const r = await fetch(`/api/reading/notes?media=${encodeURIComponent(rmState.media)}&folder=${encodeURIComponent(rmState.folder)}`);
    // A load that failed is asked for again when the panel opens
    if (!r.ok) { failed(); return; }
    const data = await r.json();
    if (rmNotesWorkKey() !== wk) return;
    // A note saved meanwhile brought the whole list with it
    if (rmNotesState.load !== 'loading') return;
    rmNotesState.notes = Array.isArray(data.notes) ? data.notes : [];
    rmNotesState.load = '';
    rmUpdateNotesBtn();
    drawn();
  } catch (e) {
    failed();
  }
}

// A captured quote keeps its own part and place; without one the place is the new part's
function rmOnNotesPartChange() {
  const panel = document.getElementById('rm-notes-panel');
  if (panel && !panel.hidden) {
    rmRefreshNotesDraftAnchor(false);
    rmRenderNotesPanel(true);
  }
}

// While the panel is open its place follows the reader (a page turned, a scroll, a new layout),
// read again at most every 120 ms while it moves and once after it stops. A captured quote keeps
// the place it was taken at and an edited note its own; their page is worked out again, as a new
// layout can move it.
let rmNotesFollowTimer = 0;
function rmNotesFollowPlace() {
  const panel = document.getElementById('rm-notes-panel');
  if (!panel || panel.hidden || rmNotesFollowTimer) return;
  rmNotesFollowTimer = setTimeout(() => {
    rmNotesFollowTimer = 0;
    if (panel.hidden || !rmState.part) return;
    const editing = rmNotesState.editingId ? rmNotesState.notes.find(n => n.id === rmNotesState.editingId) : null;
    if (!editing && !rmNotesState.draftSelected) rmRefreshNotesDraftAnchor(false);
    const el = document.getElementById('rm-notes-anchor-text');
    if (el) el.textContent = rmNotesPlaceText(editing || rmNotesState.draftAnchor);
  }, 120);
}

// A manga strip moves its first page without a new footer page: any scroll outside the panel counts
function rmNotesOnReaderScroll(e) {
  const el = e.target;
  if (el && el.closest && el.closest('#rm-notes-panel')) return;
  rmNotesFollowPlace();
}

// The composer's place: a note in another part names that part
function rmNotesPlaceText(anchor) {
  if (!anchor) return '';
  const curFile = rmState.part && rmState.part.file;
  return rmFormatNoteLocation(anchor, !!anchor.file && anchor.file !== curFile);
}

// × on a captured quote drops it, and the selection on the page with it: the place is the reader's again
function rmDropNotesQuote() {
  rmClearStageSelection();
  rmRefreshNotesDraftAnchor(true);
  rmRenderNotesPanel();
  const ta = document.getElementById('rm-notes-input');
  if (ta && !rmPhoneLayout()) {
    try { ta.focus({ preventScroll: true }); } catch (e) {}
  }
}

function rmClearStageSelection() {
  const sel = window.getSelection ? window.getSelection() : null;
  const stage = document.getElementById('rm-stage');
  if (sel && stage && sel.rangeCount && stage.contains(sel.getRangeAt(0).commonAncestorContainer)) sel.removeAllRanges();
}

function rmResetNotesOnClose() {
  rmNotesState.editingId = '';
  rmNotesState.stashedDraft = null;
  rmNotesState.draftAnchor = null;
  rmNotesState.draftSelected = false;
  rmNotesState.selectedPlain = '';
  rmNotesState.selectedFuri = '';
  document.removeEventListener('scroll', rmNotesOnReaderScroll, { capture: true });
  clearTimeout(rmNotesFollowTimer);
  rmNotesFollowTimer = 0;
  rmUnbindNotesViewport();
}

function rmSyncNotesViewport() {
  const card = document.getElementById('rm-notes-card');
  if (!card) return;
  if (!rmPhoneLayout() || !window.visualViewport) {
    card.style.removeProperty('--rm-notes-max-h');
    return;
  }
  const vh = Math.floor(window.visualViewport.height);
  // With the keyboard up the window keeps the height Reading mode holds (reader.css), as Search's does, and
  // its last rows scroll above the keyboard (reader_ui.js rmSearchKbRoom): capped to what shows, it left a
  // strip of the book under it where Edge's bottom bar hid
  if (vh < window.innerHeight * 0.8) {
    card.style.removeProperty('--rm-notes-max-h');
    return;
  }
  card.style.setProperty('--rm-notes-max-h', Math.min(Math.max(200, vh - 12), Math.round(vh * 0.8)) + 'px');
}

function rmBindNotesViewport() {
  if (rmNotesState.vpBound || !window.visualViewport) return;
  rmNotesState.vpBound = true;
  window.visualViewport.addEventListener('resize', rmSettleNotesViewport);
  window.visualViewport.addEventListener('scroll', rmSyncNotesViewport);
}

// As core.js's kb-up: the height is followed once it holds, not through a keyboard's passing frame
let rmNotesSettle = 0;
function rmSettleNotesViewport() {
  clearTimeout(rmNotesSettle);
  rmNotesSettle = setTimeout(rmSyncNotesViewport, KB_SETTLE_MS);
}

function rmUnbindNotesViewport() {
  if (!rmNotesState.vpBound || !window.visualViewport) return;
  rmNotesState.vpBound = false;
  window.visualViewport.removeEventListener('resize', rmSettleNotesViewport);
  window.visualViewport.removeEventListener('scroll', rmSyncNotesViewport);
  const card = document.getElementById('rm-notes-card');
  if (card) card.style.removeProperty('--rm-notes-max-h');
}

function rmToggleNotes(force) {
  const el = document.getElementById('rm-notes-panel');
  if (!el) return;
  const show = force === undefined ? el.hidden : !!force;
  el.hidden = !show;
  if (show) {
    rmCloseFontPopup(false);
    const toc = document.getElementById('rm-toc-drawer');
    if (toc) toc.hidden = true;
    const setp = document.getElementById('rm-settings-panel');
    if (setp) setp.hidden = true;
    const bmMenu = document.getElementById('rm-bm-menu');
    if (bmMenu) bmMenu.hidden = true;
    const searchp = document.getElementById('rm-search-panel');
    if (searchp) searchp.hidden = true;
    rmSetTopbarHidden(false, 'overlay');
    if (rmNotesState.workKey !== rmNotesWorkKey()) rmLoadWorkNotes();
    if (!rmNotesState.editingId) rmRefreshNotesDraftAnchor(false);
    document.addEventListener('scroll', rmNotesOnReaderScroll, { capture: true, passive: true });
    rmBindNotesViewport();
    rmSyncNotesViewport();
    rmRenderNotesPanel();
    const ta = document.getElementById('rm-notes-input');
    if (ta && !rmPhoneLayout()) {
      try { ta.focus({ preventScroll: true }); } catch (e) {}
    }
  } else {
    // Closing the panel mid-edit ends the edit and puts the stashed memo back in the box, so reopening shows it
    if (rmNotesState.editingId) {
      rmNotesState.editingId = '';
      const ta = document.getElementById('rm-notes-input');
      if (ta) ta.value = rmNotesState.stashedDraft || '';
      rmNotesState.stashedDraft = null;
    }
    rmNotesState.draftSelected = false;
    rmNotesState.selectedPlain = '';
    rmNotesState.selectedFuri = '';
    document.removeEventListener('scroll', rmNotesOnReaderScroll, { capture: true });
    rmUnbindNotesViewport();
    rmResetTopbarForMode();
    rmFocusStage();
  }
}

function rmFormatNoteLocation(note, includePart) {
  const parts = [];
  if (includePart) {
    const title = rmNotesShortTitle(note.file, note.part_title);
    if (title) parts.push(title);
  }
  if (rmState.media === 'manga' && note.page) {
    parts.push(t('page_n', { n: fmt(note.page) }));
  } else {
    // The page is the one the note opens on with the current settings; a note elsewhere shows its percentage.
    const root = document.getElementById('rm-epub-root');
    const pIdx = (rmState.layout === 'paginated' && rmState.part && note.file === rmState.part.file)
      ? rmAnchorPageInSection(note, root, true) : -1;
    if (pIdx >= 0) {
      const sCount = Math.max(1, rmState.sections.length);
      const pageTxt = t('rm_page_of', { a: fmt(pIdx + 1), b: fmt(rmState.pageCount) });
      parts.push(sCount > 1 ? `${fmt(rmState.secIndex + 1)}/${fmt(sCount)} · ${pageTxt}` : pageTxt);
    }
    parts.push(`${Math.round((note.scroll_ratio || 0) * 100)}%`);
  }
  return parts.join(' · ');
}

function rmNotesForScope(scope) {
  const all = rmNotesState.notes || [];
  if (scope === 'work') return all;
  const curFile = rmState.part && rmState.part.file;
  return curFile ? all.filter(n => n.file === curFile) : all;
}

function rmSetNotesScope(scope) {
  rmNotesState.scope = scope === 'work' ? 'work' : 'part';
  rmRenderNotesPanel();
}

// The second switch, beside 現在 / 全体 and working with it: the memos, or the quotes saved alone
function rmNotesOfKind(list, kind) {
  return kind === 'quotes' ? list.filter(rmNoteIsQuote) : list.filter(n => !rmNoteIsQuote(n));
}

function rmSetNotesKind(kind) {
  rmNotesState.kind = kind === 'quotes' ? 'quotes' : 'memos';
  rmRenderNotesPanel();
}

// The two copy settings are one for every medium: the Notes panel, the 保存 tab and Settings share them
function rmSetCopyPref(key, on) {
  const md = key === 'markdown';
  rmNotesState[md ? 'copyMarkdown' : 'copyFuri'] = !!on;
  store.set(md ? RM_NOTES_COPY_MD_KEY : RM_NOTES_COPY_FURI_KEY, on ? '1' : '0');
  const drawer = document.getElementById('rm-notes-panel');
  if (drawer && !drawer.hidden) rmRenderNotesPanel();
  const savedPane = document.querySelector('[data-saved-pane="notes"]');
  if (savedPane && savedPane._groups && typeof renderSavedNotes === 'function') renderSavedNotes();
  if (typeof renderNotesCopySettings === 'function') renderNotesCopySettings();
}

// The Off / On rows for the copy settings; withFuri is false where the text has no furigana to copy
function rmNotesCopyRowsHtml(withFuri = true) {
  const row = (label, key, on) => `
      <div class="rm-notes-furi-row">
        <span class="rm-set-label">${esc(t(label))}</span>
        <div class="seg seg-fit">
          <button type="button" class="seg-btn ${on ? '' : 'active'}" onclick="rmSetCopyPref('${key}', false)">${esc(t('lib_cache_off'))}</button>
          <button type="button" class="seg-btn ${on ? 'active' : ''}" onclick="rmSetCopyPref('${key}', true)">${esc(t('lib_cache_on'))}</button>
        </div>
      </div>`;
  return `<div class="rm-notes-copy-prefs">${withFuri ? row('rm_notes_copy_furi', 'furigana', rmNotesState.copyFuri) : ''}${row('rm_notes_copy_md', 'markdown', rmNotesState.copyMarkdown)}</div>`;
}

// `typing`: drawn again by itself (the audio's next chapter, a list that arrived), not by the reader: the box
// being typed in stays the same element, with its cursor and what an input method has not ended yet
function rmRenderNotesPanel(typing = false) {
  const card = document.getElementById('rm-notes-card');
  if (!card) return;
  const prevTa = document.getElementById('rm-notes-input');
  const prevDraftText = prevTa ? prevTa.value : '';
  const prevBody = card.querySelector('.rm-notes-body');
  const prevScroll = prevBody ? prevBody.scrollTop : 0;

  const isManga = rmState.media === 'manga';
  const isPaginated = isManga
    ? !rmMangaIsStrip(rmGetPrefs(), rmState.part)
    : rmState.layout === 'paginated';
  const pageOrAreaLabel = isPaginated ? t('rm_notes_copy_page') : t('rm_notes_copy_area');

  const curFile = rmState.part && rmState.part.file;
  const partNotes = curFile ? rmNotesState.notes.filter(n => n.file === curFile) : [];
  const workNotes = rmNotesState.notes;
  const kind = rmNotesState.kind;
  const inScope = rmNotesForScope(rmNotesState.scope);
  const shown = rmNotesOfKind(inScope, kind);
  // Each switch counts what its button would show with the other switch as it is
  const kindBtn = (k, label) => `<button type="button" class="seg-btn ${kind === k ? 'active' : ''}" onclick="rmSetNotesKind('${k}')">${esc(countLabel(t(label), rmNotesOfKind(inScope, k).length))}</button>`;
  const emptyKey = rmNotesState.scope === 'work'
    ? (kind === 'quotes' ? 'rm_notes_empty_work_quotes' : 'rm_notes_empty_work')
    : (kind === 'quotes' ? 'rm_notes_empty_part_quotes' : 'rm_notes_empty_part');
  const editing = rmNotesState.editingId ? workNotes.find(n => n.id === rmNotesState.editingId) : null;
  const anchor = editing || rmNotesState.draftAnchor;
  const quoteDisp = editing
    ? rmNoteShownQuote(editing)
    : (rmNotesState.draftSelected ? ((rmNotesState.copyFuri && rmNotesState.draftQuoteFuri) || rmNotesState.draftQuote || '') : '');
  const anchorMeta = rmNotesPlaceText(anchor);
  // An edit's box takes the note's text only when first drawn: one the reader emptied stays empty
  const taValue = editing ? (prevTa ? prevDraftText : (editing.text || '')) : (prevDraftText || (rmNotesState.stashedDraft || ''));

  const html = `
    <div class="rm-drawer-head">
      <span>${esc(workNotes.length ? countLabel(t('rm_notes'), workNotes.length) : t('rm_notes'))}</span>
      <button type="button" class="sq-btn" onclick="rmToggleNotes(false)" aria-label="${esc(t('close'))}">${CLOSE_SVG}</button>
    </div>
    <div class="rm-notes-body">
    <div class="rm-notes-copybar">
      ${rmNotesCopyRowsHtml(!isManga || rmMangaTextOnly(rmState.part))}
      <div class="rm-notes-copy-btns">
        <button type="button" class="btn" onclick="rmCopyNotes('${kind}')" ${shown.length ? '' : 'disabled'}>${esc(t(kind === 'quotes' ? 'rm_notes_copy_quotes' : 'rm_notes_copy_notes'))}</button>
        <button type="button" class="btn" onclick="rmCopyNotes('all')" ${inScope.length ? '' : 'disabled'}>${esc(t('rm_notes_copy_notes_quotes'))}</button>
        <button type="button" class="btn" onclick="rmCopyFullChapter()">${esc(t('rm_notes_copy_chapter'))}</button>
        <button type="button" class="btn" onclick="rmCopyCurrentPageOrArea()">${esc(pageOrAreaLabel)}</button>
      </div>
    </div>
    <div class="rm-notes-composer">
      <div class="rm-notes-anchor-bar">
        <div class="rm-notes-anchor-meta">
          <span id="rm-notes-anchor-text">${esc(anchorMeta)}</span>
          ${!editing && rmNotesState.draftSelected ? `<span class="rm-notes-tag">${esc(t('rm_notes_selected_tag'))}</span>` : ''}
        </div>
      </div>
      ${quoteDisp ? `<div class="rm-notes-quote-row">
        <div class="rm-notes-quote-preview">${esc(quoteDisp)}</div>
        ${!editing && rmNotesState.draftSelected ? `<button type="button" class="icon-btn rm-notes-quote-x" onclick="rmDropNotesQuote()" aria-label="${esc(t('rm_notes_quote_drop'))}">${CLOSE_SVG}</button>` : ''}
      </div>` : ''}
      <textarea id="rm-notes-input" class="rm-notes-textarea" placeholder="${esc(t('rm_notes_placeholder'))}" oninput="rmAutoGrowTextarea(this); rmNotesSyncSaveBtn()" onkeydown="if(!event.isComposing&&event.keyCode!==229&&(event.shiftKey||event.ctrlKey||event.metaKey)&&event.key==='Enter'){event.preventDefault();rmSaveNote();}">${esc(taValue)}</textarea>
      <div class="rm-notes-comp-actions">
        ${editing ? `<button type="button" class="btn" onclick="rmCancelEditNote()">${esc(t('rm_notes_cancel'))}</button>` : ''}
        <button type="button" class="btn primary" id="rm-notes-save" onclick="rmSaveNote()" ${rmNotesCanSave(taValue) ? '' : 'disabled'}>${esc(editing ? t('rm_notes_update') : t('rm_notes_save'))}</button>
      </div>
    </div>
    <div class="rm-notes-list-head">
      <div class="seg seg-fit">
        <button type="button" class="seg-btn ${rmNotesState.scope === 'part' ? 'active' : ''}" onclick="rmSetNotesScope('part')">${esc(countLabel(t('rm_notes_scope_part'), rmNotesOfKind(partNotes, kind).length))}</button>
        <button type="button" class="seg-btn ${rmNotesState.scope === 'work' ? 'active' : ''}" onclick="rmSetNotesScope('work')">${esc(countLabel(t('rm_notes_scope_work'), rmNotesOfKind(workNotes, kind).length))}</button>
      </div>
      <div class="seg seg-fit rm-notes-kind-seg">
        ${kindBtn('memos', 'rm_notes_kind_memos')}${kindBtn('quotes', 'rm_notes_kind_quotes')}
      </div>
    </div>
    <div class="rm-notes-list">
      ${shown.length ? shown.map(n => {
        const q = rmNoteShownQuote(n);
        const place = rmFormatNoteLocation(n, rmNotesState.scope === 'work');
        return `<div class="rm-note-item${rmNoteIsQuote(n) ? ' is-quote' : ''}" data-note-id="${esc(n.id)}">
          <div class="rm-note-item-head">
            <button type="button" class="rm-note-place" data-id="${esc(n.id)}" onclick="rmJumpToNote(this.dataset.id)">${esc(place)}</button>
            <div class="rm-note-item-actions"${rmNotesState.askingId === n.id ? ' data-asking="1"' : ''}>
              <button type="button" class="btn" data-id="${esc(n.id)}" onclick="rmJumpToNote(this.dataset.id)">${esc(t('rm_notes_jump'))}</button>
              <button type="button" class="btn" data-id="${esc(n.id)}" onclick="rmCopySingleNote(this.dataset.id)">${esc(t('rm_notes_copy'))}</button>
              <button type="button" class="btn" data-id="${esc(n.id)}" onclick="rmStartEditNote(this.dataset.id)">${esc(t('rm_notes_edit'))}</button>
              ${rmNotesState.askingId === n.id
                ? `<button type="button" class="btn" data-ask="1" onclick="rmAskDeleteNote('')">${esc(t('rm_notes_cancel'))}</button><button type="button" class="btn primary" data-ask="1" data-id="${esc(n.id)}" onclick="rmDeleteNote(this.dataset.id)">${esc(t('rm_notes_delete'))}</button>`
                : `<button type="button" class="btn" data-id="${esc(n.id)}" onclick="rmAskDeleteNote(this.dataset.id, this)">${esc(t('rm_notes_delete'))}</button>`}
            </div>
          </div>
          ${q ? `<div class="rm-note-item-quote">${esc(q)}</div>` : ''}
          ${n.text ? `<div class="rm-note-item-body">${esc(n.text)}</div>` : ''}
        </div>`;
      }).join('') : `<div class="rm-notes-empty">${esc(rmNotesState.load === 'failed' ? t('load_failed') : rmNotesState.load === 'loading' ? t('loading') : t(emptyKey, { unit: t('rm_unit_' + rmState.media) }))}</div>`}
    </div>
    </div>`;
  if (typing && prevTa && prevTa === document.activeElement) {
    const next = document.createElement('div');
    next.innerHTML = html;
    card.querySelector('.rm-notes-quote-row')?.remove();
    const quote = next.querySelector('.rm-notes-quote-row');
    if (quote) prevTa.before(quote);
    for (const part of ['.rm-drawer-head', '.rm-notes-copybar', '.rm-notes-anchor-bar', '.rm-notes-comp-actions', '.rm-notes-list-head', '.rm-notes-list']) {
      card.querySelector(part)?.replaceWith(next.querySelector(part));
    }
    rmNotesSyncSaveBtn();
    return;
  }
  card.innerHTML = html;

  rmAutoGrowTextarea(document.getElementById('rm-notes-input'), false);
  const nextBody = card.querySelector('.rm-notes-body');
  if (nextBody && prevScroll > 0) nextBody.scrollTop = prevScroll;
}

// A note's box grows with what is written, so no text hides behind a small inner scrollbar.
// While the end is typed it stays in view in the panel or page that scrolls around it, with the
// Save button under it.
function rmAutoGrowTextarea(el, follow = true) {
  if (!el) return;
  el.style.height = 'auto';
  el.style.height = (el.scrollHeight + el.offsetHeight - el.clientHeight) + 'px';
  // With a phone's keyboard up, what it covers is measured again as the box or the list changes
  window.rmSearchKbRoom?.();
  rmNotesCaretAbove();
  if (!follow || document.activeElement !== el || el.selectionEnd < el.value.length) return;
  const box = el.closest('.rm-notes-body');
  if (!box) return;
  const actions = el.nextElementSibling?.classList.contains('rm-notes-comp-actions') ? el.nextElementSibling : el;
  // On a phone the panel keeps its height under the keyboard: the end stays above the keyboard
  const vv = window.visualViewport;
  const bottom = Math.min(box.getBoundingClientRect().bottom, vv ? vv.offsetTop + vv.height : Infinity);
  const over = actions.getBoundingClientRect().bottom - bottom + 8;
  if (over > 0) box.scrollTop += over;
}

// Where the line being typed ends, in the window: the box's text up to the caret, laid out again beside it
function rmCaretBottom(ta) {
  const cs = getComputedStyle(ta), twin = document.createElement('div'), end = document.createElement('span');
  for (const p of ['boxSizing', 'width', 'padding', 'border', 'font', 'lineHeight', 'letterSpacing', 'wordBreak', 'overflowWrap', 'tabSize']) twin.style[p] = cs[p];
  Object.assign(twin.style, { position: 'absolute', left: '0', top: '0', visibility: 'hidden', whiteSpace: 'pre-wrap' });
  twin.textContent = ta.value.slice(0, ta.selectionEnd);
  end.textContent = '\u200b';
  twin.append(end);
  ta.parentElement.append(twin);
  const at = end.getBoundingClientRect().bottom - twin.getBoundingClientRect().top;
  twin.remove();
  return ta.getBoundingClientRect().top + at;
}

// A phone's keyboard over a long note: the notes scroll until the line typed in is above it, two lines clear.
// Left to the browser, it moved the whole view up to show the line, and the window's title and ✕ went off the
// screen until Back. On the keyboard's own resize, before the browser looks
function rmNotesCaretAbove() {
  const ta = document.activeElement, vv = window.visualViewport;
  const box = ta?.matches?.('textarea') && ta.closest('.rm-notes-body');
  if (!box || !vv || !rmPhoneLayout() || !rmKbPinH || vv.height >= rmKbPinH * 0.75) return;
  const over = rmCaretBottom(ta) + 48 - vv.height;
  if (over > 0) box.scrollTop += over;
}

// One save at a time: a second Ctrl+Enter or click while one is on its way saves nothing more.
async function rmSaveNote() {
  if (rmNotesState.saving) return;
  const ta = document.getElementById('rm-notes-input');
  if (!ta || !rmState.part) return;
  const sent = ta.value;
  const text = sent.trim();
  if (!rmNotesCanSave(text)) return;
  const wk = rmNotesWorkKey();
  const editing = rmNotesState.editingId ? rmNotesState.notes.find(n => n.id === rmNotesState.editingId) : null;
  let notePayload;
  if (editing) {
    notePayload = { id: editing.id, file: editing.file, text };
  } else {
    if (!rmNotesState.draftAnchor) rmRefreshNotesDraftAnchor(false);
    const a = rmNotesState.draftAnchor || rmReadAnchor() || {};
    // A quote captured before the reader moved to another part stays with its own part
    const file = a.file || rmState.part.file;
    const item = rmState.files.find(f => f.file === file) || rmState.files[rmState.partIndex] || {};
    notePayload = {
      file,
      part_title: rmNotesShortTitle(file, item.title || file),
      text,
      anchor_v: 1,
      char_offset: a.char_offset || 0,
      char_total: a.char_total || rmState.totalPlainChars || rmState.part.char_count || 0,
      sec_index: a.sec_index || 0,
      scroll_ratio: a.scroll_ratio || 0,
      page: a.page || (rmState.media === 'manga' ? rmState.mangaPage : (rmState.pageIndex + 1)),
      quote: rmNotesState.draftQuote || a.quote || '',
      quote_furi: rmNotesState.draftSelected ? (rmNotesState.draftQuoteFuri || '') : '',
      selected: !!rmNotesState.draftSelected,
    };
    if (a.page_frac != null) notePayload.page_frac = a.page_frac;
    if (typeof a.edge === 'number') notePayload.edge = a.edge;
    if (a.past) notePayload.past = a.past;
  }
  rmNotesState.saving = true;
  try {
    if (editing) {
      // The note as it is stored now: changed elsewhere since this edit began, both texts are kept, the
      // stored one first, as 保存 does (saved.js savedSaveNote); removed there, it comes back whole
      const was = rmNotesState.editingWas;
      const stored = (await fetch(`/api/reading/notes?media=${encodeURIComponent(rmState.media)}&folder=${encodeURIComponent(rmState.folder)}`).then(okJson)).notes;
      if (rmNotesWorkKey() !== wk) return;
      const now = stored.find(x => x.id === editing.id);
      if (!now) notePayload = { ...editing, text };
      else if ((now.text || '') !== was) notePayload.text = joinFavNote(now.text, text);
    }
    const res = await apiPost('/api/reading/notes', {
      media: rmState.media,
      folder: rmState.folder,
      note: notePayload,
    });
    if (rmNotesWorkKey() !== wk) return;
    if (res && Array.isArray(res.notes)) {
      rmNotesState.notes = res.notes;
      rmNotesState.load = '';
      rmNotesState.workKey = wk;
      // An edit ended or begun while the save was on its way keeps the box as it is now
      const current = editing ? rmNotesState.editingId === editing.id : !rmNotesState.editingId;
      if (current) rmNotesState.editingId = '';
      // A new note turns the list to its kind, so it shows: a quote saved alone to 引用, a memo to メモ;
      // an edit leaves the list where it is, as 保存 does
      if (res.note && !editing) rmNotesState.kind = rmNoteIsQuote(res.note) ? 'quotes' : 'memos';
      // Only what was sent leaves the box, or the draft an edit begun meanwhile put aside; after an edit, restore any stashed draft
      const box = document.getElementById('rm-notes-input') || ta;
      const left = now => now === sent ? '' : now.startsWith(sent) ? now.slice(sent.length).replace(/^\s+/, '') : now;
      if (editing) {
        if (current) {
          box.value = rmNotesState.stashedDraft || '';
          rmNotesState.stashedDraft = null;
        }
      } else if (current) box.value = left(box.value);
      else if (rmNotesState.stashedDraft != null) rmNotesState.stashedDraft = left(rmNotesState.stashedDraft);
      // A new note uses its quote up; an edit leaves a quote captured meanwhile for the next one
      if (!editing) rmClearStageSelection();
      if (!editing || current) rmRefreshNotesDraftAnchor(!editing);
      rmUpdateNotesBtn();
      rmRenderNotesPanel();
      rmToast(t('rm_notes_saved'));
    } else if (res && res.error === 'note_too_long') {
      rmToast(t('rm_notes_too_long', { limit: fmt(res.limit) }));
    } else {
      rmToast(t('error'));
    }
  } catch (e) {
    rmToast(t('error'));
  } finally {
    rmNotesState.saving = false;
  }
}

function rmStartEditNote(id) {
  const hit = rmNotesState.notes.find(n => n.id === id);
  if (!hit) return;
  // Stash any unsaved new-memo draft before entering edit mode, never overwriting a stash when switching edits
  if (!rmNotesState.editingId) {
    const curTa = document.getElementById('rm-notes-input');
    rmNotesState.stashedDraft = curTa ? curTa.value : '';
  }
  rmNotesState.editingId = id;
  rmNotesState.editingWas = hit.text || '';
  rmNotesState.askingId = '';
  rmRenderNotesPanel();
  const ta = document.getElementById('rm-notes-input');
  if (ta) {
    ta.value = hit.text || '';
    rmNotesSyncSaveBtn();
    rmAutoGrowTextarea(ta, false);
    // The panel scrolls as a whole: an edit started far down the list brings the box into view
    const box = ta.closest('.rm-notes-body');
    const comp = ta.closest('.rm-notes-composer');
    if (box && comp) box.scrollTop = Math.max(0, comp.offsetTop - box.offsetTop);
    try { ta.focus({ preventScroll: true }); } catch (e) {}
  }
}

function rmCancelEditNote() {
  rmNotesState.editingId = '';
  const ta = document.getElementById('rm-notes-input');
  if (ta) ta.value = rmNotesState.stashedDraft || '';
  rmNotesState.stashedDraft = null;
  rmRefreshNotesDraftAnchor(false);
  rmRenderNotesPanel();
}

// Delete asks once, on the note itself, as in 保存: Cancel appears before it, so a second click on the same place deletes
function rmAskDeleteNote(id, btn) {
  const from = askRect(btn);
  rmNotesState.askingId = id || '';
  if (id && rmNotesState.editingId) {
    rmNotesState.editingId = '';
    const ta = document.getElementById('rm-notes-input');
    if (ta) ta.value = rmNotesState.stashedDraft || '';
    rmNotesState.stashedDraft = null;
  }
  rmRenderNotesPanel();
  keepAskInPlace(document.querySelector('.rm-notes-list .rm-note-item-actions[data-asking]'), from);
}

async function rmDeleteNote(id) {
  if (!id || !rmState.media || !rmState.folder) return;
  const wk = rmNotesWorkKey();
  try {
    const r = await fetch('/api/reading/notes', {
      method: 'DELETE',
      headers: { 'Content-Type': 'application/json', ...API_HEADERS },
      body: JSON.stringify({ media: rmState.media, folder: rmState.folder, id }),
    });
    if (!r.ok) { rmToast(t('error')); checkFileBusy(r); return; }
    const data = await r.json();
    if (rmNotesWorkKey() !== wk) return;
    if (Array.isArray(data.notes)) {
      rmNotesState.notes = data.notes;
      if (rmNotesState.editingId === id) {
        rmNotesState.editingId = '';
        const ta = document.getElementById('rm-notes-input');
        if (ta) ta.value = rmNotesState.stashedDraft || '';
        rmNotesState.stashedDraft = null;
      }
      rmNotesState.askingId = '';
      rmUpdateNotesBtn();
      rmRenderNotesPanel();
      rmToast(t('rm_notes_deleted'));
    } else {
      rmToast(t('error'));
    }
  } catch (e) {
    rmToast(t('error'));
  }
}

async function rmJumpToNote(id) {
  const note = rmNotesState.notes.find(n => n.id === id);
  if (!note) return;
  rmToggleNotes(false);
  const idx = rmState.files.findIndex(f => f.file === note.file);
  if (idx < 0) { rmToast(t('rm_place_gone')); return; }
  const beforePos = rmCapturePos();
  if (idx !== rmState.partIndex) {
    if (!(await rmLoadPart(idx, { targetAnchor: note.anchor_v ? note : null, targetRatio: note.scroll_ratio, targetPage: note.page || 1 }))) return;
  } else {
    rmRestoreAnchor(note);
    rmUpdateProgressUI();
  }
  rmPushLinkHistory(beforePos, rmCapturePos());
  saveMediaState();
  rmSaveProgressNow(false);
  rmToast(t('rm_notes_jumped'));
  // What the note holds lit, as a search's jump lights its line (reader_search.js rmMarkNote)
  if (rmState.media !== 'manga' && typeof rmMarkNote === 'function') rmMarkNote(note);
}

async function rmCopyTextToClipboard(text) {
  if (!text) {
    rmToast(t('rm_notes_copy_empty'));
    return false;
  }
  try {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(text);
      rmToast(t('rm_notes_copied'));
      return true;
    }
  } catch (e) {}
  try {
    const ta = document.createElement('textarea');
    ta.value = text;
    ta.setAttribute('readonly', '');
    ta.style.position = 'fixed';
    ta.style.opacity = '0';
    ta.style.left = '-9999px';
    document.body.appendChild(ta);
    ta.select();
    const ok = document.execCommand('copy');
    ta.remove();
    rmToast(ok ? t('rm_notes_copied') : t('rm_notes_copy_empty'));
    return ok;
  } catch (e) {
    rmToast(t('rm_notes_copy_empty'));
    return false;
  }
}

// Notes as plain text by default: the quote in 「」 or "…"; as Markdown with # headings and > quotes.
// ctx: { work, place } when the notes are copied outside Reading mode (the 保存 tab); an export adds
// around(note, quote, markdown), the lines that take the quote line's place, or null for none
function rmFormatNotes(notes, includeFurigana, multiPart, withQuotes = true, ctx = null, markdown = rmNotesState.copyMarkdown) {
  if (!notes || !notes.length) return '';
  const work = ctx ? ctx.work : (rmState.folder || '');
  const curTitle = ctx ? '' : rmState.part ? rmNotesShortTitle(rmState.part.file, (rmState.files[rmState.partIndex] || {}).title) : '';
  const name = LANG === 'ja' ? `『${work}』` : work;
  const title = multiPart ? name : `${name} — ${curTitle}`;
  const lines = [markdown ? `# ${title}` : title];
  // Memos and quotes saved alone are numbered apart; without quotes a quote saved alone has nothing to copy
  const shown = notes.filter(n => withQuotes || !rmNoteIsQuote(n));
  if (!shown.length) return '';
  const count = { memo: 0, quote: 0 };
  shown.forEach((n, i) => {
    const loc = ctx ? ctx.place(n) : rmFormatNoteLocation(n, multiPart);
    const kind = rmNoteIsQuote(n) ? 'quote' : 'memo';
    const label = t(kind === 'quote' ? 'rm_notes_copy_quote_label' : 'rm_notes_copy_memo_label', { n: String(++count[kind]), place: loc });
    if (i) lines.push('');
    lines.push(markdown ? `## ${label}` : label);
    const q = withQuotes ? rmNoteShownQuote(n, includeFurigana) : '';
    // An export's context (exports.js): the lines around the note in place of its quote line
    const around = ctx && ctx.around ? ctx.around(n, q, markdown) : null;
    if (around) lines.push(...around);
    else if (q) lines.push(markdown ? `> ${q}` : (LANG === 'ja' ? `「${q}」` : `"${q}"`));
    if (n.text) lines.push(n.text);
  });
  return lines.join('\n').trim();
}

// what: 'memos' (their text), 'quotes' (the quotes saved alone), or 'all' (memos with their quotes,
// and the quotes, whichever switch is on); 現在 / 全体 chooses where from
function rmCopyNotes(what) {
  const inScope = rmNotesForScope(rmNotesState.scope);
  const list = what === 'all' ? inScope : rmNotesOfKind(inScope, what);
  const md = rmFormatNotes(list, rmNotesState.copyFuri, rmNotesState.scope === 'work', what !== 'memos');
  return rmCopyTextToClipboard(md);
}

function rmCopySingleNote(id) {
  const note = rmNotesState.notes.find(n => n.id === id);
  if (!note) return;
  const md = rmFormatNotes([note], rmNotesState.copyFuri, note.file !== (rmState.part && rmState.part.file));
  return rmCopyTextToClipboard(md);
}

function rmGetFullChapterText(includeFurigana) {
  const part = rmState.part;
  if (!part) return '';
  if (rmState.media === 'manga') {
    const chunks = [];
    for (const pg of (part.pages || [])) {
      const txt = rmMangaPageOcrText(pg.page);
      if (txt) chunks.push(`[${t('page_n', { n: fmt(pg.page) })}]\n${txt}`);
    }
    return chunks.join('\n\n').trim();
  }
  if (rmHtmlPart(part) && rmState.layout === 'paginated' && rmState.sections.length) {
    const chunks = [];
    for (const secHtml of rmState.sections) {
      const doc = rmParseSafeDoc(secHtml || '');
      const txt = rmExtractNodeText(doc.body, includeFurigana);
      if (txt) chunks.push(txt);
    }
    return chunks.join('\n\n').trim();
  }
  const root = document.getElementById('rm-epub-root');
  return rmExtractNodeText(root, includeFurigana);
}

function rmCopyFullChapter() {
  return rmCopyTextToClipboard(rmGetFullChapterText(rmNotesState.copyFuri));
}

function rmGetVisiblePaginatedText(root, scroller, includeFurigana) {
  if (!root || !scroller) return '';
  const vr = scroller.getBoundingClientRect();
  const vertical = rmState.dir === 'vertical';
  const range = document.createRange();
  const out = [];
  const emitBreak = () => {
    if (out.length && !out[out.length - 1].endsWith('\n')) out.push('\n');
  };
  const rectVis = (r) => {
    if (!r || r.width < 0.3 || r.height < 0.3) return false;
    const cx = (r.left + r.right) * 0.5;
    const cy = (r.top + r.bottom) * 0.5;
    return cx >= vr.left - 2 && cx <= vr.right + 2 && cy >= vr.top - 2 && cy <= vr.bottom + 2;
  };
  const walk = (n) => {
    if (!n) return;
    if (n.nodeType === 3) {
      const txt = n.nodeValue || '';
      if (!txt) return;
      range.selectNodeContents(n);
      const rects = range.getClientRects();
      let anyVis = false;
      let allVis = rects.length > 0;
      for (let i = 0; i < rects.length; i++) {
        if (rectVis(rects[i])) anyVis = true;
        else allVis = false;
      }
      if (!anyVis) return;
      if (allVis) {
        out.push(txt);
        return;
      }
      let buf = '';
      // One character at a time, an Ext-B kanji or emoji (two code units) as one
      for (let i = 0; i < txt.length;) {
        const w = txt.codePointAt(i) > 0xffff ? 2 : 1;
        range.setStart(n, i);
        range.setEnd(n, i + w);
        if (rectVis(range.getBoundingClientRect())) buf += txt.slice(i, i + w);
        i += w;
      }
      if (buf) out.push(buf);
      return;
    }
    if (n.nodeType !== 1) return;
    const tag = n.tagName;
    if (tag === 'SCRIPT' || tag === 'STYLE' || tag === 'NOSCRIPT' || tag === 'SVG' || tag === 'RT' || tag === 'RP') return;
    if (n.classList && (n.classList.contains('rm-sent-break') || n.classList.contains('rm-part-nav-end'))) return;
    if (n.classList && n.classList.contains('rm-sub-ts')) {
      if (!rmTimesShown(rmGetPrefs())) return;
      if (rectVis(n.getBoundingClientRect())) {
        const ts = labelText(n).trim();
        if (ts) out.push(`[${ts}] `);
      }
      return;
    }
    if (tag === 'BR') {
      if (out.length) out.push('\n');
      return;
    }
    if (tag === 'RUBY') {
      const rr = n.getBoundingClientRect();
      if (!rectVis(rr)) return;
      out.push(rmExtractNodeText(n, includeFurigana));
      return;
    }
    const isBlock = RM_NOTES_BLOCK_TAGS.has(tag) || (n.classList && (n.classList.contains('rm-db-line') || n.classList.contains('rm-sub-line')));
    if (isBlock) emitBreak();
    for (let c = n.firstChild; c; c = c.nextSibling) walk(c);
    if (isBlock) emitBreak();
  };
  for (let k = root.firstChild; k; k = k.nextSibling) walk(k);
  return out.join('')
    .replace(/\r\n?/g, '\n')
    .replace(/[ \t]+\n/g, '\n')
    .replace(/\n{3,}/g, '\n\n')
    .trim();
}

function rmGetCurrentAreaText(includeFurigana) {
  if (rmNotesState.selectedPlain) {
    return (includeFurigana && rmNotesState.selectedFuri) ? rmNotesState.selectedFuri : rmNotesState.selectedPlain;
  }
  const part = rmState.part;
  if (!part) return '';
  if (rmState.media === 'manga') {
    const mStage = document.getElementById('rm-manga-stage');
    if (mStage && mStage.classList.contains('rm-manga-strip')) {
      const sr = mStage.getBoundingClientRect();
      const els = [...mStage.querySelectorAll('[data-page]')];
      let first = -1, last = -1;
      els.forEach((el, idx) => {
        const er = el.getBoundingClientRect();
        if (er.bottom > sr.top + 4 && er.top < sr.bottom - 4) {
          if (first < 0) first = idx;
          last = idx;
        }
      });
      if (first < 0) return rmMangaPageOcrText(rmState.mangaPage);
      const lo = Math.max(0, first - 1);
      const hi = Math.min(els.length - 1, last + 1);
      const out = [];
      for (let i = lo; i <= hi; i++) {
        const pno = parseInt(els[i].dataset.page || '0', 10);
        const txt = rmMangaPageOcrText(pno);
        if (txt) out.push(`[${t('page_n', { n: fmt(pno) })}]\n${txt}`);
      }
      return out.join('\n\n').trim();
    }
    return rmMangaPageOcrText(rmState.mangaPage);
  }
  const sc = rmScrollerEl();
  const root = document.getElementById('rm-epub-root');
  if (!sc || !root) return '';
  if (rmState.layout === 'paginated') {
    return rmGetVisiblePaginatedText(root, sc, includeFurigana);
  }
  const vr = sc.getBoundingClientRect();
  const vertical = rmState.dir === 'vertical';
  const lineSel = '.rm-db-line, .rm-sub-line';
  // A block holding another (a wrapper div of div lines) gives way to the inner ones, and a div in a line is the line's: each text is copied once
  const cands = [...root.querySelectorAll('p, li, blockquote, pre, h1, h2, h3, h4, h5, h6, div, .rm-db-line, .rm-sub-line')].filter(el =>
    !el.closest('.rm-part-nav-end') &&
    !(el.parentElement && el.parentElement.closest(lineSel)) &&
    (el.textContent || '').trim().length > 0
  );
  const isCand = new Set(cands);
  const outer = new Set();
  for (const el of cands) {
    for (let a = el.parentElement; a && a !== root; a = a.parentElement) {
      if (outer.has(a)) break;
      if (isCand.has(a)) outer.add(a);
    }
  }
  const blocks = cands.filter(el => !outer.has(el));
  if (!blocks.length) return rmExtractNodeText(root, includeFurigana);
  let first = -1;
  let last = -1;
  for (let i = 0; i < blocks.length; i++) {
    const br = blocks[i].getBoundingClientRect();
    if (br.width < 0.5 || br.height < 0.5) continue;
    const vis = vertical
      ? (br.left < vr.right - 2 && br.right > vr.left + 2)
      : (br.bottom > vr.top + 2 && br.top < vr.bottom - 2);
    if (vis) {
      if (first < 0) first = i;
      last = i;
    }
  }
  if (first < 0) return rmExtractNodeText(root, includeFurigana);
  const lo = Math.max(0, first - 1);
  const hi = Math.min(blocks.length - 1, last + 1);
  const parts = [];
  for (let i = lo; i <= hi; i++) {
    const txt = rmExtractNodeText(blocks[i], includeFurigana);
    if (txt) parts.push(txt);
  }
  return parts.join('\n').trim();
}

function rmCopyCurrentPageOrArea() {
  return rmCopyTextToClipboard(rmGetCurrentAreaText(rmNotesState.copyFuri));
}
