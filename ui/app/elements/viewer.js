/* PDF viewer (.ap-viewer, AP_Design.md §6.6).
   PDF.js renders each page to a canvas with its text layer, so text can be selected, searched and copied. The bytes
   come from Python (AP.api.pdf(docId), base64), never from a file URL. The paper stays white in both themes (a
   scoped light theme on each page); the PDF is never inverted. Rotation is for viewing only.

   AP.viewer.mount(el, { docId }) → a viewer; viewer.load(docId), viewer.loadFile(file), .zoom(mode | factor), .rotate(), .find(), .openExternal().
   AP.viewer.active() → the viewer on screen, if any (the commands use it). */
(function () {
  var AP = window.AP = window.AP || {};
  var CSS_UNITS = 96 / 72;           /* PDF points to CSS pixels: "100%" means the paper's real size */
  var MAX_FIT = 1.25;                /* Fit Width never blows a page past 125% on a wide monitor */
  var MIN_ZOOM = 0.25, MAX_ZOOM = 4, STEP = 1.2;
  var all = [];

  var libPromise = null;
  function base() { return new URL('vendor/pdfjs/', document.baseURI).href; }
  function pdfjs() {
    if (!libPromise) {
      libPromise = import(base() + 'pdf.min.mjs').then(function (lib) {
        lib.GlobalWorkerOptions.workerSrc = base() + 'pdf.worker.min.mjs';
        return lib;
      });
      libPromise.catch(function () { libPromise = null; });
    }
    return libPromise;
  }
  function bytes(b64) { var s = atob(b64), a = new Uint8Array(s.length); for (var i = 0; i < s.length; i++) a[i] = s.charCodeAt(i); return a; }
  function esc(t) { return String(t).replace(/[&<>"]/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]; }); }
  /* the viewer is its own pane: only .ap-viewer-pages scrolls. Scroll that element by hand (never scrollIntoView, which
     would also move the hidden-overflow panes around it) so that `el` lands `place` ('start' or 'center') in the pane */
  function reveal(area, el, place) {
    var a = area.getBoundingClientRect(), r = el.getBoundingClientRect();
    var d = place === 'center' ? (r.top + r.height / 2) - (a.top + a.height / 2) : r.top - a.top - parseFloat(getComputedStyle(area).paddingTop);
    area.scrollTop += d;
    if (place === 'center' && (r.left < a.left || r.right > a.right)) area.scrollLeft += (r.left + r.width / 2) - (a.left + a.width / 2);
  }

  var BAR =
    '<div class="ap-viewer-bar" role="toolbar" aria-label="PDF">' +
      '<button class="s4-icon-button" type="button" data-act="prev" aria-label="Previous Page" data-tooltip="Previous Page (Page Up)"><span class="s4-icon" data-icon="chevron-up"></span></button>' +
      '<span class="ap-viewer-pageno" aria-live="polite">Page – of –</span>' +
      '<button class="s4-icon-button" type="button" data-act="next" aria-label="Next Page" data-tooltip="Next Page (Page Down)"><span class="s4-icon" data-icon="chevron-down"></span></button>' +
      '<span class="ap-viewer-gap"></span>' +
      '<div class="s4-button-group" data-connected data-select="single" data-fit="content" aria-label="Zoom">' +
        '<button class="s4-button" type="button" value="width" aria-pressed="true">Fit Width</button>' +
        '<button class="s4-button" type="button" value="page">Fit Page</button>' +
        '<button class="s4-button" type="button" value="actual">100%</button>' +
      '</div>' +
      '<button class="s4-icon-button" type="button" data-act="zoom-out" aria-label="Zoom Out" data-tooltip="Zoom Out (Ctrl+−)"><span class="s4-icon" data-icon="ap-zoom-out"></span></button>' +
      '<span class="ap-viewer-zoom" aria-live="polite">100%</span>' +
      '<button class="s4-icon-button" type="button" data-act="zoom-in" aria-label="Zoom In" data-tooltip="Zoom In (Ctrl+=)"><span class="s4-icon" data-icon="ap-zoom-in"></span></button>' +
      '<button class="s4-icon-button" type="button" data-act="rotate" aria-label="Rotate View" data-tooltip="Rotate (view only, never saved)"><span class="s4-icon" data-icon="ap-rotate"></span></button>' +
      '<span class="ap-viewer-grow"></span>' +
      '<div class="s4-search" role="search"><span class="s4-icon" data-icon="search"></span>' +
        '<input class="s4-search-input" type="search" placeholder="Search PDF" aria-label="Search in the PDF" data-act="search">' +
      '</div>' +
      '<span class="ap-viewer-hits" aria-live="polite"></span>' +
      '<button class="s4-button" data-variant="text" type="button" data-act="external" aria-label="Open in Acrobat" data-tooltip="Open in Acrobat (Ctrl+Shift+O)"><span class="s4-icon" data-icon="export"></span><span class="ap-viewer-label">Open in Acrobat</span></button>' +
    '</div>' +
    '<div class="ap-viewer-pages" tabindex="0" aria-label="Pages"></div>';

  function Viewer(el, opts) {
    var v = this;
    v.el = el; v.docId = null; v.doc = null; v.pages = []; v.pageEls = []; v.mode = 'width'; v.scale = CSS_UNITS;
    v.rotation = 0; v.current = 1; v.hits = []; v.hit = -1; v.token = 0; v.width = 0;
    el.classList.add('ap-viewer');
    el.innerHTML = BAR;
    v.bar = el.querySelector('.ap-viewer-bar');
    v.area = el.querySelector('.ap-viewer-pages');
    v.pageNo = el.querySelector('.ap-viewer-pageno');
    v.zoomText = el.querySelector('.ap-viewer-zoom');
    v.group = el.querySelector('.s4-button-group');
    v.search = el.querySelector('[data-act="search"]');
    v.hitsText = el.querySelector('.ap-viewer-hits');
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
      if (v.mode !== 'custom' && v.mode !== 'actual') { clearTimeout(v._rs); v._rs = setTimeout(function () { v.render(); }, 120); }
    }).observe(v.area);
    v.setEnabled(false);
    all.push(v);
    if (opts && opts.docId) v.load(opts.docId);
  }

  Viewer.prototype.setEnabled = function (on) {
    this.bar.querySelectorAll('button, input').forEach(function (b) { if (b.dataset.act !== 'external') b.disabled = !on; });
  };

  Viewer.prototype.state = function (html, busy) {
    this.area.innerHTML = html; this.area.toggleAttribute('aria-busy', !!busy);
    if (!busy) S4.init(this.area);
  };

  /* the common part: show "source", a Promise of { error } or { name, data (Uint8Array) } */
  Viewer.prototype.show = function (source) {
    var v = this, token = ++v.token;
    v.doc = null; v.pages = []; v.pageEls = []; v.rotation = 0; v.hits = []; v.hit = -1;
    v.setEnabled(false); v.pageNo.textContent = 'Page – of –'; v.hitsText.textContent = '';
    v.state('<div class="s4-skeleton ap-viewer-skeleton" aria-hidden="true"></div>', true);
    return Promise.all([source, pdfjs()]).then(function (res) {
      if (token !== v.token) return;
      var r = res[0], lib = res[1];
      if (AP.isError(r)) return v.broken(r.error.code === 'not_found' ? 'This Document Is Missing' : 'This PDF Can’t Be Shown', r.error.message);
      return lib.getDocument({ data: r.data, standardFontDataUrl: base() + 'standard_fonts/', wasmUrl: base() + 'wasm/', isEvalSupported: false, enableXfa: false }).promise
        .then(function (doc) {
          if (token !== v.token) return;
          v.doc = doc; v.name = r.name;
          var list = []; for (var i = 1; i <= doc.numPages; i++) list.push(doc.getPage(i));
          return Promise.all(list).then(function (pages) { if (token !== v.token) return; v.pages = pages; v.setEnabled(true); v.width = v.area.clientWidth; return v.render(); });
        }, function (e) {
          if (token !== v.token) return;
          var pw = e && e.name === 'PasswordException';
          v.broken(pw ? 'This PDF Has a Password' : 'This PDF Can’t Be Shown', pw ? 'It is password-protected. Open it in Acrobat to read it.' : 'It may be damaged or not a PDF. Try opening it in Acrobat.');
        });
    }, function () {
      if (token === v.token) v.broken('The Viewer Didn’t Start', 'PDF.js could not load. Restart AP; if it keeps happening, tell Claude.');
    });
  };

  /* a document AP holds (the bytes come from Python) */
  Viewer.prototype.load = function (docId) {
    this.docId = docId; this.local = false; this.bar.querySelector('[data-act="external"]').hidden = false;
    return this.show(AP.api.pdf(docId).then(function (r) { return AP.isError(r) ? r : { name: r.name, data: bytes(r.data_base64) }; }));
  };

  /* a PDF a person picked or dropped: shown from the File in the page. View only: nothing is read by Python,
     copied, stored or sent. There is no document id, so Open in Acrobat has nothing to open. */
  Viewer.prototype.loadFile = function (file) {
    this.docId = null; this.local = true; this.bar.querySelector('[data-act="external"]').hidden = true;
    return this.show(file.arrayBuffer().then(function (buf) { return { name: file.name, data: new Uint8Array(buf) }; },
      function () { return { error: { code: 'unreadable', message: 'AP could not read that file. It may be open in another program.' } }; }));
  };

  Viewer.prototype.broken = function (title, text) {
    this.setEnabled(false);
    this.state('<div class="s4-empty ap-viewer-state"><span class="s4-empty-icon"><span class="s4-icon" data-icon="document"></span></span>' +
      '<h2 class="s4-empty-title">' + esc(title) + '</h2><p class="s4-empty-text">' + esc(text) + '</p>' +
      (this.local ? '' : '<button class="s4-button" data-variant="tonal" type="button" data-broken-external>Open in Acrobat</button>') + '</div>', false);
    var v = this, b = this.area.querySelector('[data-broken-external]'); if (b) b.addEventListener('click', function () { v.openExternal(); });
  };

  /* the scale for the zoom mode, from the first page (invoices are one size throughout) */
  Viewer.prototype.scaleFor = function (mode) {
    var p = this.pages[0]; if (!p) return CSS_UNITS;
    var vp = p.getViewport({ scale: 1, rotation: this.rotation });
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

  Viewer.prototype.render = function () {
    var v = this; if (!v.doc) return Promise.resolve();
    var token = ++v.token, lib;
    v.scale = v.scaleFor(v.mode);
    v.zoomText.textContent = Math.round(v.scale / CSS_UNITS * 100) + '%';
    var dpr = window.devicePixelRatio || 1;
    v.area.innerHTML = ''; v.area.removeAttribute('aria-busy'); v.pageEls = [];
    return pdfjs().then(function (l) {
      lib = l;
      return Promise.all(v.pages.map(function (page, i) {
        var vp = page.getViewport({ scale: v.scale, rotation: v.rotation });
        var box = document.createElement('div');
        box.className = 'ap-viewer-page'; box.dataset.theme = 'light'; box.dataset.pdfPage = i + 1;
        box.setAttribute('aria-label', 'Page ' + (i + 1));
        box.style.width = Math.floor(vp.width) + 'px'; box.style.height = Math.floor(vp.height) + 'px';
        /* PDF.js sizes its text layer from these two (pdf_viewer.css sets them on its own pages) */
        box.style.setProperty('--total-scale-factor', String(v.scale));
        box.style.setProperty('--scale-round-x', '1px'); box.style.setProperty('--scale-round-y', '1px');
        var canvas = document.createElement('canvas');
        canvas.width = Math.floor(vp.width * dpr); canvas.height = Math.floor(vp.height * dpr);
        canvas.style.width = Math.floor(vp.width) + 'px'; canvas.style.height = Math.floor(vp.height) + 'px';
        canvas.setAttribute('aria-hidden', 'true');
        var text = document.createElement('div'); text.className = 'ap-viewer-text';
        /* see-through text over the drawn page: the contrast checker reads the canvas, not this layer */
        text.setAttribute('data-s4-skip', '');
        box.appendChild(canvas); box.appendChild(text); v.area.appendChild(box); v.pageEls.push(box);
        var drawing = page.render({ canvasContext: canvas.getContext('2d'), canvas: canvas, viewport: vp, transform: dpr !== 1 ? [dpr, 0, 0, dpr, 0, 0] : null }).promise;
        var layer = new lib.TextLayer({ textContentSource: page.streamTextContent(), container: text, viewport: vp }).render();
        return Promise.all([drawing, layer]).catch(function (e) { if (token === v.token) console.warn('AP: page ' + (i + 1) + ' did not draw', e); });
      }));
    }).then(function () {
      if (token !== v.token) return;
      v.track();
      if (v.search.value.trim()) v.highlight(false);
      AP.emit('viewer-rendered', { docId: v.docId, pages: v.pages.length });
    });
  };

  Viewer.prototype.track = function () {
    if (!this.pageEls.length) return;
    var line = this.area.getBoundingClientRect().top + parseFloat(getComputedStyle(this.area).paddingTop) + 8, n = 1;
    this.pageEls.forEach(function (p, i) { if (p.getBoundingClientRect().top <= line) n = i + 1; });
    this.current = n;
    this.pageNo.textContent = 'Page ' + n + ' of ' + this.pageEls.length;
    this.bar.querySelector('[data-act="prev"]').disabled = n <= 1;
    this.bar.querySelector('[data-act="next"]').disabled = n >= this.pageEls.length;
  };

  Viewer.prototype.go = function (n) {
    if (!this.pageEls.length) return;
    n = Math.max(1, Math.min(this.pageEls.length, n));
    reveal(this.area, this.pageEls[n - 1], 'start');
    this.track();
  };

  Viewer.prototype.zoom = function (how) {
    if (!this.doc) return;
    if (typeof how === 'number') { this.scale = Math.max(MIN_ZOOM * CSS_UNITS, Math.min(MAX_ZOOM * CSS_UNITS, this.scale * how)); this.mode = 'custom'; }
    else this.mode = how;
    this.group.querySelectorAll('[value]').forEach(function (b) { b.setAttribute('aria-pressed', String(b.value === how)); });
    var page = this.current;
    var v = this; return this.render().then(function () { v.go(page); });
  };

  Viewer.prototype.rotate = function () { if (!this.doc) return; this.rotation = (this.rotation + 90) % 360; var p = this.current, v = this; return this.render().then(function () { v.go(p); }); };

  Viewer.prototype.find = function () { this.search.focus(); this.search.select(); };

  Viewer.prototype.openExternal = function () {
    if (this.local) { S4.snackbar({ text: 'This PDF is only shown here. Open it from its own folder in Acrobat.' }); return; }
    if (!this.docId) return;
    AP.api.open_external(this.docId).then(function (r) { if (AP.isError(r)) S4.snackbar({ text: r.error.message }); });
  };

  /* search: mark every match in the text layer; Enter and Shift+Enter step through them */
  var originals = new WeakMap();
  Viewer.prototype.highlight = function (scroll) {
    var q = this.search.value.trim().toLowerCase(), hits = [];
    this.area.querySelectorAll('.ap-viewer-text span').forEach(function (s) {
      if (s.querySelector('span')) return;
      if (!originals.has(s)) originals.set(s, s.textContent);
      var t = originals.get(s), lower = t.toLowerCase();
      if (!q || lower.indexOf(q) < 0) { if (s.querySelector('mark')) s.textContent = t; return; }
      var html = '', from = 0, at;
      while ((at = lower.indexOf(q, from)) >= 0) { html += esc(t.slice(from, at)) + '<mark class="ap-hit">' + esc(t.slice(at, at + q.length)) + '</mark>'; from = at + q.length; }
      s.innerHTML = html + esc(t.slice(from));
      s.querySelectorAll('mark').forEach(function (m) { hits.push(m); });
    });
    this.hits = hits; this.hit = hits.length ? 0 : -1;
    this.showHit(scroll);
  };
  Viewer.prototype.step = function (d) {
    if (!this.hits.length) { this.highlight(true); return; }
    this.hit = (this.hit + d + this.hits.length) % this.hits.length; this.showHit(true);
  };
  Viewer.prototype.showHit = function (scroll) {
    var v = this;
    v.hits.forEach(function (m, i) { m.toggleAttribute('data-current', i === v.hit); });
    v.hitsText.textContent = !v.search.value.trim() ? '' : v.hits.length ? (v.hit + 1) + ' of ' + v.hits.length : 'No Matches';
    if (scroll && v.hit >= 0) reveal(v.area, v.hits[v.hit], 'center');
  };

  AP.viewer = {
    mount: function (el, opts) { return el._apViewer || (el._apViewer = new Viewer(el, opts)); },
    active: function () { return all.filter(function (v) { return v.el.isConnected && v.el.getClientRects().length; })[0] || null; }
  };
})();
