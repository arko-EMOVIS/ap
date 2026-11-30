/* Settings (AP_Design.md §5.10): a view, never a dialog. Categories on the left with a search across them, the
   category's settings on the right. Changes apply at once. P1 has Appearance and About; the rest come with their
   milestones. */
(function () {
  var CATS = [
    { id: 'appearance', icon: 'light-mode', label: 'Appearance' },
    { id: 'folders', icon: 'folder', label: 'Folders' },
    { id: 'demofolder', icon: 'folder', label: 'Demo Folder' },
    { id: 'people', icon: 'people', label: 'People' },
    { id: 'about', icon: 'info', label: 'About' }
  ];
  var ABOUT_ROWS = [
    ['version', 'AP'], ['orion', 'Design Language'], ['pdfjs', 'PDF Viewer'],
    ['pywebview', 'Window (pywebview)'], ['pymupdf', 'PDF Library (PyMuPDF)'], ['python', 'Python']
  ];

  function html() {
    var cats = CATS.map(function (c, i) {
      return '<li role="none"><div class="s4-list-item" role="option" aria-selected="' + (i === 0) + '" data-value="' + c.id + '" data-split-open>' +
        '<span class="s4-list-leading"><span class="s4-icon" data-icon="' + c.icon + '"></span></span>' +
        '<span class="s4-list-content"><span class="s4-list-headline">' + c.label + '</span></span>' +
        '<span class="s4-list-trailing"><span class="s4-list-supporting" data-count></span></span></div></li>';
    }).join('');
    return '<div class="s4-split ap-settings" data-detail-title="Settings">' +
      '<section class="s4-split-pane ap-set-head" aria-label="Categories">' +
        '<div class="s4-search" role="search"><span class="s4-icon" data-icon="search"></span>' +
          '<input class="s4-search-input" type="search" placeholder="Search Settings" aria-label="Search settings" data-set-search></div>' +
        '<ul class="s4-list" role="listbox" aria-label="Categories" data-set-cats>' + cats + '</ul>' +
      '</section>' +
      '<section class="s4-split-pane" data-sticky aria-label="Settings pane" data-set-pane>' +
        '<div class="s4-row"><button class="s4-button" data-variant="text" type="button" data-split-back><span class="s4-icon" data-icon="back"></span>Settings</button></div>' +

        '<div class="ap-set-sec" data-cat="appearance">' +
          '<h2 class="s4-title-large">Appearance</h2>' +
          '<div class="ap-set-row" data-words="theme light dark system mode night"><div><b>Theme</b><p>System follows Windows: light by day, dark if Windows is dark.</p></div>' +
            '<div class="s4-button-group" data-connected data-select="single" data-theme-mode aria-label="Theme">' +
              '<button class="s4-button" type="button" value="system">System</button>' +
              '<button class="s4-button" type="button" value="light">Light</button>' +
              '<button class="s4-button" type="button" value="dark">Dark</button></div></div>' +
          '<div class="ap-set-row" data-words="contrast high medium standard readable accessibility"><div><b>Contrast</b><p>Higher contrast makes text and edges stronger.</p></div>' +
            '<div class="s4-button-group" data-connected data-select="single" data-theme-contrast aria-label="Contrast">' +
              '<button class="s4-button" type="button" value="0">Standard</button>' +
              '<button class="s4-button" type="button" value="0.5">Medium</button>' +
              '<button class="s4-button" type="button" value="1">High</button></div></div>' +
          '<div class="ap-set-row" data-words="colour color accent pink brand"><div><b>Accent</b><p>Emovis pink, the same as the bank rec app. It is fixed.</p></div>' +
            '<div><span class="s4-status">Emovis Pink</span></div></div>' +
        '</div>' +

        '<div class="ap-set-sec" data-cat="folders" hidden>' +
          '<h2 class="s4-title-large">Folders</h2>' +
          '<p class="ap-set-intro" data-folders-note>Where AP looks for invoices. Folder locations are set in local.toml for now.</p>' +
          '<div data-folders-body><p class="ap-set-intro">Looking for the folders…</p></div>' +
        '</div>' +

        '<div class="ap-set-sec" data-cat="demofolder" hidden>' +
          '<h2 class="s4-title-large">Demo Folder</h2>' +
          '<p class="ap-set-intro">Try AP end to end on a folder you pick. AP makes four folders in it: Inbox, Pending Invoices, Recorded Invoices and Paid Invoices. ' +
            'Put invoice PDFs in Inbox; adding, recording and paying an invoice moves its PDF to the next folder. Your own data is not touched, and a folder in live AP data is refused.</p>' +
          '<div class="ap-set-row" data-words="demo folder now showing mode my data current"><div><b>Now Showing</b><p data-df-now>…</p></div>' +
            '<div class="ap-set-ctl"><button class="s4-button" data-variant="text" type="button" data-df-mine hidden>Show My Data</button></div></div>' +
          '<div class="ap-set-row" data-words="demo folder set up make create pick inbox pending recorded paid"><div><b>Set Up a Demo Folder</b><p>Pick an empty folder (for example in Documents). Only the missing folders are made; nothing that is there is touched. Its database is kept in AP’s own folder on this laptop, not in the folder.</p></div>' +
            '<div class="ap-set-ctl"><label class="s4-switch"><input type="checkbox" role="switch" data-df-sample checked>' +
              '<span class="s4-switch-track"><span class="s4-switch-handle"></span></span>Fill With Sample Data</label>' +
              '<button class="s4-button" data-variant="tonal" type="button" data-df-setup><span class="s4-icon" data-icon="add"></span>Set Up a Demo Folder…</button></div></div>' +
          '<div class="ap-set-row" data-words="demo folder fill sample data emails sap exports match try"><div><b>Fill With Sample Data</b><p>Add five made-up emails to Inbox and today’s made-up SAP exports to the open demo folder. In a new folder (no invoices yet, no load yet) the exports are loaded too, so Match works at once; otherwise load them on SAP Data. Only new files are added; nothing that is there is changed.</p></div>' +
            '<div class="ap-set-ctl"><button class="s4-button" data-variant="text" type="button" data-df-fill disabled>Fill With Sample Data</button></div></div>' +
          '<div class="ap-set-row" data-words="demo folder open again reopen"><div><b>Open a Demo Folder</b><p>Go back to a demo folder set up before, with its invoices as you left them.</p></div>' +
            '<div class="ap-set-ctl"><button class="s4-button" data-variant="text" type="button" data-df-open>Open a Demo Folder…</button></div></div>' +
          '<h3 class="s4-title-small ap-set-sub">Recent Demo Folders</h3>' +
          '<div data-df-recent><p class="ap-set-intro">Looking for demo folders…</p></div>' +
        '</div>' +

        '<div class="ap-set-sec" data-cat="people" hidden>' +
          '<h2 class="s4-title-large">People</h2>' +
          '<p class="ap-set-intro">The Directory: who requests, approves and manages. Removing someone marks them Inactive; nothing is deleted.</p>' +
          '<div class="s4-row"><button class="s4-button" data-variant="tonal" type="button" data-expand="ap-person-form" data-person-new><span class="s4-icon" data-icon="add"></span>Add Person</button></div>' +
          '<div class="s4-expand" id="ap-person-form" data-variant="inset" hidden><form class="s4-expand-body" data-person-form novalidate>' +
            '<div class="s4-text-field"><input id="ap-p-name" data-pf="name" maxlength="100" autocomplete="off"><label for="ap-p-name">Name</label></div>' +
            '<div class="s4-text-field"><input id="ap-p-email" data-pf="email" maxlength="200" inputmode="email" autocomplete="off"><label for="ap-p-email">Email</label></div>' +
            '<div class="s4-text-field"><select id="ap-p-manager" data-pf="manager"></select><label for="ap-p-manager">Manager</label></div>' +
            '<div class="s4-text-field"><input id="ap-p-dept" data-pf="department" maxlength="100" list="ap-p-depts" autocomplete="off"><label for="ap-p-dept">Department</label><datalist id="ap-p-depts"></datalist></div>' +
            '<label class="s4-checkbox"><input type="checkbox" data-pf="active" checked><span class="s4-checkbox-box"></span>Active</label>' +
            '<p class="ap-edit-error" role="alert" data-person-error hidden></p>' +
            '<div class="s4-expand-actions"><button class="s4-button" data-variant="text" type="button" data-expand-close="cancel">Cancel</button>' +
            '<button class="s4-button" data-variant="tonal" type="submit" data-person-save>Save Person</button></div>' +
          '</form></div>' +
          '<div data-people-body><p class="ap-set-intro">Reading the Directory…</p></div>' +
        '</div>' +

        '<div class="ap-set-sec" data-cat="about" hidden>' +
          '<h2 class="s4-title-large">About</h2>' +
          '<div class="ap-set-row" data-words="version build about ap"><div><b>Versions</b><p>What this copy of AP is made of.</p></div>' +
            '<dl class="s4-dl" data-about>' + ABOUT_ROWS.map(function (r) {
              return '<div class="s4-dl-row"><dt>' + r[1] + '</dt><dd class="s4-num" data-about-key="' + r[0] + '">…</dd></div>';
            }).join('') + '</dl></div>' +
          '<div class="ap-set-row" data-words="credits licence license icons font solar inter pdf.js open source"><div><b>Credits</b><p>AP is built with these, under their licences.</p></div>' +
            '<ul class="ap-credits">' +
              '<li>Solar icons by 480 Design (CC BY 4.0)</li>' +
              '<li>Inter typeface by Rasmus Andersson (SIL Open Font License 1.1)</li>' +
              '<li>PDF.js by Mozilla (Apache License 2.0)</li>' +
              '<li>S4 Orion design language, on Material 3 and Material Color Utilities (Apache License 2.0)</li>' +
            '</ul></div>' +
          '<div class="ap-set-row" data-words="data made up mock preview"><div><b>Data</b><p>Where the numbers on screen come from.</p></div>' +
            '<p data-about-data>…</p></div>' +
        '</div>' +
        '<p class="ap-set-none" data-set-none hidden>No setting matches that. Try another word.</p>' +
      '</section></div>';
  }

  /* the real state of the database, in a sentence */
  function dataText(db) {
    if (!db || !db.present) return 'No database yet: run the tracker import (see STATUS).';
    var n = db.invoices, text = 'Database present: ' + n.toLocaleString() + (n === 1 ? ' invoice' : ' invoices') + '. ';
    text += db.last_import ? 'Last tracker import: ' + AP.invoices.dateText(db.last_import) + '.' : 'No tracker import yet.';
    if (db.notice) text += ' ' + db.notice;
    return text;
  }

  function wire(section) {
    var cats = section.querySelector('[data-set-cats]'), pane = section.querySelector('[data-set-pane]');
    var search = section.querySelector('[data-set-search]');
    function show(id) {
      pane.querySelectorAll('.ap-set-sec').forEach(function (s) { s.hidden = s.dataset.cat !== id; });
      cats.querySelectorAll('[role="option"]').forEach(function (o) { o.setAttribute('aria-selected', String(o.dataset.value === id)); });
    }
    cats.addEventListener('s4-change', function () {
      var o = cats.querySelector('[aria-selected="true"]'); if (!o) return;
      search.value = ''; filter(); show(o.dataset.value);
    });
    function filter() {
      var words = search.value.trim().toLowerCase().split(/\s+/).filter(Boolean), any = 0;
      pane.querySelectorAll('.ap-set-sec').forEach(function (sec) {
        var n = 0;
        sec.querySelectorAll('.ap-set-row').forEach(function (row) {
          var hay = (row.dataset.words + ' ' + row.textContent).toLowerCase();
          var ok = !words.length || words.every(function (w) { return hay.indexOf(w) >= 0; });
          row.hidden = !ok; if (ok) n++;
        });
        var o = cats.querySelector('[data-value="' + sec.dataset.cat + '"] [data-count]');
        if (o) o.textContent = words.length && n ? n + (n === 1 ? ' match' : ' matches') : '';
        var current = (cats.querySelector('[aria-selected="true"]') || {}).dataset;
        sec.hidden = words.length ? !n : sec.dataset.cat !== (current && current.value);
        any += n;
      });
      section.querySelector('[data-set-none]').hidden = !words.length || !!any;
    }
    search.addEventListener('input', filter);
    AP.settings = { show: function (id) { search.value = ''; filter(); show(id); } };
    /* ---------- Folders: Present or Missing, Show in Explorer, Create Missing Folders ---------- */
    var fbody = section.querySelector('[data-folders-body]');
    var esc = AP.esc;
    function statusWord(st) { return '<span class="s4-status" data-tone="' + (st === 'Missing' ? 'error' : 'success') + '">' + esc(st) + '</span>'; }
    function folderRow(title, sub, st, company, key, words) {
      return '<div class="ap-set-row" data-words="' + esc(words) + '"><div><b>' + esc(title) + '</b><p>' + esc(sub) + '</p></div>' +
        '<div class="ap-set-ctl">' + statusWord(st) + '<button class="s4-button" data-variant="text" type="button" data-folder-open data-company="' + esc(company) + '" data-key="' + esc(key) + '"' +
        (st === 'Missing' ? ' disabled' : '') + '>Show in Explorer</button></div></div>';
    }
    function drawFolders(f) {
      var html = folderRow('Sandbox Root', f.root, f.root_status, '', 'root', 'sandbox root folder explorer');
      f.companies.forEach(function (c) {
        html += '<h3 class="s4-title-small ap-set-sub">' + esc(c.label) + '</h3>';
        c.folders.forEach(function (x) { html += folderRow(x.name, x.path || x.relative, x.status, c.company, x.key, 'folder ' + c.company + ' ' + c.label + ' ' + x.name); });
      });
      var can = f.missing && f.root_status === 'Present';
      html += '<div class="ap-set-row" data-words="create missing folders make"><div><b>Create Missing Folders</b><p>' +
        (f.missing ? f.missing + (f.missing === 1 ? ' folder is' : ' folders are') + ' missing. Only missing ones are made, inside the sandbox root; nothing that exists is touched.' : 'Every folder is there.') +
        '</p></div><div class="ap-set-ctl"><button class="s4-button" data-variant="tonal" type="button" data-folders-create' + (can ? '' : ' disabled') + '>Create Missing Folders</button></div></div>';
      fbody.innerHTML = html; S4.init(fbody); filter();
      var note = section.querySelector('[data-folders-note]'); if (f.note) note.textContent = 'Where AP looks for invoices. ' + f.note;
    }
    function loadFolders() {
      AP.api.settings_folders().then(function (res) {
        if (AP.isError(res)) { fbody.innerHTML = AP.views.empty({ icon: 'folder', title: 'No Folders To Show', text: res.error.message }); S4.init(fbody); return; }
        drawFolders(res);
      });
    }
    fbody.addEventListener('click', function (e) {
      var open = e.target.closest('[data-folder-open]');
      if (open && !open.disabled) {
        AP.api.show_folder(open.dataset.company, open.dataset.key).then(function (r) { if (AP.isError(r)) S4.snackbar({ text: r.error.message }); });
      }
      var make = e.target.closest('[data-folders-create]');
      if (make && !make.disabled) {
        make.disabled = true;
        AP.api.create_missing_folders().then(function (r) {
          if (AP.isError(r)) { S4.snackbar({ text: r.error.message }); loadFolders(); return; }
          S4.snackbar({ text: r.made.length ? 'Made ' + r.made.length + (r.made.length === 1 ? ' folder' : ' folders') : 'No folders were missing' });
          drawFolders(r.folders);
        });
      }
    });

    /* ---------- People: the Directory ---------- */
    var pbody = section.querySelector('[data-people-body]'), pform = section.querySelector('[data-person-form]');
    var perr = pform.querySelector('[data-person-error]'), people = [], editing = null;
    function pf(name) { return pform.querySelector('[data-pf="' + name + '"]'); }
    function personRow(p) {
      var bits = [p.department, p.manager ? 'Reports to ' + p.manager : '', p.email].filter(Boolean).join(' · ');
      return '<div class="ap-set-row" data-words="' + esc(['person people directory', p.name, p.department, p.manager, p.email, p.active ? 'active' : 'inactive'].join(' ')) + '">' +
        '<div><b>' + esc(p.name) + '</b>' + (p.active ? '' : ' <span class="s4-status">Inactive</span>') + '<p>' + esc(bits || 'No details yet') + '</p></div>' +
        '<div class="ap-set-ctl"><button class="s4-button" data-variant="text" type="button" data-person-edit data-name="' + esc(p.name) + '">Edit</button>' +
        '<button class="s4-button" data-variant="text" type="button" data-person-active data-name="' + esc(p.name) + '" data-on="' + (p.active ? '0' : '1') + '">' + (p.active ? 'Remove' : 'Restore') + '</button></div></div>';
    }
    function fillManagers(except) {
      var sel = pf('manager'), keep = sel.value;
      sel.innerHTML = '<option value=""></option>' + people.filter(function (p) { return p.active && p.name !== except; }).map(function (p) {
        return '<option value="' + esc(p.name) + '">' + esc(p.name) + '</option>';
      }).join('');
      sel.value = keep;
    }
    function drawPeople(res) {
      people = res.people;
      pbody.innerHTML = people.length ? people.map(personRow).join('') : AP.views.empty({ icon: 'people', title: 'No People Yet', text: 'Add the people who request and manage invoices.' });
      S4.init(pbody);
      section.querySelector('#ap-p-depts').innerHTML = (res.departments || []).map(function (d) { return '<option value="' + esc(d) + '"></option>'; }).join('');
      fillManagers(editing); filter();
    }
    function loadPeople() {
      AP.api.people_list().then(function (res) {
        if (AP.isError(res)) { pbody.innerHTML = AP.views.empty({ icon: 'people', title: 'No Directory To Show', text: res.error.message }); S4.init(pbody); return; }
        drawPeople(res);
      });
    }
    function resetForm(p) {
      editing = p ? p.name : null; perr.hidden = true;
      fillManagers(editing);
      pf('name').value = p ? p.name : ''; pf('name').readOnly = !!p;
      pf('email').value = p && p.email || ''; pf('manager').value = p && p.manager || '';
      pf('department').value = p && p.department || ''; pf('active').checked = p ? p.active : true;
      pform.querySelector('[data-person-save]').textContent = p ? 'Save Changes' : 'Save Person';
    }
    function personFields(p) { return { email: p.email, manager: p.manager, department: p.department, active: p.active }; }
    function changePerson(name, changes, said, undo) {
      return AP.api.person_update(name, changes).then(function (r) {
        if (AP.isError(r)) { S4.snackbar({ text: r.error.message }); return r; }
        drawPeople(r);
        S4.snackbar(undo ? { text: said, action: 'Undo', onAction: function () { changePerson(name, undo, 'Change undone'); } } : { text: said });
        return r;
      });
    }
    section.querySelector('[data-person-new]').addEventListener('click', function () { resetForm(null); });
    pbody.addEventListener('click', function (e) {
      var name, p;
      var edit = e.target.closest('[data-person-edit]'), act = e.target.closest('[data-person-active]');
      if (edit) {
        name = edit.dataset.name; p = people.filter(function (x) { return x.name === name; })[0]; if (!p) return;
        resetForm(p); S4.expand.open('ap-person-form');
      }
      if (act) {
        name = act.dataset.name; p = people.filter(function (x) { return x.name === name; })[0]; if (!p) return;
        var on = act.dataset.on === '1';
        changePerson(name, { active: on }, name + (on ? ' restored' : ' marked inactive'), { active: !on });
      }
    });
    pform.addEventListener('submit', function (e) {
      e.preventDefault();
      var data = { email: pf('email').value, manager: pf('manager').value, department: pf('department').value, active: pf('active').checked };
      var before = editing && people.filter(function (x) { return x.name === editing; })[0];
      var call = editing ? AP.api.person_update(editing, data) : AP.api.person_add(Object.assign({ name: pf('name').value }, data));
      call.then(function (r) {
        if (AP.isError(r)) { perr.textContent = r.error.message; perr.hidden = false; return; }
        var was = editing; drawPeople(r); S4.expand.close('ap-person-form');
        S4.snackbar(was && before ? { text: 'Changes saved', action: 'Undo', onAction: function () { changePerson(was, personFields(before), 'Change undone'); } } : { text: 'Person added' });
      });
    });
    loadFolders(); loadPeople();
    AP.on('backend', function () { loadFolders(); loadPeople(); });

    /* ---------- Demo Folder: set up, open, recent, back to my data ---------- */
    var dfNow = section.querySelector('[data-df-now]'), dfRecent = section.querySelector('[data-df-recent]');
    var dfMine = section.querySelector('[data-df-mine]'), dfFill = section.querySelector('[data-df-fill]'), dfSample = section.querySelector('[data-df-sample]'), dfPath = null;
    function drawNow(info) {
      var mode = info.mode || (info.demo ? 'demo' : 'real');
      dfPath = info.folder ? info.folder.path : null;
      if (info.mock) dfNow.textContent = 'Browser preview: made-up data. Demo folders work in the AP window.';
      else if (mode === 'folder') dfNow.textContent = 'Demo Folder: ' + info.folder.name + ' (' + info.folder.path + ')';
      else if (mode === 'demo') dfNow.textContent = 'Demo data: made up, in a folder of its own.';
      else dfNow.textContent = 'My Data.';
      dfMine.hidden = !(mode === 'folder' || mode === 'demo');
      dfFill.disabled = !(mode === 'folder' && AP.backend === 'pywebview');
    }
    function drawRecent(res) {
      if (AP.isError(res)) { dfRecent.innerHTML = '<p class="ap-set-intro">' + esc(AP.backend === 'pywebview' ? res.error.message : 'Recent demo folders show in the AP window.') + '</p>'; return; }
      if (!res.folders.length) { dfRecent.innerHTML = '<p class="ap-set-intro">None yet. Set one up above.</p>'; return; }
      dfRecent.innerHTML = res.folders.map(function (f) {
        var here = f.path === dfPath;
        var when = f.last_opened ? 'Last opened ' + AP.invoices.dateText(f.last_opened.slice(0, 10)) : '';
        return '<div class="ap-set-row" data-words="' + esc('demo folder recent ' + f.name) + '"><div><b>' + esc(f.name) + '</b>' +
          (f.present ? '' : ' <span class="s4-status" data-tone="error">Missing</span>') + (here ? ' <span class="s4-status" data-tone="success">Open Now</span>' : '') +
          '<p>' + esc([f.path, when].filter(Boolean).join(' · ')) + '</p></div>' +
          '<div class="ap-set-ctl"><button class="s4-button" data-variant="text" type="button" data-df-reopen data-path="' + esc(f.path) + '"' + (f.present && !here ? '' : ' disabled') + '>Open</button></div></div>';
      }).join('');
      filter();
    }
    function loadDemoFolder() {
      AP.api.app_info().then(function (info) { if (!AP.isError(info)) drawNow(info); return AP.api.demo_folders_recent(); }).then(drawRecent);
    }
    dfRecent.addEventListener('click', function (e) {
      var b = e.target.closest('[data-df-reopen]'); if (b && !b.disabled) AP.demoFolder.open(b.dataset.path);
    });
    dfSample.checked = AP.demoFolder.sampleOn();
    dfSample.addEventListener('change', function () { AP.demoFolder.sampleOn(dfSample.checked); });
    dfFill.addEventListener('click', function () { dfFill.disabled = true; AP.demoFolder.fill().then(function () { dfFill.disabled = false; }); });
    section.querySelector('[data-df-setup]').addEventListener('click', function () { AP.demoFolder.setup(); });
    section.querySelector('[data-df-open]').addEventListener('click', function () { AP.demoFolder.open(); });
    dfMine.addEventListener('click', function () { AP.demoFolder.mine(); });
    loadDemoFolder();
    AP.on('backend', loadDemoFolder);

    function about() {
      AP.api.app_info().then(function (info) {
        if (AP.isError(info)) info = {};
        section.querySelectorAll('[data-about-key]').forEach(function (dd) {
          var v = info[dd.dataset.aboutKey]; dd.textContent = v == null ? 'Unknown' : String(v);
          if (dd.dataset.aboutKey === 'version' && info.build) dd.textContent += ' · ' + info.build;
        });
        var line = section.querySelector('[data-about-data]');
        if (info.mock) line.textContent = 'Browser preview: everything shown is made up. AP is not connected to Python here.';
        else if (info.demo) line.textContent = 'Demo: made-up data in a demo folder of its own. Your database and folders are not touched.';
        else line.textContent = dataText(info.database);
      });
    }
    about();
    AP.on('backend', about);
  }

  /* the demo folder's actions, for Settings and the File menu: Python checks the folder and switches; the page then
     reloads and reads app_info() again, as Show Demo Data does */
  var SAMPLE_KEY = 'ap-demo-sample';   /* the "Fill With Sample Data" switch, on unless the person turned it off */
  function sampleOn(value) {
    if (value === undefined) { try { return localStorage.getItem(SAMPLE_KEY) !== '0'; } catch (e) { return true; } }
    try { localStorage.setItem(SAMPLE_KEY, value ? '1' : '0'); } catch (e) { /* private mode */ }
    return !!value;
  }
  function say(text) { try { sessionStorage.setItem('ap-demo-folder-said', text); } catch (e) { /* private mode */ } }
  function sampleText(sample) { return sample ? (AP.isError(sample) ? sample.error.message : sample.message) : ''; }
  function intoFolder(call, made) {
    return call.then(function (r) {
      if (AP.isError(r)) { S4.snackbar({ text: r.error.message }); return; }
      if (!r.ok) return;   /* the folder dialog was closed */
      var n = (r.made || []).length;
      say(made ? 'Demo folder ready: ' + r.folder.name + (n ? ' (' + n + (n === 1 ? ' folder' : ' folders') + ' made)' : '') + '.' + (r.sample ? ' ' + sampleText(r.sample) : '') : 'Opened ' + r.folder.name);
      location.reload();
    });
  }
  AP.demoFolder = {
    sampleOn: sampleOn,
    setup: function (path) { return intoFolder(sampleOn() ? AP.api.demo_folder_setup(path || null, true) : AP.api.demo_folder_setup(path || null), true); },
    open: function (path) { return intoFolder(AP.api.demo_folder_open(path), false); },
    fill: function () {
      return AP.api.demo_folder_fill_sample().then(function (r) {
        if (AP.isError(r)) { S4.snackbar({ text: r.error.message }); return; }
        say(r.message); location.reload();   /* the Inbox and SAP Data read the new files */
      });
    },
    mine: function () {
      AP.api.set_demo(false).then(function (r) { if (AP.isError(r)) S4.snackbar({ text: r.error.message }); else location.reload(); });
    }
  };
  AP.ready.then(function () {
    var said = null;
    try { said = sessionStorage.getItem('ap-demo-folder-said'); sessionStorage.removeItem('ap-demo-folder-said'); } catch (e) { /* private mode */ }
    if (said) setTimeout(function () { S4.snackbar({ text: said }); }, 0);
  });
  AP.commandsFor('settings', [
    { id: 'file.demoSetup', label: 'Set Up a Demo Folder…', group: 'File', icon: 'folder', keywords: 'demo folder try test pick inbox pending recorded paid',
      enabled: function () { return AP.backend === 'pywebview'; }, run: function () { AP.demoFolder.setup(); } },
    { id: 'file.demoOpen', label: 'Open a Demo Folder…', group: 'File', keywords: 'demo folder reopen try test',
      enabled: function () { return AP.backend === 'pywebview'; }, run: function () { AP.demoFolder.open(); } },
    { id: 'file.demoFill', label: 'Fill With Sample Data', group: 'File', keywords: 'demo folder sample data emails sap exports fill try test',
      enabled: function () { return AP.backend === 'pywebview' && AP.mode === 'folder'; }, run: function () { AP.demoFolder.fill(); } }
  ]);

  AP.views.register('settings', { html: html, wire: wire });
})();
