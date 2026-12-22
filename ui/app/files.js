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
  function get(k) { return list().filter(function (f) { return f.key === k; })[0]; }
  function sections() {
    var all = list();
    function one(f) { var i = S.inv[f.invoice_id]; return { id: f.key, title: i ? i.vendor : f.found.split('/').pop(), text: f.title, amount: i ? S.amount(i) : '', note: i ? i.number : '' }; }
    return [{ title: 'Marked Done, Still There', items: all.filter(function (f) { return f.late; }).map(one) }].concat(KIND.map(function (k) {
      return { title: k[1], items: all.filter(function (f) { return !f.late && f.kind === k[0]; }).map(one) };
    }));
  }
  function compare(f) {
    if (f.kind === 'other' || f.kind === 'missing') return h`<dl class="am-diffs"><div><dt>${f.kind === 'missing' ? 'Searched' : 'Found'}</dt><dd>${f.found}</dd></div>${f.correct ? h`<div data-new><dt>${f.kind === 'missing' ? 'Belongs In' : 'Expected'}</dt><dd>${f.correct}</dd></div>` : ''}</dl>`;
    var d = AP.diff(f.found, f.correct);
    return h`<dl class="am-diffs"><div><dt>${f.kind === 'move' ? 'It Is In' : 'Its Name'}</dt><dd>${AP.marked(d[0])}</dd></div><div data-new><dt>${f.kind === 'move' ? 'Belongs In' : 'Should Be'}</dt><dd>${AP.marked(d[1])}</dd></div></dl>`;
  }
  function open(key) {
    var f = key && get(key), el = AP.$('files-work'); if (!f) return;
    var i = S.inv[f.invoice_id], t = TONE[f.severity], what = f.correct_name && f.kind !== 'move' ? ['Copy Name', f.correct_name] : f.correct_folder ? ['Copy Folder', f.correct_folder] : null;
    AP.drawWithNote(el, h`
      <header class="am-head"><div class="am-grow"><h2 class="s4-headline-small">${i ? i.vendor : 'Not in the Tracker'}</h2><p class="am-muted">${i ? P.under(i) : f.found.split('/').pop()}</p></div>${P.pdfButton(f.file_id)}</header>
      <section class="s4-pane am-act" aria-label="What is wrong"><div class="am-line"><div class="am-grow"><h3 class="s4-title-large">${f.title}</h3><p class="am-muted">${f.what_to_do}</p></div>${f.late ? AP.status('Still Not Fixed', 'warning') : t[0] ? AP.status(t[0], t[1]) : ''}</div>
        ${compare(f)}${f.detail ? h`<p class="am-muted">${f.detail}</p>` : ''}
        <div class="s4-row am-buttons">${what ? h`<button class="s4-button" type="button" id="files-copy" data-value="${what[1]}" data-tooltip="${what[0]} (Enter)">${what[0]}${AP.kbd('Enter')}</button>` : ''}
          ${f.file_id ? h`<button class="s4-button" data-variant="tonal" data-color="neutral" type="button" id="files-show" data-file="${f.file_id}">Show in Folder</button>` : ''}
          <button class="s4-button" ${what ? h`data-variant="tonal" data-color="neutral"` : ''} type="button" id="files-done" data-tooltip="Done (D)">Done${AP.kbd('D')}</button>
          <button class="s4-button" data-variant="tonal" data-color="neutral" type="button" id="files-bad" data-tooltip="Wrong (W)">Wrong${AP.kbd('W')}</button></div>
        ${AP.wrongNote(WRONG, f.key, 'AP will not list it again.')}
      </section>
      ${f.kind === 'missing' && (f.correct_name || f.correct_folder) ? h`<section class="s4-pane" aria-label="Save it as"><h3 class="s4-pane-title">Save It As</h3><div class="am-copies am-long">${f.correct_name ? AP.copy('File Name', f.correct_name) : ''}${f.correct_folder ? AP.copy('Folder', f.correct_folder) : ''}</div></section>` : f.correct_folder && f.kind === 'move' ? h`<section class="s4-pane" aria-label="Where it belongs"><h3 class="s4-pane-title">Where It Belongs</h3><div class="am-copies am-long">${AP.copy('Folder', f.correct_folder)}</div></section>` : ''}`, WRONG);
    if (last !== key) el.scrollTop = 0; last = key;
    side(h``, f.file_id, '', f.kind === 'missing' ? 'Once it is saved in the right folder, it shows here after a refresh.' : '');
  }
  function settle(status, note) {
    var f = get(q.current); if (!f) return;
    var before = S.marks[f.key], id = f.key;
    q.leave(function () { S.mark(f.key, status, note).then(function (ok) { if (!ok) return; lastAct = undo; AP.say(f.title + (status === 'done' ? ': done' : ': marked wrong'), 'Undo', undo); }); });
    function undo() { lastAct = null; S.unmark(f.key, before).then(function () { q.select(id); }); }
  }
  function copy() { var b = AP.$('files-copy'); if (b) S4.copy.write(b.dataset.value, {}).then(function () { AP.say(b.textContent.indexOf('Folder') >= 0 ? 'Folder copied' : 'Name copied'); }); }
  function render() {
    q.render();
    var none = !list().length, el = AP.$('files-finished'); AP.$('files-split').hidden = none; el.hidden = !none; if (!none) { el._was = false; return; }
    AP.draw(el, h`<div class="am-finish"><span class="s4-done-mark" data-size="l"></span><h2 class="s4-headline-medium">Every File Is in Place</h2><p class="am-muted">Names, folders and the tracker agree.</p></div>`);
    if (!el._was && el.offsetParent) { el._was = true; S4.reward.done(el.querySelector('.s4-done-mark')); }
  }
  document.addEventListener('click', function (e) {
    var b = e.target.closest('button'); if (!b) return;
    if (b.id === 'files-copy') copy(); else if (b.id === 'files-done') settle('done'); else if (b.id === 'files-bad') AP.askWrong(WRONG);
    else if (b.id === 'files-show') AP.api.show_in_folder(b.dataset.file).then(function (r) { if (AP.isError(r)) AP.say(r.error.message); });
  });
  document.addEventListener('submit', function (e) { var f = e.target.closest('#' + WRONG + ' form'); if (f) { e.preventDefault(); settle('wrong', AP.draft.take(f.dataset.wrong)); } });
  AP.filesView = { list: list };
  side = P.side(AP.$('files-side'));
  q = AP.queue({ list: 'files-list', sections: sections, open: open, keys: { Enter: function () { if (AP.$('files-copy')) copy(); }, d: function () { settle('done'); }, w: function () { AP.askWrong(WRONG); }, u: function () { if (lastAct) lastAct(); else AP.say('There is nothing to undo.'); } } });
  AP.on('data', render);
  document.addEventListener('s4-change', function (e) { if (e.detail && e.detail.view === 'files' && S.snap) render(); });
})();
