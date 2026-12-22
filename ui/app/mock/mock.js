/* The made-up answers for a plain browser. ?state=first-run|loading|empty|stale|failed|no-run|error&frameless */
(function () {
  var q = new URLSearchParams(location.search), state = q.get('state') || '', snap = AP.mockSnapshot;
  var wait = function (v, ms) { return new Promise(function (r) { setTimeout(function () { r(v); }, ms == null ? 60 : ms); }); };
  var STEPS = ['Reading the tracker', 'Reading the SAP exports', 'Checking the PDFs', 'Matching invoices'];
  var gone = state === 'folder-gone', ready = state !== 'first-run', busy = false, demo = q.has('demo');
  var log = AP.mockCalls = [];

  if (state === 'empty') Object.assign(snap, { duplicates: [], changes: [], checked: [], files: [], shared: [], news: [], marks: {}, pos: [], prs: [], invoices: [], metrics: { stages: [], months: [], aging: [], people: [], vendors: [], history: [] } });
  if (state === 'done') Object.assign(snap, { duplicates: [], changes: [], checked: [], files: [] });
  if (state === 'stale') { snap.run.exports_date = '2026-12-18'; snap.run.exports_fresh = false; snap.run.warnings = ['The newest SAP exports are from Friday.']; }
  if (state === 'no-run') { snap.run.claude_run_at = null; snap.changes = snap.changes.filter(function (c) { return c.sure; }); snap.run.held_suggestions = 6; }

  function run() {
    if (busy) return false;
    busy = true;
    var hold = state === 'loading';
    STEPS.reduce(function (p, label, i) {
      return p.then(function () { AP.emit('progress', { step: i + 1, steps: STEPS.length, label: label }); return hold && i === 1 ? new Promise(function () {}) : wait(0, 260); });
    }, wait(0, 30)).then(function () {
      busy = false;
      if (state === 'failed' || state === 'error') return AP.emit('refresh_failed', { message: 'The tracker could not be read. OneDrive may still be syncing it.' });
      var fresh = JSON.parse(JSON.stringify(snap)); fresh.run.refreshed_at = '2026-12-22T09:41:00'; fresh.run.demo = demo;
      AP.emit('snapshot', { snapshot: fresh });
    });
    return true;
  }
  AP.mock = {
    app_info: function () { return wait({ version: '1.0.0', build: '412', built: '2026-12-22', commit: '8c98dcf', frameless: q.has('frameless') || !q.has('framed'), demo: demo, orion: '2.2.1', windows: '11' }); },
    window_action: function (a) { log.push(['window', a]); AP.emit('window', { maximized: a === 'maximize', focused: true, fullscreen: false }); return wait({ ok: true }); },
    setup_status: function () { if (gone) { gone = q.has('still'); return wait({ ready: false, folder: 'C:\\Users\\sample\\Finance\\1391 - Services\\Accounts Payable', problems: ['The AP folder is not there any more. Is OneDrive running?'], tracker: null, exports: null, results: null }); } return wait(ready ? { ready: true, folder: 'C:\\Users\\sample\\Finance\\1391 - Services\\Accounts Payable', problems: [], tracker: '2026 Accounts Payable.xlsx', exports: 'SAP Exports\\12 22 2026', results: state === 'no-run' ? null : 'AP Matching Data\\ap-results.json' } : { ready: false, folder: null, problems: [], tracker: null, exports: null, results: null }); },
    choose_folder: function () { if (q.has('wrong-folder') && !ready) { ready = true; return wait({ ready: false, folder: 'C:\\Users\\sample\\Desktop', problems: ['There is no tracker in this folder.', 'There is no SAP Exports folder in it.'], tracker: null, exports: null, results: null }); } ready = true; return AP.mock.setup_status(); },
    snapshot: function () { return wait({ snapshot: state === 'loading' || state === 'error' || state === 'first-run' ? null : JSON.parse(JSON.stringify(snap)), refreshing: false }); },
    refresh: function () { return wait({ started: run() }, 10); },
    set_mark: function (key, status, note) { log.push(['set_mark', key, status, note]); var m = { status: status, note: note || '', at: '2026-12-22T09:45:00', label: '' }; snap.marks[key] = m; return wait({ mark: m }); },
    clear_mark: function (key) { log.push(['clear_mark', key]); delete snap.marks[key]; return wait({ cleared: true }); },
    go_to_cell: function (id, field) {
      log.push(['go_to_cell', id, field]);
      var i = snap.invoices.filter(function (x) { return x.id === id; })[0];
      if (q.get('excel') === 'closed') return wait({ error: { code: 'tracker_not_open', message: 'The tracker is not open in Excel.' } });
      if (q.get('excel') === 'busy') return wait({ error: { code: 'excel_busy', message: 'Excel is busy. Finish editing the cell, then try again.' } });
      return wait({ ok: true, cell: (field === 'GR' ? 'O' : 'N') + i.row, hidden: q.get('excel') === 'hidden', message: q.get('excel') === 'hidden' ? 'A filter hides that row in Excel.' : '' });
    },
    open_tracker: function () { log.push(['open_tracker']); return wait({ ok: true }); },
    pdf: function (id) {
      log.push(['pdf', id]);
      if (id === 'pdf-x2') return wait({ error: { code: 'not_found', message: 'The PDF is no longer where it was. It may have been moved or renamed.' } }, 200);
      if (id === 'pdf-x1') return wait({ error: { code: 'cloud_only', message: 'OneDrive has not downloaded this PDF yet. Open it once, then try again.' } }, 200);
      var i = snap.invoices.filter(function (x) { return x.file_id === id; })[0];
      if (!i) return wait({ error: { code: 'not_found', message: 'The PDF is no longer where it was.' } });
      return wait({ name: i.file_name, data: AP.mockPdf(i) }, 120);
    },
    open_file: function (id) { log.push(['open_file', id]); return wait({ ok: true }); },
    show_in_folder: function (id) { log.push(['show_in_folder', id]); return wait({ ok: true }); },
    export_excel: function (view, ids) { log.push(['export_excel', view, ids]); return wait({ name: 'AP ' + view + ' 12-22-2026.xlsx', path: 'C:\\sample' }, 400); },
    open_export: function (name) { log.push(['open_export', name]); return wait({ ok: true }); },
    set_demo: function (on) { log.push(['set_demo', on]); return wait({ demo: on }); }
  };
})();
