    async function initCustomBrowser(category, media = 'custom') {
      const at = takeOpenTarget();
      await NAME_READY;
      const path = PARAMS.get('custom_path') ?? category;
      const file = PARAMS.get('custom_file');
      // A file with no folder page (in the Custom folder itself, or alone under its own name) has an empty path:
      // Reading mode knows it by its name in the Media list
      const readFolder = path || category;
      const head = document.getElementById('media-detail');
      const results = document.getElementById('results');
      document.getElementById('media-body').hidden = true;
      head.hidden = false;
      const loading = document.getElementById('main-loading');
      head.after(loading, results);
      results.classList.add('media-reader', 'custom-reader');
      const key = 'aobana_custom:' + mediaUrl();
      let saved = readMediaEntry();
      if (!saved) try { saved = JSON.parse(sessionStorage.getItem(key) || '{}'); } catch (e) {}
      if (!saved || typeof saved !== 'object') saved = {};
      // Opened at a line: the file as it reads, no search or folds from an earlier visit
      if (at || mediaFresh) saved = {};
      // Opened by a click (a part of the path, a row, a tab), not ←, → or Back: the page without its search, at the top
      else if (saved.q && !keepsSearch()) saved = { ...saved, q: '', y: 0, top: null, loaded: 0 };
      const parts = path.split('/').filter(Boolean);
      const parent = file ? (PARAMS.get('custom_return') || path) : parts.slice(0, -1).join('/');
      const up = parent ? customUrl(category, parent) : '/?tab=media&media=' + media;
      const fileName = file ? file.replaceAll('\\', '/').split('/').pop().replace(/\.[^.]+$/, '').replace(/ [0-9a-f]{32}$/, '') : '';
      const crumbs = [{ label: t('media_' + media), href: '/?tab=media&media=' + media },
        ...parts.map((part, i) => ({ label: part, href: customUrl(category, parts.slice(0, i + 1).join('/')) })),
        ...(file ? [{ label: fileName }] : [])];
      const check = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12.5l4.5 4.5L19 7"/></svg>';
      const heading = `<h1>${nameHtml(fileName || parts.at(-1) || category)}</h1>`;
      head.innerHTML = `${mediaPathBar(crumbs, up, revealIconHTML(media, file, file ? '' : path))}
        <div class="media-detail-search custom-toolbar">
          <input id="custom-q" class="folder-filter" type="search" placeholder="${esc(t(file ? 'custom_filter_file' : 'custom_filter'))}" value="${esc(saved.q || '')}" autocomplete="off" spellcheck="false">
          <form id="custom-search" class="media-detail-form" autocomplete="off" hidden>
            <div class="search-input-wrap">
              <input id="custom-cq" class="search-input" type="search" placeholder="${esc(t(file ? 'placeholder_file' : 'placeholder_folder'))}" value="${esc(saved.q || '')}" autocomplete="off" spellcheck="false">
              <span class="search-btn-box"><button type="submit" class="search-btn" aria-label="${esc(t('tab_search'))}"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round"><circle cx="11" cy="11" r="6.5"/><path d="M16 16l4.5 4.5"/></svg></button></span>
            </div>
            <label class="exact-chip" title="${esc(t('exact_title'))}"><input type="checkbox" id="custom-exact" ${saved.exact ? 'checked' : ''}>${check}<span>${esc(t('exact'))}</span></label>
            <label class="exact-chip" title="${esc(t('ruby_only_title'))}"><input type="checkbox" id="custom-ruby-only" ${saved.rubyOnly ? 'checked' : ''}>${check}<span>${esc(t('ruby_only'))}</span></label>
          </form>
          <div id="custom-sort"></div>
          <div class="seg"><button type="button" class="seg-btn" data-custom-mode="title">${esc(t('media_mode_title'))}</button><button type="button" class="seg-btn" data-custom-mode="content">${esc(t('media_mode_content'))}</button></div>
        </div>${heading}`;
      watchDockRow(head.querySelector('.path-bar'), head.querySelector('.media-detail-search'));
      let mode = saved.mode === 'content' ? 'content' : 'title';
      const titleInput = document.getElementById('custom-q');
      const contentInput = document.getElementById('custom-cq');
      // 本文's search is the search bar's chips and words
      let cBar = null;
      const input = { get value() { return mode === 'content' ? (cBar ? cBar.params().q : contentInput?.value || '') : titleInput?.value || ''; } };
      // 完全一致 and ルビのみ as the bar has them now; its hidden checkboxes follow only when it is sent
      const flags = () => {
        if (cBar) { const s = cBar.params(); return { exact: !!s.exact, rubyOnly: !!s.ruby_only }; }
        return { exact: !!document.getElementById('custom-exact')?.checked, rubyOnly: !!document.getElementById('custom-ruby-only')?.checked };
      };
      // A 本文 search on screen: only then does an emptied box load the folder or file again
      let searched = false;
      // What the list on screen was asked with: its later pages ask the same, whatever another tab has set since
      let asked = null;
      let offset = 0, controller = null, generation = 0, timer, scrollTimer, openKept = false;
      let moreLoad = null;
      const loadMore = () => moreLoad || (moreLoad = load(false).finally(() => { moreLoad = null; save(); }));
      const moreObserver = new IntersectionObserver(entries => {
        if (entries.some(e => e.isIntersecting)) { moreObserver.disconnect(); loadMore(); }
      }, { rootMargin: '800px 0px' });
      let partsVary = !file, redrawSort = () => {};
      const sorts = () => CUSTOM_SORTS.filter(v => (partsVary || !v.startsWith('parts')) && !(file && (v === 'read_desc' || isKnownSort(v)))
        && (KNOWN.available || !isKnownSort(v)));
      let fileSort = (file && sorts().includes(saved.sort) && saved.sort) || 'default';
      let pages = null;
      const topLine = () => {
        const probe = Math.max(0, head.querySelector('.path-bar')?.getBoundingClientRect().bottom || 0) + 8;
        for (const el of results.querySelectorAll('.custom-line')) {
          const box = el.getBoundingClientRect();
          if (box.height && box.bottom > probe) return { rowid: el.dataset.rowid, dy: box.top };
        }
        return null;
      };
      const save = (opts = {}) => {
        if (!opts.keepEntryReader && document.documentElement.classList.contains('rm-leaving')) return;
        if (!openKept) {
          const all = [...results.querySelectorAll('details')], here = new Set(all.map(el => el.dataset.group));
          saved.open = [...(saved.open || []).filter(g => !here.has(g)), ...all.filter(el => el.open).map(el => el.dataset.group)];
          saved.shut = [...(saved.shut || []).filter(g => !here.has(g)), ...all.filter(el => !el.open).map(el => el.dataset.group)];
        }
        const open = saved.open || [], shut = saved.shut || [];
        const top = pages && (pages.start > 0 || pages.end < pages.total) ? topLine() : null;
        const { exact, rubyOnly } = flags();
        const reader = opts.keepEntryReader || (typeof rmCurrentRecipe === 'function' ? rmCurrentRecipe() : null);
        const page = { q: input.value, mode, exact, rubyOnly, y: window.scrollY, top, open, shut, loaded: offset, sort: fileSort, reader };
        try { sessionStorage.setItem(key, JSON.stringify(page)); } catch (e) {}
        saveMediaEntry(page);
        store.set(MEDIA_STATE, JSON.stringify({ url: mediaUrl(), open: [], y: window.scrollY }));
      };
      window.customSaveState = save;
      mediaEntryId();
      // Reading mode open when the page was left (a reload, Back, Forward) opens again where it was.
      let readerWasOpen = false;
      try { readerWasOpen = sessionStorage.getItem('aobana_rm_open') === '1'; } catch (e) {}
      const navType = (performance.getEntriesByType && performance.getEntriesByType('navigation')[0] || {}).type;
      const rmJump = typeof takeReadingJump === 'function' ? takeReadingJump(media, readFolder) : null;
      if (rmJump) {
        openReadingMode(rmJump).finally(() => document.documentElement.classList.remove('rm-booting'));
      } else if (saved.reader && (readerWasOpen || navType === 'back_forward') && typeof rmSupportsMedia === 'function' && rmSupportsMedia(saved.reader.media)) {
        openReadingMode({ ...saved.reader, fromRestore: true }).finally(() => document.documentElement.classList.remove('rm-booting'));
      } else {
        document.documentElement.classList.remove('rm-booting');
      }
      // 「読書モード」 for a folder of .txt and .md files, or one such file, as on a book's page. A folder's place
      // is asked for at once, so the button is drawn with its label (続きから読む) rather than changed after.
      const rmEntryReq = !file && typeof rmLoadEntryState === 'function' ? rmLoadEntryState(media, readFolder) : null;
      const showReaderButton = (on, extra) => {
        const allow = on || (typeof rmExtraCustomReadable === 'function' && rmExtraCustomReadable(path, file, extra));
        const row = head.querySelector('.custom-rm-row');
        if (!allow || typeof rmEntryButtonHTML !== 'function') { row?.remove(); return; }
        if (row) return;
        head.querySelector('h1').insertAdjacentHTML('afterend', `<div class="media-detail-meta-row custom-rm-row">${rmEntryButtonHTML(media, readFolder)}</div>`);
        const btn = document.getElementById('rm-entry-btn');
        if (file) btn.dataset.file = file;
        else if (rmEntryReq) rmEntryReq.then(d => rmApplyEntryState(readFolder, d));
      };
      window.addEventListener('pagehide', save);
      document.addEventListener('click', e => { if (e.target.closest('a')) save(); }, true);
      window.addEventListener('scroll', () => { clearTimeout(scrollTimer); scrollTimer = setTimeout(save, 100); }, { passive: true });
      let fileTitle = '';
      const lineHtml = row => {
        const rId = lineId(row.line);
        const item = { ...row, id: rId, media_type: 'custom', title: fileTitle };
        delete item.line_html;
        const saved = savedSentences.some(s => s.id === rId);
        return `<div class="episode-line custom-line${row.gap_before ? ' custom-gap' : ''}" data-rowid="${row.rowid}"><span class="main-sentence">${row.display_line}</span><div class="actions-box"><button class="icon-btn ${saved ? 'star-active' : ''}" onclick="toggleSave('${rId}', this)" data-star="${starKey(item)}" aria-label="${esc(t('sc_save'))}"><span>★</span></button></div></div>`;
      };
      function readerHtml(data, found = false, titled = '') {
        const sections = data.kind === 'txt' ? [{ section_no: null }] : data.sections;
        // A heading with the title filter's text marked, when one is typed
        const headHtml = h => titled ? markTitle(h, titled) : esc(h);
        const sectionHtml = (s, i, rows, withHead = true) => {
          const head = !withHead ? '' : s.heading ? `<h2 class="custom-heading">${headHtml(s.heading)}</h2>` : i ? '<div class="custom-divider"></div>' : '';
          return head + rows.map(lineHtml).join('');
        };
        const units = [];
        let current = null;
        sections.forEach((s, i) => {
          const rows = data.lines.filter(row => row.section_no === s.section_no);
          if (!current || s.heading) {
            current = { heading: s.heading, parts: [] };
            units.push(current);
          }
          current.parts.push({ s, i, rows });
        });
        const whole = data.kind === 'md' && data.fold_lines !== undefined;
        const fold = !found && (whole ? data.fold_lines : data.lines.length) >= 20 && (whole ? data.headed : units.filter(u => u.heading).length) >= 2;
        units.forEach((u, n) => { u.n = n; u.count = u.parts.reduce((sum, p) => sum + p.rows.length, 0); });
        const allOne = whole ? data.all_one : units.every(u => !u.heading || u.count <= 1);
        let shown = units;
        if (found) shown = units.map(u => ({ ...u, parts: u.parts.filter(p => p.rows.length) })).filter(u => u.parts.length);
        if (titled) shown = units.filter(u => u.heading && titleFilterMatch(titleFilterWords(titled), u.heading));
        if (!shown.length) return '';
        const sort = file ? fileSort : 'default', partial = data.total !== undefined && (data.start > 0 || data.end < data.total);
        if (sort !== 'default' && !partial && !found) {
          const key = u => u.parts[0].s.sort_key || '';
          const by = { name: (a, b) => key(a) < key(b) ? -1 : key(a) > key(b) ? 1 : 0,
            lines_desc: (a, b) => b.count - a.count, lines_asc: (a, b) => a.count - b.count }[sort];
          shown = [...shown.filter(u => !u.heading), ...shown.filter(u => u.heading).sort(by)];
        }
        return `<div class="episode-card">${shown.map(u => {
          const flat = u.parts.map(({ s, i, rows }) => sectionHtml(s, i, rows)).join('');
          if (!fold || !u.heading || (u.count === 1 && allOne)) return flat;
          if (!u.count) return `<div class="custom-fold-empty"><span class="media-subfolder-arrow" aria-hidden="true">▸</span><span>${headHtml(u.heading)}</span></div>`;
          const body = u.parts.map(({ s, i, rows }, k) => sectionHtml(s, i, rows, k > 0)).join('');
          return `<details class="media-subfolder custom-fold" data-group="fold:${u.parts[0].s.section_no ?? u.n}"${u.count === 1 ? ' data-open-first' : ''}><summary><span class="media-subfolder-arrow" aria-hidden="true">▸</span><span>${headHtml(u.heading)}</span><span class="media-subfolder-count">${esc(t('stat_lines', { n: fmt(u.count) }))}</span></summary><div class="custom-fold-body">${body}</div></details>`;
        }).join('')}</div>`;
      }
      function restoreFolds(found = false, root = results) {
        const kept = g => saved.open?.includes(g) ? true : saved.shut?.includes(g) || (saved.open && !saved.shut) ? false : null;
        root.querySelectorAll('details').forEach(el => { el.open = found || (kept(el.dataset.group) ?? el.hasAttribute('data-open-first')); el.addEventListener('toggle', save); });
      }
      const searching = gen => {
        stopSearchEta();
        results.querySelector('#custom-more')?.remove();
        const answered = emptyIfSlow(!!results.firstElementChild && loading.style.display !== 'flex', () => gen === generation,
          () => { results.innerHTML = ''; loading.style.display = 'flex'; });
        return () => { answered(); if (gen === generation) loading.style.display = 'none'; };
      };
      let countTimer = null;
      function watchCount(cov, gen) {
        clearTimeout(countTimer);
        if (!cov || cov.ready || !cov.words) return;
        const list = results.querySelector('#custom-list'), text = t(cov.blocked ? 'coverage_wait_' + cov.blocked : 'coverage_counting');
        const head = results.querySelector('.custom-count-wait');
        if (head) head.textContent = text;
        else if (list) list.insertAdjacentHTML('beforebegin', `<div class="media-inner-head custom-count-wait">${esc(text)}</div>`);
        pollActivity();
        countTimer = setTimeout(async () => {
          if (gen !== generation) return;
          const p = new URLSearchParams({ path, q: '', mode: 'title', offset: '0', limit: '1', sort: customSort(), client: clientToken + ':count' });
          let st = null;
          try { st = await fetch(`/api/${media}/folder?` + p).then(okJson); } catch (e) { st = null; }
          if (gen !== generation) return;
          if (st && st.coverage && st.coverage.ready) load().then(save);
          else watchCount(st ? st.coverage : cov, gen);
        }, 1500);
      }
      async function load(reset = true) {
        if (reset) { offset = 0; generation++; if (controller) controller.abort(); }
        const gen = generation;
        controller = new AbortController();
        // 本文 takes the Media list's 本文 sort: in any order but 時系列順 the hits are one list across the folder
        if (reset || !asked) {
          asked = new URLSearchParams({ path, q: input.value.trim(), mode, sort: mode === 'content' ? mediaContentSort() : customSort(), client: clientToken });
          if (mode === 'content' && flags().exact) asked.set('exact', 'on');
          if (mode === 'content' && flags().rubyOnly) asked.set('ruby_only', 'on');
        }
        const p = new URLSearchParams(asked);
        p.set('offset', String(offset));
        searched = mode === 'content' && !!p.get('q');
        const done = reset && mode === 'content' && p.get('q') ? searching(gen) : () => {};
        // Until the first answer (about 1 s on a phone for a big folder), the loading line, not 「これ以上ありません」 over an empty page
        if (reset && !results.firstElementChild && loading.style.display !== 'flex')
          waitHtml(results, `<div class="status-line" style="padding:2em;text-align:center;">${esc(t('loading'))}</div>`);
        try {
          const r = await fetch(`/api/${media}/folder?` + p, { signal: controller.signal });
          if (r.status === 499) return;
          if (!r.ok) throw new Error(await busyAnswer(r) ? 'busy' : 'folder');
          const data = await r.json();
          if (gen !== generation) return;
          if (reset) showReaderButton(!!data.readable, data);
          if (reset && mode !== 'content' && !!data.parts_vary !== partsVary) { partsVary = !!data.parts_vary; redrawSort(); }
          // A title search's files come under their own heading, after the folders, as the Media list's names inside the works
          const filesHead = `<div class="media-inner-head">${esc(t('custom_files_head'))}</div>`;
          const unreadHead = `<div class="media-inner-head">${esc(t('media_unread_head'))}</div>`;
          const html = data.items.map((item, i) => {
            const fileParent = item.shown_in ?? (item.path.split('/').slice(0, -1).join('/') || category);
            const href = customUrl(category, item.type === 'folder' ? item.path : fileParent, item.type === 'folder' ? '' : item.file, path)
              + (item.type === 'hit' ? `&at=${encodeURIComponent(item.rowid)}` : '');
            const title = item.relative_title || (item.type === 'folder' ? item.name : item.title.split('｜').at(-1));
            // A hit has no pill: a 本文 search in Media sorts by time only (MS-2)
            const pills = item.type === 'hit' ? ''
              : item.coverage !== undefined ? coveragePills(item.coverage)
              : (item.type === 'folder' && item.files > 1 ? `<span class="stat-pill secondary">${esc(t('custom_files', { n: fmt(item.files) }))}</span>` : '')
                + `<span class="stat-pill">${esc(t('stat_lines', { n: fmt(item.lines || 0) }))}</span>`;
            const lead = (data.unread_from != null && offset + i === data.unread_from ? unreadHead : '')
              + (data.folders && offset + i === data.folders ? filesHead : '');
            return `${lead}<a class="media-row${item.type === 'hit' ? ' custom-hit' : ''}" href="${esc(href)}" draggable="false"><span class="media-kind custom">${esc(t(item.type === 'folder' ? 'custom_folder' : 'custom_file'))}</span><span class="media-names"><div class="media-name">${mode === 'title' ? markName(title, p.get('q')) : nameHtml(title)}</div>${item.type === 'hit' ? `<div class="main-sentence">${item.display_line}</div>` : ''}</span><span class="media-stats">${pills}</span></a>`;
          }).join('');
          results.querySelector('#custom-more')?.remove();
          let intro = '';
          if (data.page && reset) {
            fileTitle = data.page.title;
            intro = `<div class="custom-intro">${readerHtml(data.page)}</div>`;
          }
          results.classList.toggle('custom-prose', !!data.page);
          if (reset) {
            const found = mode === 'content' && p.get('q');
            const note = found ? readingStarNote(data) : '';
            results.innerHTML = intro + (note ? `<p class="reading-note">${esc(note)}</p>` : '')
              + (html ? `<div class="media-list" id="custom-list">${html}</div>` : intro ? '' : `<div class="status-line">${esc(t(found ? 'no_results' : 'media_none'))}</div>`);
            restoreFolds();
          }
          else results.querySelector('#custom-list')?.insertAdjacentHTML('beforeend', html);
          offset += data.items.length;
          if (reset) watchCount(data.coverage, gen);
          if (data.has_more) {
            const more = document.createElement('div');
            more.id = 'custom-more'; more.className = 'media-more'; more.textContent = t('loading');
            results.append(more);
            moreObserver.observe(more);
          }
        } catch (e) {
          if (e.name !== 'AbortError' && gen === generation) {
            const more = reset ? null : results.querySelector('#custom-more');
            const line = e.message === 'busy' ? busyLine(more ? '1em' : '2em') : `<div class="error-text">${esc(t('load_failed'))}</div>`;
            // A later page that fails keeps the rows above it, and is asked for again while the end is in view
            if (more) {
              more.innerHTML = line;
              setTimeout(() => { if (more.isConnected) moreObserver.observe(more); }, 3000);
            } else results.innerHTML = line;
          }
        }
        finally { done(); }
      }
      async function loadFile(around = '') {
        generation++;
        const gen = generation;
        if (controller) controller.abort();
        controller = new AbortController();
        pages = null;
        const q = input.value.trim();
        const found = !!q && mode === 'content', titled = q && mode === 'title' && titleFilterWords(q).length ? q : '';
        const p = new URLSearchParams({ file, client: clientToken });
        if (found) {
          p.set('q', q);
          if (flags().exact) p.set('exact', 'on');
          if (flags().rubyOnly) p.set('ruby_only', 'on');
        }
        searched = found;
        if (titled) p.set('heading', q);
        if (around) p.set('at', around);
        const done = found || !results.querySelector('.episode-card') ? searching(gen) : () => {};
        try {
          const r = await fetch(`/api/${media}/file?` + p, { signal: controller.signal });
          if (r.status === 499) return;
          if (!r.ok) throw new Error(await busyAnswer(r) ? 'busy' : 'file');
          const data = await r.json();
          if (gen !== generation) return;
          p.delete('at');
          pages = { query: p, found, titled, start: data.start ?? 0, end: data.end ?? data.lines.length, total: data.total ?? data.lines.length };
          results.classList.toggle('custom-prose', data.kind === 'txt' || data.kind === 'md');
          showReaderButton(data.kind === 'txt' || data.kind === 'md');
          fileTitle = data.title;
          const note = found ? readingStarNote(data) : '';
          results.innerHTML = (note ? `<p class="reading-note">${esc(note)}</p>` : '')
            + (readerHtml(data, found, titled) || `<div class="status-line">${esc(t(found ? 'no_results' : 'media_none'))}</div>`);
          if (results.querySelector('.episode-card')) {
            if (pages.start > 0) results.insertAdjacentHTML('afterbegin', '<div class="custom-sentinel-up"></div>');
            if (pages.end < pages.total) results.insertAdjacentHTML('beforeend', '<div class="custom-sentinel"></div>');
          }
          openKept = found;
          restoreFolds(found);
        } catch (e) { if (e.name !== 'AbortError' && gen === generation) results.innerHTML = e.message === 'busy' ? busyLine('2em') : `<div class="error-text">${esc(t('load_failed'))}</div>`; }
        finally { done(); }
      }
      async function loadPage(sentinel, up) {
        const gen = generation, mine = pages;
        const p = new URLSearchParams(mine.query);
        p.set(up ? 'before' : 'offset', String(up ? mine.start : mine.end));
        if (!up) sentinel.innerHTML = `<div class="status-line">${esc(t('loading'))}</div>`;
        try {
          const r = await fetch(`/api/${media}/file?` + p, { signal: controller.signal });
          if (gen !== generation || mine !== pages) return null;
          if (!r.ok) { sentinel.innerHTML = r.status === 499 ? '' : `<div class="error-text">${esc(t('load_failed'))}</div>`; return false; }
          const data = await r.json();
          if (gen !== generation || mine !== pages) return null;
          const card = results.querySelector('.episode-card');
          const box = document.createElement('div');
          box.innerHTML = readerHtml(data, mine.found, mine.titled);
          const added = box.querySelector('.episode-card');
          if (!card || !added) return false;
          restoreFolds(mine.found, added);
          if (up) {
            const keep = card.firstElementChild, before = keep ? keep.getBoundingClientRect().top : 0;
            card.prepend(...added.childNodes);
            if (keep) window.scrollBy(0, keep.getBoundingClientRect().top - before);
            mine.start = data.start;
            if (!mine.start) sentinel.remove();
          } else {
            card.append(...added.childNodes);
            mine.end = data.end;
            if (mine.end >= mine.total) sentinel.remove();
            else sentinel.innerHTML = '';
          }
          return true;
        } catch (e) {
          if (e.name === 'AbortError') return null;
          if (sentinel.isConnected) sentinel.innerHTML = `<div class="error-text">${esc(t('load_failed'))}</div>`;
          return false;
        }
      }
      let paging = false;
      const near = el => {
        if (!el || !el.isConnected) return false;
        const box = el.getBoundingClientRect();
        return box.top < window.innerHeight + 1500 && box.bottom > -1500;
      };
      async function pageIn() {
        if (paging) return;
        paging = true;
        try {
          while (pages) {
            const down = results.querySelector('.custom-sentinel'), up = results.querySelector('.custom-sentinel-up');
            const next = near(down) ? [down, false] : near(up) ? [up, true] : null;
            if (!next || await loadPage(...next) === false) break;
          }
        } finally { paging = false; }
        save();
      }
      const pageObserver = new IntersectionObserver(entries => { if (entries.some(e => e.isIntersecting)) pageIn(); }, { rootMargin: '1500px 0px' });
      const watchPages = () => {
        pageObserver.disconnect();
        results.querySelectorAll('.custom-sentinel, .custom-sentinel-up').forEach(el => pageObserver.observe(el));
      };
      const run = () => (file ? loadFile().then(watchPages) : load()).then(save);
      {
        const buttons = head.querySelectorAll('[data-custom-mode]');
        const active = () => buttons.forEach(b => b.classList.toggle('active', b.dataset.customMode === mode));
        active();
        const form = document.getElementById('custom-search');
        const sortBox = document.getElementById('custom-sort');
        const drawSort = () => makeDropdown(sortBox, {
          options: sorts().map(v => ({ value: v, label: mediaSortLabel(v) })),
          value: sorts().includes(file ? fileSort : customSort()) ? (file ? fileSort : customSort()) : 'default',
          title: t('media_sort_title'), icon: ICON_ROWS,
          onChange: v => { if (file) fileSort = v; else store.set('customSort', v); drawSort(); mediaListTop(); run(); },
        });
        drawSort();
        redrawSort = drawSort;
        const show = () => { titleInput.hidden = mode !== 'title'; form.hidden = mode !== 'content'; sortBox.hidden = mode !== 'title'; fitDockedRow(); };
        show();
        buttons.forEach(b => b.onclick = () => { mode = b.dataset.customMode; active(); show(); (mode === 'title' ? titleInput : contentInput).focus(); run(); });
        [titleInput, contentInput].forEach(el => {
          el.addEventListener('compositionstart', () => { isComposing = true; });
          el.addEventListener('compositionend', () => {
            isComposing = false; justConfirmed = true; setTimeout(() => { justConfirmed = false; }, 60);
            // Chrome sends a confirmed word's input event before compositionend: the filter runs from here
            if (el === titleInput) { clearTimeout(timer); timer = setTimeout(run, 180); }
          });
          el.addEventListener('keydown', e => { if (e.key === 'Enter' && (e.isComposing || isComposing || justConfirmed || e.keyCode === 229)) e.preventDefault(); });
        });
        // The search bar's chips and menu, as on the Search tab: 完全一致 and ルビのみ move into its menu
        cBar = initSearchBar({ form, draft: contentInput, id: 'custom-sb', grey: file ? 'placeholder_file' : 'placeholder_folder', exactEl: document.getElementById('custom-exact'),
          rubyEl: document.getElementById('custom-ruby-only'), mediaRuby: true, noteAfter: head.querySelector('.custom-toolbar') || form,
          start: { q: saved.q || '', exact: !!saved.exact, ruby_only: !!saved.rubyOnly }, submit: () => run() });
        if (cBar) form.classList.add('sb-form');
        // A folder's 本文 sort, the Media list's own; a file's hits stay in the file's order
        if (!file) {
          const cSort = document.createElement('div');
          cSort.id = 'custom-csort'; cSort.className = 'media-csort';
          form.appendChild(cSort);
          // The bar's 完全一致 and ルビのみ go with it, as they stand now
          drawMediaContentSort(cSort, () => { if (input.value.trim()) { cBar?.sync(); run(); } });
          // The row fitted again with its sort in it
          fitDockedRow();
        }
        form.onsubmit = e => { e.preventDefault(); if (isComposing || justConfirmed) return; cBar?.sync(); run(); };
        form.querySelectorAll('input[type=checkbox]').forEach(el => {
          el.closest('.exact-chip').classList.toggle('on', el.checked);
          el.onchange = () => { el.closest('.exact-chip').classList.toggle('on', el.checked); if (contentInput.value.trim()) run(); else save(); };
        });
        // The whole search, chips and all; an emptied box shows the folder again only when a search was on screen
        contentInput.addEventListener('input', () => { titleInput.value = input.value.trim(); if (!input.value.trim() && searched && !isComposing) run(); });
        titleInput.oninput = () => { if (cBar) cBar.set({ q: titleInput.value }); else contentInput.value = titleInput.value; if (!isComposing) { clearTimeout(timer); timer = setTimeout(run, 180); } };
      }
      const aim = at && !at.note && at.rowid ? at.rowid : saved.top?.rowid || '';
      if (file) await loadFile(aim);
      else {
        await load();
        while (offset < (saved.loaded || 0) && results.querySelector('#custom-more')) await loadMore();
      }
      showOpenNote(at, results);
      const target = at && !at.note && at.rowid && results.querySelector(`.custom-line[data-rowid="${CSS.escape(at.rowid)}"]`);
      const back = !at && saved.top && results.querySelector(`.custom-line[data-rowid="${CSS.escape(saved.top.rowid)}"]`);
      if (target) goToTargetLine(target);
      else if (back) window.scrollBy(0, back.getBoundingClientRect().top - saved.top.dy);
      else await new Promise(done => requestAnimationFrame(() => { window.scrollTo(0, saved.y || 0); done(); }));
      if (file) watchPages();
      setTitle(file ? (fileTitle || fileName) : (path || category));
    }
