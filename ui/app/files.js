/* Files: PDFs that are missing, misnamed or in the wrong folder. AP never moves a file: it shows what differs, copies the
   right name or folder, and opens the folder. */
(function () {
  var AP = window.AP, h = AP.h, S = AP.store, P = AP.proof, WRONG = 'files-wrong', q, side, last = null, lastAct = null;
  var KIND = [['move', 'Move'], ['rename', 'Rename'], ['missing', 'Find'], ['other', 'Look At']];
  var TONE = { high: ['Fix First', 'error'], medium: ['', ''], low: ['Minor', ''] };

  function list() {
    var late = S.late('file').map(function (c) { return c.key; });
    return S.files().concat(S.snap.files.filter(function (f) { return late.indexOf(f.key) >= 0; }).map(function (f) { return Object.assign({ late: true }, f); }));
  }
  function named(f) { var at = AP.place(f.found); return at.name || at.folder; }
  function get(k) { return list().filter(function (f) { return f.key === k; })[0]; }
  function sections() {
    var all = list();
    function one(f) { var i = S.inv[f.invoice_id]; return { id: f.key, title: i ? i.vendor : named(f), text: f.title, amount: i ? S.amount(i) : '', note: i ? i.number : '' }; }
    return [{ title: 'Marked Done, Still There', items: all.filter(function (f) { return f.late; }).map(one) }].concat(KIND.map(function (k) {
      return { title: k[1], items: all.filter(function (f) { return !f.late && f.kind === k[0]; }).map(one) };
    }));
  }
  function compare(f) {
    var a = AP.place(f.found), b = AP.place(f.correct), alike = f.kind === 'move' || f.kind === 'rename';
    var folder = alike && a.folder && b.folder ? AP.diff(a.folder, b.folder, true) : null, name = alike && a.name && b.name ? AP.diff(a.name, b.name) : null;
    function lines(x, k) { return h`${x.folder ? h`<span>${folder ? AP.marked(folder[k]) : x.folder}</span>` : ''}${x.name ? h`<span class="${x.folder ? 'am-seam-file' : ''}">${name ? AP.marked(name[k]) : x.name}</span>` : ''}`; }
    var says = { move: ['It Is In', 'Belongs In'], rename: ['Its Name', 'Should Be'], missing: ['Searched', 'Belongs In'], other: ['Found', 'Expected'] }[f.kind];
    /* nothing becomes anything here, so it is not drawn as a change. A missing PDF's name and folder are in Save It As below */
    if (!alike) return h`<dl class="am-facts am-found">${P.fact(says[0], lines(a, 0))}${f.correct && f.kind === 'other' ? P.fact(says[1], lines(b, 1)) : ''}</dl>`;
    return P.seam(says[0], lines(a, 0), f.correct && says[1], lines(b, 1));
  }
  function folder(f) { return AP.copy('Folder', AP.folder(f.correct_folder), f.correct_folder, f.correct_folder); }
  function open(key) {
    var f = key && get(key), el = AP.$('files-work'); if (!f) return;
    var i = S.inv[f.invoice_id], t = TONE[f.severity], what = f.correct_name && f.kind !== 'move' ? ['Copy Name', f.correct_name] : f.correct_folder ? ['Copy Folder', f.correct_folder] : null;
    AP.drawWithNote(el, h`
      <header class="am-head"><div class="am-grow"><h2 class="s4-headline-small">${i ? i.vendor : 'Not in the Tracker'}</h2><p class="am-muted">${i ? P.under(i) : named(f)}</p></div>${P.pdfButton(f.file_id)}</header>
      <section class="s4-pane am-act" aria-label="What is wrong"><div class="am-line"><div class="am-grow"><h3 class="s4-title-large">${f.title}</h3><p class="am-muted">${f.what_to_do}</p></div>${f.late ? AP.status('Still Not Fixed', 'warning') : t[0] ? AP.status(t[0], t[1]) : ''}</div>
        ${compare(f)}${f.detail ? h`<p class="am-muted">${f.detail}</p>` : ''}
        <div class="s4-row am-buttons">${what ? h`<button class="s4-button" type="button" id="files-copy" data-value="${what[1]}" data-tooltip="${what[0]} (Enter)">${what[0]}${AP.kbd('Enter')}</button>` : ''}
          ${f.file_id ? h`<button class="s4-icon-button" type="button" id="files-show" data-file="${f.file_id}" aria-label="Show in Folder" data-tooltip="Show in Folder">${AP.icon('folder')}</button>` : ''}
          <button class="s4-button" ${what ? h`data-variant="tonal" data-color="neutral"` : ''} type="button" id="files-done" data-tooltip="Done (D)">Done${AP.kbd('D')}</button>
          <button class="s4-button" data-variant="tonal" data-color="neutral" type="button" id="files-bad" data-tooltip="Wrong (W)">Wrong${AP.kbd('W')}</button></div>
        ${AP.wrongNote(WRONG, f.key, 'AP will not list it again.')}
      </section>
      ${f.kind === 'missing' && (f.correct_name || f.correct_folder) ? h`<section class="s4-pane" aria-label="Save it as"><h3 class="s4-pane-title">Save It As</h3><div class="am-copies am-long">${f.correct_name ? AP.copy('File Name', f.correct_name) : ''}${f.correct_folder ? folder(f) : ''}</div></section>` : f.correct_folder && f.kind === 'move' ? h`<section class="s4-pane" aria-label="Where it belongs"><h3 class="s4-pane-title">Where It Belongs</h3><div class="am-copies am-long">${folder(f)}</div></section>` : ''}`, WRONG);
    if (last !== key) el.scrollTop = 0; last = key;
    side(h``, f.file_id, '', f.kind === 'missing' ? 'Once it is saved in the right folder, it shows here after a refresh.' : '');
  }
  function settle(status, note) {
    var f = get(q.current); if (!f) return;
    var before = S.marks[f.key], id = f.key;
    q.acted = true;
    q.leave(function () { S.mark(f.key, status, note).then(function (ok) { if (!ok) return; lastAct = undo; AP.say(f.title + (status === 'done' ? ': done' : ': marked wrong'), 'Undo', undo); }); });
    function undo() { lastAct = null; S.unmark(f.key, before).then(function () { q.select(id, true); }); }
  }
  function copy() { var b = AP.$('files-copy'); if (b) S4.copy.write(b.dataset.value, {}).then(function () { AP.say(b.textContent.indexOf('Folder') >= 0 ? 'Folder copied' : 'Name copied'); }); }
  function render() {
    q.render();
    var none = !list().length, el = AP.$('files-finished'); AP.$('files-split').hidden = none; el.hidden = !none; if (!none) return;
    AP.draw(el, h`<div class="am-finish am-done"><div><h2 class="s4-display-small">Every File Is in Place</h2><p>Names, folders and the tracker agree.</p></div></div>`);
  }
  document.addEventListener('click', function (e) {
    var b = e.target.closest('button'); if (!b) return;
    if (b.id === 'files-copy') copy(); else if (b.id === 'files-done') settle('done'); else if (b.id === 'files-bad') AP.askWrong(WRONG);
    else if (b.id === 'files-show') AP.api.show_in_folder(b.dataset.file).then(function (r) { if (AP.isError(r)) AP.say(r.error.message); });
  });
  document.addEventListener('submit', function (e) { var f = e.target.closest('#' + WRONG + ' form'); if (f) { e.preventDefault(); settle('wrong', AP.draft.take(f.dataset.wrong)); } });
  AP.filesView = { list: list };
  side = P.side(AP.$('files-side'));
  q = AP.queue({ list: 'files-list', sections: sections, open: open, keys: { Enter: function () { if (AP.$('files-copy')) copy(); }, d: function () { settle('done'); }, w: function () { AP.askWrong(WRONG); }, u: function () { if (lastAct) { AP.unsay(); lastAct(); } else AP.say('There is nothing to undo.'); } } });
  AP.on('data', render);
  document.addEventListener('s4-change', function (e) { if (e.detail && e.detail.view === 'files' && S.snap) render(); });
})();
