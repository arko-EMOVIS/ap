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
  /* what Python knows now, without reading the files again */
  S.reload = function () { return AP.api.snapshot().then(function (r) { if (r && r.snapshot) { take(r.snapshot); AP.emit('data'); } }); };
  /* ---------- what was done, and taking it back (src/ap/activity.py) ---------- */
  S.acts = [];
  S.readActs = function () { return AP.api.activity().then(function (r) { if (!AP.isError(r)) { S.acts = r.acts; AP.emit('acts'); } }); };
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
  ['set_mark', 'clear_mark', 'assign_line', 'remove_line_rule', 'export_excel', 'open_reminders', 'set_recorded'].forEach(function (m) {
    var call = AP.api[m];
    AP.api[m] = function () {
      var a = Array.prototype.slice.call(arguments);
      if (m === 'set_mark') a = [a[0], a[1], a[2] || '', [page, turn++]]; else if (m === 'clear_mark') a = [a[0], [page, turn++]];
      return queue(call.apply(null, a).then(function (r) { S.readActs(); return r; }));
    };
  });
  /* Undo one act, the last one when none is named. What it changed comes back from Python */
  S.undo = function (id) {
    AP.unsay();
    return queue(saving.then(S.readActs).then(function () {
      var act = id ? { id: id } : S.lastAct();
      return act ? AP.api.undo_act(act.id) : null;
    }).then(function (r) {
      if (!r) return false;
      if (AP.isError(r)) { AP.say(r.error.message); return false; }
      var undo = r.act.undo || {};
      if (undo.do === 'mark') { delete S.mine[undo.key]; delete S.acked[undo.key]; }
      if (undo.do === 'recorded') delete S.rec[undo.key];
      AP.say('Undone: ' + r.act.text);
      AP.emit('undone', r.act);
      return Promise.all([S.readActs(), S.reload()]).then(function () {
        if (undo.do !== 'recorded' && (undo.do !== 'mark' || r.act.kind === 'wrong')) S.recheck();
        return true;
      });
    }));
  };
  S.field = function (key) { var p = key.split('|'); return p[p.length - 2]; };
  /* the new value a change's key names, as a person writes it: the key itself is in capitals and without spaces */
  S.said = function (key) {
    if (S.change[key]) return S.change[key].to;
    var v = key.split('|').pop();
    if (S.field(key) === 'GR') return v.replace(/^YES|^NO$|^PARTIAL/, function (w) { return w[0] + w.slice(1).toLowerCase(); }).replace(/\(GRON/, ' (GR on ');
    return v.replace(/PR(?=\d)/g, 'PR ');
  };

  /* ---------- lists the screens and the badges share ---------- */
  function settled(key) { var m = S.marks[key]; return m && (m.status === 'done' || m.status === 'wrong'); }
  /* marked done, but the tracker (or the folder) does not show it: until it is marked again */
  S.late = function (kind) { return S.snap.checked.filter(function (c) { return !c.ok && c.kind === kind && S.marks[c.key] && !S.acked[c.key]; }); };
  S.pending = function () { return S.snap.changes.filter(function (c) { return !settled(c.key); }); };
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
