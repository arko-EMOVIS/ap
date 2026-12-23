/* Files: PDFs that are missing, misnamed or in the wrong folder. AP never moves or renames a file: it shows where it is and
   where it belongs, copies the right folder or name, and shows the file in its folder. */
(function () {
  var AP = window.AP, h = AP.h, S = AP.store, P = AP.proof, WRONG = 'files-wrong', TWICE = 400, q, side, foot, last = null, told = '', copyClick = 0, settledAt = 0, leaving = false, undoNow = false, wanted = '', wantedAt = 0, back = null;
  var KIND = [['move', 'Move'], ['rename', 'Rename'], ['missing', 'Not Found'], ['other', 'Look At']];

  function list() {
    var late = S.late('file').map(function (c) { return c.key; });
    return S.files().concat(S.snap.files.filter(function (f) { return late.indexOf(f.key) >= 0; }).map(function (f) { return Object.assign({ late: true }, f); }));
  }
  /* the folders in the words people use: "1391, Not Recorded In SAP" is 1391 Pending */
  function words(t) { return String(t).replace(/^(\d{4}), /, '$1 ').replace(/Not Recorded In SAP/g, 'Pending').replace(/Awaiting Payment/g, 'Recorded').replace(/Vendors' Files/g, 'Paid'); }
  function place(t) { var p = AP.place(t); return { folder: words(p.folder), name: p.name }; }
  function named(f) { var at = place(f.found); return at.name || at.folder; }
  function get(k) { return list().filter(function (f) { return f.key === k; })[0]; }
  function sections() {
    var all = list();
    function one(f) { var i = S.inv[f.invoice_id]; return { id: f.key, title: i ? i.vendor : named(f), text: f.title, amount: i ? S.amount(i) : '', note: i ? i.number : '' }; }
    return [{ title: 'Marked Done, Still There', items: all.filter(function (f) { return f.late; }).map(one) }].concat(KIND.map(function (k) {
      return { title: k[1], items: all.filter(function (f) { return !f.late && f.kind === k[0]; }).map(one) };
    }));
  }
  function say(f, i) {
    var at = place(f.found).folder, to = place(f.correct).folder, is = /: the tracker says (.+)\.$/.exec(f.what_to_do);
    if (f.kind !== 'move' || !i) return words(f.what_to_do);
    if (at.slice(0, 4) !== to.slice(0, 4)) return 'The tracker has this invoice under company ' + i.company + '. If the PDF is in the right place, change Company in the tracker' + (/^\d{4}/.test(at) ? ' to ' + at.slice(0, 4) : '') + ' instead.';
    return is ? 'The tracker says ' + is[1] + ', so the PDF belongs in ' + to + '.' : words(f.what_to_do);
  }
  function lines(f) {
    var a = place(f.found), b = place(f.correct), out = [];
    var name = f.correct_name || (f.kind === 'missing' ? b.name : '');
    if (f.kind === 'missing') return h`<div class="am-copies am-long">${f.correct_folder ? AP.copy('Folder', b.folder, f.correct_folder, f.correct_folder) : ''}${name ? AP.copy('File Name', name) : ''}</div>`;
    if (f.correct_folder) out.push(P.becomes({ label: 'Folder', was: a.folder, will: b.folder, paste: f.correct_folder, tip: f.correct_folder }));
    if (name) { var d = AP.diff(a.name || '', name); out.push(P.becomes({ label: 'File Name', was: AP.marked(d[0]), will: AP.marked(d[1]), paste: name }, true)); }
    return out.length ? h`<div class="am-changes">${out}</div>` : '';
  }
  /* the one act: what the person needs in Explorer, and the file itself selected there */
  function main(f) {
    var value = f.kind === 'move' ? f.correct_folder : f.correct_name || f.correct_folder;
    return value && f.file_id ? ['Copy and Show in Folder', value] : value ? ['Copy ' + (value === f.correct_name ? 'Name' : 'Folder'), value] : f.file_id ? ['Show in Folder', ''] : null;
  }
  function open(key) {
    var f = key && get(key), el = AP.$('files-work'); if (!f) { last = null; AP.draw(el, h``); return; }
    var i = S.inv[f.invoice_id], act = main(f), at = place(f.found);
    if (last !== key) told = '';
    AP.drawWithNote(el, h`
      <header class="am-head"><div class="am-grow"><h2 class="s4-headline-small">${i ? i.vendor : 'Not in the Tracker'}</h2><p class="am-muted">${i ? P.under(i) : named(f)}</p></div>${P.pdfButton(f.file_id)}</header>
      <section class="s4-pane am-act" aria-label="What is wrong">
        <div class="am-line"><p class="am-say am-grow">${say(f, i)}</p>${f.late ? AP.status('Still Not Fixed', 'warning') : f.severity === 'high' ? AP.status('Fix First', 'error') : ''}</div>
        ${lines(f)}
        <div class="am-buttons">${act ? h`<button class="s4-button" type="button" id="files-copy">${act[0]}${AP.kbd('Enter')}</button>` : ''}<span class="am-grow"></span>
          <button class="s4-button" data-variant="tonal" data-color="neutral" type="button" id="files-bad">Wrong${AP.kbd('W')}</button><button class="s4-button" data-variant="tonal" data-color="neutral" type="button" id="files-done">${AP.icon('check')}Done${AP.kbd('D')}</button></div>
        <p class="am-muted am-told" id="files-told" role="status"></p>
        ${AP.wrongNote(WRONG, f.key, 'AP will not list it again.')}
      </section>
      ${f.kind === 'move' || f.kind === 'other' ? h`<section class="s4-pane" aria-label="The file"><h3 class="s4-pane-title">The File</h3><dl class="am-facts am-found">${P.fact('Name', at.name)}${P.fact('Folder', f.kind === 'other' ? at.folder : '')}</dl></section>` : ''}`, WRONG);
    paint(f);
    if (last !== key) { el.scrollTop = 0; el.closest('.am-detail').scrollTop = 0; } last = key;
    side(h``, f.file_id, '', '');
  }
  function paint(f) { AP.$('files-told').textContent = told || (f.kind === 'move' ? 'You move it. AP never does.' : f.kind === 'rename' ? 'You rename it. AP never does.' : f.kind === 'missing' ? 'Once it is saved there, it shows here after a refresh.' : ''); }
  function settle(status, note) {
    var f = get(q.current); if (!f || leaving || q.held() || Date.now() - settledAt < TWICE) return;
    var i = S.inv[f.invoice_id];
    q.acted = true; leaving = true; settledAt = Date.now();
    var over; S.queue(new Promise(function (done) { over = done; }));
    q.leave(function () {
      leaving = false; q.acted = true;
      var saved = S.mark(f.key, status, note);
      AP.say((status === 'done' ? 'Done: ' : 'Marked wrong: ') + (i ? i.vendor + ' ' + i.number : named(f)), 'Undo', back = function () {
        back = null;
        saved.then(function (act) { if (typeof act === 'string') S.undo(act); });
      });
      saved.then(over, over);
      if (undoNow) { undoNow = false; back(); }
    });
  }
  function want(key) { wanted = key; wantedAt = Date.now(); }
  function undo() { if (leaving) undoNow = true; else if (back) back(); else S.undo(); }
  AP.on('view', function () { back = null; });
  AP.on('undone', function (act) { back = null; if (act.undo && act.undo.do === 'mark' && !AP.foot.busy) want(act.undo.key); });
  function copy() {
    var f = get(q.current), act = f && main(f); if (!act) return;
    function tell(text) { if (q.current === f.key) { told = text; paint(f); } }
    (act[1] ? AP.toClipboard(act[1]) : Promise.resolve(true)).then(function (ok) {
      if (!ok) return tell('Not copied. Try again.');
      if (!f.file_id) return tell('Copied.');
      return AP.api.show_in_folder(f.file_id).then(function (r) { tell((act[1] ? 'Copied. ' : '') + (AP.isError(r) ? r.error.message : 'The file is selected in its folder.')); });
    });
  }
  function render() {
    q.render();
    var none = !list().length, el = AP.$('files-finished'), past = foot();
    AP.$('files-split').toggleAttribute('data-alone', none && !past); AP.$('files-work').closest('.am-duo').hidden = none; el.hidden = !none;
    if (none) AP.draw(el, h`<div class="am-finish am-done"><div><h2 class="s4-display-small">Every File Is in Place</h2><p>Names, folders and the tracker agree.</p></div></div>`);
    if (wanted && Date.now() - wantedAt > 8000) wanted = '';
    if (wanted && get(wanted)) { var k = wanted, a = document.activeElement; wanted = ''; q.select(k, q.visible() && (a === document.body || !!a.closest('#files-split, .s4-snackbar, .s4-snackbar-host, #undo'))); }
  }
  document.addEventListener('click', function (e) {
    var b = e.target.closest('button'); if (!b) return;
    if (b.id === 'files-copy') { copyClick = Date.now(); copy(); }
    else if (b.id === 'files-done') { if (Date.now() - copyClick > TWICE) settle('done'); }
    else if (b.id === 'files-bad') AP.askWrong(WRONG);
  });
  document.addEventListener('submit', function (e) { var f = e.target.closest('#' + WRONG + ' form'); if (f) { e.preventDefault(); settle('wrong', AP.draft.take(f.dataset.wrong)); } });
  AP.filesView = { list: list };
  AP.bar('files', function () { var n = list().length, done = S.doneToday(['FILE']); return { note: n ? AP.n(n, 'PDF') + ' to fix' + (done ? ', ' + done + ' done today' : '') : '', actions: AP.exportButton }; });
  side = P.side(AP.$('files-side')); foot = AP.foot(AP.$('files-foot'), ['FILE']);
  q = AP.queue({ list: 'files-list', sections: sections, open: open, keys: { Enter: copy, d: function () { settle('done'); }, w: function () { if (get(q.current)) AP.askWrong(WRONG); }, u: undo } });
  AP.on('data', render);
  document.addEventListener('s4-change', function (e) { if (e.detail && e.detail.view === 'files' && S.snap) render(); });
})();
