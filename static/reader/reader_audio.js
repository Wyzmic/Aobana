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
    // Asked again at the next opening: a pairing or an index run since may have changed the
    // sentences, and a request that failed leaves no empty list behind
    function rmVoiceForget() {
      Object.assign(rmVoice, { file: '', lines: null, loading: null, offsets: null, lastShown: null, prevOn: false });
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
        // A sentence too short for a piece counts only near the last, as a piece does: a common reply further on is another
        if (at >= 0 && needle.length < 8 && at - from >= 4000) at = -1;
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
    function rmVoiceFirstOnScreen(from = null) {
      const offsets = rmVoiceOffsets();
      const here = from ?? ((rmReadAnchor() || {}).char_offset || 0);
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
      const smooth = audioScrollHow();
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
      rmHitTints();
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
    // The line a jump landed on (reader_search.js): its text on the page and where the chapter has it. Space and the top ▶
    // start there while it is on the screen, until something plays
    let rmJumped = null;
    function rmJumpedTo(range, at) {
      rmJumped = { range, at, load: rmState.loadGen };
    }
    function rmJumpedRow(part, onScreen) {
      const { range, at, load } = rmJumped || {};
      if (!range || load !== rmState.loadGen || !range.startContainer.isConnected || range.collapsed || !onScreen(range.getBoundingClientRect())) return null;
      if (part && part.media === 'epub') return rmVoice.lines?.length ? rmVoiceFirstOnScreen(at) : null;
      const line = range.startContainer.parentElement?.closest('.audiobook-line, .custom-line');
      return line?.querySelector('.audio-play[data-audio-row]')?.dataset.audioRow || null;
    }
    // Where the top ▶ (and Space) starts while the player is closed or elsewhere: the line a jump landed on, or the line
    // last played, while it is on the screen, else the first line on the screen with its own ▶. A line played
    // before the reader was moved away from it is not gone back to.
    function rmFirstPlayableOnScreen() {
      const part = rmState.part;
      const sc = rmScrollerEl();
      if (!sc) return null;
      const vr = sc.getBoundingClientRect(), vertical = rmState.dir === 'vertical', paginated = rmState.layout === 'paginated';
      const topPad = (!paginated && !vertical) ? rmAnchorTopPad() : 2;
      const onScreen = box => rmRectInViewport(box, vr, vertical, paginated, topPad);
      const landed = rmJumpedRow(part, onScreen);
      if (landed) return landed;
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
      // A load that failed, or that a newer one replaced, plays nothing: the ▶ there is another part's
      rmLoadPart(index, {}).then(ok => {
        if (ok) document.querySelector('#rm-extra-actions .rm-topbar-play')?.click();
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
      const smooth = audioScrollHow();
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
          audioHoldLines(key === (rmState.dir === 'vertical' ? 'ArrowLeft' : 'ArrowRight') ? 1 : -1, e);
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
