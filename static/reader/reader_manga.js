    let rmMangaStageObs = null;
    let rmMangaStripObs = null;
    const rmPz = {
      scale: 1, fitScale: 1, tx: 0, ty: 0, imgW: 0, imgH: 0,
      dragging: false, captured: false, pointerId: null, moved: false,
      startX: 0, startY: 0, origTx: 0, origTy: 0,
    };

    // No button to undo a zoom: a double click or double tap does it.
    function rmSyncZoomPill() {
      const mStage = document.getElementById('rm-manga-stage');
      const zoomed = rmState.media === 'manga' && rmPz.imgW > 0 && rmPz.scale > rmPz.fitScale * 1.04
        && !(mStage && mStage.classList.contains('rm-manga-strip'));
      // Zoomed, a one-finger drag pans the page: the browser takes no touch scroll of its own (reader.css .rm-zoomed)
      if (mStage) mStage.classList.toggle('rm-zoomed', zoomed);
      if (zoomed) rmSetEdgeHint(null);
    }

    // A box stays open while text in it is selected, though the pointer has left it
    function rmSyncBoxSelection() {
      const sel = window.getSelection && window.getSelection();
      const live = !!(sel && sel.rangeCount && !sel.isCollapsed && String(sel).trim());
      document.querySelectorAll('#rm-manga-stage .rm-text-box').forEach(box => {
        box.classList.toggle('rm-selkeep', live && sel.containsNode(box, true));
      });
    }
    document.addEventListener('selectionchange', rmSyncBoxSelection);

    // A click or tap away from an open box or a selection clears both; it turns no page
    function rmClearOpenBoxes(mStage) {
      const open = mStage.querySelectorAll('.rm-text-box.rm-hovered, .rm-text-box.rm-selkeep');
      const selected = rmTextSelected();
      if (!open.length && !selected) return false;
      if (selected) window.getSelection().removeAllRanges();
      open.forEach(x => x.classList.remove('rm-hovered', 'rm-selkeep'));
      return true;
    }

    function rmBuildMokuroPageEl(pg) {
      if (!pg.image_url) {
        const card = document.createElement('div');
        card.className = 'rm-manga-db-page';
        card.dataset.page = String(pg.page);
        // In Japanese the page number stands upright up to three digits (12 ページ); English stays sideways as a whole
        const num = String(pg.page);
        const label = LANG === 'ja' && /^[0-9]{1,3}$/.test(num)
          ? esc(t('page_n', { n: '#' })).replace('#', `<span class="rm-tcy">${num}</span>`)
          : esc(t('page_n', { n: fmt(pg.page) }));
        const head = `<div class="rm-manga-db-head">${label}</div>`;
        const body = (pg.blocks || []).map(b => `<p class="rm-db-line">${b.html || esc(b.text || '')}</p>`).join('') || `<p class="muted">${esc(t('rm_no_content'))}</p>`;
        card.innerHTML = head + body;
        card.querySelectorAll('.rm-db-line').forEach((el, i) => { el.rmLine = pg.blocks[i].text || ''; });
        rmAutoTcy(card);
        return card;
      }
      const pageEl = document.createElement('div');
      pageEl.className = 'rm-mokuro-page';
      pageEl.dataset.page = String(pg.page);
      const imgW = pg.img_width || 1000;
      const imgH = pg.img_height || 1400;
      pageEl.style.width = imgW + 'px';
      pageEl.style.height = imgH + 'px';
      pageEl.style.backgroundImage = `url("${pg.image_url}")`;
      pageEl.rmImage = pg.image_url;

      const valid = (pg.blocks || []).filter(b => b.box && b.box.length === 4);
      const indexed = valid.map((b, i) => ({ b, i, area: Math.max(1, (b.box[2] - b.box[0]) * (b.box[3] - b.box[1])) }));
      indexed.sort((a, c) => c.area - a.area);
      const zMap = new Map();
      indexed.forEach((it, rank) => zMap.set(it.i, 10 + rank));

      valid.forEach((blk, idx) => {
        const [xmin, ymin, xmax, ymax] = blk.box;
        const w = Math.max(4, xmax - xmin);
        const h = Math.max(4, ymax - ymin);
        const fs = Math.max(12, Math.min(32, blk.font_size || 16));
        const boxEl = document.createElement('div');
        boxEl.className = 'rm-text-box';
        boxEl.rmLine = blk.text || '';
        boxEl.style.left = xmin + 'px';
        boxEl.style.top = ymin + 'px';
        boxEl.style.width = w + 'px';
        boxEl.style.height = h + 'px';
        boxEl.style.fontSize = fs + 'px';
        boxEl.style.zIndex = String(zMap.get(idx) || 10);
        if (blk.vertical) boxEl.style.writingMode = 'vertical-rl';

        // One <p> per box, one inline span per OCR line: the line breaks come from CSS, so Yomitan reads a box as one sentence.
        const rawLines = (blk.lines && blk.lines.length) ? blk.lines : [blk.text || ''];
        const pEl = document.createElement('p');
        for (const ln of rawLines) {
          const lineEl = document.createElement('span');
          lineEl.className = 'rm-ocr-line';
          lineEl.textContent = ln;
          pEl.appendChild(lineEl);
        }
        boxEl.appendChild(pEl);
        // A tap opens a box, as hovering does with a mouse; a click never pins one
        boxEl.addEventListener('click', ev => {
          ev.stopPropagation();
          const touch = ev.pointerType ? ev.pointerType !== 'mouse' : !(window.matchMedia && window.matchMedia('(hover: hover)').matches);
          if (touch && rmGetPrefs().manga_boxes === 'hover' && !boxEl.classList.contains('rm-hovered')) {
            document.querySelectorAll('.rm-text-box.rm-hovered').forEach(x => x.classList.remove('rm-hovered'));
            boxEl.classList.add('rm-hovered');
          }
        });
        pageEl.appendChild(boxEl);
      });
      return pageEl;
    }

    function rmApplyPzTransform() {
      const canvas = document.getElementById('rm-mokuro-canvas');
      const mStage = document.getElementById('rm-manga-stage');
      if (!canvas || !mStage || !rmPz.imgW || !rmPz.imgH) return;
      const sw = mStage.clientWidth;
      const sh = mStage.clientHeight;
      const cw = rmPz.imgW * rmPz.scale;
      const ch = rmPz.imgH * rmPz.scale;
      if (cw <= sw) rmPz.tx = (sw - cw) / 2;
      else rmPz.tx = Math.min(0, Math.max(sw - cw, rmPz.tx));
      if (ch <= sh) rmPz.ty = (sh - ch) / 2;
      else rmPz.ty = Math.min(0, Math.max(sh - ch, rmPz.ty));
      canvas.style.transform = `translate(${rmPz.tx}px, ${rmPz.ty}px) scale(${rmPz.scale})`;
      rmSyncZoomPill();
      rmSyncEdgeZones();
    }

    function rmMangaFit(preserveZoom) {
      const mStage = document.getElementById('rm-manga-stage');
      if (!mStage || mStage.classList.contains('rm-manga-strip') || !rmPz.imgW || !rmPz.imgH) {
        if (mStage && mStage.classList.contains('rm-manga-strip')) rmResizeStripPages();
        rmSyncZoomPill();
        return;
      }
      const sw = Math.max(100, mStage.clientWidth - 4);
      const sh = Math.max(100, mStage.clientHeight - 4);
      // By 画像の大きさ, as the strip: at 100% all the room, never over the page's own size; a zoom by hand goes past it
      const { share, grow } = rmImageLimits(rmImageScale(rmGetPrefs(), 'page_image_scale'));
      const newFit = Math.min(Math.max(100, sw * share) / rmPz.imgW, Math.max(100, sh * share) / rmPz.imgH, grow);
      const wasZoomed = rmPz.scale > rmPz.fitScale * 1.03;
      rmPz.fitScale = newFit;
      if (!preserveZoom || !wasZoomed) {
        rmPz.scale = newFit;
        rmPz.tx = (mStage.clientWidth - rmPz.imgW * newFit) / 2;
        rmPz.ty = (mStage.clientHeight - rmPz.imgH * newFit) / 2;
      }
      rmApplyPzTransform();
    }

    function rmZoomMangaAt(clientX, clientY, targetScale) {
      const mStage = document.getElementById('rm-manga-stage');
      if (!mStage || !rmPz.imgW) return;
      const rect = mStage.getBoundingClientRect();
      const px = clientX - rect.left;
      const py = clientY - rect.top;
      let nextScale = Math.max(rmPz.fitScale, Math.min(rmPz.fitScale * 5, targetScale));
      if (nextScale <= rmPz.fitScale * 1.03) {
        rmMangaFit(false);
        return;
      }
      const ratio = nextScale / rmPz.scale;
      rmPz.tx = px - (px - rmPz.tx) * ratio;
      rmPz.ty = py - (py - rmPz.ty) * ratio;
      rmPz.scale = nextScale;
      rmApplyPzTransform();
    }

    function rmResizeStripPages() {
      const mStage = document.getElementById('rm-manga-stage');
      if (!mStage) return;
      const p = rmGetPrefs();
      const { share, grow } = rmImageLimits(rmImageScale(p));
      const availW = Math.max(200, mStage.clientWidth - 16);
      const targetW = Math.max(120, Math.round(availW * share));
      mStage.querySelectorAll('.rm-mokuro-strip-item').forEach(wrap => {
        const iw = parseFloat(wrap.dataset.iw || '1000');
        const ih = parseFloat(wrap.dataset.ih || '1400');
        const s = Math.min(grow, targetW / Math.max(1, iw));
        wrap.style.width = Math.round(iw * s) + 'px';
        wrap.style.height = Math.round(ih * s) + 'px';
        const pgEl = wrap.firstElementChild;
        if (pgEl) pgEl.style.transform = `scale(${s})`;
      });
    }

    function rmRenderMangaPart(opts = {}) {
      const part = rmState.part;
      const stage = document.getElementById('rm-stage');
      if (!part || !stage) return;
      if (rmMangaStageObs) rmMangaStageObs.disconnect();
      if (rmMangaStripObs) rmMangaStripObs.disconnect();
      rmSetEdgeHint(null);

      const pages = part.pages || [];
      stage.classList.remove('rm-vertical', 'rm-horizontal', 'rm-paginated', 'rm-continuous');
      stage.onmousemove = null;
      stage.onmouseleave = null;
      stage.onclick = null;
      stage.onwheel = null;
      stage.onmousedown = null;
      stage.ontouchstart = null;
      stage.ontouchend = null;
      if (!pages.length) {
        stage.innerHTML = `<div class="status-line" style="padding:3em;text-align:center;">${esc(t('rm_no_content'))}</div>`;
        rmSyncZoomPill();
        rmUpdateProgressUI();
        return;
      }
      let pno = opts.atEnd ? pages.length : (opts.targetPage || 1);
      pno = Math.max(1, Math.min(pages.length, pno));
      rmState.mangaPage = pno;

      const p = rmGetPrefs();
      const isStrip = rmMangaIsStrip(p, part);
      const isText = rmMangaIsText(part);
      const vText = isText && rmMangaTextVertical(p);
      stage.innerHTML = `<div class="rm-manga-stage ${isStrip ? 'rm-manga-strip' : ''} ${isText ? 'rm-manga-text' : ''} ${vText ? 'rm-manga-vtext' : ''}" id="rm-manga-stage"></div>`;
      const mStage = document.getElementById('rm-manga-stage');

      if (window.ResizeObserver) {
        rmMangaStageObs = new ResizeObserver(() => {
          rmMangaFit(true);
          // The window's size changes: the strip's pages change theirs at once, and the place stays under the eyes
          if (isStrip && rmResizeAnchor && rmResizeTimer) rmRestoreAnchorAt(rmResizeAnchor);
        });
        rmMangaStageObs.observe(mStage);
      }

      if (isStrip) {
        rmPz.imgW = 0; rmPz.imgH = 0; rmPz.scale = 1; rmPz.fitScale = 1; rmSyncZoomPill();
        for (const pg of pages) {
          if (!pg.image_url) {
            mStage.appendChild(rmBuildMokuroPageEl(pg));
          } else {
            const wrap = document.createElement('div');
            wrap.className = 'rm-mokuro-strip-item';
            wrap.dataset.page = String(pg.page);
            wrap.dataset.iw = String(pg.img_width || 1000);
            wrap.dataset.ih = String(pg.img_height || 1400);
            wrap.appendChild(rmBuildMokuroPageEl(pg));
            mStage.appendChild(wrap);
          }
        }
        rmSyncFuriganaAria();
        rmResizeStripPages();
        // The current page is the topmost one mostly in view: when two pages fit on the screen, the
        // one placed at the top is the one being read, not the larger one below it.
        // In vertical writing the cards run from right to left, and the first is the rightmost.
        const stripPage = () => {
          const sr = mStage.getBoundingClientRect();
          let cur = null;
          for (const el of mStage.querySelectorAll('[data-page]')) {
            const b = el.getBoundingClientRect();
            if (vText) {
              if (b.left >= sr.right) continue;
              if (b.right <= sr.left) break;
              const seen = Math.min(b.right, sr.right) - Math.max(b.left, sr.left);
              if (seen >= Math.min(b.width * 0.6, sr.width * 0.5)) { cur = el; break; }
              continue;
            }
            if (b.bottom <= sr.top) continue;
            if (b.top >= sr.bottom) break;
            const seen = Math.min(b.bottom, sr.bottom) - Math.max(b.top, sr.top);
            if (seen >= Math.min(b.height * 0.6, sr.height * 0.5)) { cur = el; break; }
          }
          if (cur) {
            const pNum = parseInt(cur.dataset.page || '1', 10);
            if (pNum && pNum !== rmState.mangaPage) {
              rmState.mangaPage = pNum;
              rmUpdateProgressUI();
              rmScheduleSaveProgress();
              saveMediaState();
            }
          }
        };
        rmMangaStripObs = new IntersectionObserver(stripPage, { root: mStage, threshold: [0.25, 0.6] });
        mStage.querySelectorAll('[data-page]').forEach(el => rmMangaStripObs.observe(el));
        const targetEl = mStage.querySelector(`[data-page="${pno}"]`);
        const frac = (opts.targetAnchor && opts.targetAnchor.page_frac) || (opts.restorePos && rmState.work && rmState.work.page_frac) || 0;
        if (vText) {
          if (targetEl && (pno > 1 || frac)) rmMangaScrollToCard(mStage, targetEl, frac);
          mStage.addEventListener('wheel', e => {
            if (e.ctrlKey || Math.abs(e.deltaY) < Math.abs(e.deltaX)) return;
            e.preventDefault();
            mStage.scrollLeft -= e.deltaY;
          }, { passive: false });
        } else if (pno <= 1 && !frac) mStage.scrollTop = 0;
        else if (targetEl) mStage.scrollTop = Math.max(0, targetEl.offsetTop + Math.round(frac * targetEl.offsetHeight));
        let stripFrame = 0;
        mStage.addEventListener('scroll', () => {
          if (!stripFrame) stripFrame = requestAnimationFrame(() => { stripFrame = 0; stripPage(); });
          rmScheduleRestSnap();
        }, { passive: true });
        mStage.addEventListener('scroll', rmOnBarScroll, { passive: true });
      } else {
        rmDrawSingleMangaPage(pno);
      }

      mStage.addEventListener('mousemove', e => {
        if (isStrip || rmPz.dragging || !rmEdgeNavActive() || e.target.closest('.rm-text-box, a, button')) {
          rmSetEdgeHint(null);
          return;
        }
        rmSetEdgeHint(rmEdgeHitSide(e.clientX, mStage));
      });
      mStage.addEventListener('mouseleave', () => rmSetEdgeHint(null));

      mStage.addEventListener('dragstart', e => e.preventDefault());

      mStage.addEventListener('copy', e => {
        const sel = window.getSelection && window.getSelection();
        if (!sel || sel.isCollapsed || !sel.rangeCount || !e.clipboardData) return;
        const range = sel.getRangeAt(0);
        if (!mStage.contains(range.commonAncestorContainer)) return;
        const startEl = range.startContainer.nodeType === 3 ? range.startContainer.parentElement : range.startContainer;
        const endEl = range.endContainer.nodeType === 3 ? range.endContainer.parentElement : range.endContainer;
        const startBox = startEl && startEl.closest('.rm-text-box');
        const endBox = endEl && endEl.closest('.rm-text-box');
        let out = '';
        if (startBox && startBox === endBox) {
          out = range.toString().replace(/[\r\n]+/g, '');
        } else {
          const boxes = [...mStage.querySelectorAll('.rm-text-box')].filter(b => range.intersectsNode(b));
          if (!boxes.length) return;
          const parts = [];
          for (const box of boxes) {
            const sub = document.createRange();
            sub.selectNodeContents(box);
            if (range.compareBoundaryPoints(Range.START_TO_START, sub) > 0) {
              sub.setStart(range.startContainer, range.startOffset);
            }
            if (range.compareBoundaryPoints(Range.END_TO_END, sub) < 0) {
              sub.setEnd(range.endContainer, range.endOffset);
            }
            const txt = sub.toString().replace(/[\r\n]+/g, '');
            if (txt) parts.push(txt);
          }
          if (!parts.length) return;
          out = parts.join('\n');
        }
        if (!out) return;
        e.clipboardData.setData('text/plain', out);
        e.preventDefault();
      });

      // Whether a box or a selection was open when the press began: a tap may clear the selection before its click
      let openAtDown = false;
      mStage.addEventListener('pointerdown', e => {
        openAtDown = !e.target.closest('.rm-text-box, a, button')
          && (!!mStage.querySelector('.rm-text-box.rm-hovered, .rm-text-box.rm-selkeep') || rmTextSelected());
      });

      mStage.addEventListener('pointerdown', e => {
        if (isStrip || (e.button !== 0 && e.button !== 1)) return;
        if (e.target.closest('a, button')) return;
        if (e.button === 0 && e.target.closest('.rm-text-box') && rmGetPrefs().manga_boxes !== 'off') return;
        if (rmPz.scale <= rmPz.fitScale * 1.04) return;
        e.preventDefault();
        rmPz.dragging = true;
        rmPz.captured = false;
        rmPz.pointerId = e.pointerId;
        rmPz.moved = false;
        rmPz.startX = e.clientX;
        rmPz.startY = e.clientY;
        rmPz.origTx = rmPz.tx;
        rmPz.origTy = rmPz.ty;
      });
      mStage.addEventListener('pointermove', e => {
        if (!rmPz.dragging) return;
        const dx = e.clientX - rmPz.startX;
        const dy = e.clientY - rmPz.startY;
        if (!rmPz.moved && Math.abs(dx) <= 5 && Math.abs(dy) <= 5) return;
        if (!rmPz.moved) {
          rmPz.moved = true;
          if (!rmPz.captured && rmPz.pointerId != null) {
            try { mStage.setPointerCapture(rmPz.pointerId); rmPz.captured = true; } catch (err) {}
          }
          const canvas = document.getElementById('rm-mokuro-canvas');
          if (canvas) canvas.classList.add('rm-dragging');
        }
        rmPz.tx = rmPz.origTx + dx;
        rmPz.ty = rmPz.origTy + dy;
        rmApplyPzTransform();
      });
      const endDrag = () => {
        if (!rmPz.dragging) return;
        rmPz.dragging = false;
        if (rmPz.captured && rmPz.pointerId != null) {
          try { mStage.releasePointerCapture(rmPz.pointerId); } catch (err) {}
        }
        rmPz.captured = false;
        rmPz.pointerId = null;
        const canvas = document.getElementById('rm-mokuro-canvas');
        if (canvas) canvas.classList.remove('rm-dragging');
      };
      mStage.addEventListener('pointerup', endDrag);
      mStage.addEventListener('pointercancel', endDrag);

      mStage.addEventListener('wheel', e => {
        if (isStrip || !rmPz.imgW) return;
        if (e.ctrlKey) {
          e.preventDefault();
          const factor = e.deltaY < 0 ? 1.18 : 1 / 1.18;
          rmZoomMangaAt(e.clientX, e.clientY, rmPz.scale * factor);
          return;
        }
        if (rmPz.scale > rmPz.fitScale * 1.04) {
          e.preventDefault();
          if (e.shiftKey) rmPz.tx -= e.deltaY;
          else { rmPz.tx -= e.deltaX; rmPz.ty -= e.deltaY; }
          rmApplyPzTransform();
          return;
        }
        // At fit, the wheel turns the page (スクロールでページ送り), as in the text reader: down is the next page.
        // A sideways swipe is the browser's: Back and Forward
        if (Math.abs(e.deltaX) > Math.abs(e.deltaY)) return;
        const raw = e.deltaY;
        if (Math.abs(raw) < 4) return;
        e.preventDefault();
        if (rmGetPrefs().scroll_turn_page === false) return;
        if (rmTextSelected()) return;
        const now = Date.now();
        if (now - rmWheelLock < 120) return;
        rmWheelLock = now;
        rmTurnMangaPage(raw > 0 ? 1 : -1);
      }, { passive: false });

      mStage.addEventListener('mousedown', e => {
        if (!isStrip && e.button === 0 && rmEdgeNavActive() && !e.target.closest('.rm-text-box, a, button') && rmEdgeHitSide(e.clientX, mStage)) {
          e.preventDefault();
        }
      });

      mStage.addEventListener('dblclick', e => {
        if (isStrip) return;
        if (e.target.closest('.rm-text-box, a, button')) return;
        if (rmPz.scale > rmPz.fitScale * 1.04) {
          e.preventDefault();
          rmMangaFit(false);
          return;
        }
        if (rmEdgeNavActive() && rmEdgeHitSide(e.clientX, mStage)) return;
        if (!e.target.closest('.rm-mokuro-page')) return;
        e.preventDefault();
        rmZoomMangaAt(e.clientX, e.clientY, rmPz.fitScale * 2.2);
      });

      mStage.addEventListener('click', e => {
        if (isStrip) {
          // Text cards on a touch screen: with furigana on hover, a tap shows one word's reading.
          if (isText && window.matchMedia && window.matchMedia('(hover: none)').matches && rmGetPrefs().furigana === 'hover'
              && !(window.getSelection && String(window.getSelection()).trim())) {
            const ruby = e.target.closest('ruby');
            const was = !!(ruby && ruby.classList.contains('rm-ruby-open'));
            mStage.querySelectorAll('ruby.rm-ruby-open').forEach(r => r.classList.remove('rm-ruby-open'));
            if (ruby && !was) ruby.classList.add('rm-ruby-open');
            rmSyncFuriganaAria();
          } else if (!isText && !e.target.closest('.rm-text-box, a, button')) rmClearOpenBoxes(mStage);
          openAtDown = false;
          return;
        }
        if (rmPz.moved) { rmPz.moved = false; return; }
        if (e.target.closest('.rm-text-box, a, button')) return;
        const wasOpen = openAtDown;
        openAtDown = false;
        if (rmClearOpenBoxes(mStage) || wasOpen) return;
        if (rmEdgeNavActive()) {
          const side = rmEdgeHitSide(e.clientX, mStage);
          if (side === 'left') { rmTurnMangaPage(1); return; }
          if (side === 'right') { rmTurnMangaPage(-1); return; }
        }
      });

      mStage.ontouchstart = e => {
        if (isStrip || e.touches.length !== 1 || rmPz.scale > rmPz.fitScale * 1.05) return;
        rmState.touchStart = { x: e.touches[0].clientX, y: e.touches[0].clientY, t: Date.now(), sel: rmTextSelected() };
      };
      mStage.ontouchend = e => {
        if (isStrip || !rmState.touchStart || !e.changedTouches.length) return;
        const dx = e.changedTouches[0].clientX - rmState.touchStart.x;
        const dy = e.changedTouches[0].clientY - rmState.touchStart.y;
        const dt = Date.now() - rmState.touchStart.t;
        const hadSel = rmState.touchStart.sel;
        rmState.touchStart = null;
        if (rmGetPrefs().scroll_turn_page === false) return;
        // As in the text reader: with a box's text selected a swipe turns nothing; the keys and the edge taps do
        if (hadSel || rmTextSelected()) return;
        if (dt < 500 && Math.abs(dx) > 48 && Math.abs(dx) > Math.abs(dy) * 1.5) {
          rmTurnMangaPage(dx > 0 ? 1 : -1);
        }
      };

      rmUpdateProgressUI();
      rmResetTopbarForMode();
      saveMediaState();
      rmFocusPart();
    }

    function rmDrawSingleMangaPage(pageNo) {
      const mStage = document.getElementById('rm-manga-stage');
      const pages = (rmState.part && rmState.part.pages) || [];
      if (!mStage || !pages.length) return;
      const pno = Math.max(1, Math.min(pages.length, pageNo));
      rmState.mangaPage = pno;
      const pg = pages[pno - 1];
      // The page before stays behind the new one until its picture can be drawn: between two pages stood an empty, dark one
      const under = pg.image_url && document.getElementById('rm-mokuro-canvas');
      mStage.innerHTML = '';
      if (under) {
        under.removeAttribute('id');
        under.inert = true;
        under.setAttribute('aria-hidden', 'true');
        under.querySelector('.rm-mokuro-page').replaceChildren();
        mStage.appendChild(under);
        setTimeout(() => under.remove(), 400);
      }
      if (!pg.image_url) {
        rmPz.imgW = 0; rmPz.imgH = 0; rmPz.scale = 1; rmPz.fitScale = 1;
        rmSyncZoomPill();
        mStage.style.overflowY = 'auto';
        mStage.appendChild(rmBuildMokuroPageEl(pg));
        rmSyncFuriganaAria();
      } else {
        mStage.style.overflowY = '';
        const canvas = document.createElement('div');
        canvas.className = 'rm-mokuro-canvas';
        canvas.id = 'rm-mokuro-canvas';
        const pageEl = rmBuildMokuroPageEl(pg);
        canvas.appendChild(pageEl);
        mStage.appendChild(canvas);
        rmPz.imgW = pg.img_width || 1000;
        rmPz.imgH = pg.img_height || 1400;
        rmMangaFit(false);
        const curPart = rmState.part;
        const probe = new Image();
        probe.onload = () => {
          if (rmState.part !== curPart || rmState.mangaPage !== pno) return;
          if ((!pg.img_width || !pg.img_height) && probe.naturalWidth && probe.naturalHeight) {
            rmPz.imgW = probe.naturalWidth;
            rmPz.imgH = probe.naturalHeight;
            pageEl.style.width = rmPz.imgW + 'px';
            pageEl.style.height = rmPz.imgH + 'px';
            rmMangaFit(false);
          }
        };
        probe.onerror = () => {
          if (rmState.part !== curPart || rmState.mangaPage !== pno) return;
          rmPz.imgW = 0; rmPz.imgH = 0;
          rmSyncZoomPill();
          mStage.innerHTML = `<div class="rm-manga-missing">${esc(t('rm_manga_no_image'))}</div>`;
        };
        probe.src = pg.image_url;
        if (under) probe.decode().catch(() => {}).then(() => requestAnimationFrame(() => requestAnimationFrame(() => under.remove())));
      }
      const nxt = pages[pno];
      if (nxt && nxt.image_url) { const pre = new Image(); pre.src = nxt.image_url; }
      rmUpdateProgressUI();
      rmScheduleSaveProgress();
      saveMediaState();
    }

    // Brings a text card's start to the start of the vertical scroll, `frac` of the card further on.
    function rmMangaScrollToCard(mStage, el, frac = 0, gap = 0) {
      const sr = mStage.getBoundingClientRect();
      const er = el.getBoundingClientRect();
      mStage.scrollLeft += (er.right - sr.right) - Math.round((frac || 0) * er.width) + (gap || 0);
    }

    // A search's jump lights its line in manga as in a book: the sentence on a text card, its balloon on a page's
    // picture. `line` is the index's own, as the part's blocks hold it; `nth` its copy, where the page has it twice
    async function rmMarkMangaLine(page, line, nth = 0) {
      const on = rmMarkTurn();
      rmSearchUnmark();
      if (!line) return;
      const els = [...document.querySelectorAll(`#rm-manga-stage [data-page="${Number(page) || 1}"] :is(.rm-db-line, .rm-text-box)`)].filter(el => el.rmLine === line);
      const el = els[nth] || els[0];
      if (!el) return;
      if (el.classList.contains('rm-db-line')) {
        rmMangaCentre(el);
        rmMangaLight(el);
        return;
      }
      // Over the box, not on it: with 文字枠 off the box has no place on the screen, and a click still reaches it
      const pageEl = el.parentElement, light = document.createElement('div');
      light.className = 'rm-box-lit';
      for (const k of ['left', 'top', 'width', 'height']) light.style[k] = el.style[k];
      light.style.opacity = '0';
      pageEl.appendChild(light);
      rmMangaCentre(light);
      // The light waits for the page's picture: on a slow disk it was over before the balloon was there
      const img = new Image();
      img.src = pageEl.rmImage;
      await Promise.race([img.decode().catch(() => {}), new Promise(res => setTimeout(res, 5000))]);
      if (on() && light.isConnected) rmSearchGlow(null, light);
      else light.remove();
    }
    // The line at about a third of the screen, as a book's; a balloon already whole on the screen moves nothing
    function rmMangaCentre(el) {
      const mStage = document.getElementById('rm-manga-stage');
      const s = mStage.getBoundingClientRect(), r = el.getBoundingClientRect(), top = s.top + rmAnchorTopPad();
      if (el.classList.contains('rm-box-lit') && r.top >= top && r.bottom <= s.bottom) return;
      rmBarIgnoreScrollUntil = Date.now() + 200;
      if (mStage.classList.contains('rm-manga-vtext')) {
        mStage.scrollLeft += r.right - Math.min(s.right - 20, s.right - 0.3 * s.width + r.width / 2);
      } else {
        mStage.scrollTop += r.top - Math.max(top, top + 0.3 * (s.bottom - top) - r.height / 2);
        rmBarLastPos = mStage.scrollTop;
      }
    }
    function rmMangaLight(el) {
      if (typeof CSS === 'undefined' || !CSS.highlights || typeof Highlight === 'undefined') return;
      const range = document.createRange();
      range.selectNodeContents(el);
      rmSearchGlow(range, null, true);
    }
    // 続きから読む in the text view: the first line on the screen, as in a book. On a page's picture the saved place is the page
    function rmMarkMangaPlace() {
      const mStage = document.getElementById('rm-manga-stage');
      if (!mStage || !rmMangaIsText(rmState.part)) return;
      const s = mStage.getBoundingClientRect(), vText = mStage.classList.contains('rm-manga-vtext'), top = s.top + rmAnchorTopPad() - 8;
      const el = [...mStage.querySelectorAll('.rm-db-line')].find(x => {
        const r = x.getBoundingClientRect();
        return vText ? (r.left + r.right) / 2 < s.right : (r.top + r.bottom) / 2 > top;
      });
      rmMarkTurn();
      rmSearchUnmark();
      if (el) rmMangaLight(el);
    }

    function rmGoMangaPage(pageNo) {
      const p = rmGetPrefs();
      if (rmMangaIsStrip(p, rmState.part)) {
        const el = document.querySelector(`#rm-manga-stage [data-page="${pageNo}"]`);
        if (el) el.scrollIntoView({ block: 'start' });
        rmState.mangaPage = pageNo;
        rmUpdateProgressUI();
      } else {
        rmDrawSingleMangaPage(pageNo);
      }
    }

    function rmTurnMangaPage(delta) {
      const pages = (rmState.part && rmState.part.pages) || [];
      if (!pages.length) return;
      const p = rmGetPrefs();
      if (rmMangaIsStrip(p, rmState.part)) {
        const mStage = document.getElementById('rm-manga-stage');
        if (mStage && mStage.classList.contains('rm-manga-vtext')) mStage.scrollBy({ left: -delta * Math.round(mStage.clientWidth * 0.85), behavior: 'smooth' });
        else if (mStage) mStage.scrollBy({ top: delta * Math.round(mStage.clientHeight * 0.85), behavior: 'smooth' });
        return;
      }
      if (rmBarAutoHideActive(p)) rmSetTopbarHidden(true);
      const nxt = rmState.mangaPage + delta;
      if (nxt < 1) {
        if (rmState.partIndex > 0) rmLoadPart(rmState.partIndex - 1, { atEnd: true });
        return;
      }
      if (nxt > pages.length) {
        if (rmState.partIndex + 1 < rmState.files.length) rmLoadPart(rmState.partIndex + 1, { targetPage: 1 });
        return;
      }
      rmDrawSingleMangaPage(nxt);
      rmAnnounce(rmPageAnnounceText());
    }


