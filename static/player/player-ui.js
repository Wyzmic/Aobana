const AUDIO_ICONS = {
  previous: '<path d="M5 5v14m14-14L8 12l11 7z"/>', next: '<path d="M19 5v14M5 5l11 7-11 7z"/>',
  fullscreen: '<path d="M8 3H3v5m13-5h5v5M3 16v5h5m13-5v5h-5"/>',
  close: '<path d="m6 6 12 12M6 18 18 6"/>', more: '<circle cx="5" cy="12" r="1"/><circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/>',
  repeat: '<path d="m16 3 4 4-4 4M4 11V7h16M8 21l-4-4 4-4m12 0v4H4"/>',
  follow: '<path d="M4 6h16M4 12h9M4 18h9m4-6 3 3-3 3"/>',
  autoplay: '<path d="M21 12a9 9 0 1 1-2.6-6.4M21 3v5h-5"/><path d="m10 8.5 5 3.5-5 3.5z"/>',
  replay: '<path d="M4.05 11a8 8 0 1 1 .5 4m-.5 5v-5h5"/>'
};
// Play and pause are on every voiced card: core.js spriteIcon
function audioIcon(name) {
  return name === 'play' || name === 'pause' ? spriteIcon(name) : svgIcon(AUDIO_ICONS[name]);
}
function audioButton(row, continuous = false, sections = null, book = null) {
  // A book's line its own audiobook says plays that audiobook's lines (row.voice)
  if (row.media_type === 'epub' && row.voice?.file && row.voice.rows?.length) return `<button type="button" class="icon-btn audio-play" data-audio-media="audio" data-audio-file="${esc(encodeURIComponent(row.voice.file))}" data-audio-row="${row.voice.rows[0]}" data-audio-rows="${row.voice.rows.join(',')}" data-audio-book="" data-continuous="0" aria-label="${esc(t('player_play'))}">${audioIcon('play')}</button>`;
  if (!row.audio || row.media_type !== 'audio') return '';
  let clips;
  try { clips = typeof row.audio === 'string' ? JSON.parse(row.audio) : row.audio; } catch (_) { return ''; }
  if (!Array.isArray(clips) || !clips.length) return '';
  // An audiobook's line: `book` names what plays on from it, a list of rows or a chapter
  return `<button type="button" class="icon-btn audio-play" data-audio-media="audio" data-audio-file="${esc(encodeURIComponent(row.file))}" data-audio-row="${row.rowid}" data-audio-book="${book ? esc(Array.isArray(book) ? book.join(',') : JSON.stringify(book)) : ''}" data-continuous="0" aria-label="${esc(t('player_play'))}">${audioIcon('play')}</button>`;
}
function audioCopyButton(row, look = 'reveal-btn') {
  if (row.media_type === 'epub' || !audioButton(row)) return '';
  const label = esc(t('player_copy_audio'));
  return `<button type="button" class="${look} audio-copy" data-copy-row="${row.rowid}" data-copy-media="${row.media_type === 'audio' ? 'audio' : ''}" onclick="copyLineAudio(this, event)" aria-label="${label}" title="${label}">${copyIcon('audio')}</button>`;
}
async function copyLineAudio(button, event) {
  event?.preventDefault(); event?.stopPropagation();
  // The clip is cut by ffmpeg when the link is opened: without it the link holds no audio, so nothing is copied and the reason is said
  const tell = text => {
    button.parentElement.querySelector(':scope > .reveal-msg')?.remove();
    const msg = document.createElement('span');
    msg.className = 'reveal-msg warn'; msg.setAttribute('role', 'status');
    msg.textContent = text;
    button.after(msg);
    setTimeout(() => msg.remove(), 9000);
  };
  if (typeof MEDIA_BOOT !== 'undefined' && MEDIA_BOOT.ffmpeg === false) { tell(t('player_no_ffmpeg')); return; }
  const link = `${location.origin}/api/audiobook/clip/aobana-book-${button.dataset.copyRow}.ogg`;
  if (!await copyToClipboard(link)) return;
  copyDone(button, 'audio', 'player_copy_audio');
  // The file may have gone since the page was opened (a disk unplugged, a file moved). Asked after the copy: a
  // browser copies only at once after the press
  const { status } = await fetch(link, {method: 'HEAD'}).catch(() => ({}));
  const code = {404: 4, 502: 3}[status];
  if (!code) return;
  clearTimeout(button._copied);
  button.innerHTML = copyIcon('audio'); button.title = t('player_copy_audio');
  tell(t('player_failed_why', {why: t('player_err_' + code), code}));
}
if (typeof globalThis !== 'undefined') {
  globalThis.audioCopyButton = audioCopyButton;
  globalThis.copyLineAudio = copyLineAudio;
  globalThis.audioButton = audioButton;
}

// Seconds with 指定, null with 既定 (文の間の休止 in Settings): read at each line's end
function mediaLinePause(kind) {
  const p = typeof MEDIA_BOOT === 'undefined' ? null : (MEDIA_BOOT.line_pause || {})[kind];
  return p && p.mode === 'custom' && Number.isFinite(p.s) && p.s >= 0 ? p.s : null;
}

