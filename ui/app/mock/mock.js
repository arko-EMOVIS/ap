/* The made-up answers for a plain browser. ?state=first-run|loading|empty|stale|failed|no-run|error|big|finished|unsaved|unreadable&frameless */
(function () {
  var q = new URLSearchParams(location.search), state = q.get('state') || '', snap = AP.mockSnapshot;
  var wait = function (v, ms) { return new Promise(function (r) { setTimeout(function () { r(v); }, ms == null ? 60 : ms); }); };
  var STEPS = ['Reading the tracker', 'Reading the SAP exports', 'Checking the PDFs', 'Matching invoices'];
  var gone = state === 'folder-gone', ready = state !== 'first-run', busy = false, demo = q.has('demo');
  var log = AP.mockCalls = [];

  if (state === 'empty') Object.assign(snap, { duplicates: [], changes: [], checked: [], files: [], shared: [], news: [], marks: {}, pos: [], prs: [], invoices: [], metrics: { stages: [], months: [], aging: [], people: [], vendors: [], history: [] } });
  if (state === 'done') Object.assign(snap, { duplicates: [], changes: [], checked: [], files: [] });
  /* nothing to change, but the double entries and the rest of the work are still there */
  if (state === 'finished') { snap.changes = []; snap.checked = []; Object.keys(snap.marks).forEach(function (k) { if (snap.marks[k].status === 'done') delete snap.marks[k]; }); }
  /* one stage holds most of the invoices, so the others are slivers */
  if (state === 'big') {
    var pay = snap.invoices.filter(function (i) { return i.stage === 'to_pay'; });
    for (var k = 1; k < 12; k++) pay.forEach(function (i) { snap.invoices.push(Object.assign({}, i, { id: i.id + '|' + k, number: i.number + '-' + k })); });
    snap.metrics.people.forEach(function (p) { if (p.name === 'You') p.count += pay.length * 11; });
    snap.metrics.stages.forEach(function (s) { if (s.stage === 'to_pay') { s.count = pay.length * 12; s.amounts.forEach(function (a) { a.amount *= 12; }); } });
  }
  if (state === 'unreadable') { snap.run.claude_run_at = null; snap.run.claude_results = 'unreadable'; snap.run.warnings = ['“ap-results.json” is not complete.', 'No results from Claude\'s daily run could be used, so every suggestion comes from the rules alone.', 'The SAP Exports folder could not be read in full.']; }
  if (state === 'stale') { snap.run.exports_date = '2026-12-18'; snap.run.exports_fresh = false; snap.run.warnings = ['The SAP exports are from Friday, December 18. Today’s files still have to be saved.', 'Claude’s daily run is from Friday, December 18, not today.', '1 invoice was recorded after the SAP exports were saved, so its GR still shows as unused: 40466.']; }
  if (state === 'no-run') { snap.run.claude_run_at = null; snap.run.claude_results = 'none'; snap.run.warnings = ['No results from Claude\'s daily run could be used, so every suggestion comes from the rules alone.']; snap.changes = snap.changes.filter(function (c) { return c.sure; }); snap.run.held_suggestions = 6; }

  /* the lines given to someone else, as the engine would answer */
  var rules = [];
  function give(fresh) {
    rules.forEach(function (r) {
      fresh.shared.forEach(function (s) {
        var i = fresh.invoices.filter(function (x) { return x.id === s.invoice_id; })[0], moved = [];
        if (i.vendor_id !== r.vendor_id || (r.invoice && r.invoice !== i.number) || (r.since && i.invoice_date < r.since)) return;
        s.shares.forEach(function (p) { p.lines = p.lines.filter(function (l) { var hit = r.account ? l.account === r.account : l.item === r.item; if (hit) moved.push(Object.assign({}, l, { rule: r })); return !hit; }); });
        if (!moved.length) return;
        var to = s.shares.filter(function (p) { return p.person === r.person && p.pos.indexOf(r.po) >= 0; })[0];
        if (!to) s.shares.push(to = { key: [i.number, i.vendor_id, 'GRREQ', r.po + ' ' + r.person.toUpperCase()].join('|'), person: r.person, group: r.po, pos: [r.po], coding: '', lines: [], billed: 0, grs: [], existing_gr: 0, to_post: 0, over: 0, room: 0, short: 0, notes: [] });
        to.lines = to.lines.concat(moved);
        s.shares = s.shares.filter(function (p) { return p.lines.length; });
        s.shares.forEach(function (p) { p.billed = Math.round(p.lines.reduce(function (a, l) { return a + l.amount; }, 0) * 100) / 100; p.to_post = Math.max(0, Math.round((p.billed - p.existing_gr) * 100) / 100); });
      });
    });
    return fresh;
  }
  function run() {
    if (busy) return false;
    busy = true;
    var hold = state === 'loading';
    STEPS.reduce(function (p, label, i) {
      return p.then(function () { AP.emit('progress', { step: i + 1, steps: STEPS.length, label: label }); return hold && i === 1 ? new Promise(function () {}) : wait(0, 260); });
    }, wait(0, 30)).then(function () {
      busy = false;
      if (state === 'failed' || state === 'error') return AP.emit('refresh_failed', { message: 'The tracker could not be read. OneDrive may still be syncing it.' });
      var fresh = give(JSON.parse(JSON.stringify(snap))); fresh.run.refreshed_at = '2026-12-22T09:41:00'; fresh.run.demo = demo;
      /* marked done, but nobody saved the tracker: a refresh brings them back */
      if (state === 'unsaved') snap.changes.forEach(function (c) { var m = snap.marks[c.key]; if (m && m.status === 'done' && !fresh.checked.some(function (x) { return x.key === c.key; })) fresh.checked.push({ key: c.key, invoice_id: c.invoice_id, kind: 'change', label: c.field + ' to ' + c.to, ok: false, detail: 'Marked done today, but the tracker still says ' + c.now + '.' }); });
      AP.emit('snapshot', { snapshot: fresh });
    });
    return true;
  }
  /* ---------- reminders: derived from the made-up snapshot, by the rules in docs/REMINDERS.md ----------
     &many: 14 people and 300 invoices, some with very long names. &refuse: nothing can be saved */
  var AT = '@example.com', refuse = q.has('refuse'), ticks = { 'CT-6114|917311': false, '6588|917640': false }, mail = {}, opened = {}, probably = {};
  var settings = { sender: '', cc: '', days_between: 2, gr_deadline_day: 23, pending_approval: false, contacts: [], signature: 'Accounts Payable' };
  function who(name, email, manager, always) { var at = function (n) { return n ? n.toLowerCase().normalize('NFD').replace(/[^a-z -]/g, '').replace(/ /g, '.') + AT : ''; }; return { name: name, email: email ? at(name) : '', manager: manager, manager_email: at(manager), cc_manager: !!always }; }
  var directory = [who('Dana Whitlock', 1, 'Rosa Lindgren', 1), who('Elena Voss', 0, 'Rosa Lindgren'), who('Hugo Lang', 1, 'Owen Achterberg'), who('Marcus Hale', 1, 'Rosa Lindgren'), who('Priya Nair', 1, 'Owen Achterberg'), who('Theo Lindqvist', 1, '')];
  mail['Dana Whitlock'] = '2026-12-15T10:12:00'; mail['Marcus Hale'] = '2026-12-21T15:40:00'; mail['Hugo Lang'] = '2026-12-18T09:00:00'; opened['Priya Nair'] = '2026-12-22T09:20:00'; if (q.has('probably')) probably['Priya Nair'] = '2026-12-22T09:24:00';
  var NOTES = { 'CT-6114': 'Hotel is still checking the receipt', '6588': 'Told us the delivery is late, chase after the holidays', 'BC-7340': 'New PR was promised for this week' };
  if (q.has('many')) {
    var MORE = ['Bartholomew Featherstonehaugh-Wrigglesworth', 'Ana Prado', 'Lior Benami', 'Maja Sørensen', 'Noor Haddad', 'Ivo Marek', 'Tamsin Oyelaran'], pend = snap.invoices.filter(function (i) { return !i.shared && /^(no_po|waiting_gr)$/.test(i.stage); });
    for (var c = 0; snap.invoices.length < 480; c++) { var from = pend[c % pend.length]; snap.invoices.push(Object.assign({}, from, { id: 'MORE-' + c, number: from.number + '-' + c, requestor: MORE[c % 7], vendor: c % 9 ? from.vendor : 'International Bridge, Tunnel and Turnpike Maintenance Services of North America' })); }
    MORE.forEach(function (n, k) { directory.push(who(n, k !== 3, k % 3 ? 'Rosa Lindgren' : 'Maximiliana Konstantinopoulos-Vanderbilt')); });
  }
  function reminderList() {
    var by = {}, check = [], left = 0, behind = [];
    function row(i, id, o) { return Object.assign({ id: id, invoice_id: i.id, missing: 'GR', amount: i.amount, currency: i.currency, pos: i.po_numbers.length ? i.po_numbers : (i.prpo.match(/\d{10}/g) || []), partly: /\/$/.test(i.prpo), days: i.received ? Math.round((new Date(snap.run.today) - new Date(i.received)) / 864e5) : null, notes: i.notes || NOTES[i.number] || '', on: !(ticks[id] === false), warning: '', file_id: i.file_id || '' }, o); }
    function add(name, r) { (by[name] = by[name] || []).push(r); }
    snap.invoices.filter(function (i) { return /^(no_po|approval|waiting_gr)$/.test(i.stage); }).forEach(function (i) {
      var s = snap.shared.filter(function (x) { return x.invoice_id === i.id; })[0], sure = snap.changes.filter(function (x) { return x.invoice_id === i.id; })[0];
      if (s) return s.shares.filter(function (p) { return p.to_post > 0; }).forEach(function (p) { add(p.person, row(i, p.key, { amount: p.to_post, pos: p.pos, warning: p.short > 0 ? 'The PO does not have enough room. The email asks for a new PO.' : '' })); });
      if (/^(Yes|Partial|N\/A)/.test(i.gr) || i.prpo === 'N/A') return;
      var kind = /\/$|^(No)?$/.test(i.prpo) ? 'PO' : /PR|-PA/.test(i.prpo) ? 'PA' : 'GR', o = { missing: kind };
      if (kind === 'PA' && !settings.pending_approval) { left++; return; }
      if (sure) { o.warning = sure.sure ? { PO: 'The PO is in SAP.', PA: 'The PO is approved.', GR: 'The GR is in SAP.' }[kind] + ' Update the tracker first.' : 'Today has a suggestion for this invoice. Check it first.'; if (sure.sure) { o.on = ticks[i.id] === true; o.update = true; behind.push(i.id); } }
      if (i.amount < 0 || !i.requestor || /,/.test(i.requestor)) return check.push(row(i, i.id, Object.assign(o, { warning: i.amount < 0 ? 'A credit memo.' : i.requestor ? 'Several people: ' + i.requestor + '.' : 'Nobody to ask: no requestor.' })));
      add(i.requestor, row(i, i.id, o));
    });
    if (snap.invoices.length) { var odd = snap.invoices.filter(function (i) { return i.stage === 'ready'; }).slice(0, 2); if (odd[0]) check.push(row(odd[0], odd[0].id, { missing: 'PO', pos: [], warning: 'Nobody to ask: no requestor.' })); if (odd[1]) check.push(row(odd[1], odd[1].id, { missing: 'GR', warning: 'The tracker\'s GR says Partial. Check it first.' })); }
    return { check: check, left_out: left, to_update: behind, settings: settings, directory: directory, warnings: [], people: Object.keys(by).sort().map(function (n) {
      var d = directory.filter(function (x) { return x.name === n; })[0] || { name: n, email: '', manager: '', manager_email: '', cc_manager: false }, sent = mail[n] || null;
      return { person: d, rows: by[n], last_sent: sent, recent: !!sent && new Date('2026-12-22T12:00') - new Date(sent) < settings.days_between * 864e5, opened: opened[n] || null, probably_sent: probably[n] || null, problem: d.email ? '' : 'No email address.' };
    }) };
  }
  function clone(x) { return JSON.parse(JSON.stringify(x)); }
  function save(name, args, work) { log.push([name].concat(args)); if (refuse) return wait({ error: { code: 'not_saved', message: 'The data folder cannot be written to right now.' } }, 150); var extra = work(); return wait(clone(Object.assign({ reminders: reminderList() }, extra))); }
  function drop(n) { directory = directory.filter(function (x) { return x.name !== n; }); }

  AP.mock = {
    app_info: function () { return wait({ version: '1.0.0', build: '412', built: '2026-12-22', commit: '8c98dcf', frameless: q.has('frameless') || !q.has('framed'), demo: demo, orion: '2.2.1', windows: '11' }); },
    window_action: function (a) { log.push(['window', a]); AP.emit('window', { maximized: a === 'maximize', focused: true, fullscreen: false }); return wait({ ok: true }); },
    setup_status: function () { if (gone) { gone = q.has('still'); return wait({ ready: false, folder: 'C:\\Users\\sample\\Finance\\1391 - Services\\Accounts Payable', problems: ['The AP folder is not there any more. Is OneDrive running?'], tracker: null, exports: null, results: null }); } return wait(ready ? { ready: true, folder: 'C:\\Users\\sample\\Finance\\1391 - Services\\Accounts Payable', problems: [], tracker: '2026 Accounts Payable.xlsx', exports: 'SAP Exports\\12 22 2026', results: state === 'no-run' ? null : 'AP Matching Data\\ap-results.json' } : { ready: false, folder: null, problems: [], tracker: null, exports: null, results: null }); },
    choose_folder: function () { if (q.has('wrong-folder') && !ready) { ready = true; return wait({ ready: false, folder: 'C:\\Users\\sample\\Desktop', problems: ['There is no tracker in this folder.', 'There is no SAP Exports folder in it.'], tracker: null, exports: null, results: null }); } ready = true; return AP.mock.setup_status(); },
    snapshot: function () { return wait({ snapshot: state === 'loading' || state === 'error' || state === 'first-run' ? null : JSON.parse(JSON.stringify(snap)), refreshing: false }); },
    refresh: function () { return wait({ started: run() }, 10); },
    set_mark: function (key, status, note) { log.push(['set_mark', key, status, note]); var m = { status: status, note: note || '', at: '2026-12-22T09:45:00', label: '' }; snap.marks[key] = m; return wait({ mark: m }); },
    clear_mark: function (key) { log.push(['clear_mark', key]); delete snap.marks[key]; return wait({ cleared: true }); },
    line_rules: function () { return wait({ rules: rules.slice() }); },
    assign_line: function (r) { log.push(['assign_line', r]); r = Object.assign({ account: '', invoice: '', since: null }, r, { at: new Date().toISOString() }); rules.push(r); return wait({ rule: r }); },
    remove_line_rule: function (r) { log.push(['remove_line_rule', r]); rules = rules.filter(function (x) { return x.at !== r.at; }); return wait({ removed: true }); },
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
    set_demo: function (on) { log.push(['set_demo', on]); return wait({ demo: on }); },
    reminders: function () { return wait(q.has('no-reminders') ? { error: { code: 'unreadable', message: 'The reminder file could not be read.' } } : { reminders: clone(reminderList()) }); },
    set_ticks: function (ids, on) { return save('set_ticks', [ids, on], function () { ids.forEach(function (id) { ticks[id] = on; }); }); },
    save_person: function (person, old) { return save('save_person', [person, old], function () { drop(old || person.name); directory.push(clone(person)); directory.sort(function (a, b) { return a.name.localeCompare(b.name); }); }); },
    remove_person: function (name) { return save('remove_person', [name], function () { drop(name); }); },
    set_reminder_settings: function (s) { return save('set_reminder_settings', [s], function () { Object.assign(settings, clone(s)); }); },
    reminder_message: function (name, copy) {
      log.push(['reminder_message', name, copy]);
      var p = reminderList().people.filter(function (x) { return x.person.name === name; })[0], list = p.rows.filter(function (r) { return r.on; }), words = list.map(function (r) { return r.invoice_id.split('|')[0] + '\t' + AP.money(r.amount, r.currency) + '\t' + r.missing; });
      return wait({ message: { name: name, to: p.person.email, cc: copy ? p.person.manager_email : '', sender: '', subject: 'Action Required: Invoices Missing PO / GR', html: String(AP.h`<p>Hello ${name.split(' ')[0]},</p><table>${words.map(function (w) { return AP.h`<tr>${w.split('\t').map(function (c) { return AP.h`<td>${c}</td>`; })}</tr>`; })}</table>`), text: words.join('\n'), attachments: [], row_ids: list.map(function (r) { return r.id; }), warnings: [] } });
    },
    open_reminder: function (name, copy) { if (demo) return wait({ error: { code: 'demo', message: 'The demo\'s people are made up, so AP does not open Outlook here.' } }); if (q.get('outlook') === 'closed') return wait({ error: { code: 'outlook', message: 'Outlook could not be opened. Use Copy instead.' } }); return save('open_reminder', [name, copy], function () { opened[name] = '2026-12-22T09:50:00'; return { ok: true, warnings: [] }; }); },
    check_sent: function (background) { log.push(['check_sent', background]); return wait(clone({ found: 0, probably: 0, complete: true, problems: [], reminders: reminderList() })); },
    mark_sent: function (name, sent, copied) { return save('mark_sent', copied ? [name, sent, true] : [name, sent], function () { if (sent) { mail[name] = '2026-12-22T09:52:00'; delete opened[name]; } else if (!probably[name]) delete mail[name]; delete probably[name]; }); },
    import_reminders: function () { return save('import_reminders', [], function () { if (!directory.some(function (d) { return d.name === 'Ines Okoro'; })) directory.push(who('Ines Okoro', 1, 'Rosa Lindgren')); return { people: 1, filled: 2, sent: 42, settings: 0, warnings: ['Elena Voss: an email address is not valid.'] }; }); }
  };
})();
