/* History: what was done in AP, newest first, by day, with Undo (src/ap/activity.py). */
(function () {
  var AP = window.AP, h = AP.h, S = AP.store, $ = AP.$, root = $('history');
  var KINDS = [['all', 'All'], ['changes', 'Changes'], ['reminder', 'Reminders'], ['line', 'Reassignments'], ['stamp', 'SAP and Filing'], ['accrual', 'Accrual'], ['export', 'Exports'], ['setting', 'Settings']];
  var GROUP = { done: 'changes', wrong: 'changes', mark: 'changes', recorded: 'stamp', assign: 'line', move: 'stamp', rename: 'stamp', save: 'stamp' };
  var ICON = { done: 'check', wrong: 'close', mark: 'check', reminder: 'mail', line: 'edit', assign: 'people', stamp: 'tag', move: 'folder', rename: 'document', save: 'document', recorded: 'checklist', accrual: 'calendar', export: 'export', setting: 'settings' };
  var PAGE = 200, shown = PAGE, kind = 'all', find = '';

  function day(a) { return AP.local(a.at).slice(0, 10); }
  function title(d) {
    if (d === S.today) return 'Today';
    return AP.dayName(d) + ', ' + AP.monthDay(d) + (d.slice(0, 4) === String(S.today).slice(0, 4) ? '' : ', ' + d.slice(0, 4));
  }
  function matching() {
    var words = AP.matcher(find);
    return S.acts.filter(function (a) { return (kind === 'all' || (GROUP[a.kind] || a.kind) === kind) && words(a.text); });
  }

  /* one press on several PDFs is one row that opens; each of them has its own way back too */
  function rows(acts) {
    var out = [];
    acts.forEach(function (a) { var g = out[out.length - 1]; if (a.batch && g && g[0].batch === a.batch) g.push(a); else out.push([a]); });
    return out.map(function (g) {
      if (g.length < 2) return row(g[0]);
      var id = 'hist-' + g[0].batch;
      return h`<li class="am-hist-group"><div class="am-hist-row" data-batch="${g[0].batch}" tabindex="-1">
        <span class="am-hist-time">${AP.time(g[0].at)}</span>${AP.icon(ICON[g[0].kind] || 'history')}
        <span class="am-hist-text am-hist-all">${S.saysAll(g)} <button class="s4-button" data-variant="text" data-color="neutral" data-size="xs" type="button" data-expand="${id}">Details</button></span><span class="am-hist-end"></span></div>
        <div class="s4-expand" id="${id}" hidden><ul class="s4-expand-body am-hist-inner">${g.map(row)}</ul></div></li>`;
    });
  }
  function row(a) {
    var id = S.actInvoice(a);
    return h`<li class="am-hist-row" data-act="${a.id}" tabindex="-1">
      <span class="am-hist-time">${AP.time(a.at)}</span>${AP.icon(ICON[a.kind] || 'history')}
      <span class="am-hist-text">${id ? h`<button class="am-link" type="button" data-invoice="${id}">${a.text}</button>` : a.text}</span>
      <span class="am-hist-end"></span></li>`;
  }
  function way(a) { return a.undo && a.undo.not ? 'Undo' : S.BACK[a.kind] || 'Undo'; }
  /* what stands at the end of a row; it changes in place when the act is undone */
  function end(a, newest) {
    if (a.undone) return h`<span class="am-muted">Undone</span>`;
    if (a.undo) return h`<button class="s4-button" data-variant="text" data-color="neutral" data-size="xs" type="button" data-undo="${a.id}" aria-label="${way(a) + ': ' + a.text}">${AP.icon('undo')}${way(a)}</button>`;
    return a.id === newest ? h`<button class="s4-button" data-variant="text" data-color="neutral" data-size="xs" type="button" data-show-file>${AP.icon('folder')}Show File</button>` : h``;
  }

  function render() {
    if (!S.snap) return;
    var all = matching(), acts = all.slice(0, shown), days = [];
    acts.forEach(function (a) {
      var d = day(a), g = days[days.length - 1];
      if (!g || g.day !== d) days.push(g = { day: d, acts: [] });
      g.acts.push(a);
    });
    var empty = !S.acts.length ? AP.empty('history', 'No Activity', 'Changes, reminders, filed PDFs and exports appear here.')
      : !all.length ? AP.empty('search', 'No Results', 'No activity matches this filter.', h`<button class="s4-button" data-variant="tonal" data-color="neutral" type="button" data-everything>Clear Filters</button>`) : '';
    AP.draw(root, h`${empty}${days.map(function (g) {
      return h`<section aria-label="${title(g.day)}"><h2 class="am-hist-day">${title(g.day)}</h2><ul class="am-hist-list">${rows(g.acts)}</ul></section>`;
    })}${all.length > acts.length ? h`<button class="s4-button am-hist-more" data-variant="tonal" data-color="neutral" type="button" data-more>Show Older</button>` : ''}`);
    var newest = (S.acts.filter(function (a) { return a.kind === 'export'; })[0] || {}).id, by = {};
    acts.forEach(function (a) { by[a.id] = a; });
    root.querySelectorAll('[data-act]').forEach(function (li) {
      var a = by[li.dataset.act];
      li.toggleAttribute('data-undone', !!a.undone);
      AP.draw(li.querySelector('.am-hist-end'), end(a, newest));
    });
    root.querySelectorAll('[data-batch]').forEach(function (el) {
      var g = acts.filter(function (a) { return a.batch === el.dataset.batch; }), left = g.filter(function (a) { return a.undo && !a.undone; }).length;
      el.toggleAttribute('data-undone', !g.some(function (a) { return !a.undone; }));
      AP.draw(el.querySelector('.am-hist-end'), left > 1 ? h`<button class="s4-button" data-variant="text" data-color="neutral" data-size="xs" type="button" data-undo-batch="${el.dataset.batch}">${AP.icon('undo')}Undo All ${left}</button>` : left || el.hasAttribute('data-undone') === false ? h`` : h`<span class="am-muted">Undone</span>`);
    });
  }

  /* the filters and the field are written once, without their state, so they are never drawn again while in use */
  function press() {
    document.querySelectorAll('#bar-actions [data-kind]').forEach(function (b) { b.setAttribute('aria-pressed', String(b.dataset.kind === kind)); });
    var f = $('history-find'); if (f && f.value !== find) f.value = find;
  }
  function note() {
    var n = matching().length;
    return !S.acts.length ? '' : n === S.acts.length ? AP.n(n, 'action') : n.toLocaleString('en-US') + ' of ' + AP.n(S.acts.length, 'action');
  }
  AP.bar('history', function () {
    Promise.resolve().then(press);
    return {
      note: note(),
      actions: h`<div class="s4-search am-hist-find" role="search"><span class="s4-icon" data-icon="search"></span><input class="s4-search-input" type="search" id="history-find" placeholder="Find in History" aria-label="Find in history"></div>
        <div class="s4-chip-set" data-select="single" aria-label="Show">${KINDS.map(function (k) { return h`<button class="s4-chip" data-type="filter" type="button" aria-pressed="false" data-kind="${k[0]}">${k[1]}</button>`; })}</div>`
    };
  });
  function change() { shown = PAGE; render(); AP.bar.draw(); }

  $('bar-actions').addEventListener('click', function (e) { var b = e.target.closest('[data-kind]'); if (b) { kind = b.dataset.kind; change(); press(); } });
  $('bar-actions').addEventListener('input', function (e) { if (e.target.id === 'history-find') { find = e.target.value; change(); } });
  root.addEventListener('click', function (e) {
    var u = e.target.closest('[data-undo], [data-undo-batch]');
    if (u) {
      if (u.disabled) return;
      u.disabled = true;
      var li = u.closest('.am-hist-row');
      (u.dataset.undoBatch ? S.undoBatch(u.dataset.undoBatch) : S.takeBack(S.acts.filter(function (a) { return a.id === u.dataset.undo; })[0])).then(function (ok) { if (!ok) u.disabled = false; else if (document.activeElement === document.body) li.focus({ preventScroll: true }); });
      return;
    }
    if (e.target.closest('[data-show-file]')) return void AP.api.show_export().then(function (r) { if (AP.isError(r)) AP.say(r.error.message); });
    if (e.target.closest('[data-more]')) { shown += PAGE; return render(); }
    if (e.target.closest('[data-everything]')) { kind = 'all'; find = ''; change(); return press(); }
    var row = e.target.closest('[data-act]'), link = row && row.querySelector('[data-invoice]');
    if (link && !String(window.getSelection())) AP.open('invoice', link.dataset.invoice);
  });
  AP.on('acts', function () { render(); AP.bar.draw(); });
  AP.on('data', render);
  AP.on('view', function (v) { if (v === 'history' && S.snap) S.readActs(); });
  AP.historyView = {};
})();