let pagePlayer;
document.addEventListener('DOMContentLoaded', () => {
  const bar = document.createElement('section');
  bar.className = 'audio-bar topbar'; bar.hidden = true; bar.setAttribute('aria-label', t('player_playing'));
  bar.setAttribute('data-rm-overlay-bar', '1');
  const tips = {follow: 'player_follow_tip', autoplay: 'player_autoplay_tip'};
  const button = (name, look = '') => `<button type="button" class="icon-btn${look}" data-player="${name}" aria-label="${esc(t('player_' + name))}"${tips[name] ? ` title="${esc(t(tips[name]))}"` : ''}>${audioIcon(name)}</button>`;
  bar.innerHTML = `<input class="audio-progress" type="range" min="0" max="1000" step="any" value="0" aria-label="${esc(t('player_progress'))}">
    <div class="audio-caption"><div class="main-sentence audio-current"></div><div class="audio-title"></div><div class="audio-status" role="status"></div></div>
    <div class="seg audio-transport">${button('previous')}${button('play')}${button('next')}</div>
    ${button('close', ' audio-bar-close')}<details class="audio-more page-dd"><summary class="icon-btn" aria-label="${esc(t('player_more'))}">${audioIcon('more')}</summary><div class="audio-options">
    <div class="audio-speed">
      <button type="button" class="icon-btn audio-speed-btn" data-player="speed" aria-label="${esc(t('player_speed'))}" aria-expanded="false" title="${esc(t('player_speed'))}">1×</button>
      <div class="audio-speed-panel">
        <span class="audio-speed-name">${esc(t('player_speed'))}</span><output class="audio-speed-value">1.00×</output>
        <div class="audio-speed-row">
          <button type="button" class="icon-btn" data-rate-step="-1" aria-label="${esc(t('player_slower'))}">−</button>
          <input type="range" min=".25" max="3" step=".05" value="1" data-setting="rate" aria-label="${esc(t('player_speed'))}">
          <button type="button" class="icon-btn" data-rate-step="1" aria-label="${esc(t('player_faster'))}">+</button>
        </div>
      </div>
    </div>
    <label class="audio-volume"><span>${esc(t('player_volume'))}</span><input type="range" min="0" max="1" step=".01" data-setting="volume" aria-label="${esc(t('player_volume'))}"></label>
    <button type="button" class="icon-btn audio-bar-restart" data-player="restart" aria-label="${esc(t('player_restart'))}" title="${esc(t('player_restart'))}">${audioIcon('replay')}</button>
    <button type="button" class="icon-btn audio-copy" onclick="copyLineAudio(this, event)" aria-label="${esc(t('player_copy_audio'))}" title="${esc(t('player_copy_audio'))}" disabled>${copyIcon('audio')}</button>
    ${button('follow')}${button('autoplay')}${button('repeat')}<div class="audio-window">${button('fullscreen')}${button('close')}</div></div></details>`;
  const overlay = document.createElement('section'); overlay.className = 'audio-study'; overlay.hidden = true;
  overlay.setAttribute('role', 'dialog'); overlay.setAttribute('aria-modal', 'true'); overlay.tabIndex = -1;
  overlay.setAttribute('data-rm-overlay-bar', '1');
  overlay.innerHTML = `<div class="audio-study-header">
    <div class="audio-study-title-wrap">
      <span class="audio-study-title"></span>
      <span class="audio-study-heading"></span>
    </div>
    <div class="audio-study-meta">
      <span class="audio-study-progress-text"></span>
      <button type="button" class="icon-btn audio-study-restart" data-player="restart" aria-label="${esc(t('player_restart'))}" title="${esc(t('player_restart'))}">${audioIcon('replay')}</button>
    </div>
    <div class="audio-study-progress-bar"><div class="audio-study-progress-fill"></div></div>
  </div>
  <div class="audio-study-lines">
    <div class="audio-before-2 main-sentence"></div>
    <div class="audio-before-1 audio-before main-sentence"></div>
    <div class="audio-current-group">
      <div class="audio-speaker"></div>
      <div class="audio-focus main-sentence"></div>
    </div>
    <div class="audio-after-1 audio-after main-sentence"></div>
    <div class="audio-after-2 main-sentence"></div>
    <div class="audio-choices"></div>
  </div>`;
  document.body.append(overlay, bar);
  const progress = bar.querySelector('.audio-progress');
  const status = bar.querySelector('.audio-status');
  let scope, hit, rowKey, choiceKey, menuFocus, priorFocus, priorClick = false, notice = '', programScroll = false, scrollTimer, previewChoices = [];
  // That a line was passed over stays while the next one plays, 6 seconds: its own row took it away at once
  let passedOver = 0;
  function say(key, vars) {
    const why = vars && vars.code >= 1 && vars.code <= 4 && (key === 'broken' || key === 'failed');
    notice = why ? t(`player_${key}_why`, { why: t('player_err_' + vars.code), code: vars.code }) : t('player_' + key);
    clearTimeout(passedOver); passedOver = 0;
    if (key === 'broken') passedOver = setTimeout(() => { passedOver = 0; notice = ''; player.emit(); }, 6000);
  }
  function unsay() { clearTimeout(passedOver); passedOver = 0; notice = ''; }
  // A step back or on with ← → turns 追従 back on; the step that follows paints it
  globalThis.audioFollowOn = () => { player.follow = true; };
  const setHTML = (node, html) => { if (node && node.innerHTML !== html) node.innerHTML = html; };
  let ticking = false;
  // Where the bar stands. The sound's own clock moves in steps of 21 to 26 ms, so a line drawn from it stood still
  // in one frame of four and hopped in the next: between the steps it runs on by the frames' time (`now`), drawn
  // gently to the sound's place, and no further ahead of it than a step or two
  let clock = null;
  function place(p, now) {
    const audio = p.audio, real = audio.jumpTo ?? audio.currentTime, rate = audio.playbackRate;
    if (p.state !== 'playing' || audio.paused || audio.seeking || audio.jumpTo != null) { clock = null; return real; }
    if (clock?.audio !== audio || clock.rate !== rate || Math.abs(real - clock.at) > .12 * Math.max(1, rate)) {
      clock = {audio, rate, first: real, at: real, now, moving: false}; return real;
    }
    // Drawn again within a frame: where it stands
    if (now === undefined) return clock.at;
    clock.moving ||= real !== clock.first;
    const passed = clock.now === undefined || !clock.moving ? 0 : Math.max(0, now - clock.now) / 1000;
    clock.now = now;
    const at = clock.at + passed * rate;
    clock.at = Math.max(clock.at, Math.min(at + (real - at) * Math.min(.2, passed * 3), real + .06 * Math.max(1, rate)));
    return clock.at;
  }
  function paintProgress(p, now) {
    const bounds = p.bounds();
    // From line to line the next one's length is not known for a moment: the bar stays as it is, never dimmed in between
    progress.disabled = !bounds && !['loading', 'playing', 'paused'].includes(p.state);
    // ▶ after ⏸ asks for the sound anew: until it stands at its place, the bar does
    const back = p.state === 'loading' && !p.pending && !p.skimming && p.startAt != null;
    if (back && !bounds) return;
    const at = back ? p.startAt : !bounds ? 0 : !p.skimming ? place(p, now) : p.movie ? Number(p.row.clip.start) : bounds.start;
    if (!progress.matches(':active')) progress.value = bounds ? Math.max(0, Math.min(1000, (at - bounds.start) / bounds.duration * 1000)) : 0;
    progress.style.setProperty('--audio-progress', progress.value / 10 + '%');
  }
  const speed = bar.querySelector('.audio-speed'), rateInput = speed.querySelector('[data-setting="rate"]');
  function paintRate(rate) {
    const short = +rate.toFixed(2) + '×';
    const speedBtn = speed.querySelector('.audio-speed-btn');
    // The label is drawn from data-label (hideLabels), so the button's own text reads empty.
    if (speedBtn.dataset.rate !== short) { speedBtn.dataset.rate = short; speedBtn.textContent = short; }
    speed.querySelector('.audio-speed-value').textContent = rate.toFixed(2) + '×';
    if (!rateInput.matches(':active')) rateInput.value = String(rate);
    rateInput.style.setProperty('--rate-progress', (rate - .25) / 2.75 * 100 + '%');
  }
  function closeSpeed() {
    speed.classList.remove('open');
    speed.querySelector('.audio-speed-btn').setAttribute('aria-expanded', 'false');
  }
  function tick(now) {
    if (player.state !== 'playing') { ticking = false; return; }
    const shown = player.row; player.movieSync();
    if (player.row !== shown) player.emit();
    paintProgress(player, now);
    requestAnimationFrame(tick);
  }
  const player = pagePlayer = new AobanaAudio.Player({store, change: render, notice: say,
    audio: () => { const audio = document.createElement('audio'); audio.hidden = true; audio.className = 'audio-engine'; bar.append(audio); return audio; }});
  const phone = matchMedia('(max-width: 720px)');
  // On a phone ⋯ folds the options away, but in the full-screen view they stand in the bar itself
  const resizeMenu = () => { bar.querySelector('details').open = !phone.matches || player.fullscreen; };
  phone.addEventListener('change', resizeMenu); resizeMenu();
  let footWatch;
  function dockBar() {
    const dlg = document.getElementById('reading-mode');
    const dock = !!dlg && !dlg.hidden && !player.fullscreen;
    const host = dock ? dlg : document.body;
    if (bar.parentElement !== host) host.append(bar);
    if (!dlg) return;
    const foot = document.getElementById('rm-footer');
    if (foot && !footWatch) { footWatch = new ResizeObserver(dockBar); footWatch.observe(foot); }
    dlg.style.setProperty('--rm-foot-h', (foot && !foot.hidden ? foot.offsetHeight : 0) + 'px');
    const docked = dock && !bar.hidden;
    if (dlg.classList.contains('rm-audio-docked') !== docked) {
      dlg.classList.toggle('rm-audio-docked', docked);
      // A scrolled horizontal page only grows or shrinks in height, which moves no line: it is not laid
      // out again, which put back the place from before the first ▶ scrolled to its line
      if (typeof rmIsVerticalScrollMode === 'function' && rmIsVerticalScrollMode()) { if (typeof rmUpdateProgressUI === 'function') rmUpdateProgressUI(); }
      else if (typeof rmOnResize === 'function') rmOnResize();
    }
  }
  window.rmAudioBarDock = dockBar;
  const readerDlg = document.getElementById('reading-mode');
  if (readerDlg) new MutationObserver(dockBar).observe(readerDlg, {attributes: true, attributeFilter: ['hidden']});
  // Reading mode's top-bar ▶ is lit while what it started plays, on its own page
  function markTopPlay(p = player) {
    const top = document.querySelector('#rm-extra-actions .rm-topbar-play');
    if (!top) return;
    let file = '';
    try { file = decodeURIComponent(top.dataset.audioFile || ''); } catch (e) {}
    // Lit from its press until the player closes or another ▶ takes over, through ⏸ too
    const lit = !!p.fromTop && ['loading', 'playing', 'paused'].includes(p.state) && !!file && p.file?.file === file;
    top.classList.toggle('lit', lit);
    top.setAttribute('aria-pressed', String(lit));
  }
  globalThis.audioMarkTopPlay = () => markTopPlay();
  // Back off the full-screen view (core.js BACK_LAYERS) leaves it as Esc does
  globalThis.audioLeaveFullscreen = () => { if (!player.fullscreen) return; player.fullscreen = false; player.emit(); backFromFullscreen(); };
  function render(p) {
    markTopPlay(p);
    const open = p.state !== 'closed'; bar.hidden = !open;
    document.documentElement.classList.toggle('audio-open', open);
    overlay.hidden = !p.fullscreen;
    if (document.documentElement.classList.contains('audio-fullscreen') !== p.fullscreen) {
      document.documentElement.classList.toggle('audio-fullscreen', p.fullscreen);
      resizeMenu();
    }
    dockBar();
    if (!open) { unsay(); document.querySelectorAll('.audio-playing, .audio-card-playing').forEach(el => el.classList.remove('audio-playing', 'audio-card-playing')); globalThis.rmVoiceUnmark?.(); return; }
    const playing = p.state === 'playing';
    const play = bar.querySelector('[data-player="play"]');
    const glyph = playing || p.state === 'loading' ? 'pause' : 'play';
    if (play && play.dataset.glyph !== glyph) {
      play.dataset.glyph = glyph;
      play.innerHTML = audioIcon(glyph);
      play.setAttribute('aria-label', t('player_' + glyph));
    }
    const prevBtn = bar.querySelector('[data-player="previous"]');
    // Held down to the last line, a button that went off would not hear the finger let go
    const canPrev = !p.skimming && !p.canGoBack();
    if (prevBtn && prevBtn.disabled !== canPrev) prevBtn.disabled = canPrev;
    const nextBtn = bar.querySelector('[data-player="next"]');
    const canNext = !p.skimming && !p.canGoNext();
    if (nextBtn && nextBtn.disabled !== canNext) nextBtn.disabled = canNext;
    ['follow', 'autoplay', 'repeat'].forEach(name => {
      const btn = bar.querySelector(`[data-player="${name}"]`);
      if (btn) {
        const val = Boolean(p[name]);
        btn.setAttribute('aria-pressed', String(val));
        btn.classList.toggle('active', val);
      }
    });
    paintRate(p.rate);
    const copy = bar.querySelector('.audio-copy'), copyRow = p.row?.clip ? String(p.row.rowid) : '';
    if (copy.dataset.copyRow !== copyRow) { copy.dataset.copyRow = copyRow; copy.disabled = !copyRow; }
    copy.dataset.copyMedia = p.file?.media === 'audio' ? 'audio' : '';
    const volInput = bar.querySelector('[data-setting="volume"]');
    if (volInput) {
      volInput.value = String(p.volume);
      volInput.style.setProperty('--vol-progress', (p.volume * 100) + '%');
    }
    paintProgress(p);
    if (playing && !ticking) { ticking = true; requestAnimationFrame(tick); }
    const message = p.boundary ? t('player_' + p.boundary.reason) : notice;
    status.textContent = message;
    // A line that could not be loaded: nothing of the one before it stays in the bar or marked on the page
    if (!p.row && p.state === 'failed' && rowKey !== null) {
      rowKey = choiceKey = null; previewChoices = [];
      for (const el of bar.querySelectorAll('.audio-current, .audio-title')) setHTML(el, '');
      for (const name of ['study-title', 'study-heading', 'speaker', 'study-progress-text']) overlay.querySelector('.audio-' + name).textContent = '';
      for (const name of ['focus', 'before-1', 'before-2', 'after-1', 'after-2']) setHTML(overlay.querySelector('.audio-' + name), '');
      document.querySelectorAll('.audio-playing, .audio-card-playing').forEach(el => el.classList.remove('audio-playing', 'audio-card-playing'));
      globalThis.rmVoiceUnmark?.();
    }
    if (p.row && !p.pending && rowKey !== p.row.key) {
      rowKey = p.row.key; choiceKey = null; previewChoices = [];
      if (!passedOver) notice = '';
      // One line in the bar, whatever the sentence holds: a <br> between its sentences made one
      // row each, every one cut with …
      setHTML(bar.querySelector('.audio-current'), (p.row.html || esc(p.row.text)).replace(/<br\s*\/?>/gi, ' '));
      bar.querySelector('.audio-title').textContent = p.file.title;
      overlay.querySelector('.audio-study-title').textContent = p.file.title;
      overlay.querySelector('.audio-study-heading').textContent = p.row.heading ? ` · ${p.row.heading}` : '';
      overlay.querySelector('.audio-speaker').textContent = p.row.speaker || '';
      setHTML(overlay.querySelector('.audio-focus'), p.row.html || esc(p.row.text));

      const lines = p.file?.lines || [];
      const curIdx = lines.findIndex(r => r.key === p.row.key);
      const allowed = lines.filter(r => p.allowed(r));
      const pos = allowed.findIndex(r => r.key === p.row.key);
      const totalCount = allowed.length || lines.length || 1;
      const curNum = pos >= 0 ? pos + 1 : (curIdx >= 0 ? curIdx + 1 : 1);
      overlay.querySelector('.audio-study-progress-text').textContent = `${curNum} / ${totalCount}`;
      overlay.querySelector('.audio-study-progress-fill').style.width = `${(curNum / totalCount) * 100}%`;

      const prev2 = curIdx >= 2 ? lines[curIdx - 2] : null;
      const prev1 = curIdx >= 1 ? lines[curIdx - 1] : (p.history[p.history.length - 1] || null);
      const next1 = curIdx >= 0 && curIdx + 1 < lines.length ? lines[curIdx + 1] : null;
      const next2 = curIdx >= 0 && curIdx + 2 < lines.length ? lines[curIdx + 2] : null;
      setHTML(overlay.querySelector('.audio-before-2'), (prev2 && p.allowed(prev2)) ? (prev2.html || esc(prev2.text)) : '');
      setHTML(overlay.querySelector('.audio-before-1'), (prev1 && p.allowed(prev1)) ? (prev1.html || esc(prev1.text)) : '');
      setHTML(overlay.querySelector('.audio-after-1'), (next1 && p.allowed(next1)) ? (next1.html || esc(next1.text)) : '');
      setHTML(overlay.querySelector('.audio-after-2'), (next2 && p.allowed(next2)) ? (next2.html || esc(next2.text)) : '');

      const intent = p.intent;
      p.cursor?.clone().next().then(result => {
        if (intent !== p.intent) return;
        if (result.row && p.allowed(result.row)) {
          if (!overlay.querySelector('.audio-after-1').textContent) {
            setHTML(overlay.querySelector('.audio-after-1'), result.row.html || esc(result.row.text));
          }
        }
        previewChoices = result.choices || []; player.emit();
      });
      markLine(p);
    }
    const choices = p.boundary?.choices || previewChoices;
    const key = JSON.stringify(choices);
    if (key !== choiceKey) {
      choiceKey = key;
      overlay.querySelector('.audio-choices').innerHTML = choices.map((c, i) => `<button class="btn audio-choice-btn" type="button" data-choice="${esc(c.id)}"><span class="main-sentence">${String.fromCodePoint(0x2460 + i)} ${c.html || esc(c.label || '')}</span></button>`).join('');
    }
    pageVar('--audio-bar-height', bar.getBoundingClientRect().height + 'px');
  }
  const VOICED = '#results .episode-line .audio-play[data-audio-rows]';
  const RESULTS = '.card .src .audio-play[data-audio-row]', HITS = '#custom-list .custom-hit .audio-play[data-audio-row], #media-list .custom-hit .audio-play[data-audio-row]';
  function resultList(button, selector) {
    const step = d => { const list = [...document.querySelectorAll(selector)], i = list.indexOf(button); return i < 0 ? null : list[i + d] || null; };
    const go = d => { const next = step(d); if (next) play(next, true); return !!next; };
    // ⏭ held: the mark goes from result to result, and the one it is let go on plays
    const skim = d => {
      const next = step(d), card = next?.closest('.card');
      if (!next) return false;
      button = next;
      document.querySelectorAll('.audio-playing, .audio-card-playing').forEach(el => el.classList.remove('audio-playing', 'audio-card-playing'));
      const line = card && next.closest('.src') ? card : next.closest('.custom-hit, .episode-line, .audio-context-line, [data-voice-key]') || card;
      if (!line) return true;
      line.classList.add(line === card ? 'audio-card-playing' : 'audio-playing');
      if (player.follow) { guardScroll(); audioCentreScroll(line, 'instant'); }
      return true;
    };
    return {hasNext: () => !!step(1), hasPrevious: () => !!step(-1), next: async () => go(1), previous: async () => go(-1),
      skim, land: async () => play(button, true)};
  }
  // Reading mode's top ▶ goes on from where the player is in that book, when it is anywhere in it: from
  // that point in a line, from the next line after one that ended; else from the first line on the screen
  function placeInFile(action) {
    if (!action.matches('.rm-topbar-play')) return null;
    let file = '';
    try { file = decodeURIComponent(action.dataset.audioFile || ''); } catch (e) {}
    const row = player.row, clip = row?.clip, audio = player.audio;
    if (player.state === 'closed' || player.pending || !clip || !file || player.file?.file !== file) {
      const shown = action.matches('.rm-topbar-play') && typeof rmFirstPlayableOnScreen === 'function' ? rmFirstPlayableOnScreen() : null;
      return shown ? {rowid: shown} : null;
    }
    const at = audio?.jumpTo ?? audio?.currentTime, start = Number(clip.start ?? clip.from) || 0, end = Number(clip.end ?? clip.to ?? NaN);
    const ended = player.waiting || player.holding || player.state === 'stopped' || !!audio?.ended
      || (Number.isFinite(end) && Number.isFinite(at) && at >= end - .05);
    if (ended) return {rowid: row.rowid, after: true};
    return {rowid: row.rowid, offset: Number.isFinite(at) && (player.movie || at >= start) ? at : null};
  }
  function play(action, keepFollow = false, place = null) {
    const query = new URLSearchParams({file: decodeURIComponent(action.dataset.audioFile)});
    const book = action.dataset.audioMedia === 'audio';
    rowKey = undefined; scope = action.closest('.card');
    if (!keepFollow) unsay();
    hit = action.closest('.custom-hit');
    voiced = !!action.dataset.audioRows;
    voicedLine = voiced && !action.closest('.src') ? action.closest('.episode-line, .audio-context-line, [data-voice-key]') : null;
    const selector = scope && action.closest('.src') ? RESULTS : hit && action.matches(HITS) ? HITS
      : voicedLine?.matches('.episode-line') ? VOICED : null;
    const own = !!selector || voiced;
    // A quote or a line its audiobook says in several sentences plays them through, whole, then stops
    const several = voiced && action.dataset.audioRows.includes(',');
    if (own) query.set(action.dataset.audioRows ? 'rows' : 'row', action.dataset.audioRows || action.dataset.audioRow);
    // An audiobook plays on through what its button names: those rows, that chapter, or the book
    const span = book && !own ? action.dataset.audioBook : '';
    if (span) { if (span.startsWith('{')) query.set('chapter', JSON.parse(span).chapter); else query.set('rows', span); }
    const limit = action.closest('[data-audio-only]');
    const only = own ? [action.dataset.audioRow] : limit?.dataset.audioOnly.split(',') || null;
    const fold = action.closest('summary')?.parentElement;
    if (fold?.tagName === 'DETAILS') fold.open = true;
    // The pause between an audiobook's lines: in Reading mode the reader's own setting; in Media and
    // Search the one Settings has (paths.line_pause)
    const readerPause = book && typeof rmAudioLinePause === 'function' ? rmAudioLinePause : null;
    player.lineGap = !book ? null : !action.closest('#reading-mode') ? () => mediaLinePause('audio') : readerPause;
    // Reading mode's whole-book ▶ of an audiobook goes on into the next volume
    player.playOn = !book && !!action.closest('#reading-mode');
    player.fromTop = action.classList.contains('rm-topbar-play');
    player.atEnd = book && action.dataset.audioThen === 'volume' && typeof rmAudioBookEnded === 'function' ? rmAudioBookEnded : null;
    player.open(async signal => {
      const response = await fetch('/api/audiobook/player?' + query, {signal});
      if (!response.ok) throw new Error('Player data unavailable');
      return response.json();
    }, action.dataset.audioRow, action.dataset.continuous === '1', action.dataset.audioSections ? JSON.parse(action.dataset.audioSections) : null,
    action.dataset.audioPage === '1', book ? null : only, selector ? resultList(action, selector) : null, keepFollow, action.dataset.audioMovie === '1' || (book && (!own || several)),
    'context_end', place);
  }
  // The page's scroll below is the player's own: 追従 stays on
  function guardScroll() {
    clearTimeout(scrollTimer);
    const done = () => { clearTimeout(scrollTimer); window.removeEventListener('scrollend', done); programScroll = false; };
    programScroll = true; window.addEventListener('scrollend', done);
    scrollTimer = setTimeout(done, 1500);
  }
  // ← and → and the bar's ⏮ and ⏭: a press goes one line, held down it runs on line after line after 0.5 s, 12 a second,
  // silent, and the line it is let go on plays. `by`: the key's code, or 'bar'
  const HOLD_AFTER = 500, HOLD_EVERY = 80;
  let held = null, heldClick = 0;
  const stepLine = dir => { if (dir > 0) player.next(undefined, true, true); else player.previous(); };
  function holdLines(dir, by) {
    letGo();
    if (by !== 'bar') stepLine(dir);
    const own = held = {by, ran: false};
    const run = async () => {
      if (held !== own) return;
      own.ran = true;
      await player.skim(dir);
      if (held !== own) { player.land(); return; }
      if (player.state === 'closed') { held = null; return; }
      own.timer = setTimeout(run, HOLD_EVERY);
    };
    own.timer = setTimeout(run, HOLD_AFTER);
  }
  function letGo(by) {
    if (!held || (by && held.by !== by)) return false;
    const {ran, timer} = held;
    held = null; clearTimeout(timer);
    if (ran) player.land();
    return ran;
  }
  globalThis.audioHoldLines = (dir, event) => holdLines(dir, event.code || event.key);
  window.addEventListener('keyup', event => letGo(event.code || event.key), true);
  window.addEventListener('blur', () => letGo());
  document.addEventListener('visibilitychange', () => { if (document.hidden) letGo(); });
  bar.addEventListener('pointerdown', event => {
    const button = event.target.closest('[data-player="previous"], [data-player="next"]');
    if (!button || button.disabled || event.button) return;
    heldClick = 0;
    holdLines(button.dataset.player === 'next' ? 1 : -1, 'bar');
  });
  // The click that ends a hold is no press of its own
  for (const name of ['pointerup', 'pointercancel']) window.addEventListener(name, () => { if (letGo('bar')) heldClick = performance.now(); }, true);
  bar.addEventListener('contextmenu', event => { if (event.target.closest('[data-player="previous"], [data-player="next"]')) event.preventDefault(); });
  const PRESSED_BY_SPACE = 'button, summary, a, [role="button"]';
  const opening = new WeakMap();
  let voiced = false, voicedLine = null;
  async function markLine(p) {
    const key = p.row.key;
    if (typeof landedLine !== 'undefined') landedLine = null;
    if (typeof rmJumped !== 'undefined') rmJumped = null;
    // The light a jump leaves on its line, fading still, makes room at once for the mark of the line playing
    document.querySelectorAll('.reader-target').forEach(el => el.classList.remove('reader-target'));
    if (typeof rmSearchUnmark === 'function') rmSearchUnmark();
    document.querySelectorAll('.audio-playing, .audio-card-playing').forEach(el => el.classList.remove('audio-playing', 'audio-card-playing'));
    const rowid = CSS.escape(String(p.row.rowid));
    const card = scope?.isConnected && !voicedLine ? scope : null;
    // The search card playing is marked as a whole, its text left as it is
    if (card?.classList.contains('card')) card.classList.add('audio-card-playing');
    let line;
    // In Reading mode the reader finds an audiobook's line in its chapter
    const follow = p.file?.media === 'audio' && typeof isReadingModeOpen === 'function' && isReadingModeOpen()
      && typeof rmAudioFollowRow === 'function' ? rmAudioFollowRow : null;
    if (!card && !hit?.isConnected && follow) {
      follow(p.row.rowid, p.follow && !p.fullscreen, () => {
        clearTimeout(scrollTimer);
        const done = () => { clearTimeout(scrollTimer); window.removeEventListener('scrollend', done); programScroll = false; };
        programScroll = true; window.addEventListener('scrollend', done);
        scrollTimer = setTimeout(done, 1500);
      });
      return;
    }
    // An audiobook's line in Media is found by itself: its volume's card is no search card
    const bookLine = p.file?.media === 'audio' ? document.querySelector(`.audiobook-line[data-rowid="${rowid}"]`) : null;
    if (voicedLine?.isConnected) line = voicedLine;
    else if (bookLine) line = bookLine;
    else if (card) {
      const ctx = card.querySelector('.context'), toggle = card.querySelector('[onclick^="toggleContext"]');
      const shut = !ctx?.dataset.loaded || getComputedStyle(ctx).display === 'none';
      if (shut && (voiced || toggle?.dataset.rowid === String(p.row.rowid))) line = card.querySelector('.file-title');
      else {
        if (shut && toggle && typeof toggleContext === 'function') {
          if (!opening.has(card)) opening.set(card, toggleContext(toggle, 'whole').finally(() => opening.delete(card)));
          await opening.get(card);
        }
        if (p.row?.key !== key) return;
        line = card.querySelector(`.audio-context-line[data-rowid="${rowid}"]`) || card.querySelector('.file-title');
      }
    } else if (hit?.isConnected) line = hit;
    else line = document.querySelector(`.custom-line[data-rowid="${rowid}"]`);
    if (!line) return;
    if (!line.classList.contains('file-title')) line.classList.add('audio-playing');
    if (!p.fullscreen && p.follow) {
      for (let parent = line.parentElement; parent; parent = parent.parentElement) if (parent.tagName === 'DETAILS') parent.open = true;
      // A search card playing is put in the middle, each one, as autoplay or ⏭ reaches it; its own
      // sentence centres the card.
      // Lines that follow one another (Media, Custom) go by bands (core.js audioFollowScroll):
      // a line still in the band moves nothing.
      const centre = card ? (line.classList.contains('file-title') ? card : line) : null;
      if (!centre && typeof audioFollowNeeds === 'function' && audioFollowNeeds(line, null) === null) return;
      clearTimeout(scrollTimer);
      const done = () => { clearTimeout(scrollTimer); window.removeEventListener('scrollend', done); programScroll = false; };
      programScroll = true; window.addEventListener('scrollend', done);
      scrollTimer = setTimeout(done, 1500);
      const behavior = audioScrollHow();
      if (centre && typeof audioCentreScroll === 'function') audioCentreScroll(centre, behavior);
      else if (centre) centre.scrollIntoView({block: 'center', behavior});
      else if (typeof audioFollowScroll === 'function') audioFollowScroll(line, null, behavior);
      else line.scrollIntoView({block: 'center', behavior});
    }
  }
  new ResizeObserver(() => pageVar('--audio-bar-height', bar.getBoundingClientRect().height + 'px')).observe(bar);
  document.addEventListener('click', event => {
    if (!speed.contains(event.target)) closeSpeed();
    const step = event.target.closest('[data-rate-step]');
    if (step) {
      event.preventDefault(); event.stopPropagation();
      player.settings(Math.max(.25, Math.min(3, player.rate + Number(step.dataset.rateStep) * .05)), player.volume);
      return;
    }
    const action = event.target.closest('[data-audio-row]');
    if (action) {
      event.preventDefault(); event.stopPropagation();
      // The top ▶ while lit pauses and resumes what it started, not starting it over
      if (action.matches('.rm-topbar-play.lit')) player.toggle(); else play(action, false, placeInFile(action));
      return;
    }
    const copyBtn = event.target.closest('.audio-copy[data-copy-row]');
    if (copyBtn && !copyBtn.getAttribute('onclick')) {
      copyLineAudio(copyBtn, event);
      return;
    }
    const control = event.target.closest('[data-player]');
    if (control) {
      triggerControl(control);
      return;
    }
    const choice = event.target.closest('[data-choice]');
    if (choice) player.next(choice.dataset.choice);
    const link = event.target.closest('a[href]');
    if (link && !action && !link.hash && new URL(link.href, location.href).origin === location.origin) player.navigation();
  }, true);
  // Back from the full-screen view the focus returns to the button that opened it, unless a click
  // had: then it goes nowhere, so no ring shows there and ← and → still step the audio
  function backFromFullscreen() {
    if (priorClick) overlay.blur(); else priorFocus?.focus();
  }
  function triggerControl(control) {
    if (!control || control.disabled) return;
    switch (control.dataset.player) {
      case 'speed': {
        const open = !speed.classList.contains('open');
        speed.classList.toggle('open', open); control.setAttribute('aria-expanded', String(open));
        if (open) rateInput.focus();
        break;
      }
      case 'play': player.toggle(); break;
      case 'previous': case 'next':
        if (heldClick && performance.now() - heldClick < 400) { heldClick = 0; break; }
        stepLine(control.dataset.player === 'next' ? 1 : -1); break;
      case 'follow': player.follow = !player.follow; rowKey = undefined; player.emit(); break;
      case 'repeat':
        player.repeat = !player.repeat;
        if (player.repeat && player.row && (player.state === 'paused' || player.state === 'stopped')) player.start(player.row);
        else player.emit();
        break;
      case 'autoplay': player.autoplay = !player.autoplay; store.set('aobana_player_autoplay', player.autoplay ? '1' : '0'); player.emit(); break;
      case 'fullscreen':
        player.fullscreen = !player.fullscreen;
        if (player.fullscreen) {
          priorFocus = document.activeElement; priorClick = typeof isClickFocus === 'function' && isClickFocus(priorFocus);
          overlay.hidden = false; overlay.focus();
        } else backFromFullscreen();
        player.emit(); break;
      case 'restart': player.restart(); break;
      case 'close': player.close(); priorFocus?.focus(); break;
    }
  }
  progress.addEventListener('input', () => player.seek(Number(progress.value) / 1000));
  // On the sliders themselves: a finger's change is told to them alone (reader_prefs.js slidersLetScroll)
  if (typeof slidersLetScroll === 'function') slidersLetScroll(bar.querySelector('.audio-options'));
  rateInput.addEventListener('input', () => {
    paintRate(Number(rateInput.value));
    player.settings(Number(rateInput.value), player.volume);
  });
  const volumeInput = bar.querySelector('[data-setting="volume"]');
  volumeInput.addEventListener('input', () => {
    volumeInput.style.setProperty('--vol-progress', (Number(volumeInput.value) * 100) + '%');
    player.settings(player.rate, Number(volumeInput.value));
  });
  // A finger's drag or a wheel is the reader's own scroll even while the player's scroll runs: in
  // Reading mode that one lasts its full 1.5 s, so a swipe between two sentences was not seen and a
  // tap on 追従 then turned it off
  for (const name of ['wheel', 'touchmove']) window.addEventListener(name, event => {
    if (!bar.contains(event.target) && player.follow) { player.follow = false; player.emit(); }
  }, {passive: true});
  window.addEventListener('scroll', () => {
    if (!programScroll && player.follow && player.state !== 'closed') { player.follow = false; player.emit(); }
  }, {passive: true});
  document.addEventListener('keydown', event => {
    const composing = event.isComposing || event.keyCode === 229 || (typeof isComposing !== 'undefined' && isComposing);
    if (composing) { if (player.fullscreen) event.stopImmediatePropagation(); return; }
    if (event.key === 'Escape' && speed.classList.contains('open')) {
      event.preventDefault(); event.stopImmediatePropagation();
      closeSpeed(); speed.querySelector('.audio-speed-btn').focus();
      return;
    }
    if (!player.fullscreen) {
      // ← and → step the audio a line back or on while it is open on the page, and Space plays and
      // pauses it, as in its fullscreen view, instead of scrolling; Reading mode keeps its own keys, a
      // field, a window or the player's own buttons theirs
      const space = event.key === ' ';
      // The player closed or done: the line a jump landed on, if it has a ▶
      const landed = space && !['playing', 'loading', 'paused'].includes(player.state) && typeof landedPlayButton === 'function'
        && !(event.target?.closest?.(PRESSED_BY_SPACE) && !(typeof isClickFocus === 'function' && isClickFocus(event.target)))
        ? landedPlayButton() : null;
      if (space ? !landed && !['playing', 'loading', 'paused'].includes(player.state)
        : (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') || player.state === 'closed') return;
      // A bar button that a click focused leaves Space, ← and → to the page and lets that focus go, as
      // any clicked button does; one the keyboard reached keeps them
      const clicked = typeof isClickFocus === 'function' && isClickFocus(event.target);
      if ((bar.contains(event.target) || overlay.contains(event.target)) && !clicked) return;
      if (event.ctrlKey || event.altKey || event.metaKey || event.shiftKey) return;
      if (typeof isReadingModeOpen === 'function' && isReadingModeOpen()) return;
      if (typeof topDialog === 'function' && topDialog()) return;
      if (event.target?.closest?.('input, textarea, select, [contenteditable="true"], [role="textbox"], [role="tab"], [role="slider"], [role="option"], [role="menuitem"], [role="listbox"], .sb-field')) return;
      event.preventDefault(); event.stopImmediatePropagation();
      if (typeof releaseClickFocus === 'function') releaseClickFocus();
      if (event.repeat) return;
      if (landed) landed.click();
      else if (space) player.toggle();
      else {
        player.follow = true;
        audioHoldLines(event.key === 'ArrowRight' ? 1 : -1, event);
      }
      return;
    }
    // ← and → on a button that a click focused move the audio here too, Space plays and pauses, and
    // that focus lets go
    const step = !event.ctrlKey && !event.altKey && !event.metaKey && typeof isClickFocus === 'function'
      && isClickFocus(event.target) && {ArrowLeft: 'previous', ArrowRight: 'next', ' ': 'toggle'}[event.key];
    const action = step || AobanaAudio.fullscreenKey(event, composing);
    if (!action) return;
    event.preventDefault(); event.stopImmediatePropagation();
    if (step) releaseClickFocus();
    if (event.repeat) return;
    if (action === 'escape') {
      const menu = bar.querySelector('details');
      if (phone.matches && menu.open && !player.fullscreen) { menu.open = false; menuFocus?.focus(); }
      else { player.fullscreen = false; player.emit(); backFromFullscreen(); }
    } else if (action === 'next' || action === 'previous') { player.follow = true; audioHoldLines(action === 'next' ? 1 : -1, event); }
    else player[action]();
  }, true);
  bar.querySelector('summary').addEventListener('click', () => { menuFocus = bar.querySelector('summary'); });
  window.addEventListener('pagehide', () => player.close());
});
