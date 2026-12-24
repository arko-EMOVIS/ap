/* SAP Numbers: paste the lines from SAP, look at what each PDF gets and where it goes, then stamp and move the ticked
   ones (src/ap/sap_numbers.py, src/ap/stamping.py). A line AP is not sure about starts without a tick. */
(function () {
  var AP = window.AP, h = AP.h, S = AP.store, P = AP.proof, $ = AP.$, box = $('sap-lines'), rows = $('sap-rows'), side = P.side($('sap-side'));
  var plan = null, ticks = {}, current = '', turn = 0, timer = 0, looking = false, running = false, problem = '', result = null;

  function can(r) { return r.state === 'ready' || r.state === 'check'; }
  function on(r) { return can(r) && (r.id in ticks ? ticks[r.id] : r.state === 'ready'); }
  function ticked() { return plan ? plan.rows.filter(on) : []; }

  function look() {
    clearTimeout(timer);
    var text = box.value, mine = ++turn;
    $('sap-clear').hidden = !text;
    if (!text.trim()) { plan = null; looking = false; problem = ''; return render(); }
    looking = true; problem = ''; render();
    return AP.api.stamp_look(text).then(function (r) {
      if (mine !== turn) return;                       /* the lines changed meanwhile */
      looking = false;
      if (AP.isError(r)) { problem = r.error.message; plan = null; } else plan = r;
      render();
    });
  }

  function place(r) {
    if (r.state === 'blocked') return 'Stays until you decide';
    if (r.state === 'done') return r.goes;
    return r.moves ? r.goes : 'Stays in ' + r.goes;
  }
  function row(r) {
    var name = r.vendor + ' ' + r.invoice, warn = r.state === 'blocked' || r.state === 'check';
    return h`<tr data-row="${r.id}" data-state="${r.state}" aria-selected="${r.id === current}">
      <td>${can(r) ? h`<label class="s4-checkbox"><input type="checkbox" data-tick="${r.id}" aria-label="${name}"><span class="s4-checkbox-box"></span></label>` : r.state === 'done' ? h`<span class="am-sap-done" data-tooltip="Done already">${AP.icon('check')}</span>` : ''}</td>
      <td class="am-sap-no">${r.given.map(function (n) { return h`<span>${n}</span>`; })}</td>
      <td>${r.file_id ? h`<button class="am-link" type="button" data-show="${r.id}">${r.vendor}</button>` : r.vendor}<small>${r.invoice}</small></td>
      <td class="s4-num">${r.amount == null ? '' : AP.money(r.amount, r.currency || 'USD')}</td>
      <td><span class="${r.state === 'blocked' ? 'am-muted' : ''}">${place(r)}</span>${r.why.map(function (w, n) { return h`<small class="${warn && !n ? 'am-sap-warn' : ''}">${w}</small>`; })}</td></tr>`;
  }
  function render() {
    var none = !plan || !plan.rows.length && !plan.unread.length;
    AP.draw($('sap-result'), result ? h`<section class="s4-pane am-sap-result" aria-label="What was done">
      ${result.rows.length ? h`<div class="am-line"><p class="am-grow">Now enter ${result.rows.length === 1 ? 'it' : 'them'} in the tracker. AP never does.</p>${AP.recordView.toEnter() ? h`<button class="s4-button" data-variant="tonal" data-color="neutral" type="button" id="sap-enter">Show ${result.rows.length === 1 ? 'It' : 'Them'}</button>` : h`<button class="s4-button" data-variant="tonal" data-color="neutral" type="button" data-cmd-run="tracker">Open Tracker</button>`}</div>` : ''}
      ${result.failed.map(function (t) { return h`<p class="am-sap-warn">Not done: ${t}</p>`; })}</section>` : h``);
    AP.draw(rows, problem ? AP.empty('warning', 'AP Could Not Look', problem, h`<button class="s4-button" data-variant="tonal" data-color="neutral" type="button" id="sap-again">Try Again</button>`)
      : none ? (looking ? h`<p class="am-muted" role="status">Looking at the PDFs…</p>` : box.value.trim() ? AP.empty('search', 'Nothing to Stamp', 'AP found no SAP numbers in these lines.') : h``)
      : h`<section class="s4-pane" aria-label="The PDFs"><div class="s4-table-wrap am-table am-sap-table"><table class="s4-table"><colgroup><col data-c="tick"><col data-c="no"><col data-c="who"><col data-c="amount"><col data-c="to"></colgroup>
        <thead><tr><th><span class="s4-visually-hidden">Stamp</span></th><th>SAP Number</th><th>Invoice</th><th class="s4-num">Amount</th><th>Moves To</th></tr></thead><tbody>${plan.rows.map(row)}</tbody></table></div>
        ${plan.unread.length ? h`<div class="am-sap-unread"><p class="am-sap-warn">AP could not read ${AP.n(plan.unread.length, 'line')}:</p>${plan.unread.map(function (t) { return h`<p class="am-muted">${t}</p>`; })}</div>` : ''}</section>`);
    rows.toggleAttribute('data-busy', looking);
    if (plan) plan.rows.forEach(function (r) { var t = rows.querySelector('[data-tick="' + r.id + '"]'); if (t) t.checked = on(r); });
    show(); AP.bar.draw();
  }
  function show() {
    var all = plan ? plan.rows : [], r = all.filter(function (x) { return x.id === current; })[0] || all.filter(function (x) { return x.file_id; })[0];
    current = r ? r.id : '';
    rows.querySelectorAll('[data-row]').forEach(function (tr) { tr.setAttribute('aria-selected', String(tr.dataset.row === current)); });
    side(h``, r ? r.file_id : '', '', r ? r.why[0] : 'The PDF shows here with its stamp, before anything is done.');
    var title = $('sap-side').querySelector('.s4-empty-title'); if (title && !r) title.textContent = 'No PDF Yet';
  }

  function run() {
    var go = ticked(); if (!go.length || running || looking) return;
    running = true; AP.bar.draw(); box.readOnly = true;
    S.queue(AP.api.stamp(box.value, go.map(function (r) { return r.id; }))).then(function (r) {
      running = false; box.readOnly = false;
      if (AP.isError(r)) { AP.say(r.error.message); return look(); }
      result = r.rows.length || r.failed.length ? r : null;
      if (r.act) AP.say(words(r.rows.length, r.moved, true), 'Undo', function () { S.undo(r.act.id); });
      S.readActs();
      return S.reload().then(look);        /* they wait for the tracker now */
    });
  }
  function words(n, moved, past) { return (moved ? (past ? 'Stamped and Moved ' : 'Stamp and Move ') : past ? 'Stamped ' : 'Stamp ').replace(/M(?=oved )/, past ? 'm' : 'M') + AP.n(n, 'PDF'); }

  box.addEventListener('input', function () { result = null; clearTimeout(timer); timer = setTimeout(look, 350); });
  $('sap-clear').addEventListener('click', function () { box.value = ''; result = null; look(); });
  rows.addEventListener('change', function (e) { var id = e.target.dataset.tick; if (id) { ticks[id] = e.target.checked; current = id; show(); AP.bar.draw(); } });
  rows.addEventListener('click', function (e) {
    if (e.target.closest('#sap-again')) return void look();
    var tr = e.target.closest('[data-row]'); if (!tr || e.target.closest('.s4-checkbox')) return;
    current = tr.dataset.row; show();
    var r = plan.rows.filter(function (x) { return x.id === current; })[0], pane = $('sap-side').querySelector('.am-side-pdf');
    if (r.file_id && !pane.getClientRects().length) AP.open('pdf', r.file_id);     /* a narrow window has no room beside */
  });
  document.addEventListener('click', function (e) { if (e.target.closest('#sap-run')) run(); else if (e.target.closest('#sap-enter')) AP.recordView.enter(); });
  /* the person said they want to paste: the cursor goes in the box, once the screen has come in and put it elsewhere */
  AP.sapView = { paste: function () {
    var n = 0, t = setInterval(function () { if (AP.view() === 'sap') box.focus({ preventScroll: true }); if (++n > 8) clearInterval(t); }, 60);
    AP.go('sap');
  } };
  AP.on('data', function () { if (box.value.trim() && !running) look(); });
  AP.on('undone', function (act) { if (act.kind === 'stamp') { result = null; } });
  AP.bar('sap', function () {
    var go = ticked(), n = go.length, move = go.some(function (r) { return r.moves; });
    return { note: running ? 'Stamping' : looking ? 'Looking at the PDFs' : 'Stamp the PDFs and move them',
      actions: h`<button class="s4-button" type="button" id="sap-run" ${n && !running && !looking ? '' : 'disabled'}>${AP.icon('check')}${n ? words(n, move) : 'Stamp and Move'}</button>` };
  });
  render();
})();
