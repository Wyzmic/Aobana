    const RM_PAGE_GAP = 40;
    const rmState = {
      open: false,
      media: '',
      prefsKey: '',
      folder: '',
      files: [],
      partIndex: 0,
      part: null,
      work: null,
      dir: 'horizontal',
      layout: 'continuous',
      sections: [],
      secCharStarts: [],
      secCharLens: [],
      totalPlainChars: 0,
      secIndex: 0,
      pageIndex: 0,
      pageCount: 1,
      pageW: 0,
      pageH: 0,
      mangaPage: 1,
      mangaZoom: false,
      saveTimer: null,
      chunkGen: 0,
      toastTimer: null,
      touchStart: null,
      fallbackNoticed: false,
      historySession: 0,
      historyDepth: 0,
      partMemory: new Map(),
      // A look from a search card or a manga page label: nothing of the place is saved (rmSaveProgressNow)
      peek: false,
      // The part's text stands on the page, at its place (rmDrawEnd). While it loads or is drawn the
      // screen shows no place, so none is read from it: not saved, not kept for a setting or for Back
      drawn: false,
      drawOpts: null,
      drawWait: null,
      // The place the server has: its save was answered, or a reload found it there (rmPlaceKey)
      savedKey: '',
      // The place last sent (rmSendPlace)
      placeSent: null,
      // Where each step of a jump's history was left (rmPushLinkHistory)
      jumpFrom: {},
    };

    // Another part, or none, is on its way: whoever waited for the last one is told it did not come
    function rmDrawReset() {
      const was = rmState.drawWait;
      let done;
      const promise = new Promise(res => { done = res; });
      rmState.drawn = false;
      rmState.drawOpts = null;
      rmState.drawWait = { promise, done };
      if (was) was.done(false);
    }
    function rmDrawEnd() {
      rmState.drawn = true;
      if (rmState.drawWait) rmState.drawWait.done(true);
    }
    // True once the part is drawn, false when another took its place first. A tab behind another
    // draws a part read in lines only when it is shown
    function rmWhenDrawn() {
      return rmState.drawn ? Promise.resolve(true) : rmState.drawWait ? rmState.drawWait.promise : Promise.resolve(false);
    }

    let rmIgnorePopCount = 0;

    const RM_ANCHOR_WS_RE = /[\s\u3000\u200b]/;
    // A quote's text as the page holds it: a subtitle line's time, which a quote copied with the times shown
    // keeps as [0:04:48] (reader_notes.js rmExtractNodeText), is drawn by CSS and is no letter of the page
    const RM_QUOTE_TS_RE = /\[\d{1,3}:\d{2}:\d{2}\] ?/g;
    function rmQuoteOnPage(quote) {
      return rmState.media === 'subs' ? String(quote || '').replace(RM_QUOTE_TS_RE, '') : String(quote || '');
    }
    const RM_ANCHOR_SKIP_TAGS = new Set(['RT', 'RP', 'SCRIPT', 'STYLE', 'SVG', 'NOSCRIPT']);

    function rmIsLowSurrogate(c) { return c >= 0xdc00 && c <= 0xdfff; }
    function rmCountNonWs(str, limit = str.length) {
      let n = 0;
      for (let i = 0; i < limit && i < str.length; i++) {
        if (!RM_ANCHOR_WS_RE.test(str[i])) n++;
      }
      return n;
    }

    function rmRawIdxFromNonWs(str, targetNonWs) {
      let n = 0;
      for (let i = 0; i < str.length; i++) {
        if (!RM_ANCHOR_WS_RE.test(str[i])) {
          if (n >= targetNonWs) return i;
          n++;
        }
      }
      return Math.max(0, str.length - 1);
    }

    // What the reader's page was found to hold, kept until something in it changes: the footer asks eight times a
    // second of a scroll, and one jump three times. takeRecords says at once what the watcher has not told yet
    let rmNodesKept = new WeakMap();
    const rmNodesChanged = records => { if (records.length) rmNodesKept = new WeakMap(); };
    const rmNodesWatch = typeof MutationObserver === 'function' ? new MutationObserver(rmNodesChanged) : null;

    function rmCollectAnchorNodes(root) {
      const keep = !!(rmNodesWatch && root && root.id === 'rm-epub-root' && root.isConnected);
      if (keep) {
        rmNodesChanged(rmNodesWatch.takeRecords());
        if (rmNodesKept.has(root)) return rmNodesKept.get(root);
      }
      const nodes = [];
      let total = 0;
      if (!root) return { nodes, total };
      const walk = (el) => {
        for (let c = el.firstChild; c; c = c.nextSibling) {
          if (c.nodeType === 3) {
            const txt = c.nodeValue || '';
            const n = rmCountNonWs(txt);
            if (n > 0) {
              nodes.push({ node: c, text: txt, nonWsLen: n, cumStart: total });
              total += n;
            }
          } else if (c.nodeType === 1) {
            if (RM_ANCHOR_SKIP_TAGS.has(c.tagName)) continue;
            if (c.hasAttribute && c.hasAttribute('data-rm-ui')) continue;
            if (c.classList && (c.classList.contains('rm-sent-break') || c.classList.contains('rm-sub-ts') || c.classList.contains('rm-part-nav-end'))) continue;
            walk(c);
          }
        }
      };
      walk(root);
      const found = { nodes, total };
      if (keep) {
        rmNodesWatch.disconnect();
        rmNodesWatch.observe(root, { childList: true, characterData: true, subtree: true, attributes: true, attributeFilter: ['class', 'data-rm-ui'] });
        rmNodesKept = new WeakMap([[root, found]]);
      }
      return found;
    }

    function rmExtractQuoteAt(nodes, startIdx, rawIdx, maxLen = 40) {
      let out = '';
      for (let i = startIdx; i < nodes.length && out.length < maxLen; i++) {
        const chunk = (i === startIdx ? nodes[i].text.slice(rawIdx) : nodes[i].text)
          .replace(/[\r\n\t]+/g, ' ')
          .replace(/\s{2,}/g, ' ');
        out += chunk;
      }
      return rmCutText(out.trim(), maxLen);
    }

    // The first `n` characters of `s`, a letter kept in two halves (𠮟, an emoji) never cut between them: the
    // server refuses half a letter
    function rmCutText(s, n) {
      return s.slice(0, n).replace(/^[\udc00-\udfff]/, '').replace(/[\ud800-\udbff]$/, '');
    }

    // Precompute cumulative non-whitespace plain-text character counts across spine sections so
    // continuous and paginated layouts share one layout-independent 0..N coordinate space.
    function rmBuildPartCharIndex(root) {
      const part = rmState.part;
      if (!part || rmState.media === 'manga') {
        rmState.secCharStarts = [];
        rmState.secCharLens = [];
        rmState.totalPlainChars = 0;
        return;
      }
      if (rmHtmlPart(part)) {
        const starts = [];
        const lens = [];
        let acc = 0;
        if (rmState.layout === 'paginated' && rmState.sections.length) {
          for (let i = 0; i < rmState.sections.length; i++) {
            starts.push(acc);
            const doc = rmParseSafeDoc(rmState.sections[i] || '');
            const n = rmCollectAnchorNodes(doc.body).total;
            lens.push(n);
            acc += n;
          }
        } else if (root) {
          const spines = [...root.querySelectorAll(':scope > section.rm-epub-spine')]
            .filter(sec => (sec.textContent || '').trim() || sec.querySelector('img, svg, hr, table'));
          if (spines.length) {
            for (const sec of spines) {
              starts.push(acc);
              const n = rmCollectAnchorNodes(sec).total;
              lens.push(n);
              acc += n;
            }
          } else {
            starts.push(0);
            acc = rmCollectAnchorNodes(root).total;
            lens.push(acc);
          }
        }
        rmState.secCharStarts = starts;
        rmState.secCharLens = lens;
        rmState.totalPlainChars = acc;
        return;
      }
      const total = root ? rmCollectAnchorNodes(root).total : 0;
      rmState.secCharStarts = [0];
      rmState.secCharLens = [total];
      rmState.totalPlainChars = total;
    }

    function rmAnchorTopPad() {
      const dlg = document.getElementById('reading-mode');
      const bar = document.getElementById('rm-topbar');
      if (dlg && dlg.classList.contains('rm-autohide-pad') && !rmBarHidden && bar) {
        return (bar.offsetHeight || 46) + 8;
      }
      return 8;
    }

    function rmRectInViewport(r, vr, vertical, paginated, topPad) {
      if (!r || r.width < 0.2 || r.height < 0.2) return false;
      if (paginated) {
        const cx = (r.left + r.right) * 0.5;
        const cy = (r.top + r.bottom) * 0.5;
        return cx >= vr.left - 2 && cx <= vr.right + 2 && cy >= vr.top - 2 && cy <= vr.bottom + 2;
      }
      if (vertical) {
        return r.left < vr.right - 2 && r.right > vr.left + 2;
      }
      return r.bottom > vr.top + topPad && r.top < vr.bottom - 2;
    }

    function rmRectBeforeStart(r, vr, vertical, paginated, topPad) {
      if (paginated) {
        return vertical ? (r.bottom < vr.top + 2) : (r.right < vr.left + 2);
      }
      if (vertical) return r.left >= vr.right - 2;
      return r.bottom <= vr.top + topPad;
    }

    function rmReadAnchor() {
      const part = rmState.part;
      const item = rmState.files[rmState.partIndex];
      const file = (part && part.file) || (item && item.file) || '';
      if (!part) return null;
      if (rmState.media === 'manga') {
        const pages = part.pages || [];
        let page = rmState.mangaPage || 1;
        let pageFrac = 0;
        // The room shown before the page, when the screen starts in the gap above it
        let pageGap = 0;
        const mStage = document.getElementById('rm-manga-stage');
        if (mStage && mStage.classList.contains('rm-manga-strip')) {
          const sr = mStage.getBoundingClientRect();
          const els = mStage.querySelectorAll('[data-page]');
          const vText = mStage.classList.contains('rm-manga-vtext');
          for (const el of els) {
            const er = el.getBoundingClientRect();
            if (vText) {
              if (er.left < sr.right - 8) {
                page = parseInt(el.dataset.page || String(page), 10) || page;
                pageFrac = Math.max(0, Math.min(1, (er.right - sr.right) / Math.max(1, er.width)));
                pageGap = Math.max(0, sr.right - er.right);
                break;
              }
              continue;
            }
            if (er.bottom > sr.top + 8) {
              page = parseInt(el.dataset.page || String(page), 10) || page;
              pageFrac = Math.max(0, Math.min(1, (sr.top - er.top) / Math.max(1, er.height)));
              pageGap = Math.max(0, er.top - sr.top);
              break;
            }
          }
        }
        const ratio = pages.length > 1 ? Math.max(0, Math.min(1, (page - 1) / (pages.length - 1))) : 0;
        return {
          file,
          anchor_v: 1,
          char_offset: 0,
          sec_index: 0,
          quote: '',
          scroll_ratio: Number(ratio.toFixed(5)),
          page,
          page_frac: Number(pageFrac.toFixed(5)),
          page_gap: pageGap,
        };
      }
      const sc = rmScrollerEl();
      const root = document.getElementById('rm-epub-root');
      const fallbackRatio = rmReadScrollRatio();
      const baseOff = (rmState.layout === 'paginated' && rmState.secCharStarts[rmState.secIndex]) || 0;
      if (!sc || !root) {
        return {
          file, anchor_v: 1, char_offset: baseOff, sec_index: rmState.secIndex || 0,
          quote: '', scroll_ratio: Number(fallbackRatio.toFixed(5)), page: rmState.pageIndex + 1,
        };
      }
      const { nodes } = rmCollectAnchorNodes(root);
      if (!nodes.length) {
        return {
          file, anchor_v: 1, char_offset: baseOff, sec_index: rmState.secIndex || 0,
          quote: '', scroll_ratio: Number(fallbackRatio.toFixed(5)), page: rmState.pageIndex + 1,
        };
      }
      const vr = sc.getBoundingClientRect();
      const vertical = rmState.dir === 'vertical';
      const paginated = rmState.layout === 'paginated';
      const topPad = (!paginated && !vertical) ? rmAnchorTopPad() : 2;
      const range = document.createRange();

      let startIdx = 0;
      if (nodes.length > 200) {
        let lo = 0, hi = nodes.length - 1;
        while (lo < hi) {
          const mid = (lo + hi) >> 1;
          range.selectNodeContents(nodes[mid].node);
          const mr = range.getBoundingClientRect();
          if (rmRectBeforeStart(mr, vr, vertical, paginated, topPad)) lo = mid + 1;
          else hi = mid;
        }
        startIdx = Math.max(0, lo - 4);
      }

      let hitIdx = -1;
      let hitRaw = 0;
      let straddles = -1;
      for (let i = startIdx; i < nodes.length; i++) {
        const entry = nodes[i];
        range.selectNodeContents(entry.node);
        const nr = range.getBoundingClientRect();
        if (rmRectBeforeStart(nr, vr, vertical, paginated, topPad)) continue;
        const rects = range.getClientRects();
        let anyVis = false;
        for (let k = 0; k < rects.length; k++) {
          if (rmRectInViewport(rects[k], vr, vertical, paginated, topPad)) { anyVis = true; break; }
        }
        if (!anyVis) {
          if (!paginated && (vertical ? nr.right < vr.left : nr.top > vr.bottom)) break;
          if (rects.length && rmRectBeforeStart(rects[0], vr, vertical, paginated, topPad)) straddles = i;
          continue;
        }
        const txt = entry.text;
        let lo = 0, hi = txt.length - 1;
        while (lo < hi) {
          const mid = (lo + hi) >> 1;
          // Skip collapsed whitespace whose zero rect would misplace the binary search, and
          // measure Ext-B kanji or emoji whole, never by one half.
          let probe = mid;
          while (probe <= hi && RM_ANCHOR_WS_RE.test(txt[probe])) probe++;
          if (probe > hi) {
            probe = mid - 1;
            while (probe >= lo && RM_ANCHOR_WS_RE.test(txt[probe])) probe--;
            if (probe < lo) break;
          }
          const at = probe > 0 && rmIsLowSurrogate(txt.charCodeAt(probe)) ? probe - 1 : probe;
          range.setStart(entry.node, at);
          range.setEnd(entry.node, Math.min(txt.length, at + (txt.codePointAt(at) > 0xffff ? 2 : 1)));
          const cr = range.getClientRects()[0] || range.getBoundingClientRect();
          if (!cr || (cr.width < 0.2 && cr.height < 0.2)) { lo = mid + 1; continue; }
          if (rmRectBeforeStart(cr, vr, vertical, paginated, topPad)) lo = Math.max(mid, probe) + 1;
          else hi = Math.min(mid, probe);
        }
        let raw = lo > 0 && rmIsLowSurrogate(txt.charCodeAt(lo)) ? lo - 1 : lo;
        while (raw < txt.length && RM_ANCHOR_WS_RE.test(txt[raw])) raw++;
        if (raw >= txt.length) continue;
        hitIdx = i;
        hitRaw = raw;
        break;
      }

      // No letter on the screen, only a picture: the place is the last letter before it (the first
      // after it where none stands before), and `past` how the picture lies from there: in page view
      // the pages from the letter's page to this one, in a scroll the side it is on
      let past = 0;
      if (hitIdx < 0) {
        const lastBefore = i => {
          const { node, text } = nodes[i];
          for (let k = text.length - 1; k >= 0; k--) {
            if (RM_ANCHOR_WS_RE.test(text[k]) || rmIsLowSurrogate(text.charCodeAt(k))) continue;
            range.setStart(node, k);
            range.setEnd(node, Math.min(text.length, k + (text.codePointAt(k) > 0xffff ? 2 : 1)));
            const r = range.getClientRects()[0];
            if (r && (r.width >= 0.2 || r.height >= 0.2) && rmRectBeforeStart(r, vr, vertical, paginated, topPad)) return k;
          }
          return -1;
        };
        for (let i = straddles >= 0 ? straddles : nodes.length - 1; i >= 0; i--) {
          range.selectNodeContents(nodes[i].node);
          const nr = range.getBoundingClientRect();
          if (nr.width < 0.2 && nr.height < 0.2) continue;
          if (i !== straddles && !rmRectBeforeStart(nr, vr, vertical, paginated, topPad)) continue;
          const k = lastBefore(i);
          if (k >= 0) { hitIdx = i; hitRaw = k; past = 1; break; }
        }
        if (hitIdx < 0) {
          hitIdx = 0;
          hitRaw = rmRawIdxFromNonWs(nodes[0].text, 0);
          past = -1;
        }
        if (paginated) {
          range.setStart(nodes[hitIdx].node, hitRaw);
          range.setEnd(nodes[hitIdx].node, Math.min(nodes[hitIdx].text.length, hitRaw + 1));
          const r = range.getClientRects()[0] || range.getBoundingClientRect();
          const stride = Math.max(1, (vertical ? rmState.pageH : rmState.pageW) + RM_PAGE_GAP);
          const mid = vertical ? (r.top + r.bottom) / 2 - vr.top : (r.left + r.right) / 2 - vr.left;
          past = -Math.floor((mid + RM_PAGE_GAP / 2) / stride) || past;
        }
      }

      const hitEntry = nodes[hitIdx];
      const localNonWs = rmCountNonWs(hitEntry.text, hitRaw);
      const charOffset = baseOff + hitEntry.cumStart + localNonWs;
      const total = rmState.totalPlainChars || (part.char_count || 0);
      const ratio = total > 0 ? Math.max(0, Math.min(1, charOffset / total)) : fallbackRatio;
      const quote = rmExtractQuoteAt(nodes, hitIdx, hitRaw, 40);
      // In a scrolled layout the anchor also keeps how far its character sat from the leading edge,
      // so a return lands on the same pixel, not a column or line away.
      let edge = null;
      if (!paginated) {
        range.setStart(hitEntry.node, hitRaw);
        range.setEnd(hitEntry.node, Math.min(hitEntry.text.length, hitRaw + 1));
        const hr = range.getBoundingClientRect();
        if (hr.width > 0 || hr.height > 0) edge = Number((vertical ? vr.right - hr.right : hr.top - vr.top).toFixed(1));
      }
      let secIdx = rmState.secIndex || 0;
      if (!paginated && rmState.secCharStarts.length > 1) {
        for (let s = rmState.secCharStarts.length - 1; s >= 0; s--) {
          if (charOffset >= rmState.secCharStarts[s]) { secIdx = s; break; }
        }
      }
      return {
        file,
        anchor_v: 1,
        char_offset: charOffset,
        sec_index: secIdx,
        quote,
        scroll_ratio: Number(ratio.toFixed(5)),
        page: rmState.pageIndex + 1,
        ...(edge != null ? { edge } : {}),
        ...(past ? { past } : {}),
      };
    }

    // A place on a picture (rmReadAnchor's `past`): from its letter's page on to the picture's, as
    // long as no page on the way holds text, which another layout could put there
    function rmStepPast(anchor) {
      const step = Math.sign(anchor.past || 0);
      for (let k = Math.min(20, Math.abs(anchor.past || 0)); k > 0; k--) {
        const from = rmState.pageIndex, to = from + step;
        if (to < 0 || to >= rmState.pageCount) return;
        rmApplyPaginatedOffset(to);
        const a = rmReadAnchor();
        if (!a || !a.past) { rmApplyPaginatedOffset(from); return; }
      }
    }

    function rmLocateAnchorOffset(root, localTarget, quote) {
      const { nodes, total } = rmCollectAnchorNodes(root);
      if (!nodes.length) return null;
      const clamped = Math.max(0, Math.min(Math.max(0, total - 1), localTarget || 0));
      let lo = 0, hi = nodes.length - 1;
      while (lo < hi) {
        const mid = (lo + hi + 1) >> 1;
        if (nodes[mid].cumStart <= clamped) lo = mid;
        else hi = mid - 1;
      }
      let entry = nodes[lo];
      let rawIdx = rmRawIdxFromNonWs(entry.text, clamped - entry.cumStart);

      // The kept words are elsewhere (the text was edited): all of them, else their first twelve, and of
      // several hits the one nearest to the old place; within 1,000 letters before anywhere
      const qClean = (quote || '').replace(/[\s\u3000\u200b]+/g, '');
      if (qClean.length >= 6) {
        const probe = rmExtractQuoteAt(nodes, lo, rawIdx, qClean.length + 24).replace(/[\s\u3000\u200b]+/g, '');
        const head = qClean.slice(0, 12);
        if (!probe.startsWith(qClean)) {
          const allNonWs = nodes.map(e => e.text.replace(/[\s\u3000\u200b]+/g, '')).join('');
          const nearest = (words, reach) => {
            const before = allNonWs.lastIndexOf(words, clamped), after = allNonWs.indexOf(words, clamped);
            const at = before < 0 ? after : after < 0 || clamped - before <= after - clamped ? before : after;
            return at >= 0 && Math.abs(at - clamped) <= reach ? at : -1;
          };
          let found = nearest(qClean, 1000);
          if (found < 0 && !probe.startsWith(head)) {
            found = nearest(head, 1000);
            if (found < 0) found = nearest(qClean, Infinity);
            if (found < 0) found = nearest(head, Infinity);
          }
          if (found >= 0) {
            let a = 0, b = nodes.length - 1;
            while (a < b) {
              const m = (a + b + 1) >> 1;
              if (nodes[m].cumStart <= found) a = m;
              else b = m - 1;
            }
            entry = nodes[a];
            rawIdx = rmRawIdxFromNonWs(entry.text, found - entry.cumStart);
          }
        }
      }
      return { node: entry.node, rawIdx };
    }

    // The loaded part's text as anchors count it: no spaces, no furigana, every section in order
    function rmPartPlainText() {
      const strip = s => (s || '').replace(/[\s　​]+/g, '');
      if (rmHtmlPart(rmState.part) && rmState.layout === 'paginated' && rmState.sections.length) {
        return rmState.sections.map(html => rmCollectAnchorNodes(rmParseSafeDoc(html || '').body).nodes.map(n => strip(n.text)).join('')).join('');
      }
      return rmCollectAnchorNodes(document.getElementById('rm-epub-root')).nodes.map(n => strip(n.text)).join('');
    }

    function rmAnchorAtOffset(at, all, len = 40) {
      const starts = rmState.secCharStarts || [];
      let sec = 0;
      for (let s = starts.length - 1; s >= 0; s--) if (at >= starts[s]) { sec = s; break; }
      return { file: rmState.part.file, anchor_v: 1, char_offset: at, sec_index: sec, quote: all.slice(at, at + Math.max(len, 24)),
        scroll_ratio: all.length ? at / all.length : 0, page: 1 };
    }

    // A card's line in the loaded part, found by its text (Open in Reading mode). The index
    // normalizes a line's text, so a line not found whole is found by a piece of 8 characters.
    // nth: which copy, where the part has the line more than once (the work's search)
    function rmTextAnchor(text, nth = 0) {
      const needle = (text || '').replace(/[\s　​]+/g, '');
      const all = rmPartPlainText();
      let at = needle.length >= 2 ? all.indexOf(needle) : -1;
      for (let k = 0; at >= 0 && k < nth; k++) {
        const next = all.indexOf(needle, at + needle.length);
        if (next < 0) break;
        at = next;
      }
      for (let i = 0; at < 0 && i + 8 <= needle.length; i += 4) {
        const k = all.indexOf(needle.slice(i, i + 8));
        if (k >= 0) at = Math.max(0, k - i);
      }
      if (at < 0) { rmState.textMissed = true; return null; }
      return rmAnchorAtOffset(at, all);
    }

    function rmAnchorTargetSection(anchor) {
      const count = Math.max(1, rmState.sections.length);
      if (count <= 1) return 0;
      const off = Math.max(0, anchor.char_offset || 0);
      if (rmState.secCharStarts.length === count) {
        if (typeof anchor.sec_index === 'number' && anchor.sec_index >= 0 && anchor.sec_index < count) {
          const s0 = rmState.secCharStarts[anchor.sec_index];
          const l0 = rmState.secCharLens[anchor.sec_index] || 0;
          if (l0 === 0 && off === s0) return anchor.sec_index;
          if (off >= s0 && off < s0 + l0) return anchor.sec_index;
        }
        for (let s = count - 1; s >= 0; s--) {
          if (off >= rmState.secCharStarts[s] && (rmState.secCharLens[s] > 0 || s === 0)) return s;
        }
      }
      if (typeof anchor.sec_index === 'number' && anchor.sec_index >= 0 && anchor.sec_index < count) {
        return anchor.sec_index;
      }
      return rmRatioToSection(anchor.scroll_ratio || 0, count).secIndex;
    }

    // A relayout (resize, a setting, a font or image load) lands on the page or scroll position that
    // holds the anchor. Reading a new anchor from that landing would start at the page's first
    // character, earlier than the old one, so every further relayout crept back a page. The landed
    // anchor is kept until the reader moves.
    let rmLanded = null;
    function rmPositionKey() {
      if (!rmState.part) return '';
      const base = `${rmState.part.file || ''}|${rmState.media}|${rmState.dir}|${rmState.layout}`;
      if (rmState.media === 'manga') {
        const mStage = document.getElementById('rm-manga-stage');
        const strip = mStage && mStage.classList.contains('rm-manga-strip');
        return `${base}|${rmState.mangaPage || 0}|${strip ? Math.round(mStage.classList.contains('rm-manga-vtext') ? mStage.scrollLeft : mStage.scrollTop) : ''}`;
      }
      if (rmState.layout === 'paginated') return `${base}|${rmState.secIndex || 0}|${rmState.pageIndex || 0}`;
      const sc = rmScrollerEl();
      if (!sc) return base;
      return `${base}|${Math.round(rmState.dir === 'vertical' ? rmGetRtlDist(sc) : sc.scrollTop)}`;
    }
    // A page in page view is read from its first character, so that character is the page's
    // landing: a setting changed after a page turn keeps it, as one changed after a landing does.
    function rmLayoutAnchor() {
      if (rmLanded && rmLanded.key === rmPositionKey()) return rmLanded.anchor;
      const a = rmReadAnchor();
      rmLanded = (a && a.anchor_v && rmState.layout === 'paginated' && rmState.media !== 'manga')
        ? { anchor: a, key: rmPositionKey() }
        : null;
      return a;
    }

    // A window resize reflows the text before the first resize event arrives, so the place is read
    // when the reader comes to rest (a page turn, a scroll that stops, a relayout) and a resize
    // starts from that. It is replaced only when the position has moved since it was taken.
    let rmRestSnap = null;
    let rmRestSnapTimer = null;
    function rmBaseKey() {
      if (!rmState.part) return '';
      return `${rmState.part.file || ''}|${rmState.media}|${rmState.dir}|${rmState.layout}|${rmState.secIndex || 0}`;
    }
    function rmNoteRest(anchor) {
      rmRestSnap = anchor ? { anchor, key: rmPositionKey(), base: rmBaseKey() } : null;
    }
    function rmScheduleRestSnap() {
      clearTimeout(rmRestSnapTimer);
      rmRestSnapTimer = setTimeout(() => {
        rmRestSnapTimer = null;
        if (!rmState.part || !isReadingModeOpen() || rmResizeTimer) return;
        if (rmRestSnap && rmRestSnap.key === rmPositionKey() && rmRestSnap.base === rmBaseKey()) return;
        rmNoteRest(rmLayoutAnchor());
      }, 120);
    }
    function rmResizeStartAnchor() {
      if (rmRestSnap && !rmRestSnapTimer && rmRestSnap.base === rmBaseKey()) return rmRestSnap.anchor;
      return rmLayoutAnchor();
    }

    // Whether the place still stands where it was in scroll view: a window that only got taller moved no
    // line, and putting it back would tidy the line cut by the edge and so move the text
    function rmPlaceHeld(anchor) {
      if (!anchor || rmState.media === 'manga' || rmState.layout === 'paginated' || anchor.center) return false;
      const now = rmReadAnchor();
      return !!now && now.file === anchor.file && now.char_offset === anchor.char_offset && !now.past === !anchor.past
        && typeof now.edge === 'number' && typeof anchor.edge === 'number' && Math.abs(now.edge - anchor.edge) < 1;
    }

    // A page is read from its top. When a new anchor (a place saved on another screen, the top of
    // scroll view, a jump) lands below its page's first character, that character is kept instead:
    // keeping the anchor would put it at the top of the next layout and the text above it on the
    // page before, which looks like a page turned by itself. An anchor kept from the last landing
    // stays, so a setting turned off and on again comes back to the same page. The place scroll view
    // had is kept beside it until the reader moves, so going back to scroll view returns to it.
    function rmRestoreAnchor(anchor) {
      const chained = !!(rmLanded && rmLanded.anchor === anchor);
      const origin = chained ? rmLanded.origin : null;
      if (origin && rmState.layout !== 'paginated' && origin.file === anchor.file) anchor = origin;
      const ok = rmRestoreAnchorAt(anchor);
      let kept = (ok && anchor && anchor.anchor_v) ? anchor : null;
      let keepOrigin = null;
      if (kept && rmState.layout === 'paginated' && rmState.media !== 'manga') {
        if (!chained) {
          const top = rmReadAnchor();
          if (top && top.anchor_v && top.file === kept.file && kept.char_offset > top.char_offset) { keepOrigin = kept; kept = top; }
        } else {
          keepOrigin = origin;
        }
      }
      rmLanded = kept ? { anchor: kept, key: rmPositionKey(), origin: keepOrigin } : null;
      return ok;
    }

    // The page of the shown section that holds the anchor's character under the current layout.
    // Strict: -1 when the character is in another section; otherwise the nearest page.
    function rmAnchorPageInSection(anchor, root, strict = false) {
      if (!anchor || !root || rmState.layout !== 'paginated') return -1;
      const baseOff = rmState.secCharStarts[rmState.secIndex] || 0;
      const secLen = rmState.secCharLens[rmState.secIndex];
      const local = (anchor.char_offset || 0) - baseOff;
      if (strict && (local < 0 || (rmState.sections.length > 1 && secLen != null && local >= Math.max(1, secLen)))) return -1;
      const local0 = Math.max(0, local);
      const loc = rmLocateAnchorOffset(root, local0, anchor.quote);
      if (!loc) return -1;
      const prevT = root.style.transform;
      root.style.transform = '';
      const range = document.createRange();
      const chLen = loc.node.nodeValue.codePointAt(loc.rawIdx) > 0xffff ? 2 : 1;
      range.setStart(loc.node, loc.rawIdx);
      range.setEnd(loc.node, Math.min(loc.node.nodeValue.length, loc.rawIdx + chLen));
      const cr = range.getClientRects()[0] || range.getBoundingClientRect();
      const rr = root.getBoundingClientRect();
      root.style.transform = prevT;
      const vertical = rmState.dir === 'vertical';
      const stride = Math.max(1, (vertical ? rmState.pageH : rmState.pageW) + RM_PAGE_GAP);
      const axis = vertical ? ((cr.top + cr.bottom) * 0.5 - rr.top) : ((cr.left + cr.right) * 0.5 - rr.left);
      return Math.max(0, Math.min(rmState.pageCount - 1, Math.floor((axis + RM_PAGE_GAP * 0.5) / stride)));
    }

    function rmRestoreAnchorAt(anchor) {
      if (!anchor || !rmState.part) return false;
      if (rmState.media === 'manga') {
        const pno = Math.max(1, Math.min((rmState.part.pages || []).length || 1, anchor.page || 1));
        const mStage = document.getElementById('rm-manga-stage');
        if (mStage && mStage.classList.contains('rm-manga-strip')) {
          const el = mStage.querySelector(`[data-page="${pno}"]`);
          if (el) {
            rmBarIgnoreScrollUntil = Date.now() + 200;
            if (mStage.classList.contains('rm-manga-vtext') && typeof rmMangaScrollToCard === 'function') {
              rmMangaScrollToCard(mStage, el, anchor.page_frac || 0, anchor.page_gap || 0);
            } else {
              const targetTop = el.offsetTop + Math.round((anchor.page_frac || 0) * el.offsetHeight - (anchor.page_gap || 0));
              mStage.scrollTop = Math.max(0, targetTop);
              rmBarLastPos = mStage.scrollTop;
            }
          }
          rmState.mangaPage = pno;
          rmUpdateProgressUI();
          return true;
        }
        if (typeof rmGoMangaPage === 'function') rmGoMangaPage(pno);
        return true;
      }
      if (!anchor.anchor_v) {
        rmRestoreScrollRatio(anchor.scroll_ratio || 0);
        return true;
      }
      const sc = rmScrollerEl();
      const root = document.getElementById('rm-epub-root');
      if (!sc || !root) return false;
      if (rmState.totalPlainChars <= 0) {
        if (rmState.layout === 'paginated' && rmState.sections.length > 1 && typeof anchor.sec_index === 'number') {
          const sIdx = Math.max(0, Math.min(rmState.sections.length - 1, anchor.sec_index));
          if (sIdx !== rmState.secIndex) rmRenderPaginatedSection(sIdx, { inSecRatio: 0 });
          else rmApplyPaginatedOffset(0);
          return true;
        }
        rmRestoreScrollRatio(anchor.scroll_ratio || 0);
        return true;
      }

      if (rmState.layout === 'paginated') {
        const targetSec = rmAnchorTargetSection(anchor);
        if (rmState.sections.length > 1 && targetSec !== rmState.secIndex) {
          rmRenderPaginatedSection(targetSec, { skipOffset: true });
        }
        const activeRoot = document.getElementById('rm-epub-root');
        const activeSc = rmScrollerEl();
        if (!activeRoot || !activeSc) return false;
        rmApplyPaginatedOffset(Math.max(0, rmAnchorPageInSection(anchor, activeRoot)));
        // Verify the anchored character sits inside the rendered page viewport; adjust by a page
        // if fractional column rounding ever placed it just outside.
        const baseOff = rmState.secCharStarts[rmState.secIndex] || 0;
        const loc = rmLocateAnchorOffset(activeRoot, Math.max(0, (anchor.char_offset || 0) - baseOff), anchor.quote);
        if (loc) {
          const vertical = rmState.dir === 'vertical';
          const range = document.createRange();
          const chLen = loc.node.nodeValue.codePointAt(loc.rawIdx) > 0xffff ? 2 : 1;
          range.setStart(loc.node, loc.rawIdx);
          range.setEnd(loc.node, Math.min(loc.node.nodeValue.length, loc.rawIdx + chLen));
          for (let i = 0; i < 3; i++) {
            const cr = range.getClientRects()[0] || range.getBoundingClientRect();
            if (!cr || (cr.width < 0.2 && cr.height < 0.2)) break;
            const vr = activeSc.getBoundingClientRect();
            const mid = vertical ? (cr.top + cr.bottom) * 0.5 : (cr.left + cr.right) * 0.5;
            const step = mid > (vertical ? vr.bottom : vr.right) ? 1 : (mid < (vertical ? vr.top : vr.left) ? -1 : 0);
            const nxt = rmState.pageIndex + step;
            if (!step || nxt < 0 || nxt >= rmState.pageCount) break;
            rmApplyPaginatedOffset(nxt);
          }
        }
        if (anchor.past) rmStepPast(anchor);
        return true;
      }

      const loc = rmLocateAnchorOffset(root, anchor.char_offset || 0, anchor.quote);
      if (!loc) {
        rmRestoreScrollRatio(anchor.scroll_ratio || 0);
        return true;
      }
      const range = document.createRange();
      range.setStart(loc.node, loc.rawIdx);
      range.setEnd(loc.node, Math.min(loc.node.nodeValue.length, loc.rawIdx + 1));
      const cr = range.getBoundingClientRect();
      const vr = sc.getBoundingClientRect();
      rmBarIgnoreScrollUntil = Date.now() + 200;
      // The kept distance from the edge never puts the character past the edge or under the top
      // bar: a glyph that changed size, or a distance taken in the other writing direction or before
      // the bar began to cover the text, would otherwise hide the place it keeps.
      // A sentence jumped to (anchor.center) is put mid-screen, below the top bar; near the part's
      // start or end the scroll stops where it can, the sentence as near the middle as it goes.
      const edge = typeof anchor.edge === 'number' ? anchor.edge : null;
      // A picture that filled the screen: its letter goes back as far off the screen as it was,
      // unless this layout shows text there. A letter low on the screen under a picture likewise, as long
      // as it is still the first one shown
      const far = edge !== null && edge > (rmState.dir === 'vertical' ? vr.width : vr.height) * 0.5;
      if ((anchor.past || far) && edge !== null && !anchor.center) {
        const vert = rmState.dir === 'vertical';
        const was = vert ? rmGetRtlDist(sc) : sc.scrollTop;
        if (vert) rmSetRtlDist(sc, was + (vr.right - edge) - cr.right, false);
        else sc.scrollTo({ top: Math.max(0, was + cr.top - vr.top - edge), behavior: 'instant' });
        const a = rmReadAnchor();
        if (a && (anchor.past ? a.past : !a.past && a.char_offset === anchor.char_offset)) {
          rmBarLastPos = vert ? rmGetRtlDist(sc) : sc.scrollTop;
          return true;
        }
        if (vert) rmSetRtlDist(sc, was, false);
        else sc.scrollTo({ top: was, behavior: 'instant' });
      }
      if (rmState.dir === 'vertical') {
        const curDist = rmGetRtlDist(sc);
        const pad = Math.min(Math.max(0, edge === null ? 20 : edge), vr.width * 0.5);
        const delta = anchor.center ? (vr.left + vr.right) / 2 - (cr.left + cr.right) / 2 : (vr.right - pad) - cr.right;
        rmSetRtlDist(sc, curDist + delta, false);
        if (!anchor.center) rmClearEdgeCut(sc, root, range);
        rmBarLastPos = rmGetRtlDist(sc);
      } else {
        const top = rmAnchorTopPad();
        const pad = Math.min(Math.max(top, edge === null ? top : edge), Math.max(top, vr.height * 0.5));
        const targetTop = anchor.center
          ? Math.max(0, sc.scrollTop + (cr.top + cr.bottom) / 2 - (vr.top + top + vr.bottom) / 2)
          : Math.max(0, sc.scrollTop + (cr.top - vr.top) - pad);
        sc.scrollTo({ top: targetTop, behavior: 'instant' });
        if (!anchor.center) rmClearEdgeCut(sc, root, range);
        rmBarLastPos = sc.scrollTop;
      }
      return true;
    }

    // A place kept in scroll view starts the screen with its own line, whole: a line before it cut
    // by the top edge (or the right edge in vertical text), a sliver of its glyphs or their ruby,
    // is scrolled out of sight; the kept line's own ruby, if the edge cuts it, is brought in.
    function rmClearEdgeCut(sc, root, range) {
      const vertical = rmState.dir === 'vertical';
      const vr = sc.getBoundingClientRect();
      const edge = vertical ? vr.right : vr.top + rmAnchorTopPad() - 8;
      const own = range.getBoundingClientRect();
      if (!own || (own.width < 0.2 && own.height < 0.2)) return;
      const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
      walker.currentNode = range.startContainer;
      const near = [range.startContainer];
      for (let i = 0; i < 40 && walker.previousNode(); i++) near.push(walker.currentNode);
      walker.currentNode = range.startContainer;
      for (let i = 0; i < 12 && walker.nextNode(); i++) near.push(walker.currentNode);
      const r = document.createRange();
      let hide = 0, show = 0;
      for (const node of near) {
        if (!(node.nodeValue || '').trim()) continue;
        r.selectNodeContents(node);
        for (const c of r.getClientRects()) {
          if (c.width < 0.5 || c.height < 0.5) continue;
          const cut = vertical ? c.left < edge - 0.5 && c.right > edge + 0.5 : c.top < edge - 0.5 && c.bottom > edge + 0.5;
          if (!cut) continue;
          const before = vertical ? c.left > own.right - 1 : c.bottom < own.top + 1;
          const out = vertical ? c.right - edge : c.bottom - edge;
          if (before) hide = Math.max(hide, out);
          else show = Math.max(show, vertical ? edge - c.left : edge - c.top);
        }
      }
      const room = vertical ? edge - own.right : own.top - edge;
      const move = show > 0 && show < vr[vertical ? 'width' : 'height'] / 3 ? -(show + 2) : hide > 0 && hide + 1 < room ? hide + 1 : 0;
      if (!move) return;
      if (vertical) rmSetRtlDist(sc, rmGetRtlDist(sc) + move, false);
      else sc.scrollTo({ top: Math.max(0, sc.scrollTop + move), behavior: 'instant' });
    }

    function rmCapturePos() {
      const sc = rmScrollerEl();
      const item = rmState.files[rmState.partIndex];
      const anchor = rmReadAnchor();
      return {
        partIndex: rmState.partIndex,
        file: (rmState.part && rmState.part.file) || (item && item.file) || '',
        secIndex: rmState.secIndex || 0,
        pageIndex: rmState.pageIndex || 0,
        mangaPage: rmState.media === 'manga' ? (rmState.mangaPage || 1) : 0,
        scrollRatio: rmState.media === 'manga' ? 0 : rmReadScrollRatio(),
        scrollTop: sc ? sc.scrollTop : 0,
        rtlDist: (sc && rmState.dir === 'vertical') ? rmGetRtlDist(sc) : 0,
        anchor,
      };
    }

    async function rmRestoreHistoryPos(pos) {
      if (!pos || !isReadingModeOpen()) return;
      let idx = typeof pos.partIndex === 'number' ? pos.partIndex : -1;
      if (pos.file && (!rmState.files[idx] || rmState.files[idx].file !== pos.file)) {
        const found = rmState.files.findIndex(f => f.file === pos.file);
        if (found >= 0) idx = found;
      }
      if (idx < 0 || idx >= rmState.files.length) return;
      if (idx !== rmState.partIndex || !rmState.part) {
        const tPage = pos.mangaPage || (pos.anchor && pos.anchor.page) || 1;
        await rmLoadPart(idx, { restoreExactPos: pos, targetAnchor: pos.anchor || null, targetPage: tPage, fromHistory: true });
        return;
      }
      if (pos.anchor && pos.anchor.anchor_v) {
        rmRestoreAnchor(pos.anchor);
      } else if (rmState.media === 'manga') {
        if (typeof rmGoMangaPage === 'function') rmGoMangaPage(pos.mangaPage || 1);
      } else if (rmState.layout === 'paginated') {
        if ((rmState.sections || []).length > 1 && pos.secIndex != null && pos.secIndex !== rmState.secIndex) {
          rmRenderPaginatedSection(pos.secIndex, { inSecRatio: 0 });
        }
        rmApplyPaginatedOffset(pos.pageIndex || 0);
      } else {
        const sc = rmScrollerEl();
        if (sc && rmState.dir === 'vertical' && pos.rtlDist != null) {
          rmSetRtlDist(sc, pos.rtlDist, false);
        } else if (sc && rmState.dir !== 'vertical' && pos.scrollTop != null) {
          sc.scrollTo({ top: pos.scrollTop, behavior: 'instant' });
        } else {
          rmRestoreScrollRatio(pos.scrollRatio || 0);
        }
      }
      rmUpdateProgressUI();
      saveMediaState();
      rmSaveProgressNow(false);
    }

    function rmPushLinkHistory(beforePos, afterPos) {
      if (!rmState.historySession) {
        rmState.historySession = Date.now() + Math.floor(Math.random() * 1000);
        rmState.historyDepth = 0;
      }
      const curDepth = rmState.historyDepth || 0;
      try {
        const base = (history.state && typeof history.state === 'object') ? history.state : {};
        history.replaceState({ ...base, rmSession: rmState.historySession, rmDepth: curDepth, rmPos: beforePos }, '');
        // Jumped from a panel, that entry is the closed panel's, which Back steps over (core.js), and the
        // one under it holds an older place: the place before the jump is kept by its step as well
        rmState.jumpFrom[curDepth] = beforePos;
        rmKeepJumps();
        const nextDepth = curDepth + 1;
        history.pushState({ ...base, rmSession: rmState.historySession, rmDepth: nextDepth, rmPos: afterPos }, '');
        rmState.historyDepth = nextDepth;
      } catch (e) {}
    }

    window.addEventListener('popstate', e => {
      if (rmIgnorePopCount > 0) {
        rmIgnorePopCount--;
        return;
      }
      if (!isReadingModeOpen()) return;
      const st = e.state;
      if (st && st.rmSession && st.rmSession === rmState.historySession && st.rmPos) {
        const depth = typeof st.rmDepth === 'number' ? st.rmDepth : 0;
        const back = depth < (rmState.historyDepth || 0);
        rmState.historyDepth = depth;
        rmRestoreHistoryPos((back && rmState.jumpFrom[depth]) || st.rmPos);
      }
    });

    // Kept beside the history entries, so a reload in between loses none
    const RM_JUMPS_KEY = 'aobana_rm_jumps';
    function rmKeepJumps() {
      try { sessionStorage.setItem(RM_JUMPS_KEY, JSON.stringify({ session: rmState.historySession, from: rmState.jumpFrom })); } catch (e) {}
    }
    function rmReadJumps(session) {
      try {
        const kept = JSON.parse(sessionStorage.getItem(RM_JUMPS_KEY) || 'null');
        return kept && kept.session === session && kept.from ? kept.from : {};
      } catch (e) { return {}; }
    }

    function isReadingModeOpen() {
      const dlg = document.getElementById('reading-mode');
      return !!(rmState.open && dlg && !dlg.hidden);
    }

    // `forward`: left with Back, for Forward to open again: the place on the screen and where Back returns to
    function rmCurrentRecipe(forward = false) {
      if (!isReadingModeOpen() || !rmState.part) return null;
      return {
        media: rmState.media,
        folder: rmState.folder,
        file: rmState.part.file,
        page: rmState.media === 'manga' ? rmState.mangaPage : 0,
        // A reload, Back or Forward keeps a look a look
        ...(rmState.peek ? { peek: true } : {}),
        ...(forward && rmState.drawn ? { pos: rmCapturePos() } : {}),
        ...(forward && rmState.backTo ? { back: rmState.backTo, backSeq: rmState.backSeq || 0 } : {}),
      };
    }
    const RM_RESTORE_PREFIX = 'aobana_rm_restore:';
    function rmStoreRestore(seq, recipe) {
      if (!seq || !recipe) return;
      try { sessionStorage.setItem(RM_RESTORE_PREFIX + seq, JSON.stringify(recipe)); } catch (e) {}
    }
    function rmDropRestore(seq) {
      if (seq) try { sessionStorage.removeItem(RM_RESTORE_PREFIX + seq); } catch (e) {}
    }
    function rmReadRestore(seq) {
      if (!seq) return null;
      try { return JSON.parse(sessionStorage.getItem(RM_RESTORE_PREFIX + seq) || 'null'); } catch (e) { return null; }
    }

    function rmToast(msg) {
      const dlg = document.getElementById('reading-mode');
      if (!dlg) return;
      // A save's own "error" right after a file_busy answer keeps the words that say why (core.js showFileBusy)
      const busy = msg === t('file_busy') || (msg === t('error') && Date.now() - (showFileBusy.at || 0) < 1500);
      if (busy) msg = t('file_busy');
      let el = dlg.querySelector('.rm-toast');
      if (!el) {
        el = document.createElement('div');
        el.className = 'rm-toast';
        el.setAttribute('role', 'status');
        dlg.appendChild(el);
      }
      el.textContent = msg;
      el.hidden = false;
      el.style.removeProperty('bottom');
      // Above what stands at the reader's foot where it would be under the toast: the docked player
      // bar, whose ▶ it covered, then the banner of a chapter read another way
      const d = dlg.getBoundingClientRect();
      const bar = dlg.classList.contains('rm-audio-docked') ? dlg.querySelector(':scope > .audio-bar') : null;
      const banner = document.getElementById('rm-fallback-banner');
      for (const under of [bar, banner]) {
        if (!under || under.hidden || under.classList.contains('rm-fading') || !under.getClientRects().length) continue;
        const a = el.getBoundingClientRect(), b = under.getBoundingClientRect();
        if (a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom) el.style.bottom = (d.bottom - b.top + 8) + 'px';
      }
      clearTimeout(rmState.toastTimer);
      rmState.toastTimer = setTimeout(() => { el.hidden = true; }, busy ? 5000 : 1800);
    }

    function rmSetSafeHtml(target, htmlStr) {
      const doc = rmParseSafeDoc(htmlStr);
      target.replaceChildren(...doc.body.childNodes);
    }
