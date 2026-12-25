/* The search in the title bar (Ctrl+F): invoices, POs, PRs, GRs, vendors and people, from any screen, paid ones too.
   It only finds things. What AP can do is in the menus and the command list (Ctrl+K). */
(function () {
  var AP = window.AP, h = AP.h, S = AP.store, box = AP.$('search-box'), panel = AP.$('search-results'), hits = [], at = 0;
  var STAGE = { to_pay: 'Recorded', paid: 'Paid', na: 'Not Tracked' };

  function open(on) {
    if (on === !panel.hidden) return;
    panel.hidden = !on; box.setAttribute('aria-expanded', String(on));
    if (!on) box.removeAttribute('aria-activedescendant');
  }
  function digits(q) { return (q.match(/\d/g) || []).length; }
  function find(q) {
    var hit = AP.matcher(q), groups = [], isOpen = function (i) { return S.OPEN.indexOf(i.stage) >= 0 ? 0 : 1; };
    var inv = S.snap.invoices.filter(function (i) { return hit([i.vendor, i.number, i.requestor, i.prpo, i.description, i.vendor_id, i.company, AP.plain(i.amount), AP.money(i.amount, i.currency)].join(' ')); })
      .sort(function (a, b) { return isOpen(a) - isOpen(b) || String(b.received || '').localeCompare(String(a.received || '')); });
    groups.push(['Invoices', inv, 8, function (i) {
      return { title: i.vendor + ' ' + i.number, text: [i.received ? 'Received ' + AP.date(i.received) : 'No date', i.stage === 'paid' ? 'paid ' + AP.date(i.payment_date) : i.next_step || S.STAGE[i.stage]].join(', '), amount: S.amount(i), tag: STAGE[i.stage] || 'Pending', run: function () { AP.open('invoice', i.id); } };
    }]);
    var orders = S.orders().filter(function (x) { return hit([x.pr ? 'PR' : 'PO', x.no, x.o.vendor, x.o.text, x.o.owner].join(' ')); });
    groups.push(['Purchase Orders', orders, 5, function (x) {
      return { title: (x.pr ? 'PR ' : 'PO ') + x.no, text: [x.o.vendor, x.o.text].filter(Boolean).join(', '), amount: AP.money(x.o.value, x.o.currency), run: function () { AP.open('order', x.no); } };
    }]);
    if (digits(q) >= 3) {
      var grs = [];
      S.snap.pos.forEach(function (p) { p.grs.forEach(function (g) { if (hit('GR ' + g.doc + ' ' + g.reference)) grs.push([g, p]); }); });
      groups.push(['GRs', grs, 4, function (x) { return { title: 'GR ' + x[0].doc, text: 'On PO ' + x[1].number + ', ' + x[1].vendor, amount: AP.money(x[0].amount, x[0].currency), run: function () { AP.open('order', x[1].number); } }; }]);
    }
    /* a vendor or a person fills the search: their invoices are what a person came for */
    [['Vendors', 'vendor'], ['People', 'requestor']].forEach(function (g) {
      var by = {};
      S.snap.invoices.forEach(function (i) { var n = i[g[1]]; if (!n || !hit(n) || n.toLowerCase() === q.trim().toLowerCase()) return; by[n] = by[n] || [0, 0]; by[n][0]++; if (!isOpen(i)) by[n][1]++; });
      groups.push([g[0], Object.keys(by).sort(function (a, b) { return by[b][1] - by[a][1]; }), 4, function (n) { return { title: n, text: AP.n(by[n][0], 'invoice') + ', ' + by[n][1] + ' open', run: function () { box.value = n; draw(); box.focus(); }, stay: true }; }]);
    });
    return groups;
  }
  function draw() {
    var q = box.value; hits = []; at = 0;
    if (q.trim().length < 2 || !S.snap) return open(false);
    var parts = find(q).filter(function (g) { return g[1].length; }).map(function (g) {
      var more = g[1].length - g[2];
      return h`<div role="group" aria-label="${g[0]}"><p class="am-hits">${g[0]}${more > 0 ? h`<span>${g[2]} of ${g[1].length.toLocaleString('en-US')}, type more to narrow it</span>` : ''}</p>${g[1].slice(0, g[2]).map(function (x) {
        var r = g[3](x), n = hits.push(r) - 1;
        return h`<button class="am-hit" type="button" role="option" tabindex="-1" id="hit-${n}" data-hit="${n}" aria-selected="${n === 0}"><span><b>${r.title}</b><small>${r.text}</small></span><span class="s4-num">${r.amount || ''}</span>${r.tag ? AP.status(r.tag) : h`<span></span>`}</button>`;
      })}</div>`;
    });
    AP.draw(panel, parts.length ? h`${parts}` : h`<p class="am-none">Nothing found for “${q.trim()}”</p>`);
    panel.scrollTop = 0; open(true); aim(0);
  }
  function aim(n) {
    if (!hits.length) return box.removeAttribute('aria-activedescendant');
    at = (n + hits.length) % hits.length;
    panel.querySelectorAll('[data-hit]').forEach(function (b) { b.setAttribute('aria-selected', String(+b.dataset.hit === at)); });
    box.setAttribute('aria-activedescendant', 'hit-' + at); AP.reveal(AP.$('hit-' + at));
  }
  function run(n) { var r = hits[n]; if (!r) return; if (!r.stay) { open(false); box.blur(); } r.run(); }

  box.addEventListener('input', draw);
  box.addEventListener('focus', function () { box.select(); draw(); });
  box.addEventListener('keydown', function (e) {
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); if (panel.hidden) draw(); else aim(at + (e.key === 'ArrowDown' ? 1 : -1)); }
    else if (e.key === 'Enter') { e.preventDefault(); if (!panel.hidden) run(at); }
    else if (e.key === 'Escape') { e.preventDefault(); box.blur(); }
  });
  panel.addEventListener('mousedown', function (e) { e.preventDefault(); });      /* the cursor stays in the field */
  panel.addEventListener('click', function (e) { var b = e.target.closest('[data-hit]'); if (b) run(+b.dataset.hit); });
  document.addEventListener('mousedown', function (e) { if (!panel.hidden && !e.target.closest('#search, #search-results')) open(false); });
  box.addEventListener('blur', function () { open(false); if (document.hasFocus()) box.value = ''; });      /* kept while the person looks at another window */
  AP.on('data', function () { if (!panel.hidden) draw(); });

  AP.search = {
    focus: function () { box.focus(); },
    /* show what a name or number finds, from a link on a screen */
    show: function (q) { box.focus(); box.value = q; draw(); }
  };
})();
