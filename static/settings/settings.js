    let settingsShown = false;
    function renderSettings(lib) {
      folderPicker = !!lib.folder_picker;
      renderMediaCard(lib);
      if (!document.querySelector('#set-known-words .known-preview:not([hidden])')) renderKnownWords();
      renderReaderSettings();
      renderDbCard(lib);
      renderAwakeCard(lib);
      renderPhoneBrowserCard(lib);
      renderPortCard(lib);
      renderSearchWorkersCard(lib.search_workers);
      syncConsoleSetting(lib);
      document.getElementById('set-load-failed')?.remove();
      settingsShown = true;
    }

    async function initSettingsTab() {
      setTitle(t('tab_settings'));
      renderLookCard();
      slidersLetScroll(document.querySelector('[data-tab-panel="settings"]'));
      const kept = store.get('aobana_settings_tab');
      const keptPane = kept && document.querySelector(`[data-set-pane="${CSS.escape(kept)}"]`);
      openKeptSubTab('set', kept, 'general', !!keptPane && settingsPaneShown(keptPane));
      renderSettingsTabs();
      try {
        const cached = await fetch('/api/library/settings-snapshot').then(r => r.json());
        if (cached.settings) { renderSettings(cached.settings); renderSettingsTabs(); }
      } catch (e) {}
      if (typeof rmFetchPrefs === 'function') await rmFetchPrefs().catch(() => null);
      await refreshSettings();
      const target = settingsHashTarget();
      if (target && !target.matches('[data-set-pane]')) settingsScrollTo(target);
      if (window.location.hash === '#set-reader') {
        // From Reading mode's "More in Settings": the media it was showing, and for manga shown
        // as text, that part of manga's settings.
        const from = store.get('reader_settings_media');
        store.del('reader_settings_media');
        if (from) {
          store.set('set_reader_media', from === 'manga-text' ? 'manga' : from);
          renderReaderSettings();
        }
        const el = from === 'manga-text' && document.getElementById('set-reader-manga-text');
        if (el) settingsScrollTo(el);
      }
    }

    async function refreshSettings() {
      let lib;
      try { lib = await fetch('/api/library/settings').then(okJson); }
      catch (e) {
        if (isCancel(e)) return;
        // An index run holding a database: asked again in a second; what the snapshot drew stays
        if (e.busy) { setTimeout(refreshSettings, 1000); return; }
        // Under the sub-tab bar, seen in any pane: in Advanced alone, the General pane showed only
        // the theme card and said nothing
        const bar = document.getElementById('set-tabs');
        if (!settingsShown && bar && !document.getElementById('set-load-failed'))
          bar.insertAdjacentHTML('afterend', `<div class="error-text" id="set-load-failed" style="margin:0.8em 0;">${esc(t('load_failed'))}</div>`);
        return;
      }
      renderSettings(lib);
      renderSettingsTabs();
    }

    // The theme and the language, side by side. A light theme and a dark theme, and which to
    // use: the device's light or dark, or always one (theme.js themeChoice).
    function renderLookCard() {
      const card = document.getElementById('set-look');
      if (!card) return;
      const choice = themeChoice();
      const seg = (items, on, set) => `<div class="seg seg-fit">${items.map(([value, label, pre]) =>
        `<button type="button" class="seg-btn ${value === on ? 'active' : ''}" onclick="${set}('${value}')">${pre || ''}${esc(label)}</button>`).join('')}</div>`;
      const row = (label, body) => `<div class="set-look-row"><span class="set-look-label">${esc(label)}</span>${body}</div>`;
      const themes = list => list.map(v => [v, t('theme_' + v), `<span class="swatch ${v}"></span>`]);
      card.innerHTML = `
        <h3>${esc(t('set_look_title'))}</h3>
        <div class="set-look">
          ${row(t('theme_label'), seg([['device', t('set_theme_device')], ['light', t('set_theme_light')], ['dark', t('set_theme_dark')]], choice.mode, 'setLookMode'))}
          ${row(t('set_theme_light'), seg(themes(THEMES_LIGHT), choice.light, 'setLookLight'))}
          ${row(t('set_theme_dark'), seg(themes(THEMES_DARK), choice.dark, 'setLookDark'))}
          ${row(t('set_accent'), '<div id="set-accent-dd"></div>')}
          ${row(t('set_lang'), seg([['ja', '日本語'], ['en', 'English']], LANG, 'setLang'))}
          ${row(t('set_motion'), seg([['off', t('lib_cache_off')], ['on', t('lib_cache_on')]], motionOff() ? 'off' : 'on', 'setLookMotion')
            + `<span class="set-look-note facts">${esc(t('set_motion_note'))}</span>`)}
          ${consoleSetting && consoleSetting.kind ? row(t('set_console_' + consoleSetting.kind),
            seg([['min', t('set_console_min')], ['shown', t('set_console_shown')]], consoleSetting.shown ? 'shown' : 'min', 'setConsoleShown')
            + (consoleSetting.log ? `<button type="button" class="btn" onclick="showConsoleLog()">${esc(t('set_console_log'))}</button>` : '')
            + `<span class="set-look-note facts">${esc(t('set_console_note'))}</span>`) : ''}
        </div>`;
      makeDropdown(document.getElementById('set-accent-dd'), {
        options: ACCENTS.filter(([name]) => name !== 'device' || deviceAccentSupported()).map(([name, color]) => ({ value: name, label: t('accent_' + name), pre: `<span class="accent-dot" style="background:${color}"></span>` })),
        value: currentAccent(), left: true, title: t('set_accent'),
        onChange: v => { setAccent(v); renderLookCard(); },
      });
    }
    // The window Aobana runs in, minimized or shown at the next start (launcher.py). Known once
    // the settings arrive; none on a phone. Drawn again only when it changes: the settings are
    // read again every second while the library figures load, and the accent menu may be open.
    let consoleSetting = null;
    function syncConsoleSetting(lib) {
      if (!('console_kind' in lib)) return;
      const next = { kind: lib.console_kind, shown: !!lib.console_shown, log: !!lib.console_log };
      if (consoleSetting && consoleSetting.kind === next.kind && consoleSetting.shown === next.shown && consoleSetting.log === next.log) return;
      consoleSetting = next;
      renderLookCard();
    }
    async function setConsoleShown(v) {
      const res = await apiPost('/api/library', { console_shown: v === 'shown' }).catch(() => ({ error: 'network' }));
      if (!res.error && consoleSetting) { consoleSetting.shown = v === 'shown'; renderLookCard(); return; }
      // Not saved: said under the switch, which stays as it was
      consoleFailed(res);
    }
    function consoleFailed(res) {
      const note = document.querySelector('#set-look .set-look-row:last-child .set-look-note');
      if (note) note.innerHTML = `<span class="warn">${esc(res.error === 'busy' ? t('lib_err_busy') : t('error'))}</span>`;
    }
    // The Mac program's own window comes to the front with its log; nothing else changes here
    async function showConsoleLog() {
      const res = await apiPost('/api/window/log', {}).catch(() => ({ error: 'network' }));
      if (res.error) consoleFailed(res); else renderLookCard();
    }
    function setLookMode(v) { setThemeChoice('theme_mode', v); renderLookCard(); }
    function setLookMotion(v) { setNoMotion(v === 'off'); renderLookCard(); }
    function setLookLight(v) { setThemeChoice('theme_light', v); renderLookCard(); }
    function setLookDark(v) { setThemeChoice('theme_dark', v); renderLookCard(); }

    // One pane at a time, picked in a row like the bar's tabs, General first. A pane whose cards
    // are all hidden (its media off) has no tab. The open pane is kept in the address,
    // #set-reader, so a reload or a link lands on it.
    let setPaneOpen = '';
    function settingsHashTarget() {
      // An address that is not valid percent-encoding (#%E0) lands on no part, as an unknown one
      let id;
      try { id = decodeURIComponent(window.location.hash.slice(1)); } catch { return null; }
      if (!id) return null;
      return document.querySelector(`[data-set-pane="${CSS.escape(id.replace(/^set-/, ''))}"]`) || document.getElementById(id);
    }
    function settingsScrollTo(el) {
      if (typeof releaseTabTop === 'function') releaseTabTop();
      // Measured against the bar itself: --bar-h may not be set yet on a fresh load.
      const bar = document.querySelector('.topbar');
      const under = (bar ? bar.getBoundingClientRect().height : 0) + 12;
      window.scrollTo({ top: el.getBoundingClientRect().top + window.scrollY - under, behavior: 'instant' });
    }
    function settingsPaneShown(pane) {
      return [...pane.children].some(card => getComputedStyle(card).display !== 'none');
    }
    function renderSettingsTabs(keepFocus = false) {
      const bar = document.getElementById('set-tabs');
      if (!bar) return;
      const panes = [...document.querySelectorAll('[data-set-pane]')];
      if (!setPaneOpen) {
        const target = settingsHashTarget();
        const pane = target && target.closest('[data-set-pane]');
        setPaneOpen = pane ? pane.dataset.setPane : 'general';
      }
      const shown = panes.filter(settingsPaneShown);
      if (!shown.some(p => p.dataset.setPane === setPaneOpen)) setPaneOpen = 'general';
      else store.set('aobana_settings_tab', setPaneOpen);
      const prevScroll = bar.scrollLeft;
      const hadFocus = keepFocus || bar.contains(document.activeElement);
      bar.innerHTML = shown.map(p => {
        const on = p.dataset.setPane === setPaneOpen;
        // A pane with something new has a blue dot until all of it has been seen (notices.js NEWS)
        const dot = newsPaneHas(p.dataset.setPane)
          ? '<span class="tab-dot new" aria-hidden="true"></span>'
          : (p.dataset.setPane === 'data' && typeof attention !== 'undefined' && attention.settings
              ? '<span class="tab-dot warn" aria-hidden="true"></span>' : '');
        return `<button type="button" role="tab" class="nav-tab set-tab ${on ? 'active' : ''}" data-tab-key="${p.dataset.setPane}" aria-selected="${on}" onclick="openSettingsPane('${p.dataset.setPane}')">${esc(t(p.dataset.setLabel))}${dot}</button>`;
      }).join('');
      bar.hidden = shown.length < 2;
      panes.forEach(p => { p.hidden = p.dataset.setPane !== setPaneOpen; });
      bindTabStripKeys(bar, (name, focus) => openSettingsPane(name, focus));
      bar.scrollLeft = prevScroll;
      const active = bar.querySelector('.set-tab.active');
      scrollStripTo(bar, active);
      requestAnimationFrame(() => scrollStripTo(bar, bar.querySelector('.set-tab.active')));
      if (hadFocus && active) { try { active.focus({ preventScroll: true }); } catch (e) {} }
    }
    window.addEventListener('hashchange', () => {
      if (!document.getElementById('set-tabs') || TAB !== 'settings') return;
      setPaneOpen = '';
      renderSettingsTabs();
      const target = settingsHashTarget();
      if (target && !target.matches('[data-set-pane]')) settingsScrollTo(target);
    });
    function openSettingsPane(name, focusTab = false) {
      setPaneOpen = name;
      renderSettingsTabs(focusTab);
      const url = window.location.pathname + window.location.search + (name === 'general' ? '' : `#set-${name}`);
      history.replaceState(history.state, '', url);
      window.scrollTo({ top: 0, behavior: 'instant' });
    }

    const MEDIA_DB = { subs: 'subs.db', books: 'epub.db', manga: 'manga.db', audio: 'audio.db', custom: 'custom.db',
      ...Object.fromEntries(MEDIA_ADDED.map(m => [MEDIA_KIND[m], m + '.db'])) };
    const MEDIA_KINDS = MEDIA_SHOWN.map(m => MEDIA_KIND[m]);
    // One group of folders: a line per folder with Open folder, Change and, where one may go,
    // Remove folder, then the field Change opens. `kind` is a media, or 'audio_media': the
    // audiobooks' audio folders, the one list that may be empty
    function folderGroup(kind, dirs, dropControl, hasDrop) {
      const removable = kind === 'audio_media' || dirs.length > 1;
      const dropOwnRow = dirs.length > 1;
      const folderRow = (path, i) => `<div class="set-folder">
            <span class="path">${esc(path)}</span>
            <div class="btns lib-view-btns">
              ${ON_PHONE ? '' : `<button class="btn" onclick="openFolder('${kind}', this, ${i})">${esc(t('lib_open'))}</button>`}
              <button class="btn" onclick="changeFolder('${kind}', '', ${i})">${esc(t('lib_change'))}</button>
              ${removable ? `<button type="button" class="btn" onclick="askRemoveFolder('${kind}', ${i}, this)">${esc(t('set_folder_remove'))}</button>` : ''}
              ${i === dirs.length - 1 && !dropOwnRow ? dropControl : ''}
            </div>
            <div class="set-folder-ask" hidden></div>
          </div>`;
      const list = dirs.length ? dirs.map(folderRow).join('') + (dropOwnRow && hasDrop ? `<div class="btns lib-view-btns set-drop-row">${dropControl}</div>` : '')
        : kind === 'audio_media' ? `<div class="facts"><div>${esc(t('set_audio_media_none'))}</div></div>`
        : `<div class="facts"><div>${esc(t('set_not_set'))}</div></div>
          <div class="btns lib-view-btns"><button class="btn" onclick="changeFolder('${kind}', '', 0)">${esc(t('lib_change'))}</button>${dropControl}</div>`;
      return `${list}
          <div class="lib-edit" hidden>
            <input type="text" value="" placeholder="${esc(t('lib_change_hint'))}" spellcheck="false">
            <div class="btns">
              <button class="btn primary" onclick="saveFolder('${kind}')">${esc(t('lib_save'))}</button>
              <button class="btn" onclick="toggleFolderEdit('${kind}', false)">${esc(t('lib_cancel'))}</button>
            </div>
            <div class="lib-msg facts" style="margin:0.5em 0 0;"></div>
          </div>`;
    }
    const folderAdd = (kind, at) => `<button type="button" class="btn set-folder-add" onclick="changeFolder('${kind}', '', ${at})" aria-label="${esc(t('set_folder_add'))}">+</button>`;
    function renderMediaCard(lib, msg) {
      const on = lib.media || { subs: true, books: true, manga: false, custom: false, audio: false };
      if (typeof lib.subtitle_tags === 'boolean' || lib.subtitle_tag_mode) syncSubTags(subTagModeOf(lib.subtitle_tag_mode, lib.subtitle_tags));
      syncMediaOn(lib.media);
      if (settingsShown) renderReaderSettings();
      settingsLib = lib;
      const rows = MEDIA_KINDS.map(which => {
        const dirs = mediaDirs(lib, which);
        const size = (lib.db_sizes || {})[MEDIA_DB[which]];
        const drop = size == null ? '' : `<button class="btn set-drop" onclick="askDrop('${which}')">${esc(t('set_drop', { size: fmtBytes(size) }))}</button>`;
        const dropControl = `<span class="set-drop-home" hidden></span><span class="set-drop-btns" ${drop ? '' : 'hidden'}>${drop}</span>`;
        const two = which === 'audio';
        const audioDirs = two ? mediaDirs(lib, 'audio_media') : [];
        const groupHead = (key, kind, at) => `<div class="btns set-group-head"><span class="set-group-name">${esc(t(key))}</span>${folderAdd(kind, at)}</div>`;
        const folder = !on[which] ? '' : (two ? groupHead('set_audio_subs_group', 'audio', dirs.length) : '') + folderGroup(which, dirs, dropControl, !!drop);
        const extras = `
          ${which === 'subs' && on.subs ? `<div class="set-sub-tags">
            <div class="facts">${esc(t('set_sub_tags'))}</div>
            <div class="btns set-sub-tag-row"><span>${esc(t('set_sub_tags_names'))}</span><div class="seg seg-fit">${SUB_TAG_MODES.map(mode =>
              `<button type="button" class="seg-btn ${mode === subTagMode ? 'active' : ''}" onclick="setSubTags('${mode}')">${esc(t('set_sub_tags_' + mode))}</button>`).join('')}</div></div>
          </div>` : ''}
          ${which === 'custom' && on.custom ? `<div class="set-sub-tags">
            <div class="facts">${esc(t('set_custom_trim'))}</div>
            <div class="seg seg-fit" style="margin-top:0.4em;">
              <button type="button" class="seg-btn ${lib.custom_trim === false ? 'active' : ''}" onclick="setCustomTrim(false)">${esc(t('lib_cache_off'))}</button>
              <button type="button" class="seg-btn ${lib.custom_trim === false ? '' : 'active'}" onclick="setCustomTrim(true)">${esc(t('lib_cache_on'))}</button>
            </div>
            ${lib.custom_trim_pending ? `<div class="notice" style="margin-top:0.6em;">${t('set_custom_trim_pending', { n: fmt(lib.custom_trim_pending) })}</div>` : ''}
          </div>
          <div class="set-sub-tags">
            <div class="facts">${esc(t('set_custom_ruby'))}</div>
            <div class="seg seg-fit" style="margin-top:0.4em;">
              <button type="button" class="seg-btn ${lib.custom_ruby === false ? 'active' : ''}" onclick="setCustomRuby(false)">${esc(t('lib_cache_off'))}</button>
              <button type="button" class="seg-btn ${lib.custom_ruby === false ? '' : 'active'}" onclick="setCustomRuby(true)">${esc(t('lib_cache_on'))}</button>
            </div>
            ${lib.custom_ruby_pending ? `<div class="notice" style="margin-top:0.6em;">${t('set_custom_trim_pending', { n: fmt(lib.custom_ruby_pending) })}</div>` : ''}
          </div>` : ''}
          ${which === 'audio' && on.audio ? `<div class="set-sub-tags">
            <div class="facts">${esc(t('set_own_words_lead'))}</div>
            <div class="seg seg-fit" style="margin-top:0.4em;">
              <button type="button" class="seg-btn ${ownWordsOn(lib) ? '' : 'active'}" onclick="setOwnWords(false)">${esc(t('lib_cache_off'))}</button>
              <button type="button" class="seg-btn ${ownWordsOn(lib) ? 'active' : ''}" onclick="setOwnWords(true)">${esc(t('lib_cache_on'))}</button>
            </div>
          </div>
          <div class="set-sub-tags set-line-pause" id="set-line-pause-audio">
            <div class="facts">${esc(t('set_line_pause_audio'))}</div>
            ${linePauseControls('audio')}
          </div>` : ''}`;
        return `<section class="set-media-block ${on[which] ? 'on' : 'off'}">
          <div class="set-media-row" id="set-media-${which}">
            <div class="btns set-media-head">
              <strong>${esc(t('set_media_' + which))}</strong>
              <div class="seg seg-fit">
                <button type="button" class="seg-btn ${on[which] ? '' : 'active'}" onclick="setMediaOn('${which}', false)">${esc(t('lib_cache_off'))}</button>
                <button type="button" class="seg-btn ${on[which] ? 'active' : ''}" onclick="setMediaOn('${which}', true)">${esc(t('lib_cache_on'))}</button>
              </div>
              ${on[which] && !two ? folderAdd(which, dirs.length) : ''}
            </div>
            ${folder}
            ${on[which] || !drop ? '' : `<div class="btns">${dropControl}</div>`}
            <div class="lib-open-msg facts" role="status"></div>
            <div class="set-drop-ask" hidden></div>
            <div class="lib-pick-msg facts"></div>
          </div>
          ${two && on.audio ? `<div class="set-media-row set-folder-group" id="set-media-audio_media">
            ${groupHead('set_audio_media_group', 'audio_media', audioDirs.length)}
            ${folderGroup('audio_media', audioDirs, '', false)}
            <div class="lib-open-msg facts" role="status"></div>
            <div class="lib-pick-msg facts"></div>
          </div>` : ''}
          ${extras.trim() ? `<div class="set-media-extras">${extras}</div>` : ''}
        </section>`;
      }).join('');
      document.getElementById('set-media').innerHTML = `
        <h3>${esc(t('set_media_title'))}</h3>
        <div class="facts"><div>${esc(t('set_media_lead'))}</div></div>
        ${rows}
        <div class="lib-msg facts set-media-msg" style="margin:0.5em 0 0;">${msg || ''}</div>`;
      renderSearchForms(lib);
    }

    // 検索の表記ゆれ: 標準 has every switch on; カスタム shows the four, each only making search
    // stricter when turned off (paths.search_forms)
    const FORM_SWITCHES = ['old_forms', 'same_word', 'hiragana', 'katakana'];
    function searchFormsNow(lib) {
      const got = (lib && lib.search_forms) || MEDIA_BOOT.search_forms || {};
      const out = { mode: got.mode === 'custom' ? 'custom' : 'standard' };
      FORM_SWITCHES.forEach(k => { out[k] = out.mode === 'standard' || got[k] !== false; });
      return out;
    }
    function renderSearchForms(lib) {
      const box = document.getElementById('set-search');
      if (!box) return;
      const f = searchFormsNow(lib);
      const seg = (on, offCall, onCall, offLabel, onLabel) => `<div class="seg seg-fit">
              <button type="button" class="seg-btn ${on ? '' : 'active'}" aria-pressed="${!on}" onclick="${offCall}">${esc(offLabel)}</button>
              <button type="button" class="seg-btn ${on ? 'active' : ''}" aria-pressed="${on}" onclick="${onCall}">${esc(onLabel)}</button>
            </div>`;
      const custom = f.mode === 'custom';
      // Drawn again only when something in it changed: the settings are read again every second
      // while the library figures load
      const drawn = JSON.stringify([LANG, f, searchTurnsNow(lib), turnMediaShown(lib)]);
      if (box.dataset.drawn === drawn && box.firstChild) return;
      box.dataset.drawn = drawn;
      const rows = !custom ? '' : `
          <div class="facts" style="margin:0.6em 0 0;">${esc(t('set_forms_custom_lead'))}</div>
          <div class="set-switch-list">${FORM_SWITCHES.map(k => `<div class="set-sub-tags set-form-switch">
            <div class="btns set-sub-tag-row"><span>${esc(t('set_forms_' + k))}</span>${seg(f[k], `setSearchForm('${k}', false)`, `setSearchForm('${k}', true)`, t('lib_cache_off'), t('lib_cache_on'))}</div>
            <div class="facts">${esc(t('set_forms_' + k + '_note'))}</div>
          </div>`).join('')}</div>`;
      box.innerHTML = `
        <h3 data-new="forms">${esc(t('set_search_title'))}</h3>
        <div class="btns set-sub-tag-row set-forms-main"><span>${esc(t('set_forms'))}</span>${seg(custom, "setSearchFormsMode('standard')", "setSearchFormsMode('custom')", t('set_forms_standard'), t('set_forms_custom'))}</div>
        ${rows}
        ${searchTurnsHtml(lib, seg)}
        <div class="lib-msg facts set-search-msg" role="status" style="margin:0.5em 0 0;"></div>`;
      newsMark(box);
    }

    // How lines take turns between the media where an order ties: オフ has none, 標準 has every
    // medium, 個別に選ぶ shows a switch for each medium that is on, and one turned off comes
    // after them (paths.search_turns)
    const TURN_MEDIA = MEDIA_SHOWN;
    function searchTurnsNow(lib) {
      const got = (lib && lib.search_turns) || MEDIA_BOOT.search_turns || {};
      const out = { mode: got.mode === 'custom' || got.mode === 'off' ? got.mode : 'standard' };
      TURN_MEDIA.forEach(k => { out[k] = out.mode !== 'custom' || got[k] !== false; });
      return out;
    }
    // The media the library has on: the ones with a switch
    function turnMediaShown(lib) {
      const on = (lib && lib.media) || {};
      return TURN_MEDIA.filter(k => on[MEDIA_KIND[k]] !== false);
    }
    // The order two equally ranked lines of each medium come in, as the search gives them (result_cache.take_turns): the media
    // that are on in turn, then the others, a medium at a time
    function turnOrder(f, shown) {
      const on = f.mode === 'off' ? [] : shown.filter(k => f[k]);
      return [...on, ...on, ...shown.filter(k => !on.includes(k)).flatMap(k => [k, k])];
    }
    function searchTurnsHtml(lib, seg) {
      const f = searchTurnsNow(lib);
      const custom = f.mode === 'custom';
      const shown = turnMediaShown(lib);
      const tags = shown.length < 2 ? '' : `<div class="set-turn-tags">${turnOrder(f, shown).map(k => `<span class="media-kind ${k}">${esc(t('kind_' + k))}</span>`).join('')}</div>`;
      const rows = !custom ? '' : `
          <div class="set-switch-list">${shown.map(k => `<div class="set-sub-tags set-form-switch set-turn-switch">
            <div class="btns set-sub-tag-row"><span>${esc(t('lib_stage_' + k))}</span>${seg(f[k], `setSearchTurn('${k}', false)`, `setSearchTurn('${k}', true)`, t('lib_cache_off'), t('lib_cache_on'))}</div>
          </div>`).join('')}</div>`;
      const modes = [['off', t('lib_cache_off')], ['standard', t('set_forms_standard')], ['custom', t('set_forms_custom')]];
      return `
        <div class="btns set-sub-tag-row set-forms-main set-turns-main" style="margin-top:1em;"><span>${esc(t('set_turns'))}</span><div class="seg seg-fit">${modes.map(([mode, label]) =>
          `<button type="button" class="seg-btn ${f.mode === mode ? 'active' : ''}" aria-pressed="${f.mode === mode}" onclick="setSearchTurnsMode('${mode}')">${esc(label)}</button>`).join('')}</div></div>
        <div class="facts" style="margin:0.5em 0 0;">${esc(t('set_turns_why'))}</div>
        <div class="facts set-turn-lead" style="margin:0.7em 0 0;">${esc(t(custom ? 'set_turns_custom_lead' : f.mode === 'off' ? 'set_turns_off_lead' : 'set_turns_lead'))}</div>
        ${tags}${rows}`;
    }
    // `sent`: the one switch pressed, put into the switches saved now; those drawn here may be older
    // than another page's change
    async function saveSearchTurns(value, sent = value) {
      if (settingsLib) settingsLib.search_turns = value;
      MEDIA_BOOT.search_turns = value;
      const res = await apiPost('/api/library', { search_turns: sent }).catch(() => ({ error: 'network' }));
      await refreshSettings();
      MEDIA_BOOT.search_turns = searchTurnsNow(settingsLib);
      if (res.error) document.querySelector('#set-search .set-search-msg').innerHTML = `<span class="warn">${esc(t('error'))}</span>`;
    }
    function setSearchTurnsMode(mode) {
      // 個別に選ぶ brings back the switches as they were last, all on at first: the server keeps them
      return saveSearchTurns({ mode });
    }
    function setSearchTurn(key, on) {
      return saveSearchTurns(Object.assign(searchTurnsNow(settingsLib), { mode: 'custom', [key]: on }), { set: { [key]: on } });
    }
    async function saveSearchForms(value, sent = value) {
      if (settingsLib) settingsLib.search_forms = value;
      MEDIA_BOOT.search_forms = value;
      const res = await apiPost('/api/library', { search_forms: sent }).catch(() => ({ error: 'network' }));
      await refreshSettings();
      MEDIA_BOOT.search_forms = searchFormsNow(settingsLib);
      // The search page's help shows an example the switches find (search.js helpVariant), in another tab too
      if (!res.error) store.set('aobana_search_forms', JSON.stringify(MEDIA_BOOT.search_forms));
      if (res.error) document.querySelector('#set-search .set-search-msg').innerHTML = `<span class="warn">${esc(t('error'))}</span>`;
    }
    function setSearchFormsMode(mode) {
      // As setSearchTurnsMode
      return saveSearchForms({ mode });
    }
    function setSearchForm(key, on) {
      const value = Object.assign(searchFormsNow(settingsLib), { mode: 'custom', [key]: on });
      return saveSearchForms(value, { set: { [key]: on } });
    }

    // A subtitle's speaker and sound tags in search results: hidden, grey (表示, the default: shown,
    // and left out of the copy button's copy) or as written (本文に含める). The page only: the API,
    // search, the length and Aobana Reibun's cards keep them
    const SUB_TAG_MODES = ['hide', 'label', 'line'];
    const subTagModeOf = (mode, on) => SUB_TAG_MODES.includes(mode) ? mode : on === false ? 'hide' : 'label';
    let subTagMode = subTagModeOf(MEDIA_BOOT.subtitle_tag_mode, MEDIA_BOOT.subtitle_tags);
    function syncSubTags(mode) {
      subTagMode = mode;
      document.documentElement.classList.toggle('sub-tags-off', mode === 'hide');
      document.documentElement.classList.toggle('sub-tags-label', mode === 'label');
    }
    syncSubTags(subTagMode);
    async function setSubTags(mode) {
      const res = await apiPost('/api/library', { subtitle_tags: mode }).catch(() => ({ error: 'network' }));
      if (!res.error) syncSubTags(mode);
      await refreshSettings();
      if (res.error) document.querySelector('#set-media .set-media-msg').innerHTML = `<span class="warn">${esc(t('error'))}</span>`;
    }

    // An audiobook's sentences the speech model wrote, in search or left out (in by default);
    // Media and a work's own search show them either way
    function ownWordsOn(lib) {
      const value = typeof lib?.search_own_words === 'boolean' ? lib.search_own_words : MEDIA_BOOT.search_own_words;
      return value !== false;
    }
    async function setOwnWords(value) {
      const res = await apiPost('/api/library', { search_own_words: value }).catch(() => ({ error: 'network' }));
      if (!res.error) MEDIA_BOOT.search_own_words = value;
      await refreshSettings();
      if (res.error) document.querySelector('#set-media .set-media-msg').innerHTML = `<span class="warn">${esc(t('error'))}</span>`;
    }

    // The pause between lines while Media or Search plays on (paths.line_pause, player-ui.js): 既定 or
    // 指定 and a slider under it, beside the audiobooks' on/off
    function linePauseNow(kind) {
      const p = ((settingsLib && settingsLib.line_pause) || MEDIA_BOOT.line_pause || {})[kind] || {};
      return { mode: p.mode === 'custom' ? 'custom' : 'default', s: Number.isFinite(p.s) ? p.s : RM_LINE_PAUSE.start };
    }
    // An audiobook's 指定 only where the books' silence is found (paths.silence_scan): with none found
    // and the switch off, it is greyed with why; off with some found, the next Index library removes
    // them; on, the books not found yet are counted
    function linePauseControls(kind) {
      const scan = kind === 'audio' && settingsLib ? settingsLib.silence_scan : null;
      const lock = rmLinePauseLockAll(scan);
      const p = { ...linePauseNow(kind), ...(lock ? { mode: 'default' } : {}) };
      const seg = `<div class="seg seg-fit" style="margin-top:0.4em;">${['default', 'custom'].map(v =>
        `<button type="button" class="seg-btn ${p.mode === v ? 'active' : ''}" onclick="setLinePause('${kind}', { mode: '${v}' })"${lock && v === 'custom' ? ' disabled' : ''}>${esc(t('rm_line_pause_' + v))}</button>`).join('')}</div>`;
      const left = scan && scan.on ? scan.books - scan.found : 0;
      const why = lock ? `<div class="seg-why">${t('line_pause_locked_' + lock)}</div>`
        : scan && !scan.on && scan.found ? `<div class="seg-why">${t('line_pause_dropping', { n: fmt(scan.found) })}</div>`
        : left > 0 ? `<div class="seg-why">${esc(t('line_pause_some', { n: fmt(left) }))}</div>` : '';
      const range = p.mode !== 'custom' ? why : why + `<div class="rm-range-row" style="margin-top:0.4em; max-width:24em;">
          <input type="range" min="${RM_LINE_PAUSE.min}" max="${RM_LINE_PAUSE.max}" step="${RM_LINE_PAUSE.step}" value="${p.s}" aria-label="${esc(t('rm_line_pause'))}"
            oninput="this.nextElementSibling.textContent = rmLinePauseText(this.value)" onchange="setLinePause('${kind}', { s: Number(this.value) })">
          <span class="rm-range-val">${esc(rmLinePauseText(p.s))}</span></div>`;
      return seg + range;
    }
    async function setLinePause(kind, change) {
      const res = await apiPost('/api/library', { line_pause: { kind, ...change } }).catch(() => ({ error: 'network' }));
      if (!res.error) {
        const now = { ...linePauseNow(kind), ...change };
        MEDIA_BOOT.line_pause = { ...(MEDIA_BOOT.line_pause || {}), [kind]: now };
        if (settingsLib) settingsLib.line_pause = { ...(settingsLib.line_pause || {}), [kind]: now };
      }
      // The switch brings the slider or takes it away; a move of the slider leaves the card as it is
      if (change.mode || res.error) {
        if (settingsLib) renderMediaCard(settingsLib);
      }
      if (res.error) {
        document.querySelector('#set-media .set-media-msg').innerHTML = `<span class="warn">${esc(t('error'))}</span>`;
      }
    }

    // Custom's .txt lines read with or without their edge spaces: custom.db is read again by the
    // next Index library (paths.custom_trim)
    async function setCustomRuby(value) {
      const res = await apiPost('/api/library', { custom_ruby: value }).catch(() => ({ error: 'network' }));
      await refreshSettings();
      if (res.error) document.querySelector('#set-media .set-media-msg').innerHTML =
        `<span class="warn">${esc(res.error === 'busy' ? t('lib_err_busy') : t('error'))}</span>`;
    }

    async function setCustomTrim(value) {
      const res = await apiPost('/api/library', { custom_trim: value }).catch(() => ({ error: 'network' }));
      await refreshSettings();
      if (res.error) document.querySelector('#set-media .set-media-msg').innerHTML =
        `<span class="warn">${esc(res.error === 'busy' ? t('lib_err_busy') : t('error'))}</span>`;
    }

    async function setMediaOn(which, on) {
      // The pick shows at once and the pair waits for the answer: nothing moved until the save and a
      // second read of every setting were done, so a first click looked lost
      const seg = document.querySelector(`#set-media-${which} .set-media-head .seg`);
      if (seg) seg.querySelectorAll('.seg-btn').forEach((b, i) => { b.classList.toggle('active', i === (on ? 1 : 0)); b.disabled = true; });
      const res = await apiPost('/api/library', { media: { [which]: on } }).catch(() => ({ error: 'network' }));
      await refreshSettings();
      if (seg && seg.isConnected) seg.querySelectorAll('.seg-btn').forEach((b, i) => {
        b.disabled = false;
        if (res.error) b.classList.toggle('active', i === (on ? 0 : 1));
      });
      if (res.error) document.querySelector('#set-media .set-media-msg').innerHTML =
        `<span class="warn">${esc(res.error === 'busy' ? t('lib_err_busy') : res.error === 'network' ? t('error') : String(res.error).startsWith('overlap:') ? overlapText(res.error) : t('lib_err_notfound'))}</span>`;
    }

    function askDrop(which) {
      const row = document.getElementById(`set-media-${which}`);
      const size = labelText(row.querySelector('.set-drop')).match(/[（(](.*)[）)]/);
      const ask = row.querySelector('.set-drop-ask');
      row.querySelector('.set-drop-btns').hidden = true;
      ask.hidden = false;
      ask.innerHTML = `<div class="notice">${esc(t('set_drop_confirm', { media: t('set_media_' + which), file: MEDIA_DB[which], size: size ? size[1] : '' }))}</div>
        <div class="btns">
          <button class="btn primary" onclick="dropIndex('${which}')">${esc(t('set_drop_yes'))}</button>
          <button class="btn" onclick="cancelDrop('${which}')">${esc(t('lib_cancel'))}</button>
        </div>`;
    }
    function cancelDrop(which) {
      const row = document.getElementById(`set-media-${which}`);
      row.querySelector('.set-drop-ask').hidden = true;
      row.querySelector('.set-drop-btns').hidden = false;
    }

    async function dropIndex(which) {
      document.querySelectorAll('#set-media button').forEach(b => b.disabled = true);
      const res = await apiPost('/api/library/drop', { which }).catch(() => ({ error: 'network' }));
      let msg = esc(t('set_dropped'));
      // "none": another page deleted it first, so this page's button was left over
      if (res.error === 'none') msg = esc(t('set_drop_none'));
      else if (res.error) msg = `<span class="warn">${esc(res.error === 'busy' ? t('set_drop_busy') : t('load_failed'))}</span>`;
      else if ((res.kept || []).length) msg = `<span class="warn">${esc(t('set_drop_kept'))}</span>`;
      let lib;
      // Settings' own answer: /api/library has no switches, and Custom's two Off switches showed On
      try { lib = await fetch('/api/library/settings').then(okJson); } catch (e) {
        document.querySelectorAll('#set-media button').forEach(b => b.disabled = false);
        const box = document.querySelector('#set-media .set-media-msg');
        if (box) box.innerHTML = msg;
        return;
      }
      renderMediaCard(lib, msg);
      renderDbCard(lib);
    }

    let libRefreshFlight = null;
    let libRefreshTimer = null;
    let libPageGeneration = 0;
    function refreshLibrary() {
      if (TAB !== 'library') return Promise.resolve();
      if (libRefreshFlight) return libRefreshFlight;
      if (libRefreshTimer) clearTimeout(libRefreshTimer);
      libRefreshTimer = null;
      const generation = libPageGeneration;
      libRefreshFlight = fetchLibrary(generation).finally(() => { libRefreshFlight = null; });
      return libRefreshFlight;
    }
    // The page's first ask counts the folders again, but Custom's (library.ensure_figures)
    let libVisit = true;
    // The tab tapped while open (app.js): the folders counted again, as a visit does, and the counts
    // drawn where they stand; the check's results and their ticks stay as they are
    function refreshLibraryTapped() {
      libVisit = true;
      return refreshLibrary();
    }
    async function fetchLibrary(generation) {
      let lib;
      try { lib = await fetch(libVisit ? '/api/library?visit=1' : '/api/library').then(okJson); libVisit = false; }
      catch (e) {
        if (generation !== libPageGeneration || TAB !== 'library' || isCancel(e)) return;
        // An index run holding a database: asked again in a second, the wait line kept
        if (e.busy) { libRefreshTimer = setTimeout(() => { libRefreshTimer = null; refreshLibrary(); }, 1000); return; }
        document.getElementById('lib-folders-box').innerHTML = `<div class="error-text">${esc(t('load_failed'))}</div>`;
        renderLibState(null, 0, 0, true);
        return;
      }
      if (generation !== libPageGeneration || TAB !== 'library') return;
      syncMediaOn(lib.media);
      // Behind the saved figures, a folder with none saved is still missing: it says so, not 「数えています」
      const counting = lib.counting && !lib.behind;
      updateIndexBody(document.getElementById('lib-folders-box'),
        (MEDIA_ON.subs ? folderCard('subs', t('lib_subs'), mediaDirs(lib, 'subs'), lib.subs_disk, lib.subs_indexed, counting) : '') +
        (MEDIA_ON.epub ? folderCard('books', t('lib_books'), mediaDirs(lib, 'books'), lib.books_disk, lib.books_indexed, counting) : '') +
        (MEDIA_ON.manga ? folderCard('manga', t('lib_manga'), mediaDirs(lib, 'manga'), lib.manga_disk, lib.manga_indexed, counting) : '') +
        (MEDIA_ON.audio ? folderCard('audio', t('lib_audio'), mediaDirs(lib, 'audio'), lib.audio_disk, lib.audio_indexed, counting,
                                     { dirs: mediaDirs(lib, 'audio_media'), disk: lib.audio_media_disk, scan: lib.silence_scan }) : '') +
        MEDIA_ADDED.map(m => MEDIA_ON[m] ? folderCard(m, t('lib_' + m), mediaDirs(lib, m), lib[m + '_disk'], lib[m + '_indexed'], counting) : '').join('') +
        (MEDIA_ON.custom ? folderCard('custom', t('lib_custom'), mediaDirs(lib, 'custom'), lib.custom_disk, lib.custom_indexed, counting) : ''));
      libLast = lib;
      renderLibraryOverview(lib);
      syncCheckScope();
      renderWorkersCard(lib.workers);
      document.getElementById('lib-refresh').hidden = !lib.updating;
      libUpdating = !!lib.updating; syncRunButtons();
      if (lib.updating) {
        updateIndexBody(document.getElementById('lib-refresh'), `<span class="spinner" aria-hidden="true"></span>${esc(t('lib_updating'))}`);
        if (!lib.index?.running) libRefreshTimer = setTimeout(() => { libRefreshTimer = null; refreshLibrary(); }, 1000);
      }
      if (lib.counting) { pollFigures(); pollActivity(); }
      folderPicker = !!lib.folder_picker;
      renderOutdated(lib);
      renderIndexStatus(lib.index);
      if (lib.index && lib.index.running) startPolling();
    }

    function folderFacts(which, path, disk, indexed, counting) {
      let facts = '';
      if (path == null) {
        facts = `<div>${esc(t('lib_not_set'))}</div>`;
      } else if (!disk) {
        facts = counting ? `<div>${esc(t('lib_counting'))}</div>` : `<div class="warn">${esc(missingText('lib_missing'))}</div>`;
      } else if (disk.root_unreadable && !disk.files) {
        facts = `<div class="warn">${esc(t('lib_unreadable'))}</div>`;
      } else {
        const more = disk.counting ? ' ' + esc(t('lib_counting')) : '';
        facts += `<div>${esc(t('lib_disk_' + which, { n: fmt(disk.files) }))}${more}</div>`;
        if (disk.root_missing_one) facts += `<div class="warn">${esc(missingText('lib_missing_one'))}</div>`;
        if (disk.root_unreadable) facts += `<div class="warn">${esc(t('lib_unreadable_one'))}</div>`;
        if (disk.unreadable) facts += `<div class="warn">${esc(t('lib_unreadable_inside', { n: fmt(disk.unreadable) }))}</div>`;
        if (disk.other) facts += `<div>${esc(t('lib_other_' + which, { n: fmt(disk.other) }))}</div>`;
        if (disk.filtered) facts += `<div>${esc(t('lib_filtered', { n: fmt(disk.filtered) }))}</div>`;
      }
      facts += indexed ? `<div>${esc(t('lib_indexed_' + which, { files: fmt(indexed.files), rows: fmt(indexed.rows) }))}</div>`
        : `<div>${esc(t('lib_updating'))}</div>`;
      // Custom's files the index left unread, read from custom.db, so the line stays after a restart
      const skipped = (indexed && indexed.skipped) || {};
      if (skipped.unsupported) facts += `<div>${esc(t('lib_json_unsupported', { n: fmt(skipped.unsupported) }))}</div>`;
      if (skipped.empty) facts += `<div>${esc(t('lib_md_empty', { n: fmt(skipped.empty) }))}</div>`;
      return facts;
    }

    // A Mac's folder that macOS keeps Aobana out of looks missing from here (Documents, a drive)
    function missingText(key) {
      return t(key) + (consoleSetting && consoleSetting.log ? (LANG === 'ja' ? '' : ' ') + t('lib_missing_mac') : '');
    }

    // The audiobooks' audio folders on the Library card: how many audio files they hold
    function audioMediaFacts(dirs, disk, counting) {
      if (!dirs.length) return `<div>${esc(t('set_audio_media_none'))}</div>`;
      if (!disk) return counting ? `<div>${esc(t('lib_counting'))}</div>` : `<div class="warn">${esc(missingText('lib_missing'))}</div>`;
      if (disk.root_unreadable && !disk.files) return `<div class="warn">${esc(t('lib_unreadable'))}</div>`;
      let facts = `<div>${esc(t('lib_disk_audio_media', { n: fmt(disk.files) }))}${disk.counting ? ' ' + esc(t('lib_counting')) : ''}</div>`;
      if (disk.root_unreadable) facts += `<div class="warn">${esc(t('lib_unreadable_one'))}</div>`;
      if (disk.unreadable) facts += `<div class="warn">${esc(t('lib_unreadable_inside', { n: fmt(disk.unreadable) }))}</div>`;
      return facts;
    }

    // The audiobooks' silence (paths.silence_scan): found at Index library so that 「指定」 pauses only
    // there; on by default. While it is off 指定 is greyed wherever it is offered, and this card says
    // what 指定 is, so that someone who never used it knows what the switch is for
    function silenceScanHtml(scan) {
      const left = scan.on ? scan.books - scan.found : 0;
      return `<h4 class="lib-group-name" id="lib-silence-scan">${esc(t('lib_silence_scan'))}</h4>
        <div class="facts">${t('lib_silence_scan_lead')}</div>
        <div class="seg seg-fit" style="margin-top:0.4em;">
          <button type="button" class="seg-btn ${scan.on ? '' : 'active'}" onclick="setSilenceScan(false)">${esc(t('lib_cache_off'))}</button>
          <button type="button" class="seg-btn ${scan.on ? 'active' : ''}" onclick="setSilenceScan(true)">${esc(t('lib_cache_on'))}</button>
        </div>
        ${scan.on ? '' : `<div class="facts" style="margin-top:0.5em;">${esc(t('line_pause_what'))}</div>`}
        ${scan.on && scan.ffmpeg === false ? `<div class="notice" style="margin-top:0.6em;">${esc(t('lib_silence_scan_ffmpeg'))}</div>` : ''}
        ${scan.books && (scan.on || scan.found) ? `<div class="seg-why">${esc(t('lib_silence_scan_found', { d: fmt(scan.found), n: fmt(scan.books) }))}${!scan.on ? ' ' + esc(t('lib_silence_scan_drop')) : left > 0 ? ' ' + esc(t('lib_silence_scan_left')) : ''}</div>` : ''}`;
    }
    // Its lines under the switch come and go: the pane keeps its height, so at the page's end the switch stays under the pointer
    async function setSilenceScan(value) {
      const pane = document.getElementById('lib-silence-scan')?.closest('[data-lib-pane]');
      if (pane) pane.style.minHeight = Math.ceil(pane.getBoundingClientRect().height) + 'px';
      const res = await apiPost('/api/library', { silence_scan: value }).catch(() => ({ error: 'network' }));
      if (res.error) {
        const msg = document.querySelector('#lib-card-audio .lib-msg');
        if (msg) msg.innerHTML = `<span class="warn">${esc(t('error'))}</span>`;
        return;
      }
      if (settingsLib && settingsLib.silence_scan) settingsLib.silence_scan = { ...settingsLib.silence_scan, on: value };
      refreshLibrary();
    }

    const libFolderEdit = {};
    const libFolderMsg = {};
    // One framed row per media on the Folders sub-tab, as Settings → Media frames them, with where its
    // files go beside its name; one folder's path shares a line with its buttons.
    // Several folders: each path listed; Change and Open folder are per folder in Settings only
    // `audio`: the audiobooks' audio folders, {dirs, disk}, shown as their own group under the subtitles'
    function folderCard(which, title, dirs, disk, indexed, counting, audio) {
      const editing = !!libFolderEdit[which];
      const path = dirs[0] ?? null;
      return `<section class="lib-folder" id="lib-card-${which}" aria-label="${esc(title)}">
        <div class="lib-folder-head"><strong>${esc(t('set_media_' + which))}</strong><span class="lib-folder-where">${esc(t('lib_where_' + which))}</span></div>
        ${audio ? `<div class="facts lib-folder-note">${esc(t('lib_audio_note'))}</div>
          <h4 class="lib-group-name">${esc(t('set_audio_subs_group'))}</h4>` : ''}
        <div class="lib-path-row">
          <div class="lib-paths">${dirs.map(d => `<span class="path">${esc(d)}</span>`).join('')}</div>
          <div class="btns lib-view-btns" ${editing || dirs.length > 1 ? 'hidden' : ''}>
            ${ON_PHONE ? '' : `<button class="btn" onclick="openFolder('${which}', this, 0)" ${disk ? '' : 'disabled'}>${esc(t('lib_open'))}</button>`}
            <button class="btn" onclick="changeFolder('${which}', 'lib', 0)">${esc(t('lib_change'))}</button>
          </div>
        </div>
        <div class="lib-edit" ${editing ? '' : 'hidden'}>
          <input type="text" value="${esc(path ?? '')}" placeholder="${esc(t('lib_change_hint'))}" spellcheck="false">
          <div class="btns">
            <button class="btn primary" onclick="saveFolder('${which}', 'lib')">${esc(t('lib_save'))}</button>
            <button class="btn" onclick="toggleFolderEdit('${which}', false, 'lib')">${esc(t('lib_cancel'))}</button>
          </div>
        </div>
        <div class="facts lib-facts">${folderFacts(which, path, disk, indexed, counting)}</div>
        ${audio ? `<h4 class="lib-group-name">${esc(t('set_audio_media_group'))}</h4>
          <div class="lib-paths">${audio.dirs.map(d => `<span class="path">${esc(d)}</span>`).join('')}</div>
          <div class="facts lib-facts lib-facts-audio-media">${audioMediaFacts(audio.dirs, audio.disk, counting)}</div>` : ''}
        ${audio && audio.scan ? `<div class="lib-folder-extras">${silenceScanHtml(audio.scan)}</div>` : ''}
        <div class="lib-msg facts">${libFolderMsg[which] || ''}</div>
        <div class="lib-open-msg facts" role="status"></div>
      </section>`;
    }

    function outdatedCounts(lib) {
      return [['subs', lib.subs_outdated], ['epub', lib.books_outdated], ['manga', lib.manga_outdated], ['audio', lib.audio_outdated], ...MEDIA_ADDED.map(m => [m, lib[m + '_outdated']]), ['custom', lib.custom_outdated]]
        .filter(([kind]) => MEDIA_ON[kind]);
    }
    function outdatedMedia(lib) {
      return outdatedCounts(lib).filter(([, count]) => count > 0);
    }
    // A media whose count failed answers null (routes_library._outdated): unknown, never "nothing to read again"
    function outdatedUnknown(lib) {
      return outdatedCounts(lib).some(([, count]) => count === null);
    }
    // The media whose tables wait for 「最適化する」, as [kind, missing]: those with files to read again
    // are left out (Index library builds their tables). The Library's button and its line, and the
    // tab's yellow dot (notices.js libraryWaits), all read this one list
    function tablesWaiting(lib) {
      const outdated = new Set(outdatedMedia(lib).map(([kind]) => kind));
      return [['subs', lib.subs_tables], ['epub', lib.books_tables], ['manga', lib.manga_tables], ['audio', lib.audio_tables], ...MEDIA_ADDED.map(m => [m, lib[m + '_tables']]), ['custom', lib.custom_tables]]
        .filter(([kind, missing]) => MEDIA_ON[kind] && !outdated.has(kind) && (missing || []).length);
    }
    // The tables that light the dots: the title list's counts and search by reading wait on them; the
    // others only make a search slower
    const tablesWarn = waiting => waiting.some(([kind, missing]) => missing.some(m => m === 'repeats' || (m === 'kanji' && kind !== 'custom')));
    // The media to read again by name, each with its count: "Audiobooks (10 files)"
    function outdatedList(outdated) {
      return outdated.map(([kind, n]) => t('outdated_item', { media: t('lib_stage_' + kind), n: fmt(n) })).join(t('outdated_sep'));
    }
    function tablesWhy(missing) {
      const all = new Set(missing);
      const why = [];
      if (all.has('repeats')) why.push(t('tables_why_counts'));
      if (all.has('kanji')) why.push(t('tables_why_reading'));
      else if ([...all].some(m => m !== 'repeats')) why.push(t('tables_why_search'));
      return why.join(LANG === 'ja' ? '' : ' ');
    }
    // The Library tab with a yellow dot for 「最適化する」 alone (notices.js drawTabDots) lands on the
    // button: below the steps and the folder cards it was two screens down on a phone, under the
    // fold on a desktop
    let focusOptimize = PARAMS.get('focus') === 'optimize';
    function renderOutdated(lib) {
      const box = document.getElementById('lib-outdated');
      const button = document.getElementById('lib-optimize');
      const lacking = tablesWaiting(lib);
      const tables = lacking.map(([kind]) => kind);
      const waiting = tables.length > 0 && !optimizeDoneThisVisit;
      if (waiting) tablesCardHeld = true;
      const done = tablesCardHeld && !waiting;
      button.disabled = !!(lib.index && lib.index.running) || libBusy() || optimizeDoneThisVisit || done;
      button.querySelector('span').textContent = t(optimizeDoneThisVisit || done ? 'lib_tables_done_short' : 'lib_tables_run');
      // Once the build ran, a green box takes the button's place while the card is held; the card's
      // text stays as it was, and the run's status leaves out lib_tables_ready: not twice
      button.hidden = done;
      const doneBox = document.getElementById('lib-tables-done');
      doneBox.hidden = !done;
      if (done) doneBox.textContent = t('lib_tables_state_done');
      // Built: the line keeps its words, its dot grey; nothing yellow is left once nothing waits
      const dot = document.querySelector('#lib-tables-state .lib-state-dot');
      if (done && dot) dot.className = 'lib-state-dot wait';
      // A card of its own under Index library's, as that card is drawn: a line with its own dot
      // (yellow as the tab's when the counts or search by reading wait, grey when the tables only
      // make a search slower), what the build gives in small text, and 「最適化する」
      const show = waiting || done;
      if (waiting) {
        const kind = tablesWarn(lacking) ? 'warn' : 'wait';
        const which = tables.map(k => t('lib_stage_' + k)).join(LANG === 'ja' ? '・' : ' · ');
        document.getElementById('lib-tables-state').innerHTML = `<span class="lib-state-dot ${kind}" aria-hidden="true"></span><span class="lib-state-body ${kind}">${esc(t('lib_tables_state', { which }))}</span>`;
        document.getElementById('lib-tables-lead').textContent = t('lib_tables', { why: tablesWhy(lacking.flatMap(([, missing]) => missing)) });
      }
      box.hidden = !show;
      if (focusOptimize) {
        focusOptimize = false;
        const url = new URL(window.location.href);
        url.searchParams.delete('focus');
        history.replaceState(null, '', url);
        if (show) button.scrollIntoView({ block: 'center' });
      }
    }

    let folderPicker = false;
    async function pickFolder(card, which, title, index) {
      const msg = card.querySelector('.lib-pick-msg') || card.querySelector('.lib-msg');
      const buttons = [...card.querySelectorAll('.lib-view-btns button, .set-folder-add')];
      const was = buttons.map(b => b.disabled);
      buttons.forEach(b => b.disabled = true);
      msg.textContent = t('lib_picking');
      const body = index == null ? { which, title } : { which, title, index };
      const res = await apiPost('/api/library/pick', body).catch(() => ({ status: 'unavailable' }));
      buttons.forEach((b, i) => b.disabled = was[i]);
      msg.textContent = '';
      return res;
    }
    const folderRowOf = (which, place) => document.getElementById(place === 'lib' ? `lib-card-${which}` : `set-media-${which}`);
    let settingsLib = null;
    const mediaDirs = (lib, which) => lib[which + '_dirs'] || (lib[which + '_dir'] != null ? [lib[which + '_dir']] : []);
    function overlapText(error) {
      const other = String(error).split(':')[2] || '';
      const kind = other === 'audio_media_dir' ? 'audio_media' : MEDIA_KINDS.find(k => other === k + '_dir') || 'subs';
      return t('lib_err_overlap', { media: t('set_media_' + kind) });
    }
    // Which folder Change or + is setting, on each tab: its path as the row showed it, or null for a new
    // one. Not its place in the list: another page may have changed the list since
    const folderEditFrom = {};
    const folderEditKey = (which, place) => `${place || 'set'}:${which}`;
    const folderEditVersion = new WeakMap();
    const folderSaveFlight = new WeakSet();
    function clearFolderMessages(card) {
      card.querySelectorAll('.lib-msg, .lib-pick-msg, .lib-open-msg').forEach(el => el.textContent = '');
    }
    const bumpFolderEdit = card => folderEditVersion.set(card, (folderEditVersion.get(card) || 0) + 1);
    async function changeFolder(which, place, index = 0) {
      const card = folderRowOf(which, place);
      clearFolderMessages(card);
      bumpFolderEdit(card);
      const dirs = mediaDirs((place === 'lib' ? libLast : settingsLib) || {}, which);
      folderEditFrom[folderEditKey(which, place)] = dirs[index] ?? null;
      if (place === 'lib') libFolderMsg[which] = '';
      if (!folderPicker) return toggleFolderEdit(which, true, place);
      const res = await pickFolder(card, which, t('lib_' + which), Math.min(index, Math.max(dirs.length - 1, 0)));
      if (res.status === 'unavailable') return toggleFolderEdit(which, true, place);
      if (res.status !== 'ok') return;
      card.querySelector('.lib-edit input').value = res.path;
      // Saved as it is, the editor closed: opened first, it flashed up on every save and pushed the
      // rows below down
      const generation = folderEditVersion.get(card) || 0;
      if (await saveFolder(which, place)) return;
      if (!card.isConnected || generation !== (folderEditVersion.get(card) || 0)) return;
      const pick = card.querySelector('.lib-pick-msg'), why = pick ? pick.innerHTML : '';
      toggleFolderEdit(which, true, place);
      const box = card.querySelector('.lib-edit .lib-msg');
      if (why && box) { box.innerHTML = why; pick.innerHTML = ''; if (place === 'lib') libFolderMsg[which] = why; }
    }
    async function changeDbFolder() {
      if (!folderPicker) return toggleDbEdit(true);
      const card = document.getElementById('lib-data');
      const res = await pickFolder(card, 'data', t('lib_data'));
      if (res.status === 'unavailable') return toggleDbEdit(true);
      if (res.status !== 'ok') return;
      toggleDbEdit(true);
      card.querySelector('.lib-edit input').value = res.path;
    }

    function toggleFolderEdit(which, on, place) {
      const card = folderRowOf(which, place);
      if (place === 'lib') libFolderEdit[which] = on;
      const input = card.querySelector('.lib-edit input');
      if (on && !input.value) input.value = folderEditFrom[folderEditKey(which, place)] ?? '';
      if (!on) {
        input.value = '';
        clearFolderMessages(card);
        if (place === 'lib') libFolderMsg[which] = '';
        bumpFolderEdit(card);
      }
      card.querySelector('.lib-edit').hidden = !on;
      // The Library card has its buttons for one folder only (folderCard)
      const several = place === 'lib' && mediaDirs(libLast || {}, which).length > 1;
      card.querySelectorAll('.lib-view-btns').forEach(el => el.hidden = on || several);
      card.querySelectorAll('.set-folder-add').forEach(el => el.style.visibility = on ? 'hidden' : '');
      if (place !== 'lib') {
        const drop = card.querySelector('.set-drop-btns'), home = card.querySelector('.set-drop-home');
        if (drop && home) {
          if (on) card.querySelector('.lib-edit .btns').appendChild(drop);
          else home.after(drop);
        }
      }
      if (on) input.focus();
    }

    function askRemoveFolder(which, index, button) {
      const row = button.closest('.set-folder');
      const ask = row.querySelector('.set-folder-ask');
      row.querySelector('.lib-view-btns').hidden = true;
      ask.hidden = false;
      const confirm = which === 'audio_media' ? t('set_audio_media_remove_confirm') : t('set_folder_remove_confirm', { media: t('set_media_' + which) });
      ask.innerHTML = `<div class="notice">${esc(confirm)}</div>
        <div class="btns">
          <button class="btn primary" onclick="removeFolder('${which}', ${index})">${esc(t('set_folder_remove_yes'))}</button>
          <button class="btn" onclick="this.closest('.set-folder').querySelector('.lib-view-btns').hidden = false; this.closest('.set-folder-ask').hidden = true">${esc(t('lib_cancel'))}</button>
        </div>`;
    }
    async function removeFolder(which, index) {
      const dirs = mediaDirs(settingsLib || {}, which);
      // The audio folders may all go: audio beside its subtitle is found without one
      if (dirs.length < (which === 'audio_media' ? 1 : 2)) return;
      await postFolder(which, '', dirs[index], null);
    }

    async function saveFolder(which, place) {
      const card = folderRowOf(which, place);
      return postFolder(which, place, folderEditFrom[folderEditKey(which, place)] ?? null, card.querySelector('.lib-edit input').value);
    }

    // The one folder is sent, `from` its old path (null: a new one) and `to` its new one (null: removed),
    // and the server changes it in the list as it is saved now (library.change_folder): a page's own list
    // may be older than another page's change. `shown`, the lists drawn here, only tells whether they are
    async function postFolder(which, place, from, to) {
      const card = folderRowOf(which, place);
      if (folderSaveFlight.has(card)) return false;
      const edit = card.querySelector('.lib-edit');
      const msg = (edit && !edit.hidden && edit.querySelector('.lib-msg')) || card.querySelector('.lib-pick-msg') || card.querySelector('.lib-msg');
      const generation = folderEditVersion.get(card) || 0;
      const buttons = [...card.querySelectorAll('.lib-edit button')];
      const was = buttons.map(b => b.disabled);
      folderSaveFlight.add(card);
      buttons.forEach(b => b.disabled = true);
      let res;
      const lib = (place === 'lib' ? libLast : settingsLib) || {};
      const shown = Object.fromEntries([...MEDIA_KINDS, 'audio_media'].filter(k => lib[k + '_dirs']).map(k => [k, lib[k + '_dirs']]));
      try { res = await apiPost('/api/library', { folder: { which, from, to }, shown }).catch(() => ({ error: 'network' })); }
      finally {
        folderSaveFlight.delete(card);
        buttons.forEach((b, i) => b.disabled = was[i]);
      }
      if (!card.isConnected || generation !== (folderEditVersion.get(card) || 0)) return false;
      // Only now: a refusal said again stands still, and the rows below it too
      clearFolderMessages(card);
      if (res.error) {
        const error = String(res.error);
        const why = `<span class="warn">${esc(error === 'busy' ? t('lib_err_busy') : error === 'network' ? t('an_err_offline') : error === 'changed' ? t('lib_err_changed') : error.startsWith('overlap:') ? overlapText(error) : error.startsWith('not_full') ? t('lib_err_notfull', { path: (card.querySelector('.path') || {}).textContent || (MEDIA_BOOT.defaults || {})[which] || '' }) : t('lib_err_notfound'))}</span>`;
        if (res.moved || error === 'changed') { await showMovedFolders(which, place, to, why, error === 'changed'); return false; }
        msg.innerHTML = why;
        if (place === 'lib') libFolderMsg[which] = msg.innerHTML;
        return false;
      }
      const saved = t('lib_saved') + (res.moved ? (LANG === 'ja' ? '' : ' ') + t('lib_saved_moved') : '');
      if (place === 'lib') {
        libFolderEdit[which] = false;
        libFolderMsg[which] = esc(saved);
        await readLibraryAgain();
        return true;
      }
      await refreshSettings();
      document.querySelector('#set-media .set-media-msg').textContent = saved;
      return true;
    }
    // A refresh already in flight carries the old folder: wait for it, then read again.
    async function readLibraryAgain() {
      if (libRefreshFlight) await libRefreshFlight;
      await refreshLibrary();
    }
    // Refused while the lists shown were old: they are drawn as they are now, with the reason. The field
    // stays open with what was typed, but not when its own folder is gone (`gone`): nothing is left to change
    async function showMovedFolders(which, place, to, why, gone) {
      if (place === 'lib') {
        if (gone) toggleFolderEdit(which, false, place);
        libFolderMsg[which] = why;
        await readLibraryAgain();
        return;
      }
      await refreshSettings();
      const card = folderRowOf(which, place);
      const edit = card && card.querySelector('.lib-edit');
      // No row or no field: the media was turned off there too
      if (!edit) { document.querySelector('#set-media .set-media-msg').innerHTML = why; return; }
      const open = !gone && to != null;
      if (open) edit.querySelector('input').value = to;
      toggleFolderEdit(which, open, place);
      (open ? edit.querySelector('.lib-msg') : card.querySelector('.lib-pick-msg')).innerHTML = why;
    }

    function fmtBytes(n) {
      if (n == null) return t('lib_db_none');
      return n >= 1024 ** 3 ? `${(n / 1024 ** 3).toFixed(2)} GB` : `${(n / 1024 ** 2).toFixed(1)} MB`;
    }

    function renderDbCard(lib) {
      const sizes = lib.db_sizes || {};
      // Every database Aobana has, its media on or off
      const names = ['subs.db', 'epub.db', 'manga.db', 'audio.db', ...MEDIA_ADDED.map(m => m + '.db'), 'custom.db'];
      // One line, wrapping between files, never inside one
      const facts = `<div>${names.map(n => `<span style="white-space:nowrap">${esc(n)}: ${esc(fmtBytes(sizes[n]))}</span>`).join('&nbsp;· ')}</div>`;
      document.getElementById('lib-data').innerHTML = `
        <h3>${esc(t('lib_data'))}</h3>
        <span class="path">${esc(lib.data_dir)}</span>
        <div class="facts">${lib.db_is_default ? `<div>${esc(t('lib_db_is_default'))}</div>` : ''}${facts}<div>${esc(t('lib_db_lead'))}</div></div>
        <div class="lib-edit" hidden>
          <input type="text" value="" placeholder="${esc(t('lib_change_hint'))}" spellcheck="false">
          <div class="btns">
            <button class="btn primary" onclick="moveDatabases()">${esc(t('lib_db_move'))}</button>
            <button class="btn" onclick="toggleDbEdit(false)">${esc(t('lib_cancel'))}</button>
          </div>
        </div>
        <div class="btns lib-view-btns">
          ${ON_PHONE ? '' : `<button class="btn" onclick="openFolder('data', this)">${esc(t('lib_open'))}</button>`}
          <button class="btn" onclick="changeDbFolder()">${esc(t('lib_change'))}</button>
          ${lib.db_is_default ? '' : `<button class="btn" onclick="moveDatabases('default')">${esc(t('lib_db_default'))}</button>`}
        </div>
        <div class="lib-open-msg facts" role="status"></div>
        <div class="lib-msg facts" style="margin:0.5em 0 0;"></div>`;
    }

    // Check, Index library and Match keep this device awake while they run (keep_awake.py); off by default.
    // On a phone the end of a run lets go of Termux's wake lock, one taken by hand too (termux-wake-unlock)
    function renderAwakeCard(lib) {
      const card = document.getElementById('lib-awake');
      if (!card) return;
      const s = lib.keep_awake || { on: false, available: true };
      card.innerHTML = `
        <h3>${esc(t('awake_title'))}</h3>
        <div class="facts">${esc(t('awake_lead'))}</div>
        ${s.available ? '' : `<div class="notice" style="margin-top:0.6em;">${esc(t('awake_unavailable'))}</div>`}
        <div class="seg seg-fit" style="margin-top:0.6em;">
          <button type="button" class="seg-btn ${s.on ? '' : 'active'}" onclick="setKeepAwake(false)">${esc(t('lib_cache_off'))}</button>
          <button type="button" class="seg-btn ${s.on ? 'active' : ''}" ${s.available || s.on ? '' : 'disabled'} onclick="setKeepAwake(true)">${esc(t('lib_cache_on'))}</button>
        </div>
        ${ON_PHONE ? `<div class="facts awake-phone" style="margin:0.5em 0 0;">${esc(t('awake_phone'))}</div>` : ''}
        <div class="lib-msg facts" style="margin:0.5em 0 0;"></div>`;
    }
    async function setKeepAwake(value) {
      const res = await apiPost('/api/library', { keep_awake: value }).catch(() => ({ error: 'network' }));
      if (res.error) {
        const msg = document.querySelector('#lib-awake .lib-msg');
        if (msg) msg.innerHTML = `<span class="warn">${esc(t('error'))}</span>`;
        return;
      }
      if (settingsLib) settingsLib.keep_awake = { ...(settingsLib.keep_awake || { available: true }), on: value };
      renderAwakeCard(settingsLib || { keep_awake: { on: value, available: true } });
    }

    // On a phone only: the browser termux/aobana-shortcut.sh opens, read by it from config.json at each tap
    function renderPhoneBrowserCard(lib) {
      const card = document.getElementById('lib-phone-browser');
      if (!card || !ON_PHONE || !('phone_browser' in lib)) return;
      const on = lib.phone_browser;
      const btn = (v, label) => `<button type="button" class="seg-btn ${on === v ? 'active' : ''}" onclick="setPhoneBrowser('${v}')">${esc(label)}</button>`;
      card.hidden = false;
      card.innerHTML = `
        <h3>${esc(t('phone_browser_title'))}</h3>
        <div class="facts">${esc(t('phone_browser_lead'))}</div>
        <div class="seg seg-fit" style="margin-top:0.6em; grid-auto-columns:max-content;">
          ${btn('none', t('phone_browser_none'))}${btn('firefox', 'Firefox')}${btn('edge', 'Edge')}
        </div>
        <div class="lib-msg facts" style="margin:0.5em 0 0;"></div>`;
    }
    async function setPhoneBrowser(value) {
      const res = await apiPost('/api/library', { phone_browser: value }).catch(() => ({ error: 'network' }));
      if (res.error) {
        const msg = document.querySelector('#lib-phone-browser .lib-msg');
        if (msg) msg.innerHTML = `<span class="warn">${esc(res.error === 'busy' ? t('lib_err_busy') : t('error'))}</span>`;
        return;
      }
      if (settingsLib) settingsLib.phone_browser = value;
      renderPhoneBrowserCard(settingsLib || { phone_browser: value });
    }

    function toggleDbEdit(on) {
      const card = document.getElementById('lib-data');
      card.querySelector('.lib-edit').hidden = !on;
      card.querySelector('.lib-view-btns').hidden = on;
      if (on) card.querySelector('.lib-edit input').focus();
    }

    async function moveDatabases(target) {
      const card = document.getElementById('lib-data');
      const value = target ?? card.querySelector('.lib-edit input').value;
      const msg = card.querySelector('.lib-msg');
      card.querySelectorAll('button').forEach(b => b.disabled = true);
      msg.textContent = t('lib_db_moving');
      const res = await apiPost('/api/library', { db_dir: value }).catch(() => ({ error: 'network' }));
      if (res.error) {
        card.querySelectorAll('button').forEach(b => b.disabled = false);
        const key = { busy: 'lib_db_err_busy', same: 'lib_db_err_same', exists: 'lib_db_err_exists',
                      not_found: 'lib_err_notfound', not_writable: 'lib_db_err_notwritable' }[res.error] || 'lib_db_err_failed';
        msg.innerHTML = `<span class="warn">${esc(t(key, { files: (res.files || []).join(', ') }))}</span>`;
        return;
      }
      let st = {};
      for (;;) {
        await new Promise(r => setTimeout(r, 500));
        st = await fetch('/api/library/move').then(r => r.json()).catch(() => ({ running: true }));
        if (!st.running) break;
        const box = document.getElementById('lib-data');
        const m = box && box.querySelector('.lib-msg');
        if (!m || !st.total || !st.done) continue;
        const left = st.elapsed >= 1 ? st.elapsed * (st.total - st.done) / st.done : null;
        m.textContent = t('lib_db_progress', { done: fmtBytes(st.done), total: fmtBytes(st.total),
                                               eta: left == null ? '' : ' · ' + fmtEta(left, 'move') });
      }
      await refreshSettings();
      const done = document.getElementById('lib-data').querySelector('.lib-msg');
      if (st.error) {
        done.innerHTML = `<span class="warn">${esc(t('lib_db_err_failed'))}</span>`;
        return;
      }
      done.innerHTML = st.old_kept && st.old_kept.length
        ? `<span class="warn">${esc(t('lib_db_old_kept', { files: st.old_kept.join(', ') }))}</span>`
        : esc(t('lib_db_moved'));
    }

    let handoffPending = document.querySelector('meta[name="aobana-handoff-pending"]').content === '1';
    function profileSnapshot() {
      const items = {};
      try {
        for (let i = 0; i < localStorage.length; i++) {
          const k = localStorage.key(i);
          if (k !== 'aobana_boot' && k !== 'handoff_applied') items[k] = localStorage.getItem(k);
        }
      } catch (e) {}
      return items;
    }
    document.addEventListener('visibilitychange', () => {
      if (document.visibilityState !== 'hidden' || !handoffPending) return;
      const body = JSON.stringify({ items: profileSnapshot() });
      // keepalive outlives a closed tab, but browsers cap its body at 64 KB of UTF-8: counted in
      // bytes, since a kana or kanji is 3 of them and a body over the cap is refused outright
      const bytes = new TextEncoder().encode(body).length;
      fetch('/api/profile-handoff', { method: 'POST', keepalive: bytes < 60000, headers: { 'Content-Type': 'application/json', ...API_HEADERS }, body }).catch(() => {});
    });
    function renderPortCard(lib) {
      const running = Number(location.port || 80);
      document.getElementById('port-lead').textContent = t('port_lead', { port: running });
      const input = document.getElementById('port-input');
      input.value = lib.port;
      // AOBANA_PORT decides the port: the field and its Save are off, as the workers' are for theirs;
      // a save wrote config.json and the field snapped back unexplained
      input.disabled = !!lib.port_env;
      input.parentElement?.querySelectorAll('button').forEach(b => { b.disabled = !!lib.port_env; });
      const note = document.getElementById('port-note');
      if (lib.port_env) { note.textContent = t('port_env'); note.hidden = false; }
      else if (lib.port !== running) { note.textContent = t('port_restart', { port: lib.port }); note.hidden = false; }
      else note.hidden = true;
    }

    let workersFacts = null;
    let workersRedraw = false;
    let workersSaving = 0;
    function renderWorkersCard(w) {
      if (!w) return;
      workersFacts = w;
      document.getElementById('workers-lead').textContent = t('workers_lead', { cpus: fmt(w.cpus), rec: fmt(w.recommended) });
      const m = workersMeasured(w);
      renderWorkersTable('workers-table', { cpus: w.cpus, recommended: w.recommended, machine: w.machine }, [
        ['workers_col_index', key => workersSpeed(m.speed.index[key])],
        ['workers_col_cpu', key => workersCpu(m.cpu.index[key])],
        ['workers_col_check', key => workersSpeed(m.speed.check[key])],
        ['workers_col_cpu', key => workersCpu(m.cpu.check[key])],
      ], m.cpu.index);
      const input = document.getElementById('workers-input');
      input.max = w.max;
      const shown = String(w.saved || w.effective);
      const typing = !workersRedraw && (document.activeElement === input || (input.dataset.shown != null && input.value !== input.dataset.shown));
      workersRedraw = false;
      if (!typing) { input.value = shown; input.dataset.shown = shown; }
      const off = w.env || !w.parallel;
      document.querySelectorAll('#lib-workers input, #lib-workers button').forEach(el => { el.disabled = off; });
      if (!workersSaving) {
        const note = document.getElementById('workers-note');
        note.className = 'notice';
        if (w.env) { note.textContent = t('workers_env'); note.hidden = false; }
        else if (!w.parallel) { note.textContent = t('workers_single'); note.hidden = false; }
        else if (!w.saved) { note.textContent = t('workers_is_auto'); note.hidden = false; }
        else workersHint();
        lockNoteSlot(note);
      }
    }

    function clampWorkersInput(el, max, current, final) {
      if (!el) return;
      const value = el.value.trim();
      if (!value || !Number.isFinite(Number(value))) el.value = final ? String(current) : '';
      else el.value = String(Math.min(max, Math.max(1, Math.trunc(Number(value)))));
    }

    function workersHint(final = false) {
      const w = workersFacts;
      const input = document.getElementById('workers-input');
      if (w) clampWorkersInput(input, w.max, w.saved || w.effective, final);
      const note = document.getElementById('workers-note');
      const n = Number(input.value);
      note.className = 'notice';
      if (w && n > w.recommended) { note.textContent = t('workers_over', { rec: fmt(w.recommended) }); note.hidden = false; lockNoteSlot(note); }
      else note.hidden = true;
    }

    // No room is kept under a card's buttons: a line that shows grows the page below them, and its slot
    // keeps that height, so a line that later hides never shortens the page under a reader at its end
    function lockNoteSlot(note) {
      const slot = note && note.closest('.workers-note-slot');
      if (!slot || note.hidden) return;
      const cur = parseFloat(slot.style.minHeight) || 0;
      const h = Math.ceil(note.getBoundingClientRect().bottom - slot.getBoundingClientRect().top);
      if (h > cur) slot.style.minHeight = h + 'px';
    }
    // A card's saved line, shown without moving the page or scrolling the button away from the pointer
    function showSavedNote(note, y) {
      note.hidden = false;
      lockNoteSlot(note);
      if (window.scrollY !== y) window.scrollTo({ top: y, behavior: 'instant' });
    }

    async function saveWorkers(value) {
      const note = document.getElementById('workers-note'), y = window.scrollY;
      lockNoteSlot(note);
      if (!value && workersFacts) clampWorkersInput(document.getElementById('workers-input'), workersFacts.max, workersFacts.saved || workersFacts.effective, true);
      const v = value || document.getElementById('workers-input').value.trim();
      workersSaving++;
      try {
        const res = await apiPost('/api/library', { index_workers: v }).catch(() => ({ error: 'network' }));
        if (res.error) {
          note.textContent = res.error === 'network' ? t('error') : t('workers_bad', { max: workersFacts ? fmt(workersFacts.max) : '' });
          note.className = 'notice warn'; showSavedNote(note, y); return;
        }
        await refreshSettings();
        if (libRefreshFlight) await libRefreshFlight;
        workersRedraw = true;
        await refreshLibrary();
        if (value !== 'auto') { note.textContent = t('workers_saved'); note.className = 'notice ok'; showSavedNote(note, y); }
        else { note.textContent = t('workers_is_auto'); note.className = 'notice'; showSavedNote(note, y); }
      } finally {
        workersSaving--;
      }
    }

    const WORKERS_MAC = {
      speed: {
        index: { one: ['slower', '4.10'], q: ['slower', '1.04'], tq: ['faster', '1.07'], all: ['faster', '1.10'] },
        check: { one: ['slower', '3.40'], q: ['slower', '1.53'], tq: ['faster', '1.31'], all: ['faster', '1.45'] },
        search: { one: ['slower', '2.99', '4.84'], q: ['slower', '1.06', '1.44'], tq: ['slower', '1.26', '1.32'], all: ['slower', '1.25', '1.35'] },
      },
      cpu: {
        index: { one: [13, 24], q: [31, 38], half: [34, 42], tq: [36, 57], all: [37, 67] },
        check: { one: [12, 14], q: [20, 34], half: [30, 56], tq: [38, 84], all: [44, 100] },
        search: { one: [16, 27], q: [31, 41], half: [49, 75], tq: [54, 82], all: [53, 69] },
      },
    };
    // On a phone, the figures of an 8-core phone timed the same way with the browser in front, as
    // the app is used: Android then gives the server 4 of the 8 cores, so the counts are
    // 1 / 2 / 3 / 4, and all 4 is the recommended one (`half`, the base), the fastest in every run.
    // A search's recommended count is 3 (paths.recommended_search_workers), as fast as 4 for less CPU:
    // its rows are 1, 2, 3 (`half`, the base) and 4 (`all`), the speeds as timed against 4.
    const WORKERS_PHONE = {
      speed: {
        index: { one: ['slower', '2.45'], q: ['slower', '1.15'], tq: ['slower', '1.08'] },
        check: { one: ['slower', '1.71'], q: ['slower', '1.27'], tq: ['same'] },
        search: { one: ['slower', '1.75', '2.01'], q: ['slower', '1.38', '1.58'], all: ['same'] },
      },
      cpu: {
        index: { one: [24, 58], q: [42, 56], tq: [44, 69], half: [42, 67] },
        check: { one: [22, 33], q: [33, 55], tq: [42, 51], half: [50, 63] },
        search: { one: [17, 50], q: [26, 76], half: [35, 66], all: [42, 81] },
      },
    };
    // The figures measured on the kind of machine the server runs on, and their caption: a Mac, a
    // phone, or a desktop (Windows and Linux). One table, the machine's own, at its own counts
    const workersMeasured = w => w && w.machine === 'mac' ? { ...WORKERS_MAC, caption: 'workers_table_caption_mac' }
      : w && w.machine === 'phone' ? { ...WORKERS_PHONE, caption: 'workers_table_caption_phone' }
      : { speed: WORKERS_SPEED, cpu: WORKERS_CPU, caption: 'workers_table_caption' };
    const WORKERS_SPEED = {
      index: { one: ['slower', '4.69'], q: ['slower', '1.09'], tq: ['same'], all: ['same'] },
      check: { one: ['slower', '5.66'], q: ['slower', '1.49'], tq: ['faster', '1.11'], all: ['faster', '1.12'] },
      search: { one: ['slower', '2.66', '4.80'], q: ['slower', '1.05', '1.30'], tq: ['slower', '1.08', '1.16'], all: ['slower', '1.21', '1.38'] },
    };
    const WORKERS_CPU = {
      index: { one: [5, 8], q: [20, 31], half: [23, 54], tq: [23, 77], all: [23, 100] },
      check: { one: [6, 9], q: [18, 29], half: [28, 53], tq: [42, 78], all: [49, 100] },
      search: { one: [6, 9], q: [23, 28], half: [38, 52], tq: [52, 76], all: [58, 100] },
    };
    function workersCpu([avg, peak]) {
      return t('workers_range', { a: avg, b: peak }) + '%';
    }
    function workersCounts(cpus, rec) {
      if (cpus <= 4) {
        return Array.from({ length: cpus }, (_, i) => i + 1).map(n => [n, n === rec ? 'half' : n === 1 ? 'one' : n === cpus ? 'all'
          : rec >= cpus ? (n === Math.round(cpus * 3 / 4) ? 'tq' : 'q') : n < rec ? 'q' : 'tq']);
      }
      const picks = rec >= cpus ? [['half', cpus], ['one', 1], ['tq', Math.round(cpus * 3 / 4)], ['q', Math.max(1, Math.round(cpus / 2))]]
        : [['half', rec], ['one', 1], ['all', cpus], ['tq', Math.round(cpus * 3 / 4)], ['q', Math.max(1, Math.round(cpus / 4))]];
      const seen = new Map();
      for (const [key, n] of picks) if (!seen.has(n)) seen.set(n, key);
      return [...seen.entries()].sort((a, b) => a[0] - b[0]);
    }
    function workersSpeed(v) {
      if (!v) return t('workers_base');
      if (v[0] === 'same') return t('workers_same');
      const x = v.length > 2 ? t('workers_range', { a: v[1], b: v[2] }) : v[1];
      return t(v[0] === 'faster' ? 'workers_faster' : 'workers_slower', { x });
    }
    function renderWorkersTable(id, w, cols, figures) {
      const table = document.getElementById(id);
      const box = document.getElementById(id + '-box');
      if (!table || !box) return;
      if (!w || w.cpus < 2) { box.hidden = true; return; }
      const head = cols.map(([label]) => `<th>${esc(t(label))}</th>`).join('');
      const of = workersMeasured(w);
      // A count the machine's table has no figures for is left out (a phone's search has no three quarters)
      const body = workersCounts(w.cpus, w.recommended).filter(([, key]) => !figures || key in figures).map(([n, key]) => {
        const count = key === 'half' ? t('workers_rec_row', { n: fmt(n) }) : fmt(n);
        const cells = cols.map(([, pick]) => `<td>${esc(pick(key))}</td>`).join('');
        return `<tr${key === 'half' ? ' class="rec"' : ''}><td>${esc(count)}</td>${cells}</tr>`;
      }).join('');
      table.innerHTML = `<tr><th>${esc(t('workers_col_count'))}</th>${head}</tr>${body}`;
      // Whose figures these are
      const caption = box.querySelector('.workers-caption');
      if (caption) {
        caption.dataset.i18n = of.caption;
        caption.textContent = t(caption.dataset.i18n);
      }
      box.hidden = false;
    }

    let searchWorkersFacts = null;
    let searchWorkersSaving = 0;
    function renderSearchWorkersCard(w) {
      if (!w) return;
      searchWorkersFacts = w;
      document.getElementById('search-workers-lead').textContent = t('search_workers_lead', { cpus: fmt(w.cpus), rec: fmt(w.recommended) });
      const m = workersMeasured(w);
      renderWorkersTable('search-workers-table', w, [
        ['search_workers_col', key => workersSpeed(m.speed.search[key])],
        ['workers_col_cpu', key => workersCpu(m.cpu.search[key])],
      ], m.cpu.search);
      const count = document.getElementById('search-workers-input');
      count.max = w.cpus;
      count.value = w.workers;
      if (!searchWorkersSaving) {
        searchWorkersHint();
      }
    }
    function clampSearchWorkersInputs(final = false) {
      const w = searchWorkersFacts;
      clampWorkersInput(document.getElementById('search-workers-input'), w ? w.cpus : 1, w ? w.workers : 1, final);
    }
    function searchWorkersHint(final = false) {
      clampSearchWorkersInputs(final);
      const countEl = document.getElementById('search-workers-input');
      const w = searchWorkersFacts;
      const note = document.getElementById('search-workers-note');
      const n = Number(countEl.value);
      note.className = 'notice';
      if (w && n > w.recommended) {
        note.textContent = t('search_workers_over', { rec: fmt(w.recommended) });
        note.hidden = false;
        lockNoteSlot(note);
      } else {
        note.hidden = true;
      }
    }
    async function saveSearchWorkers(auto = false) {
      const note = document.getElementById('search-workers-note'), y = window.scrollY;
      lockNoteSlot(note);
      clampSearchWorkersInputs(true);
      const count = document.getElementById('search-workers-input').value.trim();
      searchWorkersSaving++;
      try {
        const res = await apiPost('/api/library', { search_workers: auto ? 'auto' : count })
          .catch(() => ({ error: 'network' }));
        if (res.error) {
          note.textContent = t('error'); note.className = 'notice warn'; showSavedNote(note, y);
          return;
        }
        await refreshSettings();
        const w = searchWorkersFacts;
        const n = Number(document.getElementById('search-workers-input').value);
        const over = w && n > w.recommended ? ' ' + t('search_workers_over', { rec: fmt(w.recommended) }) : '';
        note.textContent = t('search_workers_saved') + over;
        note.className = 'notice ok';
        showSavedNote(note, y);
      } finally {
        searchWorkersSaving--;
      }
    }


    async function savePort() {
      const value = document.getElementById('port-input').value.trim();
      const note = document.getElementById('port-note');
      const res = await apiPost('/api/library', { port: value, profile: profileSnapshot() }).catch(() => ({ error: 'network' }));
      if (res.error) { note.textContent = res.error === 'network' ? t('error') : t('port_bad'); note.className = 'notice warn'; note.hidden = false; return; }
      handoffPending = Number(value) !== Number(location.port || 80);
      note.className = 'notice';
      await refreshSettings();
    }

    function openReset() {
      document.getElementById('reset-body').textContent = t('reset_body', { n: fmt(savedSentences.length) });
      document.getElementById('reset-modal').classList.add('open');
      document.documentElement.style.overflow = 'hidden';
    }

    async function closeReset(reset) {
      document.getElementById('reset-modal').classList.remove('open');
      document.documentElement.style.overflow = '';
      if (!reset) return;
      await apiPost('/api/profile-handoff', { drop: true }).catch(() => null);
      // The server's copy of this browser's settings too, or the next load would bring it back
      await keptDrop();
      try { localStorage.clear(); } catch (e) {}
      store.set('setup_again', '1');
      window.location.href = '/';
    }

    function favNote(text, warn) {
      const el = document.getElementById('fav-note');
      el.textContent = text; el.className = warn ? 'notice warn' : 'notice'; el.hidden = false;
    }

    async function openFolder(which, button, index = 0) {
      const card = button.closest('.set-media-row, .lib-folder, .lib-card');
      const msg = card.querySelector('.lib-open-msg');
      const res = await apiPost('/api/library/open', { which, index }).catch(() => ({ error: 'network' }));
      // The line shown stays until the answer: emptied first, it flashed at each press with the same error
      if (!res.error) msg.textContent = '';
      else {
        msg.classList.add('warn');
        msg.textContent = res.error === 'not_found' ? t('lib_err_notfound') : res.error === 'network' ? t('error') : t('lib_error', { e: res.error });
      }
    }

    // Subtitles, books and manga each have their own section and settings, shared in no way.
    const READER_SETTINGS_MEDIA = [['subs', 'media_subs'], ['epub', 'media_epub'], ['manga', 'media_manga'], ['audio', 'media_audio_button'], ['custom', 'media_custom']];
    function readerSettingsSection(media, opts = {}) {
      const p = rmGetPrefs(media);
      const fixed = typeof rmFixedPrefs === 'function' ? rmFixedPrefs(media) : {};
      const setter = opts.setter || 'setReaderPref';
      const seg = (key, options) => `<div class="seg seg-fit">${options.map(([val, lbl]) => {
        const arg = typeof val === 'string' ? `'${val}'` : String(val);
        return `<button type="button" class="seg-btn ${p[key] === val ? 'active' : ''}" onclick="${setter}('${media}', '${key}', ${arg})">${esc(lbl)}</button>`;
      }).join('')}</div>`;
      const row = (label, body) => `<div class="rm-set-row"><span class="rm-set-label">${esc(label)}</span>${body}</div>`;
      const range = (key, min, max, step, val, fmtJs, shown) => `<div class="rm-range-row">
              <input type="range" min="${min}" max="${max}" step="${step}" value="${val}" oninput="this.nextElementSibling.textContent=${fmtJs}" onchange="${setter}('${media}', '${key}', Number(this.value))">
              <span class="rm-range-val">${shown}</span>
            </div>`;
      const themes = [
        ['app', t('rm_theme_app')], ['haze', t('theme_haze')], ['paper', t('theme_paper')],
        ['sepia', t('rm_theme_sepia')], ['night', t('theme_night')], ['midnight', t('theme_midnight')],
      ];
      const mangaVertical = p.writing_mode !== 'horizontal';
      const mangaDir = `<div class="seg seg-fit">${[['vertical', t('rm_dir_vertical'), mangaVertical], ['horizontal', t('rm_dir_horizontal'), !mangaVertical]].map(([val, lbl, on]) =>
        `<button type="button" class="seg-btn ${on ? 'active' : ''}" onclick="${setter}('${media}', 'writing_mode', '${val}')">${esc(lbl)}</button>`).join('')}</div>`;
      const textRows = [
        media === 'manga' ? row(t('rm_dir'), mangaDir) : '',
        row(t('rm_furi'), seg('furigana', [['off', t('rm_furi_off')], ['hover', tTouch('rm_furi_hover')], ['on', t('rm_furi_on')]])),
        media === 'manga' ? '' : row(t('rm_font'), rmFontSelectHtml(p.font_family, `set-${media}`, media)),
        row(t('rm_font_weight'), range('font_weight', 200, 900, 100, p.font_weight || 400, 'this.value', p.font_weight || 400)),
        row(t('rm_font_size'), range('font_size', 8, 72, 1, p.font_size, "this.value+'px'", `${p.font_size}px`)),
        row(t('rm_line_height'), range('line_height', 1, 2.6, 0.05, p.line_height, 'Number(this.value).toFixed(2)', Number(p.line_height).toFixed(2))),
        rmParaSpaceShown(media) ? row(rmParaSpaceLabel(media), range('para_space', 0, 1, 0.01, p.para_space, "Number(this.value).toFixed(2)+'lh'", `${Number(p.para_space).toFixed(2)}lh`)) : '',
        ...(fixed.layout === 'continuous'
          ? [
            row(t('rm_max_width'), range('scroll_width_pct', 10, 100, 1, p.scroll_width_pct || 75, "this.value+'%'", `${p.scroll_width_pct || 75}%`)),
            fixed.writing_mode === 'horizontal' ? '' : row(t('rm_max_height'), range('scroll_height_pct', 10, 100, 1, p.scroll_height_pct || 85, "this.value+'%'", `${p.scroll_height_pct || 85}%`)),
          ]
          : media === 'manga'
            ? [
              row(t('rm_max_width'), range('scroll_width_pct', 10, 100, 1, p.scroll_width_pct || 75, "this.value+'%'", `${p.scroll_width_pct || 75}%`)),
              row(t('rm_max_height'), range('scroll_height_pct', 10, 100, 1, p.scroll_height_pct || 85, "this.value+'%'", `${p.scroll_height_pct || 85}%`)),
            ]
            : [
              row(t('rm_page_width'), range('width_pct', 10, 100, 1, p.width_pct || 75, "this.value+'%'", `${p.width_pct || 75}%`)),
              fixed.writing_mode === 'horizontal' ? '' : row(t('rm_page_height'), range('height_pct', 10, 100, 1, p.height_pct || 85, "this.value+'%'", `${p.height_pct || 85}%`)),
              row(t('rm_scroll_width'), range('scroll_width_pct', 10, 100, 1, p.scroll_width_pct || 75, "this.value+'%'", `${p.scroll_width_pct || 75}%`)),
              fixed.writing_mode === 'horizontal' ? '' : row(t('rm_scroll_height'), range('scroll_height_pct', 10, 100, 1, p.scroll_height_pct || 85, "this.value+'%'", `${p.scroll_height_pct || 85}%`)),
            ]),
        row(t('rm_pad_x'), range('pad_x_px', 0, 72, 1, rmPadPx(p, 'x'), "this.value+'px'", `${rmPadPx(p, 'x')}px`)),
        fixed.writing_mode === 'horizontal' ? '' : row(t('rm_pad_y'), range('pad_y_px', 0, 72, 1, rmPadPx(p, 'y'), "this.value+'px'", `${rmPadPx(p, 'y')}px`)),
      ].join('');
      const rows = [row(t('rm_theme'), `<div class="rm-theme-grid">${themes.map(([v, lbl]) =>
        `<button type="button" class="btn rm-theme-chip ${p.theme === v ? 'active' : ''}" onclick="${setter}('${media}', 'theme', '${v}')">${esc(lbl)}</button>`
      ).join('')}</div>`)];
      if (media === 'manga') {
        rows.push(row(t('rm_manga_layout'), seg('manga_layout', [['single', t('rm_manga_single')], ['strip', t('rm_manga_strip')]])));
        rows.push(row(t('rm_manga_boxes'), seg('manga_boxes', [['off', t('rm_manga_boxes_off')], ['hover', tTouch('rm_manga_boxes_hover')], ['always', t('rm_manga_boxes_always')]])));
        // One 書体 for a volume's text boxes and for text-only manga
        rows.push(row(t('rm_font'), rmFontSelectHtml(p.font_family, `set-${media}`, media)));
        for (const [key, label] of [['page_image_scale', 'rm_page_image_scale'], ['image_scale', 'rm_scroll_image_scale']])
          rows.push(row(t(label), range(key, RM_IMAGE_SCALE.min, RM_IMAGE_SCALE.max, RM_IMAGE_SCALE.step, rmImageScale(p, key), "this.value+'%'", `${rmImageScale(p, key)}%`)));
      } else {
        if (!fixed.writing_mode) rows.push(row(t('rm_dir'), seg('writing_mode', [['auto', t('rm_dir_auto')], ['vertical', t('rm_dir_vertical')], ['horizontal', t('rm_dir_horizontal')]])));
        if (!fixed.layout) rows.push(row(t('rm_layout'), seg('layout', [['paginated', t('rm_layout_paginated')], ['continuous', t('rm_layout_continuous')]])));
        rows.push(textRows);
        if (media === 'epub') {
          rows.push(rmPageImageHtml(p, v => `${setter}('${media}', 'page_image', '${v}')`,
            `oninput="this.nextElementSibling.textContent=this.value+'%'" onchange="${setter}('${media}', 'page_image_scale', Number(this.value))"`, 'rm_page_image_scale'));
          rows.push(row(t('rm_scroll_image_scale'), range('image_scale', RM_IMAGE_SCALE.min, RM_IMAGE_SCALE.max, RM_IMAGE_SCALE.step, rmImageScale(p), "this.value+'%'", `${rmImageScale(p)}%`)));
        }
      }
      if (media === 'subs') rows.push(row(t('rm_sub_timestamps'), seg('sub_timestamps', [[false, t('lib_cache_off')], [true, t('lib_cache_on')]])));
      if (media === 'audio') rows.push(row(t('rm_audio_times'), seg('audio_times', [[false, t('lib_cache_off')], [true, t('lib_cache_on')]])));
      const pauseLabel = typeof RM_EXTRA_PROFILES === 'undefined' ? null : RM_EXTRA_PROFILES[media]?.linePauseLabel;
      if (pauseLabel && typeof rmLinePauseHtml === 'function') rows.push(rmLinePauseHtml(p, v => `${setter}('${media}', 'line_pause', '${v}')`,
        `oninput="this.nextElementSibling.textContent=rmLinePauseText(this.value)" onchange="${setter}('${media}', 'line_pause_s', Number(this.value))"`, pauseLabel,
        media === 'audio' ? rmLinePauseLockAll(settingsLib && settingsLib.silence_scan) : null));
      if (MEDIA_SHOWN.includes(media) && media !== 'audio') rows.push(row(t('rm_fallback_notice'), seg('fallback_notice', [[false, t('lib_cache_off')], [true, t('lib_cache_on')]])));
      if (opts.extraRows) rows.push(opts.extraRows(row, seg));
      rows.push(row(t('rm_progress_show'), seg('show_progress', [[false, t('lib_cache_off')], [true, t('lib_cache_on')]])));
      if (typeof rmCanHoverTopbar !== 'function' || rmCanHoverTopbar()) rows.push(row(t('rm_auto_hide_bar'), seg('auto_hide_bar', [[false, t('lib_cache_off')], [true, t('lib_cache_on')]])));
      rows.push(row(t('rm_hide_bar_scroll'), seg('hide_bar_scroll', [[false, t('lib_cache_off')], [true, t('lib_cache_on')]])));
      rows.push(row(rmPageTurnLabel('rm_scroll_turn'), seg('scroll_turn_page', [[false, t('lib_cache_off')], [true, t('lib_cache_on')]])));
      rows.push(row(rmPageTurnLabel('rm_edge_click'), seg('edge_click_nav', [[false, t('lib_cache_off')], [true, t('lib_cache_on')]])));
      rows.push(row(rmPageTurnLabel('rm_edge_click_width'), range('edge_click_width', 5, 40, 1, p.edge_click_width || 25, "this.value+'%'", `${p.edge_click_width || 25}%`)));
      let html = `<div class="rm-set-grid">${rows.join('')}</div>`;
      if (media === 'manga') {
        html += `<div class="set-reader-sub" id="set-reader-manga-text">
          <div class="set-reader-sub-title">${esc(t('set_reader_manga_text'))}</div>
          <p class="muted">${esc(t('set_reader_manga_text_lead'))}</p>
          <div class="rm-set-grid">${textRows}</div>
        </div>`;
      }
      if (opts.resetFn) {
        html += `<div class="btns" style="margin-top:0.8em;"><button type="button" class="btn" onclick="${opts.resetFn}('${media}')">${esc(t('rm_reset_defaults'))}</button></div>`;
      }
      const secId = opts.id || `set-reader-${media.replace(/[^a-z0-9_-]/gi, '-')}`;
      return `<section class="set-reader-media" id="${secId}">${html}</section>`;
    }
    // One media's settings at a time, picked in a row of buttons; the last pick is kept.
    function readerSettingsMedia(shown) {
      const kept = store.get('set_reader_media');
      return shown.some(([m]) => m === kept) ? kept : shown[0][0];
    }
    function pickReaderSettingsMedia(media) {
      store.set('set_reader_media', media);
      renderReaderSettings();
    }
    function renderReaderSettings(msg = '', media = '', warn = false) {
      const card = document.getElementById('set-reader-box');
      if (!card || typeof rmGetPrefs !== 'function') return;
      // Only the media that are on in Settings, and any profile that asks for a button of its own, in the app's order
      const profiles = typeof RM_EXTRA_PROFILES === 'undefined' ? {} : RM_EXTRA_PROFILES;
      const extra = Object.entries(profiles)
        .filter(([, o]) => o.settingsTab && (!o.settingsTab.shown || o.settingsTab.shown()))
        .map(([m, o]) => [m, o.settingsTab.label]);
      const place = ([m]) => (MEDIA_SHOWN.indexOf(m) + 1) || Infinity;
      const shown = READER_SETTINGS_MEDIA.filter(([m]) => MEDIA_ON[m]).concat(extra).sort((a, b) => place(a) - place(b));
      card.hidden = !shown.length;
      if (!shown.length) { card.innerHTML = ''; return; }
      const open = readerSettingsMedia(shown);
      const picker = shown.length > 1 ? `<div class="seg seg-fit set-reader-pick">${shown.map(([m, label]) =>
        `<button type="button" class="seg-btn ${m === open ? 'active' : ''}" onclick="pickReaderSettingsMedia('${m}')">${esc(t(label))}</button>`).join('')}</div>` : '';
      card.innerHTML = `
        <h3>${esc(t('set_reader_title'))}</h3>
        <p class="muted" style="margin:0 0 0.7em; font-size:0.9em;">${esc(t('set_reader_lead'))}</p>
        ${picker}${readerSettingsSection(open, profiles[open]?.settingsTab?.opts || {})}
        <div class="set-reader-sub" id="set-reader-notes-copy"></div>`;
      renderNotesCopySettings();
      if (msg && media) {
        const sec = document.getElementById(`set-reader-${media.replace(/[^a-z0-9_-]/gi, '-')}`);
        if (sec) sec.insertAdjacentHTML('beforeend', `<div class="notice ${warn ? 'warn' : 'ok'}" style="margin:0.8em 0 0;">${esc(msg)}</div>`);
      }
      if (typeof rmFontSyncOpenPopup === 'function') rmFontSyncOpenPopup();
    }

    // How notes are copied: one setting for every medium, shared with the Notes panel and the 保存 tab
    function renderNotesCopySettings() {
      const box = document.getElementById('set-reader-notes-copy');
      if (!box || typeof rmNotesCopyRowsHtml !== 'function') return;
      box.innerHTML = `<div class="set-reader-sub-title">${esc(t('set_reader_notes_copy'))}</div>
        <p class="muted">${esc(t('set_reader_notes_copy_lead'))}</p>
        <div class="set-reader-notes-copy">${rmNotesCopyRowsHtml()}</div>`;
    }

    async function setReaderPref(media, key, val) {
      if (typeof rmUpdatePrefs !== 'function') return;
      const saved = await rmUpdatePrefs({ [key]: val }, { media, checkSaved: true });
      const prof = typeof RM_EXTRA_PROFILES !== 'undefined' && RM_EXTRA_PROFILES[media];
      if (prof && typeof prof.onSettingsSaved === 'function') {
        prof.onSettingsSaved(media, saved);
        return;
      }
      renderReaderSettings(saved ? t('set_reader_saved') : t('error'), media, !saved);
    }
