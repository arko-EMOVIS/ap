/* Purchase Orders: which POs need a person (too little left, wrong project, still a PR), and the whole story of each. */
(function () {
  var AP = window.AP, h = AP.h, S = AP.store, P = AP.proof, find = AP.$('orders-find'), q, last = null;
  var LANE = { short: 'Insufficient', approval: 'Waiting for Approval' };
  function note(x) {
    var p = x.o;
    if (x.pr) return [AP.money(p.value, p.currency)];
    if (p.left_after >= 0 && !p.usable) return [AP.money(p.value, p.currency)];
    var gap = S.short(p);
    return gap ? [AP.money(gap, p.currency) + ' short'] : [AP.money(p.left_after, p.currency) + ' left'];
  }
  function covers(p) { var b = p.by_month; return b && b.covers ? AP.n(b.covers, 'more month') : ''; }
  function sections() {
    var hit = AP.matcher(find.value), all = S.orders().filter(function (x) { var p = x.o; return hit([x.no, p.vendor, p.owner, p.text, p.company].join(' ')); });
    return S.LANES.map(function (l) {
      return { title: LANE[l[0]] || l[1], items: all.filter(function (x) { return x.lane === l[0]; }).map(function (x) {
        var n = note(x); return { id: x.no, title: x.o.vendor || x.o.text, text: (x.pr ? 'PR ' : 'PO ') + x.no, amount: n[0], note: covers(x.o), bar: x.pr ? '' : P.mini(x.o) };
      }) };
    });
  }
  q = AP.queue({ list: 'orders-list', sections: sections, open: function (id) {
    var el = AP.$('orders-work');
    AP.draw(el, id ? P.order(id) : find.value ? h`` : AP.empty('cart', 'No Purchase Orders', 'POs and PRs from the SAP exports show up here.'));
    if (last !== id) el.scrollTop = 0; last = id;
  }, none: function () { return find.value ? AP.empty('search', 'No Results', 'Try a different search.') : AP.empty('cart', 'No Purchase Orders', 'No PO or PR is in use.'); } });
  AP.bar('orders', function () {
    var n = function (lane) { return S.orders().filter(function (x) { return x.lane === lane && (lane !== 'short' || P.asks(x.o)); }).length; }, a = n('short'), b = n('convert'), c = n('closed_wbs');
    return { note: [a ? a + (a === 1 ? ' needs' : ' need') + ' another PO' : '', c ? c + ' on a closed project' : '', b ? AP.n(b, 'PR') + ' to convert' : ''].filter(Boolean).join(', '), actions: AP.exportButton };
  });
  AP.ordersView = { ids: function () { return find.value.trim() ? q.order.slice() : null; } };
  find.addEventListener('input', function () { q.render(); });
  AP.on('data', q.render);

  /* the same PO as a page, over the screen you came from */
  var page = document.querySelector('[data-page="order"]'), at = null;
  function draw() { if (at && S.snap) AP.draw(AP.$('order-work'), P.order(at)); }
  page.addEventListener('s4-open', function (e) {
    if (e.target !== page) return; if (!e.detail.id) return e.preventDefault();
    at = e.detail.id; page.dataset.title = (S.pr[at] ? 'PR ' : 'PO ') + at; draw(); AP.$('order-work').scrollTop = 0;
  });
  AP.on('data', draw);
})();
