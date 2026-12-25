/* The window around the screens: first run, first load, the one banner, the badges, Undo and how fresh the data is. */
(function () {
  var AP = window.AP, h = AP.h, S = AP.store, $ = AP.$;
  S4.theme.restore('ap-theme', { mode: 'system', seed: '#ce0057', variant: 'fidelity' }, { only: ['mode'] });

  /* what AP knew and cannot find now: often back in a moment, so Try Again comes first */
  var LOST = { folder: ['Folder Not Found', 'The folder is still not there.'], tracker: ['Tracker Not Found', 'The tracker is still not there.'], exports: ['SAP Exports Not Found', 'The SAP Exports folder is still not there.'] };
  /* first run and first load cover the window, never the title bar */
  function cover() {
    var on = S.phase !== 'ready', app = AP.app(), el = $('cover'), s = S.setup || {};
    app.dataset.phase = S.phase; el.hidden = !on;
    app.querySelectorAll('.s4-nav-rail, .s4-app-body, .am-search, .am-fresh, #refresh, #undo, .s4-menubar').forEach(function (x) { x.inert = on; });
    if (!on) return;
    if (S.phase === 'first-run') {
      var bad = (s.folder || s.refused) && (s.problems || []).length;
      if (bad && s.missing) return void AP.draw(el, h`<div class="am-finish"><span class="am-mark">${AP.icon('folder')}</span><h2 class="s4-headline-medium">${LOST[s.missing][0]}</h2><p class="am-path">${s.folder}</p>${s.problems.map(function (p) { return h`<p class="am-muted">${p}</p>`; })}
        <div class="s4-row"><button class="s4-button" data-size="m" type="button" data-again>Try Again</button><button class="s4-button" data-size="m" data-variant="tonal" data-color="neutral" type="button" data-choose>Choose Folder</button></div></div>`);
      AP.draw(el, h`<div class="am-finish"><span class="am-mark">${AP.icon('folder')}</span><h2 class="s4-headline-medium">${bad ? 'Incorrect Folder' : 'Choose Your Accounts Payable Folder'}</h2>
        ${bad ? h`${s.folder ? h`<p class="am-path">${s.folder}</p>` : ''}${s.problems.map(function (p) { return h`<p class="am-muted">${p}</p>`; })}` : h`<p class="am-muted">It holds the tracker, the SAP exports and the invoice PDFs.<br>AP only reads them. Nothing in it is changed.</p>`}
        <button class="s4-button" data-size="m" type="button" data-choose>Choose Folder</button></div>`);
    } else if (S.phase === 'lost') {
      AP.draw(el, h`<div class="am-finish"><span class="am-mark">${AP.icon('warning')}</span><h2 class="s4-headline-medium">AP Could Not Start</h2><p class="am-muted">Close AP and open it again. Nothing was changed.</p></div>`);
    } else if (S.phase === 'failed') {
      AP.draw(el, h`<div class="am-finish"><span class="am-mark">${AP.icon('warning')}</span><h2 class="s4-headline-medium">AP Could Not Read the Folder</h2><p class="am-muted">${S.error}</p><div class="s4-row"><button class="s4-button" type="button" data-cmd-run="refresh">Try Again</button><button class="s4-button" data-variant="tonal" data-color="neutral" type="button" data-choose>Choose Folder</button></div></div>`);
    } else {
      var p = S.step;
      if (!$('cover-bar')) AP.draw(el, h`<div class="am-finish"><h2 class="s4-headline-medium">Loading</h2><div class="s4-progress" id="cover-bar" data-value="0.02" aria-label="Reading the folder"></div><p class="am-muted" id="cover-step" role="status">Please wait</p></div>`);
      if (p) { $('cover-bar').dataset.value = (p.step - 0.4) / p.steps; $('cover-step').textContent = p.label; }
    }
  }

  /* what matters most right now, on one slim line above Today; everywhere else the dot in the title bar
     says it. What else the run had to say opens from it */
  var more = false, mark = null;
  function banner() {
    var el = $('banner'), r = S.snap && S.snap.run, b = null, rest = []; mark = null;
    if (S.phase === 'ready') {
      if (S.error) b = ['warning', 'Refresh failed. Showing data from ' + AP.when(r.refreshed_at, S.today) + '. ' + S.error, 'refresh', 'Try Again', 'error'], mark = ['Refresh failed', 'error'];
      else if (!r.exports_fresh) b = ['schedule', r.exports_date ? 'The SAP exports are from ' + AP.dayName(r.exports_date) + ', ' + AP.monthDay(r.exports_date) + '. Save today’s, then refresh.' : 'There are no SAP exports in the folder yet.'];
      rest = r.warnings.slice();
      function own(re) { var k = rest.findIndex(function (w) { return re.test(w); }); return k < 0 ? '' : rest.splice(k, 1)[0]; }
      if (!r.exports_fresh) own(/^The (newest )?SAP exports are/);                  /* the line says it already */
      /* never ran and could not be read are different news; why it could not be read is the next line */
      if (!r.claude_run_at) { own(/^No results from Claude/); if (!b) b = ['info', (r.claude_results === 'unreadable' ? 'Claude’s results could not be read' : 'Claude has not run yet') + ', so every suggestion comes from the rules alone.']; }
      if (!b && rest.length) b = ['info', rest.shift()];
      if (b && !mark && (rest.length || (r.exports_fresh && r.claude_run_at))) mark = [AP.n(rest.length + 1, 'note') + ' on Today', 'warning'];
    }
    el.hidden = !b;
    if (b) AP.draw(el, h`<div class="s4-banner" role="status" data-tone="${b[4] || ''}">${AP.icon(b[0])}<div class="s4-banner-text"><p>${b[1]}</p>${more ? rest.map(function (t) { return h`<p>${t}</p>`; }) : ''}</div>${rest.length ? h`<button class="s4-button" data-size="xs" data-variant="text" type="button" id="banner-more" aria-expanded="${more}">${more ? 'Show Less' : rest.length + ' More'}</button>` : ''}${b[2] ? h`<div class="s4-banner-actions"><button class="s4-button" data-size="xs" data-variant="text" type="button" data-cmd-run="${b[2]}">${b[3]}</button></div>` : ''}</div>`);
  }

  function status() {
    $('made-up').hidden = !((S.snap && S.snap.run.demo) || S.info.demo);
    if (!S.snap) return;
    var r = S.snap.run, exports = r.exports_date ? (r.exports_date === S.today ? 'today' : AP.monthDay(r.exports_date)) : 'missing';
    AP.draw($('fresh'), S.refreshing
      ? h`<span class="am-busy" style="--am-part: ${S.step ? S.step.step / S.step.steps : 0}"></span><span role="status">${S.step ? S.step.label : 'Refreshing'}</span>`
      : h`<span class="am-dot" data-tone="${S.error || (mark && mark[1] === 'error') ? 'error' : r.exports_fresh ? 'success' : 'warning'}"></span><span>${S.error ? 'Refresh failed' : 'SAP ' + exports + ', tracker ' + AP.when(r.tracker_saved_at, S.today)}</span>`);
    AP.draw($('fresh-more'), h`<dl class="s4-dl">
      <div class="s4-dl-row"><dt>SAP Exports</dt><dd>${r.exports_date ? AP.dayName(r.exports_date) + ', ' + AP.monthDay(r.exports_date) : 'Not found'}</dd></div>
      <div class="s4-dl-row"><dt>Tracker Saved</dt><dd>${AP.when(r.tracker_saved_at, S.today)}</dd></div>
      <div class="s4-dl-row"><dt>Claude Ran</dt><dd>${r.claude_run_at ? AP.when(r.claude_run_at, S.today) : r.claude_results === 'unreadable' ? 'Results could not be read' : 'Not yet'}</dd></div>
      ${r.held_suggestions ? h`<div class="s4-dl-row"><dt>On Hold</dt><dd>${AP.n(r.held_suggestions, 'suggestion')}, pending Claude’s review</dd></div>` : ''}
      <div class="s4-dl-row"><dt>Refreshed</dt><dd>${AP.when(r.refreshed_at, S.today)}</dd></div></dl>
      ${mark ? h`<button class="s4-button" data-variant="tonal" data-color="neutral" type="button" data-go="today">${mark[0]}</button>` : ''}`);
  }
  function fresh(on) { $('fresh-more').hidden = !on; $('fresh').setAttribute('aria-expanded', String(on)); }
  $('fresh').addEventListener('click', function () { fresh($('fresh-more').hidden); });
  document.addEventListener('mousedown', function (e) { if (!e.target.closest('#fresh, #fresh-more')) fresh(false); });
  $('fresh-more').addEventListener('click', function (e) { if (e.target.closest('button')) fresh(false); });
  document.addEventListener('keydown', function (e) { if (e.key === 'Escape') fresh(false); });

  /* Undo in the title bar: it says what it would take back */
  function undo() { var a = S.lastAct(), b = $('undo'); b.setAttribute('aria-disabled', String(!a)); b.dataset.tooltip = a ? 'Undo: ' + (S.batchOf(a).length ? S.saysAll(S.batchOf(a)) : a.text) : 'Nothing to undo'; S4.commands.refresh(); }
  $('undo').addEventListener('click', function () { if (S.lastAct()) S.undo(); });
  AP.on('acts', undo);
  AP.on('view', function () { AP.bar.draw(); });
  function badge(id, n, what) {
    var el = $('count-' + id), t = n ? (n > 999 ? '999+' : String(n)) : '';
    if (el.textContent !== t) { if (el.textContent && t && S4.transition.roll) S4.transition.roll(el, t); else el.textContent = t; }
    el.hidden = !n; el.closest('a').setAttribute('aria-label', el.closest('a').querySelector('.s4-nav-label').textContent + (n ? ', ' + n + ' ' + what : ''));
  }
  AP.on('data', function () {
    badge('today', AP.today.left(), 'to change');
    badge('orders', S.orders().filter(function (x) { return x.lane === 'short' || x.lane === 'convert' || x.lane === 'closed_wbs'; }).length, 'need you');
    badge('record', AP.recordView.left(), 'to record');
    badge('sap', AP.sapView.left() + AP.filesView.list().length, 'to finish');
    [['filing', AP.sapView.left()], ['files', AP.filesView.list().length]].forEach(function (x) { $('count-' + x[0]).textContent = x[1] || ''; });
    badge('shared', S.snap.shared.filter(function (s) { return S.owing(s).length; }).length, 'with a GR to post');
    status(); S4.commands.refresh(); AP.bar.draw();
  });
  AP.on('new', function () { badge('new', AP.newView.left(), 'to save'); });
  AP.on('reminders', function () { var n = AP.remindersView.ready(); badge('reminders', n, n === 1 ? 'person to remind' : 'people to remind'); S4.commands.refresh(); });
  AP.on('state', function () {
    cover(); banner(); status();
    S4.commands.refresh();
  });
  document.addEventListener('click', function (e) { if (e.target.closest('[data-again]')) S.start().then(function () { if (S.phase === 'first-run') AP.say(LOST[(S.setup || {}).missing || 'folder'][1]); }); });
  /* Back. The app's window has no browser keys of its own, so this one is ours */
  document.addEventListener('keydown', function (e) { if (e.altKey && e.key === 'ArrowLeft' && !e.ctrlKey && S4.pages.current(AP.app())) { e.preventDefault(); S4.pages.back(AP.app()); } });
  document.addEventListener('click', function (e) { if (e.target.closest('#banner-more')) { more = !more; banner(); $('banner-more').focus({ preventScroll: true }); } });
  /* F5 works from a checkbox or a field too: Orion leaves its keys alone there, and WebView2 would load the page again */
  document.addEventListener('keydown', function (e) { if (e.key === 'F5' && !e.defaultPrevented && AP.typing(e)) { e.preventDefault(); if (!e.repeat) S4.commands.run('refresh'); } });
  AP.on('fresh', function () { AP.say('Everything is up to date'); });
  document.addEventListener('click', function (e) { var b = e.target.closest('[data-cmd-run]'); if (b) S4.commands.run(b.dataset.cmdRun); });

  AP.ready.then(function (b) {
    if (b === 'none' || !window.apMissed.length) return;
    AP.api.page_missed(window.apMissed.slice(0, 20)); window.apMissed.length = 0; try { sessionStorage.removeItem('ap-missed'); } catch (e) {}
  });
  /* the buttons are there from the start; they go when Windows draws its own title bar, or when they could not work */
  AP.ready.then(function (b) {
    if (b === 'none') { $('window-controls').hidden = $('edge').hidden = true; return S.start(); }
    return S.start().then(function () { $('window-controls').hidden = $('edge').hidden = S.info.frameless === false; });
  });
})();
