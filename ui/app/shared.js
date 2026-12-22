/* Shared Invoices: one invoice, several people, each posting a GR for their part. Pick a person, copy their table into an
   email, mark it emailed. The invoice is drawn as one bar split between the people: solid is posted, pale is still to post. */
(function () {
  var AP = window.AP, h = AP.h, S = AP.store, P = AP.proof, find = AP.$('shared-find'), q, who = {}, last = null;
  var emailed = function (s) { var m = S.marks[s.key]; return m && m.status === 'emailed' ? m : null; };
  function get(id) { return S.snap.shared.filter(function (s) { return s.invoice_id === id; })[0]; }
  function group(p) { return /^\d{10}$/.test(p.group) ? 'PO ' + p.group : p.group; }
  function first(name) { return name.split(' ')[0]; }

  function sections() {
    var hit = AP.matcher(find.value), all = S.snap.shared.filter(function (s) {
      var i = S.inv[s.invoice_id]; return hit([i.vendor, i.number, s.period, s.shares.map(function (p) { return p.person + ' ' + p.group; }).join(' ')].join(' '));
    });
    function one(s) {
      var i = S.inv[s.invoice_id], o = S.owing(s), who = S.people(s), m = o.filter(emailed).length;
      return { id: s.invoice_id, title: i.vendor, text: s.period || i.number, amount: AP.money(s.total, s.currency), note: !o.length ? i.number : who.length > 1 ? who.length + ' people left' + (m ? ', ' + m + ' emailed' : '') : first(o[0].person) + (m ? ' was emailed' : ' is left') };
    }
    var owing = all.filter(function (s) { return S.owing(s).length; });
    return [
      { title: 'To Email', items: owing.filter(function (s) { return S.owing(s).some(function (p) { return !emailed(p); }); }).map(one) },
      { title: 'Emailed, Waiting', items: owing.filter(function (s) { return S.owing(s).every(emailed); }).map(one) },
      { title: 'Every GR Is In', items: all.filter(function (s) { return !S.owing(s).length; }).map(one) }];
  }
  function person(s) { return s.shares.filter(function (p) { return p.key === who[s.invoice_id]; })[0] || S.owing(s).filter(function (p) { return !emailed(p); })[0] || S.owing(s)[0] || s.shares[0]; }
  function state(p) { return p.to_post <= 0 ? ['GR Posted', 'success'] : emailed(p) ? ['Emailed ' + AP.when(AP.local(emailed(p).at).slice(0, 10), S.today), 'info'] : ['To Email', 'warning']; }

  /* the split: each person's piece of the invoice; press one to open it */
  function split(s, me) {
    var many = s.shares.length > 14, times = {}; s.shares.forEach(function (p) { times[p.person] = (times[p.person] || 0) + 1; });
    return h`<div class="am-share" role="group" aria-label="Who owes what" data-many="${many}">${s.shares.map(function (p) {
      /* someone with two parts: the part's own name tells them apart */
      var short = p.person.split(' ').map(function (w) { return w[0]; }).slice(0, 2).join(''), twice = times[p.person] > 1, said = p.person + (twice ? ', ' + group(p) : '');
      var part = p.billed ? Math.min(1, p.existing_gr / p.billed) : 1;
      return h`<button type="button" class="am-slice" data-share="${p.key}" aria-pressed="${p === me}" data-most="${part >= 0.5 ? 'posted' : 'left'}" style="flex-grow: ${Math.max(p.billed, 0.01)}; --am-part: ${part.toFixed(3)}" data-twice="${twice}" aria-label="${said}, ${AP.money(p.billed, s.currency)}, ${state(p)[0]}" data-tooltip="${said}, ${AP.money(p.billed, s.currency)}">
        <span class="am-slice-name">${first(p.person)}</span><span class="am-slice-short">${short}${twice ? ', ' + group(p) : ''}</span></button>`;
    })}</div>`;
  }
  function table(s, p) {
    var m = function (n) { return AP.money(n, s.currency); }, page = p.lines.some(function (l) { return l.page; });
    return h`<div class="s4-table-wrap am-table" data-layout="scroll"><table class="s4-table"><thead><tr><th scope="col">${p.lines.some(function (l) { return l.account; }) ? 'Item, Account' : 'Item'}</th>${page ? h`<th scope="col">Page</th>` : ''}<th scope="col" class="s4-num">Amount</th></tr></thead><tbody>
      ${p.lines.map(function (l) { return h`<tr><td>${l.item}${l.account ? h`<small class="am-account">${l.account}</small>` : ''}</td>${page ? h`<td>${l.page || ''}</td>` : ''}<td class="s4-num">${m(l.amount)}</td></tr>`; })}</tbody>
      <tfoot>${[['Total', p.billed], p.grs.length || p.existing_gr ? ['Existing GR', -p.existing_gr] : null].filter(Boolean).map(function (r) { return h`<tr><th scope="row" colspan="${1 + page}">${r[0]}</th><td class="s4-num">${r[1] < 0 ? '−' + m(-r[1]) : m(r[1])}</td></tr>`; })}
        <tr class="am-topost" data-on="${p.to_post > 0}"><th scope="row" colspan="${1 + page}">GR to Post</th><td class="s4-num">${m(p.to_post)}</td></tr></tfoot></table></div>`;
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
    if (!s) return AP.draw(el, AP.empty('people', 'No Shared Invoices', 'Invoices that several people post a GR for show up here.'));
    var i = S.inv[id], me = person(s), o = S.owing(s), left = o.reduce(function (a, p) { return a + p.to_post; }, 0), st = state(me), others = S.owing(s).filter(function (p) { return p !== me; });
    var elsewhere = S.snap.shared.filter(function (x) { return x !== s && S.owing(x).some(function (p) { return p.person === me.person; }); });
    var had = document.activeElement && document.activeElement.closest('[data-share]'), key = had && had.dataset.share, cls = had && had.className;
    AP.draw(el, h`
      <header class="am-head"><div class="am-grow"><h2 class="s4-headline-small">${i.vendor}</h2><p class="am-muted">${P.under(i, s.shares.map(function (p) { return p.person; }).filter(function (n, k, a) { return n && a.indexOf(n) === k; }))}${s.period ? ', ' + s.period : ''}</p></div>${i.file_id ? h`<button class="s4-button" data-variant="tonal" data-color="neutral" type="button" data-page-open="pdf" data-page-id="${i.file_id}">${AP.icon('document')}View PDF</button>` : ''}</header>
      <section class="s4-pane" aria-label="The split">
        <div class="am-line"><div class="am-hero am-grow"><b>${left > 0 ? AP.money(left, s.currency) : AP.money(s.total, s.currency)}</b><span>${left > 0 ? 'GR Still to Post, of ' + AP.money(s.total, s.currency) : 'Every GR Is In'}</span></div><span class="am-muted">${s.shares.length - o.length} of ${s.shares.length} GRs posted</span></div>
        ${split(s, me)}</section>
      <div class="am-shared">
        <ul class="s4-list am-people" data-style="segmented" aria-label="People">${s.shares.map(function (p) {
          var t = state(p); return h`<li><button class="s4-list-item am-person" type="button" data-share="${p.key}" aria-pressed="${p === me}"><span class="s4-list-content"><span class="s4-list-headline">${p.person}</span><span class="s4-list-supporting">${group(p)}</span></span><span class="s4-list-trailing"><span class="s4-list-amount">${AP.money(p.to_post > 0 ? p.to_post : p.billed, s.currency)}</span><span class="am-note" data-tone="${p.to_post > 0 && !emailed(p) ? 'warning' : ''}">${t[0]}</span></span></button></li>`;
        })}</ul>
        <section class="s4-pane" aria-label="${me.person}">
          <div class="am-line"><div class="am-grow"><h3 class="s4-title-large">${me.person}</h3><p class="am-muted">${me.pos.map(function (n, k) { return h`${k ? ', ' : ''}PO ${AP.link('order', n, n)}`; })}${me.coding ? ', ' + me.coding : ''}</p></div>${AP.status(st[0], st[1])}</div>
          ${me.notes.map(function (n) { return h`<p class="am-warn">${AP.icon('warning')}<span>${n}</span></p>`; })}
          ${me.short > 0 && !me.notes.length ? h`<p class="am-warn">${AP.icon('warning')}<span>The PO is ${AP.money(me.short, s.currency)} short for this GR.</span></p>` : ''}
          ${table(s, me)}
          <div class="s4-row am-buttons">
            <button class="s4-button" ${me.to_post > 0 ? '' : h`data-variant="tonal" data-color="neutral"`} type="button" id="shared-copy">${AP.icon('copy')}Copy Table</button>
            ${me.to_post > 0 ? emailed(me) ? h`<button class="s4-button" data-variant="tonal" data-color="neutral" type="button" id="shared-unmail">Not Emailed</button>` : h`<button class="s4-button" data-variant="tonal" data-color="neutral" type="button" id="shared-mail">Mark Emailed</button>` : ''}</div>
          ${me.grs.length ? h`<div class="am-stack"><h4 class="s4-group-title">Existing GR</h4><ul class="am-plain">${me.grs.map(function (g) { return h`<li><span>${g.doc.replace(/^\d{4}\//, '')}</span><span class="am-muted">${AP.date(g.date)}</span><b>${AP.money(g.amount, g.currency)}</b></li>`; })}</ul></div>` : ''}
          ${elsewhere.length ? h`<div class="am-stack"><h4 class="s4-group-title">${first(me.person)} Also Owes a GR On</h4><ul class="am-plain">${elsewhere.map(function (x) { var y = S.inv[x.invoice_id]; return h`<li><button class="am-link" type="button" data-shared-open="${x.invoice_id}" data-person="${me.person}">${y.vendor}</button><span class="am-muted">${x.period || y.number}</span><b>${AP.money(S.owing(x).filter(function (p) { return p.person === me.person; })[0].to_post, x.currency)}</b></li>`; })}</ul></div>` : ''}
        </section></div>`);
    if (key) { var back = Array.prototype.filter.call(el.querySelectorAll('[data-share]'), function (b) { return b.dataset.share === key && b.className === cls; })[0]; if (back) back.focus({ preventScroll: true }); }
    if (last !== id) el.scrollTop = 0; last = id;
  }
  document.addEventListener('click', function (e) {
    var b = e.target.closest('button'), s = q && q.current && S.snap && get(q.current); if (!b || !s) return;
    if (b.dataset.share) { who[s.invoice_id] = b.dataset.share; open(s.invoice_id); return; }
    if (b.dataset.sharedOpen) { var x = get(b.dataset.sharedOpen); who[x.invoice_id] = S.owing(x).filter(function (p) { return p.person === b.dataset.person; })[0].key; find.value = ''; q.render(); q.select(x.invoice_id); return; }
    var p = person(s);
    if (b.id === 'shared-copy') { var m = mail(s, p); S4.copy.write(m.text, { html: m.html }).then(function () { AP.say('Table for ' + p.person + ' copied. Paste it into the email.'); }); }
    else if (b.id === 'shared-mail') { who[s.invoice_id] = null; q.acted = true; S.mark(p.key, 'emailed').then(function (ok) { if (ok) AP.say(p.person + ': emailed', 'Undo', function () { S.unmark(p.key); }); }); }
    else if (b.id === 'shared-unmail') { who[s.invoice_id] = p.key; q.acted = true; S.unmark(p.key); }
  });
  AP.sharedView = { mail: mail, ids: function () { return find.value.trim() ? q.order.slice() : null; }, open: function (id) { AP.go('shared'); find.value = ''; q.render(); q.select(id); } };
  q = AP.queue({ list: 'shared-list', sections: sections, open: open, none: function () { return find.value ? AP.empty('search', 'Nothing Found', 'Try another word.') : AP.empty('people', 'Nothing Here', 'No shared invoices right now.'); }, keys: { Enter: function () { var b = AP.$('shared-copy'); if (b) b.click(); } } });
  find.addEventListener('input', function () { q.render(); });
  AP.on('data', q.render);
})();
