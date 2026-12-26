/* The Export window: what, the name, the folder, and what is replaced. Python decides what may be written
   (src/ap/app/bridge_export.py); this only shows it. */
(function () {
  var AP = window.AP, h = AP.h, S = AP.store, $ = AP.$, box = $('export');
  var LABEL = { today: 'Today', orders: 'Purchase Orders', files: 'File Issues', shared: 'Shared Invoices', metrics: 'Metrics', accrual: 'Accrual', invoices: 'All Open Invoices' };
  var IDS = { today: 'today', orders: 'ordersView', shared: 'sharedView' };
  var at = null;                    /* the open window: { what, ids, folder, usual, asked, saving } */
  var wait = 0;

  /* the rows the screen shows, when it shows fewer than all */
  function ids(view) { var s = IDS[view] && AP[IDS[view]]; return s && s.ids ? s.ids() : null; }
  function words(n, noun) { return n.toLocaleString('en-US') + ' ' + noun; }

  function build() {
    AP.draw(box, h`<h2 class="s4-dialog-headline" id="export-title">Export to Excel</h2>
      <div class="s4-dialog-content">
        <div class="s4-button-group" data-connected data-select="single" data-fit="content" id="export-what" aria-label="What to export"><button class="s4-button" type="button" value="screen" aria-pressed="true"></button><button class="s4-button" type="button" value="invoices" aria-pressed="false">All Open Invoices</button><button class="s4-button" type="button" value="all" aria-pressed="false">All Screens</button></div>
        <p class="am-export-count" id="export-count" role="status"></p>
        <div class="s4-text-field"><input id="export-name" type="text" autocomplete="off" spellcheck="false"><label for="export-name">File Name</label></div>
        <div class="am-export-where"><div class="am-grow"><p class="am-muted">Folder</p><p class="am-path" id="export-folder"></p></div>
          <button class="s4-button" data-variant="tonal" data-color="neutral" type="button" id="export-change">Change</button></div>
        <button class="s4-button am-export-usual" data-variant="text" data-size="xs" type="button" id="export-usual" hidden>Use Default Folder</button>
        <div class="am-export-state" role="status"><p id="export-state"></p><button class="s4-button" data-variant="text" data-size="xs" type="button" id="export-show" hidden>Show in Folder</button></div>
      </div>
      <div class="s4-dialog-actions"><button class="s4-button" data-variant="tonal" data-color="neutral" type="button" data-close="cancel">Cancel</button><button class="s4-button" type="button" id="export-go"><span class="s4-icon" data-icon="export"></span>Export</button></div>`);
  }

  function state(text, warn) {
    var el = $('export-state');
    el.textContent = text; el.className = warn ? 'am-export-problem' : 'am-muted';
  }
  function ready(on) { $('export-go').setAttribute('aria-disabled', String(!on)); }

  /* a choice in Accrual that is being saved is in the file too */
  function saved(x) { return x.what === 'accrual' || x.what === 'all' ? AP.accrualView.ready() : Promise.resolve(); }
  /* ask Python again; only the newest answer is shown */
  function look(typed) {
    var mine = at, n = ++mine.asked;
    ready(false);
    return saved(mine).then(function () { return AP.api.export_info(mine.what, mine.ids, typed ? $('export-name').value : null, mine.folder, mine.month); }).then(function (r) {
      if (at !== mine || n !== mine.asked) return;
      if (AP.isError(r)) { state(r.error.message, true); return; }
      mine.folder = r.folder; mine.usual = r.default_folder;
      if (!typed) $('export-name').value = r.name;
      $('export-count').textContent = words(r.count, r.noun) + (r.note ? '. ' + r.note : '');
      $('export-folder').textContent = r.folder;
      $('export-usual').hidden = r.folder === r.default_folder;
      $('export-show').hidden = !r.last || !!r.problem;
      var none = !r.count;
      state(r.problem || (none ? 'There is nothing to export.' : r.exists ? 'Replaces the one from ' + AP.when(r.saved_at, S.today) + '.' : ''), !!r.problem);
      ready(!r.problem && !none);
    });
  }
  function choose(what) {
    at.what = what; at.ids = ids(what);
    return look(false);
  }
  function go() {
    var mine = at;
    if (!mine || mine.saving || $('export-go').getAttribute('aria-disabled') === 'true') return;
    mine.saving = true; clearTimeout(wait); ready(false);
    saved(mine).then(function () { return AP.api.export_excel(mine.what, mine.ids, $('export-name').value, mine.folder, mine.month); }).then(function (r) {
      mine.saving = false;
      if (at !== mine) return;
      if (AP.isError(r)) { state(r.error.message, true); ready(true); return; }
      S4.dialog.close('export');
      S.readActs();
      AP.say('Saved ' + r.name, 'Open', function () { AP.api.open_export().then(function (x) { if (AP.isError(x)) AP.say(x.error.message); }); });
    });
  }

  box.addEventListener('click', function (e) {
    var b = e.target.closest('button'); if (!b || !at) return;
    if (b.parentElement.id === 'export-what') { var what = b.value === 'screen' ? at.view : b.value; if (what !== at.what) choose(what); }
    else if (b.id === 'export-go') go();
    else if (b.id === 'export-usual') { at.folder = at.usual; look(true); }
    else if (b.id === 'export-show') AP.api.show_export().then(function (r) { if (AP.isError(r)) AP.say(r.error.message); });
    else if (b.id === 'export-change') {
      var mine = at;
      AP.api.choose_export_folder(mine.folder).then(function (r) {
        if (at !== mine) return;
        if (AP.isError(r)) state(r.error.message, true);
        else if (!r.cancelled) { mine.folder = r.folder; look(true); }
      });
    }
  });
  box.addEventListener('input', function (e) { if (e.target.id !== 'export-name' || !at) return; at.asked++; ready(true); clearTimeout(wait); wait = setTimeout(function () { look(true); }, 200); });
  box.addEventListener('keydown', function (e) {
    if (e.key !== 'Enter' || e.target.id !== 'export-name') return;
    e.preventDefault(); clearTimeout(wait); look(true).then(go);
  });
  box.addEventListener('s4-close', function () { clearTimeout(wait); at = null; });

  AP.exporter = {
    can: function (view) { return !!S.snap && Object.prototype.hasOwnProperty.call(LABEL, view); },
    open: function (view) {
      if (!AP.exporter.can(view) || box.open) return;
      if (!$('export-what')) build();
      at = { view: view, what: view, ids: null, folder: null, usual: null, asked: 0, saving: false, month: AP.accrualView.month() || null };
      var group = $('export-what'), own = group.querySelector('[value="screen"]');
      group.querySelector('[value="invoices"]').hidden = view === 'invoices';
      own.textContent = LABEL[view];
      group.querySelectorAll('button').forEach(function (b) { b.setAttribute('aria-pressed', String(b === own)); });
      ['export-name', 'export-folder', 'export-count', 'export-state'].forEach(function (id) { var el = $(id); if ('value' in el) el.value = ''; else el.textContent = ''; });
      $('export-usual').hidden = $('export-show').hidden = true;
      S4.dialog.open('export');
      /* the button, not the field: Enter saves, and the cursor is only in the name when the person puts it there */
      $('export-go').focus({ preventScroll: true });
      choose(view);
    }
  };
})();
