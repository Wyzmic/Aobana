    // Saved's exports: お気に入り and 読書メモ as text (.txt, .md, or an HTML page without audio), or one
    // HTML page with each line's audio inside it. Aobana writes the file into its Exports folder
    // (routes_export.py) and says where, with Open, and Open folder on a computer; the browser
    // downloads nothing. For お気に入り a switch keeps or leaves out where each line is from; a reading
    // note always says where it is from. A second switch adds the lines around each item, and a third
    // their audio to the page with audio, both on at first. A line
    // with no audio of its own takes the same sentence's in an audiobook (the server finds it).
    const EXPORT_TEXT_KEY = 'aobana_export_text';
    const EXPORT_SOURCE_KEY = 'aobana_export_source';
    const EXPORT_CONTEXT_KEY = 'aobana_export_context';
    const EXPORT_CONTEXT_AUDIO_KEY = 'aobana_export_context_audio';
    const exportState = { kind: '', one: false, quote: false, cards: [], texts: null, name: '', what: '', scope: '', plan: null, seq: 0, busy: false, from: null };
    const EXPORT_ICON = '<path d="M12 3v12"/><path d="m7 8 5-5 5 5"/><path d="M5 13v6a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2v-6"/>';

    const EXPORT_TEXT_FORMATS = ['txt', 'md', 'html'];
    const exportTextFormat = () => EXPORT_TEXT_FORMATS.includes(store.get(EXPORT_TEXT_KEY)) ? store.get(EXPORT_TEXT_KEY) : 'txt';
    const exportWithSource = () => exportState.kind !== 'favorites' || store.get(EXPORT_SOURCE_KEY) !== 'off';
    const exportWithContext = () => store.get(EXPORT_CONTEXT_KEY) !== 'off';
    const exportWithContextAudio = () => exportWithContext() && store.get(EXPORT_CONTEXT_AUDIO_KEY) !== 'off';

    // Text Markdown would read as formatting, kept as written: the inline marks, and a mark that
    // would start a heading, a list, a rule or a fence at a line's start
    const exportMdText = text => String(text || '').replace(/([\\`*_[\]<>])/g, '\\$1')
      .replace(/^([ \t]*)([#+=~-])/gm, '$1\\$2').replace(/^([ \t]*\d+)([.)])/gm, '$1\\$2');

    function exportSize(bytes) {
      const kb = Math.max(1, Math.round(bytes / 1024));
      return kb < 1000 ? `${fmt(kb)} KB` : `${(bytes / 1024 ** 2).toFixed(1)} MB`;
    }

    function exportToday() {
      const d = new Date();
      return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
    }

    // A line as text: its words without the furigana, and without what the page says to leave out (exportOmits)
    function exportPlainLine(html) {
      const doc = new DOMParser().parseFromString(`<!doctype html><body>${html || ''}`, 'text/html');
      doc.body.querySelectorAll('rt, rp').forEach(el => el.remove());
      if (typeof exportOmits === 'function') doc.body.querySelectorAll('*').forEach(el => { if (el.isConnected && exportOmits(el)) el.remove(); });
      doc.body.querySelectorAll('br').forEach(el => el.replaceWith('\n'));
      return doc.body.textContent.replace(/[ \t]+\n/g, '\n').trim();
    }

    // One favorite as the page and the files show it: the sentence, where it is from, its note, and
    // its audio's line, which the server finds again (a line with no audio there has none). A line of
    // another media than audiobooks may take the audio of the same sentence in its work's own
    // audiobook (match, its place the item's ctx), and its context is read again at export (ctx), the
    // one it was saved with kept for a failed read
    function exportFavoriteCard(s) {
      const voice = typeof savedVoices !== 'undefined' ? savedVoices.get(s.id) : null;
      const r = voice ? { ...s, ...voice } : s;
      const title = r.title || r.folder || '';
      const page = r.page ? t('page_n', { n: fmt(r.page) }) : '';
      const media = r.media_type || 'subs';
      const audio = (media === 'audio' || customShaped(media)) && Number.isInteger(r.rowid)
        ? { media, rowid: r.rowid, ...((globalThis.LINE_AUDIO?.media || []).includes(media) ? { voice: r.said_by || 'own' } : {}) } : null;
      const sentence = exportPlainLine(r.display_line || r.line);
      const ctx = Number.isInteger(r.rowid) && typeof r.file === 'string' ? { media, rowid: r.rowid, file: r.file } : null;
      return {
        id: s.id,
        sentence,
        source: [title, page, r.time || ''].filter(Boolean).join(' · '),
        note: typeof r.note === 'string' ? r.note.trim() : '',
        audio,
        match: media !== 'audio' && sentence ? { text: sentence, work: r.folder || r.title || '', media, place: ctx } : null,
        ctx,
        saved: typeof r.context === 'string' ? r.context : '',
        name: [title, page, r.time || ''].filter(Boolean).join(' '),
      };
    }

    // One reading note: its quote where the reader selected one, its work and place, its text; in an
    // audiobook, the sentences it stands on give it audio; in another media its quote may find the
    // same sentence in its work's own audiobook, inside the line it is on there (match, its place the
    // note's ctx). Its context is found around its place (ctx).
    function exportNoteCard(n, g, furi) {
      const place = savedNotePlace(n, g);
      const work = LANG === 'ja' ? `『${g.folder}』` : g.folder;
      const at = { file: n.file, char_offset: n.char_offset || 0, char_total: n.char_total || 0, quote: n.quote || '', selected: !!n.selected };
      const audio = g.media === 'audio' ? { media: 'audio', note: at } : null;
      const quote = rmNoteShownQuote(n, false);
      return {
        sentence: rmNoteShownQuote(n, furi),
        source: [work, place].filter(Boolean).join(' · '),
        note: String(n.text || '').trim(),
        audio,
        match: g.media !== 'audio' && quote ? { text: quote, work: g.folder, media: g.media, place: { media: g.media, note: at } } : null,
        ctx: { media: g.media, note: at },
        // How its lines join into one: a book's and an audiobook's are sentences of a paragraph, a
        // subtitle's cues, a manga page's blocks and a Custom file's lines a line each
        join: g.media === 'epub' || g.media === 'audio' ? '' : '\n',
        n,
        g,
        name: [g.folder, savedShortPart(n.part_title || n.file, g.folder)].filter(Boolean).join(' '),
      };
    }

    // An item's context as the files show it: {before, at, after} plain lines, or null. The server's,
    // read for this export; a favorite whose read failed keeps the context it was saved with, its line
    // found again by its words
    function exportContextOf(i) {
      const c = exportState.cards[i];
      const got = exportState.plan && exportState.plan.contexts ? exportState.plan.contexts[i] : null;
      const plain = list => list.map(exportPlainLine);
      if (got && Array.isArray(got.lines) && Array.isArray(got.at)) {
        const lines = plain(got.lines);
        return { before: lines.slice(0, got.at[0]), at: lines.slice(got.at[0], got.at[1] + 1), after: lines.slice(got.at[1] + 1), audio: got.audio || null };
      }
      if (!c || !c.saved) return null;
      const lines = plain(c.saved.split(/<div class="spacer"><\/div>/));
      const bare = s => s.replace(/\s+/g, '');
      const k = lines.findIndex(l => bare(l) === bare(c.sentence));
      return k < 0 ? null : { before: lines.slice(0, k), at: [lines[k]], after: lines.slice(k + 1), audio: null };
    }

    // The lines around an item in reading order, its own line marked: ▶ in text, bold in Markdown;
    // raw, the mark is that line already written. Markdown ends each line with two spaces, so each
    // stays a line of its own
    function exportAroundLines(cx, mark, md, raw = false) {
      const line = l => md ? `${exportMdText(l)}  ` : l;
      const own = raw ? mark : md ? `**${exportMdText(mark)}**  ` : `▶ ${mark}`;
      const out = [...cx.before.map(line), own, ...cx.after.map(line)];
      return md ? [...out.map(l => l.replace(/\s*\n\s*/g, ' ')), ''] : out;
    }

    // A quote in bold inside its line, as a Markdown reader shows it: ** beside a mark (「 。 、) counts
    // only with a space or another mark on its far side (CommonMark), so a mark at the quote's edge goes
    // outside the bold where a letter stands beyond it: 彼は「**行く**」と, not 彼は**「行く」**と
    function exportMdBold(pre, q, post) {
      const mark = c => !!c && /[\p{P}\p{S}]/u.test(c), space = c => !c || /\s/.test(c);
      const loose = c => space(c) || mark(c);
      let a = 0, b = q.length;
      while (a < b && (space(q[a]) || (mark(q[a]) && !loose(a ? q[a - 1] : pre.slice(-1))))) a++;
      while (b > a && (space(q[b - 1]) || (mark(q[b - 1]) && !loose(b < q.length ? q[b] : post[0])))) b--;
      if (a >= b) return exportMdText(pre + q + post);
      return `${exportMdText(pre + q.slice(0, a))}**${exportMdText(q.slice(a, b))}**${exportMdText(q.slice(b) + post)}`;
    }

    // A note's quote in the lines it stands on: {pre, q, post}, those lines whole (joined by `join`)
    // with the quote among them, a quote over two lines found across their break (a saved quote
    // has one space where the text had a break); null where the quote is not in them as shown
    // (with its furigana, say)
    function exportQuoteIn(cx, q, join = '') {
      const text = cx.at.join(join);
      if (!q) return null;
      const k = text.indexOf(q);
      if (k >= 0) return { pre: text.slice(0, k), q, post: text.slice(k + q.length) };
      const kept = [];
      for (let i = 0; i < text.length; i++) if (!/\s/.test(text[i])) kept.push(i);
      const bare = kept.map(i => text[i]).join(''), want = q.replace(/\s+/g, '');
      const at = want ? bare.indexOf(want) : -1;
      if (at < 0) return null;
      const from = kept[at], to = kept[at + want.length - 1] + 1;
      return { pre: text.slice(0, from), q: text.slice(from, to), post: text.slice(to) };
    }

    // A note's own lines, read with the plan whether or not the export takes the lines around, its
    // quote marked in them as it was selected
    function exportNoteLines(i) {
      return exportState.kind === 'notes' ? exportContextOf(i) : null;
    }

    // The sentence first: in Markdown its heading, where it is from under it in smaller italics, a
    // rule between two favorites. With its context, the number alone heads the lines around the
    // sentence, the sentence marked among them
    function exportFavoritesText(cards, md, withSource) {
      const meta = t('export_meta_favorites', { n: fmt(cards.length), date: exportToday() });
      const title = t('export_name_favorites');
      const label = t('export_note_label');
      const lines = md ? [`# ${title}`, '', meta] : [title, meta];
      cards.forEach((c, i) => {
        const source = withSource ? c.source : '';
        const cx = exportWithContext() ? exportContextOf(exportState.cards.indexOf(c)) : null;
        lines.push('');
        if (md) {
          if (i) lines.push('---', '');
          if (cx && c.sentence) lines.push(`### ${i + 1}.`, '', ...exportAroundLines(cx, c.sentence, true));
          else lines.push(`### ${i + 1}. ${exportMdText((c.sentence || source).replace(/\s*\n\s*/g, ' '))}`, '');
          if (source && c.sentence) lines.push(`*${exportMdText(source)}*`, '');
          if (c.note) lines.push(`**${label}**: ${exportMdText(c.note)}`);
        } else {
          if (cx && c.sentence) lines.push(`${i + 1}.`, ...exportAroundLines(cx, c.sentence, false));
          else lines.push(`${i + 1}. ${c.sentence}`);
          if (source) lines.push(source);
          if (c.note) lines.push(`${label}: ${c.note}`);
        }
      });
      return lines.join('\n').replace(/\n{3,}/g, '\n\n').trim();
    }

    // A note's lines in place of its quote line (rmFormatNotes' around): the whole line or lines its
    // quote is on, the quote in 「」 (bold in Markdown) inside them; for a memo with no quote, the
    // line it is on. With the context, the lines around too, its own marked ▶ (bold in Markdown). A
    // quote not found in its line as shown keeps its own line after them
    function exportNoteAround(n, q, md) {
      const i = exportState.cards.findIndex(c => c.n === n);
      const got = i >= 0 ? exportNoteLines(i) : null;
      if (!got) return null;
      const around = exportWithContext();
      const cx = around ? got : { ...got, before: [], after: [] };
      const join = exportState.cards[i].join;
      const whole = cx.at.join(join);
      const plain = md ? `${exportMdText(whole)}  ` : whole;
      const [open, close] = LANG === 'ja' ? ['「', '」'] : ['"', '"'];
      const at = q ? exportQuoteIn(cx, q, join) : null;
      if (at) return exportAroundLines(cx, md ? `${exportMdBold(at.pre, at.q, at.post)}  `
        : `${around ? '▶ ' : ''}${at.pre}${open}${at.q}${close}${at.post}`, md, true);
      const lines = around ? exportAroundLines(cx, whole, md) : exportAroundLines(cx, plain, md, true);
      return q ? [...lines, md ? `> ${exportMdText(q)}` : `${open}${q}${close}`] : lines;
    }

    // Each work's notes as the Notes drawer copies them (rmFormatNotes), under the export's title. In
    // Markdown a step smaller than the copy, as the favorites: the work ##, each note ###, a rule
    // between two
    function exportNotesText(groups, md, furi) {
      const n = groups.reduce((a, r) => a + r.list.length, 0);
      const title = t('export_name_notes');
      const head = md ? `# ${title}\n\n${t('export_meta_notes', { n: fmt(n), date: exportToday() })}` : `${title}\n${t('export_meta_notes', { n: fmt(n), date: exportToday() })}`;
      const parts = groups.map(r => rmFormatNotes(r.list, furi, true, true, { work: r.g.folder, place: x => savedNotePlace(x, r.g), around: exportNoteAround }, md)).filter(Boolean)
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
    // one; b -1: the group's notes, one work; a 'picked': the notes ticked in Select mode). A whole
    // お気に入り list is what the pane shows: its order, its work, and only the ticked sentences
    // while the ticks are out (saved.js favExportList).
    async function exportOpen(kind, a = null, b = null) {
      if (exportState.busy) return exportShowModal();
      const furi = !!(typeof rmNotesState !== 'undefined' && rmNotesState.copyFuri);
      let cards = [], texts, name, what = '', quote = false, scope = '';
      const picked = a === 'picked';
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
        let groups = picked ? savedPickedNoteGroups() : exportNoteGroups();
        if (oneWork) {
          const g = ((document.querySelector('[data-saved-pane="notes"]') || {})._groups || [])[a];
          const list = g ? savedNotesOfKind(g.notes, savedNotesKind) : [];
          if (!list.length) return;
          groups = [{ g, list }];
          scope = g.folder;
        } else if (a != null && !picked) {
          const { g, n } = savedNoteAt(a, b);
          if (!n) return;
          groups = [{ g, list: [n] }];
          quote = rmNoteIsQuote(n);
        }
        if (!groups.length) return;
        groups.forEach(r => r.list.forEach(n => cards.push(exportNoteCard(n, r.g, furi))));
        texts = md => exportNotesText(groups, md, furi);
        name = a == null || oneWork || picked ? [t('export_name_notes'), scope].filter(Boolean).join(' ') : cards[0].name;
        if (a != null && !oneWork && !picked) what = cards[0].sentence || cards[0].note || cards[0].source;
      }
      const one = a != null && !oneWork && !picked;
      Object.assign(exportState, { kind, one, quote, cards, texts, name, what, scope, plan: null, seq: exportState.seq + 1, from: document.activeElement });
      exportShowModal();
      exportPlan(exportState.seq);
    }

    // Which items have audio and the page's size; with the context switch on, each item's context too.
    // Each item's audio is looked up here, once for the window: the export sends back where it was
    // found (exportPageCard). A newer look stops the one before, here and on the server (client)
    let exportPlanAbort = null;
    async function exportPlan(seq) {
      const context = exportWithContext();
      // A note's own lines are read with or without the lines around (exportNoteLines)
      const lines = context || exportState.kind === 'notes';
      const items = exportState.cards.map(c => ({ audio: c.audio, match: c.match, ...(lines ? { context: c.ctx } : {}) }));
      let plan = { ffmpeg: !(typeof MEDIA_BOOT !== 'undefined' && MEDIA_BOOT.ffmpeg === false), audio: 0, matched: 0, bytes: 0, blocked: null }, failed = false;
      exportPlanAbort?.abort();
      const abort = exportPlanAbort = new AbortController();
      try {
        const res = await fetch('/api/export/plan', { method: 'POST', headers: { 'Content-Type': 'application/json', ...API_HEADERS }, signal: abort.signal,
          body: JSON.stringify({ items, context: lines, context_audio: context && exportWithContextAudio(), client: clientToken }) }).then(okJson);
        if (res && !res.error) plan = res; else failed = true;
      } catch (e) {
        // A look stopped by a newer one, or by the window closing, draws nothing
        if (isCancel(e)) return;
        // An index run holding the database: asked again each second while the window waits
        if (e.busy && seq === exportState.seq) {
          if (exportPlanAbort === abort) exportPlanAbort = null;
          setTimeout(() => { if (seq === exportState.seq) exportPlan(seq); }, 1000);
          return;
        }
        failed = true;
      }
      if (exportPlanAbort === abort) exportPlanAbort = null;
      if (seq !== exportState.seq) return;
      // A failed look says so: read as none, the window said no audio and the text lost its context
      exportState.plan = failed ? { ...plan, failed: true } : plan;
      exportRender();
    }

    function exportModal() {
      let m = document.getElementById('export-modal');
      if (m) return m;
      m = document.createElement('div');
      m.className = 'modal-overlay';
      m.id = 'export-modal';
      m.addEventListener('click', e => { if (e.target === m) exportClose(); });
      m.addEventListener('touchmove', noDragBehind, { passive: false });
      m.innerHTML = `<div class="modal-card welcome export-card" role="dialog" aria-modal="true" aria-labelledby="export-title" tabindex="-1">
          <div class="modal-header">
            <h3 class="modal-title" id="export-title"></h3>
            <button type="button" class="modal-close" onclick="exportClose()" aria-label="${esc(t('close'))}">${CLOSE_SVG}</button>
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
      // A look still running is no longer wanted
      if (!exportState.busy && !exportState.plan) { exportPlanAbort?.abort(); exportState.seq += 1; }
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
      if (p.blocked || p.failed) return { text: '', ok: false };
      if (!p.ffmpeg) return { text: t('player_no_ffmpeg'), ok: false, warn: true };
      if (!p.audio) return { text: exportNoAudio(), ok: false };
      const size = exportSize(p.bytes + 4096 + s.cards.length * 600);
      // How many of those take the same sentence's audio from an audiobook, said once beside the count
      const matched = p.matched || 0;
      const text = s.one ? t(matched ? 'export_audio_info_one_matched' : 'export_audio_info_one', { size })
        : t(matched ? 'export_audio_info_matched' : 'export_audio_info', { n: fmt(p.audio), total: fmt(s.cards.length), m: fmt(matched), size });
      return { text, ok: true };
    }

    // An on/off switch of the window, its words and its press
    function exportSwitchHTML(label, on, press) {
      return `<div class="export-choice">
          <div class="export-choice-head">
            <h4>${esc(t(label))}</h4>
            <div class="seg seg-fit export-format">
              <button type="button" class="seg-btn ${on ? '' : 'active'}" aria-pressed="${!on}" onclick="${press}(false)">${esc(t('lib_cache_off'))}</button>
              <button type="button" class="seg-btn ${on ? 'active' : ''}" aria-pressed="${on}" onclick="${press}(true)">${esc(t('lib_cache_on'))}</button>
            </div>
          </div>
        </div>`;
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
      // Text is written at once from what the window has: with the context on, once it is read; notes
      // once their own lines are, or their read failed (the quotes alone then)
      const off = s.busy || !!blocked || (exportWithContext() && (!s.plan || s.plan.failed)) || (s.kind === 'notes' && !s.plan);
      m.querySelector('#export-body').innerHTML = `
        ${lead ? `<p class="export-what">${esc([...lead].length > 80 ? [...lead].slice(0, 80).join('') + '…' : lead)}</p>` : ''}
        ${blocked ? `<p class="export-msg warn">${esc(t('export_err_media', { folder: blocked }))}</p>` : ''}
        ${s.plan && s.plan.failed ? `<p class="export-msg warn">${esc(t('load_failed'))}</p>` : ''}
        ${s.kind === 'favorites' ? exportSwitchHTML('export_source', exportWithSource(), 'exportSetSource') : ''}
        ${exportSwitchHTML('export_context', exportWithContext(), 'exportSetContext')}
        ${exportWithContext() ? exportSwitchHTML('export_context_sound', exportWithContextAudio(), 'exportSetContextAudio') : ''}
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

    // The context's lines are read with the plan, and its audio counted in the size: asked again
    function exportSetContext(on) {
      if (exportState.busy || on === exportWithContext()) return;
      store.set(EXPORT_CONTEXT_KEY, on ? 'on' : 'off');
      exportState.plan = null;
      exportState.seq += 1;
      exportRender();
      exportPlan(exportState.seq);
    }

    // The context's audio is found with the plan (an audiobook's, or the work's audiobook's for a
    // line with none of its own) and counted in the size: asked again
    function exportSetContextAudio(on) {
      if (exportState.busy || on === exportWithContextAudio()) return;
      store.set(EXPORT_CONTEXT_AUDIO_KEY, on ? 'on' : 'off');
      exportState.plan = null;
      exportState.seq += 1;
      exportRender();
      exportPlan(exportState.seq);
    }

    // A favorite without where it is from is named by its first words, not its title
    function exportFileName() {
      const s = exportState, c = s.cards[0];
      if (!s.one || exportWithSource() || !c) return s.name;
      const words = String(c.sentence || c.note || '').replace(/\s+/g, ' ').trim();
      // Cut by characters, so a name never ends in half of 𠮟 or an emoji
      const chars = Array.from(words);
      return chars.length > 30 ? chars.slice(0, 30).join('') : words || s.name;
    }

    // One card as the page gets it: with the context on, the lines around it and their audio; a note's
    // quote shows in the whole line it is on, a memo with no quote the line it is on. Its audio is
    // where the plan found it (found, null for none), with the audiobook's name where the page says
    // it (voice); without a plan, the server looks for it
    function exportPageCard(c, i, withSource, withAudio) {
      const s = exportState;
      const out = { sentence: c.sentence, source: withSource || s.kind === 'notes' ? c.source : '', note: c.note };
      const found = s.plan && Array.isArray(s.plan.found) && s.plan.found.length === s.cards.length ? s.plan.found : null;
      if (withAudio && found) {
        out.found = found[i] || null;
        const name = Array.isArray(s.plan.names) ? s.plan.names[i] : null;
        if (out.found && typeof name === 'string' && name) out.voice = name;
      } else if (withAudio) Object.assign(out, { audio: c.audio, match: c.match });
      const own = exportNoteLines(i);
      if (own) {
        // A note's quote inside the line or lines it is on: the whole of them, the quote marked
        // (parts); a memo with no quote, the line it is on
        const at = out.sentence ? exportQuoteIn(own, out.sentence, c.join) : null;
        if (at) Object.assign(out, { sentence: at.pre + at.q + at.post }, at.pre || at.post ? { parts: [at.pre, at.q, at.post] } : {});
        if (!out.sentence) out.sentence = own.at.join(c.join);
      }
      const cx = exportWithContext() ? exportContextOf(i) : null;
      if (cx) {
        const lines = [...cx.before, out.sentence, ...cx.after];
        // Its lines' audio a line each, the item's own lines one line here as in `lines`
        const refs = cx.audio && Array.isArray(cx.audio.lines) ? cx.audio.lines : null;
        const audio = refs && refs.length === cx.before.length + cx.at.length + cx.after.length
          ? { lines: [...refs.slice(0, cx.before.length), null, ...refs.slice(refs.length - cx.after.length)] } : null;
        out.context = { lines, at: [cx.before.length, cx.before.length], audio: withAudio && exportWithContextAudio() ? audio : null };
      }
      return out;
    }

    // format: txt, md or html; withAudio: the page with each line's audio, else html is the text page
    async function exportGo(format, withAudio = false) {
      const s = exportState;
      if (s.busy) return;
      s.busy = true;
      exportRender({ text: t('export_working') });
      const withSource = exportWithSource();
      const body = { kind: s.kind, format, name: exportFileName(), stamp: !s.one };
      const [titleKey, metaKey] = { favorites: ['export_name_favorites', 'export_meta_favorites'], notes: ['export_name_notes', 'export_meta_notes'] }[s.kind];
      if (format === 'html') {
        body.audio = !!withAudio;
        const words = Object.fromEntries(['ja', 'en'].map(lang => [lang, {
          ...exportPageLabels(lang),
          title: exportSay(lang, titleKey),
          meta: exportSay(lang, metaKey, { n: s.cards.length, date: exportToday() }),
        }]));
        body.page = {
          lang: LANG,
          title: t(titleKey),
          meta: t(metaKey, { n: fmt(s.cards.length), date: exportToday() }),
          ...exportPageLabels(LANG),
          theme: themeChoice(),
          words,
          cards: s.cards.map((c, i) => exportPageCard(c, i, withSource, withAudio)),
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
        exportMarkDone(s.kind, s.cards);
        // An export made from Select mode ends it, its file written: the bar and the ticks go, the items
        // now marked 書き出し済み
        if (typeof favPicking !== 'undefined' && favPicking && typeof savedSelToggle === 'function') savedSelToggle(false);
        return;
      }
      exportFailed(res);
    }

    // Once a file is written, each item in it is marked 「書き出し済み」 with the day, again at
    // each export: a favorite in the stored list (exported_at, in ms, as note_at), a note in the
    // notes file (/api/export/marked, in seconds, as the notes' own times)
    async function exportMarkDone(kind, cards) {
      if (kind === 'favorites') {
        const ids = new Set(cards.map(c => c.id).filter(Boolean));
        if (!ids.size) return;
        savedSentences = loadSavedSentences();
        const now = Date.now();
        let hit = false;
        savedSentences.forEach(x => { if (ids.has(x.id)) { x.exported_at = now; hit = true; } });
        if (!hit) return;
        if (!store.set('savedSentences', JSON.stringify(savedSentences))) {
          savedSentences = loadSavedSentences();
          if (typeof favStorageFullNotice === 'function') favStorageFullNotice();
          return;
        }
        if (typeof favNoteRefresh === 'function') ids.forEach(favNoteRefresh);
        if (typeof savedSelBar === 'function') savedSelBar();
        return;
      }
      const notes = cards.filter(c => c.n && c.g).map(c => ({ media: c.g.media, folder: c.g.folder, id: c.n.id }));
      if (!notes.length) return;
      const res = await apiPost('/api/export/marked', { notes }).catch(() => null);
      if (!res || !res.works || typeof savedNotes === 'undefined' || !savedNotes) return;
      for (const [wkey, list] of Object.entries(res.works)) {
        if (Array.isArray(list) && savedNotes[wkey]) savedNotes[wkey] = savedKeepPartTitles(list, savedNotes[wkey]);
      }
      if (TAB === 'saved' && savedPaneOpen === 'notes') renderSavedNotes();
      if (typeof savedSelBar === 'function') savedSelBar();
    }

    // A poll that fails (a sleep, a busy moment) is asked again: the job goes on writing the file.
    // Only a job the server no longer knows, or this many failed polls in a row, end the wait
    const EXPORT_FOLLOW_MISSES = 50;
    async function exportFollow(job) {
      let missed = 0;
      for (;;) {
        await new Promise(done => setTimeout(done, 400));
        let state = null;
        try { state = await fetch(`/api/export/job/${encodeURIComponent(job)}`).then(r => r.json()); } catch (e) {}
        if (state && state.error === 'Unknown job') return null;
        if (!state || typeof state !== 'object') {
          missed += 1;
          if (missed >= EXPORT_FOLLOW_MISSES) return null;
          continue;
        }
        missed = 0;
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
      box.querySelector('.export-notice-text').textContent = res && res.error === 'missing' ? t('reveal_err_gone') : revealErrText(res);
      box.classList.add('warn');
    }

    // Esc closes the window, unless it ends an IME composition
    document.addEventListener('keydown', e => {
      if (e.key !== 'Escape' || e.isComposing || e.keyCode === 229) return;
      const m = document.getElementById('export-modal');
      if (!m || !m.classList.contains('open')) return;
      // A window opened over it keeps its own Esc
      if (typeof topDialog === 'function' && topDialog() && topDialog() !== m) return;
      e.preventDefault();
      e.stopPropagation();
      exportClose();
    }, true);

    // A word of i18n.js in one language, whichever the app shows: t() with that language's words and numbers
    function exportSay(lang, key, vars = {}) {
      const template = (I18N[lang] && I18N[lang][key]) || I18N.ja[key] || key;
      const n = vars.n;
      return template.replace(/\{n\|([^|}]*)\|([^}]*)\}/g, (_, one, many) => (n === 1 ? one : many))
        .replace(/\{(\w+)\}/g, (m, k) => (k in vars ? (k === 'n' ? Number(n).toLocaleString(lang === 'ja' ? 'ja-JP' : 'en-US') : String(vars[k])) : m));
    }
    // What the page's buttons say (routes_export PAGE_LABELS), in one language
    function exportPageLabels(lang) {
      const say = key => exportSay(lang, key);
      return {
        play_all: say('export_play_all'), note_label: say('export_note_label'), line_label: say('player_play'),
        voice_label: say('export_voice_label'), pause_label: say('player_pause'), with_context: say('export_context'),
        play_card: say('export_play_context'), speed_label: say('player_speed'), volume_label: say('player_volume'),
        slower_label: say('player_slower'), faster_label: say('player_faster'), theme_label: say('theme_label'),
        theme_paper: say('theme_paper'), theme_haze: say('theme_haze'), theme_night: say('theme_night'),
        theme_midnight: say('theme_midnight'),
      };
    }
    // The same, with the title and count line of each kind, for a page the update rewrites
    function exportUpgradeWords(lang) {
      return { ...exportPageLabels(lang), name_favorites: exportSay(lang, 'export_name_favorites'), name_notes: exportSay(lang, 'export_name_notes'),
        meta_favorites: exportSay(lang, 'export_meta_favorites'), meta_notes: exportSay(lang, 'export_meta_notes') };
    }

    // The pages that Aobana 3.2 and 3.3 wrote are rewritten in today's format, once a run of the server,
    // each in the language it was written in; a notice at the bottom right shows how far it is, as the
    // difficulty count's does, and what it did once it ends, until closed
    // What the update did, a sentence a count, none for a count of 0; a file left is said once, for
    // every cause, the names in the log
    function exportUpgradeSaid(st) {
      const out = [];
      if (st.upgraded) out.push(t('export_upgraded', { n: fmt(st.upgraded) }));
      if (st.left) out.push(t(st.upgraded ? 'export_upgrade_left' : 'export_upgrade_left_only', { n: fmt(st.left) }));
      if (st.readonly) out.push(t('export_upgrade_readonly', { n: fmt(st.readonly) }));
      return out.join(' ');
    }
    function exportUpgradeNotice(st) {
      let box = document.getElementById('export-upgrade-notice');
      if (!st || st.dismissed || !(st.finished ? exportUpgradeSaid(st) : st.total)) { if (box) box.remove(); return; }
      const state = st.finished ? 'finished' : 'running';
      if (!box || box.dataset.state !== state) {
        if (!box) {
          box = document.createElement('div');
          box.id = 'export-upgrade-notice';
          box.setAttribute('role', 'status');
          document.getElementById('task-stack').insertBefore(box, document.getElementById('coverage-notice'));
        }
        box.dataset.state = state;
        box.className = 'task-notice' + (st.finished && st.left ? ' warn' : '');
        box.innerHTML = st.finished
          ? `<span>${esc(exportUpgradeSaid(st))}</span>
             <button class="btn" type="button">${esc(t('close'))}</button>`
          : `<div><div>${esc(t('export_upgrading'))}</div><div class="progress"><div></div></div><div class="progress-text"></div></div>`;
        box.querySelector('button')?.addEventListener('click', () => {
          box.remove();
          exportUpgradeCall({ dismiss: true }).catch(() => {});
        });
      }
      if (!st.finished) {
        box.querySelector('.progress > div').style.width = (100 * st.done / st.total).toFixed(1) + '%';
        box.querySelector('.progress-text').textContent = t('export_upgrade_count', { done: fmt(st.done), total: fmt(st.total) });
      }
    }
    function exportUpgradeCall(body) {
      return fetch('/api/export/upgrade-pages', body ? { method: 'POST', headers: { 'Content-Type': 'application/json', ...API_HEADERS },
        body: JSON.stringify(body) } : {}).then(okJson);
    }
    // The first page of a run starts it 3 s after it loads, out of the way of the page's own loading;
    // every page after (another tab) shows the notice as it stands at once, until it is closed
    async function exportUpgradePages() {
      let st = await exportUpgradeCall().catch(() => null);
      if (st && !st.started) {
        await new Promise(r => setTimeout(r, 3000));
        st = await exportUpgradeCall({ labels: { ja: exportUpgradeWords('ja'), en: exportUpgradeWords('en') }, theme: themeChoice() }).catch(() => null);
      }
      while (st && !st.finished && !st.dismissed) {
        exportUpgradeNotice(st);
        await new Promise(r => setTimeout(r, 700));
        st = await exportUpgradeCall().catch(() => null);
      }
      exportUpgradeNotice(st);
    }
    document.addEventListener('DOMContentLoaded', () => {
      if (window.top === window) exportUpgradePages();
    });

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
