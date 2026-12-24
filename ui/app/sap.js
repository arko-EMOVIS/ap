/* SAP Numbers: paste the lines from SAP, look at what each PDF gets and where it goes, then stamp and move the ticked
   ones (src/ap/sap_numbers.py, src/ap/stamping.py). A line AP is not sure about starts without a tick. */
(function () {
  var AP = window.AP, h = AP.h, S = AP.store, P = AP.proof, $ = AP.$, box = $('sap-lines'), rows = $('sap-rows'), side = P.side($('sap-side'));
  var plan = null, ticks = {}, current = '', turn = 0, timer = 0, looking = false, running = false, problem = '', result = null;
  var places = {}, picking = null, pickWhite = false, later = false;       /* where a person wants a new stamp, by the row's key */

  function can(r) { return r.state === 'ready' || r.state === 'check'; }
  function on(r) { return can(r) && (r.id in ticks ? ticks[r.id] : r.state === 'ready'); }
  function rowOf(id) { return plan && plan.rows.filter(function (r) { return r.id === id; })[0]; }
  function same(r) { return [r.state].concat(r.given, r.lines, r.why, r.goes).join('\n'); }
  function ticked() { return plan ? plan.rows.filter(on) : []; }

  function look() {
    clearTimeout(timer);
    var text = box.value, mine = ++turn, open = rowOf(current), was = {}; stopPicking();
    if (plan) plan.rows.forEach(function (r) { if (r.key && can(r) && r.id in ticks) was[r.key + same(r)] = ticks[r.id]; });
    $('sap-clear').hidden = !text;
    if (!text.trim()) { plan = null; looking = false; problem = ''; return render(); }
    looking = true; problem = ''; render();
    return AP.api.stamp_look(text, places).then(function (r) {
      if (mine !== turn) return;                       /* the lines changed meanwhile */
      looking = false;
      if (AP.isError(r)) { problem = r.error.message; plan = null; }
      else {
        plan = r;
        /* another spot makes another row: the selection stays with the PDF, and the tick too when AP says the same about it */
        r.rows.forEach(function (x) { if (!x.key) return; var t = was[x.key + same(x)]; if (t != null) ticks[x.id] = t; if (open && open.key === x.key) current = x.id; });
      }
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
      <td><span class="${r.state === 'blocked' ? 'am-muted' : ''}">${place(r)}</span>${r.why.map(function (w, n) { return h`<small class="${warn && !n ? 'am-sap-warn' : ''}">${w}</small>`; })}${r.can_place && r.state === 'blocked' ? h`<button class="s4-button am-sap-spot" data-variant="tonal" data-color="neutral" data-size="xs" type="button" data-spot="${r.id}">Pick a Spot</button>` : ''}</td></tr>`;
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
    if (picking && (!r || picking.id !== r.id)) stopPicking();
    if (picking) return drawSpot(r);
    side(spot(r), r ? r.file_id : '', '', r ? r.why[0] : 'The PDF shows here with its stamp, before anything is done.');
    var title = $('sap-side').querySelector('.s4-empty-title'); if (title && !r) title.textContent = 'No PDF Yet';
  }

  /* the stamp's spot: AP's own unless the person picks one, in black or in white for a dark page */
  function colors(white) {
    return h`<div class="s4-button-group" data-connected data-select="single" data-fit="content" id="sap-color" aria-label="Stamp color">
      <button class="s4-button" type="button" value="black" aria-pressed="${!white}">Black</button><button class="s4-button" type="button" value="white" aria-pressed="${white}">White</button></div>`;
  }
  function spot(r) {
    if (!r || !r.can_place) return h``;
    return h`<div class="am-line am-sap-place"><button class="s4-button" data-variant="tonal" data-color="neutral" type="button" data-spot="${r.id}">${r.placed ? 'Pick Another Spot' : 'Pick a Spot'}</button>
      ${r.placed ? h`<button class="s4-button" data-variant="text" data-color="neutral" type="button" id="sap-auto">Use AP’s Spot</button><span class="am-grow"></span>${colors(r.white)}` : ''}</div>`;
  }
  function drawSpot(r) {
    var top = $('sap-side').querySelector('.am-side-top');
    AP.draw(top, h`<div class="am-line am-sap-place"><p class="am-grow">Click where the stamp goes.</p>${colors(pickWhite)}<button class="s4-button" data-variant="text" data-color="neutral" type="button" id="sap-spot-stop">Cancel</button></div>`);
  }
  function stopPicking() { if (picking) { var p = picking; picking = null; p.tool.end(); } }
  function stopped() { stopPicking(); if (later) { later = false; look(); } else show(); }
  function pick(id) {
    var r = rowOf(id); if (!r || !r.can_place || running || looking) return;
    stopPicking(); current = id; show();
    var view = side.viewer(); if (!view) return AP.say('Make the window wider to pick a spot.');
    var had = places[r.key]; pickWhite = !!(had && had.white);
    picking = { id: id };
    picking.tool = view.pick({ fileId: r.file_id + '-plain', lines: r.lines, size: r.size, white: pickWhite, at: had ? [had.x, had.y] : null,
      done: function (x, y) { picking = null; places[r.key] = { x: x, y: y, white: pickWhite }; if (r.state === 'blocked') delete ticks[r.id]; look(); },
      stop: stopped });
    drawSpot(r);
  }

  function run() {
    var go = ticked(); if (!go.length || running || looking) return;
    stopPicking(); running = true; show(); AP.bar.draw(); box.readOnly = true;
    S.queue(AP.api.stamp(box.value, go.map(function (r) { return r.id; }), places)).then(function (r) {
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
    var to = e.target.closest('[data-spot]'); if (to) return pick(to.dataset.spot);
    var tr = e.target.closest('[data-row]'); if (!tr || e.target.closest('.s4-checkbox')) return;
    current = tr.dataset.row; show();
    var r = plan.rows.filter(function (x) { return x.id === current; })[0], pane = $('sap-side').querySelector('.am-side-pdf');
    if (r.file_id && !pane.getClientRects().length) AP.open('pdf', r.file_id);     /* a narrow window has no room beside */
  });
  $('sap-side').addEventListener('click', function (e) {
    var b = e.target.closest('button'), r = rowOf(current); if (!b) return;
    if (b.dataset.spot) pick(b.dataset.spot);
    else if (b.id === 'sap-spot-stop') stopped();
    else if (b.id === 'sap-auto' && r) { delete places[r.key]; look(); }
  });
  $('sap-side').addEventListener('s4-change', function (e) {
    if (e.target.id !== 'sap-color') return;
    var white = e.detail.value === 'white', r = rowOf(current);
    if (picking) { pickWhite = white; picking.tool.white(white); $('sap-side').querySelector('.am-viewer-pages').focus({ preventScroll: true }); }
    else if (r && places[r.key] && places[r.key].white !== white) { places[r.key].white = white; look(); }
  });
  AP.on('view', function () { if (picking && AP.view() !== 'sap') stopped(); });
  document.addEventListener('click', function (e) { if (e.target.closest('#sap-run')) run(); else if (e.target.closest('#sap-enter')) AP.recordView.enter(); });
  /* the person said they want to paste: the cursor goes in the box, once the screen has come in and put it elsewhere */
  AP.sapView = { paste: function () {
    var n = 0, t = setInterval(function () { if (AP.view() === 'sap') box.focus({ preventScroll: true }); if (++n > 8) clearInterval(t); }, 60);
    AP.go('sap');
  } };
  AP.on('data', function () { if (picking) later = true; else if (box.value.trim() && !running) look(); });
  AP.on('undone', function (act) { if (act.kind === 'stamp') { result = null; } });
  AP.bar('sap', function () {
    var go = ticked(), n = go.length, move = go.some(function (r) { return r.moves; });
    return { note: running ? 'Stamping' : looking ? 'Looking at the PDFs' : 'Stamp the PDFs and move them',
      actions: h`<button class="s4-button" type="button" id="sap-run" ${n && !running && !looking ? '' : 'disabled'}>${AP.icon('check')}${n ? words(n, move) : 'Stamp and Move'}</button>` };
  });
  render();
})();
