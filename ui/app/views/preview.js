/* PDF Preview: PDFs a person picks (File → Open PDF…, Ctrl+O) or drops on the window, to look at. View only:
   the File objects go straight to PDF.js in this page. Python never gets a path or the bytes, and nothing is
   copied, moved, saved, stored or sent. Adding invoices comes with the Inbox (P3). */
(function () {
  var AP = window.AP = window.AP || {};
  var files = [], current = 0, viewer = null, pending = false;
  var $ = function (id) { return document.getElementById(id); };
  var isPdf = function (f) { return f.type === 'application/pdf' || /\.pdf$/i.test(f.name || ''); };
  var esc = function (t) { return String(t).replace(/[&<>"]/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]; }); };

  function pageEl() { return document.querySelector('[data-page="pdf-preview"]'); }
  function show(i) {
    current = i;
    if (!viewer) viewer = AP.viewer.mount($('preview-viewer'), {});
    viewer.loadFile(files[i]);
  }
  function pick() {
    /* a new group each time, so Orion wires it with its buttons in place */
    var wrap = $('preview-pick-wrap');
    wrap.innerHTML = '<div class="s4-button-group" data-connected data-select="single" data-fit="content" id="preview-pick" aria-label="Open PDFs">' +
      files.map(function (f, i) {
        return '<button class="s4-button" type="button" value="' + i + '" aria-pressed="' + (i === current) + '">' + esc(f.name) + '</button>';
      }).join('') + '</div>';
    S4.init(wrap);
    wrap.hidden = files.length < 2;
    $('preview-pick').addEventListener('s4-change', function (e) {
      var v = e.detail && e.detail.value; if (v != null && files[Number(v)]) show(Number(v));
    });
  }

  /* open a list of Files (from the picker or a drop) */
  AP.preview = {
    open: function (list) {
      var all = Array.prototype.slice.call(list || []), pdfs = all.filter(isPdf), skipped = all.length - pdfs.length;
      if (skipped) S4.snackbar({ text: pdfs.length ? 'Only PDF files can be opened. Skipped ' + skipped + (skipped === 1 ? ' file.' : ' files.')
        : 'Only PDF files can be opened. Nothing was opened.' });
      if (!pdfs.length) return;
      files = pdfs; current = 0; pick();
      if (pageEl().hidden) { pending = true; S4.pages.open(document.querySelector('.s4-app'), 'pdf-preview', { title: 'PDF Preview' }); }
      else show(0);
    },
    files: function () { return files.slice(); }
  };

  pageEl().addEventListener('s4-open', function () { if (pending && files.length) { pending = false; show(0); } });
  var input = $('pdf-input');
  input.addEventListener('change', function () { AP.preview.open(input.files); input.value = ''; });
  /* dropping files anywhere on the window; anything else dragged over is left alone */
  var hasFiles = function (e) { return e.dataTransfer && Array.prototype.indexOf.call(e.dataTransfer.types || [], 'Files') >= 0; };
  document.addEventListener('dragover', function (e) { if (hasFiles(e)) { e.preventDefault(); e.dataTransfer.dropEffect = 'copy'; } });
  document.addEventListener('drop', function (e) { if (hasFiles(e)) { e.preventDefault(); AP.preview.open(e.dataTransfer.files); } });
})();
