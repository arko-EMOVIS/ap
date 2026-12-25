/* Shared Invoices: one invoice, several people, each posting a GR for their part. One table says whose each line is, how
   much GR is in SAP and how much is left to post. */
(function () {
  var AP = window.AP, h = AP.h, S = AP.store, P = AP.proof, find = AP.$('shared-find'), q, last = null;
  var emailed = function (s) { var m = S.marks[s.key]; return m && m.status === 'emailed' && (m.amount == null ? !s.moved : Math.abs(m.amount - s.billed) < 0.005) ? m : null; };   /* an email with another amount does not count */
  function get(id) { return S.snap.shared.filter(function (s) { return s.invoice_id === id; })[0]; }
  function group(p) { return /^\d{10}$/.test(p.group) ? 'PO ' + p.group : p.group; }
  function first(name) { return name.split(' ')[0]; }

  function sections() {
    var hit = AP.matcher(find.value), all = S.snap.shared.filter(function (s) {
      var i = S.inv[s.invoice_id]; return hit([i.vendor, i.number, s.period, s.shares.map(function (p) { return p.person + ' ' + p.group; }).join(' ')].join(' '));
    });
    function one(s) {
      var i = S.inv[s.invoice_id], o = S.owing(s), left = o.reduce(function (a, p) { return a + p.to_post; }, 0);
      return { id: s.invoice_id, title: i.vendor, text: s.period || i.number, amount: AP.money(s.total, s.currency), note: o.length ? AP.money(left, s.currency) + ' to post' : 'All in' };
    }
    var owing = all.filter(function (s) { return S.owing(s).length; });
    return [
      { title: 'GR Needed', items: owing.map(one) },
      { title: 'All GRs Posted', items: all.filter(function (s) { return !S.owing(s).length; }).map(one) }];
  }
  function state(p) { return p.to_post <= 0 ? ['GR Posted', 'success'] : emailed(p) ? ['Emailed ' + AP.when(AP.local(emailed(p).at).slice(0, 10), S.today), 'info'] : ['To Email', 'warning']; }

  /* ---------- whose a line is: a person can give one to someone else, from now on or only here ---------- */
  var giving = null;   /* the open form: { id, line, person, po, only } */
  var LINE_DAYS = 'All Future Invoices', LINE_ONE = 'Only This Invoice';
  function lineId(l) { return l.item + '|' + l.account + '|' + l.from_po; }
  function lineName(l) { return l.item.replace(/, credit memo \S+$/, ''); }   /* a credit memo follows its account */
  function lineAt(s, id) { return s.shares.reduce(function (a, p) { return a.concat(p.lines); }, []).concat(s.unassigned).filter(function (l) { return lineId(l) === id; })[0]; }
  /* the people and POs of this vendor, for the lists under the two fields: [[person, PO], …] */
  function known(vendor) {
    var out = [];
    function add(who, po) { if (who && po && !out.some(function (x) { return x[0] === who && x[1] === po; })) out.push([who, po]); }
    S.snap.shared.forEach(function (s) { if (vendor && S.inv[s.invoice_id].vendor_id === vendor) s.shares.forEach(function (p) { p.pos.forEach(function (n) { add(p.person, n); }); }); });
    S.snap.pos.forEach(function (p) { if (vendor && p.vendor_id === vendor) add(p.owner, p.number); });
    return out;
  }
  function once(list) { return list.filter(function (v, k, a) { return a.indexOf(v) === k; }).sort(); }
  function giveForm(s, l) {
    var all = known(S.inv[s.invoice_id].vendor_id);
    return h`<tr class="am-part am-give-row"><td colspan="6"><form class="am-give" id="shared-give" novalidate aria-labelledby="give-title"><h3 class="s4-title-small" id="give-title">Reassign ${lineName(l)}</h3>
      <div class="am-give-fields"><div class="s4-text-field"><input id="give-person" list="give-people" maxlength="80" autocomplete="off"><label for="give-person">Person</label></div>
      <div class="s4-text-field"><input id="give-po" list="give-pos" maxlength="20" autocomplete="off"><label for="give-po">PO</label></div></div>
      <datalist id="give-people">${once(all.map(function (x) { return x[0]; })).map(function (n) { return h`<option value="${n}"></option>`; })}</datalist>
      <datalist id="give-pos">${all.map(function (x) { return h`<option value="${x[1]}">${x[0]}</option>`; })}</datalist>
      <div class="am-give-foot">${!S.inv[s.invoice_id].invoice_date ? h`<p class="s4-body-small">Only this invoice, because it has no date.</p>` : h`<div class="s4-button-group" id="give-when" data-connected data-select="single" data-fit="content" aria-label="For"><button class="s4-button" type="button" value="all" aria-pressed="true">${LINE_DAYS}</button><button class="s4-button" type="button" value="one" aria-pressed="false">${LINE_ONE}</button></div>`}
      <div class="am-give-act"><button class="s4-button" data-variant="text" data-color="neutral" type="button" data-give-cancel>Cancel</button><button class="s4-button" type="submit">Save</button></div></div></form></td></tr>`;
  }
  function lineRow(s, l) {
    var under = [l.account, l.page ? 'page ' + l.page : ''].filter(Boolean).join(', '), id = lineId(l), here = giving && giving.id === s.invoice_id && giving.line === id;
    return h`<tr class="am-part"><td>${l.item}${under ? h`<small>${under}</small>` : ''}</td><td class="am-po-col"></td><td class="s4-num">${AP.money(l.amount, s.currency)}</td><td></td><td></td>
      <td class="am-row-act"><button class="s4-icon-button am-line-edit" type="button" data-line-give="${id}" aria-expanded="${!!here}" aria-label="Give ${lineName(l)} to someone else" data-tooltip="Reassign">${AP.icon('edit')}</button></td></tr>${l.rule ? h`<tr class="am-part am-given"><td colspan="6"><small>Reassigned to ${l.rule.person}${l.rule.invoice ? ', only this invoice' : ''}. <button class="am-link" type="button" data-line-back="${id}" aria-label="Take back ${lineName(l)}">Remove Reassignment</button></small></td></tr>` : ''}${here ? giveForm(s, l) : ''}`;
  }
  /* what was typed so far, put back after the table is drawn again */
  function refill() {
    var f = AP.$('shared-give'); if (!f || !giving) return;
    AP.$('give-person').value = giving.person; AP.$('give-po').value = giving.po;
    if (giving.only && AP.$('give-when')) S4.buttonGroup.set(AP.$('give-when'), 'one');
  }
  function focusOn(attr, id) { Array.prototype.some.call(document.querySelectorAll('#shared-work [' + attr + ']'), function (b) { if (b.getAttribute(attr) !== id) return false; b.focus({ preventScroll: true }); return true; }); }
  function stopGiving() { var line = giving && giving.line; giving = null; if (q.current) open(q.current); if (line) focusOn('data-line-give', line); }
  function wrongField(id, text) { var f = AP.$(id); f.closest('.s4-text-field').dataset.error = text; f.focus(); }
  function sendRule(rule, text) {
    return AP.api.assign_line(rule).then(function (r) {
      if (AP.isError(r)) return r;
      S.recheck();
      return S.readActs().then(function () {
        var act = S.acts.filter(function (a) { return a.kind === 'line' && a.undo && !a.undone; })[0];
        AP.say(text, 'Undo', function () { if (act) S.undo(act.id); else dropRule(r.rule); });
        return r;
      });
    });
  }
  function dropRule(rule, text) {
    return AP.api.remove_line_rule(rule).then(function (r) {
      if (AP.isError(r)) return AP.say(r.error.message);
      var same = {}; Object.keys(rule).forEach(function (k) { if (k !== 'at') same[k] = rule[k]; });
      AP.say(text || rule.item + ' was removed.', text ? 'Undo' : '', text ? function () { sendRule(same, rule.item + ' goes to ' + rule.person + ' again.').then(function (x) { if (AP.isError(x)) AP.say(x.error.message); }); } : null);
      S.recheck();
    });
  }
  function saveGiving(s, l) {
    var i = S.inv[s.invoice_id], g = giving, who = g.person.trim(), po = g.po.replace(/^\s*P[OR]\b|[\s#]/gi, '');
    if (!who) return wrongField('give-person', 'Enter who the line belongs to.');
    if (!/^(45|20)\d{8}$/.test(po)) return wrongField('give-po', 'Enter a PO, 10 digits starting with 45.');
    if (g.saving) return;
    g.saving = true;
    var name = lineName(l);
    sendRule({ vendor_id: i.vendor_id, item: name, account: l.account, person: who, po: po, from_po: l.from_po, invoice: g.only ? i.number : '', since: g.only ? null : i.invoice_date }, name + ' goes to ' + who + (g.only ? ' on this invoice.' : ' from now on.')).then(function (r) {
      g.saving = false;
      if (AP.isError(r)) return AP.say(r.error.message);
      if (giving === g) stopGiving();
    });
  }
  document.addEventListener('input', function (e) {
    var f = giving && e.target.closest('#shared-give .s4-text-field'); if (!f) return;
    delete f.dataset.error;
    var person = e.target.id === 'give-person', other = AP.$(person ? 'give-po' : 'give-person'), v = e.target.value.trim();
    giving[person ? 'person' : 'po'] = e.target.value;
    /* the other half is known when there is only one: fill it in while it is empty */
    var pair = once(known(S.inv[giving.id].vendor_id).filter(function (x) { return x[person ? 0 : 1] === v; }).map(function (x) { return x[person ? 1 : 0]; }));
    if (!other.value.trim() && pair.length === 1) { other.value = pair[0]; giving[person ? 'po' : 'person'] = pair[0]; delete other.closest('.s4-text-field').dataset.error; }
  });
  document.addEventListener('s4-change', function (e) { if (giving && e.target.id === 'give-when') giving.only = e.detail.value === 'one'; });
  document.addEventListener('submit', function (e) {
    if (e.target.id !== 'shared-give') return;
    e.preventDefault(); var s = get(giving.id), l = s && lineAt(s, giving.line); if (l) saveGiving(s, l);
  });
  document.addEventListener('keydown', function (e) { if (e.key === 'Escape' && giving && e.target.closest('#shared-give')) { e.preventDefault(); e.stopPropagation(); stopGiving(); } });

  /* one table for the whole invoice: each person, the lines that are theirs, what GR is in, what is left to post */
  function table(s) {
    var m = function (n) { return AP.money(n, s.currency); }, pdf = S.inv[s.invoice_id].file_id, sum = function (k) { return s.shares.reduce(function (a, p) { return a + p[k]; }, 0); };
    var none = s.unassigned.reduce(function (a, l) { return a + l.amount; }, 0);
    var order = s.shares.slice().sort(function (a, b) { return (b.to_post > 0) - (a.to_post > 0); });
    return h`<div class="s4-table-wrap am-split-table" data-layout="scroll"><table class="s4-table"><thead><tr><th scope="col">Person and Lines</th><th scope="col" class="am-po-col">PO</th><th scope="col" class="s4-num">Billed</th><th scope="col" class="s4-num">GR in SAP</th><th scope="col" class="s4-num">GR to Post</th><th scope="col"><span class="s4-visually-hidden">Copy</span></th></tr></thead>
      ${s.unassigned.length ? h`<tbody data-owes="true"><tr class="am-owner"><th scope="rowgroup">Unassigned<small>No PO is known for ${s.unassigned.length === 1 ? 'this account' : 'these accounts'}</small></th><td class="am-po-col"><span class="am-muted">None</span></td><td class="s4-num">${m(none)}</td><td></td><td></td><td></td></tr>${s.unassigned.map(function (l) { return lineRow(s, l); })}</tbody>` : ''}
      ${order.map(function (p) {
        var owes = p.to_post > 0, sent = emailed(p), notes = p.notes.length ? p.notes : p.short > 0 ? ['The PO is ' + m(p.short) + ' short for this GR.'] : [];
        return h`<tbody data-owes="${owes}"><tr class="am-owner"><th scope="rowgroup">${p.person}<small class="am-po-under">${p.pos.map(function (n) { return h`<span class="am-po">${AP.link('order', n, n)}</span>`; })}</small>${sent && owes ? h`<small>${state(p)[0]}</small>` : ''}</th><td class="am-po-col">${p.pos.map(function (n) { return h`<span class="am-po">${AP.link('order', n, n)}</span>`; })}</td><td class="s4-num">${m(p.billed)}</td>
          <td class="s4-num">${p.existing_gr ? m(p.existing_gr) : h`<span class="am-muted">None</span>`}</td>
          <td class="s4-num">${owes ? h`<b class="am-post">${m(p.to_post)}</b>` : h`<span class="am-posted">${AP.icon('check')}Posted</span>`}</td>
          <td class="am-row-act"><button class="s4-icon-button" type="button" data-share-copy="${p.key}" aria-label="Copy ${p.person}’s table" data-tooltip="Copy This Table">${AP.icon('copy')}</button></td></tr>
          ${p.lines.map(function (l) { return lineRow(s, l); })}
          ${notes.map(function (n) { return h`<tr class="am-part"><td colspan="6"><p class="am-warn">${AP.icon('warning')}<span>${n}</span></p></td></tr>`; })}</tbody>`;
      })}
      <tfoot><tr><th scope="row">Total</th><td class="am-po-col"></td><td class="s4-num">${m(sum('billed') + none)}</td><td class="s4-num">${m(sum('existing_gr'))}</td><td class="s4-num">${m(sum('to_post'))}</td><td></td></tr></tfoot></table></div>`;
  }
  /* what goes into the email: a table Outlook keeps as a table, and tabs for everything else */
  function rows(s, p) {
    var i = S.inv[s.invoice_id], m = function (n) { return AP.money(n, s.currency); }, acc = p.lines.some(function (l) { return l.account; }), page = p.lines.some(function (l) { return l.page; });
    var pad = function (a, b) { return [a].concat(acc ? [''] : [], page ? [''] : [], [b]); };
    return { top: [['Vendor', i.vendor], ['Invoice', i.number + (s.period ? ', ' + s.period : '')], ['PO', p.pos.join(', ')]].concat(p.coding ? [['Coding', p.coding]] : []),
      head: ['Item'].concat(acc ? ['Account'] : [], page ? ['Page'] : [], ['Amount']),
      lines: p.lines.map(function (l) { return [l.item].concat(acc ? [l.account] : [], page ? [l.page || ''] : [], [m(l.amount)]); }),
      foot: [pad('Total', m(p.billed))].concat(p.existing_gr ? [pad('Existing GR', '-' + m(p.existing_gr))] : [], p.to_post > 0 ? [pad('GR to Post', m(p.to_post))] : [pad('Everything is posted.', ''), pad('GR to Post', 'None')]) };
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
    if (giving && (giving.id !== id || !lineAt(s, giving.line))) giving = null;
    var at = document.activeElement && document.activeElement.closest('#shared-work') && document.activeElement, was = at && [at.id, at.dataset.lineGive];
    var drawn = AP.draw(el, h`
      <header class="am-head"><div class="am-grow"><h2 class="s4-headline-small">${i.vendor}</h2><p class="am-muted">${P.under(i, s.shares.map(function (p) { return p.person; }).filter(function (n, k, a) { return n && a.indexOf(n) === k; }))}${s.period ? ', ' + s.period : ''}</p></div>${i.file_id ? h`<button class="s4-button" data-variant="tonal" data-color="neutral" type="button" data-page-open="pdf" data-page-id="${i.file_id}">${AP.icon('document')}View PDF</button>` : ''}</header>
      ${P.notes([i.prpo].concat(i.po_numbers, s.shares.map(function (p) { return p.po; })), i.vendor_id, i.vendor)}
      <section class="s4-pane" aria-label="Who posts what">
        <div class="am-line"><div class="am-hero am-grow"><b>${left > 0 ? AP.money(left, s.currency) : AP.money(s.total, s.currency)}</b><span>${left > 0 ? 'GR Still to Post, of ' + AP.money(s.total, s.currency) : 'All GRs Posted'}</span></div><span class="am-muted">${s.shares.length - o.length} of ${s.shares.length} GRs posted</span></div>
        ${table(s)}</section>`);
    if (key) { var back = Array.prototype.filter.call(el.querySelectorAll('[data-share-copy]'), function (b) { return b.dataset.shareCopy === key; })[0]; if (back) back.focus({ preventScroll: true }); }
    if (drawn && giving) refill();
    if (drawn && was && was[0] && AP.$(was[0])) AP.$(was[0]).focus({ preventScroll: true }); else if (drawn && was && was[1]) focusOn('data-line-give', was[1]);
    if (last !== id) el.scrollTop = 0; last = id;
  }
  document.addEventListener('click', function (e) {
    var b = e.target.closest('[data-share-copy], [data-line-give], [data-line-back], [data-give-cancel]'), s = q && q.current && S.snap && get(q.current); if (!b || !s) return;
    if ('giveCancel' in b.dataset) return stopGiving();
    if (b.dataset.lineBack) { var l = lineAt(s, b.dataset.lineBack); if (l && l.rule) dropRule(l.rule, lineName(l) + ' was removed from ' + l.rule.person + '.'); return; }
    if (b.dataset.lineGive) {
      if (giving && giving.line === b.dataset.lineGive) return stopGiving();
      giving = { id: s.invoice_id, line: b.dataset.lineGive, person: '', po: '', only: !S.inv[s.invoice_id].invoice_date }; open(s.invoice_id);
      var field = AP.$('give-person'); if (field) field.focus(); return;
    }
    var p = s.shares.filter(function (x) { return x.key === b.dataset.shareCopy; })[0], m = mail(s, p);
    AP.toClipboard(m.text, { html: m.html }).then(function (ok) { if (ok) AP.say('Table for ' + p.person + ' copied.'); });
  });
  AP.bar('shared', function () {
    var owing = S.snap.shared.filter(function (s) { return S.owing(s).length; }), who = [];
    owing.forEach(function (s) { who = who.concat(S.people(s)); });
    var n = who.filter(function (x, k) { return who.indexOf(x) === k; }).length;
    return { note: n ? AP.n(n, 'person', 'people') + ' with outstanding GRs on ' + AP.n(owing.length, 'invoice') : S.snap.shared.length ? 'All GRs posted' : '', actions: AP.exportButton };
  });
  AP.sharedView = { mail: mail, ids: function () { return find.value.trim() ? q.order.slice() : null; }, open: function (id) { AP.go('shared'); find.value = ''; q.render(); q.select(id); } };
  q = AP.queue({ list: 'shared-list', sections: sections, open: open, none: function () { return find.value ? AP.empty('search', 'No Results', 'Try a different search.') : AP.empty('people', 'No Shared Invoices', 'No open invoice is shared.'); } });
  find.addEventListener('input', function () { q.render(); });
  AP.on('data', q.render);
})();
