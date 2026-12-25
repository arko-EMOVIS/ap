/* The PDF viewer (.am-viewer).
   PDF.js draws each page to a canvas with its text layer, so text can be selected, found and copied. The bytes come from
   Python (AP.api.pdf(fileId), base64), never from a file address. The paper stays white in both themes; rotation is for
   viewing only. AP.viewer.mount(el) returns the viewer: .load(fileId, find), .zoom('width' | 'page' | factor), .find(). */
(function () {
  var AP = window.AP = window.AP || {};
  var CSS_UNITS = 96 / 72;           /* PDF points to CSS pixels: "100%" means the paper's real size */
  var MAX_FIT = 1.25;                /* Fit Width never blows a page past 125% on a wide monitor */
  var MIN_ZOOM = 0.25, MAX_ZOOM = 4, STEP = 1.2;
  var all = [];

  var libPromise = null, loaded = null;
  function base() { return new URL('vendor/pdfjs/', document.baseURI).href; }
  function pdfjs() {
    if (!libPromise) {
      libPromise = import(base() + 'pdf.min.mjs').then(function (lib) {
        loaded = lib;
        lib.GlobalWorkerOptions.workerSrc = base() + 'pdf.worker.min.mjs';
        return lib;
      });
      libPromise.catch(function () { libPromise = null; });
    }
    return libPromise;
  }
  function bytes(b64) { var s = atob(b64), a = new Uint8Array(s.length); for (var i = 0; i < s.length; i++) a[i] = s.charCodeAt(i); return a; }
  function complain(r) { if (AP.isError(r)) AP.say(r.error.message); }
  var TITLES = { not_found: 'PDF Not Found', pdf_missing: 'PDF Not Found', cloud_only: 'Not Downloaded' };
  function esc(t) { return String(t).replace(/[&<>"]/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]; }); }
  /* the viewer is its own pane: only .am-viewer-pages scrolls. Scroll that element by hand (never scrollIntoView, which
     would also move the hidden-overflow panes around it) so that `el` lands `place` ('start' or 'center') in the pane */
  function reveal(area, el, place) {
    var a = area.getBoundingClientRect(), r = el.getBoundingClientRect();
    var d = place === 'center' ? (r.top + r.height / 2) - (a.top + a.height / 2) : r.top - a.top - parseFloat(getComputedStyle(area).paddingTop);
    area.scrollTop += d;
    if (place === 'center' && (r.left < a.left || r.right > a.right)) area.scrollLeft += (r.left + r.width / 2) - (a.left + a.width / 2);
  }

  function button(act, icon, label, tip) {
    return '<button class="s4-icon-button" type="button" data-act="' + act + '" aria-label="' + label + '" data-tooltip="' + (tip || label) + '"><span class="s4-icon" data-icon="' + icon + '"></span></button>';
  }
  /* one toolbar; the small viewer beside the proof (data-compact) leaves out what CSS hides */
  var BAR =
    '<div class="am-viewer-bar" role="toolbar" aria-label="PDF">' +
      '<span class="am-viewer-pager">' + button('prev', 'chevron-up', 'Previous Page', 'Previous Page (Page Up)') +
      '<span class="am-viewer-pageno" aria-live="polite"></span>' +
      button('next', 'chevron-down', 'Next Page', 'Next Page (Page Down)') + '</span>' +
      '<span class="am-viewer-zoomer">' + button('zoom-out', 'minus', 'Zoom Out', 'Zoom Out (Ctrl+−)') +
      '<span class="am-viewer-zoom" aria-live="polite"></span>' +
      button('zoom-in', 'plus', 'Zoom In', 'Zoom In (Ctrl+=)') + '</span>' +
      '<div class="s4-button-group am-viewer-wide" data-connected data-select="single" data-fit="content" aria-label="Zoom">' +
        '<button class="s4-button" type="button" value="width" aria-pressed="true">Fit Width</button>' +
        '<button class="s4-button" type="button" value="page">Fit Page</button>' +
      '</div>' +
      '<span class="am-viewer-wide">' + button('rotate', 'redo', 'Rotate View') + '</span>' +
      '<span class="am-viewer-grow"></span>' +
      '<span class="am-viewer-hits am-viewer-wide" aria-live="polite"></span>' +
      '<div class="s4-search am-viewer-wide" role="search"><span class="s4-icon" data-icon="search"></span>' +
        '<input class="s4-search-input" type="search" placeholder="Find in This PDF" aria-label="Find in this PDF" data-act="search">' +
      '</div>' +
      '<span class="am-viewer-small">' + button('large', 'window-maximize', 'Expand') + '</span>' +
      button('folder', 'folder', 'Show in Folder') + button('external', 'export', 'Open in PDF App') +
    '</div>' +
    '<div class="am-viewer-pages" tabindex="0" role="region" aria-label="Pages"></div>';

  function Viewer(el, opts) {
    var v = this;
    v.el = el; v.fileId = null; v.doc = null; v.pages = []; v.pageEls = []; v.mode = 'width'; v.scale = CSS_UNITS;
    v.rotation = 0; v.current = 1; v.hits = []; v.hit = -1; v.token = 0; v.width = 0;
    v.query = ''; v.searchToken = 0; v.hitToken = 0; v.near = new Set(); v.idle = []; v.active = 0; v.gen = 0; v.tops = null; v.shown = 0;
    el.classList.add('am-viewer');
    el.innerHTML = BAR;
    v.bar = el.querySelector('.am-viewer-bar');
    v.area = el.querySelector('.am-viewer-pages');
    v.pageNo = el.querySelector('.am-viewer-pageno');
    v.zoomText = el.querySelector('.am-viewer-zoom');
    v.group = el.querySelector('.s4-button-group');
    v.search = el.querySelector('[data-act="search"]');
    v.hitsText = el.querySelector('.am-viewer-hits');
    S4.init(el);

    v.bar.addEventListener('click', function (e) {
      var b = e.target.closest('[data-act]'); if (!b || b.disabled) return;
      var a = b.dataset.act;
      if (a === 'prev') v.go(v.current - 1);
      else if (a === 'next') v.go(v.current + 1);
      else if (a === 'zoom-in') v.zoom(STEP);
      else if (a === 'zoom-out') v.zoom(1 / STEP);
      else if (a === 'rotate') v.rotate();
      else if (a === 'external') v.openExternal();
      else if (a === 'folder') AP.api.show_in_folder(v.fileId).then(complain);
      else if (a === 'large') AP.open('pdf', v.fileId, b);
    });
    v.group.addEventListener('s4-change', function (e) { if (e.detail && e.detail.value) v.zoom(e.detail.value); });
    var typing;
    v.search.addEventListener('input', function () { clearTimeout(typing); typing = setTimeout(function () { v.highlight(true); }, 200); });
    v.search.addEventListener('keydown', function (e) {
      if (e.key === 'Enter') { e.preventDefault(); v.step(e.shiftKey ? -1 : 1); }
      if (e.key === 'Escape' && v.search.value) { e.preventDefault(); e.stopPropagation(); v.search.value = ''; v.highlight(false); }
    });
    el.addEventListener('keydown', function (e) {
      if (e.target.closest('input, textarea, select') || e.ctrlKey || e.metaKey || e.altKey) return;
      var k = { PageDown: 1, PageUp: -1 }[e.key];
      if (k) { e.preventDefault(); v.go(v.current + k); }
      else if (e.key === 'Home') { e.preventDefault(); v.go(1); }
      else if (e.key === 'End') { e.preventDefault(); v.go(v.pages.length); }
    });
    v.area.addEventListener('scroll', function () { v.track(); }, { passive: true });
    if ('ResizeObserver' in window) new ResizeObserver(function () {
      var w = v.area.clientWidth; if (!v.doc || Math.abs(w - v.width) < 2) return; v.width = w;
      if (v.mode !== 'custom' && v.mode !== 'actual') { clearTimeout(v._rs); v._rs = setTimeout(function () { v.relayout(); }, 120); }
    }).observe(v.area);
    v.setEnabled(false);
    all.push(v);
    if (opts && opts.fileId) v.load(opts.fileId);
  }

  Viewer.prototype.setEnabled = function (on) {
    this.bar.querySelectorAll('button, input').forEach(function (b) { if (!/^(external|folder|large)$/.test(b.dataset.act)) b.disabled = !on; });
  };

  Viewer.prototype.state = function (html, busy) {
    this.teardown(); this.pageEls = []; this.tops = null; this.shown = 0;
    this.area.innerHTML = html; this.area.toggleAttribute('aria-busy', !!busy);
    if (!busy) S4.init(this.area);
  };

  /* the common part: show "source", a Promise of { error } or { name, data (Uint8Array) } */
  Viewer.prototype.show = function (source) {
    var v = this, token = ++v.token;
    var old = v.doc; v.teardown(); if (old && old.destroy) old.destroy().catch(function () {});
    v.doc = null; v.pages = []; v.pageEls = []; v.rotation = 0; v.hits = []; v.hit = -1; v.textsFor = null;
    v.setEnabled(false); v.pageNo.textContent = ''; v.hitsText.textContent = '';
    v.state('<div class="s4-skeleton am-viewer-skeleton" aria-hidden="true"></div>', true);
    return Promise.all([source, pdfjs()]).then(function (res) {
      if (token !== v.token) return;
      var r = res[0], lib = res[1];
      if (AP.isError(r)) return v.broken(TITLES[r.error.code] || 'PDF Cannot Be Displayed', r.error.message, r.error.code);
      return lib.getDocument({ data: r.data, standardFontDataUrl: base() + 'standard_fonts/', wasmUrl: base() + 'wasm/', isEvalSupported: false, enableXfa: false }).promise
        .then(function (doc) {
          if (token !== v.token) return;
          v.doc = doc; v.name = r.name;
          var list = []; for (var i = 1; i <= doc.numPages; i++) list.push(doc.getPage(i));
          return Promise.all(list).then(function (pages) { if (token !== v.token) return; v.pages = pages; v.setEnabled(true); v.width = v.area.clientWidth; v.build();
            if (v.search.value.trim()) v.highlight(false);
            return v.whenIdle(); }, function () {
            /* another PDF was shown meanwhile and this one was closed ("Transport destroyed"): nothing to say */
            if (token === v.token) v.broken('PDF Cannot Be Displayed', 'It may be damaged. Try it in your PDF app.');
          });
        }, function (e) {
          if (token !== v.token) return;
          var pw = e && e.name === 'PasswordException';
          v.broken(pw ? 'Password Protected' : 'PDF Cannot Be Displayed', pw ? 'Open it in your PDF app to type the password.' : 'It may be damaged. Try it in your PDF app.');
        });
    }, function () {
      if (token === v.token) v.broken('Viewer Unavailable', 'Restart AP, then try again.');
    });
  };

  /* mark one place on a page: box has page (from 1) and left, top, right, bottom as parts of the page as it is seen. It
     waits for the PDF when that is still loading; null takes the mark off */
  Viewer.prototype.spot = function (fileId, box) {
    var v = this; v.spotted = box ? { file: fileId, box: box } : null;
    v.area.querySelectorAll('.am-viewer-spot').forEach(function (m) { m.remove(); });
    var page = box && v.fileId === fileId && v.pageEls[box.page - 1]; if (!page || v.rotation) return;
    var m = document.createElement('div'); m.className = 'am-viewer-spot';
    m.style.insetInlineStart = box.left * 100 + '%'; m.style.insetBlockStart = box.top * 100 + '%';
    m.style.inlineSize = (box.right - box.left) * 100 + '%'; m.style.blockSize = (box.bottom - box.top) * 100 + '%';
    page.appendChild(m);
    var a = v.area.getBoundingClientRect(), r = m.getBoundingClientRect();
    if (r.top < a.top || r.bottom > a.bottom || r.left < a.left || r.right > a.right) reveal(v.area, m, 'center');
  };

  /* fileId comes from the snapshot; `find` is a word to mark once the page is drawn (what Claude read on it) */
  Viewer.prototype.load = function (fileId, find) {
    if (this.fileId === fileId && this.doc) return Promise.resolve();
    this.fileId = fileId; this.search.value = find || '';
    /* a new invoice is still in its email: that is what opens */
    var out = this.bar.querySelector('[data-act="external"]'), says = this.opens = /^mail-/.test(fileId) ? 'Open Email' : 'Open in PDF App'; out.setAttribute('aria-label', says); out.dataset.tooltip = says;
    return this.show(AP.api.pdf(fileId).then(function (r) { return AP.isError(r) ? r : { name: r.name, data: bytes(r.data) }; }));
  };

  Viewer.prototype.broken = function (title, text, code) {
    this.setEnabled(false);
    this.state('<div class="s4-empty am-viewer-state"><span class="s4-empty-icon"><span class="s4-icon" data-icon="' + (code === 'cloud_only' ? 'cloud' : 'document') + '"></span></span>' +
      '<h3 class="s4-empty-title">' + esc(title) + '</h3><p class="s4-empty-text">' + esc(text) + '</p><div class="s4-row">' +
      (TITLES[code] === TITLES.not_found ? '' : '<button class="s4-button" data-variant="tonal" data-color="neutral" type="button" data-broken="external">' + (this.opens || 'Open in PDF App') + '</button>') +
      '<button class="s4-button" data-variant="text" data-color="neutral" type="button" data-broken="again">Try Again</button></div></div>', false);
    var v = this;
    this.area.querySelectorAll('[data-broken]').forEach(function (b) {
      b.addEventListener('click', function () { if (b.dataset.broken === 'external') v.openExternal(); else { var id = v.fileId; v.fileId = null; v.load(id, v.search.value); } });
    });
  };

  /* the scale for the zoom mode, from the first page (invoices are one size throughout) */
  Viewer.prototype.scaleFor = function (mode) {
    var p = this.pages[0]; if (!p) return CSS_UNITS;
    var vp = p.getViewport({ scale: 1, rotation: turned(p, this.rotation) });
    var cs = getComputedStyle(this.area), padX = parseFloat(cs.paddingLeft) + parseFloat(cs.paddingRight), padY = parseFloat(cs.paddingTop) + parseFloat(cs.paddingBottom);
    var w = this.area.clientWidth - padX;
    if (mode === 'width') return Math.max(MIN_ZOOM, Math.min(w / vp.width, MAX_FIT * CSS_UNITS));
    if (mode === 'page') {
      /* the room in the pages pane, under the toolbar */
      var h = Math.max(100, this.area.clientHeight - padY);
      return Math.max(MIN_ZOOM, Math.min(w / vp.width, h / vp.height));
    }
    if (mode === 'actual') return CSS_UNITS;
    return this.scale;
  };

  /* ---- pages: placeholder boxes for all, a canvas and text layer only near the screen ----
     Every page has a box of its exact size from the start, so the scrollbar is right. An IntersectionObserver (root: the
     pages pane, margin: about one and a half screens each way) says which pages are near. Near pages are drawn nearest
     first, two at a time; a page that leaves the margin has its draw cancelled; drawn pages that are far away are
     dropped, oldest first, keeping a few so a short scroll back is instant. Scrolling does no drawing work of its own.
     A page is drawn into a new canvas and swapped in when done, so a zoom never shows a blank page: the old canvas is
     stretched by CSS until the new one is ready. */
  var NEAR = '150% 0px', KEEP = 4, CONCURRENT = 2, MAX_PIXELS = 16 * 1024 * 1024;

  function cancelPage(box) {
    var s = box._ap;
    if (!s.task) return;
    var task = s.task, layer = s.layer;
    s.task = null; s.layer = null; s.drawing = false; s.viewer.active = Math.max(0, s.viewer.active - 1);
    if (s.partial && s.canvas === s.partial) { s.canvas.width = s.canvas.height = 0; s.canvas.remove(); s.canvas = null; }
    s.partial = null;
    try { task.cancel(); } catch (e) { /* already done */ }
    try { layer.cancel(); } catch (e) { /* already done */ }
  }
  function dropPage(box) {
    var s = box._ap;
    cancelPage(box);
    if (s.canvas) { s.canvas.width = s.canvas.height = 0; s.canvas.remove(); }
    if (s.text) s.text.remove();
    s.canvas = s.text = null; s.scale = 0;
  }

  Viewer.prototype.teardown = function () {
    var v = this;
    if (v.io) v.io.disconnect();
    v.io = null; v.near = new Set(); v.gen = (v.gen || 0) + 1; v.active = 0; v.idle = [];
    (v.pageEls || []).forEach(function (b) { b._ap.task = null; dropPage(b); });
  };

  /* the placeholder boxes, then size them for the scale and watch them */
  Viewer.prototype.build = function () {
    var v = this;
    v.teardown();
    v.area.innerHTML = ''; v.area.removeAttribute('aria-busy'); v.pageEls = []; v.tick = 0; v.announced = false;
    var frag = document.createDocumentFragment();
    v.pages.forEach(function (page, i) {
      var box = document.createElement('div');
      box.className = 'am-viewer-page'; box.dataset.theme = 'light'; box.dataset.pdfPage = i + 1;
      box.setAttribute('aria-label', 'Page ' + (i + 1));
      /* PDF.js sizes its text layer from these (pdf_viewer.css sets them on its own pages) */
      box.style.setProperty('--scale-round-x', '1px'); box.style.setProperty('--scale-round-y', '1px');
      box._ap = { i: i, viewer: v, canvas: null, text: null, scale: 0, rot: 0, dpr: 0, task: null, layer: null, drawing: false, seen: 0, waiters: [] };
      frag.appendChild(box); v.pageEls.push(box);
    });
    v.area.appendChild(frag);
    v.layout(false);
    if (v.spotted) v.spot(v.spotted.file, v.spotted.box);
    v.shown = 0; v.track();
  };

  /* size every box for the current scale and rotation (a zoom, a rotation, a resize); keeps the reading position */
  Viewer.prototype.layout = function (keep) {
    var v = this, anchor = keep && v.tops ? v.anchor() : null;
    v.scale = v.scaleFor(v.mode);
    v.zoomText.textContent = Math.round(v.scale / CSS_UNITS * 100) + '%';
    v.pageEls.forEach(function (box, i) {
      var vp = v.pages[i].getViewport({ scale: v.scale, rotation: turned(v.pages[i], v.rotation) }), s = box._ap;
      var w = Math.floor(vp.width), h = Math.floor(vp.height);
      box.style.width = w + 'px'; box.style.height = h + 'px';
      box.style.setProperty('--total-scale-factor', String(v.scale));
      cancelPage(box);                                    /* a draw at the old scale is no use */
      if (s.canvas && s.rot !== v.rotation) dropPage(box);
      else if (s.canvas) { s.canvas.style.width = w + 'px'; s.canvas.style.height = h + 'px'; }  /* stretched until redrawn */
    });
    v.measure();
    if (anchor) v.restore(anchor);
    v.observe();
  };

  /* where each page starts in the scrolling pane, worked out from the sizes just set (no layout reads, and right
     even while the pane is not on screen) */
  Viewer.prototype.measure = function () {
    var cs = getComputedStyle(this.area), gap = parseFloat(cs.rowGap) || 0, y = this.padTop = parseFloat(cs.paddingTop) || 0;
    var tops = [], heights = [];
    this.pageEls.forEach(function (b) { var h = parseFloat(b.style.height) || 0; tops.push(y); heights.push(h); y += h + gap; });
    this.tops = tops; this.heights = heights;
  };
  /* the reading position as a page and how far down it (so it survives a change of scale) */
  Viewer.prototype.anchor = function () {
    var pos = this.area.scrollTop + this.padTop, p = 0, tops = this.tops;
    for (var i = 0; i < tops.length; i++) if (tops[i] <= pos + 1) p = i;
    return { p: p, f: (pos - tops[p]) / (this.heights[p] || 1) };
  };
  Viewer.prototype.restore = function (a) { this.area.scrollTop = this.tops[a.p] + a.f * this.heights[a.p] - this.padTop; };

  Viewer.prototype.observe = function () {
    var v = this;
    if (v.io) v.io.disconnect();
    v.near = new Set();
    if (!('IntersectionObserver' in window)) { v.pageEls.forEach(function (b) { v.near.add(b._ap.i); }); v.pump(); return; }
    /* the first callback reports every box, so `near` is complete before anything is drawn */
    v.io = new IntersectionObserver(function (entries) {
      entries.forEach(function (e) { var i = e.target._ap.i; if (e.isIntersecting) v.near.add(i); else v.near.delete(i); });
      v.pump();
    }, { root: v.area, rootMargin: NEAR });
    v.pageEls.forEach(function (b) { v.io.observe(b); });
    v.pump();
  };

  /* PDF.js takes the whole turn: the page's own (/Rotate) and what the person added */
  function turned(page, more) { return (page.rotate + more) % 360; }
  function stale(v, s) { return !s.canvas || s.scale !== v.scale || s.rot !== v.rotation || s.dpr !== (window.devicePixelRatio || 1); }

  /* decide what to draw, cancel what is no longer wanted, drop what is far */
  Viewer.prototype.pump = function () {
    var v = this; if (!v.doc || !v.pageEls.length) return;
    v.tick++;
    v.pageEls.forEach(function (b) {
      var s = b._ap;
      if (v.near.has(s.i)) s.seen = v.tick; else if (s.task) cancelPage(b);
    });
    var mid = v.area.scrollTop + v.area.clientHeight / 2;
    var need = Array.from(v.near).filter(function (i) { var s = v.pageEls[i]._ap; return !s.drawing && stale(v, s); })
      .sort(function (a, b) { return Math.abs(v.tops[a] + v.heights[a] / 2 - mid) - Math.abs(v.tops[b] + v.heights[b] / 2 - mid); });
    while (v.active < CONCURRENT && need.length) v.draw(need.shift());
    v.evict();
    if (!v.active && !need.length && v.idle.length) { var f = v.idle; v.idle = []; f.forEach(function (fn) { fn(); }); }
    if (!v.active && !need.length && !v.announced) { v.announced = true; AP.emit('viewer-rendered', { fileId: v.fileId, pages: v.pages.length }); }
  };

  Viewer.prototype.evict = function () {
    var v = this;
    var far = v.pageEls.filter(function (b) { return b._ap.canvas && !v.near.has(b._ap.i); });
    if (far.length <= KEEP) return;
    far.sort(function (a, b) { return a._ap.seen - b._ap.seen; }).slice(0, far.length - KEEP).forEach(dropPage);
  };

  /* a Promise that is kept when the near pages are drawn */
  Viewer.prototype.whenIdle = function () { var v = this; return new Promise(function (res) { v.idle.push(res); }); };

  Viewer.prototype.draw = function (i) {
    var v = this, box = v.pageEls[i], s = box._ap, scale = v.scale, rot = v.rotation, gen = v.gen, lib = loaded;
    var dpr = window.devicePixelRatio || 1, vp = v.pages[i].getViewport({ scale: scale, rotation: turned(v.pages[i], rot) });
    var px = Math.floor(vp.width * dpr) * Math.floor(vp.height * dpr);
    var out = px > MAX_PIXELS ? dpr * Math.sqrt(MAX_PIXELS / px) : dpr;     /* a huge zoom never asks for a huge canvas */
    var canvas = document.createElement('canvas');
    canvas.width = Math.floor(vp.width * out); canvas.height = Math.floor(vp.height * out);
    canvas.style.width = Math.floor(vp.width) + 'px'; canvas.style.height = Math.floor(vp.height) + 'px';
    canvas.setAttribute('aria-hidden', 'true');
    var text = document.createElement('div'); text.className = 'am-viewer-text';
    /* see-through text over the drawn page: the contrast checker reads the canvas, not this layer */
    text.setAttribute('data-s4-skip', '');
    var task = v.pages[i].render({ canvasContext: canvas.getContext('2d'), canvas: canvas, viewport: vp, transform: out !== 1 ? [out, 0, 0, out, 0, 0] : null });
    var layer = new lib.TextLayer({ textContentSource: v.pages[i].streamTextContent(), container: text, viewport: vp });
    s.task = task; s.layer = layer; s.drawing = true; v.active++;
    /* a page with nothing yet shows its picture as PDF.js paints it; a page being redrawn (zoom) keeps its stretched
       picture until the new one is complete */
    if (!s.canvas) { box.insertBefore(canvas, box.firstChild); s.canvas = canvas; s.partial = canvas; }
    /* the picture goes in as soon as it is drawn; the text layer (slower) follows */
    var swapCanvas = function () {
      if (s.canvas !== canvas) { s.canvas.width = s.canvas.height = 0; s.canvas.replaceWith(canvas); s.canvas = canvas; }
      s.partial = null;
    };
    var done = function (ok) {
      if (s.task !== task || gen !== v.gen) return;                /* cancelled or superseded: its owner has cleaned up */
      s.task = null; s.layer = null; s.drawing = false; v.active--;
      if (ok) {
        swapCanvas();
        if (s.text) s.text.replaceWith(text); else box.appendChild(text);
        s.canvas = canvas; s.text = text; s.seen = v.tick;
        if (v.query) { markPage(box, v.query); v.markCurrent(); }
      }
      s.scale = scale; s.rot = rot; s.dpr = dpr;                    /* a failed page is not retried in a loop */
      var w = s.waiters; s.waiters = []; w.forEach(function (fn) { fn(); });
      v.pump();
    };
    task.promise.then(function () { if (s.task === task && gen === v.gen) swapCanvas(); }, function () {});
    Promise.all([task.promise, layer.render()]).then(function () { done(true); }, function (e) {
      if (s.task === task && !(e && e.name === 'RenderingCancelledException')) console.warn('AP: page ' + (i + 1) + ' did not draw', e);
      done(false);
    });
  };

  /* draw one page now, whatever the queue is doing (a search hit on a page that is not drawn yet) */
  Viewer.prototype.renderNow = function (i) {
    var v = this, s = v.pageEls[i]._ap;
    return new Promise(function (res) {
      if (!stale(v, s) && !s.drawing) return res();
      s.waiters.push(res);
      if (!s.drawing) v.draw(i);
    });
  };

  Viewer.prototype.track = function () {
    if (!this.tops || !this.pageEls.length) return;
    var line = this.area.scrollTop + this.padTop + 8, n = 1, tops = this.tops;
    for (var i = 0; i < tops.length; i++) if (tops[i] <= line) n = i + 1;
    if (n === this.shown) return;
    this.shown = this.current = n;
    this.pageNo.textContent = 'Page ' + n + ' of ' + this.pageEls.length;
    this.bar.querySelector('[data-act="prev"]').disabled = n <= 1;
    this.bar.querySelector('[data-act="next"]').disabled = n >= this.pageEls.length;
  };

  Viewer.prototype.go = function (n) {
    if (!this.pageEls.length) return;
    n = Math.max(1, Math.min(this.pageEls.length, n));
    this.area.scrollTop = this.tops[n - 1] - this.padTop;
    this.track();
  };

  Viewer.prototype.relayout = function () {
    var v = this; v.shown = 0; v.layout(true); v.track();
    return v.whenIdle();
  };

  Viewer.prototype.zoom = function (how) {
    if (!this.doc) return;
    if (typeof how === 'number') { this.scale = Math.max(MIN_ZOOM * CSS_UNITS, Math.min(MAX_ZOOM * CSS_UNITS, this.scale * how)); this.mode = 'custom'; }
    else this.mode = how;
    this.group.querySelectorAll('[value]').forEach(function (b) { b.setAttribute('aria-pressed', String(b.value === how)); });
    return this.relayout();
  };

  Viewer.prototype.rotate = function () { if (!this.doc) return; this.rotation = (this.rotation + 90) % 360; if (this.spotted) this.spot(this.spotted.file, this.spotted.box); return this.relayout(); };

  /* choose a spot on page 1 for a stamp: it follows the pointer, a click (or the arrows and Enter) sets it, Escape stops.
     o: { fileId, lines, size: [width, height] in points, white, at: [x, y] or null, done(x, y), stop() }. The spot is the
     stamp's top left corner, in points of the page as it is seen. Returns { white(on), end() }. */
  Viewer.prototype.pick = function (o) {
    var v = this, over = false, ghost, cover, sizes, at = o.at ? o.at.slice() : null, pt = 1;
    function page() { var p = v.pages[0].getViewport({ scale: 1, rotation: turned(v.pages[0], 0) }); return [p.width, p.height]; }
    function put(x, y) {
      var p = page(); pt = v.pageEls[0].clientWidth / p[0];
      at = [Math.max(1, Math.min(x, p[0] - o.size[0] - 1)), Math.max(1, Math.min(y, p[1] - o.size[1] - 1))];
      ghost.style.left = at[0] * pt + 'px'; ghost.style.top = at[1] * pt + 'px';
      ghost.style.width = o.size[0] * pt + 'px'; ghost.style.height = o.size[1] * pt + 'px'; ghost.style.fontSize = 12 * pt + 'px';
    }
    function from(e) { var r = v.pageEls[0].getBoundingClientRect(); pt = r.width / page()[0]; put((e.clientX - r.left) / pt - o.size[0] / 2, (e.clientY - r.top) / pt - o.size[1] / 2); }
    function end() { if (over) return; over = true; v.picking = false; if (sizes) sizes.disconnect(); document.removeEventListener('keydown', key, true); if (cover) cover.remove(); }
    function set() { var x = at[0], y = at[1]; end(); o.done(x, y); }
    function key(e) {
      if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); end(); o.stop(); return; }
      if (!cover || e.ctrlKey || e.altKey || e.metaKey || e.target.closest('button, input, textarea')) return;
      var d = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[e.key], n = e.shiftKey ? 20 : 2;
      if (d) put(at[0] + d[0] * n, at[1] + d[1] * n); else if (e.key !== 'Enter') return;
      e.preventDefault(); e.stopPropagation(); if (!d) set();
    }
    document.addEventListener('keydown', key, true); v.picking = true;
    v.load(o.fileId).then(function () {
      if (over) return;
      if (!v.pageEls.length || v.fileId !== o.fileId) { end(); o.stop(); return; }
      if (v.rotation) { v.rotation = 0; v.relayout(); }
      v.go(1);
      cover = document.createElement('div'); cover.className = 'am-viewer-pick'; cover.setAttribute('data-s4-skip', '');
      ghost = document.createElement('div'); ghost.className = 'am-stamp-ghost'; ghost.textContent = o.lines.join('\n'); ghost.toggleAttribute('data-white', !!o.white);
      cover.appendChild(ghost); v.pageEls[0].appendChild(cover);
      if (at) put(at[0], at[1]); else put(5, 5);
      cover.addEventListener('pointermove', from);
      cover.addEventListener('click', function (e) { from(e); set(); });
      /* the window changes size: the stamp stays on its spot, and a page that is no longer on screen ends it */
      sizes = new ResizeObserver(function () { if (over) return; if (v.pageEls[0].clientWidth) put(at[0], at[1]); else { end(); o.stop(); } });
      sizes.observe(v.pageEls[0]);
      v.area.focus({ preventScroll: true });
    });
    return { white: function (on) { o.white = on; if (ghost) ghost.toggleAttribute('data-white', on); }, end: end };
  };

  Viewer.prototype.find = function () { this.search.focus(); this.search.select(); };

  Viewer.prototype.openExternal = function () {
    if (!this.fileId) return;
    AP.api.open_file(this.fileId).then(complain);
  };

  /* search: the text of every page is read once (getTextContent, no drawing), so a match is found and scrolled to on a
     page that is not drawn yet. Pages that are drawn show their matches marked in the text layer; Enter and Shift+Enter
     step through all matches. A hit is { page, k }: the k-th match on that page, in reading order. */
  var originals = new WeakMap();
  function occurrences(lower, q) { var n = 0, at = 0; while ((at = lower.indexOf(q, at)) >= 0) { n++; at += q.length; } return n; }
  function markPage(box, q) {
    var text = box._ap.text; if (!text) return;
    text.querySelectorAll('span').forEach(function (s) {
      if (s.querySelector('span')) return;
      if (!originals.has(s)) originals.set(s, s.textContent);
      var t = originals.get(s), lower = t.toLowerCase();
      if (!q || lower.indexOf(q) < 0) { if (s.querySelector('mark')) s.textContent = t; return; }
      var html = '', from = 0, at;
      while ((at = lower.indexOf(q, from)) >= 0) { html += esc(t.slice(from, at)) + '<mark class="am-hit">' + esc(t.slice(at, at + q.length)) + '</mark>'; from = at + q.length; }
      s.innerHTML = html + esc(t.slice(from));
    });
  }
  Viewer.prototype.pageTexts = function () {
    var v = this;
    if (v.textsFor !== v.doc) {
      v.textsFor = v.doc;
      var doc = v.doc;
      v.textsP = Promise.all(v.pages.map(function (p) {
        return p.getTextContent().then(function (c) { return c.items.map(function (it) { return it.str || ''; }); });
      })).catch(function () {   /* the PDF was closed for another meanwhile: no text, read again next time */
        if (v.textsFor === doc) v.textsFor = null;
        return [];
      });
    }
    return v.textsP;
  };
  Viewer.prototype.highlight = function (scroll) {
    var v = this, q = v.search.value.trim().toLowerCase(), tk = ++v.searchToken, doc = v.doc;
    v.query = q;
    v.pageEls.forEach(function (b) { markPage(b, q); });
    if (!q || !doc) { v.hits = []; v.hit = -1; return Promise.resolve(v.showHit(false)); }
    return v.pageTexts().then(function (texts) {
      if (tk !== v.searchToken || doc !== v.doc) return;
      var hits = [];
      texts.forEach(function (items, page) {
        var n = items.reduce(function (a, t) { return a + occurrences(t.toLowerCase(), q); }, 0);
        for (var k = 0; k < n; k++) hits.push({ page: page, k: k });
      });
      v.hits = hits; v.hit = hits.length ? 0 : -1;
      return v.showHit(scroll);
    });
  };
  Viewer.prototype.step = function (d) {
    if (!this.hits.length) { this.highlight(true); return; }
    this.hit = (this.hit + d + this.hits.length) % this.hits.length; this.showHit(true);
  };
  /* the current match gets its own mark, if its page is drawn */
  Viewer.prototype.markCurrent = function () {
    var v = this, h = v.hits[v.hit];
    v.area.querySelectorAll('mark[data-current]').forEach(function (m) { m.removeAttribute('data-current'); });
    if (!h || !v.pageEls[h.page]) return null;
    var marks = v.pageEls[h.page].querySelectorAll('mark.am-hit'), m = marks[Math.min(h.k, marks.length - 1)];
    if (m) m.toggleAttribute('data-current', true);
    return m || null;
  };
  Viewer.prototype.showHit = function (scroll) {
    var v = this, tk = ++v.hitToken, h = v.hits[v.hit];
    v.hitsText.textContent = !v.search.value.trim() ? '' : v.hits.length ? (v.hit + 1) + ' of ' + v.hits.length : 'No Matches';
    v.markCurrent();
    if (!scroll || !h) return Promise.resolve();
    /* bring the page into view first (that starts its drawing), then wait for it and centre the match */
    var box = v.pageEls[h.page];
    if (!box._ap.canvas || stale(v, box._ap)) reveal(v.area, box, 'start');
    v.track();
    return v.renderNow(h.page).then(function () {
      if (tk !== v.hitToken) return;
      var m = v.markCurrent(); if (m) reveal(v.area, m, 'center');
    });
  };

  AP.viewer = {
    mount: function (el, opts) { return el._amViewer || (el._amViewer = new Viewer(el, opts)); },
    active: function () { return all.filter(function (v) { return v.el.isConnected && v.el.getClientRects().length; })[0] || null; }
  };
})();
