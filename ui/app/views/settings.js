/* Settings (AP_Design.md §5.10): a view, never a dialog. Categories on the left with a search across them, the
   category's settings on the right. Changes apply at once. P1 has Appearance and About; the rest come with their
   milestones. */
(function () {
  var CATS = [
    { id: 'appearance', icon: 'light-mode', label: 'Appearance' },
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

  AP.views.register('settings', { html: html, wire: wire });
})();
