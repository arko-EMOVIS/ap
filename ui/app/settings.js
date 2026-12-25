/* Settings: a list of categories, one open. Everything saves as it changes. A screen adds its own category with
   AP.settings.add({ id, label, icon, draw(el) }); draw is called when it opens and may be called again. */
(function () {
  var AP = window.AP, h = AP.h, S = AP.store, root = AP.$('settings'), tabs = [], now = 'look';
  var SIZES = [90, 100, 110, 125, 150];

  /* ---------- text size (Windows' own zoom of the page, set by Python) and contrast ---------- */
  AP.look = {
    zoom: function () { return S.info.zoom || 100; },
    set: function (z) {
      S.info.zoom = z; AP.emit('look');
      AP.api.set_zoom(z).then(function (r) { if (AP.isError(r)) AP.say(r.error.message); else if (!r.native) AP.say('Windows did not change the text size. Start AP again to see it.'); });
    },
    step: function (d) { var k = SIZES.indexOf(AP.look.zoom()); AP.look.set(SIZES[Math.max(0, Math.min(SIZES.length - 1, (k < 0 ? 1 : k) + d))]); }
  };
  document.addEventListener('keydown', function (e) {
    if (!(e.ctrlKey || e.metaKey) || e.altKey || !S.setup) return;
    if (S4.pages.current(AP.app()) === 'pdf' || (e.target.closest && e.target.closest('.am-pdf'))) return;   /* the viewer's own keys */
    var d = e.key === '+' || e.key === '=' ? 1 : e.key === '-' ? -1 : e.key === '0' ? 0 : null;
    if (d === null) return;
    e.preventDefault(); if (d) AP.look.step(d); else AP.look.set(100);
  });

  function choice(id, label, text, options, value) {
    return h`<div class="am-line"><div class="am-grow"><b>${label}</b>${text ? h`<p class="am-muted">${text}</p>` : ''}</div>
      <div class="s4-button-group" id="${id}" data-connected data-select="single" data-fit="content" aria-label="${label}">${options.map(function (o) { return h`<button class="s4-button" type="button" value="${o[0]}" aria-pressed="${String(o[0]) === String(value)}">${o[1]}</button>`; })}</div></div>`;
  }
  function look(el) {
    var t = S4.theme();
    AP.draw(el, h`<section class="s4-pane" aria-label="Appearance"><h2 class="s4-pane-title">Appearance</h2>
      ${choice('look-zoom', 'Text Size', 'Scales the whole window. Shortcut: Ctrl and + or -.', SIZES.map(function (z) { return [z, z + '%']; }), AP.look.zoom())}
      ${choice('look-contrast', 'Contrast', 'Darker small text and stronger edges.', [[0, 'Standard'], [0.5, 'Higher'], [1, 'Highest']], t.contrast || 0)}
      ${choice('look-mode', 'Theme', 'Light, dark or the Windows setting.', [['light', 'Light'], ['dark', 'Dark'], ['system', 'Same as Windows']], t.mode || 'system')}</section>`);
  }
  root.addEventListener('click', function (e) {
    var b = e.target.closest('[id^="look-"] [value]'); if (!b) return;
    var id = b.parentElement.id;
    if (id === 'look-zoom') AP.look.set(+b.value);
    else if (id === 'look-contrast') S4.theme({ contrast: +b.value });
    else S4.theme({ mode: b.value });
  });
  /* changed from a menu or a key: show it here too, without drawing the buttons again (their fill moves by itself) */
  AP.on('look', function () {
    [['look-zoom', AP.look.zoom()], ['look-mode', S4.theme().mode || 'system']].forEach(function (x) {
      var g = AP.$(x[0]); if (g) g.querySelectorAll('[value]').forEach(function (b) { b.setAttribute('aria-pressed', String(b.value === String(x[1]))); });
    });
  });

  /* ---------- the others ---------- */
  function folder(el) {
    var s = S.setup || {}, mail = AP.newView.folder(), short = function (p) { return p && s.folder && p.indexOf(s.folder) === 0 ? p.slice(s.folder.length + 1) : p; };
    AP.draw(el, h`<section class="s4-pane" aria-label="Folder"><h2 class="s4-pane-title">Accounts Payable Folder</h2>
      <p class="am-path">${s.folder || 'Not set'}</p>
      <dl class="s4-dl"><div class="s4-dl-row"><dt>Tracker</dt><dd>${short(s.tracker) || 'Not found'}</dd></div><div class="s4-dl-row"><dt>SAP Exports</dt><dd>${short(s.exports) || 'Not found'}</dd></div><div class="s4-dl-row"><dt>Claude’s Results</dt><dd>${short(s.results) || 'No run yet'}</dd></div></dl>
      ${(s.problems || []).map(function (p) { return h`<p class="am-warn">${AP.icon('warning')}<span>${p}</span></p>`; })}
      <div class="s4-row"><button class="s4-button" data-variant="tonal" data-color="neutral" type="button" data-choose>Choose Folder</button></div></section>
      ${mail ? h`<section class="s4-pane" aria-label="Email Folder"><h2 class="s4-pane-title">Email Folder</h2><p class="am-path">${mail.folder || 'Not set'}</p>${mail.folder && !mail.found ? h`<p class="am-warn">${AP.icon('warning')}<span>The folder was not found.</span></p>` : ''}
      <div class="s4-row"><button class="s4-button" data-variant="tonal" data-color="neutral" type="button" data-choose-emails>Choose Folder</button></div></section>` : ''}`);
  }
  var KEYS = [['Next or Previous Item', ['↑', '↓']], ['Copy and Go to Cell', ['Enter']], ['Done', ['D']], ['Dismiss', ['X']], ['Undo', ['Ctrl', 'Z']], ['Search', ['Ctrl', 'F']], ['All Commands', ['Ctrl', 'K']], ['Export to Excel', ['Ctrl', 'E']], ['Go to Screen', ['Ctrl', '1 to 8']], ['Text Size', ['Ctrl', '+ or -']], ['Refresh', ['F5']], ['Back', ['Alt', '←']]];
  function keys(el) {
    AP.draw(el, h`<section class="s4-pane" aria-label="Keyboard Shortcuts"><h2 class="s4-pane-title">Keyboard Shortcuts</h2><dl class="am-keys">${KEYS.map(function (k) { return h`<div><dt>${k[0]}</dt><dd>${k[1].map(function (x) { return h`<kbd class="s4-kbd">${x}</kbd>`; })}</dd></div>`; })}</dl></section>`);
  }
  function about(el) {
    var i = S.info;
    AP.draw(el, h`<section class="s4-pane" aria-label="Sample Data"><div class="am-line"><div class="am-grow"><h2 class="s4-pane-title">Sample Data</h2><p class="am-muted">Explore AP without real invoices.</p></div><label class="s4-switch"><input type="checkbox" role="switch" id="demo" ${i.demo ? h`checked` : ''} aria-label="Use sample data"><span class="s4-switch-track"><span class="s4-switch-handle"></span></span></label></div></section>
      <p class="am-muted am-about">AP ${i.version || ''}${i.build ? ', build ' + i.build : ''}. Drawn in Orion ${i.orion || ''}. Solar icons by 480 Design (CC BY 4.0).</p>`);
  }

  function render(fresh) {
    AP.draw(root, h`<ul class="s4-list am-queue am-settings-list" data-style="segmented" role="listbox" aria-label="Settings">${tabs.map(function (t) { return h`<li role="presentation"><button class="s4-list-item" type="button" role="option" data-tab="${t.id}" aria-selected="${t.id === now}">${AP.icon(t.icon)}<span class="s4-list-content"><span class="s4-list-headline">${t.label}</span></span></button></li>`; })}</ul><div class="am-settings-open s4-stack" id="settings-open"></div>`);
    var open = AP.$('settings-open'), tab = tabs.filter(function (t) { return t.id === now; })[0];
    if (fresh || !open.firstChild) { open._apHtml = null; open.textContent = ''; }
    if (tab) tab.draw(open);
  }
  AP.settings = {
    /* before: the id of the category it goes in front of */
    add: function (tab, before) { var k = tabs.findIndex(function (t) { return t.id === before; }); tabs.splice(k < 0 ? tabs.length : k, 0, tab); render(true); },
    show: function (id) { now = id; render(true); AP.go('settings'); },
    /* a category's own data changed */
    redraw: function (id) { if (id === now) render(); }
  };
  root.addEventListener('click', function (e) { var b = e.target.closest('[data-tab]'); if (b && b.dataset.tab !== now) { now = b.dataset.tab; render(true); AP.$('settings').querySelector('[data-tab="' + now + '"]').focus({ preventScroll: true }); } });
  [['look', 'Appearance', 'light-mode', look], ['folder', 'Folder', 'folder', folder], ['keys', 'Shortcuts', 'list', keys], ['about', 'About', 'info', about]].forEach(function (t) { AP.settings.add({ id: t[0], label: t[1], icon: t[2], draw: t[3] }); });

  AP.choose = function () {
    return AP.api.choose_folder().then(function (r) {
      if (AP.isError(r)) return AP.say(r.error.message);
      if (r.cancelled) return;
      r.refused = !r.ready; S.setup = r; AP.settings.redraw('folder');
      if (r.ready) { S.snap = null; S.phase = 'loading'; AP.emit('state'); return S.load(); }
      if (S.phase === 'first-run') AP.emit('state'); else AP.say(r.problems[0] || 'That folder does not contain the AP files.');
    });
  };
  document.addEventListener('click', function (e) { if (e.target.closest('[data-choose]')) AP.choose(); });
  document.addEventListener('change', function (e) {
    if (e.target.id !== 'demo') return;
    AP.api.set_demo(e.target.checked).then(function (r) { if (AP.isError(r)) { e.target.checked = !e.target.checked; AP.say(r.error.message); } else location.reload(); });
  });
  AP.on('new', function () { AP.settings.redraw('folder'); });
  var painted = false;
  AP.on('state', function () { if (!painted && S.info.version) { painted = true; render(true); } else { AP.settings.redraw('folder'); AP.settings.redraw('about'); } });
})();
