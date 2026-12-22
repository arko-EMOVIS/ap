/* Shared Invoices: one invoice, several people, each posting a GR for their part. One table says whose each line is, how
   much GR is in SAP and how much is left to post. */
(function () {
  var AP = window.AP, h = AP.h, S = AP.store, P = AP.proof, find = AP.$('shared-find'), q, last = null;
  var emailed = function (s) { var m = S.marks[s.key]; return m && m.status === 'emailed' ? m : null; };
  function get(id) { return S.snap.shared.filter(function (s) { return s.invoice_id === id; })[0]; }
  function group(p) { return /^\d{10}$/.test(p.group) ? 'PO ' + p.group : p.group; }
  function first(name) { return name.split(' ')[0]; }

  function sections() {
    var hit = AP.matcher(find.value), all = S.snap.shared.filter(function (s) {
      var i = S.inv[s.invoice_id]; return hit([i.vendor, i.number, s.period, s.shares.map(function (p) { return p.person + ' ' + p.group; }).join(' ')].join(' '));
    });
    function one(s) {
      var i = S.inv[s.invoice_id], o = S.owing(s), left = o.reduce(function (a, p) { return a + p.to_post; }, 0);
      return { id: s.invoice_id, title: i.vendor, text: s.period || i.number, amount: AP.money(s.total, s.currency), note: o.length ? AP.money(left, s.currency) + ' to post' : i.number };
    }
    var owing = all.filter(function (s) { return S.owing(s).length; });
    return [
      { title: 'GR Needed', items: owing.map(one) },
      { title: 'Every GR Is In', items: all.filter(function (s) { return !S.owing(s).length; }).map(one) }];
  }
  function state(p) { return p.to_post <= 0 ? ['GR Posted', 'success'] : emailed(p) ? ['Emailed ' + AP.when(AP.local(emailed(p).at).slice(0, 10), S.today), 'info'] : ['To Email', 'warning']; }

  /* one table for the whole invoice: each person, the lines that are theirs, what GR is in, what is left to post */
  function table(s) {
    var m = function (n) { return AP.money(n, s.currency); }, pdf = S.inv[s.invoice_id].file_id, sum = function (k) { return s.shares.reduce(function (a, p) { return a + p[k]; }, 0); };
    var order = s.shares.slice().sort(function (a, b) { return (b.to_post > 0) - (a.to_post > 0); });
    return h`<div class="s4-table-wrap am-split-table" data-layout="scroll"><table class="s4-table"><thead><tr><th scope="col">Person and Lines</th><th scope="col" class="am-po-col">PO</th><th scope="col" class="s4-num">Billed</th><th scope="col" class="s4-num">GR in SAP</th><th scope="col" class="s4-num">GR to Post</th><th scope="col"><span class="s4-visually-hidden">Copy</span></th></tr></thead>
      ${order.map(function (p) {
        var owes = p.to_post > 0, sent = emailed(p), notes = p.notes.length ? p.notes : p.short > 0 ? ['The PO is ' + m(p.short) + ' short for this GR.'] : [];
        return h`<tbody data-owes="${owes}"><tr class="am-owner"><th scope="rowgroup">${p.person}<small class="am-po-under">${p.pos.map(function (n) { return h`<span class="am-po">${AP.link('order', n, n)}</span>`; })}</small>${sent && owes ? h`<small>${state(p)[0]}</small>` : ''}</th><td class="am-po-col">${p.pos.map(function (n) { return h`<span class="am-po">${AP.link('order', n, n)}</span>`; })}</td><td class="s4-num">${m(p.billed)}</td>
          <td class="s4-num">${p.existing_gr ? m(p.existing_gr) : h`<span class="am-muted">None</span>`}</td>
          <td class="s4-num">${owes ? h`<b class="am-post">${m(p.to_post)}</b>` : h`<span class="am-posted">${AP.icon('check')}Posted</span>`}</td>
          <td class="am-row-act"><button class="s4-icon-button" type="button" data-share-copy="${p.key}" aria-label="Copy ${p.person}’s table" data-tooltip="Copy This Table">${AP.icon('copy')}</button></td></tr>
          ${p.lines.map(function (l) { return h`<tr class="am-part"><td>${l.item}${l.account || l.page ? h`<small>${[l.account, l.page ? 'page ' + l.page : ''].filter(Boolean).join(', ')}</small>` : ''}</td><td class="am-po-col"></td><td class="s4-num">${m(l.amount)}</td><td></td><td></td><td></td></tr>`; })}
          ${notes.map(function (n) { return h`<tr class="am-part"><td colspan="6"><p class="am-warn">${AP.icon('warning')}<span>${n}</span></p></td></tr>`; })}</tbody>`;
      })}
      <tfoot><tr><th scope="row">Total</th><td class="am-po-col"></td><td class="s4-num">${m(sum('billed'))}</td><td class="s4-num">${m(sum('existing_gr'))}</td><td class="s4-num">${m(sum('to_post'))}</td><td></td></tr></tfoot></table></div>`;
  }
  /* what goes into the email: a table Outlook keeps as a table, and tabs for everything else */
  function rows(s, p) {
    var i = S.inv[s.invoice_id], m = function (n) { return AP.money(n, s.currency); }, acc = p.lines.some(function (l) { return l.account; }), page = p.lines.some(function (l) { return l.page; });
    var pad = function (a, b) { return [a].concat(acc ? [''] : [], page ? [''] : [], [b]); };
    return { top: [['Vendor', i.vendor], ['Invoice', i.number + (s.period ? ', ' + s.period : '')], ['PO', p.pos.join(', ')]].concat(p.coding ? [['Coding', p.coding]] : []),
      head: ['Item'].concat(acc ? ['Account'] : [], page ? ['Page'] : [], ['Amount']),
      lines: p.lines.map(function (l) { return [l.item].concat(acc ? [l.account] : [], page ? [l.page || ''] : [], [m(l.amount)]); }),
      foot: [pad('Total', m(p.billed))].concat(p.existing_gr ? [pad('Existing GR', '-' + m(p.existing_gr))] : [], [pad('GR to Post', m(p.to_post))]) };
  }
  function mail(s, p) {
    var r = rows(s, p), n = r.head.length;
    function tr(cells, tag, bold) { return h`<tr>${cells.map(function (c, k) { var right = k === cells.length - 1 && k > 0; return tag === 'th' ? h`<th align="${right ? 'right' : 'left'}">${c}</th>` : h`<td align="${right ? 'right' : 'left'}">${bold ? h`<b>${c}</b>` : c}</td>`; })}</tr>`; }
    var html = h`<table border="1" cellspacing="0" cellpadding="5">${r.top.map(function (t) { return h`<tr><td><b>${t[0]}</b></td><td colspan="${n - 1}">${t[1]}</td></tr>`; })}${tr(r.head, 'th')}${r.lines.map(function (l) { return tr(l); })}${r.foot.map(function (l, k) { return tr(l, 'td', k === r.foot.length - 1); })}</table>`;
    return { html: String(html), text: r.top.concat([r.head], r.lines, r.foot).map(function (l) { return l.join('\t'); }).join('\n') };
  }

  function open(id) {
    var s = id && get(id), el = AP.$('shared-work');
    if (!s) return AP.draw(el, find.value ? h`` : AP.empty('people', 'No Shared Invoices', 'Invoices that several people post a GR for show up here.'));
    var i = S.inv[id], o = S.owing(s), left = o.reduce(function (a, p) { return a + p.to_post; }, 0);
    var had = document.activeElement && document.activeElement.closest('[data-share-copy]'), key = had && had.dataset.shareCopy;
    AP.draw(el, h`
      <header class="am-head"><div class="am-grow"><h2 class="s4-headline-small">${i.vendor}</h2><p class="am-muted">${P.under(i, s.shares.map(function (p) { return p.person; }).filter(function (n, k, a) { return n && a.indexOf(n) === k; }))}${s.period ? ', ' + s.period : ''}</p></div>${i.file_id ? h`<button class="s4-button" data-variant="tonal" data-color="neutral" type="button" data-page-open="pdf" data-page-id="${i.file_id}">${AP.icon('document')}View PDF</button>` : ''}</header>
      <section class="s4-pane" aria-label="Who posts what">
        <div class="am-line"><div class="am-hero am-grow"><b>${left > 0 ? AP.money(left, s.currency) : AP.money(s.total, s.currency)}</b><span>${left > 0 ? 'GR Still to Post, of ' + AP.money(s.total, s.currency) : 'Every GR Is In'}</span></div><span class="am-muted">${s.shares.length - o.length} of ${s.shares.length} GRs posted</span></div>
        ${table(s)}</section>`);
    if (key) { var back = Array.prototype.filter.call(el.querySelectorAll('[data-share-copy]'), function (b) { return b.dataset.shareCopy === key; })[0]; if (back) back.focus({ preventScroll: true }); }
    if (last !== id) el.scrollTop = 0; last = id;
  }
  document.addEventListener('click', function (e) {
    var b = e.target.closest('[data-share-copy]'), s = q && q.current && S.snap && get(q.current); if (!b || !s) return;
    var p = s.shares.filter(function (x) { return x.key === b.dataset.shareCopy; })[0], m = mail(s, p);
    S4.copy.write(m.text, { html: m.html }).then(function () { AP.say('Table for ' + p.person + ' copied.'); });
  });
  AP.sharedView = { mail: mail, ids: function () { return find.value.trim() ? q.order.slice() : null; }, open: function (id) { AP.go('shared'); find.value = ''; q.render(); q.select(id); } };
  q = AP.queue({ list: 'shared-list', sections: sections, open: open, none: function () { return find.value ? AP.empty('search', 'Nothing Found', 'Try another word.') : AP.empty('people', 'Nothing Here', 'No shared invoices right now.'); } });
  find.addEventListener('input', function () { q.render(); });
  AP.on('data', q.render);
})();
