    // Saved's exports: お気に入り and 読書メモ as text (.txt, .md, or an HTML page without audio), or one
    // HTML page with each line's audio inside it. Aobana writes the file into its Exports folder
    // (routes_export.py) and says where, with Open, and Open folder on a computer; the browser
    // downloads nothing. For お気に入り a switch keeps or leaves out where each line is from; a reading
    // note always says where it is from, its context.
    const EXPORT_TEXT_KEY = 'aobana_export_text';
    const EXPORT_SOURCE_KEY = 'aobana_export_source';
    const exportState = { kind: '', one: false, quote: false, cards: [], texts: null, name: '', what: '', scope: '', plan: null, seq: 0, busy: false, from: null };
    const EXPORT_ICON = '<path d="M12 3v12"/><path d="m7 8 5-5 5 5"/><path d="M5 13v6a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2v-6"/>';

    const EXPORT_TEXT_FORMATS = ['txt', 'md', 'html'];
    const exportTextFormat = () => EXPORT_TEXT_FORMATS.includes(store.get(EXPORT_TEXT_KEY)) ? store.get(EXPORT_TEXT_KEY) : 'txt';
    const exportWithSource = () => exportState.kind !== 'favorites' || store.get(EXPORT_SOURCE_KEY) !== 'off';

    // Text Markdown would read as formatting, kept as written
    const exportMdText = text => String(text || '').replace(/([\\`*_[\]<>])/g, '\\$1');

    function exportSize(bytes) {
      const kb = Math.max(1, Math.round(bytes / 1024));
      return kb < 1000 ? `${fmt(kb)} KB` : `${(bytes / 1024 ** 2).toFixed(1)} MB`;
    }

    function exportToday() {
      const d = new Date();
      return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
    }

    // A line as text: its words without the furigana, a speaker's name only where the card shows it in the line
    function exportPlainLine(html) {
      const doc = new DOMParser().parseFromString(`<!doctype html><body>${html || ''}`, 'text/html');
      doc.body.querySelectorAll('rt, rp').forEach(el => el.remove());
      if (typeof copyOmits === 'function') doc.body.querySelectorAll('*').forEach(el => { if (el.isConnected && copyOmits(el)) el.remove(); });
      doc.body.querySelectorAll('br').forEach(el => el.replaceWith('\n'));
      return doc.body.textContent.replace(/[ \t]+\n/g, '\n').trim();
    }

    // One favorite as the page and the files show it: the sentence, where it is from, its note, and
    // its audio's line, which the server finds again (a line with no audio there has none)
    function exportFavoriteCard(s) {
      const voice = typeof savedVoices !== 'undefined' ? savedVoices.get(s.id) : null;
      const r = voice ? { ...s, ...voice } : s;
      const title = r.title || r.folder || '';
      const page = r.page ? t('page_n', { n: fmt(r.page) }) : '';
      const audio = (r.media_type === 'audio' || r.media_type === 'custom') && Number.isInteger(r.rowid)
        ? { media: r.media_type, rowid: r.rowid } : null;
      return {
        sentence: exportPlainLine(r.display_line || r.line),
        source: [title, page, r.time || ''].filter(Boolean).join(' · '),
        note: typeof r.note === 'string' ? r.note.trim() : '',
        audio,
        name: [title, page, r.time || ''].filter(Boolean).join(' '),
      };
    }

    // One reading note: its quote where the reader selected one, its work and place, its text; in an
    // audiobook, the sentences it stands on give it audio
    function exportNoteCard(n, g, furi) {
      const place = savedNotePlace(n, g);
      const work = LANG === 'ja' ? `『${g.folder}』` : g.folder;
      const audio = g.media === 'audio'
        ? { media: 'audio', note: { file: n.file, char_offset: n.char_offset || 0, quote: n.quote || '', selected: !!n.selected } } : null;
      return {
        sentence: rmNoteShownQuote(n, furi),
        source: [work, place].filter(Boolean).join(' · '),
        note: String(n.text || '').trim(),
        audio,
        name: [g.folder, savedShortPart(n.part_title || n.file, g.folder)].filter(Boolean).join(' '),
      };
    }

    // The sentence first: in Markdown its heading, where it is from under it in smaller italics, a
    // rule between two favorites
    function exportFavoritesText(cards, md, withSource) {
      const meta = t('export_meta_favorites', { n: fmt(cards.length), date: exportToday() });
      const title = t('export_name_favorites');
      const label = t('export_note_label');
      const lines = md ? [`# ${title}`, '', meta] : [title, meta];
      cards.forEach((c, i) => {
        const source = withSource ? c.source : '';
        lines.push('');
        if (md) {
          if (i) lines.push('---', '');
          lines.push(`### ${i + 1}. ${exportMdText((c.sentence || source).replace(/\s*\n\s*/g, ' '))}`, '');
          if (source && c.sentence) lines.push(`*${exportMdText(source)}*`, '');
          if (c.note) lines.push(`**${label}**: ${c.note}`);
        } else {
          lines.push(`${i + 1}. ${c.sentence}`);
          if (source) lines.push(source);
          if (c.note) lines.push(`${label}: ${c.note}`);
        }
      });
      return lines.join('\n').replace(/\n{3,}/g, '\n\n').trim();
    }

    // Each work's notes as the Notes drawer copies them (rmFormatNotes), under the export's title. In
    // Markdown a step smaller than the copy, as the favorites: the work ##, each note ###, a rule between two
    function exportNotesText(groups, md, furi) {
      const n = groups.reduce((a, r) => a + r.list.length, 0);
      const title = t('export_name_notes');
      const head = md ? `# ${title}\n\n${t('export_meta_notes', { n: fmt(n), date: exportToday() })}` : `${title}\n${t('export_meta_notes', { n: fmt(n), date: exportToday() })}`;
      const parts = groups.map(r => rmFormatNotes(r.list, furi, true, true, { work: r.g.folder, place: x => savedNotePlace(x, r.g) }, md)).filter(Boolean)
        // A blank line after a quote, or Markdown reads the memo below it as part of the quote
        .map(p => md ? p.replace(/^(>.*)\n(?=[^>\n])/gm, '$1\n\n') : p)
        .map(p => md ? p.replace(/^## /gm, '### ').replace(/^# /gm, '## ').replace(/\n\n### /g, '\n\n---\n\n### ') : p);
      return [head, ...parts].join('\n\n');
    }

    // What the 読書メモ pane lists: its tab's notes (メモ or 引用), work by work
    function exportNoteGroups() {
      const groups = (document.querySelector('[data-saved-pane="notes"]') || {})._groups || [];
      return groups.map(g => ({ g, list: savedNotesOfKind(g.notes, savedNotesKind) })).filter(r => r.list.length);
    }

    // kind 'favorites' (a, a favorite's id, for one) or 'notes' (a, b: a note's group and place, for
    // one; b -1: the group's notes, one work). A whole お気に入り list is what the pane shows: its
    // order, its work, and only the ticked sentences while the ticks are out (saved.js favExportList).
    async function exportOpen(kind, a = null, b = null) {
      if (exportState.busy) return exportShowModal();
      const furi = !!(typeof rmNotesState !== 'undefined' && rmNotesState.copyFuri);
      let cards = [], texts, name, what = '', quote = false, scope = '';
      const oneWork = kind === 'notes' && a != null && b === -1;
      if (kind === 'favorites') {
        if (a == null && typeof favLoadTitleKeys === 'function') await favLoadTitleKeys();
        const list = a == null ? (typeof favExportList === 'function' ? favExportList() : savedSentences.slice()) : savedSentences.filter(s => s.id === a);
        if (!list.length) return;
        cards = list.map(exportFavoriteCard);
        texts = (md, withSource) => exportFavoritesText(cards, md, withSource);
        scope = a == null && typeof favWorkChosenName === 'function' ? favWorkChosenName() : '';
        name = a == null ? [t('export_name_favorites'), scope].filter(Boolean).join(' ') : cards[0].name;
        if (a != null) what = cards[0].sentence;
      } else {
        let groups = exportNoteGroups();
        if (oneWork) {
          const g = ((document.querySelector('[data-saved-pane="notes"]') || {})._groups || [])[a];
          const list = g ? savedNotesOfKind(g.notes, savedNotesKind) : [];
          if (!list.length) return;
          groups = [{ g, list }];
          scope = g.folder;
        } else if (a != null) {
          const { g, n } = savedNoteAt(a, b);
          if (!n) return;
          groups = [{ g, list: [n] }];
          quote = rmNoteIsQuote(n);
        }
        if (!groups.length) return;
        groups.forEach(r => r.list.forEach(n => cards.push(exportNoteCard(n, r.g, furi))));
        texts = md => exportNotesText(groups, md, furi);
        name = a == null || oneWork ? [t('export_name_notes'), scope].filter(Boolean).join(' ') : cards[0].name;
        if (a != null && !oneWork) what = cards[0].sentence || cards[0].note || cards[0].source;
      }
      Object.assign(exportState, { kind, one: a != null && !oneWork, quote, cards, texts, name, what, scope, plan: null, seq: exportState.seq + 1, from: document.activeElement });
      exportShowModal();
      exportPlan(exportState.seq);
    }

    async function exportPlan(seq) {
      const items = exportState.cards.map(c => ({ audio: c.audio }));
      let plan = { ffmpeg: !(typeof MEDIA_BOOT !== 'undefined' && MEDIA_BOOT.ffmpeg === false), audio: 0, bytes: 0, blocked: null };
      try {
        const res = await apiPost('/api/export/plan', { items });
        if (res && !res.error) plan = res;
      } catch (e) {}
      if (seq !== exportState.seq) return;
      exportState.plan = plan;
      exportRender();
    }

    function exportModal() {
      let m = document.getElementById('export-modal');
      if (m) return m;
      m = document.createElement('div');
      m.className = 'modal-overlay';
      m.id = 'export-modal';
      m.addEventListener('click', e => { if (e.target === m) exportClose(); });
      m.innerHTML = `<div class="modal-card welcome export-card" role="dialog" aria-modal="true" aria-labelledby="export-title" tabindex="-1">
          <div class="modal-header">
            <h3 class="modal-title" id="export-title"></h3>
            <button type="button" class="modal-close" onclick="exportClose()" aria-label="${esc(t('close'))}">✕</button>
          </div>
          <div id="export-body"></div>
        </div>`;
      document.body.appendChild(m);
      return m;
    }

    function exportShowModal() {
      const m = exportModal();
      exportRender();
      if (!m.classList.contains('open')) {
        m.classList.add('open');
        document.documentElement.style.overflow = 'hidden';
        try { m.querySelector('.modal-card').focus({ preventScroll: true }); } catch (e) {}
      }
    }

    function exportClose() {
      const m = document.getElementById('export-modal');
      if (!m || !m.classList.contains('open')) return;
      m.classList.remove('open');
      document.documentElement.style.overflow = '';
      const from = exportState.from;
      exportState.from = null;
      if (from && from.isConnected) { try { from.focus({ preventScroll: true }); } catch (e) {} }
    }

    function exportTitle() {
      const s = exportState;
      if (!s.one) return t(s.kind === 'favorites' ? 'export_title_favorites' : 'export_title_notes');
      return t(s.kind === 'favorites' ? 'export_one_fav' : s.quote ? 'export_title_one_quote' : 'export_title_one_note');
    }

    // No audio, said of what is exported: this sentence, this note, this quote, or none of them
    function exportNoAudio() {
      const s = exportState;
      if (!s.one) return t('export_audio_none');
      return t(s.kind === 'favorites' ? 'export_audio_none_fav' : s.quote ? 'export_audio_none_quote' : 'export_audio_none_note');
    }

    function exportAudioInfo() {
      const s = exportState, p = s.plan;
      if (!p) return { text: t('export_audio_counting'), ok: false };
      if (p.blocked) return { text: '', ok: false };
      if (!p.ffmpeg) return { text: t('player_no_ffmpeg'), ok: false, warn: true };
      if (!p.audio) return { text: exportNoAudio(), ok: false };
      const size = exportSize(p.bytes + 4096 + s.cards.length * 600);
      return { text: s.one ? t('export_audio_info_one', { size }) : t('export_audio_info', { n: fmt(p.audio), total: fmt(s.cards.length), size }), ok: true };
    }

    function exportRender(status = null) {
      const m = document.getElementById('export-modal');
      if (!m) return;
      const s = exportState;
      m.querySelector('#export-title').textContent = exportTitle();
      const fmtNow = exportTextFormat();
      const audio = exportAudioInfo();
      const blocked = s.plan && s.plan.blocked;
      const count = s.kind === 'favorites' ? t('export_count_favorites', { n: fmt(s.cards.length) })
        : t(savedNotesKind === 'quotes' ? 'saved_quotes_count' : 'saved_notes_count', { n: fmt(s.cards.length) });
      // One work's list names the work before its count
      const lead = s.one ? s.what : (s.scope ? `${s.scope} · ${count}` : count);
      const off = s.busy || !!blocked;
      const source = exportWithSource();
      m.querySelector('#export-body').innerHTML = `
        ${lead ? `<p class="export-what">${esc(lead.length > 80 ? lead.slice(0, 80) + '…' : lead)}</p>` : ''}
        ${blocked ? `<p class="export-msg warn">${esc(t('export_err_media', { folder: blocked }))}</p>` : ''}
        ${s.kind === 'favorites' ? `<div class="export-choice">
          <div class="export-choice-head">
            <h4>${esc(t('export_source'))}</h4>
            <div class="seg seg-fit export-format">
              <button type="button" class="seg-btn ${source ? 'active' : ''}" aria-pressed="${source}" onclick="exportSetSource(true)">${esc(t('lib_cache_on'))}</button>
              <button type="button" class="seg-btn ${source ? '' : 'active'}" aria-pressed="${!source}" onclick="exportSetSource(false)">${esc(t('lib_cache_off'))}</button>
            </div>
          </div>
        </div>` : ''}
        <div class="export-choice">
          <div class="export-choice-head">
            <h4>${esc(t('export_text_head'))}</h4>
            <div class="seg seg-fit export-format">
              ${EXPORT_TEXT_FORMATS.map(f => `<button type="button" class="seg-btn ${fmtNow === f ? 'active' : ''}" aria-pressed="${fmtNow === f}" onclick="exportSetText('${f}')">.${f}</button>`).join('')}
            </div>
          </div>
          <div class="export-choice-foot"><button type="button" class="btn primary" ${off ? 'disabled' : ''} onclick="exportGo('${fmtNow}')">${esc(t('export_text_go'))}</button></div>
        </div>
        <div class="export-choice">
          <div class="export-choice-head"><h4>${esc(t('export_audio_head'))}</h4></div>
          ${audio.text ? `<p class="export-info${audio.warn ? ' warn' : ''}">${esc(audio.text)}</p>` : ''}
          <div class="export-choice-foot"><button type="button" class="btn primary" ${off || !audio.ok ? 'disabled' : ''} onclick="exportGo('html', true)">${esc(t('export_audio_go'))}</button></div>
        </div>
        <p class="export-msg${status && status.warn ? ' warn' : ''}" role="status">${status ? esc(status.text) : ''}</p>`;
    }

    function exportSetText(fmtName) {
      store.set(EXPORT_TEXT_KEY, EXPORT_TEXT_FORMATS.includes(fmtName) ? fmtName : 'txt');
      exportRender();
    }

    function exportSetSource(on) {
      store.set(EXPORT_SOURCE_KEY, on ? 'on' : 'off');
      exportRender();
    }

    // A favorite without where it is from is named by its first words, not its title
    function exportFileName() {
      const s = exportState, c = s.cards[0];
      if (!s.one || exportWithSource() || !c) return s.name;
      const words = String(c.sentence || c.note || '').replace(/\s+/g, ' ').trim();
      return words.length > 30 ? words.slice(0, 30) : words || s.name;
    }

    // format: txt, md or html; withAudio: the page with each line's audio, else html is the text page
    async function exportGo(format, withAudio = false) {
      const s = exportState;
      if (s.busy) return;
      s.busy = true;
      exportRender({ text: t('export_working') });
      const withSource = exportWithSource();
      const body = { kind: s.kind, format, name: exportFileName(), stamp: !s.one };
      if (format === 'html') {
        body.audio = !!withAudio;
        body.page = {
          lang: LANG,
          title: t(s.kind === 'favorites' ? 'export_name_favorites' : 'export_name_notes'),
          meta: t(s.kind === 'favorites' ? 'export_meta_favorites' : 'export_meta_notes', { n: fmt(s.cards.length), date: exportToday() }),
          play_all: t('export_play_all'),
          note_label: t('export_note_label'),
          cards: s.cards.map(({ sentence, source, note, audio }) => ({ sentence, source: withSource ? source : '', note, audio: withAudio ? audio : null })),
        };
      } else {
        body.text = s.texts(format === 'md', withSource);
      }
      let res = null;
      try {
        const r = await fetch('/api/export', { method: 'POST', headers: { 'Content-Type': 'application/json', ...API_HEADERS }, body: JSON.stringify(body) });
        res = await r.json();
      } catch (e) {}
      if (res && res.job) res = await exportFollow(res.job);
      s.busy = false;
      if (res && res.path) {
        exportClose();
        exportNotice(res);
        return;
      }
      exportFailed(res);
    }

    async function exportFollow(job) {
      for (;;) {
        await new Promise(done => setTimeout(done, 400));
        let state = null;
        try { state = await fetch(`/api/export/job/${encodeURIComponent(job)}`).then(r => r.json()); } catch (e) {}
        if (!state || state.error === 'Unknown job') return null;
        if (state.finished) return state.result || state;
        if (document.getElementById('export-modal')?.classList.contains('open')) {
          exportRender({ text: t('export_working_audio', { done: fmt(state.done || 0), total: fmt(state.total || 0) }) });
        }
      }
    }

    function exportError(res) {
      const e = res && res.error;
      if (e === 'inside_media') return t('export_err_media', { folder: res.folder || '' });
      if (e === 'ffmpeg') return t('player_no_ffmpeg');
      if (e === 'no_audio') return exportNoAudio();
      return t('export_err');
    }

    function exportFailed(res) {
      const text = exportError(res);
      if (document.getElementById('export-modal')?.classList.contains('open')) {
        exportRender({ text, warn: true });
        return;
      }
      exportNotice(null, text);
    }

    // The notice after an export, at the foot of the page on any tab until closed: where the file is,
    // Open (the file in a new tab, served by Aobana) and Open folder; a newer export replaces it. The
    // same file already in the folder is not written again: the notice names that one instead.
    function exportNotice(res, error = '') {
      document.getElementById('export-notice')?.remove();
      const box = document.createElement('div');
      box.id = 'export-notice';
      box.className = 'task-notice export-notice' + (error || (res && res.missing) ? ' warn' : '');
      box.setAttribute('role', 'status');
      const text = error || t(res.same ? 'export_same' : 'export_saved', { path: res.path }) + (res.missing ? ' ' + t('export_saved_missing', { n: fmt(res.missing) }) : '');
      const open = res ? `<a class="btn primary" href="${esc(res.url)}" target="_blank" rel="noopener">${esc(t('export_open_file'))}</a>` : '';
      const folder = res && res.folder && !ON_PHONE ? `<button type="button" class="btn" onclick="exportOpenFolder(this)">${esc(t('lib_open'))}</button>` : '';
      box.innerHTML = `<div class="export-notice-main"><span class="export-notice-text"></span>
          <div class="export-notice-btns">${open}${folder}<button type="button" class="btn" onclick="this.closest('.export-notice').remove()">${esc(t('close'))}</button></div></div>`;
      box.querySelector('.export-notice-text').textContent = text;
      if (res) box.dataset.file = res.file;
      document.getElementById('task-stack').insertBefore(box, document.getElementById('coverage-notice'));
    }

    async function exportOpenFolder(btn) {
      const box = btn.closest('.export-notice');
      const res = await apiPost('/api/export/open-folder', { file: box?.dataset.file || '' }).catch(() => null);
      if (res && res.ok) return;
      box.querySelector('.export-notice-text').textContent = res && res.error === 'missing' ? t('reveal_err_gone') : t('reveal_err', { e: (res && res.error) || '' });
      box.classList.add('warn');
    }

    // Esc closes the window, unless it ends an IME composition
    document.addEventListener('keydown', e => {
      if (e.key !== 'Escape' || e.isComposing || e.keyCode === 229) return;
      const m = document.getElementById('export-modal');
      if (!m || !m.classList.contains('open')) return;
      e.preventDefault();
      e.stopPropagation();
      exportClose();
    }, true);

    // A favorite's own export button beside ★ on お気に入り (cards.js puts it in each card)
    function exportOneButtonHTML(id) {
      return `<button type="button" class="icon-btn export-one" data-export-id="${esc(id)}" aria-label="${esc(t('export_one_fav'))}">${svgIcon(EXPORT_ICON)}</button>`;
    }
    document.addEventListener('click', e => {
      const btn = e.target.closest?.('.export-one');
      if (!btn) return;
      e.preventDefault();
      exportOpen('favorites', btn.dataset.exportId);
    });
