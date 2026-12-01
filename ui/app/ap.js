/* AP's boot: theme, icons, the views, the commands and menus, the sidebar, the status bar, the window. */
(function () {
  var AP = window.AP;
  var app = document.querySelector('.s4-app');
  var $ = function (id) { return document.getElementById(id); };

  /* the brand is fixed (brand.css paints it on the first frame); light/dark and contrast are the person's own */
  S4.theme.restore('ap-theme', { mode: 'system', seed: '#ce0057', variant: 'fidelity' }, { only: ['mode', 'contrast'] });

  /* Solar icons Orion does not name (Solar icons by 480 Design, CC BY 4.0), from Orion's own Solar source */
  S4.icon.add({
    'ap-zoom-in': '<path fill="currentColor" d="M11.157 20.313a9.157 9.157 0 1 0 0-18.313a9.157 9.157 0 0 0 0 18.313" opacity=".5"/><path fill="currentColor" fill-rule="evenodd" d="M11.157 8.024c.399 0 .722.324.722.723v1.687h1.687a.723.723 0 1 1 0 1.446H11.88v1.687a.723.723 0 1 1-1.445 0V11.88H8.747a.723.723 0 1 1 0-1.446h1.687V8.747c0-.399.323-.723.723-.723" clip-rule="evenodd"/><path fill="currentColor" d="m17.1 18.122l3.666 3.666a.723.723 0 0 0 1.023-1.022L18.122 17.1a9 9 0 0 1-1.022 1.022"/>',
    'ap-zoom-out': '<path fill="currentColor" d="M11.157 20.313a9.157 9.157 0 1 0 0-18.313a9.157 9.157 0 0 0 0 18.313" opacity=".5"/><path fill="currentColor" d="M17.1 18.122a9 9 0 0 0 1.022-1.022l3.666 3.666a.723.723 0 0 1-1.022 1.022z"/><path fill="currentColor" fill-rule="evenodd" d="M8.023 11.157c0-.4.324-.723.723-.723h4.82a.723.723 0 1 1 0 1.445h-4.82a.723.723 0 0 1-.723-.723" clip-rule="evenodd"/>',
    'ap-rotate': '<g fill="currentColor"><path fill-rule="evenodd" d="M6.87348 7.87338C9.01606 5.7308 12.1674 5.20902 14.8007 6.31041L15.9309 5.18019C12.6515 3.53111 8.55119 4.07435 5.81282 6.81272C2.39573 10.2298 2.39573 15.77 5.81282 19.1871C9.2299 22.6042 14.7701 22.6042 18.1872 19.1871C20.1746 17.1997 21.0057 14.4933 20.6819 11.9072C20.6304 11.4962 20.2555 11.2048 19.8445 11.2562C19.4335 11.3077 19.142 11.6826 19.1935 12.0936C19.4622 14.24 18.7727 16.4802 17.1265 18.1264C14.2952 20.9577 9.70478 20.9577 6.87348 18.1264C4.04217 15.2951 4.04217 10.7047 6.87348 7.87338Z" clip-rule="evenodd" opacity=".5"/><path d="M18.7212 4.20119C18.7212 3.89785 18.5384 3.62437 18.2582 3.50828C17.9779 3.3922 17.6553 3.45637 17.4408 3.67086L15.9314 5.18028L14.8012 6.3105L13.1982 7.9135C12.9837 8.128 12.9195 8.45059 13.0356 8.73085C13.1517 9.0111 13.4252 9.19383 13.7285 9.19383H17.9712C18.3854 9.19383 18.7212 8.85805 18.7212 8.44383V4.20119Z"/></g>',
    'ap-maximize': '<g fill="currentColor"><path d="M2 12C2 7.28595 2 4.92893 3.46447 3.46447C4.92893 2 7.28595 2 12 2C16.714 2 19.0711 2 20.5355 3.46447C22 4.92893 22 7.28595 22 12C22 16.714 22 19.0711 20.5355 20.5355C19.0711 22 16.714 22 12 22C7.28595 22 4.92893 22 3.46447 20.5355C2 19.0711 2 16.714 2 12Z" opacity=".5"/><path fill-rule="evenodd" d="M14 7.75C13.5858 7.75 13.25 7.41421 13.25 7C13.25 6.58579 13.5858 6.25 14 6.25H17C17.4142 6.25 17.75 6.58579 17.75 7V10C17.75 10.4142 17.4142 10.75 17 10.75C16.5858 10.75 16.25 10.4142 16.25 10V8.81066L14.0303 11.0303C13.7374 11.3232 13.2626 11.3232 12.9697 11.0303C12.6768 10.7374 12.6768 10.2626 12.9697 9.96967L15.1893 7.75H14ZM11.0303 12.9697C11.3232 13.2626 11.3232 13.7374 11.0303 14.0303L8.81066 16.25H10C10.4142 16.25 10.75 16.5858 10.75 17C10.75 17.4142 10.4142 17.75 10 17.75H7C6.58579 17.75 6.25 17.4142 6.25 17V14C6.25 13.5858 6.58579 13.25 7 13.25C7.41421 13.25 7.75 13.5858 7.75 14V15.1893L9.96967 12.9697C10.2626 12.6768 10.7374 12.6768 11.0303 12.9697Z" clip-rule="evenodd"/></g>'
  });

  /* ---------- the record changed: every list reloads (shared contract) ----------
     A view that changes the record calls AP.emit('record-changed', { source: '<area>' }). AP.changes counts them.
     AP.fresh(section, load) wraps a screen's own load: several requests in one tick run once, a request while one is
     running runs again right after, and the screen reloads on the event when it is showing or, when it is shown next,
     if its data is older than the last change. A screen draws the grey skeleton only while it has no data. */
  AP.changes = 0;
  AP.on('record-changed', function () { AP.changes++; });
  AP.fresh = function (section, load) {
    var s = { seen: AP.changes, busy: false, again: false, timer: 0 };
    function done() { s.busy = false; if (s.again) { s.again = false; return run(); } }
    function run() {
      if (s.busy) { s.again = true; return Promise.resolve(); }
      s.busy = true; s.seen = AP.changes;
      var p; try { p = load(); } catch (e) { console.warn('AP: a screen could not load', e); }
      return Promise.resolve(p).then(done, function (e) { console.warn('AP: a screen could not load', e); return done(); });
    }
    function soon() { if (!s.timer) s.timer = setTimeout(function () { s.timer = 0; run(); }, 0); }
    AP.on('record-changed', function () { if (!section.hidden) soon(); });
    new MutationObserver(function () { if (!section.hidden && s.seen < AP.changes) soon(); })
      .observe(section, { attributes: true, attributeFilter: ['hidden'] });
    return run;
  };
  /* table.setRows for a list that may get shorter. Orion's table keeps the index of the row the keyboard was on and,
     on setRows, reads the NEW rows at that index before drawing: past the end that is undefined and it throws
     (orion.js keyOf, "reading 'id'"), which left the list on its skeleton. Forget the keyboard row first. */
  AP.setRows = function (table, rows) {
    var at = table.items && table.items[table.current];
    if (at && at.i != null && at.i >= rows.length) table.current = -1;
    return table.setRows(rows);
  };

  /* the views draw themselves, then the commands and menus */
  document.querySelectorAll('.s4-view[data-view]').forEach(function (s) { AP.views.render(s); });
  AP.setupCommands(app);

  /* the Sample PDF page: the viewer on a made-up invoice (P1's demo of §6.6) */
  var sample = document.querySelector('[data-page="sample-pdf"]'), sampleViewer = null;
  function openSample() { if (!sampleViewer) sampleViewer = AP.viewer.mount($('sample-viewer'), { docId: 'sample' }); }
  sample.addEventListener('s4-open', openSample);
  if (!sample.hidden) openSample();
  AP.on('backend', function () { if (sampleViewer) sampleViewer.load('sample'); });
  AP.on('viewer-rendered', function () { S4.commands.refresh(); });

  /* the Inbox Files group: the PDFs waiting in the inbox folder (none until P3) */
  var files = $('inbox-files');
  function showFiles(list) {
    S4.tree.render(files, (list || []).map(function (f) { return { id: f.id, label: f.name, icon: 'document' }; }));
    $('inbox-files-empty').hidden = !!(list && list.length);
  }
  showFiles([]);

  /* a view or page that wants the whole window (the register, the invoice page) says data-width="full"; Orion reads that
     attribute on the content, so it follows whichever of them is showing */
  var content = document.querySelector('.s4-content');
  function pageWidth() {
    var shown = content.querySelector(':scope > :is(.s4-view, .s4-subpage):not([hidden])');
    if (shown && shown.dataset.width === 'full') content.dataset.width = 'full'; else delete content.dataset.width;
  }
  new MutationObserver(pageWidth).observe(content, { subtree: true, attributes: true, attributeFilter: ['hidden'] });
  pageWidth();

  /* the status bar: honest words until the record exists */
  function status() {
    AP.api.app_info().then(function (info) {
      if (AP.isError(info)) return;
      $('sb-version').textContent = 'AP ' + info.version;
      $('sb-preview').hidden = !info.mock;
      var folder = info.mode === 'folder' && info.folder;
      $('sb-demo').hidden = !info.demo;
      if (folder) $('sb-demo').hidden = false;
      $('sb-demo').lastChild.textContent = folder ? 'Demo Folder: ' + folder.name : 'Demo: Made-Up Data';
      if (folder) $('sb-demo').title = folder.path;
      /* Windows' own title bar (the fallback): Orion's window buttons step out */
      document.querySelector('.s4-window-controls').hidden = info.frameless === false;
      /* in demo this is the demo world's own made-up database */
      database(info.database);
    });
  }
  /* the database item: what is there, and when it was last imported */
  function database(db) {
    var text;
    if (!db || !db.present) text = 'No Database Yet';
    else {
      text = db.invoices.toLocaleString() + (db.invoices === 1 ? ' Invoice' : ' Invoices') +
        (db.last_import ? ' · Imported ' + AP.invoices.dateText(db.last_import) : ' · Not Imported');
      if (db.notice) text += ' · Check the Backup';
    }
    $('sb-db-text').textContent = text;
    $('sb-db').title = db && db.present ? (db.file || '') + (db.notice ? ': ' + db.notice : '') : (db && db.message) || '';
  }

  /* the position: "Invoice 3 of 214" while a row is selected in the register */
  function position() {
    var shown = !document.querySelector('.s4-view[data-view="invoices"]').hidden;
    $('sb-position').textContent = shown && AP.invoices ? AP.invoices.position() : '';
  }
  AP.on('invoice-position', position);
  new MutationObserver(position).observe(document.querySelector('.s4-view[data-view="invoices"]'), { attributes: true, attributeFilter: ['hidden'] });
  status();
  AP.on('backend', status);
  AP.on('invoices-loaded', status);
  /* the invoice count follows the record: several changes in one tick read it once */
  var statusSoon = 0;
  AP.on('record-changed', function () { if (!statusSoon) statusSoon = setTimeout(function () { statusSoon = 0; status(); }, 0); });
  $('sb-version').addEventListener('click', function () { S4.commands.run('help.about'); });

  /* the window buttons: inside AP the shell bridge sends them to Python; in a browser preview they say why not */
  document.addEventListener('s4-window', function (e) {
    if (AP.backend === 'pywebview') return;
    AP.api.window_action(e.detail.action).then(function (r) { if (AP.isError(r)) S4.snackbar({ text: r.error.message }); });
  });
  /* double-click on the title bar's empty space maximizes or restores, as Windows does */
  document.querySelector('.s4-titlebar').addEventListener('dblclick', function (e) {
    if (AP.backend === 'pywebview' && e.target.classList.contains('pywebview-drag-region')) AP.api.window_action('toggle');
  });

  document.addEventListener('s4-theme', function () { S4.commands.refresh(); });
})();
