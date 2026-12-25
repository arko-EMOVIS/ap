/* AP.store: the snapshot, the marks laid over it, and quick ways to look things up.
   Emits 'data' (a new snapshot, or marks changed) and 'state' (first run, loading, refreshing, failed). */
(function () {
  var AP = window.AP;
  var S = AP.store = {
    info: {}, setup: null, snap: null, marks: {}, inv: {}, po: {}, pr: {}, change: {},
    phase: 'starting',          /* starting, first-run, loading, ready, failed (no data at all), lost (no Python) */
    refreshing: false, step: null, error: '', acked: {}, mine: {}, rec: {}, began: 0
  };
  S.OPEN = ['no_po', 'approval', 'waiting_gr', 'ready', 'to_pay'];
  /* where it is now, also when the tracker does not have its date yet */
  S.stage = function (i) { return S.snap.paid[i.id] ? 'paid' : S.snap.recorded[i.id] && i.record ? 'to_pay' : i.stage; };
  S.STAGE = { no_po: 'No PO', approval: 'In Approval', waiting_gr: 'Waiting for GR', ready: 'Ready to Record', to_pay: 'To Be Paid', paid: 'Paid', na: 'Not Tracked' };

  function index(list, by) { var o = {}; list.forEach(function (x) { o[x[by]] = x; }); return o; }
  function take(snap) {
    S.snap = snap; S.marks = Object.assign({}, snap.marks); S.acked = {};
    /* a mark made while this result was on its way is not in it yet: what the person just did stays on screen.
       One saved before the refresh began is in it, with the check of whether the tracker really changed */
    Object.keys(S.mine).forEach(function (k) {
      var x = S.mine[k];
      if (x.saved && (x.saved < S.began || Date.now() - x.saved > 10000)) { delete S.mine[k]; return; }
      if (x.mark) { S.marks[k] = x.mark; S.acked[k] = true; } else delete S.marks[k];
    });
    /* the same for what was just recorded in SAP */
    Object.keys(S.rec).forEach(function (id) {
      var x = S.rec[id];
      var known = x.entry.act && Object.keys(snap.recorded).some(function (k) { return snap.recorded[k].act === x.entry.act; });
      if (known || x.saved && (x.saved < S.began || Date.now() - x.saved > 10000)) delete S.rec[id]; else if (!snap.recorded[id]) snap.recorded[id] = x.entry;
    });
    S.inv = index(snap.invoices, 'id'); S.po = index(snap.pos, 'number'); S.pr = index(snap.prs, 'number'); S.change = index(snap.changes, 'key');
    /* SAP writes vendor names in capitals; the tracker's spelling is the one people read */
    var name = {}; snap.invoices.forEach(function (i) { if (i.vendor_id) name[i.vendor_id] = i.vendor; });
    snap.pos.forEach(function (p) { if (name[p.vendor_id]) p.vendor = name[p.vendor_id]; });
    snap.shared.forEach(function (s) { s.period = AP.period(s.period); });
    S.today = snap.run.today; S.phase = 'ready'; S.error = '';
  }

  /* ---------- loading and refreshing ---------- */
  S.start = function () {
    return AP.api.app_info().then(function (i) {
      if (AP.isError(i) && i.error.code === 'no_bridge') { S.phase = 'lost'; AP.emit('state'); return null; }
      if (!AP.isError(i)) S.info = i;
      return AP.api.setup_status();
    }).then(function (s) {
      if (!s) return;
      S.setup = AP.isError(s) ? { ready: false, folder: null, problems: [s.error.message] } : s;
      if (!S.setup.ready) { S.phase = 'first-run'; AP.emit('state'); return; }
      return S.load();
    });
  };
  S.load = function () {
    return AP.api.snapshot().then(function (r) {
      if (r.snapshot) { take(r.snapshot); AP.emit('data'); } else S.phase = 'loading';
      S.readActs(); S.refreshing = !!r.refreshing; AP.emit('state');
      if (!S.refreshing) return S.refresh(true);
    });
  };
  S.refresh = function (quiet) {
    if (S.refreshing) return Promise.resolve();
    S.refreshing = true; S.quiet = !!quiet; S.step = null; S.error = '';
    if (!S.snap) S.phase = 'loading';
    AP.emit('state');
    return AP.api.refresh().then(function (r) { if (AP.isError(r)) AP.emit('refresh_failed', { message: r.error.message }); });
  };
  /* a mark was taken back: match again with it, right after the refresh that is running now if there is one */
  S.recheck = function () { if (S.refreshing) S.again = true; else S.refresh(true); };
  AP.on('progress', function (p) { if (p.step === 1) S.began = Date.now(); S.refreshing = true; S.step = p; AP.emit('state'); });
  AP.on('snapshot', function (p) {
    var quiet = S.quiet !== false;
    S.refreshing = false; S.quiet = true; S.step = null;
    take(p.snapshot); AP.emit('data'); AP.emit('state'); S.readActs();
    if (!quiet) AP.emit('fresh');
    if (S.again) { S.again = false; S.refresh(true); }
  });
  /* the PDFs are read for GST and QST after a refresh, in the background */
  S.taxes = null;
  AP.on('taxes', function (p) { S.taxes = p.done ? null : p; if (p.done && p.changed) S.reload(); else AP.bar.draw(); });
  AP.on('refresh_failed', function (p) {
    S.refreshing = false; S.again = false; S.step = null; S.error = p.message;
    if (!S.snap) S.phase = 'failed';
    AP.emit('state');
  });

  /* ---------- marks ---------- */
  S.mark = function (key, status, note) {
    var before = S.marks[key];
    S.marks[key] = { status: status, note: note || '', at: S.today + 'T' + new Date().toTimeString().slice(0, 8), label: '' };
    S.acked[key] = true;
    var mine = S.mine[key] = { mark: S.marks[key], saved: 0 };
    AP.emit('data');
    return AP.api.set_mark(key, status, note || '').then(function (r) {
      if (AP.isError(r)) { if (S.mine[key] === mine) { delete S.mine[key]; if (before) S.marks[key] = before; else delete S.marks[key]; delete S.acked[key]; } AP.emit('data'); AP.say(r.error.message); return false; }
      mine.saved = Date.now();
      if (r.mark && S.mine[key] === mine) S.marks[key] = mine.mark = r.mark;
      return r.act || true;
    });
  };
  /* AP enters the new value in the open tracker and marks the change done. The mark shows only when take() is called, so the
     item can leave the list first. The promise gives the answer, or the error */
  S.updateCell = function (key) {
    function came(r) {
      if (!AP.isError(r)) r.take = function () {
        S.marks[key] = r.mark; S.acked[key] = true; S.mine[key] = { mark: r.mark, saved: Date.now() }; AP.emit('data'); return r.act;
      };
      return r;
    }
    return AP.api.update_cell(key).then(came);
  };
  /* Excel can hang, on a question of its own perhaps: the page, and Undo, do not wait for ever. When the answer comes after
     all, AP says so */
  var EXCEL = 25000;
  function inTime(p) {
    return new Promise(function (done, fail) {
      var late = false, t = setTimeout(function () { late = true; done({ error: { code: 'not_confirmed', message: 'Excel does not answer. Check the cell in the tracker.' } }); }, EXCEL);
      p.then(function (r) {
        clearTimeout(t); if (!late) return done(r);
        S.readActs(); S.reload();
        if (!AP.isError(r) && !r.already) AP.say('Excel answered: updated ' + r.cell, 'Undo', function () { S.undo(r.act); });
      }, function (e) { clearTimeout(t); fail(e); });
    });
  }
  /* the mark an act made, also when it came with an updated cell */
  S.markOf = function (a) { var u = a.undo || {}; return u.do === 'mark' ? u.key : u.do === 'cell' && u.mark ? u.mark.key : ''; };
  /* put an item back that was marked before, however long ago */
  S.unmark = function (key) {
    var now = S.marks[key];
    delete S.marks[key]; delete S.acked[key];
    var mine = S.mine[key] = { mark: null, saved: 0 };
    AP.emit('data');
    return AP.api.clear_mark(key).then(function (r) {
      if (AP.isError(r)) { if (S.mine[key] === mine) { delete S.mine[key]; if (now) S.marks[key] = now; } AP.emit('data'); AP.say(r.error.message); return false; }
      mine.saved = Date.now();
      return true;
    });
  };
  /* a person recorded it in SAP. AP only remembers that; the promise gives the act for Undo, or false */
  S.setRecorded = function (id) {
    var entry = { at: S.today + 'T' + new Date().toTimeString().slice(0, 8), act: '', sap: '' }, mine = S.rec[id] = { entry: entry, saved: 0 };
    S.snap.recorded[id] = entry; AP.emit('data');
    return AP.api.set_recorded(id).then(function (r) {
      if (AP.isError(r)) { if (S.rec[id] === mine) { delete S.rec[id]; delete S.snap.recorded[id]; } AP.emit('data'); AP.say(r.error.message); return false; }
      mine.saved = Date.now(); entry.act = r.act;
      return r.act;
    });
  };
  /* not recorded after all, also when a number is on its PDF */
  S.notRecorded = function (id) {
    delete S.rec[id];
    return AP.api.set_recorded(id, false).then(function (r) {
      if (AP.isError(r)) { AP.say(r.error.message); return ''; }
      return S.reload().then(function () { return r.act; });
    });
  };
  /* ---------- the way back to something that was done, from the thing itself ---------- */
  var FILED = ['stamp', 'move', 'rename'];
  /* the invoice an act is about, while it is still there */
  S.actInvoice = function (a) {
    var u = a.undo || {}, best = '';
    if (!S.snap || !a.undo) return '';
    if (u.do === 'recorded') return S.inv[u.key] ? u.key : '';
    if (u.do === 'cell') return S.inv[u.invoice] ? u.invoice : '';
    if (FILED.indexOf(u.do) >= 0) return (u.files || []).length === 1 && S.inv[u.files[0].invoice] ? u.files[0].invoice : '';
    if (u.do === 'mark') Object.keys(S.inv).forEach(function (id) { if (String(u.key).indexOf(id + '|') === 0 && id.length > best.length) best = id; });
    return best;
  };
  /* what still stands of what the person did with an invoice, newest first. Of two acts on one thing, only the newer counts */
  S.did = function (id) {
    var seen = {};
    return S.acts.filter(function (a) {
      if (a.undone || !a.undo || S.actInvoice(a) !== id || a.undo.not) return false;
      if (a.kind === 'recorded' && !S.snap.recorded[id]) return false;
      var k = FILED.indexOf(a.undo.do) >= 0 ? a.id : S.markOf(a) || a.undo.do + a.undo.key; if (seen[k]) return false;
      return seen[k] = true;
    });
  };
  S.BACK = { done: 'Reopen', wrong: 'Reopen', recorded: 'Mark as Not Recorded', stamp: 'Remove Stamp', move: 'Move Back', rename: 'Restore Name', assign: 'Unassign', cell: 'Restore' };
  S.takeBack = function (a) {
    var id = a.undo && a.undo.key, r = a.kind === 'recorded' && S.snap.recorded[id];
    if (!r || !r.sap) return S.undo(a.id);
    return S.notRecorded(id).then(function (act) {
      if (act) AP.say('Not recorded. Its SAP number is still on the PDF.', 'Undo', function () { S.undo(act); });
      return act;
    });
  };
  /* what Python knows now, without reading the files again */
  var asked = 0;          /* two at once can come back in the wrong order: the older answer is dropped */
  S.reload = function () { var mine = ++asked; return AP.api.snapshot().then(function (r) { if (mine === asked && r && r.snapshot) { take(r.snapshot); AP.emit('data'); } }); };
  /* ---------- what was done, and taking it back (src/ap/activity.py) ---------- */
  S.acts = [];
  S.readActs = function () { return AP.api.activity().then(function (r) { if (!AP.isError(r)) { S.acts = r.acts; AP.emit('acts'); } }); };
  /* what one press did, while more than one of it still stands */
  S.batchOf = function (a) { var b = a && a.batch ? S.acts.filter(function (x) { return x.batch === a.batch && x.undo && !x.undone; }) : []; return b.length > 1 ? b : []; };
  S.saysAll = function (acts) {
    var v = acts.map(function (a) { return a.text.indexOf('Stamped and filed') === 0 ? 'Filed' : a.text.split(' ')[0]; });
    return (v.every(function (x) { return x === v[0]; }) ? v[0] : 'Filed') + ' ' + acts.length + ' invoices';
  };
  S.lastAct = function () { return S.acts.filter(function (a) { return a.undo && !a.undone; })[0] || null; };
  /* what is being saved now, so Undo never takes back the one before it */
  var saving = Promise.resolve();
  S.saving = 0;
  function queue(p) {
    function over() { S.saving -= 1; }
    S.saving += 1; p.then(over, over);
    saving = Promise.all([saving, p]).then(function () {}, function () {}); return p;
  }
  /* Python runs calls side by side: marks are numbered, so it saves them in the order they were made. They all go to
     Python at once, so closing AP loses none */
  var page = String(Date.now()) + Math.random(), turn = 0;
  S.queue = queue;
  ['set_mark', 'clear_mark', 'assign_line', 'remove_line_rule', 'export_excel', 'open_reminders', 'set_recorded', 'assign_reminder', 'update_cell', 'update_date'].forEach(function (m) {
    var call = AP.api[m];
    AP.api[m] = function () {
      var a = Array.prototype.slice.call(arguments);
      if (m === 'set_mark') a = [a[0], a[1], a[2] || '', [page, turn++]]; else if (m === 'clear_mark') a = [a[0], [page, turn++]];
      var p = call.apply(null, a); if (m.indexOf('update_') === 0) p = inTime(p);
      return queue(p.then(function (r) { S.readActs(); return r; }));
    };
  });
  /* Undo one act. With none named: the last thing done, all of it when one press did several. What it changed comes back
     from Python */
  function undone(acts, text) {
    acts.forEach(function (act) {
      var undo = act.undo || {};
      var key = S.markOf(act); if (key) { delete S.mine[key]; delete S.acked[key]; }
      if (undo.do === 'recorded') delete S.rec[undo.key];
    });
    AP.say(text);
    acts.forEach(function (act) { AP.emit('undone', act); });
    return Promise.all([S.readActs(), S.reload()]).then(function () {
      if (acts.some(function (act) { var d = (act.undo || {}).do; return d !== 'recorded' && d !== 'cell' && (d !== 'mark' || act.kind === 'wrong'); })) S.recheck();
      return true;
    });
  }
  function together(batch) {
    return AP.api.undo_batch(batch).then(function (r) {
      if (AP.isError(r)) { AP.say(r.error.message); return false; }
      if (!r.acts.length) { AP.say(r.failed[0] || 'Undone already'); return false; }
      return undone(r.acts, (r.acts.length > 1 ? 'Undone: ' + S.saysAll(r.acts) : 'Undone: ' + r.acts[0].text) + (r.failed.length ? '. Not undone: ' + r.failed.join(' ') : ''));
    });
  }
  S.undo = function (id) {
    AP.unsay();
    return queue(saving.then(S.readActs).then(function () {
      var act = id ? { id: id } : S.lastAct();
      if (!act) return false;
      if (!id && S.batchOf(act).length) return together(act.batch);
      return AP.api.undo_act(act.id).then(function (r) {
        if (AP.isError(r)) { AP.say(r.error.message); return false; }
        return undone([r.act], 'Undone: ' + r.act.text);
      });
    }));
  };
  S.undoBatch = function (batch) { AP.unsay(); return queue(saving.then(function () { return together(batch); })); };
  S.isTax = function (field) { return field === 'GST' || field === 'QST'; };
  S.field = function (key) { var p = key.split('|'); return p[p.length - 2]; };
  /* the new value a change's key names, as a person writes it: the key itself is in capitals and without spaces */
  S.said = function (key) {
    if (S.change[key]) return S.change[key].to;
    var v = key.split('|').pop();
    if (S.isTax(S.field(key))) return v.split('(')[0].replace('CHECK', '');
    if (S.field(key) === 'GR') return v.replace(/^YES|^NO$|^PARTIAL/, function (w) { return w[0] + w.slice(1).toLowerCase(); }).replace(/\(GRON/, ' (GR on ');
    return v.replace(/PR(?=\d)/g, 'PR ');
  };

  /* ---------- lists the screens and the badges share ---------- */
  function settled(key) { var m = S.marks[key]; return m && (m.status === 'done' || m.status === 'wrong'); }
  /* marked done, but the tracker (or the folder) does not show it: until it is marked again */
  S.late = function (kind) { return S.snap.checked.filter(function (c) { return !c.ok && c.kind === kind && S.marks[c.key] && !S.acked[c.key]; }); };
  S.pending = function () { return S.snap.changes.filter(function (c) { return !settled(c.key); }); };
  /* recorded invoices without their GST or QST in the tracker (src/ap/tax_review.py) */
  S.untaxed = function (id) { return S.snap.tax.recorded.filter(function (m) { return !settled(m.key) && (!id || m.invoice_id === id); }); };
  /* a vendor that charges neither: every item of it leaves, in Python, so the answer comes from there */
  S.noTax = function (key, vendor) {
    return S.mark(key, 'wrong').then(function (act) { if (!act) return; AP.say('No GST or QST: ' + vendor, 'Undo', function () { S.undo(act); }); return S.reload(); });
  };
  S.doneToday = function (fields) {
    /* one the tracker does not show yet is back on the list: it counts as left, not as done */
    var back = S.late('change').map(function (c) { return c.key; });
    return Object.keys(S.marks).filter(function (k) { if (back.indexOf(k) >= 0) return false; var m = S.marks[k]; return m.status === 'done' && AP.local(m.at).slice(0, 10) === S.today && fields.indexOf(S.field(k)) >= 0; }).length;
  };
  S.files = function () { return S.snap.files.filter(function (f) { return !settled(f.key); }); };
  /* the same invoice in the tracker more than once: a risk of paying it twice. Until a person says it is not */
  S.twins = function (id) { return (S.snap.duplicates || []).filter(function (d) { return !settled(d.key) && (!id || d.invoice_ids.indexOf(id) >= 0); }); };
  S.owing = function (s) { return s.shares.filter(function (p) { return p.to_post > 0; }); };
  S.amount = function (i) { return AP.money(i.amount, i.currency); };
  /* how much a PO is missing: for the invoices waiting on it, or for the GRs its people still have to post */
  S.short = function (p) {
    if (p.left_after < 0) return -p.left_after;
    if (p.lane !== 'short') return 0;
    return S.snap.shared.reduce(function (most, s) { return s.shares.reduce(function (m, x) { return x.to_post > 0 && x.pos.indexOf(p.number) >= 0 ? Math.max(m, x.short) : m; }, most); }, 0);
  };
  /* is the PO short for this one invoice? Its own check says so, or the engine's answer for its place in the line:
     what a later invoice still needs is not this one's problem */
  S.shortFor = function (p, i, c) {
    var room = ((c && c.checks) || []).filter(function (x) { return /^Room on the POs?$/.test(x.label); })[0], s = S.snap.shared.filter(function (x) { return x.invoice_id === i.id; })[0];
    if (room) return room.result !== 'ok';
    if (s) return s.shares.some(function (x) { return x.to_post > 0 && x.short > 0 && x.pos.indexOf(p.number) >= 0; });
    return p.queue.some(function (q) { return q.invoice_id === i.id && !q.fits; });
  };
  S.people = function (s) { return S.owing(s).map(function (p) { return p.person; }).filter(function (n, k, a) { return a.indexOf(n) === k; }); };
  /* POs and PRs in one list, in the order they need a person */
  S.LANES = [
    ['short', 'PO Short'], ['closed_wbs', 'Closed Project'], ['convert', 'PRs to Convert'], ['low', 'Running Low'], ['approval', 'In Approval'], ['ok', 'Nothing to Do']
  ];
  S.orders = function () {
    return S.snap.pos.map(function (p) { return { no: p.number, lane: p.lane, o: p }; }).concat(S.snap.prs.filter(function (p) { return !p.po; }).map(function (p) {
      return { no: p.number, pr: true, lane: p.to_convert ? 'convert' : p.approved ? 'ok' : 'approval', o: p };
    }));
  };
})();
