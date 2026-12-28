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
  // Only Chromium passes a sound through Web Audio whole: Safari drops out for a few milliseconds after a start or a
  // jump, and an iPhone stops it behind a locked screen. Elsewhere a line that needs no boost stays with its element
  const smooth = () => typeof navigator !== 'undefined' && /Google/.test(navigator.vendor || '');
  const firefox = () => typeof navigator !== 'undefined' && /Firefox\//.test(navigator.userAgent || '');
  // The larger buffer: the smallest (5 ms) can run dry on a busy phone, which crackles
  const context = () => boostContext ||= new AudioContext({latencyHint: 'playback'});
  // The sound's output takes a phone 0.1 to 0.2 s to open: at the press of ▶, while the line is asked for
  function wake() { if (typeof AudioContext !== 'undefined' && smooth()) context().resume?.(); }
  // Through Web Audio, where the volume goes down sample by sample (hush): the element's own volume moves in steps of
  // up to 21 ms, and each step clicks. A boost has a limiter so a peak never clips; without one the sound passes as it is
  function level(audio, volume, gainDb) {
    const gain = 10 ** ((Number(gainDb) || 0) / 20), boosted = gain > 1;
    if (audio.hushing || audio.rising) { if (audio.boost) audio.boost.full = volume * gain; return; }
    if (typeof AudioContext === 'undefined' || (!boosted && !audio.boost && !smooth())) { audio.volume = Math.min(1, volume * gain); return; }
    if (!audio.boost) {
      context();
      audio.boost = {source: boostContext.createMediaElementSource(audio), amp: boostContext.createGain()};
      audio.boost.source.connect(audio.boost.amp);
      audio.boost.amp.gain.value = volume * gain;
    }
    const {amp} = audio.boost;
    if (audio.boost.boosted !== boosted) {
      audio.boost.boosted = boosted; amp.disconnect();
      if (boosted) {
        const limiter = boostContext.createDynamicsCompressor();
        Object.entries({threshold: -0.1, knee: 0, ratio: 20, attack: .003, release: .1}).forEach(([k, v]) => { limiter[k].value = v; });
        amp.connect(limiter).connect(boostContext.destination); audio.boost.limiter = limiter;
      } else { audio.boost.limiter?.disconnect(); audio.boost.limiter = null; amp.connect(boostContext.destination); }
    }
    boostContext.resume?.();
    audio.volume = 1; audio.boost.full = volume * gain;
    // After a fade the level is on the sound's own timetable, and Firefox passes over a plain value then
    if (audio.boost.faded) { amp.gain.cancelScheduledValues(0); amp.gain.setValueAtTime(audio.boost.full, boostContext.currentTime); }
    else amp.gain.value = audio.boost.full;
  }

  // Where a clip begins and stops, in seconds: a span of a longer track (start, end), or a file of its
  // own without the silence at its ends (from, to); null where the file does
  const clipStart = clip => clip?.start ?? clip?.from ?? null;
  const clipEnd = clip => clip?.end ?? clip?.to ?? null;

  // Where a sound stands: a jump counts from the moment it is asked for, though its fade comes first (jump)
  const where = audio => audio.jumpTo ?? audio.currentTime;
  const HUSH_MS = 24;
  // A sound stopped in the middle of its wave gives a click: it goes down to nothing in a few milliseconds
  // first, then `done`. At once where nothing sounds
  function hush(audio, done) {
    if (audio.hushing) { audio.hushing.push(done); return; }
    if (audio.paused !== false || audio.ended || typeof document === 'undefined') { done(); return; }
    audio.hushing = [done];
    const finish = () => { const all = audio.hushing; audio.hushing = null; all.forEach(go => go()); };
    // No Web Audio here: a fade in steps clicks as the cut does
    if (!audio.boost) { finish(); return; }
    const level = audio.boost.amp.gain, now = boostContext.currentTime, end = now + HUSH_MS / 1000, last = Date.now() + 300;
    const at = level.value;
    audio.boost.faded = true;
    level.cancelScheduledValues(0); level.setValueAtTime(at, now); level.linearRampToValueAtTime(0, end);
    // Asked of the sound's own clock: on a busy phone it runs behind the page's, and the stop cut the fade off
    const stop = () => {
      if (boostContext.state === 'running' && boostContext.currentTime <= end && Date.now() < last) setTimeout(stop, 8); else finish();
    };
    setTimeout(stop, HUSH_MS * 2);
  }
  function silent(audio) {
    if (!audio.boost) return;
    audio.boost.faded = true;
    audio.boost.amp.gain.cancelScheduledValues(0); audio.boost.amp.gain.setValueAtTime(0, 0);
  }
  // ▶ in the middle of a word comes up the same way: the voice starts at its full height there, a click too
  function rise(audio) {
    audio.rising = false;
    if (!audio.boost) return;
    audio.boost.faded = true;
    const level = audio.boost.amp.gain, now = boostContext.currentTime;
    level.cancelScheduledValues(0); level.setValueAtTime(0, now); level.linearRampToValueAtTime(audio.boost.full, now + HUSH_MS / 1000);
  }
  function release(audio) {
    if (!audio) return;
    audio.onended = audio.onerror = audio.ontimeupdate = audio.onloadedmetadata = audio.onseeked = audio.onplay = audio.onpause = null;
    hush(audio, () => {
      audio.pause();
      if (audio.boost) [audio.boost.source, audio.boost.amp, audio.boost.limiter].forEach(node => node?.disconnect());
      audio.removeAttribute('src');
      audio.load();
      audio.remove?.();
    });
  }

  // Ten seconds of silence at 48 kHz: a phone plays the page's sounds together at one rate, so a silent track of
  // 8 kHz took everything over 4 kHz from the lines beside it
  let silence = null;
  function silentURL() {
    if (silence) return silence;
    const rate = 48000, length = rate * 10, view = new DataView(new ArrayBuffer(44 + length));
    const word = (at, text) => [...text].forEach((c, i) => view.setUint8(at + i, c.charCodeAt(0)));
    word(0, 'RIFF'); view.setUint32(4, 36 + length, true); word(8, 'WAVEfmt '); view.setUint32(16, 16, true);
    view.setUint16(20, 1, true); view.setUint16(22, 1, true); view.setUint32(24, rate, true); view.setUint32(28, rate, true);
    view.setUint16(32, 1, true); view.setUint16(34, 8, true); word(36, 'data'); view.setUint32(40, length, true);
    new Uint8Array(view.buffer, 44).fill(128);
    return silence = URL.createObjectURL(new Blob([view], {type: 'audio/wav'}));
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
    // Repeat plays the sentence again, in a chapter too: an audiobook's chapter or book is one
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
    // the book's sentence lit (reader_audio.js rmVoiceLoopRows), so the whole sentence on the page repeats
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
        const lead = audio.boost ? HUSH_MS / 1000 * this.rate : 0;
        this.loopTimer = setTimeout(() => {
          if (token !== this.intent || this.audio !== audio || this.state !== 'playing' || this.holding || !this.repeat) return;
          if (this.loopRow === row && where(audio) >= end - lead - .015) { this.jump(start); this.movieSync(); this.emit(); }
          arm();
        }, Math.max(10, (end - lead - where(audio)) / this.rate * 1000));
      };
      arm();
    }
    preference(key, fallback, low, high) {
      const saved = this.store.get(key);
      const value = saved === null ? fallback : Number(saved);
      return Number.isFinite(value) && value >= low && value <= high ? value : fallback;
    }
    emit() { this.carry(); this.rest(); this.session(); this.change(this); }
    // The boost's output stays open as long as its context runs, playing nothing: a second after the sound
    // stops it rests, so a phone's sound can sleep
    rest() {
      clearTimeout(this.restTimer);
      if (!boostContext) return;
      if (['playing', 'loading'].includes(this.state)) { if (boostContext.state === 'suspended') boostContext.resume(); return; }
      this.restTimer = setTimeout(() => { if (boostContext.state === 'running') boostContext.suspend(); }, 1000);
    }
    // A browser shows the system's media controls only for a sound over 5 seconds, so lines in short files of
    // their own had none, and a phone may stop the page behind another app: a silent track plays along with them
    carry() {
      if (typeof document === 'undefined' || typeof navigator === 'undefined' || !navigator.mediaSession) return;
      const clip = this.row?.clip, want = !!clip && (!!this.playlist || clip.start == null && !this.movie) && ['playing', 'loading'].includes(this.state);
      if (want === !!this.carrying) return;
      this.carrying = want;
      if (!want) { this.carrier.pause(); return; }
      if (!this.carrier) {
        this.carrier = new Audio(silentURL()); this.carrier.loop = true;
        // Stopped from outside (a call, the headset taken off): the line stops too, in the pause between two lines as well
        this.carrier.onpause = () => { if (this.carrying && this.carrier.paused) this.pause(); };
      }
      // Refused by the browser: asked again at the next ▶, not at every update
      Promise.resolve(this.carrier.play()).catch(() => {});
    }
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
          if (!bounds || !Number.isFinite(details?.seekTime)) return;
          this.placeFirst = true;
          try { this.seek(details.seekTime / bounds.duration); } finally { this.placeFirst = false; }
        });
        act('seekbackward', null); act('seekforward', null);
      }
      const on = !!this.row && !!this.file && this.state !== 'closed';
      const back = on && this.canGoBack(), ahead = on && this.canGoNext();
      if (back !== this.sessionBack) { this.sessionBack = back; act('previoustrack', back ? () => this.previous() : null); }
      if (ahead !== this.sessionAhead) { this.sessionAhead = ahead; act('nexttrack', ahead ? () => this.next(undefined, true, true) : null); }
      // A tap on the system's bar tells the new place before the new line's title: on Android, Chrome and Edge pass on
      // one change every half second, and the title went out with the old place, so the bar jumped back and forth
      if (this.placeFirst && smooth()) this.sessionPlace(ms, on);
      const key = on ? `${this.file.file || this.file.title}\n${this.row.key}` : '';
      if (key !== this.sessionKey) {
        this.sessionKey = key;
        // The chapter after the work on the second line: Firefox for Android shows no album
        const work = on ? this.file.title || '' : '', chapter = on ? this.row.heading || '' : '';
        try {
          ms.metadata = on && typeof MediaMetadata === 'function'
            ? new MediaMetadata({title: this.row.text || '', artist: chapter && !work.includes(chapter) ? `${work} · ${chapter}` : work}) : null;
        } catch (_) { ms.metadata = null; }
        // Firefox forgets the place at a new title: its bar went to 0:00 at every line of a chapter
        if (firefox()) this.sessionPosition = undefined;
      }
      ms.playbackState = !on ? 'none' : this.state === 'playing' || this.state === 'loading' ? 'playing' : 'paused';
      this.sessionPlace(ms, on);
    }
    sessionPlace(ms, on) {
      if (typeof ms.setPositionState !== 'function') return;
      const bounds = on && this.audio ? this.bounds() : null;
      // The system moves its bar on by itself from the last position, so it is told again only when that
      // guess goes wrong (a seek, ▶ or ⏸, the speed, another span): a position sent on every time update
      // reset the bar under a drag in the Mac's Now Playing, which then jumped back
      const now = Date.now(), last = this.sessionPosition;
      const position = bounds ? Math.max(0, Math.min(bounds.duration, where(this.audio) - bounds.start)) : null;
      const moving = !!bounds && this.state === 'playing' && !this.audio.paused;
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
      this.intent++; this.skimming = false;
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
      const time = where(this.audio), loop = this.repeat && this.sentenceLoop() ? this.loopRow : null;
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
      this.jump(Number(row.clip.start)); this.loopRow = row;
      // A step during the pause between sentences plays the sentence stepped to at once. Repeat
      // repeats the sentence stepped to: its end is timed now, not the one stepped from
      if (this.holding) this.unhold(); else this.scheduleGap();
      this.movieSync(); this.scheduleEnd(); this.scheduleLoop(); this.emit();
    }
    // `place`: where in the file to begin instead of `rowid`'s start, {rowid, offset} mid-line or
    // {rowid, after: true} once that line has ended, so play goes on from where the player was
    async open(loader, rowid, continuous, sections = null, pageMode = false, only = null, playlist = null, keepFollow = false, movie = false, onlyEnd = 'context_end', place = null) {
      const token = this.bump();
      this.asked = [...arguments];
      this.playlist = playlist;
      this.pending = true; this.state = 'loading'; this.boundary = null; wake(); this.emit();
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
        // The line is known and its sound is not there (a disk unplugged, a file moved): said as for a file the browser cannot play
        if (!row?.clip) { await this.lost('failed', 4); return; }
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
        await this.lost('load_failed');
      }
    }
    // Nothing to play for the line asked for. The line before it leaves the bar, so its ▶ does not play that one,
    // and autoplay goes on to the next result: past 19 lines in a row whose sound is not there, and past one that
    // was not answered, so with Aobana or the disk gone it does not run through the whole list
    async lost(key, code) {
      this.file = this.row = this.cursor = this.movie = this.only = this.sections = null;
      this.history = []; this.pending = false; this.state = 'failed';
      this.missed = (this.missed || 0) + (code ? 1 : 10);
      const on = this.autoplay && this.missed < 20 && !!this.playlist?.hasNext();
      if (!on) this.missed = 0;
      this.notice(on ? 'broken' : key, {code}); this.emit();
      if (on) await this.playlist.next();
    }
    // The level this line plays at: its clip's own, or its track's while the track plays whole; else the file's
    gain() {
      const clip = this.row?.clip, own = this.movie ? clip?.track_gain_db : clip?.gain_db;
      return own ?? this.file?.gain_db;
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
      let start = Number(clipStart(this.row?.clip) ?? NaN);
      let end = Number(clipEnd(this.row?.clip) ?? NaN);
      start = Math.max(0, Number.isFinite(start) ? start : 0);
      end = Number.isFinite(end) ? Math.min(duration, end) : duration;
      return Number.isFinite(end) && end > start ? {start, end, duration: end - start} : null;
    }
    async start(row, token = this.bump(), prefetched = null, offset = null) {
      if (token !== this.intent) { if (prefetched) URL.revokeObjectURL(prefetched.url); return; }
      release(this.audio);
      if (this.activeURL) URL.revokeObjectURL(this.activeURL);
      this.activeURL = prefetched?.key === row.key ? prefetched.url : null;
      if (prefetched && !this.activeURL) URL.revokeObjectURL(prefetched.url);
      const audio = this.makeAudio(); this.audio = audio;
      // A sentence played from its start has no pause before it; a resumed one keeps the pause it had
      if (offset == null) this.gapFrom = Number(row.clip.start);
      // Asked for before the bar is drawn: the first drawing on a long page takes a phone 0.14 s
      audio.preload = 'metadata'; audio.src = this.activeURL || raw(row.clip.url);
      this.loopRow = row; this.row = row; this.pending = false; this.startAt = offset; this.state = 'loading'; this.boundary = null; this.emit();
      audio.defaultPlaybackRate = this.rate; audio.playbackRate = this.rate; level(audio, this.volume, this.gain());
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
        finished = true; clearTimeout(this.endTimer); hush(audio, () => audio.pause());
        const code = failed ? why(error) : 0;
        // With no pause set the line ends at once, in the same turn, as before
        const seconds = !failed && !this.repeat && this.lineGap ? this.lineGap() : null;
        if (typeof seconds === 'number' && seconds >= 0 && await this.wait(row, seconds)) return;
        await this.onward(failed, row, code);
      };
      this.finish = finish;
      audio.onerror = () => finish(true);
      audio.onended = () => { if (audio.jumpTo == null) finish(false); };
      // A pause or play from outside the page (a headset, a call, the system's controls) is the bar's own
      // The pause between sentences is the player's own: it stops the audio and stays 'playing'
      audio.onpause = () => { if (valid() && !finished && !audio.ended && this.state === 'playing' && !this.holding && audio.paused) this.pause(); };
      audio.onplay = () => {
        if (this.audio !== audio) { audio.pause(); return; }
        // A play the element has undone by now is no play from outside: ⏸ as a line starts pauses the
        // element before the play event its own start queued
        if (audio.paused || audio.hushing) return;
        if (this.holding) { this.unhold(); return; }
        if (this.state !== 'playing' && this.state !== 'loading') { audio.pause(); this.resume(); }
      };
      audio.ontimeupdate = () => {
        if (!valid()) return;
        const bounds = this.bounds();
        if (bounds && where(audio) >= bounds.end) finish(false);
        else { this.movieSync(); this.emit(); }
      };
      try {
        if (clipStart(row.clip) != null || offset != null) {
          await this.ready(audio, valid);
          if (!valid()) return;
          const bounds = this.bounds();
          if (!bounds) throw new Error('Invalid clip bounds');
          const asked = offset != null ? Math.max(bounds.start, Math.min(offset, bounds.end - .02))
            : this.movie && this.file?.media === 'audio' ? Number(row.clip.start) : bounds.start;
          await this.seekTo(audio, asked, valid);
          if (!valid()) return;
          // A file that is only half there: the browser says the seek is done and stands somewhere else
          if (asked - audio.currentTime > 1) throw new Error('The audio ends before this line');
        }
        if (!valid()) return;
        audio.playbackRate = this.rate;
        const inside = offset != null && offset > (this.bounds()?.start || 0);
        // The full level set a moment ago goes too: one sample of it came through before the 0
        if (inside) silent(audio);
        await audio.play();
        if (!valid()) { release(audio); return; }
        if (inside) this.comeUp(audio);
        this.state = 'playing'; this.missed = 0; this.scheduleEnd(); this.scheduleGap(); this.scheduleLoop(); this.emit();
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
        // Loading already (start); an iPhone waits for the word
        if (!smooth() || audio.networkState !== 2) audio.load();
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
      if (this.state !== 'playing' || !bounds || clipEnd(this.row.clip) == null) return;
      // The fade ends with the line, not in the first sound of the next one
      const token = this.intent, lead = this.audio.boost ? HUSH_MS / 1000 * this.rate : 0;
      this.endTimer = setTimeout(() => {
        if (token === this.intent && this.state === 'playing') {
          if (where(this.audio) >= bounds.end - lead - .015) this.finish(false);
          else this.scheduleEnd();
        }
      }, Math.max(10, (bounds.end - lead - where(this.audio)) / this.rate * 1000));
    }
    // Section or page playback proceeds across lines regardless of autoplay toggle; single lines respect autoplay.
    advances() {
      return !this.movie && !this.playlist && ((this.pageMode || !!this.sections) ? this.continuous : (this.autoplay && this.continuous));
    }
    // What follows a line's end: the line again with repeat, a movie page's next track, the next
    // result, the next line, or a stop
    async onward(failed, row, code = 0) {
      // One message for a sound that cannot play: that it was passed over, or that it stops here
      if (failed) this.notice((this.autoplay && this.playlist ? this.playlist.hasNext() : this.advances()) ? 'broken' : 'failed', {code});
      if (!failed && this.repeat) { await this.start(this.sentenceLoop() ? this.loopRange(this.loopRow || this.row).first : this.movie ? this.useReel(0) : row); return; }
      if (!failed && this.movie && this.movie.index < this.movie.reels.length - 1) { await this.start(this.useReel(this.movie.index + 1)); return; }
      if (!failed && this.movie && this.playOn && await this.leaveMovie()) return;
      if (this.autoplay && this.playlist && await this.playlist.next()) return;
      if (this.advances()) await this.next();
      else {
        this.state = failed ? 'failed' : 'paused'; this.emit();
        // Reading mode's whole-book ▶ goes on into the next volume (reader_audio.js rmAudioBookEnded)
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
        // The pause leads to the row the server names (pause_to), the next one with audio: a row kept
        // as text alone between them is not in rows. A cut list (a card's lines) may skip it: no pause.
        const to = rows[i].pause_to ?? Number(rows[i].rowid) + 1;
        const own = Array.isArray(rows[i].pause) && Number(rows[i + 1].rowid) === Number(to) ? rows[i].pause : null;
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
      const stop = this.nextStop(Math.max(where(audio), this.gapFrom));
      if (!stop) return;
      const token = this.intent;
      // A timer that wakes early is set again for the same stop: a new search could start from a
      // moment already past it and leave that pause out
      const arm = () => {
        this.gapTimer = setTimeout(() => {
          if (token !== this.intent || this.audio !== audio || this.state !== 'playing' || this.holding) return;
          const time = where(audio);
          if (time < stop.at) { arm(); return; }
          this.gapFrom = stop.at;
          // Read at each line's end, so a change of the setting counts from the next one; null is 既定
          const seconds = this.lineGap();
          if (time < stop.until && typeof seconds === 'number' && seconds >= 0) this.hold(seconds, stop);
          else this.scheduleGap();
        }, Math.max(0, (stop.at - where(audio)) / this.rate * 1000));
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
      this.bump(true);
      const audio = this.audio;
      if (audio) {
        audio.heldAt = where(audio);
        hush(audio, () => { audio.pause(); const at = this.place(audio); if (this.audio === audio && at !== audio.currentTime) audio.currentTime = at; });
      }
      this.state = this.row ? 'paused' : 'closed';
      this.afterWait = onward; this.emit();
    }
    // Where ⏸ was pressed: the sound runs on a moment while it fades. A jump made since then stands
    place(audio) {
      const ran = audio ? where(audio) - audio.heldAt : NaN;
      return ran > 0 && ran < .15 * this.rate ? audio.heldAt : audio ? where(audio) : undefined;
    }
    async resume() {
      // ▶ after a line that could not be loaded asks for it again
      if (!this.row) { if (this.state === 'failed' && this.asked) await this.open(...this.asked); return; }
      if (this.afterWait) { const go = this.afterWait; this.afterWait = null; await go(); return; }
      const position = this.place(this.audio);
      const row = this.row;
      if (Number.isFinite(position) && position > (this.movie ? 0 : clipStart(row.clip) || 0) && position < (this.bounds()?.end || 0)) {
        await this.start(row, this.bump(), null, position);
      } else {
        // An audiobook's chapter starts again only after its end; a failed load or a ⏸ before the seek plays the line pressed
        const ended = Number.isFinite(position) && position >= (this.bounds()?.end ?? Infinity);
        await this.start(this.movie && (!this.sentenceLoop() || ended) ? this.movie.rows[0] : row);
      }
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
      // The clip taken from the prefetch is freed on every way out that does not play it
      const drop = () => { if (prefetched) URL.revokeObjectURL(prefetched.url); };
      const token = this.bump(true), playing = this.audio;
      if (playing) hush(playing, () => playing.pause());
      if (!this.cursor) { drop(); return; }
      if (this.sectionEnded) { drop(); this.state = 'stopped'; this.emit(); return; }
      this.state = 'loading'; this.emit();
      if ((choice !== undefined || skipChoices) && this.boundary?.reason === 'topic') this.cursor.visited.clear();
      const result = await this.cursor.next(choice, () => token === this.intent, skipChoices);
      if (token !== this.intent) { drop(); return; }
      if (result.row) {
        if (!this.within(result.row)) {
          drop();
          this.sectionEnded = true; this.boundary = {reason: this.only ? this.onlyEnd : 'section_end'}; this.state = 'stopped'; this.emit(); return;
        }
        if (this.row) this.history.push(this.row);
        this.boundary = null;
        await this.start(result.row, token, prefetched);
      } else {
        drop();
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
      this.stepBack(row);
      await this.start(row);
    }
    stepBack(row) {
      this.sectionEnded = false; this.boundary = null;
      const exclusions = this.cursor?.excluded;
      this.cursor = new PageCursor(this.file, row.key);
      if (exclusions) this.cursor.excluded = [...exclusions];
      this.cursor.visited = new Set([...this.history.map(r => r.key), row.key]);
    }
    // ⏭ or ⏮ held down: the mark runs from line to line with no sound (skim), and the line it is let go on plays (land).
    // false at the end of what it may play, null while the line before is still being asked for
    async skim(step) {
      if (this.state === 'closed') return false;
      if (this.playlist) {
        if (!this.playlist.skim(step)) return false;
        this.quiet(); this.emit(); return true;
      }
      if (this.pending || !this.row || !this.file) return null;
      if (this.movie) {
        let rows = this.movie.rows, row = rows[rows.indexOf(this.row) + step];
        if (!row) {
          if (!this.movie.reels[this.movie.index + step]) return false;
          this.useReel(this.movie.index + step); rows = this.movie.rows; row = step > 0 ? rows[0] : rows[rows.length - 1];
        }
        this.quiet();
        this.history = rows.slice(0, rows.indexOf(row)); this.row = this.loopRow = row;
      } else if (step > 0) {
        if (!this.cursor || this.sectionEnded) return false;
        const from = this.row, cursor = this.cursor.clone();
        if (this.boundary?.reason === 'topic') cursor.visited.clear();
        const {row} = await cursor.next(undefined, () => true, true);
        if (this.row !== from) return null;
        if (!row || !this.within(row)) return false;
        this.quiet();
        this.history.push(from); this.cursor = cursor; this.row = row; this.boundary = null;
      } else {
        const row = this.history.length ? this.history.pop() : this.above();
        if (!row) return false;
        this.quiet(); this.stepBack(row); this.row = row;
      }
      this.emit(); return true;
    }
    quiet() {
      if (this.skimming) return;
      const audio = this.audio;
      this.bump(true); this.skimming = true; this.state = 'loading';
      if (audio) hush(audio, () => audio.pause());
    }
    async land() {
      if (!this.skimming) return;
      this.skimming = false;
      if (this.playlist) { await this.playlist.land(); return; }
      if (this.row) await this.start(this.row, this.bump(), null, this.movie ? Number(this.row.clip.start) : null);
    }
    // A jump inside the sound that plays: down to nothing, there, and up again. Cut off in the middle of its wave it
    // clicks, and once more where the voice starts at its full height. Dragged along the line, only the last place counts
    jump(at) {
      const audio = this.audio;
      this.gapFrom = at;
      if (audio.jumpTo != null) { audio.jumpTo = at; return; }
      if (audio.paused !== false || !smooth()) { audio.currentTime = at; return; }
      audio.jumpTo = at;
      hush(audio, () => {
        const to = audio.jumpTo, over = audio.ended;
        audio.jumpTo = null;
        if (this.audio !== audio) return;
        audio.rising = !!audio.boost;
        audio.onseeked = () => { audio.onseeked = null; this.comeUp(audio); };
        audio.currentTime = to;
        if (over && this.state === 'playing') Promise.resolve(audio.play()).catch(() => {});
      });
    }
    // Up only once the sound runs: a far jump in a long file loads for up to a second, and a rise begun before was over by then
    comeUp(audio) {
      if (!audio.boost) return;
      const from = audio.currentTime;
      if (!audio.hushing) { silent(audio); audio.rising = true; }
      const look = () => {
        if (this.audio !== audio || audio.hushing) { audio.rising = false; return; }
        if (audio.paused || audio.currentTime !== from) rise(audio); else setTimeout(look, 8);
      };
      look();
    }
    seek(fraction) {
      const bounds = this.bounds();
      if (!bounds || !Number.isFinite(fraction)) return;
      const at = bounds.start + Math.max(0, Math.min(1, fraction)) * bounds.duration;
      // A seek in the pause after a line plays that line from there; one after ⏸ in it, ▶ plays from there too
      if (this.waiting) { this.start(this.row, this.bump(), null, at); return; }
      this.afterWait = null;
      this.jump(at);
      if (this.holding) { this.unhold(); this.comeUp(this.audio); } else this.scheduleGap();
      this.movieSync(); this.scheduleEnd(); this.scheduleLoop(); this.emit();
    }
    settings(rate, volume) {
      const before = this.rate;
      if (Number.isFinite(rate) && rate >= .25 && rate <= 3) this.rate = Math.round(rate * 20) / 20;
      if (Number.isFinite(volume) && volume >= 0 && volume <= 1) this.volume = volume;
      this.store.set('aobana_player_rate', String(this.rate));
      this.store.set('aobana_player_volume', String(this.volume));
      if (this.audio) { this.audio.defaultPlaybackRate = this.rate; this.audio.playbackRate = this.rate; level(this.audio, this.volume, this.gain()); }
      // Safari stands still when the speed of a boosted line inside a long file changes: a seek to where it is wakes it
      const audio = this.audio;
      if (this.rate !== before && audio?.boost && !smooth() && !audio.paused) {
        const wake = () => { if (this.audio === audio && !audio.paused) audio.currentTime = audio.currentTime; };
        if (audio.seeking) audio.addEventListener('seeked', wake, {once: true}); else wake();
      }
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
