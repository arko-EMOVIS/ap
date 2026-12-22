/* Purchase Orders: which POs need a person (too little left, wrong project, still a PR), and the whole story of each. */
(function () {
  var AP = window.AP, h = AP.h, S = AP.store, P = AP.proof, find = AP.$('orders-find'), q, last = null;
  function note(x) {
    var p = x.o;
    if (x.pr) return [AP.money(p.value, p.currency), p.to_convert ? 'to convert' : p.approved ? 'approved' : 'in approval'];
    if (p.left_after >= 0 && !p.usable) return [AP.money(p.value, p.currency), 'in approval'];
    var gap = S.short(p);
    return gap ? [AP.money(gap, p.currency), 'short', 'error'] : [AP.money(p.left_after, p.currency), p.lane === 'short' ? 'left, not enough' : 'left', p.lane === 'short' ? 'error' : ''];
  }
  function sections() {
    var hit = AP.matcher(find.value), all = S.orders().filter(function (x) { var p = x.o; return hit([x.no, p.vendor, p.owner, p.text, p.company].join(' ')); });
    return S.LANES.map(function (l) {
      return { title: l[1], items: all.filter(function (x) { return x.lane === l[0]; }).map(function (x) {
        var n = note(x); return { id: x.no, title: x.o.vendor || x.o.text, text: (x.pr ? 'PR ' : 'PO ') + x.no, amount: n[0], note: n[1], tone: n[2] };
      }) };
    });
  }
  q = AP.queue({ list: 'orders-list', sections: sections, open: function (id) {
    var el = AP.$('orders-work');
    AP.draw(el, id ? P.order(id) : find.value ? h`` : AP.empty('cart', 'No Purchase Orders', 'POs and PRs from the SAP exports show up here.'));
    if (last !== id) el.scrollTop = 0; last = id;
  }, none: function () { return find.value ? AP.empty('search', 'Nothing Found', 'Try another word.') : AP.empty('cart', 'Nothing Here', 'No PO or PR is in use.'); } });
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
