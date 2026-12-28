    let anPoll = null;
    const AN_ORDER = ['encoding', 'audiobook', 'duplicate','garbled', 'language_review', 'bilingual', 'other_language', 'no_japanese', 'empty_or_wall', 'image_only', 'drm', 'unreadable', 'unsupported', 'html_error', 'duplicate_path'];

    function nothingToCheck() {
      return !MEDIA_ON.subs && !MEDIA_ON.epub && !MEDIA_ON.custom && !(MEDIA_ON.manga && mediaDirs(libLast || {}, 'manga').length > 1);
    }
    let anRunning = false;
    function syncCheckScope() {
      const btn = document.getElementById('an-run');
      if (btn) btn.disabled = nothingToCheck() || libBusy();
      // The sub-tab stays with a line on why there is nothing to check
      const why = document.getElementById('an-nothing');
      if (why) why.hidden = !nothingToCheck();
    }

    // `keepAnswer`: the check a move starts itself keeps the move's answer; one started by hand clears it
    async function runAnalysis(keepAnswer = false) {
      if (nothingToCheck()) return;
      if (!keepAnswer) anAudiobookDone = null;
      const only = libScope() === 'manga' ? '' : libScope();
      let reached = true, away = '';
      await anAct(async () => {
        const res = await apiPost('/api/library/analyse', only ? { only } : {}).catch(() => null);
        if (res) renderAnalysisStatus(res);
        reached = !!res;
        away = res?.db_dir_missing || '';
      });
      // Not reached, or its databases' folder is not there: said, and no poll left running for a check that never started
      if (!reached || away) {
        const box = document.getElementById('an-status');
        if (box) box.innerHTML = `<div class="notice warn">${esc(away ? t('db_dir_missing', { path: away }) : t('error'))}</div>`;
        return;
      }
      pollAnalysis();
      pollActivity();
    }

    function pollAnalysis() {
      if (anPoll) return;
      const poll = async () => {
        let d;
        try { d = await fetch('/api/library/analysis?status=1').then(okJson); } catch (e) { anPoll = setTimeout(poll, 1000); return; }
        if (TAB !== 'library') { anPoll = null; return; }
        // An answer with no status is asked again, as a failed one is: the poll never stops on it
        if (!d?.status) { anPoll = setTimeout(poll, 1000); return; }
        renderAnalysisStatus(d.status);
        // The check's end is the activity poll's too, as an index run's (library.js startPolling): a short
        // check is never seen busy, and the Library's dot stayed until the page was loaded again
        if (!d.status.running) { anPoll = null; await loadAnalysis(); activityBusy = true; pollActivity(); }
        else anPoll = setTimeout(poll, 1000);
      };
      anPoll = setTimeout(poll, 1000);
    }

    // quiet: the Library's first load says what it waits for itself (initLibraryTab)
    async function loadAnalysis(quiet = false) {
      let d;
      if (!quiet) anLoading('an_loading_results');
      const media = MEDIA_ANALYSED.filter(m => MEDIA_ON[m]).join(',');
      try { d = await fetch('/api/library/analysis?' + new URLSearchParams({ media })).then(okJson); }
      catch (e) {
        if (isCancel(e)) return;
        if (e.busy) { setTimeout(loadAnalysis, 1000); return; }
        // No report shown yet: the pane says so, never an empty pane
        const box = document.getElementById('an-report');
        if (box && !anReport) box.innerHTML = `<div class="error-text">${esc(t('load_failed'))}</div>`;
        return;
      } finally { if (!quiet) anLoading(null); }
      renderAnalysisStatus(d.status);
      // The last finished check stays on screen while another runs, after a refresh too
      if (d.report !== undefined) { anViewMedia = media; renderAnalysis(d); }
      if (d.status.running) pollAnalysis();
    }

    function renderAnalysisStatus(s) {
      const btn = document.getElementById('an-run');
      const box = document.getElementById('an-status');
      s = s || {};
      anRunning = !!s.running;
      syncRunButtons();
      renderCheckGlance();
      btn.querySelector('span').textContent = s.running ? t('an_running') : t('an_run');
      if (s.running) {
        const numeric = Number.isFinite(s.total) && s.total > 0;
        const pct = numeric ? Math.min(100, Math.round(100 * s.done / s.total)) : 0;
        const phase = s.phase || 'traversal';
        const count = numeric ? `${fmt(s.done || 0)} / ${fmt(s.total)}`
          : phase === 'reading' && s.total === 0 ? t('an_cached', { n: fmt(s.cached || 0) }) : '';
        updateIndexBody(box, `<div class="progress${numeric ? '' : ' indeterminate'}"><div style="width:${numeric ? pct : 35}%"></div></div>
          <div class="progress-text">${esc(t('an_stage_' + s.stage))} · ${esc(t('an_phase_' + phase))}${count ? ' — ' + esc(count) : ''} ${s.current ? '· ' + esc(s.current) : ''}</div>
          <div class="progress-text">${esc(t('an_elapsed', { e: fmtDuration(s.phase_elapsed ?? Math.max(0, Date.now() / 1000 - (s.started_at || Date.now() / 1000))) }))}${s.remaining == null ? '' : ' · ' + esc(fmtEta(s.remaining, 'index'))}${s.workers ? ' · ' + esc(t('an_workers', { n: fmt(s.workers) })) : ''}</div>
          <div class="btns"><button class="btn" onclick="askStop('check')" ${s.stopping ? 'disabled' : ''}>${esc(t(s.stopping ? 'stopping' : 'stop_btn'))}</button></div>`);
      } else {
        box.innerHTML = s.error ? `<div class="notice err">${esc(t('lib_error', { e: runErrorText(s) }))}</div>`
          : s.stopped ? `<div class="notice warn">${esc(t('an_stopped'))}</div>` : '';
      }
    }

    const AN_REASON_KEYS = {
      no_japanese: 'an_reason_no_japanese',
      image_only: 'an_why_image_only', drm: 'an_reason_drm', empty_or_wall: 'an_reason_empty_or_wall'
    };
    function anUnreadableWhy(it) {
      const error = String(it.error || ''), d = it.details || {};
      if (error.includes('Invalid UTF-16')) return t('an_why_bad_utf16');
      if (error.includes('Cannot decode as')) return t('an_why_undecodable');
      if (d.binary) return t('an_why_binary');
      if (d.damaged) return t('an_why_damaged');
      if (d.mojibake) return t('an_why_mojibake', { n: fmt(d.mojibake) });
      return '';
    }

    // A heading's count: full-width brackets in Japanese (style guide J6)
    function anCount(n) { return LANG === 'ja' ? `（${fmt(n)}）` : ` (${fmt(n)})`; }

    // What changed since the Check before (check_view.changes); null with none kept
    let anChanges = null;
    const AN_FOLDERS_FIRST = 5, AN_FOLDERS_MORE = 200;
    // A list's count. One the Check before had otherwise has a blue dot on its left, and the dot and the
    // count are one button that shows what it was
    function anCountHtml(n, key) {
      const c = anChanges && key ? anChanges.counts?.[key.replace(/^find:(\w+):duplicate$/, 'dup:$1')] : null;
      if (!c) return fmt(n);
      const said = t('an_was', { was: fmt(c[0] ?? 0), now: fmt(c[1]) });
      return `<button type="button" class="an-dot" data-tip="${esc(said)}" data-tip-side="left" aria-label="${esc(t('an_changed'))}: ${esc(said)}" aria-expanded="false"><span class="tab-dot new"></span>${fmt(n)}</button><span class="an-was" role="note">${esc(said)}</span>`;
    }
    // A list's row: its name left, its count right
    function anHead(label, n, dotKey = '') {
      return `<span class="an-name">${label}</span><span class="an-n">${anCountHtml(n, dotKey)}</span>`;
    }
    // The change line under the header: the files checked, by media, that differ from the Check before
    function anChangeLine() {
      const files = MEDIA_ANALYSED.filter(m => MEDIA_ON[m] && anChanges?.files?.[m]).map(m => [m, anChanges.files[m]]);
      if (!files.length) return '';
      // Each media and its change in one chip, nothing to open: 「字幕 +61」 says what happened; no popup
      // either: one beside it covers the next chip
      return `<div class="an-changes">${files.map(([m, [was, now]]) => `<span class="an-change"><span class="an-change-med">${esc(t('an_stage_' + m))}</span><span class="an-change-n">${now >= was ? '+' : '−'}${fmt(Math.abs(now - was))}</span></span>`).join('')}</div>`;
    }

    // Seconds since 1970 as the check's report writes its own time (analyser.py generated_at)
    function anStamp(seconds) {
      const d = new Date(seconds * 1000), p = n => String(n).padStart(2, '0');
      return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
    }

    function anReason(reason, media) {
      return t(reason === 'bilingual' && media === 'custom' ? 'an_reason_custom_bilingual' : 'an_reason_' + reason);
    }

    function anWhy(it) {
      if (it.reason === 'duplicate_kept') return t('an_kept');
      if (it.reason === 'duplicate') {
        const keep = it.keep.split(/[\\/]/).pop();
        if (it.how === 'subplz') return t('an_why_subplz', { keep });
        return it.how === 'same_bytes' ? t('an_why_bytes', { keep }) : t('an_why_dup', { keep, pct: Math.round(100 * it.share) });
      }
      if (it.reason === 'html_error' || it.reason === 'unsupported') return '';
      if (it.reason === 'audiobook') return '';
      if (it.reason === 'unreadable') return anUnreadableWhy(it);
      if (AN_REASON_KEYS[it.reason]) return t(AN_REASON_KEYS[it.reason]);
      if (it.reason === 'garbled' && it.media === 'epub') return t('an_why_garbled', { lines: fmt(it.lines), n: fmt(it.details?.replacement_lines || 0) });
      const counts = t('an_why_lang', { lines: fmt(it.lines), ja: fmt(it.ja), zh: fmt(it.zh), en: fmt(it.en) });
      return it.read_only ? `${counts} · ${t('an_encoding_read_only')}` : counts;
    }

    const AN_PAGE = 200;
    const AN_FILTERABLE = ['bilingual', 'other_language', 'language_review', 'image_only', 'drm', 'garbled', 'unreadable', 'unsupported', 'html_error', 'no_japanese', 'empty_or_wall'];
    let anSections = [], anReport = null, anView = '', anViewMedia = '', anFindingsAsked = null;
    let anPicked = new Set(), anUnpicked = new Set(), anRecheck = new Set(), anRecheckKeys = { dups: [], other: [] };
    let anGroups = new Map(), anIdMedia = new Map(), anGroupMedia = new Map();
    const anChoice = new Map();
    let anDraftGeneration = null, anCanSelect = true;
    // The saved results come from an older Check (results_old): the sub-tab's dot, and a line to run it again
    let anOld = false;
    const anSavedKey = f => `${f.media}\t${f.name}`;
    const anKeyEntry = key => { const at = key.indexOf('\t'); return { media: key.slice(0, at), name: key.slice(at + 1) }; };
    const anSectionsOf = prefix => Object.entries(anReport?.sections || {}).filter(([k]) => k.startsWith(prefix));
    function anDefaultTicked(i) {
      return AN_FILTERABLE.includes(i.reason) && i.reason !== 'language_review'
        && !(i.reason === 'bilingual' && i.media === 'custom') && !(i.reason === 'garbled' && i.media === 'epub');
    }
    function anStored(key) { try { return JSON.parse(store.get(key, 'null')); } catch (_) { return null; } }
    function anSaveDraft() {
      store.set('aobana_library_draft', JSON.stringify({ generation: anDraftGeneration,
        picked: [...anPicked], unpicked: [...anUnpicked],
        choices: [...anChoice] }));
    }
    function anRestoreDraft(generation) {
      const draft = anStored('aobana_library_draft');
      anChoice.clear();
      anPicked = new Set(anSectionsOf('find:').flatMap(([k, s]) => anDefaultTicked({ media: k.split(':')[1], reason: k.split(':')[2] }) ? s.ids || [] : []));
      anUnpicked = new Set();
      if (!anCanSelect) { anPicked.clear(); anDraftGeneration = generation; return; }
      if (draft && draft.generation === generation) {
        if (Array.isArray(draft.picked)) anPicked = new Set(draft.picked);
        if (Array.isArray(draft.unpicked)) anUnpicked = new Set(draft.unpicked);
        for (const [id, choice] of Array.isArray(draft.choices) ? draft.choices : []) {
          if (choice && typeof choice === 'object' && (choice.all === true || typeof choice.keeper === 'string')) anChoice.set(id, choice);
        }
      }
      anDraftGeneration = generation;
    }
    function anNotice(key) {
      const notice = anStored('aobana_library_notice');
      return notice && notice.key === key ? `<div class="notice ok">${esc(t(notice.key, { n: fmt(notice.n) }))}</div>` : '';
    }
    const AN_REPAIR_REASONS = { 'Native ruby markup in stored text': 'an_repair_native', 'Stored text garbled': 'an_repair_garbled',
      'Stored text differs': 'an_repair_text',
      'No Japanese dialogue': 'an_reason_no_japanese',
      'ASS content named .srt': 'an_repair_ass_srt', 'Dot-millisecond timecodes': 'an_repair_dot_time', 'UTF-16': 'an_repair_encoding', 'CP932': 'an_repair_encoding' };
    function anEncodingError(code) {
      const key = code === 'read_only' ? 'an_encoding_read_only' : 'an_encoding_err_' + code;
      return I18N.ja[key] ? t(key) : '';
    }
    function anRepairReason(reason) {
      return String(reason || '').split('; ').map(part => {
        const key = AN_REPAIR_REASONS[part];
        if (key) return t(key, { e: part });
        if (part.startsWith('Ignored malformed ASS override: ')) return t('an_repair_override', { tag: part.slice(32) });
        const lines = part.match(/^Line count (\d+) -> (\d+)$/);
        if (lines) return t('an_repair_lines', { now: fmt(Number(lines[1])), n: fmt(Number(lines[2])) });
        return part;
      }).join(' · ');
    }
    function anDecisionNotice(key, n, media) {
      const previous = anStored('aobana_library_notice');
      store.set('aobana_library_notice', JSON.stringify({ key, n, at: Date.now() / 1000,
        media: [...new Set([...(previous?.media || []), ...media])] }));
    }
    function anReveal(media, path) {
      if (ON_PHONE || !path || !['subs', 'epub', 'custom'].includes(media)) return '';
      return `<button type="button" class="reveal-btn" data-media="${esc(media)}" data-check="${encodeURIComponent(path)}" onclick="revealInFolder(event, this)" aria-label="${esc(t('reveal'))}" title="${esc(t('reveal'))}">${REVEAL_SVG}</button>`;
    }
    // A list's folder opened in the file manager, by its count; none in a list of
    // several media (the re-check lists), where a folder's name does not say whose it is
    function anRevealFolder(name, folder) {
      const media = /^(?:find|dup|saved):(\w+)/.exec(name)?.[1] || (['pending', 'reindex'].includes(name) ? 'subs' : '');
      if (ON_PHONE || !['subs', 'epub', 'custom'].includes(media)) return '';
      return `<button type="button" class="reveal-btn" data-media="${esc(media)}" data-check-folder="${encodeURIComponent(folder)}" onclick="revealInFolder(event, this)" aria-label="${esc(t('reveal'))}" title="${esc(t('reveal'))}">${REVEAL_SVG}</button>`;
    }
    function anNamed(text, media, path) {
      const icon = anReveal(media, path), end = (text || '').match(/(?:\.[^./\\\s]{1,8}|.)$/u);
      if (!icon || !end) return esc(text) + icon;
      return esc(text.slice(0, end.index)) + `<span class="an-name-end">${esc(end[0])}${icon}</span>`;
    }
    const anInRoot = (root, path) => root ? root.replace(/[\\/]+$/, '') + (root.includes('\\') ? '\\' : '/') + path.replace(/[\\/]/g, root.includes('\\') ? '\\' : '/') : path;
    function anRow(it) {
      if (it.reason === 'duplicate_path') return `<label class="an-row"><span></span><span class="name">${esc(anInRoot(it.root, it.path))}</span><span class="why">${esc(anInRoot(it.first_root, it.path))}</span></label>`;
      const label = it.media === 'epub' && it.title ? `${it.title}${it.author ? ' / ' + it.author : ''} — ${it.path}` : it.path;
      const box = AN_FILTERABLE.includes(it.reason)
        ? `<input type="checkbox" class="an-pick" value="${it.id}" ${anPicked.has(Number(it.id)) ? 'checked' : ''} ${anCanSelect ? '' : 'disabled'}>` : '<span></span>';
      return `<label class="an-row">${box}<span class="name">${anNamed(label, it.media, it.path)}</span><span class="why">${esc(anWhy(it))}</span></label>`;
    }
    function anFilteredRow(f) {
      const evidence = f.language_evidence;
      const language = ['bilingual', 'other_language', 'language_review'].includes(f.reason);
      const detail = language ? `<span class="an-evidence">${evidence ? esc(t('an_why_lang', Object.fromEntries(['lines','ja','zh','en'].map(k => [k, fmt(evidence[k])]))))
        + ' · ' + esc(t('an_evidence_' + f.evidence_state)) + (evidence.check_at ? ' · ' + esc(evidence.check_at) : '') : esc(t('an_evidence_unavailable'))}</span>` : '';
      return `<label class="an-row"><input type="checkbox" class="an-unpick" value="${esc(anSavedKey(f))}" ${anUnpicked.has(anSavedKey(f)) ? 'checked' : ''}>
        <span class="name">${esc(t('an_stage_' + f.media))} · ${f.exists === false ? esc(f.name) + ' ' + esc(t('an_missing')) : anNamed(f.name, f.media, f.path || f.name)}</span>
        <span class="why">${esc(anReason(f.reason, f.media))}${f.keep ? ' · ' + esc(t('an_kept_is', { keep: f.keep.split(/[\\/]/).pop() })) : ''}${detail}</span></label>`;
    }
    function anNote(reason, media) {
      for (const key of [`an_note_${media}_${reason}`, 'an_note_' + reason]) {
        const text = t(key);
        if (text !== key) return `<div class="an-note">${esc(text)}</div>`;
      }
      return '';
    }
    function anRecheckRow(it) {
      const key = anSavedKey(it);
      const counts = it.lines ? ' · ' + t('an_why_lang', { lines: fmt(it.lines), ja: fmt(it.ja), zh: fmt(it.zh), en: fmt(it.en) }) : it.error ? ' · ' + it.error : '';
      return `<label class="an-row"><input type="checkbox" class="an-recheck" value="${esc(key)}" ${anRecheck.has(key) ? 'checked' : ''}>
        <span class="name">${esc(t('an_stage_' + it.media))} · ${anNamed(it.path, it.media, it.path)}</span>
        <span class="why">${esc(t('an_recheck_why', { was: anReason(it.saved, it.media), now: it.now ? anReason(it.now, it.media) : t('an_recheck_clear') }) + counts)}</span></label>`;
    }
    function anSection(units, draw, size, summary, bar = '', after = '', key = '') {
      const sec = Array.isArray(units) ? { units, count: units.length, left: units.reduce((n, u) => n + size(u), 0) }
        : { name: units.name, units: [], count: units.count, left: units.left ?? units.count, ids: units.ids, keys: units.keys };
      const idx = anSections.push(Object.assign(sec, { draw, size, shown: 0, base: 0 })) - 1;
      // A list of the server's opens on its folders, the first 5 drawn with it; a folder opens on its files.
      // A list in one folder is a plain list of its files (check_view.folder_keys).
      if (!Array.isArray(units) && Array.isArray(units.folders) && (units.foldersN ?? units.folders.length) > 1) {
        // A list with Select all gives each folder a box of its own, off when the list's button is
        Object.assign(sec, { folders: units.folders, foldersN: units.foldersN ?? units.folders.length, foldersShown: 0, key,
          pickable: /class="btn an-all"/.test(bar), pickOff: /class="btn an-all"[^>]*disabled/.test(bar) });
        return `<details class="an-section" data-an="${idx}" data-an-key="${esc(key)}"><summary>${summary}</summary>${bar}<div class="an-folders">${anFolderRows(idx, AN_FOLDERS_FIRST)}</div>${after}</details>`;
      }
      return `<details class="an-section" data-an="${idx}" data-an-key="${esc(key)}"><summary>${summary}</summary>${bar}<div class="an-list"></div>${after}</details>`;
    }
    // The next `n` folders of list `idx`, each its own paged section of the list's rows, and 「ほか N フォルダ」 while any is left
    function anFolderRows(idx, n) {
      const sec = anSections[idx], unit = sec.name.startsWith('dup:') ? 'an_folder_groups' : 'an_folder_files';
      let html = '';
      // Two media's folders of one name in a re-check list: the second is keyed as the second
      sec.seen = sec.seen || {};
      for (const [folder, count, start, pickStart = start, pickN = count] of sec.folders.slice(sec.foldersShown, sec.foldersShown + n)) {
        const fidx = anSections.push({ name: sec.name, units: [], count, left: count, base: start, draw: sec.draw, size: () => 1, shown: 0, parent: idx, pickStart, pickN }) - 1;
        const nth = sec.seen[folder] = (sec.seen[folder] || 0) + 1;
        const box = sec.pickable && pickN ? `<input type="checkbox" class="an-fpick" aria-label="${esc(folder || t('an_folder_top'))}" ${sec.pickOff ? 'disabled' : ''}>` : '';
        html += `<details class="an-folder" data-an="${fidx}" data-an-key="${esc(sec.key + '\t' + folder + (nth > 1 ? '\t' + nth : ''))}"><summary>${box}<span class="an-fname">${esc(folder || t('an_folder_top'))}</span><span class="an-fn">${esc(t(unit, { n: fmt(count) }))}${anRevealFolder(sec.name, folder)}</span></summary><div class="an-list"></div></details>`;
      }
      sec.foldersShown = Math.min(sec.folders.length, sec.foldersShown + n);
      const left = sec.foldersN - sec.foldersShown;
      return html + (left ? `<button type="button" class="an-more sidebar-more an-more-folders" data-an-folders="${idx}">${esc(t('an_more_folders', { n: fmt(left) }))}</button>` : '');
    }
    // The folders it drew. A left-out list came with its first folders only: the rest are asked for at its
    // first 「ほか N フォルダ」, once
    async function anMoreFolders(button, n = AN_FOLDERS_MORE) {
      const idx = Number(button.dataset.anFolders), sec = anSections[idx];
      if (!sec?.folders) return [];
      if (sec.folders.length < sec.foldersN) {
        button.disabled = true;
        const res = await fetch('/api/library/analysis/folders?' + anQuery({ section: sec.name })).then(okJson).catch(() => null);
        button.disabled = false;
        if (res?.stale) { loadAnalysis(); return []; }
        if (anSections[idx] !== sec || !button.isConnected) return [];
        anListFailed(button.parentElement, !res);
        if (!Array.isArray(res?.folders)) return [];
        sec.folders = res.folders; sec.foldersN = res.folders.length;
      }
      const list = button.parentElement, before = new Set(list.querySelectorAll(':scope > details.an-folder'));
      button.insertAdjacentHTML('beforebegin', anFolderRows(idx, n));
      const details = button.closest('details.an-section');
      button.remove();
      anFolderBoxes(details);
      return [...list.querySelectorAll(':scope > details.an-folder')].filter(el => !before.has(el));
    }
    function anQuery(extra) {
      return new URLSearchParams({ view: anView, media: anViewMedia, ...extra });
    }
    // A list whose request failed says so at its end, over the button that asks again
    function anListFailed(list, failed) {
      list.querySelector(':scope > .an-failed')?.remove();
      if (!failed) return;
      const line = `<div class="error-text an-failed" role="alert">${esc(t('load_failed'))}</div>`, more = list.querySelector(':scope > .an-more');
      if (more) more.insertAdjacentHTML('beforebegin', line);
      else list.insertAdjacentHTML('beforeend', line);
    }
    async function anDrawMore(details) {
      const idx = Number(details.dataset.an), sec = anSections[idx], list = details.querySelector(':scope > .an-list');
      if (!sec || !list || sec.busy) return;
      if (sec.name && sec.shown >= sec.units.length && sec.units.length < sec.count) {
        sec.busy = true;
        // Only the rows this list still has: a folder of 3 asks for 3, not a page of 200
        const limit = Math.min(200, sec.count - sec.units.length);
        const res = await fetch('/api/library/analysis/page?' + anQuery({ section: sec.name, offset: sec.base + sec.units.length, limit })).then(okJson).catch(() => null);
        sec.busy = false;
        if (anSections[idx] !== sec) return;
        if (!res && !list.querySelector(':scope > .an-more')) list.insertAdjacentHTML('beforeend', anMoreRow(sec));
        anListFailed(list, !res);
        if (!res) return;
        if (res.stale) { loadAnalysis(); return; }
        // A folder's rows end where the next folder's start
        res.rows = res.rows.slice(0, sec.count - sec.units.length);
        if (sec.name.startsWith('dup:')) res.rows.forEach(g => {
          anGroups.set(g.id, g);
          const c = anChoice.get(g.id);
          if (c && !c.all && !(g.members.some(m => m.name === c.keeper) && anCanKeep(g, c.keeper))) anChoice.delete(g.id);
        });
        sec.units.push(...res.rows);
        if (!res.rows.length) sec.count = sec.units.length;
      }
      if (sec.shown >= sec.units.length) return;
      let html = '', rows = 0;
      while (sec.shown < sec.units.length && rows++ < AN_PAGE) {
        const u = sec.units[sec.shown++]; html += sec.draw(u); sec.left -= sec.size(u);
      }
      list.querySelector('.an-more')?.remove();
      list.insertAdjacentHTML('beforeend', html + (sec.shown < sec.count ? anMoreRow(sec) : ''));
      requestAnimationFrame(() => anFitSelects(list));
    }
    const anMoreRow = sec => `<button type="button" class="an-more sidebar-more">${esc(t('sidebar_more', { n: fmt(sec.left) }))}</button>`;
    // Whether a list has none of its rows yet: opening it asks for them, after a request that failed too
    const anUndrawn = d => !anSections[Number(d.dataset.an)]?.shown;
    function wireAnalysis(box) {
      if (box.dataset.wired) return;
      box.dataset.wired = '1';
      // A group's choice: its button opens and closes its menu on every click; a pick, a click
      // elsewhere, Esc, a scroll or a resize closes it. Its words fit the room they have.
      let fitFrame = 0, fitWidth = innerWidth;
      const closeKeeper = () => box.querySelectorAll('.an-keeper-dd.open').forEach(d => anKeeperOpen(d, false));
      // Only a change of width: a phone's address bar showing or hiding is a resize too
      window.addEventListener('resize', () => {
        if (innerWidth === fitWidth) return;
        fitWidth = innerWidth;
        closeKeeper(); cancelAnimationFrame(fitFrame); fitFrame = requestAnimationFrame(() => anFitSelects(box));
      });
      document.addEventListener('scroll', e => { if (!e.target.closest?.('.an-keeper-dd')) closeKeeper(); }, { capture: true, passive: true });
      box.addEventListener('toggle', e => { if (e.target.open && e.target.querySelector('.an-keeper-dd')) requestAnimationFrame(() => anFitSelects(e.target)); }, true);
      box.addEventListener('click', e => {
        const dd = e.target.closest('.an-keeper-dd');
        if (!dd) return;
        // The page's other menus close as on any click elsewhere: this click goes no further
        e.stopPropagation();
        anCloseDots();
        if (typeof setMenu === 'function') setMenu(false);
        const item = e.target.closest('.dd-item');
        if (item) {
          if (item.getAttribute('aria-disabled') === 'true') return;
          anKeeperOpen(dd, false);
          if (!item.classList.contains('selected')) anPickKeeper(dd.dataset.group, item.dataset.value);
          else dd.querySelector('.dd-btn').focus();
        } else if (e.target.closest('.dd-btn')) anKeeperOpen(dd, !dd.classList.contains('open'));
      });
      box.addEventListener('keydown', e => {
        const dd = e.target.closest?.('.an-keeper-dd');
        if (!dd) return;
        const items = anKeeperItems(dd), at = items.indexOf(e.target);
        const go = i => { e.preventDefault(); items[(i + items.length) % items.length]?.focus(); };
        if (e.target.matches('.dd-btn')) {
          if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') return;
          if (!dd.classList.contains('open')) anKeeperOpen(dd, true);
          go(Math.max(0, items.findIndex(i => i.classList.contains('selected'))));
        } else if (at >= 0) {
          if (e.key === 'ArrowDown') go(at + 1);
          else if (e.key === 'ArrowUp') go(at - 1);
          else if (e.key === 'Home') go(0);
          else if (e.key === 'End') go(items.length - 1);
          else if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); e.target.click(); }
          else if (e.key === 'Escape' || e.key === 'Tab') { if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); } anKeeperOpen(dd, false); dd.querySelector('.dd-btn').focus(); }
        }
      });
      // A list opened by hand opens with its first rows: drawn first, then opened. Opened first, it
      // painted empty for a few frames and the button under it jumped down
      box.addEventListener('click', e => {
        // A count with a dot: on a phone a tap shows what it was, and the list stays as it is; with a mouse the
        // hover shows it (app.js, data-tip), so a click opens the list as anywhere else on its row
        const dot = e.target.closest('.an-dot');
        if (dot) { e.preventDefault(); e.stopPropagation(); if (TOUCH_ONLY) anToggleDot(dot); else dot.closest('summary')?.click(); return; }
        // A folder's box ticks its files, its icon opens it in the file manager: the folder stays as it is
        if (e.target.closest('.an-fpick, .reveal-btn')) return;
        const d = e.target.closest('summary')?.parentElement;
        if (!d?.matches('details[data-an]') || d.open) return;
        // The list opens with its files already drawn: its own, or its one open folder's
        const target = d.querySelector(':scope > .an-list') ? d : d.querySelector(':scope > .an-folders > details.an-folder[open]');
        if (!target || !anUndrawn(target)) return;
        e.preventDefault();
        anDrawMore(target).finally(() => { d.open = true; anFitSelects(d); });
      }, true);
      const anEmpty = d => d.matches('details[data-an]') && d.open && d.querySelector(':scope > .an-list') && anUndrawn(d);
      box.addEventListener('toggle', e => {
        const d = e.target;
        if (!d.matches('details[data-an]') || !d.open) return;
        // A folder drawn open waits for its list to open: nothing is asked for a list kept shut
        if (d.parentElement?.closest('details[data-an]')?.open === false) return;
        if (anEmpty(d)) anDrawMore(d);
        for (const f of d.querySelectorAll(':scope > .an-folders > details.an-folder[open]')) if (anEmpty(f)) anDrawMore(f);
      }, true);
      box.addEventListener('scroll', e => {
        const s = e.target;
        if (s.classList?.contains('an-list') && s.scrollTop + s.clientHeight > s.scrollHeight - 400) anDrawMore(s.closest('details'));
      }, { capture: true, passive: true });
      box.addEventListener('click', e => {
        const folders = e.target.closest('.an-more-folders'); if (folders) { anMoreFolders(folders); return; }
        const more = e.target.closest('.an-more'); if (more) anDrawMore(more.closest('details'));
        const apply = e.target.closest('[data-an-apply]'); if (apply) anApplyGroup(apply.dataset.anApply);
        const all = e.target.closest('[data-an-apply-all]'); if (all) anApplyAll(all.dataset.anApplyAll);
      });
      box.addEventListener('change', e => {
        const cb = e.target;
        if (cb.classList.contains('an-fpick')) { anPickFolder(cb); return; }
        if (cb.classList.contains('an-pick')) (cb.checked ? anPicked.add(Number(cb.value)) : anPicked.delete(Number(cb.value)));
        else if (cb.classList.contains('an-unpick')) (cb.checked ? anUnpicked.add(cb.value) : anUnpicked.delete(cb.value));
        else if (cb.classList.contains('an-recheck')) (cb.checked ? anRecheck.add(cb.value) : anRecheck.delete(cb.value));
        else return;
        anSaveDraft(); anSelectLabel(cb.closest('details.an-section')); anSaveButton();
      });
    }
    // One note open at a time; a tap elsewhere or Esc closes it
    function anToggleDot(dot) {
      const on = !dot.classList.contains('on');
      anCloseDots(dot);
      dot.classList.toggle('on', on); dot.setAttribute('aria-expanded', String(on));
    }
    function anCloseDots(except = null) {
      document.querySelectorAll('#an-report .an-dot.on').forEach(d => { if (d !== except) { d.classList.remove('on'); d.setAttribute('aria-expanded', 'false'); } });
    }
    document.addEventListener('click', e => { if (!e.target.closest?.('.an-dot')) anCloseDots(); });
    document.addEventListener('keydown', e => { if (e.key === 'Escape') anCloseDots(); });
    function renderFiltered(saved) {
      const bar = `<div class="btns"><button type="button" class="btn an-all" data-filtered="1" onclick="selectAllSection(this)">${esc(t('an_select_all'))}</button></div>`;
      let html = `<section class="an-part" id="an-saved"><h3>${esc(t('an_filtered_title'))}${anCount(saved.count)}</h3><div class="facts">${esc(t('an_saved_lead'))}</div>`;
      const blocks = [];
      for (const media of ['subs', 'epub', 'custom']) {
        if (!MEDIA_ON[media]) continue;
        const sections = saved.sections.filter(s => s.media === media);
        const reasons = [...AN_ORDER, ...new Set(sections.filter(s => !AN_ORDER.includes(s.reason)).map(s => s.reason))];
        let block = '';
        for (const reason of reasons) {
          const s = sections.find(x => x.reason === reason);
          if (s) block += anSection({ name: s.key, count: s.count, keys: null, folders: s.folders, foldersN: s.folders_n }, anFilteredRow, () => 1,
            anHead(`${esc(t('an_stage_' + media))} · ${esc(anReason(reason, media))}`, s.count), anNote(reason, media) + bar, '', 'saved:' + media + ':' + reason);
        }
        if (block) blocks.push(`<div class="an-rows">${block}</div>`);
      }
      html += blocks.join('');
      return html + `<div class="btns an-after"><button class="btn primary" id="an-restore" onclick="unfilterPicked()" ${anUnpicked.size ? '' : 'disabled'}>${esc(t('an_unfilter'))}</button></div><div id="an-restore-msg">${anNotice('an_unfiltered')}</div></section>`;
    }
    const AN_EQUIVALENT = { subs: 0.9, epub: 0.5, custom: 0.8 };
    function anCanKeep(g, name) {
      return name === g.keeper || g.members.every(m => (g.comparisons?.[name]?.[m.name] ?? 0) >= (AN_EQUIVALENT[g.media] || 1));
    }
    function anNeedsExclusion(g, m, keeper = g.keeper) {
      return m.name !== keeper && (!m.saved || m.saved.reason === 'duplicate' && m.saved.keep !== keeper);
    }
    function anDuplicateChoices() {
      return [...anChoice].flatMap(([id, c]) => {
        const g = anGroups.get(id);
        if (!g) return [c.all ? { group: id, keep_all: true } : { group: id, keeper: c.keeper }];
        if (c.all) return g.members.some(m => m.saved?.reason === 'duplicate') ? [{ group: g.id, keep_all: true }] : [];
        const exclude = g.members.filter(m => anNeedsExclusion(g, m, c.keeper)).map(m => m.name);
        const restore = g.members.some(m => m.name === c.keeper && m.saved?.reason === 'duplicate');
        return exclude.length || restore ? [{ group: g.id, keeper: c.keeper, exclude }] : [];
      });
    }
    function anSaveButton() {
      const save = document.getElementById('an-save');
      const busy = libBusy();
      if (save) save.disabled = busy || !anCanSelect || !anPicked.size && !anDuplicateChoices().length;
      const restore = document.getElementById('an-restore'); if (restore) restore.disabled = busy || !anUnpicked.size;
      for (const [id, dups] of [['an-recheck-include', false], ['an-recheck-keep', false], ['an-recheck-dups-include', true]]) {
        const b = document.getElementById(id);
        if (b) b.disabled = busy || !anRecheckKeys[dups ? 'dups' : 'other'].some(key => anRecheck.has(key));
      }
    }
    function renderAnalysis(d) {
      const box = document.getElementById('an-report'); wireAnalysis(box);
      if (d?.error) { box.innerHTML = `<div class="notice err">${esc(t('lib_error', { e: d.error }))}</div>`; return; }
      const r = d?.report, S = r?.sections || {};
      const generation = JSON.stringify([r?.selection_generation || r?.generation || 'no-report', r?.roots || {}, d?.current_roots || {}, d?.data_dir || '']);
      const same = generation === anDraftGeneration;
      const open = new Set(same ? [...box.querySelectorAll('details[data-an][open]')].map(n => n.dataset.anKey) : []);
      // An open list keeps its height while its rows come again, so what is under it does not jump up and back
      const openHeight = new Map([...box.querySelectorAll('details[data-an][open] > .an-list')].map(n => [n.closest('details').dataset.anKey, n.offsetHeight]));
      // And the folders shown past the first 5 (「ほか N フォルダ」 pressed) are shown again
      const foldersShown = new Map(same ? anSections.filter(x => x.folders && x.foldersShown > AN_FOLDERS_FIRST).map(x => [x.key, x.foldersShown]) : []);
      anChanges = r?.changes || null;
      anReport = r; anView = d?.view || ''; anCanSelect = d?.selection_valid !== false; anOld = !!(r && d?.results_old); anSections = []; anGroups = new Map();
      anFindingsAsked = d?.findings_asked ?? null;
      anRecheckKeys = { dups: S['recheck-dups']?.keys || [], other: S.recheck?.keys || [] };
      const rechecked = new Set([...anRecheckKeys.dups, ...anRecheckKeys.other]);
      anRecheck = new Set([...anRecheck].filter(key => rechecked.has(key)));
      anIdMedia = new Map(anSectionsOf('find:').flatMap(([k, s]) => (s.ids || []).map(id => [id, k.split(':')[1]])));
      anGroupMedia = new Map(anSectionsOf('dup:').flatMap(([k, s]) => s.groups.map(([id]) => [id, k.split(':')[1]])));
      if (generation !== anDraftGeneration) {
        anRestoreDraft(generation);
        anRecheckKeys.dups.forEach(key => anRecheck.add(key));
      }
      anPicked = new Set([...anPicked].filter(id => anIdMedia.has(id)));
      for (const [id, c] of anChoice) if (!anGroupMedia.has(id)) anChoice.delete(id);
      let html = `<section class="an-part" id="an-completed"><h3>${esc(t('an_completed_title'))}</h3>` + anAudiobookBlock(d);
      if (!r) html += `<div class="facts">${esc(t('an_no_completed'))}</div>`;
      else {
        const files = Object.entries(r.summary || {}).reduce((n, [m, s]) => n + (MEDIA_ON[m] ? s.files || 0 : 0), 0);
        html += `<div class="facts">${esc(t('an_summary', { files: fmt(files), when: r.generated_at }))}</div>` + anChangeLine();
        // A media whose folder was not there was not checked: said, not 「0 ファイルを点検」 alone
        for (const [m, s] of Object.entries(r.summary || {})) if (MEDIA_ON[m] && s && s.root_missing)
          html += `<div class="notice warn">${esc(t('an_root_missing', { stage: t('an_stage_' + m) }))}</div>`;
        // A folder the walk could not open: its files were not checked, and the index keeps their lines
        for (const [m, s] of Object.entries(r.summary || {})) if (MEDIA_ON[m] && s && s.unopened?.length)
          html += `<div class="notice warn">${esc(t('an_unopened', { stage: t('an_stage_' + m), folders: s.unopened.join(LANG === 'ja' ? '、' : ', ') }))}</div>`;
        const queued = S.pending?.count || 0, repair = S.reindex?.count || 0, rechecks = rechecked.size;
        if (repair || rechecks) html += `<div class="facts">${esc(t('an_act_lead'))}</div>`;
        const attempt = r.last_attempt;
        // Its time as the report's own (YYYY-MM-DD HH:MM:SS), and its count only once the total was
        // known: stopped while folders were walked it said 「字幕: 193,744/0」
        if (attempt && !attempt.running && (attempt.stopped || attempt.error || !attempt.finished_at)) html += `<div class="notice warn">${esc(t(attempt.total ? 'an_interrupted_snapshot' : 'an_interrupted_early', {
          when: anStamp(attempt.finished_at || attempt.started_at), done: fmt(attempt.done || 0), total: fmt(attempt.total || 0), stage: t('an_stage_' + attempt.stage) }))}</div>`;
        const conversions = attempt?.encoding_results || [];
        if (conversions.length) {
          const converted = conversions.filter(i => i.status === 'converted').length, failed = conversions.filter(i => i.status === 'failed');
          if (converted) html += `<div class="notice ok">${esc(t('an_encoding_result', { n: fmt(converted), dir: d.backups_dir || '' }))}</div>`;
          if (failed.length) html += `<div class="notice warn">${esc(t('an_encoding_failed_count', { f: fmt(failed.length) }))}</div>`
            + `<div class="an-rows">${anSection(failed, i => `<div class="an-row"><span></span><span class="name">${anNamed(i.name, 'subs', i.name)}</span><span class="why">${esc(anEncodingError(i.error))}</span></div>`, () => 1, anHead(esc(t('an_encoding_failures')), failed.length), '', '', 'encoding-failures')}</div>`;
        }
        // The lists above the findings, one bordered block of rows
        let top = '';
        if (queued) top += anSection({ name: 'pending', count: queued, folders: S.pending.folders }, i => `<div class="an-row an-queued"><span></span><span class="name">${anNamed(i.name, 'subs', i.name)}</span><span class="why">${esc(anRepairReason(i.reason))}</span></div>`, () => 1,
          anHead(esc(t('an_pending_name')), queued, 'pending'), `<div class="an-note">${esc(t('an_pending_lead'))}</div>`, '', 'pending');
        if (r.pending_refresh_error) html += `<div class="notice warn">${esc(t('an_apply_failed'))}</div>`;
        if (repair) top += anSection({ name: 'reindex', count: repair, folders: S.reindex.folders }, i => `<div class="an-row"><span></span><span class="name">${anNamed(i.path, 'subs', i.path)}</span><span class="why">${esc(anRepairReason(i.reason))}</span></div>`, () => 1,
          anHead(esc(t('an_repair_name')), repair, 'reindex'), '', `<div class="btns an-after"><button class="btn primary" data-run-lock onclick="repairSubtitles()" ${libBusy() ? 'disabled' : ''}>${esc(t('an_repair'))}</button></div><div class="an-note">${esc(t('an_reindex_notice'))}</div>`, 'reindex');
        const recheckDups = anRecheckKeys.dups.length, recheckOther = anRecheckKeys.other.length;
        if (recheckDups) top += anSection({ name: 'recheck-dups', count: recheckDups, keys: anRecheckKeys.dups, folders: S['recheck-dups'].folders }, anRecheckRow, () => 1,
          anHead(esc(t('an_recheck_dups_name')), recheckDups, 'recheck-dups'),
          `<div class="an-note">${esc(t('an_recheck_dups_lead'))}</div><div class="btns"><button type="button" class="btn an-all" data-recheck="1" onclick="selectAllSection(this)">${esc(t('an_select_all'))}</button></div>`,
          `<div class="btns an-after"><button class="btn primary" id="an-recheck-dups-include" onclick="recheckDecide(false, true)">${esc(t('an_unfilter'))}</button></div><div id="an-recheck-dups-msg">${anNotice('an_recheck_dups_included')}</div>`, 'recheck-dups');
        else html += anNotice('an_recheck_dups_included');
        if (recheckOther) top += anSection({ name: 'recheck', count: recheckOther, keys: anRecheckKeys.other, folders: S.recheck.folders }, anRecheckRow, () => 1,
          anHead(esc(t('an_recheck_name')), recheckOther, 'recheck'),
          `<div class="an-note">${esc(t('an_recheck_lead'))}</div><div class="btns"><button type="button" class="btn an-all" data-recheck="1" onclick="selectAllSection(this)">${esc(t('an_select_all'))}</button></div>`,
          `<div class="btns an-after"><button class="btn primary" id="an-recheck-include" onclick="recheckDecide(false)">${esc(t('an_unfilter'))}</button><button class="btn primary" id="an-recheck-keep" onclick="recheckDecide(true)">${esc(t('an_recheck_keep'))}</button></div><div id="an-recheck-msg">${anNotice('an_recheck_kept')}${anNotice('an_recheck_included')}</div>`, 'recheck');
        if (top) html += `<div class="an-rows">${top}</div>`;
        const blocks = [];
        for (const media of MEDIA_ANALYSED) {
          if (!MEDIA_ON[media]) continue;
          let findings = '', warn = '';
          for (const reason of AN_ORDER) {
            const dups = reason === 'duplicate' && S['dup:' + media], list = S[`find:${media}:${reason}`];
            if (dups) {
              const size = g => g.members.filter(m => anNeedsExclusion(g, m)).length;
              findings += anSection({ name: 'dup:' + media, count: dups.count, left: dups.size, folders: dups.folders }, duplicateGroupHtml, size,
                anHead(`${esc(t('an_stage_' + media))} · ${esc(t('an_reason_duplicate'))}`, dups.size, 'dup:' + media),
                anNote('duplicate', media) + `<div class="btns"><button type="button" class="btn" data-an-apply-all="${media}" ${anCanSelect ? '' : 'disabled'}>${esc(t(anAppliedAll(media) ? 'an_unapply_all' : 'an_apply_all'))}</button></div>`, '', 'find:' + media + ':' + reason);
            } else if (list) {
              const bar = AN_FILTERABLE.includes(reason) ? `<div class="btns"><button type="button" class="btn an-all" onclick="selectAllSection(this)" ${anCanSelect ? '' : 'disabled'}>${esc(t('an_select_all'))}</button></div>` : '';
              const action = reason === 'encoding' && media === 'subs' ? `<div class="btns an-after"><button class="btn primary" data-run-lock onclick="repairEncoding()" ${libBusy() ? 'disabled' : ''}>${esc(t('an_encoding_repair'))}</button></div><div class="an-note">${esc(t('an_encoding_notice', { dir: d.backups_dir || '' }))}</div>`
                : reason === 'audiobook' && media === 'subs' ? anAudiobookAction(d) : '';
              findings += anSection({ name: `find:${media}:${reason}`, count: list.count, ids: list.ids || [], folders: list.folders }, anRow, () => 1, anHead(`${esc(t('an_stage_' + media))} · ${esc(anReason(reason, media))}`, list.count, `find:${media}:${reason}`), anNote(reason, media) + bar, action, 'find:' + media + ':' + reason);
              if (reason === 'duplicate') warn += `<div class="notice warn">${esc(t('an_apply_failed'))}</div>`;
            }
          }
          if (findings) blocks.push(`<div class="an-rows">${findings}</div>${warn}`);
        }
        html += `<div class="an-findings${repair || queued || rechecks ? ' an-after-reindex' : ''}">`
          + (blocks.length ? `<div class="facts">${esc(t('an_completed_lead'))}</div>` : '');
        if (anOld) html += `<div class="notice warn an-old">${esc(t('an_results_old'))}</div>`;
        if (!anCanSelect) html += `<div class="notice warn">${esc(t('an_apply_failed'))}</div>`;
        html += blocks.join('') || `<div class="an-note">${esc(t('an_none'))}</div>`;
        html += `<div class="btns an-after"><button class="btn primary" id="an-save" onclick="filterFlagged()">${esc(t('an_filter'))}</button></div><div id="an-move-msg">${anNotice('an_filtered_done')}</div></div>`;
      }
      box.innerHTML = html + '</section>' + renderFiltered(d?.filtered || { count: 0, sections: [] });
      const more = [...box.querySelectorAll('.an-more-folders')].map(b => {
        const n = foldersShown.get(anSections[Number(b.dataset.anFolders)]?.key);
        return n ? anMoreFolders(b, n - AN_FOLDERS_FIRST) : null;
      });
      const reopen = el => {
        if (!open.has(el.dataset.anKey)) return;
        const list = el.querySelector(':scope > .an-list'), h = openHeight.get(el.dataset.anKey);
        if (list && h) list.style.minHeight = h + 'px';
        el.open = true;
        // A folder kept open in a list kept shut is drawn when its list opens, not now
        if (el.parentElement?.closest('details[data-an]')?.open === false) { if (list) list.style.minHeight = ''; return; }
        if (list) anDrawMore(el).finally(() => { list.style.minHeight = ''; });
      };
      box.querySelectorAll('details[data-an]').forEach(reopen);
      // A left-out list's folders asked for again: those kept open open once drawn
      more.forEach(p => p?.then(added => added.forEach(f => [f, ...f.querySelectorAll('details[data-an]')].forEach(reopen))));
      anSelectLabels(box); anSaveButton(); anSaveDraft();
      anGlance = d || {}; renderCheckGlance();
    }
    function anSectionPicks(details) {
      const sec = details && anSections[Number(details.dataset.an)]; if (!sec) return null;
      if (details.querySelector('.an-all[data-filtered]')) return { ids: sec.keys, set: anUnpicked };
      if (details.querySelector('.an-all[data-recheck]')) return { ids: sec.keys, set: anRecheck };
      return { ids: sec.ids, set: anPicked };
    }
    function anAllTicked(p) { return !!p.ids?.length && p.ids.every(id => p.set.has(id)); }
    function anSelectLabel(details) {
      const btn = details?.querySelector('.an-all'), p = btn && anSectionPicks(details);
      if (p) btn.textContent = t(anAllTicked(p) ? 'an_deselect_all' : 'an_select_all');
      anFolderBoxes(details);
    }
    // A folder's own ticks: its run of its list's ids or keys (library.analysis_summary's folders)
    function anFolderPicks(folder) {
      const fsec = anSections[Number(folder.dataset.an)], details = folder.closest('details.an-section');
      const p = details && anSectionPicks(details);
      if (!fsec || !p) return null;
      return { ids: p.ids && p.ids.slice(fsec.pickStart, fsec.pickStart + fsec.pickN), set: p.set };
    }
    // Each folder's box shows its files: all ticked, some (a dash), or none. A list of left-out files
    // whose names are not asked for yet asks once, when the draft has one of its media ticked.
    function anFolderBoxes(details) {
      const boxes = details?.querySelectorAll(':scope > .an-folders > details.an-folder > summary > .an-fpick');
      if (!boxes?.length) return;
      const sec = anSections[Number(details.dataset.an)];
      if (sec?.keys === null && details.querySelector('.an-all[data-filtered]')) {
        const media = sec.name.split(':')[1];
        if ([...anUnpicked].some(k => k.startsWith(media + '\t'))) anEnsureKeys(details).then(ok => { if (ok) anFolderBoxes(details); });
      }
      boxes.forEach(cb => {
        const p = anFolderPicks(cb.closest('details.an-folder')), n = p?.ids ? p.ids.filter(id => p.set.has(id)).length : 0;
        cb.checked = !!p?.ids?.length && n === p.ids.length;
        cb.indeterminate = n > 0 && n < (p?.ids?.length || 0);
      });
    }
    async function anPickFolder(cb) {
      const folder = cb.closest('details.an-folder'), details = folder.closest('details.an-section');
      if (!await anEnsureKeys(details)) { anFolderBoxes(details); return; }
      const p = anFolderPicks(folder); if (!p?.ids) return;
      const tick = cb.checked; p.ids.forEach(id => (tick ? p.set.add(id) : p.set.delete(id)));
      anSyncBoxes(details); anSelectLabel(details); anSaveButton(); anSaveDraft();
    }
    // A left-out list's names, asked for once (they can be tens of thousands): false when they could not be had
    async function anEnsureKeys(details) {
      const sec = details && anSections[Number(details.dataset.an)];
      if (!sec || sec.keys !== null) return !!sec;
      if (sec.keysAsked) return sec.keysAsked;
      sec.keysAsked = fetch('/api/library/analysis/keys?' + anQuery({ section: sec.name })).then(okJson).catch(() => null).then(res => {
        sec.keysAsked = null;
        if (res?.stale) { loadAnalysis(); return false; }
        if (!res?.keys || anSections[Number(details.dataset.an)] !== sec) return false;
        sec.keys = res.keys;
        return true;
      });
      return sec.keysAsked;
    }
    function anSelectLabels(box) { box.querySelectorAll('details.an-section').forEach(anSelectLabel); }
    function anSyncBoxes(details) {
      details.querySelectorAll('.an-pick').forEach(cb => { cb.checked = anPicked.has(Number(cb.value)); });
      details.querySelectorAll('.an-unpick').forEach(cb => { cb.checked = anUnpicked.has(cb.value); });
      details.querySelectorAll('.an-recheck').forEach(cb => { cb.checked = anRecheck.has(cb.value); });
    }
    async function selectAllSection(btn) {
      const details = btn.closest('.an-section'), sec = details && anSections[Number(details.dataset.an)];
      if (sec && sec.keys === null) {
        btn.disabled = true;
        const ok = await anEnsureKeys(details);
        btn.disabled = false;
        if (!ok) return;
      }
      const p = anSectionPicks(details); if (!p?.ids) return;
      const untick = anAllTicked(p); p.ids.forEach(id => (untick ? p.set.delete(id) : p.set.add(id)));
      anSyncBoxes(details); anSelectLabel(details); anSaveButton(); anSaveDraft();
    }
    // A choice's label in the select: the folders every copy shares left out (the row below names
    // them), then cut to the select's own width, around where the copies differ, so the list it
    // opens stays on screen and still tells them apart. The whole label is the option's tooltip.
    const AN_OPTION_CHARS = 44;
    function anFullLabel(g, m, path = m.path) {
      if (g.media === 'epub' && m.title) return `${m.title}${m.author ? ' / ' + m.author : ''} — ${path}`;
      return m.hints?.services?.length ? `${path} · ${m.hints.services.join(', ')}` : path;
    }
    function anOptionLabels(g) {
      const parts = g.members.map(m => String(m.path || '').split(/[\\/]/));
      let same = 0;
      while (parts.every(p => p.length - 1 > same && p[same] === parts[0][same])) same++;
      const labels = g.members.map((m, i) => anFullLabel(g, m, parts[i].slice(same).join('\\')));
      const all = labels.map(s => [...s]), shortest = Math.min(...all.map(c => c.length));
      let pre = 0, suf = 0;
      if (all.length > 1) {
        while (pre < shortest && all.every(c => c[pre] === all[0][pre])) pre++;
        while (suf < shortest - pre && all.every(c => c[c.length - 1 - suf] === all[0][all[0].length - 1 - suf])) suf++;
      }
      return { pre, suf, labels: new Map(g.members.map((m, i) => [m.name, labels[i]])) };
    }
    function anCutLabel(label, pre, suf, n) {
      const c = [...label];
      if (c.length <= n) return label;
      const differ = c.length - pre - suf;
      let start = Math.max(0, pre - Math.max(4, Math.floor((n - differ) / 2)));
      start = Math.min(start, c.length - n);
      const end = start + n;
      return (start > 0 ? '…' : '') + c.slice(start, end).join('') + (end < c.length ? '…' : '');
    }
    // The group's choice is the app's own dropdown (a button and its menu), not a select: a
    // select stayed lit after a mouse pick and did not always open
    const anMeasure = document.createElement('canvas').getContext('2d');
    function anSetText(el, text) {
      if (el.querySelector(':scope > .lbl')?.dataset.label === text) return;
      el.innerHTML = `<span class="lbl" data-label="${esc(text)}"></span>`;
    }
    // Each text cut to the room it has, around where the copies differ. Every room is read first,
    // then every text written: a read after a write made the browser lay the page out per group.
    function anFitTexts(els) {
      const fits = [];
      for (const el of els) {
        if (!el.offsetParent || !el.clientWidth) continue;
        const cs = getComputedStyle(el);
        fits.push([el, el.clientWidth, `${cs.fontWeight} ${cs.fontSize} ${cs.fontFamily}`]);
      }
      for (const [el, room, font] of fits) {
        const dd = el.closest('.an-keeper-dd');
        anMeasure.font = font;
        const full = el.dataset.full || '', tag = el.dataset.tag ? ' ' + el.dataset.tag : '';
        const pre = Number(dd?.dataset.pre) || 0, suf = Number(dd?.dataset.suf) || 0;
        const fit = n => anMeasure.measureText(anCutLabel(full, pre, suf, n) + tag).width <= room;
        let lo = 4, hi = [...full].length;
        if (fit(hi)) lo = hi;
        else while (lo < hi - 1) { const mid = (lo + hi) >> 1; if (fit(mid)) lo = mid; else hi = mid; }
        anSetText(el, anCutLabel(full, pre, suf, lo) + tag);
      }
    }
    function anFitKeeper(dd) { anFitTexts(dd.querySelectorAll('.an-keeper-text')); }
    // The buttons only: a menu's choices are fitted as it opens
    function anFitSelects(root) { anFitTexts(root.querySelectorAll('.an-keeper-dd > .dd-btn .an-keeper-text')); }
    function anKeeperOpen(dd, open) {
      document.querySelectorAll('.dd.open').forEach(d => { if (d !== dd) { d.classList.remove('open'); d.querySelector('.dd-btn')?.setAttribute('aria-expanded', 'false'); } });
      const btn = dd.querySelector('.dd-btn'), menu = dd.querySelector('.dd-menu');
      dd.classList.toggle('open', open);
      btn.setAttribute('aria-expanded', String(open));
      if (!open) return;
      // The menu sits on the page, the button's width, under it or over it where there is room:
      // inside a list that scrolls it was cut off
      const r = btn.getBoundingClientRect();
      menu.style.width = r.width + 'px';
      menu.style.left = r.left + 'px';
      anFitKeeper(dd);
      // Above it, never under the bar at the top
      const bar = document.querySelector('.topbar')?.getBoundingClientRect().bottom || 0;
      // The screen's own height: a page wider than a phone made innerHeight taller than the screen
      const screenH = window.visualViewport?.height || document.documentElement.clientHeight;
      const below = screenH - r.bottom - 12, above = r.top - bar - 12, h = menu.offsetHeight;
      // As tall as the side it opens on allows, scrolling inside beyond that: never over its button
      const up = h > below && above > below, tall = Math.min(h, Math.max(48, up ? above : below));
      menu.style.maxHeight = tall + 'px';
      menu.style.top = (up ? Math.max(bar + 6, r.top - 6 - tall) : r.bottom + 6) + 'px';
    }
    function anKeeperItems(dd) { return [...dd.querySelectorAll('.dd-item:not([aria-disabled="true"])')]; }
    function anPickKeeper(id, value) {
      if (!value) anChoice.delete(id);
      else anChoice.set(id, value === 'all' ? { all: true, by: 'hand' } : { keeper: value.slice(2), by: 'hand' });
      anSaveDraft(); anRedrawGroups([id]); anSaveButton();
    }
    function duplicateGroupHtml(group) {
      const c = anChoice.get(group.id), keeper = c?.keeper || group.keeper, off = anCanSelect ? '' : 'disabled';
      const short = anOptionLabels(group);
      const choices = [{ value: '', full: t('an_choice_none'), tag: '', on: !c, ok: true },
        ...group.members.map(m => {
          const ok = anCanKeep(group, m.name);
          return { value: 'm:' + m.name, full: short.labels.get(m.name), title: anFullLabel(group, m), ok, on: c?.keeper === m.name,
            tag: m.name === group.keeper ? t('an_recommended_tag') : ok ? '' : t('an_not_same_tag') };
        }),
        ...(c?.all || group.members.some(m => m.saved?.reason === 'duplicate') ? [{ value: 'all', full: t('an_choice_all'), tag: '', on: !!c?.all, ok: true }] : [])];
      const cur = choices.find(o => o.on) || choices[0];
      const text = o => `<span class="an-keeper-text" data-full="${esc(o.full)}" data-tag="${esc(o.tag)}"><span class="lbl" data-label="${esc(anCutLabel(o.full, short.pre, short.suf, AN_OPTION_CHARS) + (o.tag ? ' ' + o.tag : ''))}"></span></span>`;
      const items = choices.map(o => `<div class="dd-item${o.on ? ' selected' : ''}" role="option" tabindex="-1" aria-selected="${o.on}"${o.ok ? '' : ' aria-disabled="true"'} data-value="${esc(o.value)}"${o.title ? ` title="${esc(o.title)}"` : ''}>${text(o)}</div>`).join('');
      const restore = c?.keeper && group.members.some(m => m.name === c.keeper && m.saved?.reason === 'duplicate');
      const rule = t(group.reason === 'subplz' ? 'an_subplz_rule' : group.reason === 'same_bytes' ? 'an_bytes_rule' : group.reason === 'similar_text' ? 'an_custom_near_rule' : group.media === 'custom' ? 'an_custom_rule' : group.media === 'epub' ? 'an_book_rule' : 'an_match_rule');
      let html = `<div class="an-dup-group" data-group="${esc(group.id)}"><div class="an-group-head">`
        // The words beside the dropdown are not a label: a click on them opens nothing
        + `<div class="an-keeper-label"><span>${esc(t('an_keeper'))}</span><div class="dd an-keeper-dd" data-group="${esc(group.id)}" data-pre="${short.pre}" data-suf="${short.suf}">`
        + `<button type="button" class="dd-btn an-keeper" data-group="${esc(group.id)}" aria-haspopup="listbox" aria-expanded="false" aria-label="${esc(t('an_keeper'))}"${cur.title ? ` title="${esc(cur.title)}"` : ''} ${off}>${text(cur)}${CARET}</button>`
        + `<div class="dd-menu" role="listbox">${items}</div></div></div>`
        + `<div class="btns"><button type="button" class="btn" data-an-apply="${esc(group.id)}" ${off}>${esc(t(c?.by === 'apply' ? 'an_unapply' : 'an_apply'))}</button><span class="facts">${esc(rule)}</span></div>`
        + (restore ? `<div class="facts">${esc(t('an_keeper_restore', { name: c.keeper }))}</div>` : '') + '</div>';
      for (const m of group.members) {
        const share = m.name === keeper ? (c ? t('an_kept') : t('an_recommended'))
          : keeper === group.keeper ? t(group.media === 'epub' ? 'an_reciprocal_book' : 'an_reciprocal', { a: Math.round(100 * m.overlap[0]), b: Math.round(100 * m.overlap[1]) })
          : t('an_match_keeper', { pct: Math.round(100 * (group.comparisons?.[keeper]?.[m.name] ?? 0)) });
        const why = [share, c && !c.all && anNeedsExclusion(group, m, keeper) ? t('an_left_out_on_save') : '',
          m.saved ? t('an_saved_exclusion') : '', m.hints?.services?.length ? m.hints.services.join(', ') : ''].filter(Boolean).join(' · ');
        html += `<div class="an-row ${c?.all || m.name === keeper ? 'kept' : ''}"><span></span><span class="name">${anNamed(m.path, group.media, m.path)}</span><span class="why">${esc(why)}</span></div>`;
      }
      return html + '</div>';
    }
    function anListedGroups(media) { return anReport?.sections?.['dup:' + media]?.groups || []; }
    function anAppliedAll(media) {
      return anListedGroups(media).some(([id]) => anChoice.get(id)?.by === 'all');
    }
    function anRedrawGroups(ids) {
      const want = new Set(ids);
      const focused = document.activeElement?.closest?.('.an-keeper-dd')?.dataset.group || null;
      document.querySelectorAll('#an-report .an-dup-group').forEach(el => {
        const g = want.has(el.dataset.group) && anGroups.get(el.dataset.group);
        if (g) el.outerHTML = duplicateGroupHtml(g);
      });
      // One query and one fit for all the groups drawn: Apply all names every listed group
      anFitTexts([...document.querySelectorAll('#an-report .an-keeper-dd')].filter(dd => want.has(dd.dataset.group)).flatMap(dd => [...dd.querySelectorAll('.an-keeper-text')]));
      if (focused && want.has(focused)) document.querySelector(`#an-report .an-keeper[data-group="${CSS.escape(focused)}"]`)?.focus();
      document.querySelectorAll('#an-report [data-an-apply-all]').forEach(b => { b.textContent = t(anAppliedAll(b.dataset.anApplyAll) ? 'an_unapply_all' : 'an_apply_all'); });
    }
    function anApplyGroup(id) {
      const g = anGroups.get(id);
      if (!g || !anCanSelect) return;
      const undo = anChoice.get(id)?.by === 'apply';
      if (undo) anChoice.delete(id); else anChoice.set(id, { keeper: g.keeper, by: 'apply' });
      anSaveDraft(); anRedrawGroups([id]); anSaveButton();
      const btns = document.querySelector(`#an-report .an-dup-group[data-group="${CSS.escape(id)}"] .btns`);
      anActNote(btns, undo ? t('an_unapplied') : t('an_applied', { keep: g.keeper.split(/[\\/]/).pop() }));
    }
    function anApplyAll(media) {
      if (!anCanSelect) return;
      const groups = anListedGroups(media), undo = anAppliedAll(media);
      let n = 0;
      if (undo) groups.forEach(([id]) => { if (anChoice.get(id)?.by === 'all') { anChoice.delete(id); n++; } });
      else groups.forEach(([id, keeper]) => { if (!anChoice.has(id)) { anChoice.set(id, { keeper, by: 'all' }); n++; } });
      anSaveDraft(); anRedrawGroups(groups.map(([id]) => id)); anSaveButton();
      const btns = document.querySelector(`#an-report [data-an-apply-all="${CSS.escape(media)}"]`)?.closest('.btns');
      anActNote(btns, undo ? t('an_unapplied_all', { n: fmt(n) }) : n ? t('an_applied_all', { n: fmt(n) }) : t('an_applied_all_none'));
    }
    // What an Apply or its undo just did, in green under its button: one at a time, gone at the next
    // press or when its list is closed
    function anActNote(btns, text) {
      document.querySelectorAll('#an-report .an-act-note').forEach(el => el.remove());
      if (!btns) return;
      btns.insertAdjacentHTML('afterend', `<div class="notice ok an-act-note" role="status">${esc(text)}</div>`);
    }
    document.addEventListener('toggle', e => {
      if (e.target.matches?.('#an-report details') && !e.target.open) e.target.querySelectorAll('.an-act-note').forEach(el => el.remove());
    }, true);
    // A change the check refused, in words: indexing, no answer from the server, or anything else (a code never shown)
    function anFailed(res) {
      const key = res.error === 'busy' ? 'an_err_busy' : res.error === 'network' ? 'an_err_offline' : 'an_apply_failed';
      return `<div class="notice warn">${esc(t(key))}</div>`;
    }
    function repairSubtitles() {
      return anAct(async () => {
        const res = await apiPost('/api/library/repair', { generation: anReport.generation }).catch(() => ({ error: 'network' }));
        if (res.error) { anMessage(anFailed(res)); return; }
        await loadAnalysis();
      });
    }
    function repairEncoding() {
      return anAct(async () => {
        const res = await apiPost('/api/library/encoding-repair', { generation: anReport.generation }).catch(() => ({ error: 'network' }));
        if (res.error) { anMessage(anFailed(res)); return; }
        renderAnalysisStatus(res.status); if (res.started) pollAnalysis();
      });
    }
    let anAudiobookDone = null;
    function anAudiobookAction(d) {
      const ab = d?.audiobooks || {}, lock = `data-run-lock ${libBusy() ? 'disabled' : ''}`;
      const move = ab.folder ? `<button class="btn primary" ${lock} onclick="moveAudiobooks()">${esc(t('an_audiobook_move'))}</button>` : '';
      const note = !ab.folder ? t(ab.why === 'off' ? 'an_audiobook_off' : 'an_audiobook_no_folder')
        : ab.audio_folder ? t('an_audiobook_move_note_audio', { dir: ab.folder, audio: ab.audio_folder }) : t('an_audiobook_move_note', { dir: ab.folder });
      // Said before the press, in the note's place: on another disk nothing moves, the press lists what to move by hand
      const disk = ab.folder && ab.other_disk ? `<div class="notice warn">${esc(t('an_audiobook_other_disk'))}</div>` : '';
      return `<div class="btns an-after">${move}<button class="btn primary" ${lock} onclick="keepAudiobooks()">${esc(t('an_audiobook_keep'))}</button></div>${disk || `<div class="an-note">${esc(note)}</div>`}<div id="an-audiobook-msg"></div>`;
    }
    function anAudiobookWhy(back, reason) {
      const key = (back ? 'an_audiobook_back_why_' : 'an_audiobook_why_') + reason;
      return I18N.ja[key] ? ' — ' + t(key) : '';
    }
    function anAudiobookBlock(d) {
      return `<div id="an-audiobook-top">${anAudiobookTop(d?.audiobooks)}</div>`;
    }
    function anAudiobookTop(state) {
      const pending = state?.pending, done = anAudiobookDone;
      let html = pending ? `<div class="facts">${esc(t('an_audiobook_moved_line', { n: fmt(pending.count), when: pending.at }))}</div>`
        + `<div class="btns"><button class="btn primary" data-run-lock onclick="moveAudiobooksBack()" ${libBusy() ? 'disabled' : ''}>${esc(t('an_audiobook_back'))}</button></div><div id="an-audiobook-back-msg"></div>` : '';
      if (!done) return html;
      const back = done.op === 'back';
      if (done.op === 'keep') return html + `<div class="notice ok">${esc(t('an_audiobook_kept_done', { n: fmt(done.kept) }))}</div>`;
      if (done.moved || done.audio) {
        const said = [t(back ? 'an_audiobook_back_done' : 'an_audiobook_moved_done', { n: fmt(done.moved), dir: done.dir || '' })];
        if (done.audio) said.push(t(back ? 'an_audiobook_back_audio' : 'an_audiobook_moved_audio', { audio: fmt(done.audio) }));
        said.push(t('an_audiobook_index'));
        html += `<div class="notice ok">${esc(said.join(LANG === 'ja' ? '' : ' '))}</div>`;
      }
      if (done.skipped?.length) html += `<div class="notice warn">${esc(t(back ? 'an_audiobook_back_skipped' : 'an_audiobook_skipped', { n: fmt(done.skipped.length) }))}<ul>`
        + capList(done.skipped.map(s => s.path + anAudiobookWhy(back, s.reason))) + '</ul></div>';
      if (done.by_hand?.length) html += `<div class="notice warn">${esc(t('an_audiobook_by_hand'))}<ul>` + capList(done.by_hand.map(m => `${m.from} → ${m.to}`)) + '</ul></div>';
      return html;
    }
    function anAudiobookFailed(res) {
      const key = res.error === 'off' ? 'an_audiobook_off' : res.error === 'no_folder' ? 'an_audiobook_no_folder' : '';
      return key ? `<div class="notice warn">${esc(t(key))}</div>` : anFailed(res);
    }
    async function audiobookAct(url, op, slot, body = {}) {
      let done = false;
      await anAct(async () => {
        const res = await apiPost(url, body).catch(() => ({ error: 'network' }));
        if (res.error) { anMessage(anAudiobookFailed(res), slot); return; }
        anAudiobookDone = { ...res, op, dir: res.state?.folder || '' };
        done = true;
      });
      if (!done) return;
      const top = document.getElementById('an-audiobook-top');
      if (top && anAudiobookDone.state) top.innerHTML = anAudiobookTop(anAudiobookDone.state);
      if (op === 'keep') await loadAnalysis(); else { await refreshLibrary(); await runAnalysis(true); }
    }
    function moveAudiobooks() { return audiobookAct('/api/library/audiobooks/move', 'move', 'an-audiobook-msg', { generation: anReport.generation }); }
    function keepAudiobooks() { return audiobookAct('/api/library/audiobooks/keep', 'keep', 'an-audiobook-msg', { generation: anReport.generation }); }
    function moveAudiobooksBack() { return audiobookAct('/api/library/audiobooks/move-back', 'back', 'an-audiobook-back-msg'); }
    function anMessage(html, id = 'an-move-msg') {
      for (const slot of html ? [id] : ['an-move-msg', 'an-restore-msg']) { const el = document.getElementById(slot); if (el) el.innerHTML = html; }
    }
    async function anWithProgress(large, request) {
      if (!large) return request;
      const spin = document.querySelector('#lib-analyse .an-busy');
      const note = document.createElement('span'); note.className = 'an-note an-progress';
      let timer = null, done = false;
      const poll = async () => {
        const p = await fetch('/api/library/filter/progress').then(r => r.json()).catch(() => null);
        if (done) return;
        if (p?.running && p.total) {
          const left = p.done ? p.elapsed / p.done * (p.total - p.done) : null;
          note.textContent = [`${fmt(p.done)} / ${fmt(p.total)}`, fmtEta(left, 'filter')].filter(Boolean).join(' · ');
          if (spin?.isConnected && !note.isConnected) spin.after(note);
        }
        timer = setTimeout(poll, 1000);
      };
      timer = setTimeout(poll, 500);
      try { return await request; } finally { done = true; clearTimeout(timer); note.remove(); }
    }
    function filterFlagged() { return anAct(saveFlagged); }
    function unfilterPicked() { return anAct(includePicked); }
    function recheckDecide(keep, dups = false) { return anAct(() => saveRecheck(keep, dups)); }
    async function saveFlagged() {
      const ids = [...anPicked].filter(id => anIdMedia.has(id)), choices = anDuplicateChoices();
      if (!ids.length && !choices.length) return;
      const btn = document.getElementById('an-save'); if (btn) btn.disabled = true;
      const files = ids.length + choices.reduce((n, c) => n + (c.exclude?.length ?? 1), 0);
      const res = await anWithProgress(files > 500, apiPost('/api/library/filter', { ids, choices, generation: anReport.selection_generation || anReport.generation }).catch(() => ({ error: 'network' })));
      if (res.error) {
        const msg = res.error === 'busy' ? t('an_err_busy') : res.error === 'bad_filter_name' ? t('an_err_bad_filter_name') : t('an_apply_failed');
        anMessage(`<div class="notice warn">${esc(msg)}</div>`);
        anSaveButton();
        return;
      }
      anChoice.clear(); anPicked.clear(); anSaveDraft();
      anDecisionNotice('an_filtered_done', res.saved + res.included,
        [...ids.map(id => anIdMedia.get(id)), ...choices.map(c => anGroupMedia.get(c.group))].filter(Boolean));
      await loadAnalysis(); await refreshLibrary();
      // The files whose names the list cannot hold were not left out: named under the button
      const refused = Array.isArray(res.refused) ? res.refused : [];
      if (refused.length) document.getElementById('an-move-msg')?.insertAdjacentHTML('beforeend', `<div class="notice warn">${esc(t('an_err_bad_filter_names', { n: fmt(refused.length) }))}<ul>${refused.slice(0, 100).map(n => `<li>${esc(n)}</li>`).join('')}${refused.length > 100 ? `<li>${esc(t('list_more', { n: fmt(refused.length - 100) }))}</li>` : ''}</ul></div>`);
    }
    async function includePicked() {
      const entries = [...anUnpicked].map(anKeyEntry);
      if (!entries.length) return;
      const btn = document.getElementById('an-restore'); if (btn) btn.disabled = true;
      const res = await apiPost('/api/library/unfilter', { entries }).catch(() => ({ error: 'network' }));
      if (res.error) { anMessage(anFailed(res), 'an-restore-msg'); anSaveButton(); return; }
      anUnpicked.clear(); anSaveDraft(); anDecisionNotice('an_unfiltered', res.unfiltered, entries.map(e => e.media));
      await loadAnalysis(); await refreshLibrary();
    }
    async function saveRecheck(keep, dups) {
      const picked = anRecheckKeys[dups ? 'dups' : 'other'].filter(key => anRecheck.has(key));
      const entries = picked.map(anKeyEntry);
      if (!entries.length) return;
      for (const id of ['an-recheck-include', 'an-recheck-keep', 'an-recheck-dups-include']) { const b = document.getElementById(id); if (b) b.disabled = true; }
      const res = await apiPost(keep ? '/api/library/keep-left-out' : '/api/library/unfilter', { entries }).catch(() => ({ error: 'network' }));
      if (res.error) { anMessage(anFailed(res), dups ? 'an-recheck-dups-msg' : 'an-recheck-msg'); anSaveButton(); return; }
      picked.forEach(key => anRecheck.delete(key));
      anDecisionNotice(keep ? 'an_recheck_kept' : dups ? 'an_recheck_dups_included' : 'an_recheck_included', keep ? res.kept : res.unfiltered, entries.map(e => e.media));
      await loadAnalysis(); if (!keep) await refreshLibrary();
    }
