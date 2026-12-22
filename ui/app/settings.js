/* Settings: the folder, the look, made-up data, and the keys. Everything saves as it changes. */
(function () {
  var AP = window.AP, h = AP.h, S = AP.store;
  var KEYS = [['Next or Previous', ['↑', '↓']], ['Copy and Go to the Cell', ['Enter']], ['Done', ['D']], ['Wrong', ['W']], ['Undo', ['U']], ['Search Everything', ['Ctrl', 'K']], ['Refresh', ['F5']], ['Find an Invoice', ['Ctrl', 'F']], ['Back', ['Alt', '←']]];
  function render() {
    var s = S.setup || {}, i = S.info, mode = S4.theme().mode || 'system';
    /* what is inside the folder is named from the folder */
    var short = function (p) { return p && s.folder && p.indexOf(s.folder) === 0 ? p.slice(s.folder.length + 1) : p; };
    AP.draw(AP.$('settings'), h`
      <section class="s4-pane" aria-label="Folder"><h2 class="s4-pane-title">Accounts Payable Folder</h2>
        <p class="am-path">${s.folder || 'No folder yet'}</p>
        <dl class="s4-dl"><div class="s4-dl-row"><dt>Tracker</dt><dd>${short(s.tracker) || 'Not found'}</dd></div><div class="s4-dl-row"><dt>SAP Exports</dt><dd>${short(s.exports) || 'Not found'}</dd></div><div class="s4-dl-row"><dt>Claude’s Results</dt><dd>${short(s.results) || 'No run yet'}</dd></div></dl>
        ${(s.problems || []).map(function (p) { return h`<p class="am-warn">${AP.icon('warning')}<span>${p}</span></p>`; })}
        <div class="s4-row"><button class="s4-button" data-variant="tonal" data-color="neutral" type="button" data-choose>Choose Folder</button></div></section>
      <section class="s4-pane" aria-label="Look"><h2 class="s4-pane-title">Look</h2>
        <div class="s4-button-group" id="mode" data-theme-mode data-connected data-select="single" data-fit="content" aria-label="Mode">${[['light', 'Light'], ['dark', 'Dark'], ['system', 'Same as Windows']].map(function (m) { return h`<button class="s4-button" type="button" value="${m[0]}" aria-pressed="${m[0] === mode}">${m[1]}</button>`; })}</div></section>
      <section class="s4-pane" aria-label="Reminders" id="settings-reminders" hidden></section>
      <section class="s4-pane" aria-label="Keys"><h2 class="s4-pane-title">Keys</h2><dl class="am-keys">${KEYS.map(function (k) { return h`<div><dt>${k[0]}</dt><dd>${k[1].map(function (x) { return h`<kbd class="s4-kbd">${x}</kbd>`; })}</dd></div>`; })}</dl></section>
      <section class="s4-pane" aria-label="Made-up data"><div class="am-line"><div class="am-grow"><h2 class="s4-pane-title">Made-Up Data</h2><p class="am-muted">Try AP or show it to someone without real invoices.</p></div><label class="s4-switch"><input type="checkbox" role="switch" id="demo" ${i.demo ? h`checked` : ''} aria-label="Use made-up data"><span class="s4-switch-track"><span class="s4-switch-handle"></span></span></label></div></section>
      <p class="am-muted am-about">AP ${i.version || ''}${i.build ? ', build ' + i.build : ''}. Drawn in Orion ${i.orion || ''}. Solar icons by 480 Design (CC BY 4.0).</p>`);
    AP.remindersView.settings();
  }
  AP.choose = function () {
    return AP.api.choose_folder().then(function (r) {
      if (AP.isError(r)) return AP.say(r.error.message);
      if (r.cancelled) return;
      r.refused = !r.ready; S.setup = r; render();
      if (r.ready) { S.snap = null; S.phase = 'loading'; AP.emit('state'); return S.load(); }
      if (S.phase === 'first-run') AP.emit('state'); else AP.say(r.problems[0] || 'That folder does not have what AP needs.');
    });
  };
  document.addEventListener('click', function (e) {
    if (e.target.closest('[data-choose]')) AP.choose();
  });
  document.addEventListener('change', function (e) {
    if (e.target.id !== 'demo') return;
    AP.api.set_demo(e.target.checked).then(function (r) { if (AP.isError(r)) { e.target.checked = !e.target.checked; AP.say(r.error.message); } else location.reload(); });
  });
  AP.on('state', render);
})();
