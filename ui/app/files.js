/* Files: PDFs that are missing, misnamed or in the wrong folder. Move PDF puts one in the folder the tracker says
   (src/ap/moving.py), and Rename PDF gives one the
   name the tracker has (src/ap/renaming.py), only when the person clicks. */
(function () {
  var AP = window.AP, h = AP.h, S = AP.store, P = AP.proof, WRONG = 'files-wrong', TWICE = 400, q, side, foot, last = null, told = '', copyClick = 0, settledAt = 0, leaving = false, undoNow = false, wanted = '', wantedAt = 0, back = null, moves = {}, into = {}, turn = 0, moving = false;
  var KIND = [['move', 'Move'], ['rename', 'Rename'], ['missing', 'Not Found'], ['other', 'Review']];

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
    return [{ title: 'Marked Done, Not Resolved', items: all.filter(function (f) { return f.late; }).map(one) }].concat(KIND.map(function (k) {
      return { title: k[1], items: all.filter(function (f) { return !f.late && f.kind === k[0]; }).map(one) };
    }));
  }
  function say(f, i) {
    var at = place(f.found).folder, to = place(f.correct).folder, is = /: the tracker says (.+)\.$/.exec(f.what_to_do);
    if (f.kind === 'missing') return 'Save the PDF in this folder under this name. If it was filed under another company, check Company in the tracker.';
    if (f.kind !== 'move' || !i) return words(f.what_to_do);
    if (at.slice(0, 4) !== to.slice(0, 4)) return 'The tracker has this invoice under company ' + i.company + '. If the PDF is in the right place, change Company in the tracker' + (/^\d{4}/.test(at) ? ' to ' + at.slice(0, 4) : '') + ' instead.';
    return is ? 'The tracker says ' + is[1] + ', so the PDF belongs in ' + to + '.' : words(f.what_to_do);
  }
  /* a folder as a thing to open. way: 'file' selects the PDF in its folder, 'to' opens the folder it belongs in, '' has nothing to open */
  function folder(label, name, way) {
    var body = h`${AP.icon('folder')}<span><span>${label}</span><b>${name}</b></span>`;
    return way ? h`<button class="am-place" type="button" data-place="${way}" data-tooltip="Open Folder">${body}</button>` : h`<div class="am-place">${body}</div>`;
  }
  /* two copies: the one found, then the one to keep. A PDF without a row has only the folder it is in */
  function lines(f, m) {
    var a = place(f.found), b = place(f.correct), twin = f.title === 'Two Copies', here = f.file_id ? 'file' : '', there = f.correct_folder ? 'to' : '', goes = m && m.goes || b.folder;
    var name = m && m.name || f.correct_name || (f.kind === 'missing' ? b.name : ''), named = '';
    var from = twin ? f.found.split('\n').map(words).join(', ') : a.folder, both = f.kind === 'move' || twin;
    if (name && f.kind === 'missing') named = h`<div class="am-copies am-long">${AP.copy('File Name', name)}</div>`;
    else if (name) { var d = AP.diff(m && m.was || a.name || '', name); named = h`<div class="am-changes">${P.becomes({ label: 'File Name', was: AP.marked(d[0]), will: AP.marked(d[1]), paste: name }, true)}</div>`; }
    else if (a.name && f.file_id && f.invoice_id) named = h`<p class="am-place-file">${AP.icon('document')}<span>${a.name}</span></p>`;
    return h`${both ? h`<div class="am-places">${folder(twin ? 'Extra Copy' : 'Current Folder', from, here)}${AP.icon('forward')}${folder(twin ? 'Copy to Keep' : 'Correct Folder', goes, there)}</div>`
      : f.kind === 'missing' && f.correct_folder ? h`<div class="am-places">${folder('Expected Folder', b.folder, there)}</div>`
      : f.kind === 'other' && f.file_id ? h`<div class="am-places">${folder('Current Folder', a.folder, here)}</div>` : ''}${named}`;
  }
  /* ---------- moving and renaming: Python says where each one goes or its new name, and what is in the way ---------- */
  function filed(f) { return f.kind === 'move' || f.kind === 'rename'; }
  function look() {
    var mine = ++turn; if (!list().some(filed)) { moves = {}; return Promise.resolve(); }
    return Promise.all([AP.api.look_moves(into), AP.api.look_renames()]).then(function (all) {
      if (mine !== turn) return;
      moves = {}; all.forEach(function (r) { if (AP.isError(r)) moves.error = r.error.message; else (r.moves || r.renames).forEach(function (m) { moves[m.key] = m; }); });
      moves.known = true; if (q.current) open(q.current); AP.bar.draw();
    });
  }
  function ready() { return list().filter(function (f) { return f.kind === 'move'; }).map(function (f) { return moves[f.key]; }).filter(function (m) { return m && m.state === 'ready'; }); }
  function move(some) {
    if (moving || leaving || q.held() || !some.length) return;
    var here = some.length === 1 && some[0].key === q.current, name = some.length === 1 && some[0].name; moving = true; paint(); AP.bar.draw();
    S.queue(name ? AP.api.rename_pdf(some[0].key, some[0].id) : AP.api.move_pdfs(some.map(function (m) { return m.id; }), into)).then(function (r) {
      function end(text) { moving = false; told = text || ''; return Promise.all([S.readActs(), S.reload()]).then(look); }
      if (AP.isError(r)) return end(r.error.message);
      if (r.acts.length) AP.say((name ? 'Renamed ' : 'Moved ') + AP.n(r.acts.length, 'PDF'), 'Undo', function () { if (r.batch) S.undoBatch(r.batch); else S.undo(r.acts[0]); });
      function after() { q.acted = true; return end().then(function () { S.recheck(); if (r.failed.length) { told = r.failed.join(' '); if (AP.$('files-told')) paint(); } }); }
      if (here && r.acts.length) q.leave(after); else after();
    });
  }
  function selectFolder(f) {
    var m = moves[f.key], i = S.inv[f.invoice_id], like = AP.matcher(i.vendor.split(/\s+/)[0]);
    AP.picker.open(AP.$('files-work'), { key: 'folder ' + f.key, label: 'Find a vendor folder in ' + m.company + ' Paid',
      from: function () { return AP.api.stamp_folders(m.company).then(function (x) { if (AP.isError(x)) { AP.say(x.error.message); return null; } return x.folders.map(function (n) { return { id: n, title: n }; }).sort(function (a, b) { return like(b.title) - like(a.title); }); }); },
      pick: function (name) { into[f.key] = name; look(); } });
  }
  /* the one act: [its words, what is copied, the folders it opens]. The last one opened is in front */
  function main(f) {
    var name = f.correct_name || '';
    var m = moves[f.key], own = f.kind === 'rename' ? 'Rename PDF' : 'Move PDF';
    if (filed(f) && f.file_id && !moves.known) return [own, '', null];
    if (m && m.state !== 'blocked') return [own, '', null];
    if (f.kind === 'move' && f.file_id && f.correct_folder) return ['Open Both Folders', '', ['to', 'file']];
    if (f.kind === 'missing') return f.correct_folder ? ['Open Folder', '', ['to']] : null;
    if (f.kind === 'rename' && name && f.file_id) return ['Copy Name and Show File', name, ['file']];
    return f.file_id ? ['Show File', '', ['file']] : null;
  }
  /* the tracker may be what is wrong: its cell for this issue */
  function cell(f, i) { return !i ? '' : f.title === 'Wrong Company Folder' ? 'Company' : f.title === 'No File Name in the Tracker' ? 'File Name' : ''; }
  function open(key) {
    var f = key && get(key), el = AP.$('files-work'); if (!f) { last = null; AP.draw(el, h``); return; }
    var i = S.inv[f.invoice_id], act = main(f), to = cell(f, i);
    if (last !== key) told = '';
    var m = filed(f) ? moves[f.key] : null; AP.picker.keep();
    AP.drawWithNote(el, h`
      <header class="am-head"><div class="am-grow"><h2 class="s4-headline-small">${i ? i.vendor : 'Not in the Tracker'}</h2><p class="am-muted">${i ? P.under(i) : named(f)}</p></div>${P.pdfButton(f.file_id)}</header>
      <section class="s4-pane am-act" aria-label="What is wrong">
        <div class="am-line"><p class="am-say am-grow">${say(f, i)}${to && act ? h` <button class="am-link" type="button" data-to-row="${i.id}" data-to-field="${to}">Show in Tracker</button>` : ''}</p>${f.late ? AP.status('Not Resolved', 'warning') : f.severity === 'high' ? AP.status('High Priority', 'error') : ''}</div>
        ${lines(f, m)}
        ${m && m.why.length ? m.why.map(function (w) { return h`<p class="am-warn">${AP.icon('warning')}<span>${w}</span></p>`; }) : moves.error && filed(f) ? h`<p class="am-muted">${moves.error}</p>` : ''}
        <div class="am-buttons">${act ? h`<button class="s4-button" type="button" id="files-copy">${act[0]}${AP.kbd('Enter')}</button>` : ''}${to && !act ? h`<button class="s4-button" type="button" data-to-row="${i.id}" data-to-field="${to}">Show in Tracker</button>` : ''}${m && m.folders ? h`<button class="s4-button" data-variant="text" data-color="neutral" type="button" id="files-folder">Select Folder</button>` : ''}<span class="am-grow"></span>
          <button class="s4-button" data-variant="tonal" data-color="neutral" type="button" id="files-bad">Dismiss${AP.kbd('X')}</button><button class="s4-button" data-variant="tonal" data-color="neutral" type="button" id="files-done">${AP.icon('check')}Done${AP.kbd('D')}</button></div>
 <div data-slot="${'folder ' + f.key}"></div>
        <p class="am-muted am-told" id="files-told" role="status"></p>
        ${AP.wrongNote(WRONG, f.key, 'AP will not list it again.')}
      </section>`, WRONG);
    paint(); AP.picker.put(el);
    if (last !== key) { el.scrollTop = 0; el.closest('.am-detail').scrollTop = 0; } last = key;
    side(h``, f.file_id, '', '');
  }
  function paint() { var b = AP.$('files-copy'), f = get(q.current), m = f && main(f); AP.$('files-told').textContent = told; if (b) b.disabled = moving || !!m && !m[2] && !moves.known; }
  function settle(status, note) {
    var f = get(q.current); if (!f || leaving || q.held() || Date.now() - settledAt < TWICE) return;
    var i = S.inv[f.invoice_id];
    q.acted = true; leaving = true; settledAt = Date.now();
    var over; S.queue(new Promise(function (done) { over = done; }));
    q.leave(function () {
      leaving = false; q.acted = true;
      var saved = S.mark(f.key, status, note);
      AP.say((status === 'done' ? 'Done: ' : 'Dismissed: ') + (i ? i.vendor + ' ' + i.number : named(f)), 'Undo', back = function () {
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
  function show(f, ways) {
    return ways.reduce(function (before, way) {
      return before.then(function (r) { return AP.isError(r) ? r : way === 'to' ? AP.api.open_issue_folder(f.key) : AP.api.show_in_folder(f.file_id); });
    }, Promise.resolve({}));
  }
  function act(ways, value) {
    var f = get(q.current); if (!f) return;
    function tell(text) { if (q.current === f.key) { told = text; paint(); } }
    tell('');
    (value ? AP.toClipboard(value) : Promise.resolve(true)).then(function (ok) {
      if (!ok) return tell('Not copied. Try again.');
      return show(f, ways).then(function (r) { if (AP.isError(r)) tell(r.error.message); else if (value) tell('File name copied.'); });
    });
  }
  function start() { var f = get(q.current), m = f && main(f); if (!m) return; if (m[2]) act(m[2], m[1]); else if (moves[f.key]) move([moves[f.key]]); }
  /* recorded invoices without their GST or QST in the tracker: nothing to do in a hurry, so they are folded, at the very foot */
  function untaxed() {
    var el = AP.$('files-taxes'), all = S.untaxed();
    if (!el.firstChild) el.innerHTML = '<button class="s4-button" data-variant="text" data-color="neutral" type="button" data-expand="files-taxes-list"></button><div class="s4-expand" id="files-taxes-list" hidden><div class="s4-expand-body"></div></div>';
    el.hidden = !all.length; el.firstChild.textContent = all.length + ' Recorded Without GST or QST';
    AP.draw(el.querySelector('.s4-expand-body'), h`<ul class="s4-list" data-style="segmented" aria-label="Recorded without GST or QST">${all.map(function (m) {
      var i = S.inv[m.invoice_id]; return h`<li><button class="s4-list-item" type="button" data-page-open="invoice" data-page-id="${i.id}"><span class="s4-list-content"><span class="s4-list-headline">${i.vendor}</span><span class="s4-list-supporting">${i.number}, ${m.text}</span></span></button></li>`;
    })}</ul>`);
    return all.length;
  }
  function render() {
    q.render();
    var none = !list().length, el = AP.$('files-finished'), past = foot() + untaxed();
    AP.$('files-split').toggleAttribute('data-alone', none && !past); AP.$('files-work').closest('.am-duo').hidden = none; el.hidden = !none;
    if (none) AP.draw(el, h`<div class="am-finish am-done"><div><h2 class="s4-display-small">No File Issues</h2><p>File names and folders match the tracker.</p></div></div>`);
    if (wanted && Date.now() - wantedAt > 8000) wanted = '';
    if (wanted && get(wanted)) { var k = wanted, a = document.activeElement; wanted = ''; q.select(k, q.visible() && (a === document.body || !!a.closest('#files-split, .s4-snackbar, .s4-snackbar-host, #undo'))); }
  }
  document.addEventListener('click', function (e) {
    var b = e.target.closest('button'); if (!b) return;
    if (b.id === 'files-copy') { copyClick = Date.now(); start(); }
    else if (b.dataset.place) act([b.dataset.place]);
    else if (b.id === 'files-folder') { var f = get(q.current); if (f && moves[f.key]) selectFolder(f); }
    else if (b.id === 'files-move') move(ready());
    else if (b.id === 'files-done') { if (Date.now() - copyClick > TWICE) settle('done'); }
    else if (b.id === 'files-bad') AP.askWrong(WRONG);
  });
  document.addEventListener('submit', function (e) { var f = e.target.closest('#' + WRONG + ' form'); if (f) { e.preventDefault(); settle('wrong', AP.draft.take(f.dataset.wrong)); } });
  AP.filesView = { list: list };
  AP.bar('files', function () { var n = list().length, done = S.doneToday(['FILE']); return { note: n ? AP.n(n, 'issue') + (done ? ', ' + done + ' done today' : '') : '', actions: h`${ready().length > 1 ? h`<button class="s4-button" data-variant="tonal" data-color="neutral" type="button" id="files-move" ${moving ? 'disabled' : ''}>${AP.icon('folder')}Move ${ready().length} PDFs</button>` : ''}${AP.exportButton}` }; });
  side = P.side(AP.$('files-side')); foot = AP.foot(AP.$('files-foot'), ['FILE'], ['move', 'rename']);
  q = AP.queue({ list: 'files-list', sections: sections, open: open, keys: { Enter: start, d: function () { settle('done'); }, x: function () { if (get(q.current)) AP.askWrong(WRONG); }, w: function () { if (get(q.current)) AP.askWrong(WRONG); }, u: undo } });
  AP.on('data', function () { render(); if (q.visible()) look(); else moves = {}; });
  AP.on('acts', function () { if (S.snap) render(); });
  AP.on('view', function (v) { if (v === 'files' && S.snap) { render(); look(); } });
})();
