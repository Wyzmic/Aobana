(function (host) {
  'use strict';
  const PREFETCH_BYTES = 2 * 1024 * 1024;
  const BATCH = 64;
  // The pause between lines of one track may begin this late into a next line that starts the moment
  // the last one ends; later than that, the pause is left out, never put inside it
  const HOLD_LATE = .03;
  const yieldTurn = () => new Promise(resolve => setTimeout(resolve, 0));

  class Cursor {
    constructor(file, key) {
      this.file = file;
      this.key = key;
      this.visited = new Set(key ? [key] : []);
      this.rows = new Map(file.lines.map(row => [row.key, row]));
    }
    clone() {
      const copy = new Cursor(this.file, this.key);
      copy.visited = new Set(this.visited);
      return copy;
    }
    async next(choice, valid = () => true, skipChoices = false) {
      const graph = this.file.graph;
      if (!graph || !graph.nodes) return {reason: 'no_graph'};
      let current = this.key;
      for (let count = 0; valid(); count++) {
        if (count && count % BATCH === 0) await yieldTurn();
        const node = graph.nodes[current];
        if (!node) return {reason: 'unresolved'};
        if (node.stop) return {reason: node.stop};
        const edges = node.next || [];
        if (!edges.length) return {reason: 'end'};
        let edge;
        if (node.menu || node.choice || edges.length > 1) {
          if (choice === undefined && !skipChoices) return {reason: node.menu ? 'topic' : 'choice', choices: edges};
          edge = choice === undefined ? edges[0] : edges.find(e => e.id === choice);
          choice = undefined;
          if (!edge) return {reason: 'unresolved'};
        } else edge = edges[0];
        if (edge.condition || !edge.target) return {reason: 'unresolved'};
        current = edge.target;
        if (this.visited.has(current)) {
          this.key = current;
          return {reason: graph.nodes[current]?.menu ? 'topic' : 'loop',
            choices: graph.nodes[current]?.menu ? graph.nodes[current].next : undefined};
        }
        this.visited.add(current);
        this.key = current;
        const nextNode = graph.nodes[current];
        if (!nextNode) return {reason: 'unresolved'};
        if (nextNode.hidden || nextNode.repeated) return {reason: 'unresolved'};
        const row = this.rows.get(current);
        if (row?.clip) return {row};
        if (nextNode.menu || nextNode.choice) continue;
      }
      return {reason: 'cancelled'};
    }
  }

  class PageCursor extends Cursor {
    constructor(file, key) { super(file, key); this.index = file.lines.findIndex(r => r.key === key); this.excluded = []; }
    clone() {
      const copy = new PageCursor(this.file, this.key); copy.index = this.index;
      copy.excluded = [...this.excluded]; return copy;
    }
    async next(choice, valid = () => true, skipChoices = false) {
      for (let count = 0; valid(); count++) {
        if (count && count % BATCH === 0) await yieldTurn();
        const node = this.file.graph?.nodes?.[this.key];
        if (node?.choice || node?.menu) {
          const edges = node.next || [];
          if (choice === undefined && !skipChoices) return {reason: node.menu ? 'topic' : 'choice', choices: edges};
          if (choice !== undefined) {
            const edge = edges.find(e => e.id === choice);
            choice = undefined;
            if (!edge?.target) return {reason: 'unresolved'};
            const target = this.file.lines.findIndex(r => r.key === edge.target);
            if (target < 0) return {reason: 'unresolved'};
            if (target <= this.index) return {reason: 'loop'};
            const groups = edges.map(e => this.rows.get(e.target)?.group).filter(Boolean);
            this.excluded = this.excluded.filter(g => !groups.includes(g));
            this.excluded.push(...edges.filter(e => e !== edge).map(e => this.rows.get(e.target)?.group).filter(Boolean));
            this.index = target - 1;
          }
        }
        const row = this.file.lines[++this.index];
        if (!row) return {reason: 'end'};
        this.key = row.key;
        if (this.excluded.some(g => row.group === g || row.group?.startsWith(g + '/'))) { this.key = null; continue; }
        if (row.clip) return {row};
      }
      return {reason: 'cancelled'};
    }
  }

  const raw = url => url + (url.includes('?') ? '&' : '?') + 'raw=1';
  let boostContext = null;
  // Up to full volume through the element; a boost through Web Audio, with a limiter so a peak never clips
  function level(audio, volume, gainDb) {
    const gain = 10 ** ((Number(gainDb) || 0) / 20);
    if (gain <= 1 || typeof AudioContext === 'undefined') { audio.volume = Math.min(1, volume * gain); return; }
    if (!audio.boost) {
      boostContext ||= new AudioContext();
      const source = boostContext.createMediaElementSource(audio), amp = boostContext.createGain(), limiter = boostContext.createDynamicsCompressor();
      Object.entries({threshold: -0.1, knee: 0, ratio: 20, attack: .003, release: .1}).forEach(([k, v]) => { limiter[k].value = v; });
      source.connect(amp).connect(limiter).connect(boostContext.destination);
      audio.boost = {amp, nodes: [source, amp, limiter]};
    }
    boostContext.resume?.();
    audio.volume = 1; audio.boost.amp.gain.value = volume * gain;
  }

  function release(audio) {
    if (!audio) return;
    audio.boost?.nodes.forEach(node => node.disconnect());
    audio.onended = audio.onerror = audio.ontimeupdate = audio.onloadedmetadata = audio.onseeked = audio.onplay = audio.onpause = null;
    audio.pause();
    audio.removeAttribute('src');
    audio.load();
    audio.remove?.();
  }

  class Player {
    constructor(options = {}) {
      this.makeAudio = options.audio || (() => new Audio());
      this.fetch = options.fetch || ((...args) => fetch(...args));
      this.change = options.change || (() => {});
      this.notice = options.notice || (() => {});
      this.store = options.store || {get: () => null, set: () => {}};
      this.intent = 0;
      this.rate = this.preference('aobana_player_rate', 1, .25, 3);
      this.volume = this.preference('aobana_player_volume', 1, 0, 1);
      this.repeat = false;
      this.skipChoices = this.store.get('aobana_player_skip_choices') === '1';
      this.autoplay = this.store.get('aobana_player_autoplay') !== '0';
      this.follow = true;
      this.fullscreen = false;
      this.state = 'closed';
      this.history = [];
      // The page's pause between lines, in seconds: a function, or null for none
      this.lineGap = null;
      this.playOn = false; this.atEnd = null;
      this.holding = false;
      this.gapFrom = -Infinity;
    }
    // Repeat plays the sentence again, in a chapter too (A-03): an audiobook's chapter or book is one
    // track, so at the sentence's end the audio goes back to its start, as Search plays it (clip start
    // to end), with no pause; switched on in the pause, the sentence just heard. A movie's track plays
    // whole again.
    get repeat() { return !!this.repeating; }
    set repeat(on) {
      this.repeating = !!on;
      clearTimeout(this.loopTimer);
      if (!this.audio || this.state !== 'playing' || !this.sentenceLoop()) return;
      if (on && this.holding && this.heldRow) {
        this.loopRow = this.heldRow; this.audio.currentTime = this.gapFrom = this.loopRange(this.heldRow).start;
        this.unhold(); this.movieSync(); return;
      }
      this.loopRow = on ? this.row : null;
      this.scheduleLoop(); this.scheduleGap();
    }
    sentenceLoop() { return !!this.movie && this.file?.media === 'audio'; }
    // What Repeat plays again: the sentence's row, or in a book paired with its audiobook every row of
    // the book's sentence lit (reader_core.js rmVoiceLoopRows), so the whole sentence on the page repeats
    loopRange(row) {
      const group = row && typeof rmVoiceLoopRows === 'function' ? rmVoiceLoopRows(this, row) : null;
      const rows = group ? (this.movie?.rows || []).filter(r => group.includes(Number(r.rowid))) : [];
      const first = rows[0] || row, last = rows[rows.length - 1] || row;
      return { first, last, start: Number(first?.clip?.start), end: Number(last?.clip?.end) };
    }
    scheduleLoop() {
      clearTimeout(this.loopTimer);
      const audio = this.audio;
      if (!this.repeat || !this.sentenceLoop() || this.state !== 'playing' || this.holding || !audio) return;
      if (!this.loopRow || !this.movie.rows.includes(this.loopRow)) this.loopRow = this.row;
      const token = this.intent;
      const arm = () => {
        const row = this.loopRow, span = this.loopRange(row), start = span.start, end = Math.min(span.end, this.bounds()?.end ?? Infinity);
        if (!(end > start)) return;
        this.loopTimer = setTimeout(() => {
          if (token !== this.intent || this.audio !== audio || this.state !== 'playing' || this.holding || !this.repeat) return;
          if (this.loopRow === row && audio.currentTime >= end - .015) { audio.currentTime = this.gapFrom = start; this.movieSync(); this.emit(); }
          arm();
        }, Math.max(10, (end - audio.currentTime) / this.rate * 1000));
      };
      arm();
    }
    preference(key, fallback, low, high) {
      const saved = this.store.get(key);
      const value = saved === null ? fallback : Number(saved);
      return Number.isFinite(value) && value >= low && value <= high ? value : fallback;
    }
    emit() { this.session(); this.change(this); }
    // The system's media controls (a phone's notification and lock screen, a headset, the browser's own) show
    // and do what the bar does: the line or span the bar plays, its ▶ and ⏸, ⏮ and ⏭ where the bar has them
    session() {
      const ms = typeof navigator === 'undefined' ? null : navigator.mediaSession;
      if (!ms) return;
      const act = (name, handler) => { try { ms.setActionHandler(name, handler); } catch (_) { return; } };
      if (!this.sessionWired) {
        this.sessionWired = true;
        act('play', () => { if (this.state !== 'playing' && this.state !== 'loading') this.resume(); });
        act('pause', () => { if (this.state === 'playing' || this.state === 'loading') this.pause(); });
        act('seekto', details => {
          const bounds = this.bounds();
          if (bounds && Number.isFinite(details?.seekTime)) this.seek(details.seekTime / bounds.duration);
        });
        act('seekbackward', null); act('seekforward', null);
      }
      const on = !!this.row && !!this.file && this.state !== 'closed';
      const back = on && this.canGoBack(), ahead = on && this.canGoNext();
      if (back !== this.sessionBack) { this.sessionBack = back; act('previoustrack', back ? () => this.previous() : null); }
      if (ahead !== this.sessionAhead) { this.sessionAhead = ahead; act('nexttrack', ahead ? () => this.next(undefined, true, true) : null); }
      const key = on ? `${this.file.file || this.file.title}\n${this.row.key}` : '';
      if (key !== this.sessionKey) {
        this.sessionKey = key;
        // The chapter after the work on the second line: Firefox for Android shows no album
        const work = on ? this.file.title || '' : '', chapter = on ? this.row.heading || '' : '';
        try {
          ms.metadata = on && typeof MediaMetadata === 'function'
            ? new MediaMetadata({title: this.row.text || '', artist: chapter && !work.includes(chapter) ? `${work} · ${chapter}` : work}) : null;
        } catch (_) { ms.metadata = null; }
      }
      ms.playbackState = !on ? 'none' : this.state === 'playing' || this.state === 'loading' ? 'playing' : 'paused';
      if (typeof ms.setPositionState !== 'function') return;
      const bounds = on && this.audio ? this.bounds() : null;
      // The system moves its bar on by itself from the last position, so it is told again only when that
      // guess goes wrong (a seek, ▶ or ⏸, the speed, another span): a position sent on every time update
      // reset the bar under a drag in the Mac's Now Playing, which then jumped back
      const now = Date.now(), last = this.sessionPosition;
      const position = bounds ? Math.max(0, Math.min(bounds.duration, this.audio.currentTime - bounds.start)) : null;
      const moving = !!bounds && !this.audio.paused;
      if (bounds && last && last.duration === bounds.duration && last.rate === this.rate && last.moving === moving
        && Math.abs(last.position + (moving ? (now - last.at) / 1000 * this.rate : 0) - position) < .75) return;
      if (!bounds && last === null) return;
      this.sessionPosition = bounds ? {at: now, position, duration: bounds.duration, rate: this.rate, moving} : null;
      try {
        if (bounds) ms.setPositionState({duration: bounds.duration, playbackRate: this.rate, position});
        else ms.setPositionState();
      } catch (_) { return; }
    }
    dropPrefetch() {
      this.prefetchAbort?.abort();
      this.prefetchAbort = null;
      release(this.prefetched?.audio);
      if (this.prefetched?.url) URL.revokeObjectURL(this.prefetched.url);
      this.prefetched = null;
    }
    bump(keepAudio = false) {
      this.intent++;
      this.request?.abort();
      this.request = null;
      this.dropPrefetch();
      clearTimeout(this.endTimer);
      clearTimeout(this.gapTimer); clearTimeout(this.holdTimer); this.holding = false;
      clearTimeout(this.waitTimer); clearTimeout(this.loopTimer); this.waiting = this.afterWait = null;
      if (!keepAudio) { release(this.audio); this.audio = null; }
      if (!keepAudio && this.activeURL) { URL.revokeObjectURL(this.activeURL); this.activeURL = null; }
      return this.intent;
    }
    allowed(row) {
      return (!this.sections || this.sections.includes(row.section)) && (!this.only || this.only.has(String(row.rowid)));
    }
    // Where the play may go on to: Reading mode plays a file on past the section started
    // (playOn); a choice and a search card's context keep to their own lines
    within(row) {
      return (this.playOn || !this.sections || this.sections.includes(row.section)) && (!this.only || this.only.has(String(row.rowid)));
    }
    // After a movie's track with playOn: the lines after its last one, in page order
    afterMovie() {
      const keys = new Set(this.movie.reels.flat().map(r => r.key));
      let last = -1;
      this.file.lines.forEach((r, i) => { if (keys.has(r.key)) last = i; });
      return last < 0 ? null : new PageCursor(this.file, this.file.lines[last].key);
    }
    async leaveMovie() {
      const cursor = this.afterMovie();
      if (!cursor) return false;
      this.movie = null; this.only = null; this.sections = null; this.pageMode = true; this.continuous = true;
      this.cursor = cursor; this.history = [];
      await this.next();
      return true;
    }
    movieRow(time) {
      const rows = this.movie.rows;
      let row = rows[0];
      for (const r of rows) if (r.clip.start <= time + .001) row = r; else break;
      return row;
    }
    movieSync() {
      if (!this.movie || !this.audio) return;
      // During the pause between sentences the one just heard stays marked
      // With Repeat the sentence repeated stays marked to its end; a seek away from it repeats the one there
      const time = this.audio.currentTime, loop = this.repeat && this.sentenceLoop() ? this.loopRow : null;
      const span = loop ? this.loopRange(loop) : null;
      const inLoop = !!loop && time >= span.start - .05 && time <= span.end + .35;
      const inner = inLoop && span.first !== span.last ? this.movieRow(Math.min(Math.max(time, span.start), span.end - .001)) : loop;
      const row = this.holding && this.heldRow ? this.heldRow : inLoop ? inner : this.movieRow(time);
      if (loop && !inLoop && !this.holding) this.loopRow = row;
      if (row !== this.row) { this.history = this.movie.rows.slice(0, this.movie.rows.indexOf(row)); this.row = row; }
    }
    useReel(index) {
      this.movie.index = index; this.movie.rows = this.movie.reels[index]; this.history = [];
      return this.movie.rows[0];
    }
    async movieJump(step) {
      const rows = this.movie.rows, row = rows[rows.indexOf(this.row) + step];
      if (!row && step > 0 && !this.movie.reels[this.movie.index + 1] && this.playOn) { await this.leaveMovie(); return; }
      if (!row && this.movie.reels[this.movie.index + step]) {
        const reel = (this.useReel(this.movie.index + step), this.movie.rows), to = step > 0 ? reel[0] : reel[reel.length - 1];
        await this.start(to, this.bump(), null, to.clip.start); return;
      }
      if (!row || !this.audio) return;
      this.audio.currentTime = row.clip.start; this.gapFrom = Number(row.clip.start); this.loopRow = row;
      // A step during the pause between sentences plays the sentence stepped to at once. Repeat
      // repeats the sentence stepped to: its end is timed now, not the one stepped from
      if (this.holding) this.unhold(); else this.scheduleGap();
      this.movieSync(); this.scheduleLoop(); this.emit();
    }
    // `place`: where in the file to begin instead of `rowid`'s start, {rowid, offset} mid-line or
    // {rowid, after: true} once that line has ended, so play goes on from where the player was
    async open(loader, rowid, continuous, sections = null, pageMode = false, only = null, playlist = null, keepFollow = false, movie = false, onlyEnd = 'context_end', place = null) {
      const token = this.bump();
      this.playlist = playlist;
      this.pending = true; this.state = 'loading'; this.boundary = null; this.emit();
      const request = new AbortController(); this.request = request;
      try {
        const [file, limit] = await Promise.all([loader(request.signal), only]);
        if (token !== this.intent) return;
        const placed = place ? file.lines.find(r => String(r.rowid) === String(place.rowid) && r.clip) : null;
        let row = placed || file.lines.find(r => String(r.rowid) === String(rowid));
        const timed = r => !!r.clip?.track && Number.isFinite(r.clip.start);
        const reelOf = track => file.lines.filter(r => r.clip?.track === track && Number.isFinite(r.clip.start)).sort((a, b) => a.clip.start - b.clip.start);
        let reels = [];
        if (movie && row?.clip?.track) reels = [reelOf(row.clip.track)];
        else if (pageMode || sections) {
          const voiced = file.lines.filter(r => r.clip && (!sections || sections.includes(r.section)));
          if (voiced.length && voiced.every(timed)) reels = [...new Set(voiced.map(r => r.clip.track))].map(reelOf);
        }
        reels = reels.filter(reel => reel.length);
        const at = Math.max(0, reels.findIndex(reel => reel.includes(row)));
        // A movie plays from its start; an audiobook from the line pressed
        if (reels.length && file.media !== 'audio') row = reels[at][0];
        if (!row?.clip) { this.pending = false; this.state = 'closed'; this.emit(); return; }
        this.file = file; this.row = row; this.continuous = continuous;
        this.sections = sections; this.sectionEnded = false;
        this.movie = reels.length ? {rows: reels[at], reels, index: at} : null;
        this.only = this.movie ? new Set(reels.flat().map(r => String(r.rowid))) : limit ? new Set(limit.map(String)) : null;
        this.onlyEnd = onlyEnd;
        this.pageMode = pageMode;
        this.playlist = playlist;
        this.history = []; this.cursor = new PageCursor(file, row.key); if (!keepFollow) this.follow = true;
        // After a line that has ended, what follows it comes next: a line of a longer track plays its last
        // moment again so the pause and the next line come as after any line; a line in a file of its own
        // is not played again, the next one starts at once
        let offset = null;
        if (placed) {
          const end = placed.clip.end != null ? Number(placed.clip.end) : NaN;
          if (place.after && !Number.isFinite(end)) { this.pending = false; await this.onward(false, row); return; }
          offset = place.after ? end - .02 : Number.isFinite(place.offset) ? place.offset : null;
          if (offset != null) this.gapFrom = offset;
        }
        await this.start(row, token, null, offset);
      } catch (error) {
        if (token !== this.intent) return;
        this.pending = false; this.state = 'failed'; this.notice('load_failed'); this.emit();
      }
    }
    bounds() {
      const duration = this.audio?.duration;
      if (!Number.isFinite(duration)) return null;
      if (this.movie && this.file?.media === 'audio') {
        // An audiobook's lines are a span of one long file: the bar and the end are that span's
        const rows = this.movie.rows, from = Number(rows[0]?.clip?.start), to = Math.min(duration, Number(rows[rows.length - 1]?.clip?.end));
        return Number.isFinite(from) && to > from ? {start: from, end: to, duration: to - from} : null;
      }
      if (this.movie) return duration > 0 ? {start: 0, end: duration, duration} : null;
      let start = Number(this.row?.clip?.start);
      let end = Number(this.row?.clip?.end);
      start = Math.max(0, Number.isFinite(start) ? start : 0);
      end = Number.isFinite(end) ? Math.min(duration, end) : duration;
      return Number.isFinite(end) && end > start ? {start, end, duration: end - start} : null;
    }
    async start(row, token = this.bump(), prefetched = null, offset = null) {
      if (token !== this.intent) return;
      release(this.audio);
      if (this.activeURL) URL.revokeObjectURL(this.activeURL);
      this.activeURL = prefetched?.key === row.key ? prefetched.url : null;
      if (prefetched && !this.activeURL) URL.revokeObjectURL(prefetched.url);
      const audio = this.makeAudio(); this.audio = audio;
      // A sentence played from its start has no pause before it; a resumed one keeps the pause it had
      if (offset == null) this.gapFrom = Number(row.clip.start);
      this.loopRow = row; this.row = row; this.pending = false; this.state = 'loading'; this.boundary = null; this.emit();
      audio.preload = 'metadata'; audio.defaultPlaybackRate = this.rate; audio.playbackRate = this.rate; level(audio, this.volume, this.file?.gain_db);
      audio.preservesPitch = true;
      const valid = () => token === this.intent && this.audio === audio;
      let finished = false;
      // Why a clip failed: the browser's own code and words in the console with the clip's address, and
      // the code on screen, so a broken file is easy to find
      const why = error => {
        const code = audio.error ? audio.error.code : 0;
        if (typeof console !== 'undefined') console.warn('Aobana: audio could not be played', { url: audio.currentSrc || audio.src, code, message: (audio.error && audio.error.message) || (error && error.message) || '' });
        return code;
      };
      const finish = async (failed, error) => {
        if (!valid() || finished) return;
        finished = true; clearTimeout(this.endTimer); audio.pause();
        if (failed) this.notice('broken', { code: why(error) });
        // With no pause set the line ends at once, in the same turn, as before
        const seconds = !failed && !this.repeat && this.lineGap ? this.lineGap() : null;
        if (typeof seconds === 'number' && seconds >= 0 && await this.wait(row, seconds)) return;
        await this.onward(failed, row);
      };
      this.finish = finish;
      audio.onerror = () => finish(true);
      audio.onended = () => finish(false);
      // A pause or play from outside the page (a headset, a call, the system's controls) is the bar's own
      // The pause between sentences is the player's own: it stops the audio and stays 'playing'
      audio.onpause = () => { if (valid() && !finished && !audio.ended && this.state === 'playing' && !this.holding && audio.paused) this.pause(); };
      audio.onplay = () => {
        if (this.audio !== audio) { audio.pause(); return; }
        // A play the element has undone by now is no play from outside: ⏸ as a line starts pauses the
        // element before the play event its own start queued
        if (audio.paused) return;
        if (this.holding) { this.unhold(); return; }
        if (this.state !== 'playing' && this.state !== 'loading') { audio.pause(); this.resume(); }
      };
      audio.ontimeupdate = () => {
        if (!valid()) return;
        const bounds = this.bounds();
        if (bounds && audio.currentTime >= bounds.end) finish(false);
        else { this.movieSync(); this.emit(); }
      };
      audio.src = this.activeURL || raw(row.clip.url);
      try {
        if (row.clip.start != null || offset != null) {
          await this.ready(audio, valid);
          if (!valid()) return;
          const bounds = this.bounds();
          if (!bounds) throw new Error('Invalid clip bounds');
          await this.seekTo(audio, offset != null ? Math.max(bounds.start, Math.min(offset, bounds.end - .02))
            : this.movie && this.file?.media === 'audio' ? Number(row.clip.start) : bounds.start, valid);
        }
        if (!valid()) return;
        audio.playbackRate = this.rate;
        await audio.play();
        if (!valid()) { release(audio); return; }
        this.state = 'playing'; this.scheduleEnd(); this.scheduleGap(); this.scheduleLoop(); this.emit();
        this.prefetch(token);
      } catch (error) {
        if (!valid()) { release(audio); return; }
        if (error.name === 'NotAllowedError') {
          this.state = 'paused'; this.notice('tap'); this.emit();
        } else await finish(true, error);
      }
    }
    ready(audio, valid) {
      return new Promise((resolve, reject) => {
        if (Number.isFinite(audio.duration)) { resolve(); return; }
        const timer = setTimeout(() => done(new Error('Metadata timeout')), 8000);
        const done = error => {
          clearTimeout(timer); audio.onloadedmetadata = null;
          if (!valid()) reject(new Error('Cancelled'));
          else error ? reject(error) : resolve();
        };
        audio.onloadedmetadata = () => done();
        audio.load();
      });
    }
    seekTo(audio, position, valid) {
      return new Promise((resolve, reject) => {
        if (Math.abs(audio.currentTime - position) < .005) { resolve(); return; }
        const timer = setTimeout(() => done(new Error('Seek timeout')), 8000);
        const done = error => {
          clearTimeout(timer); audio.onseeked = null;
          if (!valid()) reject(new Error('Cancelled'));
          else error ? reject(error) : resolve();
        };
        audio.onseeked = () => done();
        audio.currentTime = position;
      });
    }
    scheduleEnd() {
      clearTimeout(this.endTimer);
      const bounds = this.bounds();
      if (this.state !== 'playing' || !bounds || this.row.clip.end == null) return;
      const token = this.intent;
      this.endTimer = setTimeout(() => {
        if (token === this.intent && this.state === 'playing') {
          if (this.audio.currentTime >= bounds.end - .015) this.finish(false);
          else this.scheduleEnd();
        }
      }, Math.max(10, (bounds.end - this.audio.currentTime) / this.rate * 1000));
    }
    // Section or page playback proceeds across lines regardless of autoplay toggle; single lines respect autoplay.
    advances() {
      return !this.movie && !this.playlist && ((this.pageMode || !!this.sections) ? this.continuous : (this.autoplay && this.continuous));
    }
    // What follows a line's end: the line again with repeat, a movie page's next track, the next
    // result, the next line, or a stop
    async onward(failed, row) {
      if (!failed && this.repeat) { await this.start(this.sentenceLoop() ? this.loopRange(this.loopRow || this.row).first : this.movie ? this.useReel(0) : row); return; }
      if (!failed && this.movie && this.movie.index < this.movie.reels.length - 1) { await this.start(this.useReel(this.movie.index + 1)); return; }
      if (!failed && this.movie && this.playOn && await this.leaveMovie()) return;
      if (this.autoplay && this.playlist && await this.playlist.next()) return;
      if (this.advances()) await this.next();
      else {
        this.state = failed ? 'failed' : 'paused'; this.emit();
        // Reading mode's whole-book ▶ goes on into the next volume (reader_core.js rmAudioBookEnded)
        if (!failed && this.atEnd) this.atEnd(this.file?.file);
      }
    }
    // The pause between lines in files of their own, two results, or two tracks of a movie
    // page (lineGap): the line plays whole, the player waits the seconds set, then goes on as before.
    // It waits only where a line follows; ⏸ in it leaves ▶ the next line, ⏮ ⏭ and ✕ end it at once.
    async wait(row, seconds) {
      const token = this.intent;
      const cursor = this.movie ? (this.playOn ? this.afterMovie() : null) : this.cursor;
      const ahead = this.movie && this.movie.index < this.movie.reels.length - 1 ? true
        : this.playlist ? this.autoplay && this.playlist.hasNext()
        : !!cursor && (this.movie ? true : this.advances() && !this.sectionEnded) && await cursor.clone()
          .next(undefined, () => token === this.intent, this.skipChoices).then(r => !!r.row && (!!this.movie || this.within(r.row)), () => false);
      if (token !== this.intent) return true;
      if (!ahead) return false;
      this.waiting = () => this.onward(false, row);
      this.waitTimer = setTimeout(() => {
        const go = this.waiting;
        if (token !== this.intent || !go) return;
        this.waiting = null; go();
      }, Math.min(seconds, 60) * 1000);
      return true;
    }
    // The pause between lines of one track (an audiobook's chapter, a movie; lineGap): a line
    // plays to its end, or to the next one's start where that comes first; the audio stops, passes over
    // what lies between up to the next line, waits the seconds set (0 too), and plays that line from its
    // start. No line is shortened or played twice. The track's last line ends it as before. The pause
    // is in seconds of the clock, whatever the speed. After a line the server marks play_on (a squeezed
    // cue's words still sound past its end, or nothing before the next line is silent) there is no stop:
    // the audio plays on into the next line. An audiobook line the server gives a pause (the
    // book's silence after it) stops and resumes there instead, so only silence is passed over.
    nextStop(from) {
      const rows = this.movie?.rows || [];
      let best = null;
      for (let i = 0; i < rows.length - 1; i++) {
        if (best && Number(rows[i].clip.start) >= best.at) break;
        if (rows[i].play_on) continue;
        const own = Array.isArray(rows[i].pause) && Number(rows[i + 1].rowid) === Number(rows[i].rowid) + 1 ? rows[i].pause : null;
        const next = own ? Number(own[1]) : Number(rows[i + 1].clip.start);
        const at = own ? Number(own[0]) : Math.min(Number(rows[i].clip.end), next);
        if (at > from && (!best || at < best.at)) best = {at, next, until: Math.max(next, at + HOLD_LATE), row: rows[i]};
      }
      return best;
    }
    scheduleGap() {
      clearTimeout(this.gapTimer);
      const audio = this.audio;
      if (!this.lineGap || this.holding || this.state !== 'playing' || !audio || !this.movie || this.repeat && this.sentenceLoop()) return;
      const stop = this.nextStop(Math.max(audio.currentTime, this.gapFrom));
      if (!stop) return;
      const token = this.intent;
      // A timer that wakes early is set again for the same stop: a new search could start from a
      // moment already past it and leave that pause out
      const arm = () => {
        this.gapTimer = setTimeout(() => {
          if (token !== this.intent || this.audio !== audio || this.state !== 'playing' || this.holding) return;
          const time = audio.currentTime;
          if (time < stop.at) { arm(); return; }
          this.gapFrom = stop.at;
          // Read at each line's end, so a change of the setting counts from the next one; null is 既定
          const seconds = this.lineGap();
          if (time < stop.until && typeof seconds === 'number' && seconds >= 0) this.hold(seconds, stop);
          else this.scheduleGap();
        }, Math.max(0, (stop.at - audio.currentTime) / this.rate * 1000));
      };
      arm();
    }
    hold(seconds, stop) {
      const audio = this.audio, token = this.intent;
      this.holding = true; this.heldRow = stop.row; audio.pause();
      // The book's silence between the two lines is passed over while the audio waits; each line's own
      // silence at its start and end stays, not trimmed to the voice
      if (stop.next > audio.currentTime) audio.currentTime = this.gapFrom = stop.next;
      if (stop.row !== this.row) { this.movieSync(); this.emit(); }
      this.holdTimer = setTimeout(() => {
        if (token === this.intent && this.audio === audio && this.holding) this.unhold();
      }, Math.min(seconds, 60) * 1000);
    }
    unhold() {
      clearTimeout(this.holdTimer); this.holding = false;
      const audio = this.audio, token = this.intent;
      if (!audio) return;
      audio.playbackRate = this.rate;
      Promise.resolve(audio.play()).then(() => {
        if (token === this.intent && this.audio === audio) { this.scheduleEnd(); this.scheduleGap(); this.scheduleLoop(); }
      }, () => { if (token === this.intent && this.audio === audio) this.pause(); });
    }
    pause() {
      // ⏸ in the pause between two lines: ▶ goes on to the next line, not the one just heard again
      const onward = this.waiting;
      this.bump(true); this.audio?.pause(); this.state = this.row ? 'paused' : 'closed';
      this.afterWait = onward; this.emit();
    }
    async resume() {
      if (!this.row) return;
      if (this.afterWait) { const go = this.afterWait; this.afterWait = null; await go(); return; }
      const position = this.audio?.currentTime;
      const row = this.row;
      if (Number.isFinite(position) && position > (this.movie ? 0 : row.clip.start || 0) && position < (this.bounds()?.end || 0)) {
        await this.start(row, this.bump(), null, position);
      } else await this.start(this.movie ? this.movie.rows[0] : row);
    }
    toggle() { this.state === 'playing' || this.state === 'loading' ? this.pause() : this.resume(); }
    close() {
      this.bump(); this.state = 'closed'; this.row = this.file = this.cursor = this.movie = null;
      this.history = []; this.fullscreen = false; this.boundary = null; this.emit();
    }
    restart() {
      if (!this.file || !this.file.lines) return;
      const first = this.file.lines.find(r => this.allowed(r) && r.clip);
      if (!first) return;
      this.history = [];
      this.sectionEnded = false;
      this.boundary = null;
      this.cursor = new PageCursor(this.file, first.key);
      this.start(first);
    }
    navigation() { this.close(); }
    canGoNext() {
      if (this.movie) return this.movie.rows.indexOf(this.row) < this.movie.rows.length - 1 || this.movie.index < this.movie.reels.length - 1
        || (this.playOn && !!this.afterMovie());
      return this.playlist ? this.playlist.hasNext() : !!this.cursor && !this.sectionEnded;
    }
    async next(choice, skipChoices = this.skipChoices, manual = false) {
      if (this.movie) { await this.movieJump(1); return; }
      if (this.playlist) { await this.playlist.next(); return; }
      if (manual && this.cursor) {
        const ahead = await this.cursor.clone().next(choice, () => true, skipChoices);
        if (ahead.row ? !this.within(ahead.row) : !ahead.choices) return;
      }
      const prefetched = this.prefetched;
      this.prefetched = null;
      const token = this.bump(true);
      this.audio?.pause();
      if (!this.cursor) return;
      if (this.sectionEnded) { this.state = 'stopped'; this.emit(); return; }
      this.state = 'loading'; this.emit();
      if ((choice !== undefined || skipChoices) && this.boundary?.reason === 'topic') this.cursor.visited.clear();
      const result = await this.cursor.next(choice, () => token === this.intent, skipChoices);
      if (token !== this.intent) return;
      if (result.row) {
        if (!this.within(result.row)) {
          if (prefetched) URL.revokeObjectURL(prefetched.url);
          this.sectionEnded = true; this.boundary = {reason: this.only ? this.onlyEnd : 'section_end'}; this.state = 'stopped'; this.emit(); return;
        }
        if (this.row) this.history.push(this.row);
        this.boundary = null;
        await this.start(result.row, token, prefetched);
      } else {
        if (prefetched) URL.revokeObjectURL(prefetched.url);
        this.boundary = result; this.state = 'stopped'; this.emit();
      }
    }
    above() {
      const lines = this.file?.lines || [];
      for (let i = lines.findIndex(r => r.key === this.row?.key) - 1; i >= 0; i--) if (lines[i].clip) return this.within(lines[i]) ? lines[i] : null;
      return null;
    }
    canGoBack() {
      if (this.movie) return this.movie.rows.indexOf(this.row) > 0 || this.movie.index > 0;
      return this.playlist ? this.playlist.hasPrevious() : !!this.history.length || !!this.above();
    }
    async previous() {
      if (this.movie) { await this.movieJump(-1); return; }
      if (this.playlist) { await this.playlist.previous(); return; }
      const row = this.history.length ? this.history.pop() : this.above();
      if (!row) return;
      this.sectionEnded = false; this.boundary = null;
      const exclusions = this.cursor?.excluded;
      this.cursor = new PageCursor(this.file, row.key);
      if (exclusions) this.cursor.excluded = [...exclusions];
      this.cursor.visited = new Set([...this.history.map(r => r.key), row.key]);
      await this.start(row);
    }
    seek(fraction) {
      const bounds = this.bounds();
      if (!bounds || !Number.isFinite(fraction)) return;
      const at = bounds.start + Math.max(0, Math.min(1, fraction)) * bounds.duration;
      // A seek in the pause after a line plays that line from there; one after ⏸ in it, ▶ plays from there too
      if (this.waiting) { this.start(this.row, this.bump(), null, at); return; }
      this.afterWait = null;
      this.audio.currentTime = this.gapFrom = at;
      if (this.holding) this.unhold(); else this.scheduleGap();
      this.movieSync(); this.scheduleEnd(); this.scheduleLoop(); this.emit();
    }
    settings(rate, volume) {
      if (Number.isFinite(rate) && rate >= .25 && rate <= 3) this.rate = Math.round(rate * 20) / 20;
      if (Number.isFinite(volume) && volume >= 0 && volume <= 1) this.volume = volume;
      this.store.set('aobana_player_rate', String(this.rate));
      this.store.set('aobana_player_volume', String(this.volume));
      if (this.audio) { this.audio.defaultPlaybackRate = this.rate; this.audio.playbackRate = this.rate; level(this.audio, this.volume, this.file?.gain_db); }
      this.scheduleEnd(); this.scheduleGap(); this.scheduleLoop(); this.emit();
    }
    async prefetch(token) {
      if (!this.continuous || !this.cursor || this.prefetchAbort) return;
      const next = await this.cursor.clone().next(undefined, () => token === this.intent);
      if (token !== this.intent || !next.row) return;
      if (!this.allowed(next.row)) return;
      const clip = next.row.clip;
      if (!Number.isFinite(clip.bytes) || clip.bytes <= 0 || clip.bytes > PREFETCH_BYTES || clip.start != null) return;
      const request = new AbortController(); this.prefetchAbort = request;
      try {
        const response = await this.fetch(raw(clip.url), {signal: request.signal});
        const length = Number(response.headers.get('Content-Length'));
        if (!response.ok || !Number.isFinite(length) || length <= 0 || length > PREFETCH_BYTES) { request.abort(); return; }
        const reader = response.body.getReader(), chunks = []; let bytes = 0;
        while (true) {
          const part = await reader.read();
          if (token !== this.intent) { await reader.cancel(); return; }
          if (part.done) break;
          bytes += part.value.byteLength;
          if (bytes > PREFETCH_BYTES) { await reader.cancel(); request.abort(); return; }
          chunks.push(part.value);
        }
        if (bytes !== length || token !== this.intent) return;
        const url = URL.createObjectURL(new Blob(chunks, {type: 'audio/ogg'}));
        this.prefetched = {key: next.row.key, url};
      } catch (_) {
        // Prefetch failure leaves the actual play request free to retry the clip.
      }
    }
  }

  function fullscreenKey(event, composing) {
    if (event.isComposing || composing || event.keyCode === 229 || event.ctrlKey || event.altKey || event.metaKey) return null;
    if (event.target?.closest?.('input, textarea, select, [contenteditable="true"], [role="textbox"]')) return null;
    if (event.key !== 'Escape' && event.target?.closest?.('button, summary')) return null;
    return {Escape: 'escape', ' ': 'toggle', ArrowLeft: 'previous', ArrowRight: 'next'}[event.key] || null;
  }
  const api = {Player, Cursor, PageCursor, fullscreenKey, PREFETCH_BYTES, BATCH};
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else host.AobanaAudio = api;
})(typeof globalThis === 'undefined' ? this : globalThis);
