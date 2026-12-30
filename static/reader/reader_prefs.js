    const RM_ENABLED_MEDIA = new Set(MEDIA_READABLE);
    // A part laid out from HTML sections: a book read from its file, a Custom .txt or .md, read from
    // its file or, when the file is missing, from the index, and an audiobook's chapter (rmPrepareAudioPart)
    function rmHtmlPart(part) {
      if (!part) return false;
      if (part.media === 'audio') return typeof part.html === 'string';
      if (customShaped(part.media)) return typeof part.html === 'string' && (part.source === 'file' || part.source === 'db');
      return part.media === 'epub' && part.source === 'file';
    }
    const RM_PREFS_KEY = 'aobana_reader_prefs';
    const RM_DEFAULT_PREFS = {
      theme: 'app',
      font_size: 20,
      font_weight: 400,
      line_height: 1.85,
      para_space: 0.35,
      font_family: '',
      width_pct: 75,
      height_pct: 85,
      scroll_width_pct: 75,
      scroll_height_pct: 85,
      pad_x_px: 32,
      pad_y_px: 12,
      image_scale: 100,
      page_image: 'default',
      page_image_scale: 100,
      image_unit: 'own',
      furigana: 'on',
      writing_mode: 'auto',
      layout: 'paginated',
      sub_timestamps: true,
      manga_boxes: 'hover',
      manga_layout: 'single',
      edge_click_nav: true,
      scroll_turn_page: true,
      edge_click_width: 25,
      show_progress: true,
      auto_hide_bar: false,
      hide_bar_scroll: false,
      fallback_notice: true,
    };

    // Subtitles, books and manga keep their own display settings. Optional sub-profiles register here.
    const RM_EXTRA_PROFILES = {};
    const rmPrefsCache = {};
    function rmRegisterProfile(key, opts = {}) {
      RM_EXTRA_PROFILES[key] = opts;
    }
    // The pause between an audiobook's sentences while its chapter plays on (player.js lineGap): 既定
    // plays the book's own silence between them; 指定 makes that pause 0 to 10 s, whatever the book has
    // 指定 starts at 0.5 s, for the reader and Settings alike
    const RM_LINE_PAUSE = { min: 0, max: 10, step: 0.1, start: 0.5 };
    function rmLinePauseSeconds(p) {
      const v = Number(p && p.line_pause_s);
      return Number.isFinite(v) && v >= RM_LINE_PAUSE.min && v <= RM_LINE_PAUSE.max ? v : RM_LINE_PAUSE.start;
    }
    // Seconds with 指定, null with 既定 (the player then never stops between lines), for a profile
    // with the setting: an audiobook's, or a registered profile's
    function rmLinePauseOf(key) {
      const p = rmGetPrefs(key);
      return p.line_pause === 'custom' ? rmLinePauseSeconds(p) : null;
    }
    function rmAudioLinePause() {
      return rmLinePauseOf('audio');
    }
    function rmLinePauseText(v) {
      return t('rm_line_pause_s', { n: Number(v).toFixed(1) });
    }
    // The time before each line: a subtitle's unless turned off, an audiobook sentence's only when
    // turned on (its own key, so the subtitles' saved choice is not read for it)
    function rmTimesShown(p) {
      return rmPrefsMedia() === 'audio' ? !!(p && p.audio_times) : !!(p && p.sub_timestamps);
    }
    function rmAudioTimesHtml(p) {
      return `<div class="rm-set-row-inline">
            <span class="rm-set-label">${esc(t('rm_audio_times'))}</span>
            <div class="seg seg-fit">
              <button type="button" class="seg-btn ${!p.audio_times ? 'active' : ''}" onclick="rmUpdatePrefs({audio_times:false})">${esc(t('lib_cache_off'))}</button>
              <button type="button" class="seg-btn ${p.audio_times ? 'active' : ''}" onclick="rmUpdatePrefs({audio_times:true})">${esc(t('lib_cache_on'))}</button>
            </div>
          </div>`;
    }
    // One row for Reading mode's panel and Settings: 既定 / 指定, and with 指定 its slider under them.
    // `lock` (audiobook.pause_lock): 指定 greyed, 既定 shown, and under them what 指定 is and why it
    // cannot be chosen; the choice saved stays
    function rmLinePauseHtml(p, setJs, rangeEvents, label = 'rm_line_pause', lock = null) {
      const custom = p.line_pause === 'custom' && !lock;
      const s = rmLinePauseSeconds(p);
      const btns = [['default', 'rm_line_pause_default'], ['custom', 'rm_line_pause_custom']].map(([v, key]) =>
        `<button type="button" class="seg-btn ${(custom ? 'custom' : 'default') === v ? 'active' : ''}" onclick="${setJs(v)}"${lock && v === 'custom' ? ' disabled' : ''}>${esc(t(key))}</button>`).join('');
      const range = custom ? `<div class="rm-range-row">
              <input type="range" min="${RM_LINE_PAUSE.min}" max="${RM_LINE_PAUSE.max}" step="${RM_LINE_PAUSE.step}" value="${s}" aria-label="${esc(t(label))}" ${rangeEvents}>
              <span class="rm-range-val">${esc(rmLinePauseText(s))}</span>
            </div>` : '';
      return `<div class="rm-set-row rm-line-pause">
            <span class="rm-set-label">${esc(t(label))}</span>
            <div class="seg seg-fit">${btns}</div>${range}${lock ? `<div class="seg-why">${esc(t('line_pause_what'))} ${t('line_pause_locked_' + lock)}</div>` : ''}
          </div>`;
    }
    // The size of a book's images in page view: 既定 draws each as the book sets it, never past the
    // page; 指定 sizes each by its slider, as 画像の大きさ does in scroll view (rmImageLimits)
    const RM_IMAGE_SCALE = { min: 25, max: 200, step: 5, start: 100 };
    function rmImageScale(p, key = 'image_scale') {
      const v = Number(p && p[key]);
      return Number.isFinite(v) && v >= RM_IMAGE_SCALE.min && v <= RM_IMAGE_SCALE.max ? Math.round(v) : RM_IMAGE_SCALE.start;
    }
    // What 画像の大きさ lets a picture have, in books and manga: 100% is its own size. Up to 100% it is
    // the largest share of the room, and nothing goes over its own size; past 100% a picture may grow
    // to that much of its own size, within the whole room
    function rmImageLimits(pct) {
      return { share: Math.min(1, pct / 100), grow: Math.max(1, pct / 100) };
    }
    // One row for Reading mode's panel and Settings: 既定 / 指定, and with 指定 its slider under them
    function rmPageImageHtml(p, setJs, rangeEvents, label = 'rm_image_scale') {
      const custom = p.page_image === 'custom';
      const s = rmImageScale(p, 'page_image_scale');
      const btns = [['default', 'rm_image_default'], ['custom', 'rm_image_custom']].map(([v, key]) =>
        `<button type="button" class="seg-btn ${(custom ? 'custom' : 'default') === v ? 'active' : ''}" onclick="${setJs(v)}">${esc(t(key))}</button>`).join('');
      const range = custom ? `<div class="rm-range-row">
              <input type="range" min="${RM_IMAGE_SCALE.min}" max="${RM_IMAGE_SCALE.max}" step="${RM_IMAGE_SCALE.step}" value="${s}" aria-label="${esc(t(label))}" ${rangeEvents}>
              <span class="rm-range-val">${s}%</span>
            </div>` : '';
      return `<div class="rm-set-row rm-page-image">
            <span class="rm-set-label">${esc(t(label))}</span>
            <div class="seg seg-fit">${btns}</div>${range}
          </div>`;
    }
    // Why an audiobook's 指定 cannot be chosen anywhere, for Settings: no book's silence is found and
    // the Library's switch is off, or no ffmpeg can find it (one found keeps 指定 until the next
    // Index library removes it)
    function rmLinePauseLockAll(scan) {
      if (!scan || scan.found) return null;
      return !scan.on ? 'off' : scan.ffmpeg === false ? 'ffmpeg' : null;
    }
    // An audiobook's chapter, its player under it: scrolled and horizontal at first, vertical text and
    // page view as a subtitle's; 文の間 spaces its sentences
    rmRegisterProfile('audio', {
      defaultLayout: 'continuous',
      defaults: { line_pause: 'default', line_pause_s: RM_LINE_PAUSE.start, audio_times: false },
      linePauseLabel: 'rm_line_pause',
      paraSpaceLabel: 'rm_para_space_audio',
      settingsHtml: p => rmAudioTimesHtml(p) + rmLinePauseHtml(p, v => `rmUpdatePrefs({line_pause:'${v}'})`,
        `oninput="rmLiveRangePref('line_pause_s', Number(this.value), this.nextElementSibling, rmLinePauseText(this.value))" onchange="rmUpdatePrefs({line_pause_s:Number(this.value)}, {rebuildSettings:false, endDrag:true})"`,
        'rm_line_pause', rmState.part?.media === 'audio' ? rmState.part.pause_lock || null : null),
    });
    function rmIsValidPrefsKey(m) {
      return RM_ENABLED_MEDIA.has(m) || Object.prototype.hasOwnProperty.call(RM_EXTRA_PROFILES, m);
    }
    function rmPrefsMedia(media) {
      if (media && rmIsValidPrefsKey(media)) return media;
      if (rmState.prefsKey && rmIsValidPrefsKey(rmState.prefsKey)) return rmState.prefsKey;
      return RM_ENABLED_MEDIA.has(rmState.media) ? rmState.media : 'epub';
    }
    // Subtitles scroll by default; optional sub-profiles may set their own defaults.
    function rmDefaultPrefs(m) {
      const extra = RM_EXTRA_PROFILES[m];
      const base = m === 'subs' || (extra && extra.defaultLayout === 'continuous')
        ? { ...RM_DEFAULT_PREFS, layout: 'continuous' }
        : { ...RM_DEFAULT_PREFS };
      // The gap 段落の間 sets: a book's sentences 0.35lh, Custom's blank line the half line it had,
      // subtitle lines and manga text cards 0.2lh; a registered profile may set its own
      if (RM_PARA_SPACE_DEFAULT[m] !== undefined) base.para_space = RM_PARA_SPACE_DEFAULT[m];
      return extra && extra.defaults ? { ...base, ...extra.defaults } : base;
    }
    function rmSetPrefsCache(media, prefs) {
      const m = rmPrefsMedia(media);
      rmPrefsCache[m] = { ...rmDefaultPrefs(m), ...prefs };
      store.set(`${RM_PREFS_KEY}_${m}`, JSON.stringify(rmPrefsCache[m]));
    }
    function rmSupportsMedia(media) {
      return RM_ENABLED_MEDIA.has(media);
    }
    function rmBookSvg() {
      return spriteIcon('book');
    }
    // The font: "" is the bundled Noto Sans JP, "serif" the device's Mincho; any other is an installed family.
    const RM_FONT_FALLBACK = "'Noto Sans JP', 'Aobana Sans', 'Hiragino Kaku Gothic ProN', 'Yu Gothic', Meiryo, sans-serif";
    const RM_DEVICE_FONTS = [
      { family: 'Hiragino Mincho ProN', name_ja: 'ヒラギノ明朝 ProN' },
      { family: 'Hiragino Sans', name_ja: 'ヒラギノ角ゴシック' },
      { family: 'Hiragino Maru Gothic ProN', name_ja: 'ヒラギノ丸ゴ ProN' },
      { family: 'Noto Serif CJK JP', name_ja: '' },
      { family: 'Noto Sans CJK JP', name_ja: '' },
      { family: 'Source Han Serif JP', name_ja: '源ノ明朝 JP' },
      { family: 'Source Han Sans JP', name_ja: '源ノ角ゴシック JP' },
    ];
    function rmFontName(family) {
      return (typeof family === 'string' && family && family !== 'mincho' && family !== 'gothic'
        && !/["'\\;{}<>\u0000-\u001f]/.test(family)) ? family : '';
    }
    // The gap between paragraphs, subtitle lines or manga text cards is a setting wherever Aobana
    // spaces the text itself; manga with page images has no cards to space. A registered profile
    // shows it by naming its label (paraSpaceLabel).
    const RM_LH_UNIT = !!(window.CSS && CSS.supports && CSS.supports('margin-block-end', '1lh'));
    const RM_PARA_SPACE_DEFAULT = { custom: 0.5, subs: 0.2, manga: 0.2, audio: 0.3 };
    function rmParaSpaceShown(media) {
      const m = rmPrefsMedia(media);
      // Settings shows it for manga too (it spaces the cards of text-only manga); the reader only there
      if (m === 'manga') return !!media || (!!rmState.part && rmMangaTextOnly(rmState.part));
      return m === 'epub' || customShaped(m) || m === 'subs' || !!(RM_EXTRA_PROFILES[m] && RM_EXTRA_PROFILES[m].paraSpaceLabel);
    }
    function rmParaSpaceLabel(media) {
      const m = rmPrefsMedia(media);
      const extra = RM_EXTRA_PROFILES[m];
      return t(extra && extra.paraSpaceLabel ? extra.paraSpaceLabel : m === 'subs' ? 'rm_para_space_subs' : m === 'manga' ? 'rm_para_space_manga' : 'rm_para_space');
    }
    function rmFontStack(family) {
      const f = rmFontName(family);
      if (!f) return RM_FONT_FALLBACK;
      if (f === 'serif') return 'serif';
      return `"${f}", ${RM_FONT_FALLBACK}`;
    }
    // The server lists the computer's Japanese fonts; the browser keeps those it can draw and
    // merges known phone/Mac families it can draw so a phone still has variety.
    let rmFontList = null;
    let rmFontListLoading = null;
    let rmDeviceFontsCache = null;
    let rmFontPopupState = null;
    let rmFontEventsBound = false;
    function rmFontCanvasCtx() {
      if (rmFontCanvasCtx.ctx !== undefined) return rmFontCanvasCtx.ctx;
      try {
        const cv = document.createElement('canvas');
        cv.width = 200;
        cv.height = 44;
        rmFontCanvasCtx.ctx = cv.getContext('2d', { willReadFrequently: true }) || cv.getContext('2d');
      } catch (e) {
        rmFontCanvasCtx.ctx = null;
      }
      return rmFontCanvasCtx.ctx;
    }
    function rmFontFingerprint(fontCss) {
      const ctx = rmFontCanvasCtx();
      if (!ctx) return null;
      const sample = 'あ永漢の明ゴ';
      ctx.clearRect(0, 0, 200, 44);
      ctx.fillStyle = '#000';
      ctx.textBaseline = 'top';
      ctx.font = fontCss;
      const w = Math.round(ctx.measureText(sample).width * 10);
      ctx.fillText(sample, 2, 6);
      try {
        const data = ctx.getImageData(0, 0, 200, 44).data;
        let h1 = 0x811c9dc5;
        let h2 = 0x01000193;
        for (let i = 3; i < data.length; i += 4) {
          const a = data[i];
          h1 = Math.imul(h1 ^ a, 0x01000193) >>> 0;
          h2 = Math.imul(h2 ^ (a + (i & 255)), 0x85ebca6b) >>> 0;
        }
        return `${w}:${h1.toString(16)}:${h2.toString(16)}`;
      } catch (e) {
        return null;
      }
    }
    function rmFontDrawable(family) {
      const ctx = rmFontCanvasCtx();
      if (!ctx) return false;
      const sample = 'mmmmlli WQ.,あア漢永の';
      const shape = font => {
        const fp = rmFontFingerprint(font);
        if (fp) return fp;
        ctx.font = font;
        const m = ctx.measureText(sample);
        return `${m.width}|${m.actualBoundingBoxAscent}|${m.actualBoundingBoxDescent}`;
      };
      // The three generic families draw the same all page long: drawn once, not once per font
      const baseShape = base => {
        if (!rmFontBaseShapes.has(base)) rmFontBaseShapes.set(base, shape(`28px ${base}`));
        return rmFontBaseShapes.get(base);
      };
      return ['monospace', 'serif', 'sans-serif'].some(base => shape(`28px "${family}", ${base}`) !== baseShape(base));
    }
    const rmFontBaseShapes = new Map();
    function rmMergeFonts(serverFonts) {
      const seen = new Map();
      const drawnHashes = new Set();
      const defFp = rmFontFingerprint(`28px ${RM_FONT_FALLBACK}`);
      const serFp = rmFontFingerprint('28px serif');
      if (defFp) drawnHashes.add(defFp);
      if (serFp) drawnHashes.add(serFp);
      const add = f => {
        const name = rmFontName(f && f.family);
        if (!name) return;
        const key = name.toLowerCase();
        if (key === 'noto sans jp' || key === 'serif') return;
        const prev = seen.get(key);
        if (prev) {
          if (!prev.name_ja && f.name_ja) prev.name_ja = f.name_ja;
          return;
        }
        // A family the browser cannot find by name (its Mac name record holds Japanese in another
        // encoding than it says) is found by its PostScript name: that is the value saved and
        // drawn, and the family's own name stays its label.
        let fam = name;
        if (!rmFontDrawable(fam)) {
          const ps = rmFontName(f.ps);
          if (!ps || seen.has(ps.toLowerCase()) || !rmFontDrawable(ps)) return;
          fam = ps;
        }
        const fp = rmFontFingerprint(`28px ${rmFontStack(fam)}`);
        if (fp) {
          if (drawnHashes.has(fp)) return;
          drawnHashes.add(fp);
        }
        const entry = { family: fam, name_ja: f.name_ja || '' };
        if (fam !== name) entry.name = name;
        seen.set(key, entry);
      };
      for (const f of (serverFonts || [])) add(f);
      for (const f of RM_DEVICE_FONTS) add(f);
      // Two weights can share one Japanese name (新字源 明朝 W3 and W7): those show their own names.
      const jaCount = new Map();
      for (const f of seen.values()) if (f.name_ja) jaCount.set(f.name_ja, (jaCount.get(f.name_ja) || 0) + 1);
      for (const f of seen.values()) if (f.name_ja && jaCount.get(f.name_ja) > 1) f.name_ja = '';
      return Array.from(seen.values()).sort((a, b) => {
        const ak = (a.name || a.family).toLowerCase(), bk = (b.name || b.family).toLowerCase();
        return ak < bk ? -1 : (ak > bk ? 1 : 0);
      });
    }
    function rmDeviceFontsReady() {
      if (!rmDeviceFontsCache) rmDeviceFontsCache = rmMergeFonts([]);
      return rmDeviceFontsCache;
    }
    function rmLoadFonts() {
      if (rmFontList || rmFontListLoading) return rmFontListLoading;
      const fontsReady = (document.fonts && document.fonts.ready)
        ? Promise.race([
          Promise.all([
            document.fonts.load ? document.fonts.load('28px "Aobana Sans"').catch(() => {}) : Promise.resolve(),
            document.fonts.ready.catch(() => {}),
          ]),
          new Promise(r => setTimeout(r, 1500)),
        ])
        : Promise.resolve();
      rmFontListLoading = Promise.all([
        fetch('/api/reading/fonts').then(r => r.ok ? r.json() : { fonts: [] }).catch(() => ({ fonts: [] })),
        fontsReady,
      ]).then(([data]) => {
        rmFontList = rmMergeFonts((data && data.fonts) || []);
        if (typeof renderReaderSettings === 'function') renderReaderSettings();
        for (const prof of Object.values(RM_EXTRA_PROFILES)) {
          if (prof && typeof prof.onFontsLoaded === 'function') prof.onFontsLoaded();
        }
        if (isReadingModeOpen()) rmRenderSettingsPanel();
        return rmFontList;
      });
      return rmFontListLoading;
    }
    function rmFontOptions(current) {
      const cur = rmFontName(current);
      const fonts = (rmFontList || rmDeviceFontsReady()).slice();
      const out = [
        { value: '', label: t('rm_font_default') },
        { value: 'serif', label: t('rm_font_serif') },
      ];
      if (cur && cur !== 'serif' && !fonts.some(f => f.family === cur)) {
        out.push({ value: cur, label: cur });
      }
      for (const f of fonts) {
        out.push({ value: f.family, label: LANG === 'ja' && f.name_ja ? f.name_ja : (f.name || f.family) });
      }
      return out;
    }
    function rmFontLabel(val) {
      const cur = rmFontName(val);
      if (!cur) return t('rm_font_default');
      if (cur === 'serif') return t('rm_font_serif');
      const list = rmFontList || rmDeviceFontsReady();
      const hit = list.find(f => f.family === cur);
      if (!hit) return cur;
      return LANG === 'ja' && hit.name_ja ? hit.name_ja : (hit.name || cur);
    }
    function rmFontSelectHtml(current, pickerId, media = '') {
      if (!rmFontList) rmLoadFonts();
      const cur = rmFontName(current);
      const open = !!(rmFontPopupState && rmFontPopupState.id === pickerId);
      return `<button type="button" class="rm-font-btn" data-rm-font-id="${esc(pickerId)}" data-rm-font-media="${esc(media)}" data-rm-font-val="${esc(cur)}" aria-haspopup="listbox" aria-expanded="${open ? 'true' : 'false'}" aria-controls="rm-font-popup" onclick="rmToggleFontPopup(this, event)" onkeydown="rmFontBtnKeyDown(this, event)"><span class="rm-font-btn-label" style="font-family:${esc(rmFontStack(cur))}">${esc(rmFontLabel(cur))}</span><svg class="rm-font-caret" viewBox="0 0 12 12" aria-hidden="true"><path d="M2 4l4 4 4-4z"/></svg></button>`;
    }
    function rmBindFontPopupEvents() {
      if (rmFontEventsBound) return;
      rmFontEventsBound = true;
      document.addEventListener('pointerdown', e => {
        if (!rmFontPopupState) return;
        const { popupEl, btnEl } = rmFontPopupState;
        if (popupEl && popupEl.contains(e.target)) return;
        if (btnEl && btnEl.contains(e.target)) return;
        rmCloseFontPopup(false);
      }, true);
      window.addEventListener('scroll', e => {
        if (!rmFontPopupState) return;
        const { popupEl } = rmFontPopupState;
        if (popupEl && (e.target === popupEl || popupEl.contains(e.target))) return;
        rmPositionFontPopup();
      }, { capture: true, passive: true });
      window.addEventListener('resize', () => {
        if (rmFontPopupState) rmPositionFontPopup();
      }, { passive: true });
      document.addEventListener('keydown', e => {
        if (!rmFontPopupState) return;
        const st = rmFontPopupState;
        const n = st.options.length;
        if (e.key === 'Escape') {
          e.preventDefault();
          e.stopPropagation();
          rmCloseFontPopup(true);
          return;
        }
        if (e.key === 'Tab') {
          rmCloseFontPopup(false);
          return;
        }
        if (!n) return;
        if (e.key === 'ArrowDown') {
          e.preventDefault();
          e.stopPropagation();
          rmSetFontActive(Math.min(n - 1, st.activeIndex + 1));
        } else if (e.key === 'ArrowUp') {
          e.preventDefault();
          e.stopPropagation();
          rmSetFontActive(Math.max(0, st.activeIndex - 1));
        } else if (e.key === 'Home') {
          e.preventDefault();
          e.stopPropagation();
          rmSetFontActive(0);
        } else if (e.key === 'End') {
          e.preventDefault();
          e.stopPropagation();
          rmSetFontActive(n - 1);
        } else if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          e.stopPropagation();
          const chosen = st.options[st.activeIndex];
          if (chosen) rmPickFontOption(chosen.value);
        }
      }, true);
    }
    function rmFontBtnKeyDown(btn, e) {
      if (rmFontPopupState) return;
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp' || e.key === 'Enter' || e.key === ' ') {
        e.preventDefault();
        e.stopPropagation();
        rmOpenFontPopup(btn);
      }
    }
    function rmToggleFontPopup(btn, e) {
      if (e) e.stopPropagation();
      const id = btn.getAttribute('data-rm-font-id') || '';
      if (rmFontPopupState && rmFontPopupState.id === id) {
        rmCloseFontPopup(true);
        return;
      }
      rmOpenFontPopup(btn);
    }
    function rmRenderFontPopupOptions(st, keepScroll = false) {
      const prevScroll = keepScroll && st.popupEl ? st.popupEl.scrollTop : 0;
      const cur = rmFontName(st.btnEl ? st.btnEl.getAttribute('data-rm-font-val') : '');
      const opts = rmFontOptions(cur);
      st.options = opts;
      let selIdx = opts.findIndex(o => o.value === cur);
      if (selIdx < 0) selIdx = 0;
      if (!keepScroll || st.activeIndex < 0 || st.activeIndex >= opts.length) st.activeIndex = selIdx;
      st.popupEl.innerHTML = opts.map((o, i) =>
        `<button type="button" class="rm-font-opt${i === st.activeIndex ? ' rm-font-active' : ''}" id="rm-font-opt-${i}" role="option" aria-selected="${o.value === cur ? 'true' : 'false'}" data-idx="${i}" style="font-family:${esc(rmFontStack(o.value))}">${esc(o.label)}</button>`
      ).join('');
      st.popupEl.setAttribute('aria-activedescendant', `rm-font-opt-${st.activeIndex}`);
      st.popupEl.querySelectorAll('.rm-font-opt').forEach(optEl => {
        optEl.addEventListener('click', ev => {
          ev.stopPropagation();
          const idx = Number(optEl.getAttribute('data-idx'));
          if (st.options[idx]) rmPickFontOption(st.options[idx].value);
        });
        optEl.addEventListener('pointerenter', () => {
          const idx = Number(optEl.getAttribute('data-idx'));
          if (!Number.isNaN(idx)) rmSetFontActive(idx, false);
        });
      });
      if (keepScroll) {
        st.popupEl.scrollTop = prevScroll;
      }
    }
    function rmScrollFontOptIntoView(popupEl, optEl) {
      if (!popupEl || !optEl) return;
      const top = optEl.offsetTop;
      const bottom = top + optEl.offsetHeight;
      if (top < popupEl.scrollTop) popupEl.scrollTop = top;
      else if (bottom > popupEl.scrollTop + popupEl.clientHeight) popupEl.scrollTop = bottom - popupEl.clientHeight;
    }
    function rmSetFontActive(idx, scroll = true) {
      if (!rmFontPopupState) return;
      const st = rmFontPopupState;
      st.activeIndex = idx;
      st.popupEl.querySelectorAll('.rm-font-opt.rm-font-active').forEach(el => el.classList.remove('rm-font-active'));
      const target = document.getElementById(`rm-font-opt-${idx}`);
      if (target) {
        target.classList.add('rm-font-active');
        st.popupEl.setAttribute('aria-activedescendant', target.id);
        if (scroll) rmScrollFontOptIntoView(st.popupEl, target);
      }
    }
    function rmOpenFontPopup(btn) {
      rmBindFontPopupEvents();
      if (rmFontPopupState) rmCloseFontPopup(false);
      const id = btn.getAttribute('data-rm-font-id') || '';
      const media = btn.getAttribute('data-rm-font-media') || '';
      const host = btn.closest('#reading-mode') || document.body;
      let popup = document.getElementById('rm-font-popup');
      if (popup) popup.remove();
      popup = document.createElement('div');
      popup.id = 'rm-font-popup';
      popup.className = 'rm-font-popup';
      popup.setAttribute('role', 'listbox');
      popup.setAttribute('tabindex', '-1');
      popup.setAttribute('aria-label', t('rm_font'));
      host.appendChild(popup);
      const st = { id, media, btnEl: btn, popupEl: popup, options: [], activeIndex: 0 };
      rmFontPopupState = st;
      btn.setAttribute('aria-expanded', 'true');
      rmRenderFontPopupOptions(st, false);
      rmPositionFontPopup();
      rmScrollFontOptIntoView(popup, document.getElementById(`rm-font-opt-${st.activeIndex}`));
      try { popup.focus({ preventScroll: true }); } catch (e) {}
    }
    function rmPositionFontPopup() {
      if (!rmFontPopupState) return;
      const { btnEl, popupEl } = rmFontPopupState;
      if (!btnEl || !btnEl.isConnected || btnEl.offsetParent === null) {
        rmCloseFontPopup(false);
        return;
      }
      const rect = btnEl.getBoundingClientRect();
      const vw = pageWidthNow();
      const vh = window.innerHeight;
      if (rect.bottom <= 0 || rect.top >= vh || rect.right <= 0 || rect.left >= vw) {
        rmCloseFontPopup(false);
        return;
      }
      const scroller = btnEl.closest('.rm-settings-body');
      if (scroller) {
        const sr = scroller.getBoundingClientRect();
        if (rect.bottom <= sr.top || rect.top >= sr.bottom) {
          rmCloseFontPopup(false);
          return;
        }
      }
      const cap = Math.min(Math.floor(vh * 0.4), 320);
      const spaceBelow = vh - rect.bottom - 8;
      const spaceAbove = rect.top - 8;
      const openAbove = spaceBelow < Math.min(cap, 140) && spaceAbove > spaceBelow;
      const maxH = Math.max(80, Math.min(cap, (openAbove ? spaceAbove : spaceBelow) - 4));
      const width = Math.min(Math.max(rect.width, 220), vw - 16);
      const left = Math.max(8, Math.min(rect.left, vw - width - 8));
      popupEl.style.width = `${Math.round(width)}px`;
      popupEl.style.left = `${Math.round(left)}px`;
      popupEl.style.maxHeight = `${Math.round(maxH)}px`;
      if (openAbove) {
        popupEl.style.top = 'auto';
        popupEl.style.bottom = `${Math.round(vh - rect.top + 4)}px`;
      } else {
        popupEl.style.bottom = 'auto';
        popupEl.style.top = `${Math.round(rect.bottom + 4)}px`;
      }
    }
    function rmFontSyncOpenPopup() {
      if (!rmFontPopupState) return;
      const st = rmFontPopupState;
      const btns = document.querySelectorAll('.rm-font-btn');
      let nextBtn = null;
      for (const b of btns) {
        if (b.getAttribute('data-rm-font-id') === st.id) { nextBtn = b; break; }
      }
      if (!nextBtn || nextBtn.offsetParent === null) {
        rmCloseFontPopup(false);
        return;
      }
      st.btnEl = nextBtn;
      nextBtn.setAttribute('aria-expanded', 'true');
      const host = nextBtn.closest('#reading-mode') || document.body;
      if (st.popupEl.parentNode !== host) host.appendChild(st.popupEl);
      rmRenderFontPopupOptions(st, true);
      rmPositionFontPopup();
    }
    function rmCloseFontPopup(restoreFocus = false) {
      if (!rmFontPopupState) return;
      const { btnEl, popupEl } = rmFontPopupState;
      rmFontPopupState = null;
      if (popupEl && popupEl.parentNode) popupEl.remove();
      if (btnEl && btnEl.isConnected) {
        btnEl.setAttribute('aria-expanded', 'false');
        if (restoreFocus) {
          try { btnEl.focus({ preventScroll: true }); } catch (e) {}
        }
      }
    }
    function rmPickFontOption(val) {
      if (!rmFontPopupState) return;
      const { id, media } = rmFontPopupState;
      rmCloseFontPopup(true);
      const done = media && typeof setReaderPref === 'function'
        ? setReaderPref(media, 'font_family', val)
        : rmUpdatePrefs({ font_family: val });
      Promise.resolve(done).then(() => {
        for (const b of document.querySelectorAll('.rm-font-btn')) {
          if (b.getAttribute('data-rm-font-id') === id) {
            try { b.focus({ preventScroll: true }); } catch (e) {}
            break;
          }
        }
      });
    }
    // A sub-profile may fix some settings ("fixed": { key: value }); they win over anything saved,
    // and their rows leave the settings.
    function rmFixedPrefs(media) {
      const extra = RM_EXTRA_PROFILES[rmPrefsMedia(media)];
      return (extra && extra.fixed) || {};
    }
    function rmGetPrefs(media) {
      const m = rmPrefsMedia(media);
      const fixed = rmFixedPrefs(m);
      if (rmPrefsCache[m]) return { ...rmDefaultPrefs(m), ...rmPrefsCache[m], ...fixed };
      try {
        const saved = JSON.parse(store.get(`${RM_PREFS_KEY}_${m}`) || 'null');
        if (saved && typeof saved === 'object') {
          // As the server does (reader_state.py): 80 from when it was a share of the screen is 100 now
          if (saved.image_unit !== 'own') {
            for (const key of ['image_scale', 'page_image_scale']) if (saved[key] === 80) delete saved[key];
          }
          rmPrefsCache[m] = { ...rmDefaultPrefs(m), ...saved };
          return { ...rmPrefsCache[m], ...fixed };
        }
      } catch (e) {}
      return { ...rmDefaultPrefs(m), ...fixed };
    }
    async function rmFetchPrefs() {
      try {
        const r = await fetch('/api/reading/state');
        if (r.ok) {
          const data = await r.json();
          const all = (data && data.prefs_by_media) || {};
          for (const m of RM_ENABLED_MEDIA) if (all[m]) rmSetPrefsCache(m, all[m]);
          for (const m of Object.keys(RM_EXTRA_PROFILES)) if (all[m]) rmSetPrefsCache(m, all[m]);
        }
      } catch (e) {}
    }
    // Settings that leave the text where it is. On wide screens, text edge zones stop at the text
    // hitbox edge; a manga page takes all the room and they go up to RM_EDGE_ROOM over it, so changing the % setting never reflows content.
    const RM_NO_RELAYOUT_KEYS = new Set(['theme', 'furigana', 'manga_boxes', 'edge_click_width', 'edge_click_nav', 'scroll_turn_page', 'fallback_notice', 'line_pause', 'line_pause_s']);
    const RM_EDGE_ROOM = 0.12;
    let rmDragAnchor = null;
    let rmDragActive = false;
    let rmDragSettleTimer = null;
    let rmDragClearTimer = null;
    let rmDragEndTick = null;
    let rmDragUpBound = false;
    let rmPrefsGen = 0;
    function rmUnbindDragUp() {
      if (!rmDragUpBound) return;
      rmDragUpBound = false;
      window.removeEventListener('pointerup', rmOnRangePointerEnd, true);
      window.removeEventListener('pointercancel', rmOnRangePointerEnd, true);
    }
    // A slider dragged back to its starting value fires no onchange on release; finish the
    // layout on the next tick unless onchange already did.
    function rmOnRangePointerEnd() {
      rmUnbindDragUp();
      clearTimeout(rmDragEndTick);
      rmDragEndTick = setTimeout(() => { rmDragEndTick = null; rmFinishRangeDrag(true); }, 0);
    }
    function rmClearDragAnchor() {
      rmCancelLiveApply();
      clearTimeout(rmDragSettleTimer);
      rmDragSettleTimer = null;
      clearTimeout(rmDragClearTimer);
      rmDragClearTimer = null;
      clearTimeout(rmDragEndTick);
      rmDragEndTick = null;
      rmUnbindDragUp();
      rmDragActive = false;
      rmDragAnchor = null;
    }
    // Finish any partial sentence-break pass once a range drag stops or settles, even if the
    // slider returned to its starting value so onchange never fires.
    function rmFinishRangeDrag(clearAnchor = true) {
      // A value still waiting out the live gap lands first, so the full pass lays out the last one
      if (rmLiveTimer) { rmCancelLiveApply(); rmLiveApply(true); }
      const needFull = typeof rmBreaksPartial !== 'undefined' && rmBreaksPartial;
      const anchor = rmDragAnchor;
      clearTimeout(rmDragSettleTimer);
      rmDragSettleTimer = null;
      rmDragActive = false;
      if (clearAnchor) {
        clearTimeout(rmDragClearTimer);
        rmDragClearTimer = null;
        clearTimeout(rmDragEndTick);
        rmDragEndTick = null;
        rmUnbindDragUp();
        rmDragAnchor = null;
        rmFlushLivePrefs(false);
      }
      if (needFull && isReadingModeOpen() && rmState.part && rmState.layout === 'paginated' && rmHtmlPart(rmState.part)) {
        rmMeasurePagination();
        if (anchor) rmRestoreAnchor(anchor);
        rmUpdateProgressUI();
      }
    }
    // The phone layout is a touch screen no wider than 720 px. A narrow window on a computer keeps
    // the computer's: the same page box, margins and panels however narrow it gets.
    const RM_PHONE_MQ = window.matchMedia ? window.matchMedia('(hover: none) and (max-width: 720px)') : null;
    function rmPhoneLayout() {
      return !!(RM_PHONE_MQ && RM_PHONE_MQ.matches);
    }

    // A touch screen may have no keys: swiping or the page edges always turn pages, so turning
    // off the one still on turns the other back on.
    function rmKeepAPageTurn(patch, current) {
      const touch = !!(window.matchMedia && window.matchMedia('(hover: none)').matches);
      const next = { ...current, ...patch };
      if (!touch || next.scroll_turn_page !== false || next.edge_click_nav !== false) return patch;
      return 'scroll_turn_page' in patch ? { ...patch, edge_click_nav: true } : { ...patch, scroll_turn_page: true };
    }

    // A touch screen swipes and taps where a computer scrolls and clicks: the page-turn settings
    // are named for the screen they are read on.
    function rmPageTurnLabel(key) {
      return t(TOUCH_ONLY ? key + '_touch' : key);
    }

    async function rmUpdatePrefs(patch, opts = {}) {
      const gen = ++rmPrefsGen;
      const m = rmPrefsMedia(opts.media);
      patch = rmKeepAPageTurn(patch || {}, rmGetPrefs(m));
      const activeKey = rmPrefsMedia();
      const needsRelayout = Object.keys(patch || {}).some(k => !RM_NO_RELAYOUT_KEYS.has(k));
      const layoutSwitch = !!(patch && ('layout' in patch || 'writing_mode' in patch));
      if (layoutSwitch && !opts.endDrag) rmClearDragAnchor();
      const anchor = (needsRelayout && isReadingModeOpen() && m === activeKey && rmState.part)
        ? (opts.anchor || rmDragAnchor || rmLayoutAnchor())
        : null;
      const appliedEndDrag = !!(opts.endDrag && isReadingModeOpen() && m === activeKey);
      if (opts.endDrag) rmClearDragAnchor();
      const next = { ...rmGetPrefs(m), ...patch };
      rmSetPrefsCache(m, next);
      if (rmLiveUnsaved && rmLiveUnsaved.media === m) {
        for (const k of Object.keys(patch)) delete rmLiveUnsaved.prefs[k];
        if (!Object.keys(rmLiveUnsaved.prefs).length) rmLiveUnsaved = null;
      }
      if (appliedEndDrag) rmApplyPrefsToDom(needsRelayout, opts.rebuildSettings !== false, anchor);
      let saved = false;
      let serverDiff = false;
      try {
        const res = await apiPost('/api/reading/state', { media: m, prefs: patch });
        if (res && !res.error) {
          saved = true;
          if (res.prefs && gen === rmPrefsGen) {
            const prevJson = JSON.stringify(rmGetPrefs(m));
            rmSetPrefsCache(m, res.prefs);
            serverDiff = JSON.stringify(rmGetPrefs(m)) !== prevJson;
          }
        }
      } catch (e) {}
      if (isReadingModeOpen() && m === activeKey) {
        if (gen === rmPrefsGen && (!appliedEndDrag || serverDiff)) {
          rmApplyPrefsToDom(needsRelayout, opts.rebuildSettings !== false, anchor);
          // A new direction or layout lays the text out anew around one place, the sentence lit, with
          // the fade of a jump: a page of the other kind holds more or less text, so it starts elsewhere
          if (layoutSwitch && anchor && anchor.anchor_v && rmState.media !== 'manga' && typeof rmMarkSavedPlace === 'function') {
            setTimeout(() => { if (gen === rmPrefsGen && isReadingModeOpen()) rmMarkSavedPlace(anchor); }, 0);
          }
        }
        if (!saved && typeof rmToast === 'function') rmToast(t('error'));
      }
      return opts.checkSaved ? saved : rmGetPrefs(m);
    }

    // Back to the defaults of the media open now; the other media keep theirs.
    async function rmResetPrefs() {
      if (isReadingModeOpen() && rmState.media !== 'manga' && rmState.work && (rmState.work.writing_mode != null || rmState.work.layout != null)) {
        await rmSaveWorkOverride({ writing_mode: null, layout: null });
      }
      return rmUpdatePrefs(rmDefaultPrefs(rmPrefsMedia()));
    }

    // A finger that scrolls the page past a slider lands on it first, and the browser moves the slider there
    // before it knows: in `box` (its sliders now and later) a touched slider tells nobody until the finger has
    // moved along it or let go, and has its old value again when the touch became a scroll.
    function slidersLetScroll(box) {
      if (!box || box.dataset.letScroll) return;
      box.dataset.letScroll = '1';
      let held = null;
      // Not passed on up the page: a slider's own oninput and onchange hear it
      const tell = type => held.el.dispatchEvent(new Event(type));
      const mine = e => held && e.pointerId === held.id;
      box.addEventListener('pointerdown', e => {
        held = e.pointerType === 'touch' && e.target.matches?.('input[type="range"]')
          ? { el: e.target, id: e.pointerId, was: e.target.value, x: e.clientX, y: e.clientY, changed: false } : null;
      }, true);
      for (const type of ['input', 'change']) {
        box.addEventListener(type, e => {
          if (!held || e.target !== held.el || !e.isTrusted) return;
          e.stopImmediatePropagation();
          if (type === 'change') held.changed = true;
        }, true);
      }
      const settle = () => {
        const { el, was, changed } = held;
        if (el.value !== was) tell('input');
        if (changed) tell('change');
        held = null;
      };
      window.addEventListener('pointermove', e => {
        const dx = mine(e) ? Math.abs(e.clientX - held.x) : 0;
        if (dx >= 6 && dx > Math.abs(e.clientY - held.y)) settle();
      }, true);
      window.addEventListener('pointerup', e => { if (mine(e)) settle(); }, true);
      window.addEventListener('pointercancel', e => {
        if (!mine(e)) return;
        held.el.value = held.was;
        held = null;
      }, true);
    }

    function rmLiveRangePref(key, val, labelEl, text) {
      if (labelEl) labelEl.textContent = text;
      rmPrefsGen++;
      const needsRelayout = !RM_NO_RELAYOUT_KEYS.has(key);
      if (needsRelayout && isReadingModeOpen() && rmState.part) {
        if (rmDragAnchor && rmDragAnchor.file !== rmState.part.file) rmClearDragAnchor();
        if (!rmDragAnchor) rmDragAnchor = rmLayoutAnchor();
        rmDragActive = true;
        if (!rmDragUpBound) {
          rmDragUpBound = true;
          window.addEventListener('pointerup', rmOnRangePointerEnd, true);
          window.addEventListener('pointercancel', rmOnRangePointerEnd, true);
        }
        clearTimeout(rmDragEndTick);
        rmDragEndTick = null;
        clearTimeout(rmDragSettleTimer);
        rmDragSettleTimer = setTimeout(() => rmFinishRangeDrag(false), 180);
        clearTimeout(rmDragClearTimer);
        rmDragClearTimer = setTimeout(() => rmFinishRangeDrag(true), 1200);
      }
      rmSetPrefsCache(rmPrefsMedia(), { ...rmGetPrefs(), [key]: val });
      if (!rmLiveUnsaved || rmLiveUnsaved.media !== rmPrefsMedia()) {
        rmFlushLivePrefs(false);
        rmLiveUnsaved = { media: rmPrefsMedia(), prefs: {} };
      }
      rmLiveUnsaved.prefs[key] = val;
      rmLiveKey = key;
      rmLiveVal = val;
      if (!needsRelayout || !isReadingModeOpen() || !rmState.part) { rmLiveApply(needsRelayout); return; }
      // A long chapter takes longer to lay out than a frame, and the slider stood still for it: there, and
      // where it is not known yet, the page follows once the slider rests. A quick one follows the drag, laid
      // out at most once per RM_LIVE_GAP_MS
      const slow = rmLiveCostOf !== rmState.part || rmLiveLastCost > RM_LIVE_SLOW_MS;
      if (slow) rmCancelLiveApply();
      if (rmLiveTimer) return;
      const wait = slow ? RM_LIVE_REST_MS : rmLiveLastEnd + RM_LIVE_GAP_MS - performance.now();
      if (wait <= 0) rmLiveApply(true);
      else rmLiveTimer = setTimeout(() => { rmLiveTimer = null; rmLiveApply(true); }, wait);
    }
    const RM_LIVE_GAP_MS = 100;
    const RM_LIVE_REST_MS = 120;
    const RM_LIVE_SLOW_MS = 32;
    let rmLiveTimer = null;
    let rmLiveLastEnd = 0;
    // What the last layout took until it was on screen, and the part it was of
    let rmLiveLastCost = 0;
    let rmLiveCostOf = null;
    let rmLiveKey = '';
    let rmLiveVal = null;
    // A slider saves on its change event, which a drag the browser cancels (a scroll taking the
    // gesture, the app left mid-drag) never fires: the value dragged to is saved when the drag ends
    // or the page is hidden, or the next open would bring back the older one from the server.
    let rmLiveUnsaved = null;
    function rmFlushLivePrefs(keepalive) {
      const pending = rmLiveUnsaved;
      if (!pending || !Object.keys(pending.prefs).length) return;
      rmLiveUnsaved = null;
      try {
        fetch('/api/reading/state', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', ...API_HEADERS },
          body: JSON.stringify({ media: pending.media, prefs: pending.prefs }),
          keepalive: !!keepalive,
        }).then(r => { if (!r.ok) throw new Error(); }).catch(() => {
          if (!rmLiveUnsaved) rmLiveUnsaved = pending;
          else if (rmLiveUnsaved.media === pending.media) rmLiveUnsaved.prefs = { ...pending.prefs, ...rmLiveUnsaved.prefs };
        });
      } catch (e) {}
    }
    window.addEventListener('pagehide', () => rmFlushLivePrefs(true));
    document.addEventListener('visibilitychange', () => { if (document.hidden) rmFlushLivePrefs(true); });
    function rmCancelLiveApply() {
      clearTimeout(rmLiveTimer);
      rmLiveTimer = null;
    }
    function rmLiveApply(needsRelayout) {
      const key = rmLiveKey, val = rmLiveVal;
      if (isReadingModeOpen()) {
        const t0 = performance.now();
        rmApplyPrefsToDom(needsRelayout, false, rmDragAnchor);
        if (needsRelayout) {
          const part = rmState.part;
          rmLiveLastEnd = performance.now();
          rmLiveLastCost = rmLiveLastEnd - t0;
          rmLiveCostOf = part;
          // The browser's own work for the frame counts too
          requestAnimationFrame(() => setTimeout(() => {
            if (rmLiveCostOf === part) rmLiveLastCost = (rmLiveLastEnd = performance.now()) - t0;
          }, 0));
        }
      }
      if (key === 'edge_click_width') rmPreviewEdgeZones();
      else if (key === 'pad_x_px') rmPreviewBoxBounds('x', val);
      else if (key === 'pad_y_px') rmPreviewBoxBounds('y', val);
      else if (key === 'width_pct' || key === 'scroll_width_pct') rmPreviewBoxBounds('x');
      else if (key === 'height_pct' || key === 'scroll_height_pct') rmPreviewBoxBounds('y');
    }

    // While クリック領域の幅 is dragged, both click zones are tinted so their reach shows.
    let rmEdgePreviewTimer = null;
    function rmPreviewEdgeZones() {
      const dlg = document.getElementById('reading-mode');
      if (!dlg) return;
      if (typeof rmSyncEdgeZones === 'function') rmSyncEdgeZones();
      clearTimeout(rmEdgePreviewTimer);
      dlg.classList.remove('rm-bound-preview-x', 'rm-bound-preview-y');
      dlg.classList.toggle('rm-edge-preview', rmEdgeNavActive());
      rmEdgePreviewTimer = setTimeout(() => dlg.classList.remove('rm-edge-preview'), 900);
    }

    // While 本文の幅 / 本文の高さ is dragged, tint the margins outside the text hitbox so its
    // left/right or top/bottom boundary shows clearly.
    let rmBoundPreviewTimer = null;
    // A margin slider (pad) shows the margin itself, a band at the screen's edges as wide as the
    // value: the text box stays inside it, and moves only when it reaches it.
    // Manga text cards: the card nearest the middle of the screen stands for the text box.
    function rmMangaCardInView(ms) {
      if (!ms) return null;
      const sr = ms.getBoundingClientRect();
      const cx = (sr.left + sr.right) / 2, cy = (sr.top + sr.bottom) / 2;
      let best = null, bestD = Infinity;
      for (const c of ms.querySelectorAll('.rm-manga-db-page')) {
        const r = c.getBoundingClientRect();
        const d = Math.hypot(Math.max(r.left - cx, 0, cx - r.right), Math.max(r.top - cy, 0, cy - r.bottom));
        if (d < bestD) { best = c; bestD = d; if (!d) break; }
      }
      return best;
    }
    function rmPreviewBoxBounds(axis, pad) {
      const dlg = document.getElementById('reading-mode');
      const main = document.getElementById('rm-main');
      if (!dlg || !main) return;
      const manga = rmState.media === 'manga';
      const stage = document.getElementById(manga ? 'rm-manga-stage' : 'rm-stage');
      const box = manga ? rmMangaCardInView(stage)
        : rmState.layout === 'paginated'
        ? document.getElementById('rm-scroller')
        : document.getElementById('rm-epub-root');
      if (!box || (pad != null && !stage)) return;
      const mr = main.getBoundingClientRect();
      let br = box.getBoundingClientRect();
      if (pad != null) {
        const sr = stage.getBoundingClientRect();
        const n = Math.max(0, Number(pad) || 0);
        br = { left: sr.left + n, right: sr.right - n, top: sr.top + n, bottom: sr.bottom - n };
      }
      if (mr.width <= 0 || mr.height <= 0) return;
      if (axis === 'x') {
        dlg.style.setProperty('--rm-bound-l', Math.max(0, Math.round(br.left - mr.left)) + 'px');
        dlg.style.setProperty('--rm-bound-r', Math.max(0, Math.round(mr.right - br.right)) + 'px');
      } else {
        dlg.style.setProperty('--rm-bound-t', Math.max(0, Math.round(br.top - mr.top)) + 'px');
        dlg.style.setProperty('--rm-bound-b', Math.max(0, Math.round(mr.bottom - br.bottom)) + 'px');
      }
      clearTimeout(rmBoundPreviewTimer);
      dlg.classList.remove('rm-edge-preview');
      dlg.classList.toggle('rm-bound-preview-x', axis === 'x');
      dlg.classList.toggle('rm-bound-preview-y', axis === 'y');
      rmBoundPreviewTimer = setTimeout(() => dlg.classList.remove('rm-bound-preview-x', 'rm-bound-preview-y'), 900);
    }

    // The place each work was left, as /api/reading/state last said: the button is drawn with its label at
    // once (読書モード, then 続きから読む a moment later: the text changed on every reload)
    const rmEntryKnown = new Map();
    const rmEntryKey = (media, folder) => media + '\n' + folder;
    function rmEntryButtonHTML(media, folder) {
      if (!rmSupportsMedia(media) || !folder) return '';
      const work = (rmEntryKnown.get(rmEntryKey(media, folder)) || {}).work;
      const label = t(work && work.file ? 'rm_continue' : 'rm_open');
      const saved = work && work.file ? ` data-saved-file="${esc(work.file)}"` : '';
      return `<button type="button" class="btn primary rm-entry-btn" id="rm-entry-btn" data-media="${esc(media)}" data-folder="${esc(folder)}"${saved} aria-label="${esc(label)}" onclick="rmOpenFromEntry(this)">${rmBookSvg()}<span>${esc(label)}</span></button>`;
    }

    // Asks for the work's place and keeps it; null when it cannot say. A page waits for it before it shows.
    async function rmLoadEntryState(media, folder) {
      if (!rmSupportsMedia(media) || !folder) return null;
      try {
        const r = await fetch(`/api/reading/state?media=${encodeURIComponent(media)}&folder=${encodeURIComponent(folder)}`);
        const data = await okJson(r);
        if (data.prefs) rmSetPrefsCache(data.prefs_key || media, data.prefs);
        rmEntryKnown.set(rmEntryKey(media, folder), data);
        return data;
      } catch (e) { return null; }
    }

    function rmApplyEntryState(folder, data) {
      const btn = document.getElementById('rm-entry-btn');
      if (!btn || btn.dataset.folder !== folder || !data) return;
      // No place any more (a label kept from the last visit said there was one): 読書モード again
      const file = (data.work && data.work.file) || '';
      if (file === (btn.dataset.savedFile || '')) return;
      if (file) btn.dataset.savedFile = file; else delete btn.dataset.savedFile;
      const label = t(file ? 'rm_continue' : 'rm_open');
      btn.setAttribute('aria-label', label);
      btn.innerHTML = `${rmBookSvg()}<span>${esc(label)}</span>`;
    }

    async function rmRefreshEntryButton(media, folder) {
      rmApplyEntryState(folder, await rmLoadEntryState(media, folder));
    }

    function rmOpenFromEntry(btn) {
      const media = btn.dataset.media;
      const folder = btn.dataset.folder;
      // Custom: a file page opens its own file, a folder page its place or first file.
      if (customShaped(media)) return openReadingMode({ media, folder, file: btn.dataset.file || '', resume: true });
      const file = btn.dataset.savedFile || (mediaDetailFiles[0] && mediaDetailFiles[0].file) || '';
      if (!file) return;
      openReadingMode({ media, folder, file, resume: true });
    }

    function rmOpenFromRow(btn) {
      const file = decodeURIComponent(btn.dataset.file || '');
      if (!file || !rmSupportsMedia(mediaDetailMedia)) return;
      openReadingMode({ media: mediaDetailMedia, folder: mediaDetailFolder, file, explicitStart: true });
    }
