    function rmScrollerEl() {
      return document.getElementById('rm-scroller') || document.getElementById('rm-stage');
    }

    const RM_SENT_OPEN = '「『（(';
    const RM_SENT_CLOSE = '」』）)';
    const RM_SENT_END = '。！？!?';
    const RM_SPEECH_END = '。！？!?…‥―─';
    const RM_SENT_WS_RE = /[\s\u3000\u200b]/;
    const RM_SENT_INLINE_TAGS = new Set(['SPAN', 'RUBY', 'RB', 'A', 'EM', 'STRONG', 'B', 'I', 'SMALL', 'SUB', 'SUP', 'MARK', 'U', 'S', 'FONT', 'ABBR', 'CITE', 'Q']);

    function rmClearSentenceBreaks(root) {
      if (!root) return;
      const parents = new Set();
      root.querySelectorAll('.rm-sent-break').forEach(el => {
        if (el.parentNode) parents.add(el.parentNode);
        el.remove();
      });
      parents.forEach(p => { try { p.normalize(); } catch (_) {} });
      root.querySelectorAll('.rm-page-push').forEach(el => el.classList.remove('rm-page-push'));
    }

    function rmCollectBlockSentences(block) {
      const items = [];
      (function walk(node) {
        for (let c = node.firstChild; c; c = c.nextSibling) {
          if (c.nodeType === 3) {
            if (c.nodeValue) items.push({ type: 'text', node: c, text: c.nodeValue });
          } else if (c.nodeType === 1) {
            const tag = c.tagName;
            if (tag === 'RT' || tag === 'RP' || tag === 'CODE' || tag === 'PRE' || tag === 'SVG' || tag === 'SCRIPT' || tag === 'STYLE' || tag === 'BUTTON') continue;
            if (c.hasAttribute && c.hasAttribute('data-rm-ui')) continue;
            if (c.classList && c.classList.contains('rm-sent-break')) continue;
            if (tag === 'BR') {
              items.push({ type: 'br', node: c });
            } else {
              walk(c);
            }
          }
        }
      })(block);

      const nextNonWs = (itemIdx, charIdx) => {
        for (let k = itemIdx; k < items.length; k++) {
          const it = items[k];
          if (it.type === 'br') return '';
          const s = it.text;
          for (let j = (k === itemIdx ? charIdx : 0); j < s.length; j++) {
            if (!RM_SENT_WS_RE.test(s[j])) return s[j];
          }
        }
        return '';
      };

      const sentences = [];
      let quoteDepth = 0;
      let ended = false;
      let prevChar = '';
      let cur = null;

      for (let k = 0; k < items.length; k++) {
        const it = items[k];
        if (it.type === 'br') {
          if (quoteDepth === 0 && cur) ended = true;
          continue;
        }
        const s = it.text;
        for (let i = 0; i < s.length; i++) {
          const ch = s[i];
          const isWs = RM_SENT_WS_RE.test(ch);
          if (ended) {
            if (isWs) continue;
            if (RM_SENT_END.includes(ch)) {
              if (cur) { cur.endNode = it.node; cur.endOffset = i + 1; }
              prevChar = ch;
              continue;
            }
            if (quoteDepth > 0 && RM_SENT_CLOSE.includes(ch)) {
              quoteDepth--;
              if (cur) { cur.endNode = it.node; cur.endOffset = i + 1; }
              prevChar = ch;
              continue;
            }
            if (cur) sentences.push(cur);
            cur = { startNode: it.node, startOffset: i, endNode: it.node, endOffset: i + 1 };
            ended = false;
          } else if (!isWs) {
            if (!cur) cur = { startNode: it.node, startOffset: i, endNode: it.node, endOffset: i + 1 };
            else { cur.endNode = it.node; cur.endOffset = i + 1; }
          }

          if (RM_SENT_OPEN.includes(ch)) {
            quoteDepth++;
          } else if (RM_SENT_CLOSE.includes(ch)) {
            if (quoteDepth > 0) {
              quoteDepth--;
              if (quoteDepth === 0 && (ch === '」' || ch === '』') && RM_SPEECH_END.includes(prevChar)) {
                const nxt = nextNonWs(k, i + 1);
                if (nxt === '「' || nxt === '『') ended = true;
              }
            }
          } else if (quoteDepth === 0 && RM_SENT_END.includes(ch)) {
            ended = true;
          }
          if (!isWs) prevChar = ch;
        }
      }
      if (cur) sentences.push(cur);
      return sentences;
    }

    function rmIsFirstMeaningfulChild(node) {
      for (let p = node.previousSibling; p; p = p.previousSibling) {
        if (p.nodeType === 3 && !p.nodeValue.replace(/[\s\u3000\u200b]+/g, '')) continue;
        if (p.nodeType === 1 && p.classList && (p.classList.contains('rm-sent-break') || p.classList.contains('rm-indent'))) continue;
        return false;
      }
      return true;
    }

    function rmInsertSentBreak(block, startNode, startOffset) {
      let target = startNode;
      if (startOffset > 0) {
        if (startNode.parentElement && startNode.parentElement.closest('ruby')) return null;
        target = startNode.splitText(startOffset);
      }
      while (target.parentNode && target.parentNode !== block &&
             target.parentNode.nodeType === 1 && RM_SENT_INLINE_TAGS.has(target.parentNode.tagName) &&
             rmIsFirstMeaningfulChild(target)) {
        target = target.parentNode;
      }
      if (!target.parentNode) return null;
      if (target.parentElement && target.parentElement.closest('ruby')) return null;
      const brk = document.createElement('span');
      brk.className = 'rm-sent-break';
      brk.setAttribute('aria-hidden', 'true');
      target.parentNode.insertBefore(brk, target);
      return brk;
    }

    function rmSentenceSpanInfo(range, rootRect, vertical, pageSize, pageBlockSize) {
      const stride = Math.max(1, pageSize + RM_PAGE_GAP);
      const raw = range.getClientRects();
      const pages = new Map();
      let minPage = Infinity;
      let maxPage = -Infinity;
      for (let i = 0; i < raw.length; i++) {
        const r = raw[i];
        if (r.width < 0.5 || r.height < 0.5) continue;
        const mid = vertical ? ((r.top + r.bottom) * 0.5 - rootRect.top) : ((r.left + r.right) * 0.5 - rootRect.left);
        const pg = Math.max(0, Math.floor((mid + RM_PAGE_GAP * 0.5) / stride));
        if (pg < minPage) minPage = pg;
        if (pg > maxPage) maxPage = pg;
        const lo = vertical ? r.left : r.top;
        const hi = vertical ? r.right : r.bottom;
        const b = pages.get(pg);
        if (!b) pages.set(pg, { min: lo, max: hi });
        else {
          if (lo < b.min) b.min = lo;
          if (hi > b.max) b.max = hi;
        }
      }
      if (!pages.size) return null;
      if (minPage >= maxPage) return { straddles: false, minPage, maxPage };
      let totalBlockSpan = 0;
      pages.forEach(b => { totalBlockSpan += Math.max(0, b.max - b.min); });
      const firstB = pages.get(minPage);
      const usedBefore = vertical ? (rootRect.right - firstB.max) : (firstB.min - rootRect.top);
      return { straddles: true, minPage, maxPage, totalBlockSpan, usedBefore };
    }

    function rmApplySpacerFallback(block, brkEl, isBlockStart, sentRange, info, vertical, pageSize, pageBlockSize, rectOf = null) {
      let sp = brkEl;
      if (isBlockStart) {
        block.classList.remove('rm-page-push');
        if (!block.parentNode) return null;
        sp = document.createElement('span');
        sp.className = 'rm-sent-break';
        sp.setAttribute('aria-hidden', 'true');
        block.parentNode.insertBefore(sp, block);
      }
      if (!sp) return null;
      const root = block.closest('#rm-epub-root');
      if (!root) return sp;
      sp.style.width = '1px';
      sp.style.height = '1px';
      const rr = root.getBoundingClientRect();
      const sr = sp.getBoundingClientRect();
      const rem = vertical ? (sr.right - rr.left) : ((rr.top + pageBlockSize) - sr.top);
      let sz = Math.max(1, Math.floor(rem) - 1);
      if (vertical) sp.style.width = sz + 'px';
      else sp.style.height = sz + 'px';
      let check = rmSentenceSpanInfo(sentRange, rectOf ? rectOf() : root.getBoundingClientRect(), vertical, pageSize, pageBlockSize);
      if (check && check.minPage <= info.minPage) {
        sz = Math.max(1, Math.ceil(rem));
        if (vertical) sp.style.width = sz + 'px';
        else sp.style.height = sz + 'px';
      }
      return sp;
    }

    // Push a sentence that straddles a column edge onto the next page so EPUB pagination never
    // cuts mid-sentence (quotes stay together; a sentence longer than one full page stays as is).
    // When `stopNode` is set (live slider drag), stop once two pages past `stopNode` are laid out
    // so the visible page keeps exact sentence breaks without laying out the rest of a long chapter.
    // Returns true when stopped early so the caller finishes the remaining pages on release.
    let rmBreaksPartial = false;
    // Each push is read back from a fresh layout, and a layout costs in proportion to the text it
    // lays out: the pass cost a layout of the whole chapter per push, more pushes as it grew longer.
    // Pages fill in order (column-fill: auto), so it shows only the stretch it works in
    // (rmBreakView): what lies a few pages ahead is hidden and uncovered as it moves on, and what lies
    // before a paragraph that begins a page, all its breaks made, is hidden once the pass is past it,
    // the page numbers counted on from that paragraph's page. Every page breaks where it did.
    let rmBreakWindow = true;
    const RM_BREAK_LEAD = 3;
    const RM_BREAK_AHEAD = 10;
    const RM_BREAK_HEAD_GAP = 3;
    // A chapter shorter than this is laid out whole: the window costs more than it saves
    const RM_BREAK_MIN_PAGES = 40;
    // Text that could lay out differently once what comes before it is hidden: numbers counted
    // through the chapter, list markers, floats, boxes placed out of the flow
    const RM_BREAK_HEAD_HTML_RE = /<(li|ol|ul)\b|float|counter|position\s*:/i;
    const RM_BREAK_HEAD_CSS_RE = /counter|float|list-item|position\s*:|column-span|initial-letter/i;
    function rmBreakView(root, blocks, vertical, stride) {
      const tail = new Set();
      const head = new Set();
      let edge = 0;
      let headAt = -1;
      let headPage = 0;
      const css = (rmState.part && rmState.part.css) || '';
      const on = rmBreakWindow && Math.ceil((vertical ? root.scrollHeight : root.scrollWidth) / stride) >= RM_BREAK_MIN_PAGES;
      let headOk = on && !RM_BREAK_HEAD_HTML_RE.test(root.innerHTML) && !RM_BREAK_HEAD_CSS_RE.test(css);
      const side = vertical ? 'Right' : 'Top';
      const rootCs = getComputedStyle(root);
      const startPad = (parseFloat(rootCs['padding' + side]) || 0) + (parseFloat(rootCs['border' + side + 'Width']) || 0);
      // The root's box with the hidden pages put back before it, so every page keeps its number
      const rect = () => {
        const r = root.getBoundingClientRect();
        if (!headPage) return r;
        const d = headPage * stride;
        return vertical ? { top: r.top - d, bottom: r.bottom, left: r.left, right: r.right }
          : { top: r.top, bottom: r.bottom, left: r.left - d, right: r.right };
      };
      const firstBox = el => {
        const rs = el.getClientRects();
        for (let i = 0; i < rs.length; i++) if (rs[i].width >= 0.5 && rs[i].height >= 0.5) return rs[i];
        return null;
      };
      const pageAt = (pos) => Math.max(0, Math.floor((pos + RM_PAGE_GAP * 0.5) / stride));
      const pageEnd = el => {
        const r = el.getBoundingClientRect();
        if (r.width < 0.5 && r.height < 0.5) return -1;
        const rr = rect();
        return pageAt(vertical ? (r.bottom - rr.top - 1) : (r.right - rr.left - 1));
      };
      // Where a block's first piece sits, by the pass's page count: its page, and its offset in it
      const place = (el, rr) => {
        const b = firstBox(el);
        if (!b) return null;
        const pos = vertical ? (b.top - rr.top) : (b.left - rr.left);
        return { pos, block: vertical ? b.right : b.top, size: vertical ? b.width : b.height };
      };
      // An element given a class attribute only by the pass loses it again
      const bare = new WeakSet();
      const mark = (el, cls) => { if (!el.hasAttribute('class')) bare.add(el); el.classList.add(cls); };
      const unmark = (el, cls) => { el.classList.remove(cls); if (bare.has(el) && !el.classList.length) el.removeAttribute('class'); };
      const swap = (set, next, cls) => {
        next.forEach(el => { if (!set.has(el)) mark(el, cls); });
        set.forEach(el => { if (!next.has(el)) unmark(el, cls); });
        set.clear();
        next.forEach(el => set.add(el));
      };
      // Everything after an element in the document, or before it: its siblings and its parents'
      const around = (el, after) => {
        const out = new Set();
        for (let a = el; a && a !== root; a = a.parentElement) {
          for (let s = after ? a.nextElementSibling : a.previousElementSibling; s; s = after ? s.nextElementSibling : s.previousElementSibling) out.add(s);
        }
        return out;
      };
      const moveEdge = (n) => {
        edge = Math.min(blocks.length, n);
        swap(tail, edge < blocks.length ? around(blocks[edge - 1], true) : new Set(), 'rm-break-tail');
      };
      // A block can stand first unless it or a block it is in is a list item, a table, a flex or
      // grid box or a float; the blocks it is in lose their start edge while it stands first
      // (.rm-break-cut), as they have on any page after their first
      const canLead = (el) => {
        for (let a = el; a && a !== root; a = a.parentElement) {
          const cs = getComputedStyle(a);
          if (a.tagName === 'LI' || /^(list-item|table|flex|grid|inline)/.test(cs.display) || cs.cssFloat !== 'none') return false;
        }
        return true;
      };
      const cut = new Set();
      const parentsOf = (el) => {
        const out = new Set();
        if (!el) return out;
        for (let a = el.parentElement; a && a !== root; a = a.parentElement) out.add(a);
        return out;
      };
      // Hide what comes before block bi, which begins a page; keep it only if bi and the last shown
      // block land where they were, a whole number of pages back
      const moveHead = (bi) => {
        const el = blocks[bi];
        const rr0 = rect();
        const b0 = place(el, rr0);
        if (!b0) return;
        const page = pageAt(b0.pos);
        if (page - headPage < RM_BREAK_HEAD_GAP) return;
        const contentStart = vertical ? (root.getBoundingClientRect().right - startPad) : (root.getBoundingClientRect().top + startPad);
        if (Math.abs(b0.block - contentStart) > 0.6 || !canLead(el)) return;
        const lastEl = edge > bi + 1 ? blocks[edge - 1] : null;
        const l0 = lastEl ? place(lastEl, rr0) : null;
        const prevAt = headAt, prevPage = headPage;
        swap(head, around(el, false), 'rm-break-tail');
        swap(cut, parentsOf(el), 'rm-break-cut');
        const rawRect = root.getBoundingClientRect();
        const b1 = place(el, rawRect);
        const shift = b1 ? page - pageAt(b1.pos) : 0;
        const same = (a, b) => a && b && Math.abs((b.pos + shift * stride) - a.pos) < 0.6 && Math.abs(b.block - a.block) < 0.6 && Math.abs(b.size - a.size) < 0.6;
        if (b1 && same(b0, b1) && (!l0 || same(l0, place(lastEl, rawRect)))) {
          headAt = bi;
          headPage = shift;
          return;
        }
        // It moved: show it all again and leave the head where it was, for the rest of the pass
        swap(head, prevAt >= 0 ? around(blocks[prevAt], false) : new Set(), 'rm-break-tail');
        swap(cut, parentsOf(prevAt >= 0 ? blocks[prevAt] : null), 'rm-break-cut');
        headPage = prevPage;
        headOk = false;
      };
      return {
        rect,
        // Before block bi is read: the text before it may be hidden from a page start on; the shown
        // text reaches at least RM_BREAK_LEAD pages past it (a heading kept with what follows can move
        // at the cut, never this far back); when it is short, about RM_BREAK_AHEAD pages more are
        // uncovered, measured by the blocks per page so far.
        reach(bi) {
          if (!on) return;
          if (headOk && bi > headAt + 1) moveHead(bi);
          if (edge >= blocks.length) return;
          if (!edge) moveEdge(Math.min(blocks.length, bi + 1 + 24));
          for (let guard = 0; guard < 64 && edge < blocks.length; guard++) {
            const here = pageEnd(blocks[bi]);
            let shown = -1;
            for (let k = edge - 1; k > bi && shown < 0; k--) shown = pageEnd(blocks[k]);
            if (shown - here >= RM_BREAK_LEAD) return;
            const perPage = Math.max(1, (edge - Math.max(0, headAt)) / Math.max(1, shown + 1 - headPage));
            moveEdge(edge + Math.max(8, Math.ceil(perPage * RM_BREAK_AHEAD)));
          }
        },
        release() {
          tail.forEach(el => unmark(el, 'rm-break-tail'));
          head.forEach(el => unmark(el, 'rm-break-tail'));
          cut.forEach(el => unmark(el, 'rm-break-cut'));
          cut.clear();
          tail.clear();
          head.clear();
          headPage = 0;
          headAt = -1;
          edge = blocks.length;
        },
      };
    }
    function rmApplySentencePageBreaks(root, scroller, pageW, pageH, vertical, stopNode = null) {
      const sweep = root && root.querySelectorAll('.rm-break-tail, .rm-break-cut');
      if (sweep) sweep.forEach(el => el.classList.remove('rm-break-tail', 'rm-break-cut'));
      rmClearSentenceBreaks(root);
      if (!root || !scroller || root.classList.contains('rm-image-page')) return false;
      const actW = scroller.clientWidth || pageW;
      const actH = scroller.clientHeight || pageH;
      if (actW < 100 || actH < 100) return false;
      const pageSize = vertical ? actH : actW;
      const pageBlockSize = vertical ? actW : actH;
      const stride = Math.max(1, pageSize + RM_PAGE_GAP);
      const linePx = Math.max(12, parseFloat(getComputedStyle(root).fontSize) || 18);
      const skipAncestor = 'pre, code, table, figure, svg, h1, h2, h3, h4, h5, h6, summary, button, [data-rm-ui]';
      const childBlock = 'p, div, blockquote, ul, ol, li, table, pre, figure, h1, h2, h3, h4, h5, h6, section, article, hr, details, summary';
      const blocks = [...root.querySelectorAll('p, li, blockquote, dd, div')].filter(el =>
        !el.classList.contains('rm-code-block') &&
        !el.closest(skipAncestor) &&
        !el.querySelector(childBlock) &&
        (el.textContent || '').trim().length > 0
      );
      if (!blocks.length) return false;

      const range = document.createRange();
      let rootRect = root.getBoundingClientRect();
      let pushes = 0;
      const MAX_PUSHES = 500;
      let stopPage = -1;
      const measureStopPage = () => {
        if (!stopNode || !root.contains(stopNode)) return;
        try {
          range.selectNodeContents(stopNode);
          const rects = range.getClientRects();
          const r = (rects && rects.length ? rects[0] : null) || range.getBoundingClientRect();
          if (r && (r.width >= 0.5 || r.height >= 0.5)) {
            const mid = vertical ? ((r.top + r.bottom) * 0.5 - rootRect.top) : ((r.left + r.right) * 0.5 - rootRect.left);
            stopPage = Math.max(0, Math.floor((mid + RM_PAGE_GAP * 0.5) / stride));
          }
        } catch (_) {}
      };

      const setSentRange = (sent) => {
        try {
          range.setStart(sent.startNode, sent.startOffset);
          range.setEnd(sent.endNode, sent.endOffset);
          return true;
        } catch (_) {
          return false;
        }
      };

      const pushSentence = (block, si, s, info) => {
        let brkEl = null;
        let ok = false;
        if (si === 0) {
          if (!block.classList.contains('rm-page-push')) {
            block.classList.add('rm-page-push');
            ok = true;
          }
        } else {
          brkEl = rmInsertSentBreak(block, s.startNode, s.startOffset);
          ok = !!brkEl;
        }
        if (!ok) return { pushed: false, brkEl: null };
        rootRect = view.rect();
        const post = rmCollectBlockSentences(block);
        const cur = post[si];
        if (cur && setSentRange(cur)) {
          const after = rmSentenceSpanInfo(range, rootRect, vertical, pageSize, pageBlockSize);
          // Engines that ignore break-before: column (Gecko) leave the sentence on minPage;
          // fill the remaining block space of minPage with a sized spacer instead.
          if (after && after.minPage <= info.minPage) {
            brkEl = rmApplySpacerFallback(block, brkEl, si === 0, range, info, vertical, pageSize, pageBlockSize, view.rect);
            rootRect = view.rect();
          }
        }
        return { pushed: true, brkEl };
      };

      const keepTop = scroller.scrollTop;
      const keepLeft = scroller.scrollLeft;
      const view = rmBreakView(root, blocks, vertical, stride);
      try {
        for (let bi = 0; bi < blocks.length && pushes < MAX_PUSHES; bi++) {
          const block = blocks[bi];
          // A stop inside what the pass reads no block of (a heading, a table, a figure) is read before the window
          // hides it with the pages before this block
          if (stopNode && stopPage < 0 && (block.compareDocumentPosition(stopNode) & Node.DOCUMENT_POSITION_PRECEDING)) {
            rootRect = view.rect();
            measureStopPage();
          }
          view.reach(bi);
          rootRect = view.rect();
          const br = block.getBoundingClientRect();
          if (br.width < 0.5 || br.height < 0.5) continue;
          const first = vertical ? (br.top - rootRect.top + 1) : (br.left - rootRect.left + 1);
          const last = vertical ? (br.bottom - rootRect.top - 1) : (br.right - rootRect.left - 1);
          const bStart = Math.max(0, Math.floor((first + RM_PAGE_GAP * 0.5) / stride));
          const bEnd = Math.max(0, Math.floor((last + RM_PAGE_GAP * 0.5) / stride));
          if (stopNode && stopPage < 0 && (block.contains(stopNode) || (block.compareDocumentPosition(stopNode) & Node.DOCUMENT_POSITION_PRECEDING))) {
            measureStopPage();
          }
          if (stopPage >= 0 && bStart > stopPage + 1) return true;
          if (bStart >= bEnd) continue;

          let sentFrom = 0;
          let innerSteps = 0;
          const tried = new Set();
          while (pushes < MAX_PUSHES && innerSteps++ < 60) {
            const sents = rmCollectBlockSentences(block);
            if (sentFrom >= sents.length) break;
            let pushed = false;
            for (let si = sentFrom; si < sents.length; si++) {
              const s = sents[si];
              if (!setSentRange(s)) continue;
              const info = rmSentenceSpanInfo(range, rootRect, vertical, pageSize, pageBlockSize);
              if (!info || !info.straddles) continue;
              const fitsOnePage = (info.maxPage - info.minPage === 1) && (info.totalBlockSpan <= pageBlockSize * 0.92);
              const hasBefore = info.usedBefore >= Math.max(10, linePx * 0.75);
              if (!fitsOnePage || !hasBefore) continue;

              const step = pushSentence(block, si, s, info);
              pushed = step.pushed;
              const brkEl = step.brkEl;
              if (pushed) {
                rootRect = view.rect();
                // In vertical-rl, splitting a paragraph can pull an earlier sentence across the
                // same column edge. If so, drop this break and push that earlier sentence instead.
                let backIdx = -1;
                let backInfo = null;
                if (brkEl && si > 0 && !tried.has(si)) {
                  const post = rmCollectBlockSentences(block);
                  for (let pi = Math.max(0, si - 3); pi < si && pi < post.length; pi++) {
                    if (tried.has(pi)) continue;
                    const ps = post[pi];
                    if (!setSentRange(ps)) continue;
                    const pInfo = rmSentenceSpanInfo(range, rootRect, vertical, pageSize, pageBlockSize);
                    if (pInfo && pInfo.straddles && (pInfo.maxPage - pInfo.minPage === 1) &&
                        pInfo.totalBlockSpan <= pageBlockSize * 0.92 &&
                        pInfo.usedBefore >= Math.max(10, linePx * 0.75)) {
                      backIdx = pi;
                      backInfo = pInfo;
                      break;
                    }
                  }
                }
                if (backIdx >= 0) {
                  tried.add(si);
                  const par = brkEl.parentNode;
                  brkEl.remove();
                  if (par) { try { par.normalize(); } catch (_) {} }
                  const fresh = rmCollectBlockSentences(block);
                  const bs = fresh[backIdx];
                  if (bs) {
                    const backStep = pushSentence(block, backIdx, bs, backInfo);
                    if (backStep.pushed) {
                      tried.add(backIdx);
                      pushes++;
                      rootRect = view.rect();
                      sentFrom = backIdx + 1;
                      break;
                    }
                  }
                  rootRect = view.rect();
                  sentFrom = si + 1;
                  break;
                }
                tried.add(si);
                pushes++;
                sentFrom = si + 1;
                break;
              }
            }
            if (!pushed) break;
          }
          if (stopNode && block.contains(stopNode)) measureStopPage();
        }
      } finally {
        view.release();
        if (scroller.scrollTop !== keepTop) scroller.scrollTop = keepTop;
        if (scroller.scrollLeft !== keepLeft) scroller.scrollLeft = keepLeft;
      }
      return false;
    }

    // Scale EPUB illustrations in continuous scrolling modes by image_scale (rmImageLimits),
    // allowing images to break out of a narrow text column while leaving small inline icons untouched.
    // An image that loads late, above or beside the place being read, keeps that place: the
    // anchor is held across the resize, and images that land together are sized in one pass
    let rmEpubImageTimer = 0;
    function rmEpubImageLoaded() {
      clearTimeout(rmEpubImageTimer);
      rmEpubImageTimer = setTimeout(() => {
        if (!isReadingModeOpen() || rmState.media !== 'epub') return;
        const snap = rmLayoutAnchor();
        if (rmState.layout === 'paginated') rmMeasurePagination();
        else rmResizeEpubImages();
        if (snap) rmRestoreAnchor(snap);
        rmUpdateProgressUI();
      }, 60);
    }
    // Page view (page: the page's and an image page's room, from rmMeasurePagination) sizes them
    // only with its own 画像の大きさ on 指定, never past the page, or an image page's room (the
    // screen less its margins, as scroll view's). With 既定 the book's own sizes stand, under the
    // page's caps (reader.css .rm-paginated img), and any size set before is cleared; only an <svg>
    // round a picture, which has no size of its own, is kept from going over the picture's.
    function rmClearImageBox(el) {
      el.classList.remove('rm-scaled-img', 'rm-in-line');
      el.style.removeProperty('width');
      el.style.removeProperty('height');
      el.style.removeProperty('max-width');
      el.style.removeProperty('max-height');
      el.style.removeProperty('transform');
    }
    // The pixels of a picture inside an <svg>, by its address: [w, h], or null until it is loaded. The
    // page is laid out again then, when they are not the size the <svg> gives it (iw x ih)
    const rmSvgPixels = new Map();
    function rmSvgPicturePixels(href, iw, ih) {
      if (rmSvgPixels.has(href)) return rmSvgPixels.get(href);
      rmSvgPixels.set(href, null);
      const probe = new Image();
      probe.onload = () => {
        const w = probe.naturalWidth, h = probe.naturalHeight;
        if (!(w > 0 && h > 0)) return;
        rmSvgPixels.set(href, [w, h]);
        if (Math.abs(w - iw) > 1 || Math.abs(h - ih) > 1) rmEpubImageLoaded();
      };
      probe.onerror = () => rmSvgPixels.delete(href);
      probe.src = href;
      return null;
    }
    // An <svg>'s own size: { w, h, drawn }. Round a picture, the size at which the picture has its own
    // pixels, which its viewBox can differ from (until those are known, the viewBox); a drawing
    // (`drawn`) has no pixels to blur. null: no size to be found
    function rmSvgOwnSize(svg) {
      const im = svg.querySelector('image');
      const vb = svg.viewBox && svg.viewBox.baseVal;
      let w = 0, h = 0;
      if (vb && vb.width > 0 && vb.height > 0) {
        w = vb.width; h = vb.height;
      } else {
        w = parseFloat((im && im.getAttribute('width')) || svg.getAttribute('width') || '0');
        h = parseFloat((im && im.getAttribute('height')) || svg.getAttribute('height') || '0');
      }
      if (!(w > 0 && h > 0)) return null;
      const href = im && im.href && im.href.baseVal;
      if (!href) return { w, h, drawn: true };
      const iw = im.width.baseVal.value || w, ih = im.height.baseVal.value || h;
      const px = rmSvgPicturePixels(href, iw, ih);
      const r = px ? Math.min(px[0] / iw, px[1] / ih) : 1;
      return { w: w * r, h: h * r, drawn: false };
    }
    function rmResizeEpubImages(page = null) {
      if (rmState.media !== 'epub') return;
      const paged = rmState.layout === 'paginated';
      if (paged ? !page : rmState.layout !== 'continuous') return;
      const stage = document.getElementById('rm-stage');
      const root = document.getElementById('rm-epub-root');
      if (!stage || !root) return;
      const p = rmGetPrefs();
      let boxW, boxH, roomW = 0, roomH = 0;
      const imagePage = paged && root.classList.contains('rm-image-page');
      const ownSizes = paged && p.page_image !== 'custom';
      const { share, grow } = rmImageLimits(ownSizes ? 100 : rmImageScale(p, paged ? 'page_image_scale' : 'image_scale'));
      if (paged) {
        roomW = Math.max(1, imagePage ? page.imgW : page.pageW - 4);
        roomH = Math.max(1, imagePage ? page.imgH : page.pageH - 4);
        boxW = Math.min(roomW, Math.max(Math.min(120, roomW), Math.round(roomW * share)));
        boxH = Math.min(roomH, Math.max(Math.min(120, roomH), Math.round(roomH * share)));
      } else {
        boxW = Math.max(120, Math.round((stage.clientWidth - 2 * rmPadPx(p, 'x')) * share));
        boxH = Math.max(120, Math.round((stage.clientHeight - 2 * rmPadPx(p, 'y')) * share));
      }

      const vert = rmState.dir === 'vertical';
      const stRect = stage.getBoundingClientRect();
      const applyBox = (el, natW, natH, most = grow) => {
        if (!(natW > 0 && natH > 0) || Math.max(natW, natH) < 120) {
          rmClearImageBox(el);
          return;
        }
        const s = Math.min(boxW / natW, boxH / natH, most);
        // Page view's text stands below the picture: whole pixels would move it when 既定, which the browser sizes, is switched
        const w = Math.max(1, paged ? natW * s : Math.round(natW * s));
        const h = Math.max(1, paged ? natH * s : Math.round(natH * s));
        el.classList.add('rm-scaled-img');
        el.style.setProperty('width', w + 'px', 'important');
        el.style.setProperty('height', h + 'px', 'important');
        // Page view keeps a cap, so a size worked out wrong still never leaves the page: the page's
        // own (app.css), or an image page's room, which the page's would cut short
        if (paged) {
          if (imagePage) {
            el.style.setProperty('max-width', roomW + 'px', 'important');
            el.style.setProperty('max-height', roomH + 'px', 'important');
          } else {
            el.style.removeProperty('max-width');
            el.style.removeProperty('max-height');
          }
          el.style.removeProperty('transform');
          return;
        }
        el.style.setProperty('max-width', 'none', 'important');
        el.style.setProperty('max-height', 'none', 'important');
        if (vert) {
          el.style.setProperty('transform', 'none', 'important');
          const er = el.getBoundingClientRect();
          const dy = Math.round(((stRect.top + stRect.bottom) - (er.top + er.bottom)) * 0.5);
          if (dy) el.style.setProperty('transform', `translateY(${dy}px)`, 'important');
        } else {
          el.style.removeProperty('transform');
          // A picture the book sets in the line (inline-block), so where its text-align puts it, was moved to the
          // middle from there. One the book hides stays hidden
          if (getComputedStyle(el).display.startsWith('inline')) el.classList.add('rm-in-line');
        }
      };

      if (ownSizes) {
        root.querySelectorAll('.rm-scaled-img').forEach(rmClearImageBox);
        root.querySelectorAll('svg').forEach(svg => {
          if (svg.closest('td, th')) return;
          const own = rmSvgOwnSize(svg);
          if (!own || own.drawn || Math.max(own.w, own.h) < 120) return;
          if (imagePage) { applyBox(svg, own.w, own.h); return; }
          svg.classList.add('rm-scaled-img');
          svg.style.setProperty('max-width', Math.min(roomW, Math.round(own.w)) + 'px', 'important');
          svg.style.setProperty('max-height', Math.min(roomH, Math.round(own.h)) + 'px', 'important');
        });
        return;
      }

      root.querySelectorAll('img:not(.gaiji):not([class*="gaiji"])').forEach(img => {
        if (img.closest('svg, td, th')) return;
        if (img.complete && img.naturalWidth > 0 && img.naturalHeight > 0) {
          applyBox(img, img.naturalWidth, img.naturalHeight);
        } else if (paged) {
          // Page view lays the section out again when it loads (reader_core.js rmWatchPaginatedAssets)
          rmClearImageBox(img);
        } else if (!img.dataset.rmScaleBound) {
          img.dataset.rmScaleBound = '1';
          img.addEventListener('load', rmEpubImageLoaded, { once: true });
        }
      });

      root.querySelectorAll('svg').forEach(svg => {
        if (svg.closest('td, th')) return;
        const own = rmSvgOwnSize(svg);
        if (own) applyBox(svg, own.w, own.h, own.drawn ? Math.max(3, grow) : grow);
      });
    }

    // Resolve width_pct / height_pct against the display's maximized reading area, clamped to the
    // current window so shrinking a desktop window keeps box size steady until it meets the text.
    // The side and top/bottom margins (左右の余白, 上下の余白) are the least room kept between the
    // text and the screen's edge, 0 to 72 px each side, 12 by default; 0 is a valid choice.
    function rmPadPx(p, axis) {
      const v = Number(axis === 'x' ? p.pad_x_px : p.pad_y_px);
      return Number.isFinite(v) ? Math.max(0, Math.min(72, Math.round(v))) : (axis === 'x' ? 32 : 12);
    }

    function rmBoxTargets(stage, p) {
      const isPhone = rmPhoneLayout();
      const padX = 2 * rmPadPx(p, 'x');
      const padY = 2 * rmPadPx(p, 'y');
      const stageW = (stage && stage.clientWidth > 0) ? stage.clientWidth : window.innerWidth;
      const stageH = (stage && stage.clientHeight > 0) ? stage.clientHeight : window.innerHeight;
      const availW = Math.max(1, stageW - padX);
      const availH = Math.max(1, stageH - padY);
      const scrW = (window.screen && window.screen.availWidth) || stageW;
      const scrH = (window.screen && window.screen.availHeight) || stageH;
      const winChromeH = (!isPhone && window.outerHeight > window.innerHeight && Math.abs(window.outerWidth - window.innerWidth) <= 24)
        ? Math.min(160, window.outerHeight - window.innerHeight) : 0;
      const uiW = Math.max(0, window.innerWidth - stageW);
      const uiH = Math.max(0, window.innerHeight - stageH);
      // The width and height % are of the whole reading area; the margins only stop a box that would
      // come closer to the edge than they allow, so a margin change moves nothing else
      const refW = isPhone ? Math.max(1, stageW) : Math.max(stageW, Math.max(1, scrW - uiW));
      const refH = isPhone ? Math.max(1, stageH) : Math.max(stageH, Math.max(1, scrH - winChromeH - uiH));
      const wPct = Math.max(10, Math.min(100, Number(p.width_pct) || 75)) / 100;
      const hPct = Math.max(10, Math.min(100, Number(p.height_pct) || 85)) / 100;
      const swPct = Math.max(10, Math.min(100, Number(p.scroll_width_pct) || 75)) / 100;
      const shPct = Math.max(10, Math.min(100, Number(p.scroll_height_pct) || 85)) / 100;
      const targetW = Math.floor(Math.max(1, refW * wPct));
      const targetH = Math.floor(Math.max(1, refH * hPct));
      const scrollW = Math.floor(Math.max(1, refW * swPct));
      const scrollH = Math.floor(Math.max(1, refH * shPct));
      return {
        availW,
        availH,
        targetW,
        targetH,
        scrollW,
        scrollH,
        pageW: Math.floor(Math.max(1, Math.min(availW, targetW))),
        pageH: Math.floor(Math.max(1, Math.min(availH, targetH))),
      };
    }

    // The boxes that take a size from the stage by `inherit` (reader.css) are told each new one themselves:
    // Safari works their `inherit` out once and never again, so a page was as wide as the window, without margins
    const RM_SIZE_MANGA = '#rm-manga-stage.rm-manga-text, #rm-manga-stage:has(> .rm-manga-db-page)';
    const RM_SIZE_TAKERS = {
      '--rm-max-w': `#rm-epub-root, ${RM_SIZE_MANGA}, .rm-manga-db-page`,
      '--rm-max-h': `#rm-scroller, #rm-epub-root, ${RM_SIZE_MANGA}, .rm-manga-db-page`,
      '--rm-pad-x': '#rm-manga-stage.rm-manga-text',
      '--rm-pad-y': '#rm-scroller, #rm-manga-stage.rm-manga-text',
      '--rm-page-w': '#rm-scroller, #rm-epub-root', '--rm-page-h': '#rm-scroller, #rm-epub-root',
      '--rm-img-page-w': '#rm-scroller', '--rm-img-page-h': '#rm-scroller',
    };
    function rmSetSizes(stage, sizes) {
      for (const [name, px] of Object.entries(sizes)) {
        for (const el of [stage, ...stage.querySelectorAll(RM_SIZE_TAKERS[name])]) el.style.setProperty(name, px + 'px');
      }
    }
    function rmSyncBoxVars(stage, p) {
      if (!stage) return null;
      const pp = p || rmGetPrefs();
      const box = rmBoxTargets(stage, pp);
      rmSetSizes(stage, { '--rm-max-w': box.scrollW, '--rm-max-h': box.scrollH, '--rm-pad-x': rmPadPx(pp, 'x'), '--rm-pad-y': rmPadPx(pp, 'y') });
      return box;
    }
    // The sizes reach only the boxes that read them (reader.css @property). Those inside the
    // text, a picture capped by the page and a code box by its width, are given them one by one,
    // from the stage, before anything is measured. The reader's own buttons are left out: an
    // audiobook line's three icons would be hundreds a page, and no page is as small as an icon.
    const RM_SIZED_BOXES = [['img, svg', ['--rm-page-w', '--rm-page-h']], ['pre, p.rm-code-block, .rm-mdbox-code', ['--rm-code-w']]];
    function rmPassBoxSizes(stage, root) {
      for (const [sel, names] of RM_SIZED_BOXES) {
        const els = [...root.querySelectorAll(sel)].filter(el => !el.closest('[data-rm-ui]'));
        if (!els.length) continue;
        for (const name of names) {
          const v = stage.style.getPropertyValue(name);
          for (const el of els) {
            if (v) el.style.setProperty(name, v);
            else el.style.removeProperty(name);
          }
        }
      }
    }

    // A code box in vertical text (a pre, or a paragraph of code) is drawn across, and the browser
    // cannot carry one on to the next page or column, so a box taller than the page is cut before
    // a line into boxes that each fit. The pieces carry data-rm-code-split; every layout joins
    // them back and cuts again. The text and its order never change, so places, notes and
    // searches land where they did.
    const RM_CODE_SPLIT = 'data-rm-code-split';
    const RM_CODE_BOX = 'pre, p.rm-code-block';
    function rmJoinCodeInto(target, src) {
      const first = src.firstChild;
      const last = target.lastChild;
      if (first && first.nodeType === 1 && first.getAttribute(RM_CODE_SPLIT) === 'half'
        && last && last.nodeType === 1 && last.tagName === first.tagName) {
        rmJoinCodeInto(last, first);
        first.remove();
      }
      while (src.firstChild) target.appendChild(src.firstChild);
    }
    function rmJoinCodeBoxes(root) {
      if (!root) return;
      const conts = [...root.querySelectorAll(`[${RM_CODE_SPLIT}="cont"]`)];
      const heads = new Set();
      for (let i = conts.length - 1; i >= 0; i--) {
        const prev = conts[i].previousElementSibling;
        if (!prev || prev.tagName !== conts[i].tagName) {
          conts[i].removeAttribute(RM_CODE_SPLIT);
          continue;
        }
        rmJoinCodeInto(prev, conts[i]);
        conts[i].remove();
        heads.add(prev);
      }
      for (const pre of heads) if (pre.isConnected) pre.normalize();
    }
    function rmCutCodeAt(pre, text, offset) {
      let first = text.splitText(offset);
      for (let cur = first.parentNode; cur; cur = cur.parentNode) {
        const piece = cur.cloneNode(false);
        piece.removeAttribute('id');
        piece.setAttribute(RM_CODE_SPLIT, cur === pre ? 'cont' : 'half');
        for (let n = first; n;) {
          const next = n.nextSibling;
          piece.appendChild(n);
          n = next;
        }
        cur.after(piece);
        if (cur === pre) return piece;
        first = piece;
      }
      return null;
    }
    // Which lines start a new piece: each piece holds as many lines as fit in room, the last one
    // up to the box's end too; a line taller than the room gets a piece of its own. ys are the
    // line tops from the box's top, in order. Returns their indexes.
    function rmChooseCodeCuts(ys, end, room) {
      const chosen = [];
      let start = 0;
      let fit = -1;
      for (let i = 0; i <= ys.length; i++) {
        const last = i === ys.length;
        const y = last ? end : ys[i];
        if (y - start <= room) {
          if (!last) fit = i;
          continue;
        }
        if (fit >= 0) {
          chosen.push(fit);
          start = ys[fit];
          fit = -1;
          if (y - start <= room) {
            if (!last) fit = i;
            continue;
          }
        }
        if (last) break;
        chosen.push(i);
        start = y;
      }
      return chosen;
    }
    function rmSplitCodeBoxes(root, availH, stride) {
      const pres = root ? [...root.querySelectorAll(RM_CODE_BOX)].filter(pre => !pre.parentElement.closest(RM_CODE_BOX)) : [];
      if (!pres.length || !(availH > 80)) return 0;
      const rootCs = getComputedStyle(root);
      const rootTop = root.getBoundingClientRect().top + (parseFloat(rootCs.borderTopWidth) || 0) + (parseFloat(rootCs.paddingTop) || 0);
      const range = document.createRange();
      const inkRect = (node, i) => {
        range.setStart(node, i);
        range.setEnd(node, i + 1);
        return range.getClientRects()[0] || null;
      };
      const plans = [];
      for (const pre of pres) {
        const r = pre.getBoundingClientRect();
        if (r.height < 1) continue;
        let top = r.top - rootTop;
        if (stride) top = ((top % stride) + stride) % stride;
        const cs = getComputedStyle(pre);
        const px = k => parseFloat(cs[k]) || 0;
        const contentTop = r.top + px('borderTopWidth') + px('paddingTop');
        const room = availH - top - px('borderTopWidth') - px('paddingTop') - px('paddingBottom') - px('borderBottomWidth') - px('marginBottom');
        if (r.height <= availH - top + 0.5 || room < 40) continue;
        const lineH = parseFloat(cs.lineHeight) || 0;
        // A cut goes after the last line break before a line with text, so blank lines stay at the
        // end of a piece and every piece starts with its first line of code. A line is measured at
        // its first character, space or not: an indented line can wrap before its first letter.
        const cuts = [];
        let pending = null;
        let lineAt = null;
        let firstLead = null;
        let broken = false;
        const walker = document.createTreeWalker(pre, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT);
        for (let n = walker.nextNode(); n; n = walker.nextNode()) {
          if (n.nodeType === 1) {
            if (n.tagName === 'BR') {
              pending = { br: n };
              lineAt = null;
              broken = true;
            }
            continue;
          }
          const s = n.nodeValue;
          for (let i = 0; i < s.length; i++) {
            if (s[i] === '\n') {
              pending = { node: n, offset: i + 1 };
              lineAt = null;
              broken = true;
              continue;
            }
            if (!broken && firstLead === null) {
              const g = inkRect(n, i);
              if (g) firstLead = g.top - contentTop;
            }
            if (!pending) continue;
            if (!lineAt) {
              const g = inkRect(n, i);
              if (g) lineAt = { y: g.top - contentTop, lead: (lineH - g.height) / 2 };
            }
            if (lineAt && !/\s/.test(s[i])) {
              cuts.push({ at: pending, y: lineAt.y, lead: lineAt.lead });
              pending = null;
              lineAt = null;
            }
          }
        }
        // A y is a glyph's top, below its line's top by half the leading (measured on the first line
        // when it has a character); the end of the box is a line's bottom, so the last piece is
        // measured from its first line's top.
        const lead = Math.max(0, firstLead !== null ? firstLead : cuts.length ? cuts[0].lead : 0);
        const end = r.height - px('borderTopWidth') - px('paddingTop') - px('paddingBottom') - px('borderBottomWidth') + lead;
        const chosen = rmChooseCodeCuts(cuts.map(c => c.y), end, room).map(i => cuts[i]);
        if (chosen.length) plans.push({ pre, chosen });
      }
      let made = 0;
      for (const { pre, chosen } of plans) {
        for (let k = chosen.length - 1; k >= 0; k--) {
          const at = chosen[k].at;
          if (at.br) {
            const t = document.createTextNode('');
            at.br.after(t);
            rmCutCodeAt(pre, t, 0);
          } else {
            rmCutCodeAt(pre, at.node, at.offset);
          }
          made++;
        }
      }
      return made;
    }

    // A line hung out by a negative text-indent needs room on its start side, padding or margin on it
    // or on a block it is in: a book's CSS gives that room for the direction it was written in
    // (padding-top, written for vertical text, is no room when it is shown across), and the line ran
    // past the column's edge, cut off (発行者 and 発行所 of a colophon). Each block whose own first line
    // hangs further than its room is given the room it lacks; nothing else moves. Worked out again at
    // each layout, as a direction or text size changes the room.
    function rmRoomForHangs(root, vertical) {
      root.querySelectorAll('[data-rm-hang]').forEach(el => { el.style.removeProperty('padding-inline-start'); el.removeAttribute('data-rm-hang'); });
      const side = vertical ? 'Top' : 'Left';
      const ownsLine = el => [...el.childNodes].some(n => n.nodeType === 3 ? /\S/.test(n.textContent)
        : n.nodeType === 1 && /^(inline|ruby)/.test(getComputedStyle(n).display));
      for (const el of root.querySelectorAll('*')) {
        const cs = getComputedStyle(el);
        if (!cs.textIndent.endsWith('px')) continue;
        const hang = -parseFloat(cs.textIndent);
        if (!(hang > 0.5) || cs.display.startsWith('inline') || !ownsLine(el)) continue;
        let room = 0;
        for (let a = el; a && a !== root; a = a.parentElement) {
          const s = a === el ? cs : getComputedStyle(a);
          room += (parseFloat(s['padding' + side]) || 0) + (parseFloat(s['margin' + side]) || 0) + (parseFloat(s['border' + side + 'Width']) || 0);
        }
        if (hang - room <= 0.5) continue;
        el.style.setProperty('padding-inline-start', ((parseFloat(cs['padding' + side]) || 0) + hang - room) + 'px');
        el.dataset.rmHang = '1';
      }
    }

    function rmMeasurePagination(anchor = null) {
      const stage = document.getElementById('rm-stage');
      const scroller = rmScrollerEl();
      const root = document.getElementById('rm-epub-root');
      if (!stage || !scroller || !root) return;
      const p = rmGetPrefs();
      const box = rmSyncBoxVars(stage, p);
      if (rmHtmlPart(rmState.part) && rmState.part.media === 'epub') rmRoomForHangs(root, rmState.dir === 'vertical');

      if (rmState.layout === 'paginated') {
        const pageW = box.pageW;
        const pageH = box.pageH;
        const imgW = Math.max(220, stage.clientWidth - 2 * rmPadPx(p, 'x'));
        const imgH = Math.max(200, stage.clientHeight - 2 * rmPadPx(p, 'y'));
        rmSetSizes(stage, { '--rm-page-w': pageW, '--rm-page-h': pageH, '--rm-img-page-w': imgW, '--rm-img-page-h': imgH });
        rmPassBoxSizes(stage, root);
        rmResizeEpubImages({ pageW, pageH, imgW, imgH });
        const actW = scroller.clientWidth || pageW;
        const actH = scroller.clientHeight || pageH;
        rmState.pageW = actW;
        rmState.pageH = actH;
        if (root.classList.contains('rm-image-page')) {
          rmState.pageCount = 1;
          rmBreaksPartial = false;
          return;
        }
        const prevT = root.style.transform;
        root.style.transform = '';
        if (rmHtmlPart(rmState.part)) {
          // Clear prior breaks before locating stopNode so p.normalize() never detaches it.
          // During a slider drag, place sentence breaks through the page holding the anchor
          // so incomplete next-sentence text never flashes in; letting go finishes the remaining pages.
          rmClearSentenceBreaks(root);
          rmJoinCodeBoxes(root);
          stage.style.setProperty('--rm-code-w', Math.min(actW, pageW || actW) + 'px');
          rmPassBoxSizes(stage, root);
          if (rmState.dir === 'vertical') rmSplitCodeBoxes(root, Math.min(actH, pageH || actH), actH + RM_PAGE_GAP);
          let stopNode = null;
          if (rmDragActive && anchor && anchor.anchor_v) {
            const baseOff = rmState.secCharStarts[rmState.secIndex] || 0;
            const loc = rmLocateAnchorOffset(root, Math.max(0, (anchor.char_offset || 0) - baseOff), anchor.quote);
            if (loc) stopNode = loc.node;
          }
          rmBreaksPartial = rmApplySentencePageBreaks(root, scroller, actW, actH, rmState.dir === 'vertical', stopNode);
        } else {
          rmBreaksPartial = false;
        }
        if (rmState.dir === 'vertical') {
          const stride = actH + RM_PAGE_GAP;
          const totalH = scroller.scrollHeight;
          rmState.pageCount = Math.max(1, Math.ceil((totalH - 4 + RM_PAGE_GAP) / Math.max(1, stride)));
        } else {
          const stride = actW + RM_PAGE_GAP;
          const totalW = scroller.scrollWidth;
          rmState.pageCount = Math.max(1, Math.ceil((totalW - 4 + RM_PAGE_GAP) / Math.max(1, stride)));
        }
        root.style.transform = prevT;
      } else {
        rmState.pageCount = 1;
        rmResizeEpubImages();
        if (rmHtmlPart(rmState.part)) {
          rmJoinCodeBoxes(root);
          if (rmState.dir === 'vertical') {
            const cs = getComputedStyle(root);
            const padX = (parseFloat(cs.paddingLeft) || 0) + (parseFloat(cs.paddingRight) || 0);
            stage.style.setProperty('--rm-code-w', Math.max(160, scroller.clientWidth - padX) + 'px');
            rmPassBoxSizes(stage, root);
            rmSplitCodeBoxes(root, root.clientHeight - (parseFloat(cs.paddingTop) || 0) - (parseFloat(cs.paddingBottom) || 0), 0);
          }
        }
      }
      if (typeof rmSyncEdgeZones === 'function') rmSyncEdgeZones();
    }

    function rmReadScrollRatio() {
      if (rmState.layout === 'paginated') {
        const count = Math.max(1, rmState.sections.length);
        const pCount = Math.max(1, rmState.pageCount);
        const pIdx = Math.max(0, Math.min(pCount - 1, rmState.pageIndex));
        if (count === 1) return pCount > 1 ? pIdx / (pCount - 1) : 0;
        if (rmState.secIndex === count - 1 && pIdx === pCount - 1) return 1;
        return Math.min(1, (rmState.secIndex + (pCount > 1 ? 0.999 * pIdx / (pCount - 1) : 0)) / count);
      }
      return rmReadSectionRatio();
    }

    function rmRestoreScrollRatio(ratio) {
      const sc = rmScrollerEl();
      if (!sc) return;
      const r = Math.max(0, Math.min(1, Number(ratio) || 0));
      if (rmState.layout === 'paginated') {
        const count = Math.max(1, rmState.sections.length);
        const target = rmRatioToSection(r, count);
        if (count > 1 && target.secIndex !== rmState.secIndex) {
          rmRenderPaginatedSection(target.secIndex, target);
        } else {
          const pIdx = target.atEnd ? (rmState.pageCount - 1) : Math.min(rmState.pageCount - 1, Math.round(target.inSecRatio * Math.max(0, rmState.pageCount - 1)));
          rmApplyPaginatedOffset(pIdx);
        }
        return;
      }
      if (rmState.dir === 'vertical') {
        const maxD = Math.max(0, sc.scrollWidth - sc.clientWidth);
        rmSetRtlDist(sc, r * maxD, false);
      } else {
        const maxY = Math.max(0, sc.scrollHeight - sc.clientHeight);
        sc.scrollTo({ top: r * maxY, behavior: 'instant' });
      }
    }

    function rmTurnPage(delta) {
      rmClearDragAnchor();
      // A part that did not load is asked for again, whichever way the page turns: the next one would skip it
      if (rmState.failed) { rmLoadPart(rmState.partIndex, rmState.failed); return; }
      if (rmState.media === 'manga' && typeof rmTurnMangaPage === 'function') {
        rmTurnMangaPage(delta);
        return;
      }
      const sc = rmScrollerEl();
      if (!sc) return;
      if (rmState.layout === 'paginated') {
        if (rmBarAutoHideActive()) rmSetTopbarHidden(true);
        const nxt = rmState.pageIndex + delta;
        if (nxt < 0) {
          if (rmState.secIndex > 0) {
            rmRenderPaginatedSection(rmState.secIndex - 1, { atEnd: true });
            rmAnnounce(rmPageAnnounceText());
            rmScheduleSaveProgress();
          } else if (rmState.partIndex > 0) {
            rmLoadPart(rmState.partIndex - 1, { atEnd: true });
          }
          return;
        }
        if (nxt >= rmState.pageCount) {
          if (rmState.secIndex + 1 < rmState.sections.length) {
            rmRenderPaginatedSection(rmState.secIndex + 1, { inSecRatio: 0 });
            rmAnnounce(rmPageAnnounceText());
            rmScheduleSaveProgress();
          } else if (rmState.partIndex + 1 < rmState.files.length) {
            rmLoadPart(rmState.partIndex + 1, {});
          }
          return;
        }
        rmApplyPaginatedOffset(nxt);
        rmUpdateProgressUI();
        rmAnnounce(rmPageAnnounceText());
        rmScheduleSaveProgress();
        return;
      }
      if (rmState.dir === 'vertical') {
        rmSetRtlDist(sc, rmGetRtlDist(sc) + delta * Math.round(sc.clientWidth * 0.8), true);
        return;
      }
      sc.scrollBy({ top: delta * Math.round(sc.clientHeight * 0.85), behavior: 'smooth' });
    }

    function rmFindAnchor(scope, frag) {
      if (!scope || !frag) return null;
      const escId = s => (window.CSS && CSS.escape) ? CSS.escape(s) : s.replace(/["\\]/g, '\\$&');
      const cands = [frag];
      try {
        const dec = decodeURIComponent(frag);
        if (dec && dec !== frag) cands.push(dec);
      } catch (e) {}
      for (const f of cands) {
        try {
          const el = scope.querySelector(`[id="${escId('rm-ep-' + f)}"]`) || scope.querySelector(`[id="${escId(f)}"]`);
          if (el) return el;
        } catch (e) {}
      }
      return null;
    }

    // A link's target is its first character: the element's own box can begin a page earlier
    // (a note pushed to the next page, an empty anchor before a paragraph), the character cannot.
    function rmAnchorCharRect(el, root) {
      const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
      walker.currentNode = el;
      const range = document.createRange();
      for (let node = walker.nextNode(), n = 0; node && n < 200; node = walker.nextNode(), n++) {
        if (node.parentElement && node.parentElement.closest('rt, rp, .rm-sent-break')) continue;
        const i = node.nodeValue.search(/\S/);
        if (i < 0) continue;
        range.setStart(node, i);
        range.setEnd(node, i + 1);
        const r = [...range.getClientRects()].find(x => x.width >= 0.5 && x.height >= 0.5);
        if (r) return r;
      }
      return el.getBoundingClientRect();
    }

    function rmGoToAnchorInPart(member, frag, allowMemberFallback = false) {
      rmClearDragAnchor();
      const part = rmState.part;
      if (!rmHtmlPart(part)) return false;
      if (rmState.layout === 'paginated') {
        let secIdx = rmState.secIndex;
        if (member) {
          secIdx = (rmState.sectionMembers || []).indexOf(member);
          if (secIdx < 0) return false;
        }
        if (frag && !allowMemberFallback && secIdx !== rmState.secIndex) {
          const doc = rmParseSafeDoc(rmState.sections[secIdx] || '');
          if (!rmFindAnchor(doc.body, frag)) return false;
        }
        const prevSec = rmState.secIndex;
        if (secIdx !== rmState.secIndex) rmRenderPaginatedSection(secIdx, { inSecRatio: 0 });
        const root = document.getElementById('rm-epub-root');
        const el = rmFindAnchor(root, frag);
        if (frag && !el && !allowMemberFallback) {
          if (secIdx !== prevSec) rmRenderPaginatedSection(prevSec, { inSecRatio: 0 });
          return false;
        }
        const vertical = rmState.dir === 'vertical';
        const axisMid = r => vertical ? (r.top + r.bottom) * 0.5 : (r.left + r.right) * 0.5;
        let page = 0;
        if (el && root) {
          const rr = root.getBoundingClientRect();
          const off = axisMid(rmAnchorCharRect(el, root)) - (vertical ? rr.top : rr.left);
          const stride = (vertical ? rmState.pageH : rmState.pageW) + RM_PAGE_GAP;
          page = Math.max(0, Math.floor((off + RM_PAGE_GAP * 0.5) / Math.max(1, stride)));
        }
        rmApplyPaginatedOffset(page);
        // The page shown is the proof: a target still before or after it moves the page.
        const sc = rmScrollerEl();
        for (let i = 0; i < 3 && el && root && sc; i++) {
          const vr = sc.getBoundingClientRect();
          const c = axisMid(rmAnchorCharRect(el, root));
          const step = c > (vertical ? vr.bottom : vr.right) ? 1 : (c < (vertical ? vr.top : vr.left) ? -1 : 0);
          const nxt = rmState.pageIndex + step;
          if (!step || nxt < 0 || nxt >= rmState.pageCount) break;
          rmApplyPaginatedOffset(nxt);
        }
        rmUpdateProgressUI();
        rmScheduleSaveProgress();
        return true;
      }
      const root = document.getElementById('rm-epub-root');
      if (!root) return false;
      let scope = root;
      if (member) {
        const q = (window.CSS && CSS.escape) ? CSS.escape(member) : member;
        scope = root.querySelector(`section.rm-epub-spine[data-member="${q}"]`);
        if (!scope) return false;
      }
      const el = frag ? (rmFindAnchor(scope, frag) || (allowMemberFallback && member ? scope : null)) : (member ? scope : null);
      if (!el) return false;
      el.scrollIntoView({ block: 'start', inline: 'start', behavior: 'instant' });
      rmUpdateProgressUI();
      rmScheduleSaveProgress();
      return true;
    }

    const RM_LINK_SELECTOR = '#rm-epub-root a[data-rm-href], #rm-epub-root a[href^="#"], #rm-epub-root a[data-rm-custom-file], #rm-epub-root a[data-rm-url]';

    // A link in a Custom .md: a web address opens in a new tab, a page of the same work opens
    // in Reading mode, and Back returns to where the link was
    async function rmFollowCustomLink(a) {
      const url = a.getAttribute('data-rm-url');
      // Web and mail addresses alone, as the server marks them (reader_custom.py)
      if (url) {
        if (/^(?:https?:\/\/|mailto:)/i.test(url)) window.open(url, '_blank', 'noopener');
        else rmToast(t('rm_link_not_found'));
        return;
      }
      const file = a.getAttribute('data-rm-custom-file') || '';
      const idx = rmState.files.findIndex(f => f.file === file);
      if (idx < 0) {
        rmToast(t('rm_link_not_found'));
        return;
      }
      const beforePos = rmCapturePos();
      if (idx !== rmState.partIndex && !(await rmLoadPart(idx, {}))) return;
      rmPushLinkHistory(beforePos, rmCapturePos());
      saveMediaState();
      rmSaveProgressNow(false);
    }

    async function rmFollowLink(a) {
      if (a.hasAttribute('data-rm-url') || a.hasAttribute('data-rm-custom-file')) return rmFollowCustomLink(a);
      const target = a.getAttribute('data-rm-href') || '';
      const cut = target.indexOf('#');
      const member = target ? (cut >= 0 ? target.slice(0, cut) : target) : '';
      const frag = target ? (cut >= 0 ? target.slice(cut + 1) : '') : (a.getAttribute('href') || '').slice(1);
      const beforePos = rmCapturePos();
      if (rmGoToAnchorInPart(member, frag, false)) {
        rmPushLinkHistory(beforePos, rmCapturePos());
        saveMediaState();
        rmSaveProgressNow(false);
        return;
      }
      if (!member || !rmState.part || rmState.media !== 'epub') return;
      let res = null;
      try {
        const excl = rmState.part.source === 'file' ? '&exclude_source=1' : '';
        const r = await fetch(`/api/reading/resolve-link?file=${encodeURIComponent(rmState.part.file)}&target=${encodeURIComponent(target)}${excl}`);
        if (r.ok) res = await r.json();
      } catch (e) {}
      const idx = res ? rmState.files.findIndex(f => f.file === res.file) : -1;
      if (idx < 0) {
        rmToast(t('rm_link_not_found'));
        return;
      }
      if (idx !== rmState.partIndex && !(await rmLoadPart(idx, {}))) return;
      rmGoToAnchorInPart(member, frag, true);
      rmPushLinkHistory(beforePos, rmCapturePos());
      saveMediaState();
      rmSaveProgressNow(false);
    }

    // Stepping between chapters with the arrow keys or top-bar buttons remembers where each
    // chapter was left for this reading session, so an accidental step and return goes back to
    // the same place. Unvisited chapters, Contents and end-of-chapter buttons open at the start.
    function rmRememberPartPlace() {
      const curItem = rmState.files[rmState.partIndex];
      if (!curItem || !rmState.part || !rmState.drawn || rmState.partCtrl || rmState.part.file !== curItem.file) return;
      if (rmState.media !== 'manga' && !document.getElementById('rm-epub-root')) return;
      const anchor = rmReadAnchor();
      if (anchor) rmState.partMemory.set(curItem.file, anchor);
    }

    function rmStepPart(delta, remember = true) {
      const nxt = rmState.partIndex + delta;
      if (nxt < 0 || nxt >= rmState.files.length) return;
      if (remember) {
        rmRememberPartPlace();
        const saved = rmState.partMemory.get(rmState.files[nxt].file);
        if (saved) {
          rmLoadPart(nxt, {
            targetAnchor: saved.anchor_v ? saved : null,
            targetRatio: saved.scroll_ratio,
            targetPage: saved.page || 1,
          });
          return;
        }
      }
      rmLoadPart(nxt, {});
    }

    let rmWheelLock = 0;
    function rmBindStageInteractions() {
      const sc = rmScrollerEl();
      const stage = document.getElementById('rm-stage');
      if (!sc || !stage) return;

      sc.onscroll = () => {
        if (rmState.layout !== 'paginated') {
          if (!rmDragActive && Date.now() >= rmBarIgnoreScrollUntil) rmClearDragAnchor();
          rmScheduleProgressUI();
          rmScheduleSaveProgress();
          rmOnBarScroll();
        }
      };

      // A sideways swipe is the browser's: Back and Forward. Up and down turn and scroll.
      stage.onwheel = e => {
        if (e.ctrlKey || Math.abs(e.deltaX) > Math.abs(e.deltaY)) return;
        if (rmState.layout === 'paginated') {
          const raw = e.deltaY;
          if (Math.abs(raw) < 4) return;
          e.preventDefault();
          if (rmGetPrefs().scroll_turn_page === false) return;
          // With text selected only the keys and the edge taps turn the page: a wheel would carry the selection away
          if (rmTextSelected()) return;
          const now = Date.now();
          if (now - rmWheelLock < 120) return;
          rmWheelLock = now;
          rmTurnPage(raw > 0 ? 1 : -1);
          return;
        }
        if (rmState.dir === 'vertical') {
          const delta = e.deltaY;
          if (!delta) return;
          e.preventDefault();
          rmSetRtlDist(sc, rmGetRtlDist(sc) + delta, false);
        }
      };

      stage.onmousemove = e => {
        if (!rmEdgeNavActive() || e.target.closest('a, button, input, summary')) {
          rmSetEdgeHint(null);
          return;
        }
        rmSetEdgeHint(rmEdgeHitSide(e.clientX, stage));
      };
      stage.onmouseleave = () => rmSetEdgeHint(null);

      stage.onmousedown = e => {
        if (e.button === 0 && rmEdgeNavActive() && !e.target.closest('a, button, input, summary') && rmEdgeHitSide(e.clientX, stage)) {
          e.preventDefault();
        }
      };

      stage.onclick = e => {
        const link = e.target.closest(RM_LINK_SELECTOR);
        if (link) {
          e.preventDefault();
          rmFollowLink(link);
          return;
        }
        if (e.target.closest('a, button, input, summary')) return;
        const side = rmEdgeHitSide(e.clientX, stage);
        if (rmEdgeNavActive() && side) {
          if (rmEdgeTapSelection()) return;
          const forward = rmState.dir === 'vertical' ? side === 'left' : side === 'right';
          rmTurnPage(forward ? 1 : -1);
          return;
        }
        if (window.getSelection && String(window.getSelection()).trim()) return;
        const isTouchOnly = window.matchMedia && window.matchMedia('(hover: none)').matches;
        if (isTouchOnly && rmGetPrefs().furigana === 'hover') {
          const ruby = e.target.closest('ruby');
          if (ruby) {
            const was = ruby.classList.contains('rm-ruby-open');
            stage.querySelectorAll('ruby.rm-ruby-open').forEach(r => r.classList.remove('rm-ruby-open'));
            if (!was) ruby.classList.add('rm-ruby-open');
            rmSyncFuriganaAria();
            return;
          }
          stage.querySelectorAll('ruby.rm-ruby-open').forEach(r => r.classList.remove('rm-ruby-open'));
          rmSyncFuriganaAria();
        }
      };

      // A tap on a link inside the book follows it and Yomitan reads nothing. Yomitan reads the
      // word under the finger when it lifts, before the click, so the point is covered from the
      // touch on and the click that lands on the cover follows the link. A mouse is left alone.
      stage.onpointerdown = e => {
        if ((e.pointerType !== 'touch' && e.pointerType !== 'pen') || !e.isPrimary) return;
        const link = e.target.closest(RM_LINK_SELECTOR);
        if (!link) return;
        const el = makeShield(e.clientX, e.clientY, 48);
        const done = () => { clearTimeout(timer); el.remove(); stage.removeEventListener('pointercancel', done); };
        const timer = setTimeout(done, 1000);
        el.onclick = ev => { ev.preventDefault(); ev.stopPropagation(); done(); rmFollowLink(link); };
        stage.addEventListener('pointercancel', done);
        (stage.closest('.rm-dialog') || document.body).appendChild(el);
      };

      stage.ontouchstart = e => {
        if (e.touches.length !== 1) return;
        rmState.touchStart = { x: e.touches[0].clientX, y: e.touches[0].clientY, t: Date.now(), sel: rmTextSelected() };
      };
      stage.ontouchend = e => {
        if (!rmState.touchStart || rmState.layout !== 'paginated' || !e.changedTouches.length) return;
        const dx = e.changedTouches[0].clientX - rmState.touchStart.x;
        const dy = e.changedTouches[0].clientY - rmState.touchStart.y;
        const dt = Date.now() - rmState.touchStart.t;
        const hadSel = rmState.touchStart.sel;
        rmState.touchStart = null;
        if (rmGetPrefs().scroll_turn_page === false) return;
        // With text selected, before the swipe or after it, a swipe turns nothing: only the keys and the edge taps do
        if (hadSel || rmTextSelected()) return;
        if (dt < 500 && Math.abs(dx) > 48 && Math.abs(dx) > Math.abs(dy) * 1.5) {
          const forward = rmState.dir === 'vertical' ? dx > 0 : dx < 0;
          rmTurnPage(forward ? 1 : -1);
        }
      };
    }

    // Scrolling fires every frame and the progress line reads the anchor from the whole chapter's
    // text, so it updates at most every 120 ms.
    let rmProgressTimer = null;
    function rmScheduleProgressUI() {
      if (rmProgressTimer) return;
      rmProgressTimer = setTimeout(() => {
        rmProgressTimer = null;
        if (isReadingModeOpen()) rmUpdateProgressUI();
      }, 120);
    }

    function rmRectAfterEnd(r, vr, vertical, paginated) {
      if (paginated) return vertical ? (r.top > vr.bottom - 2) : (r.left > vr.right - 2);
      if (vertical) return r.right <= vr.left + 2;
      return r.top >= vr.bottom - 2;
    }

    // The footer counts the text read up to the end of the screen, so the last page shows 100%;
    // the saved place stays the first character on screen (rmReadAnchor).
    function rmReadEndOffset() {
      const sc = rmScrollerEl();
      const root = document.getElementById('rm-epub-root');
      if (!sc || !root) return null;
      const { nodes } = rmCollectAnchorNodes(root);
      const paginated = rmState.layout === 'paginated';
      const baseOff = (paginated && rmState.secCharStarts[rmState.secIndex]) || 0;
      // A page view's section with no text (a picture) has read what comes before it: the share of
      // sections it would give instead goes back, 100% on a section and 50% on the picture after it
      if (!nodes.length) return paginated && rmState.sections.length > 1 ? baseOff : null;
      const vr = sc.getBoundingClientRect();
      const vertical = rmState.dir === 'vertical';
      const range = document.createRange();
      const after = (entry, i) => {
        const at = i > 0 && rmIsLowSurrogate(entry.text.charCodeAt(i)) ? i - 1 : i;
        range.setStart(entry.node, at);
        range.setEnd(entry.node, Math.min(entry.text.length, at + (entry.text.codePointAt(at) > 0xffff ? 2 : 1)));
        const r = range.getBoundingClientRect();
        if (!r || (r.width < 0.2 && r.height < 0.2)) return false;
        return rmRectAfterEnd(r, vr, vertical, paginated);
      };
      const firstChar = entry => rmRawIdxFromNonWs(entry.text, 0);
      let lo = 0, hi = nodes.length;
      while (lo < hi) {
        const mid = (lo + hi) >> 1;
        if (after(nodes[mid], firstChar(nodes[mid]))) hi = mid;
        else lo = mid + 1;
      }
      if (lo === 0) return baseOff;
      const entry = nodes[lo - 1];
      let a = firstChar(entry), b = entry.text.length;
      while (a < b) {
        const mid = (a + b) >> 1;
        if (RM_ANCHOR_WS_RE.test(entry.text[mid]) || !after(entry, mid)) a = mid + 1;
        else b = mid;
      }
      return baseOff + entry.cumStart + Math.min(entry.nonWsLen, rmCountNonWs(entry.text, a));
    }

    function rmUpdateProgressUI() {
      const leftEl = document.getElementById('rm-foot-left');
      const rightEl = document.getElementById('rm-foot-right');
      const fillEl = document.getElementById('rm-progress-fill');
      if (!leftEl || !rightEl || !fillEl || !rmState.part) return;
      document.getElementById('rm-footer')?.classList.add('rm-footer-ready');
      if (typeof rmNotesFollowPlace === 'function') rmNotesFollowPlace();
      if (rmState.media === 'manga') {
        const total = Math.max(1, (rmState.part.pages || []).length);
        const cur = Math.max(1, Math.min(total, rmState.mangaPage));
        const pct = cur >= total ? 100 : Math.floor((cur / total) * 100);
        leftEl.textContent = t('rm_page_of', { a: fmt(cur), b: fmt(total) });
        rightEl.textContent = `${t('rm_part_of', { a: fmt(rmState.partIndex + 1), b: fmt(rmState.files.length) })} · ${pct}%`;
        fillEl.style.width = pct + '%';
        return;
      }
      const totalChars = rmState.totalPlainChars || rmState.part.char_count || 0;
      const endOff = totalChars > 0 ? rmReadEndOffset() : null;
      const atEnd = endOff == null && (rmState.layout === 'paginated'
        ? (rmState.secIndex >= Math.max(1, rmState.sections.length) - 1 && rmState.pageIndex >= Math.max(1, rmState.pageCount) - 1)
        : (() => {
            const sc = rmScrollerEl();
            if (!sc) return false;
            const max = rmState.dir === 'vertical' ? (sc.scrollWidth - sc.clientWidth) : (sc.scrollHeight - sc.clientHeight);
            return max <= 2 || rmReadSectionRatio() >= 0.999;
          })());
      const readChars = endOff != null ? Math.min(totalChars, endOff) : Math.round(totalChars * (atEnd ? 1 : rmReadScrollRatio()));
      const ratio = endOff != null ? readChars / totalChars : (atEnd ? 1 : rmReadScrollRatio());
      const pct = ratio >= 1 ? 100 : Math.floor(ratio * 100);
      if (rmState.layout === 'paginated') {
        const sCount = Math.max(1, rmState.sections.length);
        if (sCount > 1 && rmState.pageCount === 1) {
          leftEl.textContent = t('rm_page_of', { a: fmt(rmState.secIndex + 1), b: fmt(sCount) });
        } else if (sCount > 1) {
          leftEl.textContent = `${fmt(rmState.secIndex + 1)}/${fmt(sCount)} · ${t('rm_page_of', { a: fmt(rmState.pageIndex + 1), b: fmt(rmState.pageCount) })}`;
        } else {
          leftEl.textContent = t('rm_page_of', { a: fmt(rmState.pageIndex + 1), b: fmt(rmState.pageCount) });
        }
      } else {
        leftEl.textContent = totalChars ? `${t('rm_chars', { n: fmt(readChars) })} / ${t('rm_chars', { n: fmt(totalChars) })}` : '';
      }
      rightEl.textContent = `${t('rm_part_of', { a: fmt(rmState.partIndex + 1), b: fmt(rmState.files.length) })} · ${pct}%`;
      fillEl.style.width = pct + '%';
    }

    function rmToggleFooterMin() {
      const f = document.getElementById('rm-footer');
      if (f) f.classList.toggle('rm-footer-min');
    }

    function rmScheduleSaveProgress() {
      rmScheduleRestSnap();
      clearTimeout(rmState.saveTimer);
      rmState.saveTimer = setTimeout(() => rmSaveProgressNow(false), 700);
    }

    // The place saved, and true once the server kept it; false when it did not or nothing was saved.
    // A look (rmState.peek) saves nothing: its work stays out of 続きから読む until 保存 (rmKeepVisit).
    // Nor does a part not drawn yet: what stands on the screen is not its place
    function rmSaveProgressNow(useKeepalive) {
      if (rmState.peek || !rmState.drawn) return Promise.resolve(false);
      if (!rmState.part || !rmState.media || !rmState.folder) return Promise.resolve(false);
      if (!isReadingModeOpen() && !useKeepalive) return Promise.resolve(false);
      if (rmState.part.file !== (rmState.files[rmState.partIndex] || {}).file) return Promise.resolve(false);
      const patch = rmPlacePatch();
      // The place the server has is not sent again: a page left open here and closed later would put its
      // old place over the one read on to in another tab or on another device
      const key = rmPlaceKey(patch);
      if (key === rmState.savedKey) return Promise.resolve(true);
      const old = rmState.placeSent;
      // On its way already. The page going, it is sent once more: a save still waiting in the browser
      // goes with the page
      if (old && old.key === key && old.going && !useKeepalive) return old.going;
      rmState.savedKey = '';
      const place = old && old.key === key ? old
        : { key, n: ++rmPlaceCount, at: Date.now(), media: rmState.media, folder: rmState.folder, work: patch, going: null, kept: false };
      rmState.placeSent = rmPlaceLast = place;
      rmState.work = { ...(rmState.work || {}), ...patch };
      try { sessionStorage.setItem(RM_HERE_KEY, JSON.stringify({ media: rmState.media, folder: rmState.folder, work: patch })); } catch (e) {}
      return rmSendPlace(place, useKeepalive);
    }
    // `sent` lets the server leave out a save that comes too late: which page, its count of places, and how
    // long ago the reader came to this one
    const rmPageId = Math.random().toString(36).slice(2) + Date.now().toString(36);
    let rmPlaceCount = 0, rmPlaceLast = null;
    function rmSendPlace(place, useKeepalive) {
      const { media, folder, work } = place;
      const sent = { tab: rmPageId, n: place.n, ago: Math.max(0, Date.now() - place.at) };
      let req;
      try {
        req = fetch('/api/reading/state', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', ...API_HEADERS },
          body: JSON.stringify({ media, folder, work, sent }),
          keepalive: !!useKeepalive,
        });
      } catch (e) { return Promise.resolve(false); }
      const going = req.then(okJson).then(res => !!(res && res.ok)).catch(() => false).then(ok => {
        if (place.going === going) place.going = null;
        if (ok) {
          place.kept = true;
          if (rmState.placeSent === place) rmState.savedKey = place.key;
        }
        return ok;
      });
      place.going = going;
      return going;
    }
    // The page goes: the place on the screen, or the closed reader's last one if its save is still on its way
    function rmSavePlaceLeaving() {
      if (isReadingModeOpen()) rmSaveProgressNow(true);
      else if (rmPlaceLast && rmPlaceLast.going && !rmPlaceLast.kept) rmSendPlace(rmPlaceLast, true);
    }
    // The place on the screen as it is saved
    function rmPlacePatch() {
      const anchor = rmLayoutAnchor();
      const ratio = anchor
        ? anchor.scroll_ratio
        : (rmState.media === 'manga'
          ? (rmState.mangaPage - 1) / Math.max(1, (rmState.part.pages || []).length - 1)
          : rmReadScrollRatio());
      const patch = {
        file: rmState.part.file,
        part_index: rmState.partIndex,
        anchor_v: 1,
        scroll_ratio: ratio,
        char_offset: anchor ? (anchor.char_offset || 0) : Math.round((rmState.part.char_count || 0) * ratio),
        sec_index: anchor ? (anchor.sec_index || 0) : (rmState.secIndex || 0),
        quote: anchor ? (anchor.quote || '') : '',
        page: rmState.media === 'manga' ? ((anchor && anchor.page) || rmState.mangaPage) : (rmState.pageIndex + 1),
      };
      // Each save names its own page_frac and edge, null for none, so one from another layout
      // is not left behind.
      patch.page_frac = (anchor && anchor.page_frac != null) ? anchor.page_frac : null;
      patch.edge = (rmState.layout !== 'paginated' && anchor && typeof anchor.edge === 'number') ? anchor.edge : null;
      patch.past = (anchor && anchor.past) || null;
      return patch;
    }
    function rmPlaceKey(p) {
      const n = v => Number(v) || 0;
      return JSON.stringify([p.file, n(p.char_offset), n(p.sec_index), n(p.past), p.edge == null ? '' : n(p.edge), n(p.page_frac),
        rmState.media === 'manga' ? n(p.page) : 0, rmState.totalPlainChars > 0 || rmState.media === 'manga' ? 0 : n(p.scroll_ratio)]);
    }
    // The place this tab last saved, for its own reload when the work was read on elsewhere meanwhile
    const RM_HERE_KEY = 'aobana_rm_here';
    function rmPlaceHere(file) {
      try {
        const kept = JSON.parse(sessionStorage.getItem(RM_HERE_KEY) || 'null');
        return kept && kept.media === rmState.media && kept.folder === rmState.folder && kept.work.file === file ? kept.work : null;
      } catch (e) { return null; }
    }

    // A look's note, bottom right over the page, with 保存; gone once the visit counts or the reader closes
    function rmShowPeekNote() {
      const dlg = document.getElementById('reading-mode');
      if (!dlg) return;
      let el = document.getElementById('rm-peek-note');
      if (!rmState.peek || !rmState.open) { if (el) el.hidden = true; return; }
      if (!el) {
        el = document.createElement('div');
        el.id = 'rm-peek-note';
        el.className = 'rm-peek-note';
        el.setAttribute('role', 'status');
        el.innerHTML = `<span>${esc(t('rm_peek_note'))}</span><button type="button" class="btn primary" onclick="rmKeepVisit(this)">${esc(t('rm_peek_save'))}</button>`;
        const main = document.getElementById('rm-main') || dlg;
        main.appendChild(el);
        // The banner of a part read another way stands above it (reader.css .rm-fallback-banner)
        if (window.ResizeObserver) new ResizeObserver(() => main.style.setProperty('--rm-peek-room', (el.offsetHeight ? el.offsetHeight + 8 : 0) + 'px')).observe(el);
      }
      el.querySelector('button').disabled = false;
      el.hidden = false;
    }

    // 保存 on a look's note: the place shown is saved, and the visit counts as reading from now on.
    // A save that fails keeps the note, and the look, to try again
    async function rmKeepVisit(btn) {
      if (!rmState.peek) return true;
      if (btn) btn.disabled = true;
      rmState.peek = false;
      rmState.placeSent = null;
      const ok = await rmWhenDrawn() && await rmSaveProgressNow(false);
      if (!ok) {
        if (isReadingModeOpen()) rmState.peek = true;
        if (btn) btn.disabled = false;
        if (Date.now() - (showFileBusy.at || 0) > 1500) rmToast(t('rm_peek_failed'));
        return false;
      }
      rmShowPeekNote();
      rmToast(t('rm_peek_saved'));
      if (typeof saveMediaState === 'function') saveMediaState();
      try {
        const base = (history.state && typeof history.state === 'object') ? history.state : null;
        if (base && base.rmSession) history.replaceState({ ...base, rmPos: rmCapturePos() }, '');
      } catch (e) {}
      if (typeof tellPlace === 'function') tellPlace();
      return true;
    }

    function rmSetDir(mode) {
      const nextDir = (mode === 'vertical' || mode === 'horizontal') ? mode : 'auto';
      return rmUpdatePrefs({ writing_mode: nextDir });
    }

    function rmSetLayout(layout) {
      if (layout !== 'paginated' && layout !== 'continuous') return;
      return rmUpdatePrefs({ layout });
    }

    async function rmSaveWorkOverride(patch) {
      rmState.work = { ...(rmState.work || {}), ...patch };
      const needsRelayout = patch && ('writing_mode' in patch || 'layout' in patch);
      if (needsRelayout) rmApplyPrefsToDom(true);
      await apiPost('/api/reading/state', { media: rmState.media, folder: rmState.folder, work: patch }).catch(() => null);
    }
